#!/usr/bin/env python3
"""G139 — a tracked page never links into context/private, which no clone carries (DGO-3541).

    python3 scripts/refactor/private-link-lint.py                     # exit 1 on a new dead link, or a stale baseline
    python3 scripts/refactor/private-link-lint.py --update-baseline   # after a real fix
    python3 scripts/refactor/private-link-lint.py --list              # every link, by file
    python3 scripts/refactor/private-link-lint.py --self-test

context/private has been untracked since DGO-2906 (d09064121, 2026-12-12): the office's private notes stay on the
office. Every markdown link into it from a tracked page is therefore dead in every clone — README.md:6 sent every
reader to «the source every page and document follows» there, and that source travelled with nothing (the daily run
of 2026-12-17, cell 1.6: 17 tracked pages, 26 links). A page names a private note in plain text when it must; it
links only to what a clone has.

THE BASELINE IS DEBT, NOT PERMISSION (G95's shape). `private-link-baseline.json` records, per file, the links it held
when the gate landed. A file whose count RISES fails with each link named; a count that FELL without being recorded
(`--update-baseline`, after a fix) fails as stale, so the debt only shrinks. Reads `git ls-files '*.md'`, outside
context/private itself, and says how many pages it read; reading none fails.
"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
BASELINE = pathlib.Path(__file__).resolve().parent / "private-link-baseline.json"
# a markdown link whose target, after any ../, is context/private/… (or private/… from inside context/)
LINK = re.compile(r"\]\(\s*(?:\.\./)*(?:context/)?private/[^)\s]*\)")


def pages(repo: pathlib.Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=repo, capture_output=True, text=True).stdout
    return sorted(p for p in out.split("\0") if p and not p.startswith("context/private/"))


def links(text: str, rel: str) -> list[tuple[int, str]]:
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for m in LINK.finditer(line):
            target = m.group(0)
            # `](private/…)` is the private folder only from a page inside context/
            if "context/private/" not in target and not rel.startswith("context/"):
                continue
            found.append((n, target))
    return found


def scan(repo: pathlib.Path, rels: list[str]) -> dict[str, list[tuple[int, str]]]:
    found = {}
    for rel in rels:
        try:
            text = (repo / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits = links(text, rel)
        if hits:
            found[rel] = hits
    return found


def check(repo: pathlib.Path, update: bool = False, list_only: bool = False) -> int:
    rels = pages(repo)
    if not rels:
        print("private-link-lint — G139 FAIL: no tracked page was found — the scan is blind, not green")
        return 1
    found = scan(repo, rels)
    counts = {rel: len(hits) for rel, hits in sorted(found.items())}
    total = sum(counts.values())
    if list_only:
        for rel, hits in found.items():
            for n, target in hits:
                print(f"  {rel}:{n}  {target}")
        print(f"private-link-lint — G139: {len(rels)} page(s) read · {total} link(s) into context/private")
        return 0
    if update:
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(counts, ensure_ascii=False, indent=1) + "\n")
        print(f"G139 baseline recorded: {total} link(s) in {len(counts)} page(s) -> {BASELINE.relative_to(repo)}")
        return 0
    base = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.exists() else {}
    up = [(rel, base.get(rel, 0), n) for rel, n in counts.items() if n > base.get(rel, 0)]
    down = [(rel, n, counts.get(rel, 0)) for rel, n in sorted(base.items()) if counts.get(rel, 0) < n]
    print(f"private-link-lint — G139: {len(rels)} page(s) read · {total} link(s) into context/private, "
          f"{sum(base.values())} recorded")
    if up:
        print("\nG139 FAIL — a tracked page links into context/private, which no clone carries:\n")
        for rel, was, n in up:
            print(f"  {rel}: {was} -> {n}")
            for line, target in found[rel]:
                print(f"    {rel}:{line}  {target}")
        print("\n  Link to a tracked page instead (context/dgo/…), or name the private note in plain text.")
        return 1
    if down:
        print("\nG139 FAIL — the baseline is stale: a dead link was fixed and the lower count was not recorded:")
        for rel, was, n in down[:12]:
            print(f"  {rel}: {was} -> {n}")
        print("    python3 scripts/refactor/private-link-lint.py --update-baseline")
        return 1
    print(f"private-link-lint — G139: no new link into context/private, and the {len(base)} recorded page(s) match")
    return 0


def self_test() -> int:
    cases = {
        "a link from the root": ("see [the story](context/private/docs/x.md)\n", "README.md", 1),
        "a link that climbs": ("see [n](../../context/private/a.md)\n", "apps/x/README.md", 1),
        "private/ from inside context/": ("see [n](../private/docs/a.md)\n", "context/dgo/a.md", 1),
        "private/ outside context/ is another folder": ("see [n](private/a.md)\n", "apps/x/README.md", 0),
        "the path named in plain text": ("kept in `context/private/docs/x.md`\n", "README.md", 0),
        "a tracked page": ("see [the idea](context/dgo/the-idea.md)\n", "README.md", 0),
    }
    bad = 0
    for name, (text, rel, want) in cases.items():
        got = len(links(text, rel))
        ok = got == want
        bad += not ok
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: {got} link(s), expected {want}")
    print("private-link-lint self-test: " + ("ALL PASS" if not bad else f"{bad} FAILED"))
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--self-test" in args:
        sys.exit(self_test())
    sys.exit(check(ROOT, update="--update-baseline" in args, list_only="--list" in args))
