#!/usr/bin/env python3
"""test_tree_focus — a focus that was taken is read again until it holds, inside its question's time (DGO-3982).

The HP, 2026-12-23, two messages to a session, each refused «the text is not in the composer (the click did not land in
it)»: the server's log says «focus» ok, focused false — answered in 0.9 s at 04:28:44Z and in 0.3 s at 07:11:49Z, with
11 s of the question unused both times. The focus was taken, read once at once, and the one answer sent the message
the click's way. Checked on a fake clock against a fake app: how often the focus is taken, when the answer leaves, and
what the server's log keeps of it.

    python3 apps/bina-claude/desktop/test_tree_focus.py
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree_mod)

NOT = {"ok": True, "page_ok": True, "focused": False, "text": "words"}
YES = {"ok": True, "page_ok": True, "focused": True, "text": "words"}
ACTIVE, FRAME = "active", "frame"
REAL_TIME = tree_mod.time                          # the module the tree reads its clocks from


class Clock:
    """The two clocks the tree reads, each with its own zero as on a real machine: the wall clock (a question's
    `until`) and the monotonic one (how long a look took)."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now - 777.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(0.0, s)


def node(role, parent=None, states=()):
    """A node of the fake app: its role, the node above it, the states it shows."""
    return types.SimpleNamespace(get_role=lambda: role, get_parent=lambda: parent,
                                 get_state_set=lambda: types.SimpleNamespace(contains=lambda s: s in states))


class Hold(unittest.TestCase):
    """A focus asked at the clock's 1000.0; each look (the focus taken, the box read) costs `cost` seconds."""

    def setUp(self):                               # also called inside a test, for a clock at 1000.0 again
        self.clock = tree_mod.time = Clock()

    def tearDown(self):
        tree_mod.time = REAL_TIME

    def since(self):
        return round(self.clock.now - 1000.0, 2)

    def a_tree(self, answers, until=12.0, cost=0.1, scope=None, page=None):
        """A tree whose box reads the next of `answers` after each taking of the focus (the last one again after them);
        its question ends `until` seconds from now (None: it names no end)."""
        t, clock, seq = tree_mod.Tree.__new__(tree_mod.Tree), self.clock, list(answers)
        t.grabbed = []
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
            Component=types.SimpleNamespace(grab_focus=lambda box: t.grabbed.append((box, self.since()))),
            StateType=types.SimpleNamespace(ACTIVE=ACTIVE), Role=types.SimpleNamespace(FRAME=FRAME)))
        t.r = types.SimpleNamespace(box="BOX", scope=scope, page=page)
        t._on_page = lambda page, frame=None, title=None: {"ok": True, "page_ok": True}

        def state(page, frame=None, title=None):
            clock.now += cost() if callable(cost) else cost
            return dict(seq[min(len(t.grabbed) - 1, len(seq) - 1)])
        t.state = state
        if until is not None:
            t._until = clock.now + until
        return t

    def test_a_focus_that_holds_at_its_third_look_is_answered_focused(self):
        t = self.a_tree([NOT, NOT, YES])
        got = t.focus("local_s")
        self.assertEqual((got["ok"], got["focused"], got["looks"], got["hold"]), (True, True, 3, 6.0))
        self.assertNotIn("active", got, "held: its window is not read")
        self.assertEqual([g[0] for g in t.grabbed], ["BOX"] * 3, "taken again at each look")
        self.assertEqual([g[1] for g in t.grabbed], [0.0, 0.3, 0.6], "FOCUS_LOOK apart, after each read")

    def test_one_that_holds_at_once_is_answered_as_before(self):
        t = self.a_tree([YES])
        self.assertEqual(t.focus("local_s"), YES, "nothing added to its answer")
        self.assertEqual(len(t.grabbed), 1)
        self.assertEqual(self.since(), 0.1, "…and not a moment later")

    def test_one_that_never_holds_is_answered_inside_its_question(self):
        t = self.a_tree([NOT], until=12.0)
        got = t.focus("local_s")
        self.assertEqual((got["ok"], got["focused"]), (True, False))
        self.assertEqual(got["looks"], len(t.grabbed))
        self.assertGreater(got["looks"], 15, "looked at again for the whole hold")
        self.assertEqual(got["hold"], tree_mod.FOCUS_HOLD_S, "…and says how long it could be")
        self.assertLessEqual(self.since(), tree_mod.FOCUS_HOLD_S)
        self.assertGreater(self.since(), tree_mod.FOCUS_HOLD_S - 0.5, "…and not given up early")
        self.assertIn("active", got, "not held: whether its window was the active one")

    def test_the_hold_never_reaches_into_what_the_answer_needs_back(self):
        for until, most in ((12.0, 6.0), (7.0, 5.0), (3.0, 1.0), (2.2, 0.2)):
            with self.subTest(until=until):
                self.setUp()
                t = self.a_tree([NOT], until=until)
                got = t.focus("local_s")
                self.assertLessEqual(self.since(), most, "min(FOCUS_HOLD_S, what is left less FOCUS_KEEPS)")
                self.assertEqual(got.get("hold", most), most, "a hold cut short is said as short")
                self.assertLessEqual(self.since(), until - tree_mod.FOCUS_KEEPS)
                self.assertGreater(len(t.grabbed), 0)
        for until in (2.0, 1.0, 0.0, -3.0):
            with self.subTest(until=until):
                self.setUp()
                t = self.a_tree([NOT], until=until)
                got = t.focus("local_s")
                self.assertEqual(len(t.grabbed), 1, "no time for a second look: one, as before")
                self.assertNotIn("looks", got)

    def test_a_slow_apps_looks_do_not_outstay_the_hold(self):
        """Each look 2.5 s: a third would end at 7.9 s of a hold of 6 — it is not begun."""
        t = self.a_tree([NOT], until=12.0, cost=2.5)
        got = t.focus("local_s")
        self.assertEqual(got["looks"], 2)
        self.assertEqual(self.since(), 5.2)
        self.assertLessEqual(self.since(), 12.0 - tree_mod.FOCUS_KEEPS)
        # …and a look that was fast and then slow: the next is judged by the LAST one
        self.setUp()
        costs = iter([0.1, 0.1, 3.0, 3.0, 3.0])
        t = self.a_tree([NOT], until=12.0, cost=lambda: next(costs))
        got = t.focus("local_s")
        self.assertEqual(got["looks"], 3, "0.1, 0.4, then 3.6 s: a fourth of 3 s would end at 6.8")
        self.assertEqual(self.since(), 3.6)

    def test_a_question_that_names_no_end_is_looked_at_once(self):
        t = self.a_tree([NOT, YES], until=None)
        got = t.focus("local_s")
        self.assertEqual((got["focused"], len(t.grabbed)), (False, 1))
        self.assertNotIn("looks", got)
        t._until = "soon"                                # not a number: no end to go by either
        t.grabbed.clear()
        self.assertEqual((t.focus("local_s")["focused"], len(t.grabbed)), (False, 1))

    def test_another_page_under_it_is_refused_and_never_focused_again(self):
        """The reader: answered «ok, focused» it was the OTHER page's box, and the drive pasted into it."""
        for focused in (False, True):
            other = {"ok": True, "page_ok": False, "focused": focused, "text": ""}
            with self.subTest(focused=focused, at="the first look"):
                self.setUp()
                t = self.a_tree([other, YES])
                got = t.focus("local_s")
                self.assertEqual(len(t.grabbed), 1, "the box read now is another page's")
                self.assertEqual((got["ok"], got["why"]), (False, "page"))
                self.assertNotIn("active", got)
            with self.subTest(focused=focused, at="the second look"):
                self.setUp()
                t = self.a_tree([NOT, other, YES])
                got = t.focus("local_s")
                self.assertEqual((got["ok"], got["why"], len(t.grabbed)), (False, "page", 2))
            with self.subTest(focused=focused, at="a question with no end"):
                self.setUp()
                got = self.a_tree([other], until=None).focus("local_s")
                self.assertEqual((got["ok"], got["why"]), (False, "page"), "one look, and still never «ok» on another page")
        # a question that names no page reads no page: it is looked at again
        t = self.a_tree([{"ok": True, "focused": False}, {"ok": True, "focused": True}])
        self.assertEqual(t.focus()["looks"], 2)

    def test_a_read_that_failed_under_it_is_said_as_it_is(self):
        t = self.a_tree([NOT, {"ok": False, "why": "no composer"}, YES])
        got = t.focus("local_s")
        self.assertEqual((got["ok"], got["why"]), (False, "no composer"))
        self.assertEqual(len(t.grabbed), 2, "nothing taken after a read that found no box")
        self.assertNotIn("active", got)
        self.assertEqual(got["looks"], 2, "how often it was looked at is said of a refusal too")
        # …and where the question names no page, so that nothing else ends the looks
        t = self.a_tree([{"ok": True, "focused": False}, {"ok": False, "why": "no composer"}, {"ok": True, "focused": True}])
        self.assertEqual((t.focus()["ok"], len(t.grabbed)), (False, 2))

    def test_a_page_that_is_not_this_one_is_refused_before_anything_is_taken(self):
        t = self.a_tree([YES])
        t._on_page = lambda page, frame=None, title=None: {"ok": False, "why": "page"}
        self.assertEqual(t.focus("local_s"), {"ok": False, "why": "page"})
        self.assertEqual(t.grabbed, [])

    def test_a_question_with_no_end_after_one_with_an_end_is_looked_at_once(self):
        """Through answer(): the end of the question before is never this one's."""
        t = self.a_tree([NOT], until=None)
        self.assertGreater(t.answer({"op": "focus", "page": "local_s", "until": self.clock.now + 12.0})["looks"], 15)
        t.grabbed.clear()
        got = t.answer({"op": "focus", "page": "local_s"})
        self.assertEqual((len(t.grabbed), "looks" in got), (1, False))

    def test_the_hold_and_what_it_keeps_fit_a_reads_own_wait(self):
        self.assertIn("focus", tree_mod.READS)
        self.assertLessEqual(tree_mod.FOCUS_HOLD_S + tree_mod.FOCUS_KEEPS, tree_mod.READ_GRACE,
                             "a focus is asked with READ_GRACE of wait (ask): the hold ends FOCUS_KEEPS before it")
        self.assertEqual((tree_mod.FOCUS_HOLD_S, tree_mod.FOCUS_KEEPS, tree_mod.FOCUS_LOOK), (6.0, 2.0, 0.2))


class Walk(unittest.TestCase):
    """With a read's calls given seconds (tree.call_ms), the walk for the log is made with libatspi's least (the
    reader of the call time)."""

    setUp, tearDown, since, a_tree = Hold.setUp, Hold.tearDown, Hold.since, Hold.a_tree

    def test_the_walk_for_the_log_is_told_libatspis_least(self):
        t = self.a_tree([NOT], page=node("document", node(FRAME, states=(ACTIVE,))))
        told = []
        t.a.call_time = told.append
        got = t.focus("local_s")
        self.assertIs(got["active"], True)
        self.assertEqual(told, [0], "each level asked with 0.8 s: a fact for the log, never the answer late")


class Window(Hold):
    """Whether the window of a focus that did not hold was the active one — the main window's too."""

    def test_with_the_whole_app_searched_it_is_the_window_its_page_is_in(self):
        for states, want in (((ACTIVE,), True), ((), False)):
            frame = node(FRAME, states=states)
            page = node("document web", node("panel", node("panel", frame)))
            t = self.a_tree([NOT], until=None, page=page)
            self.assertIs(t.focus("local_s")["active"], want)

    def test_a_page_with_no_window_above_it_says_none(self):
        top = node("panel")
        for _ in range(tree_mod.FRAME_UP + 3):
            top = node("panel", top)
        self.assertIsNone(self.a_tree([NOT], until=None, page=top).focus("local_s")["active"], "FRAME_UP levels, no more")
        self.assertIsNone(self.a_tree([NOT], until=None, page=node("panel")).focus("local_s")["active"], "its top has none")
        self.assertIsNone(self.a_tree([NOT], until=None, page=None).focus("local_s")["active"], "no page read")

    def test_a_window_just_within_reach_is_read(self):
        top = node(FRAME, states=(ACTIVE,))
        for _ in range(tree_mod.FRAME_UP - 1):
            top = node("panel", top)
        self.assertIs(self.a_tree([NOT], until=None, page=top).focus("local_s")["active"], True)

    def test_a_window_one_level_past_reach_is_not(self):
        top = node(FRAME, states=(ACTIVE,))
        for _ in range(tree_mod.FRAME_UP):
            top = node("panel", top)
        self.assertIsNone(self.a_tree([NOT], until=None, page=top).focus("local_s")["active"])
        self.assertEqual(tree_mod.FRAME_UP, 16, "measured on the HP 2026-12-23: the main window is 8 levels above its page")

    def test_a_node_that_cannot_be_read_is_never_the_focus_failure(self):
        def gone():
            raise RuntimeError("the object does not exist")
        page = types.SimpleNamespace(get_role=gone, get_parent=gone)
        got = self.a_tree([NOT], until=None, page=page).focus("local_s")
        self.assertEqual((got["ok"], got["focused"], got["active"]), (True, False, None))

    def test_no_level_is_asked_late_in_the_question_nor_for_long(self):
        """The reader: 16 calls for a fact of the log, after the hold, made the answer late."""
        asked = []

        def level(role, parent):
            def get_role():
                asked.append(role)
                self.clock.now += 0.4             # each level costs the app's answer
                return role
            return types.SimpleNamespace(get_role=get_role, get_parent=lambda: parent,
                                         get_state_set=lambda: types.SimpleNamespace(contains=lambda s: True))
        top = level(FRAME, None)
        for _ in range(6):
            top = level("panel", top)
        t = self.a_tree([NOT], until=None, page=top, cost=0.0)
        t._until = self.clock.now + 1.9           # less than ACTIVE_KEEPS left: nothing asked
        self.assertIsNone(t._active())
        self.assertEqual(asked, [])
        t._until = self.clock.now + 3.0           # two levels fit before the last 2 s; the window is 6 up
        self.assertIsNone(t._active())
        self.assertEqual(len(asked), 3, "0.4 s each: the third answered inside the last 2 s, no fourth asked")
        asked.clear()
        t._until = self.clock.now + 60.0          # all the time in the world: still no more than ACTIVE_WALK_S of it
        self.assertIsNone(t._active())
        self.assertEqual(len(asked), 4, "1.5 s of walking at 0.4 s a level: the fourth answered past it")
        asked.clear()
        t._until = None                           # …and so for a question that names no end
        self.assertIsNone(t._active())
        self.assertEqual(len(asked), 4)
        self.assertEqual((tree_mod.ACTIVE_KEEPS, tree_mod.ACTIVE_WALK_S), (tree_mod.FOCUS_KEEPS, 1.5))

    def test_a_window_six_levels_up_is_read_inside_the_walks_time(self):
        def level(role, parent):
            def get_role():
                self.clock.now += 0.2
                return role
            return types.SimpleNamespace(get_role=get_role, get_parent=lambda: parent,
                                         get_state_set=lambda: types.SimpleNamespace(contains=lambda s: True))
        top = level(FRAME, None)
        for _ in range(6):
            top = level("panel", top)
        t = self.a_tree([NOT], until=None, page=top, cost=0.0)
        t._until = self.clock.now + 60.0
        self.assertIs(t._active(), True, "7 levels at 0.2 s: 1.4 s, read to its window")

    def test_a_window_of_its_own_is_read_itself_as_before(self):
        own = node(FRAME, states=(ACTIVE,))
        elsewhere = node("document web", node(FRAME, states=()))
        self.assertIs(self.a_tree([NOT], until=None, scope=own, page=elsewhere).focus("local_s")["active"], True)


class Log(unittest.TestCase):
    """What the server's log keeps of a focus that was looked at again."""

    def setUp(self):
        self.keep = tree_mod.LOG
        tree_mod.LOG = os.path.join(tempfile.mkdtemp(), "tree.log")
        tree_mod._RUN.clear()

    def tearDown(self):
        tree_mod.LOG = self.keep

    def lines(self):
        if not os.path.exists(tree_mod.LOG):
            return []
        with open(tree_mod.LOG, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_one_that_held_only_when_looked_at_again_has_its_line(self):
        tree_mod.note({"op": "focus", "page": "local_s", "until": time.time() + 9}, dict(YES, looks=3), 0.7)
        got = self.lines()
        self.assertEqual([(g["op"], g["ok"], g["focused"], g["looks"], g["s"]) for g in got], [("focus", True, True, 3, 0.7)])
        self.assertNotIn("words", json.dumps(got), "never the box's text")
        self.assertNotIn("active", got[0])

    def test_one_that_held_at_once_has_none(self):
        tree_mod.note({"op": "focus", "page": "local_s"}, dict(YES), 0.2)
        tree_mod.note({"op": "focus", "page": "local_s"}, dict(YES, looks=1), 0.2)
        self.assertEqual(self.lines(), [])

    def test_one_that_never_held_says_how_often_it_was_looked_at(self):
        tree_mod.note({"op": "focus", "page": "local_s"}, dict(NOT, looks=20, active=True), 6.0)
        self.assertEqual([(g["focused"], g["looks"], g["active"]) for g in self.lines()], [(False, 20, True)])

    def test_only_a_count_is_kept_and_only_of_a_focus(self):
        for looks in (True, "three", 2.5, None):
            tree_mod.note({"op": "focus", "page": "local_s"}, dict(YES, looks=looks), 0.2)
        self.assertEqual(self.lines(), [], "not a count: neither a line nor a field")
        for looks in ("three", True):
            tree_mod._RUN.clear()
            tree_mod.note({"op": "focus", "page": "local_s"}, dict(NOT, looks=looks), 0.2)
            self.assertNotIn("looks", self.lines()[-1])
        keep = len(self.lines())
        tree_mod.note({"op": "state", "page": "new"}, dict(YES, looks=3), 0.2)
        self.assertEqual(len(self.lines()), keep, "a state that was read took no focus: no line")


if __name__ == "__main__":
    unittest.main(verbosity=0)
