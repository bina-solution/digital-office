#!/usr/bin/env python3
"""test_drop_files — a refused message's own files leave the composer, and nobody else's (DGO-3982).

    python3 apps/bina-claude/desktop/test_drop_files.py
"""
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_known_dialog import Node, tree          # noqa: E402 — the tree by its path, and its fake node

MINE, HIS = "698f7bed-attach-check", "budget 2027"


class Drop(unittest.TestCase):
    def on(self, *files, deaf=False, page="ok"):
        """A composer with these files before its box, each a button of its name and its «Remove»."""
        def buttons():
            return [Node("push", n) for f in self.files for n in (f, "Remove " + f)]
        self.files, self.pressed, self.now = list(files), [], 100.0
        root = types.SimpleNamespace(get_parent=lambda: root,
                                     get_matches_to=lambda box, rule, order, way, limit, count, traverse: buttons())
        t = tree.Tree.__new__(tree.Tree)
        t.a = types.SimpleNamespace(
            Atspi=types.SimpleNamespace(Role=types.SimpleNamespace(PUSH_BUTTON="push"),
                                        StateType=types.SimpleNamespace(SHOWING="showing"),
                                        CollectionSortOrder=types.SimpleNamespace(CANONICAL="c"),
                                        CollectionTreeTraversalType=types.SimpleNamespace(INORDER="i")),
            rule=lambda roles, states: (roles, states))
        t.r = types.SimpleNamespace(box=types.SimpleNamespace(get_parent=lambda: root))
        t._asked = lambda read, nothing=None: read()
        t._until = 110.0
        t._on_page = lambda p, *a: {"ok": page == "ok", "why": page, "text": "never handed on"}

        def do(node):
            self.pressed.append(node.name)
            if not deaf:
                self.files.remove(node.name[len("Remove "):])
        t._do = do
        clock = types.SimpleNamespace(time=lambda: self.now, sleep=lambda s: setattr(self, "now", self.now + s))
        was, tree.time = tree.time, clock
        self.addCleanup(setattr, tree, "time", was)
        return t

    def test_its_own_goes_and_his_stays(self):
        t = self.on(HIS, MINE)
        self.assertEqual(t.drop_files([MINE + ".txt"], "local_a"), {"ok": True, "gone": 1, "left": []})
        self.assertEqual((self.pressed, self.files), (["Remove " + MINE], [HIS]))

    def test_twice_there_twice_gone_and_the_ending_shown_or_not(self):
        t = self.on(MINE, MINE + ".txt")
        self.assertEqual(t.drop_files([MINE + ".txt"])["gone"], 2)
        self.assertEqual(self.files, [])

    def test_a_name_the_door_did_not_give_is_never_looked_for(self):
        for names in ([HIS], ["budget 2027.txt"], [""], [None], None, ["698f7bed"]):
            t = self.on(HIS, MINE)
            self.assertEqual(t.drop_files(names)["gone"], 0)
            self.assertEqual(self.pressed, [])

    def test_a_button_that_does_nothing_is_not_pressed_for_ever(self):
        t = self.on(MINE, deaf=True)
        got = t.drop_files([MINE + ".txt"])
        self.assertFalse(got["ok"])
        self.assertEqual(len(self.pressed), 2)
        self.assertLessEqual(self.now, 110.0)

    def test_a_button_of_another_name_is_said_and_never_pressed(self):
        t = self.on("0a1b2c3d-another call's")
        self.assertEqual(t.drop_files([MINE + ".txt"]), {"ok": False, "gone": 0, "left": [], "why": "no button names it"})
        self.assertEqual(self.pressed, [])

    def test_a_name_with_a_direction_mark(self):
        t = self.on("698f7bed-\u05ea\u05d5\u05db\u05e0\u05d9\u05ea")
        self.assertTrue(t.drop_files(["698f7bed-\u200f\u05ea\u05d5\u05db\u05e0\u05d9\u05ea.pdf"])["ok"])

    def test_another_page(self):
        t = self.on(MINE, page="page")
        self.assertEqual(t.drop_files([MINE + ".txt"], "local_a"), {"ok": False, "why": "page", "gone": 0})
        self.assertEqual(self.pressed, [])

    def test_it_is_a_question_of_the_tree_that_acts(self):
        self.assertIn("drop_files", tree.ACTS)


if __name__ == "__main__":
    unittest.main()
