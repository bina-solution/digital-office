"""follow_suite.py — the take's own suite, scripts/test_follow.sh, in the parts G72 runs (DGO-2123, DGO-3836).

    python3 scripts/test_follow_suite.py      its parts 1 and 2, beside each other
    python3 scripts/test_follow_suite_2.py    its parts 3 and 4, beside each other
    python3 scripts/test_follow_suite_3.py    its parts 5 and 6, beside each other

Every check of test_follow.sh is a whole cycle of follow.sh (~1.1 s of CPU, ~1.6 s with the fixture's own setup), and
the suite outgrew each budget it was given in one file. First the 900 s a lane step had on the line's 2-core runner
(GitHub run 47698733316, 2026-12-07). Then the 1800 s that is G72's ceiling (G72_TIMEOUT_MAX_S), on the loaded Dell:
v0.4.3's sixth and seventh candidates read red three times with 0 failed checks, the first half cut at «the 1740 s the
two halves share» (2026-12-20, issues/g72-cuts-the-follow-suite-at-its-1800-s-ceiling-on-the-loaded-dell-the-suite-
outgrew-it-and-a-green-candidate-reads-red.yaml). The halves held 227 checks and 167, so the first alone decided it.

SIX PARTS, THREE FILES, THREE BUDGETS. test_follow.sh holds six parts (FOLLOW_SUITE_PART=1…6), cut where each takes
about the same time: each case's seconds were measured on the Dell at its standing load (load ~25 on 4 cores,
2026-12-20: 4083 s of parts in all, the longest case 3d at 476 s), and the cut that makes the longest part shortest
is 430 | 749 | 749 | 736 | 731 | 688 s. Four parts would have left each file 1.7 times its time; six leave 2.4, for
three minutes more of G72 in all. Each G72 file runs two of them AT THE SAME TIME and sums their checks — never three,
which with G72's other worker would be the Dell's four cores. The two parts cannot see each other: each has its own
mktemp tree, its own stubs and its own locks. A file has ONE budget, its own G72_TIMEOUT_S less a minute for the start
and the verdict, and only its own two parts spend it. G72 runs the three files one after the other (one directory, one
worker: plane-tests-lint.py, SEVERAL AT A TIME), so no file's clock runs while another works. Beside each budget is
what its parts took on the Dell at its standing load (G72_MEASURED). G72 reads it at the slow lane's start to say when
the runner's load puts the budget out of reach (plane-tests-lint.py --reach). No case is weakened or skipped: the six
parts are the same checks as the whole file. A part that passes no check fails its file, and so does a part of the
suite that no file runs (FILES, checked at every run).

A CUT IS A HANG'S VERDICT. When the deadline passes, each part's SESSION is killed: TERM, so the suite's EXIT trap
removes its temp tree, then KILL. Killing only the part's bash leaves its cycle, its git and its sleep running with the
pipe open, and reading the pipe then waits for them (measured 2026-12-10). Its process group is not enough either:
GNU timeout moves itself and what it runs into a group of their own, and the suite runs git under timeout. The
verdict's line then begins «still running after <s> s», G72's own words for a hang, and
G72 never runs a hang a second time alone. The seventh candidate's first attempt did run the cut file again alone,
because its line said «timeout» and not those words: 1740 s more, cut again (2026-12-20, the 05:21Z run).

THE CI RUNS IT (GITHUB_ACTIONS) ONLY WHEN WHAT IT TESTS CHANGED SINCE THE LAST GREEN. That means follow.sh, the
lib.sh it sources, checkout-owner.sh, the suite, this file and the three files that call it; the rule is
scripts/ci/since_green.py's. Run by hand, it always runs. The suite needs Linux's flock and timeout, and bash 4.
Anywhere else it says NOT RUN and exits 1, as a test that cannot run must.
"""
from __future__ import annotations

import importlib.util
import itertools
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
REPO = SCRIPTS.parent
SUITE = "test_follow.sh"
#: The parts of test_follow.sh each G72 file runs: the one place the cut is named. Every part the suite has is run by
#: exactly one file, checked at every run, because a part no file runs would be cases nobody tests.
FILES = {"test_follow_suite.py": ("1", "2"), "test_follow_suite_2.py": ("3", "4"), "test_follow_suite_3.py": ("5", "6")}
SUBJECTS = ("scripts/follow.sh", "scripts/lib.sh", "scripts/checkout-owner.sh", f"scripts/{SUITE}",
            "scripts/ci/follow_suite.py", *(f"scripts/{name}" for name in FILES))
#: A minute of a file's budget is kept for its start and its verdict; its parts share the rest.
MARGIN_S = 60


def suite_parts(text: str) -> list[str]:
    """The parts test_follow.sh has, read from its `if in_part <n>; then` lines, in their order."""
    return re.findall(r"^if in_part (\d+); then$", text, re.M)


def cut_checked(have: list[str]) -> str:
    """"" when FILES runs every part in `have` exactly once, else why not."""
    runs = [p for parts in FILES.values() for p in parts]
    if len(set(have)) != len(have) or sorted(have) != sorted(runs):
        return (f"its parts are {' '.join(have) or 'none'} and the G72 files run {' '.join(runs)} — every part must be "
                "run by exactly one file (scripts/ci/follow_suite.py FILES)")
    return ""


def verdict(parts: tuple[str, ...], lines_of: dict[str, list[str]], rcs: dict[str, object], cut: list[str],
            shared_s: int, took_of: dict[str, float]) -> tuple[bool, list[str]]:
    """(passed, the lines to print): every failed check with its reason, one line per part, and the verdict LAST.

    G72 reads only the last line, cut at 110 characters, so it opens with what decides: «still running after» for
    a cut (G72 then never runs it again alone), PASS or FAIL otherwise."""
    out: list[str] = []
    passed = failed = 0
    silent = []
    for part in parts:
        lines = lines_of[part]
        n_pass = sum(1 for line in lines if line.startswith("PASS"))
        n_fail = 0
        for i, line in enumerate(lines):
            if not line.startswith("FAIL"):
                continue
            n_fail += 1
            out.append(f"  {SUITE}: {line}")
            # …and the cycle's last lines ok() prints under it («      | »): the reason survives this hop. Without them a
            # run on 2026-12-10 said two checks failed and not why, and the why could not be had again elsewhere.
            for why in itertools.takewhile(lambda l: l.startswith("      | "), lines[i + 1:]):
                out.append(f"  {SUITE}: {why}")
        passed, failed = passed + n_pass, failed + n_fail
        if not n_pass and not n_fail:
            # a part that ran no check measured nothing: the file never passes on part of a suite
            silent.append(part)
        state = "cut" if part in cut else f"exit {rcs[part]}"
        out.append(f"  part {part}: {n_pass} check(s) passed, {n_fail} failed, {state}, {took_of[part]:.0f} s")
    for part in silent:
        out.append(f"  {SUITE}: part {part} passed no check (its output is empty or not a verdict)")
    which = "+".join(parts)
    ok = not cut and not failed and not silent and passed > 0 and all(rcs[p] == 0 for p in parts)
    if cut:
        last = (f"still running after {shared_s} s, the budget of parts {which}: part {'+'.join(cut)} cut; "
                f"{passed} check(s) passed, {failed} failed")
    else:
        last = (f"{'PASS' if ok else 'FAIL'} {SUITE} parts {which}: {passed} check(s) passed, {failed} failed, "
                + ", ".join(f"part {p} {took_of[p]:.0f} s" for p in parts))
    return ok, out + [last]


def signal_session(sid: int, sig: int) -> None:
    """Signal every process of the session `sid`, a part's own (start_new_session). Not its process group: GNU timeout
    puts itself and what it runs in a group of their own, and the suite runs git and follow.sh's waits under timeout
    (the second reader of DGO-3836). The session they keep."""
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()
            if len(fields) > 3 and fields[3] == str(sid):   # state ppid pgrp SESSION …
                os.kill(int(stat.parent.name), sig)
        except (OSError, IndexError, ValueError):
            pass   # gone between the read and the signal, or not ours to signal


def main(file: str, budget_s: int) -> int:
    """Run the parts FILES names for `file` beside each other under its budget; print the verdict; 0 when it passed."""
    name = Path(file).name
    parts = FILES.get(name)
    if parts is None:
        print(f"FAIL {SUITE}: {name} is not in scripts/ci/follow_suite.py FILES, so it runs no part")
        return 1
    need = [t for t in ("bash", "git", "flock", "timeout") if not shutil.which(t)]
    bash4 = not need and subprocess.run(["bash", "-c", "[ \"${BASH_VERSINFO[0]}\" -ge 4 ]"]).returncode == 0
    if need or not bash4 or not Path("/proc/self").is_dir():
        print(f"NOT RUN needs {', '.join(need) or ('bash 4' if not bash4 else '/proc')} (Linux, as the offices run)")
        return 1
    wrong = cut_checked(suite_parts((SCRIPTS / SUITE).read_text(encoding="utf-8")))
    if wrong:
        print(f"FAIL {SUITE}: {wrong}")
        return 1
    spec = importlib.util.spec_from_file_location("since_green", SCRIPTS / "ci" / "since_green.py")
    since_green = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(since_green)
    since_green.or_not_run(REPO, SUBJECTS)   # the rule above, one copy for every suite that asks it

    began = time.monotonic()
    shared_s = budget_s - MARGIN_S
    deadline = began + shared_s
    # each part in a session of its own, and the SESSION is what the deadline kills (the docstring)
    # errors="replace": a byte that is not UTF-8 (git's own words quoted under a FAIL) must not end the reader of its
    # part, which would leave the part unread, never cut, and blocked on a full pipe (the second reader of DGO-3836)
    procs = {part: subprocess.Popen(["bash", str(SCRIPTS / SUITE)], env={**os.environ, "FOLLOW_SUITE_PART": part},
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                    errors="replace", start_new_session=True)
             for part in parts}
    lines_of: dict[str, list[str]] = {part: [] for part in parts}
    took_of: dict[str, float] = {}

    def read(part: str) -> None:
        # line by line, so a part cut in the middle still says every check it ran
        for line in procs[part].stdout:
            lines_of[part].append(line.rstrip("\n"))
        took_of[part] = time.monotonic() - began

    readers = {part: threading.Thread(target=read, args=(part,), daemon=True) for part in parts}
    for reader in readers.values():
        reader.start()
    cut = []
    for part, reader in readers.items():
        reader.join(timeout=max(0.0, deadline - time.monotonic()))
        if reader.is_alive():
            cut.append(part)
    # TERM first: the suite's EXIT trap removes its temp tree (a KILL left it in the runner's /tmp, measured
    # 2026-12-20); then KILL, ten seconds on, for whatever of the session is still there
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for part in cut:
            signal_session(procs[part].pid, sig)
        if sig == signal.SIGTERM and cut:
            for part in cut:
                readers[part].join(timeout=10)
    rcs: dict[str, object] = {}
    for part in parts:
        readers[part].join(timeout=30)   # the session is gone, so its pipe closes
        took_of.setdefault(part, time.monotonic() - began)
        try:
            rcs[part] = procs[part].wait(timeout=30)
        except subprocess.TimeoutExpired:
            # its output ended and it did not: said so, and never left running past its verdict
            rcs[part] = "still running"
            signal_session(procs[part].pid, signal.SIGTERM)
            try:
                procs[part].wait(timeout=10)
            except subprocess.TimeoutExpired:
                signal_session(procs[part].pid, signal.SIGKILL)
    ok, out = verdict(parts, lines_of, rcs, cut, shared_s, took_of)
    print("\n".join(out))
    return 0 if ok else 1
