#!/usr/bin/env python3
"""test_tree_patience — a call is given the time the app is measured to need, and nothing is asked twice (DGO-3982).

The HP, 2026-12-23 20:40–20:56Z: ONE cheap call to the app was answered after 0.7–11.3 s, 3.6 s in the middle — the
app alive, the machine loaded — and at 0.8 s a call every call ran out: for two hours no question was answered. And
every question began by reading the name of every button the main window shows, to tell it from a pop-out: some tens
of roundtrips before it asked anything of its own.

Checked against fake nodes and a clock: what time a call is given and what «it ran out» then looks like; what the
tree keeps instead of asking again, and when it asks again after all.

    python3 apps/bina-claude/desktop/test_tree_patience.py
"""
import importlib.machinery
import importlib.util
import sys
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")


def _load(name):
    loader = importlib.machinery.SourceFileLoader(name, str(Path(__file__).with_name(name)))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


a11y, tree_mod = _load("a11y"), _load("tree")
REAL = (a11y.time, tree_mod.time, a11y.Atspi)


class Clock:
    def __init__(self):
        self.now, self.lost = 1000.0, 0.0

    def monotonic(self):
        self.now, self.lost = self.now + self.lost, 0.0        # (`lost`: seconds gone by before this look at the clock)
        return self.now - 777.0

    def time(self):
        return self.now

    def perf_counter(self):
        return self.now - 333.0

    def sleep(self, s):
        self.now += max(0.0, s)


class Counted:
    """One read of a node: says `value` after `takes` seconds (None: after the whole wait libatspi was told — a call it
    gave up on, which says «nothing»), and counts how often it was asked."""

    def __init__(self, test, value, takes=0.01, nothing=""):
        self.test, self.value, self.takes, self.nothing, self.asked = test, value, takes, nothing, 0

    def __call__(self, *a):
        self.asked += 1
        if self.takes is None:
            self.test.clock.now += a11y._call_s
            return self.nothing
        self.test.clock.now += self.takes
        return self.value


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = a11y.time = tree_mod.time = Clock()
        self.named = []
        a11y.Atspi = types.SimpleNamespace(
            set_timeout=lambda ms, start: self.named.append(ms),
            StateType=types.SimpleNamespace(SHOWING=1, EDITABLE=2, FOCUSED=3, ACTIVE=4),
            Role=types.SimpleNamespace(PUSH_BUTTON="button", STATIC="static", LIST="list", LIST_ITEM="item"),
            CollectionSortOrder=types.SimpleNamespace(CANONICAL=0),
            CollectionTreeTraversalType=types.SimpleNamespace(INORDER=0),
            CollectionMatchType=types.SimpleNamespace(ALL=0, ANY=1),
            MatchRule=types.SimpleNamespace(new=lambda *a: "RULE"), StateSet=types.SimpleNamespace(new=lambda s: s))
        a11y.call_time(0)
        a11y.patience(0)
        a11y.ask_until(None)
        self.named.clear()

    def tearDown(self):
        a11y.call_time(0)
        a11y.patience(0)
        a11y.ask_until(None)
        a11y.time, tree_mod.time, a11y.Atspi = REAL

    def read(self, value, takes=0.01, nothing=""):
        return Counted(self, value, takes, nothing)


class Fit(Base):
    def test_what_a_call_was_given_is_kept_and_it_ran_out_is_read_off_it(self):
        self.assertEqual(a11y.unanswered_s(), a11y.UNANSWERED_S, "libatspi's own 0.8 s: as it always was")
        a11y.call_time(3000)
        self.assertAlmostEqual(a11y.unanswered_s(), 2.95)
        a11y.call_time(12000, 12000)
        self.assertAlmostEqual(a11y.unanswered_s(), 11.95)
        a11y.call_time(0)
        self.assertEqual(a11y.unanswered_s(), a11y.UNANSWERED_S)

    def test_a_libatspi_that_cannot_be_told_keeps_what_was_known(self):
        a11y.call_time(3000)
        a11y.Atspi = None
        self.assertIsNone(a11y.call_time(6000))
        self.assertAlmostEqual(a11y.unanswered_s(), 2.95, msg="the time libatspi really has, not the one it was not told")

    def test_the_next_call_is_given_the_patience_cut_to_what_the_asker_has_left(self):
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        self.assertEqual(a11y.fit(), 6000)
        self.clock.now += 5.0
        self.assertEqual(a11y.fit(), 4000, "10 s − 5 gone − 1 for the way back")
        self.clock.now += 4.5
        self.assertEqual(a11y.fit(), 800, "past its end: libatspi's least, never less")
        self.assertEqual(self.named, [6000, 4000, 800])

    def test_no_patience_named_or_a_question_with_no_end_names_nothing(self):
        a11y.ask_until(self.clock.now + 10.0)
        for none in (0, 0.5, 0.8, None, "x"):
            a11y.patience(none)
            self.assertIsNone(a11y.fit(), none)
        a11y.patience(6.0)
        a11y.ask_until(None)
        self.assertIsNone(a11y.fit())
        self.assertEqual(self.named, [], "an app that answers at once keeps the 0.8 s its question began with")


class FitCalls(Base):
    """a11y.fit_calls: every call to the app names its own time first, the plain ones too."""

    def classes(self):
        class Accessible:
            def get_name(self):
                return "a name"

            def get_parent(self):
                return None

        class Collection:
            def get_matches(self, *a):
                return ["a match", a]

        class Action:
            def do_action(self, i):
                return ("pressed", i)

        a11y.Atspi.Accessible, a11y.Atspi.Collection, a11y.Atspi.Action = Accessible, Collection, Action
        return Accessible, Collection

    def test_a_plain_call_is_given_what_its_question_has_left(self):
        acc, coll = self.classes()
        self.assertEqual(a11y.fit_calls(), 4, "what this libatspi has of them; the rest left alone")
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        before = a11y.calls()
        self.assertEqual(acc().get_name(), "a name")
        self.clock.now += 6.0
        self.assertEqual(coll().get_matches(1, 2), ["a match", (1, 2)], "its arguments, and its answer, untouched")
        self.clock.now += 2.0
        self.assertIsNone(acc().get_parent())
        self.assertEqual(self.named, [6000, 3000, 1000], "each call: the patience, cut to what its question has left")
        self.assertEqual(a11y.calls() - before, 3, "…and each one that went is counted")

    def test_a_read_is_not_begun_once_its_questions_time_is_over(self):
        # the reader: 12 names with 6 s left ended 7.8 s past the end — the patient calls used what there was, and the
        # rest of the chain went on at 0.8 s each, nobody listening, an app that was merely slow left to work them off
        acc, coll = self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        self.clock.now += 9.1                                  # less than FIT_KEEPS of its asker's listening left
        before = a11y.calls()
        for read in (acc().get_name, acc().get_parent, lambda: coll().get_matches(1)):
            with self.assertRaises(a11y.Unanswered) as e:      # not answered: nothing kept is dropped for it…
                read()
            self.assertTrue(("%s: %s" % (type(e.exception).__name__, e.exception)).startswith(
                "Error: atspi_error: timeout from dbind"), "…in the words of libatspi's own timeout: no verdict")
        self.assertEqual((a11y.calls() - before, self.named), (0, []), "nothing went to the app")

    def test_what_acts_is_never_cut(self):
        # a press NOT made must never read as one that may have landed: whether there is time for it is its flow's own
        # rule (the tree's PRESS_KEEPS), and then it goes
        self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        self.clock.now += 9.5
        self.assertEqual(a11y.Atspi.Action().do_action(0), ("pressed", 0))

    def test_a_question_that_pressed_is_never_cut(self):
        # the reader: every close begins with reads — the button's actions, whether the menu is still up. Cut, a menu
        # this question opened stayed up over the next conversation, where the same reads used to close it, late
        acc, _ = self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        self.clock.now += 9.5
        with self.assertRaises(a11y.Unanswered):
            acc().get_name()
        a11y.Atspi.Action().do_action(0)                       # it pressed: a menu may be up
        self.assertEqual(acc().get_name(), "a name", "what closes it reads first")
        self.clock.now += 5.0                                  # …past its asker's end too, at libatspi's least
        self.assertEqual(acc().get_name(), "a name")
        self.assertEqual(self.named[-1], 800)
        a11y.patience(6.0)                                     # the next question: nothing pressed yet
        with self.assertRaises(a11y.Unanswered):
            acc().get_name()

    def test_a_second_copy_of_the_module_takes_the_wrapped_calls_over(self):
        # libatspi's classes are one set a process; a second tree loads its own copy of this module (the reader: its
        # reads were judged by the FIRST copy's question, long over — every one of them «not asked»)
        acc, _ = self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now - 100.0)                 # the first copy's last question: long over
        a11y.patience(6.0)
        other = _load("a11y")
        other.time, other.Atspi = self.clock, a11y.Atspi
        self.assertEqual(other.fit_calls(), 4, "wrapped already: counted, and taken over")
        self.assertEqual(acc().get_name(), "a name", "the copy that asked last has no question over")
        self.assertEqual((other.calls(), a11y.calls() - a11y.calls()), (1, 0))
        other.ask_until(self.clock.now + 0.5)
        other.patience(6.0)
        with self.assertRaises(other.Unanswered):              # its own question's end, its own Error
            acc().get_name()
        self.assertEqual(a11y.fit_calls(), 4)                  # …and back
        with self.assertRaises(a11y.Unanswered):
            acc().get_name()

    def test_with_no_patience_named_nothing_is_ever_over(self):
        acc, _ = self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now + 10.0)
        self.clock.now += 60.0                                 # long past its end: libatspi's own call, as it was
        self.assertEqual(acc().get_name(), "a name")
        self.assertEqual(self.named, [])

    def test_with_no_patience_named_a_call_is_libatspis_own(self):
        acc, _ = self.classes()
        a11y.fit_calls()
        a11y.ask_until(self.clock.now + 10.0)
        self.assertEqual(acc().get_name(), "a name")
        self.assertEqual(self.named, [])

    def test_asked_again_nothing_is_wrapped_twice(self):
        acc, _ = self.classes()
        self.assertEqual((a11y.fit_calls(), a11y.fit_calls(), a11y.fit_calls()), (4, 4, 4))
        a11y.ask_until(self.clock.now + 10.0)
        a11y.patience(6.0)
        acc().get_name()
        self.assertEqual(self.named, [6000], "one naming a call")

    def test_no_libatspi_yet_wraps_nothing(self):
        a11y.Atspi = None
        self.assertEqual(a11y.fit_calls(), 0)


class Asked(Base):
    def patient(self, s=6.0, left=20.0):
        a11y.ask_until(self.clock.now + left)
        a11y.patience(s)

    def test_a_nothing_answered_inside_the_wait_it_was_given_is_the_pages_word(self):
        # a button with no name, answered after 2 s by a slow app: at 0.75 s it read as «not answered» three times over
        self.patient()
        r = self.read("", takes=2.0)
        self.assertEqual(a11y.asked(r), "")
        self.assertEqual(r.asked, 1)

    def test_a_value_is_a_value_however_long_it_took(self):
        self.patient()
        r = self.read("Send", takes=5.9)
        self.assertEqual(a11y.asked(r), "Send")
        self.assertEqual((r.asked, self.named), (1, [6000]))

    def test_a_nothing_after_the_whole_wait_is_asked_again_inside_what_is_left(self):
        self.patient(6.0, left=10.0)
        r = self.read("Send", takes=None)                      # never answered
        began = self.clock.now
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(r)
        self.assertEqual(self.named, [6000, 3000], "6 s, then what is left of 10 less 1 — and then nothing")
        self.assertLessEqual(self.clock.now - began, 9.0, "it ends FIT_KEEPS before its asker stops listening")

    def test_it_is_never_asked_again_into_its_askers_end(self):
        # the reader, measured: 6.5 s left — asked for 5.5 s, then twice more at libatspi's least, ended 0.6 s PAST
        # the end; a press then read «unknown» for a stall that used to say «not pressed» with seconds to spare
        for left in (1.2, 1.9, 4.0, 6.5, 8.9, 9.0, 14.0, 30.0):
            self.named.clear()
            self.patient(8.0, left=left)
            r = self.read("Send", takes=None)
            began = self.clock.now
            with self.assertRaises(a11y.Unanswered):
                a11y.asked(r)
            self.assertLessEqual(self.clock.now - began, left - 0.19, (left, self.named))

    def test_a_guarded_read_of_a_wrapped_call_names_its_time_twice_and_is_judged_by_the_last(self):
        class Accessible:
            def get_name(inner):
                self.clock.now += a11y._call_s                 # never answered: libatspi's whole wait, then «»
                return ""
        a11y.Atspi.Accessible = Accessible
        self.assertEqual(a11y.fit_calls(), 1)
        self.patient(4.0, left=20.0)
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(Accessible().get_name)
        self.assertEqual(self.named, [4000] * 6, "asked three times, each named by asked and again by the call itself")

    def test_it_ran_out_is_judged_by_the_time_in_force_when_the_call_went(self):
        # the server lost 2 s between naming 4 s and the call; the call named its own time again on its way out
        # (fit_calls): 2 s — and ran out after exactly those. Judged by the 4 s it was «answered: the page's word»
        a11y.ask_until(self.clock.now + 5.0)
        a11y.patience(4.0)
        asks = []

        def read():
            asks.append(self.clock.now)
            a11y.fit()                                         # the wrapped call's own naming: 5 − 2 − 1 = 2 s
            self.clock.now += a11y._call_s                     # …and it ran out
            return ""
        self.clock.lost = 2.0                                  # the server off its processor, before the call went
        with self.assertRaises(a11y.Unanswered):               # never «a button with no name»
            a11y.asked(read)
        self.assertEqual(len(asks), 1, "…and with a second of its asker's listening left, not asked again")

    def test_with_no_patience_it_is_as_it_was(self):
        a11y.ask_until(self.clock.now + 20.0)
        r = self.read("", takes=0.8)                           # libatspi's whole wait: asked again, three times
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(r)
        self.assertEqual((r.asked, self.named), (a11y.ASKS, []))
        r = self.read("", takes=0.1)
        self.assertEqual(a11y.asked(r), "")


class Windows(Base):
    """Tree._choose: the main window is found once and kept while the reader still reads in it."""

    def a_tree(self, frames):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        t.a = types.SimpleNamespace(Atspi=a11y.Atspi, asked=a11y.asked, Unanswered=a11y.Unanswered,
                                    rule=lambda roles, states=(): "RULE")
        self.count = self.read(len(frames))
        app = types.SimpleNamespace(get_child_count=self.count, get_child_at_index=lambda i: frames[i])
        t.r = types.SimpleNamespace(_app=lambda: app, error="", scope=None, scope_key=None, box=None, app=app, page=None)

        def use(frame, key):                                   # as Reader.use: another window drops the kept composer
            if key != t.r.scope_key or frame is not t.r.scope:
                t.r.scope, t.r.scope_key, t.r.box = frame, key, None
        t.r.use = use
        return t

    def frame(self, title="Claude", bar=("Menu", "New session", "Search")):
        names = [self.read(b) for b in bar]
        fr = types.SimpleNamespace(get_name=self.read(title), names=names, searched=0)

        def matches(*a):
            fr.searched += 1
            return [types.SimpleNamespace(get_name=n) for n in names]
        fr.get_matches = matches
        return fr

    def asked_of(self, fr):
        return (self.count.asked, fr.get_name.asked, fr.searched, sum(n.asked for n in fr.names))

    def test_the_main_window_is_found_once_and_then_nothing_is_asked_for_it(self):
        main = self.frame()
        t = self.a_tree([main])
        self.assertIsNone(t._scope())
        self.assertIs(t.r.scope, main)
        t.r.box = "THE COMPOSER"                               # the read that followed found its composer there
        first = self.asked_of(main)
        self.assertEqual(first, (1, 1, 1, 3), "its windows, its title, and every button's name: once")
        for _ in range(5):
            self.assertIsNone(t._scope())
        self.assertEqual(self.asked_of(main), first, "five more questions: not one roundtrip for the window")

    def test_a_window_with_no_composer_kept_in_it_is_found_again(self):
        # the reader: the app started again — its old window answers a search «nothing» at once and raises nothing, so
        # the reader says «composer» and keeps no box; with the window still kept that was «composer» for as long as
        # the server lived. With no box the windows are asked for again — and the app's own, when none is there
        main = self.frame()
        t = self.a_tree([main])
        t._scope()
        for n in (2, 3):                                       # (no composer found: r.box stays None)
            self.assertIsNone(t._scope())
            self.assertEqual(self.count.asked, n)
        t.r.box = "THE COMPOSER"
        t._scope()
        self.assertEqual(self.count.asked, 3, "a composer kept in it: nothing asked for the window")
        t.r.box = None                                         # the read after it lost its composer («composer»)
        t._scope()
        self.assertEqual(self.count.asked, 4)

    def test_a_reader_that_dropped_its_window_has_it_found_again(self):
        main = self.frame()
        t = self.a_tree([main])
        t._scope()
        t.r.box = "THE COMPOSER"
        t.r.scope = t.r.scope_key = t.r.box = None             # a read that raised (Reader.read)
        self.assertIsNone(t._scope())
        self.assertEqual(self.asked_of(main), (2, 2, 2, 6))
        self.assertIs(t.r.scope, main)

    def test_after_a_pop_outs_question_the_main_window_is_found_again(self):
        main = self.frame()
        t = self.a_tree([main])
        t._scope()
        t.r.box = "THE COMPOSER"
        t.r.use("A POP-OUT", ("pop", "A session"))             # a pop-out's question scoped the reader (Reader.use)
        self.assertIsNone(t.r.box, "another window: the composer kept is not that window's")
        self.assertIsNone(t._scope())
        self.assertEqual(self.count.asked, 2, "the reader reads elsewhere: the windows are asked for")
        self.assertIs(t.r.scope, main)

    def test_a_forgotten_tree_finds_it_again(self):
        main = self.frame()
        t = self.a_tree([main])
        t._scope()
        t.r.box = "THE COMPOSER"
        t.forget()
        self.assertIsNone(getattr(t, "_main", None))
        t.r.app = "APP"
        self.assertIsNone(t._scope())
        self.assertEqual(self.asked_of(main)[0], 2)

    def test_no_main_window_is_never_kept(self):
        other = self.frame(title="Something else")
        t = self.a_tree([other])
        for n in (1, 2, 3):
            self.assertIsNone(t._scope())
            self.assertEqual(self.count.asked, n, "the whole app is read: its windows are asked for each time")
        self.assertIsNone(t._main)

    def test_a_pop_outs_question_is_never_answered_from_the_kept_main_window(self):
        main = self.frame()
        main.get_state_set = lambda: types.SimpleNamespace(contains=lambda s: False)
        t = self.a_tree([main])
        t._scope()
        self.assertEqual(t._scope("active", "A session"), "window", "no active pop-out: its own word, its own reads")
        self.assertEqual(self.count.asked, 2)


class Reads(Base):
    """a11y.Reader._read: the kept composer's states and name are asked once, a button's role never."""

    def a_reader(self, names):
        states = types.SimpleNamespace(contains=lambda s: True)
        self.states, self.name = self.read(states), self.read("Prompt")
        self.box = types.SimpleNamespace(get_state_set=self.states, get_name=self.name,
                                         get_attributes=lambda: {"placeholder": "Reply…"})
        self.buttons = [types.SimpleNamespace(get_name=self.read(n)) for n in names]   # (no get_role_name: never asked)
        self.page_name = self.read("Claude")
        page = types.SimpleNamespace(get_name=self.page_name, get_matches_from=lambda *a: list(self.buttons))
        r = a11y.Reader.__new__(a11y.Reader)
        r.app_name, r.name, r.app, r.page, r.box = "claude-desktop", "Prompt", "APP", page, self.box
        r.candidates, r.error, r.scope, r.scope_key = 1, "", "MAIN", ("main",)
        return r

    def test_a_kept_composer_is_read_with_one_ask_of_its_states_and_one_of_its_name(self):
        r = self.a_reader(["Add", "Fable 5.2", "Send"])
        got = r.read(6)
        self.assertEqual([b["name"] for b in got["buttons"]], ["Add", "Fable 5.2", "Send"])
        self.assertEqual(got["composer"], {"name": "Prompt", "focused": True, "placeholder": "Reply…", "candidates": 1})
        self.assertEqual((self.states.asked, self.name.asked), (1, 1), "each was asked twice")
        self.assertEqual([b.get_name.asked for b in self.buttons], [1, 1, 1])
        self.assertNotIn("role", got["buttons"][0], "read for every button, used by nobody")

    def test_a_composer_just_found_has_its_states_read(self):
        r = self.a_reader(["Send"])
        box, r.box = r.box, None
        r._app = lambda: "APP"
        r._search = lambda: box
        got = r.read(6)
        self.assertEqual(got["composer"]["focused"], True)
        self.assertEqual((self.states.asked, self.name.asked), (1, 0), "its name was the search's own test")

    def test_states_not_answered_are_still_not_a_verdict(self):
        r = self.a_reader(["Send"])
        self.states.takes = None
        self.states.nothing = types.SimpleNamespace(contains=lambda s: False)
        self.assertIsNone(r.read(6))
        self.assertTrue(r.error.startswith("read failed twice"), r.error)
        self.assertIs(r.box, self.box)


class Dock(Base):
    """Tree._dock: the strip's root — the box's ancestor DOCK_UP levels up — is asked for once per box."""

    def a_tree(self):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        t.a = types.SimpleNamespace(Atspi=a11y.Atspi, rule=lambda roles, states=(): "RULE")
        self.ups = 0
        self.root = types.SimpleNamespace(get_matches_to=lambda *a: [types.SimpleNamespace(get_name=lambda: "A banner")])

        def chain(n):
            def up():
                self.ups += 1
                return self.root if n == 1 else types.SimpleNamespace(get_parent=chain(n - 1))
            return up
        box = types.SimpleNamespace(get_parent=chain(tree_mod.Tree.DOCK_UP))
        t.r = types.SimpleNamespace(box=box)
        return t

    def test_its_root_is_asked_for_once_per_box(self):
        t = self.a_tree()
        self.assertEqual(t._dock(), ["A banner"])
        self.assertEqual(self.ups, tree_mod.Tree.DOCK_UP)
        self.assertEqual(t._dock(), ["A banner"])
        self.assertEqual(self.ups, tree_mod.Tree.DOCK_UP, "the same box: seven roundtrips not asked again")
        box = t.r.box
        t.r.box = types.SimpleNamespace(get_parent=box.get_parent)   # another box (a page drawn again)
        t._dock()
        self.assertEqual(self.ups, 2 * tree_mod.Tree.DOCK_UP)

    def test_nothing_from_a_kept_root_is_not_trusted(self):
        # the reader: a root that left the page answers «nothing» at once for as long as its box lives — «no banner»
        t = self.a_tree()
        t._dock()
        old, searched = self.root, []
        old.get_matches_to = lambda *a: searched.append("old") or []
        self.root = types.SimpleNamespace(                     # the box's ancestors lead somewhere else now
            get_matches_to=lambda *a: searched.append("new") or [types.SimpleNamespace(get_name=lambda: "Another banner")])
        self.assertEqual(t._dock(), ["Another banner"])
        self.assertEqual((searched, self.ups), (["old", "new"], 2 * tree_mod.Tree.DOCK_UP))
        self.root.get_matches_to = lambda *a: searched.append("new") or []
        self.assertEqual(t._dock(), [], "nothing, and its parents lead to the same root: no banner")
        self.assertEqual((searched[2:], self.ups), (["new"], 3 * tree_mod.Tree.DOCK_UP), "…searched once, not twice")

    def test_a_search_the_app_did_not_answer_is_not_no_banner(self):
        t = self.a_tree()
        t.a.asked, t.a.Unanswered = a11y.asked, a11y.Unanswered
        t._until = self.clock.now + 6.0
        t._dock()                                              # (answered: its root is kept — no parent asked first)

        def silent(*a):
            self.clock.now += a11y._call_s                     # libatspi's whole wait, then «nothing»
            return []
        self.root.get_matches_to = silent
        self.assertIsNone(t._dock(), "empty after the whole wait: not known, never «no banner»")
        self.assertIsNone(t._dock_of, "…and its root is asked for again")

    def test_a_read_that_failed_asks_for_it_again(self):
        t = self.a_tree()
        t._dock()

        def gone(*a):
            raise RuntimeError("object does not exist")
        self.root.get_matches_to = gone
        self.assertIsNone(t._dock(), "never «no banner» for a strip nobody read")
        self.root.get_matches_to = lambda *a: []
        self.assertEqual(t._dock(), [])
        self.assertEqual(self.ups, 2 * tree_mod.Tree.DOCK_UP)


if __name__ == "__main__":
    unittest.main()
