#!/usr/bin/env python3
"""test_code_step — a fresh clone of a release copy ends with a platform.state.yaml (EXF-8), and an
office's own platform.state.yaml survives every checkout, byte for byte (C18).

The public release carries no platform.state.yaml: a new office starts from platform.state.default.yaml.
step_code's fallback copied the default BEFORE the commit was checked out, so on a fresh
`clone --no-checkout` it ran on an empty tree, and the state step then had no file to write — measured
on examplef, 2026-10-22. This runs the script step_code sends to the machine, against a scratch repo
shaped like the release.

C18 (v040-919): the line stops tracking platform.state.yaml. The step restored git's copy first
(`git checkout --`, the HOME office's while it was tracked), and once it is not, its fallback copied the
default OVER the office's own. Now the machine's own copy is kept across the checkout — to a commit that
still tracks the file, to the one that untracks it, and after — and only a machine with none gets the
default.

Run: python3 apps/dgo-extend/tests/test_code_step.py  (inside the app's image, or with its deps + git)
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import converge  # noqa: E402

FAIL = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()


def script_for(office: dict) -> str:
    """The script step_code sends to the machine, `set -e` first as start_detached runs it."""
    sent = {}
    real = converge.start_detached, converge.wait_detached
    commit = office["source"]["commit"]
    try:
        converge.start_detached = lambda o, step, script, secret=False: sent.update(script=script)
        converge.wait_detached = lambda o, step, emit, limit=0, every=0: "HEAD=" + commit
        converge.step_code(office, {}, lambda *_: None)
    finally:
        converge.start_detached, converge.wait_detached = real
    return "set -e\n" + sent["script"]


def own_state_kept(d: str) -> None:
    """C18: the office's own platform.state.yaml across the checkouts of the line's untrack."""
    src = Path(d, "line")
    src.mkdir()
    git(src, "init", "-q", "-b", "dgo-stable")
    home = "apps:\n  home: { enabled: true }\n"            # the HOME office's copy, which git carried
    default = "apps:\n  def: { enabled: true }\n"
    Path(src, "platform.state.yaml").write_text(home)
    Path(src, "platform.state.default.yaml").write_text(default)
    Path(src, ".gitignore").write_text("/platform.state.yaml\n")
    Path(src, "README.md").write_text("one\n")
    git(src, "add", "-A")
    git(src, "add", "-f", "platform.state.yaml")
    git(src, "commit", "-q", "-m", "tracked")
    a = git(src, "rev-parse", "HEAD")
    Path(src, "README.md").write_text("two\n")
    git(src, "commit", "-q", "-am", "still tracked")
    a2 = git(src, "rev-parse", "HEAD")
    git(src, "rm", "-q", "--cached", "platform.state.yaml")
    git(src, "commit", "-q", "-m", "platform.state.yaml leaves git")
    b = git(src, "rev-parse", "HEAD")
    Path(src, "README.md").write_text("three\n")
    git(src, "commit", "-q", "-am", "after")
    c = git(src, "rev-parse", "HEAD")

    path = Path(d, "machine")
    git(Path(d), "clone", "-q", str(src), str(path))
    git(path, "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", a)
    state = path / "platform.state.yaml"
    own = b"apps:\n  mine: { state: enabled, by: dgo-extend }\n# this office's own, \xd7\xa9 bytes\n"
    state.write_bytes(own)
    os.utime(state, (1767225600, 1767225600))

    def converge_to(commit: str, what: str):
        office = {"id": "t", "path": str(path), "machine": "m",
                  "source": {"repo": str(src), "branch": "dgo-stable", "commit": commit}}
        out = subprocess.run(["bash", "-c", script_for(office)], capture_output=True, text=True, timeout=60)
        check(out.returncode == 0, f"{what}: the code step's script runs: {out.stdout[-300:]} {out.stderr[-300:]}")
        check(git(path, "rev-parse", "HEAD") == commit, f"{what}: at the declared commit")
        return out

    out = converge_to(a2, "to a commit that still tracks it")
    check(state.read_bytes() == own, "…the office's own file kept, never git's copy (the HOME office's)")
    check("STASHED" not in out.stdout and not git(path, "stash", "list"), "…and never stashed")
    out = converge_to(b, "to the commit that untracks it")
    check(state.read_bytes() == own, "…the office's own file kept byte for byte, not deleted")
    check(os.stat(state).st_mtime == 1767225600, "…its time too")
    check(git(path, "ls-files", "platform.state.yaml") == "", "…and untracked")
    out = converge_to(c, "after it, the file untracked")
    check(state.read_bytes() == own, "…the office's own file kept, never replaced by the default")
    state.unlink()
    converge_to(c, "a machine with none")
    check(state.exists() and state.read_text() == default, "…gets one, from the version's default")
    check(not list(Path(path, ".git").glob("dgo-own-state.*")), "no copy left behind in .git")


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        own_state_kept(d)
    with tempfile.TemporaryDirectory() as d:
        src = Path(d, "src")
        src.mkdir()
        git(src, "init", "-q", "-b", "dgo-stable")
        Path(src, "platform.state.default.yaml").write_text("apps: {}\n")
        Path(src, "README.md").write_text("release\n")
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", "release")
        commit = git(src, "rev-parse", "HEAD")
        office = {"id": "t", "path": str(Path(d, "office")), "machine": "m",
                  "source": {"repo": str(src), "branch": "dgo-stable", "commit": commit}}
        sent = {}
        real = converge.start_detached, converge.wait_detached
        try:
            converge.start_detached = lambda o, step, script, secret=False: sent.update(script=script)
            converge.wait_detached = lambda o, step, emit, limit=0, every=0: "HEAD=" + commit
            converge.step_code(office, {}, lambda *_: None)
        finally:
            converge.start_detached, converge.wait_detached = real
        out = subprocess.run(["bash", "-c", sent["script"]], capture_output=True, text=True, timeout=60)
        check(out.returncode == 0, f"the code step's script runs: {out.stderr[-400:]}")
        state = Path(office["path"], "platform.state.yaml")
        check(state.exists() and state.read_text() == "apps: {}\n",
              "a fresh clone of a release copy ends with platform.state.yaml, made from the default")
        check(("HEAD=" + commit) in out.stdout, "…at the declared commit")
    for f in FAIL:
        print("FAIL", f)
    print("PASS test_code_step" if not FAIL else f"{len(FAIL)} failure(s)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
