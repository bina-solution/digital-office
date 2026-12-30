#!/usr/bin/env python3
"""test_drive_model — a new session starts on the model it was asked for, or is not sent (DGO-3491).

Measured on the Dell 2026-12-14: every session Azaria opened on claude-desktop/haiku («היי הייקו», three probes) was
recorded by the app on claude-opus-5-5, its composer's default. The drive never set the model — the New page's Tab
order was not measured, so `ready_to_send` set only the mode — and the session answered on Opus, a switch the owner
forbade (msg 4613). Now `new` chooses the model BY NAME through the tree (`set_model`: the composer's «Model: …»
button, the menu item named as the catalog names it, the button read back) before Send; a model not set sends
nothing and takes the text back. A session the app records on another model anyway is answered with `mismatch`, for
the door to refuse. The New page is put back as the drive found it (the conductor, 15:57Z): the app carries a chosen
model to its next new session.

And the guard (issues/the-drives-pixel-click-into-the-composer-…-opened-a-purchase-dialog.yaml): no click on a place
of the screen while a menu or a dialog is up, nor once the tree that answered in this call goes silent; nothing up
right before Send. Checked with a fake tree, a fake catalog and fake records.
    python3 apps/bina-claude/desktop/test_drive_model.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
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
_tl = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))   # its waits (focus_named)
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _tl))
_tl.exec_module(tree_mod)
ORIGINAL = {k: getattr(drive, k) for k in ("records", "delivered_link", "fill", "tree", "enter", "take_back",
                                             "shown_session", "said", "transcript", "time", "CATALOGS",
                                             "click_composer", "run", "window", "left", "records", "not_idle",
                                             "not_shown", "clip_get", "selection", "press")}
ASKED = {"name": "Haiku 5.5", "more": False, "page": "new", "timeout": drive.SET_MODEL_S}
TEXT = "היי הייקו"
SID = "local_model"
MODELS = [{"id": "claude-opus-5-5", "name": "Opus 5.5", "section": "main"},
          {"id": "claude-haiku-5-5", "name": "Haiku 5.5", "section": "main"},
          {"id": "claude-opus-5", "name": "Opus 5", "section": "overflow"},
          {"id": "claude-nameless", "section": "overflow"}]
SET_FROM_OPUS = {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": "Haiku 5.5", "was": "Model: Opus 5.5 Extra"}
ORIGINAL_PRESS = drive.press


def restore():
    for k, v in ORIGINAL.items():
        setattr(drive, k, v)
    drive.typed = drive.pressed = False
    drive._sending = None
    drive._tree_answered = False
    drive._closed_menu = False
    drive._set_unknown = False
    drive._focus_unread = False
    drive._sending_model = None
    drive._was = None
    drive._middle = None


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class Clock:
    def sleep(self, s):
        pass

    def monotonic(self):
        return 0.0

    def time(self):
        return 1.0


def catalog_here():
    cat = os.path.join(tempfile.mkdtemp(), "x-ccd.json")
    with open(cat, "w", encoding="utf-8") as f:
        json.dump({"catalog": {"config": {"models": MODELS}}}, f)
    drive.CATALOGS = cat


class NewOnItsModel(unittest.TestCase):
    def setUp(self):
        catalog_here()
        self.events, self.links, self.reply, self.recorded, self.reads = [], [], {"ok": True}, "claude-haiku-5-5", 0
        self.replies = None                       # set_model's answers, one per ask, in order (else `reply` each time)
        # every other question: the box focused, nothing up, the app gone from the New page for its new session
        self.ops = {"focus": {"ok": True, "focused": True}, "overlay": {"ok": True, "menu": 0, "dialog": []},
                    "state": {"ok": True, "page_ok": False}}

        def records():
            self.reads += 1                       # the first read is the start's «before»: the session shows after
            return {} if self.reads == 1 else {SID: {"sessionId": SID, "model": self.recorded, "effort": "high",
                                                     "permissionMode": "default"}}
        drive.records = records
        drive.delivered_link = lambda url, want=None: self.links.append(url) or True
        drive.fill = lambda text, prefilled, sid=None: None

        def tree(op, **kw):
            self.events.append((op, kw))
            if op == "set_model":
                return self.replies.pop(0) if self.replies else self.reply
            v = self.ops.get(op, {"ok": True})
            return v() if callable(v) else v
        drive.tree = tree
        drive.click_composer = lambda: self.events.append(("click", {}))
        drive.enter = lambda sid=None: self.events.append(("enter", {}))
        drive.take_back = lambda text: self.events.append(("take_back", {})) or True
        drive.shown_session = lambda: SID
        drive.said = lambda *a: True
        drive.transcript = lambda rec: None
        drive.time = Clock()

    def tearDown(self):
        restore()

    def start(self, model):
        return answer(lambda: drive.new(TEXT, {"set": {"model": model}} if model else None))

    def ops_said(self):
        return [e[0] for e in self.events]

    def set_asks(self):
        return [e[1] for e in self.events if e[0] == "set_model"]

    def test_a_model_perhaps_set_late_is_put_back_all_the_same(self):
        # «unknown»: sent, not answered — the server may still set it. What the page showed BEFORE is the `was`
        self.ops["state"] = {"ok": True, "page_ok": True, "buttons": ["Add", "Model: Opus 5.5 Extra"]}
        self.reply = {"ok": False, "why": "unknown"}
        j = self.start("claude-haiku-5-5")
        self.assertEqual(j["code"], "not-sent")
        self.assertEqual(j["was"], "Opus 5.5", "the door puts it back, later, by a call of its own")
        self.assertEqual(self.ops_said().count("set_model"), 1, "nothing more asked of a server still at it (the fifth reader)")

    def test_a_start_that_ends_not_confirmed_still_says_what_to_put_back(self):
        self.replies = [dict(SET_FROM_OPUS)]
        drive.left = lambda: 0                    # the record never shows within the call
        j = self.start("claude-haiku-5-5")
        self.assertEqual([j["code"], j["was"]], ["not-confirmed", "Opus 5.5"])

    def test_the_model_asked_is_chosen_by_its_name_before_send(self):
        j = self.start("claude-haiku-5-5")
        # TEST CHANGED (2026-12-15, every cold start in the office folder): «set_folder» first, by its path
        self.assertEqual(self.ops_said(), ["set_folder", "state", "set_model", "focus", "overlay", "enter"],
                         "what the page shows read, chosen, the focus back in the box BY NAME (no click), nothing up, "
                         "then Send — never after")
        self.assertEqual(self.set_asks()[0], ASKED, "its socket waits past set_model's own waits (the reader)")
        self.assertEqual([j["ok"], j["id"], j["model"], "mismatch" in j, "restored" in j],
                         [True, SID, "claude-haiku-5-5", False, False], "already so: nothing to put back")

    def model_at_send(self, mid):
        seen, real = [], drive.enter
        drive.enter = lambda *a: seen.append(drive._sending_model) or real(*a)
        self.start(mid)                           # (restore() puts enter back)
        return seen

    def test_send_is_told_the_model_the_start_chose(self):
        self.assertEqual(self.model_at_send("claude-haiku-5-5"), ["Haiku 5.5"])

    def test_send_is_told_no_model_where_the_start_chose_none(self):
        self.assertEqual(self.model_at_send(None), [None])

    def test_another_model_at_send_takes_the_text_back_and_restores_the_page(self):
        self.replies = [dict(SET_FROM_OPUS), {"ok": True, "pressed": "Opus 5.5"}]
        why = "the page no longer shows the model chosen for this message (Haiku 5.5); nothing was sent on another — try again"
        real, drive.enter = drive.enter, lambda *a: why
        try:
            j = self.start("claude-haiku-5-5")
        finally:
            drive.enter = real
        self.assertEqual([j["ok"], j["code"], j["restored"]["ok"]], [False, "not-sent", True])
        self.assertEqual(self.ops_said()[-2:], ["set_model", "take_back"])

    def test_a_model_under_more_models_is_chosen_there(self):
        self.recorded = "claude-opus-5"
        self.start("claude-opus-5")
        self.assertEqual(self.set_asks()[0], {"name": "Opus 5", "more": True, "page": "new", "timeout": drive.SET_MODEL_S})

    def test_a_start_on_another_model_answers_what_the_new_page_showed_and_restores_nothing_itself(self):
        # the door puts it back by `drive restore` once this answers — never this call after Return (the third reader)
        self.replies = [dict(SET_FROM_OPUS)]
        j = self.start("claude-haiku-5-5")
        self.assertEqual(self.ops_said(), ["set_folder", "state", "set_model", "focus", "overlay", "enter"],
                         "nothing pressed after Send")   # TEST CHANGED: «set_folder» first (2026-12-15)
        self.assertEqual(self.links, ["claude://code/new?q=" + __import__("urllib.parse").parse.quote(TEXT)])
        self.assertEqual([j["was"], j["model"], "restored" in j], ["Opus 5.5", "claude-haiku-5-5", False])

    def test_a_closed_menu_before_send_gives_the_focus_back_to_the_box_by_name(self):
        self.ops["overlay"] = {"ok": True, "menu": 6, "dialog": []}
        self.ops["close_menu"] = {"ok": True, "closed": "Model: Opus 5.5 Extra"}
        j = self.start(None)
        self.assertEqual(self.ops_said(), ["set_folder", "overlay", "close_menu", "focus", "enter"])   # TEST CHANGED
        self.assertTrue(j["ok"])

    def test_a_closed_menu_and_a_box_that_will_not_take_the_focus_sends_nothing(self):
        self.ops["overlay"] = {"ok": True, "menu": 6, "dialog": []}
        self.ops["close_menu"] = {"ok": True, "closed": "Model: Opus 5.5 Extra"}
        self.ops["focus"] = {"ok": True, "focused": False}
        j = self.start(None)
        self.assertNotIn("enter", self.ops_said())
        self.assertIn("could not be focused again by name", j["error"])

    def test_a_start_says_it_fills_a_composer_before_its_link_is_handed(self):
        # late_page waits for a page the app shows late only in a call that fills a composer after its link (DGO-3982)
        fills = []
        drive._filling = False
        drive.delivered_link = lambda url, want=None: fills.append(drive._filling) or True
        try:
            self.start(None)
        finally:
            drive._filling = False
        self.assertEqual(fills, [True])

    def busy_then(self, busy, then):
        """The tree's `focus`: «busy» `busy` times (its server took the question and was still on an earlier one when the
        client's wait ended), then `then`."""
        said = [{"ok": False, "why": "busy"}] * busy
        self.ops["focus"] = lambda: said.pop(0) if said else then

    def focus_asks(self):
        return self.ops_said().count("focus")

    # TESTS CHANGED (DGO-3982, 2026-12-24): a start's focus that was not ANSWERED refused it, after 1–5 asks. «Send» is
    # pressed by name after its own read of the page and the whole text and needs no focus: the start goes on after one ask
    def test_a_focus_nobody_answered_is_no_reason_not_to_send(self):
        for why in ("busy", "read failed twice: a read of the app was not answered", "Error: atspi_error: timeout from dbind (1)"):
            with self.subTest(why=why):
                self.events.clear()
                self.reads, drive._focus_unread = 0, False
                self.ops["focus"] = {"ok": False, "why": why}
                j = self.start("claude-haiku-5-5")
                self.assertEqual(self.ops_said(), ["set_folder", "state", "set_model", "focus", "overlay", "enter"])
                self.assertTrue(j["ok"])
                self.assertTrue(drive._focus_unread, "a Return in Send's place reads the focus itself first")

    def test_a_start_that_undoes_what_it_reached_asks_and_refuses_as_ever(self):
        # its refusal needs up to 84 s of its own (the reader): with files, or a priming
        real, drive.focus_named = drive.focus_named, lambda page, late_ends=False: {"ok": False, "why": "busy", "l": late_ends}
        was, drive._resumes = drive._resumes, False
        try:
            self.assertEqual(drive.refocus(), {"ok": False, "why": "busy", "l": False})
            drive._resumes = True
            self.assertIsNone(drive.refocus())
        finally:
            drive.focus_named, drive._resumes = real, was

    def test_after_a_closed_menu_too(self):
        self.ops["overlay"] = {"ok": True, "menu": 6, "dialog": []}
        self.ops["close_menu"] = {"ok": True, "closed": "Model: Opus 5.5 Extra"}
        self.busy_then(9, {"ok": True, "focused": True})
        j = self.start(None)
        self.assertEqual(self.ops_said(), ["set_folder", "overlay", "close_menu", "focus", "enter"])
        self.assertTrue(j["ok"])

    def test_what_a_busy_focus_keeps_covers_the_refusals_own_steps_inside_the_adapters_time(self):
        grace = tree_mod.READ_GRACE
        self.assertEqual(drive.FOCUS_ASK_S, 2 * grace, "a read is waited for READ_GRACE and asked once more (tree.ask)")
        # the refusal after it reads no clock: the model put back (set_model: its wait and a press's 4 s), nothing up
        # over the app (covered_by: its 6 s and a read's grace), the text taken out (a focus, then covered_by again)
        refusal = (drive.SET_MODEL_S + 4) + (6 + grace) + drive.FOCUS_ASK_S + (6 + grace)
        self.assertEqual(refusal, 84)
        ends = drive.DEADLINE - drive.FOCUS_KEEPS + refusal
        self.assertLessEqual(ends + 15, 200, "the adapter ends a call at 200 s (server.mjs `kill`): 15 s of margin")

    def test_a_box_that_reads_not_focused_yet_is_asked_as_ever(self):
        said = [{"ok": True, "focused": False}, {"ok": True, "focused": False}]
        self.ops["focus"] = lambda: said.pop(0) if said else {"ok": True, "focused": True}
        j = self.start("claude-haiku-5-5")
        self.assertEqual(self.focus_asks(), 3)
        self.assertTrue(j["ok"])

    def test_what_did_not_change_every_other_answer_is_said_at_once(self):
        # a guard of what stays, not a test of the change: it passes on the drive as it was
        for answer_, said in (({"ok": False, "why": "no composer"}, "(no composer)"), ({"ok": False, "why": "page"}, "(page)"),
                              ({"ok": False, "why": "late"}, "(late)"), (None, "(not focused)"), ({}, "(not focused)")):
            with self.subTest(answer=answer_):
                self.events.clear()
                self.reads = 0
                self.ops["focus"] = answer_
                j = self.start("claude-haiku-5-5")
                self.assertEqual(self.focus_asks(), 1)
                self.assertIn(said, j["error"])

    def test_a_refused_start_after_its_model_changed_puts_it_back_where_it_stands(self):
        self.replies = [dict(SET_FROM_OPUS), {"ok": True, "pressed": "Opus 5.5"}]
        self.ops["focus"] = {"ok": True, "focused": False}         # the box could not be focused by name
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("enter", self.ops_said(), "nothing sent")
        # TEST CHANGED: «set_folder» first (2026-12-15); the focus asked 5 times before refusing, as after a closed menu —
        # one read right after the picker refused every start at Examplef (DGO-3971, 2026-12-22)
        self.assertEqual(self.ops_said(), ["set_folder", "state", "set_model"] + ["focus"] * 5 + ["set_model", "take_back"],
                         "no link: still on the page")
        self.assertIn("could not be focused by name", j["error"])
        self.assertTrue(j["restored"]["ok"])

    def test_something_up_right_before_send_sends_nothing(self):
        self.ops["overlay"] = {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("enter", self.ops_said())
        self.assertEqual(j["code"], "not-sent")
        self.assertIn("«Need more usage?»", j["error"])

    def test_a_take_back_whose_click_is_refused_keeps_the_first_reason(self):
        self.reply = {"ok": False, "why": "no model named 'Haiku 5.5' in its menu"}

        def refused(text):
            raise drive.Covered("a dialog is up over the app — nothing clicked")
        drive.take_back = refused
        j = self.start("claude-haiku-5-5")
        self.assertIn("Haiku 5.5 could not be set (no model named", j["error"], "the first reason stands")
        self.assertTrue(j.get("left"), "its text said left in the box")

    def test_an_error_on_the_way_is_asked_once_more(self):
        self.replies = [{"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}, {"ok": True}]
        j = self.start("claude-haiku-5-5")
        self.assertEqual(self.ops_said(), ["set_folder", "state", "set_model", "set_model", "focus", "overlay", "enter"])  # TEST CHANGED
        self.assertTrue(j["ok"])

    def test_twice_an_error_sends_nothing(self):
        self.reply = {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}
        j = self.start("claude-haiku-5-5")
        self.assertEqual(self.ops_said().count("set_model"), 2, "once more, never a third")
        self.assertNotIn("enter", self.ops_said())
        self.assertEqual(j["code"], "not-sent")

    def test_unknown_is_never_asked_again(self):
        self.reply = {"ok": False, "why": "unknown"}       # sent, not answered: it may still be pressing
        j = self.start("claude-haiku-5-5")
        self.assertEqual(self.ops_said().count("set_model"), 1)
        self.assertNotIn("enter", self.ops_said())
        self.assertEqual(j["code"], "not-sent")

    def test_a_model_its_catalog_read_cannot_list_is_refused_never_started_on_the_default(self):
        with open(drive.CATALOGS, "w", encoding="utf-8") as f:
            f.write('{"catalog": ')                        # caught mid-write
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("enter", self.ops_said(), "never sent on the composer's default")
        self.assertEqual(j["code"], "not-sent")
        self.assertIn("claude-haiku-5-5 is not in the app's catalog", j["error"])

    def test_a_model_the_tree_could_not_set_sends_nothing_and_takes_the_text_back(self):
        self.reply = {"ok": False, "why": "no model named 'Haiku 5.5' in its menu"}
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("enter", self.ops_said(), "nothing sent on another model")
        self.assertIn("take_back", self.ops_said())
        self.assertEqual([j["ok"], j["code"]], [False, "not-sent"])
        self.assertIn("Haiku 5.5 could not be set (no model named", j["error"])

    def test_no_tree_sends_nothing(self):
        self.reply = None
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("enter", self.ops_said())
        self.assertIn("the app's tree is not here", j["error"])

    def test_a_session_the_app_records_on_another_model_is_answered_with_its_mismatch(self):
        self.recorded = "claude-opus-5-5"
        j = self.start("claude-haiku-5-5")
        self.assertEqual(j["mismatch"], {"asked": "claude-haiku-5-5", "got": "claude-opus-5-5"})
        self.assertEqual(j["model"], "claude-opus-5-5", "the model it really runs on, never the one asked")

    def test_its_1m_window_is_the_same_model(self):
        self.recorded = "claude-haiku-5-5[1m]"
        j = self.start("claude-haiku-5-5")
        self.assertNotIn("mismatch", j)

    def test_no_model_asked_chooses_none(self):
        j = self.start(None)
        self.assertEqual(self.ops_said(), ["set_folder", "overlay", "enter"])   # TEST CHANGED: «set_folder» first
        self.assertTrue(j["ok"])

    def test_a_catalog_model_without_a_name_is_refused_by_name(self):
        self.assertEqual(drive.model_name("claude-haiku-5-5"), "Haiku 5.5")
        self.assertIsNone(drive.model_name("claude-nameless"))
        self.assertIn("is not in the app's catalog", drive.choose_model("claude-nameless")[0])
        self.assertEqual(self.events, [], "the tree is not asked for a name it does not have")

    def test_the_button_names_its_model_whole(self):
        self.assertEqual(drive.model_on("Model: Opus 5.5 Extra"), "Opus 5.5")
        self.assertEqual(drive.model_on("Model: Opus 5 High"), "Opus 5", "«Opus 5» is not «Opus 5.5»")
        self.assertEqual(drive.model_on("Model: Haiku 5.5"), "Haiku 5.5")
        self.assertIsNone(drive.model_on("Permission mode: Bypass permissions"))


class Restore(unittest.TestCase):
    """`drive restore NAME` (the conductor, 15:57Z: «the drive leaves the app as it found it»), asked by the door once a
    start answered `was` — a call of its own, never the start's after Return (the third reader)."""

    def setUp(self):
        catalog_here()
        self.events, self.links, self.link_ok, self.states = [], [], True, None
        self.set_reply = {"ok": True, "model": "Model: Opus 5.5 Extra", "pressed": "Opus 5.5"}

        def tree(op, **kw):
            self.events.append((op, kw))
            if op == "set_model":
                return self.set_reply
            if op == "state":
                return self.states.pop(0) if isinstance(self.states, list) else self.states
            if op == "overlay":
                return self.overlay
            return {"ok": True}
        drive.tree = tree
        self.overlay = {"ok": True, "menu": 0, "dialog": []}

        def link(url, want=None):
            self.links.append(url)
            if self.link_ok is SystemExit:        # the link's own refusal: it prints its line, then exits
                print(json.dumps({"ok": False, "code": "no-app", "error": "the app did not take the link in 20 s; nothing was sent"}))
                raise SystemExit(1)
            return self.link_ok
        drive.delivered_link = link
        drive.time = Clock()

    def tearDown(self):
        restore()

    def test_from_a_session_page_by_the_new_pages_bare_link_then_by_name(self):
        self.states = {"ok": True, "page_ok": False}
        r = drive.restore_model("Opus 5.5")
        self.assertEqual(self.links, ["claude://code/new"])
        self.assertEqual([e[0] for e in self.events], ["overlay", "state", "set_model"])
        self.assertEqual(self.events[-1][1], {"name": "Opus 5.5", "more": False, "page": "new", "timeout": drive.SET_MODEL_S})
        self.assertEqual(r, {"model": "Opus 5.5", "ok": True, "reads": "Model: Opus 5.5 Extra"})

    def test_on_the_new_page_already_set_only_once_it_is_still_and_empty(self):
        self.states = [{"ok": True, "page_ok": True, "text": ""}, {"ok": True, "page_ok": True, "text": "", "stop": False}]
        r = drive.restore_model("Opus 5.5")
        self.assertEqual([self.links, r["ok"]], [[], True], "no link: it is there")

    def test_a_menu_of_the_owners_up_is_never_closed_or_pressed_through(self):
        # the sixth reader: a put-back a minute later, the owner's mode menu open — nothing touched, tried again later
        self.overlay = {"ok": True, "menu": 5, "dialog": []}
        self.states = {"ok": True, "page_ok": True, "text": ""}
        r = drive.restore_model("Opus 5.5")
        self.assertFalse(r["ok"])
        self.assertEqual([e[0] for e in self.events], ["overlay"], "nothing read further, nothing pressed")
        self.assertEqual(self.links, [])

    def test_a_new_page_holding_text_is_left_as_it_is(self):
        self.states = [{"ok": True, "page_ok": True, "text": ""}, {"ok": True, "page_ok": True, "text": "היי הייקו"}]
        r = drive.restore_model("Opus 5.5")
        self.assertFalse(r["ok"])
        self.assertNotIn("set_model", [e[0] for e in self.events], "nothing pressed around a start still there")

    def test_a_link_that_exits_is_this_restores_failure_never_an_answer_of_the_call(self):
        self.states, self.link_ok = {"ok": True, "page_ok": False}, SystemExit
        buf = io.StringIO()
        with redirect_stdout(buf):
            r = drive.restore_model("Opus 5.5")
        self.assertEqual([r["ok"], r["why"]], [False, "the New page did not show"])
        self.assertEqual(buf.getvalue(), "", "its «no-app … nothing was sent» never reaches the door as an answer")
        self.assertNotIn("set_model", [e[0] for e in self.events])


class EnterReturn(unittest.TestCase):
    """«Send» by name, and Return only where Return cannot land on a menu or a dialog (DGO-3491, the third reader)."""

    def setUp(self):
        self.keys, self.answers = [], {}
        drive.press = lambda *k: self.keys.extend(k)
        drive.tree = lambda op, **kw: self.answers.get(op)
        drive._tree = object()                    # the tree loaded, as by the call's earlier questions

    def tearDown(self):
        drive.press = ORIGINAL_PRESS
        drive._tree = False
        restore()

    def test_a_tree_that_is_busy_refuses_and_presses_nothing(self):
        drive._tree_answered = True
        self.answers = {"press": {"ok": False, "why": "busy"}}
        self.assertIn("could not be pressed by name (busy)", drive.enter())
        self.assertEqual([self.keys, drive.pressed], [[], False])

    def test_another_model_on_the_page_at_send_sends_nothing(self):
        drive._tree_answered, drive._sending_model = True, "Opus 5.5"
        asked = []
        real, drive.tree = drive.tree, lambda op, **kw: asked.append((op, kw.get("model"))) or {
            "ok": False, "why": "model", "pressed": False}
        try:
            self.assertIn("no longer shows the model chosen for this message (Opus 5.5)", drive.enter())
        finally:
            drive.tree = real
        self.assertEqual([asked, self.keys, drive.pressed], [[("press", "Opus 5.5")], [], False])

    def test_a_tree_blind_to_the_composer_refuses(self):
        drive._tree_answered = True
        self.answers = {"press": {"ok": False, "why": "composer"}}
        self.assertIsNotNone(drive.enter())
        self.assertEqual(self.keys, [])

    def test_send_not_found_and_nothing_up_return(self):
        drive._tree_answered = True
        self.answers = {"press": {"ok": False, "why": "no button 'Send' in the composer's row"},
                        "overlay": {"ok": True, "menu": 0, "dialog": []}}
        self.assertIsNone(drive.enter())
        self.assertEqual([self.keys, drive.pressed], [["Return"], True])

    def test_send_not_found_and_a_dialog_up_refuses(self):
        drive._tree_answered = True
        self.answers = {"press": {"ok": False, "why": "no button 'Send' in the composer's row"},
                        "overlay": {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}}
        self.assertIsNotNone(drive.enter())
        self.assertEqual(self.keys, [])

    def test_no_tree_here_at_all_return_the_old_way(self):
        drive._tree, drive._tree_answered = False, False
        self.assertIsNone(drive.enter())
        self.assertEqual(self.keys, ["Return"])

    def test_after_a_menu_was_closed_return_only_once_the_box_is_focused_by_name(self):
        # the fourth reader: the closed menu's button holds the focus, and Return there opens it again
        drive._tree_answered, drive._closed_menu = True, True
        self.answers = {"press": {"ok": False, "why": "no button 'Send' in the composer's row"},
                        "overlay": {"ok": True, "menu": 0, "dialog": []}, "focus": {"ok": True, "focused": False}}
        self.assertIsNotNone(drive.enter())
        self.assertEqual(self.keys, [])
        self.answers["focus"] = {"ok": True, "focused": True}
        self.assertIsNone(drive.enter())
        self.assertEqual(self.keys, ["Return"])

    def test_after_a_focus_nobody_answered_return_only_once_the_box_is_focused_by_name(self):
        for says, keys in (({"ok": False, "why": "busy"}, []), ({"ok": True, "focused": False}, []),
                           ({"ok": True, "focused": True}, ["Return"])):
            drive._tree_answered, drive._focus_unread, drive.pressed = True, True, False
            self.answers = {"press": {"ok": False, "why": "no button 'Send' in the composer's row"},
                            "overlay": {"ok": True, "menu": 0, "dialog": []}, "focus": says}
            self.assertEqual(drive.enter() is None, bool(keys), says)
            self.assertEqual(self.keys, keys)


class GoingSession(unittest.TestCase):
    """`drive model` on a going session: its model chosen BY NAME through the tree — never a walk of the menu by key
    counts, whose last item buys credits — and nothing at all without the tree (DGO-3491, the fourth reader)."""

    def setUp(self):
        catalog_here()
        # TEST CHANGED (2026-12-15, fixture only): the effort by keys of a measured screen — switched off while the app's
        # new screen is not (MODE_SETTABLE); the mechanism is unchanged
        drive.MODE_SETTABLE = True
        self.events, self.tree_here = [], True
        self.set_reply = {"ok": True, "pressed": "Haiku 5.5"}
        self.effort_reply = {"ok": True, "pressed": "High"}
        rec = {"sessionId": SID, "model": "claude-haiku-5-5", "effort": "high", "permissionMode": "default"}
        drive.records = lambda: {SID: rec}
        drive.not_idle = lambda sid, **k: None
        drive.not_shown = lambda *a: None
        drive.delivered_link = lambda url, want=None: True
        drive.clip_get = lambda: b""
        drive.selection = lambda *a, **k: ""
        drive.click_composer = lambda: self.events.append(("click", {}))
        drive.press = lambda *k: self.events.append(("keys", k))
        self.keep_keys = drive.menu_keys
        drive.menu_keys = lambda want: self.events.append(("menu_keys", want))

        def tree(op, **kw):
            self.events.append((op, kw))
            if not self.tree_here:
                return None
            return {"focus": {"ok": True, "focused": True}, "set_model": self.set_reply,
                    "set_effort": self.effort_reply}.get(op, {"ok": True})
        drive.tree = tree
        drive.time = Clock()

    def tearDown(self):
        drive.menu_keys = self.keep_keys
        drive.MODE_SETTABLE = False
        restore()

    def test_its_model_is_chosen_by_name_on_its_own_page(self):
        j = answer(lambda: drive.settings(SID, {"model": "claude-haiku-5-5"}))
        self.assertTrue(j["ok"], j)
        sets = [e[1] for e in self.events if e[0] == "set_model"]
        self.assertEqual(sets, [{"name": "Haiku 5.5", "more": False, "page": SID, "timeout": drive.SET_MODEL_S}])
        self.assertNotIn("menu_keys", [e[0] for e in self.events], "no key walk of the model menu")

    def test_no_tree_nothing_at_all(self):
        self.tree_here = False
        j = answer(lambda: drive.settings(SID, {"model": "claude-haiku-5-5"}))
        self.assertEqual(j["code"], "no-tree")
        self.assertEqual([e[0] for e in self.events if e[0] in ("click", "keys", "menu_keys")], [], "nothing clicked or keyed")

    def test_a_model_not_set_presses_no_end_into_a_menu_that_may_still_be_up(self):
        self.set_reply = {"ok": False, "why": "the button reads 'Model: Haiku 5.5', not 'Model: Sonnet 5.5'"}
        j = answer(lambda: drive.settings(SID, {"model": "claude-sonnet-5-5"}))
        self.assertEqual(j["code"], "not-sent")
        self.assertNotIn("keys", [e[0] for e in self.events], "no End: in a menu it lights its last item (the fifth reader)")

    # TEST CHANGED (DGO-3976): the effort is chosen by name (set_effort), never by keys counted from the box; the three
    # tests of the counted keys are these now
    def test_an_effort_alone_by_name_on_its_own_page(self):
        j = answer(lambda: drive.settings(SID, {"effort": "high"}))
        self.assertTrue(j["ok"], j)
        self.assertEqual([e[1] for e in self.events if e[0] == "set_effort"],
                         [{"name": "High", "page": SID, "timeout": drive.SET_MODEL_S}])
        self.assertEqual([e for e in self.events if e[0] in ("click", "keys", "menu_keys", "set_model")], [])

    def own_window(self, wins, active="77", late=0):
        """The app shows SID in a window of its own: the main window's page is another's. → (the answer, the set asks)."""
        title, waits = "Ready", [late]
        rec = dict(drive.records()[SID], title=title)
        keep = {k: getattr(drive, k) for k in ("records", "app_windows", "run", "focused", "tree", "_win", "_frame", "_title")}

        def tree(op, **kw):
            self.events.append((op, dict(kw, frame=drive._frame, title=drive._title)))
            if op == "state" and drive._frame is None:
                return {"ok": True, "page_ok": False, "buttons": []}
            if op == "state" and waits[0]:
                waits[0] -= 1
                return {"ok": False, "why": "window"}
            if op == "set_effort" and drive._frame is None:
                return {"ok": False, "why": "page"}
            return {"ok": True, "page_ok": True}
        try:
            drive.records, drive.app_windows, drive.tree = lambda: {SID: rec}, lambda: wins, tree
            drive.focused = lambda sid: True
            drive.run = lambda *a, **k: type("R", (), {"stdout": (active + "\n").encode()})()
            j = answer(lambda: drive.settings(SID, {"effort": "high"}))
            return j, [e[1] for e in self.events if e[0] == "set_effort"]
        finally:
            for k, v in keep.items():
                setattr(drive, k, v)

    def test_one_in_a_window_of_its_own_is_set_there(self):
        # examplex and Examplen, 2026-12-30: 4 conversations popped out stayed on Medium, each set refused «page»
        j, sets = self.own_window([("5", "Claude"), ("77", "\u200eReady")], late=3)
        self.assertEqual([(s["frame"], s["title"], s["page"]) for s in sets], [("active", "\u200eReady", SID)])
        self.assertTrue(j["ok"], j)

    def test_a_window_that_may_be_anothers_is_never_pressed_in(self):
        for wins, active in (([("5", "Claude"), ("77", "Ready"), ("78", "Ready")], "77"),   # two titled so
                             ([("5", "Claude"), ("77", "Ready")], "5"),                     # it did not come up
                             ([("5", "Claude")], "5")):
            self.events.clear()
            j, sets = self.own_window(wins, active)
            self.assertEqual({s["frame"] for s in sets}, {None}, "the main window's way, which presses on no other page")
            self.assertEqual(j["code"], "not-sent")

    def test_a_window_the_tree_never_reads_as_active_is_left(self):
        j, sets = self.own_window([("77", "Ready")], late=999)
        self.assertEqual({s["frame"] for s in sets}, {None})

    def test_an_effort_the_app_did_not_take_is_said_nothing_keyed(self):
        self.effort_reply = {"ok": False, "why": "no effort named 'High' in its menu"}
        j = answer(lambda: drive.settings(SID, {"effort": "high"}))
        self.assertEqual(j["code"], "not-sent")
        self.assertIn("the effort High could not be set (no effort named 'High' in its menu)", j["error"])
        self.assertEqual([e for e in self.events if e[0] in ("click", "keys", "menu_keys")], [])

    def test_an_effort_asked_and_not_answered_in_time_is_what_the_record_says(self):
        # local_fa707bf0, 2026-12-22 17:41Z: Max was set, and the answer said «not changed: could not be set (unknown)»
        class Runs(Clock):                        # the record is read for a while: a clock that goes on
            now = 0.0

            def sleep(self, s):
                self.now += s

            def monotonic(self):
                return self.now
        drive.time = Runs()
        self.effort_reply = {"ok": False, "why": "unknown"}
        j = answer(lambda: drive.settings(SID, {"effort": "high"}))
        self.assertEqual([j["ok"], j.get("effort")], [True, "high"])
        j = answer(lambda: drive.settings(SID, {"effort": "max"}))
        self.assertEqual([j["ok"], j["code"]], [False, "not-confirmed"])
        self.assertIn("the app's record says", j["error"])

    def test_a_model_then_its_effort(self):
        j = answer(lambda: drive.settings(SID, {"model": "claude-haiku-5-5", "effort": "high"}))
        self.assertTrue(j["ok"], j)
        said = [e[0] for e in self.events]
        self.assertLess(said.index("set_model"), said.index("set_effort"))
        self.effort_reply = {"ok": False, "why": "page"}
        j = answer(lambda: drive.settings(SID, {"model": "claude-haiku-5-5", "effort": "high"}))
        self.assertEqual(j["code"], "not-confirmed", "its model is set already")

    def test_a_session_in_a_turn_is_changed_one_that_waits_on_its_person_never(self):
        drive.not_idle = ORIGINAL["not_idle"]
        kept, drive.status = drive.status, lambda sid: ("busy", None)
        try:
            self.assertTrue(answer(lambda: drive.settings(SID, {"effort": "high"}))["ok"])
            del self.events[:]
            drive.status = lambda sid: ("waiting", "a question")
            self.assertEqual(answer(lambda: drive.settings(SID, {"effort": "high"}))["code"], "waiting")
            self.assertEqual(self.events, [])
        finally:
            drive.status = kept


class NoClickOverAMenuOrADialog(unittest.TestCase):
    """issues/the-drives-pixel-click-into-the-composer-…-opened-a-purchase-dialog.yaml: 2026-12-14 the composer's click
    landed on an open model menu's «Buy credits» and the app's purchase dialog opened, «Pay $95.94 now» under the next
    click. Every click on the composer's place asks the tree first."""

    def setUp(self):
        self.clicks, self.asked, self.answers = [], [], {}

        class Done:
            def __init__(self, out=b""):
                self.stdout, self.returncode = out, 0

        def run(*a, **k):
            if "getwindowgeometry" in a:
                return Done(b"WINDOW=1\nX=0\nY=0\nWIDTH=1024\nHEIGHT=768\nSCREEN=0\n")
            if "click" in a:
                self.clicks.append(a)
            return Done()
        drive.run = run
        drive.window = lambda: "w1"
        drive._middle = (("w1", "1024", "768"), 600)

        def tree(op, **kw):
            self.asked.append(op)
            return self.answers.get(op)
        drive.tree = tree
        drive.time = Clock()

    def tearDown(self):
        restore()

    def test_a_dialog_up_refuses_the_click(self):
        self.answers = {"overlay": {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}}
        with self.assertRaises(drive.Covered) as e:
            drive.click_composer()
        self.assertIn("«Need more usage?»", str(e.exception))
        self.assertEqual(self.clicks, [], "nothing clicked")
        self.assertNotIn("close_menu", self.asked, "a dialog is never acted on")

    def test_a_menu_up_is_closed_by_its_own_button_then_the_click_goes(self):
        self.answers = {"overlay": {"ok": True, "menu": 7, "dialog": []},
                        "close_menu": {"ok": True, "closed": "Model: Opus 5.5 Extra"}}
        drive.click_composer()
        self.assertEqual(self.asked, ["overlay", "close_menu"])
        self.assertEqual(len(self.clicks), 1)

    def test_a_menus_close_is_given_the_time_the_call_has_and_asked_once(self):
        """DGO-3979, the reader of 05958dcfe: asked with a fixed 4 s the tree had no time for one look after reads of
        2.4 s, and a menu that closed was refused. The wait follows the call's own time: 26 s with the call ahead of
        it, what is left less the 40 s the rest needs, and never under the 4 s it always had."""
        self.answers = {"overlay": {"ok": True, "menu": 7, "dialog": []},
                        "close_menu": {"ok": True, "closed": "Model: Opus 5.5 Extra"}}
        waits, kept = [], drive.tree

        def tree(op, **kw):
            if op == "close_menu":
                waits.append(kw.get("timeout"))
            return kept(op, **kw)
        drive.tree = tree
        for has in (150.0, 60.0, 30.0, -5.0):
            drive.left = lambda has=has: has
            drive.click_composer()
        self.assertEqual(waits, [26.0, 20.0, 4.0, 4.0])
        self.assertEqual(self.asked.count("close_menu"), 4, "one ask for each click: a menu is never pressed twice")

    def test_a_menu_that_does_not_close_refuses_the_click(self):
        self.answers = {"overlay": {"ok": True, "menu": 7, "dialog": []},
                        "close_menu": {"ok": False, "why": "a menu is up and 0 button(s) say they opened it"}}
        with self.assertRaises(drive.Covered):
            drive.click_composer()
        self.assertEqual(self.clicks, [])

    def test_a_tree_that_cannot_read_the_screen_refuses_the_click(self):
        self.answers = {"overlay": {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}}
        with self.assertRaises(drive.Covered):
            drive.click_composer()
        self.assertEqual(self.clicks, [])

    def test_a_tree_that_answered_in_this_call_and_went_silent_refuses_the_click(self):
        # the reader: a set_model still running holds the tree; its silence is never «no tree, the old way»
        drive._tree_answered = True
        self.answers = {}
        with self.assertRaises(drive.Covered) as e:
            drive.click_composer()
        self.assertIn("stopped answering", str(e.exception))
        self.assertEqual(self.clicks, [])

    def test_nothing_up_the_click_goes(self):
        self.answers = {"overlay": {"ok": True, "menu": 0, "dialog": []}}
        drive.click_composer()
        self.assertEqual([self.asked, len(self.clicks)], [["overlay"], 1])

    def test_no_tree_here_at_all_the_old_way(self):
        drive._tree_answered = False                       # an office whose app has no tree: it never answered
        self.answers = {}
        drive.click_composer()
        self.assertEqual(len(self.clicks), 1)

    def test_a_refused_click_inside_a_start_sends_nothing(self):
        catalog_here()
        self.answers = {"overlay": {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}}
        drive.records = lambda: {}
        drive.delivered_link = lambda url, want=None: True
        drive.fill = lambda text, prefilled, sid=None: drive.click_composer()   # the box clicked before its read
        entered = []
        drive.enter = lambda sid=None: entered.append(1)
        # TEST CHANGED (2026-12-15, the office folder) — its fixture only: the fake answers new()'s new question, the
        # folder already so, so the start reaches the click this test is about; its assertions are as they were
        self.answers["set_folder"] = {"ok": True, "already": True, "folder": "Folder: digital-office"}
        caught = None
        with redirect_stdout(io.StringIO()):
            try:
                drive.new(TEXT)
            except drive.Covered as e:            # it reaches main, whose answer is «not-sent: nothing was sent»
                caught = e
        self.assertIsNotNone(caught)
        self.assertEqual([entered, self.clicks], [[], []])


if __name__ == "__main__":
    unittest.main()
