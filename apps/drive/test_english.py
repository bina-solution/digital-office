#!/usr/bin/env python3
"""test_english — an English office reads «קבצים» and its engines in English (DGO-3868).

    python3 apps/drive/test_english.py      # exit 0 = it holds; with Flask (the app's image) the answers are asked too

Every Hebrew sentence of the sources of drive, drive-local, drive-google and drive-host is known to english.py's table,
each row comes out whole, and a name a person gave is never put through it.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import english  # noqa: E402
import said  # noqa: E402

FILES = []
for app in ("drive", "drive-local", "drive-google", "drive-host"):
    d = os.path.join(HERE, "..", app)
    if os.path.isdir(d):                    # in the app's own image only its own sources are there
        FILES += [os.path.join(d, f) for f in sorted(os.listdir(d))
                  if f.endswith(".py") and not f.startswith("test_") and f not in ("english.py", "said.py", "cli.py", "viewer.py")]
# spa: the page's own title, named by its script; file_page: said in both languages where it is drawn
seen, missing = said.unknown(FILES, english.SAID, own=("spa", "file_page", "index"))
for given, want in (("כבר יש פריט בשם «להעביר» בתיקייה הזו", "There is already an item named “להעביר” in this folder"),
                    ("זהו קובץ סודי — אי אפשר להעביר לאשפה אותו מכאן", "This is a secret file — not possible from here: move to the trash")):
    if english.english(given) != want:
        missing.append(f"{given} → {english.english(given)}")
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if len(FILES) > 20 and seen < 200:
    fails.append(f"only {seen} sentences found: the sources were not read")

HE = {"error": "הקובץ אינו קיים", "files": [{"name": "קובץ ריק", "folder": "להעביר"}],
      "providers": [{"name": "אחסון הלשכה", "auth_methods": [{"label": "התחברות עם Google"}]}],
      "connections": [{"label": "אחסון הלשכה", "reason": "מנוע הקבצים drive-google אינו עונה — נסו שוב בעוד רגע"}]}
EN = {"error": "The file does not exist", "files": [{"name": "קובץ ריק", "folder": "להעביר"}],
      "providers": [{"name": "The DGO's storage", "auth_methods": [{"label": "Sign in with Google"}]}],
      "connections": [{"label": "אחסון הלשכה", "reason": "The file engine drive-google does not answer — try again in a moment"}]}
with tempfile.TemporaryDirectory() as reg:
    os.environ["DRIVE_REGISTRY_DIR"] = os.environ["DGO_REGISTRY_DIR"] = reg
    for lang, want in (("he", HE), ("en", EN)):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": lang}, f)
        if english.answer(HE) != want:
            fails.append(f"{lang}: {english.answer(HE)}")
        if os.path.isdir(os.path.join(HERE, "..", "drive-local")):
            sys.path.append(os.path.join(HERE, "..", "drive-local"))
            import viewer
            pages = [viewer.unavailable(), viewer.page("a.pdf", "pdf", {"count": 9, "sizes": [[1, 1]]}), viewer.page("", "picture")]
            if any(bool(said.HEBREW.search(p)) != (lang == "he") or f'<html lang="{lang}"' not in p for p in pages):
                fails.append(f"the viewer's pages in {lang}")
        try:
            os.environ.setdefault("STATE_DIR", reg)
            import app
        except ImportError as e:
            if e.name in ("flask", "requests"):
                continue
            raise
        with app.app.test_request_context("/"):
            for page in (app._oauth_page(False, "החשבון לא חובר", "שירות החשבונות אינו זמין"), app.oauth_google_return("google")):
                body = page.get_data(as_text=True).split("<body>", 1)[1]
                if bool(said.HEBREW.search(body)) != (lang == "he") or f'<html lang="{lang}"' not in page.get_data(as_text=True):
                    fails.append(f"a sign-in page in {lang}")
        # an engine's own answer, handed over: its profile plane's sentences, and a share link's bytes untouched
        app.engines.routes = lambda: [("/engine/", "drive-local"), ("/file/d/", "drive-local")]
        raw = json.dumps({"error": "הפרופיל מושעה", "id": "דנה"}).encode()

        class Streams:                      # as engines._raw: an iterable with close(), no list
            closed = 0

            def __iter__(self):
                return iter([raw[:5], raw[5:]])

            def close(self):
                Streams.closed += 1
        app.engines.proxy = lambda *a: (403, [("Content-Type", "application/json"), ("Content-Length", str(len(raw)))], Streams())
        c = app.app.test_client()
        a, b = c.get("/engine/profiles"), c.get("/file/d/x/view")
        if a.get_json() != {"error": "The profile is suspended" if lang == "en" else "הפרופיל מושעה", "id": "דנה"} \
                or int(a.headers["Content-Length"]) != len(a.get_data()) or b.get_data() != raw or (lang == "en" and not Streams.closed):
            fails.append(f"an engine's answer handed over in {lang}: {a.get_json()} {b.get_data()}")
        with app.app.app_context():
            got = json.loads(app.app.json.response(HE).get_data())
        if got != want:
            fails.append(f"jsonify in {lang}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole")
