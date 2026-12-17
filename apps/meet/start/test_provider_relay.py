#!/usr/bin/env python3
"""meet-start's recorder door relays the recorder's questions to the meeting providers (`/api/recorder/provider`,
DGO-2364) — and to nobody for anybody else.

The recorder (meet-jibri) is on meet-net alone; a provider app (meet-zoom) is on the shared network; this server is on
both. Run with Python ≥ 3.10 (server.py's own): python3 test_provider_relay.py — this file, server.py, and two
servers on 127.0.0.1 that live for the test: a stand-in provider, and the real MachineDoor.
"""
import http.client
import json
import os
import pathlib
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="meet-provider-relay-")
os.environ.setdefault("MEET_RECORDINGS", TMP)
sys.path.insert(0, str(HERE))
import server  # noqa: E402

BIG = bytes(range(256)) * 5000              # 1.28 MB: more than the relay's piece


class Provider(BaseHTTPRequestHandler):
    """A meeting provider as the relay sees one (meeting-provider.v1's outbox), remembering what it was told."""
    told = []

    def log_message(self, *a):
        pass

    def answer(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/outbox":
            return self.answer(200, json.dumps({"ok": True, "state": "listed", "items": [{"id": "r1", "take": "video.mp4"}]}).encode())
        if self.path == "/v1/outbox/r1/file/video.mp4":
            return self.answer(200, BIG, "application/octet-stream")
        if self.path == "/v1/outbox/r2/file/video.mp4":
            return self.answer(403, json.dumps({"ok": False, "state": "not-for-you"}).encode())
        return self.answer(404, json.dumps({"ok": False, "state": "not-found"}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        Provider.told.append((self.path, body))
        return self.answer(200, json.dumps({"ok": True, "state": "taken" if self.path.endswith("/taken") else "noted"}).encode())


def serve(handler):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


class RelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provider = serve(Provider)
        server.MachineDoor.log_message = lambda *a: None          # the door's own request log is not this test's output
        cls.door = serve(server.MachineDoor)
        cls.registry = os.path.join(TMP, "registry")
        os.mkdir(cls.registry)
        with socket.socket() as s:                                # a port nothing listens on: taken, then given back
            s.bind(("127.0.0.1", 0))
            closed = s.getsockname()[1]
        with open(os.path.join(cls.registry, "office.apps.json"), "w", encoding="utf-8") as f:
            json.dump({"apps": [
                {"app": "meet", "service": "meet-start", "port": 8080},                         # the generic app itself: not a provider
                {"app": "meet-zoom", "service": "localhost", "port": cls.provider.server_address[1]},
                {"app": "meet-gone", "service": "localhost", "port": closed},                  # a provider that does not answer
                {"app": "meet-odd/../x", "service": "localhost", "port": 9},                   # not a name: never an address
                {"app": "domain-internic", "service": "domain-internic", "port": 8981},
            ]}, f)

    @classmethod
    def tearDownClass(cls):
        cls.provider.shutdown()
        cls.door.shutdown()
        cls.provider.server_close()
        cls.door.server_close()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        server.PROVIDER_REGISTRY = self.registry
        server._providers_cache.update(at=0.0, found={})
        server.RECORDER_PEERS, server.RECORDER_SECRET = ["localhost"], "the-recorders-secret"
        server._recorder_cache.update(at=0.0, ips=set())
        Provider.told = []

    def ask(self, body, path="/api/recorder/provider", secret="the-recorders-secret", method="POST"):
        conn = http.client.HTTPConnection("127.0.0.1", self.door.server_address[1], timeout=20)
        try:
            raw = json.dumps(body).encode()
            conn.request(method, path, body=raw, headers={"Authorization": "Bearer " + secret, "Content-Type": "application/json"})
            r = conn.getresponse()
            return r.status, r.read(), r.getheader("Content-Length")
        finally:
            conn.close()

    def test_the_providers_are_the_offices_apps_named_meet_something(self):
        code, body, _ = self.ask({"op": "list"})
        self.assertEqual((code, json.loads(body)), (200, {"ok": True, "state": "listed", "providers": ["gone", "zoom"]}))

    def test_an_outbox_is_the_providers_own_answer(self):
        code, body, _ = self.ask({"op": "outbox", "provider": "zoom"})
        self.assertEqual((code, json.loads(body)["items"]), (200, [{"id": "r1", "take": "video.mp4"}]))

    def test_a_files_bytes_pass_through_whole(self):
        code, body, length = self.ask({"provider": "zoom", "id": "r1", "name": "video.mp4"}, "/api/recorder/provider/file")
        self.assertEqual((code, length, body == BIG), (200, str(len(BIG)), True))

    def test_what_the_recorder_did_is_told_to_the_provider(self):
        code, body, _ = self.ask({"op": "taken", "provider": "zoom", "id": "r1", "session": "zoom-abc", "file": "a_2026-11-24-12-00-00.mp4"})
        self.assertEqual((code, json.loads(body)["state"]), (200, "taken"))
        code, body, _ = self.ask({"op": "refused", "provider": "zoom", "id": "r1", "why": "אין מקום בדיסק"})
        self.assertEqual((code, json.loads(body)["state"]), (200, "noted"))
        self.assertEqual(Provider.told, [("/v1/outbox/r1/taken", {"session": "zoom-abc", "file": "a_2026-11-24-12-00-00.mp4"}),
                                         ("/v1/outbox/r1/refused", {"why": "אין מקום בדיסק"})])

    def test_the_providers_own_no_is_passed_as_it_said_it(self):
        code, body, _ = self.ask({"provider": "zoom", "id": "r2", "name": "video.mp4"}, "/api/recorder/provider/file")
        self.assertEqual((code, json.loads(body)["state"]), (403, "not-for-you"))

    def test_a_provider_that_does_not_answer_is_said_as_that(self):
        code, body, _ = self.ask({"op": "outbox", "provider": "gone"})
        self.assertEqual((code, json.loads(body)["state"]), (502, "provider-unreachable"))

    def test_only_names_and_only_this_offices_providers(self):
        for body, path, want in (
                ({"op": "outbox", "provider": "internic"}, "/api/recorder/provider", (404, "no-such-provider")),
                ({"op": "outbox", "provider": "odd/../x"}, "/api/recorder/provider", (404, "no-such-provider")),
                ({"op": "outbox", "provider": ""}, "/api/recorder/provider", (404, "no-such-provider")),
                ({"op": "taken", "provider": "zoom", "id": "../../x"}, "/api/recorder/provider", (400, "bad-request")),
                ({"op": "delete", "provider": "zoom", "id": "r1"}, "/api/recorder/provider", (400, "bad-request")),
                ({"provider": "zoom", "id": "r1", "name": "../ledger.json"}, "/api/recorder/provider/file", (400, "bad-request")),
                ({"provider": "zoom", "id": "r1", "name": ".hidden"}, "/api/recorder/provider/file", (400, "bad-request")),
                ({"provider": "zoom", "id": "r1/..", "name": "video.mp4"}, "/api/recorder/provider/file", (400, "bad-request"))):
            code, raw, _ = self.ask(body, path)
            self.assertEqual((code, json.loads(raw)["state"]), want, body)
        self.assertEqual(Provider.told, [], "nothing of those reached the provider")

    def test_an_apps_second_tile_is_never_its_provider(self):
        """meet-zoom gives two tiles: the provider (service meet-zoom) and Zoom's own desktop (meet-zoom-desktop:3000).
        Exampleu, 2026-11-25: the desktop's entry came last, replaced the provider, and every round asked a desktop
        that was not running («provider-unreachable»). In either order, the provider is the app's own service."""
        reg = os.path.join(TMP, "registry-two-tiles")
        os.makedirs(reg, exist_ok=True)
        provider = {"app": "meet-zoom", "service": "meet-zoom", "port": 8992}
        desktop = {"app": "meet-zoom", "service": "meet-zoom-desktop", "port": 3000}
        for order in ([provider, desktop], [desktop, provider]):
            with open(os.path.join(reg, "office.apps.json"), "w", encoding="utf-8") as f:
                json.dump({"apps": order}, f)
            server.PROVIDER_REGISTRY = reg
            server._providers_cache.update(at=0.0, found={})
            self.assertEqual(server.providers(), {"zoom": "http://meet-zoom:8992"}, order)

    def test_a_provider_a_linked_office_gives_is_found_ours_first(self):
        """DGO-2118: the group's bot is the HP's and «פגישות» is vps1's — the HP gives meet-telegram, and it is found in
        the compiled `remote.<office>.<alias>.json` at its link door, as `domains` finds `domain-internic`. Ours first;
        only the app's own tile; a provider two offices give is asked of neither."""
        reg = os.path.join(TMP, "registry-linked")
        os.makedirs(reg, exist_ok=True)

        def remote(office, app, alias):
            with open(os.path.join(reg, "remote.%s.%s.json" % (office, alias)), "w", encoding="utf-8") as f:
                json.dump({"app": app, "alias": alias, "port": 8973, "link_port": 9004,
                           "module": {"kind": "external", "host": "%s.%s" % (alias, office)}, "remote": {"office": office}}, f)
        with open(os.path.join(reg, "office.apps.json"), "w", encoding="utf-8") as f:
            json.dump({"apps": [{"app": "meet-zoom", "service": "meet-zoom", "port": 8992}]}, f)
        remote("hp-laptop", "meet-telegram", "meet-telegram")
        remote("hp-laptop", "meet-zoom", "meet-zoom")               # ours runs here: never replaced by a linked one
        remote("hp-laptop", "meet-zoom", "zoom-desktop")            # a second tile of a linked app: not its provider
        remote("hp-laptop", "meet-x", "meet-x")
        remote("macbook", "meet-x", "meet-x")                       # two offices give it: neither is guessed
        remote("hp-laptop", "domain-internic", "domain-internic")   # not a meeting provider
        server.PROVIDER_REGISTRY = reg
        server._providers_cache.update(at=0.0, found={})
        self.assertEqual(server.providers(), {"zoom": "http://meet-zoom:8992",
                                              "telegram": "http://meet-telegram.hp-laptop:9004"})

    def test_taken_tells_the_provider_where_the_meeting_is(self):
        """DGO-2118: the group is answered with the meeting's page — meet knows its own console, the provider does not."""
        was = server.CONSOLE_URL
        server.CONSOLE_URL = "https://console.example.test"
        try:
            code, body, _ = self.ask({"op": "taken", "provider": "zoom", "id": "r1", "session": "telegram-abc",
                                      "file": "telegram-261210-0915_2026-12-10-09-15-00.mp4"})
            self.assertEqual((code, json.loads(body)["state"]), (200, "taken"))
            code, body, _ = self.ask({"op": "taken", "provider": "zoom", "id": "r1", "session": "s", "file": "../odd.mp4"})
        finally:
            server.CONSOLE_URL = was
        self.assertEqual(Provider.told, [
            ("/v1/outbox/r1/taken", {"session": "telegram-abc", "file": "telegram-261210-0915_2026-12-10-09-15-00.mp4",
                                     "room": "telegram-261210-0915",
                                     "link": "https://console.example.test/a/meet/flow/telegram-261210-0915/"}),
            ("/v1/outbox/r1/taken", {"session": "s", "file": "../odd.mp4"})])   # not the tool's name: no link is made up

    def test_a_recreated_recorder_is_let_in_at_once(self):
        server.RECORDER_PEERS = ["192.0.2.7"]                     # the recorder as it was: another address
        server._recorder_cache.update(at=0.0, ips=set())
        self.assertEqual(self.ask({"op": "list"})[0], 403)       # …and that answer is now in the cache
        server.RECORDER_PEERS = ["localhost"]                     # recreated: its name answers with a new address
        self.assertEqual(self.ask({"op": "list"})[0], 200, "looked again at once, not 30 s later")

    def test_nobody_but_the_recorder_with_its_secret(self):
        self.assertEqual(self.ask({"op": "list"}, secret="another-secret")[0], 401)
        server.RECORDER_PEERS = ["192.0.2.7"]                     # the recorder is another container: we are not it
        server._recorder_cache.update(at=0.0, ips=set())
        self.assertEqual(self.ask({"op": "list"})[0], 403)
        server.RECORDER_PEERS, server.RECORDER_SECRET = ["localhost"], ""
        server._recorder_cache.update(at=0.0, ips=set())
        self.assertEqual(self.ask({"op": "list"})[0], 503, "no secret set: the door is shut")


if __name__ == "__main__":
    unittest.main(verbosity=1)
