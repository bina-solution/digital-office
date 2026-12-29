"""test_a11y_stalled — a call that ran out makes the rest of its question patient; an app that answers is untouched
(DGO-3982)."""
import importlib.machinery, importlib.util, os, time, types, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    ld = importlib.machinery.SourceFileLoader("a11y_st", os.path.join(HERE, "a11y"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("a11y_st", ld))
    ld.exec_module(m)
    return m


class Stalled(unittest.TestCase):
    def setUp(self):
        self.a, self.now, self.named, self.script, self.went = load(), 1000.0, [], [], []
        case = self

        class Accessible:
            def get_role(self): return case.call("role")
            def get_name(self): return case.call("name")

        class Action:
            def do_action(self): return case.call("act")
        self.a.Atspi = types.SimpleNamespace(set_timeout=lambda ms, up: self.named.append(ms), Accessible=Accessible,
                                             Action=Action)
        for n in ("time", "monotonic"):
            p = mock.patch.object(time, n, lambda: self.now)
            p.start()
            self.addCleanup(p.stop)
        self.a.fit_calls()
        self.a.call_time(0)
        self.a.patience(0)
        self.a.ask_until(1015.0)
        self.a.waits(True)
        self.node, self.act = Accessible(), Action()

    def call(self, what):
        """The app: each entry of `script` is how long it takes; longer than the call was given, it runs out."""
        given, took = self.a._call_s, self.script.pop(0) if self.script else 0.02
        self.went.append(what)
        self.now += min(took, given)
        if took > given:
            if what == "name":
                return ""
            raise RuntimeError("atspi_error: timeout from dbind")
        return "x"

    def test_an_app_that_answers_is_asked_as_ever(self):
        self.named.clear()
        self.assertEqual((self.node.get_role(), self.a.asked(self.node.get_name)), ("x", "x"))
        self.assertEqual((self.named, self.a._patience, len(self.went)), ([], 0.0, 2))

    def test_a_name_and_a_role_wait_out_a_stall(self):
        for read in (lambda: self.a.asked(self.node.get_name), lambda: self.node.get_role()):
            self.setUp()
            self.script = [9, 4.0]
            self.assertEqual(read(), "x")
            self.assertEqual(len(self.went), 2)

    def test_never_past_what_its_asker_has_left(self):
        self.script = [99] * 9
        with self.assertRaises(self.a.Unanswered):
            self.a.asked(self.node.get_name)
        self.assertLessEqual(self.now, 1015.0)
        self.setUp()
        self.script = [99] * 9
        with self.assertRaises(Exception):
            self.node.get_role()
        self.assertEqual(len(self.went), 2, "a read that raises is asked once more, not on and on")

    def test_an_act_is_never_made_twice(self):
        self.script = [9, 0.1]
        with self.assertRaises(RuntimeError):
            self.act.do_action()
        self.assertEqual(self.went, ["act"])

    def test_a_measured_patience_a_little_over_the_least_waits_too(self):
        self.a.patience(0.95)                                  # one cheap call of 0.15 s (the reader)
        self.script = [9, 4.0]
        self.assertEqual(self.a.asked(self.node.get_name), "x")

    def test_a_question_that_does_not_wait_ends_as_ever(self):
        for off in (lambda: self.a.waits(False), lambda: self.a.ask_until(None)):
            self.setUp()
            off()
            self.script = [9, 0.1]
            with self.assertRaises(RuntimeError):
                self.node.get_role()
            self.assertEqual((len(self.went), self.a._patience), (1, 0.0))
            self.script = [99] * 9
            with self.assertRaises(self.a.Unanswered):
                self.a.asked(self.node.get_name)
            self.assertLessEqual(self.now, 1000.0 + 4 * 0.8 + 0.01)

    def test_the_next_question_starts_as_ever(self):
        self.script = [9]
        self.node.get_role()
        self.a.patience(0)
        self.assertEqual(self.a._patience, 0.0)


class Which(unittest.TestCase):
    def test_only_what_presses_nothing_late_waits(self):
        ld = importlib.machinery.SourceFileLoader("tree_st", os.path.join(HERE, "tree"))
        tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree_st", ld))
        ld.exec_module(tree)
        said, at = [], {}
        t = object.__new__(tree.Tree)
        t.a, t.r = types.SimpleNamespace(waits=said.append), types.SimpleNamespace(row=None)
        t._heard_at, t._fitted = time.monotonic(), 1
        for op in ("state", "wait", "focus", "overlay", "frames", "press", "open_window", "close_window", "set_model",
                   "set_effort", "set_folder", "close_menu", "pulse"):
            setattr(t, op if op != "pulse" else "_pulse", lambda *a, **k: at.setdefault(op, said[-1]) or {"ok": True})
            t._pulsed = None
            t.answer({"op": op})
        self.assertEqual(sorted(k for k, v in at.items() if v), ["focus", "frames", "overlay", "press", "state", "wait"])
        self.assertEqual(sorted(k for k, v in at.items() if not v), ["close_menu", "close_window", "open_window",
                                                                    "pulse", "set_effort", "set_folder", "set_model"])
        t._fitted = 0
        t.answer({"op": "state"})
        self.assertFalse(said[-1], "no call could be wrapped: a patience would be cut by nothing")

    def test_nothing_is_up_is_never_said_of_a_search_nobody_answered(self):
        ld = importlib.machinery.SourceFileLoader("tree_st", os.path.join(HERE, "tree"))
        tree = importlib.util.module_from_spec(importlib.util.spec_from_loader("tree_st", ld))
        ld.exec_module(tree)
        a, now = load(), [1000.0]
        t = object.__new__(tree.Tree)
        role = types.SimpleNamespace(DIALOG=1, ALERT=2, **{r: 3 for r in tree.Tree.MENU_ROLES})
        a.Atspi = types.SimpleNamespace(Role=role, set_timeout=lambda ms, up: None)
        t.a, t.r = a, types.SimpleNamespace(_app=lambda: object(), error="")

        def silent(roles, root):
            now[0] += a._call_s
            return []
        t._showing = silent
        with mock.patch.object(time, "time", lambda: now[0]), mock.patch.object(time, "monotonic", lambda: now[0]):
            with self.assertRaises(a.Unanswered):
                t.overlay()
            t._showing = lambda roles, root: []
            self.assertEqual(t.overlay(), {"ok": True, "menu": 0, "dialog": []})


if __name__ == "__main__":
    unittest.main()
