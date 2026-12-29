#!/usr/bin/env python3
"""test_dgo_profile_fallback.py — a profile selector that FAILS does not end `dgo run` (DGO-605).

    python3 scripts/test_dgo_profile_fallback.py        (G72 runs it; bash and python3 only)

`ensure_perf_profile` (dgo) sizes an office that has no PERFORMANCE_PROFILE by asking
platform/manager/select-profile.py, and falls back to the floor profile when the selector gives nothing. Under
`set -euo pipefail` the call had no `|| true`, so a selector that EXITS non-zero (no PyYAML, a broken file)
ended `dgo run` on that line and the fallback never spoke. This lifts the function out of dgo as it is, runs
it in bash with the same options against a selector that fails, and holds: it says the fallback, writes the
floor profile and returns 0. On the code before the fix it exits non-zero with nothing said.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def function(src: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{\n.*?^\}\n", src, re.M | re.S)
    if not m:
        sys.exit(f"FAIL  dgo has no `{name}()` any more — this test reads the function it guards")
    return m.group(0)


def run(fn: str, env_text: str):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "platform" / "manager").mkdir(parents=True)
        (root / "platform" / "manager" / "select-profile.py").write_text("import sys\nsys.exit(1)\n")
        (root / "scripts").mkdir()
        (root / "scripts" / "perf-profile-apply").write_text("import sys\nsys.exit(0)\n")
        (root / ".env").write_text(env_text)
        script = "\n".join([
            "set -euo pipefail",
            f"REPO_ROOT='{root}'; SCRIPTS='{root}/scripts'; cy=''; c0=''",
            "say() { echo \"SAY: $*\"; }",
            "npath() { printf '%s' \"$1\"; }",
            "ncores() { echo 4; }",
            "dgo_clamp_cpus_to_host() { :; }",
            fn,
            "ensure_perf_profile",
            "echo REACHED-THE-END",
        ])
        r = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
        return r, (root / ".env").read_text()


def main() -> int:
    fn = function((REPO / "dgo").read_text(encoding="utf-8"), "ensure_perf_profile")
    r, env = run(fn, "DEPLOYMENT_NAME=t\n")
    ok = (r.returncode == 0 and "falling back to the floor profile" in r.stdout and "REACHED-THE-END" in r.stdout
          and "PERFORMANCE_PROFILE=ci-small" in env)
    print(("PASS  " if ok else "FAIL  ") + "a failing profile selector falls back to the floor profile and dgo goes on"
          + ("" if ok else f"\n        rc={r.returncode} stdout={r.stdout.strip()[-300:]!r} .env={env.strip()!r}"))
    # .env.example carries an empty `PERFORMANCE_PROFILE=`: the profile fills THAT line, never adds a second (5.10:
    # four offices had both, the empty one first)
    r2, env2 = run(fn, "DEPLOYMENT_NAME=t\nPERFORMANCE_PROFILE=\nOTHER=1\n")
    lines = [ln for ln in env2.splitlines() if ln.startswith("PERFORMANCE_PROFILE=")]
    ok2 = r2.returncode == 0 and lines == ["PERFORMANCE_PROFILE=ci-small"] and "OTHER=1" in env2
    print(("PASS  " if ok2 else "FAIL  ") + "an empty PERFORMANCE_PROFILE= line is filled in place, not doubled"
          + ("" if ok2 else f"\n        rc={r2.returncode} lines={lines!r}"))
    # …and an office that still has both, in either order, is given the profile it chose (DGO-4102): perf-profile-apply
    # read the first, empty line, applied nothing on four offices, and `ensure_perf_profile` drops what it says
    ok3 = True
    for both in ("PERFORMANCE_PROFILE=\nOTHER=1\nPERFORMANCE_PROFILE=ci-small\n",
                 "PERFORMANCE_PROFILE=ci-small\nOTHER=1\nPERFORMANCE_PROFILE=\n"):
        ok3 &= applied(both)
    return 0 if ok and ok2 and ok3 else 1


def applied(env_text: str) -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for f in ("scripts/perf-profile-apply", "platform/profiles/perf-profiles.yml"):
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_bytes((REPO / f).read_bytes())
        (root / ".env").write_text(env_text)
        r3 = subprocess.run([sys.executable, str(root / "scripts" / "perf-profile-apply"), "--env-only"],
                            capture_output=True, text=True, timeout=60)
        env3 = (root / ".env").read_text()
    ok = "# ── perf-profile:ci-small" in env3 and "N8N_WORKER_CONCURRENCY=4" in env3 and "OTHER=1" in env3
    where = "above" if env_text.startswith("PERFORMANCE_PROFILE=\n") else "under"
    print(("PASS  " if ok else "FAIL  ") + f"an empty PERFORMANCE_PROFILE= line {where} the chosen one does not hide it"
          + ("" if ok else f"\n        rc={r3.returncode} stdout={r3.stdout.strip()[-300:]!r}"))
    return ok


if __name__ == "__main__":
    sys.exit(main())
