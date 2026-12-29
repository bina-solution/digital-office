#!/usr/bin/env python3
"""test_english — an English office's mail service answers in English (DGO-3868).

    python3 apps/mail/mailapi/test_english.py     # exit 0 = it holds (the routes are asked where flask is)

Every Hebrew sentence of mailapi and mailboxd is known to english.py's table (read off the sources, so a new one fails
here before an English office shows it), each row comes out whole, and what a person wrote is handed on as it came.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import english  # noqa: E402
import said  # noqa: E402

# app.py's and options.py's Hebrew, the organizer's and the snippets', is the mailbox's own (labels, rules, patterns)
FILES = [os.path.join(HERE, f + ".py") for f in ("service", "adapters", "connections_api", "connections_client", "extensions",
                                                 "flowtell", "mailboxes", "mailsetup", "profiles", "local_app")]
MAILBOXD = os.path.join(HERE, "..", "mailboxd", "mailboxd.py")
if os.path.exists(MAILBOXD):          # not in the image
    FILES.append(MAILBOXD)
# norm_subject: the «Re:» a Hebrew mail program writes
seen, missing = said.unknown(FILES, english.SAID, own=("norm_subject",))
missing = [m for m in missing if "%r" not in m]     # said.py reads %s and %d; this one is asked whole below
fails = [f"no English for {m}" for m in missing] + said.broken(english.SAID, english.english)
if seen < 90:
    fails.append(f"only {seen} sentences found: the sources were not read")

WHOLE = [  # as the sources put them together
    "הדומיין x.com אינו של השרת הזה — תיבות נוצרות כאן רק ב-a.com או b.com או c.com",
    "dana הוא המנהל האחרון — מחיקתו יהפוך את ניהול הפרופילים לבלתי נגיש.",
    "לא הוגדר שם הפוך לכתובת ה-IPv6. (נגזר מרשומת ה-AAAA)",
    "שרת הדואר המקומי אינו עונה: לא ידוע",
    "שם המשתמש 'a b' אינו יכול להיות כתובת מייל, ולא נוצרה תיבה",
    "נשלח מייל · 3 נמענים",
]
try:
    import mailsetup
    WHOLE += [mailsetup._propagating_detail({"ttl": t}) + tail for t in (None, 40, 900, 82186) for tail in ("", " (נגזר מרשומת ה-AAAA)")]
except ImportError as e:
    if e.name not in ("dns", "flask", "requests"):
        raise
fails += [f"not whole: {english.english(x)}" for x in WHOLE if said.HEBREW.search(english.english(x))]

# a label's own name inside a refusal stays as its person wrote it
for own in ("unknown label(s) in query: 'מס או ביטוח' — this search could not have matched", "unknown label(s) in query: 30 שניות"):
    if english.english(own) != own:
        fails.append(f"a person's words were changed: {english.english(own)}")

HE = {"error": "שם תיבה נדרש", "messages": [{"subject": "שם תיבה נדרש", "labels": ["סיסמת יישום"], "from": "לא ידוע"}]}
EN = {"error": "A mailbox name is needed", "messages": [{"subject": "שם תיבה נדרש", "labels": ["סיסמת יישום"], "from": "לא ידוע"}]}
try:
    import profiles
    profiles._started = True            # no background reconciler in a test
    import service
    client = service.app.test_client()
except ImportError as e:
    if e.name not in ("flask", "werkzeug", "requests", "imapclient", "dns"):
        raise
    client = None
with tempfile.TemporaryDirectory() as reg:
    english.REGISTRY = reg
    for lang, want in (("he", HE), ("en", EN)):
        with open(os.path.join(reg, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": lang}, f)
        if english.answer(HE) != want:
            fails.append(f"{lang}: {english.answer(HE)}")
        if client is None:
            continue
        for path in ("/providers", "/setup/status"):
            r = client.get(path)
            text = json.dumps(r.get_json(), ensure_ascii=False)
            if r.status_code != 200 or bool(said.HEBREW.search(text)) != (lang == "he"):
                fails.append(f"{path} in {lang}: {r.status_code} {text[:300]}")
if fails:
    print(f"test_english: {len(fails)} failed")
    for x in fails:
        print("  ✗", x)
    sys.exit(1)
print(f"PASS  test_english: {seen} Hebrew sentences of the sources known, {len(english.SAID)} rows whole, "
      f"the routes {'asked' if client else 'not asked (no flask here)'}")
