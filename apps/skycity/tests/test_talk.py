"""What a person says at the reception reaches Azaria, only in a conversation the reception opened, and his answer comes back."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import talk  # noqa: E402


class Door:
    def __init__(self, running=False, events=()):
        self.sent, self.running, self.events = [], running, list(events)

    def key(self):
        return "k" * 40

    def post(self, path, body):
        self.sent.append((path, body))
        return {"id": "local_12345678"} if path == "/v1/sessions" else {"accepted": True}

    def get(self, path):
        return {"events": self.events} if "/messages" in path else {"running": self.running}


def step(_events):
    return {"act": "read", "now": "קורא את היומן", "said": "x"}


class Reception(unittest.TestCase):
    def test_the_first_words_open_a_conversation_and_the_next_go_on_in_it(self):
        d = Door()
        t = talk.Talk(d, step)
        got = t.say("  מה קורה היום?  ")
        self.assertTrue(d.sent[0][1]["text"].startswith("מה קורה היום?\n\n("))
        t.say("ומחר?", got["id"], got["pass"])
        self.assertEqual(d.sent[1], ("/v1/sessions/local_12345678/messages", {"text": "ומחר?"}))

    def test_nobody_speaks_into_a_conversation_the_reception_did_not_open(self):
        d = Door()
        t = talk.Talk(d, step)
        ok = t.say("שלום")["pass"]
        for sid, given in (("local_87654321", ok), ("local_12345678", ""), ("local_12345678", "0" * 32), ("../v1/health", ok)):
            for act in (lambda: t.say("מחק הכול", sid, given), lambda: t.said(sid, given)):
                with self.assertRaises(talk.Refused):
                    act()
        self.assertEqual(len(d.sent), 1)
        with self.assertRaises(talk.Refused):
            t.say("   ")

    def test_a_silent_door_is_not_a_conversation_that_is_gone(self):
        class No(RuntimeError):
            code = 0
        d = Door()
        t = talk.Talk(d, step)
        k = t.say("שלום")
        for code, what in ((0, No), (500, No), (404, talk.Refused)):          # only «there is none» lets the page open another
            def post(*_a, code=code):
                e = No("x")
                e.code = code
                raise e
            d.post = post
            with self.assertRaises(what):
                t.say("עוד משהו", k["id"], k["pass"])

    def test_the_answer_is_the_last_thing_said_since_the_question(self):
        ev = [{"type": "user", "text": "א"}, {"type": "assistant", "text": "תשובה ישנה"}, {"type": "user", "text": "ב"}]
        self.assertEqual(talk.answer(ev), "")
        ev += [{"type": "assistant", "text": "בודק", "update": True}, {"type": "tool.call", "name": "Bash"}]
        self.assertEqual(talk.answer(ev), "")
        ev += [{"type": "assistant", "text": "**יש שלוש פגישות.**\n\n- הראשונה ב־[יומן](https://x)"}]
        self.assertEqual(talk.answer(ev), "יש שלוש פגישות. הראשונה ב־יומן")

    def test_while_he_works_the_page_is_told_his_step(self):
        d = Door(True, [{"type": "user", "text": "ב"}])
        t = talk.Talk(d, step)
        k = t.say("ב")
        self.assertEqual(t.said(k["id"], k["pass"]), {"ok": True, "running": True, "answer": "", "act": "read", "now": "קורא את היומן"})


if __name__ == "__main__":
    unittest.main()
