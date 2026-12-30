#!/usr/bin/env python3
"""test_work_left_own_git.py — the checkout's git state holds only a session that wrote to git itself (DGO-4356).

Run beside work-left.py: `python3 test_work_left_own_git.py`. Needs git; makes its own temp repositories.

WHY. Azaria's app opens its conversations as sessions in the DGO's checkout, so the Stop hook runs in them too. A
person wrote «היי»; the hook held the turn on nine commits other sessions had made, and Azaria told him about the
commits, `origin` and WORKLEFT.md. A session that made one commit was held on 147, 149 and 150 of others', again each
time somebody else committed (DGO-4730). Checks 1-2 (undelivered commits, staged files) hold a session only on the
commits whose subject it wrote and the files it edited or staged; with no readable transcript they hold as before
(test_work_left_push.py).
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


def tool(name, **inp):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": inp}]}}


def printed(text):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": text}]}}


def stop(repo, session, path=None, again=False):
    """The hook, run as the harness runs it; checks 5-7 off, so only checks 1-3 speak."""
    e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1", CLAUDE_SKIP_WAIT_CHECK="1",
             CLAUDE_SKIP_NOTES_CHECK="1")
    e.pop("CLAUDE_SKIP_WORKLEFT", None)
    payload = {"stop_hook_active": again, "session_id": session, "cwd": repo}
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
                      ("git stash list 2>/dev/null | wc -l", False), ("git stash show -p", False),
                      ("git stash", True), ("git stash push -m x", True), ("git stash pop", True),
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

    # a session that made its own commit is not held on another's, though it read its subject in a log
    theirs = "second, made by another session"
    committed = transcript(tmp, "committed", [user("תתקן"), bash("git -c core.filemode=true commit -q -F /tmp/m"),
                                              bash("git log -3"), printed("abc1234 " + theirs)])
    rc, err = stop(repo, "work-committed", committed)
    check("a session that committed is not held on another session's commit", rc == 0, (rc, err[:300]))

    # the session whose commit it is, is held: the subject on its command, or in the message file it wrote
    for how, row in (("on the command", bash('git commit -q -am "%s"' % theirs)),
                     ("in a message file, committed by a script of its own",
                      tool("Write", file_path="/tmp/m.msg", content=theirs + "\n\nwhy\n"))):
        rc, err = stop(repo, "work-own", transcript(tmp, "own", [user("תתקן"), row, bash("bash /tmp/c.sh m")]))
        check("a session is held on its own commit, the subject " + how, rc == 2, (rc, err[:300]))
        check("…with the undelivered line, one commit, by its name",
              "1 commit(s) on hp-dgo are not yet delivered" in err and theirs in err, err[:300])

    # shown once: another session's commit renews nothing; a second commit of its own does
    own = [user("תתקן"), bash('git commit -q -am "%s"' % theirs)]
    with open(os.path.join(repo, "a.txt"), "a") as fh:
        fh.write("3\n")
    git(repo, "commit", "-q", "-am", "third, of somebody else")
    rc, err = stop(repo, "work-own", transcript(tmp, "own", own), again=True)
    check("a commit of another session does not renew the finding", rc == 0, (rc, err[:300]))
    with open(os.path.join(repo, "a.txt"), "a") as fh:
        fh.write("4\n")
    git(repo, "commit", "-q", "-am", "fourth, its own")
    rc, err = stop(repo, "work-own", transcript(tmp, "own", own + [bash('git commit -am "fourth, its own"')]), again=True)
    check("a second commit of its own does, and counts two", rc == 2 and "2 commit(s)" in err, (rc, err[:300]))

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
    rc, err = stop(repo, "work-committed-2", committed)
    check("nor is a session that made a commit of its own", rc == 0, (rc, err[:300]))
    for how, row in (("git add b.txt", bash("git add b.txt")), ("git add -A", bash("cd /x && git add -A && ls")),
                     ("git add .", bash("git add .")), ("an edit of it", tool("Edit", file_path=repo + "/b.txt"))):
        rc, err = stop(repo, "work-added", transcript(tmp, "added", [user("תוסיף"), row]))
        check("a session is held on its staged file: " + how, rc == 2 and "staged but never committed: b.txt" in err,
              (rc, err[:300]))
    os.makedirs(os.path.join(repo, "apps", "x"))
    with open(os.path.join(repo, "apps", "x", "c.py"), "w") as fh:
        fh.write("c\n")
    git(repo, "add", "apps/x/c.py")
    rc, err = stop(repo, "work-folder", transcript(tmp, "folder", [user("תוסיף"), bash("git add apps/x/")]))
    check("a folder it staged is its own, the file beside it is not",
          rc == 2 and "1 file(s) staged but never committed: apps/x/c.py" in err, (rc, err[:300]))

    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
