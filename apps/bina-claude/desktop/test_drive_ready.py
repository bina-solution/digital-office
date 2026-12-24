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


REAL_TREE = drive.tree
NEW = "claude://code/new?q=x"
DROP = "2026-12-22 22:06:10 [error] Timed out waiting for mainView"


class LatePage(unittest.TestCase):
    """A link the app takes LATE (DGO-3982). The HP, 2026-12-22, the app's own log: a link taken at 21:54:40 and the New
    page shown at 21:55:08 (28 s), 22:05:51 → 22:06:28 (37 s), its main process stalled between. The window of 12 s is how
    long the app waits before it drops a link, not how long it takes to get to one: read as delivered, both starts were
    refused «the app shows another page» (msg 7269, msg 7276).
    Ready's world (its log, its clock, its link) with a tree that is HERE; not Ready's cases, which have none."""
    say, link, picture = Ready.say, Ready.link, Ready.picture

    def setUp(self):
        Ready.setUp(self)
        self.shown_at = None        # when the tree shows the link's page (the clock's seconds since the start); None: never
        self.other = {"ok": True, "page_ok": False}     # what the tree says until then: another page, with its composer
        self.asked = []
        self.drop_at = None         # when the app writes that it dropped the link
        self.silent_at = None       # from when the tree answers nothing at all
        self.read_costs = 0.0       # what one `state` read takes (a slow tree: 24 s)
        self.pictures = [5]
        drive.tree = self.tree
        drive._filling = True       # as in new() and send(): the calls that fill a composer after their link

    def tearDown(self):
        drive.tree = REAL_TREE
        drive._filling = False

    def since(self):
        return self.clock.now - 1000.0

    def tree(self, op, **kw):
        self.asked.append((op, kw.get("page")))
        if op == "state":
            self.clock.now += self.read_costs
        if self.drop_at is not None and self.since() >= self.drop_at:
            self.say(DROP)
            self.drop_at = None
        if self.other is None or (self.silent_at is not None and self.since() >= self.silent_at):
            return None
        up = self.shown_at is not None and self.since() >= self.shown_at
        if op == "wait":            # the tree's own: another page is said at once, as «page»
            return ({"ok": True, "page_ok": True, "text": kw.get("text"), "send": True} if up
                    else {"ok": False, "why": "page"} if self.other.get("ok") else dict(self.other))
        return {"ok": True, "page_ok": True} if up else dict(self.other)

    def waited(self, url=NEW, want="x"):
        t0 = self.clock.now
        self.assertTrue(drive.delivered_link(url, want=want))
        return self.clock.now - t0

    def test_a_new_page_shown_28_and_37_seconds_after_its_link_is_waited_for_and_the_link_handed_once(self):
        for late in (28, 37):
            with self.subTest(late=late):
                self.setUp()
                self.shown_at = late
                w = self.waited()
                self.assertGreaterEqual(w, late)
                self.assertLess(w, late + 1.5, "…and no longer than the page took")
                self.assertEqual(len(self.links), 1, "never handed twice while the first may still be taken")

    def test_a_sessions_page_shown_late_is_waited_for_too(self):
        self.shown_at = 25
        w = self.waited("claude://code/continue?session=" + SID, want=None)
        self.assertGreaterEqual(w, 25)
        self.assertLess(w, 26.5)
        self.assertEqual(len(self.links), 1)

    def test_another_page_to_the_end_is_waited_for_only_while_the_call_keeps_its_rest(self):
        w = self.waited()
        self.assertEqual(len(self.links), 1)
        self.assertLessEqual(drive.left(), drive.LINK_KEEPS, "the time is spent: the fill decides, as before")
        self.assertGreater(drive.left(), drive.LINK_KEEPS - 1.0, "…and not a second more than that")
        self.assertAlmostEqual(w, drive.DEADLINE - drive.LINK_KEEPS, delta=1.0)

    def test_a_call_with_little_time_left_does_not_wait_past_the_window(self):
        drive.started = self.clock.now - (drive.DEADLINE - drive.LINK_KEEPS - 5)   # 85 s left: the window takes 12 of them
        w = self.waited()
        self.assertAlmostEqual(w, drive.DROP_WINDOW, delta=1.0)

    def test_a_link_dropped_while_its_page_is_waited_for_is_handed_again(self):
        self.drop_at, self.shown_at = 20, 45
        handed, link = [], drive.link
        drive.link = lambda url: (handed.append(self.since()), link(url))
        w = self.waited()
        self.assertEqual(len(self.links), 2, "the app said it dropped it: nothing of the first can still arrive")
        self.assertLess(handed[1], 22, "handed again as soon as the drop is read — not once the page is up, at 45")
        self.assertGreaterEqual(w, 45)
        self.assertLess(w, 45 + drive.DROP_WINDOW + 1.5, "the second link's own window at most")

    def test_a_drop_logged_as_the_tree_goes_silent_is_still_read(self):
        # the reader: a stalled app logs its drop late — in the very pass in which the tree stops saying «another page»
        self.drop_at = self.silent_at = 20
        self.waited()
        self.assertEqual(len(self.links), 2, "the drop is read at every way out of the wait")

    def test_a_call_that_fills_no_composer_goes_on_after_the_window_as_before(self):
        # cancel, settings, a card, the home page: they never asked the tree for their page (the reader)
        drive._filling = False
        w = self.waited()
        self.assertAlmostEqual(w, drive.DROP_WINDOW, delta=1.0)
        self.assertNotIn(("state", "new"), self.asked)

    def test_a_slow_trees_one_read_is_all_the_wait_may_overrun_by(self):
        self.read_costs = drive.FOCUS_ASK_S
        self.waited()
        self.assertGreaterEqual(drive.left(), drive.LINK_KEEPS - drive.FOCUS_ASK_S - 1.0)
        self.assertGreater(drive.left(), drive.SET_FOLDER_S + 30, "the folder step after it still has its time")

    def test_what_the_tree_cannot_call_another_page_is_not_waited_on(self):
        # no composer on the page shown, a window that is not the app's, a server too busy to answer, no tree at all:
        # the window as before, and the fill decides
        for other in ({"ok": False, "why": "no composer"}, {"ok": False, "why": "window"}, {"ok": False, "why": "busy"}, None):
            with self.subTest(other=other):
                self.setUp()
                self.other = other
                w = self.waited()
                self.assertAlmostEqual(w, drive.DROP_WINDOW, delta=1.0)
                self.assertEqual(len(self.links), 1)

    def test_a_page_shown_inside_the_window_costs_nothing_more(self):
        self.shown_at = 3
        self.assertLess(self.waited(), 4.5)
        self.assertNotIn(("state", "new"), self.asked, "the late wait was never entered")


if __name__ == "__main__":
    unittest.main()
