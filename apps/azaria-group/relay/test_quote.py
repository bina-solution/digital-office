#!/usr/bin/env python3
"""The message he replied to is quoted from what the office itself heard — never from a Telegram account the group does
not use (relay_group.quote_from_stream, DGO-2805):
    python3 apps/azaria-group/relay/test_quote.py
The group's case: the office's Telegram account was signed out from 2026-11-30 on; every quote the desk did not
remember asked its history, got «409 ההרשאה בוטלה», and «@ds» sessions told the owner to sign the account in (his msg
2981: «תפסיק להגיד את זה … תתקן את הקונטקסט») — while the group is heard through the office's bot."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import relay_group   # noqa: E402
import route         # noqa: E402
import test_desk     # noqa: E402

GROUP = test_desk.GROUP


class Stream(test_desk.FakeRedis):
    """…and the group's stream, newest first, as XREVRANGE answers it."""

    def __init__(self, events):
        super().__init__()
        self.events, self.asked = events, []

    def cmd(self, op, *a):
        if op == "XREVRANGE":
            self.asked.append(a)
            rows = [["%d-0" % (len(self.events) - i), ["type", t, "at", at, "data", json.dumps(d, ensure_ascii=False)]]
                    for i, (t, at, d) in enumerate(reversed(self.events))]
            return rows[: int(a[-1])]
        return super().cmd(op, *a)


def said(mid, text, sender="Azaria", chat=GROUP):
    return {"chat_id": chat, "message_id": mid, "sender": sender, "text": text, "media": None}


class Quote(unittest.TestCase):

    def setUp(self):
        relay_group._QUOTE_MISSES.clear()
        self.env = mock.patch.dict(os.environ, {"RELAY_SOURCE": "bot", "RELAY_STREAM": "dgo:flow:azaria-group"})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def reply(self, to):
        return {"chat_id": GROUP, "message_id": 2978, "sender": "ED", "text": "@ds מה אתה אומר על זה ?", "reply_to": to}

    def test_a_message_the_desk_has_not_remembered_yet_is_read_from_the_groups_stream(self):
        r = Stream([("message.new", "2026-12-03T13:24:06Z", said(2975, "מה העניין עם הgrep ??", "ED")),
                    ("message.new", "2026-12-03T13:25:00Z", said(2976, "ראיתי"))])
        got = relay_group.quote_of(r, self.reply(2975))
        self.assertEqual((got["message_id"], got["sender"], got["at"]), (2975, "ED", "2026-12-03T13:24:06Z"))
        self.assertIn("grep", got["text"])
        self.assertEqual(r.asked[0][0], "dgo:flow:azaria-group", "the stream the group is heard on")

    def test_its_last_edit_wins_and_another_chats_number_is_not_it(self):
        # newest last: the same number in another chat is the NEWEST row, and is not it; of this chat's two, the edit
        r = Stream([("message.new", "t1", said(2986, "יש לי את המצלמה הזאת", "ED")),
                    ("message.edited", "t2", said(2986, "@ds יש לי את המצלמה הזאת", "ED")),
                    ("message.new", "t3", said(2986, "another chat", "X", chat=-5))])
        got = relay_group.quote_of(r, self.reply(2986))
        self.assertTrue(got["text"].startswith("@ds "), got)
        self.assertEqual(got["sender"], "ED")

    def test_heard_through_the_bot_the_account_is_never_asked(self):
        r = Stream([])
        asked = []

        def account(*a, **k):                    # counted, not raised: quote_of swallows what the history raises
            asked.append(a)
            raise OSError("no route to the telegram app")
        with mock.patch.object(relay_group.urllib.request, "urlopen", account):
            self.assertEqual(relay_group.quote_of(r, self.reply(2000)), {})
            self.assertEqual(relay_group.quote_of(r, self.reply(2000)), {})
        self.assertEqual(asked, [], "the Telegram account's history is no part of this channel")
        self.assertEqual(len(r.asked), 1, "a number nobody has is looked for once")

    def test_heard_through_the_account_its_history_is_still_asked(self):
        r = Stream([])
        asked = []

        def account(*a, **k):
            asked.append(a)
            raise OSError("no route to the telegram app")
        with mock.patch.dict(os.environ, {"RELAY_SOURCE": "account"}), \
                mock.patch.object(relay_group.urllib.request, "urlopen", account):
            self.assertEqual(relay_group.quote_of(r, self.reply(2001)), {})
        self.assertEqual(len(asked), 1)

    def test_the_line_never_sends_a_session_to_an_account_this_group_does_not_use(self):
        ev = {"type": "message.new", "at": "2026-12-03T13:27:13Z", "data": self.reply(2975)}
        line = relay_group.line_for(ev)
        self.assertIn("↩ msg 2975 (not found", line)
        self.assertIn("answer THAT message's subject", line)
        self.assertNotIn("telegram chat", line)
        self.assertIn("no Telegram account", line)

    def test_heard_through_the_account_nothing_changed(self):
        self.env.stop()
        try:
            with mock.patch.dict(os.environ, {"RELAY_SOURCE": "account"}):
                line = relay_group.line_for({"type": "message.new", "at": "", "data": self.reply(1)})
                self.assertIn("`./dgo telegram chat <group> history all` has it", line)
        finally:
            self.env.start()

    def test_a_stream_that_does_not_answer_costs_only_the_quote(self):
        class Broken(test_desk.FakeRedis):
            def cmd(self, op, *a):
                if op == "XREVRANGE":
                    raise ConnectionError("redis refused: LOADING")
                return super().cmd(op, *a)
        self.assertEqual(relay_group.quote_of(Broken(), self.reply(7)), {})


class Brief(unittest.TestCase):
    """What a «@<model>» session is told about what it leaves behind (his msgs 2929, 2981, 2990)."""

    PICK = {"provider": "deepseek-official", "model": "deepseek-flash"}

    def test_work_left_open_goes_on_the_desk_and_links_open_from_his_phone(self):
        with mock.patch.dict(os.environ, {"RELAY_SOURCE": "bot"}):
            text = route.brief("ds", self.PICK, "TG: ED 14:17 UTC msg 2990 …", "Bina Solutions Main", "ED", 2990)
        self.assertIn("desk take 2990 DGO-", text)
        self.assertIn("ANYTHING open", text)
        self.assertIn("never `localhost`", text)
        self.assertIn("never send him to connect one", text)

    def test_a_group_heard_through_an_account_is_not_told_there_is_none(self):
        with mock.patch.dict(os.environ, {"RELAY_SOURCE": "account"}):
            text = route.brief("ds", self.PICK, "TG: …", "g", "ED", 1)
        self.assertNotIn("Telegram account", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
