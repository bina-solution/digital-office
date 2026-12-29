#!/usr/bin/env python3
"""test_one_path — every provider is answered the same way, through Azaria's app only (DGO-3143).

The owner, msg 3844 (2026-12-09): «ובכללי שלא משנה איזה ספק זה יהיה התנהגות אחידה בלי כפילויות של קוד וצורות שונות.. אם
אתה מארגן את זה נכון שעזריה בקבוצה מדבר רק עם עזריה ולא עם הספק אז זה מאוד פשוט כיישום עזריה כבר נותן (או צריך לתת)
שכבה אחידה לכל הספקים שלו ושזה לא ישנה באיזה ספק ישתמשו».

A local server plays Azaria's app (azaria adapter: its catalog, its opening, its sessions and their live events), and
the relay's own code runs against it as it runs in the office — its door client (relay_group.door_json/door_events),
its line (quick.Quick), the route (route.run: ask, Words, conclude, say). The same message goes once to DeepSeek
(«@ds», the harness: its events as the harness gives them) and once to Claude («@sonnet», the Claude app: its events
as that app gives them, each block its own number). For both:
- every call the relay made went to that one door — the relay's line has no other host than it and Telegram;
- the first words are asked of the door, and the door decides: it opens DeepSeek's, and has none for the Claude app,
  whose session's own words are its first;
- what reaches the group is the answer and only new messages — the step that called a tool never, nothing rewritten
  (the bot here fails a test that asks it to edit or delete) — every one of them through the one sender, route.post.
"""
import http.server
import itertools
import json
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import quick          # noqa: E402
import relay_group    # noqa: E402
import route          # noqa: E402
from test_desk import GROUP                                          # noqa: E402
from test_route import Bot, Ctx, Redis, fresh, record, take         # noqa: E402

TOKEN = "door-token"
DS_PICK = ("deepseek-official", "deepseek-flash")
SONNET = "claude-sonnet-5-5"
CATALOG = {"default": {"provider": DS_PICK[0], "model": DS_PICK[1]}, "routableProviders": [DS_PICK[0]],
           "groups": [{"id": DS_PICK[0], "name": "DeepSeek", "models": [{"id": DS_PICK[1]}]}],
           "models": [{"id": SONNET, "section": "main"}]}
OPENING = "בודק את זה עכשיו."
NARRATION = "אני פותח את היומן של הגיבוי כדי לראות מה קרה בלילה."
ANSWER = "הגיבוי של הלילה הסתיים בהצלחה: 41 קבצים, בלי שגיאות."


def harness_turn(seq):
    """A turn as the harness's door gives it: a step's text and its tool call under one number."""
    n = itertools.count(seq)
    a = next(n)
    return [{"type": "turn.start", "seq": next(n)}, {"type": "user", "seq": next(n), "text": "…"},
            {"type": "attempt.start", "seq": next(n)}, {"type": "assistant", "seq": a, "text": NARRATION},
            {"type": "tool.call", "seq": a, "name": "bash"}, {"type": "tool.result", "seq": next(n)},
            {"type": "attempt.start", "seq": next(n)}, {"type": "assistant", "seq": next(n), "text": ANSWER},
            {"type": "turn.end", "seq": next(n), "reason": {"kind": "completed"}}]


def claude_turn(seq):
    """A turn as the Claude app's door gives it (bina-claude adapter parse): every block its own number, the step's end
    before the tool call that makes its text narration. Told to open first (route.OPEN_FIRST: the door opens nothing
    for it), its first line is its opening, written before its first tool."""
    n = itertools.count(seq)
    return [{"type": t, "seq": next(n), **d} for t, d in (
        ("turn.start", {}), ("user", {"text": "…"}), ("step.start", {}), ("assistant", {"text": OPENING}),
        ("step.end", {}), ("step.start", {}), ("tool.call", {"name": "Bash"}), ("step.end", {}), ("tool.result", {}),
        ("step.start", {}), ("assistant", {"text": NARRATION}),
        ("step.end", {}), ("step.start", {}), ("tool.call", {"name": "Bash"}), ("step.end", {}), ("tool.result", {}),
        ("step.start", {}), ("assistant", {"text": ANSWER}), ("step.end", {}),
        ("turn.end", {"reason": {"kind": "completed"}}))]


class AzariaApp(http.server.ThreadingHTTPServer):
    """Azaria's app as the relay sees it (azaria adapter server.mjs, engine.mjs, opening.mjs) — every call kept."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls, self.sessions, self.ids = [], {}, itertools.count(1)
        self.cv = threading.Condition()
        self.refuse = []                              # (status, answer): a Claude message's next refusals, in order
        # a Claude start's next promises, in order: each is `pending-N`, takes its message, and reads as this row (its
        # line gave the start up: bina-claude's GET /v1/sessions/pending-…) — DGO-3711
        self.promises = []

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.server_address[1]


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def send(self, status, doc):
        body = json.dumps(doc, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def stream(self, frames):
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("connection", "close")
        self.end_headers()
        for kind, data in frames:
            self.wfile.write(("event: %s\ndata: %s\n\n" % (kind, json.dumps(data, ensure_ascii=False))).encode())
            self.wfile.flush()
        self.close_connection = True

    def body(self):
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_GET(self):
        self.answer("GET", {})

    def do_POST(self):
        self.answer("POST", self.body())

    def answer(self, method, b):
        app, path = self.server, self.path
        app.calls.append((method, path.split("?")[0], b))
        if self.headers.get("authorization") != "Bearer " + TOKEN:
            return self.send(401, {"error": "missing or wrong Bearer token", "code": "auth"})
        if path == "/v1/models":
            return self.send(200, CATALOG)
        if path == "/v1/presets":
            return self.send(200, {"presets": []})
        if path.startswith("/v1/health"):
            return self.send(200, {"ok": True, "login": {"logged_in": True}})
        if path == "/v1/opening" and method == "GET":
            return self.send(200, {"providers": [DS_PICK[0]], "balances": [DS_PICK[0]]})
        if path == "/v1/opening":                    # the app decides which provider opens: DeepSeek's, not the app's
            if b.get("provider") != DS_PICK[0]:
                return self.send(404, {"error": "%s has no opening here" % b.get("provider"), "code": "no-opening"})
            return self.stream([("delta", {"text": OPENING[:6]}), ("delta", {"text": OPENING[6:]}), ("end", {})])
        if path.split("?")[0] == "/v1/sessions" and method == "GET":   # the door's list (route.brief_session, DGO-3982)
            with app.cv:
                return self.send(200, {"sessions": [dict({"id": sid}, **({"created_at": s["created_at"]} if s.get("created_at") else {}))
                                                    for sid, s in app.sessions.items()]})
        if path == "/v1/sessions" and method == "POST":
            claude = b.get("engine") == "claude"
            row = app.promises.pop(0) if claude and app.promises else None
            sid = ("pending-%d" if row is not None else "local_%d" if claude else "session-%d") % next(app.ids)
            with app.cv:
                app.sessions[sid] = {"claude": claude, "events": [], "model": b.get("model"), "row": row}
            return self.send(202 if row is not None else 201, {"id": sid})
        parts = path.split("?")[0].split("/")           # /v1/sessions/<id>[/<sub>]
        sid, sub = parts[3] if len(parts) > 3 else "", parts[4] if len(parts) > 4 else ""
        s = app.sessions.get(sid)
        if s is None:
            return self.send(404, {"error": "no session %s" % sid})
        if sub == "messages" and method == "POST" and s.get("row") is not None:
            return self.send(202, {"accepted": True, "queued": True, "queue": 1, "id": sid})   # the line takes it
        if sub == "messages" and method == "POST":
            if s["claude"] and app.refuse:
                return self.send(*app.refuse.pop(0))
            with app.cv:                              # the turn, as the provider's door gives it, ends at once
                s["events"] += (claude_turn if s["claude"] else harness_turn)(len(s["events"]) + 1)
                app.cv.notify_all()
            return self.send(202, {"accepted": True, "id": sid})
        if sub == "messages":
            return self.send(200, {"id": sid, "events": s["events"]})
        if sub == "model":
            s["model"] = b.get("model")
            return self.send(200, {"id": sid})
        if sub == "events":
            return self.stream([("snapshot", {"events": list(s["events"])})])
        if not sub and s.get("row") is not None:
            return self.send(200, dict({"id": sid, "running": False, "blank": True, "starting": False}, **s["row"]))
        if not sub:
            return self.send(200, {"id": sid, "running": False})
        return self.send(404, {"error": "no route %s" % path})


class OnePath(unittest.TestCase):
    def setUp(self):
        self.app = AzariaApp()
        threading.Thread(target=self.app.serve_forever, daemon=True).start()
        self.addCleanup(self.app.shutdown)
        for k, v in (("AGENT_URL", self.app.url), ("DGO_AGENT_TOKEN", TOKEN), ("RELAY_AGENT_SERVICE", ""),
                     ("TELEGRAM_BOT_API", "http://bot-api.invalid")):    # the opening goes the bot's own way here
            self.addCleanup(os.environ.__setitem__ if k in os.environ else os.environ.pop, k,
                            *((os.environ[k],) if k in os.environ else ()))
            os.environ[k] = v
        fresh()
        self.r, self.bot = Redis(), Bot()
        door = (self.app.url, "")
        self.ctx = Ctx(self.r, lambda m, p, b=None: relay_group.door_json(m, p, b, "", door=door), self.bot)
        self.ctx.door_events = lambda p: relay_group.door_events(p, "", door=door)
        self.line = quick.Quick()                     # the relay's own: its door is route_door(), its token the door's
        self.line.opened()                            # the door's list (warm's own read, without Telegram's line)
        self.addCleanup(lambda: [c.close() for p in self.line.pools.values() for c, _ in p.free])
        was = quick.shared
        quick.shared = lambda: self.line
        self.addCleanup(setattr, quick, "shared", was)
        self.sent = []
        post = route.post
        route.post = lambda ctx, data, text, send=None, **kw: self.sent.append(text) or post(
            ctx, data, text, send, **kw)
        self.addCleanup(setattr, route, "post", post)

    def ask(self, mid, words):
        take(self.r, record(self.r, mid, words), self.ctx)
        return [t.lstrip(route.RLM) for m, t in self.bot.said if m == mid]

    def door_calls(self):
        return [(m, p.split("/")[2] if p.startswith("/v1/sessions/") else p) for m, p, _ in self.app.calls]

    def test_deepseek_and_claude_take_the_same_path_through_azarias_app(self):
        ds = self.ask(4001, "@ds מה עם הגיבוי של הלילה?")
        ds_calls, ds_sent = list(self.app.calls), list(self.sent)
        del self.app.calls[:]
        del self.sent[:]
        cl = self.ask(4002, "@sonnet מה עם הגיבוי של הלילה?")
        cl_calls, cl_sent = list(self.app.calls), list(self.sent)

        # the group: the model's own first words, then the answer — DeepSeek's opened by the door, Claude's by its
        # session, told so (msg 5523) — each a new message, never a later step that called a tool, and nothing
        # rewritten (Bot fails the test on an edit or a delete)
        self.assertEqual(ds, [OPENING, ANSWER])
        self.assertEqual(cl, [OPENING, ANSWER])
        for said in (ds, cl):
            self.assertNotIn(NARRATION, " ".join(said))
        self.assertEqual((ds_sent, cl_sent), ([ANSWER], [OPENING, ANSWER]),
                         "every answer through the one sender (the door's opening is First's, before it)")
        told = [" ".join(str(c[2].get("text") or "") for c in calls if c[0] == "POST") for calls in (ds_calls, cl_calls)]
        self.assertNotIn("OPENING of your reply", told[0], "the door opened DeepSeek's: its session is told so")
        self.assertIn("OPENING of your reply", told[1], "nothing opened Claude's: its session opens first")

        # the door: one, for both — and the same calls in the same order, but for what the door itself says
        self.assertEqual(sorted(self.line.pools), sorted([self.app.url.split("//")[1], quick.TELEGRAM]))
        opened = [(c[0], c[2].get("provider")) for c in ds_calls + cl_calls if c[1] == "/v1/opening" and c[0] == "POST"]
        self.assertEqual(opened, [("POST", DS_PICK[0])], "the door opens DeepSeek's; the Claude app's are its session's")
        starts = [c[2].get("engine") for c in ds_calls + cl_calls if c[:2] == ("POST", "/v1/sessions")]
        self.assertEqual(starts, ["azaria", "claude"], "each session opened at the same door, its engine said there")
        for calls in (ds_calls, cl_calls):
            sid = next(p.split("/")[3] for m, p, _ in calls if p.startswith("/v1/sessions/"))
            kinds = [(m, p.replace("/v1/sessions/%s" % sid, "<s>")) for m, p, _ in calls if sid in p]
            self.assertIn(("POST", "<s>/messages"), kinds)
            self.assertIn(("GET", "<s>/events"), kinds)
            self.assertIn(("GET", "<s>/messages"), kinds)

    def test_a_door_that_opens_the_claude_app_too_is_asked_for_it_the_same_way(self):
        # what opens is the door's word, never a table in the relay: the day it lists the app, the relay asks it
        self.line.opens.add("claude")
        cl = self.ask(4003, "@sonnet מה עם הגיבוי של הלילה?")
        self.assertIn(("POST", "claude"), [(m, b.get("provider")) for m, p, b in self.app.calls if p == "/v1/opening"])
        self.assertEqual(cl, [OPENING, ANSWER], "it said it has none: the session's own opening is the first (msg 5523)")

    def test_a_claude_start_that_sent_nothing_is_tried_once_more_through_the_real_door_client(self):
        """DGO-3538: the door's whole answer reaches the route (door_json keeps it beside its 200 characters) — a start
        that sent nothing and left nothing is tried once more on a new session; one whose text may wait in a composer,
        said only past those 200 characters, never is (msg 4613)."""
        why = "«Send» could not be pressed by name (busy); nothing was sent — try again"
        self.app.refuse = [(502, {"error": why + "; the text was taken back out of the New page's composer",
                                  "code": "not-sent"})]
        self.assertEqual(self.ask(4004, "@sonnet מה עם הגיבוי של הלילה?"), [OPENING, ANSWER])
        starts = [b.get("engine") for m, p, b in self.app.calls if (m, p) == ("POST", "/v1/sessions")]
        self.assertEqual(starts, ["claude", "claude"], "a new session for the second try")

        del self.app.calls[:]
        long = "nothing was sent: the model could not be set: " + "the app's tree is not here; " * 8
        self.app.refuse = [(409, {"error": long + "— the text may wait in the app's composer, unsent: look at the app "
                                  "before sending it again (the warm pool's local_9 took it; retired from the pool)",
                                  "code": "left-in-composer", "touched": "local_9"})]
        said = self.ask(4005, "@sonnet ומה עם הגיבוי של אתמול?")
        self.assertEqual(len(said), 1)
        self.assertIn("לא הגיע לספק", said[0])
        starts = [b.get("engine") for m, p, b in self.app.calls if (m, p) == ("POST", "/v1/sessions")]
        self.assertEqual(starts, ["claude"], "it rests in a pool session's box: never a second session")

        # a start's text left on the New page (msg 5520): the next start replaces it — once more, and answered
        del self.app.calls[:]
        self.app.refuse = [(409, {"error": long + "— the text may wait in the app's composer, unsent: look at the app "
                                  "before sending it again", "code": "left-in-composer"})]
        self.assertEqual(self.ask(4006, "@sonnet ומה עם הגיבוי של שלשום?"), [OPENING, ANSWER])
        starts = [b.get("engine") for m, p, b in self.app.calls if (m, p) == ("POST", "/v1/sessions")]
        self.assertEqual(starts, ["claude", "claude"], "left on the New page: a new session for the second try")


    def test_a_promise_left_in_the_new_page_s_composer_is_opened_once_more(self):
        """DGO-3711: a start the door took as a promise (pending-…) whose line gave it up a minute later,
        «left-in-composer», ended his message (27 in 7 h on the HP, 2026-12-21; msg 6014). Its text rests in the New
        page's box, which the next start fills with the same words: opened once more, and answered. One the warm
        pool's session took (its box, the app's sidebar: msg 4613), one whose read says no words, and one whose second
        start fails too are never opened again."""
        was = route.AGAIN_S
        route.AGAIN_S = 0.0
        self.addCleanup(setattr, route, "AGAIN_S", was)
        new_page = {"failed": "left-in-composer", "maybe": True, "failed_at": "2026-12-18T14:17:46Z",
                    "error": "left-in-composer: the text may wait in the app's composer, unsent: look at the app "
                             "before sending it again"}

        def starts():
            return [p for m, p, b in self.app.calls if (m, p) == ("POST", "/v1/sessions") and b.get("engine") == "claude"]

        kept = []
        keep = route.flight_keep
        route.flight_keep = lambda ctx, data, name, pick, sid, *a, **k: kept.append(sid) or keep(ctx, data, name, pick,
                                                                                                 sid, *a, **k)
        self.addCleanup(setattr, route, "flight_keep", keep)
        self.app.promises = [dict(new_page)]
        self.assertEqual(self.ask(4011, "@sonnet מה עם הגיבוי של הלילה?"), [OPENING, ANSWER])
        self.assertEqual(len(starts()), 2, "a new session for the second try")
        second = "local_%d" % (next(self.app.ids) - 1)
        self.assertEqual(route.session_of(self.ctx, GROUP, 4011)[0], second,
                         "a reply to his message continues the session that answered it")
        self.assertEqual(kept[-1], second, "a relay that stops now takes up the second session, not the dead promise")
        self.assertTrue(kept[0].startswith("pending-"))

        for n, (row, why) in enumerate(((dict(new_page, error=new_page["error"] + " (the warm pool's local_9 took it; retired from "
                                                                     "the pool)"), "a warm-pool session's box"),
                         (dict(new_page, error=""), "a read with no words"),
                         (dict(new_page, touched="local_9"), "the door names what it touched"))):
            del self.app.calls[:]
            self.app.promises = [row]
            said = self.ask(4021 + n, "@sonnet ומה עם הגיבוי של אתמול?")
            self.assertEqual(len(starts()), 1, why)
            self.assertNotIn(ANSWER, said, why)

        del self.app.calls[:]
        self.app.promises = [dict(new_page), dict(new_page)]
        said = self.ask(4031, "@sonnet ומה עם הגיבוי של שלשום?")
        self.assertEqual(len(starts()), 2, "once more, and once only")
        self.assertNotIn(ANSWER, said)

        # the second start itself refused at once («nothing was sent»): no third start (once_more is off for it), and
        # he is told the message never reached the provider — no session has it (the second reader)
        del self.app.calls[:]
        self.app.promises = [dict(new_page)]
        self.app.refuse = [(502, {"error": "«Send» could not be pressed by name (busy); nothing was sent — try again; "
                                           "the text was taken back out of the New page's composer", "code": "not-sent"})]
        said = self.ask(4051, "@sonnet ומה עם הגיבוי של לפני שבוע?")
        self.assertEqual(len(starts()), 2, "never a third start")
        w = route.dgo_words()
        self.assertTrue(said and w["broke_unreached"] in said[-1] and w["broke_taken"] not in said[-1], said)
        self.assertIsNone(route.session_of(self.ctx, GROUP, 4051), "his message is no dead promise's")

    def test_a_lost_start_whose_brief_a_session_made_since_carries_is_that_session_never_a_second_start(self):
        """DGO-3982: before the DGO-3711 second start, the sessions the door lists as made since are read. One whose
        FIRST message is this route's brief for this message — wrapped by the app as msg 7811's was — is its session:
        followed, answered, no second start beside it. One that quotes the line only in a later message is no proof."""
        was = route.AGAIN_S
        route.AGAIN_S = 0.0
        self.addCleanup(setattr, route, "AGAIN_S", was)
        soon = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
        new_page = {"failed": "left-in-composer", "maybe": True, "failed_at": soon,
                    "error": "left-in-composer: the text may wait in the app's composer, unsent: look at the app "
                             "before sending it again"}

        def starts():
            return [p for m, p, b in self.app.calls if (m, p) == ("POST", "/v1/sessions") and b.get("engine") == "claude"]

        def made(sid, first, later=""):
            evs = claude_turn(1)
            evs[1] = dict(evs[1], text=first)
            if later:
                evs.insert(2, {"type": "user", "seq": 99, "text": later})
            with self.app.cv:
                self.app.sessions[sid] = {"claude": True, "events": evs, "model": SONNET, "row": None,
                                          "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

        brief = ("\n\n<pasted_content id=\"636f\">\nYou are Azaria («עזריה», always masculine in Hebrew), the office's "
                 "agent, on claude/%s: ED chose this model for this one message in the group\n\nTG: ED 01:24 UTC msg "
                 "%d @sonnet ומה עם הגיבוי?" % (SONNET, 4041))
        made("local_900", brief)
        self.app.promises = [dict(new_page)]
        self.assertEqual(self.ask(4041, "@sonnet ומה עם הגיבוי?"), [OPENING, ANSWER])
        self.assertEqual(len(starts()), 1, "no second start: the session that carries its brief is its own")
        self.assertEqual(route.session_of(self.ctx, GROUP, 4041)[0], "local_900")

        del self.app.calls[:]
        made("local_901", "a desk's own brief", later="TG: ED 01:30 UTC msg 4042 quoted later — chose this model for "
                                                         "this one message")
        self.app.promises = [dict(new_page)]
        self.assertEqual(self.ask(4042, "@sonnet ומה עם אתמול?"), [OPENING, ANSWER])
        self.assertEqual(len(starts()), 2, "only a later message carries it: no proof, so the start is lost — once more")

    def test_brief_session_reads_only_a_first_message_and_never_guesses(self):
        """route.brief_session (DGO-3982): "" proves the start lost, an id is its session, None is not known."""
        t0 = 1_766_540_000.0
        at = lambda dt: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t0 + dt))   # noqa: E731
        ours = "x chose this model for this one message y\nTG: ED 01:24 UTC msg 7806 z"

        def door_of(rows, events, partial=False, broken=()):
            def door(method, path, body):
                if path.startswith("/v1/sessions?"):
                    if "list" in broken:
                        raise OSError("the door is down")
                    return dict({"sessions": rows}, **({"partial": True} if partial else {}))
                sid = path.split("/")[3]
                if sid in broken:
                    raise OSError("not read")
                return events[sid]
            return door
        first = lambda text, more=False: dict({"events": [{"type": "turn.start"}, {"type": "user", "text": text}]},   # noqa: E731
                                              **({"has_more": True} if more else {}))
        rows = [{"id": "local_a", "created_at": at(60)}, {"id": "local_old", "created_at": at(-600)},
                {"id": "pending-x", "created_at": at(60)}]
        ev = {"local_a": first(ours), "local_old": first(ours)}
        self.assertEqual(route.brief_session(door_of(rows, ev), t0, 7806), "local_a", "made since, its first message ours")
        self.assertEqual(route.brief_session(door_of(rows, ev), t0, 7807), "", "another message's: proven lost")
        self.assertEqual(route.brief_session(door_of(rows, ev), t0, 7806, until=t0 + 30), "", "made after the start ended")
        self.assertIsNone(route.brief_session(door_of(rows, ev, partial=True), t0, 7806), "the app's list did not come")
        self.assertIsNone(route.brief_session(door_of(rows, ev, broken=("list",)), t0, 7806))
        self.assertIsNone(route.brief_session(door_of(rows, ev, broken=("local_a",)), t0, 7806), "a session not read")
        self.assertIsNone(route.brief_session(door_of(rows, {"local_a": first(ours, more=True)}), t0, 7806),
                          "its first message beyond the door's events")
        self.assertIsNone(route.brief_session(door_of(rows, {"local_a": {"events": [{"type": "turn.start"}]}}), t0, 7806),
                          "too new to have a first message")
        two = rows + [{"id": "local_b", "created_at": at(90)}]
        self.assertIsNone(route.brief_session(door_of(two, dict(ev, local_b=first(ours))), t0, 7806), "two: not known which")
        self.assertEqual(route.brief_session(door_of(rows, {"local_a": first("TG: ED 01:24 UTC msg 7806 z")}), t0, 7806), "",
                         "the line without the route's own words is another brief's")

    def test_composer_again_reads_only_a_new_page_leftover(self):
        e = route.Unstarted("the Claude app did not start pending-x (left-in-composer, it may have been typed)")
        self.assertFalse(route.composer_again(e), "no read: not known")
        e.row = {"failed": "left-in-composer", "maybe": True, "error": "left-in-composer: the text may wait"}
        self.assertTrue(route.composer_again(e))
        for k, v in (("failed", "not-confirmed"), ("failed", "unknown"), ("touched", "local_1"),
                     ("error", "x (the warm pool's local_1 took it; a turn began in it, so it is listed)")):
            e.row = dict(e.row, **{k: v}) if k != "failed" else dict(e.row, failed=v)
            self.assertFalse(route.composer_again(e), (k, v))
            e.row = {"failed": "left-in-composer", "maybe": True, "error": "left-in-composer: the text may wait"}


if __name__ == "__main__":
    unittest.main(verbosity=1)
