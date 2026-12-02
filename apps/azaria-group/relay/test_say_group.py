#!/usr/bin/env python3
"""What the group may never be told (say_group.INTERNAL), without Telegram:
    python3 apps/azaria-group/relay/test_say_group.py
The refused forms are the ones found in replies and in the dashboard's masking on 2026-11-05 (DGO-1352, DGO-1329);
the passed ones are what a reply to the owner says every day — numbers, versions, dates, the console he opens."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import say_group     # noqa: E402

#: a token's shape, assembled here so no token-shaped literal sits in the file
TOKEN = "1234567890:" + "A" * 20 + "b" * 15


class Internal(unittest.TestCase):

    def refused(self, text):
        self.assertTrue(say_group.internal(text), "should be refused: %r" % text)

    def passed(self, text):
        self.assertEqual(say_group.internal(text), "", "should pass: %r" % text)

    def test_private_addresses_also_at_the_end_of_a_sentence(self):
        for text in ("the door is 10.9.8.7.", "בכתובת 192.168.16.104.", "172.18.0.1, then", "100.64.0.1",
                     "the metadata 169.254.169.254", "10.79.3.1:9003"):
            self.refused(text)

    def test_the_loopback_in_every_spelling(self):
        for text in ("127.0.0.1", "127.0.1.1 answered", "0.0.0.0", "open localhost:3000", "LOCALHOST", "::1",
                     "ip ::1."):
            self.refused(text)

    def test_ipv6_unique_local_and_link_local(self):
        for text in ("fd12:3456:789a::1", "fe80::1c2b:3aff:fe4d", "FE80::1"):
            self.refused(text)

    def test_localhost_names_of_one_label_or_several(self):
        for text in ("console.localhost", "http://forge.console.localhost/x", "see console.localhost."):
            self.refused(text)

    def test_a_bare_service_and_an_office_host_with_a_port(self):
        self.refused("http://plane:9003/api")
        self.refused("git-accounts.macbook:9005")

    def test_a_bot_token_is_refused_and_never_echoed(self):
        why = say_group.internal("the token is " + TOKEN)
        self.assertTrue(why)
        self.assertNotIn(TOKEN, why)
        self.assertNotIn(TOKEN[:12], why)

    def test_what_a_reply_says_every_day_passes(self):
        for text in ("DGO-1352", "גרסה 1.2.3", "Microsoft Windows [Version 10.0.26200.9457]", "2026-11-05 17:47",
                     "0.45GB פנויים מתוך 16.8", "3 מתוך 3", "1.2.3.4.5 is not an address", "10.5%",
                     "https://console.staging.digital-office.co.il/#/m/plane.hp-laptop/bina/projects/p/issues/i",
                     "feedback: fine", "a::1", "msg 263", "מספר 0501234567"):
            self.passed(text)


class ChatOfTitle(unittest.TestCase):
    """The watched list as the telegram app answered on 2026-11-20: the group was renamed after it became a
    supergroup, so its old title is carried by the dead id alone."""

    WATCHED = [{"id": -1234567892, "title": "Bina Solutions Main", "kind": "group", "migrated_to": -1001234567895},
               {"id": -1001234567895, "title": "בינה פתרונות ראשי", "kind": "group", "migrated_from": -1234567892}]

    def setUp(self):
        self.api = say_group.api
        say_group.api = lambda url: {"watched": self.WATCHED}

    def tearDown(self):
        say_group.api = self.api

    def test_the_old_title_follows_the_move(self):
        self.assertEqual(say_group.chat_id_of("Bina Solutions Main", ""), "-1001234567895")

    def test_the_new_title_is_the_supergroup(self):
        self.assertEqual(say_group.chat_id_of("בינה פתרונות ראשי", ""), "-1001234567895")

    def test_an_explicit_id_is_taken_as_given(self):
        self.assertEqual(say_group.chat_id_of("Bina Solutions Main", "-42"), "-42")


class NoGroupInTheCode(unittest.TestCase):
    """azg-203: no office's group is written in the sender — with no group given, it asks which, never guesses one."""

    def test_no_group_is_asked_for_never_guessed(self):
        saved = os.environ.pop("TELEGRAM_GROUP", None)
        try:
            with self.assertRaises(SystemExit) as caught:
                say_group.main(["say_group.py", "שלום"])
            self.assertIn("which group", str(caught.exception.code))
        finally:
            if saved is not None:
                os.environ["TELEGRAM_GROUP"] = saved


class PhoneText(unittest.TestCase):
    """The owner, msg 1943 («זה לא נראה טוב ולא ברור»): a Hebrew list whose lines started with «EXU-25» ran
    left-to-right on his phone. Every line of a Hebrew message starts right-to-left; `**…**` is a bold heading."""
    RLM = "‏"

    def test_every_line_of_a_hebrew_message_starts_right_to_left(self):
        text, entities = say_group.phone_text("עדכון ראשוני\nEXU-25 בעלים ושלב לכל נכס — דנה\n12 פתוחות\n\n🔄 בתהליך")
        lines = text.split("\n")
        self.assertEqual([ln[:1] == self.RLM for ln in lines], [True, True, True, False, True])
        self.assertEqual(lines[1], self.RLM + "EXU-25 בעלים ושלב לכל נכס — דנה")
        self.assertEqual(lines[3], "", "an empty line stays empty")
        self.assertEqual(entities, [])

    def test_a_mark_already_there_is_not_doubled(self):
        text, _ = say_group.phone_text(self.RLM + "שלום")
        self.assertEqual(text, self.RLM + "שלום")

    def test_a_message_that_is_not_hebrew_is_sent_as_written(self):
        msg = "Deploy done: v1.2 on vps1\nnext: DGO-12"
        self.assertEqual(say_group.phone_text(msg), (msg, []))

    def test_a_bold_line_becomes_a_bold_entity_counted_in_utf16(self):
        text, entities = say_group.phone_text("🏢 עדכון\n**נכסים**\nאחת — שתיים (EXU-2)")
        lines = text.split("\n")
        self.assertEqual(lines[1], self.RLM + "נכסים", "the asterisks are gone")
        # the offset counts the first line (RLM + 🏢 = 1 + 2 UTF-16 units, a space, «עדכון» 5, the newline) and the RLM
        first = say_group.utf16(lines[0]) + 1
        self.assertEqual(entities, [{"type": "bold", "offset": first + 1, "length": 5}])
        bolded = text.encode("utf-16-le")[entities[0]["offset"] * 2:(entities[0]["offset"] + entities[0]["length"]) * 2]
        self.assertEqual(bolded.decode("utf-16-le"), "נכסים")

    def test_asterisks_inside_a_line_are_left_alone(self):
        text, entities = say_group.phone_text("שלום **לך** וגם")
        self.assertEqual((text, entities), (self.RLM + "שלום **לך** וגם", []))


if __name__ == "__main__":
    unittest.main(verbosity=1)
