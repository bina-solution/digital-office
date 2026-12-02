#!/usr/bin/env python3
"""«@<provider> …» in the group (route.py, DGO-2753), without redis, the agent door or Telegram:
    python3 apps/azaria-group/relay/test_route.py
What is asked (the owner, msg 2560): «@deepseek» — or any provider or model the office has connected — at the start of
a message sends it to a session on that model, which acts on it and answers in the group. So: the names come from the
door's catalog and nothing else; the message gets its own session on its own model (a local one on the office's local
preset), and is never handed to the answerer; its last words are the reply; a refusal (DeepSeek's 402 and 401, measured
2026-11-30) is one plain line, never with an address in it; a name nothing answers to gets one line with the names that
do, and still reaches the answerer (a person's @mention); the desk records it, holds it out of the sweep and the lanes
while the session works, lets it go with the reason, and gets it back at once when the route breaks or runs out of
time; a replay never opens a second session; and the office's default model is never left on a route's model, a failed
select included (DGO-1731) — and when it may have been, the board says so."""
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commands      # noqa: E402
import desk          # noqa: E402
import lanes         # noqa: E402
import route         # noqa: E402
from test_commands import Bot, Redis, ev   # noqa: E402
from test_desk import GROUP                # noqa: E402

DELL = "dgo-ollama-portable-ubuntu"
QWEN = "qwen3:4b-instruct-2507-q4_K_M"
#: the catalog as the HP's door answered it on 2026-11-30 (`./dgo agent models --json`), its models trimmed
CATALOG = {"default": {"provider": DELL, "model": QWEN},
           "routableProviders": ["deepseek-official", DELL, "dgo-ollama-exampleu"],
           "groups": [{"id": "deepseek-official", "name": "DeepSeek",
                       "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]},
                      {"id": DELL, "name": "מודל מקומי · portable-ubuntu",
                       "models": [{"id": QWEN}, {"id": "qwen3:1.7b"}, {"id": "gemma4:e4b"}, {"id": "qwen3.5:2b"}]},
                      {"id": "dgo-ollama-exampleu", "name": "מודל מקומי · exampleu",
                       "models": [{"id": "qwen3.5:4b"}, {"id": "qwen3.5:2b"}]}]}
PRESETS = {"presets": [{"id": "azaria", "isDefault": True}, {"id": "raphael"}, {"id": "azaria-local"}]}
#: a turn DeepSeek refused, as the door showed session-9c7fafbc… at 06:52:27Z
REFUSED = [{"type": "turn.start", "turn": 1}, {"type": "user", "text": "…"}, {"type": "step.start"},
           {"type": "turn.end", "turn": 1, "reason": {"kind": "error", "error": {
               "message": "Insufficient Balance (request_id: df536c38-0f51-4bf1-97a8-ada44d74a8a6)", "code": "QUOTA",
               "status": 402}}}]
#: the Dell's qwen3:4b on the office's full preset, measured 12:50→13:07Z: 17 minutes, then nothing said
FULL = [{"type": "turn.start", "turn": 1}, {"type": "user", "text": "…"}, {"type": "step.start"}, {"type": "step.end"},
        {"type": "turn.end", "turn": 1, "reason": {"kind": "max-tokens"}}]


def answered(*texts):
    return ([{"type": "turn.start", "turn": 1}, {"type": "user", "text": "…"}]
            + [{"type": "assistant", "text": t} for t in texts] + [{"type": "turn.end", "turn": 1, "reason": None}])


class Door:
    """The agent door (bina-ds agent.v1) in memory. `saves`: a select also saves the default, as the harness does
    today (DGO-1731); `events`: what a session's turn shows, by the model it runs on; `presets`: the door's presets."""

    def __init__(self, catalog=None, saves=True, events=None, down=False, presets=PRESETS):
        self.catalog = json.loads(json.dumps(CATALOG if catalog is None else catalog))
        self.saves, self.down, self.presets = saves, down, presets
        self.events = events or {}
        self.sessions, self.calls, self.sent, self.cancelled = {}, [], {}, []
        self.select_fails = False

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.down:
            raise ConnectionError("the agent door: HTTP 502 nothing was sent")
        if (method, path) == ("GET", "/v1/models"):
            return json.loads(json.dumps(self.catalog))
        if (method, path) == ("GET", "/v1/presets"):
            if self.presets is None:
                raise ConnectionError("the agent door: HTTP 404 no route")
            return self.presets
        if (method, path) == ("POST", "/v1/sessions"):
            sid = "session-%d" % (len(self.sessions) + 1)
            d = self.catalog.get("default") or {}
            self.sessions[sid] = {"body": body, "model": (d.get("provider"), d.get("model")), "archived": False}
            return {"id": sid, "preset": body.get("preset") or "azaria"}
        sid, _, sub = path[len("/v1/sessions/"):].partition("/")
        s = self.sessions[sid]
        if method == "POST" and sub == "model":
            if self.saves:                     # the harness saves the default, then (maybe) fails — server.mjs:556
                self.catalog["default"] = {"provider": body["provider"], "model": body["model"]}
            if self.select_fails:
                raise ConnectionError("the agent door: HTTP 502 the harness timed out")
            s["model"] = (body["provider"], body["model"])
            return {"id": sid, "provider": body["provider"], "model": body["model"], "default": "kept"}
        if method == "POST" and sub == "messages":
            self.sent[sid] = body["text"]
            return {"accepted": True, "id": sid}
        if method == "POST" and sub == "archive":
            s["archived"] = True
            return {"id": sid, "archived": True}
        if method == "POST" and sub == "cancel":
            self.cancelled.append(sid)
            return {"accepted": True, "id": sid}
        if method == "GET" and sub == "":
            return {"id": sid, "running": False}
        if method == "GET" and sub.startswith("messages"):
            if sid not in self.sent:
                return {"events": []}
            return {"events": self.events.get(s["model"][0], answered("בוצע."))}
        raise AssertionError("unexpected door call %s %s" % (method, path))

    def models_selected(self):
        return [(p, b["provider"], b["model"]) for m, p, b in self.calls if m == "POST" and p.endswith("/model")]


class Ctx(commands.Context):
    def __init__(self, r, door, bot=None):
        self.delivered, self.board = [], []
        super().__init__(redis_fn=lambda: r, deliver=self.delivered.append, bot=bot or Bot(), door=door,
                         pause=lambda s: None, notify=lambda *a: self.board.append(a))


def take(r, e, ctx, line="TG: ED 12:00 UTC msg N …", clock=None):
    """commands.take, then wait for the route's thread (it opens a session and follows it in its own)."""
    done = threading.Event()
    orig = route.run

    def wrapped(*a, **k):
        try:
            orig(*a, **dict(k, pause=lambda s: None, **({"clock": clock} if clock else {})))
        finally:
            done.set()
    route.run = wrapped
    try:
        got = commands.take(r, e, line, ctx)
        if got and got.get("deliver") is False and not got.get("kept_out") and not got.get("note"):
            assert done.wait(10), "the route's thread did not end"
        return got
    finally:
        route.run = orig


def record(r, mid, text, **kw):
    e = ev(mid, text, **kw)
    desk.create(r, desk.new_record(e["data"], e["at"]))
    return e


def fresh():
    route._CACHE.update(doc=None, at=0.0)


class Parse(unittest.TestCase):
    def test_the_first_word_names_the_model(self):
        self.assertEqual(route.parse("@deepseek תתקין את סטודיו הווידאו"), ("deepseek", "תתקין את סטודיו הווידאו"))
        self.assertEqual(route.parse("＠deepseek: מה המצב?"), ("deepseek", "מה המצב?"))     # a phone's full-width at
        self.assertEqual(route.parse("@qwen3:1.7b. תענה"), ("qwen3:1.7b", "תענה"))
        self.assertEqual(route.parse("@deepseek-official/deepseek-v4-pro x"), ("deepseek-official/deepseek-v4-pro", "x"))
        self.assertEqual(route.parse("@deepseekתתקין"), ("deepseek", "תתקין"))
        self.assertEqual(route.parse("@deepseek:https://x.com/a b"), ("deepseek", "https://x.com/a b"))
        self.assertEqual(route.parse("@deepseek"), ("deepseek", ""))

    def test_anything_else_is_not_a_route(self):
        self.assertIsNone(route.parse("תשאל את @deepseek"))                  # not the first word
        self.assertIsNone(route.parse("עזריה, מה המצב"))
        self.assertIsNone(route.parse("@ hi"))
        self.assertIsNone(route.parse("@user@example.com שלחתי"))             # an address, not a model
        # the bot's own @username is a message to the answerer (relay_group.addressed), never a model
        self.assertIsNone(route.parse("@BinaSolutionsAgentBot מה המצב", "BinaSolutionsAgentBot"))
        os.environ["RELAY_BOT_USERNAME"] = "BinaSolutionsAgentBot"
        try:
            self.assertIsNone(commands.routed({"text": "@binasolutionsagentbot hi"}))
            self.assertEqual(commands.routed({"text": "@exampleu hi"}), ("exampleu", "hi"))
        finally:
            del os.environ["RELAY_BOT_USERNAME"]

    def test_the_addressed_mode_takes_only_a_connected_name(self):
        fresh()
        ctx = Ctx(Redis(), Door())
        self.assertEqual(commands.routed({"text": "@exampleu hi"}, ctx), ("exampleu", "hi"))
        self.assertIsNone(commands.routed({"text": "@moshe_cohen תבדוק"}, ctx))      # a person's @mention
        fresh()
        self.assertIsNone(commands.routed({"text": "@exampleu hi"}, Ctx(Redis(), Door(down=True))))
        self.assertIsNone(commands.routed({"text": "@exampleu hi"}, Ctx(Redis(), None)))


class Resolve(unittest.TestCase):
    def pick(self, name, doc=CATALOG):
        got = route.resolve(name, doc)
        return "%s/%s" % (got["provider"], got["model"]) if got else ""

    def test_a_provider_by_any_run_of_its_name(self):
        self.assertEqual(self.pick("deepseek"), "deepseek-official/deepseek-flash")          # its first model
        self.assertEqual(self.pick("DeepSeek-Official"), "deepseek-official/deepseek-flash")
        self.assertEqual(self.pick("exampleu"), "dgo-ollama-exampleu/qwen3.5:4b")
        # the provider that holds the office's default runs on the default's own model — a route that selects nothing
        self.assertEqual(self.pick("portable-ubuntu"), DELL + "/" + QWEN)
        # a name two providers answer to goes to the one that holds the default
        self.assertEqual(self.pick("ollama"), DELL + "/" + QWEN)

    def test_a_model_by_its_id_or_family(self):
        self.assertEqual(self.pick("deepseek-v4-pro"), "deepseek-official/deepseek-v4-pro")
        self.assertEqual(self.pick("qwen3:1.7b"), DELL + "/qwen3:1.7b")
        self.assertEqual(self.pick("qwen3.5:2b"), DELL + "/qwen3.5:2b")                 # both have it: the default's first
        self.assertEqual(self.pick("gemma4"), DELL + "/gemma4:e4b")
        self.assertEqual(self.pick("dgo-ollama-exampleu/qwen3.5:2b"), "dgo-ollama-exampleu/qwen3.5:2b")
        self.assertEqual(self.pick("exampleu/qwen3.5:2b"), "dgo-ollama-exampleu/qwen3.5:2b")  # a short name works there too

    def test_a_providers_own_id_wins_over_a_run_of_another(self):
        doc = {"default": {"provider": "dgo-ollama-exampleu", "model": "m2"},
               "groups": [{"id": "ollama", "models": [{"id": "m1"}]}, {"id": "dgo-ollama-exampleu", "models": [{"id": "m2"}]}]}
        self.assertEqual(self.pick("ollama", doc), "ollama/m1")
        line = route.names_line("x", doc)
        for pid in ("ollama", "dgo-ollama-exampleu"):                          # every name it shows routes back to it
            self.assertTrue(any(route.resolve(n, doc).get("provider") == pid
                                for n in (pid, route.short(pid, ["ollama", "dgo-ollama-exampleu"])) if ("@" + n) in line))

    def test_only_what_is_connected_now(self):
        self.assertEqual(self.pick("gpt"), "")
        self.assertEqual(self.pick("deepseek-official/no-such-model"), "")
        gone = dict(CATALOG, routableProviders=[DELL])                     # the door can no longer route to DeepSeek
        self.assertEqual(self.pick("deepseek", gone), "")
        self.assertEqual(route.resolve("deepseek", {"models": [{"id": "claude-opus-5-5"}]}), {})   # a Claude door

    def test_the_names_come_from_the_catalog_never_a_list(self):
        line = route.names_line("gpt", CATALOG)
        for name in ("@deepseek-official⁩ (DeepSeek)", "@portable-ubuntu⁩", "@exampleu⁩"):
            self.assertIn(name, line)
        self.assertNotIn("@dgo", line)                                        # the office's prefix is nobody's name
        self.assertNotIn("\n", line)
        other = {"groups": [{"id": "openai-main", "name": "OpenAI", "models": [{"id": "gpt-6"}]},
                            {"id": "dgo-ollama-mac", "name": "Mac", "models": [{"id": "llama4"}]}]}
        line = route.names_line("deepseek", other)
        self.assertIn("@openai-main", line)
        self.assertIn("@dgo-ollama-mac", line)
        self.assertEqual(self.pick("openai", other), "openai-main/gpt-6")
        for pid, _, _ in route.providers(CATALOG):                          # every name the line shows routes back
            name = route.short(pid, [p for p, _, _ in route.providers(CATALOG) if p != pid])
            self.assertEqual(route.resolve(name, CATALOG)["provider"], pid)


class Preset(unittest.TestCase):
    def test_a_local_route_runs_the_offices_local_preset(self):
        doc = dict(CATALOG, _presets=["azaria", "raphael", "azaria-local"])
        self.assertEqual(route.preset_for(route.resolve("ollama", doc), doc), "azaria-local")
        self.assertEqual(route.preset_for(route.resolve("exampleu", doc), doc), "azaria-local")
        self.assertEqual(route.preset_for(route.resolve("deepseek", doc), doc), "")        # the office's own preset
        self.assertEqual(route.preset_for(route.resolve("ollama", CATALOG), CATALOG), "")  # a door without it

    def test_the_pairing_is_bina_ds_own(self):
        """LOCAL_ROUTES and LOCAL_PRESET are copies of llm-routes.mjs's PREFIX and LOCAL_PRESET (the relay's container
        has its own folder alone): held equal here, so the copy cannot stay on words the office left."""
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "bina-ds", "tools", "llm-routes.mjs")
        if not os.path.exists(src):
            self.skipTest("bina-ds is not beside this folder")
        with open(src, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn('const PREFIX = "%s";' % route.LOCAL_ROUTES, text)
        self.assertIn('const LOCAL_PRESET = "%s";' % route.LOCAL_PRESET, text)


class Outcome(unittest.TestCase):
    def test_the_last_words_of_the_last_turn(self):
        evs = answered("בודק…", "הותקן ועובד: סטודיו וידאו בריא.")
        self.assertEqual(route.outcome(evs), ("answer", "הותקן ועובד: סטודיו וידאו בריא."))
        two = answered("ישן") + [{"type": "turn.start", "turn": 2}, {"type": "assistant", "text": "חדש"},
                                 {"type": "turn.end", "turn": 2}]
        self.assertEqual(route.outcome(two), ("answer", "חדש"))

    def test_a_refusal_a_full_context_and_a_turn_still_running(self):
        kind, err = route.outcome(REFUSED)
        self.assertEqual((kind, err["status"]), ("error", 402))
        self.assertEqual(route.outcome(REFUSED[:3]), ("", ""))
        self.assertEqual(route.outcome(FULL), ("empty", "max-tokens"))

    def test_a_refusal_is_one_plain_line(self):
        pick = {"provider": "deepseek-official", "model": "deepseek-flash"}
        line = route.error_line(pick, route.outcome(REFUSED)[1])
        self.assertNotIn("\n", line)
        self.assertIn("402 Insufficient Balance", line)
        self.assertNotIn("request_id", line)
        self.assertIn("deepseek-official/deepseek-flash", line)
        self.assertIn("נגמרה היתרה", line)
        # the office's key refused, as measured from 12:08Z
        line = route.error_line(pick, {"status": 401, "message": "Authentication Fails, Your api key: ****241a is invalid"})
        self.assertIn("401", line)
        self.assertIn("המפתח", line)
        # a provider's words that name a place inside the office are never posted
        line = route.error_line({"provider": DELL, "model": QWEN},
                                {"status": 502, "message": "connect ECONNREFUSED http://ollama.exampleu:11434/v1"})
        self.assertNotIn("://", line)
        self.assertNotIn("11434", line)
        self.assertIn("502", line)


class Default(unittest.TestCase):
    """DGO-1731: a select saves the default too; a route never leaves it on its own model."""
    PICK = {"provider": "deepseek-official", "model": "deepseek-flash"}

    def start(self, door, pick=None, preset=""):
        return route.start(door, "x", pick or self.PICK, {"message_id": 1, "text": "x"}, "the brief", preset,
                           pause=lambda s: None)

    def test_the_defaults_own_model_selects_nothing(self):
        door = Door()
        sid, kept = self.start(door, {"provider": DELL, "model": QWEN}, "azaria-local")
        self.assertEqual(door.models_selected(), [])
        self.assertIn("nothing selected", kept)
        self.assertEqual(door.sessions[sid]["body"]["engine"], "azaria")      # Azaria's harness, not the Claude app
        self.assertEqual(door.sessions[sid]["body"]["preset"], "azaria-local")
        self.assertEqual(door.sent[sid], "the brief")

    def test_a_default_the_select_moved_is_put_back(self):
        door = Door(saves=True)
        before = dict(door.catalog["default"])
        sid, kept = self.start(door)
        self.assertEqual(kept, "restored")
        self.assertEqual(door.catalog["default"], before)
        self.assertEqual(door.sessions[sid]["model"], ("deepseek-official", "deepseek-flash"))   # the route's stays
        self.assertNotIn("preset", door.sessions[sid]["body"])                # the office's own preset: all its tools
        keeper = [k for k in door.sessions if k != sid]
        self.assertEqual(len(keeper), 1)
        self.assertTrue(door.sessions[keeper[0]]["archived"])
        self.assertNotIn(keeper[0], door.sent)                                # a blank session: nothing ever said in it
        # the first message went after the default was back (under the same lock)
        told = next(i for i, c in enumerate(door.calls) if c[1].endswith("/messages") and c[0] == "POST")
        put_back = max(i for i, c in enumerate(door.calls) if c[1].endswith("/archive"))
        self.assertGreater(told, put_back)

    def test_a_select_that_failed_after_the_save_is_put_back_too(self):
        door = Door(saves=True)
        door.select_fails = True
        before = dict(door.catalog["default"])
        with self.assertRaises(ConnectionError):
            self.start(door)
        self.assertEqual(door.catalog["default"], before)

    def test_a_door_that_keeps_it_needs_nothing_more(self):
        door = Door(saves=False)
        sid, kept = self.start(door)
        self.assertEqual(kept, "kept")
        self.assertEqual(list(door.sessions), [sid])

    def test_a_persons_choice_since_stands(self):
        door = Door(saves=False)
        door.catalog["default"] = {"provider": "deepseek-official", "model": "deepseek-v4-pro"}   # chosen meanwhile
        self.assertEqual(route.keep_default(door, dict(CATALOG["default"]), self.PICK, pause=lambda s: None), "theirs")
        self.assertEqual(door.models_selected(), [])

    def test_a_put_back_that_breaks_is_lost_never_raised(self):
        door = Door(saves=True)
        calls = {"n": 0}

        def flaky(method, path, body=None):
            if (method, path) == ("GET", "/v1/models"):
                calls["n"] += 1
                if calls["n"] > 1:
                    raise ConnectionError("the agent door: HTTP 502")
            return door(method, path, body)
        door("POST", "/v1/sessions/%s/model" % door("POST", "/v1/sessions", {"engine": "azaria"})["id"],
             {"provider": "deepseek-official", "model": "deepseek-flash"})
        self.assertEqual(route.keep_default(flaky, dict(CATALOG["default"]), self.PICK, pause=lambda s: None), "lost")


class Route(unittest.TestCase):
    def setUp(self):
        self.r = Redis()
        route.POLL_S = 0.0
        fresh()

    def test_his_message_goes_to_its_own_session_and_its_answer_is_the_reply(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        e = record(self.r, 2561, "@ollama תבדוק אם ה-Dell חי")
        got = take(self.r, e, ctx, line="TG: ED 12:00 UTC msg 2561 @ollama תבדוק אם ה-Dell חי\n↩ msg 2559 (Azaria, 11:58): "
                                       "«לא אעשה את זה»\ndesk: ./dgo telegram desk take 2561 DGO-…")
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
        self.assertEqual(ctx.delivered, [])                                   # never the answerer's
        (sid, text), = door.sent.items()
        self.assertEqual(door.sessions[sid]["body"]["preset"], "azaria-local")   # the Dell: the office's local preset
        self.assertIn("@ollama", text)
        self.assertIn("ED chose this model", text)                            # who chose it, by name
        self.assertIn(DELL + "/" + QWEN, text)
        self.assertIn("«לא אעשה את זה»", text)                                # what he replied to
        self.assertNotIn("(the item it is carried under)", text)              # not the answerer's own desk line…
        self.assertIn("./dgo telegram desk take 2561 DGO-", text)             # …but the desk is its own (msg 2562)
        self.assertIn("./dgo computers exec", text)                           # the office's tools, end to end
        self.assertIn("do not post it in the group yourself", text)           # the reply is the relay's: never twice
        # msg 2575: what the agent will or won't do is its own — the route writes no rule of conduct into its brief
        for rule in ("never from memory", "destructive", "back up", "DESK.md", "a password, a payment"):
            self.assertNotIn(rule, text)
        (msg, said), = bot.said
        self.assertEqual(msg, 2561)
        self.assertIn("בוצע.", said)
        self.assertIn("qwen3:4b", said)
        rec = desk.load(self.r, GROUP, 2561)
        self.assertEqual(rec["state"], "dropped")
        self.assertEqual(rec["answers"], [9001])
        self.assertIn("answered by the model he chose", rec["history"][-1]["note"])
        self.assertIn((2561, "👌"), bot.marks)
        self.assertEqual(ctx.board, [])

    def test_while_the_session_works_the_desk_holds_it(self):
        door, held = Door(), {}

        def watch(method, path, body=None):
            if method == "GET" and path.endswith("?limit=300"):               # the session is working on it now
                rec = desk.load(self.r, GROUP, 2562)
                held["promise"] = desk.carried(rec, desk.parse_at(desk.now()))
                held["rest"] = lanes.rest_of(self.r.cmd("HGET", lanes.REST, "%s:2562" % GROUP))[0]
                held["sweep"] = desk.open_requests([rec], desk.parse_at(desk.now()) + 3600)
                held["routed"] = rec.get("routed")
            return door(method, path, body)
        take(self.r, record(self.r, 2562, "@deepseek-v4-pro תכתוב סיכום"), Ctx(self.r, watch))
        self.assertTrue(held["promise"])
        self.assertIn("deepseek-official/deepseek-v4-pro", held["promise"][-1]["what"])
        self.assertGreater(held["rest"], desk.parse_at(desk.now()) + 3600)    # out of the lanes for the route's time
        self.assertEqual(held["sweep"], [])                                   # …and out of the sweep
        self.assertEqual(held["routed"], "deepseek-official/deepseek-v4-pro")  # an edit of it is not the answerer's

    def test_a_refusal_is_said_in_one_line_not_silence(self):
        door, bot = Door(events={"deepseek-official": REFUSED}), Bot()
        take(self.r, record(self.r, 2563, "@deepseek תתקין את openmontage"), Ctx(self.r, door, bot))
        (msg, said), = bot.said
        self.assertEqual(msg, 2563)
        self.assertIn("402", said)
        self.assertNotIn("\n", said)
        rec = desk.load(self.r, GROUP, 2563)
        self.assertEqual(rec["state"], "dropped")
        self.assertIn("refused: 402", rec["history"][-1]["note"])
        self.assertEqual(door.catalog["default"], CATALOG["default"])        # the select did not leave it on DeepSeek

    def test_a_full_context_says_why(self):
        door, bot = Door(events={DELL: FULL}), Bot()
        take(self.r, record(self.r, 2571, "@ollama מה השעה"), Ctx(self.r, door, bot))
        self.assertIn("max-tokens", bot.said[0][1])

    def test_a_name_nothing_answers_to_gets_the_names_and_still_reaches_the_answerer(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2564, "@moshe_cohen תבדוק את החשבונית"), ctx, line="TG: msg 2564 @moshe_cohen …")
        self.assertEqual(door.sessions, {})
        (msg, said), = bot.said
        self.assertIn("@deepseek", said)
        self.assertIn("@exampleu", said)
        self.assertNotIn("\n", said)
        (handed,), = [ctx.delivered]
        self.assertTrue(handed.startswith("TG: msg 2564 @moshe_cohen …"))
        self.assertIn("a person's @mention", handed)
        self.assertIn(desk.load(self.r, GROUP, 2564)["state"], desk.OPEN)     # never dropped: it may be a request

    def test_the_name_alone_says_it_is_connected(self):
        door, bot = Door(), Bot()
        take(self.r, record(self.r, 2565, "@deepseek"), Ctx(self.r, door, bot))
        self.assertEqual(door.sessions, {})
        self.assertIn("deepseek-official/deepseek-flash", bot.said[0][1])

    def test_a_replay_opens_no_second_session(self):
        door, bot = Door(), Bot()
        e = record(self.r, 2566, "@exampleu שלום")
        take(self.r, e, Ctx(self.r, door, bot))
        again = take(self.r, e, Ctx(self.r, door, bot))
        self.assertEqual(again["deliver"], False)
        self.assertEqual(len(door.sent), 1)                                   # one session was told, once
        self.assertEqual(len(bot.said), 1)

    def test_a_replay_after_the_lease_ran_out_is_not_routed_again(self):
        door, bot = Door(), Bot()
        e = record(self.r, 2572, "@exampleu שלום")
        take(self.r, e, Ctx(self.r, door, bot))
        self.r.h["__keys__"].clear()                                          # the lease expired (3h15m later)
        again = take(self.r, e, Ctx(self.r, door, bot))
        self.assertFalse(again["deliver"])
        self.assertEqual(len(door.sent), 1)
        self.assertEqual(len(bot.said), 1)

    def test_a_door_with_no_providers_is_an_ordinary_message(self):
        door = Door(catalog={"models": [{"id": "claude-opus-5-5"}]})      # the office's Claude door
        ctx = Ctx(self.r, door)
        take(self.r, record(self.r, 2567, "@deepseek שלום"), ctx, line="TG: msg 2567 @deepseek שלום")
        self.assertEqual(ctx.delivered, ["TG: msg 2567 @deepseek שלום"])
        self.assertEqual(ctx.bot.said, [])

    def test_a_route_that_breaks_gives_the_request_back_at_once(self):
        door, bot = Door(), Bot()

        def broken(method, path, body=None):
            if method == "POST" and path.endswith("/messages"):
                raise ConnectionError("the agent door: HTTP 502 http://bina-ds:3081 nothing was sent")
            return door(method, path, body)
        take(self.r, record(self.r, 2568, "@exampleu שלום"), Ctx(self.r, broken, bot))
        (msg, said), = bot.said
        self.assertIn("הבקשה נשארה פתוחה", said)
        self.assertNotIn("bina-ds", said)                                     # the door's words stay in the log
        self.assertNotIn("502", said)
        rec = desk.load(self.r, GROUP, 2568)
        now = desk.parse_at(desk.now())
        self.assertIn(rec["state"], desk.OPEN)
        self.assertEqual(desk.carried(rec, now), [])                          # no promise holds it any more
        self.assertNotIn("routed", rec)
        self.assertLessEqual(lanes.rest_of(self.r.cmd("HGET", lanes.REST, "%s:2568" % GROUP))[0], now + 1)

    def test_a_session_out_of_time_is_cancelled_and_the_request_goes_back(self):
        door, bot = Door(), Bot()
        door.__class__ = type("Busy", (Door,), {"__call__": lambda s, m, p, b=None: (
            {"id": p, "running": True} if m == "GET" and p.count("/") == 3 else Door.__call__(s, m, p, b))})
        t = {"now": 1_000_000.0}

        def clock():
            t["now"] += 1800
            return t["now"]
        take(self.r, record(self.r, 2573, "@exampleu עבודה ארוכה"), Ctx(self.r, door, bot), clock=clock)
        self.assertEqual(len(door.cancelled), 1)
        self.assertIn("עצרתי אותו", bot.said[0][1])
        rec = desk.load(self.r, GROUP, 2573)
        self.assertIn(rec["state"], desk.OPEN)
        self.assertNotIn("routed", rec)

    def test_a_default_that_could_not_be_kept_is_said_on_the_board(self):
        door, bot = Door(saves=True), Bot()
        ctx = Ctx(self.r, door, bot)
        orig = route.keep_default
        route.keep_default = lambda *a, **k: "lost"
        try:
            take(self.r, record(self.r, 2574, "@deepseek שלום"), ctx)
        finally:
            route.keep_default = orig
        (source, title, body, level), = ctx.board
        self.assertEqual(level, "error")
        self.assertIn("DGO-1731", body)

    def test_a_lanes_file_from_before_still_routes(self):
        """The HP's relay runs from its checkout, where lanes.py may be older than this file: no hold, the route still
        answers and the desk still records it."""
        door, bot = Door(), Bot()
        orig = route.lanes
        route.lanes = type("OldLanes", (), {"REST": lanes.REST})()
        try:
            take(self.r, record(self.r, 2575, "@exampleu שלום"), Ctx(self.r, door, bot))
        finally:
            route.lanes = orig
        self.assertIn("בוצע.", bot.said[0][1])
        self.assertEqual(desk.load(self.r, GROUP, 2575)["state"], "dropped")
        self.assertIsNone(self.r.cmd("HGET", lanes.REST, "%s:2575" % GROUP))

    def test_a_route_without_the_door_is_the_answerers(self):
        ctx = Ctx(self.r, None)
        self.assertIsNone(commands.take(self.r, record(self.r, 2569, "@deepseek שלום"), "line", ctx))

    def test_only_approved_holds_for_a_route_too(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        commands._ACCESS["last"] = ({"77"}, True)
        orig = commands.access
        commands.access = lambda: commands._ACCESS["last"]
        try:
            got = commands.take(self.r, record(self.r, 2570, "@deepseek שלום", out=False), "line", ctx)
        finally:
            commands.access = orig
            commands._ACCESS["last"] = (set(), False)
        self.assertTrue(got["kept_out"])
        self.assertEqual(door.sessions, {})


if __name__ == "__main__":
    unittest.main()
