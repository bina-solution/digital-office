#!/usr/bin/env python3
"""test_a11y_drawn — «no composer» is said only of a window whose page is drawn (DGO-3982).

The app kills its own page when the page does not answer it and loads it again (its main.log: «Main webview is
unresponsive, will kill it»), 24–103 s each time. Meanwhile its tree holds the window and its web pages with nothing
in them — the HP, 2026-12-23 23:35Z: no entry, no editable node, 0 and 1 showing buttons — and the reader said
«composer» of that, a verdict, 76 times in 80 minutes. Run: python3 test_a11y_drawn.py
"""
import importlib.machinery
import importlib.util
import types
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("a11y", str(Path(__file__).with_name("a11y")))
a11y = importlib.util.module_from_spec(importlib.util.spec_from_loader("a11y", _l))
_l.exec_module(a11y)

NOT_DRAWN = "read failed twice: the app's tree holds no page yet (%d of 3 button(s) showing)"


class Drawn(unittest.TestCase):
    def setUp(self):
        self.was = a11y.Atspi
        a11y.Atspi = types.SimpleNamespace(
            StateType=types.SimpleNamespace(SHOWING=1, EDITABLE=2, FOCUSED=3),
            CollectionSortOrder=types.SimpleNamespace(CANONICAL=0),
            CollectionMatchType=types.SimpleNamespace(ALL=0, ANY=1),
            MatchRule=types.SimpleNamespace(new=lambda *a: "RULE"), StateSet=types.SimpleNamespace(new=lambda s: s))
        self.asked = []

    def tearDown(self):
        a11y.Atspi = self.was

    def window(self, buttons, name):
        def get_matches(rule, order, count, traverse):
            self.asked.append((name, count))
            return None if buttons is None else list(range(buttons))[:count]
        return types.SimpleNamespace(get_matches=get_matches)

    def a_reader(self, buttons, scoped=True):
        """A reader that kept no composer and whose search finds none, in a window with `buttons` showing buttons."""
        r = a11y.Reader.__new__(a11y.Reader)
        r.app_name, r.name, r.page, r.box = "claude-desktop", "Prompt", None, None
        r.candidates, r.error = 0, ""
        r.app = self.window(buttons, "app")
        r.scope, r.scope_key = (self.window(buttons, "window"), ("main",)) if scoped else (None, None)
        r._kept = lambda: None
        r._app = lambda: r.app
        r._search = lambda: None
        return r

    def test_a_window_with_its_page_drawn_and_no_composer_says_so(self):
        for buttons in (3, 40):
            r = self.a_reader(buttons)
            self.assertIsNone(r.read(6))
            self.assertEqual(r.error, "composer", buttons)
        self.assertEqual(self.asked, [("window", 3), ("window", 3)], "one query, for the first three")

    def test_a_window_whose_page_is_not_drawn_is_not_known(self):
        for buttons in (0, 1, 2, None):
            r = self.a_reader(buttons)
            self.assertIsNone(r.read(6))
            self.assertTrue(r.error.startswith(NOT_DRAWN % (buttons or 0)), r.error)
            self.assertIn("whether its composer is there is not known", r.error)
            self.assertTrue(r.error.startswith("read failed twice"), "the word every caller takes as no verdict")

    def test_with_no_window_named_the_app_is_asked(self):
        r = self.a_reader(1, scoped=False)
        self.assertIsNone(r.read(6))
        self.assertEqual(self.asked, [("app", 3)])
        self.assertTrue(r.error.startswith(NOT_DRAWN % 1))

    def test_nothing_kept_is_dropped_for_it(self):
        r = self.a_reader(0)
        scope, key, app = r.scope, r.scope_key, r.app
        r.read(6)
        self.assertEqual((r.scope, r.scope_key, r.app), (scope, key, app), "not «a node gone»: the window stays named")

    def test_a_composer_that_is_there_asks_nothing_more(self):
        r = self.a_reader(0)
        r._kept = lambda: (_ for _ in ()).throw(a11y.Unanswered("stop here"))   # (found: the read goes on, not here)
        r.read(6)
        self.assertEqual(self.asked, [], "the window's buttons are asked for only when no composer was found")


if __name__ == "__main__":
    unittest.main()
