#!/usr/bin/env python3
"""language.py — the office's language, and the language a reply is written in (DGO-3486, msg 4834):
    python3 apps/azaria-group/relay/test_language.py
What is asked: the office's language comes from the compiled locale.json (the one language the office declares); a
reply to a person is in the office's language, or in the language the person wrote in when that is another; the
«@<model>» that opens a routed message is not the person's words; and the prompts of route/quick/lanes carry the
reply's language name, not a hard-coded «Hebrew»."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file
import language       # noqa: E402
import quick          # noqa: E402
import route          # noqa: E402


class Locale(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("OFFICE_LOCALE_FILE")
        language._SEEN.update(mtime=None, doc=language.FALLBACK)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("OFFICE_LOCALE_FILE", None)
        else:
            os.environ["OFFICE_LOCALE_FILE"] = self.old
        language._SEEN.update(mtime=None, doc=language.FALLBACK)

    def _with(self, doc):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "locale.json")
        with open(p, "w", encoding="utf-8") as f:
            import json
            json.dump(doc, f)
        os.environ["OFFICE_LOCALE_FILE"] = p

    def test_the_office_language_is_locale_json_active(self):
        self.assertEqual(language.office(), "he")
        self._with({"active": "en", "available": [{"code": "en", "label_en": "English"}]})
        self.assertEqual(language.office(), "en")
        self.assertEqual(language.name("en"), "English")

    def test_an_office_in_english_with_a_hebrew_message_answers_in_hebrew(self):
        self._with({"active": "en", "available": [{"code": "en", "label_en": "English"},
                                                 {"code": "he", "label_en": "Hebrew"}]})
        self.assertEqual(language.reply_code("please check the Dell"), "en")
        self.assertEqual(language.reply_code("בדוק את ה-Dell"), "he")

    def test_an_hebrew_office_answers_english_to_an_english_message(self):
        self.assertEqual(language.reply_code("please check the Dell"), "en")
        self.assertEqual(language.reply_code("בדוק את ה-Dell"), "he")

    def test_the_model_mention_is_not_the_persons_language(self):
        self.assertEqual(language.reply_code("@deepseek תבדוק אם ה-Dell חי"), "he")
        self.assertEqual(language.reply_code("@deepseek check the Dell"), "en")

    def test_figures_only_leave_the_office_language(self):
        self.assertEqual(language.reply_code("12345 678"), "he")

    def test_the_prompts_carry_the_reply_language(self):
        pick = {"provider": "deepseek-official", "model": "deepseek-flash"}
        told = route.brief("ds", pick, "TG: ED msg 1 hello, check the Dell", "g", "ED", 1, said="check the Dell")
        self.assertIn("Answer him in English", told)
        told = route.brief("ds", pick, "TG: ED msg 1 שלום", "g", "ED", 1, said="בדוק את ה-Dell")
        self.assertIn("Answer him in Hebrew", told)
        self.assertIn("in English", quick.brief("ds", pick, "ED", said="check the Dell"))
        self.assertIn("in Hebrew", quick.brief("ds", pick, "ED", said="בדוק את ה-Dell"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
