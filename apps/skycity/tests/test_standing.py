"""What is so now with an app's things (standing.py, DGO-4674): asked only when somebody asks, once for all, and an old word is no word."""
import json
import os
import re
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import standing  # noqa: E402
from giving import now  # noqa: E402

IDS = re.compile(r"[A-Za-z0-9:._-]{1,60}")


class Answer:
    def __init__(self, raw): self.raw = raw
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return self.raw[:n]


class Giving:
    def __init__(self): self.known, self.base = {"pcs": ({"now": "/.well-known/now.json"}, 0, ""), "none": ({"floor": [1]}, 0, ""), "asleep": ({}, 0, "")}, {"pcs": "http://pcs", "none": "http://none"}


def settle(s):
    for _ in range(200):
        if not s.busy:
            return
        time.sleep(0.01)


class Now(unittest.TestCase):
    def test_only_an_address_in_the_app_is_one(self):
        w = {"schema": "world.v1"}
        self.assertEqual([now({**w, "now": v}) for v in ("/.well-known/now.json", "http://else/x", 3, None, "/a b", "/api/now", "/.well-known/../api/now")], ["/.well-known/now.json", "", "", "", "", "", ""], "it is asked where a question starts no app that sleeps")
        self.assertEqual(now({"now": "/x"}), "")

    def test_a_word_is_a_light_and_a_line_and_the_rest_is_left_out(self):
        got = standing.words(json.dumps({"now": {"pc-a": {"s": "ok", "he": " עובד\n היטב "}, "pc-b": {"s": "burning", "he": "x"}, "pc c": {"s": "ok", "he": "x"}, "pc-d": {"s": "off", "he": ""}, "pc-e": 4, "pc-f": {"s": "look", "he": "מלא", "en": "full", "href": "javascript:1"}}}).encode(), IDS)
        self.assertEqual(got, {"pc-a": {"s": "ok", "he": "עובד היטב", "en": "עובד היטב"}, "pc-f": {"s": "look", "he": "מלא", "en": "full"}})
        self.assertEqual([standing.words(r, IDS) for r in (b"", b"[]", b"{}", b'{"now":[]}', b'{"now":null}', b"<!doctype html>", b"[" * 5000)], [{}] * 7)

    def test_who_has_no_word_is_said_so_and_never_asked(self):
        asked = []
        s = standing.Standing(Giving(), lambda *a, **k: asked.append(a), IDS)
        self.assertEqual([s.of("none"), s.of("stranger"), s.of("asleep")], [None, {}, {}], "an app that was not heard yet is asked again")
        self.assertEqual(asked, [])

    def test_many_who_stand_there_are_one_question_and_nobody_waits(self):
        gate, asked = threading.Event(), []

        def slow(req, timeout=0):
            asked.append(req.full_url)
            gate.wait(5)
            return Answer(b'{"now":{"pc-a":{"s":"ok","he":"x"}}}')
        s = standing.Standing(Giving(), slow, IDS)
        t = time.monotonic()
        self.assertEqual([s.of("pcs") for _ in range(20)], [{}] * 20)
        self.assertLess(time.monotonic() - t, 1)
        gate.set()
        settle(s)
        self.assertEqual((s.of("pcs"), asked), ({"pc-a": {"s": "ok", "he": "x", "en": "x"}}, ["http://pcs/.well-known/now.json"]))

    def test_an_app_that_went_away_has_no_word(self):
        said = [Answer(b'{"now":{"pc-a":{"s":"ok","he":"x"}}}')]

        def once(req, timeout=0):
            if said:
                return said.pop()
            raise OSError("gone")
        s, at = standing.Standing(Giving(), once, IDS), [1000.0]
        with mock.patch("standing.time.monotonic", lambda: at[0]):
            s.of("pcs")
            settle(s)
            self.assertEqual(len(s.of("pcs")), 1)
            at[0] += 60
            self.assertEqual(len(s.of("pcs")), 1, "a minute's silence is no news")
            settle(s)
            at[0] += 90
            self.assertEqual(s.of("pcs"), {}, "an old word is a lie")


if __name__ == "__main__":
    unittest.main()
