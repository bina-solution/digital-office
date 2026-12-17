#!/usr/bin/env python3
"""meet-telegram — what it hears in the group and what it offers «פגישות» (intake.py), and the Bot API (tg.py).

The group's stream, its file keys, Telegram and the vault are all stand-ins: no network, a temp folder, and nothing is
ever posted anywhere. Needs nothing but Python: python3 apps/meet-telegram/test_intake.py
"""
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import intake  # noqa: E402
import tg  # noqa: E402

TOKEN = "123456789:AAH-the-bots-token-never-shown-anywhere"
CHAT = -1001234567890
OWNER, STRANGER, BOT_ID = 111, 999, 777
T0 = 1765350000000                        # 2025-12-10T07:00:00Z in the stream's milliseconds
# what meet-start lets through to a provider (apps/meet/start/server.py `provider`), and what «פגישות»' import reads
MEET_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
MEET_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,119}")


class FakeRedis:
    """The office redis as intake reads it: the group's stream (XREVRANGE, XREAD) and its file keys (GET)."""

    def __init__(self):
        self.rows, self.kv, self.n = [], {}, 0

    def add(self, typ, data, at_ms=None):
        self.n += 1
        eid = "%d-0" % (at_ms or T0 + self.n * 1000)
        self.rows.append((eid, {"type": typ, "title": "…", "at": "", "app": "azaria-group",
                                "data": json.dumps(data, ensure_ascii=False)}))
        return eid

    def keep(self, mid, kind="voice", size=4000, mime="audio/ogg", name=None):
        f = {"file_id": "FILE-%d" % mid, "kind": kind, "mime_type": mime}
        if size:
            f["file_size"] = size
        if name:
            f["file_name"] = name
        self.kv[intake.FILE_KEY + "%s:%s" % (CHAT, mid)] = json.dumps(f)

    @staticmethod
    def _k(eid):
        return tuple(int(x) for x in eid.split("-"))

    def xrevrange(self, key, count=1):
        return list(reversed(self.rows))[:count] if key == intake.STREAM else []

    def xread(self, streams, count=50, block=0):
        cur = self._k(streams[intake.STREAM])
        rows = [(e, f) for e, f in self.rows if self._k(e) > cur][:count]
        return [[intake.STREAM, rows]] if rows else []

    def get(self, key):
        return self.kv.get(key)


def msg(mid, sender_id=OWNER, text="", media=None, reply_to=None, sender="בעלים"):
    return {"chat_id": CHAT, "chat": "הלשכה", "message_id": mid, "sender": sender, "sender_id": sender_id, "out": False,
            "text": text, "media": media, "reply_to": reply_to}


VOICE = {"kind": "voice", "label": "הודעה קולית"}


class FakeTelegram:
    """api.telegram.org as tg.Bot asks it, through the `opener` door. Remembers every message the bot sent."""

    def __init__(self, size=4000, body=b"OggS-a-recording"):
        self.sent, self.size, self.body, self.fail_send, self.no_answer = [], size, body, 0, False

    def __call__(self, req, timeout=None):
        url = req.full_url
        assert url.startswith("https://tg.test/"), url
        if "/getFile" in url:
            return Resp({"ok": True, "result": {"file_id": "x", "file_size": self.size, "file_path": "voice/file_9.oga"}})
        if "/file/bot" in url:
            return Resp(raw=self.body)
        if url.endswith("/sendMessage"):
            if self.fail_send:
                self.fail_send -= 1
                raise urllib.error.URLError("connection refused by %s" % url)       # the URL carries the token
            if self.no_answer:
                self.sent.append(json.loads(req.data))                               # Telegram took it…
                raise TimeoutError("timed out")                                      # …and the answer never came
            body = json.loads(req.data)
            self.sent.append(body)
            return Resp({"ok": True, "result": {"message_id": 5000 + len(self.sent), "text": body["text"],
                                                "chat": {"id": body["chat_id"], "title": "הלשכה"},
                                                "from": {"id": BOT_ID, "first_name": "בוט הלשכה"},
                                                "reply_to_message": {"message_id": body["reply_parameters"]["message_id"]}}})
        raise AssertionError(url)


class Resp(io.BytesIO):
    def __init__(self, doc=None, raw=None):
        super().__init__(raw if raw is not None else json.dumps(doc).encode())
        self.headers = {"Content-Length": str(len(self.getvalue()))}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.r, self.tg = FakeRedis(), FakeTelegram()
        self.events, self.echoed = [], []
        self.ledger = intake.Ledger(self.dir.name)
        self.bot = tg.Bot(token_fn=lambda: TOKEN, api="https://tg.test", opener=self.tg)
        self.allowed = {str(OWNER)}
        self.i = intake.Intake(self.ledger, lambda: self.r, self.bot, lambda d: str(d.get("sender_id")) in self.allowed,
                               publish=lambda k, d: self.events.append(k), echo=lambda s, c: self.echoed.append(s["message_id"]))
        self.r.add("message.new", msg(1, text="שלום"))          # the group's past: a first start begins after it
        self.i.step(block_ms=0)

    def tearDown(self):
        for body in self.tg.sent:
            self.assertNotIn(TOKEN, json.dumps(body))
        if os.path.exists(self.ledger.path):
            with open(self.ledger.path, encoding="utf-8") as f:
                self.assertNotIn(TOKEN, f.read())
        self.dir.cleanup()

    def say(self, *a, **k):
        eid = self.r.add("message.new", msg(*a, **k))
        self.i.step(block_ms=0)
        return eid


class Hearing(Base):
    def test_a_caption_that_says_meeting_offers_the_recording_in_meets_own_words(self):
        self.r.keep(10)
        self.say(10, text="פגישה עם דני על התקציב", media=VOICE)
        [item] = self.ledger.outbox_items()
        self.assertTrue(MEET_ID.fullmatch(item["id"]) and MEET_NAME.fullmatch(item["take"]), item)
        self.assertEqual((item["take"], item["files"], item["source"], item["source_id"], item["host"], item["title"]),
                         ("telegram-10.ogg", [{"name": "telegram-10.ogg", "bytes": 4000}], "telegram", "%s:10" % CHAT,
                          "בעלים", "פגישה עם דני על התקציב"))
        self.assertRegex(item["start_time"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")      # pull.py's local_when reads this
        self.assertEqual(item["url"], "https://t.me/c/1234567890/10")
        self.assertEqual(self.events, ["telegram.recording.offered"])
        self.assertEqual(self.tg.sent, [], "nothing is said in the group until «פגישות» holds it")

    def test_a_reply_that_says_meeting_makes_the_earlier_recording_one(self):
        self.r.keep(20, kind="audio", mime="audio/mpeg", name="Meeting 12.mp3", size=9000)
        rec_eid = self.say(20, text="", media={"kind": "audio"}, sender="אזריה")
        self.say(21, text="זו פגישה!", reply_to=20)
        [item] = self.ledger.outbox_items()
        self.assertEqual((item["take"], item["files"][0]["bytes"], item["host"]), ("telegram-20.mp3", 9000, "אזריה"))
        self.assertEqual(item["start_time"], intake.iso_of(rec_eid), "the recording's own time, not the reply's")
        self.assertEqual(self.ledger.by_id(item["id"])["asked_by"], "בעלים")

    def test_only_the_saying_itself_and_the_word_itself(self):
        self.r.keep(30)
        self.say(30, text="", media=VOICE)
        for text in ("מתי הפגישה?", "פגישות", "לא היה כאן כלום", "פגישה עם דני מחר בבוקר"):
            self.say(31, text=text, reply_to=30)
        self.r.keep(32)
        self.say(32, text="סיכום הפגישות של השבוע", media=VOICE)          # «פגישות» is not «פגישה»
        self.assertEqual(self.ledger.all(), [])
        for text in ("בפגישה עם הלקוח", "ובפגישה", "הפגישה"):
            self.assertTrue(intake.says_meeting_in_caption(text), text)
        for text in ("פגישה", "זו פגישה.", "  זאת   פגישה 👍 "):
            self.assertTrue(intake.says_meeting_in_reply(text), text)

    def test_what_is_not_a_recording_is_never_offered(self):
        self.r.keep(40, kind="photo", mime="image/jpeg")
        self.say(40, text="פגישה", media={"kind": "photo"})
        self.r.keep(41, kind="document", mime="application/pdf", name="agenda.pdf")
        self.say(41, text="", media={"kind": "document"})
        self.say(42, text="פגישה", reply_to=41)
        self.say(43, text="פגישה", reply_to=12345)                          # a message the group has no file for
        self.assertEqual(self.ledger.all(), [])
        self.r.keep(44, kind="document", mime="video/mp4", name="zoom recording.MP4")
        self.say(44, text="", media={"kind": "document"})
        self.say(45, text="פגישה", reply_to=44)
        self.assertEqual([r["take"] for r in self.ledger.all()], ["telegram-44.mp4"])

    def test_someone_the_office_did_not_name_is_noted_never_answered(self):
        self.r.keep(50)
        self.say(50, sender_id=STRANGER, sender="זר", text="פגישה", media=VOICE)
        self.assertEqual((self.ledger.all(), self.tg.sent), ([], []))
        self.assertEqual(self.ledger.data["not_allowed"]["sender"], "זר")
        self.assertEqual(self.events, ["telegram.meeting.not-allowed"])

    def test_a_file_key_not_written_yet_is_asked_again_never_lost(self):
        """botsource keeps the file key a moment AFTER it publishes the message (relay/botsource.py `handle`)."""
        self.r.add("message.new", msg(60, text="פגישה", media=VOICE))
        self.i.step(block_ms=0)
        self.assertEqual(self.ledger.all(), [])
        before = self.ledger.data["cursor"]
        self.r.keep(60)
        self.i.step(block_ms=0)
        self.assertEqual([r["state"] for r in self.ledger.all()], ["ready"])
        self.assertNotEqual(self.ledger.data["cursor"], before)

    def test_a_door_down_for_a_while_loses_no_meeting(self):
        """redis (or the vault, or Telegram) away for several tries: the event waits, spaced, and is not left behind."""
        real_get, down = self.r.get, {"n": 6}

        def get(key):
            if down["n"]:
                down["n"] -= 1
                raise ConnectionError("redis is restarting")
            return real_get(key)
        self.r.get = get
        self.r.keep(62)
        self.r.add("message.new", msg(62, text="פגישה", media=VOICE))
        waits = []
        for _ in range(8):
            self.i.step(block_ms=0)
            waits.append(self.i.wait_s)
        self.assertEqual([r["message_id"] for r in self.ledger.all()], [62])
        self.assertEqual(waits[:6], [1, 2, 4, 8, 16, 32], "asked again further and further apart")

    def test_a_size_the_message_did_not_say_is_asked_of_telegram(self):
        self.tg.size = 7777
        self.r.keep(65, size=0)
        self.say(65, text="פגישה", media=VOICE)
        self.assertEqual(self.ledger.outbox_items()[0]["files"][0]["bytes"], 7777)

    def test_the_same_recording_is_one_meeting(self):
        self.r.keep(70)
        self.say(70, text="פגישה", media=VOICE)
        self.say(71, text="פגישה", reply_to=70)
        self.r.add("message.edited", msg(70, text="פגישה — מעודכן", media=VOICE))
        self.i.step(block_ms=0)
        self.assertEqual(len(self.ledger.all()), 1)

    def test_a_first_start_begins_now_and_a_restart_where_it_stopped(self):
        self.assertEqual(self.ledger.data["cursor"], self.r.rows[0][0], "the group's past is not turned into meetings")
        self.r.keep(80)
        self.r.add("message.new", msg(80, text="פגישה", media=VOICE))
        again = intake.Intake(intake.Ledger(self.dir.name), lambda: self.r, self.bot, lambda d: True)
        again.step(block_ms=0)
        self.assertEqual([r["message_id"] for r in again.ledger.all()], [80])


class Telling(Base):
    def taken(self, mid=90, link="https://console.example.test/a/meet/flow/telegram-251210-0702/"):
        self.r.keep(mid)
        self.say(mid, text="פגישה", media=VOICE)
        rid = intake.rec_id(CHAT, mid)
        self.ledger.taken(rid, "telegram-abc", "telegram-251210-0702_2025-12-10-07-02-00.mp4", "telegram-251210-0702", link)
        return rid

    def test_once_meet_holds_it_the_recording_is_answered_with_the_meetings_link_once(self):
        rid = self.taken()
        self.assertTrue(self.i.tell(self.ledger.by_id(rid)))
        self.assertFalse(self.i.tell(self.ledger.by_id(rid)), "a second telling sends nothing")
        self.assertEqual(self.i.tell_pending(), 0)
        [sent] = self.tg.sent
        self.assertEqual((sent["chat_id"], sent["reply_parameters"]["message_id"]), (CHAT, 90))
        self.assertIn("https://console.example.test/a/meet/flow/telegram-251210-0702/", sent["text"])
        self.assertEqual((self.ledger.by_id(rid)["told"], self.echoed), (5001, [5001]))
        self.assertFalse(intake.says_meeting_in_reply(sent["text"]), "the bot's own answer never asks again")

    def test_a_telling_that_failed_is_tried_again_later_and_the_token_is_never_said(self):
        rid = self.taken()
        self.tg.fail_send = 1
        self.assertEqual(self.i.tell_pending(), 0)
        row = self.ledger.by_id(rid)
        self.assertIn("did not answer sendMessage", row["tell_why"])
        self.assertNotIn(TOKEN, row["tell_why"])
        self.assertEqual(self.i.tell_pending(), 0, "not again at once: a busy group must not spend every try in seconds")
        self.assertGreater(row["tell_next"], time.time() + 20)
        self.ledger.update(rid, tell_next=0)                                       # the half minute has passed
        self.assertEqual(self.i.tell_pending(), 1)
        self.assertEqual(len(self.tg.sent), 1)

    def test_a_send_that_got_no_answer_is_never_sent_a_second_time(self):
        """Telegram may have posted it (DGO-2810: one reply in the group three times) — said on the tile, not repeated."""
        rid = self.taken()
        self.tg.no_answer = True
        self.assertEqual(self.i.tell_pending(), 0)
        self.ledger.update(rid, tell_next=0)
        self.assertEqual(self.i.tell_pending(), 0)
        row = self.ledger.by_id(rid)
        self.assertEqual((row["told"], len(self.tg.sent)), ("unknown", 1))
        self.assertIn("not sent again", row["tell_why"])

    def test_without_a_link_the_room_is_named(self):
        rid = self.taken(link="")
        self.i.tell(self.ledger.by_id(rid))
        self.assertIn("«telegram-251210-0702»", self.tg.sent[0]["text"])

    def test_over_twenty_megabytes_is_said_once_and_never_offered(self):
        self.r.keep(95, size=97 * 1024 * 1024)
        self.say(95, text="פגישה", media=VOICE)
        self.assertEqual((self.ledger.outbox_items(), self.events), ([], ["telegram.recording.too-big"]))
        self.assertEqual(self.i.tell_pending(), 1)
        self.assertEqual(self.i.tell_pending(), 0)
        self.assertIn("97 MB", self.tg.sent[0]["text"])
        self.assertIn("DGO-1805", self.tg.sent[0]["text"])


class TheBotApi(unittest.TestCase):
    def test_a_files_bytes_and_size_come_from_one_token(self):
        calls = []
        fake = FakeTelegram(size=16, body=b"0123456789abcdef")
        bot = tg.Bot(token_fn=lambda: calls.append(1) or TOKEN, api="https://tg.test", opener=fake)
        r, size = bot.open_file("FILE-1")
        self.assertEqual((r.read(), size, len(calls)), (b"0123456789abcdef", 16, 1))

    def test_no_error_carries_the_token(self):
        def refuse(req, timeout=None):
            raise urllib.error.URLError("[Errno 111] refused: %s" % req.full_url)
        bot = tg.Bot(token_fn=lambda: TOKEN, api="https://tg.test", opener=refuse)
        with self.assertRaises(tg.TgError) as cm:
            bot.size("FILE-1")
        self.assertEqual(cm.exception.state, "telegram-unreachable")
        self.assertNotIn(TOKEN, cm.exception.detail)

    def test_the_vaults_bot_by_its_label_else_its_only_one(self):
        rows = [{"id": "telegram_bot-1", "protocol": "telegram_bot", "label": "בוט אחר"},
                {"id": "telegram_bot-2", "protocol": "telegram_bot", "label": tg.LABEL}]

        def vault(req, timeout=None):
            if req.full_url.endswith("/api/instances"):
                return Resp({"instances": rows})
            return Resp({"secret": {"token": TOKEN if req.full_url.endswith("telegram_bot-2/secret") else "x" * 30}})
        self.assertEqual(tg.vault_token(vault), TOKEN)
        rows[:] = [{"id": "telegram_bot-9", "protocol": "telegram_bot", "label": "בוט אחר"}]
        self.assertEqual(tg.vault_token(vault), "x" * 30)
        rows[:] = []
        with self.assertRaises(tg.TgError) as cm:
            tg.vault_token(vault)
        self.assertEqual(cm.exception.state, "token-missing")


class TheLedger(unittest.TestCase):
    def test_a_broken_ledger_is_set_aside_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "ledger.json"), "w") as f:
                f.write("{not json")
            led = intake.Ledger(d)
            self.assertTrue(led.set_aside and os.path.exists(led.set_aside))
            self.assertEqual(led.data["recordings"], {})

    def test_names_meet_accepts(self):
        for chat, mid in ((CHAT, 1), (-4567, 99999999), (123, 7)):
            self.assertTrue(MEET_ID.fullmatch(intake.rec_id(chat, mid)))
        for meta in ({"kind": "voice"}, {"kind": "video"}, {"kind": "document", "file_name": "a b.M4A"},
                     {"kind": "document", "mime_type": "audio/x-wav"}, {"kind": "document", "file_name": "../../etc"}):
            self.assertTrue(MEET_NAME.fullmatch(intake.take_name(5, meta)), meta)


if __name__ == "__main__":
    unittest.main(verbosity=1)
