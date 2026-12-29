"""The clock: one moment starts one thing, a start that may have gone in is never repeated, a late one is said."""
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent, HERE.parents[2] / "scripts"):
    if p.is_dir():
        sys.path.insert(0, str(p))
import store as kept  # noqa: E402
import wake  # noqa: E402

UTC = dt.timezone.utc


def answer(text="עשיתי", kind="completed", error=None):
    reason = {"kind": kind, **({"error": error} if error else {})}
    return {"events": [{"type": "turn.start"}, {"type": "assistant", "text": text, "seq": 1}, {"type": "turn.end", "reason": reason}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.store = kept.Store(self.dir / "calendar.db")
        self.addCleanup(self.store.db.close)
        self.now = dt.datetime.now(UTC).replace(microsecond=0)
        self.calls, self.said, self.replies = [], [], []
        self.clock = self.make()

    def make(self):
        c = wake.Clock(self.store, self.dir, door=self.door, tell=lambda *a: self.said.append(a), clock=lambda: self.now,
                       spawn=lambda run: run())
        self.addCleanup(setattr, wake, "FOLLOW", wake.FOLLOW)
        wake.FOLLOW = 0.0
        return c

    def door(self, method, path, body=None, timeout=0):
        self.calls.append((method, path, body))
        got = self.replies.pop(0) if self.replies else {"id": "s1"}
        if isinstance(got, Exception):
            raise got
        return got

    def entry(self, minutes=0, who="azaria", **more):
        """An entry whose time is `minutes` from now — in UTC, so no zone moves it."""
        start = (self.now + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M")
        e = self.store.add({"title": "דוח יומי", "start": start, "tz": "UTC", "wake": {"who": who, "brief": "כתבי דוח", **more.pop("wake", {})},
                            **more}, "test")
        return e

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]

    def state(self, e):
        return [w["state"] for w in self.store.wakes(e["id"])]


class Waking(Base):
    def test_it_wakes_at_its_time_once_with_its_brief(self):
        e = self.entry(2)
        self.clock.look()
        self.assertEqual(self.calls, [], "not before its time")
        self.now += dt.timedelta(minutes=2, seconds=20)
        self.replies = [{"id": "s1"}, {"events": [{"type": "turn.start"}]}]
        self.clock.look()
        (_, path, body), = self.posts()
        self.assertEqual((path, body["engine"]), ("/v1/sessions", "azaria"))
        self.assertTrue(body["text"].startswith("כתבי דוח\n"), body["text"][:60])
        self.assertIn(e["id"], body["text"])
        self.assertEqual(self.state(e), ["running"])
        self.replies = [answer("הדוח מוכן")]
        self.clock.look()
        self.clock.look()
        self.assertEqual(len(self.posts()), 1)
        w, = self.store.wakes(e["id"])
        self.assertEqual((w["state"], w["session"], w["said"]), ("done", "s1", "הדוח מוכן"))
        self.assertEqual([(s[1], s[2]) for s in self.said], [("עזריה סיים: דוח יומי", "הדוח מוכן")])

    def test_minutes_before(self):
        e = self.entry(30, wake={"before": 30})
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])

    def test_a_restart_starts_nothing_twice(self):
        e = self.entry(0)
        self.replies = [{"id": "s1"}, {"events": []}]
        self.clock.look()
        again = self.make()
        again.settle()
        self.replies = [{"events": []}]
        again.look()
        self.assertEqual((len(self.posts()), self.state(e)), (1, ["running"]))

    def test_a_restart_in_the_middle_of_a_start_is_said_and_not_repeated(self):
        e = self.entry(0)
        self.store.claim(e, e["start"], self.now.replace(second=0), "starting")   # the process ended between the row and the door's answer
        self.clock.settle()
        self.clock.look()
        self.assertEqual((self.posts(), self.state(e)), ([], ["unknown"]))
        self.assertIn("לא ידוע", self.said[0][1])

    def test_a_start_that_surely_did_not_go_in_is_tried_again(self):
        e = self.entry(0)
        self.replies = [wake.NotSent("refused"), {"id": "s2"}, {"events": []}]
        self.clock.look()
        self.assertEqual((self.state(e), self.said), (["again"], []))
        self.clock.look()
        self.assertEqual(len(self.posts()), 1, "not before its minute")
        self.now += dt.timedelta(seconds=61)
        self.clock.look()
        self.assertEqual((len(self.posts()), self.state(e)), (2, ["running"]))

    def test_it_gives_up_and_says_so(self):
        e = self.entry(0)
        self.replies = [wake.NotSent("refused")] * wake.TRIES
        for _ in range(wake.TRIES + 2):
            self.clock.look()
            self.now += dt.timedelta(minutes=16)
        self.assertEqual((len(self.posts()), self.state(e)), (wake.TRIES, ["failed"]))
        self.assertEqual([(s[1], s[3]) for s in self.said], [("עזריה לא התעורר: דוח יומי", "error")])

    def test_a_start_that_may_have_gone_in_is_never_repeated(self):
        e = self.entry(0)
        self.replies = [wake.Maybe("timed out")]
        for _ in range(4):
            self.clock.look()
            self.now += dt.timedelta(minutes=30)
        self.assertEqual((len(self.posts()), self.state(e)), (1, ["unknown"]))

    def test_late_is_started_and_too_late_is_said(self):
        e = self.entry(0)
        self.now += dt.timedelta(hours=2)
        self.replies = [{"id": "s1"}, {"events": []}]
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])
        e = self.entry(0)
        self.now += dt.timedelta(hours=4)
        self.calls.clear()
        self.replies = [{"events": []}]
        self.clock.look()
        self.assertEqual((self.posts(), self.state(e)), ([], ["missed"]))
        self.assertIn("היומן פספס", self.said[-1][1])

    def test_an_entry_written_into_the_past_wakes_nobody(self):
        e = self.entry(-90)
        self.clock.look()
        self.assertEqual((self.calls, self.state(e)), ([], []))

    def test_moving_an_entry_moves_its_wake(self):
        e = self.entry(1)
        self.store.change(e["id"], {"start": (self.now + dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M")})
        self.now += dt.timedelta(minutes=5)
        self.clock.look()
        self.assertEqual(self.calls, [])
        self.now += dt.timedelta(hours=2)
        self.replies = [{"id": "s1"}, {"events": []}]
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])

    def test_every_day_is_a_wake_of_its_own(self):
        e = self.entry(0, repeat="FREQ=DAILY")
        for _ in range(3):
            self.replies = [{"id": "s1"}, answer()]
            self.clock.look()
            self.now += dt.timedelta(days=1)
        self.assertEqual((len(self.posts()), self.state(e)), (3, ["done"] * 3))


    def test_a_retry_goes_by_the_entry_as_it_is_then(self):
        for change in ({"start": (self.now + dt.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")}, {"wake": None}, None):
            e = self.entry(0)
            self.calls.clear()
            self.replies = [wake.NotSent("refused")]
            self.clock.look()
            self.assertEqual(self.state(e), ["again"])
            self.store.drop(e["id"]) if change is None else self.store.change(e["id"], change)
            self.now += dt.timedelta(seconds=61)
            self.clock.look()
            self.assertEqual((len(self.posts()), self.state(e)), (1, []), change)
        e = self.entry(0)
        self.replies = [wake.NotSent("refused")]
        self.clock.look()
        self.store.change(e["id"], {"wake": {"who": "azaria", "brief": "דוח אחר"}})
        self.now += dt.timedelta(seconds=61)
        self.clock.look()
        self.assertTrue(self.posts()[-1][2]["text"].startswith("דוח אחר"), "its new words")

    def test_the_entrys_model_is_set_before_her_first_message(self):
        e = self.entry(0, wake={"model": "glm/glm-5.4@max"})
        self.replies = [{"id": "s1"}, {}, {}, {"events": []}]
        self.clock.look()
        posts = self.posts()
        self.assertEqual([p[1] for p in posts], ["/v1/sessions", "/v1/sessions/s1/model", "/v1/sessions/s1/messages"])
        self.assertNotIn("text", posts[0][2])
        self.assertEqual(posts[1][2], {"provider": "glm", "model": "glm-5.4", "effort": "max"})
        self.assertIn(e["wake"]["brief"], posts[2][2]["text"])
        self.assertEqual(self.state(e), ["running"])

    def test_until_her_first_message_nothing_went_in(self):
        e = self.entry(0, wake={"model": "glm/glm-5.4"})
        self.replies = [{"id": "s1"}, wake.Maybe("cut")]
        self.clock.look()
        self.assertEqual(self.state(e), ["again"])
        self.now += dt.timedelta(seconds=61)
        self.replies = [{"id": "s2"}, {}, wake.Maybe("cut")]
        self.clock.look()
        self.assertEqual(self.state(e), ["unknown"])

    def test_claude_takes_its_model_with_the_message(self):
        self.entry(0, who="claude", wake={"model": "claude/claude-sonnet-5-5"})
        self.replies = [{"id": "local_1"}, {"events": []}]
        self.clock.look()
        p, = self.posts()
        self.assertEqual((p[2]["model"], "text" in p[2]), ("claude-sonnet-5-5", True))

    def test_a_model_nobody_has_is_refused_when_it_is_written(self):
        self.replies = [{"groups": [{"id": "glm", "name": "GLM", "he": "גלם", "models": [{"id": "glm-5.4", "he": "גלם 5.4", "score": 37}]}]}]
        self.clock.known({"who": "azaria", "model": "glm/glm-5.4@max"})
        with self.assertRaisesRegex(ValueError, "no model"):
            self.clock.known({"who": "azaria", "model": "glm/glm-9"})
        self.assertEqual(self.clock.models("azaria")[0]["models"], [{"id": "glm/glm-5.4", "name": "glm-5.4", "he": "גלם 5.4", "score": 37}])
        for bad in ("glm", "glm/", "a b/c", "glm/x@MAX!"):
            with self.assertRaises(ValueError, msg=bad):
                self.store.add({"title": "x", "start": "2027-02-01T08:00", "wake": {"who": "azaria", "model": bad}}, "t")

    def test_the_providers_sentence_comes_out_of_its_json(self):
        self.assertEqual(wake.plain('400 {"type":"error","error":{"type":"x","message":"Not now."},"request_id":"r"}'), "Not now.")
        self.assertEqual((wake.plain("just words"), wake.plain("odd {brace")), ("just words", "odd {brace"))

    def test_a_restart_before_the_door_was_called_starts_it(self):
        e = self.entry(0)
        self.store.claim(e, e["start"], self.now.replace(second=0))
        again = self.make()
        again.settle()
        self.replies = [{"id": "s1"}, {"events": []}]
        again.look()
        self.assertEqual((len(self.posts()), self.state(e)), (1, ["running"]))

    def test_a_slow_door_holds_up_no_other_wake(self):
        held = []
        self.clock.spawn = held.append                            # the first start is still at the door
        first, second = self.entry(0, title="א"), self.entry(0, title="ב")
        self.clock.look()
        self.assertEqual(len(held), 2)
        self.clock.look()
        self.assertEqual(len(held), 2, "one start each, however often the clock looks")
        self.store.drop(second["id"])
        self.replies = [{"id": "s1"}]
        for run in held:
            run()
        self.assertEqual((len(self.posts()), self.state(first), self.state(second)), (1, ["running"], []), "deleted meanwhile: not started")

    def test_an_older_reading_of_the_row_starts_nothing(self):
        e = self.entry(0)
        wid = self.store.claim(e, e["start"], self.now.replace(second=0))
        w = self.store.wake_row(wid)
        self.clock.begin(w)
        self.clock.begin(w)
        self.assertEqual(len(self.posts()), 1)

    def test_whatever_breaks_in_the_middle_is_said(self):
        e = self.entry(0)
        self.replies = [ConnectionResetError("reset while the answer was read")]
        self.clock.look()
        self.clock.look()
        self.assertEqual((len(self.posts()), self.state(e)), (1, ["unknown"]))

    def test_one_entry_that_cannot_be_placed_stops_no_other(self):
        for bad in ("0226-12-25T10:00", "9999-12-31T10:00", "226-01-01T10:00"):
            with self.assertRaises(ValueError, msg=bad):
                self.store.add({"title": "x", "start": bad}, "t")
        broken, e = self.entry(0), self.entry(0)
        self.store.db.execute("UPDATE events SET start='226-12-25T10:00' WHERE id=?", (broken["id"],))
        self.replies = [{"id": "s1"}, {"events": []}]
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])
        self.assertIn(broken["id"], self.clock.trouble)
        self.assertIn(e["id"], [x["id"] for x in self.store.span(self.now - dt.timedelta(hours=2), self.now + dt.timedelta(hours=2))])

    def test_the_same_hour_in_another_zone_is_another_moment(self):
        e = self.entry(0)
        self.replies = [{"id": "s1"}, answer()]
        self.clock.look()
        self.store.change(e["id"], {"tz": "Etc/GMT+3"})            # three hours later by the world's clock
        self.now += dt.timedelta(hours=3, minutes=1)
        self.replies = [{"id": "s2"}, answer()]
        self.clock.look()
        self.assertEqual((len(self.posts()), self.state(e)), (2, ["done", "done"]))


class Store(Base):
    def test_a_cancelled_day_stays_cancelled_when_the_series_moves(self):
        e = self.store.add({"title": "x", "start": "2027-02-01T08:00", "repeat": "FREQ=DAILY"}, "t")
        self.store.drop(e["id"], "2027-02-03T08:00")
        self.assertEqual(self.store.change(e["id"], {"start": "2027-02-01T08:05"})["skips"], ["2027-02-03T08:05"])
        self.assertEqual(self.store.change(e["id"], {"start": "2027-02-01", "end": "2027-02-01", "all_day": True})["skips"], ["2027-02-03"])

    def test_one_time_is_named_by_its_day_or_refused(self):
        e = self.store.add({"title": "x", "start": "2027-02-01T08:00", "repeat": "FREQ=WEEKLY"}, "t")
        self.assertEqual(self.store.drop(e["id"], "2027-02-08")["skips"], ["2027-02-08T08:00"])
        for bad in ("2027-02-09", "2027-02-15T09:00", "soon", "x"):
            with self.assertRaises(ValueError, msg=bad):
                self.store.drop(e["id"], bad)
        once = self.store.add({"title": "x", "start": "2027-02-01T08:00"}, "t")
        with self.assertRaises(ValueError):
            self.store.drop(once["id"], "2027-02-01")
        self.assertEqual(self.store.event(once["id"])["title"], "x", "still there")

    def test_a_rule_is_kept_one_way(self):
        e = self.store.add({"title": "x", "start": "2027-02-01T08:00", "repeat": "RRULE:FREQ=WEEKLY;UNTIL=20270301T000000Z;BYDAY=TH,SU;INTERVAL=1"}, "t")
        self.assertEqual(e["repeat"], "FREQ=WEEKLY;BYDAY=SU,TH;UNTIL=2027-03-01")

    def test_changes_at_once_are_all_kept(self):
        import threading
        e = self.store.add({"title": "x", "start": "2027-02-01T08:00", "repeat": "FREQ=DAILY"}, "t")
        jobs = [threading.Thread(target=self.store.drop, args=(e["id"], f"2027-02-{d:02d}")) for d in range(2, 14)]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
        self.assertEqual(len(self.store.event(e["id"])["skips"]), 12)

    def test_the_next_wake_is_said(self):
        e = self.entry(30, wake={"before": 60})
        self.assertEqual(self.store.next_wake(e, self.now), "", "half an hour too late for an hour before")
        e = self.entry(90, wake={"before": 60})
        self.assertEqual(self.store.next_wake(e, self.now)[:16], (self.now + dt.timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M"))


class After(Base):
    def test_a_session_that_died_in_the_middle_is_said_in_minutes(self):
        e = self.entry(0, who="claude")
        reading = [{"events": [{"type": "turn.start"}, {"type": "assistant", "text": "מתחיל", "seq": 1}]}, {"running": False}]
        self.replies = [{"id": "local_1"}] + reading * wake.STILL
        for n in range(wake.STILL):
            self.assertEqual(self.state(e), ["running"] if n else [])
            self.clock.look()
        w, = self.store.wakes(e["id"])
        self.assertEqual((w["state"], w["said"]), ("failed", "מתחיל"))
        self.assertEqual(self.said[-1][2], "השיחה נעצרה באמצע.")

    def test_a_refusal_ends_it_and_goes_to_no_other_model(self):
        e = self.entry(0)
        self.replies = [{"id": "s1"}, answer("", "error", {"message": "blocked under the provider's terms"})]
        self.clock.look()
        self.clock.look()
        self.assertEqual((len(self.posts()), self.state(e)), (1, ["failed"]))
        self.assertIn("הספק של המודל סירב לבקשה", self.said[-1][2])
        self.assertIn("blocked", self.store.wakes(e["id"])[0]["said"], "the provider's words stay on the entry")

    def test_the_answer_is_the_last_words_not_a_line_between_tools(self):
        ev = [{"type": "turn.start"}, {"type": "assistant", "text": "בודק", "seq": 1}, {"type": "tool.call", "seq": 1},
              {"type": "assistant", "text": "הכול תקין", "seq": 2}, {"type": "turn.end", "reason": {"kind": "completed"}}]
        self.assertEqual(wake.end_of(ev), ("answer", "הכול תקין"))
        self.assertEqual(wake.end_of(ev[:3]), ("", ""))
        self.assertEqual(wake.end_of(ev + [{"type": "turn.start"}]), ("", ""), "another turn runs")
        self.assertEqual(wake.end_of([{"type": "turn.start"}, {"type": "turn.end", "reason": {"kind": "interrupted"}}]), ("cut", ""))

    def test_a_queued_claude_start_is_followed_to_its_session(self):
        e = self.entry(0, who="claude")
        self.replies = [{"id": "pending-1"}, {"id": "pending-1", "starting": True}]
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])
        self.replies = [{"id": "local_9"}, answer("בוצע")]
        self.clock.look()
        w, = self.store.wakes(e["id"])
        self.assertEqual((w["state"], w["session"]), ("done", "local_9"))
        self.assertIn("עזריה סיים", self.said[-1][1])

    def test_a_queued_start_that_ended(self):
        for maybe, want in ((True, "unknown"), (False, "failed")):
            e = self.entry(0, who="claude")
            self.replies = [{"id": "pending-1"}, {"id": "pending-1", "failed": "account-refused", "maybe": maybe}]
            self.clock.look()
            self.assertEqual(self.state(e), [want])

    def test_an_unread_session_waits(self):
        e = self.entry(0)
        self.replies = [{"id": "s1"}, wake.Maybe("timed out")]
        self.clock.look()
        self.assertEqual(self.state(e), ["running"])
        self.now += dt.timedelta(hours=13)
        self.replies = [{"events": [{"type": "turn.start"}]}]
        self.clock.look()
        self.assertEqual(self.state(e), ["unknown"])


class Kinds(Base):
    def test_run_asks_the_offices_run_clock(self):
        import shabbat
        e = self.entry(0, who="run")
        self.clock.look()
        self.assertEqual((self.calls, self.state(e)), ([], ["done"]))
        text = (self.dir / "shabbat-start").read_text(encoding="utf-8")
        self.assertEqual(text.split()[0], "24")
        self.assertTrue(hasattr(shabbat, "REQUESTS") or "shabbat-start" in Path(shabbat.__file__).read_text(encoding="utf-8"))

    def test_remind_is_one_notice(self):
        self.entry(0, who="remind")
        self.clock.look()
        self.clock.look()
        self.assertEqual([(s[1], s[2], s[3]) for s in self.said], [("דוח יומי", "כתבי דוח", "info")])

    def test_now_is_beside_its_own_times(self):
        e = self.entry(60)
        self.assertEqual(self.clock.wake_now(e["id"])["state"], "running")
        self.assertEqual(len(self.posts()), 1)
        with self.assertRaisesRegex(ValueError, "at work already"):
            self.clock.wake_now(e["id"])
        self.replies = [answer()]
        self.clock.look()
        self.now += dt.timedelta(minutes=61)
        self.replies = [{"id": "s2"}]
        self.clock.look()
        self.assertEqual(len(self.posts()), 2)
        with self.assertRaises(ValueError):
            self.clock.wake_now(self.store.add({"title": "x", "start": "2026-12-25T10:00"}, "t")["id"])


if __name__ == "__main__":
    unittest.main()
