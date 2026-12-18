#!/usr/bin/env python3
"""A message the door refuses never holds the ones behind it (relay_group WAITING, DGO-2805):
    python3 apps/azaria-group/relay/test_waiting.py
The cases are the group's own of 2026-12-02/03: msg 2960 was refused for 80 minutes and eight messages behind it never
reached the answerer; msgs 2724 and 2727 waited 72 and 74 minutes, one turn each; msg 2986 got «@ds» by an edit and was
never routed. main() runs end to end over a fake stream, a fake redis and a fake door."""
import json
import os
import sys
import tempfile
import time
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import desk          # noqa: E402
import relay_group   # noqa: E402
import test_desk     # noqa: E402  (its FakeRedis, its group, its publisher)

GROUP = test_desk.GROUP
T0 = "2026-12-03T12:20:13Z"
BUSY = ('the agent door did not take the message: HTTP 409 {"error":"the session is mid-turn (busy); nothing was '
        'sent — send when it is idle (dgo agent wait)","code":"busy"} "code":"busy"')
EIO = ('the agent door did not take the message: HTTP 502 {"error":"the driver could not be read (EIO); nothing was '
       'sent","code":"no-exec"} "code":"no-exec"')


def new(eid, mid, text, reply_to=None):
    return (eid, ["type", "message.new", "at", T0, "data",
                  json.dumps(test_desk.owner_msg(mid, text, reply_to=reply_to), ensure_ascii=False)])


def edited(eid, mid, text):
    return (eid, ["type", "message.edited", "at", T0, "data",
                  json.dumps(test_desk.owner_msg(mid, text), ensure_ascii=False)])


class Run:
    """One run of main() over `stream`: the door answers by `door(text)` (raise = refuse), the loop ends after `passes`
    reads. What was sent, marked and logged is kept."""

    def __init__(self, r, stream, door, passes=6, commands=None, ctx=None, lose_once=(), pause=0, due=False,
                 session_file=""):
        self.r, self.stream, self.door, self.passes = r, stream, door, passes
        self.sent, self.marked, self.logged, self.reads = [], [], [], 0
        self.told = []                           # what tell_stuck sent to the group (DGO-3498)
        self.commands, self.ctx = commands, ctx
        self.lose_once = set(lose_once)          # (op, key): the connection is lost at that command, once
        self.pause = pause                       # Stuck's pause after a refusal, in seconds (0: the next pass offers again)
        self.due = due                           # Stuck's own «the group is due to be told now»
        self.session_file = session_file         # the answerer's SESSION_FILE: kept session, given, unproven
        self.offers, self.blocks = 0, []         # how often the door was offered anything; each read's BLOCK, in ms

    def go(self):
        r, me = self.r, self

        def cmd(op, *a, _orig=r.cmd):
            if (op, a[0] if a else "") in me.lose_once:
                me.lose_once.discard((op, a[0]))
                raise ConnectionError("redis closed the connection")
            if op == "XREVRANGE":
                return []
            if op == "XREAD":
                me.reads += 1
                me.blocks.append(int(a[1]))
                if me.reads > me.passes:
                    raise KeyboardInterrupt
                after = a[-1]
                page = [e for e in me.stream if after in ("0-0", "$") or relay_group._eid_key(e[0]) > relay_group._eid_key(after)]
                return [[relay_group.STREAM, page]] if page else None
            return _orig(op, *a)

        def tell(session, text, token_path, group=False):   # the answerer's lane (`lane: "group"`, ccf8d0b0a)
            me.offers += 1
            me.door(text)
            me.sent.append(text)

        names = ("Redis", "tell_agent", "bot_token", "mark_received", "write_state", "log", "commands",
                 "command_context", "notify", "tell_stuck")
        saved = {n: getattr(relay_group, n) for n in names}
        saved_sleep, saved_failed = relay_group.time.sleep, relay_group.Stuck.failed
        saved_cmd, state = r.cmd, {"cursor": ""}
        r.cmd = cmd
        relay_group.Redis = lambda *a, **k: r
        relay_group.tell_agent = tell
        relay_group.bot_token = lambda label: "tok"
        relay_group.mark_received = lambda tok, chat, mid, mark="⚡": me.marked.append((mid, mark))
        relay_group.write_state = lambda path, eid: state.update(cursor=eid)
        relay_group.log = me.logged.append
        relay_group.notify = lambda *a, **k: True
        relay_group.tell_stuck = lambda tok, chat, since, why="": (me.told.append((chat, since)), True)[1]
        relay_group.time.sleep = lambda s: None
        # the pause between two offers is Stuck's (tested in test_relay_stuck): here it is `pause` — 0, the next pass
        # offers again; an hour, and the door is not offered anything again within the test. `due` is its own
        # «the group is due to be told now» (a test of the notice sets it True)
        relay_group.Stuck.failed = lambda self_, eid, why: (saved_failed(self_, eid, why), (me.pause, me.due))[1]
        if self.commands is not None:
            relay_group.commands = self.commands
            relay_group.command_context = lambda args, token_path, ans=None: self.ctx
        sf, st = os.environ.get("SESSION_FILE"), os.environ.get("STATE_FILE")
        os.environ["SESSION_FILE"] = os.path.join(tempfile.mkdtemp(), "session")
        if self.session_file:
            with open(os.environ["SESSION_FILE"], "w", encoding="utf-8") as f:
                f.write(self.session_file)
        try:
            try:
                relay_group.main(["relay", "--session", "s1", "--sweep", "0", "--chat", "Bina Solutions Main"])
            except KeyboardInterrupt:
                pass
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)
            relay_group.time.sleep, relay_group.Stuck.failed = saved_sleep, saved_failed
            r.cmd = saved_cmd
            if sf is None:
                os.environ.pop("SESSION_FILE", None)
            else:
                os.environ["SESSION_FILE"] = sf
            if st is not None:
                os.environ["STATE_FILE"] = st
        return self


def refuse_first(n, why=BUSY):
    left = {"n": n}

    def door(text):
        if left["n"] > 0:
            left["n"] -= 1
            raise ConnectionError(why)
    return door


def always(why=EIO):
    def door(text):
        raise ConnectionError(why)
    return door


class Waiting(unittest.TestCase):

    def test_a_refused_message_never_holds_the_ones_behind_it(self):
        r = test_desk.FakeRedis()
        stream = [new("1-0", 2960, "לא ברור למה מחכה עכשו"), new("2-0", 2970, "לחיצה על הורדת pdf"),
                  new("3-0", 2972, "דוגמה החזקות")]
        run = Run(r, stream, refuse_first(2)).go()
        self.assertEqual(len(run.sent), 1, "all that waited went in ONE hand-over")
        text = run.sent[0]
        self.assertTrue(text.startswith("3 messages of the group came"), text[:80])
        self.assertLess(text.index("msg 2960"), text.index("msg 2970"))
        self.assertLess(text.index("msg 2970"), text.index("msg 2972"), "oldest first")
        self.assertEqual(r.h.get(relay_group.WAITING), {}, "nothing is left waiting once the door took them")
        for mid in (2960, 2970, 2972):
            self.assertEqual(desk.load(r, GROUP, mid)["state"], "received", "each is its own request on the desk")
        status = json.loads(r.status)
        self.assertEqual(status["last_delivered"]["msg"], 2972)
        self.assertIsNone(status["refusing"])

    def test_a_message_answered_while_it_waited_is_never_handed_on_again(self):
        # DGO-3159 (the desk's note on msg 3980): after the renewal of 03:39 IL the relay handed the new session six
        # messages the session before it had answered in the group already, and its first turn went on checking them
        r = test_desk.FakeRedis()
        refused = {"n": 0}

        def door(text):
            if refused["n"] < 2:
                refused["n"] += 1
                if refused["n"] == 1:                   # meanwhile the desk answers the oldest in the group
                    desk.add_answer(r, GROUP, 2960, 9100)
                raise ConnectionError(BUSY)
        run = Run(r, [new("1-0", 2960, "לא ברור למה מחכה עכשו"), new("2-0", 2970, "לחיצה על הורדת pdf")], door).go()
        self.assertEqual(len(run.sent), 1)
        self.assertIn("msg 2970", run.sent[0])
        self.assertNotIn("msg 2960", run.sent[0], "answered in the group while it waited: not handed on")
        self.assertEqual(r.h.get(relay_group.WAITING), {}, "and not left waiting either")
        self.assertTrue([ln for ln in run.logged if "msg 2960: answered while it waited" in str(ln)])

    def test_a_commands_own_reply_before_it_waited_still_hands_it_on(self):
        # the second reader: «משימה» is answered at once with its item (📌 DGO-n, recorded as an answer) and still goes
        # to the answerer to do the work — only an answer that came WHILE it waited keeps it back
        r = test_desk.FakeRedis()
        desk.add_answer(r, GROUP, 2980, 9050)                # the command's reply, before the message waits
        run = Run(r, [new("1-0", 2980, "משימה לבדוק את הגיבוי")], refuse_first(1)).go()
        self.assertEqual(len(run.sent), 1)
        self.assertIn("msg 2980", run.sent[0], "handed on: its only answer came before it waited")

    def test_his_message_carries_its_mark_while_the_door_refuses(self):
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2960, "א"), new("2-0", 2970, "ב")], always()).go()
        self.assertEqual(run.sent, [])
        self.assertEqual(run.marked, [(2960, "⚡"), (2970, "⚡")], "seen at once — the door's refusal is not his to see")
        kept = {k: json.loads(v) for k, v in r.h[relay_group.WAITING].items()}
        self.assertEqual(sorted(v["msg"] for v in kept.values()), [2960, 2970], "both wait, beyond this process")
        status = json.loads(r.status)
        self.assertEqual((status["refusing"]["msg"], status["refusing"]["waiting"]), (2960, 2))
        self.assertEqual(status["last_in"]["msg"], 2970, "the loop read on, past the refused one")

    def test_a_head_the_door_keeps_refusing_is_set_behind_and_the_next_goes_in(self):
        # b7f9b0b7c (msg 3321): a refused message never holds the line past SKIP_ROUNDS rounds — nothing dropped, and the
        # status still names the OLDEST that waits (DGO-3095: the rotation and the status above, together)
        r = test_desk.FakeRedis()
        big = "לא ברור למה מחכה " * (relay_group.WAITING_MAX_CHARS // 10)   # a hand-over of its own: the batch is it alone

        def door(text):
            if "msg 2960" in text:
                raise ConnectionError(EIO)
        run = Run(r, [new("1-0", 2960, big), new("2-0", 2970, "לחיצה על הורדת pdf")], door,
                  passes=relay_group.SKIP_ROUNDS + 4).go()
        self.assertEqual([("msg 2970" in s, "msg 2960" in s) for s in run.sent], [(True, False)],
                         "the one behind it went in, alone, once")
        kept = {k: json.loads(v) for k, v in r.h[relay_group.WAITING].items()}
        self.assertEqual([v["msg"] for v in kept.values()], [2960], "set behind, never dropped")
        self.assertTrue([ln for ln in run.logged if "msg 2960 refused" in str(ln) and "set behind" in str(ln)])
        status = json.loads(r.status)
        self.assertEqual((status["refusing"]["msg"], status["refusing"]["waiting"]), (2960, 1))

    def test_the_refusal_is_counted_on_the_oldest_through_the_rotation(self):
        # the head the rotation puts first is no new refusal: counted on it, Stuck began again every SKIP_ROUNDS rounds —
        # its backoff from 5 s, and the ten minutes before the group is told — so with two waiting it never was
        r = test_desk.FakeRedis()
        counted, real = [], relay_group.Stuck.failed

        def failed(self_, eid, why):
            counted.append(eid)
            return real(self_, eid, why)
        relay_group.Stuck.failed = failed
        try:
            Run(r, [new("1-0", 2960, "א"), new("2-0", 2970, "ב")], always(), passes=relay_group.SKIP_ROUNDS + 4).go()
        finally:
            relay_group.Stuck.failed = real
        self.assertGreater(len(counted), relay_group.SKIP_ROUNDS, "the rotation ran")
        self.assertEqual(set(counted), {"1-0"})
        self.assertEqual(json.loads(r.status)["refusing"]["msg"], 2960, "the status names the oldest, not the head")

    def test_a_count_goes_on_while_its_message_still_waits_behind_one_that_went_in(self):
        # the second reader: clearing Stuck when ANOTHER message went in started the refused one's count again — its
        # backoff from 5 s and its «told»: the group was told a second time about the same message
        r = test_desk.FakeRedis()
        big = "לא ברור למה מחכה " * (relay_group.WAITING_MAX_CHARS // 10)
        rounds, real = [], relay_group.Stuck.failed

        def failed(self_, eid, why):
            out = real(self_, eid, why)
            rounds.append((eid, self_.rounds))
            return out

        def door(text):
            if "msg 2960" in text:
                raise ConnectionError(EIO)
        relay_group.Stuck.failed = failed
        try:
            run = Run(r, [new("1-0", 2960, big), new("2-0", 2970, "לחיצה על הורדת pdf")], door,
                      passes=relay_group.SKIP_ROUNDS + 6).go()
        finally:
            relay_group.Stuck.failed = real
        self.assertEqual([("msg 2970" in s) for s in run.sent], [True], "the one behind it went in")
        self.assertGreater(len(rounds), relay_group.SKIP_ROUNDS + 1, "msg 2960 was refused after 2970 went in")
        self.assertEqual(rounds, [("1-0", n) for n in range(1, len(rounds) + 1)],
                         "one count for msg 2960, through the hand-over of msg 2970")

    def test_each_head_the_rotation_puts_first_gets_its_rounds(self):
        # the count is the oldest's: the rotation goes every SKIP_ROUNDS of it, not each round after the first
        r = test_desk.FakeRedis()
        big = "לא ברור למה מחכה " * (relay_group.WAITING_MAX_CHARS // 10)
        order = []

        def door(text):
            for mid in (2960, 2965, 2970):
                if "msg %d" % mid in text:
                    order.append(mid)
                    if mid != 2970:
                        raise ConnectionError(EIO)
        stream = [new("1-0", 2960, big), new("2-0", 2965, big), new("3-0", 2970, "לחיצה על הורדת pdf")]
        run = Run(r, stream, door, passes=3 * relay_group.SKIP_ROUNDS + 6).go()
        self.assertEqual([("msg 2970" in s) for s in run.sent], [True], "the third went in, once")
        before = order[:order.index(2970)]
        self.assertEqual((before.count(2960), before.count(2965)), (relay_group.SKIP_ROUNDS, relay_group.SKIP_ROUNDS),
                         "each head had its rounds before the third was offered")

    def test_one_message_goes_as_the_line_it_always_was(self):
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2912, "תעדכן את הלשכות")], refuse_first(0)).go()
        self.assertEqual(len(run.sent), 1)
        self.assertTrue(run.sent[0].startswith("TG: ED "), run.sent[0][:60])
        self.assertIn("desk take 2912", run.sent[0])
        self.assertEqual(r.h.get(relay_group.WAITING), {})

    def test_what_waited_is_handed_on_by_the_next_run_once(self):
        r = test_desk.FakeRedis()
        Run(r, [new("1-0", 2960, "א"), new("2-0", 2970, "ב")], always()).go()
        again = Run(r, [], refuse_first(0), passes=2).go()        # the cursor is past both: only WAITING has them
        self.assertEqual(len(again.sent), 1)
        self.assertIn("msg 2960", again.sent[0])
        self.assertIn("msg 2970", again.sent[0])
        self.assertEqual(r.h.get(relay_group.WAITING), {})
        third = Run(r, [], refuse_first(0), passes=2).go()
        self.assertEqual(third.sent, [], "never a second time")

    def test_a_message_heard_twice_waits_once(self):
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2960, "א"), new("2-0", 2960, "א")], refuse_first(3)).go()
        self.assertEqual(len(run.sent), 1)
        self.assertEqual(run.sent[0].count("TG: ED "), 1, "the same message under a second stream id is not a second one")
        self.assertEqual(run.marked, [(2960, "⚡"), (2960, "⚡")])

    def test_a_connection_lost_while_it_is_set_aside_costs_nothing(self):
        # the write that keeps it beyond the process is cut; the loop reconnects and reads the message again — and the
        # write is made then: a restart must find it, the cursor being past it
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2960, "א")], always(), lose_once=[("HSET", relay_group.WAITING)]).go()
        kept = {k: json.loads(v) for k, v in r.h[relay_group.WAITING].items()}
        self.assertEqual([v["msg"] for v in kept.values()], [2960])
        again = Run(r, [], refuse_first(0), passes=2).go()
        self.assertEqual(len(again.sent), 1, "once — the second reading did not make a second one of it")
        self.assertEqual(again.sent[0].count("TG: ED "), 1)

    def test_a_connection_lost_at_that_write_never_makes_two_of_it(self):
        # the second reader's case: in memory before it was kept, it was handed on after the reconnect, then read
        # again (the cursor was before it) and handed on a second time. The door takes everything here.
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2960, "א")], refuse_first(0), lose_once=[("HSET", relay_group.WAITING)]).go()
        self.assertEqual(run.offers, 1)
        self.assertEqual(len(run.sent), 1)
        r2 = test_desk.FakeRedis()
        run2 = Run(r2, [new("1-0", 2961, "ב")], refuse_first(0), lose_once=[("EXPIRE", relay_group.WAITING)]).go()
        self.assertEqual((run2.offers, len(run2.sent)), (1, 1), "…nor when it is the expiry's write that is cut")

    def test_a_redis_that_would_not_keep_it_is_not_asked_to_set_it_aside(self):
        # full (it refuses writes): the message is not left waiting in memory alone — it goes the way it always did,
        # read again until the door takes it, so a restart in between loses nothing
        r = test_desk.FakeRedis(refuse_writes=True)
        run = Run(r, [new("1-0", 2960, "א"), new("2-0", 2970, "ב")], refuse_first(1)).go()
        self.assertEqual([t.count("TG: ED ") for t in run.sent], [1, 1], "one by one, in order, each once")
        self.assertIn("msg 2960", run.sent[0])
        self.assertIn("msg 2970", run.sent[1])
        self.assertFalse(r.h.get(relay_group.WAITING))
        self.assertTrue(any("not set aside" in line for line in run.logged))

    def test_one_hand_over_is_bounded_and_the_rest_follow_in_order(self):
        r = test_desk.FakeRedis()
        stream = [new("%d-0" % (i + 1), 3000 + i, "הודעה %d" % i) for i in range(20)]
        run = Run(r, stream, refuse_first(2), passes=10).go()
        sizes = [t.count("TG: ED ") for t in run.sent]
        self.assertEqual(sum(sizes), 20, "every one of them, once")
        self.assertLessEqual(max(sizes), relay_group.WAITING_MAX)
        self.assertGreater(len(run.sent), 2)
        order = [int(m) for t in run.sent for m in __import__("re").findall(r"TG: ED \d\d:\d\d UTC msg (\d+)", t)]
        self.assertEqual(order, list(range(3000, 3020)), "oldest first, across the hand-overs")
        self.assertEqual(r.h.get(relay_group.WAITING), {})

    def test_a_long_message_is_never_held_back_by_the_bound(self):
        items = [{"line": "x" * (relay_group.WAITING_MAX_CHARS + 500)}, {"line": "y"}]
        self.assertEqual(len(relay_group.waiting_batch(items)), 1, "at least one, however long")
        self.assertEqual(len(relay_group.waiting_batch([{"line": "a"}] * 30)), relay_group.WAITING_MAX)

    def test_between_two_offers_the_loop_reads_on_and_the_door_is_left_alone(self):
        # Stuck's real gate: an hour until the next offer. The door is offered once; his later messages are still
        # read, kept and marked; and each read ends no later than the loop's own pace
        r = test_desk.FakeRedis()
        stream = [new("1-0", 2960, "א")]
        run = Run(r, stream, always(), passes=4, pause=3600)
        late = [new("2-0", 2970, "ב"), new("3-0", 2972, "ג")]
        orig_door = run.door

        def door(text):
            stream.extend(late)               # they arrive while the door refuses the first
            del late[:]
            orig_door(text)
        run.door = door
        run.go()
        self.assertEqual(run.offers, 1, "not offered again before its time")
        self.assertEqual(run.marked, [(2960, "⚡"), (2970, "⚡"), (2972, "⚡")])
        self.assertEqual(len(r.h[relay_group.WAITING]), 3)
        self.assertTrue(all(1000 <= b <= relay_group.BLOCK_MS for b in run.blocks), run.blocks)

    def test_a_door_whose_own_hand_is_on_the_app_is_asked_again_within_the_minute(self):
        # «another call is driving the app» is a moment's state of the door (a lane, the sweep): Stuck's long pause — an
        # hour here — is for a refusal that lasts, as the drive's read error is
        locked = ('the agent door did not take the message: HTTP 409 {"error":"another call is driving the app right '
                  'now; nothing was sent — send again when it ends","code":"locked"} "code":"locked"')
        run = Run(test_desk.FakeRedis(), [new("1-0", 2975, "א")], always(locked), passes=2, pause=3600).go()
        self.assertTrue(any("offered again in 60s" in line for line in run.logged), run.logged)
        other = Run(test_desk.FakeRedis(), [new("1-0", 2975, "א")], always(EIO), passes=2, pause=3600).go()
        self.assertTrue(any("offered again in 3600s" in line for line in other.logged), other.logged)

    def test_a_run_ended_between_keeping_a_message_and_passing_it_does_not_hand_it_on_twice(self):
        # the cursor the last run left is before a message that already waits: without moving it, the message is handed
        # on at the first pass, read again, and handed on a second time
        r = test_desk.FakeRedis()
        line = relay_group.line_for({"type": "message.new", "at": T0, "data": test_desk.owner_msg(2960, "א")})
        relay_group.waiting_keep(r, {"eid": "5-0", "chat_id": GROUP, "msg": 2960, "sender": "ED", "line": line,
                                     "text": "א", "recorded": False, "at": 1.0})
        saved = os.environ.get("STATE_FILE")
        os.environ["STATE_FILE"] = os.path.join(tempfile.mkdtemp(), "last-id")
        try:
            relay_group.write_state(os.environ["STATE_FILE"], "4-0")
            run = Run(r, [new("4-0", 2959, "קודמת"), new("5-0", 2960, "א")], refuse_first(0)).go()
        finally:
            os.environ["STATE_FILE"] = saved
        self.assertEqual(len(run.sent), 1)
        self.assertEqual(run.sent[0].count("TG: ED "), 1)

    def test_the_door_took_them_and_redis_was_lost_before_it_forgot_them(self):
        # delivered, then the connection goes: they are not offered again by this run, and forgotten at its next pass
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 2960, "א")], refuse_first(0), lose_once=[("HDEL", relay_group.WAITING)]).go()
        self.assertEqual(len(run.sent), 1)
        self.assertEqual(r.h.get(relay_group.WAITING), {}, "forgotten once redis answered again")

    def test_the_sweep_waits_while_his_own_messages_wait(self):
        # one waits from the first pass on (left by the last run), and the door refuses it throughout
        r = test_desk.FakeRedis()
        relay_group.waiting_keep(r, {"eid": "1-0", "chat_id": GROUP, "msg": 2960, "sender": "ED", "text": "א",
                                     "line": "TG: ED 12:20 UTC msg 2960 א", "recorded": False, "at": 1.0})
        swept = []
        orig = relay_group.sweep
        relay_group.sweep = lambda *a, **k: (swept.append(1), ("0 open", False))[1]

        def door(text):
            # a moment really passes at each offer (sleep is the harness's no-op): the sweep's window — a millionth of
            # a second here — is over at the next pass on any clock, a coarse one too
            t0 = time.perf_counter()
            while time.perf_counter() - t0 < 0.03:
                pass
            raise ConnectionError(EIO)
        try:
            run = Run(r, [], door)
            orig_main, me = relay_group.main, run
            relay_group.main = lambda argv: orig_main(["relay", "--session", "s1", "--sweep", "0.000001", "--chat",
                                                       "Bina Solutions Main"])
            try:
                run.go()
            finally:
                relay_group.main = orig_main
        finally:
            relay_group.sweep = orig
        self.assertEqual(swept, [], "the session's idle moment is his messages' first")
        self.assertTrue(any("go first" in line for line in run.logged), run.logged[-5:])

    def test_an_edit_while_it_waits_goes_on_with_his_words_as_they_are_now(self):
        r = test_desk.FakeRedis()
        stream = [new("1-0", 2986, "יש לי את המצלמה הזאת"), edited("2-0", 2986, "יש לי את המצלמה הזאת, בבית")]
        run = Run(r, stream, refuse_first(2)).go()
        self.assertEqual(len(run.sent), 1)
        self.assertIn("בבית", run.sent[0])
        self.assertEqual(run.sent[0].count("msg 2986"), 1)

    def test_an_edit_that_names_a_model_is_routed_and_waits_no_more(self):
        r = test_desk.FakeRedis()
        routed_to = []
        fake = types.SimpleNamespace(
            parse=lambda data: None, kept_out=lambda r_, data: None,
            routed=lambda data, ctx: str(data.get("text") or "").startswith("@ds"),
            take=lambda r_, ev, line, ctx: (routed_to.append((ev["data"]["message_id"], line)) or
                                            {"deliver": False, "mark": "👨‍💻"})
            if str(ev["data"].get("text") or "").startswith("@ds") else None,
            route=types.SimpleNamespace(held=lambda r_, data: False))
        marks = []
        ctx = types.SimpleNamespace(redis_fn=lambda: r, bot=types.SimpleNamespace(
            mark=lambda chat, mid, mark: marks.append((mid, mark))))
        stream = [new("1-0", 2986, "יש לי את המצלמה הזאת"), edited("2-0", 2986, "@ds יש לי את המצלמה הזאת")]
        run = Run(r, stream, always(), commands=fake, ctx=ctx).go()
        self.assertEqual([m for m, _ in routed_to], [2986], "the edit sent it to the model he named")
        self.assertIn("@ds", routed_to[0][1])
        self.assertEqual(r.h.get(relay_group.WAITING), {}, "and the door is offered it no more")
        self.assertEqual(run.sent, [])
        self.assertIn((2986, "👨‍💻"), marks)


class Helpers(unittest.TestCase):

    def test_what_waits_is_read_oldest_first_and_a_broken_entry_is_skipped(self):
        r = test_desk.FakeRedis()
        for eid, mid in (("1796300413042-0", 2960), ("1796303348833-0", 2970), ("999-0", 2959)):
            relay_group.waiting_keep(r, {"eid": eid, "chat_id": GROUP, "msg": mid, "line": "TG: ED msg %s" % mid})
        r.h[relay_group.WAITING]["x:1"] = "{not json"
        self.assertEqual([i["msg"] for i in relay_group.waiting_load(r)], [2959, 2960, 2970])
        self.assertEqual(r.ttl[relay_group.WAITING], relay_group.WAITING_TTL)

    def test_a_redis_that_refuses_says_so_and_a_lost_one_is_raised(self):
        full = test_desk.FakeRedis(refuse_writes=True)
        self.assertFalse(relay_group.waiting_keep(full, {"eid": "1-0", "chat_id": GROUP, "msg": 1, "line": "x"}))
        self.assertTrue(relay_group.waiting_keep(test_desk.FakeRedis(), {"eid": "1-0", "chat_id": GROUP, "msg": 1,
                                                                         "line": "x"}))
        lost = test_desk.FakeRedis(lose_socket=True)
        with self.assertRaises(ConnectionError):
            relay_group.waiting_keep(lost, {"eid": "1-0", "chat_id": GROUP, "msg": 1, "line": "x"})
        with self.assertRaises(ConnectionError):
            relay_group.waiting_load(lost)
        self.assertEqual(len(relay_group.waiting_drop(lost, [{"chat_id": GROUP, "msg": 1}])), 1, "asked again later")

    def test_what_waits_is_never_taken_as_nothing_from_a_redis_that_does_not_answer(self):
        class Loading(test_desk.FakeRedis):
            def cmd(self, op, *a):
                if op == "HGETALL":
                    raise ConnectionError("redis refused: LOADING Redis is loading the dataset in memory")
                return super().cmd(op, *a)
        with self.assertRaises(ConnectionError):
            relay_group.waiting_load(Loading())

    def test_the_bots_opening_read_late_does_not_take_the_answer_out_of_the_groups_memory(self):
        r = test_desk.FakeRedis()
        bots = set(relay_group.DEFAULT_BOT_NAMES)
        answer = "הנה מה שמצאתי ומה שתיקנתי — ומה שעוד לא."
        desk.remember(r, {"chat_id": GROUP, "message_id": 2989, "sender": "Azaria", "text": answer}, T0)
        echo = {"type": "message.new", "at": T0, "data": {"chat_id": GROUP, "message_id": 2989, "sender": "Azaria",
                                                          "text": "אבד", "reply_to": 2988}}
        relay_group.note_group_message(r, echo, bots)
        self.assertEqual(desk.recall(r, GROUP, 2989)["text"], answer)
        first = {"type": "message.new", "at": T0, "data": {"chat_id": GROUP, "message_id": 2991, "sender": "Azaria",
                                                           "text": "אני", "reply_to": 2990}}
        relay_group.note_group_message(r, first, bots)
        self.assertEqual(desk.recall(r, GROUP, 2991)["text"], "אני", "a reply nothing is known of is remembered as said")



class ToldDespiteRenewals(unittest.TestCase):
    """DGO-3498: the group was told ONLY when ans.unproven was 0 — a renewal that had happened and taken nothing made
    hand_on mark the message «told» without telling anyone, and on this HP the board's error is not posted either."""

    LEFT = ('the agent door did not take the message: HTTP 409 {"error":"pending-x\'s start ended «left-in-composer» '
            'and may have been delivered","code":"no-session"} "code":"no-session"')

    def test_a_stuck_answerer_with_an_unproven_renewal_still_tells_the_group(self):
        r = test_desk.FakeRedis()
        run = Run(r, [new("1-0", 4942, "א")], always(self.LEFT), passes=2, due=True,
                  session_file="s1\ns1\n2\n").go()
        self.assertTrue(run.told, "the group was told although the renewal before it had taken nothing")

if __name__ == "__main__":
    unittest.main(verbosity=1)
