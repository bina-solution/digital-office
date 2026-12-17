#!/usr/bin/env python3
"""A provider nobody relays cannot be chosen (server.RELAYS, DGO-2805):
    python3 apps/azaria-group/test_provider.py
The office's case: on 2026-12-02 at 22:51 the group's provider became «whatsapp» — one tap on the screen. The relay
stopped («the provider «whatsapp» has no relay yet»), nothing was said in the group, and for 67 minutes nobody heard it:
ten of the owner's messages waited until 23:58. And what the screen says while messages wait together."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "server"))
os.environ.setdefault("AZARIA_GROUP_DATA", tempfile.mkdtemp())
import grade     # noqa: E402
import server    # noqa: E402


class Provider(unittest.TestCase):

    def test_a_provider_with_no_relay_is_refused_in_his_language_and_nothing_is_saved(self):
        with self.assertRaises(ValueError) as cm:
            server.check({"provider": "whatsapp", "azaria": {"mode": "addressed"}})
        self.assertIn("אין ממסר", str(cm.exception))
        self.assertIn("משתיקה", str(cm.exception))

    def test_the_provider_that_has_one_is_taken_as_before(self):
        self.assertEqual(server.check({"provider": "telegram"}), {"provider": "telegram"})
        with self.assertRaises(ValueError):
            server.check({"provider": "signal"})

    def test_every_provider_that_can_be_chosen_is_one_the_relay_runs(self):
        # relay/run.py why_idle: anything but telegram idles the relay (azg-204) — the two lists move together
        sys.path.insert(0, os.path.join(HERE, "relay"))
        import run
        for p in ("telegram", "whatsapp"):
            idle = "has no relay" in (run.why_idle({"provider": p, "azaria": {"on": True, "model": "ds"},
                                                    "group": {"chat_id": "-1001", "title": "g"}}) or "")
            self.assertEqual(p in server.RELAYS, not idle, p)


class Together(unittest.TestCase):

    def test_the_screen_says_how_many_wait_with_the_refused_one(self):
        now = 1796310000.0
        relay = {"at": grade.iso(now) if hasattr(grade, "iso") else "", "session": "local_x", "source": "bot",
                 "refusing": {"msg": 2960, "rounds": 14, "since": "2026-12-03T13:37:06Z", "waiting": 9,
                              "why": "the agent door did not take the message: HTTP 409 busy"}}
        code, title, lines, facts = grade.grade(relay, None, now, account_known=False,
                                                bot={"ok": True, "username": "b", "at": now}, bot_matters=True)
        said = " ".join(facts.get("he") or [])
        self.assertIn("עוד 8 מחכות איתה", said)
        self.assertIn("8 more wait with it", " ".join(lines) + " " + str(facts.get("problems")))

    def test_one_message_alone_reads_as_it_always_did(self):
        now = 1796310000.0
        relay = {"session": "local_x", "source": "bot",
                 "refusing": {"msg": 2960, "rounds": 2, "since": "2026-12-03T13:37:06Z", "waiting": 1, "why": "busy"}}
        code, title, lines, facts = grade.grade(relay, None, now, account_known=False,
                                                bot={"ok": True, "username": "b", "at": now}, bot_matters=True)
        self.assertNotIn("מחכות איתה", " ".join(facts.get("he") or []))


if __name__ == "__main__":
    unittest.main(verbosity=1)
