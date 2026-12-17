"""The shell's assets carry their content's version, and that URL is kept a year (DGO-3095 cell 5.8).

Measured at the real address before: each warm load revalidated 13 of 13 assets through the door (160–440 ms each,
7.7 s at load 70). stamp_assets.py writes `?v=<sha256[:12]>` into the pages at the image's build; spa() answers that
URL immutable, any other v (or none) no-cache. The Go twin is held to the same answers by oracle_test.go.

Run: python -m pytest platform-base/console/test_asset_version.py -q
"""
import hashlib
import os
import pathlib
import shutil
import tempfile
import types

HERE = pathlib.Path(__file__).parent
app = types.ModuleType("console_asset_version_under_test")
app.__file__ = str(HERE / "app.py")
exec(compile((HERE / "app.py").read_text(encoding="utf-8"), str(HERE / "app.py"), "exec"), app.__dict__)
stamp = types.ModuleType("stamp_assets_under_test")
exec(compile((HERE / "stamp_assets.py").read_text(encoding="utf-8"), "stamp_assets.py", "exec"), stamp.__dict__)


def v(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def test_the_build_stamps_each_asset_a_page_names_and_nothing_else():
    d = pathlib.Path(tempfile.mkdtemp())
    try:
        (d / "app.js").write_bytes(b"console.log(1)\n")
        (d / "icons").mkdir()
        (d / "icons" / "a.svg").write_bytes(b"<svg/>")
        (d / "style.css").write_bytes(b"body{}\n")
        (d / "index.html").write_text(
            '<link rel="stylesheet" href="/style.css"/><script src="/app.js"></script>'
            '<img src="/icons/a.svg"><script src="/gone.js"></script><script src="/app.js?x=1"></script>'
            '<a href="/m/apps">x</a><script src="https://cdn.example/app.js"></script>', encoding="utf-8")
        (d / "notes.txt").write_text('src="/app.js"', encoding="utf-8")
        assert stamp.stamp(str(d)) == 3
        html = (d / "index.html").read_text(encoding="utf-8")
        assert f'href="/style.css?v={v(b"body{}" + chr(10).encode())}"' in html
        assert f'src="/app.js?v={v(b"console.log(1)" + chr(10).encode())}"' in html
        assert f'src="/icons/a.svg?v={v(b"<svg/>")}"' in html
        assert 'src="/gone.js"' in html, "a file static/ does not hold is left as it is"
        assert 'src="/app.js?x=1"' in html, "a reference with a query of its own is left as it is"
        assert 'href="/m/apps"' in html and 'src="https://cdn.example/app.js"' in html
        assert (d / "notes.txt").read_text(encoding="utf-8") == 'src="/app.js"', "only pages are stamped"
        assert stamp.stamp(str(d)) == 0, "a stamped page is not stamped twice"
    finally:
        shutil.rmtree(d)


def test_the_url_that_names_the_files_content_is_kept_a_year_and_no_other(monkeypatch):
    d = pathlib.Path(tempfile.mkdtemp())
    try:
        shutil.copy(HERE / "static" / "index.html", d / "index.html")
        (d / "app.js").write_bytes(b"var a = 1;\n")
        monkeypatch.setattr(app, "STATIC", str(d))
        monkeypatch.setattr(app, "_first_run", lambda: False)
        c = app.app.test_client()
        ok = v(b"var a = 1;\n")
        assert c.get(f"/app.js?v={ok}").headers["Cache-Control"] == "private, max-age=31536000, immutable"
        for url in ("/app.js", "/app.js?v=000000000000", f"/app.js?v={ok.upper()}", f"/no/such/thing?v={ok}"):
            assert c.get(url).headers["Cache-Control"] == "no-cache", url
        app._ASSET_V.clear()                                # the second reader: a path's spellings are one file
        for spelling in ("app.js", "./app.js", "././app.js"):
            assert app.asset_version(os.path.join(str(d), spelling)) == ok
        assert len(app._ASSET_V) == 1, "one file, one entry, however its path is spelled"
        (d / "app.js").write_bytes(b"var a = 2;\n")             # a deploy: the old URL is no longer the file's
        assert c.get(f"/app.js?v={ok}").headers["Cache-Control"] == "no-cache"
        idx = v((d / "index.html").read_bytes())
        assert c.get(f"/?v={idx}").headers["Cache-Control"] == "private, max-age=31536000, immutable"
        assert c.get("/").headers["Cache-Control"] == "no-cache", "the page itself is always asked again"
    finally:
        shutil.rmtree(d)
