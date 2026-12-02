#!/usr/bin/env python3
"""test_work_left_notes.py — check 7 of the stop hook: what reached the session and it never took in (DGO-1848).

A coordinator's block at the top of the session's lane notes that its transcript never held, and an item it moved to
started with no report after it. Run beside work-left.py: `python3 test_work_left_notes.py`. Needs git; makes its
own temp repository.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "work-left.py")
FAILED = []
NOTES = "ci-artifacts/king-2026-11-12/lanes/exf-carry.md"
OLD = "> **★★★★★ FROM THE COORDINATOR, 12:00Z — THE OLD ONE, already read.**\n> its body\n"
NEW = "> **★★★★★ FROM THE COORDINATOR, 16:40Z — STOP THE CARRY, the line moved.**\n> merge 45 first\n"


def check(name, ok, got=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "   got %r" % (got,)))
    if not ok:
        FAILED.append(name)


def tool(name, **inp):
    return {"type": "tool_use", "id": "t", "name": name, "input": inp}


def transcript(tmp, *rows):
    """rows: ("assistant", [content…]) or ("user", "text" | [content…])."""
    path = os.path.join(tmp, "t-%d.jsonl" % len(os.listdir(tmp)))
    with open(path, "w", encoding="utf-8") as fh:
        for role, content in rows:
            fh.write(json.dumps({"type": role, "message": {"role": role, "content": content}}, ensure_ascii=False) + "\n")
    return path


def result(text):
    return ("user", [{"type": "tool_result", "tool_use_id": "t", "content": text}])


def stop(repo, path, again=False, session="s1", env=None):
    e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1", CLAUDE_SKIP_WAIT_CHECK="1")
    e.pop("CLAUDE_SKIP_NOTES_CHECK", None)
    e.update(env or {})
    payload = {"stop_hook_active": again, "session_id": session, "transcript_path": path, "cwd": repo}
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload).encode("utf-8"), env=e, cwd=repo,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def write_notes(repo, text):
    p = os.path.join(repo, NOTES)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)


def main():
    with tempfile.TemporaryDirectory() as repo, tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.email=x@x", "-c", "user.name=x", "commit", "-q",
                        "--allow-empty", "-m", "init"], check=True)
        os.makedirs(os.path.join(repo, "context", "private", "agents"))   # the hook's hand-offs and state (DGO-2683)
        notes_abs = os.path.join(repo, NOTES)
        lane_wrote = ("assistant", [tool("Edit", file_path=notes_abs, old_string="a", new_string="b")])

        # (a) the coordinator's block
        write_notes(repo, "# EXF carry\n\n" + NEW + "\n" + OLD + "\n## 12:40Z — mine\n")
        t = transcript(tmp, lane_wrote, result("94\t" + OLD))
        rc, err = stop(repo, t)
        check("a block newer than what the lane read blocks the stop", rc == 2 and "STOP THE CARRY" in err, (rc, err))
        check("…and names the notes file and the block's body", NOTES in err and "merge 45 first" in err, err)
        rc, err = stop(repo, t, again=True)
        check("…once: the next stop of the same session goes through", rc == 0, (rc, err))
        rc, err = stop(repo, t, session="s2")
        check("…per session: another lane's session is told its own", rc == 2, (rc, err))

        t = transcript(tmp, lane_wrote, result("3\t" + NEW + "\n9\t" + OLD))
        check("a block the lane has read says nothing", stop(repo, t, session="s3")[0] == 0)

        t = transcript(tmp, ("assistant", [tool("Edit", file_path=notes_abs, old_string="x", new_string=NEW)]))
        check("the coordinator's own session, which wrote the block, is not told it", stop(repo, t, session="s4")[0] == 0)

        t = transcript(tmp, ("assistant", [tool("Bash", command="echo '- 16:41Z done' >> %s" % NOTES)]))
        rc, err = stop(repo, t, session="s5")
        check("a lane that appends to its notes by >> is known by them", rc == 2 and "STOP THE CARRY" in err, (rc, err))

        t = transcript(tmp, ("assistant", [tool("Read", file_path=notes_abs)]))
        check("a session that only READ a lane's notes is not that lane", stop(repo, t, session="s6")[0] == 0)

        t = transcript(tmp, ("assistant", [tool("Edit", file_path=os.path.join(repo, "README.md"), old_string="a",
                                                new_string="b")]))
        check("a session with no lane notes says nothing", stop(repo, t, session="s7")[0] == 0)

        write_notes(repo, "# no block at all\n- 12:00Z mine\n")
        check("notes with no block say nothing", stop(repo, transcript(tmp, lane_wrote), session="s8")[0] == 0)

        # (b) an item started with no report
        write_notes(repo, "# EXF carry\n")
        start = ("assistant", [tool("Bash", command="./dgo project-pln tasks start DGO-1850")])
        rc, err = stop(repo, transcript(tmp, start), session="s9")
        check("an item started with no report blocks the stop", rc == 2 and "DGO-1850" in err, (rc, err))
        check("…once per session", stop(repo, transcript(tmp, start), session="s9", again=True)[0] == 0)
        for i, later in enumerate(("./dgo project-pln tasks comment DGO-1850 --comment @/tmp/c.txt",
                                   "./dgo project-pln tasks done DGO-1850 --comment ok",
                                   "lockf -t 1800 /tmp/dgo-plane.lock ./dgo project-pln tasks batch @/tmp/b.json")):
            t = transcript(tmp, start, ("assistant", [tool("Bash", command=later)]))
            check("an item reported after its start says nothing (%s)" % later.split()[-3 if i < 2 else -2],
                  stop(repo, t, session="r%d" % i)[0] == 0)
        t = transcript(tmp, ("assistant", [tool("Bash", command="./dgo project-pln tasks comment DGO-1850 --comment x")]),
                       start)
        check("a report BEFORE the start is not a report of it", stop(repo, t, session="s10")[0] == 2)
        quoted = ("assistant", [tool("Bash", command='python3 - <<EOF\nx = {"command":"./dgo project-pln tasks start '
                                                     'DGO-1851"}\nEOF')])
        check("the words of a start inside a string are not a start", stop(repo, transcript(tmp, quoted), session="s14")[0] == 0)
        lockf = ("assistant", [tool("Bash", command="cd /r && lockf -t 1800 /tmp/l /r/dgo project-pln tasks start DGO-1852")])
        check("a start through lockf and a full path is a start", stop(repo, transcript(tmp, lockf), session="s15")[0] == 2)

        # the reader's cases (second reader, 2026-11-12)
        write_notes(repo, "# EXF carry\n\n## HAND-OVER\n- state\n\n" + NEW + "\n" + OLD)
        pad = ("user", "x" * 1000)
        t = transcript(tmp, lane_wrote, result("94\t" + NEW), *([pad] * 4500), lane_wrote)
        check("a block read long ago (past the transcript tail check 7 parses) is read",
              stop(repo, t, session="r10")[0] == 0)
        t = transcript(tmp, lane_wrote, result("94\t" + OLD))
        rc, err = stop(repo, t, session="r11")
        check("hand-over sections above the blocks: the top-most BLOCK is the newest", rc == 2 and "STOP THE CARRY" in err,
              (rc, err))
        other = os.path.join(repo, "ci-artifacts/king-2026-11-12/lanes/release.md")
        os.makedirs(os.path.dirname(other), exist_ok=True)
        with open(other, "w", encoding="utf-8") as fh:
            fh.write("> **★★★★★ FROM THE COORDINATOR, 16:50Z — RELEASE: a block for release.**\n")
        t = transcript(tmp, lane_wrote, lane_wrote, result("94\t" + NEW),
                       ("assistant", [tool("Edit", file_path=other, old_string="a", new_string="- a line for release")]))
        check("a lane that writes one line into another lane's notes is still its own lane",
              stop(repo, t, session="r12")[0] == 0)
        t = transcript(tmp, ("assistant", [tool("Edit", file_path=other, old_string="a",
                                                new_string="> **★★★★★ FROM THE COORDINATOR, 16:55Z — to release**")]),
                       lane_wrote)
        check("a coordinator (it writes blocks) is not refused for another coordinator's block",
              stop(repo, t, session="r13")[0] == 0)
        for i, form in enumerate(("> **FROM THE COORDINATOR, 17:01Z — no stars**",
                                  "> **★★★★★★ 17:02Z — FROM THE COORDINATOR — time first**",
                                  "# ★★★★ FROM THE COORDINATOR, 17:03Z — a heading")):
            write_notes(repo, "# EXF carry\n" + form + "\n> body %d\n\n" % i + OLD)
            rc, err = stop(repo, transcript(tmp, lane_wrote, result("9\t" + OLD)), session="f%d" % i)
            check("the header form %r is a block" % form[:24], rc == 2 and ("body %d" % i) in err, (rc, err))

        write_notes(repo, "# EXF carry\n")
        start18 = ("assistant", [tool("Bash", command="./dgo project-pln tasks start DGO-18")])
        t = transcript(tmp, start18, ("assistant", [tool("Bash", command="./dgo project-pln tasks comment DGO-1850 --comment x")]))
        check("a report of DGO-1850 is not a report of DGO-18", stop(repo, t, session="r14")[0] == 2)
        t = transcript(tmp, start18, ("assistant", [tool("Bash", command="./dgo project-pln tasks comment DGO-9 --comment 'for batch 43'")]))
        check("the word «batch» in another item's comment is not a report", stop(repo, t, session="r15")[0] == 2)
        t = transcript(tmp, ("assistant", [tool("Bash", command='./dgo project-pln tasks start DGO-19 --comment "taking it"')]))
        check("a start that carries its own comment is reported", stop(repo, t, session="r16")[0] == 0)
        t = transcript(tmp, ("assistant", [tool("Bash", command="./dgo project-pln tasks comment DGO-20 --comment x; "
                                                                "./dgo project-pln tasks start DGO-20")]))
        check("a report in the same command is a report", stop(repo, t, session="r17")[0] == 0)
        t = transcript(tmp, start18, ("assistant", [tool("Bash", command="./dgo project-pln tasks --as local done DGO-18")]))
        check("`tasks --as X done` is a report", stop(repo, t, session="r18")[0] == 0)
        os.makedirs(os.path.join(repo, "context", "private", "agents", "work-left"), exist_ok=True)
        with open(os.path.join(repo, "context", "private", "agents", "work-left", ".work-left.notes.json"), "w") as fh:
            json.dump({"old": {"at": "not-a-number", "keys": ["x"]}}, fh)
        rc, err = stop(repo, transcript(tmp, start18), session="r19")
        check("a corrupt record entry does not switch the check off", rc == 2 and "DGO-18" in err, (rc, err))

        # never wedges
        check("an unreadable transcript refuses nothing", stop(repo, os.path.join(tmp, "missing.jsonl"), session="s11")[0] == 0)
        check("CLAUDE_SKIP_NOTES_CHECK=1 turns it off",
              stop(repo, transcript(tmp, start), session="s12", env={"CLAUDE_SKIP_NOTES_CHECK": "1"})[0] == 0)
        e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1", CLAUDE_SKIP_WAIT_CHECK="1")
        r = subprocess.run([sys.executable, HOOK], input=json.dumps({"stop_hook_active": False,
                                                                     "transcript_path": transcript(tmp, start)}).encode(),
                           env=e, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        check("no session id refuses nothing", r.returncode == 0, r.stderr)
        rec = os.path.join(repo, "context", "private", "agents", "work-left", ".work-left.notes.json")
        os.remove(rec)
        os.makedirs(rec)                                 # a directory where the record goes: it cannot be kept
        check("a record that cannot be kept refuses nothing", stop(repo, transcript(tmp, start), session="s13")[0] == 0)

    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
