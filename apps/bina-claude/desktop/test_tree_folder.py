#!/usr/bin/env python3
"""test_tree_folder — the New page's folder chosen BY ITS PATH (the conductor, 2026-12-15: every cold start in the office
folder).

Measured on the live app 2026-12-15 01:3xZ (claude-desktop 4.4212.0, ci-artifacts/dgo-3360/folder/folder-menu.json): the
button «Folder: Start from scratch»; its menu: radio «digital-office» whose description is the whole path, a separator,
«Open a folder», radio «Start from scratch» (checked). Checked here on a fake world of those nodes: the chip opens the
menu, an item chooses and closes it, a dialog has its own «Cancel».
    python3 apps/bina-claude/desktop/test_tree_folder.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("tree", str(Path(__file__).with_name("tree")))
tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree", _loader))
_loader.exec_module(tree)

At = types.SimpleNamespace(
    Role=types.SimpleNamespace(PUSH_BUTTON="push", RADIO_MENU_ITEM="radio", MENU_ITEM="item", CHECK_MENU_ITEM="check",
                               DIALOG="dialog", ALERT="alert"),
    StateType=types.SimpleNamespace(SHOWING="showing", CHECKED="checked"),
    CollectionSortOrder=types.SimpleNamespace(CANONICAL="canonical"))


class Node:
    def __init__(self, world, role, name, desc="", checked=False, press=None, children=()):
        self.world, self.role, self.name, self.desc, self.checked = world, role, name, desc, checked
        self.on_press, self.children = press, list(children)

    def get_name(self):
        return self.name

    def get_description(self):
        return self.desc

    def get_state_set(self):
        return types.SimpleNamespace(contains=lambda s: s == "checked" and self.checked)

    def get_matches(self, rule, order, count, traverse):
        return [n for n in self.children if n.role in rule[0]]


class World:
    """The New page as measured: the chip, and its menu while it is open."""

    def __init__(self, office, more=(), role="radio"):
        self.pressed, self.menu, self.dialog_after, self.dialog = [], False, None, None
        self.chip = Node(self, "push", "Folder: Start from scratch", press=self.toggle)
        self.items = [Node(self, role, os.path.basename(office), office, press=lambda: self.choose(office))]
        self.items += [Node(self, role, os.path.basename(p), p, press=lambda p=p: self.choose(p)) for p in more]
        self.items += [Node(self, "item", "Open a folder", press=lambda: None),
                       Node(self, "radio", "Start from scratch", checked=True, press=lambda: self.choose(None))]
        if role == "check":                       # the screen after 2026-12-15 03:06Z: a search box and submenus too
            self.items += [Node(self, "entry", "Search"), Node(self, "item", "Folders"),
                           Node(self, "item", "Repositories"), Node(self, "item", "Environments")]

    def toggle(self):
        self.menu = not self.menu

    def choose(self, path):
        for n in self.items:
            n.checked = n.role == "radio" and (n.desc == path if path else n.name == "Start from scratch")
        self.chip.name = "Folder: " + (os.path.basename(path) if path else "Start from scratch")
        self.chip.desc = path or ""
        self.menu = False
        if self.dialog_after:                     # e.g. «Trust this workspace?», with its own Cancel
            self.dialog = Node(self, "dialog", self.dialog_after,
                               children=[Node(self, "push", "Cancel", press=self.cancel), Node(self, "push", "Trust")])

    def cancel(self):
        self.dialog = None

    def get_matches(self, rule, order, count, traverse):
        nodes = [self.chip] + (self.items if self.menu else []) + ([self.dialog] if self.dialog else [])
        return [n for n in nodes if n.role in rule[0]]


def tree_on(world):
    t = tree.Tree.__new__(tree.Tree)              # no bus: a fake app of the measured nodes
    t.a = types.SimpleNamespace(Atspi=At, rule=lambda roles, states: (tuple(roles), tuple(states)))
    t.r = types.SimpleNamespace(app=world, scope=None, _app=lambda: world)
    t._on_page = lambda page, frame=None, title=None: {"ok": True}
    t.uri = lambda: "https://claude.ai/epitaxy"

    def do(node):
        world.pressed.append(node.name)
        node.on_press()
    t._do = do
    return t


class SetFolder(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp()
        self.office = os.path.join(root, "digital-office")
        os.mkdir(self.office)
        self.world = World(self.office)
        self.t = tree_on(self.world)

    def test_the_office_is_chosen_by_its_path_and_read_back(self):
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual(a, {"ok": True, "folder": "Folder: digital-office", "pressed": self.office,
                             "was": "Folder: Start from scratch", "opened": True})
        self.assertEqual(self.world.pressed, ["Folder: Start from scratch", "digital-office"])
        self.assertFalse(self.world.menu, "no menu left up")

    def test_on_the_new_screen_the_office_is_a_check_item_and_still_chosen_by_its_path(self):
        """Measured after the 03:06Z recreate: «digital-office» a CHECK menu item (its description the path), beside a
        «Search» box and «Folders» / «Repositories» / «Environments» — the 03:07:46Z priming found no radio and chose
        nothing."""
        self.world = World(self.office, role="check")
        self.t = tree_on(self.world)
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("pressed"), a.get("folder")], [True, self.office, "Folder: digital-office"])
        self.assertEqual(self.world.pressed, ["Folder: Start from scratch", "digital-office"], "nothing else pressed")

    def _in_the_submenu(self):
        """The app's screen of 2026-12-22 (Examplef, DGO-3971): the office's folder only inside «Folders ›»."""
        w = World(self.office, role="check")
        office = w.items.pop(0)
        folders = next(n for n in w.items if n.name == "Folders")
        folders.on_press = lambda: w.items.append(office)
        self.world, self.t = w, tree_on(w)

    def test_a_folder_inside_the_folders_submenu_is_found_and_chosen_by_its_path(self):
        self._in_the_submenu()
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("pressed"), a.get("folder")], [True, self.office, "Folder: digital-office"])
        self.assertEqual(self.world.pressed, ["Folder: Start from scratch", "Folders", "digital-office"])

    def test_the_submenu_is_not_opened_on_a_page_that_changed(self):
        self._in_the_submenu()
        open_menu = self.world.toggle

        def toggle():
            open_menu()
            self.t.uri = lambda: "https://claude.ai/another"
        self.world.chip.on_press = toggle
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"], a)
        self.assertNotIn("Folders", self.world.pressed)

    def test_by_its_path_never_by_the_name_alone(self):
        other = os.path.join(tempfile.mkdtemp(), "digital-office")   # another checkout, the same last part
        os.mkdir(other)
        self.world = World(other, more=[self.office])
        self.t = tree_on(self.world)
        a = self.t.set_folder(self.office, page="new")
        self.assertTrue(a["ok"], a)
        self.assertEqual(self.world.chip.desc, self.office, "the one whose description is the path")

    def test_a_link_to_the_folder_is_the_folder(self):
        link = os.path.join(tempfile.mkdtemp(), "office")
        os.symlink(self.office, link)             # as /workspace/office
        a = self.t.set_folder(link, page="new")
        self.assertTrue(a["ok"], a)

    def test_a_folder_not_in_the_menu_is_closed_by_its_own_button_and_nothing_chosen(self):
        a = self.t.set_folder(tempfile.mkdtemp(), page="new")
        self.assertFalse(a["ok"])
        self.assertIn("has 0 item(s)", a["why"])
        self.assertEqual(self.world.pressed, ["Folder: Start from scratch"] * 2, "opened, then closed by its own button")
        self.assertFalse(self.world.menu)
        self.assertEqual(self.world.chip.name, "Folder: Start from scratch")

    def test_already_checked_in_its_menu_chooses_nothing(self):
        self.world.choose(self.office)
        self.world.chip.desc = ""                 # the button does not say its path: the menu is read
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("already")], [True, True])
        self.assertNotIn("digital-office", self.world.pressed, "its item never pressed")
        self.assertFalse(self.world.menu)

    def test_a_check_item_checked_is_already_so_only_when_the_button_reads_it(self):
        """On the new screen folders are CHECK items, and an extra folder is checked too: checked with the button on
        another folder is not «already» — and the item is never pressed (that would uncheck it)."""
        self.world = World(self.office, role="check")
        self.t = tree_on(self.world)
        self.world.items[0].checked = True        # checked as an extra folder; the button still on scratch
        self.world.chip.desc = ""
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"])
        self.assertIn("checked in the menu but the button reads «Folder: Start from scratch»", a["why"])
        self.assertNotIn("digital-office", self.world.pressed, "never pressed")

    def test_already_so_by_its_button_presses_nothing(self):
        self.world.choose(self.office)
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a.get("already")], [True, True])
        self.assertEqual(self.world.pressed, [])

    # Each press of the folder's way is a step in the server's log (Tree._mark, DGO-3982): its line of msg 7307 —
    # 17.9 s, «chosen, and its menu did not close» — had none, and when its menu was opened, its item pressed and its
    # close asked could not be read
    def marked(self):
        """The marks' words of one set_folder asked as the server asks it (answer starts the question's own steps)."""
        a = self.t.answer({"op": "set_folder", "path": self.office, "page": "new"})
        return a, [m[1] for m in self.t._marks]

    def test_a_folder_chosen_marks_the_buttons_press_and_the_choice(self):
        a, marks = self.marked()
        self.assertEqual([a["ok"], marks], [True, ["press", "choice"]])

    def test_a_folder_inside_the_submenu_marks_that_press_too(self):
        self._in_the_submenu()
        a, marks = self.marked()
        self.assertEqual([a["ok"], marks], [True, ["press", "submenu", "choice"]])

    def test_a_folder_not_in_the_menu_marks_the_press_and_its_own_close(self):
        self.office = tempfile.mkdtemp()           # a folder the menu does not have
        a, marks = self.marked()
        self.assertEqual([a["ok"], marks], [False, ["press", "close"]])

    def test_a_dialog_after_the_choice_marks_its_cancel(self):
        self.world.dialog_after = "Bypass all permissions?"
        a, marks = self.marked()
        self.assertEqual([a["ok"], marks], [True, ["press", "choice", "cancel"]])

    def test_already_so_marks_nothing(self):
        self.world.choose(self.office)
        a, marks = self.marked()
        self.assertEqual([a.get("already"), marks], [True, []])

    def test_a_dialog_up_presses_nothing(self):
        self.t.overlay = lambda: {"ok": True, "menu": 0, "dialog": ["Need more usage?"]}
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"])
        self.assertEqual(self.world.pressed, [])

    def test_a_dialog_after_the_choice_is_left_by_its_own_cancel_never_answered_and_said(self):
        """The folder's own mode («Bypass all permissions?» — the app keeps one per folder) or a trust question: its own
        Cancel, said; the button still read back (the reader)."""
        self.world.dialog_after = "Bypass all permissions?"
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual([a["ok"], a["dialog"], a["pressed"], a["folder"]],
                         [True, "Bypass all permissions?", self.office, "Folder: digital-office"])
        self.assertIn("Cancel", self.world.pressed)
        self.assertNotIn("Trust", self.world.pressed, "a person's to answer")
        self.assertIsNone(self.world.dialog)
        self.assertNotIn("dialog_up", a, "gone: never said up")

    def test_a_dialog_that_comes_late_is_still_cancelled_and_said(self):
        """The reader, round 5: a dialog may come as late as a menu's items — one read at once let it stay up."""
        self.world.dialog_after = "Bypass all permissions?"
        real = self.world.get_matches
        seen = {"n": 0}

        def late(rule, *a):                       # the dialog shows only from the 4th look for one
            if "dialog" in rule[0] and self.world.dialog is not None:
                seen["n"] += 1
                if seen["n"] < 4:
                    return [n for n in real(rule, *a) if n.role != "dialog"]
            return real(rule, *a)
        self.world.get_matches = late
        a = self.t.set_folder(self.office, page="new")
        self.assertEqual(a.get("dialog"), "Bypass all permissions?")
        self.assertIn("Cancel", self.world.pressed)
        self.assertIsNone(self.world.dialog, "never left up")

    def test_a_menu_that_will_not_close_is_never_ok(self):
        """The reader, round 4: «already so» with its menu still up would have the text pasted into the menu."""
        self.world.choose(self.office)
        self.world.chip.desc = ""
        self.world.toggle = lambda: setattr(self.world, "menu", True)   # its button opens it, never closes it
        self.world.chip.on_press = self.world.toggle
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"])
        self.assertIn("did not close", a["why"])

    def test_a_dialog_still_up_after_its_cancel_is_said_with_the_press(self):
        self.world.dialog_after = "Trust this workspace?"
        self.world.cancel = lambda: None          # its Cancel did nothing
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"])
        self.assertIn("STILL UP", a["why"])
        self.assertEqual(a["pressed"], self.office, "pressed: the box may be redrawn")
        self.assertTrue(a["dialog_up"], "said so, never guessed by the caller")

    def test_chosen_and_not_read_back_still_says_it_pressed(self):
        self.world.choose = lambda path: (setattr(self.world, "menu", False), setattr(self.world.chip, "name", "Folder: x"))
        self.world.items[0].on_press = lambda: self.world.choose(self.office)
        a = self.t.set_folder(self.office, page="new")
        self.assertFalse(a["ok"])
        self.assertEqual([a["pressed"], a["opened"]], [self.office, True])
        self.assertIn("the button reads «Folder: x»", a["why"])

    def test_no_path_is_refused(self):
        self.assertFalse(self.t.set_folder("digital-office", page="new")["ok"])
        self.assertEqual(self.world.pressed, [])


class Press(unittest.TestCase):
    """What `_do` presses: a check item's «check» (measured: «check», «showContextMenu»), never a context menu."""
    def tree_with(self, acts):
        t = tree.Tree.__new__(tree.Tree)
        self.done = []
        action = types.SimpleNamespace(get_n_actions=lambda a: len(acts), get_action_name=lambda a, i: acts[i],
                                       do_action=lambda a, i: self.done.append(acts[i]))
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Action=action))
        return t, types.SimpleNamespace(get_action_iface=lambda: "iface", get_name=lambda: "x")

    def test_a_check_item_is_checked(self):
        t, node = self.tree_with(["check", "showContextMenu"])
        t._do(node)
        self.assertEqual(self.done, ["check"])

    def test_a_press_after_a_context_menu_is_the_press(self):
        t, node = self.tree_with(["showContextMenu", "press"])
        t._do(node)
        self.assertEqual(self.done, ["press"])

    def test_only_a_context_menu_presses_nothing(self):
        t, node = self.tree_with(["showContextMenu"])
        with self.assertRaises(RuntimeError):
            t._do(node)
        self.assertEqual(self.done, [])


class AskedOnce(unittest.TestCase):
    def test_set_folder_presses_so_a_lost_answer_is_never_asked_again(self):
        src = Path(__file__).with_name("tree").read_text(encoding="utf-8")
        self.assertIn('("press", "set_model", "set_effort", "set_folder", "open_window", "close_window")', src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
