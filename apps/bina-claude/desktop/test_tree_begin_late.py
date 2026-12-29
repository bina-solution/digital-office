#!/usr/bin/env python3
"""test_tree_begin_late — a folder's menu that would be opened too late in its asker's wait is not opened (DGO-3982).

A set_folder presses nothing after its own `end` — its asker's wait less what may follow a choice — but its OPENING
press looked at no clock: begun with that end already past (a question that waited in the server's line; one behind
a cheap call that took most of its wait), it pressed its menu open, read no item in what was left («0 item(s)»),
found nothing up to close, and the menu came up after the answer and stayed. It now looks at the clock before its
FIRST press. Checked on the folder tests' own fake of the New page.
    python3 apps/bina-claude/desktop/test_tree_begin_late.py
"""
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path


def _load(name):
    ld = importlib.machinery.SourceFileLoader(name, str(Path(__file__).with_name(name + ".py")))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, ld))
    ld.exec_module(mod)
    return mod


folder = _load("test_tree_folder")


class Folder(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        self.office = os.path.join(root, "digital-office")
        os.mkdir(self.office)
        self.world = folder.World(self.office)
        self.t = folder.tree_on(self.world)
        # what set_folder keeps of its asker's wait behind a choice: the menu's own close, a close, a late dialog
        self.after = 1.5 + 2.0 + self.t.DIALOG_LATE_S + 2.0

    def test_with_less_than_a_menus_time_before_its_end_nothing_is_pressed(self):
        self.t._until = time.time() + self.after + self.t.FOLDER_MENU_S - 0.5
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual(a, {"ok": False, "why": "out of its time: nothing pressed"})
        self.assertEqual(self.world.pressed, [], "its menu was not opened")
        self.assertFalse(self.world.menu)

    def test_with_its_end_already_past_nothing_is_pressed(self):
        self.t._until = time.time() + 2.0             # (the reader's case: `end` behind the clock at the press)
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual(a, {"ok": False, "why": "out of its time: nothing pressed"})
        self.assertEqual(self.world.pressed, [])

    def test_with_a_menus_time_left_it_is_chosen_as_ever(self):
        self.t._until = time.time() + self.after + self.t.FOLDER_MENU_S + 3.0
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("pressed")], [True, self.office])
        self.assertEqual(self.world.pressed, ["Folder: Start from scratch", "digital-office"])

    def test_a_question_that_names_no_end_is_chosen_as_ever(self):
        self.t._until = None
        self.assertTrue(self.t.set_folder(self.office, page="new")["ok"])

    def test_a_folder_already_chosen_is_said_so_whatever_the_clock(self):
        self.world.choose(self.office)
        self.world.pressed.clear()
        self.t._until = time.time() + 1.0
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("already")], [True, True])
        self.assertEqual(self.world.pressed, [])


if __name__ == "__main__":
    unittest.main()
