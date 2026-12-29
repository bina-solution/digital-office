#!/usr/bin/env python3
"""test_english — an English office reads this server in English (DGO-3868).

    python3 platform-base/connections/test_english.py     # exit 0 = it holds

Every Hebrew sentence of the sources is known to english.py's table (read off them, so a new one fails here before an
English office shows it), each row comes out whole, and a person's own words are handed on as they came.
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(HERE, f) for f in sorted(os.listdir(HERE))
         if f.endswith(".py") and not f.startswith("test_") and f not in ("english.py", "said.py", "cli.py")]
# the field names, the cards and a pickup page have their English beside them (`*_en`)
seen, missing = said.unknown(FILES, english.SAID, own=("_custom_titles",))
SRC = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
LABELS = re.findall(r'"([^"]*[֐-׿][^"]*)"', SRC[SRC.index("_FIELD_LABELS = ["):SRC.index("_SECRET_HINT")])
TWINS = ("כניסה ל-", "ממלאים כאן שם משתמש", "סוד שהלשכה ביקשה", "כתובת, שם משתמש וסיסמה;", "<title>סודות</title>")
missing = [m for m in missing if m.split("«", 1)[1][:-1] not in LABELS and not any(x in m for x in TWINS)]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 60:
    fails.append(f"only {seen} sentences found: the sources were not read")
HE = {"error": "הקישור הזה כבר לא פעיל", "title": "הרשאה שלא פורטה"}
EN = {"error": "This link is no longer active", "title": "הרשאה שלא פורטה"}
with tempfile.TemporaryDirectory() as reg:
    english.REGISTRY = reg
    for lang, want in (("he", HE), ("en", EN)):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": lang}, f)
        if english.answer(HE) != want:
            fails.append(f"{lang}: {english.answer(HE)}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole")
