#!/usr/bin/env python3
"""test_drive_page — no key and no click goes into a page of the app that is behind on its own work (DGO-3982).

The app kills its page and loads it again when the page does not acknowledge an input event in time: its kill begins
at Electron's «unresponsive» event (read in its own code). On the HP, 2026-12-24 01:58:56Z, the tree had read the box
(«5889 characters, «Send» shown» — a verdict), fill pressed select-all and copy to read it its own way, and at
01:59:22Z the app killed the page: its main thread had been on a processor 1.3 s of 30 and queued for one the other
29, while the app's main process answered the tree's reads in 72 ms each. Run: python3 test_drive_page.py
"""
import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
REAL = {n: getattr(drive, n) for n in ("page_schedstat", "find_page_stat", "page_behind", "press", "click_composer",
                                       "take_back", "fill", "enter", "left", "run", "covered_by", "tree", "window",
                                       "keys_looked", "tree_fill", "note_left", "clip_set", "clip_get", "selection",
                                       "read_back", "send_popout", "out", "resting_text", "ours_here", "focus_named",
                                       "popouts", "records", "toasts_closed", "forget_left")}
BEHIND = "behind on its own work"


class Base(unittest.TestCase):
    """A clock that moves only when the drive sleeps, and a page whose main thread is as busy as the test says."""

    def setUp(self):
        for n, f in REAL.items():
            setattr(drive, n, f)
        self.now, self.sleeps, self.ran, self.looks = 1000.0, [], [], 0
        self.late = 0.0                               # how late every sleep returns (a loaded machine's clock)
        self.busy = 0.0                               # the share of every second the page's main thread is busy or queued
        self.stat = "/proc/7/schedstat"               # whose it is: another name is another page process
        for target, name, fake in ((drive.time, "sleep", self.sleep), (drive.time, "monotonic", lambda: self.now)):
            p = mock.patch.object(target, name, fake)
            p.start()
            self.addCleanup(p.stop)
        drive.page_schedstat = self.schedstat
        drive.left = lambda: 100.0
        drive.run = lambda *a, **kw: self.ran.append(a) or types.SimpleNamespace(stdout=b"", returncode=0)
        drive.window = lambda: "0x1"
        drive._win = drive._frame = drive._title = drive._middle = None
        drive._selected, drive._looked, drive._page_waited, drive._toast_behind = False, False, 0.0, False
        self.acc, self.at = 0.0, self.now
        drive._page_free_at, drive._page_was_behind, drive._page_stat = None, False, None
        drive.pressed = drive.typed = drive._resumes = False
        drive._tree_late = drive._copy_silent = drive._out_of_time = False

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s + self.late

    def schedstat(self):
        self.looks += 1
        if self.busy is None:
            return None
        share = self.busy(self.now) if callable(self.busy) else self.busy
        self.acc = getattr(self, "acc", 0.0) + share * (self.now - getattr(self, "at", self.now))
        self.at = self.now
        return self.acc * 0.3, self.acc * 0.7, self.stat   # (on a processor, queued for one): their sum is what counts

    def keys(self):
        return [a[a.index("key") + 1:] for a in self.ran if "key" in a]


class Look(Base):
    def test_a_free_page_is_looked_at_once_and_the_look_is_kept(self):
        self.busy = 0.1
        self.assertIsNone(drive.page_behind())
        self.assertEqual(self.sleeps, [drive.PAGE_LOOK_S])
        self.assertIsNone(drive.page_behind())                 # kept: a run of keys looks once
        self.assertEqual(self.sleeps, [drive.PAGE_LOOK_S])
        self.now += drive.PAGE_FREE_KEPT_S + 0.1
        self.assertIsNone(drive.page_behind())                 # …and looked at again once that is over
        self.assertEqual(len(self.sleeps), 2)
        self.assertFalse(drive._page_was_behind)

    def test_a_page_behind_for_the_whole_time_is_refused_and_said_so(self):
        self.busy = 0.97                                       # the HP, 2026-12-24 01:56:37Z: 29.0 + 1.3 s of 30
        why = drive.page_behind()
        self.assertIn(BEHIND, why)
        self.assertIn("97%", why)
        self.assertIn("nothing is pressed", why)
        self.assertAlmostEqual(sum(self.sleeps), drive.PAGE_BEHIND_S, places=6)
        self.assertTrue(drive._page_was_behind)

    def test_a_page_working_off_a_burst_gets_its_keys_at_the_first_free_look(self):
        end = self.now + 1.1
        self.busy = lambda now: 1.0 if now <= end else 0.05    # a paste of a long text being drawn: a second of work
        self.assertIsNone(drive.page_behind())
        self.assertLess(sum(self.sleeps), drive.PAGE_BEHIND_S)
        self.assertGreater(len(self.sleeps), 3)
        self.assertFalse(drive._page_was_behind)

    def test_just_over_half_busy_is_behind_and_just_under_is_free(self):
        self.busy = drive.PAGE_BEHIND + 0.02
        self.assertIn(BEHIND, drive.page_behind())
        self.setUp()
        self.busy = drive.PAGE_BEHIND - 0.02
        self.assertIsNone(drive.page_behind())

    def test_a_page_nobody_can_look_at_is_pressed_as_before(self):
        self.busy = None                                       # no such process, no /proc, no display
        self.assertIsNone(drive.page_behind())
        self.assertEqual(self.sleeps, [])
        self.assertFalse(drive._page_was_behind)

    def test_a_page_that_goes_away_during_a_look_is_pressed_as_before(self):
        seen = []

        def gone():
            seen.append(1)
            return (1.0, 1.0, self.stat) if len(seen) == 1 else None
        drive.page_schedstat = gone
        self.assertIsNone(drive.page_behind())

    def test_a_look_across_two_page_processes_is_thrown_away(self):
        # the app loaded its page anew between the two reads: the new process's seconds are not the old one's
        reads = iter([(50.0, 50.0, "/proc/7/schedstat"), (0.1, 0.0, "/proc/9/schedstat"),      # thrown away
                      (0.1, 0.0, "/proc/9/schedstat"), (0.11, 0.0, "/proc/9/schedstat")])      # the new page: free
        drive.page_schedstat = lambda: next(reads)
        self.assertIsNone(drive.page_behind())
        self.assertEqual(len(self.sleeps), 2)

    def test_seconds_that_went_backwards_are_no_look(self):
        reads = iter([(5.0, 5.0, self.stat), (1.0, 1.0, self.stat), (1.0, 1.0, self.stat), (1.0, 1.01, self.stat)])
        drive.page_schedstat = lambda: next(reads)
        self.assertIsNone(drive.page_behind())
        self.assertEqual(len(self.sleeps), 2)

    def test_the_calls_own_time_ends_the_looks(self):
        self.busy = 1.0
        drive.left = lambda: 0.0
        self.assertIn(BEHIND, drive.page_behind())
        self.assertEqual(len(self.sleeps), 1)


class Find(unittest.TestCase):
    """The shown page among the processes: the app's own page process holding the most memory."""

    def setUp(self):
        for n, f in REAL.items():
            setattr(drive, n, f)
        self.root = tempfile.mkdtemp()
        p = mock.patch.object(drive, "PROC", self.root)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.dict(os.environ, {"DISPLAY": ":1"})
        p.start()
        self.addCleanup(p.stop)
        drive._page_stat = None

    def proc(self, pid, cmdline, exe, pages, sched="1000000000 2000000000 7\n"):
        d = os.path.join(self.root, str(pid))
        os.mkdir(d)
        Path(d, "cmdline").write_bytes(cmdline.replace(" ", "\0").encode())
        os.symlink(exe, os.path.join(d, "exe"))
        Path(d, "statm").write_text("9999 %d 10 1 0 5 0\n" % pages)
        Path(d, "schedstat").write_text(sched)
        return os.path.join(d, "schedstat")

    def test_the_apps_page_with_the_most_memory_is_the_one(self):
        self.proc(10, "/opt/app/claude-desktop --no-sandbox", "/opt/app/claude-desktop", 90000)          # its main process
        self.proc(11, "/opt/app/claude-desktop --type=renderer --a", "/opt/app/claude-desktop", 3000)
        shown = self.proc(12, "/opt/app/claude-desktop --type=renderer --b", "/opt/app/claude-desktop", 70000)
        self.proc(13, "/opt/app/claude-desktop --type=gpu-process", "/opt/app/claude-desktop", 80000)
        self.proc(14, "/usr/lib/chromium/chrome --type=renderer", "/usr/lib/chromium/chrome", 99000)     # another program's
        os.mkdir(os.path.join(self.root, "self"))
        self.assertEqual(drive.find_page_stat(), shown)
        self.assertEqual(drive.page_schedstat(), (1.0, 2.0, shown))

    def test_no_page_process_and_no_display_find_nothing(self):
        self.proc(10, "/opt/app/claude-desktop --no-sandbox", "/opt/app/claude-desktop", 90000)
        self.assertIsNone(drive.find_page_stat())
        self.assertIsNone(drive.page_schedstat())
        self.assertIs(drive._page_stat, False)                 # looked for once in a call, not at every key
        drive._page_stat = None
        self.proc(12, "/opt/app/claude-desktop --type=renderer", "/opt/app/claude-desktop", 70000)
        with mock.patch.dict(os.environ, {"DISPLAY": ""}):
            self.assertIsNone(drive.find_page_stat())

    def test_a_page_that_went_away_is_looked_for_once_more(self):
        old = self.proc(12, "/opt/app/claude-desktop --type=renderer", "/opt/app/claude-desktop", 70000)
        self.assertEqual(drive.page_schedstat()[2], old)
        os.unlink(old)                                         # the app killed that page…
        new = self.proc(15, "/opt/app/claude-desktop --type=renderer", "/opt/app/claude-desktop", 500,
                        sched="5000000 0 1\n")                 # …and loaded it anew
        os.unlink(os.path.join(self.root, "12", "cmdline"))
        self.assertEqual(drive.page_schedstat(), (0.005, 0.0, new))

    def test_a_file_that_cannot_be_read_as_numbers_is_no_look(self):
        self.proc(12, "/opt/app/claude-desktop --type=renderer", "/opt/app/claude-desktop", 70000, sched="\n")
        self.assertIsNone(drive.page_schedstat())


class Keys(Base):
    def test_no_key_goes_into_a_page_behind(self):
        self.busy = 0.97
        with self.assertRaises(drive.PageBehind) as e:
            drive.press("ctrl+a", "ctrl+c")
        self.assertIn(BEHIND, str(e.exception))
        self.assertIsInstance(e.exception, drive.Covered)      # a refused click, as any other: its callers' own catch
        self.assertEqual(self.ran, [])

    def test_a_free_page_gets_its_keys_and_a_run_of_them_looks_once(self):
        self.busy = 0.02
        drive.press("ctrl+a", "ctrl+c")
        drive.press("End")
        self.assertEqual(self.keys(), [("ctrl+a", "ctrl+c"), ("End",)])
        self.assertEqual(self.sleeps.count(drive.PAGE_LOOK_S), 1)

    def test_after_sends_press_nothing_is_refused(self):
        self.busy = 0.97
        drive.pressed = True
        drive.press("Return")
        self.assertEqual(self.keys(), [("Return",)])
        self.assertEqual(self.looks, 0)

    def test_no_click_by_measure_goes_into_a_page_behind_and_the_look_is_the_clicks_own(self):
        # the screen's read can take its seconds (a menu closed by its button, a server started afresh): the page is
        # looked at AFTER it, right before the pointer moves
        order = []
        drive.covered_by = lambda: order.append("screen") or None
        drive.page_behind = lambda: order.append("page") or "the app's page is behind on its own work (…)"
        with self.assertRaises(drive.PageBehind):
            drive.click_composer()
        self.assertEqual(order, ["screen", "page"])
        self.assertEqual(self.ran, [])

    def test_a_click_refused_for_something_up_over_the_box_is_still_that(self):
        self.busy = 0.02
        drive.covered_by = lambda: "a menu is up"
        with self.assertRaises(drive.Covered) as e:
            drive.click_composer()
        self.assertNotIsInstance(e.exception, drive.PageBehind)
        self.assertEqual(self.looks, 0, "no look for a click that something over the box refused already")

    def test_keys_whose_caller_looked_itself_are_pressed_with_no_second_look_and_only_that_press(self):
        self.busy = 0.97
        drive.keys_looked()
        drive.press("ctrl+a", "ctrl+v")
        self.assertEqual(self.keys(), [("ctrl+a", "ctrl+v")])
        self.assertEqual(self.looks, 0)
        with self.assertRaises(drive.PageBehind):              # the press after it is looked for as any other
            drive.press("ctrl+c")
        self.assertEqual(self.keys(), [("ctrl+a", "ctrl+v")])

    def test_the_end_that_collapses_this_calls_own_select_all_is_never_refused(self):
        self.busy = 0.02
        drive.press("ctrl+a", "ctrl+c")                        # a read the clipboard's way: the box's text selected
        self.now += drive.PAGE_FREE_KEPT_S + 5                 # …seconds pass (toasts looked for), the page falls behind
        self.busy = 0.97
        drive.press("End")                                     # his draft is not left selected
        self.assertEqual(self.keys(), [("ctrl+a", "ctrl+c"), ("End",)])
        with self.assertRaises(drive.PageBehind):              # …and any other key is refused, a later End too
            drive.press("End")

    def test_an_end_where_no_select_all_of_this_calls_stands_is_a_key_as_any_other(self):
        self.busy = 0.02
        drive.press("ctrl+a", "ctrl+v")                        # a paste over the selection leaves none
        self.assertFalse(drive._selected)
        drive.press("ctrl+a", "ctrl+c")
        self.assertTrue(drive._selected)
        drive.covered_by = lambda: None
        drive.run = lambda *a, **kw: self.ran.append(a) or types.SimpleNamespace(stdout=b"WIDTH=1000\nHEIGHT=800\n",
                                                                                 returncode=0)
        drive._middle = (("0x1", "1000", "800"), 500)          # (the column was measured for this window already)
        drive.click_composer()                                 # a click in the box collapses it
        self.assertFalse(drive._selected)
        self.now += drive.PAGE_FREE_KEPT_S + 5
        self.busy = 0.97
        with self.assertRaises(drive.PageBehind):
            drive.press("End")

    def test_keys_that_did_not_go_out_selected_nothing(self):
        self.busy = 0.02

        def fails(*a, **kw):
            raise subprocess.TimeoutExpired(a, 20)
        drive.run = fails
        with self.assertRaises(subprocess.TimeoutExpired):
            drive.press("ctrl+a", "ctrl+c")
        self.assertFalse(drive._selected)


class Budget(Base):
    def test_the_looks_of_one_call_wait_so_long_in_all_and_then_a_page_not_free_is_behind_at_once(self):
        # a page that turns free at the last look, again and again: 20 steps of the clipboard's way would each wait
        for _ in range(12):
            end = self.now + 2.6
            self.busy = lambda now, end=end: 1.0 if now <= end else 0.05
            why = drive.page_behind()
            self.now += drive.PAGE_FREE_KEPT_S + 0.1
            if why:
                break
        self.assertIn(BEHIND, why)
        self.assertLessEqual(drive._page_waited, drive.PAGE_WAITS_S + 2 * drive.PAGE_LOOK_S)
        self.busy = 1.0
        before = len(self.sleeps)
        self.assertIn(BEHIND, drive.page_behind())
        self.assertEqual(len(self.sleeps) - before, 1, "after that: behind at the first look that is not free")
        self.busy = 0.02
        self.assertIsNone(drive.page_behind(), "…and a free page still gets its keys")

    def test_looks_that_found_the_page_free_spend_nothing_however_late_the_clock_ran(self):
        # the second reader: a sleep that returns late (it does, on a loaded machine) was counted as «waited on a page
        # not free», and after forty free looks one quarter-second look decided
        self.busy = 0.02
        self.late = 0.4                                        # every sleep returns 0.4 s late
        for _ in range(40):
            self.assertIsNone(drive.page_behind())
            self.now += drive.PAGE_FREE_KEPT_S + 0.1
        self.assertEqual(drive._page_waited, 0.0)

    def test_a_toast_left_up_for_a_page_behind_is_marked_as_that_and_what_is_read_next_is_no_verdict(self):
        # «the composer is not empty» read through a toast nobody could close is no verdict about the box: the start
        # ends «left as reached» (ends_late) — and no key of the call's was refused
        self.busy = 0.97
        drive._resumes = True
        self.assertIn(BEHIND, drive.page_behind(toast=True))
        self.assertFalse(drive._page_was_behind)
        self.assertTrue(drive._toast_behind)
        self.assertTrue(drive.ends_late())
        drive._toast_behind = False
        self.assertFalse(drive.ends_late())
        self.assertIn(BEHIND, drive.page_behind())
        self.assertTrue(drive._page_was_behind)

    def test_a_page_being_loaded_anew_the_whole_time_is_said_as_that(self):
        n = [0]

        def another():
            n[0] += 1
            return (0.0, 0.0, "/proc/%d/schedstat" % n[0])     # another process at every read: no steady page
        drive.page_schedstat = another
        why = drive.page_behind()
        self.assertIn("loading it anew", why)
        self.assertIn("nothing is pressed", why)
        self.assertNotIn("%", why)


class Callers(Base):
    def test_take_back_answers_false_and_presses_nothing(self):
        self.busy = 0.97
        drive._tree = types.SimpleNamespace(ask=lambda op, **kw: {"ok": True, "focused": True, "text": "the text",
                                                                 "page_ok": True})
        drive.records = lambda: {}
        drive._frame = None
        self.assertIs(drive.take_back("the text"), False)
        self.assertEqual(self.ran, [])

    def test_take_back_answers_false_for_a_click_refused_over_the_box_too(self):
        # (was uncaught in a send: «the driver failed (Covered(…))»)
        self.busy = 0.02
        drive._tree = types.SimpleNamespace(ask=lambda op, **kw: {"ok": True, "focused": False, "text": "",
                                                                 "page_ok": True})
        drive.records = lambda: {}
        drive._frame = None
        drive.click_composer = mock.Mock(side_effect=drive.Covered("a dialog is up"))
        self.assertIs(drive.take_back("the text"), False)

    def test_fill_says_the_refusal_and_puts_the_clipboard_back(self):
        self.busy = 0.97
        clips = []
        drive.clip_get, drive.clip_set = (lambda: b"his own"), clips.append
        drive.tree_fill = lambda text, prefilled, sid: False   # the tree read the box and did not see the text (a verdict)
        drive._tree, drive._tree_answered, drive._tree_silent = types.SimpleNamespace(), True, False
        drive._link_read = False
        drive._resumes = True
        why = drive.fill("the text", True)
        self.assertIn("a key or a click for the composer the link filled was not made", why)
        self.assertIn(BEHIND, why)
        self.assertEqual(self.ran, [])
        self.assertEqual(clips[-1], b"his own")
        self.assertFalse(drive.typed)
        self.assertTrue(drive.ends_late(), "a start then ends «left as reached»: nothing was said of the box")

    def test_a_paste_refused_through_the_tree_leaves_the_record_and_the_clipboard_as_they_were(self):
        # the second reader: the record named this call's text, the paste was refused, and the box still held the
        # earlier one — «the composer is not empty (a draft of the owner's…)» from then on
        self.busy = 0.97
        notes, clips = [], []
        drive.note_left = lambda sid, text: notes.append(text)
        drive.clip_get, drive.clip_set = (lambda: b"his own"), clips.append
        drive.focus_named = lambda page, keeps=None: {"ok": True, "focused": True, "text": "", "page_ok": True}
        drive.resting_text = lambda sid: None
        drive.records = lambda: {}
        with self.assertRaises(drive.PageBehind):
            drive.tree_fill("the text", False, None)
        self.assertEqual((notes, self.ran), ([], []))
        self.assertEqual(clips, [b"the text"], "the clipboard is made ready BEFORE the look: the keys follow the look")
        why = drive.fill("the text", False)                    # …and through fill: the refusal, his clipboard back
        self.assertIn(BEHIND, why)
        self.assertEqual((notes, self.ran), ([], []))
        self.assertEqual(clips[-1], b"his own")
        self.assertFalse(drive.typed)

    def clipboards_way(self, reads):
        """fill's own way on a DGO with no tree, the box read as `reads` by a select-all and a copy that went in."""
        self.notes = []
        drive.note_left = lambda sid, text: self.notes.append(text)
        drive.clip_get, drive.clip_set = (lambda: drive.SENTINEL.encode()), (lambda data: None)   # a copy never answered
        drive.tree_fill = lambda text, prefilled, sid: False
        drive._tree = False                                    # a DGO with no tree: the clipboard's way is its own
        drive.click_composer = lambda: None
        drive.resting_text = lambda sid: None

        def selection(want=None):
            drive._selected = True                             # (its select-all went in: the box's text stands selected)
            return reads
        drive.selection = selection

    def test_a_paste_refused_the_clipboards_way_leaves_the_record_as_it_was_and_no_draft_selected(self):
        # the box read empty — or a late copy hid a draft of the owner's: whatever stands selected is collapsed (his
        # next key would replace it), by the one key that is never refused, and nothing else is pressed
        self.busy = 0.97
        self.clipboards_way("")
        why = drive.fill("the text", False)
        self.assertIn(BEHIND, why)
        self.assertEqual((self.notes, self.keys()), ([], [("End",)]))
        self.assertFalse(drive.typed)

    def test_a_paste_refused_over_the_drivers_own_text_presses_nothing_at_all(self):
        self.busy = 0.97
        self.clipboards_way("the text")                        # exactly this text rests there: the driver's own
        why = drive.fill("the text", False)
        self.assertIn(BEHIND, why)
        self.assertEqual((self.notes, self.ran), ([], []))

    def test_a_fill_that_goes_in_all_the_same_takes_the_toasts_mark_back(self):
        # …so a later verdict of the app's (a model it does not offer) stands as a verdict, with its undo
        self.busy = 0.02
        self.clipboards_way("")
        drive.read_back = lambda want=None, patience=None: ("the text", True)
        drive._toast_behind, drive._resumes = True, True
        self.assertIsNone(drive.fill("the text", False))
        self.assertTrue(drive.typed)
        self.assertFalse(drive._toast_behind)
        self.assertFalse(drive.ends_late())

    def test_after_a_link_a_text_that_is_not_this_one_is_not_left_selected_by_a_refused_click(self):
        # a link fills no box that holds a draft: the read-back's select-all may stand over a draft of the owner's on
        # the New page, and the click that would have collapsed it is refused — the one End that follows a refusal
        self.busy = 0.02
        drive.clip_get, drive.clip_set = (lambda: b"his own"), (lambda data: None)
        drive.tree_fill = lambda text, prefilled, sid: False
        drive._tree = False
        drive.resting_text = lambda sid: None

        def read_back(want=None, patience=None):
            drive._selected = True                             # (its select-all and copy went in)
            return "a draft of his", True
        drive.read_back = read_back
        drive.click_composer = mock.Mock(side_effect=drive.PageBehind("the app's page is behind on its own work (…)"))
        why = drive.fill("the text", True)
        self.assertIn(BEHIND, why)
        self.assertEqual(self.keys(), [("End",)])
        self.assertFalse(drive.typed)

    def test_a_text_pasted_before_the_page_fell_behind_is_said_to_rest_there(self):
        # the second reader: the paste went in, the read-back's key was refused, and `typed` stayed False — the text
        # rested in the box, neither said (`left`) nor taken back
        self.clipboards_way("")
        notes = self.notes
        pasted_at = []

        def busy(now):                                         # free until the paste is in, behind from then on
            if not pasted_at and any("ctrl+v" in k for k in self.keys()):
                pasted_at.append(now)
            return 0.97 if pasted_at else 0.02
        self.busy = busy
        why = drive.fill("the text", False)
        self.assertIn(BEHIND, why)
        self.assertEqual(notes, ["the text"])
        self.assertTrue(drive.typed, "the text may rest in the box: said `left`, and taken back by its caller")
        self.assertEqual(self.keys()[0], ("End", "ctrl+v"))
        self.assertNotIn(("End",), self.keys()[1:], "no key follows a refusal: what stands selected is the driver's own")

    def test_a_pop_outs_paste_refused_leaves_the_record_as_it_was_and_his_clipboard_to_be_put_back(self):
        self.busy = 0.97
        notes, outs, clips = [], [], []
        drive._restore = None
        drive.popouts = lambda: {"S": {"frame": "/the/frame"}}
        drive.tree = lambda op, **kw: {"ok": True, "focused": True, "text": "", "page_ok": True}
        drive.resting_text = lambda sid: None
        drive.note_left = lambda sid, text: notes.append(text)
        drive.clip_get, drive.clip_set = (lambda: clips.append("get") or b"his own"), (lambda data: clips.append("set"))
        drive.out = lambda ok, **kw: outs.append((ok, kw)) or 1
        drive.send_popout("S", {"title": "t"}, "the text", False, "0x9", 0)
        self.assertEqual(len(outs), 1)
        self.assertEqual((outs[0][0], outs[0][1]["code"]), (False, "not-sent"))
        self.assertIn(BEHIND, outs[0][1]["error"])
        self.assertEqual((notes, self.keys()), ([], []))
        self.assertEqual((clips, drive._restore), (["get", "set"], b"his own"))   # (put back at the call's end)
        self.assertFalse(drive.typed)

    def test_enter_presses_no_return_into_a_page_behind_and_says_nothing_was_pressed(self):
        self.busy = 0.97
        drive._tree, drive._tree_answered, drive._sending = False, False, None   # no tree at all: the old way, Return
        why = drive.enter()
        self.assertIn("no Return goes in its place", why)
        self.assertIn("nothing was sent", why)
        self.assertFalse(drive.pressed, "«a key was pressed» must never be said of a Return that was not")
        self.assertEqual(self.ran, [])

    def test_enter_presses_return_into_a_free_page(self):
        self.busy = 0.02
        drive._tree, drive._tree_answered, drive._sending = False, False, None
        drive.forget_left = lambda: None
        self.assertIsNone(drive.enter())
        self.assertTrue(drive.pressed)
        self.assertEqual(self.keys(), [("Return",)])


if __name__ == "__main__":
    unittest.main()
