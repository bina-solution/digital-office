#!/usr/bin/env python3
"""test_signin_code — a sign-in code to a person's Telegram, sent by the office's bot (signin_code.py, DGO-2632).

    python3 apps/telegram/tests/test_signin_code.py       (the standard library only: Telegram stood in for)

The owner, msg 1980: «התחברות עם קוד במייל או בטלגרם». forward-auth hands {chat_id, code} — the account's own chat
from its own store — and the bot writes one fixed sentence to it.

What it asks: only six ASCII digits and a Telegram user's id are taken, and nothing that came through the edge; the
text is the fixed one; one code a minute and six an hour to a chat, whoever asks; no refusal holds the code; a watched
chat's copy of the sentence is masked before the stream; the bot is the vault's only one or the one named.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import signin_code as sc  # noqa: E402

INSIDE = {"host": "telegram:8984", "content-type": "application/json"}   # forward-auth's request: no X-Forwarded-*


class Bot:
    """The bot's API stood in for: `refuse` is the chats that have not pressed Start."""

    def __init__(self, refuse=()):
        self.refuse, self.sent = set(refuse), []

    def call(self, method, payload):
        self.sent.append((method, payload))
        if payload["chat_id"] in self.refuse:
            return {"ok": False, "description": "Forbidden: bot can't initiate conversation with a user"}, 403
        return {"ok": True, "result": {"message_id": 1}}, 200


class SigninCode(unittest.TestCase):
    def test_the_code_goes_to_the_chat_in_the_fixed_sentence(self):
        chat, code = sc.check(123456789, "042137", INSIDE)
        bot = Bot()
        sc.send(chat, code, bot.call)
        self.assertEqual(len(bot.sent), 1)
        method, payload = bot.sent[0]
        self.assertEqual((method, payload["chat_id"]), ("sendMessage", 123456789))
        self.assertEqual(payload["text"], sc.TEXT.format(code="042137"))
        self.assertTrue(payload["protect_content"])
        self.assertEqual(sc.check("123456789", "042137", INSIDE), (123456789, "042137"))   # a string id as well

    def test_only_six_digits_and_a_users_id_are_taken(self):
        for chat, code in [(1, "12345"), (1, "1234567"), (1, "12a456"), (1, "١٢٣٤٥٦"), (1, 123456), (1, None),
                           (0, "123456"), (-100123, "123456"), ("0123", "123456"), ("+972500000001", "123456"),
                           ("@name", "123456"), ("²", "123456"), (True, "123456"), (2 ** 52, "123456"),
                           (None, "123456"), ([1], "123456"), ("12 34", "123456")]:
            with self.assertRaises(sc.Refused, msg=(chat, code)) as e:
                sc.check(chat, code, INSIDE)
            self.assertEqual(e.exception.status, 400, (chat, code))

    def test_nothing_that_came_through_the_edge(self):
        for h in ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded"):
            with self.assertRaises(sc.Refused) as e:
                sc.check(123456789, "042137", dict(INSIDE, **{h: "93.184.216.4"}))
            self.assertEqual(e.exception.status, 403, h)

    def test_one_a_minute_and_six_an_hour_to_a_chat(self):
        now = [0.0]
        pace = sc.Pace(clock=lambda: now[0])
        pace.take(1)
        with self.assertRaises(sc.Refused) as e:
            pace.take(1)                                     # within the minute
        self.assertEqual(e.exception.status, 429)
        pace.take(2)                                         # another chat is its own
        for _ in range(5):
            now[0] += 61
            pace.take(1)
        now[0] += 61
        with self.assertRaises(sc.Refused):                  # the seventh in the hour
            pace.take(1)
        now[0] += 3600
        pace.take(1)

    def test_no_refusal_holds_the_code(self):
        def echo(method, payload):
            return {"ok": False, "description": "Bad Request: " + payload["text"]}, 400
        with self.assertRaises(sc.Refused) as e:
            sc.send(123456789, "424242", echo)
        self.assertEqual(e.exception.status, 409)
        self.assertNotIn("424242", e.exception.detail)
        with self.assertRaises(sc.Refused) as e:
            sc.send(123456789, "424242", Bot(refuse={123456789}).call)
        self.assertIn("initiate conversation", e.exception.detail)
        self.assertNotIn("424242", e.exception.detail)

    def test_a_code_across_the_cut_is_still_taken_out(self):
        def long(method, payload):
            return {"ok": False, "description": "x" * 197 + "424242 and more"}, 400
        with self.assertRaises(sc.Refused) as e:
            sc.send(123456789, "424242", long)
        self.assertNotIn("424", e.exception.detail.split(": ", 1)[1].replace("x", ""))

    def test_a_caller_naming_a_new_chat_each_time_cannot_grow_the_pace(self):
        now = [0.0]
        pace = sc.Pace(clock=lambda: now[0])
        for chat in range(1, 10_001):
            pace.take(chat)
        with self.assertRaises(sc.Refused) as e:
            pace.take(10_001)
        self.assertEqual((e.exception.status, len(pace.sent)), (429, 10_000))
        now[0] += 3601                                       # an hour on, the old chats make room
        pace.take(10_001)
        self.assertEqual(len(pace.sent), 1)

    def test_a_watched_chats_copy_is_masked(self):
        text = sc.TEXT.format(code="424242")
        self.assertNotIn("424242", sc.masked(text))
        self.assertIn("קוד כניסה — הוסתר", sc.masked(text))
        self.assertEqual(sc.masked("הפגישה ב-424242"), "הפגישה ב-424242")     # six digits alone are not a code
        self.assertEqual(sc.masked(None), "")

    def test_the_bot_is_the_only_one_or_the_named_one(self):
        a, b = {"id": "telegram_bot-a"}, {"id": "telegram_bot-b"}
        self.assertIs(sc.pick_bot([a], ""), a)
        self.assertIs(sc.pick_bot([a, b], "telegram_bot-b"), b)
        for insts, want in [([], ""), ([a, b], ""), ([a], "telegram_bot-z")]:
            with self.assertRaises(sc.Refused):
                sc.pick_bot(insts, want)


if __name__ == "__main__":
    unittest.main(verbosity=2)
