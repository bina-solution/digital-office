import importlib.util
import os
import signal
import tempfile
import unittest
from pathlib import Path


PATH = Path(__file__).with_name("exec-guard.py")
SPEC = importlib.util.spec_from_file_location("browser42_exec_guard", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

HZ = 100


def proc(ppid, comm, started_s, *argv):
    """one row of a snapshot: started `started_s` seconds after boot"""
    return (ppid, comm, int(started_s * HZ), list(argv) or [comm])


class StaleSessionTests(unittest.TestCase):
    """msg 2975: an exec'd look-around (parent 0) that outlived its caller is ended; nothing else is."""

    def setUp(self):
        # the container: docker-init (1) → start-browser.sh (8) → its helpers; the clock is 10,000 s after boot
        self.up = 10_000.0
        self.procs = {
            1: proc(0, "docker-init", 100, "/sbin/docker-init", "--", "/usr/local/bin/start-browser.sh"),
            8: proc(1, "bash", 100, "bash", "/usr/local/bin/start-browser.sh"),
            64: proc(8, "python3", 120, "python3", "/usr/local/bin/browser42-broker.py"),
        }

    def stale(self, max_s=120):
        return MODULE.stale_sessions(self.procs, self.up, HZ, max_s)

    def test_an_old_execd_grep_is_ended_with_its_whole_tree(self):
        self.procs[500] = proc(0, "sh", 9_000, "sh", "-c", "grep -r cookie /data/profile | head")
        self.procs[501] = proc(500, "grep", 9_000, "grep", "-r", "cookie", "/data/profile")
        self.procs[502] = proc(500, "head", 9_000, "head")
        [(root, age, tree, what)] = self.stale()
        self.assertEqual(root, 500)
        self.assertEqual(age, 1000)
        self.assertEqual(sorted(tree), [500, 501, 502])
        self.assertIn("grep -r cookie", what)

    def test_a_young_execd_grep_is_left_alone(self):
        self.procs[500] = proc(0, "grep", 9_950, "grep", "-r", "x", "/")
        self.assertEqual(self.stale(), [])

    def test_the_products_own_exec_is_never_touched_however_long(self):
        # `dgo b42 await` waits a person's minutes: python3 group-manager.py, no inspection tool in its tree
        self.procs[600] = proc(0, "python3", 1_000, "python3", "/group-manager.py", "await", "signin")
        self.assertEqual(self.stale(), [])

    def test_what_the_container_started_itself_is_never_touched(self):
        # a grep under start-browser.sh's own loops descends from PID 1, not from 0
        self.procs[700] = proc(8, "grep", 1_000, "grep", "-q", "x", "/tmp/y")
        self.assertEqual(self.stale(), [])

    def test_pid_one_is_never_a_session(self):
        self.procs[1] = proc(0, "tail", 100, "tail", "-f", "/dev/null")
        self.assertEqual(self.stale(), [])

    def test_a_long_shell_running_a_quick_ls_is_left_alone_but_its_long_grep_is_not(self):
        # the second reader: the age that counts is the inspection tool's own, not the exec'd session's
        self.procs[800] = proc(0, "bash", 1_000, "bash")                       # an exec'd shell, 9,000 s old
        self.procs[801] = proc(800, "ls", 9_999, "ls", "/data")               # its ls, 1 s old
        self.assertEqual(self.stale(), [])
        self.procs[802] = proc(800, "grep", 9_000, "grep", "-r", "x", "/")    # its grep, 1,000 s old
        [(root, age, tree, _what)] = self.stale()
        self.assertEqual((root, age), (800, 1000))
        self.assertEqual(sorted(tree), [800, 801, 802])

    def test_off_when_the_cap_is_never_reached_and_oldest_first(self):
        self.procs[500] = proc(0, "find", 9_000, "find", "/")
        self.procs[510] = proc(0, "du", 8_000, "du", "-sh", "/data")
        self.assertEqual([s[0] for s in self.stale()], [510, 500])
        self.assertEqual(self.stale(max_s=5_000), [])


class SnapshotTests(unittest.TestCase):
    def test_reads_ppid_comm_start_and_argv_even_with_a_paren_in_the_name(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "42")
            p.mkdir()
            # field 22 (starttime) is the 20th field after «) »
            rest = ["S", "7"] + ["0"] * 17 + ["12345"] + ["0"] * 10
            (p / "stat").write_text("42 (we(ird) name) " + " ".join(rest))
            (p / "cmdline").write_bytes(b"grep\0-r\0x\0")
            Path(d, "self").mkdir()            # not a pid: skipped
            Path(d, "43").mkdir()              # gone while read (no stat): skipped
            snap = MODULE.snapshot(d)
        self.assertEqual(snap, {42: (7, "we(ird) name", 12345, ["grep", "-r", "x"])})

    def test_reads_this_very_process_from_the_real_proc(self):
        if not os.path.isdir("/proc/self"):
            self.skipTest("no /proc here")
        snap = MODULE.snapshot()
        self.assertEqual(snap[os.getpid()][0], os.getppid())


class EndTests(unittest.TestCase):
    def test_term_then_kill_only_what_is_left(self):
        sent, alive = [], {500, 501}

        def kill(p, sig):
            sent.append((p, sig))
            if sig == signal.SIGTERM and p == 501:
                alive.discard(501)             # grep leaves on TERM; the shell does not
            if sig == signal.SIGKILL:
                alive.discard(p)

        killed = MODULE.end([500, 501], 1.0, kill=kill, alive=lambda p: p in alive, sleep=lambda s: None)
        self.assertEqual(killed, 1)
        self.assertEqual(sent, [(500, signal.SIGTERM), (501, signal.SIGTERM), (500, signal.SIGKILL)])

    def test_a_process_already_gone_is_no_error(self):
        def kill(p, sig):
            raise ProcessLookupError

        self.assertEqual(MODULE.end([9], 0.0, kill=kill, alive=lambda p: False, sleep=lambda s: None), 0)

    def test_a_zombie_is_not_running(self):
        # the second reader: a zombie counted as alive cost the whole grace and a false «killed» every pass
        import tempfile, os
        d = tempfile.mkdtemp()
        for pid, state in ((10, "Z"), (11, "S")):
            os.makedirs(os.path.join(d, str(pid)))
            with open(os.path.join(d, str(pid), "stat"), "w") as f:
                f.write(f"{pid} (grep) {state} 0 0 0")
        self.assertFalse(MODULE.running(10, proc=d))
        self.assertTrue(MODULE.running(11, proc=d))
        self.assertFalse(MODULE.running(12, proc=d))            # gone


class KnobTests(unittest.TestCase):
    def test_a_bad_value_is_the_default_and_never_below_its_floor(self):
        # the second reader: float() on a bad value crashed the guard (restarted by `keep` every second); 0 s spun
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"X_EVERY": "abc", "X_ZERO": "0", "X_NEG": "-5"}):
            self.assertEqual(MODULE.knob("X_EVERY", "30", 1), 30.0)
            self.assertEqual(MODULE.knob("X_ZERO", "30", 1), 1.0)
            self.assertEqual(MODULE.knob("X_NEG", "120", 0), 0.0)


if __name__ == "__main__":
    unittest.main()
