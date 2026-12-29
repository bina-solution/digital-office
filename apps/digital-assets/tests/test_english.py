#!/usr/bin/env python3
"""test_english — an English office reads «זהות» (Identity) in English (DGO-3868).

    python3 apps/digital-assets/tests/test_english.py     # exit 0 = it holds (the routes are asked where fastapi is)

Every Hebrew sentence of the sources is known to english.py's table (read off them, so a new one fails here before an
English office shows it), each row comes out whole, the checks of a site's search result and the refusals are English
on an English office, a label is said in the office's language, and the business's own words are handed on as they came.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
TMP = tempfile.TemporaryDirectory()
for k in ("APP_STATE_DIR", "DGO_REGISTRY_DIR"):
    os.environ[k] = TMP.name
os.environ["DRIVE_URL"] = "http://127.0.0.1:9"
import english  # noqa: E402
import said  # noqa: E402

# brand_fields: every label {he, en}; store's schema; site_kit: a pattern that finds Hebrew
FILES = [os.path.join(HERE, f) for f in ("app.py", "blueprints.py", "clients.py", "files.py", "gallery.py", "posting.py",
                                         "propagate.py", "search_result.py", "webengine.py")]
seen, missing = said.unknown(FILES, english.SAID, own=("_ensure_inbox",))
# webengine's own sentence is inside its SQL: it is asked whole, as a row
# the gallery's folders in «קבצים» (gallery.js FOLDER_EN says them), the author a library text is signed by, a plan's own {he, en}
KEPT = ("/נכסים דיגיטליים", "לוגו", "עיצובים", "הדמיות", "תמונות", "אייקונים", "מודלים תלת־ממד", "בינה סולושנס", "לוח שנה",
        "משבצות חדשות", "טיוטות מהספרייה")
missing = [m for m in missing if m.split("«", 1)[1][:-1] not in KEPT and "UPDATE jobs SET" not in m]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 100:
    fails.append(f"only {seen} sentences found: the sources were not read")


def language(code):
    with open(os.path.join(TMP.name, "locale.json"), "w", encoding="utf-8") as f:
        json.dump({"active": code}, f)


HE = {"error": "לא נמצאה משבצת כזו", "assets": [{"title": "קובץ", "text": "לא נמצא"}], "events": [{"summary": "נוסף נכס ל„קובץ” (text)"}]}
EN = {"error": "There is no such slot", "assets": [{"title": "קובץ", "text": "לא נמצא"}], "events": [{"summary": "An asset was added to “קובץ” (text)"}]}
for lang, want in (("he", HE), ("en", EN)):
    language(lang)
    if english.answer(HE) != want:
        fails.append(f"{lang}: {english.answer(HE)}")
    if english.name({"he": "דומיין", "en": "Web domain"}) != {"he": "דומיין", "en": "Web domain"}[lang] or english.name({"he": "דומיין"}) != "דומיין":
        fails.append(f"a label in {lang}")

asked = 0
try:
    from fastapi.testclient import TestClient
    import app
    import search_result
except ImportError as e:
    if (e.name or "").split(".")[0] not in ("fastapi", "requests", "starlette", "httpx", "yaml", "PIL", "cairosvg", "multipart"):
        raise
    app = None
if app:
    def field(text, label="x"):
        return {"text": text, "label": label, "max": 5, "key": "k", "file": None}

    long = {r: field("a long value") for r in search_result.ROLES}
    none = {r: field("") for r in search_result.ROLES}
    live = {"status": 200, "title": "t", "description": "d", "site_name": "o", "robots": "noindex", "canonical": "https://b/", "final": "https://a/",
            "website": {"name": "other"}, "organization": {"name": "n", "sameAs": ["u"]}}
    pages = [{"path": "/a", "live": {"status": 404}}, {"path": "/b", "live": {"status": 200, "title": "s"}}, {"path": "/c", "live": {"status": 200, "title": "s"}}]
    found = [search_result.checks(f, lv, pg) for f in (long, none) for lv in (live, {"status": 0}, {"status": 200}) for pg in (pages, [])]
    app.store.init()
    client = TestClient(app.app)
    for lang in ("he", "en"):
        language(lang)
        told = json.dumps(english.answer({"checks": sum(found, [])}), ensure_ascii=False)
        if bool(said.HEBREW.search(told)) != (lang == "he"):
            fails.append(f"the checks in {lang}: {[c for c in english.answer(sum(found, [])) if said.HEBREW.search(c['what'] + c['fix'])][:3]}")
        for ask in (lambda: client.get("/api/slots/none.such.slot"), lambda: client.post("/api/slots", json={"key": "bad key"}),
                    lambda: client.get("/api/gallery"), lambda: client.get("/api/runs/none"), lambda: client.post("/op", json={"op": "none"})):
            r = ask()
            asked += 1
            text = r.text if lang == "he" else json.dumps({k: v for k, v in r.json().items() if k not in ("folders", "root")}, ensure_ascii=False)
            if r.status_code == 404 and text == '{"detail": "Not Found"}' or bool(said.HEBREW.search(text)) != (lang == "he"):
                fails.append(f"{r.request.url} in {lang}: {r.status_code} {text[:200]}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole, "
      f"{asked} answers {'in both languages' if app else '(no fastapi here: not asked)'}")
