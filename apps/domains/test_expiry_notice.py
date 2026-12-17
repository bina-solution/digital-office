"""A domain about to expire reaches the board — once, and again only a day later (DGO-3313, found by its twin).

`_notify_expiry` asked its once-a-day question of a column the events table does not have (`SELECT value …`; the
table has ts, kind, message, meta). Every domain in warn/urgent/expired raised «no such column: value»: watch_pass
caught it and wrote a false «בדיקת הרישום נכשלה» (the registry check failed), and no expiry notice ever reached the
board. This runs `_notify_expiry` against the real registry (a temporary state folder), only the board's POST
stubbed.

    python3 apps/domains/test_expiry_notice.py
"""
import os
import sys
import tempfile
import unittest

os.environ["DOMAINS_STATE_DIR"] = tempfile.mkdtemp(prefix="domains-expiry-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests  # noqa: E402
import app  # noqa: E402


class ExpiryNotice(unittest.TestCase):
    def setUp(self):
        app.registry.init()
        self.sent = []
        self._post, self._now = requests.post, app.registry.now
        requests.post = lambda url, json=None, timeout=None, **k: self.sent.append(json)
        self.t = 1_800_000_000
        app.registry.now = lambda: self.t

    def tearDown(self):
        requests.post, app.registry.now = self._post, self._now

    def told(self, name):
        return [n for n in self.sent if n.get("source_id") == name]

    def test_one_notice_on_the_first_warn_and_none_again_within_a_day(self):
        d = {"name": "expiring.co.il", "days_left": app.EXPIRY_WARN_DAYS, "registrar": "Internic"}
        app._notify_expiry(d)                      # HEAD: sqlite3.OperationalError «no such column: value»
        self.assertEqual(len(self.told("expiring.co.il")), 1, "the first warn reaches the board")
        self.t += 3600
        app._notify_expiry(d)
        self.assertEqual(len(self.told("expiring.co.il")), 1, "not again within 24 hours")
        self.t += 86400
        app._notify_expiry(d)
        self.assertEqual(len(self.told("expiring.co.il")), 2, "and again after a day")

    def test_urgent_and_expired_are_errors_and_ok_is_nothing(self):
        app._notify_expiry({"name": "urgent.co.il", "days_left": 3, "registrar": None})
        app._notify_expiry({"name": "gone.co.il", "days_left": -2, "registrar": None})
        app._notify_expiry({"name": "fine.co.il", "days_left": 400, "registrar": None})
        self.assertEqual([n["level"] for n in self.told("urgent.co.il") + self.told("gone.co.il")], ["error", "error"])
        self.assertEqual(self.told("fine.co.il"), [])


if __name__ == "__main__":
    unittest.main()
