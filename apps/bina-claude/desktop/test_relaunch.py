#!/usr/bin/env python3
"""test_relaunch — the launcher never spins: it waits for the copy that holds the app's lock, and backs off an app
that exits at once (DGO-3095).

On the Dell, 2026-12-09, a desktop's openbox session started again 35 minutes after its container; the first copy of
the app lived on holding its single-instance lock, and the launcher's loop started a second copy every ~5 s for three
days — 35–50 % of a core, nobody connected. The loop is read out of the launcher (desktop/autostart, installed as
/usr/local/bin/bina-claude-desktop) and run under /bin/sh with `claude-desktop` stubbed on PATH, `sleep` a function of
that shell, and HOME a scratch folder (its own lock, never the real app's):
  - while a live process named like the app holds ~/.config/Claude/SingletonLock, nothing is started; once it ends,
    the app is started — even while the ended one is a zombie nobody has reaped yet (here the test holds it unreaped:
    `kill -0` answers for a zombie, and a loop that asked it would wait forever);
  - a lock left by a process that is gone, or by one that is not the app, holds nothing back — this launcher itself
    («claude» in its command line: a restart can give it the pid a lock left behind names) and a lock another host
    wrote included; the app as it names itself (its whole command line rewritten into the first argument) is the app;
  - an app that exits at once waits 6, 12, 24 … s, at most 300; one that ran longer than QUICK_S waits 3 s.

NO SIGNALS (DGO-3300, 2026-12-14). Inside the desktop app's AppArmor stack (claude-desktop//&docker-default: every
Claude Code session, gate and test started from the app) no process may signal another — kill(2) is refused even to a
process's own child. The stub `sleep` used to end the loop with `kill -TERM $PPID`: refused, the loop ran on, and
subprocess.run's timeout could not kill it either, so G72 waited on this file for hours. Now the loop ends itself (the
`sleep` function exits the shell), a deadline in it and `ulimit -t` (the kernel's CPU limit) bound it, the wait for it
is bounded and fails instead of hanging, and a holder that cannot be killed is waited for (it ends by itself).

    python3 apps/bina-claude/desktop/test_relaunch.py
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).with_name("autostart")
HOST = Path("/proc/sys/kernel/hostname").read_text(encoding="utf-8").strip()      # the app writes «<host>-<pid>»

# the app: one line per start; it runs $RUN_S seconds (0: exits at once, as beside a held lock)
APP = '#!/bin/sh\necho "start $(date +%s.%N)" >> "$CALLS"\n[ "${RUN_S:-0}" = 0 ] || /bin/sleep "$RUN_S"\n'
# sleep: a FUNCTION of the shell that runs the loop (a function comes before PATH), so it ends the loop with `exit` and
# no signal: one line per call; a short real nap so a wait loop cannot spin; the loop ends after $STOP_AFTER calls, or
# (STOP_AT_START) at the first sleep after a start, or at the deadline ("deadline" in the calls). `ulimit -t` ends a
# loop that spins without ever calling it: the kernel's CPU limit needs no kill(2). It counts the shell's own CPU only:
# a correct run's worst case took 0.20 s of it, a spin 0.34 s per 400 starts (the second reader), so 3 s ends a spin in
# about a minute.
PRELUDE = r'''ulimit -t 3
_test_deadline=$(( $(date +%s) + ${LOOP_S:-40} ))
sleep() {
  echo "sleep $1" >> "$CALLS"
  /bin/sleep 0.05
  [ "$(grep -c "^sleep" "$CALLS")" -ge "${STOP_AFTER:-6}" ] && exit 0
  [ -n "${STOP_AT_START:-}" ] && grep -q "^start" "$CALLS" && exit 0
  [ "$(date +%s)" -lt "${_test_deadline}" ] || { echo "deadline" >> "$CALLS"; exit 124; }
  return 0
}
'''
WAIT_S = 90                       # the loop ends itself well before; past this the test fails, it never hangs


def end(p):
    """A process the test started ends: killed where a signal may be sent; inside the app's AppArmor stack the kill is
    refused, and the process is waited for (every one here ends by itself within seconds)."""
    try:
        p.kill()
    except PermissionError:
        pass
    p.wait(timeout=WAIT_S)


def loop(text: str) -> str:
    """From the line that names the desktop to the loop's `done`: the launcher's own text, nothing rewritten."""
    m = re.search(r"^export XDG_CURRENT_DESKTOP=.*?^done$", text, re.S | re.M)
    if not m:
        raise AssertionError("the relaunch loop is not where the launcher keeps it")
    return m.group(0)


class Relaunch(unittest.TestCase):
    def setUp(self):
        self.block = loop(LAUNCHER.read_text(encoding="utf-8"))
        self.tmp = tempfile.mkdtemp()
        self.bin = os.path.join(self.tmp, "bin")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.bin)
        os.makedirs(os.path.join(self.home, ".config", "Claude"))
        p = os.path.join(self.bin, "claude-desktop")
        with open(p, "w", encoding="utf-8") as f:
            f.write(APP)
        os.chmod(p, 0o755)
        self.calls = os.path.join(self.tmp, "calls")
        open(self.calls, "w").close()
        self.lock = os.path.join(self.home, ".config", "Claude", "SingletonLock")

    def run_loop(self, **env):
        e = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": self.home, "CALLS": self.calls}
        e.update({k: str(v) for k, v in env.items()})
        err = os.path.join(self.tmp, "sh.err")
        with open(err, "w", encoding="utf-8") as fh:
            p = subprocess.Popen(["sh", "-c", PRELUDE + self.block], env=e, stdout=subprocess.DEVNULL, stderr=fh)
        try:
            p.wait(timeout=WAIT_S)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except PermissionError:   # refused inside the app's AppArmor stack: say so, never wait on it for good
                pass
            calls = Path(self.calls).read_text(encoding="utf-8").split("\n")
            self.fail(f"the loop did not end by itself in {WAIT_S} s (pid {p.pid}); last calls {calls[-4:]}, "
                      f"stderr {Path(err).read_text(encoding='utf-8')[-300:]!r}")
        lines = Path(self.calls).read_text(encoding="utf-8").split("\n")[:-1]
        # 0 = stopped by the test's own `sleep`; 124 = its deadline; below 0 = the kernel's CPU limit (a spin)
        self.assertEqual(p.returncode, 0, f"the loop did not stop where the test stops it (rc {p.returncode}: 124 is "
                         f"the deadline, below 0 a spin the CPU limit ended); last calls {lines[-4:]}, "
                         f"stderr {Path(err).read_text(encoding='utf-8')[-300:]!r}")
        return lines

    def holder(self, argv, executable="/bin/sleep", host=HOST):
        """A live process whose command line is `argv`, named in the lock as the app names itself there."""
        p = subprocess.Popen(argv, executable=executable)
        os.symlink(f"{host}-{p.pid}", self.lock)
        return p

    def test_a_copy_that_holds_the_lock_is_waited_for_then_the_app_starts(self):
        # it holds until the loop has waited for it (30 s at most), then says when it ended: with a life of one second, a
        # loop that took longer to begin on a busy machine found no holder, and the test measured nothing
        ended = os.path.join(self.tmp, "ended")
        p = self.holder(["claude-desktop", "-c", f'i=0; while [ $i -lt 300 ] && ! grep -q ^sleep "{self.calls}"; do /bin/sleep '
                         f'0.1; i=$((i+1)); done; date +%s.%N > "{ended}"'], executable="/bin/sh")
        lines = self.run_loop(STOP_AFTER=200, STOP_AT_START=1)
        p.wait()
        starts = [l for l in lines if l.startswith("start")]
        self.assertTrue(starts, f"the app is started once the holder ends: {lines[-5:]}")
        first = float(starts[0].split()[1])
        self.assertGreaterEqual(first, float(Path(ended).read_text(encoding="utf-8")), "nothing was started while the copy that holds the lock lived")
        before = lines[:lines.index(starts[0])]
        self.assertTrue(before and all(l == "sleep 5" for l in before), f"it waited, 5 s at a time: {before[:3]}")
        log = open(os.path.join(self.home, ".claude-desktop.log"), encoding="utf-8").read()
        self.assertEqual(log.count("is already running (pid"), 1, "said once, not once a wait")

    def test_a_stale_lock_or_one_held_by_another_program_holds_nothing_back(self):
        os.symlink(f"{HOST}-999999", self.lock)                      # a pid that is gone
        lines = self.run_loop(STOP_AFTER=1)
        self.assertEqual(lines[0].split()[0], "start", f"started at once: {lines}")
        os.unlink(self.lock)
        open(self.calls, "w").close()
        p = self.holder(["someotherthing", "5"])                      # alive, but not the app
        try:
            lines = self.run_loop(STOP_AFTER=1)
        finally:
            end(p)
        self.assertEqual(lines[0].split()[0], "start", f"started at once: {lines}")

    def test_the_launcher_itself_or_another_host_holds_nothing_back(self):
        """The second reader: a lock left behind by a container restart names a pid that, renumbered, can be this
        launcher's own (`/bin/sh /usr/local/bin/bina-claude-desktop`: «claude» in its line) — the first check waited on
        it for good; and a lock another host wrote names a pid of another machine."""
        for argv, exe, host in ((["/bin/sh", "-c", "sleep 5; :", "/usr/local/bin/bina-claude-desktop"], "/bin/sh", HOST),
                                (["claude-desktop", "5"], "/bin/sleep", "another-host")):
            open(self.calls, "w").close()
            p = self.holder(argv, exe, host)
            try:
                lines = self.run_loop(STOP_AFTER=1)
            finally:
                end(p)
                os.unlink(self.lock)
            self.assertEqual(lines[0].split()[0], "start", f"{argv[0]} on {host}: started at once ({lines})")

    def test_the_app_as_it_names_itself_is_waited_for(self):
        """The app writes its whole command line into its first argument («/usr/lib/claude-desktop/claude-desktop
        --no-sandbox …», one string — read on the HP, 2026-12-09): that is still the app."""
        p = self.holder(["/usr/lib/claude-desktop/claude-desktop --no-sandbox --disable-gpu", "1.0"])
        t = time.time()
        lines = self.run_loop(STOP_AFTER=200, STOP_AT_START=1)
        p.wait()
        starts = [l for l in lines if l.startswith("start")]
        self.assertTrue(starts and float(starts[0].split()[1]) >= t + 0.9, f"it waited for the app: {lines[:3]}")

    def test_an_app_that_exits_at_once_backs_off_to_five_minutes(self):
        lines = self.run_loop(STOP_AFTER=8, RUN_S=0)
        sleeps = [int(l.split()[1]) for l in lines if l.startswith("sleep")]
        self.assertEqual(sleeps, [6, 12, 24, 48, 96, 192, 300, 300], "not a start every 3 s")
        self.assertEqual(sum(1 for l in lines if l.startswith("start")), 8)

    def test_an_app_that_ran_a_while_comes_back_in_three_seconds(self):
        lines = self.run_loop(STOP_AFTER=2, RUN_S=1.2, DGO_DESKTOP_QUICK_S=1)
        sleeps = [int(l.split()[1]) for l in lines if l.startswith("sleep")]
        self.assertEqual(sleeps, [3, 3])


if __name__ == "__main__":
    unittest.main(verbosity=2)
