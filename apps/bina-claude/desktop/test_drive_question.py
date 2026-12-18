#!/usr/bin/env python3
"""test_drive_question — a turn that waits on a QUESTION is read, answered and cancelled; one that waits on an
APPROVAL is never touched (DGO-3597). Against a fake app HOME and a fake card: reading and pressing the real card needs
the app's display and is proven live.

    python3 apps/bina-claude/desktop/test_drive_question.py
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

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)

SID = "local_aaaa"
ASKS = "input needed"           # the CLI's word for a question (AskUserQuestion, an MCP form)
APPROVAL = "permission prompt"  # …and for every approval


def setup(status, waiting_for=None):
    for p in HOME.rglob("*"):
        if p.is_file():
            p.unlink()
    rec = HOME / ".config/Claude/claude-code-sessions/x/y" / f"{SID}.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"sessionId": SID, "cliSessionId": "cli-aaaa"}))
    live = HOME / ".claude/sessions"
    live.mkdir(parents=True, exist_ok=True)
    (live / "1.json").write_text(json.dumps({"hostSessionId": SID, "status": status,
                                             **({"waitingFor": waiting_for} if waiting_for else {})}))


def countdown(n):
    """drive.left as a clock that runs out: a wait that never ends fails the test instead of hanging it."""
    left = [n]

    def tick():
        left[0] -= 1
        return left[0]
    return tick


def said(fn, *args):
    buf = io.StringIO()
    with redirect_stdout(buf):
        fn(*args)
    lines = buf.getvalue().strip().splitlines()
    assert len(lines) == 1, f"one answer, said once: {lines}"
    return json.loads(lines[0])


def fake_card(chosen=0, on_press=None):
    """question_card's answer for the measured card (2026-12-17): two options, the first checked; pressing a toggle
    makes it the chosen one, Submit calls on_press."""
    state = {"chosen": chosen, "pressed": []}

    def card(sid):
        return {"question": "Switch?", "_submit": "submit",
                "options": [{"label": "Switch automatically", "description": "on", "chosen": state["chosen"] == 0},
                            {"label": "Stay on Opus 5.5", "description": "off", "chosen": state["chosen"] == 1}],
                "_toggles": [0, 1]}

    def act(node, *names):
        state["pressed"].append(node)
        if node == "submit":
            if on_press:
                on_press()
        elif "check" in names:
            state["chosen"] = node
        return True
    return card, act, state


class AnApprovalIsNeverTouched(unittest.TestCase):
    def setUp(self):
        for name in ("delivered_link", "press", "question_card", "_act"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.delivered_link = lambda url: self.fail("no link may be sent")
        drive.press = lambda *keys: self.fail("no key may be pressed")
        drive.question_card = lambda sid: self.fail("an approval's page is not read for a card")
        drive._act = lambda *a: self.fail("nothing may be pressed")

    def test_cancel_answer_and_question_leave_a_permission_prompt_alone(self):
        for why in (APPROVAL, None, "dialog open", "sandbox request"):   # anything but a question is an approval
            setup("waiting", why)
            j = said(drive.cancel, SID)
            self.assertEqual((j["ok"], j["code"]), (False, "waiting"), why)
            self.assertIn("approval", j["error"])
            j = said(drive.answer, SID, {"option": "Allow"})
            self.assertEqual((j["ok"], j["code"]), (False, "waiting"), why)
            self.assertEqual(said(drive.question, SID), {"ok": True, "id": SID, "waiting_for": why, "question": None})

    def test_an_answer_names_its_option(self):
        setup("waiting", ASKS)
        self.assertEqual(said(drive.answer, SID, {})["code"], "no-option")


class AQuestionIsAnswered(unittest.TestCase):
    def setUp(self):
        for name in ("delivered_link", "press", "question_card", "_act", "left"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.delivered_link = lambda url: True
        drive.press = lambda *keys: self.fail("no key: an option is chosen by its own action")
        drive.left = countdown(4)

    def test_the_question_is_read_off_its_page(self):
        setup("waiting", ASKS)
        drive.question_card, drive._act, _ = fake_card()
        j = said(drive.question, SID)
        self.assertEqual(j["question"]["options"][0], {"label": "Switch automatically", "description": "on", "chosen": True})
        self.assertNotIn("_submit", j["question"])

    def test_the_first_option_goes_by_submit_alone_and_the_wait_ends(self):
        setup("waiting", ASKS)
        drive.question_card, drive._act, state = fake_card(on_press=lambda: setup("busy"))
        j = said(drive.answer, SID, {"option": "Switch automatically"})
        self.assertEqual(j, {"ok": True, "id": SID, "answered": True, "option": "Switch automatically"})
        self.assertEqual(state["pressed"], ["submit"], "already chosen: only Submit")

    def test_another_option_is_chosen_first(self):
        setup("waiting", ASKS)
        drive.question_card, drive._act, state = fake_card(on_press=lambda: setup("idle"))
        j = said(drive.answer, SID, {"option": "Stay on Opus 5.5"})
        self.assertTrue(j["answered"])
        self.assertEqual(state["pressed"][-1], "submit")
        self.assertIn(1, state["pressed"])

    def test_the_models_own_card_is_answered_by_the_choice_itself(self):
        # the model's AskUserQuestion: no option checked, no Submit — one choice answers it (measured 2026-12-17)
        setup("waiting", ASKS)
        card, act, state = fake_card(chosen=None)
        drive.question_card = lambda sid: {**card(sid), "_submit": None}

        def choose(node, *names):
            act(node, *names)
            setup("busy")                          # the card closes on the choice
            return True
        drive._act = choose
        j = said(drive.answer, SID, {"option": "Stay on Opus 5.5"})
        self.assertEqual(j, {"ok": True, "id": SID, "answered": True, "option": "Stay on Opus 5.5"})
        self.assertEqual(state["pressed"], [1])

    def test_a_card_with_no_submit_that_stays_open_is_not_said_answered(self):
        setup("waiting", ASKS)
        card, act, _ = fake_card(chosen=None)
        drive.question_card = lambda sid: {**card(sid), "_submit": None}
        drive._act = act
        j = said(drive.answer, SID, {"option": "Switch automatically"})
        self.assertEqual((j["ok"], j["code"]), (False, "not-chosen"))

    def test_an_option_it_does_not_have_presses_nothing(self):
        setup("waiting", ASKS)
        card, _, _ = fake_card()
        drive.question_card = card
        drive._act = lambda *a: self.fail("nothing may be pressed")
        j = said(drive.answer, SID, {"option": "Allow"})
        self.assertEqual(j["code"], "no-option")
        self.assertIn("Switch automatically", j["error"])

    def test_a_turn_that_turned_to_an_approval_gets_no_submit(self):
        setup("waiting", ASKS)
        card, act, state = fake_card()
        drive.question_card = card

        def flips(node, *names):                  # the choice lands — and now it waits on an approval
            act(node, *names)
            setup("waiting", APPROVAL)
            return True
        drive._act = flips
        j = said(drive.answer, SID, {"option": "Stay on Opus 5.5"})
        self.assertEqual((j["ok"], j["code"]), (False, "waiting"))
        self.assertNotIn("submit", state["pressed"])

    def test_a_question_that_became_an_approval_before_submit_gets_no_submit(self):
        # the pick is already chosen (no toggle pressed): the last look before Submit is what refuses
        setup("waiting", ASKS)
        card, act, state = fake_card()
        looks = []

        def looked(sid):
            looks.append(1)
            if len(looks) == 2:                    # the look right before Submit: an approval opened meanwhile
                setup("waiting", APPROVAL)
            return card(sid)
        drive.question_card = looked
        drive._act = act
        j = said(drive.answer, SID, {"option": "Switch automatically"})
        self.assertEqual((j["ok"], j["code"]), (False, "waiting"))
        self.assertEqual(state["pressed"], [], "nothing pressed: not a toggle, not Submit")

    def test_an_answer_to_a_session_that_waits_on_nothing(self):
        for st in ("busy", "idle"):
            setup(st)
            drive.question_card = lambda sid: self.fail("its page is not read")
            self.assertEqual(said(drive.answer, SID, {"option": "x"})["code"], "not-waiting", st)

    def test_no_card_on_its_page_presses_nothing(self):
        setup("waiting", ASKS)
        drive.question_card = lambda sid: None
        drive._act = lambda *a: self.fail("nothing may be pressed")
        self.assertEqual(said(drive.answer, SID, {"option": "x"})["code"], "no-card")
        self.assertEqual(said(drive.question, SID)["code"], "no-card")


class AQuestionIsCancelled(unittest.TestCase):
    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "main.log"
        self.log.write_text(f"2026 [info] [CCD] LocalSessions.setFocusedSession: sessionId={SID}\n")
        for name in ("delivered_link", "press", "left", "MAIN_LOG"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.MAIN_LOG = str(self.log)
        drive.delivered_link = lambda url: True
        drive.left = countdown(4)

    def test_esc_into_a_question_and_its_wait_ends(self):
        setup("waiting", ASKS)
        pressed = []

        def esc(*keys):
            pressed.extend(keys)
            setup("busy")                          # declined: the turn goes on without its answer
        drive.press = esc
        self.assertEqual(said(drive.cancel, SID), {"ok": True, "id": SID, "cancelled": True, "question": "declined"})
        self.assertEqual(pressed, ["Escape"])

    def test_an_approval_that_opens_the_moment_before_esc_gets_no_esc(self):
        setup("waiting", ASKS)
        self.addCleanup(setattr, drive, "busy_elsewhere", drive.busy_elsewhere)
        drive.busy_elsewhere = lambda sid: setup("waiting", APPROVAL)   # between the link's check and the key's
        drive.press = lambda *keys: self.fail("no key may be pressed")
        j = said(drive.cancel, SID)
        self.assertEqual((j["ok"], j["code"]), (False, "waiting"))

    def test_the_doors_decline_never_stops_a_turn_that_went_on(self):
        drive.press = lambda *keys: self.fail("no key may be pressed")
        setup("busy")
        self.assertEqual(said(drive.cancel, SID, True),
                         {"ok": True, "id": SID, "cancelled": False, "note": "no question is open any more; nothing was pressed"})
        setup("waiting", ASKS)
        drive.delivered_link = lambda url: setup("busy") or True   # answered while the link went in
        self.assertFalse(said(drive.cancel, SID, True)["cancelled"])

    def test_the_doors_decline_of_an_open_question(self):
        setup("waiting", ASKS)
        drive.press = lambda *keys: setup("busy")
        self.assertEqual(said(drive.cancel, SID, True), {"ok": True, "id": SID, "cancelled": True, "question": "declined"})

    def test_a_question_that_became_an_approval_while_the_link_went_in_gets_no_esc(self):
        setup("waiting", ASKS)
        drive.delivered_link = lambda url: setup("waiting", APPROVAL) or True
        drive.press = lambda *keys: self.fail("no key may be pressed")
        j = said(drive.cancel, SID)
        self.assertEqual((j["ok"], j["code"]), (False, "waiting"))
        self.assertIn("now waits on an approval", j["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
