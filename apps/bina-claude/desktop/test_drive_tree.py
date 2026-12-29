#!/usr/bin/env python3
"""test_drive_tree — the drive through the app's accessibility tree (DGO-3301), and its way back when there is none.

Measured live on the Dell 2026-12-14 (DGO-3301 notes): the composer is read by name (its paragraphs' children), «Send»
shows in its row once text arrived, it is pressed by name, and a message typed into a session mid-turn joins that turn
(steer). Checked here with a fake tree (desktop/tree's answers) and fake keys: the box is focused and read through the
tree, the text pasted once and its arrival read from the box; an owner's draft is refused untouched; Send is pressed by
name on the session's own page and never on another (nothing pressed, the text left as noted); no tree, or a tree that
did not see the text, gives the call back to the pixel and clipboard way; a busy session takes only a steer, a session
that waits on the owner not even that; and desktop/tree's client says None, starting nothing, when no server answers.

    python3 apps/bina-claude/desktop/test_drive_tree.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
drive.held_by_start, drive.note_sent, drive.unsent = lambda: None, lambda pos: None, lambda: None   # (the hold on a start sent: test_drive_sent)
OUT = drive.out   # the answer's own: Steer replaces it, and a refusal's `left` is set in it
_tl = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _tl))
_tl.exec_module(tree_mod)

SID, TEXT = "local_s", "DGO-3301 — ענה רק: ok"


class FakeTree:
    """desktop/tree's answers: a box with `text`, on the page `page` (a session's id, or "new"); a paste puts the
    clipboard in. `lost`: a press whose answer never came back."""

    def __init__(self, text="\n", page=SID, arrives=True):
        self.text, self.page, self.arrives, self.asked, self.pressed, self.lost = text, page, arrives, [], [], False

    def __call__(self, op, **kw):
        self.asked.append(op)
        page = kw.get("page")
        on_page = page is None or self.page == page
        st = {"ok": True, "page_ok": bool(page) and on_page, "text": self.text, "send": bool(drive.words(self.text)),
              "focused": True, "buttons": []}
        if op in ("focus", "wait", "press") and not on_page:
            return {"ok": False, "why": "page"}
        if op == "wait":
            return dict(st, ok=drive.words(self.text) == drive.words(kw.get("text")))
        if op == "press":
            if self.lost:
                return {"ok": False, "why": "unknown"}
            self.pressed.append(kw.get("name"))
            return {"ok": True, "pressed": kw.get("name")}
        return st


class Keys:
    def __init__(self, t):
        self.t, self.keys, self.clip = t, [], b""

    def press(self, *keys, settle=0.3):
        self.keys.extend(keys)
        if "ctrl+v" in keys and self.t.arrives:
            self.t.text = self.clip.decode()

    def clip_set(self, data):
        self.clip = data


class TreeWay(unittest.TestCase):
    def setUp(self):
        self.t, drive.typed, drive.pressed = FakeTree(), False, False
        self.k = Keys(self.t)
        drive.tree, drive.press, drive.clip_set = self.t, self.k.press, self.k.clip_set
        drive.records = lambda: {SID: {"title": "s", "cliSessionId": "c"}}
        drive.LEFT = os.path.join(tempfile.mkdtemp(), "left")
        drive._tree = True

    def test_the_box_is_focused_filled_and_read_through_the_tree(self):
        self.assertIsNone(drive.tree_fill(TEXT, False, SID))
        self.assertEqual(self.t.asked, ["focus", "wait"], "focused and read by name — no click, no copy")
        self.assertEqual(self.k.keys, ["End", "ctrl+v"], "pasted once")
        self.assertTrue(drive.typed)

    def test_an_owners_draft_is_refused_untouched(self):
        self.t.text = "a draft of the owner's"
        self.assertEqual(drive.tree_fill(TEXT, False, SID),
                         "the composer is not empty (a draft of the owner's, or the click did not land in it)")
        self.assertEqual(self.k.keys, [], "nothing pressed into his box")

    def test_its_own_leftover_is_replaced_not_added_to(self):
        self.t.text = TEXT
        drive.note_left(SID, TEXT)
        self.assertIsNone(drive.tree_fill(TEXT, False, SID))
        self.assertEqual(self.k.keys, ["ctrl+a", "ctrl+v"])

    def test_a_text_the_tree_did_not_see_arrive_goes_back_to_fill(self):
        self.t.arrives = False
        self.assertIs(drive.tree_fill(TEXT, False, SID), False, "fill's own read-back decides")

    def test_no_tree_is_the_old_way(self):
        drive.tree = lambda op, **kw: None
        self.assertIs(drive.tree_fill(TEXT, False, SID), False)

    def test_another_page_is_refused_never_filled_the_pixel_way(self):
        self.t.page = "local_other"                # same title or not: the page's URI names another session
        self.assertIn("another page", drive.tree_fill(TEXT, False, SID))
        self.assertEqual(self.k.keys, [], "nothing pasted there")

    def test_the_new_page_is_checked_too(self):
        # the app still shows a session whose box holds the same words (an earlier refused send): never sent there
        self.t.text = TEXT
        self.assertIn("another page", drive.tree_fill(TEXT, True, None), "the New page's wait on a session's page")
        self.assertIn("another page", drive.enter(None))
        self.assertEqual(self.t.pressed, [])
        self.t.page = "new"
        self.assertIsNone(drive.tree_fill(TEXT, True, None))
        self.assertIsNone(drive.enter(None))
        self.assertEqual(self.t.pressed, ["Send"])

    def test_a_text_with_a_direction_mark_is_sent_though_the_box_gives_it_back_without(self):
        # DGO-3349, 10:25Z: the pool's brief begins with U+200E; the New page's box held all of it but gave it back
        # without the mark, and the drive refused it as not its own — «left-in-composer», Send never pressed
        brief = "‎A session the office opened in advance (DGO-3349): … ready (f0bbbe35)"
        self.t.page, self.t.text = "new", brief[1:]
        self.assertIsNone(drive.tree_fill(brief, True, None))
        self.assertIsNone(drive.enter(None))
        self.assertEqual(self.t.pressed, ["Send"])

    def test_a_press_whose_answer_was_lost_is_never_followed_by_return(self):
        self.t.lost = True
        self.assertIsNone(drive.enter(SID))
        self.assertEqual([self.k.keys, drive.pressed], [[], True], "it may have sent: the transcript decides")

    def test_send_is_pressed_by_name_on_its_own_page_only(self):
        self.assertIsNone(drive.enter(SID))
        self.assertEqual([self.t.pressed, self.k.keys], [["Send"], []], "Send by name, no Return")
        self.t.page, self.t.pressed, drive.pressed = "another", [], False
        drive.note_left(SID, TEXT)
        why = drive.enter(SID)
        self.assertIn("another page", why)
        self.assertEqual([self.t.pressed, self.k.keys, drive.pressed], [[], [], False], "nothing pressed anywhere")
        self.assertEqual(drive.resting_text(SID), TEXT, "the text is still known as resting in its box")

    def test_without_the_tree_enter_is_return(self):
        drive.tree, drive._tree = (lambda op, **kw: None), False
        self.assertIsNone(drive.enter(SID))
        self.assertEqual(self.k.keys, ["Return"])


class Steer(unittest.TestCase):
    def setUp(self):
        drive.out = lambda ok, **kw: kw.get("code")

    def at(self, st):
        drive.status = lambda sid: (st, "a question" if st == "waiting" else None)

    def test_a_busy_session_takes_only_a_steer(self):
        self.at("busy")
        self.assertEqual(drive.not_idle(SID), "busy")
        self.assertIsNone(drive.not_idle(SID, steer=True))

    def test_a_session_that_waits_on_the_owner_takes_nothing(self):
        self.at("waiting")
        self.assertEqual(drive.not_idle(SID, steer=True), "waiting")

    def test_an_idle_session_takes_either(self):
        self.at("idle")
        self.assertEqual([drive.not_idle(SID), drive.not_idle(SID, steer=True)], [None, None])


class Client(unittest.TestCase):
    def test_no_server_and_none_started_is_none(self):
        tree_mod.SOCK = os.path.join(tempfile.mkdtemp(), "none.sock")
        tree_mod.start = lambda: False
        self.assertIsNone(tree_mod.ask("state", page=SID))

    def test_a_press_sent_and_not_answered_is_unknown_and_never_asked_again(self):
        asked, starts = [], []

        def lost(req, timeout):
            asked.append(timeout)
            raise TimeoutError("timed out")
        keep = tree_mod._once, tree_mod.start
        tree_mod._once, tree_mod.start = lost, (lambda: starts.append(1) or True)
        try:
            self.assertEqual(tree_mod.ask("press", name="Send", page=SID), {"ok": False, "why": "unknown"})
            self.assertEqual([len(asked), starts], [1, []], "one ask, no second server")
            asked.clear()
            tree_mod.ask("wait", text="x", page=SID, timeout=2.5)
            # TEST CHANGED (DGO-3960, 2026-12-22): a read waits READ_GRACE past its own timeout, not 4 s
            self.assertEqual(asked[0], 2.5 + tree_mod.READ_GRACE, "the socket waits the wait's own timeout and READ_GRACE more")
        finally:
            tree_mod._once, tree_mod.start = keep

    def test_the_page_is_named_by_its_uri_exactly(self):
        import types
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        t.r = types.SimpleNamespace(error="", read=lambda row: {"page": "x", "composer": {"focused": True, "placeholder": ""},
                                                                "buttons": []},
                                    # the Reader's window scope (DGO-3303): an app with no frames — the whole app, as before
                                    _app=lambda: types.SimpleNamespace(get_child_count=lambda: 0), use=lambda frame, key: None)
        t.text = lambda: ""
        for uri, page, ok in [("https://claude.ai/epitaxy/local_s", "local_s", True),
                              ("https://claude.ai/epitaxy", "new", True), ("https://claude.ai/epitaxy/", "new", True),
                              ("https://claude.ai/settings", "new", False), ("https://claude.ai/chat/abc", "new", False),
                              ("https://claude.ai/epitaxy/local_s", "new", False),
                              ("https://claude.ai/epitaxy/local_other", "local_s", False),
                              ("https://example.com/epitaxy/local_s", "local_s", False), ("", "new", False)]:
            t.uri = lambda u=uri: u
            self.assertEqual(t.state(page)["page_ok"], ok, (uri, page))

    def test_a_press_whose_line_closed_without_an_answer_is_unknown(self):
        keep = tree_mod._once, tree_mod.start
        started = []

        def closed(req, timeout):
            raise ConnectionAbortedError("the tree closed without an answer")
        tree_mod._once, tree_mod.start = closed, (lambda: started.append(1) or True)
        try:
            self.assertEqual(tree_mod.ask("press", name="Send", page=SID), {"ok": False, "why": "unknown"})
            self.assertEqual(started, [], "never asked again through a second server")
        finally:
            tree_mod._once, tree_mod.start = keep

    def test_words_compare_as_the_drive_does(self):
        self.assertEqual(tree_mod.words("a  b\n"), drive.words("a  b\n"))
        # bidi marks are not words: a box that drops them still gives back the same words (DGO-3349)
        for marked, bare in (("‎A b (f0bbbe35)", "A b (f0bbbe35)"), ("‏שלום‏ עולם⁩", "שלום עולם")):
            self.assertEqual(tree_mod.words(marked), drive.words(bare))
            self.assertEqual(drive.words(marked), drive.words(bare))


class Node:
    """An accessible node of the composer: its role, its name, its children (as Atspi gives them)."""

    def __init__(self, role, name="", kids=()):
        self.role, self.name, self.kids = role, name, list(kids)

    def get_role(self):
        return self.role

    def get_name(self):
        return self.name

    def get_child_count(self):
        return len(self.kids)

    def get_child_at_index(self, i):
        return self.kids[i]


def para(*words):
    return Node("paragraph", kids=[Node("static", w) for w in words])


def item(mark, *paras):
    return Node("list item", kids=[Node("static", mark)] + list(paras))


class ListRead(unittest.TestCase):
    """DGO-3538, msg 5235: the app shows «1. …» after an empty line as a numbered list — measured on the HP 2026-12-16
    (entry → list → list item → static «1. » + paragraph → static words). The box's words are read through it."""

    TYPED = "בדיקה\n  · ED 17:18: היי אופוס\n\n1. Answer him in Hebrew.\n2. Use `./dgo …` first.\nThe rule of a lane:"

    def box(self):
        return Node("entry", "Prompt", [
            para("בדיקה"), para("  · ED 17:18: היי אופוס"), para(),
            Node("list", kids=[item("1. ", para("Answer him in Hebrew.")),
                               item("2. ", para("Use `./dgo ...` first."), para("The rule of a lane:"))])])

    def tree_on(self, box):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Role=types.SimpleNamespace(LIST="list", LIST_ITEM="list item")))
        t.r = types.SimpleNamespace(box=box)
        return t

    def test_a_numbered_list_is_read_with_its_markers(self):
        got = self.tree_on(self.box()).text()
        self.assertEqual(tree_mod.words(got), tree_mod.words(self.TYPED), "the box holds the text as it was typed")

    def test_the_old_read_missed_it(self):
        # what msg 5235's Send read: the paragraphs before the list, the list itself «»
        box = self.box()
        old = "\n".join("".join(k.get_name() for k in p.kids) for p in box.kids)
        self.assertNotEqual(tree_mod.words(old), tree_mod.words(self.TYPED))
        self.assertNotIn("Answer", old)

    def test_paragraphs_alone_read_as_before(self):
        box = Node("entry", "Prompt", [para("שלום ", "עולם"), para(), para("ok")])
        self.assertEqual(self.tree_on(box).text(), "שלום עולם\n\nok")


class TakeBack(unittest.TestCase):
    """A refused start's text out of the New page's box (DGO-3538): read and emptied by name; never a box that is not
    exactly its text, never another page's. msg 5235's brief rested on the New page because the clipboard's copy of a
    list is not the text as typed."""

    def setUp(self):
        self.t = FakeTree(text=TEXT, page="new")
        self.keys, self.clicks = [], []
        self.copy = None                          # what the clipboard's copy gives: the box's own text unless set

        def press(*keys, settle=0.3):
            self.keys.extend(keys)
            if "BackSpace" in keys and "ctrl+a" in self.keys:
                self.t.text, self.copy = "\n", ""
        self.patch = [mock.patch.object(drive, "tree", self.t), mock.patch.object(drive, "press", press),
                      mock.patch.object(drive, "click_composer", lambda: self.clicks.append("click")),
                      mock.patch.object(drive, "read_back", lambda want=None, patience=None: (
                          self.t.text if self.copy is None else self.copy, True))]
        for p in self.patch:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patch])

    def test_its_own_text_is_taken_back_by_name(self):
        self.assertTrue(drive.take_back(TEXT))
        self.assertEqual(self.keys, ["ctrl+a", "BackSpace"])
        self.assertEqual(self.t.asked, ["focus", "wait"], "focused, emptied, and read empty")
        self.assertEqual(self.clicks, [], "no click: the tree is here")

    def test_a_refused_sends_text_is_taken_back_out_of_its_sessions_box(self):
        # send() refused after its paste (DGO-3244 C2): the session's own page, never the New page's (the second reader)
        self.t.page = SID
        self.assertTrue(drive.take_back(TEXT, SID))
        self.assertEqual(self.keys, ["ctrl+a", "BackSpace"])

    def test_a_box_that_is_not_its_text_is_never_cleared(self):
        self.t.text = "a draft of the owner's"
        self.assertFalse(drive.take_back(TEXT))
        self.assertNotIn("BackSpace", self.keys)
        self.assertEqual(self.t.text, "a draft of the owner's")

    def test_a_box_the_tree_reads_otherwise_goes_the_clipboards_way(self):
        # a mark the app draws for a line («•» for «- ») is not in the text: its exact copy decides (the second reader)
        self.t.text, self.copy = "• " + TEXT, TEXT
        self.assertTrue(drive.take_back(TEXT))
        self.assertEqual(self.keys[:2], ["ctrl+a", "BackSpace"])

    def test_another_page_is_never_touched(self):
        self.t.page = SID
        self.assertFalse(drive.take_back(TEXT))
        self.assertEqual((self.keys, self.clicks), ([], []))

    def test_a_refused_send_takes_its_text_back_and_says_so(self):
        import io
        import json
        from contextlib import redirect_stdout
        stubs = {"delivered_link": lambda url, want=None: True, "start_folder": lambda meta: {"ok": True},
                 "fill": lambda text, prefilled: None, "ready_to_send": lambda text, meta, mode_set=False: None,
                 "covered_by": lambda: None, "records": lambda: {}, "LEFT": os.path.join(tempfile.mkdtemp(), "left"),
                 "_tree": True, "_closed_menu": False, "typed": False, "pressed": False, "out": OUT}
        # «Send» not pressed by name with the text in the box: taken back. A box that is not exactly the text (someone's
        # line in it): never cleared — it may wait there, and the answer says so (`left`)
        for refused, box, rests in (("busy", TEXT, False), ("text", TEXT + " — and his own line", True)):
            self.t.text, self.keys[:] = box, []

            def tree(op, _r=refused, **kw):
                return {"ok": False, "why": _r} if op == "press" else self.t(op, **kw)
            buf = io.StringIO()
            with mock.patch.multiple(drive, tree=tree, **stubs), redirect_stdout(buf):
                drive.new(TEXT)
            j = json.loads(buf.getvalue().strip().splitlines()[-1])
            self.assertEqual(j["code"], "not-sent")
            self.assertEqual(bool(j.get("left")), rests, refused)
            self.assertEqual("taken back" in j["error"], not rests, j["error"])
            self.assertEqual(self.keys, ["End"] if rests else ["ctrl+a", "BackSpace"], refused)


class MarksAlone(unittest.TestCase):
    def test_a_message_of_bidi_marks_alone_is_no_text(self):
        # once words() drops the marks, a «message» of marks alone would pass the empty-text guard, an empty box would
        # read as filled, and any empty transcript line as said (the second reader, DGO-3349): refused before anything
        import io
        import json
        import sys
        from contextlib import redirect_stdout
        keep, sys.stdin, buf = sys.stdin, io.StringIO("‎ ‏"), io.StringIO()
        try:
            with redirect_stdout(buf):
                drive.main(["send", SID])
        finally:
            sys.stdin = keep
        self.assertEqual(json.loads(buf.getvalue().strip().splitlines()[-1])["code"], "no-text")


if __name__ == "__main__":
    unittest.main()
