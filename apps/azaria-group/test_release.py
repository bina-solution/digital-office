#!/usr/bin/env python3
"""What the Updates app offers, as Azaria in the group reads it (server/release.py, DGO-4559), with a door of Updates'
shape on a loopback port: python3 -m unittest test_release. The offer passed on as it is said, nothing told on an answer
that is none, and this app's old «לעדכן בלי לשאול» handed over once."""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "server"))
os.environ.setdefault("AZARIA_GROUP_DATA", tempfile.mkdtemp())      # read as server.py loads: never this machine's /data
import release  # noqa: E402
import server  # noqa: E402

LIST = {"version": "0.5.0", "core": {"files": 1}, "base": [], "apps": [{"id": "mail", "files": 3}]}
CHOICE = {"version": "0.5.0", "choice": "later", "apps": [], "at": 1797500000.0, "by": "willi"}


def answer(state="waiting", **more):
    """platform-base/updates/server.py answer_all()'s shape."""
    offer = {"state": state, "version": "0.5.0", "running": "0.4.2", "in_part": False, "published_at": "2026-12-19T10:00:00Z",
             "list": LIST, "choice": None, "hold": "", "failed": None}
    settings = {"auto": False, "tell": True, "channel": "stable"}
    return {"facts": {}, "choice": {}, "offer": {**offer, **more}, "settings": settings, "lang": "he", "page": ""}


class Updates(unittest.TestCase):
    def setUp(self):
        test, self.doc, self.code, self.posts = self, answer(), 200, []

        class Door(BaseHTTPRequestHandler):
            def reply(self):
                body = test.doc if isinstance(test.doc, bytes) else json.dumps(test.doc).encode()
                self.send_response(test.code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                self.reply()

            def do_POST(self):  # noqa: N802
                test.posts.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.reply()

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Door)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.tmp = tempfile.TemporaryDirectory()
        self.was = release.UPDATES, server.SETTINGS, server.DATA
        release.UPDATES = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        server.DATA, server.SETTINGS = self.tmp.name, os.path.join(self.tmp.name, "settings.json")

    def tearDown(self):
        self.down()
        release.UPDATES, server.SETTINGS, server.DATA = self.was
        self.tmp.cleanup()

    def down(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None

    def write(self, doc):
        with open(server.SETTINGS, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def file(self):
        with open(server.SETTINGS, encoding="utf-8") as f:
            return json.load(f)

    def test_the_offer_is_passed_on_as_updates_says_it(self):
        st = release.state()
        self.assertEqual((st["state"], st["version"], st["running"], st["list"], st["choice"], st["tell"], st["auto"]),
                         ("waiting", "0.5.0", "0.4.2", LIST, {}, True, False))
        self.assertEqual(st["url"], "https://github.com/bina-solution/digital-office/releases/tag/v0.5.0")
        self.doc = answer(choice=CHOICE, hold="till Sunday")
        self.doc["settings"].update(auto=True, tell=False)
        st = release.state()
        self.assertEqual((st["choice"], st["hold"], st["auto"], st["tell"]), (CHOICE, "till Sunday", True, False))

    def test_an_answer_that_is_none_tells_nothing(self):
        for doc in (b"<html>", [], {}, {"offer": "x"}, answer("soon"), answer(version=None), answer(version="0.5.0-rc.1")):
            self.doc = doc
            self.assertEqual(release.state()["state"], "unread", doc)
        self.doc, self.code = answer(), 500
        self.assertEqual(release.state()["state"], "unread")
        self.down()
        st = release.state()
        self.assertEqual((st["state"], st["version"], st["choice"], st["tell"]), ("unread", None, {}, True))

    def test_the_old_switch_is_handed_over_once_and_leaves_this_apps_settings(self):
        self.write({"release": {"auto": True}, "azaria": {"on": False}})
        self.assertNotIn("release", server.load_settings())
        self.assertTrue(server.handover())
        self.assertEqual(self.posts, [("/api/updates/settings", {"auto": True, "adopt": True, "by": "azaria-group"})])
        self.assertEqual(self.file(), {"azaria": {"on": False}}, "the rest of the file is as it was")
        self.assertTrue(server.handover())
        self.assertEqual(len(self.posts), 1)

    def test_a_switch_that_was_off_is_nothing_to_give(self):
        self.write({"release": {"auto": False}})
        self.assertTrue(server.handover())
        self.assertEqual((self.posts, self.file()), ([], {}))
        os.remove(server.SETTINGS)
        self.assertTrue(server.handover(), "a new office: no file at all")
        self.assertFalse(os.path.exists(server.SETTINGS))

    def test_with_updates_down_it_stays_through_a_save_and_is_given_later(self):
        self.write({"release": {"auto": True}})
        self.code = 503
        self.assertFalse(server.handover())
        out = server.save_settings({"rules": {"warnings": True}})
        self.assertNotIn("release", out)
        self.assertEqual(self.file()["release"], {"auto": True})
        self.code = 200
        self.assertTrue(server.handover())
        self.assertEqual((self.file().get("release"), self.file()["rules"]["warnings"]), (None, True))

    def test_the_setting_is_no_longer_this_apps(self):
        with self.assertRaises(ValueError):
            server.save_settings({"release": {"auto": True}})

    def test_versions_in_order(self):
        self.assertLess(release.vkey("0.4.10"), release.vkey("v0.5.0"))
        self.assertLess(release.vkey("0.4.9"), release.vkey("0.4.10"))
        self.assertIsNone(release.vkey("0.5.0-rc.1"))


if __name__ == "__main__":
    unittest.main()
