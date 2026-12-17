#!/usr/bin/env python3
"""test_tree_start — a cold tree server is waited for as long as it takes under load.

Measured on the Dell 2026-12-15: at load 4.6 a cold `tree serve` did not answer within the client's 3.0 s (it answered
1.6 s later); at 02:03:52Z a drive call started one whose socket came 4 s later, and the drive — its first question
unanswered — went the pixel way for the whole call (the stage 3 video's refused cold start). Checked with a fake clock,
a fake server start and a fake socket that answers only after 4 s.
    python3 apps/bina-claude/desktop/test_tree_start.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree)


class Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def time(self):
        return 1.0 + self.t


class ColdStart(unittest.TestCase):
    def setUp(self):
        self.keep = (tree.time, tree.subprocess, tree._once)
        self.clock = Clock()
        tree.time = self.clock
        tree.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: None, DEVNULL=None)

    def tearDown(self):
        tree.time, tree.subprocess, tree._once = self.keep

    def server_up_after(self, s):
        def once(req, wait):
            self.clock.t += 0.05                  # a question costs a little
            return {"ok": True} if self.clock.t >= s else None
        tree._once = once

    def test_a_server_that_answers_after_4_s_is_waited_for(self):
        self.server_up_after(4.0)                 # the Dell under load: over the old 3.0 s
        self.assertTrue(tree.start())

    def test_the_hps_17_6_s_cold_start_is_waited_for(self):
        # HP 2026-12-16: started 17:18:18Z, bound 17:18:35.6Z — over the 10 s then waited; «היי אופוס» refused (DGO-3532)
        self.server_up_after(17.6)
        self.assertTrue(tree.start())

    def test_one_that_never_answers_is_given_up_within_its_wait(self):
        self.server_up_after(1e9)
        self.assertFalse(tree.start())
        self.assertLessEqual(self.clock.t, tree.START_WAIT + 1.0)

    def test_a_start_that_failed_is_not_waited_out(self):
        self.server_up_after(1e9)
        tree.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: types.SimpleNamespace(poll=lambda: 1, returncode=1),
                                                DEVNULL=None)
        self.assertFalse(tree.start())
        self.assertLess(self.clock.t, 1.0)

    def test_one_that_found_another_server_starting_waits_for_that_one(self):
        self.server_up_after(12.0)                # exit 0: the lock was held — the other server answers later
        tree.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: types.SimpleNamespace(poll=lambda: 0, returncode=0),
                                                DEVNULL=None)
        with open(tree.LOCK, "a") as other:       # the other server, holding the lock while it comes up
            tree.fcntl.flock(other, tree.fcntl.LOCK_EX)
            self.assertTrue(tree.start())

    def test_an_exit_of_0_with_nobody_holding_the_lock_is_not_waited_out(self):
        self.server_up_after(1e9)                 # the second reader: nothing is coming
        tree.subprocess = types.SimpleNamespace(Popen=lambda *a, **k: types.SimpleNamespace(poll=lambda: 0, returncode=0),
                                                DEVNULL=None)
        self.assertFalse(tree.start())
        self.assertLess(self.clock.t, 1.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
