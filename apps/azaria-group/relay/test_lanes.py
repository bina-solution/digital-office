#!/usr/bin/env python3
"""The desk's lanes (lanes.py), without redis or the door:
    python3 apps/azaria-group/relay/test_lanes.py
Each case is a part of the stall measured on 2026-11-27 (DGO-2620): 65 requests open, 592 promises, nothing delivered."""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import desk    # noqa: E402
import lanes   # noqa: E402

GROUP = -1001234567890
T0 = desk.parse_at("2026-11-27T10:00:00Z")


def _parse_iso(v):
    import datetime as _d
    return _d.datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_d.timezone.utc).timestamp()


class TheBriefSaysTheMessageMayBeStale(unittest.TestCase):
    """msg 4102: «לא אתה עובד על דברים ישנים התקדמנו מלא מאז» — a lane that answers a three-hour-old request as it was
    written brings him back to a world the office left."""

    def test_the_worker_is_told_the_age_and_the_moving_office(self):
        rec = {"message_id": 4102, "at": "2026-12-10T10:47:02Z", "text": "למה זה ככה ?", "items": ["DGO-3211"]}
        def parse_at(v):
            import datetime as _d
            return _d.datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_d.timezone.utc).timestamp()
        text = lanes.brief("lane-2", "", rec, "Bina Solutions Main", parse_at(rec["at"]) + 3 * 3600, parse_at, "m")
        self.assertIn("BEFORE YOU START", text)
        self.assertIn("already left", text)


class HisOwnMessageNeverQueuesBehindTheDesk(unittest.TestCase):
    """The owner, msg 4004: «לא אמור להיות תור... תמיד שאני כותב זה צריך לעצור סשן ולענות». Of the requests a free
    lane may take, one of HIS is taken before any other — the desk's own older work does not stand in front of him."""

    def test_his_message_is_offered_before_the_desks_older_work(self):
        import time as _t
        now = _t.time()
        records = [
            {"chat_id": -1, "message_id": 1, "at": _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(now - 90000)),
             "state": "backlog", "sender_id": 42},
            {"chat_id": -1, "message_id": 2, "at": _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(now - 7200)),
             "state": "backlog", "sender_id": 999},
        ]
        old = lanes._OWNER_IDS
        lanes._OWNER_IDS = {"999"}
        try:
            got = lanes.candidates(records, set(), {}, now, {"backlog"}, _parse_iso)
        finally:
            lanes._OWNER_IDS = old
        self.assertEqual(got[0]["message_id"], 2)          # his, though the other is a day older


class FakeRedis:
    def __init__(self):
        self.h = {}

    def cmd(self, *a):
        verb, key = a[0], a[1] if len(a) > 1 else None
        h = self.h.setdefault(key, {})
        if verb == "HSET":
            h[a[2]] = a[3]
            return 1
        if verb == "HDEL":
            return 1 if h.pop(a[2], None) is not None else 0
        if verb == "HGETALL":
            return [x for kv in h.items() for x in kv]
        if verb == "HGET":
            return h.get(a[2])
        if verb == "EXPIRE":
            return 1
        if verb == "SET":                       # a plain key, by its name (the group's chosen model, route.GROUP_MODEL)
            self.h[key] = {"": a[2]}
            return "OK"
        if verb == "GET":
            return (self.h.get(key) or {}).get("")
        raise AssertionError("unexpected redis command %r" % (a,))


def rec(n, at, state="working", promises=(), text="תעשה את זה"):
    return {"chat_id": GROUP, "message_id": n, "at": at, "state": state, "text": text, "items": ["DGO-%d" % n],
            "promises": list(promises), "answers": [1]}


class Door:
    def __init__(self):
        self.started, self.sent, self.running, self.gone = [], [], set(), set()
        self.asks, self.cancelled = {}, []    # sid -> what it waits for from a person · the turns cancelled

    def start(self, text, settings, marker):
        sid = "local_%04d" % (len(self.started) + 1)
        self.started.append((sid, text, settings, marker))
        self.running.add(sid)
        return sid

    def send(self, sid, text):
        if sid in self.gone:
            raise ConnectionError("the agent door did not take the message: HTTP 404 \"code\":\"no-session\"")
        self.sent.append((sid, text))
        self.running.add(sid)

    def busy(self, sid):
        if sid in self.gone:
            raise ConnectionError("the agent door: HTTP 404 no-session")
        return sid in self.running

    def waiting(self, sid):
        return self.asks.get(sid, "")

    def cancel(self, sid):
        self.cancelled.append(sid)
        self.asks.pop(sid, None)
        self.running.discard(sid)

    def given(self):
        """Every brief handed over, started or sent, as the msg number it carries — in order."""
        return [t.split("msg ")[1].split(" ")[0] for _, t, *_ in self.started + self.sent]


CATALOG = [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}, {"id": "claude-opus-4-8"}]


def refuse_409(sid):
    """The office's Claude on a cancel of a session at a prompt: its drive presses nothing (relay_group.agent_cancel)."""
    import io
    import urllib.error
    raise urllib.error.HTTPError("http://azaria:3081/v1/sessions/%s/cancel" % sid, 409, "Conflict", {},
                                 io.BytesIO(b'{"code":"waiting","error":"the session waits on the owner"}'))


def make(door, clock, spec=None, mem=lambda: 4000):
    return lanes.Lanes(spec, start=door.start, send=door.send, busy=door.busy, adopt=lambda s: "",
                       catalog=lambda: CATALOG, mem=mem, mode="bypassPermissions", clock=clock, log=lambda m: None,
                       waiting=door.waiting, cancel=door.cancel)


class LanesTest(unittest.TestCase):
    def setUp(self):
        self.t = [T0]
        self.clock = lambda: self.t[0]
        self.r, self.door = FakeRedis(), Door()

    def tick(self, ln, recs):
        return ln.tick(self.r, recs, "Bina Solutions Main", desk.OPEN, desk.parse_at)

    def test_the_owners_four_by_default_and_they_name_no_model(self):
        # msg 3429: a lane is a POSITION, not a model family — four by default, and every one of them starts on the
        # provider's own default, so changing the provider changes nothing here
        self.assertEqual(lanes.plan(None), [("lane-1", ""), ("lane-2", ""), ("lane-3", ""), ("lane-4", "")])
        self.assertEqual(lanes.plan(""), [])
        self.assertEqual(lanes.plan("0"), [])
        self.assertEqual(lanes.plan(2), [("lane-1", ""), ("lane-2", "")])
        self.assertEqual(lanes.plan("3"), [("lane-1", ""), ("lane-2", ""), ("lane-3", "")])

    def test_a_lane_may_name_a_model_of_any_provider_and_a_skip_never_happens(self):
        # the family list this replaced DROPPED anything that was not Claude: «opus, gpt, sonnet» became two lanes
        # and the third vanished. A lane's word is now a model, and the door decides whether it has it.
        self.assertEqual([m for _, m in lanes.plan("opus, gpt, sonnet")], ["opus", "gpt", "sonnet"])
        self.assertEqual([m for _, m in lanes.plan("deepseek-v3, opus")], ["deepseek-v3", "opus"])
        self.assertEqual([n for n, _ in lanes.plan([{"model": "x"}, {"name": "lane-b", "model": "y"}])],
                         ["lane-1", "lane-b"])
        self.assertEqual(lanes.model_of("sonnet", CATALOG), "claude-sonnet-5-5")
        self.assertEqual(lanes.model_of("opus", CATALOG), "claude-opus-5-5")     # a word still picks the newest
        self.assertEqual(lanes.model_of("claude-sonnet-5-5", CATALOG), "claude-sonnet-5-5")   # exact wins
        self.assertEqual(lanes.model_of("deepseek-v3", CATALOG), "")            # the door does not have it
        self.assertEqual(lanes.model_of("", CATALOG), "")                       # none named: the provider's default

    def test_a_promise_does_not_keep_a_request_out_of_a_lane(self):
        # msg 825 carried 41 promises, the newest in force — and that was exactly what kept it from ever being worked
        p = {"what": "02:4xZ unchanged: next slice needs a relay recreate", "at": "2026-11-27T02:39:48Z",
             "due": "2026-11-27T12:39:48Z", "kept": False}
        recs = [rec(825, "2026-11-10T21:47:00Z", promises=[p] * 41), rec(1975, "2026-11-26T13:32:00Z")]
        ln = make(self.door, self.clock)
        said = self.tick(ln, recs)
        self.t[0] += 600
        said = self.tick(ln, recs)             # one new session per window
        self.assertEqual(len(self.door.started), 2, said)
        sid, text, settings, marker = self.door.started[0]
        self.assertIn("msg 825", text)
        self.assertIn(marker, text)
        self.assertEqual(settings, {"mode": "bypassPermissions"})   # no model: the provider's own default
        self.assertNotIn("model", self.door.started[1][2])

    def test_oldest_first_and_never_two_lanes_on_one_request(self):
        recs = [rec(n, "2026-11-%02dT10:00:00Z" % d) for n, d in ((1, 20), (2, 9), (3, 15), (4, 26), (5, 1))]
        ln = make(self.door, self.clock)
        for _ in range(4):                     # one new session per window
            self.tick(ln, recs)
            self.t[0] += 600
        self.assertEqual([t.split("msg ")[1].split(" ")[0] for _, t, _, _ in self.door.started], ["5", "2", "3", "1"])
        self.tick(ln, recs)                    # all four still running: nothing new, nothing doubled
        self.assertEqual(len(self.door.started), 4)
        self.assertEqual(ln.keys_held(self.r), {"%s:%s" % (GROUP, n) for n in (5, 2, 3, 1)})

    def test_a_finished_request_frees_its_lane_and_the_same_session_takes_the_next(self):
        # one kept session per lane: the office's Claude never closes an idle one (Remote Control on everywhere), so a
        # session per request was 42 processes and 2.9 GB by morning
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        recs[0]["state"] = "done"
        self.door.running.clear()              # it marked done and ended its turn
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 1, "one session for the lane")
        self.assertEqual(self.door.sent[0][0], self.door.started[0][0])

    def test_a_lane_whose_session_is_gone_opens_a_new_one(self):
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        self.door.gone.add(self.door.started[0][0])
        self.t[0] += 600
        self.tick(ln, recs)                    # msg 1 rests (its session is gone), msg 2 on a new session
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 2)

    def test_a_session_still_working_after_its_lane_is_freed_is_waited_for_then_left(self):
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        self.t[0] += lanes.LANE_MAX_S
        self.tick(ln, recs)                    # the longest time is up; its session still works: the lane waits for it
        self.assertEqual(self.door.given(), ["1"])
        self.assertEqual(ln.keys_held(self.r), set())
        self.t[0] += lanes.LANE_S
        self.tick(ln, recs)                    # a whole lane's time more: left behind, a new session takes msg 2
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 2)

    def test_a_worker_in_the_middle_of_its_turn_keeps_its_request_past_the_lanes_time(self):
        """DGO-3837: nine lanes in 24 h were freed at three hours in the middle of the work, and closed nothing."""
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        for _ in range(4):
            self.t[0] += lanes.LANE_S // 2
            self.tick(ln, recs)                # …3 h, 4.5 h, 6 h: still at it
            self.assertEqual(ln.keys_held(self.r), {"%s:1" % GROUP})
        self.assertNotIn("%s:1" % GROUP, {str(k) for k in self.r.h.get(lanes.REST, {})})
        recs[0]["state"] = "done"              # it finished: the lane is the next request's, in the same session
        self.door.running.clear()
        self.t[0] += 60
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 1)

    def test_a_turn_that_ends_past_the_lanes_time_is_ended_as_any_other(self):
        """The second reader: a turn that ended at four hours was freed as «time is up» — never told to go on, and a
        provider's refusal rested the request and kept the session it refused."""
        recs, key = [rec(1, "2026-11-01T10:00:00Z")], "%s:1" % GROUP
        for how in ("open", "refused", "full"):
            r, door = type(self.r)(), Door()
            ln = make(door, self.clock, spec="opus")
            ln.ended_well = lambda sid: True
            if how == "refused":
                ln._refused_by, ln._refused_told, ln._still_down = (lambda s: "p"), (lambda *a: None), (lambda p: True)
            if how == "full":
                ln._is_full = lambda s: True
            ln.tick(r, recs, "g", desk.OPEN, desk.parse_at)
            self.t[0] += lanes.LANE_S + 3600
            ln.tick(r, recs, "g", desk.OPEN, desk.parse_at)
            self.assertEqual(ln.keys_held(r), {key}, how)
            door.running.clear()
            self.t[0] += 60
            ln.tick(r, recs, "g", desk.OPEN, desk.parse_at)
            rests = {str(k) for k in r.h.get(lanes.REST, {})}
            if how == "open":
                self.assertEqual((ln.keys_held(r), len(door.sent)), ({key}, 1), "told to go on, in its session")
            elif how == "refused":
                self.assertEqual((ln.keys_held(r), rests), (set(), set()))
                self.assertEqual(ln.held(r)["lane-1"]["refused"], "p")
            else:
                self.assertIn(key, {str(k) for k in r.h.get(lanes.FULL, {})} | rests)

    def test_a_prompt_nobody_can_cancel_holds_its_lane_no_longer_than_the_lanes_time(self):
        import urllib.error

        def down(sid):
            raise urllib.error.URLError("refused")
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = self.refusing(cancel=down)
        self.tick(ln, recs)
        self.t[0] += lanes.GRACE_S + 1
        self.door.asks[self.door.started[0][0]] = "permission prompt"
        self.tick(ln, recs)
        self.t[0] += lanes.LANE_S
        self.tick(ln, recs)
        self.assertEqual(ln.keys_held(self.r), set())

    def test_a_lane_stopped_at_an_approval_prompt_is_cancelled_never_approved(self):
        """msg 2352: lane-1 sat 4 h on «Edit wants to edit … Allow once / Deny» with nobody to answer."""
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        sid = self.door.started[0][0]
        self.t[0] += lanes.GRACE_S + 1
        self.door.asks[sid] = "permission prompt"
        self.tick(ln, recs)                    # seen asking: the clock starts, nothing cancelled yet
        self.assertEqual(self.door.cancelled, [])
        self.t[0] += lanes.WAIT_S - 60
        self.tick(ln, recs)                    # still inside the wait
        self.assertEqual(self.door.cancelled, [])
        self.t[0] += 120
        self.tick(ln, recs)                    # waited WAIT_S: cancelled, NOT rested — the same session takes it again
        self.assertEqual(self.door.cancelled, [sid])
        self.assertNotIn("%s:1" % GROUP, {str(k) for k in self.r.h.get(lanes.REST, {})})
        self.assertEqual(self.door.given(), ["1", "1"])
        self.assertEqual(len(self.door.started), 1)
        self.t[0] += lanes.GRACE_S + 1
        self.door.asks[sid] = "permission prompt"
        self.tick(ln, recs)                    # it stops at a prompt again
        self.t[0] += lanes.WAIT_S + 1
        self.tick(ln, recs)                    # the second stop on msg 1: cancelled and rested; the lane takes msg 2
        self.assertEqual(self.door.cancelled, [sid, sid])
        self.assertIn("%s:1" % GROUP, {str(k) for k in self.r.h.get(lanes.REST, {})})
        self.assertEqual(self.door.given(), ["1", "1", "2"])

    def test_a_prompt_answered_in_time_is_left_alone(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        sid = self.door.started[0][0]
        self.t[0] += lanes.GRACE_S + 1
        self.door.asks[sid] = "permission prompt"
        self.tick(ln, recs)
        self.t[0] += 120
        self.door.asks.pop(sid)                # answered (or it moved on) before WAIT_S
        self.tick(ln, recs)
        self.t[0] += lanes.WAIT_S
        self.tick(ln, recs)
        self.assertEqual(self.door.cancelled, [])
        self.assertEqual(ln.held(self.r)["lane-1"]["key"], "%s:1" % GROUP)
        self.assertNotIn("asks", ln.held(self.r)["lane-1"])

    def test_a_door_that_cannot_cancel_touches_nothing(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = lanes.Lanes("opus", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, clock=self.clock, log=lambda m: None, waiting=self.door.waiting,
                         mem=lambda: 4000)
        self.tick(ln, recs)
        sid = self.door.started[0][0]
        self.door.asks[sid] = "permission prompt"
        self.t[0] += lanes.GRACE_S + lanes.WAIT_S * 3
        self.tick(ln, recs)
        self.assertEqual(self.door.cancelled, [])
        self.assertEqual(ln.held(self.r)["lane-1"]["key"], "%s:1" % GROUP)

    def test_a_door_that_refuses_to_cancel_a_waiting_session_moves_the_request_to_a_new_one(self):
        """msg 2369: the office's Claude presses nothing into a session at a prompt (drive cancel: HTTP 409 «waiting»).
        The lane must not wait for a person for that: it leaves the session at its prompt, untouched, and the request
        goes on in a new session — never back into the one that waits."""
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = self.refusing()
        self.tick(ln, recs)
        stuck = self.door.started[0][0]
        self.t[0] += lanes.GRACE_S + 1
        self.door.asks[stuck] = "permission prompt"
        self.tick(ln, recs)                    # seen asking
        self.t[0] += lanes.WAIT_S + 1
        self.tick(ln, recs)                    # refused: left at its prompt; msg 1 back to the desk, in a NEW session
        self.assertIn(stuck, self.door.asks, "nothing was pressed into the waiting session")
        self.assertEqual(self.door.given(), ["1", "1"])
        self.assertEqual(len(self.door.started), 2, "the request went on in a new session")
        self.assertNotEqual(self.door.started[1][0], stuck)
        self.assertNotIn(stuck, [s for s, _ in self.door.sent], "never handed to the session that waits")
        self.assertNotIn("%s:1" % GROUP, {str(k) for k in self.r.h.get(lanes.REST, {})}, "the first stop does not rest it")

    def refusing(self, spec="opus", cancel=None):
        """Lanes over a door that refuses a cancel as the office's Claude does: HTTP 409 «waiting», nothing pressed."""
        return lanes.Lanes(spec, start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                           catalog=lambda: CATALOG, clock=self.clock, log=lambda m: None, waiting=self.door.waiting,
                           cancel=cancel or refuse_409, mem=lambda: 4000)

    def test_a_freed_lanes_session_left_at_a_prompt_is_not_given_the_next_request(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = self.refusing()
        self.tick(ln, recs)
        stuck = self.door.started[0][0]
        self.door.asks[stuck] = "permission prompt"
        self.t[0] += 60
        self.tick(ln, [rec(1, "2026-11-01T10:00:00Z", state="done"), rec(2, "2026-11-02T10:00:00Z")])
        self.t[0] += 60                        # msg 1 done, its lane freed while the session sat at a prompt; msg 2 comes
        self.tick(ln, [rec(1, "2026-11-01T10:00:00Z", state="done"), rec(2, "2026-11-02T10:00:00Z")])
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 2, "msg 2 opened a new session")
        self.assertNotIn(stuck, [s for s, _ in self.door.sent])

    def stop_all(self, ln, recs):
        """Every running session of the door stops at a prompt, and waits WAIT_S there."""
        self.t[0] += lanes.GRACE_S + 1
        for sid in list(self.door.running):
            self.door.asks.setdefault(sid, "permission prompt")
        self.tick(ln, recs)
        self.t[0] += lanes.WAIT_S + 1
        self.tick(ln, recs)

    def test_at_most_max_left_sessions_are_ever_left_at_a_prompt(self):
        """The second reader: a session left at its prompt is a running turn at the door (its cap of 8) and a process —
        left without a bound, seven of them stopped every lane and the group's answerer. Beyond MAX_LEFT a lane at a
        prompt holds its request, as before the change, until the lane's time is up."""
        recs = [rec(n, "2026-11-0%dT10:00:00Z" % n) for n in range(1, 6)]
        ln = self.refusing()
        self.tick(ln, recs)
        for _ in range(6):
            self.stop_all(ln, recs)
        waiting = [s for s in self.door.asks]
        self.assertEqual(len(self.door.started), lanes.MAX_LEFT + 1, "a new session per left one, and no more")
        self.assertEqual(len(waiting), lanes.MAX_LEFT + 1)
        self.assertEqual(len(self.r.h.get(lanes.LEFT, {})), lanes.MAX_LEFT)
        self.assertTrue(ln.held(self.r)["lane-1"]["key"], "the third stop holds its lane")
        # one of the left sessions is answered on its screen (or ends): it is forgotten, and room for one opens again
        first = self.door.started[0][0]
        self.door.asks.pop(first)
        self.door.running.discard(first)
        self.t[0] += 60
        self.tick(ln, recs)
        self.assertEqual(len(self.door.started), lanes.MAX_LEFT + 2)
        self.assertNotIn(first, self.r.h.get(lanes.LEFT, {}))

    def test_a_door_that_cannot_be_asked_now_leaves_nothing(self):
        """A refused connection, a timeout: the door may still cancel the next time — the session is kept, never left."""
        import urllib.error

        def down(sid):
            raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = self.refusing(cancel=down)
        self.tick(ln, recs)
        sid = self.door.started[0][0]
        self.stop_all(ln, recs)
        self.assertEqual(len(self.door.started), 1)
        self.assertEqual(ln.held(self.r)["lane-1"]["session"], sid)
        self.assertEqual(ln.held(self.r)["lane-1"]["key"], "%s:1" % GROUP)
        self.assertEqual(self.r.h.get(lanes.LEFT, {}), {})

    def test_a_second_stop_on_another_lane_still_rests_the_request(self):
        """The second reader: counted per lane, one request stopped on each lane in turn and never rested."""
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = lanes.Lanes("opus,opus", start=self.door.start, send=self.door.send, busy=self.door.busy,
                         adopt=lambda s: "", catalog=lambda: CATALOG, clock=self.clock, log=lambda m: None,
                         waiting=self.door.waiting, cancel=self.door.cancel, mem=lambda: 4000)
        self.tick(ln, recs)
        self.assertEqual(ln.held(self.r)["lane-1"]["key"], "%s:1" % GROUP)
        self.stop_all(ln, recs)                # cancelled on lane-1, given back — and lane-1 takes it again
        lane1 = ln.held(self.r)["lane-1"]
        lane1["stopped"] = {}                  # as if lane-2 had carried it: only the request's own record remains
        self.r.cmd("HSET", lanes.LANES, "lane-1", json.dumps(lane1))
        self.stop_all(ln, recs)                # the second stop on msg 1: it rests
        self.assertIn("%s:1" % GROUP, {str(k) for k in self.r.h.get(lanes.REST, {})})

    def test_a_worker_that_ended_its_turn_unfinished_rests_its_request(self):
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        self.door.running.clear()              # its turn ended; msg 1 is still open
        self.t[0] += 60
        self.tick(ln, recs)                    # inside the grace: not yet «idle»
        self.assertEqual(self.door.given(), ["1"])
        self.t[0] += 600
        self.tick(ln, recs)                    # freed; msg 1 rests, so the lane takes msg 2
        self.assertEqual(self.door.given(), ["1", "2"])
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)                    # msg 2's worker ended too: both rest, nothing to take
        self.assertEqual(self.door.given(), ["1", "2"])
        self.t[0] += lanes.COOL_S
        self.tick(ln, recs)                    # rested enough: msg 1 again
        self.assertEqual(self.door.given(), ["1", "2", "1"])
        self.assertEqual(len(self.door.started), 1, "all on the lane's one session")

    def test_a_turn_its_provider_refused_rests_nothing_and_no_lane_takes_while_it_refuses(self):
        # 2026-12-13 (DGO-3337): DeepSeek's balance at 0; 21 lane turns ended at once on its 402, and each rested an
        # owner's request for 6–22 h — the requests outlived the top-up. A refused turn never read its request.
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        down = {"deepseek-official"}
        said = []
        ln = lanes.Lanes("1", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=said.append, waiting=self.door.waiting, cancel=self.door.cancel,
                         refused=lambda sid: "deepseek-official" if "deepseek-official" in down else "",
                         down=lambda pid: pid in down)
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1"])
        self.door.running.clear()              # its turn refused (402): ended at once, msg 1 still open
        self.t[0] += 600
        line = self.tick(ln, recs)
        self.assertEqual(self.r.cmd("HGETALL", lanes.REST) or [], [], "a refused turn rests nothing")
        self.assertTrue(any("refused the turn" in s and "does not rest" in s for s in said), said)
        self.assertEqual(self.door.given(), ["1"], "while it refuses, no lane takes one — not even msg 2")
        self.assertIn("2 request(s) wait: deepseek-official refuses the office", line)
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1"])
        down.clear()                           # topped up: the provider answers
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "1"], "the tick after it answers takes msg 1 again — it never rested")

    def test_a_refused_worker_turn_reaches_the_boards_one_notice(self):
        # DGO-3919 (msg 6697): a lane's session that died on a spent balance died without a word; the board hears of it
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        told = []
        ln = lanes.Lanes("1", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         refused=lambda sid: "deepseek-official" if sid == "local_0001" else "",
                         down=lambda pid: True,
                         tell=lambda pid, key, sid: told.append((pid, key, sid)))
        self.tick(ln, recs)
        self.door.running.clear()              # its turn refused (402)
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual([t[0] for t in told], ["deepseek-official"], told)
        self.assertTrue(told[0][1].endswith(":1"), told[0][1])

    def test_a_lane_whose_refused_session_went_takes_work_again(self):
        # msg 4714: the group's door moved from DeepSeek to Claude; the lanes' refusal marks named DeepSeek, which still
        # refused — and held the lanes on a provider they no longer used
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        down = {"deepseek-official"}
        ln = lanes.Lanes("1", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         refused=lambda sid: "deepseek-official" if sid == "local_0001" else "",
                         down=lambda pid: pid in down)
        self.tick(ln, recs)
        self.door.running.clear()              # refused (402)
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1"], "held while the provider refuses, inside the hold")
        self.assertEqual(json.loads(self.r.cmd("HGET", lanes.LANES, "lane-1"))["session"], "",
                         "the refused session is dropped at once: the next try opens a new one, through the door then")
        self.t[0] += lanes.REFUSED_HOLD_S      # the door moved meanwhile (msg 4714); DeepSeek still refuses
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "1"], "after the hold: one try, on a new session — no code clears it by hand")
        self.assertEqual(len(self.door.started), 2, "on a session of its own")

    def test_a_full_conversation_is_left_and_the_request_goes_to_a_new_session_at_once(self):
        # EXF-47: the kept session was over the model's window; the request rested and would have gone back into it
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-01T10:01:00Z")]
        full = set()
        ln = lanes.Lanes("1", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         full=lambda sid: sid in full)
        self.tick(ln, recs)
        recs[0]["state"] = "done"
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)                    # msg 2, on the kept session of msg 1
        self.assertEqual((self.door.given(), len(self.door.started)), (["1", "2"], 1))
        full.add("local_0001")
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual((self.door.given(), len(self.door.started)), (["1", "2", "2"], 2), "at once, on a new session")
        full.add("local_0002")                 # the request itself fills a new conversation: it rests, never a loop
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "2", "2"])
        self.assertEqual(json.loads(self.r.cmd("HGET", lanes.LANES, "lane-1"))["session"], "", "nor is that one kept")

    def three_kept_and_msg_4_on_the_third(self, mem):
        """Lanes 1-3 each keep a session; msg 4 is on lane-3's while lanes 1 and 2 are at work, then they free up."""
        recs = [rec(i, "2026-11-01T10:0%d:00Z" % i) for i in (1, 2, 3)]
        self.full = set()
        ln = lanes.Lanes("3", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: mem[0], mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         full=lambda sid: sid in self.full)
        for _ in range(3):                     # one new session per window
            self.tick(ln, recs)
            self.t[0] += 60
        third = self.lane("lane-3")["session"]
        recs[2]["state"] = "done"
        recs.append(rec(4, "2026-11-01T10:04:00Z"))
        self.door.running.discard(third)
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual((self.lane("lane-3")["key"].split(":")[-1], self.lane("lane-3")["session"]), ("4", third))
        recs[0]["state"] = recs[1]["state"] = "done"
        self.door.running.clear()
        self.full.add(third)
        self.t[0] += 600
        return ln, recs

    def lane(self, name):
        return json.loads(self.r.cmd("HGET", lanes.LANES, name))

    def test_a_full_conversations_request_is_not_handed_to_another_lanes_kept_one(self):
        # the second reader: the first free lane in the plan took it, into a kept session that may be as full
        ln, recs = self.three_kept_and_msg_4_on_the_third([9000])
        kept = self.lane("lane-1")["session"]
        self.tick(ln, recs)
        self.assertEqual((self.lane("lane-3")["key"].split(":")[-1], self.lane("lane-3")["session"]), ("4", "local_0004"))
        self.assertEqual((self.lane("lane-1")["session"], self.lane("lane-1").get("key") or ""), (kept, ""))
        self.assertFalse(self.r.cmd("HGETALL", lanes.FULL), "settled once a new session took it")

    def test_a_lane_that_cannot_open_a_session_does_not_hold_the_request_for_good(self):
        # the second reader: with no memory for a new session the request waited on it for ever, beside an idle kept one
        mem = [9000]
        ln, recs = self.three_kept_and_msg_4_on_the_third(mem)
        mem[0] = 10
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["1", "2", "3", "4"], "it waits for a new session first")
        self.t[0] += lanes.FULL_S
        self.tick(ln, recs)
        self.assertEqual(self.lane("lane-1")["key"].split(":")[-1], "4")

    def test_a_kept_session_found_full_later_gives_the_request_a_new_one_again(self):
        # the second reader: the mark outlived its session, and a later request on it was rested untried
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        full = set()
        ln = lanes.Lanes("1", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         full=lambda sid: sid in full)
        self.tick(ln, recs)
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)                    # an ordinary end: rests, the session is kept
        self.t[0] += 7 * 3600
        self.tick(ln, recs)                    # its second round, on the kept session
        self.assertEqual((self.door.given(), len(self.door.started)), (["1", "1"], 1))
        full.add("local_0001")
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertEqual((self.door.given(), len(self.door.started)), (["1", "1", "1"], 2))

    def going_on(self, well=True, group=None, spec="1"):
        return lanes.Lanes(spec, start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                           catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                           log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                           ended_well=lambda sid: well, group=group)

    def turn_ends(self, ln, recs):
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)

    def test_a_worker_that_ends_its_turn_with_the_request_open_is_told_to_go_on(self):
        # DGO-3837: a round of a minute, then six hours of rest — 40 times in a day
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-01T10:01:00Z")]
        ln = self.going_on()
        self.tick(ln, recs)
        for nth in (1, 2):
            self.turn_ends(ln, recs)
            self.assertEqual((self.lane("lane-1")["key"].split(":")[-1], self.lane("lane-1")["went_on"]), ("1", nth))
            self.assertIn("msg 1 is still open", self.door.sent[-1][1])
        self.turn_ends(ln, recs)               # the third end: it rests, and the next request starts its own count
        self.assertEqual(self.lane("lane-1")["key"].split(":")[-1], "2")
        self.assertNotIn("went_on", self.lane("lane-1"))
        self.assertEqual(len(self.door.started), 1, "no new session was opened for any of it")

    def test_a_turn_that_did_not_end_well_is_not_told_to_go_on(self):
        # msg 6838: a session he stopped must stay stopped
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = self.going_on(well=False)
        self.tick(ln, recs)
        self.turn_ends(ln, recs)
        self.assertEqual((self.lane("lane-1")["key"], self.door.sent), ("", []))

    def test_a_request_that_waits_on_him_is_not_told_to_go_on(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = self.going_on()
        self.tick(ln, recs)
        with unittest.mock.patch.object(lanes, "waits_on_him", lambda r, t=None: True):
            self.turn_ends(ln, recs)
        self.assertEqual((self.lane("lane-1")["key"], self.door.sent), ("", []))

    def test_a_request_closed_while_the_pass_ran_is_not_told_to_go_on(self):
        # the second reader: the pass holds a copy, and another lane's door may keep it minutes
        for now in (None, rec(1, "2026-11-01T10:00:00Z", state="done")):
            with self.subTest(now=now):
                self.setUp()
                recs = [rec(1, "2026-11-01T10:00:00Z")]
                ln = self.going_on()
                ln.record = lambda r, key: now
                self.tick(ln, recs)
                self.turn_ends(ln, recs)
                self.assertEqual((self.lane("lane-1")["key"], self.door.sent), ("", []))

    def test_agent_ended_well_knows_each_doors_words(self):
        import relay_group
        def end(reason, **k):
            return dict({"type": "turn.end", "reason": reason}, **k)
        for evs, want in (([end("done", ok=True)], True), ([end("completed")], True), ([end({"kind": "completed"})], True),
                          ([end("done", ok=False)], False), ([end("cancelled")], False), ([end("idle")], False),
                          ([end({"kind": "aborted", "reason": {"kind": "user"}})], False), ([], False),
                          ([end("done"), end({"kind": "error", "error": {}})], False),
                          # bina-claude writes no end for a turn that died on an API error: the older one is not its
                          ([end("completed"), {"type": "turn.start"}, {"type": "user"}, {"type": "assistant"}], False)):
            with self.subTest(evs=evs), unittest.mock.patch.object(relay_group, "door_json", lambda *a, **k: {"events": evs}):
                self.assertIs(relay_group.agent_ended_well("s1", ""), want)

    def test_agent_full_reads_the_last_turns_end(self):
        import relay_group
        def end(error):
            return {"type": "turn.end", "reason": {"kind": "error", "error": error} if error else {"kind": "end_turn"}}
        over = end({"code": "CONTEXT_WINDOW_EXCEEDED", "message": "400: This model's maximum context length is 1048576"})
        for evs, want in (([over], True), ([over, end(None)], False), ([end({"status": 402, "message": "x"})], False),
                          ([end({"message": "This model's maximum context length is 1048576 tokens"})], True), ([], False)):
            with self.subTest(evs=evs), unittest.mock.patch.object(relay_group, "door_json", lambda *a, **k: {"events": evs}):
                self.assertIs(relay_group.agent_full("s1", ""), want)

    def grouped(self, pick):
        """One lane, no model named, the group's model as relay_group.group_pick gives it → the line, the settings."""
        ln = make(self.door, self.clock, spec="1")
        ln.group = pick
        line = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        return line, self.door.started[0][2]

    def test_a_lane_with_no_model_opens_its_session_on_the_groups_chosen_model(self):
        # DGO-3338 (msg 4718): «הגדר מודל אופוס» decided his messages, while the lanes took the door's default engine
        _, got = self.grouped(lambda: ("opus", {"model": "claude-opus-5-5"}, ""))
        self.assertEqual(got, {"model": "claude-opus-5-5", "mode": "bypassPermissions"})

    def test_on_the_harness_the_lane_names_the_provider_too(self):
        # «הגדר מודל deepseek»: the harness session is selected onto it once opened (relay_group.start_session)
        _, got = self.grouped(lambda: ("dsp", {"provider": "deepseek-official", "model": "deepseek-v4-pro"}, ""))
        self.assertEqual(got, {"provider": "deepseek-official", "model": "deepseek-v4-pro", "mode": "bypassPermissions"})

    def test_a_group_model_this_door_lacks_is_said_and_the_lane_opens_on_its_default(self):
        line, got = self.grouped(lambda: ("gemini", {}, "not a model of this door"))
        self.assertNotIn("model", got)
        self.assertIn("the group's model «gemini» is not a model of this door", line)

    def test_an_empty_model_list_is_said_as_such_and_the_lane_waits(self):
        # 12-14 00:17: the door's list came back empty and the lane said «opus» is not a model of it — a false cause.
        # And it is no reason to run on another model (msg 4613): the lane waits for the next window (the reader)
        ln = make(self.door, self.clock, spec="1")
        ln.group = lambda: ("opus", {}, "not checked: the Claude app's model list came back empty")
        line = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [], "no session on another model")
        self.assertIn("«opus» is not checked: the Claude app's model list came back empty — waits", line)
        self.assertNotIn("not a model of this door", line)

    def test_a_reader_that_broke_is_said_and_the_lane_waits(self):
        def broke():
            raise ConnectionError("the agent door: HTTP 502")
        ln = make(self.door, self.clock, spec="1")
        ln.group = broke
        line = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [])
        self.assertIn("is not read (the agent door: HTTP 502) — waits for the next window", line)

    def test_a_session_on_an_old_model_is_never_given_a_request(self):
        # his model moved (opus → sonnet) while a lane's session from before idles: the next request opens a new one
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="1")
        ln.group = lambda: ("opus", {"model": "claude-opus-5-5"}, "")
        self.tick(ln, recs)
        self.door.running.clear()                       # its turn ended; msg 1 rests unfinished, msg 2 waits
        self.t[0] += 600
        ln.group = lambda: ("sonnet", {"model": "claude-sonnet-5-5"}, "")
        self.tick(ln, recs)
        self.assertEqual([(s, st.get("model")) for s, _, st, _ in self.door.started],
                         [("local_0001", "claude-opus-5-5"), ("local_0002", "claude-sonnet-5-5")])
        self.assertEqual(self.door.given(), ["1", "2"], "the second request in a new session, never sent to the old")

    def test_off_or_no_choice_leaves_the_providers_own_default(self):
        for pick in (lambda: ("", {}, ""), None):
            with self.subTest(pick=pick):
                self.r, self.door = FakeRedis(), Door()
                _, got = self.grouped(pick)
                self.assertNotIn("model", got)

    def test_the_groups_pick_is_the_one_setting_on_the_doors_engine(self):
        # relay_group.group_pick: `azaria.model` read back from the store, resolved in the door's catalog
        import relay_group      # noqa: PLC0415
        import route            # noqa: PLC0415
        from test_desk import own_settings      # noqa: PLC0415
        doc = {"default": {"provider": "dgo-ollama-local", "model": "qwen3.5:2b"},
               "groups": [{"id": "deepseek-official", "name": "DeepSeek",
                           "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]}],
               "models": [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}]}
        asked = []

        def door_json(method, path, body, tp, timeout=60, door=None):
            asked.append(path)
            return doc if path.startswith("/v1/models") else {}
        saved, env = relay_group.door_json, os.environ.get("RELAY_ENGINE")
        relay_group.door_json = door_json
        self.addCleanup(setattr, relay_group, "door_json", saved)
        self.addCleanup(route._CACHE.update, doc=None, at=0.0)
        route._CACHE.update(doc=None, at=0.0)
        try:
            own_settings(self, "אופוס")
            os.environ["RELAY_ENGINE"] = "claude"
            self.assertEqual(relay_group.group_pick(""), ("opus", {"model": "claude-opus-5-5"}, ""))
            route.set_group_model("deepseek")
            os.environ["RELAY_ENGINE"] = "azaria"
            # the HP's HEBREW_MODELS maps the Latin «deepseek» to «ds» (its own words for a model, msg 4613/3350):
            # the setting keeps «ds», and the pick is the same deepseek-official/deepseek-flash
            self.assertEqual(relay_group.group_pick(""),
                             ("ds", {"provider": "deepseek-official", "model": "deepseek-flash"}, ""))
            route.set_group_model("off")
            self.assertEqual(relay_group.group_pick(""), ("", {}, ""), "«off»: Azaria's own default")
        finally:
            os.environ.pop("RELAY_ENGINE", None) if env is None else os.environ.__setitem__("RELAY_ENGINE", env)
        self.assertIn("/v1/models", asked)

    def test_only_the_lane_whose_provider_refused_waits_the_others_go_on(self):
        # the second reader: lanes may run on different providers — one refusing must not hold the rest
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = lanes.Lanes("2", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         refused=lambda sid: "deepseek-official" if sid == "local_0001" else "",
                         down=lambda pid: pid == "deepseek-official")
        self.tick(ln, recs)                    # lane-1 → msg 1 (one new session a window)
        self.t[0] += 600
        self.tick(ln, recs)                    # lane-2 → msg 2
        self.assertEqual([s for s, *_ in self.door.started], ["local_0001", "local_0002"])
        self.door.running.clear()              # lane-1's turn refused (402); lane-2's an ordinary unfinished turn
        self.t[0] += 600
        self.tick(ln, recs)
        rested = [k for k in (self.r.cmd("HGETALL", lanes.REST) or [])[0::2]]
        self.assertEqual([str(k).split(":")[-1] for k in rested], ["2"], "only the ordinary turn rests")
        self.assertEqual(self.door.sent[-1][0], "local_0002", "the lane on the other provider takes msg 1")
        self.assertIn("msg 1", self.door.sent[-1][1])

    def test_a_turn_that_cannot_say_its_provider_still_counts_as_a_try(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        def broken(_sid):
            raise ConnectionError("the door did not answer")
        ln = lanes.Lanes("opus", start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=self.clock,
                         log=lambda m: None, waiting=self.door.waiting, cancel=self.door.cancel,
                         refused=broken, down=lambda pid: True)
        self.tick(ln, recs)
        self.door.running.clear()
        self.t[0] += 600
        self.tick(ln, recs)
        self.assertNotEqual(self.r.cmd("HGETALL", lanes.REST) or [], [], "unknown: it rests, as before")

    def test_no_promise_keeps_a_request_out_of_the_lanes_whatever_it_names(self):
        # msg 2575 (DGO-2737): a person's step among the work is recorded, not a reason to stop the rest. The marker
        # «a person's hand» parked 9 of 65 open requests on 2026-11-30 until its promise fell due; now it holds nothing,
        # in English or Hebrew, over a code, a password, his yes or his name
        for what in ("a person's hand: the bank's password at the link", "a person's hand: his Telegram login code",
                     "יד אדם: סיסמה של הבנק", "נדרשת ידי אדם: קוד חד-פעמי שנשלח לטלפון",
                     "a person's hand: his «כן» typed in the release session's conversation",
                     "owner: sign in at the link", "ממתין לבעלים", "the payment page next"):
            with self.subTest(what=what):
                self.r, door = FakeRedis(), Door()  # each case on an empty desk: the last one's lane holds msg 1
                p = {"what": what, "at": "2026-11-27T09:00:00Z", "due": "2026-11-28T09:00:00Z", "kept": False}
                self.tick(make(door, self.clock), [rec(1, "2026-11-01T10:00:00Z", promises=[p])])
                self.assertEqual(door.given(), ["1"], "a lane takes it at once")

    def test_a_persons_step_rests_and_comes_back_like_any_request(self):
        # the second reader (DGO-2737): with the marker gone, such a request follows the lanes' one cycle — taken,
        # rested COOL_S when its worker ends unfinished, taken again — not parked until its promise falls due
        p = {"what": "a person's hand: his Telegram login code", "at": "2026-11-27T09:00:00Z",
             "due": "2026-11-29T09:00:00Z", "kept": False}
        recs = [rec(1, "2026-11-01T10:00:00Z", promises=[p])]
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        self.door.running.clear()              # its worker ended the turn; the code is still the person's
        self.t[0] += 600
        self.tick(ln, recs)                    # freed; msg 1 rests
        self.assertEqual(self.door.given(), ["1"])
        self.t[0] += lanes.COOL_S
        self.tick(ln, recs)                    # rested enough, its promise still in force: taken again
        self.assertEqual(self.door.given(), ["1", "1"])

    def test_the_brief_records_a_persons_step_and_goes_on(self):
        text = lanes.brief("lane-1", "opus", rec(7, "2026-11-01T10:00:00Z"), "Bina Solutions Main", T0, desk.parse_at,
                           "x")
        rule3 = next(line for line in text.splitlines() if line.startswith("3. "))
        self.assertIn("desk promise 7", rule3)
        self.assertIn("desk promise 7 --by lane-1", rule3)   # DGO-2685: the lane's own promise says it is the lane's
        self.assertIn("you do not make a payment", rule3)
        self.assertIn("the step does not take it out of the lanes", rule3)
        self.assertNotIn("a person's hand", text)
        self.assertNotIn("end your turn", rule3)

    def test_the_brief_blocks_a_request_whose_only_step_left_is_his(self):
        # DGO-3556, msg 4675: every part live, Willi's sign-in the one step left — recorded as a promise, the request
        # stayed in the lanes and a new lane opened on «7 promise(s)»; `block` (DGO-3246) takes it out
        text = lanes.brief("lane-2", "opus", rec(9, "2026-11-01T10:00:00Z"), "Bina Solutions Main", T0, desk.parse_at,
                           "x")
        rule3 = next(line for line in text.splitlines() if line.startswith("3. "))
        self.assertIn("When that step is ALL that is left", rule3)
        self.assertIn("desk block 9 \"<the step, its link>\" --proof", rule3)
        self.assertIn("pinned message", rule3)
        self.assertLess(rule3.index("desk promise 9"), rule3.index("desk block 9"),
                        "a step among other work is still a promise; block only once it is all that is left")

    def test_no_lane_below_the_memory_floor_and_it_is_said(self):
        ln = make(self.door, self.clock, mem=lambda: 400)
        said = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [])
        self.assertIn("400 MB available", said)
        self.assertIn("400 MB available", ln.last["waiting"])
        self.tick(make(self.door, self.clock, mem=lambda: 600), [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 1, "600 MB is enough: only a crash guard, no capacity rule")

    def test_a_lane_opens_only_one_session_above_the_memory_guard(self):
        # the HP, 2026-12-17: the guard acts at ~360 MB and a session takes up to 330 — 600 MB passed the old fixed
        # floor and took the machine under the guard, which ended Claude Desktop with every session (DGO-3587)
        def lanes_at(mem, floor):
            ln = make(self.door, self.clock, mem=lambda: mem)
            ln.floor = lambda: floor
            return ln
        said = self.tick(lanes_at(600, 360), [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [])
        self.assertIn("a new lane session needs %d" % (360 + lanes.SESSION_MB), said)
        self.assertIn("the memory guard acts at 360", said)
        self.tick(lanes_at(800, 360), [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 1, "800 MB leaves the guard untouched after one more session")
        self.tick(lanes_at(600, -1), [rec(2, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 2, "a guard nobody can read stops nothing: the fixed floor holds")

    def test_sessions_started_together_each_need_their_room_above_the_guard(self):
        # a session just started has not yet taken its memory, and MemAvailable still reads as before it: at 800 MB the
        # first fits above a 360 MB guard, a second one seconds later would not (360 + 2 × 330); FRESH_S later the
        # room is read afresh
        ln = make(self.door, self.clock, mem=lambda: 800)
        ln.floor = lambda: 360
        self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 1)
        self.t[0] += 5
        said = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-01T10:00:01Z")])
        self.assertEqual(len(self.door.started), 1, said)
        self.assertIn("needs %d" % (360 + 2 * lanes.SESSION_MB), said)
        self.t[0] += lanes.FRESH_S
        self.tick(ln, [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-01T10:00:01Z")])
        self.assertEqual(len(self.door.started), 2)

    def test_the_guard_floor_is_read_as_earlyoom_reads_it(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".meminfo", delete=False) as f:
            f.write("MemTotal: 8136704 kB\nMemAvailable: 1036288 kB\nAnonPages: 6340608 kB\n")
        try:
            self.assertEqual(lanes.guard_floor_mb(f.name, percent=5), 360)   # 5 % of 7,376,896 kB, in MiB
            self.assertEqual(lanes.guard_floor_mb(f.name, percent=0), -1)
            self.assertEqual(lanes.guard_floor_mb(f.name, percent="1e400"), -1)
            self.assertEqual(lanes.guard_floor_mb("/nonexistent/meminfo"), -1)
        finally:
            os.unlink(f.name)

    def test_on_a_vm_office_the_hosts_free_memory_is_the_floor_and_an_unknown_host_starts_no_lane(self):
        # DGO-3169, the desk 2026-12-10: the VM had 2.6 GB available, Windows 472–609 MB free and a pagefile growing on C:
        def with_host(answer):
            ln = make(self.door, self.clock, mem=lambda: 2600)
            ln.host, ln.host_min_mb = (lambda: answer), 1500
            return ln
        ln = with_host((540, ""))
        said = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [], "2.6 GB in the VM does not start a lane on a host with 540 MB free")
        self.assertIn("the host under the VM has 540 MB free", said)
        self.assertIn("needs 1500", ln.last["waiting"])
        ln = with_host((None, "machine has no fresh fact of the host under this wsl VM"))
        said = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [], "a host that is not known is never guessed at")
        self.assertIn("the host's memory is not known — machine has no fresh fact", said)
        self.tick(with_host((-1, "")), [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 1, "an office with no VM under it: its own MemAvailable, as before")
        self.tick(with_host((1800, "")), [rec(2, "2026-11-01T10:05:00Z")])
        self.assertEqual(len(self.door.started), 2, "a host with 1.8 GB free takes a lane")

    def test_host_free_mb_reads_machines_fact_and_says_when_it_cannot(self):
        class R:
            def __init__(self, doc):
                self.body = json.dumps(doc).encode("utf-8")

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        asked = []

        def machine(doc):
            def urlopen(url, timeout=None):
                asked.append(url)
                if isinstance(doc, Exception):
                    raise doc
                return R(doc)
            return urlopen
        fact = {"os": "windows", "mem_total": 16805117952, "mem_free": 566231040, "age_s": 81, "short": True}
        self.assertEqual(lanes.host_free_mb("http://machine:8080/", machine({"engine_vm": "wsl", "host": fact})),
                         (540, ""))
        self.assertEqual(asked[-1], "http://machine:8080/api/power")
        drive = {**fact, "c_free": 52613328896, "c_total": 510795968512}         # DGO-4813: the drive, from the same fact
        self.assertEqual(lanes.host_drive("http://machine:8080/", machine({"engine_vm": "wsl", "host": drive})),
                         (52613328896, 510795968512))
        for doc in ({"engine_vm": "wsl", "host": fact}, {"engine_vm": "wsl", "host": None}, {"engine_vm": "lima",
                    "host": drive}, {"engine_vm": ""}, [], OSError("connection refused")):
            self.assertIsNone(lanes.host_drive(urlopen=machine(doc)), doc)
        hmb, why = lanes.host_free_mb(urlopen=machine({"engine_vm": "wsl", "host_os": "", "host": None}))
        self.assertEqual((hmb, why), (None, "machine has no fresh fact of the host under this wsl VM"),
                         "a stale fact on WSL (machine says host: null) is unknown, not «no host»")
        hmb, why = lanes.host_free_mb(urlopen=machine(OSError("connection refused")))
        self.assertIsNone(hmb)
        self.assertIn("machine did not answer", why)
        self.assertEqual(lanes.host_free_mb(urlopen=machine({"engine_vm": "", "host_os": "", "host": None})), (-1, ""),
                         "bare Linux: nothing under it")
        # DGO-3882: an office whose compiled app list has no machine (Examplex) — nobody to ask, its lanes start; a machine
        # that is declared and down stays unknown (the MacBook's Lima kernel is plain Linux too: the second reader)
        import socket
        import tempfile
        import urllib.error
        gone = urllib.error.URLError(socket.gaierror(-3, "Try again"))
        with tempfile.TemporaryDirectory() as d:
            def put(name, text):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
                return os.path.join(d, name)
            plain = put("plain", "Linux version 6.12.121+deb13-amd64 (person12-x@example.com)\n")
            wsl = put("wsl", "Linux version 5.15.146.1-microsoft-standard-WSL2 (root@65c757a075e2)\n")
            without = put("without.json", json.dumps({"apps": [{"app": "azaria-group"}, {"app": "azaria"}]}))
            with_m = put("with.json", json.dumps({"apps": [{"app": "azaria-group"}, {"app": "machine"}]}))
            self.assertEqual(lanes.host_free_mb(urlopen=machine(gone), apps_file=without, proc_version=plain), (-1, ""),
                             "a server with no machine app (Examplex): the machine itself, its lanes start")
            hmb, why = lanes.host_free_mb(urlopen=machine(gone), apps_file=with_m, proc_version=plain)
            self.assertEqual((hmb, why[:22]), (None, "machine did not answer"),
                             "a declared machine stopped or restarting (no DNS name either): unknown, as before")
            hmb, _ = lanes.host_free_mb(urlopen=machine(gone), apps_file=without, proc_version=wsl)
            self.assertIsNone(hmb, "WSL with no machine app: the host under it stays unknown (the C: drive)")
            hmb, _ = lanes.host_free_mb(urlopen=machine(gone), apps_file=without, proc_version=os.path.join(d, "x"))
            self.assertIsNone(hmb, "a kernel that cannot be read: unknown")
            hmb, _ = lanes.host_free_mb(urlopen=machine(gone), apps_file=os.path.join(d, "none.json"),
                                        proc_version=plain)
            self.assertIsNone(hmb, "an app list that cannot be read is not «no machine»")
            self.assertIsNone(lanes.machine_declared(put("empty.json", json.dumps({"apps": []}))),
                              "an empty list names nothing: unknown")
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "relay_group.py"), encoding="utf-8").read()
        self.assertIn("host=lambda: lanes.host_free_mb(", src, "the relay's lanes ask the host")

    def test_a_lane_is_the_next_requests_after_its_time(self):
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln = make(self.door, self.clock, spec="sonnet")
        self.tick(ln, recs)
        self.t[0] += lanes.LANE_S
        self.door.running.clear()              # time up; its worker has stopped
        self.tick(ln, recs)                    # msg 1 rests, msg 2 goes to the same session
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(ln.keys_held(self.r), {"%s:2" % GROUP})

    def test_a_door_that_refuses_leaves_the_lane_free(self):
        def refuse(*a):
            raise ConnectionError("the agent door did not start a session: HTTP 503")
        ln = lanes.Lanes("opus", start=refuse, busy=lambda s: True, adopt=lambda s: "", catalog=lambda: CATALOG,
                         send=None, mem=lambda: 4000, clock=self.clock, log=lambda m: None)
        said = ln.tick(self.r, [rec(1, "2026-11-01T10:00:00Z")], "g", desk.OPEN, desk.parse_at)
        self.assertIn("not started", said)
        self.assertEqual(ln.keys_held(self.r), set())

    def test_three_unfinished_tries_and_the_request_waits_until_it_moves(self):
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        for _ in range(3):
            self.tick(ln, recs)
            self.door.running.clear()
            self.t[0] += lanes.GRACE_S + 60
            self.tick(ln, recs)                # its worker stopped: rests
            self.t[0] += lanes.COOL_S
        n = len(self.door.given())
        self.tick(ln, recs)
        self.assertEqual(len(self.door.given()), n, "three tries, nothing new since: not a fourth")
        recs[0]["updated"] = desk.iso(self.t[0] - 2 * 3600) if hasattr(desk, "iso") else \
            __import__("time").strftime("%Y-%m-%dT%H:%M:%SZ", __import__("time").gmtime(self.t[0] - 2 * 3600))
        self.tick(ln, recs)                    # he said «זה לא עובד» (the record moved): taken again
        self.assertEqual(len(self.door.given()), n + 1)

    def test_after_three_tries_only_a_stamped_promise_not_a_lanes_moves_it(self):
        # DGO-2685: a new promise re-arms a parked request — unless it is a lane's (or the answerer's) own, the loop
        # the item's reader found; an unstamped promise moves nothing, as before
        import time as _t
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        for _ in range(3):
            self.tick(ln, recs)
            self.door.running.clear()
            self.t[0] += lanes.GRACE_S + 60
            self.tick(ln, recs)                # its worker stopped: rests
            self.t[0] += lanes.COOL_S
        n = len(self.door.given())
        just = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(self.t[0] - 60))
        for by, taken in ((None, False), ("lane-1", False), ("Lane-2", False), ("desk", False),
                          ("worker local_abc", True)):
            with self.subTest(by=by):
                p = {"what": "the next step", "at": just, "due": just, "kept": False}
                if by:
                    p["by"] = by
                recs[0]["promises"] = [p]
                self.tick(ln, recs)
                self.assertEqual(len(self.door.given()) > n, taken)
        # …and no loop: the re-armed round ends unfinished too, its rest begins after the promise, so it waits again
        m = len(self.door.given())
        self.door.running.clear()
        self.t[0] += lanes.GRACE_S + 60
        self.tick(ln, recs)                    # that worker stopped: rests, `last` now later than the promise
        self.t[0] += 60
        self.tick(ln, recs)
        self.assertEqual(len(self.door.given()), m, "the same promise does not re-arm it twice")

    def test_a_request_no_worker_finished_is_never_abandoned(self):
        """msg 2917, measured on the HP 2026-12-03: 83 requests open, 0 eligible for a lane, and 47 of them held by
        nothing but «gave up after three tries» — three of four lanes empty while the owner waited. The wait stays
        (a worker that stopped three times without moving it should not burn a fourth round at once) but it is a
        wait: it doubles, it is capped, and the request comes back to a lane by itself with no new word from him."""
        recs = [rec(1, "2026-11-01T10:00:00Z")]
        ln = make(self.door, self.clock, spec="opus")
        for i in range(3):
            self.tick(ln, recs)
            self.door.running.clear()
            self.t[0] += lanes.GRACE_S + 60
            self.tick(ln, recs)                 # its worker stopped: rests
            if i < 2:
                self.t[0] += self.rest_now()         # that rest run out, so the next round is really round i+2
        n = len(self.door.given())
        rest = lanes.rest_of(self.r.h[lanes.REST]["%s:1" % GROUP])
        self.assertGreater(rest[0] - self.t[0], lanes.COOL_S, "the fourth round waits longer than the third")
        self.assertLessEqual(rest[0] - self.t[0], lanes.REST_MAX_S, "and never longer than the cap")
        self.t[0] += lanes.REST_MAX_S               # however long it took, nothing here is for ever
        self.tick(ln, recs)
        self.assertEqual(len(self.door.given()), n + 1, "the request comes back to a lane by itself")

    def rest_now(self):
        """How much of its rest a request still has (the test advances exactly that, no more)."""
        return max(0.0, lanes.rest_of(self.r.h[lanes.REST]["%s:1" % GROUP])[0] - self.t[0]) + 1
    def test_rest_seconds_doubles_and_stops_at_the_cap(self):
        self.assertEqual(lanes.rest_seconds(1, lanes.COOL_S), lanes.COOL_S)
        self.assertEqual(lanes.rest_seconds(3, lanes.COOL_S), 2 * lanes.COOL_S)
        self.assertEqual(lanes.rest_seconds(4, lanes.COOL_S), 4 * lanes.COOL_S)
        self.assertEqual(lanes.rest_seconds(40, lanes.COOL_S), lanes.REST_MAX_S)

    def test_a_request_the_answerer_just_touched_is_left_to_it(self):
        import time as _t
        recent = _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(self.t[0] - 300))
        r1 = rec(1, "2026-11-01T10:00:00Z")
        r1["updated"] = recent
        self.tick(make(self.door, self.clock), [r1, rec(2, "2026-11-02T10:00:00Z")])
        self.assertEqual(self.door.given(), ["2"])

    def test_the_last_turn_of_the_door_is_the_answerers(self):
        ln = lanes.Lanes(None, start=self.door.start, send=self.door.send, busy=self.door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, room=lambda: 1, clock=self.clock,
                         log=lambda m: None)
        said = self.tick(ln, [rec(n, "2026-11-%02dT10:00:00Z" % n) for n in (1, 2, 3)])
        self.assertEqual(self.door.given(), ["1"], "one free turn: one hand-over")
        self.assertIn("turns are full", said)
        self.assertIn("turns are full", ln.last["waiting"], "the status names why no lane starts (DGO-3942)")

    def test_one_new_session_per_window(self):
        ln = make(self.door, self.clock)
        self.tick(ln, [rec(n, "2026-11-%02dT10:00:00Z" % n) for n in (1, 2, 3, 4)])
        self.assertEqual(len(self.door.started), 1, "a start can take the door 240 s: one per window")
        for _ in range(3):
            self.t[0] += 600
            self.tick(ln, [rec(n, "2026-11-%02dT10:00:00Z" % n) for n in (1, 2, 3, 4)])
        self.assertEqual(sorted(self.door.given()), ["1", "2", "3", "4"])
        self.assertEqual(ln.last["busy"], 4)

    def test_a_start_lost_in_the_doors_line_is_given_up_after_a_lanes_time(self):
        door = Door()
        door.start = lambda text, settings, marker: (door.started.append(("pending-x", text, settings, marker))
                                                     or "pending-x")
        ln = lanes.Lanes("opus", start=door.start, send=door.send, busy=door.busy, adopt=lambda s: s,
                         catalog=lambda: CATALOG, mem=lambda: 4000, clock=self.clock, log=lambda m: None)
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        ln.tick(self.r, recs, "g", desk.OPEN, desk.parse_at)
        self.t[0] += lanes.LANE_S
        ln.tick(self.r, recs, "g", desk.OPEN, desk.parse_at)   # time up while pending: msg 1 rests, a new start
        self.assertEqual(len(door.started), 2)

    def test_agent_refused_reads_the_workers_own_last_turn(self):
        import tempfile
        import relay_group
        import dropped
        row = {"model": {"provider": "deepseek-official", "model": "deepseek-flash"}}
        refused = [{"type": "turn.start", "at": "2026-12-13T18:11:00Z"},
                   {"type": "turn.end", "at": "2026-12-13T18:11:05Z", "reason": {"kind": "error", "error": {
                       "status": 402, "message": "Insufficient Balance"}}}]
        ordinary = [{"type": "turn.end", "at": "2026-12-13T18:11:05Z", "reason": {"kind": "end_turn"}}]

        def door(evs, fail=False):
            def call(method, path, body, tp, timeout=60, door=None):
                if fail:
                    raise ConnectionError("the agent door: HTTP 502")
                return {"events": evs} if "/messages" in path else row
            return call
        rec_file = os.path.join(tempfile.mkdtemp(), "dropped.json")
        with unittest.mock.patch.dict(os.environ, {"DROPPED_FILE": rec_file}), \
                unittest.mock.patch.object(relay_group, "log", lambda m: None):
            with unittest.mock.patch.object(relay_group, "door_json", door(refused)):
                self.assertEqual(relay_group.agent_refused("s1", ""), "deepseek-official")
                self.assertTrue(dropped.is_down("deepseek-official"), "its first refusal is recorded")
                self.assertEqual(relay_group.agent_refused("s1", ""), "deepseek-official", "read again: still refused")
            with unittest.mock.patch.object(relay_group, "door_json", door(ordinary)):
                self.assertEqual(relay_group.agent_refused("s2", ""), "", "an ordinary end, the provider down or not")
            with unittest.mock.patch.object(relay_group, "door_json", door(refused, fail=True)):
                self.assertEqual(relay_group.agent_refused("s3", ""), "", "a door that cannot say: the try counts")

    def test_the_answerers_sweep_skips_what_a_lane_carries(self):
        import relay_group
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        held = frozenset({"%s:1" % GROUP})
        told = []
        with unittest.mock.patch.object(relay_group.desk, "prune", lambda r, t: 0), \
                unittest.mock.patch.object(relay_group.desk, "all_records", lambda r: recs), \
                unittest.mock.patch.object(relay_group, "agent_busy", lambda s, p: False), \
                unittest.mock.patch.object(relay_group, "tell_agent", lambda s, text, p, group=False: told.append(text)):
            said, handed = relay_group.sweep(None, "local_x", "", 0, held)
        self.assertTrue(handed, said)
        self.assertIn("msg 2", told[0])
        self.assertNotIn("msg 1 ", told[0])

    def examplen(self):
        """msg 2683's case: eight of his messages under DGO-1802, each answered with the same status by its own session."""
        recs = [rec(n, "2026-11-20T%02d:00:00Z" % h) for n, h in ((2546, 9), (2555, 10), (2559, 11), (2564, 12))]
        for r in recs:
            r["items"] = ["DGO-1802"]
        return recs + [rec(2600, "2026-11-20T13:00:00Z")]

    def test_one_lane_per_item_and_it_is_told_the_items_other_messages(self):
        recs = self.examplen()
        ln = make(self.door, self.clock)
        for _ in range(4):                     # four free lanes, four windows
            self.tick(ln, recs)
            self.t[0] += 600
        self.assertEqual(self.door.given(), ["2546", "2600"], "the item's oldest message only, and the other item")
        text = self.door.started[0][1]
        self.assertIn("3 more open message(s)", text)
        for n in (2555, 2559, 2564):
            self.assertIn("- msg %d " % n, text)
        self.assertIn("desk answer <each>", text)
        self.assertNotIn("more open message", self.door.started[1][1], "an item with one message: no such line")

    def test_an_older_message_of_an_item_a_lane_carries_is_not_taken(self):
        recs = self.examplen()
        held = {"%s:2559" % GROUP}             # a lane took 2559 before 2546 came back from its rest
        got = lanes.candidates(recs, held, {}, T0 + 86400, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [2600])

    def test_when_the_items_lane_is_done_its_next_open_message_gets_one_lane(self):
        recs = self.examplen()
        ln = make(self.door, self.clock, spec="opus")
        self.tick(ln, recs)
        recs[0]["state"] = "done"              # 2546 done; 2555 was not closed with it
        self.door.running.clear()
        self.t[0] += lanes.GRACE_S + 60
        self.tick(ln, recs)
        self.assertEqual(self.door.given(), ["2546", "2555"])
        self.assertIn("2 more open message(s)", self.door.sent[-1][1])

    def test_a_request_with_no_item_is_its_own(self):
        a, b = rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")
        a["items"], b["items"] = [], []
        got = lanes.candidates([a, b], set(), {}, T0, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [1, 2])
        self.assertEqual(lanes.siblings(a, [a, b], desk.OPEN), [])

    def test_an_item_a_request_only_touched_never_joins_it_to_that_items_lane(self):
        """DGO-3363: DGO-3299 and DGO-3317, touched by four open requests (4661, 4665, 4673, 4716), held them behind one
        lane, and a lane carrying one was told of the others as «the same item»."""
        a, b = rec(4661, "2026-11-20T10:00:00Z"), rec(4673, "2026-11-20T11:00:00Z")
        a["items"], a["holder"] = ["DGO-3317", "DGO-3299"], "DGO-3317"
        b["items"], b["holder"] = ["DGO-3320", "DGO-3299"], "DGO-3320"
        got = lanes.candidates([a, b], set(), {}, T0 + 86400, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [4661, 4673], "two holders, two lanes")
        held = {"%s:4661" % GROUP}
        got = lanes.candidates([a, b], held, {}, T0 + 86400, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [4673], "a lane on 4661 holds no item 4673 only touched")
        self.assertEqual(lanes.siblings(a, [a, b], desk.OPEN), [])
        text = lanes.brief("lane-1", "opus", a, "Bina Solutions Main", T0, desk.parse_at, "m")
        self.assertIn("Items: DGO-3317 holds it; it touched DGO-3299 —", text)
        one = dict(a, items=["DGO-3317, DGO-3299,"])  # an old entry of two, as one word: no phantom item (the reader)
        self.assertIn("Items: DGO-3317 holds it; it touched DGO-3299 —", lanes.brief(
            "lane-1", "opus", one, "Bina Solutions Main", T0, desk.parse_at, "m"))
        del a["holder"], b["holder"]           # taken before the holder existed: every item joins, as before
        got = lanes.candidates([a, b], set(), {}, T0 + 86400, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [4661])
        self.assertIn("Items: DGO-3299, DGO-3317 —", lanes.brief("lane-1", "opus", a, "Bina Solutions Main", T0,
                                                                 desk.parse_at, "m"))

    def test_a_resting_request_rests_its_item(self):
        """DGO-2718, 2026-12-02: its eight messages came to lane-2 as 2727, 2737 and 2753 within an hour, each turn on
        the same blocker, because a rest held one message and the next lane took the item through the next one."""
        recs, t = self.examplen(), T0 + 86400
        rest = {"%s:2546" % GROUP: json.dumps({"until": t + 3600, "tries": 1, "last": t - 600})}
        got = lanes.candidates(recs, set(), rest, t, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [2600], "2555, 2559 and 2564 rest with 2546's item")

    def test_a_message_of_a_resting_item_that_moved_since_is_taken(self):
        recs, t = self.examplen(), T0 + 86400
        rest = {"%s:2546" % GROUP: json.dumps({"until": t + 3600, "tries": 1, "last": t - 3600})}
        recs[2]["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t - 2400))   # his correction, after the rest
        got = lanes.candidates(recs, set(), rest, t, desk.OPEN, desk.parse_at)
        self.assertEqual([r["message_id"] for r in got], [2559, 2600])

    def test_a_routed_request_is_held_out_of_the_lanes_until_released(self):
        """route.hold (DGO-2753): a request routed to the model he chose is that session's — no lane takes it until
        the route ends, release gives it back at once, and no try is counted for it."""
        r, t = FakeRedis(), T0 + 86400
        recs, key = [rec(2562, "2026-11-27T08:00:00Z")], "%s:2562" % GROUP
        lanes.hold(r, key, t + 7200, clock=lambda: t)
        until, tries, _ = lanes.rest_of(r.h[lanes.REST][key])
        self.assertEqual((until, tries), (t + 7200, 0))
        self.assertEqual(lanes.candidates(recs, set(), r.h[lanes.REST], t + 60, desk.OPEN, desk.parse_at), [])
        lanes.hold(r, key, t + 120, clock=lambda: t + 120)                    # route.release: until = now
        got = lanes.candidates(recs, set(), r.h[lanes.REST], t + 121, desk.OPEN, desk.parse_at)
        self.assertEqual([x["message_id"] for x in got], [2562])

    def test_a_hold_outlives_the_holding_sessions_own_desk_take(self):
        """The second reader, 2026-12-03: the route's session runs `desk take N DGO-…` (its brief's rule 3), which moves
        the record — a hold that a move voided gave the request to a lane 32 minutes later, beside the session."""
        r, t = FakeRedis(), T0 + 86400
        recs, key = [rec(2562, "2026-11-27T08:00:00Z")], "%s:2562" % GROUP
        lanes.hold(r, key, t + 3 * 3600, clock=lambda: t)
        recs[0]["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t + 60))   # the session's desk take
        for later in (20 * 60, 32 * 60, 2 * 3600):
            got = lanes.candidates(recs, set(), r.h[lanes.REST], t + later, desk.OPEN, desk.parse_at)
            self.assertEqual(got, [], "held at +%d min" % (later // 60))
        self.assertFalse(lanes.held_by_route(json.dumps({"until": t, "tries": 1, "last": t})), "a worker's rest")


class ARequestCostIsTheDeltaOfItsLaneSession(unittest.TestCase):
    """DGO-3507, msg 5002: cost per request. A lane keeps one session; the request's cost is the session's costMeter
    delta between taking it and leaving it (costs.py)."""

    def test_the_base_is_noted_when_a_lane_takes_the_request_and_closed_when_it_leaves(self):
        import costs
        t = [T0]
        door, r = Door(), FakeRedis()
        spent = {"local_0001": 1.0}
        ln = lanes.Lanes("1", start=door.start, send=door.send, busy=door.busy, adopt=lambda s: "",
                         catalog=lambda: CATALOG, mem=lambda: 4000, mode="bypassPermissions", clock=lambda: t[0],
                         log=lambda m: None, waiting=door.waiting, cancel=door.cancel, cost=lambda s: spent.get(s))
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z"), rec(3, "2026-11-03T10:00:00Z")]
        ln.tick(r, recs, "Bina Surface", desk.OPEN, desk.parse_at)
        key1 = "%s:1" % GROUP
        self.assertEqual(costs.entries(r, key1)[0]["base"], 1.0)
        spent["local_0001"] = 1.6                 # it worked: the session spent 0.6 on msg 1
        recs[0]["state"] = "done"
        door.running.clear()
        t[0] += 600
        ln.tick(r, recs, "Bina Surface", desk.OPEN, desk.parse_at)     # takes msg 2 on the same session
        self.assertEqual(costs.total(r, key1, lambda s: 9.0), 0.6)     # frozen: later spend is not msg 1's
        key2 = "%s:2" % GROUP
        row = costs.entries(r, key2)[0]
        self.assertEqual(row["base"], 1.6)
        self.assertNotIn("until", row)
        self.assertAlmostEqual(costs.total(r, key2, lambda s: 2.1), 0.5)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
