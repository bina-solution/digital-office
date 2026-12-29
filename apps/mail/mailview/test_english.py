#!/usr/bin/env python3
"""test_english — the mail screen's own server is English on an English office (DGO-3868).

    python3 apps/mail/mailview/test_english.py     # exit 0 = it holds (flask + requests: the mail's image has them)

Every Hebrew sentence of the sources is known to english.py's table, each row comes out whole, and the windows Google
returns to are asked in both languages. The mail service is replaced (the app's `_HTTP`).
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import app  # noqa: E402
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(HERE, f) for f in ("app.py", "office_identity.py")]
seen, missing = said.unknown(FILES, english.SAID)
# the two patterns that hide test mail (a search in a person's words, nothing the server says)
missing = [m for m in missing if "Demo Link" not in m and "נכשל|לא מזוהה" not in m]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 20:
    fails.append(f"only {seen} sentences found: the sources were not read")


class Down:
    def __getattr__(self, name):
        def call(*a, **k):
            raise app.requests.ConnectionError("down")
        return call


app._HTTP = Down()
client = app.app.test_client()
ASK = [lambda: client.get("/oauth/google/start"), lambda: client.get("/oauth/google/start?check=1"),
       lambda: client.get("/oauth/google/start?ret=https://x/r"), lambda: client.get("/oauth/google/return?state=a&code=b"),
       lambda: client.post("/oauth/google/finish", json={"error": "access_denied"}),
       lambda: client.post("/oauth/google/finish", json={"code": "a"}), lambda: client.post("/api/mailboxes", json={})]
with tempfile.TemporaryDirectory() as reg:
    english.REGISTRY = reg
    for lang in ("he", "en"):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": lang}, f)
        for i, ask in enumerate(ASK):
            r = ask()
            text = json.dumps(r.get_json(), ensure_ascii=False) if r.is_json else r.get_data(as_text=True)
            text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)          # the palette's own comments
            if bool(said.HEBREW.search(text)) != (lang == "he") or r.status_code >= 500 and r.status_code != 503:
                fails.append(f"ask {i} in {lang}: {r.status_code} {[x for x in text.splitlines() if said.HEBREW.search(x)][:3] or text[:200]}")
            if not r.is_json and f'<html lang="{lang}"' not in text:
                fails.append(f"ask {i} in {lang}: the page names another language")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole, {len(ASK)} answers in both languages")
