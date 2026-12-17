#!/usr/bin/env python3
"""test_tree_openwin — open_window under an app whose bus times out: a lost «New window» PRESS is «unknown», never a plain
error, and nothing else is; an error with its menu up closes the menu by its own button; a button is never pressed twice.

Measured 2026-12-15 06:16Z on the Dell (the pop-out proof, the app under load): «atspi_error: timeout from dbind» came
back from open_window as a plain error, so the drive answered «not-opened» at once and looked for no window — a window
the press may still open is one nobody records (DGO-3303). Checked with a tree whose nodes are fakes, no app needed.
    python3 apps/bina-claude/desktop/test_tree_openwin.py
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

MORE = "More options for a session"


class Node:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


def a_tree(press_fails=None, item_fails=None, action_fails=None, missing=()):
    """open_window's world: the session's title bar with its «More options for …»; menu items «Open in», «New window».
    `press_fails`: the node whose PRESS raises (sent, its reply lost); `item_fails`: the item whose look raises;
    `action_fails`: the node whose action READ raises (nothing pressed); `missing`: items not there."""
    t = tree.Tree.__new__(tree.Tree)
    t.pressed, t.forgot = [], []

    def do_action(node, i):
        t.pressed.append(node.get_name())
        if node.get_name() == press_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
    t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
        Role=types.SimpleNamespace(TOOL_BAR=1, PUSH_BUTTON=2, MENU_ITEM=3),
        Action=types.SimpleNamespace(do_action=do_action)))
    t.r = types.SimpleNamespace(scope="MAIN", app="APP")
    t._until = None
    more, bar = Node(MORE), Node("Session tools")
    items = {n: Node(n) for n in ("Open in", "New window") if n not in missing}
    t._on_page = lambda page: {"ok": True}
    t._showing = lambda roles, root: [bar] if roles == [1] else [more]

    def item(name, timeout=6.0):
        if name == item_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
        return items.get(name)
    t._item = item

    def action(node):
        if node.get_name() == action_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
        return node, 0
    t._action = action
    t.forget = lambda: t.forgot.append(True)
    return t


class OpenWindow(unittest.TestCase):
    def test_a_lost_reply_to_the_new_window_press_is_unknown_so_the_drive_looks_for_the_window(self):
        t = a_tree(press_fails="New window")
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "unknown"})
        self.assertEqual(t.pressed, [MORE, "Open in", "New window"], "pressed once each")
        self.assertEqual(t.forgot, [True], "the nodes forgotten, as after any error")

    def test_an_error_before_the_press_is_never_unknown(self):
        """The reader: reading «New window»'s actions timing out pressed nothing — said as the error it is, the menu
        closed, never «unknown» (the drive would wait 28 s and say «pressed»)."""
        t = a_tree(action_fails="New window")
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, "Open in", MORE])

    def test_an_error_with_its_menu_up_closes_the_menu_by_its_own_button_and_stands(self):
        t = a_tree(item_fails="New window")
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, "Open in", MORE], "nothing chosen; closed by its own button, never Escape")

    def test_a_closing_press_whose_reply_is_lost_is_never_pressed_again(self):
        """The reader: the close of a refusal sat inside the try — a lost reply there was followed by a second press
        of the same button, opening the menu again."""
        t = a_tree(missing=("Open in",))
        keep = t.a.Atspi.Action.do_action
        n = [0]

        def do_action(node, i):
            n[0] += 1
            keep(node, i)
            if n[0] == 2:                          # the closing press: sent, its reply lost
                raise RuntimeError("atspi_error: timeout from dbind")
        t.a.Atspi.Action.do_action = do_action          # the real _do presses through it (the reader)
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, MORE], "the close once — never a third press")

    def test_a_close_that_fails_too_still_says_the_first_error(self):
        t = a_tree(item_fails="Open in")
        keep = t._do

        def do(node):
            if t.pressed:                          # the menu is up; its own button now times out too
                t.pressed.append(node.get_name())
                raise RuntimeError("second timeout")
            keep(node)
        t._do = do
        with self.assertRaisesRegex(RuntimeError, "timeout from dbind"):
            t.open_window("local_s")

    def test_the_way_through_is_as_before(self):
        t = a_tree()
        self.assertEqual(t.open_window("local_s"), {"ok": True, "pressed": "New window"})
        self.assertEqual(t.pressed, [MORE, "Open in", "New window"])
        self.assertEqual(t.forgot, [])


if __name__ == "__main__":
    unittest.main()
