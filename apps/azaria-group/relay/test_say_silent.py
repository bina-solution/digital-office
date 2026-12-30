#!/usr/bin/env python3
"""--silent reaches every send — a file's and a picture's too (DGO-3707):
    python3 apps/azaria-group/relay/test_say_silent.py
Found 2026-12-18, inside Shabbat, on the way to sending a video (DGO-3693): `--silent` was read in ONE place, the
text path's `msg["disable_notification"] = True`. `post_file` (sendVideo / sendPhoto / sendDocument) never took it, so
a file sent «silently» passed the hook's Shabbat guard — which prints «his phone does not ring» — and rang it.
Dry: Telegram is a function that writes down the request it was handed."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)

import say_group      # noqa: E402

GROUP = "-100123"
FLAG = b'name="disable_notification"\r\n\r\ntrue\r\n'


class Answer:
    def __init__(self, result):
        self.body = json.dumps({"ok": True, "result": result}).encode("utf-8")

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="say-silent-")
        self.video = os.path.join(self.dir, "reel.mp4")
        with open(self.video, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
        self.picture = os.path.join(self.dir, "shot.png")
        with open(self.picture, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TheUpload(Files):
    """post_file itself: what Telegram is handed."""

    def setUp(self):
        super().setUp()
        self.sent = []
        self.saved = say_group.urllib.request.urlopen

        def telegram(req, timeout=None):
            self.sent.append(req)
            return Answer({"message_id": 77, "chat": {"id": int(GROUP)}})
        say_group.urllib.request.urlopen = telegram

    def tearDown(self):
        say_group.urllib.request.urlopen = self.saved
        super().tearDown()

    def test_a_silent_video_carries_the_flag(self):
        res = say_group.post_file("TOKEN", GROUP, self.video, "כיתוב", "5984", silent=True)
        self.assertEqual(res.get("message_id"), 77)
        self.assertTrue(self.sent[-1].full_url.endswith("/sendVideo"), self.sent[-1].full_url)
        self.assertIn(FLAG, self.sent[-1].data)
        self.assertIn(b'name="reply_parameters"', self.sent[-1].data)      # the reply is still a reply

    def test_a_silent_picture_and_a_silent_document_carry_it_too(self):
        say_group.post_file("TOKEN", GROUP, self.picture, "", "", silent=True)
        self.assertIn(FLAG, self.sent[-1].data)
        other = os.path.join(self.dir, "notes.txt")
        with open(other, "w", encoding="utf-8") as f:
            f.write("x")
        say_group.post_file("TOKEN", GROUP, other, "", "", silent=True)
        self.assertTrue(self.sent[-1].full_url.endswith("/sendDocument"), self.sent[-1].full_url)
        self.assertIn(FLAG, self.sent[-1].data)

    def test_an_upload_that_is_not_silent_rings_as_before(self):
        say_group.post_file("TOKEN", GROUP, self.video, "כיתוב", "5984")
        self.assertNotIn(b"disable_notification", self.sent[-1].data)


class TheVerb(Files):
    """The verb's two upload calls — `--attach`, and a picture written in the text — hand --silent on."""

    def setUp(self):
        super().setUp()
        self.calls = []
        self.saved = {n: getattr(say_group, n) for n in
                      ("post_file", "bot_token", "with_cost", "remember_session", "said_on_stream")}

        def post_file(tok, chat, path, caption, for_msg="", silent=False):
            self.calls.append({"path": path, "for": for_msg, "silent": silent})
            return {"message_id": 78, "chat": {"id": int(GROUP)}}
        say_group.post_file = post_file
        say_group.bot_token = lambda label: "TOKEN"
        say_group.with_cost = lambda text, chat, for_msg, limit: text
        say_group.remember_session = lambda *a, **k: None
        say_group.said_on_stream = lambda *a, **k: None

    def tearDown(self):
        for n, f in self.saved.items():
            setattr(say_group, n, f)
        super().tearDown()

    def say(self, *words):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = say_group.main(["say_group.py", "--chat-id", GROUP, "--again", "--links-unchecked", *words])
        return rc, out.getvalue()

    def test_attach_silent(self):
        rc, out = self.say("--attach", self.video, "--for", "5984", "--silent", "--quiet", "הסרטון")
        self.assertEqual((rc, out.strip()), (0, "78"))
        self.assertEqual(self.calls, [{"path": self.video, "for": "5984", "silent": True}])

    def test_attach_that_is_not_silent(self):
        self.say("--attach", self.video, "--for", "5984", "--quiet", "הסרטון")
        self.assertEqual([c["silent"] for c in self.calls], [False])

    def test_two_files_are_refused_and_nothing_is_sent(self):
        with self.assertRaises(SystemExit) as said:
            self.say("--attach", self.picture, "--attach", self.video, "--for", "5984", "הסרטון")
        self.assertIn("one --attach a message", str(said.exception))
        self.assertEqual(self.calls, [])

    def test_a_picture_in_the_text_silent(self):
        rc, _ = self.say("--silent", "![המסך](%s)" % self.picture)
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [{"path": self.picture, "for": "", "silent": True}])


if __name__ == "__main__":
    unittest.main(verbosity=1)
