#!/usr/bin/env python3
"""A «@<model>» route from the bot's reader, and the model's first words as its reply (route.Acker, DGO-2758 — the
owner, msg 2651: «גם פה אני רוצה אות ראשונה בתוך פחות מ 1s»; msgs 2670/2671: «התכוונתי לאות ראשונה מהמודל לא כל
המעטפת הזאת»), without redis, the door or Telegram:
    python3 apps/azaria-group/relay/test_route_ack.py
What is asked: the bot's reader starts a «@deepseek …» route itself and says nothing of its own; a plain reply is offered
to the relay's start (msg 3138); a person's @mention, a stranger under «only approved» and an ordinary line are not
started there; the reply starts with the answer's first
letter (no label line) and grows as it is written; a line written before a tool call («בודק…») is never shown; the
answer is written into its own reply (ANS) and never into the reply of the model's opening, which stays as it was sent
(DGO-3115), and without one it is replied anew as before; a message a route holds is held; the catalog is read ahead;
an edit Telegram calls «not modified» is a reply that already says it."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import route         # noqa: E402
from test_desk import FakeRedis, GROUP, own_settings   # noqa: E402

CATALOG = {"default": {"provider": "deepseek-official", "model": "deepseek-flash"},
           "groups": [{"id": "deepseek-official", "name": "DeepSeek", "models": [{"id": "deepseek-flash"}]}]}


class Redis(FakeRedis):
    def cmd(self, op, *a):
        if op == "SET":
            self.h.setdefault("__keys__", {})[a[0]] = a[1]
            return "OK"
        if op == "GET":
            return self.h.get("__keys__", {}).get(a[0])
        return super().cmd(op, *a)


class Bot:
    def __init__(self):
        self.said, self.marks = [], []

    def reply(self, chat, msg, text):
        self.said.append((msg, text))
        return 7000 + len(self.said)

    def edit(self, chat, mid, text):
        raise AssertionError("msg %s rewritten — the group's messages are never edited (msg 3844)" % mid)

    def mark(self, chat, msg, emoji):
        self.marks.append((msg, emoji))


def door(method, path, body=None):
    if path == "/v1/models":
        return CATALOG
    if path == "/v1/presets":
        return {"presets": []}
    raise AssertionError(path)


def message(mid, text, sender=111):
    return {"message_id": mid, "text": text, "chat_id": GROUP, "sender_id": sender}


def event_of(msg):
    return ("message.new", "title", dict(msg))


class Ctx:
    def __init__(self, r, bot):
        self.r, self.bot = r, bot

    def redis_fn(self):
        return self.r


class Reader(unittest.TestCase):
    def setUp(self):
        route._CACHE.update(doc=None, at=0.0)
        self.r, self.bot, self.started = Redis(), Bot(), []

    def acker(self, may=lambda data: True):
        return route.Acker(self.bot, door, lambda: self.r, may, event_of, clock=lambda: 100.0,
                           start=lambda ev: self.started.append(ev) or True)

    def test_a_route_starts_from_the_reader_and_the_bot_says_nothing_of_its_own(self):
        self.assertTrue(self.acker().ack(message(2668, "@deepseek היי"), heard=99.6))
        self.assertEqual([(e["type"], e["data"]["message_id"]) for e in self.started], [("message.new", 2668)])
        self.assertEqual(self.bot.said, [], "no «⏳ קיבלתי»: his msg 2670")

    def test_a_mention_a_stranger_and_a_plain_line_are_not_started_there(self):
        self.assertFalse(self.acker().ack(message(1, "@moshe מה נשמע")))                    # a person, not a model
        self.assertFalse(self.acker(may=lambda data: False).ack(message(2, "@deepseek היי")))   # «only approved»
        self.assertEqual(self.started, [])
        own_settings(self, "off")                     # «/model off»: a plain line is the answerer's, never offered
        self.assertFalse(self.acker().ack(message(3, "היי")))
        self.assertEqual(self.started, [])
        own_settings(self)                            # nothing chosen: the newest Opus (DGO-3338) — `start` decides
        self.assertTrue(self.acker().ack(message(4, "היי")))
        self.assertEqual([e["data"]["message_id"] for e in self.started], [4])

    def test_a_plain_reply_is_offered_to_the_relays_start(self):
        # msg 3134 (2026-12-04): his reply to a «@ds» answer, with no «@», waited behind the loop (msg 3138)
        reply = dict(message(3134, "בתור התחלה"), reply_to=3133)
        self.assertTrue(self.acker().ack(reply, heard=99.6))
        self.assertEqual([e["data"]["message_id"] for e in self.started], [3134])
        declined = route.Acker(self.bot, door, lambda: self.r, lambda data: True, event_of, clock=lambda: 100.0,
                               start=lambda ev: False)      # not a model's session: the loop takes it, as before
        self.assertFalse(declined.ack(dict(message(3135, "ראית?"), reply_to=3120)))
        self.assertFalse(self.acker(may=lambda data: False).ack(dict(message(3136, "כן"), reply_to=3133)))
        self.assertEqual(self.bot.said, [])

    def test_the_catalog_is_read_ahead_while_nothing_waits(self):
        self.acker().warm()
        self.assertEqual(route._CACHE["doc"]["default"]["provider"], "deepseek-official")


class Reply(unittest.TestCase):
    def setUp(self):
        self.r, self.bot = Redis(), Bot()
        self.data = {"chat_id": GROUP, "message_id": 2668}

    def test_the_answer_is_never_written_into_the_first_words_reply(self):
        # DGO-3115 (the owner, 12-09: «that first message stays … now the first message gets overwritten»): until then
        # this test asserted the answer written INTO the reply that carried the model's first words, «no second message»
        self.r.cmd("SET", route.ACK % (GROUP, 2668), "6001", "EX", "60")     # the model's first words went out as 6001
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "היי, אני כאן."), 7001)
        self.assertEqual(self.bot.said, [(2668, "‏היי, אני כאן.")], "the next message; the opening as it was sent")

    def test_what_was_said_below_his_message_is_never_sent_again(self):
        # msg 3844 (DGO-3143): the answer is never written into a reply — what is new is a message of its own, and only
        # what is new: Words sent this step already, and the turn's end says the same words
        self.r.cmd("SET", route.ANS % (GROUP, 2668), json.dumps([[6002, "היי, אני כאן."]]), "EX", "60")
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "היי, אני כאן."), 6002, "the answer: what was sent")
        self.assertEqual(self.bot.said, [], "nothing sent twice")
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "היי, אני כאן.\n\nהדיסק תקין."), 7001)
        self.assertEqual(self.bot.said, [(2668, route.RLM + "הדיסק תקין.")], "only what came after it")
        self.assertEqual(json.loads(self.r.cmd("GET", route.ANS % (GROUP, 2668))),
                         [[6002, "היי, אני כאן."], [7001, "הדיסק תקין."]])

    def test_without_a_first_reply_the_answer_is_replied_as_before(self):
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "answer"), 7001)

    def test_a_reply_kept_before_the_change_is_never_written_into(self):
        # ANS kept as one number (DGO-3115: the reply the answer was being written into): the answer is a new message
        self.r.cmd("SET", route.ANS % (GROUP, 2668), "7009", "EX", "60")
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "answer"), 7001)
        self.assertEqual(self.bot.said, [(2668, route.RLM + "answer")])

    def test_a_short_answer_found_inside_an_earlier_message_is_still_sent(self):
        # the second reader: «כן» is inside «סוכן», «למעלה.» ends the opening — words inside a message are not it
        self.r.cmd("SET", route.ANS % (GROUP, 2668), json.dumps([[6001, "בודק את הסוכן של הגיבוי."]]), "EX", "60")
        self.assertEqual(route.say(Ctx(self.r, self.bot), self.data, "כן"), 7001)
        self.assertEqual(self.bot.said, [(2668, route.RLM + "כן")])
        lead = "בודק אם השרת למעלה."
        self.assertEqual(route.unsaid(lead, [lead], "למעלה."), "למעלה.")
        self.assertEqual(route.unsaid(lead, [lead], lead), "", "the opening itself, again, is never a message")

    def test_a_long_answer_cut_short_is_no_answer_yet_and_the_next_run_sends_the_rest(self):
        long = "\n\n".join("פסקה %d: " % i + "מילה " * 120 for i in range(12))
        n = len(route.pieces(long))

        class Breaks(Bot):
            def reply(self, chat, msg, text):
                return None if len(self.said) == 1 else Bot.reply(self, chat, msg, text)
        bot = Breaks()
        self.assertIsNone(route.say(Ctx(self.r, bot), self.data, long), "its second piece did not go out")
        kept = json.loads(self.r.cmd("GET", route.ANS % (GROUP, 2668)))
        self.assertEqual(len(kept), 1, "what went out is kept")
        again = Bot()
        sent = route.say(Ctx(self.r, again), self.data, long)
        self.assertIsNotNone(sent)
        self.assertEqual(len(again.said), n - 1, "only the rest, never the first piece twice")

    def test_a_long_answer_is_several_messages_never_cut(self):
        long = "\n\n".join("פסקה %d: " % i + "מילה " * 120 for i in range(12))
        self.assertGreater(len(long), route.PART * 2)
        route.say(Ctx(self.r, self.bot), self.data, long)
        parts = [t.lstrip(route.RLM) for _, t in self.bot.said]
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(p) <= route.PART for p in parts))
        self.assertEqual(" ".join(" ".join(parts).split()), " ".join(long.split()), "every word, once, in order")

    def test_a_message_a_route_holds_is_held(self):
        self.assertFalse(route.held(self.r, self.data))
        self.r.cmd("SET", route.LEASE % (GROUP, 2668), "1")
        self.assertTrue(route.held(self.r, self.data))

    def test_an_answer_that_repeats_the_opening_is_not_doubled(self):
        # msg 2729 (2026-12-02 14:40Z): the quick stage opened with «היי ED. מה צריך?», the session answered the same
        # words, and the reply read them twice (msg 2730)
        lead = "היי ED. מה צריך?"
        self.assertEqual(route.opened(lead, "היי ED. מה צריך?"), lead)
        self.assertEqual(route.opened(lead, "היי ED.  מה צריך?\n\nהדיסק תקין."), "היי ED.  מה צריך?\n\nהדיסק תקין.")
        self.assertEqual(route.opened(lead, "הדיסק תקין."), lead + "\n\nהדיסק תקין.", "what follows is still added")
        self.assertEqual(route.opened(lead, ""), lead)
        self.assertEqual(route.opened("", "תשובה"), "תשובה")

    def test_a_greeting_is_never_followed_by_another_one(self):
        # msg 3356 (2026-12-06 09:13Z) was «היי» alone: the opening asked «שלום ED, מה צריך?» and the session, with
        # nothing to add, asked again «היי, מה קורה?» — msg 3358: «השאלה השנייה מיותרת פה זה באג»
        lead = "שלום ED, מה צריך?"
        self.assertEqual(route.opened(lead, "היי, מה קורה?"), lead)
        self.assertEqual(route.opened(lead, "היי, מה קורה?\n\nהדיסק תקין."), lead + "\n\nהדיסק תקין.")
        self.assertEqual(route.opened(lead, ""), lead)
        self.assertEqual(route.opened("", "היי, מה קורה?"), "היי, מה קורה?", "no opening: nothing is taken from it")

    def test_an_answer_with_something_in_it_is_kept_whole(self):
        lead = "היי, מה צריך?"
        for text in ("היי, הדיסק תקין וזמין לעבודה.", "הדיסק תקין.", "היי, מה קורה עם הדיסק?",
                     "יש חדש: הקבלה הונפקה.", "היי, אני כאן — ספר לי מה צריך."):
            self.assertEqual(route.opened(lead, text), lead + "\n\n" + text, text)

    def test_an_answer_still_repeating_the_opening_is_not_doubled_as_it_streams(self):
        # msg 2743 (2026-12-02 15:23Z): the session wrote its 100-character opening again; Words.show rewrote the
        # reply from the 80th character until DGO-3143, when the words so far were only the start of the opening
        lead = "אני בודק עכשיו את המצב בפועל — גם את תור העבודה וגם מה שהקלוד רץ עליו — ואומר לך בדיוק מה תקוע ולמה."
        self.assertEqual(route.opened(lead, lead[:80]), lead)
        self.assertEqual(route.opened(lead, lead[:-1]), lead)
        self.assertEqual(route.opened(lead, lead + "\n\nתקוע: הדיסק."), lead + "\n\nתקוע: הדיסק.")
        self.assertEqual(route.opened(lead, "תקוע: הדיסק."), lead + "\n\nתקוע: הדיסק.", "what follows is still added")


def sse(*events):
    """The door's SSE for a list of (type, data), as bytes lines."""
    out = [b":ok\n", b"\n"]
    for kind, data in events:
        out += [("event: %s\n" % kind).encode(), ("data: %s\n" % json.dumps(data, ensure_ascii=False)).encode(), b"\n"]
    return out


ANSWER = "היי, אני כאן. הדיסק של ה-HP תקין: 41% בשימוש, ואין שגיאות קלט/פלט ביומן מאז הבוקר, כך שאפשר להמשיך."
NARRATION = "בודק את הדיסק של ה-HP ואת היומן שלו כדי לענות לך על זה בצורה מדויקת ומלאה, רגע אחד בבקשה."


class LiveWords(unittest.TestCase):
    def setUp(self):
        self.r, self.bot, self.t = Redis(), Bot(), {"now": 100.0}
        self.data = {"chat_id": GROUP, "message_id": 2700}

    def words(self):
        return route.Words(Ctx(self.r, self.bot), self.data, clock=lambda: self.t["now"])

    def test_an_answer_is_one_message_sent_once_its_step_is_known_as_one(self):
        # until DGO-3143 the reply opened at its 80th character and was rewritten as it grew; a message that grows needs
        # an edit (msg 3844), so the step's words go out whole, once no tool call follows them
        w = self.words()
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": ANSWER[:80]})
        w.event("delta", {"kind": "text", "text": ANSWER[80:]})
        w.event("assistant", {"seq": 3, "text": ANSWER})
        self.assertEqual(self.bot.said, [], "a tool call may still follow it")
        w.event("turn.end", {"seq": 4})
        self.assertEqual(self.bot.said, [(2700, route.RLM + ANSWER)])     # no label line (msg 2671)
        self.assertEqual(json.loads(self.r.cmd("GET", route.ANS % (GROUP, 2700))), [[7001, ANSWER]])
        self.assertIsNone(route.acked(Ctx(self.r, self.bot), self.data), "never an opening's (DGO-3115)")

    def test_a_line_before_a_tool_call_is_never_shown(self):
        w = self.words()
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": "בודק…"})
        w.event("delta", {"kind": "tool", "name": "bash"})
        w.event("delta", {"kind": "text", "text": NARRATION})           # the same step: still narration
        w.event("assistant", {"seq": 5, "text": "בודק…" + NARRATION})
        w.event("tool.call", {"seq": 5, "name": "bash"})
        w.event("tool.result", {"seq": 6, "ok": True})
        self.assertEqual(self.bot.said, [], "his msg 2671: «בודק…» is not his answer")
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": ANSWER})
        w.event("assistant", {"seq": 7, "text": ANSWER})
        w.event("attempt.start", {})                                    # the next step began: that one was an answer
        self.assertEqual(self.bot.said, [(2700, route.RLM + ANSWER)])

    def test_a_short_answer_is_shown_once_its_step_is_known_as_one(self):
        w = self.words()
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": "היי!"})
        self.assertEqual(self.bot.said, [])                              # it may yet call a tool
        w.event("assistant", {"seq": 3, "text": "היי!"})
        w.event("step.end", {"seq": 4})
        self.assertEqual(self.bot.said, [], "a step's end says nothing: the Claude app tells its tool call after it")
        w.event("turn.end", {"seq": 5})
        self.assertEqual(self.bot.said, [(2700, route.RLM + "היי!")])

    def test_a_retry_writes_anew(self):
        w = self.words()
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": "בודק"})
        w.event("attempt.start", {})
        w.event("delta", {"kind": "text", "text": "הכול תקין."})
        w.event("assistant", {"seq": 3, "text": "הכול תקין."})
        w.event("turn.end", {"seq": 4})
        self.assertEqual(self.bot.said, [(2700, route.RLM + "הכול תקין.")])

    def test_nothing_is_written_after_stop(self):
        w = self.words()
        w.event("assistant", {"seq": 3, "text": ANSWER})
        w.stop()
        self.t["now"] += 10
        w.event("turn.end", {"seq": 4})
        self.assertEqual(self.bot.said, [])

    def test_the_stream_is_read_until_the_turn_ends_and_its_snapshot_drops_the_narration(self):
        w = self.words()
        lines = sse(("snapshot", {"events": [{"type": "turn.start"},
                                             {"type": "assistant", "seq": 5, "text": "בודק…"},
                                             {"type": "tool.call", "seq": 5, "name": "bash"},
                                             {"type": "tool.result", "seq": 6, "ok": True}]}),
                    ("assistant", {"type": "assistant", "seq": 8, "text": "היי"}),
                    ("turn.end", {"type": "turn.end", "seq": 9}),
                    ("delta", {"type": "delta", "kind": "text", "text": "never"}))
        w.follow(lambda path: iter(lines), "s-1", until=10_000)
        self.assertEqual(self.bot.said, [(2700, route.RLM + "היי")], "the narration never, nothing after the turn's end")


class Outcome(unittest.TestCase):
    def test_the_answer_is_the_last_line_that_called_no_tool(self):
        evs = [{"type": "turn.start"}, {"type": "assistant", "seq": 3, "text": "היי, הכול תקין."},
               {"type": "assistant", "seq": 5, "text": "בודק…"}, {"type": "tool.call", "seq": 5, "name": "bash"},
               {"type": "turn.end", "seq": 7, "reason": {"kind": "max-steps"}}]
        self.assertEqual(route.outcome(evs), ("answer", "היי, הכול תקין."))
        self.assertEqual(route.outcome(evs[:1] + evs[2:]), ("answer", "בודק…"))   # nothing else: better than nothing


if __name__ == "__main__":
    unittest.main()
