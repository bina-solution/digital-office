#!/usr/bin/env python3
"""test_drive_sent — no link replaces the New page while a start sent there has not begun in the app (DGO-3982).

    python3 apps/bina-claude/desktop/test_drive_sent.py
"""
import contextlib
import importlib.machinery
import importlib.util
import inspect
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("drive_st", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive_st", _l))
_l.exec_module(drive)
KEPT = {k: getattr(drive, k) for k in ("SENT", "MAIN_LOG", "LINKED", "left", "link", "tree", "tree_ready", "START_WAIT_S")}


def line(words, ago=0.0):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - ago)) + f" [info] {words}\n"


class Sent(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        drive.SENT, drive.MAIN_LOG = os.path.join(d, "sent"), os.path.join(d, "main.log")
        drive.LINKED = os.path.join(d, "link")
        self.log(line("LocalSessions.start: an earlier one", ago=60))
        self.links, self.clock = [], [0.0]
        drive.link = self.links.append
        drive.tree = lambda *a, **k: None
        drive.tree_ready = lambda *a: True
        drive.left = lambda: 90.0

    def tearDown(self):
        for k, v in KEPT.items():
            setattr(drive, k, v)

    def log(self, words):
        with open(drive.MAIN_LOG, "a", encoding="utf-8") as f:
            f.write(words)

    def follow(self, url="claude://code/new?q=x"):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            try:
                return drive.delivered_link(url)
            except SystemExit:
                return json.loads(said.getvalue().strip().splitlines()[-1])

    def test_nothing_was_sent_nothing_is_held(self):
        self.assertIsNone(drive.start_pending())
        self.assertIs(self.follow(), True)

    def test_a_start_not_begun_holds_every_link(self):
        drive.note_sent(drive.log_end())
        for url in ("claude://code/new?q=x", "claude://code/continue?session=local_x"):
            j = self.follow(url)
            self.assertEqual([j["ok"], j["code"]], [False, "locked"])
        self.assertEqual(self.links, [], "the page of the start sent is never replaced")

    def test_a_stop_goes_on_after_the_short_wait(self):
        source = inspect.getsource(drive.cancel)
        self.assertLess(source.index("if held_by_start():"), source.index("delivered_link("))
        drive.note_sent(drive.log_end())
        self.assertTrue(drive.held_by_start())
        drive.unsent()                            # (as cancel does)
        self.assertIs(self.follow("claude://code/continue?session=local_x"), True)

    def test_the_page_of_a_sent_start_is_not_put_back_to_another_model(self):
        drive.note_sent(drive.log_end())
        asked = []
        drive.tree = lambda *a, **k: asked.append(a)
        self.assertFalse(drive.restore_model("Haiku 5.5")["ok"])
        self.assertEqual(asked, [])

    def test_the_wait_is_short_the_hand_is_held(self):
        drive.note_sent(drive.log_end())
        drive.left, drive.START_WAIT_S = lambda: 149.0, 0.2
        t = time.monotonic()
        self.assertEqual(self.follow()["code"], "locked")
        self.assertLess(time.monotonic() - t, 5)

    def test_nothing_pressed_the_note_is_taken_back(self):
        drive.note_sent(drive.log_end())
        drive.unsent()
        drive.unsent()
        self.assertIsNone(drive.start_pending())

    def test_begun_and_its_message_said_the_link_goes(self):
        drive.note_sent(drive.log_end())
        self.log(line("LocalSessions.start:") + line("Sending message to session x"))
        self.assertIs(self.follow(), True)
        self.assertFalse(os.path.exists(drive.SENT))

    def test_begun_a_moment_ago_its_message_is_waited_for_a_little(self):
        drive.note_sent(drive.log_end())
        self.log(line("LocalSessions.start:"))
        self.assertIsNotNone(drive.start_pending())
        drive.note_sent(drive.log_end())
        self.log(line("LocalSessions.start:", ago=drive.START_SETTLE_S + 2))
        self.assertIsNone(drive.start_pending(), "not every start writes that line")

    def test_a_start_begun_while_the_call_waits_lets_it_go_on(self):
        drive.note_sent(drive.log_end())
        times = iter([140.0, 139.0])

        def left():
            t = next(times, 138.0)
            if t == 138.0 and not self.clock[0]:
                self.clock[0] = 1.0
                self.log(line("LocalSessions.start:") + line("Sending message to session x"))
            return t
        drive.left = left
        self.assertIs(self.follow(), True)

    def test_it_is_not_held_for_ever(self):
        drive.note_sent(drive.log_end())
        j = json.load(open(drive.SENT, encoding="utf-8"))
        json.dump({**j, "at": time.time() - drive.START_HOLD_S - 1}, open(drive.SENT, "w", encoding="utf-8"))
        self.assertIsNone(drive.start_pending())

    def test_a_log_begun_anew_and_a_spoiled_note(self):
        drive.note_sent(10 ** 9)
        self.log(line("LocalSessions.start:", ago=60))
        self.assertIsNone(drive.start_pending(), "the whole new log is read: a start stands in it")
        with open(drive.SENT, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNone(drive.start_pending())

    def test_the_note_holds_no_word_of_the_message(self):
        drive.note_sent(7)
        self.assertEqual(sorted(json.load(open(drive.SENT, encoding="utf-8"))), ["at", "log"])
        self.assertEqual(os.stat(drive.SENT).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
