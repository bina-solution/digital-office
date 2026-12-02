"""domain-internic: which rows of the plane count as the portal's login for the sign-in (DGO-2607).

    python3 apps/domain-internic/test_login_configured.py

Held here, with a fake credential plane (no value ever crosses it — the doors answer status and filled):
  - this app's own row, filled with its user name, is the login, and nothing else is asked;
  - its row empty, a FILLED slot for the portal's address (the browser's harvested `browser-login-<host>`) is;
  - its row HALF typed (a password and no user name, or the other way) keeps its own refusal: the bridge makes
    it Chrome's entry for the origin, so another row is not what Chrome offers (the second reader);
  - a slot that is not filled, this app's own row seen again, a kept-aside copy (`…-kept-<UTC second>`), or a
    slot of another scheme or port of the same host is not;
  - the slots door down or answering nonsense leaves the refusal as it was (no rows), never an exception;
  - the address asked is the portal's own origin.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import login  # noqa: E402
import portal  # noqa: E402

ORIGIN = portal.SCRIPTS[login.PORTAL]["origin"]
HARVESTED = "browser-login-portal-internic-co-il"


class Answer:
    def __init__(self, body):
        self.body = body

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Plane:
    """The three doors configured() reads: the catalog, one row's fields, the slots by address."""

    def __init__(self, status="unset", user=False, slots=None, slots_down=False):
        self.status, self.user, self.slots, self.slots_down = status, user, slots or [], slots_down
        self.asked = []

    def get(self, url, params=None, timeout=None):
        self.asked.append((url, params))
        if url.endswith("/api/connections"):
            return Answer({"connections": [{"id": login.CONNECTION, "status": self.status}]})
        if url.endswith(f"/api/cred/{login.CONNECTION}"):
            return Answer({"fields": [{"key": "DOMAIN_INTERNIC_USER", "clear": "x" if self.user else ""}]})
        if url.endswith("/api/slots"):
            if self.slots_down:
                raise login.requests.ConnectionError("down")
            return Answer({"slots": self.slots})
        raise AssertionError(f"an unexpected door: {url}")


class ConfiguredTests(unittest.TestCase):
    def use(self, plane):
        original = login.requests.get
        login.requests.get = plane.get
        self.addCleanup(setattr, login.requests, "get", original)
        return login.configured()

    def test_its_own_row_filled_is_the_login_and_the_slots_are_not_asked(self):
        plane = Plane(status="healthy", user=True)
        self.assertEqual(self.use(plane)["rows"], [login.CONNECTION])
        self.assertFalse(any(u.endswith("/api/slots") for u, _ in plane.asked))

    def test_its_row_empty_a_filled_slot_for_the_portal_counts(self):
        plane = Plane(slots=[{"id": login.CONNECTION, "filled": False, "origin": ORIGIN},
                             {"id": HARVESTED, "filled": True, "origin": ORIGIN}])
        got = self.use(plane)
        self.assertEqual(got["rows"], [HARVESTED])
        self.assertEqual(got["status"], "unset")
        self.assertIn((login.CONNECTIONS_URL + "/api/slots", {"origin": ORIGIN}), plane.asked)

    def test_a_slot_not_filled_its_own_row_a_kept_copy_or_another_address_is_not_the_login(self):
        host = ORIGIN.split("://", 1)[1]
        for slots in ([{"id": HARVESTED, "filled": False, "origin": ORIGIN}],
                      [{"id": login.CONNECTION, "filled": True, "origin": ORIGIN}],
                      [{"id": HARVESTED, "filled": "yes", "origin": ORIGIN}],
                      [{"id": HARVESTED + "-kept-20261126101500", "filled": True, "origin": ORIGIN}],
                      [{"id": HARVESTED + "-kept-20261126101500-2", "filled": True, "origin": ORIGIN}],
                      [{"id": "browser-login-http-portal", "filled": True, "origin": "http://" + host}],
                      [{"id": "browser-login-port", "filled": True, "origin": ORIGIN + ":8443"}],
                      [{"id": HARVESTED, "filled": True}],
                      [{"filled": True, "origin": ORIGIN}, "a slot"]):
            self.assertEqual(self.use(Plane(slots=slots))["rows"], [], slots)

    def test_a_row_half_typed_keeps_its_own_refusal(self):
        filled = [{"id": HARVESTED, "filled": True, "origin": ORIGIN}]
        for plane in (Plane(status="healthy", user=False, slots=filled),
                      Plane(status="unset", user=True, slots=filled)):
            got = self.use(plane)
            self.assertEqual(got["rows"], [])
            self.assertFalse(any(u.endswith("/api/slots") for u, _ in plane.asked))

    def test_the_slots_door_down_or_wrong_leaves_the_refusal(self):
        self.assertEqual(self.use(Plane(slots_down=True))["rows"], [])
        for body in (ValueError("not json"), {"slots": 5}, {"slots": True}, {"slots": None}, ["a list"]):
            plane = Plane()
            original = plane.get
            plane.get = (lambda b: lambda url, params=None, timeout=None: (
                Answer(b) if url.endswith("/api/slots") else original(url, params)))(body)
            self.assertEqual(self.use(plane)["rows"], [], body)


if __name__ == "__main__":
    unittest.main(verbosity=2)
