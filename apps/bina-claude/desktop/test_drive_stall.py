#!/usr/bin/env python3
"""test_drive_stall — an app that stalls is given the time its call has, not a fixed few seconds (DGO-3982).

The HP, 2026-12-22, the second starts of two of the owner's messages, each with about 100 s of its call unused:
  · 19:55:45Z, msg 7269: «the composer the link filled did not give the text back — the copy gave nothing back», 7 s
    after the New page stood, while the app's main process stalled about a second in every second (its own log);
  · 20:07:03Z, msg 7276: «the driver failed (Covered('the screen could not be read: the tree stopped answering —
    nothing clicked'))»: one silent answer turned the tree off for the rest of the call, and the click after it was
    refused.
Checked against a fake tree on a fake clock: what is asked, how often, and what the call keeps.

    python3 apps/bina-claude/desktop/test_drive_stall.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
os.environ.pop("DISPLAY", None)     # no app of the machine this runs on is looked at or pressed (find_page_stat, in_front)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
_tl = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))   # its waits
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _tl))
_tl.exec_module(tree_mod)

TEXT = "בדיקה של הנתב (DGO-3982). ענה במילה אחת בלבד: עובד."
KEPT = ("tree", "time", "started", "press", "clip_get", "clip_set", "click_composer", "resting_text", "marker_only",
        "_tree", "_tree_answered", "_tree_silent", "_filling", "_link_read", "_frame", "typed")
ORIGINAL = {k: getattr(drive, k) for k in KEPT if hasattr(drive, k)}
REFUSAL = 84    # a refusal's own steps when every question waits its whole wait; they read no clock (test_drive_model)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(0.0, s)


class Stalled(unittest.TestCase):
    """A call that began at the clock's 1000.0, with a tree whose every `wait` and `overlay` is scripted."""

    def setUp(self):
        self.clock = drive.time = Clock()
        drive.started = self.clock.now
        self.asked, self.keys = [], []
        drive.press = lambda *k, **kw: self.keys.extend(k)
        drive._tree_answered, drive._filling, drive._link_read, drive._frame = True, True, False, None
        drive._tree_silent = False

    def tearDown(self):
        for k, v in ORIGINAL.items():
            setattr(drive, k, v)

    def since(self):
        return self.clock.now - 1000.0

    def spend(self, s):
        self.clock.now += s


class LinkText(Stalled):
    """The text a link put in the box is waited for while the tree says the app is not there yet (msg 7269)."""

    def setUp(self):
        super().setUp()
        self.there_at = None            # when the box holds the text and shows Send; None: never
        self.until = {"ok": False, "why": "not yet", "page_ok": True, "text": "", "send": False}
        self.busy_until = 0.0           # the server answers «busy» (its client waited 16 s) until then
        drive.tree = self.tree

    def tree(self, op, **kw):
        self.asked.append((op, kw.get("timeout")))
        if self.since() < self.busy_until:
            self.spend(16.0)            # its own patience (4 s) and a read's grace (12 s): what tree.ask waits
            return {"ok": False, "why": "busy"}
        if self.until is None:
            return None
        if self.there_at is not None and self.since() + kw.get("timeout", 0) >= self.there_at:
            self.spend(max(0.0, self.there_at - self.since()))
            return {"ok": True, "page_ok": True, "text": kw.get("text"), "send": True}
        self.spend(kw.get("timeout", 0) if self.until.get("why") == "not yet" else 0)
        return dict(self.until)

    def waits(self):
        return len([a for a in self.asked if a[0] == "wait"])

    def test_a_box_still_empty_20_and_45_seconds_after_its_page_is_waited_for_and_nothing_is_pressed(self):
        for late in (20, 45):
            with self.subTest(late=late):
                self.setUp()
                self.there_at = late
                self.assertIsNone(drive.tree_fill(TEXT, True, None), "the text is there: the start goes on")
                self.assertGreaterEqual(self.since(), late)
                self.assertLess(self.since(), late + 1.0, "…and no longer than the app took")
                self.assertGreater(self.waits(), 1)
                self.assertEqual(self.keys, [], "a wait presses nothing")
                self.assertTrue(drive.typed)

    def test_the_text_there_and_no_send_yet_is_waited_for_too(self):
        self.until["text"], self.there_at = TEXT, 11
        self.assertIsNone(drive.tree_fill(TEXT, True, None))
        self.assertGreater(self.waits(), 1)

    def test_the_text_there_and_never_a_send_is_looked_at_a_few_times_and_no_longer(self):
        # the reader: a screen whose button the tree does not know as «Send» would hold every start for its call's time
        self.until["text"] = TEXT
        self.assertIs(drive.tree_fill(TEXT, True, None), False, "fill's own way reads it back by the clipboard")
        self.assertEqual(self.waits(), 4, "the first look and three more")
        self.assertLess(self.since(), 25)

    def test_a_server_too_busy_to_answer_is_asked_again(self):
        self.busy_until, self.there_at = 30.0, 0
        self.assertIsNone(drive.tree_fill(TEXT, True, None))
        self.assertEqual(self.waits(), 3, "busy at 0 s and at 16 s; answered at 32 s")

    def test_a_box_that_holds_other_text_is_not_waited_on(self):
        # a link fills only an EMPTY box: fill's own way takes the driver's own resting text back (DGO-3711)
        self.until["text"] = "a draft"
        self.assertIs(drive.tree_fill(TEXT, True, None), False, "fill's own way decides, as before")
        self.assertEqual(self.waits(), 1)
        self.assertAlmostEqual(self.since(), drive.COPY_PATIENCE, delta=0.5)

    def test_another_page_no_composer_and_no_tree_are_not_waited_on(self):
        for until, said in (({"ok": False, "why": "page"}, "another page"), ({"ok": False, "why": "no composer"}, False),
                            ({"ok": False, "why": "window"}, False), (None, False)):
            with self.subTest(until=until):
                self.setUp()
                self.until = until
                got = drive.tree_fill(TEXT, True, None)
                self.assertEqual(self.waits(), 1)
                (self.assertIn(said, got) if said else self.assertIs(got, False))

    def test_a_text_that_never_comes_is_waited_for_only_while_the_ask_itself_leaves_what_the_call_keeps(self):
        for busy in (False, True):
            with self.subTest(busy=busy):
                self.setUp()
                self.busy_until = 999.0 if busy else 0.0
                self.assertIs(drive.tree_fill(TEXT, True, None), False)
                self.assertGreater(self.waits(), 3)
                self.assertGreaterEqual(drive.left(), drive.FILL_KEEPS, "what the last ask left behind it")
                self.assertLess(drive.left(), drive.FILL_KEEPS + drive.FILL_ASK_S + 0.5, "…and no time given away")

    def test_a_call_with_little_time_left_asks_once_as_before(self):
        drive.started = self.clock.now - (drive.DEADLINE - 85)      # 85 s of the call left
        self.assertIs(drive.tree_fill(TEXT, True, None), False)
        self.assertEqual(self.waits(), 1)

    def test_what_the_wait_keeps_covers_fills_own_way_and_its_refusal_inside_the_adapters_time(self):
        grace = tree_mod.READ_GRACE
        self.assertEqual(drive.FILL_ASK_S, drive.COPY_PATIENCE + grace, "a wait's own patience and a read's grace")
        # the worst last ask: its server ended meanwhile and is started first (the reader) — out of what the wait keeps
        kept = drive.FILL_KEEPS - tree_mod.START_WAIT
        own_way = drive.COPY_PATIENCE / 2 + (6 + grace) + drive.COPY_PATIENCE / 2    # a copy, the click's read, a copy
        take_back = drive.FOCUS_ASK_S + (6 + grace)     # a refusal at the fill: no model to put back yet, the text taken out
        ends = drive.DEADLINE - kept + own_way + take_back
        self.assertEqual(ends, 164)
        self.assertLessEqual(ends + 15, 200, "the adapter ends a call at 200 s (server.mjs `kill`): 15 s of margin")

    def test_the_refusal_names_what_the_tree_read_and_never_the_words(self):
        clip = [b"his clipboard"]
        drive.clip_get = lambda: clip[0]
        drive.clip_set = lambda b: clip.__setitem__(0, b)
        drive.click_composer = lambda: None
        drive.resting_text = lambda sid: ""
        drive.marker_only = lambda sid: None
        drive.started = self.clock.now - 60            # the wait is given 14 s; then fill's own way, which gets nothing
        why = drive.fill(TEXT, True)
        self.assertIn("did not give the text back — the copy gave nothing back", why)
        self.assertIn("the tree read the box on its page: 0 characters, «Send» not shown", why)
        self.until["text"] = "a draft of the owner's"
        self.setUp_again()
        why = drive.fill(TEXT, True)
        self.assertIn("22 characters", why)
        self.assertNotIn("draft", why)
        self.until = {"ok": False, "why": "no composer"}
        self.setUp_again()
        self.assertIn("the tree could not read the box (no composer)", drive.fill(TEXT, True))
        self.until = None
        self.setUp_again()
        self.assertIn("the tree was not here to read the box", drive.fill(TEXT, True))
        self.assertEqual(clip[0], b"his clipboard", "the clipboard is put back")

    def setUp_again(self):
        drive._link_read, drive.typed = False, False
        drive.started = self.clock.now - 60


class FakeTree:
    """desktop/tree's client: `ask` gives the scripted answers in turn (the last one for good)."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), 0

    def ask(self, op, **kw):
        self.asked += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


OK, STATE = {"ok": True}, {"ok": True, "page_ok": True}


class TreeBack(Stalled):
    """A tree that answered in this call and is silent ONCE is asked again at the next question (msg 7276)."""

    def setUp(self):
        super().setUp()
        drive._tree_answered = False

    def test_silent_once_after_it_answered_it_is_asked_again_and_answers(self):
        for silent in (None, {"ok": False, "why": "bus"}, {"ok": False, "why": "app"}):
            with self.subTest(silent=silent):
                self.setUp()
                t = drive._tree = FakeTree(OK, silent, STATE)
                self.assertEqual(drive.tree("overlay"), OK)
                self.assertIsNone(drive.tree("state"), "this question got no answer")
                self.assertEqual(drive.tree("state"), STATE, "…and the next one is ASKED")
                self.assertEqual(t.asked, 3)

    def test_a_tree_that_never_answered_in_this_call_is_off_for_the_rest_of_it(self):
        # a guard of what stays: an office whose app has no tree goes the old way, and is not asked at every step
        for silent in (None, {"ok": False, "why": "bus"}, {"ok": False, "why": "app"}):
            with self.subTest(silent=silent):
                self.setUp()
                t = drive._tree = FakeTree(silent, STATE)
                self.assertIsNone(drive.tree("state"))
                self.assertIsNone(drive.tree("state"))
                self.assertEqual(t.asked, 1)
                self.assertIs(drive._tree, False)

    def test_late_in_the_call_a_tree_gone_silent_is_off_as_before(self):
        # a refusal's own steps read no clock: below TREE_BACK_S none of them is spent on a server that may be started
        t = drive._tree = FakeTree(OK, None, STATE)
        drive.tree("overlay")
        drive.started = self.clock.now - (drive.DEADLINE - 59)      # 59 s of the call left
        self.assertIsNone(drive.tree("state"))
        self.assertIsNone(drive.tree("state"))
        self.assertEqual(t.asked, 2)

    def test_just_above_that_it_is_still_asked_again(self):
        t = drive._tree = FakeTree(OK, None, STATE)
        drive.tree("overlay")
        drive.started = self.clock.now - (drive.DEADLINE - 61)      # 61 s left: a minute of the call is the line
        self.assertIsNone(drive.tree("state"))
        self.assertEqual(drive.tree("state"), STATE)
        self.assertEqual(t.asked, 3)

    def test_a_tree_known_silent_is_not_asked_once_the_call_is_late(self):
        # the reader: the clock is read BEFORE a question to a tree that gave no answer to the last one — never after
        # an ask that may cost a server's whole start
        t = drive._tree = FakeTree(OK, None, STATE)
        drive.tree("overlay")
        self.assertIsNone(drive.tree("state"), "silent with the call ahead of it: still on")
        self.assertIsNot(drive._tree, False)
        drive.started = self.clock.now - (drive.DEADLINE - 59)      # …and its next question comes with 59 s left
        self.assertIsNone(drive.tree("state"))
        self.assertEqual(t.asked, 2, "not asked")
        self.assertIs(drive._tree, False)

    def test_a_tree_that_answered_again_is_asked_late_as_any_tree(self):
        t = drive._tree = FakeTree(OK, None, STATE)
        drive.tree("overlay")
        drive.tree("state")
        self.assertEqual(drive.tree("state"), STATE, "it is back")
        drive.started = self.clock.now - (drive.DEADLINE - 20)
        self.assertEqual(drive.tree("state"), STATE)
        self.assertEqual(t.asked, 4)

    def test_what_a_tree_asked_again_may_cost_stays_inside_the_calls_time(self):
        # the last question asked of a silent tree starts just above TREE_BACK_S and may cost a server's whole start
        # (tree.START_WAIT): it ends inside the call's own time, and a refusal's steps after it find the tree off
        self.assertGreaterEqual(drive.TREE_BACK_S, 2 * tree_mod.START_WAIT)
        self.assertLessEqual(drive.DEADLINE - drive.TREE_BACK_S + tree_mod.START_WAIT + 15, 200)


UNREAD = {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}
CLEAR = {"ok": True, "menu": 0, "dialog": []}


class ScreenReadAgain(Stalled):
    """A screen that could not be read is read again before a click is refused, in a call that fills (msg 7276)."""

    def script(self, *answers, costs=0.0):
        said = list(answers)

        def tree(op, **kw):
            self.asked.append(op)
            self.spend(costs)
            return said.pop(0) if len(said) > 1 else said[0]
        drive.tree = tree
        drive._tree = object()          # the client is loaded and on: a silence is asked about again

    def test_a_screen_unread_once_is_read_again_and_the_click_may_go(self):
        for first in (UNREAD, {"ok": False, "why": "busy"}, None):
            with self.subTest(first=first):
                self.setUp()
                self.script(first, CLEAR)
                self.assertIsNone(drive.covered_by())
                self.assertEqual(self.asked, ["overlay", "overlay"])

    def test_a_screen_unread_every_time_refuses_after_its_asks(self):
        self.script(UNREAD)
        self.assertIn("the screen could not be read (Error: atspi_error", drive.covered_by())
        self.assertEqual(len(self.asked), 1 + drive.COVER_ASKS)
        self.setUp()
        self.script(None)
        self.assertIn("the tree stopped answering", drive.covered_by())
        self.assertEqual(len(self.asked), 1 + drive.COVER_ASKS)

    def test_it_is_read_again_only_while_the_ask_itself_leaves_what_the_call_keeps(self):
        self.script({"ok": False, "why": "busy"}, costs=18.0)      # each read: its 6 s and a read's grace
        self.assertIn("could not be read (busy)", drive.covered_by())
        self.assertGreater(len(self.asked), 1)
        self.assertLess(len(self.asked), 1 + drive.COVER_ASKS, "the clock ended it, not the count")
        self.assertGreaterEqual(drive.left(), drive.COVER_KEEPS)

    def test_a_call_with_little_time_left_is_answered_at_once_as_before(self):
        drive.started = self.clock.now - (drive.DEADLINE - 89)      # 89 s of the call left
        self.script(UNREAD, CLEAR)
        self.assertIn("could not be read", drive.covered_by())
        self.assertEqual(self.asked, ["overlay"])

    def test_a_call_that_fills_no_composer_is_answered_at_once_as_before(self):
        drive._filling = False          # cancel, settings, a card, the home page
        self.script(UNREAD, CLEAR)
        self.assertIn("could not be read", drive.covered_by())
        self.assertEqual(self.asked, ["overlay"])

    def test_a_dialog_or_a_menu_READ_up_is_an_answer_and_is_not_asked_again(self):
        self.script({"ok": True, "menu": 0, "dialog": ["Need more usage?"]}, CLEAR)
        self.assertIn("«Need more usage?»", drive.covered_by())
        self.assertEqual(self.asked, ["overlay"])

    def test_a_tree_that_is_off_is_not_asked_again(self):
        self.script(None, CLEAR)
        drive._tree = False             # off for the rest of the call (tree): asking again would only spend its time
        self.assertIn("the tree stopped answering", drive.covered_by())
        self.assertEqual(self.asked, ["overlay"])

    def test_no_tree_in_this_call_at_all_is_the_old_way_at_once(self):
        drive._tree_answered = False
        self.script(None, CLEAR)
        self.assertIsNone(drive.covered_by())
        self.assertEqual(self.asked, ["overlay"])

    def test_what_a_read_asked_again_keeps_covers_a_refusal_inside_the_adapters_time(self):
        self.assertEqual(drive.COVER_ASK_S, tree_mod.START_WAIT + 6 + tree_mod.READ_GRACE,
                         "one ask may cost a server's whole start, then the read's own 6 s and a read's grace")
        self.assertLessEqual(drive.DEADLINE - drive.COVER_KEEPS + REFUSAL + 10, 200,
                             "the adapter ends a call at 200 s: 10 s of margin after a whole refusal")

    def test_the_owners_message_49_seconds_into_its_call_is_still_read_again(self):
        # msg 7276: the screen was unread 49 s into the call; what the gate keeps must not shut that case out
        drive.started = self.clock.now - 49
        self.script(None, CLEAR)
        self.assertIsNone(drive.covered_by())
        self.assertEqual(self.asked, ["overlay", "overlay"])


if __name__ == "__main__":
    unittest.main()
