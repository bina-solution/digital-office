"""domain-internic: a create the browser cannot do now is kept, and finished when it answers (DGO-3209).

    python3 apps/domain-internic/test_kept_writes.py

Held here, with no browser (the writer is a fake that answers as the real one does):
  - a create that finds the browser away (a SessionError of unknown_error or timeout, nothing saved) is kept with
    its body and its consent, answered «kept», and said once in the flow;
  - a round with the browser back writes it (record.created) and the list is empty;
  - a round with the browser still away keeps it, counts the try, and says nothing in the flow;
  - a round whose write is refused for any other reason (a clash) drops it, the refusal in the flow;
  - one kept past a day leaves the list as failed, said in the flow;
  - a create that MAY have been saved («unverified», saved) is never kept, nor one refused by the zone;
  - an update is never kept: it needs a person's consent every time.
"""
import os
import sys
import tempfile
import time
import unittest

os.environ["DOMAINS_STATE_DIR"] = tempfile.mkdtemp(prefix="domain-internic-kept-")
os.environ["REDIS_HOST_INTERNAL"] = "127.0.0.1"
os.environ["REDIS_PASSWORD"] = ""
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app  # noqa: E402
import portal  # noqa: E402

CREATE = {"action": "create", "domain": "knesset.cloud", "type": "A", "name": "@", "value": "93.184.216.2",
          "ttl": 3600, "consented_by": "the owner: msg 3801"}
AWAY = {"ok": False, "state": "unknown_error", "error": "הדפדפן של הלשכה אינו זמין", "detail": "502"}
WRITTEN = {"ok": True, "state": "ok", "guard": "checked",
           "record": {"name": "knesset.cloud", "type": "A", "content": "93.184.216.2", "ttl": "3600"}}


class Kept(unittest.TestCase):
    def setUp(self):
        self.published, self.calls, self.answers = [], [], []
        self._publish, self._run_write, self._verified = app.FLOW.publish, portal.run_write, portal.verified
        app.FLOW.publish = lambda t, title, data=None, link="": self.published.append(t)
        portal.verified = lambda p, a: True                # the office's own action: no marking in these cases

        def run_write(p, action, rec, endpoint=None, allow=False):
            self.calls.append((action, rec.get("domain"), allow))
            return self.answers.pop(0)
        portal.run_write = run_write
        app._save_kept([])

    def tearDown(self):
        app.FLOW.publish, portal.run_write, portal.verified = self._publish, self._run_write, self._verified

    def test_kept_then_written_when_the_browser_answers(self):
        self.answers = [dict(AWAY)]
        res = app.write_record(dict(CREATE))
        self.assertEqual((res["ok"], res["state"]), (False, "kept"))
        self.assertEqual(self.published, ["record.create_kept"])
        rows = app.kept()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["body"]["consented_by"], "the owner: msg 3801")   # its consent, kept with it
        self.answers = [dict(WRITTEN)]
        out = app.retry_kept()
        self.assertEqual((out["done"], out["kept"]), ([rows[0]["id"]], 0))
        self.assertEqual(self.calls[-1], ("create", "knesset.cloud", True))         # tried again WITH the consent
        self.assertEqual(self.published, ["record.create_kept", "record.created"])

    def test_still_away_keeps_it_quietly_and_counts_the_try(self):
        self.answers = [dict(AWAY), {**AWAY, "state": "timeout"}]
        app.write_record(dict(CREATE))
        out = app.retry_kept()
        self.assertEqual((out["done"], out["kept"]), ([], 1))
        self.assertEqual(app.kept()[0]["tries"], 1)
        self.assertEqual(self.published, ["record.create_kept"])                  # no event for a round that waited

    def test_a_refusal_on_the_retry_drops_it_and_says_so(self):
        self.answers = [dict(AWAY), {"ok": False, "state": "conflict", "error": "לרשומה אחרת אותו שם"}]
        app.write_record(dict(CREATE))
        out = app.retry_kept()
        self.assertEqual(out["kept"], 0)
        self.assertEqual(self.published, ["record.create_kept", "record.create_failed"])

    def test_one_kept_a_day_leaves_as_failed(self):
        self.answers = [dict(AWAY)]
        app.write_record(dict(CREATE))
        rows = app.kept()
        rows[0]["at"] = int(time.time()) - app.KEPT_MAX_S - 1
        app._save_kept(rows)
        out = app.retry_kept()
        self.assertEqual((out["kept"], len(self.calls)), (0, 1))                   # not tried again
        self.assertEqual(self.published, ["record.create_kept", "record.create_failed"])

    def test_never_kept_what_may_have_been_saved_or_was_refused(self):
        self.answers = [{"ok": False, "state": "unverified", "saved": True, "error": "השמירה אושרה, ואז הדפדפן נפל"},
                        {**AWAY, "saved": True},
                        {"ok": False, "state": "conflict", "error": "clash"}]
        for _ in range(3):
            self.assertNotEqual(app.write_record(dict(CREATE))["state"], "kept")
        self.assertEqual(app.kept(), [])

    def test_an_update_is_never_kept(self):
        self.answers = [dict(AWAY)]
        res = app.write_record({**CREATE, "action": "update", "from": "93.184.216.4"})
        self.assertEqual(res["state"], "unknown_error")
        self.assertEqual(app.kept(), [])
        self.assertEqual(self.published, ["record.update_failed"])

    def test_the_list_answers_without_the_consent(self):
        self.answers = [dict(AWAY)]
        app.write_record(dict(CREATE))
        listed = app.api_kept()["kept"]
        self.assertEqual(listed[0]["record"], {"domain": "knesset.cloud", "type": "A", "name": "@",
                                               "value": "93.184.216.2"})
        self.assertNotIn("consented_by", str(listed))


if __name__ == "__main__":
    unittest.main()
