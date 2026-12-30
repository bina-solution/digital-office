#!/usr/bin/env python3
"""The buttons under a refusal (taps.py, context/dgo/azaria.md §4.8, DGO-3360), without redis, the door or Telegram:
    python3 apps/azaria-group/relay/test_taps.py
What is asked: a provider's refusal, and a start that never reached one, end with the question and a button for each model
that can take the message now — never the one that refused; a tap sends the same message to the one on the button, once,
and its whole answer comes below his message; a second tap, a stranger under «only approved» and another bot's data send
nothing; the group's own model stays; where no other model is there, or the choice cannot be kept, the line is as it was."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import botsource      # noqa: E402
import commands       # noqa: E402
import desk           # noqa: E402
import route          # noqa: E402
import taps           # noqa: E402
import test_route as tr   # noqa: E402
from test_desk import GROUP   # noqa: E402

ASK = taps.WORDS["he"]["ask"]


class Bot(tr.Bot):
    """The bot with its buttons: `rows` keeps what each reply carried."""
    buttons, tok = True, "t"

    def __init__(self):
        super().__init__()
        self.rows = []

    def reply(self, chat, msg, text, keys=None):
        self.rows.append(keys)
        return super().reply(chat, msg, text)


class Taps(unittest.TestCase):
    def setUp(self):
        self.r, self.bot, self.calls = tr.Redis(), Bot(), []
        route.POLL_S = 0.0
        tr.fresh()
        self.open = {"ids": set(), "only": False}
        for p in (mock.patch.object(commands, "access", lambda: (self.open["ids"], self.open["only"])),
                  mock.patch.object(commands, "http_json", lambda url, body, timeout=0: self.calls.append(
                      (url.rsplit("/", 1)[1], body)) or {"ok": True})):
            p.start()
            self.addCleanup(p.stop)

    def refused(self, mid=5001, text="@deepseek תסכם את השבוע", door=None):
        door = door or tr.Door(events={"deepseek-official": tr.REFUSED})
        ctx = tr.Ctx(self.r, door, self.bot)
        tr.take(self.r, tr.record(self.r, mid, text), ctx)
        return ctx, door

    def tap(self, ctx, data, sender=111, under=9001):
        body = {"id": "q1", "data": data, "from": {"id": sender},
                "message": {"message_id": under, "chat": {"id": GROUP}}}
        with mock.patch.object(route, "run", self.runner()):
            return taps.tapped(ctx, body, lambda r, ev: "TG: msg %s %s" % (ev["data"]["message_id"], ev["data"]["text"]))

    @staticmethod
    def runner():
        run = route.run
        return lambda *a, **k: run(*a, **dict(k, pause=lambda s: None))

    def test_a_refusal_ends_with_the_question_and_a_button_for_each_other_model(self):
        self.refused()
        (msg, said), = self.bot.said
        self.assertTrue(said.endswith("\n" + ASK), said)
        self.assertNotIn(route.NO_SWITCH.strip(), said)
        (rows,) = self.bot.rows
        self.assertEqual([r[0]["callback_data"] for r in rows], ["mdl:5001:1:0", "mdl:5001:1:1"])
        self.assertEqual([r[0]["text"] for r in rows], ["מודל מקומי · portable-ubuntu", "מודל מקומי · exampleu"])
        self.assertNotIn("DeepSeek", json.dumps(rows, ensure_ascii=False))
        self.assertEqual(desk.load(self.r, GROUP, 5001)["state"], "failed", "it ends there, as before")

    def test_a_tap_sends_the_same_message_once_and_its_whole_answer_comes(self):
        ctx, door = self.refused()
        self.assertTrue(self.tap(ctx, "mdl:5001:1:0"))
        self.assertEqual([door.sessions[sid]["model"][0] for sid in door.sent], ["deepseek-official", tr.DELL])
        self.assertIn("תסכם את השבוע", list(door.sent.values())[1])
        self.assertEqual([m for m, _ in self.bot.said], [5001, 5001])
        self.assertEqual(self.bot.said[1][1], route.RLM + "בוצע.")
        self.assertIsNone(self.bot.rows[1])
        self.assertEqual([c for c, _ in self.calls], ["answerCallbackQuery"], "what was sent is never changed (msg 3844)")
        self.assertIn("מודל מקומי · portable-ubuntu", self.calls[0][1]["text"])
        rec = desk.load(self.r, GROUP, 5001)
        self.assertEqual((rec["state"], rec["answers"]), ("dropped", [9001, 9002]))
        self.assertEqual(self.bot.marks[-1], (5001, "💯"))
        self.assertFalse(self.tap(ctx, "mdl:5001:1:1"), "the first tap took it")
        self.assertEqual(len(door.sent), 2)
        self.assertEqual(self.calls[-1][1]["text"], taps.WORDS["he"]["old"])

    def test_the_group_s_own_model_stays(self):
        ctx, door = self.refused()
        before = {k: v for k, v in self.r.h["__keys__"].items() if "model" in k}
        self.tap(ctx, "mdl:5001:1:0")
        self.assertEqual({k: v for k, v in self.r.h["__keys__"].items() if "model" in k}, before)

    def test_a_second_refusal_offers_neither_of_the_two(self):
        ctx, door = self.refused(door=tr.Door(events={"deepseek-official": tr.REFUSED, tr.DELL: tr.REFUSED}))
        self.tap(ctx, "mdl:5001:1:0")
        self.assertEqual([[b["text"] for b in r] for r in self.bot.rows[1]], [["מודל מקומי · exampleu"]])
        self.assertFalse(self.tap(ctx, "mdl:5001:1:0"), "the first line's button names the one that refused since")
        self.assertEqual((len(door.sent), self.calls[-1][1]["text"]), (2, taps.WORDS["he"]["old"]))
        self.assertTrue(self.tap(ctx, "mdl:5001:2:0", under=9002))
        self.assertEqual([door.sessions[sid]["model"][0] for sid in door.sent][2], "dgo-ollama-exampleu")
        self.assertEqual(self.bot.said[2][1], route.RLM + "בוצע.")

    def test_where_no_other_model_is_there_the_line_is_as_it_was(self):
        one = dict(tr.CATALOG, groups=tr.CATALOG["groups"][:1], routableProviders=["deepseek-official"],
                   default={"provider": "deepseek-official", "model": "deepseek-flash"})
        self.refused(door=tr.Door(catalog=one, events={"deepseek-official": tr.REFUSED}))
        self.assertIn(route.NO_SWITCH.strip(), self.bot.said[0][1])
        self.assertEqual(self.bot.rows, [None])

    def test_a_choice_that_cannot_be_kept_and_a_bot_with_no_buttons_leave_the_line(self):
        cmd = self.r.cmd
        with mock.patch.object(self.r, "cmd", lambda op, *a: (_ for _ in ()).throw(ConnectionError("down"))
                               if op == "SET" and str(a[0]).startswith("azaria-group:tap:") else cmd(op, *a)):
            self.refused()
        self.assertIn(route.NO_SWITCH.strip(), self.bot.said[0][1])
        self.bot = tr.Bot()
        self.refused(mid=5002)
        self.assertIn(route.NO_SWITCH.strip(), self.bot.said[0][1])

    def test_a_stranger_and_another_data_send_nothing(self):
        ctx, door = self.refused()
        self.open.update(ids={"222"}, only=True)
        self.assertFalse(self.tap(ctx, "mdl:5001:1:0", sender=333))
        self.assertEqual(self.calls, [("answerCallbackQuery", {"callback_query_id": "q1",
                                                               "text": taps.WORDS["he"]["not_you"]})])
        for data in ("mdl:5001", "mdl:5001:0", "mdl:x:1:0", "ok:5001:1:0", "mdl:5001:1:77", "mdl:5001:1:9"):
            self.assertFalse(self.tap(ctx, data, sender=222))
        self.assertEqual(len(door.sent), 1)
        self.assertTrue(self.tap(ctx, "mdl:5001:1:0", sender=222), "the stranger's tap took nothing from him")

    def test_a_recorded_refusal_and_a_named_model_nothing_routes(self):
        with mock.patch.object(route.dropped, "down", lambda *a, **k: {"deepseek-official": {}}):
            self.refused(text="היי ג'מיני תבדוק את זה", door=tr.Door())
        self.assertTrue(self.bot.said[0][1].endswith(ASK))
        self.assertEqual([r[0]["text"] for r in self.bot.rows[0]], ["מודל מקומי · portable-ubuntu", "מודל מקומי · exampleu"])

    def test_a_provider_the_door_says_is_refusing_is_not_offered(self):
        doc = dict(tr.CATALOG, refusingProviders=[tr.DELL])
        self.refused(door=tr.Door(catalog=doc, events={"deepseek-official": tr.REFUSED}))
        self.assertEqual([r[0]["text"] for r in self.bot.rows[0]], ["מודל מקומי · exampleu"])

    def test_a_model_that_left_since_is_said_and_no_other_takes_it(self):
        ctx, door = self.refused()
        door.catalog.update(groups=[g for g in door.catalog["groups"] if g["id"] != tr.DELL])
        route._CACHE.update(doc=None, at=0.0)
        self.assertFalse(self.tap(ctx, "mdl:5001:1:0"))
        self.assertEqual(self.calls[-1][1]["text"], taps.WORDS["he"]["gone"] % "מודל מקומי · portable-ubuntu")
        self.assertEqual((len(door.sent), ctx.delivered), (1, []))
        self.assertTrue(self.tap(ctx, "mdl:5001:1:1"), "the other button still works")

    def test_a_route_taken_up_after_a_restart_offers_nothing(self):
        ctx = tr.Ctx(self.r, tr.Door(), self.bot)
        line = "שורה." + route.NO_SWITCH
        data = {"chat_id": GROUP, "message_id": 5001, "sender": "ED"}
        self.assertEqual(taps.offer(ctx, data, line, "deepseek-official"), line)
        self.assertNotIn("keys", data)
        self.assertNotEqual(taps.offer(ctx, dict(data, text="שלום"), line, "deepseek-official"), line)

    def test_the_claude_app_is_offered_on_the_group_s_default(self):
        doc = dict(tr.WITH_CLAUDE)
        with mock.patch.object(route.dropped, "app_now", lambda *a, **k: None):
            self.assertEqual(taps.others(doc, ["deepseek-official"])[0], ["claude/opus", "אופוס"])
            self.assertNotIn("claude/opus", [n for n, _ in taps.others(doc, ["claude"])])
        with mock.patch.object(route.dropped, "app_now", lambda *a, **k: {"why": "x"}):
            self.assertNotIn("claude/opus", [n for n, _ in taps.others(doc, [])])


class Reader(unittest.TestCase):
    """The bot's reader hands on a tap of ours in this group, and no other."""

    def test_which_taps_are_handed_on(self):
        from test_botsource import CHAT, PERSON, FakeRedis, source
        r, got = FakeRedis(), []
        src = source(r)
        src.on_tap = got.append
        for data, chat in (("mdl:5001:0", CHAT), ("ok:1.2.3.4", CHAT), ("sec:ok:1.2.3.4", CHAT),
                           ("mdl:5001:0", {"id": -5000000001, "title": "x", "type": "group"})):
            src.on_sec = lambda b: None
            src.handle(r, {"update_id": 30, "callback_query": {"id": "1", "data": data, "from": PERSON,
                                                               "message": {"message_id": 5, "chat": chat}}})
        self.assertEqual([b["data"] for b in got], ["mdl:5001:0"])
        self.assertEqual(taps.PREFIX, botsource.MODEL_PREFIX)

    def test_the_reply_carries_its_rows(self):
        sent = []
        bot = commands.Bot(lambda: "t")
        self.assertTrue(bot.buttons)
        with mock.patch.object(commands, "http_json", lambda url, body, timeout=0: sent.append(body) or
                               {"result": {"message_id": 7}}):
            rows = [[{"text": "א", "callback_data": "mdl:1:0"}]]
            self.assertEqual(bot.reply(GROUP, 1, "שורה", keys=rows), 7)
            bot.reply(GROUP, 1, "שורה")
        self.assertEqual(sent[0]["reply_markup"], {"inline_keyboard": rows})
        self.assertNotIn("reply_markup", sent[1])


if __name__ == "__main__":
    unittest.main()
