#!/usr/bin/env python3
"""context-root-lint — gate G126: the office's context lives in `context/`, and `.claude/` holds only what Claude Code reads.

    python3 scripts/refactor/context-root-lint.py              # the tree; exit 1 on any finding
    python3 scripts/refactor/context-root-lint.py --self-test

The owner, 2026-11-28 (DGO-2683): «Move everything out from the .claude directory and never use it again instead
everything from now on must be saved to ./context/private or ./context/dgo». scripts/context-move.py moved it all
once: ai/context/ (split by the public export's own rules into context/dgo/ and context/private/docs/), ai/obsidian/,
research_notes/, reports/, the sessions' notes and the agents' hand-offs from .claude/, and the hooks to
scripts/claude-hooks/. This gate keeps it so:

  (a) `.claude/` tracks only what Claude Code itself reads there: settings.json, settings.local.json, launch.json and
      skills/ (its worktrees are never tracked);
  (b) no tracked file sits under an old context root;
  (c) no tracked text file names an old context root as a path, so nothing writes there again by following a doc.

It reads every tracked file and says how many; reading none is a failure.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HARNESS = ("settings.json", "settings.local.json", "launch.json", "skills/")
OLD_TREES = ("ai/", "research_notes/", "reports/", ".claude/notes/", ".claude/hooks/")
# a path as text, not glued to a word before it — an escape before it (`"\nai/context/"` in a string) is no word;
# `reports/` is too common a word to judge here (b) holds its tree
OLD_PATH = re.compile(r"(?:(?<![A-Za-z0-9_\-])|(?<=\\[ntr]))(ai/context/|ai/obsidian/|research_notes/|\.claude/(?:notes|hooks)/"
                      r"|\.claude/(?:WORKLEFT\.md|from-azaria\.md|needs-azaria\.md|first-message\.txt"
                      r"|g53-findings\.txt|until-done|\.work-left\.))")
SELF = {"scripts/context-move.py", "scripts/refactor/context-root-lint.py"}
TEXT_MAX = 5 * 1024 * 1024


def tracked(root: Path) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True).stdout
    return [p for p in out.split("\0") if p]


def findings(root: Path, files: list[str]) -> list[str]:
    out = []
    for rel in files:
        if rel.startswith(".claude/") and not rel[len(".claude/"):].startswith(HARNESS):
            out.append(f"{rel}: (a) .claude/ keeps only Claude Code's own files; context goes to context/private/")
        elif rel.startswith(OLD_TREES):
            out.append(f"{rel}: (b) under an old context root; it belongs in context/ (scripts/context-move.py)")
        if rel in SELF:
            continue
        p = root / rel
        try:
            if p.stat().st_size > TEXT_MAX:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            m = OLD_PATH.search(line)
            if m:
                out.append(f"{rel}:{n}: (c) names {m.group(1)} — the context lives in context/ now")
    return out


def self_test() -> int:
    ok = True

    def case(name, files, want):
        nonlocal ok
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            for rel, text in files.items():
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(text, encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            got = findings(root, tracked(root))
            hit = [g.split(": (")[1][0] for g in got]
            good = sorted(hit) == sorted(want)
            ok &= good
            print(f"  {'ok ' if good else 'BAD'} {name}" + ("" if good else f": {got}"))

    case("the harness's own files in .claude/ pass", {".claude/settings.json": "{}", ".claude/skills/x/SKILL.md": "x",
                                                      ".claude/launch.json": "{}"}, [])
    case("a note in .claude/ fails", {".claude/notes/DGO-1.md": "x"}, ["a"])
    case("a hand-off in .claude/ fails", {".claude/WORKLEFT.md": "- [ ] x"}, ["a"])
    case("a file under ai/ fails", {"ai/context/x.md": "x"}, ["b"])
    case("a file under research_notes/ or reports/ fails", {"research_notes/a.md": "x", "reports/b.md": "x"}, ["b", "b"])
    case("a doc that sends a writer to an old root fails", {"docs/a.md": "write it to .claude/notes/DGO-1.md"}, ["c"])
    case("an absolute checkout path is a path too", {"x.sh": "cat /root/digital-office/ai/obsidian/a.md"}, ["c"])
    case("a path after an escape in a string is a path", {"t.py": 'w("data/\\nai/context/\\n")'}, ["c"])
    case("the new roots pass", {"context/private/notes/DGO-1.md": "see context/dgo/README.md",
                                "context/dgo/README.md": "x"}, [])
    case("a word that only ends like a root passes", {"a.md": "the openai/context/ api, apps/indox/reports/x"}, [])
    case("the user's own ~/.claude is not the repo's", {"a.py": 'os.path.join(home, ".claude", "projects")'}, [])
    print("context-root-lint self-test:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main() -> int:
    if "--self-test" in sys.argv:
        return self_test()
    files = tracked(REPO)
    if not files:
        print("G126 FAIL — no tracked file was read")
        return 1
    found = findings(REPO, files)
    for f in found:
        print("  " + f)
    print(f"G126 {'FAIL' if found else 'PASS'} — {len(files)} tracked file(s) read; {len(found)} finding(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
