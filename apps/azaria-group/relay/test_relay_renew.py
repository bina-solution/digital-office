#!/usr/bin/env python3
"""The group's session renewed when it can no longer take a message, and the relay's status (DGO-2501), without
Telegram, redis or a door:
    python3 apps/azaria-group/relay/test_relay_renew.py
Measured on the HP 2026-11-25: the session that answered the group had a full context window since 11-23 ~09:25Z
(«Compacting automatically didn't help»), the sweep's text sat in its composer, and the door refused every message
for two days with «the composer is not empty». These checks pin which refusals renew the session and which never do,
the gap between two renewals, the silent session, the file that keeps the new id across restarts, and the status."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.pop("DGO_AGENT_TOKEN", None)   # the relay reads the former name too: never the runner's (until cli-108)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import relay_group     # noqa: E402

# the relay's cursor in a folder of these tests' own — never the machine's /state/last-id, a real path (in the relay's
# container too): a cursor another run left there made a loop test skip its message (measured 2026-11-25)
os.environ["STATE_FILE"] = os.path.join(tempfile.mkdtemp(), "last-id")    # set, never setdefault (the reader)

COMPOSER = ('the agent door did not take the message: HTTP 502 {"error":"nothing was sent: the composer is not empty '
            '(a draft of the owner\'s, or the click did not land in it)","code":"not-sent"}')
GONE = 'the agent door did not take the message: HTTP 404 {"error":"the app has no session local_x","code":"no-session"}'
BUSY = 'the agent door did not take the message: HTTP 409 {"error":"the session is mid-turn (busy); nothing was sent'
OTHER_PAGE = ('the agent door did not take the message: HTTP 409 {"error":"the app shows another page than this '
              'session; nothing was sent","code":"not-focused"}')
DOOR_DOWN = "the agent door did not take the message: [Errno 111] Connection refused"
# as the relay logged it on 2026-12-04 09:04Z (the door's code appended last by tell_agent)
AT_PROMPT = ('the agent door did not take the message: HTTP 409 {"error":"the session waits on the owner (permission '
             'prompt); nothing was sent — it is answered on its screen","code":"waiting"} "code":"waiting"')


class Clock:
    def __init__(self):
        self.t = 2_000_000.0

    def __call__(self):
        return self.t


class AnswererTests(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "session")
        self.clock = Clock()
        self.started = []

    def make(self, given="local_old", **kw):
        def start(text):
            self.started.append(text)
            return "local_new%d" % len(self.started)
        return relay_group.Answerer(given, self.path, start, clock=self.clock, **kw)

    def test_a_full_composer_renews_after_ten_minutes(self):
        a = self.make()
        self.assertFalse(a.refused(COMPOSER))
        self.clock.t += 599
        self.assertFalse(a.refused(COMPOSER))
        self.clock.t += 1
        self.assertTrue(a.refused(COMPOSER), "600 s of a refusal a new session cures")

    def test_a_gone_session_renews_too(self):
        a = self.make()
        a.refused(GONE)
        self.clock.t += 600
        self.assertTrue(a.refused(GONE))

    def test_the_renewal_comes_no_later_than_the_stuck_notice(self):
        # the loop asks the Answerer first: when both are due on the same round the group gets «renewed», not «stuck»
        a = self.make()
        stuck = relay_group.Stuck(tell_after=600, clock=self.clock)
        for _ in range(40):
            wait, due = stuck.failed("1-0", COMPOSER)
            renew = a.refused(COMPOSER)
            if due:
                self.assertTrue(renew, "the stuck notice would go out before the session is renewed")
                return
            if renew:
                return
            self.clock.t += wait
        self.fail("neither came in 40 rounds")

    def test_the_doors_prompt_refusal_as_tell_agent_raises_it_is_one_the_answerer_reads(self):
        import io
        import urllib.error

        def at_prompt(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 409, "conflict", {}, io.BytesIO(
                b'{"error":"the session waits on the owner (permission prompt); nothing was sent \xe2\x80\x94 it is '
                b'answered on its screen","code":"waiting"}'))
        saved, saved_sleep = relay_group.urllib.request.urlopen, relay_group.time.sleep
        saved_tok = os.environ.get("DGO_AGENT_TOKEN")
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = at_prompt, lambda s: None
            with self.assertRaises(ConnectionError) as cm:
                relay_group.tell_agent("local_x", "hello", "/nonexistent")
        finally:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = saved, saved_sleep
            if saved_tok is None:
                os.environ.pop("DGO_AGENT_TOKEN", None)
            else:
                os.environ["DGO_AGENT_TOKEN"] = saved_tok
        self.assertTrue(any(p in str(cm.exception) for p in relay_group.Answerer.AT_PROMPT), str(cm.exception))

    def test_a_door_that_cannot_say_keeps_a_left_session_counted_and_a_gone_one_waits_for_nothing(self):
        import io
        import urllib.error

        def answer(code):
            def f(req, timeout=0):
                raise urllib.error.HTTPError(req.full_url, code, "x", {}, io.BytesIO(b"{}"))
            return f
        saved, saved_tok = relay_group.urllib.request.urlopen, os.environ.get("DGO_AGENT_TOKEN")
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen = answer(502)
            self.assertEqual(relay_group.agent_waiting("local_x", "/nonexistent", unknown="?"), "?")
            self.assertEqual(relay_group.agent_waiting("local_x", "/nonexistent"), "", "the default is as before")
            relay_group.urllib.request.urlopen = answer(404)
            self.assertEqual(relay_group.agent_waiting("local_x", "/nonexistent", unknown="?"), "")
        finally:
            relay_group.urllib.request.urlopen = saved
            if saved_tok is None:
                os.environ.pop("DGO_AGENT_TOKEN", None)
            else:
                os.environ["DGO_AGENT_TOKEN"] = saved_tok

    def test_the_sweeps_busy_stops_a_clock_a_prompt_started(self):
        # the loop says the sweep's «busy» to the Answerer as a mid-turn refusal (relay_group.py, after sweep())
        a = self.make()
        a.refused(AT_PROMPT)
        self.clock.t += 700
        self.assertFalse(a.refused("the sweep: the session is mid-turn"))
        self.assertIsNone(a.dead_since, "answered on its screen, then working")

    def test_a_session_at_a_prompt_renews_after_ten_minutes_and_is_left_there(self):
        # msg 2369/3149: nobody answers the group's session's prompt — after ten minutes a new session takes the group
        a = self.make()
        a.refused(AT_PROMPT)
        self.clock.t += 599
        self.assertFalse(a.refused(AT_PROMPT))
        self.clock.t += 1
        self.assertTrue(a.refused(AT_PROMPT), "600 s at a prompt nobody answers")
        a.renew("brief", "at a prompt")
        self.assertEqual(a.left, ["local_old"], "left at its prompt, and counted")

    def test_busy_after_a_prompt_stops_its_clock(self):
        # the session is working again: its prompt was answered — a later prompt starts a clock of its own
        a = self.make()
        a.refused(AT_PROMPT)
        self.clock.t += 500
        self.assertFalse(a.refused(BUSY))
        self.assertIsNone(a.dead_since)
        self.clock.t += 500
        self.assertFalse(a.refused(AT_PROMPT), "a fresh prompt, not 1000 s of one")
        self.clock.t += 600
        self.assertTrue(a.refused(AT_PROMPT))

    def test_busy_never_stops_a_dead_sessions_clock(self):
        a = self.make()
        a.refused(COMPOSER)
        self.clock.t += 300
        a.refused(BUSY)
        self.clock.t += 300
        self.assertTrue(a.refused(COMPOSER), "unchanged for DEAD")

    def test_one_session_left_at_a_prompt_holds_the_next_stop_until_it_waits_no_more(self):
        waits = {"local_old": "permission prompt"}
        a = self.make(waiting_fn=lambda sid: waits.get(sid, ""))
        a.refused(AT_PROMPT)
        self.clock.t += 600
        self.assertTrue(a.refused(AT_PROMPT))
        a.renew("brief", "at a prompt")
        for _ in range(12):                    # the new session stops at the same prompt: no second one is left
            self.clock.t += 1800
            self.assertFalse(a.refused(AT_PROMPT))
        self.assertIsNone(a.dead_since)
        waits.clear()                          # the first one waits no more (gone, or answered on its screen)
        a.refused(AT_PROMPT)
        self.clock.t += 600
        self.assertTrue(a.refused(AT_PROMPT))
        self.assertEqual(a.left, [])

    def test_a_prompt_soon_after_a_renewal_waits_the_gap(self):
        a = self.make(waiting_fn=lambda sid: "")
        a.renew("brief", "no-session")
        self.clock.t += 60
        a.refused(AT_PROMPT)
        self.clock.t += 600
        self.assertFalse(a.refused(AT_PROMPT), "1800 s since the last renewal not yet passed")
        self.clock.t += 1200
        self.assertTrue(a.refused(AT_PROMPT))

    def test_the_sweep_says_a_session_busy_at_a_prompt_as_the_door_does(self):
        # a session that stopped at a prompt after taking the last message: only the sweep would ever notice it
        import types
        rec = {"chat_id": -100, "message_id": 7}
        stub = types.SimpleNamespace(prune=lambda r, t: 0, all_records=lambda r: [rec],
                                     open_requests=lambda recs, t, s, held=(): list(recs),
                                     sweep_text=lambda recs, t: "x")
        asks = {"v": "permission prompt"}
        names = ("desk", "commands", "agent_busy", "agent_waiting", "tell_agent")
        saved = {n: getattr(relay_group, n) for n in names}
        relay_group.desk, relay_group.commands = stub, None
        relay_group.agent_busy = lambda s, tp: True
        relay_group.agent_waiting = lambda s, tp: asks["v"]
        relay_group.tell_agent = lambda *a, **k: self.fail("never handed to a session that waits")
        try:
            with self.assertRaises(ConnectionError) as cm:
                relay_group.sweep(None, "local_x", "/nonexistent", 3600)
            self.assertTrue(str(cm.exception).startswith("the agent door"), "the loop's except keeps it, never raises")
            self.assertTrue(any(p in str(cm.exception) for p in relay_group.Answerer.AT_PROMPT), "the Answerer reads it")
            asks["v"] = ""                     # only busy: a turn that ends by itself, as before
            self.assertEqual(relay_group.sweep(None, "local_x", "/nonexistent", 3600),
                             ("1 open, the session is busy", False))
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)

    def test_the_sweep_never_wakes_a_session_a_person_stopped(self):
        # msg 6845 «זה עדיין רץ!!!!!»: the owner stopped the home session and the next sweep woke it (DGO-3936)
        import types
        rec = {"chat_id": -100, "message_id": 7}
        stub = types.SimpleNamespace(prune=lambda r, t: 0, all_records=lambda r: [rec],
                                     open_requests=lambda recs, t, s, held=(): list(recs),
                                     sweep_text=lambda recs, t: "x")
        stop = {"kind": "aborted", "reason": {"kind": "user"}}
        events = {"v": [{"type": "turn.start"}, {"type": "turn.end", "at": "2026-12-21T16:03:38Z", "reason": stop}]}
        told = []
        names = ("desk", "commands", "agent_busy", "door_json", "tell_agent", "on_group_model")
        saved = {n: getattr(relay_group, n) for n in names}
        relay_group.desk, relay_group.commands = stub, None
        relay_group.agent_busy = lambda s, tp: False
        relay_group.door_json = lambda m, p, b, tp, timeout=60, door=None: {"events": events["v"]}
        relay_group.tell_agent = lambda *a, **k: told.append(a)
        relay_group.on_group_model = lambda s, tp: None
        try:
            said, handed = relay_group.sweep(None, "local_x", "/nonexistent", 3600)
            self.assertFalse(handed)
            self.assertIn("a person stopped local_x at 2026-12-21T16:03:38Z", said)
            self.assertEqual(told, [])
            # the person writes again: a new message after the stop — the sweep hands the desk as before
            events["v"] = events["v"] + [{"type": "user", "text": "המשך"}]
            self.assertEqual(relay_group.sweep(None, "local_x", "/nonexistent", 3600)[1], True)
            # a turn that ended by itself, or by the model's limit, is no person's stop
            events["v"] = [{"type": "turn.end", "reason": {"kind": "aborted", "reason": {"kind": "limit"}}}]
            self.assertEqual(relay_group.agent_stopped("local_x", ""), "")
            events["v"] = [{"type": "turn.end", "reason": {"kind": "completed"}}]
            self.assertEqual(relay_group.agent_stopped("local_x", ""), "")
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)

    def sweep_with(self, held, busy=True, fresh=None):
        """One sweep over one open request, the door stubbed: `held` = what agent_held answers (`fresh`: what its
        fresh read answers, `held` when None)."""
        import types
        rec = {"chat_id": -100, "message_id": 7}
        stub = types.SimpleNamespace(prune=lambda r, t: 0, all_records=lambda r: [rec],
                                     open_requests=lambda recs, t, s, held=(): list(recs),
                                     sweep_text=lambda recs, t: "x")
        names = ("desk", "commands", "agent_busy", "agent_waiting", "agent_held", "tell_agent")
        saved = {n: getattr(relay_group, n, None) for n in names}
        relay_group.desk, relay_group.commands = stub, None
        relay_group.agent_busy = lambda s, tp: busy
        relay_group.agent_waiting = lambda s, tp: ""
        held_fresh = held if fresh is None else fresh
        relay_group.agent_held = lambda s, tp, fresh=False: held_fresh if fresh else held
        relay_group.tell_agent = lambda *a, **k: "handed"
        try:
            return relay_group.sweep(None, "local_w", "/nonexistent", 3600)
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)

    def test_a_session_that_holds_a_queue_and_runs_no_turn_is_renewed_from_the_sweep(self):
        # the group's session 2026-12-07 12:02:48Z → 12-09: turn 4 «interrupted», 11 messages queued behind it, the
        # sweep «the session is busy» every ten minutes for two days and nothing renewed it (DGO-3061)
        getattr(relay_group, "_WEDGED", {}).clear()
        said, handed = self.sweep_with(11)
        self.assertEqual((handed, said.endswith("the session is busy")), (False, False), "said as what it is")
        self.assertIn("11 queued", said)
        first, n, last = relay_group._WEDGED["local_w"]
        relay_group._WEDGED["local_w"] = (first - relay_group.WEDGED_S, n, last)
        with self.assertRaises(ConnectionError) as cm:
            self.sweep_with(12)                      # one more queued behind it: the same wedge
        why = str(cm.exception)
        self.assertTrue(why.startswith("the agent door"), "the loop's except keeps it, never raises")
        a = self.make()
        self.assertTrue(a.refused(why), "due at once: the sweep has waited WEDGED_S for it already")
        a.renew("brief", why)
        self.clock.t += 60
        self.assertFalse(a.refused(why), "…under the same gap as every renewal")

    def test_a_message_the_door_queues_into_a_wedged_session_does_not_put_its_cure_off(self):
        # a wedged azaria session still «takes» a prompt (202, queued) and ok() clears the Answerer's clock: the
        # owner writing every few minutes must not keep it wedged for ever (the second reader)
        why = 'the agent door: the session runs no turn and holds 3 queued message(s), since 12:02 UTC at least ' \
              '"code":"wedged"'
        a = self.make()
        a.ok()
        self.assertTrue(a.refused(why))

    def test_a_look_long_ago_or_a_fresh_read_that_finds_it_moving_starts_the_wedge_again(self):
        getattr(relay_group, "_WEDGED", {}).clear()
        self.assertIn("11 queued", self.sweep_with(11)[0])
        first, n, last = relay_group._WEDGED["local_w"]
        relay_group._WEDGED["local_w"] = (first - relay_group.WEDGED_S, n, last - 3 * relay_group.WEDGED_S)
        said, _ = self.sweep_with(11)
        self.assertIn("11 queued", said, "the sweep did not look between: seen again, not wedged yet")
        first, n, last = relay_group._WEDGED["local_w"]
        relay_group._WEDGED["local_w"] = (first - relay_group.WEDGED_S, n, last)
        said, _ = self.sweep_with(11, fresh=0)
        self.assertIn("11 queued", said, "the door's fresh list shows it running or empty: no renewal")

    def test_a_session_that_ran_or_whose_queue_moved_between_two_looks_starts_the_wedge_again(self):
        getattr(relay_group, "_WEDGED", {}).clear()
        self.assertIn("11 queued", self.sweep_with(11)[0])
        start = relay_group._WEDGED["local_w"][0] - relay_group.WEDGED_S
        relay_group._WEDGED["local_w"] = (start, 11, relay_group._WEDGED["local_w"][2])
        self.assertEqual(self.sweep_with(0), ("1 open, the session is busy", False), "running: the session works")
        self.assertNotIn("local_w", relay_group._WEDGED)
        self.sweep_with(11)
        relay_group._WEDGED["local_w"] = (start, 11, relay_group._WEDGED["local_w"][2])
        said, _ = self.sweep_with(4)                 # it took seven of them: it moves
        self.assertIn("4 queued", said)
        self.assertGreater(relay_group._WEDGED["local_w"][0], start)
        self.assertEqual(self.sweep_with(0, busy=False), ("1 open, handed to local_w", True))
        self.assertNotIn("local_w", relay_group._WEDGED, "an idle session that took the sweep holds nothing")

    def test_what_the_door_holds_is_counted_only_for_a_session_that_runs_no_turn(self):
        rows = [({"running": False, "queue": 3}, 3), ({"running": False, "queue": [{}, {}]}, 2),
                ({"running": True, "queue": 5}, 0), ({"running": False, "queue": 3, "stale": True}, 0),
                ({"running": False, "queue": 2, "starting": True, "queued": True}, 0),
                ({"running": False, "queue": 1, "line": 1}, 0), ({"running": False, "queue": 0}, 0)]
        asked = []

        class Got:
            def __init__(self, row):
                self.row = row

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps(self.row).encode()
        saved = relay_group.agent_token, relay_group.urllib.request.urlopen
        relay_group.agent_token = lambda tp: "t"
        try:
            for row, want in rows:
                relay_group.urllib.request.urlopen = lambda req, timeout=0, row=row: asked.append(req.full_url) or Got(row)
                self.assertEqual(relay_group.agent_held("session-1", "/x"), want, row)
            asked.clear()
            self.assertEqual(relay_group.agent_held("pending-abc", "/x"), 0, "a promise in the cap's line")
            self.assertEqual(asked, [], "…not even asked")
            relay_group.urllib.request.urlopen = lambda req, timeout=0: asked.append(req.full_url) or Got(rows[0][0])
            relay_group.agent_held("session-1", "/x", fresh=True)
            self.assertTrue(asked[-1].endswith("/v1/sessions/session-1?fresh=1"))
        finally:
            relay_group.agent_token, relay_group.urllib.request.urlopen = saved

    def test_a_delivery_forgets_that_a_prompt_started_the_clock(self):
        a = self.make()
        a.refused(AT_PROMPT)
        a.ok()
        self.assertFalse(a.at_prompt)
        self.assertIsNone(a.dead_since)

    def test_busy_or_a_door_down_never_renew(self):
        # WITHIN THE DEAFNESS BOUND (Answerer.DEAF_S, DGO-2981): a turn that ends by itself is the session working, and
        # a door that does not answer is the office's to fix — neither is a dead session. Past the bound the group has
        # taken nothing for half an hour, and the next refusal renews whatever the door called it (relay/test_deaf.py)
        for why in (BUSY, DOOR_DOWN):
            a = self.make()                    # each on its own clock: the bound is per session
            for _ in range(20):
                self.assertFalse(a.refused(why), why[:60])
                self.clock.t += 60
            self.assertIsNone(a.dead_since, "they never start the clock")

    def test_another_page_renews_once_the_app_has_shown_it_for_the_grace(self):
        """Measured 2026-12-07: 21 hours of «the app shows another page than this session» and 14 of the owner's
        messages waiting behind it, while a new session took every one of them at once — its page is the one shown."""
        a = self.make()
        self.assertFalse(a.refused(OTHER_PAGE), "a person's moment in the app is not a dead session")
        self.clock.t += 599
        self.assertFalse(a.refused(OTHER_PAGE), "still inside the grace")
        self.clock.t += 1
        self.assertTrue(a.refused(OTHER_PAGE), "a page that is not back in ten minutes is a session nobody sees")
        self.assertIsNone(a.dead_since, "it is not a DEAD refusal: the clock is its own")

    def test_a_page_that_comes_back_starts_its_grace_again(self):
        a = self.make()
        a.refused(OTHER_PAGE)
        self.clock.t += 400
        a.ok()                                  # a message took: the app is on this session again
        self.clock.t += 400
        self.assertFalse(a.refused(OTHER_PAGE), "the grace counts from the delivery, not from the first refusal")

    def test_a_renewal_for_another_page_keeps_the_gap(self):
        a = self.make()
        a.refused(OTHER_PAGE)
        self.clock.t += 601
        self.assertTrue(a.refused(OTHER_PAGE))
        a.renew("brief", "another page")
        self.assertFalse(a.refused(OTHER_PAGE), "the new session gets its own grace")
        self.clock.t += 601
        self.assertFalse(a.refused(OTHER_PAGE), "…and the gap between renewals still holds")

    def test_a_delivery_stops_the_clock(self):
        a = self.make()
        a.refused(COMPOSER)
        self.clock.t += 800
        a.ok()
        self.clock.t += 200
        self.assertFalse(a.refused(COMPOSER), "the clock starts again from this refusal")

    def test_renew_keeps_the_new_id_in_the_file_and_it_wins_after_a_restart(self):
        a = self.make()
        old = a.renew("brief", "why")
        self.assertEqual((old, a.session), ("local_old", "local_new1"))
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines(), ["local_new1", "local_old", "1"],
                             "the session, the one it replaced, renewals in a row that took nothing")
        b = self.make(given="local_old")                 # the container restarts with its old --session
        self.assertEqual(b.session, "local_new1")
        self.assertTrue(b.kept)
        self.assertEqual(a.renewals[-1]["old"], "local_old")

    def test_two_renewals_are_at_least_the_gap_apart_restart_included(self):
        a = self.make()
        a.renew("brief", "first")
        os.utime(self.path, (self.clock.t, self.clock.t))
        b = self.make()                                   # restarted right after the renewal
        b.refused(COMPOSER)
        self.clock.t += 600
        self.assertFalse(b.refused(COMPOSER), "within RELAY_ROTATE_GAP of the last renewal")
        self.clock.t += 1200
        self.assertTrue(b.refused(COMPOSER))

    def test_a_failed_start_keeps_the_old_session(self):
        def start(text):
            raise ConnectionError("the agent door did not start a session: HTTP 502")
        a = relay_group.Answerer("local_old", self.path, start, clock=self.clock)
        with self.assertRaises(ConnectionError):
            a.renew("brief", "why")
        self.assertEqual(a.session, "local_old")
        self.assertFalse(os.path.exists(self.path))

    def test_a_wrong_door_address_is_not_a_dead_session(self):
        a = self.make()
        no_route = 'the agent door did not take the message: HTTP 404 {"error":"no route POST /v2/x","code":"no-route"}'
        for _ in range(5):
            self.assertFalse(a.refused(no_route))
            self.clock.t += 600
        bina_ds = 'the agent door did not take the message: HTTP 404 {"error":"no session s-1","code":"session"}'
        a.refused(bina_ds)
        self.clock.t += 600
        self.assertTrue(a.refused(bina_ds), "azaria's own «no session <id>» is")

    def test_renewals_that_take_nothing_double_the_gap(self):
        a = self.make()
        a.renew("b", "1")                                       # unproven 1: the next after the plain gap
        a.refused(COMPOSER)
        self.clock.t += 1800
        self.assertTrue(a.refused(COMPOSER))
        a.renew("b", "2")                                       # unproven 2: twice the gap
        a.refused(COMPOSER)
        self.clock.t += 1800
        self.assertFalse(a.refused(COMPOSER))
        self.clock.t += 1800
        self.assertTrue(a.refused(COMPOSER))
        a.ok()                                                  # the session took a message: proven, gap back
        self.assertEqual(a.unproven, 0)
        self.assertEqual(a.gap_now(), 1800)

    def test_renewals_that_took_nothing_are_remembered_across_a_restart(self):
        a = self.make()
        a.renew("b", "1")
        a.renew("b", "2")
        b = self.make()                                          # the relay restarts
        self.assertEqual(b.unproven, 2)
        self.assertEqual(b.gap_now(), 2 * 1800)
        b.ok()
        self.assertEqual(self.make().unproven, 0, "proven, and written so")

    def test_the_door_saying_the_session_is_gone_is_not_busy(self):
        import io
        import urllib.error

        def gone(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(
                b'{"error":"the app has no session local_x","code":"no-session"}'))

        def other(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 502, "bad", {}, io.BytesIO(b'{"error":"driver"}'))
        saved = relay_group.urllib.request.urlopen
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen = gone
            with self.assertRaises(ConnectionError) as cm:
                relay_group.agent_busy("local_x", "/nonexistent")
            self.assertTrue(any(d in str(cm.exception) for d in relay_group.Answerer.DEAD),
                            "said so the Answerer can renew it")
            self.assertTrue(str(cm.exception).startswith("the agent door"))
            relay_group.urllib.request.urlopen = other
            self.assertTrue(relay_group.agent_busy("local_x", "/nonexistent"), "a door that cannot say: busy, as before")
        finally:
            relay_group.urllib.request.urlopen = saved
            os.environ.pop("DGO_AGENT_TOKEN", None)

    def test_a_promise_proven_never_to_have_started_ends_the_run_of_renewals_that_took_nothing(self):
        """DGO-3982: on the HP 2026-12-23/24 the group was renewed at 18:29, 19:30, 21:33 and 01:34Z, each because the
        promise before it never started («left-in-composer», no session carries its brief) — the gap doubled to four
        hours while 127 open records waited. Such a renewal opened nothing: the next one waits the plain gap. Never 0:
        nothing took a message (0 is ok()'s)."""
        a = self.make()
        for n in range(5):
            a.renew("b", str(n))
        self.assertEqual(a.gap_now(), 8 * 1800)
        a.never_started()
        self.assertEqual((a.unproven, a.gap_now()), (1, 1800))
        self.assertEqual(self.make().unproven, 1, "written so: a restart keeps it")
        a.never_started()
        self.assertEqual(a.unproven, 1, "the same promise read again: unchanged")
        b = self.make()
        b.ok()
        b.never_started()
        self.assertEqual(b.unproven, 0, "a session that took a message stays proven")

    def test_none_carries_the_brief_is_sure_only_when_every_read_came(self):
        """DGO-3982, the second reader: never_started acts on «no session carries its brief» only when the door said
        so — a list or a session that could not be read proves nothing."""
        import urllib.error

        class R:
            def __init__(s, doc): s.doc = doc
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return json.dumps(s.doc).encode()

        made = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(1000.0))

        def door_of(first, broken=()):
            def door(req, timeout=0):
                url = req.full_url
                if "/messages" in url:
                    sid = url.split("/v1/sessions/")[1].split("/")[0]
                    if sid in broken:
                        raise urllib.error.URLError("refused")
                    return R({"events": [{"type": "user", "text": first[sid]}]})
                return R({"sessions": [{"id": s, "created_at": made} for s in first]})
            return door

        saved = relay_group.urllib.request.urlopen
        os.environ["DGO_AGENT_TOKEN"] = "t"
        self.addCleanup(setattr, relay_group.urllib.request, "urlopen", saved)
        self.addCleanup(os.environ.pop, "DGO_AGENT_TOKEN", None)
        for first, broken, want in (({"local_a": "another brief"}, (), ("", True)),
                                    ({"local_a": "another brief", "local_b": "x"}, ("local_b",), ("", False)),
                                    ({"local_a": "MARK-1 brief"}, (), ("local_a", False))):
            relay_group.urllib.request.urlopen = door_of(first, broken)
            seen = {}
            got = relay_group.session_started_since(990.0, "/nonexistent", tries=1, marker="MARK-1", seen=seen)
            self.assertEqual((got, seen.get("sure")), want, (first, broken))
        relay_group.urllib.request.urlopen = lambda req, timeout=0: (_ for _ in ()).throw(urllib.error.URLError("down"))
        seen = {}
        self.assertEqual((relay_group.session_started_since(990.0, "/nonexistent", tries=1, marker="MARK-1", seen=seen),
                          seen.get("sure")), ("", False), "no list: not known")

    def test_the_gap_never_grows_past_eight_times(self):
        a = self.make()
        a.unproven = 12
        self.assertEqual(a.gap_now(), 8 * 1800)

    def test_a_start_that_may_have_opened_a_session_counts_toward_the_gap(self):
        def start(text):
            raise ConnectionError("the agent door did not start a session: HTTP 504 the driver did not answer")
        a = relay_group.Answerer("local_old", self.path, start, clock=self.clock)
        a.refused(COMPOSER)
        self.clock.t += 600
        self.assertTrue(a.refused(COMPOSER))
        with self.assertRaises(ConnectionError):
            a.renew("b", "w")
        self.clock.t += 600
        self.assertFalse(a.refused(COMPOSER), "within the gap of a start that may have opened one")

    def test_a_start_that_sent_nothing_may_be_tried_at_the_next_round(self):
        def start(text):
            raise ConnectionError('the agent door did not start a session: HTTP 409 {"code":"locked","error":"nothing was sent"}')
        a = relay_group.Answerer("local_old", self.path, start, clock=self.clock)
        a.refused(COMPOSER)
        self.clock.t += 600
        a.refused(COMPOSER)
        with self.assertRaises(ConnectionError):
            a.renew("b", "w")
        self.clock.t += 60
        self.assertTrue(a.refused(COMPOSER))

    def test_a_start_the_door_says_pressed_nothing_is_not_counted(self):
        # measured 2026-11-25 08:56Z: a momentary «the Claude window is not on the display» from the door
        def start(text):
            raise ConnectionError('the agent door did not start a session: HTTP 502 {"error":"the Claude window is '
                                  'not on the display","code":"no-window"}')
        a = relay_group.Answerer("local_old", self.path, start, clock=self.clock)
        a.refused(COMPOSER)
        self.clock.t += 600
        a.refused(COMPOSER)
        with self.assertRaises(ConnectionError):
            a.renew("b", "w")
        self.clock.t += 60
        self.assertTrue(a.refused(COMPOSER), "tried again at the next due round, not after the gap")

    def door_with(self, sessions, transcripts):
        """A fake door: POST /v1/sessions answers «not-confirmed»; GET /v1/sessions lists `sessions`; GET
        /v1/sessions/<id>/messages answers that session's `transcripts[id]` (a list of events)."""
        import io
        import urllib.error

        class R:
            status = 200
            def __init__(s, doc): s.doc = doc
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return json.dumps(s.doc).encode()

        def door(req, timeout=0):
            url = req.full_url
            if req.get_method() == "POST":
                raise urllib.error.HTTPError(url, 502, "x", {}, io.BytesIO(
                    b'{"error":"Return pressed, but no new session shows the text yet","code":"not-confirmed"}'))
            if url.endswith("/v1/sessions"):
                return R({"sessions": sessions})
            sid = url.split("/v1/sessions/", 1)[1].split("/", 1)[0]
            return R({"events": transcripts.get(sid, [])})
        return door

    def run_start(self, door, brief):
        saved, saved_sleep = relay_group.urllib.request.urlopen, relay_group.time.sleep
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = door, (lambda s: None)
            return relay_group.start_session(brief, "/nonexistent")
        finally:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = saved, saved_sleep
            os.environ.pop("DGO_AGENT_TOKEN", None)

    def test_the_groups_own_session_asks_for_the_group_lane_and_a_desk_lane_does_not(self):
        # 2026-12-09 23:37 → 00:25: the renewal waited 48 min behind four workers (no lane), msg 3896 / DGO-3143
        sent = []

        class R:                                   # what urlopen hands back: a body, read once
            def __init__(self, doc):
                self.body = json.dumps(doc).encode("utf-8")

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def door(req, timeout=None):
            sent.append(json.loads(req.data.decode("utf-8")))
            return R({"id": "local_new"})
        saved = relay_group.urllib.request.urlopen
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen = door
            relay_group.start_session("the group's brief", "/nonexistent", group=True)
            relay_group.start_session("a lane's brief", "/nonexistent", {"model": "sonnet"})
        finally:
            relay_group.urllib.request.urlopen = saved
            os.environ.pop("DGO_AGENT_TOKEN", None)
        self.assertEqual(sent[0].get("lane"), "group", "the group's own session goes ahead of the workers")
        self.assertNotIn("lane", sent[1], "a desk lane is a worker")
        self.assertEqual(sent[1].get("model"), "sonnet")
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "relay_group.py"), encoding="utf-8").read()
        self.assertIn("start_fn=lambda text: start_session(text, token_path, group=True)", src,
                      "the renewal is the group's own session")

    def test_a_harness_model_is_selected_before_its_first_words_and_the_office_default_kept(self):
        # DGO-3338: a lane (or the group's own session) on «deepseek» through Azaria's harness — which takes no model at
        # its open. Measured on the Dell 12-14 02:27Z: a select without the put-back left the office on deepseek-flash
        calls, order = [], []
        route = relay_group.commands.route

        class R:
            status = 202

            def __init__(self, doc):
                self.doc = doc

            def read(self):
                return json.dumps(self.doc).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8")) if req.data else None
            order.append((req.get_method(), req.full_url.split("/v1", 1)[1], body))
            return R({"id": "session-new"})

        def door_json(method, path, body, tp, timeout=60, door=None):
            order.append((method, path, body))
            return {"default": {"provider": "dgo-ollama-local", "model": "qwen3.5:2b"}} if path == "/v1/models" else {}
        saved = relay_group.urllib.request.urlopen, relay_group.door_json, route.keep_default
        os.environ["DGO_AGENT_TOKEN"] = "t"
        relay_group.urllib.request.urlopen, relay_group.door_json = urlopen, door_json
        route.keep_default = lambda door, before, pick, **k: calls.append((before, pick)) or "restored"
        try:
            pick = {"provider": "deepseek-official", "model": "deepseek-flash"}
            sid = relay_group.start_session("a lane's brief", "/nonexistent", dict(pick, mode="bypassPermissions"))
            self.assertEqual(sid, "session-new")
            self.assertEqual(order[0], ("POST", "/sessions", {"mode": "bypassPermissions"}),
                             "opened empty: no text, no model the harness would ignore")
            self.assertEqual([o[:2] for o in order[1:]], [("GET", "/v1/models"),
                                                          ("POST", "/v1/sessions/session-new/model"),
                                                          ("POST", "/sessions/session-new/messages")])
            self.assertEqual(order[2][2], pick)
            self.assertEqual(order[3][2]["text"], "a lane's brief", "its first words only once its model is set")
            self.assertEqual(calls, [({"provider": "dgo-ollama-local", "model": "qwen3.5:2b"}, pick)],
                             "the office's default kept, as a «@model» route keeps it")
            del order[:]
            relay_group.start_session("x", "/nonexistent", {"provider": "dgo-ollama-local", "model": "qwen3.5:2b"})
            self.assertNotIn("/v1/sessions/session-new/model", [o[1] for o in order], "the default's own: no select")

            def refused(method, path, body, tp, timeout=60, door=None):
                if path.endswith("/model"):
                    raise ConnectionError("the agent door: HTTP 400 provider and model are required")
                return door_json(method, path, body, tp)
            relay_group.door_json = refused
            del order[:]
            with self.assertRaisesRegex(ConnectionError, "was not selected — nothing was sent"):
                relay_group.start_session("y", "/nonexistent", dict(pick))
            self.assertNotIn("/sessions/session-new/messages", [o[1] for o in order], "never told on another model")
            self.assertEqual(len(calls), 2, "a select that failed still has the default kept")
        finally:
            relay_group.urllib.request.urlopen, relay_group.door_json, route.keep_default = saved
            os.environ.pop("DGO_AGENT_TOKEN", None)

    def test_the_groups_session_is_never_opened_when_its_model_was_not_read(self):
        # DGO-3338 (msg 4613): no session on another model — the start raises «nothing was sent», asked again later
        sent = []
        saved = relay_group.urllib.request.urlopen, relay_group.GROUP_SETTINGS
        relay_group.urllib.request.urlopen = lambda req, timeout=None: sent.append(req)

        def unread():
            raise ConnectionError("the group's model «opus» is not checked: the Claude app's model list came back empty")
        relay_group.GROUP_SETTINGS = unread
        try:
            with self.assertRaisesRegex(ConnectionError, "nothing was sent"):
                relay_group.start_session("the group's brief", "/nonexistent", group=True)
        finally:
            relay_group.urllib.request.urlopen, relay_group.GROUP_SETTINGS = saved
        self.assertEqual(sent, [], "the door was never asked to open anything")
        self.assertTrue(any(u in "nothing was sent" for u in relay_group.Answerer.UNSENT), "a renewal tries again at once")

    def test_the_answerers_messages_are_the_owners_and_a_door_of_workers_keeps_no_slot_for_it(self):
        # DGO-3169, msg 4004: the door counts only the workers' turns; the group's answerer is his, never counted
        sent, health = [], {}

        class R:
            def __init__(self, doc, status=202):
                self.body, self.status = json.dumps(doc).encode("utf-8"), status

            def read(self):
                return self.body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def door(req, timeout=None):
            if getattr(req, "data", None) is None:     # GET /v1/health
                return R(health, 200)
            sent.append(json.loads(req.data.decode("utf-8")))
            return R({"accepted": True, "queue": 0})
        saved = relay_group.urllib.request.urlopen
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen = door
            relay_group.tell_agent("local_group", "TG: היי", "/nonexistent", group=True)
            relay_group.tell_agent("local_lane", "the next request", "/nonexistent")
            health.update({"max_turns": 4, "active": 2, "queued": 0})
            before = relay_group.door_room()
            health["owner_outside"] = True
            after = relay_group.door_room()
        finally:
            relay_group.urllib.request.urlopen = saved
            os.environ.pop("DGO_AGENT_TOKEN", None)
        self.assertEqual(sent[0], {"text": "TG: היי", "queue": False, "lane": "group"})
        self.assertEqual(sent[1], {"text": "the next request", "queue": False}, "a desk lane's request is a worker's")
        self.assertEqual((before, after), (1, 2), "a door that counts his turns keeps one for the answerer; one of workers, none")
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "relay_group.py"), encoding="utf-8").read()
        answerer = [ln for ln in src.splitlines() if "tell_agent(ans.session" in ln or "tell_agent(session, desk.sweep_text" in ln]
        self.assertEqual(len(answerer), 5, answerer)
        self.assertTrue(all("group=True" in ln for ln in answerer), "every message to the answerer is the group's")
        self.assertIn("send=lambda sid, text: tell_agent(sid, text, token_path),", src, "a lane's is a worker's")

    def test_what_the_answering_app_says_of_itself_is_read_from_the_doors_health(self):
        # DGO-4759: the door's health carries the Claude app's own code and words while it is not ok (azaria adapter
        # engine.mjs turns); the relay's watch keeps them for the status (run.watch, dropped.say_app)
        import io
        said = {"id": "bina-claude", "ok": False, "code": "dialog",
                "error": "a dialog stands over the app («Usage limit reached»)"}
        health, asked, answers = {"max_turns": 4, "active": 1, "queued": 0, "app": said}, [], [200]

        class Answer(io.BytesIO):
            status = 200

        def door(url, timeout=None):
            asked.append(url)
            body = json.dumps(health).encode("utf-8")
            if not answers[0]:
                raise relay_group.urllib.error.URLError("connection refused")
            if answers[0] != 200:
                raise relay_group.urllib.error.HTTPError(url, answers[0], "Bad Gateway", {}, io.BytesIO(body))
            return Answer(body)

        with mock.patch.object(relay_group.urllib.request, "urlopen", door), \
                mock.patch.dict(os.environ, {"RELAY_ENGINE": "claude", "AGENT_URL": "http://door:1"}):
            self.assertEqual((relay_group.door_app(), relay_group.door_room()), (said, 2),
                             "its own code and words, and the room beside them as before")
            self.assertEqual(asked[-1], "http://door:1/v1/health?engine=claude")
            answers[0] = 502
            self.assertEqual((relay_group.door_app(), relay_group.door_room()), (said, None),
                             "Azaria's harness down (502): the app's word is still heard; the room, as before, is not said")
            answers[0] = 0
            self.assertEqual((relay_group.door_app(), relay_group.door_room()), (None, None),
                             "a door that did not answer: the app was not heard, which is not «it is ok»")
            answers[0] = 200
            health["app"] = dict(said, ok=True)
            self.assertEqual(relay_group.door_app(), {}, "only an app that says it is NOT ok")
            del health["app"]
            self.assertEqual((relay_group.door_app(), relay_group.door_room()), ({}, 2), "an app heard ok says nothing of itself")
            cap = health.pop("max_turns")
            self.assertIsNone(relay_group.door_app(), "the door answered and the app gave it no word (it took too long): not heard")
            health["max_turns"] = cap
            health["app"], before = said, len(asked)
            os.environ["RELAY_ENGINE"] = "azaria"
            self.assertEqual((relay_group.door_app(), len(asked)), ({}, before),
                             "on Azaria's own harness no app answers the group: the door is never asked for one")

    def test_a_start_the_door_could_not_confirm_is_found_by_its_brief_and_kept(self):
        # measured 2026-11-25 09:02Z: «Return pressed, but no new session shows the text yet» — the session HAD started
        import time as _t
        made = _t.strftime("%Y-%m-%dT%H:%M:%S.000Z", _t.gmtime(_t.time() + 20))
        old = _t.strftime("%Y-%m-%dT%H:%M:%S.000Z", _t.gmtime(_t.time() - 86400))
        brief = "You are … the session before you, local_3126d6f0-ff29-4080-8cef-4aeec2177482, stopped"
        door = self.door_with(
            [{"id": "local_owners", "created_at": made}, {"id": "local_new", "created_at": made},
             {"id": "local_old", "created_at": old}],
            {"local_owners": [{"role": "user", "text": "his own question"}],
             "local_new": [{"role": "user", "text": brief}]})
        self.assertEqual(self.run_start(door, brief), "local_new",
                         "the one whose first message is THIS brief — not the owner's session opened that minute")

    def test_a_new_session_that_is_not_ours_is_never_adopted(self):
        # the third reader: the office's Claude is shared — «the one new session» may be the owner's
        import time as _t
        made = _t.strftime("%Y-%m-%dT%H:%M:%S.000Z", _t.gmtime(_t.time() + 20))
        brief = "the session before you, local_3126d6f0-ff29-4080-8cef-4aeec2177482, stopped"
        door = self.door_with([{"id": "local_owners", "created_at": made}],
                              {"local_owners": [{"role": "user", "text": "his own question"}]})
        with self.assertRaises(ConnectionError) as cm:
            self.run_start(door, brief)
        self.assertIn('"code":"not-confirmed"', str(cm.exception), "the door's code said last, whatever is cut")

    def test_the_brief_names_the_session_it_replaces(self):
        self.assertEqual(relay_group.brief_marker("before you, local_3126d6f0-ff29-4080-8cef-4aeec2177482, stopped"),
                         "local_3126d6f0-ff29-4080-8cef-4aeec2177482")
        self.assertEqual(relay_group.brief_marker("no id here"), "")

    def test_a_new_session_given_by_hand_wins_over_the_kept_one(self):
        a = self.make(given="local_old")
        a.renew("b", "w")                                        # file: local_new1 / replaced local_old
        b = self.make(given="local_by_hand")                     # the operator restarts with another --session
        self.assertEqual(b.session, "local_by_hand")
        self.assertFalse(b.kept)
        c = self.make(given="local_old")                         # the same --session as before: the kept one stays
        self.assertEqual(c.session, "local_new1")

    def test_a_promise_id_is_replaced_by_the_session_it_became(self):
        a = relay_group.Answerer("pending-abc", self.path, lambda t: "x", clock=self.clock)
        self.assertFalse(a.adopt("pending-abc"))
        self.assertFalse(a.adopt(""))
        self.assertTrue(a.adopt("local_real"))
        self.assertEqual(a.session, "local_real")
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "local_real")
        self.assertFalse(a.adopt("local_other"), "only a promise is replaced")

    def test_a_promise_keeps_its_brief_marker_across_a_restart_and_drops_it_once_adopted(self):
        # DGO-2613: the session a promise's unconfirmed start opened is found by the brief's marker, after a restart too
        a = relay_group.Answerer("local_2d416f1d-9044-4ae6-9419-1bd69d14ea32", self.path,
                                 lambda t: "pending-fb2d8026", clock=self.clock)
        a.renew("the session before you, local_2d416f1d-9044-4ae6-9419-1bd69d14ea32, stopped", "w")
        b = relay_group.Answerer("", self.path, lambda t: "x", clock=self.clock)
        self.assertEqual((b.session, b.marker), ("pending-fb2d8026", "local_2d416f1d-9044-4ae6-9419-1bd69d14ea32"))
        self.assertTrue(b.adopt("local_13742024"))
        c = relay_group.Answerer("", self.path, lambda t: "x", clock=self.clock)
        self.assertEqual((c.session, c.marker), ("local_13742024", ""))
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().splitlines()), 3, "a session's file is as before: no marker line")

    def promise_door(self, read, posted=None):
        """A fake bina-claude for a kept promise: GET /v1/sessions/pending-… answers `read`; a message to it answers
        `posted` (code, body) — by default the start's «not-confirmed»."""
        import io
        import urllib.error

        class R:
            status = 200
            def __init__(s, doc): s.doc = doc
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return json.dumps(s.doc).encode()

        code, body = posted or (502, {"error": "Return pressed, but no new session shows the text yet",
                                      "code": "not-confirmed"})

        def door(req, timeout=0):
            if req.get_method() == "POST":
                raise urllib.error.HTTPError(req.full_url, code, "x", {},
                                             io.BytesIO(json.dumps(body, ensure_ascii=False).encode()))
            return R(read)
        return door

    def run_tell(self, door, session):
        saved, saved_sleep = relay_group.urllib.request.urlopen, relay_group.time.sleep
        os.environ["DGO_AGENT_TOKEN"] = "t"
        try:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = door, (lambda s: None)
            return relay_group.tell_agent(session, "כן תמחק", "/nonexistent")
        finally:
            relay_group.urllib.request.urlopen, relay_group.time.sleep = saved, saved_sleep
            os.environ.pop("DGO_AGENT_TOKEN", None)

    def test_a_message_to_a_promise_whose_start_ended_is_a_dead_session_whatever_the_cut(self):
        # DGO-2613: the door says «no-session» for a later message to a promise whose start may have been delivered; its
        # sentence is longer than the 200 characters the relay keeps, and the code must survive the cut to renew
        P = "pending-fb2d8026-6822-47dd-a1c5-5e0dad12f5c1"
        said = {"error": "%s's start ended «not-confirmed» and may have been delivered, so this later message was not "
                         "sent — find the session it may have become, or start a new one" % P, "code": "no-session"}
        self.assertGreater(len(json.dumps(said, ensure_ascii=False)), 200)
        door = self.promise_door({"id": P, "failed": "not-confirmed", "maybe": True}, posted=(409, said))
        with self.assertRaises(ConnectionError) as cm:
            self.run_tell(door, P)
        self.assertIn('"code":"no-session"', str(cm.exception))
        self.assertTrue(any(d in str(cm.exception) for d in relay_group.Answerer.DEAD), "a dead session: renewed")

    def test_a_not_confirmed_is_typed_even_from_a_promise_the_door_calls_lost(self):
        # the second reader: the message itself may have been what started the promise — typed, so never sent twice
        P = "pending-x"
        lost = self.promise_door({"id": P, "failed": "not-confirmed", "maybe": True})
        self.assertIsNone(self.run_tell(lost, P))

    def test_a_promise_is_lost_only_when_the_door_says_its_start_may_have_been_delivered(self):
        P = "pending-x"
        for read, want in (({"id": P, "failed": "not-confirmed", "maybe": True}, "not-confirmed"),
                           ({"id": P, "failed": "not-sent", "maybe": False}, ""),     # the next message starts it
                           ({"id": P, "starting": True, "queued": True}, ""),
                           ({"id": "local_became"}, "")):
            saved = relay_group.urllib.request.urlopen
            os.environ["DGO_AGENT_TOKEN"] = "t"
            try:
                relay_group.urllib.request.urlopen = self.promise_door(read)
                self.assertEqual(relay_group.promise_lost(P, "/nonexistent"), want, read)
            finally:
                relay_group.urllib.request.urlopen = saved
                os.environ.pop("DGO_AGENT_TOKEN", None)

    def test_silent_needs_the_time_an_idle_session_and_no_reply_since(self):
        a = self.make(silent_after=3600)
        d = self.clock.t
        self.clock.t += 3599
        self.assertFalse(a.silent(d, 0.0, idle=True))
        self.clock.t += 1
        self.assertTrue(a.silent(d, 0.0, idle=True))
        self.assertFalse(a.silent(d, 0.0, idle=False), "a turn in progress is the session working")
        self.assertFalse(a.silent(d, d + 10, idle=True), "the bot replied after it went in")
        self.assertFalse(a.silent(0.0, 0.0, idle=True), "nothing delivered since the start")
        self.assertFalse(self.make(silent_after=0).silent(d, 0.0, idle=True), "0 = never")


class TextTests(unittest.TestCase):

    def test_the_brief_names_the_group_the_old_session_and_why(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "BRIEF.{lang}.md")
        for lang in ("he", "en"):
            with mock.patch.dict(os.environ, {"DGO_LANGUAGE": lang}):
                text = relay_group.brief_text(here, "local_3126", "msg 1601 refused\nfor 15 min", "Bina Solutions Main")
            self.assertIn("«Bina Solutions Main»", text)
            self.assertIn("local_3126", text)
            self.assertIn("msg 1601 refused for 15 min", text, "the reason on one line")
            self.assertNotIn("{", text.replace("{old}", "").replace("{why}", "").replace("{chat}", "").split("`")[0])
            for need in ("DESK.md", "desk list", "say-group --for N", "DGO-2501", "API"):   # …and what it runs on (msg 8439)
                self.assertIn(need, text)
            self.assertLess(len(text.encode("utf-8")), 4000, "a first message the door can carry")

    def test_the_brief_is_in_the_dgos_language(self):
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "BRIEF.{lang}.md")
        with mock.patch.dict(os.environ, {"DGO_LANGUAGE": "he"}):
            self.assertIn("אתה עונה בקבוצת הטלגרם", relay_group.brief_text(here, "a", "b", "G"))
            self.assertIn("אתה עונה בקבוצת הטלגרם", relay_group.brief_text("/nonexistent/BRIEF.{lang}.md", "a", "b", "G"))
        with mock.patch.dict(os.environ, {"DGO_LANGUAGE": "en"}):
            self.assertIn("You answer the owner's Telegram group", relay_group.brief_text(here, "a", "b", "G"))

    def test_a_missing_brief_still_says_where_to_start(self):
        text = relay_group.brief_text("/nonexistent/BRIEF.{lang}.md", "a", "b", "G")
        self.assertIn("DESK.md", text)
        self.assertIn("«G»", text)

    def test_the_renewal_line_is_hebrew_with_no_error_text(self):
        text = relay_group.renewed_text()
        self.assertIn("סוכן הקבוצה", text)
        for english in ("HTTP", "session", "composer", "error", "local_"):
            self.assertNotIn(english, text)


class FakeRedis:
    def __init__(self):
        self.kv = {}
        self.calls = 0

    def cmd(self, *args):
        self.calls += 1
        if args[0] == "SET":
            self.kv[args[1]] = args[2]
            return "OK"
        raise AssertionError(args)


class StatusTests(unittest.TestCase):

    def test_written_on_a_change_and_at_least_once_a_minute(self):
        clock = Clock()
        s = relay_group.Status("Bina Solutions Main", "-100123", clock=clock)
        r = FakeRedis()
        s.write(r)
        self.assertEqual(r.calls, 1)
        s.write(r)
        self.assertEqual(r.calls, 1, "nothing changed, less than a minute")
        clock.t += 60
        s.write(r)
        self.assertEqual(r.calls, 2, "the heartbeat")
        s.set(session="local_x")
        s.write(r)
        self.assertEqual(r.calls, 3)
        doc = json.loads(r.kv[relay_group.STATUS_KEY])
        self.assertEqual((doc["session"], doc["chat_id"]), ("local_x", "-100123"))
        self.assertTrue(doc["at"].endswith("Z"))

    def test_expect_says_when_the_next_write_comes_and_writes_now(self):
        clock = Clock()
        s = relay_group.Status("g", "1", clock=clock)
        r = FakeRedis()
        s.write(r)
        s.expect(r, 600)
        doc = json.loads(r.kv[relay_group.STATUS_KEY])
        self.assertEqual(doc["next_write_by"], relay_group.iso(clock.t + 600))
        self.assertEqual(r.calls, 2, "forced, though nothing else changed")

    def test_back_takes_the_promise_away(self):
        clock = Clock()
        s = relay_group.Status("g", "1", clock=clock)
        r = FakeRedis()
        s.expect(r, 750)
        s.back()
        s.write(r)
        self.assertEqual(json.loads(r.kv[relay_group.STATUS_KEY])["next_write_by"], "",
                         "a relay that stops after the call returned is seen within the minute's rule")

    def test_a_disabled_status_writes_nothing(self):
        r = FakeRedis()
        s = relay_group.Status("g", "1", enabled=False)
        s.expect(r, 10)
        s.write(r, force=True)
        self.assertEqual(r.calls, 0, "--once never writes the live relay's status")

    def test_a_redis_refusal_is_not_the_loops_end(self):
        class Refusing(FakeRedis):
            def cmd(self, *a):
                raise ConnectionError("redis refused: OOM")
        relay_group.Status("g", "1").write(Refusing())

    def test_a_lost_socket_is_raised_for_the_reconnect(self):
        class Lost(FakeRedis):
            def cmd(self, *a):
                raise ConnectionError("redis closed the connection")
        with self.assertRaises(ConnectionError):
            relay_group.Status("g", "1").write(Lost())


class DeskCountsTests(unittest.TestCase):

    def test_counts_open_unanswered_overdue_and_the_oldest(self):
        if relay_group.desk is None:
            self.skipTest("desk.py is not beside this file")
        t = 1_800_000_000.0
        iso = relay_group.iso
        recs = [
            {"message_id": 1, "state": "working", "at": iso(t - 15 * 86400), "updated": iso(t - 3600),
             "answers": [5], "promises": [{"what": "x", "at": iso(t - 7200), "due": iso(t - 3600)}]},
            {"message_id": 2, "state": "received", "at": iso(t - 600), "updated": iso(t - 600), "answers": []},
            {"message_id": 3, "state": "closed", "at": iso(t - 20 * 86400), "answers": [7]},
        ]
        real = relay_group.desk.all_records
        relay_group.desk.all_records = lambda r: recs
        try:
            c = relay_group.desk_counts(None, t, 1800)
        finally:
            relay_group.desk.all_records = real
        self.assertEqual((c["open"], c["unanswered"]), (2, 1))
        self.assertEqual(c["oldest_days"], 15.0, "a closed record is not the oldest open one")
        self.assertGreaterEqual(c["due_now"], 1)
        self.assertEqual(c["stuck"], 0, "touched an hour ago: not stuck, however old the request")

    def test_a_request_working_with_nothing_new_for_a_day_is_named(self):
        # DGO-3094 fix 3: the week's audit found 48 of his asks «working» more than a day with nothing new on them,
        # and the status said only «oldest 15 days»
        if relay_group.desk is None:
            self.skipTest("desk.py is not beside this file")
        t = 1_800_000_000.0
        iso = relay_group.iso
        recs = [
            {"message_id": 3412, "state": "working", "at": iso(t - 9 * 86400), "updated": iso(t - 3.2 * 86400),
             "items": ["DGO-3061"], "answers": [5]},
            {"message_id": 3500, "state": "working", "at": iso(t - 2 * 86400), "updated": iso(t - 25 * 3600),
             "answers": [6]},
            {"message_id": 3600, "state": "working", "at": iso(t - 5 * 86400), "updated": iso(t - 3600),
             "answers": [7]},
            {"message_id": 3700, "state": "received", "at": iso(t - 4 * 86400), "updated": iso(t - 4 * 86400)},
            {"message_id": 3800, "state": "done", "at": iso(t - 6 * 86400), "updated": iso(t - 6 * 86400),
             "answers": [8]},
        ] + [{"message_id": 4000 + i, "state": "working", "at": iso(t - 3 * 86400), "updated": iso(t - 2 * 86400),
              "answers": [9]} for i in range(relay_group.STUCK_NAMED)]
        real = relay_group.desk.all_records
        relay_group.desk.all_records = lambda r: recs
        try:
            c = relay_group.desk_counts(None, t, 1800)
        finally:
            relay_group.desk.all_records = real
        self.assertEqual(c["stuck"], 2 + relay_group.STUCK_NAMED,
                         "«working» and a day without a word; not one touched an hour ago, not received, not done")
        self.assertEqual(len(c["stuck_named"]), relay_group.STUCK_NAMED, "the oldest ten by name, the rest counted")
        self.assertEqual(c["stuck_named"][0], {"msg": 3412, "days": 3.2, "items": ["DGO-3061"]}, "longest first")
        self.assertNotIn(3500, [s["msg"] for s in c["stuck_named"]], "25 h is the shortest: counted, not named")


class StageTwoTests(unittest.TestCase):
    """azg-302 «רק כשפונים אליה» (from Exampleu's tgbot.addressed) and azg-204 the door's token from the vault."""

    def ev(self, text, reply_to=None):
        return {"data": {"text": text, "chat_id": -100, "message_id": 5, "reply_to": reply_to}}

    def test_addressed_is_her_name_first_the_bot_by_name_or_a_reply_to_the_bot(self):
        names = {"Azaria"}
        self.assertTrue(relay_group.addressed(None, self.ev("עזריה, מה המצב?"), names))
        self.assertTrue(relay_group.addressed(None, self.ev("/ask what now"), names))
        self.assertTrue(relay_group.addressed(None, self.ev("hi @MyOfficeBot!"), names, "MyOfficeBot"))
        self.assertFalse(relay_group.addressed(None, self.ev("היי"), names), "the owner's «היי» at Exampleu, 11-25")
        self.assertFalse(relay_group.addressed(None, self.ev("ראיתי את עזריה אתמול"), names), "her name, not first")
        self.assertFalse(relay_group.addressed(None, self.ev("@MyOfficeBotX"), names, "MyOfficeBot"))

    def test_a_reply_to_the_bot_is_addressed(self):
        saved = relay_group.desk.recall
        try:
            relay_group.desk.recall = lambda r, chat, msg: {"sender": "Azaria"} if msg == 7 else {"sender": "ED"}
            self.assertTrue(relay_group.addressed(None, self.ev("כן", reply_to=7), {"Azaria"}))
            self.assertFalse(relay_group.addressed(None, self.ev("כן", reply_to=8), {"Azaria"}))
        finally:
            relay_group.desk.recall = saved

    def test_the_token_comes_from_the_vault_when_no_file_is_given(self):
        import io
        import urllib.error
        asked = []

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"service":"bina-claude","token":"T0K"}'

        def vault(req, timeout=0):
            asked.append(req.full_url)
            headers.append(req.get_header("X-conn-container"))
            if "refuse" in os.environ.get("RELAY_AGENT_SERVICE", ""):
                raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"{}"))
            return R()
        headers = []
        saved_cid = relay_group.own_container_id
        relay_group.own_container_id = lambda: "c" * 64
        saved = relay_group.urllib.request.urlopen
        env = {k: os.environ.get(k) for k in ("RELAY_AGENT_SERVICE", "DGO_AGENT_TOKEN")}
        os.environ.pop("DGO_AGENT_TOKEN", None)
        relay_group.forget_token()
        try:
            relay_group.urllib.request.urlopen = vault
            os.environ["RELAY_AGENT_SERVICE"] = "bina-claude"
            self.assertEqual(relay_group.agent_token(""), "T0K")
            self.assertTrue(asked[0].endswith("/api/agent-token/bina-claude"))
            self.assertEqual(headers[0], "c" * 64, "the container's own id: the vault's second factor (else 403)")
            relay_group.agent_token("")
            self.assertEqual(len(asked), 1, "kept five minutes in memory")
            relay_group.forget_token()
            os.environ["RELAY_AGENT_SERVICE"] = "refuse-me"
            with self.assertRaises(ConnectionError) as cm:
                relay_group.agent_token("")
            self.assertIn("not a declared reader", str(cm.exception))
            self.assertTrue(any(u in str(cm.exception) for u in relay_group.Answerer.UNSENT),
                            "a start refused for want of a token sent nothing")
            n = len(asked)
            with self.assertRaises(ConnectionError) as cm:
                relay_group.agent_token("")
            self.assertEqual(len(asked), n, "refused a moment ago: not asked again within the minute")
            self.assertIn("within a minute", str(cm.exception))
        finally:
            relay_group.urllib.request.urlopen = saved
            relay_group.own_container_id = saved_cid
            relay_group.forget_token()
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_a_route_opens_its_session_on_the_door_that_keeps_a_catalog(self):
        """Examplen's office, msg 22 (2026-12-03): its group answers through Claude Desktop, whose door lists no providers,
        so every «@ds» fell to the answerer and waited about an hour — a route goes to azaria there."""
        env = {k: os.environ.get(k) for k in ("AGENT_URL", "ROUTE_AGENT_URL")}
        saved = relay_group._resolves
        try:
            os.environ.pop("ROUTE_AGENT_URL", None)
            relay_group._resolves = lambda host: True
            os.environ["AGENT_URL"] = "http://bina-claude:3082"
            self.assertEqual(relay_group.route_door(), ("http://azaria:3081", "azaria"))
            relay_group._resolves = lambda host: False                       # an office that runs no azaria
            self.assertEqual(relay_group.route_door(), ("http://bina-claude:3082", ""), "its own door, as before")
            os.environ["AGENT_URL"] = "http://azaria:3081/"
            self.assertEqual(relay_group.route_door(), ("http://azaria:3081", ""), "the answerer's own token")
            os.environ["ROUTE_AGENT_URL"] = "http://azaria-2:3081/"
            self.assertEqual(relay_group.route_door(), ("http://azaria-2:3081", "azaria-2"))
        finally:
            relay_group._resolves = saved
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_a_routes_token_is_its_own_doors_never_the_answerers(self):
        asked = []

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{"token":"DS-T0K"}'

        def vault(req, timeout=0):
            asked.append(req.full_url)
            return R()
        saved, saved_cid = relay_group.urllib.request.urlopen, relay_group.own_container_id
        env = {k: os.environ.get(k) for k in ("RELAY_AGENT_SERVICE", "DGO_AGENT_TOKEN")}
        relay_group.own_container_id = lambda: "c" * 64
        relay_group.urllib.request.urlopen = vault
        try:
            os.environ["RELAY_AGENT_SERVICE"] = "bina-claude"
            os.environ["DGO_AGENT_TOKEN"] = "THE-ANSWERERS"
            self.assertEqual(relay_group.agent_token("", "azaria"), "DS-T0K")
            self.assertTrue(asked[0].endswith("/api/agent-token/azaria"))
            self.assertEqual(relay_group.agent_token(""), "THE-ANSWERERS", "the answerer's own stays its own")
            relay_group.agent_token("", "azaria")
            self.assertEqual(len(asked), 1, "kept five minutes in memory, apart from the answerer's")
            relay_group.forget_token("azaria")
            relay_group.agent_token("", "azaria")
            self.assertEqual(len(asked), 2, "a door that refused it (401) is asked again")
        finally:
            relay_group.urllib.request.urlopen, relay_group.own_container_id = saved, saved_cid
            relay_group._TOKENS.clear()
            for k, v in env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


class HeartbeatTests(unittest.TestCase):
    """azg-101: the service's healthcheck reads «the next beat is due by» — every pass, and the wait the relay announced."""

    def test_the_beat_follows_the_loop_and_an_announced_wait(self):
        class R:
            def cmd(self, *a):
                return "OK"
        path = os.path.join(tempfile.mkdtemp(), "alive")
        os.environ["RELAY_HEARTBEAT"] = path
        now = [1000.0]
        try:
            s = relay_group.Status("g", "-1", clock=lambda: now[0])
            s.write(R())
            self.assertEqual(open(path, encoding="utf-8").read(), "1180", "a pass: due within three minutes")
            s.expect(R(), 700)
            self.assertEqual(open(path, encoding="utf-8").read(), "1760", "a door call of 700 s: due after it")
            now[0] = 1005.0
            s.back()
            self.assertEqual(open(path, encoding="utf-8").read(), "1185",
                             "the call returned: the three-minute rule again AT ONCE, not at the next write (the reader)")
            now[0] = 1010.0
            s.write(R())
            self.assertEqual(open(path, encoding="utf-8").read(), "1190")
            relay_group.ALIVE.append(lambda: False)           # the bot's reader thread died
            now[0] = 1020.0
            s.write(R())
            self.assertEqual(open(path, encoding="utf-8").read(), "1190", "no beat while nobody reads the bot")
        finally:
            os.environ.pop("RELAY_HEARTBEAT", None)
            relay_group.ALIVE.clear()

    def test_an_outage_is_waited_out_healthy_for_a_while_never_forever(self):
        # the reader's second look: a relay that can never reach redis (a wrong password) beat «healthy» forever
        from unittest import mock

        class Refused:
            sock = None
            def connect(self):
                raise ConnectionError("redis refused: WRONGPASS invalid username-password pair")
            def close(self):
                pass
        clock = [1000.0]
        sleeps = [0]

        def sleep(s):
            sleeps[0] += 1
            if sleeps[0] > 4:
                raise KeyboardInterrupt
            clock[0] += 400
        path = os.path.join(tempfile.mkdtemp(), "alive")
        tmp = tempfile.mkdtemp()
        os.environ.update({"RELAY_HEARTBEAT": path, "SESSION_FILE": os.path.join(tmp, "session")})
        saved = relay_group.Redis
        relay_group.Redis = lambda *a, **k: Refused()
        try:
            with mock.patch.object(relay_group.time, "time", lambda: clock[0]), \
                    mock.patch.object(relay_group.time, "sleep", sleep):
                with self.assertRaises(KeyboardInterrupt):
                    relay_group.main(["relay", "--session", "local_x", "--sweep", "0", "--chat-id", "-100"])
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "1985", "beats at 1000, 1400 and 1800 s into the outage; none at 2200")
        finally:
            relay_group.Redis = saved
            for k in ("RELAY_HEARTBEAT", "SESSION_FILE"):
                os.environ.pop(k, None)

    def test_no_heartbeat_path_writes_nothing(self):
        os.environ.pop("RELAY_HEARTBEAT", None)
        relay_group.beat(1.0)                 # never raises, writes nowhere


class OnlyApprovedReplayTests(unittest.TestCase):
    """azg-401, the second reader: a replay by hand (`--once`) runs no command, and «only approved» held only in the
    command path — a stranger's message went to the session in a replay. Now the gate holds there too."""

    def test_a_replay_by_hand_keeps_a_stranger_from_the_session(self):
        import test_desk
        data_dir = tempfile.mkdtemp()
        with open(os.path.join(data_dir, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"access": {"people": ["5001 משה"], "only_approved": True}}, fh, ensure_ascii=False)
        r = test_desk.FakeRedis()
        msg = dict(test_desk.owner_msg(1800, "היי"), out=False, sender_id=7777, sender="זר")
        entry = ("5-0", ["type", "message.new", "at", test_desk.T0, "data", json.dumps(msg, ensure_ascii=False)])

        def cmd(op, *a, _orig=r.cmd):
            if op == "XREVRANGE":
                return [entry]
            if op == "XRANGE":
                return [entry]
            return _orig(op, *a)
        r.cmd = cmd
        sent = []
        saved_env = {k: os.environ.get(k) for k in ("AZARIA_GROUP_DATA", "SESSION_FILE", "STATE_FILE")}
        os.environ["AZARIA_GROUP_DATA"] = data_dir
        # the cursor in the test's own folder — the default (/state/last-id) is a real path on the machine, and another
        # test then resumed from this one's cursor (measured: C:\state\last-id «5-0»)
        os.environ["STATE_FILE"] = os.path.join(data_dir, "last-id")
        os.environ["SESSION_FILE"] = os.path.join(data_dir, "session")
        sys.modules.pop("server", None)
        import commands
        commands._ACCESS.update(last=(set(), False), said=False)
        names = ("Redis", "tell_agent", "bot_token", "mark_received", "notify")
        saved = {n: getattr(relay_group, n) for n in names}
        relay_group.Redis = lambda *a, **k: r
        relay_group.tell_agent = lambda session, text, tp, group=False: sent.append(text)
        relay_group.bot_token = lambda label: ""
        relay_group.mark_received = lambda *a, **k: None
        relay_group.notify = lambda *a, **k: True
        try:
            rc = relay_group.main(["relay", "--session", "local_s", "--once", "--chat-id", str(test_desk.GROUP)])
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)
            sys.modules.pop("server", None)
            commands._ACCESS.update(last=(set(), False), said=False)
            for k, v in saved_env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual((rc, sent), (0, []), "the stranger's message never reached the session")

    def test_the_live_loop_keeps_a_stranger_out_and_never_calls_it_delivered(self):
        import test_desk
        data_dir = tempfile.mkdtemp()
        with open(os.path.join(data_dir, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"access": {"people": ["5001 משה"], "only_approved": True}}, fh, ensure_ascii=False)
        r = test_desk.FakeRedis()
        msg = dict(test_desk.owner_msg(1801, "היי"), out=False, sender_id=7777, sender="זר")
        stream = [("6-0", ["type", "message.new", "at", test_desk.T0, "data", json.dumps(msg, ensure_ascii=False)])]
        reads = [0]

        def cmd(op, *a, _orig=r.cmd):
            if op == "XREVRANGE":
                return []
            if op == "XREAD":
                reads[0] += 1
                if reads[0] > 2:
                    raise KeyboardInterrupt
                return [[a[-2], [e for e in stream if e[0] > a[-1] or a[-1] in ("0-0", "$")]]]
            return _orig(op, *a)
        r.cmd = cmd
        sent = []
        saved_env = {k: os.environ.get(k) for k in ("AZARIA_GROUP_DATA", "SESSION_FILE", "STATE_FILE")}
        os.environ.update({"AZARIA_GROUP_DATA": data_dir, "STATE_FILE": os.path.join(data_dir, "last-id"),
                           "SESSION_FILE": os.path.join(data_dir, "session")})
        sys.modules.pop("server", None)
        import commands
        commands._ACCESS.update(last=(set(), False), said=False)
        names = ("Redis", "tell_agent", "bot_token", "mark_received", "notify")
        saved = {n: getattr(relay_group, n) for n in names}
        relay_group.Redis = lambda *a, **k: r
        relay_group.tell_agent = lambda session, text, tp, group=False: sent.append(text)
        relay_group.bot_token = lambda label: ""
        relay_group.mark_received = lambda *a, **k: None
        relay_group.notify = lambda *a, **k: True
        try:
            with self.assertRaises(KeyboardInterrupt):
                relay_group.main(["relay", "--session", "local_s", "--sweep", "0", "--chat-id", str(test_desk.GROUP)])
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)
            sys.modules.pop("server", None)
            commands._ACCESS.update(last=(set(), False), said=False)
            for k, v in saved_env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual(sent, [], "the stranger's message never reached the session")
        doc = json.loads(r.status)
        self.assertIsNone(doc.get("last_delivered"), "a kept-out message is not «the last delivered»")
        self.assertEqual(doc.get("last_in", {}).get("msg"), 1801, "…though it did come in")


class StopTests(unittest.TestCase):
    def test_no_group_is_refused_never_every_chat_of_the_account(self):
        # azg-203: no office's group in the code — and with neither --chat nor --chat-id every chat would match
        saved = os.environ.pop("TELEGRAM_GROUP", None)     # set, it IS a group: the test would enter the real loop
        try:
            self.assertEqual(relay_group.main(["relay", "--session", "local_x", "--sweep", "0"]), 2)
        finally:
            if saved is not None:
                os.environ["TELEGRAM_GROUP"] = saved

    def test_a_stop_asked_ends_the_loop_between_messages_with_zero(self):
        import test_desk
        r = test_desk.FakeRedis()
        r.cmd = lambda op, *a: [] if op == "XREVRANGE" else None
        saved = relay_group.Redis
        relay_group.Redis = lambda *a, **k: r
        tmp = tempfile.mkdtemp()
        os.environ["SESSION_FILE"] = os.path.join(tmp, "session")
        relay_group.STOP.set()
        try:
            self.assertEqual(relay_group.main(["relay", "--session", "local_x", "--sweep", "0", "--chat-id", "-100"]), 0)
        finally:
            relay_group.STOP.clear()
            relay_group.Redis = saved
            os.environ.pop("SESSION_FILE", None)


class LoopTests(unittest.TestCase):
    """main() end to end over a fake stream: the door refuses with a full composer, the relay starts a new session,
    keeps its id, tells the group one line, and hands the SAME message to the new session — once."""

    def test_a_dead_session_is_renewed_and_the_waiting_message_goes_to_the_new_one(self):
        import test_desk
        r = test_desk.FakeRedis()
        msg = json.dumps(test_desk.owner_msg(1610, "צריך להזמין תז חדש"), ensure_ascii=False)
        stream = [("1-0", ["type", "message.new", "at", test_desk.T0, "data", msg])]
        state = {"xread": 0, "sent": [], "started": [], "told": []}

        def cmd(op, *a, _orig=r.cmd):
            if op == "XREVRANGE":
                return []
            if op == "XREAD":
                state["xread"] += 1
                if state["xread"] > 4:
                    raise KeyboardInterrupt
                after = a[-1]
                new = [e for e in stream if after in ("0-0", "$") or e[0] > after]
                return [[relay_group.STREAM, new]] if new else None
            return _orig(op, *a)
        r.cmd = cmd

        def tell(session, text, token_path, group=False):
            if session == "local_dead":
                raise ConnectionError(COMPOSER)
            state["sent"].append((session, text))

        def start(text, token_path, **_):          # start_session's keywords (group=, DGO-3143) are the real one's
            state["started"].append(text)
            return "local_fresh"

        tmp = tempfile.mkdtemp()
        env = {"SESSION_FILE": os.path.join(tmp, "session"), "RELAY_ROTATE_SECONDS": "0", "RELAY_ROTATE_GAP": "0"}
        saved_env = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        names = ("Redis", "tell_agent", "start_session", "bot_token", "mark_received", "tell_group", "write_state",
                 "notify")
        saved = {n: getattr(relay_group, n) for n in names}
        saved_sleep = relay_group.time.sleep
        state["notices"] = []
        relay_group.notify = lambda sid, title, body, level="warning": state["notices"].append((sid, level)) or True
        relay_group.Redis = lambda *a, **k: r
        relay_group.tell_agent = tell
        relay_group.start_session = start
        relay_group.bot_token = lambda label: "1:T"
        relay_group.mark_received = lambda *a, **k: None
        relay_group.tell_group = lambda tok, chat, text: state["told"].append(text) or True
        real_write = relay_group.write_state
        relay_group.write_state = lambda path, v: real_write(path, v) if path == env["SESSION_FILE"] else None
        relay_group.time.sleep = lambda s: None
        try:
            with self.assertRaises(KeyboardInterrupt):
                relay_group.main(["relay", "--session", "local_dead", "--sweep", "0", "--chat-id", str(test_desk.GROUP)])
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)
            relay_group.time.sleep = saved_sleep
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(len(state["started"]), 1, "one new session")
        self.assertIn("local_dead", state["started"][0], "the brief names the session it replaces")
        self.assertEqual([s for s, _ in state["sent"]], ["local_fresh"], "the waiting message, once, to the new one")
        self.assertIn("msg 1610", state["sent"][0][1])
        with open(env["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines(), ["local_fresh", "local_dead", "0"],
                             "the new session took the message: proven")
        self.assertEqual(state["told"], [relay_group.renewed_text()])
        self.assertEqual(state["notices"], [("relay-renewed", "info")], "the office's board knows, once")
        doc = json.loads(r.status)
        self.assertEqual(doc["session"], "local_fresh")
        self.assertEqual(doc["last_delivered"]["msg"], 1610)
        self.assertIsNone(doc["refusing"])


class SweepLoopTests(unittest.TestCase):
    """The second reader's first finding: a sweep that handed nothing over («nothing open», «busy») reset the renewal
    clock, the sweep's window (600 s) is shorter than the renewal's, and a gone session was never renewed (41 refusals,
    0 renewals in a simulated 6 hours). Here the sweep alternates «refused, the session is gone» and «nothing open»,
    with no message in the group: the relay must renew anyway, and through the sweep."""

    def test_a_gone_session_is_renewed_through_the_sweep_alone(self):
        import test_desk
        import time as _time
        r = test_desk.FakeRedis()
        state = {"xread": 0, "sweeps": 0, "started": []}

        def cmd(op, *a, _orig=r.cmd):
            if op == "XREVRANGE":
                return []
            if op == "XREAD":
                state["xread"] += 1
                if state["xread"] > 400 or state["started"]:
                    raise KeyboardInterrupt
                _time.sleep(0.005)                       # real time moves: the renewal clock is the wall clock
                return None
            return _orig(op, *a)
        r.cmd = cmd

        def fake_sweep(rr, session, token_path, stale_s, held=frozenset()):
            state["sweeps"] += 1
            if state["sweeps"] % 2:
                raise ConnectionError(GONE)
            return "nothing open", False

        tmp = tempfile.mkdtemp()
        env = {"SESSION_FILE": os.path.join(tmp, "session"), "RELAY_ROTATE_SECONDS": "0.2", "RELAY_ROTATE_GAP": "0"}
        saved_env = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        names = ("Redis", "sweep", "start_session", "bot_token", "tell_group", "notify", "desk_counts")
        saved = {n: getattr(relay_group, n) for n in names}
        relay_group.Redis = lambda *a, **k: r
        relay_group.sweep = fake_sweep
        relay_group.start_session = lambda text, tp, **_: state["started"].append(text) or "local_fresh"
        relay_group.bot_token = lambda label: ""
        relay_group.tell_group = lambda *a: True
        relay_group.notify = lambda *a, **k: True
        relay_group.desk_counts = lambda *a: None
        try:
            with self.assertRaises(KeyboardInterrupt):
                relay_group.main(["relay", "--session", "local_gone", "--sweep", "0.001", "--chat-id", "-100"])
        finally:
            for n, v in saved.items():
                setattr(relay_group, n, v)
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(len(state["started"]), 1, "renewed through the sweep, «nothing open» between the refusals "
                         "notwithstanding (%d sweeps)" % state["sweeps"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
