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
import itertools
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands      # noqa: E402
import desk          # noqa: E402
import lanes         # noqa: E402
import route         # noqa: E402
from test_commands import Bot as Replies, Redis as SetNX, ev   # noqa: E402
from test_desk import GROUP, own_settings  # noqa: E402

#: the providers that refused the office (dropped.py, DGO-3119) in a file of the tests' own, emptied by `fresh`: a
#: refusal one test provokes never takes another test's «/model ds» off the route. Set, never setdefault: `fresh`
#: deletes it, and a DROPPED_FILE exported where the tests run may be the office's own (the second reader)
os.environ["DROPPED_FILE"] = os.path.join(tempfile.mkdtemp(), "dropped.json")
POLL_AT_IMPORT = route.POLL_S              # route.POLL_S before any test's setUp sets it for speed


class Redis(SetNX):
    """…and GET, as redis answers it: the route reads which reply carries the model's first words (route.ACK)."""

    def cmd(self, op, *a):
        if op == "GET":
            return self.h.get("__keys__", {}).get(a[0])
        if op == "SET" and "NX" not in a:                 # a plain SET replaces what was there (the group's model)
            self.h.setdefault("__keys__", {})[a[0]] = a[1]
            return "OK"
        if op == "DEL":
            return 1 if self.h.get("__keys__", {}).pop(a[0], None) is not None else 0
        return super().cmd(op, *a)


class Bot(Replies):
    """The bot as commands.Bot is now: replies only — what it sent in the group is never rewritten and never taken back
    (DGO-3143, msg 3844). Its ids are 9001, 9002, … in the order said (test_commands.Bot). An edit or a delete asked of
    it fails the test that asked: every route test holds the ruling, not only test_no_edit."""

    def edit(self, chat, mid, text):
        raise AssertionError("msg %s rewritten — the group's messages are never edited (msg 3844)" % mid)

    def delete(self, chat, mid):
        raise AssertionError("msg %s taken back — the group's messages are never deleted (msg 3844)" % mid)

DELL = "dgo-ollama-portable-ubuntu"
QWEN = "qwen3:4b-instruct-2507-q4_K_M"
#: the catalog as the HP's door answered it on 2026-11-30 (`./dgo agent models --json`), its models trimmed
CATALOG = {"default": {"provider": DELL, "model": QWEN},
           "routableProviders": ["deepseek-official", DELL, "dgo-ollama-exampleu"],
           "groups": [{"id": "deepseek-official", "name": "DeepSeek", "he": "דיפסיק",
                       "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]},
                      {"id": DELL, "name": "מודל מקומי · portable-ubuntu",
                       "models": [{"id": QWEN}, {"id": "qwen3:1.7b"}, {"id": "gemma4:e4b"}, {"id": "qwen3.5:2b"}]},
                      {"id": "dgo-ollama-exampleu", "name": "מודל מקומי · exampleu",
                       "models": [{"id": "qwen3.5:4b"}, {"id": "qwen3.5:2b"}]}]}
#: the Claude app's catalog beside it, as the HP's door listed it on 2026-12-05 (GET /v1/models `models`, DGO-2861: the
#: office's engine is «claude», so the door lists the app's own models), in its order
CLAUDE_IDS = ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1",
              "claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-opus-5", "claude-fable-5", "claude-opus-4-8",
              "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6"]
WITH_CLAUDE = dict(CATALOG, models=[{"id": i, "section": "main"} for i in CLAUDE_IDS])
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
    """The agent door (azaria agent.v1) in memory. `saves`: a select also saves the default, as the harness did through
    the door before DGO-3645 (DGO-1731); without it only a select that asks (`default: true`) saves it, as the door
    does since; `events`: what a session's turn shows, by the model it runs on; `presets`: the door's presets."""

    def __init__(self, catalog=None, saves=True, events=None, down=False, presets=PRESETS):
        self.catalog = json.loads(json.dumps(CATALOG if catalog is None else catalog))
        self.saves, self.down, self.presets = saves, down, presets
        self.events = events or {}
        self.sessions, self.calls, self.sent, self.cancelled = {}, [], {}, []
        self.select_fails = False
        self.login = {"logged_in": True, "method": "google", "how": ""}

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.down:
            raise ConnectionError("the agent door: HTTP 502 nothing was sent")
        if (method, path) == ("GET", "/v1/health"):
            # the app's own answer about its sign-in (bina-claude adapter /v1/health: `login.logged_in`, `login.how`)
            return {"ok": True, "login": dict(self.login)}
        if (method, path) == ("GET", "/v1/models"):
            return json.loads(json.dumps(self.catalog))
        if (method, path) == ("GET", "/v1/presets"):
            if self.presets is None:
                raise ConnectionError("the agent door: HTTP 404 no route")
            return self.presets
        if (method, path) == ("POST", "/v1/sessions"):
            sid = "session-%d" % (len(self.sessions) + 1)
            d = self.catalog.get("default") or {}
            # `engine: claude` is the Claude app's session, on the model it is given (azaria adapter `create`)
            model = ("claude", body.get("model")) if body.get("engine") == "claude" else (d.get("provider"), d.get("model"))
            self.sessions[sid] = {"body": body, "model": model, "archived": False}
            return {"id": sid, "preset": body.get("preset") or "azaria"}
        sid, _, sub = path[len("/v1/sessions/"):].partition("/")
        s = self.sessions[sid]
        if method == "POST" and sub == "model":
            if self.saves or body.get("default") is True:   # the harness saves the default, then (maybe) fails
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
            return {"id": sid, "running": False,
                    "model": {"provider": s["model"][0], "model": s["model"][1]}}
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


class Live(Door):
    """The door while a turn runs, as azaria is (DGO-2778): a message posted into a session that still answers waits in
    its queue for the next turn; a turn's words reach its live events as they are written (`write`) and end when the test
    says (`end`) — a later turn ends by itself, with the next of `then`, as soon as it starts. Every route's thread asks
    it at once."""

    ids = itertools.count(1)

    def __init__(self, then=()):
        super().__init__(catalog=dict(CATALOG, default={"provider": "deepseek-official", "model": "deepseek-flash"}))
        self.cv, self.logs, self.queued, self.on, self.then = threading.Condition(), {}, {}, {}, list(then)
        self.posted = []

    def __call__(self, method, path, body=None):
        with self.cv:
            if (method, path) == ("POST", "/v1/sessions"):     # an id no other test's door gives (route._ALONE is one)
                sid = "live-%d" % next(Live.ids)
                self.calls.append((method, path, body))
                self.sessions[sid] = {"body": body, "model": ("deepseek-official", "deepseek-flash"), "archived": False}
                return {"id": sid, "preset": "azaria"}
            sid, _, sub = path[len("/v1/sessions/"):].partition("/")
            if sid not in self.sessions or (method, sub) != ("POST", "messages") and method != "GET":
                return super().__call__(method, path, body)       # opening it, its model, its cancel: as before
            self.calls.append((method, path, body))
            if method == "POST":
                self.sent[sid] = body["text"]
                self.posted.append((sid, body["text"]))
                self.queued.setdefault(sid, []).append(body["text"])
                if not self.on.get(sid):
                    self.begin(sid)
                return {"accepted": True, "id": sid}
            if sub == "":
                return {"id": sid, "running": bool(self.on.get(sid)), "queue": len(self.queued.get(sid) or [])}
            return {"events": [dict(e) for e in self.logs.get(sid, [])][-int(sub.partition("limit=")[2] or 300):]}

    def add(self, sid, *events):
        log = self.logs.setdefault(sid, [])
        for e in events:
            log.append(dict(e, seq=len(log) + 1))
        self.cv.notify_all()

    def begin(self, sid):
        first = sid not in self.logs
        self.add(sid, {"type": "turn.start"}, {"type": "user", "text": self.queued[sid].pop(0)})
        self.on[sid] = True
        if not first and self.then:
            self.end(sid, self.then.pop(0))

    def write(self, sid, text):
        with self.cv:
            self.add(sid, {"type": "delta", "kind": "text", "text": text})

    def end(self, sid, text):
        with self.cv:
            self.add(sid, {"type": "assistant", "text": text}, {"type": "turn.end", "reason": None})
            self.on[sid] = False
            if self.queued.get(sid):
                self.begin(sid)

    def events_of(self, path):
        """ctx.door_events: the session's live events after `since`, as the door's SSE lines, until closed."""
        door, sid = self, path[len("/v1/sessions/"):].partition("/")[0]
        since = int(path.partition("since=")[2] or 0)

        class Stream:
            closed = False

            def __iter__(self):
                at = since
                while not self.closed:
                    with door.cv:
                        door.cv.wait(0.02)
                        new = [e for e in door.logs.get(sid, []) if e["seq"] > at]
                    for e in new:
                        at = e["seq"]
                        yield from [("event: %s\n" % e["type"]).encode(),
                                    ("data: %s\n" % json.dumps(e, ensure_ascii=False)).encode(), b"\n"]

            def close(self):
                self.closed = True
        return Stream()


HANG_S = 120        # a thread that ends by itself: the bound is for a hang, never for a busy machine (DGO-3360)


def soon(cond, s=HANG_S) -> bool:
    """`cond` holds within `s` seconds (a route's own thread does it)."""
    end = time.time() + s
    while time.time() < end and not cond():
        time.sleep(0.005)
    return bool(cond())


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
            assert done.wait(HANG_S), "the route's thread did not end"
        return got
    finally:
        route.run = orig


def record(r, mid, text, **kw):
    e = ev(mid, text, **kw)
    desk.create(r, desk.new_record(e["data"], e["at"]))
    return e


def fresh():
    route._CACHE.update(doc=None, at=0.0)
    try:
        os.remove(os.environ["DROPPED_FILE"])
    except OSError:
        pass


class Slash(unittest.TestCase):
    """The group's «/» menu (DGO-2861, msg 3158: «צריך להחליף את ה@ ב / … /ds /dsp /fabel /dgo»)."""

    def test_a_command_is_the_same_choice_as_its_at(self):
        self.assertEqual(route.parse("/ds תסכם את השבוע"), ("ds", "תסכם את השבוע"))
        self.assertEqual(route.parse("/ds@BinaSolutionsAgentBot תסכם", "BinaSolutionsAgentBot"), ("ds", "תסכם"))
        self.assertEqual(route.parse("/dsp"), ("dsp", ""))                     # chosen from the menu, nothing typed yet

    def test_another_bots_command_and_the_groups_own_words_are_no_model(self):
        self.assertIsNone(route.parse("/ds@SomeOtherBot x", "BinaSolutionsAgentBot"))
        self.assertIsNone(route.parse("/dgo status"))                          # the office's command line (commands.py)
        self.assertIsNone(route.parse("/home/owner is a path"))               # not a command: «/home/…» has a «/» after

    def test_a_slash_word_no_provider_answers_to_stays_the_answerers(self):
        # the second reader: «/ask …» (relay_group.CALLS), «/help», «/tmp is full» went to the route and its public
        # «no such provider» line; a «/name» is a route only where the catalog knows the name. «@unknown» is unchanged
        route._CACHE.update(doc=None, at=0.0)
        door = Door(CATALOG)
        for text in ("/ask what now", "/help", "/tmp is full", "/status"):
            self.assertIsNone(commands.routed({"text": text}, door=door), text)
        self.assertEqual(commands.routed({"text": "/ds סכם"}, door=door), ("ds", "סכם"))
        self.assertEqual(commands.routed({"text": "@nobody היי"}, door=door), ("nobody", "היי"))   # names_line, as before
        # a model he named that nothing routes now is still his route, told so — never the answerer's in silence (4613)
        self.assertEqual(commands.routed({"text": "/gemini תבדוק"}, door=door), ("gemini", "תבדוק"))

    def test_a_bot_suffix_is_ours_only_by_name_and_dgo_keeps_its_flags(self):
        self.assertIsNone(route.slash("/ds@BinaSolutionsAgentBot x", ""))          # getMe failed: maybe another bot's
        self.assertEqual(route.slash("/dgo --help"), ("dgo", "--help"))
        self.assertEqual(route.parse("/ds - שלום"), ("ds", "שלום"))               # a model's words, as «@ds - שלום»

    def test_dsp_is_deepseeks_pro_model(self):
        self.assertEqual(route.resolve("dsp", CATALOG), {"provider": "deepseek-official", "model": "deepseek-v4-pro"})
        self.assertEqual(route.resolve("ds", CATALOG), {"provider": "deepseek-official", "model": "deepseek-flash"})
        self.assertEqual(route.resolve("dsp", {"groups": []}), {})               # not connected: answers as before

    def test_the_menu_is_what_routes_now_then_dgo(self):
        menu = route.menu(CATALOG)
        self.assertEqual([c["command"] for c in menu], ["ds", "dsp", "exampleu", "dgo", "model"])   # portable-ubuntu: «-»
        self.assertEqual(menu[1]["description"], "DeepSeek · deepseek-v4-pro")
        self.assertEqual([c["command"] for c in route.menu({"groups": []})], ["dgo", "model"])


class Claude(unittest.TestCase):
    """«/fable», «/opus», «/sonnet» (DGO-2861, msg 3158: «/ds /dsp /fabel /dgo»): the newest of that family the door
    lists, in a session of the Claude app's own — never DeepSeek's select and put-back."""

    def setUp(self):
        self.r = Redis()
        route.POLL_S = 0.0
        fresh()

    def test_a_family_is_its_newest_model(self):
        for doc in (WITH_CLAUDE, dict(CATALOG, models=[{"id": i} for i in reversed(CLAUDE_IDS)])):   # not the first
            self.assertEqual(route.resolve("fable", doc), {"provider": "claude", "model": "claude-fable-5-2"})
            self.assertEqual(route.resolve("Opus", doc), {"provider": "claude", "model": "claude-opus-5-5"})
            self.assertEqual(route.resolve("sonnet", doc), {"provider": "claude", "model": "claude-sonnet-5-5"})
            self.assertEqual(route.resolve("haiku", doc), {"provider": "claude", "model": "claude-haiku-5-5"})
        # a date only breaks a tie: Opus 4.1 is newer than Opus 4 of 2025-05-14
        self.assertEqual(route.newest("opus", ["claude-opus-4-1", "claude-opus-4-20250514"]), "claude-opus-4-1")
        # a session's own label, which a reply that opens with a wrong name continues on (msg 3138)
        self.assertEqual(route.resolve("claude/claude-fable-5-1", WITH_CLAUDE),
                         {"provider": "claude", "model": "claude-fable-5-1"})

    def test_without_the_apps_catalog_nothing_changes(self):
        for name in ("fable", "opus", "sonnet", "haiku", "claude/claude-fable-5-2"):
            self.assertEqual(route.resolve(name, CATALOG), {}, name)           # the engine is Azaria's: no `models`
        for name in ("ds", "dsp", "deepseek", "exampleu", "ollama", "qwen3:1.7b", "gemma4", "gpt", "claude"):
            self.assertEqual(route.resolve(name, WITH_CLAUDE), route.resolve(name, CATALOG), name)
        self.assertEqual(route.resolve("fable", {"models": WITH_CLAUDE["models"]}), {})   # a door that routes nothing

    def test_the_menu_lists_the_families_after_his_short_names(self):
        menu = route.menu(WITH_CLAUDE)
        self.assertEqual([c["command"] for c in menu],
                         ["ds", "dsp", "fable", "opus", "sonnet", "haiku", "exampleu", "dgo", "model"])
        self.assertEqual(menu[2]["description"], "Claude · claude-fable-5-2")

    def test_his_message_goes_into_the_claude_session_as_the_groups(self):
        """DGO-3141: the HP's Claude app runs 4 turns, and his «/sonnet היי» waited 6th of 8 behind workers. Every message
        a route puts into its session says it is the group's (`lane: group`), which the app's line starts first."""
        door, bot = Door(WITH_CLAUDE), Bot()
        e = record(self.r, 3839, "/sonnet היי")
        take(self.r, e, Ctx(self.r, door, bot), line="TG: ED 20:10 UTC msg 3839 /sonnet היי")
        told = [b for m, p, b in door.calls if m == "POST" and p.endswith("/messages")]
        self.assertTrue(told and all(b.get("lane") == "group" for b in told), told)

    def test_on_another_default_the_apps_catalog_is_asked_for(self):
        """DGO-3134: the HP's default became DeepSeek (2026-12-06), its door's catalog lost `models`, and the families
        left «/». The Claude app's catalog is asked for by name (`?engine=claude`); a door that does not know the word
        answers without it, and nothing changes."""
        def door(method, path, body=None):
            got = {"/v1/models?engine=claude": WITH_CLAUDE, "/v1/models": CATALOG}.get(path, {"presets": []})
            return json.loads(json.dumps(got))                                # the door's answer is its own
        self.assertEqual([c["command"] for c in route.menu(route.catalog(door, fresh=True))],
                         ["ds", "dsp", "fable", "opus", "sonnet", "haiku", "exampleu", "dgo", "model"])
        fresh()
        self.assertEqual([c["command"] for c in route.menu(route.catalog(Door(), fresh=True))],
                         ["ds", "dsp", "exampleu", "dgo", "model"])

    def test_fable_opens_one_claude_session_and_selects_nothing(self):
        door, bot = Door(WITH_CLAUDE), Bot()
        ctx = Ctx(self.r, door, bot)
        e = record(self.r, 3170, "/fable תסכם את השבוע")
        got = take(self.r, e, ctx, line="TG: ED 12:00 UTC msg 3170 /fable תסכם את השבוע")
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
        self.assertEqual(ctx.delivered, [])                                   # never the answerer's
        opened = [b for m, p, b in door.calls if (m, p) == ("POST", "/v1/sessions")]
        self.assertEqual(opened, [{"engine": "claude", "model": "claude-fable-5-2", "mode": "bypassPermissions"}])
        told = [(p, b["text"]) for m, p, b in door.calls if m == "POST" and p.endswith("/messages")]
        self.assertEqual([p for p, _ in told], ["/v1/sessions/session-1/messages"])   # told once, in that session
        self.assertIn("ED chose this model", told[0][1])
        self.assertIn("claude/claude-fable-5-2", told[0][1])
        self.assertEqual(door.models_selected(), [])                          # no select, so no put-back…
        self.assertEqual(door.catalog["default"], CATALOG["default"])         # …and the office's default stays
        (msg, said), = bot.said
        self.assertEqual((msg, said), (3170, route.RLM + "בוצע."))
        self.assertIn((3170, "💯"), bot.marks)
        self.assertEqual(desk.load(self.r, GROUP, 3170)["state"], "dropped")

    def test_a_signed_out_claude_app_is_said_at_once_not_waited_out(self):
        """MEASURED 2026-12-06 (msg 3328): «/sonnet hi» opened a session in an app that had started SIGNED OUT, and
        nothing came for 180 minutes — he was told «לא סיים תוך 180 דקות» for a fact the app answers in its first
        second. The route asks, and says the one place it is fixed."""
        door = Door(WITH_CLAUDE)
        door.login = {"logged_in": False, "method": None,
                      "how": "the app started without a sign-in — open «קלוד דסקטופ» in the console and sign in"}
        bot = Bot()
        ctx = Ctx(self.r, door, bot)
        got = take(self.r, record(self.r, 3328, "/sonnet hi"), ctx, line="TG: ED 23:09Z msg 3328 /sonnet hi")
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
        self.assertEqual([(m, p) for m, p, _ in door.calls if m == "POST" and p == "/v1/sessions"], [])   # nothing opened
        (msg, said), = bot.said
        self.assertEqual(msg, 3328)
        self.assertIn("קלוד דסקטופ לא מחובר", said)
        self.assertIn("לא הועברה למודל אחר", said)            # said at once, and no other model takes it (msg 4613)
        self.assertEqual(ctx.delivered, [])
        self.assertIn("/sonnet", said)                        # the names it would have run, said back
        self.assertEqual(desk.load(self.r, GROUP, 3328)["state"], "failed")    # it ends there: no sweep carries it
        self.assertIn((3328, "💔"), bot.marks)                                 # a failure, never 💯 (msg 4665)

    #: the Claude door's refusal of a start on a sign-in claude.ai calls too old (bina-claude staleFail, DGO-3526) — the
    #: words as it writes them for Exampleu's 2026-12-15 log
    STALE = {"error": "nothing was sent: claude.ai refuses this app's sign-in as too old (session_stale_relogin, since "
                      "2026-12-15 16:07:46 in the app's log) — sign in again from «קלוד דסקטופ» in the console, choosing "
                      "person13@example.com; the app refused local_68bacf03-b62e-4912-8e82-fce402ca5ef9 on it at 2026-12-15 "
                      "17:07:19, and the app signs itself out after such starts, so none is started on it",
             "code": "signin-stale"}

    def test_a_sign_in_too_old_pauses_the_route_said_at_once_never_tried_again(self):
        """Exampleu, 2026-12-15 (DGO-3526): the relay kept handing the owner's messages to Claude sessions on a sign-in
        claude.ai refused as too old, and five minutes after the second the app signed itself out and came back on the
        previous account. Through Azaria's door — whose health carries no `login` — the Claude door's own refusal says
        it: the route pauses, says the one step, never tries once more and never hands it to another model."""
        door, call = self.refusing(self.STALE)
        bot = Bot()
        ctx = Ctx(self.r, call, bot)
        take(self.r, record(self.r, 351, "/sonnet hi"), ctx, line="TG: ED 17:08Z msg 351 /sonnet hi")
        self.assertEqual(len([p for m, p, _ in door.calls if m == "POST" and p.endswith("/messages")]), 1,
                         "told once: a sign-in too old is never «once more»")
        (msg, said), = bot.said
        self.assertEqual(msg, 351)
        self.assertIn("ישנה מדי", said)
        self.assertIn("באותו חשבון", said)
        self.assertIn("לא הועברה למודל אחר", said)             # no other model takes it (msg 4613)
        self.assertNotIn("dev@exampleu", said, "the address stays in the DGO's own notice, never the group")
        self.assertNotIn("באג", said, "no fault item: it is a sign-in, not a fault of ours")
        self.assertEqual(desk.load(self.r, GROUP, 351)["state"], "failed")
        self.assertEqual(ctx.delivered, [])

    def test_a_blocked_sign_in_in_the_doors_health_opens_nothing(self):
        door = Door(WITH_CLAUDE)
        door.login = {"logged_in": True, "method": "claude-desktop", "stale": {"blocked": True, "how": self.STALE["error"]}}
        bot = Bot()
        take(self.r, record(self.r, 352, "/sonnet hi"), Ctx(self.r, door, bot), line="TG: ED 17:09Z msg 352 /sonnet hi")
        self.assertEqual([p for m, p, _ in door.calls if m == "POST"], [], "nothing opened")
        (msg, said), = bot.said
        self.assertIn("ישנה מדי", said)
        # latched alone the app still opens sessions on a held credential (Exampleu 2026-12-23): the route goes on
        door2 = Door(WITH_CLAUDE)
        door2.login = {"logged_in": True, "stale": {"blocked": False, "how": "latched"}}
        bot2 = Bot()
        take(self.r, record(self.r, 353, "/sonnet hi"), Ctx(self.r, door2, bot2), line="TG: ED 17:10Z msg 353 /sonnet hi")
        self.assertIn(("POST", "/v1/sessions"), [(m, p) for m, p, _ in door2.calls])

    def unconfirmed(self, rows):
        """A door whose Claude app typed the message and did not see its session (502 «not-confirmed»); its promise
        then reads as `rows`, one per look, and then as the session it became (local_adopted)."""
        door = Door(WITH_CLAUDE)
        door.asked = []

        def call(method, path, body=None):
            door.asked.append((method, path))
            if method == "POST" and path.endswith("/messages") and not door.sent:
                door.calls.append((method, path, body))
                door.sent["session-1"] = body["text"]
                raise ConnectionError('the agent door: HTTP 502 {"error":"typed, not seen yet","code":"not-confirmed"}')
            if (method, path) == ("GET", "/v1/sessions/session-1") and rows:
                return rows.pop(0)
            return door(method, path.replace("local_adopted", "session-1"), body)
        return door, call

    def test_a_start_the_app_could_not_confirm_is_followed_once_it_is_a_session(self):
        """The second reader: «not-confirmed» may have begun the session, which the app adopts into its promise
        (bina-claude adoptLate) — the route follows it, never handing his message to a second worker."""
        late = {"id": "session-1", "running": False, "blank": True, "failed": "not-confirmed", "maybe": True}
        door, call = self.unconfirmed([dict(late), dict(late), {"id": "local_adopted", "running": True}])
        bot = Bot()
        take(self.r, record(self.r, 3171, "/fable תבדוק"), Ctx(self.r, call, bot))
        (msg, said), = bot.said
        self.assertEqual((msg, said), (3171, route.RLM + "בוצע."))           # its answer, not «לא הגיע לספק»
        self.assertEqual([p for m, p in door.asked if m == "POST"],
                         ["/v1/sessions", "/v1/sessions/session-1/messages"])   # one session, told once
        self.assertIn(("GET", "/v1/sessions/local_adopted"), door.asked)     # followed as the session it became
        self.assertEqual(desk.load(self.r, GROUP, 3171)["state"], "dropped")

    def test_a_start_the_app_never_confirms_is_given_up_after_the_bridges_two_minutes(self):
        # bina-claude adopts a late session into its promise up to two minutes after the start (adoptLate): the route
        # looks that long, every ADOPT_EVERY_S — not the 30 minutes of the restart's patience, which shared its name
        late = {"id": "session-1", "running": False, "blank": True, "failed": "not-confirmed", "maybe": True}
        door, call = self.unconfirmed([dict(late) for _ in range(800)])
        take(self.r, record(self.r, 3173, "/fable תבדוק"), Ctx(self.r, call, Bot()))
        looks = door.asked.count(("GET", "/v1/sessions/session-1"))
        self.assertEqual(looks, 150 // route.ADOPT_EVERY_S, "two and a half minutes of looks: not thirty, nor too few for "
                                                           "adoptLate's two")

    def test_a_start_that_sent_nothing_gives_the_request_back(self):
        door, call = self.unconfirmed([{"id": "session-1", "running": False, "blank": True, "failed": "no-app",
                                        "maybe": False}])
        bot = Bot()
        ctx = Ctx(self.r, call, bot)
        take(self.r, record(self.r, 3172, "/fable תבדוק"), ctx)
        (msg, said), = bot.said
        self.assertIn("לא הועברה למודל אחר", said)                       # said, and no other model takes it (msg 4613)
        self.assertEqual(ctx.delivered, [])
        self.assertEqual(desk.load(self.r, GROUP, 3172)["state"], "failed")

    def test_a_route_the_door_refuses_ends_failed_never_finished(self):
        """msg 4661/4663 (2026-12-13, DGO-3316): the door refused «@opus» — HTTP 409, the app showed another session —
        and the group read 💯 under it, the mark of a request finished. A message that never reached its model is 💔."""
        door = Door(WITH_CLAUDE)

        def call(method, path, body=None):
            if (method, path) == ("POST", "/v1/sessions"):
                raise ConnectionError('the agent door: HTTP 409 {"error":"the app shows another page than this session; '
                                      'nothing was sent — the link was not followed","code":"not-focused"}')
            return door(method, path, body)
        bot = Bot()
        ctx = Ctx(self.r, call, bot)
        take(self.r, record(self.r, 4661, "/opus ועכשו ?"), ctx)
        (msg, said), = bot.said
        self.assertIn("לא הגיע לספק", said)
        self.assertEqual([m for m in bot.marks if m[0] == 4661], [(4661, "💔")])            # never 💯 (msg 4665)
        self.assertEqual(desk.load(self.r, GROUP, 4661)["state"], "failed")
        self.assertEqual(ctx.delivered, [])

    def refusing(self, *refusals):
        """The door, its first POSTs of a message refused with these answers (as door_json raises them: the words cut at
        200 characters, the whole answer beside them)."""
        door, left = Door(WITH_CLAUDE), list(refusals)

        def call(method, path, body=None):
            if method == "POST" and path.endswith("/messages") and left:
                door.calls.append((method, path, body))
                answer = left.pop(0)
                e = ConnectionError("the agent door: HTTP 409 %s" % json.dumps(answer, ensure_ascii=False)[:200])
                e.answer = answer
                raise e
            return door(method, path, body)
        return door, call

    #: msg 5235's refusal, word for word (the door's log, 2026-12-16 17:57:40Z)
    LEFT_5235 = {"error": "the composer does not hold this message as it was typed; nothing was sent — try again — the "
                          "text may wait in the app's composer, unsent: look at the app before sending it again",
                 "code": "left-in-composer"}
    #: msg 5520's refusal, word for word (the relay's log, 2026-12-17 13:42:33Z)
    LEFT_5520 = {"error": "nothing was sent: the screen could not be read (Error: atspi_error: timeout from dbind (1)) — "
                          "nothing clicked — the text may wait in the app's composer, unsent: look at the app before "
                          "sending it again", "code": "left-in-composer"}
    #: the same refusal once the drive took its own text back (DGO-3538)
    BACK = {"error": "«Send» could not be pressed by name (busy); nothing was sent — try again; the text was taken back "
                     "out of the New page's composer", "code": "not-sent"}

    def test_once_more_only_when_nothing_was_sent_and_nothing_of_it_rests(self):
        def refused(answer=None, words=None):
            e = ConnectionError(words or "the agent door: HTTP 409 %s" % json.dumps(answer)[:200])
            if answer is not None:
                e.answer = answer
            return route.once_more(e)
        self.assertTrue(refused(self.BACK))
        self.assertTrue(refused(words="the agent door: HTTP 502 nothing was sent"))          # an older door: its words
        # a start's text left on the New page is replaced by the next start's, never sent twice (msg 5520/5523)
        self.assertTrue(refused(self.LEFT_5235), "left on the New page: the next start replaces it")
        self.assertTrue(refused(self.LEFT_5520), "the screen bus timed out under load: tried once more")
        self.assertFalse(refused(dict(self.BACK, touched="local_9")), "a pool session took it: the app lists it")
        # the words that decide may come after the 200 characters kept: the whole answer is read (msg 5235's log cut
        # «"code":"left» short)
        long = dict(self.BACK, error="nothing was sent: the model Opus 5.5 could not be set: " + "x" * 200 +
                    " — the driver did not answer: the message may or may not have been delivered")
        self.assertFalse(refused(long))
        self.assertFalse(refused({"error": "the driver did not answer in 200 s: the message may or may not have been "
                                           "delivered", "code": "unknown"}), "it may have gone in (msg 4613)")
        self.assertFalse(refused({"error": "typed, not seen yet", "code": "not-confirmed"}))

    def test_a_start_that_sent_nothing_is_tried_once_more_on_a_new_session(self):
        """DGO-3538: the door says nothing was sent and nothing of it rests — a new session takes it, once."""
        door, call = self.refusing(self.BACK)
        bot = Bot()
        take(self.r, record(self.r, 5301, "/opus תבדוק את השרת"), Ctx(self.r, call, bot))
        (msg, said), = bot.said
        self.assertEqual(said, route.RLM + "בוצע.")                         # answered, by the second session
        self.assertEqual([p for m, p, b in door.calls if m == "POST"],
                         ["/v1/sessions", "/v1/sessions/session-1/messages",
                          "/v1/sessions", "/v1/sessions/session-2/messages"])
        self.assertEqual(desk.load(self.r, GROUP, 5301)["state"], "dropped")

    def test_a_second_start_that_sends_nothing_ends_the_route(self):
        door, call = self.refusing(self.BACK, self.BACK, self.BACK)
        bot = Bot()
        take(self.r, record(self.r, 5302, "/opus תבדוק את השרת"), Ctx(self.r, call, bot))
        self.assertEqual([p for m, p, b in door.calls if (m, p) == ("POST", "/v1/sessions")], ["/v1/sessions"] * 2,
                         "once more, never a third")
        self.assertIn("לא הגיע לספק", bot.said[-1][1])

    def test_msg_5520_a_start_left_on_the_new_page_is_tried_once_more_and_answered(self):
        """msg 5520 (2026-12-17 13:42Z, the Exampler office): the screen bus timed out, the door said «may wait in the
        app's composer», and the request ended unanswered (msg 5523). The next start replaces that New page's text: once
        more, after a pause, and answered."""
        door, call = self.refusing(self.LEFT_5520)
        bot = Bot()
        take(self.r, record(self.r, 5520, "/opus תתקין לשכה חדשה ללקוח לדוגמה"), Ctx(self.r, call, bot))
        (msg, said), = bot.said
        self.assertEqual(said, route.RLM + "בוצע.")
        self.assertEqual([p for m, p, b in door.calls if (m, p) == ("POST", "/v1/sessions")], ["/v1/sessions"] * 2)

    def test_msg_5235_a_text_left_in_the_composer_twice_stays_the_desks(self):
        """msg 5235 (2026-12-16 17:57Z, «תן לשובי הרשאות מלאות» with a photo): the door's 409 «may wait in the app's
        composer», twice — tried once more, never a third time; and the request, with work in it, stays open on a desk
        that runs on the Claude app: the sweep and the lanes take it (msg 4920), never 💔 alone."""
        door, call = self.refusing(self.LEFT_5235, self.LEFT_5235)
        bot = Bot()
        ctx = Ctx(self.r, call, bot)
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            take(self.r, record(self.r, 5235, "/opus תן לשובי הרשאות מלאות"), ctx)
        self.assertEqual([p for m, p, b in door.calls if (m, p) == ("POST", "/v1/sessions")], ["/v1/sessions"] * 2)
        (msg, said), = bot.said
        self.assertIn("לא הגיע לספק", said)
        self.assertIn(route.KEPT.strip(), said)
        self.assertNotIn("לא הועברה למודל אחר", said)
        rec = desk.load(self.r, GROUP, 5235)
        self.assertEqual(rec["state"], "received")
        self.assertNotIn((5235, "💔"), bot.marks)
        self.assertNotIn("routed", rec)
        self.assertTrue(all(p.get("ended") for p in rec.get("promises") or []), "the route's promise ended")
        self.assertIn("nothing was sent", rec["notes"][-1]["text"])
        self.assertEqual(ctx.delivered, [])

    def test_the_desk_keeps_a_request_with_work_only_on_its_own_provider(self):
        ctx = Ctx(self.r, Door(WITH_CLAUDE), Bot())
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            self.assertTrue(route.desk_keeps(ctx, "opus", "תבדוק את השרת", {}))
            self.assertTrue(route.desk_keeps(ctx, "opus", "", {"media": {"kind": "photo"}}), "a photo is work")
            self.assertFalse(route.desk_keeps(ctx, "opus", "  ", {}), "the name alone")
            self.assertFalse(route.desk_keeps(ctx, "ds", "תבדוק", {}), "routed to DeepSeek: not the desk's provider")
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": "azaria"}):
            self.assertFalse(route.desk_keeps(ctx, "opus", "תבדוק את השרת", {}), "a desk on DeepSeek (DGO-3244)")

    def test_a_message_that_may_have_reached_the_app_is_never_the_desks(self):
        """The second reader: a start the app could not confirm may become a session late, which works on his message —
        a lane beside it would be a second worker. Only what never left the drive (msg 5235's text, unsent) is kept."""
        ctx = Ctx(self.r, Door(WITH_CLAUDE), Bot())
        left = ConnectionError("the agent door: HTTP 409 …")
        left.answer = self.LEFT_5235
        late = ConnectionError('the agent door: HTTP 504 {"error":"the driver did not answer in 200 s: the message may or '
                               'may not have been delivered — look at the app before sending it again","code":"unknown"}')
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            keeps = lambda e: route.desk_keeps(ctx, "opus", "תבדוק את השרת", {}, e)   # noqa: E731
            self.assertTrue(keeps(left))
            self.assertTrue(keeps(route.Unstarted("the Claude app did not start pending-x (left-in-composer, it may "
                                                  "have been typed)")))
            self.assertFalse(keeps(late))
            self.assertFalse(keeps(route.Unstarted("the Claude app did not start pending-x (not-confirmed, it may have "
                                                   "been typed)")))
            self.assertFalse(keeps(route.Unstarted("the Claude app did not start pending-x (unknown)")))
            self.assertFalse(keeps(ConnectionError('the Claude app did not start session-1 (the agent door: HTTP 502 '
                                                   '{"error":"typed, not seen yet","code":"not-confirmed"})')))
            # a post the route gave up on, or whose connection was cut: the door may still be typing it (its 250 s
            # against the route's 240 s — the second reader's second round)
            import http.client
            import urllib.error
            for cut in (TimeoutError("timed out"), urllib.error.URLError(TimeoutError("timed out")),
                        http.client.RemoteDisconnected("Remote end closed connection without response"),
                        ConnectionResetError(104, "Connection reset by peer"),
                        ConnectionError("the Claude app did not start pending-x (timed out)")):
                self.assertFalse(keeps(cut), repr(cut))
            # …but the door's own «nothing was sent» is never live, whatever else it says
            self.assertTrue(keeps(ConnectionError("the agent door: HTTP 502 the select timed out; nothing was sent")))

    def silent(self, *broken):
        """The door, silent («timed out») for these calls; every other call is answered."""
        door = Door(WITH_CLAUDE)

        def call(method, path, body=None):
            if (method, path) in broken:
                door.calls.append((method, path, body))
                raise TimeoutError("timed out")
            return door(method, path, body)
        return door, call

    def kept_open(self, msg, call, engine=route.CLAUDE):
        """His request with work in it, through this door → (its record, what was said)."""
        bot = Bot()
        ctx = Ctx(self.r, call, bot)
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": engine}):
            take(self.r, record(self.r, msg, "/opus מה עם הכתבה על 2027"), ctx)
        self.assertEqual(ctx.delivered, [], "no other model takes it at once")
        return desk.load(self.r, GROUP, msg), bot

    def test_msg_9315_an_opening_that_timed_out_leaves_the_request_with_the_desk(self):
        """msg 9315 (2026-12-29 08:01Z, DGO-4721): the door was silent at the session's OPENING, which carries none of his
        words; it was read as «may be live», handed to nobody, and rested until he was answered by hand."""
        door, call = self.silent(("POST", "/v1/sessions"))
        rec, bot = self.kept_open(9315, call)
        self.assertEqual([p for m, p, b in door.calls if p.endswith("/messages")], [], "his words never left")
        self.assertEqual(rec["state"], "received")
        self.assertNotIn("routed", rec, "the route let go of it: the sweep and the lanes take it")
        self.assertIn(route.KEPT.strip(), bot.said[-1][1])
        self.assertNotIn((9315, "💔"), bot.marks)

    def test_a_message_that_timed_out_on_its_way_is_still_never_the_desks(self):
        door, call = self.silent(("POST", "/v1/sessions/session-1/messages"), ("GET", "/v1/sessions/session-1"))
        rec, bot = self.kept_open(9316, call)
        self.assertEqual(rec["state"], "failed", "it may be typed yet: a lane would be a second worker")
        self.assertNotIn(route.KEPT.strip(), bot.said[-1][1])

    def test_a_catalog_that_does_not_answer_leaves_the_request_with_the_desk(self):
        with unittest.mock.patch.object(route, "catalog", side_effect=TimeoutError("timed out")):
            rec, bot = self.kept_open(9317, Door(WITH_CLAUDE))
            self.assertEqual(rec["state"], "received")
            self.assertNotIn("routed", rec)
            self.assertIn(route.KEPT.strip(), bot.said[-1][1])
            self.assertNotIn("לא הועברה למודל אחר", bot.said[-1][1])
            rec, bot = self.kept_open(9318, Door(WITH_CLAUDE), engine="azaria")
            self.assertEqual(rec["state"], "failed", "a desk on another provider never takes it (DGO-3244)")

    def test_a_start_the_app_never_confirms_ends_on_a_claude_desk_too(self):
        late = {"id": "session-1", "running": False, "blank": True, "failed": "not-confirmed", "maybe": True}
        door, call = self.unconfirmed([dict(late) for _ in range(800)])
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            take(self.r, record(self.r, 3174, "/fable תבדוק"), Ctx(self.r, call, Bot()))
        self.assertEqual(desk.load(self.r, GROUP, 3174)["state"], "failed")

    def test_a_providers_own_refusal_ends_as_before(self):
        """msg 4613: a provider that refuses (its limit) is said, and he chooses the next model — never the desk's."""
        door = Door(WITH_CLAUDE)

        def call(method, path, body=None):
            if method == "POST" and path.endswith("/messages"):
                raise ConnectionError('the agent door: HTTP 402 {"error":"You\'ve hit your 5-hour limit · resets 7:10pm",'
                                      '"code":"usage-limit"}')
            return door(method, path, body)
        bot = Bot()
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            take(self.r, record(self.r, 5303, "/opus תבדוק את השרת"), Ctx(self.r, call, bot))
        self.assertEqual(desk.load(self.r, GROUP, 5303)["state"], "failed")
        self.assertNotIn(route.KEPT.strip(), bot.said[-1][1])

    def test_a_slow_app_does_not_take_the_families_away(self):
        """The second reader: the door drops `models` when the app does not answer it in 5 s — /fable, a reply to its
        session (commands.replied → known) and the menu keep the last it listed."""
        door = Door(WITH_CLAUDE)
        self.assertTrue(route.known("fable", door))
        del door.catalog["models"]
        doc = route.catalog(door, fresh=True)
        self.assertEqual(route.resolve("fable", doc), {"provider": "claude", "model": "claude-fable-5-2"})
        self.assertTrue(route.known("claude/claude-fable-5-2", door))
        self.assertIn("fable", [c["command"] for c in route.menu(doc)])


class Parse(unittest.TestCase):
    def test_the_first_word_names_the_model(self):
        self.assertEqual(route.parse("@deepseek תתקין את סטודיו הווידאו"), ("deepseek", "תתקין את סטודיו הווידאו"))
        self.assertEqual(route.parse("＠deepseek: מה המצב?"), ("deepseek", "מה המצב?"))     # a phone's full-width at
        self.assertEqual(route.parse("@qwen3:1.7b. תענה"), ("qwen3:1.7b", "תענה"))
        self.assertEqual(route.parse("@deepseek-official/deepseek-v4-pro x"), ("deepseek-official/deepseek-v4-pro", "x"))
        self.assertEqual(route.parse("@deepseekתתקין"), ("deepseek", "תתקין"))
        self.assertEqual(route.parse("@deepseek:https://x.com/a b"), ("deepseek", "https://x.com/a b"))
        self.assertEqual(route.parse("@deepseek"), ("deepseek", ""))
        self.assertEqual(route.parse("היי גמיני"), ("gemini", "היי גמיני"))
        self.assertEqual(route.parse("היי גמיני תבדוק"), ("gemini", "תבדוק"))
        self.assertEqual(route.parse("שלום ג'מיני"), ("gemini", "שלום ג'מיני"))
        self.assertEqual(route.parse("היי קלוד"), ("sonnet", "היי קלוד"))
        self.assertEqual(route.parse("היי פאבל תעבור על זה"), ("fable", "תעבור על זה"))   # how he spells it (msg 4732)

    def test_a_greeting_names_any_model_the_menu_routes(self):
        """DGO-3550 (msg 5341): «היי glm מה השעה» went to Opus — GLM was connected after the names were written. A Latin
        name after a greeting is any model name the «/» menu routes now, read from the catalog: no line per provider."""
        glm = dict(CATALOG, routableProviders=CATALOG["routableProviders"] + ["glm", "glm-coding"],
                   groups=CATALOG["groups"] + [{"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.3"}]},
                                               {"id": "glm-coding", "name": "GLM · Z.ai · Coding Plan",
                                                "models": [{"id": "glm-5.3"}]}])
        route._CACHE.update(doc=None, at=0.0)
        try:
            self.assertIsNone(route.parse("היי glm מה השעה"))                # no catalog read yet: nothing to name
            self.assertIsNone(route.parse("היי גלם מה השעה"))                # nor in Hebrew: heard from it (DGO-3551)
            route._CACHE.update(doc=glm, at=route.time.time())
            self.assertEqual(route.parse("היי glm מה השעה"), ("glm", "מה השעה"))
            self.assertEqual(route.parse("היי גלם מה השעה"), ("glm", "מה השעה"))             # msg 5338
            self.assertEqual(route.parse("שלום GLM, תבדוק"), ("glm", "תבדוק"))
            self.assertEqual(route.parse("היי coding"), ("coding", "היי coding"))
            self.assertEqual(route.resolve("coding", glm)["provider"], "glm-coding")
            self.assertIsNone(route.parse("היי Moshe מה קורה"))              # a person, not a model
            self.assertIsNone(route.parse("היי dgo"))                        # the group's own word, never a model
            # a local route's short name is a computer's or an office's: «/exampleu» routes, «שלום Exampleu» is a greeting
            self.assertIn("exampleu", [c["command"] for c in route.menu(glm)])
            self.assertIsNone(route.parse("שלום Exampleu"))
            self.assertIsNone(route.parse("היי portable-ubuntu מה נשמע"))
            self.assertEqual(commands.routed({"text": "היי גלם מה השעה"}, door=Door(glm)), ("glm", "מה השעה"))
        finally:
            route._CACHE.update(doc=None, at=0.0)

    #: the HP's door, GET /v1/models at 2026-12-17 06:3xZ: its four routable cloud providers, as the catalog names them
    LIVE = {"default": {"provider": "deepseek-official", "model": "deepseek-v4-pro"},
            "routableProviders": ["deepseek-official", "glm", "glm-coding", "google-gemini", "dgo-ollama-exampleu"],
            "groups": [{"id": "deepseek-official", "name": "DeepSeek",
                        "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]},
                       {"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.3"}, {"id": "glm-5.3-flash"}]},
                       {"id": "glm-coding", "name": "GLM · Z.ai · Coding Plan", "models": [{"id": "glm-5.3"}]},
                       {"id": "google-gemini", "name": "Google Gemini", "models": [{"id": "gemini-3.8-flash"}]},
                       {"id": "dgo-ollama-exampleu", "name": "מודל מקומי · exampleu", "models": [{"id": "qwen3.5:4b"}]}],
            # the Claude app's models beside them (catalog's `?engine=claude`): the families join the «/» menu
            "models": [{"id": i, "section": "main"} for i in CLAUDE_IDS]}

    def test_a_provider_is_reached_whatever_its_route_is_called(self):
        """DGO-3866 (msg 6455/6459: «חיברתי מפתח גמיני וזה לא מציע לי פה את המודלים שלהם … לכל הספקים»): Examplex's Models
        page wrote Gemini's route as «google» (pi-ai's own provider id), the HP's is «google-gemini». The short name
        «gemini» pinned «google-gemini/gemini-3.8-flash», resolved to nothing there and hid the provider: no «/gemini»,
        no «/google», 23 routable models with no name in the group. A provider is reached by its own words — its id's
        and its display name's — and an alias that does not route never hides what the word itself names."""
        examplex = {"default": {"provider": "google", "model": "gemma-4-31b-it"},
                 "routableProviders": ["deepseek-official", "google"],
                 "groups": [{"id": "deepseek-official", "name": "DeepSeek",
                             "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]},
                            {"id": "google", "name": "Google Gemini",
                             "models": [{"id": "deep-research-max-preview-04-2026"}, {"id": "gemini-3.8-flash"},
                                        {"id": "gemma-4-31b-it"}]}]}
        for name in ("gemini", "google"):
            self.assertEqual(route.resolve(name, examplex), {"provider": "google", "model": "gemini-3.8-flash"}, name)
        self.assertEqual(route.resolve("google-gemini/gemini-3.8-flash", examplex)["provider"], "google")
        cmds = [c["command"] for c in route.menu(examplex)]
        self.assertIn("gemini", cmds)
        self.assertIn("google", cmds)
        self.assertEqual(route.unspoken(examplex), [])
        # the pinned model gone from a newer catalog: the alias still reaches its provider, on the office's default
        moved = json.loads(json.dumps(examplex))
        moved["groups"][1]["models"] = [{"id": "gemini-4-flash"}, {"id": "gemma-4-31b-it"}]
        self.assertEqual(route.resolve("gemini", moved), {"provider": "google", "model": "gemma-4-31b-it"})
        # a provider connected later, that no line here names: by its display name's word as by its id
        grok = json.loads(json.dumps(examplex))
        grok["groups"].append({"id": "xai", "name": "Grok (xAI)", "models": [{"id": "grok-5"}]})
        grok["routableProviders"].append("xai")
        self.assertEqual(route.resolve("grok", grok), {"provider": "xai", "model": "grok-5"})
        self.assertIn("xai", [c["command"] for c in route.menu(grok)])
        # the HP's own shape is unchanged, and «claude» stays a family's word, never an API route
        self.assertEqual(route.resolve("gemini", self.LIVE), {"provider": "google-gemini", "model": "gemini-3.8-flash"})
        self.assertEqual(route.resolve("claude", examplex), {})
        # the second reader's three: «dsp» names a model, not a provider — gone, it is {} (NO_SWITCH), never quietly
        # flash; a qualifier after «·» is no model's name; a local model's family is read before a display name
        nopro = json.loads(json.dumps(examplex))
        nopro["groups"][0]["models"] = [{"id": "deepseek-flash"}]
        self.assertEqual(route.resolve("dsp", nopro), {})
        for name in ("plan", "coding-plan"):
            self.assertEqual(route.resolve(name, self.LIVE), {}, name)
        mistral = json.loads(json.dumps(examplex))
        mistral["groups"] += [{"id": "dgo-ollama-exampleu", "name": "מודל מקומי · exampleu", "models": [{"id": "mistral:7b"}]},
                              {"id": "mistralai", "name": "Mistral AI", "models": [{"id": "mistral-large"}]}]
        mistral["routableProviders"] += ["dgo-ollama-exampleu", "mistralai"]
        self.assertEqual(route.resolve("mistral", mistral), {"provider": "dgo-ollama-exampleu", "model": "mistral:7b"})

    def test_a_hebrew_name_is_heard_from_the_catalog(self):
        """DGO-3551 (msg 5344: «אני לא אמור להגיד לך להוסיף כל פעם כשיש ספק חדש»): a Hebrew word after a greeting is the
        catalog's name it sounds like, so a provider connected later is called in Hebrew with no line in route.py."""
        live = self.LIVE
        route._CACHE.update(doc=live, at=route.time.time())
        try:
            for said, name in (("היי גלם מה השעה", "glm"), ("היי קודינג תבדוק", "coding"), ("שלום דיפסיק", "ds"),
                               ("היי גוגל", "google"), ("היי ג'מיני", "gemini")):
                self.assertEqual(route.parse(said)[0], name, said)
                self.assertTrue(route.resolve(name, live), said)
            self.assertEqual(route.heard("דיפסיק", live), "deepseek")           # by sound, beside his own word «ds»
            self.assertEqual(route.word("גלם"), "glm")                         # «הגדר מודל גלם» keeps glm
            # a word that only sounds near, a person, a computer: plain talk
            for said in ("היי כולם מה קורה", "שלום גלעד", "היי פני", "היי דוגמה", "היי שלום"):
                self.assertIsNone(route.parse(said), said)
            # the second reader's: with the Claude families in the menu, a name or a word that sounds like one of them,
            # or puts a vowel where GLM has none, is a greeting — never Sonnet, Fable or GLM
            self.assertIn("sonnet", route.spoken(live))
            for said in ("בוקר טוב שונית, מה שלומך?", "היי פבלו תודה", "היי שנית", "היי סנטה", "היי סונטה",
                         "היי גולם", "היי גלים", "היי גלימה"):
                self.assertIsNone(route.parse(said), said)
                self.assertIsNone(commands.routed({"text": said}, door=Door(live)), said)
            self.assertEqual(route.parse("היי סונט")[0], "sonnet")              # his own words for a family stay
            self.assertEqual(route.parse("היי פייבל")[0], "fable")
            self.assertEqual(route.unspoken(live), [])
            # a provider nobody wrote a word for: Mistral, connected after this file — heard the moment it is routable
            self.assertIsNone(route.parse("היי מיסטרל תסכם"))
            later = dict(live, routableProviders=live["routableProviders"] + ["mistral"],
                         groups=live["groups"] + [{"id": "mistral", "name": "Mistral", "models": [{"id": "mistral-large"}]}])
            route._CACHE.update(doc=later, at=route.time.time())
            self.assertEqual(route.parse("היי מיסטרל תסכם"), ("mistral", "תסכם"))
            self.assertEqual(route.resolve("mistral", later)["provider"], "mistral")
            self.assertNotIn("mistral", route.HEBREW_MODELS.values())
        finally:
            route._CACHE.update(doc=None, at=0.0)

    def test_what_sounds_alike_or_too_short_is_never_a_guess(self):
        """Two providers that sound the same are neither; a name under HEARD_MIN sounds is never heard by sound — «היי פני»
        is not OpenAI — and such a provider is what unspoken names until HEBREW_MODELS has a word for it (G137)."""
        def doc(*groups):
            return {"routableProviders": [g[0] for g in groups],
                    "groups": [{"id": i, "name": n, "models": [{"id": i + "-1"}]} for i, n in groups]}
        twins = doc(("glm", "GLM"), ("galam", "Galam"))
        self.assertEqual(route.sounds("Galam"), route.sounds("GLM"))
        self.assertEqual(route.heard("גלם", twins), "")
        self.assertEqual(route.unspoken(twins), ["glm", "galam"])           # neither is heard: both are said
        self.assertEqual(route.heard("גלם", doc(("glm", "GLM"))), "glm")
        short = doc(("kimi", "Kimi"), ("openai", "OpenAI"))
        self.assertEqual(route.heard("קימי", short), "")
        self.assertEqual(route.heard("פני", short), "")
        self.assertEqual(route.unspoken(short), ["kimi"])                   # OpenAI is «ג'יפיטי» (HEBREW_MODELS)
        self.assertEqual(route.resolve(route.HEBREW_MODELS["ג'יפיטי"], short)["provider"], "openai")
        # however a phone types the geresh: ', ׳ (U+05F3), ’ (U+2019) — the second reader's «היי ג׳יפיטי»
        route._CACHE.update(doc=short, at=route.time.time())
        try:
            for g in ("'", "׳", "’"):
                self.assertEqual(route.parse("היי ג%sיפיטי מה נשמע" % g), ("openai", "מה נשמע"), g)
                self.assertEqual(route.word("ג%sיפיטי" % g), "openai", g)
        finally:
            route._CACHE.update(doc=None, at=0.0)

    def test_sounds_are_one_per_consonant_in_either_script(self):
        for latin, hebrew in (("GLM", "גלם"), ("gemini", "ג'מיני"), ("DeepSeek", "דיפסיק"), ("coding", "קודינג"),
                              ("sonnet", "סונט"), ("fable", "פייבל"), ("Google", "גוגל"), ("Mistral", "מיסטרל"),
                              ("Anthropic", "אנתרופיק"), ("chat", "צ'אט")):
            self.assertEqual(route.sounds(latin), route.sounds(hebrew), (latin, hebrew))
        self.assertNotEqual(route.sounds("כולם"), route.sounds("GLM"))     # ק/כ is never ג
        self.assertEqual(route.sounds("גמה"), "GM")                         # a final ה says nothing
        for latin, hebrew in (("GLM", "גלם"), ("gemini", "גמיני"), ("DeepSeek", "דיפסיק"), ("coding", "קודינג"),
                              ("Google", "גוגל"), ("Mistral", "מיסטרל"), ("Anthropic", "אנתרופיק")):
            self.assertTrue(route.sounds_like(hebrew, latin), (hebrew, latin))
        for hebrew in ("גלים", "גולם", "גלימה"):                           # a vowel where GLM has none
            self.assertFalse(route.sounds_like(hebrew, "GLM"), hebrew)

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


class GroupModel(unittest.TestCase):
    """«/model» (DGO-2861, msg 3242: «/model ds») and «הגדר מודל» (DGO-3338): the group chooses the model its plain
    messages go to — `azaria.model`, the one setting, in the group app's settings (here a file of the test's own)."""

    def setUp(self):
        self.r, self.door, self.bot = Redis(), Door(), Bot()
        self.ctx = Ctx(self.r, self.door, self.bot)
        self.store = own_settings(self)
        route.POLL_S = 0.0
        fresh()

    def kept(self):
        """`azaria.model` as the store holds it — read back, never from what the reply said."""
        return self.store.load_settings()["azaria"]["model"]

    def model(self, mid, text):
        """«/model …» as the relay takes it (commands.take), its thread waited for → his one reply."""
        done, orig = threading.Event(), commands.run_model

        def wrapped(*a, **k):
            try:
                orig(*a, **k)
            finally:
                done.set()
        commands.run_model = wrapped
        try:
            got = commands.take(self.r, record(self.r, mid, text), "TG: ED msg %d %s" % (mid, text), self.ctx)
            self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
            self.assertTrue(done.wait(HANG_S), "«/model»'s thread did not end")
        finally:
            commands.run_model = orig
        (msg, said), = [s for s in self.bot.said if s[0] == mid]
        return said

    def sessions_on(self):
        """The models of the routes' sessions (not the one keep_default opens and archives to put the default back)."""
        return [s["model"] for s in self.door.sessions.values() if not s["archived"]]

    def test_model_alone_lists_what_routes_and_the_groups_model(self):
        route.set_group_model(route.OFF_KEPT)
        lines = self.model(3300, "/model").splitlines()
        self.assertEqual(lines[0], "המודל של הקבוצה: עזריה")
        # msg 6690 (DGO-3916): each provider by the name he says, its models newest first, and what goes to it unsaid
        self.assertEqual(lines[1:6], ["המאמץ של שיחה חדשה: אקסטרה", "", "• דיפסיק · %s" % route.ltr("DeepSeek"),
                                      "   " + route.ltr("deepseek-v4-pro · deepseek-flash"), "   ברירת המחדל של: דיפסיק"])
        at = next(i for i, ln in enumerate(lines) if "dgo-ollama-exampleu" in ln)
        self.assertIn("qwen3.5:4b", lines[at + 1])
        self.assertFalse(any("/dgo" in ln for ln in lines[1:-2]), "the group's own words are not models")
        self.assertEqual(self.ctx.delivered, [])                              # the relay's answer, not the answerer's
        self.assertEqual(desk.load(self.r, GROUP, 3300)["state"], "dropped")
        self.model(3301, "/model dsp")
        self.assertEqual(self.model(3302, "/model").splitlines()[0],
                         "המודל של הקבוצה: דיפסיק · %s" % route.ltr("deepseek-v4-pro"))

    def test_a_chosen_model_takes_every_plain_message(self):
        self.assertEqual(self.model(3310, "/model ds"),                       # from the default, Opus: another door
                         "המודל של הקבוצה: דיפסיק · %s\n%s" % (
                             route.ltr("deepseek-flash"), commands.DOOR_MOVES % "יישום עזריה"))
        self.assertEqual(self.kept(), "ds")                                    # the one setting
        self.assertEqual([k for k in self.r.h.get("__keys__", {}) if "route-model" in k], [],
                         "never in redis again (DGO-3338)")
        plain = ev(3311, "תסכם את השבוע")["data"]
        self.assertEqual(commands.routed(plain, self.ctx), ("ds", "תסכם את השבוע"))   # the bot's reader routes it too
        self.assertTrue(route.Acker(self.bot, self.door, lambda: self.r, lambda data: True,
                                    lambda m: ("message.new", "", m), start=lambda e: True).ack(plain))
        take(self.r, record(self.r, 3311, "תסכם את השבוע"), self.ctx)
        self.assertEqual(self.sessions_on(), [("deepseek-official", "deepseek-flash")])   # as if it began «/ds»
        self.assertEqual(self.ctx.delivered, [])

    def test_set_model_in_his_words_moves_the_setting(self):                  # DGO-3338, msg 4718
        self.assertEqual(self.model(3315, "הגדר מודל dsp"),
                         "המודל של הקבוצה: דיפסיק · %s\n%s" % (
                             route.ltr("deepseek-v4-pro"), commands.DOOR_MOVES % "יישום עזריה"))
        self.assertEqual(self.kept(), "dsp")
        self.assertEqual(self.model(3316, "הגדר מודל דיפסיק"),                 # the same door: nothing to say of it
                         "המודל של הקבוצה: דיפסיק · %s" % route.ltr("deepseek-flash"))
        self.assertEqual(self.kept(), "ds", "a Hebrew name is kept as the name it means")

    def test_who_has_a_model_is_answered_and_sets_nothing(self):              # msg 6690: «ספקים אופוס»
        self.model(3350, "/model ds")
        self.assertEqual(self.model(3351, "ספקים דיפסיק"), "הספקים של דיפסיק:\n• דיפסיק · %s · %s" % (
            route.ltr("DeepSeek"), route.ltr("deepseek-flash")))
        self.assertEqual(self.kept(), "ds")
        self.assertEqual(self.ctx.delivered, [])                              # the relay's answer, not the answerer's

    def test_a_model_named_for_one_message_is_that_messages_only(self):
        # §4.3 (DGO-3338): «@exampleu …» routes that message; the setting moves only by «הגדר מודל», «/model», the screen
        self.model(3317, "/model ds")
        take(self.r, record(self.r, 3318, "@exampleu היי"), self.ctx)
        self.assertEqual(self.kept(), "ds", "nothing is kept from a name said for one message")
        self.assertEqual(commands.routed(ev(3319, "ומה עכשיו")["data"], self.ctx), ("ds", "ומה עכשיו"))

    def test_off_gives_plain_messages_back_to_the_answerer(self):
        # kept as «off» (msg 4031, DGO-3143): with nothing kept, a plain message would be the default's new session
        for i, off in enumerate(("off", "עזריה")):
            self.model(3320 + 3 * i, "/model ds")
            self.assertEqual(self.model(3321 + 3 * i, "/model " + off), "המודל של הקבוצה: עזריה")
            self.assertEqual(self.kept(), route.OFF_KEPT)
            self.assertIsNone(commands.take(self.r, record(self.r, 3322 + 3 * i, "שלום"), "line", self.ctx))
            self.assertEqual(self.door.sessions, {})

    def test_a_name_nothing_answers_to_sets_nothing(self):
        self.assertEqual(self.model(3330, "/model nosuch"), route.names_line("nosuch", CATALOG))
        self.assertIsNone(commands.take(self.r, record(self.r, 3331, "שלום"), "line", self.ctx))
        self.model(3332, "/model ds")
        self.assertEqual(self.model(3333, "/model model"), route.names_line("model", CATALOG))   # never a provider
        self.assertEqual(self.kept(), "ds")                                                     # still ds
        self.assertEqual(route.resolve("model", dict(CATALOG, groups=CATALOG["groups"] + [
            {"id": "model", "name": "x", "models": [{"id": "m"}]}], routableProviders=None)), {})

    def test_a_reply_to_a_message_a_session_posted_itself_continues_that_session(self):
        """DGO-3498: a message the session posted to the group itself (say-group) carries its session's id alone
        (say_group.remember_session, DSH_SESSION_ID); its model is asked of the door, and a reply continues THAT
        session — msg 4942, a reply to the video 4941, must not fall to the answerer."""
        take(self.r, record(self.r, 4940, "@ds תכין סרטון"), self.ctx)
        mine = route.session_of(self.ctx, GROUP, 4940)
        self.assertEqual(mine[1], "deepseek-official/deepseek-flash")
        self.r.cmd("HSET", route.SESSION, "%s:4941" % GROUP, json.dumps({"sid": mine[0]}))
        self.assertEqual(route.session_of(self.ctx, GROUP, 4941), mine)   # the model read from the door
        opened = len(self.door.sessions)
        take(self.r, record(self.r, 4942, "תשנה את הסרטון", reply_to=4941), self.ctx)
        self.assertEqual(len(self.door.sessions), opened)                 # no new session…
        self.assertIn("msg 4942", self.door.sent[mine[0]])               # …it went into the one that posted 4941

    def test_a_claude_app_sessions_label_is_claude_not_anthropic(self):
        """The Claude app's own rows name their provider «anthropic»; route's label (and resolve's) is «claude/…» —
        a reply to a message such a session posted via say-group must continue it, not start another session."""
        class D:
            def __call__(self, method, path, body=None):
                return {"id": "local-anthropic-test", "model": {"provider": "anthropic", "model": "claude-opus-5-5"}}
        ctx = Ctx(self.r, D(), self.bot)
        self.assertEqual(route.session_label(ctx, "local-anthropic-test"), "claude/claude-opus-5-5")
        self.assertEqual(route.resolve("claude/claude-opus-5-5", WITH_CLAUDE),
                         {"provider": "claude", "model": "claude-opus-5-5"})

    def test_a_reply_still_continues_its_own_session(self):
        take(self.r, record(self.r, 3340, "@exampleu פתח את העבודה"), self.ctx)
        mine = route.session_of(self.ctx, GROUP, 3340)
        self.model(3341, "/model ds")
        take(self.r, record(self.r, 3342, "תמשיך", reply_to=3340), self.ctx)
        self.assertIn("msg 3342", self.door.sent[mine[0]])                    # its own session, not the group's model
        self.assertEqual(len(self.sessions_on()), 1)

    def test_commands_and_named_messages_keep_their_rules(self):
        self.model(3350, "/model ds")
        for text in ("/ask מה עכשיו", "@BinaSolutionsAgentBot שלום", "＠exampleu היי", "מצב", "dgo status", ""):
            self.assertIsNone(commands.chosen(ev(3351, text)["data"], self.ctx), text)
        self.assertEqual(commands.routed(ev(3352, "@exampleu היי")["data"], self.ctx), ("exampleu", "היי"))
        os.environ["RELAY_MODE"] = "addressed"                                 # only a message said to her is anyone's
        try:
            self.assertIsNone(commands.chosen(ev(3353, "שלום")["data"], self.ctx))
        finally:
            del os.environ["RELAY_MODE"]

    def test_her_name_and_a_reply_to_a_bot_message_with_a_chosen_model(self):
        """DGO-3498: a reply to the bot's own message goes to the group's chosen model, never to the answerer in
        silence — a session's message is replied's (asked first), one with no session of its own is still the model
        the group asked for. «עזריה …» stays hers."""
        self.model(3360, "/model ds")
        for text in ("עזריה, תפתחי משימה", "עזריה תבדקי את הגיבוי"):
            self.assertIsNone(commands.chosen(ev(3361, text)["data"], self.ctx), text)
        self.ctx.bot_names = {"Azaria"}
        desk.remember(self.r, {"chat_id": GROUP, "message_id": 3362, "sender": "Azaria", "text": "בדקתי, הכל תקין"})
        desk.remember(self.r, {"chat_id": GROUP, "message_id": 3363, "sender": "Moshe", "text": "מישהו בדק?"})
        self.assertEqual(take(self.r, record(self.r, 3364, "תמשיכי", reply_to=3362), self.ctx),
                         {"mark": "", "note": "", "deliver": False})
        self.assertEqual(self.sessions_on(), [("deepseek-official", "deepseek-flash")])   # ds, not the answerer
        self.assertEqual(commands.chosen(ev(3365, "תבדוק", reply_to=3363)["data"], self.ctx), ("ds", "תבדוק"))

    def test_a_recording_with_no_words_stays_the_answerers(self):
        self.model(3370, "/model ds")
        for kind in ("voice", "audio", "video"):                              # its words are the transcript, later
            self.assertIsNone(commands.chosen(ev(3371, "", media={"kind": kind})["data"], self.ctx), kind)
        self.assertEqual(commands.chosen(ev(3372, "", media={"kind": "photo"})["data"], self.ctx), ("ds", ""))
        self.assertEqual(commands.chosen(ev(3373, "תתמלל", media={"kind": "voice"})["data"], self.ctx),
                         ("ds", "תתמלל"))                                    # with words: like any message

    def test_off_needs_no_door(self):
        self.model(3380, "/model ds")
        self.door.down = True
        self.assertEqual(self.model(3381, "/model off"), "המודל של הקבוצה: עזריה")
        self.assertEqual(self.kept(), route.OFF_KEPT)

    def test_with_nothing_chosen_each_new_message_is_a_session_of_its_own_and_a_reply_continues_it(self):
        """THE OWNER'S RULE, msg 4031 (DGO-3143): «אם אני שולח הודעה שלא מגיבה על הודעה קיימת זה פשוט יוצר סשן חדש». On
        2026-12-10 every message of his went to the one answering session, and 4031 itself waited for its turn."""
        self.door = Door(WITH_CLAUDE)
        self.ctx = Ctx(self.r, self.door, self.bot)
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}):
            for mid, text in ((4040, "מה המצב עם האתר?"), (4041, "תבדוק גם את המייל")):
                got = take(self.r, record(self.r, mid, text), self.ctx, line="TG: ED 10:00 UTC msg %d %s" % (mid, text))
                self.assertEqual(got, {"mark": "", "note": "", "deliver": False}, text)
            self.assertEqual(self.ctx.delivered, [], "never a line behind the answerer's turn")
            opened = [b for m, p, b in self.door.calls if (m, p) == ("POST", "/v1/sessions")]
            self.assertEqual(opened, [{"engine": "claude", "model": "claude-opus-5-5", "mode": "bypassPermissions"}] * 2,
                             "two new messages, two sessions — the newest Opus, nothing selected")
            told = [(p, b) for m, p, b in self.door.calls if m == "POST" and p.endswith("/messages")]
            self.assertEqual(sorted({p for p, _ in told}), ["/v1/sessions/session-1/messages",
                                                             "/v1/sessions/session-2/messages"])
            self.assertTrue(all(b.get("lane") == "group" for _, b in told), "the door never holds them")
            self.assertIn("by writing a new message, which is always a session of its own", told[0][1]["text"])
            first = route.session_of(self.ctx, GROUP, 4040)
            answer = next(i for i in range(9000, 9010) if route.session_of(self.ctx, GROUP, i) == first)
            take(self.r, record(self.r, 4042, "ומה עם הדומיין?", reply_to=answer), self.ctx)
            self.assertIn("msg 4042", self.door.sent[first[0]], "a reply to its answer continues THAT session")
            self.assertEqual(len(self.sessions_on()), 2, "…never a third")
            self.ctx.bot_names = {"Azaria"}                    # a reply to the answerer's own words stays hers
            desk.remember(self.r, {"chat_id": GROUP, "message_id": 4043, "sender": "Azaria", "text": "פתחתי משימה"})
            self.assertIsNone(commands.take(self.r, record(self.r, 4044, "תעדכני", reply_to=4043), "line", self.ctx))
            self.assertEqual(len(self.sessions_on()), 2)
            self.assertIsNone(commands.chosen(ev(4045, "עזריה, מה עם המשימות?")["data"], self.ctx), "her name: hers")

    def test_the_default_takes_his_new_message_and_nothing_the_answerer_must_keep(self):
        """The second reader of msg 4031: the default is his rule, not «/model» for everything — what «/model» alone
        never reached (a reply to a message the answerer took, a report, a recording) stays the answerer's."""
        self.door = Door(WITH_CLAUDE)
        self.ctx = Ctx(self.r, self.door, self.bot)
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE, "RELAY_BOT_USERNAME": "AzBot"}):
            self.assertEqual(commands.chosen(ev(4050, "תבדוק את הגיבוי")["data"], self.ctx), ("opus", "תבדוק את הגיבוי"))
            self.assertEqual(commands.chosen(ev(4051, "", media={"kind": "photo"})["data"], self.ctx), ("opus", ""))
            self.assertEqual(commands.chosen(ev(4052, "מה זה?", media={"kind": "photo"})["data"], self.ctx),
                             ("opus", "מה זה?"))
            stays = [ev(4053, "ותוסיף גם את המייל", reply_to=4050),          # his own message the answerer took
                     ev(4054, "תטפל בזה", reply_to=7001),                    # a report the desk never heard
                     ev(4055, "שלום לכולם", out=False),                      # a member's message
                     ev(4056, "תמלל", media={"kind": "voice"}),              # a recording with words
                     ev(4057, "", media={"kind": "audio"}),
                     ev(4058, "הקלטה מהפגישה", media={"kind": "video"}),
                     ev(4059, "", media={"kind": "document", "name": "פגישה.m4a"}),   # a recording sent as a file
                     ev(4060, "", media={"kind": "sticker"}),
                     ev(4061, "", media={"kind": "geo"}),
                     ev(4062, "תגיד @AzBot מה המצב", )]                       # her name mid-text
            for e in stays:
                self.assertIsNone(commands.chosen(e["data"], self.ctx), e["data"])
            self.model(4063, "/model ds")                                    # a name he chose: as it always was
            self.assertEqual(commands.chosen(ev(4064, "שלום לכולם", out=False)["data"], self.ctx), ("ds", "שלום לכולם"))
            self.assertEqual(commands.chosen(ev(4065, "ותוסיף", reply_to=4050)["data"], self.ctx), ("ds", "ותוסיף"))

    def test_a_new_session_that_never_opens_is_said_and_stays_the_desks(self):
        """msg 4052 (2026-12-10): the app left its start in its composer; he is told in one line, and no other model
        takes it — never the answerer at once (msg 4613). Since DGO-3538 (msg 5235 → 4920 «שוב לא מופיע בשום סשן ולא
        מתקדם לשום מקום»), a request with work in it stays OPEN on a desk that runs on the Claude app too: the sweep and
        the lanes take it, on the same provider."""
        self.door = Door(WITH_CLAUDE)
        self.ctx = Ctx(self.r, self.door, self.bot)
        broke = route.Unstarted("the Claude app did not start pending-x (left-in-composer, it may have been typed)")
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}), \
                unittest.mock.patch.object(route, "follow", side_effect=broke):
            take(self.r, record(self.r, 4070, "תבדוק את השרת"), self.ctx, line="TG: ED 11:08 UTC msg 4070 תבדוק את השרת")
        self.assertEqual(self.ctx.delivered, [])                              # not handed to the answerer at once
        rec = desk.load(self.r, GROUP, 4070)
        self.assertEqual(rec["state"], "received")                            # open: the sweep's and the lanes'
        self.assertIn("it may have been typed", rec["notes"][-1]["text"])     # the reason, for whoever takes it
        self.assertNotIn("routed", rec)                                       # the route let go of it (release)
        self.assertIsNone(route.session_of(self.ctx, GROUP, 4070), "a reply to it is no dead promise's")
        self.assertIn((4070, route.RLM + "השיחה החדשה להודעה הזאת לא נפתחה ביישום של קלוד — הבקשה נשארת פתוחה בשולחן "
                                         "הבקשות, וממשיכים אותה משם."),
                      [(m, s) for m, s in self.bot.said])

    def test_a_new_session_that_never_opens_ends_on_a_desk_of_another_provider(self):
        """msg 4613, DGO-3244: a desk that runs on DeepSeek never takes a request routed to Claude — said, and it ends."""
        self.door = Door(WITH_CLAUDE)
        self.ctx = Ctx(self.r, self.door, self.bot)
        broke = route.Unstarted("the Claude app did not start pending-x (left-in-composer, it may have been typed)")
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": "azaria"}), \
                unittest.mock.patch.object(route, "follow", side_effect=broke):
            take(self.r, record(self.r, 4071, "@opus תבדוק את השרת"), self.ctx,
                 line="TG: ED 11:08 UTC msg 4071 @opus תבדוק את השרת")
        self.assertEqual(self.ctx.delivered, [])
        self.assertEqual(desk.load(self.r, GROUP, 4071)["state"], "failed")
        self.assertIn((4071, route.RLM + "השיחה החדשה להודעה הזאת לא נפתחה ביישום של קלוד — ההודעה לא הועברה למודל "
                                         "אחר."),
                      [(m, s) for m, s in self.bot.said])

    def test_a_reply_that_waited_behind_a_promise_that_never_opened_is_said(self):
        """The second reader of msg 4052: a reply continuing a promise waits its turn in it; the promise's own route gives
        it up meanwhile (unstarted forgets it) — the reply is told so, never posted into the dead promise, and no
        other model takes it at once (msg 4613): it stays the desk's, which runs on the Claude app too (DGO-3538)."""
        self.door = Door(WITH_CLAUDE)
        self.ctx = Ctx(self.r, self.door, self.bot)
        route.remember(self.ctx, GROUP, 4080, "pending-x", "claude/claude-opus-5-5")

        def turn(*a, **k):
            route.forget(self.ctx, GROUP, [4080])            # the first route gave it back while this one waited
            return True
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": route.CLAUDE}), \
                unittest.mock.patch.object(route, "its_turn", side_effect=turn):
            take(self.r, record(self.r, 4081, "ומה עם זה?", reply_to=4080), self.ctx,
                 line="TG: ED 11:10 UTC msg 4081 ומה עם זה?")
        self.assertEqual(self.ctx.delivered, [])
        self.assertIn(route.KEPT.strip(), self.bot.said[-1][1])
        self.assertEqual(desk.load(self.r, GROUP, 4081)["state"], "received")
        self.assertEqual([p for m, p, b in self.door.calls if "pending-x" in p], [], "never posted into the dead promise")

    def test_the_one_setting_and_the_door_it_derives(self):
        # DGO-3338: nothing chosen is the newest Opus whatever the engine; GROUP_DEFAULT_MODEL is gone
        with unittest.mock.patch.dict(os.environ, {"RELAY_ENGINE": "", "GROUP_DEFAULT_MODEL": "sonnet"}):
            self.assertEqual(route.group_model(), "opus", "nothing chosen")
            route.set_group_model("ds")
            self.assertEqual(route.group_model(), "ds", "his choice stands")
            route.set_group_model(route.OFF_KEPT)
            self.assertEqual(route.group_model(), "", "«/model off»: the answerer, as he chose")
            route.set_group_model("")
            self.assertEqual(route.group_model(), "opus", "a choice taken away")
            route.set_group_model("אופוס")
            self.assertEqual(self.kept(), "opus")
        with self.assertRaises(ValueError):
            route.set_group_model("no such name!")
        self.assertEqual(self.kept(), "opus", "a refused name changes nothing")
        for name, door in (("opus", "claude"), ("אופוס", "claude"), ("claude", "claude"), ("fable", "claude"),
                           ("claude/claude-opus-5-5", "claude"), ("claude-sonnet-5-5", "claude"), ("", "claude"),
                           ("ds", "ds"), ("דיפסיק", "ds"), ("deepseek-official/deepseek-v4-pro", "ds"),
                           ("open-router/opus", "ds"), ("gemini", "ds"), ("off", "ds"), ("עזריה", "ds")):
            self.assertEqual(route.door_of(name), door, name)

    def test_a_session_opens_on_the_setting_through_its_own_engine(self):
        # the lanes and the group's own session (relay_group.start_session): Claude takes its model at the open,
        # the harness after it; a model of another engine, or none in the catalog, is said — never another model
        self.assertEqual(route.session_pick("opus", WITH_CLAUDE, "claude"), ({"model": "claude-opus-5-5"}, ""))
        self.assertEqual(route.session_pick("dsp", WITH_CLAUDE, "azaria"),
                         ({"provider": "deepseek-official", "model": "deepseek-v4-pro"}, ""))
        self.assertEqual(route.session_pick("off", WITH_CLAUDE, "azaria"), ({}, ""))
        self.assertIn("not of this door's engine", route.session_pick("ds", WITH_CLAUDE, "claude")[1])
        self.assertEqual(route.session_pick("nosuch", WITH_CLAUDE, "azaria")[1], "not a model of this door")
        self.assertEqual(route.session_pick("ds", {}, "azaria")[1], "not checked: the door's model list came back empty")
        # a Claude app slower than its 5 s: the door lists no `models` — not «not a model of this door» (the reader)
        self.assertEqual(route.session_pick("opus", CATALOG, "claude")[1],
                         "not checked: the Claude app's model list came back empty")
        self.assertEqual(route.session_pick("claude-opus-5-5", WITH_CLAUDE, "claude"), ({"model": "claude-opus-5-5"}, ""),
                         "a Claude model by its own id")

    def test_her_name_and_the_claude_alias_are_kept_as_what_they_mean(self):
        for name, kept in (("claude", "sonnet"), ("קלוד", "sonnet"), ("Opus", "opus"), ("azaria", "off"), ("עזריה", "off")):
            route.set_group_model(name)
            self.assertEqual(self.kept(), kept, name)
        self.assertEqual(route.group_model(), "", "Azaria herself: the answerer")


class Follow(unittest.TestCase):
    """Examplen's msg 22, 2026-12-03 (GEN-7, «בשברירי שנייה»; its office's 01bdb9e): DeepSeek answered 1.1 s after the
    message, the door said `running` until 21.6 s — a turn whose `turn.end` is the last event is finished, whatever
    `running` still says."""

    def setUp(self):
        # other classes set route.POLL_S to 0 for speed; with a fake clock that `pause` moves, 0 never reaches `until`
        self.saved, route.POLL_S = route.POLL_S, 1.0

    def tearDown(self):
        route.POLL_S = self.saved

    def door(self, events, running=True, queue=0, paths=None):
        def door(m, p, b=None):
            if paths is not None:
                paths.append(p)
            return {"events": events} if "/messages" in p else {"id": "s", "running": running, "queue": queue}
        return door

    def test_a_promise_whose_start_ended_is_given_back_not_waited_on_for_hours(self):
        """msg 4052 (2026-12-10 11:08Z, DGO-3143): its start waited in the Claude app's line, the app left the typed text
        in its composer («left-in-composer»), and the route read «not-started» once a second until a person took it."""
        not_started = ConnectionError('the agent door: HTTP 409 {"code":"not-started"}')

        def door(rows):
            seen = []

            def call(m, p, b=None):
                if "/messages" in p:                          # a promise has no log yet: the door's 409
                    if seen[-1].get("blank"):
                        raise not_started
                    return {"events": answered("שלום")}
                seen.append(rows[min(len(seen), len(rows) - 1)])
                return seen[-1]
            return call, seen
        failed = {"id": "pending-x", "blank": True, "running": False, "starting": False, "failed": "dropped"}
        t = {"now": 0.0}
        call, seen = door([failed])
        with self.assertRaises(route.Unstarted) as cm:
            route.follow(call, "pending-x", 3600, clock=lambda: t["now"], pause=lambda s: t.update(now=t["now"] + s))
        self.assertLess(t["now"], 5, "nothing was sent: given back at its first look, not after its hours")
        self.assertIn("dropped", str(cm.exception))
        t = {"now": 0.0}                                     # 4052's own: typed, never sent, never adopted by the app
        call, seen = door([dict(failed, failed="left-in-composer", maybe=True)])
        with self.assertRaises(route.Unstarted) as cm:
            route.follow(call, "pending-x", 3600, clock=lambda: t["now"], pause=lambda s: t.update(now=t["now"] + s))
        self.assertLess(t["now"], 5, "a code the app never adopts: no window to wait out")
        self.assertIn("left-in-composer, it may have been typed", str(cm.exception))
        maybe = dict(failed, failed="not-confirmed", maybe=True)
        t = {"now": 0.0}
        call, seen = door([maybe])
        with self.assertRaises(route.Unstarted) as cm:
            route.follow(call, "pending-x", 3600, clock=lambda: t["now"], pause=lambda s: t.update(now=t["now"] + s))
        self.assertGreaterEqual(t["now"], route.ADOPT_S + 60, "a start the app may adopt: its window and a minute first")
        self.assertLess(t["now"], route.ADOPT_S + 65)
        adopted = {"id": "local_y", "running": False}        # the app adopted the session it became (adoptLate)
        t = {"now": 0.0}
        call, seen = door([maybe] * 30 + [adopted])
        self.assertEqual(route.follow(call, "pending-x", 3600, clock=lambda: t["now"],
                                      pause=lambda s: t.update(now=t["now"] + s))[0], "answer", "…then followed as any")
        self.assertEqual(route.follow(self.door(answered("שלום"), running=False), "local_z", 60, clock=lambda: 0,
                                      pause=lambda s: None)[0], "answer", "a session's own row: as before")

    def test_a_turn_that_failed_while_the_session_still_runs_is_not_its_answer(self):
        """The door takes up a turn that failed on a passing error by itself 4 s later (azaria goOnAfterFailure): while
        the session runs, that end is not the answer; once it stops, the refusal is said (the second reader)."""
        t = {"now": 0.0}
        self.assertEqual(route.follow(self.door(REFUSED), "s", 5, clock=lambda: t["now"],
                                      pause=lambda s: t.update(now=t["now"] + s)), ("late", ""))
        t = {"now": 0.0}
        kind, _ = route.follow(self.door(REFUSED, running=False), "s", 5, clock=lambda: t["now"],
                               pause=lambda s: t.update(now=t["now"] + s))
        self.assertEqual(kind, "error")

    def test_a_running_turn_is_looked_at_by_its_tail_only(self):
        paths, t = [], {"now": 0.0}
        going = [{"type": "turn.start", "turn": 1}, {"type": "assistant", "text": "רגע"}]
        route.follow(self.door(going, paths=paths), "s", 5, clock=lambda: t["now"],
                     pause=lambda s: t.update(now=t["now"] + s))
        self.assertTrue(paths and all("limit=300" not in p for p in paths), "the whole log only once the turn ended")
        self.assertTrue(any("limit=%d" % route.TAIL in p for p in paths))

    def test_an_ended_turn_is_taken_while_running_still_says_true(self):
        t = {"now": 0.0}
        kind, what = route.follow(self.door(answered("שלום")), "s", 100, clock=lambda: t["now"],
                                  pause=lambda s: t.update(now=t["now"] + s))
        self.assertEqual((kind, what), ("answer", "שלום"))
        self.assertLessEqual(t["now"], route.POLL_S)                     # the first poll, not 20 s later

    def test_a_turn_still_going_or_a_message_queued_is_waited_for(self):
        going = [{"type": "turn.start", "turn": 1}, {"type": "assistant", "text": "רגע"}]
        for door in (self.door(going), self.door(answered("שלום"), queue=1)):
            t = {"now": 0.0}
            self.assertEqual(route.follow(door, "s", 5, clock=lambda: t["now"],
                                          pause=lambda s: t.update(now=t["now"] + s)), ("late", ""))

    def test_an_earlier_messages_ended_turn_is_still_not_this_ones(self):
        """With `after` (DGO-2811): the last event is a turn's end, but it is the turn before this message's."""
        events = [dict(e, seq=i + 1) for i, e in enumerate(answered("הקודם"))]
        t = {"now": 0.0}
        self.assertEqual(route.follow(self.door(events), "s", 5, clock=lambda: t["now"],
                                      pause=lambda s: t.update(now=t["now"] + s), after=len(events)), ("late", ""))

    def test_follow_gives_the_messages_own_turn_never_the_next_messages(self):
        """DGO-3514, msg 5034: a message arrived in a session whose route was in flight; the relay read the LAST ended
        turn — the later message's — as its answer. With `msg`/`told`, follow returns this message's own turn."""
        def turn(text):
            return [{"type": "turn.start"}, {"type": "user", "text": text}, {"type": "assistant", "text": "תשובה"},
                    {"type": "turn.end", "reason": None}]
        events = [dict(e, seq=i + 1) for i, e in enumerate(
            turn("The desk has recorded msg 100 by itself: msg 100") + turn("The desk has recorded msg 101 by itself: msg 101"))]
        t = {"now": 0.0}
        kind, what = route.follow(self.door(events), "s", 5, clock=lambda: t["now"],
                                  pause=lambda s: t.update(now=t["now"] + s),
                                  msg=100, told="The desk has recorded msg 100 by itself: msg 100")
        self.assertEqual((kind, what), ("answer", "תשובה"), "its own turn's words, not the next message's")
        # msg 101 begins while msg 100's turn is still running and msg 100's message never gets an ended turn of its own:
        # the next turn is the NEXT message's — ("noend"), said in one line, never the other message's answer
        events = [dict(e, seq=i + 1) for i, e in enumerate(
            [{"type": "user", "text": "The desk has recorded msg 100 by itself: msg 100"}] + turn(
                "The desk has recorded msg 101 by itself: msg 101"))]
        t = {"now": 0.0}
        self.assertEqual(route.follow(self.door(events), "s", 5, clock=lambda: t["now"],
                                      pause=lambda s: t.update(now=t["now"] + s),
                                      msg=100, told="The desk has recorded msg 100 by itself: msg 100"), ("noend", ""))

    def test_the_poll_is_a_second(self):
        self.assertLessEqual(POLL_AT_IMPORT, 1)                           # the default, before any test changed it


class PromptWait(unittest.TestCase):
    """DGO-3863: on Examplex, 2026-12-20 17:35Z, five sessions held at the Claude app's approval dialog — said only in the
    door's log and as a board warning that rings nobody; the group was told nothing. A routed session held there
    PROMPT_TELL_S is said below his message, once per dialog — across follows and a restart (redis) — and the route's
    following goes on as before."""

    SINCE = "2026-12-20T17:35:04.000Z"

    def setUp(self):
        self.saved, route.POLL_S = route.POLL_S, 1.0

    def tearDown(self):
        route.POLL_S = self.saved

    @classmethod
    def door(cls, waiting_until, waiting_for=route.PROMPT, queue=0, t=None):
        """The session held at a dialog until `waiting_until` (the fake clock), then its turn answered."""
        def call(m, p, b=None):
            held = t["now"] < waiting_until
            if "/messages" in p:
                return {"events": [] if held else answered("שלום")}
            return {"id": "local_s", "running": held, "queue": queue if held else 0,
                    **({"waiting_for": waiting_for, "waiting_since": cls.SINCE} if held else {})}
        return call

    def run_follow(self, door, waits, t):
        return route.follow(door, "local_s", 900, clock=lambda: t["now"], pause=lambda s: t.update(now=t["now"] + s),
                            waits=waits)

    def test_a_turn_held_at_the_dialog_is_said_once_after_its_grace_and_followed_to_its_answer(self):
        t, told = {"now": 0.0}, []
        kind, what = self.run_follow(self.door(300, t=t), lambda row: told.append((t["now"], row)) or True, t)
        self.assertEqual((kind, what), ("answer", "שלום"), "the route's outcome is the turn's, as before")
        self.assertEqual(len(told), 1, "once per dialog, not once a poll")
        self.assertGreaterEqual(told[0][0], route.PROMPT_TELL_S, "after its grace: a person at the screen may answer first")
        self.assertEqual(told[0][1]["waiting_since"], self.SINCE)

    def test_said_while_a_message_waits_queued_behind_the_held_turn(self):
        """The second reader: a reply queued behind a turn held at the dialog never goes, nor does the turn end — the
        door's `queue` skip came first, and nothing was ever said there (Examplex's cap full of held sessions)."""
        t, told = {"now": 0.0}, []
        self.run_follow(self.door(300, queue=1, t=t), lambda row: told.append(row) or True, t)
        self.assertEqual(len(told), 1)

    def test_a_line_that_did_not_go_out_is_tried_again_after_another_grace(self):
        t, tries = {"now": 0.0}, []

        def waits(row):
            tries.append(t["now"])
            return len(tries) > 1                    # the bot did not send the first; the second goes
        self.run_follow(self.door(400, t=t), waits, t)
        self.assertEqual(len(tries), 2, tries)
        self.assertGreaterEqual(tries[1] - tries[0], route.PROMPT_TELL_S, "not every poll: after another grace")

    def test_a_waits_that_raises_never_ends_the_follow(self):
        t = {"now": 0.0}

        def waits(row):
            raise ConnectionError("the bot is away")
        self.assertEqual(self.run_follow(self.door(200, t=t), waits, t), ("answer", "שלום"))

    def test_a_dialog_answered_within_the_grace_is_never_said(self):
        t, told = {"now": 0.0}, []
        self.run_follow(self.door(route.PROMPT_TELL_S / 2, t=t), lambda row: told.append(row) or True, t)
        self.assertEqual(told, [])

    def test_a_question_is_not_a_permission_prompt(self):
        t, told = {"now": 0.0}, []
        self.run_follow(self.door(300, waiting_for="question", t=t), lambda row: told.append(row) or True, t)
        self.assertEqual(told, [], "a question is answered by the door's own watch (DGO-3597), not here")

    def ctx(self, r, bot):
        return unittest.mock.Mock(bot=bot, redis_fn=lambda: r)

    def row(self, **kw):
        return dict({"id": "local_s", "waiting_for": route.PROMPT, "waiting_since": self.SINCE,
                     "mode_mismatch": {"asked": "bypassPermissions", "got": "default"}}, **kw)

    def test_said_below_his_message_with_its_session_its_time_and_the_mode_it_opened_in(self):
        ctx = self.ctx(Redis(), Replies())
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["he"]):
            self.assertTrue(route.tell_prompt(ctx, {"chat_id": -100, "message_id": 77}, "claude/claude-opus-5-5", self.row()))
        self.assertEqual(len(ctx.bot.said), 1)
        msg, text = ctx.bot.said[0]
        self.assertEqual(msg, 77, "below his message")
        for part in ("claude/claude-opus-5-5", "17:35", "Allow", "«default»", "«bypassPermissions»"):
            self.assertIn(part, text)
        ctx = self.ctx(Redis(), Replies())
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["en"]):
            route.tell_prompt(ctx, {"chat_id": -100, "message_id": 78}, "claude/claude-opus-5-5", self.row(mode_mismatch=None))
        self.assertNotIn("opened in", ctx.bot.said[0][1], "no mode said when the door says none")
        self.assertIn("since 17:35 UTC", ctx.bot.said[0][1])

    def test_one_dialog_is_said_once_across_follows_and_a_restart(self):
        """The second reader: `once` lived in one follow — a reply that continues the session, or a restart's adoption,
        said the same dialog again under the next message."""
        r = Redis()
        ctx = self.ctx(r, Replies())
        self.assertTrue(route.tell_prompt(ctx, {"chat_id": -100, "message_id": 77}, "claude/x", self.row()))
        self.assertTrue(route.tell_prompt(ctx, {"chat_id": -100, "message_id": 79}, "claude/x", self.row()),
                        "said before: True, so the follow does not try again")
        self.assertEqual([m for m, _ in ctx.bot.said], [77])
        route.tell_prompt(ctx, {"chat_id": -100, "message_id": 79}, "claude/x", self.row(waiting_since="2026-12-20T18:02:00.000Z"))
        self.assertEqual([m for m, _ in ctx.bot.said], [77, 79], "a new dialog of the same session is said again")

    def test_a_line_the_bot_did_not_send_leaves_no_mark(self):
        r = Redis()
        down = self.ctx(r, Replies(down=True))
        self.assertFalse(route.tell_prompt(down, {"chat_id": -100, "message_id": 77}, "claude/x", self.row()))
        up = self.ctx(r, Replies())
        self.assertTrue(route.tell_prompt(up, {"chat_id": -100, "message_id": 77}, "claude/x", self.row()))
        self.assertEqual(len(up.bot.said), 1, "said once the bot sends again")

    def test_no_redis_still_says_it(self):
        def gone():
            raise ConnectionError("redis is away")
        ctx = unittest.mock.Mock(bot=Replies(), redis_fn=gone)
        self.assertTrue(route.tell_prompt(ctx, {"chat_id": -100, "message_id": 77}, "claude/x", self.row()))
        self.assertEqual(len(ctx.bot.said), 1, "twice is better than never")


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

    def test_the_short_name_he_types(self):
        """«@ds» is «@deepseek» (the owner, msg 2789) — and only while such a provider is connected."""
        self.assertEqual(self.pick("ds"), self.pick("deepseek"))
        self.assertEqual(self.pick("DS"), self.pick("deepseek"))
        self.assertEqual(self.pick("ds", dict(CATALOG, routableProviders=[DELL])), "")
        self.assertEqual(self.pick("ds", {"models": [{"id": "claude-opus-5-5"}]}), "")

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


#: the HP's door on 2026-12-20 (`./dgo agent --app azaria models --json`), trimmed — GLM's own route and its Coding Plan
#: list the same models — and OpenRouter beside it as its live catalog lists those ids (GET /api/v1/models, DGO-3871)
DIRECT = {"default": {"provider": "glm", "model": "glm-5.4"},
          "routableProviders": ["deepseek-official", "glm", "glm-coding", "google-gemini", DELL, "anthropic"],
          "groups": [{"id": "deepseek-official", "name": "DeepSeek",
                      "models": [{"id": "deepseek-flash", "name": "DeepSeek-V4.1-Flash"},
                                 {"id": "deepseek-v4-pro", "name": "DeepSeek-V4-Pro"}]},
                     {"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.4", "name": "GLM-5.4"},
                                                                     {"id": "glm-5.3", "name": "GLM-5.3"}]},
                     {"id": "glm-coding", "name": "GLM · Z.ai · Coding Plan",
                      "models": [{"id": "glm-5.4", "name": "GLM-5.4"}, {"id": "glm-5.3", "name": "GLM-5.3"}]},
                     {"id": "google-gemini", "name": "Google Gemini",
                      "models": [{"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash"}]},
                     {"id": DELL, "name": "מודל מקומי · portable-ubuntu", "models": [{"id": "qwen3.5:4b"}]},
                     {"id": "anthropic", "name": "Anthropic · Claude",
                      "models": [{"id": "claude-fable-5-2", "name": "Claude Fable 5.2"},
                                 {"id": "claude-opus-5-5", "name": "Claude Opus 5.5"}]}]}
OPENROUTER = {"id": "openrouter", "name": "OpenRouter", "models": [
    {"id": i, "name": n} for i, n in (
        ("meta/muse-glimmer-30b", "Meta: Muse Glimmer 30B"), ("meta/muse-glimmer-30b:batch", "Meta: Muse Glimmer 30B"),
        ("meta/muse-glimmer-1.5", "Meta: Muse Glimmer 1.5"), ("meta/muse-spark-1.3", "Meta: Muse Spark 1.3"),
        ("anthropic/claude-opus-5.5", "Anthropic: Claude Opus 5.5"), ("z-ai/glm-5.4", "Z.ai: GLM 5.4"),
        ("z-ai/glm-4.5-air", "Z.ai: GLM 4.5 Air"), ("google/gemini-3.8-flash", "Google: Gemini 3.8 Flash"),
        ("deepseek/deepseek-v4.1-flash-1214", "DeepSeek: V4.1 Flash"), ("openai/gpt-5.6-luna", "OpenAI: GPT-5.6 Luna"),
        ("openai/gpt-5.6-luna:batch", "OpenAI: GPT-5.6 Luna"), ("qwen/qwen3-coder", "Qwen: Qwen3 Coder"),
        # two the live catalog taught (2026-12-21): a date is not a version, and a flavour word is no model's name
        ("openai/gpt-4o-2024-11-20", "OpenAI: GPT-4o (2024-11-20)"),
        ("nvidia/llama-3.3-nemotron-super-49b-v1.5", "NVIDIA: Llama 3.3 Nemotron Super 49B v1.5"))]}
WITH_OPENROUTER = dict(DIRECT, routableProviders=DIRECT["routableProviders"] + ["openrouter"],
                       groups=DIRECT["groups"] + [OPENROUTER])
GLIMMER = {"provider": "openrouter", "model": "meta/muse-glimmer-1.5"}


class Gateway(unittest.TestCase):
    """DGO-3871 — the owner, msg 6480: «שאוכל לכתוב "היי גלימר" פה בצט ולדבר עם glimmer 1.5 של מטא דרך open router וגם כל
    שאר המודלים … ושיהיה ברור לאיזה ספק ההודעה הולכת כשיש כמה ספקים לאותו מודל». OpenRouter is one route to every
    model it serves, by their companies' ids; the direct provider comes first, the gateway when none serves the model, a
    provider he names is his choice, and a reply whose model has more than one way in names the one it went through."""

    def setUp(self):
        self.r = Redis()
        route.POLL_S = 0.0
        fresh()
        self.addCleanup(fresh)

    def heard_in(self, doc):
        route._CACHE.update(doc=doc, at=route.time.time())

    def test_hey_glimmer_reaches_glimmer_1_5_and_hey_glm_stays_glm(self):
        """«גלימר» is g-l-m-r, Meta's «glimmer» (a word Meta's models alone carry), and its newest model is 1.5 — the
        older muse-glimmer-30b's «30b» is a size, not a version. «גלם» is g-l-m: GLM's own name, heard before any
        model's word, on GLM's own route. Before OpenRouter is connected nothing is called Glimmer: plain talk."""
        self.assertEqual((route.sounds("גלימר"), route.sounds("glimmer"), route.sounds("גלם")), ("GLMR", "GLMR", "GLM"))
        self.heard_in(WITH_OPENROUTER)
        self.assertEqual(route.parse("היי גלימר, מה שלומך?"), ("glimmer", "מה שלומך?"))
        self.assertEqual(route.resolve("glimmer", WITH_OPENROUTER), GLIMMER)
        self.assertEqual(route.parse("היי glimmer תסכם")[0], "glimmer")
        self.assertEqual(route.parse("היי גלם מה השעה"), ("glm", "מה השעה"))
        self.assertEqual(route.resolve("glm", WITH_OPENROUTER), {"provider": "glm", "model": "glm-5.4"})
        self.assertEqual(commands.routed({"text": "היי גלימר מה נשמע"}, door=Door(WITH_OPENROUTER)),
                         ("glimmer", "מה נשמע"))
        # near, never a guess — and «ספיר» is Sapir: «Super» comes after Nemotron's version, a flavour, not its name
        for said in ("היי גולם", "היי גלים", "היי גלימה", "היי כולם", "שלום גלעד", "היי ספיר מה נשמע"):
            self.assertIsNone(route.parse(said), said)
        self.heard_in(DIRECT)
        self.assertIsNone(route.parse("היי גלימר מה שלומך"))
        self.assertEqual(route.resolve("glimmer", DIRECT), {})
        self.assertEqual(route.parse("היי גלם מה השעה"), ("glm", "מה השעה"))

    def test_a_provider_he_names_is_his_choice(self):
        """«@openrouter/glimmer» — the model inside the provider by its words, its key or its id; the session's own label
        continues it; the gateway alone runs the office's default model through it."""
        doc = WITH_OPENROUTER
        self.assertEqual(route.parse("＠openrouter/glimmer תסכם את זה"), ("openrouter/glimmer", "תסכם את זה"))
        for name, pick in (("openrouter/glimmer", GLIMMER), ("openrouter/muse-glimmer", GLIMMER),
                           ("openrouter/meta/muse-glimmer-1.5", GLIMMER),
                           ("openrouter/anthropic/claude-opus-5.5", ("openrouter", "anthropic/claude-opus-5.5")),
                           ("openrouter/z-ai/glm-5.4", ("openrouter", "z-ai/glm-5.4")),
                           ("openrouter/gpt", ("openrouter", "openai/gpt-5.6-luna")),       # the plain one, not :batch
                           ("glm-coding/glm-5.4", ("glm-coding", "glm-5.4")),
                           ("anthropic/claude-opus-5.5", ("anthropic", "claude-opus-5-5")),  # the same model, its key
                           ("deepseek/flash", ("deepseek-official", "deepseek-flash")),
                           ("openrouter", ("openrouter", "z-ai/glm-5.4"))):                 # the default, through it
            pick = pick if isinstance(pick, dict) else {"provider": pick[0], "model": pick[1]}
            self.assertEqual(route.resolve(name, doc), pick, name)
        self.assertEqual(route.resolve("openrouter/meta/no-such-model", doc), {})
        self.assertEqual(route.resolve("openrouter/glimmer-2", doc), {})                 # a version is matched whole

    def test_a_companys_id_goes_to_its_direct_provider_first_then_the_gateway(self):
        """The default order, documented in route.py: the direct provider first — by its id or display name («z-ai» is
        «GLM · Z.ai») — and OpenRouter only when no direct one serves the model. A word everyone's models carry is
        nobody's name; the names that reached a provider before still reach it."""
        doc = WITH_OPENROUTER
        for name, pick in (("z-ai/glm-5.4", ("glm", "glm-5.4")),
                           ("google/gemini-3.8-flash", ("google-gemini", "gemini-3.8-flash")),
                           ("anthropic/claude-opus-5.5", ("anthropic", "claude-opus-5-5")),
                           ("z-ai/glm-4.5-air", ("openrouter", "z-ai/glm-4.5-air")),
                           ("meta/muse-glimmer-1.5", ("openrouter", "meta/muse-glimmer-1.5")),
                           ("deepseek/deepseek-v4.1-flash-1214", ("openrouter", "deepseek/deepseek-v4.1-flash-1214")),
                           ("openai", ("openrouter", "openai/gpt-5.6-luna")),               # «היי ג'יפיטי» (G137)
                           ("muse", ("openrouter", "meta/muse-glimmer-1.5")),
                           ("deepseek", ("deepseek-official", "deepseek-flash")),
                           ("gemini", ("google-gemini", "gemini-3.8-flash")),
                           ("glm", ("glm", "glm-5.4"))):
            self.assertEqual(route.resolve(name, doc), {"provider": pick[0], "model": pick[1]}, name)
        for name in ("flash", "coder2", "moshe", "super", "luna"):           # everyone's, or a flavour: nobody's
            self.assertEqual(route.resolve(name, doc), {}, name)
        self.heard_in(doc)
        self.assertEqual(route.parse("היי ג'יפיטי תכתוב שיר")[0], "openai")
        self.assertEqual(route.resolve("meta/muse-glimmer-1.5", DIRECT), {})            # no gateway: nobody serves it
        self.assertEqual(route.resolve("z-ai/glm-5.4", DIRECT), {"provider": "glm", "model": "glm-5.4"})

    def test_a_reply_names_its_provider_only_when_its_model_has_more_than_one(self):
        """«<model> · דרך <provider>»: through a gateway, or a model another connected provider serves too (GLM's route
        and its Coding Plan; Claude Opus direct and through OpenRouter). A model one provider alone serves has no label
        line, as always (msgs 2670/2671), and neither has the Claude app's own session."""
        doc, R = WITH_OPENROUTER, route.RLM
        self.assertEqual(route.via(GLIMMER, doc), R + "⁦Muse Glimmer 1.5⁩ · דרך ⁦OpenRouter⁩")
        self.assertEqual(route.via({"provider": "glm", "model": "glm-5.4"}, doc), R + "⁦GLM-5.4⁩ · דרך ⁦GLM · Z.ai⁩")
        self.assertEqual(route.via({"provider": "anthropic", "model": "claude-opus-5-5"}, doc),
                         R + "⁦Claude Opus 5.5⁩ · דרך ⁦Anthropic · Claude⁩")
        self.assertEqual(route.via({"provider": "openrouter", "model": "z-ai/glm-5.4"}, doc),
                         R + "⁦GLM 5.4⁩ · דרך ⁦OpenRouter⁩")
        for pick in ({"provider": "deepseek-official", "model": "deepseek-v4-pro"},
                     {"provider": "anthropic", "model": "claude-fable-5-2"}, {"provider": DELL, "model": "qwen3.5:4b"},
                     {"provider": "claude", "model": "claude-opus-5-5"}):
            self.assertEqual(route.via(pick, doc), "", pick)
        self.assertEqual(route.via({"provider": "anthropic", "model": "claude-opus-5-5"}, DIRECT), "")
        # two computers serving one model: still the office's own, no line (the screen's twoWays skips them too)
        two = dict(doc, groups=doc["groups"] + [{"id": "dgo-ollama-exampleu", "name": "מודל מקומי · exampleu",
                                                 "models": [{"id": "qwen3.5:4b"}]}])
        self.assertEqual(route.via({"provider": DELL, "model": "qwen3.5:4b"}, two), "")
        self.assertFalse(route.gateway(("dgo-ollama-x", "X", ["hf.co/a/b-gguf", "hf.co/c/d-gguf"])))   # its own pulls
        # an English DGO: the line in English, left to right — a Hebrew answer below it keeps its own mark
        with unittest.mock.patch.object(route.language, "office", return_value="en"):
            self.assertEqual(route.via(GLIMMER, doc), route.LRM + "⁦Muse Glimmer 1.5⁩ · via ⁦OpenRouter⁩")

    def test_a_greeting_to_a_person_stays_a_greeting(self):
        """The second reader (DGO-3871): a person's name, or a word that says what KIND of model, after «היי» is never
        a model — on the HP's door as it is (Gemini's «Deep Research Max») and with OpenRouter's hundreds."""
        gem = {"id": "google-gemini", "name": "Google Gemini",
               "models": [{"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash"},
                          {"id": "deep-research-max-preview-04-2026", "name": "Deep Research Max Preview (04-2026)"},
                          {"id": "gemini-3.8-pro", "name": "Gemini 3.8 Pro"}]}
        more = [{"id": "~openai/gpt-astra-latest", "name": "OpenAI: GPT Astra (latest)"},
                {"id": "elorian/glimpse", "name": "Elorian: Glimpse"},
                {"id": "amazon/nova-micro-v1", "name": "Amazon: Nova Micro 1.0"}]
        hp = dict(DIRECT, groups=[gem if g["id"] == "google-gemini" else g for g in DIRECT["groups"]])
        orr = dict(OPENROUTER, models=OPENROUTER["models"] + more)
        both = dict(hp, routableProviders=hp["routableProviders"] + ["openrouter"], groups=hp["groups"] + [orr])
        for doc in (hp, both):
            self.heard_in(doc)
            for said in ("היי מקס מה קורה", "היי Max", "היי פלאש", "היי pro", "היי deep", "היי preview", "היי latest",
                         "היי אסתר מה שלומך", "היי לירון", "היי מכר", "היי Luna", "היי ספיר מה נשמע"):
                self.assertIsNone(route.parse(said), said)
            self.assertEqual(route.parse("היי ג'מיני מה השעה"), ("gemini", "מה השעה"))
        self.heard_in(both)
        self.assertEqual(route.parse("היי גלימר מה נשמע"), ("glimmer", "מה נשמע"))
        self.assertEqual(route.resolve("glimmer", both), GLIMMER)
        # the newest of a family: a number glued to its name counts, a size and a date do not
        self.assertEqual(route._best(["qwen/qwen-2.5-72b-instruct", "qwen/qwen3-coder"]), "qwen/qwen3-coder")
        self.assertEqual(route._best(["mistralai/mistral-small-2603", "mistralai/mistral-small-3.2-24b-instruct"]),
                         "mistralai/mistral-small-3.2-24b-instruct")
        self.assertEqual(route._version("meta/muse-glimmer-30b"), ((), ()))
        self.assertEqual(route._version("openai/gpt-4o-2024-11-20"), ((4,), (2024, 11, 20)))
        self.assertEqual(route._version("deepseek/deepseek-v4.1-flash-1214"), ((4, 1), (1214,)))

    def test_hey_glimmer_in_the_group_runs_on_glimmer_and_its_reply_says_through_openrouter(self):
        """The whole way, as the group has it: «היי גלימר …» opens a session on OpenRouter's Glimmer 1.5, and its reply
        opens with the one line naming the provider — in its first message only. «@ds» (one provider) has none."""
        door, bot = Door(WITH_OPENROUTER, events={"openrouter": answered("שלום! אני Glimmer.")}), Bot()
        ctx = Ctx(self.r, door, bot)
        self.heard_in(route.catalog(door))
        e = record(self.r, 6481, "היי גלימר מה נשמע")
        self.assertEqual(take(self.r, e, ctx, line="TG: ED 21:30 UTC msg 6481 היי גלימר מה נשמע"),
                         {"mark": "", "note": "", "deliver": False})
        self.assertIn(("openrouter", "meta/muse-glimmer-1.5"), [(p, m) for _, p, m in door.models_selected()])
        (msg, said), = bot.said
        self.assertEqual(msg, 6481)
        self.assertEqual(said, route.RLM + "⁦Muse Glimmer 1.5⁩ · דרך ⁦OpenRouter⁩\n" + route.RLM + "שלום! אני Glimmer.")
        self.assertEqual(route.said_of(ctx, e["data"])[0][1], "שלום! אני Glimmer.")   # the ledger keeps his words alone
        e = record(self.r, 6482, "@ds מה השעה")
        take(self.r, e, ctx, line="TG: ED 21:31 UTC msg 6482 @ds מה השעה")
        self.assertEqual([t for m, t in bot.said if m == 6482], [route.RLM + "בוצע."])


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
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "azaria", "tools", "llm-routes.mjs")
        if not os.path.exists(src):
            self.skipTest("azaria is not beside this folder")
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
        # a line the provider marks as its word between commands (DGO-4537) is never the answer, whatever its number
        between = {"type": "assistant", "text": "בודק עכשיו", "update": True}
        turn = [{"type": "turn.start", "seq": 1}, {**between, "seq": 2}, {"type": "tool.call", "seq": 3}]
        self.assertEqual(route.outcome(turn + [{"type": "assistant", "seq": 5, "text": "מוכן"}, {"type": "turn.end", "seq": 6, "reason": "done"}]), ("answer", "מוכן"))
        self.assertEqual(route.outcome(turn + [{"type": "turn.end", "seq": 5, "reason": "done"}]), ("empty", "done"))

    def test_a_dot_after_the_answer_adds_nothing_and_takes_nothing_away(self):
        # msg 9422 (DGO-3683): the answer, then the Stop hook sent the session back, and it wrote «.»
        say = lambda seq, text: {"type": "assistant", "seq": seq, "text": text}  # noqa: E731
        end, tool = {"type": "turn.end", "seq": 9, "reason": "done"}, {"type": "tool.call", "seq": 6}
        opened = [{"type": "turn.start", "seq": 1}, say(2, "Checking the desk."), {"type": "tool.call", "seq": 3}]
        self.assertEqual(route.outcome(opened + [say(5, "פתחתי באג."), say(7, "."), end]), ("answer", "פתחתי באג."))
        self.assertEqual(route.outcome(opened + [say(5, "פתחתי באג."), say(7, "."), say(8, "."), end]), ("answer", "פתחתי באג."))
        # sent back, it worked some more: the answer is still the one before, where the door says that it was sent back
        self.assertEqual(route.outcome(opened + [say(4, "פתחתי באג."), {"type": "hook", "seq": 5}, tool, say(8, "."), end]),
                         ("answer", "פתחתי באג."))
        # a line of work its tools followed is no answer, and a «.» alone is itself
        self.assertEqual(route.outcome(opened + [say(8, "."), end]), ("answer", "."))
        self.assertEqual(route.outcome([opened[0], say(2, "."), end]), ("answer", "."))

    def test_a_stop_is_said_as_a_stop_and_its_last_line_is_no_answer(self):
        # Azaria's own engine writes every stop as {kind: aborted}, with who did it (read on the HP, 28.12.2026): the
        # line before the next tool was posted as the answer, and a stop with no line was «ended with nothing said»
        turn = [{"type": "turn.start", "seq": 1}, {"type": "assistant", "seq": 2, "text": "Let me check the files."},
                {"type": "tool.call", "seq": 2}]
        end = lambda who: {"type": "turn.end", "seq": 3, "reason": {"kind": "aborted", "reason": {"kind": who}}}  # noqa: E731
        self.assertEqual(route.outcome(turn + [end("user")]), ("stopped", "user"))
        self.assertEqual(route.outcome(turn[:1] + [end("user")]), ("stopped", "user"))
        # the engine went down under it: cut, as any other turn that was — the desk has the request again
        self.assertEqual(route.outcome(turn + [end("disposed")]), ("cut", "aborted"))
        self.assertEqual(route.outcome(turn + [{"type": "turn.end", "reason": "aborted"}]), ("cut", "aborted"))
        for lang in route.WORDS:
            self.assertEqual(route.WORDS[lang]["stopped"].count("%s"), 1)

    def test_a_refusal_a_full_context_and_a_turn_still_running(self):
        kind, err = route.outcome(REFUSED)
        self.assertEqual((kind, err["status"]), ("error", 402))
        self.assertEqual(route.outcome(REFUSED[:3]), ("", ""))
        self.assertEqual(route.outcome(FULL), ("empty", "max-tokens"))

    def test_a_refusal_is_one_plain_line(self):
        pick = {"provider": "deepseek-official", "model": "deepseek-flash"}
        line = route.error_line(pick, route.outcome(REFUSED)[1])
        self.assertNotIn("\n", line)
        self.assertIn("402", line)
        self.assertNotIn("Insufficient Balance", line, "a provider's balance is never in the group (msg 4714)")
        self.assertNotIn("request_id", line)
        self.assertIn("deepseek-official/deepseek-flash", line)
        self.assertIn("הספק לא עונה כרגע", line)
        self.assertNotIn("נגמרה", line)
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

    def test_a_429_that_says_the_balance_is_spent_never_names_it_in_the_group(self):
        # Z.ai on 2026-12-15 (every GLM turn from 17:40Z): no status, the 429 and a quoted four-digit code in the message
        glm = {"provider": "glm", "model": "glm-5.3"}
        err = {"message": '429: {"code":"1113","message":"Insufficient balance or no resource package. Please recharge."}',
               "code": "QUOTA"}
        line = route.error_line(glm, route.inner(err))
        self.assertIn("402", line)
        self.assertIn("הספק לא עונה כרגע", line)
        for words in ("balance", "recharge", "1113"):
            self.assertNotIn(words, line, "msg 4714: a provider's balance is never in the group")
        # a rate limit is still said as it came
        line = route.error_line(glm, route.inner({"status": 429, "message": "Rate limit reached for requests"}))
        self.assertIn("429", line)
        self.assertIn("Rate limit", line)
        # a message that opens with its own 401/402 gives the number, never the message as the status (the second reader)
        line = route.error_line(glm, route.inner({"message": '402: {"error":"Insufficient Balance"}'}))
        self.assertIn("402", line)
        self.assertNotIn("Balance", line)
        line = route.error_line(glm, route.inner({"message": "401: refused at http://10.0.0.5:8080", "code": "AUTH"}))
        self.assertIn("401", line)
        self.assertNotIn("10.0.0.5", line)

    def test_a_block_under_the_providers_terms_says_so_never_the_harness_code(self):
        """DGO-3945: the words came with a link, so all of them were dropped and he read «PI_AI_ERROR» four times."""
        opus = {"provider": "anthropic", "model": "claude-opus-5-5"}
        words = ("This request was blocked as it seems to violate Anthropic's Terms of Service restrictions on something. "
                 "To learn more, visit https://www.anthropic.com/legal/commercial-terms. API integrators: see "
                 "https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback")
        line = route.error_line(opus, route.inner({"message": words, "code": "PI_AI_ERROR"}))
        self.assertIn(route.dgo_words()["terms"], line)
        self.assertNotIn("PI_AI_ERROR", line)
        self.assertNotIn("://", line)
        # any other sentence with an address goes alone, and what is left is the reason
        line = route.error_line(opus, route.inner({"message": "The file is too large. See http://10.0.0.5:8080/x for more.",
                                                   "code": "PI_AI_ERROR"}))
        self.assertIn("The file is too large.", line)
        self.assertNotIn("10.0.0.5", line)
        line = route.error_line(opus, route.inner({"message": "at http://10.0.0.5:8080", "code": "PI_AI_ERROR"}))
        self.assertNotIn("PI_AI_ERROR", line)
        self.assertIn(route.dgo_words()["error"], line)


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

    def test_a_late_save_is_put_back_on_a_door_that_saves_only_when_asked(self):
        # azaria since DGO-3645 saves a select as the default only when asked: the put-back asks
        door = Door(saves=False)
        door.catalog["default"] = dict(self.PICK)                              # a save that landed late all the same
        self.assertEqual(route.keep_default(door, dict(CATALOG["default"]), self.PICK, pause=lambda s: None), "restored")
        self.assertEqual(door.catalog["default"], CATALOG["default"])
        put_back = [c for c in door.calls if c[:2] != ("POST", "/v1/sessions") and c[0] == "POST" and c[1].endswith("/model")]
        self.assertEqual([c[2].get("default") for c in put_back], [True])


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
        self.assertEqual(said, route.RLM + "בוצע.")                          # the answer's first letter first (msg 2671)
        rec = desk.load(self.r, GROUP, 2561)
        self.assertEqual(rec["state"], "dropped")
        self.assertEqual(rec["answers"], [9001])
        self.assertIn("answered by the model he chose", rec["history"][-1]["note"])
        self.assertIn((2561, "💯"), bot.marks)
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
        self.assertIn("הספק לא עונה כרגע", said)
        self.assertNotIn("נגמרה", said, "a provider's balance is never in the group (msg 4714)")
        self.assertIn("לא הועברה למודל אחר", said)          # no automatic switch (msg 4613)
        self.assertNotIn("\n", said)
        rec = desk.load(self.r, GROUP, 2563)
        self.assertEqual(rec["state"], "failed")             # it ends there: neither the desk nor the answerer takes it
        self.assertEqual(bot.marks[-1], (2563, "💔"))        # a refusal is a failure, never 💯 (msg 4665)
        self.assertEqual(door.catalog["default"], CATALOG["default"])        # the select did not leave it on DeepSeek
        # a route that gave up kept nothing: its promise is ENDED — 4511 read «kept: true» with no reply (DGO-2613)
        (p,) = [p for p in rec["promises"] if p["what"].startswith(route.ROUTED)]
        self.assertFalse(p.get("kept"), p)
        self.assertTrue(p.get("ended"), p)

    def test_a_providers_cap_said_as_its_reply_is_a_refusal(self):
        cap = answered("You've hit your weekly limit · resets Dec 15, 4pm (Asia/Jerusalem)")   # msg 4085
        door, bot = Door(events={"deepseek-official": cap}), Bot()
        take(self.r, record(self.r, 2564, "@deepseek מה המצב"), Ctx(self.r, door, bot))
        said = bot.said[-1][1]
        self.assertIn("תקרת השימוש", said)
        self.assertIn("לא הועברה למודל אחר", said)
        self.assertNotIn("..", said.replace(route.PDI, ""))                             # one full stop, not two
        self.assertEqual(desk.load(self.r, GROUP, 2564)["state"], "failed")             # msg 4613, 4665

    def test_the_apps_session_cap_is_a_refusal_never_a_100(self):
        # msg 4690: «You've hit your session limit» was not a period the cap knew — it went out as his answer and
        # closed 4689 under 💯 (msg 4693)
        cap = answered("You've hit your session limit · resets 5pm (Asia/Jerusalem)")
        door, bot = Door(events={"deepseek-official": cap}), Bot()
        take(self.r, record(self.r, 2566, "@deepseek תשנה את השם"), Ctx(self.r, door, bot))
        self.assertIn("תקרת השימוש", bot.said[-1][1])
        self.assertNotIn(desk.load(self.r, GROUP, 2566)["state"], ("dropped", "done"))
        self.assertNotIn((2566, "💯"), bot.marks)

    def test_a_short_answer_that_only_says_resets_is_his_answer(self):
        door, bot = Door(events={"deepseek-official": answered("המונה מתאפס כל לילה (it resets nightly)")}), Bot()
        take(self.r, record(self.r, 2565, "@deepseek מתי המונה מתאפס"), Ctx(self.r, door, bot))
        self.assertIn("מתאפס כל לילה", "".join(t for _, t in bot.said))
        self.assertNotIn("חזרה לשולחן", "".join(t for _, t in bot.said))

    def test_a_full_context_says_why(self):
        door, bot = Door(events={DELL: FULL}), Bot()
        take(self.r, record(self.r, 2571, "@ollama מה השעה"), Ctx(self.r, door, bot))
        self.assertIn("max-tokens", bot.said[0][1])

    def test_a_persons_mention_gets_no_names_line_and_reaches_the_answerer(self):
        """msg 6996, DGO-3970: «@person05» in Exf — a member's tag — was answered «No provider is connected by the name
        @person05». A name near no provider is a person's @mention: no line in the group, the answerer has it."""
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2564, "@moshe_cohen תבדוק את החשבונית"), ctx, line="TG: msg 2564 @moshe_cohen …")
        self.assertEqual(door.sessions, {})
        self.assertEqual(bot.said, [])
        (handed,), = [ctx.delivered]
        self.assertTrue(handed.startswith("TG: msg 2564 @moshe_cohen …"))
        self.assertIn("a person's @mention", handed)
        self.assertIn(desk.load(self.r, GROUP, 2564)["state"], desk.OPEN)     # never dropped: it may be a request

    def test_a_name_near_a_provider_gets_the_names_and_still_reaches_the_answerer(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2566, "@deepsek תבדוק"), ctx, line="TG: msg 2566 @deepsek …")
        self.assertEqual(door.sessions, {})
        (msg, said), = bot.said
        self.assertIn("@deepseek", said)
        self.assertIn("@exampleu", said)
        self.assertNotIn("\n", said)
        (handed,), = [ctx.delivered]
        self.assertTrue(handed.startswith("TG: msg 2566 @deepsek …"))

    def test_meant_a_provider(self):
        for name in ("deepsek", "bs", "openrouter/x", "qwen3:9b", "gpt", "qwen", "kimi", "mistral", "gemma3",
                     "deepseek-v4-prr", "glm-4.7x"):
            self.assertTrue(route.meant_a_provider(name, CATALOG), name)
        # people's tags — the second reader's near-misses among them (an id's fragment, a name with more after it)
        for name in ("person05", "moshe_cohen", "person08", "claudia", "urban", "officially", "codingman", "deepseekbot",
                     "gemini_fan"):
            self.assertFalse(route.meant_a_provider(name, CATALOG), name)

    def test_the_name_alone_says_it_is_connected(self):
        door, bot = Door(), Bot()
        take(self.r, record(self.r, 2565, "@deepseek"), Ctx(self.r, door, bot))
        self.assertEqual(door.sessions, {})
        self.assertIn("deepseek-official/deepseek-flash", bot.said[0][1])

    def test_greeting_alone_routes_to_the_model(self):
        door, bot = Door(), Bot()
        take(self.r, record(self.r, 2576, "היי דיפסיק"), Ctx(self.r, door, bot))
        self.assertEqual(len(door.sent), 1)
        self.assertIn("בוצע.", bot.said[0][1])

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

    def test_a_model_he_names_that_nothing_routes_is_said_and_no_other_model_takes_it(self):
        """msg 4613: «היי ג'מיני …» while Gemini is not connected went to the answerer under a names line (the second
        reader of DGO-2753) — a model's name is never a person's @mention."""
        bot = Bot()
        ctx = Ctx(self.r, Door(), bot)
        take(self.r, record(self.r, 2570, "היי ג'מיני תבדוק את זה"), ctx)
        (msg, said), = bot.said
        self.assertIn(route.NO_SWITCH.strip(), said)
        self.assertEqual(ctx.delivered, [])
        self.assertEqual(desk.load(self.r, GROUP, 2570)["state"], "failed")

    def test_a_route_that_breaks_is_said_and_no_other_model_takes_it(self):
        """msg 4613 (DGO-2753): «בטוח לא החלפת ספק אוטומטי … זה פשוט מחזיר לי הודעה שמסבירה מה קרה בקצרה». DGO-3244 gave a
        broken route to the answerer, on another provider; now he is told in one line and the request ends there."""
        door, bot = Door(), Bot()

        def broken(method, path, body=None):
            if method == "POST" and path.endswith("/messages"):
                raise ConnectionError("the agent door: HTTP 502 http://azaria:3081 nothing was sent")
            return door(method, path, body)
        ctx = Ctx(self.r, broken, bot)
        take(self.r, record(self.r, 2568, "@exampleu שלום"), ctx)
        (msg, said), = bot.said
        self.assertIn(route.NO_SWITCH.strip(), said)
        self.assertEqual(ctx.delivered, [])                                   # never the answerer's
        self.assertNotIn("azaria", said)                                     # the door's words stay in the log
        self.assertNotIn("502", said)
        rec = desk.load(self.r, GROUP, 2568)
        now = desk.parse_at(desk.now())
        self.assertEqual(rec["state"], "failed")                              # 💔, out of the sweep (msg 4665)
        self.assertEqual(desk.carried(rec, now), [])                          # no promise holds it

    def test_a_session_out_of_time_is_cancelled_said_and_ends(self):
        door, bot = Door(), Bot()
        door.__class__ = type("Busy", (Door,), {"__call__": lambda s, m, p, b=None: (
            {"id": p, "running": True} if m == "GET" and p.count("/") == 3 else
            {"events": [{"type": "turn.start", "turn": 1}, {"type": "assistant", "text": "עוד עובד…"}]}
            if m == "GET" and "/messages" in p else Door.__call__(s, m, p, b))})
        t = {"now": 1_000_000.0}

        def clock():
            t["now"] += 1800
            return t["now"]
        take(self.r, record(self.r, 2573, "@exampleu עבודה ארוכה"), Ctx(self.r, door, bot), clock=clock)
        self.assertEqual(len(door.cancelled), 1)
        self.assertIn("עצרתי אותו", bot.said[0][1])
        self.assertIn(route.NO_SWITCH.strip(), bot.said[0][1])
        rec = desk.load(self.r, GROUP, 2573)
        self.assertEqual(rec["state"], "failed")          # said, and no other model takes it (msg 4613)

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

    def test_a_stale_catalog_is_kept_over_a_refresh_that_fails(self):
        """The second reader, 2026-12-03: in «addressed» mode a refresh that failed made «@ds …» neither routed nor a
        request — it vanished. The catalog as last read answers instead, and the door is asked again a minute later."""
        doc = route.catalog(Door())

        def down(method, path, body=None):
            raise ConnectionError("the agent door: HTTP 502")
        route._CACHE["at"] -= route.CATALOG_S + 1
        self.assertIs(route.catalog(down), doc)
        self.assertTrue(route.known("deepseek", down))
        self.assertLess(route._CACHE["at"] + route.CATALOG_S - route.time.time(), 61)   # not at every message
        fresh()
        with self.assertRaises(ConnectionError):                            # nothing read before: still says so
            route.catalog(down)

    def test_a_refusal_never_carries_the_keys_end(self):
        line = route.error_line({"provider": "deepseek-official", "model": "deepseek-flash"},
                                {"status": 401, "message": "Authentication Fails, Your api key: ****abcd is invalid"})
        self.assertNotIn("abcd", line)
        self.assertIn("401", line)

    def test_the_live_answer_is_tried_once_when_its_first_reply_fails(self):
        """The second reader: a reply Telegram took before the read timed out came back as None, and every next event
        posted the partial answer again."""
        class Slow:
            tries = 0

            def reply(self, chat, msg, body):
                self.tries += 1
                return None
        ctx = type("C", (), {"bot": Slow(), "redis_fn": lambda self: None})()
        words = route.Words(ctx, {"chat_id": GROUP, "message_id": 2580})
        for seq in range(1, 9, 2):                                      # four answer steps, each known at the next
            words.event("assistant", {"seq": seq, "text": "התשובה נכתבת עכשיו, צעד %d." % seq})
            words.event("attempt.start", {"seq": seq + 1})
        self.assertEqual(ctx.bot.tries, 1)

    def test_a_promise_the_doors_line_still_holds_is_followed_once_it_starts(self):
        """msg 4046 (2026-12-10, DGO-3143): its start waited ~80 s in the Claude app's line for the app's one hand, the
        first look at its events answered 409 «not-started», and its words were given up for the whole turn."""
        class Once:
            sent = None

            def reply(self, chat, msg, body):
                self.sent = body
                return 78
        refused = ConnectionError('the agent door: HTTP 409 {"error":"pending-7dca13a0 starts with its first message",'
                                  '"code":"not-started"}')

        def door(started_after):
            tries = []

            def open_events(path):
                tries.append(path)
                if len(tries) <= started_after:
                    raise refused
                return [b"event: assistant\n", ("data: %s\n" % json.dumps({"seq": 2, "text": "האתר מאובטח."})).encode(),
                        b"\n", b"event: turn.end\n", b"data: {}\n", b"\n"]
            return open_events, tries
        ctx = type("C", (), {"bot": Once(), "redis_fn": lambda self: None})()
        words = route.Words(ctx, {"chat_id": GROUP, "message_id": 4046})
        open_events, tries = door(started_after=2)
        with unittest.mock.patch.object(words.stopped, "wait", lambda s: False):      # no real pauses
            words.follow(open_events, "pending-7dca13a0", until=time.time() + 60)
        self.assertEqual(len(tries), 3, "looked at again until the promise is a session")
        self.assertIn("האתר מאובטח.", ctx.bot.sent or "", "…and its words reached him live")
        ctx = type("C", (), {"bot": Once(), "redis_fn": lambda self: None})()
        words = route.Words(ctx, {"chat_id": GROUP, "message_id": 4047})
        open_events, tries = door(started_after=5)
        words.follow(open_events, "local_04089e65", until=time.time() + 60)
        self.assertEqual(len(tries), 1, "a session's own refusal is not waited on: its answer comes at its turn's end")
        self.assertIsNone(ctx.bot.sent)

    def test_a_step_that_turns_into_a_tool_call_is_never_sent(self):
        """msg 3306: «זה ענה טוב. רק שהסתבך לו קצת» — the reply was left on the model's own thinking about a checkout,
        cut mid-word («…אשתמש בב»): a step was shown once it looked like an answer, and its tool call came after. Then it
        was rewritten (DGO-3115), then deleted; now it is never sent: a step goes out only once it is known as an
        answer (msg 3844: nothing in the group is rewritten or taken back)."""
        class Once:
            sent = None

            def reply(self, chat, msg, body):
                self.sent = body
                return 77
        ctx = type("C", (), {"bot": Once(), "redis_fn": lambda self: None})()
        words = route.Words(ctx, {"chat_id": GROUP, "message_id": 2582})
        words.lead = "שלום, אני על זה"
        words.event("delta", {"kind": "text", "text": "אני " * 40})
        words.event("assistant", {"seq": 3, "text": "אני " * 40})
        words.event("tool.call", {"seq": 3, "name": "dgo"})             # …it was narration
        words.event("tool.result", {"seq": 4})
        self.assertIsNone(ctx.bot.sent)

    def test_the_live_answers_first_reply_continues_its_session_at_once(self):
        """msg 3138: a reply to the answer's first words found no session until the answer ended."""
        ctx = Ctx(self.r, Door(), Bot())
        words = route.Words(ctx, {"chat_id": GROUP, "message_id": 2581})
        words.session = ("s-2581", "deepseek-official/deepseek-flash")
        words.event("assistant", {"seq": 1, "text": "התשובה הראשונה, ארוכה מספיק כדי להיות תשובה."})
        words.event("attempt.start", {"seq": 2})                        # the turn goes on: that step was an answer
        self.assertTrue(words.sent)
        self.assertEqual(route.session_of(ctx, GROUP, words.sent), ("s-2581", "deepseek-official/deepseek-flash"))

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


    def created(self, door):
        """How many sessions the door was asked to open (a put-back's own blank one counts: it is not a route's)."""
        return len([c for c in door.calls if c[:2] == ("POST", "/v1/sessions")])

    def test_a_reply_continues_the_session_of_its_message(self):
        """THE OWNER'S RULE (msg 2994): «אם מגיבים על הודעה אז זה תמיד ממשיך מהסשן של אותה הודעה … זה לא יוצר סשן חדש»."""
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2600, "@deepseek פתח את העבודה"), ctx)
        mine = route.session_of(ctx, GROUP, 2600)
        self.assertEqual(mine[1], "deepseek-official/deepseek-flash")
        opened, said_once = self.created(door), list(bot.said)
        take(self.r, record(self.r, 2601, "@deepseek תמשיך", reply_to=2600), ctx)
        self.assertEqual(self.created(door), opened)                          # no session was opened for the reply
        self.assertIn("msg 2601", door.sent[mine[0]])                         # its message went into that one
        self.assertEqual(route.session_of(ctx, GROUP, 2601), mine)
        self.assertEqual(bot.said[:len(said_once)], said_once)                # the first answer stays as it was
        # …and his reply to the bot's own answer goes there too (the same rule, in his words)
        self.assertEqual(route.session_of(ctx, GROUP, said_once[0][0]), mine)

    def test_a_reply_to_the_bots_answer_continues_the_same_session(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2602, "@deepseek מה המצב"), ctx)
        mine, opened = route.session_of(ctx, GROUP, 2602), self.created(door)
        (answer, _), = bot.said
        take(self.r, record(self.r, 2603, "@deepseek תסביר", reply_to=answer), ctx)
        self.assertEqual(self.created(door), opened)
        self.assertIn("msg 2603", door.sent[mine[0]])

    def test_a_conversation_the_provider_blocked_is_not_sent_to_it_again(self):
        """Msg 7424, on 6930-6934: each reply went into the blocked conversation, with all that was blocked in it, and
        was blocked again. A reply to any of its messages opens a conversation of its own; an ordinary refusal does not."""
        blocked = ("This request was blocked as it seems to violate Anthropic's Terms of Service restrictions on something. "
                   "To learn more, visit https://www.anthropic.com/legal/commercial-terms.")
        for words, closes in ((blocked, True), ("Overloaded", False)):
            self.r = Redis()
            end = {"type": "turn.end", "turn": 1, "reason": {"kind": "error", "error": {
                "message": words, "code": "PI_AI_ERROR"}}}
            door, bot = Door(events={"deepseek-official": REFUSED[:3] + [end]}), Bot()
            ctx = Ctx(self.r, door, bot)
            take(self.r, record(self.r, 2620, "@deepseek פתח את העבודה"), ctx)
            mine = route.session_of(ctx, GROUP, 2620)
            self.assertEqual(route.dgo_words()["terms_next"] in bot.said[-1][1], closes, bot.said[-1])
            for n, to in enumerate((2620, bot.said[-1][0])):          # his own message, and the line he was told
                take(self.r, record(self.r, 2621 + n, "@deepseek ומה עם זה", reply_to=to), ctx)
                self.assertEqual("msg %d" % (2621 + n) in door.sent[mine[0]], not closes)
                self.assertEqual(route.session_of(ctx, GROUP, 2621 + n) == mine, not closes)

    def test_a_reply_naming_another_model_is_a_session_of_its_own(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2604, "@deepseek מה המצב"), ctx)
        take(self.r, record(self.r, 2605, "@deepseek-v4-pro תמשיך", reply_to=2604), ctx)
        second = route.session_of(ctx, GROUP, 2605)
        self.assertNotEqual(second, route.session_of(ctx, GROUP, 2604))       # another model: a session of its own
        self.assertEqual(door.sessions[second[0]]["model"], ("deepseek-official", "deepseek-v4-pro"))

    def test_a_reply_opening_with_a_name_nothing_answers_to_still_continues_its_session(self):
        """msg 3138: «@bs תראה הגבתי פה … לא הגיע לסשן הצפציפי שהגבתי עליו» — «@bs», «@ds» mistyped, went to the names
        line and the answerer; a reply continues the session of its message whatever name it opens with."""
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2610, "@deepseek פתח את העבודה"), ctx)
        mine, opened = route.session_of(ctx, GROUP, 2610), self.created(door)
        said = len(bot.said)
        take(self.r, record(self.r, 2611, "@bs תראה הגבתי פה", reply_to=2610), ctx)
        self.assertEqual(self.created(door), opened)                           # no new session…
        self.assertIn("msg 2611", door.sent[mine[0]])                          # …it went into that one
        self.assertFalse(any("אין ספק מחובר" in t for _, t in bot.said[said:]))  # no «no such provider» line
        # and «@bs» that replies to nothing is still the names line (a person's @mention may be meant)
        take(self.r, record(self.r, 2612, "@bs שלום"), ctx)
        self.assertTrue(any("אין ספק מחובר" in t for _, t in bot.said))

    def test_a_plain_reply_continues_the_session_too(self):
        """msg 3025: «פתרת את עניין התגובה שממשיך סשן ?» — a reply without «@» continues that session as well."""
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2608, "@deepseek פתח את העבודה"), ctx)
        mine, opened = route.session_of(ctx, GROUP, 2608), self.created(door)
        (answer, _), = bot.said
        self.assertEqual(commands.routed(ev(2609, "תמשיך", reply_to=2608)["data"], ctx),
                         ("deepseek-official/deepseek-flash", "תמשיך"))        # the bot's reader routes it too
        take(self.r, record(self.r, 2609, "תמשיך", reply_to=2608), ctx)
        self.assertIn("msg 2609", door.sent[mine[0]])
        take(self.r, record(self.r, 2610, "ותסביר", reply_to=answer), ctx)
        self.assertIn("msg 2610", door.sent[mine[0]])
        self.assertEqual(self.created(door), opened)                          # no session was opened for either
        self.assertEqual(route.session_of(ctx, GROUP, 2610), mine)

    def test_a_plain_reply_is_the_answerers_when_no_session_answered_it(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        self.assertIsNone(commands.take(self.r, record(self.r, 2611, "שלום", reply_to=1), "line", ctx))
        self.assertIsNone(commands.take(self.r, record(self.r, 2612, "שלום"), "line", ctx))
        self.assertEqual(door.sessions, {})

    def test_a_command_in_a_reply_stays_a_command(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2613, "@deepseek מה המצב"), ctx)
        self.assertIsNone(commands.replied(ev(2614, "משימה: לבדוק את הגיבוי", reply_to=2613)["data"], ctx))
        # «מצב» as a reply is not a command (commands.py: it asks about that message's subject) — so it is the session's
        self.assertIsNotNone(commands.replied(ev(2615, "מצב", reply_to=2613)["data"], ctx))

    def test_a_plain_reply_to_a_model_no_longer_connected_is_the_answerers(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        route.remember(ctx, GROUP, 2615, "sid-gone", "gone-provider/gone-model")
        self.assertIsNone(commands.replied(ev(2616, "תמשיך", reply_to=2615)["data"], ctx))

    def test_a_message_that_replies_to_nothing_is_a_session_of_its_own(self):
        door, bot = Door(), Bot()
        ctx = Ctx(self.r, door, bot)
        take(self.r, record(self.r, 2606, "@deepseek ראשונה"), ctx)
        take(self.r, record(self.r, 2607, "@deepseek שנייה"), ctx)
        first, second = route.session_of(ctx, GROUP, 2606), route.session_of(ctx, GROUP, 2607)
        self.assertTrue(first and second)
        self.assertNotEqual(first, second)

    # ── while the answer is still written (DGO-2778, msg 3138) ──
    FIRST = ("בודק את הגיבוי של הלילה: הקבצים של אתמול נמצאים בדרייב, ועכשיו אני משווה את הגודל שלהם לגודל של "
             "שלשום כדי לדעת אם משהו חסר.")
    SECOND = "גם הדיסק תקין: 41% בשימוש."

    def go(self, ctx, mid, text, **kw):
        """commands.take as the relay's reader calls it, its route left on its own thread → set when that route ends."""
        done, orig = threading.Event(), route.run

        def run(*a, **k):
            try:
                orig(*a, **k)
            finally:
                done.set()
        route.run = run                       # only the thread take starts now: the other route keeps its own
        try:
            got = commands.take(self.r, record(self.r, mid, text, **kw), "TG: msg %s %s" % (mid, text), ctx)
        finally:
            route.run = orig
        self.assertEqual(got, {"mark": "", "note": "", "deliver": False})
        return done

    def live(self, then=()):
        was = route.POLL_S
        route.POLL_S = 0.01                   # the route's own pause is time.sleep here: a real hundredth of a second
        self.addCleanup(setattr, route, "POLL_S", was)
        door, bot = Live(then), Bot()
        self.addCleanup(self.settle, door)
        ctx = Ctx(self.r, door, bot)
        ctx.door_events = door.events_of
        return door, bot, ctx

    @staticmethod
    def settle(door):
        """A test that failed leaves no route following a turn nobody ends."""
        for _ in range(5):
            for sid in [s for s, on in list(door.on.items()) if on]:
                door.end(sid, "…")

    def opening(self, door, bot, ctx, mid):
        """«@deepseek …» as msg `mid`, its session's first answer step known while the turn runs — its text, then the
        next step's start (Words' own: no model's opening) → (sid, the reply's id)."""
        ended = self.go(ctx, mid, "@deepseek תבדוק את הגיבוי")
        self.assertTrue(soon(lambda: door.posted))
        sid = door.posted[0][0]
        with door.cv:
            door.add(sid, {"type": "assistant", "text": self.FIRST}, {"type": "attempt.start"})
        self.assertTrue(soon(lambda: bot.said), "the answer's first step is his reply while the turn runs")
        return ended, sid, 9001

    def test_the_live_answers_own_first_reply_is_the_sessions_while_its_turn_runs(self):
        """msg 3138 at the route: the reply Words sent itself was remembered only once the answer ended — a reply to it
        in the meantime found no session and went to the answerer."""
        door, bot, ctx = self.live()
        ended, sid, first = self.opening(door, bot, ctx, 2620)
        self.assertTrue(soon(lambda: route.session_of(ctx, GROUP, first) == (sid, "deepseek-official/deepseek-flash")))
        self.assertTrue(door.on[sid], "…while its turn still runs")
        self.assertEqual(commands.replied(ev(2621, "ותבדוק גם את הדיסק", reply_to=first)["data"], ctx),
                         ("deepseek-official/deepseek-flash", "ותבדוק גם את הדיסק"))
        door.end(sid, self.FIRST)
        self.assertTrue(ended.wait(HANG_S))
        self.assertEqual(bot.said, [(2620, route.RLM + self.FIRST)])

    def test_a_reply_while_the_answer_is_written_goes_in_once_that_answer_is_out(self):
        """The second reader of DGO-2778: a reply posted into a session whose turn still ran waited in the door's queue;
        the first route's follow waited on that queue past its own turn, and its conclude wrote the SECOND answer into
        the first answer's reply — both showing the same text. One route at a time in a session (route.its_turn)."""
        door, bot, ctx = self.live(then=[self.SECOND])
        ended, sid, first = self.opening(door, bot, ctx, 2622)
        self.assertTrue(soon(lambda: route.session_of(ctx, GROUP, first)))
        answered_too = self.go(ctx, 2623, "ותבדוק גם את הדיסק", reply_to=first)   # his plain reply, the turn running
        self.assertTrue(soon(lambda: len(route._ALONE.get(sid) or []) == 2), "his reply waits its turn in the session")
        waiting = json.loads(self.r.h[route.FLIGHT]["%s:2623" % GROUP])
        self.assertIn("msg 2623", waiting["told"])                            # kept, should the relay stop now
        self.assertFalse(soon(lambda: len(door.posted) > 1, 0.3), "nothing goes into the session while its turn runs")
        door.end(sid, self.FIRST)
        self.assertTrue(ended.wait(HANG_S) and answered_too.wait(HANG_S))
        self.assertEqual(self.created(door), 1)                               # the same session …
        self.assertIn("msg 2623", door.posted[1][1])                          # … took his reply after its answer
        self.assertEqual(bot.said, [(2622, route.RLM + self.FIRST),           # the first answer stays as it was
                                    (2623, route.RLM + self.SECOND)])         # and his reply has its own
        self.assertEqual(route.session_of(ctx, GROUP, 2623), (sid, "deepseek-official/deepseek-flash"))
        self.assertEqual(route.session_of(ctx, GROUP, 9002), (sid, "deepseek-official/deepseek-flash"))
        self.assertNotIn(sid, route._ALONE)                                   # nothing left holding it
        self.assertEqual(self.r.h.get(route.FLIGHT) or {}, {})

    def test_a_reply_waiting_its_turn_when_the_relay_stops_goes_in_after_the_route_before_it(self):
        """The second reader of DGO-2778, again: a reply waiting its turn was not in FLIGHT — a restart left it unposted
        and unanswered for 3 h 15 min. It is kept with what it will say (`told`); the next run lines the routes up in
        the order he sent them, before any starts, and posts it once the answer before it is out."""
        door, bot, ctx = self.live(then=[self.SECOND])
        ds, label = {"provider": "deepseek-official", "model": "deepseek-flash"}, "deepseek-official/deepseek-flash"
        sid = door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        e1 = record(self.r, 2624, "@deepseek תבדוק את הגיבוי")
        e2 = record(self.r, 2625, "ותבדוק גם את הדיסק", reply_to=9001)
        door("POST", "/v1/sessions/%s/messages" % sid, {"text": "msg 2624 …"})      # its turn still runs
        first = bot.reply(GROUP, 2624, route.RLM + self.FIRST)                     # 9001: its answer's first step
        self.r.h.setdefault("__keys__", {})[route.ANS % (GROUP, 2624)] = json.dumps([[first, self.FIRST]])   # the ledger
        # as the run that stopped left them, the later message written first: HGETALL keeps no order
        route.flight_keep(ctx, e2["data"], label, ds, sid, time.time() + 60, told="msg 2625 ותבדוק גם את הדיסק")
        route.flight_keep(ctx, e1["data"], "deepseek", ds, sid, time.time() + 60)
        threads = []

        def spawn(target, args, name):
            threads.append(threading.Thread(target=target, args=args, name=name))
            threads[-1].start()
        self.assertEqual(route.adopt(ctx, spawn=spawn), [2624, 2625])
        self.assertFalse(soon(lambda: len(door.posted) > 1, 0.3), "nothing goes into the session while its turn runs")
        door.end(sid, self.FIRST)
        for t in threads:
            t.join(5)
        self.assertEqual(door.posted[1], (sid, "msg 2625 ותבדוק גם את הדיסק"))
        self.assertEqual(bot.said, [(2624, route.RLM + self.FIRST), (2625, route.RLM + self.SECOND)])
        self.assertEqual(route.session_of(ctx, GROUP, 2625), (sid, label))
        self.assertEqual(self.r.h.get(route.FLIGHT) or {}, {})
        self.assertNotIn(sid, route._ALONE)

    def test_a_reply_whose_time_runs_out_behind_the_route_before_it_is_said_and_ends(self):
        """…said as it is — not «a fault in the door» (the second reader of DGO-2778) — and its message never goes in."""
        door, bot, ctx = self.live()
        sid = door("POST", "/v1/sessions", {"engine": "azaria"})["id"]
        route.remember(ctx, GROUP, 9001, sid, "deepseek-official/deepseek-flash")
        ahead = route.line_up(sid, 2626)                  # the route before it, still working
        self.addCleanup(route.leave, sid, ahead)
        was = route.WAIT_S
        route.WAIT_S = 0.2
        self.addCleanup(setattr, route, "WAIT_S", was)
        self.assertTrue(self.go(ctx, 2627, "ותבדוק גם את הדיסק", reply_to=9001).wait(HANG_S))
        (msg, said), = bot.said
        self.assertEqual(msg, 2627)
        self.assertIn("עוד עבד על ההודעה הקודמת", said)
        self.assertNotIn("תקלה", said)
        self.assertEqual(door.posted, [])                 # its message never went in
        self.assertIn(route.NO_SWITCH.strip(), said)
        rec = desk.load(self.r, GROUP, 2627)
        self.assertEqual(rec["state"], "failed")          # said, and no other model takes it (msg 4613)
        self.assertEqual(self.r.h.get(route.FLIGHT) or {}, {})
        self.assertEqual(route._ALONE[sid], [ahead])      # and it kept no place in the line

    def test_replies_waiting_for_one_session_go_in_the_order_he_sent_them(self):
        first = route.line_up("s-order", 1)
        self.assertTrue(route.its_turn("s-order", first))
        went = []

        def wait(me):
            if route.its_turn("s-order", me, time.time() + 5):
                went.append(me[0])
                route.leave("s-order", me)
        threads = [threading.Thread(target=wait, args=(route.line_up("s-order", msg),)) for msg in (2, 3, 4)]
        for t in threads:
            t.start()
        route.leave("s-order", first)
        for t in threads:
            t.join(5)
        self.assertEqual(went, [2, 3, 4])
        self.assertNotIn("s-order", route._ALONE)
        held, late = route.line_up("s-x", 1), route.line_up("s-x", 2)
        self.assertTrue(route.its_turn("s-x", held))
        self.assertFalse(route.its_turn("s-x", late, time.time() + 0.05))     # its time came first: it holds nothing
        self.assertFalse(route.its_turn("s-x", route.line_up("s-x", 3)))      # no `until`: not at once is not at all
        self.assertEqual(route._ALONE["s-x"], [held])                         # and neither kept a place
        route.leave("s-x", late)                                              # a token not in the line moves nothing
        self.assertEqual(route._ALONE["s-x"], [held])
        route.leave("s-x", held)
        self.assertNotIn("s-x", route._ALONE)


class Unreached(unittest.TestCase):
    """DGO-4017: the Examplef office's answer to msg 283 met «Connection reset by peer» at 16:37Z on 2026-12-22; Telegram
    was reached again at 17:21Z and the answer never went out. What surely never left goes out when it can — once."""

    def setUp(self):
        import urllib.error
        self.r = Redis()
        fresh()
        self.saved = (commands.http_json, commands.Bot.AGAIN_S, commands.log, route.log)
        commands.Bot.AGAIN_S = 0
        self.lines, self.sent, self.outcomes, self.pauses, self.now, self.began = [], [], [], [], 0.0, []
        commands.log = route.log = self.lines.append
        self.down = urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
        self.http = lambda code: urllib.error.HTTPError("u", code, "said", {}, None)

        def http_json(url, body=None, *a, **k):
            e = self.outcomes.pop(0) if self.outcomes else None
            if e is not None:
                raise e
            self.sent.append(body["text"])
            return {"result": {"message_id": 9000 + len(self.sent)}}
        commands.http_json = http_json
        self.bot = commands.Bot(lambda: "tok")
        self.bot.mark = lambda *a: None

    def tearDown(self):
        commands.http_json, commands.Bot.AGAIN_S, commands.log, route.log = self.saved

    def pause(self, s):
        self.pauses.append(s)
        self.now += s

    def once_back(self, *outcomes):
        self.outcomes = list(outcomes)
        ctx, data = Ctx(self.r, Door(), self.bot), {"chat_id": GROUP, "message_id": 283}
        first = self.bot.reply(GROUP, 283, "התשובה")
        return first or route.once_back(ctx, data, self.bot.reply, "התשובה", lambda: self.began.append(self.now),
                                        clock=lambda: self.now, pause=self.pause)

    def test_one_reset_is_tried_again_at_once(self):
        self.assertEqual(self.once_back(self.down), 9001)
        self.assertEqual((len(self.sent), self.pauses), (1, []))

    def test_an_outage_is_waited_out_and_the_answer_goes_once(self):
        self.assertEqual(self.once_back(*[self.down] * 80), 9001)
        self.assertEqual(len(self.sent), 1)
        self.assertGreater(self.now, 30 * 60)
        self.assertTrue(any("the answer went out" in x for x in self.lines), self.lines[-3:])
        self.assertEqual(self.began, [0.0], "the holds are made once, when the wait begins")

    def test_one_that_may_have_gone_is_never_sent_again(self):
        for e in (TimeoutError("timed out"), self.http(502), self.http(400)):
            self.assertIsNone(self.once_back(e))
            self.assertIsNone(self.once_back(self.down, self.down, e), "nor after an outage")
        self.assertEqual(self.sent, [])

    def test_flood_control_waits(self):
        self.assertEqual(self.once_back(self.http(429), self.http(429)), 9001)
        self.assertEqual(self.pauses, [15, 30])

    def test_it_ends(self):
        self.assertIsNone(self.once_back(*[self.down] * 5000))
        self.assertLess(self.now, route.OUT_WAIT_S + 61)

    def test_only_the_routes_end_waits(self):
        """`post` on the reader's loop, or a step's words, never stands and waits: a second copy would follow it."""
        ctx = Ctx(self.r, Door(), self.bot)
        e = record(self.r, 283, "@opus")
        saved, asked = route.once_back, []
        route.once_back = lambda ctx, data, way, body, wait: asked.append(body) or way(GROUP, 283, body)
        try:
            self.outcomes = [self.down, self.down]
            self.assertEqual(route.post(ctx, e["data"], "צעד"), [])
            self.assertEqual(asked, [])
            self.outcomes = [self.down, self.down]
            self.assertEqual(route.say(ctx, e["data"], "התשובה המלאה.", "answered", wait=lambda: None), 9001)
            self.assertEqual(len(asked), 1)
        finally:
            route.once_back = saved

    def test_a_restart_during_the_wait_sends_only_the_rest(self):
        """The second reader: the first of two pieces went out, the second waited, the relay restarted — and the first
        went out again, for the ledger was written only once both were out."""
        ctx, e = Ctx(self.r, Door(), self.bot), record(self.r, 283, "@opus")
        text = "\n\n".join("פסקה %d. %s" % (i, "מילים " * 200) for i in range(5))
        first, rest = route.pieces(text)[0], route.pieces(text)[1:]
        self.assertTrue(rest)

        class Restart(Exception):
            pass

        def stop():
            raise Restart()
        self.outcomes = [None, self.down, self.down]
        with self.assertRaises(Restart):
            route.say(ctx, e["data"], text, "answered", wait=stop)
        self.assertEqual([t for _, t in route.said_of(ctx, e["data"])], [first])
        route.say(ctx, e["data"], text, "answered", wait=lambda: None)
        self.assertEqual(len(self.sent), 1 + len(rest), "each piece once")

    def test_the_wait_leaves_the_sessions_line_and_holds_the_request(self):
        ctx, e = Ctx(self.r, Door(), self.bot), record(self.r, 283, "@opus")
        a, b = route.line_up("s-wait", 283), route.line_up("s-wait", 284)
        try:
            route.hold(ctx, e["data"], "anthropic/x", time.time() + 60)
            route.aside(ctx, e["data"], "anthropic/x", "s-wait")
            self.assertTrue(route.its_turn("s-wait", b), "the reply behind it goes in now")
        finally:
            route.leave("s-wait", a)
            route.leave("s-wait", b)
        rec = desk.load(self.r, GROUP, 283)
        soonest = time.time() + route.OUT_WAIT_S
        self.assertFalse(desk.overdue(rec, soonest), "the sweep does not take it for as long as it may wait")
        self.assertGreater(json.loads(self.r.cmd("HGET", route.lanes.REST, "%s:283" % GROUP))["until"], soonest - 60)

    def test_a_request_closed_meanwhile_is_not_answered_again(self):
        record(self.r, 283, "@opus")

        def closed(s):
            self.now += s
            desk.store(self.r, desk.drop(desk.load(self.r, GROUP, 283), "answered by another", by="desk"))
        self.outcomes = [self.down] * 3
        ctx, data = Ctx(self.r, Door(), self.bot), {"chat_id": GROUP, "message_id": 283}
        self.assertIsNone(self.bot.reply(GROUP, 283, "התשובה"))
        self.assertIsNone(route.once_back(ctx, data, self.bot.reply, "התשובה", lambda: None,
                                          clock=lambda: self.now, pause=closed))
        self.assertEqual(self.sent, [])


class Starting(unittest.TestCase):
    """Azaria's app starts again at an update of it: a message that meets it waits, and is answered (msg 8554, DGO-4396)."""

    HARNESS = 'the agent door: HTTP 502 {"error":"the harness is not answering (TypeError)","code":"harness/unreachable"}'

    def door(self, away, words=None):
        class Restarting(Door):
            left = away

            def __call__(self, method, path, body=None):
                if self.left and method == "GET":
                    self.left -= 1
                    raise ConnectionError(words or Starting.HARNESS)
                return super().__call__(method, path, body)
        return Restarting()

    def test_a_message_that_meets_a_restart_waits_for_it_and_is_sent_once(self):
        for words in (self.HARNESS, "<urlopen error [Errno 111] Connection refused>",
                      "<urlopen error [Errno -2] Name does not resolve>", "Remote end closed connection without response"):
            fresh()
            door, waits = self.door(4, words), []
            sid, _ = route.start(door, "ds", {"provider": "deepseek-official", "model": "deepseek-flash"},
                                 {"message_id": 8554, "text": "@ds מה קורה"}, "מה קורה", pause=waits.append)
            self.assertEqual(waits, [route.UP_STEP_S] * 4)
            self.assertEqual(door.sent, {sid: "מה קורה"})

    def test_a_claude_message_waits_for_the_door_too(self):
        fresh()
        door, waits = self.door(3, "<urlopen error [Errno 111] Connection refused>"), []
        route.start(door, "opus", {"provider": route.CLAUDE, "model": "claude-opus-5-5"},
                    {"message_id": 1, "text": "@opus היי"}, "היי", pause=waits.append)
        self.assertEqual((waits, len(door.sent)), ([route.UP_STEP_S] * 3, 1))

    AWAY = ('the agent door: HTTP 502 {"error":"the Claude app (claude-code) did not answer (%s); nothing was sent",'
            '"code":"no-app"}')

    def app(self, away, words):
        """Azaria's door is up; the Claude app behind it takes no post for `away` tries."""
        class Away(Door):
            left, tries = away, 0

            def __call__(self, method, path, body=None):
                if method == "POST":
                    self.tries += 1
                    if self.left:
                        self.left -= 1
                        raise ConnectionError(words)
                return super().__call__(method, path, body)
        return Away()

    def test_a_claude_message_waits_for_the_claude_app_and_is_sent_once(self):
        """Msg 9099 (2026-12-28): the Claude app's container was being made anew, and the message ended at the first try."""
        for why in ("ENOTFOUND", "ECONNREFUSED"):
            fresh()
            door, waits = self.app(4, self.AWAY % why), []
            sid, _ = route.start(door, "opus", {"provider": route.CLAUDE, "model": "claude-opus-5-6"},
                                 {"message_id": 9099, "text": "@opus היי"}, "היי", pause=waits.append)
            self.assertEqual((waits, door.sent), ([route.UP_STEP_S] * 4, {sid: "היי"}), why)

    def test_the_turns_before_a_continued_message_are_read_once_the_claude_app_is_back(self):
        ends, left, waits = [{"type": "turn.end", "seq": 7}], [3], []

        def door(method, path, body=None):
            if left[0]:
                left[0] -= 1
                raise ConnectionError(self.AWAY % "ENOTFOUND")
            return {"events": ends}
        want = route.turns_ended(lambda *a: {"events": ends}, "local_x")
        self.assertIsNotNone(want)
        self.assertEqual((route.turns_ended(door, "local_x", waits.append), waits), (want, [route.UP_STEP_S] * 3))

    def test_slow_tries_count_in_its_patience(self):
        now, tries = [0.0], []

        def slow():
            tries.append(1)
            now[0] += 60
            raise ConnectionError(self.AWAY % "ENOTFOUND")
        with unittest.mock.patch.object(route.time, "monotonic", lambda: now[0]), self.assertRaises(ConnectionError):
            route.up(slow, lambda s: None, route.APP_AWAY)
        self.assertEqual(len(tries), route.UP_S / 60)

    def test_a_post_that_may_have_gone_in_is_never_made_again(self):
        for words in ('the agent door: HTTP 504 {"error":"the Claude app (claude-code) did not answer in 240 s; the message may '
                      'or may not have been delivered","code":"timeout"}', "Remote end closed connection without response",
                      "<urlopen error [Errno 104] Connection reset by peer>"):
            waits, door = [], self.app(1, words)
            with self.assertRaises(ConnectionError):
                route.up(lambda: door("POST", "/v1/sessions/x/messages", {"text": "היי"}), waits.append, route.APP_AWAY)
            self.assertEqual((waits, door.tries), ([], 1), words)

    def test_a_harness_whose_parts_are_still_loading_is_waited_for(self):
        """Msg 9583 (2026-12-30): the harness answered, its catalog not yet, and the message ended 3 s later."""
        words = ('the agent door: HTTP 502 {"error":"typert gateway: session/modelCatalog: active Service '
                 '\\"sessionController\\" is unavailable","code":"gateway/service-unavailable"}')
        waits, door = [], self.door(3, words)
        route.up(lambda: door("GET", "/v1/models"), waits.append)
        self.assertEqual(waits, [route.UP_STEP_S] * 3)

    def test_a_message_that_waits_holds_no_other(self):
        held = []
        route.awake(self.door(1), {"provider": "deepseek-official"}, lambda s: held.append(route._SELECT.locked()))
        self.assertEqual(held, [False])

    def test_its_patience_ends_and_the_doors_own_words_come_up(self):
        waits = []
        with self.assertRaises(ConnectionError) as e:
            route.up(lambda: self.door(10 ** 6)("GET", "/v1/models"), waits.append)
        self.assertIn("harness/unreachable", str(e.exception))
        self.assertEqual(sum(waits), route.UP_S)

    def test_a_door_that_is_up_and_refuses_is_not_waited_for(self):
        for words in ("the agent door: HTTP 502 nothing was sent", "the agent door: HTTP 401 unauthorized"):
            waits = []
            with self.assertRaises(ConnectionError):
                route.up(lambda: self.door(9, words)("GET", "/v1/models"), waits.append)
            self.assertEqual(waits, [], words)

    def test_a_token_the_door_does_not_know_yet_is_waited_for_and_the_message_is_sent_once(self):
        """Msgs 9227-9244 (2026-12-28): the relay held another container's token, and each ended at its first 401."""
        words = 'the agent door: HTTP 401 {"error":"missing or wrong Bearer token","code":"auth"}'
        for pick in ({"provider": "deepseek-official", "model": "deepseek-flash"},
                     {"provider": route.CLAUDE, "model": "claude-opus-5-6"}):
            fresh()
            door, waits = self.door(5, words), []
            sid, _ = route.start(door, "x", pick, {"message_id": 9244, "text": "@x קדימה"}, "קדימה", pause=waits.append)
            self.assertEqual((waits, door.sent), ([route.UP_STEP_S] * 5, {sid: "קדימה"}))

    def test_a_vault_with_no_token_this_minute_is_waited_for_and_one_that_forbids_is_not(self):
        said = "the vault did not give azaria's token (HTTP %s; asked again within a minute)"
        for words, steps in ((said % "404 no running container of azaria", 2), ("the vault has no token for azaria", 2),
                             (said % "403 this app is not a declared reader", 0)):
            waits, door = [], self.door(2, words)
            try:
                route.up(lambda: door("GET", "/v1/models"), waits.append)
            except ConnectionError:
                pass
            self.assertEqual(len(waits), steps, words)


class PictureClaim(unittest.TestCase):
    """DGO-3215, the owner's msg 4092 «משהו פה משובש»: 4090 opened «הנה התמונה» and no picture came with it. The claim is
    corrected where it is made, and nothing else in the answer changes."""

    def test_a_claim_with_no_file_is_corrected(self):
        got = route.no_picture("הנה התמונה, ואז התשובה עצמה: 77 קונטיינרים", False)
        self.assertTrue(got.startswith("הנה התמונה"))
        self.assertIn("לא נשלחה עם תמונה", got)

    def test_a_picture_that_went_out_says_nothing_more(self):
        self.assertEqual(route.no_picture("הנה התמונה https://x/y.png", True), "הנה התמונה https://x/y.png")

    def test_an_answer_about_nothing_else_is_untouched(self):
        self.assertEqual(route.no_picture("סתם טקסט בלי הבטחה", False), "סתם טקסט בלי הבטחה")


class Failed(unittest.TestCase):
    """DGO-3316, the owner's msg 4665: 4661 and 4663 never reached their model (the door, HTTP 409) and read 💯, the mark
    of a request finished. A reply that says it failed ends the request failed, under 💔 — never 💯."""

    def setUp(self):
        self.r = Redis()
        fresh()

    def test_a_failure_said_ends_failed_under_a_broken_heart(self):
        bot = Bot()
        e = record(self.r, 4661, "@opus ועכשו ?")
        sent = route.say(Ctx(self.r, Door(), bot), e["data"], "לא הגיע לספק — תקלה בדלת הסוכנים.",
                         fail_why="«@opus» did not reach its provider (the agent door: HTTP 409)")
        self.assertTrue(sent)
        self.assertEqual(bot.marks, [(4661, "💔")])
        rec = desk.load(self.r, GROUP, 4661)
        self.assertEqual(rec["state"], "failed")
        self.assertTrue(rec["history"][-1]["note"].endswith("(msg %s)" % sent), rec["history"][-1])

    def test_an_answer_still_ends_under_a_hundred(self):
        bot = Bot()
        e = record(self.r, 4670, "@opus מה המצב")
        route.say(Ctx(self.r, Door(), bot), e["data"], "הכל תקין.", "answered by the model he chose")
        self.assertEqual(bot.marks, [(4670, "💯")])
        self.assertEqual(desk.load(self.r, GROUP, 4670)["state"], "dropped")


class WhatItRunsOnTests(unittest.TestCase):
    def test_a_claude_route_is_told_it_runs_on_the_apps_subscription_and_no_other_is(self):
        """The owner, msg 8439: a model's name alone read as an API provider he has no credit with (DGO-4355)."""
        for provider, told in (("claude", True), ("deepseek-official", False)):
            text = route.brief("x", {"provider": provider, "model": "m"}, "TG: ED msg 1 איזה מודל אתה ?", "G", "ED", 1)
            self.assertEqual("not on API credit" in text, told, provider)


if __name__ == "__main__":
    unittest.main()


class ModelProvider(unittest.TestCase):
    """DGO-3908 (2026-12-21): «היי <מודל> <ספק>» goes to the provider said; `azaria.providers` keeps a model's default
    provider; with nothing kept a Claude family stays on Claude Desktop, as before."""
    DOC = dict(WITH_CLAUDE, routableProviders=WITH_CLAUDE["routableProviders"] + ["claude-platform"],
               groups=WITH_CLAUDE["groups"] + [{"id": "claude-platform", "name": "Claude Platform",
                                                "models": [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}]}])

    def setUp(self):
        route._KEPT.update(at=time.time() + 3600, map={})
        self.addCleanup(route._KEPT.update, at=0.0, map={})
        patch = unittest.mock.patch.dict(route._CACHE, doc=self.DOC)
        patch.start()
        self.addCleanup(patch.stop)

    def test_nothing_kept_is_claude_desktop(self):
        self.assertEqual(route.resolve("opus", self.DOC), {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual(route.door_of("opus"), "claude")

    def test_kept_provider_takes_the_bare_name(self):
        route._KEPT["map"] = {"opus": "claude-platform"}
        self.assertEqual(route.resolve("opus", self.DOC), {"provider": "claude-platform", "model": "claude-opus-5-5"})
        self.assertEqual(route.door_of("opus"), "ds")
        route._KEPT["map"] = {"opus": "claude-desktop"}
        self.assertEqual(route.resolve("opus", self.DOC)["provider"], "claude")
        self.assertEqual(route.door_of("opus"), "claude")

    def test_provider_said_after_the_name(self):
        self.assertEqual(route.with_provider("opus", "claude-platform תבדוק", self.DOC),
                         ("claude-platform/opus", "תבדוק"))
        self.assertEqual(route.with_provider("opus", "קלוד דסקטופ תבדוק", self.DOC), ("claude/opus", "תבדוק"))
        self.assertEqual(route.with_provider("opus", "תבדוק את השרת", self.DOC), ("opus", "תבדוק את השרת"))
        self.assertEqual(route.resolve("claude/opus", self.DOC), {"provider": "claude", "model": "claude-opus-5-5"})
        self.assertEqual(route.door_of("claude-platform/opus"), "ds")

    def test_split_pick_either_order(self):
        self.assertEqual(route.split_pick("אופוס claude-platform", self.DOC), ("opus", "claude-platform"))
        self.assertEqual(route.split_pick("claude-platform opus", self.DOC), ("opus", "claude-platform"))
        self.assertEqual(route.split_pick("opus", self.DOC), ("opus", ""))
        for said in ("אופוס דסקטופ", "אופוס קלוד דסקטופ", "opus desktop"):   # msg 6963 (DGO-3949)
            self.assertEqual(route.split_pick(said, self.DOC), ("opus", "claude"))
        for said in ("קלוד דסקטופ", "דסקטופ"):               # the app alone, no model: nothing is chosen for him
            self.assertEqual(route.split_pick(said, self.DOC)[1], "")
        self.assertEqual(route.provider_id("desktop", self.DOC), "claude")
        self.assertEqual(route.provider_id("moshe", self.DOC), "")

    def test_a_word_of_his_sentence_is_no_provider(self):           # the second reader of DGO-3908
        self.assertEqual(route.with_provider("opus", "platform לא עובד", self.DOC), ("opus", "platform לא עובד"))
        # msg 6690, the owner's own form, «היי אופוס דסקטופ»: the short word chooses the app too, and stays in his words
        self.assertEqual(route.with_provider("opus", "דסקטופ קרס", self.DOC), ("claude/opus", "דסקטופ קרס"))

    def test_a_hebrew_name_finds_its_kept_provider(self):
        route._KEPT["map"] = {"opus": "claude-platform"}
        self.assertEqual(route.resolve("אופוס", self.DOC)["provider"], "claude-platform")

    def test_a_typo_kept_changes_no_door(self):
        route._KEPT["map"] = {"opus": "claude-platfrom"}
        with unittest.mock.patch.dict(route._CACHE, doc=self.DOC):
            self.assertEqual(route.resolve("opus", self.DOC)["provider"], "claude")
            self.assertEqual(route.door_of("opus"), "claude")

    def test_his_hebrew_provider_names(self):                       # 2026-12-21: «קלוד-פלטפורם», «קלוד-דסקטופ»
        for said, pid in (("קלוד-פלטפורם", "claude-platform"), ("קלוד פלטפורם", "claude-platform"),
                          ("קלוד-דסקטופ", "claude"), ("קלוד דסקטופ", "claude")):
            self.assertEqual(route.provider_id(said, self.DOC, exact=True), pid, said)
        self.assertEqual(route.provider_id("פלטפורם", self.DOC, exact=True), "")
        self.assertEqual(route.with_provider("opus", "קלוד פלטפורם תבדוק", self.DOC), ("claude-platform/opus", "תבדוק"))

    def test_claude_platform_is_anthropics_api(self):              # 2026-12-21: «קלוד-פלטפורם» = route «anthropic»
        doc = dict(WITH_CLAUDE, routableProviders=None, groups=WITH_CLAUDE["groups"] + [{"id": "anthropic", "name": "Anthropic · Claude",
                                                           "models": [{"id": "claude-opus-5-5"}]}])
        for said in ("קלוד-פלטפורם", "קלוד פלטפורם", "claude-platform"):
            self.assertEqual(route.provider_id(said, doc, exact=True), "anthropic", said)
        self.assertEqual(route.with_provider("opus", "קלוד-פלטפורם מה קורה", doc), ("anthropic/opus", "מה קורה"))
        self.assertEqual(route.resolve("anthropic/opus", doc), {"provider": "anthropic", "model": "claude-opus-5-5"})


class EffortWords(unittest.TestCase):
    """DGO-3924: «היי אופוס אנטרופיק מקס» runs on max; no level said → xhigh, or the nearest the model has."""

    DOC = {"groups": [{"id": "anthropic", "models": [{"id": "claude-opus-5-5", "reasoning": {"efforts": [
        {"id": e} for e in ("low", "medium", "high", "xhigh", "max")]}}]},
        {"id": "glm", "models": [{"id": "glm-5.4", "reasoning": {"efforts": [{"id": e} for e in ("low", "high", "max")]}},
                                 {"id": "plain"}]}]}

    def test_said(self):
        self.assertEqual(route.effort_said("היי אופוס אנטרופיק מקס תבדוק"), "max")
        self.assertEqual(route.effort_said("@anthropic/opus xhigh go"), "xhigh")
        self.assertEqual(route.effort_said("היי גלם בינוני"), "medium")
        self.assertEqual(route.effort_said("a b c d e f g מקס"), "")

    def test_for(self):
        have = route.efforts_of(self.DOC, "anthropic", "claude-opus-5-5")
        self.assertEqual(route.effort_for("max", have), "max")
        self.assertEqual(route.effort_for("", have), "xhigh")
        glm = route.efforts_of(self.DOC, "glm", "glm-5.4")
        self.assertEqual(route.effort_for("", glm), "high")
        self.assertEqual(route.effort_for("medium", glm), "high")
        self.assertEqual(route.effort_for("max", route.efforts_of(self.DOC, "glm", "plain")), "")


class HisWordsForModels(unittest.TestCase):
    """DGO-3916 (msg 6676, 6690): a provider is said and shown in Hebrew, «ספקים אופוס» says who has a model, and the list
    puts the newest first — by letters it hid Opus 5.5 behind «+8»."""

    OLD = ["claude-fable-5", "claude-fable-5-2", "claude-haiku-4-5", "claude-haiku-4-5-20251001", "claude-haiku-5-5",
           "claude-opus-4-5", "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8", "claude-opus-5", "claude-opus-5-5",
           "claude-sonnet-5-5"]
    DOC = {"default": {"provider": "anthropic", "model": "claude-opus-5-5"},
           "models": [{"id": "claude-opus-5-5"}, {"id": "claude-sonnet-5-5"}],
           "groups": [{"id": "deepseek-official", "name": "DeepSeek", "he": "דיפסיק", "models": [{"id": "deepseek-flash"}]},
                      {"id": "glm", "name": "GLM · Z.ai", "he": "גלם", "models": [{"id": "glm-5.4"}, {"id": "glm-5-turbo"}]},
                      {"id": "glm-coding", "name": "GLM · Z.ai · Coding Plan", "he": "קודינג", "models": [{"id": "glm-5.4"}]},
                      {"id": "anthropic", "name": "Anthropic · Claude", "he": "אנטרופיק", "models": [{"id": i} for i in OLD]},
                      {"id": "dgo-ollama-examplen", "name": "מודל מקומי · examplen", "models": [{"id": "qwen3.5:4b"}]},
                      {"id": "openrouter", "name": "OpenRouter", "he": "אופן ראוטר", "models": [{"id": i} for i in (
                          ["anthropic/claude-opus-5.5", "z-ai/glm-5.4", "deepseek/deepseek-v4.1-flash", "mistralai/mixtral-8x22b"] + ["other/model-%d" % n for n in range(1, 30)])]}]}

    def setUp(self):
        route._KEPT.update(at=time.time() + 3600, map={})
        self.addCleanup(route._KEPT.update, at=0.0, map={})
        for p in (unittest.mock.patch.dict(route._CACHE, doc=self.DOC),
                  unittest.mock.patch.object(route, "kept_effort", lambda: "")):
            p.start()
            self.addCleanup(p.stop)

    def test_a_provider_is_said_in_hebrew_after_the_model(self):
        for text, provider, rest in (
                ("היי אופוס אנטרופיק מה קורה", "anthropic", "מה קורה"),
                ("היי אופוס אופן ראוטר נפל, תבדוק למה", "openrouter", "אופן ראוטר נפל, תבדוק למה"),
                ("היי אופוס דסקטופ מה קורה", "claude", "דסקטופ מה קורה"),
                ("היי גלם קודינג מה קורה", "glm-coding", "קודינג מה קורה"),
                ("היי דיפסיק אופן-ראוטר מה קורה", "openrouter", "אופן-ראוטר מה קורה"),
                ("היי גלם מה קורה", "glm", "מה קורה")):
            name, words = route.parse(text)
            self.assertEqual((route.resolve(name, self.DOC).get("provider"), words), (provider, rest), text)
        for text in ("היי אופוס אנטרופיק מקס תחקור", "היי אופוס אופן ראוטר מקס תחקור", "היי אופוס דסקטופ מקס תחקור"):
            self.assertEqual(route.effort_said(text), "max", text)            # msg 6712

    def test_the_desktops_short_name_wins_over_the_kept_provider(self):
        route._KEPT["map"] = {"opus": "anthropic"}
        self.assertEqual(route.resolve(route.parse("היי אופוס מה קורה")[0], self.DOC)["provider"], "anthropic")
        self.assertEqual(route.resolve(route.parse("היי אופוס דסקטופ מה קורה")[0], self.DOC)["provider"], "claude")

    def test_every_name_a_list_shows_is_heard(self):
        for pid in ["claude"] + [p[0] for p in route.providers(self.DOC)]:
            said = route.provider_name(pid, self.DOC)
            if route.hebrew(said):
                self.assertEqual(route.short_provider(said, self.DOC), pid, said)

    def test_who_has_a_model(self):
        self.assertEqual([p["provider"] for p in route.providers_of("אופוס", self.DOC)], ["claude", "anthropic", "openrouter"])
        self.assertEqual([p["provider"] for p in route.providers_of("גלם", self.DOC)], ["glm", "glm-coding", "openrouter"])
        self.assertEqual([p["provider"] for p in route.providers_of("דיפסיק", self.DOC)], ["deepseek-official", "openrouter"])
        self.assertEqual(route.providers_list("אופוס", self.DOC).splitlines(), [
            "הספקים של אופוס:",
            "• דסקטופ · %s · %s ← ברירת המחדל" % (route.ltr("Claude Desktop"), route.ltr("claude-opus-5-5")),
            "• אנטרופיק · %s · %s" % (route.ltr("Anthropic · Claude"), route.ltr("claude-opus-5-5")),
            "• אופן ראוטר · %s · %s" % (route.ltr("OpenRouter"), route.ltr("anthropic/claude-opus-5.5")), "",
            "להודעה אחת: היי אופוס אנטרופיק … · לכל הקבוצה: הגדר אופוס אנטרופיק"])
        self.assertEqual(len(route.providers_list("sonnet", self.DOC).splitlines()), 5)
        self.assertEqual(route.providers_list("היי", self.DOC), route.names_line("היי", self.DOC), "a word that is no model")
        # the app lists no Haiku here, so its name alone goes nowhere: the one provider, and the words that reach it
        self.assertEqual([ln[:9] for ln in route.providers_list("הייקו", self.DOC).splitlines()], ["הספקים של", "• אנטרופי", "", "להודעה אח"])
        route._KEPT["map"] = {"opus": "anthropic"}                         # the default he set is the first
        self.assertEqual(route.providers_of("אופוס", self.DOC)[0]["provider"], "anthropic")

    def test_the_list_is_the_newest_first_and_whole(self):
        lines = route.models_list("anthropic/opus", self.DOC).splitlines()
        self.assertEqual(lines[0], "המודל של הקבוצה: אופוס · אנטרופיק · %s" % route.ltr("claude-opus-5-5"))
        row = lines[lines.index("• אנטרופיק · %s" % route.ltr("Anthropic · Claude")) + 1]
        ids = row.strip().strip(route.LRI + route.PDI).split(" · ")
        self.assertEqual(ids[:5], ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2", "claude-fable-5"])
        self.assertEqual(set(ids), set(self.OLD) - {"claude-haiku-4-5-20251001"}, "every model, a dated twin once")
        self.assertIn("• מודל מקומי · examplen · %s" % route.ltr("dgo-ollama-examplen"), lines)
        self.assertTrue(any(ln.endswith("ועוד 21") for ln in lines), "a gateway's first ones, and how many more")

    def test_an_english_dgo_reads_no_hebrew(self):
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["en"]):
            for text in (route.models_list("anthropic/opus", self.DOC), route.providers_list("opus", self.DOC)):
                # the greeting is Hebrew in every DGO (route.GREETING); no other word, and no mark in a name to copy
                self.assertFalse(route.hebrew(text.replace("מודל מקומי", "").replace("היי", "")), text)
                self.assertIn("set opus anthropic", text)
            self.assertEqual(route.resolve(route.parse("היי אופוס אנטרופיק מה קורה")[0], self.DOC)["provider"], "anthropic")

    def test_every_phrase_a_list_prints_works(self):                    # the second reader: «היי דיפסיק אופן ראוטר»
        for name in ("אופוס", "סונט", "גלם", "דיפסיק"):
            line = route.providers_list(name, self.DOC).splitlines()[-1]
            hi, bare = re.match(r"להודעה אחת: (היי .+?) … · לכל הקבוצה: (הגדר .+)$", line).groups()
            second = route.providers_of(name, self.DOC)[1]
            self.assertEqual(route.resolve(route.parse(hi + " מה קורה")[0], self.DOC), second, hi)
            self.assertTrue(commands.bare_model(bare.split(None, 1)[1]), bare)
            model, pid = route.split_pick(bare.split(None, 1)[1], self.DOC)
            self.assertEqual(route.resolve("%s/%s" % (pid, model), self.DOC), second, bare)

    def test_the_examples_are_of_what_is_connected(self):
        only = dict(self.DOC, models=[{"id": "claude-opus-5-5"}], groups=[g for g in self.DOC["groups"] if g["id"] == "glm"])
        with unittest.mock.patch.dict(route._CACHE, doc=only):
            text = route.models_list("opus", only)
        self.assertNotIn("אנטרופיק", text)
        self.assertIn("הגדר מודל אופוס", text)

    def test_the_best_rated_first_and_said(self):                       # DGO-3889, msg 6530
        doc = dict(self.DOC, groups=[dict(g, models=[dict(m, score=62) if m["id"] == "claude-fable-5-2" else m for m in g["models"]])
                                     for g in self.DOC["groups"]])
        text = route.models_list("opus", doc)
        self.assertIn(route.LRI + "claude-fable-5-2 (62) · claude-opus-5-5 · ", text)
        self.assertIn("הציון המשוקלל של Artificial Analysis", text)
        self.assertNotIn("Artificial Analysis", route.models_list("opus", self.DOC), "nothing rated: nothing said of it")

    def test_the_models_by_their_hebrew_names(self):                   # msg 6690: «לא טוב באנגלית חייב לעבוד בעברית»
        he = {"claude-opus-5-5": "קלוד אופוס 5.5", "claude-fable-5-2": "קלוד פייבל 5.2"}
        doc = dict(self.DOC, groups=[dict(g, models=[dict(m, **({"he": he[m["id"]]} if m["id"] in he else {}), **({"score": 62} if m["id"] == "claude-fable-5-2" else {}))
                                                     for m in g["models"]]) if g["id"] == "anthropic" else g for g in self.DOC["groups"]])
        rows = lambda text, pid="anthropic": text.split("• %s · " % route.provider_name(pid, doc))[1].split("\n•")[0].split("\n\n")[0].splitlines()[1:]
        text = route.models_list("opus", doc)
        got = rows(text)
        self.assertEqual(got[:3], ["   קלוד פייבל 5.2 (62)", "   קלוד אופוס 5.5", "   " + route.ltr("claude-sonnet-5-5")], "a line each, the best rated first; one with no Hebrew name by its id")
        more = len(set(self.OLD) - {"claude-haiku-4-5-20251001"}) - route.NAMED_MOST
        self.assertIn("   ועוד %d: מודלים אנטרופיק" % more, got)
        with unittest.mock.patch.dict(route._CACHE, doc=doc):
            for said, pid in (("מודלים אנטרופיק", "anthropic"), ("מודלים של גלם?", "glm"), ("models glm-coding", "glm-coding"), ("מודלים דסקטופ", "claude")):
                verb, name = commands.parse({"text": said, "out": True})
                self.assertEqual((verb, route.provider_called(name, doc)), ("models_of", pid), said)
            for said in ("מודלים חדשים יצאו היום", "מודלים של הלקוח", "models of thinking", "מודלים אנטרופיק נפלו"):
                self.assertNotEqual((commands.parse({"text": said, "out": True}) or ("",))[0], "models_of", said)
        google = dict(doc, groups=doc["groups"] + [{"id": "google-gemini", "name": "Google Gemini", "models": [{"id": "gemini-3.8-flash"}]}])
        with unittest.mock.patch.dict(route._CACHE, doc=google):
            for said in ("מודלים גמיני", "מודלים ג׳מיני", "מודלים ג’מיני", "מודלים ג'מיני", "models gemini", "models google"):
                verb, name = commands.parse({"text": said, "out": True}) or ("", "")
                self.assertEqual((verb, route.provider_called(name, google)), ("models_of", "google-gemini"), said)
            self.assertEqual(commands.refused({"text": "מודלים אנטרופיק", "sender_id": "555000111"}), "models_of", "one who may not command is told so")
        whole = route.models_list("opus", doc, "anthropic")
        self.assertEqual(whole.count("• "), 1, "one provider alone")
        self.assertIn("   קלוד אופוס 5.5 · " + route.ltr("claude-opus-5-5"), whole, "…with the id «/model» takes")
        self.assertEqual(len([r for r in rows(whole) if "claude-" in r]), more + route.NAMED_MOST, "…and every model of it")
        many = dict(doc, groups=[dict(g, models=[{"id": "m-%d" % i, "he": "דגם %d" % i} for i in range(330)]) if g["id"] == "anthropic" else g for g in doc["groups"]])
        text = route.models_list("opus", many, "anthropic")
        self.assertRegex(text, r"\n   ועוד \d+\n", "a list over the limit says how many more")
        self.assertNotIn("מודלים אנטרופיק", text, "…and never to ask for what he just asked for")
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["en"]):
            self.assertFalse(route.hebrew(route.models_list("opus", doc).replace("מודל מקומי", "").replace("היי", "")), "an English DGO reads none of them")

    def test_a_size_is_no_version(self):
        self.assertEqual(route.in_order(["m/mixtral-8x22b", "m/large-5.5"]), ["m/large-5.5", "m/mixtral-8x22b"])

    def test_a_long_catalog_still_fits_one_message(self):
        doc = dict(self.DOC, groups=self.DOC["groups"] + [{"id": "p%d" % n, "name": "Provider %d" % n, "models": [
            {"id": "a-rather-long-model-name-%d-%d" % (n, i)} for i in range(40)]} for n in range(6)])
        text = route.models_list("opus", doc)
        self.assertLessEqual(len(text), 4000)                           # Bot.reply cuts there, and the end is how to choose
        self.assertIn("ספקים", text.splitlines()[-1])

    def test_a_provider_said_first_is_the_provider(self):               # the second reader: it set GLM itself
        for said, want in (("openrouter glm", "openrouter"), ("glm openrouter", "openrouter"), ("אופן ראוטר גלם", "openrouter"),
                           ("קודינג גלם", "glm-coding"), ("אופן ראוטר דיפסיק", "openrouter")):
            with unittest.mock.patch.dict(route._CACHE, doc=self.DOC):
                self.assertEqual(route.split_pick(said, self.DOC)[1], want, said)

    def test_a_word_of_two_sounds_is_no_provider(self):                 # «פנה», «אופן» are p-n, as «openai» is
        doc = dict(self.DOC, groups=self.DOC["groups"] + [{"id": "openai", "name": "OpenAI", "he": "ג'יפיטי", "models": [{"id": "gpt-5.6"}]}])
        doc["groups"] = [dict(g, models=g["models"] + [{"id": "openai/gpt-5.6"}]) if g["id"] == "openrouter" else g for g in doc["groups"]]
        with unittest.mock.patch.dict(route._CACHE, doc=doc):
            for t, pid, rest in (("היי ג'יפיטי פנה ללקוח ותבקש חשבונית", "openai", "פנה ללקוח ותבקש חשבונית"),
                                 ("היי ג'יפיטי אופן ראוטר מה קורה", "openrouter", "אופן ראוטר מה קורה")):
                name, words = route.parse(t)
                self.assertEqual((route.resolve(name, doc)["provider"], words), (pid, rest), t)
            self.assertEqual([p["model"] for p in route.providers_of("ג'יפיטי", doc)], ["gpt-5.6", "openai/gpt-5.6"])
            self.assertEqual((route.said_model("gpt", doc), route.said_model("openai", doc)), (True, False))

    def test_a_line_copied_with_its_direction_marks_works(self):
        name, rest = route.parse("היי אופוס %s מה קורה" % route.ltr("anthropic"))
        self.assertEqual((route.resolve(name, self.DOC)["provider"], rest), ("anthropic", "מה קורה"))

    def test_only_a_models_own_name_is_said(self):                      # «ספקים google», «ספקים Amazon» are suppliers
        for name, want in (("glm", True), ("deepseek", True), ("אופוס", True), ("opus", True), ("google", False), ("anthropic", False),
                           ("openrouter", False), ("glm-5.4", False), ("mistralai", False), ("פז", False)):
            with unittest.mock.patch.dict(route._CACHE, doc=self.DOC):
                self.assertEqual(route.said_model(name, self.DOC), want, name)

    def test_an_azaria_that_sends_no_hebrew_names(self):                # not yet rebuilt: the names he had still work
        old = dict(self.DOC, groups=[{k: v for k, v in g.items() if k != "he"} for g in self.DOC["groups"]])
        with unittest.mock.patch.dict(route._CACHE, doc=old):
            for t, pid in (("היי אופוס anthropic מה קורה", "anthropic"), ("היי אופוס אנטרופיק מה קורה", "anthropic"),
                           ("היי אופוס דסקטופ מה קורה", "claude")):
                self.assertEqual(route.resolve(route.parse(t)[0], old)["provider"], pid, t)
            self.assertEqual(route.split_pick("גלם קודינג", old)[1], "", "never GLM itself in the plan's place")
            route.models_list("opus", old), route.providers_list("אופוס", old)
