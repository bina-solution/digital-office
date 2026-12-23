#!/usr/bin/env python3
"""A family is chosen from the models the Claude app's picker SETS, not from every model its catalog names (DGO-3967):
    python3 apps/azaria-group/relay/test_unset_model.py
Measured on Examplef, 2026-12-22: at 03:30Z Claude Code's model cache gained claude-opus-5-6 while the app itself held
«Opus 5.6 (disabled) — Update to 2.1.354+». The group's model was «opus», route.newest chose claude-opus-5-6, and every
~80 s the door answered HTTP 409 «the model Opus 5.6 could not be set (the button reads 'Model: Opus 5.5 Medium', not
'Model: Opus 5.6')» — the group stood 22 minutes. Here a fake door answers exactly that: two starts are refused
(STRIKES — one slow read-back of the app must not hide a model it offers), the model is kept aside (route.not_offered),
and every start after — the group's own and a lane's — opens on claude-opus-5-5. A passing refusal (the app's tree not
here) counts nothing; strikes further apart than STRIKE_S keep nothing; the refusal is shared through its file and ends
after UNSET_S; a model set aside is said as that. And the owner's «/model opus» and «set  model opus» in a client office's group (ED, his id) are commands
there once the office declares the herd's owner (DGO-3869), never words to the answerer."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands       # noqa: E402
import lanes          # noqa: E402
import relay_group    # noqa: E402
import route          # noqa: E402
from test_desk import own_settings  # noqa: E402
from test_route import CATALOG  # noqa: E402 — the office's providers beside the app's models, as bina-ds lists them

#: Examplef's Claude models as its door listed them after 03:30Z (bina-claude catalog(): the cache's first-party ones)
EXF_IDS = ["claude-opus-5-6", "claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-6", "claude-sonnet-5-5",
           "claude-haiku-5-5", "claude-fable-5-1", "claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-opus-5",
           "claude-fable-5", "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6"]
EXF_DOC = dict(CATALOG, models=[{"id": i, "section": "main"} for i in EXF_IDS])
#: the door's answer, as azaria-group-relay-examplef logged it at 03:46:25Z
NOT_OFFERED = {"error": "nothing was sent: the model Opus 5.6 could not be set (the button reads 'Model: Opus 5.5 "
                        "Medium', not 'Model: Opus 5.6') — nothing was sent on another"}
#: a passing refusal of the same drive (choose_model): no verdict on the model
PASSING = {"error": "nothing was sent: the model Opus 5.6 could not be set: the app's tree is not here — nothing was "
                    "sent on another"}
OWNER = "249080408"          # «ED» in Examplef's group: the herd's owner (issues/a-client-offices-group-hears-no-…)


class FakeDoor:
    """The Claude app's door as Examplef's answered: GET /v1/models → EXF_DOC; POST /v1/sessions on a model in
    `refuse` → 409 with refuse[model]; any other → a new session."""

    def __init__(self, refuse):
        self.posts, self.refuse = [], dict(refuse)
        door = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, doc):
                raw = json.dumps(doc).encode()
                self.send_response(code)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path.startswith("/v1/models"):
                    return self.send(200, EXF_DOC)
                return self.send(200, {"sessions": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                door.posts.append(body)
                if body.get("model") in door.refuse:
                    return self.send(409, door.refuse[body["model"]])
                return self.send(201, {"id": "local_%d" % len(door.posts)})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def fresh_unset(test):
    """A refusal file of this test's own, and nothing remembered in the process."""
    saved = route.UNSET_FILE
    route.UNSET_FILE = os.path.join(tempfile.mkdtemp(), "models-unset.json")
    route._UNSET.update(at=0.0, map={}, strikes={})

    def back():
        route.UNSET_FILE = saved
        route._UNSET.update(at=0.0, map={}, strikes={})
    test.addCleanup(back)


class UnsetModelTests(unittest.TestCase):

    def setUp(self):
        fresh_unset(self)
        self.addCleanup(route._CACHE.update, doc=None, at=0.0)
        route._CACHE.update(doc=None, at=0.0)

    def test_the_picker_s_refusal_moves_the_family_to_the_newest_it_sets(self):
        self.assertEqual(route.resolve("opus", EXF_DOC), {"provider": "claude", "model": "claude-opus-5-6"})
        self.assertFalse(route.not_offered("claude-opus-5-6", json.dumps(NOT_OFFERED)), "one strike hides nothing")
        self.assertEqual(route.resolve("opus", EXF_DOC)["model"], "claude-opus-5-6")
        self.assertTrue(route.not_offered("claude-opus-5-6", json.dumps(NOT_OFFERED)))
        self.assertEqual(route.resolve("opus", EXF_DOC), {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual(route.session_pick("opus", EXF_DOC, "claude"), ({"model": "claude-opus-5-5"}, ""))
        self.assertEqual(route.resolve("sonnet", EXF_DOC)["model"], "claude-sonnet-5-6", "only the refused one leaves")
        self.assertNotIn("claude-opus-5-6", route.claude_models(EXF_DOC))

    def test_a_passing_refusal_keeps_nothing(self):
        for why in (PASSING["error"], "the model Opus 5.6 could not be set (unknown) — nothing was sent on another",
                    "a dialog is up over the app («Need more usage?») — nothing clicked", ""):
            for _ in range(route.STRIKES + 1):
                self.assertFalse(route.not_offered("claude-opus-5-6", why), why)
        self.assertEqual(route.resolve("opus", EXF_DOC)["model"], "claude-opus-5-6")
        self.assertFalse(os.path.exists(route.UNSET_FILE))

    def test_the_refusal_is_shared_by_file_and_ends_after_unset_s(self):
        now = 1_800_000_000.0
        self.assertFalse(route.not_offered("claude-opus-5-6", NOT_OFFERED["error"], now=now))
        route._UNSET.update(at=0.0, map={}, strikes={})   # another process: it knows only the file — the strike too
        self.assertTrue(route.not_offered("claude-opus-5-6", NOT_OFFERED["error"], now=now + 60))
        route._UNSET.update(at=0.0, map={}, strikes={})
        self.assertIn("claude-opus-5-6", route.unset_models(now + 70))
        self.assertEqual(route.unset_models(now + 60 + route.UNSET_S + 10), {}, "an updated app is asked again")

    def test_strikes_further_apart_than_strike_s_keep_nothing(self):
        now = 1_800_000_000.0
        for i in range(3):
            self.assertFalse(route.not_offered("claude-opus-5-6", NOT_OFFERED["error"],
                                               now=now + i * (route.STRIKE_S + 1)))
        self.assertEqual(route.unset_models(now + 3 * route.STRIKE_S), {})

    def test_a_model_set_aside_is_said_as_that(self):
        for _ in range(route.STRIKES):
            route.not_offered("claude-opus-5-6", NOT_OFFERED["error"])
        pick, why = route.session_pick("claude-opus-5-6", EXF_DOC, "claude")
        self.assertEqual(pick, {})
        self.assertIn("not offered by the Claude app's picker (claude-opus-5-6", why)
        self.assertFalse(why.startswith("not checked"), "never read as a list that did not come")

    def test_a_lane_s_family_skips_what_the_app_does_not_set(self):
        cat = [{"id": i} for i in EXF_IDS]
        self.assertEqual(lanes.model_of("opus", cat), "claude-opus-5-6")
        self.assertEqual(lanes.model_of("opus", cat, {"claude-opus-5-6"}), "claude-opus-5-5")
        self.assertEqual(lanes.model_of("claude-opus-5-6", cat, {"CLAUDE-OPUS-5-6"}), "", "never opened on it")
        for _ in range(route.STRIKES):
            route.not_offered("claude-opus-5-6", NOT_OFFERED["error"])
        saved = os.environ.get("DESK_LANES")
        os.environ["DESK_LANES"] = "opus,sonnet"
        self.addCleanup(lambda: os.environ.pop("DESK_LANES") if saved is None else os.environ.update(DESK_LANES=saved))
        ln = relay_group.desk_lanes("")
        self.assertIsNotNone(ln)
        self.assertEqual(lanes.model_of("opus", cat, ln.unset()), "claude-opus-5-5", "the relay hands the lanes the set")


class GroupSessionTests(unittest.TestCase):
    """The group's own session, as run.py opens it (start_session with group=True, its model from group_pick)."""

    def setUp(self):
        fresh_unset(self)
        self.addCleanup(route._CACHE.update, doc=None, at=0.0)
        route._CACHE.update(doc=None, at=0.0)
        keys = ("AGENT_URL", "RELAY_ENGINE")
        env = {k: os.environ.get(k) for k in keys}
        saved = relay_group.agent_token, relay_group.GROUP_SETTINGS

        def back():
            relay_group.agent_token, relay_group.GROUP_SETTINGS = saved
            for k, v in env.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.addCleanup(back)
        relay_group.agent_token = lambda *a, **k: "t"
        relay_group.GROUP_SETTINGS = lambda: relay_group.group_pick("")[1]
        os.environ["RELAY_ENGINE"] = "claude"
        own_settings(self, "opus")
        self.door = FakeDoor({"claude-opus-5-6": NOT_OFFERED})
        self.addCleanup(self.door.close)
        os.environ["AGENT_URL"] = self.door.url

    def test_two_refusals_then_the_newest_opus_the_app_sets_never_a_loop(self):
        for _ in range(route.STRIKES):
            with self.assertRaises(ConnectionError) as e:
                relay_group.start_session("brief", "", group=True)
            self.assertIn("could not be set", str(e.exception))
            self.assertEqual(self.door.posts[-1]["model"], "claude-opus-5-6")
        for _ in range(3):                                # the next minute, and every one after it
            self.assertTrue(relay_group.start_session("brief", "", group=True).startswith("local_"))
            self.assertEqual(self.door.posts[-1]["model"], "claude-opus-5-5")
        self.assertEqual([p["model"] for p in self.door.posts].count("claude-opus-5-6"), route.STRIKES)

    def test_a_passing_refusal_tries_the_same_model_again(self):
        self.door.refuse["claude-opus-5-6"] = PASSING
        for _ in range(route.STRIKES + 1):
            with self.assertRaises(ConnectionError):
                relay_group.start_session("brief", "", group=True)
        self.assertEqual([p["model"] for p in self.door.posts], ["claude-opus-5-6"] * (route.STRIKES + 1))


class OwnerCommandTests(unittest.TestCase):
    """Examplef's msgs 228–229 (03:14–03:15Z): «set  model opus» and «/model opus» from ED went to the answerer as
    words. The relay there predates DGO-3869 and its .env has no GROUP_HERD_OWNER_IDS; on this line, with the key the
    converge writes, both are the group's model command."""

    def msg(self, text):
        return {"chat_id": -1001234567893, "message_id": 229, "sender": "ED", "sender_id": int(OWNER), "out": False,
                "text": text, "reply_to": None}

    def setUp(self):
        saved = os.environ.get("GROUP_HERD_OWNER_IDS")
        self.addCleanup(lambda: os.environ.pop("GROUP_HERD_OWNER_IDS", None) if saved is None
                        else os.environ.update(GROUP_HERD_OWNER_IDS=saved))

    def test_the_herd_owner_s_model_words_are_a_command_in_a_client_group(self):
        os.environ["GROUP_HERD_OWNER_IDS"] = OWNER
        for text in ("/model opus", "set  model opus"):
            self.assertEqual(commands.parse(self.msg(text)), ("model", "opus"), text)
        self.assertIsNone(commands.parse(self.msg("Hi opus go over willis messages")))

    def test_with_no_owner_declared_it_is_answered_in_one_line_never_handed_on(self):
        os.environ.pop("GROUP_HERD_OWNER_IDS", None)
        self.assertIsNone(commands.parse(self.msg("/model opus")))
        self.assertEqual(commands.refused(self.msg("/model opus")), "model")


if __name__ == "__main__":
    unittest.main(verbosity=2)
