#!/usr/bin/env python3
"""relay_group.tell_pressure — the resource line in the group, never in Shabbat (msgs 2147-2150, the first Shabbat)."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relay_group  # noqa: E402
import reports      # noqa: E402

CLOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts", "shabbat.py")
UTC = datetime.timezone.utc


def at(day, hm):
    y, m, d = (int(x) for x in day.split("-"))
    h, mi = (int(x) for x in hm.split(":"))
    return datetime.datetime(y, m, d, h, mi, tzinfo=UTC).timestamp()


class Hash:
    """The one redis hash tell_pressure reads and writes."""

    def __init__(self):
        self.h = {}

    def cmd(self, op, *a):
        if op == "HGET":
            return self.h.get(a[1])
        if op == "HSET":
            self.h[a[1]] = a[2]
        return None


class PressureTests(unittest.TestCase):
    def setUp(self):
        window = reports.shabbat_window(CLOCK)
        self.quiet = lambda t: reports.in_shabbat(t, window)
        self.said = []
        self.say = lambda text: self.said.append(text) or True
        self.found = {"swap": "⚠️ לחץ על המשאבים: ה-swap של הלשכה מלא (6.0 GB). ההתקדמות ממשיכה."}

    def test_not_said_in_shabbat_and_said_once_after(self):
        r = Hash()
        sat_morning = at("2026-11-28", "09:33")          # 11:33 local: msg 2150 went out then
        self.assertTrue(self.quiet(sat_morning), "the clock says Saturday morning is Shabbat")
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, sat_morning, quiet=self.quiet), [])
        self.assertEqual(self.said, [])
        self.assertIsNone(r.h.get("swap"), "a line held by Shabbat is not recorded as told")
        after = at("2026-11-28", "15:30")                # 17:30 local: three stars have come out
        self.assertFalse(self.quiet(after))
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, after, quiet=self.quiet), ["swap"])
        self.assertEqual(len(self.said), 1)

    def test_a_weekday_is_as_before(self):
        r = Hash()
        tuesday = at("2026-12-01", "10:00")
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, tuesday, quiet=self.quiet), ["swap"])
        # and once per PRESSURE_EVERY_S, as before
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, tuesday + 60, quiet=self.quiet), [])

    def test_no_clock_is_never_quiet(self):
        r = Hash()
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, at("2026-11-28", "09:33")), ["swap"])


if __name__ == "__main__":
    unittest.main()
