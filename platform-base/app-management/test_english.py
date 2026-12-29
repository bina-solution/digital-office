#!/usr/bin/env python3
"""test_english — an English office reads this server in English (DGO-3868).

    python3 platform-base/app-management/test_english.py     # exit 0 = it holds

Every Hebrew sentence of the sources is known to english.py's table (read off them, so a new one fails here before an
English office shows it), each row comes out whole, and a person's own words are handed on as they came.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(HERE, f) for f in sorted(os.listdir(HERE))
         if f.endswith(".py") and not f.startswith("test_") and f not in ("english.py", "said.py", "cli.py")]
# tell: a notice, said in both languages where it is made
seen, missing = said.unknown(FILES, english.SAID, own=("tell",))
missing = [m for m in missing if not any(x in m for x in ())]
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 40:
    fails.append(f"only {seen} sentences found: the sources were not read")
HE = {"error": "לא נבחר יישום להצבה", "title": {"he": "פרטים"}, "problems": [{"code": "empty", "he": "לא נבחר יישום להצבה"}]}
EN = {"error": "No app was chosen to place", "title": {"he": "פרטים"}, "problems": [{"code": "empty", "he": "No app was chosen to place"}]}
with tempfile.TemporaryDirectory() as reg:
    english.REGISTRY = reg
    for lang, want in (("he", HE), ("en", EN)):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": lang}, f)
        if english.answer(HE) != want:
            fails.append(f"{lang}: {english.answer(HE)}")
        try:
            import app
        except ImportError as e:
            if e.name in ("flask", "yaml", "docker"):
                continue
            raise
        for state in app._WAKE_SAID:
            page = app._wake_page("Files", state, "x", {}, {"by": "Dana", "at_text": "10:00", "why": "work", "until_text": "11:00"})
            if bool(said.HEBREW.search(page)) != (lang == "he") or f'<html lang="{lang}"' not in page:
                fails.append(f"the waiting page «{state}» in {lang}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole")
