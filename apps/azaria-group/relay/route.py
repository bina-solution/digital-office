#!/usr/bin/env python3
"""route — «@<provider> <words>» in the group: the message goes to a session on the model he named, not to the group's
answerer, and that session's answer comes back as the reply (DGO-2753).

WHY. The owner, msg 2560 (2026-11-30): «צריך ... לפתח פיצר בעזריה בקבוצה שאוכל לבחור עם איזה ספק / מודל אני רוצה לדבר
ואוכל פשוט במקרים כאלה להגיד @deepseek או כל ספק אחר שמחובר ואז ההודעה תגיע אליו והוא יפעל». That day the group's
answerer, a Claude session, refused steps he wanted, and nothing in the group could hand one message to another model.

WHAT IT DOES. A message whose first word is «@<name>» (or «＠<name>», the full-width at a phone may type) is taken here,
before the answerer. <name> is looked up in the agent door's own catalog (bina-ds GET /v1/models: the providers the
office has connected NOW, never a list kept here), and the message goes to a session of its own: Azaria's harness
(`engine: azaria`), the office's tools, on that provider's model. The relay follows the session's turn and posts its
last words as the reply. A turn the provider refused (DeepSeek's «402 Insufficient Balance» from 06:52Z on 2026-11-30,
its «401 Authentication Fails» from 12:08Z) is posted as one plain line, never silence. A name no connected provider
answers to gets one line with the names that do, and the message still reaches the answerer (it may be a person's
@mention). Each is a desk record like any other message: held out of the sweep and of the desk's lanes while its
session works (a promise, lanes.hold), answered, then 👌 with the reason; a route that breaks gives it straight back.

A LOCAL MODEL RUNS THE OFFICE'S LOCAL PRESET. Measured on the HP the same day: «@ollama» on the Dell's qwen3:4b with the
office's full preset read its prompt for 17 minutes and ended `max-tokens` with nothing said — that preset's system
message and 26 tools do not fit a 16k context. The office pairs a local route with its lean preset for exactly this
(bina-ds tools/llm-routes.mjs `presetPairing`, DGO-825/1741: a `dgo-ollama-*` route ↔ `azaria-local`, bash and the file
tools); a route does the same when the door offers that preset. LOCAL_ROUTES and LOCAL_PRESET are that file's own
words, copied because the relay's container has this folder alone — test_route holds the two equal.

THE OFFICE'S DEFAULT MODEL STAYS (DGO-1731). The harness has one way to put a session on a model, `session/selectModel`,
and it saves that model as the office's default too (dsh-api-session-controller: `saveSelection` after every select).
The door's put-back (bina-ds adapter, «A SESSION'S MODEL IS ITS OWN») still reads settings.yaml, which the harness no
longer writes: 0.2.x keeps the default in cordis.patch.yml. Measured on the HP that morning: sessions started at 06:52Z
ran on DeepSeek, one was switched to the Dell's qwen3:4b at 06:53Z, and the default has named the Dell's qwen3:4b since.
So a route never selects when the model it wants IS the default: a new session starts on it. When it must select, it
reads the default after the select (and after a select that failed: the harness may have saved first), and a default
left on THIS route's model is put back the way it moved: the old default selected on a blank session of its own, then
archived. A default that names anything else is a person's choice since, and it stands. One that could not be kept is
said on the office's board.

Environment: ROUTE_WAIT_SECONDS (10800: a session whose turn has not ended by then is cancelled and the request goes back
to the desk) · ROUTE_POLL_SECONDS (15) · RELAY_BOT_USERNAME (the bot's own @name: a message to the answerer)
"""
import os
import re
import threading
import time

try:
    import desk
except ImportError:              # the relay says it once; a route without the ledger still answers
    desk = None
try:
    import lanes
except ImportError:              # no lanes: nothing to hold the request out of
    lanes = None

RLM, LRI, PDI = "‏", "⁦", "⁩"
#: the first word: «@deepseek», «＠deepseek», «@deepseek-official/deepseek-flash», «@qwen3:1.7b» — a colon that opens a
#: link («@deepseek:https://…») ends it, and so does an address («@user@example.com» is nobody's model)
CALL = re.compile(r"^\s*[@＠](?P<name>[A-Za-z0-9](?:[A-Za-z0-9_.+/-]|:(?![A-Za-z]+://))*)(?P<rest>.*)$", re.S)
#: bina-ds tools/llm-routes.mjs: `PREFIX` (an Ollama the office reaches) and `LOCAL_PRESET` — its pairing, DGO-1741
LOCAL_ROUTES = "dgo-ollama-"
LOCAL_PRESET = "azaria-local"
LEASE = "dgo:desk:route:%s:%s"
WAIT_S = float(os.environ.get("ROUTE_WAIT_SECONDS") or 3 * 3600)
POLL_S = float(os.environ.get("ROUTE_POLL_SECONDS") or 15)
CATALOG_S = 600                  # how long a read of the catalog answers «is this a model?» for the «addressed» mode
#: one select (and its put-back, and the first message) at a time: two overlapping ones would each read the other's
#: model as «before», and a session that starts on the default could be told while another route has moved it
_SELECT = threading.Lock()
_CACHE = {"doc": None, "at": 0.0}


def log(msg: str) -> None:
    print("[route] " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + msg, flush=True)


def ltr(s) -> str:
    """A name or an id inside a Hebrew line, kept left-to-right without turning the line around."""
    return LRI + str(s) + PDI


# ── what the message names ────────────────────────────────────────────────────────────────────────────────────
def parse(text: str, bot_username: str = ""):
    """(name, the words after it) when the message starts with «@<name>»; None otherwise, and None for the bot's own
    @username, which is a message TO the answerer (relay_group.addressed), not a choice of model."""
    m = CALL.match(text or "")
    if not m or m.group("rest").startswith(("@", "＠")):
        return None
    name = m.group("name").rstrip(".:,;!?/-")
    if not name or (bot_username and name.lower() == bot_username.lstrip("@").lower()):
        return None
    return name, re.sub(r"^[\s,:;.!?\-–—]+", "", m.group("rest")).strip()


def providers(doc) -> list:
    """[(provider id, its display name, [model ids])] the door can route to now, in the catalog's order: its groups, and
    of them only those `routableProviders` names when it names any (a provider whose listing failed is not a group)."""
    doc = doc if isinstance(doc, dict) else {}
    routable = doc.get("routableProviders")
    out = []
    for g in doc.get("groups") or []:
        if not isinstance(g, dict):
            continue
        pid = str(g.get("id") or "")
        models = [str(m["id"]) for m in g.get("models") or [] if isinstance(m, dict) and m.get("id")]
        if pid and models and (not isinstance(routable, list) or pid in routable):
            out.append((pid, str(g.get("name") or pid), models))
    return out


def default_of(doc) -> dict:
    d = (doc if isinstance(doc, dict) else {}).get("default") or {}
    return d if isinstance(d, dict) else {}


def _runs(pid: str) -> list:
    """Every run of the id's words, shortest first: dgo-ollama-exampleu → dgo, ollama, exampleu, dgo-ollama, …"""
    w = pid.lower().split("-")
    return ["-".join(w[i:i + n]) for n in range(1, len(w) + 1) for i in range(len(w) - n + 1)]


def _provider(n: str, provs: list):
    """The provider a name means: its own id first, across all of them; then a run of an id's words."""
    return (next((p for p in provs if p[0].lower() == n), None)
            or next((p for p in provs if n in _runs(p[0])), None))


def resolve(name: str, doc) -> dict:
    """{provider, model} the name means, or {} when no connected provider answers to it. In this order: «provider/model»
    (the provider by any name below); a provider's own id; a model's own id (qwen3:1.7b); a run of a provider id's words
    (deepseek, ollama, exampleu); a model's family (qwen3, gemma4). A provider alone runs on the office's default model
    when it holds it, else on its first. A name two providers answer to goes to the one that holds the default, then to
    the first in the catalog."""
    n = (name or "").strip().lower()
    d = default_of(doc)
    provs = sorted(providers(doc), key=lambda p: p[0] != d.get("provider"))    # stable: catalog order otherwise

    def on(p):
        return {"provider": p[0], "model": d["model"] if d.get("provider") == p[0] and d.get("model") in p[2]
                else p[2][0]}
    if not n or not provs:
        return {}
    if "/" in n:
        pn, _, m = n.partition("/")
        p = _provider(pn, provs)
        return next(({"provider": p[0], "model": mid} for mid in (p[2] if p else []) if mid.lower() == m), {})
    exact = next((p for p in provs if p[0].lower() == n), None)
    if exact:
        return on(exact)
    for pid, _, ms in provs:
        for mid in ms:
            if mid.lower() == n:
                return {"provider": pid, "model": mid}
    p = _provider(n, provs)
    if p:
        return on(p)
    for pid, _, ms in provs:
        for mid in ms:
            if mid.lower().split(":")[0] == n:
                return {"provider": pid, "model": mid}
    return {}


def short(pid: str, others) -> str:
    """The id without the words at its ends that other providers' ids share — the office's own prefix (dgo-ollama-exampleu
    → exampleu, dgo-ollama-portable-ubuntu → portable-ubuntu, deepseek-official as it is)."""
    shared = {w for o in others for w in o.lower().split("-")}
    w = pid.lower().split("-")
    while len(w) > 1 and w[0] in shared:
        w.pop(0)
    while len(w) > 1 and w[-1] in shared:
        w.pop()
    return "-".join(w)


def names_line(name: str, doc) -> str:
    """The one line for a name nothing connected answers to: the names that do, each with the catalog's own label — a
    short name only when it routes back to its own provider, else the full id."""
    provs = providers(doc)
    if not provs:
        return "⚠️ אין עכשיו ספק מחובר שאפשר להפנות אליו הודעה בשם %s." % ltr("@" + name)
    ids = [p[0] for p in provs]

    def shown(pid):
        s = short(pid, [o for o in ids if o != pid])
        return s if resolve(s, doc).get("provider") == pid else pid
    return "אין ספק מחובר בשם %s. מחוברים עכשיו: %s" % (ltr("@" + name), " · ".join(
        "%s (%s)" % (ltr("@" + shown(pid)), label) for pid, label, _ in provs))


def catalog(door, fresh: bool = False):
    """The door's model catalog with its presets (GET /v1/models, /v1/presets), kept CATALOG_S. Raises when the door
    does not answer; the presets are best effort (without them a session starts on the office's own preset)."""
    if fresh or _CACHE["doc"] is None or time.time() - _CACHE["at"] > CATALOG_S:
        doc = door("GET", "/v1/models", None)
        doc = doc if isinstance(doc, dict) else {}
        try:
            got = door("GET", "/v1/presets", None) or {}
            doc["_presets"] = [str(p.get("id")) for p in got.get("presets") or [] if isinstance(p, dict)]
        except Exception:  # noqa: BLE001
            doc["_presets"] = []
        _CACHE.update(doc=doc, at=time.time())
    return _CACHE["doc"]


def known(name: str, door) -> bool:
    """Does a connected provider answer to the name? For the relay's «addressed» mode, from the catalog as last read; a
    door that does not answer says no (the message is then what it would have been without this file)."""
    try:
        return bool(resolve(name, catalog(door)))
    except Exception:  # noqa: BLE001
        return False


def preset_for(pick: dict, doc) -> str:
    """The office's local preset for a local route (bina-ds presetPairing), when the door offers it; "" = the office's
    own default preset."""
    local = pick["provider"].startswith(LOCAL_ROUTES)
    return LOCAL_PRESET if local and LOCAL_PRESET in ((doc or {}).get("_presets") or []) else ""


# ── what the session is told, and what it answered ────────────────────────────────────────────────────────────
def brief(name: str, pick: dict, line: str, chat: str, sender: str, n) -> str:
    """The session's first message: who chose it and how, the message as the answerer would have read it (its quote,
    its file), the office's tools, and how its answer reaches the group — nothing more. The owner, msg 2562: «נוכל פשוט
    להגיד לדיפסיק לסגור את הפינה»: the session does the work end to end with the desk's own tools and carries the message
    on the desk itself. Msg 2575: what an agent will or won't do is its own, and the route writes none of it down — the
    one rule here is the relay's: it posts the last words, so the session does not post them a second time."""
    head = [x for x in (line or "").splitlines() if not x.startswith("desk:")]
    return "\n".join(
        ["You are Azaria («עזריה», always masculine in Hebrew), the office's agent, on %s/%s: %s chose this model for "
         "this one message by starting it with «@%s» in the group «%s» (DGO-2753). This session is that message's own."
         % (pick["provider"], pick["model"], sender or "the sender", name, chat or "?"), ""] + head + [
            "",
            "1. Do what is asked, now, end to end, with the office's tools: `./dgo …` (its CLI: `./dgo computers exec "
            "<computer> …`, the office browser `./dgo b42 …`, items `./dgo project-pln …`), bash, the files.",
            "2. The desk is yours for msg %s: `./dgo telegram desk take %s DGO-…`, `desk promise`, `desk done %s "
            "--proof …`." % (n, n, n),
            "3. Your LAST message is the reply: the relay posts it in the group under that message, so end with it, in "
            "Hebrew, and do not post it in the group yourself (it would be there twice)."])


def outcome(events: list) -> tuple:
    """The session's last finished turn (agent.v1 events, oldest first) → ("answer", its last words) · ("error", the
    provider's refusal: {message, code, status}) · ("empty", why it stopped — `max-tokens`, measured on the Dell) when it
    ended with nothing said · ("", "") while no turn has ended. A refusal ends the turn as `turn.end` with reason
    {kind: error} (measured: DeepSeek's 402)."""
    evs = [e for e in events or [] if isinstance(e, dict)]
    ends = [i for i, e in enumerate(evs) if e.get("type") == "turn.end"]
    if not ends:
        return "", ""
    end = ends[-1]
    start = max([i for i, e in enumerate(evs[:end]) if e.get("type") == "turn.start"] or [-1])
    reason = evs[end].get("reason")
    if isinstance(reason, dict) and reason.get("kind") == "error":
        err = reason.get("error")
        return "error", err if isinstance(err, dict) else {"message": str(err or "")}
    said = [e["text"] for e in evs[start + 1:end] if e.get("type") == "assistant" and str(e.get("text") or "").strip()]
    why = str(reason.get("kind") or "") if isinstance(reason, dict) else str(reason or "")
    return ("answer", said[-1].strip()) if said else ("empty", why)


#: a provider's words that name a place inside the office (a URL, a host:port) never reach the group
INSIDE = re.compile(r"://|\b[\w.-]+:\d{2,5}\b")


def error_line(pick: dict, err: dict) -> str:
    """A provider's refusal as one plain line: who refused, its status and its own words, without the request id — and
    without the words at all when they name an address."""
    err = err if isinstance(err, dict) else {}
    words = re.sub(r"\s*\(request_id:[^)]*\)", "", str(err.get("message") or "")).strip()
    words = "" if INSIDE.search(words) else " ".join(words.split())[:200]
    status = str(err.get("status") or "").strip()
    said = " ".join(x for x in (status, words) if x) or str(err.get("code") or "שגיאה")
    return "⚠️ %s לא ענה: %s%s" % (ltr("%s/%s" % (pick["provider"], pick["model"])), ltr(said),
                                   " — נגמרה היתרה אצל הספק" if status == "402" else
                                   " — הספק לא מקבל את המפתח של הלשכה" if status == "401" else "")


# ── the office's default model, kept ─────────────────────────────────────────────────────────────────────────
def _same(a: dict, b: dict) -> bool:
    return all(str(a.get(k) or "") == str(b.get(k) or "") for k in ("provider", "model", "reasoningEffort"))


def keep_default(door, before: dict, pick: dict, pause=time.sleep, tries: int = 10, every: float = 0.5) -> str:
    """After a select on a session: the office's default as it was before it. "kept" when it never moved (the harness
    saves in the background, so it is read for `tries` × `every` s); "restored" when it named this route's model and was
    put back; "theirs" when it names another model (a person chose since: it stands); "lost" when it could not be read
    or put back; "unread" when no default was known before. Never raises: the caller says "lost" and "unread" on the
    office's board."""
    if not before.get("provider") or not before.get("model"):
        return "unread"
    try:
        def now():
            return default_of(door("GET", "/v1/models", None))
        d = now()
        for _ in range(tries):
            if not _same(d, before):
                break
            pause(every)
            d = now()
        if _same(d, before):
            return "kept"
        if (d.get("provider"), d.get("model")) != (pick["provider"], pick["model"]):
            return "theirs"
        k = str((door("POST", "/v1/sessions", {"engine": "azaria", "title": "DGO-2753: the office's default model, "
                                               "put back after a «@» route"}) or {}).get("id") or "")
        if not k:
            return "lost"
        try:
            door("POST", "/v1/sessions/%s/model" % k, dict(
                {"provider": before["provider"], "model": before["model"]},
                **({"effort": before["reasoningEffort"]} if before.get("reasoningEffort") else {})))
        finally:
            try:
                door("POST", "/v1/sessions/%s/archive" % k, {})
            except Exception as e:  # noqa: BLE001 — a blank session left in the list, nothing more
                log("the put-back's own session %s was not archived (%s)" % (k, str(e)[:120]))
        for _ in range(tries):
            if _same(now(), before):
                return "restored"
            pause(every)
        return "lost"
    except Exception as e:  # noqa: BLE001 — said by the caller, on the board
        log("the office's default model was not kept (%s)" % str(e)[:160])
        return "lost"


# ── the desk ─────────────────────────────────────────────────────────────────────────────────────────────────
def _desk(ctx, what: str, fn):
    """One step on the desk, on a redis connection of its own: a route may run for hours, and a connection opened at its
    start may be gone at its end (the Redis class never reconnects). Best effort: a refused write costs the record,
    never the reply."""
    if desk is None:
        return None
    r = None
    try:
        r = ctx.redis_fn()
        return fn(r)
    except Exception as e:  # noqa: BLE001
        log("the desk did not take %s (%s)" % (what, str(e)[:160]))
        return None
    finally:
        if r is not None:
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


def lease(r, data) -> bool:
    """One route per message: the relay delivers at least once, so a replay meets a route that ran or is running — held
    for as long as a route may run, and after that a message the desk shows answered or finished is never routed again.
    A redis that refuses the write lets it run (once is worth more than never); a lost connection is raised, so the loop
    reconnects and reads the message again."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    try:
        if desk is not None:
            rec = desk.load(r, chat, msg)
            if (rec and rec.get("state") not in desk.OPEN) or desk.answers_of(r, chat, msg):
                return False
        return r.cmd("SET", LEASE % (chat, msg), str(int(time.time())), "NX", "EX", int(WAIT_S) + 900) == "OK"
    except Exception as e:  # noqa: BLE001
        if isinstance(e, OSError) and not str(e).startswith("redis refused"):
            raise
        log("msg %s: the lease was not written (%s) — the route runs" % (msg, str(e)[:120]))
        return True


ROUTED = "routed by the owner's choice to "


def hold(ctx, data, label: str, until: float, clock=time.time) -> None:
    """While the session works the request is its own: a promise holds it out of the sweep, lanes.hold out of the lanes
    (a lane would put a Claude worker on the message he sent elsewhere), and `routed` keeps an edit of it from the
    answerer (relay_group). The promise and the hold end by themselves at `until`; release() ends them sooner."""
    chat, msg = data.get("chat_id"), data.get("message_id")

    def step(r):
        rec = desk.load(r, chat, msg)
        if rec and rec.get("state") in desk.OPEN:
            rec["routed"] = label
            desk.store(r, desk.promise(rec, ROUTED + "%s: a session of its own answers, and the relay posts its answer "
                                            "as the reply" % label, hours=max(0.1, (until - clock()) / 3600)))
        if hasattr(lanes, "hold"):           # a lanes.py from before DGO-2753 has none: then only its own guard (a
            lanes.hold(r, "%s:%s" % (chat, msg), until, clock)   # request touched in the last 30 min) keeps a lane off
    _desk(ctx, "the route's hold", step)


def release(ctx, data, clock=time.time) -> None:
    """The route gave up: the request is the desk's again, now — its promise kept, the lanes' hold ended, an edit
    reaches the answerer again."""
    chat, msg = data.get("chat_id"), data.get("message_id")

    def step(r):
        rec = desk.load(r, chat, msg)
        if rec and rec.get("state") in desk.OPEN:
            rec.pop("routed", None)
            for p in rec.get("promises") or []:
                if str(p.get("what") or "").startswith(ROUTED):
                    p["kept"] = True
            desk.store(r, rec)
        if hasattr(lanes, "hold"):
            lanes.hold(r, "%s:%s" % (chat, msg), clock(), clock)
    _desk(ctx, "the route's release", step)


def say(ctx, data, text: str, drop_why: str = ""):
    """The reply, recorded as the request's answer; with `drop_why`, the request leaves the desk (👌) — only once the
    reply went out (he never saw one that did not), and never one carried under an item since. → the reply's id."""
    chat, msg = data.get("chat_id"), data.get("message_id")
    sent = ctx.bot.reply(chat, msg, RLM + text)

    def step(r):
        desk.add_answer(r, chat, msg, sent)
        rec = desk.load(r, chat, msg) if drop_why else None
        if rec and rec.get("state") in desk.OPEN and not rec.get("items"):
            desk.store(r, desk.drop(rec, "%s (msg %s)" % (drop_why, sent), by="route"))
            ctx.bot.mark(chat, msg, desk.MARKS["dropped"])
    if sent:
        _desk(ctx, "the answer", step)
    return sent


def tell_board(ctx, title: str, body: str) -> None:
    if getattr(ctx, "notify", None) is not None:
        try:
            ctx.notify("route-default", title, body, "error")
        except Exception as e:  # noqa: BLE001
            log("the board was not told (%s)" % str(e)[:120])


# ── the route ────────────────────────────────────────────────────────────────────────────────────────────────
def start(door, name: str, pick: dict, data: dict, text: str, preset: str = "", pause=time.sleep) -> tuple:
    """A harness session on the picked model, told `text` → (its id, what became of the office's default). On the
    default's own model nothing is selected; otherwise the select, then keep_default — always, a select that failed
    included. All of it under _SELECT, the first message too."""
    title = "«@%s» msg %s · %s" % (name, data.get("message_id"), " ".join(str(data.get("text") or "").split())[:60])
    with _SELECT:
        before = default_of(door("GET", "/v1/models", None))
        sid = str((door("POST", "/v1/sessions", dict({"engine": "azaria", "title": title[:120]},
                                                     **({"preset": preset} if preset else {}))) or {}).get("id") or "")
        if not sid:
            raise ConnectionError("the agent door started no session (no id in its answer)")
        kept = "the default's own model: nothing selected"
        if (before.get("provider"), before.get("model")) != (pick["provider"], pick["model"]):
            try:
                door("POST", "/v1/sessions/%s/model" % sid, {"provider": pick["provider"], "model": pick["model"]})
            finally:
                kept = keep_default(door, before, pick, pause=pause)
        door("POST", "/v1/sessions/%s/messages" % sid, {"text": text})
        return sid, kept


def follow(door, sid: str, until: float, clock=time.time, pause=time.sleep, every: float = None) -> tuple:
    """Poll the session until its turn has ended and nothing more runs in it → outcome(); ("late", "") at `until`. A door
    that does not answer one poll is asked again at the next."""
    every = POLL_S if every is None else every
    while clock() < until:
        pause(every)
        try:
            row = door("GET", "/v1/sessions/%s" % sid, None) or {}
            if row.get("running") or row.get("queue"):
                continue
            kind, what = outcome((door("GET", "/v1/sessions/%s/messages?limit=300" % sid, None) or {}).get("events"))
        except Exception as e:  # noqa: BLE001
            log("session %s: not read now (%s)" % (sid, str(e)[:120]))
            continue
        if kind:
            return kind, what
    return "late", ""


def run(ev, name: str, words: str, line: str, ctx, clock=time.time, pause=time.sleep) -> None:
    """The whole route, in its own thread (the loop's redis socket is the loop's alone: each desk step opens its own)."""
    data = ev.get("data") or {}
    msg = data.get("message_id")
    held = []
    try:
        _route(ev, name, words, line, ctx, clock, pause, held)
    except Exception as e:  # noqa: BLE001 — one fixed line in the group (never the door's words: they may name an
        # address); the request is the desk's again at once
        log("msg %s: «@%s» broke (%s)" % (msg, name, str(e)[:300]))
        if held:
            release(ctx, data, clock)
        say(ctx, data, "⚠️ %s לא הגיע לספק — תקלה בדלת הסוכנים. הבקשה נשארה פתוחה בשולחן." % ltr("@" + name))


def _route(ev, name, words, line, ctx, clock, pause, held) -> None:
    data = ev.get("data") or {}
    msg = data.get("message_id")
    try:
        doc = catalog(ctx.door, fresh=True)
    except Exception as e:  # noqa: BLE001 — the door is down: the answerer's door is the same one, so it waits there
        log("msg %s: «@%s» — the door's catalog was not read (%s); handed to the answerer" % (msg, name, str(e)[:120]))
        ctx.hand_over(line + "\nroute: «@%s» — the agent door's model catalog did not answer, so the message went to "
                             "no other model: it is yours." % name, msg)
        return
    if not providers(doc):
        # a door with no providers to route to (the office's Claude door has none): an ordinary message
        ctx.hand_over(line, msg)
        return
    pick = resolve(name, doc)
    if not pick:
        # one line with the names that route — and the message is still the answerer's: «@moshe …» may be a person's
        # @mention, not a model (the second reader)
        sent = say(ctx, data, names_line(name, doc))
        log("msg %s: «@%s» — no such provider (%s); handed to the answerer" % (
            msg, name, "answered msg %s" % sent if sent else "NOT answered"))
        ctx.hand_over(line + "\nroute: «@%s» names no provider connected now; the relay %s with the names that are. If it "
                             "was said to a model, nothing more is yours to do (`desk drop`); if it is a person's "
                             "@mention, it is a message like any other." % (
                                 name, "answered him (msg %s)" % sent if sent else "could NOT answer him"), msg)
        return
    label = "%s/%s" % (pick["provider"], pick["model"])
    if not words and not data.get("media") and not data.get("reply_to"):
        say(ctx, data, "%s מחובר — כתוב את הבקשה אחרי השם." % ltr("@%s → %s" % (name, label)),
            "«@%s» with no words — answered that %s is connected" % (name, label))
        return
    until = clock() + WAIT_S
    hold(ctx, data, label, until, clock)
    held.append(True)
    preset = preset_for(pick, doc)
    sid, kept = start(ctx.door, name, pick, data, brief(name, pick, line, str(
        data.get("chat") or os.environ.get("TELEGRAM_GROUP") or ""), str(data.get("sender") or ""), msg), preset, pause)
    log("msg %s: «@%s» → %s%s, session %s (the office's default: %s)" % (
        msg, name, label, " on the preset %s" % preset if preset else "", sid, kept))
    if kept in ("lost", "unread"):
        tell_board(ctx, "עזריה בקבוצה: מודל ברירת המחדל של הלשכה אולי זז",
                   "«@%s» בחר את %s לשיחה %s, ומודל ברירת המחדל של הלשכה %s. "
                   "בדיקה: ./dgo agent models (DGO-1731)" % (
                       name, label, sid, "לא הוחזר" if kept == "lost" else "לא נקרא לפני הבחירה"))
    kind, what = follow(ctx.door, sid, until, clock, pause)
    if kind == "answer":
        sent = say(ctx, data, "🤖 %s\n%s" % (ltr(label), what),
                   "answered by the model he chose: «@%s» → %s, session %s" % (name, label, sid))
    elif kind == "error":
        sent = say(ctx, data, error_line(pick, what), "«@%s» → %s refused: %s %s" % (
            name, label, what.get("status") or "", " ".join(str(what.get("message") or "").split())[:120]))
    elif kind == "empty":
        sent = say(ctx, data, "⚠️ %s עצר בלי לכתוב תשובה%s." % (ltr(label), " (%s)" % ltr(what) if what else ""),
                   "«@%s» → %s ended its turn with nothing said (%s), session %s" % (name, label, what or "?", sid))
    else:
        try:                 # its time is up: the session stops, so the desk's next hand never works beside it
            ctx.door("POST", "/v1/sessions/%s/cancel" % sid, {})
        except Exception as e:  # noqa: BLE001
            log("session %s: not cancelled (%s)" % (sid, str(e)[:120]))
        release(ctx, data, clock)
        sent = say(ctx, data, "⚠️ %s לא סיים תוך %d דקות — עצרתי אותו, והבקשה חזרה לשולחן." % (ltr(label), WAIT_S // 60))
    log("msg %s: «@%s» → %s: %s (%s)" % (msg, name, label, kind, "msg %s" % sent if sent else "the reply did NOT go out"))
