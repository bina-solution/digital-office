"""server — «חיפוש» on the office network: the screen, the API and the keeper of the index (DGO-4127).

    GET  /healthz                         {"ok": true, "rows": N, "sources": K, "clock_s": S}  (503: the clock stopped)
    GET  /                                the screen (static/), `?q=<words>&app=<app>` is its state
    GET  /api/search?q=&app=&limit=&offset=     {"ok": true, "op": "query", "data": {results, by_app, total, took_ms}}
    GET  /api/sources                     {"ok": true, "op": "sources", "data": {sources, problems, viewer, rows}}
    GET  /.well-known/world.json          the search as a place in Sky City (world.v1, world.py)
    POST /api/reindex?source=<app>[/<id>]&accept_shrink=1   {"ok": true, "op": "reindex", "data": [...]}

WHO ASKS. In the platform door's order (platform-base/forward-auth/signin.py, the ONE copy, built into the image):
the app's token (`Authorization: Bearer $SEARCH_API_TOKEN`) and its own CLI on loopback are the office's operator and
see everything; a person the link's door signed (`Link`) or whose session the sign-in vouches for (`SignIn`) sees
what their place in this DGO lets them — `office` records always, `admins` records when they are an admin, `owner`
records that are theirs. Nobody else gets anything but /healthz and the furniture (world.json). A header never says who someone is.
Re-reading a source is the operator's and an admin's.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import core
import world

for p in ("/opt/dgo", os.path.join(os.path.dirname(__file__), "..", "..", "..", "platform-base", "forward-auth"),
          os.path.join(os.path.dirname(__file__), "..", "..", "..", "platform-base", "connections")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.append(p)
import signin                                             # noqa: E402

PORT = int(os.environ.get("SEARCH_PORT", "8080"))
DB = os.environ.get("SEARCH_DB", "/data/search.sqlite")
SOURCES = os.environ.get("SEARCH_SOURCES", "/sources")
STATIC = os.environ.get("SEARCH_STATIC", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "static"))
TOKEN = os.environ.get("SEARCH_API_TOKEN", "")
TRUST_LOOPBACK = os.environ.get("SEARCH_TRUST_LOOPBACK", "1") == "1"
SIGNIN = signin.SignIn(os.environ.get("SEARCH_WHOAMI_URL", signin.WHOAMI_URL))
LINK = signin.Link()
NO_SESSION = {"he": "צריך להיכנס ללשכה כדי לחפש", "en": "Sign in to the DGO to search"}


def publisher():
    try:
        sys.path.insert(0, "/opt/dgo")
        import flowpub
    except ImportError:
        return None
    return lambda type_, title, data=None: flowpub.emit("search", type_, title, data=data or {}, link="#/m/search")


def viewer_of(h: BaseHTTPRequestHandler):
    """(Viewer | None, why) — who is asking, by the platform's door."""
    ip = h.client_address[0] if h.client_address else ""
    if signin.bearer_ok(h.headers.get("Authorization"), TOKEN):
        return core.Viewer(operator=True), ""
    if ip in signin.LOOPBACK and TRUST_LOOPBACK:
        return core.Viewer(operator=True), ""
    if LINK.from_door(ip):
        person, refused = LINK.person(h.headers)
        if person:
            return core.Viewer(person[0], person[1], via_link=True), ""
        return None, (refused[0] if refused else "")
    lines = h.headers.get_all("Cookie") or []
    person = SIGNIN.person(lines) if SIGNIN.session_cookie(lines) else None
    if person:
        return core.Viewer(person[0], person[1]), ""
    return None, ""


Q_MAX = 200                                              # a query is words a person types, not a document


def _number(params: dict, name: str, default: int) -> int:
    try:
        return int(params.get(name) or default)
    except ValueError:
        raise core.Bad(f"`{name}` is a number") from None


class Service:
    def __init__(self, db: str = DB, sources: str = SOURCES, env=os.environ, fetcher=core.records, publish=None):
        self.index = core.Index(db)
        self.keeper = core.Keeper(self.index, sources, env=env, fetcher=fetcher, publish=publish)
        self.clock: threading.Thread | None = None      # the keeper's thread, once main() started it

    def health(self) -> tuple[int, dict]:
        """200 while the keeper's clock turns; 503 when its thread is gone — the index would stop keeping itself
        current with every search still answering."""
        alive = self.clock is None or self.clock.is_alive()
        return (200 if alive else 503), {"ok": alive, "rows": self.index.count(), "sources": len(self.keeper.sources),
                                         "clock_s": round(time.monotonic() - self.keeper.tick)}

    def search(self, params: dict, viewer: core.Viewer) -> dict:
        q = (params.get("q") or "").strip()
        if len(q) < 2:
            raise core.Bad("חיפוש צריך לפחות שתי אותיות")
        if len(q) > Q_MAX:
            raise core.Bad(f"חיפוש הוא עד {Q_MAX} תווים")
        got = self.index.search(q, viewer, app=params.get("app") or "", limit=_number(params, "limit", 20),
                                offset=_number(params, "offset", 0))
        titles = {s["app"]: s.get("app_title") or s["title"] for s in self.keeper.sources}
        # the app asked for is named even when nothing of it was found: «0 נמצאו באוטומציות», never «בn8n»
        asked = [params["app"]] if params.get("app") in titles else []
        got["apps"] = {a: titles.get(a, {"he": a, "en": a}) for a in [*got["by_app"], *asked]}
        for r in got["results"]:
            src = self.keeper.by_key(f"{r['app']}/{r['source']}")
            r["source_title"] = src["title"] if src else {"he": r["source"], "en": r["source"]}
        return got

    def sources(self, viewer: core.Viewer) -> dict:
        st = self.index.status()
        out = []
        for s in self.keeper.sources:
            if not viewer.may(s["audience"], viewer.name) and s["audience"] != "owner":
                continue                                 # a source the viewer may not read is not theirs to list
            row = st.get(s["key"]) or {}
            whole = viewer.operator or viewer.admin
            # an `owner` source holds everyone's own records: a person is told it exists, never how many it holds
            # in all, nor its failure (which may name them)
            mine = whole or s["audience"] != "owner"
            out.append({"source": s["key"], "app": s["app"], "app_title": s.get("app_title") or s["title"],
                        "title": s["title"], "audience": s["audience"], "every": s["every"],
                        "rows": row.get("rows") if mine else None, "last_ok": row.get("last_ok"),
                        "last_try": row.get("last_try"), "error": (row.get("error") or "") if mine else "",
                        "took": row.get("took"), "reading": s["key"] in self.keeper.running})
        whole = viewer.operator or viewer.admin
        return {"sources": out, "problems": self.keeper.problems if whole else [],
                "viewer": {"name": viewer.name, "admin": viewer.admin, "operator": viewer.operator,
                           "via_link": viewer.via_link},
                # the index's size is the admins'; a person is told the rows of the sources listed to them
                "rows": self.index.count() if whole else sum(s["rows"] or 0 for s in out)}

    def reindex(self, params: dict, viewer: core.Viewer) -> list:
        if not (viewer.operator or viewer.admin):
            raise PermissionError("רענון המקורות הוא של מנהלי הלשכה")
        want = (params.get("source") or "").strip()
        self.keeper.reload()
        chosen = [s for s in self.keeper.sources if not want or s["key"] == want or s["app"] == want]
        if want and not chosen:
            raise core.Bad(f"no declared source «{want}» — `dgo search sources` lists them")
        accept = params.get("accept_shrink") in ("1", "true", "yes")
        return [self.keeper.read(s, accept_shrink=accept) for s in chosen]


SERVICE: Service | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "search/1"

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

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

    def _route(self):
        # «//host/x» is a path here, never an address: urlsplit would read `host` as a network location
        u = urllib.parse.urlsplit("/" + self.path.lstrip("/"))
        params = dict(urllib.parse.parse_qsl(u.query))
        path = u.path.rstrip("/") or "/"
        if path == "/healthz":
            return self._json(*SERVICE.health())
        if path == world.WELL_KNOWN and self.command in ("GET", "HEAD"):
            return self._json(200, world.world())         # furniture, and not a word of what is found (world.py)
        if path.startswith("/static/") and self.command in ("GET", "HEAD"):
            return self._static(path[len("/static/"):])   # the screen's own files hold no record: it says «sign in»
        viewer, why = viewer_of(self)
        if viewer is None:
            if not path.startswith("/api/"):
                return self._static("index.html")          # the screen says it itself, from /api/sources' 401
            return self._json(401, {"ok": False, "detail": why or NO_SESSION["he"], "detail_en": NO_SESSION["en"]})
        if self.command in ("GET", "HEAD"):
            if path == "/api/search":
                return self._json(200, {"ok": True, "op": "query", "data": SERVICE.search(params, viewer)})
            if path == "/api/sources":
                return self._json(200, {"ok": True, "op": "sources", "data": SERVICE.sources(viewer)})
            if path.startswith("/api/"):
                return self._json(404, {"ok": False, "detail": "not found"})
            return self._static("index.html")             # every screen's address is the one page (q/…, sources)
        if self.command == "POST" and path == "/api/reindex":
            # an admin's browser sent here by another site's page is not the admin asking (a sibling host's form): a
            # session's POST carries a header no form can send, and a browser that names the site names this one. An
            # older browser that sends no Sec-Fetch-Site is held by the header alone (the second reader's find).
            # The token and the loopback (the CLI) are no browser's: they are asked neither.
            if not viewer.operator and (
                    not self.headers.get("X-Requested-With")
                    or (self.headers.get("Sec-Fetch-Site") or "same-origin") not in ("same-origin", "none")):
                raise PermissionError("רענון המקורות נשלח מאתר אחר — נדחה")
            return self._json(200, {"ok": True, "op": "reindex", "data": SERVICE.reindex(params, viewer)})
        return self._json(405, {"ok": False, "detail": "method not allowed"})

    def _safe(self):
        try:
            self._route()
        except core.Bad as e:
            self._json(400, {"ok": False, "detail": str(e)})
        except PermissionError as e:
            self._json(403, {"ok": False, "detail": str(e)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:                           # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"ok": False, "detail": f"{type(e).__name__}: {e}"})

    do_GET = do_HEAD = do_POST = _safe

    def log_message(self, *a):                           # quiet: the edge logs the requests
        pass


def main() -> int:
    global SERVICE
    SERVICE = Service(publish=publisher())
    core.log(f"«חיפוש» on :{PORT}: {len(SERVICE.keeper.sources)} sources declared by "
             f"{len(SERVICE.keeper.apps())} apps, {SERVICE.index.count()} rows kept")
    if DB != ":memory:":
        threading.Thread(target=lambda: core.log(f"the index read from disk in {core.warm(DB):.1f} s"),
                         name="warm", daemon=True).start()
    SERVICE.clock = threading.Thread(target=SERVICE.keeper.run_forever, name="keeper", daemon=True)
    SERVICE.clock.start()
    threading.Thread(target=core.listen, args=(SERVICE.keeper,), name="streams", daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    srv.daemon_threads = True
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
