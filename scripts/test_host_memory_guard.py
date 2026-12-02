#!/usr/bin/env python3
"""host-memory-guard declares earlyoom from the office's .env; its check says drift when the host runs something
else; and its apply never leaves a guard running on arguments nobody declared (DGO-2198).

    python3 scripts/test_host_memory_guard.py

The real script runs on a PATH that holds nothing but stubs and the few real tools it calls (awk, sed, cp …), so a
machine's own earlyoom, systemctl or apt-get can never answer. `systemctl` is a stub with a state: enable, disable
and restart change what is-enabled, is-active and the guard's /proc cmdline say, and a start reads the arguments
file as systemd would. `apt-get install` puts an earlyoom on the PATH and starts its unit, as the package does.
`earlyoom --dryrun` runs until `timeout` ends it, or refuses when EARLYOOM_REFUSES is set — an earlyoom older than
1.8. HOST_MEMORY_GUARD_PROC and HOST_MEMORY_GUARD_SYSROOT stand for /proc and /. It needs no root, no network, no
systemd and no Linux. HOST_MEMORY_GUARD_SCRIPT points it at another copy of the script, which is how a mutant is
run.
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.environ.get("HOST_MEMORY_GUARD_SCRIPT") or os.path.join(HERE, "ops", "host-memory-guard.sh")
BASH = shutil.which("bash")

NEVER = "(^|/)(sshd|dockerd|containerd|containerd-shim|systemd|systemd-journal|traefik|postgres)$"
DEFAULT_ARGS = ["-m", "5", "-r", "3600", "-p", "--sort-by-rss", "--ignore", NEVER]
DEFAULT_LINE = f"EARLYOOM_ARGS=\"-m 5 -r 3600 -p --sort-by-rss --ignore '{NEVER}'\""
PID = "4242"
BANNER = "2026-11-24T16:42:00+00:00 srv earlyoom[1]: sending SIGTERM when mem avail <=  5.00% and swap free <= 10.00%,\n"
KILL = '2026-11-24T17:00:00+00:00 srv earlyoom[1]: sending SIGTERM to process 77 uid 0 "big": oom_score 700, VmRSS 900 MiB\n'

# the real tools the script calls; everything else on its PATH is a stub
REAL = ("awk", "sed", "tr", "cmp", "tail", "head", "grep", "mkdir", "cp", "mv", "rm", "chmod", "date", "find", "sort",
        "install", "readlink", "dirname", "cat", "sleep")

SYSTEMCTL = r'''#!/usr/bin/env python3
import os, shlex, sys
a = sys.argv[1:]
state = os.environ["UNIT_STATE_DIR"]
with open(os.path.join(state, "log"), "a") as f:
    f.write("systemctl " + " ".join(a) + "\n")
def get(k, d):
    try:
        return open(os.path.join(state, k)).read().strip()
    except OSError:
        return d
def put(k, v):
    with open(os.path.join(state, k), "w") as f:
        f.write(v + "\n")
def start():   # as systemd does: the unit's process runs on what the arguments file holds NOW
    put("active", "active")
    args = []
    try:
        for line in open(os.environ["STUB_ARGS_FILE"]):
            if line.startswith("EARLYOOM_ARGS="):
                args = shlex.split(shlex.split(line.split("=", 1)[1])[0])
    except OSError:
        pass
    with open(os.path.join(state, "log"), "a") as f:
        f.write("started on: " + " ".join(args) + "\n")
    d = os.path.join(os.environ["HOST_MEMORY_GUARD_PROC"], "%s")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "cmdline"), "wb") as f:
        f.write(b"\0".join(x.encode() for x in ["/usr/bin/earlyoom"] + args) + b"\0")
cmd = a[0] if a else ""
if cmd == "is-enabled":
    print(get("enabled", "disabled"))
elif cmd == "is-active":
    print(get("active", "inactive"))
elif cmd == "show":
    print("%s" if get("active", "inactive") == "active" else "0")
elif cmd == "enable":
    put("enabled", "enabled")
    if "--now" in a:
        start()
elif cmd == "disable":
    put("enabled", "disabled")
    if "--now" in a:
        put("active", "inactive")
elif cmd in ("restart", "start"):
    start()
elif cmd == "stop":
    put("active", "inactive")
''' % (PID, PID)

STUBS = {
    "id": '#!/bin/sh\n[ "$1" = -u ] && { echo "${FAKE_UID:-0}"; exit 0; }\nexit 0\n',
    "systemctl": SYSTEMCTL,
    "journalctl": '#!/bin/sh\n[ -n "${JOURNAL_FIXTURE:-}" ] && cat "${JOURNAL_FIXTURE}"\nexit 0\n',
    # the seconds asked for are dropped: the stub ends the command after a fraction of one, and says 124 as timeout does
    "timeout": '''#!/bin/sh
shift
"$@" & pid=$!
( sleep "${STUB_TIMEOUT_S:-0.3}"; kill "$pid" 2>/dev/null ) & k=$!
wait "$pid"; rc=$?
kill "$k" 2>/dev/null
[ "$rc" -gt 128 ] && exit 124
exit "$rc"
''',
    "apt-get": '''#!/bin/sh
echo "apt-get $*" >> "${UNIT_STATE_DIR}/log"
case " $* " in *" install "*)
  [ -n "${APT_PROVIDES:-}" ] || exit 100
  cp "${APT_PROVIDES}" "${STUB_BIN}/earlyoom"; chmod +x "${STUB_BIN}/earlyoom"
  systemctl enable --now earlyoom.service ;;
esac
exit 0
''',
}
EARLYOOM = '''#!/bin/sh
case " $* " in *" -v "*) echo "earlyoom v0.0-stub"; exit 0 ;; esac
if [ -n "${EARLYOOM_REFUSES:-}" ]; then echo "earlyoom: unrecognized option '--sort-by-rss'" >&2; exit 1; fi
case " $* " in *" --dryrun "*)
  echo "sending SIGTERM when mem avail <= 100.00% and swap free <= 100.00%,"
  echo 'sending SIGKILL to process 77 uid 0 "big": oom_score 700, VmRSS 900 MiB, cmdline "/usr/bin/big"'
  exec sleep 30 ;;
esac
exit 0
'''


def read(path, mode="r"):
    with open(path, mode) as f:
        return f.read()


def executable(path, body):
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class MemoryGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="host-memory-guard-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.bin = os.path.join(self.tmp, "bin")
        self.root = os.path.join(self.tmp, "root")
        self.proc = os.path.join(self.tmp, "proc")
        self.state = os.path.join(self.tmp, "unit")
        for d in (self.bin, self.proc, self.state, os.path.join(self.root, "run", "systemd", "system")):
            os.makedirs(d)
        for name in REAL:
            src = shutil.which(name)
            self.assertTrue(src, f"this machine has no {name}")
            os.symlink(src, os.path.join(self.bin, name))
        os.symlink(sys.executable, os.path.join(self.bin, "python3"))
        for name, body in STUBS.items():
            executable(os.path.join(self.bin, name), body)
        self.package = os.path.join(self.tmp, "earlyoom.package")   # what `apt-get install` puts on the PATH
        executable(self.package, EARLYOOM)
        shutil.copy(self.package, os.path.join(self.bin, "earlyoom"))   # installed, unless a test takes it away
        with open(os.path.join(self.proc, "meminfo"), "w") as f:
            f.write("MemTotal:       16381240 kB\nMemFree:          800000 kB\nMemAvailable:    3327352 kB\n"
                    "AnonPages:      10756928 kB\nSwapTotal:             0 kB\n")
        self.env_file = os.path.join(self.tmp, ".env")
        self.args_file = os.path.join(self.root, "etc", "default", "earlyoom")
        self.conf_env = os.path.join(self.root, "etc", "dgo", "host-memory-guard.env")
        self.declare("")

    # ── the host ──
    def declare(self, text):
        with open(self.env_file, "w") as f:
            f.write("DEPLOYMENT_NAME=t\n" + text)

    def unit(self, enabled=None, active=None):
        for key, value in (("enabled", enabled), ("active", active)):
            if value is not None:
                with open(os.path.join(self.state, key), "w") as f:
                    f.write(value + "\n")

    def unit_is(self, key):
        try:
            return read(os.path.join(self.state, key)).strip()
        except OSError:
            return {"enabled": "disabled", "active": "inactive"}[key]

    def log(self):
        try:
            return read(os.path.join(self.state, "log"))
        except OSError:
            return ""

    def on_disk(self, text):
        os.makedirs(os.path.dirname(self.args_file), exist_ok=True)
        with open(self.args_file, "w") as f:
            f.write(text)

    def running(self, args):
        os.makedirs(os.path.join(self.proc, PID), exist_ok=True)
        with open(os.path.join(self.proc, PID, "cmdline"), "wb") as f:
            f.write(b"\0".join(a.encode() for a in ["/usr/bin/earlyoom"] + args) + b"\0")

    def a_host_that_runs_the_defaults(self):
        self.on_disk(self.rendered())
        self.unit("enabled", "active")
        self.running(DEFAULT_ARGS)

    def uninstall(self):
        os.remove(os.path.join(self.bin, "earlyoom"))

    def guard(self, mode, cwd=None, **extra):
        env = {"PATH": self.bin, "OFFICE_ENV": self.env_file, "LC_ALL": "C", "HOME": self.tmp,
               "HOST_MEMORY_GUARD_PROC": self.proc, "HOST_MEMORY_GUARD_SYSROOT": self.root,
               "UNIT_STATE_DIR": self.state, "STUB_ARGS_FILE": self.args_file, "STUB_BIN": self.bin}
        # The stubs are run by THIS interpreter (bin/python3 is sys.executable). One that finds its own library through
        # the loader's path cannot start without it — the tool cache's python of a CI job is one: seven cases failed in
        # every proof of batch 141 on «python3: error while loading shared libraries: libpython3.12.so.1.0» and passed
        # by hand, under the machine's python (DGO-2367).
        for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "DYLD_FALLBACK_LIBRARY_PATH"):
            if os.environ.get(name):
                env[name] = os.environ[name]
        env.update(extra)
        return subprocess.run([BASH, SCRIPT, mode], capture_output=True, text=True, env=env, timeout=120, cwd=cwd)

    def rendered(self):
        p = self.guard("render")
        self.assertEqual(p.returncode, 0, p.stderr)
        return "".join(l + "\n" for l in p.stdout.splitlines() if not l.startswith("--- "))

    # ── the declaration ──
    def test_the_defaults_render_one_line_of_arguments(self):
        self.assertIn(DEFAULT_LINE, self.rendered().splitlines())

    def test_a_declaration_changes_the_arguments(self):
        self.declare("HOST_MEMORY_GUARD_PERCENT=8\nHOST_MEMORY_GUARD_NEVER=sshd, dockerd  mysqld\n")
        self.assertIn("EARLYOOM_ARGS=\"-m 8 -r 3600 -p --sort-by-rss --ignore '(^|/)(sshd|dockerd|mysqld)$'\"",
                      self.rendered().splitlines())

    def test_the_ends_of_the_range_are_taken_and_a_leading_zero_is_a_decimal(self):
        for declared, want in (("1", "-m 1 "), ("50", "-m 50 "), ("08", "-m 8 "), ('"7"  # a comment', "-m 7 ")):
            self.declare(f"HOST_MEMORY_GUARD_PERCENT={declared}\n")
            self.assertIn(want, self.rendered(), declared)

    def test_a_share_outside_1_to_50_is_refused(self):
        for bad in ("0", "51", "100", "5.5", "abc", "-3"):
            self.declare(f"HOST_MEMORY_GUARD_PERCENT={bad}\n")
            p = self.guard("render")
            self.assertEqual(p.returncode, 2, f"{bad!r} was accepted: {p.stdout!r}")
            self.assertIn("HOST_MEMORY_GUARD_PERCENT", p.stderr)
            self.assertNotIn("EARLYOOM_ARGS", p.stdout)

    def test_a_name_that_is_not_a_process_name_is_refused(self):
        # each would mean something to the regular expression or to the file systemd reads
        for bad in ("a|b", "a.b", "$(id)", "a/b", "name-longer-than-15"):
            self.declare(f"HOST_MEMORY_GUARD_NEVER=sshd {bad}\n")
            p = self.guard("render")
            self.assertEqual(p.returncode, 2, f"{bad!r} was accepted: {p.stdout!r}")
            self.assertIn("is not a process name", p.stderr)
            self.assertNotIn("EARLYOOM_ARGS", p.stdout)

    def test_a_star_is_refused_and_never_read_as_the_files_beside_the_script(self):
        # started from a folder that holds files with valid names: an expanded `*` would be accepted as those names
        here = os.path.join(self.tmp, "cwd")
        os.makedirs(here)
        for name in ("sshd", "anything"):
            open(os.path.join(here, name), "w").close()
        self.declare("HOST_MEMORY_GUARD_NEVER=*\n")
        p = self.guard("render", cwd=here)
        self.assertEqual(p.returncode, 2, f"`*` was accepted: {p.stdout!r}")
        self.assertIn("'*' is not a process name", p.stderr)

    # ── check ──
    def test_check_is_green_on_a_host_that_runs_the_declaration(self):
        self.a_host_that_runs_the_defaults()
        p = self.guard("check")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("DRIFT", p.stdout)
        # the floor it names is earlyoom's own: 5 % of what programs hold and could still get (13754 MiB)
        self.assertIn("the guard acts at or under about 687 MiB", p.stdout)

    def test_check_says_drift_when_the_file_is_the_packages_own(self):
        self.a_host_that_runs_the_defaults()
        self.on_disk('EARLYOOM_ARGS="-r 3600"\n')
        p = self.guard("check")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"DRIFT\s+\S*/etc/default/earlyoom differs from the declaration")

    def test_check_says_drift_when_the_guard_runs_on_other_arguments(self):
        self.a_host_that_runs_the_defaults()
        self.running(["-r", "3600"])
        p = self.guard("check")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"DRIFT\s+the running guard was not started with the declared arguments")

    def test_check_says_drift_when_the_declaration_moved_and_the_host_did_not(self):
        self.a_host_that_runs_the_defaults()
        self.declare("HOST_MEMORY_GUARD_PERCENT=10\n")
        p = self.guard("check")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"DRIFT\s+\S*/etc/default/earlyoom differs")
        self.assertRegex(p.stdout, r"DRIFT\s+the running guard was not started")

    def test_check_says_drift_when_the_unit_does_not_run(self):
        for enabled, active in (("enabled", "inactive"), ("disabled", "active")):
            self.a_host_that_runs_the_defaults()
            self.unit(enabled, active)
            p = self.guard("check")
            self.assertEqual(p.returncode, 1, f"{enabled} {active}: {p.stdout}")
            self.assertRegex(p.stdout, r"DRIFT\s+earlyoom\.service is not enabled and running")

    def test_check_says_drift_when_earlyoom_is_not_installed(self):
        self.a_host_that_runs_the_defaults()
        self.uninstall()
        p = self.guard("check")
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"DRIFT\s+earlyoom is not installed")

    def test_check_says_drift_when_the_offices_env_is_not_there(self):
        self.a_host_that_runs_the_defaults()
        p = self.guard("check", OFFICE_ENV=os.path.join(self.tmp, "no-such.env"))
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertRegex(p.stdout, r"DRIFT\s+office \.env not found or not readable")

    def test_the_banner_of_a_start_is_not_an_action_and_a_kill_is(self):
        self.a_host_that_runs_the_defaults()
        journal = os.path.join(self.tmp, "journal")
        with open(journal, "w") as f:
            f.write(BANNER)
        self.assertIn("its last action: none in the journal", self.guard("check", JOURNAL_FIXTURE=journal).stdout)
        with open(journal, "w") as f:
            f.write(BANNER + KILL + BANNER)
        self.assertIn("its last action: " + KILL.strip(), self.guard("check", JOURNAL_FIXTURE=journal).stdout)

    # ── apply ──
    def test_apply_on_a_fresh_host_installs_writes_first_and_ends_green(self):
        self.uninstall()
        p = self.guard("apply", APT_PROVIDES=self.package)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("DRIFT", p.stdout)
        self.assertEqual(read(self.args_file), self.rendered())
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("enabled", "active"))
        # the package's own start — the first one — already ran on the declared arguments: the file was there before it
        lines = self.log().splitlines()
        self.assertIn("apt-get install -y -o Dpkg::Options::=--force-confold earlyoom", lines)
        starts = [l for l in lines if l.startswith("started on: ")]
        self.assertGreaterEqual(len(starts), 2, lines)   # the package's start, then apply's restart
        self.assertEqual(starts[0], "started on: " + " ".join(DEFAULT_ARGS))
        installed = os.path.join(self.root, "usr", "local", "sbin", "dgo-host-memory-guard")
        self.assertEqual(read(installed), read(SCRIPT))
        self.assertEqual(read(self.conf_env), f"OFFICE_ENV={self.env_file}\n")

    def test_an_earlyoom_that_refuses_on_a_fresh_host_is_left_stopped_disabled_and_without_a_file(self):
        self.uninstall()
        p = self.guard("apply", APT_PROVIDES=self.package, EARLYOOM_REFUSES="1")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("the guard is stopped and disabled", p.stderr)
        # the package started its unit; it must not stay enabled to come back on its own arguments at the next boot
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("disabled", "inactive"))
        self.assertFalse(os.path.exists(self.args_file), "the arguments nobody vetted are still on disk")
        self.assertFalse(os.path.exists(self.conf_env))

    def test_an_earlyoom_that_refuses_keeps_the_guard_that_ran_before_on_its_own_file(self):
        before = 'EARLYOOM_ARGS="-r 60 -m 8"\n'
        self.on_disk(before)
        self.unit("enabled", "active")
        self.running(["-r", "60", "-m", "8"])
        p = self.guard("apply", EARLYOOM_REFUSES="1")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("the guard runs on it again", p.stderr)
        self.assertEqual(read(self.args_file), before)
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("enabled", "active"))
        cmdline = read(os.path.join(self.proc, PID, "cmdline"), "rb").split(b"\0")
        self.assertEqual(cmdline[1:-1], [b"-r", b"60", b"-m", b"8"])

    def test_apply_writes_nothing_where_systemd_is_not_the_init(self):
        os.rmdir(os.path.join(self.root, "run", "systemd", "system"))
        p = self.guard("apply")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("systemd does not run this host", p.stderr)
        self.assertFalse(os.path.exists(self.args_file))
        self.assertFalse(os.path.exists(os.path.join(self.root, "root", "dgo-backup")))

    def test_apply_is_for_root(self):
        p = self.guard("apply", FAKE_UID="1000")
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertIn("run as root", p.stderr)
        self.assertFalse(os.path.exists(self.args_file))

    def test_a_relative_office_env_is_recorded_whole(self):
        p = self.guard("apply", cwd=self.tmp, OFFICE_ENV=".env")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        recorded = read(self.conf_env).strip().split("=", 1)[1]
        self.assertTrue(os.path.isabs(recorded), recorded)
        self.assertTrue(os.path.samefile(recorded, self.env_file), recorded)

    # ── would / remove ──
    def test_would_names_the_process_and_not_the_banner(self):
        p = self.guard("would")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(),
                         'would end: 77 uid 0 "big": oom_score 700, VmRSS 900 MiB, cmdline "/usr/bin/big"')

    def test_remove_takes_the_file_away_when_there_was_none_before(self):
        self.uninstall()
        self.assertEqual(self.guard("apply", APT_PROVIDES=self.package).returncode, 0)
        p = self.guard("remove")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("disabled", "inactive"))
        self.assertFalse(os.path.exists(self.args_file))
        self.assertFalse(os.path.exists(self.conf_env))

    def test_remove_puts_back_the_file_from_before_the_first_apply(self):
        before = 'EARLYOOM_ARGS="-r 60"\n'
        self.on_disk(before)
        self.assertEqual(self.guard("apply").returncode, 0)
        self.assertNotEqual(read(self.args_file), before)
        p = self.guard("remove")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(read(self.args_file), before)
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("disabled", "inactive"))

    def test_remove_works_while_the_declaration_is_wrong(self):
        self.a_host_that_runs_the_defaults()
        self.declare("HOST_MEMORY_GUARD_PERCENT=abc\nHOST_MEMORY_GUARD_NEVER=a|b\n")
        p = self.guard("remove")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual((self.unit_is("enabled"), self.unit_is("active")), ("disabled", "inactive"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
