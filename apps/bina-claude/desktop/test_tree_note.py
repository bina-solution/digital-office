#!/usr/bin/env python3
"""test_tree_note — desktop/tree's server keeps a line per question that ACTS, per read that was refused, and per
server that came to listen (DGO-3982).

The server had no log. Twice on 2026-12-22 (17:37:55Z, 21:48:45Z) a set_model's answer came after its caller stopped
listening — «the model Haiku 5.5 could not be set (unknown)» — and where its 24 s went could only be inferred from the
next call's first read. Checked here: what a line holds (the question, its seconds, how it ended, when it pressed,
whether its caller still listened), what it never holds (a composer's text), that a read that was answered writes
none and one that was refused writes one line a run, that the file stays small and the user's own, and that a log
that cannot be written fails no question.
    python3 apps/bina-claude/desktop/test_tree_note.py
"""
import inspect
import json
import os
import stat
import tempfile
import time
import types
import unittest

import test_tree_model as base

tree_mod = base.tree_mod


def lines():
    with open(tree_mod.LOG, encoding="utf-8") as f:
        return [json.loads(x) for x in f.read().splitlines()]


class Note(unittest.TestCase):
    def setUp(self):
        self.keep = tree_mod.LOG
        tree_mod.LOG = os.path.join(tempfile.mkdtemp(), "tree.log")
        getattr(tree_mod, "_RUN", {}).clear()      # no run of a read's refusals is carried from the test before

    def tearDown(self):
        tree_mod.LOG = self.keep

    def test_a_question_that_acts_is_one_line_with_its_seconds_its_end_and_its_presses(self):
        q = {"op": "set_model", "name": "Haiku 5.5", "more": False, "page": "new", "until": time.time() + 5}
        a = {"ok": False, "why": "TimeoutError: set_model ran out of its 15 s before 'Haiku 5.5' showed"}
        tree_mod.note(q, a, 26.44, [[0.9, "press"], [15.0, "error"], [16.2, "close"]])
        got = lines()
        self.assertEqual(len(got), 1)
        at, to_end = got[0].pop("at"), got[0].pop("to_end")
        self.assertRegex(at, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertAlmostEqual(to_end, 5.0, delta=0.5, msg="what its caller's wait still had when it was answered")
        self.assertEqual(got[0], {"op": "set_model", "name": "Haiku 5.5", "page": "new", "s": 26.4, "ok": False,
                                  "why": a["why"], "heard": True,
                                  "marks": [[0.9, "press"], [15.0, "error"], [16.2, "close"]]})

    def test_an_answer_that_comes_after_its_callers_until_says_it_was_not_heard(self):
        tree_mod.note({"op": "set_model", "name": "Haiku 5.5", "until": time.time() - 0.5}, {"ok": True}, 24.6)
        self.assertIs(lines()[0]["heard"], False, "the «unknown» its caller got")
        self.assertLess(lines()[0]["to_end"], 0, "…and by how much")
        tree_mod.note({"op": "press", "name": "Send"}, {"ok": True}, 0.2)
        self.assertIs(lines()[1]["heard"], True, "a question that named no end is heard whenever it is answered")
        self.assertNotIn("to_end", lines()[1])

    def test_an_answer_its_caller_was_no_longer_there_for_says_it_was_not_heard(self):
        # the socket refused the answer (a drive process killed before its `until`): the clock alone would say heard
        tree_mod.note({"op": "set_model", "name": "Haiku 5.5", "until": time.time() + 9}, {"ok": True}, 3.0, (), False)
        tree_mod.note({"op": "set_model", "name": "Haiku 5.5", "until": time.time() + 9}, {"ok": True}, 3.0, (), True)
        self.assertEqual([g["heard"] for g in lines()], [False, True])

    def test_a_refusal_keeps_its_fixed_words_and_never_what_the_app_named(self):
        # as the tree itself words them: a name by %r (whichever marks repr picks), a dialog in «»
        titles = ("a plain title", "the owner's own title", 'he said "go"', 'both "this" and the owner\'s', "«quoted» too")
        dialogs = ["Trust the folder secret-plan?", "Another «one»"]
        said = []
        for t in titles:
            owner = "More options for " + t
            said += [("close_menu", "the menu of %r did not close" % owner, "the menu of … did not close"),
                     ("close_menu", "the menu of %r was pressed, and its close was not read in its caller's wait" % owner,
                      "the menu of … was pressed, and its close was not read in its caller's wait"),
                     ("open_window", "RuntimeError: nothing to press on %r: its only action is a context menu" % owner,
                      "RuntimeError: nothing to press on …: its only action is a context menu"),
                     ("press", "no button %r in the composer's row" % owner, "no button … in the composer's row")]
        for op in ("press", "set_model", "set_folder", "cancel_dialog"):
            said += [(op, "a dialog is up («%s»): nothing pressed" % "», «".join(dialogs), "a dialog is up (…): nothing pressed"),
                     (op, "the app asked «%s» — cancelled by its own «Cancel»: nothing changed" % dialogs[0],
                      "the app asked …: nothing changed"),
                     (op, "the app asked «%s" % dialogs[1], "the app asked …")]
        for op, why, kept in said:
            with self.subTest(op=op, why=why):
                tree_mod.LOG = os.path.join(tempfile.mkdtemp(), "tree.log")
                tree_mod.note({"op": op, "name": "x"}, {"ok": False, "why": why}, 1.0)
                self.assertEqual(lines()[0]["why"], kept)
                with open(tree_mod.LOG, encoding="utf-8") as f:
                    raw = f.read()
                for private in ("title", "said", "both", "quoted", "secret", "Another", "More options"):
                    self.assertNotIn(private, raw)

    def test_a_models_an_efforts_and_a_folders_own_name_stays_in_its_refusal(self):
        for op, why in (("set_model", "TimeoutError: set_model ran out of its %g s before %r showed" % (15, "Haiku 5.5")),
                        ("set_model", "the button reads %r, not %r" % ("Model: Opus 5.5 Extra", "Haiku 5.5")),
                        ("set_model", "no model named %r in its menu" % "Haiku 9"),
                        ("set_effort", "no effort named %r in its menu" % "Extra high"),
                        ("set_folder", "not a path: %r" % "office")):
            with self.subTest(op=op, why=why):
                self.assertEqual(tree_mod.fixed(why, op), why, "the app's own menu, or what the caller asked for")

    def test_a_refusal_that_quotes_nothing_is_kept_whole(self):
        for op in ("press", "set_model", "close_menu"):
            for why in ("late", "unknown", "a menu is up and 2 button(s) say they opened it",
                        "the composer's row was not found in its caller's wait", ""):
                self.assertEqual(tree_mod.fixed(why, op), why)
        self.assertEqual(tree_mod.fixed(None, "press"), "")

    def test_a_read_that_was_answered_writes_no_line(self):
        for op in tree_mod.READS + ("ping",):
            tree_mod.note({"op": op, "page": "new", "text": "words"}, {"ok": True}, 0.3)
        self.assertFalse(os.path.exists(tree_mod.LOG))

    # A read that sends its caller off the tree's way is said (DGO-3982): msg 7312's send went the click's way with the
    # server up, and no line says what its focus had been answered
    def test_a_read_that_was_refused_is_one_line_with_its_fixed_words_and_nothing_it_carried(self):
        q = {"op": "wait", "page": "local_abc", "text": "the owner's own draft", "title": "a title", "name": "a name",
             "until": time.time() + 5}
        tree_mod.note(q, {"ok": False, "why": "page", "text": "the owner's own draft"}, 1.26)
        got = lines()
        self.assertEqual(len(got), 1)
        got[0].pop("at"), got[0].pop("to_end")
        self.assertEqual(got[0], {"op": "wait", "name": "", "page": "local_abc", "s": 1.3, "ok": False, "why": "page",
                                  "heard": True, "marks": []})
        with open(tree_mod.LOG, encoding="utf-8") as f:
            raw = f.read()
        for word in ("draft", "a title", "a name"):
            self.assertNotIn(word, raw)

    def test_every_read_that_was_refused_is_said(self):
        for op in tree_mod.READS:
            tree_mod.note({"op": op, "page": "new"}, {"ok": False, "why": "app"}, 0.2)
        self.assertEqual([(g["op"], g["why"]) for g in lines()], [(op, "app") for op in tree_mod.READS])

    def clocked(self):
        """note()'s wall clock in the test's hand: → the clock (its `now` is set by the test)."""
        clock = types.SimpleNamespace(now=5_000_000.0)
        keep = tree_mod.time
        tree_mod.time = types.SimpleNamespace(time=lambda: clock.now, strftime=time.strftime, gmtime=time.gmtime,
                                              monotonic=time.monotonic)
        self.addCleanup(setattr, tree_mod, "time", keep)
        getattr(tree_mod, "_RUN", {}).clear()
        return clock

    def test_a_wait_still_waiting_is_said_by_lengths_only(self):
        clock = self.clocked()
        q = {"op": "wait", "page": "new", "text": "eleven word"}
        still = {"ok": False, "why": "not yet", "text": "four", "send": False}
        for _ in range(4):                         # asked again every 2 s (late_page): one line, not four
            tree_mod.note(q, dict(still), 2.0)
            clock.now += 2.0
        self.assertEqual(len(lines()), 1)
        clock.now += tree_mod.REPEAT_S             # still waiting a while later: said again
        tree_mod.note(q, dict(still), 2.0)
        tree_mod.note({**q, "page": "local_abc"}, dict(still), 2.0)   # another page's wait is its own run
        got = lines()
        self.assertEqual([(g["op"], g["page"], g["why"], g["box"], g["want"], g["send"]) for g in got],
                         [("wait", "new", "not yet", 4, 11, False)] * 2 + [("wait", "local_abc", "not yet", 4, 11, False)])
        raw = json.dumps(got)
        self.assertNotIn("eleven", raw)
        self.assertNotIn("four", raw)

    def test_a_wait_whose_box_changed_is_another_answer_and_a_line_of_its_own(self):
        # the reader: empty, then holding the text with no «Send» — the difference the drive's link_text acts on
        clock = self.clocked()
        q = {"op": "wait", "page": "new", "text": "eleven word"}
        for box, send in (("", False), ("", False), ("part", False), ("eleven word", False), ("eleven word", False),
                          ("eleven word", True)):
            tree_mod.note(q, {"ok": False, "why": "not yet", "text": box, "send": send}, 0.4)
            clock.now += 0.4
        self.assertEqual([(g["box"], g["want"], g["send"]) for g in lines()],
                         [(0, 11, False), (4, 11, False), (11, 11, False), (11, 11, True)])

    def test_a_reads_same_refusal_again_is_one_run_its_first_line_then_one_in_a_while(self):
        # the reader: a new page's `wait` is asked every 0.12 s for 12 s while the app still shows the page before it —
        # 80 «page» lines a start, and 14 such starts pushed every act out of the log
        clock = self.clocked()
        for _ in range(100):
            tree_mod.note({"op": "wait", "page": "new", "text": "words"}, {"ok": False, "why": "page"}, 0.0)
            clock.now += 0.12
        self.assertEqual([(g["op"], g["why"]) for g in lines()], [("wait", "page")] * 2, "at 0 s and once past 10 s")
        tree_mod.note({"op": "state", "page": "new"}, {"ok": False, "why": "page"}, 0.0)      # another question: its own
        tree_mod.note({"op": "wait", "page": "new"}, {"ok": False, "why": "composer"}, 0.0)   # another answer: its own
        self.assertEqual([(g["op"], g["why"]) for g in lines()][2:], [("state", "page"), ("wait", "composer")])

    def test_an_act_between_two_reads_ends_the_run(self):
        clock = self.clocked()
        refused = ({"op": "focus", "page": "local_abc"}, {"ok": False, "why": "window"}, 0.1)
        tree_mod.note(*refused)
        tree_mod.note(*refused)
        tree_mod.note({"op": "press", "name": "Send", "page": "local_abc"}, {"ok": True}, 0.2)
        clock.now += 1.0
        tree_mod.note(*refused)
        self.assertEqual([g["op"] for g in lines()], ["focus", "press", "focus"])

    def test_every_act_is_a_line_however_often(self):
        self.clocked()
        for _ in range(3):
            tree_mod.note({"op": "close_menu"}, {"ok": False, "why": "a menu is up and 0 button(s) say they opened it"}, 0.6)
        self.assertEqual(len(lines()), 3)

    def test_a_read_a_replaced_server_refused_or_answered_too_late_is_said(self):
        self.clocked()
        tree_mod.note({"op": "state", "page": "new"}, {"ok": False, "why": "stale"}, 0.0)
        tree_mod.note({"op": "state", "page": "new"}, {"ok": False, "why": "late"}, 0.0)
        self.assertEqual([g["why"] for g in lines()], ["stale", "late"])

    def test_a_focus_that_did_not_hold_is_said_and_one_that_held_is_not(self):
        tree_mod.note({"op": "focus", "page": "new"}, {"ok": True, "focused": True, "text": "words"}, 0.3)
        self.assertFalse(os.path.exists(tree_mod.LOG))
        tree_mod.note({"op": "focus", "page": "new"}, {"ok": True, "focused": False, "text": "words"}, 0.3)
        got = lines()
        self.assertEqual([(g["op"], g["ok"], g["focused"], g["why"]) for g in got], [("focus", True, False, "")])
        self.assertNotIn("words", json.dumps(got))
        tree_mod.note({"op": "state", "page": "new"}, {"ok": True, "focused": False}, 0.3)
        self.assertEqual(len(lines()), 1, "a state that reads «not focused» took no focus: no line")

    def test_a_focus_that_did_not_hold_says_whether_its_window_was_the_active_one(self):
        """The HP, 2026-12-23 04:28:44Z: «focus» ok, focused false — and nothing said whether its window was active."""
        for active in (False, True, None):
            if os.path.exists(tree_mod.LOG):
                os.remove(tree_mod.LOG)
            tree_mod._RUN.clear()
            tree_mod.note({"op": "focus", "page": "new"}, {"ok": True, "focused": False, "active": active, "text": "words"}, 0.3)
            self.assertEqual([(g["focused"], g["active"]) for g in lines()], [(False, active)])

    def test_a_focus_whose_window_changed_between_two_asks_is_a_line_of_its_own_and_no_other_question_says_it(self):
        self.clocked()
        for active in (False, False, True, None, "a word"):
            tree_mod.note({"op": "focus", "page": "new"}, {"ok": True, "focused": False, "active": active}, 0.3)
        self.assertEqual([g["active"] for g in lines()], [False, True, None],
                         "the same answer again is one run; another window state is another answer; never a word")
        tree_mod.note({"op": "state", "page": "new"}, {"ok": False, "why": "page", "active": True}, 0.3)
        self.assertNotIn("active", lines()[-1], "a focus's fact alone")

    def test_the_focus_itself_reads_its_windows_state_only_when_it_did_not_hold(self):
        import types
        ACTIVE = "active"

        def a_tree(focused, scope):
            t = tree_mod.Tree.__new__(tree_mod.Tree)
            t.grabbed = []
            t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
                Component=types.SimpleNamespace(grab_focus=t.grabbed.append), StateType=types.SimpleNamespace(ACTIVE=ACTIVE)))
            t.r = types.SimpleNamespace(box="BOX", scope=scope)
            t._on_page = lambda page, frame=None, title=None: {"ok": True}
            t.state = lambda page, frame=None, title=None: {"ok": True, "focused": focused}
            return t

        def frame(states):
            if isinstance(states, Exception):
                def raises():
                    raise states
                return types.SimpleNamespace(get_state_set=raises)
            return types.SimpleNamespace(get_state_set=lambda: types.SimpleNamespace(contains=lambda s: s in states))
        self.assertEqual(a_tree(True, frame([])).focus("new"), {"ok": True, "focused": True}, "held: nothing more read")
        self.assertEqual(a_tree(False, frame([])).focus("new"), {"ok": True, "focused": False, "active": False})
        self.assertEqual(a_tree(False, frame([ACTIVE])).focus("new"), {"ok": True, "focused": False, "active": True})
        self.assertEqual(a_tree(False, None).focus("new")["active"], None, "no window of its own to read")
        self.assertEqual(a_tree(False, frame(RuntimeError("gone"))).focus("new")["active"], None, "never the focus's failure")
        t = a_tree(False, frame([]))
        t.focus("new")
        self.assertEqual(t.grabbed, ["BOX"], "taken once")

    def test_a_read_refused_with_an_errors_own_words_keeps_nothing_it_quoted(self):
        self.clocked()                             # as the server words an error: its type, then what it said
        tree_mod.note({"op": "state", "page": "new", "title": "My secret plan"},
                      {"ok": False, "why": "KeyError: 'My secret plan' (2 windows)"}, 0.2)
        # …and one whose closing mark the cut of its length took: everything after the one mark goes (the reader)
        tree_mod.note({"op": "frames"}, {"ok": False, "why": "RuntimeError: no window titled 'My secret pla"}, 0.2)
        got = lines()
        self.assertEqual([g["why"] for g in got], ["KeyError: … (2 windows)", "RuntimeError: no window titled …"])
        self.assertNotIn("secret", json.dumps(got))

    def test_one_mark_alone_cuts_all_after_it_for_every_question(self):
        self.assertEqual(tree_mod.fixed("no button 'More options for my pla", "press"), "no button …")
        self.assertEqual(tree_mod.fixed("a dialog is up («Delete my pla", "set_model"), "a dialog is up (…")
        self.assertEqual(tree_mod.fixed("its caller's wait ended", "press"), "its caller's wait ended",
                         "an apostrophe inside a word quotes nothing")

    def test_a_servers_start_is_one_line_with_its_seconds_and_whether_it_found_the_app(self):
        found = types.SimpleNamespace(r=types.SimpleNamespace(app=object(), error=""))
        absent = types.SimpleNamespace(r=types.SimpleNamespace(app=None, error="app"))
        tree_mod.note_start(found, age=7.26)
        tree_mod.note_start(absent, age=31.04)
        tree_mod.note_start(types.SimpleNamespace(), age=None)   # a tree with no reader: a line, never an error
        got = lines()
        self.assertEqual([(g["op"], g["ok"], g["why"], g["name"], g["page"]) for g in got],
                         [("serve", True, "", "", ""), ("serve", False, "app", "", ""), ("serve", False, "", "", "")])
        self.assertEqual([g["s"] for g in got[:2]], [7.3, 31.0])
        self.assertEqual(os.stat(tree_mod.LOG).st_mode & 0o777, 0o600)

    def test_a_start_whose_log_cannot_be_written_or_whose_age_cannot_be_read_fails_nothing(self):
        tree_mod.LOG = os.path.join(tempfile.mkdtemp(), "no-such-folder", "tree.log")
        tree_mod.note_start(types.SimpleNamespace(r=None), age="not a number")      # no exception
        tree_mod.note_start(None)

    @unittest.skipUnless(os.path.exists("/proc/self/stat"), "this process's start is read from /proc")
    def test_this_processes_own_age_is_read_to_the_tenth(self):
        age = tree_mod._age()
        self.assertIsInstance(age, float)
        with open("/proc/self/stat", encoding="ascii") as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        began = time.clock_gettime(time.CLOCK_BOOTTIME) - ticks / os.sysconf("SC_CLK_TCK")
        self.assertAlmostEqual(age, began, delta=0.5)
        self.assertTrue(0 <= age < 3600, age)

    def test_the_server_says_its_start_once_it_listens(self):
        src = inspect.getsource(tree_mod.serve)
        self.assertLess(src.index("srv.listen("), src.index("note_start(tree)"))
        self.assertLess(src.index("note_start(tree)"), src.index("srv.accept()"))

    def test_every_question_that_presses_is_one_that_acts(self):
        for op in ("press", "set_model", "set_effort", "set_folder", "open_window", "close_window"):
            self.assertIn(op, tree_mod.ACTS)       # the client's own list of what is asked once (ask)
        self.assertFalse(set(tree_mod.ACTS) & set(tree_mod.READS))

    def test_a_composers_text_is_never_written(self):
        q = {"op": "press", "name": "Send", "page": "local_abc", "text": "the owner's own draft", "title": "a title"}
        tree_mod.note(q, {"ok": True, "pressed": "Send", "text": "the owner's own draft"}, 0.4)
        with open(tree_mod.LOG, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("draft", raw)
        self.assertNotIn("a title", raw)
        self.assertEqual(lines()[0]["name"], "Send")

    def test_a_folder_is_named_by_its_path_and_a_long_name_is_cut(self):
        tree_mod.note({"op": "set_folder", "path": "/home/x/office", "page": "new"}, {"ok": True}, 3.0)
        tree_mod.note({"op": "press", "name": "n" * 500}, {"ok": False, "why": "w" * 500}, 1.0)
        got = lines()
        self.assertEqual(got[0]["name"], "/home/x/office")
        self.assertEqual((len(got[1]["name"]), len(got[1]["why"])), (80, 160))

    def test_past_its_size_the_older_half_goes_and_every_line_left_is_whole(self):
        for i in range(3):
            tree_mod.note({"op": "press", "name": "first-%d" % i}, {"ok": True}, 0.1)
        with open(tree_mod.LOG, "a", encoding="utf-8") as f:
            while f.tell() <= tree_mod.LOG_MAX:
                f.write(json.dumps({"op": "press", "name": "filler", "why": "x" * 100}) + "\n")
        tree_mod.note({"op": "press", "name": "last"}, {"ok": True}, 0.1)
        self.assertLessEqual(os.path.getsize(tree_mod.LOG), tree_mod.LOG_MAX // 2 + 400)
        got = lines()                              # every line parses: none cut in the middle
        self.assertEqual(got[-1]["name"], "last")
        self.assertNotIn("first-0", [g["name"] for g in got])

    def test_the_file_is_its_users_own(self):
        tree_mod.note({"op": "press", "name": "Send"}, {"ok": True}, 0.1)
        self.assertEqual(stat.S_IMODE(os.stat(tree_mod.LOG).st_mode), 0o600)

    def test_a_file_that_was_already_there_and_wider_becomes_its_users_own(self):
        with open(tree_mod.LOG, "w", encoding="utf-8"):
            pass
        os.chmod(tree_mod.LOG, 0o644)
        tree_mod.note({"op": "press", "name": "Send"}, {"ok": True}, 0.1)
        self.assertEqual(stat.S_IMODE(os.stat(tree_mod.LOG).st_mode), 0o600)
        self.assertEqual(len(lines()), 1)

    def test_the_server_writes_its_line_after_the_answer_left_with_this_questions_own_steps(self):
        # serve() is a loop on a real socket: its body is checked as written, as test_tree_forget checks it
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "tree"), encoding="utf-8") as f:
            src = f.read()
        body = src[src.index("def serve():"):]
        self.assertEqual(body.count("note("), 1)
        self.assertLess(body.index("conn.sendall("), body.index("note("), "after the answer: never its delay")
        call = body[body.index("note("):].split("\n")[0]
        self.assertIn("() if stale else getattr(tree, \"_marks\", ())", call,
                      "a stale server answered nothing: the steps of the question before are not this one's")
        self.assertIn(", sent)", call, "…and whether the answer left at all")
        self.assertIn("sent = False", body[body.index("conn.sendall("):body.index("note(")])

    def test_a_log_that_cannot_be_written_fails_no_question(self):
        tree_mod.LOG = os.path.join(tempfile.mkdtemp(), "no-such-folder", "tree.log")
        tree_mod.note({"op": "press", "name": "Send"}, {"ok": True}, 0.1)       # no exception
        tree_mod.note(None, {"ok": True}, 0.1)
        tree_mod.note({"op": "press"}, None, 0.1)
        tree_mod.note({"op": "press"}, {"ok": True}, "not a number")


class Marks(unittest.TestCase):
    """A set_model through the server's own `answer` marks each of its presses with its second."""

    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = base.Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_a_model_chosen_marks_the_buttons_press_and_the_choice(self):
        t = base.tree_on(base.App())
        a = t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new"})
        self.assertTrue(a["ok"])
        self.assertEqual([m[1] for m in t._marks], ["press", "choice"])
        self.assertTrue(all(isinstance(m[0], float) for m in t._marks))

    def test_a_model_already_so_marks_nothing_and_the_next_question_starts_clean(self):
        t = base.tree_on(base.App())
        t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new"})
        t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new"})
        self.assertEqual(t._marks, [], "already so: nothing pressed, and nothing kept from the question before")

    def test_out_of_its_time_marks_the_press_the_error_and_its_own_close(self):
        app = base.App()
        t = base.tree_on(app)
        real = app.press

        def slow(node):                            # the button's press takes the whole of its time
            real(node)
            tree_mod.time.t += tree_mod.SET_MODEL_DEADLINE + 1
        t._do = slow
        a = t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new"})
        self.assertFalse(a["ok"])
        self.assertEqual([m[1] for m in t._marks][:2], ["press", "error"])
        self.assertIn("close", [m[1] for m in t._marks])
        self.assertFalse(app.menu)

    def test_a_tree_asked_without_the_servers_answer_marks_nothing_and_fails_nothing(self):
        t = base.tree_on(base.App())               # as the other tests of this folder call it: set_model directly
        self.assertTrue(t.set_model("Haiku 5.5", page="new")["ok"])
        self.assertFalse(hasattr(t, "_marks"))

    # «close the menu» says which way it went (DGO-3982): its line of msg 7307 had no mark, and what it had found —
    # a menu nobody owned — was read only from its refusal's words
    def test_a_menu_closed_by_its_button_marks_the_press(self):
        t = base.tree_on(base.App(menu=True))
        self.assertTrue(t.answer({"op": "close_menu"})["ok"])
        self.assertEqual([m[1] for m in t._marks], ["press"])

    def test_a_menu_nobody_owns_marks_that_it_was_watched_and_no_press(self):
        app = base.App(menu=True)
        app.owner_gone = True
        app.close_at = tree_mod.time.monotonic() + 3.0
        t = base.tree_on(app)
        a = t.answer({"op": "close_menu", "until": tree_mod.time.time() + 20.0})
        self.assertEqual([a.get("ok"), a.get("closed"), app.presses], [True, None, []])
        self.assertEqual([m[1] for m in t._marks], ["nobody's"])

    def test_no_menu_up_marks_nothing(self):
        t = base.tree_on(base.App())
        t.answer({"op": "close_menu"})
        self.assertEqual(t._marks, [])


if __name__ == "__main__":
    unittest.main()
