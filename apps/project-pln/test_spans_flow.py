"""test_spans_flow.py — a work item that moved between two builds of the timeline feed is told on dgo:flow:project-pln
(no network, no redis).

    python3 apps/project-pln/test_spans_flow.py

Why: the tasks verb tells what it wrote, but an item moved in Plane's own screen passed no verb and was told nowhere
(DGO-1885). spans.py already rebuilds every started and completed item; what is asked: the first build is a
baseline and tells nothing; an item that entered `started` is `task.in_progress`, one that entered `completed` is
`task.done`, titled by its ref, name and state, with no description; an item that stayed is not told again; more
moves than TELL_MAX are one summary line; no publisher is nothing; a publisher that raises never fails the feed;
`_refresh` keeps the ids of a good build and tells against the one before; a move is news only when its own time
is after the build before began, so an item a partial build left out is not told when it comes back.
"""
import importlib.util
import json
import os
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    spec = importlib.util.spec_from_file_location("spans_flow_under_test", os.path.join(HERE, "spans.py"))
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"PLANE_FLOW_TELL_MAX": "3", "PLANE_SPANS_TOLD": "/nonexistent/told.json"}):
        spec.loader.exec_module(mod)
    return mod


def span(n, group, state):
    return {"id": f"DGO:item{n}:{group}", "svc": f"DGO-{n} · פריט {n}", "svcid": f"item{n}", "label": f"DGO-{n}",
            "status": "running" if group == "started" else "ok", "s": n, "e": None,
            "meta": {"project": "DGO", "module": "דיווחים", "state": state, "priority": "high", "assignees": []}}


class Pub:
    def __init__(self, raises=False):
        self.events, self.raises = [], raises

    def emit(self, app, typ, title, data=None, link=""):
        if self.raises:
            raise RuntimeError("redis away")
        self.events.append((app, typ, title, data))
        return True


class TellMoves(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_baseline_tells_nothing(self):
        pub = Pub()
        self.assertEqual(self.m.tell_moves(None, [span(1, "started", "בתהליך")], pub), 0)
        self.assertEqual(pub.events, [])

    def test_a_move_is_told_once(self):
        pub = Pub()
        before = [span(1, "started", "בתהליך"), span(2, "started", "בתהליך")]
        after = [span(1, "started", "בתהליך"), span(2, "completed", "הושלם"), span(3, "started", "בבדיקה")]
        self.assertEqual(self.m.tell_moves({s["id"] for s in before}, after, pub), 2)
        self.assertEqual([(e[1], e[2]) for e in pub.events],
                         [("task.done", "DGO-2 · פריט 2 → הושלם"), ("task.in_progress", "DGO-3 · פריט 3 → בבדיקה")])
        self.assertEqual(pub.events[0][0], "project-pln")
        self.assertEqual(pub.events[0][3], {"ref": "DGO-2", "project": "DGO", "state": "הושלם", "module": "דיווחים", "via": "board"})

    def test_many_moves_are_one_line_past_the_cap(self):
        pub = Pub()
        self.m.tell_moves(set(), [span(n, "started", "בתהליך") for n in range(1, 8)], pub)
        self.assertEqual(len(pub.events), 4)
        self.assertEqual((pub.events[-1][1], pub.events[-1][3]["count"]), ("task.moved", 4))

    def test_no_publisher_and_a_failing_one(self):
        self.m.flowpub = None
        self.assertEqual(self.m.tell_moves(set(), [span(1, "started", "x")]), 0)
        self.assertEqual(self.m.tell_moves(set(), [span(1, "started", "x")], Pub(raises=True)), 0)

    def test_refresh_tells_against_the_build_before(self):
        pub = Pub()
        self.m.flowpub = pub
        now = int(time.time() * 1000)
        done = {**span(1, "completed", "הושלם"), "e": now + 5000}
        builds = [[span(1, "started", "בתהליך")], None, [done]]
        with mock.patch.object(self.m, "build", side_effect=lambda since: builds.pop(0)):
            self.m._refresh()                      # the baseline
            self.m._refresh()                      # a failed build: nothing told, the ids kept
            self.m._refresh()
        self.assertEqual([(e[1], e[3]["ref"]) for e in pub.events], [("task.done", "DGO-1")])

    def test_a_restart_loses_no_move(self):
        # 2026-12-29 (msg 9428): the feed was started again four times in two days, each first build told nothing, and
        # 48 of 61 finished items reached nobody
        now = int(time.time() * 1000)
        with tempfile.TemporaryDirectory() as d:
            told = os.path.join(d, "told.json")

            def run(*builds):
                m, pub = load(), Pub()
                m.flowpub, m.TOLD, left = pub, told, list(builds)
                with mock.patch.object(m, "build", side_effect=lambda since: left.pop(0)):
                    for _ in builds:
                        m._refresh()
                return [(e[1], e[3]["ref"]) for e in pub.events]

            old = {**span(1, "completed", "הושלם"), "e": now - 3_600_000}
            self.assertEqual(run([old]), [], "nothing kept yet: the baseline")
            with open(told, encoding="utf-8") as f:
                before = json.load(f)["at"]
            meanwhile = {**span(2, "completed", "הושלם"), "e": before + 5_000}
            # an item in work since long ago that was only commented on meanwhile has a new `s` (its updated_at)
            work = {**span(3, "started", "בתהליך"), "s": now - 7_200_000}
            self.assertEqual(run([old, work]), [])
            work = {**work, "s": before + 6_000}
            self.assertEqual(run([old, work, meanwhile], [old, work, meanwhile]), [("task.done", "DGO-2")],
                             "told once; the old one and the one only commented on, never")
            self.assertEqual(run([old, work, meanwhile]), [], "nor by the next run")
            with open(told, "w", encoding="utf-8") as f:
                f.write("{")
            self.assertEqual(run([old, meanwhile]), [], "a broken file is no file")
            self.assertEqual(run(None), [], "a build that failed keeps nothing")

    def test_an_item_a_partial_build_left_out_is_not_a_move(self):
        pub = Pub()
        self.m.flowpub = pub
        old = [span(1, "started", "בתהליך"), {**span(2, "completed", "הושלם"), "e": 5}]   # moved long ago
        builds = [list(old), old[:1], list(old)]                                            # full, partial, full
        with mock.patch.object(self.m, "build", side_effect=lambda since: builds.pop(0)):
            for _ in range(3):
                self.m._refresh()
        self.assertEqual(pub.events, [])

    def test_after_filters_by_the_moves_own_time(self):
        pub = Pub()
        late = {**span(3, "completed", "הושלם"), "e": 2_000}
        early = {**span(4, "completed", "הושלם"), "e": 500}
        self.m.tell_moves(set(), [late, early, {**span(5, "started", "בתהליך"), "s": 1_500}], pub, after=1_000)
        self.assertEqual([e[3]["ref"] for e in pub.events], ["DGO-3", "DGO-5"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
