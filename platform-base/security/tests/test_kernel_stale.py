"""The rules in the kernel stand still, and the app says so (DGO-2619, EXU-228).

Measured on exampleu: every write of the sensor crashed from 2026-12-22 04:49Z to 2026-12-29 22:50Z, applied.json stayed
as it was, and the screen went on showing its bans as in force. Runs in the app's image.
"""
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import app  # noqa: E402
from store import Store  # noqa: E402

CRASH = "nft crashed (signal 11): this image's nft cannot read this machine's ruleset"


class KernelStale(unittest.TestCase):
    def setUp(self):
        self.was = app.store, app.SENSOR, app.notify, app._booted
        app._booted = lambda: time.time() - 30 * 86400
        d = tempfile.mkdtemp()
        app.store, app.SENSOR, self.told = Store(os.path.join(d, "t.db")), d, []
        app.notify = lambda title, body, level="info", source_id="", actions=None, en=None: self.told.append((title, body, en))

    def tearDown(self):
        app.store, app.SENSOR, app.notify, app._booted = self.was

    def wrote(self, ago, **more):
        with open(os.path.join(app.SENSOR, "applied.json"), "w") as f:
            json.dump({"at": time.time() - ago, "ok": True, "mode": "enforce", "bans": 3, "closed": True, **more}, f)
        with open(os.path.join(app.SENSOR, "facts.json"), "w") as f:
            json.dump({"at": time.time(), "health": {"nft": {"ok": ago < 600, "error": CRASH if ago >= 600 else ""}}}, f)

    def a_minute_later(self):
        k = app.store.get("kernel_stale")
        app.store.put("kernel_stale", {**k, "seen": k["seen"] - 61})

    def test_a_week_old_write_is_not_said_to_be_in_force_as_new(self):
        self.wrote(7 * 86400)
        k = app.kernel_applied()
        self.assertEqual((k["stale"], k["ok"], k["error"], k["bans"]), (True, False, CRASH, 3))
        c = app.closed_get()
        self.assertEqual((c["applied"], c["kernel"]["stale"], c["kernel"]["error"]), (True, True, CRASH))
        self.assertTrue(app.bans()["applied"]["stale"])

    def test_a_fresh_write_is(self):
        self.wrote(50)
        self.assertEqual((app.kernel_applied()["stale"], app.kernel_applied()["ok"]), (False, True))

    def test_said_once_a_day_on_the_second_look_and_once_when_it_is_back(self):
        self.wrote(7 * 86400)
        app.watch_kernel()
        app.watch_kernel()
        self.assertEqual(self.told, [], "a machine that just woke is given a minute")
        self.a_minute_later()
        app.watch_kernel()
        app.watch_kernel()
        self.assertEqual([t[0] for t in self.told], ["חומת האש לא מתעדכנת"])
        self.assertNotRegex(" ".join(self.told[0][2]), "[א-ת]", "the English twin is English")
        self.wrote(5)
        app.watch_kernel()
        app.watch_kernel()
        self.assertEqual([t[0] for t in self.told], ["חומת האש לא מתעדכנת", "חומת האש מתעדכנת שוב"])

    def test_after_a_reboot_nothing_is_said_to_be_in_force(self):
        app._booted = lambda: time.time() - 3600
        self.wrote(7 * 86400)
        c, b = app.closed_get(), app.bans()["applied"]
        self.assertEqual((c["applied"], c["kernel"]["gone"], b["bans"], b["stale"]), (False, True, 0, True))
        app.watch_kernel()
        self.a_minute_later()
        app.watch_kernel()
        self.assertIn("שום חסימה לא בתוקף", self.told[0][1])
        self.assertNotRegex(" ".join(self.told[0][2]), "[א-ת]")

    def test_a_lost_file_is_not_said_to_be_back_and_a_future_one_is_not_fresh(self):
        self.wrote(7 * 86400)
        app.watch_kernel()
        self.a_minute_later()
        app.watch_kernel()
        os.remove(os.path.join(app.SENSOR, "applied.json"))
        app.watch_kernel()
        self.assertEqual(len(self.told), 1)
        self.wrote(-7200)
        self.assertTrue(app.kernel_applied()["stale"])

    def test_the_machine_says_when_it_started(self):
        self.assertGreater(self.was[3](), 1.6e9)

    def test_a_machine_that_woke_and_one_with_no_sensor_say_nothing(self):
        app.watch_kernel()
        self.assertEqual((app.kernel_applied(), app.store.get("kernel_stale")), ({}, None))
        self.wrote(9 * 3600)
        app.watch_kernel()
        self.wrote(1)
        app.watch_kernel()
        self.assertEqual((self.told, app.store.get("kernel_stale")), ([], {}))


if __name__ == "__main__":
    unittest.main()
