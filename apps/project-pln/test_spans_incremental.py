"""test_spans_incremental.py — the timeline feed reads a project whole once, then only what changed (DGO-3095), no network.

    python3 apps/project-pln/test_spans_incremental.py

Why: every page of a project's items costs Plane about the same whatever its size, and a build that read all of DGO's
N items every time — with the control centre and the company page reading the same way — kept Plane and its
database at two thirds of a core with nobody looking (the HP, 2026-12-09). Asked here, against a fake Plane: the first
build reads every project whole; the next reads ONE page of what changed, newest first, and its spans are the same as a
whole read's; a renamed item, a new one, an item that started or finished are in it; a save that landed late is read
again (the overlap); the watermark is Plane's own clock, never this reader's; a whole read that fails halfway keeps
nothing; a busy five minutes reads down to the first older item and no further; the whole read is newest first, so
an item changed while it runs is never skipped; states are read every build (a renamed state shows at once), and a
changed item that names an unknown module brings the modules again; a read that fails is no build, keeps what was
kept and its watermark, so the change is read the next time; after FULL_EVERY the project is read whole again, and
a whole read that keeps failing falls back to what changed; and two builds are never closer than CACHE_SECONDS.
"""
import datetime
import importlib.util
import os
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
NOW = 1_795_000_000.0
NEWEST = NOW - 86400          # the newest `updated_at` in the fake Plane before any test changes one


def load(env=None):
    spec = importlib.util.spec_from_file_location("spans_incr_under_test", os.path.join(HERE, "spans.py"))
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, env or {}, clear=False):
        for k in ("PLANE_SPANS_CACHE", "PLANE_SPANS_FULL_EVERY"):
            if not env or k not in env:
                os.environ.pop(k, None)
        spec.loader.exec_module(mod)
    return mod


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()


class FakePlane:
    """Two projects: DGO (250 items) and SMALL (3); states s-start/s-done/s-todo, one module."""

    def __init__(self):
        self.calls = []
        self.fail = set()
        self.projects = [{"id": "p-dgo", "identifier": "DGO"}, {"id": "p-small", "identifier": "SMALL"}]
        self.states = {p: [{"id": "s-start", "group": "started", "name": "בתהליך"},
                           {"id": "s-done", "group": "completed", "name": "בוצע"},
                           {"id": "s-todo", "group": "unstarted", "name": "לביצוע"}] for p in ("p-dgo", "p-small")}
        self.modules = {p: [{"id": "m1", "name": "first"}] for p in ("p-dgo", "p-small")}
        self.items = {"p-dgo": {}, "p-small": {}}
        for n in range(250):                                 # a minute apart, the newest (d0) at NEWEST
            self.put("p-dgo", f"d{n}", n, "s-start" if n % 2 else "s-done", NEWEST - 60 * n)
        for n in range(3):
            self.put("p-small", f"s{n}", n, "s-start", NEWEST - 60 * n)

    def put(self, pid, iid, seq, state, at, name=None, modules=()):
        self.items[pid][iid] = {"id": iid, "sequence_id": seq, "name": name or f"item {seq}", "state": state,
                                "updated_at": iso(at), "created_at": iso(at - 3600),
                                "completed_at": iso(at) if state == "s-done" else None, "module_ids": list(modules)}

    def http(self, method, url, body=None, headers=None, tries=4):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        path = u.path.split("/workspaces/bina", 1)[1]
        self.calls.append((path, q))
        parts = path.strip("/").split("/")
        if path in self.fail or (parts[-1] == "issues" and parts[1] in self.fail):
            return None, 503
        if parts == ["projects"]:
            rows = self.projects
        elif parts[-1] == "states":
            rows = self.states[parts[1]]
        elif parts[-1] == "modules":
            rows = self.modules[parts[1]]
        else:
            rows = list(self.items[parts[1]].values())
            rows.sort(key=(lambda r: r["updated_at"]) if q.get("order_by") == "-updated_at"
                      else (lambda r: r["sequence_id"]), reverse=q.get("order_by") == "-updated_at")
        at = int(q.get("cursor") or 0)
        per = int(q.get("per_page") or 100)
        return {"results": rows[at:at + per], "next_page_results": at + per < len(rows),
                "next_cursor": str(at + per)}, 200

    def item_pages(self, pid):
        return [q for p, q in self.calls if p == f"/projects/{pid}/issues/"]


class SpansIncremental(unittest.TestCase):
    def setUp(self):
        self.m = load()
        self.plane = FakePlane()
        self.m.http = self.plane.http
        self.m.token = lambda: "k"
        self.clock = [NOW]
        p = mock.patch.object(self.m.time, "time", lambda: self.clock[0])
        p.start()
        self.addCleanup(p.stop)

    def build(self, at):
        self.clock[0] = at
        self.plane.calls.clear()
        return self.m.build(None)

    def by_label(self, spans):
        return {s["label"]: s for s in spans}

    def whole(self, at):
        """What a whole read (a fresh feed) builds from the same Plane at `at`."""
        fresh = load()
        fresh.http, fresh.token = self.plane.http, (lambda: "k")
        with mock.patch.object(fresh.time, "time", lambda: at):
            got = fresh.build(None)
        return {s["id"]: s for s in got}

    def test_first_build_reads_whole_then_one_page_of_what_changed(self):
        first = self.build(NOW)
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 4,
                         "the first build reads DGO whole — 3 pages — and one page of what changed as it read")
        self.assertTrue(all(q.get("order_by") == "-updated_at" for q in self.plane.item_pages("p-dgo")),
                        "the whole read is newest first too")
        self.assertEqual(len(first), 253)
        self.plane.put("p-dgo", "d4", 4, "s-start", NOW + 100, name="renamed")          # s-done → started, renamed
        self.plane.put("p-dgo", "d1", 1, "s-done", NOW + 110)                            # started → finished
        self.plane.put("p-dgo", "n1", 900, "s-start", NOW + 120, name="new")
        got = self.build(NOW + 300)
        pages = self.plane.item_pages("p-dgo")
        self.assertEqual(len(pages), 1, f"five minutes later: ONE page of DGO (asked {len(pages)})")
        self.assertEqual(pages[0].get("order_by"), "-updated_at")
        self.assertFalse([p for p, _ in self.plane.calls if p.endswith("/modules/")],
                         "no module was new: the modules' list is not asked")
        self.assertIn("/projects/p-dgo/states/", [p for p, _ in self.plane.calls], "the states' one page is")
        b = self.by_label(got)
        self.assertEqual((b["DGO-4"]["svc"], b["DGO-4"]["status"]), ("DGO-4 · renamed", "running"))
        self.assertEqual(b["DGO-1"]["status"], "ok")
        self.assertIn("DGO-900", b)
        self.assertEqual({s["id"]: s for s in got}, self.whole(NOW + 300), "the same spans as a whole read")

    def test_a_save_that_landed_late_is_read_again_within_the_overlap(self):
        """A save stamped a little before the newest change already read, committed after that read, sits below the
        mark. Without the overlap the read stops at the page whose last row is under the mark, and that save — the
        first row of the next page — is never read until the whole read."""
        self.build(NOW)                                     # the mark: d0's NEWEST
        for n in range(98):
            self.plane.put("p-dgo", f"x{n}", 1000 + n, "s-start", NOW + 10 + n)
        self.plane.put("p-dgo", "d7", 7, "s-start", NEWEST - 30)                       # page one's last row
        self.plane.put("p-dgo", "d6", 6, "s-start", NEWEST - 50, name="late")          # page two's first
        got = self.by_label(self.build(NOW + 300))
        self.assertEqual(got["DGO-6"]["svc"], "DGO-6 · late")
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 2)

    def test_the_readers_clock_does_not_matter_only_planes(self):
        """The second reader: a watermark from this reader's clock, two hours ahead of Plane's, skipped every change
        Plane stamped in those two hours past the first page, for six hours. The watermark is Plane's own newest
        `updated_at`."""
        self.build(NOW + 7200)                              # this reader's clock two hours ahead of Plane's
        for n in range(100):
            self.plane.put("p-dgo", f"x{n}", 1000 + n, "s-start", NOW + 30 + n)
        self.plane.put("p-dgo", "d9", 9, "s-start", NOW + 10, name="stamped by Plane's clock")   # page two
        got = self.by_label(self.build(NOW + 7200 + 300))
        self.assertEqual(got["DGO-9"]["svc"], "DGO-9 · stamped by Plane's clock")

    def test_a_whole_read_that_fails_halfway_keeps_nothing(self):
        """The second reader: a whole read cut at a failed page was returned as the project, and kept six hours."""
        real = self.plane.http

        def page_two_fails(method, url, **kw):
            if "/p-dgo/issues/" in url and "cursor=100" in url:
                return None, 502
            return real(method, url, **kw)
        self.m.http = page_two_fails
        self.assertIsNone(self.build(NOW), "a build from part of DGO is no build")
        self.assertNotIn("p-dgo", self.m._kept, "…and nothing of it is kept")
        self.m.http = real
        self.assertEqual(len(self.build(NOW + 300)), 253, "the next build reads it whole")
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 4)

    def test_a_busy_five_minutes_reads_down_to_the_first_older_item(self):
        self.build(NOW)
        for n in range(150):
            self.plane.put("p-dgo", f"d{n}", n, "s-start", NOW + 10 + n)
        self.build(NOW + 300)
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 2, "150 changed: two pages, not three")

    def test_an_unknown_state_or_module_brings_its_list_again(self):
        self.build(NOW)
        self.plane.states["p-dgo"].append({"id": "s-review", "group": "started", "name": "בבדיקה"})
        self.plane.put("p-dgo", "d8", 8, "s-review", NOW + 50)
        got = self.by_label(self.build(NOW + 300))
        asked = [p for p, _ in self.plane.calls]
        self.assertIn("/projects/p-dgo/states/", asked)
        self.assertNotIn("/projects/p-dgo/modules/", asked)
        self.assertEqual(got["DGO-8"]["meta"]["state"], "בבדיקה")
        self.plane.modules["p-dgo"].append({"id": "m2", "name": "second"})
        self.plane.put("p-dgo", "d10", 10, "s-start", NOW + 400, modules=["m2"])
        got = self.by_label(self.build(NOW + 600))
        self.assertIn("/projects/p-dgo/modules/", [p for p, _ in self.plane.calls])
        self.assertEqual(got["DGO-10"]["meta"]["module"], "second")

    def test_a_failed_read_is_no_build_and_its_change_is_read_next_time(self):
        self.build(NOW)
        self.plane.put("p-small", "s1", 1, "s-done", NOW + 60)
        self.plane.fail.add("p-small")
        self.assertIsNone(self.build(NOW + 300), "a project that could not be read: no build")
        self.plane.fail.clear()
        got = self.by_label(self.build(NOW + 600))
        self.assertEqual(got["SMALL-1"]["status"], "ok", "…and its change is read once Plane answers")

    def test_a_later_page_that_fails_is_no_build_either(self):
        self.build(NOW)
        for n in range(150):
            self.plane.put("p-dgo", f"d{n}", n, "s-start", NOW + 10 + n)
        real = self.plane.http

        def second_page_fails(method, url, **kw):
            if "cursor=100" in url and "order_by" in url:
                return None, 502
            return real(method, url, **kw)
        self.m.http = second_page_fails
        self.assertIsNone(self.build(NOW + 300), "half of what changed is not taken for all of it")
        self.m.http = real
        got = self.by_label(self.build(NOW + 600))
        self.assertEqual(sum(1 for n in range(150) if got[f"DGO-{n}"]["status"] == "running"), 150)

    def test_whole_again_after_full_every(self):
        self.build(NOW)
        self.build(NOW + self.m.FULL_EVERY + 1)
        pages = self.plane.item_pages("p-dgo")
        self.assertEqual(len(pages), 4, "whole again: every page, not one")
        self.assertTrue(3600 <= self.m.FULL_EVERY <= 24 * 3600)

    def test_a_change_made_while_the_whole_read_runs_is_never_skipped(self):
        """The second reader: in Plane's own order a page read late held items changed after page one was read, their
        stamps carried the mark past page one's own change, and a read of what changed stopped before it — six hours.
        Here, as page one of the first whole read is served: R (on page one) is changed, then Y and 99 others (on the
        later pages) — later, and more than a page of them."""
        real, done = self.plane.http, []

        def during(method, url, **kw):
            out = real(method, url, **kw)
            if "/p-dgo/issues/" in url and not done:
                done.append(1)
                self.plane.put("p-dgo", "d5", 5, "s-start", NOW + 10, name="R, changed as the read ran")
                self.plane.put("p-dgo", "d240", 240, "s-start", NOW + 100)
                for i, n in enumerate(range(140, 239)):
                    self.plane.put("p-dgo", f"d{n}", n, "s-start", NOW + 200 + i)
            return out
        self.m.http = during
        first = self.build(NOW)
        self.m.http = real
        ids = [s["id"] for s in first]
        self.assertEqual(len(ids), len(set(ids)), "no item twice, though the pages read some places twice")
        got = self.by_label(first)
        self.assertEqual(got["DGO-5"]["svc"], "DGO-5 · R, changed as the read ran", "already in the build that read")
        self.assertEqual(got["DGO-150"]["status"], "running", "an item its pages skipped is in it, as it is now")
        got = self.by_label(self.build(NOW + 300))
        self.assertEqual(got["DGO-5"]["svc"], "DGO-5 · R, changed as the read ran")
        self.assertEqual({s["id"]: s for s in self.build(NOW + 600)}, self.whole(NOW + 600), "the same as a whole read")

    def test_a_whole_read_that_keeps_failing_falls_back_to_what_changed(self):
        """The second reader: a whole read that failed every time froze the timeline at its last build, and was tried
        again on every build while Plane was the busiest. Now what changed is read, and the whole read waits WHOLE_RETRY."""
        self.build(NOW)
        self.plane.put("p-dgo", "d7", 7, "s-start", NOW + 60, name="seen while the whole read fails")
        real = self.plane.http

        def page_two_fails(method, url, **kw):
            return (None, 502) if "/p-dgo/issues/" in url and "cursor=100" in url else real(method, url, **kw)
        self.m.http = page_two_fails
        due = NOW + self.m.FULL_EVERY + 1
        got = self.by_label(self.build(due) or [])
        self.assertEqual(got["DGO-7"]["svc"], "DGO-7 · seen while the whole read fails")
        self.build(due + 300)
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 1, "the next build reads what changed, not the whole")
        self.m.http = real
        self.build(due + self.m.WHOLE_RETRY + 1)
        self.assertEqual(len(self.plane.item_pages("p-dgo")), 4, "…and the whole read comes again after WHOLE_RETRY")

    def test_a_state_renamed_or_regrouped_shows_at_the_next_build(self):
        self.build(NOW)
        st = self.plane.states["p-dgo"]                    # s-start: a rename and a regroup, as a new row (a kept
        st[0] = {**st[0], "name": "בעבודה", "group": "completed"}  # one is never the fake's own dict)
        got = self.by_label(self.build(NOW + 300))
        self.assertEqual((got["DGO-1"]["meta"]["state"], got["DGO-1"]["status"]), ("בעבודה", "ok"))

    def test_an_item_deleted_in_between_leaves_at_the_whole_read(self):
        self.build(NOW)
        del self.plane.items["p-dgo"]["d3"]
        self.assertIn("DGO-3", self.by_label(self.build(NOW + 300)), "kept until the whole read")
        self.assertNotIn("DGO-3", self.by_label(self.build(NOW + self.m.FULL_EVERY + 1)))

    def test_two_builds_are_never_closer_than_five_minutes_by_default(self):
        self.assertEqual(self.m.CACHE_SECONDS, 300.0)
        self.assertEqual(load({"PLANE_SPANS_CACHE": "30"}).CACHE_SECONDS, 30.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
