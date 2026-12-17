#!/usr/bin/env python3
"""test_heavy_admit_recreate.py — a recreate never queues behind a GATE run's hold of the heavy slot (DGO-3146).

    python3 scripts/test_heavy_admit_recreate.py

WHY. Since 29cf2f501 a gate run holds the office's one heavy slot for its whole 37–90 min, to keep builds off its box.
compose_admit sent every recreate (`up`, `create`, `run`, `restart`, a `--dry-run` too) through that slot, so on
2026-12-10 a seconds-long `dc up -d --dry-run --force-recreate bina-ds` waited 17 min behind a slow gate probe.

What is held, on a slot of the test's own (a temporary REPO_ROOT whose data/.locks/heavy a background flock holds):
  * a gate run holds it («gates: …» in heavy.holder): a recreate is admitted at once, and says why;
  * a build holds it («build: …»): a recreate still waits (here, until the test's short DGO_HEAVY_WAIT ends it);
  * a build of its own (the build floor) waits behind a gate run as before;
  * `compose_admit up -d --dry-run …` returns at once whatever holds the slot.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]


class RecreateBehindGates(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name).resolve()
        (self.repo / "data" / ".locks").mkdir(parents=True)
        self.lock = self.repo / "data" / ".locks" / "heavy"
        self.lock.touch()

    def hold(self, who: str) -> None:
        (self.repo / "data" / ".locks" / "heavy.holder").write_text(f"{who} | pid 1 on test | since now\n")
        p = subprocess.Popen(["flock", str(self.lock), "sleep", "30"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        deadline = time.time() + 20
        while subprocess.run(["flock", "-n", str(self.lock), "true"]).returncode == 0 and time.time() < deadline:
            time.sleep(0.05)

    def admit(self, script: str, wait_s: int = 6) -> tuple[float, int, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DGO_", "BBOX_"))}
        env.update({"REPO_ROOT": str(self.repo), "NO_COLOR": "1", "DGO_HEAVY_WAIT": str(wait_s),
                    "DGO_HEAVY_MIN_MB": "1", "DGO_RECREATE_MIN_MB": "1", "DGO_OSRELEASE_TEST": ""})
        t = time.time()
        p = subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib.sh" >/dev/null 2>&1; {script}; echo "rc=$?"'],
                           env=env, capture_output=True, text=True, timeout=120)
        return time.time() - t, p.returncode, p.stdout + p.stderr

    def test_a_recreate_is_admitted_at_once_while_a_gate_run_holds_the_slot(self):
        self.hold("gates: abc in /tmp/probe (pid 9)")
        took, _, out = self.admit("compose_admit up -d bina-ds")     # the real path: compose_admit says «recreate»
        self.assertLess(took, 5, out)
        self.assertIn("rc=0", out)
        self.assertIn("does not wait", out)

    def test_a_recreate_beside_a_gate_run_leaves_the_slot_the_gate_runs(self):
        # the second reader's case: the first recreate wrote ITS label over «gates: …» and exported DGO_HEAVY_HELD=1,
        # so a second recreate queued behind it and a build later in the same shell passed with no slot at all
        holder = self.repo / "data" / ".locks" / "heavy.holder"
        self.hold("gates: abc in /tmp/probe (pid 9)")
        took, _, out = self.admit('compose_admit up -d svc1; echo "held=${DGO_HEAVY_HELD:-none}"')
        self.assertLess(took, 5, out)
        self.assertIn("held=none", out)                                   # nothing in this shell claims the slot
        self.assertTrue(holder.read_text().startswith("gates:"), holder.read_text())
        took, _, out = self.admit("compose_admit up -d svc2")              # a second recreate, a new process
        self.assertLess(took, 5, out)
        self.assertIn("does not wait", out)
        took, _, out = self.admit('compose_admit up -d svc3; heavy_admit "compose build web"', wait_s=6)
        self.assertGreaterEqual(took, 5, out)                              # the build in the same shell still waits

    def test_a_recreate_still_waits_while_a_build_holds_it(self):
        self.hold("build: forward-auth")
        took, rc, out = self.admit("compose_admit up -d bina-ds", wait_s=6)
        self.assertGreaterEqual(took, 5, out)                 # it waited for the slot to its limit
        self.assertNotIn("does not wait", out)
        self.assertTrue(rc != 0 or "rc=0" not in out, out)    # the limit ends it with the holder named

    def test_a_build_still_waits_behind_a_gate_run(self):
        self.hold("gates: abc in /tmp/probe (pid 9)")
        took, _, out = self.admit('heavy_admit "compose build web"', wait_s=6)
        self.assertGreaterEqual(took, 5, out)
        self.assertNotIn("does not wait", out)

    def test_a_dry_run_is_admitted_whatever_holds_the_slot(self):
        self.hold("build: forward-auth")
        took, _, out = self.admit("compose_admit up -d --dry-run --force-recreate bina-ds")
        self.assertLess(took, 3, out)
        self.assertIn("rc=0", out)
        took, _, out = self.admit("compose_admit --dry-run up -d bina-ds")  # the global flag, before the subcommand
        self.assertLess(took, 3, out)

    def test_a_dry_run_inside_a_run_s_command_is_a_real_run(self):
        # `run`'s words after the service are the container's command: its --dry-run is the program's, not compose's
        self.hold("build: forward-auth")
        took, _, out = self.admit("compose_admit run --rm web ./migrate --dry-run", wait_s=6)
        self.assertGreaterEqual(took, 5, out)                              # it waited for the slot like any run


if __name__ == "__main__":
    unittest.main()
