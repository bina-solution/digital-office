#!/usr/bin/env python3
"""test_engine_recover — a frozen engine is told apart from a live one, and booted again by itself (DGO-1964).

    python3 scripts/test_engine_recover.py

On 2026-11-14 the Mac engine's systemd (PID 1) went into its freeze() after an unattended re-exec: 3 open files,
blocked in waitid. Running containers ran on, none could start, and every link of the Mac was down until the owner
came to the machine, 2 days 10 hours later. What is asked:
  * engine.sh pid1_state says «frozen» (status 3) only for few open files AND do_wait. A live systemd has ~150
    files open and waits in epoll, and also blocks in waitid for a moment while it runs its generators: that one is
    alive. A guest that does not answer, or an engine that is not running, is «unknown» (status 1), never «frozen».
  * engine.sh cmd_recover leaves a live engine and an unreadable one alone (no stop of any kind) unless --force;
    boots a frozen one through the gentle path (dockerd stopped in the guest, then `limactl stop --force`) and
    stamps data/power/engine-recover.json at the stop; stops a live one under --force the ordinary way (its
    systemd would restart a SIGTERMed dockerd); refuses while another recovery runs; and frees its lock after.
  * engine.sh start_link_stack starts, after a boot, only this office's link plane and door (dgo-extend, dgo-net,
    dgo-link, dgo-carry) that compose created and nothing started: never n8n's workers the Mac keeps off, another
    project's, a one-off, or a container somebody stopped; and nothing at all without a link plane.
  * power-agent.py recovers after the SECOND frozen check in a row, in a session of its own (the recovery stops the
    engine, and the agent with it); never starts a second one while one runs; a frozen check within
    ENGINE_RECOVER_GAP_S of the stamp is said and not looped on; a live answer starts the count again; «unknown»
    never counts; the policy's engine_recover "off" only says it.
On 2026-11-27 the home share stalled behind a macOS privacy prompt under a LIVE systemd: 2,338 tasks in D by 02:05,
and «ok» all night. What is asked of that:
  * pid1_state says «stalled» (status 4) when PID 1 is alive and SHARE_STALL_TASKS or more tasks are in D in a FUSE
    wait; «frozen» still wins; a count the guest did not give is never «stalled». Its one guest call counts them from
    /proc only (the real probe text is run under sh against a fake /proc), never from the share.
  * engine.sh cmd_freeze_for_recovery sends `kill -ABRT 1` only to an engine that reads «stalled» at its own look,
    from / and under a limit, and never to a systemd set to reboot or open a shell on a crash.
  * power-agent.py runs it after the SECOND stalled check in a row, once per ENGINE_RECOVER_GAP_S (its stamp), only
    when a recovery may follow (the recovery's stamp is old), and the «frozen» path then recovers; "off" only says it.
The functions are cut out of the real engine.sh and run with stubs for everything that would reach an engine, so
nothing here touches one; the agent runs a fake engine.sh (BBOX_ENGINE_SH). On a Mac the shell is /bin/bash, the
3.2 the engine's scripts run under there.
"""
import importlib.util
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
ENGINE_SH = REPO / "packaging" / "macos" / "engine.sh"
AGENT_PY = REPO / "packaging" / "macos" / "power-agent.py"
BASH = "/bin/bash" if sys.platform == "darwin" else (shutil.which("bash") or "bash")


def cut(name):
    """The function `name` from engine.sh, from its first line to the `}` that closes it at column 0."""
    m = re.search(r"^%s\(\) \{.*?^\}\n" % re.escape(name), ENGINE_SH.read_text(encoding="utf-8"), re.S | re.M)
    assert m, "%s() not found in engine.sh" % name
    return m.group(0)


def assignment(name):
    """The line `name=…` of engine.sh, at column 0."""
    m = re.search(r"^%s=.*$" % re.escape(name), ENGINE_SH.read_text(encoding="utf-8"), re.M)
    assert m, "%s= not found in engine.sh" % name
    return m.group(0)


STALL_AT = int(assignment("SHARE_STALL_TASKS").split("=", 1)[1].split()[0])


def pid1(answer, running=True):
    """pid1_state with the guest answering `answer` («<open files> <wchan> <tasks in a FUSE wait>», or less, or
    nothing) → (status, line)."""
    script = "\n".join([
        "set -euo pipefail",
        "INSTANCE=bbox",
        assignment("SHARE_STALL_TASKS"),
        "state() { %s; }" % ("echo Running" if running else "echo Stopped"),
        "lima() { printf '%%s' %s; }" % json.dumps(answer),
        cut("pid1_state"),
        "pid1_state",
    ])
    p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=20)
    return p.returncode, p.stdout.strip()


def guest_text(argv_file):
    """The script a stub `lima` was handed after `sh -c` (one argument a line: the scripts are one line each)."""
    args = pathlib.Path(argv_file).read_text(encoding="utf-8").split("\n")
    return args, args[args.index("-c") + 1]


class Pid1State(unittest.TestCase):
    def test_the_freeze_of_2026_11_14_is_frozen(self):
        code, line = pid1("3 do_wait")
        self.assertEqual(code, 3)
        self.assertTrue(line.startswith("frozen: "), line)

    def test_a_live_systemd_is_ok(self):
        code, line = pid1("162 ep_poll")
        self.assertEqual((code, line.split(":")[0]), (0, "ok"))

    def test_a_live_systemd_running_its_generators_is_ok(self):
        # waitid for a moment, with every file of its own still open
        self.assertEqual(pid1("150 do_wait")[0], 0)

    def test_few_files_but_not_in_waitid_is_ok(self):
        self.assertEqual(pid1("5 ep_poll")[0], 0)

    def test_a_guest_that_does_not_answer_is_unknown_never_frozen(self):
        for answer in ("", "ssh: connect to host 127.0.0.1 port 64698: Connection refused"):
            code, line = pid1(answer)
            self.assertEqual(code, 1, answer)
            self.assertTrue(line.startswith("unknown: "), line)

    def test_an_engine_that_is_not_running_is_unknown(self):
        code, line = pid1("3 do_wait", running=False)
        self.assertEqual(code, 1)
        self.assertIn("not running", line)

    def test_the_guest_is_asked_from_slash_under_a_limit(self):
        # `limactl shell` cd's to the caller's folder (the home mount, whose stall began the freeze) unless told
        body = cut("pid1_state")
        self.assertIn("lima shell --workdir / ", body)
        self.assertIn("sudo timeout ", body)

    def test_a_live_systemd_over_a_share_that_answers_is_ok(self):
        code, line = pid1("162 ep_poll 3")
        self.assertEqual((code, line.split(":")[0]), (0, "ok"))
        self.assertIn("3 tasks", line)

    def test_the_stall_of_2026_11_27_is_stalled(self):
        code, line = pid1("158 ep_poll 2338")
        self.assertEqual(code, 4, line)
        self.assertTrue(line.startswith("stalled: 2338 tasks"), line)

    def test_the_threshold(self):
        self.assertEqual(pid1("158 ep_poll %d" % (STALL_AT - 1))[0], 0)
        self.assertEqual(pid1("158 ep_poll %d" % STALL_AT)[0], 4)

    def test_frozen_wins_over_stalled(self):
        # the freeze of 11-14 began during a stall: the boot is what both need, and «frozen» is what recover boots
        self.assertEqual(pid1("3 do_wait 2338")[0], 3)

    def test_a_count_the_guest_did_not_give_is_never_stalled(self):
        for answer in ("160 ep_poll", "160 ep_poll many"):
            code, line = pid1(answer)
            self.assertEqual((code, line.split(":")[0]), (0, "ok"), answer)


class Probe(unittest.TestCase):
    """The probe pid1_state hands the guest — the real text, as `lima` gets it — run under sh against a fake /proc."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="pid1-probe-"))
        self.proc = self.tmp / "proc"
        (self.proc / "1" / "fd").mkdir(parents=True)
        for i in range(160):
            (self.proc / "1" / "fd" / str(i)).write_text("")
        (self.proc / "1" / "stat").write_text("1 (systemd) S 0 1 1\n")
        (self.proc / "1" / "wchan").write_text("ep_poll")   # the kernel writes no newline

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def task(self, pid, comm, st, wchan):
        d = self.proc / str(pid)
        d.mkdir()
        if st is not None:
            (d / "stat").write_text("%d (%s) %s 1 %d %d 0 -1\n" % (pid, comm, st, pid, pid))
        if wchan is not None:
            (d / "wchan").write_text(wchan)

    def run_probe(self):
        script = "\n".join([
            "set -euo pipefail",
            "INSTANCE=bbox",
            assignment("SHARE_STALL_TASKS"),
            "state() { echo Running; }",
            'lima() { printf "%s\\n" "$@" > "$T/argv"; while [ "$1" != -c ]; do shift; done; sh -c "${2//\\/proc/$P}"; }',
            cut("pid1_state"),
            "pid1_state",
        ])
        env = dict(os.environ, T=str(self.tmp), P=str(self.proc))
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30, env=env)
        return p.returncode, p.stdout.strip()

    def test_only_tasks_in_d_in_a_fuse_wait_count(self):
        pid = 100
        for _ in range(STALL_AT - 1):                       # the stall's own: `sh` of the probes, in the FUSE wait
            self.task(pid, "sh", "D", "request_wait_answer")
            pid += 1
        self.task(pid, "find", "D", "fuse_lookup_name")     # a wait the kernel names by its fuse_ function
        self.task(pid + 1, "python3", "D", "io_schedule")   # D, but on the guest's own disk
        self.task(pid + 2, "sh", "S", "request_wait_answer")   # still in the interruptible part of the wait
        self.task(pid + 3, "a) D (b", "S", "fuse_dev_do_read")  # a name that holds «) D »: the state is after the LAST «) »
        self.task(pid + 4, "gone", None, None)              # exited between the walk and the read
        self.task(pid + 5, "nowchan", "D", None)
        code, line = self.run_probe()
        self.assertEqual(code, 4, line)
        self.assertTrue(line.startswith("stalled: %d tasks" % STALL_AT), line)
        self.assertIn("160 open files", line)

    def test_a_share_that_answers(self):
        self.task(100, "sh", "D", "request_wait_answer")
        self.task(101, "sh", "S", "ep_poll")
        code, line = self.run_probe()
        self.assertEqual(code, 0, line)
        self.assertIn("1 tasks wait on the home share", line)

    def test_one_call_from_slash_under_the_limit(self):
        self.run_probe()
        args, _ = guest_text(self.tmp / "argv")
        self.assertEqual(args[:11], ["shell", "--workdir", "/", "bbox", "sudo", "timeout", "-k", "5", "20", "sh", "-c"])

    def test_it_reads_proc_only(self):
        # a stat or a walk of the share would hang on it, and join the pile it counts
        self.run_probe()
        _, probe = guest_text(self.tmp / "argv")
        paths = re.findall(r"(?<![\w$}])/[\w./\[\]*-]+", probe)
        self.assertIn("/proc/[0-9]*", paths)
        self.assertEqual([p for p in paths if not p.startswith("/proc/") and p != "/dev/null"], [], probe)


class CmdFreeze(unittest.TestCase):
    """engine.sh cmd_freeze_for_recovery with the guest a stub that writes down what it was handed."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="cmd-freeze-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_freeze(self, answers, guest_says="sent"):
        """answers: pid1_state's (status, line) in the order it is asked → (exit, stdout, calls)."""
        for f in ("n", "calls", "argv"):
            (self.tmp / f).unlink(missing_ok=True)
        (self.tmp / "answers").write_text("".join("%d|%s\n" % a for a in answers), encoding="utf-8")
        (self.tmp / "guest-says").write_text(guest_says, encoding="utf-8")
        script = "\n".join([
            "set -euo pipefail",
            "T=%s; INSTANCE=bbox; LIMACTL=limactl; c0=; cy=" % json.dumps(str(self.tmp)),
            'say() { echo "say: $*"; }',
            'ok() { echo "ok: $*"; }',
            'die() { echo "die: $*"; exit 1; }',
            'ensure_runtime() { :; }',
            'sleep() { :; }',
            'pid1_state() { local k; k=$(cat "$T/n" 2>/dev/null || echo 0); echo $((k + 1)) > "$T/n"; '
            'local a; a="$(sed -n "$((k + 1))p" "$T/answers")"; echo "${a#*|}"; return "${a%%|*}"; }',
            'lima() { echo "lima $*" >> "$T/calls"; printf "%s\\n" "$@" > "$T/argv"; cat "$T/guest-says"; }',
            cut("cmd_freeze_for_recovery"),
            "cmd_freeze_for_recovery < /dev/null",
        ])
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=30)
        calls = (self.tmp / "calls").read_text().splitlines() if (self.tmp / "calls").exists() else []
        return p.returncode, p.stdout, calls

    def asked(self):
        return int((self.tmp / "n").read_text()) if (self.tmp / "n").exists() else 0

    def test_a_stalled_engine_is_frozen_from_slash_under_a_limit(self):
        code, out, calls = self.run_freeze([(4, "stalled: 2338 tasks"), (3, "frozen: 3 open files, do_wait")])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1, calls)
        args, text = guest_text(self.tmp / "argv")
        self.assertEqual(args[:11], ["shell", "--workdir", "/", "bbox", "sudo", "timeout", "-k", "5", "20", "sh", "-c"])
        self.assertIn("kill -ABRT 1", text)
        self.assertIn("recover", out.strip().splitlines()[-1])

    def test_a_live_engine_is_left_alone(self):
        code, out, calls = self.run_freeze([(0, "ok: 162 open files; 2 tasks wait on the home share")])
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to freeze", out)
        self.assertEqual(calls, [])

    def test_an_unreadable_engine_is_left_alone(self):
        code, out, calls = self.run_freeze([(1, "unknown: the guest did not answer")])
        self.assertEqual(code, 1, out)
        self.assertIn("nothing done", out)
        self.assertEqual(calls, [])

    def test_a_frozen_engine_is_not_signalled_again(self):
        code, out, calls = self.run_freeze([(3, "frozen: 3 open files")])
        self.assertEqual(code, 0, out)
        self.assertIn("already frozen", out)
        self.assertEqual(calls, [])

    def test_a_guest_that_refuses_is_said(self):
        code, out, calls = self.run_freeze([(4, "stalled: x"), (3, "frozen: x")], guest_says="refused")
        self.assertEqual(code, 1, out)
        self.assertIn("reboot", out)
        self.assertEqual(self.asked(), 1, "no look after a signal that was not sent")

    def test_a_signal_that_did_not_freeze_is_said(self):
        code, out, _ = self.run_freeze([(4, "stalled: x"), (0, "ok: 160 open files")])
        self.assertEqual(code, 1, out)
        self.assertIn("does not read frozen", out)

    def guard(self, conf=None, dropin=None, cmdline="BOOT_IMAGE=/vmlinuz root=LABEL=cloudimg-rootfs ro console=tty1"):
        """The guest's script, run under sh with its files in a fake root and the signal taken out → what it says."""
        self.run_freeze([(4, "stalled: x"), (3, "frozen: x")])
        _, text = guest_text(self.tmp / "argv")
        root = self.tmp / "root"
        shutil.rmtree(root, ignore_errors=True)
        (root / "proc").mkdir(parents=True)
        (root / "proc" / "cmdline").write_text(cmdline + "\n")
        (root / "etc" / "systemd" / "system.conf.d").mkdir(parents=True)
        if conf is not None:
            (root / "etc" / "systemd" / "system.conf").write_text(conf)
        if dropin is not None:
            (root / "etc" / "systemd" / "system.conf.d" / "50-crash.conf").write_text("[Manager]\n" + dropin + "\n")
        safe = re.sub(r"(/proc/|/etc/systemd|/run/systemd|/usr/lib/systemd)", lambda m: str(root) + m.group(1),
                      text.replace("kill -ABRT 1", "true"))
        self.assertNotIn("kill", safe)   # a test never signals anything
        p = subprocess.run(["sh", "-c", safe], capture_output=True, text=True, timeout=10)
        return p.stdout.strip()

    def test_the_guard_lets_the_default_systemd_freeze(self):
        self.assertEqual(self.guard(), "sent")
        self.assertEqual(self.guard(conf="[Manager]\n#CrashReboot=no\n#CrashShell=no\n"), "sent")
        self.assertEqual(self.guard(dropin="CrashReboot=no\nCrashShell=false"), "sent")
        self.assertEqual(self.guard(dropin="CrashAction=freeze"), "sent")

    def test_the_guard_refuses_a_systemd_that_reboots_on_a_crash(self):
        # a guest that reboots ends the VM, and nothing starts the engine again (prep §2)
        self.assertEqual(self.guard(conf="[Manager]\nCrashReboot=yes\n"), "refused")
        self.assertEqual(self.guard(dropin="CrashAction=reboot"), "refused")
        self.assertEqual(self.guard(dropin="  crashshell = 1"), "refused")
        self.assertEqual(self.guard(cmdline="root=LABEL=cloudimg-rootfs systemd.crash_reboot=1"), "refused")


class CmdRecover(unittest.TestCase):
    """engine.sh cmd_recover with every engine-facing call a stub that only writes down that it was called."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="cmd-recover-"))
        (self.tmp / "repo").mkdir()
        (self.tmp / "home").mkdir()
        self.other = None

    def tearDown(self):
        if self.other is not None:
            self.other.kill()
            self.other.wait()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def another_recovery(self):
        """A live process whose command line is an engine.sh, as a running recovery's is."""
        (self.tmp / "engine.sh").write_text("sleep 30\n", encoding="utf-8")
        self.other = subprocess.Popen([BASH, str(self.tmp / "engine.sh")])
        return self.other.pid

    def run_recover(self, answers, *args, running_pid=None):
        """answers: pid1_state's (status, line) in the order it is asked → (exit, stdout, calls)."""
        (self.tmp / "answers").write_text("".join("%d|%s\n" % a for a in answers), encoding="utf-8")
        if running_pid is not None:
            (self.tmp / "home" / "engine-recover.pid").write_text("%d\n" % running_pid, encoding="utf-8")
        t = str(self.tmp)
        script = "\n".join([
            "set -euo pipefail",
            "T=%s; INSTANCE=bbox; LIMACTL=limactl; REPO_ROOT=$T/repo; BBOX_MACOS_HOME=$T/home; c0=; cy=" % json.dumps(t),
            'RECOVER_PID="${BBOX_MACOS_HOME}/engine-recover.pid"',
            'say() { echo "say: $*"; }',
            'ok() { echo "ok: $*"; }',
            'die() { echo "die: $*"; exit 1; }',
            'ensure_runtime() { :; }',
            'pid1_state() { local k; k=$(cat "$T/n" 2>/dev/null || echo 0); echo $((k + 1)) > "$T/n"; '
            'local a; a="$(sed -n "$((k + 1))p" "$T/answers")"; echo "${a#*|}"; return "${a%%|*}"; }',
            'lima() { echo "lima $*" >> "$T/calls"; cat > /dev/null; }',
            'power_agent_stop() { echo power_agent_stop >> "$T/calls"; }',
            'lan_door_stop() { echo lan_door_stop >> "$T/calls"; }',
            'cmd_start() { echo cmd_start >> "$T/calls"; }',
            'power_agent_start() { echo power_agent_start >> "$T/calls"; }',
            'lan_door_start() { :; }',
            'console_door_start() { :; }',
            cut("recover_stamp"),
            cut("recover_lock"),
            cut("cmd_recover"),
            "cmd_recover %s < /dev/null" % " ".join(args),
        ])
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
        calls = (self.tmp / "calls").read_text().splitlines() if (self.tmp / "calls").exists() else []
        return p.returncode, p.stdout, calls

    def stamp(self):
        f = self.tmp / "repo" / "data" / "power" / "engine-recover.json"
        return json.loads(f.read_text()) if f.exists() else None

    def test_a_live_engine_is_left_alone(self):
        code, out, calls = self.run_recover([(0, "ok: 162 open files")])
        self.assertEqual(code, 0, out)
        self.assertIn("nothing to recover", out)
        self.assertFalse([c for c in calls if c.startswith("lima")], calls)
        self.assertIsNone(self.stamp())

    def test_an_unreadable_engine_is_left_alone(self):
        code, out, calls = self.run_recover([(1, "unknown: the guest did not answer")])
        self.assertEqual(code, 1, out)
        self.assertIn("nothing done", out)
        self.assertFalse([c for c in calls if c.startswith("lima")], calls)
        self.assertIsNone(self.stamp())

    def test_a_frozen_engine_is_booted_gently(self):
        code, out, calls = self.run_recover([(3, "frozen: 3 open files, do_wait"), (0, "ok: 160 open files")])
        self.assertEqual(code, 0, out)
        shell = [c for c in calls if c.startswith("lima shell")]
        self.assertTrue(shell and "--workdir /" in shell[0], calls)
        self.assertLess(calls.index(shell[0]), calls.index("lima stop --force bbox"))
        self.assertLess(calls.index("power_agent_stop"), calls.index("lima stop --force bbox"))
        self.assertLess(calls.index("lima stop --force bbox"), calls.index("cmd_start"))
        self.assertEqual(self.stamp()["why"], "frozen: 3 open files, do_wait")
        self.assertFalse((self.tmp / "home" / "engine-recover.pid").exists(), "the lock is freed")
        self.assertIn("power_agent_start", calls, "the host helpers are brought back whatever happened")

    def test_a_stalled_engine_is_left_alone_and_the_freeze_is_named(self):
        code, out, calls = self.run_recover([(4, "stalled: 2338 tasks in the guest wait in state D on its home share")])
        self.assertEqual(code, 1, out)
        self.assertIn("freeze-for-recovery", out)
        self.assertFalse([c for c in calls if c.startswith("lima")], calls)
        self.assertIsNone(self.stamp())

    def test_force_stops_a_live_engine_the_ordinary_way(self):
        code, out, calls = self.run_recover([(0, "ok: 162"), (0, "ok: 160")], "--force")
        self.assertEqual(code, 0, out)
        self.assertIn("lima stop bbox", calls)
        self.assertFalse([c for c in calls if c.startswith("lima shell")], "no SIGTERM to a dockerd systemd restarts")
        self.assertTrue(self.stamp()["why"].startswith("forced: "))

    def test_force_on_an_unreadable_engine_is_the_ordinary_stop_too(self):
        # alive but slow is possible, and a live systemd would restart a SIGTERMed dockerd under the cut
        code, out, calls = self.run_recover([(1, "unknown: the guest did not answer"), (0, "ok: 160")], "--force")
        self.assertEqual(code, 0, out)
        self.assertIn("lima stop bbox", calls)
        self.assertFalse([c for c in calls if c.startswith("lima shell")], calls)

    def test_no_stop_without_the_stamp(self):
        (self.tmp / "repo" / "data").write_text("a file where the folder should be", encoding="utf-8")
        code, out, calls = self.run_recover([(3, "frozen: x"), (0, "ok: 160")])
        self.assertEqual(code, 1, out)
        self.assertIn("not stopping the engine", out)
        self.assertFalse([c for c in calls if c.startswith("lima stop")], calls)
        self.assertNotIn("cmd_start", calls)

    def test_one_recovery_at_a_time(self):
        code, out, calls = self.run_recover([(3, "frozen: x"), (0, "ok: 160")], running_pid=self.another_recovery())
        self.assertEqual(code, 1, out)
        self.assertIn("already running", out)
        self.assertEqual(calls, [])
        self.assertEqual((self.tmp / "home" / "engine-recover.pid").read_text().strip(), str(self.other.pid),
                         "the other recovery's lock is left as it is")

    def test_a_lock_left_by_a_killed_recovery_is_taken_over(self):
        # a live pid that is not an engine.sh: the system reused it after the lock's owner was killed
        code, out, calls = self.run_recover([(3, "frozen: x"), (0, "ok: 160")], running_pid=os.getpid())
        self.assertEqual(code, 0, out)
        self.assertIn("lima stop --force bbox", calls)
        self.assertFalse((self.tmp / "home" / "engine-recover.pid").exists())


class StartLinkStack(unittest.TestCase):
    """The guest-side script of engine.sh start_link_stack, run against a docker stub that answers from a table."""

    DOCKER = r'''
docker() {
  local cmd="$1"; shift
  case "${cmd}" in
    ps)
      local all=0 ids=0 status="" svc="" proj="" oneoff=""
      while [ $# -gt 0 ]; do
        case "$1" in
          -a) all=1 ;; -q) ids=1 ;; -aq) all=1; ids=1 ;;
          --filter) shift; case "$1" in
              status=*) status="${1#status=}" ;;
              label=com.docker.compose.service=*) svc="${1#label=com.docker.compose.service=}" ;;
              label=com.docker.compose.project=*) proj="${1#label=com.docker.compose.project=}" ;;
              label=com.docker.compose.oneoff=*) oneoff="${1#label=com.docker.compose.oneoff=}" ;;
            esac ;;
          --format) shift ;;
        esac
        shift
      done
      while read -r id st pr sv oo; do
        [ "${all}" = 1 ] || [ "${st}" = running ] || continue
        [ -z "${status}" ] || [ "${st}" = "${status}" ] || continue
        [ -z "${svc}" ] || [ "${sv}" = "${svc}" ] || continue
        [ -z "${proj}" ] || [ "${pr}" = "${proj}" ] || continue
        [ -z "${oneoff}" ] || [ "${oo}" = "${oneoff}" ] || continue
        if [ "${ids}" = 1 ]; then echo "${id}"; else echo "${pr}"; fi
      done < "$T/containers" ;;
    inspect) echo "/${3}" ;;
    start) echo "$1" >> "$T/started" ;;
  esac
}
'''

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="link-stack-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def started(self, table):
        """table: «id state project service oneoff» lines → the ids the script started, in order."""
        (self.tmp / "containers").write_text("\n".join(table) + "\n", encoding="utf-8")
        body = re.search(r"<<'SH' \|\| true\n(.*?)\nSH\n", cut("start_link_stack"), re.S).group(1)
        script = "T=%s\n%s\n%s\n" % (json.dumps(str(self.tmp)), self.DOCKER, body)
        p = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        f = self.tmp / "started"
        return f.read_text().split() if f.exists() else []

    def test_the_door_of_this_office_only(self):
        self.assertEqual(self.started([
            "ext running office dgo-extend False",
            "carry created office dgo-carry False",
            "net created office dgo-net False",
            "link created office dgo-link False",
            "n8nw created office n8n-worker-1 False",          # created and kept off on purpose
            "othernet created other dgo-net False",            # another project's door
            "oneoff created office dgo-net True",              # a `compose run`
            "stopped exited office dgo-link False",            # stopped is somebody's decision
        ]), ["net", "link", "carry"])

    def test_a_link_plane_recreated_with_the_door_comes_up_first(self):
        # a `dgo run` during the freeze recreated dgo-extend too: it is «created» like the door
        self.assertEqual(self.started([
            "net created office dgo-net False",
            "ext created office dgo-extend False",
            "link created office dgo-link False",
        ]), ["ext", "net", "link"])

    def test_no_link_plane_no_start(self):
        self.assertEqual(self.started(["net created office dgo-net False"]), [])


class AgentRecovers(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="engine-recover-"))
        self.fake = self.tmp / "engine.sh"
        # the fake recover does what the real one does with the stamp, then stays a moment
        self.fake.write_text("\n".join([
            "#!/bin/bash",
            'case "$1" in',
            '  health) cat "${FAKE_DIR}/answer"; exit "$(cat "${FAKE_DIR}/code")" ;;',
            '  recover)',
            '    mkdir -p "${FAKE_DIR}/data/power"',
            '    printf \'{"started_at": %s, "pid": %s}\\n\' "$(date +%s)" "$$" > "${FAKE_DIR}/data/power/engine-recover.json"',
            '    echo "recover $$" >> "${FAKE_DIR}/recovered"',
            '    sleep "${FAKE_RECOVER_S:-0}" ;;',
            '  freeze-for-recovery)',
            '    echo "freeze $$" >> "${FAKE_DIR}/froze"',
            '    echo "[dgo engine] freezing the guest\'s systemd for the recovery (kill -ABRT 1)"',
            '    echo "  ok   frozen: 3 open files, do_wait — dgo engine recover boots it" ;;',
            "esac",
        ]) + "\n", encoding="utf-8")
        os.environ["FAKE_DIR"] = str(self.tmp)
        os.environ["BBOX_ENGINE_SH"] = str(self.fake)
        spec = importlib.util.spec_from_file_location("power_agent_under_test", AGENT_PY)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        self.mod.ENGINE_CHECK_S = 0
        self.agent = self.mod.Agent(self.tmp, 0, 15)
        self.policy = self.mod.load_policy(self.tmp / "no-policy.json")

    def tearDown(self):
        for k in ("BBOX_ENGINE_SH", "FAKE_DIR", "FAKE_RECOVER_S"):
            os.environ.pop(k, None)
        if self.agent.recovering is not None:
            self.agent.recovering.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def answer(self, line, code):
        (self.tmp / "answer").write_text(line + "\n", encoding="utf-8")
        (self.tmp / "code").write_text(str(code), encoding="utf-8")

    def check(self, line, code, policy=None):
        self.answer(line, code)
        self.agent.notes = []
        return self.agent.check_engine(policy or self.policy, time.time())

    def recoveries(self, wait=3.0):
        f = self.tmp / "recovered"
        end = time.time() + wait
        while time.time() < end and not f.exists():
            time.sleep(0.05)
        time.sleep(0.2)
        return f.read_text().count("recover") if f.exists() else 0

    def test_the_fake_engine_is_the_one_asked(self):
        self.assertEqual(self.mod.ENGINE_SH, str(self.fake))

    def test_default_policy_recovers(self):
        self.assertEqual(self.policy["engine_recover"], "auto")

    def test_one_frozen_check_waits_two_recover_once(self):
        frozen = "frozen: the guest's systemd (PID 1) holds 3 open files and waits in do_wait"
        self.assertEqual(self.check(frozen, 3)["frozen_checks"], 1)
        self.assertEqual(self.recoveries(wait=0.5), 0)
        self.check(frozen, 3)
        self.assertEqual(self.recoveries(), 1)
        self.assertTrue(any("recovering" in n for n in self.agent.notes), self.agent.notes)
        self.agent.recovering.wait(timeout=10)
        # frozen again within the gap of the stamp the recovery wrote: said, not looped on
        status = self.check(frozen, 3)
        self.assertEqual(self.recoveries(wait=0.5), 1)
        self.assertTrue(any("not recovering in a loop" in n for n in self.agent.notes), self.agent.notes)
        self.assertEqual(status["last_recover"]["pid"], self.agent.recovering.pid)

    def test_the_recovery_runs_in_a_session_of_its_own(self):
        os.environ["FAKE_RECOVER_S"] = "2"
        self.check("frozen: x", 3)
        self.check("frozen: x", 3)
        child = self.agent.recovering
        self.assertIsNotNone(child)
        self.assertEqual(os.getsid(child.pid), child.pid)
        self.assertNotEqual(os.getsid(child.pid), os.getsid(0))

    def test_no_second_recovery_while_one_runs(self):
        os.environ["FAKE_RECOVER_S"] = "2"
        self.check("frozen: x", 3)
        self.check("frozen: x", 3)
        self.assertEqual(self.recoveries(), 1)
        self.check("frozen: x", 3)
        self.assertTrue(any("under way" in n for n in self.agent.notes), self.agent.notes)
        self.agent.recovering.wait(timeout=10)
        self.assertEqual(self.recoveries(wait=0.3), 1)

    def test_a_live_answer_starts_the_count_again(self):
        self.check("frozen: x", 3)
        self.assertEqual(self.check("ok: the guest's systemd holds 162 open files and waits in ep_poll", 0)["frozen_checks"], 0)
        self.check("frozen: x", 3)
        self.assertEqual(self.recoveries(wait=0.5), 0)

    def test_unknown_never_counts_as_frozen(self):
        for _ in range(3):
            self.assertEqual(self.check("unknown: the guest did not answer", 1)["frozen_checks"], 0)
        self.assertEqual(self.recoveries(wait=0.5), 0)

    def test_policy_off_only_says_it(self):
        off = dict(self.policy, engine_recover="off")
        self.check("frozen: x", 3, off)
        self.check("frozen: x", 3, off)
        self.assertEqual(self.recoveries(wait=0.5), 0)
        self.assertTrue(any("engine_recover is off" in n for n in self.agent.notes), self.agent.notes)

    def test_a_stored_policy_turns_it_off(self):
        (self.tmp / "policy.json").write_text(json.dumps({"engine_recover": "off"}), encoding="utf-8")
        self.assertEqual(self.mod.load_policy(self.tmp / "policy.json")["engine_recover"], "off")
        (self.tmp / "policy.json").write_text(json.dumps({"engine_recover": "maybe"}), encoding="utf-8")
        self.assertEqual(self.mod.load_policy(self.tmp / "policy.json")["engine_recover"], "auto")

    STALLED = ("stalled: 2338 tasks in the guest wait in state D on its home share (FUSE/virtiofs) while its systemd "
               "lives (158 open files, waits in ep_poll)")

    def freezes(self):
        f = self.tmp / "froze"
        return f.read_text().count("freeze") if f.exists() else 0

    def stamp(self, name, started_at):
        (self.tmp / "data" / "power").mkdir(parents=True, exist_ok=True)
        (self.tmp / "data" / "power" / name).write_text(json.dumps({"started_at": int(started_at)}), encoding="utf-8")

    def test_ok_never_freezes(self):
        for _ in range(3):
            status = self.check("ok: the guest's systemd holds 162 open files and waits in ep_poll; 2 tasks wait on "
                                "the home share", 0)
            self.assertEqual(status["stalled_checks"], 0)
        self.assertEqual(self.freezes(), 0)

    def test_one_stalled_check_waits_two_freeze_once(self):
        self.assertEqual(self.check(self.STALLED, 4)["stalled_checks"], 1)
        self.assertEqual(self.freezes(), 0)
        status = self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 1)
        self.assertTrue(any("freezing its systemd" in n for n in self.agent.notes), self.agent.notes)
        self.assertEqual(status["last_freeze"]["why"], self.STALLED)
        log = (self.tmp / "data" / "power" / "engine-recover.log").read_text(encoding="utf-8")
        self.assertIn(self.STALLED, log)
        self.assertIn("kill -ABRT 1", log, "the verb's own words are in the recovery's log")
        # still stalled at the next checks: said, never looped on, and a stall alone never boots the engine
        for _ in range(2):
            status = self.check(self.STALLED, 4)
            self.assertEqual(status["frozen_checks"], 0)
        self.assertEqual(self.freezes(), 1)
        self.assertTrue(any("not freezing in a loop" in n for n in self.agent.notes), self.agent.notes)
        self.assertEqual(self.recoveries(wait=0.3), 0)

    def test_the_frozen_path_recovers_after_the_freeze(self):
        self.check(self.STALLED, 4)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 1)
        frozen = "frozen: the guest's systemd (PID 1) holds 3 open files and waits in do_wait"
        self.assertEqual(self.check(frozen, 3)["stalled_checks"], 0)
        self.assertEqual(self.recoveries(wait=0.3), 0)
        self.check(frozen, 3)
        self.assertEqual(self.recoveries(), 1)

    def test_a_live_answer_starts_the_stalled_count_again(self):
        self.check(self.STALLED, 4)
        self.assertEqual(self.check("ok: 162 open files; 3 tasks wait on the home share", 0)["stalled_checks"], 0)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 0)

    def test_policy_off_only_says_a_stall(self):
        off = dict(self.policy, engine_recover="off")
        self.check(self.STALLED, 4, off)
        self.check(self.STALLED, 4, off)
        self.assertEqual(self.freezes(), 0)
        self.assertTrue(any("engine_recover is off" in n for n in self.agent.notes), self.agent.notes)
        self.assertFalse((self.tmp / "data" / "power" / "engine-freeze.json").exists())

    def test_the_gap_holds_a_second_freeze_across_agents(self):
        # the stamp is on the host's disk: the agent a recovery restarts reads it too
        self.stamp("engine-freeze.json", time.time() - 3600)
        self.check(self.STALLED, 4)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 0)
        self.assertTrue(any("not freezing in a loop" in n for n in self.agent.notes), self.agent.notes)
        self.stamp("engine-freeze.json", time.time() - self.mod.ENGINE_RECOVER_GAP_S - 60)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 1)

    def test_no_freeze_that_no_recovery_would_follow(self):
        # a frozen AND stalled engine is worse than a stalled one: the recovery's own gap holds the freeze too
        self.stamp("engine-recover.json", time.time() - 3600)
        self.check(self.STALLED, 4)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 0)
        self.assertTrue(any("no recovery would follow" in n for n in self.agent.notes), self.agent.notes)

    def test_no_freeze_without_its_stamp(self):
        (self.tmp / "data").mkdir()
        (self.tmp / "data" / "power").write_text("a file where the folder should be", encoding="utf-8")
        self.check(self.STALLED, 4)
        self.check(self.STALLED, 4)
        self.assertEqual(self.freezes(), 0)
        self.assertTrue(any("without it" in n for n in self.agent.notes), self.agent.notes)

    def test_a_check_that_hangs_leaves_nothing_behind(self):
        # the whole process group goes at the limit, not only bash (limactl and ssh held guest sessions: DGO-1783)
        hang = self.tmp / "hang.sh"
        hang.write_text('#!/bin/bash\nsleep 30 &\necho "$!" > "%s/child"\nwait\n' % self.tmp, encoding="utf-8")
        t0 = time.time()
        code, out = self.mod.run_group(["/bin/bash", str(hang)], timeout=1)
        self.assertEqual(code, 1)
        self.assertLess(time.time() - t0, 10)
        child = int((self.tmp / "child").read_text())
        time.sleep(0.2)
        self.assertFalse(self.mod.pid_alive(child), "the grandchild was killed with its group")


#: What this suite tests, for the CI's «changed since the last green» (scripts/ci/since_green.py): 55 s of G72's one
#: `scripts/` worker on batches 114 and 115. Its bash runs functions read out of engine.sh, against a throwaway repo,
#: and the agent is loaded by its path (it reads only its sibling engine.sh, or the stub a case names).
SUBJECTS = ("packaging/macos/engine.sh", "packaging/macos/power-agent.py", "scripts/test_engine_recover.py")

if __name__ == "__main__":
    _spec = importlib.util.spec_from_file_location("since_green", REPO / "scripts" / "ci" / "since_green.py")
    since_green = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(since_green)
    since_green.or_not_run(REPO, SUBJECTS)
    unittest.main(verbosity=2)
