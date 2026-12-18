"""DGOCLOUD_ROLE=acme over real HTTP (DGO-3523, msg 5104): the herd's DNS-01 answers, and nothing of the shop does.

    python3 -m unittest apps/dgo-cloud/tests/test_acme_role_http.py

Its own file (its own process): the role is read when server.py is imported.
"""
import base64
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


def call(base, method, path, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers=dict({"Content-Type": "application/json", "X-DGO": "1"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


class AcmeRole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.update({"DGOCLOUD_DATA": tempfile.mkdtemp(), "DGOCLOUD_ROLE": "acme", "DGOCLOUD_PROVIDER": "off",
                           "DGOCLOUD_SMTP_HOST": "off", "DGOCLOUD_ZONE": "cloud.example.test"})
        import server
        from provision import grant_office
        cls.S = server
        cls.grant = grant_office(server.store, "exampleu", "test")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{srv.server_address[1]}"

    def auth(self, name, secret):
        return {"Authorization": "Basic " + base64.b64encode(f"{name}:{secret}".encode()).decode()}

    def test_the_role_is_read(self):
        self.assertTrue(self.S.ACME_ONLY)

    def test_the_shop_the_router_and_the_nodes_door_are_not_there(self):
        for method, path, headers in (("GET", "/", None), ("GET", "/static/app.css", None),
                                      ("POST", "/api/auth/signup", None), ("GET", "/api/me", None),
                                      ("POST", "/api/checkout", None), ("GET", "/node/install.sh", None),
                                      ("POST", "/api/node/hello", None), ("POST", "/api/cardcom/webhook", None),
                                      ("GET", "/llm/v1/models", None), ("GET", "/v1/models", {"Host": "dgo-llm.x"})):
            self.assertEqual(call(self.base, method, path, {} if method == "POST" else None, headers)[0], 404, path)

    def test_main_starts_the_zone_and_never_the_scheduler(self):
        S, started, served = self.S, [], []

        class Srv:
            def __init__(self, *a):
                pass

            def serve_forever(self):
                pass

        class Thread:
            def __init__(self, target=None, **kw):
                self.target = target

            def start(self):
                started.append(self.target)

        was = (S.ThreadingHTTPServer, S.threading.Thread, S.dnsd.serve, os.environ.get("DGOCLOUD_DNS_PORT"))
        S.ThreadingHTTPServer, S.threading.Thread = Srv, Thread
        S.dnsd.serve = lambda zone, port, log: served.append(port)
        os.environ["DGOCLOUD_DNS_PORT"] = "5353"
        try:
            S.main()
        finally:
            S.ThreadingHTTPServer, S.threading.Thread, S.dnsd.serve = was[:3]
            os.environ.pop("DGOCLOUD_DNS_PORT") if was[3] is None else os.environ.update(DGOCLOUD_DNS_PORT=was[3])
        self.assertEqual(served, [5353], "the zone's name server starts")
        self.assertNotIn(S.scheduler, started, "the pool never buys, billing never charges")

    def test_health_answers(self):
        self.assertEqual(call(self.base, "GET", "/healthz")[0], 200)

    def test_a_granted_office_answers_its_own_challenge_and_no_other(self):
        g = self.grant
        own = "_acme-challenge.exampleu.cloud.example.test."
        st, _ = call(self.base, "POST", "/api/acme/present", {"fqdn": own, "value": "tok1"}, self.auth("exampleu", g["secret"]))
        self.assertEqual(st, 200)
        row = self.S.store.one("SELECT value FROM acme WHERE fqdn=?", own.strip("."))
        self.assertEqual(row["value"], "tok1")
        st, _ = call(self.base, "POST", "/api/acme/present", {"fqdn": "_acme-challenge.other.cloud.example.test.",
                                                              "value": "x"}, self.auth("exampleu", g["secret"]))
        self.assertEqual(st, 400)
        st, _ = call(self.base, "POST", "/api/acme/present", {"fqdn": own, "value": "x"}, self.auth("exampleu", "wrong"))
        self.assertEqual(st, 403)                        # «bad credentials», as the whole shop answers it
        st, _ = call(self.base, "POST", "/api/acme/present", {"fqdn": own, "value": "x"})
        self.assertEqual(st, 401)                        # no credentials at all
        st, _ = call(self.base, "POST", "/api/acme/cleanup", {"fqdn": own, "value": "tok1"},
                     self.auth("exampleu", g["secret"]))
        self.assertEqual(st, 200)
        self.assertIsNone(self.S.store.one("SELECT value FROM acme WHERE fqdn=?", own.strip(".")))


if __name__ == "__main__":
    unittest.main()
