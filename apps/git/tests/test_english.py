#!/usr/bin/env python3
"""test_english — an English office's git service says its reasons in English (DGO-3868).

    python3 apps/git/tests/test_english.py     # exit 0 = it holds (the routes are asked where fastapi is)

Every Hebrew sentence of the sources is known to english.py's table (read off them, so a new one fails here before an
English office shows it), each row comes out whole, the refusals are English on an English office, and a repository's,
an issue's and a commit's own words are handed on as they came.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
TMP = tempfile.TemporaryDirectory()
os.environ.update({"DGO_REGISTRY_DIR": TMP.name, "GIT_STATE_DIR": TMP.name, "CONNECTIONS_URL": "http://127.0.0.1:9"})
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(HERE, f) for f in ("app.py", "accounts.py", "credentials.py", "mirrors.py", "bootstrap.py", "proxy.py", "repoindex.py",
                                         "webhooks.py", "github_login.py", "adapters/__init__.py", "adapters/base.py", "adapters/forge.py",
                                         "adapters/github.py", "adapters/gitlab.py")]
seen, missing = said.unknown(FILES, english.SAID)
with open(FILES[1], encoding="utf-8") as f:
    lines = f.read().split("\n")
end = next(i for i, x in enumerate(lines) if x.startswith("PROVIDERS")) + 1
end = next(i for i, x in enumerate(lines[end:], end + 1) if x == "]")
# the catalogue of providers has each word's English beside it; an account's kind is named by the screen
missing = [m for m in missing if not (m.startswith("accounts.py") and int(m.split(":")[1].split(" ")[0]) <= end)
           and not (m.startswith("credentials.py") and int(m.split(":")[1].split(" ")[0]) < 70)]
# the parts of createRepo's note, asked whole below
PARTS = ("עם README", "ורשיון", "רשיון", "ו", "וכולל", "דקה אחת")
missing = [m for m in missing if m.split("«", 1)[1][:-1] not in PARTS]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 200:
    fails.append(f"only {seen} sentences found: the sources were not read")
for whole in ("המאגר נוצר ריק וכולל .gitignore ורשיון.", "המאגר נוצר עם README ורשיון.", "הפרויקט נוצר עם README וכולל רשיון ו.gitignore.",
              "המאגר נוצר וכולל .gitignore — הוא אותחל כדי שתבניות ה-.gitignore/הרשיון יחולו, כי בלעדי אתחול הפורג' מתעלם מהן.",
              "הגבלת הכתיבה של GitHub (80 בדקה, 500 בשעה) — אפשר לנסות שוב בעוד 3 דקות.",
              "המשיכה מהמקור נכשלה (fetch): x · ההעתקה מהפורג' לא הייתה זמינה: y"):
    if said.HEBREW.search(english.english(whole)):
        fails.append(f"not whole: {english.english(whole)}")


def language(code):
    with open(os.path.join(TMP.name, "locale.json"), "w", encoding="utf-8") as f:
        json.dump({"active": code}, f)


HE = {"error": "חסר repo.", "errors": {"branches": "לטוקן אין הרשאה לפעולה הזו"}, "issues": [{"title": "חסר repo.", "body": "חשבון"}], "commits": [{"message": "חשבון"}], "label": "חשבון"}
EN = dict(HE, error="repo is missing.", errors={"branches": "The token has no permission for this action"})
for lang, want in (("he", HE), ("en", EN)):
    language(lang)
    if english.answer(HE) != want:
        fails.append(f"{lang}: {english.answer(HE)}")
asked = 0
try:
    from fastapi.testclient import TestClient
    import app
except ImportError as e:
    if (e.name or "").split(".")[0] not in ("fastapi", "requests", "starlette", "httpx", "jwt", "nacl", "cryptography"):
        raise
    app = None
if app:
    client = TestClient(app.app, raise_server_exceptions=False)
    for lang in ("he", "en"):
        language(lang)
        for method, path, body in (("GET", "/readyz", None), ("POST", "/connections", {"provider": "none"}), ("POST", "/api/mirrors", {}),
                                   ("GET", "/connections", None)):
            r = client.request(method, path, json=body)
            asked += 1
            if "json" not in r.headers.get("content-type", "") or bool(said.HEBREW.search(json.dumps(r.json(), ensure_ascii=False))) != (lang == "he"):
                fails.append(f"{method} {path} in {lang}: {r.status_code} {r.text[:200]}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole, "
      f"{asked} answers {'in both languages' if app else '(no fastapi here: not asked)'}")
