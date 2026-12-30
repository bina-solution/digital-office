#!/usr/bin/env python3
"""plane-tests-lint — gate G72: a test that lives beside a plane or an app is RUN by the gate suite.

    python3 scripts/refactor/plane-tests-lint.py              # run them; exit 1 if one fails
    python3 scripts/refactor/plane-tests-lint.py --strict     # …and if one could not be run here
    python3 scripts/refactor/plane-tests-lint.py --in-images  # …on an office: in its own app's image
    python3 scripts/refactor/plane-tests-lint.py --reach      # the runner's load, and each measured budget's reach
    python3 scripts/refactor/plane-tests-lint.py --self-test

WHY THIS EXISTS. The planes keep their unit tests beside their code — `platform/manager/test_*.py`,
`platform-base/<plane>/test_*` — and what those tests hold are DECISIONS no running stack can be
made to show on demand: when the sign-in hook restarts the server and when it must not, what the
readiness probe calls "served", what a bring-up refuses, whether a machine has room for an app.
On 2026-10-06 there were ten such files and ci-verify.yml ran three of them (G14, G16, G17). The
other seven ran when their author remembered to — which is the state `GATES.md` calls
documentation: "A gate that runs nowhere". One of them had been passing only inside its own
container ever since it was written (it ran a hook from `/repo`), and nobody could have known.

THE APPS, TOO (2026-10-07). An app keeps the same kind of file — `apps/<app>/test_*`, one directory
below it (`tests/`, `mailapi/`), and the self-checks in its `tools/`. Twenty-one of them, and one was a
step in ci-verify.yml; the other twenty ran when somebody remembered. `apps/git/tools/ui-selfcheck.mjs`
is why they are here: it holds the rule "the first paint never says CONNECTED before a credential is
probed", and a header reworded that very day broke it — found only because the file was run by hand.

AND THE SELF-TESTS (2026-10-07, later). `platform/manager/catalog_selftest.py` — twenty-two refusals
of the signed catalog: a forged index, a wrong hash, an app claiming another's route — and
`apps/dgo-extend/tests/connect-selftest.mjs` (the pairing offer's format) were run by nothing at
all. They are discovered by where they sit: beside the compiler, and in an app's `tests/`. NOT by
name alone, on purpose: `apps/git/selftest.py` creates and deletes a repository on the owner's
real account, and `platform-base/data-management/selftest_sweep.py` needs its running service —
a gate that ran every file called "selftest" would have run those.

AND THE MAP'S OWN TOOLS (2026-10-09). `scripts/ui-coverage/test_guards.py` — eleven guards that keep
the UI inventory's denominator from shrinking in silence — had been run by nothing since it was
written, and the rule every photograph waits for (`drawn.py`: when a screen has said what it has to
say, and when it took too long) arrived the same way: the only gate that noticed the new file was
the one that reads its encoding. A tool that decides what the maps may call a screen is a plane's
decision in everything but its directory; `scripts/ui-coverage/test_*` is discovered with the rest.

WHAT IT DOES. Every `test_*.py` / `test_*.sh` / `test_*.mjs` directly inside `platform/manager`, a
`platform-base/<plane>` directory, an `apps/<app>` directory or one directory below it, or
`scripts/ui-coverage` — and every
`*selfcheck*` in an app's `tools/`, every `*selftest*` beside the compiler or in an app's `tests/` —
is run with the interpreter its name asks for, from the repo root:
a `.py` with top-level `def test_…` and no `__main__` block through pytest, any other `.py` as a
script, `.sh` through bash, `.mjs` through node. Every one of them, here: until 2026-11-25 a test that
ci-verify.yml names as a step of its own was left out as «run there», and ci-verify.yml runs on no push of a
branch anyone pushes since 2026-08-04 (its `push:` names the retired ones) — six tests, the vault's keys and the
connections broker among them, ran nowhere for four months (DGO-2511).

THREE OUTCOMES, AND NONE OF THEM IS SILENT:
  PASS      it ran and exited 0;
  FAIL      it ran and did not — the gate exits 1;
  NOT RUN   it could not be run on THIS machine: it imports a package only its own image has
            (`fastapi`, `requests`), or its interpreter is missing (node, bash, pytest). Named, with
            what it needs. That is not a pass, and under `--strict` it is a failure; without it the
            gate still exits 0, because a lane that has no node is not a lane with a broken dock.

IN ITS OWN IMAGE (`--in-images`, 2026-10-07). Sixteen of the forty-six could not be run where the
gate runs — the console's, the mail backend's, data-management's, apitools' — and no lane ran them
in the image that has their packages either: the mail backend's `thread(bodies=false)` was a 500
with a test file sitting next to it. On an office, a test this machine cannot run is run in the
image its app is built into: a throwaway container, no network, the checkout's tracked files
unpacked over the image's own in its working directory (a copy inside the container: a test may
write a log beside its code, and nothing reaches the checkout). Which image is asked of the
office's compiled project (the directory each service builds from), never of a list. The images carry no pytest, and a test
is not a reason to ship one: this interpreter's own is lent to the container, at the END of its
module path, so every package the image has stays the image's. What still cannot run is named with
why: its app is not part of this office, its image is not on this engine, it is not a unit test
at all (it asked for a service on the loopback, and a container with no network has none), or it
says so itself there too (a line `NOT RUN <why>`, read as it is read here).
`run-gates.py --live` — `dgo baseline`'s live lane — runs the gate this way.

SEVERAL AT A TIME (`G72_JOBS=<n>`, DGO-2123). Run one after another, the 457 tests took 996 s of the version's
proof — 61% of every gates job (measured on the Dell, 2026-11-19: context/private/docs/CICD 2026-11/tables.md §8), mostly
an interpreter starting 457 times. With G72_JOBS above 1 the tests run that many at a time, a DIRECTORY's tests always
one after another in one worker (tests beside one plane share its fixtures, files and ports far more often than two
apps' tests do). A test that FAILS beside the others is run again ALONE: its verdict is that run's, and when it passes
alone it is NAMED, on its line and in the summary — a test that shares something with another is a fault to fix, not
a red line. Unset (or 1) is the old order, one at a time; `--in-images` always is. Each line carries its seconds, and
the slowest ten are said before the verdict.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO = pathlib.Path(__file__).resolve().parents[2]
# What each test READS, recorded when G72_TRACE_DIR names a folder (DGO-2582, plans/ci-wheel.yaml wci-204): a Python
# test — and every Python child of a shell test — runs with this folder first on PYTHONPATH, whose sitecustomize writes
# what the interpreter opened, listed and imported; at the end the passing tests' reads go to <dir>/record.json. Off,
# nothing of a run changes.
TRACER = REPO / "scripts" / "ci" / "trace"


def trace_slug(rel: str) -> str:
    """A test's path as a file name of its own."""
    return rel.replace("/", "__")


def record_verdicts(results: dict, repo: pathlib.Path, trace_dir: str) -> pathlib.Path:
    """Every test's verdict and seconds, beside the record: {test: [verdict, seconds]}. The selector's shadow reads the
    reds here (scripts/ci/g72-shadow.sh): the slow lane's log shows a failing gate's last eight lines, and this gate
    names its last five failures, so a run with fifteen reds showed four (the Dell's probe of 2026-12-10)."""
    out = pathlib.Path(trace_dir) / "results.json"
    out.write_text(json.dumps({t.relative_to(repo).as_posix(): [v[0], round(v[2], 1)] for t, v in results.items()},
                              indent=0, sort_keys=True) + "\n", encoding="utf-8")
    return out


def record_reads(results: dict, repo: pathlib.Path, trace_dir: str) -> pathlib.Path | None:
    """Turns the traces of the tests that PASSED into one record, in the shape of the Go track's (apps/ci/core GoInputs):
    {"module": "g72", "head", "env", "packages": {test: {"head", "files", "dirs", "absent"}}, "unheld": {test: why}}.
    A folder listed, or the fixed part of a pattern globbed, is a listing; a file opened, a module imported (its
    source, when Python read the cached .pyc) or a file whose existence was asked (os.stat) under the checkout is a
    file; a path asked that was not there is absent (the test runs once something appears under it); a folder whose
    existence alone was asked is a listing, unless something it read lies in it; the test itself is always one of its
    own files. A test with no trace (no Python ran) is left out: the record does not hold it, and it runs. So is one
    with a trace that is not whole (a process killed before its exit handlers, a file that cannot be read, a Python it
    started that left none, a Python before 3.11), and one that started a program the tracer cannot follow (bash,
    node, git — not a Python that inherits it) in the checkout, with the checkout in its arguments or in what the
    test set in its environment, or below a Python it handed the checkout: what that program read is nowhere, and it
    runs ("unheld", with why)."""
    root = os.path.realpath(repo)
    try:
        head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              timeout=60).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        head = ""
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        return None

    def inside(p: str) -> str | None:
        real = os.path.realpath(p)
        if real == root:
            return "."
        if real.startswith(root + os.sep):
            return pathlib.PurePath(os.path.relpath(real, root)).as_posix()
        return None

    def source(p: str) -> str:
        """A module's .pyc under __pycache__ is its source's read: git sees the source change, never the cache."""
        if f"{os.sep}__pycache__{os.sep}" in p and p.endswith(".pyc"):
            try:
                return importlib.util.source_from_cache(p)
            except ValueError:
                pass
        return p

    def blind(sp: dict) -> str | None:
        """Why an untraced child makes its test unheld: its folder in the checkout, or the checkout named in an argument
        or in what the test set in its environment (absolutely — relative names are the folder's); a start the tracer
        could not read at all."""
        argv = [a for a in sp.get("argv") or [] if isinstance(a, str)]
        name = os.path.basename(argv[0]) if argv else "a program"
        if sp.get("unknown"):
            return name + " (its start could not be read)"
        if sp.get("traced"):
            return None
        if inside(sp.get("cwd") or "/") is None and not named(argv + (sp.get("env") or [])):
            return None
        return "started " + name + " in the checkout"

    def named(values: list) -> bool:
        return any(isinstance(a, str) and (root in a or str(repo) in a) for a in values)

    packages, unheld = {}, {}
    folder = pathlib.Path(trace_dir)
    for test, (verdict, _said, _took) in results.items():
        if verdict != "PASS" or test.suffix != ".py":  # a shell or node test's own reads are seen by no audit hook
            continue
        rel = test.relative_to(repo).as_posix()
        traces = sorted(folder.glob(trace_slug(rel) + ".*.json"))
        if not traces:
            continue
        files, dirs, absent, asked, why = {rel}, set(), set(), set(), set()
        spawned = []
        for tr in traces:
            try:
                doc = json.loads(tr.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                why.add("a trace that cannot be read")
                continue
            if doc.get("incomplete"):
                why.add("a process of it ended without its exit handlers")
                continue
            if doc.get("existence") is False:
                why.add("a Python before 3.11, whose existence checks the tracer does not see")
            cwd = doc.get("cwd") or str(repo)
            for p, event in (doc.get("seen") or {}).items():
                if event == "glob.glob":  # the fixed part of the pattern is listed: the matches are a listing of it
                    fixed = re.split(r"[*?\[]", os.path.join(cwd, p), maxsplit=1)[0]
                    where = inside(os.path.dirname(fixed) if not fixed.endswith(os.sep) else fixed)
                    if where:
                        dirs.add(where)
                    continue
                where = inside(source(p))
                if where is None:
                    continue
                if event == "absent":
                    absent.add(where)
                elif event == "statdir":
                    asked.add(where)
                else:
                    (dirs if event in ("os.listdir", "os.scandir") or os.path.isdir(p) else files).add(where)
            for m in doc.get("modules") or []:
                where = inside(m)
                if where:
                    files.add(where)
            spawned += [sp for sp in doc.get("spawned") or [] if isinstance(sp, dict)]
        why.update(filter(None, (blind(sp) for sp in spawned)))
        # every Python it started that would trace itself left a file (one is the test's own): one that left none ran
        # without the tracer (another sitecustomize, a python2) and read what nobody saw
        if len(traces) < 1 + sum(1 for sp in spawned if sp.get("traced")):
            why.add("a Python it started left no trace")
        # a traced child handed the checkout (env=) passes it down unseen: its own untraced children are not followed
        if any(sp.get("traced") and named(sp.get("env") or []) for sp in spawned) \
                and any(not sp.get("traced") for sp in spawned):
            why.add("a Python it started was handed the checkout, and a program the tracer cannot follow ran")
        if why:
            unheld[rel] = "; ".join(sorted(why))
            continue
        # a folder asked only whether it is there is a listing (it runs when the folder empties) — unless something read
        # lies in it, which says it is there: every resolve() asks each folder of its path, the checkout's top among them
        dirs |= {d for d in asked if not any(x == d or x.startswith(d + "/") or d == "." for x in files | dirs)}
        # a path that is a file or a listing too (a module found there) is not also an absence
        packages[rel] = {"head": head, "files": sorted(files), "dirs": sorted(dirs),
                         "absent": sorted(a for a in absent - files - dirs if a != ".")}
    out = folder / "record.json"
    out.write_text(json.dumps({"module": "g72", "head": head, "env": os.environ.get("G72_TRACE_ENV", ""),
                               "packages": packages, "unheld": unheld}, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    return out


def discover(repo: pathlib.Path) -> list[pathlib.Path]:
    """The test files beside the planes of `repo`, sorted. An empty answer is a FAILURE of the gate
    (`check`), never a pass: a discovery that finds nothing has measured nothing.

    `scripts/test_*.py` since 2026-11-03: layer 0's own decisions are tested there too — which linked
    office's Plane a herd office may use (test_herd_home.py), and that a fresh .env shares no secret
    with the template (test_ci_env_secrets.py) — and no lane ran them (the second reader of DGO-1220).
    Python only: the shell suites beside them (test_follow.sh, test_heavy_slot.sh) need Linux's flock
    and bash 4, and come in when a lane that has both runs them.

    `apps/*/plugins/*/test/*` since 2026-10-13: an app's CLIENT PLUGINS keep their suites one level
    deeper than the app (`apps/azaria/plugins/nav-collapse/test/client.test.mjs`), and the patterns
    above stopped at the app — so two suites that say of themselves "this suite is what runs on every
    change" ran nowhere, and a change to the link plugin of the office's own agent was covered by
    nothing but memory (found while closing ui2-060).

    `scripts/dgo_agent/test_*.py` since 2026-12-27: the ten suites of `dgo azaria`'s own CLI sit one
    level deeper than `scripts/test_*.py`, and no lane ran them (Azaria's board read it, DGO-4430)."""
    return sorted({f for pattern in ("platform/manager/test_*", "platform-base/*/test_*",
                                     "apps/*/test_*", "apps/*/*/test_*", "apps/*/tools/*selfcheck*",
                                     "apps/*/plugins/*/test/*",
                                     "platform/manager/*selftest*", "apps/*/tests/*selftest*",
                                     "scripts/ui-coverage/test_*", "scripts/test_*.py",
                                     "scripts/dgo_agent/test_*.py")
                   for f in repo.glob(pattern) if f.is_file() and f.suffix in (".py", ".sh", ".mjs")})


def runner(test: pathlib.Path) -> tuple[list[str] | None, str]:
    """(command prefix, "") for this test, or (None, what is missing here)."""
    if test.suffix == ".sh":
        if os.name == "nt" or not shutil.which("bash"):
            return None, "a POSIX bash"
        return ["bash"], ""
    if test.suffix == ".mjs":
        return (["node"], "") if shutil.which("node") else (None, "node")
    src = test.read_text(encoding="utf-8", errors="replace")
    if re.search(r"^def test_", src, re.M) and "__main__" not in src:
        # -rfEs: pytest's own summary lines (-rfE, the default a -r value replaces: «FAILED file::test - why», which
        # said_failure reads) and a skip's reason («could not import 'speechbrain'»), which run() reads when nothing ran
        return [sys.executable, "-m", "pytest", "-q", "-rfEs", "-p", "no:cacheprovider"], ""
    return [sys.executable], ""


#: The words of a missing package, Python's and a node test's own: `@scope/name` is a name too (seven of Azaria's tests
#: said «No module named '@deepseek-ai/dsh-session'» and stood as failed for weeks, never run in the image that has it).
NO_MODULE = r"No module named '?(@?[A-Za-z0-9_][A-Za-z0-9_./-]*)'?"


def skipped_whole(returncode: int, out: str, whole: str) -> tuple[str, str] | None:
    """A pytest module that skipped ITSELF, whole (DGO-2511): (the missing package or "", what it said), else None.

    pytest's exit 5 under a «N skipped in Xs» summary: nothing was collected because the module skipped at its top —
    mostly `pytest.importorskip("speechbrain")`, a package only its app's image has. The test says it cannot run
    here: NOT RUN, with its own reason (the -rs line), a missing package spelled as the `absent` rule spells it so
    --in-images runs it in that image. It never hides a failure: a case that failed is exit 1, a collection error
    exit 2, and exit 5 with nothing skipped (no test in the file) stays a FAIL. Cases that each skip WHILE running
    end in exit 0 and stay a PASS, as before — read as NOT RUN, that would be a tightening of PASS with its callers
    unenumerated (AGENTS.md rule 8)."""
    if returncode != 5 or not re.fullmatch(r"\d+ skipped(, \d+ warnings?)? in [\d.]+s( \([\d:]+\))?", whole):
        return None
    why = re.search(r"^SKIPPED \[\d+\] \S+?:\d+: (.+)$", out, re.M)
    said = why.group(1) if why else whole
    missing = re.search(NO_MODULE, said)
    return (missing.group(1).split(".")[0] if missing else ""), f"every case skipped itself: {said[:100]}"


#: How long one test file may run. A file that needs more may SAY so with a line `G72_TIMEOUT_S = <seconds>`, and G72
#: honours it up to G72_TIMEOUT_MAX_S, so a hang is still caught. scripts/test_follow_suite.py ran its two halves
#: under its OWN 1200 s ceiling (1b9a66017), and G72's flat 900 s killed it first on two hosted runs on 2026-12-10
#: (48490122654, 48515234004): two budgets for one file, and the gate's was the smaller (DGO-3095 cell 9.9). Its
#: halves then shared the budget it declared here, less a minute: one number for the file. The suite outgrew that
#: ceiling too, on the loaded Dell (2026-12-20, DGO-3836), and is now three files of two parts each, each with its own.
G72_TIMEOUT_S = 900
G72_TIMEOUT_MAX_S = 1800
_DECLARED_TIMEOUT = re.compile(r"^G72_TIMEOUT_S\s*=\s*(\d+)\s*(?:#.*)?$", re.M)


def budget(test: pathlib.Path) -> int:
    """The seconds this test file may run: its own declared G72_TIMEOUT_S, capped, else the gate's 900."""
    try:
        m = _DECLARED_TIMEOUT.search(test.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return G72_TIMEOUT_S
    return min(int(m.group(1)), G72_TIMEOUT_MAX_S) if m else G72_TIMEOUT_S


#: WHAT A BUDGET WAS MEASURED AGAINST (DGO-3836). A file that declares its own budget also says what it took on the
#: line's runner: `G72_MEASURED = "<s> s at load <l> on <n> cores (<where, when>)"`. At the slow lane's start
#: (scripts/ci/gates.sh) `--reach` reads the runner's load and memory and says, for each such file, what that
#: measurement comes to at today's load, and OUT OF REACH when that is past the budget. v0.4.3's seventh candidate
#: read red twice on a budget the Dell's load had put out of reach, each time two hours after the run began (2026-12-20).
#: The scale is the load per core above 1, the 5-minute average: a run's share of a core shrinks as the queue for it
#: grows. It is an estimate, never a verdict: nothing is skipped or held for it.
_DECLARED_MEASURE = re.compile(r'^G72_MEASURED\s*=\s*"(\d+) s at load (\d+(?:\.\d+)?) on (\d+) cores', re.M)


def runner_now() -> dict:
    """This machine's load (1, 5 and 15 min), its cores, and the memory available to it, in MB (None: unreadable).

    In a container the load and /proc/meminfo are the host's; the container's own limit is cgroup v2's memory.max,
    and what is left of it is said beside the host's when it has one (the Dell's runner has 4 GB)."""
    try:
        load = tuple(float(x) for x in pathlib.Path("/proc/loadavg").read_text().split()[:3])
    except (OSError, ValueError):
        try:
            load = os.getloadavg()
        except (AttributeError, OSError):   # Windows has none; nor has a host that hides it
            load = (0.0, 0.0, 0.0)
    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    avail = limit = used = None
    try:
        m = re.search(r"^MemAvailable:\s+(\d+) kB", pathlib.Path("/proc/meminfo").read_text(), re.M)
        avail = int(m.group(1)) // 1024 if m else None
    except OSError:
        pass
    try:
        raw = pathlib.Path("/sys/fs/cgroup/memory.max").read_text().strip()
        if raw.isdigit():
            limit = int(raw) // 2**20
            used = int(pathlib.Path("/sys/fs/cgroup/memory.current").read_text().strip()) // 2**20
    except (OSError, ValueError):
        limit = used = None
    return {"load": load, "cores": cores, "avail_mb": avail, "limit_mb": limit, "used_mb": used}


def reach(test: pathlib.Path, now: dict) -> tuple[str, str] | None:
    """("in reach" | "OUT OF REACH" | "UNMEASURED", the line that says so) for a test file that declares a budget of its
    own or a measurement; None for one that declares neither.

    A budget of its own with no measurement beside it (or one this pattern cannot read) is UNMEASURED, and said: a
    budget nobody measured is the shape that went red (the second reader of DGO-3836)."""
    try:
        src = test.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = _DECLARED_MEASURE.search(src)
    if not m:
        if _DECLARED_TIMEOUT.search(src):
            return "UNMEASURED", (f"its own budget of {budget(test)} s was never measured: no line "
                                  '`G72_MEASURED = "<s> s at load <l> on <n> cores (…)"` beside it')
        return None
    took, then_load, then_cores = int(m.group(1)), float(m.group(2)), int(m.group(3))
    load, cores = now["load"][1], max(1, now["cores"])
    need = took * max(1.0, load / cores) / max(1.0, then_load / max(1, then_cores))
    limit = budget(test)
    return ("in reach" if need <= limit else "OUT OF REACH"), (
        f"{took} s at load {then_load:g} on {then_cores} cores comes to ~{need:.0f} s at load {load:g} on {cores}; "
        f"its budget is {limit} s")


def say_reach(repo: pathlib.Path, now: dict | None = None) -> int:
    """`--reach`: the runner's load and memory, and each measured budget in or out of reach at that load. Exit 0."""
    now = now or runner_now()
    mem = f"{now['avail_mb']} MB of memory available" if now["avail_mb"] is not None else "memory unreadable"
    if now["limit_mb"] is not None:
        mem += f" (this container: {now['limit_mb'] - now['used_mb']} MB of its {now['limit_mb']} MB free)"
    print(f"  the runner: load {' '.join(f'{x:g}' for x in now['load'])} (1, 5, 15 min) on {now['cores']} cores; {mem}")
    for test in discover(repo):
        got = reach(test, now)
        if got is None:
            continue
        said, line = got
        rel = test.relative_to(repo).as_posix()
        print(f"  G72 budget {said}  {rel} — {line}")
        if said != "in reach" and os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=G72 budget {said.lower()}::{rel}: {line} — it may be cut with every check passing; "
                  "the runner's load or the missing measurement is the cause, not the change")
    return 0


def run(test: pathlib.Path, repo: pathlib.Path) -> tuple[str, str]:
    """("PASS" | "FAIL" | "NOT RUN", what it said / what it needs)."""
    cmd, missing = runner(test)
    if cmd is None:
        return "NOT RUN", f"needs {missing}"
    # COLUMNS: off a terminal pytest cuts its «FAILED file::test - why» line at 80 columns, which is the reason itself
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8", COLUMNS="400")
    trace_dir = os.environ.get("G72_TRACE_DIR")
    # what it reads, recorded (record_reads) — a Python test only: a shell test's own reads (bash's, cat's) and node's
    # are seen by no audit hook, so such a test is never held by the record, and runs
    if trace_dir and test.suffix == ".py":
        env["PYTHONPATH"] = os.pathsep.join([str(TRACER)] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        env["DGO_CI_TRACE"] = os.path.join(trace_dir, trace_slug(test.relative_to(repo).as_posix()))
    # what its processes left at exit — a line to the internet, a thread that died, a daemon still running (DGO-3654;
    # scripts/ci/test_guard.py): every Python test, traced or not, read back after it ends whatever its verdict
    guard = None
    if GUARD is not None and test.suffix == ".py":
        try:
            guard = GUARD.prepare(env, TRACER)
        except Exception:                       # a guard that cannot start (a full /tmp) guards nothing: never a red
            guard = None
    limit = budget(test)
    try:
        r = subprocess.run(cmd + [str(test.relative_to(repo))], cwd=repo, env=env, timeout=limit,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return "FAIL", f"still running after {limit} s"
    finally:
        if guard is not None:
            GUARDED[test] = GUARD.collect(guard)
    out = (r.stdout or "") + (r.stderr or "")
    whole = ([ln.strip() for ln in out.splitlines() if ln.strip()] or [f"exit {r.returncode}"])[-1]
    last = whole[:110]
    if r.returncode == 0:
        return "PASS", last
    skipped = skipped_whole(r.returncode, out, whole) if "pytest" in cmd else None
    if skipped:
        package, why = skipped
        return "NOT RUN", f"needs the package `{package}` (its own image has it)" if package else why
    # Both spellings: an import inside the test ("ModuleNotFoundError: No module named 'fastapi'")
    # and the interpreter refusing `-m pytest` ("python3: No module named pytest"). Not on a skip's -rs line: there a
    # case said why IT skipped, and the file failed for another case's reason (DGO-2511's self-test).
    absent = re.search(NO_MODULE, re.sub(r"(?m)^SKIPPED \[\d+\] .*$", "", out))
    if absent:
        return "NOT RUN", f"needs the package `{absent.group(1).split('.')[0]}` (its own image has it)"
    # A test that asks a live office's service BY NAME (the seder door asks bina-ds) cannot be run off
    # that office's network: the name does not resolve here. Only that — a refused LOOPBACK stays a FAIL
    # on this path, because a test's own server dying of a bug says the same "Connection refused" (the
    # reader of DGO-1040); such a server now prints why it died, and the rule above reads a missing package.
    if re.search(NO_NAME, out):
        return "NOT RUN", "it asks a live office's service by name, and that name does not resolve here"
    if re.search(NO_BROWSER, out):
        return "NOT RUN", "it starts a browser through playwright, which has none here (`playwright install`)"
    # A test that could not run HERE may say so itself, with the reason, on one line: `NOT RUN <why>`.
    # It ran nothing, so it is not a pass; what it would have checked was never checked, so it is not a
    # failure either — and --strict still counts it (computers' test_door.sh, whose throwaway containers
    # need the docker daemon to see the directory they bind: 2026-11-05).
    # The marker is the WORD, followed by a space and the reason. `NOT RUN:` with a colon is a note
    # printed INSIDE a test that means to fail: platform-base/traefik's test_forward_auth_trust.py prints
    # one on a machine with no visible edge, and those are a failure both before and after today — a new
    # declaration may not quietly turn an existing failure into "did not run" (GATES.md, "Tightening a
    # contract": enumerate the callers first, and this one is the only NOT RUN: in the tree).
    claim = not_run_claim(out)
    if claim is not None:
        return "NOT RUN", claim
    return "FAIL", said_failure(out, whole)


def not_run_claim(out: str) -> str | None:
    """The reason a test gave for not running, on its own line `NOT RUN <why>` (the marker `run` describes), or None
    when it gave none. One reading for both lanes: here, and in its app's image (`verdict_in_image`)."""
    claim = [ln.strip() for ln in out.splitlines() if ln.strip().startswith("NOT RUN ")]
    return claim[-1][len("NOT RUN"):].strip(" —:-")[:110] if claim else None


#: A line that SAYS a test failed, in the words the repo's tests use: pytest's summary ("FAILED file::test
#: - why"), and the PASS/FAIL group lines the self-tests print ("FAIL race", "FAIL  name"). Not the bare
#: words error/assert/Traceback: a traceback's reason is its LAST line (the fallback), and pytest prints a
#: failing test's whole source, passed asserts included (the reader of 94e4a6a8).
FAIL_LINE = re.compile(r"^FAIL(ED)?\b")
#: The line a failing unittest/pytest case ends its traceback with — the exception and its message, which is the
#: test's OWN reason («AssertionError: 2 != 0 : <what the program said>»). A red that names only the test cannot be
#: judged from the log: batch 141's proof said «FAIL: test_a_relative_office_env_is_recorded_whole» twice, the test
#: passed by hand in the runner's own container, and nothing said what it had asserted (2026-11-25, DGO-2367).
#: It is read from the failing case's OWN block, never from the run as a whole: unittest prints its ERROR blocks
#: before its FAIL blocks, and 71 test files start a server or a thread whose own traceback lands on the same stderr
#: (the second reader of f57a65378 — the first writing took the first exception anywhere, another case's reason).
EXC_LINE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception|Failure|Exit|Interrupt|Expired|Timeout)(:\s.*|:)?$")
#: unittest's header over a failing case («FAIL: test_x (mod.Class.test_x)», «ERROR: …»), told from a program's own
#: log line by the rule of dashes unittest prints under it — or under the first line of the case's docstring, which
#: unittest prints between the two (124 cases of the repo have one).
UNIT_HEAD = re.compile(r"^(FAIL|ERROR): \S")
RULE = re.compile(r"^(={5,}|-{5,})$")
TRACEBACK = "Traceback (most recent call last):"
CHAINED = ("During handling of the above exception", "The above exception was the direct cause")
#: A traceback that is not the test's: a thread's, a stand-in server answering a request, an object's last breath.
NOT_THE_TESTS = ("Exception in thread", "Exception occurred during processing of request", "Exception ignored in")
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
#: One length for a failing test's line in the log, on both lanes, and one for each of its parts.
SAID_MAX, PART_MAX = 420, 300

#: …and nothing shaped like a credential reaches a log: a test's message quotes what a program printed, and a red
#: now prints that message (it printed the case's name alone before). Only the REASON is masked — a case's name and
#: a pytest id come from the source, and the second reader of the first mask counted 41 test names it erased. A named
#: value keeps its name. Every pattern starts at a word's start and has bounded repeats: on «key_» × 500 the first
#: writing took a minute (the same reader), and this runs inside the gate, outside any test's timeout.
SECRET_NAME = r"pass(?:word|wd|phrase)?|secret|token|key|cookie|credential|authorization|bearer|(?<=_)pwd"
QUOTE = "[\"']"
MASKS = (
    (re.compile(r"(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]{0,20}://)[^/\s@]{1,200}@"), r"\1«…»@"),      # a URL's user:password
    (re.compile(r"(?i)\b((?:proxy-)?authorization|(?:set-)?cookie)(" + QUOTE + r"?\s*[:=]\s*" + QUOTE + r"?)[^|\n\"']+"),
     r"\1\2«…»"),                                                                                        # a header, whole
    (re.compile(r"\b(?i:(bearer|basic))\s+(?=[A-Za-z0-9._~+/-]{0,200}[A-Z0-9+/=])[A-Za-z0-9._~+/=-]{8,}"), r"\1 «…»"),
)
#: A command's own way of taking a password: `redis-cli -a …`, `sshpass -p …`, `curl -u user:REDACTED `--password …`
#: (also as the list a CalledProcessError prints: '--password', '…').
FLAG = re.compile(r"(?i)(\bredis-cli\b[^|\n]{0,200}?[\s'\"]-a['\",]{0,2}\s+['\"]?|\bsshpass\s+-p\s*['\"]?"
                  r"|\bcurl\b[^|\n]{0,200}?\s(?:-u|--user)[\s=]+['\"]?"
                  r"|(?<![A-Za-z0-9-])--?(?:password|passwd|pass|requirepass|token|secret|api-?key|auth)['\"]?(?:=|[\s,]+)['\"]?)"
                  r"([^\s'\",]+)")
NAMED = re.compile(r"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]{0,80}?(?i:" + SECRET_NAME + r")[A-Za-z0-9_-]{0,40})"
                   r"(" + QUOTE + r"?\s*(?:==|!=|=)\s*" + QUOTE + r"?|" + QUOTE + r"\s*:\s*" + QUOTE + r"?|:\s+" + QUOTE + r"?)"
                   r"([^\s\"',|]+)")
PLAIN_VALUE = re.compile(r"(?i)\d{1,4}|true|false|none|null|yes|no|«…»")
EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,6}\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<![\w.+-])(?:\+\d{9,15}|0\d{1,2}-?\d{7})(?![\w.-])")
SLASHED_RUN = re.compile(r"(?<![A-Za-z0-9+/=._-])[A-Za-z0-9+=][A-Za-z0-9+/=]{31,}")
HEX_ID = re.compile(r"(?<![A-Za-z0-9])[0-9a-f]{40}(?:[0-9a-f]{24})?(?![A-Za-z0-9])")
LONG_RUN = re.compile(r"[A-Za-z0-9_+-]{20,}")


def wordy(run: str) -> bool:
    """A long run that is a NAME (a test's, a file's, a variable's) and not a credential: every piece between its
    _ and - is letters only, or at most 14 letters and digits with at most four digits («n8n», «browser42», «v040»)."""
    return all(p.isalpha() or (p.isalnum() and len(p) <= 14 and sum(c.isdigit() for c in p) <= 4)
               for p in re.split(r"[_-]+", run) if p)


def mask(text: str) -> str:
    """The text with every credential-shaped piece replaced by «…» — before any cut, so half a secret is never
    what a cut leaves. At most 2000 characters are looked at: a program can print one line of any length."""
    text = text[:2000]
    for rule, to in MASKS:
        text = rule.sub(to, text)
    # «--token is required» is a sentence: a flag's value that is one short lowercase word stays
    text = FLAG.sub(lambda m: m.group(0) if re.fullmatch(r"[a-z]{1,12}", m.group(2)) else m.group(1) + "«…»", text)

    def named(m: re.Match) -> str:
        name, sep, value = m.group(1), m.group(2), m.group(3)
        colon, quoted = ":" in sep, "'" in sep or '"' in sep
        if (re.search(r"(Error|Exception|Failure|Warning)$", name)                          # KeyError: 'x'
                or PLAIN_VALUE.fullmatch(value)                                            # keys=3, token=None
                or (name.lower() in ("key", "keys") and colon)                             # {'key': 'ui.title'}, «no such key: x»
                or (re.search(r"(?i)(tokens|keys)$", name) and re.fullmatch(r"\d+(\.\d+)?", value))   # max_tokens: 128000
                or (colon and not quoted and re.fullmatch(r"[a-z]{2,12}", value))):       # «invalid token: expired»
            return m.group(0)
        return name + sep + "«…»"

    text = PHONE.sub("«…»", EMAIL.sub("«…»", NAMED.sub(named, text)))
    text = SLASHED_RUN.sub(lambda m: "«…»" if "/" in m.group(0) and re.search(r"\d", m.group(0))
                           and re.search(r"[a-z]", m.group(0)) and re.search(r"[A-Z]", m.group(0)) else m.group(0), text)
    text = HEX_ID.sub(lambda m: m.group(0)[:9] + "…", text)         # a commit's id keeps its short form: «expected 94ffa5224…»
    return LONG_RUN.sub(lambda m: m.group(0) if not re.search(r"\d", m.group(0)) or wordy(m.group(0)) else "«…»", text)


def unlike(said: str) -> str:
    """A reason without what differs between two runs of ONE test and nothing else: the name of its temporary
    folder, a port or a process number (five digits and more), and how long it took. «404 != 200» and «500 != 200»
    stay two reasons."""
    return re.sub(r"/tmp/[^/\s]+|\btmp[a-z0-9_]{6,}|\b\d{5,}\b|\b\d+(?:\.\d+)? ?s\b", "#", said)


def reason_of(block: list[str]) -> str:
    """The exception a block of output ends its traceback with — the last link of a chain, never a thread's or a
    stand-in server's — with the two lines after it (a message is often what a program printed, on lines of its own),
    and the exception a program's own quoted traceback ends with. One line, uncut and unmasked; "" when there is none."""
    ends, noise = [], set()                          # (a traceback's exception line, chained to the one before)
    whose, last, link = "", "", False
    for i, ln in enumerate(block):
        if ln.strip().startswith(CHAINED):
            link = True
        elif ln.startswith(TRACEBACK):
            theirs = (i and block[i - 1].startswith(NOT_THE_TESTS)) or (link and last == "theirs")
            whose = "theirs" if theirs else "the test's"
        elif whose and not ln.startswith((" ", "\t")):
            if whose == "theirs":
                noise.add(i)
            else:
                ends.append((i, link))
                if TRACEBACK in ln:                  # the message quotes a program's traceback: its links are not ours
                    break
            whose, last, link = "", whose, False
    at = ends[0][0] if ends else -1
    for i, chained in ends[1:]:
        if not chained:
            break
        at = i
    plain = [i for i, ln in enumerate(block)
             if i not in noise and not ln.startswith((" ", "\t")) and EXC_LINE.match(ln.strip())]
    if at < 0:                                       # no traceback header: the exception line alone
        at = plain[0] if plain else -1
    if at < 0:
        return ""
    more = []
    for nxt in block[at + 1:at + 3]:
        s = nxt.strip()
        if RULE.match(s) or s.startswith(CHAINED + (TRACEBACK,) + NOT_THE_TESTS) \
                or re.match(r"^(Ran \d+ tests?|FAILED\b|OK\b)", s):
            break
        more.append(s)
    inner = [i for i in plain if i > at + len(more)]
    return " | ".join([block[at].strip()] + more) + (" | … " + block[inner[-1]].strip() if inner else "")


def pytest_reason(lines: list[str], summary: str) -> str:
    """The first `E   …` lines pytest printed under the listing of the test its summary line names, or "". The
    listing's header is the test's own (`___ Class.test_x ___`), never «ERROR at setup of …» of another class."""
    name = ".".join(summary.split(" - ")[0].split(None, 1)[-1].split("::")[1:])
    for i, ln in enumerate(lines):
        head = re.fullmatch(r"_{3,} (.+) _{3,}", ln.strip())
        if name and head and head.group(1) == name:
            said: list[str] = []
            for nxt in lines[i + 1:]:
                if re.match(r"^E( |$)", nxt):
                    said.append(nxt[1:].strip())
                    if len(said) == 3:
                        break
                elif said or re.fullmatch(r"_{3,} .* _{3,}", nxt.strip()):
                    break
            return " | ".join(s for s in said if s)
    return ""


def with_reason(said: str, why: str) -> str:
    """«said — why», and nothing twice: a reason the line already holds is left out, and a line that is only a
    piece of its reason (the exception line, or the last line of its message) gives way to the whole reason."""
    if not why or why in said:
        return said
    return why if said and said in why else f"{said} — {why}"


def node_reason(lines: list[str], failed: re.Pattern = re.compile(r"^(?:not ok \d+ - |✖ )(.+?)(?: \([\d.]+ms\))?$")) -> str:
    """«<test> — <its error>» of the first failing case of a `node --test` run, "" for any other run. Its last line is a
    brace of the error's own dump («}», all the office kept of a failure for a day: DGO-3360). Both reporters: spec's
    list at the end (the case, its error indented under it), and TAP (`not ok`, then `error:` in its block) — where a
    parent whose cases failed says only how many, so the first case that has a reason of its own is the one named."""
    at = next((i + 1 for i, ln in enumerate(lines) if ln.strip() == "✖ failing tests:"), 0)
    if not at and not any(ln.startswith("TAP version ") for ln in lines):
        return ""
    for i in range(at, len(lines)):
        m = failed.match(lines[i].strip())
        if not m:
            continue
        under = lines[i + 1:i + 14]
        if at:
            why = under[0].strip() if under and under[0].startswith(" ") else ""
        else:
            k = next((j for j, ln in enumerate(under) if ln.strip().startswith("error: ")), None)
            why = under[k].strip()[7:].strip("'") if k is not None else ""
            why = under[k + 1].strip() if why in ("|-", ">-", "|", ">") and k + 1 < len(under) else why
        if not re.fullmatch(r"(Error: )?\d+ subtests? failed", re.sub(r" \[ERR_\w+\]", "", why)):
            return with_reason(m.group(1)[:PART_MAX], mask(why)[:PART_MAX])
    return ""


def said_failure(out: str, fallback: str) -> str:
    """A failing run's own reason, as one line of at most SAID_MAX characters, its reason masked.

    A unittest case: its header and the exception its OWN block ends with (reason_of). A pytest run: its first
    «FAILED file::test - why» line, whole, and the `E` lines of that test for what the line does not say. A script
    that prints its groups: its first line that says FAIL, with the indented line under it — not its last line when
    that is a later group's PASS (examplech-services' test_engine failed in the 0.2.0 gates and the gate printed only
    "PASS plane", DGO-1040). With none of those, the fallback (the run's last line), and the exception of the
    traceback the run ENDED on — a traceback some server logged a screen earlier is not why the run failed."""
    lines = [ln.rstrip() for ln in ANSI.sub("", out).splitlines() if ln.strip()]
    depth = lambda s: len(s) - len(s.lstrip())   # noqa: E731 — the line under it is indented DEEPER
    part = lambda s, n=PART_MAX: mask(s)[:n]     # noqa: E731 — masked first, cut after
    for i, ln in enumerate(lines):
        s = ln.strip()
        ruled = lambda j: next((k for k in (j + 1, j + 2) if k < len(lines) and RULE.match(lines[k].strip())), 0)   # noqa: E731
        rule = ruled(i)
        if UNIT_HEAD.match(s) and rule:
            end = next((j for j in range(rule + 1, len(lines))
                        if re.match(r"^(={5,}$|Ran \d+ tests? in )", lines[j].strip())), len(lines))
            # how many cases of this file failed: batch 141's red named one, and seven had failed
            failing = sum(1 for j in range(i, len(lines)) if UNIT_HEAD.match(lines[j].strip()) and ruled(j))
            head = s[:PART_MAX] + (f" [the first of {failing} failing]" if failing > 1 else "")
            return with_reason(head, part(reason_of(lines[rule + 1:end])))[:SAID_MAX]
        if FAIL_LINE.match(s):
            if s.startswith("FAILED ") and "::" in s:
                test, dash, why = s.partition(" - ")
                more = " | ".join(e for e in pytest_reason(lines, s).split(" | ") if e and e not in s)
                return with_reason(test[:PART_MAX] + dash + part(why), part(more))[:SAID_MAX]
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            under = nxt.strip() if nxt and depth(nxt) > depth(ln) else ""
            return (part(s) + (" — " + part(under, 110) if under else ""))[:SAID_MAX]
    node = node_reason(lines)
    if node:
        return node[:SAID_MAX]
    heads, quiet = [], 0                         # the test's own traceback headers; where the last foreign one ends
    for i, ln in enumerate(lines):
        if not ln.startswith(TRACEBACK):
            continue
        if i and lines[i - 1].startswith(NOT_THE_TESTS):
            quiet = next((j for j in range(i + 1, len(lines)) if not lines[j].startswith((" ", "\t"))), len(lines) - 1) + 1
        else:
            heads.append(i)
    tail = lines[heads[-1]:] if heads else lines[max(quiet, len(lines) - 3):]
    ended = next((i for i, ln in enumerate(tail) if i and not ln.startswith((" ", "\t"))), 0) if heads else 0
    why = reason_of(tail) if len(tail) - ended <= 6 else ""
    return with_reason(part(fallback, 110), part(why))[:SAID_MAX]


#: A service name this machine cannot resolve — it lives on an office's network (glibc's and macOS's
#: words, and node's, for the .mjs tests).
NO_NAME = (r"Temporary failure in name resolution|Name or service not known|nodename nor servname provided"
           r"|No address associated with hostname|getaddrinfo (ENOTFOUND|EAI_AGAIN)\b")
#: playwright's OWN words for a browser it does not have: its package imports, and the executable it would start is not
#: there. An environment fact, as a missing package is (DGO-2123: batch 117, 2026-11-21, after another job's `pip install
#: playwright` reached this Python, three such tests went red on «Failed to launch chromium because executable doesn't
#: exist»). Only these words: a browser that starts and then fails is a FAIL as ever.
NO_BROWSER = (r"BrowserType\.launch: (?:Failed to launch \w+ because e|E)xecutable doesn't exist"
              r"|Executable doesn't exist at \S*ms-playwright")


def built_images(repo: pathlib.Path) -> dict[str, str] | None:
    """{the directory an image is built from (repo-relative): the image} for THIS office's compiled
    project — or None where there is no office to ask (no engine, no rendered project): CI, a clone."""
    if os.name == "nt" or not shutil.which("docker") or not shutil.which("bash"):
        return None
    try:
        r = subprocess.run(["bash", "scripts/dc", "config", "--format", "json"], cwd=repo, timeout=180,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        doc = json.loads(r.stdout[r.stdout.index("{"):]) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        doc = None
    if not doc:
        return None
    built: dict[str, str] = {}
    for name, svc in (doc.get("services") or {}).items():
        b = svc.get("build")
        ctx = b.get("context") if isinstance(b, dict) else b
        if not ctx:
            continue
        try:
            rel = pathlib.Path(ctx).resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            continue
        built.setdefault(rel, svc.get("image") or f"{doc.get('name')}-{name}")
    return built


def image_for(rel: str, built: dict[str, str]) -> tuple[str, str] | None:
    """(directory, image) of the image whose build holds this test — the deepest such directory."""
    inside = [(ctx, image) for ctx, image in built.items() if rel.startswith(ctx.rstrip("/") + "/")]
    return max(inside, key=lambda pair: len(pair[0])) if inside else None


def pytest_kit(into: pathlib.Path) -> bool:
    """pytest as THIS interpreter has it, copied into one directory to lend to a container."""
    import importlib
    for name in ("pytest", "_pytest", "py", "pluggy", "iniconfig", "packaging", "pygments",
                 "exceptiongroup", "tomli", "typing_extensions"):
        try:
            src = pathlib.Path(importlib.import_module(name).__file__)
        except (ImportError, TypeError):
            if name == "pytest":
                return False
            continue
        if src.name == "__init__.py":
            shutil.copytree(src.parent, into / src.parent.name, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(src, into / src.name)
    return True


def verdict_in_image(returncode: int, out: str, image: str) -> tuple[str, str]:
    """What a run inside an image says, in the gate's three words."""
    # the last line that SAYS something: a script's closing rule of dashes is not its verdict
    whole = ([ln.strip() for ln in out.splitlines() if re.search(r"[^\W_]", ln)] or [f"exit {returncode}"])[-1]
    last = whole[:90]
    if returncode == 0:
        return "PASS", f"in its image ({image}): {last}"
    skipped = skipped_whole(returncode, out, whole)   # a module that skipped itself there too (DGO-2511)
    if skipped:
        package, why = skipped
        return "NOT RUN", f"its image ({image}) has no `{package}` either" if package else f"in its image ({image}): {why}"
    absent = re.search(NO_MODULE, re.sub(r"(?m)^SKIPPED \[\d+\] .*$", "", out))
    if absent:
        return "NOT RUN", f"its image ({image}) has no `{absent.group(1).split('.')[0]}` either"
    if re.search(r"Connection refused|Max retries exceeded|Failed to establish a new connection", out):
        return "NOT RUN", "not a unit test: it asks a running service on the loopback (a lane of its app's own)"
    if re.search(NO_NAME, out):
        return "NOT RUN", f"in its image ({image}): it asks a live office's service by name, which does not resolve here"
    # …and a test that says there too that it could not run checked nothing in its image either: the same marker, the
    # same reading as `run` (bina-claude's test_selkies_assist.mjs takes a bundle no lane hands it and says so in any
    # image: qa held it as failed, DGO-4443). --strict counts it, as it counts every NOT RUN
    claim = not_run_claim(out)
    if claim is not None:
        return "NOT RUN", f"in its image ({image}): {claim}"
    # the same length as the lane beside it: at 90 this lane printed a failing case's name and cut its reason off
    return "FAIL", f"in its image ({image}): {said_failure(out, whole)}"


def tracked_tar(repo: pathlib.Path, ctx: str, also: pathlib.Path) -> bytes | None:
    """The checkout's tracked files under `ctx` (as they are on disk now), and the test itself, as a
    tar — what the container is given. Tracked only: a build directory's untracked bulk stays out."""
    try:
        listed = subprocess.run(["git", "-C", str(repo / ctx), "ls-files", "-z"], capture_output=True, timeout=60)
        names = {n for n in listed.stdout.split(b"\0") if n and (repo / ctx / n.decode("utf-8", "replace")).is_file()}
        names.add(also.relative_to(repo / ctx).as_posix().encode("utf-8"))
        tar = subprocess.run(["tar", "-C", str(repo / ctx), "--null", "-T", "-", "-cf", "-"],
                             input=b"\0".join(sorted(names)), capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return tar.stdout if tar.returncode == 0 and tar.stdout else None


#: What runs inside the container: unpack the checkout's files over the image's own, lend pytest at
#: the END of the module path, then run the test the way its file asks — through pytest, or as the
#: script it is (its own directory first on the path, as `python3 file.py` has it).
IN_IMAGE = (
    "import os, runpy, sys, tarfile\n"
    "pack = tarfile.open(fileobj=sys.stdin.buffer, mode='r|')\n"
    "pack.extractall('.', **({'filter': 'data'} if hasattr(tarfile, 'data_filter') else {}))\n"
    "sys.path.append('/zz-pytest')\n"
    "rel, how = sys.argv[1], sys.argv[2]\n"
    "if how.startswith('run '):\n"
    "    os.execvp(how[4:], [how[4:], rel])\n"
    "if how == 'pytest':\n"
    "    import pytest\n"
    "    sys.exit(pytest.main(['-q', '-rfEs', '-p', 'no:cacheprovider', rel]))\n"
    "sys.argv = [rel]\n"
    "sys.path.insert(0, os.path.dirname(os.path.abspath(rel)))\n"
    "runpy.run_path(rel, run_name='__main__')\n"
)


def run_in_image(test: pathlib.Path, repo: pathlib.Path, built: dict[str, str], kit: pathlib.Path | None,
                 tars: dict[str, bytes | None] | None = None) -> tuple[str, str]:
    """Run one test in the image its app is built into: a throwaway container with no network, the
    checkout's tracked files unpacked over the image's own in its working directory. A copy inside
    the container, not a mount: a test may write beside its code (a log, a scratch directory), and
    nothing it writes reaches the checkout."""
    found = image_for(test.relative_to(repo).as_posix(), built)
    if not found:
        return "NOT RUN", "its app is not part of this office (nothing here is built from its directory)"
    ctx, image = found
    seen = subprocess.run(["docker", "image", "inspect", "-f", "{{.Config.WorkingDir}}", image],
                          capture_output=True, text=True)
    if seen.returncode != 0:
        return "NOT RUN", f"its image ({image}) is not on this engine"
    work = seen.stdout.strip() or "/zz-work"
    src = test.read_text(encoding="utf-8", errors="replace")
    how = "pytest" if re.search(r"^(async )?def test_", src, re.M) and "__main__" not in src else "script"
    if test.suffix != ".py":
        cmd, missing = runner(test)
        if cmd is None:
            return "NOT RUN", f"needs {missing}"
        how = "run " + os.path.basename(cmd[0])
    if how == "pytest" and kit is None:
        return "NOT RUN", "needs pytest, and this machine has none to lend its image"
    tars = {} if tars is None else tars
    if ctx not in tars:
        tars[ctx] = tracked_tar(repo, ctx, test)
    if tars[ctx] is None:
        return "NOT RUN", "this machine could not pack its app's files (git and tar are needed)"
    lend = ["-v", f"{kit}:/zz-pytest:ro"] if kit is not None else []
    try:
        r = subprocess.run(["docker", "run", "--rm", "--init", "-i", "--network", "none", "--user", "0:0", *lend, "-w", work,
                            "-e", f"PYTHONPATH={work}", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "PYTHONIOENCODING=utf-8",
                            "-e", "COLUMNS=400",
                            "--entrypoint", "python3", image, "-c", IN_IMAGE,
                            test.relative_to(repo / ctx).as_posix(), how],
                           input=tars[ctx], timeout=budget(test), capture_output=True)
    except subprocess.TimeoutExpired:
        return "FAIL", f"in its image ({image}): still running after {budget(test)} s"
    said, noise = ((x or b"").decode("utf-8", "replace") for x in (r.stdout, r.stderr))
    # a test that passed is quoted by what it SAID: a fake peer's dropped connection on stderr is not its verdict
    return verdict_in_image(r.returncode, said if r.returncode == 0 and said.strip() else said + noise, image)


def run_all(tests: list[pathlib.Path], repo: pathlib.Path, jobs: int, runner=None):
    """({test: (verdict, said, seconds)}, [the tests that passed only ALONE]) — one at a time, or `jobs` at a time with
    a directory's tests one after another; in the second case a test that FAILED is run again alone, and that run is
    its verdict (the docstring: SEVERAL AT A TIME)."""
    runner = runner or run

    def timed(t):
        began = time.monotonic()
        verdict, said = runner(t, repo)
        return verdict, said, time.monotonic() - began

    if jobs <= 1:
        return {t: timed(t) for t in tests}, []
    groups: dict[pathlib.Path, list[pathlib.Path]] = defaultdict(list)
    for t in tests:
        groups[t.parent].append(t)
    out: dict[pathlib.Path, tuple[str, str, float]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        # the largest directories first, so the run does not end on one long directory alone
        for done in ex.map(lambda ts: [(t, timed(t)) for t in ts], sorted(groups.values(), key=len, reverse=True)):
            out.update(done)
    alone = []
    for t in tests:
        # a hang is not asked twice (900 s more), and only a PASS alone turns a failure: a re-run that says NOT RUN
        # never erases the failure before it (the second reader of 33fb4e34f)
        if out[t][0] != "FAIL" or out[t][1].startswith("still running after"):
            continue
        verdict, said, took = timed(t)
        if verdict == "PASS":
            alone.append(t)
            out[t] = ("PASS", f"{said} — passed ALONE; it FAILED beside other tests: {out[t][1]}", out[t][2] + took)
        else:
            # the same reason twice is said once: two runs differ in their temporary folders and ports, never in why
            same = unlike(said) == unlike(out[t][1])
            out[t] = ("FAIL", out[t][1] + (" (alone too)" if same else f" (alone too: {said})"), out[t][2] + took)
    return out, alone


def guard_rule():
    """scripts/ci/test_guard.py (DGO-3654), loaded by its path: None where it cannot be (nothing is guarded then)."""
    try:
        spec = importlib.util.spec_from_file_location("test_guard", REPO / "scripts" / "ci" / "test_guard.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


GUARD = guard_rule()
#: {test: {kind: [what]}} — what each Python test's processes left at exit, filled by run()
GUARDED: dict = {}


def held_rule():
    """scripts/ci/held.py (DGO-3654), loaded by its path: None where it cannot be (a tree without it runs everything)."""
    try:
        spec = importlib.util.spec_from_file_location("held", REPO / "scripts" / "ci" / "held.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def check(repo: pathlib.Path, strict: bool, in_images: bool = False, jobs: int | None = None) -> int:
    tests = discover(repo)
    # A TEST THAT PASSED IS NOT RUN AGAIN WHERE ITS VERDICT CANNOT HAVE CHANGED (DGO-3654): on this very tree with the
    # same tools, or — given a built dgo (DGO_BIN) — when nothing it read changed since it passed (G72's records). Only
    # with a store the run names (DGO_HELD_STORE); scripts/ci/held.py says when, and refuses every doubt.
    hold = held_rule() if not in_images else None
    try:
        hkey = hold.key(repo) if hold else ""
        kept_by = hold.held(repo, "g72", [t.relative_to(repo).as_posix() for t in tests], hkey) if hkey else {}
    except Exception as e:                      # a store that fails runs everything: never a red of its own
        print(f"plane-tests-lint: nothing is held — scripts/ci/held.py failed ({e!r})", file=sys.stderr)
        hkey, kept_by = "", {}
    known = GUARD.baseline(repo / "scripts" / "refactor" / "test-guard-baseline.json") if GUARD is not None else None
    counts = {"PASS": 0, "FAIL": 0, "NOT RUN": 0, "HELD": 0}
    failed: list[str] = []
    print("plane-tests-lint — G72: the tests beside the planes and the apps")
    built = built_images(repo) if in_images else None
    kit_dir = pathlib.Path(tempfile.mkdtemp(prefix="zz-pytest-")) if built is not None else None
    kit = kit_dir if kit_dir is not None and pytest_kit(kit_dir) else None
    tars: dict[str, bytes | None] = {}                       # one pack of an app's files, however many tests
    if in_images and built is None:
        print("  --in-images: there is no office to ask here (no engine, or no compiled project) — "
              "every test is run on this machine only")
    if jobs is None:
        try:
            jobs = int(os.environ.get("G72_JOBS") or 1)
        except ValueError:
            jobs = 1
    jobs = 1 if in_images else max(1, jobs)                  # the image path packs and runs one at a time
    began = time.monotonic()
    results: dict[pathlib.Path, tuple[str, str, float]] = {}
    alone: list[pathlib.Path] = []
    try:
        results, alone = run_all([t for t in tests if t.relative_to(repo).as_posix() not in kept_by], repo, jobs)
        for t in tests:
            rel = t.relative_to(repo).as_posix()
            if rel in kept_by:
                counts["HELD"] += 1
                print(f"  {'HELD':8}  {rel}  — {kept_by[rel]}")
                continue
            verdict, said, took = results[t]
            if verdict == "NOT RUN" and built is not None and t.suffix == ".py":
                verdict, said = run_in_image(t, repo, built, kit, tars)
            # what its processes left at exit (DGO-3654): a NEW line to the internet or a NEW thread that died fails a
            # test that passed — the crash it waits for is chance, the cause is there on every run
            refused, told = GUARD.judge(rel, GUARDED[t], known) if GUARDED.get(t) else ([], [])
            if refused and verdict == "PASS":
                verdict, said = "FAIL", f"it passed, and {refused[0]} (scripts/ci/test_guard.py)"
                results[t] = (verdict, said, took)
            counts[verdict] += 1
            print(f"  {verdict:8}  {rel}  — {said}  ({took:.1f} s)")
            for line in told:
                print(f"  GUARD     {rel}  — {line}")
            if verdict == "FAIL":
                failed.append(f"  FAIL      {rel}  — {said}")
    finally:
        if kit_dir is not None:
            shutil.rmtree(kit_dir, ignore_errors=True)
    if not tests:
        print("  FAIL      no test was found beside any plane or app — the discovery is broken, not they")
        return 1
    bad = counts["FAIL"] + (counts["NOT RUN"] if strict else 0)
    slowest = sorted(((v[2], t) for t, v in results.items()), key=lambda st: st[0], reverse=True)[:10]
    print("\n  the slowest: " + ", ".join(f"{t.relative_to(repo).as_posix()} {s:.0f} s" for s, t in slowest))
    # One worker runs a directory's tests one after another (SEVERAL AT A TIME), so a directory's sum is how long it
    # held that worker. The longest one is the floor under this gate's seconds, whatever else is cut (DGO-2123).
    held: dict[str, float] = defaultdict(float)
    for t, v in results.items():
        held[t.parent.relative_to(repo).as_posix()] += v[2]
    print("  the longest directories: " + ", ".join(
        f"{d} {s:.0f} s" for d, s in sorted(held.items(), key=lambda ds: ds[1], reverse=True)[:5]))
    if GUARD is not None:
        left = {t.relative_to(repo).as_posix(): f for t, f in GUARDED.items() if f and t in results}
        if left:
            n = {k: sum(1 for f in left.values() if k in f) for k in GUARD.WORDS}
            print(f"\n  GUARD     {len(left)} test(s) left something at exit: {n['net']} a line to the internet, "
                  f"{n['died']} a thread that died, {n['daemon']} a daemon still running"
                  + ("" if known is not None else " — said, never a verdict: there is no baseline yet"))
        ran = {t.relative_to(repo).as_posix() for t, v in results.items()
               if t.suffix == ".py" and v[0] in ("PASS", "FAIL")}
        gone = GUARD.stale(left, ran, known)
        if gone:
            print("  GUARD     the baseline names what these no longer do — take them out, it only falls: "
                  + ", ".join(gone))
    if alone:
        print("\n  passed only ALONE — each shares something with another test (a file, a port, a name): fix it")
        for t in alone:
            print(f"  ALONE     {t.relative_to(repo).as_posix()}")
    # What failed is said AGAIN, last. The gates lane shows a failing gate's last eight lines, and a
    # test that failed among the first of fifty is not in them: "1 failed", and nothing to say which
    # (2026-10-09 — one did, in a run under load, and three runs after it could not find it again).
    if failed:
        print("\n  the ones that failed:")
        for line in failed[-5:]:
            print(line)
    if os.environ.get("G72_TRACE_DIR") and not in_images:
        record_verdicts(results, repo, os.environ["G72_TRACE_DIR"])
        rec = record_reads(results, repo, os.environ["G72_TRACE_DIR"])
        if rec is not None and kept_by:          # a held test keeps its entry: this record replaces the one under HEAD
            try:
                hold.carry(rec, sorted(kept_by))
            except Exception as e:               # the held tests' entries are missing: next time they run
                print(f"plane-tests-lint: the held tests' entries were not carried ({e!r})", file=sys.stderr)
        if rec is not None:
            doc = json.loads(rec.read_text(encoding="utf-8"))
            print(f"\n  what {len(doc['packages'])} passing test(s) read is recorded in {rec} (wci-204); "
                  f"{len(doc['unheld'])} not held (a program the tracer cannot follow, a trace not whole)")
    if hkey:
        try:
            hold.keep(repo, "g72", {t.relative_to(repo).as_posix(): v[0] for t, v in results.items()}, hkey)
        except Exception as e:                   # nothing kept: the next run runs them
            print(f"plane-tests-lint: this run's passes were not kept ({e!r})", file=sys.stderr)
    print(f"\nG72 {'FAIL' if bad else 'PASS'} — {counts['PASS']} ran and passed"
          + (f" ({len(alone)} only alone)" if alone else "")
          + (f", {counts['HELD']} held (passed before where nothing they read changed)" if counts["HELD"] else "")
          + f", {counts['FAIL']} failed, "
          f"{counts['NOT RUN']} could NOT be run on this machine"
          + (" or in an image of this office" if built is not None else "")
          + (" (--strict: a test that was not run is a failure)" if strict and counts["NOT RUN"] else "")
          + f" — {time.monotonic() - began:.0f} s, {jobs} at a time")
    return 1 if bad else 0


def self_test() -> int:
    """A tree with one test of each outcome: the gate must tell them apart, and must not be green."""
    parallel: list = []
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        plane = tmp / "platform-base" / "thing"
        plane.mkdir(parents=True)
        (tmp / "platform" / "manager").mkdir(parents=True)
        (plane / "test_passes.py").write_text('if __name__ == "__main__":\n    print("fine")\n', encoding="utf-8")
        (plane / "test_fails.py").write_text('if __name__ == "__main__":\n    raise SystemExit(3)\n', encoding="utf-8")
        (plane / "test_needs.py").write_text('import a_package_no_machine_has\nif __name__ == "__main__":\n    pass\n',
                                             encoding="utf-8")
        # a live office's service by name, which does not resolve here: not runnable — and a refused
        # LOOPBACK, which is what a test's own crashed server also looks like: a FAIL (DGO-1040's reader)
        (plane / "test_live_name.py").write_text(
            'import sys\nif __name__ == "__main__":\n    print("URLError: <urlopen error [Errno -3] Temporary failure in name resolution>")\n'
            '    sys.exit(1)\n', encoding="utf-8")
        (plane / "test_loopback.py").write_text(
            'import sys\nif __name__ == "__main__":\n    print("ConnectionError: [Errno 111] Connection refused")\n'
            '    sys.exit(1)\n', encoding="utf-8")
        # …and the way an interpreter without pytest says it, which is not a traceback
        (plane / "test_no_runner.py").write_text(
            'import sys\nif __name__ == "__main__":\n'
            '    sys.exit(sys.executable + ": No module named pytest")\n', encoding="utf-8")
        # playwright importable with no browser to start (batch 117, DGO-2123): NOT RUN, an environment fact
        (plane / "test_no_browser.py").write_text(
            'import sys\nif __name__ == "__main__":\n    print("playwright._impl._errors.Error: BrowserType.launch: Failed to'
            ' launch chromium because executable doesn\'t exist at /root/.cache/ms-playwright/chromium-1/chrome")\n'
            '    sys.exit(1)\n', encoding="utf-8")
        # a test that runs nothing here and says why is NOT RUN, not a FAIL (it needs the docker daemon)
        (plane / "test_cannot_run.sh").write_text(
            '#!/usr/bin/env bash\necho "NOT RUN its containers need the docker daemon, and there is none here"\n'
            'exit 3\n', encoding="utf-8")
        # a pytest module that skips itself (importorskip of a package only its image has): NOT RUN, the package named;
        # and a case that FAILS beside a skipped one: a FAIL, never hidden by the skip (DGO-2511). Without pytest on
        # this machine both are NOT RUN («No module named pytest»).
        (plane / "test_skips_itself.py").write_text(
            'import pytest\npytest.importorskip("a_package_no_machine_has")\n\n\ndef test_x():\n    assert True\n',
            encoding="utf-8")
        (plane / "test_fails_beside_a_skip.py").write_text(
            'import pytest\n\n\ndef test_fails():\n    assert 1 == 2\n\n\ndef test_skips():\n'
            '    pytest.importorskip("a_package_no_machine_has")\n', encoding="utf-8")
        has_pytest = subprocess.run([sys.executable, "-c", "import pytest"], capture_output=True).returncode == 0
        (plane / "helper.py").write_text("raise SystemExit(9)\n", encoding="utf-8")   # not a test: never run
        # an app's: beside it, one directory below it, and the self-check in its tools/
        app = tmp / "apps" / "thing"
        for sub, name in (("", "test_beside.py"), ("tests", "test_below.py"), ("tools", "ui-selfcheck.py")):
            (app / sub).mkdir(parents=True, exist_ok=True)
            (app / sub / name).write_text('if __name__ == "__main__":\n    print("fine")\n', encoding="utf-8")
        (app / "tools" / "build.py").write_text("raise SystemExit(9)\n", encoding="utf-8")       # a tool, not a check
        # self-tests: beside the compiler and in an app's tests/ — never one at an app's root, which
        # is where the kind that talks to a real account lives
        for where, name in ((tmp / "platform" / "manager", "catalog_selftest.py"), (app / "tests", "connect-selftest.py")):
            (where / name).write_text('if __name__ == "__main__":\n    print("fine")\n', encoding="utf-8")
        (app / "selftest.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
        (app / "tests" / "deep").mkdir()
        (app / "tests" / "deep" / "test_too_deep.py").write_text("raise SystemExit(9)\n", encoding="utf-8")
        # the map's own tools: a test beside them, and not one of any other directory of scripts/
        for where, name, body in (("ui-coverage", "test_map_tool.py", 'if __name__ == "__main__":\n    print("fine")\n'),
                                  ("ops", "test_elsewhere.py", "raise SystemExit(9)\n")):
            (tmp / "scripts" / where).mkdir(parents=True)
            (tmp / "scripts" / where / name).write_text(body, encoding="utf-8")
        got = {t.name: run(t, tmp)[0] for t in discover(tmp)}
        want = {"test_fails.py": "FAIL", "test_needs.py": "NOT RUN", "test_no_runner.py": "NOT RUN",
                "test_live_name.py": "NOT RUN", "test_loopback.py": "FAIL", "test_cannot_run.sh": "NOT RUN",
                "test_no_browser.py": "NOT RUN", "test_skips_itself.py": "NOT RUN",
                "test_fails_beside_a_skip.py": "FAIL" if has_pytest else "NOT RUN",
                "test_passes.py": "PASS", "test_beside.py": "PASS", "test_below.py": "PASS", "ui-selfcheck.py": "PASS",
                "catalog_selftest.py": "PASS", "connect-selftest.py": "PASS", "test_map_tool.py": "PASS"}
        ok = got == want and check(tmp, strict=False) == 1
        # several at a time (G72_JOBS): the same verdicts as one at a time, and the gate as red
        par, par_alone = run_all(discover(tmp), tmp, 3)
        parallel = [{t.name: v[0] for t, v in par.items()} == want, par_alone == [],
                    check(tmp, strict=False, jobs=3) == 1]
        # a pytest failure is still told by its own FAILED line (-rfEs keeps pytest's -rfE: with -rs alone the reason
        # was «1 failed, 1 skipped in …», the second reader of DGO-2511); and in an image a module that skipped itself
        # is NOT RUN as it is here
        if has_pytest:
            ok = ok and "test_fails" in run(plane / "test_fails_beside_a_skip.py", tmp)[1]
        ok = ok and verdict_in_image(
            5, "SKIPPED [1] t.py:2: could not import 'speechbrain': No module named 'speechbrain'\n1 skipped in 0.12s\n",
            "asr") == ("NOT RUN", "its image (asr) has no `speechbrain` either")
        (plane / "test_fails.py").unlink()
        (plane / "test_loopback.py").unlink()
        (plane / "test_fails_beside_a_skip.py").unlink()
        # the skip's reason is the test's own: the package it asked for, read off pytest's -rs line
        if has_pytest:
            ok = ok and "a_package_no_machine_has" in run(plane / "test_skips_itself.py", tmp)[1]
        ok = ok and check(tmp, strict=False) == 0 and check(tmp, strict=True) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # …a test that FAILS beside the others and passes alone is run again, counted by that run, and named; a test that
    # fails alone too stays a failure; never two tests of one directory at once; one at a time, nothing is run twice
    def stand_in():
        calls, busy, worst, lock = defaultdict(int), defaultdict(int), defaultdict(int), threading.Lock()

        def runner(t, _repo):
            with lock:
                calls[t.name] += 1
                busy[t.parent] += 1
                worst[t.parent] = max(worst[t.parent], busy[t.parent])
            time.sleep(0.05)
            with lock:
                busy[t.parent] -= 1
            if t.name == "test_shy.py" and calls[t.name] == 1:
                return "FAIL", "a port in use"
            if t.name == "test_hang.py":
                return "FAIL", "still running after 900 s"
            if t.name == "test_vanish.py":       # fails beside the others, and alone says it could not run
                return ("FAIL", "assert 1 == 2") if calls[t.name] == 1 else ("NOT RUN", "needs node")
            return ("FAIL", "assert 1 == 2") if t.name == "test_broken.py" else ("PASS", "fine")
        return runner, calls, worst

    fake = ([pathlib.Path("/x/a") / n for n in ("test_1.py", "test_2.py", "test_shy.py")]
            + [pathlib.Path("/x/b") / n for n in ("test_3.py", "test_broken.py", "test_hang.py", "test_vanish.py")])
    runner, calls, worst = stand_in()
    res, alone = run_all(fake, pathlib.Path("/x"), 2, runner=runner)
    parallel += [res[fake[2]][0] == "PASS" and "passed ALONE" in res[fake[2]][1] and alone == [fake[2]],
                 res[fake[4]][0] == "FAIL" and calls["test_broken.py"] == 2,
                 max(worst.values()) == 1, all(res[t][0] == "PASS" for t in (fake[0], fake[1], fake[3])),
                 res[fake[5]][0] == "FAIL" and calls["test_hang.py"] == 1,          # a hang is not asked twice
                 res[fake[6]][0] == "FAIL" and "alone too" in res[fake[6]][1]]       # NOT RUN erases no failure
    runner, calls, _ = stand_in()
    res, alone = run_all(fake, pathlib.Path("/x"), 1, runner=runner)
    parallel += [res[fake[2]][0] == "FAIL" and alone == [] and max(calls.values()) == 1]
    ok = ok and all(parallel)
    # …a measured budget's reach at the runner's load (--reach, DGO-3836): the measurement scaled by the load per core
    # above 1, the budget capped as the run caps it; a budget of its own that nobody measured is said, never passed
    # over; a file with neither says nothing
    budgets: list = []
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        measured, plain, over = tmp / "test_measured.py", tmp / "test_plain.py", tmp / "test_over.py"
        bare, odd = tmp / "test_bare.py", tmp / "test_odd.py"
        measured.write_text('G72_TIMEOUT_S = 1800\nG72_MEASURED = "600 s at load 8 on 4 cores (a stand-in)"\n',
                            encoding="utf-8")
        plain.write_text("G72_TIMEOUT_S = 1800\n", encoding="utf-8")
        over.write_text('G72_TIMEOUT_S = 5000\nG72_MEASURED = "1000 s at load 2 on 4 cores (a stand-in)"\n',
                        encoding="utf-8")
        bare.write_text('if __name__ == "__main__":\n    print("fine")\n', encoding="utf-8")
        odd.write_text('G72_TIMEOUT_S = 1800\nG72_MEASURED = "600 s at load 1.2.3 on 4 cores (a typo)"\n',
                       encoding="utf-8")

        def at(load: float) -> dict:
            return {"load": (99.0, load, 0.0), "cores": 4, "avail_mb": 1, "limit_mb": None, "used_mb": None}
        budgets = [reach(measured, at(8.0)) == ("in reach", "600 s at load 8 on 4 cores comes to ~600 s at load 8 on 4; "
                                                            "its budget is 1800 s"),
                   reach(measured, at(20.0))[0] == "in reach" and "~1500 s" in reach(measured, at(20.0))[1],
                   reach(measured, at(28.0))[0] == "OUT OF REACH" and "~2100 s" in reach(measured, at(28.0))[1],
                   "~300 s" in reach(measured, at(1.0))[1],      # a lighter runner than the measured one
                   reach(plain, at(1.0)) == ("UNMEASURED", "its own budget of 1800 s was never measured: no line "
                                                           '`G72_MEASURED = "<s> s at load <l> on <n> cores (…)"` beside it'),
                   reach(odd, at(1.0))[0] == "UNMEASURED",       # a measurement it cannot read: said, no crash
                   reach(bare, at(28.0)) is None,
                   # the budget a file declares past G72's ceiling is the ceiling, here as in the run
                   reach(over, at(8.0)) == ("OUT OF REACH", "1000 s at load 2 on 4 cores comes to ~2000 s at load 8 "
                                                            f"on 4; its budget is {G72_TIMEOUT_MAX_S} s")]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = ok and all(budgets)
    # …and the half that runs a test in its app's image: which image, and what its answer means
    built = {"apps/mail": "mail-all", "apps/mail/mailapi": "mailapi", "platform-base/console": "console"}
    image = [
        image_for("apps/mail/mailapi/test_latency_cache.py", built) == ("apps/mail/mailapi", "mailapi"),   # the deepest
        image_for("apps/mail/tests/test_x.py", built) == ("apps/mail", "mail-all"),
        image_for("apps/mailbox/test_x.py", built) is None,              # a name that only starts the same
        image_for("apps/drive/test_x.py", built) is None,                # an app this office does not build
        verdict_in_image(0, "17 passed in 0.4s", "console") == ("PASS", "in its image (console): 17 passed in 0.4s"),
        verdict_in_image(1, "E  assert 1 == 2\n1 failed", "console")[0] == "FAIL",
        verdict_in_image(1, "ModuleNotFoundError: No module named 'cv2'", "console")[0] == "NOT RUN",
        verdict_in_image(1, "No module named '@deepseek-ai/dsh-session' — the harness is not installed here", "x")
        == ("NOT RUN", "its image (x) has no `@deepseek-ai/dsh-session` either"),
        verdict_in_image(1, "requests.exceptions.ConnectionError: … Connection refused", "apitools")[0] == "NOT RUN",
        verdict_in_image(1, "gaierror: nodename nor servname provided, or not known", "bina-ds")[0] == "NOT RUN",
        verdict_in_image(1, "Error: getaddrinfo ENOTFOUND bina-ds", "n8n")[0] == "NOT RUN",   # node's words
        verdict_in_image(1, "Error: getaddrinfo ENOTFOUNDS", "n8n")[0] == "FAIL",             # …only those
        # a test that says in its image too that it could not run is NOT RUN there, with its reason (DGO-4443)…
        verdict_in_image(2, "NOT RUN no bundle here — it is another image's", "bina-claude")
        == ("NOT RUN", "in its image (bina-claude): no bundle here — it is another image's"),
        # …and `NOT RUN:` with a colon is a note inside a test that means to fail, in an image as here
        verdict_in_image(1, "NOT RUN: no visible edge\nAssertionError: the edge trusted a forged header",
                         "traefik")[0] == "FAIL",
        # a failing run is told by its first FAIL and the line under it, not by a later group's PASS
        said_failure("PASS pricing\nFAIL race\n    exactly one wins: [10] []\nPASS plane\n", "PASS plane")
        == "FAIL race — exactly one wins: [10] []",
        said_failure("all good\nexit 3\n", "exit 3") == "exit 3",
        # a crash keeps its exception (the last line), and a passed assert in pytest's listing is no reason
        said_failure('Traceback (most recent call last):\n  File "x.py", line 4, in <module>\nValueError: bad config\n',
                     "ValueError: bad config") == "ValueError: bad config",
        said_failure("    assert f(1) == 2\n>   assert f(2) == 4\nE   assert 5 == 4\nFAILED t.py::test_f - assert 5 == 4\n",
                     "1 failed in 0.1s") == "FAILED t.py::test_f - assert 5 == 4",
        # an indented FAIL line takes no sibling PASS as its reason (connections' test_broker prints "  FAIL  x")
        said_failure("  PASS  a\n  FAIL  b   got 3\n  PASS  c\n", "  PASS  c") == "FAIL  b   got 3",
        # a failing unittest case is told WITH its own reason — the exception line and what the program said under
        # it — and not by its name alone (DGO-2367: a red of the line that nobody could read); a credential-shaped
        # run in that message never reaches the log, and the separator and the count are not taken for a reason
        said_failure("test_b (m.T.test_b) ... FAIL\n\n" + "=" * 70 + "\nFAIL: test_b (m.T.test_b)\n" + "-" * 70
                     + '\nTraceback (most recent call last):\n  File "x.py", line 9, in test_b\n'
                     "    self.assertEqual(p.returncode, 0, p.stderr)\nAssertionError: 2 != 0 : \n"
                     "guard: the .env was not found\nkey=" + "A1b2" * 10 + "\n\n" + "-" * 70
                     + "\nRan 2 tests in 0.1s\n\nFAILED (failures=1)\n", "FAILED (failures=1)")
        == "FAIL: test_b (m.T.test_b) — AssertionError: 2 != 0 : | guard: the .env was not found | key=«…»",
        said_failure("FAIL: test_c (m.T.test_c)\n" + "-" * 70 + "\nAssertionError: 1 != 2\n\n" + "-" * 70
                     + "\nRan 1 test in 0.0s\n", "x") == "FAIL: test_c (m.T.test_c) — AssertionError: 1 != 2",
    ]
    ok = ok and all(image)
    # …and the reason is the failing case's OWN, with nothing credential-shaped in it (the second reader of f57a65378)
    rule, dash = "=" * 70, "-" * 70
    tb = 'Traceback (most recent call last):\n  File "x.py", line 9, in test\n'
    case = lambda kind, name, body: f"{rule}\n{kind}: {name} (m.T.{name})\n{dash}\n{body}\n"   # noqa: E731
    thread = "Exception in thread Thread-1 (serve):\n" + tb + "ConnectionResetError: [Errno 104] reset by peer\n"
    two = (thread + case("ERROR", "test_a", tb + "    d['x']\nKeyError: 'x'\n") + case("FAIL", "test_b", tb + "AssertionError: 1 != 2\n")
           + dash + "\nRan 2 tests in 0.1s\n\nFAILED (failures=1, errors=1)\n")
    bare = case("FAIL", "test_b", tb + "    assert 0\nAssertionError\n") + case("FAIL", "test_e", tb + "AssertionError: another case's words\n")
    chain = case("ERROR", "test_c", tb + "KeyError: 'x'\n\nDuring handling of the above exception, another exception occurred:\n\n"
                 + tb + "RuntimeError: the door is shut\n")
    quoted = case("FAIL", "test_d", tb + 'AssertionError: 1 != 0 : Traceback (most recent call last):\n  File "prog.py", line 2, in <module>\n'
                  "    main()\nValueError: no office here\n")
    listing = ("_____ test_f _____\n\n    def test_f():\n>       assert door() == 4\nE       assert 5 == 4\nE        +  where 5 = door()\n\n"
               "t.py:3: AssertionError\n=== short test summary info ===\n")
    long_why = "FAILED t.py::test_g - AssertionError: the door said" + " no and again" * 12
    name = "FAIL: test_a_relative_office_env_is_recorded_whole (scripts.test_host_memory_guard.T.test_plan_v040_keys_are_never_reused)"
    told = case("FAIL", "test_b", "").replace(dash, "The door answers a known caller.\n" + dash) + tb + "AssertionError: shut\n"
    cause = case("ERROR", "test_c", tb + "KeyError: 'x'\n\nThe above exception was the direct cause of the following exception:\n\n"
                 + tb + "RuntimeError: the door is shut\n")
    served = "Exception occurred during processing of request from ('127.0.0.1', 5)\n" + tb + "BrokenPipeError: [Errno 32] Broken pipe\n"
    setup = ("_____ ERROR at setup of TestB.test_x _____\nE   RuntimeError: no db\n_____ TestA.test_x _____\nE   assert 1 == 2\n"
             "FAILED t.py::TestA::test_x\n")
    secret_id = case("FAIL", "test_browser42_signin_300ms_35x32_n8ns", tb + "AssertionError: REDIS_PASSWORD=S3cr3t99\n")
    # the CPU this process spent, not the wall clock: a pattern that crawls crawls on the CPU, and a loaded runner
    # stretches only the wall (at load 30 on the HP's 6 cores the wall clock passed 2 s once in four runs, DGO-3836)
    began = time.process_time()
    for hard in ("key_" * 500, "token" * 400, "pass-" * 400, "9f" * 1000, "a://" * 500, "%" * 2000, "x@" * 1000):
        mask(hard)
    quick = time.process_time() - began
    real = pathlib.Path(tempfile.mkdtemp())
    try:
        (real / "test_real.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_door(self):\n"
            "        self.assertEqual(2, 0, 'guard: the .env was not found\\nREDIS_PASSWORD=S3cr3t99')\n\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
        ran = run(real / "test_real.py", real)
    finally:
        shutil.rmtree(real, ignore_errors=True)
    reasons = [
        # another case's exception, and a thread's, are never this case's reason; unittest's ERROR block comes first
        said_failure(two, "x") == "ERROR: test_a (m.T.test_a) [the first of 2 failing] — KeyError: 'x'",
        said_failure(bare, "x") == "FAIL: test_b (m.T.test_b) [the first of 2 failing] — AssertionError",
        said_failure(chain, "x") == "ERROR: test_c (m.T.test_c) — RuntimeError: the door is shut",
        said_failure(quoted, "x").endswith("| main() | … ValueError: no office here"),
        said_failure(thread + tb + "ValueError: bad config\n", "ValueError: bad config") == "ValueError: bad config",
        said_failure(thread + "exit 3\n", "exit 3") == "exit 3",
        # a line cut at its start gives way to its whole reason, and is not printed twice
        said_failure(tb + "ValueError: " + "bad config, " * 12 + "\n", "ValueError: " + "bad config, " * 12).count("ValueError") == 1,
        # pytest: the summary line whole, and the listing's E lines only for what the line does not say
        said_failure(listing + "FAILED t.py::test_f - assert 5 == 4\n", "x") == "FAILED t.py::test_f - assert 5 == 4 — +  where 5 = door()",
        said_failure(listing + "FAILED t.py::test_f\n", "x") == "FAILED t.py::test_f — assert 5 == 4 | +  where 5 = door()",
        said_failure(listing + "FAILED t.py::test_other\n", "x") == "FAILED t.py::test_other",
        said_failure(long_why + "\n", "x") == long_why,
        # node's own runner, both reporters: the case and its error, never the brace its dump ends with
        said_failure("✖ outer (2ms)\n✔ good (1ms)\nℹ fail 1\n\n✖ failing tests:\n\ntest at a.mjs:2:5\n✖ inner one (1.6ms)\n"
                     "  AssertionError [ERR_ASSERTION]: 1608 ms: git\n      at x (a.mjs:1:1) {\n    diff: 'simple'\n  }\n", "}")
        == "inner one — AssertionError [ERR_ASSERTION]: 1608 ms: git",
        said_failure("TAP version 13\n    not ok 1 - inner one\n      ---\n      error: 'one is not two'\n      ...\nnot ok 2 - outer\n"
                     "  ---\n  error: '1 subtest failed'\n  ...\n# fail 1\n", "# fail 1") == "inner one — one is not two",
        said_failure("TAP version 13\nnot ok 1 - second\n  ---\n  error: |-\n    boom\n    line two\n  ...\n", "x") == "second — boom",
        said_failure("✖ a mark in a script's own words\n}\n", "}") == "}",
        # what a credential looks like, and what only looks long
        mask("redis-cli -a S3cr3tPassw0rd! ping") == "redis-cli -a «…» ping",
        mask("Command '['redis-cli', '-a', 'S3cr3t', 'ping']' returned 1") == "Command '['redis-cli', '-a', '«…»', 'ping']' returned 1",
        mask("postgresql://user:CHANGE_ME@db/n8n") == "postgresql://«…»@db/n8n",
        mask("Authorization: Basic REDACTED") == "Authorization: «…»",
        mask("got Bearer abcDEF123456 back") == "got Bearer «…» back",
        mask("REDIS_PASSWORD=S3cr3t99") == "REDIS_PASSWORD=«…»",
        mask("{'api_key': 'abc', 'n': 1}") == "{'api_key': '«…»', 'n': 1}",
        mask("GET /x?token=abc123&y=1") == "GET /x?token=«…»",
        mask("id d43e771b-3d52-4f80-b67c-412259bb6dd2") == "id «…»",
        mask("x " + "aB3/" * 10) == "x «…»",
        mask('{"password":"hunter2"}') == '{"password":"«…»"}',
        mask("run ['redis-server', '--requirepass', 'S3cr3t99']") == "run ['redis-server', '--requirepass', '«…»']",
        mask("mysql --password 'S3cr3t' -e x") == "mysql --password '«…»' -e x",
        mask("MYSQL_PWD=S3cr3t99 mysql") == "MYSQL_PWD=«…» mysql",
        mask("curl -u admin:REDACTED http://x") == "curl -u «…» http://x",
        mask("Cookie: lang=he; sid=abc123def456") == "Cookie: «…»",
        mask("Authorization: ApiKey abc123") == "Authorization: «…»",
        mask("POSTGRES_PASSWORD=Xy7&kLm9;Qw") == "POSTGRES_PASSWORD=«…»",
        mask("expected 94ffa5224e1c0d3b5a6f7e8d9c0b1a2f3e4d5c6b here") == "expected 94ffa5224… here",
        mask("mail to person85@example.com, call 054-1234567") == "mail to «…», call «…»",
        all(mask(s) == s for s in (name, "/home/runner/work/digital-office/digital-office/.env", "KeyError: 'x'",
                                   "FAILED apps/x/test_token.py::test_token_is_read - assert 1 == 2", "no such key: office_name",
                                   "keys=3", "basic authentication failed", rule, "apps/project-pln/plans/v040b.yaml",
                                   "{'key': 'ui.title'} != {'key': 'ui.name'}", "max_tokens: 128000", "prompt_tokens=15234",
                                   "invalid token: expired", "--token is required", "missing key: 'office_name'",
                                   "playwright@1.51.0", "COMPOSE_PROJECT_NAME=dgo2", "DOCKER_MIN_API_VERSION=1.24",
                                   "scripts/test_n8n_blueprint_cache.py", "test_browser42_signin_300ms_35x32_n8ns",
                                   "PWD=/home/runner/work", "404 != 200")),
        quick < 2.0,                                 # seven lines built to make a pattern crawl, in all
        # a case's name is never masked, its reason always; a docstring's line between the two changes nothing
        said_failure(secret_id, "x") == "FAIL: test_browser42_signin_300ms_35x32_n8ns (m.T.test_browser42_signin_300ms_35x32_n8ns)"
                                        " — AssertionError: REDIS_PASSWORD=«…»",
        said_failure(told, "x") == "FAIL: test_b (m.T.test_b) — AssertionError: shut",
        said_failure(cause, "x") == "ERROR: test_c (m.T.test_c) — RuntimeError: the door is shut",
        said_failure("\x1b[31mFAIL race\x1b[0m\n    \x1b[2mone wins\x1b[0m\n", "x") == "FAIL race — one wins",
        # a traceback a server logged is not why the run failed; one the run ENDED on is
        said_failure(served + "3 of 20 checks failed\n", "3 of 20 checks failed") == "3 of 20 checks failed",
        said_failure(tb + "BrokenPipeError: [Errno 32] Broken pipe\n" + "served one more\n" * 8 + "3 of 20 checks failed\n",
                     "3 of 20 checks failed") == "3 of 20 checks failed",
        said_failure(setup, "x") == "FAILED t.py::TestA::test_x — assert 1 == 2",
        len(said_failure(case("FAIL", "test_b", tb + "AssertionError: " + "the door said no, " * 60 + "\n"), "x"))
        == len("FAIL: test_b (m.T.test_b) — ") + PART_MAX,
        len(said_failure(case("FAIL", "test_" + "b" * 150, tb + "AssertionError: " + "the door said no, " * 60 + "\n"), "x")) == SAID_MAX,
        unlike("404 != 200") != unlike("500 != 200") and unlike("/tmp/tmpab12/office.env") != unlike("/tmp/tmpzz99/platform.state.yaml"),
        # the two lanes say it the same way, at one length; and a real failing file, through run()
        verdict_in_image(1, bare, "console")
        == ("FAIL", "in its image (console): FAIL: test_b (m.T.test_b) [the first of 2 failing] — AssertionError"),
        ran[0] == "FAIL" and ran[1].startswith("FAIL: test_door (__main__.T")
        and ran[1].endswith(" — AssertionError: 2 != 0 : guard: the .env was not found | REDIS_PASSWORD=«…»"),
        unlike("in /tmp/tmpab12/x after 3 s") == unlike("in /tmp/tmpzz99/x after 14 s"),
    ]
    ok = ok and all(reasons)
    # what a passing test read, recorded (wci-204): a file opened, a module imported (its source, for a cached .pyc) and
    # a file whose existence was asked under the checkout are files, a path asked that was not there is absent, a folder
    # listed, a pattern's fixed folder and a folder only asked whether it is there are listings — unless something read
    # lies in it — and the test is one of its own files; what lies outside the checkout, a failing test and a test with
    # no trace are not recorded — nor one whose untraced child (bash, node) ran in the checkout or was handed a path of
    # it (an argument, its environment, a traced child handed it), nor one with a trace that is not whole (a killed
    # process, a broken file, a start not read, a traced child with no file, a Python before 3.11); a child elsewhere
    # and a traced Python child leave a test held; every verdict is kept beside it
    recorded = []
    with tempfile.TemporaryDirectory() as tdir:
        names = ("test_fake.py", "test_red.py", "test_quiet.py", "test_blind.py", "test_named.py", "test_env.py",
                 "test_odd.py", "test_gone.py", "test_broken.py", "test_lost.py", "test_old.py", "test_handed.py")
        (fake, failing, silent, blind, named, given, odd, gone, broken, lost, old,
         handed) = (REPO / "apps" / "zz-none" / n for n in names)
        children = {fake: [{"argv": ["git", "init", "x"], "cwd": tdir, "traced": False},
                           {"argv": [sys.executable, "x.py"], "cwd": str(REPO), "traced": True}],
                    failing: [], blind: [{"argv": ["bash", "scripts/x.sh"], "cwd": str(REPO), "traced": False}],
                    named: [{"argv": ["/usr/bin/node", str(REPO / "apps" / "x" / "t.mjs")], "cwd": tdir,
                             "traced": False}],
                    given: [{"argv": ["sh", "-c", "true"], "cwd": tdir, "env": [str(REPO / "bin")], "traced": False}],
                    odd: [{"argv": ["x"], "cwd": "", "traced": False, "unknown": True}],
                    lost: [{"argv": [sys.executable, "x.py"], "cwd": tdir, "traced": True}],
                    old: [],
                    handed: [{"argv": [sys.executable, "x.py"], "cwd": tdir, "env": [str(REPO)], "traced": True},
                             {"argv": ["git", "init", "x"], "cwd": tdir, "traced": False}]}
        for t, spawned in children.items():
            (pathlib.Path(tdir) / (trace_slug(t.relative_to(REPO).as_posix()) + ".1.2.json")).write_text(json.dumps({
                "cwd": str(REPO), "modules": [str(REPO / "scripts" / "refactor" / "plane-tests-lint.py")],
                "seen": {str(REPO / "scripts" / "refactor" / "GATES.md"): "open", str(REPO / "apps"): "os.scandir",
                         "platform-base/*/app.json": "glob.glob", str(pathlib.Path(tdir) / "elsewhere.txt"): "open",
                         str(REPO / "scripts" / "ci" / "gates.sh"): "stat",
                         str(REPO / "apps" / "zz-none" / "conftest.py"): "absent",
                         str(REPO / "apps" / "zz-none" / "sub"): "statdir", str(REPO / "scripts" / "ci"): "statdir",
                         str(REPO): "statdir",
                         str(REPO / "scripts" / "refactor" / "__pycache__" / "x.cpython-312.pyc"): "open"},
                "spawned": spawned, "existence": t != old}), encoding="utf-8")
        for t in (fake, handed):  # the file of the traced Python each started (lost's never wrote one)
            (pathlib.Path(tdir) / (trace_slug(t.relative_to(REPO).as_posix()) + ".3.4.json")).write_text(
                json.dumps({"cwd": tdir, "seen": {}, "spawned": [], "modules": [], "existence": True}), encoding="utf-8")
        for t, text in ((gone, json.dumps({"incomplete": True})), (broken, "{\"seen\": {")):
            (pathlib.Path(tdir) / (trace_slug(t.relative_to(REPO).as_posix()) + ".1.2.json")).write_text(
                text, encoding="utf-8")
        verdicts = {t: ("PASS", "", 0.0) for t in (fake, silent, blind, named, given, odd, gone, broken, lost, old,
                                                    handed)}
        verdicts[failing] = ("FAIL", "", 2.3)
        out = record_reads(verdicts, REPO, tdir)
        doc = json.loads(out.read_text(encoding="utf-8")) if out else {}
        got_pkgs = doc.get("packages") or {}
        entry = got_pkgs.get("apps/zz-none/test_fake.py") or {}
        said = json.loads(record_verdicts(verdicts, REPO, tdir).read_text(encoding="utf-8"))
        recorded = [
            out is not None and re.fullmatch(r"[0-9a-f]{40}", doc.get("head", "")) is not None,
            sorted(got_pkgs) == ["apps/zz-none/test_fake.py"],  # the red test, the silent one, the unheld six are not
            entry.get("files") == ["apps/zz-none/test_fake.py", "scripts/ci/gates.sh", "scripts/refactor/GATES.md",
                                   "scripts/refactor/plane-tests-lint.py", "scripts/refactor/x.py"],
            entry.get("dirs") == ["apps", "apps/zz-none/sub", "platform-base"],  # scripts/ci and the top: read in them
            entry.get("absent") == ["apps/zz-none/conftest.py"],
            doc.get("unheld") == {"apps/zz-none/test_blind.py": "started bash in the checkout",
                                  "apps/zz-none/test_named.py": "started node in the checkout",
                                  "apps/zz-none/test_env.py": "started sh in the checkout",
                                  "apps/zz-none/test_odd.py": "x (its start could not be read)",
                                  "apps/zz-none/test_gone.py": "a process of it ended without its exit handlers",
                                  "apps/zz-none/test_broken.py": "a trace that cannot be read",
                                  "apps/zz-none/test_lost.py": "a Python it started left no trace",
                                  "apps/zz-none/test_old.py": "a Python before 3.11, whose existence checks the "
                                                              "tracer does not see",
                                  "apps/zz-none/test_handed.py": "a Python it started was handed the checkout, and a "
                                                                 "program the tracer cannot follow ran"},
            said.get("apps/zz-none/test_red.py") == ["FAIL", 2.3] and len(said) == 12,
        ]
    ok = ok and all(recorded)
    print(f"  the reads of a passing test, recorded: {sum(recorded)}/{len(recorded)}"
          + ("" if all(recorded) else f" — got {doc}"))
    print("\nplane-tests-lint self-test: "
          + ("16/16 outcomes told apart (planes, apps, self-tests, the map's tools, a live name, a refused loopback, a browser playwright has not, a test that says it could not run, a pytest module that skips itself, a failure beside a skip); a failing test fails the gate, an unrunnable one "
             f"only under --strict; {sum(parallel)}/{len(parallel)} several at a time; "
             f"{sum(budgets)}/{len(budgets)} a measured budget's reach at the runner's load; "
             f"{sum(image)}/{len(image)} about a test's own image; "
             f"{sum(reasons)}/{len(reasons)} a failing test's own reason, masked"
             if ok else "FAILED — got " + str(got) + " · several at a time " + str(parallel)
             + " · budgets " + str(budgets) + " · image cases " + str(image) + " · reason cases " + str(reasons)))
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="a test that could not be run here is a failure")
    ap.add_argument("--in-images", action="store_true",
                    help="on an office: a test this machine cannot run is run in its own app's image")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--reach", action="store_true",
                    help="say the runner's load and memory, and each measured budget in or out of reach at that load")
    a = ap.parse_args()
    if a.reach:
        return say_reach(REPO)
    return self_test() if a.self_test else check(REPO, a.strict, a.in_images)


if __name__ == "__main__":
    sys.exit(main())
