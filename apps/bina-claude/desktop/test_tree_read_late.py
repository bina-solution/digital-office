#!/usr/bin/env python3
"""test_tree_read_late — a read the app answers late under load is waited for and asked once more; a press never is.

2026-12-22 02:34Z on the HP (load ~20): «＠claude/claude-opus-5-5» had its model set, then the `focus` that follows a
model's change answered past its 4 s socket wait — {"why": "busy"} — and the message was refused unsent (msg 7008,
DGO-3960). Checked with a fake socket that times out on chosen asks.
    python3 apps/bina-claude/desktop/test_tree_read_late.py
"""
import importlib.machinery
import importlib.util
import os
import socket
import tempfile
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree)


class ReadLate(unittest.TestCase):
    def setUp(self):
        self.keep = (tree._once, tree.start)
        self.asks, self.waits = [], []
        tree.start = lambda: self.fail("no server is started for a late answer: one is up")

    def tearDown(self):
        tree._once, tree.start = self.keep

    def answers(self, *replies):
        """Each ask's reply in turn: a dict, or socket.timeout raised (the server took it and has not answered)."""
        it = iter(replies)

        def once(req, wait):
            self.asks.append(req)
            self.waits.append(wait)
            r = next(it)
            if r is socket.timeout:
                raise socket.timeout("timed out")
            return r
        tree._once = once

    def test_the_focus_after_a_model_change_late_once_is_asked_again_and_answered(self):
        self.answers(socket.timeout, {"ok": True, "focused": True})
        self.assertEqual(tree.ask("focus", page="new"), {"ok": True, "focused": True})
        self.assertEqual(len(self.asks), 2)

    def test_a_read_is_waited_for_past_4_s(self):
        self.answers({"ok": True})
        tree.ask("focus", page="new")
        self.assertGreaterEqual(self.waits[0], 12.0, "the HP's re-render outlived 4 s (DGO-3960)")

    def test_a_read_late_twice_is_busy(self):
        self.answers(socket.timeout, socket.timeout)
        self.assertEqual(tree.ask("state", page="new"), {"ok": False, "why": "busy"})
        self.assertEqual(len(self.asks), 2)

    def test_a_press_is_still_asked_once_and_its_wait_is_unchanged(self):
        self.answers(socket.timeout)
        self.assertEqual(tree.ask("press", name="Send"), {"ok": False, "why": "unknown"})
        self.assertEqual(len(self.asks), 1)
        self.assertEqual(self.waits[0], 4.0)

    def test_set_model_keeps_its_own_wait(self):
        self.answers({"ok": True})
        tree.ask("set_model", name="Opus 5.5", timeout=20)
        self.assertEqual(self.waits[0], 24.0, "desktop/drive SET_MODEL_S + 4: tree's SET_MODEL_DEADLINE is sized on it")

    def test_a_read_with_its_own_wait_is_waited_for_once(self):
        # covered_by's overlay before every click: never 2 × (6 + 12) s (the second reader)
        self.answers(socket.timeout)
        self.assertEqual(tree.ask("overlay", timeout=6), {"ok": False, "why": "busy"})
        self.assertEqual(self.waits, [6 + tree.READ_GRACE])

    def test_a_late_ask_then_no_server_is_busy_never_no_tree(self):
        self.answers(socket.timeout, None)
        self.assertEqual(tree.ask("focus", page="new"), {"ok": False, "why": "busy"},
                         "None would send the drive the pixel way, clicks unread (DGO-3491)")


if __name__ == "__main__":
    unittest.main()
