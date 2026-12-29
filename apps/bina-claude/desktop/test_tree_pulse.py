#!/usr/bin/env python3
"""test_tree_pulse — an app that did not answer is asked ONE cheap call, and nothing else, until it answers (DGO-3982).

The HP, 2026-12-23 18:30–19:40Z: the app answered no call in time, and the drive went on asking «overlay» — two
searches of the whole app — every 11 s of every round, nine starts taking turns. A call the tree gave up on is still
worked by the app, for nobody: at 19:40Z it did not answer its own name in 30 s. It could not come back while the
searches kept coming.

Checked against a fake app and a clock: what is asked after a question that was not answered, what opens the tree
again, and what stays exactly as it was.

    python3 apps/bina-claude/desktop/test_tree_pulse.py
"""
import importlib.machinery
import importlib.util
import sys
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")


def _load(name):
    loader = importlib.machinery.SourceFileLoader(name, str(Path(__file__).with_name(name)))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


a11y, tree_mod = _load("a11y"), _load("tree")
REAL = (a11y.time, tree_mod.time)
LATE = "read failed twice"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now - 777.0

    def time(self):
        return self.now

    def perf_counter(self):
        return self.now - 333.0

    def sleep(self, s):
        self.now += max(0.0, s)


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = a11y.time = tree_mod.time = Clock()
        self.named = []            # every time libatspi was told what a call may take, in order (ms)
        self.counts = 0            # how often the app was asked how many windows it has
        self.heavy = 0             # how often the question itself ran
        self.app_takes = 0.01      # how long the app takes to say how many windows it has; None: never (the whole wait)
        self.app_raises = None
        self.find_takes = 0.0      # how long finding the app takes (a forgotten one: a name read of each app on the bus)
        self.found_under = []      # the call time libatspi had been told when the app was looked for (ms)
        self.forgot = 0            # how often the tree forgot what it kept
        self.events = []           # the order of things: ("patience", s) named to the reader, "count" asked of the app
        self.patiences = []        # what the reader was told one call may take, per question (s)
        self.fits = 0              # how often the reader was told to fit the next call's time

    def tearDown(self):
        a11y.time, tree_mod.time = REAL

    def call_time(self, ms, most=4000):
        ms = int(max(800, min(most, ms)))
        self.named.append(ms)
        return ms

    def count(self):
        self.counts += 1
        self.events.append("count")
        self.clock.now += (self.named[-1] / 1000.0) if self.app_takes is None else self.app_takes
        if self.app_raises:
            raise RuntimeError(self.app_raises)
        return 0 if self.app_takes is None else 1

    def a_tree(self, app="APP"):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        def fit():
            self.fits += 1

        def patience(s):
            self.events.append(("patience", s))
            if s:
                self.patiences.append(s)
        t.a = types.SimpleNamespace(call_time=self.call_time, patience=patience, fit=fit)
        the_app = types.SimpleNamespace(get_child_count=self.count) if app == "APP" else app

        def find():
            self.found_under.append(self.named[-1] if self.named else None)
            self.clock.now += self.find_takes
            return the_app
        t.r = types.SimpleNamespace(_app=find, error="app", forget=lambda: None)

        def overlay():
            self.heavy += 1
            return {"ok": True, "menu": 0, "dialog": []}

        def forget():
            self.forgot += 1
        t.overlay, t.forget = overlay, forget
        return t

    def ask(self, t, op="overlay", left=18.0, **more):
        return tree_mod.answer_safely(t, dict({"op": op, "until": self.clock.now + left}, **more))


class Gate(Base):
    def test_a_tree_that_was_answered_asks_as_it_always_did(self):
        t = self.a_tree()
        self.assertEqual(self.ask(t)["ok"], True)
        self.assertEqual((self.counts, self.heavy, self.named), (0, 1, [800]))

    def test_after_a_question_not_answered_the_next_asks_one_cheap_call_and_nothing_else(self):
        for words in (LATE + ": a read of the app was not answered", "Error: atspi_error: timeout from dbind (1)"):
            self.setUp()
            t = self.a_tree()
            t.overlay = lambda: {"ok": False, "why": words}
            self.assertEqual(self.ask(t)["why"], words)
            self.assertEqual(self.counts, 0, "the first one asked as it always did")
            t.overlay = lambda: self.fail("the question itself ran against an app that does not answer")
            self.app_takes = None
            got = self.ask(t)
            self.assertEqual(got["ok"], False)
            self.assertTrue(got["why"].startswith(LATE), got)
            self.assertIn("did not answer one call in 12.0 s", got["why"])
            self.assertEqual(self.counts, 1, "ONE call")
            self.assertEqual(self.named, [800, 800, 12000, 800], "the patient call, then libatspi's own time again")

    def test_the_one_call_is_given_what_the_questions_caller_has_left(self):
        for left, want in ((18.0, 12000), (9.0, 7500), (3.0, 1500), (1.0, 800), (0.2, 800)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = None
            self.ask(t, left=left)
            self.assertEqual(self.named[1], want, left)
        self.setUp()
        t = self.a_tree()
        t._unheard = 1.0
        self.app_takes = None
        got = tree_mod.answer_safely(t, {"op": "overlay"})    # a question that names no end: libatspi's own time
        self.assertEqual(self.named, [800, 800], "no patient time was named")
        self.assertTrue(got["why"].startswith(LATE), got)

    def test_the_app_is_found_at_libatspis_own_time_and_only_the_count_is_patient(self):
        # the reader: a forgotten app is a name read of each app on the bus — under the patient time that was a second
        # whole wait (24 s for 12, and past its caller's end)
        for left, find, want in ((18.0, 1.6, 12000), (9.0, 1.6, 5900), (9.0, 4.0, 3500), (3.0, 2.4, 800)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes, self.find_takes = None, find
            began = self.clock.now
            self.ask(t, left=left)
            self.assertEqual(self.found_under, [800], "found at libatspi's own time")
            self.assertEqual((self.named[0], self.named[2], len(self.named)), (800, 800, 3), (left, find))
            self.assertAlmostEqual(self.named[1], want, delta=1, msg=(left, find))   # (a millisecond of float rounding)
            self.assertLessEqual(self.clock.now - began, max(left - tree_mod.PULSE_KEEPS, find + 0.8) + 0.001,
                                 "never past what its caller has left, but for libatspi's least")

    def test_a_question_that_raised_forgets_and_the_next_finds_the_app_then_asks_the_one_call(self):
        class Error(Exception):                                # (GLib's, by its name: «Error: atspi_error: …»)
            pass
        t = self.a_tree()

        def boom():
            raise Error("atspi_error: timeout from dbind (1)")
        t.overlay = boom
        got = self.ask(t)
        self.assertTrue(got["why"].startswith("Error: atspi_error: timeout from dbind"), got)
        self.assertEqual((self.forgot, self.counts), (1, 0))
        self.assertIsNotNone(t._unheard)
        t.overlay = lambda: self.fail("the question itself ran against an app that does not answer")
        self.app_takes, self.find_takes = None, 0.8
        self.assertTrue(self.ask(t)["why"].startswith(LATE))
        self.assertEqual((self.counts, self.found_under), (1, [800]))

    def test_a_find_that_failed_is_the_questions_own_word(self):
        t = self.a_tree()
        t._unheard = 1.0

        def no_bus():
            raise RuntimeError("the registry did not answer")
        t.r._app = no_bus
        self.assertEqual(self.ask(t)["ok"], True, "not this rule's to judge: the question ran")
        self.assertEqual((self.counts, self.heavy), (0, 1))

    def test_answered_at_once_the_tree_is_open_again_and_the_question_goes_on(self):
        t = self.a_tree()
        t._unheard = 1.0
        self.assertEqual(self.ask(t), {"ok": True, "menu": 0, "dialog": []})
        self.assertEqual((self.counts, self.heavy, t._unheard), (1, 1, None))
        self.ask(t)
        self.assertEqual((self.counts, self.heavy), (1, 2), "open: the next one asks no cheap call first")

    def test_answered_at_once_the_question_is_given_the_time_it_took(self):
        for took, want in ((0.02, 0.56), (0.1, 0.8), (0.5, 2.0)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = took
            self.assertEqual(self.ask(t), {"ok": True, "menu": 0, "dialog": []}, took)
            self.assertEqual((self.counts, self.heavy, t._unheard), (1, 1, None))
            self.assertAlmostEqual(t._lat, took, places=6)
            self.assertAlmostEqual(self.patiences[-1], want, places=6, msg=took)
            self.assertGreaterEqual(self.fits, 1, "…and the reader fits it to what the asker has left")

    def test_answered_slowly_the_question_goes_on_with_the_time_it_took(self):
        # the HP, 2026-12-23: 22:37–23:58Z questions went on to a slow app with patience, and what the DRIVER pressed
        # after them — keys into a page that could not acknowledge them — had the app kill its page 12 times in 80
        # minutes; a slow app was then asked nothing after this call (0.6 s). 2026-12-24: what arms that kill is an
        # input event (read in the app's code), the drive looks at the page before each (page_behind), and under the
        # rule 93 of 160 questions ended at this call ANSWERED (03:00–06:10Z), 60 of them within 3 s
        for took, want in ((0.6, 2.3), (1.0, 3.5), (3.6, 8.0), (11.3, 8.0)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = took
            self.assertEqual(self.ask(t), {"ok": True, "menu": 0, "dialog": []}, took)
            self.assertEqual((self.counts, self.heavy, t._unheard), (1, 1, None), "the question itself was asked")
            self.assertAlmostEqual(t._lat, took, places=6)
            self.assertAlmostEqual(self.patiences[-1], want, places=6, msg=took)
            self.ask(t)
            self.assertEqual((self.counts, self.heavy), (1, 2), "open: the next one asks no cheap call first")

    def test_answered_only_as_its_wait_ran_out_nothing_else_is_asked_of_it(self):
        for left, took in ((18.0, 11.96), (9.0, 7.46), (3.0, 1.46)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = took
            got = self.ask(t, left=left)
            self.assertEqual(got["why"], "read failed twice: the app did not answer one call in %.1f s — nothing "
                                         "else was asked of it" % took)
            self.assertEqual((self.counts, self.heavy), (1, 0), "the question itself was not asked")
            self.assertIsNotNone(t._unheard, "…and the next question asks the one call again")
            self.assertEqual(self.patiences, [], "no patience is named for a question that is not asked")

    def test_answered_just_inside_its_wait_the_question_goes_on(self):
        # (the other side of the edge above: PULSE_EDGE under the wait it was given is «answered»)
        for left, took in ((18.0, 11.94), (9.0, 7.44), (3.0, 1.44)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = took
            self.assertEqual(self.ask(t, left=left), {"ok": True, "menu": 0, "dialog": []}, (left, took))
            self.assertEqual((self.counts, self.heavy, t._unheard), (1, 1, None))

    def test_its_callers_own_look_at_a_slow_app_says_how_long_it_took(self):
        t = self.a_tree()
        t._unheard = 1.0
        self.app_takes = 2.1
        self.assertEqual(self.ask(t, op="pulse"), {"ok": True, "took": 2.1})
        self.assertIsNone(t._unheard)

    def test_its_callers_own_look_with_the_four_seconds_a_plain_ask_gives_it(self):
        # the adapter asks `pulse` with no wait of its own: the client gives it 4 s, the one call 2.5 of them
        for took, ok in ((2.1, True), (2.44, True), (2.46, False)):
            self.setUp()
            t = self.a_tree()
            self.app_takes = took
            got = self.ask(t, op="pulse", left=4.0)
            self.assertEqual(got.get("ok"), ok, took)
            self.assertEqual(self.named[1], 2500)
            if not ok:
                self.assertIn("did not answer one call in 2.5 s", got["why"])

    def test_the_cheap_call_of_a_question_that_acts_leaves_the_act_its_own_time(self):
        # the drive's waits and the 4 s its client adds: set_folder 20 s, set_model and set_effort 24, open_window 24,
        # Send's press 16 — and what each act's steps need of that (ACT_KEEPS); a read and a single press keep 1.5 s
        for op, left, want in (("set_folder", 20.0, 9000), ("set_model", 24.0, 12000), ("set_effort", 24.0, 12000),
                               ("open_window", 24.0, 7000), ("press", 16.0, 12000), ("press", 4.0, 1000),
                               ("close_menu", 8.0, 6500), ("overlay", 18.0, 12000), ("set_folder", 9.0, 800)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            self.app_takes = None
            got = self.ask(t, op=op, left=left)
            self.assertEqual(self.named[1], want, (op, left))
            self.assertTrue(got["why"].startswith(LATE), got)
            self.assertEqual(got.get("pressed"), False if op == "press" else None, op)
            self.assertEqual(self.heavy, 0, "the question itself was not asked")

    def test_an_act_begins_behind_its_cheap_call_only_with_the_time_its_steps_need(self):
        # the reader of the begin rule: a cheap call that waited 12 s of a set_folder's 20 began it with its own end
        # already past — its menu was pressed open with no time to read an item, and came up after the answer
        for took, begins in ((8.9, True), (9.5, False)):
            self.setUp()
            t = self.a_tree()
            t._unheard = 1.0
            began = []
            t.set_folder = lambda *a, **k: began.append(self.clock.now) or {"ok": True, "folder": "Folder: x"}
            start, self.app_takes = self.clock.now, took
            got = self.ask(t, op="set_folder", left=20.0, path="/x", page="new")
            self.assertEqual(bool(began), begins, took)
            if begins:
                self.assertTrue(got["ok"])
                self.assertGreaterEqual(start + 20.0 - began[0], tree_mod.ACT_KEEPS["set_folder"])
            else:
                self.assertIn("did not answer one call in 9.5 s", got["why"])

    def test_no_patience_is_named_when_no_call_could_be_wrapped(self):
        # the reader: a patience with nothing wrapped is every plain call's, uncut, in a chain — libatspi's own 0.8 s
        # for every call then, as it was
        t = self.a_tree()
        wrapped = [0]
        t.a.fit_calls = lambda: wrapped[0]
        t._unheard = 1.0
        self.app_takes = 0.5
        self.assertEqual(self.ask(t)["ok"], True)
        self.assertEqual((self.patiences, self.fits), ([], 0))
        wrapped[0] = 18                                        # libatspi is there now: asked again, and wrapped
        t._unheard = 1.0
        self.ask(t)
        self.assertEqual(self.patiences, [2.0])
        wrapped[0] = 0                                         # …and never asked a third time
        t._unheard = 1.0
        self.ask(t)
        self.assertEqual(self.patiences, [2.0, 2.0])

    def test_a_read_not_answered_that_escapes_a_question_forgets_nothing(self):
        # …and one not begun because the question's time was over (a11y.over): no node went away. In the words its
        # caller asks again on — «Unanswered: …» was no word the drive knows
        t = self.a_tree()
        t.a.Unanswered = a11y.Unanswered
        cleared = []
        t.r.app = types.SimpleNamespace(clear_cache=lambda: cleared.append(1))

        def raises(e):
            def overlay():
                raise e
            return overlay
        for e, why in ((a11y.Unanswered("a read of the app was not answered"), LATE + ": a read of the app was not answered"),
                       (a11y.Error(a11y.OVER), LATE + ": atspi_error: timeout from dbind (not asked: its question's time is over)")):
            t.overlay, t._unheard = raises(e), None
            t._heard_at = self.clock.monotonic()
            self.assertEqual(self.ask(t), {"ok": False, "why": why})
            self.assertEqual(self.forgot, 0)
            self.assertIsNotNone(t._unheard, "the next question asks its one cheap call first")
        self.assertEqual(len(cleared), 2, "libatspi's own cache of the app is cleared all the same, as forget clears it")
        t.overlay, t._unheard = raises(RuntimeError("object /org/a11y/atspi/accessible/10108 does not exist")), None
        t._heard_at = self.clock.monotonic()
        self.assertTrue(self.ask(t)["why"].startswith("RuntimeError: object"))
        self.assertEqual(self.forgot, 1, "a node that went away: forgotten, as ever")

    def test_what_a_question_cost_the_app_is_kept_for_the_log(self):
        t = self.a_tree()
        went = [40]
        t.a.calls = lambda: went[0]

        def overlay():
            went[0] += 7
            return {"ok": True, "menu": 0, "dialog": []}
        t.overlay, t._lat = overlay, 3.44
        self.ask(t)
        self.assertEqual(t._cost, {"calls": 7, "lat": 3.4})
        kept = []
        real, tree_mod._keep = tree_mod._keep, kept.append
        tree_mod.time = REAL[1]                                # (a line's stamp is the real clock's)
        try:
            tree_mod.note({"op": "press", "name": "Send", "until": REAL[1].time() + 3}, {"ok": True}, 1.2, (), True, t._cost)
            tree_mod.note({"op": "press", "name": "Send"}, {"ok": True}, 1.2, (), True, {"calls": "x", "lat": None, "text": "a"})
        finally:
            tree_mod._keep, tree_mod.time = real, self.clock
        self.assertEqual((kept[0]["calls"], kept[0]["lat"]), (7, 3.4))
        self.assertFalse({"calls", "lat", "text"} & set(kept[1]), "two numbers, or nothing")

    def test_the_one_call_is_never_given_the_last_questions_patience(self):
        # every call to the app names its time first (a11y.fit_calls): with the last question's patience still named,
        # the cheap call — and the find before it — would be given that, not their own
        t = self.a_tree()
        t._unheard = 1.0
        self.app_takes = 0.5
        self.ask(t)
        self.assertEqual(self.events, [("patience", 0), "count", ("patience", 2.0)])
        self.events.clear()
        self.ask(t)                                            # heard just now: no cheap call, the same patience again
        self.assertEqual(self.events, [("patience", 0), ("patience", 2.0)])

    def test_an_app_not_heard_for_a_while_is_asked_the_one_call_first_and_one_just_heard_is_not(self):
        t = self.a_tree()
        t._heard_at = self.clock.monotonic() - tree_mod.PULSE_IDLE_S - 0.1
        self.ask(t)
        self.assertEqual((self.counts, self.heavy), (1, 1), "not heard for a while: what a call costs is not known")
        self.ask(t)
        self.assertEqual((self.counts, self.heavy), (1, 2), "heard just now (the cheap call, then an ok answer)")
        self.clock.now += tree_mod.PULSE_IDLE_S + 0.1
        self.ask(t)
        self.assertEqual((self.counts, self.heavy), (2, 3))
        t = self.a_tree()                                      # a server that never heard the app: its first question
        t._heard_at = float("-inf")
        self.ask(t)
        self.assertEqual(self.counts, 3)

    def test_a_question_whose_own_answer_was_ok_counts_as_heard(self):
        t = self.a_tree()
        t._heard_at = float("-inf")
        self.app_takes = 0.5
        self.ask(t)
        self.clock.now += tree_mod.PULSE_IDLE_S - 0.5
        self.ask(t)                                            # ok: heard at its end
        self.clock.now += tree_mod.PULSE_IDLE_S - 0.5
        self.ask(t)                                            # …so this one, 2.5 s after it, asks no cheap call
        self.assertEqual((self.counts, self.heavy), (1, 3))

    def test_a_call_that_raised_its_timeout_is_not_answered(self):
        t = self.a_tree()
        t._unheard = 1.0
        self.app_takes, self.app_raises = 0.8, "atspi_error: timeout from dbind (1)"
        got = self.ask(t)
        self.assertTrue(got["why"].startswith(LATE), got)
        self.assertEqual(self.heavy, 0)

    def test_a_press_that_was_not_asked_says_it_pressed_nothing(self):
        t = self.a_tree()
        t._unheard = 1.0
        self.app_takes = None
        got = self.ask(t, op="press", name="Send")
        self.assertEqual((got["ok"], got["pressed"]), (False, False))

    def test_no_app_or_a_handle_that_is_gone_is_the_questions_own_word(self):
        t = self.a_tree(app=None)                              # the app is not found: «app», as it was
        t._unheard = 1.0
        t.overlay = lambda: {"ok": False, "why": "app"}
        self.assertEqual(self.ask(t)["why"], "app")
        self.assertIsNotNone(t._unheard, "…and nothing is known of whether it answers")
        t = self.a_tree()
        t._unheard = 1.0
        self.app_raises = "object /org/a11y/atspi/accessible/10108 does not exist"
        self.assertEqual(self.ask(t)["ok"], True, "a dead handle is not this rule's to judge: the question ran")
        self.assertEqual(self.heavy, 1)


class Heard(Base):
    def test_what_sets_it_and_what_does_not(self):
        t = self.a_tree()
        for words, unheard in (("not yet", False), ("page", False), ("window", False), ("late", False), ("app", False),
                               (LATE + ": the page's address was not answered", True),
                               ("Error: atspi_error: timeout from dbind (1)", True)):
            t._unheard = None
            tree_mod.heard(t, {"op": "state"}, {"ok": False, "why": words})
            self.assertEqual(t._unheard is not None, unheard, words)
        t._unheard = 5.0
        tree_mod.heard(t, {"op": "state"}, {"ok": False, "why": "not yet"})
        self.assertEqual(t._unheard, 5.0, "the page's own word leaves it as it was")
        tree_mod.heard(t, {"op": "ping"}, {"ok": True})
        self.assertEqual(t._unheard, 5.0, "a ping never asked the app")
        tree_mod.heard(t, {"op": "state"}, {"ok": True})
        self.assertIsNone(t._unheard)
        tree_mod.heard(t, None, None)                          # never a failed answer
        tree_mod.heard(object(), {"op": "state"}, {"ok": False, "why": LATE})

    def test_a_question_that_raised_its_timeout_sets_it(self):
        t = self.a_tree()

        def boom():
            raise RuntimeError("atspi_error: timeout from dbind (1)")
        t.overlay = boom
        got = self.ask(t)
        self.assertIn("timeout from dbind", got["why"])
        self.assertIsNotNone(t._unheard)

    def test_a_caller_that_already_left_asks_nothing(self):
        t = self.a_tree()
        t._unheard = 1.0
        self.assertEqual(self.ask(t, left=-1.0)["why"], "late")
        self.assertEqual(self.counts, 0)


class Pulse(Base):
    def test_the_callers_own_look_asks_the_one_call_whether_or_not_anything_went_unanswered(self):
        t = self.a_tree()
        self.assertEqual(self.ask(t, op="pulse"), {"ok": True, "took": 0.01})
        self.assertEqual((self.counts, self.heavy), (1, 0))
        self.app_takes = None
        got = self.ask(t, op="pulse")
        self.assertEqual(got["ok"], False)
        self.assertTrue(got["why"].startswith(LATE), got)
        self.assertEqual(self.counts, 2)
        self.assertIsNotNone(t._unheard)
        self.app_takes = 0.01
        self.assertEqual(self.ask(t, op="pulse"), {"ok": True, "took": 0.01})
        self.assertEqual(self.counts, 3, "one call, not two: with something unanswered its own look IS the gate's")
        self.assertIsNone(t._unheard)

    def test_its_look_at_no_app_says_nothing_was_asked_and_leaves_what_was_known(self):
        t = self.a_tree(app=None)
        t._unheard = 5.0
        self.assertEqual(self.ask(t, op="pulse"), {"ok": True, "asked": False})
        self.assertEqual(t._unheard, 5.0, "an ok that asked nothing never opens the tree")
        t._unheard = None
        self.assertEqual(self.ask(t, op="pulse"), {"ok": True, "asked": False})
        self.assertIsNone(t._unheard)

    def test_a_tree_with_no_reader_module_is_as_it_was(self):
        t = tree_mod.Tree.__new__(tree_mod.Tree)               # (a test's tree: no `a`, nothing kept)
        t.r = types.SimpleNamespace(_app=lambda: None, error="app")
        self.assertIsNone(t._pulse())

    def test_the_real_reader_names_the_patient_time(self):
        seen = []
        real = a11y.Atspi
        a11y.Atspi = types.SimpleNamespace(set_timeout=lambda ms, start: seen.append(ms))
        try:
            self.assertEqual(a11y.call_time(12000, 12000), 12000)
            self.assertEqual(a11y.call_time(12000), a11y.CALL_MS, "its own most, as it was")
            self.assertEqual(a11y.call_time(0), a11y.CALL_MIN_MS)
        finally:
            a11y.Atspi = real
        self.assertEqual(seen, [12000, a11y.CALL_MS, a11y.CALL_MIN_MS])


if __name__ == "__main__":
    unittest.main()
