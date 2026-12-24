#!/usr/bin/env python3
"""test_drive_send — a message's focus, its pasted text and «Send»'s press are waited for as long as the app takes,
and a press that was not heard is asked about, never guessed (DGO-3982).

The HP, 2026-12-23, read from the tree's own log: a focus read «not focused» once, 0.3 s after it was taken
(07:11:49Z); a pasted text waited for 4 s, once (08:12:16Z: 5,171 characters; whole in the box 22–39 s after the
paste when measured, 08:51Z); «Send»'s press answered after its caller's 4 s and read as «may have been pressed»
(07:55:26Z; 08:19:39Z on the New page, a real request). Checked against a fake tree on test_drive_stall's fake clock:
what is asked, how often, and what the call keeps.

    python3 apps/bina-claude/desktop/test_drive_send.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_drive_stall as _stall   # noqa: E402 — its fake clock and a call's fixtures (Stalled); none of its tests run here

drive, tree_mod, TEXT = _stall.drive, _stall.tree_mod, _stall.TEXT


class PastedText(_stall.Stalled):
    """A message to a session: its box is focused by name and the text THIS call pasted is waited for — each as long as
    the call has time, not once. The HP, 2026-12-23: a focus read «not focused» in 0.9 s (04:28:44Z) and in 0.3 s
    (07:11:49Z), a pasted text had not arrived after 4 s (04:08:45Z, 07:18:14Z); three of the four messages were
    refused «the text is not in the composer (the click did not land in it)»."""

    FOCUSED = {"ok": True, "page_ok": True, "focused": True}
    NOT = {"ok": True, "page_ok": True, "focused": False}
    TIMED_OUT = {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"}
    FAILED_TWICE = {"ok": False, "why": "read failed twice: atspi_error: timeout from dbind (1)"}
    BUSY = {"ok": False, "why": "busy"}
    EARLIER = "an earlier message of the driver's own, pasted and never sent"

    def setUp(self):
        super().setUp()
        self.box = ""                   # what the box holds
        self.after_paste = None         # what it holds once the keys are pressed (None: as before)
        self.lands_at = None            # when the box holds the text and shows Send; None: never
        self.no_send = False            # the text is there and «Send» never shows
        self.wait_says = None           # a scripted answer to every wait
        self.wait_late = []             # …or to the first waits, one each (6 s each: a read the app answered late)
        self.focus = [self.FOCUSED]     # the focus's answers in turn (the last one for good)
        self.busy_until = 0.0           # every wait is answered «busy» until then
        self.rests = ""                 # what the driver's own record says it left in this box
        drive.resting_text = lambda sid: self.rests
        drive.clip_set = lambda b: None
        drive.press = self.press
        drive.tree = self.tree
        drive.typed = False

    def press(self, *keys, **kw):
        self.keys.extend(keys)
        if "ctrl+v" in keys and self.after_paste is not None:
            self.box = self.after_paste

    def tree(self, op, **kw):
        self.asked.append((op, kw.get("timeout")))
        if op == "focus":
            a = self.focus.pop(0) if len(self.focus) > 1 else self.focus[0]
            self.spend(24.0 if a is self.BUSY else 6.6 if a in (self.TIMED_OUT, self.FAILED_TWICE)
                       else 6.0 if a.get("looks") else 0.3)
            return dict(a, text=self.box) if a.get("ok") else dict(a)
        if self.wait_says is not None:
            return dict(self.wait_says)
        if self.wait_late:
            self.spend(6.0)
            return dict(self.wait_late.pop(0))
        if self.since() < self.busy_until:
            self.spend(16.0)
            return dict(self.BUSY)
        t = kw.get("timeout", 0)
        if self.lands_at is not None and self.since() + t >= self.lands_at:
            self.spend(max(0.0, self.lands_at - self.since()))
            return {"ok": True, "page_ok": True, "text": kw.get("text"), "send": True}
        self.spend(t)
        return {"ok": False, "why": "not yet", "page_ok": True, "text": self.box, "send": False}

    def asks(self, op):
        return len([a for a in self.asked if a[0] == op])

    def fill(self):
        return drive.tree_fill(TEXT, False, "local_s")

    # ── the pasted text ──
    def test_a_paste_that_lands_9_and_25_seconds_later_is_waited_for_and_pasted_once(self):
        for late in (9, 25):
            with self.subTest(late=late):
                self.setUp()
                self.lands_at = late
                self.assertIsNone(self.fill(), "the text is there: the send goes on")
                self.assertGreaterEqual(self.since(), late)
                self.assertLess(self.since(), late + 1.0, "…and no longer than the app took")
                self.assertGreater(self.asks("wait"), 1)
                self.assertEqual(self.keys, ["End", "ctrl+v"], "pasted once, and nothing pressed while waiting")
                self.assertTrue(drive.typed)

    def test_a_box_that_still_holds_the_drivers_own_earlier_text_is_a_paste_not_landed_yet(self):
        self.box = self.rests = self.EARLIER
        self.lands_at = 14
        self.assertIsNone(self.fill())
        self.assertEqual(self.keys, ["ctrl+a", "ctrl+v"], "its own leftover is replaced, once")
        self.assertGreater(self.asks("wait"), 1, "the box as it was before the keys: not there YET")

    def test_a_box_that_holds_some_other_text_after_the_paste_ends_the_wait(self):
        self.after_paste = "something the app made of it"
        self.assertIs(self.fill(), False, "fill's own way decides, as before")
        self.assertEqual(self.asks("wait"), 1)
        self.assertAlmostEqual(self.since(), 0.3 + drive.COPY_PATIENCE, delta=0.2)
        self.assertTrue(drive.typed, "pasted: it may rest in that box")

    def test_the_text_there_and_never_a_send_is_looked_at_a_few_times_and_no_longer(self):
        import contextlib
        import io
        self.after_paste = TEXT
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIs(self.fill(), False, "fill's own way reads it back by the clipboard")
        self.assertEqual(self.asks("wait"), 1 + drive.SEND_LOOKS, "the first look and SEND_LOOKS more")
        self.assertIn("the paste's text is in the box and the tree shows no «Send»", err.getvalue())
        self.assertNotIn("link", err.getvalue())

    def test_a_paste_that_never_lands_is_waited_for_while_its_last_ask_leaves_the_refusal_its_time_and_is_said(self):
        for busy in (False, True):
            with self.subTest(busy=busy):
                self.setUp()
                self.busy_until = 999.0 if busy else 0.0
                got = self.fill()
                self.assertIn("the text was pasted and the composer does not show it yet", got,
                              "said as it is — never fill's own way, whose paste beside this one is the message twice")
                self.assertIn("the tree could not read the box (busy)" if busy else
                              "the tree read the box on its page: 0 characters, «Send» not shown", got)
                self.assertGreater(self.asks("wait"), 3)
                self.assertGreaterEqual(drive.left(), drive.PASTE_UNTIL - drive.FILL_ASK_S - 0.5, "what the last ask left")
                self.assertLess(drive.left(), drive.PASTE_UNTIL, "…and no time given away")
                self.assertEqual(self.keys, ["End", "ctrl+v"], "pasted once")
                self.assertTrue(drive.typed, "it may still land: the caller takes it back")

    def test_a_call_with_little_time_left_waits_once(self):
        drive.started = self.clock.now - (drive.DEADLINE - 40)      # 40 s of the call left: less than PASTE_UNTIL
        self.assertIn("does not show it yet", self.fill())
        self.assertEqual(self.asks("wait"), 1)
        self.assertEqual(drive.PASTE_UNTIL, 46.0)

    def test_the_hps_measured_long_message_is_waited_for_and_sent_on(self):
        """08:51–08:53Z: pasted 48 s into its call, whole in the box 39 s later."""
        drive.started = self.clock.now - 48.0
        self.lands_at = 39.0
        self.assertIsNone(self.fill())
        self.assertEqual(self.keys, ["End", "ctrl+v"])
        self.assertGreaterEqual(drive.left(), 60, "…with a minute of the call left for Send and its record")

    def test_a_links_text_not_shown_late_in_the_call_is_fills_own_to_read_as_before(self):
        drive.started = self.clock.now - (drive.DEADLINE - 40)
        self.lands_at = 999.0
        self.assertIs(drive.tree_fill(TEXT, True, "local_s"), False, "a link's text: the clipboard reads it, nothing pasted twice")

    def test_a_focus_that_does_not_hold_late_in_the_call_is_said_and_nothing_is_pasted(self):
        """The reader: five asks of a slow app, then the click's way and its refusal, ended 226 s into a call given 200."""
        five = 5 * 0.3 + 4 * 0.4                                   # five asks of a focus not held, the pauses between
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS + five + 0.5))
        self.focus = [self.NOT]
        self.assertIs(self.fill(), False, "with the time fill's own way needs: the click's way decides")
        self.assertEqual(self.asks("focus"), 5)
        self.setUp()
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS + five - 0.5))
        self.focus = [self.NOT]
        got = self.fill()
        self.assertIn("did not take the focus by name (not focused); nothing was pasted", got)
        self.assertEqual((self.asks("focus"), self.keys, drive.typed), (5, [], False))
        self.setUp()
        drive.started = self.clock.now - (drive.DEADLINE - (drive.PASTE_UNTIL + drive.FOCUS_ASK_S + 7.0))
        self.focus = [self.TIMED_OUT, self.TIMED_OUT]
        self.assertIn("(Error: atspi_error: timeout from dbind (1)); nothing was pasted", self.fill())
        self.setUp()
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS - 0.5))
        self.focus = [self.NOT, {"ok": False, "why": "page"}]
        self.assertIn("another page", self.fill(), "another page stays its own refusal")

    def test_a_focus_asked_once_and_not_held_is_fills_own_way_whenever_that_is_as_before(self):
        for left in (drive.PASTE_UNTIL + drive.FOCUS_ASK_S - 1.0, 40.0, 5.0):   # too late for any second ask
            for says in (dict(self.NOT, looks=20, hold=6.0), self.NOT, self.TIMED_OUT, self.BUSY):
                with self.subTest(left=left, says=says):
                    self.setUp()
                    drive.started = self.clock.now - (drive.DEADLINE - left)
                    self.focus = [says]
                    self.assertIs(self.fill(), False)
                    self.assertEqual((self.asks("focus"), self.keys), (1, []))
        self.setUp()                                               # …and a server that held it whole is asked once
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS - 1.0))
        self.focus = [dict(self.NOT, looks=20, hold=6.0)]
        self.assertIs(self.fill(), False)
        self.assertEqual(self.asks("focus"), 1)

    def test_a_focus_not_held_is_asked_again_only_while_the_ask_leaves_the_paste_its_time(self):
        for left, asks in ((drive.PASTE_UNTIL + drive.FOCUS_ASK_S + 0.3 + 0.5, 2),
                           (drive.PASTE_UNTIL + drive.FOCUS_ASK_S + 0.3 - 0.5, 1)):
            with self.subTest(left=left):
                self.setUp()
                drive.started = self.clock.now - (drive.DEADLINE - left)
                self.focus = [self.NOT, self.NOT]
                self.fill()
                self.assertEqual(self.asks("focus"), asks)
        # a start's focus is asked as before: down to 30 s of the call
        self.setUp()
        drive.started = self.clock.now - (drive.DEADLINE - 40)
        self.focus = [self.NOT, self.FOCUSED]
        self.assertTrue(drive.focus_named("new")["focused"])
        self.assertEqual(self.asks("focus"), 2)

    def test_fills_own_way_is_gone_only_with_the_time_it_needs(self):
        self.after_paste = "something the app made of it"
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS + 4.3 + 0.2))
        self.assertIs(self.fill(), False, "CLICK_KEEPS and a moment left after the wait: the click's way")
        self.assertTrue(drive.typed)
        self.setUp()
        self.after_paste = "something the app made of it"
        drive.started = self.clock.now - (drive.DEADLINE - (drive.CLICK_KEEPS + 4.3 - 0.2))
        self.assertIn("does not show it yet", self.fill(), "a moment less: said, and nothing more pressed")
        self.assertEqual(self.keys, ["End", "ctrl+v"])

    def test_a_server_too_busy_to_answer_the_wait_is_asked_again(self):
        self.busy_until, self.lands_at = 30.0, 0
        self.assertIsNone(self.fill())
        self.assertEqual(self.asks("wait"), 3, "busy at 0.3 s and at 16.3 s; answered at 32.3 s")

    def test_another_page_no_composer_and_no_tree_under_the_wait_are_not_waited_on(self):
        for says, said in (({"ok": False, "why": "page"}, "another page"), ({"ok": False, "why": "no composer"}, False),
                           ({"ok": False, "why": "window"}, False)):
            with self.subTest(says=says):
                self.setUp()
                self.wait_says = says
                got = self.fill()
                self.assertEqual(self.asks("wait"), 1)
                (self.assertIn(said, got) if said else self.assertIs(got, False))

    def test_a_links_text_is_waited_for_as_before_whatever_the_box_held(self):
        # a link fills only an EMPTY box: other text in it is not the app «not there yet» (LinkText) — `was` is the paste's
        self.box = self.EARLIER
        self.assertIs(drive.tree_fill(TEXT, True, "local_s"), False)
        self.assertEqual((self.asks("wait"), self.asks("focus"), self.keys), (1, 0, []))

    def test_a_links_text_with_no_send_is_still_said_as_a_links(self):
        import contextlib
        import io
        self.box = TEXT
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIs(drive.tree_fill(TEXT, True, "local_s"), False)
        self.assertIn("the link's text is in the box", err.getvalue())

    def test_every_way_out_of_a_paste_ends_inside_the_adapters_time_with_every_question_waiting_its_whole_wait(self):
        """The reader's sum, step by step as the code makes them: the adapter ends a call at 200 s (server.mjs `kill`)."""
        grace, start = tree_mod.READ_GRACE, tree_mod.START_WAIT
        click = 6 + grace                                              # covered_by before a click: 18
        # take_back at its longest, the clipboard's way to its end (the reader): its focus, the click's read, a copy,
        # ctrl+a · pause · BackSpace · pause (0.3 + 0.4 + 0.3 + 0.8), the click's read again, the box read back, End
        take_back = drive.FOCUS_ASK_S + click + drive.COPY_PATIENCE / 2 + 1.8 + click + 0.3 + 0.4
        self.assertEqual((round(take_back, 1), drive.TAKE_BACK_S), (64.5, 64.5))
        # the text never shown: the last wait asked AGAIN (its pause, its whole wait), then take_back — a server that
        # must be started inside that ask (once after its file changed) is START_WAIT more, and not kept for
        refused = drive.DEADLINE - drive.PASTE_UNTIL + 0.4 + drive.FILL_ASK_S + take_back
        self.assertEqual((round(refused, 1), start), (184.9, 30.0))
        # fill's own way: the click's read, the box read back, the paste's margin, the text read back, toasts closed
        # and the click again (its read, the box read back), the marker's read
        own_way = click + drive.COPY_PATIENCE + 0.6 + drive.COPY_PATIENCE + (click + drive.COPY_PATIENCE) + drive.FOCUS_ASK_S
        clicked = drive.DEADLINE - drive.CLICK_KEEPS + own_way + take_back
        self.assertEqual(round(clicked, 1), 184.1)
        # the focus asked again late: its last ask begun with PASTE_UNTIL + FOCUS_ASK_S left, its server started first;
        # then the paste, its ONE wait, the refusal and take_back (a focus not held says so at once: nothing pasted)
        # any ask of a message's focus, a late server's or not, is begun with PASTE_UNTIL and its own time left
        after_focus = drive.PASTE_UNTIL + drive.FOCUS_ASK_S - drive.FOCUS_ASK_S
        pasted_late = drive.DEADLINE - after_focus + drive.FILL_ASK_S + take_back
        self.assertEqual((after_focus, round(pasted_late, 1)), (46, 184.5))
        # an unheard press asked about at the last moment it may be, the answer waited for whole: a start's refusal
        # then takes the text back; a message's is said at once
        new_asked_about = drive.DEADLINE - drive.OUTCOME_KEEPS_NEW + (drive.OUTCOME_S + 4) + take_back
        sent_asked_about = drive.DEADLINE - drive.OUTCOME_KEEPS + (drive.OUTCOME_S + 4)
        self.assertEqual((round(new_asked_about, 1), sent_asked_about), (184.5, 135.0))
        for ends in (refused, clicked, pasted_late, new_asked_about, sent_asked_about):
            self.assertLessEqual(ends + 15, 200, "15 s of margin")

    # ── the focus ──
    def test_a_focus_that_holds_at_its_third_ask_is_asked_again_and_the_text_pasted_once(self):
        self.focus, self.lands_at = [self.NOT, self.NOT, self.FOCUSED], 0
        self.assertIsNone(self.fill())
        self.assertEqual(self.asks("focus"), 3, "a server that reads once: asked again, as a start's focus is")
        self.assertEqual(self.keys, ["End", "ctrl+v"])

    def test_a_focus_that_never_holds_is_asked_five_times_and_nothing_is_pressed(self):
        self.focus = [self.NOT]
        self.assertIs(self.fill(), False, "fill's own way decides")
        self.assertEqual((self.asks("focus"), self.asks("wait"), self.keys), (5, 0, []))

    def test_a_server_that_looked_again_itself_for_its_whole_hold_is_not_asked_a_second_round(self):
        for hold in (6.0, drive.FOCUS_HELD_S):
            with self.subTest(hold=hold):
                self.setUp()
                self.focus = [dict(self.NOT, looks=20, hold=hold)]
                self.assertIs(self.fill(), False)
                self.assertEqual((self.asks("focus"), self.keys), (1, []), "its one answer already was the wait")
        self.setUp()
        self.focus, self.lands_at = [dict(self.FOCUSED, looks=3, hold=6.0)], 0
        self.assertIsNone(self.fill(), "…and one that held at its third look is simply focused")
        self.assertEqual(self.asks("focus"), 1)

    def test_a_server_whose_hold_was_cut_short_is_asked_again(self):
        """The reader: a focus that waited 9.5 s behind an earlier question had 0.5 s to look, and «looks: 2» ended it."""
        for short in (dict(self.NOT, looks=2, hold=0.5), dict(self.NOT, looks=19, hold=drive.FOCUS_HELD_S - 0.1),
                      dict(self.NOT, looks=2), dict(self.NOT, looks=2, hold="long"), dict(self.NOT, looks=2, hold=None)):
            with self.subTest(short=short):
                self.setUp()
                self.focus, self.lands_at = [short, self.FOCUSED], 0
                self.assertIsNone(self.fill())
                self.assertEqual(self.asks("focus"), 2)
        self.assertEqual(drive.FOCUS_HELD_S, 5.0)

    def test_a_focus_answered_on_another_page_is_never_pasted_into(self):
        """The reader: the app showed session T under the focus, focused T's own box, and the text was pasted there."""
        self.focus = [{"ok": True, "page_ok": False, "focused": True}]
        self.assertIn("another page", self.fill())
        self.assertEqual((self.keys, self.asks("wait"), drive.typed), ([], 0, False))

    def test_a_focus_the_app_did_not_answer_in_time_is_asked_again(self):
        self.focus, self.lands_at = [self.TIMED_OUT, self.FAILED_TWICE, self.FOCUSED], 0
        self.assertIsNone(self.fill())
        self.assertEqual(self.asks("focus"), 3)
        self.assertEqual(drive.TREE_LATE, ("Error: atspi_error: timeout from dbind", "read failed twice"))

    def test_a_wait_for_the_paste_that_the_app_did_not_answer_in_time_is_asked_again(self):
        self.wait_late, self.lands_at = [self.TIMED_OUT, self.FAILED_TWICE], 0
        self.assertIsNone(self.fill())
        self.assertEqual(self.asks("wait"), 3)
        self.assertEqual(self.keys, ["End", "ctrl+v"], "nothing pressed for it")

    def test_a_part_of_this_very_text_in_the_box_is_the_paste_arriving(self):
        """08:36:08Z and 08:36:19Z: 136, then 363 of 6,140 characters, «Send» shown."""
        self.after_paste, self.lands_at = TEXT[:9], 22.0
        self.assertIsNone(self.fill())
        self.assertGreater(self.asks("wait"), 3)
        self.assertEqual(self.keys, ["End", "ctrl+v"])
        self.setUp()
        self.after_paste, self.lands_at = TEXT[4:12], 22.0
        self.assertIsNone(self.fill(), "any part of it, not its beginning alone")
        self.setUp()
        self.after_paste, self.lands_at = TEXT[:9] + " and other words", 22.0
        self.assertIs(self.fill(), False, "a part of it with OTHER words is another text: the wait ends, as before")
        self.assertEqual(self.asks("wait"), 1)
        self.setUp()
        self.wait_says = {"ok": False, "why": "not yet", "page_ok": True, "text": TEXT[:9], "send": True}
        self.assertIs(drive.tree_fill(TEXT, True, "local_s"), False, "a LINK's text read in part ends its wait, as before")
        self.assertEqual(self.asks("wait"), 1)

    def test_a_links_wait_is_as_it_was_busy_alone_is_asked_again(self):
        self.wait_late, self.lands_at = [self.TIMED_OUT, self.FAILED_TWICE], 0
        self.assertIs(drive.tree_fill(TEXT, True, "local_s"), False, "the clipboard's way reads a link's text: no tree needed")
        self.assertEqual((self.asks("wait"), self.keys), (1, []))

    def test_what_is_late_is_only_what_says_nothing_of_the_page(self):
        late = [self.BUSY, self.TIMED_OUT, self.FAILED_TWICE]
        other = [None, {}, {"ok": True}, {"ok": True, "why": "busy"}, {"ok": False}, {"ok": False, "why": None},
                 {"ok": False, "why": "page"}, {"ok": False, "why": "not yet"}, {"ok": False, "why": "no composer"},
                 {"ok": False, "why": "window"}, {"ok": False, "why": "app"}, {"ok": False, "why": "bus"},
                 {"ok": False, "why": "atspi_error: timeout from dbind"}, {"ok": False, "why": "a read failed twice"},
                 {"ok": False, "why": "RuntimeError: the page changed under set_model"}, {"ok": False, "why": "unknown"}]
        self.assertEqual([drive.tree_late(t) for t in late], [True] * 3)
        self.assertEqual([drive.tree_late(t) for t in other], [False] * len(other))

    def test_any_other_error_of_the_focus_is_said_at_once(self):
        for says in ({"ok": False, "why": "RuntimeError: the page changed"}, {"ok": False, "why": "no composer"},
                     {"ok": False, "why": "atspi_error: timeout from dbind"}, {"ok": False, "why": None}, None):
            with self.subTest(says=says):
                self.setUp()
                self.focus = [says, self.FOCUSED] if says is not None else None
                if says is None:
                    drive.tree = lambda op, **kw: None
                self.assertIs(self.fill(), False)
                self.assertEqual(self.keys, [])
                if says is not None:
                    self.assertEqual(self.asks("focus"), 1)

    def test_a_late_focus_is_asked_again_only_while_the_ask_leaves_what_fills_own_way_needs(self):
        gate = drive.PASTE_UNTIL + drive.FOCUS_ASK_S               # read after the late answer, before the next ask
        for says, cost in ((self.TIMED_OUT, 6.6), (self.BUSY, 24.0)):
            with self.subTest(says=says):
                self.setUp()
                drive.started = self.clock.now - (drive.DEADLINE - (gate + cost - 0.5))
                self.focus = [says, self.FOCUSED]
                self.assertIs(self.fill(), False, "half a second less than the gate: asked once, fill's own way decides")
                self.assertEqual((self.asks("focus"), self.keys), (1, []))
                self.setUp()
                drive.started = self.clock.now - (drive.DEADLINE - (gate + cost + 0.5))
                self.focus, self.lands_at = [says, self.FOCUSED], 0
                self.assertIsNone(self.fill())
                self.assertEqual(self.asks("focus"), 2)
        # a start's focus keeps FOCUS_KEEPS, as before: with 100 s left it is asked again
        self.setUp()
        drive.started = self.clock.now - (drive.DEADLINE - 100)
        self.focus = [self.BUSY, self.FOCUSED]
        self.assertTrue(drive.focus_named("new")["focused"])
        self.assertEqual(self.asks("focus"), 2)

    def test_a_busy_focus_is_asked_again_and_the_send_goes_on(self):
        self.focus, self.lands_at = [self.BUSY, self.FOCUSED], 0
        self.assertIsNone(self.fill())
        self.assertEqual(self.asks("focus"), 2)

    def test_another_page_at_the_focus_is_refused_and_nothing_pressed(self):
        self.focus = [{"ok": False, "why": "page"}]
        self.assertIn("another page", self.fill())
        self.assertEqual((self.asks("focus"), self.keys), (1, []))

    def test_an_owners_draft_in_the_box_is_refused_untouched_as_before(self):
        self.box = "a draft of the owner's"
        self.assertIn("the composer is not empty", self.fill())
        self.assertEqual((self.keys, self.asks("wait")), ([], 0))


class SendPress(_stall.Stalled):
    """«Send» is pressed by name with a wait its server's reads fit in, and a press the server says it did NOT make is
    asked again. The HP, 2026-12-23 07:55:17Z: the reads before the press took 8.7 s, the answer («timeout from dbind»,
    nothing pressed) left after the 4 s its caller waited, the caller read «unknown», and the message rested in the
    box of its session, never to be sent again («Return pressed, but the transcript does not show the text yet»)."""

    OK = {"ok": True, "pressed": "Send"}
    TIMED_OUT = {"ok": False, "why": "RuntimeError: atspi_error: timeout from dbind (1)", "pressed": False}
    DBIND = {"ok": False, "why": "Error: atspi_error: timeout from dbind (1)", "pressed": False}
    TWICE = {"ok": False, "why": "read failed twice: atspi_error: timeout from dbind (1)", "pressed": False}
    LATE = {"ok": False, "why": "late", "pressed": False}
    UNKNOWN = {"ok": False, "why": "unknown"}
    GLOBALS = ("_tree", "_sending", "pressed", "_closed_menu", "forget_left")

    def setUp(self):
        super().setUp()
        self.was = {k: getattr(drive, k) for k in self.GLOBALS}
        self.says = [self.OK]           # the press's answers in turn (the last one for good); each costs 8.7 s
        self.became, self.outcomes, self.ids = [], [], []   # what an outcome says in turn; the names asked of; the presses' own
        self.raw = None
        drive._tree, drive._sending, drive.pressed, drive._closed_menu = object(), TEXT, False, False
        drive.forget_left = lambda: None
        drive.tree = self.tree

    def tearDown(self):
        for k, v in self.was.items():
            setattr(drive, k, v)
        super().tearDown()

    def tree(self, op, **kw):
        self.asked.append((op, kw.get("timeout"), kw.get("text"), kw.get("name"), kw.get("page")))
        if op == "outcome":
            self.spend(0.7)
            self.outcomes.append(kw.get("of"))
            if self.raw is not None:                # the outcome's answer itself, as the client gave it
                return self.raw
            was = self.became.pop(0) if self.became else None
            return was if was is None or "why" in was and "was" not in was and was.get("ok") is False and was.get("why") in (
                "no such question", "gone", "busy") else {"ok": True, "was": was}
        if op != "press":
            return {"ok": True, "menu": 0, "dialog": []}
        self.ids.append(kw.get("id"))
        self.spend(8.7)
        return dict(self.says.pop(0) if len(self.says) > 1 else self.says[0])

    def presses(self):
        return [a for a in self.asked if a[0] == "press"]

    def test_every_press_names_itself_anew(self):
        self.says = [self.DBIND, self.LATE, self.OK]
        drive.enter("local_s")
        self.assertEqual(len(set(self.ids)), 3)
        self.assertTrue(all(isinstance(i, str) and len(i) == 32 for i in self.ids))

    def test_a_press_not_heard_is_asked_what_became_of_it_and_one_that_pressed_nothing_is_said_so(self):
        """08:19:39Z: the server read for 16.7 s, found another text and pressed nothing; its caller had left."""
        self.says, self.became = [self.UNKNOWN], [{"ok": False, "why": "text", "pressed": False}]
        self.assertIn("does not hold this message", drive.enter("local_s"))
        self.assertEqual((self.outcomes, self.outcomes == self.ids, drive.pressed, self.keys), (self.ids, True, False, []))
        self.assertEqual([a[1] for a in self.asked if a[0] == "outcome"], [drive.OUTCOME_S])

    def test_one_that_pressed_nothing_because_the_app_was_late_is_pressed_again(self):
        self.says, self.became = [self.UNKNOWN, self.OK], [self.DBIND]
        self.assertIsNone(drive.enter("local_s"))
        self.assertEqual((len(self.presses()), drive.pressed, self.keys), (2, True, []))

    def test_one_that_did_press_goes_on(self):
        self.says, self.became = [self.UNKNOWN, self.DBIND], [self.OK]
        self.assertIsNone(drive.enter("local_s"))
        self.assertEqual((len(self.presses()), drive.pressed), (1, True))

    def test_an_outcome_that_is_not_that_questions_answer_leaves_it_unknown(self):
        for became in ({"ok": False, "why": "no such question"}, {"ok": False, "why": "gone"}, {"ok": False, "why": "busy"},
                       None, self.UNKNOWN):
            with self.subTest(became=became):
                self.setUp()
                self.says, self.became = [self.UNKNOWN, self.OK], [became]
                self.assertIsNone(drive.enter("local_s"))
                self.assertEqual((len(self.presses()), drive.pressed, self.keys), (1, True, []),
                                 "it may have been pressed: nothing more is pressed, said() decides")

    def test_late_in_the_call_the_outcome_is_not_asked(self):
        for sid, keeps in (("local_s", drive.OUTCOME_KEEPS), (None, drive.OUTCOME_KEEPS_NEW)):
            for left, asked in ((keeps + 8.7 + 0.5, 1), (keeps + 8.7 - 0.5, 0)):
                with self.subTest(sid=sid, left=left):
                    self.setUp()
                    drive.started = self.clock.now - (drive.DEADLINE - left)
                    self.says, self.became = [self.UNKNOWN], [self.DBIND]
                    drive.enter(sid)
                    self.assertEqual(len(self.outcomes), asked)
        self.assertEqual((drive.OUTCOME_S, drive.OUTCOME_KEEPS, drive.OUTCOME_KEEPS_NEW), (8.0, 27.0, 42.0))

    def test_an_outcome_that_does_not_say_ok_or_carries_no_answer_changes_nothing(self):
        for raw in ({"ok": False, "was": dict(self.DBIND)}, {"ok": True}, {"ok": True, "was": None},
                    {"ok": True, "was": "pressed"}, {"ok": True, "was": [dict(self.DBIND)]}):
            with self.subTest(raw=raw):
                self.setUp()
                self.says, self.raw = [self.UNKNOWN, self.OK], raw
                self.assertIsNone(drive.enter("local_s"))
                self.assertEqual((len(self.presses()), drive.pressed, self.keys), (1, True, []), "«unknown», as it was")

    def test_an_answer_that_was_heard_is_never_asked_about(self):
        for says in (self.OK, self.DBIND, self.LATE, {"ok": False, "why": "page", "pressed": False}):
            with self.subTest(says=says):
                self.setUp()
                self.says = [says]
                drive.enter("local_s")
                self.assertEqual(self.outcomes, [])

    def test_the_press_is_asked_with_the_wait_its_servers_reads_need(self):
        self.assertIsNone(drive.enter("local_s"))
        self.assertEqual(self.presses(), [("press", drive.PRESS_ASK_S, TEXT, "Send", "local_s")])
        self.assertEqual((drive.pressed, self.keys), (True, []))
        self.assertEqual(drive.PRESS_ASK_S, 12.0, "and the tree's own 4 s: a wait of 16 s where 8.7 s were measured")

    def test_a_press_its_server_did_not_make_because_the_app_was_late_is_asked_again(self):
        for first in (self.DBIND, self.TWICE, self.LATE):
            with self.subTest(first=first["why"]):
                self.setUp()
                self.says = [first, self.OK]
                self.assertIsNone(drive.enter("local_s"), "pressed at the second ask: the send goes on")
                self.assertEqual(len(self.presses()), 2)
                self.assertEqual((drive.pressed, self.keys), (True, []), "by name: no Return")

    def test_it_is_asked_three_times_and_no_more_and_then_nothing_was_sent(self):
        self.says = [self.DBIND]
        why = drive.enter("local_s")
        self.assertIn("«Send» could not be pressed by name", why)
        self.assertIn("nothing was sent", why)
        self.assertEqual((len(self.presses()), drive.pressed, self.keys), (drive.PRESS_ASKS, False, []))
        self.assertEqual(drive.PRESS_ASKS, 3)

    def test_an_answer_that_was_lost_is_never_asked_again(self):
        self.says = [self.UNKNOWN, self.OK]
        self.assertIsNone(drive.enter("local_s"))
        self.assertEqual((len(self.presses()), drive.pressed, self.keys), (1, True, []),
                         "it may have been pressed: said() decides, nothing more is pressed")

    def test_a_refusal_that_does_not_say_nothing_was_pressed_is_never_asked_again(self):
        """An older server's error names no `pressed`: it stays one ask, and its refusal."""
        for says in ({"ok": False, "why": "Error: atspi_error: timeout from dbind (1)"},
                     {"ok": False, "why": "late"}, {"ok": False, "why": "busy"},
                     {"ok": False, "why": "late", "pressed": None}, {"ok": False, "why": "late", "pressed": "Send"}):
            with self.subTest(says=says):
                self.setUp()
                self.says = [says, self.OK]
                self.assertIn("could not be pressed by name", drive.enter("local_s"))
                self.assertEqual((len(self.presses()), drive.pressed, self.keys), (1, False, []))

    def test_another_page_another_text_or_any_other_error_is_never_asked_again(self):
        for says, said in (({"ok": False, "why": "page", "pressed": False}, "another page"),
                           ({"ok": False, "why": "window", "pressed": False}, "another page"),
                           ({"ok": False, "why": "text", "pressed": False}, "does not hold this message"),
                           ({"ok": False, "why": "composer", "pressed": False}, "could not be pressed by name"),
                           ({"ok": False, "why": "RuntimeError: the page changed", "pressed": False}, "could not be pressed")):
            with self.subTest(says=says["why"]):
                self.setUp()
                self.says = [says, self.OK]
                self.assertIn(said, drive.enter("local_s"))
                self.assertEqual((len(self.presses()), drive.pressed, self.keys), (1, False, []))

    def test_late_in_the_call_it_is_not_asked_again(self):
        gate = drive.ENTER_KEEPS + drive.PRESS_ASK_S + 4
        for left, asks in ((gate + 8.7 + 0.5, 2), (gate + 8.7 - 0.5, 1)):
            with self.subTest(left=left):
                self.setUp()
                drive.started = self.clock.now - (drive.DEADLINE - left)
                self.says = [self.DBIND, self.OK]
                drive.enter("local_s")
                self.assertEqual(len(self.presses()), asks)
        self.assertEqual((drive.ENTER_KEEPS, drive.LANDED), (70.0, 60), "the app's record of the message is waited for after it")

    def test_send_not_found_goes_on_as_before(self):
        self.says = [{"ok": False, "why": "no button 'Send' in the composer's row", "pressed": False, "buttons": []}]
        self.assertIsNone(drive.enter("local_s"))
        self.assertEqual((len(self.presses()), self.keys, drive.pressed), (1, ["Return"], True),
                         "nothing up over the app: Return, once")


if __name__ == "__main__":
    unittest.main(verbosity=0)
