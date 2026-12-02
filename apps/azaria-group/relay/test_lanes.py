#!/usr/bin/env python3
"""The desk's lanes (lanes.py), without redis or the door:
    python3 apps/azaria-group/relay/test_lanes.py
Each case is a part of the stall measured on 2026-11-27 (DGO-2620): 65 requests open, 592 promises, nothing delivered."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import desk    # noqa: E402
import lanes   # noqa: E402

GROUP = -1001234567895
T0 = desk.parse_at("2026-11-27T10:00:00Z")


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
    raise urllib.error.HTTPError("http://bina-ds:3081/v1/sessions/%s/cancel" % sid, 409, "Conflict", {},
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

    def test_the_owners_four_by_default_newest_model_of_each(self):
        self.assertEqual([f for _, f in lanes.plan(None)], ["opus", "opus", "sonnet", "sonnet"])
        self.assertEqual(lanes.plan(""), [])
        self.assertEqual([f for _, f in lanes.plan("opus, gpt, sonnet")], ["opus", "sonnet"])
        self.assertEqual(lanes.model_of("sonnet", CATALOG), "claude-sonnet-5-5")
        self.assertEqual(lanes.model_of("opus", CATALOG), "claude-opus-5-5")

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
        self.assertEqual(settings, {"model": "claude-opus-5-5", "mode": "bypassPermissions"})
        self.assertEqual(self.door.started[1][2]["model"], "claude-opus-5-5")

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
        self.t[0] += lanes.LANE_S
        self.tick(ln, recs)                    # time up; its session still works: the lane waits for it
        self.assertEqual(self.door.given(), ["1"])
        self.t[0] += lanes.LANE_S
        self.tick(ln, recs)                    # a whole lane's time more: left behind, a new session takes msg 2
        self.assertEqual(self.door.given(), ["1", "2"])
        self.assertEqual(len(self.door.started), 2)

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
                         catalog=lambda: CATALOG, clock=self.clock, log=lambda m: None, waiting=self.door.waiting)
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
                           cancel=cancel or refuse_409)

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
                         waiting=self.door.waiting, cancel=self.door.cancel)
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
        self.assertIn("you do not make a payment", rule3)
        self.assertIn("the step does not take it out of the lanes", rule3)
        self.assertNotIn("a person's hand", text)
        self.assertNotIn("end your turn", rule3)

    def test_no_lane_below_the_memory_floor_and_it_is_said(self):
        ln = make(self.door, self.clock, mem=lambda: 400)
        said = self.tick(ln, [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(self.door.started, [])
        self.assertIn("400 MB available", said)
        self.assertIn("400 MB available", ln.last["waiting"])
        self.tick(make(self.door, self.clock, mem=lambda: 600), [rec(1, "2026-11-01T10:00:00Z")])
        self.assertEqual(len(self.door.started), 1, "600 MB is enough: only a crash guard, no capacity rule")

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

    def test_the_answerers_sweep_skips_what_a_lane_carries(self):
        import relay_group
        recs = [rec(1, "2026-11-01T10:00:00Z"), rec(2, "2026-11-02T10:00:00Z")]
        held = frozenset({"%s:1" % GROUP})
        told = []
        with unittest.mock.patch.object(relay_group.desk, "prune", lambda r, t: 0), \
                unittest.mock.patch.object(relay_group.desk, "all_records", lambda r: recs), \
                unittest.mock.patch.object(relay_group, "agent_busy", lambda s, p: False), \
                unittest.mock.patch.object(relay_group, "tell_agent", lambda s, text, p: told.append(text)):
            said, handed = relay_group.sweep(None, "local_x", "", 0, held)
        self.assertTrue(handed, said)
        self.assertIn("msg 2", told[0])
        self.assertNotIn("msg 1 ", told[0])


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
