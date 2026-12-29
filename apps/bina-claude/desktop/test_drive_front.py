#!/usr/bin/env python3
"""test_drive_front — no key, no click and no «Send» while another window is in front, and no file chooser is left up.

    python3 apps/bina-claude/desktop/test_drive_front.py

The app's file chooser, opened by the driver's own Ctrl+U and never seen by it, stood over the app for 49 minutes: every key
went into it, and no conversation began (DGO-3982, 2026-12-26). The screen here is a small one of its own: windows, which
of them is in front, and whether it makes way.
"""
import contextlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

HERE = Path(__file__).parent
MAIN, OTHER, CHOOSER = 0xE00002, 0x2600003, 0x2600013
APP_PID, SERVICE_PID = 499, 721


def load():
    """As the adapter runs it (server.mjs driverArgs): its source compiled, no file of its own — no `__file__` (the reader:
    a chooser's close that named it did nothing there, and every test that loads it by its path was green)."""
    mod = types.ModuleType("drive_front")
    sys.modules["drive_front"] = mod
    exec(compile((HERE / "drive").read_text(encoding="utf-8"), "drive", "exec"), mod.__dict__)
    return mod


class Screen(unittest.TestCase):
    def setUp(self):
        self.d = d = load()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        d.CHOOSER, d.INPUTS = home.name + "/chooser", home.name + "/inputs"
        d.UPLOADED, d.HOME = home.name, home.name
        self.now, self.wall = 1000.0, 1_800_000_000.0
        d.time = types.SimpleNamespace(monotonic=lambda: self.now, time=lambda: self.wall, sleep=self.pass_time,
                                       strftime=lambda *a: "00:00", localtime=lambda *a: None, gmtime=lambda *a: None)
        d.run, d.page_behind, d.main_behind = self.run_, lambda *a, **k: None, lambda text: None
        d.app_window = lambda patience=3.0, viewable=True: (str(MAIN), 0, 0, 900, 700) if self.main_up else None
        d.window = lambda: str(MAIN)
        d.view_crashed, d.ask_to_close = lambda: None, self.ask_to_close
        self.rows = []
        d.input_row = lambda **k: self.rows.append(k)
        self.main_up, self.front, self.modal, self.typed, self.asked = True, MAIN, False, [], []
        self.up = {}                              # chooser id → {"pid", "over", "deaf": how many asks it does not hear}
        self.others = {}                          # other windows: id → the process it is of
        self.end = self.now + 140.0
        d.left = lambda: self.end - self.now
        self.opens_after = None                   # Ctrl+U: seconds until the app's chooser is up
        self.due = None
        self.clip = b"the owner's"
        d.clip_get, d.clip_set = lambda: self.clip, lambda b: setattr(self, "clip", b)

    def pass_time(self, s):
        self.now += s
        self.wall += s
        if self.due is not None and self.now >= self.due:
            self.due = None
            self.chooser()

    def chooser(self, w=CHOOSER, pid=APP_PID, over=MAIN, deaf=0):
        self.up[w] = {"pid": pid, "over": over, "deaf": deaf}
        self.front, self.modal = w, True

    def close(self, w):
        self.up.pop(w, None)
        self.modal = bool(self.up)
        self.front = next(iter(self.up), MAIN)

    def run_(self, *a, inp=None, timeout=20, env=None):
        said = ""
        if a[:3] == ("xprop", "-root", "_NET_CLIENT_LIST"):
            said = "_NET_CLIENT_LIST(WINDOW): window id # " + ", ".join(hex(w) for w in (MAIN, *self.others, *self.up))
        elif a[:2] == ("xprop", "-id"):
            w = int(a[2], 0)
            if w == MAIN:
                said = f'WM_WINDOW_ROLE(STRING) = "browser-window"\n_NET_WM_PID(CARDINAL) = {APP_PID}\nWM_TRANSIENT_FOR:  not found.\n'
            elif w in self.others:
                said = f'WM_WINDOW_ROLE(STRING) = "browser-window"\n_NET_WM_PID(CARDINAL) = {self.others[w]}\nWM_TRANSIENT_FOR:  not found.\n'
            elif w in self.up:
                u = self.up[w]
                said = (f'WM_WINDOW_ROLE(STRING) = "GtkFileChooserDialog"\n_NET_WM_PID(CARDINAL) = {u["pid"]}\n'
                        + (f'WM_TRANSIENT_FOR(WINDOW): window id # {hex(u["over"])}\n' if u["over"] else "WM_TRANSIENT_FOR:  not found.\n"))
        elif a[:2] == ("xdotool", "getactivewindow"):
            said = str(self.front) if self.front else ""
        elif a[:2] == ("xdotool", "getwindowname"):
            said = "Open Files" if int(a[2]) in self.up else "Another"
        elif a[:2] == ("xdotool", "windowactivate"):
            w = int(a[3] if a[2] == "--sync" else a[2])
            if not self.modal or w in self.up:
                self.front = w
            if "key" in a:
                self.key(a[a.index("key") + 1:])
            if "click" in a:
                self.typed.append((self.front, "click"))
        elif a[:2] == ("xdotool", "key"):
            self.key(a[2:])
        return types.SimpleNamespace(stdout=said.encode(), stderr=b"", returncode=0)

    def ask_to_close(self, w):
        w = int(w)
        self.asked.append(w)
        if w in self.up:
            if self.up[w]["deaf"]:
                self.up[w]["deaf"] -= 1
            else:
                self.close(w)

    def key(self, keys):
        self.assertNotIn("--window", keys)        # GTK never hears a key handed to a window by its id
        for k in keys:
            self.typed.append((self.front, k))
            if k == "ctrl+u" and self.front == MAIN and self.opens_after is not None:
                self.due = self.now + self.opens_after
            if k == "Return" and self.front in self.up:
                self.close(self.front)


class InFront(Screen):
    def test_the_app_in_front_is_pressed_as_ever(self):
        self.d.press("ctrl+a")
        self.assertEqual(self.typed, [(MAIN, "ctrl+a")])

    def test_a_window_that_makes_way_is_only_passed(self):
        self.front = OTHER
        self.d.press("ctrl+a")
        self.assertEqual(self.typed, [(MAIN, "ctrl+a")])

    def test_no_key_goes_into_a_window_that_does_not_make_way(self):
        self.front, self.modal = OTHER, True
        t = self.now
        with self.assertRaises(self.d.NotInFront) as e:
            self.d.press("ctrl+a", "BackSpace")
        self.assertEqual(self.typed, [])
        self.assertIn("Another", str(e.exception))
        self.assertLess(self.now - t, 5)          # (each key took 16 s to land in the chooser)
        self.assertTrue(self.d._page_was_behind)

    def test_it_is_a_refusal_as_a_page_behind_is(self):
        self.assertTrue(issubclass(self.d.NotInFront, self.d.PageBehind))

    def test_nobody_can_tell_is_as_it_was(self):
        self.front = None
        self.d.press("ctrl+a")
        self.assertEqual([k for _, k in self.typed], ["ctrl+a"])
        self.main_up, self.front = False, OTHER
        self.assertIsNone(self.d.not_in_front())

    def test_after_a_key_that_may_have_sent_nothing_is_looked_at(self):
        self.d.pressed = True                     # (as page_behind: what follows Return is never refused)
        self.chooser()
        self.d.press("End")
        self.assertEqual([k for _, k in self.typed], ["End"])

    def test_a_paste_and_a_click_are_refused_too(self):
        self.front, self.modal = OTHER, True
        self.assertIn("in front of the app", self.d.paste_behind("hello"))
        self.d.covered_by = lambda: None
        with self.assertRaises(self.d.NotInFront):
            self.d.click_composer()
        self.assertEqual(self.typed, [])

    def test_send_is_not_pressed_by_name_behind_another_window(self):
        asked = []
        self.d._tree, self.d._sending = "tree", "hello"
        self.d.tree = lambda op, **k: asked.append(op) or {"ok": True}
        self.chooser()
        self.assertIn("nothing was sent", self.d.enter())
        self.assertEqual((asked, self.d.pressed), ([], False))
        self.close(CHOOSER)
        self.assertIsNone(self.d.enter())
        self.assertEqual((asked, self.d.pressed), (["press"], True))


    def test_send_is_looked_at_before_every_ask(self):
        # the first ask is answered «not pressed, late»; a chooser is up before the second (the second reader)
        asked = []
        self.d._tree, self.d._sending, self.d.left = "tree", "hello", lambda: 140.0

        def tree(op, **k):
            asked.append(op)
            self.chooser()
            return {"ok": False, "why": "late", "pressed": False}
        self.d.tree = tree
        self.assertIn("nothing was sent", self.d.enter())
        self.assertEqual((asked, self.d.pressed), (["press"], False))

    def test_the_drivers_chooser_that_comes_in_mid_call_is_closed_and_the_key_goes(self):
        self.d.write_json(self.d.CHOOSER, {"asked": self.wall - 30})
        self.chooser()
        self.d.press("ctrl+a")
        self.assertEqual((self.up, self.typed), ({}, [(MAIN, "ctrl+a")]))
        self.assertFalse(self.d._page_was_behind)

    def test_a_look_whose_caller_goes_on_leaves_no_mark(self):
        self.front, self.modal = OTHER, True
        self.assertTrue(self.d.not_in_front(mark=False))
        self.assertFalse(self.d._page_was_behind)

    def test_the_end_that_undoes_the_drives_own_selection_is_never_refused(self):
        self.d._selected = True
        self.front, self.modal = OTHER, True
        self.d.press("End")
        self.assertEqual([k for _, k in self.typed], ["End"])

    def test_an_escape_for_a_turn_never_goes_to_another_window(self):
        d, said = self.d, io.StringIO()
        d.records = lambda: {"local_a": {"sessionId": "local_a"}}
        d.approval = d.not_shown = d.busy_elsewhere = lambda *a, **k: None
        d.status, d.held_by_start, d.delivered_link = (lambda sid: ("busy", 1)), (lambda: False), lambda url: True
        self.chooser()
        with contextlib.redirect_stdout(said):
            d.cancel("local_a")
        self.assertEqual(json.loads(said.getvalue())["code"], "locked")
        self.assertEqual((self.typed, d.pressed), ([], False))


class Choosers(Screen):
    def test_both_kinds_are_known_and_nothing_else_is(self):
        self.chooser(CHOOSER, pid=APP_PID, over=None)
        self.chooser(CHOOSER + 1, pid=SERVICE_PID, over=MAIN)
        self.chooser(CHOOSER + 2, pid=SERVICE_PID, over=OTHER)   # another program's
        self.assertEqual(self.d.choosers(), [str(CHOOSER), str(CHOOSER + 1)])

    def test_one_over_another_window_of_the_app_is_the_apps(self):
        self.others = {OTHER: APP_PID}            # a pop-out of the app's
        self.chooser(CHOOSER, pid=SERVICE_PID, over=OTHER)
        self.assertEqual(self.d.choosers(), [str(CHOOSER)])

    def test_the_next_one_after_the_drivers_was_closed_is_a_persons(self):
        self.d.write_json(self.d.CHOOSER, {"asked": self.wall - 5})
        self.chooser()
        self.assertIsNone(self.d.chooser_over())
        self.chooser()
        self.assertIn("file chooser", self.d.chooser_over())
        self.assertEqual(len(self.asked), 1)

    def test_none_up_costs_a_call_nothing(self):
        self.assertIsNone(self.d.chooser_over())
        self.assertEqual((self.asked, self.typed, self.rows), ([], [], []))

    def test_the_drivers_own_is_closed_at_once_and_no_key_is_used(self):
        self.d.write_json(self.d.CHOOSER, {"asked": self.wall - 60})
        self.chooser(pid=SERVICE_PID)
        self.assertIsNone(self.d.chooser_over())
        self.assertEqual((self.up, self.asked, self.typed), ({}, [CHOOSER], []))

    def test_a_persons_is_left_to_them_and_the_call_sends_nothing(self):
        self.chooser()
        self.assertIn("file chooser", self.d.chooser_over())
        self.pass_time(self.d.CHOOSER_OLD_S - 1)
        self.assertIn("file chooser", self.d.chooser_over())
        self.assertEqual(self.asked, [])
        self.pass_time(2)
        self.assertIsNone(self.d.chooser_over())
        self.assertEqual(self.up, {})

    def test_a_new_one_of_a_person_counts_from_when_it_came(self):
        self.chooser()
        self.d.chooser_over()
        self.close(CHOOSER)
        self.assertIsNone(self.d.chooser_over())
        self.pass_time(self.d.CHOOSER_OLD_S + 1)
        self.chooser()                            # (the same id again: X gives an id back)
        self.assertIn("file chooser", self.d.chooser_over())
        self.assertEqual(self.asked, [])

    def test_a_note_of_an_hour_ago_or_of_tomorrow_makes_none_the_drivers(self):
        for asked in (self.wall - 3600, self.wall + 3600):
            self.d.write_json(self.d.CHOOSER, {"asked": asked})
            self.up.clear()
            self.chooser()
            self.assertIn("file chooser", self.d.chooser_over())
        self.assertEqual(self.asked, [])

    def test_one_that_does_not_hear_is_asked_again_and_then_said(self):
        self.d.write_json(self.d.CHOOSER, {"asked": self.wall})
        self.chooser(deaf=2)
        self.assertIsNone(self.d.chooser_over())
        self.assertEqual(len(self.asked), 3)
        self.chooser(deaf=99)
        self.assertIn("nothing was pressed", self.d.chooser_over())

    def test_a_call_under_one_answers_locked_and_asks_the_page_nothing(self):
        d = self.d
        d.LOCK = self.d.CHOOSER + ".lock"
        d.send = d.new = lambda *a: self.fail("the call went on")
        d.clipboard_again = lambda: None
        d.sys = types.SimpleNamespace(stdin=io.StringIO("hello"), stderr=sys.stderr, exit=sys.exit, executable=sys.executable)
        self.chooser()
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            d.main(["send", "local_a"])
        self.assertEqual(json.loads(said.getvalue())["code"], "locked")
        self.assertEqual(self.typed, [])


class Attach(Screen):
    def files(self, *names):
        for n in names:
            Path(self.d.UPLOADED, n).write_text("x")
        return list(names)

    def test_every_file_goes_through_its_own_chooser(self):
        self.opens_after = 0.5
        self.assertIsNone(self.d.attach(self.files("a.txt", "קובץ.pdf")))
        each = [(MAIN, "ctrl+u")] + [(CHOOSER, k) for k in ("ctrl+l", "ctrl+a", "ctrl+v", "Return")]
        self.assertEqual(self.typed, each * 2)
        self.assertEqual((self.up, self.clip), ({}, b"the owner's"))
        self.assertEqual(self.d.read_json(self.d.CHOOSER)["asked"], 0)

    def test_a_chooser_of_the_file_service_that_comes_late_is_seen(self):
        self.opens_after = 9.0
        opened = self.chooser
        self.chooser = lambda: opened(pid=SERVICE_PID)
        self.assertIsNone(self.d.attach(self.files("a.txt")))

    def test_one_that_never_came_in_time_is_closed_by_the_next_call(self):
        self.opens_after = self.d.CHOOSER_OPENS_S + 5
        self.assertIn("did not open", self.d.attach(self.files("a.txt")))
        self.pass_time(10)
        self.assertTrue(self.up)
        self.assertIsNone(self.d.chooser_over())
        self.assertEqual(self.up, {})

    def test_one_that_did_not_take_the_file_is_not_left_up(self):
        self.opens_after = 0.5
        self.key_, self.key = self.key, lambda keys: self.key_([k for k in keys if k != "Return"])
        self.assertIn("did not take", self.d.attach(self.files("a.txt")))
        self.assertEqual(self.up, {})

    def test_many_slow_ones_end_while_the_call_has_time_for_the_rest(self):
        self.opens_after = 15.0                   # ten of them took 173 s of a call the adapter ends at 200 (the reader)
        said = self.d.attach(self.files(*"abcdefghij"))
        self.assertIn("chooser", said)
        self.assertGreaterEqual(self.d.left(), self.d.ATTACH_KEEPS - 1)
        self.assertEqual(self.clip, b"the owner's")

    def test_none_goes_in_when_there_is_no_time_for_all(self):
        self.opens_after = 0.5
        self.end = self.now + self.d.ATTACH_KEEPS + 3 * self.d.ATTACH_ONE_S - 1
        self.assertIn("no time left", self.d.attach(self.files("a.txt", "b.txt", "c.txt")))
        self.assertEqual(self.typed, [])

    def test_a_key_that_was_refused_asked_for_nothing(self):
        def behind(*a, **k):
            return "the page is behind"
        self.d.page_behind = behind
        with self.assertRaises(self.d.PageBehind):
            self.d.attach(self.files("a.txt"))
        self.assertEqual(self.d.read_json(self.d.CHOOSER)["asked"], 0)

    def test_a_persons_chooser_up_already_is_not_taken_for_the_drivers(self):
        self.chooser()
        self.assertIn("file chooser", self.d.attach(self.files("a.txt")))
        self.assertEqual((self.asked, self.typed), ([], []))

    def test_a_path_is_never_typed_into_the_app(self):
        self.opens_after = 0.5
        opened = self.chooser

        def behind():                             # up, and the app's main window in front of it all the same
            opened()
            self.front = MAIN
        self.chooser = behind
        run = self.d.run
        self.d.run = lambda *a, **k: run("true") if a[:2] == ("xdotool", "windowactivate") and str(CHOOSER) in a else run(*a, **k)
        self.assertIn("did not take", self.d.attach(self.files("a.txt")))
        self.assertEqual(self.typed, [(MAIN, "ctrl+u")])
        self.assertEqual(self.clip, b"the owner's")

    def test_a_file_the_door_did_not_take_opens_nothing(self):
        self.assertIn("not one the door took", self.d.attach(["../x"]))
        self.assertEqual(self.typed, [])


if __name__ == "__main__":
    unittest.main()
