#!/usr/bin/env python3
"""test_door_reason — a 502 the LINK answers (link-proxy.py's `X-Dgo-Door`) reaches the person as the link's answer and
its reason, never a bare «HTTP Error 502: Bad Gateway» (DGO-1127, AGENTS.md: the guard's message survives every hop).

    python3 scripts/dgo_agent/test_door_reason.py

Python 3.9, standard library only; a local HTTP server plays the link; XDG_CONFIG_HOME is a temporary folder.
"""
from __future__ import annotations

import http.server
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import client  # noqa: E402


class Link(http.server.BaseHTTPRequestHandler):
    door = "unreachable"

    def do_GET(self):  # noqa: N802 - HTTP handler API
        self.send_response(502)
        if self.door:
            self.send_header("X-Dgo-Door", self.door)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *_a):
        pass


class DoorReason(unittest.TestCase):
    def setUp(self):
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), Link)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        Link.door = "unreachable"

    def ask(self):
        c = client.Client(url=self.url, token="t" * 40)
        with self.assertRaises(client.AgentError) as caught:
            c.call("GET", "/v1/sessions")
        return caught.exception

    def test_the_links_502_says_the_link_and_its_reason(self):
        e = self.ask()
        self.assertIn("the link answered 502 «unreachable»", e.message)
        self.assertIn(self.url, e.message)
        self.assertNotIn("Bad Gateway", e.message)
        self.assertEqual(e.http, 502)

    def test_a_502_without_the_links_header_is_said_as_before(self):
        Link.door = ""
        self.assertIn("Bad Gateway", self.ask().message)


if __name__ == "__main__":
    unittest.main()
