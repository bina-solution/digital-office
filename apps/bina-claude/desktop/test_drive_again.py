#!/usr/bin/env python3
"""test_drive_again — a message to a going conversation whose key was refused for a page behind begins again in its call.

    python3 apps/bina-claude/desktop/test_drive_again.py

Given back after one look of 3 s it had used 13–47 of its 150 s, and its sender had to send it anew (DGO-3982). The wait
stands before the reads: every try reads all of it anew, and a text that went in is never pasted a second time.
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_drive_page as P                       # noqa: E402 — its page and its clock

drive = P.drive


class Again(P.Base):
    def setUp(self):
        super().setUp()
        self.kept = dict(vars(drive))
        self.addCleanup(lambda: vars(drive).update(self.kept))
        self.end, self.did, self.idle, self.shown = self.now + 135.0, [], [], []
        drive.INPUTS = str(Path(tempfile.mkdtemp()) / "inputs")
        drive.left = lambda: self.end - self.now
        drive.main_stalled = lambda: 0.0
        drive.records = lambda: {"local_a": {"sessionId": "local_a"}}
        drive.popout_of = drive.ready_to_send = lambda *a, **k: None
        drive.not_idle = lambda *a, **k: self.did.append("idle?") or (self.idle.pop(0) if self.idle else None)
        drive.not_shown = lambda *a, **k: self.did.append("shown?")
        drive.focused = lambda sid: self.did.append("page?") or (self.shown.pop(0) if self.shown else None)
        self.clip = b"before"
        drive.clip_get, drive.clip_set = lambda: self.clip, lambda b: setattr(self, "clip", b)
        drive._restore, drive._again, drive._middle = None, False, None
        drive.delivered_link = lambda url: self.did.append("link") or True
        drive.transcript, drive.size, drive.enter = (lambda rec: "t"), (lambda p: 1), lambda sid=None: self.did.append("Send")
        drive.confirm = lambda *a: drive.out(True, id="local_a")
        drive.hand_free = lambda: None
        drive.fill = self.fill

    def fill(self, text, prefilled, sid):
        """4 s of reads, then a paste if the page is free, as the drive's own does it."""
        self.did.append("read")
        self.now += 4.0
        why = drive.paste_behind(text)
        if why:
            return "a key or a click for the composer was not made — " + why
        self.did.append("paste")
        drive.typed = True
        return None

    def send(self, text="hello", **meta):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            drive.send("local_a", text, meta)
        return json.loads(said.getvalue().strip().splitlines()[-1])

    def rows(self, look):
        return [r for r in map(json.loads, Path(drive.INPUTS).read_text().splitlines()) if r.get("look") == look]

    def test_a_page_free_later_in_the_call_takes_the_message(self):
        free = self.now + 40.0
        self.busy = lambda now: 0.97 if now < free else 0.05
        self.assertTrue(self.send()["ok"])
        self.assertEqual([self.did.count(k) for k in ("link", "paste", "Send")], [1, 1, 1])
        self.assertEqual(self.did[-7:], ["idle?", "page?", "read", "paste", "idle?", "shown?", "Send"],
                         "all of it read anew before the key")
        self.assertEqual(len(self.rows("again")), 1)

    def test_a_page_never_free_is_refused_with_time_left_for_the_undo(self):
        self.busy = 0.97
        j = self.send()
        self.assertEqual([j["code"], self.did.count("paste"), self.did.count("Send")], ["not-sent", 0, 0])
        self.assertIn(P.BEHIND, j["error"])
        self.assertGreater(self.end - self.now, drive.AGAIN_KEEPS - 4.0)
        self.assertLessEqual(150 - (drive.AGAIN_KEEPS - 3.5) + 24 + 6 + 3 + 6 + 3 + 16 + drive.TAKE_BACK_S, 190, "of its caller's 200 s")

    def test_no_try_is_begun_that_does_not_fit(self):
        self.end = self.now + drive.AGAIN_KEEPS + 5.0    # (the first try's own reads and look take it under)
        self.busy = 0.97
        self.send()
        self.assertEqual(self.did.count("read"), 1)

    def test_another_window_in_front_ends_it_at_once_and_takes_no_clipboard(self):
        self.busy, tries = 0.05, []

        def covered(*a, **k):
            tries.append(self.now)
            drive._covered = drive._page_was_behind = True
            return "another window stands in front of the app"
        drive.paste_behind = covered
        j = self.send()
        self.assertEqual([j["code"], len(tries), self.did.count("paste"), self.clip], ["not-sent", 1, 0, b"before"])
        self.assertLess(self.now - tries[0], 1.0)

    def test_one_that_comes_up_between_two_tries_ends_it_too(self):
        self.free_in(20.0)
        behind, tries = drive.paste_behind, []

        def then_covered(text):
            tries.append(1)
            if len(tries) < 2:
                return behind(text)
            drive._covered = drive._page_was_behind = True
            return "another window stands in front of the app"
        drive.paste_behind = then_covered
        self.assertEqual([self.send()["code"], len(tries)], ["not-sent", 2])

    def test_a_look_that_meets_another_window_is_what_says_so(self):
        drive.app_window, drive.in_front, drive.choosers = lambda **k: ("5", 0), lambda: 9, lambda: []
        drive.run = lambda *a, **k: type("R", (), {"stdout": b"Other"})()
        self.assertFalse(drive._covered)
        self.assertIn("stands in front", drive.not_in_front())
        self.assertTrue(drive._covered)

    def test_a_persons_file_chooser_is_such_a_window(self):
        drive.app_window, drive.in_front, drive.choosers = lambda **k: ("5", 0), lambda: 9, lambda: ["9"]
        drive.chooser_over = lambda: "a file chooser is up"
        self.assertEqual([drive.not_in_front(), drive._covered], ["a file chooser is up", True])

    def free_in(self, s):
        free = self.now + s
        self.busy = lambda now: 0.97 if now < free else 0.05

    def test_a_turn_begun_meanwhile_ends_it_with_its_own_answer(self):
        self.free_in(20.0)
        n = [0]

        def not_idle(*a, **k):
            n[0] += 1
            return drive.out(False, code="busy", id="local_a") if n[0] == 3 else None   # (the first ask of the second try)
        drive.not_idle = not_idle
        self.assertEqual([self.send()["code"], self.did.count("read"), self.did.count("paste")], ["busy", 1, 0])

    def test_another_page_meanwhile_is_still_not_sent_for_the_page_behind(self):
        """«not-focused» counts as its person's own work, and the second one gives the message up (the line)."""
        self.free_in(20.0)
        self.shown = [False]
        j = self.send()
        self.assertEqual([j["code"], self.did.count("read"), self.did.count("paste")], ["not-sent", 1, 0])
        self.assertIn(P.BEHIND, j["error"])

    def test_what_its_person_copies_during_the_wait_stays_theirs(self):
        real = self.fill

        def fill(*a):
            drive._restore = self.clip            # as the drive's own: kept, the text set, put back at its end
            try:
                return real(*a)
            finally:
                self.clip = drive._restore
        drive.fill = fill
        wait = drive.page_behind

        def page_behind(*a, **k):
            if drive._again:
                self.clip = b"copied meanwhile"
            return wait(*a, **k)
        drive.page_behind = page_behind
        self.busy = 0.97                          # never free: no second fill reads the clipboard anew
        self.send()
        drive.clipboard_again()                   # (main's own end)
        self.assertEqual(self.clip, b"copied meanwhile")

    def test_begun_again_it_never_takes_the_long_way(self):
        drive.fill = self.kept["fill"]
        drive.tree_fill = lambda *a: False
        drive.app_unheard = lambda: False
        drive.click_composer = lambda *a: self.fail("no time for the click's way")
        drive._again, self.end = True, self.now + drive.CLICK_KEEPS - 1
        self.assertIn("nothing was pasted", drive.fill("hello", False, "local_a"))
        drive.typed = True                        # pasted by name, and not read back in time: never said to be nowhere
        self.assertNotIn("nothing was pasted", drive.fill("hello", False, "local_a"))

    def test_a_message_with_files_is_not_begun_again(self):
        self.free_in(20.0)
        self.assertEqual([self.send(files=["/a.png"])["code"], self.did.count("read")], ["not-sent", 1])

    def test_a_text_that_went_in_is_never_pasted_again(self):
        def fill(text, prefilled, sid):
            self.did.append("paste")
            drive.typed, drive._page_was_behind = True, True   # pasted, and the page fell behind at the read-back
            return "a key or a click for the composer was not made — behind"
        drive.fill = fill
        drive.take_back = lambda text, sid: True
        drive.drop_left = lambda sid: None
        self.busy = 0.05
        self.assertEqual([self.send()["code"], self.did.count("paste")], ["not-sent", 1])

    def test_any_other_refusal_is_said_at_once(self):
        drive.fill = lambda *a: self.did.append("read") or "the composer is not empty (a draft of the owner's)"
        self.assertEqual([self.send()["code"], self.did.count("read"), self.sleeps], ["not-sent", 1, []])

    def test_a_long_text_waits_for_the_main_process_too(self):
        clear = self.now + 30.0
        self.busy = 0.05
        stood = [0]                                   # the check at the call's head passes, the paste's own does not

        def stalled():
            stood[0] += 1
            return 0.0 if stood[0] == 1 or self.now >= clear else 30.0
        drive.main_stalled = stalled
        self.assertTrue(self.send("word " * 300)["ok"])
        self.assertEqual(self.did.count("paste"), 1)
        self.assertGreaterEqual(self.now, clear)


if __name__ == "__main__":
    unittest.main()
