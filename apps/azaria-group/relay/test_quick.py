#!/usr/bin/env python3
"""A «@<model>» message's reply opens with the model's own words, straight from it (quick.py, route.ask — DGO-2758, the
owner's msg 2651: «גם פה אני רוצה אות ראשונה בתוך פחות מ 1s»; msg 2670: «התכוונתי לאות ראשונה מהמודל לא כל המעטפת
הזאת»; msg 2697: «תמיד להתחיל בכמה מילים הסבר»), without the vault, the model, Telegram or redis:
    python3 apps/azaria-group/relay/test_quick.py
What is asked: the model's first words are his reply the moment they exist, and that reply stays as it was sent; Azaria's
session then always does the work, and its answer is the NEXT message (DGO-3115, the owner 12-09: «that first message
stays»; until then it was written into the opening's reply); a step shown that turns out narration is taken back, never
left as «…»; a session with nothing to add leaves the opening as it is; a model that says nothing, a refusal, a file, a
provider the relay cannot ask itself: the route as it was; an opening nothing confirmed is never sent a second time, and
one that never reached Telegram goes the bot's own way; the stream is read as the model sends it, gives up when no word comes in
FIRST_S even while it pings, and a connection is kept for the next message only when it was read to its end; a
connection the host closed is replaced once, and a message to Telegram is never sent twice; a refused key is not asked
for again at once, and a key that is not one never reaches a log."""
import http.client
import io
import json
import os
import sys
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import desk          # noqa: E402
import quick         # noqa: E402
import route         # noqa: E402
from test_desk import GROUP   # noqa: E402
from test_route import Bot, Ctx, Door, Redis, answered, fresh, record, take   # noqa: E402


class Model:
    """The relay's Quick, with the model's words given: `pieces` as it writes them, `fails` to refuse before any;
    `line` is what its open line to Telegram does (None: it works, and he sees the same chat as the bot's)."""

    def __init__(self, bot, pieces=(), fails=None, can=("deepseek-official",), line=None):
        self.bot, self.pieces, self.fails, self.providers, self.line = bot, list(pieces), fails, can, line
        self.asked, self.sent = [], []

    def can(self, provider):
        return provider in self.providers

    def stream(self, pick, system, text):
        self.asked.append((pick, system, text))
        if self.fails:
            raise self.fails
        for p in self.pieces:
            yield p

    def telegram(self, tok, method, payload):
        self.sent.append((method, payload))
        if self.line is not None:
            raise self.line
        if method == "sendMessage":
            self.bot.said.append((payload["reply_parameters"]["message_id"], payload["text"]))
            return {"message_id": 9000 + len(self.bot.said)}
        i = int(payload["message_id"]) - 9001
        self.bot.said[i] = (self.bot.said[i][0], payload["text"])
        return {"message_id": payload["message_id"]}


class Leases(Redis):
    """…and SET XX, and DEL, as redis answers them."""

    def cmd(self, op, *a):
        keys = self.h.setdefault("__keys__", {})
        if op == "SET" and "XX" in a:
            if a[0] not in keys:
                return None
            keys[a[0]] = a[1]
            return "OK"
        if op == "DEL":
            return 1 if keys.pop(a[0], None) is not None else 0
        return super().cmd(op, *a)


class Stage(unittest.TestCase):
    def setUp(self):
        self.r = Redis()
        route.POLL_S = 0.0
        fresh()
        self.orig = quick.shared

    def tearDown(self):
        quick.shared = self.orig

    def run_with(self, model, text, door=None, **kw):
        quick.shared = lambda: model
        door = door or Door()
        ctx = Ctx(self.r, door, model.bot)
        e = record(self.r, 2651, text, **kw)
        take(self.r, e, ctx, line="TG: ED 18:31 UTC msg 2651 %s\ndesk: ./dgo telegram desk take 2651 DGO-…" % text)
        return door, ctx

    def test_the_reply_opens_with_the_models_words_and_the_answer_is_the_next_message(self):
        bot = Bot()
        model = Model(bot, ["ב", "ודק אם ה-Dell חי."])
        door, ctx = self.run_with(model, "@deepseek תבדוק אם ה-Dell חי")
        method, first = model.sent[0]
        # its first SENTENCE, whole — not its first letter (msg 2651's «אות ראשונה», which msg 3746 replaced: «always
        # start with a short sentence … then keep updating below it»; the letter alone stayed as «אני», «אבד», «פ»)
        self.assertEqual((method, first["text"]), ("sendMessage", route.RLM + "בודק אם ה-Dell חי."))
        (sid, told), = door.sent.items()                                     # the session does the work, always …
        self.assertIn("already saw your opening, as a message of its own: «בודק אם ה-Dell חי.»", told)
        # … and its answer is the NEXT message: the opening stays as it was sent (DGO-3115, the owner 12-09: «that first
        # message stays»). Until DGO-3115 this asserted ONE reply, the answer written into the opening (DGO-2758)
        self.assertEqual(bot.said, [(2651, route.RLM + "בודק אם ה-Dell חי."), (2651, route.RLM + "בוצע.")])
        self.assertEqual([m for m, _ in model.sent], ["sendMessage"], "the opening is never rewritten")
        (pick, system, asked), = model.asked
        self.assertEqual(pick, {"provider": "deepseek-official", "model": "deepseek-flash"})
        self.assertIn("@deepseek תבדוק אם ה-Dell חי", asked)                 # the message as the relay read it …
        self.assertNotIn("desk:", asked)                                     # … without the answerer's desk line
        self.assertIn("OPENING", system)
        self.assertIn("Hebrew", system)
        self.assertNotIn("file", system)                                     # msg 3130: nothing came, so no file
        rec = desk.load(self.r, GROUP, 2651)
        self.assertEqual(rec["state"], "dropped")
        self.assertIn("answered by the model he chose", rec["history"][-1]["note"])
        self.assertEqual(ctx.delivered, [])

    def test_his_reply_to_the_opening_continues_the_session_before_the_answer_ends(self):
        """msg 3138: his reply 3134 to the opening 3133 came 11 minutes before the answer ended — and found no session."""
        seen, orig = [], route.follow

        def follow(door, sid, *a, **k):
            seen.append(route.session_of(Ctx(self.r, Door(), Bot()), GROUP, 9001))   # 9001: the opening
            return orig(door, sid, *a, **k)
        route.follow = follow
        try:
            self.run_with(Model(Bot(), ["ב", "ודק."]), "@deepseek תבדוק")
        finally:
            route.follow = orig
        self.assertEqual([s and s[1] for s in seen], ["deepseek-official/deepseek-flash"])

    def test_a_reply_that_continues_its_session_opens_with_the_models_words_too(self):
        """msg 3746 for replies: 8 of his 16 routed messages of 2026-12-06/07 continued a session and none opened — their
        first words came 7 s to 24 min after he sent them (median 207 s), behind the session's turn."""
        bot = Bot()
        model = Model(bot, ["בודק אם ה-Dell חי."])
        door, ctx = self.run_with(model, "@deepseek תבדוק אם ה-Dell חי")
        mine, said = route.session_of(ctx, GROUP, 2651), len(bot.said)
        model.pieces = ["ממשיך לדיסק", " באותה בדיקה."]
        take(self.r, record(self.r, 2652, "ותבדוק גם את הדיסק", reply_to=2651), ctx,
             line="TG: ED 18:32 UTC msg 2652 ותבדוק גם את הדיסק\n↩ msg 2651 (ED, 18:31): «@deepseek תבדוק אם ה-Dell חי»")
        self.assertEqual(route.session_of(ctx, GROUP, 2652), mine, "the same session, as his rule says (msg 2994)")
        (msg, reply), (_, answer) = bot.said[said:]                          # the opening, then the work (DGO-3115)
        self.assertEqual(msg, 2652)
        self.assertEqual(reply, route.RLM + "ממשיך לדיסק באותה בדיקה.")
        self.assertNotIn("ממשיך לדיסק", answer, "never said twice")
        self.assertIn("already saw your opening, as a message of its own: «ממשיך לדיסק באותה בדיקה.»", door.sent[mine[0]])
        (pick, system, asked) = model.asked[-1]
        self.assertIn("↩ msg 2651", asked, "the opening reads what he replied to")
        self.assertEqual(route.session_of(ctx, GROUP, 9000 + said + 1), mine, "his reply to the opening continues it")
        self.assertEqual(route.session_of(ctx, GROUP, 9000 + said + 2), mine, "…and his reply to the answer")

    def test_a_reply_crowded_behind_its_sessions_turn_says_so_under_its_opening_and_its_reply_continues(self):
        """The second reader: a reply waiting behind the session's running turn already has its opening — his reply to
        that opening continues the same session (msg 2994), and when its time runs out the warning is the next message,
        below the opening, which stays as it was sent (DGO-3115: it was written into the opening's reply)."""
        bot = Bot()
        model = Model(bot, ["בודק אם ה-Dell חי."])
        door, ctx = self.run_with(model, "@deepseek תבדוק אם ה-Dell חי")
        mine, said = route.session_of(ctx, GROUP, 2651), len(bot.said)
        ahead = route.line_up(mine[0], 2650)               # the route before it, still working in that session
        self.addCleanup(route.leave, mine[0], ahead)
        was = route.WAIT_S
        route.WAIT_S = 0.2
        self.addCleanup(setattr, route, "WAIT_S", was)
        model.pieces = ["ממשיך לדיסק באותה בדיקה."]
        take(self.r, record(self.r, 2652, "ותבדוק גם את הדיסק", reply_to=2651), ctx)
        (msg, reply), (_, warning) = bot.said[said:]
        self.assertEqual(msg, 2652)
        self.assertEqual(reply, route.RLM + "ממשיך לדיסק באותה בדיקה.")
        self.assertIn("עוד עבד על ההודעה הקודמת", warning, "the warning, below its opening")
        self.assertNotIn("⚠️", warning)                                            # no emoji (the owner, 12-10)
        self.assertNotIn("ממשיך לדיסק", warning, "never said twice")
        self.assertEqual(route.session_of(ctx, GROUP, 9000 + said + 1), mine, "his reply to the opening continues it")

    def test_words_held_for_their_sentence_still_go_out_when_the_stream_breaks(self):
        class Broken(Model):
            def stream(self, pick, system, text):
                yield "אני בודק את"
                raise ConnectionResetError("the line dropped")
        bot = Bot()
        self.run_with(Broken(bot), "@deepseek תבדוק")
        self.assertTrue(bot.said and bot.said[0][1].startswith(route.RLM + "אני בודק את"), bot.said)

    def test_a_session_with_nothing_to_add_leaves_the_opening(self):
        bot = Bot()
        door = Door(events={"deepseek-official": answered(".")})
        self.run_with(Model(bot, ["היי! מה צריך?"]), "@deepseek היי", door=door)
        self.assertEqual(bot.said, [(2651, route.RLM + "היי! מה צריך?")])

    def test_a_model_that_refuses_or_says_nothing_is_the_route_as_it_was(self):
        for model in (Model(Bot(), fails=ConnectionError("HTTP 402 Insufficient Balance")), Model(Bot(), [])):
            fresh()
            self.r = Redis()
            door, _ = self.run_with(model, "@deepseek היי")
            (sid, told), = door.sent.items()
            self.assertNotIn("already saw your opening", told)
            self.assertEqual(model.bot.said, [(2651, route.RLM + "בוצע.")])

    def test_a_photo_opens_with_what_it_shows_on_a_model_that_sees_it(self):
        """DGO-2907: the opening is given the picture itself, never the command that saves it; whatever the opening does
        not see keeps to the session's one answer (msg 3479)."""
        class Seeing(Model):
            def stream(self, pick, system, text, image=None):
                self.saw = image
                return super().stream(pick, system, text)
        import relay_group
        seen = {"type": "image/jpeg", "data": "QUJD"}
        ctx = unittest.mock.Mock()
        pick = {"provider": "claude", "model": "claude-opus-5-6"}

        def ask(data, image=seen, pick=pick):
            model = Seeing(Bot(), ["הכפתור «אישור» חתוך."], can=("claude",))
            with unittest.mock.patch.object(quick, "picture", return_value=image) as got, \
                    unittest.mock.patch.object(route, "keep_said"), \
                    unittest.mock.patch.object(quick, "saturated", return_value=False):
                said = route.ask(ctx, {"chat_id": GROUP, "message_id": 2651, "sender": "ED", "text": "@claude מה זה?",
                                       "media": {"kind": "photo"}, **data}, model, "claude", pick,
                                 "↩ msg 2600 «המחירון»\nTG: ED @claude מה זה? " + relay_group.media_line(
                                     {"chat_id": GROUP, "message_id": 2651, "media": {"kind": "photo", "size": 9}}))
            return model, said, got
        model, said, _ = ask({})
        self.assertIn("הכפתור «אישור» חתוך.", said[0])
        (_, system, text), = model.asked
        self.assertEqual(model.saw, seen)
        self.assertIn("The picture he sent is in his message", system)
        self.assertIn("@claude מה זה?", text)
        self.assertIn("↩ msg 2600 «המחירון»", text, "what he replied to is still read")
        self.assertNotIn("telegram media", text)
        for data, image, pick_ in (({}, None, pick), ({"album": [1, 2]}, seen, pick),
                                   ({"media": {"kind": "document"}}, seen, pick),
                                   ({}, seen, {"provider": "deepseek-official", "model": "deepseek-flash"})):
            model, said, got = ask(data, image, pick_)
            self.assertEqual((model.asked, said), ([], ("", None, "")))

    def test_the_picture_is_fetched_once_and_waited_for_only_so_long(self):
        import relay_group
        calls = []

        def fetch(chat, msg, token=""):
            calls.append(token)
            if len(calls) == 1:
                return None                      # its file is kept a moment after the message is on the stream
            return b"ABC", "image/jpeg", "x.jpg"
        with unittest.mock.patch.object(relay_group, "fetch_picture", fetch), \
                unittest.mock.patch.dict(relay_group._RECENT, clear=True):
            for _ in range(2):
                self.assertEqual(quick.picture(1, 2, lambda: "T"), {"type": "image/jpeg", "data": "QUJD"})
            self.assertEqual(calls, ["T", "T"])
            with unittest.mock.patch.object(quick, "PICTURE_S", 0.05):
                self.assertIsNone(quick.picture(1, 3, lambda: time.sleep(1)), "a slow one never holds the answer")

    def test_a_file_gets_no_opening_at_all_and_a_provider_it_cannot_ask_neither(self):
        """The owner, msg 3479: «לראות איך שיהיה על הוואן פלט על התמונה והטקסט בלי שלב הקריאה. כמו בקלוד וגמיני» —
        a photo got a first message that only announced reading it. Now the file and his words are ONE answer, from
        the session that sees both."""
        bot = Bot()
        model = Model(bot, ["רואה שצירפת תמונה, בודק."])
        door, _ = self.run_with(model, "@deepseek תדווח באג", media={"kind": "photo"})
        self.assertEqual(model.asked, [])                                    # not asked: no reading stage
        self.assertEqual(len(door.sent), 1)                                  # the session sees it and does the work
        self.assertEqual(bot.said, [(2651, route.RLM + "בוצע.")])                  # one answer, and it is the answer
        fresh()
        self.r = Redis()
        model = Model(Bot(), ["שלום"])
        door, _ = self.run_with(model, "@ollama היי")
        self.assertEqual(model.asked, [])
        self.assertEqual(len(door.sent), 1)

    def test_an_opening_that_never_reached_telegram_goes_the_bots_own_way(self):
        bot = Bot()
        model = Model(bot, ["שלום."], line=quick.NotSent("the connection to api.telegram.org was closed"))
        self.run_with(model, "@deepseek היי")
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום."), (2651, route.RLM + "בוצע.")])   # the next message

    def test_an_opening_nothing_confirmed_is_never_sent_twice(self):
        bot = Bot()
        model = Model(bot, ["ש", "לום", "."], line=TimeoutError("timed out"))
        self.run_with(model, "@deepseek היי")
        self.assertEqual([m for m, _ in model.sent], ["sendMessage"])      # one try, never one per word
        self.assertEqual(bot.said, [(2651, route.RLM + "בוצע.")])           # the bot's own reply only for the answer

    def test_the_opening_is_sent_once_and_never_rewritten(self):
        # DGO-3115 (the owner, 12-09: «it used to give you the first sentence right away … and then that first message
        # stays … now the first message gets overwritten»). This test was «Telegram's flood limit quiets the edits» of
        # an opening rewritten every 1.5 s: there are no edits of it left to quiet
        now, bot = [100.0], Bot()
        model = Model(bot)
        first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651}, model, lambda: now[0])
        first.show("שלום לך. בודק")
        for more in ("שלום לך. בודק את הדוחות", "שלום לך. בודק את הדוחות של אתמול."):
            now[0] += 3
            first.show(more)
        first.show("שלום לך. בודק את הדוחות של אתמול.", final=True)
        self.assertEqual([m for m, _ in model.sent], ["sendMessage"], "sent once, never edited")
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום לך.")])
        self.assertEqual(first.said(), "שלום לך. בודק את הדוחות של אתמול.", "all it said: the answer's reply starts so")

    def test_a_word_alone_is_never_his_reply_a_sentence_is(self):
        # msg 3746: «always start with a short sentence … then keep updating below it» — the first token went out alone
        # («אני», «אבד», «פ») and stayed; measured on ten real openings, a whole sentence is 0.1–0.3 s behind it
        now, bot = [100.0], Bot()
        model = Model(bot)
        first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651}, model, lambda: now[0])
        for piece in ("אני", "אני בודק", "אני בודק עכשיו את"):
            first.show(piece)
            now[0] += 0.1
        self.assertEqual(model.sent, [], "no word, two, or three before a second has passed")
        first.show("אני בודק עכשיו את הדוחות. מחזיר")
        self.assertEqual(bot.said, [(2651, route.RLM + "אני בודק עכשיו את הדוחות.")], "its whole sentence, and only it")
        now[0] += 1.5
        first.show("אני בודק עכשיו את הדוחות. מחזיר תמונה.", final=True)
        # …and it stays: what follows it is the next message's (DGO-3115; until then «…then it grows» into it)
        self.assertEqual(bot.said, [(2651, route.RLM + "אני בודק עכשיו את הדוחות.")], "it stays as it was sent")

    def test_whole_sentences_two_words_at_least_or_three_words_after_a_second(self):
        self.assertEqual(route.opening_ready("היי! מה", 0.1), "", "«היי!» is one word")
        self.assertEqual(route.opening_ready("היי! מה צריך?", 0.1), "היי! מה צריך?")
        self.assertEqual(route.opening_ready("גרסה 3.5 עלתה", 0.1), "", "a number's point ends nothing")
        self.assertEqual(route.opening_ready("אני בודק עכשיו", 0.5), "")
        # whole words only: a stream's last word may still be being written, and the first message is never rewritten
        # to finish it (DGO-3115, the second reader: «אני בודק עכש» went out, and the next message said it again).
        # Until then this asserted «אני בודק עכשיו» with no word after it
        self.assertEqual(route.opening_ready("אני בודק עכשיו", route.OPEN_HOLD_S), "", "«עכשיו» may be «עכשיו…»")
        self.assertEqual(route.opening_ready("אני בודק עכשיו ", route.OPEN_HOLD_S), "אני בודק עכשיו")
        self.assertEqual(route.opening_ready("אני בודק עכשיו את הדו", route.OPEN_HOLD_S), "אני בודק עכשיו את")
        self.assertEqual(route.opening_ready("אני\nבודק", 0.0), "", "a line of one word")
        self.assertEqual(route.opening_ready("אני בודק\nעכשיו", 0.0), "אני בודק", "a line ends a sentence")

    def test_a_colon_ends_no_sentence_and_its_point_is_never_left_out(self):
        # msg 9425 (2026-12-29): «נראה שכן:» went out alone, what the model wrote after it was dropped (DGO-3514), and
        # the owner: «זה גם באג» (msg 9426)
        self.assertEqual(route.opening_ready("נראה שכן:", 0.1), "")
        self.assertEqual(route.opening_ready("נראה שכן: ההודעה", 5.0), "", "waited for, however long")
        self.assertEqual(route.opening_ready("נראה שכן: ההודעה נרשמה על השיחה", 5.0), "")
        self.assertEqual(route.opening_ready("נראה שכן:\n\nההודעה", 5.0), "", "nor does the line it ends")
        for listed in ("אני אבדוק שני דברים:\n- את הלוג\n- את הדיסק", "**מה אבדוק:**\nאת הלוג. ואת הדיסק"):
            self.assertEqual(route.opening_ready(listed, 5.0), "", "a list is never cut at its first line")
        self.assertEqual(route.opening_ready("נראה שכן: ההודעה נרשמה בטעות. בודק", 0.1), "נראה שכן: ההודעה נרשמה בטעות.")
        self.assertEqual(route.opening_ready("נפגש ב-10:30 במשרד. בודק", 0.1), "נפגש ב-10:30 במשרד.")
        now, bot = [100.0], Bot()
        model = Model(bot)
        first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 9424}, model, lambda: now[0])
        for piece in ("נראה", "נראה שכן:", "נראה שכן: ההודעה נרשמה"):
            first.show(piece)
            now[0] += 1.5
        self.assertEqual(model.sent, [], "never the colon alone")
        first.show("נראה שכן:", final=True)          # the model wrote nothing past it
        self.assertEqual(bot.said, [(9424, route.RLM + "נראה שכן.")])
        # a list comes whole, once the model has written it all; a stream that broke at the colon says nothing
        for text, how, said in (("שני דברים:\n- הלוג\n- הדיסק", "whole", ["שני דברים:\n- הלוג\n- הדיסק"]),
                                ("נראה שכן:", "broke", []), ("נראה שכן: ההודעה", "broke", ["נראה שכן: ההודעה"])):
            bot = Bot()
            first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 9424}, Model(bot), lambda: 100.0)
            first.show(text)
            self.assertEqual(bot.said, [])
            first.show(text, final=True) if how == "whole" else route.held_back(first, text)
            self.assertEqual(bot.said, [(9424, route.RLM + s) for s in said])

    def test_an_opening_that_ends_as_a_word_is_still_shown_whole(self):
        bot = Bot()
        model = Model(bot)
        first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651}, model, lambda: 100.0)
        first.show("בטח")
        self.assertEqual(model.sent, [])
        first.show("בטח", final=True)
        self.assertEqual(bot.said, [(2651, route.RLM + "בטח")], "the model's whole opening, once it has ended")

    def test_the_sessions_answer_is_a_message_below_the_opening(self):
        # a message of its own, below it (DGO-3115), never written into one (msg 3844) — and kept in the route's ledger
        bot = Bot()
        bot.said.append((2651, route.RLM + "בודק."))                         # 9001: his opening
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        words.lead, words.said = "בודק.", [(9001, "בודק.")]
        for kind, d in (("turn.start", {}), ("assistant", {"seq": 1, "text": "ה-Dell חי."}), ("turn.end", {})):
            words.event(kind, d)
        self.assertEqual(bot.said, [(2651, route.RLM + "בודק."), (2651, route.RLM + "ה-Dell חי.")])
        self.assertEqual(json.loads(self.r.h["__keys__"][route.ANS % (GROUP, 2651)]),
                         [[9001, "בודק."], [9002, "ה-Dell חי."]], "every reply below his message, kept")

    NARRATION = "אני בודק עכשיו את הקבצים של הלילה בתיקייה של הגיבוי, ואחר כך אשתמש בבדיקה של הדיסק כדי לראות"

    def test_a_step_that_turns_out_narration_is_never_sent(self):
        # msg 3636 / 12-09 ~18:00: «now I get 3 dots instead» — a step shown while it streamed and then followed by its
        # tool call was rewritten to «…» (761ad5937), then deleted (DGO-3115). Now a step is sent only once it is known
        # to be an answer: nothing to rewrite, nothing to take back (msg 3844)
        bot = Bot()
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        seen = []
        for kind, d in (("turn.start", {}), ("delta", {"kind": "text", "text": self.NARRATION}),
                        ("tool.call", {"seq": 2}), ("tool.result", {}),
                        ("assistant", {"seq": 3, "text": "ה-Dell חי."}), ("turn.end", {})):
            words.event(kind, d)
            seen.append(list(bot.said))
        self.assertEqual(seen[:5], [[]] * 5, "nothing while the steps are written, the narration never")
        self.assertEqual(bot.said, [(2651, route.RLM + "ה-Dell חי.")], "the answer, once its step is known as one")

    def test_the_claude_apps_narration_is_never_sent_either(self):
        # the Claude app tells a step's text, its end, the next step's start and only then the tool call, each with its
        # own number (bina-claude adapter parse): the same rule reads it — one path for every provider (msg 3844)
        bot = Bot()
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        for kind, d in (("turn.start", {"seq": 1}), ("user", {"seq": 2}), ("step.start", {"seq": 3}),
                        ("assistant", {"seq": 4, "text": self.NARRATION}), ("step.end", {"seq": 5}),
                        ("step.start", {"seq": 6}), ("tool.call", {"seq": 7}), ("step.end", {"seq": 8}),
                        ("tool.result", {"seq": 9}), ("step.start", {"seq": 10}),
                        ("reasoning", {"seq": 11, "text": "..."}), ("assistant", {"seq": 12, "text": "ה-Dell חי."}),
                        ("step.end", {"seq": 13})):
            words.event(kind, d)
        self.assertEqual(bot.said, [], "a step's end says nothing yet: its tool call may still come")
        self.assertTrue(words.event("turn.end", {"seq": 14}))
        self.assertEqual(bot.said, [(2651, route.RLM + "ה-Dell חי.")])

    def test_a_snapshot_is_shown_once_it_is_read_whole(self):
        # the live events open with what the session wrote already: a step and its tool call inside it are never posted
        # and taken back in the same moment
        bot = Bot()
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        self.assertFalse(words.event("snapshot", {"events": [
            {"type": "turn.start", "seq": 1}, {"type": "assistant", "seq": 2, "text": self.NARRATION},
            {"type": "tool.call", "seq": 2}, {"type": "tool.result", "seq": 3},
            {"type": "assistant", "seq": 4, "text": "ה-Dell חי."}]}))
        self.assertEqual(bot.said, [], "nothing posted, nothing taken back")
        self.assertTrue(words.event("turn.end", {"seq": 5}))
        self.assertEqual(bot.said, [(2651, route.RLM + "ה-Dell חי.")])

    def test_the_openings_rest_stays_and_the_answer_is_the_next_message(self):
        t = iter(range(100, 10000, 5))
        bot = Bot()
        bot.said.append((2651, route.RLM + "שלום."))                         # 9001: his opening's first sentence
        bot.said.append((2651, route.RLM + "בודק את הדוחות."))               # 9002: its rest (ask)
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651}, clock=lambda: next(t))
        words.lead, words.said = "שלום. בודק את הדוחות.", [(9001, "שלום."), (9002, "בודק את הדוחות.")]
        for kind, d in (("turn.start", {}), ("delta", {"kind": "text", "text": self.NARRATION}),
                        ("tool.call", {"seq": 2}), ("tool.result", {}),
                        ("assistant", {"seq": 3, "text": "שלום. בודק את הדוחות. ה-Dell חי."}), ("turn.end", {})):
            words.event(kind, d)
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום."), (2651, route.RLM + "בודק את הדוחות."),
                                    (2651, route.RLM + "ה-Dell חי.")], "the opening said again is never a message")

    def test_the_quick_opening_is_one_message_and_the_answer_is_the_next_message(self):
        # DGO-3514, msg 5034: the opening's remainder is NEVER a message of its own — what the model writes after the
        # first sentence is dropped (before this it was posted as a second message, cut at QUICK_MAX_TOKENS), and a
        # session with nothing to add («.») leaves the one opening as the answer
        bot = Bot()
        door = Door(events={"deepseek-official": answered(".")})
        seen = []
        orig = route.start

        def start(*a, **k):
            seen.append(list(bot.said))
            return orig(*a, **k)
        route.start = start
        self.addCleanup(setattr, route, "start", orig)
        self.run_with(Model(bot, ["שלום ED!", " מה צריך?"]), "@deepseek היי", door=door)
        self.assertEqual(seen, [[(2651, route.RLM + "שלום ED!")]], "before the session: one opening, nothing of its rest")
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום ED!")])
        rec = desk.load(self.r, GROUP, 2651)
        self.assertEqual(rec["state"], "dropped")
        self.assertEqual(rec.get("answers"), [9001])

    def test_a_route_that_breaks_says_so_below_and_rewrites_nothing_he_saw(self):
        # the second reader: run()'s error line was written into the answer's reply, over the opening's rest
        bot = Bot()
        orig = route.follow

        def broken(*a, **k):
            raise RuntimeError("the door's answer could not be read")
        route.follow = broken
        self.addCleanup(setattr, route, "follow", orig)
        self.run_with(Model(bot, ["שלום ED!", " מה צריך?"]), "@deepseek היי")
        self.assertEqual(bot.said[:1], [(2651, route.RLM + "שלום ED!")])
        self.assertEqual(len(bot.said), 2, "the error is a message of its own; the opening's rest is not")
        self.assertIn("תקלה בדלת הסוכנים", bot.said[1][1])

    def test_a_second_hello_below_a_greeting_is_never_said(self):
        # msg 3358 («השאלה השנייה מיותרת פה זה באג»): the opening greets; the session's own hello is dropped below it
        bot = Bot()
        door = Door(events={"deepseek-official": answered("היי! ה-Dell חי ועובד.")})
        self.run_with(Model(bot, ["שלום ED, מה צריך?"]), "@deepseek היי", door=door)
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום ED, מה צריך?"), (2651, route.RLM + "ה-Dell חי ועובד.")])

    def test_an_opening_cut_at_its_whole_words_is_never_said_twice(self):
        # the second reader: no sentence end within a second, and the fallback went out mid-word
        now, bot = [100.0], Bot()
        model = Model(bot)
        first = route.First(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651}, model, lambda: now[0])
        first.show("אני בודק")
        now[0] += route.OPEN_HOLD_S
        first.show("אני בודק עכשיו את הדו")
        first.show("אני בודק עכשיו את הדוחות של אתמול.", final=True)
        self.assertEqual(bot.said, [(2651, route.RLM + "אני בודק עכשיו את")])
        self.assertEqual(route.under(first.shown, first.said()), "הדוחות של אתמול.", "the next message goes on from it")

    def test_a_dot_is_never_a_message_of_its_own(self):
        # the second reader: «.» under an opening with no rest was posted as the answer's reply, then deleted by conclude
        bot = Bot()
        bot.said.append((2651, route.RLM + "שלום ED, מה צריך?"))
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        words.lead = words.head = "שלום ED, מה צריך?"
        for kind, d in (("turn.start", {}), ("assistant", {"seq": 1, "text": "."}), ("turn.end", {})):
            words.event(kind, d)
        self.assertEqual(bot.said, [(2651, route.RLM + "שלום ED, מה צריך?")])

    def test_a_step_never_shown_while_it_streamed_waits_for_its_next_event(self):
        # the second reader: a door that gives a step whole (no deltas) — a long narration is not posted, then deleted
        bot = Bot()
        words = route.Words(Ctx(self.r, Door(), bot), {"chat_id": GROUP, "message_id": 2651})
        for kind, d in (("turn.start", {}), ("assistant", {"seq": 2, "text": self.NARRATION})):
            words.event(kind, d)
        self.assertEqual(bot.said, [])
        words.event("tool.call", {"seq": 2})
        self.assertEqual(bot.said, [], "never posted, never taken back")

    def test_a_message_routed_again_never_writes_into_the_last_routes_reply(self):
        # the second reader: ANS lives 7 days; a request given back and routed again starts a reply of its own
        bot = Bot()
        bot.said.append((2651, route.RLM + "⚠️ לא סיים תוך 30 דקות"))     # 9001: the route before
        self.r.h.setdefault("__keys__", {})[route.ANS % (GROUP, 2651)] = "9001"
        self.run_with(Model(bot, ["בודק."]), "@deepseek תבדוק")
        self.assertEqual(bot.said, [(2651, route.RLM + "⚠️ לא סיים תוך 30 דקות"), (2651, route.RLM + "בודק."),
                                    (2651, route.RLM + "בוצע.")])

    def test_under_leaves_out_only_the_first_messages_words(self):
        self.assertEqual(route.under("שלום.", "שלום.\n\nבודק."), "בודק.")
        self.assertEqual(route.under("שלום.", "שלום."), "")
        self.assertEqual(route.under("שלום לך.", "שלום"), "", "only the start of it again: nothing new")
        self.assertEqual(route.under("שלום.", "בודק."), "בודק.", "not its words: all of it")
        self.assertEqual(route.under("", "  בודק. "), "בודק.")


class Early(unittest.TestCase):
    """The opening asked the moment the bot's reader hears the message (route.ask_early), shown by the route's ask()."""

    def setUp(self):
        self.r = Redis()
        route.POLL_S = 0.0
        fresh()
        self.orig = quick.shared
        route._EARLY.clear()
        route._TAKEN.clear()

    def tearDown(self):
        quick.shared = self.orig
        route._EARLY.clear()
        route._TAKEN.clear()

    def test_the_opening_asked_by_the_reader_is_the_one_shown(self):
        bot = Bot()
        model = Model(bot, ["ב", "ודק."])
        quick.shared = lambda: model
        door = Door()
        e = record(self.r, 2760, "@deepseek תבדוק אם ה-Dell חי")
        self.assertIsNotNone(route.ask_early(e["data"], "deepseek", "תבדוק אם ה-Dell חי", door))
        take(self.r, e, Ctx(self.r, door, bot), line="TG: ED 15:18 UTC msg 2760 @deepseek תבדוק אם ה-Dell חי")
        (pick, system, asked), = model.asked                                 # asked once: by the reader, not again
        self.assertIn("@deepseek תבדוק אם ה-Dell חי", asked)
        self.assertIn("OPENING", system)
        self.assertNotIn("file", system)                                     # asked by the reader: no file either
        self.assertEqual(bot.said, [(2760, route.RLM + "בודק."), (2760, route.RLM + "בוצע.")])   # DGO-3115: next
        self.assertEqual(route._EARLY, {})                                   # taken once, then gone

    def test_a_reply_a_model_it_cannot_ask_and_a_file_are_not_asked_ahead(self):
        model = Model(Bot(), ["שלום"])
        quick.shared = lambda: model
        door = Door()
        e = record(self.r, 2761, "@deepseek מה זה?", reply_to=2700)                # its quote is the route's to read
        self.assertIsNone(route.ask_early(e["data"], "deepseek", "מה זה?", door))
        e = record(self.r, 2762, "@ollama היי")
        self.assertIsNone(route.ask_early(e["data"], "ollama", "היי", door))
        self.assertEqual(model.asked, [])
        e = record(self.r, 2764, "@deepseek", media={"kind": "photo"})              # msg 3479: never a reading stage
        self.assertIsNone(route.ask_early(e["data"], "deepseek", "", door))
        e = record(self.r, 2765, "@deepseek תבדוק", media={"kind": "photo"})        # words do not change it
        self.assertIsNone(route.ask_early(e["data"], "deepseek", "תבדוק", door))
        self.assertEqual(model.asked, [])

    def test_a_saturated_machine_asks_for_no_opening_and_the_session_opens_itself(self):
        bot, door = Bot(), Door()
        model = Model(bot, ["בודק."])
        quick.shared = lambda: model
        with unittest.mock.patch.object(quick, "saturated", return_value=True):
            e = record(self.r, 2770, "@deepseek תבדוק")
            self.assertIsNone(route.ask_early(e["data"], "deepseek", "תבדוק", door))
            take(self.r, e, Ctx(self.r, door, bot), line="TG: ED 15:18 UTC msg 2770 @deepseek תבדוק")
        self.assertEqual(model.asked, [])
        self.assertEqual(len(door.sent), 1)                                  # the session does the work, at once
        self.assertEqual(bot.said, [(2770, route.RLM + "בוצע.")])

    def test_an_opening_the_reader_asked_before_the_load_rose_is_still_the_one_shown(self):
        bot, door = Bot(), Door()
        model = Model(bot, ["בודק."])
        quick.shared = lambda: model
        e = record(self.r, 2771, "@deepseek תבדוק")
        self.assertIsNotNone(route.ask_early(e["data"], "deepseek", "תבדוק", door))
        with unittest.mock.patch.object(quick, "saturated", return_value=True):
            take(self.r, e, Ctx(self.r, door, bot), line="TG: ED 15:18 UTC msg 2771 @deepseek תבדוק")
        self.assertEqual(len(model.asked), 1)
        self.assertEqual(bot.said, [(2771, route.RLM + "בודק."), (2771, route.RLM + "בוצע.")])

    def test_saturated_is_the_load_of_each_core_past_the_limit(self):
        with unittest.mock.patch.object(quick.os, "cpu_count", return_value=6), \
                unittest.mock.patch.object(quick.os, "getloadavg", return_value=(95.0, 0, 0)):
            for limit, want in ((15, True), (16, False), (0, False)):
                with unittest.mock.patch.object(quick, "MAX_LOAD", limit):
                    self.assertEqual(quick.saturated(), want, limit)

    def test_an_opening_asked_for_another_model_is_never_taken(self):
        quick.shared = lambda: Model(Bot(), ["שלום"])
        e = record(self.r, 2763, "@deepseek היי")
        route.ask_early(e["data"], "deepseek", "היי", Door())
        self.assertIsNone(route.take_early(e["data"], {"provider": "deepseek-official", "model": "deepseek-v4-pro"}))

    def test_a_refusal_comes_to_the_route_as_its_own_would(self):
        model = Model(Bot(), fails=ConnectionError("HTTP 402 Insufficient Balance"))
        early = route.Early(model, PICK, "s", "היי")
        with self.assertRaisesRegex(ConnectionError, "402"):
            list(early.stream(PICK, "s", "היי"))

    def acker(self, bot, start):
        return route.Acker(bot, Door(), lambda: self.r, lambda d: True, lambda m: ("message.new", "t", dict(m)),
                           start=start)

    def test_the_reader_shows_the_opening_before_the_relays_record(self):
        import time as _t
        self.r = Leases()
        bot = Bot()
        model = Model(bot, ["ב", "ודק."])
        quick.shared = lambda: model
        e = record(self.r, 2770, "@deepseek תבדוק אם ה-Dell חי")
        seen = []

        def start(ev):                   # the relay's record, lease and route (route_now), slower than the model
            end = _t.time() + 3
            while not bot.said and _t.time() < end:
                _t.sleep(0.01)
            seen.extend(bot.said)
            take(self.r, e, Ctx(self.r, Door(), bot), line="TG: ED 15:18 UTC msg 2770 @deepseek תבדוק אם ה-Dell חי")
            return True
        self.assertTrue(self.acker(bot, start).ack(e["data"]))
        self.assertEqual(seen, [(2770, route.RLM + "בודק.")])               # shown before the relay's record ended
        self.assertEqual(bot.said, [(2770, route.RLM + "בודק."), (2770, route.RLM + "בוצע.")])  # … and the session's
        # answer below it, once (DGO-3115: until then written into it)
        self.assertEqual(len(model.asked), 1)
        self.assertTrue(self.r.cmd("GET", route.LEASE % (GROUP, 2770)))            # its route, once
        self.assertTrue(self.r.cmd("GET", route.OPENED_KEY % (GROUP, 2770)))

    def test_a_message_the_reader_did_not_route_is_the_loops_and_continues_its_opening(self):
        import time as _t
        self.r = Leases()
        bot = Bot()
        model = Model(bot, ["ב", "ודק."])
        quick.shared = lambda: model
        e = record(self.r, 2771, "@deepseek תבדוק אם ה-Dell חי")
        self.assertFalse(self.acker(bot, lambda ev: False).ack(e["data"]))  # route_now did not start it
        self.assertIsNone(self.r.cmd("GET", route.LEASE % (GROUP, 2771)))   # the route's lease is free for the loop
        end = _t.time() + 3
        while not bot.said and _t.time() < end:
            _t.sleep(0.01)
        take(self.r, e, Ctx(self.r, Door(), bot), line="TG: ED 15:18 UTC msg 2771 @deepseek תבדוק אם ה-Dell חי")
        self.assertEqual(bot.said, [(2771, route.RLM + "בודק."), (2771, route.RLM + "בוצע.")])  # the loop's route
        # went on below that opening (DGO-3115: until then in it)
        self.assertEqual(len(model.asked), 1)

    def test_an_opening_is_shown_once_and_its_echo_never_stops_the_route(self):
        import time as _t
        self.r = Leases()
        bot = Bot()
        model = Model(bot, ["שלום."])
        quick.shared = lambda: model
        e = record(self.r, 2772, "@deepseek היי")
        acker = self.acker(bot, lambda ev: False)
        acker.ack(e["data"])
        acker.ack(e["data"])                                                 # the same batch handed over again
        end = _t.time() + 3
        while not bot.said and _t.time() < end:
            _t.sleep(0.01)
        _t.sleep(0.1)
        self.assertEqual((len(model.asked), len(bot.said)), (1, 1))
        desk.add_answer(self.r, GROUP, 2772, 9001)                           # the opening's echo, counted as an answer
        self.assertTrue(route.lease(self.r, e["data"]))                      # … is not an answer that stops its route
        e2 = record(self.r, 2773, "@deepseek היי")
        desk.add_answer(self.r, GROUP, 2773, 9002)
        self.assertFalse(route.lease(self.r, e2["data"]))                    # one answered without an opening still does

    def test_an_opening_its_route_took_first_is_never_opened_by_the_reader(self):
        model = Model(Bot(), ["שלום."])
        quick.shared = lambda: model
        e = record(self.r, 2774, "@deepseek היי")
        early = route.ask_early(e["data"], "deepseek", "היי", Door())
        self.assertIs(route.take_early(e["data"], early.pick), early)       # the loop's route was faster
        self.assertFalse(route.open_early(early, object(), e["data"]))       # … so the reader shows nothing
        self.assertIsNone(route.ask_early(e["data"], "deepseek", "היי", Door()))   # and asks the model no more
        e2 = record(self.r, 2775, "@deepseek היי")
        self.assertIsNone(route.take_early(e2["data"], early.pick))         # a route that found none …
        self.assertIsNone(route.ask_early(e2["data"], "deepseek", "היי", Door()))  # … is never followed by one
        self.assertEqual(len(model.asked), 1)

    def test_a_slow_catalog_never_holds_the_reader(self):
        import time as _t

        def door(method, path, body=None):
            _t.sleep(0.5)
            return {}
        quick.shared = lambda: None                                          # never the real vault or a real host
        acker = route.Acker(Bot(), door, lambda: self.r, lambda d: True, lambda m: None)
        began = _t.time()
        acker.warm_soon()
        self.assertLess(_t.time() - began, 0.2)
        acker.warming.join(5)
        fresh()


class Response(io.BytesIO):
    """An http.client response as the model streams it."""

    def __init__(self, body: bytes, status=200, will_close=False):
        super().__init__(body)
        self.status, self.will_close = status, will_close

    def isclosed(self):
        return self.tell() == len(self.getvalue())


class Sock:
    def __init__(self):
        self.timeouts = []

    def settimeout(self, t):
        self.timeouts.append(t)


class Conn:
    def __init__(self, resp=None, stale=False, stale_answer=False):
        self.resp, self.stale, self.stale_answer, self.closed, self.requests = resp, stale, stale_answer, False, []
        self.sock = Sock()

    def request(self, method, path, body=None, headers=None):
        if self.stale:
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        self.requests.append((method, path, body, headers))

    def getresponse(self):
        if self.stale_answer:
            raise http.client.RemoteDisconnected("Remote end closed connection without response")
        return self.resp

    def connect(self):
        pass

    def close(self):
        self.closed = True


def sse(*events):
    return b"".join(b"event: %s\ndata: %s\n\n" % (k.encode(), v.encode()) for k, v in events)


#: the agent door's opening (azaria adapter opening.mjs): its words as `delta` events, then `end`
STREAM = sse(("delta", '{"text":"של"}'), ("delta", '{"text":"ום"}'), ("end", '{}'))
PICK = {"provider": "deepseek-official", "model": "deepseek-flash"}
DOOR_URL = "http://azaria:3081"


class Line(unittest.TestCase):
    """The relay's line to the agent door's opening (DGO-3143: never to a provider itself) and to Telegram."""

    def quick(self, conns, clock=lambda: 0.0, opens=("deepseek-official",)):
        forgot = []
        made = iter(conns)

        def pool(host):
            return quick.Pool(host, connect=lambda: next(made), clock=lambda: 0.0)
        q = quick.Quick(door=(DOOR_URL, lambda: "t", lambda: forgot.append(1)), pool=pool, clock=clock)
        q.opens = set(opens)
        return q, forgot

    def test_the_words_as_they_come_and_the_line_kept_for_the_next(self):
        conn = Conn(Response(STREAM))
        q, _ = self.quick([conn])
        self.assertEqual(list(q.stream(PICK, "s", "היי")), ["של", "ום"])
        method, path, body, headers = conn.requests[0]
        self.assertEqual((method, path), ("POST", "/v1/opening"))           # the door's, never a provider's
        self.assertEqual(json.loads(body), {"provider": "deepseek-official", "model": "deepseek-flash", "system": "s",
                                            "text": "היי", "max_tokens": 160})   # an opening, not the answer
        self.assertEqual(headers["authorization"], "Bearer t")             # the door's token: no key of a provider
        self.assertFalse(conn.closed)
        self.assertEqual(conn.sock.timeouts, [quick.READ_S, quick.FIRST_S])  # patient once it writes; kept as it was
        conn.resp = Response(STREAM)
        self.assertEqual(list(q.stream(PICK, "s", "היי")), ["של", "ום"])    # the same open connection

    def test_the_relay_holds_no_key_and_names_no_provider(self):
        # msg 3844: «שעזריה בקבוצה מדבר רק עם עזריה ולא עם הספק» — the door's two hosts are the line's only ones
        q, _ = self.quick([])
        self.assertEqual(sorted(q.pools), sorted(["azaria:3081", quick.TELEGRAM]))
        for gone in ("PROVIDERS", "lease_key", "KEY_S"):
            self.assertFalse(hasattr(quick, gone), gone)
        self.assertFalse(hasattr(q, "key") or hasattr(q, "keys"))
        import test_no_edit                              # its reader of code lines: the docstring tells the history
        code = [line for _, line in test_no_edit.code_lines(quick.__file__)]
        self.assertEqual([x for x in code if "deepseek.com" in x or "broker/lease" in x], [])

    def test_what_it_can_open_is_what_the_door_said(self):
        lst = Conn(Response(b'{"providers":["deepseek-official"],"balances":["deepseek-official"]}'))
        q, _ = self.quick([lst], opens=())
        q.opens = None
        self.assertFalse(q.can("deepseek-official"), "never read: nothing is asked on the way to the first words")
        q.warm()
        self.assertEqual(lst.requests[0][:2], ("GET", "/v1/opening"))
        self.assertEqual((q.can("deepseek-official"), q.can("claude"), q.can_balance("deepseek-official")),
                         (True, False, True))

    def test_a_provider_the_door_has_no_opening_for_leaves_the_list(self):
        conn = Conn(Response(b'{"error":"claude has no opening here","code":"no-opening"}', status=404))
        q, _ = self.quick([conn], opens=("claude",))
        with self.assertRaises(ConnectionError):
            list(q.stream({"provider": "claude", "model": "claude-sonnet-5-5"}, "s", "היי"))
        self.assertFalse(q.can("claude"))

    def test_a_refusal_is_raised_and_its_line_closed(self):
        conn = Conn(Response(json.dumps({"error": "deepseek-official: HTTP 401 Authentication Fails, Your api key: *** "
                                                  "is invalid", "code": "provider", "status": 401}).encode(), status=502))
        q, forgot = self.quick([conn])
        with self.assertRaisesRegex(ConnectionError, "HTTP 401 "):
            list(q.stream(PICK, "s", "היי"))
        self.assertTrue(conn.closed)
        self.assertEqual(forgot, [], "the provider's 401 is the door's key to lease afresh, not the relay's token")

    def test_a_door_that_refuses_its_token_renews_it(self):
        conn = Conn(Response(b'{"error":"missing or wrong Bearer token","code":"auth"}', status=401))
        q, forgot = self.quick([conn])
        with self.assertRaises(ConnectionError):
            list(q.stream(PICK, "s", "היי"))
        self.assertEqual(forgot, [1])

    def test_no_word_while_it_only_pings_gives_up(self):
        t = [0.0]

        def clock():
            t[0] += 1.0
            return t[0]
        pings = b": keep-alive\n\n" * 3 + b'event: ping\ndata: {"type":"ping"}\n\n' * 20
        conn = Conn(Response(pings))
        q, _ = self.quick([conn], clock=clock)
        with self.assertRaisesRegex(TimeoutError, "no word"):
            list(q.stream(PICK, "s", "היי"))
        self.assertTrue(conn.closed)

    def test_a_line_the_host_closed_is_replaced_once(self):
        stale, good = Conn(stale=True), Conn(Response(STREAM))
        q, _ = self.quick([stale, good])
        self.assertEqual("".join(q.stream(PICK, "s", "היי")), "שלום")
        self.assertTrue(stale.closed)

    def test_a_message_to_telegram_is_never_sent_twice(self):
        stale = Conn(stale_answer=True)
        q, _ = self.quick([stale, Conn(Response(b'{"ok":true,"result":{"message_id":1}}'))])
        with self.assertRaises(http.client.RemoteDisconnected):
            q.telegram("t", "sendMessage", {"chat_id": 1, "text": "x"})
        self.assertEqual(len(stale.requests), 1)
        self.assertTrue(stale.closed)

    def test_telegrams_answer_on_the_open_line(self):
        conn = Conn(Response(b'{"ok":true,"result":{"message_id":77}}'))
        q, _ = self.quick([conn])
        self.assertEqual(q.telegram("t", "sendMessage", {"chat_id": 1, "text": "x"}), {"message_id": 77})
        self.assertFalse(conn.closed)
        conn2 = Conn(Response(json.dumps({"ok": False, "description": "Too Many Requests: retry after 4",
                                          "parameters": {"retry_after": 4}}).encode(), status=429))
        q2, _ = self.quick([conn2])
        with self.assertRaises(quick.TelegramRefused) as got:
            q2.telegram("t", "editMessageText", {})
        self.assertEqual((got.exception.status, got.exception.retry_after), (429, 4.0))

    def test_another_bot_api_is_never_this_line(self):
        os.environ["TELEGRAM_BOT_API"] = "http://bot-api:8081"
        try:
            q, _ = self.quick([])
            with self.assertRaises(quick.NotSent):
                q.telegram("t", "sendMessage", {})
        finally:
            del os.environ["TELEGRAM_BOT_API"]

    def test_a_line_left_idle_is_replaced_before_it_is_used(self):
        now = [0.0]
        old, new = Conn(), Conn()
        made = iter([old, new])
        pool = quick.Pool("h", connect=lambda: next(made), clock=lambda: now[0])
        pool.warm()
        now[0] = quick.IDLE_S + 1
        self.assertIs(pool.take(), new)
        self.assertTrue(old.closed)

    def test_a_host_not_reached_ahead_is_said_once_per_change(self):
        # 2026-12-08/09: the office had no outside DNS for 32 hours, and every quiet moment said it again — 7,700 lines a
        # host, the relay's own lines lost among them
        down = {"v": True}

        def connect():
            if down["v"]:
                raise OSError("[Errno -3] Try again")
            return Conn(Response(b'{"providers":[]}'))
        q = quick.Quick(door=(DOOR_URL, lambda: "t", lambda: None),
                        pool=lambda h: quick.Pool(h, connect=connect, clock=lambda: 0.0), clock=lambda: 0.0)
        said = []
        with unittest.mock.patch.object(quick, "log", said.append):
            for _ in range(50):
                q.warm()
            down["v"] = False
            q.warm()
            q.warm()
        hosts = len(q.pools)
        self.assertEqual(len([x for x in said if "was not reached ahead" in x]), hosts, "once a host, not 50 times")
        self.assertEqual(len([x for x in said if "is reached again" in x]), hosts, "and its return, once")

    def test_the_door_line_is_never_kept_past_its_servers_own_idle(self):
        # Node closes a kept-alive connection idle 5 s: a line kept longer would be a broken one on the way to the words
        self.assertLess(quick.DOOR_IDLE_S, 5)
        q = quick.Quick(door=(DOOR_URL, lambda: "t", lambda: None))
        self.assertEqual((q.pools["azaria:3081"].idle, q.pools[quick.TELEGRAM].idle), (quick.DOOR_IDLE_S, quick.IDLE_S))

    def test_no_door_no_quick_stage(self):
        old = os.environ.pop("AGENT_URL", None)
        try:
            self.assertIsNone(quick.shared())
        finally:
            if old is not None:
                os.environ["AGENT_URL"] = old


if __name__ == "__main__":
    unittest.main()
