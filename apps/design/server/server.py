"""server — «עיצוב» on the office network: the screen, the API and the keeper of the changes (DGO-4451).

    GET   /healthz                                      {"ok": true, "projects": N, "screens": M}
    GET   /                                             the screen (static/); /<project>[/<screen>/<profile>] is its state
    GET   /api/projects                                 every project, with its cover and how many changes wait
    GET   /api/projects/<p>                             one: its sections, screens and changes
    GET   /api/projects/<p>/rev                         {"rev", "live"}: did anything move since
    GET   /api/projects/<p>/changes?key=&state=         the changes, whole
    GET   /api/projects/<p>/page?key=                   a screen's page AS TEXT: it is drawn in a frame that runs no script
    GET   /api/projects/<p>/find?key=&q=                parts of a page by words, .class or #id, each with its path
    GET   /f/<asset> · /f/thumb/<p>/<screen>/<profile>  the files the pages need; the pictures
    GET   /.well-known/world.json                       its floor in Sky City, a museum of the screens (museum.py)
    POST  /api/projects/<p>/changes                     {key, sel, kind, prop, to, …}: one change
    POST  /api/projects/<p>/turn                        {ids, state: open|undone|done}
    POST  /api/projects/<p>/copy                        {of, name}: another version of a screen
    POST  /api/projects/<p>/screen                      {key, name | gone}
    POST  /api/projects/<p>/ask                         {key, sel, label, words}: Azaria changes the design
    POST  /api/projects/<p>/ship                        {words?}: Azaria builds the open changes in the product
    POST  /api/projects/<p>/refresh                     the product is taken again
    GET   /api/asked/<session>                          does he still work, and his last words

WHO ASKS: a manager of the DGO, and nobody else, for all of it: a screen here is what a manager sees, real data included.
The platform's one door says who (platform-base/forward-auth/signin.py, in the image): the app's own CLI on loopback, a
session the sign-in vouches for, or a person the link's door signed. A change from a browser is sent from this screen: a
header no form can send, and a `Sec-Fetch-Site` that names this site.

A page of a design is never served as a page: it goes out as text and is drawn inside a frame with no scripts, so
nothing that was taken from a product can act here.
"""
from __future__ import annotations

import json
import mimetypes
import os
import socket
import sys
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import agent
import core
import museum

HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("/opt/dgo", os.path.join(HERE, "..", "..", "..", "platform-base", "forward-auth"), os.path.join(HERE, "..", "..", "..", "platform-base", "connections")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.append(p)
import signin                                             # noqa: E402

PORT = int(os.environ.get("DESIGN_PORT", "8080"))
DATA = os.environ.get("DESIGN_DATA", "/data")
STATIC = os.environ.get("DESIGN_STATIC", os.path.join(HERE, "..", "static"))
TRUST_LOOPBACK = os.environ.get("DESIGN_TRUST_LOOPBACK", "1") == "1"
SIGNIN = signin.SignIn(os.environ.get("DESIGN_WHOAMI_URL", signin.WHOAMI_URL))
LINK = signin.Link()
BODY_MAX = 512 * 1024
TYPES = {".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".webp": "image/webp", ".avif": "image/avif", ".html": "text/plain; charset=utf-8"}
#: a file of a taken page is never a page here; and what a design draws (its frame takes this screen's rules) asks
#: nobody but this app for anything
FILE = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
PAGE = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; "
        "media-src 'self' data: blob:; connect-src 'self'; frame-src 'self' data: blob:; manifest-src 'self'; form-action 'none'; base-uri 'self'")
NO_SESSION = {"he": "צריך להיכנס ללשכה כדי לראות את העיצובים", "en": "Sign in to the DGO to see the designs"}
NOT_ADMIN = {"he": "העיצובים פתוחים למנהלי הלשכה: יש בהם מסכים עם מידע אמיתי", "en": "The designs are open to the DGO's managers: they show screens with real data"}


class Viewer:
    def __init__(self, name="", admin=False, operator=False):
        self.name, self.admin, self.operator = name, admin or operator, operator

    @property
    def by(self) -> str:
        return self.name or "עזריה"


def publisher():
    try:
        import flowpub
    except ImportError:
        return None

    def emit(type_, title, data=None, route=""):
        flowpub.emit("design", type_, title, data=data or {}, link="#/m/design/" + route if route else "#/m/design")
    return emit


def viewer_of(h):
    ip = h.client_address[0] if h.client_address else ""
    if ip in signin.LOOPBACK and TRUST_LOOPBACK:
        return Viewer(urllib.parse.unquote(h.headers.get("X-Design-By", ""))[:60], operator=True), ""
    if LINK.from_door(ip):
        person, refused = LINK.person(h.headers)
        return (Viewer(person[0], person[1]), "") if person else (None, refused[0] if refused else "")
    lines = h.headers.get_all("Cookie") or []
    person = SIGNIN.person(lines) if SIGNIN.session_cookie(lines) else None
    return (Viewer(person[0], person[1]), "") if person else (None, "")


def from_world(ip: str) -> bool:
    """Is it Sky City of this very DGO? Known as the link's door is (signin.Link): by its container's own address, which nobody can
    write in a header. From another DGO of the herd it comes through that door, signed. It is given the floor and its pictures, and
    shows them to managers only, as here."""
    name = os.environ.get("DEPLOYMENT_NAME")
    try:
        got = {str(i[4][0]) for i in socket.getaddrinfo(f"skycity-{name}", None, socket.AF_INET, proto=socket.IPPROTO_TCP)} if name else set()
    except (OSError, ValueError):
        return False
    return got == {ip.removeprefix("::ffff:")}            # two addresses are two containers of one name: neither is it


STORE: core.Store | None = None
AZARIA = agent.Azaria()


def label_of(pid: str) -> str:
    return (STORE.project(pid).get("name") or {}).get("he") or pid


class Handler(BaseHTTPRequestHandler):
    server_version = "design/1"

    def _send(self, code: int, body: bytes, ctype: str, keep: bool = False, csp: str = ""):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable" if keep else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _ok(self, op: str, data, code: int = 200):
        self._json(code, {"ok": True, "op": op, "data": data})

    def _static(self, name: str):
        base = os.path.realpath(STATIC)
        path = os.path.realpath(os.path.join(base, name or "index.html"))
        if not path.startswith(base + os.sep) or not os.path.isfile(path):
            return self._json(404, {"ok": False, "detail": "not found"})
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype, csp=PAGE if ctype.startswith("text/html") else "")

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise core.Bad("Content-Length is a number") from None
        if n < 0 or n > BODY_MAX:
            raise core.Bad(f"a change is at most {BODY_MAX // 1024} KB")
        try:
            body = json.loads((self.rfile.read(n) if n else b"{}").decode("utf-8") or "{}")
        except ValueError:
            raise core.Bad("the body is JSON") from None
        if not isinstance(body, dict):
            raise core.Bad("the body is a JSON object")
        return body

    def _file(self, parts):
        if parts[1] == "thumb" and len(parts) == 5:
            path = STORE.place(parts[2], f"{parts[3]}/{parts[4]}") / "thumb.webp"
            if not path.is_file():
                raise core.Missing("there is no picture")
        else:
            path = STORE.asset(parts[1])
        ctype = TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self._send(200, path.read_bytes(), ctype, keep=parts[1] != "thumb", csp=FILE)

    def _route(self):
        u = urllib.parse.urlsplit("/" + self.path.lstrip("/"))
        path = u.path.rstrip("/") or "/"
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        if path == "/healthz":
            got = STORE.listed() if q.get("deep") else STORE.projects()
            return self._json(200, {"ok": True, "projects": len(got), "screens": sum(p.get("frames", 0) for p in got) if q.get("deep") else None})
        reads = self.command in ("GET", "HEAD")
        if path.startswith("/static/") and reads:
            return self._static(path[len("/static/"):])
        parts = [urllib.parse.unquote(x) for x in path.split("/")[1:]]
        if parts[0] not in ("api", "f") and path != museum.WELL_KNOWN:
            return self._static("index.html") if reads else self._json(405, {"ok": False, "detail": "method not allowed"})
        viewer, why = viewer_of(self)
        if viewer is None and reads and (path == museum.WELL_KNOWN or parts[:2] == ["f", "thumb"]) and from_world(self.client_address[0]):
            viewer = Viewer("סקיי סיטי", admin=True)       # this one request, which only reads
        if viewer is None:
            return self._json(401, {"ok": False, "detail": why or NO_SESSION["he"], "detail_en": NO_SESSION["en"]})
        if not viewer.admin:
            return self._json(403, {"ok": False, "detail": NOT_ADMIN["he"], "detail_en": NOT_ADMIN["en"]})
        if parts[0] == "f" and reads and len(parts) > 1:
            return self._file(parts)
        if path == museum.WELL_KNOWN and reads:
            return self._json(200, museum.world(STORE))
        if parts[:2] == ["api", "asked"] and reads and len(parts) == 3:
            return self._ok("asked", AZARIA.said(parts[2]))
        if parts[:2] != ["api", "projects"]:
            return self._json(404, {"ok": False, "detail": "not found"})
        if reads:
            if len(parts) == 2:
                return self._ok("list", {"projects": STORE.listed(), "viewer": {"name": viewer.name}})
            pid = parts[2]
            if len(parts) == 3:
                return self._ok("show", STORE.shown(pid))
            what = parts[3]
            if what == "rev":
                return self._ok("rev", {**STORE.rev(pid), "wanted": STORE.wanted(pid)})
            if what == "changes":
                STORE.project(pid)
                rows = [o for o in STORE.edits(pid)["ops"] if q.get("key") in (None, "", o["key"]) and (o["state"] == q["state"] if q.get("state") else o["state"] != "undone")]
                return self._ok("changes", {"changes": rows})
            if what == "page":
                STORE.frame(pid, q.get("key", ""))
                return self._send(200, STORE.page(pid, q["key"]).encode("utf-8"), "text/plain; charset=utf-8")
            if what == "find":
                return self._ok("find", {"parts": STORE.find(pid, q.get("key", ""), core.words(q.get("q"), 200, "q"))})
            return self._json(404, {"ok": False, "detail": "not found"})
        if self.command != "POST" or len(parts) != 4:
            return self._json(405, {"ok": False, "detail": "method not allowed"})
        if not viewer.operator and (not self.headers.get("X-Requested-With")
                                    or (self.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none")):
            raise core.Forbidden("השינוי נשלח מאתר אחר — נדחה")
        pid, what, body, by = parts[2], parts[3], self._body(), viewer.by
        if what == "changes":
            return self._ok("change", STORE.change(pid, body, by), 201)
        if what == "turn":
            ids = body.get("ids")
            if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
                raise core.Bad("ids: a list")
            if body.get("state") == "sent":
                raise core.Bad("changes are sent by `ship`")
            return self._ok("turn", {"changes": STORE.turn(pid, ids, body.get("state"), by)})
        if what == "copy":
            return self._ok("copy", STORE.copy(pid, core.words(body.get("of"), 300, "of"), body.get("name") or "", by), 201)
        if what == "screen":
            return self._ok("screen", STORE.rename(pid, core.words(body.get("key"), 300, "key"), body))
        if what == "refresh":
            return self._ok("refresh", STORE.want(pid, by), 202)
        if what == "ask":
            return self._ok("ask", self._ask(pid, body, by), 201)
        if what == "ship":
            return self._ok("ship", self._ship(pid, body, by), 201)
        return self._json(404, {"ok": False, "detail": "not found"})

    def _ask(self, pid, body, by):
        words, f = core.words(body.get("words"), 4000, "words"), STORE.frame(pid, core.words(body.get("key"), 300, "key"))
        sel, label = core.words(body.get("sel"), 2000, "sel", need=False), core.words(body.get("label"), 160, "label", need=False)
        part = f"\nהחלק שהאדם בחר: «{label}», הנתיב שלו: {sel}" if sel else ""
        sid = AZARIA.open(f"עיצוב: {words[:60]}", agent.ASK.format(words=words, screen=f["name"], key=f["key"], project=label_of(pid), pid=pid, part=part))
        return STORE.ask(pid, {"session": sid, "key": f["key"], "words": words[:600], "by": by, "at": core.stamp(), "kind": "ask"})

    def _ship(self, pid, body, by):
        ops = [o for o in STORE.edits(pid)["ops"] if o["state"] == "open"]
        if not ops:
            raise core.Bad("אין שינויים פתוחים לממש")
        names = {f["key"]: f["name"] for f in STORE.frames(pid)}
        rows = "\n".join(f"- [{o['id']}] {names.get(o['key'], 'כל המסכים')} · {o['hint'].get('label') or o['sel'] or 'כללי עיצוב'} · {o['prop'] or o['kind']}: "
                         f"{(o['from'] or '—')[:80]} ← {o['to'][:120]}" for o in ops[:60])
        words = core.words(body.get("words"), 2000, "words", need=False)
        sid = AZARIA.open(f"לממש עיצוב: {label_of(pid)}", agent.SHIP.format(
            n=len(ops), project=label_of(pid), pid=pid, words=f"\nמה שהאדם הוסיף: {words}" if words else "", rows=rows + (f"\n- … ועוד {len(ops) - 60}" if len(ops) > 60 else ""),
            link=core.opens(pid) or f"#/m/design/{pid}"))
        STORE.turn(pid, [o["id"] for o in ops], "sent", by, session=sid)
        return STORE.ask(pid, {"session": sid, "key": "*", "words": f"לממש {len(ops)} שינויים", "by": by, "at": core.stamp(), "kind": "ship"})

    def _safe(self):
        try:
            self._route()
        except core.Bad as e:
            self._json(400, {"ok": False, "detail": str(e)})
        except core.Missing as e:
            self._json(404, {"ok": False, "detail": str(e)})
        except core.Broken as e:
            self._json(500, {"ok": False, "detail": str(e)})
        except core.Forbidden as e:
            self._json(403, {"ok": False, "detail": str(e)})
        except agent.NotSent as e:
            print(f"azaria: {e}", flush=True)
            self._json(502, {"ok": False, "detail": "עזריה לא ענה, והבקשה לא נשלחה. אפשר לנסות שוב.", "detail_en": "Azaria did not answer, and nothing was sent. Try again.", "why": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"ok": False, "detail": f"{type(e).__name__}: {e}"})

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = _safe

    def log_message(self, *a):                           # quiet: the edge logs the requests
        pass


def main() -> int:
    global STORE
    STORE = core.Store(DATA, publish=publisher())
    print(f"«עיצוב» on :{PORT}: {len(STORE.projects())} projects", flush=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
