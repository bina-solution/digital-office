#!/usr/bin/env python3
"""test_tree_calltime — libatspi's time for one call to the app is named by whoever asks (a11y.call_time), and the
tree's server names its own 0.8 s for every question, the reads too (DGO-3982).

The HP, 2026-12-23 10:05–10:09Z at load 36–44, two readers side by side on the same app, a read every 2 s: with
libatspi's 0.8 s a call, 54 reads of which 3 said «app» and 1 a composer with no name; with 4 s, 52 reads, every one
right. So a reading question was given up to 4 s a call — live 11:23–11:50Z, named once a question. With the app
stalled, a read (many calls) then held the one-thread server 30–58 s: five reads nobody heard, the questions behind
them «late». Taken back: every question names libatspi's own time until a call's time is fitted at each call.
Checked without a bus: what libatspi is told, and when.

    python3 apps/bina-claude/desktop/test_tree_calltime.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import time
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


a11y, tree = _load("a11y"), _load("tree")


class Lib:
    """What `a11y.Atspi` is told."""

    class Role:
        PUSH_BUTTON, TOGGLE_BUTTON = "push", "toggle"

    def __init__(self, fails=None):
        self.told, self.fails = [], fails

    def set_timeout(self, ms, startup):
        if self.fails:
            raise self.fails
        self.told.append((ms, startup))


class CallTime(unittest.TestCase):
    def setUp(self):
        self.was = a11y.Atspi
        self.lib = a11y.Atspi = Lib()

    def tearDown(self):
        a11y.Atspi = self.was

    def test_the_numbers_are_the_measured_ones(self):
        self.assertEqual((a11y.CALL_MS, a11y.STARTUP_MS, a11y.CALL_MIN_MS), (4000, 15000, 800))

    def test_a_call_is_given_what_was_named_between_libatspis_own_and_the_most(self):
        for named, set_ in ((4000, 4000), (3000, 3000), (800, 800), (799, 800), (0, 800), (-5000, 800), (4001, 4000),
                            (60000, 4000), (float("inf"), 4000), (2999.9, 2999)):
            self.lib.told.clear()
            self.assertEqual(a11y.call_time(named), set_, repr(named))
            self.assertEqual(self.lib.told, [(set_, 15000)], "the app's first 15 s stay libatspi's own")

    def test_a_libatspi_that_cannot_be_told_changes_nothing_and_fails_nothing(self):
        a11y.Atspi = None
        self.assertIsNone(a11y.call_time(4000), "no libatspi loaded yet")
        a11y.Atspi = object()
        self.assertIsNone(a11y.call_time(4000), "one without the call")
        a11y.Atspi = Lib(fails=RuntimeError("refused"))
        self.assertIsNone(a11y.call_time(4000))
        a11y.Atspi = self.lib
        self.assertIsNone(a11y.call_time("4000"), "not a number of ms")
        self.assertIsNone(a11y.call_time(None))
        self.assertEqual(self.lib.told, [])
        self.assertEqual(a11y.call_time(float("nan")), 4000, "no number at all: the most, never under libatspi's own")


class Loading(unittest.TestCase):
    """connect() run for real against a stand-in `gi`: loading libatspi tells it NOTHING — a drive that reads the app
    by itself, and every question that acts, keep libatspi's own time."""

    def setUp(self):
        self.kept = (a11y.Atspi, a11y.BUTTONS, a11y.BUS, a11y.BUS_FROM, a11y._bus, os.environ.get("AT_SPI_BUS_ADDRESS"),
                     sys.modules.get("gi"), sys.modules.get("gi.repository"))
        self.lib = Lib()
        gi, repo = types.ModuleType("gi"), types.ModuleType("gi.repository")
        gi.require_version = lambda *a: None
        gi.repository, repo.Atspi = repo, self.lib
        sys.modules["gi"], sys.modules["gi.repository"] = gi, repo
        a11y.Atspi, a11y._bus = None, lambda: ("unix:path=/nowhere", "a test")

    def tearDown(self):
        a11y.Atspi, a11y.BUTTONS, a11y.BUS, a11y.BUS_FROM, a11y._bus, addr, gi, repo = self.kept
        if addr is None:
            os.environ.pop("AT_SPI_BUS_ADDRESS", None)
        else:
            os.environ["AT_SPI_BUS_ADDRESS"] = addr
        for name, mod in (("gi", gi), ("gi.repository", repo)):
            if mod is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = mod

    def test_loading_libatspi_tells_it_nothing(self):
        self.assertTrue(a11y.connect())
        self.assertIs(a11y.Atspi, self.lib, "the stand-in was the one loaded")
        self.assertEqual(self.lib.told, [], "its 0.8 s a call stands until a question that reads names more")
        self.assertTrue(a11y.connect())
        self.assertEqual(self.lib.told, [])


class Reader:
    """A fake a11y module as the tree holds it: only what is told is kept."""

    def __init__(self):
        self.told = []

    def call_time(self, ms):
        self.told.append(ms)


class Answer(unittest.TestCase):
    def ask(self, a, q):
        t = tree.Tree.__new__(tree.Tree)          # no bus, no app: what is told comes before anything is read
        t.a = a
        try:
            return t, t.answer(q)
        except Exception:                         # noqa: BLE001 — the question's own read of an app that is not here
            return t, None

    def test_every_question_names_libatspis_own_time_the_reads_too(self):
        self.assertEqual(tree.READS, ("state", "focus", "wait", "overlay", "frames"))
        self.assertEqual(tree.ACTS, ("press", "set_model", "set_effort", "set_folder", "open_window", "close_window",
                                     "close_menu", "cancel_dialog", "dismiss_dialog", "drop_files"))
        for op in tree.READS + tree.ACTS + ("no such question",):
            for q in ({"op": op, "until": time.time() + 24}, {"op": op, "until": time.time() + 4}, {"op": op}):
                a = Reader()
                self.ask(a, dict(q, name="Send"))
                self.assertEqual(a.told, [0], (op, "whatever its caller's wait: 0 is a11y.call_time's least, 0.8 s"))
        self.assertFalse(hasattr(tree, "call_ms"), "no time of a question's own is worked out for a call")

    def test_it_is_named_at_every_question_whatever_was_named_before(self):
        a = Reader()
        t = tree.Tree.__new__(tree.Tree)
        t.a = a
        for q in ({"op": "state", "until": time.time() + 12}, {"op": "press", "name": "Send", "until": time.time() + 16},
                  {"op": "wait", "until": time.time() + 12}):
            try:
                t.answer(q)
            except Exception:                     # noqa: BLE001
                pass
        self.assertEqual(a.told, [0, 0, 0])

    def test_the_questions_own_end_is_kept_as_before(self):
        end = time.time() + 16
        t, _ = self.ask(Reader(), {"op": "press", "name": "Send", "until": end})
        self.assertEqual(t._until, end, "a press still knows when its caller leaves (PRESS_KEEPS)")

    def test_a_question_whose_caller_left_and_a_ping_tell_nothing(self):
        a = Reader()
        _, got = self.ask(a, {"op": "state", "until": time.time() - 1})
        self.assertEqual(got["why"], "late")
        _, got = self.ask(a, {"op": "ping"})
        self.assertEqual(got, {"ok": True})
        self.assertEqual(a.told, [])

    def test_a_reader_that_cannot_be_told_answers_as_before(self):
        for a in (object(), type("A", (), {"call_time": None})()):
            _, got = self.ask(a, {"op": "no such question", "until": time.time() + 4})
            self.assertIs(got.get("ok"), False, "the question's own answer, no failure of the telling")


if __name__ == "__main__":
    unittest.main(verbosity=0)
