"""The usage-cut waker (wake-cut.py, DGO-2887) — its reading of a cut, its choice, and whole rounds against a fake adapter.

    python3 -m unittest apps/bina-claude/test_wake_cut.py

What these hold: a cut's reset is the API's own resetsAt, and only without it the words, read in their zone on the
12-hour or the 24-hour clock, with or without a date, as the first such moment at or after the cut — across a clock
that goes back too; a session is a cut only when its last line of the conversation is the limit's error line
(bookkeeping after it does not count; an answer, an interruption or another error does); only cut sessions are woken,
never twice — not even after a round killed mid-send —, not before their reset, never a stopped one, a scheduled task's
run, a stale cut, one without room, one the owner wrote to since the round began, or one Azaria Live let go (by its
id, or by the promise it began as, after the adapter forgot it); at most N in ten minutes, the
oldest first, a wake that pressed nothing tried again only after 15 minutes; a stale cut is said once; one odd
transcript never stops a round; a dry run sends and writes nothing.
"""
import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).parent
UTC = dt.timezone.utc


def load():
    loader = importlib.machinery.SourceFileLoader("bina_claude_wake_cut", str(HERE / "wake-cut.py"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


W = load()


def at(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def cut_record(uuid="36fb4c96", ts="2026-12-05T02:48:45.273Z", text="You've hit your session limit · resets 5:10am "
               "(Asia/Jerusalem)", resets_at=1796440200, api_error="usage_limit_reached", kind="five_hour"):
    """A cut as Claude Code wrote it on the HP at 04:48 (local_3b294da0), trimmed to what matters."""
    r = {"parentUuid": "06068ff4", "isSidechain": False, "type": "assistant", "uuid": uuid, "timestamp": ts,
         "error": "rate_limit", "isApiErrorMessage": True, "apiErrorStatus": 429, "entrypoint": "claude-desktop",
         "message": {"model": "<synthetic>", "role": "assistant", "stop_reason": "stop_sequence",
                     "content": [{"type": "text", "text": text}]}}
    if api_error:
        r["apiError"] = api_error
    if resets_at is not None:
        info = {"status": "rejected", "resetsAt": resets_at, "rateLimitType": kind}
        r["apiErrorParams"] = {"rate_limit_info": info}
        r["quotaLimits"] = dict(info)
    return r


BOOKKEEPING = [{"type": "last-prompt", "leafUuid": "36fb4c96"}, {"type": "custom-title", "customTitle": "t"},
               {"type": "agent-name", "agentName": "t"}, {"type": "atis-latch", "atis": ""},
               {"type": "bridge-session", "bridgeSessionId": "cse_1"}, {"type": "mode", "mode": "x"},
               {"type": "cost-state", "totalCostUSD": 0}]


def user(text, ts="2026-12-04T22:12:00Z", uuid="u1"):
    return {"type": "user", "isSidechain": False, "uuid": uuid, "timestamp": ts,
            "message": {"role": "user", "content": text}}


class ParseReset(unittest.TestCase):
    def test_12_hour_clock_with_minutes_in_its_zone(self):
        # 18:18 in Jerusalem (UTC+2 in December), «resets 7:10pm» → 19:10 local the same day
        self.assertEqual(W.parse_reset("You've hit your session limit · resets 7:10pm (Asia/Jerusalem)",
                                       at("2026-12-04T16:18:59Z")), at("2026-12-04T17:10:00Z"))

    def test_12_hour_clock_without_minutes_and_another_zone(self):
        # Damascus is UTC+3 all year: 13:00 local, «resets 5pm» → 17:00 local = 14:00Z
        self.assertEqual(W.parse_reset("You've hit your weekly limit · resets 5pm (Asia/Damascus)",
                                       at("2026-11-28T10:00:00Z")), at("2026-11-28T14:00:00Z"))

    def test_midnight_after_the_cut_is_the_next_day(self):
        # cut at 23:46 local, «resets 12:10am» → 00:10 local the next day (12am is midnight, not noon)
        self.assertEqual(W.parse_reset("You've hit your session limit · resets 12:10am (Asia/Jerusalem)",
                                       at("2026-12-04T21:46:30Z")), at("2026-12-04T22:10:00Z"))

    def test_noon(self):
        self.assertEqual(W.parse_reset("resets 12pm (UTC)", at("2026-12-05T09:00:00Z")), at("2026-12-05T12:00:00Z"))

    def test_24_hour_clock(self):
        self.assertEqual(W.parse_reset("You've hit your session limit · resets 19:10 (Asia/Jerusalem)",
                                       at("2026-12-04T16:18:59Z")), at("2026-12-04T17:10:00Z"))

    def test_a_reset_in_the_cuts_own_minute_is_that_minute(self):
        self.assertEqual(W.parse_reset("resets 7:10pm (Asia/Jerusalem)", at("2026-12-04T17:10:40Z")),
                         at("2026-12-04T17:10:00Z"))

    def test_summer_time(self):
        # July: Jerusalem is UTC+3
        self.assertEqual(W.parse_reset("resets 3pm (Asia/Jerusalem)", at("2026-07-01T10:00:00Z")),
                         at("2026-07-01T12:00:00Z"))

    def test_the_hour_the_clock_goes_back_over(self):
        # 2026-10-25 02:00 IDT → 01:00 IST: 01:00–02:00 comes twice. A cut at 01:45 in the second pass (+02, 23:45Z)
        # with «resets 1:50am» is due five minutes later — not at the first pass's 01:50 (+03, 22:50Z), before the cut
        self.assertEqual(W.parse_reset("resets 1:50am (Asia/Jerusalem)", at("2026-10-24T23:45:00Z")),
                         at("2026-10-24T23:50:00Z"))
        # …and a cut in the first pass takes the first
        self.assertEqual(W.parse_reset("resets 1:50am (Asia/Jerusalem)", at("2026-10-24T22:45:00Z")),
                         at("2026-10-24T22:50:00Z"))

    def test_a_date(self):
        self.assertEqual(W.parse_reset("You've hit your weekly limit · resets Dec 8, 5pm (Asia/Jerusalem)",
                                       at("2026-12-05T03:00:00Z")), at("2026-12-08T15:00:00Z"))
        self.assertEqual(W.parse_reset("resets December 8 at 5:30pm (Asia/Jerusalem)", at("2026-12-05T03:00:00Z")),
                         at("2026-12-08T15:30:00Z"))

    def test_a_date_past_new_year(self):
        self.assertEqual(W.parse_reset("resets Jan 2, 5pm (Asia/Jerusalem)", at("2026-12-30T10:00:00Z")),
                         at("2027-01-02T15:00:00Z"))

    def test_the_old_form_with_its_epoch(self):
        self.assertEqual(W.parse_reset("Claude AI usage limit reached|1796440200", at("2026-12-05T02:48:45Z")),
                         at("2026-12-05T03:10:00Z"))

    def test_what_it_cannot_read_is_none(self):
        for text in ("You've hit your session limit", "resets soon", "resets 5pm (Mars/Base)", "resets 25:10 (UTC)",
                     "resets 13pm (UTC)", "resets 5 (UTC)", "resets Foo 8, 5pm (UTC)", "",
                     "resets 7:10pm", "resets 7:10pm (Asia/Jerusalem"):          # no zone: no moment
            self.assertIsNone(W.parse_reset(text, at("2026-12-05T02:48:45Z")), text)

    def test_an_epoch_that_is_none(self):
        for v in (1e300, 1e20, 253402300800, -5, 0, True, "1796440200", None):
            self.assertIsNone(W.epoch(v), v)
        self.assertEqual(W.epoch(1796440200000), at("2026-12-05T03:10:00Z"))     # milliseconds


class CutOf(unittest.TestCase):
    def test_tonights_cut_reads_its_resets_at(self):
        c = W.cut_of([user("go"), cut_record()] + BOOKKEEPING)
        self.assertEqual(c["id"], "36fb4c96")
        self.assertEqual(c["reset"], at("2026-12-05T03:10:00Z"))     # 05:10 Asia/Jerusalem
        self.assertEqual(c["kind"], "five_hour")
        self.assertFalse(c["queued"])

    def test_the_api_reset_wins_over_the_words(self):
        c = W.cut_of([cut_record(text="You've hit your session limit · resets 7:10pm (Asia/Jerusalem)")])
        self.assertEqual(c["reset"], at("2026-12-05T03:10:00Z"))

    def test_without_resets_at_the_words(self):
        c = W.cut_of([cut_record(resets_at=None)])
        self.assertEqual(c["reset"], at("2026-12-05T03:10:00Z"))
        c = W.cut_of([cut_record(resets_at=1e300)])                 # an epoch that is none: the words
        self.assertEqual(c["reset"], at("2026-12-05T03:10:00Z"))

    def test_by_its_words_alone(self):
        c = W.cut_of([cut_record(api_error=None, resets_at=None,
                                 text="You’ve hit your session limit · resets 7:10pm (Asia/Jerusalem)",
                                 ts="2026-12-04T16:18:59Z")])
        self.assertEqual(c["reset"], at("2026-12-04T17:10:00Z"))

    def test_a_cut_without_its_uuid_still_has_a_key(self):
        r = cut_record()
        del r["uuid"]
        self.assertEqual(W.cut_of([r])["id"], "at-2026-12-05T02:48:45.273Z")

    def test_odd_shapes_are_read_as_they_can_be(self):
        r = cut_record(resets_at=None)
        r["apiErrorParams"] = ["a", "list"]
        self.assertEqual(W.cut_of([r])["reset"], at("2026-12-05T03:10:00Z"))
        r["message"]["content"] = [{"type": "text", "text": 5}, {"type": "text", "text": "You've hit your session "
                                                                  "limit · resets 5:10am (Asia/Jerusalem)"}]
        self.assertEqual(W.cut_of([r])["reset"], at("2026-12-05T03:10:00Z"))

    def test_an_unreadable_reset_is_still_a_cut(self):
        c = W.cut_of([cut_record(resets_at=None, text="You've hit your session limit")])
        self.assertIsNotNone(c)
        self.assertIsNone(c["reset"])

    def test_answered_after_the_cut_is_no_cut(self):
        self.assertIsNone(W.cut_of([cut_record(), user("continue")] + BOOKKEEPING))
        answer = {"type": "assistant", "uuid": "a2", "timestamp": "2026-12-04T22:13:00Z",
                  "message": {"content": [{"type": "text", "text": "Going on."}]}}
        self.assertIsNone(W.cut_of([cut_record(), user("continue"), answer]))

    def test_a_stop_or_another_error_is_no_cut(self):
        self.assertIsNone(W.cut_of([cut_record(), user("[Request interrupted by user]")]))
        ssl = {"type": "assistant", "uuid": "e", "timestamp": "2026-12-04T14:29:00Z", "isApiErrorMessage": True,
               "message": {"content": [{"type": "text", "text": "API Error: Unable to connect to API: SSL certificate "
                                                                 "has expired"}]}}
        self.assertIsNone(W.cut_of([ssl]))
        long = {"type": "assistant", "uuid": "e", "timestamp": "2026-11-24T11:24:26Z", "isApiErrorMessage": True,
                "message": {"content": [{"type": "text", "text": "Prompt is too long"}]}}
        self.assertIsNone(W.cut_of([long]))
        self.assertIsNone(W.cut_of(BOOKKEEPING))

    def test_a_subagents_line_after_it_does_not_hide_it(self):
        side = dict(user("sub"), isSidechain=True)
        self.assertIsNotNone(W.cut_of([cut_record(), side]))

    def test_a_message_waiting_in_the_apps_queue(self):
        enq = {"type": "queue-operation", "operation": "enqueue", "content": "<cross-session-message …"}
        deq = {"type": "queue-operation", "operation": "dequeue"}
        self.assertTrue(W.cut_of([cut_record(), enq])["queued"])
        self.assertFalse(W.cut_of([cut_record(), enq, deq])["queued"])

    def test_the_tail_reader_looks_past_a_long_end(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jsonl")
            with open(p, "w") as fh:
                fh.write(json.dumps(user("x" * 200000)) + "\n" + json.dumps(cut_record()) + "\n")
                for _ in range(300):                       # ~90 KB of bookkeeping: past the first 64 KB read
                    fh.write(json.dumps({"type": "cost-state", "pad": "p" * 300}) + "\n")
            self.assertEqual(W.cut_of(W.tail_records(p))["id"], "36fb4c96")


def session(sid, cut_at, reset, kind="five_hour", **kw):
    s = {"id": sid, "title": sid, "running": False, "waiting": False, "queue": 0, "stopped": False, "task": None,
         "org": "org1", "cut": {"id": f"cut-{sid}", "at": at(cut_at), "reset": at(reset) if reset else None,
                                "kind": kind, "text": "", "queued": False}}
    s.update(kw)
    return s


NOW = at("2026-12-05T03:31:00Z").timestamp()        # 05:31 in Jerusalem, 21 minutes after the 05:10 reset


class Choose(unittest.TestCase):
    def ids(self, wake):
        return [s["id"] for s in wake]

    def test_only_cut_sessions(self):
        idle = dict(session("idle", "2026-12-05T02:00:00Z", None), cut=None)
        wake, left = W.choose([idle, session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")], NOW, {}, 0, {})
        self.assertEqual(self.ids(wake), ["a"])
        self.assertEqual(left, [])

    def test_not_before_the_reset_and_its_minute(self):
        s = session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        wake, left = W.choose([s], at("2026-12-05T03:09:00Z").timestamp(), {}, 0, {})
        self.assertEqual(wake, [])
        self.assertIn("not reset yet", left[0][1])
        wake, _ = W.choose([s], at("2026-12-05T03:10:30Z").timestamp(), {}, 0, {})
        self.assertEqual(wake, [])                       # reset, but not a minute ago
        wake, _ = W.choose([s], at("2026-12-05T03:11:00Z").timestamp(), {}, 0, {})
        self.assertEqual(self.ids(wake), ["a"])

    def test_a_cut_already_woken_is_never_woken_again(self):
        s = session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        wake, left = W.choose([s], NOW, {"cut-a": NOW - 900}, 0, {})
        self.assertEqual(wake, [])
        self.assertIn("woken already", left[0][1])

    def test_at_most_n_the_oldest_first(self):
        ss = [session(f"s{i}", f"2026-12-05T02:4{i}:00Z", "2026-12-05T03:10:00Z") for i in (5, 1, 3, 2, 4)]
        wake, left = W.choose(ss, NOW, {}, 0, {}, most=3)
        self.assertEqual(self.ids(wake), ["s1", "s2", "s3"])
        self.assertEqual([s["id"] for s, why in left if "waits its turn" in why], ["s4", "s5"])

    def test_the_last_ten_minutes_count(self):
        ss = [session(f"s{i}", f"2026-12-05T02:4{i}:00Z", "2026-12-05T03:10:00Z") for i in (1, 2, 3)]
        wake, _ = W.choose(ss, NOW, {}, 2, {}, most=3)
        self.assertEqual(self.ids(wake), ["s1"])

    def test_a_wake_that_pressed_nothing_gives_its_place_for_15_minutes(self):
        ss = [session(f"s{i}", f"2026-12-05T02:4{i}:00Z", "2026-12-05T03:10:00Z") for i in (1, 2, 3, 4)]
        wake, left = W.choose(ss, NOW, {}, 0, {}, most=3, tried={"cut-s1": NOW - 300})
        self.assertEqual(self.ids(wake), ["s2", "s3", "s4"])
        self.assertIn("pressed nothing", dict((s["id"], why) for s, why in left)["s1"])
        wake, _ = W.choose(ss, NOW, {}, 0, {}, most=3, tried={"cut-s1": NOW - 960})
        self.assertEqual(self.ids(wake), ["s1", "s2", "s3"])

    def test_never_stopped_scheduled_busy_or_already_messaged(self):
        r = ("2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        queued = session("q2", *r)
        queued["cut"]["queued"] = True
        ss = [session("stop", *r, stopped=True), session("task", *r, task="shabbat-protocol"),
              session("run", *r, running=True), session("wait", *r, waiting=True), session("line", *r, queue=1),
              queued]
        wake, left = W.choose(ss, NOW, {}, 0, {})
        self.assertEqual(wake, [])
        whys = {s["id"]: why for s, why in left}
        self.assertIn("stopped", whys["stop"])
        self.assertIn("scheduled task «shabbat-protocol»", whys["task"])
        self.assertIn("in a turn", whys["run"])
        self.assertIn("owner", whys["wait"])
        self.assertIn("adapter's line", whys["line"])
        self.assertIn("app's own queue", whys["q2"])

    def test_one_its_opener_let_go_is_left_for_good(self):
        # 2026-12-26 20:38: the week's reset woke local_2af694de, replaced on the 12-24 run and told to stand down
        # 33 hours before, the run switched off by the owner (DGO-4347)
        r = ("2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        let_go, mine = session("let-go", *r), session("mine", *r)
        wake, left = W.choose([let_go, mine], NOW, {}, 0, {},
                              retired={"let-go": "told to stand down at 2026-12-25T05:25:10+02:00"})
        self.assertEqual(self.ids(wake), ["mine"])
        self.assertEqual(left, [(let_go, "left: retired — told to stand down at 2026-12-25T05:25:10+02:00")])
        self.assertEqual(self.ids(W.choose([let_go], NOW, {}, 0, {})[0]), ["let-go"])   # nobody let it go: woken

    def test_a_stale_cut_is_left(self):
        # tonight: the 7:10pm cuts the manager left at 00:12, ten hours before this round
        s = session("old", "2026-12-04T16:18:59Z", "2026-12-04T17:10:00Z")
        wake, left = W.choose([s], NOW, {}, 0, {})
        self.assertEqual(wake, [])
        self.assertIn("longer than --within 2 h", left[0][1])
        wake, _ = W.choose([s], NOW, {}, 0, {}, within_s=12 * 3600)
        self.assertEqual(self.ids(wake), ["old"])

    def test_a_weeks_cut_made_while_it_waited_keeps_it_fresh(self):
        # A: 5-hour, cut Fri 18:20, resets 19:10. B: the week's limit, hit at 18:30 while A still waited, resets Monday.
        a = session("a", "2026-12-04T16:20:00Z", "2026-12-04T17:10:00Z")
        b = session("b", "2026-12-04T16:30:00Z", "2026-12-07T06:00:00Z", kind="seven_day")
        monday = at("2026-12-07T06:05:00Z").timestamp()
        wake, left = W.choose([a, b], monday, {}, 0, {})
        self.assertEqual(self.ids(wake), ["a", "b"], left)
        # tonight: a 7:10pm cut, and a cut at 04:48 — long after its reset — that resets 05:10: the old one stays left
        old = session("old", "2026-12-04T16:18:59Z", "2026-12-04T17:10:00Z")
        new = session("new", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        wake, left = W.choose([old, new], NOW, {}, 0, {})
        self.assertEqual(self.ids(wake), ["new"])
        self.assertIn("longer than --within", left[0][1])

    def test_another_cut_of_the_account_still_ahead_holds_every_wake(self):
        a = session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        b = session("b", "2026-12-05T03:20:00Z", "2026-12-05T08:10:00Z")
        wake, left = W.choose([a, b], NOW, {}, 0, {})
        self.assertEqual(wake, [])
        self.assertIn("the account is out", dict((s["id"], why) for s, why in left)["a"])
        week = session("w", "2026-12-05T03:20:00Z", "2026-12-09T11:00:00Z", kind="seven_day")
        self.assertEqual(W.choose([a, week], NOW, {}, 0, {})[0], [])
        words = session("t", "2026-12-05T03:20:00Z", "2026-12-05T08:10:00Z", kind=None)   # read from its words
        self.assertEqual(W.choose([a, words], NOW, {}, 0, {})[0], [])

    def test_a_limit_of_one_model_holds_only_its_own(self):
        a = session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        opus = session("o", "2026-12-05T03:20:00Z", "2026-12-08T15:00:00Z", kind="seven_day_opus")
        wake, left = W.choose([a, opus], NOW, {}, 0, {})
        self.assertEqual(self.ids(wake), ["a"])
        self.assertIn("not reset yet", left[0][1])

    def test_room_by_the_apps_own_sample(self):
        a = session("a", "2026-12-05T02:48:00Z", "2026-12-05T03:10:00Z")
        before = at("2026-12-05T03:06:39Z").timestamp()     # 100 % before the reset: says nothing of after it
        after = at("2026-12-05T03:22:43Z").timestamp()
        wake, _ = W.choose([a], NOW, {}, 0, {"org1": [(before, 100, 50)]})
        self.assertEqual(self.ids(wake), ["a"])
        wake, _ = W.choose([a], NOW, {}, 0, {"org1": [(before, 100, 50), (after, 19, 53)]})
        self.assertEqual(self.ids(wake), ["a"])
        wake, left = W.choose([a], NOW, {}, 0, {"org1": [(after, 90, 53)]})
        self.assertEqual(wake, [])
        self.assertIn("no room", left[0][1])
        wake, left = W.choose([a], NOW, {}, 0, {"org1": [(after, 10, 98)]})
        self.assertEqual(wake, [])
        wake, _ = W.choose([a], NOW, {}, 0, {"other-org": [(after, 99, 99)]})
        self.assertEqual(self.ids(wake), ["a"])

    def test_an_unreadable_reset_is_left(self):
        wake, left = W.choose([session("a", "2026-12-05T02:48:00Z", None)], NOW, {}, 0, {})
        self.assertEqual(wake, [])
        self.assertIn("cannot be read", left[0][1])


class TheAdaptersOwnCodes(unittest.TestCase):
    def test_every_code_the_adapter_calls_unsent_is_unsent_here(self):
        src = (HERE / "adapter" / "server.mjs").read_text(encoding="utf-8")
        m = re.search(r"const UNSENT = new Set\(\[([^\]]+)\]\)", src)
        self.assertIsNotNone(m, "server.mjs no longer declares UNSENT as this test reads it")
        codes = set(re.findall(r'"([a-z-]+)"', m.group(1)))
        self.assertGreater(len(codes), 5)
        self.assertEqual(codes - W.UNSENT, set())


class FakeAdapter(BaseHTTPRequestHandler):
    sessions, posts, answer, live, promises = [], [], (202, {"accepted": True, "queue": 0}), {}, {}

    def log_message(self, *a):
        pass

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("authorization") != "Bearer tok":
            return self.reply(401, {"code": "token"})
        if self.path == "/v1/sessions":
            return self.reply(200, {"sessions": FakeAdapter.sessions})
        sid = self.path.rsplit("/", 1)[-1]
        sid = FakeAdapter.promises.get(sid, sid)                  # a promise of the line: the session it became
        s = next((x for x in FakeAdapter.sessions if x["id"] == sid), None)
        self.reply(200, dict(s, **FakeAdapter.live.get(sid, {}))) if s else self.reply(404, {"code": "no-session"})

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        FakeAdapter.posts.append((self.path, json.loads(self.rfile.read(n))))
        self.reply(*FakeAdapter.answer)


class OneRound(unittest.TestCase):
    """Whole rounds: the adapter's list, the app's records and transcripts, the log, the send."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.desk, self.state = root / "desk", root / "state"
        self.recs = self.desk / ".config/Claude/claude-code-sessions/acct/org1"
        self.proj = self.desk / ".claude/projects/-home-owner-MyDGO"
        self.recs.mkdir(parents=True)
        self.proj.mkdir(parents=True)
        self.state.mkdir()
        (self.state / "api-token").write_text("tok\n")
        FakeAdapter.sessions, FakeAdapter.posts, FakeAdapter.live, FakeAdapter.promises = [], [], {}, {}
        FakeAdapter.answer = (202, {"accepted": True, "queue": 0})
        old = cut_record(uuid="k5", ts="2026-12-04T16:18:59Z", resets_at=1796404200)       # 7:10pm: ten hours ago
        # cut (woken), a scheduled run, answered after its cut, archived, stopped by the owner, and a stale cut
        self.add("local_cut", "c1", {}, [user("go"), cut_record(uuid="k1")] + BOOKKEEPING)
        self.add("local_task", "c2", {"scheduledTaskId": "shabbat-protocol"}, [cut_record(uuid="k2")])
        self.add("local_done", "c3", {}, [cut_record(uuid="k3"), user("continue")])
        self.add("local_arch", "c4", {}, [cut_record(uuid="k4")], archived=True)
        self.add("local_stop", "c6", {"interruptedAwaitingPerson": {"at": 1}}, [cut_record(uuid="k6")])
        self.add("local_old", "c5", {}, [old])
        self.sample(19, 53)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAdapter)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.env = patch.dict(os.environ, {"BINA_CLAUDE_DESKTOP_HOME": str(self.desk),
                                           "BINA_CLAUDE_STATE": str(self.state),
                                           "AGENT_TOKEN_FILE": str(self.state / "api-token"),
                                           "BINA_CLAUDE_ADAPTER_PORT": str(self.server.server_port),
                                           "BINA_CLAUDE_LIVE": ""})   # never the checkout's own Live state
        self.env.start()
        self.now = [NOW]
        self.clock = patch.object(W.time, "time", side_effect=lambda: self.now[0])
        self.clock.start()
        self.said, self.err = io.StringIO(), io.StringIO()
        self.quiet = contextlib.ExitStack()
        self.quiet.enter_context(contextlib.redirect_stdout(self.said))
        self.quiet.enter_context(contextlib.redirect_stderr(self.err))

    def tearDown(self):
        self.quiet.close()
        self.clock.stop()
        self.env.stop()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def add(self, sid, cli, rec_extra, lines, archived=False):
        (self.recs / f"{sid}.json").write_text(json.dumps(dict({"sessionId": sid, "cliSessionId": cli,
                                                                "isArchived": archived}, **rec_extra)))
        (self.proj / f"{cli}.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        FakeAdapter.sessions.append({"id": sid, "title": sid, "running": False, "waiting_for": None, "queue": 0,
                                     "archived": archived, "claude_session": cli})

    def sample(self, fh, sd):
        (self.desk / ".config/Claude/plan-usage-history.json").write_text(json.dumps({"version": 2, "samples": [
            {"t": int(at("2026-12-05T03:22:43Z").timestamp() * 1000), "org": "org1", "u": {"fh": fh, "sd": sd}}]}))

    def log(self, session=None):
        p = self.state / "wake-cut.log"
        rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        return [r for r in rows if session is None or r["session"] == session]

    def live(self, body):
        """A stand-in for scripts/azaria-live.py: its `retired` answer is `body` (python)."""
        p = Path(self.tmp.name) / "azaria-live.py"
        p.write_text("import json, sys\nassert sys.argv[1:] == ['retired'], sys.argv\n" + body)
        os.environ["BINA_CLAUDE_LIVE"] = str(p)

    def test_a_session_azaria_live_let_go_is_never_woken_and_said_once(self):
        self.live("print(json.dumps({'live': False, 'retired': {'local_cut': 'replaced on the 2026-12-24T18:00 run "
                  "for never hearing its slot; Azaria Live switched off at 2026-12-25T11:10:56+02:00 by akadmin'}}))\n")
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual(FakeAdapter.posts, [])
        rows = self.log("local_cut")
        self.assertEqual([x["result"] for x in rows], ["left"])
        self.assertTrue(rows[0]["code"].startswith("left: retired — replaced on the 2026-12-24T18:00 run"), rows)
        self.assertIn("local_cut", self.said.getvalue())
        self.now[0] += 300
        W.main(["--apply", "--quiet"])
        self.assertEqual([x["result"] for x in self.log("local_cut")], ["left"])   # said once
        self.assertEqual(FakeAdapter.posts, [])

    def test_a_promise_live_let_go_leaves_the_session_it_became_after_the_adapter_forgets_it(self):
        # 12-25 11:10 the last start of the switched-off run was still in the door's line (pending-580d19ed): the
        # adapter knows what a promise became for a day, a week's reset comes later (the second reader, DGO-4347)
        self.live("print(json.dumps({'live': False, 'retired': {'pending-q': 'opened by the 2026-12-24T18:00 run', "
                  "'pending-gone': 'opened by the 2026-12-24T18:00 run'}}))\n")
        FakeAdapter.promises = {"pending-q": "local_cut"}
        self.add("local_other", "c7", {}, [cut_record(uuid="k7")])
        FakeAdapter.answer = (409, {"code": "locked", "error": "another drive"})   # nothing pressed: tried again
        W.main(["--apply", "--quiet"])
        cache = json.loads((self.state / "wake-cut-promises.json").read_text())
        self.assertEqual(cache, {"pending-q": "local_cut", "pending-gone": None})
        self.assertEqual([x["code"] for x in self.log("local_cut")],
                         ["left: retired — opened by the 2026-12-24T18:00 run (it began as pending-q)"])
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_other/messages"])
        FakeAdapter.promises = {}                                 # a day on: the adapter forgot it
        self.now[0] += 960
        W.main(["--apply", "--quiet"])
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_other/messages"] * 2)
        self.assertEqual(json.loads((self.state / "wake-cut-promises.json").read_text()), cache)
        self.said.seek(0)
        self.said.truncate()
        self.assertEqual(W.main(["--json"]), 0)                   # and the dry run still leaves it
        whys = {r["session"]: r["why"] for r in json.loads(self.said.getvalue())["left"]}
        self.assertIn("it began as pending-q", whys["local_cut"])

    def test_a_promise_that_became_lives_manager_is_never_left(self):
        # a start is marked released also when it becomes the manager: the session it became is Live's `kept`
        self.live("print(json.dumps({'live': True, 'retired': {'pending-m': 'opened by the 2026-12-23T18:00 run, "
                  "which is over'}, 'kept': ['local_cut']}))\n")
        FakeAdapter.promises = {"pending-m": "local_cut"}
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_cut/messages"])
        self.assertEqual(json.loads((self.state / "wake-cut-promises.json").read_text()),
                         {"pending-m": "local_cut"})                    # asked, and kept out all the same

    def test_promises_are_asked_the_never_asked_first_then_the_longest_unasked(self):
        w = W.where()
        (self.state / "wake-cut-promises.json").write_text(json.dumps({"pending-a": 100.0, "pending-b": 50.0}))
        for p in ("pending-a", "pending-b", "pending-c"):                 # each still a promise of the line
            FakeAdapter.sessions.append({"id": p, "title": p, "queued": True})
        retired = {"pending-a": "x", "pending-b": "x", "pending-c": "x"}
        W.promised(w, retired, save=True, most=1, now=200.0)
        read = lambda: json.loads((self.state / "wake-cut-promises.json").read_text())
        self.assertEqual(read(), {"pending-a": 100.0, "pending-b": 50.0, "pending-c": 200.0})
        W.promised(w, retired, save=True, most=1, now=300.0)
        self.assertEqual(read(), {"pending-a": 100.0, "pending-b": 300.0, "pending-c": 200.0})

    def test_piped_in_it_finds_azaria_live_in_the_checkout_it_was_given(self):
        # `dgo bina-claude wake-cut` pipes this file in: its __file__ is «<stdin>» (the second reader)
        root = Path(self.tmp.name) / "office"
        (root / "scripts").mkdir(parents=True)
        (root / "scripts" / "azaria-live.py").write_text(
            "import json\nprint(json.dumps({'live': False, 'retired': {'local_cut': 'x'}, 'kept': []}))\n")
        os.environ.pop("BINA_CLAUDE_LIVE", None)
        with patch.object(W, "__file__", "<stdin>"), patch.dict(os.environ, {"BBOX_REPO_HOST": str(root)}):
            self.assertEqual(W.retired_of(), ({"local_cut": "x"}, []))
        with patch.object(W, "__file__", "<stdin>"), patch.dict(os.environ, {"BBOX_REPO_HOST": str(root / "no")}):
            self.assertEqual(W.retired_of(), ({}, []))
        self.assertIn("is not found", self.err.getvalue())

    def test_a_live_that_cannot_be_asked_leaves_nothing_out_and_says_so(self):
        self.live("sys.exit('Traceback: boom')\n")
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_cut/messages"])
        self.assertIn("let-go sessions cannot be read", self.err.getvalue())

    def test_a_dry_run_sends_and_writes_nothing(self):
        self.assertEqual(W.main(["--json"]), 0)
        self.assertEqual(FakeAdapter.posts, [])
        self.assertFalse((self.state / "wake-cut.log").exists())
        out = json.loads(self.said.getvalue())
        self.assertEqual([r["session"] for r in out["wake"]], ["local_cut"])
        whys = {r["session"]: r["why"] for r in out["left"]}
        self.assertEqual(set(whys), {"local_task", "local_stop", "local_old"})   # not the answered, not the archived
        self.assertIn("stopped", whys["local_stop"])
        self.assertIn("longer than --within", whys["local_old"])

    def test_apply_wakes_the_cut_once(self):
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual(len(FakeAdapter.posts), 1)
        path, body = FakeAdapter.posts[0]
        self.assertEqual(path, "/v1/sessions/local_cut/messages")
        self.assertEqual(body["text"], "You were cut by the account's usage limit at 2026-12-05 04:48 Asia/Jerusalem; "
                                       "the window has reset — continue your item from where you stopped. "
                                       "(the office's waker)")
        log = self.log("local_cut")
        self.assertEqual([(x["cut"], x["result"]) for x in log], [("k1", "sending"), ("k1", "sent")])
        self.assertEqual(log[1]["reset"], "2026-12-05T03:10:00+00:00")
        # the next round: the same cut is still the session's last line (its turn has not begun), and is not sent again
        self.now[0] += 300
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual(len(FakeAdapter.posts), 1)

    def test_a_stale_cut_is_said_once(self):
        W.main(["--apply", "--quiet"])
        self.now[0] += 300
        W.main(["--apply", "--quiet"])
        self.assertEqual([x["result"] for x in self.log("local_old")], ["left"])
        self.assertEqual(sum("local_old" in line for line in self.said.getvalue().splitlines()), 1)
        self.assertNotIn("local_task", self.said.getvalue())       # a quiet round names only what it gave up on

    def test_queued_in_the_line_counts_as_woken(self):
        FakeAdapter.answer = (202, {"accepted": True, "queued": True, "queue": 2})
        W.main(["--apply", "--quiet"])
        self.assertEqual(self.log("local_cut")[-1]["result"], "queued")
        W.main(["--apply", "--quiet"])
        self.assertEqual(len(FakeAdapter.posts), 1)

    def test_a_round_killed_mid_send_never_sends_it_again(self):
        # what the log holds when the round died between its «sending» line and the answer
        (self.state / "wake-cut.log").write_text(json.dumps({"at": "2026-12-05T03:25:00+00:00", "session": "local_cut",
                                                             "cut": "k1", "result": "sending"}) + "\n")
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual(FakeAdapter.posts, [])

    def test_the_logs_last_ten_minutes_count(self):
        lines = [{"at": "2026-12-05T03:25:00+00:00", "session": f"x{i}", "cut": f"other{i}", "result": "sent"}
                 for i in range(3)]
        (self.state / "wake-cut.log").write_text("".join(json.dumps(x) + "\n" for x in lines))
        W.main(["--apply", "--quiet"])
        self.assertEqual(FakeAdapter.posts, [])                  # three wakes six minutes ago: its turn waits
        self.now[0] = at("2026-12-05T03:35:30Z").timestamp()     # ten and a half minutes after them
        W.main(["--apply", "--quiet"])
        self.assertEqual(len(FakeAdapter.posts), 1)

    def test_no_room_by_the_apps_sample(self):
        self.sample(90, 53)
        W.main(["--apply", "--quiet"])
        self.assertEqual(FakeAdapter.posts, [])
        W.main(["--json"])
        self.assertIn("no room", {r["session"]: r["why"] for r in json.loads(
            self.said.getvalue()[self.said.getvalue().index("{"):])["left"]}["local_cut"])

    def test_the_owner_wrote_to_it_since_the_round_began(self):
        FakeAdapter.live = {"local_cut": {"running": True}}       # the list said idle; asked again, it is in a turn
        W.main(["--apply", "--quiet"])
        self.assertEqual(FakeAdapter.posts, [])
        self.assertEqual(self.log("local_cut"), [])

    def test_one_odd_transcript_never_stops_a_round(self):
        self.add("local_odd", "c7", {}, [dict(cut_record(uuid="k7"), message="a string, not a message")])
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_cut/messages"])
        self.assertIn("cannot be read", self.err.getvalue())

    def test_a_stale_cut_tried_before_is_still_said(self):
        (self.state / "wake-cut.log").write_text(json.dumps({"at": "2026-12-04T17:30:00+00:00", "session": "local_old",
                                                             "cut": "k5", "result": "unsent"}) + "\n")
        W.main(["--apply", "--quiet"])
        self.assertEqual([x["result"] for x in self.log("local_old")], ["unsent", "left"])

    def test_no_wake_starts_late_in_a_round_and_none_outlives_its_kill(self):
        with patch.object(W.time, "monotonic", side_effect=[0, 500] + [500] * 10):
            W.main(["--apply", "--quiet"])
        self.assertEqual(FakeAdapter.posts, [])                  # 500 s in: the next round
        self.assertEqual(self.log("local_cut"), [])
        seen = []
        real = W.wake_one
        with patch.object(W.time, "monotonic", side_effect=[0, 100, 400, 400] + [400] * 10), \
                patch.object(W, "wake_one", side_effect=lambda w, s, timeout: seen.append(timeout) or real(w, s, timeout)):
            W.main(["--apply", "--quiet"])
        self.assertEqual(seen, [170])                            # 570 s, the kill's margin, less the 400 gone
        self.assertEqual(len(FakeAdapter.posts), 1)

    def test_asked_again_past_the_rounds_time_waits_for_the_next(self):
        with patch.object(W.time, "monotonic", side_effect=[0, 100, 430] + [430] * 10):
            W.main(["--apply", "--quiet"])
        self.assertEqual(FakeAdapter.posts, [])

    def test_one_session_of_an_odd_shape_never_stops_a_round(self):
        FakeAdapter.sessions.append({"title": "no id", "claude_session": ["a", "list"]})
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)
        self.assertEqual([p for p, _ in FakeAdapter.posts], ["/v1/sessions/local_cut/messages"])
        self.assertIn("cannot be read", self.err.getvalue())

    def test_an_answer_it_cannot_read_is_a_maybe_never_a_crash(self):
        FakeAdapter.answer = (409, {"code": ["not", "a", "string"]})
        self.assertEqual(W.main(["--apply", "--quiet"]), 2)
        self.assertEqual(self.log("local_cut")[-1]["result"], "maybe")
        FakeAdapter.posts.clear()
        (self.state / "wake-cut.log").unlink()
        FakeAdapter.answer = (202, ["not", "a", "dict"])
        self.assertEqual(W.main(["--apply", "--quiet"]), 0)       # a 2xx: it went
        self.assertEqual(self.log("local_cut")[-1]["result"], "sent")
        s = {"id": "x", "cut": {"at": at("2026-12-05T02:48:45Z"), "text": ""}}
        with patch.object(W, "call", side_effect=KeyError("odd")):
            self.assertEqual(W.wake_one(W.where(), s), ("maybe", "KeyError"))
        with patch.object(W, "call", side_effect=urllib.error.URLError(ConnectionRefusedError(111, "refused"))):
            self.assertEqual(W.wake_one(W.where(), s), ("unsent", "ConnectionRefusedError"))
        with patch.object(W, "call", side_effect=TimeoutError("timed out")):
            self.assertEqual(W.wake_one(W.where(), s), ("maybe", "TimeoutError"))

    def test_nothing_pressed_is_tried_again_after_15_minutes_and_a_maybe_never(self):
        FakeAdapter.answer = (409, {"code": "locked", "error": "another drive"})
        self.assertEqual(W.main(["--apply", "--quiet"]), 2)
        self.assertIn("woke 0 of the 1 due", self.said.getvalue())
        self.now[0] += 300
        W.main(["--apply", "--quiet"])
        self.assertEqual(len(FakeAdapter.posts), 1)               # five minutes on: not yet
        self.now[0] += 660
        self.assertEqual(W.main(["--apply", "--quiet"]), 2)
        self.assertEqual(len(FakeAdapter.posts), 2)               # sixteen minutes on: again
        FakeAdapter.answer = (500, {"code": "not-confirmed", "error": "typed, not seen"})
        self.now[0] += 960
        W.main(["--apply", "--quiet"])
        self.now[0] += 960
        W.main(["--apply", "--quiet"])
        self.assertEqual(len(FakeAdapter.posts), 3)               # it may have gone: never again
        self.assertEqual([x["result"] for x in self.log("local_cut")],
                         ["sending", "unsent", "sending", "unsent", "sending", "maybe"])


if __name__ == "__main__":
    unittest.main()
