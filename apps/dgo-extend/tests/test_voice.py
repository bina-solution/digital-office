#!/usr/bin/env python3
"""test_voice — the hub tells the group that the office which speaks there is silent, once, and that it is back (DGO-4520).

    python3 apps/dgo-extend/tests/test_voice.py         (python3 and requests only; Telegram and the vault are played)
"""
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import voice  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


HERD = {"hub": "vps1", "apps": {"azaria-group": "hp-laptop"},
        "offices": {"white-laptop": {"aliases": ["hp-laptop", "hp"], "label": {"he": "המחשב הלבן", "en": "HP"}},
                    "dell": {"label": {"he": "הדל"}}, "vps1": {"label": {"he": "השרת"}}}}
SINCE = 1798410614                                       # the night's own: 2026-12-28 00:30 where the owner is, a Monday
DOWN = {"hp-laptop": {"down_since": SINCE, "alerted": True, "kind": "down", "tier": "base"}}

with tempfile.TemporaryDirectory() as tmp:
    said, takes = [], {"ok": True}

    def send(text, silent):
        if takes["ok"]:
            said.append((text, silent))
        return takes["ok"]

    def go(state, at, me="vps1", doc=HERD, offices=("hp-laptop", "hp", "dell")):
        (Path(tmp) / "link-alerts.json").write_text(json.dumps(state), encoding="utf-8")
        said.clear()
        voice.run((doc, me, {}), tmp, "link-alerts.json", offices, now=SINCE + at, send=send)
        return list(said)

    def restart():                                       # the app starts again: what is on the disk is what it knows
        voice._kept.update(told=None, saved=True)

    def fresh():
        (Path(tmp) / voice.RECORD).unlink(missing_ok=True)
        restart()

    # the night of 2026-12-28, pass by pass
    check("five minutes, told on the board: the group hears nothing yet", go(DOWN, 310) == [])
    got = go(DOWN, 910)
    check("a quarter of an hour: one line, in the owner's hour, and it rings",
          got == [("המחשב הלבן לא עונה מאז 00:30. עד שיחזור, היישומים שלו לא זמינים וגם אני לא עונה כאן. אודיע כשיחזור.", False)], got)
    check("…once, however long it lasts", go(DOWN, 940) == [] and go(DOWN, 36000) == [])
    restart()
    check("…and a restart of this app does not tell it again", go(DOWN, 36030) == [])
    got = go({}, 645 * 60)
    check("it is back: one line, with how long", got == [("המחשב הלבן חזר, אחרי 10 שעות ו-45 דקות.", False)], got)
    check("…once", go({}, 646 * 60) == [])

    fresh()
    check("a fall that ended by itself in six minutes is never told", go(DOWN, 360) == [] and go({}, 400) == [])
    slow = {"hp-laptop": {**DOWN["hp-laptop"], "kind": "slow"}}
    check("a tunnel that is alive and a check that is late is not a fall", go(slow, 1000) == [])
    check("…until the board calls it one", len(go(DOWN, 1900)) == 1)

    fresh()
    takes["ok"] = False
    check("Telegram did not take it: nothing is recorded as told", go(DOWN, 1000) == [] and not (Path(tmp) / voice.RECORD).exists())
    takes["ok"] = True
    check("…and the next pass tells it", len(go(DOWN, 1030)) == 1)
    takes["ok"] = False
    go({}, 2000)
    takes["ok"] = True
    check("the same for its return", len(go({}, 2030)) == 1)

    # what is not a return (the second reader)
    fresh()
    go(DOWN, 1000)
    less = {"hp-laptop": {**DOWN["hp-laptop"], "tier": "extra"}}
    moved = {**HERD, "apps": {"azaria-group": "dell"}}
    check("still down, and the herd file calls it less critical or moves the group's app: no «back»",
          go(less, 1100) == [] and go(DOWN, 1130, doc=moved) == [])
    check("a link that was removed is no «back», and its record is no fall", go(DOWN, 1200, offices=("dell",)) == [])
    renamed = {**DOWN, "hp": {**DOWN["hp-laptop"], "down_since": SINCE + 5000}}
    check("…and the next fall, under the office's new id, is told", len(go(renamed, 6000, offices=("hp", "dell"))) == 1)

    fresh()
    (Path(tmp) / "voice.tmp").mkdir()                    # nothing can be written
    check("a disk that takes no write: the line is posted once, not at every pass",
          [len(go(DOWN, at)) for at in (1000, 1030, 1060)] == [1, 0, 0])
    (Path(tmp) / "voice.tmp").rmdir()
    go(DOWN, 1090)
    check("…and it is on the disk once that can be written", (Path(tmp) / voice.RECORD).exists())

    fresh()
    check("an office that is not the hub says nothing", go(DOWN, 1000, me="dell") == [])
    check("nor the speaker of itself", go(DOWN, 1000, me="white-laptop") == [])
    check("nor an office that is not the herd's", go(DOWN, 1000, me="") == [])
    check("another office's fall is not the group's", go({"dell": {**DOWN["hp-laptop"], "tier": "extra"}}, 1000) == [])
    check("a client's machine by the same name is not ours", go({"hp": {**DOWN["hp-laptop"], "tier": ""}}, 1000) == [])
    fresh()
    (Path(tmp) / voice.RECORD).write_text(json.dumps({"office": "hp-laptop", "since": SINCE}))
    try:
        (Path(tmp) / "link-alerts.json").write_text("{cut")
        said.clear()
        voice.run((HERD, "vps1", {}), tmp, "link-alerts.json", {"hp-laptop"}, now=SINCE + 5000, send=send)
        check("a record that cannot be read is no «back»", False)
    except ValueError:
        check("a record that cannot be read is no «back»", said == [], said)

DAY = 86400
check("on Shabbat it rings no phone, and before and after it does",
      [voice.quiet(SINCE + 4 * DAY + h * 3600) for h in (14, 15, 24, 44, 45)] == [False, True, True, True, False],
      [str(voice._local(SINCE + 4 * DAY + h * 3600)) for h in (14, 15, 24, 44, 45)])
check("how long, in words", [voice._lasted(m * 60, "he") for m in (1, 37, 60, 61, 122, 170)]
      == ["דקה", "37 דקות", "שעה", "שעה ודקה", "שעתיים ושתי דקות", "שעתיים ו-50 דקות"], [voice._lasted(m * 60, "he") for m in (1, 37, 60, 61, 122, 170)])
check("in English", voice.words("up", "HP", 0, 645 * 60, "en") == "HP is back, after 10 hours and 45 minutes.")


class Gone:
    def post(self, url, **kw):
        raise voice.requests.ConnectionError(url)


real, TOKEN = voice.requests.post, "123456789:" + "x" * 35
voice._bot = lambda: TOKEN
voice.os.environ["DGO_VOICE_CHAT"] = "-100"
voice.requests.post = Gone().post
try:
    voice._ask("getChat")
    why = "no error"
except RuntimeError as e:
    why = str(e) + repr(e.__cause__)
voice.requests.post = real
check("an error never carries the token", "did not answer" in why and TOKEN not in why, why)

print("\ntest_voice: " + (f"{len(FAILS)} FAILED" if FAILS else "all passed"))
sys.exit(1 if FAILS else 0)
