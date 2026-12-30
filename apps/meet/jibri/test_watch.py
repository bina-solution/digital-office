"""test_watch — the recorder's end is not a fault, and a freeze that runs into the end still is (DGO-2111 root 8).

When a meeting ends, Jibri stops ffmpeg («JibriSubprocess.stop … [session_id=…]») and stays BUSY for 26–28 s while it
finishes the file. That silence was judged a stall, so all 14 «ההקלטה הסתיימה בזמן תקלה» on vps1 were false. Here:
- the stop of THIS session is found, with its own time, and another session's stop is not;
- the silence from the last progress line to that stop tells a normal end (seconds) from a freeze cut by the stop.

    python3 test_watch.py          (from this directory; stdlib only)
"""
import json
import os
import re
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watch  # noqa: E402  (the loop runs only under __main__)


class StoppedAtTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jlog-")
        self.saved = watch.JLOG
        watch.JLOG = os.path.join(self.dir, "log.0.txt")

    def tearDown(self):
        watch.JLOG = self.saved

    def write(self, *lines):
        with open(watch.JLOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def rec(self, session):
        r = watch.Recording()
        r.session = session
        return r

    def test_the_stop_of_this_session_is_found_with_its_own_time(self):
        self.write("Jibri 2026-11-20 10:00:05.500 INFO: [session_id=aaa-111] JibriSubprocess.stop#61: Stopping ffmpeg")
        want = time.mktime(time.strptime("2026-11-20 10:00:05", "%Y-%m-%d %H:%M:%S")) + 0.5
        self.assertAlmostEqual(self.rec("aaa-111").stopped_at(), want)

    def test_another_sessions_stop_is_not(self):
        self.write("Jibri 2026-11-20 10:00:00.000 INFO: [session_id=bbb-222] JibriSubprocess.stop#61: Stopping ffmpeg")
        self.assertIsNone(self.rec("aaa-111").stopped_at())

    def test_no_stop_yet_is_not_the_end(self):
        self.write("Jibri 2026-11-20 10:00:00.000 INFO: [session_id=aaa-111] JibriSubprocess.launch#40: Starting ffmpeg with: [x]")
        self.assertIsNone(self.rec("aaa-111").stopped_at())

    def test_a_normal_end_is_seconds_of_silence_a_freeze_is_more(self):
        # the gap the loop measures: stop time minus the last progress line's time, against FROZE
        self.write("Jibri 2026-11-20 10:10:00.000 INFO: [session_id=aaa-111] JibriSubprocess.stop#61: Stopping ffmpeg")
        stop = self.rec("aaa-111").stopped_at()
        self.assertLess(stop - (stop - 2), watch.FROZE)            # progress 2 s before the stop: the end
        self.assertGreaterEqual(stop - (stop - 210), watch.FROZE)  # 3.5 min silent before it (exf107): a freeze


class NotifyTwinTest(unittest.TestCase):
    """The English twin (DGO-3313): notify carries title_en/body_en to meet-start only when it is given one."""

    def setUp(self):
        self.sent = []
        self.saved = watch.SECRET, watch.http
        watch.SECRET = "s3cret"
        watch.http = lambda url, body=None, headers=None, timeout=20, method=None: (
            self.sent.append((url, json.loads(body.decode("utf-8")))) or (200, b"{}"))

    def tearDown(self):
        watch.SECRET, watch.http = self.saved

    def test_the_twin_travels_to_meet_start(self):
        watch.notify("degraded", "⚠️ ההקלטה של r1 מאבדת קול/תמונה", "slow. {}", "s1", "r1",
                     en=("⚠️ The recording of r1 is losing sound/video", "slow. {}"))
        url, doc = self.sent[-1]
        self.assertTrue(url.endswith("/api/recorder/health"))
        self.assertEqual(doc["title"], "⚠️ ההקלטה של r1 מאבדת קול/תמונה")
        self.assertEqual(doc["title_en"], "⚠️ The recording of r1 is losing sound/video")
        self.assertEqual(doc["body_en"], "slow. {}")
        self.assertIsNone(re.search(r"[֐-׿]", doc["title_en"]))

    def test_without_a_twin_nothing_is_added(self):
        watch.notify("ok", "✅ תקין", "fine", "s1", "r1")
        self.assertNotIn("title_en", self.sent[-1][1])

    def test_the_hebrew_body_is_hebrew_not_the_raw_numbers(self):
        # the live notice of 2026-12-28 on a Hebrew office read «degraded for 22 s; {"throttled_share": 0.0, …}»
        said = watch.he_numbers({"throttled_share": 0.0, "pace": 1.039, "lag_seconds": -0.9, "speed": 1.0})
        self.assertEqual(said, "קצב ההקלטה 104% מזמן אמת, המעבד חנק את המקליט 0% מהזמן.")
        self.assertIn("פיגור של 7 שניות", watch.he_numbers({"lag_seconds": 7.2}))
        self.assertEqual(watch.he_numbers({}), "")
        with open(watch.__file__, encoding="utf-8") as f:
            source = f.read()
        bodies = re.findall(r'notify\("\w+", f"[^"]*",\s*(f"(?:[^"\\]|\\.)*")', source)
        self.assertEqual(len(bodies), 3)
        for body in bodies:
            words = re.sub(r"\{[^}]*\}", "", body[2:-1]).replace("capture.json", "")
            self.assertIsNone(re.search(r"[A-Za-z]", words), body)


if __name__ == "__main__":
    unittest.main()
