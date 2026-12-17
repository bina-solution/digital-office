#!/usr/bin/env python3
"""test_drive_reap — `drive reap N` ends the idle sessions longest idle beyond N, and never one whose shell is still its
work: a shell protects its session only while it is younger than REAP_SHELL_STALE_S (msg 2299, DGO-2145 — on the HP
the cap ended nothing while three idle sessions kept polling loops of 28–41 hours). Checked against a fake app HOME
and a fake /proc: it presses nothing and ends no real process (kill is a recorder).

    python3 apps/bina-claude/desktop/test_drive_reap.py
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)

HZ = os.sysconf("SC_CLK_TCK")
UPTIME = 200000.0           # seconds since the fake machine started


def stat(pid, comm, ppid, started_s):
    """A /proc/<pid>/stat line: field 4 the parent, field 22 the start in clock ticks."""
    rest = ["S", str(ppid)] + ["0"] * 17 + [str(int(started_s * HZ))] + ["0"] * 10
    return f"{pid} ({comm}) " + " ".join(rest) + "\n"


class Reap(unittest.TestCase):
    def setUp(self):
        self.proc = Path(tempfile.mkdtemp())
        (self.proc / "uptime").write_text(f"{UPTIME} 0\n")
        self.sessions = HOME / ".claude" / "sessions"
        self.sessions.mkdir(parents=True, exist_ok=True)
        for f in self.sessions.glob("*.json"):
            f.unlink()
        self.now = time.time()

    def session(self, sid, pid, status="idle", idle_s=7200, shells=()):
        """A live session (its file, its `claude` process) and the shells under it, each by how long it has run."""
        (self.sessions / f"{pid}.json").write_text(json.dumps(
            {"pid": pid, "hostSessionId": sid, "status": status, "statusUpdatedAt": (self.now - idle_s) * 1000}))
        (self.proc / str(pid)).mkdir()
        (self.proc / str(pid) / "stat").write_text(stat(pid, "claude", 1, 100))
        for i, age in enumerate(shells):
            child = pid * 100 + i
            (self.proc / str(child)).mkdir()
            (self.proc / str(child) / "stat").write_text(stat(child, "bash", pid, UPTIME - age))

    def reap(self, most):
        killed = []
        drive.gone = lambda j: False             # every fake process is alive
        out = drive.reap(most, proc=str(self.proc), now=self.now, kill=lambda pid, sig: killed.append(pid))
        return [e["session"] for e in out], killed

    def test_a_young_shell_keeps_its_session_an_old_loop_does_not(self):
        self.session("local_busy", 10, status="busy")
        self.session("local_building", 11, idle_s=7200, shells=[3600])          # a build running for an hour
        self.session("local_left_loop", 12, idle_s=7200, shells=[30 * 3600])    # a loop left running for 30 hours
        self.session("local_plain", 13, idle_s=3600)                            # idle, nothing under it
        ended, killed = self.reap(1)
        self.assertEqual(sorted(ended), ["local_left_loop", "local_plain"])
        self.assertEqual(sorted(killed), [12, 13])

    def test_one_young_shell_among_old_ones_still_protects(self):
        self.session("local_busy", 20, status="busy")
        self.session("local_mixed", 21, idle_s=9 * 3600, shells=[40 * 3600, 600])
        ended, _ = self.reap(1)
        self.assertEqual(ended, [])

    def test_waiting_and_recent_ones_are_never_ended(self):
        self.session("local_waiting", 30, status="waiting", idle_s=20 * 3600)
        self.session("local_recent", 31, idle_s=60)
        ended, _ = self.reap(0)
        self.assertEqual(ended, [])

    def test_a_refused_signal_is_said_and_counted_and_the_process_left_running(self):
        # DGO-3349, the Dell: the app's AppArmor refuses every signal to its children; reap swallowed it and ended
        # nothing for hours, silently. Now each refusal is said — and nothing goes around that boundary (D32).
        self.session("local_old", 40, idle_s=5 * 3600)
        self.session("local_older", 41, idle_s=9 * 3600)
        drive.gone = lambda j: False
        asked, no = [], []

        def refuses(pid, sig):
            asked.append((pid, sig))
            raise PermissionError(13, "Permission denied")
        out = drive.reap(0, proc=str(self.proc), now=self.now, kill=refuses, refused=no)
        self.assertEqual(out, [], "nothing ended")
        self.assertEqual(asked, [(41, 15), (40, 15)], "a SIGTERM asked, the longest idle first — and nothing else tried")
        self.assertEqual([(r["session"], r["pid"], r["error"]) for r in no],
                         [("local_older", 41, "Permission denied"), ("local_old", 40, "Permission denied")])
        self.assertTrue((self.proc / "40").exists() and (self.proc / "41").exists(), "left running")
        self.assertEqual(drive.reap(0, proc=str(self.proc), now=self.now, kill=refuses), [], "with no list: as before")


if __name__ == "__main__":
    unittest.main()
