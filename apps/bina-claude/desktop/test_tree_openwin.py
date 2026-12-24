#!/usr/bin/env python3
"""test_tree_openwin — open_window under an app whose bus times out: a lost «New window» PRESS is «unknown», never a plain
error, and nothing else is; an error with its menu up closes the menu by its own button; a button is never pressed twice.

Measured 2026-12-15 06:16Z on the Dell (the pop-out proof, the app under load): «atspi_error: timeout from dbind» came
back from open_window as a plain error, so the drive answered «not-opened» at once and looked for no window — a window
the press may still open is one nobody records (DGO-3303). Checked with a tree whose nodes are fakes, no app needed.
    python3 apps/bina-claude/desktop/test_tree_openwin.py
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

MORE = "More options for a session"


class Node:
    def __init__(self, name):
        self.name = name

    def get_name(self):
        return self.name


def a_tree(press_fails=None, item_fails=None, action_fails=None, missing=()):
    """open_window's world: the session's title bar with its «More options for …»; menu items «Open in», «New window».
    `press_fails`: the node whose PRESS raises (sent, its reply lost); `item_fails`: the item whose look raises;
    `action_fails`: the node whose action READ raises (nothing pressed); `missing`: items not there."""
    t = tree.Tree.__new__(tree.Tree)
    t.pressed, t.forgot = [], []

    def do_action(node, i):
        t.pressed.append(node.get_name())
        if node.get_name() == press_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
    t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
        Role=types.SimpleNamespace(TOOL_BAR=1, PUSH_BUTTON=2, MENU_ITEM=3),
        Action=types.SimpleNamespace(do_action=do_action)))
    t.r = types.SimpleNamespace(scope="MAIN", app="APP")
    t._until = None
    more, bar = Node(MORE), Node("Session tools")
    items = {n: Node(n) for n in ("Open in", "New window") if n not in missing}
    t._on_page = lambda page: {"ok": True}
    t._showing = lambda roles, root: [bar] if roles == [1] else [more]

    def item(name, timeout=6.0):
        if name == item_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
        return items.get(name)
    t._item = item

    def action(node):
        if node.get_name() == action_fails:
            raise RuntimeError("atspi_error: timeout from dbind")
        return node, 0
    t._action = action
    t.forget = lambda: t.forgot.append(True)
    return t


class OpenWindow(unittest.TestCase):
    def test_a_lost_reply_to_the_new_window_press_is_unknown_so_the_drive_looks_for_the_window(self):
        t = a_tree(press_fails="New window")
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "unknown"})
        self.assertEqual(t.pressed, [MORE, "Open in", "New window"], "pressed once each")
        self.assertEqual(t.forgot, [True], "the nodes forgotten, as after any error")

    def test_an_error_before_the_press_is_never_unknown(self):
        """The reader: reading «New window»'s actions timing out pressed nothing — said as the error it is, the menu
        closed, never «unknown» (the drive would wait 28 s and say «pressed»)."""
        t = a_tree(action_fails="New window")
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, "Open in", MORE])

    def test_an_error_with_its_menu_up_closes_the_menu_by_its_own_button_and_stands(self):
        t = a_tree(item_fails="New window")
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, "Open in", MORE], "nothing chosen; closed by its own button, never Escape")

    def test_a_closing_press_whose_reply_is_lost_is_never_pressed_again(self):
        """The reader: the close of a refusal sat inside the try — a lost reply there was followed by a second press
        of the same button, opening the menu again."""
        t = a_tree(missing=("Open in",))
        keep = t.a.Atspi.Action.do_action
        n = [0]

        def do_action(node, i):
            n[0] += 1
            keep(node, i)
            if n[0] == 2:                          # the closing press: sent, its reply lost
                raise RuntimeError("atspi_error: timeout from dbind")
        t.a.Atspi.Action.do_action = do_action          # the real _do presses through it (the reader)
        with self.assertRaises(RuntimeError):
            t.open_window("local_s")
        self.assertEqual(t.pressed, [MORE, MORE], "the close once — never a third press")

    def test_a_close_that_fails_too_still_says_the_first_error(self):
        t = a_tree(item_fails="Open in")
        keep = t._do

        def do(node):
            if t.pressed:                          # the menu is up; its own button now times out too
                t.pressed.append(node.get_name())
                raise RuntimeError("second timeout")
            keep(node)
        t._do = do
        with self.assertRaisesRegex(RuntimeError, "timeout from dbind"):
            t.open_window("local_s")

    def test_the_way_through_is_as_before(self):
        t = a_tree()
        self.assertEqual(t.open_window("local_s"), {"ok": True, "pressed": "New window"})
        self.assertEqual(t.pressed, [MORE, "Open in", "New window"])
        self.assertEqual(t.forgot, [])


class Item:
    """A menu item whose answer libatspi KEEPS: the app gives its action from its `at`-th ask (never, when None), and
    an ask is made only for an item whose kept answer was dropped — an answer that came without the action stands."""
    def __init__(self, name, at=1, acts=("select", "showContextMenu")):
        self.name, self.at, self.acts, self.asks, self.dropped, self.kept = name, at, list(acts), 0, 0, None

    def get_name(self):
        return self.name

    def get_action_iface(self):
        if self.kept is None:
            self.asks += 1
            self.kept = self.at is not None and self.asks >= self.at
        return self if self.kept else None

    def clear_cache_single(self):
        self.dropped += 1
        self.kept = None


class Unanswered(Item):
    """An item the app did not answer for — libatspi keeps no such answer: asked anew at every look — in a libatspi
    whose call to drop what is kept is missing (`fails` None) or fails (`fails`: what it raises)."""
    fails = None

    def get_action_iface(self):
        self.asks += 1
        return self if self.at is not None and self.asks >= self.at else None

    def __getattribute__(self, name):
        if name == "clear_cache_single":
            fails = object.__getattribute__(self, "fails")
            if fails is None:
                raise AttributeError(name)
            def gone():
                raise fails
            return gone
        return object.__getattribute__(self, name)


WALL = 5000.0   # the wall clock's lead over the monotonic one here: a deadline read on the wrong clock shows


class Clock:
    """The server's clocks, moved by its own sleeps and by each look's cost — no real waiting. `look`: what a look
    costs — one number for every look, or a list, the first looks' costs (the rest cost nothing). `step`: (n, s) — the
    wall clock alone set s ahead at the n-th look, as a clock that was corrected."""
    def __init__(self, test, look=0.0, step=None):
        self.t, self.lead, self.slept, self.n, self.step = 1000.0, WALL, [], 0, step
        self.costs = list(look) if isinstance(look, (list, tuple)) else None
        self.each = 0.0 if self.costs is not None else look
        for name, f in (("monotonic", lambda: self.t), ("time", lambda: self.t + self.lead), ("sleep", self.sleep)):
            keep = getattr(tree.time, name)
            setattr(tree.time, name, f)
            test.addCleanup(setattr, tree.time, name, keep)

    def looked(self):
        self.n += 1
        self.t += self.costs.pop(0) if self.costs else self.each
        if self.step and self.step[0] == self.n:
            self.lead += self.step[1]
        if self.n > 2000:
            raise AssertionError("looks with no pause between them")

    def sleep(self, s):
        self.slept.append(s)
        self.t += s
        if self.t > 1120.0:
            raise AssertionError("a wait that never ends")

    @property
    def at(self):
        return round(self.t - 1000.0, 2)


def a_menu(test, items, look=0.0, until=None, step=None):
    """A tree whose _item, _action and _do are the real ones, over a menu that shows `items`; each look costs `look`."""
    clock = Clock(test, look, step)
    t = tree.Tree.__new__(tree.Tree)
    t.pressed, t.marks, t.looks = [], [], 0
    t._until = None if until is None else clock.t + WALL + until     # a question's deadline is on the wall clock

    def n_actions(act):
        if act is None:                            # libatspi's own words for it (measured, the HP 2026-12-23)
            raise TypeError("Argument 0 does not allow None as a value")
        return len(act.acts)
    t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(
        Role=types.SimpleNamespace(TOOL_BAR=1, PUSH_BUTTON=2, MENU_ITEM=3),
        Action=types.SimpleNamespace(get_n_actions=n_actions, get_action_name=lambda act, i: act.acts[i],
                                     do_action=lambda act, i: t.pressed.append((act.name, act.acts[i])))))
    t.r = types.SimpleNamespace(scope="MAIN", app="APP")
    t._mark = t.marks.append

    def showing(roles, root):
        t.looks += 1
        clock.looked()
        return list(items)
    t._showing = showing
    return t, clock


class ItemWithItsAction(unittest.TestCase):
    """A menu item seen without its action interface is not there yet (DGO-4027, the HP 2026-12-23 04:19Z)."""
    def test_one_that_has_it_at_once_is_returned_at_the_first_look_nothing_dropped(self):
        pin, item = Item("Pin", at=None), Item("Open in")
        t, clock = a_menu(self, [pin, item])
        self.assertIs(t._item("Open in"), item)
        self.assertEqual((t.looks, item.dropped, pin.dropped, pin.asks, t.marks, clock.slept), (1, 0, 0, 0, [], []))
        self.assertFalse(t._item_bare)

    def test_one_seen_without_it_is_dropped_found_again_and_returned_with_it(self):
        item = Item("Open in", at=2)
        t, clock = a_menu(self, [item])
        self.assertIs(t._item("Open in"), item)
        self.assertEqual((t.looks, item.asks, item.dropped), (2, 2, 1), "its kept answer dropped, then asked again")
        self.assertEqual(t.marks, ["Open in: no action yet"], "said once, for the server's log")
        self.assertTrue(t._item_bare)

    def test_one_without_it_at_two_looks_is_dropped_at_each(self):
        item = Item("Open in", at=3)
        t, clock = a_menu(self, [item])
        self.assertIs(t._item("Open in"), item)
        self.assertEqual((t.looks, item.dropped, t.marks), (3, 2, ["Open in: no action yet"]))

    def test_of_two_so_named_the_one_with_its_action_is_returned_at_that_look(self):
        bare, good = Item("Open in", at=None), Item("Open in")
        t, clock = a_menu(self, [bare, good])
        self.assertIs(t._item("Open in"), good)
        self.assertEqual((t.looks, t.marks), (1, []))

    def test_without_the_drop_an_answer_that_came_without_the_action_would_stand(self):
        """What the drop is for: libatspi keeps an answer that came — the same item, found again, says the same."""
        item = Item("Open in", at=2)
        item.clear_cache_single = lambda: None
        t, clock = a_menu(self, [item])
        self.assertIsNone(t._item("Open in"))
        self.assertEqual(item.asks, 1)

    def test_one_the_app_did_not_answer_for_is_asked_again_where_nothing_can_be_dropped(self):
        """The measured case as libatspi's source has it: an unanswered ask is «no action» once, and is not kept."""
        for fails in (None, RuntimeError("the node left"), TypeError("no")):
            item = Unanswered("Open in", at=2)
            item.fails = fails
            t, clock = a_menu(self, [item])
            self.assertIs(t._item("Open in"), item, repr(fails))
            self.assertEqual((t.looks, item.asks), (2, 2))

    def test_the_hps_first_look_that_ran_the_time_out_and_saw_it_bare_earns_more(self):
        """Measured: the look took ~8 s of a 6 s wait and gave «Open in» with no action — one more look had it."""
        item = Item("Open in", at=2)
        t, clock = a_menu(self, [item], look=8.0, until=19.0)
        self.assertIs(t._item("Open in"), item)
        self.assertEqual((t.looks, t._item_look), (2, 8.0))

    def test_the_more_is_counted_from_the_look_that_saw_it_however_long_that_look_took(self):
        item = Item("Open in", at=2)
        t, clock = a_menu(self, [item], look=[12.0], until=30.0)   # past its own 6 s and ITEM_BARE_S together
        self.assertIs(t._item("Open in"), item)

    def test_one_that_never_gets_it_is_none_after_item_bare_s_more_and_no_longer(self):
        for until in (None, 60.0):                 # every real question has its time set: the more is the same 3 s
            item = Item("Open in", at=None)
            t, clock = a_menu(self, [item], until=until)
            self.assertIsNone(t._item("Open in", timeout=1.0))
            self.assertAlmostEqual(clock.at, tree.ITEM_BARE_S, delta=0.11, msg="from the look that saw it — past its own 1 s")
            self.assertEqual(t.marks, ["Open in: no action yet"], "once, however many looks")
            self.assertEqual((t.pressed, t._item_bare), ([], True))
        self.assertEqual(tree.ITEM_BARE_S, 3.0)

    def test_seen_bare_within_its_own_time_it_is_looked_for_until_that_time_ends(self):
        item = Item("Open in", at=None)
        t, clock = a_menu(self, [item], until=60.0)
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertAlmostEqual(clock.at, 6.0, delta=0.11, msg="its own 6 s, the more inside them")

    def test_seen_bare_it_is_not_looked_for_into_the_last_two_seconds_of_the_questions_time(self):
        item = Item("Open in", at=None)
        t, clock = a_menu(self, [item], look=[1.0], until=5.0)     # seen bare at 1 s; the question ends at 5
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertAlmostEqual(clock.at, 3.0, delta=0.11, msg="until 3 s — 2 s before the question's end — not its own 6")
        self.assertGreater(t.looks, 5, "and looked for until then")

    def test_one_seen_bare_and_then_gone_from_the_menu_is_not_looked_for_into_those_two_seconds_either(self):
        items = [Item("Open in", at=None)]
        t, clock = a_menu(self, items, look=[1.0], until=5.0)
        shown = t._showing

        def showing(roles, root):
            got = shown(roles, root)
            del items[:]                           # seen once, then no longer in the menu
            return got
        t._showing = showing
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertAlmostEqual(clock.at, 3.0, delta=0.11)

    def test_no_look_is_begun_that_would_end_in_those_two_seconds_were_it_as_long_as_the_last(self):
        for until, looks in ((11.0, 1), (18.0, 1), (18.2, 2)):   # seen at 8 s by a look of 8 s: the next ends at 16.1
            item = Item("Open in", at=None)
            t, clock = a_menu(self, [item], look=8.0, until=until)
            self.assertIsNone(t._item("Open in"))
            self.assertEqual(t.looks, looks, until)

    def test_an_item_never_shown_is_none_at_its_own_time_as_before_whatever_the_questions_time(self):
        for until in (None, 2.0, 60.0):
            t, clock = a_menu(self, [Item("Pin")], until=until)
            self.assertIsNone(t._item("Open in", timeout=6.0))
            self.assertAlmostEqual(clock.at, 6.0, delta=0.11)
            self.assertEqual((t.marks, t._item_bare), ([], False))

    def test_an_item_never_shown_is_looked_for_once_when_the_look_and_its_pause_use_its_time_up_as_before(self):
        t, clock = a_menu(self, [Item("Pin")], look=5.95, until=60.0)
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertEqual((t.looks, clock.at), (1, 6.05), "its time is tested after the pause, as it always was")
        t, clock = a_menu(self, [Item("Pin")])
        self.assertIsNone(t._item("Open in", timeout=0))
        self.assertEqual(t.looks, 0, "no time, no look")

    def test_its_own_time_is_not_the_wall_clocks_and_the_questions_time_is(self):
        t, clock = a_menu(self, [Item("Pin")], step=(3, 1000.0))          # the wall clock set ahead at the third look
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertAlmostEqual(clock.at, 6.0, delta=0.11, msg="its own 6 s all the same")
        t, clock = a_menu(self, [Item("Open in", at=None)], until=60.0, step=(3, 1000.0))
        self.assertIsNone(t._item("Open in", timeout=6.0))
        self.assertLess(clock.at, 0.5, "the question's time is past by the wall clock: not looked for again")

    def test_an_action_read_on_an_item_without_one_says_so_and_presses_nothing(self):
        t, clock = a_menu(self, [])
        for name in ("Open in", "Pin", MORE):
            for ask in (t._action, t._do):
                with self.assertRaisesRegex(RuntimeError, "^an item with no action: the app gave none for it$"):
                    ask(Item(name, at=None))
        self.assertEqual(t.pressed, [])

    def a_window_menu(self, items, **kw):
        t, clock = a_menu(self, items, **kw)
        more, bar = Item(MORE, acts=("open", "showContextMenu")), Node("Session tools")
        menu = t._showing
        t._showing = lambda roles, root: [bar] if roles == [1] else [more] if roles == [2] else menu(roles, root)
        t._on_page = lambda page: {"ok": True}
        t.forget = lambda: None
        return t, clock

    def test_open_window_whose_items_come_late_with_their_actions_opens_the_window(self):
        """The HP's first try, whole: an 8 s look gave «Open in» with no action — a TypeError with the menu up."""
        t, clock = self.a_window_menu([Item("Open in", at=2), Item("New window", at=2)], look=[8.0], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": True, "pressed": "New window"})
        self.assertEqual(t.pressed, [(MORE, "open"), ("Open in", "select"), ("New window", "select")])

    def test_open_window_whose_open_in_never_gets_its_action_closes_its_menu_and_says_which(self):
        t, clock = self.a_window_menu([Item("Open in", at=None)], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "«Open in» gave no action"})
        self.assertEqual(t.pressed, [(MORE, "open"), (MORE, "open")], "nothing chosen; the menu closed by its own button")

    def test_open_window_whose_new_window_never_gets_its_action_says_that_one(self):
        t, clock = self.a_window_menu([Item("Open in"), Item("New window", at=None)], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "«New window» gave no action"})
        self.assertEqual(t.pressed, [(MORE, "open"), ("Open in", "select"), (MORE, "open")])

    def test_open_window_whose_open_in_came_late_and_has_no_new_window_says_that_of_this_look_alone(self):
        t, clock = self.a_window_menu([Item("Open in", at=2)], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "«Open in» has no «New window»"},
                         "«seen without its action» is said of the item this look was for, never of the one before it")

    def test_open_window_on_a_menu_without_the_item_says_so_as_before(self):
        t, clock = self.a_window_menu([Item("Pin")], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "its menu has no «Open in»"})
        t, clock = self.a_window_menu([Item("Open in")], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "«Open in» has no «New window»"})

    def test_open_window_in_its_callers_last_two_seconds_chooses_nothing_and_closes_its_menu(self):
        """As it was (the second reader, DGO-3303): «New window» found too late is not pressed."""
        t, clock = self.a_window_menu([Item("Open in"), Item("New window")], look=[0.1, 3.0], until=5.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "late"})
        self.assertEqual(t.pressed, [(MORE, "open"), ("Open in", "select"), (MORE, "open")])

    def test_open_window_whose_first_look_is_slow_and_finds_open_in_whole_opens_the_window_as_before(self):
        """The reader: the look that finds «Open in» carries the menu's opening — the slowest one, and no measure of
        the next. «late» before «Open in» is for an item that came late, never for this."""
        t, clock = self.a_window_menu([Item("Open in"), Item("New window")], look=[11.5, 1.0], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": True, "pressed": "New window"})
        self.assertEqual(t.pressed, [(MORE, "open"), ("Open in", "select"), ("New window", "select")])
        self.assertEqual(clock.at, 12.5)

    def test_open_window_counts_the_last_two_seconds_before_open_in_too(self):
        t, clock = self.a_window_menu([Item("Open in", at=2), Item("New window")], look=7.5, until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "late"}, "15.1 + 7.5 is inside the last 2 s of 24")
        self.assertEqual(t.pressed, [(MORE, "open"), (MORE, "open")])

    def test_open_window_measures_by_the_look_that_found_open_in_not_the_one_before(self):
        t, clock = self.a_window_menu([Item("Open in", at=2), Item("New window")], look=[1.0, 12.0], until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "late"}, "found at 13.1 by a look of 12 s")
        self.assertEqual(t.pressed, [(MORE, "open"), (MORE, "open")])

    def test_open_window_presses_new_window_found_before_the_last_two_seconds_whatever_its_look_took(self):
        """As it was: «New window» in hand before until − 2 is pressed — the rule there counts no look."""
        t, clock = self.a_window_menu([Item("Open in"), Item("New window")], look=[0.1, 1.5], until=5.0)
        self.assertEqual(t.open_window("local_s"), {"ok": True, "pressed": "New window"})

    def test_open_window_on_an_app_whose_every_look_is_slow_says_late_before_open_in_while_its_caller_hears(self):
        """The reader: an item seen bare is looked for again — on an app that stays slow that must not carry the
        question past its caller's wait (a socket that gave up reads «unknown», which the drive takes for pressed)."""
        t, clock = self.a_window_menu([Item("Open in", at=2), Item("New window")], look=8.0, until=24.0)
        self.assertEqual(t.open_window("local_s"), {"ok": False, "why": "late"})
        self.assertEqual(t.pressed, [(MORE, "open"), (MORE, "open")], "«Open in» never pressed; the menu closed")
        self.assertLess(clock.at, 22.0, "answered before its caller's last 2 s")


if __name__ == "__main__":
    unittest.main()
