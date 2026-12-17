"""The host overview's refresher reads the containers' stats at its full rate only while somebody looks (DGO-3095 cell 5.4).

Measured 2026-12-10 00:55 on the HP, per container over 60 s from its own cgroup: with no screen open, security-hp spent
7.9 % of a core — the refresher's ~80 `docker stats` per pass, every 5 s, which kept dockerd busy too. A look at the whole
overview (snapshot_json) now marks it looked at and wakes the refresher; with nobody looking it rests 60 s.
"""
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hostinfo  # noqa: E402


def a_host():
    h = hostinfo.HostInfo(None, HERE, HERE)
    doc = {"containers": [{"name": "x"}], "net": {"rx_total": 1, "tx_total": 1}}
    h._warm, h._warm_json = (time.time(), doc), b'{"containers":[]}'
    h._warm_ready.set()
    return h


class OnlyWhileSomebodyLooks(unittest.TestCase):
    def test_nobody_has_looked_at_first(self):
        h = a_host()
        self.assertFalse(h.looked_within(120))
        self.assertFalse(h.looked.is_set())

    def test_the_whole_overview_is_a_look_and_wakes_the_refresher(self):
        h = a_host()
        woke = []
        t = threading.Thread(target=lambda: woke.append(h.looked.wait(30)))
        t.start()
        out = h.snapshot_json()
        t.join(5)
        self.assertTrue(out.startswith(b"{") and b'"age_s":' in out)
        self.assertEqual(woke, [True], "a look wakes the refresher at once")
        self.assertTrue(h.looked_within(120))

    def test_the_brief_read_is_not_a_look(self):
        # computers asks containers=0 for its brief card on a timer: that must not keep the full rate going
        h = a_host()
        h.snapshot(with_containers=False)
        self.assertFalse(h.looked_within(120))

    def test_a_look_ages_out(self):
        h = a_host()
        h.look()
        h._looked -= 121
        self.assertFalse(h.looked_within(120))

    def test_the_refresher_rests_long_while_nobody_looks(self):
        src = open(os.path.join(os.path.dirname(HERE), "app.py"), encoding="utf-8").read()
        self.assertIn("return OVERVIEW_REST_S if host.looked_within(LOOKED_S) else OVERVIEW_IDLE_REST_S", src)
        self.assertIn("host.looked.wait(overview_rest())", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
