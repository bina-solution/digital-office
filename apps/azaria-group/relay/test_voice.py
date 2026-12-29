#!/usr/bin/env python3
"""voice — a recording in the group is transcribed by itself (DGO-2118):
    python3 apps/azaria-group/relay/test_voice.py
The case that made it: the owner's msg 825 (2026-11-10), «כשאני שולח הקלטות כאלה תמיד להתמלל אותן» — the one recording
that was transcribed was carried by hand, nine days later. Telegram and the transcriber are one local server here, so
the bytes really stream from one to the other."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("AZARIA_GROUP_DATA", tempfile.mkdtemp())
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import botsource  # noqa: E402
import voice  # noqa: E402

TOKEN = "123456:" + "A" * 35
GROUP = -1003000000001
CHAT = {"id": GROUP, "title": "בינה פתרונות", "type": "supergroup"}
OWNER = {"id": 5001, "is_bot": False, "first_name": "ED"}
AUDIO = bytes(range(256)) * 700            # 179,200 bytes: more than one CHUNK


class Fake(http.server.BaseHTTPRequestHandler):
    """Telegram's getFile and file download, and the transcriber's job API — what each one was asked is kept."""
    seen = {}

    def log_message(self, *a):
        pass

    def answer(self, code, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        s = Fake.seen
        if self.path.startswith("/bot%s/getFile" % TOKEN):
            return self.answer(200, {"ok": True, "result": {"file_path": "voice/file_7.oga", "file_size": len(AUDIO)}})
        if self.path == "/file/bot%s/voice/file_7.oga" % TOKEN:
            if s.get("cut"):                                     # says all of it, sends a part, hangs up
                self.send_response(200)
                self.send_header("Content-Length", str(len(AUDIO)))
                self.end_headers()
                self.wfile.write(AUDIO[:1000])
                self.close_connection = True
                return
            return self.answer(200, AUDIO, "audio/ogg")
        if self.path == "/v1/audio/transcriptions/tr_1":
            s["polls"] = s.get("polls", 0) + 1
            if s["polls"] <= s.get("busy", 0):                   # a transcriber that answered 503 this many times
                return self.answer(503, {"detail": "busy"})
            return self.answer(200, {"id": "tr_1", "status": "completed" if s["polls"] > s.get("busy", 0) + 1
                                     else "processing"}
                               if not s.get("fail") else {"id": "tr_1", "status": "error",
                                                          "error": {"code": "decode", "message": "not audio"}})
        if self.path == "/v1/audio/transcriptions/tr_1/json":
            return self.answer(200, {"text": s.get("text", "כל דבר ביקום עשוי מחומר.")})
        self.answer(404, {"detail": "no"})

    def do_POST(self):
        if self.path != "/v1/audio/transcriptions?async=true":
            return self.answer(404, {"detail": "no"})
        n = int(self.headers["Content-Length"])
        Fake.seen["post"] = {"type": self.headers["Content-Type"], "length": n, "body": self.rfile.read(n)}
        self.answer(202, {"id": "tr_1", "status": "queued"})


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


def voice_msg(mid=825, size=len(AUDIO), **kw):
    m = {"message_id": mid, "chat": dict(CHAT), "from": dict(OWNER), "date": 1,
         "voice": {"file_id": "AwACAgQ", "file_unique_id": "u1", "duration": 4, "mime_type": "audio/ogg",
                   "file_size": size}}
    m.update(kw)
    return m


class Recording(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(voice.recording_of(voice_msg())["field"], "voice")
        self.assertEqual(voice.recording_of(voice_msg())["name"], "voice-825.ogg")
        rn = {"message_id": 2, "video_note": {"file_id": "x", "file_size": 9}}
        self.assertEqual(voice.recording_of(rn)["field"], "video_note")
        doc = {"message_id": 3, "document": {"file_id": "d", "mime_type": "audio/mp4", "file_name": "שיחה.m4a"}}
        self.assertEqual(voice.recording_of(doc)["name"], "שיחה.m4a")

    def test_not_a_recording(self):
        self.assertIsNone(voice.recording_of({"message_id": 1, "text": "היי"}))
        gif = {"message_id": 5, "animation": {"file_id": "g", "mime_type": "video/mp4"},
               "document": {"file_id": "g", "mime_type": "video/mp4"}}       # Telegram fills both for a GIF
        self.assertIsNone(voice.recording_of(gif))
        self.assertIsNone(voice.recording_of({"message_id": 1, "photo": [{"file_id": "p", "file_size": 5}]}))
        self.assertIsNone(voice.recording_of({"message_id": 1, "document": {"file_id": "d", "mime_type": "application/pdf"}}))


class Offer(unittest.TestCase):
    def test_queued_and_bots_never(self):
        tr = voice.Transcriber(lambda: TOKEN, lambda *a: None)
        self.assertEqual(tr.offer(voice_msg()), "queued")
        self.assertEqual(tr.offer(voice_msg(**{"from": {"id": 9, "is_bot": True}})), "")
        self.assertEqual(tr.offer({"message_id": 4, "chat": CHAT, "from": OWNER, "text": "היי"}), "")
        self.assertEqual(tr.q.qsize(), 1)

    def test_full_never_waits(self):
        tr = voice.Transcriber(lambda: TOKEN, lambda *a: None)
        for i in range(voice.QUEUE_MAX):
            tr.offer(voice_msg(mid=i))
        self.assertEqual(tr.offer(voice_msg(mid=99)), "full")


class EndToEnd(unittest.TestCase):
    def setUp(self):
        Fake.seen = {}
        self.srv, self.url = serve()
        self.replies = []
        self.tr = voice.Transcriber(lambda: TOKEN, lambda c, m, t: self.replies.append((c, m, t)) or 1,
                                    asr=self.url, api=self.url, sleep=lambda s: None)

    def tearDown(self):
        self.srv.shutdown()

    def test_streamed_transcribed_replied(self):
        rec = voice.recording_of(voice_msg())
        self.tr.one(GROUP, 825, rec)
        post = Fake.seen["post"]
        self.assertTrue(post["type"].startswith("multipart/form-data; boundary="))
        self.assertIn(AUDIO, post["body"])                       # every byte, in order, as Telegram sent it
        self.assertEqual(post["length"], len(post["body"]))
        self.assertIn(b'name="language"\r\n\r\nhe\r\n', post["body"])
        self.assertIn(b'name="model"\r\n\r\nfast\r\n', post["body"])            # he waits for it: the fast model (DGO-3843)
        self.assertIn(b'filename="voice-825.ogg"', post["body"])
        self.assertEqual(self.replies, [(GROUP, 825, "תמלול ההקלטה:\nכל דבר ביקום עשוי מחומר.")])
        self.assertEqual(Fake.seen["polls"], 2)                  # asked again until it ended

    def test_whose_voice_it_is(self):
        # the transcriber learns only from a person who agreed (DGO-4187): it is told who talks, never a guess
        msg = dict(voice_msg(), **{"from": {"id": 7, "first_name": "דוד\r\nx"}})
        self.assertEqual(voice.speaker_of(msg), "tg:7")
        self.assertEqual(voice.speaker_of(dict(msg, forward_date=1)), "")          # a forwarded note is another's voice
        self.assertEqual(voice.speaker_of({"audio": {}, "from": {"id": 7}}), "")   # and a file may be anyone's
        self.tr.offer(msg)
        self.tr.one(*self.tr.q.get_nowait())
        self.assertIn(b'name="speaker"\r\n\r\ntg:7\r\n', Fake.seen["post"]["body"])
        self.assertIn('name="speaker_name"\r\n\r\nדוד  x\r\n'.encode(), Fake.seen["post"]["body"])

    def test_a_file_keeps_the_accurate_model(self):
        rec = dict(voice.recording_of(voice_msg()), field="audio")
        self.tr.one(GROUP, 825, rec)
        self.assertNotIn(b'name="model"', Fake.seen["post"]["body"])

    def test_a_long_transcript_in_parts(self):
        Fake.seen["text"] = ("מילה " * 2000).strip()           # 9,999 characters
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(len(self.replies), 3)
        self.assertTrue(self.replies[0][2].startswith("תמלול ההקלטה (1/3):\n"))
        self.assertTrue(all(len(t) <= 4000 for _c, _m, t in self.replies))

    def test_a_busy_transcriber_is_asked_again(self):
        Fake.seen["busy"] = 2                                    # two 503s, then processing, then completed
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(self.replies, [(GROUP, 825, "תמלול ההקלטה:\nכל דבר ביקום עשוי מחומר.")])
        self.assertEqual(Fake.seen["polls"], 4)

    def test_a_refused_part_is_sent_again_once(self):
        Fake.seen["text"] = ("מילה " * 2000).strip()
        answers = iter([1, None, 2, 3])                          # part 2 refused once (a 429), then sent
        sent, slept = [], []
        tr = voice.Transcriber(lambda: TOKEN, lambda c, m, t: sent.append(t) or next(answers),
                               asr=self.url, api=self.url, sleep=slept.append)
        tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(len(sent), 4)
        self.assertEqual(sent[1], sent[2])
        self.assertIn(voice.PART_AGAIN_S, slept)

    def test_silence_is_said(self):
        Fake.seen["text"] = "  "
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(self.replies[0][2], "תמלול ההקלטה: לא נשמע בה דיבור")

    def test_an_english_dgo_hears_the_reply_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's is English
        tests_offline.speak(self, "en")
        Fake.seen["text"] = "  "
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(self.replies[0][2], "The recording's transcript: no speech was heard in it")
        self.assertIn(b'name="language"\r\n\r\nen\r\n', Fake.seen["post"]["body"])     # heard as English, too

    def test_a_failed_job_is_said(self):
        Fake.seen["fail"] = True
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertIn("לא הצלחתי לתמלל", self.replies[0][2])
        self.assertIn("not audio", self.replies[0][2])

    def test_a_cut_download_is_said_never_transcribed(self):
        Fake.seen["cut"] = True                                  # Telegram says 179,200 and sends 1,000
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertIn("לא הצלחתי לתמלל", self.replies[0][2])
        self.assertNotIn("polls", Fake.seen)

    def test_over_the_bots_limit_is_said_not_fetched(self):
        self.tr.one(GROUP, 825, voice.recording_of(voice_msg(size=97153903)))
        self.assertNotIn("post", Fake.seen)
        self.assertIn("20 MB", self.replies[0][2])
        self.assertIn("DGO-1805", self.replies[0][2])

    def test_the_token_never_said(self):
        tr = voice.Transcriber(lambda: TOKEN, lambda c, m, t: self.replies.append(t), asr=self.url,
                               api="http://127.0.0.1:1", sleep=lambda s: None)
        tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertNotIn(TOKEN, self.replies[0])


class Parts(unittest.TestCase):
    def test_cut_at_a_line_then_a_space(self):
        self.assertEqual(voice.parts("אחת\nשתיים", limit=6), ["אחת", "שתיים"])
        got = voice.parts("א" * 25, limit=10)
        self.assertEqual([len(p) for p in got], [10, 10, 5])
        self.assertEqual(voice.parts(""), [])


class Resumed(unittest.TestCase):
    """DGO-3043: msg 3556's job completed on the transcriber (23:11:59, 12-06) and its transcript never reached the
    group — the relay held the job only while it waited. A taken job is kept until its reply is out, and a relay that
    starts again delivers it."""

    def setUp(self):
        Fake.seen = {}
        self.srv, self.url = serve()
        self.store = os.path.join(tempfile.mkdtemp(), "relay", "voice-pending.json")
        self.replies = []

    def tearDown(self):
        self.srv.shutdown()

    def tr(self):
        return voice.Transcriber(lambda: TOKEN, lambda c, m, t: self.replies.append((c, m, t)) or 1,
                                 asr=self.url, api=self.url, sleep=lambda s: None, pending_path=self.store)

    def test_a_job_left_waiting_is_delivered_when_the_relay_starts_again(self):
        self.tr()._pending("tr_1", {"chat_id": GROUP, "mid": 3556, "at": 0})   # taken, then the relay stopped
        again = self.tr()
        self.assertEqual(again.resume(), 1)
        self.assertEqual(self.replies, [(GROUP, 3556, "תמלול ההקלטה:\nכל דבר ביקום עשוי מחומר.")])
        self.assertEqual(again.pending(), {})                    # let go once its reply is out

    def test_a_finished_recording_leaves_nothing_pending(self):
        tr = self.tr()
        tr.one(GROUP, 825, voice.recording_of(voice_msg()))
        self.assertEqual(len(self.replies), 1)
        self.assertEqual(tr.pending(), {})

    def test_a_job_the_transcriber_forgot_is_said_and_let_go(self):
        tr = self.tr()
        tr._pending("tr_gone", {"chat_id": GROUP, "mid": 3557, "at": 0})
        self.assertEqual(tr.resume(), 1)
        self.assertEqual(len(self.replies), 1)
        self.assertTrue(self.replies[0][2].startswith("תמלול ההקלטה: לא הצלחתי לתמלל אותה"), self.replies)
        self.assertEqual(tr.pending(), {})


class HandedOn(unittest.TestCase):
    """botsource hands a NEW message of the group on, after it is on the stream; an edit, another chat, never."""

    def setUp(self):
        class R:
            def __init__(self):
                self.xadds = []

            def cmd(self, *a):
                if a[0] == "XADD":
                    self.xadds.append(a)
                    return "1-0"
                return "OK"
        self.r, self.got = R(), []
        self.src = botsource.BotSource(str(GROUP), "", lambda: TOKEN, lambda: self.r,
                                       os.path.join(tempfile.mkdtemp(), "offset"), on_message=self.got.append)

    def test_new_message_handed_on_after_the_stream(self):
        self.src.handle(self.r, {"message": voice_msg()})
        self.assertEqual(len(self.r.xadds), 1)
        self.assertEqual([m["message_id"] for m in self.got], [825])

    def test_edit_and_another_chat_never(self):
        self.src.handle(self.r, {"edited_message": voice_msg(edit_date=2)})
        other = voice_msg(chat={"id": -100999, "title": "אחר", "type": "supergroup"})
        self.src.handle(self.r, {"message": other})
        self.assertEqual(self.got, [])

    def test_a_breaking_hand_on_never_loses_the_message(self):
        def boom(m):
            raise ValueError("full")
        self.src.on_message = boom
        self.src.handle(self.r, {"message": voice_msg()})
        self.assertEqual(len(self.r.xadds), 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
