#!/usr/bin/env python3
"""test_tree_press — a press that was not made says so, and none is made for a caller about to leave (DGO-3982).

The HP, 2026-12-23 07:55:17Z, a message to a session at load 35: the server read the page, the box and its row for
8.7 s, a read ended in «timeout from dbind», and nothing was pressed — but the answer left 4.7 s after its caller's
4 s, the caller read «unknown», which it must take as «may have been pressed», and the message rested in the box,
never to be sent again. Checked against a fake app: what each failure before the press answers, and when the press
itself is made.

    python3 apps/bina-claude/desktop/test_tree_press.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree_mod)

REAL_TIME = tree_mod.time
TEXT = "the message to send"
TIMEOUT = "atspi_error: timeout from dbind (1)"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now - 777.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += max(0.0, s)


class Press(unittest.TestCase):
    def setUp(self):
        self.clock = tree_mod.time = Clock()
        self.done, self.forgot = [], []

    def tearDown(self):
        tree_mod.time = REAL_TIME

    def a_tree(self, names=("Add", "Send"), acts=("press",), page_says=None, fail=None, until=16.0, reads=0.0):
        """A tree on a page whose box holds TEXT and whose row has the buttons `names`, each with the actions `acts`.
        `fail`: the read that raises a timeout ("page", "row", "name", "iface", "count", "action", "do"); `reads`:
        the seconds the reads before the press take in all."""
        t, clock = tree_mod.Tree.__new__(tree_mod.Tree), self.clock

        def boom(where):
            if fail == where:
                raise RuntimeError(TIMEOUT)

        def on_page(page, frame=None, title=None):
            clock.now += reads
            boom("page")
            return dict(page_says) if page_says else {"ok": True, "page_ok": True, "text": TEXT, "buttons": list(names)}

        def button(name):
            def get_name():
                boom("name")
                return name

            def iface():
                boom("iface")
                return "ACT:" + name
            return types.SimpleNamespace(get_name=get_name, get_action_iface=iface)

        def row(page, box, count):
            boom("row")
            return [button(n) for n in names]

        def count(act):
            boom("count")
            return len(acts)

        def action_name(act, i):
            boom("action")
            return acts[i]

        def do_action(act, i):
            self.done.append((act, i))
            boom("do")
        t.a = types.SimpleNamespace(buttons_after=row, Atspi=types.SimpleNamespace(Action=types.SimpleNamespace(
            get_n_actions=count, get_action_name=action_name, do_action=do_action)))
        t.r = types.SimpleNamespace(page="PAGE", box="BOX")
        t._on_page = on_page
        t.forget = lambda: self.forgot.append(1)
        if until is not None:
            t._until = clock.now + until
        return t

    def test_the_button_is_pressed_once_by_its_press_action(self):
        got = self.a_tree(acts=("focus", "press")).press("Send", "local_s", text=TEXT)
        self.assertEqual(got, {"ok": True, "pressed": "Send"})
        self.assertEqual(self.done, [("ACT:Send", 1)])
        self.done.clear()
        self.a_tree(acts=("click",)).press("Send", "local_s", text=TEXT)
        self.assertEqual(self.done, [("ACT:Send", 0)], "no action named press: its first one, as before")

    def test_of_two_buttons_named_alike_the_first_is_pressed_as_before(self):
        t = self.a_tree(names=("Send", "Add", "Send"))
        seen = iter(("ACT:first", "ACT:other", "ACT:second"))
        row = t.a.buttons_after

        def numbered(page, box, count):
            bs = row(page, box, count)
            for b in bs:
                b.get_action_iface = (lambda v: lambda: v)(next(seen))
            return bs
        t.a.buttons_after = numbered
        self.assertTrue(t.press("Send", "local_s", text=TEXT)["ok"])
        self.assertEqual(self.done, [("ACT:first", 0)])

    def test_every_read_that_fails_before_the_press_says_nothing_was_pressed(self):
        for where in ("page", "row", "name", "iface", "count", "action"):
            with self.subTest(where=where):
                self.setUp()
                got = self.a_tree(fail=where).press("Send", "local_s", text=TEXT)
                self.assertEqual(got, {"ok": False, "why": "RuntimeError: " + TIMEOUT, "pressed": False})
                self.assertEqual(self.done, [], "nothing pressed")
                self.assertEqual(self.forgot, [1], "the nodes kept are forgotten, as after any failed question")

    def test_a_refusal_before_the_press_says_so_too(self):
        got = self.a_tree(page_says={"ok": False, "why": "page"}).press("Send", "local_s", text=TEXT)
        self.assertEqual(got, {"ok": False, "why": "page", "pressed": False})
        got = self.a_tree().press("Send", "local_s", text="another message")
        self.assertEqual(got, {"ok": False, "why": "text", "pressed": False})
        got = self.a_tree(names=("Add", "Dictate")).press("Send", "local_s", text=TEXT)
        self.assertEqual((got["ok"], got["pressed"], got["buttons"]), (False, False, ["Add", "Dictate"]))
        self.assertTrue(got["why"].startswith("no button 'Send'"))
        self.assertEqual(self.done, [])

    def test_a_press_whose_answer_from_the_app_was_lost_is_unknown_and_says_no_more(self):
        got = self.a_tree(fail="do").press("Send", "local_s", text=TEXT)
        self.assertEqual(got, {"ok": False, "why": "unknown"}, "it may have been pressed: never «pressed: False»")
        self.assertEqual(len(self.done), 1)

    def test_nothing_is_pressed_in_the_last_second_of_its_callers_wait(self):
        for reads, pressed in ((8.7, True), (14.9, True), (15.1, False), (15.9, False), (40.0, False)):
            with self.subTest(reads=reads):
                self.setUp()
                got = self.a_tree(until=16.0, reads=reads).press("Send", "local_s", text=TEXT)
                if pressed:
                    self.assertEqual((got, len(self.done)), ({"ok": True, "pressed": "Send"}, 1))
                else:
                    self.assertEqual((got, self.done), ({"ok": False, "why": "late", "pressed": False}, []))
        self.assertEqual(tree_mod.PRESS_KEEPS, 1.0)

    def test_a_question_that_names_no_end_is_pressed_as_before(self):
        got = self.a_tree(until=None, reads=500.0).press("Send", "local_s", text=TEXT)
        self.assertEqual((got["ok"], len(self.done)), (True, 1))
        t = self.a_tree(until=None)
        t._until = "soon"
        self.assertTrue(t.press("Send", "local_s", text=TEXT)["ok"], "not a number: no end to go by")

    def test_through_the_servers_answer_the_callers_longer_wait_changes_nothing_it_does(self):
        t = self.a_tree(until=None, reads=8.7)
        q = {"op": "press", "name": "Send", "page": "local_s", "text": TEXT, "timeout": 12.0, "until": self.clock.now + 16.0}
        self.assertEqual(tree_mod.answer_safely(t, q), {"ok": True, "pressed": "Send"})
        self.assertEqual(self.done, [("ACT:Send", 0)], "8.7 s of reads inside a wait of 16: pressed, and heard")
        self.setUp()
        t = self.a_tree(until=None, reads=8.7)
        q["until"] = self.clock.now + 4.0
        self.assertEqual(tree_mod.answer_safely(t, q), {"ok": False, "why": "late", "pressed": False})
        self.assertEqual(self.done, [], "…and inside the 4 s it had: not pressed for a caller that left")
        self.assertIn("press", tree_mod.ACTS)

    def test_send_is_not_pressed_on_another_model_than_the_start_chose(self):
        # the app may load its page again between the choice and Send: the text kept, the model back at the page's own
        for shows, asked, sends in (("Model: Haiku 5.5 Medium", "Opus 5.5", False), ("Model: Opus 5.5 Extra", "Opus 5", False),
                                    ("Model: Opus 5.5 Extra", "Opus 5.5", True), ("Model: Opus 5.5", "Opus 5.5", True),
                                    ("Model: Haiku 5.5 Medium", None, True), ("Add", "Opus 5.5", True),
                                    ("Model:", "Opus 5.5", True), ("\u2068Model: Opus 5.5 Extra\u2069", "Opus 5.5", True)):
            self.done.clear()
            got = self.a_tree(names=(shows, "Send")).press("Send", "new", text=TEXT, model=asked)
            self.assertEqual(bool(got["ok"]), sends, (shows, asked, got))
            self.assertEqual(bool(self.done), sends)
            if not sends:
                self.assertEqual(got, {"ok": False, "why": "model", "pressed": False})


class Outcome(unittest.TestCase):
    """What became of a press whose answer its caller did not hear (tree.outcome, tree.serve): the HP, 2026-12-23
    08:19:39Z — 16.7 s of reads, nothing pressed, and the caller, gone after 4 s, read «may have been pressed»."""

    PRESSED_NOTHING = {"ok": False, "why": "text", "pressed": False}

    def test_the_answer_of_that_very_question_is_given(self):
        kept = ("a1", self.PRESSED_NOTHING)
        self.assertEqual(tree_mod.outcome(kept, {"op": "outcome", "of": "a1"}), {"ok": True, "was": self.PRESSED_NOTHING})

    def test_another_question_or_none_is_never_answered_for(self):
        kept = ("a1", self.PRESSED_NOTHING)
        for q in ({"op": "outcome", "of": "a2"}, {"op": "outcome"}, {"op": "outcome", "of": ""},
                  {"op": "outcome", "of": None}, {"op": "outcome", "of": ["a1"]}, {"op": "outcome", "of": 5}):
            with self.subTest(q=q):
                self.assertEqual(tree_mod.outcome(kept, q), {"ok": False, "why": "no such question"})
        for kept in (None, ()):
            self.assertEqual(tree_mod.outcome(kept, {"op": "outcome", "of": "a1"}), {"ok": False, "why": "no such question"})

    def test_a_press_that_waited_in_line_past_its_callers_wait_says_nothing_was_pressed(self):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        gone = REAL_TIME.time() - 1.0
        self.assertEqual(t.answer({"op": "press", "name": "Send", "until": gone}),
                         {"ok": False, "why": "late", "pressed": False})
        self.assertEqual(t.answer({"op": "state", "until": gone}), {"ok": False, "why": "late"}, "a read: as before")
        self.assertEqual(t.answer({"op": "set_model", "name": "x", "until": gone}), {"ok": False, "why": "late"})

    def test_the_client_never_starts_a_server_to_ask_it_about_anothers_question(self):
        was = (tree_mod._once, tree_mod.start)
        started = []

        def refused(req, timeout):
            raise ConnectionRefusedError()
        tree_mod._once, tree_mod.start = refused, lambda: started.append(1) or True
        try:
            self.assertEqual(tree_mod.ask("outcome", of="a1", timeout=8.0), {"ok": False, "why": "gone"})
            self.assertEqual(started, [])
            self.assertIsNone(tree_mod.ask("press", name="Send"), "a press with no server: started once, then no tree")
            self.assertEqual(started, [1])
        finally:
            tree_mod._once, tree_mod.start = was

    def test_the_client_waits_for_it_its_own_time_and_says_busy_when_not_answered(self):
        was, seen = tree_mod._once, []

        def silent(req, timeout):
            seen.append(timeout)
            raise TimeoutError()
        tree_mod._once = silent
        try:
            self.assertEqual(tree_mod.ask("outcome", of="a1", timeout=8.0), {"ok": False, "why": "busy"})
            self.assertEqual(seen, [12.0], "asked once, its wait and 4 s")
        finally:
            tree_mod._once = was

    def test_the_log_keeps_an_outcome_that_was_given_by_how_it_ended_and_no_words(self):
        import json
        import os
        import tempfile
        was = tree_mod.LOG
        with tempfile.TemporaryDirectory() as d:
            tree_mod.LOG = os.path.join(d, "log")
            try:
                tree_mod.note({"op": "outcome", "of": "a1"}, {"ok": False, "why": "no such question"}, 0.0)
                self.assertFalse(os.path.exists(tree_mod.LOG), "nothing given: no line")
                tree_mod.note({"op": "outcome", "of": "a1"}, {"ok": True, "was": dict(self.PRESSED_NOTHING, text="words")}, 0.1,
                              marks=["press Send 8.7"])       # the tree's marks are still the press's own: not this line's
                tree_mod.note({"op": "outcome", "of": "a2"}, {"ok": True, "was": {"ok": True, "pressed": "Send"}}, 0.1)
                with open(tree_mod.LOG, encoding="utf-8") as f:
                    lines = [json.loads(l) for l in f]
            finally:
                tree_mod.LOG = was
        self.assertEqual([(l["op"], l["was_ok"], l.get("was_pressed")) for l in lines],
                         [("outcome", False, False), ("outcome", True, None)])
        self.assertEqual([l["marks"] for l in lines], [[], []])
        self.assertNotIn("words", json.dumps(lines))
        self.assertNotIn("a1", json.dumps(lines), "nor the question's name")


class Served(unittest.TestCase):
    """The same on a real socket, through serve() and ask(): a press that outlives its caller's wait, and the caller
    back for what became of it — answered the moment the press is."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.was = {k: getattr(tree_mod, k) for k in ("SOCK", "LOCK", "LOG", "Tree", "start", "note_start", "_stamp")}
        self.stamp = ["v1"]
        tree_mod._stamp = lambda: self.stamp[0]
        d = self.dir.name
        tree_mod.SOCK, tree_mod.LOCK, tree_mod.LOG = d + "/s", d + "/l", d + "/log"
        tree_mod.start = lambda: False            # never a real server from a test
        tree_mod.note_start = lambda tree, age=None: None
        asked = self.asked = []

        class Slow:
            _marks = ()

            def answer(self, q):
                if q.get("op") == "ping":
                    return {"ok": True}
                asked.append(q.get("op"))
                if q.get("op") == "press":
                    REAL_TIME.sleep(0.6)          # its reads outlive the caller's 0.3 s
                    return {"ok": False, "why": "text", "pressed": False}
                if q.get("op") == "focus":
                    return {"ok": True, "focused": True}
                return {"ok": False, "why": "app"}    # any other question ends this server (serve)

            def forget(self):
                pass
        tree_mod.Tree = Slow
        import threading
        self.server = threading.Thread(target=tree_mod.serve, daemon=True)
        self.server.start()
        for _ in range(500):                      # until it LISTENS: its socket's file is there a moment sooner
            try:
                if tree_mod._once(b'{"op": "ping"}\n', 2.0) == {"ok": True}:
                    break
            except OSError:
                pass
            REAL_TIME.sleep(0.01)

    def tearDown(self):
        if self.server.is_alive():
            tree_mod.ask("state")                 # ends it
            self.server.join(5)
        for k, v in self.was.items():
            setattr(tree_mod, k, v)
        self.dir.cleanup()

    def test_a_press_not_heard_in_its_wait_is_heard_by_asking_what_became_of_it(self):
        t0 = REAL_TIME.monotonic()
        got = tree_mod.ask("press", name="Send", id="q1", timeout=-3.7)       # the client's wait: 0.3 s
        self.assertEqual(got, {"ok": False, "why": "unknown"}, "as before: it may have been pressed")
        self.assertLess(REAL_TIME.monotonic() - t0, 0.55)
        got = tree_mod.ask("outcome", of="q1", timeout=1.0)
        self.assertEqual(got, {"ok": True, "was": {"ok": False, "why": "text", "pressed": False}})
        took = REAL_TIME.monotonic() - t0
        self.assertTrue(0.55 < took < 1.5, "answered when the press was: %.2f s" % took)
        self.assertEqual(tree_mod.ask("outcome", of="q2", timeout=1.0), {"ok": False, "why": "no such question"})
        self.assertEqual(tree_mod.ask("outcome", of="q1", timeout=1.0)["ok"], True, "kept until another act")
        self.assertEqual(self.asked, ["press"], "the tree itself was asked once: an outcome runs none of its code")

    def test_a_question_with_no_name_keeps_nothing_and_a_later_one_replaces_it(self):
        tree_mod.ask("press", name="Send", timeout=-3.7)
        self.assertEqual(tree_mod.ask("outcome", of="", timeout=1.0), {"ok": False, "why": "no such question"})
        tree_mod.ask("press", name="Send", id="q1", timeout=1.0)
        tree_mod.ask("press", name="Send", id="q2", timeout=1.0)
        self.assertEqual(tree_mod.ask("outcome", of="q1", timeout=1.0), {"ok": False, "why": "no such question"})
        self.assertTrue(tree_mod.ask("outcome", of="q2", timeout=1.0)["ok"])
        tree_mod.ask("state")                     # ends the server: its last line is written before the log is read
        self.server.join(5)
        with open(tree_mod.LOG, encoding="utf-8") as f:
            ops = [__import__("json").loads(l)["op"] for l in f]
        self.assertEqual(ops, ["press", "press", "press", "outcome", "state"], "only the outcome that was given is a line")

    def test_only_a_question_that_acts_and_names_itself_is_kept(self):
        tree_mod.ask("press", name="Send", id="q1", timeout=1.0)
        self.assertTrue(tree_mod.ask("focus", id="q9")["ok"])               # a READ that carries a name
        self.assertEqual(tree_mod.ask("outcome", of="q9", timeout=1.0), {"ok": False, "why": "no such question"})
        self.assertTrue(tree_mod.ask("outcome", of="q1", timeout=1.0)["ok"], "…and the press's answer is still kept")
        tree_mod.ask("press", name="Send", timeout=1.0)                     # an act with no name: nothing replaced
        self.assertTrue(tree_mod.ask("outcome", of="q1", timeout=1.0)["ok"])
        for nameless in ("", 7, None):
            tree_mod.ask("press", name="Send", id=nameless, timeout=1.0)
            self.assertTrue(tree_mod.ask("outcome", of="q1", timeout=1.0)["ok"])

    def test_a_server_whose_file_changed_under_the_press_still_says_what_became_of_it_and_then_ends(self):
        """The deploy moment itself: the press was answered by the code that ran it; the next question finds it stale."""
        self.assertEqual(tree_mod.ask("press", name="Send", id="q1", timeout=-3.7), {"ok": False, "why": "unknown"})
        self.stamp[0] = "v2"                      # the file changed while the press ran
        got = tree_mod.ask("outcome", of="q1", timeout=2.0)
        self.assertEqual(got, {"ok": True, "was": {"ok": False, "why": "text", "pressed": False}})
        self.server.join(5)
        self.assertFalse(self.server.is_alive(), "a stale server ends after the question it answered")


if __name__ == "__main__":
    unittest.main(verbosity=0)
