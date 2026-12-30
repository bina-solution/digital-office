#!/usr/bin/env python3
"""test_notice_twin — the security app's notices carry their English twin (DGO-3313).

    python3 platform-base/security/tests/test_notice_twin.py      # in the security image: exit 0 = it holds

A notice is Hebrew (`title`, `body`); an English office reads `title_en`/`body_en` beside it, and an answer's
`label_en` beside its `label`. What is asked: `notify` sends the twin only when given and leaves the Hebrew as it was;
the bot's words (tg_say) carry theirs, and a `note` stays an event; a request for approval carries its twin and both of
its answers' `label_en`; the day's account sends its English (no Hebrew letter in it) and keeps it beside the Hebrew
report, so a resend of that day carries it too.

It needs the app's own packages (fastapi), so off the image it prints NOT RUN and exits 2: never a pass.
"""
import asyncio
import os
import queue
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

try:
    import fastapi  # noqa: F401
except ImportError:
    print("NOT RUN test_notice_twin: fastapi is not importable here — run it in the security image")
    sys.exit(2)

ROOT = tempfile.mkdtemp(prefix="twin-")
for name in ("data", "sensor", "registry"):
    os.makedirs(os.path.join(ROOT, name), exist_ok=True)
os.environ.update(SECURITY_DATA=os.path.join(ROOT, "data"), SENSOR_DIR=os.path.join(ROOT, "sensor"),
                  SECURITY_REGISTRY=os.path.join(ROOT, "registry"), DOCKER_SOCK=os.path.join(ROOT, "no.sock"))

import app  # noqa: E402

HEBREW = re.compile(r"[֐-׿]")
FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def sent():
    """What notify queued for the sender (no sender thread runs here: nothing is POSTed)."""
    out = []
    while True:
        try:
            out.append(app.notices_q.get_nowait())
        except queue.Empty:
            return out


app.NOTIFY_URL = "http://notifications.test"     # notify queues only for an office with a board

app.notify("כותרת", "גוף", "info", "t:1", en=("Title", "Body"))
app.notify("כותרת", "גוף", "info", "t:2")
a, b = sent()
check("notify: the twin is sent as title_en/body_en, the Hebrew as it was",
      (a["title"], a["body"], a["title_en"], a["body_en"]) == ("כותרת", "גוף", "Title", "Body"), a)
check("notify: no twin given, none sent", "title_en" not in b and "body_en" not in b, b)

app.tg_say("warn", "בוט הטלגרם הוצא", "על ידי x", en=("The Telegram bot was removed", "By x"))
app.tg_say("note", "בוט הטלגרם צורף לקבוצה", "", en=("The Telegram bot was added to a group", "x"))
n = sent()
check("tg_say: the bot's words carry their twin; a note is an event only",
      len(n) == 1 and n[0]["title_en"] == "The Telegram bot was removed" and n[0]["body_en"] == "By x", n)

ip = "198.51.100.7"
app.on_gate(0, {"kind": "request", "ip": ip})
n = sent()
acts = (n[0].get("meta") or {}).get("actions") or [] if n else []
check("a request for approval: its twin, in English, and the Hebrew as it was",
      len(n) == 1 and n[0]["title"] == f"מבקשים אישור להיכנס ללשכה: {ip}"
      and n[0]["title_en"] == f"Asking for approval to enter the DGO: {ip}"
      and not HEBREW.search(n[0]["title_en"] + n[0]["body_en"]), n)
check("a request for approval: both answers carry label_en beside their label",
      [(x["label"], x.get("label_en")) for x in acts] == [("אשר ל-24 שעות", "Allow for 24 hours"), ("חסום", "Block")], acts)

app.DIGEST_HOUR, app.DIGEST_MINUTE = 0, 0
app.digest_tick()
day = app.store.get("digest_day")
n = [x for x in sent() if str(x.get("source_id")).startswith("daily:")]
d = n[0] if n else {}
check("the day's account: sent with its English twin, no Hebrew letter in it",
      len(n) == 1 and d.get("source_id") == "daily:latest" and d.get("title_en", "").startswith("DGO entry summary · ") and "Needs you: " in d.get("body_en", "")
      and not HEBREW.search(d.get("title_en", "") + d.get("body_en", "")) and HEBREW.search(d.get("body", "")), n)
kept = (app.store.get("report_en") or {}).get(day) or {}
check("the day's account: its English kept beside the Hebrew report",
      app.store.report(day) and kept == {"title": d.get("title_en"), "counted": d.get("body_en")}, kept)


class Req:
    headers: dict = {}

    async def json(self):
        return {"day": day}


asyncio.run(app.report_resend(Req()))
n = [x for x in sent() if str(x.get("source_id")).startswith(f"daily:{day}:again:")]
check("a resend of the day's account carries the English kept for it",
      len(n) == 1 and n[0].get("title_en") == kept.get("title") and n[0].get("body_en") == kept.get("counted"), n)

# DGO-4636 (msg 9222): vps1 had 392 rows of «נחסם <address>» in two weeks — a scanner is one row, a person's own is not lost
app.trust.why, app.mode = (lambda ip: ""), (lambda: "enforce")
for jail, ips in (("scan", ("198.51.100.21", "198.51.100.22")), ("sshd", ("198.51.100.23",)), ("auth", ("198.51.100.24",))):
    for one in ips:
        app.jails.decide = lambda now, j=jail, i=one: [{"ip": i, "jail": j, "reason": "7 כשלונות, 3 נתיבי בדיקה: /wp-login.php"}]
        app.decide()
n = [x for x in sent() if str(x.get("source_id")).startswith("ban:")]
scans = [x for x in n if x["source_id"] == "ban:scans"]
check("bans: every scanner writes to the one row, with the day's count and the last address",
      [x["title"] for x in scans] == [f"סריקות שנחסמו ביממה האחרונה: {i}" for i in (1, 2, 3)]
      and "198.51.100.23" in scans[-1]["body"] and scans[-1]["title_en"] == "Scans blocked in the last day: 3"
      and scans[-1]["level"] == "info", n)
check("bans: failed sign-ins keep a row of their own, a warning",
      [(x["source_id"], x["level"]) for x in n if x not in scans] == [("ban:198.51.100.24", "warning")], n)
check("bans: a scan's row has an English twin with no Hebrew letter in it",
      not HEBREW.search(scans[-1]["title_en"] + scans[-1]["body_en"]), scans[-1:])

if FAILS:
    print(f"test_notice_twin: FAIL — {len(FAILS)}: " + "; ".join(FAILS))
    sys.exit(1)
print("test_notice_twin: all passed")
