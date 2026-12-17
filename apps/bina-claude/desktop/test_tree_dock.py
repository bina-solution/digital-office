#!/usr/bin/env python3
"""test_tree_dock — desktop/tree's `dock`: the strip just above the composer, where the app puts its banners (DGO-3091).

Measured on the Dell 2026-12-14 17:5xZ: the banner and the composer box meet 7 levels above the box; there the banner
comes right before the box in page order, after the transcript, whose last lines are read with it. A text that speaks of
a «limit» inside a MESSAGE (an ancestor below that region holding a «You said: …» / «Claude responded: …» label) is the
transcript's — a refusal the CLI wrote, or a session quoting the banner — never a banner. A strip that cannot be read is
None, never «no banner». Checked against fake nodes.
    python3 apps/bina-claude/desktop/test_tree_dock.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_tl = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _tl))
_tl.exec_module(tree_mod)


class N:
    """A node: its name, its parent, the static texts under it in page order (itself included when it is one)."""
    def __init__(self, name="", parent=None, static=False):
        self.name, self.parent, self.static, self.kids = name, parent, static, []
        if parent is not None:
            parent.kids.append(self)

    def get_name(self):
        return self.name

    def get_parent(self):
        return self.parent

    def statics(self):
        out = [self] if self.static else []
        for k in self.kids:
            out += k.statics()
        return out

    def get_matches(self, rule, order, count, traverse):
        s = self.statics()
        return s[:count] if count else s

    def get_matches_to(self, node, rule, order, tree, limit_scope, count, traverse):
        s = [x for x in self.statics() if x is not node]
        before = s[:s.index(BOX_TEXT)] if BOX_TEXT in s else s
        return before[-count:]


BOX_TEXT = N("the box's own text", static=True)


def page(strip_texts, last_message_texts=()):
    """The region 7 up from the box: a transcript (one message: its label, its texts), the strip, the composer."""
    root = N("region")
    transcript = N("transcript", root)
    msg = N("message", transcript)
    N("Claude responded: hi", msg, static=True)
    for t in last_message_texts:
        N(t, msg, static=True)
    strip = N("strip", root)
    for t in strip_texts:
        N(t, strip, static=True)
    chain = root
    for _ in range(6):                             # the box is 7 below the region
        chain = N("section", chain)
    box = N("box", chain)
    BOX_TEXT.parent = box
    box.kids.append(BOX_TEXT)
    return box


def tree_on(box):
    t = tree_mod.Tree.__new__(tree_mod.Tree)
    t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
        Role=types.SimpleNamespace(STATIC="static"), StateType=types.SimpleNamespace(SHOWING="showing"),
        CollectionSortOrder=types.SimpleNamespace(CANONICAL=0), CollectionTreeTraversalType=types.SimpleNamespace(INORDER=0)),
        rule=lambda roles, states: None)
    t.r = types.SimpleNamespace(box=box)
    return t


class Dock(unittest.TestCase):
    def test_a_banner_in_the_strip_is_read(self):
        got = tree_on(page(["Over 90% of your 5-hour limit used · Resets 7:10 PM"]))._dock()
        self.assertIn("Over 90% of your 5-hour limit used · Resets 7:10 PM", got)

    def test_the_same_words_in_a_message_are_the_transcripts_never_a_banner(self):
        box = page([], ["You've hit your 5-hour limit · resets 7:10pm", "Approaching 5-hour limit"])
        got = tree_on(box)._dock()
        self.assertNotIn("You've hit your 5-hour limit · resets 7:10pm", got)
        self.assertNotIn("Approaching 5-hour limit", got)
        self.assertIn("Claude responded: hi", got, "the transcript's other lines stay — harmless, and said")

    def test_a_strip_that_cannot_be_read_is_none_never_no_banner(self):
        lonely = N("box")                          # no region 7 up
        self.assertIsNone(tree_on(lonely)._dock())

        class Gone(N):
            def get_matches_to(self, *a):
                raise RuntimeError("a node gone mid-read")
        root = Gone("region")
        chain = root
        for _ in range(6):
            chain = N("section", chain)
        self.assertIsNone(tree_on(N("box", chain))._dock())


if __name__ == "__main__":
    unittest.main()
