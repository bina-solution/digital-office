#!/usr/bin/env python3
"""test_probes — the sweep of the gates' probe trees (apps/ci/probes.py, DGO-3899) takes what is left behind and nothing else.

A throwaway git repository with real work trees, aged by their files' own times. Read from what is on the disk and in
git afterwards, never only from the report. The engine and /proc are given: no daemon is needed.

    python3 apps/ci/test_probes.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import probes  # noqa: E402

FAIL: list[str] = []
OLD = time.time() - 72 * 3600


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def git(where, *args):
    # the hooks of the machine that runs this (an office's branch rule) are not this repository's
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                           "-C", str(where), *args], check=True, capture_output=True, text=True).stdout.strip()


def age(path):
    """Everything in the tree, and git's own record of its HEAD, as if left three days ago."""
    admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    for p in [admin / "HEAD", admin / "logs" / "HEAD"]:
        os.utime(p, (OLD, OLD))
    for top, dirs, files in os.walk(path, topdown=False):
        for n in files:
            os.utime(os.path.join(top, n), (OLD, OLD), follow_symlinks=False)
        os.utime(top, (OLD, OLD))


def main() -> int:
    d = Path(tempfile.mkdtemp()).resolve()
    repo = d / "office"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a", encoding="utf-8")
    (repo / ".gitignore").write_text(".generated/\n__pycache__/\n*.pyc\ndata/\n.env\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "one")
    check(probes.sweep(repo, True, mounted=lambda: 1 / 0)["kept"] == [], "no work tree: the engine is not even asked")

    def tree(name, *args):
        git(repo, "worktree", "add", "-q", *(args or ("--detach",)), str(d / name))
        return d / name
    names = ["clean", "remade", "own-commit", "changed", "untracked", "ignored", "env", "fresh", "read", "locked",
             "mounted", "stood", "gone-folder"]
    t = {n: tree(n) for n in names}
    t["branch"] = tree("branch", "-b", "work")
    # a branch stopped in a rebase reads as detached and clean; its uncommitted edit is in the autostash alone
    t["rebase"] = tree("rebase", "-b", "turned")
    for n in ("r1", "r2"):
        (t["rebase"] / n).write_text(n, encoding="utf-8")
        git(t["rebase"], "add", "-A")
        git(t["rebase"], "commit", "-qm", n)
    (t["rebase"] / "a.txt").write_text("not committed", encoding="utf-8")
    git(t["rebase"], "-c", "sequence.editor=sed -i s/^pick/edit/", "rebase", "-q", "-i", "--autostash", "HEAD~1")
    (t["remade"] / ".generated").mkdir()
    (t["remade"] / ".generated" / "compose.yml").write_text("x", encoding="utf-8")
    (t["remade"] / "lib" / "__pycache__").mkdir(parents=True)
    (t["remade"] / "lib" / "__pycache__" / "m.pyc").write_text("x", encoding="utf-8")
    (t["own-commit"] / "b.txt").write_text("b", encoding="utf-8")
    git(t["own-commit"], "add", "-A")
    git(t["own-commit"], "commit", "-qm", "a probe's own commit")
    before = git(t["own-commit"], "rev-parse", "HEAD")
    git(t["own-commit"], "commit", "-q", "--amend", "-m", "said again")
    own = git(t["own-commit"], "rev-parse", "HEAD")
    (t["changed"] / "a.txt").write_text("changed", encoding="utf-8")
    (t["untracked"] / "new.txt").write_text("n", encoding="utf-8")
    (t["ignored"] / "data").mkdir()
    (t["ignored"] / "data" / "proof.log").write_text("p", encoding="utf-8")
    (t["env"] / ".env").write_text("K=1", encoding="utf-8")
    git(repo, "worktree", "lock", str(t["locked"]))
    for n, p in t.items():
        if n != "fresh":
            age(p)
    git(t["read"], "status")                                 # a reader rewrites the index, and gc the logs of every
    git(repo, "reflog", "expire", "--all")                   # tree (the HP, 2026-12-23): neither is a use of it
    log = Path(git(t["read"], "rev-parse", "--absolute-git-dir")) / "logs" / "HEAD"
    check(time.time() - log.stat().st_mtime < 3600, "the case is real: gc made the old tree's log young")
    subprocess.run(["mv", str(t["gone-folder"]), str(d / "moved")], check=True)
    given = {"mounted": lambda: [str(t["mounted"] / "apps"), "/var/lib/x"], "cwds": lambda: [str(t["stood"]), "/"]}
    go = {"clean", "remade", "own-commit", "read"}

    rep = probes.sweep(repo, False, **given)
    check({Path(x["path"]).name for x in rep["gone"]} == go, f"a dry run names what would go: {sorted(go)}")
    check(all(t[n].is_dir() for n in go), "a dry run removes nothing")
    check(probes.sweep(repo, True, mounted=lambda: None, cwds=given["cwds"])["gone"] == [],
          "an engine that does not answer keeps every tree")

    rep = probes.sweep(repo, True, **given)
    check({Path(x["path"]).name for x in rep["gone"]} == go and not any(t[n].exists() for n in go), "--apply takes them away")
    left = {n for n in t if n not in go and n != "gone-folder"}
    check(all(t[n].is_dir() for n in left), f"everything else is on the disk: {sorted(left)}")
    check((t["changed"] / "a.txt").read_text(encoding="utf-8") == "changed" and (t["untracked"] / "new.txt").is_file()
          and (t["ignored"] / "data" / "proof.log").is_file() and (t["env"] / ".env").is_file(), "with what is in it")
    why = {Path(x["path"]).name: x["why"] for x in rep["kept"]}
    for n, w in {"changed": "uncommitted changes", "untracked": "uncommitted changes", "ignored": "ignored files (data/)",
                 "env": "ignored files (.env)", "fresh": "changed in the last 48 hours", "locked": "locked",
                 "mounted": "a container mounts it", "stood": "a process stands in it", "branch": "on a branch",
                 "rebase": "a rebase, merge or bisect is open in it",
                 "gone-folder": "its folder is not seen from here"}.items():
        check(why.get(n) == w, f"{n} stays: {w}")
    check("gone-folder" in git(repo, "worktree", "list"), "a registration whose folder is not seen from here is left")
    check(set(git(repo, "for-each-ref", "--format=%(refname)", "refs/dgo").split())
          == {f"refs/dgo/probes/{own}", f"refs/dgo/probes/{before}"},
          "a commit no branch holds gets a ref of its own, the one it was amended from too, and no other does")
    git(repo, "worktree", "add", "-q", "--detach", str(d / "back"), own)
    check((d / "back" / "b.txt").read_text(encoding="utf-8") == "b", "and the tree comes back from it")
    # one tree that cannot be read, or cannot be emptied, stops no other; what went is said although the rest is cut off
    more = {n: tree(n) for n in ("a-odd", "b-shut", "c-last")}
    (more["b-shut"] / "lib" / "__pycache__").mkdir(parents=True)
    for p in more.values():
        age(p)
    (more["b-shut"] / "lib" / "__pycache__").chmod(0o555)
    real, told = probes.unsaved, []

    def odd(path):
        if path.endswith("a-odd"):
            raise subprocess.TimeoutExpired("git", 300)
        return real(path)
    probes.unsaved = odd
    try:
        rep2 = probes.sweep(repo, True, gone=lambda x: told.append(Path(x["path"]).name), **given)
    finally:
        probes.unsaved = real
        if (more["b-shut"] / "lib" / "__pycache__").is_dir():   # root (the gates' runner) is stopped by no mode: it went
            (more["b-shut"] / "lib" / "__pycache__").chmod(0o755)
    why = {Path(x["path"]).name: x["why"] for x in rep2["kept"]}
    check(why.get("a-odd") == "not read (TimeoutExpired)" and more["a-odd"].is_dir(), "a tree git does not answer for stays")
    if os.geteuid():                                          # root may empty any folder: the case is the other user's
        check(why.get("b-shut", "").startswith("a folder of it is not this user's to delete (lib/__pycache__")
              and (more["b-shut"] / "a.txt").is_file(), "a tree with a folder another user made stays whole")
    check("c-last" in told and not more["c-last"].exists(), "…and the one after them went, and was said as it did")
    stop, probes.STOP_S = probes.STOP_S, -1
    try:
        check(all("not reached" in x["why"] for x in probes.sweep(repo, True, **given)["kept"]) and more["a-odd"].is_dir(),
              "past its time the sweep begins no tree")
    finally:
        probes.STOP_S = stop
    # the hook the office calls by itself: a line for what went, and room made is said only when some was
    hooks = repo / "apps" / "ci" / "hooks"
    hooks.mkdir(parents=True)
    for n in ("hooks/make-room", "probes.py"):
        (repo / "apps" / "ci" / n).write_bytes((Path(__file__).resolve().parent / n).read_bytes())
    (repo / "scripts").symlink_to(Path(__file__).resolve().parents[2] / "scripts")
    fake = d / "bin"
    fake.mkdir()
    (fake / "docker").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fake / "docker").chmod(0o755)
    made = d / "made"
    env = {**{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "DGO_"))}, "NO_COLOR": "1",
           "PATH": f"{fake}:{os.environ['PATH']}", "DGO_ROOM_MADE": str(made), "DGO_DISK_LABEL": "a build"}
    first = subprocess.run(["bash", str(hooks / "make-room")], capture_output=True, text=True, env=env, timeout=300)
    check(first.returncode == 0 and made.is_file() and made.read_text().split() == ["ci"] and "removed: " in first.stdout
          and not more["a-odd"].exists(), "make-room takes what is left and says room was made")
    made.unlink(missing_ok=True)
    again = subprocess.run(["bash", str(hooks / "make-room")], capture_output=True, text=True, env=env, timeout=300)
    check(again.returncode == 0 and not made.exists() and "removed 0" in again.stdout, "…and says none when none was")
    said = probes.text(rep)
    check(said.startswith("probe trees: removed 4,") and str(t["ignored"]) in said and str(t["fresh"]) not in said,
          "the report names the old trees it keeps, and counts the rest")
    print(f"{len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
