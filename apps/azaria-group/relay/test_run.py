#!/usr/bin/env python3
"""run.py — the relay as azaria-group's service, driven by the office's choices (azg-301, DGO-2504):
    python3 apps/azaria-group/relay/test_run.py
Each switch of the screen reaches the relay as what it means, and the relay says why it does not run."""
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import run  # noqa: E402


def write(doc):
    with open(os.path.join(os.environ["AZARIA_GROUP_DATA"], "settings.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


class RunTests(unittest.TestCase):

    def test_no_group_or_switched_off_says_why_and_does_not_run(self):
        write({})
        self.assertIn("no group is chosen", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}, "azaria": {"on": False}})
        self.assertIn("switched off", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}, "provider": "whatsapp"})
        self.assertIn("whatsapp", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}})
        self.assertEqual(run.why_idle(run.choices()), "")

    def test_the_choices_become_the_relays_settings(self):
        # a file from before the one setting: «ds» with no model is «off» — the answerer, on Azaria's own harness
        write({"group": {"chat_id": "-100123"}, "azaria": {"door": "ds", "mode": "addressed"}})
        self.assertEqual(run.choices()["azaria"]["model"], "off")
        env = run.env_for(run.choices())
        self.assertEqual(env["RELAY_ENGINE"], "azaria", "the harness, named: never the app's default-engine.json")
        self.assertEqual((env["AGENT_URL"], env["RELAY_AGENT_SERVICE"], env["RELAY_MODE"]),
                         ("http://azaria:3081", "azaria", "addressed"))
        self.assertEqual(env["RELAY_SETTINGS_FROM"], "azaria-group", "the screen then says the switches are obeyed")
        self.assertEqual(env["AGENT_TOKEN_FILE"], "", "the token comes from the vault, never another app's volume")
        self.assertTrue(env["SESSION_FILE"].endswith(os.path.join("relay", "session.ds")), "the door's own (DGO-3159)")
        self.assertTrue(env["ROUTE_LANDED_FILE"].endswith(os.path.join("relay", "route-landed.json")),
                        "the routes that left the list, in the app's own store (DGO-3095)")
        self.assertNotIn("DESK_SWEEP_SECONDS", env)
        write({"group": {"chat_id": "-100123"}, "azaria": {"desk": False, "renew": False}})
        env = run.env_for(run.choices())
        self.assertEqual(env["DESK_SWEEP_SECONDS"], "0")
        self.assertEqual(env["RELAY_SILENT_SECONDS"], "0")
        self.assertGreater(float(env["RELAY_ROTATE_SECONDS"]), 1e9)
        # the office's Claude by default — as an engine through Azaria's app, the one door (DGO-3143, msg 3844)
        self.assertEqual((env["AGENT_URL"], env["RELAY_AGENT_SERVICE"], env["RELAY_ENGINE"]),
                         ("http://azaria:3081", "azaria", "claude"))

    def test_a_group_heard_through_the_bot_is_read_off_the_apps_own_stream(self):
        write({"group": {"chat_id": "-100123", "source": "bot"}})
        env = run.env_for(run.choices())
        self.assertEqual((env["RELAY_STREAM"], env["RELAY_SOURCE"]), ("dgo:flow:azaria-group", "bot"))
        write({"group": {"chat_id": "-100123"}})
        env = run.env_for(run.choices())
        self.assertEqual((env["RELAY_STREAM"], env["RELAY_SOURCE"]), ("", "account"),
                         "the account's stream, as before — an empty value is the relay's default")
        self.assertIsNone(run.start_bot(run.choices()), "no bot reader where the account hears the group")

    def test_a_wrong_value_in_the_file_is_the_default_never_a_crash(self):
        write({"group": "-100", "azaria": {"door": "gpt", "model": "אופוס!", "on": "false"}})
        c = run.choices()
        self.assertEqual((c["azaria"]["model"], c["azaria"]["on"]), ("", True))
        self.assertEqual(run.door_for(c), "claude", "nothing chosen: the newest Opus, on the Claude app")
        self.assertIn("no group is chosen", run.why_idle(c))

    def test_the_door_follows_the_model_and_only_a_new_door_restarts(self):
        # DGO-3338 part 1: the door is derived from azaria.model, never chosen beside it
        for model, door, engine in (("opus", "claude", "claude"), ("claude/claude-fable-5-2", "claude", "claude"),
                                    ("claude", "claude", "claude"), ("deepseek", "ds", "azaria"), ("ds", "ds", "azaria"),
                                    ("dgo-ollama-local/qwen3:1.7b", "ds", "azaria"), ("off", "ds", "azaria"),
                                    ("", "claude", "claude")):
            write({"group": {"chat_id": "-100123"}, "azaria": {"model": model}})
            c = run.choices()
            self.assertEqual(run.door_for(c), door, model)
            self.assertEqual(run.env_for(c)["RELAY_ENGINE"], engine, model)
            self.assertTrue(run.env_for(c)["SESSION_FILE"].endswith("session." + door), model)
            self.assertNotEqual(run.env_for(c)["DESK_LANES"], "", "the lanes run on the model's own door")
        first = {"provider": "telegram", "group": {"chat_id": "-1"}, "azaria": {"on": True, "model": "opus"}}
        same = json.loads(json.dumps(first))
        same["azaria"]["model"] = "sonnet"
        self.assertEqual(run.run_view(first), run.run_view(same), "a model on the same door: read at each message")
        same["azaria"]["effort"] = "max"
        self.assertEqual(run.run_view(first), run.run_view(same), "the effort: read at each start, never a restart (DGO-3976)")
        other = json.loads(json.dumps(first))
        other["azaria"]["model"] = "deepseek"
        self.assertNotEqual(run.run_view(first), run.run_view(other), "another door: the run starts again")
        self.assertEqual(first["azaria"]["model"], "opus", "the view never touches the choices it was given")


class Conn:
    """A redis connection holding plain keys, with SCAN as redis answers it (in two pages)."""

    def __init__(self, keys, refuse=False):
        self.keys, self.refuse, self.closed = keys, refuse, False

    def cmd(self, *a):
        if self.refuse:
            raise ConnectionError("redis refused: LOADING")
        if a[0] == "SCAN":
            names = sorted(k for k in self.keys if k.startswith(a[3].rstrip("*")))
            return ("7", names[:1]) if a[1] == "0" else ("0", names[1:])
        if a[0] == "GET":
            return self.keys.get(a[1])
        if a[0] == "DEL":
            return int(self.keys.pop(a[1], None) is not None)
        raise AssertionError(a)

    def close(self):
        self.closed = True


class OneSettingTests(unittest.TestCase):
    """DGO-3338 (§4.4): the redis key moves into `azaria.model` once, and is gone."""

    def setUp(self):
        # this file's settings are already a folder of its own (AZARIA_GROUP_DATA above); no flow event from a test —
        # inside the relay's container flowpub is importable and would reach the office's stream
        patcher = unittest.mock.patch.object(run.server, "flowpub", None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_groups_key_becomes_the_setting_and_every_key_is_deleted(self):
        write({"group": {"chat_id": "-100123"}})
        keys = {"dgo:desk:route-model:-100123": "opus", "dgo:desk:route-model:-100999": "ds", "dgo:other": "x"}
        conn = Conn(keys)
        said = run.take_kept(run.choices(), lambda: conn)
        self.assertEqual(run.choices()["azaria"]["model"], "opus", "read back from the store")
        self.assertEqual(keys, {"dgo:other": "x"}, "the key migrated and gone — another chat's too, nothing else")
        self.assertIn("is now azaria.model", said)
        self.assertIn("not this group's chat", said)
        self.assertTrue(conn.closed)
        self.assertEqual(run.take_kept(run.choices(), lambda: Conn(keys)), "", "once: nothing left to move")

    def test_a_setting_already_chosen_is_never_overwritten_by_the_old_key(self):
        write({"group": {"chat_id": "-100123"}, "azaria": {"model": "deepseek"}})
        keys = {"dgo:desk:route-model:-100123": "opus"}
        self.assertIn("already holds", run.take_kept(run.choices(), lambda: Conn(keys)))
        self.assertEqual((run.choices()["azaria"]["model"], keys), ("deepseek", {}))

    def test_an_old_door_ds_file_never_hides_the_key(self):
        # the second reader: load_settings reads an old `door=ds` file as «off» — that is no choice written, and his
        # «opus» in redis is the one he made
        write({"group": {"chat_id": "-100123"}, "azaria": {"door": "ds"}})
        keys = {"dgo:desk:route-model:-100123": "opus"}
        self.assertIn("is now azaria.model", run.take_kept(run.choices(), lambda: Conn(keys)))
        self.assertEqual((run.choices()["azaria"]["model"], keys), ("opus", {}))

    def test_off_on_the_claude_door_keeps_its_provider(self):
        # «/model off» on the Claude door was the answerer on Claude Desktop: never moved to another provider
        write({"group": {"chat_id": "-100123"}, "azaria": {"door": "claude"}})
        keys = {"dgo:desk:route-model:-100123": "off"}
        self.assertIn("as «opus»", run.take_kept(run.choices(), lambda: Conn(keys)))
        self.assertEqual(run.choices()["azaria"]["model"], "opus")

    def test_a_group_chosen_by_title_alone(self):
        write({"group": {"title": "Bina Solutions Main"}})
        keys = {"dgo:desk:route-model:-100123": "ds", "dgo:desk:route-model:-100999": "opus"}
        self.assertIn("nothing moved, nothing deleted", run.take_kept(run.choices(), lambda: Conn(keys)))
        self.assertEqual(len(keys), 2)
        del keys["dgo:desk:route-model:-100999"]
        self.assertIn("is now azaria.model", run.take_kept(run.choices(), lambda: Conn(keys)), "its one key is its own")
        self.assertEqual((run.choices()["azaria"]["model"], keys), ("ds", {}))

    def test_off_moves_as_off_and_a_redis_away_keeps_the_key(self):
        write({"group": {"chat_id": "-100123"}})
        keys = {"dgo:desk:route-model:-100123": "off"}
        with self.assertRaises(ConnectionError):
            run.take_kept(run.choices(), lambda: Conn(keys, refuse=True))
        self.assertEqual(keys, {"dgo:desk:route-model:-100123": "off"}, "asked again at the next start")
        run.take_kept(run.choices(), lambda: Conn(keys))
        self.assertEqual((run.choices()["azaria"]["model"], keys), ("off", {}))

    def test_the_door_and_the_settings_say_where_the_choice_lives(self):
        with self.assertRaises(ValueError) as e:
            run.server.save_settings({"azaria": {"door": "claude"}})
        self.assertIn("הגדר מודל", str(e.exception))


class BotNameTests(unittest.TestCase):
    # getMe failed three times on 2026-12-11 (URLError); the bot is then still named by its last answer (DGO-2276)

    def test_a_getme_that_fails_names_the_bot_by_its_last_answer(self):
        if os.path.exists(run.BOT_ME):
            os.remove(run.BOT_ME)
        real, office = run._get_me, os.environ.pop("RELAY_BOT_NAMES", None)   # an .env's names are not asked here
        try:
            run._get_me = lambda: {}
            env = {}
            run.bot_identity(env)
            self.assertEqual(env, {}, "no answer ever: no name, never another office's")
            run._get_me = lambda: {"first_name": "Some Bot", "username": "SomeOfficeBot"}
            run.bot_identity({})
            run._get_me = lambda: {}
            env = {}
            run.bot_identity(env)
            self.assertEqual(env, {"RELAY_BOT_USERNAME": "SomeOfficeBot", "RELAY_BOT_NAMES": "Some Bot,SomeOfficeBot"})
            # …and the Shabbat report, whose thread starts before getMe is asked, reads the same kept answer
            import reports
            self.assertEqual(reports.BOT_ME, run.BOT_ME)
            self.assertEqual(reports.kept_bot_names(), {"Some Bot", "SomeOfficeBot"})
        finally:
            run._get_me = real
            if office is not None:
                os.environ["RELAY_BOT_NAMES"] = office

    def test_a_broken_kept_answer_is_no_name_never_a_crash(self):
        os.makedirs(os.path.dirname(run.BOT_ME), exist_ok=True)
        with open(run.BOT_ME, "w", encoding="utf-8") as f:
            f.write("[not an object")
        real = run._get_me
        try:
            run._get_me = lambda: {}
            env = {}
            run.bot_identity(env)
            self.assertEqual(env, {})
        finally:
            run._get_me = real


class SecondReaderTests(unittest.TestCase):
    """The second reader of stage 2: a new office has no session; a relay raised by hand may still answer."""

    def setUp(self):
        # the door is never asked here whether a kept session is still there (session_gone): its own test asks it
        self._gone, run.session_gone = run.session_gone, lambda sid: ""
        self.addCleanup(setattr, run, "session_gone", self._gone)
        os.environ["SESSION_FILE"] = os.path.join(os.environ["AZARIA_GROUP_DATA"], "relay-session-test")
        try:
            os.remove(os.environ["SESSION_FILE"])
        except OSError:
            pass

    def test_a_new_office_opens_its_first_session_with_a_brief_it_can_be_found_by(self):
        briefs, lanes = [], []
        saved = run.relay_group.start_session
        run.relay_group.start_session = lambda text, tp, group=False: lanes.append(group) or briefs.append(text) or "local_first"
        try:
            self.assertEqual(run.first_session({"group": {"title": "G", "chat_id": "-1"}}), "ok")
        finally:
            run.relay_group.start_session = saved
        with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "local_first")
        self.assertTrue(run.relay_group.brief_marker(briefs[0]).startswith("session-"),
                        "a start the door cannot confirm is found by this brief's own marker")
        self.assertEqual(lanes, [True], "the first session is the group's own, ahead of the workers")
        self.assertEqual(run.first_session({"group": {}}), "ok", "kept: never a second first session")

    def keyed(self, files, **kw):
        """A relay folder of its own with `files` ({name: (first line, mtime)}) → run.keyed_session's word, the folder."""
        data = tempfile.mkdtemp()
        os.makedirs(os.path.join(data, "relay"))
        for name, (sid, at) in files.items():
            p = os.path.join(data, "relay", name)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(sid + "\n\n0")
            os.utime(p, (at, at))
        return run.keyed_session(data, **kw), os.path.join(data, "relay")

    def test_a_claude_id_is_the_ds_doors_when_the_apps_default_engine_is_claude(self):
        # the second reader: «ds» runs on the app's default engine, which may be the Claude app itself
        said, folder = self.keyed({"session": ("local_5c0ffee0", 1000)}, chosen="ds", engine_of=lambda: "claude")
        self.assertEqual(self.first(folder, "session.ds"), "local_5c0ffee0")
        asked = []
        said, folder = self.keyed({"session": ("session-abc", 1000)}, chosen="ds",
                                  engine_of=lambda: asked.append(1) or "claude")
        self.assertEqual((self.first(folder, "session.ds"), asked), ("session-abc", []), "a harness id asks nobody")
        said, folder = self.keyed({"session": ("local_5c0ffee0", 1000)}, chosen="ds", engine_of=lambda: "azaria")
        self.assertEqual(self.first(folder, "session.claude"), "local_5c0ffee0", "on the harness, a Claude id is claude's")

    @staticmethod
    def first(folder, name):
        with open(os.path.join(folder, name), encoding="utf-8") as fh:
            return fh.read().splitlines()[0]

    def test_a_change_of_choice_continues_the_session_that_doors_engine_has(self):
        # DGO-3159 (issue a3cc15d8c), 2026-12-10 01:17Z: the choice turned from DeepSeek to Claude, and the relay read
        # the chosen door's `session` — DeepSeek's — on the Claude engine; the open Claude conversation was dropped
        said, folder = self.keyed({"session": ("session-9d451b3a-79ad-43ac-b7e4-afafc38de88e", 1000),
                                   "session.claude": ("pending-70f567bc-12ac-4c70-a045-c74e17d14472", 2000)})
        self.assertIn("session.ds", said)
        self.assertEqual(self.first(folder, "session.ds"), "session-9d451b3a-79ad-43ac-b7e4-afafc38de88e")
        self.assertEqual(self.first(folder, "session.claude"), "pending-70f567bc-12ac-4c70-a045-c74e17d14472",
                         "the Claude door goes on with its own conversation")
        self.assertFalse(os.path.exists(os.path.join(folder, "session")))
        self.assertEqual(run.keyed_session(os.path.dirname(folder)), "", "once")
        write({"group": {"chat_id": "-1"}, "azaria": {"door": "claude"}})
        self.assertTrue(run.env_for(run.choices())["SESSION_FILE"].endswith(os.path.join("relay", "session.claude")))

    def test_the_newer_of_two_files_for_one_door_is_the_one_in_use(self):
        # the HP at 03:55 IL: `session` held the renewed local_749011d1 (the desk in use), session.claude the dropped
        # pending-70f567bc — the newer stays, the older is kept aside, never deleted
        said, folder = self.keyed({"session": ("local_749011d1-223f-47e3-a12e-6405725dfa98", 3000),
                                   "session.claude": ("pending-70f567bc-12ac-4c70-a045-c74e17d14472", 2000)})
        self.assertEqual(self.first(folder, "session.claude"), "local_749011d1-223f-47e3-a12e-6405725dfa98")
        aside = [f for f in os.listdir(folder) if f.startswith("session.claude.bak-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual(self.first(folder, aside[0]), "pending-70f567bc-12ac-4c70-a045-c74e17d14472")
        said, folder = self.keyed({"session": ("local_old", 1000), "session.claude": ("local_new", 2000)})
        self.assertIn("kept aside", said)
        self.assertEqual(self.first(folder, "session.claude"), "local_new")
        self.assertTrue([f for f in os.listdir(folder) if f.startswith("session.bak-")])

    def test_a_session_on_another_door_since_a_providers_limit_is_kept_across_a_restart(self):
        # DGO-3217 (the second reader): the harness's session the limit moved the group to is no Claude id — set aside,
        # the restart would open the group's session on the account that still shows «Need more usage?»
        with open(os.environ["SESSION_FILE"], "w", encoding="utf-8") as fh:
            fh.write("session-harness1\nlocal_old\n1\n\nazaria")
        saved, os.environ["RELAY_ENGINE"] = run.relay_group.start_session, "claude"
        run.relay_group.start_session = lambda *a, **k: self.fail("a session was opened on the refusing account")
        try:
            self.assertEqual(run.first_session({"group": {"title": "G", "chat_id": "-1"}}), "ok")
        finally:
            run.relay_group.start_session = saved
            del os.environ["RELAY_ENGINE"]
        with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "session-harness1")

    def test_another_engines_session_is_set_aside_and_one_of_this_engines_opened(self):
        # DGO-3159 (the answerer's msg 3998): the Claude engine's file held the harness's id, and every message was
        # refused «no-session» — the relay keeps only an id the engine's own app gave
        try:                              # a start another test left in the gap would hold this one (first_session)
            os.remove(os.path.join(os.path.dirname(os.environ["SESSION_FILE"]), "first-start"))
        except OSError:
            pass
        with open(os.environ["SESSION_FILE"], "w", encoding="utf-8") as fh:
            fh.write("session-9d451b3a-79ad-43ac-b7e4-afafc38de88e\n\n0")
        saved, os.environ["RELAY_ENGINE"] = run.relay_group.start_session, "claude"
        run.relay_group.start_session = lambda text, tp, group=False: "pending-f12cb4ba"
        try:
            self.assertEqual(run.first_session({"group": {"title": "G", "chat_id": "-1"}}), "ok")
            self.assertEqual(run.first_session({"group": {}}), "ok", "an id the Claude app gave is kept")
        finally:
            run.relay_group.start_session = saved
            del os.environ["RELAY_ENGINE"]
        with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "pending-f12cb4ba")
        folder, base = os.path.split(os.environ["SESSION_FILE"])
        aside = [f for f in os.listdir(folder) if f.startswith(base + ".bak-") and f.endswith("-dgo3159")]
        self.assertEqual(len(aside), 1, "set aside, never deleted")
        with open(os.path.join(folder, aside[0]), encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith("session-9d451b3a"))
        os.remove(os.path.join(folder, aside[0]))
        self.assertTrue(run.relay_group.engine_holds("session-9d451b3a"), "on the door's own engine any id is its own")

    def test_a_session_its_door_no_longer_has_is_set_aside_never_woken(self):
        # DGO-3338, 12-13 21:20Z: a door change woke session.claude from the day before; the door refused it 404
        # «no-session» for ten minutes. Now the door is asked first; only a 404 is a verdict — on the Claude app's
        # engine only: the harness answers from a list that is partial for minutes after it starts (the reader)
        run.session_gone = self._gone
        self.assertEqual(run.session_gone("session-9d451b3a"), "", "the harness is never asked")
        os.environ["RELAY_ENGINE"] = "claude"
        self.addCleanup(os.environ.pop, "RELAY_ENGINE", None)
        try:
            os.remove(os.path.join(os.path.dirname(os.environ["SESSION_FILE"]), "first-start"))
        except OSError:
            pass
        with open(os.environ["SESSION_FILE"], "w", encoding="utf-8") as fh:
            fh.write("local_53ed0ba2\n\n0")
        asked = []

        def door(code):
            def json_(method, path, body, tp, timeout=60, door=None):
                asked.append(path)
                if code:
                    raise ConnectionError('the agent door: HTTP %d {"code":"no-session"}' % code)
                return {"id": "local_53ed0ba2"}
            return json_
        saved = run.relay_group.door_json, run.relay_group.start_session
        run.relay_group.start_session = lambda text, tp, group=False: "local_fresh"
        try:
            for code in (0, 503):                         # there, or a door that cannot say: kept, as before
                run.relay_group.door_json = door(code)
                self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "ok")
                with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
                    self.assertEqual(fh.read().splitlines()[0], "local_53ed0ba2", code)
            run.relay_group.door_json = door(404)
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "ok")
        finally:
            run.relay_group.door_json, run.relay_group.start_session = saved
        self.assertEqual(asked[-1], "/v1/sessions/local_53ed0ba2?engine=claude", "the Claude app's own list")
        with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "local_fresh", "opened anew")
        folder, base = os.path.split(os.environ["SESSION_FILE"])
        aside = [f for f in os.listdir(folder) if f.startswith(base + ".bak-")]
        self.assertEqual(len(aside), 1, "set aside, never deleted")
        os.remove(os.path.join(folder, aside[0]))
        self.assertEqual(run.session_gone("pending-abc"), "", "a promise is never asked")

    def test_a_first_session_the_door_did_not_open_waits_never_crashes(self):
        saved = run.relay_group.start_session

        def refuse(text, tp, group=False):
            raise ConnectionError("the vault did not give bina-claude's token (HTTP 403)")
        run.relay_group.start_session = refuse
        try:
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
        finally:
            run.relay_group.start_session = saved
        self.assertFalse(os.path.exists(os.environ["SESSION_FILE"]))

    def test_a_start_that_may_have_opened_one_is_looked_for_and_never_repeated_within_the_gap(self):
        tried = os.path.join(os.path.dirname(os.environ["SESSION_FILE"]), "first-start")
        try:
            os.remove(tried)
        except OSError:
            pass
        starts, looked = [], []
        s1, s2 = run.relay_group.start_session, run.relay_group.session_started_since

        def unconfirmed(text, tp, group=False):
            starts.append(text)
            raise ConnectionError('the agent door did not start a session: HTTP 504 "code":"unknown"')
        run.relay_group.start_session = unconfirmed
        run.relay_group.session_started_since = lambda at, tp, tries=6, every=10.0, marker="": looked.append(marker) or ""
        try:
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
            self.assertEqual(len(starts), 1, "never a second first session within the gap")
            self.assertTrue(looked and looked[0].startswith("session-"), "looked for by the first brief's marker")
            run.relay_group.session_started_since = lambda at, tp, tries=6, every=10.0, marker="": "local_late"
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "ok")
            with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
                self.assertEqual(fh.read().splitlines()[0], "local_late", "the late one is kept")
        finally:
            run.relay_group.start_session, run.relay_group.session_started_since = s1, s2

    def test_a_relay_that_said_it_waits_is_still_another_relay(self):
        import time
        now = time.time()
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))
        later = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 300))
        saved = run.server.relay_status
        try:
            run.server.relay_status = lambda r=None: ({"at": old, "next_write_by": later, "settings_from": ""}, "")
            self.assertIn("another relay", run.another_relay(now), "a door call of 750 s is not a stopped relay")
        finally:
            run.server.relay_status = saved

    def test_another_relay_that_still_writes_the_status_holds_this_one(self):
        import time
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 20))
        saved = run.server.relay_status
        try:
            run.server.relay_status = lambda r=None: ({"at": stamp, "settings_from": ""}, "")
            self.assertIn("another relay", run.another_relay(now))
            run.server.relay_status = lambda r=None: ({"at": stamp, "settings_from": "azaria-group"}, "")
            self.assertEqual(run.another_relay(now), "", "its own status from a run before is not another relay")
            old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))
            run.server.relay_status = lambda r=None: ({"at": old, "settings_from": ""}, "")
            self.assertEqual(run.another_relay(now), "", "a relay that stopped writing has stopped")
        finally:
            run.server.relay_status = saved

    def test_the_reports_run_on_their_own_thread_into_the_group_the_office_chose(self):
        write({"group": {"chat_id": "-100777"}, "azaria": {"on": False},
               "reports": [{"id": "door-daily", "on": True, "at": "00:00"}]})
        made, ticks = {}, []

        class Fake:
            def __init__(self, settings_fn, produce, post, path, **kw):
                made.update(settings=settings_fn, produce=produce, post=post, path=path)
                self.zone_name = "UTC"

            def tick(self):
                ticks.append(1)
        saved = (run.reports.Reports, run.relay_group.bot_token, list(run.relay_group.ALIVE))
        sent = []
        run.reports.Reports = Fake
        run.relay_group.bot_token = lambda label: "t"
        try:
            t = run.start_reports()
            for _ in range(50):
                if ticks:
                    break
                t.join(0.05)
            self.assertTrue(ticks, "the scheduler ticks")
            self.assertEqual(t.name, "reports")
            self.assertIn(t.is_alive, run.relay_group.ALIVE, "a dead scheduler is an unhealthy service")
            self.assertEqual(sorted(made["produce"]), ["desk", "door-daily", "herd", "search", "shabbat", "work"])
            self.assertTrue(made["path"].endswith(os.path.join("relay", "reports.json")), "the app's own store")
            run.reports._send, real = (lambda url, body: sent.append(json.loads(body))), run.reports._send
            try:
                made["post"]("שלום")
            finally:
                run.reports._send = real
            self.assertEqual(sent[0]["chat_id"], "-100777", "the group the office chose, by its id")
            # chosen by its title alone: the id THIS app's relay learned for THIS title — never another group's
            write({"group": {"title": "Bina Solutions Main"}})
            saved_rs = run.server.relay_status
            try:
                for st, want in (({"settings_from": "azaria-group", "chat": "Bina Solutions Main", "chat_id": "-1005"},
                                  "-1005"),
                                 ({"settings_from": "azaria-group", "chat": "an earlier group", "chat_id": "-1006"}, None),
                                 ({"settings_from": "", "chat": "Bina Solutions Main", "chat_id": "-1007"}, None)):
                    run.server.relay_status = lambda r=None, st=st: (st, "")
                    sent.clear()
                    run.reports._send = lambda url, body: sent.append(json.loads(body))
                    try:
                        made["post"]("שלום")
                    except run.reports.Waits:
                        pass
                    finally:
                        run.reports._send = real
                    self.assertEqual(sent[0]["chat_id"] if sent else None, want, st)
            finally:
                run.server.relay_status = saved_rs
        finally:
            run.reports.Reports, run.relay_group.bot_token = saved[0], saved[1]
            run.relay_group.ALIVE[:] = saved[2]

    def test_the_service_starts_the_reports_before_it_waits_for_azaria(self):
        # Azaria switched off: the service idles with its reason — and the reports were started before that
        write({"group": {"chat_id": "-100777"}, "azaria": {"on": False}})
        order = []

        class Out(Exception):
            pass

        def idle(c):
            order.append("idle: " + run.why_idle.__wrapped__(c))
            raise Out
        # …and the menu stubbed too: started for real, its thread asked a door that is not here and printed «menu: not
        # set» into whatever test held stdout then — test_say_once's flake (DGO-3095 step 9)
        # …and the item updates' poster (DGO-3317): started for real, its sleep was a test's patched one
        saved = run.start_reports, run.why_idle, run.start_menu, run.start_updates
        run.start_reports = lambda: order.append("reports")
        run.start_menu = lambda: order.append("menu")
        run.start_updates = lambda: order.append("updates")
        idle.__wrapped__ = run.why_idle
        run.why_idle = idle
        try:
            with self.assertRaises(Out):
                run.main()
        finally:
            run.start_reports, run.why_idle, run.start_menu, run.start_updates = saved
        self.assertEqual(order[0], "reports")
        self.assertIn("menu", order)
        self.assertIn("updates", order, "the item updates start with the service, as the reports")
        self.assertNotIn("menu", [t.name for t in threading.enumerate()], "no real menu thread outlives the test")
        self.assertEqual(order[:3], ["reports", "updates", "menu"], "all three before it waits for Azaria")
        self.assertIn("switched off", order[3])


class BalanceWays(unittest.TestCase):
    """DGO-3139: the balance's warning reaches the group as the bot's own line and DGO-2750 as a comment Plane made,
    and its check never holds the watch (the second reader)."""

    def setUp(self):
        self.saved = (run.chat, run.relay_group.tell_group, run.relay_group.bot_token, run.relay_group.commands.Plane,
                      run.balance, run._BALANCE[0])

    def tearDown(self):
        (run.chat, run.relay_group.tell_group, run.relay_group.bot_token, run.relay_group.commands.Plane,
         run.balance, run._BALANCE[0]) = self.saved

    def test_the_group_line_is_the_bots_and_no_group_is_no_line(self):
        told = []
        run.relay_group.bot_token = lambda label: "the-bots-token"
        run.relay_group.tell_group = lambda token, cid, text: told.append((token, cid, text)) or True
        run.chat = lambda: ""
        self.assertFalse(run.say_group("שורה"))
        self.assertEqual(told, [])
        run.chat = lambda: "-100123"
        self.assertTrue(run.say_group("שורה"))
        self.assertEqual(told, [("the-bots-token", "-100123", "שורה")])

    def test_the_item_hears_it_as_a_comment_plane_made(self):
        calls, answers = [], []

        class Plane:
            def call(self, path, body=None, timeout=20):
                calls.append((path, body))
                return answers.pop(0)
        run.relay_group.commands.Plane = Plane
        answers[:] = [{"id": "w1", "project": "p1"}, {"id": "c1"}]
        self.assertTrue(run.note_item("DGO-2750", "a <b>\nשתי"))
        self.assertEqual(calls, [("/work-items/DGO-2750/", None), ("/projects/p1/issues/w1/comments/",
                                                                   {"comment_html": "<p>a &lt;b&gt;</p><p>שתי</p>"})])
        calls.clear()
        answers[:] = [{"id": "w1", "project": {"id": "p2"}}, {}]
        self.assertFalse(run.note_item("DGO-2750", "x"), "a call that made no comment is not «went»")
        self.assertEqual(calls[1][0], "/projects/p2/issues/w1/comments/")
        answers[:] = [{"detail": "not found"}]
        self.assertFalse(run.note_item("DGO-9999999", "x"))

    def test_a_slow_check_never_holds_the_watch_and_runs_once_at_a_time(self):
        gate, started = threading.Event(), []

        class Slow:
            @staticmethod
            def tick(*a, **kw):
                started.append(1)
                gate.wait(10)
        run.balance, run._BALANCE[0] = Slow, None
        run.check_balance()
        run.check_balance()                                   # the first still runs: not a second
        for _ in range(100):
            if started:
                break
            threading.Event().wait(0.01)
        self.assertEqual(started, [1])
        gate.set()
        run._BALANCE[0].join(5)
        self.assertFalse(run._BALANCE[0].is_alive())

    def test_the_refusal_kept_on_its_item_is_in_the_dgos_language(self):
        # DGO-3486: the relay's own line on DGO-2750 was fixed English; now the DGO's language, and still no balance
        import kept_language
        with unittest.mock.patch.object(run.language, "office", return_value="he"):
            he = run.refused_line("deepseek-official", 402)
        with unittest.mock.patch.object(run.language, "office", return_value="en"):
            en = run.refused_line("deepseek-official", 402)
        self.assertIn("מסרב ללשכה: HTTP 402", he)
        self.assertFalse(kept_language.foreign(he, "he"), he)
        self.assertNotIn("יתרה", he)
        self.assertIn("refuses the DGO: HTTP 402", en)
        self.assertNotIn("balance", en)
        self.assertFalse(kept_language.foreign(en, "en"), en)

    def test_the_balance_is_never_said_in_the_group(self):
        # the owner, msg 4714: a provider's balance is not his to hear — DGO-2750 holds it, the group never does
        seen = []

        class Record:
            @staticmethod
            def tick(*a, **kw):
                seen.append(kw)
        run.balance, run._BALANCE[0] = Record, None
        run.check_balance()
        run._BALANCE[0].join(5)
        self.assertEqual(len(seen), 1)
        self.assertIsNone(seen[0].get("say"))
        self.assertIs(seen[0].get("note"), run.note_item)


class ModelChoicesTests(unittest.TestCase):
    """DGO-1512: the screen's list of who answers is a projection the relay rewrites, so it expires — a key with no TTL
    in db0 is what the redis backup hook stops an export over."""

    def test_the_list_is_written_with_a_ttl_its_rewrites_outlive(self):
        wrote = []

        class Rec:
            def cmd(self, *a):
                wrote.append(a)
                return "OK"
        cmds = [{"command": "opus", "description": "Claude Opus"}, {"command": "dgo", "description": "the office"}]
        with unittest.mock.patch.object(run, "redis", Rec):
            run.publish_choices(cmds)
        self.assertEqual(len(wrote), 1)
        verb, key, body, ex, ttl = wrote[0]
        self.assertEqual((verb, key, ex), ("SET", run.server.MODELS_KEY, "EX"))
        self.assertEqual(json.loads(body), [{"v": "opus", "d": "Claude Opus"}])   # the relay's own words stay out
        self.assertGreater(int(ttl), 600 * 3)    # outlives several 600 s passes: an outage never empties the screen
        self.assertLessEqual(int(ttl), 86400)    # and a relay gone for a day takes its list with it

    def test_a_redis_that_refuses_is_said_and_not_raised(self):
        said = []

        class Refuse:
            def cmd(self, *a):
                raise ConnectionError("redis refused: LOADING")
        with unittest.mock.patch.object(run, "redis", Refuse), unittest.mock.patch.object(run, "log", said.append):
            run.publish_choices([{"command": "opus", "description": "x"}])
        self.assertTrue(said and "not published" in said[0])


if __name__ == "__main__":
    unittest.main(verbosity=1)
