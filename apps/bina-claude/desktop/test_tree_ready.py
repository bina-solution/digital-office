#!/usr/bin/env python3
"""test_tree_ready — «Send» pressed only on a page that holds ALL a start set: tree.press(ready=…) (DGO-3982).

    python3 apps/bina-claude/desktop/test_tree_ready.py
"""
import importlib.machinery
import importlib.util
import os
import tempfile
import types
import unittest
from pathlib import Path


def load(name):
    ld = importlib.machinery.SourceFileLoader(name + "_rd", str(Path(__file__).with_name(name)))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader(name + "_rd", ld))
    ld.exec_module(m)
    return m


tree_mod = load("tree")
HOME = os.path.realpath(tempfile.mkdtemp())
OFFICE = os.path.join(HOME, "office")
os.mkdir(OFFICE)
os.symlink(OFFICE, os.path.join(HOME, "link"))


class Unanswered(Exception):
    pass


class Ready(unittest.TestCase):
    def a_tree(self, folder="Folder: office", desc=None, model="Model: Opus 5.5 Extra", menu=0, dialog=(), silent=None):
        t, self.did = tree_mod.Tree.__new__(tree_mod.Tree), []
        action = types.SimpleNamespace(get_n_actions=lambda a: 1, get_action_name=lambda a, i: "press",
                                       do_action=lambda a, i: self.did.append(a))

        def desc_of():
            if silent == "desc":
                raise Unanswered("a read of the app was not answered")
            return OFFICE if desc is None else desc
        fold = types.SimpleNamespace(get_name=lambda: folder, get_description=desc_of)
        send = types.SimpleNamespace(get_name=lambda: "Send", get_action_iface=lambda: "SEND")
        t.a = types.SimpleNamespace(Atspi=types.SimpleNamespace(Action=action), Unanswered=Unanswered,
                                    buttons_after=lambda page, box, n: [send], asked=lambda read, nothing=None, until=None: read())
        t.r = types.SimpleNamespace(page=1, box=2, row=None)
        t._until = None
        t._on_page = lambda *a: {"ok": True, "page_ok": True, "text": "hello", "buttons": [folder, model, "Send"]}
        t._row_button = lambda lead: (fold, folder) if folder.startswith(lead) else (None, "")
        t._folder_button = lambda: fold if folder.startswith("Folder:") else None
        t.text = lambda: self.box.pop(0) if self.box else "hello"
        self.box = []
        t._model_reads = lambda: model
        t._asked = lambda read, *a: read()
        t.overlay = lambda: ({"ok": False, "why": "app"} if silent == "overlay"
                             else {"ok": True, "menu": menu, "dialog": list(dialog)})
        return t

    def press(self, t, text="hello", model="Opus 5.5", folder=OFFICE, effort="Extra"):
        return t.press("Send", "new", text=text, model=model, ready={"folder": folder, "effort": effort})

    def test_all_of_it_there_is_pressed(self):
        self.assertEqual(self.press(self.a_tree()), {"ok": True, "pressed": "Send"})
        self.assertEqual(self.did, ["SEND"])

    def test_the_same_folder_by_another_path_is_that_folder(self):
        self.assertTrue(self.press(self.a_tree(), folder=os.path.join(HOME, "link"))["ok"])

    def test_what_is_missing_is_named_and_nothing_is_pressed(self):
        for t, off in ((dict(folder="Folder: Start from scratch", desc=""), ["folder"]),
                       (dict(desc="/somewhere/else/office"), ["folder"]),          # the same last part, another folder
                       (dict(folder="Add"), ["folder"]),                            # no folder button read
                       (dict(model="Model: Haiku 5.5 Extra"), ["model"]),
                       (dict(model="Model: Opus 5.5 Medium"), ["effort"]),
                       (dict(model=""), ["model", "effort"]),
                       (dict(menu=3), ["menu"]), (dict(dialog=["Need more usage?"]), ["dialog"]),
                       (dict(silent="overlay"), ["menu"])):                         # the screen could not be read
            got = self.press(self.a_tree(**t))
            self.assertEqual(got, {"ok": False, "why": "not ready", "off": off, "pressed": False}, t)
            self.assertEqual(self.did, [])

    def test_a_read_nobody_answered_presses_nothing_and_says_so(self):
        got = self.press(self.a_tree(silent="desc"))
        self.assertEqual([got["ok"], got["pressed"], self.did], [False, False, []])
        self.assertTrue(got["why"].startswith("read failed twice"))

    def test_another_text_is_said_first(self):
        self.assertEqual(self.press(self.a_tree(), text="other")["why"], "text")

    def test_words_typed_while_it_read_are_never_sent(self):
        t = self.a_tree()
        self.box = ["hello and more"]
        self.assertEqual(self.press(t), {"ok": False, "why": "text", "pressed": False})
        self.assertEqual(self.did, [])

    def test_no_model_and_no_effort_named_are_not_asked(self):
        self.assertTrue(self.press(self.a_tree(model="Model: Haiku 5.5"), model=None, effort=None)["ok"])

    def test_through_the_servers_answer(self):
        t = self.a_tree()
        seen = []
        t.press = lambda *a: seen.append(a) or {"ok": True}
        for given, want in (({"folder": OFFICE}, {"folder": OFFICE}), ("x", None), (None, None)):
            t._pulsed = None
            t.answer({"op": "press", "name": "Send", "page": "new", "text": "hello", "ready": given})
            self.assertEqual(seen[-1][-1], want)
        self.assertFalse(t._reads_dock, "the banners above the box are not read for a press")
        t.state = lambda *a, **k: {"ok": True}
        t.answer({"op": "state"})
        self.assertTrue(t._reads_dock)


if __name__ == "__main__":
    unittest.main()
