#!/usr/bin/env python3
"""DGO-2960 — the end-of-Shabbat report: what happened, which files changed, which actions were taken, every insight
mapped; and DGO-2981 — the same page says whether the group was answering at all.

    python3 apps/azaria-group/relay/test_shabbat_report.py

Measured on this office (the HP, 2026-12-07): the Shabbat of 04–05.12 the group heard one message of the owner's at
14:40Z and took nothing until a renewal line at 15:41Z — 61 minutes deaf, said nowhere; and on 06.12 236 refusals in a
row were «not-focused», a code no renewal understood. These checks pin that the page is made once a week from what the
office keeps (no new mechanism), that it never goes out inside Shabbat, and that it says «not measured» when a source
cannot answer instead of guessing."""
import datetime
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import reports      # noqa: E402

UTC = datetime.timezone.utc


def at(day, hm, zone=UTC):
    y, m, d = (int(x) for x in day.split("-"))
    h, mi = (int(x) for x in hm.split(":"))
    return datetime.datetime(y, m, d, h, mi, tzinfo=zone).timestamp()


#: a Shabbat clock with no astronomy: candle lighting Friday 14:12Z, havdalah Saturday 15:12Z — the same contract as
#: scripts/shabbat.py's window(): «this week's Shabbat around `t`, the one in progress else the next one»
HAVDALAH = datetime.datetime(2026, 12, 5, 15, 12, tzinfo=UTC)


def window(t):
    j = (t - HAVDALAH).total_seconds() // (7 * 86400)
    end = HAVDALAH + datetime.timedelta(days=7 * int(j))
    while end <= t:
        end += datetime.timedelta(days=7)
    return end - datetime.timedelta(days=1, hours=1), end


R = [{"id": "shabbat", "on": True, "at": "00:00"}]


class DueTests(unittest.TestCase):
    """Once a week, from havdalah — never inside Shabbat, never twice."""

    def test_nothing_is_due_inside_shabbat(self):
        # 14:40Z on Saturday 05.12 is before havdalah (15:12Z): last week's report already went out and this one is
        # still being lived — nothing is due, and `Reports.tick` posts nothing inside Shabbat in any case
        sent = {"shabbat": {"day": "2026-11-28", "result": reports.SENT}}
        self.assertEqual(reports.due(R, at("2026-12-05", "14:40"), UTC, sent, window=window), [])

    def test_it_is_due_the_moment_the_shabbat_ended(self):
        sent = {"shabbat": {"day": "2026-11-28", "result": reports.SENT}}
        self.assertEqual(reports.due(R, at("2026-12-05", "15:11"), UTC, sent, window=window), [])
        self.assertEqual(reports.due(R, at("2026-12-05", "15:13"), UTC, sent, window=window), ["shabbat"])

    def test_the_next_day_is_the_same_week_and_sends_nothing_twice(self):
        sent = {"shabbat": {"day": "2026-12-05", "result": reports.SENT}}
        self.assertEqual(reports.due(R, at("2026-12-06", "09:00"), UTC, sent, window=window), [])
        self.assertEqual(reports.due(R, at("2026-12-11", "12:00"), UTC, sent, window=window), [], "still the week")

    def test_a_saturday_nobody_was_awake_for_is_still_answered_on_sunday(self):
        # the relay was down on Saturday evening: nothing was marked, and Sunday's first tick is due
        self.assertEqual(reports.due(R, at("2026-12-06", "08:00"), UTC, {}, window=window), ["shabbat"])

    def test_the_shabbats_own_hour_is_a_floor_on_the_office_clock(self):
        r = [{"id": "shabbat", "on": True, "at": "18:00"}]
        self.assertEqual(reports.due(r, at("2026-12-05", "16:00"), UTC, {}, window=window), [], "not before 18:00")
        self.assertEqual(reports.due(r, at("2026-12-05", "18:01"), UTC, {}, window=window), ["shabbat"])

    def test_a_failed_week_is_tried_again_but_a_sent_one_is_not(self):
        sent = {"shabbat": {"day": "2026-12-05", "result": "נכשל: x", "tries": 1, "t": 0}}
        self.assertEqual(reports.due(R, at("2026-12-05", "20:00"), UTC, sent, window=window), ["shabbat"],
                         "a failure is retried the same day, as every report is")
        sent["shabbat"] = {"day": "2026-12-05", "result": reports.SENT}
        self.assertEqual(reports.due(R, at("2026-12-05", "20:00"), UTC, sent, window=window), [])

    def test_an_office_without_the_clock_posts_no_shabbat_report(self):
        self.assertEqual(reports.due(R, at("2026-12-05", "20:00"), UTC, {}, window=None), [])

    def test_one_week_later_the_report_is_due_again(self):
        sent = {"shabbat": {"day": "2026-12-05", "result": reports.SENT}}
        self.assertEqual(reports.due(R, at("2026-12-12", "15:20"), UTC, sent, window=window), ["shabbat"])

    def test_every_is_not_the_shabbat_reports(self):
        # DGO-3298: a cadence in days is the daily reports' — the Shabbat's summary keeps its own week
        r = [dict(R[0], every=14)]
        sent = {"shabbat": {"day": "2026-12-05", "result": reports.SENT, "went": "2026-12-05"}}
        self.assertEqual(reports.due(r, at("2026-12-12", "15:20"), UTC, sent, window=window), ["shabbat"])

    def test_the_day_key_is_the_office_clock_not_the_machines(self):
        il = datetime.timezone(datetime.timedelta(hours=2), "IST")
        # 15:13Z on 05.12 is 17:13 in the office: its own key is still 05.12
        self.assertEqual(reports.shabbat_key(at("2026-12-05", "15:13"), il, window), "2026-12-05")


class FeedTests(unittest.TestCase):
    """The helpers the page is made of."""

    def test_a_time_is_read_from_every_shape_the_office_writes(self):
        self.assertEqual(reports._at("2026-12-05T15:12:00Z"), at("2026-12-05", "15:12"))
        self.assertEqual(reports._at("1796551200000-0"), 1796551200.0, "a stream id's own clock")
        self.assertEqual(reports._at(""), 0.0)
        self.assertEqual(reports._at(None), 0.0)
        self.assertEqual(reports._at("not a time"), 0.0)

    def test_inside_the_window_includes_its_first_second_and_not_its_last(self):
        start, end = at("2026-12-04", "14:14"), at("2026-12-05", "15:12")
        self.assertTrue(reports._in("2026-12-04T14:14:00Z", start, end))
        self.assertTrue(reports._in("2026-12-05T15:11:59Z", start, end))
        self.assertFalse(reports._in("2026-12-05T15:12:00Z", start, end))
        self.assertFalse(reports._in("", start, end))


class FakeRedis:
    """Just the two commands the page reads: GET (the relay's status) and XRANGE (the group's stream)."""

    def __init__(self, status=None, streams=None):
        self.status = json.dumps(status or {}) if status is not None else ""
        self.streams = streams or {}

    def cmd(self, *args):
        if args[0] == "GET":
            return self.status
        if args[0] == "XRANGE":
            rows = self.streams.get(args[1]) or []
            lo, hi = int(args[2].split("-")[0]), int(args[3].split("-")[0])
            # …honouring the range asked for, as redis does: what the tests put in a stream is not what every window
            # may count (the office writes at one time and the stream keeps it by id)
            return [(eid, flat) for eid, flat in rows
                    if lo <= _ms(dict(zip(flat[0::2], flat[1::2])).get("at") or "") <= hi]
        return None


def _ms(at: str) -> int:
    """An ISO time in milliseconds, as a stream id's first half is — the fake's range check."""
    try:
        return int(reports._at(at) * 1000)
    except (TypeError, ValueError):
        return 0


def entries(rows):
    """[(eid, [field, value, …])] as redis hands an XRANGE back."""
    return [("1-0", ["type", "message.new", "at", when, "data", json.dumps(d, ensure_ascii=False)])
            for when, d in rows]


W = window(datetime.datetime(2026, 12, 5, 15, 11, tzinfo=UTC))     # the Shabbat of 04–05.12 (in progress)


def rec(msg, text, state="working", when="2026-12-04T18:00:00Z", history=None, **kw):
    r = {"chat_id": -1001, "message_id": msg, "msg": msg, "state": state, "at": when, "sender": "ED",
         "text": text, "history": history or [{"at": when, "state": state, "by": "relay"}]}
    r.update(kw)
    return r


class BodyTests(unittest.TestCase):
    def make(self, records=(), status=None, streams=None, files=(["apps/x.py"], ""), fetch=None):
        """No network in a test: a source that is not injected REFUSES, and the page must say «not measured» — which is
        exactly what it must do on an office where that app is not installed (never a guess, never a hang)."""
        def refuse(url):
            raise OSError("not installed here")
        return reports.shabbat_report(
            W, UTC, list(records), r=FakeRedis(status, streams), now=at("2026-12-05", "15:13"),
            files_of=lambda w: files, fetch=fetch or refuse)

    def test_an_english_dgo_finds_an_insight_written_in_english(self):
        # the owner, msg 4834 (DGO-3486): an English DGO writes its insights in English — and reads its page in English
        tests_offline.speak(self, "en")
        out = self.make([rec(3301, "fix the report", state="done", when="2026-12-04T18:00:00Z",
                             note="Lesson learned: the disk was full, so the line stopped")])
        self.assertIn("🧭 Insights mapped: 1", out)
        self.assertIn("Lesson learned: the disk was full", out)
        self.assertNotIn("לא נרשמה תובנה", out)

    def test_the_page_says_what_happened_what_was_done_and_what_changed(self):
        recs = [rec(3301, "תסדר את הדוח", state="working", when="2026-12-04T18:00:00Z"),
                rec(3302, "תוודא שהכל חי", state="done", when="2026-12-04T19:00:00Z",
                    proof="הדוח בקבוצה",
                    history=[{"at": "2026-12-04T19:10:00Z", "state": "done", "by": "answerer"}])]
        streams = {reports.STREAM: entries([
            ("2026-12-04T14:40:00Z", {"sender": "ED", "out": False, "text": "שבת שלום"}),
            ("2026-12-04T14:41:00Z", {"sender": "Azaria", "out": False, "text": "שבת שלום"}),
            ("2026-12-04T15:00:00Z", {"sender": "ED", "out": True, "text": "הודעה שיצאה ממנו"}),
            ("2026-12-09T09:00:00Z", {"sender": "ED", "out": False, "text": "אחרי השבת"})])}
        out = self.make(recs, streams=streams)
        lines = out.split("\n")
        self.assertTrue(all(ln.startswith(reports.RLM) for ln in lines), "a Latin first letter never turns a line")
        self.assertIn("סיכום השבת", lines[0])
        self.assertIn("1 הודעה של הבעלים", out, "the bot's own line and his outgoing one are not his messages")
        self.assertIn("✅ פעולות שבוצעו: 2", out, "taken (✍) and done (👌) are two moves of the desk")
        self.assertIn("תוודא שהכל חי", out, "the request that was done is named, with its proof")
        self.assertIn("הדוח בקבוצה", out)
        self.assertIn("📝 קבצים שהשתנו: 1", out)
        self.assertIn("apps/x.py", out)

    def test_the_page_says_whether_the_group_was_answering_and_how_the_session_changed(self):
        status = {"session": "local_bf512d3e-f598-4974-89a3-e01d8e5acba2",
                  "at": "2026-12-05T15:12:30Z",
                  "renewals": [{"at": "2026-12-04T15:41:00Z", "old": "local_a", "new": "local_b",
                                "why": "msg 3300 refused for 61 min: not-focused"}],
                  "refusing": {"msg": 3311, "since": "2026-12-05T14:00:00Z", "why": "the app shows another page"}}
        out = self.make(status=status)
        self.assertIn("🧵 השיחה של עזריה", out)
        self.assertIn("1 חילופי שיחה בשבת", out)
        self.assertIn("not-focused", out, "the renewal says why, in the door's own words")
        self.assertIn("נדחית מאז 14:00", out)

    def test_a_source_that_cannot_answer_is_said_as_not_measured_never_guessed(self):
        out = self.make(files=([], "אין git ב-/checkout (FileNotFoundError)"))
        self.assertIn("לא נמדד — אין git", out)
        self.assertIn("🛡️ האבטחה לא ענתה — לא נמדד", out, "no security app reachable in this test")
        self.assertIn("🧭 תובנות", out)

    def test_what_the_owner_has_not_had_answered_is_named_first(self):
        recs = [rec(3310, "מה קורה עם הדוח", state="working", when="2026-12-04T18:00:00Z")]
        out = self.make(recs)
        self.assertIn("⏳ פתוחות ולא נענו: 1", out)
        self.assertIn("מה קורה עם הדוח", out)

    def test_the_insights_the_office_wrote_down_are_collected_once(self):
        recs = [rec(3320, "x", state="done", when="2026-12-04T18:00:00Z",
                    note="תובנה: opening the session costs 40 s — לפתוח אחת ליום")]
        streams = {reports.STREAM: entries([
            ("2026-12-04T19:00:00Z", {"sender": "Azaria", "out": False,
                                      "text": "תובנה: הקבוצה שותקת כשאין דופק על השיחה"}),
            ("2026-12-04T19:05:00Z", {"sender": "Azaria", "out": False,
                                      "text": "תובנה: הקבוצה שותקת כשאין דופק על השיחה"})])}
        out = self.make(recs, streams=streams)
        self.assertIn("🧭 תובנות שמופו: 2", out)
        self.assertIn("עלות שיחה", out.replace("opening the session costs", "עלות שיחה"))
        self.assertEqual(out.count("שותקת כשאין דופק"), 1, "the same insight twice is one line")


if __name__ == "__main__":
    unittest.main(verbosity=2)
