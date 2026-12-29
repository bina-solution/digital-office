#!/usr/bin/env python3
"""test_g72_shadow.py — G72's selector in shadow says what it would run and every red it would have skipped, and
decides nothing (scripts/ci/g72-shadow.sh; DGO-2582, plans/ci-wheel.yaml wci-203; the owner's msg 2171).

    python3 scripts/test_g72_shadow.py

A throwaway checkout holds G72 (plane-tests-lint.py, for its discovery), the script and three tests; the last green is
its first commit, HEAD its second. `dgo` is a stub on DGO_BIN that answers what it is told, so what is held here is the
script's own reading, never the selector's (apps/ci/core units_test.go holds that):
  * EVERY record kept is the input, newest first — not the last green's alone, which the line had none of for days
    (2026-12-10) — and the why says how many were made with this Python, or which Pythons the store holds instead;
  * the selection is printed with the seconds it would have cost; a red outside it is a MISS, a red inside it is not;
  * the reds are G72's results.json, every one — the log shows a failing gate's last lines only — and a results.json
    that cannot be read falls back to the log, never to «no red»;
  * each run appends one line to the ledger (shadow.jsonl): what would have run, the reds, the misses;
  * with no record, or a selector that failed: ALL said with why — no miss can be;
  * this run's record is kept under HEAD, and only the newest ten are (the last green's never pruned);
  * no log: said, exit 0 — a shadow never fails its job.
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


def stub(tmp: pathlib.Path, answer: str, why: str, rc: int = 0) -> pathlib.Path:
    s = tmp / "dgo"
    s.write_text("#!/bin/sh\n"
                 f'echo "$*" >> "{tmp}/asked"\n'
                 f"printf '%s\\n' {answer}\n"
                 f"echo 'G72: {why}' >&2\n"
                 f"exit {rc}\n", encoding="utf-8")
    s.chmod(0o755)
    return s


def keep(store: pathlib.Path, name: str, when: int, env: str = "Python 3.x") -> pathlib.Path:
    """A record in the store, made `when` seconds into the test's clock (ls -t orders by it)."""
    store.mkdir(exist_ok=True)
    f = store / f"{name}.json"
    f.write_text(json.dumps({"module": "g72", "head": name, "env": env, "packages": {"apps/a/test_one.py": {}}}),
                 encoding="utf-8")
    os.utime(f, (1_700_000_000 + when, 1_700_000_000 + when))
    return f


def run(co: pathlib.Path, tmp: pathlib.Path, dgo: pathlib.Path, log: str | None, trace_record: dict | None,
        results: dict | str | None = None) -> str:
    trace = tmp / "trace"
    trace.mkdir(exist_ok=True)
    if trace_record is not None:
        (trace / "record.json").write_text(json.dumps(trace_record), encoding="utf-8")
    if results is not None:
        (trace / "results.json").write_text(results if isinstance(results, str) else json.dumps(results),
                                            encoding="utf-8")
    args = ["bash", "scripts/ci/g72-shadow.sh"]
    if log is not None:
        (tmp / "slow.log").write_text(log, encoding="utf-8")
        args.append(str(tmp / "slow.log"))
    env = dict(os.environ, DGO_BIN=str(dgo), G72_TRACE_DIR=str(trace), G72_RECORDS=str(tmp / "store"),
               G72_TRACE_ENV="Python 3.x")
    p = subprocess.run(args, cwd=co, env=env, capture_output=True, text=True, timeout=120)
    return f"rc={p.returncode}\n{p.stdout}{p.stderr}"


def ledger(tmp: pathlib.Path) -> list[dict]:
    f = tmp / "store" / "shadow.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.is_file() else []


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
# G72's every verdict, as plane-tests-lint.py writes it beside the record: two reds the log above does not show
RESULTS = {"apps/a/test_one.py": ["FAIL", 40.0], "apps/b/test_two.py": ["FAIL", 100.0],
           "apps/c/test_three.sh": ["PASS", 60.0]}

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    older, newer = keep(tmp / "store", green, 1), keep(tmp / "store", "e" * 40, 2)
    out = run(co, tmp, stub(tmp, "apps/c/test_three.sh", "1 of 3 tests run"), LOG, RECORD)
    asked = (tmp / "asked").read_text(encoding="utf-8")
    check("every record kept is the input, newest first, with the run's Python as the env",
          f"--inputs {newer},{older} " in asked and "--env Python 3.x" in asked, asked + out)
    check("the selection is printed, with how many records it was measured from",
          "would run 1 of 3 — 1 of 3 tests run (2 record(s) made with Python 3.x, the newest eeeeeeeee)" in out
          and "would run  apps/c/test_three.sh" in out, out)
    check("a red outside the selection is a MISS, a red inside it is not",
          "MISS apps/b/test_two.py" in out and "MISS apps/c/test_three.sh" not in out and "1 miss(es); 2 red" in out, out)
    check("a failing gate's own line is not a test: no MISS for it", "MISS unread-error-lint" not in out
          and "MISS plane-tests-lint" not in out and out.count("MISS ") == 1, out)
    check("with no results.json the reds are the log's, and it says so", "read from the log (its last lines only)" in out, out)
    kept = tmp / "store" / f"{head}.json"
    check("this run's record is kept under HEAD", kept.is_file() and json.loads(kept.read_text()) == RECORD
          and "kept as " + head[:9] in out, out)
    check("a shadow never fails its job (a red and a miss: exit 0)", out.startswith("rc=0"), out)
    line = (ledger(tmp) or [{}])[-1]
    check("the ledger has the run's line: what would have run, the reds, the misses",
          len(ledger(tmp)) == 1 and line.get("head") == head and line.get("would_run") == 1 and line.get("total") == 3
          and line.get("records") == 2 and line.get("misses") == ["apps/b/test_two.py"] and line.get("all") is False
          and sorted(line.get("red") or []) == ["apps/b/test_two.py", "apps/c/test_three.sh"], json.dumps(line))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    keep(tmp / "store", green, 1)
    out = run(co, tmp, stub(tmp, "apps/c/test_three.sh", "1 of 3 tests run"), LOG, RECORD, RESULTS)
    check("the reds are G72's results.json, every one — two the log does not show are MISSes too",
          "MISS apps/a/test_one.py" in out and "MISS apps/b/test_two.py" in out and "2 miss(es); 2 red" in out
          and "read from results.json" in out, out)
    check("the seconds the selection would have cost are said", "would run 1 of 3 (~60 s of the 200 s" in out, out)
    check("each red is named in the job's log, so the release page can say which",
          "  red  apps/a/test_one.py" in out and "  red  apps/b/test_two.py" in out, out)
    line = (ledger(tmp) or [{}])[-1]
    check("…and kept in the ledger", line.get("seconds_selected") == 60.0 and line.get("seconds_all") == 200.0
          and line.get("reds_from") == "results.json" and len(line.get("misses") or []) == 2, json.dumps(line))
    out = run(co, tmp, stub(tmp, "apps/c/test_three.sh", "1 of 3 tests run"), LOG, RECORD, "{not json")
    check("a results.json that cannot be read is never «no red»: the log's reds, then",
          "MISS apps/b/test_two.py" in out and "1 miss(es); 2 red" in out and "read from the log" in out, out)
    check("a second run appends a second line", len(ledger(tmp)) == 2, json.dumps(ledger(tmp)))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    keep(tmp / "store", green, 1, env="Python 3.12.16")
    out = run(co, tmp, stub(tmp, "ALL", "no record of what the tests read, made with this Python"), LOG, None)
    check("records of another Python: ALL, and which Pythons the store holds",
          "would run ALL 3 — no record of what the tests read, made with this Python "
          "(none of the 1 record(s) here made with Python 3.x: Python 3.12.16 ×1)" in out and "0 miss(es)" in out, out)

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    out = run(co, tmp, stub(tmp, "ALL", "no record of what the tests read, made with this Python"), LOG, None)
    asked = (tmp / "asked").read_text(encoding="utf-8")
    check("no record: asked with no inputs, ALL said with why, no miss can be",
          "--inputs  --env" in asked and "would run ALL 3 — no record of what" in out and "(no record here)" in out
          and "0 miss(es)" in out, asked + out)
    check("no record made in this run is said", "no record made in this run" in out, out)

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    store = tmp / "store"
    for i in range(12):
        keep(store, f"{i:040x}", i)
    run(co, tmp, stub(tmp, "ALL", "x"), LOG, RECORD)
    left = sorted(p.name for p in store.glob("*.json"))
    check("only the newest ten records are kept, this run's among them — and the ledger is not one of them",
          len(left) == 10 and f"{head}.json" in left and f"{0:040x}.json" not in left
          and (store / "shadow.jsonl").is_file(), "\n".join(left))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    store = tmp / "store"
    for i, name in enumerate([green] + [f"{i:040x}" for i in range(1, 12)]):   # the green's record is the OLDEST
        keep(store, name, i)
    run(co, tmp, stub(tmp, "ALL", "x"), LOG, RECORD)
    left = sorted(p.name for p in store.glob("*.json"))
    check("the last green's record is never pruned, however many proofs came after it",
          f"{green}.json" in left and f"{head}.json" in left and len(left) == 11, "\n".join(left))

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    keep(tmp / "store", green, 1)
    out = run(co, tmp, stub(tmp, "", "dgo ci py-affected: unknown argument", rc=2), LOG, RECORD)
    check("a selector that failed selected nothing: ALL, with its error — never «would run 0», never a MISS",
          "would run ALL 3 — dgo ci py-affected failed: G72: dgo ci py-affected: unknown argument" in out
          and "0 miss(es)" in out and "would run 0" not in out, out)

with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    co, green, head = checkout(tmp)
    out = run(co, tmp, stub(tmp, "ALL", "x"), None, None)
    check("no log: said, exit 0", out.startswith("rc=0") and "no slow-lane log" in out and not ledger(tmp), out)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
