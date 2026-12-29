#!/usr/bin/env python3
"""test_drive_became — an act the tree's server answered after its asker's wait is not thrown away (DGO-3982).

The HP, 2026-12-24 05:18:07Z: a `set_model` of 113 calls took 24.1 s of an app whose main process stood blocked most
of every minute, and its server answered «set» 0.1 s after the drive's 24 s were over. The drive read «unknown», said
«the model Opus 5.5 could not be set (unknown)», and the start ended there — its folder, its model and its text for
nothing. Send's press was already asked about (`outcome`, by the name the drive gave its question); now a model's, an
effort's and a folder's question is named too, and what became of it is asked of the server, which says it the moment
it has answered that very question. Nothing is pressed for it and nothing is asked of the app.
Checked with a fake tree module under the drive's own `tree()`.
    python3 apps/bina-claude/desktop/test_drive_became.py
"""
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("test_drive_model", str(Path(__file__).with_name("test_drive_model.py")))
base = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_drive_model", _l))
_l.exec_module(base)
drive = base.drive

UNKNOWN = {"ok": False, "why": "unknown"}
BUSY = {"ok": False, "why": "busy"}
SET = {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": "Haiku 5.5", "was": "Model: Opus 5.5 Extra"}


class Server:
    """A tree module as the drive sees one: `ask(op, **kw)`, each ask kept, answered from what the test laid out —
    a list is given out one ask at a time (its last answer stays), anything else every time."""

    def __init__(self, **answers):
        self.asked, self.answers = [], answers

    def ask(self, op, **kw):
        self.asked.append((op, kw))
        a = self.answers.get(op, {"ok": True})
        if isinstance(a, list):
            a = a.pop(0) if len(a) > 1 else a[0]
        return a(kw) if callable(a) else a

    def of(self, op):
        return [kw for o, kw in self.asked if o == op]


class Became(unittest.TestCase):
    def setUp(self):
        base.catalog_here()
        drive.time = base.Clock()
        self.left = 120.0
        drive.left = lambda: self.left

    def tearDown(self):
        base.restore()
        drive._tree = None
        drive._tree_silent = drive._tree_late = drive._out_of_time = False
        drive._asked_id = None
        drive._resumes = False

    def server(self, **answers):
        drive._tree = s = Server(**answers)
        return s

    def outcome_of(self, s):
        """An `outcome` answered with what the act's own answer was — only when it is asked by that act's name."""
        return lambda kw: ({"ok": True, "was": SET} if kw.get("of") == s.of("set_model")[-1].get("id")
                           else {"ok": False, "why": "no such question"})

    # ── the question's name ────────────────────────────────────────────────────────────────────────────────────

    def test_an_act_is_given_a_name_of_its_own_and_a_read_none(self):
        s = self.server()
        for op in ("set_model", "set_effort", "set_folder", "set_model", "state", "focus", "overlay"):
            drive.tree(op, page="new")
        ids = [kw.get("id") for o, kw in s.asked if o.startswith("set_")]
        self.assertEqual(len(set(ids)), 4)
        self.assertTrue(all(isinstance(i, str) and len(i) == 32 for i in ids))
        self.assertEqual([kw.get("id") for o, kw in s.asked if not o.startswith("set_")], [None] * 3)
        self.assertEqual(drive._asked_id, ids[-1])

    # ── what became of it ──────────────────────────────────────────────────────────────────────────────────────

    def test_an_act_answered_after_its_askers_wait_is_read_as_it_was_answered(self):
        s = self.server(set_model=UNKNOWN)
        s.answers["outcome"] = self.outcome_of(s)
        t = drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new", timeout=20), 42.0)
        self.assertEqual(t, SET)
        self.assertEqual(len(s.of("outcome")), 1)
        self.assertEqual(s.of("outcome")[0]["timeout"], drive.OUTCOME_S)
        self.assertFalse(drive._tree_late)        # the act's own answer is the last word about the page

    def test_a_server_still_at_the_act_is_asked_again(self):
        s = self.server(set_model=UNKNOWN, outcome=[BUSY, BUSY, {"ok": True, "was": SET}])
        t = drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0)
        self.assertEqual(t, SET)
        self.assertEqual(len(s.of("outcome")), 3)

    def test_asked_only_so_often_and_then_it_is_unknown_as_it_was(self):
        s = self.server(set_model=UNKNOWN, outcome=BUSY)
        t = drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0)
        self.assertEqual(t, UNKNOWN)
        self.assertEqual(len(s.of("outcome")), drive.OUTCOME_ASKS)
        self.assertTrue(drive._tree_late)         # nothing was said about the page

    def test_a_server_that_knows_no_such_question_is_asked_once(self):
        for said in ({"ok": False, "why": "no such question"}, {"ok": False, "why": "gone"},
                     {"ok": True, "was": "not an answer"}):
            s = self.server(set_model=UNKNOWN, outcome=said)
            t = drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0)
            self.assertEqual(t, UNKNOWN, said)
            self.assertEqual(len(s.of("outcome")), 1, said)
            self.assertTrue(drive._tree_late, said)
            # the ask about it never turns the tree off, nor reads it as silent: the next question is asked as ever
            self.assertIs(drive._tree, s, said)
            self.assertFalse(drive._tree_silent, said)

    def test_the_acts_own_refusal_is_its_answer(self):
        no = {"ok": False, "why": "no «Model» button on this page"}
        s = self.server(set_model=UNKNOWN, outcome={"ok": True, "was": no})
        self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), no)
        self.assertFalse(drive._tree_late)        # a word about the page: asked again by its caller's own rule

    def test_an_act_that_ran_out_of_its_time_in_the_server_says_nothing_of_the_page(self):
        late = {"ok": False, "why": "out of its time: nothing more was pressed"}
        self.server(set_model=UNKNOWN, outcome={"ok": True, "was": late})
        self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), late)
        self.assertTrue(drive._tree_late)

    def test_never_asked_with_too_little_of_the_call_left_behind_the_ask(self):
        s = self.server(set_model=UNKNOWN, outcome={"ok": True, "was": SET})
        self.left = 42.0 + drive.OUTCOME_S + 3.9
        self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), UNKNOWN)
        self.assertEqual(s.of("outcome"), [])
        self.left = 42.0 + drive.OUTCOME_S + 4.0
        self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), SET)

    def test_the_clock_is_read_before_every_ask(self):
        s = self.server(set_model=UNKNOWN)

        def busy(kw):
            self.left -= 12.0                     # each ask costs its wait
            return BUSY
        s.answers["outcome"] = busy
        self.left = 42.0 + 12.0 + 12.0 + 5.0      # the time of two asks, not of a third
        self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), UNKNOWN)
        self.assertEqual(len(s.of("outcome")), 2)

    def test_an_answer_that_was_heard_is_never_asked_about(self):
        for heard in (SET, BUSY, {"ok": False, "why": "no «Model» button"}, {"ok": False, "why": "late"}):
            s = self.server(set_model=heard, outcome={"ok": True, "was": SET})
            self.assertEqual(drive.what_became(drive.tree("set_model", name="Haiku 5.5", page="new"), 42.0), heard)
            self.assertEqual(s.of("outcome"), [])
        self.assertIsNone(drive.what_became(None, 42.0))

    def test_a_question_that_was_given_no_name_is_never_asked_about(self):
        s = self.server(outcome={"ok": True, "was": SET})
        drive._asked_id = None                    # (a tree that is not the drive's own tree(): a test's, an old one's)
        self.assertEqual(drive.what_became(dict(UNKNOWN), 42.0), UNKNOWN)
        self.assertEqual(s.asked, [])

    # ── the three acts of a start ──────────────────────────────────────────────────────────────────────────────

    def test_a_model_set_after_the_wait_lets_the_start_go_on(self):
        s = self.server(set_model=UNKNOWN, focus={"ok": True, "focused": True},
                        state={"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 Extra"]})
        s.answers["outcome"] = self.outcome_of(s)
        why, was = drive.choose_model("claude-haiku-5-5")
        self.assertIsNone(why)
        self.assertEqual(was, "Opus 5.5")
        self.assertFalse(drive._set_unknown)      # its server is NOT still at it: the page may be put back here
        self.assertEqual(len(s.of("set_model")), 1)   # asked once: nothing pressed again
        self.assertEqual([o for o, _ in s.asked][-1], "focus")

    def test_a_model_whose_answer_never_came_ends_the_start_as_it_did(self):
        s = self.server(set_model=UNKNOWN, outcome=BUSY,
                        state={"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 Extra"]})
        why, was = drive.choose_model("claude-haiku-5-5")
        self.assertIn("could not be set (unknown)", why)
        self.assertEqual(was, "Opus 5.5")         # not set, but perhaps pressed: what the page showed is put back
        self.assertTrue(drive._set_unknown)
        self.assertEqual(len(s.of("set_model")), 1)   # never asked again after «unknown»

    def test_a_model_never_begun_in_its_time_is_asked_again_under_a_name_of_its_own(self):
        # the server keeps an act that waited in line past its asker's time as «late»: nothing was pressed
        late = {"ok": False, "why": "late"}
        s = self.server(set_model=[UNKNOWN, SET], focus={"ok": True, "focused": True},
                        state={"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 Extra"]})
        s.answers["outcome"] = lambda kw: ({"ok": True, "was": late} if kw.get("of") == s.of("set_model")[0]["id"]
                                           else {"ok": False, "why": "no such question"})
        why, _was = drive.choose_model("claude-haiku-5-5")
        self.assertIsNone(why)
        ids = [kw["id"] for kw in s.of("set_model")]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual([kw["of"] for kw in s.of("outcome")], ids[:1])    # the heard answer is not asked about
        self.assertFalse(drive._set_unknown)

    def test_a_refusal_read_after_its_wait_is_asked_again_only_with_the_time_of_the_ask_and_of_the_undo(self):
        # a start that undoes what it reached keeps OUTCOME_KEEPS_NEW for that: an answer read late, with less than
        # that and one more ask left, is not asked again (the reader: the retry ran into the undo's time)
        late = {"ok": False, "why": "late"}
        most = drive.OUTCOME_KEEPS_NEW + drive.SET_MODEL_S + 5.0
        for left, asks in ((most - 0.1, 1), (most, 2)):
            s = self.server(set_model=[UNKNOWN, SET], outcome={"ok": True, "was": late},
                            focus={"ok": True, "focused": True},
                            state={"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 Extra"]})
            self.left = left
            why, _was = drive.choose_model("claude-haiku-5-5")
            self.assertEqual(len(s.of("set_model")), asks, left)
            self.assertEqual(why is None, asks == 2, left)
            if asks == 1:
                self.assertIn("could not be set (late)", why)
        # a refusal that was HEARD is asked once more as it always was, whatever the clock says
        s = self.server(set_model=[late, SET], focus={"ok": True, "focused": True},
                        state={"ok": True, "page_ok": True, "buttons": ["Model: Opus 5.5 Extra"]})
        self.left = most - 0.1
        self.assertIsNone(drive.choose_model("claude-haiku-5-5")[0])
        self.assertEqual((len(s.of("set_model")), s.of("outcome")), (2, []))

    def test_an_efforts_answer_is_asked_about_only_while_the_rest_of_the_call_keeps_its_time(self):
        # a new session's effort keeps what `need` counts after a try (75 − 24 s), a going one's a refusal's own 27 s
        for page, keep in (("new", 51.0), ("local_1", drive.OUTCOME_KEEPS)):
            for under, asked in ((0.1, 0), (0.0, 1)):
                s = self.server(state={"ok": True, "buttons": ["Model: Opus 5.5 Medium"]},
                                outcome={"ok": True, "was": {"ok": True, "pressed": "Extra"}})

                def unheard(kw, to=keep + drive.OUTCOME_S + 4.0 - under):
                    self.left = to                # the try took its whole wait
                    return UNKNOWN
                s.answers["set_effort"] = unheard
                self.left = 120.0
                why, _was = drive.choose_effort("xhigh", page=page)
                self.assertEqual(len(s.of("outcome")), asked, (page, under))
                self.assertEqual(why, None if asked else "unknown", (page, under))

    def test_an_effort_set_after_the_wait_is_set(self):
        s = self.server(set_effort=UNKNOWN, state={"ok": True, "buttons": ["Model: Opus 5.5 Medium"]})
        s.answers["outcome"] = lambda kw: {"ok": True, "was": {"ok": True, "pressed": "Extra",
                                                                "was": "Model: Opus 5.5 Medium"}}
        why, was = drive.choose_effort("xhigh")
        self.assertIsNone(why)
        self.assertEqual(was, "medium")
        self.assertEqual(s.of("outcome")[0]["of"], s.of("set_effort")[0]["id"])
        self.assertFalse(drive._set_unknown)

    def test_a_folder_chosen_after_the_wait_is_not_read_as_a_lost_answer(self):
        chosen = {"ok": True, "folder": drive.OFFICE, "already": True}
        s = self.server(set_folder=UNKNOWN, outcome={"ok": True, "was": chosen})
        t = drive.start_folder({})
        self.assertTrue(t["ok"])
        self.assertNotIn("pressed", t)            # a lost answer is read as «pressed and opened»: this one was heard
        self.assertNotIn("opened", t)
        self.assertEqual(s.of("outcome")[0]["of"], s.of("set_folder")[0]["id"])

    def test_a_folder_whose_answer_never_came_is_read_as_pressed_and_opened_as_it_was(self):
        s = self.server(set_folder=UNKNOWN, outcome={"ok": False, "why": "no such question"})
        t = drive.start_folder({})
        self.assertFalse(t["ok"])
        self.assertEqual([t.get("pressed"), t.get("opened")], [drive.OFFICE, True])
        self.assertEqual(len(s.of("set_folder")), 1)


if __name__ == "__main__":
    unittest.main()
