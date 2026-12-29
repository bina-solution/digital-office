#!/usr/bin/env python3
"""test_drive_folder — every new session the office's door starts begins in the OFFICE folder, chosen on the New page by
its path (the conductor, 2026-12-15).

Read in the app's code (claude-desktop 4.4212.0): the New page clears its folder at every mount
(`setSelectedFolder(null)`) and shows «Folder: Start from scratch». 120 of the app's 125 sessions here had started in a
scratch folder, where the office's project instructions (AGENTS.md) are never read and a permission mode's yes is asked
every time. Now `new` asks the tree's `set_folder` with the office's real path — or the folder the start itself names —
before the text is read, and says in its answer which folder the session started in. Checked with a fake tree and fake
records.
    python3 apps/bina-claude/desktop/test_drive_folder.py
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
ORIGINAL = {k: getattr(drive, k) for k in ("records", "delivered_link", "fill", "tree", "enter", "take_back", "mode_first",
                                             "shown_session", "said", "transcript", "time", "OFFICE")}
TEXT = "היי"
SID = "local_folder"
SET = {"ok": True, "folder": "Folder: digital-office", "pressed": "/x/digital-office", "was": "Folder: Start from scratch"}


class Clock:
    def sleep(self, s):
        pass

    def monotonic(self):
        return 0.0

    def time(self):
        return 1.0


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class NewInTheOfficeFolder(unittest.TestCase):
    def setUp(self):
        self.office = tempfile.mkdtemp()
        drive.OFFICE = self.office
        self.events, self.fills, self.reply, self.reads = [], [], dict(SET), 0

        def records():
            self.reads += 1                       # the first read is the start's «before»: the session shows after
            return {} if self.reads == 1 else {SID: {"sessionId": SID, "model": "claude-opus-5-5", "effort": "high",
                                                     "permissionMode": "default"}}
        drive.records = records
        drive.delivered_link = lambda url, want=None: self.events.append(("link", url)) or True
        drive.fill = lambda text, prefilled, sid=None: self.fills.append(prefilled) or self.events.append(("fill", {}))

        self.overlay = {"ok": True, "menu": 0, "dialog": []}

        def tree(op, **kw):
            self.events.append((op, kw))
            if op == "set_folder":
                return self.reply
            return {"ok": True, "focused": True} if op == "focus" else self.overlay
        drive.tree = tree
        drive.enter = lambda sid=None: self.events.append(("enter", {}))
        drive.take_back = lambda text: True
        drive.shown_session = lambda: SID
        drive.said = lambda *a: True
        drive.transcript = lambda rec: None
        drive.time = Clock()

    def tearDown(self):
        for k, v in ORIGINAL.items():
            setattr(drive, k, v)
        drive.typed = drive.pressed = False
        drive._sending = None
        drive._tree_answered = False
        drive._closed_menu = False

    def start(self, meta=None):
        return answer(lambda: drive.new(TEXT, meta))

    def asks(self):
        return [kw for op, kw in self.events if op == "set_folder"]

    def test_the_office_folder_is_chosen_by_its_real_path_after_the_link_and_before_the_text_is_read(self):
        j = self.start()
        self.assertEqual(self.asks(), [{"path": os.path.realpath(self.office), "page": "new", "timeout": drive.SET_FOLDER_S}])
        order = [e[0] for e in self.events]
        self.assertLess(order.index("link"), order.index("set_folder"), "on the New page the link opened")
        self.assertLess(order.index("set_folder"), order.index("fill"), "before the text is read")
        self.assertEqual([j["ok"], j["folder"]], [True, "Folder: digital-office"], "its answer says where it started")

    def test_a_link_to_the_office_is_followed_to_its_real_path(self):
        link = os.path.join(tempfile.mkdtemp(), "office")
        os.symlink(self.office, link)             # as /workspace/office → the checkout
        drive.OFFICE = link
        self.start()
        self.assertEqual(self.asks()[0]["path"], os.path.realpath(self.office))

    def test_a_folder_chosen_now_has_the_text_read_as_any_other(self):
        self.start()
        self.assertEqual(self.fills, [False], "the box may have been redrawn: read back, pasted again unless whole")

    def test_a_folder_already_so_keeps_the_links_own_text(self):
        self.reply = {"ok": True, "folder": "Folder: digital-office", "already": True}
        self.start()
        self.assertEqual(self.fills, [True])

    def test_a_start_that_names_its_own_folder_keeps_it(self):
        own = tempfile.mkdtemp()
        self.start({"folder": own})
        self.assertEqual(self.asks()[0]["path"], os.path.realpath(own))

    def test_a_folder_that_is_no_absolute_path_is_never_taken(self):
        self.start({"folder": "elsewhere"})
        self.assertEqual(self.asks()[0]["path"], os.path.realpath(self.office))

    def test_a_folder_not_set_lets_the_start_go_on_and_says_why(self):
        self.reply = {"ok": False, "why": "the folder menu has 0 item(s) for /x — nothing chosen"}
        j = self.start()
        self.assertIn(("enter", {}), self.events, "the start went on")
        self.assertEqual([j["ok"], j["folder_not_set"]], [True, self.reply["why"]])
        self.assertNotIn("folder", j)
        self.assertEqual(self.fills, [True], "nothing chosen: the link's own text")

    def test_no_tree_lets_the_start_go_on_and_says_so(self):
        self.reply = None
        j = self.start()
        self.assertEqual([j["ok"], j["folder_not_set"]], [True, "no tree"])

    def test_a_folder_asked_under_set_is_the_starts_own(self):
        own = tempfile.mkdtemp()
        self.start({"set": {"folder": own}})
        self.assertEqual(self.asks()[0]["path"], os.path.realpath(own))

    def test_a_folder_the_start_named_and_could_not_be_set_sends_nothing(self):
        """The reader: «a start that explicitly asks for another folder keeps it» — or nothing is sent, never scratch."""
        own = tempfile.mkdtemp()
        self.reply = {"ok": False, "why": "the folder menu has 0 item(s) for " + own + " — nothing chosen"}
        j = self.start({"set": {"folder": own}})
        self.assertNotIn(("enter", {}), self.events, "nothing sent")
        self.assertEqual([j["ok"], j["code"]], [False, "not-sent"])
        self.assertIn("the folder this start asked for, " + own + ", could not be set", j["error"])

    def test_pressed_and_not_read_back_has_the_text_read_as_any_other(self):
        """The reader: once its item is pressed, the box may be redrawn whatever the answer — never the link's own."""
        self.reply = {"ok": False, "why": "chosen, and the button reads «Folder: x»", "pressed": "/x", "opened": True}
        j = self.start()
        self.assertEqual(self.fills, [False])
        self.assertTrue(j["ok"])

    def test_its_menu_opened_puts_the_focus_back_in_the_box_by_name_before_send(self):
        """The reader: a menu closed by its own button leaves the focus on it — Return there would open it again."""
        self.reply = dict(SET, opened=True)
        self.start()
        order = [e[0] for e in self.events]
        self.assertIn("focus", order)
        self.assertLess(order.index("focus"), order.index("enter"))
        self.assertEqual([kw for op, kw in self.events if op == "focus"], [{"page": "new"}])

    def test_the_folders_own_bypass_confirmation_refuses_a_start_in_that_mode(self):
        """The app keeps a mode per folder: choosing the office asked «Bypass all permissions?» — a start in that mode is
        refused as mode-unconfirmed (its dialog left by its own Cancel), as any such start is (the reader)."""
        self.reply = dict(SET, opened=True, dialog="Bypass all permissions?")
        j = self.start({"set": {"mode": "bypassPermissions"}})
        self.assertNotIn(("enter", {}), self.events)
        self.assertEqual(j["code"], "mode-unconfirmed")
        self.assertIn(drive.MODE_STEP, j["error"])

    def test_the_folders_own_confirmation_does_not_stop_a_start_that_asked_no_mode(self):
        self.reply = dict(SET, opened=True, dialog="Bypass all permissions?")
        j = self.start()
        self.assertTrue(j["ok"], j)

    def test_too_little_time_left_asks_nothing_and_the_start_goes_on(self):
        keep = drive.started
        drive.started = -(drive.DEADLINE - drive.SET_FOLDER_S - 20)   # the test's clock reads 0: too little left
        try:
            j = self.start()
        finally:
            drive.started = keep
        self.assertEqual(self.asks(), [], "not asked")
        self.assertIn(("enter", {}), self.events, "the start went on")
        self.assertEqual(j["folder_not_set"], "too little time left in this call to set it")

    def no_mode_keys(self):
        drive.mode_first = lambda want, ours: self.events.append(("mode_first", want)) or None

    def test_each_mode_dialog_refuses_only_the_start_in_its_own_mode(self):
        """The reader, round 2: «Bypass all permissions?» from the folder's own mode never refuses a start in «auto»."""
        self.no_mode_keys()
        self.reply = dict(SET, opened=True, dialog="Bypass all permissions?")
        drive.MODE_SETTABLE = True                # the pairing on a screen whose mode CAN be set (756c9a07f guards it off)
        try:
            j = self.start({"set": {"mode": "auto"}})
        finally:
            drive.MODE_SETTABLE = False
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["folder_dialog"], "Bypass all permissions?", "said in its answer")
        self.assertIn(("mode_first", {"mode": "auto"}), self.events, "its own mode set as asked")

    def test_enable_auto_refuses_a_start_in_auto(self):
        # on a screen whose mode CAN be set — else the guard refuses «auto» before the folder is asked (the reader)
        self.reply = dict(SET, opened=True, dialog="Enable auto mode?")
        drive.MODE_SETTABLE = True
        try:
            j = self.start({"set": {"mode": "auto"}})
        finally:
            drive.MODE_SETTABLE = False
        self.assertEqual(j["code"], "mode-unconfirmed")
        self.assertIn("«Enable auto mode?»", j["error"], "refused by the folder's own dialog, not the guard")
        self.assertEqual(len(self.asks()), 1, "the folder was asked")

    def test_the_focus_back_before_send_is_asked_again_while_a_menu_settles(self):
        """Measured on the screen of 2026-12-15: right after a menu closed, focus by name said «not focused»; 1 s later,
        focused — the 03:07:46Z priming was refused on the first answer."""
        answers = [{"ok": True, "focused": False}, {"ok": True, "focused": False}, {"ok": True, "focused": True}]
        self.reply = dict(SET, opened=True)
        keep = drive.tree

        def tree(op, **kw):
            if op == "focus":
                self.events.append((op, kw))
                return answers.pop(0) if answers else {"ok": True, "focused": True}
            return keep(op, **kw)
        drive.tree = tree
        j = self.start()
        self.assertTrue(j["ok"], j)
        self.assertEqual([e[0] for e in self.events].count("focus"), 3, "asked again, then Send")
        self.assertIn(("enter", {}), self.events)

    def test_the_new_refusals_take_the_links_text_back(self):
        backs = []
        drive.take_back = lambda text: backs.append(text) or True
        self.reply = dict(SET, opened=True, dialog="Bypass all permissions?")
        self.start({"set": {"mode": "bypassPermissions"}})
        self.assertEqual(backs, [TEXT], "taken back out of the New page")

    def test_a_dialog_cancelled_and_gone_lets_a_plain_start_go_on(self):
        """The reader, round 3: its Cancel may undo the choice (the chip not read back) — never taken for «still up»."""
        self.reply = {"ok": False, "why": "chosen, and the button reads «Folder: Start from scratch»",
                      "dialog": "Bypass all permissions?", "pressed": "/x", "opened": True}
        j = self.start()
        self.assertTrue(j["ok"], j)
        self.assertEqual(j["folder_dialog"], "Bypass all permissions?")

    def test_enable_auto_never_refuses_a_start_in_bypass(self):
        self.no_mode_keys()
        self.reply = dict(SET, opened=True, dialog="Enable auto mode?")
        j = self.start({"set": {"mode": "bypassPermissions"}})
        self.assertTrue(j["ok"], j)

    def test_a_dialog_still_up_after_its_cancel_sends_nothing(self):
        self.reply = {"ok": False, "why": "STILL UP", "dialog": "Trust this workspace?", "pressed": "/x", "opened": True,
                      "dialog_up": True}
        j = self.start()
        self.assertNotIn(("enter", {}), self.events)
        self.assertNotIn("fill", [e[0] for e in self.events], "nothing pasted under it")
        self.assertIn("«Trust this workspace?», and it is still up", j["error"])

    def test_a_step_that_did_not_end_cleanly_pastes_nothing_under_a_dialog(self):
        """The reader, round 4: an answer lost (or an error after its press, or a dialog up before it) — the screen is read
        before anything is pasted: a dialog up refuses the start."""
        self.reply = {"ok": False, "why": "unknown"}
        self.overlay = {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"]}
        j = self.start()
        self.assertNotIn("fill", [e[0] for e in self.events], "nothing pasted")
        self.assertNotIn(("enter", {}), self.events)
        self.assertIn("a dialog is up over the app («Bypass all permissions?»)", j["error"])

    def test_a_clean_step_reads_nothing_more(self):
        self.start()
        order = [e[0] for e in self.events]
        self.assertLess(order.index("fill"), order.index("overlay"), "only the read right before Send")

    def test_a_lost_answer_is_read_as_pressed_and_opened(self):
        """The reader, round 2: «unknown» — sent, not answered: it may have opened its menu and pressed the item."""
        self.reply = {"ok": False, "why": "unknown"}
        self.start()
        self.assertEqual(self.fills, [False], "the box read as possibly redrawn")
        self.assertIn("focus", [e[0] for e in self.events], "the focus put back in the box by name")


if __name__ == "__main__":
    unittest.main(verbosity=2)
