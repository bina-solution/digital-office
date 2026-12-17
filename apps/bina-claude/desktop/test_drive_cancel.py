#!/usr/bin/env python3
"""test_drive_cancel — `drive cancel local_<id>` presses Esc only into a running turn it can be sure is on screen
(DGO-1684). Every path that presses NOTHING is checked here, against a fake app HOME; pressing itself needs the
app's display and is proven live.

    python3 apps/bina-claude/desktop/test_drive_cancel.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)

SID = "local_aaaa"
CLI = "cli-aaaa"


def setup(status=None, other=None):
    for p in HOME.rglob("*"):
        if p.is_file():
            p.unlink()
    rec = HOME / ".config/Claude/claude-code-sessions/x/y" / f"{SID}.json"
    rec.parent.mkdir(parents=True, exist_ok=True)
    rec.write_text(json.dumps({"sessionId": SID, "cliSessionId": CLI}))
    live = HOME / ".claude/sessions"
    live.mkdir(parents=True, exist_ok=True)
    if status:
        (live / "1.json").write_text(json.dumps({"hostSessionId": SID, "status": status}))
    if other:
        (live / "2.json").write_text(json.dumps({"hostSessionId": "local_bbbb", "status": other}))
    (HOME / ".claude/projects/p").mkdir(parents=True, exist_ok=True)
    return HOME / ".claude/projects/p" / f"{CLI}.jsonl"


def call():
    buf = io.StringIO()
    with redirect_stdout(buf):
        drive.cancel(SID)
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class NothingPressed(unittest.TestCase):
    def setUp(self):
        drive.delivered_link = lambda url: self.fail("no link may be sent")
        drive.press = lambda *keys: self.fail("no key may be pressed")

    def test_an_idle_session_has_nothing_to_stop(self):
        setup(status="idle")
        self.assertEqual(call(), {"ok": True, "id": SID, "cancelled": False, "note": "no turn was running; nothing was pressed"})

    def test_a_session_waiting_on_the_owner_is_his_to_answer(self):
        setup(status="waiting")
        j = call()
        self.assertEqual((j["ok"], j["code"]), (False, "waiting"))

    def test_an_unknown_session(self):
        setup(status="busy")
        buf = io.StringIO()
        with redirect_stdout(buf):
            drive.cancel("local_nope")
        self.assertEqual(json.loads(buf.getvalue())["code"], "no-session")


class TheFocus(unittest.TestCase):
    """No key goes into a page the app's own log says is not this session's (Exampleu, 2026-11-09)."""

    def setUp(self):
        self.log = Path(tempfile.mkdtemp()) / "main.log"
        self.addCleanup(setattr, drive, "MAIN_LOG", drive.MAIN_LOG)
        drive.MAIN_LOG = str(self.log)

    def test_the_last_focus_line_says_which_page_is_up(self):
        self.assertIsNone(drive.focused(SID), "no log: unknown")
        self.log.write_text(f"2026 [info] [CCD] LocalSessions.setFocusedSession: sessionId={SID}\n")
        self.assertTrue(drive.focused(SID))
        with self.log.open("a") as f:
            f.write("2026 [info] [CCD] LocalSessions.setFocusedSession: sessionId=null\n")
        self.assertFalse(drive.focused(SID), "the New page is up")

    def test_cancel_presses_nothing_into_another_page(self):
        self.log.write_text("2026 [info] [CCD] LocalSessions.setFocusedSession: sessionId=local_owner\n")
        setup(status="busy")
        for name in ("delivered_link", "press"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.delivered_link = lambda url: True
        drive.press = lambda *keys: self.fail("no key may be pressed")
        j = call()
        self.assertEqual((j["ok"], j["code"]), (False, "not-focused"))

    def test_another_running_session_gets_no_key_unless_the_log_says_this_page_is_up(self):
        # DGO-3169: with several turns running (the HP, always) Esc goes once the app's log names this session's page
        # after the link — never on a log that says nothing, which could be another session's page
        for name in ("delivered_link", "press", "left"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.delivered_link = lambda url: True
        drive.press = lambda *keys: self.fail("no key may be pressed")
        setup(status="busy", other="busy")
        j = call()
        self.assertEqual((j["ok"], j["code"]), (False, "busy"), "the log says nothing: another page may be up")
        self.assertIn("local_bbbb", j["error"])
        self.log.write_text(f"2026 [info] [CCD] LocalSessions.setFocusedSession: sessionId={SID}\n")
        pressed = []

        def esc(*keys):
            pressed.extend(keys)
            setup(status="idle", other="busy")          # the app stops the turn
        drive.press = esc
        drive.left = lambda: 5
        self.assertEqual(call(), {"ok": True, "id": SID, "cancelled": True})
        self.assertEqual(pressed, ["Escape"])


class TheComposerCheck(unittest.TestCase):
    def test_the_editors_compatibility_forms_are_the_same_words_and_a_different_word_is_not(self):
        self.assertEqual(drive.words("tasks …, 120 m² «ok»"), drive.words("tasks ..., 120 m2 «ok»"))
        self.assertNotEqual(drive.words("send to EXU-1"), drive.words("send to EXU-2"))
        self.assertNotEqual(drive.words("the whole brief"), drive.words("the whole"), "a cut text is not the text")


class TheMarker(unittest.TestCase):
    def test_only_the_apps_own_marker_counts_never_a_tool_output_quoting_it(self):
        t = setup()
        quoted = {"type": "user", "timestamp": "2026-11-09T19:00:05Z",
                  "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "[Request interrupted by user]"}]}}
        t.write_text(json.dumps(quoted) + "\n")
        since = drive.stamp("2026-11-09T19:00:00Z")
        self.assertFalse(drive.interrupted(str(t), since))
        marker = {"type": "user", "timestamp": "2026-11-09T19:00:06Z",
                  "message": {"content": [{"type": "text", "text": "[Request interrupted by user]"}]}}
        t.write_text(json.dumps(quoted) + "\n" + json.dumps(marker) + "\n")
        self.assertTrue(drive.interrupted(str(t), since))
        self.assertFalse(drive.interrupted(str(t), drive.stamp("2026-11-09T19:05:00Z")), "an older marker is not this Esc")


class TheHandOff(unittest.TestCase):
    """A link goes to the app only in the app's own session (its bus and keyring): without them the hand-off
    emptied the app's cookie store, measured on Exampleu 2026-11-09."""

    def proc(self, procs):
        root = Path(tempfile.mkdtemp())
        for pid, (cmd, env, started, *parent) in procs.items():
            d = root / str(pid)
            d.mkdir()
            (d / "cmdline").write_bytes(b"\0".join(cmd) + b"\0")
            (d / "environ").write_bytes(b"\0".join(f"{k}={v}".encode() for k, v in env.items()) + b"\0")
            fields = ["0"] * 30
            fields[1] = str(parent[0]) if parent else "0"
            fields[19] = str(started)
            (d / "stat").write_text(f"{pid} (x) " + " ".join(fields))
        return str(root)

    def test_the_apps_own_session_is_found_from_its_newest_live_process(self):
        live = Path(tempfile.mkdtemp()) / "bus"
        live.write_text("")
        good = {"DBUS_SESSION_BUS_ADDRESS": f"unix:path={live}", "GNOME_KEYRING_CONTROL": "/run/keyring",
                "XDG_RUNTIME_DIR": "/run", "XDG_CURRENT_DESKTOP": "openbox"}
        root = self.proc({
            10: ([b"/bin/sh", b"/usr/local/bin/bina-claude-desktop"], good, 900),          # not the app's
            11: ([b"/usr/lib/claude-desktop/claude-desktop", b"--no-sandbox"], {}, 500),     # the main one hides it
            12: ([b"/usr/lib/claude-desktop/chrome_crashpad_handler"], {**good, "SECRET_THING": "never"}, 510),
            13: ([b"/usr/lib/claude-desktop/chrome_crashpad_handler"],                       # an earlier session's
                 {**good, "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent/bus"}, 800),
            14: ([b"/usr/lib/claude-desktop/x"], {"DBUS_SESSION_BUS_ADDRESS": f"unix:path={live}"}, 700),  # bus only
        })
        self.assertEqual(drive.app_env(root), good)

    def test_an_app_that_may_not_be_read_is_found_through_its_launcher(self):
        """The Dell, 2026-12-10: AppArmor refuses every read of the app's processes; its launcher is read."""
        run = Path(tempfile.mkdtemp())
        (run / "keyring").mkdir()
        (run / "keyring" / "control").write_text("")
        (run / "bus").write_text("")
        launcher = {"HOME": "/config", "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run / 'bus'}", "XDG_RUNTIME_DIR": str(run)}
        procs = {
            452: ([b"/bin/sh", b"/usr/local/bin/bina-claude-desktop"], launcher, 400, 451),
            486: ([b"/usr/lib/claude-desktop/claude-desktop", b"--no-sandbox"], {}, 500, 452),
            489: ([b"/usr/lib/claude-desktop/claude-desktop", b"--type=zygote"], {}, 510, 486),
        }
        read = drive.environ_of
        self.addCleanup(setattr, drive, "environ_of", read)

        def refused(p):
            if os.path.basename(p) in ("486", "489"):
                raise PermissionError(13, "Permission denied")
            return read(p)
        drive.environ_of = refused
        self.assertEqual(drive.app_env(self.proc(procs)), {
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run / 'bus'}", "GNOME_KEYRING_CONTROL": str(run / "keyring"),
            "XDG_RUNTIME_DIR": str(run), "XDG_CURRENT_DESKTOP": "GNOME"})
        # a launcher that made its own bus (it is not in its environment): no hand-off
        bare = {k: v for k, v in launcher.items() if k != "DBUS_SESSION_BUS_ADDRESS"}
        self.assertIsNone(drive.app_env(self.proc({**procs, 452: (procs[452][0], bare, 400, 451)})))
        # no keyring daemon's control socket: no hand-off
        (run / "keyring" / "control").unlink()
        self.assertIsNone(drive.app_env(self.proc(procs)))

    def test_no_session_no_hand_off(self):
        self.assertIsNone(drive.app_env(self.proc({11: ([b"/usr/lib/claude-desktop/claude-desktop"], {"HOME": "/config"}, 1)})))
        for name in ("window", "handed", "app_env", "run"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        drive.window = lambda: "1"
        drive.handed = lambda url, path=None, timeout=5: False   # the app's socket did not take it
        drive.app_env = lambda proc="/proc": None
        drive.run = lambda *a, **k: self.fail("nothing may be handed over")
        buf = io.StringIO()
        with redirect_stdout(buf), self.assertRaises(SystemExit):
            drive.link("claude://code/new")
        self.assertEqual(json.loads(buf.getvalue())["code"], "no-app-session")


class TheSocket(unittest.TestCase):
    """A link goes straight into the running app's single-instance socket, in Electron 44's form, and nothing is
    started (DGO-3299: ACK in 5–15 ms on a throwaway copy, where a second instance took 5.2 s and ~33 s on a loaded
    office, DGO-2597). Only when the app did not take it is a second instance started, as before."""

    def stand_in(self, answer, late=0):
        """A socket that answers like the app (or not at all, or `late` seconds after the message); what it was sent
        lands in got[0]. Under /tmp: an AF_UNIX path has room for about 107 bytes, a long TMPDIR has not."""
        path = os.path.join(tempfile.mkdtemp(dir="/tmp"), "SingletonSocket")
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        srv.listen(1)
        srv.settimeout(5)
        got = []

        def serve():
            try:
                conn, _ = srv.accept()
                with conn:
                    data = b""
                    while True:
                        chunk = conn.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                    got.append(data)
                    time.sleep(late)
                    if answer:
                        conn.sendall(answer)
            except OSError:
                pass
            srv.close()
        t = threading.Thread(target=serve, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        return path, got

    def test_electrons_form_and_its_ack(self):
        path, got = self.stand_in(b"ACK")
        self.assertTrue(drive.handed("claude://code/new?q=x", path))
        self.assertEqual(got[0], b"START\0/\0" b"2\0/usr/lib/claude-desktop/claude-desktop\0claude://code/new?q=x")

    def test_an_ack_with_more_after_it_is_an_ack(self):
        path, _ = self.stand_in(b"ACK\0")
        self.assertTrue(drive.handed("claude://code/new", path))

    def test_no_ack_no_hand_off(self):
        path, _ = self.stand_in(None)
        self.assertFalse(drive.handed("claude://code/new", path))
        path, _ = self.stand_in(b"SHUTDOWN")
        self.assertFalse(drive.handed("claude://code/new", path))
        self.assertFalse(drive.handed("claude://code/new", os.path.join(tempfile.mkdtemp(dir="/tmp"), "SingletonSocket")))

    def test_a_late_answer_is_a_hand_off_not_a_second_one(self):
        """The whole message was in: the app has the link, and a second instance would deliver it again (the second
        reader of DGO-3299's change: a slow ACK on a loaded office opened the page twice)."""
        path, got = self.stand_in(b"ACK", late=1.0)
        self.assertTrue(drive.handed("claude://code/new?q=x", path, timeout=0.3))
        self.assertTrue(got[0].endswith(b"claude://code/new?q=x"))

    def test_an_answered_link_starts_nothing(self):
        for name in ("window", "handed", "app_env", "run"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        sent = []
        drive.window = lambda: "1"
        drive.handed = lambda url, path=None, timeout=5: sent.append(url) or True
        drive.app_env = lambda proc="/proc": self.fail("an answered link needs no session")
        drive.run = lambda *a, **k: self.fail("an answered link starts nothing")
        drive.link("claude://code/continue?session=local_a")
        self.assertEqual(sent, ["claude://code/continue?session=local_a"])

    def test_an_unanswered_link_goes_through_a_second_instance(self):
        for name in ("window", "handed", "app_env", "run"):
            self.addCleanup(setattr, drive, name, getattr(drive, name))
        ran = []
        drive.window = lambda: "1"
        drive.handed = lambda url, path=None, timeout=5: False
        drive.app_env = lambda proc="/proc": {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/bus", "GNOME_KEYRING_CONTROL": "/run/k"}
        drive.run = lambda *a, **k: ran.append(a)
        drive.link("claude://code/new")
        self.assertEqual(ran, [("claude-desktop", "--no-sandbox", "--disable-gpu", "claude://code/new")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
