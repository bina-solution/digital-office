#!/usr/bin/env python3
"""test_english — an English office reads this app's server in English (DGO-3868).

    python3 apps/domains/test_english.py      # stdlib only: exit 0 = it holds

Every Hebrew sentence of the server's sources is known to english.py's table (read off the sources, so a new one fails
here before an English office shows it), each row comes out whole, and what a provider wrote is handed on as it came.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = HERE
sys.path.insert(0, APP)
import english  # noqa: E402
import said  # noqa: E402

FILES = [os.path.join(APP, f) for f in sorted(os.listdir(APP))
         if f.endswith(".py") and not f.startswith("test_") and f not in ("english.py", "said.py")]
seen, missing = said.unknown(FILES, english.SAID, own=("init",))
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 200:
    fails.append(f"only {seen} sentences found: the sources were not read")
for given, want in (
    ({"detail": "מה שהאזור מפרסם מול מה שהמאחזרים משיבים: MX: חסר a.b / עודף —; TXT: חסר — / עודף x"},
     {"detail": "What the zone publishes against what the resolvers answer: MX: missing a.b / extra —; TXT: missing — / extra x"}),
    ({"error": "Cloudflare: שגיאה מהספק (HTTP 500)", "provider_error": "שגיאה"},
     {"error": "Cloudflare: an error from the provider (HTTP 500)", "provider_error": "שגיאה"}),
    ({"name": "העסק של דנה"}, {"name": "העסק של דנה"}),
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
