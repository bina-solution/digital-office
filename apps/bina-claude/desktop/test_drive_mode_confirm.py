#!/usr/bin/env python3
"""test_drive_mode_confirm — «Bypass all permissions?» is never confirmed by the drive, never left up, and said by name.

DGO-3347's 3+1 trial (run-3.log, 2026-12-14 22:05–22:07Z): opening a lane session in bypassPermissions showed the app's
«Bypass all permissions?» twice; once the drive closed it by its own «Cancel», once it stayed up and every later open
refused behind it («a dialog is up over the app»). Read from the app's own code (claude-desktop 4.4212.0,
ion-dist.asar): choosing that mode passes a consent guard that asks unless THIS ACCOUNT said yes for THIS WORKSPACE
folder (kept as «<folder>:bypassPermissions», account preference `epitaxy-perm-mode-acks-v2`); «No folder» is asked
every time. The yes is a person's: nothing of the office ever presses it.

So, when the drive's own mode keys raise such a dialog: its own «Cancel» by name — and if that did not close it,
Escape, its own way out (it cancels, it never confirms) — then a refusal of its OWN kind (ModeUnconfirmed →
`mode-unconfirmed`) that names the one step only a person can take. Another dialog stays a plain Covered.
Checked with a fake tree and fake keys.     python3 apps/bina-claude/desktop/test_drive_mode_confirm.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)
drive.held_by_start, drive.note_sent, drive.unsent = lambda: None, lambda pos: None, lambda: None   # (the hold on a start sent: test_drive_sent)
ORIGINAL = {k: getattr(drive, k) for k in ("tree", "press", "time", "records", "delivered_link", "fill", "mode_first",
                                             "take_back", "click_composer", "enter", "shown_session", "catalog",
                                             "selection", "toasts_closed", "menu_keys", "not_idle")}


class Clock:
    def sleep(self, s):
        pass

    def monotonic(self):
        return 0.0

    def time(self):
        return 1.0


class Fake:
    """The tree's answers and every key pressed."""
    def __init__(self, cancel, after_escape=None):
        self.cancel, self.after_escape, self.keys, self.ops = cancel, after_escape, [], []

    def tree(self, op, **kw):
        self.ops.append(op)
        if op == "cancel_dialog":
            return self.cancel
        if op == "overlay":
            return self.after_escape
        return {"ok": True}

    def press(self, *keys):
        self.keys.extend(keys)


def install(f):
    drive.tree, drive.press, drive.time = f.tree, f.press, Clock()


def restore():
    for k, v in ORIGINAL.items():
        setattr(drive, k, v)
    drive.typed = drive.pressed = False
    drive._sending = None
    drive._was = None


class RaisedByKeys(unittest.TestCase):
    def tearDown(self):
        restore()

    def test_cancelled_by_its_own_cancel(self):
        f = Fake({"ok": True, "dialog": "Bypass all permissions?", "gone": True})
        install(f)
        with self.assertRaises(drive.ModeUnconfirmed) as c:
            drive.raised_by_keys()
        self.assertIn("cancelled by its own «Cancel»", str(c.exception))
        self.assertIn(drive.MODE_STEP, str(c.exception))
        self.assertEqual(f.keys, [], "nothing pressed beyond the tree's own «Cancel»")

    def test_cancel_did_not_close_it_escape_does(self):
        f = Fake({"ok": True, "dialog": "Bypass all permissions?", "gone": False}, {"ok": True, "menu": 0, "dialog": []})
        install(f)
        with self.assertRaises(drive.ModeUnconfirmed) as c:
            drive.raised_by_keys()
        self.assertEqual(f.keys, ["Escape"], "Escape once — its own way out, never a confirm")
        self.assertIn("closed by Escape", str(c.exception))

    def test_still_up_after_escape_nothing_more(self):
        f = Fake({"ok": True, "dialog": "Bypass all permissions?", "gone": False},
                 {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"]})
        install(f)
        with self.assertRaises(drive.ModeUnconfirmed) as c:
            drive.raised_by_keys()
        self.assertEqual(f.keys, ["Escape"], "one Escape, then nothing more pressed")
        self.assertIn("it is still up: nothing more pressed", str(c.exception))

    def test_auto_mode_asks_the_same_way(self):
        install(Fake({"ok": True, "dialog": "Enable auto mode?", "gone": True}))
        with self.assertRaises(drive.ModeUnconfirmed):
            drive.raised_by_keys()

    def test_another_dialog_is_a_plain_covered(self):
        install(Fake({"ok": True, "dialog": "Switch model?", "gone": True}))
        with self.assertRaises(drive.Covered) as c:
            drive.raised_by_keys()
        self.assertNotIsInstance(c.exception, drive.ModeUnconfirmed)

    def test_another_dialog_still_up_is_never_keyed_at(self):
        f = Fake({"ok": True, "dialog": "Switch model?", "gone": False}, {"ok": True, "menu": 0, "dialog": []})
        install(f)
        with self.assertRaises(drive.Covered) as c:
            drive.raised_by_keys()
        self.assertEqual(f.keys, [], "Escape only for the mode's confirmation (the reader)")
        self.assertIn("it is still up: nothing more pressed", str(c.exception))


class LateDialog(unittest.TestCase):
    """The mode's key, and the confirmation comes AFTER the first read (22:07:47Z): still found, and closed."""
    def setUp(self):
        drive.MODE_SETTABLE = True                # TEST CHANGED (fixture only, 2026-12-15): a mode the drive CAN set

    def tearDown(self):
        drive.MODE_SETTABLE = False
        restore()

    def test_a_confirmation_that_comes_late_is_handled(self):
        seen = {"cancel": 0, "overlay": 0}
        keys = []

        def tree(op, **kw):
            if op == "cancel_dialog":
                seen["cancel"] += 1
                return None if seen["cancel"] == 1 else {"ok": True, "dialog": "Bypass all permissions?", "gone": True}
            if op == "overlay":
                seen["overlay"] += 1
                return {"ok": True, "menu": 0, "dialog": ["Bypass all permissions?"] if seen["overlay"] >= 2 else []}
            return {"ok": True}
        drive.tree, drive.press, drive.time = tree, lambda *k: keys.extend(k), Clock()
        drive.click_composer = lambda: self.fail("no click while the confirmation is the question")
        drive.catalog = lambda: ([], [])
        with self.assertRaises(drive.ModeUnconfirmed):
            drive.menu_keys({"mode": "bypassPermissions"})
        self.assertEqual(seen["cancel"], 2, "looked again when the dialog came")
        self.assertNotIn("Return", keys)
        self.assertNotIn("Escape", keys, "its own «Cancel» closed it: nothing more pressed")

    def test_no_dialog_nothing(self):
        f = Fake(None)
        install(f)
        self.assertIsNone(drive.raised_by_keys())
        self.assertEqual(f.keys, [])


class EscapeOnlyOnTheNewPage(unittest.TestCase):
    """Escape on a session's page stops its turn, which reads there as the owner's own stop (DGO-3796)."""
    def tearDown(self):
        restore()
        drive.busy_elsewhere = self.busy

    def setUp(self):
        self.busy = drive.busy_elsewhere

    def pressed_on(self, page, busy=None):
        f = Fake(None)
        install(f)
        drive.click_composer = drive.menu_keys = lambda *a: None
        drive.selection = lambda: ""
        drive.shown_session, drive.busy_elsewhere = lambda: page, lambda sid: busy
        return drive.mode_first({"mode": "plan"}, "x"), f.keys

    def test_a_sessions_page_is_never_escaped(self):
        why, keys = self.pressed_on("local_working", "local_working")
        self.assertIn("not the New page", why)
        self.assertEqual(keys, [])

    def test_a_page_not_known_while_a_turn_runs_is_not_escaped(self):
        self.assertEqual(self.pressed_on(None, "local_working"), (None, []))

    def test_the_new_page_is(self):
        self.assertEqual(self.pressed_on("null", "local_working"), (None, ["Escape"]))
        self.assertEqual(self.pressed_on(None), (None, ["Escape"]))


def answer(call):
    buf = io.StringIO()
    with redirect_stdout(buf):
        call()
    return json.loads(buf.getvalue().strip().splitlines()[-1])


class ColdOpen(unittest.TestCase):
    """`new` asked for bypassPermissions, and the mode's keys raised the app's confirmation: code mode-unconfirmed."""
    def setUp(self):
        drive.records = lambda: {}
        drive.delivered_link = lambda url, want=None: True
        drive.fill = lambda text, prefilled, sid=None: None
        drive.take_back = lambda text: True
        drive.click_composer = lambda: None
        drive.enter = lambda sid=None: self.fail("never Return")
        drive.shown_session = lambda: "null"
        drive.time = Clock()
        drive.tree = lambda op, **kw: {"ok": True, "menu": 0, "dialog": []}
        # TEST CHANGED (2026-12-15, fixture only): these are the confirmation of a mode the drive CAN set — switched
        # off while the app's screen offers no mode key (MODE_SETTABLE, below); the mechanism is unchanged
        drive.MODE_SETTABLE = True

    def tearDown(self):
        drive.MODE_SETTABLE = False
        restore()

    def start(self):
        return answer(lambda: drive.new("lane brief", {"set": {"mode": "bypassPermissions"}}))

    def test_mode_unconfirmed_is_its_own_code(self):
        def asks(want, ours):
            raise drive.ModeUnconfirmed("the app asked «Bypass all permissions?» for this workspace — cancelled by its "
                                        "own «Cancel»: nothing changed; " + drive.MODE_STEP)
        drive.mode_first = asks
        j = self.start()
        self.assertFalse(j["ok"])
        self.assertEqual(j["code"], "mode-unconfirmed")
        self.assertIn("Bypass all permissions?", j["error"])
        self.assertIn("only its person can say yes", j["error"])

    def test_the_real_mode_first_leaves_nothing_in_the_box_so_no_left(self):
        """The real mode_first: the link's text deleted before the mode's keys — so the refusal is never «left in the
        composer», which the door reads before its code (the reader: the hold never came on)."""
        drive.fill = lambda text, prefilled, sid=None: setattr(drive, "typed", True)   # the link filled the box
        reads = iter(["lane brief"])
        drive.selection = lambda *a, **k: next(reads, "")
        drive.toasts_closed = lambda: False
        drive.mode_first = ORIGINAL["mode_first"]

        def keys(want):
            raise drive.ModeUnconfirmed("the app asked «Bypass all permissions?» for this workspace — cancelled by its "
                                        "own «Cancel»: nothing changed; " + drive.MODE_STEP)
        drive.menu_keys = keys
        drive.take_back = lambda text: False      # the box is empty: nothing to take back
        drive.press = lambda *k: None
        j = self.start()
        self.assertEqual(j["code"], "mode-unconfirmed", j)
        self.assertNotIn("left", j, "nothing of ours is in the composer")

    def test_an_empty_read_keeps_what_may_be_left(self):
        """An EMPTY read is not proof the box is empty (a copy the app did not answer): no Delete, so «left» stays —
        the text may still be there (the second reader on the fix: never erase a «left» that may be true)."""
        drive.fill = lambda text, prefilled, sid=None: setattr(drive, "typed", True)
        drive.selection = lambda *a, **k: ""
        drive.toasts_closed = lambda: False
        drive.mode_first = ORIGINAL["mode_first"]

        def keys(want):
            raise drive.ModeUnconfirmed("the app asked «Bypass all permissions?» for this workspace — cancelled by its "
                                        "own «Cancel»: nothing changed; " + drive.MODE_STEP)
        drive.menu_keys = keys
        drive.take_back = lambda text: False
        drive.press = lambda *k: None
        j = self.start()
        self.assertTrue(j.get("left"), j)

    def test_another_cover_stays_not_sent(self):
        def covered(want, ours):
            raise drive.Covered("the app asked «Switch model?» — cancelled by its own «Cancel»: nothing changed")
        drive.mode_first = covered
        self.assertEqual(self.start()["code"], "not-sent")


class NoModeKeyOnThisScreen(unittest.TestCase):
    """The app's screen of 2026-12-15 03:06Z has no mode menu and no Ctrl+Shift+M (read in its code): a start or `drive
    mode` that ASKS a mode is refused at once, nothing typed — never an unknown mode (the conductor). One that asks none
    goes on; a mode asked and not got is said in the answer."""
    def setUp(self):
        self.links, self.keys = [], []
        drive.records = lambda: {}
        drive.delivered_link = lambda url, want=None: self.links.append(url) or True
        drive.press = lambda *k, **kw: self.keys.append(k)
        drive.time = Clock()

    def tearDown(self):
        restore()

    def test_a_start_that_asks_a_mode_other_than_the_pages_own_is_refused_before_its_link(self):
        self.assertFalse(drive.MODE_SETTABLE, "switched off on this screen")
        for asked in ("default", "plan", "acceptEdits", "auto"):     # the page's own (bypass) would allow more
            self.links.clear()
            j = answer(lambda: drive.new("lane brief", {"set": {"mode": asked}}))
            self.assertEqual([j["ok"], j["code"]], [False, "mode-unconfirmed"], asked)
            self.assertIn("choosing a permission mode isn't available on this version of the app's screen", j["error"])
            self.assertEqual([self.links, self.keys], [[], []], "no link followed, no key pressed: " + asked)

    def test_a_lane_start_in_bypass_goes_on_pressing_no_mode_key_and_its_mode_is_read_back(self):
        """Every lane start asks bypassPermissions (azaria's server.mjs; the reader); the page's own mode was that for
        both sessions started after the recreate. No key for it: started, and the mode it got read from its record."""
        modes = []
        drive.mode_first = lambda want, ours: modes.append(want)
        drive.menu_keys = lambda want: modes.append(want)
        j = self.started("bypassPermissions", got="bypassPermissions")
        self.assertTrue(j["ok"], j)
        self.assertNotIn("mode_mismatch", j)
        self.assertEqual(modes, [], "no mode key pressed")
        self.assertEqual(self.started("bypassPermissions", got="default").get("mode_mismatch"),
                         {"asked": "bypassPermissions", "got": "default"}, "a mode asked and not got: said")

    def started(self, asked, got):
        reads = {"n": 0}

        def records():
            reads["n"] += 1
            return {} if reads["n"] == 1 else {"local_new": {"sessionId": "local_new", "model": "m", "effort": "high",
                                                             "permissionMode": got}}
        drive.records = records
        drive.fill = lambda text, prefilled, sid=None: None
        drive.tree = lambda op, **kw: {"ok": True, "menu": 0, "dialog": [], "focused": True}
        drive.enter = lambda sid=None: None
        drive.shown_session = lambda: "local_new"
        drive.said = lambda *a: True
        drive.transcript = lambda rec: None
        try:
            return answer(lambda: drive.new("lane brief", {"set": {"mode": asked}}))
        finally:
            drive.said, drive.transcript = ORIGINAL_SAID, ORIGINAL_TRANSCRIPT

    def test_the_mode_key_itself_is_never_pressed_while_unknown(self):
        drive.menu_keys = ORIGINAL["menu_keys"]
        # TEST CHANGED (DGO-3976): the model and the effort left menu_keys — chosen by name, so asked here they press
        # nothing at all; the mode is refused as before
        with self.assertRaises(drive.Covered):
            drive.menu_keys({"mode": "bypassPermissions"})
        for want in ({"effort": "high"}, {"model": "claude-haiku-5-5"}):
            drive.menu_keys(want)
        self.assertEqual(self.keys, [], "no key — not even Tab ×3 counted on the earlier screen")

    def test_drive_mode_on_a_going_session_is_refused_too(self):
        drive.records = lambda: {"local_s": {"sessionId": "local_s"}}
        j = answer(lambda: drive.settings("local_s", {"mode": "plan"}))
        self.assertEqual(j["code"], "mode-unconfirmed")
        self.assertEqual(self.keys, [], "nothing pressed")

    def test_a_mode_asked_and_not_got_is_said(self):
        drive.MODE_SETTABLE = True
        try:
            reads = {"n": 0}

            def records():
                reads["n"] += 1
                return {} if reads["n"] == 1 else {"local_new": {"sessionId": "local_new", "model": "m", "effort": "high",
                                                                 "permissionMode": "default"}}
            drive.records = records
            drive.fill = lambda text, prefilled, sid=None: None
            drive.mode_first = lambda want, ours: None
            drive.tree = lambda op, **kw: {"ok": True, "menu": 0, "dialog": [], "focused": True}
            drive.enter = lambda sid=None: None
            drive.shown_session = lambda: "local_new"
            drive.said = lambda *a: True
            drive.transcript = lambda rec: None
            j = answer(lambda: drive.new("lane brief", {"set": {"mode": "bypassPermissions"}}))
        finally:
            drive.MODE_SETTABLE = False
            drive.said = ORIGINAL_SAID
            drive.transcript = ORIGINAL_TRANSCRIPT
        self.assertEqual(j.get("mode_mismatch"), {"asked": "bypassPermissions", "got": "default"}, j)


ORIGINAL_SAID, ORIGINAL_TRANSCRIPT = drive.said, drive.transcript


if __name__ == "__main__":
    unittest.main(verbosity=2)
