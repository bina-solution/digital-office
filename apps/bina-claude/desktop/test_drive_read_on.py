#!/usr/bin/env python3
"""test_drive_read_on — a start the app HAS begun is read on for past the call's time, and one it has not is not (DGO-3982).

The HP, 2026-12-24: 8 starts ended «not-confirmed», 4 of them begun by then; one session was on the screen 12 s after its
sender had read that it failed. The start itself is test_drive_model's, on its clock: here only its end.

    python3 apps/bina-claude/desktop/test_drive_read_on.py
"""
import os
import sys
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_drive_model as M                      # noqa: E402 — its fakes of a start, and its clock

drive = M.drive


class Clock(M.Clock):
    """test_drive_model's, but one that goes on: a sleep takes its time."""
    now = 0.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        return self.now


BEGAN = "2026-12-24 21:27:10 [info] LocalSessions.start:\n"


class ReadOn(unittest.TestCase):
    def setUp(self):
        self.case = next(c for c in vars(M).values() if isinstance(c, type) and issubclass(c, unittest.TestCase)
                         and hasattr(c, "test_a_start_that_ends_not_confirmed_still_says_what_to_put_back"))()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.d = tempfile.mkdtemp()
        self.log = os.path.join(self.d, "main.log")
        Path(self.log).write_text("2026-12-24 21:00:00 [info] LocalSessions.start:\n")   # an earlier start: not this one's
        kept = {k: getattr(drive, k) for k in ("MAIN_LOG", "_sent_log", "_sent_at", "left", "said", "SENT", "note_sent")}
        self.addCleanup(lambda: [setattr(drive, k, v) for k, v in kept.items()])
        drive.MAIN_LOG, drive.SENT = self.log, os.path.join(self.d, "sent")
        drive.note_sent = lambda pos: setattr(drive, "_sent_log", pos)   # (test_drive_model takes the note itself out)
        self.reads = 0                             # one a second, on its clock
        self.shows = None                          # after how many reads the transcript shows the text
        drive.time = Clock()
        self.over = 0.0                            # the call's time is over by this much once «Send» is pressed
        drive.left = lambda: -drive.time.now

        def said(*a):
            self.reads += 1
            return self.shows is not None and self.reads >= self.shows
        drive.said = said
        press = drive.enter

        def enter(*a, **k):
            r = press(*a, **k)
            drive.time.now += self.over
            if self.begins:
                with open(self.log, "a") as f:
                    f.write(BEGAN)
            return r
        drive.enter = enter

    def start(self, begins, shows=None):
        self.begins, self.shows = begins, shows
        return self.case.start(None)

    def test_one_begun_is_read_on_for_and_told(self):
        j = self.start(True, shows=12)
        self.assertEqual([j["ok"], j["id"]], [True, M.SID])
        self.assertEqual(self.reads, 12)

    def test_one_begun_and_never_shown_ends_in_time(self):
        j = self.start(True)
        self.assertEqual([j["ok"], j["code"], j["began"]], [False, "not-confirmed", True])
        self.assertIn("no new session shows the text yet", j["error"])
        self.assertIn("conversation began since", j["error"])
        self.assertGreater(self.reads, 20)
        self.assertLessEqual(self.reads, drive.READ_ON_S + 1)

    def test_one_not_begun_ends_as_before(self):
        j = self.start(False, shows=1)
        self.assertEqual([j["code"], j["began"], self.reads], ["not-confirmed", False, 0])
        self.assertNotIn("began since", j["error"])

    def test_the_whole_call_ends_before_its_caller_kills_it(self):
        # «Send» may be pressed as late as 165 s into a call: the caller's 200 s are counted from its start (the reader)
        self.assertLessEqual(drive.DEADLINE + drive.READ_ON_S, 200 - 15)
        self.over = 20.0
        self.assertEqual([self.start(True)["code"], self.reads], ["not-confirmed", 15])

    def test_one_that_comes_later_than_that_ends_at_once(self):
        self.over = drive.READ_ON_S
        self.assertEqual([self.start(True, shows=1)["began"], self.reads], [True, 0])

    def test_the_accounts_limit_is_looked_for_in_that_time_too(self):
        seen, kept = [], {k: getattr(drive, k) for k in ("near_limit", "refused_after")}
        self.addCleanup(lambda: [setattr(drive, k, v) for k, v in kept.items()])
        os.environ["BINA_CLAUDE_DOOR_KNOWS"] = "usage-limit"
        self.addCleanup(os.environ.pop, "BINA_CLAUDE_DOOR_KNOWS")
        drive.near_limit = lambda: True
        drive.refused_after = lambda *a: seen.append(1) or {"normal": True}
        self.assertTrue(self.start(True, shows=3)["ok"])
        self.assertEqual(seen, [1])

    def test_the_press_notes_where_the_log_stood(self):
        real = SourceFileLoader("drive_ro", str(Path(__file__).with_name("drive"))).load_module()
        real.SENT, real.MAIN_LOG = drive.SENT, self.log
        self.assertFalse(real.has_begun(), "no press of this call's")
        real.note_sent(real.log_end())
        self.assertFalse(real.has_begun(), "the earlier start is not this one's")
        with open(self.log, "a") as f:
            f.write(BEGAN)
        self.assertTrue(real.has_begun())

    def test_a_log_not_read_says_nothing(self):
        for pos, path in ((None, self.log), (0, os.path.join(self.d, "none"))):
            drive._sent_log, drive.MAIN_LOG = pos, path
            self.assertFalse(drive.has_begun())
        drive._sent_log, drive.MAIN_LOG = 10 ** 9, self.log   # begun anew since: all of it is read
        self.assertTrue(drive.has_begun())


if __name__ == "__main__":
    unittest.main()
