"""test_language — the console reads the office's language and tells every framed app (DGO-971).

    python -m pytest platform-base/console/test_language.py -q      (in the console's image: it needs Flask)

.generated/registry/locale.json is compiled from `language:` in platform.state.yaml (reconcile.py and its Go
twin). What is held here:
  * GET /api/language answers the compiled document, and the fallback (Hebrew, rtl) when there is none;
  * a changed file is read again with no restart, and a half-written or malformed one keeps the last good one;
  * every HTML page the console frames carries <meta name="bina-lang"> with the code and its direction, before
    </head>, and a JSON answer is untouched;
  * a document whose code or direction is not one is never written into a page.
"""
import json
import os
import pathlib
import tempfile
import types

MODULE_PATH = pathlib.Path(__file__).with_name("app.py")
app = types.ModuleType("console_app_language_under_test")
app.__file__ = str(MODULE_PATH)
exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), app.__dict__)


def owner_client():
    """The console's test client as the office's owner: switching the office's language is the admins' (DGO-1755)."""
    c = app.app.test_client()
    c.environ_base.update({"HTTP_X_AUTHENTIK_USERNAME": "owner", "HTTP_X_AUTHENTIK_GROUPS": "admins"})
    return c


EN = {"active": "en", "default": "en", "dir": "ltr",
      "available": [{"code": "he", "label": "עברית", "label_en": "Hebrew", "dir": "rtl"},
                    {"code": "en", "label": "English", "label_en": "English", "dir": "ltr"}]}


def _at(path):
    app._LOCALE_FILE = str(path)
    app._LOCALE_SEEN.update(mtime=None, doc=app._LOCALE_FALLBACK)


def _write(path, text, tick):
    path.write_text(text, encoding="utf-8")
    os.utime(path, (tick, tick))                 # a new mtime each time, as a render makes one


def test_no_file_is_hebrew_and_the_api_says_so():
    _at(pathlib.Path(tempfile.mkdtemp()) / "locale.json")
    r = app.app.test_client().get("/api/language")
    assert r.status_code == 200 and r.get_json() == app._LOCALE_FALLBACK
    assert app._lang_meta() == '<meta name="bina-lang" content="he" data-dir="rtl">'


def test_a_switch_is_read_with_no_restart_and_a_broken_file_keeps_the_last_good_one():
    f = pathlib.Path(tempfile.mkdtemp()) / "locale.json"
    _at(f)
    _write(f, json.dumps(EN, ensure_ascii=False), 1_000)
    assert app.app.test_client().get("/api/language").get_json() == EN
    _write(f, '{"active": "en", "dir": ', 2_000)                       # half-written
    assert app._locale() == EN
    _write(f, json.dumps({"active": '"><script>', "dir": "ltr"}), 3_000)  # not a code: never in a page
    assert app._locale() == EN
    _write(f, json.dumps({"active": "he", "dir": "sideways"}), 4_000)
    assert app._locale() == EN
    _write(f, json.dumps({**EN, "active": "he", "default": "he", "dir": "rtl"}), 5_000)
    assert app._locale()["active"] == "he"


class _Page:
    is_redirect = False

    def __init__(self, body, ctype):
        self.status_code, self.content = 200, body
        self.headers = {"Content-Type": ctype}

    def iter_content(self, chunk_size=None):
        return iter((self.content,))

    def close(self):
        pass


def test_every_framed_page_learns_the_language_and_json_is_untouched():
    f = pathlib.Path(tempfile.mkdtemp()) / "locale.json"
    _at(f)
    _write(f, json.dumps(EN, ensure_ascii=False), 6_000)
    real = (app._app_bases, app._modules, app.requests.request)
    app._app_bases = lambda: {"tool": "http://tool:8080"}
    app._modules = lambda: [{"id": "tool", "name": "כלי"}]
    answers = {"/": _Page(b"<!doctype html><html><head><title>t</title></head><body>x</body></html>",
                          "text/html; charset=utf-8"),
               "/api/x": _Page(b'{"ok": true}', "application/json")}
    app.requests.request = lambda method, url, **k: answers["/" + url.split(":8080/", 1)[1]]
    try:
        c = app.app.test_client()
        page = c.get("/a/tool/", headers={"Accept": "text/html"}).get_data(as_text=True)
        data = c.get("/a/tool/api/x", headers={"Accept": "application/json"}).get_data(as_text=True)
    finally:
        app._app_bases, app._modules, app.requests.request = real
    meta = '<meta name="bina-lang" content="en" data-dir="ltr">'
    assert page.count(meta) == 1 and page.index(meta) < page.lower().index("</head>"), page
    assert page.lower().startswith("<!doctype html>"), page          # never before the doctype: quirks mode
    assert data == '{"ok": true}'


def test_the_pickup_page_speaks_the_office_language_and_its_json_is_untouched():
    """DGO-3313: /pickup/<tok> is opened from a link, on a phone, with no console around it — it was handed over
    as connections answered it, so an English office's link opened in Hebrew. Now it carries the office's
    <html lang dir> and the meta its runtime reads; a save's JSON answer is passed on as it came."""
    f = pathlib.Path(tempfile.mkdtemp()) / "locale.json"
    _at(f)
    _write(f, json.dumps(EN, ensure_ascii=False), 7_000)
    tok = "T" * 43
    answers = {"GET": _Page('<!doctype html>\n<html lang="he" dir="rtl">\n<meta charset="utf-8"/>\n<title>סודות</title>'
                            '<body>x'.encode("utf-8"), "text/html; charset=utf-8"),
               "POST": _Page(b'{"ok": true, "state": "filled"}', "application/json")}
    real = app.requests.request
    app.requests.request = lambda method, url, **k: answers[method]
    try:
        c = app.app.test_client()
        page = c.get(f"/pickup/{tok}").get_data(as_text=True)
        saved = c.post(f"/pickup/{tok}", json={"value": "v"}).get_data(as_text=True)
    finally:
        app.requests.request = real
    meta = '<meta name="bina-lang" content="en" data-dir="ltr">'
    assert page.count(meta) == 1 and page.lower().startswith("<!doctype html>"), page
    assert '<html lang="en" dir="ltr">' in page, page
    assert page.index(meta) < page.index("<meta charset"), page        # read before the runtime runs
    assert saved == '{"ok": true, "state": "filled"}'
    # …and in a Hebrew office the page is as it was, with the meta that says so
    _write(f, json.dumps({**EN, "active": "he", "default": "he", "dir": "rtl"}), 8_000)
    app.requests.request = lambda method, url, **k: answers[method]
    try:
        page = app.app.test_client().get(f"/pickup/{tok}").get_data(as_text=True)
    finally:
        app.requests.request = real
    assert '<html lang="he" dir="rtl">' in page and '<meta name="bina-lang" content="he" data-dir="rtl">' in page


def test_the_meta_is_first_in_head_and_never_before_the_doctype():
    """The second reader of DGO-971: connections' ui.html has no <head>, and a meta put in front of its doctype
    turns the page to quirks mode; a script in <head> reads the meta once, so the meta comes first."""
    doc = EN
    meta = '<meta name="bina-lang" content="en" data-dir="ltr">'
    shapes = {
        # connections' own shape: a doctype, <html>, no <head> or </head>
        "no head": '<!doctype html>\n<html lang="he" dir="rtl">\n<meta charset="utf-8"/>\n<title>t</title><body>x',
        "a script in head": '<!DOCTYPE html><html><head><script src="bina-lang.js"></script></head><body></body></html>',
        "a doctype only": "<!doctype html><title>t</title><p>x",
        "a fragment": "<p>x</p>",
        "an İ before it": '<!doctype html><html><head><title>İİİİ</title></head><body>x</body></html>',
    }
    for name, html in shapes.items():
        out = app._inject_lang(html, doc)
        assert out.count(meta) == 1, (name, out)
        if html.lower().startswith("<!doctype"):
            assert out.lower().startswith("<!doctype html>"), (name, out)
        if "<script" in html:
            assert out.index(meta) < out.index("<script"), (name, out)
        if "<head>" in html:
            assert out.index(meta) == html.index("<head>") + len("<head>"), (name, out)
    connections = pathlib.Path(__file__).resolve().parents[1] / "connections" / "ui.html"
    if connections.is_file():
        out = app._inject_lang(app._inject_base(connections.read_text(encoding="utf-8"), "/a/connections/"), doc)
        assert out.lower().startswith("<!doctype html>") and out.count(meta) == 1


def test_a_switch_goes_to_the_control_plane_with_the_link_header_and_its_answer_comes_back():
    """POST /api/language is the control plane's write; the console only carries it. The link's header goes
    with it (a linked office is refused there), the body says the console asked, and the plane's answer —
    a refusal included — comes back as it is."""
    sent = []

    class Answer:
        def __init__(self, status, body):
            self.status_code, self.content = status, json.dumps(body).encode()
            self.headers = {"Content-Type": "application/json"}

    def post(url, data=None, headers=None, timeout=None):
        sent.append((url, json.loads(data), dict(headers)))
        lang = json.loads(data)["lang"]
        return Answer(200, {"ok": True, **EN}) if lang == "en" else \
            Answer(400, {"ok": False, "error": "unknown_language", "lang": lang})

    real = app.requests.post
    app.requests.post = post
    try:
        c = owner_client()
        ok = c.post("/api/language", json={"lang": "en", "by": "someone-else"})
        bad = c.post("/api/language", json={"lang": "eng"})
        linked = c.post("/api/language", json={"lang": "en"}, headers={"X-DGO-Office": "macbook"})
    finally:
        app.requests.post = real
    assert ok.status_code == 200 and ok.get_json()["active"] == "en"
    assert bad.status_code == 400 and bad.get_json()["error"] == "unknown_language"
    assert [s[0] for s in sent] == [app.APP_MANAGEMENT_URL + "/api/language"] * 3
    assert sent[0][1] == {"lang": "en", "by": "console"}                        # the console, not the body's word
    assert sent[2][2].get("X-Dgo-Office", sent[2][2].get("X-DGO-Office")) == "macbook"
    assert linked.status_code == 200      # the fake plane does not refuse; the real one does (G85, api_language_set)


def test_a_body_that_is_no_switch_is_answered_here_and_never_handed_on():
    """The second reader of slice 4: a JSON body that is not an object answered 500 here (`.get` on a list), and
    a code of any length was handed to the plane. Both are a 400 from the console, and the plane is not asked."""
    sent = []

    def post(*a, **k):
        sent.append(a)
        raise AssertionError("the plane was asked")
    real = app.requests.post
    app.requests.post = post
    try:
        c = owner_client()
        answers = [c.post("/api/language", data=json.dumps(b), content_type="application/json") for b in (["en"], "en", 3)]
        long = c.post("/api/language", json={"lang": "e" * 41})
    finally:
        app.requests.post = real
    assert [a.status_code for a in answers] == [400, 400, 400], [(a.status_code, a.get_json()) for a in answers]
    assert long.status_code == 400 and long.get_json()["error"] == "unknown_language", long.get_json()
    assert sent == []


def test_a_plane_that_is_down_is_said():
    def down(*a, **k):
        raise app.requests.ConnectionError("refused")
    real = app.requests.post
    app.requests.post = down
    try:
        r = owner_client().post("/api/language", json={"lang": "en"})
    finally:
        app.requests.post = real
    assert r.status_code == 502 and r.get_json()["error"] == "control_plane_unreachable"


# ── a framed app is shown in ITS OWN office's language (DGO-3003) ────────────────────────────────────
# The office's `language:` is the fallback. A linked office may read another one (EXF reads English while
# this office reads Hebrew), and the compiler puts that fact on the tile; `app_proxy` frames the app in it
# — the meta AND `<html lang dir>`, which is the half a meta cannot do: the direction is the layout.

EN_DOC = {"active": "en", "default": "en", "dir": "ltr",
          "available": [{"code": "he", "label": "עברית", "label_en": "Hebrew", "dir": "rtl"},
                        {"code": "en", "label": "English", "label_en": "English", "dir": "ltr"}]}


def _as_office(doc):
    """The office's document, in a file of its own: `_locale()` re-reads the compiled file whenever its
    mtime moves, so a test that only set the cache would be measured against the real office."""
    f = pathlib.Path(tempfile.mkdtemp()) / "locale.json"
    _write(f, json.dumps(doc, ensure_ascii=False), 9_000)
    _at(f)


def test_a_tiles_language_wins_and_an_unsaid_one_falls_back_to_the_office():
    _as_office({"active": "he", "default": "he", "dir": "rtl",
                "available": EN_DOC["available"]})
    assert app._framed_language({"language": "en"}) == {"active": "en", "dir": "ltr"}
    # unsaid: the office's OWN document, whole (a caller may want `available` too)
    assert app._framed_language({"language": ""})["active"] == "he"
    assert app._framed_language({"language": ""})["dir"] == "rtl"
    assert app._framed_language(None)["active"] == "he"
    # a code the compiled document does not carry is not a direction this console invents
    assert app._framed_language({"language": "xx"})["active"] == "he"


def test_the_shells_own_page_carries_the_office_language_in_its_html_tag():
    _as_office(EN_DOC)
    for html in ('<!doctype html><html lang="he" dir="rtl"><head><title>t</title></head><body>x</body></html>',
                 '<html><head></head><body>x</body></html>',
                 "<html class='a' data-x=1><body>x</body></html>"):
        out = app._apply_html_lang(html)
        assert 'lang="en"' in out and 'dir="ltr"' in out, out
        assert '"he"' not in out and '"rtl"' not in out, out
    # every other attribute the page wrote stays exactly where it was
    out = app._apply_html_lang('<html class="a" data-x=1 lang="he"><body></body></html>')
    assert 'class="a"' in out and "data-x=1" in out, out


def test_a_fragment_has_no_html_tag_to_declare_a_language_on():
    _as_office(EN_DOC)
    assert app._apply_html_lang("<p>x</p>") == "<p>x</p>"


def test_a_door_carries_the_language_of_the_office_it_belongs_to():
    tiles = [{"id": "services.examplef", "name": "שירותי צ׳ימני",
              "remote": {"office": "examplef", "label": {"he": "EXF", "en": "EXF"}, "language": "en"},
              "door": {"base": "http://services.examplef:9003", "host": "services.localhost", "user": "akadmin"}},
             {"id": "bina.examplex", "name": "עזריה",
              "remote": {"office": "examplex", "label": {"he": "Examplex", "en": "Examplex"}},
              "door": {"base": "http://bina.examplex:9003", "host": "bina.localhost", "user": "akadmin"}}]
    doors = app._doors_of(tiles)
    assert doors["services.examplef"]["language"] == "en", doors["services.examplef"]
    assert doors["bina.examplex"]["language"] == "", doors["bina.examplex"]
