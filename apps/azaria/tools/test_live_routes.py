#!/usr/bin/env python3
"""test_live_routes — live_routes.py asks each different route once, and only a word that came is a route that answers.

    python3 apps/azaria/tools/test_live_routes.py

The script it runs in Azaria's container is run here by node against a stand-in for her door. Standard library and node.
"""
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_routes  # noqa: E402

OPUS = {"engine": "claude", "app": "claude-code", "model": "opus"}


class Door(http.server.BaseHTTPRequestHandler):
    faces, stream, asked = {}, "", []

    def answer(self, body, kind="application/json", code=200):
        self.send_response(code)
        self.send_header("content-type", kind)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        self.answer(json.dumps({"/v1/faces": Door.faces, "/v1/opening": {"providers": ["claude", "deepseek-official"]},
                                "/v1/health": {"ok": True}}[self.path]))

    def do_POST(self):
        Door.asked.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
        self.answer(Door.stream, "text/event-stream")

    def log_message(self, *a):
        pass


@unittest.skipUnless(shutil.which("node"), "no node here")
class LiveRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Door)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def run_it(self, faces, stream):
        Door.faces, Door.stream, Door.asked = faces, stream, []
        env = {k: v for k, v in os.environ.items() if k != "AGENT_TOKEN_FILE"}
        r = subprocess.run(["node", "-e", live_routes.ASK], capture_output=True, text=True, timeout=120,
                           env={**env, "LIVE_ROUTES_BASE": f"http://127.0.0.1:{self.srv.server_port}"})
        return live_routes.judge(json.loads(r.stdout.strip().splitlines()[-1]))

    def test_one_question_for_a_route_many_faces_share(self):
        rc, lines = self.run_it({"default": OPUS, "chat": {**OPUS, "follow": True}, "press": {**OPUS, "effort": "low"},
                                 "live": {"engine": "azaria", "provider": "deepseek-official", "model": "flash"}},
                                'event: delta\ndata: {"text":"ready"}\n\nevent: end\ndata: {}\n\n')
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted((a["provider"], a["model"]) for a in Door.asked), [("claude", "opus"), ("deepseek-official", "flash")])
        self.assertTrue(any(line.startswith("ok   default, chat, press: claude-code/opus") for line in lines), lines)
        self.assertEqual(lines[-1], "2 route(s) answered")

    def test_a_refusal_and_a_silence_are_failures_with_their_reason(self):
        for stream, why in (('event: error\ndata: {"message":"no balance"}\n\n', "no balance"),
                            ("event: end\ndata: {}\n\n", "no word came")):
            rc, lines = self.run_it({"default": OPUS}, stream)
            self.assertEqual(rc, 1)
            self.assertIn(why, lines[0])
            self.assertTrue(lines[0].startswith("FAIL default: claude-code/opus"))

    def test_a_route_with_no_opening_is_asked_nothing_and_that_is_said(self):
        rc, lines = self.run_it({"default": {"engine": "azaria", "provider": "zai", "model": "glm"}}, "")
        self.assertEqual((rc, Door.asked), (0, []))
        self.assertIn("no word asked", lines[0])

    def test_nobody_asked_is_no_pass(self):
        self.assertEqual(self.run_it({}, "")[0], 1)
        self.assertEqual(live_routes.judge({"error": "HTTP 401"})[0], 1)


if __name__ == "__main__":
    unittest.main()
