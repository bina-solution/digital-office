#!/usr/bin/env python3
"""The office's transcription languages — «פגישות › הגדרות» (the owner, 2026-11-21: «ברירת מחדל התמלול בלשכה הזאת
יהיה באנגלית ואז גם בעברית … צריך שיהיה אפשר לנהל את זה ביישום פגישות > הגדרות»).

What these hold: an office that set nothing keeps the order every office had (ivrit, then Whisper as spoken); the
office's .env default (MEET_TRANSCRIPTION) and then the screen's stored choice win, in that order; the screen's write
is a signed-in person's with X-Meet-Flow: 1, and refuses two languages of one model; the workflow's listing and the
live captions read the result. They need nothing but this file and server.py (run: python3
test_transcription_settings.py, or pytest), with a folder standing in for Drive.
"""
import http.client
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="meet-transcription-")
os.environ["MEET_RECORDINGS"] = os.path.join(TMP, "rec")
os.environ["MEET_FLOW_DATA"] = os.path.join(TMP, "store")
os.environ["MEET_DRIVE_URL"] = ""                      # a folder stands in for Drive (store_kind() «local»)
os.makedirs(os.environ["MEET_RECORDINGS"], exist_ok=True)
os.makedirs(os.environ["MEET_FLOW_DATA"], exist_ok=True)
sys.path.insert(0, str(HERE))
import server  # noqa: E402

LOCAL = "127.0.0.1"


class Transcription(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # server.py reads these when it is first imported; under one pytest process another test may have imported it
        cls.saved = (server.FLOW_DATA, server.DRIVE_URL, server.TRANSCRIBE_ENV, server.trusted_ips)
        server.FLOW_DATA, server.DRIVE_URL = os.path.realpath(os.environ["MEET_FLOW_DATA"]), ""
        cls.httpd = ThreadingHTTPServer((LOCAL, 0), server.Door)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        server.FLOW_DATA, server.DRIVE_URL, server.TRANSCRIBE_ENV, server.trusted_ips = cls.saved
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        server.TRANSCRIBE_ENV = ""
        server.trusted_ips = lambda: {LOCAL}
        try:
            os.unlink(os.path.join(server.FLOW_DATA, ".meet-settings.json"))
        except FileNotFoundError:
            pass
        server._settings.update(at=0.0, doc=None, ok=False)

    def call(self, method, path, body=None, user="owner", flow=True):
        c = http.client.HTTPConnection(LOCAL, self.port, timeout=10)
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        if user:
            headers["X-authentik-username"] = user
            headers["X-authentik-name"] = "The Owner"
        if flow and method != "GET":
            headers["X-Meet-Flow"] = "1"
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse()
        got = r.read()
        c.close()
        try:
            return r.status, json.loads(got)
        except ValueError:
            return r.status, got

    def codes(self):
        return [p["code"] for p in server.transcription()["passes"]]

    def test_an_office_that_set_nothing_keeps_the_old_order(self):
        tx = server.transcription()
        self.assertEqual([(p["model"], p["language"]) for p in tx["passes"]], [("ivrit", "he"), ("whisper", "auto")])
        self.assertEqual((tx["source"], tx["captions"]), ("code", "auto"))
        # the page's steps keep their own names and say nothing new (status.js assumes ivrit first)
        self.assertEqual([k for k, _, _ in server.page_passes()], ["ivrit", "whisper"])

    def test_the_offices_env_default_then_the_screens_choice(self):
        server.TRANSCRIBE_ENV = "en,he"
        self.assertEqual(self.codes(), ["en", "he"])
        self.assertEqual((server.transcription()["source"], server.transcription()["captions"]), ("office", "primary"))
        self.assertEqual(server.transcription_models(), ["whisper", "ivrit"])
        code, doc = self.call("POST", "/flow/api/settings", {"transcription": {"passes": ["he"], "captions": "auto"}})
        self.assertEqual(code, 200, doc)
        t = doc["transcription"]
        self.assertEqual(([p["code"] for p in t["passes"]], t["source"], t["captions"], t["by"]), (["he"], "stored", "auto", "The Owner"))
        server._settings["at"] = 0.0                       # read again from the store, not the cache
        self.assertEqual(self.codes(), ["he"])

    def test_two_languages_of_one_model_are_refused(self):
        for bad in (["en", "auto"], ["he", "he"], ["fr"], [], ["en", "he", "auto"], "en"):
            code, doc = self.call("POST", "/flow/api/settings", {"transcription": {"passes": bad}})
            self.assertEqual(code, 400, (bad, doc))
        self.assertEqual(self.call("POST", "/flow/api/settings", {"transcription": {"passes": ["en"], "captions": "x"}})[0], 400)
        self.assertEqual(server.transcribe_codes("en, he"), ["en", "he"])
        self.assertIsNone(server.transcribe_codes("auto,en"))

    def test_a_write_is_a_signed_in_persons_with_the_header(self):
        body = {"transcription": {"passes": ["en", "he"]}}
        self.assertEqual(self.call("POST", "/flow/api/settings", body, user=None)[0], 401)
        self.assertEqual(self.call("POST", "/flow/api/settings", body, flow=False)[0], 403)
        server.trusted_ips = lambda: set()                 # a stranger on the network: its headers are not believed
        self.assertEqual(self.call("POST", "/flow/api/settings", body)[0], 401)
        self.assertEqual(self.codes(), ["he", "auto"])     # nothing was stored

    def test_the_screen_reads_the_choices(self):
        code, doc = self.call("GET", "/flow/api/settings")
        self.assertEqual(code, 200)
        self.assertEqual({x["code"] for x in doc["choices"]["languages"]}, {"en", "he", "auto"})
        self.assertEqual(doc["transcription"]["store"], "ok")

    def test_the_workflow_and_the_page_follow_an_english_first_office(self):
        self.assertEqual(self.call("POST", "/flow/api/settings", {"transcription": {"passes": ["en", "he"]}})[0], 200)
        passes = [{k: p[k] for k in ("slot", "model", "language")} for p in server.transcription()["passes"]]
        self.assertEqual(passes, [{"slot": "en", "model": "whisper", "language": "en"}, {"slot": "he", "model": "ivrit", "language": "he"}])
        steps = server.flow_stages("first", None, {"live": False}, None, True, [], 0)
        mine = [s for s in steps if s["key"] in ("ivrit", "whisper")]
        self.assertEqual([s["key"] for s in mine], ["whisper", "ivrit"])
        self.assertEqual((mine[0].get("main"), mine[0].get("label")), (True, "תמלול באנגלית (Whisper)"))
        self.assertNotIn("label", mine[1])                 # «תמלול עברי»: the page's own name already


if __name__ == "__main__":
    unittest.main(verbosity=2)
