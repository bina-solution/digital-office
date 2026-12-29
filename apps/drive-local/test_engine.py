"""test_engine — the office storage as an engine of «קבצים» (DGO-1500, apps/drive/ENGINES.md).

    python3 apps/drive-local/test_engine.py        (flask + requests: the engine's image has them)

What is held: names and paths (moved here from apps/drive/test_core.py with the code they test); /ops
says drive-engine.v1, the private protocol, and the prefixes «קבצים» hands over; a key is checked here —
an unknown one 401, another profile's 403, its own passes; the accounts are said in a person's words, the
first admin is the default, a row whose profile is gone says so; a drive_local account is added only with
a verified key and never removed from here; describe lists what a profile's drive can do, its pictures and
waveforms included; a call reaches the adapter and its errors keep their status; the share link serves the
bytes with the office's own serving headers — to every service, and to a browser that opens it the drive's
viewer of a PDF's pages or a picture (DGO-2718); the acting profile is the bound drive «קבצים» names, or the
key. The database is never reached: profiles and the share link's read are stood in.
"""
import importlib
import io
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DRIVE_LEDGER_PATH", os.path.join(tempfile.mkdtemp(prefix="drive-local-"), "ledger.json"))
os.environ.setdefault("DRIVE_CACHE_DIR", tempfile.mkdtemp(prefix="drive-local-cache-"))


def _have(name, **attrs):
    try:
        importlib.import_module(name)
    except Exception:                               # noqa: BLE001 — a driver nothing here calls
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        sys.modules[name] = mod


class _NoDB(Exception):
    pass


def _refuse(**_kw):
    raise _NoDB("no database in this test")


_have("psycopg2", OperationalError=_NoDB, InterfaceError=_NoDB, connect=_refuse)
_have("psycopg2.pool", ThreadedConnectionPool=lambda *a, **kw: _refuse())
sys.modules["psycopg2"].pool = sys.modules["psycopg2.pool"]

import requests  # noqa: E402

requests.get = requests.post = lambda *a, **kw: (_ for _ in ()).throw(requests.ConnectionError("no network"))
import engine  # noqa: E402
import local  # noqa: E402
import profiles  # noqa: E402

FAILS = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAILS.append(what)


PROFILES = {"admin": {"id": "admin", "display_name": "מנהל", "is_admin": True, "status": "active", "instance_id": "drive_local-admin"},
            "user2": {"id": "user2", "display_name": "משתמש 2", "is_admin": False, "status": "active", "instance_id": "drive_local-user2"}}
KEYS = {"k-admin": "admin", "k-user2": "user2"}
VAULT = [{"id": "drive_local-admin", "protocol": "drive_local", "label": "admin", "account_hint": "admin"},
         {"id": "drive_local-user2", "protocol": "drive_local", "label": "user2", "account_hint": "user2"},
         {"id": "drive_local-gone", "protocol": "drive_local", "label": "gone", "account_hint": "gone"}]
profiles.by_key = lambda key: PROFILES.get(KEYS.get(key))
profiles.get = lambda pid: PROFILES.get(pid)
profiles.by_instance = lambda iid: next((p for p in PROFILES.values() if p["instance_id"] == iid), None)
profiles.first_admin = lambda: PROFILES["admin"]
engine.cx.get_instance = lambda cid: next((i for i in VAULT if i["id"] == cid), None)
ADDED = []
engine.cx.add_instance = lambda proto, label, secret, hint=None: (ADDED.append((proto, label, hint)) or {"id": "drive_local-new"}, 201)
c = engine.app.test_client()


def main() -> int:
    # ── names and paths ──
    check(local.split_path("/פגישות//2026-10-28/") == ["פגישות", "2026-10-28"], "a path splits into NFC segments")
    for bad, what in (("/a/../b", "'..' is refused"),):
        try:
            local.split_path(bad)
            check(False, what)
        except Exception as e:      # AdapterError
            check(getattr(e, "status", 0) == 400, what)
    try:
        local.clean_name("a/b")
        check(False, "a name with / is refused")
    except Exception as e:
        check(getattr(e, "status", 0) == 400, "a name with / is refused")
    # DGO-4184: a replaced file stays the file it was, and what it held is in the trash BEFORE it is overwritten
    did, dropped, there, refused = [], [], 2, 0
    facts = [("lfNew", "a (2).html", "ld1", "m2", 9, "text/html", "d2"), ("lfOld", "a.html", "ld1", "m1", 5, "text/html", "d1")]

    class Cur:
        def execute(self, sql, args):
            did.append((sql.split()[0], args))

        def fetchall(self):
            return [("lfOld",)]

    def ask(sql, args=()):
        did.append((sql.split()[0], args))
        return facts[-there:] if sql.startswith("SELECT") else []

    def copy(url, json=None, headers=None, **kw):
        did.append(("copy", json["sourceKey"], json["destinationKey"], headers["x-upsert"]))
        no = sum(d[0] == "copy" for d in did) == refused
        return types.SimpleNamespace(raise_for_status=lambda: (_ for _ in ()).throw(requests.HTTPError("no")) if no else None)

    import contextlib
    keep = (local.tx, local.q, local.advisory_lock, list(local.ON_REPLACE), requests.post, requests.delete)
    local.tx, local.ON_REPLACE[:] = lambda: contextlib.nullcontext(Cur()), [dropped.extend]
    local.q, local.advisory_lock = ask, lambda key: contextlib.nullcontext(True)
    requests.post = copy
    requests.delete = lambda url, **kw: did.append(("drop", url.rsplit("/", 1)[1])) or types.SimpleNamespace(status_code=200)
    try:
        ad = local.LocalAdapter.__new__(local.LocalAdapter)
        ad.profile_id, ad._file = "admin", lambda fid: {"id": fid}
        got, kept = ad.take_content("lfOld", "lfNew"), did[1][2]
        check(got == {"id": "lfOld"} and did[1:] == [
            ("copy", "lfOld", kept, "true"),
            ("INSERT", (kept, "admin", "a.html", "ld1", local.public_link(kept), "m1", 5, "text/html", "d1")),
            ("copy", "lfNew", "lfOld", "true"), ("UPDATE", ("m2", 9, "text/html", "d2", "lfOld", "admin")),
            ("DELETE", ("lfNew", "admin")), ("drop", "lfNew")] and dropped == ["lfOld", "lfNew"],
            "a replace: what the file held is kept in the trash first, then its own object takes the new bytes and its row their facts")
        for refused, want, what in ((1, ["SELECT", "copy", "drop"], "the first copy refused: nothing was touched"),
                                    (2, ["SELECT", "copy", "INSERT", "copy", "copy"], "the second refused: the file's own bytes are put back")):
            did.clear()
            try:
                ad.take_content("lfOld", "lfNew")
                check(False, what)
            except requests.HTTPError:
                check([d[0] for d in did] == want and (refused == 1 or did[-1][1:3] == (did[1][2], "lfOld")), what)
        did.clear()
        there, refused = 1, 0
        try:
            ad.take_content("lfOld", "lfNew")
            check(False, "a file no longer there is not replaced")
        except local.AdapterError as e:
            check(e.status == 409 and len(did) == 1, "a file no longer there is refused (409), and nothing is written")
    finally:
        local.tx, local.q, local.advisory_lock, local.ON_REPLACE[:], requests.post, requests.delete = keep
    ids = {local.new_id("lf") for _ in range(2000)}
    check(len(ids) == 2000 and all(i.startswith("lf") for i in ids), "ids are unique and carry their kind")

    # ── /ops ──
    o = c.get("/ops").get_json()
    check(o["ok"] and o["interface"] == "drive-engine.v1" and o["for"] == "drive" and o["kind"] == "engine",
          "/ops: drive-engine.v1, an engine of «קבצים»")
    check(o["protocols"] == {"drive_local": {"private": True}} and o["routes"] == ["/engine/", "/file/d/"],
          "…its private protocol, and the prefixes «קבצים» hands over")
    check(o["providers"][0]["auth_methods"][0]["protocol"] == "drive_local" and o["ladder"][0]["state"] == "in-use",
          "…its row of the connect dialog's catalogue, and its ladder")

    # ── a key ──
    E = engine.ENGINE
    for key, cid, want, what in (("nope", "drive_local-admin", 401, "an unknown key is a 401"),
                                 ("k-user2", "drive_local-admin", 403, "another profile's key is a 403"),
                                 ("k-admin", "drive_local-admin", 0, "the profile's own key passes")):
        try:
            E.check_key(cid, key)
            check(want == 0, what)
        except profiles.ProfileError as e:
            check(e.status == want, what)

    # ── accounts ──
    rows = {r["id"]: r for r in E.accounts(VAULT + [{"id": "drive_google_oauth-1", "protocol": "drive_google_oauth"}])}
    check(rows["drive_local-admin"]["label"] == "מנהל" and rows["drive_local-admin"]["is_admin"] and rows["drive_local-admin"]["default"],
          "an account is said in a person's words, and the first admin is the default")
    check(not rows["drive_local-user2"]["default"] and rows["drive_local-user2"]["profile_id"] == "user2", "…another profile is not")
    check(rows["drive_local-gone"]["status"] == "needs_action" and "אינו קיים" in rows["drive_local-gone"]["reason"],
          "a row whose profile is gone says so, instead of looking healthy")
    check("drive_google_oauth-1" not in rows, "an account of another engine is not this engine's to say")

    # ── connect / disconnect ──
    body, st = E.connect({"protocol": "drive_local", "label": "x", "secret": {"api_key": "nope"}})
    check(st == 400 and not ADDED, "a drive_local account with a key that is not verified is not added")
    body, st = E.connect({"protocol": "drive_local", "label": "x", "secret": {"api_key": "k-user2"}, "account_hint": "admin"})
    check(st == 400 and not ADDED, "…nor one whose hint names another profile")
    body, st = E.connect({"protocol": "drive_local", "label": "x", "secret": {"api_key": "k-user2"}})
    check(st == 201 and ADDED[-1] == ("drive_local", "x", "user2"), "a verified key is added, under its own profile")
    body, st = E.disconnect("drive_local-user2")
    check(st == 400 and body.get("profile_id") == "user2", "a profile is never removed from here (only in «ניהול פרופילים»)")

    # ── describe and a call, through the protocol ──
    ad = engine.EngineAdapter(VAULT[0], secret={"api_key": "k-admin", "profile_id": "admin"})
    engine.adapter_for = lambda cid: ad
    d = c.post("/v1/describe", json={"connection_id": "drive_local-admin"}).get_json()
    check(d["ok"] and d["private"] and d["profile_id"] == "admin" and "peaks" in d["methods"] and "file" in d["methods"]
          and {"thumb", "store_file", "content", "op_upload"} <= set(d["streams"]),
          "describe: a profile's drive, its pictures and waveforms included")
    ad.search = lambda term, limit=200: [{"id": "lf1", "name": term}]
    r = c.post("/v1/call/search", json={"connection_id": "drive_local-admin", "args": ["חוזה"]}).get_json()
    check(r["ok"] and r["result"] == [{"id": "lf1", "name": "חוזה"}], "a call reaches the adapter with its arguments")

    def missing(*_a, **_kw):
        raise local.AdapterError("הקובץ אינו קיים בדרייב של הפרופיל הזה", 404)
    ad.content = missing
    r = c.get("/v1/content?connection_id=drive_local-admin&id=x")
    check(r.status_code == 404 and r.headers.get("X-Drive-Engine-Error") == "adapter" and r.get_json()["kind"] == "adapter",
          "a byte answer that is an error says so in its header, with its status")
    r = c.post("/v1/call/nothing", json={"connection_id": "drive_local-admin"})
    check(r.status_code == 404, "a method outside the interface is not reached")
    r = c.post("/v1/call/search", json={"connection_id": "drive_local-admin"}, headers={"X-Drive-Profile-Key": "k-user2"})
    check(r.status_code == 403 and r.get_json()["kind"] == "profile", "a presented key of another profile is refused before the call")

    # ── the share link ──
    class Up:
        status_code, headers = 200, {"Content-Length": "4"}

        def iter_content(self, n):
            yield b"<b>x"

        def close(self):
            pass
    engine.public_stream = lambda oid, rng=None: (Up(), "page.html", "text/html", "m5") if oid == "lf1" else None
    r = c.get("/file/d/lf1/view")
    check(r.status_code == 200 and r.get_data() == b"<b>x" and r.headers.get("Content-Type", "").startswith("text/plain")
          and "sandbox" in (r.headers.get("Content-Security-Policy") or ""),
          "a share link serves the bytes; a user's page never runs (plain text, sandboxed)")
    check(c.get("/file/d/nope/view").status_code == 404, "…and a link to nothing (or to the trash) is a 404")

    # storage's database timed out once (544) on the owner's phone, msg 4033: the link asks again, and a person who
    # still gets nothing reads a Hebrew page — the JSON stays the services' answer
    class Down(Up):
        status_code = 544
    engine.STORAGE_RETRY_S = 0
    tries = []
    engine.public_stream = lambda oid, rng=None: tries.append(oid) or ((Down() if len(tries) == 1 else Up()),
                                                                      "film.mp4", "video/mp4", "m9")
    r = c.get("/file/d/lfm/view")
    check(r.status_code == 200 and r.get_data() == b"<b>x" and len(tries) == 2,
          "a storage 5xx is asked once more, and the second answer is served")
    engine.public_stream = lambda oid, rng=None: (Down(), "film.mp4", "video/mp4", "m9")
    real_public_file = engine.public_file
    engine.public_file = lambda oid: ("film.mp4", "video/mp4", "m9")     # a video: the viewer passes it to the bytes
    page = c.get("/file/d/lfm/view", headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    body = page.get_data(as_text=True)
    check(page.status_code == 502 and page.headers.get("Content-Type", "").startswith("text/html")
          and "נסו שוב" in body and '"error"' not in body,
          "…a browser that still gets nothing reads a Hebrew page with «נסו שוב», never the JSON")
    r = c.get("/file/d/lfm/view", headers={"Accept": "*/*"})
    check(r.status_code == 502 and (r.get_json() or {}).get("error") == "הקובץ אינו זמין באחסון",
          "…while a service still gets the JSON")
    engine.public_file = real_public_file

    # ── the viewer page: what a PERSON is given (DGO-3027) ──
    # Chrome on Android refuses a media document inside a frame — a video link dropped into the console's iframe showed
    # a black player at 0:00 on the owner's phone (2026-12-07). So a link opens a PAGE: one element around the bytes.
    engine.public_meta = lambda oid: {"lfv": ("clip.mp4", "video/mp4", 2537756),
                                      "lfp": ("report.pdf", "application/pdf", 900),
                                      "lfx": ("x.zip", "application/zip", 10)}.get(oid)
    r = c.get("/file/d/lfv/page")
    body = r.get_data(as_text=True)
    check(r.status_code == 200 and r.headers.get("Content-Type", "").startswith("text/html")
          and '<video controls playsinline preload="metadata" src="view">' in body and "2.4 MB" in body,
          "a video's share link opens a page with a player, its name and its size")
    check("frame-src 'self'" in (r.headers.get("Content-Security-Policy") or ""),
          "…and the page may frame only its own bytes")
    check("<iframe" in c.get("/file/d/lfp/page").get_data(as_text=True),
          "a PDF's page frames the PDF (it is the one inline type Chrome draws unsandboxed)")
    check("<video" not in c.get("/file/d/lfx/page").get_data(as_text=True)
          and "הורדה" in c.get("/file/d/lfx/page").get_data(as_text=True),
          "any other type is a card with the download, never a player around nothing")
    check(c.get("/file/d/nope/page").status_code == 404, "…and a page for a link to nothing is a 404")

    # ── the same link opened in a browser: the viewer (DGO-2718) ──
    from PIL import Image
    import media_jobs
    def pdf_of(*pages):
        out = io.BytesIO()          # Pillow writes a picture of w×h px as a page of w×h pt
        Image.new("RGB", pages[0], "white").save(out, "PDF", save_all=True,
                                                 append_images=[Image.new("RGB", p, "white") for p in pages[1:]])
        return out.getvalue()
    PDFS = {"pq": pdf_of((595, 842), (842, 595)), "tall": pdf_of((100, 6000)), "ahead": pdf_of(*[(595, 842)] * 3),
            "long": pdf_of(*[(595, 842)] * 3)}
    READS = []
    FILES = {"lf1": ("page.html", "text/html", "m5"), "pq": ('PQ 40015 <b>"x"</b>.pdf', "application/pdf", "m6"),
             "png": ("PQ 40015.png", "image/png", "m7"), "bad": ("broken.pdf", "application/pdf", "m8"),
             **{k: (k + ".pdf", "application/pdf", k) for k in ("tall", "ahead", "long")}}
    engine.public_file = lambda oid: FILES.get(oid)
    engine.public_stream = lambda oid, rng=None: (Up(), *FILES[oid]) if oid in FILES else None
    real_bytes, real_draw = media_jobs._bytes, media_jobs._draw
    media_jobs._bytes = lambda fid, limit=0: READS.append(fid) or PDFS.get(fid, b"not a pdf")
    CHROME = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8"
    SERVICES = {"python-requests / curl": "*/*", "urllib": None, "axios": "application/json, text/plain, */*",
                "n8n HTTP Request": "application/json,text/html,application/xhtml+xml,application/xml,text/*;q=0.9, image/*;q=0.8, */*;q=0.7",
                "Java HttpURLConnection": "text/html, image/gif, image/jpeg, *; q=.2, */*; q=.2"}
    for who, accept in SERVICES.items():
        r = c.get("/file/d/pq/view", headers={"Accept": accept} if accept else {})
        check(r.status_code == 200 and r.get_data() == b"<b>x" and r.headers.get("Content-Type") == "application/pdf"
              and r.headers.get("Vary") == "Accept", f"a service ({who}) still gets the bytes")
    for who, accept in {"Firefox": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                        "Safari": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}.items():
        check(c.get("/file/d/pq/view", headers={"Accept": accept}).headers.get("Content-Type", "").startswith("text/html"),
              f"{who} opening the link gets the viewer")
    r = c.get("/file/d/pq/view", headers={"Accept": CHROME})
    html = r.get_data(as_text=True)
    csp = r.headers.get("Content-Security-Policy") or ""
    check(r.status_code == 200 and r.headers.get("Content-Type", "").startswith("text/html") and r.headers.get("Vary") == "Accept"
          and "script" not in html.lower() and "default-src 'none'" in csp and "script-src" not in csp,
          "a browser opening the link gets the drive's own page: no script, its own CSP, Vary: Accept")
    check("sandbox" not in csp and "base-uri 'self'" in csp
          and html.lower().count("<base ") == 1 and '<base href="">' in html.split("<style>")[0],
          "…not sandboxed (its pictures keep the sign-in), and its own <base> is the link itself, so the console's "
          "proxy writes none of its own (console/app.py _inject_base) and every address stays relative to the link")
    check('src="?page=1&amp;v=m6"' in html and 'src="?page=2&amp;v=m6"' in html and 'src="?page=3' not in html and 'width="842" height="595"' in html
          and 'href="?dl=1"' in html and "width=device-width" in html and "img.pg{width:100%}" in html,
          "…every page of the PDF, each to the width of the screen, and a download button — addresses relative to the link")
    check("<b>" not in html and "<title>PQ 40015 &lt;b&gt;&quot;x&quot;&lt;/b&gt;</title>" in html,
          "…the document's name, escaped, without the extension a Hebrew line would draw backwards")
    check(c.get("/file/d/pq", headers={"Accept": CHROME}).headers.get("Content-Type", "").startswith("text/html"),
          "…on the short form of the link too")
    r = c.get("/file/d/png/view", headers={"Accept": CHROME})
    check(r.headers.get("Content-Type", "").startswith("text/html") and 'src="?raw=1"' in r.get_data(as_text=True),
          "a picture is drawn by the page, never wider than the screen")
    for q, what in (("?dl=1", "attachment"), ("?raw=1", "inline")):
        r = c.get("/file/d/pq/view" + q, headers={"Accept": CHROME})
        check(r.get_data() == b"<b>x" and r.headers.get("Content-Disposition", "").startswith(what),
              f"{q} is the bytes ({what}) for a browser too")
    r = c.get("/file/d/lf1/view", headers={"Accept": CHROME})
    check(r.get_data() == b"<b>x" and r.headers.get("Content-Type", "").startswith("text/plain"),
          "a type the viewer does not draw is the bytes, as before (a user's page still never runs)")
    r = c.get("/file/d/bad/view", headers={"Accept": CHROME})
    check(r.get_data() == b"<b>x" and r.headers.get("Content-Type") == "application/pdf",
          "a PDF the viewer cannot open is the bytes, not a page with nothing in it")
    READS.clear()
    c.get("/file/d/bad/view", headers={"Accept": CHROME})
    c.get("/file/d/bad/view?page=1")
    check(READS == [], "…and it is not read again on the next view, nor for a page of it (marked for a day)")
    check(c.get("/file/d/nope/view", headers={"Accept": CHROME}).status_code == 404, "…and the trash is a 404 to a browser too")
    r = c.get("/file/d/pq/view?page=2")
    im = Image.open(io.BytesIO(r.get_data())) if r.status_code == 200 else None
    check(r.headers.get("Content-Type") == "image/webp" and im is not None and im.size[0] == media_jobs.PAGE_WIDTH
          and abs(im.size[1] - round(media_jobs.PAGE_WIDTH * 595 / 842)) <= 2,
          "?page=2 is the PDF's second page as a picture, PAGE_WIDTH wide, in its own proportions")
    READS.clear()
    check(all(c.get(f"/file/d/{o}/view?page={n}").status_code == 404
              for o, n in (("pq", 3), ("pq", 299), ("pq", 0), ("pq", -1), ("png", 1), ("nope", 1))) and READS == [],
          "…a page that is not there (past the end, not a PDF, no such file) is a 404 — without reading the file again")
    r = c.get("/file/d/tall/view?page=1")
    im = Image.open(io.BytesIO(r.get_data())) if r.status_code == 200 else None
    check(im is not None and im.size[1] <= media_jobs.PAGE_MAX_H and im.size[0] < media_jobs.PAGE_WIDTH
          and abs(im.size[0] / im.size[1] - 100 / 6000) < 0.01,
          "a page taller than a picture may be is drawn narrower, in its proportions — never cut, never 16383+ px")

    drawn = []

    def draw(pg):
        drawn.append(pg)
        if len(drawn) == 2:                      # page 2, drawn ahead of page 1 from the same read
            raise RuntimeError("page 2 is broken")
        return real_draw(pg)
    media_jobs._draw = draw
    r1 = c.get("/file/d/ahead/view?page=1")
    media_jobs._draw = real_draw
    READS.clear()
    r2, r3 = c.get("/file/d/ahead/view?page=2"), c.get("/file/d/ahead/view?page=3")
    check(len(drawn) == 3 and r1.status_code == 200 and r2.status_code == 404 and r3.status_code == 200 and READS == [],
          "a page that cannot be drawn is a 404 alone: the page asked and the pages after it are drawn, and kept")
    FILES["flaky"], PDFS["flaky"] = ("flaky.pdf", "application/pdf", "m9"), None
    r1 = c.get("/file/d/flaky/view", headers={"Accept": CHROME})
    PDFS["flaky"] = PDFS["pq"]
    READS.clear()
    r2 = c.get("/file/d/flaky/view", headers={"Accept": CHROME})
    media_jobs.READ_RETRY = 0
    r3 = c.get("/file/d/flaky/view", headers={"Accept": CHROME})
    media_jobs.READ_RETRY = 300
    check(r1.get_data() == b"<b>x" and r2.get_data() == b"<b>x" and READS == ["flaky"]
          and r3.headers.get("Content-Type", "").startswith("text/html"),
          "storage that did not answer is the bytes, asked again after READ_RETRY — not on every view, not after a day")
    media_jobs.MAX_PAGES = 2
    html = c.get("/file/d/long/view", headers={"Accept": CHROME}).get_data(as_text=True)
    media_jobs.MAX_PAGES = 300
    check('src="?page=2&amp;v=' in html and 'src="?page=3' not in html and 'class="more"' in html and html.count('href="?dl=1"') == 2,
          "past MAX_PAGES the page says the rest is in the file, and links its download")
    media_jobs._bytes = real_bytes

    # ── who is acting ──
    engine.bound = lambda: {"id": "drive_local-user2", "bound": "drive_local-user2", "is_private": True}
    with engine.app.test_request_context("/engine/whoami", headers={"X-Drive-Acting-Connection": "drive_local-admin"}):
        check((engine.acting_profile() or {}).get("id") == "user2",
              "without a key, the drive «קבצים» says it is bound to acts — a header naming another is ignored")
    with engine.app.test_request_context("/engine/whoami", headers={"X-Drive-Profile-Key": "k-admin"}):
        check((engine.acting_profile() or {}).get("id") == "admin", "a key is authoritative over the bound drive")
    engine.bound = lambda: {}
    with engine.app.test_request_context("/engine/whoami"):
        check(engine.acting_profile() is None, "when «קבצים» does not answer, a keyless request acts as nobody")
    r = c.post("/engine/profiles/admin/key", headers={"X-Drive-Acting-Connection": "drive_local-admin"})
    check(r.status_code == 401, "…so a direct caller cannot rotate a profile's key by naming it")

    # ── the profile's own instance, and the default ──
    extra = {"id": "drive_local-admin-2", "protocol": "drive_local", "label": "admin", "account_hint": "admin"}
    rows = {r["id"]: r for r in E.accounts(VAULT + [extra])}
    check(rows["drive_local-admin"]["primary"] and not rows["drive_local-admin-2"]["primary"]
          and rows["drive_local-admin"]["default"] and not rows["drive_local-admin-2"]["default"],
          "a second row with the same hint is not the profile's own (primary) and never the default")

    # ── the ledger on the engine's own volume ──
    import bootstrap
    profiles.listing = lambda: list(PROFILES.values())
    if os.path.exists(bootstrap.LEDGER_PATH):
        os.unlink(bootstrap.LEDGER_PATH)
    decl = [{"id": "admin"}, {"id": "user2"}, {"id": "not-made-yet"}]
    bootstrap._adopt_on_first_start(decl)
    check(bootstrap.ours("admin") and bootstrap.ours("user2") and not bootstrap.ours("not-made-yet"),
          "first start without a ledger: the declared profiles that exist are the reconciler's, as before the split")
    PROFILES["ops"] = {"id": "ops", "display_name": "ops", "is_admin": False, "status": "active", "instance_id": None}
    bootstrap._adopt_on_first_start(decl + [{"id": "ops"}])
    check(not bootstrap.ours("ops"), "…once: an existing ledger is never adopted again")
    PROFILES.pop("ops")

    # ── every error is an answer of the protocol ──
    def boom(*_a, **_kw):
        raise RuntimeError("a bug")
    ad.content = boom
    r = c.get("/v1/content?connection_id=drive_local-admin&id=x")
    check(r.status_code == 500 and r.headers.get("X-Drive-Engine-Error") == "internal" and r.is_json,
          "an error the engine does not know is JSON with the error header, never a page passed on as the file")

    def too_big(*_a, **_kw):
        e = requests.HTTPError("413")
        e.response = type("R", (), {"status_code": 413})()
        raise e
    ad.store_file = too_big
    r = c.put("/v1/store?connection_id=drive_local-admin&size=3&name=a.bin", data=b"abc")
    check(r.status_code == 413 and "גדול מהמותר" in r.get_json()["error"],
          "the store's 413 is said as «too large», not as an engine's 500")

    print(f"{'OK' if not FAILS else 'FAILED'}: {len(FAILS)} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
