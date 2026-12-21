"""office_bridge.py — the office's sign-in in front of Open WebUI. ASGI: it wraps the engine's own app.

WHY IT EXISTS. Open WebUI signs a person in from ONE header that must hold an e-mail
(WEBUI_AUTH_TRUSTED_EMAIL_HEADER). The office names a person by a USER NAME, and that is the only thing that
survives both ways in: this office's own edge sets the whole X-authentik-* family, but a request that crossed a
link — the owner opening the tile on the hub's console — arrives with the family removed and one line written by the
link's door, `x-authentik-username` (apps/dgo-extend/link-proxy.py: another office's e-mail and groups are its
claims, not ours). Measured 2026-12-18: with the engine told to trust X-authentik-email, the tile opened on the
public console to «Your provider has not provided a trusted header» (HTTP 400).

WHAT IT DOES, to every request before the engine sees it:
  * removes a caller's own x-office-email / x-office-name — only this file writes them;
  * writes them from the office's user name: `<user>@<AI_OPENWEBUI_ACCOUNT_DOMAIN>` (a user name that is itself an
    e-mail stays as it is). One person is one Open WebUI account, by either way in;
  * keeps the ENGINE'S ADMIN to the container itself. The first account of an empty store is its admin (upstream's
    rule), an admin may add Functions — Python the server runs — and any container on the office's network can
    write a user-name header. So that first account is the CLI's own (AI_OPENWEBUI_CLI_ACCOUNT), made here on the
    loopback before anyone else is let in, and the CLI's name is honoured from the loopback only. Every person is
    a plain `user` (docker-compose.yml: DEFAULT_USER_ROLE): a forged header reaches a chat, never the server.

Standard library only; the engine is imported on the first request so the pure functions test without it.
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request

USER = b"x-authentik-username"
EMAIL = b"x-office-email"
NAME = b"x-office-name"
FORWARDED = b"x-forwarded-for"
DOMAIN = (os.environ.get("AI_OPENWEBUI_ACCOUNT_DOMAIN") or "office.internal").strip().lower()
CLI = (os.environ.get("AI_OPENWEBUI_CLI_ACCOUNT") or "dgo-cli").strip().lower()
MARK = os.environ.get("AI_OPENWEBUI_ADMIN_MARK") or "/app/backend/data/.office-admin"
PORT = os.environ.get("PORT") or "8080"
LOOPBACK = ("127.0.0.1", "::1")
PLAIN = re.compile(r"^[a-z0-9][a-z0-9._+\-]{0,63}\Z")
MAIL = re.compile(r"^[a-z0-9][a-z0-9._+\-]{0,63}@[a-z0-9][a-z0-9.\-]{0,180}\.[a-z]{2,24}\Z")
#: answered whoever asks, ready or not: the platform's health probe comes from another container
OPEN_PATHS = ("/health", "/health/db")

_engine = None
_ready = threading.Event()


def account(user):
    """The engine account of one office user → an e-mail, or "" when the name cannot be one."""
    u = (user or "").strip().lower()
    if PLAIN.match(u):
        return "%s@%s" % (u, DOMAIN)
    return u if MAIL.match(u) else ""


def rewrite(headers, client_host):
    """The request head as the engine must see it → (headers, the account written or "")."""
    out, user, relayed = [], "", False
    for k, v in headers:
        lk = k.lower()
        if lk in (EMAIL, NAME):
            continue                      # a caller's own: never believed
        if lk == USER:
            user = v.decode("latin-1")
        elif lk == FORWARDED:
            relayed = True
        out.append((k, v))
    mail = account(user)
    # the CLI's account is the engine's admin: only the container itself, speaking for itself, is the CLI
    if mail and mail == account(CLI) and (client_host not in LOOPBACK or relayed):
        mail = ""
    if mail:
        out.append((EMAIL, mail.encode("ascii")))
        out.append((NAME, user.strip().lower().encode("ascii")))
    return out, mail


def make_admin(tries=150, pause=2.0):
    """The CLI's account signs in on our own loopback until the engine answers; in an empty store that makes it the
    admin. The mark is written once it has, and holds the role the engine gave (an older store may have another).
    An engine that never lets the account in is said once, with the last reason — its own refusal, when it gave one."""
    body = json.dumps({"email": "", "password": ""}).encode()
    why = "no answer"
    for _ in range(tries):
        try:
            req = urllib.request.Request("http://127.0.0.1:%s/api/v1/auths/signin" % PORT, data=body, method="POST",
                                         headers={"Content-Type": "application/json", "X-authentik-username": CLI})
            with urllib.request.urlopen(req, timeout=15) as r:
                doc = json.loads(r.read().decode("utf-8", "replace"))
            if isinstance(doc, dict) and doc.get("token"):
                try:
                    with open(MARK, "w", encoding="utf-8") as fh:
                        fh.write(str(doc.get("role") or ""))
                except OSError:
                    pass                  # a store that cannot be written: ready for this run, asked again next start
                _ready.set()
                return True
            why = "the engine's answer carried no token"
        except urllib.error.HTTPError as e:      # the engine answered and refused: what it said is the reason
            try:
                with e:                          # the refusal is an open answer: closed here, try after try
                    said = e.read(1200).decode("utf-8", "replace")
            except Exception:                    # a body cut short or slow: the status alone is the reason, and
                said = ""                        # nothing raised in a handler may end this thread
            why = "HTTP %s: %s" % (e.code, said[:300])
        except Exception as e:                   # not listening yet, a timeout, an answer that is not JSON
            why = "%s: %s" % (type(e).__name__, e)
        time.sleep(pause)
    print("[ai-openwebui] the bridge's own account was never signed in: %s" % " ".join(why.split()),
          file=sys.stderr, flush=True)           # one line, whatever the body's own line breaks
    return False


async def _starting(scope, receive, send):
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.close", "code": 1013})
        return
    body = json.dumps({"detail": "ai-openwebui is starting: its own account is being made, try again in a moment"})
    await send({"type": "http.response.start", "status": 503,
                "headers": [(b"content-type", b"application/json"), (b"retry-after", b"5")]})
    await send({"type": "http.response.body", "body": body.encode()})


_kicked = threading.Lock()


def kick():
    """Once per process: a store whose admin was made is ready; an empty one gets its admin first."""
    if not _kicked.acquire(blocking=False):
        return
    if os.path.exists(MARK):
        _ready.set()
    else:
        threading.Thread(target=make_admin, name="office-admin", daemon=True).start()


async def app(scope, receive, send):
    global _engine
    if _engine is None:
        from open_webui.main import app as engine
        _engine = engine
    kind = scope.get("type")
    if kind == "lifespan":
        async def sent(message):
            if message.get("type") == "lifespan.startup.complete":
                kick()
            await send(message)
        await _engine(scope, receive, sent)
        return
    if kind in ("http", "websocket"):
        kick()                            # a server run without the lifespan protocol still gets its admin
        host = (scope.get("client") or ("", 0))[0]
        if not _ready.is_set() and host not in LOOPBACK and scope.get("path") not in OPEN_PATHS:
            await _starting(scope, receive, send)
            return
        headers, _mail = rewrite(scope.get("headers") or (), host)
        scope = dict(scope, headers=headers)
    await _engine(scope, receive, send)
