#!/usr/bin/env python3
"""test_drive_earlier — a text this driver left in a box never stands in a later start's way (DGO-3982).

The HP, 2026-12-24 00:45–03:58Z: the tree read the New page's box 16 times, and 16 times it held ANOTHER start's
text — a link fills only an EMPTY box. Whose text it was got asked of the clipboard alone (keys a slow app does not
answer), and the driver's record named only the NEWEST text noted for the place: each failed start's own, which never
got into the box. So the text that really rested there was in no record, «a draft of the owner's» to every start.

Two rules, checked here against a fake box:
  · the record keeps a MARK (a digest, never the words) of every text a note replaced, until the box is SEEN without
    it — Return, the box read holding exactly one text, or emptied by the driver and read empty;
  · a start whose link met one of the driver's own texts pastes over it by name — the tree's read is the box's text —
    after the look at the page, and never over anything else.

    python3 apps/bina-claude/desktop/test_drive_earlier.py
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)

GIVEN_BACK = "A brief the line gave back to its sender after thirty minutes (DGO-3982) — בקשה ראשונה"
SECOND = "The same request, written again by its sender — בקשה שנייה"
THIRD = "And once more, a third request of its own — בקשה שלישית"
HIS = "a draft of the owner's, typed by him on the New page"
SID = "local_earlier"


class Box:
    """The New page's box as the tree reads it, the keys that reach it, and a clock that moves only when slept on."""

    def __init__(self, text="", arrives=True):
        self.text, self.arrives, self.asked, self.keys, self.clip, self.selected = text, arrives, [], [], b"", False
        self.now, self.why, self.at_focus, self.behind, self.reads, self.clicks = 1000.0, None, None, None, [], 0
        self.taken = []

    def tree(self, op, **kw):
        self.asked.append(op)
        if self.why:                              # a tree that says something else than the box's text
            return {"ok": False, "why": self.why}
        if op == "focus" and self.at_focus is not None:
            self.text = self.at_focus             # the box changed between the wait and the focus
        st = {"ok": True, "page_ok": True, "text": self.text, "send": bool(drive.words(self.text)), "focused": True,
              "buttons": []}
        if op == "wait" and drive.words(self.text) != drive.words(kw.get("text")):
            return dict(st, ok=False, why="not yet")
        return st

    def press(self, *keys, settle=0.3):
        self.keys.extend(keys)
        for k in keys:
            if k == "ctrl+a":
                self.selected = True
            elif k == "End":
                self.selected = False
            elif k == "ctrl+v" and self.arrives:
                self.text = self.clip.decode() if self.selected else self.text + self.clip.decode()
                self.selected = False

    def sleep(self, s):
        self.now += s

    def click(self):
        self.clicks += 1

    def read_back(self, want=None, patience=None):
        return self.reads.pop(0) if self.reads else (self.text, True)

    def take_back(self, text, sid=None):
        self.taken.append(text)
        if drive.words(self.text) != drive.words(text):
            return False
        self.text = ""
        return True


def wire(box):
    drive.typed = drive.pressed = False
    drive.tree, drive.press, drive._tree = box.tree, box.press, True
    drive.clip_set = lambda data: setattr(box, "clip", data)
    drive.clip_get = lambda: b"his clipboard"
    drive.page_behind = lambda toast=False: box.behind
    drive.click_composer = box.click
    drive.time = types.SimpleNamespace(monotonic=lambda: box.now, sleep=box.sleep, time=lambda: box.now)
    drive.started = box.now
    drive.LEFT = os.path.join(tempfile.mkdtemp(), "left")
    drive._before, drive._before_at, drive._place, drive._call = {}, {}, None, "drive new"
    drive._resumes = False


def next_call():
    """The next call is a process of its own: nothing of the last one's memory, only the record."""
    drive._before, drive._before_at, drive._place = {}, {}, None
    drive.typed = False


def marks(sid=None):
    return [m["h"] for m in drive.left_earlier(sid)]


class Record(unittest.TestCase):
    def setUp(self):
        self.box = Box()
        wire(self.box)

    def test_what_a_note_replaced_is_kept_as_a_mark_and_never_as_its_words(self):
        drive.note_left(None, GIVEN_BACK)
        self.assertEqual(drive.left_earlier(None), [], "the first text of a place replaced nothing")
        next_call()
        drive.note_left(None, SECOND)
        self.assertEqual(drive.left_text(None), SECOND)
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])
        m = drive.left_earlier(None)[0]
        self.assertEqual((m["n"], m["by"]), (len(GIVEN_BACK), "drive new"), "its length, and the call that noted it")
        with open(drive.LEFT, encoding="utf-8") as f:
            self.assertNotIn("thirty minutes", f.read(), "the earlier text's words are not kept")
        next_call()
        drive.note_left(None, THIRD)
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK), drive.mark_of(SECOND)], "oldest first, none lost")
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK) and drive.own_earlier(None, SECOND))
        self.assertFalse(drive.own_earlier(None, HIS))

    def test_a_calls_own_text_noted_twice_adds_nothing(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)             # before the link
        drive.note_left(None, SECOND)             # and again at the paste
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])
        self.assertEqual(drive.resting_text(None), GIVEN_BACK, "what this call's first note replaced, as before")

    def test_a_text_noted_again_keeps_the_mark_an_earlier_call_made_of_it(self):
        # (the earlier fix's reader: taken out here, a dropped link then left it in no record)
        drive.note_left(None, GIVEN_BACK)         # it rests in the box
        next_call()
        drive.note_left(None, SECOND)             # never landed: a link fills only an empty box
        next_call()
        drive.note_left(None, GIVEN_BACK)         # the first start, typed again by its line — its link is dropped:
        drive.keep_left(None, drive._before[drive.NEW_PAGE])
        self.assertEqual(drive.left_text(None), SECOND, "the record names what the note replaced again")
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK), "…and the text that rests is still the driver's own")

    def test_full_the_oldest_stays(self):
        for n in range(drive.EARLIER_KEEP + 4):
            next_call()
            drive.note_left(None, "a start's own text, number %d of its night" % n)
        got = marks()
        self.assertEqual(len(got), drive.EARLIER_KEEP)
        self.assertEqual(got[0], drive.mark_of("a start's own text, number 0 of its night"),
                         "the oldest is the one that rests: later links filled nothing")
        self.assertEqual(got[-1], drive.mark_of("a start's own text, number %d of its night" % (drive.EARLIER_KEEP + 2)))

    def test_each_place_keeps_its_own(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        next_call()
        drive.note_left(SID, THIRD)
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])
        self.assertEqual(marks(SID), [])
        self.assertFalse(drive.own_earlier(SID, GIVEN_BACK), "another place's text is not this place's")

    def test_return_forgets_the_places_marks_and_the_file_with_nothing_left(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        drive.forget_left()                       # Return: the box emptied
        self.assertEqual((drive.left_text(None), marks()), ("", []))
        self.assertFalse(os.path.exists(drive.LEFT))

    def test_return_in_one_place_keeps_another_places_marks(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        next_call()
        drive.note_left(SID, THIRD)
        drive.forget_left()                       # Return in the session's composer
        self.assertEqual((drive.left_text(None), marks()), (SECOND, [drive.mark_of(GIVEN_BACK)]))

    def test_a_box_seen_without_them_drops_the_marks_and_a_dropped_link_keeps_them(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        drive.keep_left(None, GIVEN_BACK)         # a link that was dropped read nothing
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])
        drive.note_left(None, SECOND)
        drive.keep_left(None, GIVEN_BACK, read=True)   # the box read holding exactly that text
        self.assertEqual((drive.left_text(None), marks()), (GIVEN_BACK, []))
        next_call()
        drive.note_left(None, THIRD)
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])
        drive.earlier_gone(None)                  # the box read holding exactly this call's text
        self.assertEqual((drive.left_text(None), marks()), (THIRD, []))

    def test_withdrawing_this_calls_note_keeps_the_marks(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        drive.drop_left(None)                     # noted, never pasted
        self.assertEqual((drive.left_text(None), marks()), ("", [drive.mark_of(GIVEN_BACK)]))
        drive.keep_was("Opus", None)
        drive.drop_was()                          # no place left, and the marks still make a record
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])

    def test_a_mark_is_dropped_by_age(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        self.box.now += drive.EARLIER_AGE_S + 5
        next_call()
        drive.note_left(None, THIRD)              # SECOND's mark is young, GIVEN_BACK's is past its age
        self.assertEqual(marks(), [drive.mark_of(SECOND)])

    def test_an_aged_mark_is_not_read_either_with_nothing_written_since(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK))
        self.box.now += drive.EARLIER_AGE_S + 5
        self.assertFalse(drive.own_earlier(None, GIVEN_BACK), "past its age at the read itself")

    def test_a_place_whose_marks_changed_is_written_last(self):
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)             # the New page's first mark
        next_call()
        drive.note_left(SID, GIVEN_BACK)
        next_call()
        drive.note_left(SID, SECOND)              # a session's
        next_call()
        drive.note_left(None, THIRD)              # the New page's again: the trim keeps the places changed last
        with open(drive.LEFT, encoding="utf-8") as f:
            self.assertEqual(list(json.load(f)["earlier"]), [SID, drive.NEW_PAGE])

    def test_a_short_text_is_never_told_as_the_drivers_by_a_mark(self):
        drive.note_left(None, "ok")
        next_call()
        drive.note_left(None, SECOND)
        self.assertEqual(marks(), [drive.mark_of("ok")])
        self.assertFalse(drive.own_earlier(None, "ok"), "a word anyone might type")
        self.assertFalse(drive.ours_here("ok", THIRD, "", drive.left_earlier(None)))
        self.assertTrue(drive.ours_here("ok", THIRD, "ok"), "…what this call's own note replaced is told as before")

    def test_a_record_written_before_the_marks_reads_as_it_did(self):
        with open(drive.LEFT, "w", encoding="utf-8") as f:
            json.dump({"places": {"new": GIVEN_BACK}, "since": {"new": {"at": 990.0, "by": "drive new"}}}, f)
        self.assertEqual((drive.left_text(None), marks()), (GIVEN_BACK, []))
        with open(drive.LEFT, "w", encoding="utf-8") as f:
            json.dump({"places": {"new": GIVEN_BACK}, "earlier": {"new": ["text", 7, {"n": 3}], "x": "y"}}, f)
        self.assertEqual((drive.left_text(None), marks()), (GIVEN_BACK, []), "what is not a mark is not read as one")
        drive.note_left(None, SECOND)
        self.assertEqual(marks(), [drive.mark_of(GIVEN_BACK)])

    def test_the_marks_compare_words_as_the_composer_gives_them_back(self):
        drive.note_left(None, "A brief that ends with three dots… and a mark ‎(a1b2c3d4)")
        next_call()
        drive.note_left(None, SECOND)
        self.assertTrue(drive.own_earlier(None, "A brief that ends   with three dots... and a mark (a1b2c3d4)"))


class Start(unittest.TestCase):
    """tree_fill for a start whose link was handed (prefilled): what the tree read in the box decides."""

    def rests(self, resting, *noted_after):
        """`resting` is in the box; the texts noted after it never landed (a link fills only an empty box)."""
        self.box = Box(resting)
        wire(self.box)
        drive.note_left(None, resting)
        for t in noted_after:
            next_call()
            drive.note_left(None, t)
        next_call()

    def handed(self, text):
        """As new() does for a start: its text noted for the New page, its link handed — «it may be in that box»."""
        drive.note_left(None, text)
        drive.typed = True

    def test_a_links_text_read_whole_ends_it_with_nothing_pressed(self):
        self.rests(GIVEN_BACK)
        self.handed(SECOND)
        self.box.text = SECOND                    # the box was empty after all, and the link filled it
        self.assertIsNone(drive.tree_fill(SECOND, True, None))
        self.assertEqual((self.box.keys, self.box.clicks, drive.typed), ([], 0, True))
        self.assertEqual(marks(), [], "the box holds exactly this text: nothing earlier rests there")

    def test_the_drivers_own_text_two_calls_back_is_pasted_over_by_name(self):
        self.rests(GIVEN_BACK, SECOND)            # the record names SECOND, which is nowhere
        self.handed(THIRD)                        # this start's note, before its link
        self.assertIsNone(drive.tree_fill(THIRD, True, None))
        self.assertEqual(self.box.keys, ["ctrl+a", "ctrl+v"], "one input: all of it selected and this text pasted")
        self.assertEqual((self.box.text, self.box.clicks, drive.typed), (THIRD, 0, True))
        self.assertIn("focus", self.box.asked)
        self.assertEqual((drive.left_text(None), marks()), (THIRD, []))
        self.assertEqual(drive.resting_text(None), THIRD, "what this call's note replaced rests there no more")

    def test_what_this_calls_own_note_replaced_is_pasted_over_too(self):
        self.rests(GIVEN_BACK)
        drive.note_left(None, SECOND)
        self.assertIsNone(drive.tree_fill(SECOND, True, None))
        self.assertEqual((self.box.keys, self.box.text), (["ctrl+a", "ctrl+v"], SECOND))

    def test_the_pools_brief_with_another_mark_is_the_drivers_own(self):
        brief = "A brief of the pool, the same words every time, and a mark of its own (%s)"
        self.rests(brief % "0a1b2c3d", brief % "4e5f6a7b")
        drive.note_left(None, brief % "8c9d0e1f")
        self.assertIsNone(drive.tree_fill(brief % "8c9d0e1f", True, None))
        self.assertEqual(self.box.text, brief % "8c9d0e1f")

    def test_a_draft_of_the_owners_is_never_pasted_over(self):
        self.rests(GIVEN_BACK, SECOND)
        self.box.text = HIS                       # he emptied the box and typed
        drive.note_left(None, THIRD)
        self.assertIs(drive.tree_fill(THIRD, True, None), False, "fill's own way decides, as it did")
        self.assertEqual((self.box.keys, self.box.text), ([], HIS))
        self.assertNotIn("focus", self.box.asked)

    def test_a_short_text_he_might_have_typed_is_never_pasted_over_by_a_mark(self):
        self.rests("ok", SECOND)
        drive.note_left(None, THIRD)
        self.assertIs(drive.tree_fill(THIRD, True, None), False)
        self.assertEqual((self.box.keys, self.box.text), ([], "ok"))

    def test_a_page_that_is_behind_gets_no_key_and_the_record_loses_nothing(self):
        self.rests(GIVEN_BACK, SECOND)
        self.handed(THIRD)
        self.box.behind = "the app's page is behind on its own work"
        with self.assertRaises(drive.PageBehind):
            drive.tree_fill(THIRD, True, None)
        self.assertEqual((self.box.keys, self.box.text), ([], GIVEN_BACK))
        self.assertEqual(drive.left_text(None), THIRD)
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK), "the next call still knows the text that rests")
        self.assertFalse(drive.typed, "the tree read ANOTHER text in the box: this one is nowhere, never «left»")

    def test_a_box_that_emptied_before_the_focus_is_not_pasted_into_beside_a_link_still_out(self):
        self.rests(GIVEN_BACK, SECOND)
        self.box.at_focus = ""                    # emptied between the wait's read and the focus's
        self.handed(THIRD)
        self.assertIs(drive.tree_fill(THIRD, True, None), False, "fill's own way decides, as it did")
        self.assertEqual(self.box.keys, [], "a paste beside a link the app may still fill is the text twice")
        self.assertTrue(drive.typed, "the link's text may be on its way into that box")

    def test_this_very_text_beside_the_marker_stays_said_as_in_the_box(self):
        self.rests(GIVEN_BACK, SECOND)
        self.handed(THIRD)
        self.box.text = THIRD + drive.SENTINEL    # a late paste of the read-back's marker beside this call's text
        self.box.behind = "the app's page is behind on its own work"
        with self.assertRaises(drive.PageBehind):
            drive.tree_fill(THIRD, True, None)
        self.assertEqual(self.box.keys, [])
        self.assertTrue(drive.typed, "this text IS in the box: never said as nowhere")

    def test_the_links_text_arriving_between_the_two_reads_is_said_as_in_the_box(self):
        self.rests(GIVEN_BACK, SECOND)
        self.box.at_focus = THIRD                 # the box held GIVEN_BACK at the wait's read, this text at the focus's
        self.handed(THIRD)
        self.box.behind = "the app's page is behind on its own work"
        with self.assertRaises(drive.PageBehind):
            drive.tree_fill(THIRD, True, None)
        self.assertEqual(self.box.keys, [])
        self.assertTrue(drive.typed, "the tree has just read this text in the box")

    def test_a_paste_that_is_not_seen_to_arrive_keeps_the_marks(self):
        self.rests(GIVEN_BACK, SECOND)
        self.box.arrives = False
        drive.note_left(None, THIRD)
        got = drive.tree_fill(THIRD, True, None)
        self.assertTrue(got is False or "does not show it yet" in got, got)
        self.assertEqual(self.box.keys, ["ctrl+a", "ctrl+v"])
        self.assertTrue(drive.typed, "pasted: it may rest in that box")
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK), "not seen gone: still the driver's own for the next call")

    def test_a_box_that_changed_before_the_focus_is_read_again_and_his_draft_is_left(self):
        self.rests(GIVEN_BACK, SECOND)
        self.box.at_focus = HIS                   # between the wait's read and the focus's
        self.handed(THIRD)
        got = drive.tree_fill(THIRD, True, None)
        self.assertIn("the composer is not empty", got)
        self.assertEqual((self.box.keys, self.box.text), ([], HIS))
        self.assertFalse(drive.typed, "his draft is in the box, this text is nowhere")

    def test_a_tree_that_did_not_read_the_box_leaves_it_to_fills_own_way(self):
        self.rests(GIVEN_BACK, SECOND)
        drive.note_left(None, THIRD)
        self.box.why = "composer"
        self.assertIs(drive.tree_fill(THIRD, True, None), False)
        self.assertEqual(self.box.keys, [])

    def test_another_page_is_a_refusal(self):
        self.rests(GIVEN_BACK, SECOND)
        drive.note_left(None, THIRD)
        self.box.why = "page"
        self.assertIn("another page", drive.tree_fill(THIRD, True, None))
        self.assertEqual(self.box.keys, [])


class OwnWay(unittest.TestCase):
    """fill's own way (the clipboard's), where the tree is not here: the marks tell the driver's own text there too."""

    def setUp(self):
        self.box = Box(GIVEN_BACK)
        wire(self.box)
        drive.tree = lambda op, **kw: None        # no tree on this DGO
        drive.read_back, drive.take_back = self.box.read_back, self.box.take_back
        drive.app_unheard = lambda: False
        drive.keys_looked = lambda: None
        drive.marker_only = lambda sid: None
        drive.note_left(None, GIVEN_BACK)
        next_call()
        drive.note_left(None, SECOND)             # never landed
        next_call()
        drive.note_left(None, THIRD)              # this start's note, before its link

    def test_an_earlier_text_known_by_its_mark_is_taken_back_and_this_text_pasted(self):
        self.assertIsNone(drive.fill(THIRD, True, None))
        self.assertEqual(self.box.taken, [GIVEN_BACK], "what the box gave back, the driver's own by its mark")
        self.assertEqual(self.box.text, THIRD)
        self.assertTrue(drive.typed)

    def test_one_that_could_not_be_taken_back_is_said_as_the_drivers_own_and_nothing_is_left(self):
        self.box.take_back = lambda text, sid=None: False
        drive.take_back = self.box.take_back
        got = drive.fill(THIRD, True, None)
        self.assertIn("an earlier text of the driver's own", got)
        self.assertFalse(drive.typed, "this text is nowhere: it may be sent again")
        self.assertTrue(drive.own_earlier(None, GIVEN_BACK))

    def test_his_draft_is_other_text_as_before(self):
        self.box.text = HIS
        got = drive.fill(THIRD, True, None)
        self.assertIn("did not give the text back", got)
        self.assertEqual((self.box.taken, self.box.text), ([], HIS))


if __name__ == "__main__":
    unittest.main(verbosity=1)
