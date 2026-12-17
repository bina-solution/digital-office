"""A domains notice carries its English twin (DGO-3313): `_notify` sends `title_en`/`body_en` only when it is given
one, and the expiry notice gives it, with the Hebrew as it was.

    python3 apps/domains/test_notify_twin.py
"""
import os
import re
import sys
import tempfile
import unittest

os.environ["DOMAINS_STATE_DIR"] = tempfile.mkdtemp(prefix="domains-twin-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests  # noqa: E402
import app  # noqa: E402

HEBREW = re.compile(r"[֐-׿]")


class NoPreviousNotice:
    """The expiry notice's once-a-day lookup, answering «never told»: the dedup is not what is held here."""
    def execute(self, *_a):
        return self

    def fetchone(self):
        return None


class Twin(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self._post = requests.post
        requests.post = lambda url, json=None, timeout=None, **k: self.sent.append(json)

    def tearDown(self):
        requests.post = self._post

    def test_twin_is_sent_only_when_given(self):
        app._notify("כותרת", "גוף", "warn", "a.co.il", en=("Title", "Body"))
        app._notify("כותרת", "גוף", "warn", "a.co.il")
        self.assertEqual((self.sent[0]["title"], self.sent[0]["body"]), ("כותרת", "גוף"))
        self.assertEqual((self.sent[0]["title_en"], self.sent[0]["body_en"]), ("Title", "Body"))
        self.assertNotIn("title_en", self.sent[1])
        self.assertNotIn("body_en", self.sent[1])

    def test_the_expiry_notice_gives_its_twin(self):
        conn, event = app.registry.conn, app.registry.event
        app.registry.conn, app.registry.event = (lambda: NoPreviousNotice()), (lambda *a, **k: 0)
        try:
            app._notify_expiry({"name": "a.co.il", "days_left": 5, "registrar": "Internic"})
            app._notify_expiry({"name": "b.co.il", "days_left": app.EXPIRY_WARN_DAYS, "registrar": None})
        finally:
            app.registry.conn, app.registry.event = conn, event
        urgent, warn = self.sent
        self.assertEqual(urgent["title"], "הדומיין a.co.il פג בעוד 5 ימים")
        self.assertEqual(urgent["title_en"], "The domain a.co.il expires in 5 days")
        self.assertIn("Internic", urgent["body_en"])
        self.assertEqual(warn["title_en"], f"The domain b.co.il is about to expire ({app.EXPIRY_WARN_DAYS} days)")
        self.assertIn("Registrar: —", warn["body_en"])
        for n in (urgent, warn):
            self.assertFalse(HEBREW.search(n["title_en"] + n["body_en"]), n)


if __name__ == "__main__":
    unittest.main()
