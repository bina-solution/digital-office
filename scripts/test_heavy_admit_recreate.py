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

    #: what one admission takes here, now, against the second it takes on a quiet machine: «at once» and the holds are
    #: stretched by it (as test_heavy_queue.py; at load 100 on the HP an admission alone was over a minute, 2026-12-30)
    SLOW = 1.0

    @classmethod
    def setUpClass(cls):
        probe = cls("hold")
        probe.setUp()
        try:
            cls.SLOW = 600.0                                              # the bound of the measurement itself
            cls.SLOW = min(120.0, max(1.0, 1.5 * probe.admit("heavy_admit probe", wait_s=600)[0]))
        finally:
            probe.doCleanups()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name).resolve()
        (self.repo / "data" / ".locks").mkdir(parents=True)
        self.lock = self.repo / "data" / ".locks" / "heavy"
        self.lock.touch()

    def hold(self, who: str) -> None:
        (self.repo / "data" / ".locks" / "heavy.holder").write_text(f"{who} | pid 1 on test | since now\n")
        p = subprocess.Popen(["flock", str(self.lock), "sleep", str(30 * self.SLOW)])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        deadline = time.time() + 20 * self.SLOW
        while subprocess.run(["flock", "-n", str(self.lock), "true"]).returncode == 0 and time.time() < deadline:
            time.sleep(0.05)

    def admit(self, script: str, wait_s: int = 6) -> tuple[float, int, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DGO_", "BBOX_"))}
        env.update({"REPO_ROOT": str(self.repo), "NO_COLOR": "1", "DGO_HEAVY_WAIT": str(wait_s),
                    "DGO_HEAVY_MIN_MB": "1", "DGO_RECREATE_MIN_MB": "1", "DGO_OSRELEASE_TEST": ""})
        t = time.time()
        p = subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib.sh" >/dev/null 2>&1; {script}; echo "rc=$?"'],
                           env=env, capture_output=True, text=True, timeout=max(120, 30 * self.SLOW))
        return time.time() - t, p.returncode, p.stdout + p.stderr

    def test_a_recreate_is_admitted_at_once_while_a_gate_run_holds_the_slot(self):
        self.hold("gates: abc in /tmp/probe (pid 9)")
        took, _, out = self.admit("compose_admit up -d bina-ds")     # the real path: compose_admit says «recreate»
        self.assertLess(took, 5 * self.SLOW, out)
        self.assertIn("rc=0", out)
        self.assertIn("does not wait", out)

    def test_a_recreate_beside_a_gate_run_leaves_the_slot_the_gate_runs(self):
        # the second reader's case: the first recreate wrote ITS label over «gates: …» and exported DGO_HEAVY_HELD=1,
        # so a second recreate queued behind it and a build later in the same shell passed with no slot at all
        holder = self.repo / "data" / ".locks" / "heavy.holder"
        self.hold("gates: abc in /tmp/probe (pid 9)")
        took, _, out = self.admit('compose_admit up -d svc1; echo "held=${DGO_HEAVY_HELD:-none}"')
        self.assertLess(took, 5 * self.SLOW, out)
        self.assertIn("held=none", out)                                   # nothing in this shell claims the slot
        self.assertTrue(holder.read_text().startswith("gates:"), holder.read_text())
        took, _, out = self.admit("compose_admit up -d svc2")              # a second recreate, a new process
        self.assertLess(took, 5 * self.SLOW, out)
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

    def test_who_holds_the_slot_is_put_back_at_the_ordinary_priority(self):
        """At nice 19 beside twenty sessions a build's compose got 7 s of processor in 48 min, the slot held (DGO-3360).
        `docker` is a stand-in: what it is asked is what counts, and a pid of this shell is what it is asked about."""
        said = self.repo / "said"
        fake = f'docker() {{ echo "$@" >> "{said}"; }}; timeout() {{ shift; "$@"; }}; ' \
               f"grep() {{ case \"$*\" in *containers*) echo /containers/{'a' * 64}/ ;; *) command grep \"$@\" ;; esac; }}; "
        self.admit(f'{fake} ps() {{ echo 0; }}; heavy_admit "build: x" 1; echo "me=$$" >> "{said}"', wait_s=60)
        self.assertNotIn("renice", said.read_text(), "an ordinary priority was touched")
        said.write_text("")
        self.admit(f'{fake} ps() {{ echo " 19"; }}; heavy_admit "build: x" 1; echo "me=$$" >> "{said}"', wait_s=60)
        asked, me = said.read_text().split("me=")
        self.assertIn(f"-u 0 {'a' * 64} renice -n 0 -p {me.strip()}\n", asked)

    def test_on_the_host_itself_a_nice_command_goes_on_after_it_is_admitted(self):
        """dgo-follow.service runs `dgo run` at Nice=10 on the host, in no container, under `set -euo pipefail`: the search
        for the container's id found nothing, the pipe failed, and every update ended there without a word (DGO-4866)."""
        host = 'grep() { case "$*" in *containers*) return 1 ;; *) command grep "$@" ;; esac; }; '
        _, _, out = self.admit(f'{host} ps() {{ echo " 10"; }}; set -euo pipefail; heavy_admit "dgo run" 1; echo went-on', wait_s=60)
        self.assertIn("went-on", out)
        _, _, out = self.admit('ps() { return 1; }; set -euo pipefail; heavy_admit "dgo run" 1; echo went-on', wait_s=60)
        self.assertIn("went-on", out, "a pid that `ps` does not know")

    def test_a_dry_run_is_admitted_whatever_holds_the_slot(self):
        self.hold("build: forward-auth")
        took, _, out = self.admit("compose_admit up -d --dry-run --force-recreate bina-ds")
        self.assertLess(took, 3 * self.SLOW, out)
        self.assertIn("rc=0", out)
        took, _, out = self.admit("compose_admit --dry-run up -d bina-ds")  # the global flag, before the subcommand
        self.assertLess(took, 3 * self.SLOW, out)

    def test_a_dry_run_inside_a_run_s_command_is_a_real_run(self):
        # `run`'s words after the service are the container's command: its --dry-run is the program's, not compose's
        self.hold("build: forward-auth")
        took, _, out = self.admit("compose_admit run --rm web ./migrate --dry-run", wait_s=6)
        self.assertGreaterEqual(took, 5, out)                              # it waited for the slot like any run


if __name__ == "__main__":
    unittest.main()
