#!/usr/bin/env python3
"""test_tree_forget — a question that fails leaves no node of the app kept for the next one.

Measured 2026-12-15 06:16Z on the Dell, the app under load: an `open_window` met «atspi_error: timeout from dbind», and
the next one, 50 s later, failed on a node kept from it («object /org/a11y/atspi/accessible/10108 does not exist»): the
server answered the error but kept every node. answer_safely (what serve() asks) now forgets them on any exception —
and asks nothing again. Checked with a tree whose reader holds fake nodes, no app needed.
    python3 apps/bina-claude/desktop/test_tree_forget.py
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


class Node:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


def kept():
    """A tree with every node kept, as after a few questions (no a11y module loaded)."""
    t = tree.Tree.__new__(tree.Tree)
    t.r = types.SimpleNamespace(app="app", page="page", box="box", scope="frame", scope_key="key")
    return t


class Forget(unittest.TestCase):
    def test_a_question_that_raises_is_said_and_every_node_forgotten(self):
        t = kept()
        asked = []

        def boom(q):
            asked.append(q)
            raise RuntimeError('atspi_error: Method "Get" … object /org/a11y/atspi/accessible/10108 does not exist')
        t.answer = boom
        a = tree.answer_safely(t, {"op": "open_window", "page": "local_s"})
        self.assertEqual(a["ok"], False)
        self.assertTrue(a["why"].startswith("RuntimeError: atspi_error"), a)
        self.assertEqual([t.r.app, t.r.page, t.r.box, t.r.scope, t.r.scope_key], [None] * 5, "nothing kept for the next")
        self.assertEqual(len(asked), 1, "never asked again: a question that may have pressed is not pressed twice")

    def test_an_answer_is_given_as_it_is_and_the_nodes_kept(self):
        t = kept()
        t.answer = lambda q: {"ok": True, "pressed": "New window"}
        self.assertEqual(tree.answer_safely(t, {"op": "open_window"}), {"ok": True, "pressed": "New window"})
        self.assertEqual(t.r.app, "app", "a question that went well keeps what it found")

    def test_a_refusal_keeps_the_nodes_too(self):
        t = kept()
        t.answer = lambda q: {"ok": False, "why": "no «More options for …» in the session's title bar"}
        self.assertEqual(tree.answer_safely(t, {"op": "open_window"})["ok"], False)
        self.assertEqual(t.r.box, "box")

    def test_a_question_that_is_not_a_dict_is_asked_as_an_empty_one(self):
        t = kept()
        seen = []
        t.answer = lambda q: seen.append(q) or {"ok": False, "why": "no such question None"}
        tree.answer_safely(t, ["not", "a", "dict"])
        self.assertEqual(seen, [{}])

    def test_forget_clears_the_at_spi_clients_cache_of_the_app_too(self):
        """The reader: a node the app no longer has can sit in the AT-SPI client's own cache, and finding the app again
        hands back the same object — so its cache is cleared, not only our hold on it."""
        t = kept()
        cleared = []
        t.r.app = types.SimpleNamespace(clear_cache=lambda: cleared.append(True))
        t.forget()
        self.assertEqual(cleared, [True])
        self.assertIsNone(t.r.app)
        t.r.app = types.SimpleNamespace(clear_cache=lambda: (_ for _ in ()).throw(RuntimeError("dead")))
        t.forget()                                     # a dead app: dropping it is enough, never a raise
        self.assertIsNone(t.r.app)

    def test_a_dialog_is_looked_for_in_the_app_found_again_after_a_forget(self):
        """The reader: `cancel_dialog` read r.app as it was — after a forget, None: an error the drive reads as «no
        dialog up». It asks the reader for the app (found again)."""
        t = tree.Tree.__new__(tree.Tree)
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Role=types.SimpleNamespace(DIALOG=1, ALERT=2, PUSH_BUTTON=3)))
        t.r = types.SimpleNamespace(app=None, error="", _app=lambda: "APP-AGAIN")
        looked = []
        t._showing = lambda roles, root: looked.append(root) or []
        self.assertIsNone(t._cancel_dialog(), "none up")
        self.assertEqual(looked, ["APP-AGAIN"])
        # one up: cancelled by its own «Cancel», and read gone — every look in the app found again, never in r.app (None)
        dialog, cancel, roots = Node("Switch model?"), Node("Cancel"), []
        up = [True]
        t._showing = lambda roles, root: roots.append(root) or ([dialog] if roles == [1, 2] and up[0] else
                                                               [cancel] if roles == [3] else [])
        t._do = lambda node: up.__setitem__(0, False)
        self.assertEqual(t._cancel_dialog(), ("Switch model?", True))
        self.assertTrue(roots and all(r in ("APP-AGAIN", dialog) for r in roots), roots)
        t.r._app = lambda: None                        # the app not found at all: said, never «none up»
        with self.assertRaises(RuntimeError):
            t._cancel_dialog()

    def test_serve_asks_through_it(self):
        src = Path(__file__).with_name("tree").read_text(encoding="utf-8")
        body = src[src.index("def serve():"):]
        self.assertIn("answer_safely(tree, q)", body)
        self.assertNotIn("tree.answer(", body, "never around it")


if __name__ == "__main__":
    unittest.main()
