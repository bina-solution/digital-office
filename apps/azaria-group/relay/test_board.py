#!/usr/bin/env python3
"""board.py — the board's day for the group (azg-503, DGO-2504)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import board      # noqa: E402
import reports    # noqa: E402

NOW = 1_800_000_000.0
H = 3600


def ev(kind, name, ref, hours_ago):
    word = {"done": "נסגר", "start": "התחיל", "cancel": "בוטל", "open": "נפתח"}[kind]
    return {"ts": NOW - hours_ago * H, "kind": kind, "text": "%s: %s" % (word, name), "ref": ref}


class BoardTests(unittest.TestCase):
    def test_the_day_is_counted_and_the_newest_of_each_kind_named(self):
        feed = [ev("done", "הצעה לגדרון", "DGO-10", 2), ev("done", "תיקון הדלת", "DGO-11", 1),
                ev("start", "דוח העדר", "DGO-12", 3), ev("open", "פריט חדש", "DGO-13", 5),
                ev("open", "ישן מדי", "DGO-1", 30),                   # older than a day: not today's
                {"ts": NOW - H, "kind": "bad", "text": "הקישור נפל"},  # a link event: no ref, not the board's
                ev("cancel", "בוטל", "DGO-14", 4)]
        out = board.board_report(lambda url: {"feed": feed}, NOW).split("\n")
        self.assertTrue(all(ln.startswith(reports.RLM) for ln in out))
        self.assertIn("נסגרו 2 · התחילו 1 · בוטלו 1 · נפתחו 1", out[0])
        self.assertIn("נסגרו:", out[1])
        self.assertIn("תיקון הדלת (DGO-11)", out[2], "the newest first")
        self.assertIn("הצעה לגדרון (DGO-10)", out[3])
        joined = "\n".join(out)
        self.assertNotIn("ישן מדי", joined, "only the last 24 hours — never an old item told as new")
        self.assertNotIn("הקישור נפל", joined)
        self.assertNotIn("נסגר:", joined, "the item's name, without the feed's own prefix")

    def test_a_busy_day_is_cut_to_the_newest_few_of_each_kind(self):
        feed = [ev("open", "פריט %d" % i, "DGO-%d" % i, i / 10) for i in range(40)]
        out = board.board_report(lambda url: {"feed": feed}, NOW, limit=5).split("\n")
        self.assertIn("נפתחו 40", out[0])
        self.assertEqual(sum(1 for ln in out if "(DGO-" in ln), 5)
        self.assertIn("ועוד 35", out[-1])

    def test_a_quiet_day_and_a_missing_dashboard(self):
        self.assertIn("יום שקט", board.board_report(lambda url: {"feed": []}, NOW))
        with self.assertRaises(reports.Waits):
            board.board_report(lambda url: (_ for _ in ()).throw(OSError("down")), NOW)
        with self.assertRaises(reports.Waits):
            board.board_report(lambda url: {"at": 1}, NOW)

    def test_an_english_dgo_reads_its_board_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's is English
        tests_offline.speak(self, "en")
        feed = [ev("done", "Fix the door", "DGO-10", 2), ev("done", "Offer", "DGO-11", 1), ev("open", "New", "DGO-13", 5)]
        out = board.board_report(lambda url: {"feed": feed}, NOW, limit=1).split("\n")
        self.assertEqual(out, [board.LRM + "📰 The board in the last 24 hours: 2 closed · 1 opened",
                               board.LRM + "Closed:", board.LRM + "· Offer (DGO-11)", board.LRM + "· and 1 more",
                               board.LRM + "Opened (latest):", board.LRM + "· New (DGO-13)"])
        self.assertIn("a quiet day", board.board_report(lambda url: {"feed": []}, NOW))
        with self.assertRaisesRegex(reports.Waits, "^the dashboard did not answer$"):
            board.board_report(lambda url: (_ for _ in ()).throw(OSError("down")), NOW)

    def test_broken_rows_are_skipped_never_the_report(self):
        feed = ["x", {"ts": "soon", "kind": "done", "ref": "DGO-1", "text": "נסגר: a"}, ev("done", "טוב", "DGO-2", 1)]
        out = board.board_report(lambda url: {"feed": feed}, NOW)
        self.assertIn("נסגרו 1", out)
        self.assertIn("טוב (DGO-2)", out)

    def test_the_owners_own_items_are_counted_never_named(self):
        feed = [ev("cancel", "בעלים: מחיר פח צבוע", "DGO-1131", 2), ev("cancel", "פריט רגיל", "DGO-5", 1)]
        out = board.board_report(lambda url: {"feed": feed}, NOW)
        self.assertIn("בוטלו 2", out)
        self.assertNotIn("מחיר פח", out)
        self.assertNotIn("DGO-1131", out)
        self.assertIn("פריט רגיל (DGO-5)", out)
        self.assertIn("ועוד 1", out, "the one not named is still said")

    def test_it_reads_the_dashboards_reading_never_plane(self):
        asked = []
        board.board_report(lambda url: asked.append(url) or {"feed": []}, NOW)
        self.assertEqual(asked, [board.DASHBOARD_URL + "/data/state.json"])


if __name__ == "__main__":
    unittest.main()
