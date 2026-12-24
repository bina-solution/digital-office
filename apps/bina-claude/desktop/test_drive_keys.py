#!/usr/bin/env python3
"""test_drive_keys — no key and no click goes into an app that did not answer the tree (DGO-3982).

The app kills its own page when the page does not answer it («Main webview is unresponsive, will kill it», its
main.log) and loads it again, 24–103 s each time. On the HP, 2026-12-23 22:39–23:53Z, it did so 12 times in 80
minutes, 11 of them within 50 s of a question the tree was not answered — after which fill() went the clipboard's
way: a click by measure, select-all and a copy, twice, a paste. Run: python3 test_drive_keys.py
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
TAKE_BACK = drive.take_back

SID, TEXT = "local_s", "DGO-3982 — ענה רק: ok"
SLOW = "read failed twice: the app answered one call only after 3.0 s — nothing else was asked of it"
NOTHING = "nothing is pressed in an app that is not answering"
OTHER = {"ok": False, "why": "not yet", "text": "other words", "send": True, "page_ok": True}


class Base(unittest.TestCase):
    """The drive's own tree() over a server that answers what the test says: `_tree_late` is set as in a real call."""

    def setUp(self):
        p = mock.patch.object(drive.time, "sleep", lambda s: None)
        p.start()
        self.addCleanup(p.stop)
        self.fresh()

    def fresh(self):
        self.answers, self.asked, self.keys, self.clicks, self.copies = {}, [], [], 0, 0
        self.box = ""
        drive._tree = types.SimpleNamespace(ask=self.ask)
        drive._tree_answered = drive._tree_silent = drive._tree_late = False
        drive._copy_silent = drive._out_of_time = drive._resumes = False
        drive._frame, drive._focus_asks, drive._link_read, drive.typed = None, 0, False, False
        drive.records = lambda: {SID: {"title": "s", "cliSessionId": "c"}}
        drive.LEFT = os.path.join(tempfile.mkdtemp(), "left")
        self.clock = 50.0                                     # the call's time left: every look at it costs a little
        drive.left = self.left
        drive.press, drive.clip_get, drive.clip_set = self.press, (lambda: b""), (lambda data: None)
        drive.click_composer, drive.selection, drive.read_back = self.click, self.selection, self.read_back
        drive.toasts_closed = lambda: False
        drive.take_back = lambda *a, **kw: self.fail("a text was taken back by keys")

    def left(self):
        self.clock -= 0.25
        return self.clock

    def ask(self, op, **kw):
        self.asked.append(op)
        a = self.answers.get(op, {"ok": False, "why": SLOW})
        return a(kw) if callable(a) else a

    def press(self, *keys, settle=0.3):
        self.keys.extend(keys)

    def click(self):
        self.clicks += 1

    def selection(self, want=None):
        self.copies += 1
        return self.box

    def read_back(self, want=None, patience=None):
        self.copies += 1
        return self.box, True

    def untouched(self, keys=()):
        self.assertEqual((self.keys, self.clicks, self.copies), (list(keys), 0, 0),
                         "no key, no click by measure, no copy through the clipboard")


class AnAppThatDidNotAnswerTheTree(Base):
    def test_a_links_text_not_read_is_refused_with_nothing_pressed(self):
        drive.typed = True                                    # (new(): the link it followed may have filled the box)
        why = drive.fill(TEXT, True)
        self.assertIn("the composer the link filled was not read", why)
        self.assertIn(NOTHING, why)
        self.assertIn("answered one call only after 3.0 s", why, "…and it names what the tree said")
        self.untouched()
        self.assertTrue(drive.typed, "the link's text may be in the box: it stays `left`")

    def test_such_a_start_ends_on_the_trees_word(self):
        drive._resumes, drive.typed, self.clock = True, True, 140.0
        self.assertIn(NOTHING, drive.fill(TEXT, True))
        self.assertTrue(drive._tree_late and drive.app_unheard(), "the tree's last word was no verdict")
        self.assertTrue(drive.ends_late(), "…so the New page is left as it was reached")
        self.untouched()

    def test_a_message_whose_focus_was_not_answered_is_refused_with_nothing_pressed(self):
        why = drive.fill(TEXT, False, SID)
        self.assertIn("the composer was not read", why)
        self.assertIn(NOTHING, why)
        self.untouched()
        self.assertFalse(drive.typed, "nothing was pasted: the message may be sent again")
        self.assertFalse(drive.left_text(SID), "…and nothing was noted as resting")

    def test_every_word_of_no_verdict_is_held_so(self):
        for word in ("busy", "late", "unknown", "Error: atspi_error: timeout from dbind (1)", "out of its time: 12 s",
                     "read failed twice: a read of the app was not answered", "TimeoutError: timed out",
                     "read failed twice: the app's tree holds no page yet (1 of 3 button(s) showing) — whether its "
                     "composer is there is not known"):
            self.fresh()
            self.answers = {"focus": {"ok": False, "why": word}}
            self.assertIn(NOTHING, drive.fill(TEXT, False, SID), word)
            self.untouched()

    def test_a_server_that_is_gone_after_it_answered_in_this_call_is_the_app_not_answering(self):
        for gone in (None, {"ok": False, "why": "bus"}, {"ok": False, "why": "app"}):
            self.fresh()
            drive._tree_answered = True                       # an earlier question of this call was answered
            self.answers = {"focus": gone}
            self.assertIn(NOTHING, drive.fill(TEXT, False, SID), gone)
            self.untouched()

    def test_a_tree_that_answered_and_then_went_silent_after_the_paste(self):
        # the focus was answered and the text pasted; then the server said nothing at all — a tree that DID answer in
        # this call is here, and its silence is the app's: no second paste by the clipboard's way beside the first
        self.answers = {"focus": {"ok": True, "focused": True, "page_ok": True, "text": "\n"}, "wait": None}
        self.clock = 120.0
        why = drive.fill(TEXT, False, SID)
        self.assertIn(NOTHING, why)
        self.untouched(keys=("End", "ctrl+v"))
        self.assertTrue(drive.typed, "pasted: it may rest in the box")
        self.assertEqual(drive.left_text(SID), TEXT, "…and the record names it")

    def test_a_tree_turned_off_late_after_it_went_silent_is_not_a_dgo_without_a_tree(self):
        # the second reader: silent at its last question with little of the call left, tree() puts no more questions
        # and turns itself off — «no tree» to every caller, and a link's fill began at once with select-all and a copy
        drive._tree, drive._tree_answered, drive._tree_silent, drive._tree_late = False, True, True, False
        drive.typed = True
        self.assertIn(NOTHING, drive.fill(TEXT, True))
        self.untouched()
        self.assertEqual(self.asked, [], "…and nothing more was asked of it either")


class AnAppThatAnswers(Base):
    def test_a_box_the_tree_read_with_other_text_goes_the_clipboards_way_as_ever(self):
        # a verdict: the tree read the box and this call cannot use what it holds — the app is answering
        self.answers = {"wait": OTHER}
        self.box = TEXT
        self.assertIsNone(drive.fill(TEXT, True))
        self.assertGreaterEqual(self.copies, 1, "read back through the clipboard")
        self.assertEqual(self.keys, ["End"])

    def test_no_verdict_at_an_earlier_question_is_not_this_ones(self):
        drive._tree_late = True
        self.answers = {"wait": OTHER}
        self.box = TEXT
        self.assertIsNone(drive.fill(TEXT, True))
        self.assertGreaterEqual(self.copies, 1)

    def test_a_dgo_whose_app_has_no_tree_goes_the_clipboards_way_as_ever(self):
        for never in (None, {"ok": False, "why": "bus"}):     # never answered in this call: not here
            self.fresh()
            drive._tree = types.SimpleNamespace(ask=lambda op, **kw: never)
            self.assertIsNotNone(drive.fill(TEXT, False, SID))   # (the fake box gives nothing back: its own refusal)
            self.assertGreaterEqual(self.clicks, 1, "the click by measure, as before")
            self.assertIn("ctrl+v", self.keys)
            self.assertFalse(drive._tree, "off for the rest of the call")
            self.assertFalse(drive.app_unheard())

    def test_no_tree_from_the_start(self):
        drive._tree = False
        self.assertIsNotNone(drive.fill(TEXT, False, SID))
        self.assertGreaterEqual(self.clicks, 1)


class TakingATextBack(Base):
    """A refusal's undo (take_back) — the second reader: after fill refused «nothing is pressed», its caller's undo
    went on with a click by measure, a copy and End."""

    def fresh(self):
        super().fresh()
        drive.take_back = TAKE_BACK

    def test_an_app_that_did_not_answer_is_not_clicked_or_copied_from(self):
        self.assertIs(drive.take_back(TEXT, SID), False)
        self.assertEqual(self.asked, ["focus"])
        self.untouched()

    def test_a_box_the_tree_read_otherwise_goes_the_clipboards_way_as_ever(self):
        self.answers = {"focus": {"ok": True, "focused": True, "page_ok": True, "text": "• " + TEXT}}
        self.box = "something else"
        self.assertIs(drive.take_back(TEXT, SID), False)
        self.assertEqual((self.clicks, self.copies, self.keys), (1, 1, ["End"]), "an exact copy only is cleared")

    def test_a_box_the_tree_read_with_this_text_is_emptied_by_keys(self):
        self.answers = {"focus": {"ok": True, "focused": True, "page_ok": True, "text": TEXT},
                        "wait": {"ok": True, "text": ""}}
        self.assertIs(drive.take_back(TEXT, SID), True)
        self.assertEqual((self.keys, self.clicks, self.copies), (["ctrl+a", "BackSpace"], 0, 0))

    def test_on_a_dgo_with_no_tree_it_is_the_clipboards_way(self):
        drive._tree = False
        self.box = TEXT
        drive.take_back(TEXT, SID)
        self.assertGreaterEqual(self.clicks, 1)
        self.assertIn("BackSpace", self.keys)


if __name__ == "__main__":
    unittest.main()
