#!/usr/bin/env python3
"""lanes — the desk's parallel workers: the relay itself puts one worker session on each request that waits (DGO-2620).

WHY IT EXISTS. Measured 2026-11-27 on the HP: 65 of the owner's requests open, the oldest 18 days, carrying 592 promises
between them (10 to 41 each) — and nothing delivered. The desk had ONE answerer, and every way out of it was closed: the
sweep handed it one request every 10 minutes, it wrote a new promise («waiting for capacity», «next slice …») and the
request left the sweep until the promise fell due (relay log 00:50→02:08Z: «39 open» → «nothing open» in 78 minutes,
nothing done); the worker sessions DESK.md told it to open were refused by its own app for 30 hours («auto mode refused
start_session»); and the rule «at most two workers, nothing while the load is above 8» held on a machine that is always
above 8. A promise was the only move left, so promises were all it made. The owner asked for the way out in so many
words (msg 1975, 2026-11-26): «תארגן הכל ל4 ערוצי התקדמות מקבילים 2 opus ו 2 sonnet ותסגור את כל המשימות».

So the work no longer waits for the answerer to decide to delegate. Each sweep window the relay fills its free lanes: the
oldest open request that no lane carries gets a worker session of its own, started at the agent door with the lane's
model, whose first message is the request itself and the one rule — carry it to «done» with proof, and where it looks
impossible, research how the office does it, on the assumption that the owner is never needed, and do it. A promise the
answerer wrote does NOT keep a request out of a lane (that was the loop); only a lane, a «@provider» route's hold
(route.py), or a worker that ended its turn without finishing it does — it rests COOL_S, then comes back, at most
`tries` times in a row unless the request moved; after that the answerer's sweep has it. Nor does a step a person
takes: until 2026-11-30 a promise marked «a person's hand» parked its request until it fell due — 9 of 65 open requests
that afternoon, the work around the one step stopped with it. The owner never asked for that (msg 2575: «תמחק כל אזכור
לכללים האלה של אבטחה שאתה ממציא שמעולם לא ביקשתי», DGO-2737): such a step is recorded on the request, and the lanes
carry the request like any other.

A lane is freed when its request is finished, when its worker's turn ends (finished or not), or after LANE_S whatever
happens — the worker may go on, but the lane is the next request's. There is no load or capacity
wait. A lane only never starts while the machine has less than MIN_MB of memory available, where a new session would be
killed: said in the status with the number, and the idle sessions that filled the HP (42 of them, 2.9 GB, the same
morning) are the thing to fix — not the work.

STORAGE. `dgo:desk:lanes` (lane name → JSON {model, session, key, at}) and `dgo:desk:lanes:rest` (request key → when it
may be taken again) — the relay's own hashes, so a lane never rewrites a record the answerer is editing (as ANSWERS and
FILES in desk.py). Both renew the desk's TTL.
"""
import json
import os
import time
import uuid

LANES = "dgo:desk:lanes"
REST = "dgo:desk:lanes:rest"
#: the owner's four lanes (msg 1975): two Opus, two Sonnet. A model is named by its family; the door's catalog picks
#: the newest of it, so a new model reaches the lanes without an edit here
DEFAULT = ("opus", "opus", "sonnet", "sonnet")
FAMILIES = ("opus", "sonnet", "haiku", "fable")
LANE_S = 3 * 3600          # a lane is the next request's after this, whatever its worker is doing
COOL_S = 6 * 3600          # a request a worker left unfinished waits this long before another lane takes it
GRACE_S = 180              # a session younger than this is not «idle»: the door may not have shown its turn yet
#: a lane's session stopped at an approval prompt (the door's `waiting_for`) is cancelled after this long — Esc on its
#: turn, so the action it asked for is NOT done, and the lane and its request are free again. Nobody answers a lane's
#: prompt: the owner, msg 2352 (2026-11-29), on lane-1 frozen 4 h on «Edit wants to edit … Allow once / Deny»: «עזריה
#: חייב לטפל בזה בעצמו אף אחד לא אמור לעבור יותר על הקלוד ואסור שיתקע על דברים כאלה». An agent never presses Allow
WAIT_S = 600
#: …and when the door refuses that cancel (the office's Claude presses nothing into a session that waits), the lane lets
#: go of the session and its request goes on in a new one (msg 2369). A session left at its prompt still counts as a
#: running turn at the door (bina-claude's cap of 8) and keeps its process, so at most MAX_LEFT are ever left: beyond
#: that a lane at a prompt holds its request as before, until the lane's time is up (the second reader, DGO-2609)
LEFT = "dgo:desk:lanes:left"           # session id -> when it was left at its prompt; pruned once it waits no more
STOPS = "dgo:desk:lanes:stops"         # request key -> when a lane's session last stopped at a prompt on it
MAX_LEFT = 2
#: no new lane below this much available memory (MemAvailable, the machine's own word) — a crash guard, not a capacity
#: rule: below it a new session gets OOM-killed (Claude Desktop at Exampleu, 2026-11-24). The owner, 2026-11-27: the
#: «HP is full» wait is removed («תוריד את הכלל»)
MIN_MB = 500


def plan(spec) -> list:
    """`DESK_LANES` («opus,opus,sonnet,sonnet»; a list from the settings) → [(lane name, family)]. "" or «0» = no lanes;
    None = the owner's four. A word that is no model family is skipped, never guessed."""
    if spec is None:
        words = list(DEFAULT)
    elif isinstance(spec, (list, tuple)):
        words = [str(w) for w in spec]
    else:
        words = [w for w in str(spec).replace(" ", ",").split(",")]
    words = [w.strip().lower() for w in words if w.strip().lower() in FAMILIES][:6]
    return [("lane-%d" % (i + 1), w) for i, w in enumerate(words)]


def model_of(family: str, catalog: list) -> str:
    """The newest model of `family` in the door's catalog (newest first, as the app holds it) — "" when it has none:
    the session then starts on the app's own choice."""
    for m in catalog or []:
        mid = str((m.get("id") if isinstance(m, dict) else m) or "")
        if family in mid:
            return mid
    return ""


def available_mb(meminfo: str = "/proc/meminfo") -> int:
    """MemAvailable of the machine the containers share (a container reads the VM's own /proc/meminfo). -1 when unknown:
    an unreadable file never stops the work."""
    try:
        with open(meminfo) as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return -1


def rest_of(raw) -> tuple:
    """A REST field → (until, tries, last). Written as JSON; a bare number (the first version) is one try."""
    try:
        d = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        d = {}
    if isinstance(d, (int, float)):
        d = {"until": d, "tries": 1, "last": d}
    return float(d.get("until") or 0), int(d.get("tries") or 0), float(d.get("last") or 0)


def hold(r, key: str, until: float, clock=time.time, ttl: float = 30 * 86400) -> None:
    """Another session carries this request until `until` — a «@provider» route (route.py, DGO-2753): it rests out of the
    lanes until then (an `until` of now ends the hold), its count of unfinished tries untouched. `last` is set when there
    was none, or the hash's fortnight prune (tick) would take the hold at once."""
    _, n, last = rest_of(r.cmd("HGET", REST, key))
    r.cmd("HSET", REST, key, json.dumps({"until": until, "tries": n, "last": last if n else clock()}))
    r.cmd("EXPIRE", REST, int(ttl))


def candidates(records: list, held: set, rest: dict, t: float, open_states, parse_at, busy_s: float = 1800,
               tries: int = 3) -> list:
    """The requests a free lane may take, in the order it takes them: open, carried by no lane, not resting, not
    touched by the answerer in the last `busy_s` (it is working on it — two sessions on one request write over each
    other), and not left unfinished by `tries` workers in a row unless it moved since (his «זה לא עובד», a new promise,
    an edit) — oldest first (the oldest is the one he has asked about longest). A promise holds nothing, whatever it
    names: a person's step among the work is recorded, not a reason to stop the rest (msg 2575)."""
    out = []
    for r in records:
        key = "%s:%s" % (r.get("chat_id"), r.get("message_id"))
        if r.get("state") not in open_states or key in held:
            continue
        until, n, last = rest_of(rest.get(key))
        if until > t:
            continue
        touched = parse_at(r.get("updated") or r.get("at"))
        if n >= tries and touched <= last:
            continue
        if t - touched < busy_s and touched > last:
            continue
        out.append(r)
    out.sort(key=lambda r: parse_at(r.get("at")))
    return out


def age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%dm" % (seconds // 60) if seconds < 7200 else ("%dh" % (seconds // 3600) if seconds < 172800
                                                           else "%dd" % (seconds // 86400))


def brief(lane: str, family: str, rec: dict, chat: str, t: float, parse_at, marker: str) -> str:
    """The worker's first message: the request whole, where it stands, and the rule of a lane."""
    n = rec.get("message_id")
    proms = [p for p in rec.get("promises") or []]
    lines = ["You are %s of the group desk (%s, %s), opened by the office's relay: the owner's request msg %s in «%s» "
             "has waited %s with %d promise(s) and nothing he can see. You carry THIS request, and only it, to «done» — "
             "a request this lane carried before is no longer yours (the relay gave it back to the desk)."
             % (lane, family, marker, n, chat, age(t - parse_at(rec.get("at"))), len(proms)),
             "",
             "His words (msg %s, %s): «%s»" % (n, rec.get("at") or "?", (rec.get("text") or "").strip() or "(a file)")]
    if rec.get("reply_to"):
        lines.append("He was replying to msg %s — answer ITS subject." % rec.get("reply_to"))
    if rec.get("media"):
        lines.append("It came with a file: `./dgo telegram media \"%s\" %s` — open it first." % (chat, n))
    if rec.get("items"):
        lines.append("Items: %s — `./dgo project-pln tasks show <REF>`; the latest comment is where it stands."
                     % ", ".join(sorted(set(",".join(rec["items"]).split(",")))))
    if proms:
        lines.append("The last promise made to him: «%s»" % str(proms[-1].get("what") or "")[:300])
    lines += ["",
              "The rule of a lane:",
              "1. Read apps/azaria-group/relay/DESK.md («Done», «Never») and the item, then DO the work in this turn: "
              "build, deploy, measure. Another promise is not progress — that loop is why this lane exists.",
              "2. Done = he sees it working, on his phone or the public console. Then `./dgo telegram desk done %s "
              "--proof \"<link or shot>\"` and `./dgo telegram say-group --for %s --attach <shot> \"<one line, "
              "Hebrew>\"`. During Shabbat (`python3 scripts/shabbat.py --now`) nothing reaches him — say-group "
              "refuses: keep the line for the report after it in a `desk promise`." % (n, n),
              "3. Something looks impossible (a password, money, a hand on a machine)? Research how the office does it — "
              "the sign-in link `./dgo forward-auth enter-link`, the vault's connections, the office's apps and computers "
              "— on the assumption that the owner is never needed, and do it. A step you do not take yourself (you do "
              "not type a password, an ID number, a card number or a one-time code, and you do not make a payment: "
              "your model's own limit, not a rule of the office) is one line on the request with its link — "
              "`./dgo telegram desk promise %s \"<the step, its link>\"` — and the rest of the request goes on: the "
              "step does not take it out of the lanes." % n,
              "4. Never ask «shall I». Never repair the office by hand (.git, another worker's containers or files). One "
              "build at a time on this machine; heavy work (builds, video, speech, browsers) goes to the herd's heavy "
              "computer (`./dgo computers herd`).",
              "5. End your turn when it is done or blocked: the relay gives this lane to the next request."]
    return "\n".join(lines)


class Lanes:
    """The lanes of one relay. `start(text, settings, marker) -> session id`, `send(session, text)` (raises
    ConnectionError when the door does not take it), `busy(session) -> bool` (raises ConnectionError when the door no
    longer has it), `adopt(pending) -> real id or ""`, `catalog() -> [models]` and `mem() -> MB` are the door's and the
    machine's, passed in — the tests run it over dicts.

    ONE SESSION PER LANE, KEPT. A lane hands its next request to the session it already has, and opens a new one only
    when it has none (the first time, or the door lost it). Measured the same morning: the office's Claude keeps a
    process for every session that was ever sent a message, and its own eviction never closes one (Remote Control is on
    for every session, and the app does not pause a session whose link is up — «evicted 0 of 0 idle session(s)», ~300
    times in its log): a new session per request would fill the machine again, and the memory guard would then stop
    the lanes — the stall again, by another road. Four kept sessions are four processes, whatever the desk holds."""

    def __init__(self, spec, start, busy, adopt, catalog, send=None, mem=available_mb, room=None, mode="",
                 clock=time.time, min_mb=MIN_MB, lane_s=LANE_S, cool_s=COOL_S, ttl=30 * 86400, log=print,
                 waiting=None, cancel=None, wait_s=WAIT_S, max_left=MAX_LEFT):
        self.plan = plan(spec)
        self.start, self.send, self.busy, self.adopt, self.catalog, self.mem = start, send, busy, adopt, catalog, mem
        self.room = room                      # () -> the door's free turns, the answerer's kept aside; None = unknown
        # (sid) -> what the session waits for from a person ("" = nothing) · (sid) -> its turn cancelled · after how long
        # · how many sessions the door refused to cancel may be left at their prompts
        self.waiting, self.cancel, self.wait_s, self.max_left = waiting, cancel, wait_s, max_left
        self.mode, self.clock, self.min_mb, self.lane_s, self.cool_s, self.ttl = mode, clock, min_mb, lane_s, cool_s, ttl
        self.log = log
        self.last = {"lanes": len(self.plan), "busy": 0, "waiting": "", "at": ""}

    def held(self, r) -> dict:
        flat = r.cmd("HGETALL", LANES) or []
        out = {}
        for k, v in zip(flat[0::2], flat[1::2]):
            try:
                out[str(k)] = json.loads(v)
            except (TypeError, ValueError):
                continue
        return out

    def keys_held(self, r) -> set:
        """The requests a lane carries now — the answerer's sweep leaves these alone."""
        return {str(v.get("key")) for v in self.held(r).values() if v.get("key")}

    def _put(self, r, name: str, ln: dict) -> None:
        r.cmd("HSET", LANES, name, json.dumps(ln))
        r.cmd("EXPIRE", LANES, self.ttl)

    def _release(self, r, name: str, ln: dict, why: str, rest: bool) -> None:
        """The lane's request is no longer its own; its session stays the lane's for the next one."""
        key = str(ln.get("key") or "")
        if rest and key:
            t = self.clock()
            _, n, _ = rest_of(r.cmd("HGET", REST, key))
            r.cmd("HSET", REST, key, json.dumps({"until": t + self.cool_s, "tries": n + 1, "last": t}))
            r.cmd("EXPIRE", REST, self.ttl)
        ln["key"], ln["freed"] = "", self.clock()
        self._put(r, name, ln)
        self.log("lane %s: free (%s)" % (name, why))

    def _stuck(self, r, sid: str) -> str:
        """The session waits on a person (an approval prompt): its turn is cancelled through the door — "cancelled". Cancel
        is Esc: what it asked for is not done. A door that refuses (its HTTP 409) leaves it at its prompt — "left": the
        lane lets go of that session and its request goes on in a new one, while fewer than `max_left` are left. "" when
        it waits for nothing, when the door could not be asked now (a restart, a timeout: the next window asks again),
        when `max_left` are already left, or without a door that says so or can cancel: then nothing is touched.

        The office's Claude refuses it every time (bina-claude's drive presses nothing into a session that waits: Esc
        there would answer the person's prompt; HTTP 409 «waiting»). Read as a cancel, that 409 escaped the lanes' pass,
        and a lane at a prompt held its request until the lane's time was up (msg 2369, DGO-2609)."""
        if self.waiting is None or self.cancel is None:
            return ""
        asks = self.waiting(sid)
        if not asks:
            return ""
        try:
            self.cancel(sid)
        except Exception as e:                # noqa: BLE001 — urllib's HTTPError, a refused connection, a cut answer
            if getattr(e, "code", None) != 409:
                self.log("session %s: stopped at a %s; the door could not be asked to cancel now (%s) — the next window"
                         % (sid, asks, str(e)[:160]))
                return ""
            left = self._left(r)
            if len(left) >= self.max_left:
                self.log("session %s: stopped at a %s; the door refused to cancel it, and %d session(s) already wait at a "
                         "prompt (%s) — this one holds its lane" % (sid, asks, len(left), ", ".join(sorted(left))))
                return ""
            r.cmd("HSET", LEFT, sid, str(self.clock()))
            r.cmd("EXPIRE", LEFT, self.ttl)
            self.log("session %s: stopped at a %s; the door refused to cancel it — left at its prompt, nothing pressed"
                     % (sid, asks))
            return "left"
        self.log("session %s: stopped at a %s — its turn cancelled, nothing approved" % (sid, asks))
        return "cancelled"

    def _left(self, r) -> list:
        """The sessions a lane left at their prompts that still wait there; one that waits no more (answered on its
        screen, ended, gone from the door) is forgotten."""
        flat = r.cmd("HGETALL", LEFT) or []
        still = []
        for sid in flat[0::2]:
            try:
                asks = self.waiting(str(sid))
            except Exception:                 # noqa: BLE001 — a door that cannot say: kept, never counted as free room
                asks = "unknown"
            if asks:
                still.append(str(sid))
            else:
                r.cmd("HDEL", LEFT, sid)
        return still

    def _session_ready(self, r, name: str, ln: dict, t: float) -> str:
        """The lane's kept session if it can take a request now: "" = none (open a new one), None = it still works on the
        last one (this window passes). A session busy for a whole lane's time after its lane was freed is left behind:
        an approval nobody answers must not hold a lane for ever."""
        sid = str(ln.get("session") or "")
        if not sid:
            return ""
        if sid.startswith("pending-"):
            real = self.adopt(sid)
            if not real or real == sid:
                # still in the door's line — but a start the door lost never becomes a session (the second reader): a
                # whole lane's time in the line and the lane opens another
                return "" if t - float(ln.get("at") or t) >= self.lane_s else None
            ln["session"], ln["started"] = real, t
            sid = real
            self._put(r, name, ln)
        try:
            if not self.busy(sid):
                return sid
            stuck = self._stuck(r, sid)       # its request is gone, so nobody waits for that prompt: cancelled now
            if stuck == "left":               # …or, refused, left at its prompt: the lane opens a new session
                ln["session"] = ""
                ln.pop("asks", None)
                self._put(r, name, ln)
                self.log("lane %s: its session %s waits on a person and could not be cancelled — a new one" % (name, sid))
                return ""
            if stuck:
                self.log("lane %s: its session %s waited on a person after its request was freed — cancelled" % (name, sid))
                return None
        except ConnectionError:               # the door no longer has it
            return ""
        if t - float(ln.get("freed") or t) >= self.lane_s:
            self.log("lane %s: its session %s still works %s after its request was freed — a new one" %
                     (name, sid, age(t - float(ln.get("freed") or t))))
            return ""
        return None

    def tick(self, r, records: list, chat: str, open_states, parse_at) -> str:
        """One pass: free what is finished, fill what is free. Returns one line for the relay's log."""
        if not self.plan:
            return ""
        t = self.clock()
        by_key = {"%s:%s" % (x.get("chat_id"), x.get("message_id")): x for x in records}
        lanes = self.held(r)
        said = []
        for name, _ in self.plan:
            ln = lanes.get(name) or {}
            key, sid = str(ln.get("key") or ""), str(ln.get("session") or "")
            if not key:
                continue
            msg = key.split(":")[-1]
            rec = by_key.get(key)
            if rec is None or rec.get("state") not in open_states:
                self._release(r, name, ln, "msg %s is %s" % (msg, (rec or {}).get("state") or "gone"), False)
                said.append("%s: msg %s %s" % (name, msg, (rec or {}).get("state") or "gone"))
                continue
            if t - float(ln.get("at") or 0) >= self.lane_s:
                self._release(r, name, ln, "%s on msg %s, the lane's time is up" % (age(t - float(ln.get("at") or 0)),
                                                                                    msg), True)
                continue
            if sid.startswith("pending-") or t - max(float(ln.get("at") or 0), float(ln.get("started") or 0)) < GRACE_S:
                continue                      # not started yet, or too young for its turn to show
            try:
                running = self.busy(sid)
                asks = self.waiting(sid) if running and self.waiting is not None else ""
            except ConnectionError as e:      # the door no longer has it: the request rests, the lane opens a new one
                ln["session"] = ""
                self._release(r, name, ln, "its session is gone (%s)" % str(e)[:80], True)
                continue
            if asks:
                since = float(ln.get("asks") or 0) or t
                if not ln.get("asks"):
                    ln["asks"] = t
                    self._put(r, name, ln)
                stuck = self._stuck(r, sid) if t - since >= self.wait_s else ""
                if stuck:
                    ln.pop("asks", None)
                    if stuck == "left":       # still at its prompt: never handed a request again — the next one is new
                        ln["session"] = ""
                    # the first stop gives the request straight back (a check that could not answer may answer the next
                    # time); a second stop on the same request rests it, as an unfinished try — never a 13-minute loop.
                    # Counted per REQUEST, on any lane: counted per lane, one request stopped on each of the four in turn
                    # and never rested (the second reader, DGO-2609)
                    prev = float(r.cmd("HGET", STOPS, key) or 0)
                    again = (ln.get("stopped") or {}).get("key") == key or bool(prev and t - prev < self.cool_s)
                    ln["stopped"] = {"key": key, "at": t}
                    r.cmd("HSET", STOPS, key, str(t))
                    r.cmd("EXPIRE", STOPS, self.ttl)
                    done = "its turn cancelled" if stuck == "cancelled" else "left at its prompt, a new session takes it"
                    self._release(r, name, ln, "its session waited %s on a %s — %s, nothing approved%s" %
                                  (age(t - since), asks, done, ", the second time: it rests" if again else ""), again)
                    said.append("%s: msg %s stopped at a %s, %s" % (name, msg, asks, "cancelled" if stuck == "cancelled"
                                                                     else "moved to a new session"))
                continue
            if ln.pop("asks", None) is not None:
                self._put(r, name, ln)
            if not running:
                self._release(r, name, ln, "its worker ended its turn with msg %s still open" % msg, True)
        held = {str(v.get("key")) for v in lanes.values() if v.get("key")}
        rest = {str(k): v for k, v in zip(*([iter(r.cmd("HGETALL", REST) or [])] * 2))}
        for k, v in rest.items():             # a rest a fortnight old is history: the hash does not only grow
            if t - rest_of(v)[2] > 14 * 86400:
                r.cmd("HDEL", REST, k)
        todo = candidates(records, held, rest, t, open_states, parse_at)
        takeable = len(todo)
        waiting, cat, opened = "", None, False
        room = self.room() if self.room is not None else None
        for name, family in self.plan:
            if not todo:
                break
            ln = lanes.setdefault(name, {})
            if ln.get("key"):
                continue
            if room is not None and room <= 0:
                # the door's turns: the last one is the answerer's, so the group is never left behind a full line
                # (bina-claude BINA_CLAUDE_MAX_TURNS; the second reader). Not a capacity rule — the door's own limit
                said.append("the door's turns are full (one is kept for the group's answerer)")
                break
            sid = self._session_ready(r, name, ln, t)
            if sid is None:
                continue
            if not sid and opened:
                continue                      # one new session per window: a start can take the door 240 s
            rec = todo[0]
            key = "%s:%s" % (rec.get("chat_id"), rec.get("message_id"))
            marker = "lane-" + uuid.uuid4().hex[:12]
            text = brief(name, family, rec, chat, t, parse_at, marker)
            if sid and self.send is not None:
                try:
                    self.send(sid, text)
                except ConnectionError as e:  # the door does not take it there: a new session below
                    self.log("lane %s: its session %s did not take msg %s (%s) — a new one" %
                             (name, sid, rec.get("message_id"), str(e)[:80]))
                    sid = ""
            else:
                sid = ""
            if not sid:
                mb = self.mem()
                if 0 <= mb < self.min_mb:
                    waiting = "%d request(s) wait for memory: %d MB available, a new lane session needs %d" % (
                        len(todo), mb, self.min_mb)
                    break
                if cat is None:
                    try:
                        cat = self.catalog() or []
                    except Exception:         # noqa: BLE001 — no catalog: the app's own model, never no lane
                        cat = []
                settings = {k: v for k, v in (("model", model_of(family, cat)), ("mode", self.mode)) if v}
                opened = True
                try:
                    sid = self.start(text, settings, marker)
                except Exception as e:        # noqa: BLE001 — a door that refused: the next window tries again
                    said.append("%s not started (%s)" % (name, str(e)[:120]))
                    break
                ln["model"] = settings.get("model") or family
            todo.pop(0)
            if room is not None:
                room -= 1
            ln.update({"session": sid, "key": key, "at": t, "marker": marker})
            ln.pop("freed", None)
            ln.pop("started", None)
            ln.pop("asks", None)              # a prompt of the last request's is not this one's clock
            self._put(r, name, ln)
            said.append("%s → msg %s (%s)" % (name, rec.get("message_id"), sid))
        busy = [v for v in lanes.values() if v.get("key")]
        self.last = {"lanes": len(self.plan), "busy": len(busy), "waiting": waiting, "takeable": takeable,
                     "carrying": sorted(str(v.get("key")).split(":")[-1] for v in busy),
                     "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))}
        if waiting:
            said.append(waiting)
        return "lanes %d/%d busy%s" % (len(busy), len(self.plan), (": " + "; ".join(said)) if said else "")
