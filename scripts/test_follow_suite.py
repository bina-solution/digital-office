#!/usr/bin/env python3
"""test_follow_suite.py — the take's own suite, run where G72 runs tests (DGO-2123).

    python3 scripts/test_follow_suite.py

scripts/test_follow.sh holds the take of every office: follow.sh takes only a green version, keeps it only while the
office stays healthy, never loses an office's own changes, and pulls a ready-made image only where it is the office's
own build. Its 329 checks ran nowhere but by hand: G72 (plane-tests-lint) runs `scripts/test_*.py`, never the shell
suites beside them. On 2026-11-20 they were run twice on a vps1 probe, and once, against the owner's rule of 11-10,
on the Dell's host (issues/the-shell-test-suites-of-scripts-run-in-no-ci-lane-the-takes-own-test-included.yaml).

The suite needs Linux's flock and timeout, and bash 4: elsewhere this says NOT RUN and fails, as a test that cannot
run must. It works in its own temp directory and plays every outside dependency of follow.sh by a stub: no engine, no
office, no network.

IN TWO HALVES, BESIDE EACH OTHER. Every check is a whole cycle of follow.sh (~1.1 s of CPU each, measured, and ~1.6 s
with the fixture's own setup: ~540 s of CPU for the file), and ~269 such cycles ran past the 900 s a lane step is
given on the line's 2-core runner (GitHub run 47698733316, 2026-12-07: PASS lines still coming at 900 s, so the suite
had simply grown past its budget). FOLLOW_SUITE_PART=1 runs the blocks up to 14, =2 the rest, and this file runs the
two AT THE SAME TIME — each has its own mktemp tree, its own stubs and its own locks, so neither can see the other —
and sums their checks: the same 329, half the wall clock, and no case weakened or skipped. A half that fails fails
this test; so does one that passes no check.

WHERE THE CI RUNS IT (GITHUB_ACTIONS), ONLY WHEN WHAT IT TESTS CHANGED SINCE THE LAST GREEN. That is follow.sh, the
lib.sh it sources, checkout-owner.sh, the suite and this file. The two halves together were measured on 2026-12-07 at
678 s beside each other (a shared 6-core box under load 3–7; ~1.1 s of CPU per cycle over ~269, 540 s of it), against
900 s for the whole file in one process — and on the line's 2-core runner each half has a core of its own.
Otherwise it says NOT RUN, naming the green it measured from (gates-hosted.yml fetches refs/green/dgo-stable beside
the checkout). It is the last GREEN, never the commit before: a red batch that broke the take, then one that leaves
the take alone, would turn green with the take untested. With no green to measure from, it runs. Run by hand, it
always runs. The rule is scripts/ci/since_green.py's, shared with the other suites that test one part of the tree.
"""
from __future__ import annotations

import importlib.util
import itertools
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = "test_follow.sh"
PARTS = ("1", "2")
# the file's ONE budget: G72 reads this line in place of its flat 900 s (plane-tests-lint.py budget(), capped at 1800),
# and the two halves share it less a minute for their start and the verdict (below). Two hosted runs on 2026-12-10
# killed the file at 900; a timed run on the Dell that day (4 cores, load 13–22, its disk the bottleneck) ran every
# one of the 329 checks by ~1200 s and was cut at its very end by the 1200 this file then kept apart from G72's.
G72_TIMEOUT_S = 1800
SUBJECTS = ("scripts/follow.sh", "scripts/lib.sh", "scripts/checkout-owner.sh", "scripts/test_follow.sh",
            "scripts/test_follow_suite.py")

need = [t for t in ("bash", "git", "flock", "timeout") if not shutil.which(t)]
bash4 = not need and subprocess.run(["bash", "-c", "[ \"${BASH_VERSINFO[0]}\" -ge 4 ]"]).returncode == 0
if need or not bash4 or not Path("/proc/self").is_dir():
    print(f"NOT RUN needs {', '.join(need) or ('bash 4' if not bash4 else '/proc')} (Linux, as the offices run)")
    sys.exit(1)

_spec = importlib.util.spec_from_file_location("since_green", HERE / "ci" / "since_green.py")
since_green = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(since_green)
since_green.or_not_run(HERE.parent, SUBJECTS)   # the rule above, one copy for every suite that asks it

began = time.monotonic()
# ONE DEADLINE FOR THE TWO HALVES TOGETHER — G72's budget for this file less a minute, not one per half. A cap is a
# guard against a hung suite, never a budget the suite's own cases may not spend: before C2 the whole file took 462 s
# on the Dell and ran past 840 on the line's runner with C2's cases — the take waiting for its writer, the stale locks,
# gc off in a cycle: one case waits for its commit on purpose.
SHARED_S = G72_TIMEOUT_S - 60
deadline = began + SHARED_S
# each half in a process group of its own, and the GROUP is what a deadline kills: a killed bash leaves its cycle, its
# git, its sleep running with the pipe open, and communicate() then waits for them — the hang this guard is for
# (measured 2026-12-10: a stand-in half killed at 2 s was read until its child's sleep ended at 5)
procs = {part: subprocess.Popen(["bash", str(HERE / SUITE)],
                                env={**os.environ, "FOLLOW_SUITE_PART": part},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                start_new_session=True)
         for part in PARTS}


def kill_half(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


outs, rcs = {}, {}
for part, proc in procs.items():
    try:
        outs[part], _ = proc.communicate(timeout=max(1.0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        kill_half(proc)
        outs[part], _ = proc.communicate()
        rcs[part] = f"timeout at the {SHARED_S} s the two halves share"
        continue
    rcs[part] = proc.returncode
for proc in procs.values():   # one half out of time does not leave the other running past the verdict
    if proc.poll() is None:
        kill_half(proc)
took = time.monotonic() - began

lines = []
for part in PARTS:
    lines += (outs[part] or "").strip().splitlines()
passed = sum(1 for line in lines if line.startswith("PASS"))
failed = []
for i, line in enumerate(lines):
    if not line.startswith("FAIL"):
        continue
    failed.append(line)
    print(f"  {SUITE}: {line}")
    # …and the cycle's last lines ok() prints under it («      | »): the reason survives this hop. Without them a run
    # on 2026-12-10 said two checks failed and not why, and the why could not be had again from the same tree elsewhere.
    for why in itertools.takewhile(lambda l: l.startswith("      | "), lines[i + 1:]):
        print(f"  {SUITE}: {why}")
bad = [f"half {p} exit {rcs[p]}" for p in PARTS if rcs[p] != 0]
for why in bad:
    print(f"  {SUITE}: {why}")
# a half that ran no check measured nothing: the file must never pass on half a suite
silent = [p for p in PARTS if not any(l.startswith(("PASS", "FAIL")) for l in (outs[p] or "").splitlines())]
for p in silent:
    print(f"  {SUITE}: half {p} passed no check (its output is empty or not a verdict)")
ok = not failed and not bad and not silent and passed > 0
print(f"{'PASS' if ok else 'FAIL'} {SUITE}: {passed} check(s) passed, {len(failed)} failed, "
      f"halves {'+'.join(str(rcs[p]) for p in PARTS)}, {took:.0f} s")
sys.exit(0 if ok else 1)
