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


CARD = "Weekly limit reached Get more usage to keep working · Resets Sat, Jan 2, 6:00 PM"


def new_page(card=True):
    """The New page as a client's app draws it (2026-12-30): the cards, «Chat mode» with the box, and the row — which meet
    the box 8 levels up, not 7. The limit's card in its five pieces, its title one level deeper than the rest."""
    root = N("region", N("main"))
    if card:
        body = N("body", N("card", root))
        N("Weekly limit reached", N("title", body), static=True)
        for t in ("Get more usage to keep working", "·", "Resets", "Sat, Jan 2, 6:00 PM"):
            N(t, body, static=True)
    N("Use caution before running this prompt.", N("caution", root), static=True)
    typed = N("typed", root)
    N("Chat mode", N("mode", typed), static=True)
    chain = typed
    for _ in range(6):
        chain = N("section", chain)
    box = N("box", chain)
    BOX_TEXT.parent = box
    box.kids.append(BOX_TEXT)
    button = N("Model: Opus 5.6 Medium", N("row", root))
    return box, button


class NewPage(unittest.TestCase):
    def tree(self, *a):
        box, button = new_page(*a)
        t = tree_on(box)
        t.a.Atspi.StateType.VISIBLE, self.asked = "visible", []
        t.a.rule = lambda roles, states: self.asked.append(states)
        t._new, t.r.row = True, [(N("Add"), "Add"), (button, button.name)]
        return t

    def test_the_limits_card_is_one_line_with_its_reset(self):
        t = self.tree()
        self.assertIn(CARD, t._dock())
        self.assertEqual(self.asked, [["visible"]], "a card above the window's edge is read too")
        self.assertIn(CARD, t._dock(), "…and from the kept region")

    def test_the_pages_cards_are_in_the_strip_and_with_no_limit_no_word_of_one(self):
        got = self.tree(False)._dock()
        self.assertEqual(got, ["Use caution before running this prompt.", "Chat mode"])

    def test_a_sessions_region_is_never_the_new_pages_though_the_box_is_one(self):
        t = self.tree()
        t._new = False                             # a session's page: its row was not read, so 7 up — and kept
        row, t.r.row = t.r.row, None
        self.assertEqual(t._dock(), ["Chat mode"])
        t._new, t.r.row = True, row
        self.assertIn(CARD, t._dock())

    def test_a_card_not_answered_is_a_strip_not_read(self):
        t = self.tree()
        real = t._asked

        def asked(read, nothing=("", None), **kw):
            got = real(read, nothing, **kw)
            if got and isinstance(got, list) and getattr(got[0], "name", "") == "Weekly limit reached" and len(got) == 5:
                raise RuntimeError("not answered")
            return got
        t._asked = asked
        self.assertIsNone(t._dock(), "never a limit whose reset nobody read")

    def test_a_region_read_with_no_row_is_not_kept(self):
        t = self.tree()
        row, t.r.row = t.r.row, None
        self.assertEqual(t._dock(), ["Chat mode"], "7 up is inside the cards")
        t.r.row = row
        self.assertIn(CARD, t._dock())

    def test_a_sessions_row_meets_the_box_where_its_strip_does(self):
        box = page(["Approaching weekly limit"], ["You've hit your weekly limit"])   # measured 2026-12-30: the row at 7 too
        t, region = tree_on(box), box
        for _ in range(tree_mod.Tree.DOCK_UP):
            region = region.get_parent()
        N("main", None).kids.append(region)
        button = N("Model: Opus 5.6 High", N("row", region))
        t.r.row = [(button, button.name)]
        got = t._dock()
        self.assertIs(t._dock_of[1], region)
        self.assertIn("Approaching weekly limit", got)
        self.assertNotIn("You've hit your weekly limit", got, "the transcript's, never the strip's")

    def test_a_title_with_no_reset_beside_it_is_said_as_it_is(self):
        box = page(["Weekly limit reached"])
        self.assertIn("Weekly limit reached", tree_on(box)._dock())


class RowInView(unittest.TestCase):
    """The New page's cards push the row below the window's edge: VISIBLE, not SHOWING (2026-12-30: y=833 of 768)."""
    def tree(self, shows_after=True, uri="https://claude.ai/epitaxy", row=("Add", "Send", "Folder: office", "Model: Opus 5.6 Medium")):
        t, me = tree_on(None), self
        me.shown, me.scrolled, me.reads = 2, [], 0
        t.a.Atspi.StateType.VISIBLE, t.a.Atspi.ScrollType = "visible", types.SimpleNamespace(ANYWHERE="anywhere")

        class B(N):
            def get_state_set(self):
                return types.SimpleNamespace(contains=lambda s: s == "showing" and row.index(self.name) < me.shown)

            def scroll_to(self, how):
                me.scrolled.append((self.name, how))
                me.shown = len(row) if shows_after else me.shown
                return True
        buttons = [B(n) for n in row]

        def read(count):
            me.reads += 1
            return {"page": "Claude", "composer": {"focused": True, "placeholder": ""},
                    "buttons": [{"name": n} for n in row[:me.shown]]}
        t.a.buttons_after = lambda page, box, count, states=None: buttons if states == ["visible"] else buttons[:me.shown]
        t.r = types.SimpleNamespace(read=read, page="page", box="box", error="")
        t._scope = lambda frame, title: None
        t._asked = lambda f, nothing=None: f()
        t.uri, t.text, t._reads_dock, t.ROW_VIEW_S = (lambda: uri), (lambda: "hi"), False, 0.0
        return t

    def test_a_row_below_the_edge_is_shown_and_read_again(self):
        st = self.tree().state("new")
        self.assertEqual(self.scrolled, [("Model: Opus 5.6 Medium", "anywhere")])
        self.assertEqual([st["ok"], st["page_ok"], st["buttons"][-1], self.reads], [True, True, "Model: Opus 5.6 Medium", 2])

    def test_a_row_that_shows_is_never_scrolled(self):
        t = self.tree()
        self.shown = 4
        self.assertEqual([t.state("new")["ok"], self.scrolled, self.reads], [True, [], 1])

    def test_no_other_page_is_moved(self):
        self.tree(uri="https://claude.ai/epitaxy/local_1").state("new")
        self.assertEqual(self.scrolled, [])
        self.tree().state("local_1")
        self.assertEqual(self.scrolled, [], "a question of a session never moves the New page")

    def test_a_page_with_no_such_button_or_that_does_not_scroll_reads_as_it_did(self):
        for how in ({"row": ("Add", "Send")}, {"shows_after": False}):
            st = self.tree(**how).state("new")
            self.assertEqual([st["ok"], st["buttons"], self.reads], [True, ["Add", "Send"], 1])

    def test_a_page_that_does_not_scroll_is_not_asked_at_every_poll(self):
        t = self.tree(shows_after=False)
        for _ in range(4):
            t.state("new")
        self.assertEqual(len(self.scrolled), 1)


if __name__ == "__main__":
    unittest.main()
