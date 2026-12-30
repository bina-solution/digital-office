#!/usr/bin/env python3
"""test_known_dialog — a dialog of the app that stands is met before anything is typed, and a known one is closed.

    python3 apps/bina-claude/desktop/test_known_dialog.py

«Need more usage?» stood over the app for 37 hours; 90 starts were typed under it six times each and given up (DGO-4341,
DGO-3982). It was read on 2026-12-26: three buttons, «Close», «Get usage credits», «Wait until Saturday».
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
HERE = Path(__file__).parent


def load(name):
    """As they run: the tree by its path, the drive as the adapter hands it over — text, no `__file__`."""
    if name == "tree":
        loader = importlib.machinery.SourceFileLoader("tree", str(HERE / "tree"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", loader))
        loader.exec_module(mod)
        return mod
    mod = types.ModuleType("drive_dialog")
    sys.modules["drive_dialog"] = mod
    exec(compile((HERE / "drive").read_text(encoding="utf-8"), "drive", "exec"), mod.__dict__)
    return mod


tree = load("tree")
NAME, BUTTONS = "Need more usage?", ("Close", "Get usage credits", "Wait until Saturday")


class Node:
    def __init__(self, role, name, children=()):
        self.role, self.name, self.children = role, name, list(children)

    def get_name(self):
        return self.name

    def get_matches(self, rule, order, count, traverse):
        return [n for n in self.children if n.role in rule[0]]


class Known(unittest.TestCase):
    def on(self, *dialogs, deaf=False):
        """An app with these dialogs up, each (name, its buttons)."""
        app = Node("app", "Claude", [Node("dialog", n, [Node("push", b) for b in bs]) for n, bs in dialogs])
        t = tree.Tree.__new__(tree.Tree)
        t.a = types.SimpleNamespace(
            Atspi=types.SimpleNamespace(Role=types.SimpleNamespace(DIALOG="dialog", ALERT="alert", PUSH_BUTTON="push"),
                                        StateType=types.SimpleNamespace(SHOWING="showing"),
                                        CollectionSortOrder=types.SimpleNamespace(CANONICAL="c")),
            rule=lambda roles, states: (roles, states))
        t.r = types.SimpleNamespace(_app=lambda: app, app=app, error=None)
        t._mark = lambda *a, **k: None
        t._asked = lambda read, nothing=None: read()
        self.pressed = []

        def do(node):
            self.pressed.append(node.name)
            if not deaf:
                app.children = [d for d in app.children if node not in d.children]
        t._do = do
        self.now = 0.0
        clock = types.SimpleNamespace(monotonic=lambda: self.now, sleep=lambda s: setattr(self, "now", self.now + s))
        real, tree.time = tree.time, clock
        self.addCleanup(setattr, tree, "time", real)
        return t

    def test_it_is_closed_by_its_own_close_and_nothing_else_is_pressed(self):
        self.assertEqual(self.on((NAME, BUTTONS)).dismiss_dialog(), {"ok": True, "closed": NAME})
        self.assertEqual(self.pressed, ["Close"])

    def test_the_apps_announcement_is_dismissed_by_its_one_button(self):
        # measured on Examplex 2026-12-27: it stood over every start, which the door refused «a dialog is up» (DGO-3863)
        name = "A project is now a conversation with Claude"
        self.assertEqual(self.on((name, ("Dismiss",))).dismiss_dialog(), {"ok": True, "closed": name})
        self.assertEqual(self.pressed, ["Dismiss"])
        for bs in (("Dismiss", "Upgrade"), ("OK",), ()):
            with self.subTest(buttons=bs):
                a = self.on((name, bs)).dismiss_dialog()
                self.assertEqual((a["ok"], a["pressed"]), (False, False))

    def test_the_notice_that_a_conversation_was_not_all_copied_is_dismissed(self):
        # its words and its two buttons read on the HP, 2026-12-30: over every start for eleven hours
        name = "Not every message was copied"
        for bs in (("Copy conversation", "Dismiss"), ("Dismiss",)):
            with self.subTest(buttons=bs):
                self.assertEqual(self.on((name, bs)).dismiss_dialog(), {"ok": True, "closed": name})
                self.assertEqual(self.pressed, ["Dismiss"])
        for bs in (("Copy conversation",), ("Dismiss", "Delete conversation"), ()):
            with self.subTest(buttons=bs):
                a = self.on((name, bs)).dismiss_dialog()
                self.assertEqual((a["ok"], a["pressed"], self.pressed), (False, False, []))

    def test_the_warning_on_a_full_disk_is_dismissed_whatever_its_number(self):
        # measured on a client's DGO, 2026-12-27: it refused every start there, and stood on after 23 GB were free (DGO-3971)
        for name in ("Low disk space: 6.2 GB free", "Low disk space: 900 MB free"):
            self.assertEqual(self.on((name, ("Manage storage", "Dismiss"))).dismiss_dialog(), {"ok": True, "closed": name})
            self.assertEqual(self.pressed, ["Dismiss"])
        for name, bs in (("Low disk space: 6.2 GB free", ("Manage storage",)),
                         ("Low disk space: 6.2 GB free", ("Dismiss", "Delete files")),
                         ("Low disk space: delete everything", ("Manage storage", "Dismiss"))):
            with self.subTest(name=name, buttons=bs):
                a = self.on((name, bs)).dismiss_dialog()
                self.assertEqual((a["ok"], a["pressed"], self.pressed), (False, False, []))

    def test_the_notice_of_a_newer_model_is_closed_and_never_undone(self):
        # its words read in Examplen's office, 2026-12-29: it refused every start there until its «×» was clicked (DGO-4742)
        name = "Switched “Ready” to Opus 5.6, the newer version of Opus 5.5."
        for x in ("Dismiss", "Close"):
            with self.subTest(x=x):
                self.assertEqual(self.on((name, ("Undo", x))).dismiss_dialog(), {"ok": True, "closed": name})
                self.assertEqual(self.pressed, [x])
        for n, bs in ((name, ("Undo",)), (name, ("Undo", "")), (name, ("Undo", "Dismiss", "Close")),
                      (name, ("Upgrade", "Dismiss")), ("Switched “Ready” to Opus 5.6", ("Undo", "Dismiss"))):
            with self.subTest(name=n, buttons=bs):
                a = self.on((n, bs)).dismiss_dialog()
                self.assertEqual((a["ok"], a["pressed"], self.pressed), (False, False, []))

    def test_the_day_in_its_button_may_be_any(self):
        self.assertTrue(self.on((NAME, ("Close", "Wait until 9:00 PM"))).dismiss_dialog()["ok"])

    def test_nothing_up_is_said_so(self):
        self.assertEqual(self.on().dismiss_dialog(), {"ok": True, "closed": None})

    def test_any_other_is_its_persons(self):
        for up in ([("Trust this workspace?", ("Cancel", "Trust"))], [("Buy credits", ("Close", "Pay $95.94 now"))],
                   [(NAME + " ", ("Close", "Pay $95.94 now"))], [(NAME, ("Close", "Upgrade"))],
                   [(NAME, ("Get usage credits",))], [(NAME, ("Close", "Close"))], [(NAME, ())],
                   [(NAME, BUTTONS), ("Trust this workspace?", ("Cancel",))]):
            with self.subTest(up=up):
                a = self.on(*up).dismiss_dialog()
                self.assertEqual((a["ok"], a["pressed"], self.pressed), (False, False, []))
                self.assertEqual(a["dialog"], [n.strip() for n, _ in up])

    def test_one_that_stays_up_is_said_and_pressed_once(self):
        a = self.on((NAME, BUTTONS), deaf=True).dismiss_dialog()
        self.assertEqual((a["ok"], a["pressed"], self.pressed), (False, True, ["Close"]))

    def test_it_is_a_question_that_acts(self):
        self.assertIn("dismiss_dialog", tree.ACTS)     # (asked once, never twice; its answer kept, its line in the log)

    def test_no_word_of_a_dialog_goes_into_the_why(self):
        for up in ([("Delete «my private title»?", ("Cancel",))], [(NAME, ("my private button",))]):
            self.assertNotIn("private", self.on(*up).dismiss_dialog()["why"])   # (the log keeps the why)


class Met(unittest.TestCase):
    def setUp(self):
        self.d = d = load("drive")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        d.LOCK, d.INPUTS, d.CHOOSER, d.DIALOG_NOTE = (home.name + "/" + n for n in ("lock", "inputs", "chooser", "dialog"))
        d.chooser_over = d.clipboard_again = lambda: None
        self.asked, self.went, self.answer = [], [], {"ok": True, "closed": NAME}
        d.tree = lambda op, **k: self.asked.append(op) or self.answer
        d.new = lambda text, meta: self.went.append("new") or 0
        d.send = lambda sid, text, meta: self.went.append("send") or 0

    def call(self, *argv):
        self.d.sys = types.SimpleNamespace(stdin=io.StringIO("hello"), stderr=sys.stderr, exit=sys.exit)
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            self.d.main(list(argv))
        return json.loads(said.getvalue() or "{}")

    def met(self, ago=5.0):
        self.d.write_json(self.d.DIALOG_NOTE, {"at": time.time() - ago})

    def test_a_call_with_no_note_asks_nothing(self):
        self.call("new")
        self.assertEqual((self.asked, self.went), ([], ["new"]))

    def test_the_call_that_meets_one_notes_it_and_never_its_words(self):
        self.d.tree = lambda op, **k: {"ok": True, "menu": 0, "dialog": ["Delete «my private title»?"]}
        self.d._tree = object()
        self.assertIn("nothing clicked", self.d.covered_by())
        self.assertNotIn("private", Path(self.d.DIALOG_NOTE).read_text())
        self.assertTrue(self.d.read_json(self.d.DIALOG_NOTE)["at"])

    def test_the_next_closes_it_and_goes_on_and_the_one_after_asks_nothing(self):
        self.met()
        self.call("new")
        self.call("send", "local_a")
        self.assertEqual((self.asked, self.went), (["dismiss_dialog"], ["new", "send"]))

    def test_one_that_is_its_persons_is_locked_with_nothing_typed(self):
        self.met()
        self.answer = {"ok": False, "why": "no dialog with a known way out", "dialog": ["Trust this workspace?"], "pressed": False}
        a = self.call("new")
        self.assertEqual((a["code"], self.went), ("locked", []))
        self.assertIn("nothing was typed", a["error"])
        self.call("new")
        self.assertEqual(self.asked, ["dismiss_dialog"] * 2)   # …and it is asked again by every call while it stands

    def test_a_message_to_a_session_goes_its_way_under_one(self):
        self.met()
        self.answer = {"ok": False, "why": "no dialog with a known way out", "dialog": ["Trust this workspace?"], "pressed": False}
        self.call("send", "local_a")
        self.assertEqual(self.went, ["send"])

    def test_a_screen_not_read_just_after_one_was_seen_types_nothing(self):
        for self.answer in (None, {"ok": False, "why": "busy"}, {"ok": False, "why": "read failed twice"}):
            self.met()
            self.d._tree = False                  # (as a first question not answered leaves it)
            self.assertEqual(self.call("new")["code"], "locked")
            self.assertIsNone(self.d._tree, "the next question asks for it anew")
        self.assertEqual(self.went, [])

    def test_late_in_a_call_it_is_not_asked(self):
        self.met()
        self.d.left = lambda: 90.0
        self.assertEqual(self.call("new")["code"], "locked")
        self.call("send", "local_a")
        self.assertEqual((self.asked, self.went), ([], ["send"]))

    def test_a_screen_nobody_can_read_keeps_no_start_for_ever(self):
        self.met(ago=self.d.DIALOG_FRESH_S + 1)
        for self.answer in (None, {"ok": False, "why": "busy"}):
            self.call("new")
        self.assertEqual(self.went, ["new"] * 2)

    def test_a_note_that_cannot_be_written_is_no_failure(self):
        def full(*a):
            raise OSError(28, "No space left on device")
        self.d.write_json, self.d._tree = full, object()
        self.d.tree = lambda op, **k: {"ok": True, "menu": 0, "dialog": [NAME]}
        self.assertIn(NAME, self.d.covered_by())


if __name__ == "__main__":
    unittest.main()
