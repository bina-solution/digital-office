"""domain-internic — the InterNIC provider app (context/dgo/provider-apps.md).

The generic `domains` app organises the office's domains; THIS app is the only place that knows how to
talk to InterNIC. Its four channels (context/dgo/build-your-first-app.md, «The four channels»):

  ui    the console tile /a/domain-internic/ (static/index.html): the session, the domains, a zone
  cli   ./dgo domain-internic <verb> (hooks/ → cli.py, run inside this container)
  api   the domain-provider.v1 ops below, which the generic app and agents call
  flow  dgo:flow:domain-internic on the office redis: login.*, record.*, session.*, registry.*

The ops (domain-provider.v1) — every answer is {"ok":…, …}:

  GET  /ops                    who this is: interface, provider, portal origin, the ops
  GET  /api/state              is the office browser signed in, is the credential there, can it write; the
                               registry's last word (rdap.brief)
  POST /api/login              sign in by itself (login.py): the leased credential, the mailed code
  POST /api/connect            the provider flow: signed in AND in control (portal.connect_check)
  GET  /api/domains            the account's domains, read off the panel, each beside its REGISTRY's record
                               (rdap.py, DGO-4364): a hold, a nameserver set that is not the panel's, a
                               registrant e-mail still to verify
  GET  /api/registry           the last registry round as kept; ?fresh=1 runs one over the panel's last list
  POST /api/registry/verified  {domain, by} — the registrant's e-mail was verified (the office's shell only)
  GET  /api/zones/{domain}     one zone, read off the panel's own editor
  GET  /api/write-state        which writes the office may do here, before anything is clicked
  POST /api/records            {action, domain, type, name, value, ttl, consented_by?} — one record; a create
                               the browser cannot do now is kept and finished when it answers («kept»)
  GET  /api/kept               the creates kept until the browser answers (DGO-3209)
  POST /api/run                {operation, params} — a registrar operation of the portal script
  POST /api/selftest           the zone editor against the fixture panel, through the real browser

THE CONSENT (DGO-1032, narrowed by DGO-1473's second reader): a write the office has not seen succeed once
is refused (`needs_verification`) unless it carries `consented_by` from INSIDE this container — the CLI at
the office's own shell (`--consent "<who>: <why>"`). A consent any other caller sends, the generic app's
screen included, is dropped: this app cannot see a person behind a network call, and the uvicorn here
trusts no X-Forwarded-For. One consented write that the zone READ BACK makes that action the office's own
(portal.mark_verified): from then on it runs alone, from the CLI and from the generic app's screen alike.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import browser_session
import login
import portal
import rdap

log = logging.getLogger("domain-internic")
logging.basicConfig(level=logging.INFO)

SERVICE = "domain-internic"
PORTAL = "internic"
INTERFACE = "domain-provider.v1"
OPS = ["state", "login", "connect", "listDomains", "readZone", "writeState", "writeRecord", "run", "selftest",
       "registry"]
_STATIC = Path(__file__).parent / "static"
app = FastAPI(title="domain-internic")


# ── flow.v1: the office's event stream ─────────────────────────────────────────────────────────────
import sys as _sys

_sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub                       # the office's ONE flow.v1 publisher (platform-base/redis)
except ImportError:
    _flowpub = None


class Flow:
    """`dgo:flow:domain-internic`, written through the office's ONE publisher (platform-base/redis/flowpub.py,
    mounted read-only at /opt/dgo — docker-compose.yml): it caps the stream, renews its TTL, never blocks and never
    raises (DGO-1402; this class carried its own copy of the contract until then). What is published is what
    HAPPENED (a sign-in, a record, a lost session) — never a secret, a code or a cookie: every agent of the office
    reads this stream. Reading the stream back for the screen (`last`) stays here."""
    STREAM = f"dgo:flow:{SERVICE}"

    def __init__(self):
        self._r, self._read_error = None, None

    @property
    def published(self) -> int:
        return _flowpub.stats()["sent"] if _flowpub is not None else 0

    @property
    def error(self) -> str | None:
        if _flowpub is None:
            return "the office's publisher is not mounted (/opt/dgo/flowpub.py)"
        return _flowpub.stats()["last_error"] or self._read_error

    def _redis(self):
        if self._r is None:
            import redis
            self._r = redis.Redis(host=os.environ.get("REDIS_HOST_INTERNAL", "redis"), port=6379,
                                  password=os.environ.get("REDIS_PASSWORD") or None, decode_responses=True,
                                  socket_timeout=5, socket_connect_timeout=5)
        return self._r

    def publish(self, type_: str, title: str, data: dict | None = None, link: str = "") -> None:
        if _flowpub is not None:
            _flowpub.emit(SERVICE, type_, title, data or {}, link)

    def last(self, n: int) -> list[dict]:
        try:
            rows = self._redis().xrevrange(self.STREAM, count=max(1, min(500, n)))
            self._read_error = None
        except Exception as e:                                   # noqa: BLE001
            self._read_error = f"{type(e).__name__}: {e}"[:200]
            return []
        out = []
        for eid, f in rows:
            try:
                data = json.loads(f.get("data") or "{}")
            except ValueError:
                data = f.get("data")
            out.append({"id": eid, "type": f.get("type", ""), "title": f.get("title", ""),
                        "at": f.get("at", ""), "link": f.get("link", ""), "data": data})
        return out


FLOW = Flow()
LINK = "#/m/domain-internic/"


def _safe(fn, *a, **kw) -> dict:
    """Every op answers a dict; a browser fault is a STATE, never a 500 that hides which one."""
    try:
        res = fn(*a, **kw)
        return res if isinstance(res, dict) else {"ok": True, "data": res}
    except browser_session.SessionError as e:
        return {"ok": False, "state": e.state, "error": e.message, "detail": e.detail}
    except Exception as e:                                       # noqa: BLE001
        log.exception("op failed")
        return {"ok": False, "state": "unknown_error", "error": f"{type(e).__name__}: {e}"[:300]}


async def _body(request: Request) -> dict:
    try:
        b = await request.json()
        return b if isinstance(b, dict) else {}
    except ValueError:
        return {}


def _norm(domain: str) -> str:
    return (domain or "").strip().rstrip(".").lower()


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": SERVICE}


def _provider_card() -> dict:
    """provider.json: what this app bridges, its kind (external | engine) and its access ladder, measured
    (context/dgo/provider-apps.md). A missing or broken card is an empty one, never a failed /ops."""
    try:
        return json.loads((Path(__file__).parent / "provider.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@app.get("/ops")
def ops():
    s = portal.SCRIPTS[PORTAL]
    card = _provider_card()
    return {"ok": True, "service": SERVICE, "interface": INTERFACE, "provider": PORTAL,
            "for": card.get("for") or "domains", "kind": card.get("kind") or "external",
            "ladder": card.get("ladder") or [],
            "name": s.get("name"), "origin": s.get("origin"), "access": "browser",
            "capabilities": {"write_dns": True, "list_zones": True, "registrar": True, "via_browser": True,
                             "signs_in": True, "mail_code": bool(login.MAIL_CONNECTION)},
            "ops": OPS}


@app.get("/api/state")
def api_state():
    if login.busy():
        # a sign-in is filling the shared tab: reading the portal's state would navigate it under the fill
        return {"ok": True, "busy": True, "session": {"authenticated": False, "state": "busy",
                                                      "reason": "a sign-in is running"},
                "credential": {}, "write": portal.write_state(PORTAL), "registry": rdap.brief()}

    def _state():
        st = portal.state(PORTAL)
        return {"ok": True, "portal": portal.describe(PORTAL), "session": st,
                "browser": browser_session.available(), "credential": login.configured(),
                "write": portal.write_state(PORTAL), "mail_connection": bool(login.MAIL_CONNECTION),
                "flow": {"published": FLOW.published, "error": FLOW.error}, "registry": rdap.brief()}
    return _safe(_state)


@app.post("/api/login")
async def api_login():
    return _say_login(await run_in_threadpool(_safe, login.sign_in))


def _say_login(res: dict) -> dict:
    if res.get("ok") and not res.get("already_signed_in"):
        FLOW.publish("login.ok", "הלשכה התחברה לפורטל אינטרניק" + (" (עם קוד מהמייל)" if res.get("mail_code") else ""),
                     {"mail_code": bool(res.get("mail_code")), "seconds": res.get("seconds")}, LINK)
    elif not res.get("ok"):
        FLOW.publish(f"login.{res.get('state') or 'failed'}", f"הכניסה לאינטרניק נעצרה: {res.get('reason') or res.get('state')}",
                     {"state": res.get("state")}, res.get("live_view") or LINK)
    return res


@app.post("/api/connect")
async def api_connect():
    return await run_in_threadpool(_safe, portal.connect_check, PORTAL)


def _registry_said(type_: str, title: str, data: dict | None = None) -> None:
    FLOW.publish(type_, title, data, LINK)


def read_domains() -> dict:
    """The panel's list, and beside each row what its REGISTRY says (rdap.py, DGO-4364): the panel showed
    knesset.cloud on sitesdepot while the registrar had held it for 42 hours."""
    return rdap.attach(portal.read_domains(PORTAL), _registry_said)


@app.get("/api/domains")
async def api_domains():
    return await run_in_threadpool(_safe, read_domains)


@app.get("/api/registry")
async def api_registry(fresh: int = 0):
    """The last registry round as kept, or (fresh=1) a round now over the panel's last list — no browser."""
    if fresh:
        return await run_in_threadpool(_safe, rdap.check, None, _registry_said)
    return _safe(rdap.last)


@app.post("/api/registry/verified")
async def api_registry_verified(request: Request):
    """The registrant's e-mail of a domain was verified: a person's word, so taken from ONE door, the office's own
    shell (the CLI inside this container), as a consent is (api_records)."""
    body = await _body(request)
    if (request.client.host if request.client else "") not in LOOPBACK:
        return {"ok": False, "state": "refused",
                "error": "a verification is recorded at the office that runs domain-internic: "
                         "./dgo domain-internic registrant-verified <domain> --by \"<who>: <how>\""}
    # in the threadpool: the mark waits for a running round's lock, and the event loop (/healthz too) must not
    return await run_in_threadpool(_safe, rdap.mark_verified, body.get("domain") or "", body.get("by") or "",
                                   _registry_said)


# ── the registry once a day (DGO-4364) ─────────────────────────────────────────────────────────────────────────────
# Over the panel's list as the last `domains` read kept it: the round reads RDAP only and never drives the shared
# browser, so it runs when nobody is there. A new domain joins it at the next `domains` read.
REGISTRY_EVERY_S = int(os.environ.get("DOMAIN_INTERNIC_REGISTRY_EVERY_S", str(24 * 3600)))
REGISTRY_TICK_S = 600


def _registry_loop() -> None:
    time.sleep(60)
    while True:
        try:
            if rdap.due(REGISTRY_EVERY_S):
                rdap.check(None, _registry_said)
        except Exception:                               # the loop outlives any one round
            log.exception("registry: a round failed")
        time.sleep(REGISTRY_TICK_S)


@app.on_event("startup")
def _start_registry_loop() -> None:
    threading.Thread(target=_registry_loop, name="registry-daily", daemon=True).start()


@app.get("/api/zones/{domain}")
async def api_zone(domain: str):
    return await run_in_threadpool(_safe, portal.read_zone, PORTAL, _norm(domain))


@app.get("/api/write-state")
def api_write_state():
    return _safe(portal.write_state, PORTAL)


def write_record(body: dict) -> dict:
    """One record write and its consequences — the provider's half of what the generic app's
    `_portal_written` did: the consent decides the gate, a read-back success marks the action."""
    action = (body.get("action") or "create").strip().lower()
    domain = _norm(body.get("domain") or "")
    if not domain:
        return {"ok": False, "state": "invalid", "error": "חסר domain"}
    consented_by = (body.get("consented_by") or "").strip() or None
    # an update names its record: no default to the apex (the second reader of EXX-29)
    rec = {"domain": domain, "type": (body.get("type") or "A").upper(),
           "name": body.get("name") or ("" if action == "update" else "@"),
           "value": body.get("value") if body.get("value") is not None else body.get("content"),
           "ttl": body.get("ttl"),
           # update: which record of that name and type, by its value now, when the zone holds more than one
           "from": body.get("from")}
    if action == "create_set":                                  # several records, one save (DGO-2614)
        rec = {"domain": domain, "records": body.get("records")}
    res = portal.run_write(PORTAL, action, rec, None, bool(consented_by))
    if action in KEPT_ACTIONS and browser_unavailable(res):
        # a kept write tried again and the browser still away: no event, the list keeps it (retry_kept)
        return res if body.get("_kept") else keep(body, res)
    if body.get("_kept") and signed_out(res):
        return res                      # nobody waits at a kept write: retry_kept signs in, or says it failed
    # only a write that CHANGED the zone and whose guard RAN vouches for the writer: a record that was
    # already there proves nothing, and an "unavailable" guard showed nothing (DGO-1032's third reader)
    # …and a set vouches for writing several rows at once only when it did: the rest may have been there already
    if res.get("ok") and not res.get("unchanged") and consented_by and res.get("guard") == "checked" \
            and (action != "create_set" or (res.get("written") or 0) > 1) \
            and not portal.verified(PORTAL, action):
        portal.mark_verified(PORTAL, action, consented_by, res.get("record") or {"records": res.get("records")})
        res = {**res, "marked_verified": True}
    who = f" · באישור {consented_by}" if consented_by else ""
    if res.get("ok") and not res.get("unchanged"):
        rows = res.get("records") or [res.get("record") or rec]
        what = f"{rec['type']} {rec['name']} ב-{domain} נכתבה" if len(rows) == 1 else f"{len(rows)} רשומות ב-{domain} נכתבו"
        FLOW.publish(f"record.{action.partition('_')[0]}d", f"{what} בפורטל{who}",
                     {"domain": domain, "record": rows[0] if len(rows) == 1 else rows, "consented_by": consented_by}, LINK)
    elif not res.get("ok"):
        what = f"{rec['type']} {rec['name']}" if "type" in rec else "כמה רשומות"
        FLOW.publish(f"record.{action.partition('_')[0]}_failed", f"{what} ב-{domain}: {res.get('error') or res.get('state')}",
                     {"domain": domain, "state": res.get("state"), "saved": res.get("saved")}, LINK)
    return res


# ── a create the browser cannot do now is this app's to keep (DGO-3209) ─────────────────────────────────────────
# The office has one browser, and while its machine is loaded it does not answer: on 2026-12-10 six rounds found it
# «not connected → starved → DevTools 502» at HP load 23–45, the caller heard «failed» and had to try again by hand,
# and knesset.cloud stayed on InterNIC's parking page meanwhile (issues/a-dns-record-at-internic-waits-on-…). Now
# such a create is KEPT here with its body and its consent, answered «kept», and finished by this app when the
# browser answers — its record.* event in the flow as any write's. A retried create writes no second row: the
# writer reads the zone first and answers «unchanged» for the same record, «conflict» for a clash. An UPDATE is
# never kept: it needs a person's consent every time (portal.CONSENT_EVERY_TIME), and a change to what serves
# traffic landing hours after that consent is not what was consented. One uvicorn process runs this app (Dockerfile:
# no --workers), so one loop retries, and the browser's own lock (browser_session.driving) puts it in line with any
# caller's write.
KEPT_ACTIONS = {"create"}
KEPT_FILE = Path(os.environ.get("DOMAINS_STATE_DIR", "/data")) / "kept-writes.json"
KEPT_RETRY_S = int(os.environ.get("DOMAINS_KEPT_RETRY_S", "60"))
KEPT_MAX_S = 24 * 3600
_KEPT_LOCK = threading.Lock()


def browser_unavailable(res: dict) -> bool:
    """The browser was not there to do it — a SessionError of state unknown_error or timeout, as connect_check
    reads it («browser_unavailable») — and nothing was saved: a write that may have happened is never kept."""
    return not res.get("ok") and res.get("state") in ("unknown_error", "timeout") and not res.get("saved")


def signed_out(res: dict) -> bool:
    """The browser answered and the portal wants its sign-in — seen before anything was saved."""
    return not res.get("ok") and res.get("state") in ("needs_human_login", "session_expired") and not res.get("saved")


def kept() -> list[dict]:
    try:
        rows = json.loads(KEPT_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return rows if isinstance(rows, list) else []


def _save_kept(rows: list[dict]) -> None:
    KEPT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = KEPT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(KEPT_FILE)


def keep(body: dict, res: dict) -> dict:
    row = {"id": f"w{time.time_ns()}", "at": int(time.time()), "tries": 0,
           "body": {k: v for k, v in body.items() if k != "_kept"}, "why": res.get("error") or res.get("state")}
    with _KEPT_LOCK:
        _save_kept(kept() + [row])
    b = row["body"]
    FLOW.publish(f"record.{b.get('action') or 'create'}_kept",
                 f"{(b.get('type') or 'A').upper()} {b.get('name') or '@'} ב-{_norm(b.get('domain') or '')}: הדפדפן אינו "
                 f"זמין — נשמרה, ותיכתב כשיענה", {"kept": row["id"], "why": row["why"]}, LINK)
    return {**res, "ok": False, "state": "kept", "kept": row["id"], "was": res.get("error"),
            "error": "הדפדפן של הלשכה אינו זמין עכשיו — הרשומה נשמרה כאן ותיכתב כשהוא יענה (record.created בזרימה)"}


def _kept_failed(row: dict, why: str, state: str) -> None:
    b = row.get("body") or {}
    FLOW.publish(f"record.{b.get('action') or 'create'}_failed",
                 f"{(b.get('type') or 'A').upper()} {b.get('name') or '@'} ב-{_norm(b.get('domain') or '')}: {why}",
                 {"kept": row["id"], "state": state}, LINK)


def _mark_kept(ids: set, change) -> None:
    with _KEPT_LOCK:
        now = kept()
        for r in now:
            if r.get("id") in ids:
                change(r)
        _save_kept(now)


# a sign-in that stopped on something of the moment, with nothing sent to the portal: the next round tries again
SIGN_IN_WAITS = ("unknown_error", "timeout", "busy", "credential_plane_unreachable")
SIGN_IN_PAUSE_S = 300           # …but not the next minute: a portal opened every minute all day is a portal that blocks
_SIGN_IN_AGAIN = {"at": 0.0}


def retry_kept() -> dict:
    """One round over the kept writes, oldest first. A browser still away ends the round, the write kept for the
    next one; a write done or refused for any other reason leaves the list (write_record published its event);
    one kept past KEPT_MAX_S leaves it as failed, said in the flow.

    A portal that is signed out gets ONE sign-in for everything kept behind it (DGO-4746: digitaloffice.org.il's
    records were dropped the moment the browser came back, because the session had ended meanwhile). The portal's
    form is sent at most once per kept write, whatever the answer was: every row waiting is marked on disk BEFORE
    the form goes, and a row so marked that meets a signed-out portal again leaves the list as failed. The registrar
    locks an account that guesses."""
    done = []
    if time.time() < _SIGN_IN_AGAIN["at"]:
        return {"ok": True, "done": done, "kept": len(kept())}
    with _KEPT_LOCK:
        rows = kept()
    for row in rows:
        if time.time() - row.get("at", 0) > KEPT_MAX_S:
            _kept_failed(row, "הדפדפן לא ענה יממה — לא נכתבה", "expired")
            done.append(row["id"])
            continue
        body = {**(row.get("body") or {}), "_kept": row["id"]}
        res = _safe(write_record, body)
        if signed_out(res) and not row.get("form_sent"):
            def spent():
                _mark_kept({r["id"] for r in rows}, lambda r: r.update(form_sent=True))
                for r in rows:
                    r["form_sent"] = True
            res = _safe(login.sign_in, None, spent)
            # an answer that does not say whether the form was sent is a fault of ours in the middle: never repeated
            waits = not res.get("ok") and res.get("state") in SIGN_IN_WAITS and "form_sent" in res
            if waits:
                _SIGN_IN_AGAIN["at"] = time.time() + SIGN_IN_PAUSE_S
            else:
                _say_login(res)
            if res.get("ok"):
                res = _safe(write_record, body)
            elif not waits:
                res = {**res, "stopped": True}
            else:
                res = {"ok": False, "state": "unknown_error"}       # as a browser still away: kept, counted, quiet
        if signed_out(res) or res.get("stopped"):
            # they all wait behind the same door: one refusal answers for every one of them, and for one kept since
            for r in kept():
                if r["id"] not in done:
                    _kept_failed(r, f"הפורטל מנותק והכניסה אליו נעצרה ({res.get('state')}) — לא נכתבה",
                                 res.get("state") or "signed_out")
                    done.append(r["id"])
            break
        if browser_unavailable(res):
            _mark_kept({row["id"]}, lambda r: r.update(tries=int(r.get("tries") or 0) + 1, last=int(time.time())))
            break
        done.append(row["id"])
    if done:
        with _KEPT_LOCK:
            _save_kept([r for r in kept() if r.get("id") not in done])
    return {"ok": True, "done": done, "kept": len(kept())}


def _kept_loop() -> None:
    while True:
        time.sleep(KEPT_RETRY_S)
        try:
            if kept():
                retry_kept()
        except Exception:                               # the loop outlives any one round
            log.exception("kept writes: a round failed")


@app.on_event("startup")
def _start_kept_loop() -> None:
    threading.Thread(target=_kept_loop, name="kept-writes", daemon=True).start()


@app.get("/api/kept")
def api_kept():
    """The creates kept until the browser answers (DGO-3209): when, how many tries, why."""
    return {"ok": True, "kept": [{k: r.get(k) for k in ("id", "at", "tries", "last", "why")} |
                                 {"record": {k: (r.get("body") or {}).get(k) for k in ("domain", "type", "name", "value")}}
                                 for r in kept()]}


LOOPBACK = {"127.0.0.1", "::1"}


@app.post("/api/records")
async def api_records(request: Request):
    """A consent is taken from ONE door: a call made inside this container — the CLI, piped in by the
    office's own shell (hooks/ → cli.py → 127.0.0.1). Every other caller (a container on the network, a
    linked office through its door, a screen) is no person this app can see, so a `consented_by` it sends
    is dropped, and a write the office never watched is refused by name (the second reader of DGO-1473:
    the body's word alone would have let any caller unlock every later write)."""
    body = await _body(request)
    if body.get("consented_by") and (request.client.host if request.client else "") not in LOOPBACK:
        body = {k: v for k, v in body.items() if k != "consented_by"}
        body["_consent_dropped"] = True
    res = await run_in_threadpool(_safe, write_record, body)
    if body.get("_consent_dropped") and res.get("state") == "needs_verification":
        res = {**res, "how": "the first write of an action is consented at the office that runs domain-internic: "
                             f"./dgo domain-internic add-record{'s' if body.get('action') == 'create_set' else ''} … "
                             "--consent \"<who>: <why>\""}
    return res


@app.post("/api/run")
async def api_run(request: Request):
    b = await _body(request)
    return await run_in_threadpool(_safe, portal.run, PORTAL, b.get("operation") or "", b.get("params") or {})


@app.get("/api/verified")
def api_verified(action: str = "create"):
    return {"ok": True, "action": action, "verified": portal.verified(PORTAL, action)}


@app.get("/api/flow")
def api_flow(n: int = 20):
    return {"ok": True, "stream": Flow.STREAM, "events": FLOW.last(n),
            "published": FLOW.published, "error": FLOW.error}


@app.post("/api/selftest")
def api_selftest():
    """The zone editor (browser_ops.py) against the generic app's fixture panel, through the REAL
    browser: read the table → add a record → see it → delete it → see it gone (moved from domains)."""
    import browser_ops
    if not browser_session.available().get("available"):
        return {"ok": False, "state": "browser_unavailable", "error": "הדפדפן של הלשכה אינו זמין"}
    s = browser_session.shared()
    origin = os.environ.get("DOMAINS_FIXTURE_URL", "http://domains:8980/internal/fixture/panel")
    editor = browser_ops.ZoneEditor(s, origin, learned={})
    stamp = str(int(time.time()))
    out: dict = {"origin": origin, "steps": {}, "learned": {}}
    try:
        s.open(origin)
        before = editor.records("example.co.il")
        out["steps"]["read"] = {"ok": True, "records": [r.get("content") for r in before]}
        created = editor.add_record("example.co.il", {"type": "TXT", "name": "bina-selftest",
                                                      "content": f"ok-{stamp}", "ttl": 300})
        out["steps"]["write"] = {"ok": True, "record": created.get("record")}
        out["steps"]["delete"] = editor.delete_record("example.co.il", {"type": "TXT", "content": f"ok-{stamp}"})
        after = editor.records("example.co.il")
        out["steps"]["verify_gone"] = {"ok": not any(r.get("content") == f"ok-{stamp}" for r in after)}
        out.update(learned=editor.learned, trace=editor.trace,
                   ok=all(step.get("ok") for step in out["steps"].values()))
    except browser_session.SessionError as e:
        out.update({"ok": False, "state": e.state, "error": e.message, "trace": editor.trace})
    except Exception as e:                                       # noqa: BLE001 — a state, never a bare 500
        out.update({"ok": False, "state": "unknown_error", "error": f"{type(e).__name__}: {e}"[:300],
                    "trace": editor.trace})
    return out


@app.get("/")
def index():
    """Relative URLs only: the console embeds this at /a/domain-internic/ and injects `<base href>`."""
    return FileResponse(_STATIC / "index.html")


app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")
