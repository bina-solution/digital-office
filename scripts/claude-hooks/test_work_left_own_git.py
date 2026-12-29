#!/usr/bin/env python3
"""test_work_left_own_git.py — the checkout's git state holds only a session that wrote to git itself (DGO-4356).

Run beside work-left.py: `python3 test_work_left_own_git.py`. Needs git; makes its own temp repositories.

WHY. Azaria's app opens its conversations as sessions in the DGO's checkout, so the Stop hook runs in them too. A
person wrote «היי»; the hook held the turn on nine commits other sessions had made, and Azaria told him about the
commits, `origin` and WORKLEFT.md. Checks 1-2 (undelivered commits, staged files) now hold only a session whose own
transcript ran a git command that writes; with no readable transcript they hold as before (test_work_left_push.py).
"""
import importlib.util
import json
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


def repo_with_undelivered_commit(tmp):
    """A checkout whose `origin` has the branch, one commit behind it."""
    bare, work = os.path.join(tmp, "origin.git"), os.path.join(tmp, "work")
    subprocess.run(["git", "init", "-q", "--bare", bare], check=True)
    subprocess.run(["git", "init", "-q", "-b", "hp-dgo", work], check=True)
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.invalid")
    git(work, "remote", "add", "origin", bare)
    with open(os.path.join(work, "a.txt"), "w") as fh:
        fh.write("1\n")
    git(work, "add", "a.txt")
    git(work, "commit", "-q", "-m", "first")
    git(work, "push", "-q", "origin", "hp-dgo")
    with open(os.path.join(work, "a.txt"), "a") as fh:
        fh.write("2\n")
    git(work, "commit", "-q", "-am", "second, made by another session")
    return work


def transcript(tmp, name, rows):
    """A transcript as the harness writes it: one JSON object per line."""
    path = os.path.join(tmp, name + ".jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


def user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def said(text):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}}


def bash(cmd):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": cmd, "description": "x"}}]}}


def stop(repo, session, path=None):
    """The hook, run as the harness runs it; checks 5-7 off, so only checks 1-3 speak."""
    e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1", CLAUDE_SKIP_WAIT_CHECK="1",
             CLAUDE_SKIP_NOTES_CHECK="1")
    e.pop("CLAUDE_SKIP_WORKLEFT", None)
    payload = {"stop_hook_active": False, "session_id": session, "cwd": repo}
    if path:
        payload["transcript_path"] = path
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload).encode("utf-8"), env=e, cwd=repo,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def main():
    for cmd, want in (("git commit -m x", True), ("cd /a && git -c core.filemode=true commit -q -F m", True),
                      ("GIT_INDEX_FILE=/tmp/i git commit -m x", True), ("git -C /repo add a.txt", True),
                      ("DGO_GIT_OVERRIDE=1 git merge dgo-stable", True),
                      ('git -c user.name="Bina Claude (hp-laptop)" -c user.email="c@hp.invalid" commit -q -F m', True),
                      ('git -C "/a b" commit -m x', True), ("bash -c 'git commit -m x'", True),
                      ("GIT_INDEX_FILE=/tmp/i git \\\n  commit -m x", True),
                      ("git update-index --add --chmod=+x scripts/x.sh", True), ("git status --short", False),
                      ("git log --grep commit -5", False), ("git diff --cached --name-only", False),
                      ("echo 'see git'; ls", False)):
        check("GIT_WRITE %s: %s" % ("matches" if want else "skips", cmd), bool(wl.GIT_WRITE.search(cmd)) == want)
    import time
    t0 = time.time()
    wl.GIT_WRITE.search("git" + " --x" * 60 + " status")   # a long run of options must never backtrack
    check("GIT_WRITE on 60 options stays under a second", time.time() - t0 < 1, round(time.time() - t0, 2))

    tmp = tempfile.mkdtemp(prefix="wl-own-git-")
    repo = repo_with_undelivered_commit(tmp)

    # the photographed case: a conversation that only said hello, in a checkout with another session's commit
    hello = transcript(tmp, "hello", [user("היי"), said("היי, אני כאן. במה אפשר לעזור? (git commit is a word here)")])
    rc, err = stop(repo, "chat-hello", hello)
    check("a conversation that wrote nothing to git is not held on another session's commit", rc == 0, (rc, err[:300]))
    check("…and is not told about it", "not yet delivered" not in err, err[:300])

    # a session that ran a read-only git command is still not one that wrote
    looked = transcript(tmp, "looked", [user("מה המצב"), bash("git status --short && git log -3")])
    rc, err = stop(repo, "chat-looked", looked)
    check("a session that only read git is not held", rc == 0, (rc, err[:300]))

    # a session that committed is held, exactly as before
    committed = transcript(tmp, "committed", [user("תתקן"), bash("git -c core.filemode=true commit -q -F /tmp/m")])
    rc, err = stop(repo, "work-committed", committed)
    check("a session that committed is held while a commit is undelivered", rc == 2, (rc, err[:300]))
    check("…with the undelivered line", "not yet delivered" in err, err[:300])

    # no readable transcript: nobody knows which session this is, so the hold stays (DGO-3360's behaviour)
    rc, err = stop(repo, "no-transcript", os.path.join(tmp, "missing.jsonl"))
    check("an unreadable transcript holds as before", rc == 2 and "not yet delivered" in err, (rc, err[:300]))

    # staged files: another writer's in-flight work holds only a session that staged or committed itself
    with open(os.path.join(repo, "b.txt"), "w") as fh:
        fh.write("b\n")
    git(repo, "add", "b.txt")
    rc, err = stop(repo, "chat-hello-2", hello)
    check("a conversation is not held on files another writer staged", "staged but never committed" not in err,
          err[:300])
    added = transcript(tmp, "added", [user("תוסיף"), bash("git add b.txt")])
    rc, err = stop(repo, "work-added", added)
    check("a session that staged is held on its staged files", rc == 2 and "staged but never committed" in err,
          (rc, err[:300]))

    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
