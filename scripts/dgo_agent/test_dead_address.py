#!/usr/bin/env python3
"""test_dead_address — an address the client remembers and that no longer accepts a connection is given up, and the
office's declared agent is asked instead; a request that may have arrived is never sent a second time (DGO-3933).

EXW, 2026-12-22: its cache held an address on a link that was gone since November. A connection there is neither refused
nor accepted, so every `dgo azaria` command waited out its whole timeout, and the next one asked the same address again.

    python3 scripts/dgo_agent/test_dead_address.py

Python 3.9, standard library only; loopback only; XDG_CONFIG_HOME is a temporary folder.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
for name in [n for n in os.environ if n.endswith(("_AGENT_URL", "_AGENT_TOKEN"))]:   # by either name the client reads
    del os.environ[name]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import client  # noqa: E402


class DeadDoor:
    """A port whose queue is full: the kernel drops the next connection's SYN, as an address nobody holds does."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)          # not 0: macOS reads that as «as many as the system allows»
        self.url = f"http://127.0.0.1:{self.srv.getsockname()[1]}"
        self.held = []
        for _ in range(8):
            c = socket.socket()
            c.setblocking(False)
            with contextlib.suppress(BlockingIOError):
                c.connect(self.srv.getsockname())
            self.held.append(c)
        time.sleep(.2)

    def close(self):
        for c in (*self.held, self.srv):
            c.close()


class Agent(ThreadingHTTPServer):
    """The declared agent. `silent`: it takes the request and does not answer it."""
    daemon_threads = True

    def __init__(self, silent=False, sends_to=""):
        got = self.got = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self):
                self.rfile.read(int(self.headers.get("content-length") or 0))
                got.append((self.command, self.path, self.headers.get("authorization")))
                if silent:
                    time.sleep(8)
                    return
                if sends_to:
                    self.send_response(303)
                    self.send_header("location", sends_to + self.path)
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                out = b'{"ok":true,"sessions":[]}'
                self.send_response(200)
                self.send_header("content-length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = answer
        super().__init__(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server_address[1]}"
        threading.Thread(target=self.serve_forever, daemon=True).start()


class DeadAddress(unittest.TestCase):
    def setUp(self):
        self.saved = (client.provider, client.obtain_token, client.CONNECT_S)
        self.agent, self.dead = Agent(), DeadDoor()
        client.provider = lambda office="", app="": {"app": "bina-ds", "url": self.agent.url}
        client.obtain_token = lambda prov: "fresh"
        client.CONNECT_S = 1.0
        self.remember(self.dead.url)

    def tearDown(self):
        client.provider, client.obtain_token, client.CONNECT_S = self.saved
        self.agent.shutdown()
        self.agent.server_close()
        self.dead.close()

    def remember(self, url):
        client.save_config({client.repo_key(): {"url": url, "token": "old"}})

    def run_quiet(self, call):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return call(), err.getvalue()

    def test_the_declared_agent_is_asked_and_remembered(self):
        c = client.Client(timeout=20)
        self.assertEqual(c.url, self.dead.url)
        t0 = time.time()
        sessions, err = self.run_quiet(c.sessions)
        self.assertEqual(sessions, [])
        self.assertLess(time.time() - t0, 10, "it waited out the whole timeout")
        self.assertIn(f"this office's agent is at {self.agent.url} now", err)
        self.assertEqual(self.agent.got, [("GET", "/v1/sessions", "Bearer fresh")])
        self.assertEqual(json.loads(client.CONFIG_PATH.read_text())[client.repo_key()]["url"], self.agent.url)

    def test_a_message_whose_connection_never_opened_is_sent_once(self):
        self.run_quiet(lambda: client.Client(timeout=20).call("POST", "/v1/sessions/x/messages", {"text": "now"}))
        self.assertEqual([m for m, _, _ in self.agent.got], ["POST"])

    def test_a_message_that_was_taken_and_not_answered_is_not_sent_again(self):
        silent = Agent(silent=True)
        try:
            self.remember(silent.url)
            c = client.Client(timeout=4)
            with self.assertRaises(client.AgentError) as e:
                self.run_quiet(lambda: c.call("POST", "/v1/sessions/x/messages", {"text": "now"}))
            self.assertIn("no answer from", e.exception.message)
            self.assertEqual((len(silent.got), self.agent.got), (1, []))
        finally:
            silent.shutdown()
            silent.server_close()

    def test_a_message_cut_while_it_was_being_sent_is_not_sent_again(self):
        # the connection opened and the far side stopped reading: urllib reports it exactly as a connection that timed
        # out, and part of the message is there
        door = socket.socket()
        door.bind(("127.0.0.1", 0))
        door.listen(5)
        try:
            self.remember(f"http://127.0.0.1:{door.getsockname()[1]}")
            c = client.Client(timeout=2)
            with self.assertRaises(client.AgentError):
                self.run_quiet(lambda: c.call("POST", "/v1/sessions/x/upload", raw=b"x" * (20 << 20)))
            self.assertEqual((self.agent.got, c.reached), ([], True))
        finally:
            door.close()

    def test_a_message_that_was_taken_and_redirected_to_a_dead_address_is_not_sent_again(self):
        taker = Agent(sends_to=self.dead.url)
        try:
            self.remember(taker.url)
            with self.assertRaises(client.AgentError):
                self.run_quiet(lambda: client.Client(timeout=20).call("POST", "/v1/sessions/x/messages", {"text": "now"}))
            self.assertEqual((len(taker.got), self.agent.got), (1, []))
        finally:
            taker.shutdown()
            taker.server_close()

    def test_no_route_is_a_connection_that_never_opened(self):
        real = client.http.client.HTTPConnection.connect
        gone = self.dead.srv.getsockname()[1]

        def connect(conn):
            if conn.port == gone:
                raise OSError(101, "Network is unreachable")
            return real(conn)
        client.http.client.HTTPConnection.connect = connect
        try:
            self.run_quiet(client.Client(timeout=20).sessions)
        finally:
            client.http.client.HTTPConnection.connect = real
        self.assertEqual([m for m, _, _ in self.agent.got], ["GET"])

    def test_an_answer_may_take_longer_than_a_connection(self):
        client.CONNECT_S, slow = .5, Agent(silent=True)     # it answers nothing for 8 s: past CONNECT_S and the run's 2 s
        try:
            self.remember(slow.url)
            t0 = time.time()
            with self.assertRaises(client.AgentError):
                self.run_quiet(lambda: client.Client(timeout=2).call("GET", "/v1/sessions"))
            self.assertGreater(time.time() - t0, 1.8, "the answer was cut short at the connection's limit")
        finally:
            slow.shutdown()
            slow.server_close()

    def test_an_address_that_was_named_is_kept(self):
        with self.assertRaises(client.AgentError) as e:
            self.run_quiet(client.Client(url=self.dead.url, token="t", timeout=5).sessions)
        self.assertIn(self.dead.url, e.exception.message)
        self.assertEqual(self.agent.got, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
