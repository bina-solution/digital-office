#!/usr/bin/env python3
"""relay_group.tell_pressure — the resource line in the group, never in Shabbat (msgs 2147-2150, the first Shabbat)."""
import datetime
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import relay_group  # noqa: E402
import reports      # noqa: E402

CLOCK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts", "shabbat.py")
if not os.path.isfile(CLOCK):              # inside the relay's container: the clock as it is mounted there (DGO-3271)
    CLOCK = reports.SHABBAT_PY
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


class MemoryTests(unittest.TestCase):
    """DGO-2857 (msg 3130): memory is judged against this machine's own total, never a fixed number of GB."""

    def found(self, total_gb, used_gb):
        with tempfile.NamedTemporaryFile("w", suffix=".meminfo", delete=False) as f:
            kb = lambda gb: int(gb * 1048576)                                    # noqa: E731
            f.write("MemTotal: %d kB\nMemFree: 1 kB\nMemAvailable: %d kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n"
                    % (kb(total_gb), kb(total_gb - used_gb)))
        self.addCleanup(os.remove, f.name)
        return relay_group.pressure(meminfo=f.name, disk="/nonexistent", code="he")   # its words are the Hebrew DGO's

    def test_examplen_at_eleven_of_thirty_one_is_no_pressure(self):
        self.assertEqual(self.found(31.3, 11.2), {})                             # his shot: «מעל תקציב השוטף (6 GB)»

    def test_a_machine_short_of_its_own_memory_is_said_whatever_its_size(self):
        self.assertIn("29.0 GB זיכרון מתוך 31.3", self.found(31.3, 29.0)["memory"])
        self.assertIn("memory", self.found(16.0, 15.0))
        self.assertEqual(self.found(16.0, 11.2), {})


class SwapTests(unittest.TestCase):
    """DGO-4518 (2026-12-27): a full swap beside free memory is no shortage, and the client is not told of one."""

    def found(self, available_mb):
        with tempfile.NamedTemporaryFile("w", suffix=".meminfo", delete=False) as f:
            f.write("MemTotal: %d kB\nMemFree: 1 kB\nMemAvailable: %d kB\nSwapTotal: %d kB\nSwapFree: %d kB\n"
                    % (7945 * 1024, available_mb * 1024, 4095 * 1024, 208 * 1024))
        self.addCleanup(os.remove, f.name)
        return relay_group.pressure(meminfo=f.name, disk="/nonexistent", code="en")

    def test_a_full_swap_with_memory_free_is_not_said(self):
        self.assertEqual(self.found(2955), {})                                   # the client's own numbers at that hour

    def test_a_full_swap_with_memory_short_is_said(self):
        self.assertEqual(set(self.found(1200)), {"swap"})
        self.assertEqual(set(self.found(500)), {"swap", "memory"})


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

    def test_said_once_while_it_holds_and_again_only_after_it_was_gone(self):
        """DGO-4636 (msg 9222): Exampleu's group was told of the same disk every six hours."""
        r = Hash()
        start = at("2026-12-01", "10:00")
        tell = lambda t: relay_group.tell_pressure(r, self.found, self.say, t, quiet=self.quiet)   # noqa: E731
        self.assertEqual(tell(start), ["swap"])
        for hour in range(1, 49):                        # two weekdays of it, found every hour
            self.assertEqual(tell(start + hour * 3600), [])
        gone = start + 48 * 3600 + relay_group.PRESSURE_GONE_S
        self.assertEqual(tell(gone), ["swap"], "it was gone and came back: that is news")
        self.assertEqual(len(self.said), 2)

    def test_said_before_shabbat_is_not_said_again_after_it(self):
        r = Hash()
        t, end = at("2026-11-27", "08:00"), at("2026-11-28", "17:00")
        while t < end:                                   # Friday morning to Saturday night
            relay_group.tell_pressure(r, self.found, self.say, t, quiet=self.quiet)
            t += 3600
        self.assertEqual(len(self.said), 1)

    def test_a_line_that_did_not_go_out_is_tried_again(self):
        r = Hash()
        now = at("2026-12-01", "10:00")
        self.assertEqual(relay_group.tell_pressure(r, self.found, lambda text: False, now), [])
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, now + 60), ["swap"])

    def test_a_disk_with_nearly_nothing_left_is_its_own_line(self):
        import types
        from unittest import mock
        disk = lambda free: mock.patch.object(relay_group.os, "statvfs", lambda p: types.SimpleNamespace(   # noqa: E731
            f_bavail=free, f_blocks=100))
        for free, kinds in ((50, set()), (7, {"disk"}), (2, {"disk-full"})):
            with disk(free):
                self.assertEqual(set(relay_group.pressure(meminfo="/nonexistent", code="he")), kinds)

    def test_a_wsl_office_is_judged_by_the_windows_drive_under_it(self):
        """DGO-4813: the office's sparse disk said 17% while the C: that holds it was at 99, and nobody was told."""
        import types
        from unittest import mock
        with mock.patch.object(relay_group.os, "statvfs", lambda p: types.SimpleNamespace(f_bavail=83, f_blocks=100)):
            for drive, kinds in ((None, set()), ((60, 510), set()), ((26, 510), {"disk"}), ((4, 510), {"disk-full"})):
                self.assertEqual(set(relay_group.pressure(meminfo="/nonexistent", code="he", drive=drive)), kinds, drive)

    def test_a_disk_that_eases_is_no_news(self):
        r, t = Hash(), at("2026-12-01", "10:00")
        tell = lambda kind, h: relay_group.tell_pressure(r, {kind: kind}, self.say, t + h * 3600)   # noqa: E731
        self.assertEqual([tell("disk", 0), tell("disk-full", 1)], [["disk"], ["disk-full"]])
        for hour in range(2, 12):
            self.assertEqual(tell("disk-full", hour), [])
        self.assertEqual(tell("disk", 12), [], "98% that came down to 95% is told to nobody")

    def test_no_clock_is_never_quiet(self):
        r = Hash()
        self.assertEqual(relay_group.tell_pressure(r, self.found, self.say, at("2026-11-28", "09:33")), ["swap"])


class LanguageTests(unittest.TestCase):
    """The owner, msg 4834 (DGO-3486): the line is said in the DGO's language — Examplef's group is English."""

    def meminfo(self):
        with tempfile.NamedTemporaryFile("w", suffix=".meminfo", delete=False) as f:
            f.write("MemTotal: 16777216 kB\nMemFree: 1 kB\nMemAvailable: 524288 kB\n"
                    "SwapTotal: 4194304 kB\nSwapFree: 1024 kB\n")
        self.addCleanup(os.remove, f.name)
        return f.name

    def test_a_hebrew_dgo_reads_the_very_lines_it_read_before(self):
        found = relay_group.pressure(meminfo=self.meminfo(), disk="/nonexistent", code="he")
        self.assertEqual(found["memory"], "⚠️ לחץ על המשאבים: הלשכה משתמשת ב-15.5 GB זיכרון מתוך 16.0 — נשאר פחות "
                                          "מ-10% פנוי. ההתקדמות ממשיכה.")
        self.assertEqual(found["swap"], "⚠️ לחץ על המשאבים: ה-swap של הלשכה מלא (4.0 GB). ההתקדמות ממשיכה.")

    def test_an_english_dgo_reads_them_in_english_through_its_locale(self):
        import language
        d = tempfile.mkdtemp()
        path = os.path.join(d, "locale.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write('{"active": "en"}')
        old = os.environ.get("OFFICE_LOCALE_FILE")
        os.environ["OFFICE_LOCALE_FILE"] = path

        def back():
            if old is None:
                os.environ.pop("OFFICE_LOCALE_FILE", None)
            else:
                os.environ["OFFICE_LOCALE_FILE"] = old
            language._SEEN.update(mtime=None, doc=language.FALLBACK)
            shutil.rmtree(d, ignore_errors=True)
        self.addCleanup(back)
        found = relay_group.pressure(meminfo=self.meminfo(), disk="/nonexistent")
        self.assertEqual(found["swap"], "⚠️ Resources are short: the DGO's swap is full (4.0 GB). The work goes on.")
        self.assertIn("uses 15.5 GB of 16.0 GB memory", found["memory"])
        self.assertNotRegex(found["memory"] + found["swap"], "[א-ת]")

    def test_a_language_without_words_falls_back_to_hebrew_and_both_say_the_same_kinds(self):
        self.assertIs(relay_group.pressure_words("fr"), relay_group.PRESSURE_WORDS["he"])
        self.assertIs(relay_group.pressure_words("en-us"), relay_group.PRESSURE_WORDS["en"], "a region is its language")
        self.assertEqual(set(relay_group.PRESSURE_WORDS["he"]), set(relay_group.PRESSURE_WORDS["en"]))


if __name__ == "__main__":
    unittest.main()
