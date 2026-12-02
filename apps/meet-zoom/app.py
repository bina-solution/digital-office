"""meet-zoom — the Zoom provider of «פגישות» (context/dgo/provider-apps.md; DGO-2364).

The generic `meet` app holds the office's meetings; THIS app is the only place that knows how to talk to Zoom. What
it does today (the official-api rung): it reads the cloud recordings of the meetings one Zoom user HOSTED, fetches
each finished one once, and offers it to «פגישות», which takes it through its own door (`dgo meet import`) and from
there treats it as any meeting of the office: both transcripts, the item, the page. A meeting the other side hosted
is not in this account's recordings at all (provider.json).

  ui    the console tile /a/meet-zoom/ (static/index.html): the key's state, the last round, every recording
  cli   ./dgo meet-zoom <verb> (hooks/ → cli.py, run inside this container)
  api   meeting-provider.v1, below
  flow  dgo:flow:meet-zoom on the office redis: zoom.recording.seen|fetched|synced, zoom.sync.failed

The ops — every answer is {"ok": …, "state": …}:

  GET  /ops                              who this is: the interface, the kind, the ladder, the ops
  GET  /healthz                          the process answers
  GET  /v1/health                        the key's state, the last round, how many wait for «פגישות»
  GET  /v1/meetings?days=30              Zoom's own list, read now (needs the key)
  GET  /v1/recordings                    the ledger: every recording this office has seen and where it stands
  GET  /v1/flow?n=15                     the last events of the app's stream, for the tile
  POST /v1/sync {dry_run?, uuid?, days?} one round now (one at a time: a second caller is told «busy»)
  GET  /v1/outbox                        the ready ones, each with what meet's door asks for
  GET  /v1/outbox/{id}/file/{name}       one file's bytes — ONLY to «פגישות»' own door (MEET_ZOOM_PEERS)
  POST /v1/outbox/{id}/taken {session, file}   «פגישות» holds it: remembered, and our copy let go (the same peers)
  POST /v1/outbox/{id}/refused {why}     «פגישות» could not take it, and why: shown on the tile; it stays offered

«פגישות»' recorder is on its own closed network; it asks through meet-start's recorder door (apps/meet/start/server.py,
/api/recorder/provider), which is on both networks. So the peer that reaches this app is meet-start.

THE KEY is the row `meet-zoom-s2s` of חיבורים ומפתחות (app.json): the Server-to-Server app's three values and the
Zoom user whose recordings are read. It is LEASED when a round begins (the credential plane, under this container's
identity), lives in local variables of that round, and is never printed, returned, journalled or published.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import sync
import zoom

log = logging.getLogger("meet-zoom")
logging.basicConfig(level=logging.INFO)

SERVICE, INTERFACE, ROW = "meet-zoom", "meeting-provider.v1", "meet-zoom-s2s"
OPS = ["health", "listMeetings", "listRecordings", "sync", "outbox", "file", "taken", "refused"]
CONNECTIONS_URL = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
STATE_DIR = os.environ.get("MEET_ZOOM_STATE_DIR", "/data")
POLL_SECONDS = int(os.environ.get("MEET_ZOOM_POLL_SECONDS", "900") or 0)        # 0 = no rounds by itself
DAYS = int(os.environ.get("MEET_ZOOM_DAYS", "30") or 30)
PEERS = [p.strip() for p in os.environ.get("MEET_ZOOM_PEERS", "").split(",") if p.strip()]
_STATIC = Path(__file__).parent / "static"
app = FastAPI(title=SERVICE)
LEDGER = sync.Ledger(STATE_DIR)
_round = threading.Lock()

# ── flow.v1: the office's event stream (the platform's ONE publisher, mounted at /opt/dgo) ─────────────────────
import sys as _sys

_sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub
except ImportError:
    _flowpub = None
TITLES = {"zoom.recording.seen": "פגישת Zoom חדשה נראתה: %s", "zoom.recording.fetched": "הקלטת Zoom הובאה: %s",
          "zoom.recording.synced": "פגישת Zoom נכנסה ל«פגישות»: %s", "zoom.sync.failed": "הבאת הקלטה מ-Zoom נכשלה: %s"}


def publish(kind: str, data: dict) -> None:
    """What HAPPENED, for every agent of the office to read — a topic and a time, never a key or an address of a file."""
    if _flowpub is not None:
        _flowpub.emit(SERVICE, kind, TITLES.get(kind, "%s") % (data.get("topic") or data.get("id") or ""), data, "#/m/meet-zoom/")


def flow_last(n: int) -> dict:
    """The stream read back, for the tile's «מה קרה» (the publisher only writes). A redis that does not answer is
    said, never raised: the screen then shows why it has no events."""
    try:
        import redis
        r = redis.Redis(host=os.environ.get("REDIS_HOST_INTERNAL", "redis"), port=6379,
                        password=os.environ.get("REDIS_PASSWORD") or None, decode_responses=True,
                        socket_timeout=5, socket_connect_timeout=5)
        rows = r.xrevrange("dgo:flow:%s" % SERVICE, count=max(1, min(200, int(n))))
    except Exception as e:                                       # noqa: BLE001 — any fault of the stream is a state
        return {"ok": False, "state": "stream-unreachable", "detail": type(e).__name__, "events": []}
    return {"ok": True, "state": "listed", "events": [
        {"id": eid, "type": f.get("type", ""), "title": f.get("title", ""), "at": f.get("at", "")} for eid, f in rows]}


# ── the key ─────────────────────────────────────────────────────────────────────────────────────────────────
def _self_container_id() -> str:
    """Our own container id — the broker's second factor (apps/browser42/group-manager.py, the same reading)."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    index = line.find(marker)
                    while index != -1:
                        candidate = line[index + len(marker):index + len(marker) + 64]
                        if len(candidate) == 64 and all(c in "0123456789abcdef" for c in candidate):
                            return candidate
                        index = line.find(marker, index + 1)
        except OSError:
            continue
    return ""


def lease() -> dict:
    """{ZOOM_ACCOUNT_ID, ZOOM_CLIENT_ID, ZOOM_CLIENT_SECRET, ZOOM_USER} for this one call, or a ZoomError that says
    what is missing. The values exist only as this function's return value."""
    headers = {"Content-Type": "application/json"}
    identity = _self_container_id()
    if identity:
        headers["X-Conn-Container"] = identity
    body = json.dumps({"service": SERVICE, "connections": [ROW]}).encode()
    try:
        with urlopen(UrlRequest(f"{CONNECTIONS_URL}/api/broker/lease", data=body, headers=headers, method="POST"), timeout=20) as r:
            answer = json.loads(r.read().decode("utf-8")) or {}
    except HTTPError as e:
        raise zoom.ZoomError("key-missing", "חיבורים ומפתחות refused the row %s (%s)" % (ROW, e.code))
    except (URLError, OSError, ValueError) as e:
        raise zoom.ZoomError("unreachable", "the credential plane does not answer (%s)" % str(getattr(e, "reason", e))[:120])
    answer = answer if isinstance(answer, dict) else {}
    if any(isinstance(x, dict) and x.get("id") == ROW for x in answer.get("refused") or []):
        raise zoom.ZoomError("key-missing", "the credential plane did not grant this app the row %s" % ROW)
    env = answer.get("env") if isinstance(answer.get("env"), dict) else {}
    if not all(env.get(k) for k in ("ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET")):
        raise zoom.ZoomError("key-missing", "the row %s is not filled yet: the Server-to-Server app's three values" % ROW)
    if not env.get("ZOOM_USER"):
        raise zoom.ZoomError("key-missing", "the row %s does not say which Zoom user's recordings to read (ZOOM_USER)" % ROW)
    return env


def _refused(e: zoom.ZoomError) -> dict:
    return {"ok": False, "state": e.state, "detail": e.detail}


def one_round(dry_run: bool = False, uuid: str = "", days: int = DAYS) -> dict:
    if not _round.acquire(blocking=False):
        return {"ok": False, "state": "busy", "detail": "a round is running now"}
    try:
        try:
            env = lease()
            z = zoom.Zoom(env["ZOOM_ACCOUNT_ID"], env["ZOOM_CLIENT_ID"], env["ZOOM_CLIENT_SECRET"])
        except zoom.ZoomError as e:
            # remembered whether or not the round was a dry one: «the key is missing» is the office's state, not a
            # fetch — the tile's «מה חדש ב-Zoom?» is a dry run, and its answer is what the chip then shows
            LEDGER.data["poll"] = {"at": int(time.time()), "ok": False, "state": e.state, "detail": e.detail}
            LEDGER.save()
            return _refused(e)
        return sync.poll(z, LEDGER, env["ZOOM_USER"], days=_days(days), publish=publish,
                         dry_run=dry_run, only_uuid=uuid)
    finally:
        _round.release()


def _rounds_forever() -> None:
    while True:
        time.sleep(POLL_SECONDS)
        try:
            out = one_round()
            if out.get("fetched") or not out.get("ok"):
                log.info("round: %s", {k: out.get(k) for k in ("ok", "state", "listed", "new", "detail")} | {"fetched": len(out.get("fetched") or [])})
        except Exception:                                        # noqa: BLE001 — a round never ends the rounds
            log.exception("round failed")


@app.on_event("startup")
def _start() -> None:
    if POLL_SECONDS > 0:
        threading.Thread(target=_rounds_forever, name="rounds", daemon=True).start()


# ── who may take a recording's bytes ───────────────────────────────────────────────────────────────────────────
_peer_cache = {"at": 0.0, "ips": set()}


def _is_peer(request: Request) -> bool:
    """Only «פגישות»' own containers (MEET_ZOOM_PEERS, by name; re-read every 30 s: a recreate moves them) and this
    container itself (the CLI). uvicorn runs with --no-proxy-headers: the address is the socket's."""
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1"):
        return True
    now = time.time()
    if now - _peer_cache["at"] > 30:
        ips = set()
        for name in PEERS:
            try:
                ips.update(i[4][0] for i in socket.getaddrinfo(name, None))
            except OSError:
                pass
        _peer_cache.update(at=now, ips=ips)
    return host in _peer_cache["ips"]


def _public(r: dict) -> dict:
    # `uuid` is Zoom's own id of this recording — the `--source-id` «פגישות» names it by (`dgo meet import` by hand)
    return {k: r.get(k) for k in ("id", "uuid", "topic", "start_time", "duration", "host_email", "state", "tries", "why",
                                  "files", "session", "file", "taken_at", "meet_says")}


def _days(value, request: Request | None = None) -> int:
    """How far back a round looks: a number of days, 1–365 from this container's own shell, 1–31 from anyone else (a
    caller on the shared network must not make the app fetch a year of recordings onto a shared disk)."""
    try:
        n = int(value if value not in (None, "") else DAYS)
    except (TypeError, ValueError):
        n = DAYS
    local = request is None or (request.client and request.client.host in ("127.0.0.1", "::1"))
    return max(1, min(n, 365 if local else 31))


# ── the ops ─────────────────────────────────────────────────────────────────────────────────────────────────
@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/ops")
def ops():
    try:
        provider = json.loads((Path(__file__).parent / "provider.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        provider = {}
    return {"ok": True, "service": SERVICE, "interface": INTERFACE, "provider": provider.get("id") or "zoom",
            "for": provider.get("for") or "meet", "kind": provider.get("kind") or "external",
            "origin": provider.get("service") or "", "ladder": provider.get("ladder") or [], "ops": OPS}


@app.get("/v1/health")
def health():
    counts: dict = {}
    for r in LEDGER.all():
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    poll = dict(LEDGER.data.get("poll") or {})
    state = "never-polled" if not poll else ("ready" if poll.get("ok") else poll.get("state", "unknown"))
    return {"ok": True, "state": state, "last_round": poll, "counts": counts, "waiting_for_meet": counts.get("ready", 0),
            "every_seconds": POLL_SECONDS, "round_running": _round.locked(), "ledger_set_aside": LEDGER.set_aside,
            "flow": {"mounted": _flowpub is not None}}


@app.get("/v1/recordings")
def recordings():
    return {"ok": True, "state": "listed", "recordings": [_public(r) for r in LEDGER.all()]}


@app.get("/v1/flow")
def flow(n: int = 15):
    return flow_last(n)


@app.get("/v1/meetings")
async def meetings(request: Request, days: str = ""):
    span = _days(days, request)

    def read():
        from datetime import date, timedelta
        try:
            env = lease()
            z = zoom.Zoom(env["ZOOM_ACCOUNT_ID"], env["ZOOM_CLIENT_ID"], env["ZOOM_CLIENT_SECRET"])
            found = z.recordings(env["ZOOM_USER"], date.today() - timedelta(days=span), date.today())
        except zoom.ZoomError as e:
            return _refused(e)
        return {"ok": True, "state": "listed", "meetings": [
            {"id": sync.rec_id(m["uuid"]), "topic": m.get("topic"), "start_time": m.get("start_time"), "duration": m.get("duration"),
             "host_email": m.get("host_email"), "finished": zoom.ready(m),
             "files": sorted({str(f.get("file_type")) for f in m.get("recording_files") or [] if isinstance(f, dict)})} for m in found]}
    return await run_in_threadpool(read)


@app.post("/v1/sync")
async def sync_now(request: Request):
    """A dry round answers at once (it only lists). A real round can fetch gigabytes, longer than any proxy waits: it
    runs on its own and the answer is «started» — the tile then follows /v1/health (`round_running`, `last_round`).
    The CLI, on this container's own loopback, asks with {"wait": true} and gets the round's own answer."""
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    dry, uuid, days = bool(body.get("dry_run")), str(body.get("uuid") or "")[:200], _days(body.get("days"), request)
    if dry or body.get("wait"):
        out = await run_in_threadpool(one_round, dry, uuid, days)
        return JSONResponse(out, status_code=409 if out.get("state") == "busy" else 200)
    if _round.locked():
        return JSONResponse({"ok": False, "state": "busy", "detail": "a round is running now"}, status_code=409)
    threading.Thread(target=one_round, args=(False, uuid, days), name="round-asked", daemon=True).start()
    return JSONResponse({"ok": True, "state": "started"}, status_code=202)


@app.get("/v1/outbox")
def outbox(request: Request):
    if not _is_peer(request):                              # what waits for «פגישות» is for «פגישות» (AGENT.md)
        return JSONResponse({"ok": False, "state": "not-for-you"}, status_code=403)
    return {"ok": True, "state": "listed", "items": LEDGER.outbox_items()}


@app.get("/v1/outbox/{rid}/file/{name}")
def outbox_file(rid: str, name: str, request: Request):
    if not _is_peer(request):
        return JSONResponse({"ok": False, "state": "not-for-you", "detail": "a recording's bytes go only to «פגישות»"}, status_code=403)
    path = LEDGER.file_path(rid, name)
    if not path:
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)
    return FileResponse(path, media_type="application/octet-stream")


@app.post("/v1/outbox/{rid}/taken")
async def outbox_taken(rid: str, request: Request):
    if not _is_peer(request):
        return JSONResponse({"ok": False, "state": "not-for-you"}, status_code=403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    was = (LEDGER.by_id(rid) or {}).get("state")
    r = LEDGER.taken(rid, str(body.get("session") or ""), str(body.get("file") or ""))
    if not r:
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)
    if was == "ready":
        publish("zoom.recording.synced", {"id": r["id"], "topic": r.get("topic"), "start_time": r.get("start_time"), "session": r.get("session")})
    return {"ok": True, "state": "taken", "recording": _public(r)}


@app.post("/v1/outbox/{rid}/refused")
async def outbox_refused(rid: str, request: Request):
    """«פגישות» could not take this one, and why (no room on its disk, a file it cannot read): shown on the tile. It
    stays offered; «פגישות» asks again by itself."""
    if not _is_peer(request):
        return JSONResponse({"ok": False, "state": "not-for-you"}, status_code=403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    r = LEDGER.refused(rid, str((body or {}).get("why") or "") if isinstance(body, dict) else "")
    if not r:
        return JSONResponse({"ok": False, "state": "not-found"}, status_code=404)
    return {"ok": True, "state": "noted", "recording": _public(r)}


if _STATIC.is_dir():
    app.mount("/", StaticFiles(directory=str(_STATIC), html=True), name="static")
