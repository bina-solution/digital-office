#!/usr/bin/env python3
"""test_tree_row — a question reads its «Model: …» and «Folder: …» button off the row its own read of the page took,
and searches the window for it only where it has to (DGO-3982).

The HP, 2026-12-24: a model that was ALREADY set cost 113–114 calls to the app to read so (04:55Z, 05:18Z) — the
button was looked for anew at every use, one search of the window and then the name of every showing button up to
it, four to six times a question — and at 05:18:07Z those took 24.1 s of an app that answers between its stalls,
0.1 s more than its asker had. The page's own read already takes the composer's row, by name; its buttons are kept
(a11y.Reader.row) and asked their name again at each use, ONE call. From a question's first press on they are
searched for as before: this file's fake app (test_tree_model's) draws its nodes anew at every read, and a node of an
earlier drawing keeps its old name.
    python3 apps/bina-claude/desktop/test_tree_row.py
"""
import importlib.machinery
import importlib.util
import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("test_tree_model", str(Path(__file__).with_name("test_tree_model.py")))
base = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_tree_model", _l))
_l.exec_module(base)
tree_mod, ROLE = base.tree_mod, base.ROLE
_a = importlib.machinery.SourceFileLoader("a11y", str(Path(__file__).with_name("a11y")))
a11y = importlib.util.module_from_spec(importlib.util.spec_from_loader("a11y", _a))
_a.exec_module(a11y)


SHOWING = base.STATE.SHOWING = "showing"      # (the model tests' fake names only the states they ask about)


class Kept(base.Node):
    """A button of the row as the read took it: it says its role, and that it shows."""
    role_reads = 0

    def __init__(self, app, role, name, act, states=()):
        super().__init__(app, role, name, act, set(states) | {SHOWING})

    def get_role(self):
        Kept.role_reads += 1
        return self.role


class Live(Kept):
    """The model button as the app keeps it on its page: one node, whose name is the app's own at each read."""
    reads = 0

    def get_name(self):
        Live.reads += 1
        return self.app.button_name()


class Gone(Kept):
    """A node the app no longer has: its read raises."""
    reads = 0

    def get_name(self):
        Gone.reads += 1
        raise RuntimeError("atspi_error: The application no longer exists")


def with_row(app, button=Live, name=None, role=None):
    """A tree on `app` whose question read the composer's row: «Add» and the model button, each with the name it gave
    then. Its searches of the window for buttons are counted (`t.searches`)."""
    t = base.tree_on(app)
    said = name if name is not None else app.button_name()
    t.r.row = [(Kept(app, ROLE.PUSH_BUTTON, "Add", None), "Add"),
               (button(app, role or ROLE.PUSH_BUTTON, said, "button", {base.STATE.HAS_POPUP}), said)]
    showing, t.searches = t._showing, []

    def counted(roles, root):
        if list(roles) == [ROLE.PUSH_BUTTON]:
            t.searches.append(root)
        return showing(roles, root)
    t._showing = counted
    Live.reads = Gone.reads = Kept.role_reads = 0
    return t


class Row(unittest.TestCase):
    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = base.Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_a_model_already_set_is_read_off_the_row_with_no_search_of_the_window(self):
        app = base.App(model="Haiku 5.5")
        t = with_row(app)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": None})
        self.assertEqual(t.searches, [], "its button was this question's own: the window was not searched for it")
        self.assertEqual(app.presses, [])
        self.assertLessEqual(Live.reads, 6, "one name read a use")

    def test_with_no_row_the_window_is_searched_as_it_always_was(self):
        app = base.App(model="Haiku 5.5")
        t = with_row(app)
        t.r.row = None
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": None})
        self.assertGreaterEqual(len(t.searches), 4, "four finds of the button in a question that presses nothing")

    def test_an_effort_already_set_is_read_off_the_row(self):
        app = base.App(model="Haiku 5.5")
        t = with_row(app)
        a = t.set_effort("Medium", page="new")
        self.assertEqual([a["ok"], a["pressed"]], [True, None])
        self.assertEqual(t.searches, [])

    def test_a_kept_button_the_app_no_longer_has_is_searched_for(self):
        for button in (Gone,):
            app = base.App(model="Haiku 5.5")
            t = with_row(app, button)
            a = t.set_model("Haiku 5.5", page="new")
            self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": None})
            self.assertTrue(t.searches)

    def test_a_kept_button_that_gives_no_name_or_another_is_searched_for(self):
        for now in ("", "Stop", "Folder: digital-office"):
            app = base.App(model="Haiku 5.5")
            t = with_row(app, Kept)
            t.r.row[1][0].name = now               # what it answers NOW; the row says what it answered at the read
            self.assertEqual(t._row_button("Model:"), (None, ""), now)
            self.assertEqual(t._model_reads(), "Model: Haiku 5.5 Medium", now)
            self.assertTrue(t.searches, now)

    def test_a_name_with_direction_marks_is_the_same_button(self):
        app = base.App(model="Haiku 5.5")
        t = with_row(app, Kept, name="\u200eModel: Haiku 5.5 Medium\u200f")
        b, said = t._row_button("Model:")
        self.assertIsNotNone(b)
        self.assertEqual(said, "Model: Haiku 5.5 Medium")

    def test_another_buttons_name_is_never_taken_for_it(self):
        app = base.App(model="Haiku 5.5")
        self.assertEqual(with_row(app)._row_button("Folder:"), (None, ""))
        t = with_row(app)
        t.r.row = [(Kept(app, ROLE.PUSH_BUTTON, "Models", None), "Models")]
        self.assertEqual(t._row_button("Model:"), (None, ""))

    def test_a_kept_button_that_fails_once_is_not_asked_again_in_its_question(self):
        """The reader: a kept node that does not answer was asked at every use — a whole wait each time under a
        stalled app, up to six in a question that presses nothing. Failed once, the row goes."""
        app = base.App(model="Haiku 5.5")
        t = with_row(app, Gone)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": None})
        self.assertEqual(Gone.reads, 1, "asked ONCE")
        self.assertIsNone(t.r.row)

    def test_a_kept_button_that_no_longer_shows_is_searched_for(self):
        """A dialog that came up after the read covers the button: the search's own term, SHOWING, is asked of the
        kept node at each use — a covered one is never pressed off the row."""
        app = base.App(model="Haiku 5.5")
        t = with_row(app)
        t.r.row[1][0].states.discard(SHOWING)
        self.assertEqual(t._row_button("Model:"), (None, ""))
        self.assertIsNone(t.r.row)
        t = with_row(app)
        t.r.row[1][0].get_state_set = lambda: (_ for _ in ()).throw(RuntimeError("atspi_error: timeout from dbind"))
        self.assertEqual(t._row_button("Model:"), (None, ""))

    def test_only_a_push_button_is_taken_off_the_row_and_its_role_is_asked_once(self):
        """The row's read takes toggle buttons too; the window's search for «Model: …» takes push buttons only — a
        button the search could not find again after a press is never pressed off the row."""
        app = base.App(model="Haiku 5.5")
        t = with_row(app, role="toggle button")
        self.assertEqual(t._row_button("Model:"), (None, ""))
        self.assertIsNone(t.r.row)
        t = with_row(app)
        for _ in range(5):
            self.assertIsNotNone(t._row_button("Model:")[0])
        self.assertEqual(Kept.role_reads, 1, "a node's role is its own: asked once")
        self.assertEqual(Live.reads, 5)

    def test_from_its_first_press_on_the_button_is_searched_for(self):
        """The fake's own model of a redraw: the kept node keeps «Model: Opus 5.5 Extra» for good. A change is read
        back right all the same — the row went at the press."""
        app = base.App()
        t = with_row(app, Kept)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": "Haiku 5.5",
                             "was": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "Haiku 5.5"])
        self.assertIsNone(t.r.row)
        self.assertFalse(app.menu)

    def test_a_menu_left_up_is_closed_and_the_row_goes_with_that_press(self):
        app = base.App(model="Haiku 5.5", menu=True)
        t = with_row(app, Kept)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertTrue(a["ok"])
        self.assertIsNone(t.r.row)
        self.assertFalse(app.menu)

    def test_the_real_press_drops_the_row_too(self):
        app = base.App()
        t = with_row(app)
        acted = []
        t._action = lambda node: ("ACT", 0)
        t.a.Atspi.Action = types.SimpleNamespace(do_action=lambda act, i: acted.append((act, i, t.r.row)))
        tree_mod.Tree._do(t, t.r.row[1][0])
        self.assertEqual(acted, [("ACT", 0, None)], "dropped before the press went out")

    def test_the_folder_button_is_the_rows_and_searched_for_after_a_press(self):
        app = base.App()
        t = with_row(app)
        folder = Kept(app, ROLE.PUSH_BUTTON, "Folder: digital-office", "folder")
        t.r.row.insert(1, (folder, "Folder: digital-office"))
        self.assertIs(t._folder_button(), folder)
        self.assertEqual(t.searches, [])
        t._row_gone()
        self.assertIsNone(t._folder_button())      # (this fake app's window has none: searched, and not found)
        self.assertEqual(len(t.searches), 1)

    def test_a_folder_is_chosen_from_the_rows_button_and_read_back_from_the_window(self):
        """set_folder itself, on the folder tests' own fake of the New page: its chip is taken off the row (no search
        of the window before the press), the row goes at its first press, and what was chosen is read back by a
        search, as it always was."""
        _f = importlib.machinery.SourceFileLoader("test_tree_folder", str(Path(__file__).with_name("test_tree_folder.py")))
        folder = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_tree_folder", _f))
        _f.exec_module(folder)                     # (its own copy of the tree, on the real clock, as its tests run it)

        class Chip(folder.Node):
            def get_role(self):
                return self.role

            def get_state_set(self):
                return types.SimpleNamespace(contains=lambda s: s == "showing" or (s == "checked" and self.checked))

        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        office = os.path.join(root, "digital-office")
        os.mkdir(office)
        world = folder.World(office)
        world.chip.__class__ = Chip
        t = folder.tree_on(world)
        t.r.row = [(world.chip, world.chip.name)]
        searched, find = [], world.get_matches

        def counted(rule, order, count, traverse):
            if tuple(rule[0]) == ("push",):        # a search of the window for its buttons (a menu's items, a dialog:
                searched.append(list(world.pressed))   # one search each, as before) — and what had been pressed by then
            return find(rule, order, count, traverse)
        world.get_matches = counted
        a = t.set_folder(office, page="new")
        self.assertEqual(a, {"ok": True, "folder": "Folder: digital-office", "pressed": office,
                             "was": "Folder: Start from scratch", "opened": True})
        self.assertEqual(world.pressed, ["Folder: Start from scratch", "digital-office"])
        self.assertTrue(searched and all(s for s in searched), "no search of the window before the first press")
        self.assertIsNone(t.r.row)

    def test_a_row_is_one_questions_alone(self):
        app = base.App()
        t = with_row(app)
        self.assertEqual(t.answer({"op": "ping"}), {"ok": True})
        self.assertIsNone(t.r.row, "the next question reads its own")
        t = with_row(app)
        t.r.page = t.r.box = t.r.scope_key = None
        t.forget()
        self.assertIsNone(t.r.row)

    def test_a_tree_whose_reader_keeps_no_row_reads_as_before(self):
        app = base.App(model="Haiku 5.5")
        t = base.tree_on(app)                      # (a reader with no `row` at all: an older one, a test's)
        self.assertFalse(hasattr(t.r, "row"))
        self.assertEqual(t._row_button("Model:"), (None, ""))
        self.assertEqual(t.set_model("Haiku 5.5", page="new")["pressed"], None)


class ReaderKeepsItsRow(unittest.TestCase):
    """a11y.Reader: the row's buttons are kept with the names they gave, from a read that ended."""

    def setUp(self):
        self.was = (a11y.Atspi, a11y.buttons_after, a11y.shown)
        a11y.Atspi = types.SimpleNamespace(StateType=types.SimpleNamespace(SHOWING=1, EDITABLE=2, FOCUSED=3))
        self.buttons = [types.SimpleNamespace(get_name=lambda n=n: n) for n in ("Add", "Model: Opus 5.5 Extra", "Send")]
        a11y.buttons_after = lambda page, node, count: self.buttons[:count]
        a11y.shown = lambda node: types.SimpleNamespace(contains=lambda s: True)

    def tearDown(self):
        a11y.Atspi, a11y.buttons_after, a11y.shown = self.was

    def reader(self):
        r = a11y.Reader.__new__(a11y.Reader)
        r.app_name, r.name, r.candidates, r.error = "claude-desktop", "Prompt", 1, ""
        r.app, r.scope, r.scope_key, r.row = "APP", None, None, "an earlier read's"
        r.page = types.SimpleNamespace(get_name=lambda: "Claude")
        box = r.box = types.SimpleNamespace(get_name=lambda: "Prompt", get_attributes=lambda: {})
        r._kept = lambda: box                      # (found again in whatever window is searched: `use` drops the kept one)
        return r

    def test_the_rows_buttons_are_kept_with_their_names(self):
        r = self.reader()
        got = r.read(10)
        self.assertEqual([b["name"] for b in got["buttons"]], ["Add", "Model: Opus 5.5 Extra", "Send"])
        self.assertEqual([(b is self.buttons[i], said) for i, (b, said) in enumerate(r.row)],
                         [(True, "Add"), (True, "Model: Opus 5.5 Extra"), (True, "Send")])

    def test_a_read_that_did_not_end_keeps_none(self):
        r = self.reader()

        def unanswered(page, node, count):
            raise a11y.Unanswered("a name was not answered")
        a11y.buttons_after = unanswered
        self.assertIsNone(r.read(10))
        self.assertIsNone(r.row, "never an earlier read's row under a read that failed")

    def test_no_composer_keeps_none(self):
        r = self.reader()
        r._kept = lambda: None
        r._app = lambda: None
        self.assertIsNone(r.read(10))
        self.assertIsNone(r.row)

    def test_another_window_drops_the_row(self):
        r = self.reader()
        r.read(10)
        r.use("FRAME", (1, "a session"))
        self.assertIsNone(r.row)
        r.read(10)
        r.use("FRAME", (1, "a session"))           # the same window again: its row stays
        self.assertIsNotNone(r.row)


if __name__ == "__main__":
    unittest.main()
