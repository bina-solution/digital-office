#!/usr/bin/env python3
"""test_drive_hand — the hand let go once Return is pressed (DGO-3303).

The driver held its lock for the whole call, so every send waited for the one before to see its line in the transcript
(measured: 4 at once landed at 1.5 / 5.9 / 12.0 / 19.6 s). Now `hand_free` lets it go after Return: the owner's
clipboard goes back FIRST and is forgotten (a call that takes the hand next sets its own, and a later restore would
paste his clipboard into ITS message), then the lock, then one line for the door. `send` calls it after the key and
before the transcript is read. Checked with a real lock file and fake keys and clipboard.
    python3 apps/bina-claude/desktop/test_drive_hand.py
"""
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
ORIGINAL = {k: getattr(drive, k) for k in ("clip_get", "clip_set", "time", "records", "not_idle", "delivered_link",
                                             "not_shown", "fill", "ready_to_send", "enter", "said", "transcript",
                                             "status", "size")}


def restore():
    for k, v in ORIGINAL.items():
        setattr(drive, k, v)
    drive._hand = None
    drive._restore = None


class Clock:
    def sleep(self, s):
        pass

    def monotonic(self):
        return 0.0

    def time(self):
        return 1.0


class HandFree(unittest.TestCase):
    def setUp(self):
        self.events, self.clip = [], b"his clipboard"
        self.lock = os.path.join(tempfile.mkdtemp(), "lock")
        drive.clip_get = lambda: self.clip
        drive.clip_set = lambda b: (self.events.append(("clip_set", b)), setattr(self, "clip", b))
        drive.time = Clock()

    def tearDown(self):
        restore()

    def held_elsewhere(self):
        with open(self.lock, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return False
            except BlockingIOError:
                return True

    def test_his_clipboard_goes_back_before_the_lock_and_never_again(self):
        lk = open(self.lock, "w")
        fcntl.flock(lk, fcntl.LOCK_EX)
        drive._hand, drive._restore, self.clip = lk, b"his clipboard", b"the message"
        self.assertTrue(self.held_elsewhere())
        buf = io.StringIO()
        with redirect_stdout(buf):
            drive.hand_free()
            drive.hand_free()                     # once a call: the second does nothing
        self.assertEqual(self.events, [("clip_set", b"his clipboard")], "put back before the lock was let go")
        self.assertFalse(self.held_elsewhere(), "the lock is let go")
        self.assertIsNone(drive._restore, "forgotten: the call's last restore does nothing")
        self.assertEqual([json.loads(x) for x in buf.getvalue().splitlines()], [{"hand": "free"}], "one line for the door")
        self.clip = b"the NEXT call's message"
        drive.clipboard_again()                   # main's finally, after another call took the hand
        self.assertEqual(self.clip, b"the NEXT call's message", "its message is never replaced by his clipboard")
        lk.close()

    def test_a_call_that_holds_no_hand_says_nothing(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            drive.hand_free()
        self.assertEqual(buf.getvalue(), "")

    def test_send_lets_the_hand_go_after_the_key_and_before_it_reads_the_transcript(self):
        order = []
        drive.records = lambda: {"local_s": {"cliSessionId": "c"}}
        drive.not_idle = lambda *a, **k: None
        drive.delivered_link = lambda url, want=None: True
        drive.not_shown = lambda *a: None
        drive.fill = lambda *a: None
        drive.ready_to_send = lambda *a: None
        drive.enter = lambda sid=None: order.append("enter")
        drive.transcript = lambda rec: None
        drive.size = lambda p: 0
        drive.status = lambda sid: ("idle", None)
        drive.said = lambda *a: order.append("said") or True
        keep = drive.hand_free
        drive.hand_free = lambda: order.append("hand_free")
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                drive.send("local_s", "hello")
        finally:
            drive.hand_free = keep
        self.assertEqual(order[:3], ["enter", "hand_free", "said"])

    def test_send_says_it_fills_a_composer_before_its_link_is_handed(self):
        # late_page waits for a page the app shows late only in a call that fills a composer after its link (DGO-3982)
        fills = []
        drive._filling = False
        drive.records = lambda: {"local_s": {"cliSessionId": "c"}}
        drive.not_idle = lambda *a, **k: None
        drive.delivered_link = lambda url, want=None: fills.append(drive._filling) or True
        drive.not_shown = lambda *a: None
        drive.fill = lambda *a: None
        drive.ready_to_send = lambda *a: None
        drive.enter = lambda sid=None: None
        drive.transcript = lambda rec: None
        drive.size = lambda p: 0
        drive.status = lambda sid: ("idle", None)
        drive.said = lambda *a: True
        try:
            with redirect_stdout(io.StringIO()):
                drive.send("local_s", "hello")
        finally:
            drive._filling = False
        self.assertEqual(fills, [True])


class LeftLocked(unittest.TestCase):
    def tearDown(self):
        drive.LEFT = ORIGINAL_LEFT

    def test_the_record_is_changed_under_its_own_lock_file(self):
        drive.LEFT = os.path.join(tempfile.mkdtemp(), "left")
        drive.note_left("local_a", "one")
        drive.note_left("local_b", "two")
        drive.drop_left("local_a")
        self.assertEqual(drive.left_text("local_b"), "two")
        self.assertEqual(drive.left_text("local_a"), "")
        self.assertTrue(os.path.exists(drive.LEFT + ".lock"))


ORIGINAL_LEFT = drive.LEFT

if __name__ == "__main__":
    unittest.main()
