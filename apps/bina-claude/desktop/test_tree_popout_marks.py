#!/usr/bin/env python3
"""test_tree_popout_marks — a pop-out session window is known by its button back to the main window, by EITHER name.

Read on the live app 2026-12-15 (claude-desktop 4.4212.0, DGO-3347's rerun): every pop-out's title bar said «Move to main
window», where the tree knew only «Open in main window» — so no pop-out was one, the ACTIVE pop-out read «window», and
every send into an idle session's own window was refused for 40 minutes. Checked with fake frames and a fake Atspi.
    python3 apps/bina-claude/desktop/test_tree_popout_marks.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree)


class Button:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


class Frame:
    def __init__(self, *names):
        self.buttons = [Button(n) for n in names]

    def get_matches(self, rule, order, count, traverse):
        return self.buttons


def tree_with_fake_atspi():
    t = tree.Tree.__new__(tree.Tree)            # no bus: only _popout is asked
    at = types.SimpleNamespace(Role=types.SimpleNamespace(PUSH_BUTTON="push"),
                               StateType=types.SimpleNamespace(SHOWING="showing"),
                               CollectionSortOrder=types.SimpleNamespace(CANONICAL="canonical"))
    t.a = types.SimpleNamespace(Atspi=at, rule=lambda roles, states: (tuple(roles), tuple(states)))
    return t


class PopoutMarks(unittest.TestCase):
    def setUp(self):
        self.t = tree_with_fake_atspi()

    def test_move_to_main_window_is_a_pop_out(self):
        self.assertTrue(self.t._popout(Frame("Close", "Minimize", "Ready, rename session", "Move to main window")))

    def test_open_in_main_window_is_a_pop_out(self):
        self.assertTrue(self.t._popout(Frame("Close", "Open in main window")))

    def test_window_options_is_a_pop_out(self):
        # the app 20.3155 and 20.10192, both windows' buttons as they were read there (2026-12-30)
        self.assertTrue(self.t._popout(Frame("Close", "Minimize", "Restore", "Show sidebar", "Back", "Forward", "Window options", "Share")))

    def test_the_main_window_is_not(self):
        self.assertFalse(self.t._popout(Frame("Close", "Hide sidebar", "Back", "New session in No folder")))
        self.assertFalse(self.t._popout(Frame("Close", "Minimize", "Restore", "Menu", "Hide sidebar", "Back", "Forward", "Share")))


class ActiveBase(unittest.TestCase):
    def setUp(self):
        self.t = tree_with_fake_atspi()
        self.t.a.Atspi.StateType.ACTIVE = "active"
        self.used = []
        self.t.r = types.SimpleNamespace(use=lambda fr, key: self.used.append(key))

    def app(self, *frames):
        self.t.r._app = lambda: types.SimpleNamespace(get_child_count=lambda: len(frames), get_child_at_index=lambda i: frames[i])


class Active(ActiveBase):
    """The active pop-out: exactly one frame saying it is active, a pop-out, titled as the session."""

    def test_one_active_ready_pop_out_is_read(self):
        self.app(Win("Claude", False, "Hide sidebar"), Win("Ready", True, "Move to main window"), Win("Ready", False, "Move to main window"))
        self.assertIsNone(self.t._choose("active", "Ready"))
        self.assertEqual(self.used, [("pop", 1, "Ready", None)])

    def test_two_frames_saying_active_are_never_read(self):
        self.app(Win("Ready", True, "Move to main window"), Win("Ready", True, "Move to main window"))
        self.assertEqual(self.t._choose("active", "Ready"), "window")
        self.assertEqual(self.used, [])

    def test_no_frame_active_is_never_read(self):
        self.app(Win("Claude", False, "Hide sidebar"), Win("Ready", False, "Move to main window"))
        self.assertEqual(self.t._choose("active", "Ready"), "window")

    def test_the_main_window_active_is_not_a_pop_out_titled_alike(self):
        self.app(Win("Ready", True, "Hide sidebar"), Win("Ready", False, "Move to main window"))
        self.assertEqual(self.t._choose("active", "Ready"), "window", "the main window is never read as a session's own")


A, B = tree.FRAME_PATH + "8324", tree.FRAME_PATH + "172"


class ByPath(ActiveBase):
    """Round 3: a pop-out asked for by its frame's own path is read only while THAT frame is the active one — every
    pop-out is titled «Ready» and sits at one place (measured), and the tree reads ACTIVE ~2 s after X does."""

    def test_its_own_frame_active_is_read(self):
        self.app(Win("Claude", False, "Hide sidebar"), Win("Ready", False, "Move to main window", path=B),
                 Win("Ready", True, "Move to main window", path=A))
        self.assertIsNone(self.t._choose(A, "Ready"))
        self.assertEqual(self.used, [("pop", 2, "Ready", A)])

    def test_a_stale_read_of_another_ready_window_is_never_taken_for_it(self):
        # the tree still on B, the pop-out used last: one active «Ready» pop-out — not A's frame
        self.app(Win("Claude", False, "Hide sidebar"), Win("Ready", True, "Move to main window", path=B),
                 Win("Ready", False, "Move to main window", path=A))
        self.assertEqual(self.t._choose(A, "Ready"), "window")
        self.assertEqual(self.used, [])

    def test_a_path_is_a_pop_out_scope_and_main_is_not(self):
        self.assertTrue(tree.pop_scope(A))
        self.assertTrue(tree.pop_scope("active"))
        self.assertFalse(tree.pop_scope(None))
        self.assertFalse(tree.pop_scope("/elsewhere/8324"))


class Frames(unittest.TestCase):
    """`frames`, READ ONLY: each window's own path, its title, whether it is a pop-out — popout() records the new one's."""
    def setUp(self):
        self.t = tree_with_fake_atspi()
        self.t.r = types.SimpleNamespace(error=None)

    def app(self, *frames):
        self.t.r._app = lambda: types.SimpleNamespace(get_child_count=lambda: len(frames), get_child_at_index=lambda i: frames[i])

    def test_each_frame_by_its_path(self):
        self.app(Win("Claude", False, "Hide sidebar", path=tree.FRAME_PATH + "1"), Win("Ready", True, "Move to main window", path=A))
        self.assertEqual(self.t.frames(), {"ok": True, "frames": [
            {"path": tree.FRAME_PATH + "1", "title": "Claude", "pop": False}, {"path": A, "title": "Ready", "pop": True}]})

    def test_a_frame_without_a_bus_path_says_none(self):
        self.app(Win("Ready", False, "Move to main window"))
        self.assertEqual(self.t.frames()["frames"][0]["path"], None)

    def test_no_app_is_said(self):
        self.t.r._app = lambda: None
        self.t.r.error = "app"
        self.assertEqual(self.t.frames(), {"ok": False, "why": "app"})

    def test_an_app_gone_mid_read_is_said_and_found_again_next_time(self):
        def gone():
            raise RuntimeError("dead object")
        self.t.r = types.SimpleNamespace(error=None, app=1, page=1, box=1, scope=1, scope_key=1,
                                         _app=lambda: types.SimpleNamespace(get_child_count=gone))
        a = self.t.frames()
        self.assertFalse(a["ok"])
        self.assertEqual([self.t.r.app, self.t.r.scope], [None, None])


class Win(Frame):
    def __init__(self, name, active, *buttons, path=None):
        super().__init__(*buttons)
        self.name, self.active = name, active
        if path:
            self.path = path                      # the bus object's own path, as Atspi gives it

    def get_name(self):
        return self.name

    def get_state_set(self):
        return types.SimpleNamespace(contains=lambda s: s == "active" and self.active)


if __name__ == "__main__":
    unittest.main(verbosity=2)
