"""test_feed_idle.py — the control centre reads the other offices through the links only while somebody looks (DGO-2215).

    python3 apps/dashboard/test_feed_idle.py

Measured on the HP, 2026-11-24: the MacBook's dashboard read it through the link all day with nobody at its screen —
Plane 285 times an hour, the group's history 248, the computers 222 — and asked a client's office for its computers
~225 times an hour. Asked here, with fakes and no network: a pass while nobody looks asks no door and probes no
machine, and every office keeps what it said the last time it was asked; the page's api/lan ask is the stamp of a
look; a pass with somebody looking asks as before; the group's feed through a door waits `idle_every` while nobody
looks, and reads at once when somebody does.
"""
import importlib.util
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp()
os.environ.update(DASHBOARD_STATE=os.path.join(TMP, "state.json"), DASHBOARD_HERD=os.path.join(TMP, "none.yaml"))
SPEC = importlib.util.spec_from_file_location("dashboard_feed_idle", os.path.join(HERE, "feed.py"))
f = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(f)
GSPEC = importlib.util.spec_from_file_location("dashboard_groupfeed_idle", os.path.join(HERE, "groupfeed.py"))
g = importlib.util.module_from_spec(GSPEC)
GSPEC.loader.exec_module(g)

DOOR = "http://computers.hp-laptop:9005"
CALLS = []


def get(url, timeout=8):
    CALLS.append(url)
    if url.endswith("/api/map"):
        return {"home": {"id": "macbook"}, "items": [{"office": "hp-laptop", "state": "up", "handshake_age_s": 5}]}
    if "/api/link/history" in url:
        return {"items": []}
    if url.startswith(f"{DOOR}/api/computers/computer_local-local/status"):
        return {"id": "computer_local-local", "state": "ok"}
    return {"computers": []}


class Idle(unittest.TestCase):
    def setUp(self):
        CALLS.clear()
        self.saved = (f.get, f.door, f.warm_fleet)
        f.get = get
        f.door = lambda office, alias="computers": DOOR if office == "hp-laptop" else ""
        self.probed = []
        f.warm_fleet = lambda url: self.probed.append(url)
        f.LAST_FAR.update(states={}, at=0.0)

    def tearDown(self):
        f.get, f.door, f.warm_fleet = self.saved

    def test_nobody_looking_asks_no_door_and_probes_nothing(self):
        f.collect(far=True, fleet=True)                       # somebody looked once
        asked = [c for c in CALLS if c.startswith(DOOR)]
        self.assertTrue(asked and self.probed, "a pass with somebody looking asks the door and probes")
        CALLS.clear()
        self.probed.clear()
        state = f.collect(far=False, fleet=False)
        self.assertEqual([c for c in CALLS if c.startswith(DOOR)], [], "an idle pass asked another office")
        self.assertEqual(self.probed, [], "an idle pass probed the fleet")
        row = next(r for r in state["computers"] if r["office"] == "hp-laptop")
        self.assertEqual(row["state"], "up", "…and the office keeps what it said the last time it was asked")

    def test_the_page_ask_is_the_stamp(self):
        f.SEEN["at"] = 0.0
        self.assertFalse(f.watched())
        f.SEEN["at"] = f.time.time()
        self.assertTrue(f.watched())
        self.assertFalse(f.watched(f.time.time() + f.WATCH_WINDOW + 1))

    def test_the_group_through_a_door_waits_while_nobody_looks(self):
        reads, clock, slept = [], [1000.0], []

        def gget(url, timeout=10):
            reads.append(url)
            if "/api/chats" in url:
                return {"chats": [{"id": -100, "title": "בינה פתרונות", "type": "supergroup"}]}
            return {"messages": []}

        def sleep(s):
            slept.append(s)
            clock[0] += s
            if len(slept) >= 8:
                raise StopIteration

        saved = (g.enabled, g.telegram_base, g.write, g.pick_group)
        g.enabled = lambda office: True
        g.telegram_base = lambda herd, door: "http://telegram.hp-laptop:9010"
        g.write = lambda doc: None
        g.pick_group = lambda chats, newest: (-100, "בינה פתרונות")
        looking = [False]
        try:
            with self.assertRaises(StopIteration):
                g.loop(gget, None, None, every=15, sleep=sleep, now=lambda: clock[0],
                       watching=lambda: looking[0], idle_every=600)
            self.assertEqual(sum("/api/history" in u for u in reads), 1,
                             f"eight passes of 15 s, nobody looking: the history read once ({reads})")
            reads.clear()
            slept.clear()
            looking[0] = True
            with self.assertRaises(StopIteration):
                g.loop(gget, None, None, every=15, sleep=sleep, now=lambda: clock[0],
                       watching=lambda: looking[0], idle_every=600)
            self.assertEqual(sum("/api/history" in u for u in reads), 8, "somebody looking: every pass reads")
        finally:
            g.enabled, g.telegram_base, g.write, g.pick_group = saved


if __name__ == "__main__":
    unittest.main(verbosity=2)
