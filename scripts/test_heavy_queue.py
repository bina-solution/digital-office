#!/usr/bin/env python3
"""test_heavy_queue.py — the heavy slot's line: a freed slot goes to the oldest live waiter (DGO-3666).

    python3 scripts/test_heavy_queue.py

WHY. 2026-12-18 on the HP: `dgo update console` waited for the heavy slot behind a gate run (heavy-hold.sh, «gates:
…»). That run ended at ~05:16Z, and the same session's NEXT gate run took the slot within heavy_admit's 10 s poll; the
update was still waiting 28 minutes in. A waiter had no place in a line: whoever took the lock first after a release
won, and a holder that releases and takes again always does.

Every case runs on a slot of the test's own (a temporary REPO_ROOT and HEAVY_LOCKS), through the two doors into the slot
— lib.sh heavy_admit and scripts/ops/heavy-hold.sh — never on the office's:
  * holder A, a waiting build W, then the next gate run G (heavy-hold.sh) started when A ends: W gets the slot at A's
    release and G after W — and the same with a build B (heavy_admit) in G's place;
  * two waiters: the older goes first even when the younger polls more often;
  * a waiter killed while it waits holds nobody (its pid is dead); a ticket from another pid namespace counts by its
    beat alone — fresh, it holds a build back; stale, it holds nobody;
  * a free slot with a live waiter in line: the follow cycle's own job (DGO_HEAVY_FIRST) and a job smaller than a
    build are admitted at once, as heavy.first never holds them; a build is held, and its waiting line names the line;
  * a gate run in line before a build goes first; a recreate beside a gate run's hold still does not wait (DGO-3146);
    a waiter that cannot write a ticket (a read-only line) waits as before there was a line.
"""
from __future__ import annotations

import importlib.util
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
HH = REPO / "scripts" / "ops" / "heavy-hold.sh"


class HeavyQueue(unittest.TestCase):

    #: every time here is a quiet machine's, where a job is admitted in about a second. At load 100 on the HP one took over
    #: 30, and eleven cases of twelve failed before the first job had the slot (2026-12-30): what an admission takes here,
    #: now, stretches the holds and the waits alike. How often a waiter looks is not stretched: it is what is compared.
    SLOW = 1.0

    @classmethod
    def setUpClass(cls):
        probe = cls("env")
        probe.setUp()
        try:
            t = time.time()
            subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib.sh" >/dev/null 2>&1; heavy_admit probe'],
                           env=probe.env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
            cls.SLOW = min(30.0, max(1.0, 1.5 * (time.time() - t)))
        finally:
            probe.doCleanups()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = pathlib.Path(self.tmp.name).resolve()
        self.locks = self.repo / "data" / ".locks"
        self.locks.mkdir(parents=True)
        (self.locks / "heavy").touch()
        self.events = self.repo / "events"
        self.events.touch()

    # ── jobs ────────────────────────────────────────────────────────────────────────────────────────────────────────
    def env(self, **extra: str) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("DGO_", "BBOX_", "HEAVY_"))}
        env.update({"REPO_ROOT": str(self.repo), "NO_COLOR": "1", "DGO_HEAVY_WAIT": str(int(60 * self.SLOW)), "DGO_HEAVY_MIN_MB": "1",
                    "DGO_HEAVY_HOST_MIN_MB": "0", "DGO_HEAVY_POLL_S": "1", "DGO_OSRELEASE_TEST": "",
                    "HEAVY_LOCKS": str(self.locks), "HEAVY_HOLD_PIDFILE": str(self.repo / "hold.pid"),
                    "HEAVY_HOLD_POLL_S": "1", "HEAVY_HOLD_MAX_S": str(int(120 * self.SLOW)),
                    "HEAVY_QUEUE_FRESH_S": str(int(45 * self.SLOW))})
        env.update(extra)
        return env

    def run_bg(self, name: str, script: str, **extra: str) -> subprocess.Popen:
        err = open(self.repo / f"{name}.err", "w")
        self.addCleanup(err.close)
        p = subprocess.Popen(["bash", "-c", f'. "{REPO}/scripts/lib.sh" >/dev/null 2>&1; {script}'],
                             env=self.env(**extra), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                             start_new_session=True)
        self.addCleanup(self.end, p)
        # reaped the moment it ends, as a gate run's parent reaps it: a holder ends with its HEAVY_HOLD_WHILE process,
        # and `kill -0` answers yes for a zombie — an unreaped job would hold the slot until the test ends
        threading.Thread(target=p.wait, daemon=True).start()
        return p

    def admit(self, name: str, hold_s: float, need: str = "", **extra: str) -> subprocess.Popen:
        """heavy_admit as a job: «<name> <time>» in the events file once admitted, then it holds the slot hold_s."""
        return self.run_bg(name, f'heavy_admit "build {name}" {need} || exit 9; '
                                 f'echo "{name} $(date +%s.%N)" >> "{self.events}"; sleep {hold_s * self.SLOW}', **extra)

    def gate_run(self, name: str, hold_s: float) -> subprocess.Popen:
        """A gate run's hold (heavy-hold.sh start, as gates-lock.sh and run-gates.py take it): its holder lives while
        this job does (HEAVY_HOLD_WHILE)."""
        return self.run_bg(name, f'HEAVY_HOLD_WHILE=$$ bash "{HH}" start "gates: {name}" {int(60 * self.SLOW)} || exit 9; '
                                 f'echo "{name} $(date +%s.%N)" >> "{self.events}"; sleep {hold_s * self.SLOW}')

    @staticmethod
    def end(p: subprocess.Popen) -> None:
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        p.wait()

    def admitted(self) -> dict[str, float]:
        out = {}
        for line in self.events.read_text().splitlines():
            name, _, t = line.partition(" ")
            out.setdefault(name, float(t))
        return out

    def wait_for(self, names: list[str], timeout: float) -> dict[str, float]:
        # four times over: what is waited for ends the wait, and a load that rises since setUpClass is no finding. A
        # job held by a ticket it should pass would be held 45 (the ticket's own life), still past the longest of these
        deadline = time.time() + min(4 * timeout, max(timeout, 40)) * self.SLOW
        while time.time() < deadline:
            got = self.admitted()
            if all(n in got for n in names):
                return got
            time.sleep(0.1)
        return self.admitted()

    def err(self, name: str) -> str:
        return (self.repo / f"{name}.err").read_text()

    def in_line(self, n: int = 1, timeout: float = 10) -> None:
        """Until n tickets are in the line (heavy.queue), or the timeout — on a tree without a line, the timeout."""
        q = self.locks / "heavy.queue"
        deadline = time.time() + timeout * self.SLOW
        while time.time() < deadline:
            if q.is_dir() and len([t for t in q.iterdir() if not t.name.startswith(".")]) >= n:
                return
            time.sleep(0.1)

    def plant(self, beat_age_s: int, ns: str, pid: int) -> None:
        """A ticket as heavy-queue.sh writes one: heavy.queue/<arrival ns>.<pid>, «<beat> <pid ns> <pid> <label>»."""
        q = self.locks / "heavy.queue"
        q.mkdir(exist_ok=True)
        now = int(time.time())
        (q / f"{(now - 300) * 10**9}.{pid}").write_text(f"{now - beat_age_s} {ns} {pid} a waiter elsewhere\n")

    # ── the measured case ───────────────────────────────────────────────────────────────────────────────────────────
    def back_to_back(self, nxt) -> None:
        a = self.admit("A", 3)
        self.assertIn("A", self.wait_for(["A"], 15), self.err("A"))
        self.admit("W", 2, DGO_HEAVY_POLL_S="4")        # it looks every 4 s, the next holder every second: a race is
        self.in_line(1, timeout=3)                      # the next holder's, only the line gives the slot to W
        a.wait()
        released = time.time()
        nxt()
        got = self.wait_for(["W", "N"], 40)
        self.assertIn("W", got, f"the waiter never got the slot\nW: {self.err('W')}\nN: {self.err('N')}")
        self.assertIn("N", got, f"the next holder never got the slot\nN: {self.err('N')}")
        self.assertLess(got["W"], got["N"], "the next holder took the slot the waiter waited for")
        # at its first look after the release (every 4 s) — the next holder holds 12 s, so a waiter it went before is
        # past this bound by far; the slack is the admission's own steps after the lock (the readiness rule, its note)
        self.assertLess(got["W"] - released, 8 * self.SLOW, "the waiter did not get the slot at the first release")

    def test_a_waiter_goes_before_the_next_gate_run_that_starts_when_the_last_ends(self):
        self.back_to_back(lambda: self.gate_run("N", 12))

    def test_a_waiter_goes_before_the_next_build_that_starts_when_the_last_ends(self):
        self.back_to_back(lambda: self.admit("N", 12))

    def test_two_waiters_go_in_the_order_they_came(self):
        a = self.admit("A", 4)
        self.assertIn("A", self.wait_for(["A"], 15))
        self.admit("W1", 1, DGO_HEAVY_POLL_S="8")      # the older looks less often…
        self.in_line(1, timeout=3)
        self.admit("W2", 1)                             # …than the younger, every second: a race is W2's
        self.in_line(2, timeout=3)
        a.wait()
        got = self.wait_for(["W1", "W2"], 40)
        self.assertIn("W1", got, self.err("W1"))
        self.assertIn("W2", got, self.err("W2"))
        self.assertLess(got["W1"], got["W2"], "the younger waiter went first")

    def test_a_gate_run_that_came_first_goes_before_a_build(self):
        # the line runs both ways across the two doors: a holder in line before a build goes first
        a = self.admit("A", 3)
        self.assertIn("A", self.wait_for(["A"], 15))
        self.gate_run("G", 2)
        self.in_line(1, timeout=8)
        self.admit("B", 1)
        a.wait()
        got = self.wait_for(["G", "B"], 30)
        self.assertIn("G", got, self.err("G"))
        self.assertIn("B", got, self.err("B"))
        self.assertLess(got["G"], got["B"], "the build went before the gate run that came first")

    # ── a line that holds nobody it should not ──────────────────────────────────────────────────────────────────────
    def test_a_job_the_line_puts_first_goes_before_one_that_came_earlier(self):
        """DGO-4016: a version's proof lost the slot to a cleanup that had come first. HEAVY_QUEUE_FIRST stands it ahead
        of every ordinary waiter — never ahead of the job that holds the slot."""
        a = self.admit("a", 120)
        self.wait_for(["a"], 30)
        self.admit("early", 1)
        self.in_line(1, 30)
        self.run_bg("proof", f'HEAVY_QUEUE_FIRST=1 HEAVY_HOLD_WHILE=$$ bash "{HH}" start "ci gates-hosted" {int(60 * self.SLOW)} || exit 9; '
                             f'echo "proof $(date +%s.%N)" >> "{self.events}"; sleep 1')
        self.in_line(2, 30)
        self.assertEqual(set(self.admitted()), {"a"}, "the job that holds the slot keeps it")
        self.end(a)
        got = self.wait_for(["early", "proof"], 40)
        self.assertEqual(set(got), {"a", "early", "proof"}, self.err("proof") + self.err("early"))
        self.assertLess(got["proof"], got["early"])

    def test_a_recreate_goes_before_a_build_that_came_before_it(self):
        """A built image's swap takes seconds: it does not stand behind the builds already in line (DGO-3360)."""
        a = self.admit("A", 6)
        self.assertIn("A", self.wait_for(["A"], 30))
        self.admit("B", 1)                              # it looks every second…
        self.in_line(1, timeout=15)
        self.admit("R", 1, "1 recreate", DGO_HEAVY_POLL_S="4")      # …the recreate every four: a race is the build's
        self.in_line(2, timeout=15)
        a.wait()
        got = self.wait_for(["R", "B"], 60)
        self.assertIn("R", got, self.err("R"))
        self.assertIn("B", got, self.err("B"))
        self.assertLess(got["R"], got["B"], "the swap stood behind the build")

    def test_a_head_start_passes_who_came_within_it_and_nobody_older(self):
        """DGO-3654: a CI job at its door holds the machine's only runner while it waits. HEAVY_QUEUE_AHEAD_S stands it
        ahead of who came within those seconds; who has waited longer keeps its turn. A value that is no number, or is
        more than a day, changes nothing."""
        q = self.locks / "heavy.queue"
        lib = REPO / "scripts" / "ops" / "heavy-queue.sh"

        def join(ahead: str) -> str:
            r = subprocess.run(["bash", "-c", f'. "{lib}"; t="$(heavy_queue_join "{self.locks}" $$ ci)" || exit 9; '
                                              f'heavy_queue_ahead "{self.locks}" "$t"; rm -f "$t"'],
                               env=self.env(HEAVY_QUEUE_AHEAD_S=ahead), capture_output=True, text=True, timeout=20)
            self.assertEqual(r.stderr, "")
            return r.stdout.strip()

        self.plant(0, "pid:[1]", 7)                     # a waiter elsewhere that came 300 s ago, and still beats
        self.assertEqual(len(list(q.iterdir())), 1)
        self.assertEqual(join(""), "1 a waiter elsewhere", "with no head start it is behind who came before it")
        self.assertEqual(join("1800"), "", "the waiter came within the head start")
        self.assertEqual(join("0100"), "1 a waiter elsewhere", "who has waited longer than the head start was passed")
        for odd in ("soon", "-1800", "99999", "1800000"):
            self.assertEqual(join(odd), "1 a waiter elsewhere", odd)

    def test_a_waiter_killed_while_it_waits_holds_nobody(self):
        a = self.admit("A", 3)
        self.assertIn("A", self.wait_for(["A"], 15))
        w = self.admit("W", 1)
        self.in_line(1, timeout=3)
        self.end(w)                                     # kill -9: no word, its ticket stays behind
        a.wait()
        self.admit("B", 1)
        got = self.wait_for(["B"], 6)
        self.assertIn("B", got, f"a dead waiter's ticket held the slot\n{self.err('B')}")

    def test_a_ticket_from_another_pid_namespace_counts_by_its_beat(self):
        self.plant(int(100 * self.SLOW), "pid:[1]", 999999)              # stale: nobody's
        self.admit("B", 1)
        self.assertIn("B", self.wait_for(["B"], 6), f"a stale ticket held the slot\n{self.err('B')}")
        self.events.write_text("")
        self.plant(0, "pid:[1]", 999998)                # fresh, its pid unknowable from here: it waits, in line
        self.admit("C", 1, DGO_HEAVY_WAIT="3")
        time.sleep(5 * self.SLOW)
        self.assertNotIn("C", self.admitted(), "a fresh ticket from another namespace was passed over")
        self.assertIn("in line", self.err("C"))

    def test_a_recreate_beside_a_gate_run_still_does_not_wait_with_a_line(self):
        # DGO-3146 unchanged: a recreate is admitted beside a gate run's hold, whoever waits in line
        self.gate_run("G", 20)
        self.assertIn("G", self.wait_for(["G"], 15), self.err("G"))
        self.plant(0, "pid:[1]", 999997)
        self.run_bg("R", f'compose_admit up -d svc && echo "R $(date +%s.%N)" >> "{self.events}"',
                    DGO_RECREATE_MIN_MB="1")
        self.assertIn("R", self.wait_for(["R"], 6), self.err("R"))
        self.assertIn("does not wait", self.err("R"))

    def test_a_waiter_that_cannot_keep_a_place_waits_as_before_there_was_a_line(self):
        # a line it cannot write (a read-only directory): it does not defer to every ticket, those after it too
        self.plant(0, "pid:[1]", 999996)
        q = self.locks / "heavy.queue"
        q.chmod(0o555)
        self.addCleanup(q.chmod, 0o755)
        if os.access(q, os.W_OK):
            self.skipTest("this user writes a 0555 directory (root): no read-only line to make")
        self.admit("B", 0, DGO_HEAVY_WAIT=str(int(20 * self.SLOW)))
        self.assertIn("B", self.wait_for(["B"], 6), f"it waited behind a line it could not join\n{self.err('B')}")

    def test_a_free_slot_with_a_waiter_in_line(self):
        a = self.admit("A", 120)
        self.assertIn("A", self.wait_for(["A"], 30))
        self.plant(0, "pid:[1]", 999995)                # a waiter in line that does not look: only its place counts
        self.end(a)
        time.sleep(0.5)
        # the follow cycle's own job goes first (heavy.first's rule, unchanged)…
        self.admit("F", 0, DGO_HEAVY_FIRST="1")
        self.assertIn("F", self.wait_for(["F"], 4), f"the follow cycle's job waited in line\n{self.err('F')}")
        # …and a job smaller than a build is never held for one…
        self.admit("S", 0, need="1", DGO_HEAVY_MIN_MB="2")
        self.assertIn("S", self.wait_for(["S"], 4), f"a small job waited in line\n{self.err('S')}")
        # …but a build waits its turn, and says where it stands
        self.admit("B", 0, DGO_HEAVY_WAIT="3")
        time.sleep(5 * self.SLOW)
        self.assertNotIn("B", self.admitted(), "a build passed the waiter in line")
        self.assertIn("in line", self.err("B"))
        self.assertIn("a waiter elsewhere", self.err("B"))


#: What this suite tests, for the CI's «changed since the last green» (scripts/ci/since_green.py): ~40 s of G72's one
#: `scripts/` worker. heavy_admit (lib.sh) asks the readiness rule, which reads the thresholds.
SUBJECTS = ("scripts/test_heavy_queue.py", "scripts/lib.sh", "scripts/ops/heavy-queue.sh", "scripts/ops/heavy-hold.sh",
            "scripts/ops/heavy-ready.sh", "scripts/ops/admission-thresholds.sh")

if __name__ == "__main__":
    _spec = importlib.util.spec_from_file_location("since_green", REPO / "scripts" / "ci" / "since_green.py")
    since_green = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(since_green)
    since_green.or_not_run(REPO, SUBJECTS)
    unittest.main(verbosity=2) if sys.argv[1:] else unittest.main(verbosity=2, argv=[sys.argv[0]])
