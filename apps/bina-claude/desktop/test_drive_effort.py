#!/usr/bin/env python3
"""A new session's effort (DGO-3976): asked with its start, chosen by name after its model and before Send, read back in
the app's record. On 2026-12-22, after the app was signed in to another account, every session opened on Medium and
nothing said so. One that cannot be set never loses the message: the start goes on and its answer says it."""
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("test_drive_model", str(Path(__file__).with_name("test_drive_model.py")))
base = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_drive_model", _l))
_l.exec_module(base)
drive, answer, SID, TEXT = base.drive, base.answer, base.SID, base.TEXT


class NewOnItsEffort(unittest.TestCase):
    def setUp(self):
        base.catalog_here()
        self.asked, self.reads, self.recorded = [], 0, "xhigh"
        self.efforts = [{"ok": True, "pressed": "Extra", "was": "Model: Opus 5.5 Medium"}]
        self.over = {"ok": True, "menu": 0, "dialog": []}

        def records():
            self.reads += 1
            return {} if self.reads == 1 else {SID: {"sessionId": SID, "model": "claude-opus-5-5", "effort": self.recorded,
                                                     "permissionMode": "default"}}

        def tree(op, **kw):
            self.asked.append((op, kw))
            if op == "set_effort":
                return self.efforts.pop(0) if len(self.efforts) > 1 else self.efforts[0]
            return {"focus": {"ok": True, "focused": True}, "overlay": self.over,
                    "set_model": {"ok": True, "pressed": None}}.get(op, {"ok": True, "page_ok": False})
        drive.records, drive.tree = records, tree
        drive.delivered_link = lambda url, want=None: True
        drive.fill = lambda text, prefilled, sid=None: None
        drive.enter = lambda sid=None: self.asked.append(("enter", {}))
        drive.take_back = lambda text: True
        drive.shown_session = lambda: SID
        drive.said = lambda *a: True
        drive.transcript = lambda rec: None
        drive.time = base.Clock()

    def tearDown(self):
        base.restore()
        drive._was_effort = None

    def start(self, **s):
        return answer(lambda: drive.new(TEXT, {"set": s}))

    def ops(self):
        return [o for o, _ in self.asked]

    def test_chosen_by_name_after_its_model_and_before_send(self):
        j = self.start(model="claude-opus-5-5", effort="xhigh")
        self.assertEqual([j["ok"], j["effort"], j["was_effort"]], [True, "xhigh", "medium"])
        self.assertNotIn("effort_mismatch", j)
        self.assertEqual([k for o, k in self.asked if o == "set_effort"],
                         [{"name": "Extra", "page": "new", "timeout": drive.SET_MODEL_S}])
        ops = self.ops()
        self.assertLess(ops.index("set_model"), ops.index("set_effort"))
        self.assertLess(ops.index("set_effort"), len(ops) - 1 - ops[::-1].index("focus"))
        self.assertLess(len(ops) - 1 - ops[::-1].index("focus"), ops.index("enter"), "the box focused again, then Send")

    def test_one_that_cannot_be_set_never_loses_the_message_and_is_said(self):
        self.efforts, self.recorded = [{"ok": False, "why": "no effort named 'Extra' in its menu"}], "medium"
        j = self.start(effort="xhigh")
        self.assertEqual(j["ok"], True)
        self.assertEqual(j["effort_mismatch"], {"asked": "xhigh", "got": "medium",
                                                "why": "no effort named 'Extra' in its menu"})
        self.assertIn("enter", self.ops())

    def test_a_bus_timeout_is_asked_once_more(self):
        self.efforts = [{"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}, {"ok": True, "pressed": "Extra"}]
        self.assertTrue(self.start(effort="xhigh")["ok"])
        self.assertEqual(self.ops().count("set_effort"), 2)

    def test_a_lost_answer_still_says_what_the_page_showed_before(self):
        """The level may be set all the same, late: the door must know what to put the New page back on."""
        kept = drive.tree
        drive.tree = lambda op, **kw: ({"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 High"]}
                                       if op == "state" else kept(op, **kw))
        self.efforts, self.recorded = [{"ok": False, "why": "unknown"}], "max"
        j = self.start(effort="max")
        self.assertEqual([j["ok"], j["was_effort"], self.ops().count("set_effort")], [True, "high", 1])

    def test_with_too_little_time_left_the_message_goes_and_it_is_said(self):
        drive.left, kept = (lambda: 70), drive.left
        self.addCleanup(setattr, drive, "left", kept)
        self.recorded = "medium"
        j = self.start(effort="xhigh")
        self.assertEqual([j["ok"], "set_effort" in self.ops()], [True, False])
        self.assertIn("too little time", j["effort_mismatch"]["why"])

    def test_a_put_back_that_failed_closes_the_menu_it_left(self):
        up, kept, asked = {"n": 0}, drive.tree, []

        def tree(op, **kw):
            asked.append(op)
            if op == "state":
                return {"ok": True, "page_ok": True, "text": "", "buttons": ["Model: Opus 5.5 High"]}
            if op == "set_effort":
                up["n"] = 5
                return {"ok": False, "why": "no effort named 'Extra' in its menu"}
            if op == "overlay":
                return {"ok": True, "menu": up["n"], "dialog": []}
            if op == "close_menu":
                up["n"] = 0
                return {"ok": True, "closed": "Model: Opus 5.5 High"}
            return kept(op, **kw)
        drive.tree = tree
        self.assertFalse(drive.restore_model("Opus 5.5", effort="xhigh")["ok"])
        self.assertEqual([asked.count("close_menu"), up["n"]], [1, 0])

    def test_none_asked_none_touched(self):
        j = self.start(model="claude-opus-5-5")
        self.assertTrue(j["ok"])
        self.assertNotIn("set_effort", self.ops())
        self.assertNotIn("effort_mismatch", j)

    def test_a_refused_start_says_the_effort_it_left_on_the_page(self):
        self.over = {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}
        j = self.start(effort="max")
        self.assertEqual([j["ok"], j.get("was_effort")], [False, "medium"])

    def test_the_new_page_put_back_on_its_model_and_effort(self):
        state = {"ok": True, "page_ok": True, "text": "", "buttons": ["Model: Opus 5.5 Extra"]}
        kept = drive.tree
        drive.tree = lambda op, **kw: (kept(op, **kw), state)[1] if op == "state" else kept(op, **kw)
        r = drive.restore_model("Opus 5.5", effort="xhigh")
        self.assertEqual(r, {"model": "Opus 5.5", "ok": True, "reads": "Model: Opus 5.5 Extra"})
        del self.asked[:]
        self.assertTrue(drive.restore_model("", effort="xhigh")["ok"])
        self.assertEqual([o for o in self.ops() if o.startswith("set_")], ["set_effort"], "no model named: as it is")


if __name__ == "__main__":
    unittest.main()
