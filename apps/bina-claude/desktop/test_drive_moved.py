#!/usr/bin/env python3
"""test_drive_moved — «another page is up» is the owner's work only when somebody went there (DGO-3982).

    python3 apps/bina-claude/desktop/test_drive_moved.py
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("drive_mv", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive_mv", _l))
_l.exec_module(drive)
KEPT = {k: getattr(drive, k) for k in ("MAIN_LOG", "tree", "left", "_filling", "_linked", "time", "LINKED", "RECORDS")}


class Clock:
    def __init__(self, tick):
        self.tick = tick

    def sleep(self, s):
        self.tick()

    def __getattr__(self, k):
        return getattr(KEPT["time"], k)


class Moved(unittest.TestCase):
    def setUp(self):
        drive.MAIN_LOG = os.path.join(tempfile.mkdtemp(), "main.log")
        self.shows("null")
        drive._linked = ("local_a", drive.log_end(), None, False, None)

    def tearDown(self):
        for k, v in KEPT.items():
            setattr(drive, k, v)

    def shows(self, *ids):
        with open(drive.MAIN_LOG, "a", encoding="utf-8") as f:
            for i in ids:
                f.write(f"2026-12-24 13:05:00 [info] [CCD] LocalSessions.setFocusedSession: sessionId={i}\n")

    def refused(self):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            got = drive.not_shown("local_a", "sent")
        return json.loads(said.getvalue())["code"] if got is not None else None

    def test_a_page_not_shown_yet_is_nobodys_work(self):
        self.assertEqual(self.refused(), "locked")
        self.shows("null")
        self.assertEqual(self.refused(), "locked", "the New page alone is a step on the app's own way")

    def test_somebody_went_to_another_session(self):
        self.shows("local_b")
        self.assertEqual(self.refused(), "not-focused")

    def test_the_drivers_own_link_before_come_up_late_is_nobody(self):
        drive._linked = ("local_a", drive.log_end(), "local_b", False, None)
        self.shows("local_b")
        self.assertEqual(self.refused(), "locked")
        self.shows("local_c")
        self.assertEqual(self.refused(), "not-focused")

    def test_the_link_before_is_noted_and_grows_old(self):
        drive.LINKED = os.path.join(tempfile.mkdtemp(), "link")
        self.assertEqual(drive.last_link("local_a"), (None, None))
        self.assertEqual(drive.last_link("local_b"), ("local_a", None))
        self.assertEqual(os.stat(drive.LINKED).st_mode & 0o777, 0o600)
        for _ in range(2):                        # the same page again: still the one before it
            self.assertEqual(drive.last_link("local_b"), ("local_a", None))
        now = KEPT["time"].time()
        for age, new in ((drive.LINK_LATE_S + 1, now - 700), (drive.LINK_LATE_S + 1, None)):
            with open(drive.LINKED, "w") as f:
                json.dump({"at": now - age, "page": "local_b", "new": new or now - drive.NEW_LATE_S - 1}, f)
            self.assertEqual(drive.last_link("local_c"), (None, new))

    def test_a_start_is_noted_by_its_press_alone_until_it_can_no_longer_come_up(self):
        drive.LINKED = os.path.join(tempfile.mkdtemp(), "link")
        drive.last_link("null")
        self.assertEqual(drive.last_link("local_a"), ("null", None), "the New page opened is no start sent")
        drive._sent_at = KEPT["time"].time() - 5
        drive.start_sent()
        self.assertEqual(drive.last_link("local_b"), ("local_a", drive._sent_at))
        self.assertEqual(drive.last_link("local_c"), ("local_b", drive._sent_at), "the links after it keep it")

    def test_what_a_link_leaves_for_the_question(self):
        kept = {k: getattr(drive, k) for k in ("link", "tree_ready", "held_by_start", "SENT", "start_pending")}
        try:
            d = tempfile.mkdtemp()
            drive.LINKED, drive.SENT = os.path.join(d, "link"), os.path.join(d, "sent")
            drive.link, drive.tree_ready, drive.left = (lambda url: None), (lambda *a: True), (lambda: 90.0)
            drive.held_by_start = drive.start_pending = lambda *a: None
            at = drive.log_end()
            drive.delivered_link("claude://code/continue?session=local_a")
            self.assertEqual(drive._linked, ("local_a", at, None, False, None))
            self.shows("local_a")
            drive.delivered_link("claude://code/continue?session=local_a")
            self.assertEqual([drive._linked[2], drive._linked[3]], [None, True], "it was up already")
        finally:
            for k, v in kept.items():
                setattr(drive, k, v)

    def test_the_drivers_own_start_shown_as_it_began_is_nobody(self):
        d = tempfile.mkdtemp()
        drive.RECORDS = os.path.join(d, "local_*.json")
        for name, born in (("local_new", 2000), ("local_old", 500)):
            with open(os.path.join(d, name + ".json"), "w") as f:
                json.dump({"createdAt": born * 1000}, f)
        drive._linked = ("local_a", drive.log_end(), None, False, 1000.0)
        self.shows("null", "local_new")
        self.assertEqual(self.refused(), "locked")
        self.shows("local_old")
        self.assertEqual(self.refused(), "not-focused", "a session that was there before it: somebody went to it")
        drive._linked = ("local_a", 0, None, False, None)
        self.assertEqual(self.refused(), "not-focused", "no start of the driver's: nothing to come up")

    def test_a_page_that_was_up_as_its_link_was_handed_was_left_by_somebody(self):
        drive._linked = ("local_a", drive.log_end(), None, True, None)
        self.shows("null")
        self.assertEqual(self.refused(), "not-focused")

    def test_somebody_went_elsewhere_and_the_wait_ends(self):
        asked = []
        drive._linked = ("local_a", drive.log_end(), None, False, None)
        self.shows("local_b")
        self.wait(lambda *a, **k: asked.append(1) or {"ok": False, "why": "read failed twice"})
        self.assertEqual(len(asked), 1)

    def test_its_page_shown_and_left_again(self):
        self.shows("local_a", "null")
        self.assertEqual(self.refused(), "not-focused")

    def test_no_link_was_followed_or_another_pages(self):
        for linked in (None, ("local_z", 0, None, False, None)):
            drive._linked = linked
            self.assertEqual(self.refused(), "not-focused")

    def test_its_page_up_nothing_is_refused(self):
        self.shows("null", "local_a")
        self.assertIsNone(self.refused())

    def wait(self, tree, tick=lambda: None):
        drive._filling, drive.tree = True, tree
        left = iter(range(150, 70, -5))
        drive.left = lambda: next(left)
        drive.time = Clock(tick)
        return drive.late_page("local_a", drive.log_end())

    def test_a_stalled_tree_does_not_end_the_wait_the_log_does(self):
        asked = []

        def tick():
            if len(asked) == 3:
                self.shows("null", "local_a")
        self.assertTrue(self.wait(lambda *a, **k: asked.append(1) or {"ok": False, "why": "read failed twice"}, tick))
        self.assertEqual(len(asked), 4)

    def test_the_wait_leaves_the_call_its_time(self):
        self.assertTrue(self.wait(lambda *a, **k: {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}))
        self.assertLessEqual(drive.left(), drive.LINK_KEEPS)


if __name__ == "__main__":
    unittest.main()
