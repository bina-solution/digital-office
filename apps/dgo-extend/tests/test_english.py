#!/usr/bin/env python3
"""test_english — an English office reads this app in English, and what it says to another office stays (DGO-3868).

    docker run --rm -v "$PWD/apps/dgo-extend:/app" -w /app <the dgo-extend image> python3 tests/test_english.py

Every Hebrew sentence of the server's sources is known to english.py's table (read off the sources, so a new one fails
here before an English office shows it), each row comes out whole; the app's own screen answers in the office's language,
and the link's listener and `/join`'s router answer the same words as they were written.
"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import english  # noqa: E402
import said  # noqa: E402

fails = []
FILES = [os.path.join(APP, f) for f in sorted(os.listdir(APP)) if f.endswith(".py") and f not in ("english.py", "said.py")]
seen, missing = said.unknown(FILES, english.SAID, own=("selftest", "_selftest", "refused", "card", "_deep", "published_identity", "__init__"))
# a script's own line, with the shell's `$…` in it, is asked below by what it prints; BOT_LABEL is a row of the vault
missing = [m for m in missing if "$" not in m and "בוט טלגרם ראשי" not in m]
fails += [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 1000:
    fails.append(f"only {seen} sentences found: the sources were not read")
for given, want in (
    ("אין מקום לגיבוי: 10MB פנויים, צריך ~30MB (20MB volumes ו-data/ + 10MB מרווח). הגיבוי דולג — אשמור על הקיים.",
     "No room for the backup: 10MB free, ~30MB needed (20MB volumes and data/ + 10MB spare). The backup was skipped — what exists is kept."),
    ("   vol pg 12M (הקבצים השתנו תוך כדי קריאה)", "   vol pg 12M (the files changed while being read)"),
    ("   data/ 12M (הקבצים השתנו תוך כדי קריאה)", "   data/ 12M (the files changed while being read)"),
    ("WARN: tar failed for volume pg (קוד 2): x", "WARN: tar failed for volume pg (code 2): x"),
    ("40/41 בריאים · console עונה 200 · 12/14 כתובות עונות (1 רק ב-http · 1 4xx מהיישום) · 1 כבויה בהצהרה",
     "40/41 healthy · console answers 200 · 12/14 addresses answer (1 on http only · 1 4xx from the app) · 1 off in the declaration"),
    ("── המחשב", "── The computer"),
    ("✓ dgo run הסתיים בהצלחה", "✓ dgo run ended well"),
    ("⚠ הגיבוי לא הושלם", "⚠ The backup was not completed"),
    ("✗ הגיבוי לא הושלם", "✗ The backup was not completed"),
    ("קיים · הדומיין הוחלף ב־3 מפתחות · נוספו 4 מפתחות חדשים", "Exists · The domain was changed in 3 keys · 4 new keys were added"),
    ("מנהרה מול exf (wg1): 10.79.1.1 ↔ 10.79.1.2 · פינג חזר", "Tunnel with exf (wg1): 10.79.1.1 ↔ 10.79.1.2 · ping answered"),
    ("אין זהות ללשכה הזאת — הקישור לא יכול להיווצר. הרץ `dgo link identity mint` על המכונה שמריצה את היישום.",
     "This DGO has no identity — the link cannot be made. Run `dgo link identity mint` on the machine that runs the app."),
    ("אין לשכה כזו. דנה", "אין לשכה כזו. דנה"),
    ("המחשב של דנה", "המחשב של דנה"),
):
    if english.english(given) != want:
        fails.append(f"«{given}» → «{english.english(given)}»")

HE, HE_EN = "אין לשכה כזו", "No such DGO"
with tempfile.TemporaryDirectory() as reg:
    os.environ["DGO_REGISTRY_DIR"] = reg

    def speak(lang):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as fh:
            json.dump({"active": lang}, fh)

    from fastapi import FastAPI
    from words import JSONResponse

    def app_of(own):
        a = FastAPI(default_response_class=JSONResponse)
        a.state.own_screen = own
        a.add_api_route("/d", lambda: {"error": HE, "stdout": HE})
        a.add_api_route("/r", lambda: JSONResponse({"error": HE, "stdout": HE}, status_code=404))
        return a

    def get(a, path):
        sent = []

        async def send(m):
            sent.append(m)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}
        asyncio.run(a({"type": "http", "http_version": "1.1", "method": "GET", "path": path, "raw_path": path.encode(),
                       "query_string": b"", "headers": [], "scheme": "http", "server": ("t", 80), "client": ("t", 1),
                       "root_path": ""}, receive, send))
        body = b"".join(m.get("body", b"") for m in sent[1:])
        length = dict(sent[0]["headers"])[b"content-length"]
        if int(length) != len(body):
            fails.append(f"{path}: content-length {length} for {len(body)} bytes")
        return json.loads(body)["error"], json.loads(body).get("stdout")

    for lang, own, want in (("en", True, "No such DGO"), ("he", True, HE), ("en", False, HE)):
        speak(lang)
        for path in ("/d", "/r"):
            got = get(app_of(own), path)
            if got != (want, HE):
                fails.append(f"{lang}, own screen {own}, {path}: {got}")

    # the app itself: its screen speaks, the link's listener does not, and /join's router answers as it was written
    os.environ.setdefault("DGO_STATE_DIR", tempfile.mkdtemp())
    os.environ["DGO_TUNNEL_DIR"] = reg
    import app
    if not getattr(app.app.state, "own_screen", False) or getattr(app.link_app.state, "own_screen", False):
        fails.append("own_screen: the app's alone")
    from words import JSONResponse as Ours
    joins = [r for r in app.app.routes if str(getattr(r, "path", "")).startswith("/join")]
    if len(joins) != 2 or any(isinstance(r.response_class, type) and issubclass(r.response_class, Ours) for r in joins):
        fails.append("/join answers another office: its words stay")
    speak("en")
    if get(app.app, "/api/office/nope")[0] != HE_EN or english.walk({"label": "עסק", "reason": "עסק"}) != {"label": "עסק", "reason": "Business"}:
        fails.append("the app's own answer in English, a DGO's name as it was given")

    # the door's page
    spec = importlib.util.spec_from_file_location("link_proxy", os.path.join(APP, "link-proxy.py"))
    door = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(door)
    for lang in ("en", "he"):
        speak(lang)
        for reason, (_s, title, text) in door._SAID.items():
            page = door._page(title, text).decode("utf-8")
            if f'<html lang="{lang}" dir="{"ltr" if lang == "en" else "rtl"}"' not in page \
                    or bool(said.HEBREW.search(page.split("<body>", 1)[1])) != (lang == "he"):
                fails.append(f"the door's page «{reason}» in {lang}")

if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole; "
      "the screen in the office's language, the link's answers as written")
