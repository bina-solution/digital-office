#!/usr/bin/env python3
"""test_drive_ready — the wait after a link ends on the app's own sign, not on a fixed 12 s (DGO-3302).

Measured on the Dell 2026-12-14: a message to the session the app already showed still got a hand-off and the whole
DROP_WINDOW (12 s), and the app logged nothing for it. And the page's choice is not the composer's readiness: a click
0.5 s after `setFocusedSession` found no composer («the click did not land in it»), while the app logged the prompt's
surroundings rendered (`ui_render … (BesidePrompt site:beside-prompt)`) 5 s later — that line followed all 27 focuses
of a session in its log. Checked here over a main.log, a fake clock, a fake link and a fake window: a session the log
shows WITH its prompt drawn gets no link; after a hand-off the wait ends once the log says so and the main column
stops changing; the focus alone, a page still being drawn, another page, the New page, a dropped link or a window
that cannot be read never end it early, and without the sign the old window is waited out.

    python3 apps/bina-claude/desktop/test_drive_ready.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)

SID = "local_cf3f1dcd-4ab3-4fdc-80e2-ff00ba7a16ee"
OTHER = "local_1505e1ae-b754-450f-b55d-f5032cab6859"
FOCUS = "2026-12-14 02:44:50 [info] [CCD] LocalSessions.setFocusedSession: sessionId=%s"
DRAWN = ("2026-12-14 02:44:55 [warn] [CCD] ui_render failed for %s (BesidePrompt site:beside-prompt): "
         "ui_render:_surface_must_be__desktop___")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Ready(unittest.TestCase):
    def setUp(self):
        self.log = os.path.join(tempfile.mkdtemp(), "main.log")
        with open(self.log, "w") as f:
            f.write(FOCUS % OTHER + "\n" + DRAWN % OTHER + "\n")
        self.clock = Clock()
        self.links, self.app = [], []          # the links handed; the lines the app writes after each
        self.pictures = []                     # what the window shows at each look, the last one kept
        drive.MAIN_LOG = self.log
        drive.time = self.clock
        drive.started = self.clock.now
        drive._cols = None
        drive.link = self.link
        drive.page_picture = self.picture

    def say(self, line):
        with open(self.log, "a") as f:
            f.write(line + "\n")

    def link(self, url):
        self.links.append(url)
        for line in self.app:
            self.say(line)

    def picture(self):
        return self.pictures.pop(0) if len(self.pictures) > 1 else self.pictures[0]

    def handed(self, url="claude://code/continue?session=" + SID):
        t0 = self.clock.now
        self.assertTrue(drive.delivered_link(url))
        return self.clock.now - t0

    def test_the_page_a_link_opens(self):
        self.assertEqual(drive.page_of("claude://code/continue?session=" + SID), SID)
        self.assertEqual(drive.page_of("claude://code/new?q=%D7%A9%D7%9C%D7%95%D7%9D"), "null")
        self.assertEqual(drive.page_of("claude://code/new"), "null")

    def test_ready_is_the_last_focus_with_its_prompt_drawn_after_it(self):
        pos = drive.log_end()
        self.assertFalse(drive.prompt_ready(SID, pos), "what was shown BEFORE the hand-off is no sign")
        self.say(FOCUS % "null")
        self.say(FOCUS % SID)
        self.assertFalse(drive.prompt_ready(SID, pos), "the focus alone: no composer yet (DGO-2037)")
        self.say(DRAWN % OTHER)
        self.assertFalse(drive.prompt_ready(SID, pos), "another session's prompt is not this one's")
        self.say(DRAWN % SID)
        self.assertTrue(drive.prompt_ready(SID, pos))
        self.say(FOCUS % OTHER)
        self.assertFalse(drive.prompt_ready(SID, pos), "the app moved on")

    def test_the_chat_tab_and_a_reload_end_the_page(self):
        # measured on the Dell 03:17:46: the switch to the Chat tab logs the focus «null»; a reload says nothing of it
        self.say(FOCUS % SID)
        self.say(DRAWN % SID)
        self.assertTrue(drive.prompt_ready(SID))
        self.say(FOCUS % "null")
        self.assertFalse(drive.prompt_ready(SID), "the Chat tab: no skip, the link")
        self.say(FOCUS % SID)
        self.say(DRAWN % SID)
        self.say("2026-12-14 03:20:00 [info] Loaded https://claude.ai/claude-code-desktop")
        self.assertFalse(drive.prompt_ready(SID), "after a reload the page must be said again")

    def test_a_session_shown_with_its_prompt_gets_no_link(self):
        self.say(FOCUS % SID)
        self.say(DRAWN % SID)
        self.assertEqual([self.handed(), self.links], [0, []], "no hand-off, no wait")

    def test_a_session_just_focused_still_gets_its_link_and_its_sign(self):
        self.say(FOCUS % SID)                  # shown a moment ago (the owner's click): its prompt not drawn yet
        self.app = [DRAWN % SID]
        self.pictures = [4]
        self.assertLess(self.handed(), 2.0)
        self.assertEqual(len(self.links), 1)

    def test_the_new_page_gets_its_link_and_the_old_window(self):
        self.say(FOCUS % "null")
        self.app = [FOCUS % "null"]
        self.pictures = [7]
        self.assertGreaterEqual(self.handed("claude://code/new?q=x"), drive.DROP_WINDOW, "the New page logs no sign")
        self.assertEqual(len(self.links), 1, "its text comes with the link")

    def test_the_sign_ends_the_wait(self):
        self.app = [FOCUS % "null", FOCUS % SID, DRAWN % SID]
        self.pictures = [1, 2, 3, 3]           # still drawing, then the same picture
        waited = self.handed()
        self.assertEqual(len(self.links), 1)
        self.assertGreaterEqual(waited, drive.PAGE_SETTLE, "the picture held for PAGE_SETTLE first")
        self.assertLess(waited, 2.0, "not the whole window: %.2f s" % waited)

    def test_the_focus_alone_never_ends_it(self):
        self.app = [FOCUS % "null", FOCUS % SID]   # the Dell, 02:44:50: a click now found no composer
        self.pictures = [5]
        self.assertGreaterEqual(self.handed(), drive.DROP_WINDOW)

    def test_a_page_still_drawing_never_ends_it_early(self):
        self.app = [FOCUS % SID, DRAWN % SID]
        self.pictures = list(range(1, 400))    # a new picture at every look
        self.assertGreaterEqual(self.handed(), drive.DROP_WINDOW, "no sign: the old window, waited out")

    def test_another_page_is_no_sign(self):
        self.app = [FOCUS % OTHER, DRAWN % OTHER]
        self.pictures = [5]
        self.assertGreaterEqual(self.handed(), drive.DROP_WINDOW)

    def test_a_dropped_link_is_never_taken_as_ready(self):
        self.app = ["2026-12-14 02:08:35 [error] Timed out waiting for mainView", FOCUS % SID, DRAWN % SID]
        self.pictures = [5]
        pos = drive.log_end()
        self.link("x")                         # the app drops it
        t0 = self.clock.now
        self.assertFalse(drive.page_ready(pos, SID, self.clock.now + drive.DROP_WINDOW))
        self.assertLess(self.clock.now - t0, 1.0, "a drop ends the look at once")

    def test_the_markers_leftover_is_the_drivers_own(self):
        # the Dell, 03:0xZ: a late paste left the read-back marker before this test's text; every send then read «not empty»
        text, m = "DGO-3302 after3 #02 — ענה רק: ok", drive.SENTINEL
        self.assertTrue(drive.ours_here(m + text, text, ""), "the marker and this very text")
        self.assertTrue(drive.ours_here(m + "an earlier unsent text", text, "an earlier unsent text"))
        self.assertTrue(drive.ours_here(m, text, ""), "the marker alone")
        self.assertFalse(drive.ours_here(m + "a draft of the owner's", text, ""), "beside anything else: his")
        self.assertFalse(drive.ours_here("a draft of the owner's", text, ""))
        self.assertFalse(drive.ours_here("", text, ""), "an empty box is nobody's")

    def test_a_window_that_cannot_be_read_gives_no_sign(self):
        self.app = [FOCUS % SID, DRAWN % SID]

        def blind():
            raise drive.Blind("the display gave no picture")
        drive.page_picture = blind
        self.assertGreaterEqual(self.handed(), drive.DROP_WINDOW, "no picture: the old window")


if __name__ == "__main__":
    unittest.main()
