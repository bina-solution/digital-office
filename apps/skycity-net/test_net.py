"""The network of Sky City: who gets a house, who sees it, and what never leaves an organisation's DGO.
    python3 apps/skycity-net/test_net.py"""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import net  # noqa: E402
import server  # noqa: E402

BINA = {"id": "bina", "he": "בינה פתרונות", "en": "BINA Solutions"}
APPS = [{"he": "יומן", "en": "Calendar", "icon": "calendar"}]


class City(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.file, self.clock = Path(t.name) / "store" / "net.json", [1000.0]
        self.net = net.Net(self.file, now=lambda: self.clock[0])

    def test_a_house_stands_when_both_agreed(self):
        n, key = self.net, self.net.join(BINA)["key"]
        self.assertEqual(n.who("Bearer " + key), "bina")
        n.publish("bina", {"apps": APPS})
        self.assertEqual(n.city(), [], "nobody opened it")
        self.assertEqual(n.open("bina")["plot"], 1)
        self.assertEqual(n.city(), [{"id": "bina", "plot": 1, "he": BINA["he"], "en": BINA["en"], "up": True, "apps": APPS, "door": ""}])
        n.publish("bina", {})
        self.assertEqual(n.city()[0]["apps"], APPS, "a beat that says nothing of the apps emptied the front")
        n.hide("bina")
        self.assertEqual((n.city(), n.mine("bina")["plot"]), ([], 1), "the number stays his")
        n.publish("bina", {})
        self.assertEqual(n.city()[0]["apps"], [], "what he did not choose to show")
        n.close("bina")
        self.assertEqual(n.city(), [])

    def test_it_was_opened_in_one_name_and_stands_in_no_other(self):
        self.net.join(BINA)
        self.net.open("bina")
        self.net.publish("bina", {})
        self.assertEqual(len(self.net.city()), 1)
        self.net.publish("bina", {"he": "בנק ישראל"})
        self.assertEqual(self.net.city(), [])
        self.net.publish("bina", {"he": BINA["he"], "en": BINA["en"]})
        self.assertEqual(len(self.net.city()), 1, "the name it was opened in")

    def test_it_was_opened_with_one_door_and_sends_nobody_to_another(self):
        self.net.join(BINA)
        self.net.publish("bina", {"door": "console.bina.example/skycity.old"})
        self.net.open("bina")
        self.assertEqual(self.net.city()[0]["door"], "console.bina.example/skycity.old")
        self.net.publish("bina", {"door": "console.evil.example/skycity"})
        self.assertEqual((self.net.city(), self.net.mine("bina")["plot"]), ([], 1))
        self.net.publish("bina", {"door": ""})
        self.assertEqual(self.net.city()[0]["door"], "", "to take the door off asks nobody")
        for door in ("javascript:alert(1)", "https://a.example/x", "a.example", "a.example/", "localhost/x", "console.localhost/x", "dgo.lan/x","10.0.0.1/x", "a.example/x?y", "a.example:80/x", "A.example/x", "a.example/../x", 7, ["x"]):
            with self.assertRaises(net.Wrong, msg=door):
                self.net.publish("bina", {"door": door})

    def test_a_number_is_one_organisation_s(self):
        for aid in ("bina", "exw", "exf"):
            self.net.join({"id": aid, "he": aid})
        self.assertEqual([self.net.open("bina")["plot"], self.net.open("exw", 4)["plot"], self.net.open("exf")["plot"]], [1, 4, 2])
        self.assertEqual(self.net.open("exw")["plot"], 4)
        for plot in (1, 0, 1000):
            with self.assertRaises(net.Wrong):
                self.net.open("exw", plot)

    def test_its_lamps_burn_while_it_is_heard_of(self):
        self.net.join(BINA)
        self.net.open("bina")
        self.net.publish("bina", {})
        self.clock[0] += net.UP - 1
        self.assertTrue(self.net.city()[0]["up"])
        self.clock[0] += 2
        self.assertFalse(self.net.city()[0]["up"])
        was = self.file.stat().st_mtime_ns
        self.net.publish("bina", {})                       # a beat: the same house
        self.assertTrue(self.net.city()[0]["up"])
        self.assertEqual(self.file.stat().st_mtime_ns, was, "a beat was written to the disk")

    def test_it_is_all_there_when_the_server_rises_again_and_a_key_is_nowhere_in_it(self):
        key = self.net.join(BINA)["key"]
        self.net.open("bina")
        self.net.publish("bina", {"apps": APPS})
        self.assertNotIn(key, self.file.read_text(encoding="utf-8"))
        again = net.Net(self.file)
        self.assertEqual((again.who("Bearer " + key), again.city()[0]["apps"], again.city()[0]["up"]), ("bina", APPS, False))
        self.file.write_text("{")
        with self.assertRaises(ValueError):                # a broken file is not an empty street
            net.Net(self.file)

    def test_what_is_no_account_and_no_house(self):
        for d in ({}, {"id": "Bina", "he": "x"}, {"id": "b", "he": "x"}, {"id": "bina", "he": " "}, {"id": "bina", "he": "x" * 61}, {"id": "bina", "he": "ab\u202ecd"}, {"id": ["bina"], "he": "x"}):
            with self.assertRaises(net.Wrong, msg=d):
                self.net.join(d)
        self.net.join(BINA)
        with self.assertRaises(net.Wrong):
            self.net.join(BINA)
        for apps in ({}, [7], [{"he": ""}], [{"he": "x"}] * (net.APPS + 1)):
            with self.assertRaises(net.Wrong, msg=apps):
                self.net.publish("bina", {"apps": apps or [{}]})
        self.assertEqual(self.net.publish("bina", {"apps": [{"he": "x", "icon": "<svg>"}]})["published"], True)
        self.net.open("bina")
        self.assertEqual(self.net.city()[0]["apps"], [{"he": "x", "en": "x", "icon": ""}])

    def test_whoever_waits_is_pushed_out_by_nobody_and_whoever_did_nothing_makes_room(self):
        self.net.join(BINA)
        self.net.publish("bina", {})
        with mock.patch.object(net, "WAITING", 3):
            for n in range(2):
                self.net.join({"id": f"org-{n}", "he": "x"})
            with self.assertRaises(net.Wrong) as e:
                self.net.join({"id": "org-2", "he": "x"})
            self.assertEqual(e.exception.code, 503)
            self.clock[0] += net.IDLE + 1
            self.net.join({"id": "org-2", "he": "x"})
        self.assertEqual(list(self.net.of), ["bina", "org-2"])

    def test_through_the_door(self):
        server.NET = self.net
        s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)

        def ask(does, path, body=None, key=None, kind="application/json"):
            c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=10)
            c.request(does, path, body if isinstance(body, bytes) else None if body is None else json.dumps(body), {"Content-Type": kind, **({"Authorization": "Bearer " + key} if key else {})})
            r = c.getresponse()
            d = json.loads(r.read() or b"{}")
            c.close()
            return r.status, d
        server.CAME.clear()
        self.addCleanup(server.CAME.clear)
        code, d = ask("POST", "/v1/accounts", BINA)
        key = d["key"]
        self.assertEqual((code, ask("POST", "/v1/accounts", BINA)[0]), (201, 409))
        with mock.patch.object(server, "JOINS", 2):
            self.assertEqual((ask("POST", "/v1/accounts", {"id": "other", "he": "x"})[0], "other" in self.net.of), (429, False), "one address fills the street")
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=10)      # a body nobody reads, with a request of its own in it
        c.request("GET", "/v1/city", b"GET /v1/house HTTP/1.1\r\nHost: x\r\n\r\n")
        r = c.getresponse()
        self.assertEqual((r.status, r.getheader("Connection"), bool(r.read())), (200, "close", True))
        c.close()
        self.assertEqual(ask("PUT", "/v1/house", {"apps": APPS}, key)[1], {"ok": True, "id": "bina", "he": BINA["he"], "en": BINA["en"], "door": "", "plot": None, "open": False, "published": True})
        self.assertEqual(ask("POST", "/api/accounts/bina/open", {"plot": 1})[1]["plot"], 1)
        self.assertEqual([h["id"] for h in ask("GET", "/v1/city")[1]["houses"]], ["bina"])
        for bad in (("GET", "/v1/house", None, None), ("GET", "/v1/house", None, "nope"), ("PUT", "/v1/house", {}, None), ("DELETE", "/v1/accounts", None, "nope")):
            self.assertEqual(ask(*bad)[0], 401, bad)
        self.assertEqual([ask("POST", "/v1/accounts", b)[0] for b in (b"{", b"[]", b"[" * 60_000)], [400] * 3)
        self.assertEqual(ask("POST", "/v1/accounts", b"id=x", kind="application/x-www-form-urlencoded")[0], 415)
        self.assertEqual(ask("PUT", "/v1/house", b" " * (server.BODY + 1), key)[0], 413)
        self.assertEqual(ask("POST", "/api/accounts/bina/open", {"plot": True})[0], 400)
        with mock.patch.object(server, "LOOPBACK", ()):    # from outside the container there is no such address
            self.assertEqual([ask("GET", "/api/accounts")[0], ask("POST", "/api/accounts/bina/remove", {})[0]], [404, 404])
        self.assertEqual((ask("DELETE", "/v1/house", key=key)[1]["published"], ask("GET", "/v1/city")[1]["houses"]), (False, []))
        self.assertEqual((ask("DELETE", "/v1/accounts", key=key)[0], ask("GET", "/v1/house", key=key)[0], self.net.of), (200, 401, {}))


if __name__ == "__main__":
    unittest.main()
