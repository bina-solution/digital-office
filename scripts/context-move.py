#!/usr/bin/env python3
"""context-move — every context file of the office in ONE place, `context/` (DGO-2683).

    python3 scripts/context-move.py              # dry run: what moves where, which files are rewritten, what is skipped
    python3 scripts/context-move.py --apply      # do it: tracked files renamed in the index, untracked ones moved,
                                                 #   every reference rewritten; nothing is committed
    python3 scripts/context-move.py --leftovers  # an office already on the moved line: only its own untracked files
                                                 #   still under an old root (session notes, a hook's state) are moved

The owner, 2026-11-28: «Move everything out from the .claude directory and never use it again instead everything
from now on must be saved to ./context/private or ./context/dgo … deep scan full repo for all context files and move
them to the right place fully consolidate and cleanup».

WHERE EACH THING GOES
  context/dgo/      the DGO OS's own knowledge: the documents of ai/context/ the public copy lets out today. The split
                    is the export's own matcher (scripts/release/public-export.py `ruled` over public/exclude.txt),
                    so the publication boundary does not move: it becomes the directory.
  context/private/  the office's own: the rest of ai/context/ (docs/), ai/obsidian/ (obsidian/), research_notes/
                    (research/), reports/ (reports/), the sessions' notes .claude/notes/ (notes/), and the agents'
                    hand-offs and the work-left hook's state from .claude/ (agents/).
  scripts/claude-hooks/  the Claude Code hooks (code, not context), registered from .claude/settings.json.
  .claude/          keeps only what Claude Code itself reads there: settings.json, settings.local.json, launch.json,
                    skills/, and the worktrees it makes. Gate G126 (context-root-lint) holds it so.

HOW
  - A tracked file moves in the INDEX (same blob, same mode), then on disk; so a file another writer changed keeps its
    change unstaged at the new path, and the commit carries only the rename.
  - References are rewritten in every tracked text file and every moved untracked note: each moved path (longest
    first), each moved directory, and a markdown link `](relative)` re-resolved from where the file was to where it is.
  - A tracked file with uncommitted changes of someone else is NOT rewritten (its changes would ride in the commit);
    the run lists it, and G126 names what is left.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# (old, new): a whole directory moves to one place. ai/context/ is split per file below.
DIRS = [
    ("ai/obsidian/", "context/private/obsidian/"),
    ("research_notes/", "context/private/research/"),
    ("reports/", "context/private/reports/"),
    (".claude/notes/", "context/private/notes/"),
    (".claude/hooks/", "scripts/claude-hooks/"),
]
FILES = {
    ".claude/WORKLEFT.md": "context/private/agents/WORKLEFT.md",
    ".claude/from-azaria.md": "context/private/agents/from-azaria.md",
    ".claude/needs-azaria.md": "context/private/agents/needs-azaria.md",
    ".claude/first-message.txt": "context/private/agents/first-message.txt",
    ".claude/g53-findings.txt": "context/private/agents/g53-findings.txt",
}
# runtime state named by prefix (the work-left hook's files, the until-done switch): untracked, moved by prefix
PREFIXES = [
    (".claude/.work-left.", "context/private/agents/work-left/.work-left."),
    (".claude/until-done", "context/private/agents/until-done"),
]
# what Claude Code itself reads from .claude/ — it stays
HARNESS = ("settings.json", "settings.local.json", "launch.json", "skills/", "worktrees/")
TEXT_MAX = 5 * 1024 * 1024
LINK = re.compile(r"(\]\()([^)\s]+)(\))")


def git(*args, inp=None):
    p = subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, input=inp)
    if p.returncode != 0:
        raise SystemExit(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def export_rules():
    spec = importlib.util.spec_from_file_location("public_export", REPO / "scripts/release/public-export.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod, mod.load_rules("exclude.txt"), mod.load_rules("binaries.txt", keep=True)


def plan(tracked: list[str]) -> dict[str, str]:
    """old path → new path, for every tracked file that moves."""
    mod, excl, keep = export_rules()
    out = {}
    for rel in tracked:
        if rel.startswith("ai/context/"):
            tail = rel[len("ai/context/"):]
            held = mod.ruled(rel, excl) is not None or (mod.BINARY_DOC.search(rel) and mod.ruled(rel, keep) is None)
            out[rel] = ("context/private/docs/" if held else "context/dgo/") + tail
        elif rel in FILES:
            out[rel] = FILES[rel]
        else:
            for old, new in DIRS:
                if rel.startswith(old):
                    out[rel] = new + rel[len(old):]
                    break
    return out


def untracked_moves(moves: dict[str, str]) -> dict[str, str]:
    """old → new for files on disk under an old root that git does not track (notes, findings, a hook's state)."""
    out = {}
    roots = [o for o, _ in DIRS] + ["ai/context/", ".claude/"]
    for root in roots:
        base = REPO / root
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            rel_dir = os.path.relpath(dirpath, REPO).replace(os.sep, "/")
            if rel_dir.startswith((".claude/worktrees", ".claude/skills")) or "__pycache__" in rel_dir:
                dirnames[:] = []
                continue
            for f in filenames:
                rel = f"{rel_dir}/{f}"
                if rel in moves or rel in out:
                    continue
                new = target_of(rel)
                if new:
                    out[rel] = new
    return out


def target_of(rel: str) -> str | None:
    if rel in FILES:
        return FILES[rel]
    for old, new in PREFIXES:
        if rel.startswith(old):
            return new + rel[len(old):]
    for old, new in DIRS:
        if rel.startswith(old):
            return new + rel[len(old):]
    if rel.startswith("ai/context/"):           # untracked there: the office's own working note
        return "context/private/docs/" + rel[len("ai/context/"):]
    if rel.startswith(".claude/") and not rel[len(".claude/"):].startswith(HARNESS):
        return "context/private/agents/" + rel[len(".claude/"):]
    return None


def dir_map(moves: dict[str, str]) -> list[tuple[str, str]]:
    """A directory of ai/context/ named as text: to the side its files went, and to context/dgo/ when they split
    (research/: one product note, one private). ai/context/ itself, bare, is `context/`."""
    sides: dict[str, set[str]] = {}
    for old, new in moves.items():
        if not old.startswith("ai/context/"):
            continue
        parts = old[len("ai/context/"):].split("/")[:-1]
        side = "context/dgo/" if new.startswith("context/dgo/") else "context/private/docs/"
        for i in range(1, len(parts) + 1):
            sides.setdefault("/".join(parts[:i]) + "/", set()).add(side)
    return [("ai/context/" + d, ("context/dgo/" if "context/dgo/" in s else "context/private/docs/") + d)
            for d, s in sides.items()]


# never rewritten: they name the old roots as data
SELF = {"scripts/context-move.py", "scripts/refactor/context-root-lint.py"}


def path_rx(old: str) -> re.Pattern:
    # a path as text: not glued to a word before it (so `xai/context` and `apps/indox/reports/` stay), any absolute
    # checkout prefix before it allowed (`/root/digital-office/ai/obsidian/`); `reports/` only with what follows it
    # …and never glued to a backslash: `\.claude/notes/` inside a regex is code, rewritten by hand (G126 names it)
    lead = r"(?<![A-Za-z0-9_\-\\])" if not old.startswith("reports/") else r"(?<![A-Za-z0-9_\-./\\])"
    return re.compile(lead + re.escape(old))


def rewrite_text(text: str, pairs: list[tuple[str, str, re.Pattern]]) -> str:
    for old, new, rx in pairs:
        if old in text:
            text = rx.sub(new, text)
    return text


def relink(text: str, old_file: str, new_file: str, where: dict[str, str]) -> str:
    """Markdown links re-resolved: the target as it was seen from the file's old place, moved if it moved, and
    written again relative to the file's new place."""
    old_dir, new_dir = posixpath.dirname(old_file), posixpath.dirname(new_file)

    def one(m):
        target = m.group(2)
        if re.match(r"^([a-z]+:|#|/|<)", target):
            return m.group(0)
        path, _, frag = target.partition("#")
        if not path:
            return m.group(0)
        abs_old = posixpath.normpath(posixpath.join(old_dir, path))
        abs_new = where.get(abs_old)
        if abs_new is None:
            for d_old, d_new in sorted(DIR_PAIRS, key=lambda p: -len(p[0])):
                if (abs_old + "/").startswith(d_old):
                    abs_new = (d_new + (abs_old + "/")[len(d_old):]).rstrip("/")
                    break
        abs_new = abs_new or abs_old
        if abs_new == abs_old and old_dir == new_dir:
            return m.group(0)
        rel = posixpath.relpath(abs_new, new_dir or ".")
        return m.group(1) + rel + (("#" + frag) if frag else "") + m.group(3)

    return LINK.sub(one, text)


DIR_PAIRS: list[tuple[str, str]] = []


def is_text(p: Path) -> bool:
    try:
        if p.stat().st_size > TEXT_MAX:
            return False
        with open(p, "rb") as f:
            return b"\0" not in f.read(8192)
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--leftovers", action="store_true")
    a = ap.parse_args()

    tracked = [l for l in git("ls-files", "-z").split("\0") if l]
    moves = {} if a.leftovers else plan(tracked)
    loose = untracked_moves(moves)
    where = {**moves, **loose}
    DIR_PAIRS[:] = dir_map(moves) + [(o, n) for o, n in DIRS] + [("ai/context/", "context/")]
    pairs = [(o, n, path_rx(o)) for o, n in sorted(where.items(), key=lambda p: -len(p[0]))]
    pairs += [(o, n, path_rx(o)) for o, n in sorted(set(DIR_PAIRS), key=lambda p: -len(p[0]))]
    pairs += [(o, n, path_rx(o)) for o, n in PREFIXES]

    dirty = {l[3:] for l in git("status", "--porcelain", "--untracked-files=no").splitlines() if l[:2].strip()}
    staged = [l for l in git("diff", "--cached", "--name-only").splitlines() if l]
    if a.apply and staged:
        raise SystemExit(f"refused: the index already holds changes ({len(staged)} path(s), e.g. {staged[0]}); "
                         "a context move commits the index alone")

    # the rewrite runs over every tracked text file, every moved one and every moved untracked note; on an office's
    # leftovers only over those notes (its tracked files came with the line). Links first: a link is resolved from
    # the text as it was, then the text's plain paths are rewritten.
    tracked_set = set(tracked)
    rewrites, skipped = [], []
    for rel in ([] if a.leftovers else tracked) + list(loose):
        if rel in SELF:
            continue
        new = where.get(rel, rel)
        if rel in dirty and rel not in moves:
            skipped.append(rel)
            continue
        p = REPO / rel
        if not p.is_file() or not is_text(p):
            continue
        text = p.read_bytes().decode("utf-8", "surrogateescape")     # bytes: a CRLF file keeps its line ends
        out = relink(text, rel, new, where) if rel.endswith(".md") else text
        out = rewrite_text(out, pairs)
        if out != text:
            rewrites.append((rel, new, out))

    print(f"tracked files moving: {len(moves)}  (context/dgo {sum(v.startswith('context/dgo/') for v in moves.values())},"
          f" context/private {sum(v.startswith('context/private/') for v in moves.values())},"
          f" scripts/claude-hooks {sum(v.startswith('scripts/claude-hooks/') for v in moves.values())})")
    print(f"untracked files moving: {len(loose)}")
    print(f"files whose references are rewritten: {len(rewrites)}")
    print(f"tracked files skipped (uncommitted changes of another writer): {len(skipped)}")
    for rel in skipped:
        print(f"  skipped  {rel}")
    if not a.apply:
        return 0

    # 1. the index: each tracked file's entry moves with its blob and mode
    entries = git("ls-files", "-s", "-z", "--", *moves).split("\0") if moves else []
    info = []
    for e in entries:
        if not e:
            continue
        meta, path = e.split("\t", 1)
        mode, blob, _stage = meta.split()
        info.append(f"0 {'0' * 40}\t{path}")
        info.append(f"{mode} {blob}\t{moves[path]}")
    if info:
        git("update-index", "--index-info", inp="\n".join(info) + "\n")
    # 2. the disk
    for old, new in where.items():
        src, dst = REPO / old, REPO / new
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dst)
    # 3. the references, written where each file now is; tracked ones are staged (they were clean)
    unwritable = []
    for rel, new, out in rewrites:
        try:
            (REPO / new).write_bytes(out.encode("utf-8", "surrogateescape"))
        except PermissionError:                   # a note another user owns (root's): moved, its text left as it was
            unwritable.append(new)
    for new in unwritable:
        print(f"  not rewritten (not this user's to write)  {new}")
    # a moved file another writer had changed keeps its change UNSTAGED: only the rename and clean rewrites are staged
    stage = [new for rel, new, _ in rewrites if rel in tracked_set and rel not in dirty]
    for i in range(0, len(stage), 200):
        git("add", "--", *stage[i:i + 200])
    # 4. emptied old directories (a compiled cache left behind is only a cache)
    for root in ["ai/context", "ai/obsidian", "research_notes", "reports", ".claude/notes", ".claude/hooks", "ai"]:
        for dirpath, _dirs, _files in sorted(os.walk(REPO / root), key=lambda t: -len(t[0])):
            if os.path.basename(dirpath) == "__pycache__":
                shutil.rmtree(dirpath, ignore_errors=True)
                continue
            try:
                os.rmdir(dirpath)
            except OSError:
                pass
    print("applied: nothing is committed; review `git diff --cached --stat`, then commit the index")
    return 0


if __name__ == "__main__":
    sys.exit(main())
