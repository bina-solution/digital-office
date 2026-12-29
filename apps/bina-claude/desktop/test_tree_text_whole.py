"""test_tree_text_whole — a paragraph's words are read in ONE call, and read name by name wherever that says nothing
(DGO-3982)."""
import importlib.machinery, importlib.util, os, time, types, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name):
    ld = importlib.machinery.SourceFileLoader("tw_" + name, os.path.join(HERE, name))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("tw_" + name, ld))
    ld.exec_module(m)
    return m


tree = load("tree")


class Unanswered(Exception):
    pass


class N:
    def __init__(self, name="", kids=(), role="paragraph", text=None):
        self.name, self.kids, self.role, self.whole, self.asked = name, list(kids), role, text, 0

    def get_child_count(self): self.asked += 1; return len(self.kids)
    def get_child_at_index(self, i): return self.kids[i]
    def get_name(self): self.asked += 1; return self.name
    def get_role(self): return self.role


def get_text(p, a, b):
    if isinstance(p.whole, Exception):
        raise p.whole
    return p.whole


def read(*paras, Text=types.SimpleNamespace(get_text=get_text)):
    t = object.__new__(tree.Tree)
    t.a = types.SimpleNamespace(Unanswered=Unanswered, unanswered_s=lambda: 0.75, Atspi=types.SimpleNamespace(
        Role=types.SimpleNamespace(LIST="list", LIST_ITEM="item", PARAGRAPH="paragraph"), Text=Text))
    t.r = types.SimpleNamespace(box=N(kids=paras))
    return t.text()


def words(text, *names):
    return N(kids=[N(n) for n in names], text=text)


class Whole(unittest.TestCase):
    def test_a_paragraph_is_one_call(self):
        p = words("שלום עולם", "שלום ", "עולם")
        self.assertEqual(read(p, words("b", "b")), "שלום עולם\nb")
        self.assertEqual(p.asked + sum(k.asked for k in p.kids), 0)

    def test_name_by_name_where_it_says_nothing_or_holds_an_object(self):
        for text in ("", None, "a\ufffcb", RuntimeError("no such interface")):
            self.assertEqual(read(words(text, "a", "@x", "b")), "a@xb", repr(text))
        self.assertEqual(read(words("other", "a"), Text=None), "a")

    def test_an_empty_paragraph_stays_an_empty_line(self):
        self.assertEqual(read(words("a", "a"), words(""), words("b", "b")), "a\n\nb")

    def test_not_answered_is_never_a_shorter_text(self):
        for e in (Unanswered("x"), RuntimeError("atspi_error: timeout from dbind")):
            with self.assertRaises(Unanswered):
                read(words("a", "a"), words(e, "b"))

    def test_a_timeout_after_the_whole_wait_is_asked_again(self):
        real, now, said = load("a11y"), [0.0], []

        def slow(p, a, b):
            said.append(1)
            if len(said) == 1:
                now[0] += 0.8
                raise RuntimeError("atspi_error: timeout from dbind")
            return "whole"
        t = object.__new__(tree.Tree)
        real.Atspi = types.SimpleNamespace(Role=types.SimpleNamespace(LIST="list", LIST_ITEM="item",
                                           PARAGRAPH="paragraph"), Text=types.SimpleNamespace(get_text=slow))
        t.a, t.r = real, types.SimpleNamespace(box=N(kids=[words("", "w")]))
        with mock.patch.object(time, "monotonic", lambda: now[0]):
            self.assertEqual((t.text(), len(said)), ("whole", 2))

    def test_what_stands_beside_the_paragraphs_is_read_as_ever(self):
        self.assertEqual(read(N(name="Prompt", role="static", text="Prompt")), "")

    def test_a_list_keeps_its_markers(self):
        item = N(role="item", kids=[N("1. "), words("one", "one")])
        self.assertEqual(read(N(role="list", kids=[item], text="\ufffc")), "1. one")


if __name__ == "__main__":
    unittest.main()
