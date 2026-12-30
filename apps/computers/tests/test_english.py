#!/usr/bin/env python3
"""test_english — an English office reads this app's server in English (DGO-3868).

    python3 apps/computers/tests/test_english.py      # stdlib only: exit 0 = it holds

Every Hebrew sentence of the server's sources is known to english.py's table (read off the sources, so a new one fails
here before an English office shows it), each row comes out whole, and what a computer wrote is handed on as it came.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(APP, f) for f in sorted(os.listdir(APP))
         if f.endswith(".py") and not f.startswith("test_") and f not in ("english.py", "said.py")]
# station.py alone says its words twice, `he` with its `en` beside it: Sky City shows the one its reader reads. Its one word
# without a twin is the name of the wall «כל המחשבים»: a floor's `name` has no place for English in world.v1 yet
STATION = [f for f in FILES if f.endswith("/station.py")]
seen, missing = said.unknown([f for f in FILES if f not in STATION], english.SAID)
more, wrong = said.unknown(STATION, english.SAID, own=("world", "one", "says", "ask", "tanks_of"))
seen, missing = seen + more, missing + wrong
fails =[f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 250:
    fails.append(f"only {seen} sentences found: the sources were not read")
for given, want in (
    ({"reason": "הפקודה הסתיימה בקוד 3", "stdout": "לא נמצא", "code": 3},
     {"reason": "The command ended with code 3", "stdout": "לא נמצא", "code": 3}),
    ({"message": "חולץ ל-n8n (12MB) וקובץ הביניים נמחק"}, {"message": "Extracted into n8n (12MB), and the file on the way was deleted"}),
    ({"label": "המחשב של דנה"}, {"label": "The computer of דנה"}),
    ({"label": "השרת במחסן"}, {"label": "השרת במחסן"}),
):
    got = english.walk(given)
    if got != want:
        fails.append(f"{given} → {got}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole")
