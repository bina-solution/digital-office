#!/usr/bin/env python3
"""test_english — an English office reads this app in English (DGO-3868).

    python3 platform-base/security/tests/test_english.py      # stdlib + this app's own modules: exit 0 = it holds

The app writes in Hebrew and english.py turns its sentences on the way out. What is asked: every Hebrew sentence in
this app's sources is known to the table (read off the sources, so a new one fails here before an English office shows
it); what the table answers has no Hebrew of its own; the sentences an office keeps come out whole; a person's own
words stay as they were written.
"""
import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import countries  # noqa: E402
import english  # noqa: E402

FAILS = []
CHECKS = 0
#: said in Hebrew on purpose, or beside an English twin of its own: the function, and why
OWN_TWIN = {
    "certs_line": "certs_line_en is its twin", "certs_tick": "joined of parts; asked whole below",
    "report_get": "its note is written in both languages", "addressed": "the bot's name, as people write it",
    "ban_answer": "label_en stands beside it",
}
FILES = [f for f in sorted(os.listdir(APP)) if f.endswith(".py")
         and f not in ("english.py", "countries.py", "digest.py", "cli.py")]     # digest.py has render_en; cli.py is the terminal's


def check(name, ok, detail=""):
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILS.append(f"{name}: {detail}")


def sentences(tree):
    """(function, line, words) of every Hebrew literal that is not a docstring."""
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr)}

    def go(node, fn):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            fn = node.name
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs \
                and english.HEBREW.search(node.value):
            yield fn, node.lineno, node.value
        for child in ast.iter_child_nodes(node):
            yield from go(child, fn)
    yield from go(tree, "")


known = "\n".join(he.replace("{}", "\0") for he, _ in english.SAID)
seen = 0
for f in FILES:
    with open(os.path.join(APP, f), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for fn, line, words in sentences(tree):
        if fn in OWN_TWIN or "֐" in words:      # …or a pattern that finds Hebrew, which nobody reads
            continue
        for part in words.split("\n"):
            part = part.strip()
            if not english.HEBREW.search(part):
                continue
            seen += 1
            check(f"{f}:{line}", part in known, f"no English for «{part}»")
check("the sources were read", seen > 120, f"only {seen} sentences found")

for he, en in english.SAID:
    check(f"«{he}»", not english.HEBREW.search(en), "its English has Hebrew in it")
    check(f"«{he}»", he.count("{}") == en.count("{}"), "not the same number of {}")
    said = english.english(he.replace("{}", "X7"))
    check(f"«{he}»", not english.HEBREW.search(said) and said.count("X7") == he.count("{}"), said)

for he, en in (
    ("סריקה: 7 כשלונות, 3 נתיבי בדיקה: /wp-login.php. חסום ל־4.0 שעות (עבירה מס׳ 1). US DigitalOcean",
     "Scan: 7 failures, 3 probe paths: /wp-login.php. Blocked for 4.0 hours (offence no. 1). US DigitalOcean"),
    ("Plano · " + countries.name("US") + " · Oxylabs", "Plano · " + countries.name_en("US") + " · Oxylabs"),
    ("כל כתובת מ" + countries.name("IL") + "/" + countries.name("US") + " נכנסת ללשכה גם כשהיא סגורה לזרים",
     f"Every address from {countries.name_en('IL')}/{countries.name_en('US')} gets into the DGO even while it is "
     "closed to strangers"),
    ("אין תעודת HTTPS תקפה: a.example", "No valid HTTPS certificate: a.example"),
    ("הכתובת לא נפתחת בלי אזהרה (expired). הלשכה סגורה לזרים ופורט 80 סגור בה, ולכן Let's Encrypt לא מגיעים אליה: הוא "
     "נפתח מעצמו רק כשהוא מפנה ל-https ותו לא (נמדד: 200), או לפי SECURITY_CLOSED_OPEN_PORTS.",
     "The address does not open without a warning (expired). The DGO is closed to strangers and port 80 is shut, so "
     "Let's Encrypt cannot reach it: it opens by itself only while it does nothing but redirect to https (measured: "
     "200), or as SECURITY_CLOSED_OPEN_PORTS says."),
    ("על ידי דוד", "By דוד"),
    ("הראוטר של הסלון", "הראוטר של הסלון"),
    ("ירדן", "ירדן"),                                    # a person; the country comes with its flag
    ("על ידי ישראל", "By ישראל"),
    (countries.name("US-TX"), countries.name_en("US-TX")),
    ("/shop/כניסה", "/shop/כניסה"),
    ("nothing to turn", "nothing to turn"),
):
    check(f"«{he[:40]}»", english.english(he) == en, english.english(he))

doc = {"items": [{"title": "היה נחסם: 93.184.216.4", "n": 3, "ok": True, "x": None}], "note": "הראוטר של הסלון"}
check("walk", english.walk(doc) == {"items": [{"title": "Would have been blocked: 93.184.216.4", "n": 3, "ok": True, "x": None}],
                                    "note": "הראוטר של הסלון"}, english.walk(doc))

import tgbot  # noqa: E402

for ask, said in (("🔑 בקשת אישור לשער הכתובות\n1.2.3.4\nPlano · " + countries.name("US"),
                   "Approval request for the address gate\n1.2.3.4\nPlano · United States"),
                  ("🚫 דנה לא אישר — לא נשאל עליו שוב החודש", "דנה did not approve — it will not be asked about again this month"),
                  ("✅ אשר ל-24 שעות", "Allow for 24 hours")):
    out = tgbot.group_words(english.english(ask)).replace(tgbot.RLM, "")
    check("the group's bot", re.sub("[\U0001F1E6-\U0001F1FF]+ ?", "", out) == said, out)

if FAILS:
    print(f"test_english: {len(FAILS)} of {CHECKS} failed")
    for x in FAILS:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {CHECKS} checks, {seen} Hebrew sentences of the sources known")
