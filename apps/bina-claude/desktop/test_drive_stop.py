#!/usr/bin/env python3
"""test_drive_stop — a stop goes as soon as its page is seen, by name, and not after its link's whole window (DGO-3982).

The HP, 2026-12-19…27: every stop in the app's log was pressed 12 s after its link or later, its page up within the
second, and Claude worked on until then. The app, its log, its tree and its keys are stand-ins here; the press itself is
proven live.

    python3 apps/bina-claude/desktop/test_drive_stop.py
"""
import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
SOURCE = Path(__file__).with_name("drive").read_text(encoding="utf-8")
SID, OTHER = "local_aaaa", "local_bbbb"
UP = {"ok": True, "page_ok": True, "focused": True}
PAGE = {"ok": False, "why": "page", "page_ok": False, "focused": True}   # as the tree's log has it: ANOTHER page's box


def load():
    m = types.ModuleType("drive")                 # as the adapter runs it: compiled from its text, no file of its own
    exec(compile(SOURCE, "drive", "exec"), m.__dict__)
    return m


class Clock:
    """The driver's clock: a sleep passes at once and is counted."""

    def __init__(self, real):
        self.real, self.now = real, 1000.0

    def __getattr__(self, name):
        return getattr(self.real, name)

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.now += s


class AStop(unittest.TestCase):
    def setUp(self):
        self.d = d = load()
        d.time = self.clock = Clock(d.time)
        self.status, self.shown, self.said = "busy", OTHER, []
        self.links, self.asks, self.keys, self.old, self.noted, self.has = [], [], [], [], [], 140.0
        d.records = lambda: {SID: {"sessionId": SID}}
        d.status = lambda sid: (self.status, None)
        d.approval = lambda sid, now="", seen=None: None
        d.held_by_start = lambda: None
        d.busy_elsewhere = lambda sid: None
        d.not_in_front = lambda *a, **k: None
        d.transcript = lambda rec: None
        d.last_link = lambda page: self.noted.append(page) or (None, None)
        d.shown_session = lambda: self.shown
        d.left = lambda: self.has
        d.link = self.link
        d.tree = self.tree
        d.press = self.press
        d.delivered_link = self.delivered
        d._tree = None                            # main() turns it on

    def link(self, url):
        self.links.append(url)
        self.shown = SID

    def tree(self, op, **kw):
        self.asks.append((op, kw.get("page")))
        a = self.said.pop(0) if len(self.said) > 1 else self.said[0]
        return dict(a) if a else a

    def delivered(self, url):
        self.old.append((url, self.d._tree))
        self.clock.now += self.d.DROP_WINDOW
        self.shown = SID
        return True

    def press(self, *keys):
        self.keys.append((keys, self.clock.now - 1000.0))
        self.status = "idle"

    def stop(self, **kw):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.d.cancel(SID, **kw)
        return json.loads(buf.getvalue().strip().splitlines()[-1])

    def assert_old_way(self):
        self.assertEqual(self.old, [(f"claude://code/continue?session={SID}", False)], "the old way, whole, the tree off")
        self.assertEqual([k for k, _ in self.keys], [("Escape",)])

    def test_a_page_already_up_is_stopped_at_once_and_gets_no_link(self):
        self.shown, self.said = SID, [UP]
        self.assertEqual(self.stop(), {"ok": True, "id": SID, "cancelled": True})
        self.assertEqual((self.links, self.old), ([], []))
        self.assertEqual(self.asks, [("focus", SID)])
        self.assertEqual(self.keys, [(("Escape",), 0.0)])

    def test_another_page_up_gets_the_link_and_esc_goes_when_its_page_is_seen(self):
        self.said = [PAGE, PAGE, UP]
        self.assertEqual(self.stop(), {"ok": True, "id": SID, "cancelled": True})
        self.assertEqual(self.links, [f"claude://code/continue?session={SID}"])
        self.assertEqual((self.old, self.noted), ([], [SID]), "its link is noted, as every link")
        self.assertEqual(len(self.asks), 3, "another page's box, focused as it is, is not this one")
        self.assertLess(self.keys[0][1], 1.0)

    def test_a_page_the_log_does_not_name_is_not_enough(self):
        self.said = [UP]
        self.d.link = lambda url: self.links.append(url)      # the app has not followed it
        self.stop()
        self.assert_old_way()

    def test_a_box_that_does_not_take_the_keyboard_goes_the_old_way(self):
        self.shown, self.said = SID, [{**UP, "focused": False}]
        self.stop()
        self.assert_old_way()
        self.assertLessEqual(self.keys[0][1], self.d.STOP_SIGN_S + self.d.DROP_WINDOW + 1)

    def test_an_app_that_does_not_answer_is_asked_once(self):
        for why in ("busy", "read failed twice: atspi_error"):
            with self.subTest(why):
                self.setUp()
                self.shown, self.said = SID, [{"ok": False, "why": why}]
                self.stop()
                self.assertEqual(len(self.asks), 1)
                self.assert_old_way()

    def test_a_call_with_little_left_keeps_it_for_the_old_way(self):
        self.shown, self.said, self.has = SID, [UP], 60.0      # (main gives a call the app's hand with this much left)
        self.stop()
        self.assertEqual((self.asks, self.links), ([], []))
        self.assert_old_way()

    def test_no_tree_here_is_the_old_way_with_one_link_of_its_own(self):
        self.d._tree = False
        self.d.tree = lambda *a, **k: self.fail("no tree is asked")
        self.stop()
        self.assertEqual(self.links, [])
        self.assert_old_way()

    def test_a_tree_that_goes_is_the_old_way(self):
        self.shown, self.said = SID, [None]
        self.stop()
        self.assert_old_way()

    def test_a_question_goes_the_old_way(self):
        self.status = "waiting"
        self.d.tree = lambda *a, **k: self.fail("a page with a question may have no box")
        self.stop(only_question=True)
        self.assert_old_way()

    def test_a_turn_that_ended_meanwhile_gets_no_key(self):
        self.shown = SID

        def tree(op, **kw):
            self.status = "idle"
            return dict(UP)
        self.d.tree = tree
        j = self.stop()
        self.assertEqual((j["ok"], j["cancelled"]), (True, False))
        self.assertEqual(self.keys, [])

    def test_an_approval_that_came_meanwhile_gets_no_key(self):
        self.shown, self.said = SID, [UP]
        self.d.approval = lambda sid, now="", seen=None: self.d.out(False, code="waiting", id=sid) if self.asks else None
        self.assertEqual(self.stop()["code"], "waiting")
        self.assertEqual(self.keys, [])

    def test_the_tree_is_off_again_after_it(self):
        self.shown, self.said = SID, [UP]
        self.stop()
        self.assertIs(self.d._tree, False)

    def test_the_verb_turns_the_tree_on(self):
        seen = []
        self.d.chooser_over = lambda: None
        self.d.LOCK = str(HOME / "lock")
        self.d.clipboard_again = lambda: None
        self.d._tree = False
        self.d.cancel = lambda sid, only_question=False: seen.append((sid, only_question, self.d._tree)) or 0
        self.d.main(["cancel", SID])
        self.assertEqual(seen, [(SID, False, None)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
