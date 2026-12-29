#!/usr/bin/env python3
"""meet-telegram — the doors (app.py), asked as «פגישות», the tile and the CLI ask them: the real app under uvicorn on
127.0.0.1, with the group's stream, Telegram and the vault played by test_intake.py's stand-ins. Nothing is posted.

Run where fastapi and uvicorn are installed — the app's own image:
    docker run --rm -v "$PWD/apps/meet-telegram:/app:ro" -w /app <image> python test_app.py
Where they are not, every test here says «skipped» and why: what the doors stand on is held by test_intake.py.
"""
import http.client
import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
HAVE = all(importlib.util.find_spec(m) for m in ("fastapi", "uvicorn"))
TMP = tempfile.TemporaryDirectory()
os.environ.update(MEET_TELEGRAM_STATE_DIR=TMP.name, MEET_TELEGRAM_LISTEN="0", REDIS_HOST_INTERNAL="127.0.0.1",
                  MEET_TELEGRAM_PEERS="", MEET_TELEGRAM_MEET_OFFICES="vps1",
                  AZARIA_GROUP_URL="http://127.0.0.1:9")
import test_intake as ti  # noqa: E402

if HAVE:
    import uvicorn
    import app as mt  # noqa: E402
    import intake  # noqa: E402
    import tg  # noqa: E402
# the platform's ONE verifier of the link's signature — mounted at /opt/dgo in the app, read from the tree here
for _where in ("/opt/dgo", os.path.join(HERE, "..", "..", "platform-base", "connections")):
    if os.path.isfile(os.path.join(_where, "link_identity.py")):
        sys.path.insert(0, _where)
        break
LINKID = importlib.util.find_spec("link_identity") is not None
if LINKID:
    import link_identity  # noqa: E402


def tearDownModule():
    TMP.cleanup()


class Req:
    """What _caller reads of a request: the socket's address and the headers the link's door writes."""

    def __init__(self, host, office="", claim=""):
        self.client = type("C", (), {"host": host})()
        self.headers = {k: v for k, v in (("x-dgo-office", office), ("x-dgo-identity", claim)) if v}


SECRET = "the-secret-vps1-and-the-hp-share"


def signed(office, secret=SECRET, ts=None):
    ts = int(time.time()) if ts is None else ts
    return "v1 %s akadmin %d %s" % (office, ts, link_identity.signature(secret, office, "akadmin", ts))


@unittest.skipUnless(HAVE, "fastapi and uvicorn are not installed here (run in the app's image)")
class Doors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(mt.app, host="127.0.0.1", port=cls.port, log_level="warning"))
        threading.Thread(target=cls.server.run, daemon=True).start()
        for _ in range(100):
            if cls.server.started:
                break
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.r, self.tg = ti.FakeRedis(), ti.FakeTelegram(size=16, body=b"0123456789abcdef")
        mt.LEDGER = intake.Ledger(self.dir.name)
        mt.BOT = tg.Bot(token_fn=lambda: ti.TOKEN, api="https://tg.test", opener=self.tg)
        mt.INTAKE = intake.Intake(mt.LEDGER, lambda: self.r, mt.BOT, lambda d: str(d.get("sender_id")) == str(ti.OWNER))
        mt.INTAKE.step(block_ms=0)
        self.r.keep(10, size=16)
        self.r.add("message.new", ti.msg(10, text="פגישה", media=ti.VOICE))
        mt.INTAKE.step(block_ms=0)
        self.rid = intake.rec_id(ti.CHAT, 10)

    def tearDown(self):
        for body in self.tg.sent:
            self.assertNotIn(ti.TOKEN, json.dumps(body))
        for t in threading.enumerate():              # app.taken's «tell» writes into the folder: it ends before the folder goes
            if t.name == "tell":
                t.join(10)
        self.dir.cleanup()

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            c.request(method, path, body=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type": "application/json"})
            r = c.getresponse()
            raw = r.read()
            self.assertNotIn(ti.TOKEN.encode(), raw, "the token is in no answer")
            return r.status, raw, r.getheader("Content-Length")
        finally:
            c.close()

    def j(self, method, path, body=None):
        code, raw, _ = self.ask(method, path, body)
        return code, json.loads(raw)

    def test_who_this_is(self):
        code, j = self.j("GET", "/ops")
        self.assertEqual((code, j["interface"], j["provider"], j["for"], j["kind"]),
                         (200, "meeting-provider.v1", "telegram", "meet", "external"))
        self.assertEqual(set(j["ops"]), {"health", "listRecordings", "outbox", "file", "taken", "refused"})

    def test_the_outbox_and_the_files_bytes_exactly_as_declared(self):
        code, j = self.j("GET", "/v1/outbox")
        [item] = j["items"]
        self.assertEqual((code, item["id"], item["take"], item["files"]), (200, self.rid, "telegram-10.ogg",
                                                                          [{"name": "telegram-10.ogg", "bytes": 16}]))
        code, raw, length = self.ask("GET", "/v1/outbox/%s/file/telegram-10.ogg" % self.rid)
        self.assertEqual((code, raw, length), (200, b"0123456789abcdef", "16"))
        self.assertEqual(self.ask("GET", "/v1/outbox/%s/file/other.ogg" % self.rid)[0], 404)

    def test_a_size_telegram_says_otherwise_is_never_streamed(self):
        self.tg.size = 20
        code, j = self.j("GET", "/v1/outbox/%s/file/telegram-10.ogg" % self.rid)
        self.assertEqual((code, j["state"], mt.LEDGER.by_id(self.rid)["bytes"]), (409, "size-changed", 20))

    def test_a_recording_telegram_will_not_give_never_stops_meets_round(self):
        """«פגישות»' puller ends its WHOLE round on 502/503/504 (pull.py `DoorError.later`) — meet-zoom's meetings with
        it. One recording's «not now» is 409: refused, left an hour, and the round goes on."""
        def no_token():
            raise tg.TgError("token-missing", "the vault holds no bot labelled «בוט טלגרם ראשי»")
        mt.BOT.token_fn = no_token
        code, j = self.j("GET", "/v1/outbox/%s/file/telegram-10.ogg" % self.rid)
        self.assertEqual((code, j["state"]), (409, "token-missing"))
        del self.r.kv[intake.FILE_KEY + "%s:10" % ti.CHAT]
        code, j = self.j("GET", "/v1/outbox/%s/file/telegram-10.ogg" % self.rid)
        self.assertEqual((code, j["state"]), (410, "gone"))

    def test_taken_answers_the_recording_with_the_meetings_link(self):
        link = "https://console.example.test/a/meet/flow/telegram-251210-0701/"
        code, j = self.j("POST", "/v1/outbox/%s/taken" % self.rid,
                         {"session": "telegram-abc", "file": "telegram-251210-0701_2025-12-10-07-01-00.mp4", "link": link})
        self.assertEqual((code, j["state"], j["recording"]["room"], j["recording"]["link"]),
                         (200, "taken", "telegram-251210-0701", link))
        for _ in range(100):
            if self.tg.sent:
                break
            time.sleep(0.05)
        [sent] = self.tg.sent
        self.assertEqual((sent["chat_id"], sent["reply_parameters"]["message_id"]), (ti.CHAT, 10))
        self.assertIn(link, sent["text"])
        self.assertEqual(self.j("GET", "/v1/outbox")[1]["items"], [], "taken: offered no more")

    def test_a_link_meet_did_not_say_is_made_from_its_pages_or_not_at_all(self):
        was = mt.MEET_LINK
        mt.MEET_LINK = "https://console.example.test/a/meet"
        try:
            code, j = self.j("POST", "/v1/outbox/%s/taken" % self.rid,
                             {"session": "s", "file": "telegram-251210-0701_2025-12-10-07-01-00.mp4", "link": "javascript:x"})
        finally:
            mt.MEET_LINK = was
        self.assertEqual(j["recording"]["link"], "https://console.example.test/a/meet/flow/telegram-251210-0701/")

    def test_refused_is_shown_and_it_stays_offered(self):
        code, j = self.j("POST", "/v1/outbox/%s/refused" % self.rid, {"why": "the file has no sound"})
        self.assertEqual((code, j["state"]), (200, "noted"))
        self.assertEqual(self.j("GET", "/v1/outbox")[1]["items"][0]["why"], "the file has no sound")
        self.assertEqual(self.j("POST", "/v1/outbox/nope/refused", {"why": "x"})[0], 404)

    def test_the_tile_and_the_cli_see_no_file_id(self):
        code, raw, _ = self.ask("GET", "/v1/recordings")
        self.assertEqual(code, 200)
        self.assertNotIn(b"FILE-10", raw)
        code, j = self.j("GET", "/v1/health")
        self.assertEqual((j["waiting_for_meet"], j["stream"]["state"]), (1, "reading"))

    @unittest.skipUnless(LINKID, "the platform's link_identity.py is not beside this tree")
    def test_only_meet_takes_a_recording(self):
        """«פגישות» here (meet-start by name, no office claimed), or «פגישות» of a named office whose request the link's
        door SIGNED. A header anyone can write counts for nothing."""
        was = (mt.linkid, mt._secrets)
        mt.linkid = link_identity
        mt._secrets = link_identity.Secrets(lambda office: SECRET if office in ("vps1", "macbook") else "")
        mt._peer_cache.update(at=time.time(), peers={"172.18.0.5"})
        try:
            self.assertEqual(mt._caller(Req("127.0.0.1")), "here")                      # the CLI, in this container
            self.assertEqual(mt._caller(Req("172.18.0.5")), "here")                     # meet-start of this office
            self.assertEqual(mt._caller(Req("172.18.0.9", "vps1", signed("vps1"))), "vps1")
            self.assertEqual(mt._caller(Req("172.18.0.9", "macbook", signed("macbook"))), "", "an office not named")
            self.assertEqual(mt._caller(Req("172.18.0.9", "vps1", signed("vps1", "another-secret"))), "")
            self.assertEqual(mt._caller(Req("172.18.0.9", "vps1", signed("vps1", ts=int(time.time()) - 3600))), "")
            self.assertEqual(mt._caller(Req("172.18.0.9", "vps1", signed("macbook"))), "", "signed for another office")
            self.assertEqual(mt._caller(Req("172.18.0.7", "vps1")), "", "the office header alone, unsigned")
            self.assertEqual(mt._caller(Req("172.18.0.5", "vps1")), "", "…even from meet-start's address")
            self.assertEqual(mt._caller(Req("172.18.0.7")), "")
        finally:
            mt.linkid, mt._secrets = was

    def test_the_bot_posts_no_address_another_office_chose(self):
        was = mt.MEET_LINK
        mt.MEET_LINK = "https://console.hub.test/a/meet"
        try:
            room = "telegram-251210-0701"
            self.assertEqual(mt.link_for("here", "https://console.here.test/a/meet/flow/%s/" % room, room),
                             "https://console.here.test/a/meet/flow/%s/" % room)
            self.assertEqual(mt.link_for("vps1", "https://evil.example/x", room), "https://console.hub.test/a/meet/flow/%s/" % room)
            self.assertEqual(mt.link_for("here", "javascript:alert(1)", room), "https://console.hub.test/a/meet/flow/%s/" % room)
            mt.MEET_LINK = ""
            self.assertEqual(mt.link_for("vps1", "https://evil.example/x", room), "", "no setting: the room is named, no link")
        finally:
            mt.MEET_LINK = was


if __name__ == "__main__":
    unittest.main(verbosity=1)
