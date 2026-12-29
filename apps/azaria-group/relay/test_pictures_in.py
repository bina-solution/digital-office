#!/usr/bin/env python3
"""His photo from the group enters Azaria's conversation as a PICTURE, not as a command to run (DGO-3651, msg 5797),
without redis, a door or Telegram:
    python3 apps/azaria-group/relay/test_pictures_in.py
The line still names each file by its `./dgo telegram media` command; a photo the relay itself named is fetched,
uploaded into the session as a picture (azaria.v1 `…/upload?type=image/…`) and sent with the message by its receipt.
Only for a session of Azaria's own engine; any failure — and a door that refuses the picture — leaves the message
delivered exactly as it was. A command a member TYPED is never fetched (the second reader)."""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import relay_group   # noqa: E402

SID = "session-0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"
PHOTO = {"chat_id": -1001, "message_id": 5797, "media": {"kind": "photo", "size": 47240}}


def line_of(data, words="תסתכל על זה"):
    """The line the relay builds for his message — media_line names its file (and so lets it go in as a picture)."""
    return "TG: Owner 01:26 UTC msg %s %s %s" % (data["message_id"], words, relay_group.media_line(data))


class Resp:
    def __init__(self, status=202, body=b"{}"):
        self.status, self.body = status, body

    def read(self, *a):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class PicturesIn(unittest.TestCase):
    def setUp(self):
        relay_group._NAMED.clear()
        relay_group._RECENT.clear()

    def send(self, session, text, fetch, refuse_pictures=False):
        """tell_agent with a fake door: every request it made (url, body) and its receipt. `refuse_pictures`: the door
        answers a message that carries files as the harness does for a model that sees none."""
        calls = []

        def urlopen(req, timeout=None):
            calls.append((req.full_url, req.data))
            if "/upload?" in req.full_url:
                return Resp(201, json.dumps({"receipt": "rcpt-%d" % len(calls)}).encode())
            if refuse_pictures and b'"files"' in (req.data or b""):
                raise urllib.error.HTTPError(req.full_url, 400, "x", {}, io.BytesIO(json.dumps(
                    {"error": 'Model "deepseek-v4-pro" does not support image input.', "code": "session/attachment-invalid"}).encode()))
            return Resp(202)
        with mock.patch.object(relay_group.urllib.request, "urlopen", urlopen), \
                mock.patch.object(relay_group, "agent_token", lambda path, service="": "t"), \
                mock.patch.object(relay_group, "fetch_picture", fetch), \
                mock.patch.object(relay_group.time, "sleep", lambda s: None):
            relay_group.tell_agent(session, text, "/nonexistent", group=True)      # a refusal raises
            return "HTTP 202", calls

    def test_his_photo_goes_in_as_a_picture_with_the_message(self):
        line = line_of(PHOTO)
        got, calls = self.send(SID, line, lambda chat, msg: (b"\xff\xd8\xffjpeg", "image/jpeg", "telegram-%s-%s.jpg" % (chat, msg)))
        self.assertEqual(got, "HTTP 202")
        up, sent = calls
        self.assertIn("/v1/sessions/%s/upload?" % SID, up[0])
        self.assertIn("type=image%2Fjpeg", up[0])
        self.assertEqual(up[1], b"\xff\xd8\xffjpeg")
        body = json.loads(sent[1])
        self.assertEqual(body["files"], [{"receipt": "rcpt-1"}])
        self.assertTrue(body["text"].startswith(line), "his line is kept as it was (the command still saves the file)")
        self.assertIn("the picture above is IN this message as a picture", body["text"])

    def test_an_album_is_every_picture_once(self):
        album = {"chat_id": -1001, "message_id": 10, "media": {"kind": "photo"},
                 "album": [{"message_id": 10, "media": {"kind": "photo"}}, {"message_id": 11, "media": {"kind": "photo"}}]}
        got, calls = self.send(SID, line_of(album) + " ./dgo telegram media -1001 10",
                               lambda chat, msg: (b"x" + msg.encode(), "image/jpeg", msg + ".jpg"))
        ups = [c for c in calls if "/upload?" in c[0]]
        self.assertEqual([u[1] for u in ups], [b"x10", b"x11"])
        self.assertEqual(json.loads(calls[-1][1])["files"], [{"receipt": "rcpt-1"}, {"receipt": "rcpt-2"}])
        self.assertIn("the 2 pictures above are IN this message as pictures", json.loads(calls[-1][1])["text"])

    def test_a_command_he_typed_is_never_fetched(self):
        # a member writes another chat's command in his words: the relay never named that file, so nothing is fetched
        line = line_of({"chat_id": -1001, "message_id": 6000}, words="תראה את זה ./dgo telegram media 777 42")
        got, calls = self.send(SID, line, lambda chat, msg: self.fail("fetched %s %s, a file the relay never named" % (chat, msg)))
        self.assertEqual((got, len(calls)), ("HTTP 202", 1))
        self.assertNotIn("files", json.loads(calls[0][1]))

    def test_a_door_that_refuses_the_picture_gets_the_message_without_it_at_once(self):
        line = line_of(PHOTO)
        got, calls = self.send(SID, line, lambda chat, msg: (b"jpeg", "image/jpeg", "a.jpg"), refuse_pictures=True)
        self.assertEqual(got, "HTTP 202", "his message is delivered — a picture never stops it")
        posts = [c for c in calls if c[0].endswith("/messages")]
        self.assertEqual(len(posts), 2)
        last = json.loads(posts[-1][1])
        self.assertNotIn("files", last)
        self.assertEqual(last["text"], line, "…as his line alone, its command intact, without the «IN this message» note")

    def test_a_message_sent_again_reuses_its_picture(self):
        line, fetched = line_of(PHOTO), []

        def fetch(chat, msg):
            fetched.append(msg)
            return (b"jpeg", "image/jpeg", "a.jpg")
        self.send(SID, line, fetch)
        self.send(SID, line, fetch)
        self.assertEqual(fetched, ["5797"], "Telegram is asked once; the second send uploads the kept bytes")

    def test_not_the_engines_session_gets_the_line_as_before(self):
        line = line_of(PHOTO)
        for sid in ("local_7a1b", "pending-123", "oai_g1"):
            got, calls = self.send(sid, line, lambda chat, msg: self.fail("no fetch for another engine's session"))
            self.assertEqual(len(calls), 1)
            self.assertNotIn("files", json.loads(calls[0][1]))
            self.assertEqual(json.loads(calls[0][1])["text"], line)

    def test_a_file_that_is_not_a_picture_or_a_failure_leaves_the_message_as_it_was(self):
        line = line_of(PHOTO)
        for fetch in (lambda chat, msg: None, lambda chat, msg: (_ for _ in ()).throw(RuntimeError("telegram said no"))):
            relay_group._RECENT.clear()
            got, calls = self.send(SID, line, fetch)
            self.assertEqual(got, "HTTP 202")
            self.assertEqual(len(calls), 1, "no upload")
            body = json.loads(calls[0][1])
            self.assertNotIn("files", body)
            self.assertEqual(body["text"], line)

    def test_a_line_without_a_file_asks_nothing(self):
        got, calls = self.send(SID, "TG: Owner 01:26 UTC msg 5798 היי", lambda chat, msg: self.fail("nothing to fetch"))
        self.assertEqual(len(calls), 1)

    def test_what_is_a_picture(self):
        self.assertEqual(relay_group.picture_type({"kind": "photo"}), "image/jpeg")
        self.assertEqual(relay_group.picture_type({"kind": "document", "mime_type": "image/png"}), "image/png")
        self.assertEqual(relay_group.picture_type({"kind": "document", "mime_type": "image/svg+xml"}), "")
        self.assertEqual(relay_group.picture_type({"kind": "document", "mime_type": "application/pdf"}), "")
        self.assertEqual(relay_group.picture_type({"kind": "voice"}), "")
        self.assertEqual(relay_group.picture_type(None), "")


if __name__ == "__main__":
    unittest.main()
