"""When an entry happens: rules, the clock change, the days taken out, the Shabbat."""
import datetime as dt
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent, HERE.parents[2] / "scripts"):
    if p.is_dir():
        sys.path.insert(0, str(p))
import recur  # noqa: E402

TZ = recur.zone("Asia/Jerusalem")


def ev(start, end=None, repeat="", all_day=False, skips=(), tz="Asia/Jerusalem"):
    return {"start": start, "end": end or start, "repeat": repeat, "all_day": all_day, "skips": list(skips), "tz": tz}


def at(text):
    return dt.datetime.fromisoformat(text).replace(tzinfo=TZ)


def occ(e, lo, hi):
    return [o["occ"] for o in recur.occurrences(e, at(lo), at(hi))]


class Rules(unittest.TestCase):
    def test_once(self):
        e = ev("2026-12-25T15:30", "2026-12-25T16:30")
        self.assertEqual(occ(e, "2026-12-25", "2026-12-26"), ["2026-12-25T15:30"])
        self.assertEqual(occ(e, "2026-12-26", "2026-12-27"), [])
        self.assertEqual(occ(e, "2026-12-25T16:00", "2026-12-25T18:00"), ["2026-12-25T15:30"], "it is on now")
        self.assertEqual(occ(e, "2026-12-25T16:30", "2026-12-25T18:00"), [], "it ended at that minute")

    def test_an_entry_with_no_length_still_happens(self):
        self.assertEqual(occ(ev("2026-12-25T15:30"), "2026-12-25T15:30", "2026-12-25T15:31"), ["2026-12-25T15:30"])

    def test_daily_keeps_its_hour_over_the_clock_change(self):
        got = recur.occurrences(ev("2026-03-25T08:00", "2026-03-25T09:00", "FREQ=DAILY"), at("2026-03-26"), at("2026-03-29"))
        self.assertEqual([o["start"].strftime("%d %H:%M %z") for o in got], ["26 08:00 +0200", "27 08:00 +0300", "28 08:00 +0300"])

    def test_an_hour_the_clock_skips_is_the_one_after(self):
        got = recur.occurrences(ev("2026-03-27T02:30"), at("2026-03-27"), at("2026-03-28"))
        self.assertEqual(got[0]["start"].strftime("%H:%M %z"), "03:30 +0300")

    def test_weekly_by_day_starts_on_sunday(self):
        e = ev("2026-12-23T08:00", repeat="FREQ=WEEKLY;BYDAY=SU,WE")          # a Wednesday
        self.assertEqual([o[:10] for o in occ(e, "2026-12-20", "2027-01-04")],
                         ["2026-12-23", "2026-12-27", "2026-12-30", "2027-01-03"])

    def test_every_second_week_stays_on_its_weeks_years_later(self):
        e = ev("2020-01-01T08:00", repeat="FREQ=WEEKLY;INTERVAL=2")
        got = occ(e, "2026-12-01", "2027-01-01")
        for o in got:
            self.assertEqual((dt.date.fromisoformat(o[:10]) - dt.date(2020, 1, 1)).days % 14, 0)
        self.assertEqual(len(got), 2 if len(got) == 2 else 3)

    def test_far_and_near_agree(self):
        """The jump to the question loses and adds nothing: the same days as a walk from the first."""
        for rule in ("FREQ=DAILY;INTERVAL=3", "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,TH", "FREQ=WEEKLY;BYDAY=SU,SA", "FREQ=WEEKLY"):
            e = ev("2024-05-16T23:00", "2024-05-18T01:00", rule)              # a Thursday, over two midnights
            whole = [o for o in occ(e, "2024-05-01", "2027-01-01") if "2026-11" <= o < "2026-12"]
            near = [o for o in occ(e, "2026-11-01", "2026-12-01") if o >= "2026-11"]
            self.assertEqual(whole, near, rule)

    def test_the_thirty_first_skips_short_months(self):
        self.assertEqual([o[:10] for o in occ(ev("2026-10-31T10:00", repeat="FREQ=MONTHLY"), "2026-10-01", "2027-02-01")],
                         ["2026-10-31", "2026-12-31", "2027-01-31"])

    def test_yearly_and_a_leap_day(self):
        self.assertEqual(occ(ev("2024-02-29", repeat="FREQ=YEARLY", all_day=True), "2024-01-01", "2029-01-01"),
                         ["2024-02-29", "2028-02-29"])

    def test_count_and_until(self):
        self.assertEqual(len(occ(ev("2026-12-01T08:00", repeat="FREQ=DAILY;COUNT=3"), "2026-11-01", "2027-02-01")), 3)
        self.assertEqual(occ(ev("2026-12-01T08:00", repeat="FREQ=DAILY;UNTIL=2026-12-02"), "2026-11-01", "2027-02-01"),
                         ["2026-12-01T08:00", "2026-12-02T08:00"], "the last day is one of them")

    def test_all_day_is_a_whole_local_day(self):
        got = recur.occurrences(ev("2026-12-25", "2026-12-26", all_day=True), at("2026-12-26T12:00"), at("2026-12-27"))
        self.assertEqual([(o["start"].isoformat(), o["end"].isoformat()) for o in got],
                         [("2026-12-25T00:00:00+02:00", "2026-12-27T00:00:00+02:00")])

    def test_a_skipped_day_is_out(self):
        e = ev("2026-12-01T08:00", repeat="FREQ=DAILY", skips=["2026-12-02T08:00"])
        self.assertEqual(occ(e, "2026-12-01", "2026-12-04"), ["2026-12-01T08:00", "2026-12-03T08:00"])

    def test_what_is_refused(self):
        for bad in ("FREQ=HOURLY", "DAILY", "FREQ=DAILY;BYDAY=SU", "FREQ=WEEKLY;BYDAY=XX", "FREQ=DAILY;COUNT=0",
                    "FREQ=DAILY;COUNT=2;UNTIL=2026-12-25", "FREQ=SHABBAT;COUNT=2", "FREQ=DAILY;UNTIL=soon", "FREQ=DAILY;FREQ=WEEKLY"):
            with self.assertRaises(recur.Bad, msg=bad):
                recur.rule(bad)
        for bad in ("", "2026-12-25", "25.12.2026 10:00", "2026-12-25T10:00+02:00"):
            with self.assertRaises(recur.Bad, msg=bad):
                recur.wall(bad)

    def test_a_question_far_ahead_ends(self):
        self.assertEqual(occ(ev("2200-12-31", repeat="FREQ=YEARLY", all_day=True), "2026-01-01", "2027-01-01"), [])
        self.assertEqual(occ(ev("1900-01-01", repeat="FREQ=DAILY", all_day=True), "2200-12-30", "2200-12-31"), ["2200-12-30"])

    def test_a_rule_written_one_way(self):
        self.assertEqual(recur.line("rrule:freq=weekly;interval=1;byday=TH,SU"), "FREQ=WEEKLY;BYDAY=SU,TH")
        self.assertEqual(recur.line("FREQ=DAILY;INTERVAL=2;UNTIL=20270301"), "FREQ=DAILY;INTERVAL=2;UNTIL=2027-03-01")
        self.assertEqual((recur.line(""), recur.line("FREQ=SHABBAT")), ("", "FREQ=SHABBAT"))


class Shabbat(unittest.TestCase):
    def test_it_follows_the_offices_clock(self):
        import shabbat
        e = ev("2026-12-20T00:00", repeat="FREQ=SHABBAT")
        got = recur.occurrences(e, at("2026-12-20"), at("2027-01-03"))
        self.assertEqual([o["occ"] for o in got], ["2026-12-25", "2027-01-01"])
        want = shabbat.window(at("2026-12-25T06:00"))
        self.assertEqual((got[0]["start"], got[0]["end"]), want)

    def test_the_one_under_way_is_seen_and_years_ahead_are_cheap(self):
        e = ev("2020-01-01T00:00", repeat="FREQ=SHABBAT")
        self.assertEqual([o["occ"] for o in recur.occurrences(e, at("2026-12-26T10:00"), at("2026-12-26T11:00"))], ["2026-12-25"])


if __name__ == "__main__":
    unittest.main()
