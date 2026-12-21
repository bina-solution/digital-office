#!/usr/bin/env python3
"""A provider's limit moves the group's session to ANOTHER door, once, and back when the chosen one answers (DGO-3217):
    python3 apps/azaria-group/relay/test_limit_door.py
Measured on the HP 17.12 23:34Z → 00:13Z: the Claude app's «Need more usage?» dialog held the door; every renewal
(23:45, 23:55, 00:05) asked the same account again and was refused the same way, and the group was deaf 40 minutes
until the account was switched by hand. Here a fake Azaria door (bina-ds) refuses its default Claude app with that
dialog and answers on the office's second Claude Desktop: the renewal goes there, the door is kept, the group reads
one line naming it, and the next renewal tries the chosen door again. Never Azaria's harness and never another engine
(the owner, msg 4613, 12.12: no automatic switch when a provider falls — «זה פשוט מחזיר לי הודעה שמסבירה מה קרה
בקצרה»): with no other Claude Desktop the renewal fails, the session in force stays, and the group is told the limit."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import relay_group     # noqa: E402

# as the relay logged it on 17.12 23:45:04Z (the bina-claude adapter's 409, through bina-ds)
DIALOG = ('the agent door did not start a session: HTTP 409 {"error":"a dialog is up over the app («Need more usage?»)'
          ' — nothing clicked","code":"covered"} "code":"covered"')
REFUSED = ('the agent door did not take the message: HTTP 409 {"error":"a dialog is up over the app («Need more '
           'usage?») — nothing clicked","code":"covered"}')


class FakeDoor:
    """bina-ds as the relay meets it: POST /v1/sessions with {engine, app} → a session of that app, the dialog's 409
    for every app in `refusing`, or `answers[app]` ((status, body)) for another refusal; GET /v1/engine → the door's
    default Claude app."""

    def __init__(self, refusing=("bina-claude",), default_app="bina-claude", answers=None):
        self.posts, self.refusing, self.default_app = [], set(refusing), default_app
        self.answers = dict(answers or {})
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
                if self.path.startswith("/v1/engine"):
                    return self.send(200, {"engine": "claude", "app": door.default_app})
                if self.path.startswith("/v1/models"):     # the harness's catalog: its default model
                    return self.send(200, {"default": {"provider": "harness-provider", "model": "m1"}})
                return self.send(200, {"sessions": []})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
                door.posts.append(body)
                if self.path != "/v1/sessions":
                    return self.send(202, {"accepted": True})
                if body.get("engine") == "azaria":
                    return self.send(201, {"id": "session-harness%d" % len(door.posts)})
                app = body.get("app") or door.default_app
                if app in door.answers:
                    return self.send(*door.answers[app])
                if app in door.refusing:
                    return self.send(409, {"error": "a dialog is up over the app («Need more usage?») — nothing "
                                                    "clicked", "code": "covered"})
                return self.send(201, {"id": "local_%s-%d" % (app, len(door.posts)), "engine": "claude", "app": app})

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def registry(rows) -> str:
    """The compiler's office.apps.json with these Claude apps (app id, he name, en name) enabled."""
    path = os.path.join(tempfile.mkdtemp(), "office.apps.json")
    apps = [{"app": "telegram", "name": "טלגרם", "name_en": "Telegram"}]
    apps += [{"app": a, "name": he, "name_en": en, "agent_api_port": 3091, "agent_api_service": a} for a, he, en in rows]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"apps": apps, "services": []}, fh)
    return path


class LimitDoorTests(unittest.TestCase):

    def setUp(self):
        self.env = {k: os.environ.get(k) for k in ("AGENT_URL", "RELAY_ENGINE", "RELAY_CLAUDE_APP", "OFFICE_APPS_FILE",
                                                   "DROPPED_FILE")}
        os.environ.pop("DROPPED_FILE", None)
        os.environ["RELAY_ENGINE"] = "claude"
        os.environ["RELAY_CLAUDE_APP"] = "bina-claude"
        saved = relay_group.agent_token, relay_group.GROUP_SETTINGS

        def back():
            relay_group.agent_token, relay_group.GROUP_SETTINGS = saved
            for k, v in self.env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(back)
        relay_group.agent_token = lambda *a, **k: "t"
        # the group's chosen model is a Claude one: kept on another Claude app, never handed to the harness
        relay_group.GROUP_SETTINGS = lambda: {"model": "claude-opus-5-5"}
        self.path = os.path.join(tempfile.mkdtemp(), "session")

    def door(self, **kw):
        d = FakeDoor(**kw)
        self.addCleanup(d.close)
        os.environ["AGENT_URL"] = d.url
        return d

    def answerer(self):
        return relay_group.Answerer("local_old", self.path,
                                    lambda text: relay_group.start_session(text, "", group=True))

    def test_the_dialog_refusing_a_message_is_a_session_to_renew(self):
        clock = [2_000_000.0]
        a = relay_group.Answerer("local_old", self.path, lambda t: "x", clock=lambda: clock[0])
        self.assertFalse(a.refused(REFUSED))
        clock[0] += 600
        self.assertTrue(a.refused(REFUSED), "the quota dialog for 10 minutes: due, like any provider's limit")

    def test_a_limit_renews_on_the_offices_other_claude_desktop_never_the_same_account(self):
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2")])
        a = self.answerer()
        old, door = relay_group.renew_on_limit(a, "brief local_old", DIALOG, "")
        self.assertEqual(old, "local_old")
        self.assertEqual(a.session, "local_bina-claude-2-1")
        self.assertEqual(a.door, "bina-claude-2")
        self.assertEqual(door["name"], "קלוד דסקטופ 2")
        self.assertEqual([(p.get("engine"), p.get("app")) for p in d.posts], [("claude", "bina-claude-2")],
                         "the account that showed the dialog is never asked again")
        self.assertEqual(d.posts[0].get("model"), "claude-opus-5-5", "another Claude app keeps the group's model")
        self.assertEqual(relay_group.Answerer("", self.path, None).door, "bina-claude-2", "kept across a restart")

    def test_with_no_other_claude_desktop_no_door_takes_it_and_the_harness_is_never_asked(self):
        # the HP has one Claude Desktop: a447e00fb moved the group to Azaria's harness on the office's default model —
        # another provider and another model, which msg 4613 ruled out (and 6014: a model he did not set)
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop")])
        a = self.answerer()
        with self.assertRaises(ConnectionError):
            relay_group.renew_on_limit(a, "brief local_old", DIALOG, "")
        self.assertEqual(d.posts, [], "no session opened anywhere: not the capped account, never the harness")
        self.assertEqual((a.session, a.door), ("local_old", ""), "the session in force stays")

    def test_the_harness_is_no_door_while_its_default_provider_refuses_the_office(self):
        # the HP, 18.12: DeepSeek, the harness's default, refused the office 402 for 2022 min — a session there opens
        # and answers nothing, and the group would be told «Azaria answers meanwhile»
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop")])
        os.environ["DROPPED_FILE"] = os.path.join(tempfile.mkdtemp(), "dropped.json")
        relay_group.dropped.drop("harness-provider", 402, "Insufficient Balance")
        a = self.answerer()
        with self.assertRaises(ConnectionError):
            relay_group.renew_on_limit(a, "brief local_old", DIALOG, "")
        self.assertEqual(d.posts, [], "no session opened on a door that answers nothing")
        self.assertEqual((a.session, a.door), ("local_old", ""))

    def test_every_door_refusing_raises_and_keeps_the_session(self):
        self.door(refusing=("bina-claude", "bina-claude-2"))
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2")])
        a = self.answerer()
        with self.assertRaises(ConnectionError) as got:
            relay_group.renew_on_limit(a, "brief local_old", DIALOG, "")
        self.assertIn("bina-claude-2", str(got.exception))
        self.assertEqual((a.session, a.door), ("local_old", ""))

    def test_back_on_the_chosen_door_once_it_answers(self):
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2")])
        a = self.answerer()
        relay_group.renew_on_limit(a, "brief local_old", DIALOG, "")
        d.refusing.clear()                           # the account's limit reset
        a.renew("brief back", "back to the chosen door")
        self.assertEqual(a.door, "", "the chosen door again")
        self.assertEqual(d.posts[-1].get("app"), None, "the chosen door is the door's own default, as before")
        self.assertEqual(relay_group.Answerer("", self.path, None).door, "")

    def test_on_a_fallback_its_own_limit_tries_the_chosen_door_then_the_others(self):
        self.door(refusing=("bina-claude", "bina-claude-2"))
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2")])
        a = self.answerer()
        a.door = "bina-claude-2"
        self.assertEqual([x["door"] for x in relay_group.limit_doors(a.door, "")], [],
                         "neither the door in force nor the chosen one (the renewal asks that first, as before) — "
                         "and never the harness (msg 4613)")

    def apps2(self):
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2")])

    def asked(self, d):
        return [(p.get("engine"), p.get("app")) for p in d.posts]

    def test_renew_group_a_limit_on_the_chosen_door_never_asks_it_again(self):
        d = self.door()
        self.apps2()
        a = self.answerer()
        old, fell = relay_group.renew_group(a, "brief local_old", "msg 1 refused for 10 min: " + REFUSED, "")
        self.assertEqual((old, fell["door"], a.door), ("local_old", "bina-claude-2", "bina-claude-2"))
        self.assertIn("הגעת לתקרת השימוש", fell["limit"])
        self.assertEqual(self.asked(d), [("claude", "bina-claude-2")])

    def test_renew_group_another_death_asks_the_chosen_door_and_its_limit_moves_it(self):
        d = self.door()
        self.apps2()
        a = self.answerer()
        old, fell = relay_group.renew_group(a, "brief local_old", "the session is gone: no-session", "")
        self.assertEqual(fell["door"], "bina-claude-2")
        self.assertEqual(self.asked(d), [("claude", None), ("claude", "bina-claude-2")],
                         "the chosen door first (a death that is no limit), then the other account")

    def test_renew_group_an_answering_chosen_door_is_renewed_as_before(self):
        d = self.door(refusing=())
        self.apps2()
        a = self.answerer()
        old, fell = relay_group.renew_group(a, "brief local_old", "the session is gone: no-session", "")
        self.assertIsNone(fell)
        self.assertEqual((a.door, self.asked(d)), ("", [("claude", None)]))

    def test_renew_group_back_asks_only_the_chosen_door_and_leaves_the_fallback_untouched(self):
        d = self.door()
        self.apps2()
        a = self.answerer()
        relay_group.renew_group(a, "brief local_old", REFUSED, "")
        session, at, n = a.session, a.renewed_at, len(d.posts)
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief back", "back to the chosen door", "", back=True)
        self.assertEqual(self.asked(d)[n:], [("claude", None)], "only the chosen door")
        self.assertEqual((a.session, a.door, a.renewed_at), (session, "bina-claude-2", at),
                         "a refused probe never delays the fallback's own renewal")

    def test_renew_group_on_a_fallback_its_limit_asks_the_chosen_door_first_then_the_others(self):
        d = self.door(refusing=("bina-claude", "bina-claude-2"))
        self.apps2()
        a = self.answerer()
        a.session, a.door = "local_bina-claude-2-9", "bina-claude-2"
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief", "msg 2 refused for 10 min: " + REFUSED, "")
        self.assertEqual(self.asked(d), [("claude", None)],
                         "the chosen door may be back; the door in force showed the limit, never asked; no harness")
        self.assertEqual((a.session, a.door), ("local_bina-claude-2-9", "bina-claude-2"), "the session in force stays")

    def test_a_group_left_on_the_harness_is_not_renewed_there_while_the_chosen_account_is_capped(self):
        # a state written before the harness stopped being a door (a447e00fb): on the harness, its session died of
        # something else, the chosen account still shows the dialog — the chosen door is asked (the way back) and nothing
        # else: the harness is another provider (msg 4613), so the group is told the limit instead
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop")])
        a = self.answerer()
        a.session, a.door = "session-harness0", "azaria"
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief", "the session is gone: no-session", "")
        self.assertEqual(self.asked(d), [("claude", None)], "the chosen door first (the way back), never the harness")

    def test_on_a_fallback_its_limit_with_the_chosen_app_down_goes_to_the_others(self):
        # the second reader: the chosen app restarting (502 no-app) kept the group on an account that refuses everything
        d = self.door(refusing=("bina-claude-2",),
                      answers={"bina-claude": (502, {"error": "the app is not running", "code": "no-app"})})
        self.apps2()
        a = self.answerer()
        a.session, a.door = "local_bina-claude-2-9", "bina-claude-2"
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief", "msg 2 refused for 10 min: " + REFUSED, "")
        self.assertEqual(self.asked(d), [("claude", None)],
                         "the chosen door, which sent nothing — never the account in force, never the harness")
        self.assertEqual(a.door, "bina-claude-2")

    def test_a_start_that_may_have_opened_a_session_asks_no_other_door(self):
        # the second reader: «Return pressed, but no new session shows the text yet» — the session may be there, and a
        # second door would open a second session working the same brief
        saved = relay_group.session_started_since
        relay_group.session_started_since = lambda *a, **k: ""
        self.addCleanup(setattr, relay_group, "session_started_since", saved)
        d = self.door(answers={"bina-claude-2": (502, {"error": "Return pressed, but no new session shows the text yet",
                                                       "code": "not-confirmed"})})
        self.apps2()
        a = self.answerer()
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief local_old", REFUSED, "")
        self.assertEqual(self.asked(d), [("claude", "bina-claude-2")], "the harness is not asked in the same round")
        self.assertEqual((a.session, a.door), ("local_old", ""))

    def test_back_to_a_harness_whose_provider_refuses_the_office_is_not_asked(self):
        # the second reader: the group's chosen model on the harness, its provider spent — the probe opened a session
        # there, the group went back to a door that answers nothing, and heard «back»
        d = self.door()
        self.apps2()
        os.environ["RELAY_ENGINE"] = "azaria"
        os.environ["DROPPED_FILE"] = os.path.join(tempfile.mkdtemp(), "dropped.json")
        relay_group.dropped.drop("harness-provider", 402, "Insufficient Balance")
        a = self.answerer()
        a.session, a.door = "local_bina-claude-3", "bina-claude"
        at = a.renewed_at
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief back", "back to the chosen door", "", back=True)
        self.assertEqual(d.posts, [], "no session opened on the harness")
        self.assertEqual((a.session, a.door, a.renewed_at), ("local_bina-claude-3", "bina-claude", at))

    def test_the_claude_doors_own_usage_limit_code_is_a_limit_and_the_chain_goes_on(self):
        # the second reader: bina-claude refuses a capped account 402 «usage-limit» (DGO-3091), in words that may name
        # no cap — read as no limit, the chain stopped at the second Desktop and its renewal never left the account
        capped = (402, {"error": "the account's usage limit: the app took the message and refused it until 19:10",
                        "code": "usage-limit"})
        clock = [2_000_000.0]
        a = relay_group.Answerer("local_old", self.path, lambda t: "x", clock=lambda: clock[0])
        refused = ('the agent door did not take the message: HTTP 402 {"error":"the account\'s usage limit: the app took '
                   'the message and refused it until 19:10","code":"usage-limit"}')
        self.assertTrue(relay_group.limit_of(refused))
        self.assertFalse(a.refused(refused))
        clock[0] += 600
        self.assertTrue(a.refused(refused), "the account's limit for 10 minutes: due, like the dialog")
        d = self.door(answers={"bina-claude-2": capped})
        self.apps2()
        a = self.answerer()
        with self.assertRaises(ConnectionError) as got:
            relay_group.renew_group(a, "brief local_old", refused, "")
        self.assertIn("no other door took", str(got.exception),
                      "read as a limit, the chain ends — not «may have started», which would stop the next door too")
        self.assertEqual(self.asked(d), [("claude", "bina-claude-2")],
                         "the chain ends at the last Claude Desktop: never the harness (msg 4613)")

    def test_the_groups_line_names_the_limit_when_the_renewal_began_for_another_reason(self):
        # the second reader: a session that died of something else, the chosen account behind its dialog, no other
        # Claude Desktop — the error carried only «the office has no other door», and the group read «we are on it»
        d = self.door()
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop")])
        a = self.answerer()
        with self.assertRaises(ConnectionError) as got:
            relay_group.renew_group(a, "brief", "the session is gone: no-session", "")
        self.assertEqual(self.asked(d), [("claude", None)])
        line = relay_group.stuck_text(2_000_000.0, "%s · %s" % (got.exception, "the session is gone: no-session"))
        self.assertIn(relay_group.limit_of(DIALOG).lstrip("⛔ "), line, "the one line names the limit")
        self.assertEqual(line.count("\n"), 0)

    def test_a_harness_chosen_whose_provider_refuses_has_no_claude_desktop_stand_in(self):
        # the group's chosen model on the harness, its provider spent: no Claude Desktop answers instead — another
        # provider and another model (msg 4613); a session the group was left on by an older fallback is not renewed
        # on that other engine either: the renewal fails and the group is told
        d = self.door(refusing=())
        self.apps2()
        os.environ["RELAY_ENGINE"] = "azaria"
        os.environ["DROPPED_FILE"] = os.path.join(tempfile.mkdtemp(), "dropped.json")
        relay_group.dropped.drop("harness-provider", 402, "Insufficient Balance")
        self.assertEqual(relay_group.limit_doors("", ""), [], "no door of another engine")
        a = self.answerer()
        a.session, a.door = "local_bina-claude-3", "bina-claude"
        with self.assertRaises(ConnectionError):
            relay_group.renew_group(a, "brief", "the session is gone: no-session", "")
        self.assertEqual(d.posts, [], "nothing opened: not the spent harness, not a Claude Desktop")
        self.assertEqual((a.session, a.door), ("local_bina-claude-3", "bina-claude"))

    def test_a_death_that_is_no_limit_renews_on_the_door_in_force_first(self):
        # the second reader: on the second Desktop, its session died of something else — the registry's first Desktop
        # took it instead, and the group read «⛔ … meanwhile Claude Desktop answers» with no limit hit. Here the
        # chosen account is still capped: the chosen door is asked (the way back), then the door in force again —
        # ahead of the office's other Desktop, which comes first in the registry
        d = self.door(refusing=("bina-claude",))
        os.environ["OFFICE_APPS_FILE"] = registry([("bina-claude", "קלוד דסקטופ", "Claude Desktop"),
                                                    ("bina-claude-2", "קלוד דסקטופ 2", "Claude Desktop 2"),
                                                    ("bina-claude-3", "קלוד דסקטופ 3", "Claude Desktop 3")])
        a = self.answerer()
        a.session, a.door = "local_bina-claude-3-9", "bina-claude-3"
        old, fell = relay_group.renew_group(a, "brief", "the session is gone: no-session", "")
        self.assertEqual((fell["door"], a.door), ("bina-claude-3", "bina-claude-3"))
        self.assertEqual(self.asked(d), [("claude", None), ("claude", "bina-claude-3")])

    def test_the_group_reads_one_line_with_the_door_and_the_reset(self):
        cap = relay_group.limit_of("You've hit your weekly limit · resets Dec 15, 4pm (Asia/Jerusalem)")
        line = relay_group.fell_text(cap, "קלוד דסקטופ 2")
        self.assertEqual(line.count("\n"), 0)
        self.assertIn("קלוד דסקטופ 2", line)
        self.assertIn("Dec 15, 4pm", line)
        self.assertIn("קלוד דסקטופ", relay_group.back_text("קלוד דסקטופ"))


if __name__ == "__main__":
    unittest.main()
