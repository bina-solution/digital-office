#!/usr/bin/env python3
"""A meeting's words are kept as they were said (DGO-3486, msg 4834): meet-start's live transcript is never refused or
translated for its language — one not in the DGO's language is said in its log, and goes to Plane as it is.
Run: python3 test_language_warning.py (or pytest). Needs nothing but server.py and kept_language.py beside it.
"""
import contextlib
import io
import os
import pathlib
import sys
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("MEET_JWT_SECRET", "test-secret-" + "x" * 32)
os.environ.setdefault("MEET_HOST", "meet.example.test")
sys.path.insert(0, str(HERE))
import server  # noqa: E402


class LanguageWarning(unittest.TestCase):
    def said(self, body: str) -> str:
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"DGO_LANGUAGE": "he"}), contextlib.redirect_stdout(out):
            server.language_warning("the live transcript of m1", body)
        return out.getvalue()

    def test_an_english_meeting_is_warned_not_refused(self):
        got = self.said("<p>Willi: we agreed to move the warehouse calendar to Monday and to send the quote by "
                        "Friday</p>")
        self.assertIn("WARNING the live transcript of m1 is kept as it was said", got)

    def test_a_hebrew_meeting_says_nothing(self):
        self.assertEqual(self.said("<p>וילי: סיכמנו להעביר את יומן המחסן ליום שני ולשלוח את ההצעה עד שישי</p>"), "")

    def test_the_rule_is_the_lifted_one(self):
        self.assertTrue(hasattr(server.kept_language, "foreign"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
