#!/usr/bin/env python3
"""A restart of the relay loses no «@<model>» answer (route.FLIGHT, DGO-2805):
    python3 apps/azaria-group/relay/test_flight.py
The group's own cases of 2026-12-02/03: six of his 33 «@ds» messages kept only the model's first word («אני», «אבד»)
because the relay restarted while their sessions worked — msg 2917's session wrote its whole answer nineteen minutes
after the restart, and nothing posted it; and 29 answers were remembered by the group as their opening alone, because
the answer is written into that reply by an edit nobody hears."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import desk          # noqa: E402
import route         # noqa: E402
from test_desk import GROUP                                        # noqa: E402
from test_route import Bot, Ctx, Door, Redis, answered, fresh, record, take   # noqa: E402

DS = {"provider": "deepseek-official", "model": "deepseek-flash"}
DEFAULT_DS = {"default": dict(DS), "routableProviders": ["deepseek-official"],
              "groups": [{"id": "deepseek-official", "name": "DeepSeek", "models": [{"id": "deepseek-flash"}]}]}


def in_line(target, args, name):
    target(*args)


def flying(r):
    return {k: json.loads(v) for k, v in (r.h.get(route.FLIGHT) or {}).items()}


class Left(unittest.TestCase):
    """What a run that stopped mid-route leaves behind, built by hand: the request on the desk, the model's opening as
    his reply (9001, «אבד», remembered as the group heard it), its session at the door, and the route in flight."""

    def setUp(self):
        fresh()
        self.r, self.bot = Redis(), Bot()
        self.door = Door(catalog=DEFAULT_DS, events={"deepseek-official": answered(
            "בודק…", "התשובות שהגיעו: 2914, 2915 ו-2916 נענו. מצאתי למה שום דבר לא נסגר, ותיקנתי.")})
        self.ctx = Ctx(self.r, self.door, self.bot)
        self.e = record(self.r, 2917, "@ds למה הוא לא עונה לי")
        self.data = self.e["data"]
        self.first = self.bot.reply(GROUP, 2917, "אבד")                          # 9001
        self.r.h.setdefault("__keys__", {})[route.ACK % (GROUP, 2917)] = str(self.first)
        desk.remember(self.r, {"chat_id": GROUP, "message_id": self.first, "sender": "Azaria", "text": "אבד"},
                      "2026-12-03T10:13:32Z")
        self.sid = self.door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        self.door("POST", "/v1/sessions/%s/messages" % self.sid, {"text": "…"})
        self.t = 1000.0                          # a clock that moves: a second at every look, so a deadline is real

    def clock(self):
        self.t += 1.0
        return self.t

    def keep(self, until=5000.0, lead="אבד", first_id="same"):
        first_id = self.first if first_id == "same" else first_id
        route.flight_keep(self.ctx, self.data, "ds", DS, self.sid, until, lead, first_id,
                          head=lead if first_id else "")        # the opening was its first message, whole (DGO-3115)

    def adopt(self):
        return route.adopt(self.ctx, clock=self.clock, pause=lambda s: None, spawn=in_line)

    def test_the_next_run_writes_the_answer_below_the_opening_that_stays(self):
        # DGO-3115 (the owner, 12-09: «that first message stays … now the first message gets overwritten»): this test
        # asserted the answer written INTO the opening's reply (DGO-2758); his spec reverses it
        self.keep()
        self.assertEqual(self.adopt(), [2917])
        self.assertEqual(self.bot.said[0], (2917, "אבד"), "his opening stays as it was sent")
        self.assertEqual(len(self.bot.said), 2, "the answer is the next message")
        self.assertIn("מצאתי למה שום דבר לא נסגר", self.bot.said[1][1])
        self.assertFalse(self.bot.said[1][1].lstrip("‏").startswith("אבד"), "the opening is never said twice")
        self.assertNotIn("בודק", self.bot.said[1][1], "a step's narration is never the answer")
        self.assertEqual(flying(self.r), {}, "landed: no later run takes it up")
        self.assertEqual(desk.load(self.r, GROUP, 2917)["state"], "dropped")
        self.assertEqual(self.adopt(), [], "…and a second start finds nothing")

    def test_a_new_session_that_never_opened_is_said_after_a_restart_too(self):
        """The second reader of msg 4052 (DGO-3143): a route left in flight on a promise whose start the Claude app's
        line gave up was «not taken up again» at every restart, until its hours ran out. Since msg 4613 (DGO-2753) it is
        said in one line and ends there: no other model takes it."""
        self.keep()
        broke = route.Unstarted("the Claude app did not start pending-x (left-in-composer, it may have been typed)")
        with unittest.mock.patch.object(route, "follow", side_effect=broke):
            self.assertEqual(self.adopt(), [2917])
        self.assertEqual(self.ctx.delivered, [], "never the answerer's (msg 4613)")
        self.assertIn(route.NO_SWITCH.strip(), self.bot.said[-1][1])
        self.assertEqual(flying(self.r), {}, "never left in flight for the next run")
        self.assertIsNone(route.session_of(self.ctx, GROUP, self.first), "a reply to its opening is no promise's")

    def test_the_groups_memory_keeps_the_opening_as_it_was_sent(self):
        self.keep()
        self.adopt()
        kept = desk.recall(self.r, GROUP, self.first)
        self.assertEqual(kept["text"], "אבד", "nothing rewrote it")
        self.assertEqual((kept["sender"], kept["at"]), ("Azaria", "2026-12-03T10:13:32Z"), "under its first time")

    def test_an_answer_the_run_before_began_is_the_next_message_never_written_into_it(self):
        # a reply begun before the restart, kept as one number (ANS before DGO-3143): it stays as it was sent, and in the
        # group's memory too; the answer is the next message, without the words that reply already said (msg 3844)
        self.keep()
        begun = self.bot.reply(GROUP, 2917, route.RLM + "התשובות שהגיעו: 2914")      # 9002
        self.r.h["__keys__"][route.ANS % (GROUP, 2917)] = str(begun)
        desk.remember(self.r, {"chat_id": GROUP, "message_id": begun, "sender": "Azaria", "text": "התשובות שהגיעו"},
                      "2026-12-03T10:13:40Z")
        self.adopt()
        self.assertEqual(len(self.bot.said), 3, "his opening, the reply he already has, and the answer")
        self.assertEqual(self.bot.said[:2], [(2917, "אבד"), (2917, route.RLM + "התשובות שהגיעו: 2914")])
        self.assertIn("מצאתי למה שום דבר לא נסגר", self.bot.said[2][1])
        kept = desk.recall(self.r, GROUP, begun)
        self.assertEqual((kept["text"], kept["at"]), ("התשובות שהגיעו", "2026-12-03T10:13:40Z"), "nothing rewrote it")

    def test_a_route_kept_before_the_change_keeps_its_opening_and_the_answer_follows(self):
        # in flight across the deploy, kept with no `head`: its answer was being written into its opening's reply —
        # that reply stays as it was sent, and the answer is the next message (msg 3844)
        self.keep()
        key = "%s:2917" % GROUP
        item = json.loads(self.r.h[route.FLIGHT][key])
        del item["head"]
        self.r.h[route.FLIGHT][key] = json.dumps(item, ensure_ascii=False)
        self.adopt()
        self.assertEqual(len(self.bot.said), 2)
        self.assertEqual(self.bot.said[0], (2917, "אבד"))
        self.assertIn("מצאתי למה שום דבר לא נסגר", self.bot.said[1][1])

    def test_a_session_still_in_its_turn_is_followed_to_the_end(self):
        self.keep()
        polls = {"n": 0}
        door = self.door

        def slow(method, path, body=None):
            if method == "GET" and path == "/v1/sessions/%s" % self.sid:
                polls["n"] += 1
                if polls["n"] <= 3:
                    return {"id": self.sid, "running": True}
            if method == "GET" and "/messages" in path and polls["n"] <= 3:
                # still in its turn: the log has no end yet (a turn whose end is the last event is finished,
                # whatever `running` says — route.follow, 01bdb9e)
                return {"events": [{"type": "turn.start", "turn": 1}, {"type": "assistant", "text": "עוד עובד…"}]}
            return door(method, path, body)
        self.ctx.door = slow
        self.adopt()
        self.assertEqual(polls["n"], 4)
        self.assertIn("מצאתי למה", self.bot.said[-1][1])       # below the opening (said[0]), which stays: DGO-3115

    def test_one_whose_time_ran_out_while_no_relay_was_up_is_still_asked(self):
        self.keep(until=10.0)                                   # long before this run's clock
        self.adopt()
        self.assertIn("מצאתי למה", self.bot.said[-1][1], "its turn ended while nobody watched: the answer, not «late»")
        self.assertEqual(self.door.cancelled, [])

    def test_a_reply_that_did_not_go_out_stays_in_flight_for_the_next_run(self):
        self.keep()
        self.bot.down = True
        self.adopt()
        self.assertEqual(list(flying(self.r)), ["%s:2917" % GROUP])
        self.assertEqual(desk.load(self.r, GROUP, 2917)["state"], "received")
        self.bot.down = False
        self.adopt()
        self.assertIn("מצאתי למה", self.bot.said[-1][1])
        self.assertEqual(flying(self.r), {})

    def test_a_door_that_does_not_answer_now_is_asked_again(self):
        self.keep()
        calls = {"n": 0}
        door = self.door

        def refusing(method, path, body=None):
            calls["n"] += 1
            if calls["n"] <= 2:                # the vault's first minutes after a restart: 403, no token
                raise ConnectionError("the vault did not give azaria's token (HTTP 403)")
            return door(method, path, body)
        self.ctx.door = refusing
        self.adopt()
        self.assertIn("מצאתי למה", self.bot.said[-1][1])

    def test_a_door_that_never_answers_leaves_it_in_flight_and_says_nothing_untrue(self):
        # the second reader's case: its own time long over, and the vault refuses the door's token for the whole of
        # this run's patience — «it did not finish — I stopped it» would be untrue, and would lose the real answer
        self.keep(until=10.0)

        def never(method, path, body=None):
            raise ConnectionError("the vault did not give azaria's token (HTTP 403)")
        self.ctx.door = never
        self.adopt()
        self.assertEqual(self.bot.said[0][1].lstrip("‏"), "אבד", "his reply is as it was")
        self.assertEqual(list(flying(self.r)), ["%s:2917" % GROUP], "still in flight: the next run asks again")
        self.assertEqual(desk.load(self.r, GROUP, 2917)["state"], "received")
        self.assertGreater(self.t, 1000.0 + route.RESUME_S, "…after the whole of its patience")

    def test_a_session_that_is_seen_still_working_past_its_time_is_stopped_and_said(self):
        self.keep(until=10.0)
        door = self.door

        def working(method, path, body=None):
            if method == "GET" and path == "/v1/sessions/%s" % self.sid:
                return {"id": self.sid, "running": True}
            if method == "GET" and "/messages" in path:         # a turn still going: its log has no end
                return {"events": [{"type": "turn.start", "turn": 1}, {"type": "assistant", "text": "עוד עובד…"}]}
            return door(method, path, body)
        self.ctx.door = working
        self.adopt()
        self.assertIn("לא סיים תוך", self.bot.said[-1][1])
        self.assertEqual(self.door.cancelled, [self.sid])
        self.assertEqual(flying(self.r), {})

    def test_what_is_in_flight_is_never_taken_as_nothing_from_a_redis_that_does_not_answer(self):
        self.keep()

        def down():
            raise ConnectionError("redis refused: LOADING Redis is loading the dataset in memory")
        ctx = Ctx(self.r, self.door, self.bot)
        ctx.redis_fn = down
        self.assertIsNone(route.adopt(ctx, clock=self.clock, pause=lambda s: None, spawn=in_line))
        self.assertEqual(self.adopt(), [2917], "asked again, it is taken up")

    def test_an_entry_nobody_can_follow_is_skipped(self):
        self.r.cmd("HSET", route.FLIGHT, "%s:1" % GROUP, "{broken")
        self.r.cmd("HSET", route.FLIGHT, "%s:2" % GROUP, json.dumps({"msg": 2, "provider": "x"}))     # no session
        self.assertEqual(self.adopt(), [])


def asked(mid, seq, at="2026-12-07T11:59:29.000Z"):
    """The route message of `mid` as the session's log holds it: brief()'s own words, whole (measured on
    session-51f247b5, 2026-12-09: the door keeps the posted text as it was sent, 3447–4174 chars), its source «user»
    and its time as the door gives them (azaria normalize)."""
    return {"type": "user", "seq": seq, "at": at, "source": "user",
            "text": route.brief("ds", DS, "TG: ED msg %d …" % mid, GROUP, "ED", mid)}


def door_order(mid, seq, *texts, error=None):
    """A route message and its turn as azaria really writes them (session-51f247b5, seq 1576–1814, read 2026-12-09):
    the message as the door took it in («inbox»), its turn's start, the message as the session was given it, the
    prompt's own notices (runtime-context, time-context) — then its words and its end."""
    text = asked(mid, seq)["text"]
    return ([{"type": "inbox", "seq": seq, "text": text, "at": "2026-12-07T11:59:29.000Z"},
             {"type": "turn.start", "seq": seq + 1, "turn": seq}, {"type": "step.start", "seq": seq + 2, "turn": seq},
             {"type": "user", "seq": seq + 3, "source": "user", "text": text},
             notice(seq + 4, "runtime-context", "<system-reminder> The following …"),
             notice(seq + 5, "time-context", "Time sampled while preparing this prompt …")]
            + [{"type": "assistant", "seq": seq + 6 + i, "text": t} for i, t in enumerate(texts)]
            + [{"type": "turn.end", "seq": seq + 19, "turn": seq,
                "reason": {"kind": "error", "error": error} if error else {"kind": "completed"}}])


def notice(seq, source="tool-jobs", text="background job bash-1 completed"):
    """A message the harness itself put in the session's log (azaria tags it with its source)."""
    return {"type": "user", "seq": seq, "source": source, "text": text}


def ended(seq, *texts, error=None):
    out = [{"type": "turn.start", "seq": seq}] + [{"type": "assistant", "seq": seq + 1 + i, "text": t}
                                                for i, t in enumerate(texts)]
    return out + [{"type": "turn.end", "seq": seq + 9, "reason": {"kind": "error", "error": error} if error
                   else {"kind": "completed"}}]


EAI = {"message": "DeepSeek Messages transport failed: fetch failed — EAI_AGAIN", "code": "TRANSPORT"}


class Restarted(unittest.TestCase):
    """What a restart finds when redis came back from a snapshot older than the routes (DGO-3095). Measured: redis-hp
    keeps only RDB snapshots; the restarts of 2026-12-07 23:48Z and 12-08 03:00Z loaded the one of 11:59:34Z, which
    still held msgs 3772 and 3773 in flight. At 03:02Z msg 3773's message went into session-51f247b5 a second time, and
    its turn failed (EAI_AGAIN); at 2026-12-09 11:18Z that error was written over msg 3772's answer (reply 3775) and
    replied anew under msg 3773 (msg 3781) — both had been answered on 12-07."""

    def setUp(self):
        fresh()
        self.r, self.bot = Redis(), Bot()
        self.log, self.posted, self.gone, self.on_post, self.row = [], [], False, None, {}
        self.t = 1000.0
        self.dir = tempfile.mkdtemp()
        os.environ["ROUTE_LANDED_FILE"] = os.path.join(self.dir, "route-landed.json")

    def tearDown(self):
        os.environ.pop("ROUTE_LANDED_FILE", None)
        shutil.rmtree(self.dir, ignore_errors=True)

    def door(self, method, path, body=None):
        if self.gone and path.startswith("/v1/sessions/s51"):
            raise ConnectionError('the agent door: HTTP 404 {"error":"no such session"}')
        if method == "POST" and path.endswith("/messages"):
            self.posted.append(body["text"])
            if self.on_post:
                self.on_post(body["text"])
            return {"accepted": True}
        if path == "/v1/sessions/s51":
            return dict({"id": "s51", "running": False}, **self.row)
        if path.startswith("/v1/sessions/s51/messages"):
            return {"events": self.log, "has_more": False}     # azaria never says more
        if path.endswith("/cancel"):
            return {"accepted": True}
        raise AssertionError("unexpected door call %s %s" % (method, path))

    def clock(self):
        self.t += 1.0
        return self.t

    def adopt(self):
        return route.adopt(Ctx(self.r, self.door, self.bot), clock=self.clock, pause=lambda s: None, spawn=in_line)

    def said(self):
        return [(m, t.lstrip(route.RLM)) for m, t in self.bot.said]

    def keep(self, mid, until=5000.0, **kw):
        data = record(self.r, mid, "@ds מה קורה")["data"]
        ctx = Ctx(self.r, self.door, self.bot)
        route.flight_keep(ctx, data, "ds", DS, "s51", until, kw.get("lead", ""), kw.get("first_id"),
                          kw.get("after"), kw.get("told"))
        return data

    def test_a_route_kept_before_the_change_with_no_opening_keeps_its_reply_and_the_answer_follows(self):
        # the second reader: in flight across the deploy with no opening — Words kept its own reply in ACK, and the
        # answer was being written there; that reply stays as it was sent, and the answer is the next message
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        began = self.bot.reply(GROUP, 3772, "תשובה ל-")                    # 9001: as the old Words left it
        self.r.h.setdefault("__keys__", {})[route.ACK % (GROUP, 3772)] = str(began)
        self.keep(3772)
        key = "%s:3772" % GROUP
        item = json.loads(self.r.h[route.FLIGHT][key])
        del item["head"]
        self.r.h[route.FLIGHT][key] = json.dumps(item, ensure_ascii=False)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "תשובה ל-"), (3772, "תשובה ל-3772")])

    def begun(self, mid, text):
        """A reply below his message as the run that stopped sent it, in the route's ledger (ANS). These tests kept it
        as the item's `first_id` while the answer was written into its opening's reply (DGO-2758), then as the reply the
        answer was written into (DGO-3115); since DGO-3143 nothing is written into a reply: it stays as it was sent, and
        the next run sends only what it did not say."""
        sent = self.bot.reply(GROUP, mid, route.RLM + text)
        self.r.h.setdefault("__keys__", {})[route.ANS % (GROUP, mid)] = json.dumps([[sent, text]], ensure_ascii=False)
        return sent

    def test_a_route_that_left_the_list_before_is_never_taken_up_again(self):
        # the incident's own shape: both answered on 12-07, both back in flight from the snapshot
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [asked(3773, 30)] + ended(31, "תשובה ל-3773") + \
                   [asked(3773, 50)] + ended(51, error=EAI)
        self.keep(3772, first_id=9001)
        self.keep(3773, told=asked(3773, 30)["text"])
        for mid, reply in ((3772, 9001), (3773, 9002)):
            route.landed_keep({"chat_id": GROUP, "message_id": mid}, reply)
        self.adopt()
        self.assertEqual((self.posted, self.bot.said, flying(self.r)), ([], [], {}), "nothing posted, nothing written")

    def test_a_request_routed_again_after_it_was_given_back_is_a_new_flight(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה שנייה ל-3772")
        route.landed_keep({"chat_id": GROUP, "message_id": 3772}, None, clock=lambda: 100.0)   # given back, long ago
        self.begun(3772, "…")
        self.keep(3772)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "…"), (3772, "תשובה שנייה ל-3772")],
                         "its flight now is taken up, as before — the next message, nothing rewritten (msg 3844)")

    def test_its_landing_is_kept_on_disk_when_its_reply_is_out(self):
        e = record(self.r, 2943, "@ds מה קורה")
        take(self.r, e, Ctx(self.r, Door(catalog=DEFAULT_DS), self.bot))
        (sent, _), = [(m, t) for m, t in self.bot.said]
        kept = route.landed_before(e["data"])
        self.assertEqual(kept[0], 9001, "the reply that carries its answer")
        self.assertEqual(flying(self.r), {})

    def test_a_message_the_session_holds_is_never_posted_again(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [asked(3773, 30)] + ended(31, "תשובה ל-3773") + \
                   [asked(3774, 50)] + ended(51, error=EAI)
        self.begun(3773, "תשובה ל-3773")                                  # 9001: his reply, still being written
        data = self.keep(3773, told=asked(3773, 30)["text"])               # the snapshot: still waiting its turn
        self.adopt()
        self.assertEqual(self.posted, [], "never posted a second time")
        self.assertEqual(self.said(), [(3773, "תשובה ל-3773")], "its own turn's answer — not the error after it")
        self.assertEqual(flying(self.r), {})
        self.assertNotIn(desk.load(self.r, GROUP, data["message_id"])["state"], desk.OPEN)

    def test_one_the_session_answered_whose_reply_never_went_out_is_answered_once(self):
        # the session answered after the run before posted it, and no reply went out (nothing left the list on disk):
        # the answer, once — and the message is not posted again
        self.log = [asked(3773, 30)] + ended(31, "תשובה ל-3773") + [asked(3774, 50)] + ended(51, error=EAI)
        self.keep(3773, told=self.log[0]["text"])
        self.adopt()
        self.assertEqual((self.posted, self.said()), ([], [(3773, "תשובה ל-3773")]))
        self.assertEqual(flying(self.r), {})

    def test_one_that_is_the_sessions_last_message_is_followed_not_posted_again(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [asked(3773, 30)] + ended(31, "תשובה ל-3773")
        self.keep(3773, told=asked(3773, 30)["text"])
        self.adopt()
        self.assertEqual((self.posted, self.said()), ([], [(3773, "תשובה ל-3773")]))

    def test_its_answer_is_its_own_turns_not_a_later_messages(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [asked(3773, 30)] + ended(31, error=EAI)
        self.begun(3772, "תשובה ל-3772")                                  # 9001: reply 3775 as he read it
        self.keep(3772, after=None)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "תשובה ל-3772")], "never the EAI_AGAIN of the turn after it")
        self.assertEqual(flying(self.r), {})

    def test_what_the_harness_puts_in_the_log_is_not_his_next_message(self):
        # a background job's notice opens a turn of its own after the answer (source «tool-jobs»): neither its words nor
        # its place make it the next message
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [notice(25)] + ended(26, "ההרצה ברקע הסתיימה") + \
                   [asked(3773, 40)] + ended(41, "תשובה ל-3773")
        self.begun(3772, "תשובה ל-3772")
        self.keep(3772)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "תשובה ל-3772")])

    def test_a_waiting_message_the_session_does_not_hold_goes_in_as_before(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        told = route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773)
        self.keep(3773, told=told)

        def answers(text):                       # the session takes it, and answers it in a turn of its own
            self.log.extend([{"type": "user", "seq": 30, "source": "user", "text": text}] + ended(31, "תשובה ל-3773"))
        self.on_post = answers
        self.adopt()
        self.assertEqual(self.posted, [told], "posted once, now")
        self.assertEqual(self.said(), [(3773, "תשובה ל-3773")], "its own turn's answer")
        self.assertEqual(flying(self.r), {})

    def test_a_waiting_message_the_log_cannot_show_is_not_posted_blind(self):
        # the door gives the log's tail and says nothing of the rest (azaria: no `has_more`): a tail that begins after
        # the message was kept cannot say it is absent
        later = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() + 3600))
        self.log = [asked(3772, 900, at=later)] + ended(901, "תשובה ל-3772")
        self.keep(3773, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.adopt()
        self.assertEqual((self.posted, flying(self.r)), ([], {}))
        self.assertEqual(desk.load(self.r, GROUP, 3773)["state"], "failed", "said, and no other model takes it (4613)")
        (mid, said), = self.said()
        self.assertEqual(mid, 3773)
        self.assertIn("לא שלחתי אותה שוב", said, "and he is told so, as crowded() tells him")

    def test_its_turn_in_the_doors_own_order_with_the_prompts_notices(self):
        self.log = door_order(3772, 10, "תשובה ל-3772") + door_order(3773, 40, error=EAI)
        self.begun(3772, "…")
        self.keep(3772)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "…"), (3772, "תשובה ל-3772")], "its own turn, its notices beside it")

    def test_a_message_the_door_took_into_its_inbox_is_never_posted_again(self):
        # queued, or spliced into a turn that ran: the door shows it only as «inbox» (the third reader)
        told = route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773)
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772") + [{"type": "inbox", "seq": 30, "text": told}]
        self.keep(3773, until=10.0, told=told)
        self.adopt()
        self.assertEqual(self.posted, [], "it is in the session already")

    def test_a_waiting_message_is_never_posted_while_the_session_holds_a_queue(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.row = {"queue": [{"text": "…"}]}
        self.keep(3773, until=10.0, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.adopt()
        self.assertEqual(self.posted, [], "one of the queued may be this one")
        (mid, said), = self.said()
        self.assertEqual(mid, 3773)
        self.assertIn(route.NO_SWITCH.strip(), said, "its time ran out behind the session's work: said, no other model")
        self.assertNotIn("⚠️", said)                                               # no emoji (the owner, 12-10)
        self.assertEqual(flying(self.r), {})

    def test_a_waiting_message_whose_log_comes_back_empty_stays_in_flight(self):
        self.log = []
        self.keep(3773, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.adopt()
        self.assertEqual((self.posted, self.bot.said), ([], []), "never posted on an empty read")
        self.assertIn("%s:3773" % GROUP, flying(self.r), "the next run asks again")

    def test_a_notice_inside_its_running_turn_leaves_the_turn_its_own(self):
        # talk-between arrives between the steps of a turn that runs (session-51f247b5, seq 54, 93)
        self.log = (door_order(3772, 10, "…")[:-1] + [notice(30, "talk-between", "a sub-agent says …"),
                                                         {"type": "assistant", "seq": 31, "text": "תשובה ל-3772"},
                                                         {"type": "turn.end", "seq": 39, "turn": 10,
                                                          "reason": {"kind": "completed"}}]
                    + door_order(3773, 40, error=EAI))
        self.begun(3772, "…")
        self.keep(3772)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "…"), (3772, "תשובה ל-3772")])

    def test_a_harness_turn_after_its_answer_is_not_its_answer(self):
        # its message is the session's last route message, and a background job's notice opened a turn after its answer
        self.log = [asked(3773, 30)] + ended(31, "תשובה ל-3773") + [notice(45)] + ended(46, "ההרצה ברקע הסתיימה")
        self.begun(3773, "…")
        self.keep(3773)
        self.adopt()
        self.assertEqual(self.said(), [(3773, "…"), (3773, "תשובה ל-3773")])
        self.assertEqual(flying(self.r), {})

    def test_its_failed_turn_with_a_harness_turn_after_it_is_its_error_not_the_harnesss_words(self):
        self.log = [asked(3773, 30)] + ended(31, error=EAI) + [notice(45)] + ended(46, "ההרצה ברקע הסתיימה")
        self.begun(3773, "…")
        self.keep(3773)
        self.adopt()
        begun, (mid, said) = self.said()
        self.assertEqual((begun, mid), ((3773, "…"), 3773))
        self.assertIn("EAI_AGAIN", said)
        self.assertNotIn("ההרצה ברקע", said)

    def test_a_compaction_summary_in_the_middle_of_its_turn_is_no_boundary(self):
        # a Claude session writes its compaction summary as a user's message inside the turn (the second reader)
        summary = {"type": "user", "seq": 13, "source": "user", "text": "This session is being continued: summary …"}
        self.log = ([asked(3772, 10), {"type": "turn.start", "seq": 11}, {"type": "assistant", "seq": 12, "text": "…"},
                     summary, {"type": "assistant", "seq": 14, "text": "תשובה ל-3772"},
                     {"type": "turn.end", "seq": 19, "reason": {"kind": "completed"}}]
                    + [asked(3773, 30)] + ended(31, error=EAI))
        self.begun(3772, "…")
        self.keep(3772)
        self.adopt()
        self.assertEqual(self.said(), [(3772, "…"), (3772, "תשובה ל-3772")])

    def test_a_request_the_session_marked_done_itself_still_gets_its_answer(self):
        # «desk done <msg> --proof …» from inside its own turn (brief()'s rule 3) is no reply in the group
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.begun(3772, "…")
        self.keep(3772)
        desk.store(self.r, desk.drop(desk.load(self.r, GROUP, 3772), "done, proof in the item", by="answerer"))
        self.adopt()
        self.assertEqual(self.said(), [(3772, "…"), (3772, "תשובה ל-3772")])
        self.assertEqual(flying(self.r), {})

    def test_a_session_the_door_does_not_know_is_lost_said_and_ends(self):
        self.gone = True
        first = self.bot.reply(GROUP, 3772, "תשובה ל-3772")
        self.keep(3772, until=10.0, first_id=first)
        ctx = Ctx(self.r, self.door, self.bot)
        for mid in (3772, first):
            route.remember(ctx, GROUP, mid, "s51", "deepseek-official/deepseek-flash")
        self.adopt()
        for mid in (3772, first):
            self.assertIsNone(route.session_of(ctx, GROUP, mid), "a reply to it opens a new session, not the dead one")
        (reply, line), = self.said()[1:]
        self.assertEqual(self.said()[0], (3772, "תשובה ל-3772"), "nothing written over the reply he has")
        self.assertEqual(reply, 3772)
        self.assertIn(route.NO_SWITCH.strip(), line, "one line of its own, and no other model takes it (msg 4613)")
        self.assertEqual(flying(self.r), {}, "lost: no run takes it up again")
        self.assertEqual(desk.load(self.r, GROUP, 3772)["state"], "failed", "never the desk's again (DGO-3382)")
        self.assertGreater(self.t, 1000.0 + route.RESUME_S, "…after the whole of its patience")

    def test_a_waiting_message_whose_session_is_gone_is_said_and_ends_too(self):
        self.gone = True
        self.keep(3773, until=10.0, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.adopt()
        self.assertEqual((self.posted, flying(self.r)), ([], {}))
        (mid, line), = self.said()
        self.assertEqual(mid, 3773)
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertEqual(desk.load(self.r, GROUP, 3773)["state"], "failed", "never the desk's again (DGO-3382)")

    def test_a_turn_that_never_ended_before_his_next_message_is_said_and_ends(self):
        # its turn began and wrote, and his next route message went into the session before it ended
        self.log = ([asked(3772, 10), {"type": "turn.start", "seq": 11}, {"type": "assistant", "seq": 12, "text": "…"}]
                    + [asked(3773, 30)] + ended(31, "תשובה ל-3773"))
        self.keep(3772)
        self.adopt()
        self.assertEqual((self.posted, flying(self.r)), ([], {}))
        (mid, line), = self.said()
        self.assertEqual(mid, 3772)
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn("תשובה ל-3773", line, "never the next message's answer")
        self.assertEqual(desk.load(self.r, GROUP, 3772)["state"], "failed", "never the desk's again (DGO-3382)")

    def test_a_drop_whose_line_could_not_be_posted_is_the_desks_again(self):
        self.gone = True
        self.bot.reply = lambda *a, **kw: None          # the bot's reply when Telegram did not take it (post)
        self.keep(3773, until=10.0, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        desk.store(self.r, dict(desk.load(self.r, GROUP, 3773), routed="ds"))
        self.adopt()
        self.assertEqual(flying(self.r), {})
        rec = desk.load(self.r, GROUP, 3773)
        self.assertIn(rec["state"], desk.OPEN, "he saw nothing: the desk keeps it in sight")
        self.assertNotIn("routed", rec, "released (release)")

    def test_a_request_the_desk_shows_finished_is_off_the_list(self):
        self.keep(3772, first_id=None)
        desk.store(self.r, desk.drop(desk.load(self.r, GROUP, 3772), "answered", by="route"))
        self.adopt()
        self.assertEqual((self.posted, self.bot.said, flying(self.r)), ([], [], {}))

    # ── DGO-3826, msg 6071 (the owner's msg 6181: «תדווח באג מאוד חמור») ──────────────────────────────────────────────
    def done_by_the_answerer(self, mid):
        rec = desk.take(desk.load(self.r, GROUP, mid), ["EXF-44"], at="2026-12-19T20:52:48Z")
        desk.store(self.r, desk.done(rec, "https://services.exf.digital-office.co.il/jobs — 200",
                                     at="2026-12-19T20:53:13Z"))

    def test_a_lost_session_of_a_request_the_desk_shows_done_is_said_nothing(self):
        # 21:13Z: «its session is gone (404 for 1637 looks); said, handed to nobody» — msg 6180 told him «it has no
        # answer», of a request the answerer had done at 20:53Z (msg 6172)
        self.gone = True
        self.keep(3773, until=10.0, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.done_by_the_answerer(3773)
        self.adopt()
        self.assertEqual((self.said(), self.posted, flying(self.r)), ([], [], {}), "nothing untrue said; off the list")
        self.assertEqual(desk.load(self.r, GROUP, 3773)["state"], "done")

    def test_a_lost_session_the_desk_carries_stays_open_said_since_when_and_soon(self):
        self.gone = True
        data = record(self.r, 3774, "@opus תעבור על כל היישום תראה שהכל מושלם")["data"]
        desk.store(self.r, dict(desk.load(self.r, GROUP, 3774), routed="claude/claude-opus-5-5"))
        route.flight_keep(Ctx(self.r, self.door, self.bot), data, "opus",
                          {"provider": route.CLAUDE, "model": "claude-opus-5-5"}, "s51", 10.0, "", None, None,
                          "TG: ED msg 3774 …")
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            self.adopt()
        (mid, line), = self.said()
        self.assertEqual(mid, 3774)
        self.assertIn("כבר לא קיימת", line)
        self.assertIn("מאז 00:16 UTC", line, "since the door first said so — measured, never «after a restart»")
        self.assertIn(route.KEPT.strip(), line)
        self.assertNotIn(route.NO_SWITCH.strip(), line)
        rec = desk.load(self.r, GROUP, 3774)
        self.assertIn(rec["state"], desk.OPEN, "never handed to nobody: the sweep and the lanes carry it (DGO-3538)")
        self.assertNotIn("routed", rec, "released")
        self.assertIn("DGO-3826", rec["notes"][-1]["text"])
        self.assertEqual(flying(self.r), {})
        self.assertGreaterEqual(self.t, 1000.0 + route.GONE_S)
        self.assertLess(self.t, 1000.0 + route.RESUME_S, "lost after GONE_S of «no such session», not 30 minutes")

    def test_a_route_its_door_broke_is_taken_up_again_in_the_same_run(self):
        # 19:52Z: its post met the door's 409 (the app showed another page), and it stayed in flight with nobody
        # following it until a restart took it up, by chance, 51 minutes later
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        told = route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773)
        self.keep(3773, told=told)
        refused, waits = [], []

        def door_409(method, path, body=None):
            if method == "POST" and path.endswith("/messages") and not refused:
                refused.append(path)
                raise ConnectionError('the agent door: HTTP 409 {"error":"the app shows another page than this '
                                      'session; nothing was sent","code":"not-focused"}')
            return self.door(method, path, body)

        def answers(text):
            self.log.extend([{"type": "user", "seq": 30, "source": "user", "text": text}] + ended(31, "תשובה ל-3773"))
        self.on_post = answers
        route.adopt(Ctx(self.r, door_409, self.bot), clock=self.clock, pause=waits.append, spawn=in_line)
        self.assertEqual(len(refused), 1)
        self.assertIn(route.RETRY_S, waits, "taken up again RETRY_S later, in this run")
        self.assertEqual(self.posted, [told], "posted once, when the door took it")
        self.assertEqual(self.said(), [(3773, "תשובה ל-3773")])
        self.assertEqual(flying(self.r), {})

    def test_a_message_whose_time_ran_out_behind_another_says_nothing_of_a_request_done_meanwhile(self):
        self.log = [asked(3772, 10)]
        self.row = {"running": True}
        self.keep(3773, until=10.0, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.done_by_the_answerer(3773)
        self.adopt()
        self.assertEqual((self.said(), self.posted, flying(self.r)), ([], [], {}))

    def opus(self, mid, text, told=None, until=10.0):
        """A Claude route in flight, as the desk's own sessions would carry it (RELAY_ENGINE «claude»)."""
        data = record(self.r, mid, text)["data"]
        desk.store(self.r, dict(desk.load(self.r, GROUP, mid), routed="claude/claude-opus-5-5"))
        route.flight_keep(Ctx(self.r, self.door, self.bot), data, "opus",
                          {"provider": route.CLAUDE, "model": "claude-opus-5-5"}, "s51", until, "", None, None, told)
        return data

    def adopt_on_claude(self):
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            self.adopt()
        (mid, line), = self.said()
        return mid, line

    def test_a_turn_that_never_ended_is_never_kept_for_a_lane(self):
        # the second reader: the session took «@opus <work>» and began it, his next message went in, the relay
        # restarted — a lane taking it now would be a second worker on a message the session has
        self.log = [asked(3774, 10), asked(3776, 12)]
        self.opus(3774, "@opus תעבור על כל היישום תראה שהכל מושלם")
        mid, line = self.adopt_on_claude()
        self.assertEqual(mid, 3774)
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn(route.KEPT.strip(), line)
        self.assertNotIn(desk.load(self.r, GROUP, 3774)["state"], desk.OPEN)

    def test_a_followed_route_whose_session_is_gone_is_never_kept_for_a_lane(self):
        # its message was in the session (no `told`): the session answering 404 now does not say it never worked on it
        self.gone = True
        self.opus(3774, "@opus תעבור על כל היישום תראה שהכל מושלם")
        mid, line = self.adopt_on_claude()
        self.assertIn("כבר לא קיימת", line)
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn(route.KEPT.strip(), line)

    def test_a_stop_of_a_turn_whose_time_was_up_is_the_times_after_a_restart_too(self):
        # the relay stopped it, its line did not go out, and the relay restarted: the log shows the same stop a person's
        # is (DGO-3360) — «somebody stopped it» is said only of one that somebody did
        for timed in (False, True):
            self.log = [asked(3774, 10), {"type": "turn.end", "seq": 11, "reason": {"kind": "aborted", "reason": {"kind": "user"}}}]
            data = self.opus(3774 + timed, "@opus תעבור על הכל")
            if timed:
                self.log[0] = asked(3775, 10)
                route.flight_set(Ctx(self.r, self.door, self.bot), data, timed=True)
            before = len(self.said())
            self.adopt()
            line = self.said()[before][1]
            self.assertEqual("מישהו עצר" in line, not timed, line)
            self.assertEqual("לא סיים תוך" in line, timed, line)

    def test_the_name_alone_is_no_work_to_keep(self):
        # run() gives desk_keeps the words after the name: the desk's record holds his whole message (the second reader)
        self.gone = True
        self.opus(3774, "@opus", told="TG: ED msg 3774 …")
        mid, line = self.adopt_on_claude()
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn(route.KEPT.strip(), line)

    def test_a_message_the_busy_session_may_hold_is_never_kept_for_a_lane(self):
        # not in its log, and the session still runs and holds messages: one of them may be this one
        self.log, self.row = [asked(3772, 10)], {"running": True}
        self.opus(3774, "@opus תעבור על כל היישום תראה שהכל מושלם", told="TG: ED msg 3774 …")
        mid, line = self.adopt_on_claude()
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn(route.KEPT.strip(), line)

    def test_a_waiting_message_the_desk_shows_done_is_never_posted(self):
        # msg 6071 was done at 20:53Z by the answerer while its route still waited to go into its session
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.keep(3773, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        self.done_by_the_answerer(3773)
        self.adopt()
        self.assertEqual((self.posted, self.said(), flying(self.r)), ([], [], {}))

    def test_a_retry_never_posts_a_request_a_lane_finished_meanwhile(self):
        # the second reader: the door's 409, and within RETRY_S a lane takes the request and finishes it — the retry
        # posting it then would put a second answer in the group
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.keep(3773, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))

        def door_409(method, path, body=None):
            if method == "POST" and path.endswith("/messages"):
                self.done_by_the_answerer(3773)
                raise ConnectionError('the agent door: HTTP 409 {"code":"not-focused"}')
            return self.door(method, path, body)
        route.adopt(Ctx(self.r, door_409, self.bot), clock=self.clock, pause=lambda s: None, spawn=in_line)
        self.assertEqual((self.posted, self.said(), flying(self.r)), ([], [], {}))

    def test_a_post_that_may_have_gone_in_is_never_kept_for_a_lane_on_its_retry(self):
        # the second reader, round 2: its post timed out (it may still reach the app), and in the pause his next reply
        # to the same session lined up ahead of it — its time running out behind that one is no reason for a lane
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.opus(3774, "@opus תעבור על כל היישום תראה שהכל מושלם", told="TG: ED msg 3774 …")
        ahead = []

        def door_cut(method, path, body=None):
            if method == "POST" and path.endswith("/messages") and not ahead:
                ahead.append(route.line_up("s51", 3775))     # his next reply, routed into the same session
                raise TimeoutError("timed out")
            return self.door(method, path, body)
        try:
            with unittest.mock.patch.multiple(route, RESUME_S=6, RETRY_S=1), \
                    unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
                route.adopt(Ctx(self.r, door_cut, self.bot), clock=self.clock, pause=lambda s: None, spawn=in_line)
        finally:
            for tok in ahead:
                route.leave("s51", tok)
        (mid, line), = self.said()
        self.assertEqual(mid, 3774)
        self.assertIn(route.NO_SWITCH.strip(), line)
        self.assertNotIn(route.KEPT.strip(), line)

    def test_a_route_that_left_the_list_meanwhile_is_not_taken_up_again(self):
        self.log = [asked(3772, 10)] + ended(11, "תשובה ל-3772")
        self.keep(3773, told=route.brief("ds", DS, "TG: ED msg 3773 …", GROUP, "ED", 3773))
        posts = []

        def door_409(method, path, body=None):
            if method == "POST" and path.endswith("/messages"):
                posts.append(path)
                route.flight_end(Ctx(self.r, self.door, self.bot), {"chat_id": GROUP, "message_id": 3773})
                raise ConnectionError('the agent door: HTTP 409 {"code":"not-focused"}')
            return self.door(method, path, body)
        route.adopt(Ctx(self.r, door_409, self.bot), clock=self.clock, pause=lambda s: None, spawn=in_line)
        self.assertEqual((len(posts), self.posted, self.said()), (1, [], []))

    def test_the_words_it_finds_are_the_words_brief_writes(self):
        self.assertEqual(route.ASKED.findall(asked(3773, 1)["text"]), ["3773"])
        self.assertEqual(route.asked_at([asked(37, 1), asked(3773, 2)], 3773), 1, "37 is not 3773")


class Numbered(Door):
    """A door that numbers its events as azaria does (`seq`), and gives every message its own turn — a turn that
    shows only at the third look after its message: until then the session reads «not running» with its PREVIOUS
    turn the last one ended, which is what a real session looks like in the seconds before its new turn begins."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.count, self.looks = {}, {}

    def __call__(self, method, path, body=None):
        sid, _, sub = path[len("/v1/sessions/"):].partition("/") if path.startswith("/v1/sessions/") else ("", "", "")
        if method == "POST" and sub == "messages":
            self.count[sid] = self.count.get(sid, 0) + 1
            self.looks[sid] = 0
        if method == "GET" and sub.startswith("messages"):
            self.calls.append((method, path, body))
            n = self.count.get(sid, 0)
            self.looks[sid] = self.looks.get(sid, 0) + 1
            shown = n if n <= 1 or self.looks[sid] >= 3 else n - 1
            events, seq = [], 0
            for t in range(1, shown + 1):
                events += [{"type": "turn.start", "turn": t, "seq": seq + 1},
                           {"type": "user", "turn": t, "seq": seq + 2, "text": "…"},
                           {"type": "assistant", "turn": t, "seq": seq + 3, "text": "תשובה %d" % t},
                           {"type": "turn.end", "turn": t, "seq": seq + 4, "reason": None}]
                seq += 10
            return {"events": events}
        return super().__call__(method, path, body)


class Turn(unittest.TestCase):
    """A reply that continues a session is answered by ITS turn, never by the one before it (DGO-2811)."""

    def setUp(self):
        fresh()
        self.r, self.bot = Redis(), Bot()
        self.door = Numbered(catalog=DEFAULT_DS)
        self.ctx = Ctx(self.r, self.door, self.bot)

    def test_a_continued_session_answers_with_its_new_turn(self):
        take(self.r, record(self.r, 2990, "@ds לא אל תתחיל מחדש"), self.ctx)
        (first, said), = self.bot.said
        self.assertIn("תשובה 1", said)
        take(self.r, record(self.r, 2992, "@ds זה בטח גם סשן חדש ?", reply_to=first), self.ctx)
        self.assertEqual(len(self.door.sessions), 1, "the reply went into the session that answered")
        self.assertEqual(len(self.bot.said), 2)
        self.assertIn("תשובה 2", self.bot.said[1][1], "its own turn's words")
        self.assertNotIn("תשובה 1", self.bot.said[1][1], "never the turn before it")
        self.assertEqual(flying(self.r), {})

    def test_the_route_in_flight_carries_where_the_session_stood(self):
        take(self.r, record(self.r, 2990, "@ds ראשונה"), self.ctx)
        (first, _), = self.bot.said
        seen = []
        orig = route.follow

        def follow(d, sid, until, *a, **k):
            seen.append((flying(self.r), k.get("after")))
            return orig(d, sid, until, *a, **k)
        route.follow = follow
        try:
            take(self.r, record(self.r, 2992, "@ds שנייה", reply_to=first), self.ctx)
        finally:
            route.follow = orig
        (kept, after), = seen
        self.assertEqual(after, 4, "the place of the turn that had ended before this message went in")
        self.assertEqual(kept["%s:2992" % GROUP]["after"], 4, "…kept for the run that may take it up")

    def test_a_run_that_takes_it_up_does_not_take_the_earlier_answer(self):
        # left in flight after turn 1 (its place: 4), the relay restarts while turn 2 has not begun to show
        sid = self.door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        self.door("POST", "/v1/sessions/%s/messages" % sid, {"text": "ראשונה"})
        self.door("POST", "/v1/sessions/%s/messages" % sid, {"text": "שנייה"})
        e = record(self.r, 2992, "@ds שנייה")
        route.flight_keep(self.ctx, e["data"], "ds", DS, sid, 5000.0, "", None, 4)
        t = [1000.0]

        def clock():
            t[0] += 1.0
            return t[0]
        route.adopt(self.ctx, clock=clock, pause=lambda s: None, spawn=in_line)
        self.assertEqual(len(self.bot.said), 1)
        self.assertIn("תשובה 2", self.bot.said[0][1])

    def test_the_live_words_of_a_continued_session_begin_after_its_earlier_turn(self):
        # the door's live events open with a snapshot of the log: the turn that had ended (1–4), then the new one
        asked = []

        def open_events(path):
            asked.append(path)
            return iter(())
        live = route.Words(self.ctx, record(self.r, 2992, "@ds שנייה")["data"], after=4)
        live.follow(open_events, "s1", 10 ** 12)
        self.assertEqual(asked, ["/v1/sessions/s1/events?history=60&since=4"], "the door is asked from there on")
        ended = live.event("snapshot", {"events": [
            {"type": "turn.start", "seq": 1}, {"type": "assistant", "seq": 3, "text": "תשובה 1 " * 20},
            {"type": "turn.end", "seq": 4},
            {"type": "turn.start", "seq": 11}, {"type": "assistant", "seq": 13, "text": "תשובה 2 " * 20}]})
        self.assertFalse(ended, "the earlier turn's end does not end the reading")
        self.assertEqual(self.bot.said, [], "…and its words are never the reply")
        self.assertTrue(live.event("turn.end", {"seq": 14}))
        (_, said), = self.bot.said
        self.assertIn("תשובה 2", said)
        self.assertNotIn("תשובה 1", said)

    def test_the_live_words_of_a_session_of_its_own_are_read_as_before(self):
        asked = []

        def open_events(path):
            asked.append(path)
            return iter(())
        live = route.Words(self.ctx, record(self.r, 2990, "@ds ראשונה")["data"])
        live.follow(open_events, "s1", 10 ** 12)
        self.assertEqual(asked, ["/v1/sessions/s1/events?history=60"])
        self.assertTrue(live.event("snapshot", {"events": [
            {"type": "turn.start", "seq": 1}, {"type": "assistant", "seq": 3, "text": "תשובה 1 " * 20},
            {"type": "turn.end", "seq": 4}]}))
        self.assertIn("תשובה 1", self.bot.said[0][1])

    def test_a_door_that_numbers_nothing_is_followed_as_before(self):
        self.assertIsNone(route.last_end(answered("בוצע.")))
        self.assertIsNone(route.last_end([]))
        self.assertEqual(route.last_end([{"type": "turn.end", "seq": 7}, {"type": "turn.end", "seq": 19}]), 19)
        plain = Door(catalog=DEFAULT_DS)
        sid = plain("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        plain("POST", "/v1/sessions/%s/messages" % sid, {"text": "…"})
        self.assertIsNone(route.turns_ended(plain, sid))
        self.assertEqual(route.follow(plain, sid, 10 ** 12, pause=lambda s: None), ("answer", "בוצע."))


class Written(unittest.TestCase):
    """A route as it runs: written down while its session works, off the list when its reply is out."""

    def test_a_route_is_in_flight_from_its_session_to_its_reply(self):
        fresh()
        r, bot = Redis(), Bot()
        door = Door(catalog=DEFAULT_DS)
        ctx = Ctx(r, door, bot)
        seen = []
        orig = route.follow

        def follow(d, sid, until, *a, **k):
            seen.append(flying(r))
            return orig(d, sid, until, *a, **k)
        route.follow = follow
        try:
            take(r, record(r, 2940, "@ds למה הדפדפן איטי"), ctx)
        finally:
            route.follow = orig
        self.assertEqual(len(seen), 1)
        entry = seen[0]["%s:2940" % GROUP]
        self.assertEqual((entry["sid"], entry["provider"], entry["model"], entry["name"]),
                         ("session-1", "deepseek-official", "deepseek-flash", "ds"))
        self.assertGreater(entry["until"], 0)
        self.assertEqual(flying(r), {}, "its reply is out")
        self.assertEqual(r.ttl[route.FLIGHT], route.FLIGHT_TTL)

    def test_a_route_lands_once_whether_the_reader_or_the_loop_reads_it(self):
        # msg 3772 went through both: the bot's reader started it (ROUTE_NOW → commands.take), and the relay's loop read
        # the same message after it — conclude took it off the list, and the loop's reading never puts it back
        fresh()
        r, bot = Redis(), Bot()
        ctx = Ctx(r, Door(catalog=DEFAULT_DS), bot)
        e = record(r, 2942, "@ds מה קורה")
        take(r, e, ctx)                                  # the reader's
        self.assertEqual(flying(r), {})
        again = take(r, e, ctx)                          # the loop's: the same message, read after
        self.assertIn("already routed", again.get("note") or "")
        self.assertEqual(flying(r), {})
        self.assertEqual(len(bot.said), 1)

    def test_a_route_that_breaks_is_nobodys_to_take_up(self):
        fresh()
        r, bot = Redis(), Bot()
        door = Door(catalog=DEFAULT_DS)
        ctx = Ctx(r, door, bot)
        orig = route.follow

        def broken(*a, **k):
            raise RuntimeError("the door's answer could not be read")
        route.follow = broken
        try:
            take(r, record(r, 2941, "@ds מה קורה"), ctx)
        finally:
            route.follow = orig
        self.assertEqual(flying(r), {})
        self.assertIn("תקלה בדלת הסוכנים", bot.said[-1][1])


if __name__ == "__main__":
    unittest.main(verbosity=1)
