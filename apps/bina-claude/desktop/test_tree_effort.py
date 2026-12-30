#!/usr/bin/env python3
"""The composer's effort chosen BY NAME (DGO-3976): desktop/tree set_effort on a fake app whose menu is the one measured
on the HP 2026-12-22 — «Effort <level>» in the model button's menu, and under it the five levels, two of them followed
by the app's own words («Medium Recommended», «Max 3.5× or more usage»), then «Ultracode …»."""
import importlib.machinery
import importlib.util
import unittest
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("test_tree_model", str(Path(__file__).with_name("test_tree_model.py")))
base = importlib.util.module_from_spec(importlib.util.spec_from_loader("test_tree_model", _l))
_l.exec_module(base)
ROLE, Node = base.ROLE, base.Node
LEVELS = ["Low", "Medium Recommended", "High", "Extra", "Max 3.5× or more usage"]


class App(base.App):
    def __init__(self, effort="Medium", levels=LEVELS, **kw):
        super().__init__(**kw)
        self.effort, self.levels, self.sub = effort, levels, False

    def button_name(self):
        return "Model: %s%s" % (self.model, " " + self.effort if self.effort else "")

    def nodes(self):
        out = [n for n in super().nodes() if not n.name.startswith("Effort ")]
        if self.menu and self.levels:
            out.append(Node(self, ROLE.MENU_ITEM, "Effort " + self.effort, "effort"))
            if self.sub:
                out += [Node(self, ROLE.RADIO_MENU_ITEM, n, ("level", n)) for n in self.levels]
                out.append(Node(self, ROLE.CHECK_MENU_ITEM, "Ultracode Big coding tasks.", "ultracode"))
        return out

    def press(self, node):
        if node.act == "effort":
            self.presses.append(node.name)
            self.sub = True
        elif isinstance(node.act, tuple) and node.act[0] == "level":
            self.presses.append(node.name)
            self.effort = node.name.split()[0]
            self.menu = self.sub = self.sticky
            if self.fail_on == node.name:
                self.fail_on = None
                raise RuntimeError("atspi_error: timeout from dbind (1)")
        else:
            self.sub = False if node.act == "button" else self.sub
            super().press(node)


class OneList(App):
    """The app 20.10192, read on a client's DGO 2026-12-30: one menu named as its button — the models, the levels,
    «Ultracode …», the older models — with no «Effort …» and no «More models»; what is past «High» is below the edge."""

    def nodes(self):
        keep, self.menu = self.menu, False
        out = super().nodes()
        self.menu = keep
        if keep:
            button = next(n for n in out if n.act == "button")
            button.states.add(base.STATE.EXPANDED)
            out.append(Node(self, ROLE.MENU, self.button_name(), None))
            out += [n for n in self.items() if n.name in ("Opus 5.5", "Fable 5.2", "Low", "Medium Recommended", "High")]
        return out

    def items(self):
        return ([Node(self, ROLE.RADIO_MENU_ITEM, n, ("pick", n)) for n in base.MAIN[:2]]
                + [Node(self, ROLE.RADIO_MENU_ITEM, n, ("level", n)) for n in self.levels]
                + [Node(self, ROLE.RADIO_MENU_ITEM, n, ("pick", n)) for n in base.MORE])

    def press(self, node):
        if isinstance(node.act, tuple) and node.act[0] == "pick":
            return base.App.press(self, node)
        super().press(node)


def on_one_list(app):
    t = base.tree_on(app)
    t._until = base.tree_mod.time.time() + 24.0
    t._drawn = lambda roles, root: [n for n in app.items() if n.role in roles] if root.role == ROLE.MENU else []
    return t


class SlowApp(App):
    """The app under load: the button says its menu is open at once, its items show `after` seconds later."""

    def __init__(self, after, **kw):
        super().__init__(**kw)
        self.after, self.opened = after, None

    def nodes(self):
        out = super().nodes()
        if self.menu and base.tree_mod.time.monotonic() < self.opened + self.after:
            out = [n for n in out if n.role not in (ROLE.MENU_ITEM, ROLE.RADIO_MENU_ITEM, ROLE.CHECK_MENU_ITEM)]
        return out

    def press(self, node):
        if node.act == "button" and not self.menu:
            self.opened = base.tree_mod.time.monotonic()
        super().press(node)


class LateClose(App):
    """The app under load: a menu closes `lag` seconds after the choice or its button's press, and a press of the button
    in that time opens it again — it then stays."""

    def __init__(self, lag, **kw):
        super().__init__(**kw)
        self.lag, self.reopened = lag, False

    def press(self, node):
        now = base.tree_mod.time.monotonic()
        if node.act == "button" and self.menu:
            self.presses.append(node.name)
            if self.close_at is not None:
                self.close_at, self.reopened = None, True
            else:
                self.close_at = now + self.lag
            return
        super().press(node)
        if isinstance(node.act, tuple):
            self.menu = self.sub = True
            self.close_at = now + self.lag


class BusTimesOut(LateClose):
    """…and a read of the bus times out `after` seconds from the choice, or from the button's closing press; the button
    says the level chosen only once its menu is closed."""

    def __init__(self, lag, after=0.5, **kw):
        super().__init__(lag, **kw)
        self.after, self.err_at, self.was = after, None, None

    def button_name(self):
        return "Model: %s %s" % (self.model, self.was if self.was and self.menu else self.effort)

    def nodes(self):
        out = super().nodes()
        if self.err_at is not None and base.tree_mod.time.monotonic() >= self.err_at:
            self.err_at = None
            raise RuntimeError("atspi_error: timeout from dbind (1)")
        return out

    def press(self, node):
        choice, closing = isinstance(node.act, tuple), node.act == "button" and self.menu
        if choice:
            self.was = self.effort
        super().press(node)
        if choice or closing:
            self.err_at = base.tree_mod.time.monotonic() + self.after


class SetEffort(unittest.TestCase):
    def setUp(self):
        self.keep = base.tree_mod.time
        base.tree_mod.time = base.Clock()

    def tearDown(self):
        base.tree_mod.time = self.keep

    def test_a_level_is_chosen_by_its_name_and_read_back(self):
        app = App()
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Opus 5.5 Extra", "pressed": "Extra",
                             "was": "Model: Opus 5.5 Medium"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Medium", "Effort Medium", "Extra"])
        self.assertFalse(app.menu, "no menu left up")

    def test_a_level_followed_by_the_apps_own_words_is_found(self):
        for name in ("Medium", "Max"):
            app = App(effort="High")
            a = base.tree_on(app).set_effort(name, page="new")
            self.assertEqual([a["ok"], a["model"]], [True, "Model: Opus 5.5 " + name])

    def test_already_so_presses_nothing(self):
        app = App(effort="Extra")
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a["pressed"], app.presses], [True, None, []])

    def test_a_level_the_model_has_not_chooses_nothing_and_leaves_no_menu(self):
        app = App(effort="High", levels=["Low", "Medium", "High Recommended", "Max"])
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a["why"]], [False, "no effort named 'Extra' in its menu"])
        self.assertEqual([app.effort, app.menu], ["High", False])

    def test_a_model_with_no_efforts_says_so(self):
        app = App(effort="", levels=[])
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a["why"], app.menu], [False, "the model menu has no «Effort …»", False])

    def test_a_dialog_up_presses_nothing(self):
        app = App()
        app.dialog = "Need more usage?"
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.presses], [False, []])

    def test_an_error_after_the_choice_landed_is_read_back_as_set(self):
        app = App()
        app.fail_on = "Extra"
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertTrue(a["ok"], a)
        self.assertIn("timeout from dbind", a["late"])

    def test_a_menu_that_stays_up_is_closed_by_its_own_button(self):
        app = App(sticky=True)
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertTrue(a["ok"], a)
        self.assertEqual([app.menu, app.presses[-1]], [False, "Model: Opus 5.5 Extra"])

    def test_a_menu_drawn_after_more_than_six_seconds_is_waited_for(self):
        app = SlowApp(8.0)                         # load 36, 2026-12-22 13:24Z: more than 6 s until an item showed
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a["model"], app.menu], [True, "Model: Opus 5.5 Extra", False])

    def test_a_menu_never_drawn_in_its_time_is_closed_and_not_left_to_come_up_later(self):
        """What msg 7176 met: the call gave up while the menu was still being drawn, read «no menu», and left it."""
        app = SlowApp(60.0)
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.effort], [False, False, "Medium"])
        base.tree_mod.time.sleep(120)
        self.assertEqual([n.name for n in app.nodes() if n.role == ROLE.RADIO_MENU_ITEM], [], "nothing comes up later")

    def test_a_menu_still_being_drawn_is_never_opened_twice(self):
        app = SlowApp(8.0)                         # left open by an earlier call: the first press would have closed it
        app.press(next(n for n in app.nodes() if n.act == "button"))
        a = base.tree_on(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.effort, app.menu], [True, "Extra", False])

    def listened(self, app, s=24.0):
        t = base.tree_on(app)
        t._until = base.tree_mod.time.time() + s   # the drive's set_effort: its `timeout` of 20 s and 4 s more
        return t

    def test_a_menu_that_closes_late_after_the_choice_is_never_pressed_open_again(self):
        app = LateClose(4.0)
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.reopened], [True, False, False])

    def test_a_menu_closed_after_nothing_was_found_is_pressed_once_and_waited_for(self):
        app = LateClose(6.0, effort="High", levels=["Low", "Medium", "High Recommended"])
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.reopened], [False, False, False])

    def test_a_model_whose_menu_is_drawn_late_is_still_chosen(self):
        for name, more in (("Haiku 5.5", False), (base.MORE[0], True)):
            app = SlowApp(9.0, effort="")
            a = self.listened(app).set_model(name, more=more, page="new")
            self.assertEqual([a["ok"], app.model, app.menu], [True, name, False], name)

    def test_a_press_whose_answer_was_lost_leaves_no_menu_to_come_up_later(self):
        """The bus timing out on the very press that opened the menu, its items 5 s away: waited for and chosen from — it
        was closed as it came up, and the call refused, until 2026-12-24 (DGO-3982)."""
        app = SlowApp(5.0)
        app.fail_on = "Model: Opus 5.5 Medium"
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.presses.count("Model: Opus 5.5 Medium")], [True, False, 1])

    def test_and_one_whose_items_do_not_show_in_its_time_is_still_closed(self):
        app = SlowApp(17.0)
        app.fail_on = "Model: Opus 5.5 Medium"
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.presses.count("Model: Opus 5.5 Medium")], [False, False, 2])

    def test_an_error_on_the_choice_itself_waits_for_its_menu_to_close(self):
        app = LateClose(3.0)
        app.fail_on = "Extra"
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.reopened], [True, False, False])

    def test_a_read_lost_after_the_choice_never_presses_the_menu_open_again(self):
        """The third reader: the choice landed, the button not saying it yet — a press now reaches the app after its own
        close, and the menu is up over the message box."""
        app = BusTimesOut(4.0)
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a.get("model"), app.menu, app.reopened], [True, "Model: Opus 5.5 Extra", False, False])

    def test_a_read_lost_while_it_closes_never_presses_twice(self):
        app = BusTimesOut(4.0, effort="High", levels=["Low", "Medium", "High Recommended"])
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.menu, app.reopened], [False, False, False])

    def test_a_choice_that_landed_under_a_menu_that_stayed_is_said_as_set(self):
        app = BusTimesOut(9.0, sticky=True)
        app.fail_on = "Extra"
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], app.effort, app.menu], [True, "Extra", False], a)

    def test_a_submenu_not_drawn_is_no_absence_of_the_level(self):
        """«no effort named …» is final to its caller; a submenu still on its way is asked for once more."""
        app = App(levels=["Low"])
        sub = app.press

        def never_drawn(node):
            sub(node)
            app.sub = False
        app.press = never_drawn
        a = self.listened(app).set_effort("Extra", page="new")
        self.assertIn("ran out of its", a["why"])
        self.assertEqual([a["ok"], app.menu, app.effort], [False, False, "Medium"])

    def test_every_answer_comes_before_its_caller_gives_up(self):
        for app in (SlowApp(60.0), LateClose(60.0), LateClose(60.0, levels=["Low"]), BusTimesOut(60.0),
                    BusTimesOut(60.0, after=5.0)):
            t = self.listened(app)
            t.set_effort("Extra", page="new")
            self.assertLess(base.tree_mod.time.time(), t._until, type(app).__name__)

    def test_a_model_the_menu_moved_under_more_models_is_found_there(self):
        """2026-12-22 16:24Z: the app's menu as it read with the page on Fable; its catalog still said Opus 5.5 is main."""
        keep = base.MAIN, base.MORE
        base.MAIN, base.MORE = ["Opus 5.6", "Fable 5.2", "Sonnet 5.6", "Haiku 5.5"], ["Opus 5.5", "Sonnet 5.5", "Opus 5"]
        try:
            app = base.App("Fable 5.2")
            a = self.listened(app).set_model("Opus 5.5", more=False, page="new")
            self.assertEqual([a["ok"], app.model, app.menu], [True, "Opus 5.5", False], a)
            self.assertEqual(app.presses[1:], ["More models", "Opus 5.5"])
            app = base.App("Fable 5.2")            # and the other way: said to be under «More models», stands in the menu
            a = self.listened(app).set_model("Haiku 5.5", more=True, page="new")
            self.assertEqual([a["ok"], app.presses[1:]], [True, ["Haiku 5.5"]], a)
            app = base.App("Fable 5.2")
            a = self.listened(app).set_model("Opus 9", page="new")
            self.assertEqual([a["ok"], a["why"], app.menu], [False, "no model named 'Opus 9' in its menu", False])
        finally:
            base.MAIN, base.MORE = keep

    def test_a_menu_drawn_after_the_last_look_is_never_said_to_lack_what_it_has(self):
        """The level's submenu drawn only once the time to look is over: a refusal for its time, not «no effort named»."""
        app = App()
        t = self.listened(app)
        show = t._showing

        def late(roles, root):
            drawn = not app.sub or base.tree_mod.time.monotonic() >= t._sm_end - 1.0
            return [n for n in show(roles, root) if drawn or n.name not in app.levels and n.act != "ultracode"]
        t._showing = late
        a = t.set_effort("Extra", page="new")
        self.assertFalse(a["ok"], a)
        self.assertNotIn("no effort named", a["why"])

    def test_a_level_below_the_edge_of_the_one_list_is_chosen(self):
        app = OneList()
        a = on_one_list(app).set_effort("Extra", page="new")
        self.assertEqual([a["ok"], a.get("model"), app.menu], [True, "Model: Opus 5.5 Extra", False], a)
        self.assertEqual(app.presses, ["Model: Opus 5.5 Medium", "Extra"])

    def test_a_model_below_the_edge_of_the_one_list_is_chosen(self):
        app = OneList()
        a = on_one_list(app).set_model("Opus 5", page="new")
        self.assertEqual([a["ok"], app.model, app.menu], [True, "Opus 5", False], a)

    def test_what_the_one_list_has_not_is_said_and_leaves_no_menu(self):
        app = OneList(levels=["Low", "Medium Recommended", "High"])
        t = on_one_list(app)
        a, b = t.set_effort("Extra", page="new"), t.set_model("Opus 9", page="new")
        self.assertEqual([a["ok"], b["ok"], app.menu, app.effort, app.model], [False, False, False, "Medium", "Opus 5.5"])

    def test_asked_once_as_every_press(self):
        src = Path(base.tree_mod.__file__).read_text(encoding="utf-8")
        self.assertIn('("press", "set_model", "set_effort", "set_folder", "open_window", "close_window")', src)


if __name__ == "__main__":
    unittest.main()
