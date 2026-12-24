#!/usr/bin/env python3
"""test_guard.py — what a test's processes left at exit: a line to the internet, a thread that died, a daemon thread
still running (DGO-3654)

Three of v0.4.3's seven reds (2026-12-19/20) were a test that printed «OK» and then died: a daemon thread printing a
traceback at exit (apps/sites/test_public_bundle.py, 3 of 48 runs) and a daemon thread inside a real TLS line to
api.telegram.org at teardown (apps/azaria-group/relay/test_route_ack.py, 15 of 48). Each cost the release owner a
candidate and about two hours. The crash is chance; its cause is there on every run. G72 (scripts/refactor/
plane-tests-lint.py) runs each Python test with the exit guard of scripts/ci/trace/sitecustomize.py (DGO_TEST_GUARD),
and this file reads what it wrote and judges it:

  net     a public name looked up or a public address connected to — a test is offline. The attempt is recorded, so
          the finding is the same on a machine with no network. A NEW one fails the test.
  died    a thread that died on an exception nobody caught. A NEW one fails the test.
  daemon  a daemon thread still alive at exit, with where it stood — said, never a verdict: whether it is still there
          is a matter of timing, and a red on it would be a flake of its own.

What is known is in BASELINE ({kind: {test: why}}), and it only falls: a test that no longer does what the baseline
says is named, to be taken out. With no BASELINE file every finding is said and none fails (the first stage of a
tightening, AGENTS.md rule 8).

    python3 scripts/ci/test_guard.py <test.py>…   run each with the guard, as G72 does, and say what it left

As a module: prepare(env, tracer) → a folder; collect(folder) → findings; judge(test, findings, baseline) → (the
findings that fail it, the lines to say); stale(found, ran, baseline) → the baseline entries no longer true.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[2]
TRACER = REPO / "scripts" / "ci" / "trace"
BASELINE = REPO / "scripts" / "refactor" / "test-guard-baseline.json"
REFUSED = ("net", "died")
WORDS = {"net": "opened a line to the internet", "died": "a thread died on an exception nobody caught",
         "daemon": "a daemon thread was still running at exit"}


def prepare(env: dict, tracer: pathlib.Path = TRACER) -> str:
    """Puts the guard in env (the tracer's folder first on PYTHONPATH, DGO_TEST_GUARD); the folder it writes into."""
    folder = tempfile.mkdtemp(prefix="g72-guard-")
    parts = [p for p in (env.get("PYTHONPATH") or "").split(os.pathsep) if p]
    if str(tracer) not in parts:
        env["PYTHONPATH"] = os.pathsep.join([str(tracer)] + parts)
    env["DGO_TEST_GUARD"] = os.path.join(folder, "g")
    return folder


def collect(folder: str | None) -> dict[str, list[str]]:
    """{kind: [what]} from every process of the test that left a file; the folder is removed."""
    found: dict[str, list[str]] = {}
    if not folder:
        return found
    try:
        for f in sorted(pathlib.Path(folder).glob("g.*.json")):
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for kind in WORDS:
                for what in doc.get(kind) or []:
                    if isinstance(what, str) and what not in found.setdefault(kind, []):
                        found[kind].append(what)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return {k: v for k, v in found.items() if v}


def baseline(path: pathlib.Path = BASELINE) -> dict | None:
    """The known findings, {kind: {test: why}}; None when there is no file (every finding is said, none fails)."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}                                   # a file that cannot be read knows nothing: every finding is new
    return {k: v for k, v in doc.items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def judge(test: str, found: dict[str, list[str]], known: dict | None) -> tuple[list[str], list[str]]:
    """(the findings that fail the test, the lines to say under it)."""
    refused, said = [], []
    for kind, whats in found.items():
        new = known is not None and kind in REFUSED and test not in (known.get(kind) or {})
        line = f"{WORDS[kind]}: {', '.join(whats[:4])}" + (f" (+{len(whats) - 4})" if len(whats) > 4 else "")
        if new:
            refused.append(line)
        said.append(("NEW — " if new else "") + line)
    return refused, said


def stale(found: dict[str, dict], ran: set[str], known: dict | None) -> list[str]:
    """Baseline entries a test that RAN no longer bears out: each is to be taken out, so the baseline only falls."""
    out = []
    for kind in REFUSED:
        for test in sorted((known or {}).get(kind) or {}):
            if test in ran and kind not in (found.get(test) or {}):
                out.append(f"{kind} {test}")
    return out


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    known, rc = baseline(), 0
    for t in argv:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        folder = prepare(env)
        try:
            r = subprocess.run([sys.executable, t], cwd=REPO, env=env, capture_output=True, text=True, timeout=1800)
            code = r.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
        found = collect(folder)
        path = pathlib.Path(t).resolve()
        # the baseline names a test by its path in the checkout; one outside it is judged by its own path
        rel = path.relative_to(REPO).as_posix() if path.is_relative_to(REPO) else path.as_posix()
        refused, said = judge(rel, found, known)
        print(f"{'FAIL' if refused else 'ok':4}  {t}  (exit {code})")
        for line in said:
            print(f"      {line}")
        rc |= bool(refused)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
