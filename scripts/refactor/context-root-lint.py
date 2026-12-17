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
  (c) no tracked text file names an old context root as a path, so nothing writes there again by following a doc;
  (d) `.claude/skills/` holds one pointer per skill and nothing else: `<name>/SKILL.md`, its frontmatter the product
      copy's word for word (so Claude Code still finds and triggers it), naming `context/dgo/skills/<name>/SKILL.md`
      in a few lines. The skill lives there once, Azaria reads the same file, and its scripts live in the app they
      drive (DGO-3117, the owner 2026-12-09: «nothing should be in .claude … make sure Azaria gets that context»);
  (e) no skill has two copies: two tracked SKILL.md files of one name, anywhere, drift apart (content-angles did, by
      135 lines in nine days).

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
#: A RECORD says what was true when it was written: a plan quotes the note it was researched from, a report quotes the
#: path it measured, an issue quotes the command's output. Rewriting those paths would edit history — and a reader a
#: year from now would see a path that did not exist then. (c) therefore reads declarations and code, never records;
#: (a) and (b) — what is TRACKED — still apply to every file, a record included.
RECORDS = ("issues/", "apps/project-pln/plans/", "context/private/")
SELF = {"scripts/context-move.py", "scripts/refactor/context-root-lint.py"}
TEXT_MAX = 5 * 1024 * 1024
SKILLS = "context/dgo/skills/"         # (d) the office's skills, once
POINTER = re.compile(r"\.claude/skills/([^/]+)/SKILL\.md")
POINTER_BODY_MAX = 6                   # lines after the frontmatter: a pointer, not a second copy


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
        if rel in SELF or rel.startswith(RECORDS):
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
    return out + skill_findings(root, files)


def read(root: Path, rel: str) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def frontmatter(text: str) -> str | None:
    """The `---` block at the top of a SKILL.md, verbatim; None without one."""
    lines = text.split("\n")
    if lines[0].rstrip("\r") != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].rstrip("\r") == "---":
            return "\n".join(lines[: i + 1])
    return None


def skill_name(rel: str, text: str) -> str:
    m = re.search(r"^name:[ \t]*['\"]?([^'\"\r\n]+?)['\"]?[ \t]*\r?$", frontmatter(text) or "", re.M)
    return m.group(1) if m else (rel.split("/")[-2] if "/" in rel else rel)


def skill_findings(root: Path, files: list[str]) -> list[str]:
    """(d) `.claude/skills/` holds pointers only; (e) no skill has two copies (DGO-3117)."""
    out, have, copies = [], set(files), {}
    for rel in files:
        if rel.startswith(".claude/skills/"):
            m = POINTER.fullmatch(rel)
            if not m:
                out.append(f"{rel}: (d) .claude/skills/ holds one pointer SKILL.md per skill; the skill lives in "
                           f"{SKILLS}<name>/ and its scripts in the app they drive")
                continue
            product, text = f"{SKILLS}{m.group(1)}/SKILL.md", read(root, rel)
            front = frontmatter(text)
            body = [ln for ln in text[len(front or ""):].splitlines() if ln.strip()]
            if product not in have:
                out.append(f"{rel}: (d) points at {product}, which is not tracked")
            elif front is None or front != frontmatter(read(root, product)):
                out.append(f"{rel}: (d) its frontmatter is not {product}'s, word for word")
            if product in text and len(body) <= POINTER_BODY_MAX:
                continue                                   # a pointer, not a copy
            out.append(f"{rel}: (d) a copy, not a pointer: name {product} in at most {POINTER_BODY_MAX} lines")
        if rel == "SKILL.md" or rel.endswith("/SKILL.md"):
            copies.setdefault(skill_name(rel, read(root, rel)), []).append(rel)
    for name, paths in sorted(copies.items()):
        if len(paths) > 1:
            out.append(f"{paths[0]}: (e) the skill «{name}» has {len(paths)} copies ({', '.join(paths)}): one copy, "
                       f"in {SKILLS}{name}/, with a pointer from .claude/skills/")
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

    front = "---\nname: x\ndescription: >-\n  does x\n---\n"
    pointer = front + "\nThe one copy is `context/dgo/skills/x/SKILL.md`: read it and follow it.\n"
    product = front + "\n# x\n" + "a step\n" * 20
    case("the harness's own files in .claude/ pass", {".claude/settings.json": "{}",
                                                      ".claude/skills/x/SKILL.md": pointer,
                                                      "context/dgo/skills/x/SKILL.md": product,
                                                      ".claude/launch.json": "{}"}, [])
    case("a skill's whole text under .claude/skills fails, and it is then a second copy",
         {".claude/skills/x/SKILL.md": product.replace("# x", "context/dgo/skills/x/SKILL.md"),
          "context/dgo/skills/x/SKILL.md": product}, ["d", "e"])
    case("a skill kept only under .claude/skills fails", {".claude/skills/x/SKILL.md": product}, ["d", "d"])
    case("a pointer whose frontmatter is not the product's fails",
         {".claude/skills/x/SKILL.md": pointer.replace("does x", "does y"), "context/dgo/skills/x/SKILL.md": product},
         ["d"])
    case("a script under .claude/skills fails", {".claude/skills/x/SKILL.md": pointer,
                                                 "context/dgo/skills/x/SKILL.md": product,
                                                 ".claude/skills/x/scripts/gate.py": "print(1)"}, ["d"])
    case("two copies of one skill in two homes fail",
         {"context/dgo/skills/x/SKILL.md": product,
          "apps/a/harness/profile/agent-presets/p/skills/x/SKILL.md": product.replace("does x", "בעברית")}, ["e"])
    # the name is the frontmatter's, never the folder's: each of these would read the other way by folder
    case("a copy with CRLF line ends is still a copy, under another folder's name",
         {"context/dgo/skills/x/SKILL.md": product, "apps/a/skills/z/SKILL.md": product.replace("\n", "\r\n")}, ["e"])
    case("two skills of two names pass, in folders of one name", {"context/dgo/skills/x/SKILL.md": product,
                                                                  "apps/a/skills/x/SKILL.md": product.replace("name: x", "name: y")}, [])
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
    if hasattr(sys.stdout, "reconfigure"):   # it prints «» and Hebrew: a cp437/cp1252 console cannot (G10)
        sys.stdout.reconfigure(encoding="utf-8")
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
