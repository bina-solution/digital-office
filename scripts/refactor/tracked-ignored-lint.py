#!/usr/bin/env python3
"""tracked-ignored-lint — gate G122: no file is tracked that the tree's own .gitignore names.

    python3 scripts/refactor/tracked-ignored-lint.py              # the gate
    python3 scripts/refactor/tracked-ignored-lint.py --self-test  # proves it can fail

WHY (C19, v040-002, DGO-2623). A file the tree ignores and git still tracks is a file every pull overwrites with
another office's copy — a lock, a build's output, a generated traefik config, one office's desired state — and a
file nobody can commit on purpose without forcing it. `.gitignore` only stops NEW files: what was tracked before the
rule stays tracked, silently (13 such files on 2026-11-28, `git ls-files -ci --exclude-standard`).

WHAT IT READS: `git ls-files -ci --exclude-standard` in the checkout. Exempt: a `.gitkeep`, a nested `.gitignore`
(meant: they keep an ignored folder in the tree), and KEPT — a file tracked on purpose beside an ignore rule, each with
its reason. A scan git could not run FAILS.

THE BASELINE (scripts/refactor/tracked-ignored-baseline.json): {path: why} — files still to leave the tracked tree, debt
and not permission. A tracked ignored file not on it fails; an entry no longer tracked fails too (a stale entry — the
list only shrinks). They leave together with the follow's rule that keeps an office's working copy through the take
that untracks a file (C18): a take must never delete a generated file traefik reads before the render writes it again.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
BASELINE = REPO / "scripts" / "refactor" / "tracked-ignored-baseline.json"
#: tracked on purpose although a broad ignore rule matches them — each with why
KEPT = {
    "apps/apitools/.env.production": "Flask/gunicorn settings of the image (12 keys, no secret) — the build reads it",
    "scripts/_inject_drive_local.py": "a test-data injector, no secret, no environment read — tracked as code",
    "scripts/_inject_gmail_direct.py": "a test-data injector, no secret, no environment read — tracked as code",
}


def meant(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return name == ".gitkeep" or (name == ".gitignore" and "/" in path)


def check(tracked: list[str], baseline: dict) -> list[str]:
    findings = []
    seen = set(tracked)
    for p in tracked:
        if meant(p) or p in KEPT or p in baseline:
            continue
        findings.append(f"{p}: tracked, and .gitignore names it — take it out of the tracked tree "
                        f"(`git rm --cached`), or say why it is tracked (KEPT)")
    for p in sorted(baseline):
        if p not in seen:
            findings.append(f"{p}: on the baseline but no longer tracked-and-ignored — take it off the baseline")
    for p in sorted(KEPT):
        if p not in seen:
            findings.append(f"{p}: KEPT, but not tracked-and-ignored any more — take it off KEPT")
    return findings


def main() -> int:
    try:
        out = subprocess.run(["git", "-C", str(REPO), "-c", "core.quotePath=false", "ls-files", "-ci",
                              "--exclude-standard"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"FAIL  tracked-ignored-lint (G122): git could not list the tracked tree ({e})")
        return 1
    tracked = [ln for ln in out.split("\n") if ln.strip()]
    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    findings = check(tracked, baseline)
    if findings:
        print(f"FAIL  tracked-ignored-lint (G122): {len(tracked)} tracked file(s) the .gitignore names")
        for f in findings:
            print("      " + f)
        return 1
    print(f"PASS  tracked-ignored-lint (G122): {len(tracked)} tracked file(s) the .gitignore names — "
          f"{sum(meant(p) for p in tracked)} keep-file(s), {len(KEPT)} kept on purpose, {len(baseline)} still to leave")
    return 0


def self_test() -> int:
    kept = sorted(KEPT)
    cases = [
        ("nothing tracked-and-ignored passes", [], {}, 0, True),
        ("a keep-file and a nested .gitignore pass", ["data/x/.gitkeep", "data/x/.gitignore"], {}, 0, True),
        ("a new tracked ignored file fails", ["build/out.js"], {}, 1, True),
        ("one on the baseline passes", ["build/out.js"], {"build/out.js": "debt"}, 0, True),
        ("a stale baseline entry fails", [], {"build/out.js": "debt"}, 1, True),
        ("a root .gitignore is not a keep-file", [".gitignore"], {}, 1, True),
        ("the KEPT files pass when tracked", kept, {}, 0, False),
    ]
    bad = 0
    for name, tracked, base, want, without_kept in cases:
        findings = [f for f in check(tracked, base) if not (without_kept and "take it off KEPT" in f)]
        got = 1 if findings else 0
        ok = got == want
        bad += not ok
        print(f"  [{'ok ' if ok else 'BAD'}] {name}" + ("" if ok else f" — findings {findings}"))
    print(f"tracked-ignored-lint self-test: {len(cases) - bad}/{len(cases)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else main())
