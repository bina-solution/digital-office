#!/usr/bin/env python3
"""test_tree_send_enabled — a press writes what the button said of itself, and is made all the same (DGO-3982).

    python3 apps/bina-claude/desktop/test_tree_send_enabled.py
"""
import importlib.machinery
import importlib.util
import json
import os
import tempfile
import time
import types
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_l = importlib.machinery.SourceFileLoader("tree_se", str(Path(__file__).with_name("tree")))
tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree_se", _l))
_l.exec_module(tree)
STATES = types.SimpleNamespace(SHOWING="showing", ENABLED="enabled", SENSITIVE="sensitive")


class Set(set):
    contains = set.__contains__


class Enabled(unittest.TestCase):
    def press(self, *states, did=True, read=None, until=None, lat=0.0):
        self.did = []
        action = types.SimpleNamespace(get_n_actions=lambda a: 1, get_action_name=lambda a, i: "press",
                                       do_action=lambda a, i: self.did.append(a) or did)
        send = types.SimpleNamespace(get_name=lambda: "Send", get_action_iface=lambda: "SEND",
                                     get_state_set=read or (lambda: Set(states)))
        t = tree.Tree.__new__(tree.Tree)
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Action=action, StateType=STATES),
                                    buttons_after=lambda page, box, n: [send])
        t.r = types.SimpleNamespace(page=1, box=2, row=None)
        t._until, t._lat = until, lat
        t._on_page = lambda *a: {"ok": True, "page_ok": True, "text": "hello", "buttons": ["Send"]}
        got = t.press("Send", "new", text="hello")
        self.assertEqual(self.did, ["SEND"], "pressed once, whatever its states said")
        return got

    def test_on_and_off_are_written(self):
        self.assertEqual(self.press("showing", "enabled"), {"ok": True, "pressed": "Send", "did": True, "off": False})
        self.assertEqual(self.press("showing", "sensitive")["off"], False)
        self.assertEqual(self.press("showing")["off"], True)

    def test_what_was_not_read_is_not_said(self):
        def late():
            raise RuntimeError("timeout from dbind")
        self.assertEqual(self.press(read=late), {"ok": True, "pressed": "Send", "did": True})
        self.assertNotIn("off", self.press())

    def test_the_apps_no_is_written_and_never_pressed_again(self):
        self.assertEqual(self.press("showing", "enabled", did=False), {"ok": True, "pressed": "Send", "did": False, "off": False})

    def test_near_the_end_of_its_callers_wait_it_is_not_asked(self):
        # an app that took 1 s for its one cheap call may take 3.5 s for this one: the press would be «late»
        never = lambda: self.fail("the states were read in the press's own time")   # noqa: E731
        now = time.time()
        self.assertEqual(self.press(read=never, until=now + 6, lat=1.0), {"ok": True, "pressed": "Send", "did": True})
        self.assertEqual(self.press("showing", "enabled", until=now + 60, lat=1.0)["off"], False)

    def test_the_line_of_the_log_says_both_and_no_word_of_the_message(self):
        got = {"ok": True, "pressed": "Send", "did": True, "off": True}
        tree.note({"op": "press", "name": "Send", "page": "new", "text": "my own words"}, got, 0.4)
        line = Path(tree.LOG).read_text(encoding="utf-8").splitlines()[-1]
        self.assertEqual([json.loads(line)[k] for k in ("did", "off")], [True, True])
        self.assertNotIn("my own words", line)


if __name__ == "__main__":
    unittest.main()
