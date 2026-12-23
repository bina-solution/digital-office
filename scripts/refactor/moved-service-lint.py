#!/usr/bin/env python3
"""G142 — nothing calls a service by the name it had before it moved to another app (DGO-3808).

    python3 scripts/refactor/moved-service-lint.py               # stage 1: lists every caller, exit 0
    python3 scripts/refactor/moved-service-lint.py --strict      # stage 2: a caller fails
    python3 scripts/refactor/moved-service-lint.py --untracked   # also the files git does not track yet
    python3 scripts/refactor/moved-service-lint.py --self-test

The owner's msg 6179: hearing, speaking, seeing and drawing each become a base app of their own — «שמע», «קול»,
«ראייה», «ציור» — and «כל מה שקיים עובר לשם». The transcriber was apitools' part `apitools-asr`; it is the app
`hear` now. Its old name was written in 47 tracked files: an address a program calls
(`http://apitools-asr:8987`), the container an operator's script reads (`apitools-asr-examplef`), the CLI's verbs
(`dgo apitools speech-health`), a key of a file keyed by service (egress.yaml, priority.yml), and the prose that
tells a reader where transcription lives. Each of them keeps working only while hear also answers the old name (its
compose alias, one release) — and then fails, one at a time, on whichever office still runs it.

AGENTS.md §8: tightening a contract enumerates every caller mechanically first. This gate is that enumeration, for
every service in MOVED: it reads every tracked file (and says how many), and names each line that says an old name
outside the files that must — the rename itself (the compiler's read-time table and its tests, the app's migrate hook,
the alias), the gate, and the records of what was true then (issues/, legacy/, context/, the plans). A volume keeps
its name across the move (`apitools_asr_data`: the models and the jobs are in it), so the underscore form is not an
old name. Stage 1 lists and passes; once the list is empty CI runs it `--strict` and a new caller fails.
"""
from __future__ import annotations

import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

#: old service name → (the app it is now, the item, the CLI verbs it had under its old app)
MOVED = {
    "apitools-asr": ("hear", "DGO-3808", ("apitools speech-health", "apitools speech-jobs", "apitools speech-models")),
}

#: files that must say the old name, and why. Read, counted, and said — never a finding.
RENAME = {
    "platform/manager/reconcile.py": "the compiler's read-time table PARTS_BECAME_APPS",
    "platform/manager/test_resolve.py": "the rename's tests",
    "packaging/dgo/internal/compiler/state.go": "the Go twin of the table",
    "packaging/dgo/internal/compiler/compiler_test.go": "the Go twin's tests",
    "packaging/dgo/internal/compiler/parts_test.go": "a part's name in a synthetic .generated/ (no catalog read)",
    "packaging/dgo/internal/compiler/render_test.go": "a previous compile that served the part before it was an app",
    "apps/hear/hooks/migrate": "the migration of an office's state line and old container",
    "apps/hear/docker-compose.yml": "the alias that answers old callers for one release",
    "scripts/refactor/moved-service-lint.py": "this gate",
    "scripts/refactor/GATES.md": "this gate's row",
}
#: records: what was true when they were written. Read and counted, never rewritten.
RECORDS = ("issues/", "legacy/", "context/", "apps/project-pln/plans/", "scripts/ops/.peak-sampler-state/",
           "apps/examplex/requirements-")


def patterns(old: str, verbs: tuple[str, ...]) -> list[tuple[str, re.Pattern]]:
    o = re.escape(old)
    return [
        ("address", re.compile(rf"https?://{o}(?![\w-])")),
        ("container", re.compile(rf"(?<![\w-]){o}-(?:\$\{{?\w+\}}?|[a-z0-9][\w-]*)")),
        ("verb", re.compile("|".join(re.escape(v) + r"(?![\w-])" for v in verbs) or r"(?!x)x")),
        ("name", re.compile(rf"(?<![\w-]){o}(?![\w-])")),
    ]


def findings_in(text: str) -> list[tuple[int, str, str, str]]:
    """(line, kind, old, new) for each line that says an old name — its strongest kind only."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for old, (new, _item, verbs) in MOVED.items():
            if old not in line and not any(v in line for v in verbs):
                continue
            for kind, rx in patterns(old, verbs):
                if rx.search(line):
                    out.append((n, kind, old, new))
                    break
    return out


def files(repo: pathlib.Path, untracked: bool) -> tuple[int, list[str]]:
    """(how many text files git searched, the ones that hold an old name or verb at all).

    git grep reads the tree (in C: a second where Python's walk took 90 s on the HP); the regexes then judge only
    the files it names."""
    extra = ["--untracked"] if untracked else []
    lst = subprocess.run(["git", "grep", "-I", "-l", "-z", "--full-name", *extra, "-e", ""], cwd=repo,
                         capture_output=True, text=True).stdout
    needles = [a for old, (_n, _i, verbs) in MOVED.items() for a in ("-e", old, *[x for v in verbs for x in ("-e", v)])]
    hit = subprocess.run(["git", "grep", "-I", "-l", "-z", "-F", "--full-name", *extra, *needles], cwd=repo,
                         capture_output=True, text=True).stdout
    return len([p for p in lst.split("\0") if p]), sorted(p for p in hit.split("\0") if p)


def check(repo: pathlib.Path, strict: bool, untracked: bool) -> int:
    read, rels = files(repo, untracked)
    found: dict[str, list] = {}
    allowed: dict[str, int] = {}
    for rel in rels:
        try:
            text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits = findings_in(text)
        if not hits:
            continue
        if rel in RENAME or rel.startswith(RECORDS):
            allowed[rel] = len(hits)
        else:
            found[rel] = hits
    if read == 0:
        print("moved-service-lint — G142 FAIL: no file was read — the scan is blind, not green")
        return 1
    n = sum(len(h) for h in found.values())
    print(f"moved-service-lint — G142: {read} file(s) read · {n} line(s) in {len(found)} file(s) still say a moved "
          f"service's old name · {sum(allowed.values())} line(s) in {len(allowed)} file(s) are the rename or a record")
    for rel, hits in found.items():
        for line, kind, old, new in hits:
            print(f"  {rel}:{line}  {kind}: {old} → {new} ({MOVED[old][1]})")
    if not found:
        return 0
    if strict:
        print("\nG142 FAIL — a caller still names a service by the name it had before it moved. Call it by its app "
              "(http://hear:8987, hear-<deployment>, dgo hear <verb>); the old name answers for one release only.")
        return 1
    print("\nG142 stage 1: listed, not refused. Once the list is empty, CI runs this --strict.")
    return 0


def self_test() -> int:
    cases = {
        "an address a program calls": ("ASR = 'http://apitools-asr:8987'\n", ["address"]),
        "the container a script reads": ('ASR=$(cg apitools-asr-examplef)\n', ["container"]),
        "a container named by its deployment": ("docker logs apitools-asr-${DEPLOYMENT_NAME}\n", ["container"]),
        "a CLI verb of the old app": ("./dgo apitools speech-health\n", ["verb"]),
        "a key of a file keyed by service": ("  apitools-asr:\n", ["name"]),
        "prose naming the old service": ("the transcriber (apitools-asr) answers\n", ["name"]),
        "the volume keeps its name": ("volumes: [apitools_asr_data]\n", []),
        "a longer name is another service": ("my-apitools-asr-2x and apitools-asrx\n", []),
        "its new name": ("ASR = 'http://hear:8987'\n", []),
        "a line with two is one finding": ("http://apitools-asr:8987 on apitools-asr-hp\n", ["address"]),
    }
    bad = 0
    for name, (text, want) in cases.items():
        got = [k for _n, k, _o, _w in findings_in(text)]
        ok = got == want
        bad += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: {got}, expected {want}")
    print("moved-service-lint self-test: " + ("ALL PASS" if not bad else f"{bad} FAILED"))
    return 1 if bad else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):          # it prints Hebrew: UTF-8 io on Windows too (G10)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = sys.argv[1:]
    if "--self-test" in args:
        sys.exit(self_test())
    sys.exit(check(ROOT, strict="--strict" in args, untracked="--untracked" in args))
