#!/usr/bin/env python3
"""test_work_left_tasks.py — the stop hook's Plane read asks for no `module` (DGO-3095).

`tasks list --json` fills `module` by asking each module of the project for its items: ~205 requests on the HP's DGO,
~4 min of a full core in Plane, on every stop past PLANE_TTL — and the hook never reads `module`. So its `list` passes
`--no-modules`. A CLI from before the flag (another office's, through `via`) refuses it by name on stderr with a
non-zero exit; only then the hook asks once more without it, in what is left of the same timeout, never after a
timeout. A good answer that merely quotes those words (an item's name) is an answer. `show` is asked as it was.
The CLI's own Plane read is given a ceiling below the hook's timeout (PLANE_READ_DEADLINE): it stops when the hook
gives up, and WSLENV names it, so it crosses dgo.cmd's wsl.exe from Windows.
Run beside work-left.py: `python3 test_work_left_tasks.py` (no Plane, no git: `subprocess.run` and the clock are
stand-ins).
"""
import importlib.util
import os
import subprocess
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("work_left_tasks_mod", os.path.join(HERE, "work-left.py"))
wl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wl)

FAIL = []
ROWS = '{"tasks": [{"ref": "DGO-1", "group": "started"}]}'
REFUSED = "  tasks: unknown flag --no-modules — this command takes --project …"


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def with_answers(*answers, verb=("list", "--project", "DGO")):
    """Run wl.tasks(timeout 24) against stand-in answers, one per call: (rc, stdout, stderr, seconds it takes) or an
    exception to raise. Returns (calls as (cmd, timeout, env), result or the exception)."""
    calls, left, clock = [], list(answers), [1000.0]

    def run(cmd, **kw):
        calls.append((list(cmd), kw.get("timeout"), kw.get("env")))
        a = left.pop(0)
        if isinstance(a, BaseException):
            raise a
        clock[0] += a[3]
        return subprocess.CompletedProcess(cmd, a[0], a[1], a[2])
    real_run, real_time = wl.subprocess.run, wl.time
    wl.subprocess.run = run
    wl.time = types.SimpleNamespace(monotonic=lambda: clock[0], time=time.time, sleep=time.sleep)
    try:
        return calls, wl.tasks("/repo", 24, *verb)
    except BaseException as e:      # noqa: BLE001 — what the hook's caller would see
        return calls, e
    finally:
        wl.subprocess.run, wl.time = real_run, real_time


calls, got = with_answers((0, ROWS, "", 3))
check(len(calls) == 1 and calls[0][0][-2:] == ["--no-modules", "--json"],
      f"list asks with --no-modules, once ({[c[0][-3:] for c in calls]})")
check(got == [{"ref": "DGO-1", "group": "started"}], f"its rows are the answer ({got!r})")

calls, got = with_answers((1, "", REFUSED, 4), (0, ROWS, "", 3))
check(len(calls) == 2 and "--no-modules" in calls[0][0] and "--no-modules" not in calls[1][0]
      and calls[1][0][-1] == "--json",
      f"a CLI that refuses the flag by name is asked once more without it ({[c[0][-3:] for c in calls]})")
check(got == [{"ref": "DGO-1", "group": "started"}], "and its rows are the answer")
check(len(calls) == 2 and calls[1][1] == 20 and calls[1][2] == wl.guest_env(20) != wl.guest_env(24),
      f"…in what is left of the same 24 s: 20 s, the guest's limit from 20 ({calls[1][1] if len(calls) > 1 else None})")

calls, got = with_answers((1, "", REFUSED, 23))
check(len(calls) == 1 and isinstance(got, subprocess.TimeoutExpired),
      f"a refusal that took the budget is not asked again ({len(calls)} call(s), {type(got).__name__})")

quoted = '{"tasks": [{"ref": "DGO-2", "name": "vps1 says unknown flag --no-modules", "group": "started"}]}'
calls, got = with_answers((0, quoted, "", 3))
check(len(calls) == 1 and isinstance(got, list) and got and got[0]["ref"] == "DGO-2",
      f"a good answer that quotes the refusal's words is an answer, asked once ({len(calls)} call(s))")

calls, got = with_answers(subprocess.TimeoutExpired("dgo", 24), (0, ROWS, "", 3))
check(len(calls) == 1 and isinstance(got, subprocess.TimeoutExpired),
      f"a timeout is not asked again: the stop does not wait twice ({len(calls)} call(s), {type(got).__name__})")

calls, got = with_answers((1, "", "[project-pln] Plane is away", 2))
check(len(calls) == 1 and isinstance(got, ValueError), f"any other failure is the hook's as before ({len(calls)} call(s))")

calls, got = with_answers((0, ROWS, "", 1), verb=("show", "DGO-1", "--body"))
check(len(calls) == 1 and "--no-modules" not in calls[0][0], "show is asked as it was")

calls, got = with_answers((0, ROWS, "", 3))
ceiling = (calls[0][2] or {}).get("PLANE_READ_DEADLINE") if calls else None
check(ceiling == "20",
      f"the CLI's Plane read stops before the hook gives up: PLANE_READ_DEADLINE 20 of 24 s ({ceiling})")
named = []
for before in ("USERPROFILE/p", "USERPROFILE/p:PLANE_READ_DEADLINE"):
    os.environ["WSLENV"] = before
    try:
        named.append(wl.guest_env(24).get("WSLENV", "").split(":"))
    finally:
        del os.environ["WSLENV"]
check(named == [["USERPROFILE/p", "PLANE_READ_DEADLINE"]] * 2,
      f"…and it crosses into WSL from Windows: WSLENV names it, once, beside what it named ({named})")

print(f"{'OK' if not FAIL else 'FAILED'}: {len(FAIL)} failure(s)")
sys.exit(1 if FAIL else 0)
