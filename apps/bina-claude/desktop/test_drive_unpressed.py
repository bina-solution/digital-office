#!/usr/bin/env python3
"""test_drive_unpressed — «Send» not pressed in a going session: this call's own text is taken back, and may go again.

    python3 apps/bina-claude/desktop/test_drive_unpressed.py

Left in the box, it was answered «left-in-composer», which the adapter's line never sends again: the message was lost to
its session (DGO-3982). Its person's words, and a box nobody can read, are never touched.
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

os.environ["HOME"] = tempfile.mkdtemp()
_l = importlib.machinery.SourceFileLoader("drive_up", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive_up", _l))
_l.exec_module(drive)
WHY = "«Send» could not be pressed by name (late); nothing was sent — try again"


class Unpressed(unittest.TestCase):
    def setUp(self):
        self.kept = dict(vars(drive))
        self.box, self.keys, self.dropped, self.confirmed = "hello", [], [], []
        self.unread, self.behind, self.length, self.said, self.now = False, (), 10, False, drive.started
        drive.said = lambda path, text, since: self.said
        drive.records = lambda: {"local_a": {"sessionId": "local_a"}}
        drive.not_idle = drive.not_shown = drive.popout_of = lambda *a, **k: None
        drive.delivered_link, drive.ready_to_send = (lambda url: True), (lambda *a, **k: None)
        drive.transcript, drive.size = (lambda rec: "t"), lambda p: self.length
        drive.drop_left, drive.earlier_gone, drive.hand_free = self.dropped.append, (lambda sid: None), (lambda: None)
        drive.enter = lambda sid=None: WHY
        drive.confirm = lambda *a: self.confirmed.append(a) or drive.out(True, id="local_a")
        drive.time = type("T", (), {"sleep": staticmethod(self.sleep), "monotonic": staticmethod(lambda: self.now),
                                    "time": staticmethod(lambda: 0.0)})
        drive.click_composer = lambda: self.fail("nothing is clicked")
        drive.read_back = lambda *a, **k: self.fail("nothing is selected to be read")

        def tree(op, **kw):
            if self.unread:
                return {"ok": False, "why": "read failed twice: a read of the app was not answered"}
            if op == "focus":
                return {"ok": True, "focused": True, "text": self.box}
            return {"ok": self.box == kw["text"]}
        drive.tree = tree

        def press(*keys, settle=0):
            if keys[0] in self.behind:
                raise drive.PageBehind("behind")
            self.keys += keys
            drive._selected = keys == ("ctrl+a",)
            if keys == ("BackSpace",):
                self.box = ""
        drive.press = press

        def fill(text, prefilled, sid):
            drive.typed = True
        drive.fill = fill

    def tearDown(self):
        vars(drive).update(self.kept)

    def sleep(self, s):
        self.now += s

    def send(self, **meta):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            drive.send("local_a", "hello", meta)
        return json.loads(said.getvalue().strip().splitlines()[-1])

    def test_taken_back_it_is_not_sent_and_may_go_again(self):
        j = self.send()
        self.assertEqual([j["code"], j.get("left")], ["not-sent", None], "«left» is what the line never sends again")
        self.assertEqual([self.box, self.dropped, self.confirmed], ["", ["local_a"], []])

    def test_a_box_its_person_wrote_in_is_never_selected_or_touched(self):
        self.box = "hello and his own words"
        j = self.send()
        self.assertEqual([j["code"], j["left"], self.keys, self.dropped], ["not-focused", True, [], []])

    def test_a_box_nobody_can_read_is_not_touched(self):
        self.unread = True
        j = self.send()
        self.assertEqual([j["code"], j["left"], self.keys], ["not-focused", True, []])

    def test_a_key_refused_midway_leaves_nothing_selected(self):
        self.behind = ("BackSpace",)
        j = self.send()
        self.assertEqual([j["code"], j["left"], self.keys, self.box], ["not-focused", True, ["ctrl+a", "End"], "hello"])

    def test_a_box_emptied_by_its_persons_own_send_is_not_sent_again(self):
        keep = drive.press

        def press(*keys, settle=0):
            self.length = 20                      # the app's record grew: he pressed «Send» himself
            keep(*keys, settle=settle)
        drive.press = press
        self.assertTrue(self.send()["ok"])
        self.assertEqual(len(self.confirmed), 1)

    def test_a_session_in_its_turn_writes_by_itself_and_only_the_text_tells(self):
        keep = drive.press

        def press(*keys, settle=0):
            self.length += 10
            keep(*keys, settle=settle)
        drive.press = press
        self.assertEqual([self.send(steer=True)["code"], self.box, self.confirmed], ["not-sent", "", []])
        self.box, self.said = "hello", True
        self.assertTrue(self.send(steer=True)["ok"], "its person sent it: the session holds the text")

    def test_with_no_time_left_nothing_more_is_begun(self):
        drive.enter = lambda sid=None: setattr(self, "now", drive.started + drive.DEADLINE) or WHY
        self.assertEqual([self.send()["code"], self.keys], ["not-focused", []])


if __name__ == "__main__":
    unittest.main()
