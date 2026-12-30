#!/usr/bin/env python3
"""test_goes_on — a routed turn that still works when the route's time ends is followed on, never stopped by the clock
(DGO-3990).

The owner, 2026-12-22: «claude/claude-opus-5-5 לא סיים תוך 180 דקות, ועצרתי אותו. ההודעה לא הועברה למודל אחר.» — «גם הבאג
הזה». That day msg 7139 waited 52 min behind another answer, worked 128 min, and was cancelled mid-work at 15:17:48Z;
msg 7114 the same after 156 min. WAIT_S was the whole rule, and its clock started when the message arrived.

Three kinds of case: the rule's own parts on a clock the test moves (Working, Asked, Follow, GoesOn, InLine, Stopped);
and the whole route on its own thread and a real clock, its time a third of a second (Wired) — the four places that
ask the question, each proved to be wired: without them every case above still passes (the second reader's mutations).
A case that would never end fails instead: the clock's pauses and the session's calls are counted.

    python3 -m unittest test_goes_on      (from this folder)
"""
import datetime
import json
import os
import sys
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands  # noqa: E402
import desk  # noqa: E402
import lanes  # noqa: E402
import route  # noqa: E402
from test_desk import GROUP  # noqa: E402
from test_route import Bot, Ctx, Live, Redis, answered, ev, fresh, record, soon  # noqa: E402

T0 = 1_800_000_000.0
HOUR = 3600.0
PICK = {"provider": "claude", "model": "claude-opus-5-5"}
NAME = "claude/claude-opus-5-5"
CANCEL = ("POST", "/v1/sessions/s/cancel")
ROW = ("GET", "/v1/sessions/s")


class Runaway(BaseException):
    """A case that would never end. Not an Exception: follow() takes those for a look that failed, and asks again."""


def iso(t: float) -> str:
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Session:
    """A session as its driver shows it: its turn runs until `ends`, its log's newest event is from `acts_until` at
    the latest (a turn that stands still writes nothing more), `waiting` says a dialog of the app holds it, and the
    first `silent` questions about its row get no answer (a call that timed out). `cost`: the seconds each call
    takes on the test's clock — a turn can end while the look before it is still on its way."""

    def __init__(self, t, ends=None, acts_until=None, waiting=None, timed=True, silent=0, silent_from=None, cost=0.0):
        self.t, self.ends, self.acts_until, self.waiting, self.timed = t, ends, acts_until, waiting, timed
        self.silent, self.silent_from, self.cost, self.calls = silent, silent_from, cost, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path))
        if len(self.calls) > 20000:
            raise Runaway("asked %d times: a loop with no wait in it" % len(self.calls))
        now = self.t["now"]
        self.t["now"] += self.cost
        done = self.ends is not None and now >= self.ends
        if method == "POST":
            return {}
        if "/messages" in path:
            if done:
                return {"events": answered("בוצע.")}
            at = now - 5 if self.acts_until is None else min(now - 5, self.acts_until)
            step = {"type": "step.end", "at": iso(at)} if self.timed else {"type": "step.end"}
            return {"events": [{"type": "turn.start", "turn": 1}, {"type": "user", "text": "…"}, step]}
        if self.silent and (self.silent_from is None or now >= self.silent_from):
            self.silent -= 1
            raise ConnectionError("the agent door: timed out")
        return {"id": "s", "running": not done, "queue": 0, "waiting_for": self.waiting}


class Seen(Redis):
    """…and every command as it was sent: a lease's own words (no NX, its EX) are what is asserted."""

    def __init__(self):
        super().__init__()
        self.cmds = []

    def cmd(self, op, *a):
        self.cmds.append((op,) + a)
        return super().cmd(op, *a)


class Timed(unittest.TestCase):
    def setUp(self):
        self.saved = (route.POLL_S, route.WAIT_S, route.STALL_S)
        route.POLL_S, route.WAIT_S, route.STALL_S = 60.0, 3 * HOUR, HOUR
        self.t, self.pauses = {"now": T0}, 0

    def tearDown(self):
        route.POLL_S, route.WAIT_S, route.STALL_S = self.saved

    def clock(self):
        return self.t["now"]

    def pause(self, s):
        self.pauses += 1
        if self.pauses > 3000:
            raise Runaway("%d pauses, and it did not end" % self.pauses)
        self.t["now"] += s

    def follow(self, door, more=None):
        return route.follow(door, "s", T0 + route.WAIT_S, clock=self.clock, pause=self.pause, more=more)

    def question(self, door, asked=None):
        """goes_on's rule without its writes: a new end while the session works — and a driver that does not answer
        is raised, as working() raises it."""
        def more():
            if asked is not None:
                asked.append(self.t["now"])
            return self.t["now"] + route.WAIT_S if route.working(door, "s", self.clock) else None
        return more


class Working(Timed):
    def test_a_turn_that_runs_and_acted_lately_still_works(self):
        self.assertTrue(route.working(Session(self.t), "s", self.clock))

    def test_what_does_not_work(self):
        self.t["now"] = T0 + 5 * HOUR
        cases = {"its turn has ended": Session(self.t, ends=T0),
                 "its newest event is older than STALL_S": Session(self.t, acts_until=T0 + 3.9 * HOUR),
                 "a dialog of the app holds it": Session(self.t, waiting="permission prompt"),
                 "its events carry no time": Session(self.t, timed=False)}
        for why, door in cases.items():
            with self.subTest(why=why):
                self.assertFalse(route.working(door, "s", self.clock))
        self.assertTrue(route.working(Session(self.t, acts_until=T0 + 4.1 * HOUR), "s", self.clock), "54 min: inside STALL_S")

    def test_a_time_ahead_of_the_clock_is_no_evidence_that_it_works(self):
        # «younger than STALL_S» was true of ANY time in the future: a log stamped by another clock read as a turn
        # that works for ever (test_flight's own session, stamped 2026 under a clock at 1000 s, was followed without end)
        def stamped(ahead):
            def door(method, path, body=None):
                if "/messages" in path:
                    return {"events": [{"type": "step.end", "at": iso(self.t["now"] + ahead)}]}
                return {"id": "s", "running": True}
            return door
        self.assertFalse(route.working(stamped(6 * HOUR), "s", self.clock))
        self.assertTrue(route.working(stamped(route.SKEW_S - 60), "s", self.clock), "two clocks a few minutes apart")

    def test_a_driver_that_does_not_answer_is_raised_never_read_as_standing_still(self):
        with self.assertRaises(ConnectionError):
            route.working(Session(self.t, silent=1), "s", self.clock)

    def driver(self, row=None, last=None):
        """A driver whose session row and newest event are what the case says; `door.asked`, every path it was asked."""
        def door(method, path, body=None):
            door.asked.append(path)
            if "/messages" in path:
                return {"events": [{"type": "step.end", "at": iso(last)}] if last is not None else [{"type": "step.end"}]}
            if not path.startswith("/v1/sessions/"):
                return {"max_turns": 4, "active": 1, "queued": 0}      # its health, as Azaria's app passes it on
            return dict({"id": "s", "running": True}, **(row or {}))
        door.asked = []
        return door

    def test_a_dialog_that_just_opened_is_no_standstill_and_says_when_it_becomes_one(self):
        # the reader of 96d603664: `waiting_for` of any age read as «stands still» — a permission prompt that opened
        # seconds before the route's time cancelled hours of work
        self.t["now"] = T0 + 3 * HOUR
        opened, held = T0 + 3 * HOUR - 20, []
        young = self.driver({"waiting_for": "permission prompt", "waiting_since": iso(opened)})
        self.assertTrue(route.working(young, "s", self.clock, held=held))
        self.assertEqual(held, [opened + route.STALL_S], "followed to the moment the dialog is a standstill")
        old = self.driver({"waiting_for": "permission prompt", "waiting_since": iso(T0 + 1.9 * HOUR)})
        self.assertFalse(route.working(old, "s", self.clock), "66 minutes at a dialog nobody answered")
        self.assertFalse(route.working(self.driver({"waiting_for": "x", "waiting_since": "?"}), "s", self.clock))

    def test_the_drivers_own_word_on_a_hung_turn_is_trusted_before_the_logs_tail(self):
        # bina-claude counts a sub-agent's writes as the turn's steps (server.mjs watchHung) and gives no event for
        # them: the tail is silent while a sub-agent works for an hour
        self.t["now"] = T0 + 5 * HOUR
        tail = T0 + 3 * HOUR                                                  # two hours old
        self.assertTrue(route.working(self.driver({"hung": {"since": iso(T0 + 4.5 * HOUR)}}, tail), "s", self.clock),
                        "its last step, sub-agents counted, is half an hour old")
        self.assertFalse(route.working(self.driver({"hung": {"since": iso(T0 + 3.5 * HOUR)}}, T0 + 5 * HOUR - 5),
                                       "s", self.clock), "no step for 90 minutes, whatever the tail's newest line")

    def test_an_old_tail_is_put_to_the_drivers_own_watch_read_off_the_row(self):
        # the reader of this round: the rule first read the driver's /v1/health for its list of hung turns — a list
        # the route never receives (the door it asks is Azaria's app, which passes on the health's counts only). So a
        # Claude turn whose sub-agent worked for over an hour was still stopped. The row is passed on as written
        self.t["now"] = T0 + 5 * HOUR
        tail = T0 + 3 * HOUR                                                  # two hours with no event of its own
        watched = self.driver({"preset": "claude-desktop"}, tail)
        self.assertTrue(route.working(watched, "s", self.clock),
                        "its driver watches it, sub-agents counted, and wrote no `hung` on its row: it moves")
        self.assertEqual([p for p in watched.asked if not p.startswith("/v1/sessions/")], [],
                         "decided by the row: the health is not asked")
        self.assertFalse(route.working(self.driver({"preset": "azaria"}, tail), "s", self.clock),
                         "a driver that watches nothing is judged by its tail, as before")
        self.assertFalse(route.working(self.driver(last=tail), "s", self.clock), "…and so is a row that names no preset")
        self.assertFalse(route.working(self.driver({"preset": "claude-desktop"}), "s", self.clock),
                         "events with no time are no evidence that the turn ever acted, whoever watches it")
        self.assertFalse(route.working(self.driver({"preset": "claude-desktop", "hung": {"since": iso(T0 + 3.5 * HOUR)}},
                                                   tail), "s", self.clock), "the watch's own word comes first")

    def test_a_busy_file_a_killed_process_left_is_no_turn(self):
        # the reader: the driver's watch skips it (deadFile), so it carries no `hung` and would be followed for ever,
        # «עדיין עובד … לא עצרתי אותו» said every three hours of a process that is gone
        self.t["now"] = T0 + 3 * HOUR
        gone = self.driver({"preset": "claude-desktop", "process_gone": True}, T0 + 3 * HOUR - 5)
        self.assertFalse(route.working(gone, "s", self.clock))


class Asked(Timed):
    def test_an_answer_is_given_as_it_is(self):
        self.assertEqual(route.Asking(lambda: T0 + 9, self.clock)(), T0 + 9)
        self.assertIsNone(route.Asking(lambda: None, self.clock)())
        self.assertIsNone(route.Asking(lambda: 0, self.clock)())

    def test_no_answer_is_asked_again_for_a_while_and_only_then_the_clock_decides(self):
        def silent():
            raise ConnectionError("the agent door: timed out")
        ask, ends = route.Asking(silent, self.clock, "session s"), []
        while True:
            got = ask()
            if got is None:
                break
            ends.append(got - self.t["now"])
            self.pause(route.ASK_AGAIN_S)
        self.assertEqual(set(ends), {route.ASK_AGAIN_S}, "each time: a short end of its own, so that it is asked again")
        self.assertEqual(len(ends), route.ASK_FOR_S // route.ASK_AGAIN_S)
        self.assertEqual(self.t["now"] - T0, route.ASK_FOR_S, "…and after that long with no answer, the clock's")

    def test_an_answer_in_between_starts_the_count_again(self):
        answers = iter([ConnectionError("x")] * 7 + [T0 + 5 * HOUR] + [ConnectionError("x")] * 7)

        def more():
            got = next(answers)
            if isinstance(got, Exception):
                raise got
            return got
        ask = route.Asking(more, self.clock)
        for _ in range(15):
            self.assertIsNotNone(ask())
            self.pause(route.ASK_AGAIN_S)

    def test_what_holds_the_request_outlives_the_asking(self):
        # TEST CHANGED with the rule (the reader of 96d603664): it was «ASK_FOR_S + 240 < SLACK_S», eight minutes of
        # asking inside one slack. A driver that does not answer is now asked for as long as a turn nobody saw move is
        # given, and each question that had no answer writes the holds again, SLACK_S from then (GoesOn below): what
        # must fit inside one slack is the way from one renewal to the next — the two calls of a question (the row,
        # the log's tail), each up to 240 s (run.py's own timeout), and the wait before the next
        self.assertLess(route.ASK_AGAIN_S + 2 * 240, route.SLACK_S)
        self.assertGreaterEqual(route.ASK_FOR_S, HOUR, "not asked for a shorter time than a standstill is")


class Follow(Timed):
    def test_a_turn_that_still_works_at_the_end_of_its_time_is_followed_to_its_answer(self):
        door, asked = Session(self.t, ends=T0 + 5 * HOUR), []            # five hours of real work
        self.assertEqual(self.follow(door, self.question(door, asked)), ("answer", "בוצע."))
        self.assertEqual(asked, [T0 + 3 * HOUR], "asked once, when its first time ended")
        self.assertNotIn(CANCEL, door.calls)

    def test_a_turn_that_stands_still_is_late_with_the_minutes_it_ran(self):
        door, asked = Session(self.t, acts_until=T0 + 3.5 * HOUR), []    # it wrote its last step half an hour past 3 h
        kind, ran = self.follow(door, self.question(door, asked))
        self.assertEqual(kind, "late")
        self.assertEqual(asked, [T0 + 3 * HOUR, T0 + 6 * HOUR], "followed on once, then found standing still")
        self.assertEqual(ran, 360)

    def test_with_nobody_to_ask_the_clock_decides_as_it_always_did(self):
        door = Session(self.t)
        self.assertEqual(self.follow(door), ("late", ""))
        self.assertEqual(self.t["now"], T0 + 3 * HOUR)
        self.assertEqual(door.calls.count(ROW), 180, "one look a minute, and none added at the end")

    def test_one_question_the_driver_did_not_answer_never_stops_a_working_turn(self):
        # the second reader's probe: the turn works and ends two hours later; the one call of the question times out.
        # Before: ("late", "") — cancelled, «לא סיים תוך 180 דקות, ועצרתי אותו». Two calls get no answer here: the
        # look at that minute, and the question after it
        door, asked = Session(self.t, ends=T0 + 5 * HOUR, silent=2, silent_from=T0 + 3 * HOUR), []
        self.assertEqual(self.follow(door, self.question(door, asked)), ("answer", "בוצע."))
        self.assertEqual(asked, [T0 + 3 * HOUR, T0 + 3 * HOUR + route.ASK_AGAIN_S], "asked again a minute later")

    def test_a_driver_silent_for_the_whole_asking_time_leaves_it_to_the_clock(self):
        asked = []

        def more():
            asked.append(self.t["now"])
            raise ConnectionError("the agent door: timed out")
        kind, ran = self.follow(Session(self.t), more)
        self.assertEqual((kind, ran), ("late", 180 + route.ASK_FOR_S // 60), "the minutes it really ran")
        self.assertEqual(len(asked), route.ASK_FOR_S // route.ASK_AGAIN_S + 1)

    def test_the_last_look_is_one_look_whatever_the_clock_reads_after_it(self):
        # the reader of 96d603664: a clock set back while the question was asked left the loop running with no pause
        # in it — 5000 calls to the driver in his probe
        door, asked = Session(self.t, acts_until=T0), []

        def more():
            asked.append(self.t["now"])
            self.t["now"] -= 30
            return None
        self.assertEqual(self.follow(door, more)[0], "late")
        self.assertEqual(len(asked), 1)

    def test_a_route_whose_end_was_moved_before_it_was_followed_says_the_minutes_since_his_message(self):
        # its place in the line was kept to six hours (wait_on), its own turn then stood still: «לא סיים תוך 180 דקות»
        # was said of a message that had waited 360 (the reader)
        door = Session(self.t, acts_until=T0 + HOUR)
        self.t["now"] = T0 + 5 * HOUR
        kind, ran = route.follow(door, "s", T0 + 6 * HOUR, clock=self.clock, pause=self.pause,
                                 more=self.question(door), began=T0)
        self.assertEqual((kind, ran), ("late", 360))

    def test_a_turn_that_ended_since_the_look_before_is_its_answer_never_late(self):
        # each call takes 20 s here, so a look is 40 s and comes every 100: the last one began at 2 h 59 m 20 s and saw
        # the turn running; it ended ten seconds before its time. The question finds no turn — and one last look reads
        # its answer. Without it: «late», cancelled, its answer never posted
        door = Session(self.t, ends=T0 + 3 * HOUR - 10, cost=20.0)
        self.assertEqual(self.follow(door, self.question(door)), ("answer", "בוצע."))
        self.assertEqual(self.t["now"] - T0, 3 * HOUR + 60, "read at once: the question's call and the look's two")


class GoesOn(Timed):
    def setUp(self):
        super().setUp()
        self.r, self.bot = Seen(), Bot()
        self.data = record(self.r, 7139, "@claude/claude-opus-5-5 חייב שברמת המוצר ברירת מחדל מתחיל אקסטרה")["data"]
        self.key = "%s:%s" % (GROUP, 7139)

    def flight(self):
        return json.loads(self.r.cmd("HGET", route.FLIGHT, self.key))

    def said(self):
        return [x[1] for x in self.bot.said]

    def promises(self):
        return [p for p in desk.load(self.r, GROUP, 7139).get("promises") or [] if not p.get("kept")]

    def on(self, door, ctx=None):
        return route.goes_on(ctx or Ctx(self.r, door, self.bot), door, self.data, NAME, PICK, "s", T0, self.clock)

    def test_a_working_turn_gets_another_period_and_the_group_is_told_once_for_it(self):
        door = Session(self.t)
        ctx = Ctx(self.r, door, self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + route.WAIT_S, after=4, came=T0)
        began = self.flight()["at"]
        self.t["now"] = T0 + 3 * HOUR
        until = self.on(door, ctx)
        self.assertEqual(until, T0 + 6 * HOUR)
        self.assertEqual((self.flight()["until"], self.flight()["at"], self.flight()["after"], self.flight()["came"]),
                         (until, began, 4, T0), "the flight record's end moves; the rest stays as it was written")
        self.assertEqual(len(self.said()), 1)
        self.assertIn("עדיין עובד אחרי 180 דקות", self.said()[0])
        self.assertIn("לא עצרתי אותו", self.said()[0])
        self.assertNotIn(CANCEL, door.calls)
        # asked again for the same period (a run after a restart): followed on, and not said a second time
        self.assertEqual(self.on(door, ctx), T0 + 6 * HOUR)
        self.assertEqual(len(self.said()), 1)
        # TEST CHANGED with the rule (DGO-3990's own, 2026-12-29: 14 such lines in one night): it was said again at every
        # end of its time. Now it is followed on in silence for the rest of the day…
        for h in range(6, 24, 3):
            self.t["now"] = T0 + h * HOUR
            self.assertEqual(self.on(door, ctx), T0 + (h + 3) * HOUR)
        self.assertEqual(len(self.said()), 1)
        # …and after a whole day it is said again, in hours
        self.t["now"] = T0 + 24 * HOUR
        self.assertEqual(self.on(door, ctx), T0 + 27 * HOUR)
        self.assertEqual(len(self.said()), 2)
        self.assertIn("עדיין עובד אחרי 24 שעות", self.said()[1])

    def test_what_holds_the_request_is_written_again_past_the_new_end(self):
        self.t["now"] = T0 + 3 * HOUR
        self.r.cmd("SET", route.LEASE % (GROUP, 7139), "the first route's", "NX", "EX", 1)   # about to run out
        until = self.on(Session(self.t))
        lease = [c for c in self.r.cmds if c[:2] == ("SET", route.LEASE % (GROUP, 7139))][-1]
        self.assertNotIn("NX", lease, "written over the one that runs out: an NX would leave that one to end")
        self.assertEqual(lease[-2:], ("EX", int(route.WAIT_S) + route.SLACK_S))
        held = json.loads(self.r.h[lanes.REST][self.key])
        self.assertEqual((held["until"], held.get("hold")), (until + route.SLACK_S, True),
                         "no lane takes it while its session works — nor in the minutes the next question takes")
        (mine,) = self.promises()
        self.assertTrue(mine["what"].startswith(route.ROUTED))
        self.assertEqual(desk.load(self.r, GROUP, 7139).get("routed"), NAME)

    def test_the_routes_own_promise_moves_and_one_made_since_stands_as_it_was_said(self):
        self.t["now"] = T0 + 3 * HOUR
        door = Session(self.t)
        self.on(door)
        first = dict(self.promises()[0])
        self.t["now"] = T0 + 6 * HOUR
        self.on(door)
        (moved,) = self.promises()
        self.assertEqual((moved["what"], moved["at"]), (first["what"], first["at"]), "the same promise, not a second")
        # the session promises something of its own («desk promise»): the newest word on the request
        desk.store(self.r, desk.promise(desk.load(self.r, GROUP, 7139), "אחזור עם הדוח עד הערב", hours=2, by="worker s"))
        theirs = dict(self.promises()[-1])
        self.t["now"] = T0 + 9 * HOUR
        self.on(door)
        open_now = [p for p in self.promises() if not p.get("superseded")]
        self.assertEqual(open_now, [theirs], "never superseded by a second line of the route's")
        self.assertEqual(json.loads(self.r.h[lanes.REST][self.key])["until"], T0 + 12 * HOUR + route.SLACK_S,
                         "…while the lanes' hold moves as before")

    def test_a_turn_that_stands_still_gets_nothing_and_nothing_is_written_or_said(self):
        self.t["now"] = T0 + 3 * HOUR
        self.assertIsNone(self.on(Session(self.t, acts_until=T0 + 1.5 * HOUR)))
        self.assertEqual(self.said(), [])
        self.assertFalse(self.r.cmd("GET", route.LEASE % (GROUP, 7139)))
        self.assertNotIn(lanes.REST, self.r.h)

    def test_a_driver_that_does_not_answer_is_the_callers_to_ask_again_and_what_holds_the_request_is_kept(self):
        # TEST CHANGED with the rule (the reader of 96d603664): it asserted that nothing was WRITTEN. With every call
        # taking its 240 s the holds then ended before the asking did — a lane's second worker on a request whose turn
        # nobody could read. Nothing is said, and the flight record's end does not move; the lease and the lanes' hold
        # are written again, SLACK_S from this question
        ctx = Ctx(self.r, Session(self.t), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + route.WAIT_S, came=T0)
        self.t["now"] = T0 + 3 * HOUR
        with self.assertRaises(ConnectionError):
            self.on(Session(self.t, silent=1), ctx)
        self.assertEqual(self.said(), [])
        self.assertEqual(self.flight()["until"], T0 + route.WAIT_S, "no new end for a turn nobody read")
        lease = [c for c in self.r.cmds if c[:2] == ("SET", route.LEASE % (GROUP, 7139))][-1]
        self.assertEqual(lease[-2:], ("EX", route.SLACK_S))
        self.assertEqual(json.loads(self.r.h[lanes.REST][self.key])["until"], T0 + 3 * HOUR + route.SLACK_S)

    def test_a_turn_held_at_a_dialog_that_just_opened_is_followed_until_that_dialog_is_a_standstill(self):
        self.t["now"] = T0 + 3 * HOUR
        opened = T0 + 3 * HOUR - 600

        def door(method, path, body=None):
            return {"id": "s", "running": True, "waiting_for": "permission prompt", "waiting_since": iso(opened)}
        until = self.on(door)
        self.assertEqual(until, opened + route.STALL_S, "fifty minutes more: not a whole WAIT_S for a person's answer")
        self.assertEqual(self.said(), [], "«עדיין עובד» is not its line: the group was told of the dialog")
        self.assertEqual(json.loads(self.r.h[lanes.REST][self.key])["until"], until + route.SLACK_S)
        self.t["now"] = until
        self.assertIsNone(self.on(door), "an hour at a dialog nobody answered: it stands still")

    def test_a_dialog_seconds_from_being_a_standstill_is_still_followed_one_asking_more(self):
        self.t["now"] = T0 + 3 * HOUR
        opened = T0 + 3 * HOUR - route.STALL_S + 10          # ten seconds from a standstill

        def door(method, path, body=None):
            return {"id": "s", "running": True, "waiting_for": "permission prompt", "waiting_since": iso(opened)}
        self.assertEqual(self.on(door), T0 + 3 * HOUR + route.ASK_AGAIN_S, "never a question again within the same second")

    def test_a_message_that_waits_behind_a_turn_held_at_a_dialog_is_told_that_it_waits(self):
        # the fourth reader: for any dialog nothing was said, and the log read «the group was told of the dialog» —
        # tell_prompt tells only a permission prompt of the turn's own message; his message behind it waited unsaid
        self.t["now"] = T0 + 3 * HOUR

        def door(method, path, body=None):
            return {"id": "s", "running": True, "waiting_for": "a question", "waiting_since": iso(T0 + 3 * HOUR - 60)}
        until = route.goes_on(Ctx(self.r, door, self.bot), door, self.data, NAME, PICK, "s", T0, self.clock,
                              words="waits_on")
        self.assertEqual(until, T0 + 3 * HOUR - 60 + route.STALL_S)
        (said,) = self.said()
        self.assertIn("מחכה לתורה", said)

    def test_the_routes_promise_moves_to_the_new_end(self):
        # the reader's mutation: with the promise's `due` left where it was, every case still passed
        door = Session(self.t)
        ctx = Ctx(self.r, door, self.bot)
        route.hold(ctx, self.data, NAME, self.clock() + 600, self.clock)          # the route's own promise: ten minutes
        first = dict(self.promises()[0])
        self.on(door, ctx)
        (moved,) = self.promises()
        self.assertEqual(moved["what"], first["what"])
        self.assertGreater(route._when(moved["due"]) - route._when(first["due"]), 2 * HOUR)

    def test_a_promise_that_ended_is_not_moved_and_the_lanes_hold_is_written_whatever_the_record_holds(self):
        door = Session(self.t)
        ctx = Ctx(self.r, door, self.bot)
        route.hold(ctx, self.data, NAME, self.clock() + 600, self.clock)
        route.release(ctx, self.data, self.clock)                                 # its promise ENDED
        self.on(door, ctx)
        live = [p for p in desk.load(self.r, GROUP, 7139).get("promises") or [] if not (p.get("kept") or p.get("ended"))]
        self.assertEqual(len(live), 1, "a promise of its own, open: an ended one is nobody's word")
        # …and a record whose promises nobody can read still gets its hold in the lanes
        rec = desk.load(self.r, GROUP, 7139)
        rec["promises"] = 7
        desk.store(self.r, rec)
        self.r.h.pop(lanes.REST, None)
        self.t["now"] = T0 + 3 * HOUR
        until = self.on(door, ctx)
        self.assertEqual(json.loads(self.r.h[lanes.REST][self.key])["until"], until + route.SLACK_S)

    def test_a_line_that_did_not_go_out_is_the_next_questions_to_say(self):
        self.t["now"] = T0 + 3 * HOUR
        door = Session(self.t)
        self.bot.down = True
        self.assertEqual(self.on(door), T0 + 6 * HOUR, "followed on all the same")
        self.bot.down = False
        self.on(door)
        self.assertEqual(len(self.said()), 1)

    def test_with_a_short_time_it_is_never_said_more_often_than_once_a_day(self):
        route.WAIT_S = 30.0
        door = Session(self.t)
        for _ in range(20):                                # ten minutes, asked every half minute
            self.pause(30)
            self.on(door)
        self.assertEqual(len(self.said()), 1)
        self.t["now"] = T0 + route.SAY_ON_EVERY_S + 1
        self.on(door)
        self.assertEqual(len(self.said()), 2)

    def test_the_lines_are_said_in_english_too(self):
        for key in ("goes_on", "waits_on"):
            he, en = route.WORDS["he"][key], route.WORDS["en"][key]
            self.assertEqual((he.count("%s"), he.count("%d"), en.count("%s"), en.count("%d")), (2, 0, 2, 0), key)

    def test_a_route_adopted_after_a_restart_counts_from_when_his_message_came(self):
        # the flight record's `until` has moved once (flight_more); the run that takes it up must not count the
        # minutes from WAIT_S before that — `began` carries when the route began
        door = Session(self.t, acts_until=T0 + 6.5 * HOUR)
        self.t["now"] = T0 + 4 * HOUR                       # the relay came back four hours in
        kind, ran = route.follow(door, "s", T0 + 6 * HOUR, clock=self.clock, pause=self.pause,
                                 more=self.question(door), began=T0)
        self.assertEqual((kind, ran), ("late", 540))

    def test_a_route_followed_on_is_still_taken_up_again_after_its_drivers_error(self):
        # _resume measured its patience against the end the route began with: an attempt its driver broke after a
        # follow-on was then the last one, and the route stayed in flight with nobody following it (the second reader)
        ctx = Ctx(self.r, Session(self.t), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + 3 * HOUR, came=T0)
        ends = []

        def once(ctx, item, clock, pause, me, deadline, carried):
            ends.append(deadline)
            if len(ends) == 1:
                carried["until"] = T0 + 6 * HOUR          # followed on at three hours, to a later end …
                self.t["now"] = T0 + 4 * HOUR             # … and an hour into that its driver broke the attempt
                return True
            return False
        with unittest.mock.patch.object(route, "_resume_once", once):
            route._resume(ctx, self.flight(), self.clock, self.pause)
        self.assertEqual(ends, [T0 + 3 * HOUR, T0 + 6 * HOUR], "taken up again, with the end it has now")

    def test_the_attempts_after_a_drivers_error_are_as_many_as_its_patience_holds(self):
        # the reader of 96d603664: the count was the first patience's (31, half an hour of them) — used up at +211 min
        # of a route followed to +360, which then stayed in flight with nobody following it and no line in the log
        ctx = Ctx(self.r, Session(self.t), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + 3 * HOUR, came=T0)
        self.t["now"] = T0 + 3 * HOUR
        tries = []

        def once(ctx, item, clock, pause, me, deadline, carried):
            tries.append(self.t["now"])
            carried["until"] = T0 + 6 * HOUR              # followed on to six hours — and its driver breaks every attempt
            return True
        with unittest.mock.patch.object(route, "_resume_once", once), \
                unittest.mock.patch.object(route, "log") as logged:
            route._resume(ctx, self.flight(), self.clock, self.pause)
        self.assertGreater(len(tries), 100)
        self.assertGreaterEqual(tries[-1], T0 + 6 * HOUR - 2 * route.RETRY_S, "taken up again to the end of its patience")
        # …and a route nobody follows any more is said, never left in silence (the fourth reader: the line was written
        # below a `return` that the usual way out took first)
        self.assertIn("stays in flight", logged.call_args_list[-1].args[0])

    def test_a_record_kept_to_a_far_end_before_the_restart_has_that_ends_attempts(self):
        # the fourth reader: the count followed only an end learned in THIS run — a record the run before had followed
        # on to +6 h, taken up at +3.5 h, had 31 attempts, the last at +4 h, with two hours of its patience left
        ctx = Ctx(self.r, Session(self.t), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + 6 * HOUR, came=T0)
        self.t["now"] = T0 + 3.5 * HOUR
        tries = []
        with unittest.mock.patch.object(route, "_resume_once", lambda *a, **k: tries.append(self.t["now"]) or True):
            route._resume(ctx, self.flight(), self.clock, self.pause)
        self.assertGreaterEqual(tries[-1], T0 + 6 * HOUR - 2 * route.RETRY_S)

    def test_an_end_its_place_in_the_line_gave_is_carried_to_the_next_attempt(self):
        # the reader's mutation: with the waited end not carried, every case still passed
        ctx = Ctx(self.r, Session(self.t, silent=10 ** 6), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + 3 * HOUR, told="msg 7139 …", came=T0)
        self.t["now"] = T0 + 3 * HOUR
        carried = {}

        def far_enough(_seconds):
            raise Runaway("the attempt is past its place in the line: enough for this case")
        with unittest.mock.patch.object(route, "wait_on", lambda *a, **k: T0 + 6 * HOUR), self.assertRaises(Runaway):
            route._resume_once(ctx, self.flight(), self.clock, far_enough, None, T0 + 3 * HOUR + 60, carried)
        self.assertEqual(carried.get("until"), T0 + 6 * HOUR)

    def test_a_route_taken_up_past_the_end_it_was_kept_with_has_its_holds_written_to_the_new_one(self):
        # the reader of 96d603664: after a restart the route's patience ran to +205 min, the lanes' hold had ended at
        # +195 and nothing wrote it again — ten minutes (thirty, when the relay was down across its time) with no lease
        # and no hold on a request whose session went on working
        ctx = Ctx(self.r, Session(self.t, silent=10 ** 6), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + 3 * HOUR, came=T0)
        self.t["now"] = T0 + 3 * HOUR - 300                # the relay comes back five minutes before its time
        deadline = self.t["now"] + route.RESUME_S

        def far_enough(_seconds):
            raise Runaway("the holds are written before its first look: enough for this case")
        with self.assertRaises(Runaway):
            route._resume_once(ctx, self.flight(), self.clock, far_enough, None, deadline, {})
        lease = [c for c in self.r.cmds if c[:2] == ("SET", route.LEASE % (GROUP, 7139))][-1]
        self.assertEqual(lease[-2:], ("EX", route.RESUME_S + route.SLACK_S))
        self.assertEqual(json.loads(self.r.h[lanes.REST][self.key])["until"], deadline + route.SLACK_S)

    def test_when_his_message_came_is_kept_apart_from_when_the_record_was_written(self):
        ctx = Ctx(self.r, Session(self.t), self.bot)
        route.flight_keep(ctx, self.data, NAME, PICK, "s", T0 + route.WAIT_S, came=T0)
        self.assertEqual(route.began_of(self.flight()), T0, "`at` is the wall clock of the write: never the route's start")
        self.assertNotEqual(self.flight()["at"], T0)
        self.assertEqual(route.began_of({"at": 9}), 9, "a record from before this: the nearest it knows")
        self.assertIsNone(route.began_of({"at": "x", "came": True}))


class InLine(Timed):
    """A reply to an answer still being written waits its turn in the session's line (its_turn). With turns followed
    past three hours, that wait is asked the same question at its end: the turn before it still works → it waits on."""

    def setUp(self):
        super().setUp()
        self.r, self.bot = Redis(), Bot()
        self.data = ev(7140, "@claude/claude-opus-5-5 ועוד דבר")["data"]
        self.sid = "s-line-%d" % id(self)
        self.ahead = route.line_up(self.sid, 7139)
        self.me = route.line_up(self.sid, 7140)
        # its_turn waits on the REAL clock for what the test's clock says is left: a case that would wait hours for a
        # turn nobody ends fails here instead of holding the folder's run
        real = route.its_turn

        def bounded(sid, me, until=None, clock=time.time, stay=False):
            left = (until - clock()) if until is not None else 0
            if left > 5 and (route._ALONE.get(sid) or [None])[0] is not me:
                raise Runaway("a wait of %d s for a turn nobody ends" % left)
            return real(sid, me, until, clock, stay)
        patched = unittest.mock.patch.object(route, "its_turn", bounded)
        patched.start()
        self.addCleanup(patched.stop)

    def tearDown(self):
        route.leave(self.sid, self.ahead)
        route.leave(self.sid, self.me)
        super().tearDown()

    def said(self):
        return [x[1] for x in self.bot.said]

    def line(self):
        with route._TURN:
            return [m[0] for m in route._ALONE.get(self.sid) or []]

    @staticmethod
    def questions(door) -> int:
        """How many times the session's row was asked for: once for each question (its log's tail and the driver's
        list of hung turns are that question's other calls)."""
        return len([c for c in door.calls if c[0] == "GET" and c[1].startswith("/v1/sessions/") and "/messages" not in c[1]])

    def wait(self, door, clock=None, until=T0 + 3 * HOUR):
        return route.wait_on(Ctx(self.r, door, self.bot), door, self.data, NAME, PICK, self.sid, self.me, until, T0,
                             clock or self.clock)

    def freed_once_said(self):
        """A clock under which the turn before it ends as soon as the wait was renewed (the line was said)."""
        def clock():
            if self.bot.said and self.ahead in (route._ALONE.get(self.sid) or []):
                route.leave(self.sid, self.ahead)
            return self.t["now"]
        return clock

    def test_while_the_turn_before_it_works_it_keeps_its_place_and_he_is_told(self):
        door = Session(self.t)
        self.t["now"] = T0 + 3 * HOUR
        until = self.wait(door, self.freed_once_said())
        self.assertEqual(until, T0 + 6 * HOUR, "its turn came, and its route has the renewed end")
        self.assertEqual(self.questions(door), 1, "asked once")
        self.assertEqual(self.line(), [7140], "first in the line now, its place kept")
        self.assertEqual(len(self.said()), 1)
        self.assertIn("מחכה לתורה כבר 180 דקות", self.said()[0])
        self.assertIn("לא נזרקה", self.said()[0])

    def test_when_the_turn_before_it_stands_still_it_leaves_the_line_as_before(self):
        # TEST CHANGED with the rule (the reader of 96d603664): it left at the first «no». It now waits one short time
        # more and asks once again first (the case below is why) — so the question is asked twice, and it leaves
        self.t["now"] = T0 + 3 * HOUR
        door = Session(self.t, acts_until=T0 + HOUR)
        with unittest.mock.patch.object(route, "ASK_AGAIN_S", 0.0):          # its one more wait is no real minute here
            self.assertIsNone(self.wait(door))
        self.assertEqual(self.questions(door), 2)
        self.assertEqual(self.line(), [7139], "it left the line: the routes after it never wait on it")
        self.assertEqual(self.said(), [])

    def test_a_turn_before_it_that_ended_a_moment_ago_is_waited_for_and_its_message_goes_in(self):
        # the reader's probe: the turn before it ended 2 s before its time and its route was not out of the line yet
        # (it posts its answer first) — «no turn runs» was read as «it stands still», and the message was never posted
        door = Session(self.t, ends=T0 + 3 * HOUR - 2)
        self.t["now"] = T0 + 3 * HOUR

        def clock():
            if self.questions(door) and self.ahead in (route._ALONE.get(self.sid) or []):
                route.leave(self.sid, self.ahead)        # the route before it leaves the line a moment after the question
            return self.t["now"]
        with unittest.mock.patch.object(route, "ASK_AGAIN_S", 0.0):
            until = self.wait(door, clock)
        self.assertIsNotNone(until, "its turn came inside the one more wait")
        self.assertEqual(self.line(), [7140])
        self.assertEqual(self.questions(door), 1)

    def test_first_in_the_line_goes_at_once_and_nothing_is_asked(self):
        route.leave(self.sid, self.ahead)
        door = Session(self.t)
        self.assertEqual(self.wait(door), T0 + 3 * HOUR)
        self.assertEqual((door.calls, self.said()), ([], []))

    def test_the_question_is_asked_only_once_its_time_is_really_up(self):
        # a wait that came back early (nothing waited for) is never a question: asked then, it would be asked in a loop
        door = Session(self.t)
        with unittest.mock.patch.object(route, "its_turn", lambda *a, **k: False):
            self.assertIsNone(self.wait(door, until=T0 + 3 * HOUR))          # the clock still says T0
        self.assertEqual((door.calls, self.said()), ([], []))
        self.assertEqual(self.line(), [7139])

    def test_a_question_the_driver_did_not_answer_is_asked_again_and_it_keeps_its_place(self):
        door = Session(self.t, silent=1)
        self.t["now"] = T0 + 3 * HOUR
        with unittest.mock.patch.object(route, "ASK_AGAIN_S", 0.0):          # its next wait is no real minute here
            until = self.wait(door, self.freed_once_said())
        self.assertEqual(until, T0 + 6 * HOUR)
        self.assertEqual(self.questions(door), 2, "the one that timed out, and the one after it")
        self.assertEqual(self.line(), [7140])
        self.assertEqual(len(self.said()), 1)

    def test_whatever_ends_the_wait_it_is_never_left_in_the_line(self):
        def broken(*a, **k):
            raise RuntimeError("anything")
        with unittest.mock.patch.object(route, "its_turn", broken), self.assertRaises(RuntimeError):
            self.wait(Session(self.t))
        self.assertEqual(self.line(), [7139], "the routes after it never wait on one that is gone")


class Stopped(Timed):
    def run_late(self, what):
        door, r, bot = Session(self.t, acts_until=T0), Redis(), Bot()
        ctx = Ctx(r, door, bot)
        data = ev(7114, "@claude/claude-opus-5-5 עבודה")["data"]
        route.conclude(ctx, data, NAME, PICK, "s", "", None, "late", what, self.clock)
        return door, [x[1] for x in bot.said]

    def test_a_turn_stopped_after_it_was_followed_on_says_the_minutes_it_really_ran(self):
        door, said = self.run_late(372)
        self.assertIn(CANCEL, door.calls, "one that stands still is stopped, as before")
        self.assertEqual(len(said), 1)
        self.assertIn("לא סיים תוך 372 דקות", said[0])

    def test_a_turn_stopped_at_its_first_time_says_that_time(self):
        _door, said = self.run_late("")
        self.assertIn("לא סיים תוך 180 דקות", said[0])
        self.assertIn("ועצרתי אותו", said[0])

    def test_a_stop_that_did_not_go_through_is_never_said_as_a_stop(self):
        # the reader of 96d603664: a driver that had not answered for the whole asking time did not take the cancel
        # either, and «ועצרתי אותו» was said of a session nobody had reached
        asked = []

        def door(method, path, body=None):
            if method == "POST":
                asked.append(path)
                raise ConnectionError("the agent door: timed out")
            return {}
        bot = Bot()
        with unittest.mock.patch.object(route, "STOP_AGAIN_S", 0.0):
            route.conclude(Ctx(Redis(), door, bot), ev(7115, "@claude/claude-opus-5-5 עבודה")["data"], NAME, PICK, "s",
                           "", None, "late", 240, self.clock)
        (said,) = [x[1] for x in bot.said]
        self.assertIn("לא סיים תוך 240 דקות, ולא הצלחתי לעצור אותו", said)
        self.assertNotIn("ועצרתי אותו", said)
        self.assertEqual(asked, ["/v1/sessions/s/cancel"] * 2, "asked twice before «could not stop it» is said")

    def test_a_stop_the_driver_refused_once_is_asked_again_and_said_as_a_stop(self):
        # the fourth reader: the driver answers a stop that met its hand busy «locked … ask the stop again» — given up
        # after one try, «could not stop it» was said of a turn one more try would have stopped
        asked = []

        def door(method, path, body=None):
            if method == "POST":
                asked.append(path)
                if len(asked) == 1:
                    raise RuntimeError("HTTP 409: locked — the hand is busy; ask the stop again")
            return {}
        bot = Bot()
        with unittest.mock.patch.object(route, "STOP_AGAIN_S", 0.0):
            route.conclude(Ctx(Redis(), door, bot), ev(7116, "@claude/claude-opus-5-5 עבודה")["data"], NAME, PICK, "s",
                           "", None, "late", 240, self.clock)
        (said,) = [x[1] for x in bot.said]
        self.assertIn("לא סיים תוך 240 דקות, ועצרתי אותו", said)
        self.assertEqual(len(asked), 2)

    def test_the_line_of_a_stop_that_failed_is_said_in_english_too(self):
        he, en = route.WORDS["he"]["timeout_on"], route.WORDS["en"]["timeout_on"]
        self.assertEqual((he.count("%s"), he.count("%d"), en.count("%s"), en.count("%d")), (2, 1, 2, 1))


class LiveWords(Timed):
    """The session's steps as they are written, shown below his message while its turn runs (Words.follow)."""

    def read(self, until, times):
        live = route.Words(Ctx(Redis(), Session(self.t), Bot()), ev(7151, "@claude/claude-opus-5-5 עבודה")["data"],
                           self.clock, None)
        seen, case = [], self
        live.event = lambda kind, d: seen.append(case.t["now"]) and False

        class Stream:
            def __iter__(self):
                for at in times:
                    case.t["now"] = at
                    yield from (b"event: delta\n", b"data: {}\n", b"\n")

            def close(self):
                pass
        live.follow(lambda path: Stream(), "s", until)
        return seen

    def test_a_word_between_commands_is_never_shown_as_the_answer(self):
        # azaria's own engine, a step sent with its tools off after six silent commands (DGO-4540): it calls no tool and
        # the turn goes on after it, so without its mark the group had it as the reply to his message
        for mark, want in (({"update": True}, ["התשובה"]), ({}, ["מצאתי, בודק", "התשובה"])):
            live = route.Words(Ctx(Redis(), Session(self.t), Bot()), ev(7151, "@azaria/deepseek-flash עבודה")["data"],
                               self.clock, None)
            live.show = lambda: None
            live.event("turn.start", {})
            for kind, d in (("tool.call", {"seq": 3}), ("tool.result", {"seq": 4}), ("step.end", {}), ("step.start", {}),
                            ("attempt.start", {}), ("delta", {"kind": "text", "text": "מצאתי, בודק"}),
                            ("assistant", {"seq": 7, "text": "מצאתי, בודק", **mark}), ("step.end", {}), ("inbox", {"text": "x"}),
                            ("step.start", {}), ("user", {"source": "talk-between-go-on"}), ("attempt.start", {}),
                            ("tool.call", {"seq": 9}), ("tool.result", {"seq": 10}), ("attempt.start", {}),
                            ("assistant", {"seq": 12, "text": "התשובה"}), ("step.end", {})):
                self.assertFalse(live.event(kind, d))
            self.assertTrue(live.event("turn.end", {"reason": {"kind": "completed"}}))
            self.assertEqual(live.done, want)

    def test_a_turn_followed_on_shows_its_steps_past_the_first_end(self):
        # the reader of 96d603664: the reader of the live words was given the route's FIRST end and stopped there —
        # after a follow-on the group saw no step until the answer
        steps = (T0 + HOUR, T0 + 3 * HOUR + 30, T0 + 7 * HOUR)
        self.assertEqual(self.read(T0 + 3 * HOUR, steps), [T0 + HOUR], "an end that is a number: as before")
        ends = [T0 + 3 * HOUR]

        def end():                                         # the route is followed on WHILE its words are read: its
            if self.t["now"] >= T0 + 3 * HOUR:             # end moves to six hours once the first is reached (an end
                ends[0] = T0 + 6 * HOUR                    # read once, when the reading began, would still be three)
            return ends[0]
        self.t["now"] = T0
        self.assertEqual(self.read(end, steps), [T0 + HOUR, T0 + 3 * HOUR + 30])


class Timely(Live):
    """The driver while a turn runs (test_route.Live), with a time on every event — as both drivers write them
    (bina-claude server.mjs `event()`, azaria): what working() reads."""

    def add(self, sid, *events):
        at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        super().add(sid, *[dict(e, at=at) for e in events])


class Wired(unittest.TestCase):
    """The whole route, on its own thread and the real clock: its time is a third of a second, and a session whose
    last event is younger than STALL_S works. Each case fails when its call site does not ask the question."""

    DS = {"provider": "deepseek-official", "model": "deepseek-flash"}
    LABEL = "deepseek-official/deepseek-flash"
    FIRST, SECOND = "הגיבוי של אתמול תקין.", "גם הדיסק תקין: 41% בשימוש."

    def setUp(self):
        self.r = Redis()
        fresh()
        was = (route.POLL_S, route.WAIT_S, route.STALL_S)
        route.POLL_S, route.WAIT_S, route.STALL_S = 0.01, 0.3, 30.0
        self.addCleanup(lambda: setattr(route, "POLL_S", was[0]) or setattr(route, "WAIT_S", was[1])
                        or setattr(route, "STALL_S", was[2]))
        self.door, self.bot = Timely(), Bot()
        self.addCleanup(self.settle)
        self.ctx = Ctx(self.r, self.door, self.bot)
        self.ctx.door_events = self.door.events_of

    def settle(self):
        """A case that failed leaves no route following a turn nobody ends."""
        for _ in range(5):
            for sid in [s for s, on in list(self.door.on.items()) if on]:
                self.door.end(sid, "…")

    def go(self, mid, text, **kw):
        """commands.take as the relay's reader calls it, its route left on its own thread → set when that route ends."""
        done, orig = threading.Event(), route.run

        def run(*a, **k):
            try:
                orig(*a, **k)
            finally:
                done.set()
        route.run = run
        try:
            got = commands.take(self.r, record(self.r, mid, text, **kw), "TG: msg %s %s" % (mid, text), self.ctx)
        finally:
            route.run = orig
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
        return done

    def said(self, mid):
        return [s for m, s in self.bot.said if m == mid]

    def told(self, mid, words):
        return soon(lambda: any(words in s for s in self.said(mid)))

    def adopt(self):
        threads = []

        def spawn(target, args, name):
            threads.append(threading.Thread(target=target, args=args, name=name))
            threads[-1].start()
        taken = route.adopt(self.ctx, spawn=spawn)
        self.addCleanup(lambda: [t.join(5) for t in threads])
        return taken, threads

    def test_a_routed_turn_that_works_past_its_time_is_followed_to_its_answer(self):
        real, ends = route.Words.follow, []

        def words(live, open_events, sid, until):         # the end the live words are given: read as the route moves it
            ends.append(until)
            return real(live, open_events, sid, until)
        with unittest.mock.patch.object(route.Words, "follow", words):
            ended = self.go(7139, "@deepseek תבדוק את הגיבוי")
            self.assertTrue(soon(lambda: self.door.posted and ends), "its message is in, and its live words are read")
        sid = self.door.posted[0][0]
        self.assertTrue(self.told(7139, "עדיין עובד אחרי"), "its time ended and it still works: he is told")
        shown_to = ends[0]()
        self.assertTrue(soon(lambda: ends[0]() > shown_to), "its steps are shown to the end the route has now, not its first")
        time.sleep(1.0)                                   # three more of its times
        self.assertFalse(ended.is_set(), "…and it is followed on")
        self.assertEqual(self.door.cancelled, [], "never stopped by the clock")
        self.assertEqual(len([s for s in self.said(7139) if "עדיין עובד" in s]), 1, "said once for the period")
        self.door.end(sid, self.FIRST)
        self.assertTrue(ended.wait(8))
        self.assertIn(self.FIRST, self.said(7139)[-1])
        self.assertFalse([s for s in self.said(7139) if "לא סיים" in s])
        self.assertEqual(self.r.h.get(route.FLIGHT) or {}, {})

    def test_what_the_route_itself_passes_on_its_first_hold_and_its_follow(self):
        # the reader's mutations: the first hold without SLACK_S, and `began` dropped from the route's follow — every
        # case still passed. What the route passes is read as it passes it
        route.WAIT_S = 30.0                               # no question inside this case: only what the route begins with
        began = time.time()
        with unittest.mock.patch.object(route, "hold", wraps=route.hold) as held, \
                unittest.mock.patch.object(route, "follow", wraps=route.follow) as followed:
            ended = self.go(7150, "@deepseek תבדוק את הגיבוי")
            self.assertTrue(soon(lambda: self.door.posted and followed.called and held.called))
            self.door.end(self.door.posted[0][0], self.FIRST)
            self.assertTrue(ended.wait(8))
        until, passed = followed.call_args.args[2], followed.call_args.kwargs
        self.assertAlmostEqual(passed["began"], until - route.WAIT_S, places=3, msg="when his message came")
        self.assertLess(abs(passed["began"] - began), 5)
        self.assertTrue(callable(passed["more"]), "the question at the end of its time")
        self.assertAlmostEqual(held.call_args_list[0].args[3], until + route.SLACK_S, places=3,
                               msg="held past its end: the question at that end takes its moment")

    def test_a_routed_turn_that_stands_still_is_stopped_at_its_time_as_before(self):
        route.STALL_S = 0.05                              # its last event is older than that when its time ends
        ended = self.go(7144, "@deepseek תבדוק את הגיבוי")
        self.assertTrue(ended.wait(8))
        self.assertEqual(len(self.door.cancelled), 1)
        self.assertTrue([s for s in self.said(7144) if "לא סיים תוך" in s])
        self.assertFalse([s for s in self.said(7144) if "עדיין עובד" in s])

    def test_a_reply_behind_a_turn_that_still_works_keeps_its_place_past_its_time(self):
        sid = self.door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        route.remember(self.ctx, GROUP, 9001, sid, self.LABEL)
        ahead = route.line_up(sid, 7145)                  # the route before it, still working
        self.addCleanup(route.leave, sid, ahead)
        self.door("POST", "/v1/sessions/%s/messages" % sid, {"text": "msg 7145 …"})
        with unittest.mock.patch.object(route, "POSTED_S", lambda: 50.0), \
                unittest.mock.patch.object(route, "follow", wraps=route.follow) as followed:
            ended = self.go(7146, "ותבדוק גם את הדיסק", reply_to=9001)
            self.assertTrue(self.told(7146, "מחכה לתורה"), "before: «עוד עבד על ההודעה הקודמת», and it was dropped")
            self.assertFalse(ended.is_set())
            self.assertEqual(len(self.door.posted), 1, "its message is not in the session yet")
            self.assertFalse([s for s in self.said(7146) if "עוד עבד על ההודעה הקודמת" in s])
            self.door.end(sid, self.FIRST)                    # the answer before it is out …
            route.leave(sid, ahead)                           # … and its route ended
            self.assertTrue(soon(lambda: len(self.door.posted) > 1 and followed.called), "it goes in now")
            # just in, it is followed for POSTED_S before the first question about its turn (the fourth reader)
            self.assertGreater(followed.call_args.args[2], time.time() + 40)
            self.door.end(sid, self.SECOND)
            self.assertTrue(ended.wait(8))
        self.assertIn(self.SECOND, self.said(7146)[-1])

    def test_after_a_restart_a_turn_that_still_works_past_its_time_is_followed_to_its_answer(self):
        sid = self.door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        e = record(self.r, 7147, "@deepseek תבדוק את הגיבוי")
        self.door("POST", "/v1/sessions/%s/messages" % sid, {"text": "msg 7147 …"})      # its turn still runs
        route.flight_keep(self.ctx, e["data"], "deepseek", self.DS, sid, time.time() - 1, came=time.time() - 3 * HOUR)
        with unittest.mock.patch.multiple(route, RESUME_S=0.3, RETRY_S=0.1):
            taken, threads = self.adopt()
            self.assertEqual(taken, [7147])
            self.assertTrue(self.told(7147, "עדיין עובד אחרי 180 דקות"), "counted from when his message came")
            time.sleep(0.7)
            self.assertTrue(all(t.is_alive() for t in threads), "…and it is followed on")
            self.assertEqual(self.door.cancelled, [])
            self.door.end(sid, self.FIRST)
            for t in threads:
                t.join(8)
        self.assertIn(self.FIRST, self.said(7147)[-1])
        self.assertFalse([s for s in self.said(7147) if "לא סיים" in s])
        self.assertEqual(self.r.h.get(route.FLIGHT) or {}, {})

    def test_after_a_restart_a_reply_behind_a_turn_that_still_works_waits_on(self):
        self.door.then = [self.SECOND]
        sid = self.door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        e = record(self.r, 7149, "ותבדוק גם את הדיסק", reply_to=9001)
        self.door("POST", "/v1/sessions/%s/messages" % sid, {"text": "msg 7148 …"})      # the turn before it still runs
        route.flight_keep(self.ctx, e["data"], self.LABEL, self.DS, sid, time.time() - 1,
                          told="msg 7149 ותבדוק גם את הדיסק", came=time.time() - 3 * HOUR)
        with unittest.mock.patch.multiple(route, RESUME_S=0.3, RETRY_S=0.1), \
                unittest.mock.patch.object(route, "POSTED_S", lambda: 50.0), \
                unittest.mock.patch.object(route, "follow", wraps=route.follow) as followed, \
                unittest.mock.patch.object(route, "wait_on", wraps=route.wait_on) as in_line:
            taken, threads = self.adopt()
            self.assertEqual(taken, [7149])
            self.assertTrue(self.told(7149, "מחכה לתורה"), "before: «עוד עבד על ההודעה הקודמת», handed to nobody")
            self.assertTrue(in_line.called, "its place in the line is waited for the way that asks (the reader's mutation)")
            self.assertEqual(len(self.door.posted), 1, "its message is not in the session yet")
            self.door.end(sid, self.FIRST)                # the answer before it is out: its message goes in, and ends
            for t in threads:
                t.join(8)
        self.assertEqual(self.door.posted[1], (sid, "msg 7149 ותבדוק גם את הדיסק"))
        # just in, it is followed for POSTED_S before the first question about its turn (the fourth reader: with the
        # seconds its place in the line had left, a message just delivered was asked about before its turn showed)
        self.assertGreater(followed.call_args.args[2], time.time() + 40)
        self.assertIn(self.SECOND, self.said(7149)[-1])
        self.assertFalse([s for s in self.said(7149) if "עוד עבד על ההודעה הקודמת" in s])


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):         # a failed case prints the line's own Hebrew (G10)
        stream.reconfigure(encoding="utf-8")
    unittest.main()
