#!/usr/bin/env python3
"""test_limit_line — a routed «@model» turn that raised says WHAT ran out, not «תקלה בדלת הסוכנים» (DGO-2937, msg 3343).

The owner: «אם נגמר הטוקנים בספק מסוים (גם api וגם יישום) צריך שזה יהיה ברור גם לאורך כל השרשרת … ואם אני שולח היי
למודל שנגמר זמנית … זה צריך להופיע לי פה בקבוצה». The answerer's own path names it (`relay_group.limit_of`); a routed
turn that raised did not.

    python3 -m unittest apps/azaria-group/relay/test_limit_line.py      (or from this folder: python3 -m unittest test_limit_line)
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import route  # noqa: E402

WEEKLY = "You've hit your weekly limit · resets Dec 15, 4pm (Asia/Jerusalem)"
BALANCE = "QUOTA 402: Insufficient Balance"


class SaysTheLimit(unittest.TestCase):
    def test_the_claude_apps_weekly_cap_is_named_with_its_reset(self):
        got = route.limit_line(WEEKLY)
        self.assertIn("תקרת השימוש של הספק", got)
        self.assertIn("Dec 15, 4pm", got)
        self.assertNotIn("weekly limit", got)          # the provider's own English is never handed on

    def test_a_spent_balance_is_never_named(self):
        # the owner, msg 4714: «תפסיק לציין שהייתרה בדיפסיק נגמרה או בכל ספק אחר … ולא צריך לציין את זה שוב ושוב»
        self.assertNotIn("נגמרה", route.limit_line(BALANCE))
        self.assertNotIn("יתרה", route.limit_line(BALANCE))

    def test_a_rate_limit_says_nothing_of_a_balance(self):
        got = route.limit_line("rate_limit_exceeded: slow down")
        self.assertIn("הגבלת קצב", got)
        self.assertNotIn("יתרה", got)

    def test_a_blocked_composer_is_not_a_limit(self):
        # yesterday's real failure (desk msg 4421): a notice over the compose area — a different cause, and the
        # line must not claim a spent balance for it
        self.assertEqual(route.limit_line(
            "nothing was sent: the session stayed idle and nothing was written in it for 60 s after the key"), "")
        self.assertEqual(route.limit_line("composer is not empty"), "")

    def test_a_providers_status_inside_the_harness_wrapper_is_read(self):
        """Gemini, 2026-12-11 17:1x: «PI_AI_ERROR» wrapping Google's own 402 «Your prepayment credits are depleted»
        — the group read the code, and the provider never left the route (DGO-3244)."""
        import json
        google = json.dumps({"error": {"code": 402, "message": "Your prepayment credits are depleted. Please go to "
                                       "AI Studio", "status": "RESOURCE_EXHAUSTED"}}, indent=1)
        err = route.inner({"code": "PI_AI_ERROR", "message": json.dumps({"error": {"message": google}})})
        self.assertEqual(err["status"], 402)
        self.assertTrue(err["message"].startswith("Your prepayment credits are depleted"))
        line = route.error_line({"provider": "google-gemini", "model": "g"}, err)
        self.assertIn("402", line)
        self.assertNotIn("נגמרה", line)
        self.assertNotIn("prepayment", line)
        self.assertEqual(route.inner({"status": 429, "message": "x"}), {"status": 429, "message": "x"})

    def test_every_model_is_told_to_answer_as_soon_as_it_can(self):
        """The Shabbat's A/B (DGO-3244): DeepSeek kept checking 4 minutes after it had the answer. The rule is in the
        brief every routed model gets — the same words for DeepSeek, Gemini and Claude."""
        for pick in ({"provider": "deepseek-official", "model": "deepseek-flash"},
                     {"provider": "google-gemini", "model": "gemini-3.8-flash"},
                     {"provider": "claude", "model": "claude-opus-5-5"}):
            told = route.brief("x", pick, "TG: ED msg 1 שאלה", "-100", "ED", 1)
            self.assertIn("The moment you can answer what he asked, write it", told, pick)

    def test_the_two_readings_stay_equal(self):
        """route.limit_line mirrors relay_group.limit_of (they may not import each other): the same sentence, word for
        word. Only the leading mark differs — the answerer's line carries «⛔», a routed line already opens with «⚠️»
        and two marks in one line is noise."""
        import relay_group
        for text in (WEEKLY, BALANCE, "rate_limit_exceeded: slow down",
                     "usage limit reached", "composer is not empty", "הנה התוצאה: 42"):
            self.assertEqual(route.limit_line(text), relay_group.limit_of(text).removeprefix("⛔ "), text)

    def test_an_english_dgo_reads_both_in_english_and_they_stay_equal(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's is English
        import relay_group
        tests_offline.speak(self, "en")
        self.assertEqual(route.limit_line(WEEKLY), "The provider's usage cap for this period is reached, resets: Dec 15, "
                                                   "4pm (Asia/Jerusalem) — it renews by itself.")
        for text in (WEEKLY, BALANCE, "rate_limit_exceeded", "usage limit reached", "529 overloaded"):
            self.assertEqual(route.limit_line(text), relay_group.limit_of(text).removeprefix("⛔ "), text)
        self.assertEqual(route.model_line("", {}), "Azaria")
        self.assertEqual(route.names_line("x", {}), "⚠️ No connected provider can take a message by the name "
                                                    + route.ltr("@x") + " now.")
        self.assertTrue(route.UNSTARTED_LINE.endswith(route.NO_SWITCH))
        said = route.dgo_words()
        self.assertTrue(said["unstarted"].endswith(said["no_switch"]), "a kept request swaps no_switch for kept")
        # an English line opens left-to-right; an answer he asked in Hebrew still opens right-to-left
        self.assertEqual(route.opening("@opus is not available."), route.LRM)
        self.assertEqual(route.opening("התשובה בעברית, כי שאל בעברית"), route.RLM)
        self.assertTrue(route.no_picture("Here is the picture of the report.", False).endswith(said["no_picture"]))
        self.assertEqual(route.no_picture("Here is the picture of the report.", True), "Here is the picture of the report.")
        self.assertTrue(route.no_picture("Here’s the picture.", False).endswith(said["no_picture"]))
        where = "Where is the picture? It is not in the drive."
        self.assertEqual(route.no_picture(where, False), where)                 # a question claims nothing
        self.assertTrue(route.no_picture("הנה התמונה של הדוח", False).endswith(route.NO_PICTURE))   # his Hebrew


if __name__ == "__main__":
    unittest.main()
