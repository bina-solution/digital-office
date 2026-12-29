#!/usr/bin/env python3
"""test_drive_send_ready — a start's Send in one question: the page holds all of it, or the answer names what is missing and
only that is done (DGO-3982; drive.send_ready). The fake page below holds what a start sets and says what is not so.

    python3 apps/bina-claude/desktop/test_drive_send_ready.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import unittest
from pathlib import Path

_p = Path(__file__).with_name("test_drive_model.py")
_l = importlib.machinery.SourceFileLoader("tdm", str(_p))
tdm = importlib.util.module_from_spec(importlib.util.spec_from_loader("tdm", _l))
_l.exec_module(tdm)
drive = tdm.drive
WANT = os.path.realpath(drive.OFFICE)


class Ready(tdm.NewOnItsModel):
    """The steps' own fixture, the page a thing that remembers what was set on it."""

    def setUp(self):
        super().setUp()
        drive.READY, drive._ready_late, drive._tree = True, 0, True
        self.page = {"folder": None, "model": None, "effort": "Medium"}
        self.up, self.press = [], None            # what is over the app; a press's answers given in order, else the page's
        self.rests, self.real_rests = False, drive.resting_here
        drive.resting_here = lambda text: self.rests
        self.kept, self.real_left = {}, drive.left_was
        drive.left_was = lambda: self.kept
        inner = drive.tree

        def tree(op, **kw):
            if op == "press":
                self.events.append((op, kw))
                if self.press:
                    return self.press.pop(0)
                r = kw["ready"]
                off = list(self.up) + [k for k, w in (("folder", r["folder"]), ("model", kw.get("model")),
                                                      ("effort", r.get("effort"))) if w and self.page[k] != w]
                return {"ok": True} if not off else {"ok": False, "why": "not ready", "off": off, "pressed": False}
            got = inner(op, **kw)
            if op == "set_folder" and got.get("ok"):
                self.page["folder"] = kw["path"]
            if op == "set_model" and got.get("ok"):
                self.page["model"] = kw["name"]
            if op == "set_effort" and got.get("ok"):
                self.page["effort"] = kw["name"]
            return got
        drive.tree = tree

    def tearDown(self):
        drive.READY, drive._ready_late, drive.resting_here, drive.left_was = False, 0, self.real_rests, self.real_left
        super().tearDown()

    def begin(self, model="claude-haiku-5-5", **more):
        return tdm.answer(lambda: drive.new(tdm.TEXT, {"set": {**({"model": model} if model else {}), **more}}))

    def test_a_page_that_holds_all_of_it_is_sent_in_one_question(self):
        self.rests, self.page = True, {"folder": WANT, "model": "Haiku 5.5", "effort": "Medium"}
        j = self.begin()
        self.assertEqual(self.ops_said(), ["press"], "no folder, no model, no focus, no look: one question, and Send")
        self.assertEqual([j["ok"], j["folder"]], [True, "Folder: " + os.path.basename(WANT)])
        asked = self.events[0][1]
        self.assertEqual([asked["text"], asked["model"], asked["ready"]], [tdm.TEXT, "Haiku 5.5", {"folder": WANT}])

    def test_a_fresh_page_on_the_right_model_takes_its_folder_and_is_sent(self):
        self.page["model"] = "Haiku 5.5"
        self.assertTrue(self.begin()["ok"])
        self.assertEqual(self.ops_said(), ["set_folder", "press"])

    def test_only_what_is_missing_is_done(self):
        self.rests, self.page = True, {"folder": WANT, "model": "Opus 5.5", "effort": "Medium"}
        self.assertTrue(self.begin()["ok"])
        self.assertEqual(self.ops_said(), ["press", "state", "set_model", "press"], "the folder is not asked for again")

    def test_an_effort_missing_after_the_model_is_set_and_then_sent(self):
        self.page["model"] = "Haiku 5.5"
        level = next(e for e in drive.EFFORTS if drive.effort_name(e) not in (None, "Medium"))
        self.assertTrue(self.begin(effort=level)["ok"])
        self.assertEqual(self.ops_said(), ["set_folder", "press", "state", "set_effort", "press"])

    def test_something_up_over_the_app_is_never_sent_under(self):
        self.up = ["dialog"]
        self.ops["overlay"] = {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}
        self.page["model"] = "Haiku 5.5"
        j = self.begin()
        self.assertFalse(j["ok"])
        self.assertNotIn("enter", self.ops_said())

    def test_a_press_that_may_have_been_made_is_never_made_again(self):
        self.rests, self.press = True, [{"ok": False, "why": "unknown"}]
        self.ops["outcome"] = {"ok": False, "why": "busy"}
        self.begin()
        self.assertEqual(self.ops_said(), ["press"] + ["outcome"] * drive.OUTCOME_ASKS, "the app's record decides (said) — as enter() takes it")

    def test_late_it_is_asked_twice_a_call_and_the_steps_go_on_as_ever(self):
        self.rests = True
        self.press = [{"ok": False, "why": "read failed twice: a read of the app was not answered", "pressed": False}] * 5
        self.assertTrue(self.begin()["ok"])
        self.assertEqual(self.ops_said(), ["press", "set_folder", "press", "state", "set_model", "overlay", "enter"])

    def test_a_model_step_not_needed_still_holds_send_to_the_model(self):
        self.rests, self.page = True, {"folder": WANT, "model": "Haiku 5.5", "effort": "Medium"}
        level = next(e for e in drive.EFFORTS if drive.effort_name(e) not in (None, "Medium"))
        late = {"ok": False, "why": "read failed twice: a read of the app was not answered", "pressed": False}
        self.press = [{"ok": False, "why": "not ready", "off": ["effort"], "pressed": False}, late, late]
        self.assertTrue(self.begin(effort=level)["ok"])
        self.assertEqual(self.ops_said()[-1], "enter")
        self.assertEqual(drive._sending_model, "Haiku 5.5", "what enter() has its press checked against")

    def lost_again(self, times, **more):
        """The page's folder is set, and gone again by the next question — `times` over."""
        self.page["model"] = "Haiku 5.5"
        self.press = [{"ok": False, "why": "not ready", "off": ["folder"], "pressed": False}] * times
        return self.begin(**more)

    def test_a_folder_the_page_lost_again_is_chosen_once_more(self):
        self.assertTrue(self.lost_again(1)["ok"])
        self.assertEqual(self.ops_said(), ["set_folder", "press", "set_folder", "press"])

    def test_what_the_second_choice_undid_is_done_again(self):
        self.page["model"] = "Haiku 5.5"
        level = next(e for e in drive.EFFORTS if drive.effort_name(e) not in (None, "Medium"))
        no = lambda *off: {"ok": False, "why": "not ready", "off": list(off), "pressed": False}
        self.press = [no("folder"), no("effort")]
        self.assertTrue(self.begin(effort=level)["ok"])
        self.assertEqual([o for o in self.ops_said() if o in ("set_folder", "set_effort", "enter")],
                         ["set_folder", "set_folder", "set_effort", "enter"])

    def test_a_named_folder_that_does_not_hold_is_never_sent_without(self):
        j = self.lost_again(9, folder=drive.OFFICE)
        self.assertEqual([j["ok"], j["code"]], [False, "not-sent"])
        self.assertNotIn("enter", self.ops_said())

    def test_a_folder_lost_is_not_forgotten_by_a_later_answer_that_never_came(self):
        self.page["model"] = "Opus 5.5"
        late = {"ok": False, "why": "read failed twice: a read of the app was not answered", "pressed": False}
        self.press = [{"ok": False, "why": "not ready", "off": ["folder", "model"], "pressed": False}, late]
        self.assertTrue(self.begin(folder=drive.OFFICE)["ok"])
        self.assertEqual(self.ops_said(), ["set_folder", "press", "state", "set_model", "press", "set_folder", "press"])

    def test_an_unnamed_folder_that_does_not_hold_is_said(self):
        j = self.lost_again(9)
        self.assertEqual([j["ok"], j.get("folder"), j["folder_not_set"]], [True, None, "the page lost it again"])

    def test_a_mode_dialog_in_the_second_choice_is_the_same_refusal_as_in_the_first(self):
        real, said = drive.start_folder, []
        fd = next(iter(drive.MODE_OF_DIALOG))
        drive.start_folder = lambda meta: said.append(1) or ({"ok": True, "folder": "Folder: x"} if len(said) == 1
                                                             else {"ok": True, "dialog": fd})
        try:
            j = self.lost_again(9, mode=drive.MODE_OF_DIALOG[fd])
        finally:
            drive.start_folder = real
        self.assertEqual([j["ok"], j["code"]], [False, "mode-unconfirmed"])

    def test_an_effort_read_on_another_model_is_not_kept(self):
        self.rests, self.page = True, {"folder": WANT, "model": "Opus 5.5", "effort": "Medium"}
        level = next(e for e in drive.EFFORTS if drive.effort_name(e) not in (None, "Medium"))
        self.press = [{"ok": False, "why": "not ready", "off": ["model"], "pressed": False}]
        real, drive.left = drive.left, lambda: 85.0      # too little to ask before the effort
        try:
            self.begin(effort=level)
        finally:
            drive.left = real
        self.assertIn("set_effort", self.ops_said())

    def test_it_is_not_asked_for_a_start_it_is_not_for(self):
        self.rests = True
        for meta in ({"files": ["/x"], "set": {}}, {"nowait": True}, {"set": {"model": "claude-nobody-knows"}}):
            drive._resumes = not meta.get("nowait") and not meta.get("files")
            self.assertIsNone(drive.send_ready(tdm.TEXT, meta), meta)
        self.kept = {"model": "Opus 5.5"}         # a page left on another start's model, and none named here
        drive._resumes = True
        self.assertIsNone(drive.send_ready(tdm.TEXT, {"set": {}}))
        self.assertNotIn("press", self.ops_said())


# (the steps' own tests are test_drive_model's: only the ones above run here)
for _n in dir(tdm.NewOnItsModel):
    if _n.startswith("test_"):
        setattr(Ready, _n, None)

if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0], "Ready", *sys.argv[1:]])
