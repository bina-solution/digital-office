#!/usr/bin/env python3
"""test_drive_page_state — a page that WAITS for a processor is not a free page, and every key made leaves a line
(DGO-3982).

The HP, 2026-12-24 07:32:57Z: the app killed its page 15 s after a paste of 3,011 characters that the look had let
through. The look read the page's main thread by its counters alone (seconds on a processor, seconds queued for one),
and the kernel adds «queued» only at the moment the thread gets a processor: a thread that waits a WHOLE look shows
nothing in it — and read as free. Measured that morning from /proc alone, 24 looks in a row: asking for a processor
(state R) at 23 of them, on one 0–23 % of a look, and one look «on 4 %, queued 20 %». So a look also reads the
thread's state at both its ends; and each verdict, key and click is a line of numbers and fixed names in INPUTS.
Run: python3 test_drive_page_state.py   (beside test_drive_page.py, whose page and clock it uses)
"""
import importlib.machinery
import importlib.util
import json
import os
import stat
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

_loader = importlib.machinery.SourceFileLoader("test_drive_page", str(Path(__file__).with_name("test_drive_page.py")))
page = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_drive_page", _loader))
_loader.exec_module(page)
drive = page.drive
NEW = {n: getattr(drive, n) for n in ("page_state", "input_row")}


class State(page.Base):
    """…and a thread whose state reads as the test says at each end of a look, in turn (the last one stays)."""

    def setUp(self):
        super().setUp()
        self.states, self.rows, self.asked = ["S"], [], []
        drive.page_state, drive._page_look = self.state, None
        drive.input_row = lambda **row: self.rows.append(row)
        self.addCleanup(lambda: [setattr(drive, n, f) for n, f in NEW.items()])
        drive._page_stat = self.stat

    def state(self, whose):
        self.asked.append(whose)
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def test_a_thread_that_waits_whole_looks_reads_nothing_and_is_not_free(self):
        self.busy, self.states = 0.0, ["R"]                     # the counters: nothing at all — the measured look
        why = drive.page_behind()
        self.assertIn(page.BEHIND, why)
        self.assertIn("had work it had not done at an end of its last look (state RR", why)
        self.assertIn("nothing is pressed", why)
        self.assertAlmostEqual(sum(self.sleeps), drive.PAGE_BEHIND_S, places=6)
        self.assertTrue(drive._page_was_behind)
        self.assertEqual({k: self.rows[-1][k] for k in ("look", "share", "states")},
                         {"look": "behind", "share": 0.0, "states": "RR"})
        with self.assertRaises(drive.PageBehind):
            drive.press("ctrl+a", "ctrl+v")
        self.assertEqual(self.keys(), [], "no key was pressed")

    def test_a_thread_held_by_the_disk_is_not_free_either(self):
        self.busy, self.states = 0.0, ["D"]
        self.assertIn("an end of its last look (state DD", drive.page_behind())

    def test_asleep_at_both_ends_and_a_processor_to_be_had_is_free_at_the_first_look(self):
        self.busy = 0.1
        self.assertIsNone(drive.page_behind())
        self.assertEqual(self.sleeps, [drive.PAGE_LOOK_S])
        self.assertEqual(self.asked, [self.stat] * 2, "its state read at both ends of the look")
        self.assertEqual(self.rows, [], "a free look writes nothing before its key went out")
        drive.press("ctrl+v")
        self.assertEqual(self.keys(), [("ctrl+v",)])
        self.assertEqual({k: self.rows[0]["look"][k] for k in ("share", "states")}, {"share": 0.1, "states": "SS"})

    def test_awake_at_one_end_is_looked_at_again_and_free_once_asleep_at_both(self):
        self.busy, self.states = 0.1, ["R", "S", "S"]
        self.assertIsNone(drive.page_behind())
        self.assertEqual(self.sleeps, [drive.PAGE_LOOK_S] * 2)
        self.assertFalse(drive._page_was_behind)

    def test_a_busy_last_look_after_a_free_looking_one_says_only_what_was_seen(self):
        begin = self.now
        self.busy, self.states = lambda now: 0.0 if now < begin + 2.0 else 0.9, ["R"]
        why = drive.page_behind()
        self.assertIn("90% of its last look, and no look in the", why)
        self.assertNotIn("never under", why)

    def test_awake_at_one_end_alone_is_named_as_it_was(self):
        self.busy, self.states = 0.1, ["S", "R"] * 40
        self.assertIn("(state SR", drive.page_behind())

    def test_a_key_that_was_not_made_leaves_no_line(self):
        self.busy = 0.1
        def none():
            raise SystemExit("no window")
        drive.window = none
        with self.assertRaises(SystemExit):
            drive.press("ctrl+v")
        self.assertEqual(self.rows, [])

    def test_a_state_nobody_can_read_decides_nothing(self):
        self.busy, self.states = 0.1, [None]
        self.assertIsNone(drive.page_behind())
        self.assertEqual(drive._page_look["states"], "??", "…and the line says that it was not read")


class Joined(page.Find):
    """The real readers on a process's own files: with the state never read, the look would be the old one, unseen."""

    def test_counters_that_stand_still_are_free_only_where_the_thread_is_asleep(self):
        for state, free in (("R", False), ("D", False), ("S", True)):
            self.setUp()
            drive._page_free_at, drive._page_waited, drive._page_look = None, 0.0, None
            drive.left = lambda: 100.0
            whose = self.proc(12, "/opt/app/claude-desktop --type=renderer", "/opt/app/claude-desktop", 70000)
            Path(whose).with_name("stat").write_text("12 (claude (page) x) %s 1 2 3\n" % state)
            with mock.patch.object(drive, "PAGE_BEHIND_S", 0.3), mock.patch.object(drive, "PAGE_LOOK_S", 0.05):
                self.assertEqual(drive.page_behind() is None, free, state)


class Readers(page.Base):
    def test_the_state_is_read_behind_a_name_with_spaces_and_brackets(self):
        root = tempfile.mkdtemp()
        whose = os.path.join(root, "schedstat")
        with open(os.path.join(root, "stat"), "w") as f:
            f.write("4242 (claude (page) x) R 1 2 3 4 5\n")
        drive._page_stat = whose
        self.assertEqual(drive.page_state(whose), "R")
        os.remove(os.path.join(root, "stat"))
        self.assertIsNone(drive.page_state(whose))

    def test_only_the_file_this_drive_found_is_read(self):
        root = tempfile.mkdtemp()
        whose = os.path.join(root, "schedstat")
        with open(os.path.join(root, "stat"), "w") as f:
            f.write("7 (x) R 1\n")
        drive._page_stat = None
        self.assertIsNone(drive.page_state(whose))
        drive._page_stat = "/proc/8/schedstat"
        self.assertIsNone(drive.page_state(whose))
        self.assertIsNone(drive.page_state(None))

    def test_a_line_names_keys_and_a_pastes_length_never_a_text(self):
        drive.INPUTS = os.path.join(tempfile.mkdtemp(), "inputs")
        self.addCleanup(setattr, drive, "INPUTS", NEW_INPUTS)
        with mock.patch.object(drive.subprocess, "run", lambda *a, **kw: types.SimpleNamespace(returncode=0)):
            drive.clip_set("מילים של אדם".encode())
        self.busy = None                                        # (no page to look at: pressed as before)
        drive.press("ctrl+a", "ctrl+v")
        drive.press("a person's own words")
        with open(drive.INPUTS, encoding="utf-8") as f:
            raw = f.read()
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual([(r["keys"], r["clip"]) for r in rows],
                         [(["ctrl+a", "ctrl+v"], len("מילים של אדם".encode())), (["other"], None)])
        self.assertNotIn("מילים", raw)
        self.assertNotIn("words", raw)
        self.assertEqual(stat.S_IMODE(os.stat(drive.INPUTS).st_mode), 0o600)
        self.assertTrue(all(r["call"] == os.getpid() and r["at"].endswith("Z") for r in rows))

    def test_the_file_keeps_its_newer_half_past_its_size(self):
        drive.INPUTS = os.path.join(tempfile.mkdtemp(), "inputs")
        self.addCleanup(setattr, drive, "INPUTS", NEW_INPUTS)
        with open(drive.INPUTS, "w") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write(('{"old": 1}\n' * (drive.INPUTS_MAX // 11 + 2)))
        drive.input_row(click="composer")
        size = os.path.getsize(drive.INPUTS)
        self.assertEqual(stat.S_IMODE(os.stat(drive.INPUTS).st_mode), 0o600, "a wider file is narrowed")
        self.assertTrue(drive.INPUTS_MAX // 2 - 64 < size <= drive.INPUTS_MAX // 2 + 128, size)
        with open(drive.INPUTS) as f:
            lines = f.read().splitlines()
        self.assertEqual(json.loads(lines[0]), {"old": 1}, "cut at a line's start")
        self.assertEqual(json.loads(lines[-1])["click"], "composer")

    def test_a_line_that_cannot_be_written_fails_nothing(self):
        drive.INPUTS = os.path.join(tempfile.mkdtemp(), "no", "such", "folder", "inputs")
        self.addCleanup(setattr, drive, "INPUTS", NEW_INPUTS)
        drive.input_row(click="composer")


NEW_INPUTS = drive.INPUTS

if __name__ == "__main__":
    unittest.main()
