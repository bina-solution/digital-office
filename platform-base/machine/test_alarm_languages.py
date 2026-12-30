#!/usr/bin/env python3
"""test_alarm_languages.py — every alarm is written in both languages, whatever the office's language (DGO-3678).

Before, each alarm was written in the office's language of the moment (`_t`) and in it alone. On EXW, 36 strings stayed
Hebrew after the office went English (msg 4658): the load and «does not rest» notices among them. Now an alarm carries
its own words in the office's language, as before, and its twin in the other (`title_<code>`, `body_<code>`, with
`lang`), and the notifications board shows the one in the office's language whenever it is read. Pinned here: the
alarms, in a Hebrew office and in an English one, and the POST the watchers send.

    python3 platform-base/machine/test_alarm_languages.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

LOCALE = os.path.join(tempfile.mkdtemp(), "locale.json")
os.environ["OFFICE_LOCALE_FILE"] = LOCALE
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []
HEBREW = re.compile(r"[א-ת]")


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def office(lang):
    with open(LOCALE, "w", encoding="utf-8") as f:
        json.dump({"active": lang}, f)


def alarms():
    return {"disk": app.disk_alarm(95, 3 << 30), "disk C:": app.disk_alarm(95, 3 << 30, drive="C:"),
            "memory": app.mem_alarm(0.5, 83 << 20, 3 << 30, 4 << 30), "load": app.load_alarm(30.0, 6),
            "rest": app.idle_alarm("indox", [0.3] * 30, 0.02),
            "locked": app.fault_alarm("/mnt/dgo-data", 6, True), "disk errors": app.fault_alarm("/", 1, False),
            "disk mended": app.fault_over("/mnt/dgo-data"),
            "crash": app.crash_alarm("indox", 12, 10, 1), "crash, memory": app.crash_alarm("indox", 12, 10, 137, True)}


def hebrew(a, *keys):
    return all(HEBREW.search(a[k]) for k in keys)


def english(a, *keys):
    return all(a[k] and not HEBREW.search(a[k]) for k in keys)


office("he")
for name, a in alarms().items():
    check(a is not None and a["lang"] == "he" and hebrew(a, "title", "body") and english(a, "title_en", "body_en")
          and "title_he" not in a, f"Hebrew office, {name}: its words in Hebrew, its English twin beside them")
office("en")
for name, a in alarms().items():
    check(a is not None and a["lang"] == "en" and english(a, "title", "body") and hebrew(a, "title_he", "body_he")
          and "title_en" not in a, f"English office, {name}: its words in English (as before), its Hebrew twin beside them")

a = app.load_alarm(30.0, 6)
check(a["title"].startswith("The computer is choked") and a["title_he"].startswith("המחשב חנוק"),
      "the twin is the same sentence in the other language")
d = app.disk_alarm(95, 3 << 30, drive="C:")
check(d["title"].startswith("Windows drive C:") and "WSL disk" in d["body"] and d["title_he"].startswith("כונן C:"),
      "the pieces inside a sentence (the drive's name, the WSL line) are in the sentence's own language")
check(app.disk_alarm(10, 300 << 30) is None, "a machine that is fine: no alarm, in either language")
p = app._notice_of(a)
check(p["title"] == a["title"] and p["lang"] == "en" and p["title_he"] == a["title_he"] and p["body_he"] == a["body_he"]
      and p["source"] == "machine" and p["source_id"] == "machine-load" and p["link"] == "/#/m/machine",
      "the POST carries its language and its twin beside its own words")
check(app._t("עברית", "English") == "English", "outside an alarm, `_t` still writes the office's language")
office("he")
check(app._t("עברית", "English") == "עברית", "…in a Hebrew office too")

print(f"\n{'FAILED' if FAIL else 'OK'}: {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
