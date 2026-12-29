#!/usr/bin/env python3
"""test_drive_resume — a start that ends late leaves what it reached, and the same text goes on from there (DGO-3982).

Measured on the HP 2026-12-23, 11:00–14:10Z: 2 starts made, 22 refused. 23 of 35 refusals were one read the app did not
answer in time, and each then UNDID the start — the model put back, the text taken out — so the try after it began at
the link again, on a New page the app had mounted afresh with its folder cleared. Here, against a fake tree and a clock
that moves: a late end undoes nothing and says `left` and `resumes`; the next call with that text opens no link; the
model the page had is kept for the call that ends the start; a refusal that IS a verdict is undone as ever; the warm
pool's priming is as it was; the folder is asked again after a late answer; a screen not read is asked for as long as
the call has.

    python3 apps/bina-claude/desktop/test_drive_resume.py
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
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
drive.held_by_start, drive.note_sent, drive.unsent = lambda: None, lambda pos: None, lambda: None   # (the hold on a start sent: test_drive_sent)
drive.READY = False        # the steps one by one, as a start takes them where one question is not answered (test_drive_send_ready)
ORIGINAL = {k: getattr(drive, k) for k in ("records", "delivered_link", "fill", "enter", "take_back", "restore_model",
                                             "choose_model", "choose_effort", "shown_session", "said", "transcript",
                                             "time", "OFFICE", "started", "hand_free", "model_name", "catalog",
                                             "catalog_models", "ready_to_send", "press")}
TEXT = "שלום, זה המסר"
SID = "local_resume"
LATE = {"ok": False, "why": "Error: atspi_error: timeout from dbind"}
FOLDER = {"ok": True, "folder": "Folder: digital-office", "already": True}
PAGE = {"ok": True, "page_ok": True, "text": TEXT, "focused": True, "buttons": ["Model: Opus 5.5 Extra"], "send": True}


class Clock:
    """A clock that moves: by every sleep, and by what each question to the tree costs (Tree.cost)."""

    def __init__(self):
        self.now = 0.0

    def sleep(self, s):
        self.now += s

    def monotonic(self):
        return self.now

    def time(self):
        return 1000.0 + self.now


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Resume(unittest.TestCase):
    def setUp(self):
        self.office = tempfile.mkdtemp()
        drive.OFFICE = self.office
        self.clock = drive.time = Clock()
        drive.started = 0.0
        self.events, self.fills, self.reads = [], [], 0
        self.says = {}                             # op → an answer, or a list of answers taken one a question (last stays)
        self.fill_why = None

        def records():
            self.reads += 1
            return {} if self.reads == 1 else {SID: {"sessionId": SID, "model": "claude-opus-5-5", "effort": "xhigh",
                                                     "permissionMode": "bypassPermissions"}}
        drive.records = records
        drive.delivered_link = lambda url, want=None: self.events.append(("link", url)) or True
        drive.fill = lambda text, prefilled, sid=None: self.fills.append(prefilled) or self.fill_why
        drive.enter = lambda sid=None: self.events.append(("enter", {})) and None
        drive.take_back = lambda text, sid=None: self.events.append(("take_back", {})) or True
        drive.restore_model = lambda name, here=False, effort=None: (self.events.append(("restore", name))
                                                                     or {"model": name, "ok": True})
        drive.hand_free = lambda: None
        drive.shown_session = lambda: "null"
        drive.said = lambda *a: True
        drive.transcript = lambda rec: None
        drive.model_name = lambda mid: {"claude-opus-5-5": "Opus 5.5", "claude-fable-5-2": "Fable 5.2"}.get(mid)
        test = self

        class Tree:
            cost = 6.0

            def ask(self, op, **kw):
                test.events.append((op, kw))
                test.clock.now += self.cost
                a = test.says.get(op, {"ok": True, "menu": 0, "dialog": []} if op == "overlay"
                                  else {"ok": True, "focused": True, "page_ok": True})
                if isinstance(a, list):
                    a = a.pop(0) if len(a) > 1 else a[0]
                return None if a is None else dict(a)
        drive._tree = Tree()
        for k, v in (("typed", False), ("pressed", False), ("_sending", None), ("_tree_answered", False),
                     ("_tree_silent", False), ("_closed_menu", False), ("_resumes", False), ("_tree_late", False),
                     ("_copy_silent", False), ("_out_of_time", False), ("_was", None), ("_was_effort", None),
                     ("_set_unknown", False), ("_place", None), ("_filling", False), ("_went_on", False)):
            setattr(drive, k, v)
        drive._before.clear()
        try:
            os.unlink(drive.LEFT)
        except OSError:
            pass

    def tearDown(self):
        for k, v in ORIGINAL.items():
            setattr(drive, k, v)
        drive._tree = None
        for k in ("typed", "pressed", "_tree_answered", "_tree_silent", "_closed_menu", "_resumes", "_tree_late",
                  "_copy_silent", "_out_of_time", "_set_unknown", "_filling", "_went_on"):
            setattr(drive, k, False)
        drive._sending = drive._was = drive._was_effort = drive._place = None

    def start(self, meta=None):
        return answer(lambda: drive.new(TEXT, meta))

    def ops(self, op):
        return [kw for o, kw in self.events if o == op]

    def did(self, what):
        return [e for e in self.events if e[0] == what]

    # ── a late end ────────────────────────────────────────────────
    def test_a_screen_nobody_read_ends_the_start_late_and_nothing_is_undone(self):
        self.says = {"set_folder": FOLDER, "overlay": LATE}
        drive.choose_model = lambda mid: (None, "Fable 5.2")
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual([j["ok"], j["code"], j.get("resumes"), j.get("left")], [False, "not-sent", True, True])
        self.assertIn("the screen could not be read", j["error"])
        self.assertIn("left as it was reached", j["error"])
        self.assertTrue(j["error"].startswith("nothing was sent"), "the relay's once_more reads these words")
        self.assertEqual(self.did("take_back") + self.did("restore"), [], "nothing taken back, no model put back")
        self.assertNotIn("was", j, "the adapter puts a model back the moment an answer names one")
        self.assertEqual(drive.left_was(), {"model": "Fable 5.2"}, "the page's own model, kept for the call that ends it")
        self.assertEqual(drive.left_text(None), TEXT, "the text rests there, the driver's own")

    def test_a_screen_not_read_is_asked_for_as_long_as_the_call_has(self):
        self.says = {"set_folder": FOLDER, "overlay": LATE}
        self.start()
        self.assertGreater(len(self.ops("overlay")), drive.COVER_ASKS, "no count of asks in a start")
        self.assertLessEqual(self.clock.now, drive.DEADLINE - drive.LATE_KEEPS + drive.COVER_ASK_S,
                             "and none is begun with less than LATE_KEEPS of the call left")

    def test_a_screen_read_at_its_tenth_ask_sends_the_start(self):
        self.says = {"set_folder": FOLDER, "overlay": [LATE] * 9 + [{"ok": True, "menu": 0, "dialog": []}]}
        j = self.start()
        self.assertEqual([j["ok"], j["id"]], [True, SID])
        self.assertEqual(len(self.did("enter")), 1)

    def test_a_text_the_tree_never_read_back_is_left_and_not_taken_back(self):
        self.says = {"set_folder": FOLDER}
        self.fill_why = "the composer the link filled did not give the text back — the copy gave nothing back"
        drive._copy_silent = False

        def fill(text, prefilled, sid=None):
            drive._copy_silent = True              # as fill says it of a copy nobody answered
            return self.fill_why
        drive.fill = fill
        j = self.start()
        self.assertEqual([j["ok"], j.get("resumes"), j.get("left")], [False, True, True])
        self.assertEqual(self.did("take_back"), [])

    # ── never into the adapter's 200 s ────────────────────────────
    def at(self, seconds):
        def fill(text, prefilled, sid=None):
            self.clock.now = seconds               # the steps before it took the call this far
            return None
        drive.fill = fill

    def test_no_question_is_put_once_its_time_is_over(self):
        self.says = {"set_folder": FOLDER}
        self.at(drive.DEADLINE - drive.ASK_UNTIL + 5)
        j = self.start()
        self.assertEqual([j["ok"], j.get("resumes"), j.get("left")], [False, True, True])
        self.assertIn("the screen could not be read (late)", j["error"])
        self.assertEqual(self.did("enter") + self.ops("overlay") + self.did("take_back"), [])

    def test_a_page_ready_late_in_the_call_is_still_sent(self):
        self.says = {"set_folder": FOLDER}
        self.at(drive.DEADLINE - 15)
        j = self.start()
        self.assertEqual([j["ok"], len(self.did("enter"))], [True, 1])

    def test_a_page_ready_in_the_calls_last_seconds_is_sent_and_its_caller_follows_it(self):
        self.says = {"set_folder": FOLDER}
        self.at(drive.DEADLINE - 2)                # the screen is read for Send at 148 s, and answered at 154 s
        j = self.start()
        self.assertEqual([j["ok"], j["code"], len(self.did("enter"))], [False, "not-confirmed", 1])

    def test_no_question_is_put_to_the_tree_later_than_its_time(self):
        # a step is a row of questions: the model begun 140 s into the call — its page read (to 160 s), set_model asked
        # (to 180 s, late) — is NOT asked a second time: it would end at 200 s, the adapter's kill (the reader)
        self.says = {"set_folder": FOLDER, "state": PAGE, "set_model": LATE}
        drive.model_name = lambda mid: "Opus 5.5"
        drive.catalog = lambda: (["claude-opus-5-5"], [])
        drive.catalog_models = lambda: [{"name": "Opus 5.5"}, {"name": "Fable 5.2"}]
        self.at(drive.DEADLINE - 10)
        drive._tree.cost = 20.0
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual(len(self.ops("set_model")), 1)
        self.assertEqual([j["ok"], j.get("resumes")], [False, True])
        self.assertEqual(self.did("enter") + self.did("take_back") + self.did("restore"), [])
        self.assertLess(self.clock.now, drive.DEADLINE - drive.ASK_UNTIL + 30, "inside the adapter's 200 s")

    def test_a_verdict_read_too_late_for_its_undo_is_left_for_the_next_call(self):
        self.says = {"set_folder": FOLDER, "overlay": {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"]}}
        self.at(drive.DEADLINE - drive.UNDO_KEEPS + 10)
        j = self.start()
        self.assertEqual([j["ok"], j.get("resumes")], [False, True])
        self.assertEqual(self.did("take_back") + self.did("restore"), [], "its undo reads no clock: 107 s at the worst")

    def test_a_folder_the_start_named_and_had_no_time_for_is_the_clocks_word(self):
        self.clock.now = drive.DEADLINE - 40       # the hand came to this call late
        j = self.start({"folder": "/srv/another"})
        self.assertEqual(self.ops("set_folder"), [])
        self.assertEqual([j["ok"], j.get("resumes")], [False, True])
        self.assertEqual(self.did("take_back"), [])

    def test_send_is_not_pressed_where_its_press_would_run_into_the_adapters_kill(self):
        self.says = {"set_folder": FOLDER}
        self.at(drive.DEADLINE - 1)
        drive._tree.cost = 40.0                    # the last read of the screen took this long, and was answered
        j = self.start()
        self.assertEqual([j["ok"], j.get("resumes")], [False, True])
        self.assertIn("this call's time ran out before Send", j["error"])
        self.assertEqual(self.did("enter"), [])

    # ── a verdict is undone as ever ───────────────────────────────
    def test_a_dialog_up_is_a_verdict_and_the_start_is_undone_as_ever(self):
        self.says = {"set_folder": FOLDER, "overlay": {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"]}}
        drive.choose_model = lambda mid: (None, "Fable 5.2")
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual([j["ok"], j["code"]], [False, "not-sent"])
        self.assertNotIn("resumes", j)
        self.assertEqual(len(self.did("take_back")), 1, "its text taken back")
        self.assertEqual(self.did("restore"), [("restore", "Fable 5.2")], "its model put back")
        self.assertEqual(drive.left_was(), {})

    def test_a_draft_of_the_owners_is_a_verdict(self):
        self.says = {"set_folder": FOLDER}
        self.fill_why = "the composer is not empty (a draft of the owner's, or the click did not land in it)"
        j = self.start()
        self.assertNotIn("resumes", j)
        self.assertEqual(len(self.did("take_back")), 1)

    def test_the_warm_pools_priming_is_undone_as_ever_when_it_ends_late(self):
        self.says = {"set_folder": FOLDER, "overlay": LATE}
        j = self.start({"nowait": True})
        self.assertNotIn("resumes", j)
        self.assertEqual(len(self.did("take_back")), 1, "nobody asks a priming's text again")
        self.assertLessEqual(len(self.ops("overlay")), drive.COVER_ASKS + 1, "and its asks are counted, as they were")

    def test_a_start_with_files_is_undone_as_ever_when_it_ends_late(self):
        drive.ready_to_send = lambda text, meta, mode_set=False: None   # its files hung on the box (attach)
        self.says = {"set_folder": FOLDER, "overlay": LATE}
        j = self.start({"files": ["/tmp/a.png"]})
        self.assertNotIn("resumes", j)
        self.assertEqual(len(self.did("take_back")), 1, "a call that went on would hang its files a second time")

    def test_a_dgo_with_no_tree_is_refused_and_undone_as_ever(self):
        self.says = {op: None for op in ("set_folder", "overlay", "state", "focus", "press")}
        self.fill_why = "the composer is not empty (a draft of the owner's, or the click did not land in it)"
        j = self.start()
        self.assertFalse(drive._tree, "never answered in this call: not here")
        self.assertNotIn("resumes", j, "what the old way says is its verdict — never read as a tree that came late")
        self.assertEqual(len(self.did("take_back")), 1)

    def test_return_is_never_pressed_on_the_button_an_earlier_call_left_the_focus_on(self):
        keys = []
        drive.press = lambda *k: keys.append(k)
        drive._went_on, drive._sending, drive._tree_answered = True, TEXT, True
        self.says = {"press": {"ok": False, "why": "no button 'Send' on the page", "pressed": False},
                     "focus": {"ok": True, "focused": False}}
        self.assertIn("could not be pressed by name", ORIGINAL["enter"]())
        self.assertEqual(keys, [], "this call opened no link: the focus is where the earlier one left it")
        self.says["focus"] = {"ok": True, "focused": True}
        self.assertIsNone(ORIGINAL["enter"]())
        self.assertEqual(keys, [("Return",)])

    # ── the next call goes on ─────────────────────────────────────
    def rests(self, was=None):
        drive._call = "drive new"
        drive.note_left(None, TEXT)
        drive._place = None
        drive._before.clear()
        if was:
            drive.keep_was(*was)

    def test_the_same_text_resting_on_the_new_page_opens_no_link(self):
        self.rests()
        self.says = {"state": PAGE, "set_folder": FOLDER}
        j = self.start()
        self.assertEqual(self.did("link"), [], "no link: no mount, and the folder the app clears at a mount stays")
        self.assertEqual(self.fills, [True], "the box holds it, as after a link: read, never pasted again")
        self.assertEqual([j["ok"], j["id"]], [True, SID])
        self.assertEqual(drive.left_text(None), TEXT, "Return is the fake's here: the record is the real enter's to forget")

    def test_another_text_in_the_box_goes_the_links_way(self):
        self.rests()
        self.says = {"state": {**PAGE, "text": "משהו אחר"}, "set_folder": FOLDER}
        self.start()
        self.assertEqual(len(self.did("link")), 1)

    def test_another_page_shown_goes_the_links_way(self):
        self.rests()
        drive.shown_session = lambda: SID
        self.says = {"state": PAGE, "set_folder": FOLDER}
        self.start()
        self.assertEqual(len(self.did("link")), 1)
        self.assertEqual(self.ops("state"), [], "the app's own log said it: the tree was not asked")

    def test_a_text_nobody_left_goes_the_links_way(self):
        self.says = {"state": PAGE, "set_folder": FOLDER}
        self.start()
        self.assertEqual(len(self.did("link")), 1)

    def test_a_page_the_tree_reads_late_is_asked_again_then_goes_on(self):
        self.rests()
        self.says = {"state": [LATE, LATE, PAGE], "set_folder": FOLDER}
        self.start()
        self.assertEqual(self.did("link"), [])
        self.assertEqual(len(self.ops("state")), 3)

    def test_a_page_never_read_goes_the_links_way_after_its_time(self):
        self.rests()
        self.says = {"state": LATE, "set_folder": FOLDER}
        self.start()
        self.assertEqual(len(self.did("link")), 1)
        self.assertLessEqual(len(self.ops("state")), int(drive.RESUME_ASK_S / 6) + 2)

    def test_a_link_not_delivered_keeps_the_record_of_the_text_that_rests(self):
        self.rests()
        drive.shown_session = lambda: SID          # another page: the link's way
        drive.delivered_link = lambda url, want=None: False
        j = self.start()
        self.assertEqual(j["code"], "dropped")
        self.assertEqual(drive.left_text(None), TEXT, "it rests there still: dropped, it read as a draft of the owner's")

    # ── the model the page had ────────────────────────────────────
    def test_the_model_kept_is_said_by_the_start_that_goes_on(self):
        self.rests(was=("Fable 5.2", None))
        self.says = {"state": PAGE, "set_folder": FOLDER}
        drive.choose_model = lambda mid: (None, None)   # the button already shows the model asked
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual([j["ok"], j.get("was")], [True, "Fable 5.2"], "the adapter puts it back, as after any start")
        self.assertEqual(drive.left_was(), {}, "said once")

    def test_a_start_that_asks_the_kept_model_has_nothing_to_put_back(self):
        self.rests(was=("Fable 5.2", None))
        self.says = {"state": PAGE, "set_folder": FOLDER}
        drive.choose_model = lambda mid: (None, "Opus 5.5")   # it changed the page back to its own
        j = self.start({"model": "claude-fable-5-2"})
        self.assertTrue(j["ok"])
        self.assertNotIn("was", j)

    def test_a_start_that_asks_no_model_puts_the_kept_one_back_before_it_sends(self):
        self.rests(was=("Fable 5.2", "medium"))
        self.says = {"state": PAGE, "set_folder": FOLDER}
        j = self.start()
        order = [e[0] for e in self.events if e[0] in ("restore", "enter")]
        self.assertEqual(order, ["restore", "enter"], "never begun on the model an earlier start left there (DGO-3491)")
        self.assertEqual(self.did("restore"), [("restore", "Fable 5.2")])
        self.assertEqual([j["ok"], j.get("was"), j.get("was_effort")], [True, None, "medium"])
        self.assertEqual(len(self.ops("focus")), 1, "its picker left the focus on its button: taken back by name")
        self.assertEqual(drive.left_was(), {})

    def test_a_kept_model_that_cannot_be_put_back_sends_nothing(self):
        self.rests(was=("Fable 5.2", None))
        self.says = {"state": PAGE, "set_folder": FOLDER}
        drive.restore_model = lambda name, here=False, effort=None: (self.events.append(("restore", name))
                                                                     or {"model": name, "ok": False, "why": "page"})
        j = self.start()
        self.assertEqual([j["ok"], j["code"], j.get("was")], [False, "not-sent", "Fable 5.2"])
        self.assertIn("could not be put back", j["error"])
        self.assertEqual(self.did("enter"), [])
        self.assertEqual(drive.left_was(), {}, "said in this answer: the adapter puts it back")

    def test_a_priming_that_could_not_put_the_kept_model_back_keeps_it_for_the_next_start(self):
        self.rests(was=("Fable 5.2", None))
        drive.shown_session = lambda: "null"
        self.says = {"state": PAGE, "set_folder": FOLDER}
        drive.restore_model = lambda name, here=False, effort=None: {"model": name, "ok": False, "why": "page"}
        j = self.start({"nowait": True})
        self.assertFalse(j["ok"])
        self.assertEqual(drive.left_was(), {"model": "Fable 5.2"}, "nobody reads a priming's answer for it")

    def test_a_second_late_end_keeps_the_first_ones_model(self):
        self.rests(was=("Fable 5.2", None))
        self.says = {"state": PAGE, "set_folder": FOLDER, "overlay": LATE}
        drive.choose_model = lambda mid: (None, None)
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual(j.get("resumes"), True)
        self.assertEqual(drive.left_was(), {"model": "Fable 5.2"})

    def test_a_verdict_puts_the_kept_model_back(self):
        self.rests(was=("Fable 5.2", None))
        self.says = {"state": PAGE, "set_folder": FOLDER,
                     "overlay": {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"]}}
        drive.choose_model = lambda mid: (None, None)
        self.start({"model": "claude-opus-5-5"})
        self.assertEqual(self.did("restore"), [("restore", "Fable 5.2")])
        self.assertEqual(drive.left_was(), {})

    def test_the_record_carries_the_kept_model_through_its_other_writes(self):
        self.rests(was=("Fable 5.2", "medium"))
        drive.note_left("local_other", "טקסט אחר")
        drive.drop_left("local_other")
        self.assertEqual(drive.left_was(), {"model": "Fable 5.2", "effort": "medium"})
        drive.drop_was()
        self.assertEqual([drive.left_was(), drive.left_text(None)], [{}, TEXT])

    # ── the folder ────────────────────────────────────────────────
    def test_a_folder_answered_late_is_asked_again_with_the_screen_read_between(self):
        self.says = {"set_folder": [LATE, {"ok": False, "why": "unknown"}, {"ok": True, "folder": "Folder: digital-office",
                                                                           "already": True}]}
        j = self.start()
        self.assertEqual(len(self.ops("set_folder")), 3)
        order = [o for o, _ in self.events if o in ("set_folder", "overlay")]
        self.assertEqual(order[:5], ["set_folder", "overlay", "set_folder", "overlay", "set_folder"])
        self.assertEqual([j["ok"], j["folder"]], [True, "Folder: digital-office"])
        self.assertEqual(self.fills, [False], "the lost ask may have pressed: the text read as any other")

    def test_a_folder_refused_by_a_verdict_is_asked_once(self):
        self.says = {"set_folder": {"ok": False, "why": "the folder menu has 0 item(s) for /x — nothing chosen"}}
        j = self.start()
        self.assertEqual(len(self.ops("set_folder")), 1)
        self.assertEqual(j["folder_not_set"], "the folder menu has 0 item(s) for /x — nothing chosen")

    def test_a_folder_late_three_times_lets_the_start_go_on_as_ever(self):
        self.says = {"set_folder": LATE}
        j = self.start()
        self.assertEqual(len(self.ops("set_folder")), drive.FOLDER_TRIES)
        self.assertEqual([j["ok"], j["folder_not_set"]], [True, LATE["why"]])

    def test_a_priming_asks_for_its_folder_once(self):
        self.says = {"set_folder": LATE}
        self.start({"nowait": True})
        self.assertEqual(len(self.ops("set_folder")), 1)

    # ── the model and Send, asked as long as the answer says nothing ──
    def test_a_model_answered_late_is_asked_again_while_the_call_has_time(self):
        self.says = {"set_folder": FOLDER, "state": PAGE,
                     "set_model": [LATE, LATE, LATE, {"ok": True, "was": "Model: Fable 5.2 Extra"}]}
        drive.model_name = lambda mid: "Opus 5.5"
        drive.catalog = lambda: (["claude-opus-5-5"], [])
        drive.catalog_models = lambda: [{"name": "Opus 5.5"}, {"name": "Fable 5.2"}]
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual(len(self.ops("set_model")), drive.MODEL_TRIES)
        self.assertEqual([j["ok"], j.get("was")], [True, "Fable 5.2"])

    def test_a_model_never_asked_again_after_an_answer_that_was_lost(self):
        self.says = {"set_folder": FOLDER, "state": PAGE, "set_model": {"ok": False, "why": "unknown"}}
        drive.model_name = lambda mid: "Opus 5.5"
        drive.catalog = lambda: (["claude-opus-5-5"], [])
        j = self.start({"model": "claude-opus-5-5"})
        self.assertEqual(len(self.ops("set_model")), 1, "it may still be pressing: the next call reads the button first")
        self.assertEqual([j["ok"], j.get("resumes")], [False, True])
        self.assertEqual(self.did("restore") + self.did("take_back"), [])

    # ── the words ─────────────────────────────────────────────────
    def test_what_is_no_verdict(self):
        for a in (None, {"ok": False, "why": "busy"}, {"ok": False, "why": "unknown"}, {"ok": False, "why": "late"},
                  {"ok": False, "why": "bus"}, LATE, {"ok": False, "why": "read failed twice"},
                  {"ok": False, "why": "TimeoutError: set_model ran out of its 15 s"},
                  {"ok": False, "why": "out of its time, or the page changed: nothing chosen"}):
            self.assertTrue(drive.no_verdict(a), a)
        for a in ({"ok": True}, {"ok": False, "why": "page"}, {"ok": False, "why": "a dialog is up («x»): nothing pressed"},
                  {"ok": False, "why": "a menu is up: nothing pressed"}, {"ok": False, "why": "not yet"},
                  {"ok": False, "why": "no «Folder: …» button on the page"}):
            self.assertFalse(drive.no_verdict(a), a)


if __name__ == "__main__":
    unittest.main(verbosity=1)
