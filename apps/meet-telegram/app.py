"""meet-telegram — the Telegram provider of «פגישות» (context/dgo/provider-apps.md; DGO-2118).

A recording the owner sends to the office's group is transcribed by azaria-group (relay/voice.py). When he says it is
a meeting — «פגישה» in its caption, or as his reply to it — THIS app offers it to «פגישות», whose recorder takes it
(apps/meet/jibri/pull.py → `dgo meet import`'s tool), transcribes both passes and makes its MEET item and its page by
itself; when «פגישות» says «taken», the bot answers the recording in the group with the meeting's link. What it hears
and keeps: intake.py. The Bot API: tg.py.

WHERE IT RUNS: where the group's bot is — its token in that office's vault, the group's stream and its file keys in
that office's redis (the HP). «פגישות» may run on another office (vps1): the HP GIVES this app to it
(apps/computers/herd.yaml), and «פגישות» finds it there by name, ours first (apps/meet/start/server.py `providers`).
A recording's bytes come from Telegram as «פגישות» reads them — nothing is kept on this office's disk.

  ui    the console tile /a/meet-telegram/ (static/index.html)
  cli   ./dgo meet-telegram <verb> (hooks/ → cli.py, run inside this container)
  api   meeting-provider.v1, below
  flow  dgo:flow:meet-telegram: telegram.recording.offered|too-big|taken|refused, telegram.meeting.told|not-allowed

  GET  /ops · /healthz · /v1/health · /v1/recordings · /v1/flow?n=15
  GET  /v1/outbox                        what waits for «פגישות», in the words its puller reads
  GET  /v1/outbox/{id}/file/{name}       the recording's bytes, streamed from Telegram — ONLY to «פגישות»
  POST /v1/outbox/{id}/taken {session, file, link?}   «פגישות» holds it: remembered, and the group answered
  POST /v1/outbox/{id}/refused {why}     «פגישות» could not take it, and why: on the tile; it stays offered
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode
from urllib.request import urlopen

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import intake
import tg

log = logging.getLogger("meet-telegram")
logging.basicConfig(level=logging.INFO)

SERVICE, INTERFACE = "meet-telegram", "meeting-provider.v1"
OPS = ["health", "listRecordings", "outbox", "file", "taken", "refused"]
STATE_DIR = os.environ.get("MEET_TELEGRAM_STATE_DIR", "/data")
LISTEN = os.environ.get("MEET_TELEGRAM_LISTEN", "1").strip().lower() not in ("0", "", "false", "no")


def _names(var: str) -> list:
    return [x.strip() for x in os.environ.get(var, "").split(",") if x.strip()]


# Who may take a recording: «פגישות» on THIS office (meet-start, by its container's name), or «פגישות» of an office named
# here, through the link — a request the link's door SIGNED (x-dgo-identity, verified by the platform's one verifier,
# /opt/dgo/link_identity.py, as ci-runner does). The signature proves the OFFICE; inside that office the herd's link
# does not say which container asked, so a linked office is one principal (AGENT.md says what that gives it).
PEERS = _names("MEET_TELEGRAM_PEERS")
MEET_OFFICES = set(_names("MEET_TELEGRAM_MEET_OFFICES"))
#: «פגישות»' pages as a person opens them (https://<console>/a/meet). The group's answer to a recording taken by «פגישות»
#: of ANOTHER office is built from this alone, never from words that office sent: the bot posts no address a peer chose.
MEET_LINK = os.environ.get("MEET_TELEGRAM_MEET_LINK", "").strip().rstrip("/")
VAULT = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
GROUP_URL = (os.environ.get("AZARIA_GROUP_URL") or "http://azaria-group:8080").rstrip("/")
OWNER_IDS = set(_names("GROUP_OWNER_IDS"))
PERSON = re.compile(r"[0-9]{3,20}")
ROOM = re.compile(r"^[a-z0-9][a-z0-9._-]{0,62}$")
HELD = re.compile(r"^(?P<room>.+)_\d{4}-\d{2}-\d{2}-\d{2}-\d{2}-\d{2}\.mp4$")    # the import tool's own naming
_STATIC = Path(__file__).parent / "static"

# ── flow.v1: the office's event stream (the platform's ONE publisher, mounted at /opt/dgo) ─────────────────────────
sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub
except ImportError:
    _flowpub = None
try:
    import link_identity as linkid               # the platform's ONE verifier of the link's signature
except ImportError:                              # not mounted: only «פגישות» of this office is let in
    linkid = None
TITLES = {"telegram.recording.offered": "הקלטה מהקבוצה ממתינה ל«פגישות»: %s",
          "telegram.recording.too-big": "הקלטה מהקבוצה גדולה מ-20 MB: %s",
          "telegram.recording.taken": "הקלטה מהקבוצה נכנסה ל«פגישות»: %s",
          "telegram.recording.refused": "«פגישות» עוד לא לקחה הקלטה מהקבוצה: %s",
          "telegram.meeting.told": "הקבוצה קיבלה את קישור הפגישה: %s",
          "telegram.meeting.not-allowed": "«פגישה» ממי שלא רשאי לבקש: %s"}


def publish(kind: str, data: dict) -> None:
    """What HAPPENED — a topic and a time; never a token, a file id or a file's address."""
    if _flowpub is not None:
        _flowpub.emit(SERVICE, kind, TITLES.get(kind, "%s") % (data.get("topic") or data.get("sender") or data.get("id") or ""),
                      data, "#/m/meet-telegram/")


def flow_last(n: int) -> dict:
    try:
        rows = redis_fn().xrevrange("dgo:flow:%s" % SERVICE, count=max(1, min(200, int(n))))
    except Exception as e:                                       # noqa: BLE001 — any fault of the stream is a state
        return {"ok": False, "state": "stream-unreachable", "detail": type(e).__name__, "events": []}
    return {"ok": True, "state": "listed", "events": [
        {"id": eid, "type": f.get("type", ""), "title": f.get("title", ""), "at": f.get("at", "")} for eid, f in rows]}


def redis_fn():
    import redis
    return redis.Redis(host=os.environ.get("REDIS_HOST_INTERNAL", "redis"), port=6379,
                       password=os.environ.get("REDIS_PASSWORD") or None, decode_responses=True,
                       socket_timeout=30, socket_connect_timeout=5)


# ── the group's own choices: who may command it, and how it is heard (azaria-group's /api/settings) ─────────────────
_settings = {"at": 0.0, "doc": None}


def group_settings() -> dict:
    """azaria-group's settings, asked once a minute; a read that fails keeps the last good one."""
    now = time.time()
    if now - _settings["at"] >= 60:
        _settings["at"] = now
        try:
            with urlopen(GROUP_URL + "/api/settings", timeout=10) as r:
                doc = json.loads(r.read(1 << 20).decode("utf-8"))
            if isinstance(doc, dict):
                _settings["doc"] = doc
        except (OSError, ValueError) as e:
            log.info("azaria-group's settings not read (%s): the last reading stays", type(e).__name__)
    return _settings["doc"] or {}


def people() -> set:
    acc = group_settings().get("access") or {}
    return {str(p).split()[0] for p in acc.get("people") or [] if str(p).split() and PERSON.fullmatch(str(p).split()[0])}


def may(data: dict) -> bool:
    """The group's own rule (azaria-group relay/commands.py `may_command`): the owner's own account, the owner's id
    (GROUP_OWNER_IDS), or a person the office named — by id, never by a name."""
    if data.get("out"):
        return True
    sid = data.get("sender_id")
    return sid is not None and str(sid) in (OWNER_IDS | people())


def echo(sent: dict, chat_id) -> None:
    """The bot's reply, put on the group's stream as the group's bot reader writes a message (botsource.event_of) —
    Telegram never hands a bot what it sent, and whoever speaks as the bot there echoes it, so the desk and Azaria
    see it. Only where the group is heard through the bot: through the owner's account, the account hears it."""
    if _flowpub is None or (group_settings().get("group") or {}).get("source") != "bot":
        return
    chat, frm = sent.get("chat") or {}, sent.get("from") or {}
    if str(chat.get("id")) != str(chat_id):
        return
    name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or frm.get("username") or str(frm.get("id") or "")
    text = str(sent.get("text") or "")
    data = {"chat_id": chat.get("id"), "chat": chat.get("title") or "", "message_id": sent.get("message_id"), "sender": name,
            "sender_id": frm.get("id"), "out": False, "text": text, "media": None,
            "reply_to": (sent.get("reply_to_message") or {}).get("message_id")}
    _flowpub.emit("azaria-group", "message.new", "«%s» · %s: %s" % (data["chat"], name, text.replace("\n", " ")[:160]), data)


app = FastAPI(title=SERVICE)
LEDGER = intake.Ledger(STATE_DIR)
BOT = tg.Bot()
INTAKE = intake.Intake(LEDGER, redis_fn, BOT, may, publish=lambda k, d: publish(k, d), echo=lambda s, c: echo(s, c))
_stop = threading.Event()


@app.on_event("startup")
def _start() -> None:
    if LISTEN:
        threading.Thread(target=INTAKE.run, args=(_stop,), name="intake", daemon=True).start()
    else:
        INTAKE.status.update(state="not-listening", detail="MEET_TELEGRAM_LISTEN=0")


# ── who may take a recording ────────────────────────────────────────────────────────────────────────────────────
_peer_cache = {"at": 0.0, "peers": set()}


def _resolve(names: list) -> set:
    ips = set()
    for name in names:
        try:
            ips.update(i[4][0] for i in socket.getaddrinfo(name, None))
        except OSError:
            pass
    return ips


def _vault_json(path: str, params) -> tuple:
    """The vault's HTTP for link_identity.link_secret — injected, so the verifier names no service."""
    url = VAULT + path + (("?" + urlencode(params)) if params else "")
    try:
        with urlopen(url, timeout=8) as r:
            return r.status, json.load(r)
    except HTTPError as e:
        return e.code, {}


_secrets = linkid.Secrets(lambda office: linkid.link_secret(_vault_json, office)) if linkid else None


def _caller(request: Request) -> str:
    """"here" — this container (the CLI) or «פגישות» of this office, by its container's name, with no office claimed;
    "<office>" — «פגישות» of an office named in MEET_TELEGRAM_MEET_OFFICES, whose request the link's door signed;
    "" — anyone else. uvicorn runs with --no-proxy-headers: the address is the socket's."""
    host = request.client.host if request.client else ""
    office = (request.headers.get("x-dgo-office") or "").strip().lower()
    claim = str(request.headers.get("x-dgo-identity") or "")
    if not office and not claim.strip():
        if host in ("127.0.0.1", "::1"):
            return "here"
        now = time.time()
        if now - _peer_cache["at"] > 30 or host not in _peer_cache["peers"]:   # a recreated meet-start: looked again
            _peer_cache.update(at=now, peers=_resolve(PEERS))
        return "here" if host in _peer_cache["peers"] else ""
    if linkid is None or office not in MEET_OFFICES:
        return ""
    fields = linkid.parse(claim)
    if fields is None or fields[0] != office:                    # unsigned, malformed, another office's: no vault call
        return ""
    ok, _kind, _why = linkid.verify(claim, office=office, secret=_secrets.get(office))
    return office if ok else ""


def _is_peer(request: Request) -> bool:
    return bool(_caller(request))


def link_for(caller: str, said: str, room: str) -> str:
    """The meeting's page for the group's answer. «פגישות» of THIS office may say it (meet-start knows its console);
    for one of another office the address is this office's own setting and the room alone — never a peer's words, so
    the bot can post no address a caller chose."""
    said = (said or "").strip()
    if caller == "here" and re.fullmatch(r"https://[^\s<>\"']{4,490}", said):
        return said
    return "%s/flow/%s/" % (MEET_LINK, quote(room)) if MEET_LINK.startswith("https://") and room else ""


def _public(r: dict) -> dict:
    return {k: r.get(k) for k in ("id", "message_id", "how", "asked_at", "asked_by", "sender", "start_time", "title", "kind",
                                  "bytes", "take", "url", "state", "why", "session", "file", "room", "link", "taken_at",
                                  "told", "told_at", "tell_why")}


def _not_for_you(detail: str = "") -> JSONResponse:
    return JSONResponse({"ok": False, "state": "not-for-you", "detail": detail}, status_code=403)


# ── the ops ─────────────────────────────────────────────────────────────────────────────────────────────────────
@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/ops")
def ops():
    try:
        provider = json.loads((Path(__file__).parent / "provider.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        provider = {}
    return {"ok": True, "service": SERVICE, "interface": INTERFACE, "provider": provider.get("id") or "telegram",
            "for": provider.get("for") or "meet", "kind": provider.get("kind") or "external",
            "origin": provider.get("service") or "", "ladder": provider.get("ladder") or [], "ops": OPS}


@app.get("/v1/health")
def health():
    counts: dict = {}
    for r in LEDGER.all():
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    st = dict(INTAKE.status)
    named = bool(OWNER_IDS) or bool(people())
    return {"ok": True, "state": st["state"] if named else "nobody-named", "stream": st, "counts": counts,
            "waiting_for_meet": counts.get("ready", 0), "commanders_named": named,
            "heard_through": (group_settings().get("group") or {}).get("source") or "",
            "not_allowed_last": LEDGER.data.get("not_allowed"), "ledger_set_aside": LEDGER.set_aside,
            "flow": {"mounted": _flowpub is not None}}


@app.get("/v1/recordings")
def recordings():
    return {"ok": True, "state": "listed", "recordings": [_public(r) for r in LEDGER.all()]}


@app.get("/v1/flow")
def flow(n: int = 15):
    return flow_last(n)


@app.get("/v1/outbox")
def outbox(request: Request):
    if not _is_peer(request):                              # what waits for «פגישות» is for «פגישות»
        return _not_for_you()
    return {"ok": True, "state": "listed", "items": LEDGER.outbox_items()}


@app.get("/v1/outbox/{rid}/file/{name}")
def outbox_file(rid: str, name: str, request: Request):
    """The recording's bytes, from Telegram straight to «פגישות», a piece at a time: never on this office's disk.
    Its file id is read again from the group's own key (azaria-group keeps it 30 days).

    EVERY «not now» of ONE recording is 409 — never 502/503/504: «פגישות»' puller reads those as «the door is down»
    and ends its whole round there (apps/meet/jibri/pull.py), so a recording Telegram will not give (a bot whose token
    changed, a vault that does not answer) would stop every other provider's meetings too, meet-zoom's among them. On
    409 it says «refused» with our reason (shown on the tile), leaves this one for an hour, and goes on."""
    if not _is_peer(request):
        return _not_for_you("a recording's bytes go only to «פגישות»")
    r = LEDGER.by_id(rid)
    if not r or r.get("take") != name or r.get("state") != "ready":
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)

    def not_now(state: str, detail: str) -> JSONResponse:
        return JSONResponse({"ok": False, "state": state, "detail": detail}, status_code=409)
    try:
        raw = INTAKE.redis().get(intake.FILE_KEY + "%s:%s" % (r["chat_id"], r["message_id"]))
    except Exception as e:                                       # noqa: BLE001
        INTAKE._r = None
        return not_now("stream-unreachable", "the group's file key was not read (%s)" % type(e).__name__)
    meta = json.loads(raw) if raw else None
    if not intake.is_recording(meta):
        LEDGER.update(rid, state="gone", why="the group no longer holds this recording's file (30 days)")
        return JSONResponse({"ok": False, "state": "gone"}, status_code=410)
    try:
        resp, size = BOT.open_file(meta["file_id"])
    except tg.TgError as e:
        return not_now(e.state, e.detail)
    if size and size != r["bytes"]:                              # «פגישות» reads exactly what was declared: said again
        resp.close()
        LEDGER.update(rid, bytes=size)
        return not_now("size-changed", "%d bytes, not %d — offered again with its size" % (size, r["bytes"]))

    def pieces():
        try:
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                yield chunk
        finally:
            resp.close()
    return StreamingResponse(pieces(), media_type="application/octet-stream",
                             headers={"Content-Length": str(r["bytes"]), "Cache-Control": "no-store"})


def _room_of(file: str) -> str:
    m = HELD.match(file or "")
    room = unquote(m.group("room")).lower() if m else ""
    return room if ROOM.fullmatch(room) else ""


@app.post("/v1/outbox/{rid}/taken")
async def outbox_taken(rid: str, request: Request):
    caller = _caller(request)
    if not caller:
        return _not_for_you()
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    was = (LEDGER.by_id(rid) or {}).get("state")
    file = str(body.get("file") or "")
    room = _room_of(file)                                      # the import tool's own name for the meeting's file
    link = link_for(caller, str(body.get("link") or ""), room)
    r = LEDGER.taken(rid, str(body.get("session") or ""), file, room, link)
    if not r:
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)
    if was == "ready":
        publish("telegram.recording.taken", {"id": rid, "topic": r.get("title"), "session": r.get("session"), "room": room})
    threading.Thread(target=INTAKE.tell, args=(r,), name="tell", daemon=True).start()   # the group hears it now; a retry later
    return {"ok": True, "state": "taken", "recording": _public(r)}


@app.post("/v1/outbox/{rid}/refused")
async def outbox_refused(rid: str, request: Request):
    """«פגישות» could not take it yet, and why: shown on the tile. It stays offered; «פגישות» asks again by itself."""
    if not _is_peer(request):
        return _not_for_you()
    try:
        body = await request.json()
    except ValueError:
        body = {}
    r = LEDGER.refused(rid, str((body or {}).get("why") or "") if isinstance(body, dict) else "")
    if not r:
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)
    publish("telegram.recording.refused", {"id": rid, "topic": r.get("why")})
    return {"ok": True, "state": "noted", "recording": _public(r)}


if _STATIC.is_dir():
    app.mount("/", StaticFiles(directory=str(_STATIC), html=True), name="static")
