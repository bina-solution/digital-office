#!/usr/bin/env python3
"""test_work_left_push.py — the stop hook never tells a session to `git push` (the office delivers, not the session).

Run beside work-left.py: `python3 test_work_left_push.py`. Needs git; makes its own temp repositories.

WHY (tonight's event). On this office `origin` is the PUBLIC repository. The office delivers through its git door
(follow's push_branch), and records that as refs/remotes/origin/BRANCH. The hook used to answer «commits are not on
'origin' — push before finishing: git push origin BRANCH», which sent a probe session to push to the public place.
Both pushes failed only because the Dell has no GitHub credentials. The hook now says the commits are not yet
delivered, and that delivery is the office's own.
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "work-left.py")
spec = importlib.util.spec_from_file_location("work_left", HOOK)
wl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wl)
FAILED = []


def check(name, ok, got=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   got %r" % (got,)))
    if not ok:
        FAILED.append(name)


def git(repo, *a):
    return subprocess.run(["git", "-C", repo] + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=True).stdout.decode("utf-8").strip()


def stop(repo):
    """The hook, run as the harness runs it: a Stop payload on stdin, the project folder in the environment."""
    e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1")
    e.pop("CLAUDE_SKIP_WAIT_CHECK", None)
    e.pop("CLAUDE_SKIP_WORKLEFT", None)
    payload = {"stop_hook_active": False, "session_id": "push-test", "cwd": repo}
    import json
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload).encode("utf-8"), env=e, cwd=repo,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def repo_with_undelivered_commit(tmp):
    """A checkout whose `origin` (a bare repo, named like the public one) has the branch, one commit behind."""
    bare = os.path.join(tmp, "origin.git")
    work = os.path.join(tmp, "work")
    subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
    subprocess.run(["git", "init", "-q", "-b", "dell-dgo", work], check=True)
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.invalid")
    git(work, "remote", "add", "origin", bare)
    with open(os.path.join(work, "a.txt"), "w") as fh:
        fh.write("1\n")
    git(work, "add", "a.txt")
    git(work, "commit", "-q", "-m", "first")
    git(work, "push", "-q", "origin", "dell-dgo")          # origin/dell-dgo now exists
    with open(os.path.join(work, "a.txt"), "a") as fh:
        fh.write("2\n")
    git(work, "commit", "-q", "-am", "second, not delivered")
    return work


def main():
    tmp = tempfile.mkdtemp(prefix="wl-push-")
    repo = repo_with_undelivered_commit(tmp)
    # the hook must see the commit as undelivered, or the test proves nothing
    cwd = os.getcwd()
    os.chdir(repo)
    try:
        seen = wl.unpushed("dell-dgo")
    finally:
        os.chdir(cwd)
    check("the commit is seen as undelivered", any(n == 1 for _, n in seen), seen)
    rc, err = stop(repo)
    check("the stop is still held while a commit is undelivered", rc == 2, (rc, err[:200]))
    check("the message says the commit is not yet delivered", "not yet delivered" in err, err[:400])
    check("the message never tells a session to git push", "git push" not in err, err[:400])
    check("the message names the office as the one who delivers", "the office" in err, err[:400])
    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
