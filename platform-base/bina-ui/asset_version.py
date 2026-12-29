"""asset_version.py — the browser keeps an app's scripts and styles until their content changes (DGO-4402).

    try:
        import asset_version                                # mounted read-only at /opt/dgo/asset_version.py
        asset_version.flask(app, "static", pages={"index"})  # `pages`: the endpoints that answer the app's own page
    except Exception as e:                                  # not mounted, or broken: the app starts, and says so
        print("[app] its files are asked for on every opening:", e, file=sys.stderr, flush=True)

A FastAPI or Starlette app: asset_version.asgi(app, <the static folder>, pages={"index"}, prefix="static/").

WHY. An app's files went out `no-cache`, so on every opening the browser asked the office about each file it already had:
0.15 to 0.3 s a turn from a phone, 15 files in «קבצים» (measured 2026-12-27). The console solved it for its own shell at its
image's build (platform-base/console/stamp_assets.py, DGO-3095); this is the same rule for any app, at the answer.

THE RULE. The page names each of its own files with the content's version, `js/core.js?v=<sha256[:12]>`, and an address
whose version is the file's own is kept a year. The page itself is asked for every time, as before (`no-cache` is said for an
app that says nothing): so an update is seen at once, and brings only the files that changed. An address with another
version, or none, is asked for again as before.

THE TRAP, and why the page's ETag is made here: a server's own ETag for the page is the page FILE's. When only a script
changed, the browser was told «not changed» about a page naming the old script, and would keep it for a year. The ETag here
is of the page as it is sent, versions included, and the file's own date is not sent with it.

ONLY THE APP'S OWN PAGE, by endpoint: a person's HTML file, opened through the same server, is theirs and is not rewritten.
"""
import hashlib
import os
import re
import time
import urllib.parse

#: a src or href in a page that names a .js or .css of this app: relative or from the root, no other host, no query yet
REF = re.compile(rb'(\s(?:src|href)=")(?!//|[A-Za-z][A-Za-z0-9+.-]*:)(/?)([A-Za-z0-9._/-]+\.(?:js|css))(")')
KEEP = "private, max-age=31536000, immutable"               # private: the files are behind the office's sign-in
#: what would make the server answer a part, or «not changed», by a file's date instead of by what is sent here
CONDITIONS = ("HTTP_IF_NONE_MATCH", "HTTP_IF_MODIFIED_SINCE", "HTTP_IF_MATCH", "HTTP_IF_UNMODIFIED_SINCE", "HTTP_RANGE", "HTTP_IF_RANGE")
_seen = {}


def version(path):
    """The first 12 of the file's sha256; read again only when the file on the disk is another. One written in the last two
    seconds is always read: a second write in the same tick of the clock, of the same size, looks like the first."""
    st = os.stat(path)
    mark = (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
    held = _seen.get(path)
    if held is None or held[0] != mark:
        with open(path, "rb") as f:
            held = (mark, hashlib.sha256(f.read()).hexdigest()[:12])
        if time.time_ns() - st.st_mtime_ns > 2_000_000_000:
            _seen[path] = held
    return held[1]


def find(root, rel):
    """The file `rel` of the app's static folder, or None: never one outside it."""
    full = os.path.normpath(os.path.join(root, rel))
    return full if full.startswith(os.path.join(root, "")) and os.path.isfile(full) else None


def stamp(html, root, prefix=""):
    """The page's bytes, each file of `root` in it named with its version. `prefix`: where the app serves `root` from."""
    def one(m):
        rel = m.group(3).decode()
        full = find(root, rel[len(prefix):]) if rel.startswith(prefix) else None
        return m.group(0) if full is None else b"".join((m[1], m[2], m[3], b"?v=", version(full).encode(), m[4]))
    return REF.sub(one, html)


def flask(app, static, pages, prefix=""):
    """Register the rule on a Flask app whose files in `static` are served under `prefix` (default: the root)."""
    from flask import request

    root = os.path.abspath(os.path.join(app.root_path, static))

    @app.before_request
    def _answered_whole():
        # The page is judged below, by the ETag made here. A file asked for by its version is sent again, never «not
        # changed»: that answer's own `no-cache` would replace the year the browser holds. Any other file is as it was,
        # also where one catch-all view answers both.
        rel = request.path.lstrip("/")
        a_file = rel.startswith(prefix) and not rel.endswith(".html") and find(root, rel[len(prefix):])
        if (request.args.get("v") if a_file else request.endpoint in pages):
            request.environ["asset_version.asked"] = request.environ.get("HTTP_IF_NONE_MATCH", "")
            for name in CONDITIONS:
                request.environ.pop(name, None)

    @app.after_request
    def _versioned(resp):
        if resp.status_code != 200 or request.method not in ("GET", "HEAD"):
            return resp
        if request.endpoint in pages and resp.mimetype == "text/html":
            resp.direct_passthrough = False
            page = stamp(resp.get_data(), root, prefix)
            resp.set_data(page)
            resp.headers.pop("Last-Modified", None)
            resp.headers.setdefault("Cache-Control", "no-cache")
            resp.set_etag(hashlib.sha256(page).hexdigest()[:20])
            if resp.get_etag()[0] in re.findall(r'"([^"]*)"', request.environ.get("asset_version.asked", "")):
                resp.status_code = 304
                resp.set_data(b"")
                resp.headers.pop("Content-Length", None)
            return resp
        asked = request.args.get("v")
        rel = request.path.lstrip("/")
        if asked and rel.startswith(prefix) and rel.endswith((".js", ".css")) and resp.mimetype != "text/html":
            full = find(root, rel[len(prefix):])
            if full and version(full) == asked:
                resp.headers["Cache-Control"] = KEEP
        return resp


def asgi(app, static, pages, prefix=""):
    """Register the rule on a FastAPI or Starlette app. `pages`: the names of the functions that answer the app's own page."""
    Asgi(None, static, pages, prefix)                       # the framework builds it at the first request: what fails, fails here
    app.add_middleware(Asgi, static=static, pages=pages, prefix=prefix)


class Asgi:
    """The rule as a middleware; registered by asgi()."""

    def __init__(self, app, static, pages, prefix=""):
        self.app, self.root, self.pages, self.prefix = app, os.path.abspath(static), pages, prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "GET":
            return await self.app(scope, receive, send)
        rel, headers = scope["path"].lstrip("/"), scope["headers"]
        held = b", ".join(v for k, v in headers if k == b"if-none-match").decode("latin-1")
        asked = urllib.parse.parse_qs(scope.get("query_string", b"").decode("latin-1")).get("v", [""])[0]
        full = find(self.root, rel[len(self.prefix):]) if asked and rel.startswith(self.prefix) and rel.endswith((".js", ".css")) else None
        if full:
            # by its version it is sent whole, never «not changed»: as in flask() above
            dropped = {c[len("HTTP_"):].replace("_", "-").lower().encode() for c in CONDITIONS}
            scope = {**scope, "headers": [h for h in headers if h[0] not in dropped]}
        start, body = None, []

        async def out(m):
            nonlocal start
            if m["type"] == "http.response.start" and m["status"] == 200:
                sent = dict(m["headers"])
                html = sent.get(b"content-type", b"").startswith(b"text/html")
                if full and not html and version(full) == asked:
                    m = {**m, "headers": [h for h in m["headers"] if h[0] != b"cache-control"] + [(b"cache-control", KEEP.encode())]}
                elif html and getattr(scope.get("endpoint"), "__name__", "") in self.pages:
                    start = m
                    return
            elif start is not None and m["type"] == "http.response.body":
                body.append(m.get("body", b""))
                if m.get("more_body"):
                    return
                page = stamp(b"".join(body), self.root, self.prefix)
                tag = hashlib.sha256(page).hexdigest()[:20]
                same = tag in re.findall(r'"([^"]*)"', held)
                kept = [h for h in start["headers"] if h[0] not in (b"etag", b"last-modified", b"content-length")]
                if b"cache-control" not in [h[0] for h in kept]:
                    kept.append((b"cache-control", b"no-cache"))    # said, or the browser decides for itself how long
                kept += [(b"etag", f'"{tag}"'.encode())] + ([] if same else [(b"content-length", str(len(page)).encode())])
                await send({**start, "status": 304 if same else 200, "headers": kept})
                m = {"type": "http.response.body", "body": b"" if same else page}
            await send(m)

        await self.app(scope, receive, out)
