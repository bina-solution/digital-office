#!/usr/bin/env python3
"""probes.py — the gates' probe trees: which of this checkout's work trees are left behind, and --apply takes them away.

The gates run on a probe commit in a work tree of its own, and nothing ever removed one: on 2026-12-21 the HP held 33 of
them, 10.4 GB, while its disk was under the floor and every take was skipped (DGO-3899). `git worktree list` names them
wherever they are, so no folder is declared for them.

A tree goes only when every one of these holds, asked of each tree right before it goes, the cheap questions first:
  - it is a probe: a detached HEAD, not locked, not the checkout itself, and its folder is seen from here;
  - no file of it changed for KEEP_H hours, and nothing was checked out in it for as long;
  - git calls it clean, untracked files included, it holds no ignored file but what a build makes again, and no rebase,
    merge or bisect is open in it (a branch in a rebase reads as detached and clean, its autostash held by nothing else);
  - every folder of it can be deleted by this user (git leaves half a tree otherwise, and forgets it);
  - no process stands in it and no container mounts it. An engine that does not answer keeps every tree.
It goes by `git worktree remove` without --force. A commit of its reflog that no branch holds stays under
refs/dgo/probes/<commit>, so a tree comes back with `git worktree add <folder> <commit>`. The rest is counted and named,
never touched. A registration whose folder is not seen is only counted: another machine's side (Windows, another
container) may be the one it is on.

NOT SEEN: a process of another container. The follow's own container reads its own /proc alone, and what it takes when
the disk is short may be a folder a session stands in after 48 idle hours. `git worktree lock` keeps a tree.

    probes.py [--apply] [--json]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

KEEP_H = 48
#: no tree is begun after this many seconds: a removal its caller's time limit cuts in half leaves a tree nobody can use
STOP_S = 420
#: what git keeps in a tree's own folder while an operation is open in it
OPEN = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG")
#: ignored folders and files a build or a run makes again; any other ignored file may be somebody's only copy
REMADE = {".generated", "__pycache__", "node_modules", ".pytest_cache", ".ruff_cache", ".mypy_cache"}


def git(where, *args, timeout=300) -> subprocess.CompletedProcess:
    # GIT_OPTIONAL_LOCKS=0: a reader never rewrites another session's index
    return subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True, timeout=timeout,
                          errors="replace", stdin=subprocess.DEVNULL, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})


def trees(repo) -> list[dict]:
    """Every registered work tree but the checkout itself, as `git worktree list --porcelain` says it."""
    r = git(repo, "worktree", "list", "--porcelain")
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "git worktree list failed")
    out = []
    for block in r.stdout.split("\n\n"):
        lines = [ln.partition(" ") for ln in block.splitlines() if ln]
        if lines and lines[0][0] == "worktree":
            d = {k: v for k, _, v in lines}
            out.append({"path": d["worktree"], "commit": d.get("HEAD", ""), "detached": "detached" in d,
                        "locked": "locked" in d})
    return out[1:]                                          # git names the main work tree first


def measure(path) -> tuple[float, int, str]:
    """(the newest change of anything in it, the bytes it takes, a folder of it this user cannot empty). No link is
    followed."""
    newest, size, shut = 0.0, 0, ""
    for top, dirs, files in os.walk(path):
        if not shut and not os.access(top, os.W_OK | os.X_OK):
            shut = os.path.relpath(top, path)
        for name in [*files, ""]:
            try:
                st = os.lstat(os.path.join(top, name) if name else top)
            except OSError:
                continue
            newest, size = max(newest, st.st_mtime), size + st.st_blocks * 512
    return newest, size, shut


def admin(path) -> str:
    """git's own folder of this tree (<repo>/.git/worktrees/<name>)."""
    r = git(path, "rev-parse", "--absolute-git-dir")
    if r.returncode:
        raise RuntimeError("git cannot read it")
    return r.stdout.strip()


def checked_out(path) -> float:
    """When HEAD last moved in it: a commit or a checkout rewrites the file. Not the index, which a plain `git status`
    rewrites, and not logs/HEAD, which `git gc` does: on the HP it made every tree of a week look an hour old."""
    return os.stat(os.path.join(admin(path), "HEAD")).st_mtime


def unsaved(path) -> str | None:
    """Why git would lose something with it, or None."""
    if any(os.path.exists(os.path.join(admin(path), x)) for x in OPEN):
        return "a rebase, merge or bisect is open in it"
    # matching + all: the ignored path itself; by default git says only «lib/» of a folder left with a __pycache__ alone
    r = git(path, "status", "--porcelain", "--ignored=matching", "--untracked-files=all", "-z")
    if r.returncode:
        return "git cannot read it"
    rows = [x for x in r.stdout.split("\0") if x]
    if any(not x.startswith("!!") for x in rows):
        return "uncommitted changes"
    kept = [x[3:] for x in rows if not REMADE & set(Path(x[3:]).parts) and not x.endswith(".pyc")]
    return f"ignored files ({', '.join(sorted(kept)[:3])})" if kept else None


def mounts() -> list[str] | None:
    """What the engine's running containers mount from the host; None when it does not answer."""
    try:
        ids = subprocess.run(["docker", "ps", "-q"], capture_output=True, text=True, timeout=60)
        if ids.returncode:
            return None
        if not ids.stdout.split():
            return []
        r = subprocess.run(["docker", "inspect", "-f", "{{range .Mounts}}{{println .Source}}{{end}}", *ids.stdout.split()],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.split("\n") if r.returncode == 0 else None


def standing() -> list[str]:
    """The folders processes stand in, as far as /proc shows them from here."""
    out = []
    for p in Path("/proc").glob("[0-9]*/cwd"):
        try:
            out.append(os.readlink(p))
        except OSError:
            continue
    return out


def within(places, path) -> bool:
    root = os.path.realpath(path)
    return any(os.path.realpath(p) == root or os.path.realpath(p).startswith(root + os.sep) for p in places if p)


def judge(t, now, mounted, cwds) -> dict:
    """The tree with its verdict: `why` is what keeps it, None when it may go; `old` says the hours are up. The engine and
    /proc are asked last, of a tree nothing else keeps: their answer is the one that ages while a loaded disk is read."""
    t = {**t, "bytes": 0, "old": False}
    if not os.path.isdir(t["path"]):
        return {**t, "why": "its folder is not seen from here"}
    if not t["detached"]:
        return {**t, "why": "on a branch"}
    if t["locked"]:
        return {**t, "why": "locked"}
    try:                                                    # one tree git or the disk cannot answer for stops no other
        recent = {"why": f"changed in the last {KEEP_H} hours"}
        if now - checked_out(t["path"]) < KEEP_H * 3600:
            return {**t, **recent}
        newest, t["bytes"], shut = measure(t["path"])
        if now - newest < KEEP_H * 3600:
            return {**t, **recent}
        t["old"] = True
        if shut:
            return {**t, "why": f"a folder of it is not this user's to delete ({shut})"}
        why = unsaved(t["path"])
        if why:
            return {**t, "why": why}
        used = mounted()
        if used is None:
            return {**t, "why": "the engine did not answer, so a container may mount it"}
        if within(used, t["path"]):
            return {**t, "why": "a container mounts it"}
        return {**t, "why": "a process stands in it" if within(cwds(), t["path"]) else None}
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        return {**t, "why": f"not read ({type(e).__name__})"}


def remove(repo, t) -> str | None:
    """Takes one tree away; what stopped it, or None."""
    try:
        r = git(t["path"], "reflog", "--format=%H", "HEAD")
        for c in dict.fromkeys([t["commit"], *r.stdout.split()]):     # newest first: one ref holds those before it
            held = git(repo, "for-each-ref", "--count=1", "--contains", c, "refs/heads", "refs/remotes", "refs/dgo/probes")
            if held.returncode == 0 and held.stdout.strip():
                continue
            r = git(repo, "update-ref", f"refs/dgo/probes/{c}", c)
            if r.returncode:
                return "its commit could not be kept"
        r = git(repo, "worktree", "remove", t["path"], timeout=None)  # cut in half it is worth less than kept
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"not removed ({type(e).__name__})"
    return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ["git worktree remove failed"])[-1]


def sweep(repo, apply=False, now=None, mounted=mounts, cwds=standing, gone=lambda t: None) -> dict:
    """`gone` is told of each tree as it goes: what was done is said even when the rest is cut off."""
    rep = {"applied": apply, "gone": [], "kept": []}
    t0, now = time.monotonic(), time.time() if now is None else now
    for t in trees(repo):
        if time.monotonic() - t0 > STOP_S:
            rep["kept"].append({**t, "bytes": 0, "old": False, "why": f"not reached in {STOP_S} s: the next sweep's"})
            continue
        t = judge(t, now, mounted, cwds)
        if t["why"] is None and apply:
            t["why"] = remove(repo, t)
            if t["why"] is None:
                gone(t)
        rep["gone" if t["why"] is None else "kept"].append(t)
    return rep


def gb(n) -> str:
    return f"{n / 1e9:.1f} GB"


def line(t) -> str:
    return f"{t['path']} ({t['commit'][:9]}, {gb(t['bytes'])})"


def text(rep) -> str:
    gone, kept = rep["gone"], rep["kept"]
    out = [f"probe trees: {'removed' if rep['applied'] else 'would remove'} {len(gone)}, {gb(sum(t['bytes'] for t in gone))}"
           f"; kept {len(kept)}, {gb(sum(t['bytes'] for t in kept))}"]
    out += [] if rep["applied"] else [f"  would go: {line(t)}" for t in gone]        # --apply said each as it went
    # the old ones are named: somebody's work is in them, and only its owner can say it may go
    out += [f"  kept, over {KEEP_H} hours old: {t['path']} ({gb(t['bytes'])}) — {t['why']}" for t in kept if t["old"]]
    why: dict[str, int] = {}
    for t in kept:
        if not t["old"]:
            why[t["why"]] = why.get(t["why"], 0) + 1
    out += [f"  kept: {n} — {w}" for w, n in sorted(why.items())]
    return "\n".join(out)


def main(argv) -> int:
    if set(argv) - {"--apply", "--json"}:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        rep = sweep(Path(__file__).resolve().parents[2], "--apply" in argv,
                    gone=(lambda t: None) if "--json" in argv else lambda t: print(f"  removed: {line(t)}", flush=True))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        print(f"probe trees: not read ({e})", file=sys.stderr)
        return 1
    print(json.dumps(rep, ensure_ascii=False, indent=1) if "--json" in argv else text(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
