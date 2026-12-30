#!/usr/bin/env python3
"""test_tree_model — desktop/tree's `set_model`: the New page composer's model chosen by name (DGO-3491).

Measured on the Dell 2026-12-14: the button reads «Model: Opus 5.5 Extra»; its menu holds radio items «Opus 5.5»,
«Fable 5.2», «Sonnet 5.5», «Haiku 5.5», then «More models» with the rest — «Opus 5» among them, a prefix of «Opus 5.5».
Checked against a fake app whose nodes are drawn anew at every read (a node read before keeps its old name, as a
redrawn button would): the name is matched whole; a model already set presses nothing; one not found leaves no menu
up; a menu still up after the choice, or left up by an earlier call, is closed by its own button; an error on the way
is read back; and the client never asks it twice.
    python3 apps/bina-claude/desktop/test_tree_model.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_tl = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _tl))
_tl.exec_module(tree_mod)

ROLE = types.SimpleNamespace(PUSH_BUTTON="push button", RADIO_MENU_ITEM="radio menu item", MENU_ITEM="menu item",
                             CHECK_MENU_ITEM="check menu item", TOGGLE_BUTTON="toggle button", COMBO_BOX="combo box",
                             DIALOG="dialog", ALERT="alert", MENU="menu")
STATE = types.SimpleNamespace(EXPANDED="expanded", HAS_POPUP="has-popup")
MAIN = ["Opus 5.5", "Fable 5.2", "Sonnet 5.5", "Haiku 5.5"]
MORE = ["Fable 5.1", "Haiku 4.5", "Sonnet 5", "Opus 5"]
EFFORT = {"Opus 5.5": "Extra", "Haiku 5.5": "Medium", "Opus 5": "High"}


class Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def time(self):                                # the wall clock moves with it
        return 1_000_000.0 + self.t

    def sleep(self, s):
        self.t += s


class Node:
    """A node as the app drew it at one read: its name is that read's (a redraw makes a new node)."""
    def __init__(self, app, role, name, act, states=()):
        self.app, self.role, self.name, self.act, self.states = app, role, name, act, set(states)

    def get_name(self):
        return self.name

    def get_state_set(self):
        return types.SimpleNamespace(contains=lambda s: s in self.states)


class App:
    def __init__(self, model="Opus 5.5", sticky=False, menu=False):
        self.model, self.sticky, self.menu, self.more, self.presses = model, sticky, menu, False, []
        self.fail_on = None                        # the name of a press that raises (the bus timing out) after it acted
        self.dialog = None                         # a dialog's name, showing
        self.owner_gone = False                    # a menu up that no button says it opened
        self.close_after, self.close_at = None, None   # a menu that closes by itself this long after the choice
        self.pressed_under_dialog = False
        self.asks_switch, self.pending = False, None   # a going session's «Switch model?» (measured 16:4xZ)

    def button_name(self):
        return "Model: %s %s" % (self.model, EFFORT.get(self.model, "High"))

    def nodes(self):
        if self.close_at is not None and tree_mod.time.monotonic() >= self.close_at:
            self.menu, self.close_at = False, None
        # the sidebar's sections are EXPANDED too, with no popup (measured 15:5xZ); the model button's menu is a popup
        out = [Node(self, ROLE.PUSH_BUTTON, "digital-office", None, {STATE.EXPANDED}),
               Node(self, ROLE.PUSH_BUTTON, "No folder", None, {STATE.EXPANDED}),
               Node(self, ROLE.PUSH_BUTTON, "Add", None, {STATE.HAS_POPUP}),
               Node(self, ROLE.PUSH_BUTTON, self.button_name(), None if self.owner_gone else "button",
                    {STATE.HAS_POPUP} | ({STATE.EXPANDED} if self.menu and not self.owner_gone else set()))]
        if self.dialog:
            out.append(Node(self, ROLE.DIALOG, self.dialog, None))
            if self.pending:                       # «Switch model?»: its own two buttons
                out += [Node(self, ROLE.PUSH_BUTTON, "Cancel", "cancel"), Node(self, ROLE.PUSH_BUTTON, "Switch model", "confirm")]
        if self.menu:
            out += [Node(self, ROLE.RADIO_MENU_ITEM, n, ("pick", n)) for n in MAIN]
            out += [Node(self, ROLE.MENU_ITEM, "Effort " + EFFORT.get(self.model, "High"), None),
                    Node(self, ROLE.MENU_ITEM, "More models", "more")]
        if self.menu and self.more:
            out += [Node(self, ROLE.RADIO_MENU_ITEM, n, ("pick", n)) for n in MORE]
        return out

    def press(self, node):
        if self.dialog:                            # a dialog over the app: any press would land in it
            self.pressed_under_dialog = True
        self.presses.append(node.name)
        if node.act == "button":
            self.menu, self.more, self.close_at = not self.menu, False, None
        elif node.act == "more":
            self.more = True
        elif node.act == "cancel":
            self.dialog, self.pending = None, None
        elif node.act == "confirm":
            self.model, self.dialog, self.pending = self.pending, None, None
        elif isinstance(node.act, tuple) and self.asks_switch:   # a going session: the app asks first
            self.pending, self.dialog, self.menu, self.more = node.act[1], "Switch model?", False, False
        elif isinstance(node.act, tuple):
            self.model = node.act[1]
            self.more = False
            if self.close_after is not None:       # the app closes it by itself a moment later
                self.close_at = tree_mod.time.monotonic() + self.close_after
            else:
                self.menu = self.sticky
        if self.fail_on == node.name:              # the bus timing out AFTER the press acted
            self.fail_on = None
            raise RuntimeError("atspi_error: timeout from dbind (1)")


def tree_on(app):
    t = tree_mod.Tree.__new__(tree_mod.Tree)
    t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Role=ROLE, StateType=STATE))
    t.r = types.SimpleNamespace(scope=None, app="APP", error="", _app=lambda: "APP")
    t._on_page = lambda page, frame=None, title=None: {"ok": True}
    t._showing = lambda roles, root: [n for n in app.nodes() if n.role in roles]
    t._do = app.press
    t._item = lambda name, timeout=6.0: next((n for n in app.nodes() if n.get_name() == name), None)
    return t


class SetModel(unittest.TestCase):
    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_a_model_is_chosen_by_its_name_and_read_back(self):
        app = App()
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertEqual(a, {"ok": True, "model": "Model: Haiku 5.5 Medium", "pressed": "Haiku 5.5",
                             "was": "Model: Opus 5.5 Extra"}, "what it read before: the drive puts it back after")
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "Haiku 5.5"])
        self.assertFalse(app.menu, "no menu left up")

    def test_a_menu_that_closes_by_itself_after_the_choice_is_waited_for_never_pressed_open_again(self):
        app = App()
        app.close_after = 0.5                      # the app's own close, half a second after the choice
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertTrue(a["ok"], a)
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "Haiku 5.5"], "its button never pressed while closing")
        self.assertFalse(app.menu)

    def test_a_dialog_up_presses_nothing_at_all(self):
        app = App()
        app.dialog = "Need more usage?"
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertIn("a dialog is up («Need more usage?»)", a["why"])
        self.assertEqual([app.presses, app.pressed_under_dialog], [[], False])

    def test_a_going_sessions_switch_model_question_is_cancelled_never_confirmed(self):
        app = App("Haiku 5.5")
        app.asks_switch = True
        a = tree_on(app).set_model("Sonnet 5.5", page="local_s")
        self.assertFalse(a["ok"])
        self.assertIn("«Switch model?» — cancelled by its own «Cancel»", a["why"])
        self.assertNotIn("Switch model", app.presses, "never confirmed")
        self.assertEqual([app.model, app.dialog, app.menu], ["Haiku 5.5", None, False])

    def test_already_so_with_a_menu_left_up_closes_it_first_never_an_ok_over_it(self):
        app = App("Haiku 5.5", menu=True)
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["pressed"]], [True, None])
        self.assertFalse(app.menu)
        self.assertEqual(app.presses, ["Model: Haiku 5.5 Medium"], "its own button, once")

    def test_opus_5_is_not_read_as_opus_5_5_and_is_chosen_under_more_models(self):
        app = App("Opus 5.5")
        a = tree_on(app).set_model("Opus 5", more=True, page="new")
        self.assertEqual([a["ok"], a["pressed"], a["model"]], [True, "Opus 5", "Model: Opus 5 High"])
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "More models", "Opus 5"])

    def test_a_model_already_set_presses_nothing(self):
        app = App("Haiku 5.5")
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["pressed"], app.presses], [True, None, []])

    def test_a_model_not_in_its_menu_leaves_no_menu_up(self):
        app = App()
        a = tree_on(app).set_model("Haiku 9", page="new")
        self.assertEqual([a["ok"], a["why"]], [False, "no model named 'Haiku 9' in its menu"])
        self.assertFalse(app.menu)
        self.assertEqual(app.model, "Opus 5.5", "nothing chosen")

    def test_a_menu_still_up_a_second_after_the_choice_is_closed_by_its_button_and_read_closed(self):
        app = App(sticky=True)                     # never closes by itself
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertTrue(a["ok"])
        self.assertFalse(app.menu)
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "Haiku 5.5", "Model: Haiku 5.5 Medium"])

    def test_a_menu_left_up_by_an_earlier_call_is_closed_first_never_toggled_open(self):
        app = App(menu=True)
        a = tree_on(app).set_model("Sonnet 5.5", page="new")
        self.assertTrue(a["ok"], a)
        self.assertEqual(app.model, "Sonnet 5.5")
        self.assertFalse(app.menu)
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra", "Model: Opus 5.5 Extra", "Sonnet 5.5"])

    def test_an_error_after_the_choice_landed_is_read_back_as_set(self):
        app = App()
        app.fail_on = "Haiku 5.5"
        a = tree_on(app).set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], a["model"], a["was"]], [True, "Model: Haiku 5.5 Medium", "Model: Opus 5.5 Extra"])
        self.assertIn("timeout from dbind", a["late"])

    def test_an_error_before_anything_was_chosen_is_refused_and_its_menu_closed(self):
        app = App()
        app.fail_on = "More models"
        a = tree_on(app).set_model("Opus 5", more=True, page="new")
        self.assertFalse(a["ok"])
        self.assertIn("timeout from dbind", a["why"])
        self.assertFalse(app.menu, "never a menu left up")
        self.assertEqual(app.model, "Opus 5.5")


class OwnTimeAndPage(unittest.TestCase):
    """set_model presses only within its own time and on the page it began on (the third reader: one that outlived its
    caller kept pressing while the next call read the screen; one that found the page changed pressed that page's)."""

    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_out_of_its_time_it_presses_no_item_and_leaves_no_menu_up(self):
        app = App()
        t = tree_on(app)
        real = app.press

        def slow(node):                            # the button's press takes the whole of its time
            real(node)
            tree_mod.time.t += tree_mod.SET_MODEL_DEADLINE + 1
        app.press = slow
        t._do = slow
        a = t.set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertIn("ran out of its", a["why"])
        self.assertEqual(app.model, "Opus 5.5", "no item pressed after its time")
        self.assertFalse(app.menu, "its own menu closed")

    def test_a_page_changed_under_it_presses_nothing_more(self):
        app = App()
        t = tree_on(app)
        pages = iter(["https://claude.ai/epitaxy", "https://claude.ai/epitaxy", "https://claude.ai/epitaxy/local_x"])
        t.uri = lambda: next(pages, "https://claude.ai/epitaxy/local_x")
        a = t.set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertIn("page changed", a["why"])
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"], "the other page's button never pressed")

    def test_an_item_not_found_with_no_menu_up_presses_nothing_more(self):
        app = App()
        t = tree_on(app)
        real = app.press

        def closes_itself(node):                   # the app closes its menu at once: the item never shows
            real(node)
            app.menu = False
        t._do = closes_itself
        a = t.set_model("Haiku 5.5", page="new")
        self.assertEqual([a["ok"], app.presses], [False, ["Model: Opus 5.5 Extra"]], "never a blind press that opens one")
        self.assertFalse(app.menu)


class RoundFive(unittest.TestCase):
    """The fifth reader: a question that waited past its caller is never acted on; every way out of set_model closes its
    own menu; a «Cancel» that did not make the dialog go is never said «cancelled»."""

    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_a_question_that_waited_past_its_caller_is_refused_unread(self):
        app = App()
        t = tree_on(app)
        a = t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new", "until": tree_mod.time.time() - 1})
        self.assertEqual([a, app.presses], [{"ok": False, "why": "late"}, []])

    def test_set_model_never_presses_past_its_callers_wait(self):
        app = App()
        t = tree_on(app)
        real = app.press

        def slow(node):
            real(node)
            tree_mod.time.t += 7                   # each press takes 7 s: the caller waits 8, its own close 2 → 6 to press
        t._do = slow
        a = t.answer({"op": "set_model", "name": "Haiku 5.5", "page": "new", "until": tree_mod.time.time() + 8})
        self.assertFalse(a["ok"])
        self.assertEqual(app.model, "Opus 5.5", "no item pressed past the caller's wait")

    def test_a_button_that_never_reads_the_choice_closes_its_own_menu(self):
        app = App(sticky=True)
        real = app.press

        def ignored(node):                         # the app took the button but not the item (under load)
            if isinstance(node.act, tuple):
                app.presses.append(node.name)
                return
            real(node)
        t = tree_on(app)
        t._do = ignored
        a = t.set_model("Haiku 5.5", page="new")
        self.assertFalse(a["ok"])
        self.assertFalse(app.menu, "every way out closes its own menu")

    def test_a_cancel_that_does_not_make_the_dialog_go_is_never_said_cancelled(self):
        app = App("Haiku 5.5")
        app.asks_switch = True
        real = app.press

        def stuck(node):
            if node.act == "cancel":               # «Cancel» pressed, the dialog stays
                app.presses.append(node.name)
                return
            real(node)
        t = tree_on(app)
        t._do = stuck
        a = t.set_model("Sonnet 5.5", page="local_s")
        self.assertIn("it is still up", a["why"])
        self.assertNotIn("Switch model", app.presses)

    def test_cancel_dialog_for_the_drives_own_keys(self):
        app = App("Haiku 5.5")
        app.dialog, app.pending = "Switch model?", "Sonnet 5.5"
        a = tree_on(app).answer({"op": "cancel_dialog"})
        self.assertEqual(a, {"ok": True, "dialog": "Switch model?", "gone": True})
        self.assertEqual(app.model, "Haiku 5.5")
        self.assertEqual(tree_on(app).answer({"op": "cancel_dialog"}), {"ok": True, "dialog": None})


class Overlay(unittest.TestCase):
    """What the drive asks before any click on a place of the screen (covered_by)."""

    def setUp(self):
        self.keep = tree_mod.time
        tree_mod.time = Clock()

    def tearDown(self):
        tree_mod.time = self.keep

    def test_nothing_up_reads_nothing_up(self):
        self.assertEqual(tree_on(App()).overlay(), {"ok": True, "menu": 0, "dialog": []})

    def test_a_menu_and_a_dialog_are_read(self):
        app = App(menu=True)
        app.dialog = "Need more usage?"
        self.assertEqual(tree_on(app).overlay(), {"ok": True, "menu": 6, "dialog": ["Need more usage?"]})   # 4 models,
        # «Effort …», «More models»

    def test_a_menu_is_closed_by_its_popup_owner_never_a_section_that_is_expanded_too(self):
        app = App(menu=True)
        a = tree_on(app).close_menu()
        self.assertEqual(a, {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"], "the sidebar's expanded sections never pressed")
        self.assertFalse(app.menu)

    def test_a_menu_no_button_owns_is_refused_and_nothing_pressed(self):
        app = App(menu=True)
        app.owner_gone = True
        a = tree_on(app).close_menu()
        self.assertEqual([a["ok"], app.presses], [False, []])

    def test_no_menu_up_presses_nothing(self):
        app = App()
        self.assertEqual([tree_on(app).close_menu(), app.presses], [{"ok": True, "closed": None}, []])

    # A menu up that no button says it opened is one on its way out (msg 7307, 2026-12-22 23:02:16Z: refused 0.6 s into
    # the question; 14 s later nothing was up): watched for as long as its caller listens, nothing pressed (DGO-3982).
    def test_a_menu_nobody_owns_that_goes_by_itself_is_closed_and_nothing_pressed(self):
        app = App(menu=True)
        app.owner_gone = True
        app.close_at = tree_mod.time.monotonic() + 14.0
        t = tree_on(app)
        t._until = tree_mod.time.time() + 30.0     # the drive's close_menu: up to 26 s and 4 s more
        self.assertEqual([t.close_menu(), app.presses], [{"ok": True, "closed": None}, []])
        self.assertGreaterEqual(tree_mod.time.monotonic(), 14.0)
        self.assertLess(tree_mod.time.time(), t._until, "answered while its caller listens")

    def test_a_menu_nobody_owns_to_the_end_is_the_same_refusal_while_its_caller_still_listens(self):
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        t._until = tree_mod.time.time() + 8.0
        a = t.close_menu()
        self.assertEqual([a, app.presses], [{"ok": False, "why": "a menu is up and 0 button(s) say they opened it"}, []])
        self.assertGreater(tree_mod.time.monotonic(), 5.0, "not at once")
        self.assertLess(tree_mod.time.time(), t._until, "and before its caller gives up")

    def test_a_menu_whose_button_says_it_opened_it_a_moment_later_is_pressed_once(self):
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        read = t._showing

        def later(roles, root):                    # 3 s in, the button reads EXPANDED again: the menu is its own
            if tree_mod.time.monotonic() >= 3.0:
                app.owner_gone = False
            return read(roles, root)
        t._showing = later
        t._until = tree_mod.time.time() + 30.0
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"])

    def test_with_no_deadline_a_menu_nobody_owns_is_watched_the_two_seconds_a_press_has(self):
        app = App(menu=True)
        app.owner_gone = True
        self.assertFalse(tree_on(app).close_menu()["ok"])
        self.assertTrue(1.9 <= tree_mod.time.monotonic() < 2.5, tree_mod.time.monotonic())

    def test_two_buttons_that_say_they_opened_it_are_refused_at_once_and_never_guessed(self):
        app = App(menu=True)
        t = tree_on(app)
        read = t._showing
        t._showing = lambda roles, root: read(roles, root) + (
            [Node(app, ROLE.PUSH_BUTTON, "Another", "button", {STATE.EXPANDED, STATE.HAS_POPUP})]
            if ROLE.PUSH_BUTTON in roles else [])
        t._until = tree_mod.time.time() + 30.0
        a = t.close_menu()
        self.assertEqual([a, app.presses], [{"ok": False, "why": "a menu is up and 2 button(s) say they opened it"}, []])
        self.assertEqual(tree_mod.time.monotonic(), 0.0, "at once")

    def owners_at(self, t, app, when, extra=0):
        """From `when` on the button reads EXPANDED again (the menu is its own), with `extra` more buttons saying so."""
        read = t._showing

        def later(roles, root):
            if tree_mod.time.monotonic() >= when:
                app.owner_gone = False
            more = ([Node(app, ROLE.PUSH_BUTTON, "Another %d" % i, "button", {STATE.EXPANDED, STATE.HAS_POPUP})
                     for i in range(extra)] if not app.owner_gone and ROLE.PUSH_BUTTON in roles else [])
            return read(roles, root) + more
        t._showing = later

    def test_two_buttons_that_say_so_while_it_is_watched_are_refused_and_none_pressed(self):
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.owners_at(t, app, 3.0, extra=1)
        t._until = tree_mod.time.time() + 30.0
        a = t.close_menu()
        self.assertEqual([a, app.presses], [{"ok": False, "why": "a menu is up and 2 button(s) say they opened it"}, []])
        self.assertTrue(3.0 <= tree_mod.time.monotonic() < 4.0, "when they said so, not at its caller's end")

    def test_a_button_that_says_so_too_late_for_its_close_to_be_read_is_not_pressed(self):
        # the reader: pressed in the watch's last look, its close read by nobody — and answered after its caller left.
        # Reads of 2 s, a caller that waits 15 (the question's end: 14): looks end at 4.0, 8.2 and 12.4; the button
        # says so from 10.0, seen in the third — and one more read (2 s) would end at 14.4
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.slow_reads(t, 2.0)
        self.owners_at(t, app, 10.0)
        t._until = tree_mod.time.time() + 15.0
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, []], a)
        self.assertIn("too late", a["why"])
        self.assertLess(tree_mod.time.time(), t._until - 1.0 + 1e-9)

    def test_a_button_that_says_so_while_its_close_can_still_be_read_is_pressed(self):
        app = App(menu=True)                       # the same looks, a caller that waits 2 s longer: 12.4 + 2 < 16
        app.owner_gone = True
        t = tree_on(app)
        self.slow_reads(t, 2.0)
        self.owners_at(t, app, 10.0)
        t._until = tree_mod.time.time() + 17.0
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"])
        self.assertLess(tree_mod.time.time(), t._until - 1.0 + 1e-9)

    def test_a_watch_and_the_wait_after_its_press_share_one_end(self):
        # the reader: a far `until` gave the watch 30 s and the wait after the press 30 s more — this server held 60 s
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.owners_at(t, app, 20.0)
        t._do = lambda node: app.presses.append(node.name)       # pressed, and the menu stays up
        t._until = tree_mod.time.time() + 600.0
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, ["Model: Opus 5.5 Extra"]])
        self.assertLessEqual(tree_mod.time.monotonic(), 30.5, "at most 30 s for the whole question")

    def test_a_deadline_that_is_no_number_watches_the_two_seconds_of_none(self):
        for bad in (float("nan"), True, "soon"):
            with self.subTest(until=bad):
                tree_mod.time = Clock()
                app = App(menu=True)
                app.owner_gone = True
                t = tree_on(app)
                t._until = bad
                self.assertFalse(t.close_menu()["ok"])
                self.assertTrue(1.9 <= tree_mod.time.monotonic() < 2.5, tree_mod.time.monotonic())

    def test_a_look_is_not_begun_when_its_own_wait_would_carry_it_past_the_end(self):
        # the reader: the 0.2 s before a look is part of what the look costs. Reads of 2 s — a look is 4 s, the first
        # done at 4.0 — and a caller that waits 9.1 (the question's end: 8.1): the next look would end at 8.2
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.slow_reads(t, 2.0)
        t._until = tree_mod.time.time() + 9.1
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, []])
        self.assertLess(tree_mod.time.monotonic(), 4.5, "no second look")

    def test_with_no_deadline_a_press_after_the_watch_has_the_two_seconds_a_press_always_had(self):
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.owners_at(t, app, 1.0)                # the button says so a second into the watch's two

        def slow(node):                            # pressed, and the app closes the menu 1.5 s later
            app.presses.append(node.name)
            app.close_at = tree_mod.time.monotonic() + 1.5
        t._do = slow
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"])
        self.assertLess(tree_mod.time.monotonic(), 3.5)

    def test_once_looks_turned_slow_the_next_one_is_sized_by_the_last_ones_own_time(self):
        # …which is all a look can know: one that turns slow only at the very end still overruns (the reader)
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        read, n = t._showing, [0]

        def slower(roles, root):                   # the first look is quick; every read after it takes 2 s
            n[0] += 1
            if n[0] > 2:
                tree_mod.time.sleep(2.0)
            return read(roles, root)
        t._showing = slower
        t._until = tree_mod.time.time() + 12.0
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, []])
        self.assertLess(tree_mod.time.time(), t._until - 1.0 + 1e-9, "the next look is sized by the last one's own time")

    def test_a_look_at_a_menu_nobody_owns_is_not_begun_when_it_cannot_end_before_its_caller_leaves(self):
        app = App(menu=True)
        app.owner_gone = True
        t = tree_on(app)
        self.slow_reads(t, 2.0)                    # a look is two reads of the whole app: 4 s
        t._until = tree_mod.time.time() + 12.0
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, []])
        self.assertLess(tree_mod.time.time(), t._until - 1.0 + 1e-9, "its answer leaves a second before its caller does")

    def test_a_menu_that_closes_late_is_waited_for_as_long_as_its_caller_listens(self):
        # DGO-3979: the wait was a fixed 2.0 s; the model menu closed later than that and the owner read «לא הגיע לספק»
        app = App(menu=True)
        t = tree_on(app)

        def slow(node):                            # the press is taken, and the app closes the menu 5 s later
            app.presses.append(node.name)
            app.close_at = tree_mod.time.monotonic() + 5.0
        t._do = slow
        t._until = tree_mod.time.time() + 8.0      # the drive's close_menu: its `timeout` of 4 s and 4 s more
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"], "pressed once, never again while it waits")

    def test_a_menu_that_never_closes_is_refused_while_its_caller_still_listens(self):
        app = App(menu=True)
        t = tree_on(app)
        t._do = lambda node: app.presses.append(node.name)       # pressed, and the menu stays up
        t._until = tree_mod.time.time() + 8.0
        a = t.close_menu()
        self.assertEqual([a["ok"], a["why"], app.presses],
                         [False, "the menu of 'Model: Opus 5.5 Extra' did not close", ["Model: Opus 5.5 Extra"]])
        self.assertLess(tree_mod.time.time(), t._until, "answered before its caller gives up")
        self.assertGreater(tree_mod.time.monotonic(), 5.0, "and not after the old 2 s")

    def test_with_no_deadline_the_wait_is_the_two_seconds_it_always_was(self):
        app = App(menu=True)
        t = tree_on(app)
        t._do = lambda node: app.presses.append(node.name)
        self.assertFalse(t.close_menu()["ok"])
        self.assertLess(tree_mod.time.monotonic(), 2.5)

    def slow_reads(self, t, seconds):
        """Every read of the whole app takes this long, as it does on a busy machine."""
        read = t._showing

        def showing(roles, app):
            tree_mod.time.sleep(seconds)
            return read(roles, app)
        t._showing = showing

    def test_slow_reads_never_carry_the_answer_past_its_caller(self):
        # the second reader: the loop looked at the clock only BEFORE a read, so a 3 s read begun 0.1 s before the end
        # answered after the caller's socket had left — «busy», the same refusal, though the menu had closed
        for each in (0.5, 2.0, 3.0):
            with self.subTest(read_takes=each):
                tree_mod.time = Clock()
                app = App(menu=True)
                t = tree_on(app)
                t._do = lambda node, app=app: app.presses.append(node.name)   # pressed, and the menu stays up
                self.slow_reads(t, each)
                t._until = tree_mod.time.time() + 8.0    # the drive's real wait (timeout 4 + 4): the reads before the press spend it too
                a = t.close_menu()
                self.assertEqual([a["ok"], app.presses], [False, ["Model: Opus 5.5 Extra"]])
                self.assertLess(tree_mod.time.time(), t._until - 0.9, "answered while its caller still listens")

    def test_a_menu_that_closes_just_before_its_callers_end_is_read_closed_not_refused_early(self):
        # the second reader (N8): the look that fits is made — reads of 1.2 s, a menu closed 1.5 s after the press, a
        # caller that listens 3.4 s more: the second look ends at 2.5 s and answers «closed», as the old loop did
        app = App(menu=True)
        t = tree_on(app)

        def press(node):
            app.presses.append(node.name)
            app.close_at = tree_mod.time.monotonic() + 1.5
            t._until = tree_mod.time.time() + 3.6
        t._do = press
        self.slow_reads(t, 1.2)
        t._until = tree_mod.time.time() + 60.0
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})

    def test_a_press_no_read_can_follow_in_time_says_so(self):
        app = App(menu=True)
        t = tree_on(app)
        t._do = lambda node: app.presses.append(node.name)
        self.slow_reads(t, 3.0)
        t._until = tree_mod.time.time() + 8.0             # two reads of 3 s, the press at 6 s: no third read ends by 7 s
        a = t.close_menu()
        self.assertEqual([a["ok"], app.presses], [False, ["Model: Opus 5.5 Extra"]])
        self.assertIn("was pressed, and its close was not read", a["why"])
        self.assertLess(tree_mod.time.time(), t._until - 0.9)

    def test_a_menu_that_closes_late_under_slow_reads_is_still_read_closed(self):
        app = App(menu=True)
        t = tree_on(app)

        def slow(node):
            app.presses.append(node.name)
            app.close_at = tree_mod.time.monotonic() + 3.0
        t._do = slow
        self.slow_reads(t, 1.0)
        t._until = tree_mod.time.time() + 10.0
        self.assertEqual(t.close_menu(), {"ok": True, "closed": "Model: Opus 5.5 Extra"})
        self.assertEqual(app.presses, ["Model: Opus 5.5 Extra"])

    def test_a_deadline_that_is_no_number_or_far_away_holds_the_server_no_longer_than_30_s(self):
        for until in (float("nan"), float("inf"), "soon", 1_000_000.0 + 3600.0):
            with self.subTest(until=until):
                tree_mod.time = Clock()
                app = App(menu=True)
                t = tree_on(app)
                t._do = lambda node, app=app: app.presses.append(node.name)
                t._until = until
                self.assertFalse(t.close_menu()["ok"])
                self.assertLess(tree_mod.time.monotonic(), 30.5)


class Client(unittest.TestCase):
    def test_set_model_sent_and_not_answered_is_unknown_and_never_asked_again(self):
        asked, starts = [], []

        def lost(req, timeout):
            asked.append(timeout)
            raise TimeoutError("timed out")
        keep = tree_mod._once, tree_mod.start
        tree_mod._once, tree_mod.start = lost, (lambda: starts.append(1) or True)
        try:
            a = tree_mod.ask("set_model", name="Haiku 5.5", more=False, page="new", timeout=20)
            self.assertEqual(a, {"ok": False, "why": "unknown"})
            self.assertEqual([asked, starts], [[24.0], []], "one ask, waiting past its own 23 s; no second server")
        finally:
            tree_mod._once, tree_mod.start = keep

    def test_any_other_question_sent_and_not_answered_is_busy_never_no_tree(self):
        # the third reader: a set_model still running holds the server; the NEXT call's first question timing out read
        # as «no tree» (None) took the old way — a click unread
        starts = []
        keep = tree_mod._once, tree_mod.start

        def lost(req, timeout):
            raise TimeoutError("timed out")
        tree_mod._once, tree_mod.start = lost, (lambda: starts.append(1) or True)
        try:
            self.assertEqual(tree_mod.ask("overlay", timeout=6), {"ok": False, "why": "busy"})
            self.assertEqual(starts, [], "a server that took the question is not replaced")
        finally:
            tree_mod._once, tree_mod.start = keep


if __name__ == "__main__":
    unittest.main()
