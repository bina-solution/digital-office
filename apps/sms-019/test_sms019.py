"""«019sms» against a FAKE 019 and a FAKE vault — nothing here can reach 019 or send an SMS.

    python3 apps/sms-019/test_sms019.py        (standard library only; runs on the host or in the image)

What is held: the request 019's docs describe (one URL, the root key names the action, the user name in the
body, the token as a Bearer header, the phone's `id` attribute carrying our id); 019's refusals named by their
status; the delivery reports mapped and published; the four channels' answers (the service, the HTTP routes,
the CLI's exit codes); and the token never appearing in an answer, a stored row, an event or an error.
"""
import contextlib
import http.client
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import app as appmod  # noqa: E402
import area  # noqa: E402
import cli  # noqa: E402
import sms019  # noqa: E402
from store import Store  # noqa: E402

TOKEN = "tok-FAKE-0123456789abcdef"
CRED = {"SMS019_API_TOKEN": TOKEN, "SMS019_USERNAME": "office-user", "SMS019_SENDER": "DemoOffice"}


def _no_real_network(*a, **kw):
    raise AssertionError("a test tried to reach the real 019")


# Belt and braces: the default transport is replaced for the whole run, so a client built without the fake
# fails the test instead of calling 019.
sms019._urllib_transport = _no_real_network


class Fake019:
    """Answers like 019's docs say it answers; records every request it was sent."""

    def __init__(self):
        self.calls = []
        self.answers = {}          # action -> dict answer (or an Exception to raise)
        self.http = 200

    def __call__(self, url, body, headers, timeout):
        doc = json.loads(body.decode("utf-8"))
        action = next(iter(doc))
        self.calls.append({"url": url, "body": doc, "headers": dict(headers), "action": action})
        ans = self.answers.get(action)
        if isinstance(ans, Exception):
            raise ans
        if ans is None:
            ans = {"sms": {"status": 0, "message": "SMS will be sent", "shipment_id": "5550001"},
                   "balance": {"status": 0, "message": "Your balance is : 42 and international balance: 40.5 nis",
                               "balance": "42", "international_balance": "40.5"},
                   "dlr": {"status": 0, "message": "all is well!", "transactions": []}}[action]
        raw = ans if isinstance(ans, bytes) else json.dumps(ans, ensure_ascii=False).encode()
        return self.http, raw


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "sms.db"))
        self.fake = Fake019()
        self.events = []
        self.cred = dict(CRED)
        self.leases = 0

        def lease():
            self.leases += 1
            return dict(self.cred)

        self.svc = appmod.Service(self.store, lease=lease, transport=self.fake,
                                  emit=lambda t, title, data: self.events.append((t, title, data)))

    def tearDown(self):
        self.store._db.close()
        self.tmp.cleanup()

    def assertNoToken(self, obj):
        self.assertNotIn(TOKEN, json.dumps(obj, ensure_ascii=False, default=str))


class TestPhone(unittest.TestCase):
    def test_every_common_form_is_one_number(self):
        for raw in ("050-123-4567", "0501234567", "501234567", "+972 50 123 4567", "972501234567",
                    "00972501234567", "(050) 1234567"):
            self.assertEqual(sms019.normalize_phone(raw), "0501234567", raw)

    def test_not_a_mobile_is_refused(self):
        for raw in ("03-1234567", "12345", "", "abc", "+1 212 555 0100", "05012345678"):
            with self.assertRaises(ValueError, msg=raw):
                sms019.normalize_phone(raw)

    def test_mask(self):
        self.assertEqual(sms019.mask_phone("0501234567"), "050-***-4567")

    def test_sender_and_message_rules(self):
        self.assertEqual(sms019.check_source("DemoAPI"), "DemoAPI")
        for bad in ("", "Has Space", "TwelveChars1", "שולח", "+97250"):
            with self.assertRaises(ValueError, msg=bad):
                sms019.check_source(bad)
        with self.assertRaises(ValueError):
            sms019.check_message("   ")
        with self.assertRaises(ValueError):
            sms019.check_message("x" * 1006)
        self.assertEqual(len(sms019.check_message("x" * 1005)), 1005)


class TestClient(unittest.TestCase):
    def setUp(self):
        self.fake = Fake019()
        self.c = sms019.Client("office-user", TOKEN, transport=self.fake)

    def test_send_is_the_documented_request(self):
        res = self.c.send("050-123-4567", "שלום עולם", "DemoOffice", external_id="dgoabc")
        call = self.fake.calls[0]
        self.assertEqual(call["url"], "https://019sms.co.il/api")
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {TOKEN}")
        self.assertTrue(call["headers"]["Content-Type"].startswith("application/json"))
        self.assertEqual(call["body"], {"sms": {
            "user": {"username": "office-user"}, "source": "DemoOffice",
            "destinations": {"phone": [{"$": {"id": "dgoabc"}, "_": "0501234567"}]},
            "message": "שלום עולם"}})
        self.assertEqual(res["shipment_id"], "5550001")

    def test_test_mode_uses_019s_test_endpoint(self):
        self.c.send("0501234567", "x", "DemoOffice", external_id="i", test=True)
        self.assertEqual(self.fake.calls[0]["url"], "https://019sms.co.il/api/test")

    def test_balance(self):
        self.assertEqual(self.c.balance()["sms"], "42")
        self.assertEqual(self.fake.calls[0]["body"], {"balance": {"user": {"username": "office-user"}}})

    def test_refusals_are_named_and_never_carry_the_token(self):
        for status, state in ((3, "auth_failed"), (10, "auth_failed"), (4, "no_credit"), (515, "unverified_source"),
                              (429, "rate_limited"), (50, "ip_not_allowed"), (12345, "provider_error")):
            self.fake.answers["sms"] = {"status": status, "message": "refused"}
            with self.assertRaises(sms019.ProviderError) as cm:
                self.c.send("0501234567", "x", "DemoOffice", external_id="i")
            self.assertEqual((cm.exception.state, cm.exception.code), (state, status))
            self.assertNotIn(TOKEN, str(cm.exception) + repr(cm.exception.as_dict()))

    def test_not_json_and_unreachable(self):
        self.fake.answers["balance"] = b"<html>gateway</html>"
        with self.assertRaises(sms019.ProviderError) as cm:
            self.c.balance()
        self.assertEqual(cm.exception.state, "provider_error")
        self.fake.answers["balance"] = urllib.error.URLError("down")
        with self.assertRaises(sms019.ProviderError) as cm:
            self.c.balance()
        self.assertEqual(cm.exception.state, "unreachable")

    def test_repr_hides_the_token(self):
        self.assertNotIn(TOKEN, repr(self.c))

    def test_missing_credential_is_refused_before_any_call(self):
        with self.assertRaises(sms019.ProviderError) as cm:
            sms019.Client("", TOKEN, transport=self.fake)
        self.assertEqual(cm.exception.state, "credential_missing")
        self.assertEqual(self.fake.calls, [])

    def test_dlr_request_and_mapping(self):
        self.fake.answers["dlr"] = {"status": 0, "message": "all is well!", "transactions": [
            {"external_id": "a", "status": "102", "message_he": "הגיע ליעד", "en_message": "Delivered",
             "shipment_id": "1", "date": "02/05/23 10:22", "operator": "Telzar"},
            {"external_id": "b", "status": "101", "he_message": "לא הגיע ליעד", "date": "02/05/23 10:23"},
            {"external_id": "c", "status": "-1"}, {"external_id": "d", "status": "2"}]}
        since = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
        out = self.c.dlr(["a", "b", "c", "d"], since=since, until=datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc))
        body = self.fake.calls[0]["body"]["dlr"]
        self.assertEqual(body["transactions"], {"external_id": ["a", "b", "c", "d"]})
        self.assertEqual((body["from"], body["to"]), ("19/11/26 12:00", "22/11/26 12:00"))
        self.assertEqual([o["state"] for o in out], ["delivered", "undelivered", "sent_no_receipt", "pending"])
        self.assertEqual(out[0]["he"], "הגיע ליעד")
        self.assertEqual(out[1]["he"], "לא הגיע ליעד")

    def test_dlr_range_never_exceeds_a_week(self):
        until = datetime(2026, 11, 21, tzinfo=timezone.utc)
        self.c.dlr(["a"], since=datetime(2026, 10, 1, tzinfo=timezone.utc), until=until)
        b = self.fake.calls[0]["body"]["dlr"]
        frm = datetime.strptime(b["from"], "%d/%m/%y %H:%M")
        to = datetime.strptime(b["to"], "%d/%m/%y %H:%M")
        self.assertLessEqual((to - frm).days, 7)


class TestService(Base):
    def test_send_keeps_and_publishes_without_text_or_token(self):
        code, doc = self.svc.send("050-123-4567", "הזמנה 17 מוכנה", ref="EXX order 17", caller="examplex")
        self.assertEqual(code, 200)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["op"], "send")
        m = doc["data"]
        self.assertEqual((m["state"], m["phone"], m["shipment_id"], m["source"]), ("sent", "0501234567", "5550001", "DemoOffice"))
        # our id IS the external id 019 will report back on
        self.assertEqual(self.fake.calls[0]["body"]["sms"]["destinations"]["phone"][0]["$"]["id"], m["id"])
        self.assertEqual([e[0] for e in self.events], ["message.sent"])
        data = self.events[0][2]
        self.assertEqual((data["phone"], data["ref"], data["caller"]), ("050-***-4567", "EXX order 17", "examplex"))
        self.assertNotIn("הזמנה 17", json.dumps(self.events, ensure_ascii=False))
        self.assertNotIn("0501234567", json.dumps(self.events, ensure_ascii=False))
        self.assertNoToken(doc)
        self.assertNoToken(self.events)
        self.assertNoToken(self.store.history())

    def test_test_send_is_marked_and_not_counted_as_sent(self):
        code, doc = self.svc.send("0501234567", "x", test=True)
        self.assertEqual((code, doc["data"]["state"], doc["data"]["test"]), (200, "test", True))
        self.assertEqual(self.fake.calls[0]["url"], sms019.TEST_URL)
        self.assertEqual(self.events[0][0], "message.test")

    def test_bad_input_is_refused_before_anything(self):
        for phone, text in (("03-1234567", "x"), ("0501234567", ""), ("0501234567", "x" * 1006)):
            code, doc = self.svc.send(phone, text)
            self.assertEqual((code, doc["ok"], doc["state"]), (400, False, "bad_input"))
        self.assertEqual((self.fake.calls, self.events, self.store.history()), ([], [], []))

    def test_no_credential_is_a_kept_failure_and_no_call(self):
        self.cred = {"SMS019_USERNAME": "office-user"}
        code, doc = self.svc.send("0501234567", "x")
        self.assertEqual((code, doc["state"]), (409, "credential_missing"))
        self.assertIn("SMS019_API_TOKEN", doc["error"])
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.events[0][0], "message.failed")
        self.assertEqual(self.store.history()[0]["state"], "failed")

    def test_vault_down(self):
        def down():
            raise appmod.CredentialError("vault_unreachable", "the credential plane did not answer: URLError")
        self.svc._lease = down
        code, doc = self.svc.send("0501234567", "x")
        self.assertEqual((code, doc["state"]), (503, "vault_unreachable"))
        self.assertEqual(self.fake.calls, [])

    def test_unapproved_sender_never_reaches_019(self):
        self.cred["SMS019_SENDER"] = "Too Long Sender"
        code, doc = self.svc.send("0501234567", "x")
        self.assertEqual((code, doc["state"]), (409, "bad_source"))
        self.assertEqual(self.fake.calls, [])

    def test_019_refusal_is_kept_and_published(self):
        self.fake.answers["sms"] = {"status": 4, "message": "Not enough credit"}
        code, doc = self.svc.send("0501234567", "x", ref="r1")
        self.assertEqual((code, doc["state"], doc["data"]["state"], doc["data"]["provider_status"]),
                         (502, "no_credit", "failed", 4))
        self.assertEqual(self.events[-1][0], "message.failed")
        self.assertEqual(self.events[-1][2]["reason"], "no_credit")

    def test_rate_limit_and_unreachable_http_codes(self):
        self.fake.answers["sms"] = {"status": 429, "message": "Too many"}
        self.assertEqual(self.svc.send("0501234567", "x")[0], 429)
        self.fake.answers["sms"] = urllib.error.URLError("down")
        self.assertEqual(self.svc.send("0501234567", "x")[0], 503)

    def test_idempotency_key_sends_once(self):
        a = self.svc.send("0501234567", "תזכורת", idempotency_key="exx-91-order-17")[1]
        b = self.svc.send("0501234567", "תזכורת", idempotency_key="exx-91-order-17")[1]
        self.assertEqual(len(self.fake.calls), 1)
        self.assertEqual(a["data"]["id"], b["data"]["id"])
        self.assertTrue(b.get("duplicate"))

    def test_credential_view_never_shows_the_token(self):
        v = self.svc.credential_view()
        self.assertEqual((v["set"], v["username"], v["sender"], v["missing"]), (True, "office-user", "DemoOffice", []))
        self.assertNoToken(v)

    def test_check_uses_balance_caches_and_publishes_once(self):
        st = self.svc.status(force=True)
        self.assertTrue(st["check"]["ok"])
        self.assertEqual(st["check"]["balance"]["sms"], "42")
        self.svc.status()
        self.svc.status()
        self.assertEqual([c["action"] for c in self.fake.calls], ["balance"])   # cached, sent nothing
        self.assertEqual([e[0] for e in self.events], ["account.ok"])
        self.assertNoToken(st)

    def test_check_refused_token(self):
        self.fake.answers["balance"] = {"status": 10, "message": "Expired API token"}
        chk = self.svc.check(force=True)
        self.assertEqual((chk["ok"], chk["state"], chk["provider_status"]), (False, "auth_failed", 10))
        self.assertEqual(self.events[-1][0], "account.failed")

    def test_delivery_reports_update_and_publish(self):
        ids = [self.svc.send("0501234567", f"m{i}")[1]["data"]["id"] for i in range(4)]
        self.svc.send("0501234567", "t", test=True)           # a test is never asked about
        self.events.clear()
        self.fake.answers["dlr"] = {"status": 0, "transactions": [
            {"external_id": ids[0], "status": "102", "message_he": "הגיע ליעד", "operator": "Partner"},
            {"external_id": ids[1], "status": "108", "message_he": "נדחה"},
            {"external_id": ids[2], "status": "-1"},
            {"external_id": ids[3], "status": "2"},
            {"external_id": "someone-else", "status": "102"}]}
        out = self.svc.refresh_dlr()
        dlr_call = self.fake.calls[-1]["body"]["dlr"]
        self.assertEqual(sorted(dlr_call["transactions"]["external_id"]), sorted(ids))
        self.assertEqual((out["asked"], out["updated"], out["error"]), (4, 3, None))
        states = [self.store.get(i)["state"] for i in ids]
        self.assertEqual(states, ["delivered", "undelivered", "sent_no_receipt", "sent"])
        self.assertEqual(self.store.get(ids[0])["operator"], "Partner")
        self.assertEqual([e[0] for e in self.events], ["message.delivered", "message.undelivered", "message.no_receipt"])
        # asked again: only the one still waiting
        self.fake.answers["dlr"] = {"status": 0, "transactions": []}
        self.assertEqual(self.svc.refresh_dlr()["asked"], 1)

    def test_nothing_waiting_asks_019_nothing(self):
        self.assertEqual(self.svc.refresh_dlr()["asked"], 0)
        self.assertEqual(self.fake.calls, [])


class TestHttpAndCli(Base):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), appmod.make_handler(self.svc))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        cli.API = self.base

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data else {})
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.headers.get("Content-Type"), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type"), e.read()

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_routes(self):
        code, _, raw = self.req("GET", "/healthz")
        self.assertEqual(code, 200)
        code, _, raw = self.req("GET", "/ops")
        ops = json.loads(raw)
        self.assertEqual((ops["ok"], ops["data"]["interface"], ops["data"]["provider"]["id"]), (True, "sms.v1", "019"))
        code, _, raw = self.req("POST", "/api/send", {"phone": "0501234567", "text": "שלום", "ref": "r"})
        doc = json.loads(raw)
        self.assertEqual((code, doc["ok"], doc["op"]), (200, True, "send"))
        mid = doc["data"]["id"]
        code, _, raw = self.req("GET", f"/api/messages/{mid}")
        self.assertEqual(json.loads(raw)["data"]["text"], "שלום")
        code, _, raw = self.req("GET", "/api/history?phone=050-123-4567")
        self.assertEqual([m["id"] for m in json.loads(raw)["data"]], [mid])
        code, _, raw = self.req("GET", "/api/status")
        st = json.loads(raw)
        self.assertEqual((st["ok"], st["data"]["credential"]["set"]), (True, True))
        self.assertNotIn(TOKEN.encode(), raw)
        code, _, raw = self.req("POST", "/api/send", {"phone": "123", "text": "x"})
        self.assertEqual((code, json.loads(raw)["ok"]), (400, False))
        self.assertEqual(self.req("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.req("GET", "/api/messages/nope")[0], 404)
        code, _, raw = self.req("POST", "/api/dlr/refresh", {})      # a POST is JSON (the contract, 2026-11-24)
        self.assertEqual(json.loads(raw)["op"], "dlr")

    def test_screen_paths_serve_the_page(self):
        for path in ("/", "/message/dgo123", "/a/sms-019/message/dgo123"):
            code, ctype, raw = self.req("GET", path)
            self.assertEqual((code, ctype.split(";")[0]), (200, "text/html"), path)
            self.assertIn(b"019sms", raw)
        code, ctype, _ = self.req("GET", "/message/dgo123/app.js")
        self.assertEqual((code, ctype.split(";")[0]), (200, "text/javascript"))

    def test_cli_status_and_send(self):
        code, out, _ = self.run_cli("status", "--check")
        self.assertEqual(code, 0)
        self.assertIn("balance 42 SMS", out)
        self.assertNotIn(TOKEN, out)
        code, out, _ = self.run_cli("send", "0501234567", "שלום", "--ref", "r9", "--json")
        doc = json.loads(out)
        self.assertEqual((code, doc["data"]["ref"], doc["data"]["caller"]), (0, "r9", "cli"))
        code, out, _ = self.run_cli("history", "-n", "5")
        self.assertEqual(code, 0)
        self.assertIn("0501234567", out)

    def test_cli_refusals_and_usage(self):
        self.assertEqual(self.run_cli("send", "0501234567")[0], 2)                   # missing text
        self.assertEqual(self.run_cli("send", "0501234567", "x", "--bogus")[0], 2)   # unknown flag, by name
        self.assertEqual(self.run_cli("send", "031234567", "x")[0], 2)               # not a mobile
        self.assertEqual(self.run_cli("frobnicate")[0], 2)
        self.fake.answers["sms"] = {"status": 515, "message": "Unverified source"}
        code, _, err = self.run_cli("send", "0501234567", "x")
        self.assertEqual(code, 1)
        self.assertIn("unverified_source", err)
        self.fake.answers["sms"] = urllib.error.URLError("down")
        self.assertEqual(self.run_cli("send", "0501234567", "x")[0], 3)
        self.cred = {}
        code, out, _ = self.run_cli("status", "--check")
        self.assertEqual(code, 1)
        self.assertIn("NOT SET", out)

    def test_cli_app_not_running_is_3(self):
        cli.API = "http://127.0.0.1:9"
        self.assertEqual(self.run_cli("status")[0], 3)


class TestPassword(Base):
    """msg 3595: an account with a user name and a password, and no token."""
    PW = "pw-Secret-77"

    def setUp(self):
        super().setUp()
        self.cred.pop(appmod.ENV_TOKEN)
        self.cred[appmod.ENV_PASSWORD] = self.PW

    def seen(self):
        out = []

        def spy(url, body, headers, timeout):
            out.append((json.loads(body), headers))
            return self.fake(url, body, headers, timeout)
        self.svc._transport = spy
        return out

    def test_password_goes_in_the_body_and_no_bearer(self):
        out = self.seen()
        self.assertTrue(self.svc.check(force=True)["ok"])
        self.assertEqual(out[0][0]["balance"]["user"], {"username": self.cred[appmod.ENV_USER].strip(), "password": self.PW})
        self.assertNotIn("Authorization", out[0][1])

    def test_a_token_wins(self):
        self.cred[appmod.ENV_TOKEN] = TOKEN
        out = self.seen()
        self.svc.check(force=True)
        self.assertNotIn("password", out[0][0]["balance"]["user"])
        self.assertEqual(out[0][1]["Authorization"], f"Bearer {TOKEN}")

    def test_never_shown(self):
        self.svc._transport = lambda *a: (200, json.dumps({"status": 3, "message": f"bad {self.PW}"}).encode())
        code, doc = self.svc.send("0501234567", "שלום")
        for obj in (doc, self.svc.status(force=True), self.events):
            self.assertNotIn(self.PW, json.dumps(obj, ensure_ascii=False, default=str))

    def _token_refused(self, pw_ok):
        self.cred[appmod.ENV_TOKEN] = TOKEN
        seen = []

        def t(url, body, headers, timeout):
            seen.append("token" if "Authorization" in headers else "password")
            if "Authorization" in headers or not pw_ok:
                return 200, json.dumps({"status": 11, "message": "no"}).encode()
            return self.fake(url, body, headers, timeout)
        self.svc._transport = t
        return seen

    def test_a_refused_token_tries_the_password_once_and_keeps_it(self):
        seen = self._token_refused(True)
        r = self.svc.check(force=True)
        self.assertTrue(r["ok"])
        self.assertEqual((r["by"], seen), ("password", ["token", "password"]))
        self.assertEqual(self.svc.send("0501234567", "שלום")[0], 200)
        self.assertEqual(seen[-1], "password")

    def test_what_worked_outlives_a_timer_and_a_restart(self):
        seen = self._token_refused(True)
        self.svc.check(force=True)
        self.svc._check = {}                              # the cache ran out: the timer asks again
        self.assertTrue(self.svc.check()["ok"])
        self.assertEqual(seen[-1], "password")
        again = appmod.Service(self.store, lease=lambda: dict(self.cred), transport=self.svc._transport, emit=lambda *a: None)
        self.assertEqual(again.send("0501234567", "שוב")[0], 200)
        self.assertEqual(seen[-1], "password")

    def test_both_refused_says_both(self):
        seen = self._token_refused(False)
        r = self.svc.check(force=True)
        self.assertFalse(r["ok"])
        self.assertEqual((r["password"]["state"], seen), ("auth_failed", ["token", "password"]))

    def test_the_timer_never_repeats_the_password(self):
        seen = self._token_refused(False)
        self.svc.check()
        self.assertEqual(seen, ["token"])

    def test_a_sensitive_text_is_sent_and_never_kept(self):
        out = self.seen()
        code, doc = self.svc.send("0501234567", "קוד 123456", sensitive=True, idempotency_key="k1")
        self.assertEqual((code, out[-1][0]["sms"]["message"]), (200, "קוד 123456"))
        again = self.svc.send("0501234567", "קוד 123456", sensitive=True, idempotency_key="k1")
        rows = [tuple(r) for t in ("messages",) for r in self.store._db.execute(f"SELECT * FROM {t}")]
        for obj in (doc, again, rows, self.events, self.svc.status()):
            self.assertNotIn("123456", json.dumps(obj, ensure_ascii=False, default=str).replace("0501234567", "").replace("501234567", ""))

    def test_one_message_may_name_its_sender(self):
        out = self.seen()
        self.assertEqual(self.svc.send("0501234567", "שלום", source="0500000026")[0], 200)
        self.assertEqual(out[-1][0]["sms"]["source"], "0500000026")
        self.assertEqual(self.svc.send("0501234567", "שלום", source="not ok!")[0], 409)

    def test_neither_is_missing(self):
        self.cred.pop(appmod.ENV_PASSWORD)
        self.assertIn(appmod.ENV_TOKEN, self.svc.credential_view()["missing"])


def b_past():
    return (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")


class FakeAll(Fake019):
    """019 as the rest of its docs describe it: /api by the root key, /whatsapp-api by the last path part."""
    OK = {"status": 0, "message": ""}
    SAMPLES = {
        "sms": {"status": 0, "message": "SMS will be sent", "shipment_id": "5550001"},
        "bulk": {"status": 0, "message": "SMS will be sent", "shipment_id": "5550002"},
        "balance": {"status": 0, "balance": "42", "international_balance": "40.5"},
        "dlr": {"status": 0, "transactions": []},
        "cancel": {"status": 0, "message": "Campaigns successfully cancel", "count": 1},
        "dlrByDate": {"status": 0, "message": "all is well!", "transactions": [
            {"external_id": "1391438285", "source": "Test", "phone": "501234567", "status": "102",
             "message_he": "הגיע ליעד", "en_message": "Delivered", "shipment_id": "9", "date": "02/05/23 10:22",
             "operator": "Telzar"}]},
        "incoming": {"status": 0, "transactions": [
            {"source": "0521111111", "destination": "972501234567", "message": "test ", "date": "01/05/23 00:00"}]},
        "getCL": {"status": 0, "contact_lists": [{"cl_id": "21518", "phone": "551234567", "name": "name1"},
                                                 {"cl_id": "21518", "phone": "555123456", "name": "name1"},
                                                 {"cl_id": "21500", "phone": "555123456", "name": "name2"},
                                                 {"cl_id": "21501", "phone": None, "name": "empty"}]},
        "getCLbyID": {"status": 0, "contact_lists": [{"cl_id": "21518", "phone": "551234567", "name": "name1"},
                                                     {"cl_id": "21518", "phone": "555123456", "name": "name1"},
                                                     {"cl_id": "21500", "phone": "555123457", "name": "name2"}]},
        "newCL": {"status": 0, "errors": ["The phone is too long"], "identifiers": "17419"},
        "addNumCL": OK, "rmNumCL": OK, "removeCL": {"status": 0, "errors": []},
        "blacklist": {"status": 0, "transactions": [{"phone": "520000001", "date": "22/08/22 11:00"}]},
        "addNumBL": {"status": 946, "message": "number has successfully added to blacklist"},
        "rmNumBL": {"status": 944, "message": "1 phone numbers Successfully deleted , 1 Phone numbers not exist"},
        "getVerifiedPhones": {"status": 0, "verified_phones": [
            {"PHONE": " 0501234567 ", "USER_ID": "7", "ASSIGNMENT_DATE": "03/12/14 12:33", "LAST_UPDATE": "03/12/14 12:33"}]},
        "verify_phone": {"status": 0, "verify_message": "verification link will be send to 5********"},
        "get_birthday_campaigns": {"status": 0, "birthday_campaigns": {"birthday_campaign": [
            {"CAMPAIGN_ID": "77", "CAMPAIGN_NAME": "מועדון", "CREATED_ON": "", "ACTIVE_DESTINATIONS": "5"}]}},
        "edit_birthday_campaign": {"status": 0, "message": "birthday campaign successfully updated"},
        "getBlanceSubs": {"status": 0, "balances": [{"amount": "80", "sms_user_id": "1", "name": "name1"}]},
        "send_otp": {"status": 0, "code": "494036", "message": "The code is : 494036 and is valid for 5 minutes"},
        "validate_otp": {"status": 0, "message": "The code successfully validated"},
        "get-whatsapp-balance": {"data": {"success": True, "whatsappCredits": 12345}},
        "get-whatsapp-phones": {"success": True, "phones": ["972552222222"]},
        "get-phone-templates": {"success": True, "templates": [
            {"name": "שדות ", "templateId": "111_972555555555_dfgt854", "language": "1", "body": "שלום {{1}} בשעה {{2}}",
             "footer": "", "callToActionWebsiteType": "", "headers": "1", "status": 1},
            {"name": "תמונה", "templateId": "111_972555555555_oift853", "body": "x", "headers": "2", "status": 0}]},
        "send-whatsapp-message": {"success": True, "ans": {"status": "OK", "unique": "HBgM==", "reason": 1}},
        "send-whatsapp-template": {"success": True, "ans": {"status": "OK", "unique": "HBgT==", "reason": 1}},
        "send-otp-whatsapp": {"data": {"status": 0, "code": "407526", "message": "The code is: 407526"}},
    }

    def __call__(self, url, body, headers, timeout, method="POST"):
        doc = json.loads(body.decode("utf-8")) if body else None
        path = url.split("/whatsapp-api/", 1)[1] if "/whatsapp-api/" in url else ""
        action = path.split("/")[0] if path else next(iter(doc))
        self.calls.append({"url": url, "body": doc, "headers": dict(headers), "action": action, "method": method})
        ans = self.answers.get(action, self.SAMPLES.get(action))
        if isinstance(ans, Exception):
            raise ans
        return self.http, ans if isinstance(ans, bytes) else json.dumps(ans, ensure_ascii=False).encode()

    def last(self, action):
        """The body 019 got for this action, without the user it always carries."""
        call = [c for c in self.calls if c["action"] == action][-1]
        if "/whatsapp-api/" in call["url"]:
            return call["body"]
        body = dict(call["body"][action])
        assert body.pop("user") == {"username": "office-user"}
        return body

    def count(self, action):
        return sum(c["action"] == action for c in self.calls)


class AreaBase(Base):
    def setUp(self):
        super().setUp()
        self.fake = FakeAll()
        self.svc._transport = self.fake

    def post(self, path, **b):
        out = area.dispatch(self.svc, "POST", path, b)
        self.assertIsNotNone(out, path)
        self.assertNoToken(out)
        return out

    def get(self, path, **q):
        out = area.dispatch(self.svc, "GET", path, q)
        self.assertIsNotNone(out, path)
        self.assertNoToken(out)
        return out

    def ok(self, out):
        self.assertEqual((out[0], out[1]["ok"]), (200, True), out)
        return out[1]["data"]

    def refused(self, out, http, state):
        self.assertEqual((out[0], out[1]["ok"], out[1]["state"]), (http, False, state), out)
        return out[1]

    def last_event(self):
        return self.events[-1]


class TestBalance(AreaBase):
    def test_three_balances(self):
        d = self.ok(self.get("/api/balance"))
        self.assertEqual((d["sms"], d["international"], d["whatsapp"]["credits"]), ("42", "40.5", 12345))
        self.assertEqual(self.fake.calls[0]["body"], {"balance": {"user": {"username": "office-user"}}})
        wa = self.fake.calls[1]
        self.assertEqual((wa["url"], wa["method"], wa["headers"]["Authorization"]),
                         ("https://019sms.co.il/whatsapp-api/get-whatsapp-balance", "POST", f"Bearer {TOKEN}"))

    def test_whatsapp_refused_leaves_the_rest(self):
        self.fake.answers["get-whatsapp-balance"] = {"data": {"success": False}}
        d = self.ok(self.get("/api/balance"))
        self.assertEqual((d["sms"], d["whatsapp"]["credits"], d["whatsapp"]["state"]), ("42", None, "whatsapp_refused"))


class TestSending(AreaBase):
    MANY = {"phones": ["050-123-4567", "+972521111111", "0501234567"], "text": "שלום"}

    def test_preview_counts_parts_and_warns(self):
        d = self.ok(self.post("/api/sms/preview", phones="0501234567\n0520000001,0501234567;abc", text="א" * 71))
        self.assertEqual((d["count"], d["duplicates"], d["invalid"], d["parts_each"], d["parts"], d["sender"]),
                         (2, 1, ["abc"], 2, 4, "DemoOffice"))
        self.assertEqual(d["blacklist"], {"checked": True, "state": "ok", "numbers": ["0520000001"]})
        self.assertEqual(self.fake.count("sms"), 0)
        self.post("/api/sms/preview", phones="0501234567", text="x")
        self.assertEqual(self.fake.count("blacklist"), 1)              # asked once, kept a few minutes

    def test_a_blacklist_not_read_is_said(self):
        self.fake.answers["blacklist"] = {"status": 998, "message": "x"}
        d = self.ok(self.post("/api/sms/preview", phones="0520000001", text="x"))
        self.assertEqual((d["blacklist"]["checked"], d["blacklist"]["numbers"]), (False, []))

    def test_parts_by_the_gsm_standard(self):
        for text, n in (("a" * 160, 1), ("a" * 161, 2), ("א" * 70, 1), ("א" * 71, 2), ("א" * 134, 2), ("א" * 135, 3),
                        ("€" * 80, 1), ("€" * 81, 2)):
            self.assertEqual(sms019.parts(text), n, (text[:1], len(text)))

    def test_several_numbers_is_the_documented_request(self):
        d = self.ok(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="k1", unsubscribe="link"))
        rows = self.store.history()
        ids = {r["phone"]: r["id"] for r in rows}
        self.assertEqual(self.fake.last("sms"), {
            "source": "DemoOffice",
            "destinations": {"phone": [{"$": {"id": ids["0501234567"]}, "_": "0501234567"},
                                       {"$": {"id": ids["0521111111"]}, "_": "0521111111"}]},
            "message": "שלום", "add_unsubscribe": "3"})
        self.assertEqual((d["state"], d["count"], d["shipment_id"]), ("sent", 2, "5550001"))
        self.assertEqual({r["state"] for r in rows}, {"sent"})
        t, title, data = self.last_event()
        self.assertEqual((t, data["count"]), ("campaign.sent", 2))
        for secret in ("שלום", "0501234567"):
            self.assertNotIn(secret, json.dumps(self.events, ensure_ascii=False))
        self.assertNotIn("0501234567", json.dumps(self.store.sends(), ensure_ascii=False))

    def test_bulk_is_the_documented_request(self):
        msgs = [{"phone": "0501234567", "text": "אחד"}, {"phone": "0521111111", "text": "שתיים"}]
        self.ok(self.post("/api/sms/send", messages=msgs, confirm=2, idempotency_key="k", name="ערב"))
        body = self.fake.last("bulk")
        ids = {r["phone"]: r["id"] for r in self.store.history()}
        self.assertEqual(body["messages"], {"sms": [
            {"source": "DemoOffice", "destinations": {"phone": [{"$": {"id": ids["0501234567"]}, "_": "0501234567"}]},
             "message": "אחד"},
            {"source": "DemoOffice", "destinations": {"phone": [{"$": {"id": ids["0521111111"]}, "_": "0521111111"}]},
             "message": "שתיים"}]})
        self.assertTrue(body["campaign_name"].startswith("ערב dgo"))
        self.refused(self.post("/api/sms/send", messages=msgs, confirm=2, idempotency_key="k2", unsubscribe="link"), 400, "bad_input")

    def test_lists_are_read_and_sent_as_numbers(self):
        d = self.ok(self.post("/api/sms/preview", lists=["21518"], text="x"))
        self.assertEqual(d["count"], 2)                   # the row of the other list is not this one's
        self.ok(self.post("/api/sms/send", lists=["21518"], text="x", confirm=2, idempotency_key="k"))
        self.assertEqual([p["_"] for p in self.fake.last("sms")["destinations"]["phone"]], ["0551234567", "0500000027"])

    def test_confirm_is_the_exact_count(self):
        for c in (None, True, 1, 3, "2"):
            doc = self.refused(self.post("/api/sms/send", **self.MANY, confirm=c, idempotency_key="k"), 409, "confirm_needed")
            self.assertEqual(doc["data"]["count"], 2)
        one = {"phones": ["0501234567"], "text": "x", "idempotency_key": "k"}
        self.refused(self.post("/api/sms/send", **one, confirm=True), 409, "confirm_needed")
        self.assertEqual((self.fake.count("sms"), self.store.history(), self.store.sends()), (0, [], []))

    def test_the_cap_is_500(self):
        phones = [f"05{i:08d}" for i in range(501)]
        for path in ("/api/sms/preview", "/api/sms/send"):
            self.refused(self.post(path, phones=phones, text="x", confirm=501, idempotency_key="k"), 400, "too_many")
        self.refused(self.post("/api/sms/send", messages=[{"phone": p, "text": "x"} for p in phones], confirm=501,
                               idempotency_key="k"), 400, "too_many")
        self.assertEqual(self.fake.count("sms") + self.fake.count("bulk"), 0)
        self.ok(self.post("/api/sms/send", phones=phones[:500], text="x", confirm=500, idempotency_key="k"))
        self.assertEqual(len(self.fake.last("sms")["destinations"]["phone"]), 500)

    def test_bad_input(self):
        for b in ({"phones": ["031234567"], "text": "x"}, {"phones": [], "text": "x"}, {"phones": ["0501234567"], "text": ""},
                  {"phones": ["0501234567"], "text": "x" * 1006}, {"phones": ["0501234567"], "text": "x", "at": "soon"},
                  {"messages": [{"phone": "0501234567"}]}, {"messages": ["x"]}, {"phones": {"a": 1}, "text": "x"},
                  {"phones": ["0501234567"], "text": "x", "unsubscribe": "maybe"}, {"lists": ["abc"], "text": "x"},
                  {"phones": ["0501234567"], "text": "x", "test": "yes"}):
            self.refused(self.post("/api/sms/send", **b, confirm=1, idempotency_key="k"), 400, "bad_input")
        self.refused(self.post("/api/sms/send", phones=["0501234567"], text="x", confirm=1), 400, "bad_input")   # no key
        self.refused(self.post("/api/sms/send", phones=["0501234567"], text="x", at=b_past(), confirm=1,
                               idempotency_key="k"), 400, "in_the_past")
        self.assertEqual(self.fake.count("sms"), 0)

    def test_test_mode(self):
        d = self.ok(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="k", test=True))
        self.assertEqual((d["state"], self.fake.calls[-1]["url"], self.last_event()[0]), ("test", sms019.TEST_URL, "campaign.test"))
        self.assertEqual({r["state"] for r in self.store.history()}, {"test"})

    def test_a_key_sends_once(self):
        self.ok(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="k"))
        again = self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="k")
        self.ok(again)
        self.assertTrue(again[1]["duplicate"])
        self.refused(self.post("/api/sms/send", **{**self.MANY, "text": "אחר"}, confirm=2, idempotency_key="k"), 409, "key_reused")
        self.assertEqual(self.fake.count("sms"), 1)

    def test_a_key_sends_once_in_parallel(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="k")))
              for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual((len(out), self.fake.count("sms")), (8, 1))

    def test_single_send_key_in_parallel(self):
        out = []
        ts = [threading.Thread(target=lambda: out.append(self.svc.send("0501234567", "x", idempotency_key="k"))) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual((len(out), {o[0] for o in out}, self.fake.count("sms")), (8, {200}, 1))

    def test_refused_and_unreachable(self):
        self.fake.answers["sms"] = {"status": 4, "message": f"no credit {TOKEN}"}
        self.refused(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="a"), 502, "no_credit")
        self.assertEqual((self.store.sends()[0]["state"], self.last_event()[0]), ("failed", "campaign.failed"))
        self.refused(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="a"), 409, "failed")
        self.fake.answers["sms"] = urllib.error.URLError("down")
        self.refused(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="b"), 503, "unreachable")
        self.refused(self.post("/api/sms/send", **self.MANY, confirm=2, idempotency_key="b"), 409, "unknown")
        self.assertEqual(self.fake.count("sms"), 2)        # what may have been sent is never sent again by its key
        self.assertNoToken([self.store.sends(), self.store.history(), self.events])
        self.assertEqual(self.svc.refresh_dlr()["asked"], 2)           # …and its receipts say what happened

    def test_no_credential(self):
        self.cred = {"SMS019_USERNAME": "office-user"}
        self.refused(self.post("/api/sms/preview", phones=["0501234567"], text="x"), 409, "credential_missing")
        self.refused(self.get("/api/lists"), 409, "credential_missing")
        self.assertEqual(self.fake.calls, [])

    def at(self, days):
        return (datetime.now(area.ISRAEL) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")

    def test_scheduled_and_cancelled(self):
        at = self.at(2)
        d = self.ok(self.post("/api/sms/send", **self.MANY, at=at, name="ערב", confirm=2, idempotency_key="k"))
        body = self.fake.last("sms")
        self.assertEqual(body["timing"], datetime.strptime(at, "%Y-%m-%dT%H:%M").strftime("%d/%m/%y %H:%M"))
        self.assertLessEqual(len(body["campaign_name"]), 50)
        self.assertIn(d["id"], body["campaign_name"])
        self.assertEqual((d["state"], self.last_event()[0]), ("scheduled", "campaign.scheduled"))
        self.assertEqual(self.svc.refresh_dlr()["asked"], 0)           # not due yet
        self.refused(self.post("/api/campaigns/cancel", id=d["id"]), 409, "confirm_needed")
        self.assertEqual(self.fake.count("cancel"), 0)
        self.ok(self.post("/api/campaigns/cancel", id=d["id"], confirm=True, test=True))
        self.assertEqual(self.fake.calls[-1]["url"], sms019.TEST_URL)
        self.assertEqual(self.store.get_send(d["id"])["state"], "scheduled")       # a test cancels nothing
        self.ok(self.post("/api/campaigns/cancel", id=d["id"], confirm=True, reason="טעות 0501234567"))
        self.assertEqual(self.fake.last("cancel"), {"campaign_name": body["campaign_name"]})
        self.assertEqual({r["state"] for r in self.store.history()}, {"cancelled"})
        self.assertEqual((self.last_event()[0], self.last_event()[2]["reason"]), ("campaign.cancelled", "טעות ***"))
        self.refused(self.post("/api/campaigns/cancel", id=d["id"], confirm=True), 409, "not_scheduled")
        self.refused(self.post("/api/campaigns/cancel", id="nope", confirm=True), 404, "not_found")

    def test_cancel_by_number_and_019s_refusals(self):
        self.ok(self.post("/api/campaigns/cancel", campaign_id="1324", confirm=True))
        self.assertEqual(self.fake.last("cancel"), {"campaign_id": "1324"})
        d = self.ok(self.post("/api/sms/send", **self.MANY, at=self.at(1), confirm=2, idempotency_key="k"))
        self.fake.answers["cancel"] = {"status": 0, "message": "", "count": 0}
        self.refused(self.post("/api/campaigns/cancel", id=d["id"], confirm=True), 502, "not_cancelled")
        self.fake.answers["cancel"] = {"status": 966, "message": "Campaign already sent"}
        self.refused(self.post("/api/campaigns/cancel", id=d["id"], confirm=True), 502, "already_sent")
        self.assertEqual(self.store.get_send(d["id"])["state"], "sent")

    def test_a_scheduled_one_is_asked_about_once_due(self):
        d = self.ok(self.post("/api/sms/send", **self.MANY, at=self.at(1), confirm=2, idempotency_key="k"))
        past = datetime.now(timezone.utc) - timedelta(hours=1)
        self.store.update_batch(d["id"], send_at=past.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(self.svc.refresh_dlr()["asked"], 2)

    def test_dlr_asks_1000_at_a_time(self):
        for k in range(3):
            self.ok(self.post("/api/sms/send", phones=[f"05{k}{i:07d}" for i in range(500)], text="x", confirm=500,
                              idempotency_key=f"k{k}"))
        self.assertEqual(self.svc.refresh_dlr()["asked"], 1500)
        self.assertEqual([len(c["body"]["dlr"]["transactions"]["external_id"]) for c in self.fake.calls if c["action"] == "dlr"],
                         [1000, 500])

    def test_a_send_the_process_died_in(self):
        self.store.reserve(key="k", digest="d", kind="sms", count=1)
        self.assertEqual(self.store.recover(), 1)
        self.assertEqual(self.store.send_by_key("k")["state"], "unknown")


class TestReports(AreaBase):
    def test_dlr_by_date(self):
        d = self.ok(self.get("/api/reports/dlr", **{"from": "2022-09-04", "to": "2022-09-04"}))
        self.assertEqual(self.fake.last("dlrByDate"), {"transactions": {"external_id": "null"}, "from": "04/09/22 00:00",
                                                       "to": "04/09/22 23:59"})
        self.assertEqual((d[0]["state"], d[0]["he"], d[0]["operator"]), ("delivered", "הגיע ליעד", "Telzar"))

    def test_incoming(self):
        day = (datetime.now(area.ISRAEL) - timedelta(days=3)).strftime("%Y-%m-%d")
        d = self.ok(self.get("/api/reports/incoming", **{"from": day, "to": day}))
        want = datetime.strptime(day, "%Y-%m-%d").strftime("%d/%m/%y")
        self.assertEqual(self.fake.last("incoming"), {"from": want + " 00:00", "to": want + " 23:59"})
        self.assertEqual(d[0]["message"], "test ")

    def test_ranges(self):
        for path, q in (("dlr", {"from": "2026-01-01", "to": "2026-01-09"}), ("dlr", {"from": "x"}),
                        ("dlr", {"from": "2026-01-02", "to": "2026-01-01"}), ("incoming", {"from": "2020-01-01", "to": "2020-01-02"})):
            self.refused(self.get("/api/reports/" + path, **q), 400, "bad_input")
        self.ok(self.get("/api/reports/dlr"))
        self.ok(self.get("/api/reports/incoming"))
        self.ok(self.get("/api/reports/dlr", **{"from": "2026-01-01", "to": "2026-01-07"}))


class TestLists(AreaBase):
    def test_list_and_one(self):
        self.assertEqual(self.ok(self.get("/api/lists")), [{"id": "21518", "name": "name1", "count": 2},
                                                           {"id": "21500", "name": "name2", "count": 1},
                                                           {"id": "21501", "name": "empty", "count": 0}])
        self.assertEqual(self.fake.last("getCL"), {})
        d = self.ok(self.get("/api/lists/21518"))
        self.assertEqual([m["phone"] for m in d["members"]], ["551234567", "555123456"])
        self.assertEqual(self.fake.last("getCLbyID"), {"cl": {"id": "21518"}})
        self.assertIsNone(area.dispatch(self.svc, "GET", "/api/lists/abc", {}))

    def test_create(self):
        d = self.ok(self.post("/api/lists", name="name1", contacts=[{"phone": "0551234567", "df1": "Israel", "df3": "Haifa"},
                                                                    "050-0000027", "0500000027"]))
        self.assertEqual(self.fake.last("newCL"), {"cl": [{"name": "name1", "destinations": {"destination": [
            {"phone": "0551234567", "df1": "Israel", "df3": "Haifa"}, {"phone": "0500000027"}]}}]})
        self.assertEqual((d["id"], d["count"], d["errors"]), ("17419", 2, ["The phone is too long"]))
        self.assertEqual(self.last_event()[0], "list.created")
        for b in ({"name": "", "contacts": ["0551234567"]}, {"name": "x", "contacts": []}, {"name": "x", "contacts": ["03"]},
                  {"name": "x"}):
            self.refused(self.post("/api/lists", **b), 400, "bad_input")
        self.refused(self.post("/api/lists", name="x", contacts=[f"05{i:08d}" for i in range(501)]), 400, "too_many")

    def test_add_and_remove(self):
        self.ok(self.post("/api/lists/21518/add", contacts=["0551234567"]))
        self.assertEqual(self.fake.last("addNumCL"), {"cl": [{"id": "21518", "destinations": {"destination": [{"phone": "0551234567"}]}}]})
        self.refused(self.post("/api/lists/21518/remove", phones=["0551234567"]), 409, "confirm_needed")
        self.assertEqual(self.fake.count("rmNumCL"), 0)
        self.ok(self.post("/api/lists/21518/remove", phones=["0551234567"], confirm=True))
        self.assertEqual(self.fake.last("rmNumCL"), {"cl": [{"id": "21518", "destinations": {"phone": ["0551234567"]}}]})

    def test_delete(self):
        for c in (None, 1, "true"):
            self.refused(self.post("/api/lists/21518/delete", confirm=c), 409, "confirm_needed")
        self.assertEqual(self.fake.count("removeCL"), 0)
        self.ok(self.post("/api/lists/21518/delete", confirm=True, test=True))
        self.assertEqual((self.fake.calls[-1]["url"], self.events), (sms019.TEST_URL, []))
        self.ok(self.post("/api/lists/21518/delete", confirm=True))
        self.assertEqual(self.fake.last("removeCL"), {"cl": {"id": ["21518"]}})
        self.assertEqual(self.last_event()[:1], ("list.deleted",))


class TestBlacklist(AreaBase):
    def test_view(self):
        self.assertEqual(self.ok(self.get("/api/blacklist", **{"from": "2022-06-02", "to": "2022-12-15"}))[0]["phone"], "520000001")
        self.assertEqual(self.fake.last("blacklist"), {"from": "02/06/22 00:00", "to": "15/12/22 23:59"})

    def test_add(self):
        self.refused(self.post("/api/blacklist/add", phones=["0501234567"]), 409, "confirm_needed")
        self.ok(self.post("/api/blacklist/add", phones=["501234567", "0521111111"], confirm=True))      # 946 is its success
        self.assertEqual(self.fake.last("addNumBL"), {"phones": {"phone": ["0501234567", "0521111111"]}})
        self.assertEqual(self.last_event()[2]["phones"], ["050-***-4567", "052-***-1111"])

    def test_remove(self):
        self.refused(self.post("/api/blacklist/remove", phones=["0501234567"], confirm=True), 400, "bad_input")     # no reason
        self.refused(self.post("/api/blacklist/remove", phones=["0501234567"], reason="x"), 409, "confirm_needed")
        self.assertEqual(self.fake.count("rmNumBL"), 0)
        d = self.ok(self.post("/api/blacklist/remove", phones=["0501234567"], reason="Text here", confirm=True))
        self.assertEqual(self.fake.last("rmNumBL"), {"phones": {"phone": ["0501234567"]}, "reason": "Text here"})
        self.assertTrue(d["partial"])
        self.fake.answers["rmNumBL"] = {"status": 933, "message": "Phone or reason not valid"}
        self.refused(self.post("/api/blacklist/remove", phones=["0501234567"], reason="x", confirm=True), 502, "bad_request")


class TestSettings(AreaBase):
    def test_senders(self):
        self.assertEqual(self.ok(self.get("/api/senders"))[0]["phone"], "0501234567")
        self.assertEqual(self.fake.last("getVerifiedPhones"), {})
        self.get("/api/senders", subs="1")
        self.assertEqual(self.fake.last("getVerifiedPhones"), {"is_subs": "1"})
        self.refused(self.post("/api/senders/verify", phones=["0501234567"]), 409, "confirm_needed")
        d = self.ok(self.post("/api/senders/verify", phones=["0501234567", "03-1234567"], confirm=True))
        self.assertEqual(self.fake.last("verify_phone"), {"phone": ["0501234567", "031234567"]})
        self.assertIn("verification link", d["message"])
        self.refused(self.post("/api/senders/verify", phones=["123"], confirm=True), 400, "bad_input")

    def test_birthdays(self):
        self.assertEqual(self.ok(self.get("/api/birthday")), [{"id": "77", "name": "מועדון", "created": "", "active": "5"}])
        self.assertEqual(self.fake.last("get_birthday_campaigns"), {})
        self.refused(self.post("/api/birthday/edit", id="77", message="מזל טוב"), 409, "confirm_needed")
        self.ok(self.post("/api/birthday/edit", id="77", message="מזל טוב", confirm=True))
        self.assertEqual(self.fake.last("edit_birthday_campaign"), {"campaign_id": "77", "message": "מזל טוב"})
        self.assertNotIn("מזל טוב", json.dumps(self.events, ensure_ascii=False))

    def test_subaccounts_are_read_only(self):
        self.assertEqual(self.ok(self.get("/api/subaccounts")), [{"name": "name1", "user_id": "1", "amount": "80"}])
        self.assertEqual(self.fake.last("getBlanceSubs"), {})

    def test_email_is_not_set_up(self):
        self.assertEqual(self.ok(self.get("/api/email"))["state"], "not_set_up")
        for p in ("send", "lists"):
            doc = self.refused(self.post("/api/email/" + p), 409, "not_set_up")
            self.assertTrue(doc["data"]["missing"])
        self.assertEqual(self.fake.calls, [])

    def test_what_is_not_built(self):
        src = "".join((HERE / f).read_text(encoding="utf-8") for f in ("sms019.py", "area.py", "app.py"))
        for word in ("updateAmountSub", "addSub\"", "getApiToken", "Sendmsg/token", "create-token"):
            self.assertNotIn(word, src)


class TestWhatsApp(AreaBase):
    T = "111_972555555555_dfgt854"

    def test_set_up(self):
        d = self.ok(self.get("/api/whatsapp"))
        self.assertEqual((d["state"], d["credits"], d["phones"]), ("ok", 12345, ["972552222222"]))
        self.assertEqual((self.fake.calls[-1]["method"], self.fake.calls[-1]["body"]), ("GET", None))

    def test_not_set_up_says_what_is_missing(self):
        self.fake.answers["get-whatsapp-phones"] = {"success": True, "phones": []}
        self.assertEqual(self.ok(self.get("/api/whatsapp"))["state"], "not_set_up")
        self.fake.http = 401
        d = self.ok(self.get("/api/whatsapp"))
        self.assertEqual((d["state"], bool(d["missing"])), ("not_set_up", True))
        self.cred.pop("SMS019_API_TOKEN")
        self.cred["SMS019_PASSWORD"] = "pw-Secret-77"
        n = len(self.fake.calls)
        d = self.ok(self.get("/api/whatsapp"))
        self.assertEqual((d["state"], d["missing"], len(self.fake.calls)), ("not_set_up", ["SMS019_API_TOKEN"], n))

    def test_templates(self):
        d = self.ok(self.get("/api/whatsapp/templates", phone="972555555555"))
        self.assertEqual(self.fake.calls[-1]["url"], "https://019sms.co.il/whatsapp-api/get-phone-templates/972555555555")
        self.assertEqual([(t["state"], t["variables"], t["media"]) for t in d], [("approved", 2, ""), ("pending", 0, "image")])
        self.refused(self.get("/api/whatsapp/templates", phone="../x"), 400, "bad_input")

    def test_text(self):
        b = {"source": "972555555555", "phone": "0550000000", "text": "freestyle message", "idempotency_key": "w"}
        self.refused(self.post("/api/whatsapp/text", **b), 409, "confirm_needed")
        self.refused(self.post("/api/whatsapp/text", **b, confirm=1, test=True), 400, "no_test_mode")
        d = self.ok(self.post("/api/whatsapp/text", **b, confirm=1))
        self.assertEqual(self.fake.last("send-whatsapp-message"),
                         {"source": 972555555555, "destination": 972550000000, "message": "freestyle message"})
        self.assertEqual((d["state"], d["target"], d["shipment_id"]), ("sent", "055-***-0000", "HBgM=="))
        self.assertTrue(self.post("/api/whatsapp/text", **b, confirm=1)[1]["duplicate"])
        self.assertEqual(self.fake.count("send-whatsapp-message"), 1)
        self.assertNotIn("freestyle", json.dumps([self.events, self.store.sends()]))

    def test_text_outside_the_24_hours(self):
        self.fake.answers["send-whatsapp-message"] = {"success": True, "ans": {"status": "FAIL", "reason": 7}}
        self.refused(self.post("/api/whatsapp/text", source="972555555555", phone="0550000000", text="x", confirm=1,
                               idempotency_key="w"), 502, "needs_template")
        self.assertEqual(self.last_event()[0], "whatsapp.failed")

    def test_template(self):
        b = {"source": "972555555555", "phone": "0550000000", "template_id": self.T, "confirm": 1}
        self.ok(self.post("/api/whatsapp/template", **b, variables=["dana", "marom"], idempotency_key="a",
                          extra={"couponCode": "123456", "couponExpiration": "13/05/2025 12:02"}))
        self.assertEqual(self.fake.last("send-whatsapp-template"), {
            "source": 972555555555, "destination": 972550000000, "templateId": self.T,
            "dynamicFieldsObject": {"1": "dana", "2": "marom"}, "couponCode": "123456",
            "couponExpiration": "13/05/2025 12:02"})
        for v in (["dana"], ["a\nb", "c"], ["a    b", "c"], ["", "c"], [1, 2], "x"):
            self.refused(self.post("/api/whatsapp/template", **b, variables=v, idempotency_key="b"), 400, "bad_input")
        self.refused(self.post("/api/whatsapp/template", **b, variables=["a" * 600, "b" * 600], idempotency_key="b"), 400, "bad_input")
        self.refused(self.post("/api/whatsapp/template", **{**b, "template_id": "111_972555555555_oift853"}, idempotency_key="b"),
                     409, "not_approved")
        self.refused(self.post("/api/whatsapp/template", **{**b, "template_id": "a/../b"}, idempotency_key="b"), 400, "bad_input")
        self.assertEqual((self.fake.count("send-whatsapp-template"), len(self.store.sends())), (1, 1))

    def test_a_template_with_a_picture_needs_its_link(self):
        t = {"templateId": self.T, "body": "x", "headers": "2", "status": "1"}
        self.fake.answers["get-phone-templates"] = {"success": True, "templates": [t]}
        b = {"source": "972555555555", "phone": "0550000000", "template_id": self.T, "confirm": 1, "idempotency_key": "a"}
        self.refused(self.post("/api/whatsapp/template", **b), 400, "bad_input")
        self.ok(self.post("/api/whatsapp/template", **b, extra={"headerLink": "https://docs.019sms.co.il/x.png"}))
        self.assertNotIn("dynamicFieldsObject", self.fake.last("send-whatsapp-template"))


class TestOtp(AreaBase):
    B = {"phone": "0501234567", "confirm": 1}

    def test_sms(self):
        self.ok(self.post("/api/otp/send", **self.B, idempotency_key="a", app_id="1000", max_tries=4, text="the code is [code]"))
        self.assertEqual(self.fake.last("send_otp"), {"phone": "0501234567", "app_id": "1000", "source": "DemoOffice",
                                                      "max_tries": "4", "text": "the code is [code]"})
        self.ok(self.post("/api/otp/send", **self.B, idempotency_key="t", test=True))
        self.assertEqual(self.fake.calls[-1]["url"], sms019.TEST_URL)

    def test_whatsapp(self):
        self.ok(self.post("/api/otp/send", **self.B, idempotency_key="a", channel="whatsapp", app_id=1000, max_tries=3, language=1))
        self.assertEqual(self.fake.last("send-otp-whatsapp"), {"phone": "972501234567", "app_id": "1000", "max_tries": "3", "language": "1"})
        self.refused(self.post("/api/otp/send", **self.B, idempotency_key="b", channel="whatsapp", test=True), 400, "no_test_mode")

    def test_the_code_goes_nowhere(self):
        out = [self.post("/api/otp/send", **self.B, idempotency_key="a"),
               self.post("/api/otp/send", **self.B, idempotency_key="b", channel="whatsapp")]
        for code in ("494036", "407526"):
            self.assertNotIn(code, json.dumps([out, self.events, self.store.sends(), self.store.history()], ensure_ascii=False))

    def test_limits(self):
        for b in ({"app_id": 1001}, {"max_tries": 2}, {"valid_time": 16}, {"text": "no code"}, {"channel": "fax"}, {"app_id": "x"}):
            self.refused(self.post("/api/otp/send", **self.B, idempotency_key="a", **b), 400, "bad_input")
        self.refused(self.post("/api/otp/send", phone="0501234567", idempotency_key="a"), 409, "confirm_needed")
        self.refused(self.post("/api/otp/send", **self.B), 400, "bad_input")
        self.assertEqual(self.fake.calls, [])

    def test_validate(self):
        self.assertTrue(self.ok(self.post("/api/otp/validate", phone="0501234567", code="653123", app_id="1000"))["valid"])
        self.assertEqual(self.fake.last("validate_otp"), {"phone": "0501234567", "app_id": "1000", "code": "653123"})
        self.post("/api/otp/validate", phone="0501234567", code="653123", channel="whatsapp")
        self.assertEqual(self.fake.last("validate_otp")["service_type"], "whatsapp")
        self.fake.answers["validate_otp"] = {"status": 12, "message": "Unverified code"}
        self.assertFalse(self.ok(self.post("/api/otp/validate", phone="0501234567", code="653123"))["valid"])
        self.refused(self.post("/api/otp/validate", phone="0501234567", code="65"), 400, "bad_input")
        self.assertNotIn("653123", json.dumps(self.events))


class TestDoors(AreaBase):
    """Who may make this app act: same-origin JSON only."""

    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), appmod.make_handler(self.svc))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]
        cli.API = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def raw(self, path, body=b"{}", method="POST", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        out = r.status, json.loads(r.read() or b"{}") if method == "POST" else r.read()
        c.close()
        return out

    BODY = json.dumps({"phone": "0501234567", "text": "x"}).encode()

    def test_every_post_refuses_what_is_not_json(self):
        paths = ["/api/send", "/api/dlr/refresh"] + [p.replace(r"(\d{1,20})", "1").replace("(?:send|lists|lists/add)", "send")
                                                     for m, p, _, _ in area.ROUTES if m == "POST"]
        for p in paths:
            for ct in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""):
                code, doc = self.raw(p, self.BODY, Content_Type=ct)
                self.assertEqual((code, doc.get("state")), (403, "foreign_request"), (p, ct))
        self.assertEqual((self.fake.calls, self.store.history(), self.store.sends()), ([], [], []))

    def test_every_post_refuses_another_site(self):
        J = "application/json"
        for p in ["/api/send"] + [p for m, p, _, _ in area.ROUTES if m == "POST" and "(" not in p]:
            for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": ""},
                      {"Origin": "http://evil.example:8019"}, {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "same-site"},
                      {"Origin": "https://sms.evil.example", "X_Forwarded_Host": "console.example.com"}):
                code, doc = self.raw(p, self.BODY, Content_Type=J, **h)
                self.assertEqual((code, doc.get("state")), (403, "foreign_request"), (p, h))
        self.assertEqual(self.fake.calls, [])

    def test_the_office_and_the_screen_may(self):
        J = "application/json"
        self.assertEqual(self.raw("/api/send", self.BODY, Content_Type=J)[0], 200)                       # examplex: no Origin
        self.assertEqual(self.raw("/api/send", self.BODY, Content_Type=J + "; charset=utf-8",
                                  Origin=f"http://127.0.0.1:{self.port}")[0], 200)                       # the app's own host
        # the console's proxy: Host is the app's, the browser's address is traefik's X-Forwarded-Host
        self.assertEqual(self.raw("/api/send", self.BODY, Content_Type=J, Origin="https://console.example.com",
                                  Sec_Fetch_Site="same-origin", X_Forwarded_Host="console.example.com")[0], 200)

    def test_no_preflight_is_answered(self):
        code, _ = self.raw("/api/send", None, method="OPTIONS", Origin="https://evil.example")
        self.assertEqual(code, 501)

    def test_bodies(self):
        J = "application/json"
        for raw in (b"not json", b"[1]"):
            self.assertEqual(self.raw("/api/sms/preview", raw, Content_Type=J)[0], 400)
        self.assertEqual(self.raw("/api/send", b"not json", Content_Type=J)[1]["state"], "bad_input")

    def test_xtores_request_as_it_is(self):
        """apps/examplex/server.py sms_proposed: its body, its headers, and the 200 it reads."""
        body = json.dumps({"phone": "0501234567", "text": "הוצעו שינויים", "caller": "examplex", "ref": "order-7",
                           "idempotency_key": "examplex-propose-7-1-abcd1234"}).encode()
        r = urllib.request.Request(cli.API + "/api/send", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(r, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.read())["data"]["state"], "sent")
        self.assertEqual(self.fake.last("sms")["destinations"]["phone"][0]["_"], "0501234567")

    def test_screens_have_addresses(self):
        for p in ("/", "/send", "/send/bulk", "/send/campaigns", "/reports", "/reports/dlr", "/reports/incoming", "/contacts",
                  "/contacts/21518", "/blocked", "/whatsapp", "/settings", "/a/sms-019/contacts/21518"):
            code, raw = self.raw(p, None, method="GET")
            self.assertEqual((code, b"<!doctype html>" in raw), (200, True), p)
        self.assertIn(b"binaAsk", self.raw("/contacts/app.js", None, method="GET")[1])

    def cli(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        old, sys.stdin = sys.stdin, io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = cli.main(list(argv))
                except SystemExit as e:
                    code = e.code
        finally:
            sys.stdin = old
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def test_cli_reaches_every_area(self):
        P = ("--phones", "0501234567,0521111111")
        for argv in (("balance",), ("campaign", "list"), ("campaign", "preview", *P, "--text", "x"),
                     ("campaign", "send", *P, "--text", "x", "--confirm", "2"), ("report", "dlr"), ("report", "incoming"),
                     ("contacts", "list"), ("contacts", "show", "21518"), ("contacts", "new", "שם", *P),
                     ("contacts", "add", "21518", *P), ("contacts", "rm", "21518", *P, "--confirm", "--reason", "r"),
                     ("contacts", "delete", "21518", "--confirm", "--reason", "r", "--test"), ("blacklist", "list"),
                     ("blacklist", "add", *P, "--confirm"), ("blacklist", "rm", *P, "--confirm", "--reason", "r"),
                     ("sender", "list", "--subs"), ("sender", "verify", *P, "--confirm"), ("birthday", "list"),
                     ("birthday", "edit", "77", "מזל טוב", "--confirm"), ("subaccounts",), ("whatsapp", "status"),
                     ("whatsapp", "templates", "972555555555"),
                     ("whatsapp", "text", "972555555555", "0501234567", "x", "--confirm", "1"),
                     ("whatsapp", "template", "972555555555", "0501234567", TestWhatsApp.T, "--var", "a", "--var", "b", "--confirm", "1"),
                     ("otp", "send", "0501234567", "--confirm", "1", "--test"), ("email",)):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, err), (0, ""), (argv, out))
            code, out, _ = self.cli(*argv, "--json")
            self.assertTrue(json.loads(out)["ok"], argv)
        code, out, _ = self.cli("otp", "validate", "0501234567", stdin="653123\n")
        self.assertEqual((code, self.fake.last("validate_otp")["code"]), (0, "653123"))
        code, out, _ = self.cli("campaign", "send", "--bulk", "-", "--confirm", "1", stdin='[{"phone":"0501234567","text":"a"}]')
        self.assertEqual(code, 0)

    def test_cli_usage(self):
        n = len(self.fake.calls)
        for argv in (("campaign",), ("campaign", "frob"), ("campaign", "send", "--phones", "0501234567", "--text", "x"),
                     ("contacts", "delete", "1", "--reason", "r"), ("contacts", "delete", "1", "--confirm"),
                     ("blacklist", "add", "--phones", "0501234567"), ("balance", "x"), ("balance", "--bogus"),
                     ("whatsapp", "text", "972555555555", "0501234567", "x", "--confirm", "1", "--test"),
                     ("sender", "verify", "--phones", "0501234567")):
            self.assertEqual(self.cli(*argv)[0], 2, argv)
        self.assertEqual(len(self.fake.calls), n)
        self.assertEqual(self.cli("campaign", "send", "--phones", "0501234567", "--text", "x", "--confirm", "2")[0], 1)

    def test_every_hook_is_a_verb(self):
        hooks = {p.name for p in (HERE / "hooks").iterdir()}
        self.assertEqual(hooks, {"status", "send", "history", "flow"} | set(cli.AREA))


class TestUpgrade(unittest.TestCase):
    def test_a_database_of_before_opens(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "sms.db")
            db = sqlite3.connect(p)
            db.execute("CREATE TABLE messages (id TEXT PRIMARY KEY, at TEXT, phone TEXT, text TEXT, source TEXT, caller TEXT,"
                       " ref TEXT, idempotency_key TEXT UNIQUE, test INTEGER, state TEXT, shipment_id TEXT, error TEXT,"
                       " provider_status INTEGER, dlr_status TEXT, dlr_text TEXT, dlr_at TEXT, operator TEXT, updated_at TEXT)")
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            db.execute("INSERT INTO messages (id,at,phone,state,test,idempotency_key) VALUES ('dgo1',?,'0501234567','sent',0,'k')", (now,))
            db.commit()
            db.close()
            for _ in range(2):
                st = Store(p)
                self.assertEqual(st.by_key("k")["id"], "dgo1")
                self.assertEqual([m["id"] for m in st.awaiting_receipt("2020-01-01T00:00:00Z")], ["dgo1"])
                st._db.close()


class TestManifest(unittest.TestCase):
    def test_the_connection_slot_is_declared_and_granted(self):
        man = json.loads((HERE / "app.json").read_text(encoding="utf-8"))
        row = man["contributes"]["connection_providers"][0]
        self.assertEqual(row["id"], appmod.CONNECTION)
        self.assertEqual(row["env"], appmod.ENV_TOKEN)
        self.assertEqual(row["envs_extra"], [appmod.ENV_USER, appmod.ENV_PASSWORD, appmod.ENV_SENDER])
        self.assertIn({"id": appmod.CONNECTION, "required": False}, man["connections"])
        self.assertEqual(man["cli"]["alias"], "019sms")

    def test_no_secret_in_compose(self):
        compose = (HERE / "docker-compose.yml").read_text(encoding="utf-8")
        for key in (appmod.ENV_TOKEN, appmod.ENV_USER, appmod.ENV_PASSWORD, appmod.ENV_SENDER):
            self.assertNotIn(key, compose)


if __name__ == "__main__":
    unittest.main(verbosity=2)
