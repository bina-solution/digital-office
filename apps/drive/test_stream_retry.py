#!/usr/bin/env python3
"""test_stream_retry — a READ the engine failed for a moment is asked once more; a write and a 4xx never are.

    python3 apps/drive/test_stream_retry.py        (requests: the drive's image has it)

On 2026-12-10 11:51 the owner opened a shared film on his phone and got a 502: the engine's storage answered 544
«the connection to the database timed out» (6.8 s, the HP's swap full), and the same link played three minutes later
(DGO-3095, his msg 4033). engines._stream now asks a GET once more on a 5xx or a lost connection.
"""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("DRIVE_REGISTRY_DIR", tempfile.mkdtemp(prefix="drive-retry-"))

import requests  # noqa: E402
import engines as E  # noqa: E402


class Fake:
    def __init__(self, status, error=False):
        self.status_code = status
        self.headers = {E.ERROR_HEADER: "1"} if error else {"Content-Type": "video/mp4"}
        self.closed = False

    def json(self):
        return {"error": "the connection to the database timed out", "status": self.status_code}

    def close(self):
        self.closed = True


class StreamRetry(unittest.TestCase):

    def setUp(self):
        self.calls, self.sent, self.slept = [], [], []
        self.keep = (E.requests.request, E.url, E.time.sleep)
        E.url = lambda eid: "http://engine"
        E.time.sleep = lambda s: self.slept.append(s)

    def tearDown(self):
        E.requests.request, E.url, E.time.sleep = self.keep

    def answers(self, *seq):
        seq = list(seq)

        def request(method, u, **kw):
            self.calls.append(method)
            self.sent.append(kw)
            a = seq.pop(0)
            if isinstance(a, Exception):
                raise a
            return a
        E.requests.request = request

    def test_a_read_the_storage_failed_once_is_asked_again_and_served(self):
        first = Fake(544, error=True)
        self.answers(first, Fake(200))
        status, _hdrs, _chunks = E._stream("local", "GET", "/v1/content", params={"id": "f1"},
                                           headers={"Range": "bytes=0-99"})
        self.assertEqual(status, 200)
        self.assertEqual(self.calls, ["GET", "GET"])
        self.assertTrue(first.closed, "the failed answer is closed before asking again")
        self.assertEqual(self.slept, [E.RETRY_READ_PAUSE_S])
        # the second ask is the same ask: its Range and its params both reach it
        self.assertEqual(self.sent[1]["headers"].get("Range"), "bytes=0-99")
        self.assertEqual(self.sent[1]["params"], {"id": "f1"})

    def test_a_read_that_timed_out_is_not_asked_again(self):
        # it has already cost the read timeout (600 s); a second would double a phone's wait (the second reader)
        self.answers(requests.ReadTimeout("slow"))
        with self.assertRaises(E.AdapterError):
            E._stream("local", "GET", "/v1/content")
        self.assertEqual(self.calls, ["GET"])
        self.assertEqual(self.slept, [])

    def test_a_read_that_fails_twice_is_the_error_after_the_second(self):
        self.answers(Fake(544, error=True), Fake(503, error=True))
        with self.assertRaises(E.AdapterError):
            E._stream("local", "GET", "/v1/content")
        self.assertEqual(self.calls, ["GET", "GET"])

    def test_a_lost_connection_on_a_read_is_asked_again(self):
        self.answers(requests.ConnectionError("reset"), Fake(206))
        status, _hdrs, _chunks = E._stream("local", "GET", "/v1/content")
        self.assertEqual(status, 206)

    def test_a_4xx_is_a_fact_about_the_request_and_never_asked_twice(self):
        self.answers(Fake(404, error=True))
        with self.assertRaises(E.AdapterError):
            E._stream("local", "GET", "/v1/content")
        self.assertEqual(self.calls, ["GET"])

    def test_a_write_is_never_asked_twice(self):
        self.answers(Fake(544, error=True))
        with self.assertRaises(E.AdapterError):
            E._stream("local", "POST", "/v1/upload")
        self.assertEqual(self.calls, ["POST"])


if __name__ == "__main__":
    unittest.main()
