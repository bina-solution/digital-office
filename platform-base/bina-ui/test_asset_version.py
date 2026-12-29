#!/usr/bin/env python3
"""asset_version.py on a small Flask app (DGO-4402): what the browser keeps, and that an update is always seen.

    python3 platform-base/bina-ui/test_asset_version.py

Where Flask is not installed (the QA app's runner) all but its binding is tested, and the line says so; the whole of it runs
in CI, and in any Flask app's image.
"""
import asyncio
import os
import pathlib
import re
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import asset_version  # noqa: E402

try:
    from flask import Flask, Response, send_from_directory
except ImportError:
    Flask = None

FAILS = []
S = pathlib.Path(tempfile.mkdtemp(prefix="assets-")) / "static"


def check(ok, what):
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        FAILS.append(what)


def put(name, text):
    f = S / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


PAGE = ('<html><head><link rel="stylesheet" href="app.css"><script src="/js/core.js"></script><script src="js/gone.js"></script>'
        '<script src="https://other.example/js/core.js"></script><script src="//other.example/app.css"></script>'
        '<script src="js/core.js?v=1"></script><script src="../secret.js"></script><a href="js/core.js.html">x</a></head></html>')
put("index.html", PAGE)
put("app.css", "a{}")
put("js/core.js", "one")
(S.parent / "secret.js").write_text("no", encoding="utf-8")


def names(page):
    return dict(re.findall(r'"/?([a-z/]+\.(?:css|js))\?v=([0-9a-f]{12})"', page if isinstance(page, str) else page.get_data(as_text=True)))


def rule():
    """The rule on its own: what is named, by what, and what is not."""
    page = asset_version.stamp(PAGE.encode(), str(S)).decode()
    v = names(page)
    check(set(v) == {"app.css", "js/core.js"}, "each of the app's own files in the page carries its version")
    for left in ('"js/gone.js"', '"https://other.example/js/core.js"', '"//other.example/app.css"', '"js/core.js?v=1"',
                 '"../secret.js"', '"js/core.js.html"'):
        check(left in page, f"left as it was: {left}")
    put("js/core.js", "two")
    after = names(asset_version.stamp(PAGE.encode(), str(S)).decode())
    check(after["js/core.js"] != v["js/core.js"] and after["app.css"] == v["app.css"], "a changed file has another version, the rest keep theirs")
    under = asset_version.stamp(b'<script src="static/js/core.js"></script><script src="js/core.js"></script>', str(S), "static/").decode()
    check(under.count("?v=") == 1 and "static/js/core.js?v=" in under, "served under a prefix: only what is under it")
    check(asset_version.find(str(S), "../secret.js") is None, "no file outside the static folder")
    old = asset_version.time.time() - 60
    os.utime(S / "app.css", (old, old))
    first = asset_version.version(str(S / "app.css"))
    check(str(S / "app.css") in asset_version._seen and str(S / "js/core.js") not in asset_version._seen,
          "a file at rest is read once, one just written is read each time")
    put("app.css", "b{}")
    check(asset_version.version(str(S / "app.css")) != first, "…and once it changes, again")
    put("js/core.js", "one")


def in_asgi():
    """The other binding, over the smallest app that speaks the protocol: Starlette is not needed to test it."""
    def index():
        pass

    async def small(scope, receive, send):
        path, h = scope["path"], dict(scope["headers"])
        f = S / path[len("/static/"):] if path.startswith("/static/") else S / "index.html"
        scope["endpoint"] = index if path == "/" else None
        kind = b"text/html; charset=utf-8" if f.suffix == ".html" else b"text/javascript"
        same = b"if-none-match" in h and path.startswith("/static/")
        data = b"" if same else f.read_bytes()
        await send({"type": "http.response.start", "status": 304 if same else 200, "headers": [
            (b"content-type", kind), (b"content-length", str(len(data)).encode()), (b"etag", b'"the-file"'),
            (b"last-modified", b"x"), (b"cache-control", b"no-cache")]})
        await send({"type": "http.response.body", "body": data[:40], "more_body": True})
        await send({"type": "http.response.body", "body": data[40:]})

    async def silent(scope, receive, send):
        async def out(m):
            await send({**m, "headers": [h for h in m["headers"] if h[0] != b"cache-control"]} if "headers" in m else m)
        await small(scope, receive, out)

    kept = asset_version.Asgi(small, str(S), {"index"}, "static/")

    def get(path, method="GET", kept=kept, **headers):
        said = []

        async def send(m):
            said.append(m)
        path, _, q = path.partition("?")
        asyncio.run(kept({"type": "http", "method": method, "path": path, "query_string": q.encode(),
                          "headers": [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]}, None, send))
        return said[0]["status"], {k.decode(): v.decode() for k, v in said[0]["headers"]}, b"".join(m.get("body", b"") for m in said[1:]).decode()

    put("index.html", '<script src="static/js/core.js"></script><script src="js/core.js"></script>')
    put("js/core.js", "one")
    code, h, page = get("/")
    v = re.findall(r'"static/js/core\.js\?v=([0-9a-f]{12})"', page)
    check(code == 200 and len(v) == 1 and page.count("?v=") == 1 and h["content-length"] == str(len(page)), "ASGI: the page, in parts, comes whole and named")
    check(h["cache-control"] == "no-cache" and "last-modified" not in h and h["etag"] != '"the-file"', "…asked for every time, by its own ETag")
    check(get("/", if_none_match="W/" + h["etag"])[0::2] == (304, ""), "…and not changed: 304")
    check(get("/static/js/core.js?v=" + v[0], if_none_match='"the-file"')[1]["cache-control"] == asset_version.KEEP, "a file by its version: whole, and kept")
    check(get("/static/js/core.js", if_none_match='"the-file"')[0] == 304, "…without one: as before")
    check(get("/static/js/core.js?v=000000000000")[1]["cache-control"] == "no-cache", "…with another: asked for again")
    quiet = asset_version.Asgi(silent, str(S), {"index"}, "static/")
    check(get("/", kept=quiet)[1]["cache-control"] == get("/", kept=quiet, if_none_match=h["etag"])[1]["cache-control"] == "no-cache",
          "a page its app says nothing about is asked for every time")
    code, twice, page = get("//static/js/core.js?v=" + v[0])
    check("immutable" not in twice["cache-control"], "an address that only looks like the file's, answered by a page, is not kept")

    class App:
        added = None

        def add_middleware(self, cls, **kw):
            self.added = cls(small, **kw)

    a = App()
    asset_version.asgi(a, str(S), {"index"}, prefix="static/")
    check((a.added.root, a.added.prefix) == (str(S), "static/"), "asgi() registers it")
    put("js/core.js", "two")
    code, _, page = get("/", if_none_match=h["etag"])
    check(code == 200 and v[0] not in page, "only a script changed: the page comes whole, naming the new one")
    check("?v=" not in get("/other")[2] and get("/other")[1]["etag"] == '"the-file"', "an answer that is not the app's page is not touched")
    check("?v=" not in get("/", method="HEAD")[2], "only a GET is")
    put("index.html", PAGE)
    put("js/core.js", "one")


def in_flask():
    app = Flask(__name__, root_path=str(S.parent), static_folder="static", static_url_path="")

    @app.get("/")
    def index():
        return send_from_directory(str(S), "index.html")

    @app.get("/file/<name>")
    def theirs(name):
        return Response(PAGE, mimetype="text/html")

    asset_version.flask(app, "static", pages={"index"})
    c = app.test_client()

    # the other shape: one catch-all route that answers the page and the files, under any path
    two = Flask("two", root_path=str(S.parent), static_folder=None)

    @two.get("/", defaults={"p": "index.html"})
    @two.get("/<path:p>")
    def spa(p):
        return send_from_directory(str(S), p if (S / p).is_file() else "index.html")

    asset_version.flask(two, "static", pages={"spa"})
    d = two.test_client()

    r = c.get("/")
    v = names(r)
    check(set(v) == {"app.css", "js/core.js"}, "each of the app's own files in the page carries its version")
    kept = c.get(f"/js/core.js?v={v['js/core.js']}")
    check(kept.headers["Cache-Control"] == asset_version.KEEP and kept.data == b"one", "an address with the file's version is kept")
    for q in ("", "?v=000000000000", "?v="):
        check("immutable" not in c.get("/js/core.js" + q).headers.get("Cache-Control", ""), f"asked for again: js/core.js{q}")
    check(c.get("/js/gone.js?v=" + v["js/core.js"]).status_code == 404, "a file that is not there is not kept")

    # the page is asked for every time, and «not changed» is said of the page as it was sent
    tag = r.headers["ETag"]
    check("Last-Modified" not in r.headers, "the page's own date is not sent: a script may be newer than it")
    again = c.get("/", headers={"If-None-Match": tag})
    check(again.status_code == 304 and again.data == b"" and again.headers["ETag"] == tag, "the same page: 304")
    check(c.get("/", headers={"If-None-Match": "W/" + tag}).status_code == 304, "…through a proxy that weakened the tag")
    head = c.head("/")
    check(head.status_code == 200 and head.data == b"", "HEAD is answered")

    # THE TRAP: only a script changed, the page file did not
    st = os.stat(S / "index.html")
    put("js/core.js", "two")
    new = c.get("/", headers={"If-None-Match": tag, "If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT"})
    check(new.status_code == 200 and names(new)["js/core.js"] != v["js/core.js"] and os.stat(S / "index.html").st_mtime_ns == st.st_mtime_ns,
          "a script changed and the page did not: the page comes whole, naming the new one")
    check(names(new)["app.css"] == v["app.css"], "…and what did not change keeps its address")
    old = c.get(f"/js/core.js?v={v['js/core.js']}")
    check(old.data == b"two" and "immutable" not in old.headers.get("Cache-Control", ""), "the old address is never kept with the new content")

    deep = d.get("/folder/a")
    check(names(deep) == names(new) and d.get("/").headers["ETag"] == deep.headers["ETag"], "one route for all: a deep link is the same page")
    css = d.get("/app.css")
    check(d.get("/app.css", headers={"If-None-Match": css.headers["ETag"]}).status_code == 304, "…a file asked for again is still «not changed»")
    check(d.get("/app.css?v=" + v["app.css"]).headers["Cache-Control"] == asset_version.KEEP, "…and kept by its version")

    check("?v=1" in c.get("/file/a.html").get_data(as_text=True) and not names(c.get("/file/a.html")), "a person's own HTML is not rewritten")

    # «not changed» about a versioned file would take its year away: it is sent whole, and kept
    now = names(c.get("/"))["js/core.js"]
    for who, web in (("static", c), ("one route", d)):
        plain = web.get("/js/core.js")
        r = web.get("/js/core.js?v=" + now, headers={"If-None-Match": plain.headers["ETag"]})
        check(r.status_code == 200 and r.data == b"two" and r.headers["Cache-Control"] == asset_version.KEEP, f"asked again by version: whole, and kept ({who})")
        check(web.get("/js/core.js", headers={"If-None-Match": plain.headers["ETag"]}).status_code == 304, f"…without one: «not changed», as before ({who})")
    for h in ({"Range": "bytes=0-9"}, {"If-Match": c.get("/").headers["ETag"]}):
        r = c.get("/", headers=h)
        check(r.status_code == 200 and names(r)["js/core.js"] == now, f"the page is never sent in part, or refused: {next(iter(h))}")


def main():
    rule()
    in_asgi()
    if Flask is None:
        print("flask is not here: its binding is tested in CI, the rule and the ASGI one here")
    else:
        in_flask()
    print(f"\n{len(FAILS)} failed")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
