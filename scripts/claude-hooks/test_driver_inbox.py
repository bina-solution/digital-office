"""test_driver_inbox — the driver's inside route (DGO-3982): driver-inbox, driver-inbox-core, driver-inbox-hook.

    python3 -I scripts/claude-hooks/test_driver_inbox.py

Everything runs on a temporary folder (DRIVER_INBOX and HOME point there); nothing of the office is read or written.
What is proved: a session with no inbox is untouched; a message is handed over whole, once, in order; exit 2 comes only
with a message (an unwritable stamp, a core that does not parse and a reader that is gone all end 0); a waiter is alive
only while it and its starter are the recorded processes; and every message has one fate — handed, withdrawn or void."""
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FRONT = os.path.join(HERE, "driver-inbox")
CORE = os.path.join(HERE, "driver-inbox-core")
HOOK = os.path.join(HERE, "driver-inbox-hook")
SID = "sess-1"
PAYLOAD = '{"session_id":"%s","hook_event_name":"Stop","stop_hook_active":false}\n'
PIPE, DEVNULL = subprocess.PIPE, subprocess.DEVNULL


def gone(pid):
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return fh.read().rsplit(") ", 1)[1].split()[0] == "Z"
    except OSError:
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="driver-inbox-")
        self.box = os.path.join(self.tmp, "inbox")
        self.env = dict(os.environ, DRIVER_INBOX=self.box, HOME=self.tmp)
        self.procs, self.pids = [], []
        self.pay = os.path.join(self.tmp, "payload.json")
        with open(self.pay, "w") as fh:
            fh.write(PAYLOAD % SID)

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()
            for s in (p.stdin, p.stdout, p.stderr):
                if s and not s.closed:
                    s.close()
        for pid in self.pids:                       # a waiter this test started through another process
            if not gone(pid):
                os.kill(pid, 9)
        for root, dirs, _files in os.walk(self.tmp):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o700)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, *args, stdin="", timeout=90, front=FRONT):
        p = subprocess.run(["bash", front, *args], input=stdin, capture_output=True, text=True, env=self.env, timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def hook(self, sid=SID, payload=None, hook=HOOK):
        p = subprocess.run(["bash", hook], input=(PAYLOAD % sid) if payload is None else payload, capture_output=True,
                           text=True, env=self.env, timeout=90)
        return p.returncode, p.stdout, p.stderr

    def open(self, sid=SID):
        rc, _out, err = self.call("open", sid)
        self.assertEqual(rc, 0, err)

    def put(self, text, mid, sid=SID, says=None):
        data = text.encode("utf-8")
        p = subprocess.run(["bash", FRONT, "put", sid, mid, str(len(data) if says is None else says), "-"], input=data,
                           capture_output=True, env=self.env, timeout=90)
        return p.returncode, p.stdout.decode(), p.stderr.decode()

    def names(self, sub, sid=SID):
        return sorted(os.listdir(os.path.join(self.box, sid, sub)))

    def status(self, sid=SID):
        rc, out, err = self.call("status", sid)
        self.assertEqual(rc, 0, err)
        return dict(kv.split("=", 1) for kv in out.split())

    def waiter(self, sid=SID, payload=None):
        if payload is None:
            p = subprocess.Popen(["bash", FRONT, "rewake", sid], stdin=DEVNULL, stdout=PIPE, stderr=PIPE, env=self.env, text=True)
        else:                                       # as Claude Code starts it: the session named by the payload
            p = subprocess.Popen(["bash", FRONT, "rewake"], stdin=PIPE, stdout=PIPE, stderr=PIPE, env=self.env, text=True)
            p.stdin.write(payload)
            p.stdin.close()
            p.stdin = None                          # closed here: communicate() has nothing left to send
        self.procs.append(p)
        return p

    def waiter_file(self, sid=SID):
        path = os.path.join(self.box, sid, "waiter")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return fh.read().split()

    def armed(self, pid, sid=SID, limit=45):
        end = time.time() + limit
        while time.time() < end:
            if self.waiter_file(sid)[:1] == [str(pid)]:
                return
            time.sleep(0.1)
        self.fail("the waiter did not arm in %d s" % limit)


class StopHook(Base):
    def test_a_session_with_no_inbox_is_untouched(self):
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual(self.call("rewake", SID), (0, "", ""))
        self.assertEqual(self.call("rewake", stdin=PAYLOAD % SID), (0, "", ""))
        self.assertFalse(os.path.exists(self.box), "neither hook made anything")

    def test_an_inbox_with_nothing_waiting_stamps_the_stop_and_says_nothing(self):
        self.open()
        self.assertEqual(self.hook(), (0, "", ""))
        stamp = os.path.join(self.box, SID, "stop")
        self.assertTrue(os.path.exists(stamp))
        os.utime(stamp, (1000, 1000))
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertGreater(os.stat(stamp).st_mtime, time.time() - 300, "every stop moves the stamp")
        self.assertGreater(int(self.status()["stop"]), 1000)

    def test_a_waiting_message_is_handed_over_whole_with_exit_2(self):
        self.open()
        text = "שלום — a message with «quotes», $(not run), `backticks` and a \\ slash\nits second line\n"
        rc, out, err = self.put(text, "m-1")
        self.assertEqual(rc, 0, err)
        self.assertRegex(out, r"^put \d+-m-1\.msg\n$")
        self.assertEqual(self.hook(), (2, "", text))
        self.assertEqual(self.names("new"), [])
        self.assertEqual(len(self.names("taken")), 1)
        self.assertEqual(self.hook(), (0, "", ""), "the next stop has nothing to hand over")

    def test_messages_leave_one_a_stop_in_the_order_they_were_put(self):
        self.open()
        for i in range(3):
            self.assertEqual(self.put("number %d\n" % i, "m-%d" % i)[0], 0)
        self.assertEqual(self.status()["waiting"], "3")
        self.assertEqual([self.hook()[2] for _ in range(4)], ["number 0\n", "number 1\n", "number 2\n", ""])

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_a_stamp_that_cannot_be_written_never_holds_the_stop(self):
        self.open()
        os.chmod(os.path.join(self.box, SID), 0o555)
        self.assertEqual(self.hook(), (0, "", ""), "dash ends 2 on `: > file` — the stamp is not written that way")

    @unittest.skipIf(os.geteuid() == 0, "root writes anywhere")
    def test_a_message_that_cannot_be_taken_is_left_and_the_stop_is_not_held(self):
        self.open()
        self.assertEqual(self.put("stuck\n", "m-1")[0], 0)
        os.chmod(os.path.join(self.box, SID, "new"), 0o555)
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual(len(self.names("new")), 1)

    def test_a_core_that_does_not_parse_holds_no_stop_and_wakes_nobody(self):
        for where in ("end", "start"):
            with self.subTest(marker_at=where):
                d = os.path.join(self.tmp, "scripts-" + where)
                os.mkdir(d)
                for f in (FRONT, CORE, HOOK):
                    shutil.copy(f, d)
                with open(CORE) as fh:
                    src = fh.read()
                bad = "<<<<<<< HEAD\nif then (\n=======\n"
                with open(os.path.join(d, "driver-inbox-core"), "w") as fh:
                    fh.write(src + bad if where == "end" else src.replace("set -u\n", "set -u\n" + bad, 1))
                sid = "broken-" + where
                self.open(sid)
                self.assertEqual(self.put("waits\n", "m-1", sid=sid)[0], 0)
                rc, _out, err = self.hook(sid=sid, hook=os.path.join(d, "driver-inbox-hook"))
                self.assertEqual(rc, 0, "a Stop hook that ends 2 with no message holds every stop: " + err)
                rc, _out, err = self.call("rewake", sid, front=os.path.join(d, "driver-inbox"))
                self.assertEqual(rc, 0, "a background hook that ends 2 with no message wakes every session: " + err)
                self.assertEqual(len(self.names("new", sid)), 1, "the message waits for a core that works")

    def test_a_message_whose_reader_is_gone_goes_back_and_the_end_is_not_2(self):
        self.open()
        self.assertEqual(self.put("for nobody\n", "m-1")[0], 0)
        r, w = os.pipe()
        os.close(r)                                 # stderr is a pipe nobody reads: the session is gone
        p = subprocess.run(["bash", CORE, "take", SID], stdin=DEVNULL, stdout=PIPE, stderr=w, env=self.env, timeout=90)
        os.close(w)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(self.names("new")), 1, "handed to nobody is not handed")
        self.assertEqual(self.names("taken"), [])
        self.assertEqual(self.hook(), (2, "", "for nobody\n"), "and the next taker gets it whole")

    def test_the_session_is_read_from_a_spaced_a_pretty_printed_and_an_unended_payload(self):
        shapes = ('{"hook_event_name": "Stop", "session_id": "%s"}\n',
                  '{\n  "hook_event_name": "Stop",\n  "session_id": "%s",\n  "cwd": "/x"\n}\n',
                  '{"session_id":"%s"}')
        for i, shape in enumerate(shapes):
            with self.subTest(shape=shape):
                sid = "shape-%d" % i
                self.open(sid)
                self.assertEqual(self.put("for you\n", "m-1", sid=sid)[0], 0)
                self.assertEqual(self.hook(payload=shape % sid), (2, "", "for you\n"))
                self.assertEqual(self.put("and awake\n", "m-2", sid=sid)[0], 0)
                p = self.waiter(payload=shape % sid)
                out, err = p.communicate(timeout=90)
                self.assertEqual((p.returncode, out, err), (2, "", "and awake\n"))

    def test_an_id_that_is_not_an_id_reads_and_writes_nothing(self):
        self.open("victim")
        self.assertEqual(self.put("not yours\n", "m-1", sid="victim")[0], 0)
        os.makedirs(os.path.join(self.box, "a"))
        for bad in ("a/../victim", "../inbox/victim", "victim/", "./victim", ".", "vic tim", "x" * 81):
            with self.subTest(session=bad):
                self.assertEqual(self.hook(payload='{"session_id":"%s"}\n' % bad), (0, "", ""))
                self.assertEqual(self.call("rewake", bad), (0, "", ""))
                self.assertEqual(self.call("take", bad), (0, "", ""))
                self.assertEqual(self.call("status", bad)[0], 64)
                self.assertEqual(self.call("withdraw", bad, "m-1")[0], 64)
        for bad in ("../m-1", "a/b", ".hidden", "m 1", ""):
            with self.subTest(message=bad):
                self.assertEqual(self.put("x\n", bad, sid="victim")[0], 64)
                self.assertEqual(self.call("withdraw", "victim", bad)[0], 64)
        self.assertEqual(len(self.names("new", "victim")), 1)
        self.assertEqual(self.names("ids", "victim"), ["m-1"])
        self.assertFalse(os.path.exists(os.path.join(self.box, "victim", "stop")), "no crafted id stamped its stop")

    def test_of_eight_stops_at_once_exactly_one_gets_the_message(self):
        self.open()
        self.assertEqual(self.put("once\n", "m-1")[0], 0)
        started = []
        for _ in range(8):                          # all eight run together: each reads its payload from the file
            fh = open(self.pay)
            started.append((subprocess.Popen(["bash", HOOK], stdin=fh, stdout=PIPE, stderr=PIPE, env=self.env, text=True), fh))
        got = []
        for p, fh in started:
            _out, err = p.communicate(timeout=120)
            fh.close()
            got.append((p.returncode, err))
        self.assertEqual(sorted(rc for rc, _e in got), [0] * 7 + [2])
        self.assertEqual([e for rc, e in got if rc == 2], ["once\n"])
        self.assertEqual([e for rc, e in got if rc == 0], [""] * 7)

    def test_only_the_head_of_the_payload_is_read(self):
        # the second reader (N1): the payload carries the session's last message, of any length. Read line by line it
        # cost 5.6 s at 200 KB, and 20 s with the id after a long field — at every stop of every session, inbox or not
        self.open()
        stamp = os.path.join(self.box, SID, "stop")
        huge = '{"session_id":"%s","last_assistant_message":"%s"}\n' % (SID, "x" * 2_000_000)
        small, big = [], []
        for _ in range(5):
            t0 = time.time()
            self.assertEqual(self.hook(), (0, "", ""))
            small.append(time.time() - t0)
            t0 = time.time()
            self.assertEqual(self.hook(payload=huge), (0, "", ""))
            big.append(time.time() - t0)
        self.assertLess(min(big), min(small) + 1.0, "a 2 MB payload costs what a small one does")
        self.assertTrue(os.path.exists(stamp))
        os.unlink(stamp)
        # an id that is not in the head is no id: this hook is not here, and it stamps nothing
        late = '{"last_assistant_message":"%s","session_id":"%s"}\n' % ("x" * 5000, SID)
        self.assertEqual(self.hook(payload=late), (0, "", ""))
        # a mention inside a message's text is not the key: JSON escapes its quotes
        quoted = '{"last_assistant_message":"he wrote \\"session_id\\":\\"%s\\" in his text"}\n' % SID
        self.assertEqual(self.hook(payload=quoted), (0, "", ""))
        self.assertFalse(os.path.exists(stamp))
        p = self.waiter(payload=late)
        self.assertEqual((p.wait(timeout=60), self.waiter_file()), (0, []), "and no waiter is started for it")

    #: the command line a settings file would carry (the file as $1 here, "$CLAUDE_PROJECT_DIR/…" there)
    REGISTERED = 'f="$1"; bash -n "$f" 2>/dev/null || exit 0; exec bash "$f"'

    def test_a_front_that_does_not_parse_is_skipped_by_the_registered_command(self):
        # the second reader (M2): the fronts guard the core, and nothing guarded the fronts — a conflict marker in one
        # ended 2 with the shell's «syntax error», for a session with no inbox too
        self.open()
        self.assertEqual(self.put("waits\n", "m-1")[0], 0)
        for front, verb in ((HOOK, ""), (FRONT, " rewake")):
            with self.subTest(front=os.path.basename(front)):
                d = tempfile.mkdtemp(dir=self.tmp)
                for f in (FRONT, CORE, HOOK):
                    shutil.copy(f, d)
                bad = os.path.join(d, os.path.basename(front))
                with open(front) as fh:
                    src = fh.read()
                with open(bad, "w") as fh:
                    fh.write(src.replace("\n", "\n<<<<<<< HEAD\nif then (\n=======\n", 1))
                bare = subprocess.run(["bash", bad] + verb.split(), input=PAYLOAD % SID, capture_output=True, text=True,
                                      env=self.env, timeout=90)
                self.assertEqual(bare.returncode, 2, "run bare, a file that does not parse ends with the code that holds a stop")
                reg = subprocess.run(["sh", "-c", self.REGISTERED + verb, "sh", bad], input=PAYLOAD % SID,
                                     capture_output=True, text=True, env=self.env, timeout=90)
                self.assertEqual((reg.returncode, reg.stdout, reg.stderr), (0, "", ""))
        good = subprocess.run(["sh", "-c", self.REGISTERED, "sh", HOOK], input=PAYLOAD % SID, capture_output=True,
                              text=True, env=self.env, timeout=90)
        self.assertEqual((good.returncode, good.stderr), (2, "waits\n"), "and a file that parses runs as it does bare")

    def test_the_hot_path_price(self):
        self.open()
        ts = []
        for _ in range(15):
            t0 = time.time()
            self.assertEqual(self.hook(), (0, "", ""))
            ts.append((time.time() - t0) * 1000)
        ts.sort()
        with open("/proc/loadavg") as fh:
            load = fh.read().split()[0]
        sys.stderr.write("\n     an empty stop x15: min %.0f  median %.0f  max %.0f ms  (load %s)\n" % (ts[0], ts[7], ts[-1], load))


class Waiter(Base):
    def test_an_idle_session_is_woken_by_a_put(self):
        self.open()
        p = self.waiter()
        self.armed(p.pid)
        self.assertEqual(self.status()["alive"], "1")
        self.assertEqual(self.put("wake\n", "m-1")[0], 0)
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out, err), (2, "", "wake\n"))
        self.assertEqual(self.status()["alive"], "0", "a waiter that left is not alive, though its pid is on file")

    def test_a_message_put_before_the_waiter_starts_is_taken_at_once(self):
        self.open()
        self.assertEqual(self.put("early\n", "m-1")[0], 0)
        p = self.waiter()
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out, err), (2, "", "early\n"))

    def test_the_newest_waiter_wins_and_the_older_leaves_quietly(self):
        self.open()
        old = self.waiter()
        self.armed(old.pid)
        new = self.waiter()
        self.armed(new.pid)
        out, err = old.communicate(timeout=45)
        self.assertEqual((old.returncode, out, err), (0, "", ""), "an older waiter wakes nobody")
        self.assertEqual(self.put("for the newest\n", "m-1")[0], 0)
        out, err = new.communicate(timeout=60)
        self.assertEqual((new.returncode, err), (2, "for the newest\n"))

    def test_a_poke_an_older_waiter_ate_reaches_the_newer_one(self):
        self.open()
        old = self.waiter()
        self.armed(old.pid)
        new = self.waiter()
        self.armed(new.pid)                         # the older may still be here: the put's one poke may go to it
        self.assertEqual(self.put("at once\n", "m-1")[0], 0)
        t0 = time.time()
        out, err = new.communicate(timeout=25)      # far inside the 30 s look
        self.assertEqual((new.returncode, err), (2, "at once\n"))
        self.assertLess(time.time() - t0, 25)

    def test_the_stop_hook_and_the_waiter_never_both_get_one_message(self):
        self.open()
        p = self.waiter()
        self.armed(p.pid)
        self.assertEqual(self.put("one of you\n", "m-1")[0], 0)
        rc, _out, err = self.hook()
        if rc == 2:                                 # the hook won: the waiter woke, found nothing and still waits
            self.assertEqual(err, "one of you\n")
            time.sleep(2)
            self.assertIsNone(p.poll(), "the waiter did not wake the session for a message it never had")
            self.assertEqual(self.status()["alive"], "1")
        else:
            out, werr = p.communicate(timeout=60)
            self.assertEqual((rc, err, p.returncode, werr), (0, "", 2, "one of you\n"))
        self.assertEqual(len(self.names("taken")), 1)

    def test_a_pid_alone_is_not_a_live_waiter(self):
        self.open()
        path = os.path.join(self.box, SID, "waiter")
        for line in ("%d\n" % os.getpid(), "%d 1 %d 1\n" % (os.getpid(), os.getppid()), "abc 1 2 3\n", "\n"):
            with self.subTest(waiter=line):
                with open(path, "w") as fh:
                    fh.write(line)
                self.assertEqual(self.status()["alive"], "0", "a live pid with another start time is another process")

    def test_a_waiter_whose_session_died_is_not_alive_and_takes_nothing(self):
        self.open()
        # the starter becomes ONE process (`exec`), so ending it leaves nothing of it behind but the waiter
        starter = subprocess.Popen(["bash", "-c", 'bash "$0" rewake "$1" </dev/null >/dev/null 2>&1 & exec sleep 600', FRONT, SID],
                                   stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, env=self.env)
        self.procs.append(starter)
        end = time.time() + 45
        while time.time() < end and len(self.waiter_file()) < 4:
            time.sleep(0.1)
        fields = self.waiter_file()
        self.assertEqual(len(fields), 4, "the waiter did not arm")
        pid = int(fields[0])
        self.pids.append(pid)
        self.assertEqual(fields[2], str(starter.pid))
        self.assertEqual(self.status()["alive"], "1")
        starter.kill()
        starter.wait()
        self.assertEqual(self.status()["alive"], "0", "nobody is left for this waiter to wake")
        self.assertEqual(self.put("nobody home\n", "m-1")[0], 0)
        end = time.time() + 30
        while time.time() < end and not gone(pid):
            time.sleep(0.2)
        self.assertTrue(gone(pid), "the waiter left once its starter was gone")
        self.assertEqual(len(self.names("new")), 1, "and took nothing with it")
        self.assertEqual(self.names("taken"), [])

    def test_the_registered_command_makes_the_session_the_waiters_starter(self):
        # the second reader (N5): under a wrapper shell that stays, the waiter's recorded starter is the wrapper, which
        # lives exactly as long as the waiter and proves nothing. The registered command ends in `exec`: the waiter IS
        # the process the session started, and its starter is the session
        self.open()
        p = subprocess.Popen(["sh", "-c", StopHook.REGISTERED + " rewake", "sh", FRONT], stdin=PIPE, stdout=PIPE,
                             stderr=PIPE, env=self.env, text=True)
        p.stdin.write(PAYLOAD % SID)
        p.stdin.close()
        p.stdin = None
        self.procs.append(p)
        self.armed(p.pid)
        fields = self.waiter_file()
        self.assertEqual((fields[0], fields[2]), (str(p.pid), str(os.getpid())))
        self.assertEqual(self.status()["alive"], "1")
        self.assertEqual(self.put("for the session\n", "m-1")[0], 0)
        out, err = p.communicate(timeout=90)
        self.assertEqual((p.returncode, out, err), (2, "", "for the session\n"))

    def test_with_no_fifo_there_is_no_waiter_and_nothing_spins(self):
        self.open()
        poke = os.path.join(self.box, SID, "poke")
        os.unlink(poke)
        with open(poke, "w"):
            pass                                    # what `<>` would make on a volume that refuses a FIFO
        self.assertEqual(self.call("rewake", SID, timeout=30), (0, "", ""))
        st = self.status()
        self.assertEqual((st["fifo"], st["alive"]), ("0", "0"))
        self.assertEqual(self.put("the stop hook still carries it\n", "m-1")[0], 0)
        self.assertEqual(self.hook()[0], 2)


class Fate(Base):
    def word(self, mid, sid=SID):
        rc, out, err = self.call("withdraw", sid, mid)
        self.assertEqual(rc, 0, err)
        return out.split()[0]

    def test_a_put_needs_an_inbox(self):
        rc, out, err = self.put("x\n", "m-1")
        self.assertEqual((rc, out), (66, ""), err)
        self.assertFalse(os.path.exists(self.box), "a put opens nothing: the driver's `open` is the one opt-in")

    def test_a_message_that_came_cut_or_empty_is_not_put(self):
        self.open()
        rc, out, err = self.put("short", "m-1", says=10)
        self.assertEqual((rc, out), (75, ""), err)
        rc, out, err = self.put("", "m-2")
        self.assertEqual((rc, out), (75, ""), err)
        self.assertEqual((self.names("new"), self.names("ids"), self.names("tmp")), ([], [], []),
                         "a cut message claims nothing and leaves nothing: there is nothing to settle")
        self.assertEqual(self.word("m-1"), "void")
        self.assertEqual(self.put("whole now\n", "m-1")[1], "have void\n", "an id taken back is used once")
        self.assertEqual(self.names("new"), [])
        self.assertEqual(self.hook(), (0, "", ""))
        # the driver was TOLD it came cut (75): the same id may be put again, whole
        self.assertEqual(self.put("short", "m-3", says=10)[0], 75)
        self.assertEqual(self.put("whole\n", "m-3")[0], 0)
        self.assertEqual(self.hook(), (2, "", "whole\n"))

    def test_a_second_put_of_an_id_writes_nothing(self):
        self.open()
        rc, out, err = self.put("once\n", "m-1")
        self.assertEqual(rc, 0, err)
        name = out.split()[1]
        self.assertEqual(self.put("twice\n", "m-1"), (0, "have new %s\n" % name, ""))
        self.assertEqual(self.names("new"), [name])
        self.assertEqual(self.hook(), (2, "", "once\n"))
        self.assertEqual(self.put("thrice\n", "m-1"), (0, "have taken %s\n" % name, ""))
        self.assertEqual(self.call("state", SID, "m-1")[1], "taken %s\n" % name)
        self.assertEqual(self.call("state", SID, "never")[1], "none\n")

    def test_a_withdraw_before_the_hook_wins_and_the_hook_finds_nothing(self):
        self.open()
        name = self.put("taken back\n", "m-1")[1].split()[1]
        self.assertEqual(self.call("withdraw", SID, "m-1"), (0, "withdrawn %s\n" % name, ""))
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual((self.names("new"), self.names("taken"), self.names("withdrawn")), ([], [], [name]))
        self.assertEqual(self.word("m-1"), "withdrawn", "asked again, the same answer")

    def test_a_withdraw_after_the_hook_says_taken(self):
        self.open()
        name = self.put("too late\n", "m-1")[1].split()[1]
        self.assertEqual(self.hook()[0], 2)
        self.assertEqual(self.call("withdraw", SID, "m-1"), (0, "taken %s\n" % name, ""))

    def test_a_withdraw_of_an_id_never_put_voids_it_for_good(self):
        self.open()
        self.assertEqual(self.word("m-1"), "void")
        self.assertEqual(self.put("a late put\n", "m-1"), (0, "have void\n", ""))
        self.assertEqual(self.names("new"), [])
        self.assertEqual(self.call("withdraw", "no-inbox", "m-1"), (0, "void\n", ""))

    def test_a_put_withdrawn_while_it_is_being_written_lands_nowhere(self):
        self.open()
        p = subprocess.Popen(["bash", FRONT, "put", SID, "m-1", "6", "-"], stdin=PIPE, stdout=PIPE, stderr=PIPE, env=self.env)
        self.procs.append(p)
        p.stdin.write(b"abc")
        p.stdin.flush()
        end = time.time() + 45
        while time.time() < end and not self.names("tmp"):
            time.sleep(0.05)
        self.assertTrue(self.names("tmp"), "the put did not begin to write")
        self.assertEqual(self.word("m-1"), "void")
        p.stdin.write(b"def")
        p.stdin.close()
        self.assertEqual(p.wait(timeout=60), 0)
        self.assertEqual(p.stdout.read(), b"have void\n")
        self.assertEqual((self.names("new"), self.names("tmp")), ([], []))
        self.assertEqual(self.hook(), (0, "", ""))

    def dead_put(self, mid, claimed):
        """What a put killed on its way leaves: its words whole in tmp/, and (when it died after its claim) its id."""
        name = "1766400000000000000-%s.msg" % mid
        with open(os.path.join(self.box, SID, "tmp", name), "w") as fh:
            fh.write("from a put that died\n")
        if claimed:
            os.mkdir(os.path.join(self.box, SID, "ids", mid))
            with open(os.path.join(self.box, SID, "ids", mid, "name"), "w") as fh:
                fh.write(name + "\n")
        return name

    def test_a_put_that_died_after_its_claim_is_taken_back_whole(self):
        # the second reader (N2): between the claim and the landing a killed put left «flying» for good — no route
        self.open()
        name = self.dead_put("m-1", claimed=True)
        self.assertEqual(self.call("state", SID, "m-1")[1], "flying %s\n" % name)
        self.assertEqual(self.put("again\n", "m-1"), (0, "have flying %s\n" % name, ""))
        self.assertEqual(self.hook(), (0, "", ""), "what never landed is never handed")
        self.assertEqual(self.call("withdraw", SID, "m-1"), (0, "withdrawn %s\n" % name, ""))
        self.assertEqual((self.names("tmp"), self.names("withdrawn")), ([], [name]))
        self.assertEqual(self.word("m-1"), "withdrawn", "asked again, the same answer")

    def test_a_put_that_died_before_its_claim_left_nothing_to_settle(self):
        self.open()
        self.dead_put("m-1", claimed=False)
        self.assertEqual(self.call("state", SID, "m-1")[1], "none\n")
        self.assertEqual(self.word("m-1"), "void")
        self.assertEqual(self.hook(), (0, "", ""))

    def test_an_id_is_claimed_whole_or_not_at_all(self):
        # no moment shows a claimed id without its answer: the claim is a folder renamed in with its content
        self.open()
        self.assertEqual(self.put("x\n", "m-1")[0], 0)
        self.assertEqual(sorted(os.listdir(os.path.join(self.box, SID, "ids", "m-1"))), ["name"])
        self.assertEqual(self.word("m-2"), "void")
        self.assertEqual(sorted(os.listdir(os.path.join(self.box, SID, "ids", "m-2"))), ["void"])
        self.assertEqual([n for n in self.names("tmp") if n.startswith("claim.")], [], "no claim folder is left behind")

    def old(self, *paths):
        nine_days = time.time() - 9 * 86400
        for p in paths:
            os.utime(p, (nine_days, nine_days))

    def test_the_weekly_sweep_never_takes_a_message_that_still_waits(self):
        # the second reader (N3): an id swept alone left its message both «void» (to a withdraw) and handed (to a stop)
        self.open()
        waits = self.put("still waiting\n", "m-old")[1].split()[1]
        handed = self.put("handed long ago\n", "m-done")[1].split()[1]
        base = os.path.join(self.box, SID)
        os.rename(os.path.join(base, "new", handed), os.path.join(base, "taken", handed))
        self.old(os.path.join(base, "ids", "m-old"), os.path.join(base, "new", waits),
                 os.path.join(base, "ids", "m-done"), os.path.join(base, "taken", handed))
        self.open()
        self.assertEqual((self.names("ids"), self.names("new"), self.names("taken")), (["m-old"], [waits], []),
                         "what was handed a week ago went with its id; what waits stayed with its id")
        self.assertEqual(self.call("state", SID, "m-old")[1], "new %s\n" % waits)
        self.assertEqual(self.call("state", SID, "m-done")[1], "none\n")
        self.assertEqual(self.hook(), (2, "", "still waiting\n"))
        self.assertEqual(self.word("m-old"), "taken")

    def test_a_file_with_no_words_is_never_handed(self):
        # the second reader (N7): exit 2 with nothing on stderr continues or wakes a session with nothing to say
        self.open()
        empty = os.path.join(self.box, SID, "new", "1766400000000000000-stray.msg")
        with open(empty, "w"):
            pass
        self.assertEqual(self.hook(), (0, "", ""))
        self.assertEqual((self.names("new"), self.names("taken"), self.names("withdrawn")),
                         ([], [], ["1766400000000000000-stray.msg"]))

    def test_a_taker_ended_while_it_holds_a_message_puts_it_back(self):
        # the second reader (N6): a hook ended between its rename and its print left the message «taken» for good.
        # TEST CHANGED (the reader of 33271f861, M2): it hung for its 60 s when the end reached the group before the
        # print had started — the print then waited on a pipe this test never read. The pipe is now read once the end
        # is sent, and both true ends are accepted: back in new/ with exit 0, or printed whole with exit 2.
        self.open()
        big = "x" * 300000 + "\n"
        self.assertEqual(self.put(big, "m-1")[0], 0)
        r, w = os.pipe()                            # a reader that does not read: the print blocks on a full pipe
        p = subprocess.Popen(["bash", CORE, "take", SID], stdin=DEVNULL, stdout=DEVNULL, stderr=w, env=self.env,
                             start_new_session=True)
        self.procs.append(p)
        os.close(w)
        end = time.time() + 45
        while time.time() < end and not self.names("taken"):
            time.sleep(0.05)
        self.assertEqual(len(self.names("taken")), 1, "the taker did not take it")
        os.killpg(p.pid, 15)                        # the hook's time is up: its whole group is ended
        got = []

        def drain():
            with os.fdopen(r, "rb") as fh:
                got.append(fh.read())
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()                              # …and only now is its pipe read: a print begun after the end ends
        rc = p.wait(timeout=60)
        reader.join(30)
        self.assertFalse(reader.is_alive(), "the pipe was left open by a process that outlived the hook")
        if rc == 2:                                 # the end came after the whole message was out: handed, said as handed
            self.assertEqual((got[0].decode(), self.names("new"), len(self.names("taken"))), (big, [], 1))
            return
        self.assertEqual(rc, 0, "ended with a message in hand is not exit 2")
        self.assertEqual((len(self.names("new")), self.names("taken")), (1, []), "the message waits again")
        self.assertEqual(self.hook(), (2, "", big), "and the next stop hands it over whole")

    def slow_mv(self):
        """A `mv` that answers 0.6 s after its rename: the moment between the rename and the taker's own record of it,
        held open long enough to end the taker in it. → the env that puts it first on PATH."""
        shim = os.path.join(self.tmp, "bin")
        os.makedirs(shim, exist_ok=True)
        with open(os.path.join(shim, "mv"), "w") as fh:
            fh.write('#!/bin/bash\n/bin/mv "$@"; rc=$?\ncase "$2" in */taken/*) sleep 0.6 ;; esac\nexit $rc\n')
        os.chmod(os.path.join(shim, "mv"), 0o755)
        return dict(self.env, PATH=shim + os.pathsep + self.env.get("PATH", ""))

    def ended_at_the_rename(self, end):
        self.open()
        self.assertEqual(self.put("שלום\n", "m-1")[0], 0)
        p = subprocess.Popen(["bash", CORE, "take", SID], stdin=DEVNULL, stdout=DEVNULL, stderr=PIPE, env=self.slow_mv(),
                             start_new_session=True)
        self.procs.append(p)
        stop = time.time() + 45
        while time.time() < stop and not self.names("taken"):
            time.sleep(0.01)
        self.assertEqual(len(self.names("taken")), 1, "the taker did not take it")
        end(p)                                      # the rename is done, and `mv` has not answered the taker yet
        _out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, err), (0, b""), "ended before its print: nobody is continued")
        self.assertEqual((len(self.names("new")), self.names("taken")), (1, []),
                         "the message waits again: it is not left taken, handed to nobody")
        self.assertEqual(self.hook(), (2, "", "שלום\n"), "and the next stop hands it over whole")

    def test_a_taker_ended_alone_between_its_rename_and_its_record_puts_the_message_back(self):
        # the reader of 33271f861 (M1): the end ran between `mv` and `holding=`, found nothing held, and left
        self.ended_at_the_rename(lambda p: os.kill(p.pid, 15))

    def test_a_taker_ended_with_its_group_at_its_rename_puts_the_message_back(self):
        # …and ended with its whole group, the `mv` died after its rename and answered «failed»: 11 of 30 messages
        # stayed in taken/ (the reader's measurement, on the first fix)
        self.ended_at_the_rename(lambda p: os.killpg(p.pid, 15))

    def test_a_message_withdrawn_since_the_list_was_read_does_not_stop_the_ones_after_it(self):
        # the reader of 33271f861 (S2): `return 1` at a name that is gone left every later message waiting a stop more
        self.open()
        self.assertEqual(self.put("ראשונה\n", "m-1")[0], 0)
        self.assertEqual(self.put("שנייה\n", "m-2")[0], 0)
        first = self.names("new")[0]
        with open(CORE) as fh:
            core = fh.read()
        loop = '\n  for f in "$dir/new/"*.msg; do\n'
        self.assertEqual(core.count(loop), 1, "take_one's loop is not where this test reads it")
        raced = os.path.join(self.tmp, "core-raced")
        with open(raced, "w") as fh:                # the same core, with the withdraw placed between the list and the look
            fh.write(core.replace(loop, loop + '    rm -f -- "$dir/new/%s"\n' % first, 1))
        p = subprocess.run(["bash", raced, "take", SID], stdin=DEVNULL, capture_output=True, text=True, env=self.env, timeout=90)
        self.assertEqual((p.returncode, p.stderr), (2, "שנייה\n"), "the message after the one that went is handed at this stop")

    def test_waiting_lists_the_ids_that_wait_oldest_first(self):
        self.open()
        for mid in ("b-2", "a.1", "c_3"):
            self.assertEqual(self.put("x\n", mid)[0], 0)
            time.sleep(0.01)
        self.assertEqual(self.hook()[0], 2)
        self.assertEqual(self.call("waiting", SID), (0, "a.1\nc_3\n", ""))
        self.assertEqual(self.call("waiting", "no-inbox"), (0, "", ""))

    def test_a_hook_and_a_withdraw_racing_give_every_message_one_fate(self):
        self.open()
        for i in range(12):
            mid, text = "race-%d" % i, "message %d\n" % i
            self.assertEqual(self.put(text, mid)[0], 0)
            with open(self.pay) as fh:
                h = subprocess.Popen(["bash", HOOK], stdin=fh, stdout=PIPE, stderr=PIPE, env=self.env, text=True)
                w = subprocess.Popen(["bash", FRONT, "withdraw", SID, mid], stdin=DEVNULL, stdout=PIPE, stderr=PIPE, env=self.env, text=True)
                _hout, herr = h.communicate(timeout=120)
                wout, _werr = w.communicate(timeout=120)
            word = wout.split()[0]
            self.assertIn(word, ("withdrawn", "taken"), "round %d" % i)
            self.assertEqual(h.returncode, 2 if word == "taken" else 0, "round %d: handed and withdrawn are never both" % i)
            self.assertEqual(herr, text if word == "taken" else "", "round %d" % i)
        self.assertEqual(self.names("new"), [])
        self.assertEqual(len(self.names("taken")) + len(self.names("withdrawn")), 12)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):         # a failed case prints the message's own Hebrew (G10)
        stream.reconfigure(encoding="utf-8")
    unittest.main(verbosity=2)
