#!/usr/bin/env python3
"""A yes he already gave is not asked for again (his msg 9337, 2026-12-29), without Telegram:
    python3 apps/azaria-group/relay/test_second_yes.py
The asking texts and the passing ones are the group's own, from 18 to 29 December."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import desk          # noqa: E402
import say_group     # noqa: E402

HIM, BOT, CHAT = "7", "99", "-100"
SCREEN = "«כן» על ההודעה הזאת, ובונים את המסך, עם אריח, ומתקינים על ה־Dell.\nDGO-3809"
RECORDS = [{"message_id": 8723, "chat_id": CHAT, "sender_id": 7, "items": ["DGO-3809", "DGO-2099"]},
           {"message_id": 8857, "chat_id": CHAT, "sender_id": 7, "items": ["DGO-3809"]},
           {"message_id": 9000, "chat_id": CHAT, "sender_id": 8, "items": ["DGO-5000"]}]
SAID = {8542: {"sender_id": 99, "text": "«כן» אחד לשמירת 8 רשומות DNS. DGO-4394"},
        8600: {"sender_id": 7, "text": "DGO-6000 — כן או לא?"},
        8601: {"sender_id": 8, "text": "DGO-6001 — כן או לא?"},
        8602: {"sender_id": 99, "text": "לקנות מנוי GPT-5? כן או לא."}}


def given(text, for_msg=""):
    return say_group.yes_given(text, RECORDS, SAID, for_msg, {HIM})


class Asks(unittest.TestCase):

    def test_what_asks_for_his_yes(self):
        for text in (SCREEN, "עוד לא עלתה לאתר. מחכה ל«כן» שלך", "לאמת בעצמה? כן או לא.", "הן צריכות «כן» אחד ממך", "הן ייבנו אחרי שתאשר אותן.",
                     "כשתגיד «כן» או מה לשנות, אכניס אותם", "צריך אישור שלך"):
            self.assertTrue(say_group.asks_yes(text), text)

    def test_what_only_speaks_of_one(self):
        for text in ("קיבלתי את ה«כן»:", "צודק, זה לא היה צריך לחכות ל«כן».", "ה«כן» שלך להעלאת האתר רשום על הפריט",
                     "רשמתי את זה כ«כן» שלך על השאלה", "בגלל זה כל פקודה עוצרת ומחכה לאישור", "המסך של «קול» חי.",
                     "v0.4.6 מחכה לאישור שלך מ־24.12", "החשבונית נוצרת רק אחרי «כן» של אדם",
                     "קיבלתי «כן» על המסך, והוא חי.", "המסך עלה אחרי «כן» שלך.",
                     "הגרסה תעלה אחרי שתאשר אותה בדף השחרור.", "«כן» לעדכון הלשכה של הלקוח ל-v0.4.5"):
            self.assertFalse(say_group.asks_yes(text), text)


class YesGiven(unittest.TestCase):

    def test_his_own_request_is_the_yes_and_its_first_message_is_named(self):
        self.assertIn("8723", given(SCREEN))

    def test_with_no_item_named_the_request_it_answers_says_which(self):
        self.assertIn("DGO-2099", given("«כן» על ההודעה הזאת, והיא עולה.", for_msg="8723"))
        self.assertEqual(given("«כן» על ההודעה הזאת, והיא עולה."), "")

    def test_a_thing_asked_about_once_is_not_asked_about_again(self):
        self.assertIn("8542", given("נשאר ממך «כן» אחד, כדי שגם ה־Dell יעבור. DGO-4394"))

    def test_a_first_question_about_what_he_never_asked_for_goes_out(self):
        self.assertEqual(given("למחוק את השאריות? כן או לא. DGO-7000"), "")

    def test_another_persons_request_is_not_his_yes_nor_are_his_own_words_a_question(self):
        self.assertEqual(given("«כן» על ההודעה הזאת. DGO-5000"), "")
        self.assertEqual(given("«כן» על ההודעה הזאת. DGO-6000"), "")
        self.assertEqual(given("«כן» על ההודעה הזאת. DGO-6001"), "")

    def test_a_name_with_a_number_is_no_item(self):
        self.assertEqual(given("לקנות עוד מנוי GPT-5? כן או לא."), "")

    def test_an_answer_that_asks_nothing_goes_out(self):
        self.assertEqual(given("המסך של «קול» חי. DGO-3809"), "")


class Ledger:
    def cmd(self, *c):
        if c[:2] == ("HGETALL", desk.MSGS % CHAT):
            return [x for n, m in SAID.items() for x in (str(n), json.dumps(m))]
        if c[:2] == ("HGETALL", desk.REQUESTS):
            return [x for rec in RECORDS for x in ("%s:%s" % (CHAT, rec["message_id"]), json.dumps(rec))]
        return []

    def close(self):
        pass


class Door(unittest.TestCase):

    def run_it(self, *argv, dial=lambda: Ledger()):
        """main() up to the send: what it exits with, or «sent»."""
        class Sent(Exception):
            pass

        def token(_label):
            raise Sent
        with mock.patch.object(say_group, "SAY_REDIS", dial), mock.patch.object(say_group, "bot_token", token), \
                mock.patch.dict(os.environ, {"GROUP_OWNER_IDS": HIM}):
            try:
                say_group.main(["say", "--chat-id", CHAT, "--again", *argv])
            except Sent:
                return "sent"
            except SystemExit as e:
                return str(e)

    def test_the_door_refuses_it_and_says_why(self):
        why = self.run_it(SCREEN)
        self.assertIn("not sent", why)
        self.assertIn("8723", why)

    def test_a_new_question_and_a_plain_answer_go_out(self):
        self.assertEqual(self.run_it("--new-question", "a paid voice", SCREEN), "sent")
        self.assertEqual(self.run_it("המסך של «קול» חי. DGO-3809"), "sent")

    def test_a_ledger_that_does_not_answer_holds_nothing(self):
        def down():
            raise OSError("no redis")
        self.assertEqual(self.run_it(SCREEN, dial=down), "sent")


if __name__ == "__main__":
    unittest.main()
