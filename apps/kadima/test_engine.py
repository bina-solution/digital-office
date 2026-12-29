"""kadima's own tests: the engine is the app, so the engine is what is tested (stdlib only)."""
import io
import json
import os
import sys
import threading
import unittest
import urllib.request
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core"))

import engine  # noqa: E402
import server  # noqa: E402


class TestCapacity(unittest.TestCase):
    def test_memory_binds_when_it_is_the_scarce_one(self):
        c = engine.machine_capacity(8, 1.0, 0.5, cycle_min=16)
        self.assertEqual(c["binding"], "memory")
        self.assertGreater(c["items_per_hour"], 0)

    def test_cores_bind_when_memory_is_plenty(self):
        c = engine.machine_capacity(4, 64.0, 3.0, cycle_min=16, cpu_percent=50.0)
        self.assertEqual(c["binding"], "cores")

    def test_cpu_percent_is_preferred_over_load(self):
        # The office's own builds make the load high; counting them twice claims the office cannot
        # work while it is working. Percent says how much is actually being used.
        by_pct = engine.machine_capacity(6, 8.0, 10.4, cycle_min=16, cpu_percent=20.0)
        by_load = engine.machine_capacity(6, 8.0, 10.4, cycle_min=16)
        self.assertGreater(by_pct["parallel_items"], by_load["parallel_items"])
        self.assertEqual(by_pct["basis"], "cpu_percent")

    def test_load_eats_the_room(self):
        free = engine.machine_capacity(6, 8.0, 0.5, cycle_min=16)
        loaded = engine.machine_capacity(6, 8.0, 5.9, cycle_min=16)
        self.assertLess(loaded["parallel_items"], free["parallel_items"])

    def test_a_cycle_below_the_floor_is_not_believed(self):
        # A machine that claims 2 minutes per item is not measuring; the floor is what the office
        # measured with the gates, the second reader and the deploy (msg 3467).
        c = engine.machine_capacity(8, 32.0, 0.0, cycle_min=2)
        self.assertLessEqual(c["items_per_hour"], 60.0 / engine.CYCLE_FLOOR_MIN * c["parallel_items"] + 1e-9)

    def test_no_free_memory_still_leaves_a_trickle_not_an_infinity(self):
        c = engine.machine_capacity(8, 0.0, 0.0, cycle_min=16)
        self.assertGreater(c["items_per_hour"], 0)
        self.assertLess(c["items_per_hour"], 2.0)


class TestFleet(unittest.TestCase):
    def test_two_machines_are_more_than_one_but_not_twice(self):
        one = engine.fleet_capacity([{"name": "a", "cpu_cores": 6, "mem_free_gb": 8, "load_avg": 0.5}])
        two = engine.fleet_capacity([
            {"name": "a", "cpu_cores": 6, "mem_free_gb": 8, "load_avg": 0.5},
            {"name": "b", "cpu_cores": 6, "mem_free_gb": 8, "load_avg": 0.5},
        ])
        self.assertGreater(two["rate_per_hour"], one["rate_per_hour"])
        self.assertLess(two["rate_per_hour"], 2 * one["rate_per_hour"])

    def test_an_offline_machine_is_counted_but_not_added(self):
        f = engine.fleet_capacity([
            {"name": "a", "cpu_cores": 6, "mem_free_gb": 8, "load_avg": 0.5, "online": True},
            {"name": "b", "cpu_cores": 6, "mem_free_gb": 8, "load_avg": 0.5, "online": False},
        ])
        self.assertEqual(f["online"], 1)
        self.assertEqual(f["total"], 2)
        # one live machine: the fleet's rate is that machine's own rate
        self.assertAlmostEqual(f["rate_per_hour"], f["machines"][0]["items_per_hour"], places=2)


class TestPlanAndVerdict(unittest.TestCase):
    def test_eta_follows_from_items_over_rate(self):
        p = engine.plan(100, 36, 10.0)
        self.assertAlmostEqual(p["eta_hours"], 10.0)

    def test_the_plan_says_the_cycle_it_was_made_with(self):
        self.assertEqual(engine.plan(100, 36, 10.0, 20)["cycle_min"], 20)

    def test_machines_for_the_target_grows_as_the_rate_falls(self):
        fast = engine.plan(4000, 36, 200.0)
        slow = engine.plan(4000, 36, 20.0)
        self.assertLess(fast["machines_for_target"], slow["machines_for_target"])

    def test_no_rate_is_no_forecast_not_a_zero(self):
        p = engine.plan(100, 36, 0.0)
        self.assertIsNone(p["eta_hours"])
        self.assertEqual(engine.verdict(p, 0.0, 0.0)["level"], "unknown")

    def test_verdict_levels_move_with_the_gap(self):
        p = engine.plan(36, 36, 1.0)          # exactly on the target
        self.assertEqual(engine.verdict(p, 1.0, 1.0, 36)["level"], "ahead")
        p2 = engine.plan(360, 36, 1.0)        # ten times over
        self.assertEqual(engine.verdict(p2, 1.0, 1.02, 36)["level"], "behind")

    def test_an_item_without_an_owner_costs_more(self):
        a = engine.item_estimate({"ref": "DGO-1", "priority": "high", "assignee": "azaria"})
        b = engine.item_estimate({"ref": "DGO-2", "priority": "high", "assignee": None})
        self.assertGreater(b, a)


class TestANewOffice(unittest.TestCase):
    def test_it_opens_with_nobody_elses_figures(self):
        st = server.DEFAULT_STATE
        self.assertEqual((st["plan"]["open_items"], st["limits"]["daily"], st["units"]), (0, [], []))

    def test_no_work_written_is_no_forecast(self):
        p = engine.plan(0, 36, 10.0)
        self.assertEqual((p["target_rate_per_hour"], p["machines_for_target"]), (0, 0))
        self.assertEqual(engine.verdict(p, 10.0, 24.0)["level"], "unknown")

    def test_where_the_load_is_refused_the_memory_is_still_read(self):
        def android(path, *a, **k):
            if path == "/proc/loadavg":
                raise PermissionError(13, "Permission denied", path)
            return io.StringIO("MemTotal:  8388608 kB\nMemAvailable:  4194304 kB\n")
        server._facts_cache["data"] = None
        with mock.patch.object(server, "MACHINE_URL", ""), mock.patch("builtins.open", android):
            f = server._facts()
        self.assertEqual((f["mem_total_gb"], f["mem_free_gb"], f["asked"], f["load_avg"]), (8.0, 4.0, False, None))
        c = engine.machine_capacity(8, 4.0, None)
        self.assertEqual((c["load"], c["free_cores"], c["basis"]), (None, None, "unread"))

    def test_figures_given_to_it_before_leave_unless_it_counted_work(self):
        old = {"plan": {"open_items": 2958, "hours_allowed": 36.0}, "units": [], "limits": {"mem_gb": 3.0, "daily": [
            {"service": "deepseek-flash", "limit": 120, "used": 0}, {"service": "its own", "limit": 5, "used": 1}]}}
        for units, want in (([], (0, ["its own"])), ([{"ts": 1, "items": 1}], (2958, ["deepseek-flash", "its own"]))):
            with mock.patch("builtins.open", lambda *a, **k: io.StringIO(json.dumps({**old, "units": units}))):
                st = server._read_state()
            self.assertEqual((st["plan"]["open_items"], [d["service"] for d in st["limits"]["daily"]]), want)


class TestThePage(unittest.TestCase):
    def test_it_says_where_it_is_mounted(self):
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for path in ("/", "/index.html", "/preset/max"):
                for sent, base in (("", "/"), ("/a/kadima", "/a/kadima/"), ("/a/kadima.home", "/a/kadima.home/"), ('/a/"><x', "/")):
                    r = urllib.request.Request(f"http://127.0.0.1:{srv.server_port}{path}", headers={"X-Forwarded-Prefix": sent})
                    with urllib.request.urlopen(r, timeout=5) as got:
                        self.assertIn(f'<head><base href="{base}">', got.read().decode(), (path, sent))
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
