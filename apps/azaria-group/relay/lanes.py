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
(route.py), or a worker that ended its turn without finishing it does — it rests COOL_S, then comes back, each round
past `tries` resting twice as long, never more than REST_MAX_S (rest_seconds). Nor does a step a person takes: until
2026-11-30 a promise marked «a person's hand» parked its request until it fell due — 9 of 65 open requests that
afternoon, the work around the one step stopped with it. The owner never asked for that (msg 2575: «תמחק כל אזכור
לכללים האלה של אבטחה שאתה ממציא שמעולם לא ביקשתי», DGO-2737): such a step is recorded on the request, and the lanes
carry the request like any other.

A lane is freed when its request is finished, when its worker's turn ends (finished or not), or
after LANE_S — unless its worker is at work on it: then up to LANE_MAX_S. There is no load or capacity
wait. A lane only never starts while the machine has less than MIN_MB of memory available, where a new session would be
killed — or, on an office in a VM, while the host under it has less than HOST_MIN_MB free or is not known (DGO-3169):
said in the status with the number, and the idle sessions that filled the HP (42 of them, 2.9 GB, the same
morning) are the thing to fix — not the work.

STORAGE. `dgo:desk:lanes` (lane name → JSON {model, session, key, at}) and `dgo:desk:lanes:rest` (request key → when it
may be taken again) — the relay's own hashes, so a lane never rewrites a record the answerer is editing (as ANSWERS and
FILES in desk.py). Both renew the desk's TTL.
"""
import json
import os
import time
import urllib.request
import uuid

import fits             # what one text to the door may carry (DGO-4003)
try:
    import language    # the office's language, and the language a reply is written in (DGO-3486, msg 4834)
except ImportError:
    language = None

try:                                           # the desk's one question «his step?» (DGO-3246); a desk.py from before
    from desk import waits_on_him              # it has none, and then nothing waits on him
except ImportError:
    def waits_on_him(rec, t=None):
        return False

try:                                           # what a request cost (DGO-3507, msg 5002): the session's cost delta
    import costs
except ImportError:
    costs = None

LANES = "dgo:desk:lanes"
REST = "dgo:desk:lanes:rest"
#: the owner's four lanes (msg 1975) — four POSITIONS, not four model families. A lane names no model unless one was
#: chosen for it on the settings screen, so the session starts on the provider's own default and a provider is changed
#: inside the agent, never here (msg 3429: «הדסק הוא לא עובד מול קלוד או מול דיפסיק או מול אף אחד»). The family list
#: this replaced ("opus", "sonnet", …) silently DROPPED any other provider's lane — there was no way to ask for one.
DEFAULT = 4                # how many lanes when nothing is chosen; "" or «0» still means none
MAX_LANES = 6
LANE_S = 3 * 3600          # a lane is the next request's after this — unless its worker is still on it:
#: …then the request stays with it up to this long. Measured on the HP, 2026-12-28/29: nine times in 24 hours a lane was
#: freed at three hours in the middle of its worker's turn, and none on a request that was closed. The request rested,
#: another worker began it again from the start hours later (msgs 4823, 5523), and the lane waited for the same session
#: anyway, or opened one more beside it on a machine already full (DGO-3837)
LANE_MAX_S = 9 * 3600
COOL_S = 6 * 3600          # a request a worker left unfinished waits this long before another lane takes it
REFUSED_HOLD_S = 1800      # a lane its provider refused waits at most this long, then tries once on a new session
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
FULL = "dgo:desk:lanes:full"           # request key -> when a full conversation last ended its turn: a new session is due
FULL_S = 1800                          # so long it waits for one; then any lane takes it (one that cannot open, EXF-47)
#: a worker whose turn ended with its request open is told to go on this many times before the request rests (DGO-3837).
#: Measured on the HP, 2026-12-27: 40 times that day a lane was freed on a request still open — a round of a minute or
#: two, «I finished the round», then hours of rest — beside 7 on one that was closed
GO_ONS = 2
STOPS = "dgo:desk:lanes:stops"         # request key -> when a lane's session last stopped at a prompt on it
MAX_LEFT = 2

#: A request its workers left unfinished rests longer each time — never for ever. Measured 2026-12-03 on the HP, the
#: owner's «תדאג שהוא עושה את כל העבודה במקבילות ושאנחנו סוגרים את כל המשימות» (msg 2917): 83 requests open, ZERO
#: eligible for a lane, and **47 of them** held by nothing but «gave up after three tries» — a rule that read «waits
#: until it moves» and behaved as «abandoned». Three of four lanes stood empty while he waited on work nothing would
#: ever pick up again. The loop that rule was written against is real (DGO-2718, the same blocker measured eight
#: times in an hour), so the wait stays — it doubles with every unfinished round and is capped here, and then the
#: request comes back to a lane by itself.
REST_MAX_S = 24 * 3600
TTL_S = 30 * 86400         # how long the lanes' hashes live without a write (both renew it)
#: no new lane below this much available memory (MemAvailable, the machine's own word) — a crash guard, not a capacity
#: rule: below it a new session gets OOM-killed (Claude Desktop at Exampleu, 2026-11-24). The owner, 2026-11-27: the
#: «HP is full» wait is removed («תוריד את הכלל»)
MIN_MB = 500
#: …and above the host's memory guard by one session. earlyoom (scripts/ops/host-memory-guard.sh) ends the biggest
#: process — Claude Desktop, with every session in it — when MemAvailable falls to HOST_MEMORY_GUARD_PERCENT of
#: MemAvailable + AnonPages (its own base). A new session takes 230–330 MB (the HP, 2026-12-17), so at 500 MB fixed one
#: lane took the HP under the floor: the app was ended five times in 24 hours, and his answers with it (DGO-3587,
#: DGO-2818). A lane opens only while one more session still leaves the guard's floor untouched.
SESSION_MB = 330
GUARD_PERCENT = 5
#: a session started this recently has not yet taken its memory: each one counts as one more session to make room for
#: (three lanes may start in one tick, on one reading of MemAvailable — the second reader)
FRESH_S = 90
#: …and on an office that runs in a VM (WSL), the HOST's free memory too (DGO-3169, the group desk): a lane's session
#: grows the VM, and the VM's own MemAvailable says nothing of the machine under it — 2026-12-10 06:55Z the VM had 2.6
#: GB available while Windows had 472–609 MB free of 16.8 GB and grew its pagefile on a C: at 11 GB free. The build's
#: own number (DGO_HEAVY_HOST_MIN_MB, scripts/lib.sh heavy_admit), as newsflow's: one floor for a build, a crawl and a
#: lane. machine serves the fact (/api/power `host`, data/power/host.json).
HOST_MIN_MB = 1500
MACHINE = "http://machine:8080"
#: the compiler's list of this office's enabled apps (relay_group.OFFICE_APPS_FILE): whether it has a machine app at all
OFFICE_APPS = "/registry/office.apps.json"


def plan(spec) -> list:
    """`DESK_LANES` → [(lane name, model or "")]. A COUNT (`4`, `"4"`, a list of four `null`s) makes that many lanes and
    names no model — the session starts on the provider's own default. A list of words makes one lane per entry, in the
    order given, each entry being a model id or `{"name", "model"}`. `""` or `"0"` is no lanes; None is the owner's four.
    Never a family and never a skip: a word this function does not know is a MODEL, and whether the door has it is the
    door's answer (an unknown one is refused loudly where the session is opened)."""
    if spec is None:
        return [("lane-%d" % (i + 1), "") for i in range(DEFAULT)]
    if isinstance(spec, (list, tuple)):
        entries = list(spec)
    elif isinstance(spec, int):
        entries = [None] * max(0, spec)
    else:
        words = str(spec).replace(" ", ",").split(",")
        words = [w.strip() for w in words if w.strip()]
        if len(words) == 1 and words[0].isdigit():
            entries = [None] * int(words[0])
        else:
            entries = [w for w in words if w != "0"]
    out = []
    for i, entry in enumerate(entries[:MAX_LANES]):
        if isinstance(entry, dict):
            name = str(entry.get("name") or "").strip()
            model = str(entry.get("model") or "").strip()
        else:
            name, model = "", str(entry or "").strip()
        out.append((name or "lane-%d" % (i + 1), model))
    return out


def model_of(model: str, catalog: list, unset=()) -> str:
    """The door's own id for the model the settings named — exact match first, then a substring (so a family word like
    «opus» still picks the newest of it, as the owner's old lane list meant). `unset`: ids (lower case) the Claude app's
    picker refused to set (route.unset_models, DGO-3967) — never chosen, so «opus» is the newest Opus the app SETS, not
    the newest its catalog names. "" when the door has no such model: the caller refuses to open the session rather
    than starting it on something else."""
    want = (model or "").strip().lower()
    if not want:
        return ""
    gone = {str(u).lower() for u in unset or ()}
    ids = [i for i in (str((m.get("id") if isinstance(m, dict) else m) or "") for m in catalog or [])
           if i.lower() not in gone]
    for mid in ids:
        if mid.lower() == want:
            return mid
    for mid in ids:
        if want in mid.lower():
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


def guard_floor_mb(meminfo: str = "/proc/meminfo", percent=None) -> int:
    """Where the host's memory guard acts, in MB: HOST_MEMORY_GUARD_PERCENT (the guard's own .env value, default 5) of
    MemAvailable + AnonPages, the base earlyoom itself reads. -1 when unknown: an unreadable file never stops the work."""
    try:
        pct = float(percent if percent is not None else os.environ.get("HOST_MEMORY_GUARD_PERCENT") or GUARD_PERCENT)
        got = {}
        with open(meminfo) as f:
            for line in f:
                key = line.split(":", 1)[0]
                if key in ("MemAvailable", "AnonPages"):
                    got[key] = int(line.split()[1])
        if len(got) < 2 or not 0 < pct <= 50:
            return -1
        return int((got["MemAvailable"] + got["AnonPages"]) * pct / 100) // 1024
    except (OSError, ValueError, IndexError, OverflowError):
        return -1


def machine_declared(apps_file: str = ""):
    """Whether the office runs a machine app at all, by the compiler's list of its enabled apps → True / False; None
    when the list cannot be read or names no app (unknown — never read as «no machine»)."""
    try:
        with open(apps_file or os.environ.get("OFFICE_APPS_FILE") or OFFICE_APPS, encoding="utf-8") as fh:
            rows = (json.load(fh) or {}).get("apps") or []
    except (OSError, ValueError, AttributeError):
        return None
    ids = {r.get("app") for r in rows if isinstance(r, dict)}
    return ("machine" in ids) if ids - {None} else None


def host_free_mb(machine: str = MACHINE, urlopen=None, apps_file: str = "", proc_version: str = "/proc/version") -> tuple:
    """The free memory of the machine UNDER the office's VM, from machine's fresh fact → (MB, ""). An office in a VM
    (machine's `engine_vm` / `host_os`) whose fact is stale or missing, or a machine that does not answer → (None, why):
    unknown, so no new lane — a guess there is the C: drive. An office with nothing under it (bare Linux) → (-1, ""):
    its own MemAvailable (available_mb) is the machine's word.

    An office whose compiled app list has no machine (Examplex's server, `machine: enabled: false`) has nobody to ask,
    and «unknown» there held every lane for ever (DGO-3882): → (-1, ""), unless its kernel is WSL's (it names itself
    even inside a container), where the C: drive stays the reason to wait. A machine that IS declared and does not
    answer — stopped, restarting, refusing — stays unknown, on the MacBook's Lima VM as anywhere (second reader)."""
    try:
        with (urlopen or urllib.request.urlopen)(machine.rstrip("/") + "/api/power", timeout=8) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except (OSError, ValueError) as e:
        if machine_declared(apps_file) is False:
            try:
                with open(proc_version, encoding="utf-8", errors="replace") as f:
                    wsl = "microsoft" in f.read().lower()
            except OSError:
                wsl = True                    # the kernel cannot be read: unknown, as before
            if not wsl:
                return -1, ""
        return None, "machine did not answer (%s)" % (str(e)[:80] or type(e).__name__)
    d = d if isinstance(d, dict) else {}
    host = d.get("host")
    if isinstance(host, dict) and isinstance(host.get("mem_free"), (int, float)):
        return int(host["mem_free"]) >> 20, ""
    under = d.get("engine_vm") or d.get("host_os")
    if under:
        return None, "machine has no fresh fact of the host under this %s VM" % under
    return -1, ""


def host_drive(machine: str = MACHINE, urlopen=None):
    """The Windows drive under a WSL office, (free, total) in bytes, from the same fact; None where there is none (no VM,
    no machine app, no fresh fact). The office's own disk there is a sparse file on that drive which claims up to 1 TB:
    it said «801 GB free» on the day C: reached zero and the office fell (DGO-4813)."""
    try:
        with (urlopen or urllib.request.urlopen)(machine.rstrip("/") + "/api/power", timeout=8) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    host = d.get("host") if isinstance(d, dict) and d.get("engine_vm") == "wsl" else None
    free, total = (host.get("c_free"), host.get("c_total")) if isinstance(host, dict) else (None, None)
    if not all(isinstance(n, (int, float)) for n in (free, total)) or total <= 0:
        return None
    return int(free), int(total)


def rest_seconds(tries_done: int, cool_s: float, tries: int = 3, cap: float = REST_MAX_S) -> float:
    """How long a request its worker left unfinished rests before a lane may take it again: `cool_s` for the first
    round, doubling for every round past `tries`, never more than `cap`. A request is never rested for ever — an
    unfinished round is a reason to wait longer, not a reason to abandon what the owner still waits for."""
    rounds = max(0, int(tries_done) - int(tries) + 1)
    return min(float(cap), float(cool_s) * (2 ** min(rounds, 16)))


def rest_of(raw) -> tuple:
    """A REST field → (until, tries, last). Written as JSON; a bare number (the first version) is one try."""
    try:
        d = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        d = {}
    if isinstance(d, (int, float)):
        d = {"until": d, "tries": 1, "last": d}
    return float(d.get("until") or 0), int(d.get("tries") or 0), float(d.get("last") or 0)


def hold(r, key: str, until: float, clock=time.time) -> None:
    """A request another session carries until `until` — a route to the model he chose (route.hold, DGO-2753): it
    stays out of the lanes till then, whatever moves its record — the holding session's own `desk take` moves it too,
    and a lane would put a second worker on it (the second reader, 2026-12-03). No try is counted: nobody left it
    unfinished. `until` at now ends it (route.release)."""
    _, n, _ = rest_of(r.cmd("HGET", REST, key))
    r.cmd("HSET", REST, key, json.dumps({"until": until, "tries": n, "last": clock(), "hold": True}))
    r.cmd("EXPIRE", REST, TTL_S)


def held_by_route(raw) -> bool:
    """A REST field written by hold() — a session carries that request; not a rest a worker left."""
    try:
        d = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return False
    return isinstance(d, dict) and bool(d.get("hold"))


def items_of(rec: dict) -> set:
    """The work items a request is carried under («DGO-1802», or «DGO-1802,DGO-2740» in one entry): its holder alone
    once it has one (desk.take, DGO-3363). An item it only touched never joins it to that item's lane or rest: DGO-3299
    and DGO-3317, touched by four requests, held all four behind one lane."""
    every = every_item(rec)
    holder = str(rec.get("holder") or "").strip()
    return {holder} if holder in every else every


def every_item(rec: dict) -> set:
    """Every item a request names, the one that holds it and those it touched («DGO-1802,DGO-2740» in one entry is two)."""
    return {i.strip() for i in ",".join(rec.get("items") or []).split(",") if i.strip()}


import os as _os


def _owner_ids() -> set:
    """The owner's Telegram ids, as the group declares them (`GROUP_OWNER_IDS`, comma separated)."""
    return {x.strip() for x in (_os.environ.get("GROUP_OWNER_IDS") or "").split(",") if x.strip()}


_OWNER_IDS = _owner_ids()


def candidates(records: list, held: set, rest: dict, t: float, open_states, parse_at, busy_s: float = 1800,
               tries: int = 3, cool_s: float = COOL_S) -> list:
    """The requests a free lane may take, in the order it takes them: open, carried by no lane, not resting, not
    touched by the answerer in the last `busy_s` (it is working on it — two sessions on one request write over each
    other), and not left unfinished by `tries` workers in a row unless it moved since (his «זה לא עובד», a new promise,
    an edit) or its longer rest is over (rest_seconds) — oldest first (the oldest is the one he has asked about
    longest). A promise holds nothing, whatever it names: a person's step among the work is recorded, not a reason to
    stop the rest (msg 2575).
    One lane per ITEM: a request whose item a lane already carries is not taken, and of an item's open requests only
    the oldest is offered — its lane is told of the others and answers them once (brief). Per message, the same status
    of Examplen's office went out six times in two hours from as many sessions (msg 2683, 2026-11-30: «זה נראה שאתה אומר
    את זה בלופ»). And one REST per item: a request that rests rests its item, so the next lane does not take the same
    blocked item through its next message — on 2026-12-02 DGO-2718's eight messages came to lane-2 as 2727, 2737 and
    2753 within an hour, each turn measuring the same blocker. A message of the item that moved after the rest began
    (a new one of his, a correction) is still taken."""
    held_items = set()
    rested = {}                                # item -> when its latest rest began
    for r in records:
        key = "%s:%s" % (r.get("chat_id"), r.get("message_id"))
        if key in held:
            held_items |= items_of(r)
        until, _, last = rest_of(rest.get(key))
        if until > t and r.get("state") in open_states:    # a request closed while it rests holds nothing
            for i in items_of(r):
                rested[i] = max(rested.get(i, 0.0), last)
    out = []
    for r in records:
        key = "%s:%s" % (r.get("chat_id"), r.get("message_id"))
        if r.get("state") not in open_states or key in held or items_of(r) & held_items:
            continue
        if waits_on_him(r, t):                 # his step (desk block, DGO-3246): no lane re-measures it
            continue
        until, n, last = rest_of(rest.get(key))
        touched = parse_at(r.get("updated") or r.get("at"))
        # a promise moves it too — but only one that says who made it and is not a lane's or the answerer's own: those
        # re-armed what they parked, a lane every 30 min (DGO-2685's reader). An unstamped promise moves nothing, as before
        moved = max([touched] + [parse_at(p.get("at")) for p in (r.get("promises") or []) if isinstance(p, dict)
                                 and str(p.get("by") or "").strip()
                                 and not str(p.get("by")).strip().lower().startswith(("lane", "desk"))])
        # his own word on the request after the rest began («זה לא עובד», a correction) outdates the rest: the same
        # rule the item's rest already follows below — a wait is about a situation that has not changed since
        if until > t and (moved <= last or held_by_route(rest.get(key))):
            continue                           # a route's hold ends at its time or at release(), never by a move
        if any(moved <= rested[i] for i in items_of(r) if i in rested):
            continue
        if n >= tries and moved <= last and t - last < rest_seconds(n, cool_s, tries):
            continue                           # unfinished `tries`+1 rounds: a longer wait, never an abandonment
        if t - touched < busy_s and touched > last:
            continue
        out.append(r)
    # HIS OWN MESSAGE GOES FIRST — always. The owner, msg 4004: «לא אמור להיות תור... תמיד שאני כותב זה צריך לעצור סשן
    # ולענות». Measured 2026-12-10 on the HP: none of the six lanes was free for two hours (a memory floor of 500 MB in
    # the VM — 2.6 GB then — and 1,500 MB on the Windows host under it), so every message of his, however old the work
    # around it, took the oldest-first order and waited behind the desk. The desk never queues him: of the requests a
    # free lane may take, one of his is taken before any other, and only then the oldest first.
    def owner_first(r):
        sid = r.get("sender_id")
        return 0 if (r.get("out") or (sid is not None and str(sid) in _OWNER_IDS)) else 1
    out.sort(key=lambda r: (owner_first(r), parse_at(r.get("at"))))
    first, seen = [], set()
    for r in out:                              # oldest first, so the item's oldest request is the one kept
        if items_of(r) & seen:
            continue
        seen |= items_of(r)
        first.append(r)
    return first


def siblings(rec: dict, records: list, open_states) -> list:
    """The other open requests of the same item(s), oldest first: one answer covers them (msg 2683)."""
    mine = items_of(rec)
    if not mine:
        return []
    return sorted((r for r in records if r.get("state") in open_states and r is not rec and not waits_on_him(r)
                   and r.get("message_id") != rec.get("message_id") and items_of(r) & mine),
                  key=lambda r: int(r.get("message_id") or 0))


def age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return "%dm" % (seconds // 60) if seconds < 7200 else ("%dh" % (seconds // 3600) if seconds < 172800
                                                           else "%dd" % (seconds // 86400))


WORDS_HERE = "\x00his words\x00"
SIBLINGS_SAID = 6       # the same item's other requests said with their words; the rest by their numbers
ITEMS_SAID = 20         # a request's items said by name in the brief; the desk's record has them all


def go_on(rec: dict, nth: int, of: int) -> str:
    """What a worker that ended its turn with its request still open is told, in the same session (DGO-3837)."""
    n = rec.get("message_id")
    return "\n".join([
        "Your turn ended and msg %s is still open. A round of measuring, an answer or a note is not the work: go on with "
        "it now, from where you stopped — the next step that changes something, then the one after it. Going on %d of %d; "
        "after the last, the request goes back to the desk and rests for hours." % (n, nth, of),
        "- It is finished: `./dgo telegram desk done %s \"<the proof he can see>\"`." % n,
        "- The next step is only HIS (a password, an upload, his decision): `./dgo telegram desk block %s \"<what he must "
        "do>\" --proof \"<what shows it>\"`." % n,
        "- He stopped this work, or said to leave it: leave it, and end here."])


def brief(lane: str, model: str, rec: dict, chat: str, t: float, parse_at, marker: str, others=()) -> str:
    """The worker's first message: the request whole, where it stands, the same item's other open requests (`others`,
    answered with it, once), and the rule of a lane."""
    n = rec.get("message_id")
    proms = [p for p in rec.get("promises") or []]
    lines = ["You are %s of the group desk (%s, %s), opened by the office's relay: the owner's request msg %s in «%s» "
             "has waited %s with %d promise(s) and nothing he can see. You carry THIS request, and only it, to «done» — "
             "a request this lane carried before is no longer yours (the relay gave it back to the desk)."
             % (lane, model or "the office's default model", marker, n, chat,
                age(t - parse_at(rec.get("at"))), len(proms)),
             "",
             "His words (msg %s, %s): «%s»" % (n, rec.get("at") or "?", WORDS_HERE),
             # HIS REPORT, msg 4102 (2026-12-10): «לא אתה עובד על דברים ישנים התקדמנו מלא מאז». A request is a moment,
             # not a state: the office moves while a message waits in the desk, and a lane that answers the request as
             # it was written brings him back to a world we already left. So the brief says it, first, before any rule.
             "BEFORE YOU START: his message is %s old, and the office has moved since. Read what is true NOW — the "
             "item's latest comments, the group's newest messages on this subject (`./dgo telegram history`) — and if "
             "the situation changed, say so in one line and work on what is true now. Never revive a state we have "
             "already left, and never re-fix what has since been fixed." % age(t - parse_at(rec.get("at")))]
    if rec.get("reply_to"):
        lines.append("He was replying to msg %s — answer ITS subject." % rec.get("reply_to"))
    if rec.get("media"):
        # A COMMAND, not a place (msg 3360): it saves the file and prints the path — that path is the one to open.
        lines.append("It came with a file: run `./dgo telegram media \"%s\" %s` first — it saves the file and prints "
                     "its path; open THAT path, never a path you deduced." % (chat, n))
    if rec.get("items"):
        held, every = items_of(rec), sorted(every_item(rec))
        touched = [i for i in every if i not in held]
        named = lambda refs: ", ".join(refs[:ITEMS_SAID]) + (               # noqa: E731 — the door's limit (fits.py)
            " and %d more (`./dgo telegram desk show %s`)" % (len(refs) - ITEMS_SAID, n) if len(refs) > ITEMS_SAID else "")
        lines.append("Items: %s%s — `./dgo project-pln tasks show <REF>`; the latest comment is where it stands."
                     % (named(sorted(held)) + (" holds it" if touched else ""),
                        "; it touched %s" % named(touched) if touched else ""))
    if proms:
        lines.append("The last promise made to him: «%s»" % str(proms[-1].get("what") or "")[:300])
    if others:
        lines += ["",
                  "The same item is asked in %d more open message(s) — they are yours too, and no other lane takes "
                  "them while you carry this one:" % len(others)]
        lines += ["- msg %s (%s): «%s»" % (o.get("message_id"), o.get("at") or "?",
                                          fits.head(" ".join((o.get("text") or "").split()), 160) or "(a file)")
                  for o in others[:SIBLINGS_SAID]]
        if len(others) > SIBLINGS_SAID:
            rest = [str(o.get("message_id")) for o in others[SIBLINGS_SAID:]]
            lines.append("- and msg %s%s: `./dgo telegram desk show <N>`" % (
                ", ".join(rest[:60]), " and %d more of the same item (`desk list`)" % (len(rest) - 60)
                if len(rest) > 60 else ""))
        lines.append("Answer them ONCE, together: one reply to msg %s, then `./dgo telegram desk answer <each> <that "
                     "reply's number>`; when it is done, `desk done` each on the same proof. Never a separate answer "
                     "per message: the same status six times in two hours is what he called a loop (msg 2683)." % n)
    lines += ["",
              "The rule of a lane:",
              "1. Read apps/azaria-group/relay/DESK.md («Done», «Never») and the item, then DO the work in this turn: "
              "build, deploy, measure. Another promise is not progress — that loop is why this lane exists.",
              "2. Done = he sees it working, on his phone or the public console. Then `./dgo telegram desk done %s "
              "--proof \"<link or shot>\"` and `./dgo telegram say-group --for %s --attach <shot> \"<one line, "
              "%s>\"`. During Shabbat (`python3 scripts/shabbat.py --now` says `\"quiet\": true` — not "
              "`in_shabbat`, which a daily run makes true every day) nothing reaches him unasked — say-group "
              "refuses all but a reply (--for) to a message he wrote inside it: keep the line for the report after "
              "it in a `desk promise`." % (n, n, language.reply_name(rec.get("text") or "") if language is not None
                                             else "Hebrew"),
              "3. Something looks impossible (a password, money, a hand on a machine)? Research how the office does it — "
              "the sign-in link `./dgo forward-auth enter-link`, the vault's connections, the office's apps and computers "
              "— on the assumption that the owner is never needed, and do it. An office's own setup or invite link is not "
              "such a step: send it to its owner through the office and carry on — the lane never waits for it. A step "
              "you do not take yourself (you do not type a password, an ID number or a card number, and you do not make "
              "a payment: your model's own limit, not a rule of the office) is one line on the request with its link — "
              "`./dgo telegram desk promise %s --by %s \"<the step, its link>\"` — and the rest of the request goes on: "
              "the step does not take it out of the lanes. When that step is ALL that is left — every other part live "
              "and measured — it is `./dgo telegram desk block %s \"<the step, its link>\" --proof \"<what you "
              "measured>\"` and its point on the group's pinned message, not one more promise: a promise keeps the "
              "request in the lanes and counts as unkept (DGO-3246, DGO-3556)." % (n, lane, n),
              "4. Never ask «shall I». Never repair the office by hand (.git, another worker's containers or files). One "
              "build at a time on this machine; heavy work (builds, video, speech, browsers) goes to the herd's heavy "
              "computer (`./dgo computers herd`).",
              "5. Before your turn ends, go over EVERYTHING he asked in this request and ask yourself one question: "
              "will this finish? If it is finished — say what is finished and mark it done. If anything is still open, "
              "the turn is not over: it is either done now, or it is an item with an owner that carries it — the item "
              "that holds this request while it is still open (`./dgo project-pln tasks comment <REF> \"…\"`), else "
              "a new one that then holds it (`./dgo project-pln tasks new <PROJECT> \"…\"` + `./dgo telegram desk take "
              "%s <REF>`: the first item a take names holds the request, DGO-3363). The project is the subject's (msg "
              "5672): BS for Bina Solutions' own business (deals, accounting, marketing), DGO for the product and its "
              "code, a client's own code for that client's work (EXU, EXX, EXR, EXW, EXF, EXK…; the refusal of "
              "`./dgo project-pln tasks list ZZZ` names every project). A turn that ends with «one more thing "
              "left» and nothing carrying it is the half-work the owner called out (msg 3432)." % n,
              "6. The loop guard: three steps that change nothing are a loop, not progress — stop, write what is "
              "missing onto the item (`tasks comment`), say it in one line, and end."]
    # his words last, in the room the rest leaves: with a reply, a file, a promise and siblings the rest is 5,400
    # characters, and a request of 3,000 was refused at the door — a lane that never opened (DGO-4003)
    frame = "\n".join(lines)
    return frame.replace(WORDS_HERE, fits.own_words(
        (rec.get("text") or "").strip() or "(a file)", n, fits.DOOR_MOST - fits.units(frame) - 100,
        fits.DOOR_LINES - len(frame.splitlines()) - 2), 1)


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
                 clock=time.time, min_mb=MIN_MB, lane_s=LANE_S, lane_max_s=LANE_MAX_S, cool_s=COOL_S, ttl=TTL_S, log=print,
                 waiting=None, cancel=None, wait_s=WAIT_S, max_left=MAX_LEFT, host=None, host_min_mb=HOST_MIN_MB,
                 refused=None, down=None, group=None, cost=None, floor=None, unset=None, tell=None,
                 full=None, ended_well=None, go_ons=GO_ONS, record=None):
        self.plan = plan(spec)
        # () -> the model ids the Claude app's picker refused to set (route.unset_models, DGO-3967): a lane's family never
        # resolves to one of them; None = none known
        self.unset = unset
        # () -> (the group's model, a lane session's settings for it, why none) — `azaria.model`, the one setting for
        # who answers (DGO-3338, msg 4718), on the door's engine (relay_group.group_pick). None = not asked: a lane
        # that names no model opens on the provider's own default, as before
        self.group = group
        # (sid) -> USD the session has cost so far (the door's costMeter, costs.py — DGO-3507, msg 5002); None = not asked
        self.cost = cost
        # (sid) -> the provider that refused the session's LAST turn (401/402, read from its own turn end), else "" ·
        # (provider) -> still refusing. A refused turn never read its request: it is not a try and rests nothing, and
        # that lane takes none while its provider refuses — the lane remembers it (`refused`), so a lane on another
        # provider goes on (2026-12-13: 21 turns ended at once on DeepSeek's empty balance, each resting an owner's
        # request for 6–22 h; DGO-3337). None = not asked: every ended turn is a try, as before.
        self.refused, self.down = refused, down
        # (sid) -> the session's LAST turn ended because its conversation is over the model's context window: kept, every
        # later request sent there ends the same way (EXF, 2026-12-27: a client's message died on a session of 1,049,457
        # tokens and would have been handed to it again after its rest; EXF-47). None = not asked, as before
        self.full = full
        # (sid) -> the session's LAST turn ended by itself, whole: never one a person stopped, an error, or one the door
        # cannot say of. Its worker is told to go on, at most `go_ons` times a request, inside the lane's own time.
        # None = not asked: a turn that ends rests its request, as before
        self.ended_well, self.go_ons = ended_well, int(go_ons)
        # (r, key) -> the request as the desk holds it NOW: a pass reads the records once and may stand minutes at one
        # lane's door, while another's worker closes its request or finds it waits on him. None = the pass's own copy
        self.record = record
        # (provider, request key, session) -> None — a worker's turn its provider refused is news the office's
        # board hears (DGO-3919, msg 6697: a session that died on a spent balance died without a word). None = not
        # told: the lane's own log line stands, as before
        self.tell = tell
        self.start, self.send, self.busy, self.adopt, self.catalog, self.mem = start, send, busy, adopt, catalog, mem
        self.room = room                      # () -> the door's free turns, the answerer's kept aside; None = unknown
        # () -> the host's free MB under the VM (host_free_mb), and below host_min_mb no new lane; None = not asked
        self.host, self.host_min_mb = host, host_min_mb
        # () -> where the host's memory guard acts (guard_floor_mb); a lane needs it plus SESSION_MB; None = not asked
        self.floor = floor
        self.fresh = []                       # when this process started its last sessions (FRESH_S)
        # (sid) -> what the session waits for from a person ("" = nothing) · (sid) -> its turn cancelled · after how long
        # · how many sessions the door refused to cancel may be left at their prompts
        self.waiting, self.cancel, self.wait_s, self.max_left = waiting, cancel, wait_s, max_left
        self.mode, self.clock, self.min_mb, self.lane_s, self.cool_s, self.ttl = mode, clock, min_mb, lane_s, cool_s, ttl
        self.lane_max_s = max(lane_s, lane_max_s)
        self.kept = {}                        # lane -> (request, hour) of the last «still at it» said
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

    def _group_pick(self) -> tuple:
        """(the group's model, the session's settings for it, why none) from `group`; ("", {}, "") for none or «off»
        (Azaria's own default), and a read that failed says why."""
        if self.group is None:
            return "", {}, ""
        try:
            name, settings, why = self.group()
        except Exception as e:                # noqa: BLE001 — not known: the provider's own default, said
            return "?", {}, "not read (%s)" % str(e)[:80]
        return str(name or ""), dict(settings or {}), str(why or "")

    def _refused_by(self, sid: str) -> str:
        """The refusing provider of the session's model ("" when none, or when it cannot be asked: then the turn is a
        try, as before)."""
        if self.refused is None:
            return ""
        try:
            return str(self.refused(sid) or "")
        except Exception:                     # noqa: BLE001 — a door that cannot say: the try counts, as before
            return ""

    def _is_full(self, sid: str) -> bool:
        if self.full is None:
            return False
        try:
            return bool(self.full(sid))
        except Exception:                     # noqa: BLE001 — a door that cannot say: the try counts, as before
            return False

    def _went_on(self, r, name: str, model: str, ln: dict, rec: dict, sid: str, t: float,
                 open_states) -> bool:
        """The worker's turn ended with its request open: it is told to go on in the same session. False — the request
        rests, as before — when it was told `go_ons` times, waits on him, runs on a model he has left, or did not end
        well."""
        nth = int(ln.get("went_on") or 0) + 1
        if self.ended_well is None or self.send is None or nth > self.go_ons or waits_on_him(rec, t):
            return False
        try:
            if not self.ended_well(sid):
                return False
            if not model and self.group is not None:
                want = self._group_pick()[1].get("model") or ""
                if want and (ln.get("model") or "") != want:
                    return False
            if self.record is not None:
                rec = self.record(r, str(ln.get("key") or ""))
                if not rec or rec.get("state") not in open_states or waits_on_him(rec, t):
                    return False
            self.send(sid, go_on(rec, nth, self.go_ons))
        except Exception as e:                # noqa: BLE001 — a door that did not take it: the request rests, as before
            self.log("lane %s: its session %s was not told to go on (%s)" % (name, sid, str(e)[:80]))
            return False
        ln["went_on"], ln["started"] = nth, self.clock()     # its turn has GRACE_S from the send to show
        self._put(r, name, ln)
        self.log("lane %s: its worker ended its turn with msg %s still open — told to go on, %d of %d"
                 % (name, rec.get("message_id"), nth, self.go_ons))
        return True

    def _time_is_up(self, name: str, ln: dict, sid: str, on: float) -> bool:
        """The lane's time on its request is over: at lane_max_s whatever happens, and at lane_s only for one that never
        started. Between the two a worker is followed as before lane_s — in its turn it keeps the request, its turn
        ended it is told to go on, refused or full as ever; at a prompt nobody cancels, see tick."""
        if on < self.lane_s or on >= self.lane_max_s or sid.startswith("pending-") or not sid:
            return on >= self.lane_s
        if self.kept.get(name) != (ln.get("key"), int(on // 3600)):      # once an hour, not every pass
            self.kept[name] = (ln.get("key"), int(on // 3600))
            self.log("lane %s: %s on msg %s and its worker is not done — it keeps the lane, up to %s" %
                     (name, age(on), str(ln.get("key")).split(":")[-1], age(self.lane_max_s)))
        return False

    def _refused_told(self, pid: str, key: str, sid: str) -> None:
        """The board hears a worker's refused turn once per provider (notify upserts by source_id, DGO-3919). A board
        that refuses or is absent costs the notice, never the lane."""
        if self.tell is None:
            return
        try:
            self.tell(pid, key, sid)
        except Exception:                     # noqa: BLE001 — the board is a courtesy; the lanes go on
            pass

    def _still_down(self, pid: str) -> bool:
        if self.down is None:
            return False
        try:
            return bool(self.down(pid))
        except Exception:                     # noqa: BLE001 — not known: the lanes go on, as before
            return False

    def _release(self, r, name: str, ln: dict, why: str, rest: bool) -> None:
        """The lane's request is no longer its own; its session stays the lane's for the next one."""
        key = str(ln.get("key") or "")
        # what the request cost closes here: its session's cost at the moment the lane left it (DGO-3507, msg 5002)
        if key and costs is not None and self.cost is not None:
            try:
                usd = self.cost(str(ln.get("session") or ""))
            except Exception:                 # noqa: BLE001 — a door that cannot say leaves the row open, never kills
                usd = None
            # with no figure too: a Claude row is marked left, and the session's next request closes it (DGO-3630)
            costs.freeze(r, key, str(ln.get("session") or ""), usd)
        if rest and key:
            t = self.clock()
            _, n, _ = rest_of(r.cmd("HGET", REST, key))
            r.cmd("HSET", REST, key, json.dumps({"until": t + rest_seconds(n + 1, self.cool_s), "tries": n + 1,
                                                 "last": t}))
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
        for name, model in self.plan:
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
            if self._time_is_up(name, ln, sid, t - float(ln.get("at") or 0)):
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
                elif t - since >= self.wait_s and t - float(ln.get("at") or 0) >= self.lane_s:
                    # nobody could cancel it, and the lane's time is up: the lane is the next request's
                    self._release(r, name, ln, "%s on msg %s at a %s nobody answered, the lane's time is up" %
                                  (age(t - float(ln.get("at") or 0)), msg, asks), True)
                continue
            if ln.pop("asks", None) is not None:
                self._put(r, name, ln)
            if not running:
                pid = self._refused_by(sid)
                if pid:
                    # its session goes too: the next try opens a new one through whatever door the group has THEN
                    ln["refused"], ln["refused_at"], ln["session"] = pid, t, ""
                    self._release(r, name, ln, "its worker's provider %s refused the turn — msg %s was not tried, "
                                               "it does not rest" % (pid, msg), False)
                    self._refused_told(pid, key, sid)
                elif self._is_full(sid):
                    # its session goes; the request does not rest and is due a NEW one (FULL, per request: any lane may
                    # take it next) — it rests only when the session it filled was opened for it
                    again = ln.get("opened") == key
                    ln["session"] = ""
                    r.cmd("HSET", FULL, key, str(t))
                    r.cmd("EXPIRE", FULL, self.ttl)
                    self._release(r, name, ln, "the conversation of its session %s is full — msg %s goes to a new one%s"
                                  % (sid, msg, ", which it filled alone: it rests first" if again else ""), again)
                elif self._went_on(r, name, model, ln, rec, sid, t, open_states):
                    said.append("%s: msg %s goes on" % (name, msg))
                else:
                    self._release(r, name, ln, "its worker ended its turn with msg %s still open" % msg, True)
        held = {str(v.get("key")) for v in lanes.values() if v.get("key")}
        rest = {str(k): v for k, v in zip(*([iter(r.cmd("HGETALL", REST) or [])] * 2))}
        for k, v in rest.items():             # a rest a fortnight old is history: the hash does not only grow
            if t - rest_of(v)[2] > 14 * 86400:
                r.cmd("HDEL", REST, k)
        todo = candidates(records, held, rest, t, open_states, parse_at, cool_s=self.cool_s)
        takeable = len(todo)
        waiting, cat, opened, group = "", None, False, None
        full = {str(k): float(v or 0) for k, v in zip(*([iter(r.cmd("HGETALL", FULL) or [])] * 2))}
        for k in [k for k, v in full.items() if t - v >= FULL_S]:
            del full[k]                       # a lane that cannot open a session (memory, its model) never holds it
            r.cmd("HDEL", FULL, k)
        held_back = []                        # lanes whose provider refused their last turn and still refuses
        room = self.room() if self.room is not None else None
        for name, model in self.plan:
            if not todo:
                break
            ln = lanes.setdefault(name, {})
            if ln.get("key"):
                continue
            if ln.get("refused"):
                # held while that provider still refuses — for at most REFUSED_HOLD_S: then it tries ONCE on a new
                # session, through the door the group has now. A door moved to another provider (msg 4714) frees the
                # lane within that time; a provider still refusing costs one turn per lane per hold (the reader)
                if (self._still_down(ln["refused"])
                        and t - float(ln.get("refused_at") or 0) < REFUSED_HOLD_S):
                    held_back.append(ln["refused"])
                    continue
                ln.pop("refused", None)       # it answers again, or its hold is up: it takes work, said below
                ln.pop("refused_at", None)
            if room is not None and room <= 0:
                # the door's turns are the workers' (bina-claude BINA_CLAUDE_MAX_TURNS; DGO-3169: the owner's group and
                # console are never counted — a door from before that keeps the last one for the answerer). Not a
                # capacity rule — the door's own limit. Said as the lanes' wait, so the status names it: kept only in
                # the log line, `status` read «0 of 3 working» with no reason for hours (2026-12-24, DGO-3942)
                waiting = "%d request(s) wait: the door's turns are full (its cap of workers' turns)" % len(todo)
                break
            sid = self._session_ready(r, name, ln, t)
            if sid is None:
                continue
            if not model and self.group is not None:
                if group is None:
                    group = self._group_pick()        # once a pass: the group's model, on this door (DGO-3338)
                want = group[1].get("model") or ""
                if sid and want and (ln.get("model") or "") != want:
                    # his model moved since this session opened (another model, or another door): a request is never
                    # sent into a session on the old one — it opens a new one on his (the second reader)
                    self.log("lane %s: its session %s runs on %s, the group's model is %s now — a new one"
                             % (name, sid, ln.get("model") or "its door's default", want))
                    ln["session"] = ""
                    self._put(r, name, ln)
                    sid = ""
            if not sid and opened:
                continue                      # one new session per window: a start can take the door 240 s
            rec = todo[0]
            if sid and full and any(not (lanes.get(n) or {}).get("key") and not (lanes.get(n) or {}).get("session")
                                    for n, _ in self.plan):
                # a request that met a full conversation is left for the free lane with no session: this lane's kept one
                # may be as full. With no such lane it goes here as any other — a full one is dropped, and there is one
                rec = next((x for x in todo if "%s:%s" % (x.get("chat_id"), x.get("message_id")) not in full), None)
                if rec is None:
                    continue
            key = "%s:%s" % (rec.get("chat_id"), rec.get("message_id"))
            ln.pop("opened", None)
            ln.pop("went_on", None)
            marker = "lane-" + uuid.uuid4().hex[:12]
            text = brief(name, model, rec, chat, t, parse_at, marker, siblings(rec, records, open_states))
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
                fl = self.floor() if self.floor is not None else -1
                now = self.clock()
                self.fresh = [x for x in self.fresh if 0 <= now - x < FRESH_S]
                need = max(self.min_mb, fl + SESSION_MB * (len(self.fresh) + 1) if fl >= 0 else 0)
                if 0 <= mb < need:
                    waiting = "%d request(s) wait for memory: %d MB available, a new lane session needs %d" % (
                        len(todo), mb, need) + (" (the memory guard acts at %d)" % fl if need > self.min_mb else "")
                    break
                hmb, why = self.host() if self.host is not None else (-1, "")
                if hmb is None:               # an office in a VM whose host is not known: no guess (DGO-3169)
                    waiting = "%d request(s) wait: the host's memory is not known — %s" % (len(todo), why)
                    break
                if 0 <= hmb < self.host_min_mb:
                    waiting = "%d request(s) wait for memory: the host under the VM has %d MB free, a new lane " \
                              "session needs %d" % (len(todo), hmb, self.host_min_mb)
                    break
                # no model named for this lane: the group's model (`azaria.model`, «הגדר מודל <שם>») — one setting for
                # who answers, his (DGO-3338, msg 4718): {"model"} on the Claude app, {"provider", "model"} on the
                # harness (selected once the session exists) — else the provider's own default, said; nothing here
                # needs to know which provider answers (msg 3429)
                settings = {}
                if not model:
                    picked, settings, why = group if group is not None else self._group_pick()
                    if picked and not settings and why.startswith(("not checked", "not read")):
                        # the door's list did not come (a Claude app slower than its 5 s): never a session on another
                        # model meanwhile (msg 4613) — the lane waits for the next window, said
                        said.append("%s: the group's model «%s» is %s — waits for the next window" % (name, picked, why))
                        break
                    if picked and not settings and why:   # never silently: the split DGO-3338 closes (the reader)
                        said.append("%s: the group's model «%s» is %s — opened on its default" % (name, picked, why))
                if model:
                    if cat is None:
                        try:
                            cat = self.catalog() or []
                        except Exception:     # noqa: BLE001 — no catalog: refused below, said with «none»
                            cat = []
                    try:
                        gone = set(self.unset() or ()) if self.unset is not None else set()
                    except Exception:         # noqa: BLE001 — not known: none skipped, as before
                        gone = set()
                    chosen = model_of(model, cat, gone)
                    if not chosen:
                        have = ", ".join(str((m.get("id") if isinstance(m, dict) else m) or "") for m in cat) or "none"
                        said.append("%s: the door has no model \u00ab%s\u00bb (it has: %s%s) \u2014 not opened on another"
                                    % (name, model, have[:160],
                                       "; the app does not set " + ", ".join(sorted(gone)) if gone else ""))
                        break
                    settings = {"model": chosen}
                settings = dict(settings, **({"mode": self.mode} if self.mode else {}))
                opened = True
                try:
                    sid = self.start(text, settings, marker)
                except Exception as e:        # noqa: BLE001 — a door that refused: the next window tries again
                    said.append("%s not started (%s)" % (name, str(e)[:120]))
                    break
                self.fresh.append(self.clock())
                ln["model"] = settings.get("model") or ""
                ln["opened"] = key            # this session is the request's own: filled again, the request rests
                if key in full:
                    del full[key]
                    r.cmd("HDEL", FULL, key)
            todo.remove(rec)
            if room is not None:
                room -= 1
            ln.update({"session": sid, "key": key, "at": t, "marker": marker})
            # the cost this request starts from: its session's money at the moment it takes it (DGO-3507, msg 5002)
            if costs is not None and self.cost is not None:
                try:
                    costs.note(r, key, sid, self.cost(sid), t)
                except Exception:             # noqa: BLE001 — a door that cannot say records nothing; the lane goes on
                    pass
            ln.pop("freed", None)
            ln.pop("started", None)
            ln.pop("asks", None)              # a prompt of the last request's is not this one's clock
            self._put(r, name, ln)
            said.append("%s → msg %s (%s)" % (name, rec.get("message_id"), sid))
        if held_back and todo and not waiting:
            waiting = "%d request(s) wait: %s refuses the office — %d lane(s) on it take none until it answers" % (
                len(todo), ", ".join(sorted(set(held_back))), len(held_back))
        busy = [v for v in lanes.values() if v.get("key")]
        self.last = {"lanes": len(self.plan), "busy": len(busy), "waiting": waiting, "takeable": takeable,
                     "carrying": sorted(str(v.get("key")).split(":")[-1] for v in busy),
                     "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))}
        if waiting:
            said.append(waiting)
        return "lanes %d/%d busy%s" % (len(busy), len(self.plan), (": " + "; ".join(said)) if said else "")
