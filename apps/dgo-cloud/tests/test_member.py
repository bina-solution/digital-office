"""A Bina Net account that bought nothing yet (DGO-4078), over real HTTP: the approval, the weekly gift, the keys and
their budgets, what the router lets it reach — and a database made before all of it.

    python3 -m unittest apps/dgo-cloud/tests/test_member.py
"""
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from test_site_http import Browser  # noqa: E402


class Upstream(BaseHTTPRequestHandler):
    """A provider whose every answer counts 100 tokens in and 36,000 out: 18 agorot of deepseek-flash, 9 off-peak."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        b = json.dumps({"id": "c", "object": "chat.completion", "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "שלום"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 36000}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


class TestMember(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        up = serve(Upstream)
        os.environ.update({"DGOCLOUD_DATA": tempfile.mkdtemp(), "CARDCOM_SIMULATE": "", "DGOCLOUD_PROVIDER": "off",
                           "DGOCLOUD_SMTP_HOST": "off", "DGOCLOUD_ADMINS": "boss@example.test",
                           "ROUTER_DEEPSEEK_URL": up, "ROUTER_ANTHROPIC_URL": up, "ROUTER_DEEPSEEK_KEY": "sk-up",
                           "ROUTER_ANTHROPIC_KEY": "sk-up"})
        import server
        cls.S = server
        cls.base = serve(server.H)
        cls.boss = Browser(cls.base)
        cls.join(cls.boss, "boss@example.test")

    def setUp(self):
        import accounts
        accounts._TRIES.clear()

    @classmethod
    def join(cls, b, email, prove=True):
        st, d = b.call("POST", "/api/auth/signup", {"email": email, "name": "דנה", "password": "olive-grove-12"})
        assert st == 200, d
        if prove:
            tok = cls.S.accounts.link(d["data"]["id"], "verify")
            assert b.call("POST", "/api/auth/verify", {"token": tok})[0] == 200
        return d["data"]["id"]

    def member(self, email):
        b = Browser(self.base)
        aid = self.join(b, email)
        self.assertEqual(self.boss.call("POST", f"/api/admin/account/{aid}/approve", {})[0], 200)
        return b, aid

    def ask(self, key, model="deepseek-flash", most=1000):
        req = urllib.request.Request(self.base + "/llm/v1/chat/completions", method="POST", data=json.dumps(
            {"model": model, "max_tokens": most, "messages": [{"role": "user", "content": "שלום"}]}).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_an_account_waits_for_its_mail_then_for_us_and_only_then_opens(self):
        b = Browser(self.base)
        aid = self.join(b, "wait@example.test", prove=False)
        self.assertEqual(b.call("GET", "/api/dashboard")[1]["data"]["account"]["member"], "mail")
        st, d = self.boss.call("POST", f"/api/admin/account/{aid}/approve", {})
        self.assertEqual(st, 400)                                        # an unproven mailbox is never approved
        b.call("POST", "/api/auth/verify", {"token": self.S.accounts.link(aid, "verify")})
        d = b.call("GET", "/api/dashboard")[1]["data"]
        self.assertEqual((d["account"]["member"], d["wallet"]["total"]), ("waiting", 0))
        self.assertEqual(b.call("POST", "/api/keys", {"name": "x"})[0], 400)
        self.assertEqual(b.call("POST", f"/api/admin/account/{aid}/approve", {})[0], 403)   # nobody approves themselves
        for _ in range(2):                                               # a second click gives no second gift
            self.assertEqual(self.boss.call("POST", f"/api/admin/account/{aid}/approve", {})[0], 200)
        d = b.call("GET", "/api/dashboard")[1]["data"]
        self.assertEqual((d["account"]["member"], d["wallet"]["gift"], d["wallet"]["total"]), ("approved", 1000, 1000))
        self.assertEqual([m["id"] for m in d["models"]], ["deepseek-flash", "deepseek-v4-pro"])

    def test_the_gift_comes_once_a_week_and_does_not_pile_up(self):
        _, aid = self.member("weekly@example.test")
        s, m = self.S.store, self.S.members
        s.debit(aid, 300, "t")
        self.assertEqual(m.give_due(), 0)                                # the week is not over
        s.run("UPDATE accounts SET gift_next=? WHERE id=?", self.S.later(days=-15), aid)     # the service was down
        self.assertEqual((m.give_due(), m.give_due()), (1, 0))           # weeks missed are not made up
        self.assertEqual(s.balance(aid)["gift"], 1000)                   # 700 left of last week went
        nxt = s.one("SELECT gift_next FROM accounts WHERE id=?", aid)["gift_next"]
        self.assertTrue(self.S.now() < nxt <= self.S.later(days=7))
        s.run("UPDATE accounts SET gift_next=?, status='disabled' WHERE id=?", self.S.later(days=-1), aid)
        self.assertEqual(m.give_due(), 0)                                # a disabled account gets nothing

    def test_an_overrun_is_paid_once_from_the_next_gift(self):
        _, aid = self.member("over@example.test")
        s, m = self.S.store, self.S.members
        s.debit(aid, 1050, "t")                                          # the last call cost more than was left
        got = []
        for _ in range(3):
            s.run("UPDATE accounts SET gift_next=? WHERE id=?", self.S.later(days=-1), aid)
            m.give_due()
            b = s.balance(aid)
            got.append((b["gift"], b["topup"], b["total"]))
        self.assertEqual(got, [(950, 0, 950), (1000, 0, 1000), (1000, 0, 1000)])
        s.credit(aid, "topup", -30)                                      # owed while the week still has some left
        s.run("UPDATE accounts SET gift_next=? WHERE id=?", self.S.later(days=-1), aid)
        m.give_due()
        self.assertEqual((s.balance(aid)["gift"], s.balance(aid)["topup"]), (1000, 0))

    def test_calls_side_by_side_never_pass_a_keys_budget(self):
        b, _ = self.member("race@example.test")
        r = self.S.router
        key = b.call("POST", "/api/keys", {"name": "x", "budget": "0.2"})[1]["data"]["key"]
        kid = b.call("GET", "/api/dashboard")[1]["data"]["keys"][0]["id"]
        meter, inside = r._meter, []

        def slow(*a):                                                    # a second call comes while the first is written
            if not inside:
                inside.append(1)
                inside.append(self.ask(key, most=36000)[0])
            return meter(*a)
        r._meter = slow
        try:
            self.assertEqual(self.ask(key, most=36000)[0], 200)
        finally:
            del r._meter
        self.assertEqual(inside, [1, 402])
        self.assertLessEqual(self.S.members.spent(kid), 20)
        self.assertEqual((r._held_key[kid], r._busy[kid]), (0, 0))

    def test_what_expires_first_is_spent_first(self):
        _, aid = self.member("order@example.test")
        self.S.store.credit(aid, "plan", 500)
        self.S.store.credit(aid, "topup", 500)
        b = self.S.store.debit(aid, 1600)
        self.assertEqual((b["gift"], b["plan"], b["topup"]), (0, 0, 400))

    def test_a_key_reaches_only_the_models_an_account_without_a_plan_may(self):
        b, aid = self.member("models@example.test")
        key = b.call("POST", "/api/keys", {"name": "הלשכה בבית"})[1]["data"]["key"]
        self.assertEqual(self.ask(key)[0], 200)
        st, body = self.ask(key, "claude-haiku-5-5")
        self.assertEqual(st, 403, body)
        d = b.call("GET", "/api/dashboard")[1]["data"]
        self.assertTrue(0 < d["keys"][0]["spent"] == 1000 - d["wallet"]["gift"])
        self.assertNotIn(key, json.dumps(d))                             # shown once, never again
        self.boss.call("POST", f"/api/admin/account/{aid}/status", {"status": "disabled"})
        self.assertEqual(self.ask(key)[0], 403)

    def test_a_keys_budget_holds_while_the_wallet_still_has(self):
        b, _ = self.member("budget@example.test")
        for bad in ("0", "-3", "abc", "nan", "1e9"):
            self.assertEqual(b.call("POST", "/api/keys", {"name": "x", "budget": bad})[0], 400, bad)
        key = b.call("POST", "/api/keys", {"name": "x", "budget": "0.2"})[1]["data"]["key"]
        self.assertEqual(self.ask(key)[0], 200)                          # 18 of the 20 agorot; 9 off-peak
        self.assertEqual(self.ask(key, most=30000)[0], 402)
        kid = b.call("GET", "/api/dashboard")[1]["data"]["keys"][0]["id"]
        self.assertEqual(b.call("POST", f"/api/keys/{kid}/budget", {"budget": ""})[0], 200)
        self.assertEqual(self.ask(key, most=30000)[0], 200)
        self.assertEqual(b.call("POST", f"/api/keys/{kid}/revoke", {})[0], 200)
        self.assertEqual(self.ask(key)[0], 401)

    def test_a_key_is_its_owners_alone_and_a_servers_key_is_nobodys_to_touch(self):
        b, aid = self.member("mine@example.test")
        other, _ = self.member("other@example.test")
        b.call("POST", "/api/keys", {"name": "x"})
        kid = b.call("GET", "/api/dashboard")[1]["data"]["keys"][0]["id"]
        self.assertEqual(other.call("POST", f"/api/keys/{kid}/revoke", {})[0], 404)
        self.assertEqual(other.call("POST", f"/api/keys/{kid}/budget", {"budget": "1"})[0], 404)
        nid = self.S.store.run("INSERT INTO nodes(name,provider,secret_hash,account_id) VALUES ('n1','x','h',?)", aid)
        nk = "dk_" + "n" * 40
        nkid = self.S.store.run("INSERT INTO keys(prefix,hash,node_id,account_id) VALUES (?,?,?,?)", nk[:10],
                                self.S.sha(nk), nid, aid)
        self.assertEqual(b.call("POST", f"/api/keys/{nkid}/revoke", {})[0], 404)
        self.assertEqual(self.ask(nk)[0], 402)                           # …and it never lives on the weekly gift
        for i in range(4):
            self.assertEqual(b.call("POST", "/api/keys", {"name": str(i)})[0], 200)
        self.assertEqual(b.call("POST", "/api/keys", {"name": "sixth"})[0], 400)

    def test_the_cloud_list_counts_a_person_once(self):
        b, _ = self.member("cloud@example.test")
        before = self.boss.call("GET", "/api/admin/overview")[1]["data"]["cloud_wait"]
        for _ in range(2):
            self.assertEqual(b.call("POST", "/api/account/cloud-wait", {})[0], 200)
        self.assertEqual(self.boss.call("GET", "/api/admin/overview")[1]["data"]["cloud_wait"], before + 1)
        self.assertTrue(b.call("GET", "/api/dashboard")[1]["data"]["account"]["cloud_wait"])


class TestAnOlderDatabase(unittest.TestCase):
    def test_it_grows_and_keeps_every_row(self):
        import store
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        old = store.SCHEMA.replace("('gift','plan','topup')", "('plan','topup')").replace(
            ", asked_at TEXT,\n  approved_at TEXT, approved_by TEXT, gift_next TEXT, cloud_wait_at TEXT", "").replace(
            ",\n  budget INTEGER", "")
        self.assertNotIn("gift", old)
        self.assertNotIn("budget", old)
        c = sqlite3.connect(path)
        c.executescript(old)
        c.execute("INSERT INTO accounts(id,email) VALUES (1,'a@example.test')")
        c.execute("INSERT INTO wallet(account_id,bucket,delta,kind,note) VALUES (1,'plan',2400,'credit','חודש')")
        c.commit()
        c.close()
        for _ in range(2):                                               # the second open changes nothing more
            s = store.Store(path)
        self.assertEqual(s.balance(1), {"gift": 0, "plan": 2400, "topup": 0, "total": 2400})
        s.credit(1, "gift", 1000)
        self.assertEqual(s.balance(1)["total"], 3400)
        self.assertEqual(s.one("SELECT note FROM wallet WHERE id=1")["note"], "חודש")
        self.assertTrue(s.one("SELECT 1 x FROM sqlite_master WHERE type='index' AND name='wallet_account'"))


if __name__ == "__main__":
    unittest.main()
