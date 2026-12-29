#!/usr/bin/env python3
"""test_tree_menu_late — a menu that comes up slowly is waited for past a read the app did not answer (DGO-3982).

The HP, 2026-12-24: 11 menus opened for a model or an effort, 3 choices said as made. Three were given up on the first
unanswered call, 1 s after the press, 13 s of their time unused; two more had set the model and said that they had not
(«the button reads 'Model: Haiku 5.5 Medium', not 'Model: Haiku 5.5'»). On test_tree_model's fake app.

    python3 apps/bina-claude/desktop/test_tree_menu_late.py
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_tree_model as M                       # noqa: E402 — its app, its clock, its tree on them

tree_mod = M.tree_mod
LATE = "atspi_error: timeout from dbind (1)"
BUTTON = "Model: Opus 5.5 Extra"


class MenuLate(unittest.TestCase):
    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = M.Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def tree(self, app, fails):
        """The fake's tree, whose looks for menu items raise what `fails(look number)` says (None: they are answered)."""
        t, n = M.tree_on(app), [0]
        plain = t._showing

        def showing(roles, root):
            if app.menu and (M.ROLE.MENU_ITEM in roles) and app.presses:
                n[0] += 1
                e = fails(n[0])
                if e:
                    tree_mod.time.t += 0.8         # (an unanswered call takes its whole time)
                    raise RuntimeError(e)
            return plain(roles, root)
        t._showing = showing
        return t

    def test_looks_not_answered_are_looked_again_and_the_model_is_chosen(self):
        app = M.App()
        a = self.tree(app, lambda n: LATE if n <= 6 else None).set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["pressed"], app.model], [True, "Haiku 5.5", "Haiku 5.5"])
        self.assertEqual(app.presses, [BUTTON, "Haiku 5.5"], "one press opens it, one chooses: nothing again")

    def test_so_under_more_models_and_for_an_effort(self):
        app = M.App()
        a = self.tree(app, lambda n: LATE if n % 3 else None).set_model("Opus 5", page="new")
        self.assertEqual([a["ok"], app.presses], [True, [BUTTON, "More models", "Opus 5"]])
        app = M.App()
        t = self.tree(app, lambda n: LATE if n <= 3 else None)
        t._sm_end = tree_mod.time.monotonic() + 14.0
        app.menu, app.presses = True, [BUTTON]
        self.assertEqual(t._named([M.ROLE.MENU_ITEM], "Effort", more_words=True).get_name(), "Effort Extra")

    def test_the_opening_press_whose_answer_was_lost_is_not_pressed_again(self):
        app = M.App()
        app.fail_on = BUTTON
        t = M.tree_on(app)
        t._t0, t._marks = tree_mod.time.monotonic(), []
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], app.presses], [True, [BUTTON, "Haiku 5.5"]])
        self.assertEqual([m[1] for m in t._marks], ["press", "late", "choice"])

    def test_never_answered_in_all_its_time_is_out_of_time_never_an_absence(self):
        for name in ("Haiku 5.5", "Haiku 9"):
            app = M.App()
            a = self.tree(app, lambda n: LATE).set_model(name, page="new")
            self.assertFalse(a["ok"])
            self.assertIn("ran out of its", a["why"])
            self.assertEqual([app.model, app.menu], ["Opus 5.5", False], "nothing chosen, and never a menu left up")
        t = self.tree(app, lambda n: None if n < 3 else LATE)   # read once without it, then never again
        t._sm_end = tree_mod.time.monotonic() + 14.0
        app.menu, app.presses = True, [BUTTON]
        with self.assertRaises(TimeoutError):
            t._named([M.ROLE.MENU_ITEM], "Haiku 9")

    def test_any_other_error_ends_it_as_before(self):
        app = M.App()
        a = self.tree(app, lambda n: "The application no longer exists" if n == 1 else None).set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertIn("no longer exists", a["why"])
        self.assertEqual([app.model, app.menu], ["Opus 5.5", False])

    def test_a_button_that_says_it_only_while_its_menu_is_closed_is_a_model_set(self):
        app = M.App(sticky=True)                   # its menu stays up after the choice
        t = M.tree_on(app)
        reads = t._model_reads                     # the app draws the button anew only once the menu is gone
        t._model_reads = lambda: BUTTON if app.menu else reads()
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["model"], app.menu], [True, "Model: Haiku 5.5 Medium", False])
        self.assertEqual(app.presses.count("Haiku 5.5"), 1)

    def test_a_model_really_not_set_is_still_said_so(self):
        app = M.App(sticky=True)
        t = M.tree_on(app)
        t._model_reads = lambda: BUTTON
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["why"]], [False, "the button reads %r, not 'Model: Haiku 5.5'" % BUTTON])
        self.assertFalse(app.menu)

    # ── the reader's cases ──
    def test_names_that_were_not_answered_are_no_menu_without_the_model(self):
        app, asks = M.App(), [0]
        t = M.tree_on(app)

        class Unanswered(Exception):
            pass

        def asked(read, nothing=("", None), until=None):   # (get_name drops the bus's error and says «»: a11y.asked)
            asks[0] += bool(app.presses)
            if app.presses and asks[0] <= 12:
                tree_mod.time.t += 0.8
                raise Unanswered("a read of the app was not answered")
            return read()
        t.a.asked, t.a.Unanswered = asked, Unanswered
        a = t.set_model("Opus 5", page="new")
        self.assertEqual([a["ok"], app.presses], [True, [BUTTON, "More models", "Opus 5"]])
        app, asks[0] = M.App(), -10 ** 6           # …and never answered: out of its time
        t = M.tree_on(app)

        def never(read, *a):
            if app.presses:
                raise Unanswered("a read of the app was not answered")
            return read()
        t.a.asked = never
        t.a.Unanswered = Unanswered
        t._model_reads = lambda: BUTTON
        real = tree_mod.time.sleep
        tree_mod.time.sleep = lambda s: real(s + 0.4)
        a = t.set_model("Haiku 9", page="new")
        self.assertEqual([a["ok"], app.model, app.menu], [False, "Opus 5.5", False])
        self.assertIn("ran out of its", a["why"])

    def test_one_look_answered_at_the_very_end_says_no_absence(self):
        app, looked = M.App(), []

        def fails(n):
            if tree_mod.time.monotonic() < tree_mod.SET_MODEL_DEADLINE - 2.0:
                return LATE
            looked.append(n)                       # …answered, and slowly: no time for a second
            tree_mod.time.t += 1.0
        a = self.tree(app, fails).set_model("Opus 5", page="new")   # under «More models», which that one look shows
        self.assertEqual(len(looked), 1)
        self.assertFalse(a["ok"])
        self.assertIn("ran out of its", a["why"], "never «no model named»: that is not asked again")
        self.assertFalse(app.menu)

    def test_a_press_that_was_never_made_is_made(self):
        app = M.App()
        t, n = M.tree_on(app), [0]

        def do(node):                              # its reads are not answered twice: nothing reached the app
            n[0] += 1
            t._unmade = n[0] <= 2
            if t._unmade:
                raise RuntimeError(LATE)
            app.press(node)
        t._do = do
        self.assertTrue(t.set_model("Haiku 5.5", page="new")["ok"])
        self.assertEqual(app.presses, [BUTTON, "Haiku 5.5"])
        n[0] = -10 ** 6                            # …and never answered: out of its time, nothing pressed
        a = t.set_model("Sonnet 5.5", page="new")
        self.assertIn("ran out of its", a["why"])
        self.assertEqual(app.presses, [BUTTON, "Haiku 5.5"])

    def test_the_real_press_says_whether_it_was_made(self):
        t = tree_mod.Tree.__new__(tree_mod.Tree)
        done = []
        t.a = M.types.SimpleNamespace(Atspi=M.types.SimpleNamespace(Action=M.types.SimpleNamespace(
            do_action=lambda act, i: done.append(act))))
        t._row_gone = lambda: None
        t._action = lambda node: (_ for _ in ()).throw(RuntimeError(LATE))
        with self.assertRaises(RuntimeError):
            t._do("n")
        self.assertEqual([t._unmade, done], [True, []])
        t._action = lambda node: (node, 0)
        t._do("n")
        self.assertEqual([t._unmade, done], [False, ["n"]])

    def test_after_a_lost_press_another_windows_menu_is_never_chosen_from(self):
        app = M.App()
        t = M.tree_on(app)

        def do(node):                              # it never landed, and its person opened a menu elsewhere
            app.presses.append(node.name)
            app.menu, app.owner_gone = True, True  # (this page's own button does not say it is open)
            raise RuntimeError(LATE)
        t._do = do
        a = t.set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertIn("ran out of its", a["why"])
        self.assertEqual(app.presses, [BUTTON], "nor is this page's own button pressed for it: that would open one here")
        self.assertEqual(app.model, "Opus 5.5")

    def test_an_address_not_answered_is_no_other_page(self):
        app, n = M.App(), [0]
        t = M.tree_on(app)

        def uri():
            n[0] += 1
            return None if n[0] in (2, 3, 6) else "https://claude.ai/epitaxy"
        t.uri = uri
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], app.presses], [True, [BUTTON, "Haiku 5.5"]])

    def test_a_model_set_under_a_menu_that_did_not_close_is_not_ok(self):
        app = M.App(sticky=True)
        t = M.tree_on(app)
        reads, looks = t._model_reads, [0]

        def late():                                # the button says it only at the look after the close
            looks[0] += 1
            return reads() if "closing" in seen else BUTTON
        seen = []
        t._model_reads = late
        t._close_own = lambda: seen.append("closing")   # → None: a menu that did not read closed
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["why"]], [False, "chosen, but its menu did not close"])

    # ── the reader's second look: a press made again is no other than the first ──
    def unanswered_until(self, app, t, when):
        """The opening press's own reads are not answered until `when()`: nothing reaches the app before."""
        def do(node):
            t._unmade = not when()
            if t._unmade:
                tree_mod.time.t += 0.8
                raise RuntimeError(LATE)
            app.press(node)
        t._do = do

    def test_a_page_that_changed_meanwhile_is_never_pressed_on(self):
        app = M.App()
        t = M.tree_on(app)
        t.uri = lambda: "https://claude.ai/epitaxy" + ("/local_x" if tree_mod.time.monotonic() > 3 else "")
        self.unanswered_until(app, t, lambda: tree_mod.time.monotonic() > 3)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], app.presses], [False, []])
        self.assertIn("the page changed", a["why"])

    def test_a_menu_is_not_opened_with_no_time_left_for_it(self):
        app = M.App()
        t = M.tree_on(app)
        self.unanswered_until(app, t, lambda: tree_mod.time.monotonic() > tree_mod.SET_MODEL_DEADLINE - 2.5)
        a = t.set_model("Haiku 5.5", page="new")
        self.assertIn("ran out of its", a["why"])
        self.assertEqual([app.presses, app.menu], [[], False])

    def test_an_address_answered_after_the_time_presses_nothing(self):
        for last in ("https://claude.ai/epitaxy", None):   # …and one never answered is no «page changed»
            app, n = M.App(), [0]
            t = M.tree_on(app)

            def uri():
                n[0] += 1
                if n[0] == 1:
                    return "https://claude.ai/epitaxy"
                tree_mod.time.t += 8
                return None if n[0] == 2 else last
            t.uri = uri
            a = t.set_model("Haiku 5.5", page="new")
            self.assertEqual([a["ok"], app.presses], [False, []])
            self.assertIn("ran out of its", a["why"])

    def test_a_close_whose_reads_were_late_is_made_again(self):
        app = M.App()
        t, n = M.tree_on(app), [0]

        def do(node):
            if app.presses and node.name == BUTTON:
                n[0] += 1
                t._unmade = n[0] == 1
                if t._unmade:
                    raise RuntimeError(LATE)
            app.press(node)
        t._do = do
        a = t.set_model("Haiku 9", page="new")     # not in the menu: closed by its button
        self.assertFalse(a["ok"])
        self.assertEqual([app.menu, app.presses.count(BUTTON), n[0]], [False, 2, 2])

    def test_a_choice_never_made_leaves_a_menu_closed_at_once(self):
        """Its reads were late: nothing was chosen, so no menu is closing by itself and none is waited for."""
        app = M.App()
        t, at = M.tree_on(app), []

        def do(node):
            t._unmade = node.name == "Haiku 5.5"
            if t._unmade:
                at.append(tree_mod.time.monotonic())
                raise RuntimeError(LATE)
            if node.name == BUTTON and app.presses:
                at.append(tree_mod.time.monotonic())
            app.press(node)
        t._do = do
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], app.model, app.menu], [False, "Opus 5.5", False])
        self.assertLess(at[1] - at[0], 1.0)

    def test_a_close_that_presses_nothing_does_not_wait(self):
        app = M.App()
        t = M.tree_on(app)
        t._sm_uri, t._sm_shut, t._sm_lost, t._until = t.uri(), False, True, tree_mod.time.time() + 20
        app.menu, app.owner_gone = True, True      # a menu is up, and this page's own button does not say it is its
        was = tree_mod.time.monotonic()
        self.assertFalse(t._close_own())
        self.assertLess(tree_mod.time.monotonic() - was, 0.5)
        self.assertEqual([app.presses, t._sm_shut], [[], False])

    def test_a_half_drawn_submenu_seen_once_says_no_absence(self):
        app = M.App()
        t = M.tree_on(app)
        t._sm_end, app.menu = tree_mod.time.monotonic() + 1.05, True
        with self.assertRaises(TimeoutError):      # one look, no second
            t._named([M.ROLE.MENU_ITEM], "Haiku 9")
        t._sm_end = tree_mod.time.monotonic() + 3.0
        self.assertIsNone(t._named([M.ROLE.MENU_ITEM], "Haiku 9"), "two looks: it is not there")


if __name__ == "__main__":
    unittest.main()
