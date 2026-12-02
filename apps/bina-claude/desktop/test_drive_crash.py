#!/usr/bin/env python3
"""test_drive_crash — the door sees the app's crash page and heals it by itself (DGO-2620).

Exampleu, 2026-11-26 17:40–17:42Z: the host's memory guard killed the app's main view four times in two minutes; the
app logged «Recovery reload cap reached; not reloading again» and showed «Claude keeps crashing» for 15 hours. Every
send clicked a blank page and answered «not-sent». Checked here over a main.log and a fake /proc: the crash is read
from the log's last word about the view, nothing is pressed on it, and the app's main process is ended — once no
session is mid-turn, or after the ceiling.

    python3 apps/bina-claude/desktop/test_drive_crash.py
"""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)
MAIN_PID = drive.app_main_pid       # the real one, before any case replaces it

EXAMPLEU = """2026-11-26 12:13:40 [info] Loaded https://claude.ai/claude-code-desktop
2026-11-26 17:40:41 [error] Main webview render process gone: { reason: 'killed', exitCode: 15 }
2026-11-26 17:40:45 [info] setFocusedSession local_7b940c14
2026-11-26 17:42:51 [error] Main webview render process gone: { reason: 'killed', exitCode: 15 }
2026-11-26 17:42:51 [warn] Recovery reload cap reached; not reloading again
2026-11-27 06:28:02 [info] Sending message to session local_7b940c14
"""


class CrashPage(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.log = os.path.join(self.dir, "main.log")

    def write(self, text):
        with open(self.log, "w", encoding="utf-8") as f:
            f.write(text)

    def test_exampleus_log_reads_as_crashed_since_the_cap_line(self):
        self.write(EXAMPLEU)
        since = drive.view_crashed(self.log)
        self.assertIsNotNone(since)
        self.assertEqual(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since)), "2026-11-26 17:42:51")

    def test_a_view_loaded_after_the_cap_is_alive(self):
        self.write(EXAMPLEU + "2026-11-27 08:30:00 [info] Loaded https://claude.ai/claude-code-desktop\n")
        self.assertIsNone(drive.view_crashed(self.log))

    def test_no_log_or_no_cap_is_alive(self):
        self.assertIsNone(drive.view_crashed(os.path.join(self.dir, "none.log")))
        self.write("2026-11-26 12:13:40 [info] Loaded https://claude.ai/claude-code-desktop\n")
        self.assertIsNone(drive.view_crashed(self.log))


class Heal(unittest.TestCase):
    def setUp(self):
        self.proc = tempfile.mkdtemp()
        for pid, argv in ((424, ["/bin/sh", "/usr/local/bin/bina-claude-desktop"]),
                          (457, ["/usr/lib/claude-desktop/claude-desktop", "--no-sandbox", "--disable-gpu"]),
                          (512, ["/usr/lib/claude-desktop/claude-desktop", "--type=renderer"]),
                          (27209, ["/config/.config/Claude/claude-code/2.1.309/x/claude", "--resume=a"])):
            os.makedirs(os.path.join(self.proc, str(pid)))
            with open(os.path.join(self.proc, str(pid), "cmdline"), "wb") as f:
                f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        self.killed = []
        self.busy = []
        drive.mid_turn = lambda: list(self.busy)
        drive.app_main_pid = lambda: MAIN_PID(self.proc)

    def test_the_main_process_is_the_one_without_type(self):
        self.assertEqual(drive.app_main_pid(), 457)

    def test_a_main_process_that_rewrote_its_title_is_found(self):
        # measured on Exampleu 2026-11-28: the main process's cmdline is ONE argument, its words joined by spaces
        with open(os.path.join(self.proc, "457", "cmdline"), "wb") as f:
            f.write(b"/usr/lib/claude-desktop/claude-desktop --no-sandbox --disable-gpu\0")
        with open(os.path.join(self.proc, "512", "cmdline"), "wb") as f:
            f.write(b"/usr/lib/claude-desktop/claude-desktop --type=renderer --lang=en-US\0")
        self.assertEqual(drive.app_main_pid(), 457)

    def test_nobody_mid_turn_restarts_the_app_at_once(self):
        said = drive.heal_view(since=1000, now=1060, kill=lambda pid, sig: self.killed.append((pid, sig)))
        self.assertEqual(self.killed, [(457, 15)])
        self.assertIn("restarted", said)

    def test_a_turn_running_waits_then_the_ceiling_wins(self):
        self.busy = ["local_b6437e2f"]
        said = drive.heal_view(since=1000, now=1060, kill=lambda pid, sig: self.killed.append((pid, sig)))
        self.assertEqual(self.killed, [])
        self.assertIn("once 1 session(s) end their turn", said)
        drive.heal_view(since=1000, now=1000 + drive.CRASH_CEILING, kill=lambda pid, sig: self.killed.append(pid))
        self.assertEqual(self.killed, [457], "a door dead for half an hour costs more than a turn")


class Window(unittest.TestCase):
    def test_nothing_is_pressed_on_the_crash_page(self):
        pressed, answers = [], []
        drive.view_crashed = lambda path=None, tail=0: 1000.0
        drive.heal_view = lambda since: "the app is being restarted (pid 457)"
        drive.run = lambda *a, **k: pressed.append(a)
        drive.out = lambda ok, **kw: answers.append(kw) or json.dumps(kw)
        with self.assertRaises(SystemExit):
            drive.window()
        self.assertEqual(pressed, [])
        self.assertEqual(answers[0]["code"], "view-crashed")
        self.assertIn("nothing was sent", answers[0]["error"])


if __name__ == "__main__":
    unittest.main()
