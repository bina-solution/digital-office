#!/usr/bin/env python3
"""The message he replied to is quoted from what the office itself heard — never from a Telegram account the group does
not use (relay_group.quote_from_stream, DGO-2805):
    python3 apps/azaria-group/relay/test_quote.py
The group's case: the office's Telegram account was signed out from 2026-11-30 on; every quote the desk did not
remember asked its history, got «409 ההרשאה בוטלה», and «@ds» sessions told the owner to sign the account in (his msg
2981: «תפסיק להגיד את זה … תתקן את הקונטקסט») — while the group is heard through the office's bot."""
import io
import json
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import fits          # noqa: E402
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

    #: msg 6694 in shape: the transcript of his own voice message, 1,651 characters, its last request at its very end
    LONG = ("קודם כל ההודעה נעלמת. " + "מילים באמצע " * 140)[:1624] + " ואני רוצה לראות את הפקודות"
    BEFORE = [(6700 + i, "ED", "2026-12-21T12:3%d:00Z" % i, "הודעה קודמת %d " % i + "א" * 300) for i in range(6)]

    def line(self, quote, text="תחשוב כמו מנהל המוצר והמהנדס הראשי של המוצר עזריה", before=(), ledger=True):
        return relay_group.line_for({"type": "message.new", "at": "2026-12-21T12:36:07Z",
                                     "data": dict(self.reply(6694), text=text)}, quote, ledger=ledger, before=before)

    def test_a_long_message_he_replies_to_reaches_the_session_whole(self):
        # msg 6704, a reply to msg 6694: three requests, and the session was handed the first 400 characters of them.
        # Remembered or read from the stream, its last words arrive too — also with six messages before it
        remembered = Stream([])
        relay_group.desk.remember(remembered, said(6694, self.LONG), "2026-12-21T12:29:00Z")
        for r in (remembered, Stream([("message.new", "2026-12-21T12:29:00Z", said(6694, self.LONG))])):
            quote = relay_group.quote_of(r, self.reply(6694))
            self.assertIn("ואני רוצה לראות את הפקודות»", self.line(quote, before=self.BEFORE))

    def test_what_the_line_gives_up_for_the_quote_is_the_oldest_context(self):
        line = self.line({"text": self.LONG, "sender": "Azaria"}, before=self.BEFORE)
        self.assertIn("הודעה קודמת 5", line)
        self.assertNotIn("הודעה קודמת 0", line)
        whole = self.line({"text": "קצר", "sender": "Azaria"}, before=self.BEFORE)
        self.assertEqual([whole.index("הודעה קודמת %d" % i) for i in range(6)],
                         sorted(whole.index("הודעה קודמת %d" % i) for i in range(6)), "oldest first, as it says")

    def test_a_quote_longer_than_the_room_says_it_is_cut_and_how_the_rest_is_read(self):
        line = self.line({"text": "ב" * 3800, "sender": "Azaria"}, before=self.BEFORE)
        self.assertIn("of its 3800 characters", line)
        self.assertIn("./dgo telegram desk show 6694", line)
        self.assertLessEqual(len(line), relay_group.LINE_MOST)
        own = self.line({"text": "ב" * 3800, "sender": "Azaria"}, text="ג" * 3000, before=self.BEFORE)
        self.assertGreaterEqual(own.count("ב"), relay_group.QUOTE_LEAST - 5, "never shorter than it was")
        self.assertNotIn("— הקשר", own)

    def test_a_route_with_the_longest_line_and_opening_fits_the_claude_apps_door(self):
        # the door refuses a longer text (413) and he gets no answer at all — its limit is read from its own file
        door = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "bina-claude", "adapter", "server.mjs")
        with open(door, encoding="utf-8") as fh:
            most = int(re.search(r"const TEXT_MOST = .*?: (\d+)\)", fh.read()).group(1))
        self.assertLess(relay_group.WAITING_MAX_CHARS + 500, most, "messages that waited go out as one text, to the same door")
        line = self.line({"text": "ב" * 3800, "sender": "Azaria"}, before=self.BEFORE)
        line += "x" * (relay_group.LINE_MOST - len(line))
        for lead in (route.OPENED % ("ד" * route.OPEN_MAX), route.OPEN_FIRST % "Hebrew"):
            told = route.brief("claude/claude-opus-5-6", {"provider": route.CLAUDE, "model": "claude-opus-5-6"}, line,
                               "Bina Solutions Main", "ED", 6704, said="…") + lead
            self.assertLessEqual(len(told), most)

    def test_his_own_longest_message_reaches_the_claude_app_and_says_where_its_rest_is(self):
        # DGO-4003: 3,000 characters of his own were refused at the door (8,538 with the brief), and so was a list of
        # many short lines; he read that no conversation was opened. Telegram's own limit is 4,096
        door = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "bina-claude", "adapter", "server.mjs")
        with open(door, encoding="utf-8") as fh:
            door = fh.read()
        most, rows = (int(re.search(r"const %s = .*?: (\d+)\)" % k, door).group(1)) for k in ("TEXT_MOST", "TEXT_LINES_MOST"))
        self.assertEqual((fits.DOOR_MOST, fits.DOOR_LINES), (most, rows))
        words = "תחילת ההודעה. " + "עוד בקשה אחת " * 400
        for text in (words[:4096].strip(), "\n".join(["שורה קצרה"] * 400), "ח" * 4096, "😀" * 2048,
                     "\n".join(["א\u2028ב\x0bג"] * 39)):
            for quote in (None, {"text": "ב" * 3800, "sender": "Azaria"}, {"text": "קצר", "sender": "Azaria"},
                          {"text": "😀" * 2000, "sender": "Azaria"}):
                line = self.line(quote, text=text, before=self.BEFORE)
                self.assertIn(text.splitlines()[0][:200], line)
                self.assertIn("of its %d characters" % len(text), line)
                self.assertIn("`./dgo telegram desk show 2978`", line)
                for lead in (route.OPENED % ("ד" * route.OPEN_MAX), route.OPEN_FIRST % "Hebrew"):
                    told = route.brief("claude/claude-opus-5-6", {"provider": route.CLAUDE, "model": "claude-opus-5-6"},
                                       line, "Bina Solutions Main", "ED", 2978, said=text) + lead
                    self.assertLessEqual(fits.units(told), most)
                    self.assertLessEqual(len(told.splitlines()), rows)

    def test_a_lanes_brief_fits_the_door_with_his_longest_request_in_it(self):
        # the desk's side workers build their own text: 3,000 characters with a reply, a file, a promise and siblings
        # came to 8,444, and 200 short lines to 211 — refused, and the lane never opened (the second reader)
        import lanes
        at = "2026-12-23T00:00:00Z"
        for text in ("עוד בקשה אחת " * 400, "\n".join(["שורה"] * 400), "😀" * 2048, "קצר"):
            text = text[:4096].strip()
            rec = {"message_id": 7312, "at": at, "text": text, "reply_to": 7311, "media": True, "items": ["DGO-1", "DGO-2"],
                   "promises": [{"what": "ה" * 300}]}
            others = [{"message_id": 7000 + i, "at": at, "text": "ו" * 200} for i in range(3)]
            told = lanes.brief("lane-1", "opus", rec, "Bina Solutions Main", 0.0, lambda _: 0.0, "lane-abc", others)
            self.assertLessEqual(fits.units(told), fits.DOOR_MOST)
            self.assertLessEqual(len(told.splitlines()), fits.DOOR_LINES)
            self.assertNotIn(lanes.WORDS_HERE, told)
            self.assertIn("«%s»" % text if text == "קצר" else "`./dgo telegram desk show 7312`", told)

    def test_a_message_that_fits_is_never_touched(self):
        for text in ("קצר", "א" * 1500, "\n".join(["שורה"] * relay_group.OWN_LINES)):
            line = self.line({"text": "ב" * 3800, "sender": "Azaria"}, text=text)
            self.assertIn(text, line)
            self.assertNotIn("goes on", line)

    def test_the_rest_of_his_message_is_on_the_desk_whole(self):
        r, text = Stream([]), ("בקשה " * 900)[:4096].strip()
        relay_group.desk.remember(r, said(2978, text, "ED"), "2026-12-23T00:00:00Z")
        self.assertEqual(relay_group.desk.recall(r, GROUP, 2978)["text"], text)

    def test_a_record_kept_before_it_was_kept_whole_is_read_from_the_stream(self):
        r = Stream([("message.new", "2026-12-21T12:29:00Z", said(6694, self.LONG))])
        with mock.patch.object(relay_group.desk, "TEXT_KEEP", relay_group.KEPT_BEFORE):
            relay_group.desk.remember(r, said(6694, self.LONG), "2026-12-21T12:29:00Z")
            relay_group.desk.remember(r, said(6695, self.LONG), "2026-12-21T12:30:00Z")
        self.assertIn("ואני רוצה לראות", relay_group.quote_of(r, self.reply(6694))["text"])
        self.assertIn("ואני רוצה לראות", relay_group.desk.recall(r, GROUP, 6694)["text"], "`desk show` reads it too")
        self.assertEqual(relay_group.desk.recall(r, GROUP, 6694)["at"], "2026-12-21T12:29:00Z")
        self.assertEqual(len(relay_group.quote_of(r, self.reply(6695))["text"]), relay_group.KEPT_BEFORE,
                         "gone from the stream: what was kept is what there is")

    def test_desk_show_reads_any_message_of_the_group_whole(self):
        r, out = Stream([]), io.StringIO()
        relay_group.desk.remember(r, said(6694, self.LONG), "2026-12-21T12:29:00Z")
        with mock.patch.object(relay_group.desk, "_redis", return_value=r), mock.patch.object(sys, "stdout", out):
            self.assertEqual(relay_group.desk.main(["desk", "show", "6694", "--chat", str(GROUP)]), 0)
        self.assertIn("ואני רוצה לראות את הפקודות", out.getvalue())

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
