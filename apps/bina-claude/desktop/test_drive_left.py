#!/usr/bin/env python3
"""test_drive_left — a refusal once the text went into a composer says so (`left`), and only then (DGO-2126).

`drive send` pastes the text, then asks once more whether the session took a turn meanwhile or the app shows another
page; a refusal there leaves the text in the app's composer, unsent. The owner may still send it from the app, so the
adapter must never try it again blind: its line drops it as «not known» instead of retrying it forever (each retry
would find «the composer is not empty», and one after the owner pressed Return would send it twice). The same holds
for `drive new` once its link filled the New page's composer. Checked against a fake app: the keys, the clipboard,
the session's live state, the answer's JSON.

    python3 apps/bina-claude/desktop/test_drive_left.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)

TEXT = "הודעה מהתור (DGO-2126)"
SID = "local_left"


class FakeApp:
    """A composer and a clipboard that answer every copy; select-all selects, End collapses, a paste appends."""

    def __init__(self, composer=""):
        self.composer, self.clipboard, self.keys, self.now, self.selected = composer, b"owner's", [], 0.0, False

    def press(self, *keys, settle=0.3):
        self.keys.extend(keys)
        for k in keys:
            if k == "ctrl+a":
                self.selected = True
            elif k == "End":
                self.selected = False
            elif k == "ctrl+v":
                self.composer = self.clipboard.decode() if self.selected else self.composer + self.clipboard.decode()
                self.selected = False
            elif k == "ctrl+c" and self.composer:
                self.clipboard = self.composer.encode()
            elif k == "BackSpace":
                self.composer = "" if self.selected else self.composer[:-1]
                self.selected = False
        self.now += settle

    def sleep(self, s):
        self.now += s


def wire(app, states):
    """`states`: the session's live status, one per look (idle, idle, … then what it turned to)."""
    drive.typed = drive.pressed = False
    drive.press = app.press
    drive.clip_set = lambda data: setattr(app, "clipboard", data)
    drive.clip_get = lambda: app.clipboard
    drive.click_composer = lambda: app.keys.append("click")
    drive.time = types.SimpleNamespace(monotonic=lambda: app.now, sleep=app.sleep, time=lambda: app.now)
    drive.started = 0.0
    drive.records = lambda: {SID: {"sessionId": SID, "cliSessionId": "cli-left"}}
    drive.delivered_link = lambda url, want=None: True
    drive.focused = lambda sid: True
    looks = iter(states)
    drive.status = lambda sid: (next(looks, states[-1]), None)


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Left(unittest.TestCase):
    def test_a_turn_begun_after_the_paste_leaves_the_text_and_says_so(self):
        app = FakeApp()
        wire(app, ["idle", "idle", "busy"])        # before the link, after it, then — after the paste — a turn runs
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(app.composer, TEXT, "the text was pasted")
        self.assertNotIn("Return", app.keys, "never sent")
        self.assertEqual([j["ok"], j["code"], j.get("left")], [False, "busy", True])

    def test_a_refusal_before_the_paste_leaves_nothing_and_says_nothing(self):
        app = FakeApp()
        wire(app, ["busy"])
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(app.composer, "")
        self.assertEqual([j["code"], "left" in j], ["busy", False])

    def test_the_owners_draft_is_not_pasted_over_and_nothing_is_left(self):
        app = FakeApp(composer="טיוטה שלו")
        wire(app, ["idle"])
        j = answer(lambda: drive.send(SID, TEXT))
        self.assertEqual(app.composer, "טיוטה שלו")
        self.assertEqual([j["code"], "left" in j], ["not-sent", False])

    def test_after_return_an_end_is_not_confirmed_never_left(self):
        drive.typed, drive.pressed = True, True
        j = answer(lambda: drive.out(False, code="not-confirmed", error="Return pressed, …"))
        self.assertEqual([j["code"], "left" in j], ["not-confirmed", False])

    def test_a_paste_that_did_not_land_in_an_empty_composer_is_not_left(self):
        # 2026-12-04 (DGO-2853): the app answered the copy and its composer was EMPTY — the paste did not land. The
        # text is nowhere, so the message sent nothing and must be tried again, never dropped as «left in the composer»
        drive.typed = drive.pressed = False
        app = FakeApp()
        wire(app, ["idle", "idle"])
        drive.press = lambda *keys, **_: None      # the app takes no key at all: the paste never lands
        drive.clip_get = lambda: b""               # …and it ANSWERS the copy, with an empty box
        self.assertEqual(drive.fill(TEXT, prefilled=False), "the text is not in the composer (the click did not land in it)")
        self.assertFalse(drive.typed, "an empty composer holds nothing to leave")
        j = answer(lambda: drive.out(False, code="not-sent", error="the text is not in the composer"))
        self.assertEqual([j["code"], "left" in j], ["not-sent", False])

    def test_an_app_that_never_answered_the_copy_is_left(self):
        # the app did not answer at all: it may still paste late, so the text may be there — never sent again blind
        drive.typed = drive.pressed = False
        app = FakeApp()
        wire(app, ["idle", "idle"])
        drive.press = lambda *keys, **_: None
        drive.clip_get = lambda: drive.SENTINEL.encode()   # the copy is never answered: the marker stays
        self.assertEqual(drive.fill(TEXT, prefilled=False), "the text is not in the composer (the click did not land in it)")
        self.assertTrue(drive.typed, "an unanswered copy may have the text pasted late")

    def test_a_new_session_whose_link_filled_the_composer_says_left_when_refused(self):
        app = FakeApp()
        wire(app, ["idle"])
        drive.fill = lambda text, prefilled: "the composer the link filled did not give the text back"
        try:
            j = answer(lambda: drive.new(TEXT))
        finally:
            drive.fill = _loader_fill
        self.assertEqual([j["code"], j.get("left")], ["not-sent", True])


class NewPage(unittest.TestCase):
    """DGO-3214 (2026-12-10 11:10Z): a start the app left unsent on the New page was taken for the owner's draft, and the
    starts after it failed behind it — the driver's record of its own leftover was by session, and a start has none."""

    def setUp(self):
        try:
            os.unlink(drive.LEFT)
        except OSError:
            pass
        drive._place = None

    def test_a_starts_own_leftover_is_replaced_by_the_next_start_after_a_send_elsewhere(self):
        earlier = "brief of an earlier start that the app left unsent"
        drive.note_left(None, earlier)                     # its paste, never sent
        drive.note_left(SID, "a message to another session")   # a send after it keeps the New page's record
        app = FakeApp(composer=earlier)
        wire(app, ["idle"])
        self.assertIsNone(drive.fill(TEXT, False), "ours: replaced, never refused as his")
        self.assertEqual(app.composer, TEXT)

    def test_a_draft_the_driver_itself_left_is_taken_back_and_the_start_goes_in(self):
        """msg 4403 (2026-12-11): an unsent draft the driver had pasted the day before made every start refuse
        «the box gave N characters of other text», and @opus / @sonnet were deaf for four messages in a row.
        The link cannot pass a non-empty box; the driver's OWN draft is cleared and the text goes in by paste."""
        earlier = "brief of a start that was refused and left here yesterday"
        drive.note_left(None, earlier)
        app = FakeApp(composer=earlier)
        wire(app, ["idle"])
        drive.delivered_link = lambda url, want=None: False   # the link filled nothing: the draft rested
        drive.take_back = _loader_take_back
        try:
            self.assertIsNone(drive.fill(TEXT, True), "its own draft taken back, its text in the box")
        finally:
            drive.take_back = _loader_take_back
        self.assertEqual(app.composer, TEXT)

    def test_the_draft_is_still_taken_back_when_this_start_noted_its_own_text_first(self):
        """As new() runs: it notes its own text BEFORE the link (note_left), so the record no longer holds the earlier
        draft — fill() must still know it rests there and take it back (the second reader, DGO-3244)."""
        earlier = "brief of a start that was refused and left here yesterday"
        drive.note_left(None, earlier)
        drive.note_left(None, TEXT)                          # new(): noted before the link
        app = FakeApp(composer=earlier)
        wire(app, ["idle"])
        drive.take_back = _loader_take_back
        self.assertIsNone(drive.fill(TEXT, True), "its own earlier draft taken back, this text in the box")
        self.assertEqual(app.composer, TEXT)

    def test_a_draft_of_his_on_the_new_page_is_still_refused_and_left_as_it_was(self):
        drive.note_left(None, "brief of an earlier start")
        app = FakeApp(composer="טיוטה שלו בדף החדש")
        wire(app, ["idle"])
        self.assertIn("the composer is not empty", drive.fill(TEXT, False))
        self.assertEqual(app.composer, "טיוטה שלו בדף החדש")

    def test_return_forgets_its_own_place_and_only_it(self):
        wire(FakeApp(), ["idle"])
        drive.note_left(None, "a start")
        drive.note_left(SID, "a send")
        drive.enter()                                      # the send's Return
        self.assertEqual(drive.left_text(SID), "")
        self.assertEqual(drive.left_text(None), "a start", "the New page keeps its own")

    def test_the_record_written_before_dgo_3214_is_read(self):
        with open(drive.LEFT, "w", encoding="utf-8") as f:
            json.dump({"id": None, "text": "an old start"}, f)
        self.assertEqual(drive.left_text(None), "an old start")
        with open(drive.LEFT, "w", encoding="utf-8") as f:
            json.dump({"id": SID, "text": "an old send"}, f)
        self.assertEqual((drive.left_text(SID), drive.left_text(None)), ("an old send", ""))

    def test_a_start_the_link_filled_is_noted_as_the_new_pages(self):
        wire(FakeApp(), ["idle"])
        drive.fill = lambda text, prefilled: "the composer the link filled did not give the text back"
        drive.take_back = lambda text: False
        try:
            answer(lambda: drive.new(TEXT))
        finally:
            drive.fill, drive.take_back = _loader_fill, _loader_take_back
        self.assertEqual(drive.left_text(None), TEXT, "the next start knows it as the driver's own")


_loader_fill = drive.fill
_loader_take_back = drive.take_back

if __name__ == "__main__":
    unittest.main(verbosity=2)
