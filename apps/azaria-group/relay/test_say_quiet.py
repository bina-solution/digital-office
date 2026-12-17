#!/usr/bin/env python3
"""hooks/say on a quiet clock (Shabbat), dry — no docker, no vault, no Telegram:
    python3 apps/azaria-group/relay/test_say_quiet.py
The hook runs as it is, in a tree of this test's own: the real clock (scripts/shabbat.py) at a moment the test sets,
a desk that holds the records the test gives it, and a poster that only writes down what it was asked to post.

DGO-2981 (bs114, «הקבוצה לא ענתה בשבת»): on Shabbat the guard refused EVERY post, the desk's answers to him too. The
protocol's rule is «nothing reaches his phone unasked»: a reply to a message he wrote inside this Shabbat is asked;
a report, a lane's note, a promise or the done-proof of an older request is not."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK = os.path.join(HERE, "..", "hooks", "say")
CLOCK = os.path.abspath(os.path.join(HERE, "..", "..", "..", "scripts", "shabbat.py"))

SATURDAY = "2026-12-12T10:00"           # Shabbat 2026-12-11 16:18 → 12-12 17:16 (Tel Aviv): quiet
WEDNESDAY = "2026-12-09T10:00"          # no run at all
OWNER, MEMBER = 1001, 2002              # GROUP_OWNER_IDS names him (commands.owns); the desk keeps a member's too
RECORDS = {
    "501": {"at": "2026-12-12T07:30:00.119Z", "sender_id": OWNER, "out": False},   # his, Saturday 09:30 (as stamped)
    "502": {"at": "2026-12-11T14:18:00Z", "sender_id": OWNER, "out": False},       # his, at candle lighting
    "503": {"at": "2026-12-12T08:00:00Z", "sender_id": None, "out": True},         # his own account's
    "400": {"at": "2026-12-11T13:00:00Z", "sender_id": OWNER, "out": False},       # his, Friday 15:00: before
    "601": {"at": "2026-12-12T07:45:00Z", "sender_id": MEMBER, "out": False},      # a member's, inside Shabbat
}


@unittest.skipUnless(shutil.which("bash"), "the say hook is a bash script; the relay's image has no bash (DGO-3271)")
class QuietSay(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        hooks = os.path.join(self.root, "apps", "azaria-group", "hooks")
        os.makedirs(hooks)
        os.makedirs(os.path.join(self.root, "scripts"))
        os.makedirs(os.path.join(self.root, "bin"))
        shutil.copy(HOOK, os.path.join(hooks, "say"))
        self.posted = os.path.join(self.root, "posted")
        self.records = os.path.join(self.root, "records.json")
        with open(self.records, "w", encoding="utf-8") as f:
            json.dump(RECORDS, f)
        def put(path, text):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            os.chmod(path, 0o755)
        # the hook's helpers: what it posts through dcx is written down, never run
        put(os.path.join(self.root, "scripts", "lib.sh"),
            'read_env_value() { :; }\nnpath() { printf "%s" "$1"; }\n'
            'dcx() { case " $* " in *say_group.py*) printf "%s\\n" "$*" >> "${SAY_TEST_POSTED}" ;; esac; }\n')
        # the real clock, at the test's moment, with none of the office's declared windows
        put(os.path.join(self.root, "scripts", "shabbat.py"),
            "import os, subprocess, sys\nsys.exit(subprocess.call([sys.executable, %r, '--date', os.environ['SAY_TEST_NOW']]"
            " + sys.argv[1:]))\n" % CLOCK)
        # the desk: `show N` prints the record it holds, else «no request» and 4 — as desk.py does
        put(os.path.join(hooks, "desk"),
            "#!/usr/bin/env python3\nimport json, os, sys\nrecs = json.load(open(os.environ['SAY_TEST_RECORDS']))\n"
            "if sys.argv[1:2] == ['show'] and sys.argv[2] in recs:\n    print(json.dumps(recs[sys.argv[2]], indent=1))\n"
            "    sys.exit(0)\nprint('desk: no request msg %s' % sys.argv[2:3], file=sys.stderr)\nsys.exit(4)\n")
        put(os.path.join(self.root, "bin", "getent"), "#!/bin/sh\nexit 2\n")      # nothing resolves: every post via dcx

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def say(self, *args, now=SATURDAY):
        env = {k: v for k, v in os.environ.items() if not k.startswith("DGO_SHABBAT_")}
        env.update(PATH=os.path.join(self.root, "bin") + os.pathsep + env.get("PATH", ""),
                   DGO_SHABBAT_EXTRA_FILE=os.devnull, SAY_TEST_NOW=now, SAY_TEST_POSTED=self.posted,
                   SAY_TEST_RECORDS=self.records, GROUP_OWNER_IDS="%d, 3003" % OWNER)
        if os.path.exists(self.posted):
            os.remove(self.posted)
        r = subprocess.run(["bash", os.path.join(self.root, "apps", "azaria-group", "hooks", "say")] + list(args),
                           capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=60)
        sent = ""
        if os.path.exists(self.posted):
            with open(self.posted, encoding="utf-8") as f:
                sent = f.read()
        return r.returncode, sent, r.stderr

    def test_an_unasked_post_is_refused(self):
        code, sent, err = self.say("a report nobody asked for")
        self.assertEqual((code, sent), (5, ""), err)
        self.assertIn("not sent — Shabbat until 2026-12-12T17:16", err)

    def test_a_reply_to_his_message_inside_shabbat_goes_out(self):
        for args in (["--for", "501", "ער, הנה"], ["--for=501", "ער, הנה"], ["--for", "502", "x"], ["--for", "503", "x"]):
            code, sent, err = self.say(*args)
            self.assertEqual(code, 0, (args, err))
            self.assertIn("say_group.py " + " ".join(args), sent, args)

    def test_a_reply_to_an_older_request_a_members_message_or_one_the_desk_does_not_hold_is_refused(self):
        for args in (["--for", "400", "done: the proof"], ["--for", "601", "a member's answer"],
                     ["--for", "777", "a lane's note"], ["--for", "", "x"]):
            code, sent, err = self.say(*args)
            self.assertEqual((code, sent), (5, ""), (args, err))

    def test_a_silent_post_goes_out_and_rings_nothing(self):
        # the owner, 2026-12-11: an hourly summary in Shabbat (DGO-3244) — silent, so his phone never rings
        code, sent, err = self.say("--silent", "the hour's summary")
        self.assertEqual(code, 0, err)
        self.assertIn("say_group.py --silent the hour's summary", sent)
        self.assertIn("silent (no notification)", err)

    def test_on_a_weekday_every_post_goes_as_before(self):
        code, sent, err = self.say("a report", now=WEDNESDAY)
        self.assertEqual(code, 0, err)
        self.assertIn("say_group.py a report", sent)

    def test_the_callers_session_reaches_the_relay_container(self):
        # DGO-3498: when the hook hands the post to the relay's own container (no vault name on this host), the
        # caller's DSH_SESSION_ID travels with it — the message is then kept as that session's
        os.environ["DSH_SESSION_ID"] = "session-test-1"
        try:
            code, sent, err = self.say("ער, הנה", now=WEDNESDAY)
        finally:
            os.environ.pop("DSH_SESSION_ID", None)
        self.assertEqual(code, 0, err)
        self.assertIn("-e DSH_SESSION_ID=session-test-1", sent)


if __name__ == "__main__":
    unittest.main()
