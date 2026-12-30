"""«Ready to enforce» asks the last 48 hours, and counts a person once (DGO-2619).

Measured 2026-12-29 on exampleu: observing 182.6 hours, «3 people would be refused», never ready — the three were one
person's three sign-ins of 22.12 13:48, from an address the office approved since. Runs in the app's image.
"""
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import app  # noqa: E402
from store import Store  # noqa: E402

H = 3600


class Ready(unittest.TestCase):
    def setUp(self):
        self.was, self.health = app.store, dict(app.ACCESS_HEALTH)
        app.store = self.s = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.now = time.time()
        app.ACCESS_HEALTH["ok"] = True
        self.s.put("access_mode", "observe")
        self.s.put("access_observe_since", self.now - 182 * H)
        self.s.put("gate_loaded", {"mode": "observe", "at": self.now, "since": self.now - 182 * H})

    def tearDown(self):
        app.store = self.was
        app.ACCESS_HEALTH.clear()
        app.ACCESS_HEALTH.update(self.health)

    def came_in(self, user, ago, row=True):
        ts = self.now - ago
        if row:
            self.s.add_signins([{"ts": ts, "ip": "192.0.2.7", "src": "sso", "verdict": "ok", "user": user, "how": ""}])
        self.s.put("would_people", (self.s.get("would_people") or []) + [ts])

    def read(self):
        r = app.access_readiness(self.now)
        return r["people_would_be_refused"], r["ready"]

    def test_one_person_of_a_week_ago_does_not_hold_the_office_for_good(self):
        for n in range(3):
            self.came_in("dana", 175 * H + n)
        self.assertEqual(self.read(), (0, True))

    def test_one_persons_three_sign_ins_are_one_person_and_hold_it_48_hours(self):
        for n in range(3):
            self.came_in("dana", 47 * H + n)
        self.assertEqual(self.read(), (1, False))
        self.came_in("omer", 5 * H)
        self.assertEqual(self.read(), (2, False))

    def test_a_sign_in_whose_row_is_gone_still_counts(self):
        self.came_in("", H, row=False)
        self.came_in("", 2 * H, row=False)
        self.assertEqual(self.read(), (2, False))

    def test_less_than_48_hours_of_watching_is_not_ready(self):
        self.s.put("access_observe_since", self.now - 47 * H)
        self.assertEqual(self.read(), (0, False))

    def test_a_gate_that_was_down_inside_the_48_hours_is_not_ready(self):
        beat = "2026/12/29 10:00:00 forward-auth: x"
        old, app.np.forward_auth_gate_state = app.np.forward_auth_gate_state, lambda line: {"mode": "observe", "nets": 1}
        try:
            app.on_auth_line(self.now + 600, beat)                      # the next heartbeat: the run goes on
            self.assertEqual(self.s.get("gate_loaded")["since"], self.now - 182 * H)
            self.assertTrue(app.access_readiness(self.now + 601)["ready"])
            app.on_auth_line(self.now + 600 + 2 * H, beat)              # two hours of silence: it starts anew
            r = app.access_readiness(self.now + 601 + 2 * H)
            self.assertEqual((r["people_would_be_refused"], r["gate_alive"], r["ready"]), (0, True, False))
        finally:
            app.np.forward_auth_gate_state = old

    def test_the_line_that_signs_in_is_the_row_that_names_the_person(self):
        # the whole way in: the gate would refuse the address, the person signs in from it — twice
        app.store.put("would:192.0.2.9", self.now - 60)
        ev = {"action": "login", "ip": "192.0.2.9", "user": "dana"}
        old = app.np.authentik_event
        app.np.authentik_event = lambda line: dict(ev)
        try:
            app.on_auth_line(self.now - 50, "x")
            app.on_auth_line(self.now - 40.5, "x")
        finally:
            app.np.authentik_event = old
        self.assertEqual(len(self.s.get("would_people")), 2)
        self.assertEqual(self.read(), (1, False))


if __name__ == "__main__":
    unittest.main()
