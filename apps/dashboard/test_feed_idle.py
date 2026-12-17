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

    def test_the_office_that_runs_plane_keeps_its_live_ask_and_holds_the_full_read_while_nobody_looks(self):
        """DGO-3095: on the HP the full read was ~240 requests every quarter of an hour with nobody at a screen."""
        clock, calls = [100_000.0], []
        looking, overflow = [False], [False]

        class Stop(Exception):
            pass

        def sleep(s):
            clock[0] += s
            if clock[0] > stop_at[0]:
                raise Stop()

        def read(prev):
            calls.append(("full", clock[0]))
            return {"lines": [], "_live": {"high": 0}, "topics": [], "totals": {}, "events": []}

        def live(state):
            calls.append(("live", clock[0]))
            was, overflow[0] = overflow[0], False
            return [], was

        fake_time = type("T", (), {"time": staticmethod(lambda: clock[0]), "sleep": staticmethod(sleep)})
        saved = (f.time, f.plane_read, f.plane_live, f.recount, f.plane_through_door, f.watched, dict(f.PLANE))
        f.time, f.plane_read, f.plane_live = fake_time, read, live
        f.recount, f.plane_through_door, f.watched = (lambda live, topics: {}), (lambda: False), (lambda: looking[0])
        f.PLANE.update(_live=None, live=[], topics=[], totals=None)
        stop_at = [clock[0] + 2 * 3600]
        try:
            with self.assertRaises(Stop):
                f.plane_loop()
            full = [t for k, t in calls if k == "full"]
            lives = [t for k, t in calls if k == "live"]
            self.assertEqual(len(full), 1, f"two hours, nobody looking: the first full read only ({len(full)})")
            self.assertLessEqual(abs(len(lives) - 2 * 3600 // f.IDLE_LIVE_EVERY), 2,
                                 f"…and the live ask every IDLE_LIVE_EVERY all along, not every PLANE_LIVE_EVERY: the "
                                 f"group's lines, a tenth of the asks ({len(lives)} in two hours; DGO-3148)")
            calls.clear()
            overflow[0] = True                      # more changed than one page holds: the lines it missed are the group's
            stop_at[0] = clock[0] + f.FULL_RETRY + 3 * f.PLANE_LIVE_EVERY
            with self.assertRaises(Stop):
                f.plane_loop()
            self.assertIn("full", [k for k, _ in calls], "an overflowed live ask still brings the full read")
            calls.clear()
            looking[0] = True                       # somebody opens the page
            stop_at[0] = clock[0] + 2 * f.PLANE_LIVE_EVERY
            with self.assertRaises(Stop):
                f.plane_loop()
            self.assertEqual([k for k, _ in calls][:1], ["full"], "a look brings the full read at once")
        finally:
            f.time, f.plane_read, f.plane_live, f.recount, f.plane_through_door, f.watched, plane = saved
            f.PLANE.clear()
            f.PLANE.update(plane)

    def test_nobody_looking_plane_is_asked_once_in_five_minutes_and_a_look_or_an_overflow_is_served_at_once(self):
        """DGO-3148: the HP's feed asked Plane 16 times in 10 minutes with nobody at a screen (load 51)."""
        clock, calls, looking, overflow_at = [100_000.0], [], [False], [None]

        class Stop(Exception):
            pass

        def sleep(s):
            clock[0] += s
            if clock[0] > stop_at[0]:
                raise Stop()

        def read(prev):
            calls.append(("full", clock[0]))
            return {"lines": [], "_live": {"high": 0}, "topics": [], "totals": {}, "events": []}

        def live(state):
            calls.append(("live", clock[0]))
            due = overflow_at[0] is not None and clock[0] >= overflow_at[0]
            if due:
                overflow_at[0] = None
            return [], due

        def run(until):
            stop_at[0] = until
            with self.assertRaises(Stop):
                f.plane_loop()

        fake_time = type("T", (), {"time": staticmethod(lambda: clock[0]), "sleep": staticmethod(sleep)})
        saved = (f.time, f.plane_read, f.plane_live, f.recount, f.plane_through_door, f.watched, dict(f.PLANE),
                 f.IDLE_LIVE_EVERY)
        f.time, f.plane_read, f.plane_live = fake_time, read, live
        f.recount, f.plane_through_door, f.watched = (lambda live, topics: {}), (lambda: False), (lambda: looking[0])
        f.PLANE.update(_live=None, live=[], topics=[], totals=None)
        stop_at = [0.0]
        try:
            start = clock[0]
            overflow_at[0] = start + 3600           # more changed than a page holds, an hour into the quiet
            run(start + 3600 + 3 * f.IDLE_LIVE_EVERY)
            window = [t for k, t in calls if k == "live" and start + 600 <= t < start + 1200]
            self.assertLessEqual(len(window), 2, f"ten quiet minutes: {len(window)} asks, at most two")
            ask = next(t for k, t in calls if k == "live" and t >= start + 3600)
            fulls = [t for k, t in calls if k == "full" and t > start]
            self.assertTrue(fulls and fulls[0] - ask <= f.PLANE_LIVE_EVERY,
                            f"the overflowed ask at {ask - start:.0f} s brings the full read at once ({fulls})")
            calls.clear()
            looking[0] = True                       # somebody opens the page: asked at once, and every 30 s
            run(clock[0] + 10 * f.PLANE_LIVE_EVERY)
            self.assertGreaterEqual(len(calls), 9, f"while somebody looks, every PLANE_LIVE_EVERY ({len(calls)})")
            calls.clear()
            looking[0], f.IDLE_LIVE_EVERY = False, 0   # an office that chose «never» while nobody looks
            run(clock[0] + 3600)
            self.assertEqual([k for k, _ in calls if k == "live"], [], "IDLE_LIVE_EVERY 0: no live ask while quiet")
        finally:
            (f.time, f.plane_read, f.plane_live, f.recount, f.plane_through_door, f.watched, plane,
             f.IDLE_LIVE_EVERY) = saved
            f.PLANE.clear()
            f.PLANE.update(plane)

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
