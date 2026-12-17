#!/usr/bin/env python3
"""gates-marker-lint — gate G101: the gates' own trigger cannot be fired by prose, or missed.

    python3 scripts/refactor/gates-marker-lint.py

WHY (DGO-1619). `gates-hosted.yml` asked `contains(github.event.head_commit.message, '[gates]')` — a
substring — so a commit that merely QUOTED the marker started a full gates run on the office's one
runner (7bb4397b, 2026-11-09), behind which a released batch's gates were already waiting. The marker
is a git TRAILER now, parsed by `scripts/ci/gates-asked`, with the old `[gates]` ending a subject
accepted for one release — on dgo-stable and, staged with a warning, on an office branch (DGO-1619
closes the window).

THE TWO FAILURES THIS GATE KEEPS APART, because they pull in opposite directions:
  * a marker a QUOTATION can fire — prose, a fenced code block, a nested `[gates]` in a subject;
  * a marker a SIGN-OFF can hide — `Gates: run` in its own paragraph with a blank line and a
    `Co-Authored-By:` under it. `git interpret-trailers` reads only the LAST trailer block, so that
    shape (the shape every commit here has) would have lost the request while looking correct.

It runs `scripts/ci/gates-asked` on real messages, asserts all of them, and asserts that neither
workflow still contains the substring test. ~1 second, no network, no stack.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
GATE = "G101"
SCRIPT = REPO / "scripts" / "ci" / "gates-asked"

#: (label, branch, message, expected)
CASES = [
    ("a plain trailer asks", "mac-dgo", "subject\n\nGates: run\n", "true"),
    ("a trailer above its sign-offs asks", "mac-dgo",
     "subject\n\nGates: run\n\nCo-Authored-By: X <x@y>\n", "true"),
    ("a trailer with sign-offs and no blank line asks", "mac-dgo",
     "subject\n\nGates: run\nSigned-off-by: X <x@y>\n", "true"),
    ("a message that is only the trailer asks", "mac-dgo", "Gates: run\n", "true"),
    ("Gates: no does not ask", "mac-dgo", "subject\n\nGates: no\n\nCo-Authored-By: X <x@y>\n", "false"),
    ("Gates: Run is not the marker (it is a value, not prose to be guessed)", "mac-dgo",
     "subject\n\nGates: Run\n", "false"),
    ("Gates:Run without a space is not a trailer", "mac-dgo", "subject\n\nGates:Run\n", "false"),
    ("Gates: true is not 'run'", "mac-dgo", "subject\n\nGates: true\n", "false"),
    ("the line quoted inside prose does not ask", "mac-dgo",
     "subject\n\nThe workflow asks for\n\nGates: run\n\nwhen you want it.\n", "false"),
    # THE SHAPE THE LINE'S BATCHES ARE ACTUALLY WRITTEN IN (DGO-2145): the marker as the LAST line of
    # the body, its result after it, the sign-off below. Batches 257–270 were written this way and asked
    # for nothing — gates and green skipped, refs/green frozen, no office able to take a version.
    ("the batch shape asks: the marker ends the body, above the sign-off", "dgo-stable",
     "line: batch 270 — public-export\n\nprose of the batch, ending here.\n"
     "Gates: run \u2014 fast lane 70/70 PASS (+73 self-tests).\n\nCo-Authored-By: X <x@y>\n", "true"),
    ("the line inside a fenced block does not ask", "mac-dgo",
     "docs: the marker\n\n```\nGates: run\n```\n", "false"),
    ("a stray non-trailer line in the final block breaks it", "mac-dgo",
     "subject\n\nGates: run\n[gates]\n", "false"),
    ("the old marker ending a subject asks on dgo-stable (one release)", "dgo-stable",
     "batch 30 asks for its gates run [gates]\n", "true"),
    ("the old marker NOT ending a subject asks nothing, even on dgo-stable", "dgo-stable",
     "plans: we quote [gates] in the middle of a subject and it must not fire\n", "false"),
    # staged, not yet refused (AGENTS.md rule 8): six lanes still end their subjects with it on mac-dgo
    ("the old marker ending a subject still asks on an office branch, for one release", "mac-dgo",
     "batch 30 asks for its gates run [gates]\n", "true"),
    ("a quotation of the old marker asks nothing", "mac-dgo",
     "plans: herd-406 — a quoted [gates] in this sentence must not fire\n", "false"),
    # THE SHAPE THAT STOPPED THE LINE FOR THREE DAYS (DGO-2918, msg 3314) — the batches' marker glued under a prose
    # line as the LAST line of the body — ASKS: the line decided so (DGO-2145, the case «the batch shape asks»
    # above), and the HP's take of dgo-stable (DGO-3095) keeps that answer over the HP's own earlier `false`.
]

#: shapes whose ANSWER is `false` and whose REASON must name the marker it found — the second half of DGO-2918.
#: A look-alike that is NOT the body's last line (prose after it) still asks nothing, and is still said.
SAYS = [
    ("the reason names the line it found", "dgo-stable",
     "subject\n\nOne file, public-export.py.\nGates: run — fast lane 70/70 PASS\nand prose after it.\n\n"
     "Co-Authored-By: X <x@y>\n", "line 4"),
    ("…and what was on it", "dgo-stable",
     "subject\n\nbody\nGates: run — fast lane 70/70 PASS\nmore prose\n", "fast lane 70/70 PASS"),
]


def main() -> int:
    findings: list[str] = []
    if not SCRIPT.exists():
        print(f"{GATE} FAIL — {SCRIPT.relative_to(REPO)} is gone; the workflows call it")
        return 1
    for label, branch, message, want in CASES:
        got = subprocess.run(["bash", str(SCRIPT), "--branch", branch], input=message,
                             capture_output=True, text=True).stdout.strip()
        if got != want:
            findings.append(f"gates-asked answered {got!r} where {want!r} was right: {label}")
    # A MARKER IT REFUSED IS NAMED IN THE REASON (DGO-2918). Three days of dgo-stable batches wrote the marker in a
    # shape this script refuses, and the answer `false` reached a workflow that skips — so the one thing the writer
    # could have acted on, «your marker is in the wrong shape», was never said. It is said now, and this keeps it said.
    for label, branch, message, needle in SAYS:
        err = subprocess.run(["bash", str(SCRIPT), "--branch", branch], input=message,
                             capture_output=True, text=True).stderr
        if needle not in err:
            findings.append(f"gates-asked refused the marker without saying why — {label}: "
                            f"stderr has no {needle!r}")
    # …and it stays an ANSWER: the workflow reads it under `set -euo pipefail`, so a non-zero exit here would turn a
    # skipped run into a red one on every push that quotes the marker.
    rc = subprocess.run(["bash", str(SCRIPT), "--branch", "dgo-stable"],
                        input="subject\n\nprose\nGates: run — x\n", capture_output=True, text=True).returncode
    if rc != 0:
        findings.append(f"gates-asked exited {rc} on a refused marker — it must answer false and exit 0 "
                        f"(gates-hosted.yml runs it under `set -euo pipefail`)")
    # THE DECISION MUST COME FROM THE SCRIPT, in one job, and no other job may decide on a substring.
    # A cheap substring PRE-FILTER is allowed — and only in `decide` — because it costs the runner a
    # checkout for nothing on every push to those two branches; it is not allowed to be the answer.
    host = REPO / ".github/workflows/gates-hosted.yml"
    doc = yaml.safe_load(host.read_text(encoding="utf-8")) or {}
    jobs = doc.get("jobs") or {}
    decide = json.dumps(jobs.get("decide") or {}, ensure_ascii=False)
    if "gates-asked" not in decide:
        findings.append("gates-hosted.yml: the `decide` job no longer asks scripts/ci/gates-asked")
    for name, job in jobs.items():
        cond = str((job or {}).get("if") or "")
        if "head_commit.message" in cond and name != "decide":
            findings.append(f"gates-hosted.yml: job '{name}' decides on a substring of the commit "
                            f"message — only `decide`, through gates-asked, may answer")
    gotest = (REPO / ".github/workflows/go-test.yml").read_text(encoding="utf-8")
    if "head_commit.message" in gotest:
        findings.append("go-test.yml reads the commit message — its trigger must be paths, not prose")
    if findings:
        print(f"{GATE} FAIL — {len(findings)} finding(s):")
        for f in findings:
            print(f"  - {f}")
        return 1
    print(f"{GATE} PASS — the marker asks when it must and stays quiet when it must "
          f"({len(CASES)} shapes), the answer comes from gates-asked in `decide` alone, and no other "
          f"job decides on a substring")
    return 0


if __name__ == "__main__":
    sys.exit(main())
