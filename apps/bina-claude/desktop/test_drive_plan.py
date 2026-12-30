#!/usr/bin/env python3
"""test_drive_plan — the account's plan as the app shows it, noted by the drive for the door's health (DGO-3091).

Measured on the Dell 2026-12-14 17:5xZ: the composer row's button «Usage: Weekly · all models: 36%, Resets Wed 6:00 AM»
(the app's machine runs on Etc/UTC); the 5-hour window shows only as a banner above the composer («Approaching 5-hour
limit», «Over 90% of your 5-hour limit used · Resets …»). A send the app took and then refused for the limit is the
CLI's own record in the transcript (apiError «usage_limit_reached», rate_limit_info.resetsAt) — answered `usage-limit`
with its reset, looked for only near the limit.
    python3 apps/bina-claude/desktop/test_drive_plan.py
"""
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
UTC = dt.timezone.utc
MON = dt.datetime(2026, 12, 14, 17, 50, tzinfo=UTC)      # a Monday
BUTTON = "Usage: Weekly · all models: 36%, Resets Wed 6:00 AM"


def ms(d):
    return int(d.timestamp() * 1000)


class ResetOf(unittest.TestCase):
    def test_a_weekday_and_its_time_the_next_such_moment(self):
        self.assertEqual(drive.reset_of("Wed 6:00 AM", MON), ms(dt.datetime(2026, 12, 16, 6, 0, tzinfo=UTC)))

    def test_the_same_weekday_already_past_is_next_week(self):
        self.assertEqual(drive.reset_of("Mon 9:00 AM", MON), ms(dt.datetime(2026, 12, 21, 9, 0, tzinfo=UTC)))

    def test_a_time_alone_today_or_tomorrow(self):
        self.assertEqual(drive.reset_of("7:10 PM", MON), ms(dt.datetime(2026, 12, 14, 19, 10, tzinfo=UTC)))
        self.assertEqual(drive.reset_of("5 PM", MON), ms(dt.datetime(2026, 12, 15, 17, 0, tzinfo=UTC)))
        self.assertEqual(drive.reset_of("12:30 AM", MON), ms(dt.datetime(2026, 12, 15, 0, 30, tzinfo=UTC)))

    def test_words_it_cannot_read_are_none_never_a_guess(self):
        for w in ("soon", "Wed", "25:00", "13 PM", "6", "Dec 15"):
            self.assertIsNone(drive.reset_of(w, MON), w)

    def test_a_date_is_this_years_or_the_nexts_and_one_already_past_is_none(self):
        # the limit's card, 2026-12-30: «Resets Sat, Jan 2, 6:00 PM» (DGO-4828)
        now = dt.datetime(2026, 12, 30, 10, 48, tzinfo=UTC)
        self.assertEqual(drive.reset_of("Sat, Jan 2, 6:00 PM", now), ms(dt.datetime(2027, 1, 2, 18, 0, tzinfo=UTC)))
        self.assertEqual(drive.reset_of("Dec 31 at 9am", now), ms(dt.datetime(2026, 12, 31, 9, 0, tzinfo=UTC)))
        for w in ("Mon, Dec 28, 6:00 PM", "Feb 30, 6:00 PM", "Sat, Jan 2"):
            self.assertIsNone(drive.reset_of(w, now), w)


class UsageOf(unittest.TestCase):
    def test_the_usage_button_its_week_and_reset(self):
        u = drive.usage_of(["Add", "Model: Opus 5.5 Extra", BUTTON], [], MON)
        self.assertEqual([u["week_pct"], u["resets_ms"]], [36, ms(dt.datetime(2026, 12, 16, 6, 0, tzinfo=UTC))])
        self.assertEqual(u["five_hour"], {"pct": None, "banner_seen": False})

    def test_the_5_hour_banners(self):
        self.assertEqual(drive.usage_of([BUTTON], ["Over 90% of your 5-hour limit used · Resets 7:10 PM"], MON)["five_hour"]["pct"], 90)
        a = drive.usage_of([BUTTON], ["Approaching 5-hour limit"], MON)["five_hour"]
        self.assertEqual([a["banner_seen"], a["pct"], a["banner"]], [True, None, "Approaching 5-hour limit"])

    def test_a_limit_banner_in_the_strip_is_the_limit_reached_with_its_reset(self):
        # the strip as the tree gives it: the transcript's own lines of a limit are dropped there (test_tree_dock); what
        # is left is the app's banner, the one at the limit too — never filtered out (the second reader, round 2)
        f = drive.usage_of([BUTTON], ["You've hit your 5-hour limit · resets 7:10pm (UTC)"], MON)["five_hour"]
        self.assertEqual([f["banner_seen"], f["pct"], f["resets_ms"]],
                         [True, 100, ms(dt.datetime(2026, 12, 14, 19, 10, tzinfo=UTC))])
        g = drive.usage_of([BUTTON], ["Over 90% of your 5-hour limit used · Resets 7:10 PM"], MON)["five_hour"]
        self.assertEqual([g["pct"], g["resets_ms"]], [90, ms(dt.datetime(2026, 12, 14, 19, 10, tzinfo=UTC))])

    def test_a_weekly_banner_is_the_week_never_the_5_hours(self):
        # the third reader: «hit your … limit» of the week once read as the 5-hour window at 100 % with a reset days off
        u = drive.usage_of([BUTTON], ["You've hit your weekly limit · Resets Wed 6:00 AM"], MON)
        self.assertEqual([u["week_pct"], u["resets_ms"]], [100, ms(dt.datetime(2026, 12, 16, 6, 0, tzinfo=UTC))])
        self.assertEqual(u["five_hour"], {"pct": None, "banner_seen": False})
        a = drive.usage_of([BUTTON], ["Approaching weekly limit"], MON)
        self.assertEqual([a["week_pct"], a["week_banner"], a["five_hour"]["banner_seen"]], [36, "Approaching weekly limit", False])

    def test_the_limits_card_is_the_week_at_its_limit_with_its_reset(self):
        # as the tree hands it (test_tree_dock.NewPage), its lone pieces beside it: they say nothing more
        now = dt.datetime(2026, 12, 30, 10, 48, tzinfo=UTC)
        u = drive.usage_of(["Send", "Model: Opus 5.6 Medium"], [
            "Chat mode", "Sat, Jan 2, 6:00 PM", "Resets", "·", "Get more usage to keep working",
            "Weekly limit reached Get more usage to keep working · Resets Sat, Jan 2, 6:00 PM"], now)
        self.assertEqual([u["week_pct"], u["resets_ms"]], [100, ms(dt.datetime(2027, 1, 2, 18, 0, tzinfo=UTC))])
        self.assertEqual(u["five_hour"], {"pct": None, "banner_seen": False})

    def test_one_models_limit_changes_no_figure(self):
        u = drive.usage_of(["Usage: Weekly · all models: 40%, Resets Wed 6:00 AM"],
                           ["You've hit your Opus limit · Resets Wed 6:00 AM"], MON)
        self.assertEqual([u["week_pct"], u["five_hour"]], [40, {"pct": None, "banner_seen": False}])
        self.assertEqual(u["model_banner"], "You've hit your Opus limit · Resets Wed 6:00 AM")

    def test_a_limit_the_banner_does_not_name_is_seen_with_no_figure(self):
        f = drive.usage_of([BUTTON], ["You've reached your usage limit"], MON)["five_hour"]
        self.assertEqual([f["banner_seen"], f["pct"]], [True, None], "seen — and no 100 % it does not say")

    def test_a_5_hour_reset_further_than_5_hours_is_a_banner_left_over_no_reset(self):
        # 17:50, a banner still saying «Resets 5:10 PM»: that window reset 40 minutes ago — never «tomorrow 17:10»
        f = drive.usage_of([BUTTON], ["Over 90% of your 5-hour limit used · Resets 5:10 PM"], MON)["five_hour"]
        self.assertEqual([f["pct"], f.get("resets_ms")], [90, None])

    def test_the_week_is_all_models_never_one_models_button(self):
        # the fourth reader: «Usage: Weekly · Opus: 100%» once read as the account's week at 100 %
        u = drive.usage_of(["Usage: Weekly · Opus: 100%, Resets Wed 6:00 AM", BUTTON], [], MON)
        self.assertEqual([u["week_pct"], u["week_text"]], [36, BUTTON])
        self.assertIsNone(drive.usage_of(["Usage: Weekly · Opus: 100%, Resets Wed 6:00 AM"], [], MON)["week_pct"])

    def test_the_banner_nearest_the_box_is_the_one_said(self):
        # the strip comes nearest-first (measured): the banner right above the box, never an older line further up
        f = drive.usage_of([BUTTON], ["Over 90% of your 5-hour limit used · Resets 7:10 PM", "Approaching 5-hour limit"], MON)["five_hour"]
        self.assertEqual([f["banner"], f["pct"]], ["Over 90% of your 5-hour limit used · Resets 7:10 PM", 90])

    def test_a_limit_the_banner_does_not_name_files_no_5_hour_reset(self):
        f = drive.usage_of([BUTTON], ["You've reached your usage limit · Resets 7:10 PM"], MON)["five_hour"]
        self.assertEqual([f["banner_seen"], f["pct"], f.get("resets_ms")], [True, None, None])

    def test_a_strip_not_read_says_nothing_of_the_5_hours(self):
        self.assertIsNone(drive.usage_of([BUTTON], None, MON)["five_hour"], "never «no banner» for a strip nobody read")

    def test_no_button_no_week(self):
        self.assertIsNone(drive.usage_of(["Add", "Send"], [], MON)["week_pct"])


class Noted(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        drive.USAGE_NOTE, drive.REFUSED_NOTE = os.path.join(d, "usage.json"), os.path.join(d, "refused.json")
        drive._usage_noted = (None, 0.0)

    def test_a_composer_read_notes_the_plan_with_when(self):
        drive.note_usage({"buttons": [BUTTON], "dock": ["Approaching 5-hour limit"]})
        u = drive.read_usage()
        self.assertEqual([u["week_pct"], u["five_hour"]["banner_seen"]], [36, True])
        self.assertGreater(u["read_ms"], 0)
        self.assertEqual(u["five_hour"]["read_ms"], u["read_ms"], "the strip read now: its own time")
        self.assertEqual(oct(os.stat(drive.USAGE_NOTE).st_mode & 0o777), "0o600")

    def test_a_read_that_did_not_read_the_strip_keeps_the_last_strip_read_with_its_time(self):
        drive.write_usage({"five_hour": {"pct": None, "banner_seen": False, "read_ms": 123}})
        drive.note_usage({"buttons": [BUTTON], "dock": None})
        u = drive.read_usage()
        self.assertEqual([u["week_pct"], u["five_hour"]["read_ms"]], [36, 123], "never a fresh «no banner» unread")

    def test_a_read_with_no_usage_button_keeps_the_last_week_with_its_time(self):
        """The New page of the app's screen since 2026-12-15 03:06Z has no «Usage: …» button (measured): a read there
        noted the week as unknown, stamped now — and near_limit stopped looking for the limit's refusal."""
        now = int(drive.time.time() * 1000)
        drive.write_usage({"read_ms": now - 60000, "week_pct": 96, "resets_ms": 5,
                           "five_hour": {"pct": None, "banner_seen": False, "read_ms": now - 60000}})
        drive.note_usage({"buttons": ["Add", "Dictate", "Send", "Folder: digital-office", "Model: Opus 5.5 Extra"],
                          "dock": []})
        u = drive.read_usage()
        self.assertEqual([u["week_pct"], u["resets_ms"], u["read_ms"]], [96, 5, now - 60000], "the week as last read")
        self.assertTrue(drive.near_limit(), "still near: a send's answer is looked at")

    def test_an_old_week_never_hides_a_5_hour_strip_read_now(self):
        """The reader: the note's top read_ms is the week's; over an hour old, it threw away a 5-hour banner read now."""
        now = int(drive.time.time() * 1000)
        drive.write_usage({"read_ms": now - 2 * 3600 * 1000, "week_pct": 40,
                           "five_hour": {"pct": None, "banner_seen": False, "read_ms": now - 2 * 3600 * 1000}})
        drive.note_usage({"buttons": ["Add", "Send"], "dock": ["Approaching 5-hour limit"]})
        self.assertTrue(drive.near_limit(), "the strip read now says near")

    def test_a_week_banner_read_now_is_never_overwritten_by_the_last_week(self):
        """The reader: a week's limit banner sets the week to 100 on a read with no «Usage: …» button — it stands."""
        now = int(drive.time.time() * 1000)
        drive.write_usage({"read_ms": now - 60000, "week_pct": 40, "resets_ms": 5,
                           "five_hour": {"pct": None, "banner_seen": False, "read_ms": now - 60000}})
        drive.note_usage({"buttons": ["Add", "Send"], "dock": ["You've hit your weekly limit · Resets Wed 6:00 AM"]})
        u = drive.read_usage()
        self.assertEqual(u["week_pct"], 100, u)
        self.assertGreater(u["read_ms"], now - 60000, "read now, with its time")

    def test_a_models_banner_puts_the_send_near_the_limit_and_stands_while_the_strip_is_unread(self):
        drive.note_usage({"buttons": [BUTTON], "dock": ["You've hit your Opus limit · Resets Wed 6:00 AM"]})
        self.assertTrue(drive.near_limit(), "a send on that model is refused by the CLI: its answer is looked at")
        drive._usage_noted = (None, 0.0)
        drive.note_usage({"buttons": [BUTTON], "dock": None})
        self.assertIn("Opus", drive.read_usage().get("model_banner", ""))
        drive._usage_noted = (None, 0.0)
        drive.note_usage({"buttons": [BUTTON], "dock": []})
        self.assertNotIn("model_banner", drive.read_usage(), "a strip read with no banner: gone")
        self.assertFalse(drive.near_limit())

    def test_an_old_strips_banner_never_keeps_the_send_near_the_limit(self):
        # the fourth reader: carried under a fresh read time, an hour-old model banner made every send pay the look
        now = int(drive.time.time() * 1000)
        drive.write_usage({"read_ms": now, "week_pct": 36, "model_banner": "You've hit your Opus limit",
                           "five_hour": {"pct": None, "banner_seen": False, "read_ms": now - 2 * 3600 * 1000}})
        self.assertFalse(drive.near_limit(), "the strip that saw it is two hours old")

    def test_a_refusal_is_its_own_note_never_touched_by_a_composer_read(self):
        drive.write_json(drive.REFUSED_NOTE, {"resets_ms": 1, "kind": "five_hour"})
        drive.note_usage({"buttons": [BUTTON], "dock": []})
        self.assertEqual(drive.read_json(drive.REFUSED_NOTE)["kind"], "five_hour")


class Refused(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        drive.USAGE_NOTE, drive.REFUSED_NOTE = os.path.join(d, "usage.json"), os.path.join(d, "refused.json")
        self.path = os.path.join(tempfile.mkdtemp(), "t.jsonl")
        self.keep = {k: getattr(drive, k) for k in ("transcript", "time", "left")}
        drive.transcript = lambda rec: self.path

        class Clock:
            t = 0.0

            def monotonic(self):
                Clock.t += 0.6
                return Clock.t

            def sleep(self, s):
                pass

            def time(self):
                return 1797270000.0

            strptime = staticmethod(__import__("time").strptime)   # the transcript's stamps read as ever
        drive.time = Clock()
        drive.left = lambda: 100
        self.knows = os.environ.get("BINA_CLAUDE_DOOR_KNOWS")
        os.environ["BINA_CLAUDE_DOOR_KNOWS"] = "usage-limit"   # as the door that maps it to 402 calls the driver

    def tearDown(self):
        for k, v in self.keep.items():
            setattr(drive, k, v)
        if self.knows is None:
            os.environ.pop("BINA_CLAUDE_DOOR_KNOWS", None)
        else:
            os.environ["BINA_CLAUDE_DOOR_KNOWS"] = self.knows

    def test_a_door_that_does_not_know_the_code_gets_the_sends_answer_as_before(self):
        # the driver is live on save: behind a door not restarted since, «usage-limit» would be answered 502 — which the
        # group's relay sends again (the conductor 18:5xZ) — so that door is never given it, and nothing is waited for
        now = int(drive.time.time() * 1000)
        drive.write_usage({"read_ms": now, "week_pct": 40, "five_hour": {"pct": 100, "banner_seen": True, "read_ms": now}})
        self.write(self.refusal())
        os.environ.pop("BINA_CLAUDE_DOOR_KNOWS", None)
        t = drive.time.monotonic()
        self.assertIsNone(drive.limit_answer("local_s", {}, ms(MON)))
        self.assertLess(drive.time.monotonic() - t, 1.0, "not one look at the transcript")
        self.assertEqual(drive.read_json(drive.REFUSED_NOTE), {}, "and no refusal noted")

    def write(self, *records):
        with open(self.path, "w", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(r) + "\n")

    def refusal(self, resets_s=1797288600):
        return {"type": "assistant", "timestamp": "2026-12-14T17:50:05Z", "apiError": "usage_limit_reached",
                "apiErrorParams": {"rate_limit_info": {"resetsAt": resets_s, "rateLimitType": "five_hour"}},
                "message": {"content": [{"type": "text", "text": "You've hit your 5-hour limit · resets 7:10pm"}]}}

    def test_the_clis_refusal_record_is_read_with_its_reset(self):
        self.write({"type": "user", "timestamp": "2026-12-14T17:50:00Z", "message": {"content": "hi"}}, self.refusal())
        r = drive.refused_after(self.path, ms(dt.datetime(2026, 12, 14, 17, 50, tzinfo=UTC)))
        self.assertEqual([r["resets_ms"], r["kind"]], [1797288600000, "five_hour"])

    def test_an_ordinary_answer_is_no_refusal_and_ends_the_look(self):
        self.write({"type": "assistant", "timestamp": "2026-12-14T17:50:05Z", "message": {"content": [{"type": "text", "text": "hi"}]}})
        self.assertEqual(drive.refused_after(self.path, ms(MON)), {"normal": True})
        drive.write_usage({"week_pct": 99, "five_hour": {"pct": None, "banner_seen": False}})
        self.assertIsNone(drive.limit_answer("local_s", {}, ms(MON)), "near the limit, answered: no failure, no wait")

    def test_an_old_note_near_the_limit_says_nothing_of_now(self):
        drive.write_usage({"read_ms": 1, "week_pct": 99, "five_hour": {"pct": 95, "banner_seen": True, "read_ms": 1}})
        self.assertFalse(drive.near_limit())

    def test_the_previous_turns_last_answer_is_never_taken_for_this_sends(self):
        # the line sends the moment a turn ends: its last answer can be stamped within the window (round 2)
        self.write({"type": "assistant", "timestamp": "2026-12-14T17:50:00Z", "message": {"content": [{"type": "text", "text": "previous turn"}]}},
                   {"type": "user", "timestamp": "2026-12-14T17:50:01Z", "message": {"content": "hi"}}, self.refusal())
        r = drive.refused_after(self.path, ms(dt.datetime(2026, 12, 14, 17, 50, 1, tzinfo=UTC)), "hi")
        self.assertEqual(r["kind"], "five_hour", "the answer after ITS line: the refusal")

    def test_a_refusal_without_resets_at_takes_the_reset_its_words_say(self):
        rec = self.refusal()
        rec["apiErrorParams"] = {"rate_limit_info": {"rateLimitType": "five_hour"}}
        rec["message"]["content"][0]["text"] = "You've hit your 5-hour limit · resets 7:10pm (UTC)"
        self.write(rec)
        self.assertEqual(drive.refused_after(self.path, ms(MON))["resets_ms"], ms(dt.datetime(2026, 12, 14, 19, 10, tzinfo=UTC)))

    def test_the_words_reset_is_counted_from_the_refusal_never_from_the_day_it_is_read(self):
        # the test above went a day off the night the date rolled to 12-15: the drive took «7:10pm» after NOW
        rec = self.refusal()
        rec["timestamp"] = "2025-01-06T10:00:00Z"
        rec["apiErrorParams"] = {"rate_limit_info": {"rateLimitType": "five_hour"}}
        rec["message"]["content"][0]["text"] = "You've hit your 5-hour limit · resets 11:00am (UTC)"
        self.write(rec)
        self.assertEqual(drive.refused_after(self.path, ms(dt.datetime(2025, 1, 6, 10, 0, tzinfo=UTC)))["resets_ms"],
                         ms(dt.datetime(2025, 1, 6, 11, 0, tzinfo=UTC)))

    def test_far_from_the_limit_nothing_is_looked_for(self):
        drive.write_usage({"week_pct": 40, "five_hour": {"pct": None, "banner_seen": False}})
        self.write(self.refusal())
        self.assertIsNone(drive.limit_answer("local_s", {}, ms(MON)), "every other send pays nothing")

    def test_near_it_a_refused_send_answers_usage_limit_in_one_line_and_is_noted(self):
        now = int(drive.time.time() * 1000)       # a FRESH note: an old one says nothing of now (round 2)
        drive.write_usage({"read_ms": now, "week_pct": 40, "five_hour": {"pct": 90, "banner_seen": True, "read_ms": now}})
        self.write(self.refusal())
        buf = io.StringIO()
        with redirect_stdout(buf):
            drive.limit_answer("local_s", {}, ms(MON))
        j = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertEqual([j["ok"], j["code"], j["resets_ms"], j["id"]], [False, "usage-limit", 1797288600000, "local_s"])
        self.assertNotIn("\n", j["error"])
        self.assertEqual(drive.read_json(drive.REFUSED_NOTE)["resets_ms"], 1797288600000)


if __name__ == "__main__":
    unittest.main()
