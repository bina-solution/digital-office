#!/usr/bin/env python3
"""test_at_work — the warm pool's sessions are never «at work», so a recreate neither waits for them nor resumes them
(DGO-3349).

The 18:46Z recreate on the Dell, 2026-12-14: before-recreate listed the pool's primed local_834f85cc as at work (a
primed session waits idle in the reaper's keep list, which at-work.py counts as at work, idle or not), after-recreate
sent it «Nothing was cut…», and the pool gave it back as somebody's: a stray «Ready». at-work.py now knows the pool's
sessions by what was typed into them — only its brief — and, where nothing can be read, by the pool's record
(hooks/pool.sh, BINA_AT_WORK_SKIP). Somebody's words in one make it theirs again, whatever the record says.
    python3 apps/bina-claude/test_at_work.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
AT_WORK = HERE / "at-work.py"
HOOKS = HERE / "hooks"
REPO = HERE.parent.parent

NOTE = {"type": "text", "text": "<system-reminder>\nThe user started this session without choosing a project folder.\n</system-reminder>\n\n"}
# the brief as the app keeps it (measured, local_24885bbc 2026-12-14 19:5xZ): the app's note first, the paste wrapped
BRIEF = {"type": "text", "text": "\n\n<pasted_content id=\"e0c4\">\n‎A session the office opened in advance (DGO-3349): the "
                                 "next message is its request. Answer this one with one word only: ready (5b98eec5)\n</pasted_content id=\"e0c4\">\n"}


def tick(pid):
    with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
        return int(fh.read().rsplit(")", 1)[1].split()[19])


def desk(home, sessions, keep):
    """A desktop's home: live files of real (sleeping) processes, their transcripts, the reaper's keep list."""
    kids, now = [], int(time.time() * 1000)
    proj = Path(home) / ".claude" / "projects" / "-config-scratch"
    proj.mkdir(parents=True, exist_ok=True)
    (Path(home) / ".claude" / "sessions").mkdir(parents=True, exist_ok=True)
    for sid, status, said in sessions:
        p = subprocess.Popen(["sleep", "120"])
        kids.append(p)
        (Path(home) / ".claude" / "sessions" / f"{p.pid}.json").write_text(json.dumps(
            {"hostSessionId": sid, "status": status, "startedAt": now, "pid": p.pid, "procStart": tick(p.pid),
             "sessionId": f"cli-{sid}"}))
        if said is not None:
            (proj / f"cli-{sid}.jsonl").write_text("".join(json.dumps(
                {"type": "user", "isMeta": True, "message": {"role": "user", "content": c["content"]}}
                if isinstance(c, dict) and c.get("isMeta") else {"type": "user", "message": {"role": "user", "content": c}}) + "\n"
                for c in said))
    (Path(home) / ".claude" / "bina-keep").write_text("".join(f"{k}\n" for k in keep))
    return kids


class AtWork(unittest.TestCase):
    """at-work.py as the hooks run it: its own process, the desktop's home, the live files of running processes."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.kids = desk(self.home, [
            ("local_pool", "idle", None),                     # primed, no transcript to read: the record decides
            ("local_shabbat", "idle", None),                  # the Shabbat manager's clock: kept
            ("local_busy", "busy", None), ("local_idle", "idle", None),
            ("local_priming", "busy", [[NOTE, BRIEF]]),       # its brief's turn runs, the record does not name it yet
            ("local_taken", "busy", [[NOTE, BRIEF], [{"type": "tool_result", "content": "x"}], "fix the invoice"]),
            ("local_typed", "busy", [[NOTE, BRIEF], "my own question"]),   # written in from the sidebar: still «primed»
            ("local_image", "busy", [[NOTE, BRIEF], [{"type": "image", "source": {"type": "base64", "data": ""}}]]),
            ("local_messaged", "busy", [[NOTE, BRIEF], {"isMeta": True, "content": "Another Claude session sent a message:\n"
                                                        "<cross-session-message from=\"local_x\">do this</cross-session-message>"}]),
            # primed, its «ready» cut mid-stream: the app's own nudge after the brief — still the pool's, nobody typed it
            ("local_nudged", "busy", [[NOTE, BRIEF], {"isMeta": True, "content": "Your response above was cut off mid-stream. Resume directly."}]),
        ], keep=["local_pool", "local_shabbat", "local_typed"])

    def tearDown(self):
        for p in self.kids:
            p.kill()
            p.wait()

    def run_at_work(self, verb, skip=None):
        env = {**os.environ, "CLAUDE_DESKTOP_HOME": self.home}
        env.pop("BINA_AT_WORK_SKIP", None)
        if skip is not None:
            env["BINA_AT_WORK_SKIP"] = skip
        return subprocess.run([sys.executable, str(AT_WORK), verb], env=env, capture_output=True, text=True,
                              timeout=60).stdout.split()

    def test_a_kept_idle_session_is_at_work_as_before(self):
        ids = self.run_at_work("ids")
        self.assertIn("local_shabbat", ids, "the Shabbat manager's clock: kept, idle, at work")
        self.assertIn("local_busy", ids)
        self.assertNotIn("local_idle", ids)

    def test_the_pools_session_is_never_at_work(self):
        self.assertEqual(self.run_at_work("ids", "local_pool local_spent local_typed"),
                         ["local_busy", "local_image", "local_messaged", "local_shabbat", "local_taken", "local_typed"],
                         "only the pool's are left out: the Shabbat manager's stays, and so does everyone's at work")
        self.assertEqual(self.run_at_work("count", "local_pool"), ["6"], "so `busy` sees no pool session either")

    def test_a_session_still_being_primed_is_the_pools_by_its_own_brief(self):
        # cut mid-prime, before the pool's record names it: its brief is its mark (a taken one has a request since)
        ids = self.run_at_work("ids")
        self.assertNotIn("local_priming", ids, "only the pool's brief typed in: never at work, never resumed")
        self.assertNotIn("local_nudged", ids, "the app's own nudge after the brief is nobody's words (the third reader)")
        self.assertIn("local_taken", ids, "a request since: its caller's, at work")

    def test_somebodys_words_overrule_the_pools_record(self):
        # the second reader: the record lags — a primed session somebody types into stays «primed» until that turn ends
        ids = self.run_at_work("ids", "local_typed local_image local_messaged")
        self.assertIn("local_typed", ids, "somebody's words in it: at work, protected, resumed")
        self.assertIn("local_image", ids, "an image somebody put there: theirs too")
        # the second reader, round 2: another session's message comes as an isMeta record — somebody's
        self.assertIn("local_messaged", ids, "a message another session sent it: at work")


# the office's Stop hook (scripts/claude-hooks/work-left.py) blocks the first stop of every turn, a brief's too: the app
# writes its feedback as an isMeta user record (measured, the primed local_5543de2c, 2026-12-15 07:18:11Z)
HOOKED = {"isMeta": True, "content": "Stop hook feedback:\n[command hook]: Work left to do - do not end here.\n\n"
                                     "4 commit(s) on dell-dgo are not yet delivered"}


def queued(home, sid, origin, prompt, meta=None):
    """What came in while a turn ran, as the app keeps it: a `queued_command` attachment, no user record (measured, the
    steer of 2026-12-15 07:17:08Z: origin {kind: human}, commandMode prompt; another session's: isMeta, origin peer)."""
    a = {"type": "queued_command", "prompt": prompt, "commandMode": origin, "origin": {"kind": origin}}
    if origin == "human":
        a.update(commandMode="prompt", humanTurn=True)
    if meta:
        a.update(isMeta=True, commandMode="prompt")
    with open(Path(home) / ".claude" / "projects" / "-config-scratch" / f"cli-{sid}.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"type": "attachment", "attachment": a}) + "\n")


class StopHook(unittest.TestCase):
    """The 08:50Z recreate on the Dell, 2026-12-15: before-recreate listed the primed local_5543de2c as at work — idle,
    in the keep list, its brief answered «ready», then the hook's feedback — and after-recreate tried to resume it."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.kids = desk(self.home, [
            ("local_primed", "idle", [[NOTE, BRIEF], HOOKED]),                       # the measured case
            ("local_asked", "busy", [[NOTE, BRIEF], HOOKED, "fix the invoice"]),   # a request since: theirs
            # the hook sent the brief's turn back once — somebody wrote in meanwhile (the reader): no user record
            ("local_steered", "busy", [[NOTE, BRIEF], HOOKED]),
            ("local_peered", "busy", [[NOTE, BRIEF], HOOKED]),
            ("local_notified", "idle", [[NOTE, BRIEF], HOOKED]),                     # the app's own notice only
            ("local_noticed", "idle", [[NOTE, BRIEF], HOOKED]),                      # ... and one come while idle
        ], keep=["local_primed", "local_asked", "local_notified", "local_noticed"])
        # a job's notice with no turn running: a user record, its origin on the record (measured, 312 on the Dell)
        with open(Path(self.home) / ".claude" / "projects" / "-config-scratch" / "cli-local_noticed.jsonl", "a",
                  encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "origin": {"kind": "task-notification", "producer": "session-task"},
                                 "message": {"role": "user", "content": "<task-notification>\n<task-id>b1</task-id>\n"
                                                                        "<status>completed</status>\n</task-notification>"}}) + "\n")
        queued(self.home, "local_steered", "human", "and answer in Hebrew")
        queued(self.home, "local_peered", "peer", "<cross-session-message from=\"local_x\">do this</cross-session-message>",
               meta=True)
        queued(self.home, "local_notified", "task-notification", "<task-notification>done</task-notification>")

    def tearDown(self):
        for p in self.kids:
            p.kill()
            p.wait()
        shutil.rmtree(self.home, ignore_errors=True)

    def run_at_work(self, verb):
        env = {**os.environ, "CLAUDE_DESKTOP_HOME": self.home}
        env.pop("BINA_AT_WORK_SKIP", None)
        return subprocess.run([sys.executable, str(AT_WORK), verb], env=env, capture_output=True, text=True,
                              timeout=60).stdout.split()

    def test_the_hooks_feedback_after_the_brief_is_nobodys_words(self):
        ids = self.run_at_work("ids")
        self.assertNotIn("local_primed", ids, "the primed one is the pool's: the hook typed nothing of anybody's")
        self.assertIn("local_asked", ids, "a request after the hook's feedback: theirs, at work")
        self.assertNotIn("local_notified", ids, "a background job's notice is the app's own: still the pool's")
        self.assertNotIn("local_noticed", ids, "so is one that came while no turn ran, as a user record")

    def test_what_came_in_while_the_turn_ran_is_somebodys(self):
        self.assertEqual(self.run_at_work("ids"), ["local_asked", "local_peered", "local_steered"],
                         "a steer and another session's message, kept as queued attachments, make it theirs")
        self.assertEqual(self.run_at_work("count"), ["3"], "so `busy` holds the recreate back for them, never for the pool's")


FAKE_DOCKER = r'''#!/usr/bin/env python3
# a fake `docker` for the hooks: the office's desktop and door; at-work.py run on a desktop home here, with the
# environment the hook passed (-e); the pool's record read by the hook's own node script
import json, os, subprocess, sys
a = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps(a) + "\n")
if a[:1] == ["ps"]:
    tag = "label=com.docker.compose.service="
    svc = next((x[len(tag):] for x in a if x.startswith(tag)), "")
    print({"bina-claude-desktop": "desk1", "bina-claude": "door1"}.get(svc, ""))
    sys.exit(0)
if a[:1] == ["exec"]:
    i, env = 1, {}
    while a[i].startswith("-"):
        if a[i] == "-e":
            k, _, v = a[i + 1].partition("=")
            env[k] = v
        i += 2 if a[i] in ("-u", "-e") else 1
    ctr, cmd = a[i], a[i + 1:]
    if ctr not in ("desk1", "door1"):                   # a name the hooks did not find: no such container
        print(f"Error response from daemon: No such container: {ctr}", file=sys.stderr)
        sys.exit(1)
    if cmd[:2] == ["sh", "-c"] and "tar -cf" in cmd[2]:  # before-recreate's backup
        print("kept /config/.dgo-recreate/backup-T.tar")
        sys.exit(0)
    if cmd[:2] == ["sh", "-c"] and ".dgo-recreate/at-work" in cmd[2] and "cat >" in cmd[2]:   # whom to resume
        open(os.environ["FAKE_AT_WORK_OUT"], "w").write(sys.stdin.read())
        sys.exit(0)
    if cmd[:2] == ["python3", "-"] and ctr == "desk1":   # at-work.py on its stdin, in the desktop
        sys.exit(subprocess.run([sys.executable, "-"] + cmd[2:], stdin=sys.stdin,
                                env={**os.environ, **env, "CLAUDE_DESKTOP_HOME": os.environ["FAKE_DESK_HOME"]}).returncode)
    if cmd[:2] == ["node", "-e"] and ctr == "door1":    # the pool's record, read in the door
        if not os.environ.get("FAKE_NODE"):
            j = json.load(open(os.path.join(os.environ["FAKE_STATE"], "pool.json")))
            print(" ".join([p["id"] for p in j.get("primed", [])] + j.get("spent", [])))
            sys.exit(0)
        sys.exit(subprocess.run(["node", "-e", cmd[2]], env={**os.environ, "BINA_CLAUDE_STATE": os.environ["FAKE_STATE"]}).returncode)
    sys.exit(0)
sys.exit(0)
'''


class Hooks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "docker").write_text(FAKE_DOCKER)
        (self.bin / "docker").chmod(0o755)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.primed = "local_aaaa1111-0000-4000-8000-000000000001"
        (self.state / "pool.json").write_text(json.dumps({
            "primed": [{"id": self.primed, "at": 1}],
            "spent": ["local_bbbb2222-0000-4000-8000-000000000002"],
            "taken": {"local_cccc3333-0000-4000-8000-000000000003": {"title": "a request", "at": 2}}}))
        self.home = self.tmp / "desk"
        self.kids = []
        self.env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "FAKE_LOG": str(self.tmp / "docker.log"),
                    "FAKE_AT_WORK_OUT": str(self.tmp / "at-work"),
                    "FAKE_STATE": str(self.state), "FAKE_DESK_HOME": str(self.home), "COMPOSE_PROJECT_NAME": "testproj",
                    "HOME": str(self.tmp), **({"FAKE_NODE": "1"} if shutil.which("node") else {})}
        self.env.pop("DGO_INSTANCE_ID", None)

    def tearDown(self):
        for p in self.kids:
            p.kill()
            p.wait()

    def test_pool_sh_names_the_pools_own_sessions_from_its_record(self):
        if not shutil.which("node"):
            self.skipTest("NOT RUN: no node here to run the door's side of hooks/pool.sh")
        run = lambda: subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib.sh"; . "{HOOKS}/pool.sh"; '
                                     'pool_sessions "$(pool_door bina-claude portable)"'],
                                     env=self.env, capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertEqual(run(), f"{self.primed} local_bbbb2222-0000-4000-8000-000000000002",
                         "the primed and the spent — never a taken one, which is its caller's")
        (self.state / "pool.json").write_text("{ not json")
        self.assertEqual(run(), "", "a record it cannot read leaves nothing out, as before")

    def busy(self):
        return subprocess.run(["bash", str(HOOKS / "busy")], env=self.env, capture_output=True, text=True, timeout=120)

    def test_busy_reads_a_copy_that_holds_only_the_pools_session_as_idle(self):
        # the real hook, the real lib.sh, pool.sh and at-work.py: only the engine is faked. The pool's primed session,
        # kept and idle, with no transcript to read — the record decides
        self.kids = desk(self.home, [(self.primed, "idle", None)], keep=[self.primed])
        r = self.busy()
        self.assertEqual(r.returncode, 1, f"idle: a recreate may come — {r.stdout} {r.stderr}")

    def test_before_recreate_never_lists_the_pools_session_for_resuming(self):
        # where the 18:46Z list was made: the pool's primed session (kept, idle) and one at work
        at = "local_dddd4444-0000-4000-8000-000000000004"
        self.kids = desk(self.home, [(self.primed, "idle", None), (at, "busy", None)], keep=[self.primed])
        r = subprocess.run(["bash", str(HOOKS / "before-recreate")], env=self.env, capture_output=True, text=True, timeout=120)
        listed = (self.tmp / "at-work").read_text().split() if (self.tmp / "at-work").exists() else None
        self.assertEqual(listed, [at], f"whom after-recreate resumes: the one at work only — {r.stdout} {r.stderr}")
        self.assertIn("1 session(s) at work", r.stdout)

    def test_busy_still_waits_for_a_session_at_work(self):
        self.kids = desk(self.home, [(self.primed, "idle", None), ("local_dddd4444-0000-4000-8000-000000000004", "busy", None)],
                         keep=[self.primed])
        r = self.busy()
        self.assertEqual([r.returncode, r.stdout.strip()], [0, "1 Claude session(s) at work in bina-claude"], r.stderr)


if __name__ == "__main__":
    unittest.main()
