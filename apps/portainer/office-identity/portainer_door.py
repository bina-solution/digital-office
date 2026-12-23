"""portainer_door.py — the office's own sign-in opens Portainer for the office's admins (DGO-3484, msg 4823).

The owner: every app with profiles comes with the office's accounts, never an account made or typed by hand («ולא
יוצר את החשבונות בעצמך כדי להתקדם»); the contract is context/dgo/office-accounts.md. Portainer kept a login of its own
after the office's: the admin from portainer_password.txt, a password nobody should type. Portainer is a Go binary with
no hook to load and no header sign-in, so — like browser42's caddy in front of its screen — this door is the service
the office's route reaches, and Portainer sits behind it on the office network. It is wb-cpq's door
(apps/wb-cpq/office-identity/office_identity.py) ported to a proxy: read that file for the reasoning behind each rule.

WHO GETS IN. Only the office's admins, twice: the edge's admins gate stands in front of the host (app.json `people:
admins` → `authentik-admins@file`), and this door asks the same gate again about the browser's own cookie — forward-auth
`/auth/traefik/admins` (authentik's outpost on an authentik office), with the request the edge makes. A 2xx is an
identity; anything else is not. Never an `X-authentik-*` header on the incoming request: any container on the office
network can reach this door and write them. This screen is root on the office's engine.

WHO THEY ARE HERE is DECLARED (office-identity.json beside this file): an office user, or a group on a forward-auth
office, → a Portainer username. The group `people` (a person the owner invited) never maps; names are asked before
groups. A name is the sign-in name or the uid, never the e-mail: a person can change their e-mail at forward-auth with
no proof (context/dgo/office-accounts.md, rule 2). The only account the door can open is the one whose password file it holds (PORTAINER_DOOR_ACCOUNT, `admin`):
Portainer's main account, as every bridge opens the main account for the office's admins today. Anyone not declared,
or a declared name the door holds no password for: Portainer's own form stands, and the reason is logged.

WHEN IT ACTS. On a page the person opens at the top of a window (a GET with `Sec-Fetch-Mode: navigate`,
`Sec-Fetch-Dest: document`, and a `Sec-Fetch-Site` that is not `cross-site`) — never a frame: Portainer refuses every
frame (`frame-ancestors 'none'`) and the console opens it as a tab of its own (`embed: false`), so a frame is only ever
another page of the same site asking for an admin's session behind the admin's back. A request with no fetch metadata
is not a page: browsers send it to every secure origin (https, `*.localhost`), which is every office's address. It
also carries the office's cookie (`dgo_session…` / `authentik…`) and no Portainer session Portainer accepts (asked of
Portainer: `GET /api/users/me` with the browser's own cookie). Then it signs in as Portainer's own form does — `POST
/api/auth` with the account's password, read from the file and never logged — and hands the browser Portainer's own
session cookie, on the response (never stored by a cache: `no-store`) and on this very request, so the page that loads
is already signed in. The browser keeps it ONE HOUR, not Portainer's eight: after it the office is asked again, so an
admin the office removed loses Portainer within the hour. No account is made, no password is changed or invented.

EVERYTHING ELSE PASSES UNTOUCHED, byte for byte: assets, API calls, uploads, streamed logs, and the websockets of the
container console. The door reads one request head, may add one cookie, and pipes the rest both ways; every
connection carries one request (`Connection: close`), except a websocket, which is piped until either side closes.
Nothing here can keep Portainer from answering: a provider that is down, a password that is not the file's, a
Portainer that refuses — the request goes on as it came, and Portainer's own form is the door.

Tests: python3 apps/portainer/test_office_identity.py
"""
import json
import os
import socket
import socketserver
import sys
import threading
import urllib.error
import urllib.request

PROVIDERS = {
    "forward-auth": "http://forward-auth:9078/auth/traefik/admins",
    "authentik": "http://authentik-server:9000/outpost.goauthentik.io/auth/traefik",
}
COOKIE_PREFIX = ("authentik", "dgo_session")
#: The group of a person the owner invited (platform-base/forward-auth/invite.go): never a declared account.
INVITED = "people"
#: Portainer's own session cookie (api/http/security: AuthCookieKey); the name its /api/auth sets wins when it differs.
AUTH_COOKIE = "portainer_api_key"
SESSION_AGE = 60 * 60                 # the browser keeps the door's session an hour, then the office is asked again
HEAD_MAX = 64 * 1024
HEAD_TIMEOUT = 30
HERE = os.path.dirname(os.path.abspath(__file__))


def log(message):
    print(f"office identity: {message}", file=sys.stderr, flush=True)


def settings(env=os.environ):
    identity = env.get("DGO_IDENTITY", "")
    named = PROVIDERS.get(identity, PROVIDERS["authentik"])
    outpost = env.get("OFFICE_IDENTITY_OUTPOST") or named
    host, _, port = (env.get("PORTAINER_UPSTREAM") or "portainer:9000").rpartition(":")
    return {
        "outpost": outpost,
        # a group is an identity only on forward-auth, whose `admins` is the office's /setup owner (DGO-1982)
        "groups_count": outpost == PROVIDERS["forward-auth"],
        "map_file": env.get("OFFICE_IDENTITY_MAP") or os.path.join(HERE, "office-identity.json"),
        "timeout": float(env.get("OFFICE_IDENTITY_TIMEOUT") or 4),
        "upstream": (host or "portainer", int(port or 9000)),
        "listen": int(env.get("PORTAINER_DOOR_PORT") or 9000),
        "account": env.get("PORTAINER_DOOR_ACCOUNT") or "admin",
        "password_file": env.get("PORTAINER_PASSWORD_FILE") or "/run/portainer/portainer_password.txt",
    }


def _as_list(value):
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [str(v).strip() for v in items if str(v).strip()]


def parse_map(text):
    """The declared office-identity → Portainer-username pairs of one map file's text."""
    pairs = []
    for entry in (json.loads(text) or {}).get("users") or []:
        if not isinstance(entry, dict):
            continue
        account = str(entry.get("portainer") or "").strip()
        names, groups = _as_list(entry.get("office")), _as_list(entry.get("groups"))
        if account and (names or groups):
            pairs.append({"portainer": account, "office": names, "groups": groups})
    return pairs


def declared_account(pairs, identity, groups_count):
    """The Portainer username the office declared for this identity — names before groups, `people` never."""
    groups = {g.strip() for g in str(identity.get("groups") or "").split("|") if g.strip()}
    if INVITED in groups:
        return ""
    # the sign-in name and the uid, never the e-mail: a person can change it at forward-auth with no proof
    claimed = {str(identity.get(k) or "").strip() for k in ("username", "uid")} - {""}
    for pair in pairs:
        if any(n in claimed for n in pair["office"]):
            return pair["portainer"]
    if groups_count:
        for pair in pairs:
            if any(g in groups for g in pair["groups"]):
                return pair["portainer"]
    return ""


def parse_cookies(header):
    """`(name, raw value)` pairs, as the browser sent them — passed on unchanged."""
    pairs = []
    for part in str(header or "").split(";"):
        name, eq, value = part.partition("=")
        if eq and name.strip():
            pairs.append((name.strip(), value.strip()))
    return pairs


# ── one HTTP/1.1 head, read and written as bytes ─────────────────────────────────────────────────────────────────

def read_head(sock, buf=b""):
    """(the head, through its blank line; the bytes read past it) — or (None, …) when the peer closed first or the
    head is larger than any browser sends."""
    while b"\r\n\r\n" not in buf:
        if len(buf) > HEAD_MAX:
            return None, buf
        chunk = sock.recv(65536)
        if not chunk:
            return None, buf
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    return head + b"\r\n\r\n", rest


def parse_head(head):
    """(the start line, [(name, value)…]) of a head; a header's value as it came, its name as it came."""
    lines = head.decode("latin-1").split("\r\n")
    headers = []
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if sep and name.strip():
            headers.append((name.strip(), value.strip()))
    return lines[0], headers


def build_head(start, headers):
    return (start + "\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n").encode("latin-1")


def header(headers, name):
    """The first value of a header, or ""."""
    name = name.lower()
    return next((v for k, v in headers if k.lower() == name), "")


def without(headers, *names):
    drop = {n.lower() for n in names}
    return [(k, v) for k, v in headers if k.lower() not in drop]


def with_cookie(headers, name, value):
    """The request's headers with one cookie set: the browser's others kept, any of the same name replaced."""
    kept = [f"{k}={v}" for k, v in parse_cookies("; ".join(v for k, v in headers if k.lower() == "cookie")) if k != name]
    return without(headers, "cookie") + [("Cookie", "; ".join(kept + [f"{name}={value}"]))]


def is_upgrade(headers):
    return "upgrade" in header(headers, "connection").lower() and bool(header(headers, "upgrade"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The provider's 302 («sign in first») is an answer, never a page to follow."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class Door:
    """The office's door in front of Portainer: `decide` is the sign-in, `handle` the proxy around it."""

    def __init__(self, cfg=None):
        self.cfg = cfg or settings()
        self._map = None                          # (stamp, pairs)

    # ── what is declared, and what the door holds ───────────────────────────────────────────────────────────────
    def mapping(self):
        try:
            st = os.stat(self.cfg["map_file"])
        except OSError:
            return []
        stamp = (st.st_mtime_ns, st.st_size)
        if not self._map or self._map[0] != stamp:
            try:
                with open(self.cfg["map_file"], encoding="utf-8") as fh:
                    self._map = (stamp, parse_map(fh.read()))
            except (OSError, ValueError) as exc:
                log(f"the declaration {self.cfg['map_file']} cannot be read ({exc}) — Portainer's own form stands")
                self._map = (stamp, [])
        return self._map[1]

    def password(self):
        """The account's password, exactly as the file holds it (Portainer read it the same way) — or None."""
        try:
            with open(self.cfg["password_file"], "rb") as fh:
                return fh.read().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            log(f"the password file cannot be read ({type(exc).__name__}) — Portainer's own form stands")
            return None

    # ── the three questions ─────────────────────────────────────────────────────────────────────────────────────
    def who_is_this(self, headers, uri, office_cookies):
        """Ask the office's own provider about this browser, as the edge does. None = not signed in, or not an admin."""
        ask = urllib.request.Request(self.cfg["outpost"], headers={
            "Cookie": "; ".join(f"{k}={v}" for k, v in office_cookies),
            "X-Forwarded-Host": header(headers, "host"),
            "X-Forwarded-Proto": (header(headers, "x-forwarded-proto") or "http").split(",")[0].strip(),
            "X-Forwarded-Uri": uri,
        })
        try:
            answer = _OPENER.open(ask, timeout=self.cfg["timeout"])
        except urllib.error.HTTPError:
            return None                           # 302/401/403 → the provider's own «no»
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"the provider could not be asked ({exc}) — Portainer's own form stands")
            return None
        if not 200 <= answer.status < 300:
            return None
        identity = {k: answer.headers.get(f"X-Authentik-{k.capitalize()}") or "" for k in ("username", "email", "uid", "groups")}
        return identity if identity["username"] or identity["email"] else None

    def _portainer(self, method, path, body=None, cookie=None):
        host, port = self.cfg["upstream"]
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"http://{host}:{port}{path}", data=data, method=method)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if cookie:
            req.add_header("Cookie", cookie)
        return _OPENER.open(req, timeout=self.cfg["timeout"])

    def session_ok(self, headers):
        """Does this request carry a Portainer session Portainer accepts? Asked of Portainer, with the browser's own
        cookie — never judged from the token here."""
        cookies = dict(parse_cookies("; ".join(v for k, v in headers if k.lower() == "cookie")))
        token = cookies.get(AUTH_COOKIE)
        if not token:
            return False
        try:
            return 200 <= self._portainer("GET", "/api/users/me", cookie=f"{AUTH_COOKIE}={token}").status < 300
        except urllib.error.HTTPError:
            return False
        except (urllib.error.URLError, OSError, ValueError):
            return True                           # Portainer cannot answer now: leave the browser's session alone

    def sign_in(self, account):
        """(cookie name, session token) from Portainer's own sign-in for `account` — or None, and why in the log."""
        password = self.password()
        if password is None:
            return None
        try:
            answer = self._portainer("POST", "/api/auth", {"username": account, "password": password})
            body = json.loads(answer.read() or b"{}")
        except urllib.error.HTTPError as exc:
            log(f"Portainer refused the sign-in of {account} (HTTP {exc.code}) — the password file is not its password; "
                "Portainer's own form stands")
            return None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"Portainer could not be asked to sign in ({type(exc).__name__}: {exc}) — Portainer's own form stands")
            return None
        token = str(body.get("jwt") or "")
        if not token:
            log("Portainer's sign-in answered no session — Portainer's own form stands")
            return None
        name = AUTH_COOKIE
        for line in answer.headers.get_all("Set-Cookie") or []:
            first = line.split(";", 1)[0]
            if first.partition("=")[2] == token:
                name = first.partition("=")[0].strip() or name
        return name, token

    def decide(self, start, headers):
        """(cookie name, token) to sign this request in with — or None: the request goes on as it came."""
        method, _, rest = start.partition(" ")
        uri = rest.rpartition(" ")[0] or "/"
        if method.upper() != "GET":
            return None
        # a page the person opens at the top of a window: never a request another site started (a forged link would
        # run as the admin), never a frame (another page of the site asking behind the admin's back), never an
        # asset's or the API's fetch (one provider question per page, not per call), and never a request that says
        # none of this (no fetch metadata: not a browser's page on a secure origin)
        if header(headers, "sec-fetch-site").lower() not in ("none", "same-origin", "same-site"):
            return None
        if header(headers, "sec-fetch-mode").lower() != "navigate":
            return None
        if header(headers, "sec-fetch-dest").lower() != "document":
            return None
        if is_upgrade(headers):
            return None
        office = [(k, v) for k, v in parse_cookies("; ".join(v for k, v in headers if k.lower() == "cookie"))
                  if k.lower().startswith(COOKIE_PREFIX)]
        if not office:
            return None
        pairs = self.mapping()
        if not pairs:
            return None                           # nothing declared: Portainer's own form is the door
        if self.session_ok(headers):
            return None                           # a session Portainer accepts: left alone
        identity = self.who_is_this(headers, uri, office)
        if not identity:
            return None
        who = identity["username"] or identity["email"]
        account = declared_account(pairs, identity, self.cfg["groups_count"])
        if not account:
            invited = INVITED in str(identity.get("groups") or "").split("|")
            log(f"{who} is a person the owner invited ({INVITED}), never a Portainer account — Portainer's own form stands"
                if invited else f"{who} is not declared as a Portainer account ({self.cfg['map_file']}) — "
                "Portainer's own form stands")
            return None
        if account != self.cfg["account"]:
            log(f"{who} is declared as {account}, and the door holds the password of {self.cfg['account']} alone — "
                "Portainer's own form stands")
            return None
        signed = self.sign_in(account)
        if signed:
            log(f"signed in {account} (the office's own {who})")
        return signed

    # ── the proxy ───────────────────────────────────────────────────────────────────────────────────────────────
    def handle(self, client):
        upstream = None
        uplink = None
        try:
            client.settimeout(HEAD_TIMEOUT)
            head, rest = read_head(client)
            if head is None:
                return
            start, headers = parse_head(head)
            upgrade = is_upgrade(headers)
            signed = None
            try:
                signed = self.decide(start, headers)
            except Exception as exc:              # a sign-in helper never breaks a request
                log(f"skipped ({type(exc).__name__}: {exc})")
            if signed:
                headers = with_cookie(headers, *signed)
            if not upgrade:
                headers = without(headers, "connection", "keep-alive") + [("Connection", "close")]
            upstream = socket.create_connection(self.cfg["upstream"], timeout=10)
            upstream.sendall(build_head(start, headers) + rest)
            client.settimeout(None)
            upstream.settimeout(None)
            uplink = threading.Thread(target=_pipe, args=(client, upstream), daemon=True)
            uplink.start()
            buf = b""
            while True:
                answer, buf = read_head(upstream, buf)
                if answer is None:
                    return
                status, answer_headers = parse_head(answer)
                code = status.split(" ", 2)[1] if status.count(" ") else ""
                if code.startswith("1") and code != "101":
                    client.sendall(answer)        # 100 Continue and the like: the final answer follows
                    continue
                break
            if signed:
                secure = "; Secure" if (header(headers, "x-forwarded-proto") or "").split(",")[0].strip() == "https" else ""
                answer_headers = without(answer_headers, "cache-control") + [
                    ("Cache-Control", "no-store"),
                    ("Set-Cookie", f"{signed[0]}={signed[1]}; HttpOnly; Max-Age={SESSION_AGE}; Path=/; SameSite=Strict{secure}"),
                ]
            if code != "101":
                answer_headers = without(answer_headers, "connection", "keep-alive") + [("Connection", "close")]
            client.sendall(build_head(status, answer_headers) + buf)
            _pipe(upstream, client)
        except OSError:
            pass
        finally:
            # shut both ends first (that ends the uplink's recv), wait for the uplink, and only then close: a closed
            # socket's number can be reused at once, and a late chunk must never reach another connection
            for s in (upstream, client):
                if s is not None:
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            if uplink is not None:
                uplink.join(timeout=5)
            for s in (upstream, client):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass


def _pipe(src, dst):
    """Copy bytes until `src` ends, then end `dst`'s writing side."""
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                break
            dst.sendall(chunk)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(door, address):
    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            door.handle(self.request)
    return _Server(address, Handler)


def main():
    cfg = settings()
    door = Door(cfg)
    server = serve(door, ("0.0.0.0", cfg["listen"]))
    log(f"installed — asks {cfg['outpost']}, opens {cfg['account']} at {cfg['upstream'][0]}:{cfg['upstream'][1]}, "
        f"declared in {cfg['map_file']}; listening on :{cfg['listen']}")
    server.serve_forever()


if __name__ == "__main__":
    main()
