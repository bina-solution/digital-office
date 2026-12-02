#!/usr/bin/env python3
"""test_work_left_waits.py — check 6 of the stop hook: a turn that ends on «waiting for X» (DGO-1820).

Run beside work-left.py: `python3 test_work_left_waits.py`. Needs git; makes its own temp repository.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

# its checks quote Hebrew: UTF-8 out, or a Windows console's code page crashes the print (G10)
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


def transcript(tmp, *messages):
    path = os.path.join(tmp, "t-%d.jsonl" % len(os.listdir(tmp)))
    with open(path, "w", encoding="utf-8") as fh:
        for role, content in messages:
            fh.write(json.dumps({"type": role, "message": {"role": role, "content": content}}, ensure_ascii=False) + "\n")
    return path


def stop(repo, path, again, session="s1", env=None):
    e = dict(os.environ, CLAUDE_PROJECT_DIR=repo, CLAUDE_SKIP_STOP_REVIEW="1")
    e.pop("CLAUDE_SKIP_WAIT_CHECK", None)
    e.update(env or {})
    payload = {"stop_hook_active": again, "session_id": session, "transcript_path": path, "cwd": repo}
    r = subprocess.run([sys.executable, HOOK], input=json.dumps(payload).encode("utf-8"), env=e, cwd=repo,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stderr.decode("utf-8", "replace")


def main():
    # the sentence a turn ends on
    check("an English wait is found", "waits on batch 39" in wl.waiting("Landed. The APK waits on batch 39 and the take."))
    check("a Hebrew wait is found", "מחכה ל" in wl.waiting("הכול נדחף. הלקיחה מחכה לגרסה הבאה."))
    check("«nothing unblocked» is found", bool(wl.waiting("Nothing unblocked is left in my lane.")))
    check("«is blocked on» is found", bool(wl.waiting("What is left is blocked on the owner.")))
    check("a finished turn says nothing", wl.waiting("Landed 85bfb3970, pushed, the gate is green.") == "")
    check("a fixed block is not a wait", wl.waiting("Fixed: the port was blocked by the firewall; now open.") == "")
    check("a blocked-IP list is not a wait", wl.waiting("The blocked-IP list is served; חסום נשאר רק כמילה במסך.") == "")
    long = "The healthcheck now waits for postgres. " + "Landed, tested and pushed; every gate is green. " * 8
    check("a wait mentioned early in a report that closes on work done is not one", wl.waiting(long) == "", wl.waiting(long))
    check("a wait inside a longer word is not one", wl.waiting("The unblockedness of awaiters.") == "")
    got = wl.waiting("First it was waiting for A. Then done. Now waiting for B to report.")
    check("the LAST waiting sentence is the one shown", "B" in got and "A." not in got, got)

    # words ABOUT a wait are not a wait: a quoted phrase is left out, and only a quoted phrase
    for name, said in (
            ("guillemets", "הכלל אומר ש«מחכה ל-X» אינו מצב סיום. הכול נדחף."),
            ("double quotes", 'The hook refuses "waiting for X" as an end state. Landed 8dfa78516.'),
            ("curly quotes", "The hook refuses “waiting for X” as an end state. Landed 8dfa78516."),
            ("backticks", "The pattern `waits on` is matched in the last 300 characters. Landed.")):
        check("a wait quoted in %s is not one" % name, wl.waiting(said) == "", wl.waiting(said))
    got = wl.waiting("The rule «מחכה ל-X» is live and the take waits on the Dell.")
    check("a real wait beside a quoted one, in one sentence, is found without the quote",
          got == "The rule «…» is live and the take waits on the Dell.", got)
    got = wl.waiting("Pushed. Now waiting for `dgo run` on the Dell.")
    check("the sentence shown names the quoted thing as «…»", got == "Now waiting for «…» on the Dell.", got)
    got = wl.waiting('הדו"ח נשלח, הלקיחה מחכה ל-HP" נכתב.')
    check("an acronym's mark does not OPEN a quote", "מחכה ל" in got, got)
    got = wl.waiting('נכתב "הלקיחה מחכה ל-HP ע"י הסוכן.')
    check("an acronym's mark does not CLOSE a quote", "מחכה ל" in got, got)
    got = wl.waiting('הכלל ש"נגמר." הלקיחה מחכה ל"./dgo run" בדל.')
    check("a mark after a prefix letter and a mark before a space pair with nothing", "מחכה ל" in got, got)
    got = wl.waiting('It printed "" and is waiting for "./dgo run" to end.')
    check("an empty pair of marks opens nothing", "is waiting for «…» to end" in got, got)
    got = wl.waiting("He wrote «done. The proof is waiting for the runner.")
    check("a quote that never closes hides nothing", "waiting for the runner" in got, got)
    got = wl.waiting("He wrote «done. The proof is waiting for the runner, per «the log».")
    check("a mark that never closes does not borrow a later quote's end", "waiting for the runner" in got, got)
    for said in ("The `foo job is waiting for the runner and `bar` is done.",
                 "The `foo job is waiting for the runner and `./bar` is done.",
                 "It`s late. The take is waiting for `dgo run` on the Dell.",
                 "It`s late. The take is waiting for `./dgo run` on the Dell.",
                 "```code``` is waiting for `x`.", "```code``` is waiting for `./x`.",
                 "Printed `` and is waiting for `x`.",
                 'He said "ok. The proof is waiting for the Dell ".',
                 "He wrote “done. The proof is waiting for the runner, per “the log”."):
        got = wl.waiting(said)
        check("a stray mark hides nothing: %s" % said[:30], "waiting for" in got, got)
    for a, b in ("“”", "``", '""'):
        got = wl.waiting("He wrote " + a + "x " * 160 + "the proof is waiting for the runner" + b + " and stopped.")
        check("a quote in %s%s longer than 300 characters is not one (its wait is found)" % (a, b), got != "", got)
    for a, b in ("«»", "“”", "``", '""'):
        got = wl.waiting("The line was %sone\nThe proof is waiting for the runner.\ntwo%s said the log." % (a, b))
        check("a quote in %s%s does not reach over a line's end" % (a, b), "waiting for the runner" in got, got)
    got = wl.waiting("He wrote «" + "x " * 160 + "the proof is waiting for the runner» and stopped.")
    check("a quote longer than 300 characters is not one (its wait is found)", got != "", got)
    cut = ("Landed and pushed. " * 12 + "The rule reads «" + "מחכה ל-X אינו מצב סיום, " * 11
           + "כך» and it is live: landed, pushed, and measured on the public server.")
    check("a quote that starts before the last 300 characters is left out whole",
          "«" not in cut[-wl.WAIT_TAIL:] and wl.waiting(cut) == "", wl.waiting(cut))
    far = "The healthcheck now waits for postgres. " + "Landed `scripts/refactor/gate-number-one.py`, pushed. " * 6
    check("quotes do not widen the 300 characters read",
          len(far) - far.index("waits") > wl.WAIT_TAIL and wl.waiting(far) == "", wl.waiting(far))

    with tempfile.TemporaryDirectory() as tmp:
        t = transcript(tmp, ("assistant", [{"type": "text", "text": "old words"}]),
                       ("user", "a user line that says waiting for you"),
                       ("assistant", [{"type": "tool_use", "name": "Bash", "input": {}}]),
                       ("assistant", [{"type": "text", "text": "the last words"}, {"type": "text", "text": "of the turn"}]))
        check("the last assistant text is read", wl.last_words({"transcript_path": t}) == "the last words of the turn")
        check("a string content is read", wl.last_words({"transcript_path": transcript(tmp, ("assistant", "plain"))}) == "plain")
        check("a missing transcript says nothing", wl.last_words({"transcript_path": os.path.join(tmp, "none")}) == "")
        check("no transcript_path says nothing", wl.last_words({}) == "")
        t = transcript(tmp, ("assistant", [{"type": "text", "text": "an older turn, waiting for X"}]),
                       ("user", "go on"), ("assistant", [{"type": "tool_use", "name": "Bash", "input": {}}]),
                       ("user", [{"type": "tool_result", "content": "ok"}]))
        check("a turn that closes with no text borrows no older words", wl.last_words({"transcript_path": t}) == "")
        t = transcript(tmp, ("assistant", [{"type": "text", "text": "Waiting for the build."},
                                          {"type": "tool_use", "name": "Bash", "input": {}}]),
                       ("user", [{"type": "tool_result", "content": "built"}]),
                       ("assistant", [{"type": "text", "text": "Built and pushed."}]))
        check("words written before a tool call are not closing words", wl.last_words({"transcript_path": t}) == "Built and pushed.")

        root = os.path.join(tmp, "root")
        os.makedirs(os.path.join(root, wl.AGENTS))
        check("a first stop may show the wait and starts the count", wl.wait_block(root, "a", False) is True)
        seq = [wl.wait_block(root, "a", True) for _ in range(3)]
        check("asked again: refused %d times, then let through" % wl.WAIT_BLOCKS, seq == [True, True, False], seq)
        check("the next turn's first stop starts again", wl.wait_block(root, "a", False) and wl.wait_block(root, "a", True))
        check("another session has its own count", wl.wait_block(root, "b", True) is True)
        check("no session id refuses nothing", wl.wait_block(root, "", True) is False)
        ro = os.path.join(tmp, "ro")
        os.makedirs(ro)                                    # a FILE where the state folder goes: the count cannot be kept
        open(os.path.join(ro, "context"), "w").close()
        check("a count that cannot be kept refuses nothing", wl.wait_block(ro, "a", True) is False)

        repo = os.path.join(tmp, "repo")
        os.makedirs(os.path.join(repo, wl.AGENTS))
        for cmd in (["git", "init", "-q"], ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                             "--allow-empty", "-m", "x"]):
            subprocess.run(cmd, cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        waits = transcript(tmp, ("assistant", [{"type": "text", "text": "Pushed. The emulator waits on the Dell's take."}]))
        done = transcript(tmp, ("assistant", [{"type": "text", "text": "Pushed 85bfb3970; the gate is green."}]))
        rc, err = stop(repo, waits, False)
        check("a first stop that ends on a wait is refused and quotes it", rc == 2 and "waits on the Dell" in err, (rc, err[:120]))
        codes = [stop(repo, waits, True)[0] for _ in range(3)]
        check("asked again with the same wait: refused twice, then through", codes == [2, 2, 0], codes)
        stop(repo, waits, False, session="r")
        reworded = [transcript(tmp, ("assistant", [{"type": "text", "text": "Still waiting for job %d of 10." % i}]))
                    for i in range(4)]
        codes = [stop(repo, t, True, session="r")[0] for t in reworded]
        check("an agent that rewords every time is not held for ever", codes == [2, 2, 0, 0], codes)
        check("a turn that ends on work done stops at once", stop(repo, done, True)[0] == 0)
        check("a first stop with nothing left and no wait goes through", stop(repo, done, False, session="s2")[0] == 0)
        check("CLAUDE_SKIP_WAIT_CHECK=1 turns it off", stop(repo, waits, False, session="s3",
                                                             env={"CLAUDE_SKIP_WAIT_CHECK": "1"})[0] == 0)
        rc, _ = stop(repo, os.path.join(tmp, "missing.jsonl"), False, session="s4")
        check("an unreadable transcript never holds a session", rc == 0, rc)

    print("%d failed" % len(FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
