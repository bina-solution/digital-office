#!/usr/bin/env python3
"""actions-pin-lint — gate G121: every GitHub Action a workflow runs is pinned to a commit, not to a tag.

    python3 scripts/refactor/actions-pin-lint.py              # the gate
    python3 scripts/refactor/actions-pin-lint.py --self-test  # proves it can fail

WHY (DGO-2582, plans/ci-wheel.yaml wci-504). A `uses: owner/repo@v4` runs whatever commit the tag `v4` names on the
day of the run, and a tag is moved by whoever holds the action's repository. In March 2025 the tags of
tj-actions/changed-files were moved to a commit that printed every secret of the runner into the log
(CVE-2025-30066): every workflow on a tag ran it, no workflow pinned to a commit did. Ours run on the office's own
machine, beside its secrets. So a `uses:` names a full 40-hex commit, with the tag it stood for as a comment
(`uses: actions/checkout@<sha> # v4`), and an update is a reviewed one-line change.

WHAT IT READS: every .github/workflows/*.yml and *.yaml, every `uses:` of a step and of a job (a reusable workflow).
A local action (`./…`) is the checkout's own code and passes; `docker://image` must carry a digest
(`@sha256:…`); any other must be `owner/repo[/path]@<40 hex>`. It prints the files and the uses it read: a scan that
read no workflow FAILS.

THE BASELINE (scripts/refactor/actions-pin-baseline.json): {file: {"owner/repo@ref": count}} — uses not pinned yet,
debt and not permission, each file's count a ceiling. A use beyond it fails; an entry whose file no longer has the use
fails too (a stale entry — the list only shrinks, and a fixed one is taken off it).
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import yaml

REPO = pathlib.Path(__file__).resolve().parents[2]
BASELINE = REPO / "scripts" / "refactor" / "actions-pin-baseline.json"
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
DIGEST = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")


def uses_of(doc) -> list[str]:
    """Every `uses:` of a workflow document: each job's own (a reusable workflow) and each step's."""
    out = []
    for job in ((doc or {}).get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        if isinstance(job.get("uses"), str):
            out.append(job["uses"].strip())
        for step in job.get("steps") or []:
            if isinstance(step, dict) and isinstance(step.get("uses"), str):
                out.append(step["uses"].strip())
    return out


def unpinned(use: str) -> bool:
    if use.startswith("./"):
        return False
    if use.startswith("docker://"):
        return not DIGEST.match(use)
    return not SHA.match(use)


def check(workflows: dict[str, object], baseline: dict[str, dict[str, int]]) -> tuple[list[str], int]:
    """(findings, uses read) for {file name: parsed document}."""
    findings, read = [], 0
    for name, doc in sorted(workflows.items()):
        counts: dict[str, int] = {}
        for use in uses_of(doc):
            read += 1
            if unpinned(use):
                counts[use] = counts.get(use, 0) + 1
        allowed = baseline.get(name, {})
        for use, n in sorted(counts.items()):
            if n > allowed.get(use, 0):
                findings.append(f"{name}: `uses: {use}` ×{n} is not pinned to a commit — "
                                f"name the 40-hex SHA the tag points at, the tag as a comment (`@<sha> # {use.split('@')[-1]}`)")
        for use, n in sorted(allowed.items()):
            have = counts.get(use, 0)
            if have == 0:
                findings.append(f"{name}: the baseline still lists `{use}`, which the file no longer uses unpinned — "
                                f"take it off {BASELINE.name}")
            elif have < n:  # a fall is recorded, so the ceiling can never rise back unseen
                findings.append(f"{name}: `{use}` is unpinned {have}× now, under the baseline's {n} — "
                                f"lower it to {have} in {BASELINE.name}")
    for name in sorted(set(baseline) - set(workflows)):
        findings.append(f"the baseline lists {name}, which is no workflow — take it off {BASELINE.name}")
    return findings, read


def left(workflows: dict[str, object]) -> int:
    """How many uses are not pinned, in all."""
    return sum(1 for doc in workflows.values() for use in uses_of(doc) if unpinned(use))


def main() -> int:
    files = sorted(p for pat in ("*.yml", "*.yaml") for p in (REPO / ".github" / "workflows").glob(pat))
    if not files:
        print("FAIL  actions-pin-lint: no workflow read — a scan of nothing proves nothing")
        return 1
    docs = {p.name: yaml.safe_load(p.read_text(encoding="utf-8")) for p in files}
    baseline = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    findings, read = check(docs, baseline)
    if not read:
        findings.append("no `uses:` read in any workflow — a scan of nothing proves nothing")
    if findings:
        print(f"FAIL  actions-pin-lint (G121): {len(files)} workflows, {read} uses read")
        for f in findings:
            print("      " + f)
        return 1
    print(f"PASS  actions-pin-lint (G121): {len(files)} workflows, {read} uses read, every one pinned to a commit "
          f"but {left(docs)} the baseline still allows")
    return 0


def self_test() -> int:
    pinned = {"jobs": {"a": {"steps": [{"uses": "actions/checkout@" + "a" * 40}, {"uses": "./local/action"},
                                       {"uses": "docker://alpine@sha256:" + "b" * 64}, {"run": "true"}]},
                       "b": {"uses": "owner/repo/.github/workflows/x.yml@" + "c" * 40}}}
    tag = {"jobs": {"a": {"steps": [{"uses": "actions/checkout@v4"}]}}}
    reusable_tag = {"jobs": {"b": {"uses": "owner/repo/.github/workflows/x.yml@main"}}}
    docker_tag = {"jobs": {"a": {"steps": [{"uses": "docker://alpine:3.20"}]}}}
    short = {"jobs": {"a": {"steps": [{"uses": "actions/checkout@abc1234"}]}}}
    cases = [
        ("every kind pinned passes", {"w.yml": pinned}, {}, 0),
        ("a step on a tag fails", {"w.yml": tag}, {}, 1),
        ("a reusable workflow on a branch fails", {"w.yml": reusable_tag}, {}, 1),
        ("a docker image without a digest fails", {"w.yml": docker_tag}, {}, 1),
        ("a short SHA fails", {"w.yml": short}, {}, 1),
        ("a tag the baseline allows passes", {"w.yml": tag}, {"w.yml": {"actions/checkout@v4": 1}}, 0),
        ("one more than the baseline allows fails", {"w.yml": {"jobs": {"a": {"steps": [{"uses": "actions/checkout@v4"}] * 2}}}},
         {"w.yml": {"actions/checkout@v4": 1}}, 1),
        ("a stale baseline entry fails", {"w.yml": pinned}, {"w.yml": {"actions/checkout@v4": 1}}, 1),
        ("a baseline for a file that is gone fails", {"w.yml": pinned}, {"gone.yml": {"x/y@v1": 1}}, 1),
        ("a count under its ceiling, the fall unrecorded, fails", {"w.yml": tag}, {"w.yml": {"actions/checkout@v4": 2}}, 1),
        ("a scan that read no uses fails", {"w.yml": {"jobs": {"a": {"steps": [{"run": "true"}]}}}}, {}, 1),
    ]
    bad = 0
    for name, docs, base, want in cases:
        findings, read = check(docs, base)
        got = 1 if findings or not read else 0
        ok = got == want
        bad += not ok
        print(f"  [{'ok ' if ok else 'BAD'}] {name}" + ("" if ok else f" — findings {findings}"))
    print(f"actions-pin-lint self-test: {len(cases) - bad}/{len(cases)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else main())
