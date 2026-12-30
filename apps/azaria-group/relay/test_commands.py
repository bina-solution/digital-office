#!/usr/bin/env python3
"""The owner's commands in the group (commands.py, DGO-1329), without redis, Plane or Telegram:
    python3 apps/azaria-group/relay/test_commands.py
What is asked: only his own account's messages are commands, «מצב» only when it is not a reply; «משימה»
opens ONE item even when its POST timed out after Plane stored it, answers once even when the stream replays it, and
moves the desk to 👨‍💻; «מצב» answers with the table and leaves the desk (💯) — and goes to the answerer when the table
could not be sent, tried again when the door is busy; «קדימה» is his message with the operative it stands for;
«חסום» says the measured truth from its thread; an internal address is masked, never the reason a reply is lost; a
lost redis connection is raised, never taken as «run it anyway»."""
import os
import sys
import threading
import unittest
import unittest.mock
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands      # noqa: E402
import desk          # noqa: E402
import route         # noqa: E402
from test_desk import FakeRedis, GROUP   # noqa: E402


class Redis(FakeRedis):
    def cmd(self, op, *a):
        if op == "SET":                                   # SET key value NX EX ttl
            if a[0] in self.h.setdefault("__keys__", {}):
                return None
            self.h["__keys__"][a[0]] = a[1]
            return "OK"
        return super().cmd(op, *a)


def ev(mid, text, out=True, reply_to=None, media=None):
    return {"type": "message.new", "at": "2026-11-05T12:00:00Z",
            "data": {"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": mid, "sender": "ED", "out": out,
                     "text": text, "reply_to": reply_to, "media": media}}


class Bot:
    def __init__(self, down=False):
        self.said, self.marks, self.down, self.pre = [], [], down, []

    def reply_pre(self, chat, msg, head, body):
        if self.down:
            return None
        self.pre.append((msg, commands.clean(head), commands.clean(body)))
        return 9500 + len(self.pre)

    def token(self):
        return "t"

    def reply(self, chat, msg, text):
        if self.down:
            return None
        self.said.append((msg, commands.clean(text)))
        return 9000 + len(self.said)

    def mark(self, chat, msg, emoji):
        self.marks.append((msg, emoji))


class Plane(commands.Plane):
    """A Plane in memory; `store_then_fail` stores the item and then times out, as a slow gateway does."""

    def __init__(self, store_then_fail=False, down=False):
        super().__init__()
        self.items, self.posts, self.store_then_fail, self.down = {}, 0, store_then_fail, down
        self.pause = lambda s: None

    def project(self):
        return "proj-1"

    def call(self, path, body=None, timeout=20):
        if self.down:
            raise OSError("timed out")
        if body is None:
            ext = path.split("external_id=")[-1].replace("%3A", ":").replace("%2D", "-")
            if ext in self.items:
                return self.items[ext]
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)
        self.posts += 1
        item = {"id": "uuid-%d" % self.posts, "sequence_id": 1400 + self.posts, "name": body["name"],
                "external_id": body["external_id"]}
        self.items[body["external_id"]] = item
        if self.store_then_fail:
            raise TimeoutError("the gateway timed out after Plane stored it")
        return item


class Ctx(commands.Context):
    def __init__(self, r, plane=None, bot=None, door_fails=0):
        self.delivered, self.door_fails, self.paused = [], door_fails, []
        super().__init__(redis_fn=lambda: r, deliver=self.door, bot=bot or Bot(), plane=plane or Plane(),
                         sessions_fn=lambda: [{"id": "s1", "title": "DGO-1389 · DKIM", "running": True},
                                              {"id": "s2", "title": "idle one"}, {"id": "s3", "blank": True}],
                         pause=self.paused.append)

    def door(self, text):
        if self.door_fails:
            self.door_fails -= 1
            raise ConnectionError("HTTP 409 a send in flight")
        self.delivered.append(text)


def with_record(r, e):
    desk.create(r, desk.new_record(e["data"], e["at"]))


def in_thread(fn):
    """Run commands.take and wait for the thread it starts (the table and the ban run in their own)."""
    done = threading.Event()
    orig = commands.run_table, commands.run_ban, commands.run_task, commands.run_dgo

    def wrap(target):
        def run(*a):
            try:
                target(*a)
            finally:
                done.set()
        return run
    commands.run_table, commands.run_ban, commands.run_task, commands.run_dgo = (wrap(t) for t in orig)
    try:
        got = fn()
        if got is not None and got.get("deliver", True) is False and got.get("note"):
            return got                                      # a replay: no thread was started
        assert done.wait(120), "the command's thread did not finish"
        return got
    finally:
        commands.run_table, commands.run_ban, commands.run_task, commands.run_dgo = orig


SNAP = {"lines": ["🐑 העדר: 4 מתוך 5 מחוברים", "🗂 משימות: 63 בעבודה"], "tz_offset": 7200,
        "parts": {"security": [{"office": "vps1", "mode": "observe"}]}}


class Parse(unittest.TestCase):
    def p(self, text, **kw):
        return commands.parse(ev(1, text, **kw)["data"])

    def test_the_four_forms(self):
        self.assertEqual(self.p("משימה: לבדוק את הקישור של vps1"), ("task", "לבדוק את הקישור של vps1"))
        self.assertEqual(self.p("משימה חדשה - סרטון במצב דסקטופ"), ("task", "סרטון במצב דסקטופ"))
        self.assertEqual(self.p("מצב"), ("status", ""))
        self.assertEqual(self.p("מה המצב?"), ("status", ""))
        self.assertEqual(self.p("חסום 203.0.113.9"), ("ban", "203.0.113.9"))
        self.assertEqual(self.p("חסום 2001:db8::7"), ("ban", "2001:db8::7"))
        self.assertEqual(self.p("חסום", reply_to=55), ("ban", ""))
        self.assertEqual(self.p("משימה: לתקן את זה", reply_to=55), ("task", "לתקן את זה"))   # a task stays one

    def test_what_is_not_a_command(self):
        self.assertIsNone(self.p("מצב", out=False))                  # not his account: the bot, or anyone else
        self.assertIsNone(self.p("מה המצב?", reply_to=55))           # about THAT message: the answerer's
        self.assertIsNone(self.p("קדימה"))                           # his message, with its operative (take)
        self.assertIsNone(self.p("תפתח משימה: משהו"))
        self.assertIsNone(self.p("מצב המערכת גרוע"))
        self.assertIsNone(self.p("חסום"))                             # no address and no notice it answers
        self.assertIsNone(self.p("חסום את זה"))
        self.assertIsNone(self.p("חסום 1329"))                        # a number is not an address
        self.assertIsNone(self.p("חסום cafe"))
        self.assertIsNone(self.p(""))

    def test_dgo_and_its_words(self):                                 # DGO-2858
        self.assertEqual(self.p("dgo status"), ("dgo", "status"))
        self.assertEqual(self.p("./dgo project-pln tasks show DGO-2858"), ("dgo", "project-pln tasks show DGO-2858"))
        self.assertEqual(self.p("dgo"), ("dgo", "help"))
        self.assertEqual(self.p("/dgo status"), ("dgo", "status"))                 # the group's «/» menu (DGO-2861)
        self.assertEqual(self.p("/dgo"), ("dgo", "help"))
        self.assertEqual(self.p("/dgo --help"), ("dgo", "--help"))                 # its flags as typed
        self.assertIsNone(self.p("/DGO status"))                                    # as «DGO …»: not the command line
        self.assertIsNone(self.p("dgo status", out=False))           # not his account, nobody the office named
        self.assertIsNone(self.p("DGO stop working?"))                # a sentence that starts with the name: prose
        self.assertIsNone(self.p("dgo status\nand then dgo reset"))   # one line, one command
        self.assertIsNone(self.p("dgod status"))
        self.assertIsNone(self.p("תריץ dgo status"))                  # a sentence about it: the answerer's

    def test_model_chooses_the_groups_model(self):                    # DGO-2861, msg 3242: «/model ds»
        self.assertEqual(self.p("/model"), ("model", ""))
        self.assertEqual(self.p("/model ds"), ("model", "ds"))
        self.assertEqual(self.p("/model off", reply_to=55), ("model", "off"))      # a reply: still the command
        self.assertIsNone(self.p("/model ds", out=False))            # nobody the office named: not the group's choice

    def test_help_is_the_guide(self):                                   # 2026-12-21: «עזרה»
        for t in ("עזרה", "help", "/help", "עזרה?"):
            self.assertEqual(self.p(t), ("model", "\x00help"), t)
        self.assertIsNone(self.p("עזרה עם החשבונית"))
        self.assertIn("הגדר ספק <מודל> <ספק>", commands.HELP_TEXT)

    def test_model_with_its_provider(self):                              # DGO-3908 (2026-12-21)
        doc = {"models": [{"id": "claude-opus-5-5"}], "groups": [{"id": "claude-platform", "name": "Claude Platform",
                                                                  "models": [{"id": "claude-opus-5-5"}]}]}
        with unittest.mock.patch.dict(commands.route._CACHE, doc=doc):
            self.assertEqual(self.p("הגדר מודל אופוס claude-platform"), ("model", "אופוס claude-platform"))
            self.assertEqual(self.p("הגדר מודל אופוס קלוד דסקטופ"), ("model", "אופוס קלוד דסקטופ"))
            self.assertIsNone(self.p("הגדר מודל חדש לשרת"))                  # two words, no provider: his message
            self.assertIsNone(self.p("set model to opus please"))
        self.assertEqual(self.p("הגדר ספק אופוס claude-platform"), ("provider", "אופוס claude-platform"))
        self.assertEqual(self.p("הגדר ספק אופוס ללא"), ("provider", "אופוס ללא"))
        self.assertEqual(self.p("הגדר ספק אופוס"), ("model", "אופוס"))           # one word: as before (msg 5961)
        self.assertEqual(self.p("מודלים"), ("model", ""))
        self.assertIsNone(self.p("הגדר ספק פז לחשבוניות"))                      # a supplier, not a model

    def test_his_short_forms(self):                                      # msg 6690 (DGO-3916)
        doc = {"models": [{"id": "claude-opus-5-5"}], "groups": [
            {"id": "anthropic", "name": "Anthropic · Claude", "models": [{"id": "claude-opus-5-5"}]},
            {"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.4"}]},
            {"id": "openrouter", "name": "OpenRouter", "he": "אופן ראוטר", "models": [
                {"id": "anthropic/claude-opus-5.5"}, {"id": "z-ai/glm-5.4"}]}]}
        with unittest.mock.patch.dict(commands.route._CACHE, doc=doc):
            for t in ("הגדר אופוס אנטרופיק", "הגדר אופוס דסקטופ", "הגדר אופוס אופן ראוטר", "set opus anthropic", "הגדר גלם openrouter"):
                self.assertEqual(self.p(t), ("model", t.split(None, 1)[1]), t)
            self.assertEqual(self.p("הגדר מודל אופוס אופן ראוטר"), ("model", "אופוס אופן ראוטר"))
            self.assertEqual(self.p("הגדר אופוס אנטרופיק לכל השיחות"), ("model_all", "אופוס אנטרופיק"))
            for t in ("הגדר תזכורת למחר", "הגדר אופוס כמנהל", "set opus aside", "הגדר עזריה", "הגדר אופוס אנטרופיק ותבדוק",
                      # the second reader: talk that set the whole group's model
                      "תגדיר את קלוד לכולם", "set claude for all", "set claude desktop for all", "Set Claude Desktop",
                      "תגדיר את ג'מיני", "set openrouter auto", "הגדר ספק קלוד אופן תשלום"):
                self.assertIsNone(self.p(t), t)
            self.assertIsNone(self.p("הגדר אופוס אנטרופיק", reply_to=55), "a reply to a session is its next words")
            self.assertEqual(self.p("\u2066set opus anthropic\u2069"), ("model", "opus anthropic"), "copied from the list")
            for t, name in (("ספקים אופוס", "אופוס"), ("ספקים של אופוס?", "אופוס"), ("הספקים לאופוס", "אופוס"),
                            ("providers opus", "opus"), ("ספקים glm", "glm"), ("ספקים דיפ סיק", "דיפ סיק")):
                self.assertEqual(self.p(t), ("providers", name), t)
            for t in ("ספקים", "ספקים פז", "ספקים גוגל", "ספקים של גלם", "ספקים אופוס יקרים", "ספקים של החודש"):       # suppliers: his message
                self.assertIsNone(self.p(t), t)
            self.assertIsNone(self.p("הגדר אופוס אנטרופיק", out=False))     # nobody the office named

    def test_set_model_in_his_words_is_the_same_command(self):          # DGO-3338, msg 4718: «הגדר מודל אופוס»
        self.assertEqual(self.p("הגדר מודל אופוס"), ("model", "אופוס"))
        self.assertEqual(self.p("הגדר מודל deepseek"), ("model", "deepseek"))
        self.assertEqual(self.p("  הגדר את המודל: claude/claude-opus-5-5 "), ("model", "claude/claude-opus-5-5"))
        self.assertEqual(self.p("הגדר מודל"), ("model", ""))          # alone: the list, as «/model»
        self.assertIsNone(self.p("הגדר מודלים"))                     # another word: not the command
        self.assertIsNone(self.p("הגדר מודל ds", out=False))         # nobody the office named: not the group's choice
        self.assertIsNone(self.p("model ds"))                         # without «/»: words like any other

    def test_the_command_line_is_the_owners_alone(self):              # DGO-2858, the second reader
        named = dict(ev(1, "dgo status", out=False)["data"], sender_id=555)
        self.assertEqual(commands.parse(dict(named, text="מצב")), None)   # (no settings here: nobody is named)
        saved = commands.commanders
        commands.commanders = lambda: {"555"}
        try:
            self.assertEqual(commands.parse(dict(named, text="מצב")), ("status", ""))   # a named person: the words
            self.assertIsNone(commands.parse(named))                                    # … never the command line
            os.environ["GROUP_OWNER_IDS"] = "240000008, 555"
            self.assertEqual(commands.parse(named), ("dgo", "status"))                  # the owner, as declared
        finally:
            commands.commanders = saved
            os.environ.pop("GROUP_OWNER_IDS", None)

    def test_the_declared_owner_commands_where_nothing_is_his_accounts(self):
        """A group heard through the bot: no message is `out`, and nobody may be named — his id is enough."""
        his = dict(ev(1, "מצב", out=False)["data"], sender_id=240000008)
        self.assertIsNone(commands.parse(his))
        os.environ["GROUP_OWNER_IDS"] = "240000008"
        try:
            self.assertEqual(commands.parse(his), ("status", ""))
            self.assertEqual(commands.parse(dict(his, text="משימה: לבדוק")), ("task", "לבדוק"))
            self.assertIsNone(commands.parse(dict(his, sender_id=1)))                   # anyone else: not
        finally:
            os.environ.pop("GROUP_OWNER_IDS", None)



class SetModel(unittest.TestCase):
    """msg 4613 (DGO-2753), again msg 4718: «הגדר מודל אופוס» / «set model opus» are the only words that change the
    group's model; «היי אופוס» or «@opus» routes that one message. DGO-3158 kept every named model as the default."""

    def test_his_words_set_the_group_model(self):
        for text, name in (("הגדר מודל אופוס", "אופוס"), ("set model opus", "opus"), ("Set model sonnet", "sonnet"),
                           ("קבע את המודל: פאבל", "פאבל"), ("תגדיר מודל אופוס", "אופוס"), ("הגדר את מודל סונט", "סונט"),
                           ("הגדר מודל לאופוס", "אופוס"), ("set model to opus", "opus"), ("set the model opus", "opus"),
                           ("הגדר מודל דיפ סיק", "דיפ סיק"), ("הגדר מודל אופוס?", "אופוס"), ("הגדר מודל", "")):
            self.assertEqual(commands.SET_MODEL.match(text).group("name"), name, text)

    def test_a_greeting_or_a_sentence_sets_nothing(self):
        for text in ("היי אופוס", "@opus מה קורה", "תגדיר לי מודל עסקי לחברה", "set model opus now please"):
            self.assertIsNone(commands.SET_MODEL.match(text), text)

    def test_set_provider_with_a_models_name_is_the_same_command(self):     # msg 5961, DGO-3681: «הגדר ספק אופוס»
        p = lambda text: commands.parse(ev(1, text)["data"])          # noqa: E731
        for text, name in (("הגדר ספק אופוס", "אופוס"), ("תגדיר ספק דיפ סיק", "דיפ סיק"), ("set provider opus", "opus"),
                           ("הגדר את הספק: סונט", "סונט"), ("קבע ספק ds", "ds"), ("הגדר ספק לאופוס", "אופוס"),
                           ("הגדר ספק off", "off")):
            self.assertEqual(p(text), ("model", name), text)

    def test_set_provider_with_a_suppliers_name_stays_his_message(self):     # «ספק» is a supplier too: never eaten
        p = lambda text: commands.parse(ev(1, text)["data"])          # noqa: E731
        # the HP's catalog as the relay holds it (GET /v1/models, 2026-12-17): its names are companies' too, and a
        # local route's words a client's — the second reader: «הגדר ספק גוגל» was heard as «google» and set Gemini
        live = {"default": {"provider": "deepseek-official", "model": "deepseek-v4-pro"},
                "routableProviders": ["deepseek-official", "glm", "google-gemini", "dgo-ollama-exampleu"],
                "groups": [{"id": "deepseek-official", "name": "DeepSeek", "models": [{"id": "deepseek-v4-pro"}]},
                           {"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.3"}]},
                           {"id": "google-gemini", "name": "Google Gemini", "models": [{"id": "gemini-3.8-flash"}]},
                           {"id": "dgo-ollama-exampleu", "name": "exampleu", "models": [{"id": "qwen3.5:4b"}]}]}
        for doc in (None, live):
            commands.route._CACHE.update(doc=doc, at=commands.route.time.time())
            try:
                for text in ("הגדר ספק פז", "הגדר ספק", "קבע ספק חדש לחשבוניות", "הגדר ספקים אופוס", "הספק לא עונה",
                             "הגדר ספק גוגל", "הגדר ספק google", "set provider google", "הגדר ספק exampleu",
                             "הגדר ספק גלם"):
                    self.assertIsNone(p(text), (text, bool(doc)))
                self.assertEqual(p("הגדר ספק אופוס"), ("model", "אופוס"))
            finally:
                commands.route._CACHE.update(doc=None, at=0.0)
        self.assertIsNone(commands.parse(ev(1, "הגדר ספק אופוס", out=False)["data"]))   # nobody the office named


class Task(unittest.TestCase):
    def setUp(self):
        self.r = Redis()

    def test_one_item_answered_with_its_link_and_taken_on_the_desk(self):
        ctx = Ctx(self.r)
        e = ev(301, "משימה: לסדר את הקישור בכרטיס ה-QR\nשייפתח בלחיצה")
        with_record(self.r, e)
        got = in_thread(lambda: commands.take(self.r, e, "TG: … msg 301", ctx))
        self.assertFalse(got["deliver"])                             # its thread hands it over, with the note
        self.assertEqual(ctx.plane.posts, 1)
        msg, text = ctx.bot.said[0]
        self.assertEqual(msg, 301)
        self.assertTrue(text.startswith(commands.RLM + "DGO-1401 · לסדר את הקישור בכרטיס ה-QR"))   # no emoji (12-10)
        self.assertIn(commands.CONSOLE + "/#/m/plane.hp-laptop/bina/projects/proj-1/issues/uuid-1", text)
        rec = desk.load(self.r, GROUP, 301)
        self.assertEqual((rec["state"], rec["items"], rec["answers"]), ("working", ["DGO-1401"], [9001]))
        self.assertEqual(ctx.bot.marks, [(301, "👨‍💻")])
        self.assertEqual(len(ctx.delivered), 1)
        self.assertTrue(ctx.delivered[0].startswith("TG: … msg 301"))
        self.assertIn("ALREADY has DGO-1401", ctx.delivered[0])

    def test_the_relays_own_console_is_the_herds_hub_console(self):
        """The relay's container has relay/ alone (DGO-1904), so its copy of the address is what the group's links
        carry there: it must be herd.yaml's hub_console, over https — never a name the office left (DGO-2013).
        Held where the checkout is (the host, the gates); inside the container herd.yaml is not there to compare
        with, and the copy is what runs (DGO-3271)."""
        herd = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "computers", "herd.yaml")
        if not os.path.isfile(herd):
            self.skipTest("herd.yaml is not in this container (DGO-1904); the gates hold the copy on the checkout")
        with open(herd, encoding="utf-8") as f:
            hub = [l.split(":", 1)[1].strip() for l in f if l.startswith("hub_console:")]
        self.assertEqual(commands.HUB_CONSOLE, "https://" + hub[0].split()[0])
        self.assertEqual(commands._hub_console(), commands.HUB_CONSOLE)

    def test_a_link_in_the_group_opens_on_the_offices_own_console(self):
        """DGO-4559, msg 9045: «Update all, or choose apps» in a client's group opened the hub's console, which has no
        such screen — the relay was never told its office's console, and fell to the hub's."""
        hub = commands._hub_console()
        for env, want in (
                ({"CONSOLE_BASE_URL": "console.client.example.co.il"}, "https://console.client.example.co.il"),
                ({"CONSOLE_BASE_URL": "https://console.client.example.co/"}, "https://console.client.example.co"),
                # the HP: its own name is local, and it names the console its people use
                ({"CONSOLE_BASE_URL": "console.localhost", "CONSOLE_PUBLIC_URL": hub}, hub),
                ({"CONSOLE_PUBLIC_URL": "console.said.example.co"}, "https://console.said.example.co"),
                # a name no phone opens, or none at all: the hub's, as before
                ({"CONSOLE_BASE_URL": "console.localhost"}, hub), ({"CONSOLE_BASE_URL": "console.x.localhost"}, hub),
                ({"CONSOLE_BASE_URL": "console.localhost:8080"}, hub), ({}, hub),
                ({"CONSOLE_BASE_URL": "", "CONSOLE_PUBLIC_URL": ""}, hub)):
            self.assertEqual(commands.own_console(env), want, env)
        # …and the relay's service is given both names (its container reads no .env)
        compose = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docker-compose.yml")
        if os.path.isfile(compose):
            with open(compose, encoding="utf-8") as f:
                relay = f.read().split("azaria-group-relay:", 1)[1]
            for key in ("CONSOLE_PUBLIC_URL", "CONSOLE_BASE_URL"):
                self.assertIn("%s: ${%s:-}" % (key, key), relay)

    def test_a_post_that_timed_out_after_plane_stored_it_is_one_item(self):
        ctx = Ctx(self.r, Plane(store_then_fail=True))
        in_thread(lambda: commands.take(self.r, ev(302, "משימה: פעם אחת"), "line", ctx))
        self.assertEqual(ctx.plane.posts, 1)
        self.assertIn("DGO-1401", ctx.bot.said[0][1])
        self.assertNotIn("📌", ctx.bot.said[0][1])                                 # no emoji (the owner, 12-10)
        self.assertIn("ALREADY has DGO-1401", ctx.delivered[0])

    def test_a_replayed_message_makes_no_second_item_and_says_nothing_twice(self):
        ctx = Ctx(self.r)
        e = ev(303, "משימה: קיים")
        with_record(self.r, e)
        in_thread(lambda: commands.take(self.r, e, "line", ctx))
        again = in_thread(lambda: commands.take(self.r, e, "line", ctx))
        self.assertEqual((ctx.plane.posts, len(ctx.bot.said), len(ctx.delivered)), (1, 1, 1))
        self.assertFalse(again["deliver"])
        self.assertIn("already answered", again["note"])

    def test_plane_down_is_said_once_and_handed_over_with_the_truth(self):
        ctx = Ctx(self.r, Plane(down=True))
        in_thread(lambda: commands.take(self.r, ev(304, "משימה: משהו"), "line", ctx))
        self.assertIn("לא נפתח פריט", ctx.bot.said[0][1])
        note = ctx.delivered[0]
        self.assertIn("made no item", note)
        self.assertIn("did not answer whether this message already has one", note)   # never «there is none»
        self.assertIn("he was told Plane did not answer", note)

    def test_a_file_with_the_task_is_named_to_the_answerer(self):
        ctx = Ctx(self.r)
        in_thread(lambda: commands.take(self.r, ev(305, "משימה: עם צילום", media={"kind": "photo"}), "line", ctx))
        self.assertIn("tasks attach DGO-1401", ctx.delivered[0])


class Tables(unittest.TestCase):
    def setUp(self):
        self.r = Redis()
        self.saved = commands.http_json
        commands.http_json = lambda url, *a, **k: SNAP

    def tearDown(self):
        commands.http_json = self.saved

    def test_status_is_the_table_as_a_reply_and_leaves_the_desk(self):
        ctx = Ctx(self.r)
        other = ev(299, "בקשה אחרת")
        with_record(self.r, other)
        e = ev(305, "מצב")
        with_record(self.r, e)
        got = in_thread(lambda: commands.take(self.r, e, "TG: ED 12:00 UTC msg 305 מצב", ctx))
        self.assertFalse(got["deliver"])
        text = ctx.bot.said[0][1]
        self.assertRegex(text, "^" + commands.RLM + r"תמונת מצב · \d\d:\d\d\n")   # now, at the owner's offset; no emoji
        self.assertIn("העדר: 4 מתוך 5 מחוברים", text)
        self.assertIn("הקבוצה: 1 בקשות פתוחות", text)                  # the other request; not this «מצב» itself
        self.assertIn("סוכנים: 1 עובדים עכשיו — DGO-1389 · DKIM", text)
        self.assertNotRegex(text, "[🐑💬🤖📸]")                          # no emoji (the owner, 12-10)
        self.assertEqual(ctx.delivered, [])
        self.assertEqual(desk.load(self.r, GROUP, 305)["state"], "dropped")
        self.assertEqual(ctx.bot.marks, [(305, "💯")])

    def test_an_english_dgo_reads_its_table_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's is English. The command
        # word he types is still «מצב»; its lines open left-to-right (LRM) and stay so, though one quotes a Hebrew word
        tests_offline.speak(self, "en")
        ctx = Ctx(self.r)
        with_record(self.r, ev(299, "another request"))
        e = ev(305, "מצב")
        with_record(self.r, e)
        in_thread(lambda: commands.take(self.r, e, "TG: ED 12:00 UTC msg 305 מצב", ctx))
        text = ctx.bot.said[0][1]
        self.assertRegex(text, "^" + commands.LRM + r"Snapshot · \d\d:\d\d\n")
        self.assertIn(commands.LRM + "The group: 1 open request (1 unanswered) · the oldest: message 299", text)
        self.assertIn(commands.LRM + "Agents: 1 working now — DGO-1389 · DKIM", text)
        self.assertNotIn(commands.RLM, text)
        said = commands.LRM + "You can write «חסום <address>»."
        self.assertEqual(commands.clean(said), said)
        # …and a Hebrew answer there (route answers in the language he wrote in) keeps its right-to-left lines
        self.assertEqual(commands.clean("הנה:\n8cb98dc55 — הקו תוקן"), "הנה:\n" + commands.RLM + "8cb98dc55 — הקו תוקן")
        self.assertEqual(desk.load(self.r, GROUP, 305)["state"], "dropped")
        self.assertEqual(ctx.bot.marks, [(305, "💯")])

    def test_status_that_could_not_be_sent_goes_to_the_answerer(self):
        ctx = Ctx(self.r, bot=Bot(down=True))
        e = ev(306, "מצב")
        with_record(self.r, e)
        in_thread(lambda: commands.take(self.r, e, "TG: … msg 306 מצב", ctx))
        self.assertEqual(len(ctx.delivered), 1)
        self.assertIn("did NOT go out", ctx.delivered[0])
        self.assertEqual(desk.load(self.r, GROUP, 306)["state"], "received")

    def test_a_table_that_did_not_go_out_is_handed_over_even_when_the_door_is_busy(self):
        ctx = Ctx(self.r, bot=Bot(down=True), door_fails=2)
        e = ev(307, "מצב")
        with_record(self.r, e)
        got = in_thread(lambda: commands.take(self.r, e, "TG: ED 12:00 UTC msg 307", ctx))
        self.assertFalse(got["deliver"])
        self.assertEqual(len(ctx.delivered), 1)
        self.assertEqual(ctx.paused, [10, 20])                       # tried again, not dropped
        self.assertTrue(ctx.delivered[0].startswith("TG: ED 12:00 UTC msg 307"))

    def test_forward_is_his_message_with_the_operative_it_stands_for(self):
        """Msg 7401 (DGO-4004): no table and no words of the relay's — whoever answers reads the operative and does it."""
        ran, keep = [], (route.usable, route.run, route.kept_model)
        route.usable = lambda name, door: name == "opus"
        route.run = lambda ev, name, words, line, ctx: ran.append((name, words, line))
        try:
            for i, text in enumerate(("קדימה", "יאללה קדימה!", " קדימה. ")):
                route.kept_model = lambda: "opus"                                   # the group's model: a session of its own
                ctx, e = Ctx(self.r), ev(330 + i, text)
                ctx.door = lambda *a: {}
                with_record(self.r, e)
                got = commands.take(self.r, e, "TG: ED msg 330", ctx)
                [t.join(5) for t in threading.enumerate() if t.name.startswith("route-")]
                self.assertFalse(got["deliver"])
                name, words, line = ran.pop()
                self.assertEqual((name, words.strip()), ("opus", text.strip()))
                self.assertTrue(line.startswith("TG: ED msg 330") and line.endswith(commands.FORWARD_SAYS), line)
                self.assertEqual((ctx.bot.said, ctx.delivered), ([], []))
                route.kept_model = lambda: route.OFF_KEPT                           # Azaria herself: the same line
                got = commands.take(self.r, ev(340 + i, text), "TG: ED msg 340", ctx)
                self.assertEqual(got, {"mark": "", "note": commands.FORWARD_SAYS})
            for i, (text, more) in enumerate((("קדימה תתקן את זה", {}), ("קדימה", {"reply_to": 55}), ("קדימה?", {}))):
                self.assertIsNone(commands.take(self.r, ev(350 + i, text, **more), "TG: ED", Ctx(self.r)), text)   # a word
        finally:
            route.usable, route.run, route.kept_model = keep

    def test_the_operative_of_forward_is_his_words(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "..", "operatives", "operatives", "office.forward.md"), encoding="utf-8") as fh:
            body = fh.read().split("---\n", 2)[2]
        self.assertEqual(body.strip(), "מה עם כל העבודה וכל שאר הדברים תסרוק את כל המשימות ותארגן הכל לכל הנושאים שנשאר להשלים")

    def test_a_replayed_table_command_is_not_run_twice(self):
        ctx = Ctx(self.r)
        e = ev(308, "מצב")
        with_record(self.r, e)
        in_thread(lambda: commands.take(self.r, e, "line", ctx))
        again = commands.take(self.r, e, "line", ctx)
        self.assertEqual(len(ctx.bot.said), 1)
        self.assertFalse(again["deliver"])


class Dgo(unittest.TestCase):
    """DGO-2858 (msg 3130): «dgo <words>» runs the office's command line; its output is the reply, no model reads it."""

    def setUp(self):
        self.r = Redis()

    def run_it(self, mid, text, cli, bot=None):
        ctx = Ctx(self.r, bot=bot)
        ctx.cli = cli
        e = ev(mid, text)
        with_record(self.r, e)
        got = in_thread(lambda: commands.take(self.r, e, "TG: ED 12:00 UTC msg %s %s" % (mid, text), ctx))
        return got, ctx

    def test_its_output_is_the_reply_and_the_desk_is_answered_without_the_answerer(self):
        ran = []
        got, ctx = self.run_it(310, 'dgo project-pln tasks show "DGO-2858"',
                               lambda argv: ran.append(argv) or {"code": 0, "out": "NAME  STATE\nmeet  up\n", "ms": 380})
        self.assertFalse(got["deliver"])
        self.assertEqual(ran, [["project-pln", "tasks", "show", "DGO-2858"]])   # his words as argv, quoted as a shell would
        self.assertEqual(ctx.bot.pre, [(310, "dgo project-pln tasks show DGO-2858 · 0.4 s", "NAME  STATE\nmeet  up")])
        self.assertEqual(ctx.delivered, [])                                     # the answerer is not handed it
        self.assertEqual(desk.load(self.r, GROUP, 310)["state"], "dropped")
        self.assertEqual(ctx.bot.marks, [(310, "💯")])

    def test_a_failure_says_its_exit_and_a_door_that_cannot_run_it_says_so(self):
        _, ctx = self.run_it(311, "dgo nosuch", lambda argv: {"code": 2, "out": "unknown command 'nosuch'", "ms": 90})
        self.assertEqual(ctx.bot.pre[0][1], "dgo nosuch · 0.1 s · exit 2")

        def down(argv):
            raise ConnectionError("HTTP 404 not found")
        _, ctx = self.run_it(312, "dgo status", down)
        (msg, head, body), = ctx.bot.pre
        self.assertEqual(head, "dgo status · not run")
        self.assertIn("לא הגעתי לשורת הפקודה של הלשכה", body)

    def test_a_sign_in_link_never_reaches_the_group(self):
        sent = {}
        saved = commands.http_json
        commands.http_json = lambda url, body, timeout=30: sent.update(body) or {"result": {"message_id": 1}}
        try:
            commands.Bot(lambda: "t").reply_pre(GROUP, 1, "dgo forward-auth enter-link · 0.3 s",
                                                "[forward-auth] https://signin.x.co.il/enter?go=1&code=7S3PUGGCK4&rd=%2F\n"
                                                "15 minutes, once")
        finally:
            commands.http_json = saved
        self.assertNotIn("7S3PUGGCK4", sent["text"])
        self.assertIn("‹קישור כניסה — לא נשלח לקבוצה›", sent["text"])
        self.assertIn("15 minutes, once", sent["text"])

    def test_a_reply_that_did_not_go_out_goes_to_the_answerer(self):
        _, ctx = self.run_it(313, "dgo status", lambda argv: {"code": 0, "out": "ok", "ms": 10}, bot=Bot(down=True))
        self.assertEqual(len(ctx.delivered), 1)
        self.assertIn("did NOT go out", ctx.delivered[0])


class Ban(unittest.TestCase):
    def setUp(self):
        self.r = Redis()
        self.saved = commands.http_json

    def tearDown(self):
        commands.http_json = self.saved

    def test_ban_says_the_observe_truth_and_carries_it(self):
        ctx = Ctx(self.r)
        e = ev(309, "חסום 203.0.113.9")
        with_record(self.r, e)
        commands.http_json = lambda url, *a, **k: SNAP
        in_thread(lambda: commands.take(self.r, e, "line", ctx))
        text = ctx.bot.said[0][1]
        self.assertIn(commands.ltr("203.0.113.9"), text)
        self.assertIn("במצב צפייה", text)
        rec = desk.load(self.r, GROUP, 309)
        self.assertEqual((rec["state"], rec["items"]), ("working", ["DGO-1329"]))
        self.assertEqual(len(ctx.delivered), 1)

    def test_ban_by_reply_reads_the_address_and_the_office_the_notice_offered(self):
        ctx = Ctx(self.r)
        e = ev(310, "חסום", reply_to=4321)
        with_record(self.r, e)
        posted = {"relay": {"posted": {"4321": {"office": "dell", "actions": [
            {"id": "block", "label": "חסום", "op": "security.ban", "args": {"ip": "198.51.100.7"}}]}}}}
        commands.http_json = lambda url, *a, **k: posted if url.endswith("/data/group.json") else {
            "parts": {"security": [{"office": "dell", "mode": "enforce"}, {"office": "vps1", "mode": "observe"}]}}
        in_thread(lambda: commands.take(self.r, e, "line", ctx))
        text = ctx.bot.said[0][1]
        self.assertIn(commands.ltr("198.51.100.7"), text)
        self.assertIn(commands.ltr("dell") + " אוכף", text)


class Safety(unittest.TestCase):
    def test_an_internal_address_is_masked_and_the_rest_still_goes(self):
        sent = []
        saved = commands.http_json
        commands.http_json = lambda url, body=None, **k: sent.append(body) or {"result": {"message_id": 1}}
        try:
            mid = commands.Bot(lambda: "t").reply(GROUP, 1, "📌 DGO-1 · see http://dashboard:80/data/state.json")
        finally:
            commands.http_json = saved
        self.assertEqual(mid, 1)
        self.assertNotIn("dashboard:80", sent[0]["text"])
        self.assertIn("DGO-1", sent[0]["text"])

    def test_a_fenced_block_is_sent_as_one_pre_entity_never_literal_fences(self):
        """The owner, msg 4900: the route's answer arrived as plain text with the ``` visible — say_group.phone_text
        is the one formatting of a group message, and Bot.reply now passes through it (as say-group already did)."""
        sent = []
        saved = commands.http_json
        commands.http_json = lambda url, body=None, **k: sent.append(body) or {"result": {"message_id": 9}}
        try:
            mid = commands.Bot(lambda: "t").reply(GROUP, 2, "לפני\n```\n1 + 2 = 3\n```\nאחרי")
        finally:
            commands.http_json = saved
        self.assertEqual(mid, 9)
        body = sent[0]
        self.assertNotIn("```", body["text"])
        self.assertIn("1 + 2 = 3", body["text"])
        pre = [e for e in body.get("entities") or [] if e.get("type") == "pre"]
        self.assertEqual(len(pre), 1)
        u16 = lambda s: len(s.encode("utf-16-le")) // 2
        at = pre[0]["offset"] * 2
        snippet = body["text"].encode("utf-16-le")[at:at + pre[0]["length"] * 2].decode("utf-16-le")
        self.assertEqual(snippet, "1 + 2 = 3")
        self.assertEqual(pre[0]["offset"], u16(body["text"][:body["text"].index("1 + 2 = 3")]))

    def test_a_lost_connection_is_raised_never_taken_as_run_anyway(self):
        class Gone(Redis):
            def cmd(self, op, *a):
                raise ConnectionError("redis closed the connection")
        with self.assertRaises(ConnectionError):
            commands.take(Gone(), ev(311, "מצב"), "line", Ctx(Redis()))

    def test_a_full_redis_costs_the_record_not_the_answer(self):
        class Full(Redis):
            def cmd(self, op, *a):
                if op in ("HSET", "HSETNX", "XADD"):
                    raise ConnectionError("redis refused: OOM command not allowed")
                return super().cmd(op, *a)
        r = Full()
        ctx = Ctx(r)
        in_thread(lambda: commands.take(r, ev(312, "משימה: גם כשהזיכרון מלא"), "line", ctx))
        self.assertIn("DGO-1401", ctx.bot.said[0][1])
        self.assertNotIn("📌", ctx.bot.said[0][1])                                 # no emoji (the owner, 12-10)
        self.assertIn("ALREADY has DGO-1401", ctx.delivered[0])

    def test_every_line_of_the_table_is_right_to_left(self):
        saved = commands.http_json
        commands.http_json = lambda *a, **k: {"lines": ["🐑 העדר: 3 מתוך 4 מחוברים\n   • vps1: לא עונה"]}
        try:
            text = commands.table(Redis(), Ctx(Redis()), 1793880000.0, 1)
        finally:
            commands.http_json = saved
        self.assertTrue(all(line.startswith(commands.RLM) for line in text.split("\n")), text)

    def test_an_office_without_a_control_centre_says_so_in_words(self):
        """DGO-2026: Exampleu runs no dashboard; its card said «לא ענה: <urlopen error [Errno -3] Try again>»."""
        import socket

        def no_name(*a, **k):
            raise urllib.error.URLError(socket.gaierror(-3, "Try again"))
        saved, named = commands.http_json, commands.DASHBOARD_NAMED
        commands.http_json = no_name
        try:
            commands.DASHBOARD_NAMED = False
            lines, off = commands.snapshot_lines()
            self.assertEqual(["🖥 מרכז הבקרה לא רץ בלשכה הזו"], lines)
            self.assertIsNone(off)
            commands.DASHBOARD_NAMED = True          # an address the office named: its failure is still an error
            self.assertIn("Errno -3", commands.snapshot_lines()[0][0])
        finally:
            commands.http_json, commands.DASHBOARD_NAMED = saved, named


class PeopleWhoMayCommand(unittest.TestCase):
    """azg-401: besides the owner's own account (`out`), the people the office named — by Telegram id — may command; in
    an office heard through its bot no message is `out`, so without them nobody could."""

    def setUp(self):
        import json
        import tempfile
        self.data = tempfile.mkdtemp()
        self.saved = os.environ.get("AZARIA_GROUP_DATA")
        os.environ["AZARIA_GROUP_DATA"] = self.data
        with open(os.path.join(self.data, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"access": {"people": ["5001 משה", "5002"]}}, fh, ensure_ascii=False)
        sys.modules.pop("server", None)              # read with THIS data folder
        server_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
        if server_dir not in sys.path:               # never on another test's account (the second reader)
            sys.path.insert(0, server_dir)
        commands._ACCESS.update(last=(set(), False), said=False)

    def tearDown(self):
        sys.modules.pop("server", None)
        if self.saved is None:
            os.environ.pop("AZARIA_GROUP_DATA", None)
        else:
            os.environ["AZARIA_GROUP_DATA"] = self.saved

    def test_a_named_person_commands_by_id_and_a_name_is_never_enough(self):
        def p(text, sender_id):
            d = ev(1, text, out=False)["data"]
            d["sender_id"] = sender_id
            return commands.parse(d)
        self.assertEqual(p("מצב", 5001), ("status", ""))
        self.assertEqual(p("משימה: לבדוק", "5002"), ("task", "לבדוק"))
        self.assertIsNone(p("מצב", 6000), "not named: not a command — the answerer's, as before")
        self.assertIsNone(p("מצב", None))
        self.assertIsNone(p("מצב", -1003000000001), "a group or a channel speaking (a marked, negative id) is nobody")
        self.assertEqual(commands.parse(ev(1, "מצב")["data"]), ("status", ""), "the owner's own account, as always")

    def write(self, access):
        import json
        with open(os.path.join(self.data, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"access": access}, fh, ensure_ascii=False)

    def test_only_approved_keeps_a_stranger_from_the_answerer_and_off_the_desk(self):
        self.write({"people": ["5001 משה"], "only_approved": True})
        r = Redis()
        stranger = ev(30, "היי", out=False)
        stranger["data"]["sender_id"] = 7777
        desk.create(r, desk.new_record(stranger["data"], stranger["at"]))
        got = commands.take(r, stranger, "TG: msg 30 …", None)
        self.assertEqual((got.get("deliver"), got.get("mark")), (False, desk.MARKS["dropped"]),
                         "kept out, and marked as the desk's «dropped» — never the ⚡ «taken»")
        rec = desk.load(r, GROUP, 30)
        self.assertEqual((rec["state"], rec.get("kept_out")), ("dropped", True), "no sweep hands it over later")
        self.assertFalse(desk.add_edit(r, GROUP, 30, "now something else"),
                         "an EDIT of a kept-out message is never told either (the second reader's way around)")
        named = ev(31, "היי", out=False)
        named["data"]["sender_id"] = 5001
        self.assertIsNone(commands.take(r, named, "TG: msg 31 …", None), "a named person talks to her")
        self.assertIsNone(commands.take(r, ev(32, "היי"), "TG: msg 32 …", None), "the owner's own account, always")
        self.write({"people": [], "only_approved": False})
        self.assertIsNone(commands.take(r, stranger, "TG: msg 30 …", None), "the switch off: everyone, as before")

    def test_a_settings_read_that_breaks_any_way_keeps_the_last_good_reading(self):
        self.write({"people": ["5001 משה"], "only_approved": True})
        self.assertEqual(commands.access(), ({"5001"}, True))
        import server
        saved = server.load_settings
        server.load_settings = lambda: (_ for _ in ()).throw(AttributeError("broken"))
        try:
            self.assertEqual(commands.access(), ({"5001"}, True),
                             "never the loop's end, never the gate turned off by an error (the second reader)")
        finally:
            server.load_settings = saved

    def test_a_ledger_that_refuses_never_lets_a_stranger_through(self):
        self.write({"people": ["5001 משה"], "only_approved": True})

        class Full(Redis):
            def cmd(self, op, *a):
                if op in ("HSET", "HSETNX"):
                    raise ConnectionError("redis refused: OOM command not allowed")
                return super().cmd(op, *a)
        r = Full()
        r.h[desk.REQUESTS] = {desk.field(GROUP, 40): '{"state": "received", "chat_id": %d, "message_id": 40}' % GROUP}
        stranger = ev(40, "היי", out=False)
        stranger["data"]["sender_id"] = 7777
        self.assertEqual(commands.take(r, stranger, "TG: msg 40 …", None).get("deliver"), False)

    def test_a_settings_file_that_is_there_but_broken_keeps_the_last_good_reading(self):
        self.write({"people": ["5001 משה"], "only_approved": True})
        self.assertEqual(commands.access(), ({"5001"}, True))
        for broken in ('{"access": {"only_approved": fal', "[]", ""):
            with open(os.path.join(self.data, "settings.json"), "w", encoding="utf-8") as fh:
                fh.write(broken)
            self.assertEqual(commands.access(), ({"5001"}, True),
                             "%r is a broken read — never «no settings», which turns the gate off (the second reader)"
                             % broken)
        os.remove(os.path.join(self.data, "settings.json"))
        self.assertEqual(commands.access(), (set(), False), "no file at all is the office's defaults, as before")

    def test_the_sweep_keeps_out_a_request_still_open_from_before_the_switch(self):
        import relay_group
        r = Redis()

        def made(mid, sender_id=None, out=False, with_id=True):
            d = dict(ev(mid, "היי %s" % mid, out=out)["data"], sender_id=sender_id)
            rec = desk.new_record(d, "2026-11-05T10:00:00Z")
            if not with_id:
                rec.pop("sender_id")              # a record made before the desk kept the sender's id
            desk.create(r, rec)
        made(50, 7777)                            # someone the office never named, open since before the switch
        made(51, 5001)                            # a named person
        made(52, out=True)                        # the owner's own account
        made(53, with_id=False)                   # nobody can say whose: it stays as it was
        self.write({"people": ["5001 משה"], "only_approved": True})
        told = []
        saved = relay_group.agent_busy, relay_group.tell_agent
        relay_group.agent_busy = lambda *a: False
        relay_group.tell_agent = lambda session, text, tp, group=False: told.append(text)
        try:
            said, handed = relay_group.sweep(r, "local_s", "", 60)
        finally:
            relay_group.agent_busy, relay_group.tell_agent = saved
        self.assertEqual((said.split(",")[0], handed, len(told)), ("3 open", True, 1))
        self.assertNotIn("msg 50 ", told[0], "the stranger's old request is never handed over")
        for mid in (51, 52, 53):
            self.assertIn("msg %d " % mid, told[0])
        rec = desk.load(r, GROUP, 50)
        self.assertEqual((rec["state"], rec.get("kept_out")), ("dropped", True), "…and it stays out of the next sweep")
        self.write({"people": [], "only_approved": False})
        told.clear()
        relay_group.agent_busy = lambda *a: False
        relay_group.tell_agent = lambda session, text, tp, group=False: told.append(text)
        try:
            relay_group.sweep(r, "local_s", "", 60)
        finally:
            relay_group.agent_busy, relay_group.tell_agent = saved
        self.assertNotIn("msg 50 ", told[0], "dropped is dropped — turning the switch off does not bring it back")


class HerdOwnerAndRefusal(unittest.TestCase):
    """DGO-3869: Examplex's group, heard through its bot (GROUP_OWNER_IDS empty, access.people []), heard no one's command:
    the herd owner's «הגדר מודל גמיני» (sender_id 240000008) parsed None and went on as plain words to a Claude door. The
    office that set it up writes its owner into its .env (GROUP_HERD_OWNER_IDS) and its group hears him; anyone else's
    command words get one line — who gives commands here, and where a person is added — never plain words to a model."""

    HIM, MEMBER = 240000008, 5001

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.saved = {k: os.environ.get(k) for k in ("GROUP_HERD_OWNER_IDS", "AZARIA_GROUP_DATA", "GROUP_OWNER_IDS",
                                                     "RELAY_SOURCE", "DGO_OFFICE_ID")}
        os.environ.update(GROUP_HERD_OWNER_IDS="240000008", AZARIA_GROUP_DATA=self.dir, RELAY_SOURCE="bot",
                          DGO_OFFICE_ID="examplex")
        os.environ.pop("GROUP_OWNER_IDS", None)
        self.write({"people": [], "only_approved": False})
        sys.modules.pop("server", None)              # read with THIS data folder (PeopleWhoMayCommand's way)
        server_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
        if server_dir not in sys.path:
            sys.path.insert(0, server_dir)
        commands._ACCESS.update(last=(set(), False), said=False, people=[])

    def tearDown(self):
        sys.modules.pop("server", None)
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        commands._ACCESS.update(last=(set(), False), said=False, people=[])

    def write(self, access):
        import json
        with open(os.path.join(self.dir, "settings.json"), "w", encoding="utf-8") as fh:
            json.dump({"access": access, "azaria": {"model": "off"}}, fh, ensure_ascii=False)

    def msg(self, mid, text, sender_id, **kw):
        e = ev(mid, text, out=False, **kw)
        e["data"]["sender_id"] = sender_id
        return e

    def take(self, r, e, ctx):
        """commands.take, waiting for the refusal's thread when it starts one."""
        done, orig = threading.Event(), commands.run_refused

        def run(*a):
            try:
                orig(*a)
            finally:
                done.set()
        commands.run_refused = run
        try:
            got = commands.take(r, e, "TG: msg %s …" % e["data"]["message_id"], ctx)
            if got is not None and not got.get("note"):
                self.assertTrue(done.wait(120), "the refusal's thread did not finish")
            return got
        finally:
            commands.run_refused = orig

    def test_the_herd_owner_commands_a_group_that_names_no_one(self):
        his = self.msg(1, "הגדר מודל גמיני", self.HIM)["data"]
        self.assertEqual(commands.parse(his), ("model", "גמיני"), "Examplex's message, exactly: the model command")
        self.assertEqual(commands.parse(dict(his, text="משימה: לבדוק")), ("task", "לבדוק"))
        self.assertEqual(commands.parse(dict(his, text="מצב")), ("status", ""))
        self.assertIsNone(commands.parse(dict(his, text="dgo status")), "the dgo line stays the office owner's")
        self.assertIsNone(commands.parse(dict(his, sender_id=self.MEMBER)), "anyone else: no command")
        os.environ["GROUP_HERD_OWNER_IDS"] = "77700011, 240000008"     # several, as the converging office names them
        self.assertEqual(commands.parse(dict(his, sender_id=77700011)), ("model", "גמיני"))
        os.environ.pop("GROUP_HERD_OWNER_IDS")
        self.assertIsNone(commands.parse(his), "an office nobody set up: no herd owner")

    def test_the_relay_is_handed_the_herd_owner(self):
        """The relay's own service passes GROUP_HERD_OWNER_IDS from .env, and the template names the key — what
        converge.ENV_MERGE writes reaches the relay (an empty value is unset: G115)."""
        app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(app, "docker-compose.yml"), encoding="utf-8") as fh:
            text = fh.read()
        service = text.split("\n  azaria-group-relay:\n", 1)[1]
        service = service[:next((i for i in range(len(service)) if service.startswith("\n  ", i)
                                 and service[i + 3:i + 4].isalpha()), len(service))]
        self.assertIn("GROUP_HERD_OWNER_IDS: ${GROUP_HERD_OWNER_IDS:-}", service)
        template = os.path.join(app, "..", "..", ".env.ex")
        if os.path.isfile(template):
            with open(template, encoding="utf-8") as fh:
                self.assertIn("\nGROUP_HERD_OWNER_IDS=\n", fh.read())
        os.environ["GROUP_HERD_OWNER_IDS"] = ""
        self.assertEqual(commands.herd_owners(), set())

    def test_a_command_from_someone_who_may_not_command_gets_one_line_never_plain_words(self):
        r = Redis()
        e = self.msg(40, "הגדר מודל גמיני", self.MEMBER)
        with_record(r, e)
        ctx = Ctx(r)
        got = self.take(r, e, ctx)
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False}, "the relay answers it: not handed on")
        (mid, line), = ctx.bot.said
        self.assertEqual(mid, 40)
        self.assertNotIn("\n", line, "one line")
        self.assertIn("זו פקודה", line)
        self.assertIn("מנהל העדר", line, "the herd's owner gives commands here")
        self.assertNotIn("בעל הלשכה", line, "heard through the bot, with no GROUP_OWNER_IDS: no message is his")
        self.assertIn("«ניהול גישה» — %s/go/azaria-group.examplex/access" % commands.CONSOLE, line)
        self.assertEqual(ctx.delivered, [], "never plain words to the answerer")
        self.assertEqual(desk.load(r, GROUP, 40)["state"], "dropped")
        got = self.take(r, e, ctx)                   # the stream replays it
        self.assertFalse(got["deliver"])
        self.assertEqual(len(ctx.bot.said), 1, "said once")
        ctx = Ctx(r, bot=Bot(down=True))
        e = self.msg(41, "/model ds", self.MEMBER)
        with_record(r, e)
        self.take(r, e, ctx)
        (told,) = ctx.delivered
        self.assertIn("did NOT go out", told, "a line that did not go out: the answerer tells him")
        ctx = Ctx(r)
        e = self.msg(42, "מצב", self.MEMBER)
        with_record(r, e)
        saved = commands.refusal_line

        def broken():
            raise KeyError("who_owner")
        commands.refusal_line = broken
        try:
            self.take(r, e, ctx)
        finally:
            commands.refusal_line = saved
        (told,) = ctx.delivered
        self.assertIn("broke", told, "a line that breaks never loses the message: the answerer gets it")
        self.assertEqual(ctx.bot.said, [])

    def test_what_is_refused_and_what_stays_his_words(self):
        m = lambda text, **kw: commands.refused(self.msg(1, text, self.MEMBER, **kw)["data"])   # noqa: E731
        for text, verb in (("הגדר מודל גמיני", "model"), ("/model ds", "model"), ("הגדר ספק אופוס", "model"),
                           ("set model opus", "model"), ("משימה: לבדוק את המלאי", "task"), ("מצב", "status"),
                           ("מצב?", "status")):
            self.assertEqual(m(text), verb, text)
        for text in ("מה המצב?", "קדימה", "חסום 203.0.113.9", "היי", "dgo status", "הגדר ספק פז", "מצב המלאי"):
            self.assertIsNone(m(text), text)
        self.assertIsNone(m("מצב", reply_to=55), "about THAT message: the answerer's")
        self.assertIsNone(commands.refused(self.msg(1, "הגדר מודל גמיני", self.HIM)["data"]), "he may: his command")
        self.assertIsNone(commands.refused(self.msg(1, "מצב", -1003000000001)["data"]), "a channel speaking: nobody")
        self.assertIsNone(commands.refused(ev(1, "מצב")["data"]), "the owner's own account")
        self.write({"people": ["5001 משה"]})
        self.assertIsNone(m("הגדר מודל גמיני"), "a person «ניהול גישה» named commands")

    def test_a_chosen_model_never_takes_a_refused_command(self):
        from unittest import mock
        ctx = Ctx(Redis())
        ctx.door = object()
        with mock.patch.object(commands.route, "kept_model", return_value="opus"), \
                mock.patch.object(commands.route, "usable", return_value=True):
            self.assertEqual(commands.chosen_name(self.msg(1, "שלום לכולם", self.MEMBER)["data"], ctx), "opus")
            self.assertEqual(commands.chosen_name(self.msg(1, "הגדר מודל גמיני", self.MEMBER)["data"], ctx), "",
                             "his command's words reach the line, never the group's model as plain words")

    def test_the_line_names_who_gives_commands_here(self):
        os.environ["GROUP_OWNER_IDS"] = "111"
        self.write({"people": ["5001 משה", "5002"]})
        line = commands.refusal_line()
        for who in ("בעל הלשכה", "מנהל העדר", "משה", "אדם נוסף אחד"):
            self.assertIn(who, line)
        os.environ.pop("GROUP_OWNER_IDS")
        self.write({"people": ["240000008 דנה (לדוגמה)"]})
        line = commands.refusal_line()
        self.assertIn("דנה (לדוגמה)", line)
        self.assertNotIn("מנהל העדר", line, "named already: once")
        self.write({"people": []})
        os.environ.pop("GROUP_HERD_OWNER_IDS")
        self.assertIn("עוד אין מי שנותן פקודות", commands.refusal_line())
        tests_offline.speak(self, "en")
        self.assertTrue(commands.refusal_line().startswith("This is a command, and no one gives commands"))


if __name__ == "__main__":
    unittest.main()
