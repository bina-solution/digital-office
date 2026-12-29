#!/usr/bin/env python3
"""test_drive_main_stalled — no LONG paste is made while the app's main process keeps standing still (DGO-3982).

The HP, 2026-12-24 19:22:35Z and 19:41:42Z: a page asleep and idle took a paste and was killed 41 and 53 s later, its app's
main process having stood still 40 and 42 s of the minute before the keys. Of the day's ten long pastes the three that
ended in a kill had 23–42 s of such stalls before them, the seven that landed 0–11.5 s. Every other key goes as before:
above all those that take the driver's own text back out. Run: python3 test_drive_main_stalled.py
"""
import json
import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_drive_page as P                       # noqa: E402 — its page, its clock, its clipboard's way

drive = P.drive
LONG = "word " * 300


def line(ago, ms, extra=""):
    at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - ago))
    return (f"{at} [warn] [event-loop-stall] main process blocked for {ms}ms{extra} (task ccd:message:result=12142ms, "
            f"wait:off, total 2488, cumulative 2879553ms, rss 172MB)\n")


class MainStalled(P.Base):
    def setUp(self):
        super().setUp()
        d = tempfile.mkdtemp()
        kept = drive.MAIN_LOG, drive.INPUTS
        self.addCleanup(lambda: (setattr(drive, "MAIN_LOG", kept[0]), setattr(drive, "INPUTS", kept[1])))
        drive.MAIN_LOG, drive.INPUTS = os.path.join(d, "main.log"), os.path.join(d, "inputs")
        self.busy, self.notes, self.clips, self.outs = 0.02, [], [], []      # the page itself is free
        drive.note_left = lambda sid, text: self.notes.append(text)
        drive.clip_get, drive.clip_set = (lambda: b"his own"), self.clips.append
        drive.resting_text = lambda sid: None
        drive.records = lambda: {}

    def log(self, *lines):
        Path(drive.MAIN_LOG).write_text("".join(lines), encoding="utf-8")

    def stands_still(self):
        self.log(line(40, 12414, " [likely sleep: duration_heuristic]"), line(20, 16000))

    def nothing_went_in(self, why):
        self.assertIn(P.BEHIND, why)
        self.assertIn("main process stood still 28 s", why)
        self.assertEqual((self.notes, self.keys()), ([], []), "the record is as it was, and no key was pressed")
        self.assertFalse(drive.typed)

    def test_only_the_last_minute_counts(self):
        self.log(line(300, 90000), line(70, 30000), line(50, 6000), "2026-12-24 21:41:03 [info] something else\n",
                 line(20, 12414), line(1, 100))
        self.assertAlmostEqual(drive.main_stalled(), 18.5, places=1)

    def test_a_log_not_there_or_not_read_refuses_nothing(self):
        self.assertEqual(drive.main_stalled(), 0.0)
        self.log("no such line\n", "2026-99-99 99:99:99 [warn] [event-loop-stall] main process blocked for 99999ms\n")
        self.assertIsNone(drive.paste_behind(LONG))

    def test_a_long_paste_through_the_tree(self):
        self.stands_still()
        drive.focus_named = lambda page, keeps=None: {"ok": True, "focused": True, "text": "", "page_ok": True}
        self.nothing_went_in(drive.fill(LONG, False))
        self.assertEqual(self.clips[-1], b"his own")
        row = json.loads(Path(drive.INPUTS).read_text().splitlines()[-1])
        self.assertEqual([row["look"], row["stood"], row["chars"]], ["main", 28.4, len(LONG)])

    def test_a_long_paste_the_clipboards_way(self):
        self.stands_still()
        P.Callers.clipboards_way(self, "")
        why = drive.fill(LONG, False)
        self.assertIn("main process stood still", why)
        self.assertEqual((self.notes, self.keys()), ([], [("End",)]), "what its select-all may hide is left unselected")

    def test_a_long_paste_into_a_window_of_its_own(self):
        self.stands_still()
        drive.popouts = lambda: {"S": {"frame": "/the/frame"}}
        drive.tree = lambda op, **kw: {"ok": True, "focused": True, "text": "", "page_ok": True}
        drive.out = lambda ok, **kw: self.outs.append((ok, kw)) or 1
        drive.send_popout("S", {"title": "t"}, LONG, False, "0x9", 0)
        self.assertEqual((self.outs[0][0], self.outs[0][1]["code"]), (False, "not-sent"))
        self.nothing_went_in(self.outs[0][1]["error"])

    def test_a_message_is_refused_before_its_link(self):
        self.stands_still()
        kept = {k: getattr(drive, k) for k in ("not_idle", "popout_of", "delivered_link")}
        self.addCleanup(lambda: [setattr(drive, k, v) for k, v in kept.items()])
        drive.records = lambda: {"S": {"sessionId": "S"}}
        drive.not_idle = lambda *a, **k: None
        drive.popout_of = drive.delivered_link = lambda *a: self.fail("nothing is asked of an app that stands still")
        drive.out = lambda ok, **kw: self.outs.append((ok, kw)) or 1
        drive.send("S", LONG)
        self.assertEqual((self.outs[0][0], self.outs[0][1]["code"], self.outs[0][1]["id"]), (False, "not-sent", "S"))
        self.nothing_went_in(self.outs[0][1]["error"])

    def test_every_other_key_goes_as_before(self):
        self.stands_still()
        self.assertIsNone(drive.paste_behind("a short one"))
        for keys in (("ctrl+a",), ("BackSpace",), ("End",), ("Return",)):
            drive.press(*keys)
        self.assertEqual(self.keys(), [("ctrl+a",), ("BackSpace",), ("End",), ("Return",)])

    def test_the_drivers_own_long_text_is_taken_back_out(self):
        self.stands_still()
        box = [LONG]
        drive._tree = types.SimpleNamespace(ask=lambda op, **kw: {"ok": True, "focused": True, "text": box[0], "page_ok": True})
        run = drive.run
        drive.run = lambda *a, **kw: ("BackSpace" in a and box.__setitem__(0, "")) or run(*a, **kw)
        self.assertTrue(drive.take_back(LONG))
        self.assertEqual(box, [""])

    def test_the_stalls_before_every_paste_that_landed_pass(self):
        self.log(line(45, 4200), line(25, 3300), line(5, 4000))      # 11.5 s: the most before one that landed
        self.assertIsNone(drive.paste_behind(LONG))

    def test_a_page_behind_is_still_refused_with_a_main_process_that_runs(self):
        self.log(line(20, 900))
        self.busy = 0.9
        self.assertIn("its main thread was busy", drive.paste_behind(LONG))


if __name__ == "__main__":
    unittest.main()
