#!/usr/bin/env python3
"""reports.py — the scheduled reports' clock and outbox (azg-502…504, DGO-2504)."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import reports      # noqa: E402

UTC = datetime.timezone.utc
IL = datetime.timezone(datetime.timedelta(hours=2), "IST")      # a fixed zone: the tests never need tzdata


def at(day, hm, zone=UTC):
    y, m, d = (int(x) for x in day.split("-"))
    h, mi = (int(x) for x in hm.split(":"))
    return datetime.datetime(y, m, d, h, mi, tzinfo=zone).timestamp()


class DueTests(unittest.TestCase):
    R = [{"id": "door-daily", "on": True, "at": "08:00"}, {"id": "desk", "on": True, "at": "18:00"},
         {"id": "herd", "on": False, "at": "07:00"}]

    def test_a_report_is_due_once_its_hour_came_today_and_only_until_it_went_out(self):
        self.assertEqual(reports.due(self.R, at("2026-11-25", "07:59"), UTC, {}), [])
        self.assertEqual(reports.due(self.R, at("2026-11-25", "08:00"), UTC, {}), ["door-daily"])
        self.assertEqual(reports.due(self.R, at("2026-11-25", "19:00"), UTC, {}), ["door-daily", "desk"])
        sent = {"door-daily": {"day": "2026-11-25", "result": reports.SENT}}
        self.assertEqual(reports.due(self.R, at("2026-11-25", "19:00"), UTC, sent), ["desk"])
        self.assertEqual(reports.due(self.R, at("2026-11-26", "08:01"), UTC, sent), ["door-daily"], "a new day")

    def test_the_hour_is_the_offices_clock_not_the_machines(self):
        # 06:30 UTC is 08:30 in a +2 office: due there, not in a UTC one
        self.assertEqual(reports.due(self.R, at("2026-11-25", "06:30"), IL, {}), ["door-daily"])
        self.assertEqual(reports.due(self.R, at("2026-11-25", "06:30"), UTC, {}), [])
        # 23:30 UTC on the 25th is already the 26th in the +2 office: a new day there
        sent = {"door-daily": {"day": "2026-11-25", "result": reports.SENT},
                "desk": {"day": "2026-11-25", "result": reports.SENT}}
        self.assertEqual(reports.due(self.R, at("2026-11-25", "23:30"), IL, sent), [])  # 01:30 on the 26th: too early
        self.assertEqual(reports.due(self.R, at("2026-11-26", "06:00"), IL, sent), ["door-daily"])

    def test_a_clock_stepped_back_never_sends_a_day_again(self):
        sent = {"door-daily": {"day": "2026-11-26", "result": reports.SENT},
                "desk": {"day": "2026-11-26", "result": "נכשל: x", "tries": 1, "t": 0}}
        self.assertEqual(reports.due(self.R, at("2026-11-25", "23:00"), UTC, sent), [])

    def test_a_day_written_by_a_clock_that_ran_ahead_never_holds_a_report(self):
        sent = {"door-daily": {"day": "2026-12-30", "result": reports.SENT}}
        self.assertEqual(reports.due(self.R[:1], at("2026-11-25", "09:00"), UTC, sent), ["door-daily"])

    def test_off_or_hourless_reports_never_go(self):
        rs = [{"id": "a", "on": False, "at": "00:00"}, {"id": "b", "on": True}, {"id": "c", "on": True, "at": 8}]
        self.assertEqual(reports.due(rs, at("2026-11-25", "23:00"), UTC, {}), [])


class EveryTests(unittest.TestCase):
    """DGO-3298 (the owner, msg 4628): «the search report once in two weeks, not every day» — `every` days."""
    R = [{"id": "search", "on": True, "at": "07:00", "every": 14}, {"id": "desk", "on": True, "at": "07:00"}]

    def test_a_report_every_14_days_waits_14_days_from_the_day_it_went_out(self):
        sent = {"search": {"day": "2026-11-25", "result": reports.SENT, "went": "2026-11-25"},
                "desk": {"day": "2026-11-25", "result": reports.SENT, "went": "2026-11-25"}}
        self.assertEqual(reports.due(self.R, at("2026-11-26", "08:00"), UTC, sent), ["desk"], "the daily one goes")
        self.assertEqual(reports.due(self.R[:1], at("2026-12-08", "23:59"), UTC, sent), [], "13 days: not yet")
        self.assertEqual(reports.due(self.R[:1], at("2026-12-09", "06:59"), UTC, sent), [], "the 14th day, before its hour")
        self.assertEqual(reports.due(self.R[:1], at("2026-12-09", "07:00"), UTC, sent), ["search"])

    def test_a_try_that_failed_never_moves_the_day_it_went_out(self):
        # due on 09.12, failed all day: the 10th still counts from 25.11, so it is tried again as a daily one is
        sent = {"search": {"day": "2026-12-09", "result": "נכשל: x", "tries": reports.TRIES, "t": 0,
                           "went": "2026-11-25"}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-10", "07:00"), UTC, sent), ["search"])
        sent["search"]["tries"] = 1
        self.assertEqual(reports.due(self.R[:1], at("2026-12-09", "09:00"), UTC, sent), ["search"],
                         "and again the same day, RETRY_S apart")
        waited = {"search": {"day": "2026-12-09", "result": "לא נשלח: x", "went": "2026-11-25"}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-10", "07:00"), UTC, waited), ["search"])

    def test_a_state_from_before_went_was_kept_counts_its_last_sent_day(self):
        sent = {"search": {"day": "2026-12-01", "result": reports.SENT}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-10", "08:00"), UTC, sent), [])
        self.assertEqual(reports.due(self.R[:1], at("2026-12-15", "08:00"), UTC, sent), ["search"])
        maybe = {"search": {"day": "2026-12-01", "result": reports.MAYBE + ": timeout"}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-10", "08:00"), UTC, maybe), [], "it may be in the group")
        failed = {"search": {"day": "2026-12-01", "result": "נכשל: x", "tries": reports.TRIES}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-02", "08:00"), UTC, failed), ["search"],
                         "never went out: nothing to count from")

    def test_never_sent_goes_at_once_and_a_day_run_ahead_holds_nothing(self):
        self.assertEqual(reports.due(self.R[:1], at("2026-12-13", "08:00"), UTC, {}), ["search"])
        ahead = {"search": {"day": "2026-12-30", "result": reports.SENT, "went": "2026-12-30"}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-13", "08:00"), UTC, ahead), ["search"])
        bad = {"search": {"day": "2026-12-12", "result": "נכשל: x", "tries": reports.TRIES, "went": "yesterday"}}
        self.assertEqual(reports.due(self.R[:1], at("2026-12-13", "08:00"), UTC, bad), ["search"])

    def test_an_every_that_is_not_a_whole_number_above_one_is_every_day(self):
        sent = {"search": {"day": "2026-12-12", "result": reports.SENT, "went": "2026-12-12"}}
        for every in (1, 0, -3, True, "14", 2.5, None):
            r = [{"id": "search", "on": True, "at": "07:00", "every": every}]
            self.assertEqual(reports.due(r, at("2026-12-13", "08:00"), UTC, sent), ["search"], repr(every))

    def test_the_zone_is_the_offices_choice_then_the_machines_then_utc(self):
        self.assertEqual(reports.office_zone({})[1], "UTC")
        self.assertEqual(reports.office_zone({"TZ": "No/Such_Zone"})[1], "UTC", "a zone this machine does not know")
        if reports.ZoneInfo is not None:
            try:
                reports.ZoneInfo("Asia/Jerusalem")
            except Exception:  # noqa: BLE001 — no tzdata on this machine (Windows without the package)
                self.skipTest("no time-zone data here")
            self.assertEqual(reports.office_zone({"TZ": "Asia/Jerusalem"})[1], "Asia/Jerusalem")
            self.assertEqual(reports.office_zone({"AZARIA_GROUP_TZ": "Europe/London", "TZ": "Asia/Jerusalem"})[1],
                             "Europe/London", "the office's own choice wins")


class SourceTests(unittest.TestCase):
    def test_the_desk_report_lists_what_is_open_in_this_group_oldest_first(self):
        t = at("2026-11-25", "18:00")
        G = "-1001"
        recs = [{"chat_id": -1001, "state": "received", "at": "2026-11-25T15:00:00Z", "sender": "ED",
                 "text": "לבדוק את הדלת"},
                {"chat_id": G, "state": "done", "at": "2026-11-20T10:00:00Z", "sender": "ED", "text": "סגור"},
                {"chat_id": G, "state": "working", "at": "2026-11-22T18:00:00Z", "sender": "משה", "text": "הדוח",
                 "answers": [1]},
                {"chat_id": "-1009", "state": "received", "at": "2026-11-25T10:00:00Z", "sender": "זר",
                 "text": "של קבוצה אחרת"}]
        out = reports.desk_report(recs, t, chat_id=G)
        lines = out.split("\n")
        self.assertTrue(all(ln.startswith(reports.RLM) for ln in lines), "a Latin name first never turns a line")
        self.assertIn("2 בקשות פתוחות", lines[0])
        self.assertIn("משה", lines[1], "the oldest first")
        self.assertIn("לפני 3 ימים", lines[1])
        self.assertNotIn("לא נענתה", lines[1], "it was answered")
        self.assertIn("לפני 3 שעות, לא נענתה", lines[2])
        self.assertNotIn("סגור", out)
        self.assertNotIn("קבוצה אחרת", out, "the desk is the office's: another group's people never reach this one")
        self.assertNotIn("זר", out)
        self.assertEqual(reports.desk_report([], t, chat_id=G), reports.RLM + "📋 השולחן: אין בקשות פתוחות.")
        one = reports.desk_report(recs[:1] + [dict(recs[0], at="")], t, chat_id=G).split("\n")
        self.assertIn("2 בקשות", one[0])
        self.assertEqual(one[2].count("—"), 1, "a record without its time says no age — never «20,000 days»")
        self.assertIn("בקשה פתוחה אחת", reports.desk_report(recs[:1], t, chat_id=G))

    STANDS = {"at": 1, "days": 3.0, "started": 354, "standing": 225, "moved": 53, "done": 58, "owner": 4, "oldest": [
        {"ref": "DGO-%d" % n, "name": "שם\n  ארוך " + "מ" * 90, "days": d} for n, d in ((1, 67), (2, 1), (3, 49), (4, 9))]}

    def test_the_work_round_says_what_moved_what_stands_and_whether_the_pile_falls(self):
        with tempfile.TemporaryDirectory() as d:
            path, t = os.path.join(d, "relay", "work.json"), at("2026-12-30", "09:00")
            ask = []
            rows = [{"running": True}, {"state": "running"}, {"state": "idle"}, {"running": True, "blank": True}]
            say = lambda doc, now: reports.work_report(path, lambda url: ask.append(url) or doc, lambda: rows, now)     # noqa: E731
            lines = say(self.STANDS, t).split("\n")
            self.assertEqual(ask, ["http://project-pln:3006/timeline/standing"])
            self.assertTrue(all(ln.startswith(reports.RLM) for ln in lines), "a key first never turns a line")
            self.assertEqual([ln[1:] for ln in lines[:4]], ["🧭 סבב העבודה: 354 משימות בתהליך", "✅ ביממה האחרונה: 58 הסתיימו, 53 זזו",
                                                             "⏸️ עומדות יותר מ־3 ימים: 225", "הדחופות שבהן:"], "the first round has none before it")
            self.assertEqual(len(lines), 8, "three are named, never the whole pile")
            self.assertIn("DGO-1, 67 ימים: שם ארוך ממ", lines[4])
            self.assertTrue(lines[4].endswith("…") and len(lines[4]) < 100, lines[4])
            self.assertIn("DGO-2, יום: ", lines[5])
            self.assertEqual(lines[7][1:], "🤖 שיחות שעובדות עכשיו: 2")
            self.assertNotIn("הקודמת", say(self.STANDS, t + 60), "a second round of the same day is not compared with itself")
            self.assertIn("יותר מ־3 ימים: 200 (במדידה הקודמת: 225)", say(dict(self.STANDS, standing=200), t + 86400))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual([(r["day"], r["standing"]) for r in json.load(fh)["rounds"]], [("2026-12-30", 225), ("2026-12-31", 200)])
            none = say(dict(self.STANDS, standing=0, oldest=[], done=1, moved=1), t + 2 * 86400)
            self.assertIn("אף משימה לא עומדת יותר מ־3 ימים", none)
            self.assertIn("אחת הסתיימה, אחת זזה", none)

    def test_a_work_round_without_its_figures_waits_and_one_without_the_agents_goes_out(self):
        def down(*_a):
            raise OSError("down")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "work.json")
            for fetch in (down, lambda url: {"error": "OperationalError"}, lambda url: None):
                with self.assertRaisesRegex(reports.Waits, "מערכת הפרויקטים לא ענתה"):
                    reports.work_report(path, fetch)
            self.assertFalse(os.path.exists(path), "a round that was not made is not a round before the next")
            for agents in (None, down, lambda: None):
                self.assertNotIn("🤖", reports.work_report(path, lambda url: self.STANDS, agents, at("2026-12-30", "09:00")))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[]")
            self.assertIn("225", reports.work_report(path, lambda url: self.STANDS))
            with mock.patch.object(reports, "_get", return_value=self.STANDS) as get:
                reports.work_report(path)
            self.assertGreater(get.call_args[0][1], 120, "a busy machine's answer is waited for: 24 s was measured, and _get's own is 20")
            tests_offline.speak(self, "en")
            out = reports.work_report(path, lambda url: self.STANDS)
            self.assertIn(reports.LRM + "✅ In the last day: 58 finished, 53 moved", out)
            self.assertNotRegex(out.replace("שם", "").replace("ארוך", "").replace("מ", ""), "[א-ת]")

    def test_ages_read_as_hebrew_says_them(self):
        h = 3600
        self.assertEqual([reports.age_he(s) for s in (60, h, 2 * h, 5 * h, 50 * h, 80 * h)],
                         ["פחות משעה", "לפני שעה", "לפני שעתיים", "לפני 5 שעות", "לפני יומיים", "לפני 3 ימים"])

    def test_an_english_dgo_reads_its_reports_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's is English. The state
        # words the screen compares («נשלח», «אולי נשלח») stay as they are, and a «maybe» still starts with one
        tests_offline.speak(self, "en")
        t = at("2026-11-25", "21:00")
        recs = [{"chat_id": "-1001", "state": "received", "at": "2026-11-25T18:00:00Z", "sender": "ED", "text": "the report"}]
        self.assertEqual(reports.desk_report(recs, t, chat_id="-1001"),
                         reports.LRM + "📋 The desk: one open request\n" + reports.LRM +
                         "· ED — «the report» — 3 hours ago, unanswered")
        self.assertEqual(reports.desk_report([], t, chat_id="-1001"), reports.LRM + "📋 The desk: no open requests.")
        with self.assertRaisesRegex(reports.Waits, "^the computers app did not answer$"):
            reports.herd_report(lambda url: (_ for _ in ()).throw(OSError("down")))
        d = tempfile.mkdtemp()
        settings = {"reports": [{"id": "board-news", "on": True, "at": "00:00"},
                                {"id": "door-daily", "on": True, "at": "00:00"}]}

        def lost():
            raise reports.MaybeSent("timed out")
        rep = reports.Reports(lambda: settings, {"door-daily": lost}, lambda text: None,
                              os.path.join(d, "relay", "reports.json"), clock=lambda: t, zone=(UTC, "UTC"),
                              log=lambda m: None, quiet=lambda x: False)
        self.assertEqual(rep.tick(), "board-news: not sent: waiting for the board news (azg-503)")
        rep.last_post = 0
        self.assertEqual(rep.tick(), "door-daily: אולי נשלח: timed out — not sent again today, so it is not posted twice")

    def test_the_door_report_is_securitys_counted_account(self):
        asked = []

        def fetch(url):
            asked.append(url)
            return {"title": "החשבון של הדלת 25.11", "body": "3 ניסיונות, 0 כניסות"}
        self.assertEqual(reports.door_report(fetch), reports.RLM + "🛡️ החשבון של הדלת 25.11\n3 ניסיונות, 0 כניסות")
        self.assertIn("counted=1", asked[-1], "the version that leaves the office — nothing names a person")

    def test_the_herd_report_has_every_computer_and_says_which_did_not_answer(self):
        now = at("2026-11-25", "09:30")
        herd = {"office": "hp-laptop", "computers": [
            {"where": "local", "office": "hp-laptop", "label": "המחשב הזה", "local": True, "gives": {"machine": True}},
            {"where": "macbook", "office": "macbook", "label": "macbook", "gives": {"machine": True}},
            {"where": "vps1", "office": "vps1", "label": "vps1", "gives": {"machine": True}},
            {"where": "dell", "office": "dell", "label": "dell", "gives": {"machine": False}}]}
        asked = []

        def fetch(url):
            asked.append(url)
            if url.endswith("/api/herd"):
                return herd
            if "/hosts/local/" in url:
                return {"history": [{"t": now - 60, "cpu": 12.4, "mem": 61.0, "disk": 41.2}]}
            if "/hosts/vps1/" in url:
                return {"history": [{"t": now - 3600, "cpu": 5, "mem": 93.5, "disk": 70}]}
            raise OSError("the link is down")
        lines = reports.herd_report(fetch, now).split("\n")
        self.assertIn("4 מחשבים", lines[0])
        self.assertIn("המחשב הזה (hp-laptop) — מעבד 12% · זיכרון 61% · דיסק 41%", lines[1])
        self.assertIn("macbook — לא ענה", lines[2], "one computer that does not answer is one line")
        self.assertIn("⚠️ vps1", lines[3], "a figure at 90% or above is marked")
        self.assertIn("(לא עדכני)", lines[3], "a last minute an hour old says so")
        self.assertIn("dell — בלי שירות המכונה", lines[4])
        self.assertFalse(any("/hosts/dell/" in u for u in asked), "never asked of a computer that does not give it")
        self.assertTrue(all(ln.startswith(reports.RLM) for ln in lines))
        # how critical each one is (the owner's msg 7401, DGO-4045): the MacBook that is off is not in the report, nor
        # in its count; it is when it answers; and a base that does not answer is marked
        herd["computers"][1]["tier"], herd["computers"][2]["tier"] = "other", "extra"
        lines = reports.herd_report(fetch, now).split("\n")
        self.assertIn("3 מחשבים", lines[0])
        self.assertNotIn("macbook", "\n".join(lines))
        herd["computers"][1]["gives"] = {"machine": False}        # as the real one: this DGO reads no machine of it
        self.assertNotIn("macbook", reports.herd_report(fetch, now))
        herd["computers"][1]["gives"] = {"machine": True}
        herd["computers"][1]["tier"] = "base"
        self.assertIn("🔴 macbook — לא ענה", reports.herd_report(fetch, now))
        herd["computers"][2]["tier"] = "other"
        self.assertIn("vps1", reports.herd_report(fetch, now), "one that is mostly off is in the report while it answers")
        with self.assertRaises(reports.Waits):
            reports.herd_report(lambda url: (_ for _ in ()).throw(OSError("down")), now)
        with self.assertRaises(reports.Waits):
            reports.herd_report(lambda url: {"computers": []}, now)

    def test_where_security_already_sends_it_to_this_group_it_waits(self):
        def fetch(url):
            if url.endswith("/api/telegram"):
                return {"ready": True, "group": {"title": "דוגמה פיתוח"}}
            return {"title": "t", "body": "b"}
        with self.assertRaises(reports.Waits):
            reports.door_report(fetch, group_title="דוגמה פיתוח")
        self.assertTrue(reports.door_report(fetch, group_title="קבוצה אחרת").endswith("b"), "another group: it goes")
        with self.assertRaises(reports.Waits, msg="this office knows its group by id only: it may be the same one"):
            reports.door_report(fetch, group_title="")

        def pinned(url):        # security's group pinned by id: no title on its side
            return {"ready": True, "group": {"title": ""}} if url.endswith("/api/telegram") else {"title": "t", "body": "b"}
        with self.assertRaises(reports.Waits):
            reports.door_report(pinned, group_title="Bina Solutions Main")

        def no_bot(url):
            return {"ready": False, "group": None} if url.endswith("/api/telegram") else {"title": "t", "body": "b"}
        self.assertTrue(reports.door_report(no_bot, group_title="").endswith("b"), "no bot of security's: it goes")

    def test_no_security_app_is_a_wait_not_an_error_in_the_group(self):
        def down(url):
            raise OSError("connection refused")
        with self.assertRaises(reports.Waits):
            reports.door_report(down)
        with self.assertRaises(reports.Waits):
            reports.door_report(lambda url: {})


class TickTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "relay", "reports.json")
        self.posts, self.now = [], [at("2026-11-25", "18:30")]
        self.settings = {"reports": [{"id": "door-daily", "on": True, "at": "08:00"},
                                     {"id": "desk", "on": True, "at": "18:00"},
                                     {"id": "board-news", "on": True, "at": "09:30"}]}

    def make(self, produce):
        return reports.Reports(lambda: self.settings, produce, self.posts.append, self.path,
                               clock=lambda: self.now[0], zone=(UTC, "UTC"), log=lambda m: None)

    def test_one_report_a_tick_paced_and_each_once_a_day(self):
        rep = self.make({"door-daily": lambda: "🛡️ door", "desk": lambda: "📋 desk"})
        self.assertEqual(rep.tick(), "door-daily: נשלח")
        self.assertEqual(rep.tick(), "", "one a minute at most (the outbox's pace)")
        self.now[0] += 61
        self.assertEqual(rep.tick(), "desk: נשלח")
        self.now[0] += 61
        self.assertEqual(rep.tick(), "board-news: לא נשלח: מחכה לחדשות הלוח (azg-503)", "said on the screen, never posted")
        self.now[0] += 61
        self.assertEqual(rep.tick(), "", "nothing more today")
        self.assertEqual(self.posts, ["🛡️ door", "📋 desk"])
        again = self.make({"door-daily": lambda: "x", "desk": lambda: "y"})
        self.assertEqual(again.tick(), "", "a restart reads what went out today: nothing twice")
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["desk"]["result"], "נשלח")

    def test_a_source_that_breaks_is_one_line_a_day_and_the_next_report_still_goes(self):
        def broken():
            raise RuntimeError("boom")
        rep = self.make({"door-daily": broken, "desk": lambda: "📋 desk"})
        self.assertEqual(rep.tick(), "door-daily: נכשל: boom")
        self.assertEqual(rep.tick(), "desk: נשלח", "a failure posted nothing: no wait before the next")
        self.now[0] += 61
        rep.tick()                                   # board-news: waits
        self.now[0] += 60
        self.assertEqual(rep.tick(), "", "never again every tick")
        tried = 1
        for _ in range(10):
            self.now[0] += reports.RETRY_S
            got = rep.tick()
            if got.startswith("door-daily"):
                tried += 1
                self.assertEqual(got, "door-daily: נכשל: boom")
            elif got.startswith("board-news"):
                continue
            elif got:
                self.fail(got)
        self.assertEqual(tried, reports.TRIES, "tried again the same day, RETRY_S apart, TRIES in all")
        self.assertEqual(self.posts, ["📋 desk"], "nothing posted twice, nothing for the broken one")

    def test_the_day_it_went_out_outlives_the_tries_after_it(self):
        self.settings = {"reports": [{"id": "search", "on": True, "at": "07:00", "every": 14}]}
        works = [True]

        def search():
            if not works[0]:
                raise RuntimeError("boom")
            return "🔎"
        rep = self.make({"search": search})
        self.assertEqual(rep.tick(), "search: נשלח")
        self.assertEqual(rep.sent["search"]["went"], "2026-11-25")
        self.now[0] = at("2026-11-26", "08:00")
        self.assertEqual(rep.tick(), "", "the next day: 13 days to wait")
        self.now[0], works[0] = at("2026-12-09", "07:01"), False
        self.assertEqual(rep.tick(), "search: נכשל: boom")
        self.assertEqual(rep.sent["search"]["went"], "2026-11-25", "a failure never moves it")
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["search"]["went"], "2026-11-25", "kept on disk too: a restart counts on")
        self.now[0], works[0] = at("2026-12-10", "07:01"), True
        self.assertEqual(self.make({"search": search}).tick(), "search: נשלח", "tried again the next day")
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["search"]["went"], "2026-12-10")

    def test_a_post_whose_answer_was_lost_is_never_sent_again_that_day(self):
        def lost(url, body):
            raise reports.MaybeSent("Telegram did not answer (TimeoutError)")
        rep = self.make({"door-daily": lambda: "🛡️", "desk": lambda: "📋"})
        rep.post = reports.telegram_post(lambda: "t", lambda: "-1001", send=lost)
        self.assertTrue(rep.tick().startswith("door-daily: " + reports.MAYBE))
        for _ in range(8):
            self.now[0] += reports.RETRY_S
            self.assertFalse(rep.tick().startswith("door-daily"), "it may be in the group already: never twice")

    def test_a_refusal_is_tried_again_but_a_timeout_is_not(self):
        import urllib.error

        class Boom:
            def __init__(self, exc):
                self.exc = exc

            def __call__(self, *a, **k):
                raise self.exc
        import ssl
        saved = reports.urllib.request.urlopen
        try:
            # urllib wraps in URLError only what broke while the request was SENT: it never reached Telegram
            for reason in (TimeoutError("connect timed out"), ConnectionRefusedError("refused"), OSError("no name")):
                reports.urllib.request.urlopen = Boom(urllib.error.URLError(reason))
                with self.assertRaises(RuntimeError) as cm:
                    reports._send("https://x/botT/sendMessage", b"{}")
                self.assertNotIsInstance(cm.exception, reports.MaybeSent, "never reached: tried again later")
            # what breaks while the ANSWER is read comes raw: it may be in the group already
            for exc in (TimeoutError("read timed out"), ConnectionResetError("reset"), ssl.SSLEOFError("eof")):
                reports.urllib.request.urlopen = Boom(exc)
                with self.assertRaises(reports.MaybeSent):
                    reports._send("https://x/botT/sendMessage", b"{}")
        finally:
            reports.urllib.request.urlopen = saved

    def test_a_mark_the_disk_refused_loses_nothing(self):
        rep = self.make({"door-daily": lambda: "🛡️", "desk": lambda: "📋"})
        real = rep._save

        def full():
            raise OSError(28, "No space left on device")
        rep._save = full
        self.assertTrue(rep.tick().startswith("door-daily: נכשל: הרישום לא נשמר"))
        self.assertEqual(self.posts, [], "nothing made without its mark")
        rep._save = real
        self.now[0] += reports.RETRY_S
        self.assertEqual(rep.tick(), "door-daily: נשלח", "the day was not lost: tried again")

    def test_a_clock_stepped_back_never_holds_the_outbox(self):
        rep = self.make({"door-daily": lambda: "🛡️", "desk": lambda: "📋"})
        rep.last_post = self.now[0] + 3600              # a post «in the future»: the clock went back an hour
        self.assertEqual(rep.tick(), "door-daily: נשלח")

    def test_a_report_caught_in_the_middle_is_never_made_again(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump({"door-daily": {"day": "2026-11-25", "result": "בהכנה", "tries": 1, "t": 0}}, fh)
        rep = self.make({"door-daily": lambda: "🛡️", "desk": lambda: "📋"})
        self.now[0] += 3 * reports.RETRY_S
        self.assertEqual(rep.tick(), "desk: נשלח", "it may have gone out before the crash: never twice")

    def test_the_poster_says_telegrams_words_and_never_the_token(self):
        def refused(url, body):
            raise RuntimeError("Telegram: chat not found at %s" % url)
        post = reports.telegram_post(lambda: "123:SECRET", lambda: "-1001", send=refused)
        with self.assertRaises(RuntimeError) as cm:
            post("hi")
        self.assertNotIn("SECRET", str(cm.exception))
        self.assertIn("chat not found", str(cm.exception))
        with self.assertRaises(reports.Waits):
            reports.telegram_post(lambda: "t", lambda: "")("hi")
        with self.assertRaises(reports.Waits):
            reports.telegram_post(lambda: "", lambda: "-1001")("hi")
        sent = []
        reports.telegram_post(lambda: "t", lambda: -1001, send=lambda url, body: sent.append(json.loads(body)))("שלום")
        self.assertEqual((sent[0]["chat_id"], sent[0]["text"]), ("-1001", "שלום"))

    def test_the_report_telegram_made_goes_on_the_groups_stream_once(self):
        # a bot never hears itself: the door report of 12-13 07:30Z was missing from the feed between 4626 and 4628
        made = {"message_id": 4627, "chat": {"id": -1001}, "text": "שלום"}
        echoed, said = [], []
        ok = lambda url, body: {"ok": True, "result": made}      # noqa: E731
        reports.telegram_post(lambda: "t", lambda: "-1001", send=ok, echo=echoed.append, log=said.append)("שלום")
        self.assertEqual(echoed, [made], "the Message itself, once")
        self.assertEqual(said, [])

        def broken(message):
            raise RuntimeError("redis down at 123:SECRET")
        said.clear()
        reports.telegram_post(lambda: "123:SECRET", lambda: "-1001", send=ok, echo=broken, log=said.append)("שלום")
        self.assertEqual(len(said), 1, "it went: an echo that breaks is said in the log, never raised as unsent")
        self.assertNotIn("SECRET", said[0])
        said.clear()
        reports.telegram_post(lambda: "t", lambda: "-1001", send=ok, echo=lambda m: "no id yet", log=said.append)("x")
        self.assertIn("4627", said[0])
        echoed.clear()
        reports.telegram_post(lambda: "t", lambda: "-1001", send=lambda url, body: {}, echo=echoed.append)("x")
        self.assertEqual(echoed, [], "no Message in the answer: nothing to echo")

    def test_the_day_is_marked_before_the_words_are_made(self):
        seen = {}

        def look():
            with open(self.path, encoding="utf-8") as fh:
                seen.update(json.load(fh))
            return "🛡️"
        self.make({"door-daily": look}).tick()
        self.assertEqual(seen["door-daily"]["day"], "2026-11-25", "a crash while making it never sends it twice")


class ShabbatTests(unittest.TestCase):
    """Nothing reaches the owner's phone during Shabbat (shabbat-protocol.md): the scheduler asks the office's clock."""
    CLOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts", "shabbat.py")
    if not os.path.isfile(CLOCK):          # inside the relay's container: the clock as it is mounted there (DGO-3271)
        CLOCK = reports.SHABBAT_PY

    def test_the_real_clock_says_saturday_morning_is_shabbat_and_saturday_night_is_not(self):
        window = reports.shabbat_window(self.CLOCK)
        self.assertIsNotNone(window, "the office's clock loads as it is mounted")
        self.assertTrue(reports.in_shabbat(at("2026-11-28", "05:00"), window), "Saturday 07:00 local")
        self.assertFalse(reports.in_shabbat(at("2026-11-28", "18:00"), window), "Saturday 20:00 local, after three stars")
        self.assertFalse(reports.in_shabbat(at("2026-11-27", "10:00"), window), "Friday noon")
        self.assertTrue(reports.in_shabbat(at("2026-11-27", "16:00"), window), "Friday 18:00 local")

    def test_a_clock_that_answers_more_than_its_window_is_read_by_its_first_two(self):
        # THE TOLERANCE, not the office's Shabbat. A clock whose window() answers a third item beside (start, end) is
        # read by its first two (reports' `[:2]`). scripts/shabbat.py's did so for some hours on 2026-12-09 (DGO-3095):
        # unpacked as two, it raised, and every moment read as «not Shabbat». The window is this test's own, on dates
        # with no Shabbat and no run.
        s, e = at("2027-01-06", "13:00"), at("2027-01-07", "13:00")

        def window(_t):
            return (datetime.datetime.fromtimestamp(s, UTC), datetime.datetime.fromtimestamp(e, UTC), (2.0,) * 10)
        self.assertTrue(reports.in_shabbat(at("2027-01-06", "20:00"), window), "inside the window the clock answered")
        self.assertFalse(reports.in_shabbat(at("2027-01-06", "12:00"), window), "before it")
        self.assertEqual(reports.week_end(at("2027-01-07", "14:00"), window)[1].timestamp(), e)

    def test_no_clock_mounted_is_no_wait(self):
        self.assertIsNone(reports.shabbat_window("/nonexistent/shabbat.py"))
        self.assertFalse(reports.in_shabbat(at("2026-11-28", "05:00"), None))

    def test_a_report_due_inside_shabbat_waits_unmarked_and_goes_out_when_it_ends(self):
        d = tempfile.mkdtemp()
        posted, quiet, now = [], [True], [at("2026-11-28", "05:00")]
        rep = reports.Reports(lambda: {"reports": [{"id": "search", "on": True, "at": "07:00"}]},
                              {"search": lambda: "line"}, posted.append, os.path.join(d, "r.json"),
                              clock=lambda: now[0], zone=(IL, "IST"), log=lambda *_: None, quiet=lambda t: quiet[0])
        self.assertEqual(rep.tick(), "")
        self.assertEqual((posted, rep.sent), ([], {}), "nothing posted, nothing marked")
        quiet[0], now[0] = False, at("2026-11-28", "15:20")
        self.assertIn("search", rep.tick())
        self.assertEqual(posted, ["line"], "the same day, once Shabbat ended")


class SearchTests(unittest.TestCase):
    """The search report (DGO-1765): Google read in the office's browser, page by page, the office's sites looked for."""

    def door(self, pages, sorry=False, refuse=None, goto_fails=False):
        """browser42's door as it answers: `finish` only after `verify`, `verify` only after a `screenshot`."""
        calls = []

        def door(argv, timeout=300):
            calls.append(argv[0])
            if argv[0] == "start":
                return refuse or {"ok": True}
            if argv[0] == "goto" and goto_fails:
                return {"ok": False, "error": {"code": "navigation_timeout"}}
            if argv[0] == "js":
                n = calls.count("js") - 1
                hosts = pages[n] if n < len(pages) else []
                return {"ok": True, "result": {"sorry": sorry, "ready": bool(hosts), "hosts": hosts}}
            if argv[0] == "verify" and "screenshot" not in calls:
                return {"ok": False, "error": {"code": "rejected"}}
            if argv[0] == "finish" and "verify" not in calls:
                return {"ok": False, "error": {"code": "result_not_accepted"}}
            return {"ok": True}
        return door, calls

    def test_the_place_counts_across_pages_and_a_subdomain_is_the_site(self):
        door, calls = self.door([["www.binaw.com", "", "aviv.co.il"], ["x.co.il", "www.digital-office.co.il"]])
        m = reports.google_place("פתרונות תוכנה לעסקים", ["digital-office.co.il"], door=door)
        self.assertEqual((m["place"], m["site"], m["first"]), (5, "digital-office.co.il", "www.binaw.com"),
                         "a result with no host still holds its place")
        self.assertEqual(calls[-3:], ["screenshot", "verify", "finish"], "the tab is closed the way browser42 closes it")

    def test_not_found_says_how_deep_it_read_and_a_challenge_is_never_answered(self):
        door, _ = self.door([["a.com"] * 10, ["b.com"] * 10, ["c.com"] * 9])
        m = reports.google_place("q", ["digital-office.co.il"], door=door, log=lambda *_: None)
        self.assertEqual((m["place"], m["depth"], m["first"]), (None, 29, "a.com"))
        door, calls = self.door([["a.com"]], sorry=True)
        with self.assertRaises(reports.GoogleChallenge):
            reports.google_place("q", ["x.co.il"], door=door)
        self.assertNotIn("captcha", calls)
        self.assertNotIn("click", calls)
        self.assertEqual(calls[-1], "finish")
        door, calls = self.door([], refuse={"ok": False, "error": {"code": "browser_tab_pressure"},
                                            "tabs": {"openTabs": 7}})
        with self.assertRaisesRegex(reports.BrowserBusy, "מלא"):
            reports.google_place("q", ["x.co.il"], door=door)
        self.assertNotIn("finish", calls, "a refused start opened no tab")
        door, calls = self.door([], refuse={"ok": False, "error": {"code": "unreachable"}})
        with self.assertRaises(reports.BrowserBusy):
            reports.google_place("q", ["x.co.il"], door=door, log=lambda *_: None)
        self.assertIn("screenshot", calls, "a start whose answer was lost may have opened a tab: it is closed")

    def test_a_full_browser_is_asked_once_not_once_per_phrase(self):
        asked = []

        def full(p, s):
            asked.append(p)
            raise reports.BrowserBusy("הדפדפן של הלשכה מלא (7 לשוניות פתוחות)")
        with self.assertRaisesRegex(reports.Waits, "מלא"):
            reports.search_report({"phrases": ["a", "b"], "sites": ["x.co.il"]},
                                  os.path.join(tempfile.mkdtemp(), "s.json"), measure=full, log=lambda *_: None)
        self.assertEqual(asked, ["a"])

    def test_a_page_not_read_is_never_counted_as_a_place(self):
        door, calls = self.door([["a.com"] * 10, ["a.com"] * 10], goto_fails=True)
        with self.assertRaises(RuntimeError):
            reports.google_place("q", ["x.co.il"], door=door)
        self.assertEqual(calls.count("js"), 1, "page 1 is never read again as page 2")
        door, calls = self.door([[]])
        with self.assertRaisesRegex(RuntimeError, "לא נקראו"):
            reports.google_place("q", ["x.co.il"], door=door)
        self.assertIn("wait", calls, "a list not there yet is given a moment")

    def test_a_challenge_stops_the_report_for_the_rest_of_the_day(self):
        path = os.path.join(tempfile.mkdtemp(), "search.json")
        asked = []

        def challenged(p, s):
            asked.append(p)
            raise reports.GoogleChallenge("גוגל ביקש אימות")
        conf = {"phrases": ["a", "b", "c"], "sites": ["x.co.il"]}
        with self.assertRaises(reports.Waits):
            reports.search_report(conf, path, measure=challenged, now=at("2026-11-27", "07:00"))
        self.assertEqual(asked, ["a"], "the phrases after it are not asked")
        with self.assertRaises(reports.Waits):
            reports.search_report(conf, path, measure=challenged, now=at("2026-11-27", "07:15"))
        self.assertEqual(asked, ["a"], "nor is Google asked again by the day's retries")

    def test_the_report_says_the_place_the_goal_and_the_last_days_place(self):
        path = os.path.join(tempfile.mkdtemp(), "search.json")
        conf = {"phrases": ["פתרונות תוכנה לעסקים"], "sites": ["digital-office.co.il"]}
        out = reports.search_report(conf, path, measure=lambda p, s: {"place": None, "site": "", "first": "binaw.com",
                                                                      "depth": 29}, now=at("2026-11-27", "07:00"))
        self.assertIn("היעד: מקום 1", out)
        self.assertIn("«פתרונות תוכנה לעסקים»: לא ב-29 הראשונים · במקום 1: binaw.com", out)
        out = reports.search_report(conf, path, measure=lambda p, s: {"place": 1, "site": "digital-office.co.il",
                                                                      "first": "www.digital-office.co.il", "depth": 1},
                                    now=at("2026-11-28", "07:00"))
        self.assertIn("🏆 מקום 1 — digital-office.co.il (בפעם הקודמת, 2026-11-27: לא ב-29 הראשונים)", out)
        self.assertTrue(all(ln.startswith(reports.RLM) for ln in out.split("\n")))

    def test_nothing_measured_is_nothing_posted(self):
        path = os.path.join(tempfile.mkdtemp(), "search.json")

        def broken(p, s):
            raise RuntimeError("הדפדפן של הלשכה מלא (7 לשוניות פתוחות)")
        with self.assertRaises(reports.Waits):
            reports.search_report({"phrases": ["a"], "sites": ["x.co.il"]}, path, measure=broken)
        with self.assertRaises(reports.Waits):
            reports.search_report({"phrases": [], "sites": ["x.co.il"]}, path)
        self.assertFalse(os.path.exists(path))


class DoorTests(unittest.TestCase):
    """b42_door itself, against a stand-in door on this machine: every test above hands google_place a fake `door`,
    so none of them reached the module's own address — and from 2026-12-07 (536126385 dropped BROWSER42_URL) every
    phrase of the daily search report was «not measured — name 'BROWSER42_URL' is not defined» (DGO-3095)."""

    def serve(self, status, body):
        import http.server
        import threading
        heard = []

        class Door(http.server.BaseHTTPRequestHandler):
            def do_POST(self):                      # noqa: N802 — the stdlib's name
                n = int(self.headers.get("content-length") or 0)
                heard.append((self.path, json.loads(self.rfile.read(n).decode("utf-8"))))
                raw = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Door)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return "http://127.0.0.1:%d" % srv.server_address[1], heard

    def test_the_door_is_the_modules_own_address_and_its_answer_comes_back(self):
        self.assertTrue(reports.BROWSER42_URL.startswith("http"), "the module names browser42's door")
        url, heard = self.serve(200, {"ok": True, "slug": "s1"})
        from unittest import mock
        with mock.patch.object(reports, "BROWSER42_URL", url):
            doc = reports.b42_door(["start", "--json"], timeout=5)
        self.assertEqual(doc, {"ok": True, "slug": "s1"})
        self.assertEqual(heard, [("/v1/task", {"argv": ["start", "--json"]})])

    def test_a_refusal_carries_the_doors_own_words_and_no_door_is_unreachable(self):
        url, _ = self.serve(409, {"error": {"code": "browser_tab_pressure"}, "tabs": {"openTabs": 7}})
        from unittest import mock
        with mock.patch.object(reports, "BROWSER42_URL", url):
            doc = reports.b42_door(["start"], timeout=5)
        self.assertEqual((doc["ok"], doc["error"]["code"], doc["tabs"]["openTabs"]), (False, "browser_tab_pressure", 7))
        with mock.patch.object(reports, "BROWSER42_URL", "http://127.0.0.1:9"):     # discard: nothing listens
            self.assertEqual(reports.b42_door(["start"], timeout=5), {"ok": False, "error": {"code": "unreachable"}})


class FilesTests(unittest.TestCase):
    """_files runs the checkout's own git log over the Shabbat's window: the files of the commits inside it, never one
    outside. It read an unbound _iso from 12-07 on (G80, DGO-3101), and no test ran it — the reports pass files_of."""

    def test_the_files_of_the_windows_commits_and_only_those(self):
        import shutil
        import subprocess
        if not shutil.which("git"):
            self.skipTest("builds a git repository; the relay's image has no git (DGO-3271)")
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)

        def commit(name, when):
            with open(os.path.join(repo, name), "w") as f:
                f.write(name)
            env = dict(os.environ, GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when, GIT_AUTHOR_NAME="t",
                       GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            subprocess.run(["git", "-C", repo, "add", name], check=True, env=env)
            subprocess.run(["git", "-C", repo, "commit", "-qm", name], check=True, env=env)
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        commit("before.txt", "2026-12-04T12:00:00Z")
        commit("inside.txt", "2026-12-05T10:00:00Z")
        w = (datetime.datetime(2026, 12, 4, 15, 0, tzinfo=UTC), datetime.datetime(2026, 12, 5, 18, 0, tzinfo=UTC))
        saved, reports.CHECKOUT = reports.CHECKOUT, repo
        try:
            self.assertEqual(reports._files(w), (["inside.txt"], ""))
        finally:
            reports.CHECKOUT = saved


if __name__ == "__main__":
    unittest.main()
