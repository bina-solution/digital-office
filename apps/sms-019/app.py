"""sms-019 — «019sms», the office's SMS client for the Israeli provider 019 (019sms.co.il).

A provider app (context/dgo/provider-apps.md): everything that is 019's lives in sms019.py; this file is the
office's side of it. Its four channels (context/dgo/build-your-first-app.md, «The four channels»):

  ui    the console tile /a/sms-019/ (static/): is the key set and checked, the balance, the last messages,
        sending, reports, contact lists, the blacklist, WhatsApp and settings — each screen has its address
  cli   ./dgo 019sms <verb> (hooks/ -> cli.py, run inside this container against 127.0.0.1)
  api   the ops below; every answer is {"ok": true, "op": …, "data": …} or {"ok": false, "error": …}
  flow  dgo:flow:sms-019 on the office redis: message.sent / .failed / .test / .delivered / .undelivered /
        .no_receipt, account.*, campaign.*, list.*, blacklist.*, sender.*, birthday.*, whatsapp.*, otp.* — a number masked, never a text, never a token

  GET  /ops                     who this is: interface, provider, ladder, ops
  GET  /api/status[?check=1]    the credential (set? which fields?), its last check, the balance
  POST /api/send                {phone, text, ref?, caller?, idempotency_key?, test?} — ONE SMS to ONE number
  GET  /api/history             ?n=&phone=&state=&ref= — what was sent, newest first
  GET  /api/messages/{id}       one message, with its delivery report
  POST /api/dlr/refresh         ask 019 now for the delivery reports still missing
  …and the personal area (balance, campaigns, reports, lists, blacklist, senders, birthday, sub-accounts,
  WhatsApp, one-time codes): area.py, ROUTES.

A POST is taken only as same-origin JSON (_foreign below): a page of another site cannot make this app send.

THE CREDENTIAL. The row `sms-019-api` of «חיבורים ומפתחות» (app.json contributes.connection_providers) holds
the API token, the 019 user name and the approved sender name. It is LEASED from the credential plane at the
moment of each call (POST /api/broker/lease, under this container's identity — connections[] grants it), held
in locals for that call and dropped: never in .env, an argument, a log, a file, an answer or the stream.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import area
import sms019
from area import CredentialError
from store import FINAL, Store, now_iso

log = logging.getLogger("sms-019")

APP_ID = "sms-019"
CONNECTION = "sms-019-api"
ENV_TOKEN, ENV_USER, ENV_SENDER = "SMS019_API_TOKEN", "SMS019_USERNAME", "SMS019_SENDER"
ENV_PASSWORD = "SMS019_PASSWORD"                # used only where there is no token (msg 3595)
INTERFACE = "sms.v1"
OPS = ["ops", "status", "send", "history", "message", "dlr"] + list(dict.fromkeys(r[2] for r in area.ROUTES))
#: one request's body: 500 messages of 1005 characters fit; /api/send keeps its own 64 KB
BODY_MAX, SEND_BODY_MAX = 4 * 1024 * 1024, 64 * 1024
LINK = "#/m/sms-019/"
HERE = Path(__file__).parent
STATIC = HERE / "static"
CHECK_TTL_S = 300
#: how long after sending we keep asking 019 for a delivery report (its DLR range is one week)
DLR_WINDOW = timedelta(days=3)

sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub                   # the office's ONE flow.v1 publisher (platform-base/redis)
except ImportError:
    _flowpub = None


# ── the credential: leased per call, never kept ────────────────────────────────────────────────────────
def _self_container_id() -> str:
    """Our own container id, the broker's second factor (platform-base/connections/identity.py), read out of
    mountinfo as apps/browser42/group-manager.py does."""
    for path, marker in (("/proc/self/mountinfo", "/containers/"), ("/proc/self/cgroup", "/docker/")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    i = line.find(marker)
                    while i != -1:
                        c = line[i + len(marker):i + len(marker) + 64]
                        if len(c) == 64 and all(ch in "0123456789abcdef" for ch in c):
                            return c
                        i = line.find(marker, i + 1)
        except OSError:
            continue
    return ""


def lease_from_vault() -> dict:
    """{ENV: value} of the row `sms-019-api`, leased now. Raises CredentialError naming what went wrong."""
    url = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/") + "/api/broker/lease"
    headers = {"Content-Type": "application/json"}
    ident = _self_container_id()
    if ident:
        headers["X-Conn-Container"] = ident
    body = json.dumps({"service": APP_ID, "connections": [CONNECTION]}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers, method="POST"),
                                    timeout=10) as r:
            doc = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise CredentialError("vault_refused", f"the credential plane refused the lease (HTTP {e.code})") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise CredentialError("vault_unreachable", f"the credential plane did not answer: {type(e).__name__}") from None
    return doc.get("env") or {}


# ── the service ────────────────────────────────────────────────────────────────────────────────────────
class Service(area.Area):
    """Everything the four channels do, without HTTP: the handler below and the tests both drive this.
    `lease` and `transport` are injectable — a test hands in a fake vault and a fake 019."""
    ENV_SENDER = ENV_SENDER

    def __init__(self, store: Store, lease=lease_from_vault, transport=None, api_url: str = sms019.API_URL,
                 test_url: str = sms019.TEST_URL, emit=None):
        self.store, self._lease, self._transport = store, lease, transport
        self.api_url, self.test_url = api_url, test_url
        self._emit = emit
        self._mode_file = Path(str(getattr(store, "path", "") or "")).parent / "auth-mode" if getattr(store, "path", None) else None
        self._by_password = self._remembered()    # set by check(): 019 refused the token and took the password
        self._check: dict = {}                    # the last check: {ok, at, state, error, balance} — no secret
        self._check_lock = threading.Lock()
        self._dlr: dict = {"at": None, "asked": 0, "updated": 0, "error": None}

    # the stream
    def emit(self, type_: str, title: str, data: dict) -> None:
        if self._emit is not None:
            self._emit(type_, title, data)
        elif _flowpub is not None:
            _flowpub.emit(APP_ID, type_, title, data, LINK)

    # the credential
    def _credential(self) -> tuple[dict, list[str]]:
        """(env, missing fields). Never returned to a caller as is."""
        env = self._lease() or {}
        missing = [k for k in (ENV_USER, ENV_TOKEN, ENV_SENDER) if not str(env.get(k) or "").strip()]
        if ENV_TOKEN in missing and str(env.get(ENV_PASSWORD) or "").strip():
            missing.remove(ENV_TOKEN)
        return env, missing

    def _client(self, env: dict, by_password: bool | None = None) -> sms019.Client:
        """The token's client — or the password's, where a check found that 019 takes only that (msg 3603)."""
        pw = str(env.get(ENV_PASSWORD) or "").strip()
        use_pw = (self._by_password if by_password is None else by_password) and bool(pw)
        return sms019.Client(env[ENV_USER].strip(), "" if use_pw else str(env.get(ENV_TOKEN) or "").strip(),
                             transport=self._transport, api_url=self.api_url, test_url=self.test_url, password=pw)

    def credential_view(self) -> dict:
        """What the screen may show of the credential: which fields are set, the user name and the sender —
        never the token, not even masked."""
        try:
            env, missing = self._credential()
        except CredentialError as e:
            return {"connection": CONNECTION, "set": False, "state": e.state, "error": e.message, "missing": []}
        return {"connection": CONNECTION, "set": not missing, "state": "set" if not missing else "incomplete",
                "missing": missing, "username": (env.get(ENV_USER) or "").strip() or None,
                "sender": (env.get(ENV_SENDER) or "").strip() or None, "token_set": bool(str(env.get(ENV_TOKEN) or "").strip()),
                "password_set": bool(str(env.get(ENV_PASSWORD) or "").strip())}

    # which of the two 019 takes outlives a restart: one word beside the database, never a secret
    def _remembered(self) -> bool:
        try:
            return bool(self._mode_file) and self._mode_file.read_text().strip() == "password"
        except OSError:
            return False

    def _remember(self) -> None:
        try:
            if self._mode_file:
                self._mode_file.write_text("password" if self._by_password else "token")
        except OSError as e:
            log.warning("auth mode not kept: %s", type(e).__name__)

    def check(self, force: bool = False) -> dict:
        """Prove the key: a balance request (it sends nothing and costs nothing). Cached CHECK_TTL_S."""
        with self._check_lock:
            fresh = self._check and time.time() - self._check.get("_t", 0) < CHECK_TTL_S
            if fresh and not force:
                return {k: v for k, v in self._check.items() if not k.startswith("_")}
            was = self._check.get("ok")
            try:
                env, missing = self._credential()
                if missing:
                    raise CredentialError("credential_missing", "missing in «חיבורים ומפתחות»: " + ", ".join(missing))
                token, pw = (str(env.get(k) or "").strip() for k in (ENV_TOKEN, ENV_PASSWORD))
                tried, known = None, self._by_password and not force     # known: a timer keeps what worked
                if not known:
                    self._by_password = False
                try:
                    bal = self._client(env, known).balance()
                except sms019.ProviderError as e:
                    # the token was refused and there is a password: ONE try of it, and only when a person asked for
                    # the check - a timer that repeats a wrong password could lock the account (msg 3603)
                    if not (force and token and pw and e.state == "auth_failed"):
                        raise
                    try:
                        bal = self._client(env, True).balance()
                        self._by_password = True
                    except sms019.ProviderError as p:
                        tried = {"state": p.state, "error": p.message, "provider_status": p.code}
                        res = {"ok": False, "state": e.state, "error": e.message, "balance": None,
                               "provider_status": e.code, "password": tried}
                if tried is None:
                    res = {"ok": True, "state": "ok", "error": None, "balance": bal,
                           "by": "password" if self._by_password or not token else "token"}
            except CredentialError as e:
                res = {"ok": False, "state": e.state, "error": e.message, "balance": None}
            except sms019.ProviderError as e:
                res = {"ok": False, "state": e.state, "error": e.message, "balance": None,
                       "provider_status": e.code}
            res["at"] = now_iso()
            if res["ok"]:
                self._remember()
            self._check = {**res, "_t": time.time()}
        if res["ok"] and was is not True:
            self.emit("account.ok", "019: המפתח נבדק ותקין", {"balance": (res["balance"] or {}).get("sms")})
        elif not res["ok"] and was is not False and res["state"] not in ("credential_missing",):
            self.emit("account.failed", f"019: בדיקת המפתח נכשלה — {res['state']}", {"state": res["state"]})
        return res

    def status(self, force: bool = False) -> dict:
        return {"credential": self.credential_view(), "check": self.check(force=force),
                "counts": self.store.counts(), "dlr": dict(self._dlr),
                "flow": (_flowpub.stats() if _flowpub is not None else {"error": "publisher not mounted"})}

    # sending
    def send(self, phone: str, text: str, ref: str = "", caller: str = "", idempotency_key: str = "",
             test: bool = False, source: str = "", sensitive: bool = False) -> tuple[int, dict]:
        """(http status, answer). ONE message to ONE number. Input errors are refused before anything is kept;
        every attempt that reached the point of sending is kept and published, failed or not."""
        if idempotency_key:
            prior = self.store.by_key(idempotency_key)
            if prior:
                return 200, {"ok": True, "op": "send", "data": prior, "duplicate": True}
        try:
            number = sms019.normalize_phone(phone)
            body = sms019.check_message(text)
        except ValueError as e:
            return 400, {"ok": False, "op": "send", "state": "bad_input", "error": str(e)}
        # a text that opens something (a sign-in code) is never kept: not in the history, the screen or an answer
        rec = {"phone": number, "text": "•••" if sensitive else body, "caller": (caller or "")[:80] or None, "ref": (ref or "")[:200] or None,
               "idempotency_key": idempotency_key or None, "test": bool(test)}
        try:
            env, missing = self._credential()
            if missing:
                raise CredentialError("credential_missing", "missing in «חיבורים ומפתחות»: " + ", ".join(missing))
            source = sms019.check_source(source or env[ENV_SENDER])   # another sender for one message: 019 takes verified ones only
            client = self._client(env)
        except CredentialError as e:
            return self._failed(rec, e.state, e.message, None, 409 if e.state == "credential_missing" else 503)
        except ValueError as e:
            return self._failed(rec, "bad_source", str(e), None, 409)
        except sms019.ProviderError as e:
            return self._failed(rec, e.state, e.message, e.code, 409)
        rec["source"] = source
        try:
            mid = self.store.add(state="sending", **rec)["id"]
        except sqlite3.IntegrityError:                  # the same key, a moment ago, on another thread: sent once
            return 200, {"ok": True, "op": "send", "data": self.store.by_key(idempotency_key), "duplicate": True}
        try:
            res = client.send(number, body, source, external_id=mid, test=test)
        except sms019.ProviderError as e:
            http = {"unreachable": 503, "rate_limited": 429}.get(e.state, 502)
            saved = self.store.update(mid, state="failed", error=e.message, provider_status=e.code)
            self._publish_failed(saved, e.state)
            return http, {"ok": False, "op": "send", "state": e.state, "error": e.message, "data": saved}
        saved = self.store.update(mid, state="test" if test else "sent", shipment_id=res["shipment_id"])
        data = self._event_data(saved)
        if test:
            self.emit("message.test", f"019: בדיקת שליחה ל-{sms019.mask_phone(number)} (לא נשלח)", data)
        else:
            self.emit("message.sent", f"019: נשלח SMS ל-{sms019.mask_phone(number)}", data)
        return 200, {"ok": True, "op": "send", "data": saved}

    def _failed(self, rec: dict, state: str, message: str, code, http: int) -> tuple[int, dict]:
        saved = self.store.add(state="failed", error=message, provider_status=code, **rec)
        self._publish_failed(saved, state)
        return http, {"ok": False, "op": "send", "state": state, "error": message, "data": saved}

    def _publish_failed(self, rec: dict, state: str) -> None:
        self.emit("message.failed", f"019: שליחה ל-{sms019.mask_phone(rec['phone'])} נכשלה — {state}",
                  {**self._event_data(rec), "reason": state})

    @staticmethod
    def _event_data(rec: dict) -> dict:
        """What the stream may carry: ids and states, the number masked, never the text."""
        return {"id": rec["id"], "phone": sms019.mask_phone(rec["phone"]), "ref": rec.get("ref"),
                "caller": rec.get("caller"), "shipment_id": rec.get("shipment_id"), "state": rec.get("state"),
                "test": bool(rec.get("test")), "provider_status": rec.get("provider_status")}

    # delivery reports
    def refresh_dlr(self) -> dict:
        """Ask 019 for the reports of every message still waiting for one (younger than DLR_WINDOW)."""
        since = datetime.now(timezone.utc) - DLR_WINDOW
        waiting = self.store.awaiting_receipt(since.strftime("%Y-%m-%dT%H:%M:%SZ"))
        out = {"at": now_iso(), "asked": len(waiting), "updated": 0, "error": None}
        if waiting:
            try:
                env, missing = self._credential()
                if missing:
                    raise CredentialError("credential_missing", "missing: " + ", ".join(missing))
                reports = []
                for i in range(0, len(waiting), 1000):     # 019: at most 1000 ids in one request
                    some = waiting[i:i + 1000]
                    first = min(datetime.strptime(m["send_at"] or m["at"], "%Y-%m-%dT%H:%M:%SZ").replace(
                        tzinfo=timezone.utc) for m in some)
                    reports += self._client(env).dlr([m["id"] for m in some], since=first)
            except (CredentialError, sms019.ProviderError) as e:
                out["error"] = getattr(e, "state", "error")
                self._dlr = out
                return out
            by_id = {m["id"]: m for m in waiting}
            for rep in reports:                       # several rows per id may come; the last one read wins
                m = by_id.get(rep["external_id"])
                if not m or rep["state"] == "pending":
                    continue
                saved = self.store.update(m["id"], state=rep["state"], dlr_status=rep["status"],
                                          dlr_text=rep["he"] or rep["en"], dlr_at=rep["date"],
                                          operator=rep["operator"] or None)
                by_id.pop(m["id"])
                out["updated"] += 1
                kind = {"delivered": ("message.delivered", "הגיע ליעד"),
                        "sent_no_receipt": ("message.no_receipt", "נשלח, ללא אישור מסירה")}.get(
                    rep["state"], ("message.undelivered", "לא הגיע ליעד"))
                self.emit(kind[0], f"019: SMS ל-{sms019.mask_phone(saved['phone'])} — {kind[1]}",
                          {**self._event_data(saved), "dlr_status": rep["status"]})
        self._dlr = out
        return out


# ── HTTP ───────────────────────────────────────────────────────────────────────────────────────────────
def _ops_doc() -> dict:
    try:
        provider = json.loads((HERE / "provider.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        provider = {}
    return {"app": APP_ID, "interface": INTERFACE, "provider": provider, "ops": OPS,
            "routes": ["GET /api/status", "POST /api/send", "GET /api/history", "GET /api/messages/{id}",
                       "POST /api/dlr/refresh", *[f"{m} {p}" for m, p, _, _ in area.ROUTES]]}


def _netloc(value: str) -> str:
    """host[:port] with the port a browser leaves out left out."""
    v = str(value or "").split(",")[0].strip().lower()
    u = urlparse(v if "://" in v else "//" + v)
    host = u.netloc
    return host[:host.rfind(":")] if host.endswith((":80", ":443")) else host


def _foreign(headers) -> str:
    """Why this POST is not same-origin JSON, or "". A form or a script of another site cannot send this content
    type without asking first (and this app answers no preflight), and a browser names the page in Origin. The
    console's proxy passes Origin on and replaces Host, so the address the browser used is traefik's
    X-Forwarded-Host. A caller inside the office network sends no Origin and needs JSON only."""
    if (headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
        return "the request must be application/json"
    if (headers.get("Sec-Fetch-Site") or "").lower() in ("cross-site", "same-site"):
        return "the request came from another site"
    origin = headers.get("Origin")
    if origin is not None:
        here = {_netloc(headers.get(h)) for h in ("Host", "X-Forwarded-Host")} - {""}
        if _netloc(origin) not in here or "://" not in origin:
            return "the request came from another site"
    return ""


def make_handler(svc: Service):
    class Handler(BaseHTTPRequestHandler):
        server_version = "sms-019"

        def log_message(self, fmt, *args):          # the path only: a query never carries a secret, but a
            log.info("%s %s", self.command, urlparse(self.path).path)   # phone in ?phone= stays out of logs

        def _json(self, code: int, doc: dict):
            raw = json.dumps(doc, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _file(self, path: Path, ctype: str):
            raw = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self, most: int) -> dict | None:
            """The JSON object, {} where there is none, or None where it is too big or not an object."""
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return None
            if n <= 0:
                return {}
            if n > most:
                self.close_connection = True
                return None
            try:
                doc = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return None
            return doc if isinstance(doc, dict) else None

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(u.query).items()}
            p = u.path
            if p == "/healthz":
                return self._json(200, {"ok": True})
            if p == "/ops":
                return self._json(200, {"ok": True, "op": "ops", "data": _ops_doc()})
            if p == "/api/status":
                return self._json(200, {"ok": True, "op": "status", "data": svc.status(force=q.get("check") == "1")})
            if p == "/api/history":
                try:
                    n = int(q.get("n") or 50)
                except ValueError:
                    return self._json(400, {"ok": False, "op": "history", "error": "n must be a number"})
                phone = q.get("phone") or ""
                if phone:
                    try:
                        phone = sms019.normalize_phone(phone)
                    except ValueError as e:
                        return self._json(400, {"ok": False, "op": "history", "error": str(e)})
                rows = svc.store.history(n=n, phone=phone, state=q.get("state") or "", ref=q.get("ref") or "")
                return self._json(200, {"ok": True, "op": "history", "data": rows})
            if p.startswith("/api/messages/"):
                rec = svc.store.get(p.rsplit("/", 1)[-1])
                if not rec:
                    return self._json(404, {"ok": False, "op": "message", "error": "no such message"})
                return self._json(200, {"ok": True, "op": "message", "data": rec})
            hit = area.dispatch(svc, "GET", p, q)
            if hit:
                return self._json(*hit)
            if p.startswith("/api/"):
                return self._json(404, {"ok": False, "error": f"no route {p}"})
            if p.endswith("/app.js"):
                return self._file(STATIC / "app.js", "text/javascript; charset=utf-8")
            # every other path is a screen of the page (/, /message/<id>, /history): the page routes by its URL
            return self._file(STATIC / "index.html", "text/html; charset=utf-8")

        def do_POST(self):
            p = urlparse(self.path).path
            why = _foreign(self.headers)
            if why:
                self.close_connection = True
                self._body(SEND_BODY_MAX)                # read and dropped, so the answer is not lost with the connection
                return self._json(403, {"ok": False, "state": "foreign_request", "error": why})
            if p == "/api/send":
                b = self._body(SEND_BODY_MAX) or {}
                code, doc = svc.send(b.get("phone") or "", b.get("text") or "", ref=str(b.get("ref") or ""),
                                     caller=str(b.get("caller") or ""),
                                     idempotency_key=str(b.get("idempotency_key") or ""),
                                     test=bool(b.get("test")), source=str(b.get("source") or ""),
                                     sensitive=bool(b.get("sensitive")))
                return self._json(code, doc)
            if p == "/api/dlr/refresh":
                return self._json(200, {"ok": True, "op": "dlr", "data": svc.refresh_dlr()})
            b = self._body(BODY_MAX)
            if b is None:
                return self._json(400, {"ok": False, "state": "bad_input", "error": "the body is not a JSON object, or is too big"})
            hit = area.dispatch(svc, "POST", p, b)
            if hit:
                return self._json(*hit)
            return self._json(404, {"ok": False, "error": f"no route {p}"})

    return Handler


def _dlr_loop(svc: Service, every: int) -> None:
    while True:
        time.sleep(every)
        try:
            svc.refresh_dlr()
        except Exception:                                    # noqa: BLE001 — the poller never dies
            log.exception("dlr refresh failed")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    data = Path(os.environ.get("SMS019_DATA_DIR", "/data"))
    data.mkdir(parents=True, exist_ok=True)
    svc = Service(Store(str(data / "sms.db")))
    svc.store.recover()
    every = int(os.environ.get("SMS019_DLR_POLL_SECONDS", "300") or 0)
    if every > 0:
        threading.Thread(target=_dlr_loop, args=(svc, every), daemon=True, name="dlr").start()
    port = int(os.environ.get("PORT", "8019"))
    log.info("sms-019 listening on :%d (dlr poll every %ss)", port, every or "-")
    ThreadingHTTPServer(("0.0.0.0", port), make_handler(svc)).serve_forever()


if __name__ == "__main__":
    main()
