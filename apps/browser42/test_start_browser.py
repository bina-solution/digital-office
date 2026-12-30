"""start-browser.sh never copies the profile, counts its cookies, or waits on a copy to stop (DGO-2188).

Until 2026-11-24 its §4h — the «profile guard» — copied the cookie store into /tmp to count it, copied the whole
profile to data/browser42/profile-snapshot every 30 minutes, at every sleep and at every stop, and restored that copy
at boot. On 2026-11-20 the HP's C: answered I/O errors under it and the office browser was down for four days. The
script is a boot script that cannot be run outside its image, so what is pinned here is its text: the code lines (never
the comments, which tell the history) hold none of the guard's verbs, and a stop does one thing.

    python3 -m unittest apps/browser42/test_start_browser.py
"""
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import time
import unittest

SCRIPT = pathlib.Path(__file__).with_name("start-browser.sh")


def code_lines() -> list:
    """The script without its comment lines and its here-documents' prose — what bash runs."""
    return [line for line in SCRIPT.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]


class NoProfileCopy(unittest.TestCase):
    def test_it_parses(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("no bash here")
        # On Windows the first `bash` on PATH can be System32's — WSL's launcher: it would open a session in the
        # live guest and hand it a C:\ path it cannot read (the second reader, DGO-2188). Never from a test.
        if os.name == "nt" and os.path.normcase(bash).startswith(os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))):
            self.skipTest("the only bash here is WSL's launcher")
        done = subprocess.run([bash, "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_nothing_copies_the_profile_or_its_cookie_store(self):
        code = "\n".join(code_lines())
        for verb in ("copytree", "shutil.copy", "sqlite3", "cp -a", "profile-snapshot", "snapshot_profile",
                     "cookie_count", "restore_profile"):
            self.assertNotIn(verb, code, f"start-browser.sh runs «{verb}» again: §4h was retired (DGO-2188)")

    def test_a_stop_forwards_the_signal_waits_for_chrome_and_ends(self):
        traps = [line.strip() for line in code_lines() if line.strip().startswith("trap ") and " TERM" in line]
        self.assertEqual(traps, ["""trap 'trap "" TERM INT; kill -STOP "${B42_CHILD}" 2>/dev/null || true; chrome_stop || true; """
                                 """kill -TERM "${B42_CHILD}" 2>/dev/null || true; kill -CONT "${B42_CHILD}" 2>/dev/null || true; """
                                 """wait "${B42_CHILD}" || true; exit 0' TERM INT"""])

    def test_after_chrome_ends_the_script_ends(self):
        code = code_lines()
        at = max(i for i, line in enumerate(code) if line.startswith('wait "${B42_CHILD}"'))
        tail = [line for line in code[at + 1:] if line.strip()]
        self.assertEqual(len(tail), 3, tail)                      # the exit status, one line said, the exit
        self.assertTrue(tail[0].startswith("B42_EXIT=") and tail[2] == 'exit "${B42_EXIT}"', tail)

    def test_going_to_sleep_ends_with_the_profile_prepared_and_nothing_after(self):
        text = "\n".join(code_lines())
        body = re.search(r"^do_sleep\(\) \{\n(.*?)^\}", text, re.S | re.M)
        self.assertIsNotNone(body)
        last = [line.strip() for line in body.group(1).splitlines() if line.strip()][-2:]
        self.assertEqual(last, ['[ -z "$(chrome_pid)" ] && prepare_profile', "return 0"])

    def test_the_retired_section_keeps_its_number_and_says_so(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^# 4h\. ", text, re.M)), 1)
        self.assertIn("# 4h. (RETIRED 2026-11-24, DGO-2188", text)


class WindowLoop(unittest.TestCase):
    """§2b runs every 2 s for as long as the container lives, and most of that time Chrome sleeps (DGO-3837)."""

    def passes(self, windows: str) -> str:
        """One pass of the loop with the window list given: what it asked the desktop for."""
        text = SCRIPT.read_text(encoding="utf-8")
        body = text[text.index("chromium_window_ids() {"):text.index("# 4a. WHERE THIS CONTAINER LISTENS")]
        with tempfile.TemporaryDirectory() as d:
            log = pathlib.Path(d) / "asked"
            stubs = f"""
            wmctrl() {{ echo "wmctrl $*" >> "{log}"; case "$1" in -lx) printf '%s' "{windows}" ;; esac; }}
            xprop() {{ echo "xprop $*" >> "{log}"; case "$1" in -root) echo "_NET_WORKAREA = 0, 0, 800, 600" ;; esac; }}
            xdotool() {{ echo "xdotool $*" >> "{log}"; }}
            pgrep() {{ return 1; }}
            sleep() {{ exit 0; }}
            PRESENTATION_MODE=standard
            """
            subprocess.run([shutil.which("bash"), "-c", stubs + body.replace("/tmp/.b42-standard", d + "/mark") + "\nwait"],
                           check=True, capture_output=True, text=True, timeout=60)
            return log.read_text(encoding="utf-8")

    @unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "needs a Linux bash")
    def test_with_no_window_it_only_looks_for_one(self):
        self.assertEqual(self.passes("").splitlines(), ["wmctrl -lx"])

    @unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "needs a Linux bash")
    def test_a_window_is_still_fitted_to_the_work_area(self):
        asked = self.passes("0x1 0 chromium.Chromium host x")
        self.assertIn("xdotool windowsize 0x1 800 600", asked)
        self.assertIn("wmctrl -i -r 0x1 -b add,maximized_vert,maximized_horz", asked)


class PhoneKeyboard(unittest.TestCase):
    """The keyboard module §4b injects, run in node against a phone keyboard's replayed edits (test_keyboard.mjs)."""

    @unittest.skipUnless(shutil.which("node"), "node is not on this machine — the rule is stated in the module's header")
    def test_a_rewritten_word_never_types_the_filler(self):
        run = subprocess.run([shutil.which("node"), str(SCRIPT.with_name("test_keyboard.mjs"))],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("10 cases ok", run.stdout)


def function(name: str) -> str:
    """One shell function of the script, as written."""
    text = SCRIPT.read_text(encoding="utf-8")
    found = re.search(rf"^{name}\(\) \{{\n.*?^\}}", text, re.S | re.M) or re.search(rf"^{name}\(\) \{{ .*; \}}$", text, re.M)
    if not found:
        raise AssertionError(f"start-browser.sh defines no {name}()")
    return found.group(0)


@unittest.skipUnless(os.path.isdir("/proc/self") and shutil.which("bash"), "the stop reads /proc and runs in bash")
class ChromeStop(unittest.TestCase):
    """§0: a stop gives Chrome the time to write its cookies, and SIGKILLs only a hung one (DGO-2825).

    The script's own pid_running and chrome_stop run here against a fake Chrome this test started. chrome_pid is
    replaced by the fake's pid — the real one would find the office's browser on a machine that runs it."""

    #: Chromium's own SIGTERM handler, as a fake: it is one-shot — the first TERM puts SIG_DFL back and starts the leave
    #: (chrome_browser_main_posix.cc), so a second TERM ends the process on the spot.
    CHROMIUM = ("def leave(*_):\n    signal.signal(signal.SIGTERM, signal.SIG_DFL)\n    time.sleep({leave})\n    sys.exit(0)\n"
                "signal.signal(signal.SIGTERM, leave)")

    def stop(self, on_term: str, grace: int, close_accepted: bool = False):
        fake = subprocess.Popen(["python3", "-c", "import signal, sys, time\n" + on_term + "\nprint('ready', flush=True)\n"
                                 "time.sleep(60)\n"], stdout=subprocess.PIPE, text=True)
        self.assertEqual(fake.stdout.readline().strip(), "ready")      # its handler is in place
        started = time.monotonic()
        try:
            done = subprocess.run(["bash", "-c", self.script(fake.pid, close_accepted)], capture_output=True, text=True,
                                  timeout=grace + 30, env={**os.environ, "BROWSER42_STOP_GRACE_S": str(grace)})
        finally:
            took = time.monotonic() - started
            if fake.poll() is None and not locals().get("done"):
                fake.kill()
        fake.wait(timeout=5)
        return done, took, fake.returncode

    @staticmethod
    def script(pid: int, close_accepted: bool = False) -> str:
        """The script's own stop, on the fake's pid, with the close answered as told."""
        return "\n".join(["set -euo pipefail", 'STOP_GRACE_S="${BROWSER42_STOP_GRACE_S:-120}"', function("pid_running"),
                          function("term_once"), function("chrome_stop"), f"chrome_pid() {{ echo {pid}; }}",
                          f"chrome_close_gracefully() {{ return {0 if close_accepted else 1}; }}", "chrome_stop"])

    def test_a_chrome_that_takes_its_time_to_leave_is_waited_for_and_never_killed(self):
        done, took, code = self.stop("signal.signal(signal.SIGTERM, lambda *_: (time.sleep(3), sys.exit(0)))", grace=10)
        self.assertEqual((done.returncode, code), (0, 0), done.stderr)
        self.assertGreaterEqual(took, 3)
        self.assertNotIn("SIGKILL", done.stderr)

    def test_chrome_gets_one_term_never_a_second_that_would_end_it_unwritten(self):
        """Its leave outlasts half the grace: a second TERM there would hit SIG_DFL (-15), cookies unwritten."""
        done, took, code = self.stop(self.CHROMIUM.format(leave=5), grace=8)
        self.assertEqual((done.returncode, code), (0, 0), done.stderr)
        self.assertGreaterEqual(took, 5)

    def test_two_stops_at_once_still_send_chrome_one_term(self):
        """An idle sleep still waiting when a `docker stop` comes: each stop's own TERM would be Chrome's second."""
        fake = subprocess.Popen(["python3", "-c", "import signal, sys, time\n" + self.CHROMIUM.format(leave=4) +
                                 "\nprint('ready', flush=True)\ntime.sleep(60)\n"], stdout=subprocess.PIPE, text=True)
        self.assertEqual(fake.stdout.readline().strip(), "ready")
        env = {**os.environ, "BROWSER42_STOP_GRACE_S": "10"}
        stops = [subprocess.Popen(["bash", "-c", self.script(fake.pid)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, env=env) for _ in range(2)]
        try:
            for stop in stops:
                stop.wait(timeout=40)
        finally:
            for stop in stops:
                stop.kill() if stop.poll() is None else None
            fake.kill() if fake.poll() is None else None
        fake.wait(timeout=5)
        self.assertEqual(fake.returncode, 0, "a second TERM would have ended it at once (-15)")

    def test_the_close_finds_chromes_port_on_chrome_not_on_a_frozen_cloakserve(self):
        body = function("chrome_close_gracefully")
        self.assertIn("/proc/{sys.argv[1]}/cmdline", body)
        self.assertNotIn("9222", body, "a stop freezes cloakserve first; asking it would only time out")
        fake = subprocess.Popen(["python3", "-c", "import time; time.sleep(30)"])
        try:
            done = subprocess.run(["bash", "-c", "\n".join([body, f"chrome_close_gracefully {fake.pid}"])], timeout=30)
        finally:
            fake.kill()
        self.assertEqual(done.returncode, 1, "no DevTools port on its command line: no close, the TERM follows")

    def test_a_close_that_was_accepted_and_not_acted_on_gets_the_term_at_half_the_grace(self):
        done, took, code = self.stop(self.CHROMIUM.format(leave=1), grace=6, close_accepted=True)
        self.assertEqual((done.returncode, code), (0, 0), done.stderr)
        self.assertGreaterEqual(took, 3, "at half the grace (bash counts whole seconds: up to 1 s early), not at once")

    def test_only_a_chrome_that_never_leaves_is_killed_after_the_grace(self):
        done, took, code = self.stop("signal.signal(signal.SIGTERM, signal.SIG_IGN)", grace=3)
        self.assertEqual((done.returncode, code), (0, -9), done.stderr)
        self.assertGreaterEqual(took, 3 - 1, "the grace, give or take bash's whole seconds")
        self.assertIn("SIGKILL", done.stderr)

    def test_a_stop_while_chrome_sleeps_ends_its_launcher_and_exits_0(self):
        """No Chrome (asleep) is an answer: the TERM trap runs in the main shell under `set -e` and `pipefail`, and a
        `chrome_pid` that failed on "none found" ended it before cloakserve was stopped. The script's own chrome_pid
        runs here, on a pattern nothing carries, from a FILE — a `bash -c` command line would carry it itself."""
        import tempfile
        nowhere = f"--user-data-dir=/nowhere/b42-test-{os.getpid()}"
        trap = [line.strip() for line in code_lines() if line.strip().startswith("trap ") and " TERM" in line][0]
        script = "\n".join(["set -euo pipefail", "STOP_GRACE_S=5",
                            function("chrome_pid").replace("--user-data-dir=/profile/__default__", nowhere),
                            function("pid_running"), function("chrome_stop"), "sleep 30 & B42_CHILD=$!", trap,
                            "kill -TERM $$", 'wait "${B42_CHILD}"', "echo not-reached"])
        with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as file:
            file.write(script + "\n")
        try:
            done = subprocess.run(["bash", file.name], capture_output=True, text=True, timeout=30)
        finally:
            os.unlink(file.name)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("not-reached", done.stdout)


class EveryStopGoesThroughChromeStop(unittest.TestCase):
    def test_the_only_sigkill_of_chrome_is_the_last_resort_inside_chrome_stop(self):
        rest = SCRIPT.read_text(encoding="utf-8").replace(function("chrome_stop"), "")
        outside = "\n".join(line for line in rest.splitlines() if not line.lstrip().startswith("#"))
        self.assertNotIn("kill -KILL", outside)
        self.assertNotIn("kill -9", outside.replace("pkill -9 -f cloakserve", ""))

    def test_the_watchdogs_end_chrome_before_they_kill_its_launcher(self):
        code = [line.strip() for line in code_lines()]
        kills = [i for i, line in enumerate(code) if line.startswith("pkill -9 -f cloakserve")]
        self.assertEqual(len(kills), 2, "the Xvnc watchdog and the CDP watchdog")
        for at in kills:
            self.assertIn("chrome_stop", code[at - 3:at], code[at - 4:at + 1])
            stop = max(i for i in range(at - 3, at) if code[i] == "chrome_stop")
            self.assertTrue(code[stop - 1].startswith("pkill -STOP -f cloakserve"),
                            "cloakserve is frozen first: no new Chrome is launched between the stop and the kill")

    def test_a_chrome_that_choked_twice_in_an_hour_leaves_its_tabs_and_only_them(self):
        """DGO-4212: the pages that choked it came back with every restart. A sleep and a stop keep the tabs."""
        self.assertEqual([line.strip() for line in code_lines()].count("tabs_aside"), 1, "the CDP watchdog alone")
        with tempfile.TemporaryDirectory() as tmp:
            profile, mark = pathlib.Path(tmp, "__default__", "Default"), pathlib.Path(tmp, "mark")

            def outage(age=None):
                (profile / "Sessions").mkdir(parents=True, exist_ok=True)
                (profile / "Sessions" / "Tabs_1").write_text("tabs")
                (profile / "Cookies").write_text("kept")
                if age is not None:
                    mark.write_text(f"{int(time.time()) - age}\n")
                done = subprocess.run(["bash", "-c", "set -euo pipefail\n" + function("tabs_aside") + f"\ntabs_aside '{tmp}' '{mark}'"],
                                      capture_output=True, text=True, timeout=20)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((profile / "Cookies").read_text(), "kept")
                return (profile / "Sessions").exists()

            self.assertTrue(outage(), "the first outage may be the machine's")
            self.assertTrue(outage(age=4000), "and so may one an hour later")
            for old in ("100", "200", "300"):
                (profile / f"Sessions.choked-{old}").mkdir()
            self.assertFalse(outage(age=60))
            aside = sorted(p.name for p in profile.glob("Sessions.choked-*"))
            self.assertEqual(len(aside), 3)
            self.assertNotIn("Sessions.choked-100", aside)
            self.assertEqual((profile / next(n for n in aside if len(n) > 20) / "Tabs_1").read_text(), "tabs")
            mark.write_text("not a number")
            self.assertTrue(outage())

    def test_the_sleep_ends_chrome_the_same_way(self):
        body = re.search(r"^do_sleep\(\) \{\n(.*?)^\}", "\n".join(code_lines()), re.S | re.M).group(1)
        self.assertIn("chrome_stop", body)
        self.assertNotIn("kill -", body)

    def test_dockers_own_stop_outlasts_the_grace(self):
        compose = SCRIPT.with_name("docker-compose.yml").read_text(encoding="utf-8")
        service = re.search(r"^  browser42-browser:\n(.*?)(?=^  \S)", compose, re.S | re.M).group(1)
        grace = re.search(r"^    stop_grace_period: (\d+)s$", service, re.M)
        default = int(re.search(r'STOP_GRACE_S="\$\{BROWSER42_STOP_GRACE_S:-(\d+)\}"', SCRIPT.read_text(encoding="utf-8")).group(1))
        self.assertIsNotNone(grace, "without it Docker SIGKILLs the container after 10 s")
        self.assertGreaterEqual(int(grace.group(1)), default + 30, "Chrome's grace, then its helpers, cloakserve, Xvnc")


if __name__ == "__main__":
    unittest.main()
