#!/usr/bin/env python3
"""test_tree_unanswered — a read the app did not answer is never the page's word (DGO-3982).

The HP, 2026-12-23 16:26Z: a start's text of 6,262 characters was in the box, «Send» shown, and the tree read 1,469,
then 6,011, then 5,417 of them in three looks — the start was refused as «another text» and undone; at 16:29Z its
«Send» was not pressed, «the composer does not hold this message as it was typed». libatspi gives a call 0.8 s and
says nothing when a property's read runs out of it: a name comes back «», a count 0 or -1. A long text is some hundreds
of such reads, so one fails nearly every time. And 38 of 332 questions that day were answered «window» — a pop-out's
word — off the MAIN window, where a read had merely raised.

Checked against fake nodes and a clock: what is asked again, what a read never answered says, and what stays the
page's own word.

    python3 apps/bina-claude/desktop/test_tree_unanswered.py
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


a11y, tree_mod, drive = _load("a11y"), _load("tree"), _load("drive")
REAL = (a11y.time, tree_mod.time)
SLOW = 0.8                # libatspi's whole wait for one call
LATE = "read failed twice"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now - 777.0

    def time(self):
        return self.now

    def perf_counter(self):
        return self.now - 333.0

    def sleep(self, s):
        self.now += max(0.0, s)


class Read:
    """One read of a node: `says` now — a value, or a list of (value, seconds) said in turn (the last one for ever).
    A value said after SLOW is libatspi's «nothing» for a read it gave up on."""

    def __init__(self, clock, says):
        self.clock, self.says, self.asked = clock, says if isinstance(says, list) else [(says, 0.0)], 0

    def __call__(self):
        got, took = self.says[min(self.asked, len(self.says) - 1)]
        self.asked += 1
        self.clock.now += took
        return got


class Base(unittest.TestCase):
    def setUp(self):
        self.clock = a11y.time = tree_mod.time = Clock()

    def tearDown(self):
        a11y.time, tree_mod.time = REAL

    def read(self, says):
        return Read(self.clock, says)

    def node(self, name="", kids=(), role="paragraph", count=None):
        """A node of the box: its name, its children, its role; `count` overrides what its child count says."""
        return types.SimpleNamespace(
            get_name=name if callable(name) else self.read(name),
            get_child_count=count if callable(count) else self.read(len(kids) if count is None else count),
            get_child_at_index=lambda i: kids[i], get_role=lambda: role)

    def a_tree(self, box, until=30.0):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Role=types.SimpleNamespace(LIST="list", LIST_ITEM="item")),
                                    asked=a11y.asked, Unanswered=a11y.Unanswered, UNANSWERED_S=a11y.UNANSWERED_S)
        t.r = types.SimpleNamespace(box=box, page="PAGE", error="", scope="MAIN")
        t._until = self.clock.now + until
        return t


class Asked(Base):
    def test_nothing_said_at_once_is_the_pages_word_and_is_read_once(self):
        for nothing in ("", None):
            r = self.read([(nothing, 0.02)])
            self.assertEqual(a11y.asked(r), nothing)
            self.assertEqual(r.asked, 1, "an empty name the app SAID is not asked again")
        r = self.read([(0, 0.3)])
        self.assertEqual(a11y.asked(r, (0, -1)), 0)
        self.assertEqual(r.asked, 1)

    def test_nothing_after_the_whole_wait_is_asked_again(self):
        r = self.read([("", SLOW), ("Send", 0.01)])
        self.assertEqual(a11y.asked(r), "Send")
        self.assertEqual(r.asked, 2)
        r = self.read([(-1, SLOW), (0, SLOW), (7, 0.05)])
        self.assertEqual(a11y.asked(r, (0, -1)), 7)
        self.assertEqual(r.asked, 3)

    def test_a_read_never_answered_is_unanswered_after_its_asks(self):
        r = self.read([("", SLOW)])
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(r)
        self.assertEqual(r.asked, a11y.ASKS)
        self.assertLessEqual(a11y.ASKS * SLOW, 2.5, "an app that answers nothing costs one read 2.4 s, not a question")

    def test_a_value_is_returned_however_late_it_came(self):
        r = self.read([("Model: Opus 5.5", 3.9)])
        self.assertEqual(a11y.asked(r), "Model: Opus 5.5")
        self.assertEqual(r.asked, 1)

    def test_it_is_not_asked_again_once_its_asker_stopped_listening(self):
        r = self.read([("", SLOW)])
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(r, until=self.clock.now + 0.5)
        self.assertEqual(r.asked, 1)

    def test_the_readers_own_reads_end_with_the_question_that_was_named_to_it(self):
        a11y.ask_until(self.clock.now + 0.5)
        try:
            r = self.read([("", SLOW)])
            with self.assertRaises(a11y.Unanswered):
                a11y.asked(r)
            self.assertEqual(r.asked, 1)
        finally:
            a11y.ask_until(None)
        r = self.read([("", SLOW)])
        with self.assertRaises(a11y.Unanswered):
            a11y.asked(r)
        self.assertEqual(r.asked, a11y.ASKS, "a question with no end: asked as often as a read is")

    def test_nothing_can_be_a_test_of_what_came_back(self):
        r = self.read([({"defunct": 1}, SLOW), ({"showing": 1}, 0.0)])
        self.assertEqual(a11y.asked(r, lambda got: "showing" not in got), {"showing": 1})
        self.assertEqual(r.asked, 2)
        r = self.read([({"defunct": 1}, 0.01)])
        self.assertEqual(a11y.asked(r, lambda got: "showing" not in got), {"defunct": 1}, "said at once: its own word")

    def test_only_a_read_that_took_libatspis_whole_wait_is_taken_for_unanswered(self):
        r = self.read([("", 0.7)])
        self.assertEqual(a11y.asked(r), "", "an empty name the app said late — but said — is not asked again")
        self.assertEqual(r.asked, 1)
        self.assertLess(a11y.UNANSWERED_S, a11y.CALL_MIN_MS / 1000)


class ReaderReads(Base):
    """a11y.Reader on a fake page: the composer, kept, and the row of buttons after it."""

    def a_reader(self, names, box_name="Prompt"):
        states = types.SimpleNamespace(contains=lambda s: True)
        self.box = types.SimpleNamespace(get_state_set=lambda: states, get_name=self.read(box_name),
                                         get_attributes=lambda: {"placeholder": ""})
        self.buttons = [types.SimpleNamespace(get_role_name=lambda: "push button",
                                              get_name=n if callable(n) else self.read(n)) for n in names]
        page = types.SimpleNamespace(get_name=self.read("Claude"),
                                     get_matches_from=lambda *a: list(self.buttons))
        self.was = (a11y.Atspi,)
        a11y.Atspi = types.SimpleNamespace(
            StateType=types.SimpleNamespace(SHOWING=1, EDITABLE=2, FOCUSED=3),
            CollectionSortOrder=types.SimpleNamespace(CANONICAL=0),
            CollectionTreeTraversalType=types.SimpleNamespace(INORDER=0),
            CollectionMatchType=types.SimpleNamespace(ALL=0, ANY=1),
            MatchRule=types.SimpleNamespace(new=lambda *a: "RULE"), StateSet=types.SimpleNamespace(new=lambda s: s))
        r = a11y.Reader.__new__(a11y.Reader)
        r.app_name, r.name, r.app, r.page, r.box = "claude-desktop", "Prompt", "APP", page, self.box
        r.candidates, r.error, r.scope, r.scope_key = 1, "", "MAIN", ("main",)
        return r

    def tearDown(self):
        (a11y.Atspi,) = self.was
        super().tearDown()

    def test_a_buttons_name_not_answered_is_asked_again_and_the_row_is_whole(self):
        r = self.a_reader(["Add", self.read([("", SLOW), ("Send", 0.01)])])
        got = r.read(6)
        self.assertEqual([b["name"] for b in got["buttons"]], ["Add", "Send"])

    def test_a_row_with_a_name_never_answered_is_not_known_and_nothing_kept_is_dropped(self):
        r = self.a_reader(["Add", self.read([("", SLOW)])])
        self.assertIsNone(r.read(6))
        self.assertTrue(r.error.startswith(LATE), r.error)
        self.assertIs(r.box, self.box, "no node went away: the composer stays kept")
        self.assertEqual(r.scope, "MAIN", "…and so does its window: never «window»")

    def test_a_button_that_has_no_name_is_a_button_with_no_name(self):
        r = self.a_reader(["Add", "", "Send"])
        self.assertEqual([b["name"] for b in r.read(6)["buttons"]], ["Add", "", "Send"])

    def test_a_read_that_raised_in_a_window_is_still_window_for_its_caller_to_scope_again(self):
        def boom():
            raise RuntimeError("atspi_error: timeout from dbind (1)")
        r = self.a_reader(["Add", boom])
        self.assertIsNone(r.read(6))
        self.assertEqual(r.error, "window")

    # what the second reader found still read as the page's word: a node's states, a search, a row's query

    def states(self, *has):
        return types.SimpleNamespace(contains=lambda s: s in has)

    def test_states_not_answered_are_asked_again_and_the_kept_composer_stays(self):
        r = self.a_reader(["Add", "Send"])
        self.box.get_state_set = self.read([(self.states(), SLOW), (self.states(1, 2, 3), 0.01)])
        got = r.read(6)
        self.assertTrue(got["composer"]["focused"])
        self.assertFalse(got["ms"]["searched"], "the kept composer was not dropped for states nobody answered")

    def test_states_never_answered_are_not_known_and_no_search_begins(self):
        r = self.a_reader(["Add", "Send"])
        self.box.get_state_set = self.read([(self.states(), SLOW)])
        r._search = lambda: self.fail("a search began for a composer that never went away")
        self.assertIsNone(r.read(6))
        self.assertTrue(r.error.startswith(LATE), r.error)
        self.assertIs(r.box, self.box)

    def test_a_composer_that_says_at_once_it_no_longer_shows_is_searched_for_as_before(self):
        r = self.a_reader(["Add", "Send"])
        self.box.get_state_set = self.read([(self.states(2), 0.01)])
        searched = []
        r._search = lambda: searched.append(1) and None
        r._app = lambda: "APP"
        r.scope = types.SimpleNamespace(get_matches=lambda *a: [1, 2, 3])   # a drawn window (Reader._drawn asks it)
        self.assertIsNone(r.read(6))
        self.assertEqual((searched, r.error), ([1], "composer"))

    def test_a_row_whose_query_was_not_answered_is_not_a_row_without_buttons(self):
        r = self.a_reader(["Add", "Send"])
        once = self.read([([], SLOW), (list(self.buttons), 0.01)])
        r.page.get_matches_from = lambda *a: once()
        self.assertEqual([b["name"] for b in r.read(6)["buttons"]], ["Add", "Send"])
        never = self.read([([], SLOW)])
        r.page.get_matches_from = lambda *a: never()
        self.assertIsNone(r.read(6))
        self.assertTrue(r.error.startswith(LATE), r.error)
        self.assertEqual(never.asked, a11y.ASKS)
        r.page.get_matches_from = lambda *a: []
        self.assertEqual(r.read(6)["buttons"], [], "a row that HAS no button says so at once")

    def test_a_search_not_answered_is_not_an_app_without_a_composer(self):
        self.a_reader([])                         # (the fake libatspi)
        a11y.Atspi.Role = types.SimpleNamespace(DOCUMENT_WEB="page", ENTRY="entry")
        entry = types.SimpleNamespace(get_name=self.read("Prompt"), get_state_set=lambda: self.states(1, 2, 3))
        page = types.SimpleNamespace(get_matches=lambda *a: [entry])
        once = self.read([([], SLOW), ([page], 0.01)])
        self.assertEqual(a11y.find_composer(types.SimpleNamespace(get_matches=lambda *a: once()), "Prompt"), (page, entry, 1))
        never = self.read([([], SLOW)])
        with self.assertRaises(a11y.Unanswered):
            a11y.find_composer(types.SimpleNamespace(get_matches=lambda *a: never()), "Prompt")
        nothing = types.SimpleNamespace(get_matches=lambda *a: [])
        self.assertEqual(a11y.find_composer(nothing, "Prompt"), (None, None, 0), "an app with no page says so at once")


class Text(Base):
    def test_a_long_text_with_reads_not_answered_is_read_whole(self):
        lines = ["line %d of the brief" % i for i in range(200)]
        paras = [self.node(kids=[self.node(self.read([("", SLOW), (s, 0.01)]) if i % 9 == 0 else s)])
                 for i, s in enumerate(lines)]
        t = self.a_tree(self.node(kids=paras), until=120.0)
        self.assertEqual(t.text(), "\n".join(lines), "every piece asked again came: the text is the box's")

    def test_a_piece_never_answered_makes_the_text_not_known(self):
        paras = [self.node(kids=[self.node("one")]), self.node(kids=[self.node(self.read([("", SLOW)]))]),
                 self.node(kids=[self.node("three")])]
        with self.assertRaises(a11y.Unanswered):
            self.a_tree(self.node(kids=paras)).text()

    def test_a_count_not_answered_is_not_an_empty_box(self):
        paras = [self.node(kids=[self.node("one")]), self.node(kids=[self.node("two")])]
        box = self.node(kids=paras, count=self.read([(0, SLOW), (-1, SLOW), (2, 0.02)]))
        self.assertEqual(self.a_tree(box).text(), "one\ntwo")
        with self.assertRaises(a11y.Unanswered):
            self.a_tree(self.node(kids=paras, count=self.read([(-1, SLOW)]))).text()

    def test_an_empty_box_and_an_empty_line_are_read_as_they_are(self):
        self.assertEqual(self.a_tree(self.node(kids=[])).text(), "")
        paras = [self.node(kids=[self.node("one")]), self.node(kids=[]), self.node(kids=[self.node("")]),
                 self.node(kids=[self.node("four")])]
        self.assertEqual(self.a_tree(self.node(kids=paras)).text(), "one\n\n\nfour")

    def test_a_list_is_read_with_its_markers_as_before(self):
        item = self.node(role="item", kids=[self.node("1. "), self.node(kids=[self.node("first")])])
        box = self.node(kids=[self.node(kids=[self.node("head")]), self.node(role="list", kids=[item])])
        self.assertEqual(self.a_tree(box).text(), "head\n1. first")

    def test_a_reader_without_the_rule_reads_once_as_before(self):
        t = self.a_tree(self.node(kids=[self.node(kids=[self.node(self.read([("", SLOW), ("late", 0.0)]))])]))
        t.a = types.SimpleNamespace(Atspi=t.a.Atspi)
        self.assertEqual(t.text(), "")

    def test_a_line_or_a_word_under_its_count_that_is_not_given_makes_the_text_not_known(self):
        paras = [self.node(kids=[self.node("one")]), None, self.node(kids=[self.node("three")])]
        with self.assertRaises(a11y.Unanswered):
            self.a_tree(self.node(kids=paras)).text()      # never «one\nthree»: the asked text with a line dropped
        with self.assertRaises(a11y.Unanswered):
            self.a_tree(self.node(kids=[self.node(kids=[self.node("one "), None])])).text()
        t = self.a_tree(self.node(kids=paras))
        t.a = types.SimpleNamespace(Atspi=t.a.Atspi)       # a reader without the rule: skipped, as before
        self.assertEqual(t.text(), "one\nthree")

    def test_a_line_not_given_once_is_asked_again_and_the_text_is_whole(self):
        two = self.node(kids=[self.node("two")])
        late = self.read([(None, SLOW), (two, 0.01)])
        box = self.node(kids=[self.node(kids=[self.node("one")]), two])
        box.get_child_at_index = lambda i: late() if i == 1 else self.node(kids=[self.node("one")])
        self.assertEqual(self.a_tree(box).text(), "one\ntwo")
        self.assertEqual(late.asked, 2)


class State(Base):
    def a_state_tree(self, reads, text="the words", uri="https://claude.ai/epitaxy", scope_again=None, frame_error="window"):
        """A tree whose reader gives `reads` in turn (a dict, or None with `error` set to frame_error)."""
        t, seq = self.a_tree(self.node(kids=[])), list(reads)
        self.scoped = []

        def read(row):
            got = seq.pop(0) if len(seq) > 1 else seq[0]
            t.r.error = "" if got is not None else frame_error
            return got
        t.r.read = read
        t._scope = lambda frame, title: self.scoped.append(frame) or scope_again
        t.uri = (lambda: uri) if not callable(uri) else uri
        t.text = (lambda: text) if not callable(text) else text
        t._dock = lambda: []
        return t

    GOT = {"page": "Claude", "composer": {"focused": True, "placeholder": ""}, "buttons": [{"name": "Send"}]}

    def test_a_text_not_known_is_a_late_answer_never_a_text(self):
        def text():
            raise a11y.Unanswered("a read of the app was not answered")
        st = self.a_state_tree([self.GOT], text=text).state("new")
        self.assertFalse(st["ok"])
        self.assertTrue(st["why"].startswith(LATE), st["why"])
        self.assertNotIn("text", st)
        self.assertTrue(drive.tree_late(st) and drive.no_verdict(st), "the driver asks such an answer again")

    def test_a_question_that_compares_no_text_does_not_read_it(self):
        def text():
            raise AssertionError("the box's text was read")
        t = self.a_state_tree([self.GOT], text=text)
        t._reads_text = False
        st = t.state("new")
        self.assertTrue(st["ok"] and st["page_ok"] and st["send"])
        self.assertIsNone(st["text"])

    def test_which_questions_read_the_text(self):
        t = self.a_state_tree([self.GOT])
        t.a.call_time = lambda ms: 800
        seen = {}
        for op in ("state", "focus", "wait", "press", "set_model", "set_effort", "set_folder", "open_window"):
            for verb in ("state", "focus", "wait", "press", "set_model", "set_effort", "set_folder", "open_window"):
                setattr(t, verb, lambda *a, **k: {"ok": True})
            t.answer({"op": op, "until": self.clock.now + 30})
            seen[op] = t._reads_text
        self.assertEqual(seen, {"state": True, "focus": True, "wait": True, "press": True, "set_model": False,
                                "set_effort": False, "set_folder": False, "open_window": False})

    def test_an_address_not_answered_is_not_another_page(self):
        st = self.a_state_tree([self.GOT], uri=None).state("new")
        self.assertEqual((st["ok"], st["why"].startswith(LATE)), (False, True), st)
        st = self.a_state_tree([self.GOT], uri="").state("new")
        self.assertEqual((st["ok"], st["page_ok"]), (True, False), "a page with no address IS another page, as before")

    def test_the_address_is_none_only_when_nobody_answered(self):
        t = self.a_tree(self.node(kids=[]))
        doc = types.SimpleNamespace()
        t.a.Atspi.Document = doc
        doc.get_document_attribute_value = lambda page, key: "https://claude.ai/epitaxy"
        self.assertEqual(t.uri(), "https://claude.ai/epitaxy")
        doc.get_document_attribute_value = lambda page, key: None
        self.assertEqual(t.uri(), "", "answered at once with none: no address")
        doc.get_document_attribute_value = lambda page, key: self.clock.sleep(SLOW)
        self.assertIsNone(t.uri(), "nothing after the whole wait: not answered")

        def raised(what):
            def f(page, key):
                raise RuntimeError(what)
            return f
        doc.get_document_attribute_value = raised("atspi_error: timeout from dbind (1)")
        self.assertIsNone(t.uri())
        doc.get_document_attribute_value = raised("the object has no Document")
        self.assertEqual(t.uri(), "", "a page with no Document: no address, as before")

    def test_the_main_window_whose_read_raised_is_scoped_again_and_read(self):
        t = self.a_state_tree([None, self.GOT])
        st = t.state("new")
        self.assertTrue(st["ok"] and st["page_ok"], st)
        self.assertEqual(self.scoped, [None, None], "scoped at its start, and once more after the read that raised")

    def test_a_main_window_read_that_raised_twice_is_late_never_window(self):
        st = self.a_state_tree([None]).state("new")
        self.assertEqual(st, {"ok": False, "why": "read failed twice: the main window's read raised"})
        self.assertTrue(drive.tree_late(st))

    def test_a_main_window_that_cannot_be_scoped_again_says_why(self):
        st = self.a_state_tree([None, self.GOT], scope_again="app")
        self.scoped.clear()
        st._scope = lambda frame, title: self.scoped.append(frame) or ("app" if len(self.scoped) > 1 else None)
        self.assertEqual(st.state("new"), {"ok": False, "why": "app"})

    def test_a_pop_outs_window_is_still_window(self):
        t = self.a_state_tree([None, self.GOT])
        self.assertEqual(t.state("local_s", frame="active", title="Ready"), {"ok": False, "why": "window"})
        self.assertEqual(self.scoped, ["active"], "never read again: another window's composer")

    def test_another_failure_of_the_reader_is_said_as_it_was(self):
        st = self.a_state_tree([None], frame_error="composer").state("new")
        self.assertEqual(st, {"ok": False, "why": "composer"})

    def test_a_pop_out_is_never_told_by_its_address_answered_or_not(self):
        st = self.a_state_tree([self.GOT], uri=None).state("local_s", frame="active", title="Ready")
        self.assertTrue(st["ok"] and st["page_ok"], st)
        self.assertEqual(st["page"], "")

    def test_a_question_names_its_end_to_the_reader(self):
        t, told = self.a_state_tree([self.GOT]), []
        t.a.call_time, t.a.ask_until = (lambda ms: 800), told.append
        t.state = lambda *a, **k: {"ok": True}
        end = self.clock.now + 30
        t.answer({"op": "state", "until": end})
        t.answer({"op": "state"})
        self.assertEqual(told, [end, None])


class Windows(Base):
    """Tree._scope: which window is read. A list of windows the app did not answer is not «no window» — with none
    found the whole app was read, another window's composer with it (the second reader)."""

    def a_window_tree(self, app):
        t = self.a_tree(self.node(kids=[]))
        t.a.Atspi.StateType = types.SimpleNamespace(SHOWING=1, ACTIVE=4)
        t.a.Atspi.Role.PUSH_BUTTON = "button"
        t.a.Atspi.CollectionSortOrder = types.SimpleNamespace(CANONICAL=0)
        t.a.rule = lambda roles, states=(): "RULE"
        self.used, self.forgot = [], []
        t.r._app = lambda: app
        t.r.use = lambda frame, key: self.used.append((frame, key))
        t.forget = lambda: self.forgot.append(1)
        return t

    def frame(self, title="Claude", bar=("Menu",)):
        return types.SimpleNamespace(
            get_name=title if callable(title) else self.read(title),
            get_matches=bar if callable(bar) else (lambda *a: [types.SimpleNamespace(get_name=self.read(b)) for b in bar]))

    def app(self, frames, count=None):
        return types.SimpleNamespace(get_child_count=count if callable(count) else self.read(len(frames)),
                                     get_child_at_index=lambda i: frames[i])

    def test_the_main_window_is_found_through_a_count_asked_again(self):
        main = self.frame()
        t = self.a_window_tree(self.app([main], count=self.read([(-1, SLOW), (1, 0.01)])))
        self.assertIsNone(t._scope())
        self.assertEqual(self.used, [(main, ("main",))])

    def test_a_count_never_answered_is_not_known_and_the_whole_app_is_not_read_instead(self):
        t = self.a_window_tree(self.app([self.frame()], count=self.read([(-1, SLOW)])))
        why = t._scope()
        self.assertTrue(why.startswith(LATE), why)
        self.assertTrue(drive.tree_late({"ok": False, "why": why}), "the driver asks it again")
        self.assertEqual((self.used, self.forgot), ([], []), "nothing scoped, nothing forgotten")
        self.assertEqual(t._scope("active", "Ready"), "window", "a pop-out's question says «window», as it did")

    def test_a_window_a_title_or_a_title_bar_not_given_is_not_known(self):
        never, main = self.read([(None, SLOW)]), self.frame()
        app = types.SimpleNamespace(get_child_count=self.read(2), get_child_at_index=lambda i: never() if i == 0 else main)
        self.assertTrue(self.a_window_tree(app)._scope().startswith(LATE))
        self.assertEqual(never.asked, a11y.ASKS)
        untitled = self.frame(self.read([("", SLOW)]))
        self.assertTrue(self.a_window_tree(self.app([untitled]))._scope().startswith(LATE))
        bar = self.read([([], SLOW)])
        self.assertTrue(self.a_window_tree(self.app([self.frame(bar=lambda *a: bar())]))._scope().startswith(LATE))
        self.assertEqual(self.used, [])

    def test_an_app_whose_windows_are_not_the_main_one_is_read_whole_as_before(self):
        t = self.a_window_tree(self.app([self.frame("Settings"), self.frame("", bar=lambda *a: [])]))
        self.assertIsNone(t._scope())
        self.assertEqual(self.used, [(None, None)])
        t = self.a_window_tree(self.app([]))
        self.assertIsNone(t._scope())
        self.assertEqual(self.used, [(None, None)], "an app that SAYS it has no window")

    def test_a_window_the_app_says_at_once_is_not_there_is_skipped_as_before(self):
        main = self.frame()
        t = self.a_window_tree(self.app([None, main]))
        t.a.asked = a11y.asked
        gone = self.read([(None, 0.01)])
        app = types.SimpleNamespace(get_child_count=self.read(2), get_child_at_index=lambda i: gone() if i == 0 else main)
        t.r._app = lambda: app
        self.assertIsNone(t._scope())
        self.assertEqual(self.used, [(main, ("main",))])

    def test_a_window_not_given_once_is_asked_again(self):
        main = self.frame()
        late = self.read([(None, SLOW), (main, 0.01)])
        app = types.SimpleNamespace(get_child_count=self.read(1), get_child_at_index=lambda i: late())
        t = self.a_window_tree(app)
        self.assertIsNone(t._scope())
        self.assertEqual((self.used, late.asked), ([(main, ("main",))], 2))

    def test_a_pop_outs_question_reads_the_windows_once_as_it_did(self):
        count = self.read([(-1, SLOW)])
        t = self.a_window_tree(self.app([self.frame()], count=count))
        before = self.clock.now
        self.assertEqual(t._scope("active", "Ready"), "window")
        self.assertEqual((count.asked, round(self.clock.now - before, 2)), (1, SLOW),
                         "its caller asks «window» again itself: an app that answers nothing costs it one call, not three")

    def test_the_window_list_for_the_driver_is_not_an_empty_one_when_nobody_answered(self):
        t = self.a_window_tree(self.app([self.frame()], count=self.read([(-1, SLOW)])))
        t.a.Unanswered = a11y.Unanswered
        got = t.frames()
        self.assertEqual(got["ok"], False)
        self.assertTrue(got["why"].startswith(LATE), got)
        self.assertEqual(self.forgot, [], "nothing forgotten for a list nobody answered")
        t = self.a_window_tree(self.app([]))
        self.assertEqual(t.frames(), {"ok": True, "frames": []}, "an app that SAYS it has no window")

    def test_a_list_whose_read_raised_its_timeout_is_late_and_another_failure_is_said_as_it_was(self):
        def count_that_raises(what):
            def count():
                raise RuntimeError(what)
            return count
        t = self.a_window_tree(self.app([], count=count_that_raises("atspi_error: timeout from dbind (1)")))
        why = t._scope()
        self.assertTrue(why.startswith(LATE) and "the app could not be read" in why, why)
        self.assertTrue(drive.tree_late({"ok": False, "why": why}))
        t = self.a_window_tree(self.app([], count=count_that_raises("the object is gone")))
        self.assertEqual(t._scope(), "the app could not be read (the object is gone)")
        self.assertEqual(self.forgot, [1], "found again once, as before")


class WaitAndPress(Base):
    def a_page_tree(self, states, names=("Add", "Send")):
        """A tree whose page reads as `states` in turn (the last for ever); each read costs a second."""
        t, seq = self.a_tree(self.node(kids=[])), list(states)
        self.done = []

        def on_page(page, frame=None, title=None):
            self.clock.now += 1.0
            return dict(seq.pop(0) if len(seq) > 1 else seq[0])
        t._on_page = on_page
        t.forget = lambda: None
        t.a.buttons_after = lambda page, box, count: [types.SimpleNamespace(
            get_name=n if callable(n) else self.read(n), get_action_iface=lambda: "ACT") for n in names]
        t.a.Atspi.Action = types.SimpleNamespace(get_n_actions=lambda act: 1, get_action_name=lambda act, i: "press",
                                                 do_action=lambda act, i: self.done.append((act, i)))
        return t

    NOT_KNOWN = {"ok": False, "why": "read failed twice: a read of the app was not answered — the box's text is not known"}
    HERE = {"ok": True, "page_ok": True, "text": "the message", "send": True, "buttons": ["Add", "Send"]}

    def test_a_wait_goes_on_past_a_text_not_known_and_takes_the_next_whole_read(self):
        got = self.a_page_tree([self.NOT_KNOWN, self.NOT_KNOWN, self.HERE]).wait("the message", "new", timeout=20.0)
        self.assertTrue(got["ok"], got)

    def test_a_wait_that_never_read_the_text_whole_ends_late_never_not_yet(self):
        got = self.a_page_tree([self.NOT_KNOWN]).wait("the message", "new", timeout=5.0)
        self.assertFalse(got["ok"])
        self.assertTrue(got["why"].startswith(LATE), got["why"])
        self.assertTrue(drive.tree_late(got), "link_text asks it again while the call has time")

    def test_another_text_read_whole_is_still_not_yet(self):
        got = self.a_page_tree([dict(self.HERE, text="a draft")]).wait("the message", "new", timeout=3.0)
        self.assertEqual((got["ok"], got["why"], got["text"]), (False, "not yet", "a draft"))

    def test_send_is_not_pressed_over_a_text_not_known_and_says_so(self):
        t = self.a_page_tree([self.NOT_KNOWN])
        got = t.press("Send", "new", text="the message")
        self.assertEqual((got["ok"], got["pressed"]), (False, False))
        self.assertTrue(got["why"].startswith(LATE))
        self.assertEqual(self.done, [])
        self.assertTrue(drive.tree_late(got), "the driver asks the press again (enter)")

    def test_another_text_read_whole_is_still_refused_as_text(self):
        got = self.a_page_tree([dict(self.HERE, text="a draft")]).press("Send", "new", text="the message")
        self.assertEqual(got, {"ok": False, "why": "text", "pressed": False})
        self.assertEqual(self.done, [])

    def test_a_send_whose_name_was_not_answered_is_asked_again_and_pressed(self):
        t = self.a_page_tree([self.HERE], names=("Add", self.read([("", SLOW), ("Send", 0.01)])))
        self.assertEqual(t.press("Send", "new", text="the message"), {"ok": True, "pressed": "Send"})
        self.assertEqual(self.done, [("ACT", 0)])

    def test_a_row_whose_names_were_never_answered_is_not_a_row_without_send(self):
        t = self.a_page_tree([self.HERE], names=(self.read([("", SLOW)]), "Send"))
        got = t.press("Send", "new", text="the message")
        self.assertEqual((got["ok"], got["pressed"]), (False, False))
        self.assertTrue(got["why"].startswith(LATE), "never «no button»: that sends the driver to its Return key")
        self.assertEqual(self.done, [])


if __name__ == "__main__":
    unittest.main()
