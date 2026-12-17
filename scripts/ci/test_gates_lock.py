"""test_gates_lock.py — one gate run at a time on this machine (DGO-3095), in both runners, no network.

    python3 scripts/ci/test_gates_lock.py

Why: on 2026-12-09 two gate runs side by side on the HP took Windows' free memory to 350–438 MB, the band the office
froze in on 12-07 (scripts/ci/gates-lock.sh). Asked here, of gates.sh's lock (gates-lock.sh, sourced as gates.sh
sources it) and of run-gates.py's gate_lock(): a run whose lock is free takes it at once and writes who holds it; a
run whose lock is held waits, says whose run it waits for, and starts the moment it is released; a nested run passes
straight through; DGO_GATES_LOCK=off takes nothing; a holder that outlasts DGO_GATES_WAIT is said and the run goes on;
a lock file that cannot be made is no failure; the files are taken in one order; gates.sh takes it before its first
gate and never for --list; a read-only descriptor locks a file another user made. And what the second reader found:
a child the run leaves behind does not keep the lock; a flock that cannot lock is no wait; a value that is not a number
is the default, never a wait without end; a run that gave up waiting leaves the holder's name as it was; the host's
file is in a directory open to all and not sticky, and an existing file is opened without asking to create it; a
holder that dies unheard of is no stall; a run killed while it waits leaves no holder behind; the holder's line is
never written through a link.
"""
import errno
import fcntl
import glob
import importlib.util
import io
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LOCK_SH = HERE / "gates-lock.sh"

# The lock cases run on whatever machine runs the tests, beside that machine's own builds. The heavy slot (DGO-3146,
# folded in DGO-3095 cell 5.6) has its own cases (HeavySlot), on a slot of their own, and is off for every other one:
# a lock case must never take, or wait for, the office's real slot.
os.environ["DGO_GATES_HEAVY"] = "off"


def load_runner():
    spec = importlib.util.spec_from_file_location("run_gates_under_test", ROOT / "scripts" / "refactor" / "run-gates.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Held:
    """Another run, holding one lock file (a descriptor of its own: flock conflicts between descriptors)."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_CREAT, 0o666)
        fcntl.flock(self.fd, fcntl.LOCK_EX)

    def release(self):
        os.close(self.fd)


def bash_lock(files, env=None, wait="30", then="echo RAN"):
    """gates_lock as gates.sh runs it; returns (seconds, stdout, stderr)."""
    e = {**os.environ, "DGO_GATES_LOCK_FILES": " ".join(files), "DGO_GATES_POLL": "1", "DGO_GATES_WAIT": wait}
    e.pop("DGO_GATES_LOCK_HELD", None)
    e.pop("DGO_GATES_LOCK", None)
    e.update(env or {})
    t = time.time()
    p = subprocess.run(["bash", "-c", f'set -uo pipefail; . "{LOCK_SH}"; gates_lock; {then}'],
                       capture_output=True, text=True, env=e, timeout=60)
    return time.time() - t, p.stdout, p.stderr


class GatesShLock(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.a, self.b = os.path.join(self.dir, "host.lock"), os.path.join(self.dir, "office.lock")

    def test_a_free_lock_is_taken_at_once_and_says_who_holds_it(self):
        took, out, err = bash_lock([self.a, self.b], then="echo RAN; echo 'a later error' >&2")
        self.assertLess(took, 5)
        self.assertEqual(out.strip(), "RAN")
        self.assertEqual(err, "a later error\n", "the run's own errors are still said after the lock (the first "
                                                  "version's `exec … 2>/dev/null` silenced them for good)")
        for f in (self.a, self.b):
            self.assertRegex(open(f + ".holder", encoding="utf-8").read(), r"^\S+ in \S+, started \d\d:\d\d \(pid \d+\)\n$")

    def test_a_held_lock_is_waited_for_and_named_then_taken(self):
        with open(self.b + ".holder", "w", encoding="utf-8") as f:
            f.write("abc in /home/abc/probe, started 14:59 (pid 7)\n")
        other = Held(self.b)
        threading.Timer(1.5, other.release).start()
        took, out, err = bash_lock([self.a, self.b])
        self.assertGreaterEqual(took, 1.4, "it waited for the run before it")
        self.assertEqual(out.strip(), "RAN", "…and ran once that one ended")
        self.assertIn("waiting for the gate run of abc in /home/abc/probe, started 14:59 (pid 7)", err)
        self.assertEqual(err.count("waiting for"), 1, "said once a minute, not once a poll")

    def test_a_nested_run_and_an_off_switch_take_nothing(self):
        other = Held(self.a)
        try:
            for env in ({"DGO_GATES_LOCK_HELD": "1"}, {"DGO_GATES_LOCK": "off"}):
                took, out, _ = bash_lock([self.a], env=env)
                self.assertLess(took, 5, f"{env} passes straight through")
                self.assertEqual(out.strip(), "RAN")
        finally:
            other.release()

    def test_a_holder_past_the_wait_is_said_and_the_run_goes_on(self):
        with open(self.a + ".holder", "w", encoding="utf-8") as f:
            f.write("abc in /home/abc/probe, started 14:59 (pid 7)\n")
        other = Held(self.a)
        try:
            took, out, err = bash_lock([self.a], wait="1")
        finally:
            other.release()
        self.assertEqual(out.strip(), "RAN")
        self.assertIn("still holds", err)
        self.assertLess(took, 10)
        self.assertIn("abc in /home/abc/probe", open(self.a + ".holder", encoding="utf-8").read(),
                      "a run that gave up waiting does not write itself in as the holder")

    def test_a_child_the_run_leaves_behind_does_not_keep_the_lock(self):
        """The second reader: the first version held the lock on a descriptor of this shell, which every gate's
        children inherited — one left running kept the lock after the run, and every later run waited 2 h."""
        took, out, _ = bash_lock([self.a], then="sleep 20 >/dev/null 2>&1 & echo RAN")
        self.assertEqual(out.strip(), "RAN")
        probe, free = os.open(self.a, os.O_RDONLY), False
        try:
            for _ in range(60):                          # the holder lets go within two seconds of the run's end
                try:
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    free = True
                    break
                except BlockingIOError:
                    time.sleep(0.1)
        finally:
            os.close(probe)
        self.assertTrue(free, "the lock is free once the run ended, though a child of it still runs")

    def test_a_holder_that_dies_unheard_of_is_no_stall(self):
        """The second reader, again: the run waited only for the holder's word — a holder killed (or never forked,
        under the memory pressure this lock is for) left it waiting for good."""
        other = Held(self.a)
        killed = []

        def kill_the_holder():
            for pid in glob.glob(os.path.join(self.dir, "dgo-gates.*", "pid")):
                killed.append(int(open(pid, encoding="utf-8").read()))
                os.kill(killed[-1], signal.SIGKILL)
        threading.Timer(1.5, kill_the_holder).start()
        try:
            took, out, err = bash_lock([self.a], env={"TMPDIR": self.dir})
        finally:
            other.release()
        self.assertTrue(killed, "the holder said its pid")
        self.assertEqual(out.strip(), "RAN")
        self.assertLess(took, 8, "the run went on once its holder was gone")
        self.assertFalse(glob.glob(os.path.join(self.dir, "dgo-gates.*")), "and left no folder behind")

    def test_a_run_killed_while_it_waits_leaves_no_holder_behind(self):
        """The second reader: a holder in a blocking `flock -w` outlived a run killed while it waited, for up to 2 h."""
        other = Held(self.a)
        e = {**os.environ, "DGO_GATES_LOCK_FILES": self.a, "DGO_GATES_POLL": "0.2", "DGO_GATES_WAIT": "60",
             "TMPDIR": self.dir}
        e.pop("DGO_GATES_LOCK_HELD", None)
        e.pop("DGO_GATES_LOCK", None)
        try:
            run = subprocess.Popen(["bash", "-c", f'. "{LOCK_SH}"; gates_lock; echo RAN'], env=e,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.5)
            pids = [int(open(p, encoding="utf-8").read()) for p in glob.glob(os.path.join(self.dir, "dgo-gates.*", "pid"))]
            run.kill()
            run.wait()
            self.assertTrue(pids, "a holder was waiting")
            for _ in range(40):
                if not glob.glob(os.path.join(self.dir, "dgo-gates.*")):
                    break
                time.sleep(0.1)
            self.assertFalse(glob.glob(os.path.join(self.dir, "dgo-gates.*")), "the holder cleared its folder")
            gone = all(not os.path.exists(f"/proc/{p}") for p in pids)
            self.assertTrue(gone, "and ended within a poll of the run's end")
        finally:
            other.release()

    def test_the_holder_line_is_never_written_through_a_link(self):
        """The second reader: the folder is open to all, so `>` to the holder's name would write, as root, wherever
        a link someone put there points."""
        target = os.path.join(self.dir, "not-yours")
        with open(target, "w", encoding="utf-8") as f:
            f.write("keep\n")
        os.symlink(target, self.a + ".holder")
        took, out, _ = bash_lock([self.a])
        self.assertEqual(out.strip(), "RAN")
        self.assertEqual(open(target, encoding="utf-8").read(), "keep\n", "what the link points at is untouched")
        self.assertFalse(os.path.islink(self.a + ".holder"))
        self.assertRegex(open(self.a + ".holder", encoding="utf-8").read(), r" \(pid \d+\)\n$")
        self.assertFalse(glob.glob(self.a + ".holder.*"), "no temporary file left beside it")

    def test_a_flock_that_cannot_lock_is_no_wait(self):
        """flock(1) exits with an error of its own (an open it cannot do, a filesystem it cannot lock on): no lock."""
        fake = os.path.join(self.dir, "bin")
        os.mkdir(fake)
        with open(os.path.join(fake, "flock"), "w", encoding="utf-8") as f:
            f.write('#!/bin/sh\n[ "$1" = -V ] && exit 0\nexit 69\n')
        os.chmod(os.path.join(fake, "flock"), 0o755)
        took, out, err = bash_lock([self.a], env={"PATH": fake + os.pathsep + os.environ["PATH"]})
        self.assertLess(took, 5)
        self.assertEqual(out.strip(), "RAN")
        self.assertNotIn("waiting", err)
        self.assertNotIn("still holds", err)
        self.assertFalse(os.path.exists(self.a + ".holder"), "no lock taken: no holder named")

    def test_a_value_that_is_not_a_number_is_the_default(self):
        p = subprocess.run(["bash", "-c", f'. "{LOCK_SH}"; for v in 2h -1 "" 15 1.5; do _gates_num "$v" 7200; done; '
                                          f'for v in 0 0.0 abc .5 0.2 3; do _gates_num "$v" 5 frac; done'],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.stdout.split(), ["7200", "7200", "7200", "15", "7200", "5", "5", "5", "5", "0.2", "3"])
        other = Held(self.a)                              # and a run with them still waits, looks, and goes on
        threading.Timer(1.5, other.release).start()
        took, out, _ = bash_lock([self.a], env={"DGO_GATES_POLL": "0", "DGO_GATES_WAIT": "30"})
        self.assertEqual(out.strip(), "RAN")
        self.assertGreaterEqual(took, 1.4)

    def test_a_lock_file_that_cannot_be_made_is_no_failure(self):
        took, out, err = bash_lock([os.path.join(self.dir, "no", "such", "dir", "x.lock"), self.a])
        self.assertEqual(out.strip(), "RAN")
        self.assertTrue(os.path.exists(self.a + ".holder"), "the other file is still taken")

    def test_the_lock_is_kept_for_the_run_and_exported(self):
        took, out, _ = bash_lock([self.a], then='echo "held=${DGO_GATES_LOCK_HELD}"; '
                                                f'flock -n {self.a} true && echo FREE || echo HELD')
        self.assertIn("held=1", out)
        self.assertIn("HELD", out, "another run cannot take it while this one lives")

    def test_a_file_another_user_made_read_only_still_locks(self):
        open(self.a, "w").close()
        os.chmod(self.a, 0o444)
        other = Held(self.a)
        threading.Timer(1.0, other.release).start()
        took, out, _ = bash_lock([self.a])
        self.assertGreaterEqual(took, 0.9)
        self.assertEqual(out.strip(), "RAN")

    def test_gates_sh_takes_it_before_its_first_gate_and_never_for_list(self):
        text = (HERE / "gates.sh").read_text(encoding="utf-8")
        at, first = text.find("\ngates_lock\n"), text.find('if [ "${lane}" != slow ]; then\n  for g in "${SELF_TESTED[@]}"')
        self.assertTrue(0 < at < first, "gates_lock is called before the first self-test")
        self.assertLess(text.find('*" --list "*)'), at, "--list exits before the lock")
        other = Held(self.a)
        try:
            e = {**os.environ, "DGO_GATES_LOCK_FILES": self.a, "DGO_GATES_WAIT": "30"}
            e.pop("DGO_GATES_LOCK_HELD", None)            # run inside a gate run, --list would pass whatever the code
            e.pop("DGO_GATES_LOCK", None)
            t = time.time()
            p = subprocess.run(["bash", str(HERE / "gates.sh"), "--list"], capture_output=True, text=True, env=e,
                               timeout=60)
            self.assertLess(time.time() - t, 10, "--list waits for nobody")
            self.assertIn("ownership-lint", p.stdout)
        finally:
            other.release()

    def test_the_order_is_the_host_then_the_office(self):
        e = {k: v for k, v in os.environ.items() if k != "DGO_GATES_LOCK_FILES"}
        p = subprocess.run(["bash", "-c", f'REPO_ROOT="{ROOT}"; . "{LOCK_SH}"; gates_lock_files'],
                           capture_output=True, text=True, env=e, timeout=60)
        files = p.stdout.split()
        if os.path.isdir("/run/lock") and os.access("/run/lock", os.W_OK):
            self.assertEqual(files[0], "/run/lock/dgo-gates/lock")
            mode = os.stat("/run/lock/dgo-gates").st_mode
            self.assertFalse(mode & 0o1000, "the host's file is in a directory that is not sticky")
            self.assertEqual(mode & 0o777, 0o777, "…and open to all")
        self.assertTrue(all(f.endswith(("/dgo-gates/lock", "/data/.locks/gates")) for f in files), files)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DGO_GATES_LOCK_FILES", None)
            self.assertEqual(load_runner().gate_lock_files(), files, "both runners take the same files")


class RunGatesLock(unittest.TestCase):
    def setUp(self):
        self.m = load_runner()
        self.dir = tempfile.mkdtemp()
        self.a = os.path.join(self.dir, "host.lock")
        self.env = dict(os.environ)
        os.environ.update(DGO_GATES_LOCK_FILES=self.a, DGO_GATES_POLL="0.2", DGO_GATES_WAIT="30")
        os.environ.pop("DGO_GATES_LOCK_HELD", None)
        os.environ.pop("DGO_GATES_LOCK", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self.env)

    def test_it_waits_names_the_holder_and_takes_it(self):
        with open(self.a + ".holder", "w", encoding="utf-8") as f:
            f.write("abc in /home/abc/probe, started 14:59 (pid 7)\n")
        other = Held(self.a)
        threading.Timer(1.5, other.release).start()
        t = time.time()
        held = self.m.gate_lock()
        self.assertGreaterEqual(time.time() - t, 1.4)
        self.assertEqual(len(held), 1)
        self.assertEqual(os.environ.get("DGO_GATES_LOCK_HELD"), "1")
        self.assertFalse(os.get_inheritable(held[0]), "a gate's child does not keep the lock")
        probe = os.open(self.a, os.O_RDONLY)
        with self.assertRaises(OSError):
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.close(probe)

    def test_nested_and_off_take_nothing(self):
        for k, v in (("DGO_GATES_LOCK_HELD", "1"), ("DGO_GATES_LOCK", "off")):
            os.environ[k] = v
            self.assertEqual(self.m.gate_lock(), [])
            del os.environ[k]

    def test_a_holder_past_the_wait_is_said_and_the_run_goes_on(self):
        os.environ["DGO_GATES_WAIT"] = "1"
        with open(self.a + ".holder", "w", encoding="utf-8") as f:
            f.write("abc in /home/abc/probe, started 14:59 (pid 7)\n")
        other = Held(self.a)
        try:
            t = time.time()
            held = self.m.gate_lock()
            self.assertLess(time.time() - t, 10)
            self.assertEqual(held, [], "nothing is held: the other run still holds it")
        finally:
            other.release()
        self.assertIn("abc in /home/abc/probe", open(self.a + ".holder", encoding="utf-8").read(),
                      "a run that gave up waiting does not write itself in as the holder")

    def test_a_flock_that_cannot_lock_is_no_wait(self):
        def nolock(fd, op):
            raise OSError(errno.ENOLCK, "No locks available")
        with mock.patch("fcntl.flock", nolock):
            t = time.time()
            self.assertEqual(self.m.gate_lock(), [])
            self.assertLess(time.time() - t, 2, "an error that is not EWOULDBLOCK is no lock, never a wait")

    def test_a_value_that_is_not_a_number_is_the_default(self):
        os.environ.update(DGO_GATES_WAIT="2h", DGO_GATES_POLL="0")
        self.assertEqual((self.m._gate_secs("DGO_GATES_WAIT", 7200, 0), self.m._gate_secs("DGO_GATES_POLL", 5, 0.05)),
                         (7200, 5))
        os.environ.update(DGO_GATES_WAIT="1", DGO_GATES_POLL="0")
        looks = []

        def sleep(s):
            looks.append(s)
            if len(looks) > 50:
                raise AssertionError("a poll of 0 never pauses")
        other = Held(self.a)
        try:
            with mock.patch.object(self.m.time, "sleep", sleep):
                self.assertEqual(self.m.gate_lock(), [])
        finally:
            other.release()
        self.assertTrue(looks and all(s == 5 for s in looks), looks)

    def test_the_holder_line_is_never_written_through_a_link(self):
        target = os.path.join(self.dir, "not-yours")
        with open(target, "w", encoding="utf-8") as f:
            f.write("keep\n")
        os.symlink(target, self.a + ".holder")
        self.assertEqual(len(self.m.gate_lock()), 1)
        self.assertEqual(open(target, encoding="utf-8").read(), "keep\n", "what the link points at is untouched")
        self.assertFalse(os.path.islink(self.a + ".holder"))
        self.assertRegex(open(self.a + ".holder", encoding="utf-8").read(), r" \(pid \d+\)\n$")
        self.assertFalse(glob.glob(self.a + ".holder.*"), "no temporary file left beside it")

    def test_an_existing_file_is_opened_without_asking_to_create_it(self):
        """In a sticky directory the kernel refuses O_CREAT on a file another user made (fs.protected_regular)."""
        open(self.a, "w").close()
        flags, real = [], os.open

        def spy(path, fl, *a):
            flags.append(fl)
            return real(path, fl, *a)
        with mock.patch.object(self.m.os, "open", spy):
            held = self.m.gate_lock()
        self.assertEqual(len(held), 1)
        self.assertFalse(flags[0] & os.O_CREAT, "the first open of an existing lock file does not ask to create it")


class HeavySlot(unittest.TestCase):
    """DGO-3146, folded in DGO-3095 cell 5.6: a gate run takes the office's ONE heavy slot (scripts/ops/heavy-hold.sh), the
    one builds take. While a build holds it the run waits and says who; at the ceiling it goes anyway, in the same words
    in both twins; it holds the slot for its own run (DGO_HEAVY_HELD=1 inside) and gives it back when the run ends; a
    caller that holds it, a CI runner, a nested run and «off» never wait; and load is no hold. Each case has a slot of its
    own (HEAVY_LOCKS), never the office's. Times allow process start-up on a loaded machine: what is asserted is the wait."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.addCleanup(self.release)
        self.lock = os.path.join(self.dir, "heavy")
        open(self.lock, "a").close()
        self.env = {"HEAVY_LOCKS": self.dir, "HEAVY_HOLD_SAY_S": "1", "HEAVY_HOLD_POLL_S": "1", "HEAVY_HOLD_MAX_S": "60",
                    "DGO_GATES_HEAVY_WAIT": "30", "DGO_GATES_HEAVY": "", "DGO_HEAVY_HELD": "", "CI": ""}

    def free(self):
        return subprocess.run(["flock", "-n", self.lock, "true"]).returncode == 0

    def build_holds(self, secs, who="build: forward-auth"):
        """A build holds the slot for `secs` as heavy-hold's holder does: the lock flocked, its line in heavy.holder."""
        with open(os.path.join(self.dir, "heavy.holder"), "w", encoding="utf-8") as f:
            f.write(f"{who} | pid 1 on test | since now\n")
        p = subprocess.Popen(["flock", self.lock, "sleep", str(secs)])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)                         # runs first (last in, first out), then the wait reaps it
        deadline = time.time() + 20                     # a loaded machine starts a process late: wait for the hold,
        while self.free() and time.time() < deadline:   # and never go on with the slot free (a case that measures
            time.sleep(0.05)                            # nothing)
        self.assertFalse(self.free(), "the build holds the slot")

    def release(self):
        """A holder the python twin took lives while this test process does: end it (its pid is in heavy.holder)."""
        try:
            with open(os.path.join(self.dir, "heavy.holder"), encoding="utf-8") as f:
                line = f.read()
        except OSError:
            return
        pid = line.split("| pid ", 1)[1].split()[0] if line.startswith("gates:") and "| pid " in line else ""
        if pid.isdigit():
            try:
                os.killpg(int(pid), signal.SIGTERM)
            except OSError:
                pass

    def bash(self, after="", **extra):
        # a lock file of its own per call (never the host's): a run's holder lets go up to 2 s after it, and the
        # next run would wait for it — the lock's own rule, not the slot's
        e = {**os.environ, **self.env, **extra, "DGO_GATES_LOCK_FILES": tempfile.mktemp(dir=self.dir)}
        for k in ("DGO_GATES_LOCK_HELD", "DGO_GATES_LOCK"):
            if k not in extra:
                e.pop(k, None)
        t = time.time()
        p = subprocess.run(["bash", "-c", f'set -uo pipefail; . "{LOCK_SH}"; gates_lock; echo RAN; {after}'],
                           capture_output=True, text=True, env=e, timeout=90)
        return time.time() - t, p.stdout, p.stderr

    def python(self, **extra):
        """gates_heavy_slot() as gate_lock() calls it — through gate_lock() itself, on a lock file of its own."""
        err, runner = io.StringIO(), load_runner()        # loaded first: it reconfigures the real stderr on import
        env = {**self.env, **extra, "DGO_GATES_LOCK_FILES": tempfile.mktemp(dir=self.dir)}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "stderr", err):
            for k in ("DGO_GATES_LOCK_HELD", "DGO_GATES_LOCK"):
                if k not in extra:
                    os.environ.pop(k, None)
            t = time.time()
            for fd in runner.gate_lock():
                os.close(fd)
            took, held = time.time() - t, os.environ.get("DGO_HEAVY_HELD")
        return took, err.getvalue(), held

    def test_a_build_holding_the_slot_makes_the_run_wait_say_who_and_go_when_it_ends(self):
        said = "heavy-hold: waiting for the heavy-job slot (one at a time on this machine) — held by: build: forward-auth"
        self.build_holds(6)
        took, out, err = self.bash()
        self.assertEqual(out.strip(), "RAN")
        self.assertGreaterEqual(took, 2.5, "it waited for the build")
        self.assertIn(said, err)
        deadline = time.time() + 10                     # the bash run's holder ends within its poll after the run
        while not self.free() and time.time() < deadline:
            time.sleep(0.1)
        self.build_holds(6)
        took, err, held = self.python()
        self.assertGreaterEqual(took, 2.5, "through gate_lock(): the slot is wired in")
        self.assertIn(said, err)
        self.assertEqual(held, "1")

    def test_the_run_holds_the_slot_for_itself_and_gives_it_back_when_it_ends(self):
        took, out, err = self.bash(after='flock -n "$HEAVY_LOCKS/heavy" true && echo FREE || echo HELD; '
                                         'echo "inside=${DGO_HEAVY_HELD:-}"')
        self.assertEqual(out.split(), ["RAN", "HELD", "inside=1"], err)
        self.assertTrue(subprocess.run(["flock", "-w", "10", self.lock, "true"]).returncode == 0,
                        "the slot is given back when the run ends")
        took, err, held = self.python()
        self.assertEqual(held, "1")
        self.assertFalse(self.free(), "held while the python run lives")

    def test_at_the_ceiling_it_goes_anyway_and_says_so_in_the_same_words(self):
        said = "gates: the office's heavy slot is still busy after 2 s — this gate run goes anyway (DGO-3146)"
        self.build_holds(60)
        took, out, err = self.bash(DGO_GATES_HEAVY_WAIT="2")
        self.assertEqual(out.strip(), "RAN")
        self.assertLess(took, 20)
        self.assertIn(said, err)
        took, py_err, held = self.python(DGO_GATES_HEAVY_WAIT="2")
        self.assertLess(took, 20)
        self.assertIn(said, py_err)
        self.assertNotEqual(held, "1", "a run that did not get the slot does not say it holds it")

    def test_a_padded_wait_is_base_ten_and_keeps_the_lock(self):
        self.build_holds(60)
        took, out, err = self.bash(DGO_GATES_HEAVY_WAIT="02")
        self.assertEqual(out.strip(), "RAN")
        self.assertNotIn("value too great", err)
        self.assertIn("after 2 s — this gate run goes anyway", err)

    def test_who_never_waits(self):
        self.build_holds(60)
        for extra in ({"DGO_HEAVY_HELD": "1"}, {"CI": "true"}, {"DGO_GATES_HEAVY": "off"},
                      {"DGO_GATES_LOCK_HELD": "1"}, {"DGO_GATES_LOCK": "off"}):
            took, out, err = self.bash(**extra)
            self.assertEqual(out.strip(), "RAN", extra)
            self.assertLess(took, 5, extra)
            self.assertNotIn("heavy", err, extra)
            took, err, _ = self.python(**extra)
            self.assertLess(took, 5, extra)
            self.assertNotIn("heavy", err, extra)

    def test_a_free_slot_goes_at_once_and_load_is_no_hold(self):
        took, out, err = self.bash()
        self.assertEqual(out.strip(), "RAN")
        self.assertNotIn("waiting", err, "no wait said")
        self.assertNotIn("load", err, "the machine's load is never read")
        self.assertLess(took, 15)                       # start-up on a loaded test machine, not a wait
        took, err, held = self.python()
        self.assertNotIn("waiting", err)
        self.assertNotIn("load", err)
        self.assertLess(took, 15)


if __name__ == "__main__":
    unittest.main(verbosity=2)
