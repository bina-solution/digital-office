#!/usr/bin/env python3
"""test_g72_shadow.py — G72's selector in shadow says what it would run and every red it would have skipped, and
decides nothing (scripts/ci/g72-shadow.sh; DGO-2582, plans/ci-wheel.yaml wci-203; the owner's msg 2171).

    python3 scripts/test_g72_shadow.py

A throwaway checkout holds G72 (plane-tests-lint.py, for its discovery), the script and three tests; the last green is
its first commit, HEAD its second. `dgo` is a stub on DGO_BIN that answers what it is told, so what is held here is the
script's own reading, never the selector's (internal/ci units_test.go holds that):
  * with the green's record kept: the selection is printed, a red outside it is a MISS, a red inside it is not;
  * with no record of the green: the stub is asked with no inputs, and its ALL is said with why — no miss can be;
  * this run's record is kept under HEAD, and only the newest ten are;
  * no log, or a log with no tests: said, exit 0 — a shadow never fails its job.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        fails += 1
        for line in detail.splitlines()[-12:]:
            print("      | " + line)


def git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


def checkout(tmp: pathlib.Path) -> tuple[pathlib.Path, str, str]:
    co = tmp / "co"
    for rel in ("scripts/refactor/plane-tests-lint.py", "scripts/ci/g72-shadow.sh"):
        (co / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, co / rel)
    for rel in ("apps/a/test_one.py", "apps/b/test_two.py", "apps/c/test_three.sh"):
        (co / rel).parent.mkdir(parents=True, exist_ok=True)
        (co / rel).write_text("# a test\n", encoding="utf-8")
    git(co.parent, "init", "-q", str(co))
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        git(co, "config", k, v)
    git(co, "add", "-A")
    git(co, "commit", "-qm", "green")
    green = git(co, "rev-parse", "HEAD")
    (co / "apps/b/test_two.py").write_text("# a test, changed\n", encoding="utf-8")
    git(co, "commit", "-qam", "head")
    git(co, "update-ref", "refs/remotes/origin/green/dgo-stable", green)
    return co, green, git(co, "rev-parse", "HEAD")


def stub(tmp: pathlib.Path, answer: str, why: str) -> pathlib.Path:
    s = tmp / "dgo"
    s.write_text("#!/bin/sh\n"
                 f'echo "$*" >> "{tmp}/asked"\n'
                 f"printf '%s\\n' {answer}\n"
                 f"echo 'G72: {why}' >&2\n", encoding="utf-8")
    s.chmod(0o755)
    return s


def run(co: pathlib.Path, tmp: pathlib.Path, dgo: pathlib.Path, log: str | None, trace_record: dict | None) -> str:
    trace = tmp / "trace"
    trace.mkdir(exist_ok=True)
    if trace_record is not None:
        (trace / "record.json").write_text(json.dumps(trace_record), encoding="utf-8")
    args = ["bash", "scripts/ci/g72-shadow.sh"]
    if log is not None:
        (tmp / "slow.log").write_text(log, encoding="utf-8")
        args.append(str(tmp / "slow.log"))
    env = dict(os.environ, DGO_BIN=str(dgo), G72_TRACE_DIR=str(trace), G72_RECORDS=str(tmp / "store"),
               G72_TRACE_ENV="Python 3.x")
    p = subprocess.run(args, cwd=co, env=env, capture_output=True, text=True, timeout=120)
    return f"rc={p.returncode}\n{p.stdout}{p.stderr}"


# the slow lane's log as gates.sh writes it (batch 181's proof): a failing gate's own line at two spaces, its output
# — G72's lines for each test, and its list of the ones that failed — at eight
LOG = ("  FAIL  unread-error-lint  (33 s)\n"
       "          scripts/refactor/x-lint.py:144  globs into ['traces']\n"
       "  FAIL  plane-tests-lint  (729 s)\n"
       "        PASS      apps/a/test_one.py  — ok  (0.1 s)\n"
       "        FAIL      apps/b/test_two.py  — FAIL: test_x (__main__.T.test_x) — AssertionError (alone too)\n"
       "        FAIL      apps/c/test_three.sh  — no\n"
       "        the ones that failed:\n"
       "        FAIL      apps/b/test_two.py  — FAIL: test_x (__main__.T.test_x) — AssertionError (alone too)\n")
RECORD = {"module": "g72", "head": "x", "env": "Python 3.x", "packages": {"apps/a/test_one.py": {}}}

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    (tmp / "store").mkdir()
    (tmp / "store" / f"{green}.json").write_text("{}", encoding="utf-8")
    out = run(co, tmp, stub(tmp, "apps/c/test_three.sh", "1 of 3 tests run"), LOG, RECORD)
    asked = (tmp / "asked").read_text(encoding="utf-8")
    check("the green's record is the input, with the run's Python as the env",
          f"--inputs {tmp}/store/{green}.json" in asked and "--env Python 3.x" in asked, asked + out)
    check("the selection is printed", "would run 1 of 3 — 1 of 3 tests run" in out and "would run  apps/c/test_three.sh" in out, out)
    check("a red outside the selection is a MISS, a red inside it is not",
          "MISS apps/b/test_two.py" in out and "MISS apps/c/test_three.sh" not in out and "1 miss(es); 2 red" in out, out)
    check("a failing gate's own line is not a test: no MISS for it", "MISS unread-error-lint" not in out
          and "MISS plane-tests-lint" not in out and out.count("MISS ") == 1, out)
    kept = tmp / "store" / f"{head}.json"
    check("this run's record is kept under HEAD", kept.is_file() and json.loads(kept.read_text()) == RECORD
          and "kept as " + head[:9] in out, out)
    check("a shadow never fails its job (a red and a miss: exit 0)", out.startswith("rc=0"), out)

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    out = run(co, tmp, stub(tmp, "ALL", "no record of what the tests read, made with this Python"), LOG, None)
    asked = (tmp / "asked").read_text(encoding="utf-8")
    check("no record of the green: asked with no inputs, ALL said with why, no miss can be",
          "--inputs  --env" in asked and "would run ALL 3 — no record of the last green" in out
          and "0 miss(es)" in out, asked + out)
    check("no record made in this run is said", "no record made in this run" in out, out)

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    store = tmp / "store"
    store.mkdir()
    for i in range(12):
        f = store / f"{i:040x}.json"
        f.write_text("{}", encoding="utf-8")
        os.utime(f, (1_700_000_000 + i, 1_700_000_000 + i))
    run(co, tmp, stub(tmp, "ALL", "x"), LOG, RECORD)
    left = sorted(p.name for p in store.glob("*.json"))
    check("only the newest ten records are kept, this run's among them",
          len(left) == 10 and f"{head}.json" in left and f"{0:040x}.json" not in left, "\n".join(left))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    out = run(co, tmp, stub(tmp, "ALL", "x"), None, None)
    check("no log: said, exit 0", out.startswith("rc=0") and "no slow-lane log" in out, out)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
