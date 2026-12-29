#!/usr/bin/env python3
"""The setup of «עזריה בקבוצה» on a new office (DGO-2790):  python3 apps/azaria-group/test_setup.py
A client's office showed «לא עובד» and «אין מצב מהמאזין — הוא לא רץ כאן» while its relay waited, healthy, for a group,
and nothing on the screen took the bot's token or said a step to take. Here: the three steps as the office has them, the
one place the token goes (straight to the vault, never answered back), the relay's own reason on the screen, and the
relay's look at the bot that takes no update. No redis, vault, Telegram or door: each is a fake."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(HERE, "server"))
sys.path.insert(0, os.path.join(HERE, "relay"))
import server  # noqa: E402
import run  # noqa: E402  (the relay's service: its idle reason and its look at the bot)
import botsource  # noqa: E402

REAL_TG_TRY = server.tg_try               # the connection test's tests put a fake in its place
TOKEN ="123456789:" + "A" * 35          # a dummy of BotFather's shape — never a real bot's
OTHER = "987654321:" + "B" * 35
CHAT = "-1001234567890"
ME = {"id": 900, "is_bot": True, "first_name": "Azaria", "username": "office_azaria_bot",
      "can_read_all_group_messages": False}


def fresh(doc=None):
    try:
        os.remove(server.SETTINGS)
    except OSError:
        pass
    if doc is not None:
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)


class FakeRedis:
    def __init__(self, kv=None):
        self.kv = kv or {}

    def cmds(self, *commands):
        out = []
        for c in commands:
            if c[0] not in ("GET", "LINDEX"):   # LINDEX: the last ask of the effort list (server.effort's, DGO-3976)
                raise AssertionError(c)
            out.append(self.kv.get(c[1]))
        return out


def idle(why=run.NO_GROUP, at="2026-12-03T10:00:00Z", **kw):
    return dict({"at": at, "why": why, "he": run.why_he(why), "token_env": False}, **kw)


class SetupStepsTests(unittest.TestCase):
    """What the card says is missing NOW — from the vault's rows, the bot's reader and the office's choice."""

    def setUp(self):
        fresh()

    def steps(self, st=None, acc=None, bot=None, idle_=None, rows=None):
        return server.setup_of(st or server.load_settings(), acc, bot, idle_, rows)

    def test_a_new_office_without_an_account_needs_all_three(self):
        s = self.steps(acc={"connected": False, "reason": "לא חובר חשבון טלגרם"}, idle_=idle(), rows=[])
        self.assertTrue(s["needed"])
        self.assertEqual(s["steps"], {"token": False, "in_group": False, "group": False, "listening": False})
        self.assertEqual(s["chats"], [])

    def test_the_row_the_relay_takes_is_the_token(self):
        mine = {"id": "telegram_bot-1", "protocol": "telegram_bot", "label": server.BOT_LABEL, "account_hint": "@x_bot"}
        other = {"id": "telegram_bot-2", "protocol": "telegram_bot", "label": "בוט של יישום אחר"}
        self.assertTrue(self.steps(rows=[mine, other])["steps"]["token"])
        self.assertEqual(self.steps(rows=[mine, other])["bot"], "x_bot")
        self.assertTrue(self.steps(rows=[other])["steps"]["token"], "the only row is the relay's (relay_group.bot_token)")
        self.assertFalse(self.steps(rows=[other, dict(other, id="telegram_bot-3")])["steps"]["token"],
                         "two rows, none of them named: the relay takes none")
        self.assertTrue(self.steps(rows=[], idle_=idle(token_env=True))["steps"]["token"], ".env's variable counts")

    def test_a_token_telegram_refuses_is_a_step_still_open_and_said_in_hebrew(self):
        bot = {"bot": "", "error": "Telegram does not know this bot's token (Unauthorized)", "chats": []}
        s = self.steps(st=dict(server.load_settings(), group={"source": "bot", "chat_id": "", "title": ""}),
                       bot=bot, rows=[{"id": "a", "protocol": "telegram_bot", "label": server.BOT_LABEL}])
        self.assertFalse(s["steps"]["token"])
        self.assertIn("BotFather", s["error"])
        bot = {"bot": "", "error": "the vault holds no bot token for this office (…)", "chats": []}
        self.assertFalse(self.steps(bot=bot, rows=[])["steps"]["token"])

    def test_the_groups_the_relays_look_found_are_the_second_step_and_offered_for_the_third(self):
        bot = {"bot": "office_azaria_bot", "chats": [
            {"id": int(CHAT), "title": "הלשכה", "status": "administrator"},
            {"id": -100555, "title": "יצא", "status": "left"},
            {"id": "not a chat", "title": "x"}]}
        s = self.steps(bot=bot, rows=[])
        self.assertTrue(s["steps"]["in_group"])
        self.assertFalse(s["steps"]["group"])
        self.assertEqual(s["chats"], [{"id": CHAT, "title": "הלשכה", "status": "administrator"}])
        self.assertTrue(s["steps"]["token"], "a bot the reader knows has a token")

    def test_a_chosen_group_the_bot_was_taken_out_of_is_step_two_again(self):
        st = dict(server.load_settings(), group={"source": "bot", "chat_id": CHAT, "title": "הלשכה"})
        s = self.steps(st=st, bot={"bot": "b", "member": "kicked", "chats": []}, rows=[])
        self.assertEqual(s["steps"], {"token": True, "in_group": False, "group": True, "listening": False})
        self.assertTrue(s["needed"])

    def test_nothing_missing_or_an_account_that_hears_the_group_shows_no_card(self):
        st = dict(server.load_settings(), group={"source": "bot", "chat_id": CHAT, "title": "הלשכה"})
        self.assertFalse(self.steps(st=st, bot={"bot": "b", "member": "administrator", "chats": []})["needed"])
        # the owner's connected account hears the group (the main office): the bot's card is nobody's business
        self.assertFalse(self.steps(acc={"connected": True}, rows=None)["needed"])
        self.assertFalse(self.steps(acc={"ok": True, "data": {"connected": True}}, rows=None)["needed"])
        # an office heard through the account whose telegram app is away, or reconnecting: an outage, never the card
        st = dict(server.load_settings(), group={"source": "account", "chat_id": CHAT, "title": "הלשכה"})
        self.assertFalse(self.steps(st=st, acc=None, rows=[])["needed"])
        self.assertFalse(self.steps(st=st, acc={"connected": False}, rows=[])["needed"])


class Calls:
    """The vault and Telegram as the token's route sees them: every call recorded, answers given."""

    def __init__(self, rows=(), me=None, hook="", connected_account=False):
        self.vault, self.tg, self.rows = [], [], list(rows)
        self.me = me if me is not None else dict(ME)
        self.hook, self.connected_account = hook, connected_account

    def install(self, test):
        saved = server.vault, server.telegram, server.account
        test.addCleanup(lambda: setattr(server, "vault", saved[0]) or setattr(server, "telegram", saved[1])
                        or setattr(server, "account", saved[2]))

        def vault(method, path, body=None, timeout=15):
            self.vault.append((method, path, body))
            if method == "GET":
                return {"instances": self.rows}
            return {"id": "telegram_bot-new"} if method == "POST" else {"ok": True}

        def telegram(token, method, timeout=15):
            self.tg.append((token, method))
            if isinstance(self.me, Exception):
                raise self.me
            return self.me if method == "getMe" else {"url": self.hook}
        server.vault, server.telegram = vault, telegram
        server.account = lambda: {"connected": self.connected_account}
        return self


class TokenRouteTests(unittest.TestCase):
    """POST /api/bot-token: checked with Telegram, written to the vault as the relay's row, never answered back."""

    def setUp(self):
        fresh()

    def test_a_new_token_becomes_the_relays_row_and_the_group_is_heard_through_the_bot(self):
        c = Calls().install(self)
        out = server.store_bot_token("  " + TOKEN + "\n")
        self.assertNotIn(TOKEN, json.dumps(out), "the answer never carries the token")
        self.assertEqual((out["bot"], out["replaced"], out["source"]), ("office_azaria_bot", False, "bot"))
        posts = [x for x in c.vault if x[0] == "POST"]
        self.assertEqual(posts, [("POST", "/api/instances", {
            "protocol": "telegram_bot", "label": server.BOT_LABEL, "account_hint": "@office_azaria_bot",
            "secret": {"token": TOKEN, "username": "office_azaria_bot"}})])
        self.assertEqual([m for _, m in c.tg], ["getMe", "getWebhookInfo"], "never getUpdates: the relay is the reader")
        self.assertEqual(server.load_settings()["group"]["source"], "bot")

    def test_the_same_bot_again_replaces_its_token_and_another_bot_takes_the_rows_place(self):
        row = {"id": "telegram_bot-old", "protocol": "telegram_bot", "label": server.BOT_LABEL,
               "account_hint": "@Office_Azaria_Bot"}
        c = Calls(rows=[row]).install(self)
        self.assertTrue(server.store_bot_token(TOKEN)["replaced"])
        self.assertEqual([x[:2] for x in c.vault if x[0] != "GET"],
                         [("PUT", "/api/instances/telegram_bot-old/secret")])
        self.assertTrue([x for x in c.vault if x[0] == "PUT"][0][2]["replace"])
        c = Calls(rows=[dict(row, account_hint="@main_office_bot")]).install(self)
        server.store_bot_token(TOKEN)
        self.assertEqual([x[:2] for x in c.vault if x[0] != "GET"],
                         [("POST", "/api/instances"), ("DELETE", "/api/instances/telegram_bot-old")],
                         "the new row first, then the old one: never a moment with none")

    def test_a_wrong_shape_a_refused_token_or_a_bot_held_by_a_webhook_writes_nothing(self):
        c = Calls().install(self)
        for bad in ("", "abc", "123:short", TOKEN + " extra", None, 123):
            with self.assertRaises(ValueError):
                server.store_bot_token(bad)
        self.assertEqual((c.vault, c.tg), ([], []), "a shape that is not a token never leaves the server")
        c = Calls(me=ValueError("טלגרם לא מכיר את הטוקן הזה")).install(self)
        with self.assertRaises(ValueError):
            server.store_bot_token(TOKEN)
        self.assertEqual(c.vault, [])
        c = Calls(hook="https://elsewhere.example/hook").install(self)
        with self.assertRaises(ValueError) as e:
            server.store_bot_token(TOKEN)
        self.assertIn("לקורא אחד", str(e.exception))
        self.assertEqual(c.vault, [])
        self.assertEqual(server.load_settings()["group"]["source"], "account", "nothing changed")

    def test_an_office_whose_account_hears_the_group_keeps_hearing_it_so(self):
        Calls(connected_account=True).install(self)
        self.assertEqual(server.store_bot_token(TOKEN)["source"], "account")
        self.assertEqual(server.load_settings()["group"]["source"], "account")
        # its telegram app away at that moment: the group chosen still says it is the account's (the second reader)
        fresh({"group": {"chat_id": CHAT, "title": "הלשכה", "source": "account"}})
        Calls(connected_account=False).install(self)
        self.assertEqual(server.store_bot_token(TOKEN)["source"], "account")

    def test_the_label_is_left_on_one_row_and_a_removal_that_fails_is_said_not_unsaved(self):
        row = {"id": "telegram_bot-a", "protocol": "telegram_bot", "label": server.BOT_LABEL,
               "account_hint": "@office_azaria_bot"}
        stale = dict(row, id="telegram_bot-b", account_hint="@main_office_bot")
        c = Calls(rows=[row, stale]).install(self)
        server.store_bot_token(TOKEN)
        self.assertEqual([x[:2] for x in c.vault if x[0] != "GET"],
                         [("PUT", "/api/instances/telegram_bot-a/secret"), ("DELETE", "/api/instances/telegram_bot-b")],
                         "a retry after a half-done replace still leaves one row")
        c = Calls(rows=[stale]).install(self)
        put_back = server.vault

        def no_delete(method, path, body=None, timeout=15):
            if method == "DELETE":
                raise server.Unavailable("«סודות» לא ענה — נסו שוב בעוד רגע")
            return put_back(method, path, body, timeout)
        server.vault = no_delete
        out = server.store_bot_token(TOKEN)
        self.assertTrue(out["ok"])
        self.assertIn("נשארה", out["note"])

    def test_telegrams_refusal_and_silence_never_carry_the_token(self):
        saved = server.urllib.request.urlopen
        self.addCleanup(setattr, server.urllib.request, "urlopen", saved)

        def refuse(url, timeout=15):
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, None)
        server.urllib.request.urlopen = refuse
        with self.assertRaises(ValueError) as e:
            server.telegram(TOKEN, "getMe")
        self.assertNotIn(TOKEN, str(e.exception))

        def away(url, timeout=15):
            raise urllib.error.URLError("no route to " + url)
        server.urllib.request.urlopen = away
        with self.assertRaises(server.Unavailable) as e:
            server.telegram(TOKEN, "getMe")
        self.assertNotIn(TOKEN, str(e.exception))


class TokenDoorTests(unittest.TestCase):
    """The HTTP door: JSON only (no other site's form reaches it), Hebrew refusals, 503 when another app is away."""

    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        fresh()

    def post(self, body, ctype="application/json"):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/bot-token", body=body, headers={"content-type": ctype})
        r = c.getresponse()
        return r.status, r.read().decode("utf-8")

    def test_json_only_and_the_answer_names_the_bot_never_the_token(self):
        c = Calls().install(self)
        code, said = self.post(json.dumps({"token": TOKEN}), "text/plain")
        self.assertEqual(code, 415)
        self.assertEqual(c.vault, [])
        code, said = self.post(json.dumps({"token": TOKEN}), "application/json; charset=utf-8")
        self.assertEqual(code, 200)
        self.assertIn("office_azaria_bot", said)
        self.assertNotIn(TOKEN, said)
        self.assertNotIn("A" * 35, said)

    def test_the_screen_drawing_the_card_is_what_lets_the_relay_look(self):
        import http.client
        marks = []
        saved = server.status, server.looking
        self.addCleanup(lambda: (setattr(server, "status", saved[0]), setattr(server, "looking", saved[1])))
        server.looking = lambda: marks.append(1)
        for needed in (True, False):
            server.status = lambda needed=needed: {"setup": {"needed": needed}}
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", "/api/status")
            self.assertEqual(c.getresponse().status, 200)
        self.assertEqual(marks, [1], "only while a step is open")
        # the mark is a file of the app's own store, which the relay's service mounts too: no write to anyone's redis
        server.looking = saved[1]
        try:
            os.remove(server.LOOKING_FILE)
        except OSError:
            pass
        self.assertFalse(run.screen_looks())
        server.looking()
        self.assertTrue(run.screen_looks())
        os.utime(server.LOOKING_FILE, (0, 0))
        self.assertFalse(run.screen_looks(), "a card closed a minute ago looks no more")

    def test_the_status_reads_its_keys_in_one_round_trip(self):
        # a client's host: a name that does not resolve took 4 s, and the status read four keys over four connections
        rounds = []

        class Counting(FakeRedis):
            def cmds(self, *commands):
                rounds.append(len(commands))
                return super().cmds(*commands)
        st = server.status(Counting({server.IDLE_KEY: json.dumps(idle())}), ask_account=False)
        self.assertEqual(rounds, [8], "one round trip, its keys the item updates' state, the model choices and what "
                                      "«החל על כולן» asked and did (DGO-3976) among them")
        self.assertEqual(st["models"], [], "no list written yet: empty, the screen shows the value alone")
        self.assertIn("עוד לא נבחרה קבוצה", "\n".join(p["he"] for p in st["problems"]))

    def test_a_refusal_is_hebrew_and_a_vault_that_is_away_is_503(self):
        Calls().install(self)
        code, said = self.post(json.dumps({"token": "nope"}))
        self.assertEqual(code, 400)
        self.assertIn("BotFather", json.loads(said)["detail"])

        def away(*a, **kw):
            raise server.Unavailable("«סודות» לא ענה (URLError)")
        server.vault = away
        code, said = self.post(json.dumps({"token": TOKEN}))
        self.assertEqual(code, 503)
        self.assertIn("סודות", json.loads(said)["detail"])
        self.assertNotIn(TOKEN, said)


class IdleStatusTests(unittest.TestCase):
    """The relay's own reason on the screen — never «הוא לא רץ כאן» while it waits, healthy, for a group."""

    def setUp(self):
        fresh()

    def test_a_relay_waiting_for_a_group_says_so_and_its_switches_count(self):
        st = server.status(FakeRedis({server.IDLE_KEY: json.dumps(idle(), ensure_ascii=False)}), ask_account=False)
        said = "\n".join(p["he"] for p in st["problems"])
        self.assertIn("המאזין עוד לא מקשיב: עוד לא נבחרה קבוצה", said)
        self.assertNotIn("לא רץ כאן", said)
        self.assertTrue(st["enforced"], "the relay that says why it waits is this app's own service")
        self.assertEqual(st["setup"]["steps"]["group"], False)

    def test_through_the_bot_the_relays_reason_stands_for_the_reader_that_did_not_start(self):
        fresh({"group": {"source": "bot"}})
        st = server.status(FakeRedis({server.IDLE_KEY: json.dumps(idle())}), ask_account=False)
        said = "\n".join(p["he"] for p in st["problems"])
        self.assertNotIn("הקורא שלו לא כתב מצב", said)
        look = {"bot": "office_azaria_bot", "chats": [{"id": int(CHAT), "title": "הלשכה"}], "error": "",
                "at": "2026-12-03T10:00:00Z", "peek": True}
        st = server.status(FakeRedis({server.IDLE_KEY: json.dumps(idle()), server.BOT_KEY: json.dumps(look)}),
                           ask_account=False)
        self.assertIn("בוט: @office_azaria_bot · בקבוצה אחת", st["lines_he"], "a count of one is said as one")
        self.assertEqual(st["setup"]["chats"][0]["id"], CHAT)
        look = dict(look, bot="", error="the vault holds no bot token for this office (…)")
        st = server.status(FakeRedis({server.IDLE_KEY: json.dumps(idle()), server.BOT_KEY: json.dumps(look)}),
                           ask_account=False)
        self.assertIn("אין ללשכה טוקן של בוט", "\n".join(p["he"] for p in st["problems"]))

    def test_a_status_written_after_the_reason_is_a_relay_that_ran_since(self):
        relay = {"chat": "G", "chat_id": CHAT, "at": "2026-12-03T10:05:00Z", "settings_from": "azaria-group"}
        r = FakeRedis({server.STATUS_KEY: json.dumps(relay), server.IDLE_KEY: json.dumps(idle())})
        self.assertIsNone(server.relay_idle(r, relay))
        self.assertIsNotNone(server.relay_idle(r, dict(relay, at="2026-12-03T09:00:00Z")))

    def test_no_word_at_all_is_still_said_as_before(self):
        st = server.status(FakeRedis(), ask_account=False)
        self.assertIn("אין מצב מהמאזין — הוא לא רץ כאן", "\n".join(p["he"] for p in st["problems"]))
        self.assertFalse(st["enforced"])


class RelayIdleTests(unittest.TestCase):
    """relay/run.py: why it waits goes to its own key, in Hebrew too; the bot is looked at only while setting up."""

    def test_every_reason_has_its_hebrew_and_an_unknown_one_is_said_as_it_is(self):
        c = {"provider": "telegram", "group": {"chat_id": "", "title": "", "source": "bot"},
             "azaria": {"on": True, "model": "opus"}}
        self.assertEqual(run.why_idle(c), run.NO_GROUP)
        self.assertEqual(run.why_he(run.NO_GROUP), "עוד לא נבחרה קבוצה")
        for why in ("Azaria is switched off for the group (azaria.on=false)", "the provider «whatsapp» has no relay",
                    "another relay still answers this group (its status is 3s old)",
                    "no session for the group yet (above)", run.STARTING):
            self.assertNotEqual(run.why_he(why), why, why)
        self.assertEqual(run.why_he("something new"), "something new")

    def test_the_reason_is_written_with_its_expiry_and_never_the_tokens_value(self):
        written = []

        class R:
            def cmd(self, *a):
                written.append(a)

            def close(self):
                written.append(("close",))
        saved = run.redis
        self.addCleanup(setattr, run, "redis", saved)
        run.redis = R
        os.environ["AZARIA_GROUP_BOT_TOKEN"] = TOKEN
        self.addCleanup(os.environ.pop, "AZARIA_GROUP_BOT_TOKEN", None)
        run.tell_idle(run.NO_GROUP)
        (op, key, doc, ex, ttl), closed = written[0], written[1]
        self.assertEqual((op, key, ex, ttl, closed), ("SET", run.IDLE_KEY, "EX", str(run.IDLE_TTL_S), ("close",)))
        self.assertEqual(run.IDLE_KEY, server.IDLE_KEY)
        self.assertEqual(json.loads(doc)["he"], "עוד לא נבחרה קבוצה")
        self.assertIs(json.loads(doc)["token_env"], True)
        self.assertNotIn(TOKEN, doc)
        run.forget_idle()
        self.assertEqual(written[2], ("DEL", run.IDLE_KEY))

        def down():
            raise OSError("redis away")
        run.redis = down
        run.tell_idle(run.NO_GROUP)               # the screen's word: never the loop's end

    def test_the_bot_is_looked_at_only_with_no_group_and_the_card_on_a_screen(self):
        # each look cuts another reader's long poll of the same token (a token pasted by mistake): so only while the
        # owner has the card open (server.looking), never on its own (the second reader)
        c = {"provider": "telegram", "group": {"chat_id": "", "title": "", "source": "bot"},
             "azaria": {"on": True, "model": "opus"}}
        saved = run.screen_looks
        self.addCleanup(setattr, run, "screen_looks", saved)
        run.screen_looks = lambda: False
        self.assertIsNone(run.look_at_bot(c, run.NO_GROUP, None), "nobody looks: no look")
        run.screen_looks = lambda: True
        self.assertIsNone(run.look_at_bot(c, "Azaria is switched off for the group (azaria.on=false)", None))
        looked = []

        class Looker:
            state = {"chats": []}

            def peek(self):
                looked.append("peek")
                raise RuntimeError("broke")

            def say_error(self, text):
                looked.append(text)

            def clean(self, e):
                return str(e)

            def write_state(self):
                looked.append("state")
        kept = Looker()
        self.assertIs(run.look_at_bot(c, run.NO_GROUP, kept), kept)
        self.assertEqual(looked, ["peek", "the bot was not looked at (broke)", "state"])
        run.screen_looks = lambda: False
        self.assertIs(run.look_at_bot(c, run.NO_GROUP, kept), kept, "kept for the next look, without one now")
        self.assertEqual(len(looked), 3)

    def test_another_relay_answering_is_not_this_one_waiting(self):
        # its word would grade a working group «down» whenever it was newer than that relay's status (the second reader)
        did = []
        saved = run.tell_idle, run.forget_idle
        self.addCleanup(lambda: (setattr(run, "tell_idle", saved[0]), setattr(run, "forget_idle", saved[1])))
        run.tell_idle, run.forget_idle = (lambda why: did.append("tell")), (lambda: did.append("forget"))
        run.say_idle("another relay still answers this group (its status is 3s old) — it must stop first")
        run.say_idle(run.NO_GROUP)
        self.assertEqual(did, ["forget", "tell"])


class PeekTests(unittest.TestCase):
    """botsource.BotSource.peek: who the bot is and the groups it was added to — and not one update taken."""

    def looker(self, updates, token=TOKEN):
        tmp = tempfile.mkdtemp()
        src = botsource.BotSource("", "", lambda: token, lambda: self.fail("a look writes nothing to redis"),
                                  os.path.join(tmp, "bot-offset"))
        src.calls = []

        def call(method, payload, timeout=15):
            src.calls.append((method, payload))
            if method == "getMe":
                return dict(ME)
            if method == "getUpdates":
                return updates
            raise AssertionError(method)
        src.call = call
        return src, tmp

    def test_the_groups_are_seen_and_no_offset_is_sent(self):
        group = {"id": int(CHAT), "title": "הלשכה", "type": "supergroup"}
        ups = [{"update_id": 7, "my_chat_member": {"chat": group, "new_chat_member": {"status": "member"}}},
               {"update_id": 8, "my_chat_member": {"chat": group, "new_chat_member": {"status": "administrator"}}},
               {"update_id": 9, "message": {"chat": {"id": 5, "type": "private"}, "text": "/start"}},
               {"update_id": 10, "my_chat_member": {"chat": {"id": -100777, "title": "יצא", "type": "group"},
                                                    "new_chat_member": {"status": "member"}}},
               {"update_id": 11, "my_chat_member": {"chat": {"id": -100777, "title": "יצא", "type": "group"},
                                                    "new_chat_member": {"status": "left"}}}]
        src, tmp = self.looker(ups)
        self.assertEqual(src.peek(), "ok")
        self.assertEqual(src.peek(), "ok", "the same held updates seen again are the same groups")
        polls = [p for m, p in src.calls if m == "getUpdates"]
        self.assertTrue(polls and all("offset" not in p and p["timeout"] == 0 for p in polls))
        self.assertEqual([(c["id"], c["title"], c["status"]) for c in src.state["chats"]],
                         [(int(CHAT), "הלשכה", "administrator")])
        self.assertEqual((src.state["bot"], src.state["error"], src.state["peek"]), ("office_azaria_bot", "", True))
        self.assertEqual(os.listdir(tmp), [], "no offset written: the reader after the choice gets every update")
        self.assertEqual([m for m, _ in src.calls].count("getMe"), 1, "a held token is not asked for every look")

    def test_a_409_the_reader_waits_out_is_waited_out_by_the_look_too(self):
        src, _ = self.looker([])
        src.conflict_until = src.clock() + 600
        self.assertEqual(src.peek(), "conflict")
        self.assertEqual(src.calls, [])

    def test_another_bot_behind_the_token_starts_from_its_own_first_update_with_no_groups(self):
        # update ids are counted per bot: the old bot's offset would confirm every update of the new one unread, and
        # its groups are not the new bot's (the second reader — «להחליף טוקן» brings another bot)
        tmp = tempfile.mkdtemp()
        offset = os.path.join(tmp, "bot-offset")
        botsource._write_number(offset, 5000)
        botsource._write_number(offset + ".bot", 111)
        me = dict(ME)
        src = botsource.BotSource(CHAT, "", lambda: TOKEN, lambda: None, offset)
        src.call = lambda method, payload, timeout=15: dict(me) if method == "getMe" else {"status": "member"}
        src.state.update(id=111, chats=[{"id": -100555, "title": "של הבוט הקודם"}])
        self.assertTrue(src.hello())
        self.assertEqual((src.offset, botsource._read_number(offset), botsource._read_number(offset + ".bot")),
                         (0, 0, 900))
        self.assertEqual(src.state["chats"], [])
        src.offset = 77
        botsource._write_number(offset, 77)
        src.token = ""
        self.assertTrue(src.hello())
        self.assertEqual((src.offset, botsource._read_number(offset)), (77, 77), "the same bot keeps its place")
        fresh_dir = tempfile.mkdtemp()
        first = botsource.BotSource(CHAT, "", lambda: TOKEN, lambda: None, os.path.join(fresh_dir, "bot-offset"))
        first.offset = 42
        first.call = src.call
        first.hello()
        self.assertEqual(first.offset, 42, "a reader that never kept its bot keeps its offset, and keeps the bot now")
        self.assertEqual(botsource._read_number(os.path.join(fresh_dir, "bot-offset.bot")), 900)

    def test_no_token_or_a_webhook_is_said_and_nothing_breaks(self):
        src, _ = self.looker([], token="")
        self.assertEqual(src.peek(), "idle")
        self.assertIn("holds no bot token", src.state["error"])
        src, _ = self.looker([])
        src.hello()

        def webhook(method, payload, timeout=15):
            raise botsource.TgError("Conflict: can't use getUpdates method while webhook is active", 409)
        src.call = webhook
        self.assertEqual(src.peek(), "error")
        self.assertIn("one reader per bot", src.state["error"])
        self.assertIn("לקורא אחד", server.grade.bot_error_he(src.state["error"]))


def now_iso(ago=0):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))


class ConnectingTests(unittest.TestCase):
    """msg 2959: the owner's screen said «לא עובד» and «עוד לא נבחרה קבוצה» in the seconds after he chose the group."""

    def setUp(self):
        fresh({"group": {"source": "bot", "chat_id": CHAT, "title": "הלשכה של דוגמה"}})

    def test_the_seconds_after_the_choice_are_connecting_with_the_relays_word(self):
        st = server.load_settings()
        bot = {"bot": "NatiAzriaBot", "chats": [{"id": int(CHAT), "title": "הלשכה של דוגמה"}]}
        s = server.setup_of(st, None, bot, idle(run.STARTING), [], relay=None)
        self.assertTrue(s["needed"] and s["connecting"])
        self.assertEqual(s["steps"], {"token": True, "in_group": True, "group": True, "listening": False})
        self.assertEqual(s["waits_for"], "נפתחת עכשיו השיחה של עזריה בקבוצה")
        relay = {"chat": "הלשכה של דוגמה", "at": now_iso(5), "session": "local_1"}
        s = server.setup_of(st, None, dict(bot, member="administrator"), None, [], relay=relay)
        self.assertEqual((s["needed"], s["connecting"], s["steps"]["listening"]), (False, False, True))
        off = idle("Azaria is switched off for the group (azaria.on=false)")
        self.assertFalse(server.setup_of(st, None, bot, off, [], relay=None)["needed"], "switched off is his choice")
        stale = dict(relay, at=now_iso(900))
        self.assertFalse(server.setup_of(st, None, bot, None, [], relay=stale)["steps"]["listening"])
        # only the relay on its way is «מתחבר…» — another provider, an unknown door, a session that never opens are not,
        # or a working office that clicked «וואטסאפ» would show «מתחבר…» for ever (the second reader)
        for why in ("the provider «whatsapp» has no relay yet (azg-204)", "unknown door «x»",
                    "no session for the group yet (above)"):
            s = server.setup_of(st, None, dict(bot, member="administrator"), idle(why), [], relay=None)
            self.assertEqual((s["connecting"], s["needed"]), (False, False), why)

    def test_a_no_group_word_written_before_the_choice_is_said_as_starting(self):
        st = server.status(FakeRedis({server.IDLE_KEY: json.dumps(idle(run.NO_GROUP))}), ask_account=False)
        said = "\n".join(p["he"] for p in st["problems"])
        self.assertIn("הקבוצה נבחרה — המאזין מתחיל להקשיב בה", said)
        self.assertNotIn("עוד לא נבחרה קבוצה", said)
        self.assertTrue(st["setup"]["connecting"])

    def test_the_bot_in_one_group_has_it_chosen_and_in_two_waits_for_the_owner(self):
        fresh({"group": {"source": "bot"}})

        class Looker:
            state = {"chats": [{"id": int(CHAT), "title": "הלשכה של דוגמה", "status": "administrator"}]}
        self.assertTrue(run.choose_the_only_group(Looker()))
        self.assertEqual(server.load_settings()["group"],
                         {"title": "הלשכה של דוגמה", "chat_id": CHAT, "source": "bot"})
        fresh({"group": {"source": "bot"}})
        two = {"chats": Looker.state["chats"] + [{"id": -100777, "title": "אחרת", "status": "member"}]}
        one = Looker.state
        Looker.state = two
        self.assertFalse(run.choose_the_only_group(Looker()))
        self.assertEqual(server.load_settings()["group"]["chat_id"], "")
        # a group typed in «הגדרה» during the look wins; an office that heard a group before is choosing, not set up
        Looker.state = one
        fresh({"group": {"source": "bot", "title": "שם שהוקלד"}})
        self.assertFalse(run.choose_the_only_group(Looker()))
        fresh({"group": {"source": "bot"}})
        rdir = os.path.join(run.DATA, "relay")
        os.makedirs(rdir, exist_ok=True)
        run.relay_group.write_state(os.path.join(rdir, "heard-chat"), "-100555")
        self.addCleanup(os.remove, os.path.join(rdir, "heard-chat"))
        self.assertFalse(run.choose_the_only_group(Looker()))
        self.assertEqual(server.load_settings()["group"]["chat_id"], "")


class ConnectionTestTests(unittest.TestCase):
    """POST /api/test: every link checked in his words, one message to the group, never the token."""

    def setUp(self):
        fresh({"group": {"source": "bot", "chat_id": CHAT, "title": "הלשכה של דוגמה"}})
        self.calls = []
        saved = server.bot_rows, server.vault, server.tg_try
        self.addCleanup(lambda: (setattr(server, "bot_rows", saved[0]), setattr(server, "vault", saved[1]),
                                 setattr(server, "tg_try", saved[2])))
        server.bot_rows = lambda: [{"id": "telegram_bot-1", "protocol": "telegram_bot", "label": server.BOT_LABEL}]
        server.vault = lambda method, path, body=None, timeout=15: {"secret": {"token": TOKEN}}
        self.answers = {"getMe": (dict(ME), ""), "getChatMember": ({"status": "administrator"}, ""),
                        "sendMessage": ({"message_id": 5}, "")}

        def tg(token, method, params=None, timeout=15):
            self.calls.append((method, params))
            self.assertEqual(token, TOKEN)
            return self.answers[method]
        server.tg_try = tg

    def run_test(self, relay=None, idle_=None, bot=None):
        kv = {}
        if relay is not None:
            kv[server.STATUS_KEY] = json.dumps(relay)
        if idle_ is not None:
            kv[server.IDLE_KEY] = json.dumps(idle_)
        if bot is not None:
            kv[server.BOT_KEY] = json.dumps(bot)
        return server.test_connection(FakeRedis(kv))

    def test_all_well_is_six_checks_and_one_message_to_the_chosen_group(self):
        out = self.run_test(relay={"at": now_iso(3), "session": "local_1"})
        self.assertTrue(out["ok"])
        self.assertEqual([c["level"] for c in out["checks"]], [0] * 6)
        self.assertIn("מנהל בקבוצה «הלשכה של דוגמה»", out["checks"][2]["he"])
        sends = [p for m, p in self.calls if m == "sendMessage"]
        self.assertEqual(sends, [{"chat_id": CHAT, "text": server.TEST_TEXT}])
        self.assertNotIn("getUpdates", [m for m, _ in self.calls], "the relay is the bot's one reader")
        self.assertNotIn(TOKEN, json.dumps(out, ensure_ascii=False))

    def test_an_english_dgo_reads_english_and_sends_english(self):
        """DGO-3313: no Hebrew in the list, nor in the message its customers read in the group — every branch."""
        was, server.release.lang = server.release.lang, lambda: "en"
        self.addCleanup(setattr, server.release, "lang", was)
        well = {"at": now_iso(3), "session": "local_1"}
        self.answers["getChatMember"] = ({"status": "administrator"}, "")
        outs = [self.run_test(relay=well), self.run_test(relay=dict(well, session="pending-1")), self.run_test()]
        self.assertEqual([p["text"] for m, p in self.calls if m == "sendMessage"], [server.TEST_TEXT_EN] * 3)
        self.answers["sendMessage"] = (None, "Telegram refused the request")
        for where in ("member", "left"):
            self.answers["getChatMember"] = ({"status": where}, "")
            outs.append(self.run_test(relay=well))
        server.bot_rows = lambda: []
        outs.append(self.run_test())
        said = " ".join(c["he"].replace("הלשכה של דוגמה", "") for o in outs for c in o["checks"])
        self.assertNotRegex(said, "[\u0590-\u05ff]")

    def test_a_member_that_hears_only_mentions_and_a_refused_send_are_said(self):
        self.answers["getChatMember"] = ({"status": "member"}, "")
        self.answers["sendMessage"] = (None, "לבוט אין הרשאה לכתוב בקבוצה — מנהל הקבוצה נותן לו אותה")
        out = self.run_test(relay={"at": now_iso(3), "session": "local_1"})
        levels = [c["level"] for c in out["checks"]]
        self.assertEqual(levels[2:4], [1, 2])
        self.assertIn("כדאי למנות אותו למנהל", out["checks"][2]["he"])
        self.assertFalse(out["ok"])

    def test_the_chain_stops_where_nothing_after_can_be_checked(self):
        server.bot_rows = lambda: []
        out = self.run_test()
        self.assertEqual([(c["level"], c["he"][:20]) for c in out["checks"]], [(2, "אין טוקן של בוט ב«סו")])
        self.assertEqual(self.calls, [])
        server.bot_rows = lambda: [{"id": "telegram_bot-1", "protocol": "telegram_bot", "label": server.BOT_LABEL}]
        self.answers["getMe"] = (None, "טלגרם לא מכיר את הטוקן — צריך את הטוקן הנוכחי מ-@BotFather")
        out = self.run_test()
        self.assertEqual(out["checks"][-1]["level"], 2)
        self.assertEqual([m for m, _ in self.calls], ["getMe"])

    def test_no_group_chosen_sends_nothing_and_a_waiting_relay_says_why(self):
        fresh({"group": {"source": "bot"}})
        out = self.run_test(idle_=idle(run.NO_GROUP))
        self.assertNotIn("sendMessage", [m for m, _ in self.calls])
        self.assertIn("עוד לא נבחרה קבוצה — אין לאן לשלוח", "\n".join(c["he"] for c in out["checks"]))
        self.assertIn("המאזין עוד לא מקשיב: עוד לא נבחרה קבוצה", out["checks"][-1]["he"])

    def test_telegrams_refusal_is_said_in_hebrew_and_its_english_stays_in_the_log(self):
        saved = server.urllib.request.urlopen
        self.addCleanup(setattr, server.urllib.request, "urlopen", saved)
        import io

        def refuse(req, timeout=15):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {},
                                         io.BytesIO(b'{"ok":false,"description":"Forbidden: bot was kicked from the group chat"}'))
        server.urllib.request.urlopen = refuse
        got, why = REAL_TG_TRY(TOKEN, "sendMessage", {"chat_id": CHAT, "text": "x"})
        self.assertIsNone(got)
        self.assertEqual(why, "הבוט הוצא מהקבוצה — מוסיפים אותו שוב")
        self.assertNotIn(TOKEN, why)

    def test_an_address_without_a_scheme_never_puts_the_token_into_words(self):
        # Request() refuses it with the URL — the token — in its message; built outside the try it reached a 400's
        # detail (the second reader)
        os.environ["TELEGRAM_API"] = "api.telegram.org"
        self.addCleanup(os.environ.pop, "TELEGRAM_API", None)
        got, why = REAL_TG_TRY(TOKEN, "getMe")
        self.assertIsNone(got)
        self.assertNotIn(TOKEN, why)
        self.assertNotIn("A" * 35, why)

    def test_an_office_whose_token_is_in_its_env_is_said_so_and_its_relay_still_checked(self):
        server.bot_rows = lambda: []
        out = self.run_test(relay={"at": now_iso(3), "session": "local_1"}, bot={"bot": "office_azaria_bot"})
        self.assertEqual([c["level"] for c in out["checks"]], [1, 0, 0], out["checks"])
        self.assertIn("קובץ ההגדרות", out["checks"][0]["he"])
        self.assertEqual(self.calls, [], "this service never holds the .env value")

    def test_right_after_the_choice_the_test_says_the_relay_is_starting(self):
        # the contradiction of msg 2959, in the test's own list: «נשלחה לקבוצה» then «עוד לא נבחרה קבוצה»
        out = self.run_test(idle_=idle(run.NO_GROUP))
        self.assertIn("הקבוצה נבחרה — המאזין מתחיל להקשיב בה", out["checks"][-1]["he"])
        self.assertNotIn("עוד לא נבחרה קבוצה", "\n".join(c["he"] for c in out["checks"]))

    def test_the_door_takes_json_only(self):
        from http.server import ThreadingHTTPServer
        import http.client
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        c = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
        c.request("POST", "/api/test", body="{}", headers={"content-type": "text/plain"})
        self.assertEqual(c.getresponse().status, 415)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
