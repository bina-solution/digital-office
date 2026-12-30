"""server — «מוצרים» on the office network: the screen, the API and the keeper of the person's changes (DGO-4345).

    GET   /healthz                                        {"ok": true, "products": N, "problems": K, "store": "ok"}
    GET   /                                               the screen (static/); `<product>/<section>` is its state
    GET   /api/products                                   {"ok": true, "op": "list", "data": {organization, kinds, products, viewer}}
    GET   /api/products/<id>                              {"ok": true, "op": "show", "data": {…the product, its sections and items}}
    POST  /api/products                {id, name:{he,en}, line}                  op "add"
    POST  /api/products/<id>/sections  {name | kind, what}                       op "section-add"
    POST  /api/products/<id>/sections/<kind>/items  {t, k, s, ref | u}           op "item-add"
    PATCH /api/products/<id>/sections/<kind>/items/<item>  {s}                   op "item-state"
    GET   /api/items                                      every item, flat: what «חיפוש» reads (search.json)
    GET   /.well-known/world.json                         its floor in Sky City, a shop of the products (showroom.py)

WHO ASKS. In the platform door's order (platform-base/forward-auth/signin.py, the ONE copy, built into the image):
the app's own CLI on loopback is the office's operator; the app's token (`Authorization: Bearer $PRODUCT_API_TOKEN`,
«חיפוש»'s) reads and only reads; a person the link's door signed (`Link`) or whose session the sign-in vouches for
(`SignIn`) reads every product. A CHANGE is an admin's or the operator's, and a browser's change is sent from this
screen (a header no form can send,
and a `Sec-Fetch-Site` that, when present, names this site). Nobody else gets anything but /healthz and the
screen's own files. A header never says who someone is. Every change keeps who made it.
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

import core
import showroom

for p in ("/opt/dgo", os.path.join(os.path.dirname(__file__), "..", "..", "..", "platform-base", "forward-auth"),
          os.path.join(os.path.dirname(__file__), "..", "..", "..", "platform-base", "connections")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.append(p)
import signin                                             # noqa: E402

PORT = int(os.environ.get("PRODUCT_PORT", "8080"))
SEEDS = os.environ.get("PRODUCT_SEEDS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "products"))
STORE = os.environ.get("PRODUCT_STORE", "/data/catalog.json")
STATIC = os.environ.get("PRODUCT_STATIC", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "static"))
BRAND_URL = os.environ.get("PRODUCT_BRAND_URL", "http://digital-assets:8985/api/brand")
TOKEN = os.environ.get("PRODUCT_API_TOKEN", "")
TRUST_LOOPBACK = os.environ.get("PRODUCT_TRUST_LOOPBACK", "1") == "1"
SIGNIN = signin.SignIn(os.environ.get("PRODUCT_WHOAMI_URL", signin.WHOAMI_URL))
LINK = signin.Link()
NO_SESSION = {"he": "צריך להיכנס ללשכה כדי לראות את המוצרים", "en": "Sign in to the DGO to see the products"}
BODY_MAX = 16 * 1024


class Viewer:
    def __init__(self, name: str = "", admin: bool = False, operator: bool = False, via_link: bool = False,
                 service: bool = False):
        self.name, self.admin, self.operator, self.via_link = name, admin, operator, via_link
        self.service = service                            # the token's caller («חיפוש»): it reads, and only reads

    @property
    def may_change(self) -> bool:
        return self.operator or self.admin

    @property
    def by(self) -> str:
        return self.name or ("operator" if self.operator else "")

    def json(self) -> dict:
        return {"name": self.name, "admin": self.admin, "operator": self.operator, "via_link": self.via_link,
                "service": self.service, "may_change": self.may_change}


def publisher():
    try:
        sys.path.insert(0, "/opt/dgo")
        import flowpub
    except ImportError:
        return None

    def emit(type_, title, data=None, route=""):
        flowpub.emit("product", type_, title, data=data or {}, link="#/m/product/" + route if route else "#/m/product")
    return emit


def viewer_of(h: BaseHTTPRequestHandler):
    """(Viewer | None, why) — who is asking, by the platform's door."""
    ip = h.client_address[0] if h.client_address else ""
    if signin.bearer_ok(h.headers.get("Authorization"), TOKEN):
        return Viewer(service=True), ""
    if ip in signin.LOOPBACK and TRUST_LOOPBACK:
        return Viewer(operator=True), ""
    if LINK.from_door(ip):
        person, refused = LINK.person(h.headers)
        if person:
            return Viewer(person[0], person[1], via_link=True), ""
        return None, (refused[0] if refused else "")
    lines = h.headers.get_all("Cookie") or []
    person = SIGNIN.person(lines) if SIGNIN.session_cookie(lines) else None
    if person:
        return Viewer(person[0], person[1]), ""
    return None, ""


def from_world(ip: str) -> bool:
    """Is it Sky City of this very DGO? Known as the link's door is (signin.Link): by its container's own address, which nobody can
    write in a header. From another DGO of the herd it comes through that door, signed. It is given the floor, and nothing else."""
    name = os.environ.get("DEPLOYMENT_NAME")
    try:
        got = {str(i[4][0]) for i in socket.getaddrinfo(f"skycity-{name}", None, socket.AF_INET, proto=socket.IPPROTO_TCP)} if name else set()
    except (OSError, ValueError):
        return False
    return got == {ip.removeprefix("::ffff:")}            # two addresses are two containers of one name: neither is it


CATALOG: core.Catalog | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "product/1"

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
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
            self._send(200, f.read(), ctype)

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise core.Bad("Content-Length is a number") from None
        if n < 0 or n > BODY_MAX:
            raise core.Bad(f"a change is at most {BODY_MAX // 1024} KB")
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            raise core.Bad("the body is JSON") from None
        if not isinstance(body, dict):
            raise core.Bad("the body is a JSON object")
        return body

    def _route(self):
        # «//host/x» is a path here, never an address: urlsplit would read `host` as a network location
        u = urllib.parse.urlsplit("/" + self.path.lstrip("/"))
        path = u.path.rstrip("/") or "/"
        if path == "/healthz":
            got = CATALOG.build()                        # no network: «זהות» away is not this app unwell
            return self._json(200, {"ok": True, "products": len(got["products"]), "problems": len(got["problems"]),
                                    "orphans": len(got["orphans"]), "store": "ok"})
        if path.startswith("/static/") and self.command in ("GET", "HEAD"):
            return self._static(path[len("/static/"):])   # the screen's own files hold no record: it says «sign in»
        viewer, why = viewer_of(self)
        if viewer is None and path == showroom.WELL_KNOWN and self.command in ("GET", "HEAD") and from_world(self.client_address[0]):
            viewer = Viewer(service=True)
        if viewer is None:
            if not path.startswith("/api/"):
                return self._static("index.html")          # the screen says it itself, from /api/products' 401
            return self._json(401, {"ok": False, "detail": why or NO_SESSION["he"], "detail_en": NO_SESSION["en"]})
        parts = [urllib.parse.unquote(x) for x in path.split("/")[1:]]
        if self.command in ("GET", "HEAD"):
            if parts == ["api", "products"]:
                return self._ok("list", {**CATALOG.list(), "viewer": viewer.json()})
            if len(parts) == 3 and parts[:2] == ["api", "products"]:
                return self._ok("show", {**CATALOG.product(parts[2]), "viewer": viewer.json()})
            if parts == ["api", "items"]:
                return self._ok("items", {"items": CATALOG.items()})
            if path == showroom.WELL_KNOWN:
                return self._json(200, showroom.world(CATALOG.build()["products"]))
            if path.startswith("/api/"):
                return self._json(404, {"ok": False, "detail": "not found"})
            return self._static("index.html")             # every screen's address is the one page (<product>/<section>)
        if self.command not in ("POST", "PATCH") or not path.startswith("/api/products"):
            return self._json(405, {"ok": False, "detail": "method not allowed"})
        if not viewer.may_change:
            raise core.Forbidden("שינוי במוצרים הוא של מנהלי הלשכה" if not viewer.service
                                 else "האסימון קורא את המוצרים, ולא משנה אותם")
        # an admin's browser sent here by another site's page is not the admin asking: a session's change carries a
        # header no form can send, and a browser that names the site names this one. The loopback (the CLI) is no
        # browser's: it is asked neither.
        if not viewer.operator and (
                not self.headers.get("X-Requested-With")
                or (self.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none")):
            raise core.Forbidden("השינוי נשלח מאתר אחר — נדחה")
        body = self._body()
        by = viewer.by
        if self.command == "POST" and parts == ["api", "products"]:
            return self._ok("add", CATALOG.add_product(body, by), 201)
        if self.command == "POST" and len(parts) == 4 and parts[3] == "sections":
            return self._ok("section-add", CATALOG.add_section(parts[2], body, by), 201)
        if self.command == "POST" and len(parts) == 6 and parts[3] == "sections" and parts[5] == "items":
            return self._ok("item-add", CATALOG.add_item(parts[2], parts[4], body, by), 201)
        if self.command == "PATCH" and len(parts) == 7 and parts[3] == "sections" and parts[5] == "items":
            return self._ok("item-state", CATALOG.set_state(parts[2], parts[4], parts[6], body, by))
        return self._json(404, {"ok": False, "detail": "not found"})

    def _safe(self):
        try:
            self._route()
        except core.Bad as e:
            self._json(400, {"ok": False, "detail": str(e)})
        except core.Missing as e:
            self._json(404, {"ok": False, "detail": str(e)})
        except core.Forbidden as e:
            self._json(403, {"ok": False, "detail": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"ok": False, "detail": f"{type(e).__name__}: {e}"})

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = _safe   # PUT/DELETE: a 405 in words, not http.server's 501

    def log_message(self, *a):                           # quiet: the edge logs the requests
        pass


def main() -> int:
    global CATALOG
    CATALOG = core.Catalog(SEEDS, core.Store(STORE), core.Brand(BRAND_URL), publish=publisher())
    got = CATALOG.list()
    print(f"«מוצרים» on :{PORT}: {len(got['products'])} products, {len(got['problems'])} problems, "
          f"{got['orphans']} orphaned changes", flush=True)
    for p in got["problems"]:
        print(f"! {p}", flush=True)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
