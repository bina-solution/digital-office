#!/usr/bin/env python3
"""The English twin (DGO-3313): meet-start's notices carry `title_en`/`body_en` beside the Hebrew — its own (`say`,
the meeting watch's problems) and the recorder's, which watch.py sends to /api/recorder/health and `notify` forwards.
The Hebrew is unchanged; a notice without a twin still goes out without one.
Run: python3 test_notice_twin.py (or pytest). Needs nothing but server.py.
"""
import json
import os
import pathlib
import re
import sys
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("MEET_JWT_SECRET", "test-secret-" + "x" * 32)
os.environ.setdefault("MEET_HOST", "meet.example.test")
sys.path.insert(0, str(HERE))
import server  # noqa: E402

HEBREW = re.compile(r"[֐-׿]")


class _Answer:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b"{}"


class Posted:
    """urlopen that keeps every JSON body it is given."""
    def __init__(self):
        self.bodies = []

    def __call__(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode("utf-8")))
        return _Answer()


class SayTwin(unittest.TestCase):
    def setUp(self):
        self.posted = Posted()
        for p in (mock.patch.object(server, "NOTIFY_URL", "http://notices.test"),
                  mock.patch.object(server.urllib.request, "urlopen", self.posted)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_twin_is_sent_beside_the_hebrew(self):
        server.say("warning", "k1", "⚠️ גשר הווידאו לא עונה", "אין קול ותמונה.",
                   en=("⚠️ The video bridge is not answering", "No sound or picture."))
        got = self.posted.bodies[-1]
        self.assertEqual(got["title"], "⚠️ גשר הווידאו לא עונה")
        self.assertEqual(got["title_en"], "⚠️ The video bridge is not answering")
        self.assertEqual(got["body_en"], "No sound or picture.")
        self.assertNotRegex(got["title_en"], HEBREW)

    def test_an_old_caller_without_a_twin_still_posts(self):
        server.say("info", "k2", "חזר לתקין", "גוף")
        got = self.posted.bodies[-1]
        self.assertEqual(got["title"], "חזר לתקין")
        self.assertNotIn("title_en", got)
        self.assertNotIn("body_en", got)

    def test_the_recorders_twin_is_forwarded(self):
        code, _ = server.MachineDoor.notify(None, {
            "state": "degraded", "title": "⚠️ ההקלטה של r1 מאבדת קול/תמונה", "body": "slow. {}",
            "title_en": "⚠️ The recording of r1 is losing sound/video", "body_en": "slow. {}",
            "session": "s1", "room": "r1"})
        self.assertEqual(code, 201)
        got = self.posted.bodies[-1]
        self.assertEqual(got["source"], "meet-recorder")
        self.assertEqual(got["title"], "⚠️ ההקלטה של r1 מאבדת קול/תמונה")
        self.assertEqual(got["title_en"], "⚠️ The recording of r1 is losing sound/video")
        self.assertEqual(got["body_en"], "slow. {}")
        self.assertNotRegex(got["title_en"], HEBREW)

    def test_a_recorder_post_without_a_twin_is_forwarded_without_one(self):
        server.MachineDoor.notify(None, {"state": "ok", "title": "✅ תקין", "body": "", "session": "s1", "room": "r1"})
        self.assertNotIn("title_en", self.posted.bodies[-1])


class ProblemsTwin(unittest.TestCase):
    """Every problem the watch finds carries an English twin, with no Hebrew letter in its title."""

    def test_every_problem_has_an_english_twin(self):
        rooms = [{"room": "exf1", "node": "n1", "people": 2, "hosts": 1, "since": time.time() - 600,
                  "recording": "off", "captions": {"דני": "on"}}]

        def door(path, body=None):
            if path == "/rooms":
                return rooms
            raise OSError("no")

        def refuse(*a, **k):
            raise OSError("down")
        with mock.patch.object(server, "captions_door", door), \
                mock.patch.object(server, "get_json", refuse), \
                mock.patch.object(server.urllib.request, "urlopen", refuse), \
                mock.patch.object(server, "AUTO_RECORD", True), \
                mock.patch.object(server, "machine_now",
                                  lambda: {"mem_mb": 100, "mem_pressure": 40.0, "swap_used_mb": 900,
                                           "disk_free_gb": 2.0, "disk_free_pct": 3.0}):
            problems = server.meeting_problems(time.time())
        self.assertTrue({"service:jicofo", "service:jvb", "server:memory", "server:swap", "server:disk"} <= set(problems))
        unrecorded = [k for k in problems if k.startswith("unrecorded:")]
        self.assertEqual(len(unrecorded), 1)
        for key, (level, title, body, node, (title_en, body_en)) in problems.items():
            self.assertRegex(title, HEBREW, key)                    # the Hebrew is still the Hebrew
            self.assertNotRegex(title_en, HEBREW, key)
            self.assertTrue(body_en.strip(), key)
        self.assertIn("is not being recorded", problems[unrecorded[0]][4][0])
        self.assertIn("דני", problems[unrecorded[0]][4][1])          # a name stays a name


class WatchTwin(unittest.TestCase):
    """One pass that opens an unrecorded room's notice, one that ends it: the English title is rewritten as the Hebrew is."""

    def test_open_then_ended_carries_the_rewritten_twin(self):
        key = "unrecorded:n1:1"
        problem = ("warning", "⚠️ הפגישה «exf1» לא מוקלטת", "ההקלטה לא התחילה. עוד", "n1",
                   ("⚠️ Meeting «exf1» is not being recorded", "The recording did not start. More"))
        passes = [{key: problem}, {}]
        said = []

        class Stop(Exception):
            pass

        def sleep(_):
            if not passes:
                raise Stop()
        saved = {k: dict(v) for k, v in server._watch.items()}
        server._watch["since"][key] = time.time() - 60
        try:
            with mock.patch.object(server, "meeting_problems", lambda now: passes.pop(0) if passes else {}), \
                    mock.patch.object(server, "say", lambda *a, **k: said.append((a, k))), \
                    mock.patch.object(server, "tell_recording_holes", lambda now: None), \
                    mock.patch.object(server, "RECORDER_SECRET", ""), \
                    mock.patch.object(server.time, "sleep", sleep):
                with self.assertRaises(Stop):
                    server.watch_meetings()
        finally:
            for k, v in saved.items():
                server._watch[k] = v
        self.assertEqual(len(said), 2, said)
        (a1, k1), (a2, k2) = said
        self.assertEqual(k1["en"], problem[4])
        self.assertEqual(a2[2], "⚠️ הפגישה «exf1» הסתיימה בלי הקלטה")
        self.assertEqual(k2["en"][0], "⚠️ Meeting «exf1» ended without a recording")
        self.assertEqual(k2["en"][1], "The recording did not start. Its live transcript was sent to Plane.")
        self.assertNotRegex(k2["en"][0], HEBREW)


if __name__ == "__main__":
    unittest.main()
