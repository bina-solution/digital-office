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
  - an update is never kept: it needs a person's consent every time;
  - a round that meets a signed-out portal signs in ONCE and writes, for everything kept behind it (DGO-4746);
  - a sign-in the portal refused, or one it wants a person for, drops them all, each said, and is not tried again;
  - a sign-in the browser could not even begin keeps them, quietly; one that sent the form and lost the answer keeps
    them too, but never sends a second form;
  - the sign-in says in its answer whether the form was sent.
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
import login  # noqa: E402
import portal  # noqa: E402

CREATE = {"action": "create", "domain": "knesset.cloud", "type": "A", "name": "@", "value": "93.184.216.2",
          "ttl": 3600, "consented_by": "the owner: msg 3801"}
AWAY = {"ok": False, "state": "unknown_error", "error": "הדפדפן של הלשכה אינו זמין", "detail": "502"}
OUT = {"ok": False, "state": "needs_human_login", "error": "הדפדפן אינו מחובר לפורטל"}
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
        self.signins, self.signin_answers, self._sign_in = 0, [], login.sign_in

        def sign_in(endpoint=None, before_form=None):
            self.signins += 1
            res = self.signin_answers.pop(0)
            if res.get("form_sent") and before_form:
                before_form()                              # as the real one: right before the form goes
            if res.get("dies"):
                raise SystemExit("the container is replaced")
            return res
        login.sign_in = sign_in
        app._SIGN_IN_AGAIN["at"] = 0.0
        app._save_kept([])

    def tearDown(self):
        app.FLOW.publish, portal.run_write, portal.verified = self._publish, self._run_write, self._verified
        login.sign_in = self._sign_in

    def keep_two(self):
        self.answers = [dict(AWAY), dict(AWAY)]
        app.write_record(dict(CREATE))
        app.write_record({**CREATE, "name": "www"})
        self.published.clear()

    def test_a_signed_out_portal_is_signed_in_once_and_both_are_written(self):
        self.keep_two()
        self.answers = [dict(OUT), dict(WRITTEN), dict(WRITTEN)]
        self.signin_answers = [{"ok": True, "state": "ok", "signed_in": True, "form_sent": True}]
        out = app.retry_kept()
        self.assertEqual((len(out["done"]), out["kept"], self.signins), (2, 0, 1))
        self.assertEqual(self.published, ["login.ok", "record.created", "record.created"])

    def test_a_refused_sign_in_ends_them_all_and_is_not_tried_again(self):
        self.keep_two()
        self.answers = [dict(OUT)]
        self.signin_answers = [{"ok": False, "state": "login_failed", "reason": "refused", "form_sent": True}]
        out = app.retry_kept()
        self.assertEqual((out["kept"], self.signins), (0, 1))
        self.assertEqual(self.published, ["login.login_failed", "record.create_failed", "record.create_failed"])
        app.retry_kept()
        self.assertEqual(self.signins, 1)

    def test_a_captcha_ends_them_too_though_nothing_was_sent(self):
        self.keep_two()
        self.answers = [dict(OUT)]
        self.signin_answers = [{"ok": False, "state": "captcha", "form_sent": False}]
        self.assertEqual(app.retry_kept()["kept"], 0)
        self.assertEqual(self.published, ["login.captcha", "record.create_failed", "record.create_failed"])

    def test_a_sign_in_that_could_not_begin_keeps_them_and_the_next_round_signs_in(self):
        for state in ("unknown_error", "timeout", "busy", "credential_plane_unreachable"):
            app._save_kept([])
            self.keep_two()
            self.signins = 0
            self.answers = [dict(OUT)]
            self.signin_answers = [{"ok": False, "state": state, "form_sent": False}]
            out = app.retry_kept()
            self.assertEqual((out["done"], out["kept"], self.published), ([], 2, []), state)
            self.assertEqual(app.kept()[0]["tries"], 1)
            tried = len(self.calls)
            app.retry_kept()                                                         # a minute later: a pause
            self.assertEqual((len(self.calls), self.signins), (tried, 1), state)
            app._SIGN_IN_AGAIN["at"] = 0.0
            self.answers = [dict(OUT), dict(WRITTEN), dict(WRITTEN)]
            self.signin_answers = [{"ok": True, "state": "ok", "signed_in": True, "form_sent": True}]
            self.assertEqual((app.retry_kept()["kept"], self.signins), (0, 2), state)

    def test_a_form_whose_answer_was_lost_is_never_sent_again(self):
        self.keep_two()
        self.answers = [dict(OUT)]
        self.signin_answers = [{**AWAY, "form_sent": True}]
        self.assertEqual(app.retry_kept()["kept"], 2)
        app._SIGN_IN_AGAIN["at"] = 0.0
        self.answers = [dict(OUT)]
        out = app.retry_kept()                                                       # still signed out: no second form
        self.assertEqual((out["kept"], self.signins), (0, 1))
        self.assertEqual(self.published, ["record.create_failed", "record.create_failed"])

    def test_a_fault_of_our_own_in_the_middle_is_never_repeated(self):
        self.keep_two()
        self.answers = [dict(OUT)]

        def breaks(endpoint=None, before_form=None):
            self.signins += 1
            raise KeyError("url")
        login.sign_in = breaks
        self.assertEqual((app.retry_kept()["kept"], self.signins), (0, 1))
        self.assertEqual(self.published, ["login.unknown_error", "record.create_failed", "record.create_failed"])

    def test_a_container_that_dies_after_the_form_was_sent_remembers_it(self):
        self.keep_two()
        self.answers = [dict(OUT)]
        self.signin_answers = [{"form_sent": True, "dies": True}]
        with self.assertRaises(SystemExit):
            app.retry_kept()
        self.assertEqual([r.get("form_sent") for r in app.kept()], [True, True])
        self.answers = [dict(OUT)]                                                   # the new container's first round
        self.assertEqual((app.retry_kept()["kept"], self.signins), (0, 1))
        self.assertEqual(self.published, ["record.create_failed", "record.create_failed"])

    def test_a_refusal_answers_for_a_write_kept_while_the_sign_in_ran(self):
        self.keep_two()

        def refused(endpoint=None, before_form=None):
            self.signins += 1
            before_form()
            self.answers = [dict(AWAY)]
            app.write_record({**CREATE, "name": "late"})
            return {"ok": False, "state": "login_failed", "form_sent": True}
        login.sign_in = refused
        self.answers = [dict(OUT)]
        self.assertEqual((app.retry_kept()["kept"], self.signins), (0, 1))
        self.assertEqual(self.published.count("record.create_failed"), 3)

    def test_a_form_whose_answer_was_lost_but_that_signed_in_writes_them(self):
        self.keep_two()
        self.answers = [dict(OUT)]
        self.signin_answers = [{**AWAY, "form_sent": True}]
        app.retry_kept()
        app._SIGN_IN_AGAIN["at"] = 0.0
        self.answers = [dict(WRITTEN), dict(WRITTEN)]
        self.assertEqual((app.retry_kept()["kept"], self.signins), (0, 1))

    def test_a_first_write_at_a_signed_out_portal_is_answered_and_not_signed_in_for(self):
        self.answers = [dict(OUT)]
        self.assertEqual(app.write_record(dict(CREATE))["state"], "needs_human_login")
        self.assertEqual((self.signins, app.kept(), self.published), (0, [], ["record.create_failed"]))

    def test_the_sign_in_says_whether_the_form_was_sent(self):
        inner, login._sign_in = login._sign_in, None
        try:
            def dies(sent):
                def f(endpoint, before_form=None):
                    login._FORM["sent"] = sent
                    raise login.bs.SessionError("the browser is gone")
                return f
            for sent in (True, False):
                login._sign_in = dies(sent)
                res = self._sign_in()
                self.assertEqual((res["ok"], res["form_sent"], login.busy()), (False, sent, False))
            login._sign_in = lambda endpoint, before_form=None: {"ok": True, "state": "ok", "already_signed_in": True}
            self.assertEqual(self._sign_in()["form_sent"], False)                    # not left over from the last one
        finally:
            login._sign_in = inner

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
