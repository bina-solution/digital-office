#: tasks — read and move work items in this office's Plane, from the CLI
#
# tasks list [--project DGO] [--mine|--assignee <name>] [--state unstarted|started|completed] [--json [--no-modules]]
#            [--whole]
#                                        # --no-modules: no `module` (each module's list is one request: ~205 on DGO)
#                                        # --whole: read every item now, not only what changed (see ITEMS_DIR)
# tasks show DGO-12 [--body] [--comments]   # …with --body also the item's description, as text; --comments its comments
# tasks start DGO-12            # → the state in group `started`
# tasks done DGO-12 [--comment "what was done, where, and the proof"]
# tasks comment DGO-12 "…"
# tasks take DGO-12             # assign it to me (the account behind the chosen token)
# tasks attach DGO-12 <file> [<file>…]   # the files a request came with, on its work item
# tasks label MEET-15 נותח[,<label>…]    # add labels by name; one the project lacks is created
# tasks unlabel DGO-12 נותח[,<label>…]    # take off exactly the labels named
# tasks link MEET-15 DGO-1003 EXF-2 …    # related both ways, across projects (Plane's `relates_to`)
# tasks new DGO "name" [--comment "description" | --comment @file] [--priority urgent|high|medium|low|none]
#           [--module "<module name>"] [--due 2027-01-15]
#                                        # a new work item; --comment is its description (the request's words);
#                                        # --module puts it in an EXISTING module of the project as it is made
# tasks module DGO-12 <module name>      # an item already made into an existing module of its project
# tasks edit DGO-12 [--name "…"] [--priority p] [--due YYYY-MM-DD|none] [--comment "new description" | --comment @file]
#                                        # --due: the day it is due, which «יומן» shows (DGO-4175); `none` takes it off
#                                        # the old description is kept first, as a comment on the item
# tasks rm DGO-12 --comment "why"        # NEVER deletes: the item moves to the project's cancelled state with
#                                        # the reason as a comment; `tasks start` brings it back
# tasks park DGO-12 --comment "why"      # out of «started», back to the queue (unstarted, else backlog), with the
#                                        # reason first; never cancelled, `tasks start` brings it back
# …`tasks item new|edit|rm …` is the same (the noun of `dgo <app> <noun> <verb>`, DGO-1252)
# tasks batch @actions.jsonl             # many of the verbs above in ONE run: one JSON object per line,
#                                        # {"verb","ref","comment"?,"words"?[]} — the project is paged once
# …any of the above with `--as <slug>` to act as that office agent (its own vault account + token)
#
# A READ THAT IS SLOW SAYS SO, AND GIVES UP. DGO alone is ~N items and the office's Plane answers a
# page of `issues/?expand=…` in 3–11 s, so `tasks list` could be minutes of silence — indistinguishable
# from a stuck process. From PLANE_PROGRESS_AFTER seconds (default 3) a read prints one progress line to
# STDERR every few seconds (page n, items, seconds — never to stdout: `--json` is a contract), and at
# PLANE_READ_DEADLINE seconds (default 120, 0 = none) it STOPS with a non-zero exit that names the
# address it was asking, how far it got, and how to ask for less. PLANE_PER_PAGE (default 200) is the
# page size it asks Plane for — 50 was four times the round trips for the same rows.
#
# ON AN OFFICE THAT DOES NOT RUN PLANE, the same verbs reach the one that does — through the link and
# with NO key at all: `where.sh` points the run at that office's door, and the door signs the request
# in as the identity its office declared for this one (DGO-545). `--as` is a local-office idea and is
# ignored there: one link carries one identity.
#
# WHY IT EXISTS: `plan` writes a plan INTO Plane; this reads and moves the result, so an agent (or
# the owner through `dgo agent tasks`) can say what is mine, what started, what finished — without
# anyone opening the web UI and without a token ever crossing a shell argument. It is the read/write
# counterpart of the same vault contract: the token comes from the credential plane at run time, and
# a person's name resolves to a Plane account through `plane_local_api_token-<slug>`.
#
# OUTPUT CONTRACT (stable; documented in README.md): `--json` prints
#   {"tasks":[{"ref","id","project","name","state","group","priority","labels","assignees",
#              "module","url","updated_at"}]}
# Every mutating verb prints one line unless `--json` is given, in which case it prints
#   {"ok":true,"ref":"…","state":"…","group":"…","url":"…"}.
import datetime
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = (os.environ.get("PLANE_API_URL") or "http://127.0.0.1").rstrip("/")
#: Is this run reaching a Plane that runs on a LINKED office? `where.sh` says so by setting
#: `PLANE_API_URL` to that office's link door; the default (`127.0.0.1`) is this office's own app.
REMOTE = bool(os.environ.get("PLANE_API_URL")) and not re.match(
    r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$", BASE)
VAULT = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
WEB = (os.environ.get("WEB_URL") or "http://plane.localhost:8080").rstrip("/")
# The link a PERSON follows is the CONSOLE's, not the app's own host: a console URL opens Plane
# INSIDE the office — framed in the shell, signed in by the office's own SSO, one tab that already
# exists — while `plane.<host>/…` is a bare second tab that asks for a sign-in of its own, because
# on an unregistered TLD every host is its own site and the console's session never travels to it
# (the owner, 2026-10-08: «i need it opening the plane inside the dgo by default (now it opend new
# tab only with plane and required login)»). `WEB_URL` stays the app's address and is still reported,
# as `app_url`, for anything that must talk to the app itself.
CONSOLE = (os.environ.get("CONSOLE_URL") or "").rstrip("/")
CONSOLE_MODULE = os.environ.get("PLANE_CONSOLE_MODULE") or "project-pln"
#: Where a work item's link opens (DGO-1433): the herd's hub console (hooks/tasks, from apps/computers/herd.yaml
#: `hub_console:`) — the one the owner reaches from anywhere — else this office's own. On the HP or the MacBook this
#: office's own console is `console.localhost`: on his phone, his phone.
LINK_BASE = (os.environ.get("LINK_BASE") or CONSOLE).rstrip("/")
#: A work item's key, as Plane writes it.
KEY_RE = re.compile(r"[A-Z][A-Z0-9]{1,9}-[0-9]{1,7}")
#: `attach`'s exit when Plane (or its store) ANSWERED and refused some of the files for good (their type, their
#: size) and the rest landed: sending them again cannot change it — outbox.py's flush says so and lets the write
#: go instead of holding the office's queue behind it. Every verb's exit too when Plane answered that the item it
#: names does not exist (`find`): nothing landed, and the flush sets the write aside in `held/`, kept. A refusal
#: that may pass (5xx, 429, 401/403, the door's empty 404, no answer) exits 1 instead, and a replay keeps the
#: write. Same number as outbox.py's ANSWERED_REFUSED.
ANSWERED_REFUSED = 4
#: The exit of a write refused for its LANGUAGE (DGO-3486, the owner's msg 4834): what the DGO keeps — an item's name and
#: description, a comment, a reason — is written in the DGO's language. The hook asks it on its own machine, before any
#: path to Plane, the hub or the outbox (`PLN_CHECK_ONLY=1 python3 tasks.py <the same words>` → `check`): this file runs
#: from stdin in the container, where the rule (kept_language.py, beside it) is not. Same number as its REFUSED.
LANGUAGE_REFUSED = 6
#: The exit of a command whose own words are wrong (a flag this command does not know, a flag with no value): no replay
#: can change it (DGO-4511). Same number as outbox.py's USAGE_REFUSED.
USAGE_REFUSED = 7
CHECK_ONLY = bool(os.environ.get("PLN_CHECK_ONLY"))
#: what this write keeps, (where, text) — filled by `main` under PLN_CHECK_ONLY, judged by `check`
KEPT: list = []
#: the DGO's language, handed in by the hook (kept_language.py --declared): the words this file writes itself are in it
LANGUAGE = os.environ.get("DGO_LANGUAGE") or "he"
#: the line an `edit` keeps above the description it replaces
BEFORE_EDIT = {"he": "התיאור לפני העריכה:", "en": "The description before the edit:"}


def item_link(ref: str) -> str:
    """A work item opened INSIDE the office, by its KEY — empty when no console is declared or `ref` is no key.

    `#/m/<module>/<the app's inner route>` is the shell's deep link, and Plane's own key route `<ws>/browse/<KEY>/` is
    the screen — no UUIDs (proven on vps1's console at a phone's size, 2026-11-06: the frame showed the item itself).
    On the hub's console the module resolves by the name the writing office gives it (`plane.<office>` through a
    door, `project-pln` at home: static/module-ref.js reads both). The `/go/<KEY>` path the console resolves
    server-side (DGO-1433) replaces this once the hub answers it; until then a `/go/` link opened the hub's HOME
    (measured 2026-11-08), so it is not written here."""
    if not LINK_BASE or not KEY_RE.fullmatch(ref or ""):
        return ""
    return f"{LINK_BASE}/#/m/{console_module()}/{WS_SLUG}/browse/{ref}/"


def console_module() -> str:
    """The console module id THIS office addresses Plane by.

    A local app's tile carries its own id (`project-pln`). A remote one carries `<alias>.<office>`
    (the compiled `console.modules.yaml` gives the remote entry that id, and its `module_id:
    project-pln` is metadata the shell never reads), and the shell's hash grammar addresses a module
    BY ID — so a link built with the local id names no live module here and `route()` falls through
    to the office's FIRST tile, silently opening another app (measured on vps1, 2026-10-13:
    `#/m/project-pln/…` did not open Plane). The door's own host IS that id.
    """
    if REMOTE:
        host = urllib.parse.urlsplit(BASE).hostname or ""
        if host:
            return host
    return CONSOLE_MODULE
WS_SLUG = os.environ.get("PLANE_WORKSPACE") or "bina"
GROUP_OF = {"backlog": "backlog", "unstarted": "unstarted", "started": "started",
            "completed": "completed", "cancelled": "cancelled", "triage": "triage"}
# `--state` accepts the group word or the Hebrew name of the state; the group word is what a caller
# should use, because the NAME is the owner's to rename.
GROUP_ALIAS = {"todo": "unstarted", "open": "unstarted", "doing": "started", "in_progress": "started",
               "closed": "completed", "finished": "completed"}


def log(msg: str) -> None:
    print(f"[project-pln] {msg}", flush=True)


def say(msg: str) -> None:
    """A line of PROGRESS — stderr, always, so a caller piping `--json` into a parser never sees it."""
    print(f"[project-pln] {msg}", file=sys.stderr, flush=True)


def utc_minute(stamp) -> str:
    """Plane's time («2026-12-14T05:38:12.1+02:00», or …Z) as «2026-12-14 03:38 UTC». Its first 16 characters were
    printed with « UTC» after them, and Plane answers in the office's own zone: on the HP every comment read two hours
    late (DGO-3473). A time with no zone is printed with none named, and one that cannot be read, as given."""
    s = str(stamp or "")
    try:
        t = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if t.tzinfo is None:
            return t.strftime("%Y-%m-%d %H:%M")
        return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (ValueError, OverflowError):              # OverflowError: year 1 or 9999 moved past the calendar's end
        return s


# A READ ON A BIG, SLOW PLANE MUST NOT LOOK LIKE A HANG (the owner, 2026-11-06: «נכשל מהר במקום להיתקע»).
# Measured from vps1 against the HP's Plane: a page of `issues/?expand=labels,assignees` takes 3.3–11.3 s,
# DGO holds ~N items, and `tasks list --project DGO --mine --json` was **112 s of nothing** — no line,
# no error, no clue — while `list` with no `--project` walked all five projects. So a read here has three
# properties it did not have before: it TALKS (stderr, after PROGRESS_AFTER s), it has a CEILING
# (READ_DEADLINE over the whole walk, not per request), and it asks Plane for BIG PAGES (PER_PAGE), which
# is the only saving Plane itself offers — see `Plane.page`.
PROGRESS_AFTER = float(os.environ.get("PLANE_PROGRESS_AFTER") or 3)    # silent this long, then talk
PROGRESS_EVERY = float(os.environ.get("PLANE_PROGRESS_EVERY") or 5)    # …and no more often than this
READ_DEADLINE = float(os.environ.get("PLANE_READ_DEADLINE") or 120)    # 0 = no ceiling at all
#: 50 is the size the API documents; 200 is the size this Plane SERVES. Measured 2026-11-06:
#: `per_page=200` answers 200 rows and drops DGO's total_pages 29 → 8; 500 answers too, but a page is then
#: 23 s and one of them would eat the whole deadline. Same rows, a quarter of the round trips.
PER_PAGE = max(1, int(os.environ.get("PLANE_PER_PAGE") or 200))


class Read:
    """One paging walk over the API: a ceiling over the WHOLE walk, and a line while it runs.

    Armed once per read (`begin`) and stepped by `Plane.page` after every answered request, so the pages
    and items it reports are what actually arrived, never an estimate. Unarmed is the default and does
    nothing at all (no ceiling, no line, plain 90 s requests) — every write path stays exactly as it was.
    """

    def __init__(self) -> None:
        self.label = ""            # "" = not armed: no progress, no ceiling
        self.url = ""              # the address being asked, for the message that gives up
        self.t0 = 0.0
        self.deadline = 0.0
        self.pages = 0
        self.rows = 0
        self.noted = 0.0

    def begin(self, label: str) -> "Read":
        self.label = label
        self.url = ""
        self.t0 = self.noted = time.monotonic()
        self.deadline = READ_DEADLINE
        self.pages = self.rows = 0
        return self

    def spent(self) -> float:
        return time.monotonic() - self.t0

    def left(self):
        """Seconds this read may still spend on one request ('left' capped by the ceiling), or None when
        it is not armed — a request timeout of None is `http`'s own 90 s."""
        if not self.deadline:
            return None
        return max(1.0, self.deadline - self.spent())

    def give_up(self) -> None:
        sys.exit(f"[project-pln] gave up after {self.spent():.0f}s (PLANE_READ_DEADLINE="
                 f"{self.deadline:g}): {self.label or 'read'} — still asking {self.url or '?'} — "
                 f"{self.pages} pages and {self.rows} items so far. Plane is ANSWERING, only slowly. "
                 f"Ask for less: `--project <ID>` (one project, not all of them), `--mine` (only my "
                 f"items), `--state unstarted|started|completed`; or raise the ceiling with "
                 f"PLANE_READ_DEADLINE=<seconds>.")

    def expired(self) -> None:
        """A request that went out with the ceiling's own timeout and failed: say THAT, not a raw URLError."""
        if self.deadline and self.spent() >= self.deadline:
            self.give_up()

    def step(self, url: str, got: int = 0) -> None:
        """Count one answered page: give up past the ceiling, and say where we are once it is slow."""
        self.url = url
        self.pages += 1
        self.rows += got
        now = time.monotonic()
        if self.deadline and now - self.t0 > self.deadline:
            self.give_up()
        if self.label and now - self.t0 >= PROGRESS_AFTER and now - self.noted >= PROGRESS_EVERY:
            self.noted = now
            say(f"{self.label}: page {self.pages}, {self.rows} items, {self.spent():.0f}s so far …")


READ = Read()


# The project list is the slowest read in this API (measured 2026-10-01: ~55 s under load, holding one of
# the two gunicorn workers), and every verb used to start with it; states/labels/modules change only when
# someone edits the project. All four come from a small file inside the container for CACHE_TTL seconds,
# and a miss on a project identifier re-reads once (a project created since the cache was written).
CACHE = os.environ.get("TASKS_CACHE") or "/tmp/plane-tasks-cache.json"
CACHE_TTL = int(os.environ.get("TASKS_CACHE_TTL") or "1800")
#: how long `show` looks for its item's module (module_members): past it the module says «—» (DGO-3244)
MODULE_SEARCH_S = float(os.environ.get("TASKS_MODULE_SEARCH_S") or "15")


def _cache_read() -> dict:
    try:
        with open(CACHE) as f:
            data = json.load(f)
    except Exception:                                          # noqa: BLE001 — no cache yet / corrupt
        data = {}
    return data if isinstance(data, dict) else {}


def cache_peek(key: str):
    """The cached value while it is fresh, else None."""
    hit = _cache_read().get(key)
    if isinstance(hit, dict) and time.time() - hit.get("t", 0) < CACHE_TTL:
        return hit["v"]
    return None


def _lock(path: str):
    """An exclusive lock (on a file of its own) held until the returned file is closed; None where there is none
    (no `fcntl`: Windows, where no office runs this CLI — there it writes unlocked, as it always did)."""
    try:
        import fcntl
        f = open(path, "a")
    except Exception:                                          # noqa: BLE001
        return None
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
    except Exception:                                          # noqa: BLE001
        f.close()
        return None
    return f


def cache_put(key: str, v) -> None:
    # Many CLIs run at once on an office (every agent's `tasks`). Read-modify-write under one lock, through a file of
    # this writer's own: with one shared `.tmp` two writers interleaved into it, or the later one wrote back a copy
    # read before the other's key — a key lost, the cache truncated (DGO-3095's second reader).
    lock = _lock(CACHE + ".lock")
    try:
        data = _cache_read()
        data[key] = {"t": time.time(), "v": v}
        tmp = f"{CACHE}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, CACHE)
    except Exception:                                          # noqa: BLE001 — a cache is never required
        pass
    finally:
        if lock:
            lock.close()


def cached(key: str, fetch, fresh: bool = False):
    if not fresh:
        hit = cache_peek(key)
        if hit is not None:
            return hit
    v = fetch()
    cache_put(key, v)
    return v


# A PROJECT'S ITEMS BETWEEN WHOLE READS (DGO-3095). Plane builds the WHOLE project for every page of `issues/` it
# serves (see find()), and DGO is ~N items: 16 pages of 8–15 s on the loaded HP, past READ_DEADLINE, so a `list`
# died with no answer while Plane worked for nobody, and its caller (the Stop hook's refresher, every 10 min per
# checkout) asked again — 37–131 such pages an hour on 2026-12-09. So `list` keeps a project's items (the fields it
# reads, ITEM_FIELDS) in a file of their own, ITEMS_DIR/<project id>.json (~1 MB for DGO, never in CACHE, which every
# verb parses), and asks `order_by=-updated_at` only down to the newest item it keeps − DELTA_SLACK: one page, not
# sixteen.
# What a change does not show — an item deleted, moved to another project, or archived or closed by Plane's own bulk
# writes (archive, automation: `bulk_update` sets no `updated_at`) — waits for the next WHOLE read, due WHOLE_TTL
# after the last one began: the age the CLI already gives states, labels and modules. A whole read goes on from call
# to call: a call reads its pages while its slice (WALK_SLICE: its caller waits) and its ceiling leave room for
# another, keeps the cursor where it stopped, and the next call goes on from there. So it never dies at the ceiling
# with its pages lost (that was the failure), and a `list` with kept items always has its answer, soon, whatever the
# whole read does. Its pages are Plane's own order (`-created_at`); each call's changes keep the kept items current
# meanwhile, so when it ends, the newer of an item's two copies is kept. An item removed between two of its calls
# moves the one after it onto a page already read, so a kept item a whole read did not see is asked by itself
# before it is dropped (_gone). One walker at a time (_lease). Only the first `list` (nothing kept) and `list
# --whole` wait for a whole read: one that does not end within the ceiling gives up as before, and the next call
# goes on from where it stopped (and, when it ends, reads what changed since it began). Every agent's `list` writes
# here at once: a write merges, under a lock, with what is there (the newer whole read, and every item newer in
# either). The kept items belong to the cache: a key in CACHE (`<pid>:items`) names their generation, so whoever
# drops the cache file drops them with it. TASKS_DELTA=0 turns this off where tasks.py runs, like TASKS_CACHE (the
# tests; hooks/tasks passes neither into the container).
ITEMS_DIR = os.environ.get("TASKS_ITEMS_DIR") or CACHE + ".items"
DELTA = (os.environ.get("TASKS_DELTA") or "1") != "0"
DELTA_SLACK = 300        # s: an item saved before the last read but committed after it is still asked for
WHOLE_TTL = CACHE_TTL    # s: a whole read is due this long after the last one began
WALK_ROOM = 2.5          # a whole read asks for its next page only while the ceiling leaves this many of its pages
WALK_SLICE = 30          # s: what a call that has its answer spends on a due whole read (its caller waits for it),
                         # from the read's first page; one page is always read when the ceiling leaves room for it.
                         # A caller in a hurry says so with its ceiling (PLANE_READ_DEADLINE: the Stop hook's is 20 s)
VERIFY_MAX = 25          # kept items a whole read did not see, asked one by one at most (_gone)
TOKEN = f"{os.getpid()}.{time.time():.3f}"   # this process, in the whole read's lease
ITEM_FIELDS =("id", "sequence_id", "name", "state", "priority", "label_ids", "labels", "assignees",
               "module_ids", "modules", "updated_at")


def _ts(v) -> float:
    """Plane's `updated_at` (ISO 8601) as epoch seconds; 0 when there is none."""
    try:
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _slim(it: dict) -> dict:
    """What `list` reads of an item (shape(), collect(), is_mine(), names_of(), module_of()), and nothing else."""
    out = {k: it[k] for k in ITEM_FIELDS if k in it}
    if isinstance(out.get("labels"), list):
        out["labels"] = [x if isinstance(x, str) else {"id": x.get("id"), "name": x.get("name")} for x in out["labels"]]
    if isinstance(out.get("assignees"), list):
        out["assignees"] = [x if isinstance(x, str) else {k: x.get(k) for k in ("id", "display_name", "email")}
                            for x in out["assignees"]]
    return out


def _items_file(pid: str) -> str:
    return os.path.join(ITEMS_DIR, f"{pid}.json")


def _generation(pid: str):
    """The generation of the project's kept items that this cache file names, or None (dropped, or never kept)."""
    v = (_cache_read().get(f"{pid}:items") or {}).get("v")
    return v.get("gen") if isinstance(v, dict) else None


def _load_items(pid: str) -> dict:
    """The project's kept state: {"gen", "items", "mark", "whole_at", "walk", "page_secs"} — or {} when there is none
    of this cache file's generation."""
    gen = _generation(pid)
    if not gen:
        return {}
    try:
        with open(_items_file(pid)) as f:
            held = json.load(f)
    except Exception:                                          # noqa: BLE001 — none yet / unreadable: as none
        return {}
    return held if isinstance(held, dict) and held.get("gen") == gen else {}


def _merge(mine: dict, there: dict) -> dict:
    """Two `list`s' kept states at once: the newer whole read, every item newer in the other one on top of it (or
    new since that whole read began), and the whole read in progress that went further."""
    a, b = ((mine, there) if float(mine.get("whole_at") or 0) >= float(there.get("whole_at") or 0)
            else (there, mine))
    out = dict(a)
    if isinstance(a.get("items"), dict) and isinstance(b.get("items"), dict):
        items, since = dict(a["items"]), float(a.get("whole_at") or 0) - DELTA_SLACK
        for k, it in b["items"].items():
            u = _ts(it.get("updated_at"))
            if u > _ts((items.get(k) or {}).get("updated_at")) and (k in items or u >= since):
                items[k] = it
        out["items"] = items
        out["mark"] = max(float(a.get("mark") or 0), float(b.get("mark") or 0))
    elif isinstance(b.get("items"), dict):
        out.update(items=b["items"], mark=b.get("mark"), whole_at=b.get("whole_at"))
    walks = [w for w in (a.get("walk"), b.get("walk"))
             if isinstance(w, dict) and float(w.get("at") or 0) > float(out.get("whole_at") or 0)]
    out["walk"] = max(walks, key=lambda w: (w.get("pages") or 0, w.get("at") or 0)) if walks else None
    out["page_secs"] = mine.get("page_secs") or there.get("page_secs")
    return out


def _save_items(pid: str, held: dict) -> None:
    """Write the project's kept state: under the lock, merged with what another `list` wrote meanwhile (one of the
    same generation), and in this cache file's generation (a new one when it names none)."""
    lock = None
    try:
        os.makedirs(ITEMS_DIR, exist_ok=True)
        lock = _lock(_items_file(pid) + ".lock")
        gen = _generation(pid)
        if not gen:
            gen = f"{time.time():.6f}.{os.getpid()}"
            cache_put(f"{pid}:items", {"gen": gen})
        try:
            with open(_items_file(pid)) as f:
                there = json.load(f)
        except Exception:                                      # noqa: BLE001 — none yet / unreadable
            there = None
        if isinstance(there, dict) and there.get("gen") == gen:   # (a fresh read too: its whole read is the newer)
            held = _merge(held, there)
        held["gen"] = gen
        tmp = f"{_items_file(pid)}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w") as f:
            json.dump(held, f)
        os.replace(tmp, _items_file(pid))
    except Exception:                                          # noqa: BLE001 — a cache is never required
        pass
    finally:
        if lock:
            lock.close()


def _changes(p, q: str, held: dict) -> bool:
    """Read what changed since the kept mark (− DELTA_SLACK), newest first, into the kept items, and move the mark to
    the newest item read (every item at or after the floor was read). True when either changed (what the slack reads
    again unchanged is not a change; the mark moves once, then stays)."""
    mark = float(held.get("mark") or 0)
    floor = mark - DELTA_SLACK
    p.each = lambda rows, nxt: not rows or _ts(rows[-1].get("updated_at")) < floor   # older from here on: stop
    try:
        rows = p.page(q + "&order_by=-updated_at")
    finally:
        p.each = None
    seen = [it for it in rows if isinstance(it, dict) and it.get("id") and _ts(it.get("updated_at")) >= floor]
    got = [_slim(it) for it in seen if held["items"].get(it["id"]) != _slim(it)]
    for it in got:
        held["items"][it["id"]] = it
    held["mark"] = max([mark] + [_ts(it.get("updated_at")) for it in seen])
    return bool(got) or held["mark"] > mark


def _after_give_up() -> None:
    """A whole read gave up in a call that has its answer: Plane is slow, not gone. What is left of the call (another
    project's changes, a page each) is asked again (`DOWN` was this read's timeout), within a minute of its own."""
    global DOWN
    DOWN = ""
    if READ.deadline:
        READ.deadline = READ.spent() + 60


def _lease(pid: str, secs: float) -> bool:
    """The project's whole read for this process for `secs` (renewed when it holds it already), unless another `list`
    holds it: one walker at a time — two read the same pages for one page of progress. A small file of its own,
    under the items' lock; where there is no lock (or no file), every caller may walk, as before."""
    path, lock = os.path.join(ITEMS_DIR, f"{pid}.lease"), None
    try:
        os.makedirs(ITEMS_DIR, exist_ok=True)
        lock = _lock(_items_file(pid) + ".lock")
        try:
            with open(path) as f:
                now = json.load(f)
        except Exception:                                      # noqa: BLE001 — none yet / unreadable: free
            now = {}
        if secs and now.get("by") != TOKEN and float(now.get("until") or 0) > time.time():
            return False
        if secs or now.get("by") == TOKEN:                     # take or renew it; secs 0 = give back one's own
            with open(path, "w") as f:
                json.dump({"by": TOKEN, "until": time.time() + secs if secs else 0}, f)
        return True
    except Exception:                                          # noqa: BLE001
        return True
    finally:
        if lock:
            lock.close()


def _gone(p, pid: str, ids: list, room) -> set:
    """Which of these kept items a whole read did not see are gone (deleted, archived, moved: Plane answers 404 or an
    archived item), asked one by one — a page of the read skips one when an item before it went between two calls.
    At most VERIFY_MAX, and only while `room()`: one not asked is kept as it is, for the next whole read to ask (an
    item shown a while after it went is better than a live one hidden)."""
    gone = set()
    for iid in ids[:VERIFY_MAX]:
        if not room():
            break
        out, code = http("GET", f"{p.base}/projects/{pid}/issues/{iid}/", None, p.h, timeout=READ.left())
        if code == 404 or (code == 200 and isinstance(out, dict) and out.get("archived_at")):
            gone.add(iid)
    return gone


def _walk(p, pid: str, q: str, held: dict, need: bool):
    """Go on with the whole read in progress, or begin one: a page whenever the ceiling leaves room for it, and more
    while this call's WALK_SLICE does too (`need`: up to the ceiling, since there is no answer without it). Returns
    None when it stopped (the cursor is kept), else whether it began in an earlier call — the kept items are then
    its items (or the kept copy, when newer), with what it did not see and is not gone (_gone)."""
    w = held.get("walk")
    if not (isinstance(w, dict) and isinstance(w.get("items"), dict) and w.get("per_page") == PER_PAGE):
        w = held["walk"] = {"at": time.time(), "per_page": PER_PAGE, "cursor": None, "pages": 0, "items": {}}
    began = time.monotonic()
    earlier, clock = w["pages"] > 0, [began, float(held.get("page_secs") or 0)]

    def no_room(first: bool) -> bool:
        if need:
            return False
        page = clock[1]
        if READ.deadline and READ.deadline - READ.spent() < WALK_ROOM * page:
            return True                       # the ceiling: never a page that would end the call with no answer
        return not first and time.monotonic() - began + 1.5 * page > WALK_SLICE

    def each(rows, nxt) -> bool:              # after every answered page: keep it, and stop when the next won't fit
        now = time.monotonic()
        took, clock[0] = now - clock[0], now
        clock[1] = took if not clock[1] else (clock[1] + took) / 2
        held["page_secs"] = round(clock[1], 2)
        for it in rows:
            if isinstance(it, dict) and it.get("id"):
                w["items"][it["id"]] = _slim(it)
        w["cursor"], w["pages"] = nxt, w["pages"] + 1
        return bool(nxt) and no_room(False)

    if no_room(True):
        return None
    p.after, p.each = w["cursor"], each
    try:
        rows = p.page(q)
    except SystemExit:
        if need:
            raise
        _after_give_up()
        return None
    finally:
        p.after = p.each = None
    if not w["pages"]:                        # a page() that pages by itself (a stand-in): its answer is all of it
        w["items"] = {it["id"]: _slim(it) for it in rows if isinstance(it, dict) and it.get("id")}
    elif w["cursor"]:                         # stopped between pages: the next call goes on from the cursor
        return None
    items, old = dict(w["items"]), held.get("items")
    if not isinstance(old, dict):                 # nothing kept: its items, and what changed since it began is next
        newest = max([_ts(it.get("updated_at")) for it in items.values()] or [0.0])
        held.update(items=items, whole_at=w["at"], mark=min(newest, w["at"]), walk=None)
        return earlier
    # Kept items: every change since the read began came to them already (each call reads its changes first), so
    # of an item in both, the newer is kept (the read's on a tie: Plane's bulk writes set no updated_at), and the
    # mark stays where those reads left it. What the read did not see is asked by itself (_gone), while the ceiling
    # leaves room for the call's other reads; made or changed after the read began, it is there: nothing to ask.
    for k, it in old.items():
        if k in items and _ts(it.get("updated_at")) > _ts(items[k].get("updated_at")):
            items[k] = it
    unseen = [k for k in old if k not in items]
    since = w["at"] - DELTA_SLACK
    gone = _gone(p, pid, [k for k in unseen if _ts(old[k].get("updated_at")) < since],
                 lambda: not READ.deadline or READ.deadline - READ.spent() >= WALK_ROOM * clock[1])
    items.update({k: old[k] for k in unseen if k not in gone})
    held.update(items=items, whole_at=w["at"], walk=None)
    return earlier


def project_items(p, pid: str, whole: bool = False) -> list:
    """Every item of the project, as `list` reads them: the kept items with what changed since, and a whole read —
    begun when one is due, gone on with while it is in progress, waited for when nothing is kept or when asked
    (`--whole`). See ITEMS_DIR above."""
    q = f"/projects/{pid}/issues/?expand=labels,assignees"
    if not DELTA:
        return p.page(q)
    held = {} if whole else _load_items(pid)
    has = isinstance(held.get("items"), dict)
    need, wrote = whole or not has, False
    leased = False
    try:
        if has:
            wrote = _changes(p, q, held)          # the answer, whatever the whole read does next
        due = need or held.get("walk") or time.time() - float(held.get("whole_at") or 0) >= WHOLE_TTL
        lease = (READ.deadline or 600) + 90       # as long as this call can last (its ceiling, + _after_give_up's)
        if due and (_lease(pid, lease) or need):  # one walker at a time; one with no answer without it walks anyway
            leased = wrote = True
            ended = _walk(p, pid, q, held, need)
            if ended and not has:                 # nothing was kept while it went on, call to call: what changed since
                try:
                    _changes(p, q, held)
                except SystemExit:
                    if need:
                        raise
                    _after_give_up()
    finally:
        if wrote:
            _save_items(pid, held)
        if leased:
            _lease(pid, 0)
    return list(held["items"].values())


def project_list(p, fresh: bool = False) -> list:
    return cached(f"{WS_SLUG}:projects",
                  lambda: [{"id": x["id"], "identifier": x.get("identifier"), "name": x.get("name")}
                           for x in p.page("/projects/")], fresh)


def project_meta(p, pid: str):
    """(states by group, label names by id, module names by id) of one project — cached."""
    P = f"/projects/{pid}"
    states = {s["group"]: s for s in cached(f"{pid}:states", lambda: p.page(f"{P}/states/"))}
    labels = {l["id"]: l["name"] for l in cached(f"{pid}:labels", lambda: p.page(f"{P}/labels/"))}
    modules = {m["id"]: m["name"] for m in cached(f"{pid}:modules", lambda: p.page(f"{P}/modules/"))}
    return states, labels, modules


def members_key(pid: str, module_ids) -> str:
    """The cache key of a project's module membership — the module SET in it, so a module added or removed is a
    new key, and plan.py drops the project's keys after it places items (forget_module_members)."""
    return f"{pid}:module-members:" + hashlib.sha1(",".join(sorted(module_ids)).encode()).hexdigest()[:10]


def module_by_name(p, P: str, pid: str, modules: dict, project: str, name: str, final: bool = False) -> str:
    """The id of an EXISTING module of the project, by its name: the kept list first, then read fresh once. A name the
    project does not have exits with the names near it, and nothing is changed — a typo never makes a module, and
    `new --module` asks this BEFORE the item is made, so a wrong name makes no item either (DGO-3753).

    `final` (`new`'s): a fresh list that Plane gave and that lacks the name is an ANSWER, exit ANSWERED_REFUSED — as a
    project it lacks is. A `new` kept in the outbox while Plane was away and replayed with a wrong name exited 1, and
    a 1 is kept at the queue's head: every later write of the DGO waited behind it (the second reader)."""
    by_name = {v: k for k, v in modules.items()}
    fresh = []
    if name not in by_name:
        fresh = cached(f"{pid}:modules", lambda: p.page(f"{P}/modules/"), fresh=True)
        by_name.update({m["name"]: m["id"] for m in fresh})
    if name not in by_name:
        near = [n for n in by_name if name.lower() in n.lower()][:5]
        said = (f"[project-pln] {project} has no module «{name}» — nothing was changed"
                + (f" (close: {', '.join(near)})" if near else ""))
        if final and fresh:
            print(said, file=sys.stderr)
            sys.exit(ANSWERED_REFUSED)
        sys.exit(said)
    return by_name[name]


def place_in_module(p, P: str, pid: str, modules: dict, item_id, mid: str) -> None:
    """The item into the module — and what `show` reads (module_members' kept map) learns it now: a module read
    before this write said «—» for the item until the read expired, a success line with nothing behind it (the
    first try of `tasks module`, 2026-12-14 03:3x)."""
    p.call("POST", f"{P}/modules/{mid}/module-issues/", {"issues": [item_id]})
    key = members_key(pid, modules)
    hit = cache_peek(key)
    if isinstance(hit, dict) and isinstance(hit.get("map"), dict):
        hit["map"][str(item_id)] = mid   # item id → module ID, as module_members keeps it (the reader)
        cache_put(key, hit)


def _module_items(p, P: str, mid: str):
    """One module's item ids, through http(): None when Plane did not answer it — that module's failure, not the
    verb's (p.page exits on any refusal, and one bad page of ~98 modules ended `tasks show`: the second reader)."""
    ids, cursor = [], ""
    while True:
        out, code = http("GET", f"{p.base}{P}/modules/{mid}/module-issues/?per_page=100"
                         + (f"&cursor={cursor}" if cursor else ""), None, p.h, tries=2)
        if code != 200:
            return None
        rows = out if isinstance(out, list) else (out or {}).get("results") or []
        ids += [str((x.get("issue") or x.get("id")) if isinstance(x, dict) else x) for x in rows]
        if isinstance(out, list) or not (out.get("next_page_results") and out.get("next_cursor")):
            return ids
        cursor = out["next_cursor"]


def module_members(p, pid: str, modules: dict, want: str = "") -> dict:
    """item id → the name of the module it is in, read off each module's own list (`module-issues`, the endpoint
    plan.py fills and reads). The item answers carry no module: the list endpoint has no `module_ids`, so every
    `tasks show` said `module: —` for an item in «דיווח» (DGO-962).

    A project has ~100 modules, so this is many requests. What was read is kept with WHICH modules were read
    (`{"read": [...], "map": {...}, "since": t}` under members_key): `want` (one item id, for `show`) answers from it
    when the item is there, else reads only the modules not read yet and stops at the one that holds it; a module
    Plane did not answer is skipped and asked again next time — its items say «—» rather than the verb failing.
    The whole read is as old as its first module: past the TTL it starts again."""
    P, key = f"/projects/{pid}", members_key(pid, modules)
    hit = cache_peek(key)
    if not (isinstance(hit, dict) and isinstance(hit.get("map"), dict)
            and time.time() - float(hit.get("since") or 0) < CACHE_TTL):
        hit = {"read": [], "map": {}, "since": time.time()}
    read, mp = set(hit["read"]), dict(hit["map"])
    if not (want and want in mp):
        # What is read is kept as it is read, and `show` gives the search MODULE_SEARCH_S: an item in no module read
        # every module (~205 on DGO) on each `show`, the whole scan was cached only at its end, and a scan the caller's
        # timeout killed kept nothing — measured 2026-12-11 17:07–17:19 and 17:47–17:52, ~70 module reads a minute
        # from `show`s that never returned (DGO-3244). Past the deadline the module says «—», as an unread one does.
        grew, unsaved, t0 = False, 0, time.monotonic()
        for mid in sorted(modules):
            if mid in read:
                continue
            if want and time.monotonic() - t0 > MODULE_SEARCH_S:
                break
            ids = _module_items(p, P, mid)
            if ids is None:
                continue
            read.add(mid)
            grew, unsaved = True, unsaved + 1
            for iid in ids:
                mp.setdefault(iid, mid)
            if unsaved >= 10:
                cache_put(key, {"read": sorted(read), "map": mp, "since": hit["since"]})
                unsaved = 0
            if want and want in mp:
                break
        if grew:
            cache_put(key, {"read": sorted(read), "map": mp, "since": hit["since"]})
    return {iid: modules.get(mid, "") for iid, mid in mp.items()}


def module_of(it: dict, modules: dict, members=None) -> str:
    """The item's module: what its own answer names, else the modules' lists."""
    for m in (it.get("module_ids") or it.get("modules") or []):
        mid = m if isinstance(m, str) else (m.get("module_id") or m.get("id"))
        if modules.get(mid):
            return modules[mid]
    return (members or {}).get(str(it.get("id") or ""), "")


# A Plane that does not answer must not hold a verb for half an hour: six tries × 90 s per request and several
# requests per verb, with every caller on the Mac's engine queued behind them (measured 2026-11-02 17:40: seven
# calls stuck 20–35 min while the HP, which runs Plane, did not answer, and the engine at load 140). A request
# whose connection fails or times out is tried once more; then this process stops asking (`DOWN`), and every
# later request fails at once with the reason.
DOWN = ""

# A 404 with NO body is not Plane's: Plane says what it did not find, in JSON. It is the door of the office that runs
# Plane (apps/dgo-extend/link-proxy.py, `X-Dgo-Door: no-app`) whose route table did not hold Plane at that moment —
# measured 2026-11-05 from the Mac to the HP: empty 404s on the project list and on the second and the twenty-second
# page of one paging, while twenty reads in a row a little later all answered — and one of them ended the whole verb
# (`tasks show`, `batch`) for every session. The door reads its table every 30 s (DGO_DOOR_ROUTES_TTL), so a table
# without Plane stands that long at least: a READ is asked again over 75 s (5+10+15+20+25), a write is not (it may
# have landed). A 502/503/504 is the same moment seen from the other side (the door or Plane restarting; plan.py's
# GONE) and is asked again the same way. When one read has used up its tries, later ones of this process are
# answered at once (`NO_APP`), with the reason — the door is still asked. plan.py asks again the same way.
EMPTY_404_TRIES = 6
GONE = (502, 503, 504)
NO_APP = ""


#: One write has one key, for its whole life (DGO-4716; hooks/tasks makes it, the outbox keeps it with a kept write and sends it
#: again with it): what a write MAKES — an item, a comment — is made under this source and that key, and Plane answers
#: a second one with the first (409 and its id). An answer that did not come back in time is asked again below, and a
#: replay that was cut is sent again by the outbox; both HAD landed on 2026-12-29 (load 75-145), and one `new` made
#: six items, eight comments of a night stood twice.
WRITE_SOURCE = "dgo-tasks"
WRITE_KEY = os.environ.get("PLN_WRITE_KEY") or os.urandom(12).hex()
MADE = 0                                        # how many this process made: a batch makes several under one key
MAKES = re.compile(r"/issues/(?:[^/]+/comments/)?$")
#: what a write waits for its answer before it is asked again: at load 100 Plane takes longer than a read's 90 s to make
#: an item, and a second try that starts while the first still runs cannot find it. Twice this stays under REPLAY_S.
WRITE_S = 180


def keyed(method: str, path: str, body):
    """The body of a write that makes something, under its key; any other request's as it is."""
    global MADE
    if method != "POST" or not isinstance(body, dict) or not MAKES.search(path):
        return body
    MADE += 1
    return {**body, "external_source": WRITE_SOURCE, "external_id": f"{WRITE_KEY}-{MADE}"}


def landed(out, code) -> str:
    """The id of what this write already made, when that is Plane's answer (409 «same external id»); "" otherwise."""
    if code != 409 or not isinstance(out, dict) or "same external id" not in str(out.get("error")):
        return ""
    m = re.search(r'"id"\s*:\s*"([0-9a-f-]{36})"', str(out["error"]))
    return m.group(1) if m else ""


def http(method: str, url: str, body=None, headers=None, tries: int = 6, timeout=None):
    global DOWN, NO_APP
    if DOWN:
        return {"error": f"Plane is not answering ({DOWN})"}, -1
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    lost = 0                                                   # connection failures, counted apart from the 404s
    for attempt in range(tries):
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            # the project list takes ~55 s under load
            with urllib.request.urlopen(req, timeout=timeout or (90 if method == "GET" else WRITE_S)) as r:
                raw = r.read().decode("utf-8", "replace")
            return (json.loads(raw) if raw.strip() else {}), r.status
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries - 1:          # Plane's own limit is 60/min per key
                time.sleep(5 * (attempt + 1))
                continue
            try:
                text = e.read().decode("utf-8", "replace")
            except Exception:                                  # noqa: BLE001 — a body cut short is no body
                text = ""
            empty_404 = e.code == 404 and not text.strip()     # not Plane's own 404 (EMPTY_404_TRIES above)
            if empty_404 or e.code in GONE:
                if method == "GET" and not NO_APP and attempt < min(tries, EMPTY_404_TRIES) - 1:
                    time.sleep(5 * (attempt + 1))
                    continue
                door = (e.headers.get("X-Dgo-Door") or "") if e.headers else ""
                if method == "GET":
                    NO_APP = door or f"HTTP {e.code}"
                if empty_404:
                    return {"error": "the door answered 404 with no body" + (f" (X-Dgo-Door: {door})" if door else "")}, e.code
            return {"error": text[:300]}, e.code
        except (urllib.error.URLError, OSError) as e:          # no connection, or no answer in time
            lost += 1
            if lost < 2 and attempt < tries - 1:
                time.sleep(2)
                continue
            DOWN = f"{type(e).__name__}: {e}"
            return {"error": DOWN}, -1
        except Exception as e:                                 # noqa: BLE001
            if attempt < tries - 1:
                time.sleep(2)
                continue
            return {"error": f"{type(e).__name__}: {e}"}, -1
    return {"error": "giving up"}, -1


def upload(url: str, fields: dict, kind: str, blob: bytes) -> int:
    """Put one file in the store through the form Plane signed for it: the store's own fields
    first, the file last (the store reads nothing after the file). Returns the HTTP status."""
    edge = "dgo" + os.urandom(12).hex()
    body = b"".join(f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())
    body += (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="file"\r\n'
             f"Content-Type: {kind}\r\n\r\n").encode() + blob + f"\r\n--{edge}--\r\n".encode()
    # Plane signs the form for its PUBLIC origin (<WEB_URL netloc>/uploads, USE_MINIO=1), which a
    # LINKED office cannot reach: `plane.localhost` there is itself, so every attach through the link
    # failed with -1 (measured from vps1 and claude-cloud, 2026-10-20/21). That office's link door
    # serves the same /uploads (project-pln's Caddyfile owns the route): the form goes there.
    if REMOTE:
        signed = urllib.parse.urlsplit(url)
        if signed.path.rstrip("/") == "/uploads":
            url = BASE + signed.path + (f"?{signed.query}" if signed.query else "")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={edge}"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:                                          # noqa: BLE001 — said by the caller
        return -1


def token_for(slug: str) -> tuple[str, str, str]:
    """(token, user_id, email) for an office agent — the vault instance is the contract.

    …and NO token at all when the app runs on a LINKED office (`where.sh` points this run at that
    office's door, `http://<alias>.<office>:<door>`): there is nothing to read here, and nothing to
    read it for. That office's door replaces the peer's claims with the identity it declared for this
    office and SIGNS it (`apps/dgo-extend/link-proxy.py`, DGO-545), so the request arrives signed in
    as the mapped user — the token API accepts that identity as if it were a key (patches/
    api-door-identity.py). Reading this office's vault instead is what made a linked office's agent
    stop with `no Plane account behind vault instance plane_local_api_token-azaria (HTTP 404)` while
    the link was perfectly healthy (measured on vps1, 2026-10-13)."""
    if REMOTE:
        return ("", "", "")
    if slug == "local" and os.environ.get("PLANE_LOCAL_API_TOKEN"):
        return (os.environ["PLANE_LOCAL_API_TOKEN"], os.environ.get("PLANE_LOCAL_USER_ID") or "",
                os.environ.get("PLANE_LOCAL_EMAIL") or "")
    iid = f"plane_local_api_token-{slug}"
    out, code = http("GET", f"{VAULT}/api/instances/{iid}/secret")
    sec = (out or {}).get("secret") or {}
    if code not in (200, 201) or not sec.get("token"):
        sys.exit(f"[project-pln] no Plane account behind vault instance {iid} (HTTP {code}) — "
                 f"run ./dgo project-pln onboard")
    return sec["token"], sec.get("user_id") or "", sec.get("username") or ""


#: What an agent WRITES goes out under the agent's own Plane account, not the owner's (the owner, msg 5683: «עזריה
#: משתמש בחשבון שלו כדי להגיב ולא בחשבון שלי», DGO-3629). Reads keep the office's account: `list` with no project is
#: «what is mine», and that stays the owner's; so does `take`, which assigns to the account that runs it. `--as`
#: always wins. An office with no agent account writes as before and says so once.
WRITE_VERBS = {"new", "comment", "edit", "rm", "park", "start", "done", "attach", "label", "unlabel", "link", "module",
               "batch", "item"}
AGENT_AS = os.environ.get("PLANE_AGENT_AS") or "azaria"


_AGENT_CHOSEN: list = []      # one vault read per process: a batch's actions share it, and say a fallback once


def default_identity(verb: str) -> str:
    """The `--as` a command runs as when none was given: the agent's account for a write, else the office's."""
    if REMOTE or verb not in WRITE_VERBS:
        return "local"
    if not _AGENT_CHOSEN:
        out, code = http("GET", f"{VAULT}/api/instances/plane_local_api_token-{AGENT_AS}/secret")
        if code in (200, 201) and ((out or {}).get("secret") or {}).get("token"):
            _AGENT_CHOSEN.append(AGENT_AS)
        else:
            why = "this office has no Plane account for the agent" if code == 404 else f"the vault did not answer (HTTP {code})"
            print(f"[project-pln] {why} «{AGENT_AS}» — this write goes out as the office's account", file=sys.stderr)
            _AGENT_CHOSEN.append("local")
    return _AGENT_CHOSEN[0]



def collect(p, proj, want_mine, assignee, state_filter, with_modules: bool = False, whole: bool = False) -> list:
    """The shaped, filtered rows of ONE project — the body `list` runs per project. The modules' lists are read only
    when the output carries `module` (`--json`): the text list does not print it (DGO-962's second reader)."""
    pid = proj["id"]
    states, labels, modules = project_meta(p, pid)
    members = module_members(p, pid, modules) if modules and with_modules else {}
    rows = []
    for it in project_items(p, pid, whole):
        names = [(a.get("display_name") or a.get("email") or "") if isinstance(a, dict) else ""
                 for a in (it.get("assignees") or [])]
        ids = [a if isinstance(a, str) else a.get("id") for a in (it.get("assignees") or [])]
        if want_mine and p.me_id and p.me_id not in ids and not (
                p.me_email and any(p.me_email.lower() == str(a.get("email") or "").lower()
                                   for a in (it.get("assignees") or []) if isinstance(a, dict))):
            continue
        if assignee and assignee.strip().lower() not in [n.lower() for n in names if n]:
            continue
        mod = module_of(it, modules, members)
        st_id = it.get("state")
        grp = next((s["group"] for s in states.values() if s["id"] == st_id), "")
        if state_filter and grp != state_filter:
            continue
        rows.append({"ref": f"{proj['identifier']}-{it.get('sequence_id')}", "id": it["id"],
                     "project": proj["identifier"], "name": it.get("name", ""),
                     "state": next((s["name"] for s in states.values() if s["id"] == st_id), ""),
                     "group": grp, "priority": it.get("priority") or "none",
                     "labels": [labels.get(l if isinstance(l, str) else l.get("id"), "") for l in
                                (it.get("label_ids") or it.get("labels") or [])],
                     "assignees": [n for n in names if n], "module": mod,
                     # the item inside the office, by its key, when a console is declared; the app's own host otherwise
                     "url": item_link(f"{proj['identifier']}-{it.get('sequence_id')}")
                            or f"{WEB}/{WS_SLUG}/projects/{pid}/issues/{it['id']}",
                     "updated_at": it.get("updated_at") or ""})
    return rows

def me_from_app() -> tuple[str, str]:
    """(id, email) of whoever this run IS, asked of the app itself — a linked office has no token
    that names the account, and `--mine` has to mean the same thing in both offices."""
    out, code = http("GET", f"{BASE}/api/users/me/")
    if code == 200 and isinstance(out, dict):
        return str(out.get("id") or ""), str(out.get("email") or "")
    return "", ""


class Plane:
    #: for one read by project_items() (see ITEMS_DIR): `after`, the cursor its first page is asked from; `each`, called
    #: with every answered page and the cursor of the next (None: that was the last), True to stop there
    after = None
    each = None

    def __init__(self, key: str, me_id: str = "", me_email: str = ""):
        self.base = f"{BASE}/api/v1/workspaces/{WS_SLUG}"
        # No key = a request that is authenticated by the link's door instead (DGO-545/lnk-027).
        self.h = {"X-API-Key": key} if key else {}
        self.me_id = me_id
        self.me_email = me_email

    def call(self, method: str, path: str, body=None, timeout=None):
        sent = keyed(method, path, body)
        out, code = http(method, f"{self.base}{path}", sent, self.h, timeout=timeout)
        if sent is not body and (made := landed(out, code)):
            # this very write is in Plane already: an item is read back for its number, a comment is only its id
            log("כבר נכתב בניסיון קודם — לא נכתב שוב")
            return {"id": made} if path.endswith("/comments/") else self.call("GET", f"{path}{made}/")
        if code not in (200, 201, 204):
            if code == -1 and timeout is not None:
                READ.expired()          # this request went out on the READ's budget and it ran out
            sys.exit(f"[project-pln] {method} {path} → HTTP {code}: "
                     f"{out.get('error') if isinstance(out, dict) else out}")
        return out

    def page(self, path: str) -> list:
        """Every page, transparently — the public API paginates by cursor.

        A bare JSON ARRAY is an answer too. Most endpoints answer with the cursor envelope
        (`{"results": [...], "next_cursor": …}`), but some — the workspace's own `/members/` among
        them — answer with a plain list, and `(out or {}).get("results")` on a list raised
        `AttributeError: 'list' object has no attribute 'get'`. Measured 2026-10-09: it killed
        `tasks take` (the one verb that asks for a member's name) while list/show/start/done/comment
        all worked, so nothing pointed at the reader.

        Every request here is counted against the armed `READ` (see the class): the page size is
        PER_PAGE, the per-request timeout is what that read has left, and one answered page is one line
        of progress once the walk is slow. A walk that is not armed behaves exactly as it always did.
        """
        sep = "&" if "?" in path else "?"
        ask = f"{path}{sep}per_page={PER_PAGE}"
        shown = f"{self.base}{path}"          # what the person can open to see the same answer
        READ.url = shown                      # …and what the give-up message names, even if page 1 dies
        out = self.call("GET", ask + (f"&cursor={self.after}" if self.after else ""), timeout=READ.left())
        if isinstance(out, list):
            READ.step(shown, len(out))
            return out
        rows = list((out or {}).get("results") or [])
        READ.step(shown, len(rows))
        got = list(rows)
        while isinstance(out, dict) and out.get("next_page_results") and out.get("next_cursor"):
            if self.each and self.each(got, out["next_cursor"]):
                return rows                   # project_items(): it has what it needs from this read
            out = self.call("GET", f"{ask}&cursor={out['next_cursor']}", timeout=READ.left())
            if isinstance(out, list):
                rows += out
                READ.step(shown, len(out))
                got = out
                break
            got = list((out or {}).get("results") or [])
            rows += got
            READ.step(shown, len(got))
        if self.each:
            self.each(got, None)
        return rows


#: A project's items, paged once per PROCESS (keyed by the project id): one run of a verb, or one `batch`.
_ISSUES: dict = {}


class Usage(SystemExit):
    """A command refused for its own words: exits USAGE_REFUSED, and reads as its reason (`batch` prints it)."""

    def __init__(self, why: str):
        super().__init__(USAGE_REFUSED)
        self.why = why

    def __str__(self) -> str:
        return self.why


def refuse(line: str):
    """Refuse the command's own words: the line, and an exit that says no replay can change it."""
    print(line, file=sys.stderr)
    raise Usage(line)


def usage(why: str):
    refuse(f"[project-pln] tasks: {why}")


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip() if __doc__ else "")
        return 0
    verb, rest = argv[0], argv[1:]
    if verb == "item" and rest and rest[0] in ("new", "edit", "rm"):   # `item new|edit|rm`: the noun, then the verb
        verb, rest = rest[0], rest[1:]
    project = ""
    new_name = ""
    priority = ""
    due = ""          # `new|edit --due YYYY-MM-DD`, `edit --due none`: Plane's target_date (DGO-4175)
    new_module = ""   # `new --module <name>`: the module the item is made in (DGO-3753)
    slug = os.environ.get("PLANE_AS") or ""      # empty: default_identity() chooses by the verb (DGO-3629)
    want_mine = False
    assignee = ""
    state_filter = ""
    as_json = False
    with_modules = True   # `list --json` fills `module`; `--no-modules` leaves it "" and reads no module list (below)
    whole = False         # `list --whole`: every item read now, not only what changed since the last read (ITEMS_DIR)
    want_body = False
    want_comments = False   # `show --comments`: the item's comments too, every page (a read of its own)
    comment = ""
    ref = ""
    words = []  # what follows the ref, by POSITION: the files of `attach`, the labels of `label`, the items of `link`
    args = list(rest)
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            as_json = True
        elif a == "--no-modules":
            # `list --json` asks each module of the project for its items to fill `module` — ~205 requests on the
            # HP, ~4 min of a full core in project-pln for one list (DGO-3095, 2026-12-09 19:37–19:41). A caller
            # that never reads `module` (the Stop hook, work-left.py, on every session's stop) says so, and its
            # rows carry `module: ""`. The default stays as it was: other callers may read `module` (AGENTS.md rule 8)
            with_modules = False
        elif a == "--whole":
            whole = True
        elif a == "--body":
            want_body = True
        elif a == "--comments":
            want_comments = True
        elif a == "--mine":
            want_mine = True
        elif a in ("--project", "--assignee", "--state", "--comment", "--as", "--name", "--priority",
                   "--module", "--due") and i + 1 < len(args):
            val = args[i + 1]
            i += 1
            if a == "--name":
                new_name = val
            elif a == "--module":
                new_module = val.strip()
                if not new_module:   # an empty shell variable would make the item in no module, said by nothing
                    refuse("[project-pln] tasks: --module needs a module's name — nothing was changed")
            elif a == "--priority":
                priority = val
            elif a == "--due":
                due = val.strip()
                try:
                    good = due == "none" or datetime.date.fromisoformat(due).isoformat() == due
                except ValueError:
                    good = False
                if not good:
                    refuse(f"[project-pln] tasks: --due is a day, YYYY-MM-DD, or none — not {val!r}")
            elif a == "--project":
                project = val
            elif a == "--assignee":
                assignee = val
            elif a == "--state":
                state_filter = GROUP_ALIAS.get(val, val)
            elif a == "--comment":
                comment = val
            elif a == "--as":
                slug = val
        elif a.startswith("--"):
            # A flag this command does not know was dropped in silence, and ITS VALUE became the next
            # word: `tasks comment X --file r.html` posted the text «r.html» (2026-11-10, the drive
            # split: three reports went in as paths). Every caller in the repo uses the flags above
            # only (git grep, DGO-1727), so an unknown one is refused by name, before anything is sent.
            if a in ("--project", "--assignee", "--state", "--comment", "--as", "--name", "--priority", "--module", "--due"):
                usage(f"{a} needs a value")
            usage(f"unknown flag {a} — this command takes --project --assignee "
                     "--state --comment --as --name --priority --module --due --json --no-modules --whole --body --comments "
                     "--mine; a comment "
                     "from a "
                     "file is "
                     "`--comment @<file>`")
        elif not ref and a:
            ref = a
        elif a and not a.startswith("--"):
            words.append(a)
        i += 1

    # A comment whose whole text is `@<path>` is a file nobody read: the hook reads `@<file>` before the
    # applier runs, so one that reaches here was typed where no file is (or reached Plane another way). Seven
    # handoff comments went onto DGO-1849/1861 as bare paths and the work they carried never arrived (issues/
    # a-comment-given-as-at-file-…). Said loudly, first; refused once every caller is known not to rely on it
    # (AGENTS.md rule 8).
    said = comment or (" ".join(words) if verb == "comment" else "")
    if re.fullmatch(r"@\S+", said.strip()):
        log(f"WARNING: tasks {verb} {ref}: the comment is only «{said.strip()}» — a file that was not read, "
            "posted as typed. Write `--comment @<file>` with a file this dgo can read; this will be refused")

    # --name and --priority belong to `new` and `edit` alone, --module to `new`: taken by another verb they would be
    # dropped in silence, the very thing DGO-1727 closed for unknown flags — `batch` too, so this is asked before it
    # (its lines carry their own words; the second reader of DGO-3753 found `batch @f --module X` dropped the flag)
    if (new_name or priority or due) and verb not in ("new", "edit"):
        refuse(f"[project-pln] tasks {verb}: --name, --priority and --due are for `new` and `edit` only")
    if new_module and verb != "new":
        refuse(f"[project-pln] tasks {verb}: --module is for `new` only — an item already made goes in with "
                 "`tasks module <REF> <module name>`")

    if verb == "batch":
        # `tasks batch @actions.jsonl` — the hook puts the file's text where the ref would be. Each line
        # runs through the same verbs as the command line, in THIS process, so the project's items are
        # paged once for the whole batch (`_ISSUES`) instead of once per action: with N items at
        # 60 requests a minute, a triage of 200 items was 200 runs of minutes each (2026-11-03).
        if (ref or "").startswith("@"):
            sys.exit(f"[project-pln] batch {ref}: the file was not read — put `@<file>` right after `batch`")
        # split on "\n" only: splitlines() also cuts at U+2028/U+2029, which a comment may carry
        lines = [ln for ln in (ref or "").lstrip("﻿").split("\n") if ln.strip()]
        if not lines:
            sys.exit("[project-pln] tasks batch @<file.jsonl> — one {\"verb\",\"ref\",\"comment\"?,\"words\"?} per line")
        rc = 0
        for n, line in enumerate(lines, 1):
            try:
                act = json.loads(line)
            except ValueError as e:
                print(f"  #{n}: not JSON ({e}) — skipped")
                rc = 1
                continue
            if not isinstance(act, dict):
                print(f"  #{n}: not an object — skipped")
                rc = 1
                continue
            v, r, w = act.get("verb"), str(act.get("ref") or ""), act.get("words") or []
            if (v not in ("done", "start", "comment", "take", "label", "unlabel", "module", "link", "rm", "park")
                    or not re.fullmatch(r"[A-Z][A-Z0-9]*-\d+", r) or not isinstance(w, list)):
                print(f"  #{n}: {v} {r}: not a batch verb, a ref and a list of words — skipped")
                rc = 1
                continue
            one = [v, r] + [str(x) for x in w]
            if act.get("comment"):
                one += ["--comment", str(act["comment"])]
            if slug:                  # none given: each action chooses by its own verb (default_identity)
                one += ["--as", slug]
            at = len(KEPT)
            try:
                rc |= main(one) or 0
            except (SystemExit, Exception) as e:   # one item's failure is that item's, not the batch's
                print(f"  #{n}: {v} {r}: {e}")
                rc = 1
            KEPT[at:] = [(f"batch #{n}: {w}", t) for w, t in KEPT[at:]]
        return rc

    # `new` takes a PROJECT where the others take an item: `tasks new DGO "name"`, or `--project DGO "name"`.
    if verb == "new":
        pos = [x for x in [ref] + words if x]
        if pos and project and pos[0] == project:      # `new DGO "name" --project DGO`: the project, said twice
            pos = pos[1:]
        elif pos and not project:
            project, pos = pos[0], pos[1:]
        if new_name and pos:
            refuse(f"[project-pln] tasks new: the name is given twice (--name and «{' '.join(pos)}») — give it once")
        new_name = new_name or " ".join(pos)
        ref, words = "", []
        if not re.fullmatch(r"[A-Z][A-Z0-9]*", project or "") or not new_name.strip():
            refuse('[project-pln] tasks new <PROJECT> "name" [--comment "description" | --comment @file] '
                     '[--priority p] [--module "<module name>"]')
    if verb in ("edit", "rm", "park"):
        if words:
            refuse(f"[project-pln] tasks {verb} {ref}: «{' '.join(words)}» is not a flag's value — the name is "
                     "--name, the words are --comment")
        if project and ref and "-" in ref and ref.rsplit("-", 1)[0] != project:
            refuse(f"[project-pln] tasks {verb} {ref}: the ref names {ref.rsplit('-', 1)[0]}, not {project}")
    # What the DGO keeps is in the DGO's language (the owner, msg 4834, DGO-3486): its items' names and descriptions,
    # their comments and the reasons a verb carries — and the task updates the group reads from them. Under
    # PLN_CHECK_ONLY this run only says what Plane would keep, and stops before Plane: `check` judges it (stage 2,
    # refused; stage 1 warned here, 3edbcded3). The verbs are those that post their text: `take` and the rest drop it.
    if CHECK_ONLY:
        if verb in ("new", "edit") and new_name.strip():
            KEPT.append((f"tasks {verb} {ref or project} — the name", new_name))
        if said.strip() and verb in ("new", "edit", "comment", "rm", "park", "start", "done"):
            KEPT.append((f"tasks {verb} {ref or project} — "
                         + ("the description" if verb in ("new", "edit") else "the comment"), said))
        return 0
    if priority and priority not in ("urgent", "high", "medium", "low", "none"):
        refuse(f"[project-pln] tasks: --priority is urgent|high|medium|low|none, not {priority!r}")
    # A ref NAMES its project: `DGO-12` is in DGO. So `--project` is only needed to list, and a verb
    # that takes one item never has to be told twice which project it is in.
    if not project and ref and "-" in ref:
        project = ref.rsplit("-", 1)[0]
    # `list DGO` names its project the way `new DGO "name"` does. Without this the word was read as a ref with no
    # project in it, and the lookup asked for a project named "" (2026-12-14, the daily run's slice 9.10).
    if verb == "list" and not project and ref and "-" not in ref:
        project, ref = ref, ""
    # No project and no ref: this is "what is mine", and the answer is not "go and name a project".
    # Every project is searched and only the items assigned to me are kept — with `--assignee <name>`
    # the same rule applies to that person. A single project is a convenience default, never a
    # requirement the caller has to remember.
    all_projects = not project and not ref

    slug = slug or default_identity(verb)
    key, my_id, my_email = token_for(slug)
    if REMOTE and not my_id:
        my_id, my_email = me_from_app()
    p = Plane(key, my_id, my_email)
    projects = project_list(p)
    if all_projects:
        wanted = projects
    else:
        wanted = [x for x in projects if x.get("identifier") == project]
        if not wanted:                                         # created since the cache was written?
            projects = project_list(p, fresh=True)
            wanted = [x for x in projects if x.get("identifier") == project]
        if not wanted:
            said = (f"[project-pln] no project with identifier {project} (have: "
                    f"{', '.join(sorted(x.get('identifier','?') for x in projects))})")
            if not projects:                    # an empty list is no answer (an empty body, a lost membership): may pass
                sys.exit(said)
            # Plane listed its projects, fresh, and this is not one: final, as an item that does not exist is — a replay
            # can never send it, so the outbox sets it aside instead of holding every later write (msg 825's «DGO-1805,…»)
            print(said, file=sys.stderr)
            sys.exit(ANSWERED_REFUSED)
    if all_projects:
        # ONE ceiling for the whole sweep: with no `--project` this walks every project in the workspace
        # (5 here, ~N items), and a ceiling per project would bound nothing.
        READ.begin(f"items of {len(wanted)} projects")
        cols = []
        for x in wanted:
            cols += collect(p, x, want_mine, assignee, state_filter, with_modules=as_json and with_modules,
                            whole=whole)
        rows = sorted(cols, key=lambda r: (r["project"], int(r["ref"].rsplit("-", 1)[-1] or 0)))
        if as_json:
            print(json.dumps({"tasks": rows}, ensure_ascii=False))
        else:
            for r in rows:
                who = ", ".join(r["assignees"]) or "—"
                print(f"{r['ref']:>8}  {r['state']:<8} {r['priority']:<7} {who:<12} {r['name']}")
            print(f"  ({len(rows)} items across {len(wanted)} projects)")
        return 0
    proj = wanted[0]
    pid, P = proj["id"], f"/projects/{proj['id']}"
    states, labels, modules = project_meta(p, pid)
    people = {}

    def uid_name(uid: str) -> str:
        """A name for a bare assignee id. The workspace's member list is one request, cached."""
        if not people:
            people[""] = ""                   # read once, even when it answers nothing (a comment each must not re-ask)
            for m in p.page("/members/") or []:
                mem = m.get("member") or m.get("member_id") or m.get("id")
                if isinstance(mem, str):
                    people[mem] = m.get("display_name") or m.get("email") or mem[:8]
        return people.get(uid, uid[:8])

    def names_of(it: dict) -> list:
        """Assignee display names, from the EXPANDED objects when they are there.

        `?expand=assignees` is not a nicety: resolving each assignee id separately costs one request
        per person per item against a 60-req/min key. `/api/v1/users/<id>/` is not even a route in
        this build — that is why the first version printed a uuid prefix instead of a name.
        """
        out = []
        for a in (it.get("assignees") or []):
            if isinstance(a, dict):
                out.append(a.get("display_name") or a.get("email") or a.get("id", "")[:8])
            else:
                out.append(uid_name(a))
        return out

    def ids_of(it: dict) -> list:
        return [a if isinstance(a, str) else a.get("id") for a in (it.get("assignees") or [])]

    def app_link(iid: str) -> str:
        """The work item on Plane's own host — the address the app itself answers on."""
        return f"{WEB}/{WS_SLUG}/projects/{pid}/issues/{iid}"

    def console_link(ref: str) -> str:
        """The same work item, opened INSIDE the office, by its key (`item_link`)."""
        return item_link(ref)

    def shape(it: dict) -> dict:
        mod = module_of(it, modules, None)   # what the answer itself names; `show` asks the modules' lists
        return {"ref": f"{proj['identifier']}-{it.get('sequence_id')}", "id": it["id"],
                "project": proj["identifier"], "name": it.get("name", ""),
                "state": (it.get("state") or {}).get("name") if isinstance(it.get("state"), dict)
                         else next((s["name"] for s in states.values() if s["id"] == it.get("state")), ""),
                "group": (it.get("state") or {}).get("group") if isinstance(it.get("state"), dict)
                         else next((s["group"] for s in states.values() if s["id"] == it.get("state")), ""),
                "priority": it.get("priority") or "none",
                "labels": [labels.get(l if isinstance(l, str) else l.get("id"), "") for l in
                           (it.get("label_ids") or it.get("labels") or [])],
                "assignees": names_of(it),
                "module": mod,
                # a person's link (DGO-1433): `/go/<KEY>`; the console's own route stays readable as `console_url`
                "url": console_link(f"{proj['identifier']}-{it.get('sequence_id')}") or app_link(it["id"]),
                "console_url": console_link(f"{proj['identifier']}-{it.get('sequence_id')}"),
                "app_url": app_link(it["id"]),
                "updated_at": it.get("updated_at") or ""}

    def issues(query: str = "") -> list:
        """Every item of the project, paged ONCE per run (a `done` used to page them three times) — and
        once per `batch`, whose actions share this process (`_ISSUES`, keyed by the project + query).

        This is the read that can be minutes long, so it ARMS the deadline and the progress line: every
        verb below reaches it first, which is why nothing else has to remember to.

        `query` is left for a SERVER-SIDE filter, and on THIS edition there is none to give it: Plane
        CE answers `filters=`/`pql` with 400 ("PQL and structured filters are not supported on this
        Plane edition … filter results client-side"), measured 2026-11-04, so `list` still pages the
        whole project and filters here. One page is 18-43 s on a loaded host (see the issue), which is
        why every verb that needs ONE item must not come through here — `find()` does not."""
        key = pid + ("?" + query if query else "")
        if key not in _ISSUES:
            READ.begin(f"{proj['identifier']} items")
            q = f"{P}/issues/?expand=labels,assignees" + (f"&{query}" if query else "")
            _ISSUES[key] = list(p.page(q))
        return _ISSUES[key]

    def find(which: str) -> dict:
        """ONE item, ONE request: `/work-items/<PROJECT>-<n>/`.

        The old way resolved a ref by paging the project's `/issues/` and matching `sequence_id` — and
        Plane materialises the WHOLE project on every one of those requests (no LIMIT: every item,
        with its description blobs, paginated in Python), so `show` on DGO (1 340 items, per_page 50)
        needed 27 full passes. Measured 2026-11-04 on hp-laptop: one page 18-25 s, `show` minutes, and
        `show`/`done`/`comment` unusable. The identifier route answers the same item directly (3-7 s
        under the same load) and its payload already carries `state` as an object, which `shape()`
        reads. The paging path stays as the fallback: an office whose app predates the route, or a ref
        that is not `<PROJECT>-<n>`.
        """
        want = which.rsplit("-", 1)[-1]
        out, code = http("GET", f"{p.base}/work-items/{proj['identifier']}-{want}/", None, p.h)
        if code == 200 and isinstance(out, dict) and out.get("id"):
            return out
        if code == 404 and isinstance(out, dict) and "does not exist" in str(out.get("error") or ""):
            # Plane's OWN answer on the route: there is no such item. Measured 2026-12-07 on hp-laptop: DGO-3581 →
            # 404 «The requested resource does not exist.», while a route this edition lacks says «Page not found.»
            # and the door's 404 has no body. Paging the project to be sure was two passes of ~2 min each on the HP,
            # which a read's deadline cut as «gave up» — and hooks/tasks queues a «gave up» write as if Plane were
            # away: a comment on a msg id taken for an item ref (msg 3581) waited first in line for good, and every
            # later Plane write of the office waited behind it (DGO-3094). An answer, final: a replay cannot change it.
            say(f"no work item {which} in {proj['identifier']} — Plane answered «{out['error']}»")
            sys.exit(ANSWERED_REFUSED)
        for attempt in (0, 1):
            for it in issues():
                if str(it.get("sequence_id")) == want:
                    return it
            if attempt == 0 and any(k.split("?")[0] == pid for k in _ISSUES):
                for k in [k for k in _ISSUES if k.split("?")[0] == pid]:
                    del _ISSUES[k]       # paged earlier in this process: an item made since is not in it yet
        sys.exit(f"[project-pln] no work item {which} in {proj['identifier']}")

    def is_mine(it: dict) -> bool:
        """`--mine` matches the ACCOUNT, by id when the payload carries it and by address otherwise.

        Both are needed: an expanded assignee object carries `id` and `email`, a bare one carries only
        a uuid, and the vault instance records the account's address as well as its id — so a rename
        in Plane cannot silently turn "my tasks" into an empty list.
        """
        if my_id and my_id in ids_of(it):
            return True
        if not my_email:
            return False
        return any(isinstance(a, dict) and str(a.get("email") or "").lower() == my_email.lower()
                   for a in (it.get("assignees") or []))

    if verb == "list":
        # what changed since the last read on top of what is kept (project_items); `show` and the writes still find
        # their ONE item whole (find(), issues())
        READ.begin(f"{proj['identifier']} items")
        raw = project_items(p, pid, whole)
        if want_mine:
            raw = [it for it in raw if is_mine(it)]
        if assignee:
            want = assignee.strip().lower()
            raw = [it for it in raw if want in [n.lower() for n in names_of(it)]]
        rows = [shape(it) for it in raw]
        if state_filter:
            rows = [r for r in rows if r["group"] == state_filter]
        rows.sort(key=lambda r: int(r["ref"].rsplit("-", 1)[-1] or 0))
        if as_json and modules and with_modules:
            # the JSON carries `module` (the text list does not print it): from the modules' lists (DGO-962)
            members = module_members(p, pid, modules)
            for r in rows:
                r["module"] = r["module"] or members.get(str(r["id"]), "")
        if as_json:
            print(json.dumps({"tasks": rows}, ensure_ascii=False))
        else:
            for r in rows:
                who = ", ".join(r["assignees"]) or "—"
                print(f"{r['ref']:>8}  {r['state']:<8} {r['priority']:<7} {who:<12} {r['name']}")
            print(f"  ({len(rows)} items in {proj['identifier']})")
        return 0

    if verb == "show":
        if not ref:
            sys.exit("[project-pln] tasks show <REF>")
        it = find(ref)
        t = shape(it)
        t["due"] = it.get("target_date") or ""
        if not t["module"] and modules:
            t["module"] = module_members(p, pid, modules, want=str(t["id"])).get(str(t["id"]), "")   # DGO-962
        # the files on it — what the store confirmed, by the name and size the item shows
        got, code = http("GET", f"{p.base}{P}/issues/{t['id']}/issue-attachments/", None, p.h)
        t["files"] = [f"{(a.get('attributes') or {}).get('name') or a.get('id')} "
                      f"({(a.get('attributes') or {}).get('size') or 0} bytes)"
                      for a in (got if code == 200 and isinstance(got, list) else [])]
        if want_body:
            # the item's own words — a request quoted verbatim, a meeting's transcript — as plain text
            got, code = http("GET", f"{p.base}{P}/issues/{t['id']}/", None, p.h)
            body = got if code == 200 and isinstance(got, dict) else {}
            t["description"] = body.get("description_stripped") or html.unescape(
                re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", body.get("description_html") or "")).strip()
            t["description"] = re.sub(r"<[^>]+>", "", t["description"]).strip()
        if want_comments:
            # …its comments, oldest first, every page: «read the item and its comment» took eight rounds and ended in
            # Plane's database (issues/a-work-items-comments-cannot-be-read-from-the-tasks-cli.yaml). Its own flag, not
            # --body: the Stop hook runs `show --body` for each changed item, and must not pay these reads too.
            try:
                rows = p.page(f"{P}/issues/{t['id']}/comments/")
            except SystemExit as e:           # Plane refused: said as that, never «no comments»
                rows, t["comments_error"] = [], str(e.code or "Plane did not answer")[:200]
            t["comments"] = [{"at": utc_minute(c.get("created_at")),
                              "by": str((c.get("actor_detail") or {}).get("display_name")
                                        or (uid_name(c["actor"]) if isinstance(c.get("actor"), str) else "")),
                              "text": (c.get("comment_stripped") or html.unescape(re.sub(r"<[^>]+>", "", re.sub(
                                  r"<(br|/p|/li)[^>]*>", "\n", c.get("comment_html") or "")))).strip()}
                             for c in sorted(rows, key=lambda c: str(c.get("created_at") or ""))
                             if isinstance(c, dict)]
        if as_json:
            print(json.dumps({"tasks": [t]}, ensure_ascii=False))
        else:
            print(f"{t['ref']}  {t['name']}\n  state: {t['state']} ({t['group']})   priority: {t['priority']}"
                  f"{'   due: ' + t['due'] if t.get('due') else ''}"
                  f"\n  assignees: {', '.join(t['assignees']) or '—'}"
                  f"\n  labels: {', '.join(l for l in t['labels'] if l) or '—'}"
                  f"\n  module: {t['module'] or '—'}"
                  f"\n  files: {', '.join(t['files']) or '—'}\n  {t['url']}")
            if want_body:
                print("\n" + (t["description"] or "(no description)"))
            if want_comments:
                print(f"\ncomments: {t['comments_error']}" if t.get("comments_error") else
                      f"\ncomments ({len(t['comments'])}):" if t["comments"] else "\n(no comments)")
                for c in t["comments"]:
                    print(f"\n— {c['at']}  {c['by']}\n{c['text']}")
        return 0

    def para(text: str, sep: str = "") -> str:
        """Plain text as Plane's description/comment HTML, the one builder of both (DGO-3783): escaped, one paragraph
        per line; a run of `- ` lines is a list, a run of two or more `|` lines a table (a `|---|` row under the first
        makes it the head), and `**bold**` and `` `code` `` are marked on the escaped text, never bold inside code.
        Until 2026-12-19 a comment was posted as `<p>{body}</p>`: one paragraph, its newlines collapsed, its markdown
        raw on the owner's phone. `sep` goes between blocks, items and rows (a tab between cells): whitespace HTML
        does not draw, kept by Plane's `comment_stripped`, which removes tags with nothing in their place and which
        every reader reads first (tasks show, the relay, mcp, progress.py). A comment passes "\\n"; a description
        keeps "", as before."""
        def inline(s):   # quote=False: a quote is safe in a text node, and Plane's comment_stripped keeps entities
            return "".join(f"<code>{html.escape(x[1:-1], quote=False)}</code>" if n % 2   # the split's captured spans
                           else re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(x, quote=False))
                           for n, x in enumerate(re.split(r"(`[^`]+`)", s)))

        def cells(ln):
            return [c.strip() for c in ln.strip().strip("|").split("|")]

        def row_of(ln):
            return ln.lstrip().startswith("|") and ln.rstrip().endswith("|") and len(ln.strip()) > 1

        cell_sep = "\t" if sep else ""
        out, lines, i = [], text.split("\n"), 0
        while i < len(lines):
            ln = lines[i]
            if ln.lstrip().startswith("- "):
                items = []
                while i < len(lines) and lines[i].lstrip().startswith("- "):
                    items.append(f"<li>{inline(lines[i].lstrip()[2:])}</li>")
                    i += 1
                out.append("<ul>" + sep.join(items) + "</ul>")
            elif row_of(ln) and i + 1 < len(lines) and row_of(lines[i + 1]):
                rows = []
                while i < len(lines) and row_of(lines[i]):
                    rows.append(cells(lines[i]))
                    i += 1
                head = all(re.fullmatch(r":?-{3,}:?", c) for c in rows[1])
                body = rows[2:] if head else rows
                html_rows = ([("<tr>" + cell_sep.join(f"<th>{inline(c)}</th>" for c in rows[0]) + "</tr>")] if head else [])
                html_rows += ["<tr>" + cell_sep.join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body]
                out.append("<table>" + sep.join(html_rows) + "</table>")
            else:
                out.append(f"<p>{inline(ln)}</p>")
                i += 1
        return sep.join(out) or "<p></p>"

    if verb == "new":
        # A request is a work item first (AGENTS.md): before this verb, a new item went through a plan file
        # (DGO-1252 itself had to). The item is the request's own words; its link is printed, as every verb's.
        body = {"name": new_name.strip()[:255]}
        if comment:
            body["description_html"] = para(comment)
        if priority:
            body["priority"] = priority
        if due and due != "none":
            body["target_date"] = due
        # its module is found BEFORE the item is made: 665 open items of DGO were in no module on 12-24 (DGO-3753),
        # because `new` could not say one — and a wrong name makes nothing at all
        mid = module_by_name(p, P, pid, modules, proj["identifier"], new_module, final=True) if new_module else ""
        made = p.call("POST", f"{P}/issues/", body)
        new_ref = f"{proj['identifier']}-{made.get('sequence_id')}"
        log(f"{new_ref} created")
        t = shape(made)
        placed = ""
        if mid:
            try:
                place_in_module(p, P, pid, modules, made["id"], mid)
                placed = new_module
                log(f"{new_ref} in module «{new_module}»")
            except SystemExit as e:
                # the item IS made: its ref is said, and the exit is final — a replay (the outbox) would make a twin
                print(f"  {t['ref']}  {t['state']}  {t['url']}")
                print(f"[project-pln] {new_ref} was made, but is in no module: {e} — "
                      f"`tasks module {new_ref} {new_module}` puts it there", file=sys.stderr)
                sys.exit(ANSWERED_REFUSED)
        if as_json:
            print(json.dumps({"ok": True, **{k: t[k] for k in ("ref", "id", "state", "group", "url")},
                              **({"module": placed} if placed else {})}, ensure_ascii=False))
        else:
            print(f"  {t['ref']}  {t['state']}  {t['url']}")
        return 0

    if verb not in ("start", "done", "comment", "take", "attach", "label", "unlabel", "module", "link", "edit", "rm",
                    "park"):
        sys.exit(f"[project-pln] unknown verb {verb!r} — see ./dgo project-pln tasks --help")
    if not ref:
        sys.exit(f"[project-pln] tasks {verb} <REF>")

    it = find(ref)
    # The words after the ref (`words`, by position): the files of `attach`, the labels of `label`, the
    # items of `link` — never a flag's value (`--project MEET` made a label «MEET» while they were picked
    # by value, the second reader of DGO-1005).
    more = words
    if verb == "label":
        # A meeting that was read is `נותח` (DGO-1005: «a reference that you paid attention, and that you
        # transformed it into tasks»), after `הקלטה` and `תומלל`. Labels are ADDED by name, a name the
        # project does not have yet is created there, and none is ever taken off.
        names = [n.strip() for a in more for n in a.split(",") if n.strip()]
        if not names:
            sys.exit("[project-pln] tasks label <REF> <label>[,<label>…]")
        by_name = {v: k for k, v in labels.items()}
        have = [l if isinstance(l, str) else l.get("id") for l in (it.get("label_ids") or it.get("labels") or [])]
        for n in names:
            if n not in by_name:
                # The list is a cache (30 min): a label made since — by the owner, or by another office —
                # is read fresh once before one is made, or Plane refuses the second as a duplicate.
                by_name.update({l["name"]: l["id"] for l in cached(f"{pid}:labels", lambda: p.page(f"{P}/labels/"), fresh=True)})
            if n not in by_name:
                # --olive of the one palette (theme-tokens.css): a label's colour is a field of Plane, where
                # no token can be named, so the palette's value is written (G82 counts no other).
                by_name[n] = p.call("POST", f"{P}/labels/", {"name": n, "color": "#56693f"})["id"]
                cached(f"{pid}:labels", lambda: p.page(f"{P}/labels/"), fresh=True)
            if by_name[n] not in have:
                have.append(by_name[n])
        p.call("PATCH", f"{P}/issues/{it['id']}/", {"labels": have})
        it["label_ids"] = it["labels"] = have          # the cached item, for the next action of a `batch`
        log(f"{ref} labelled {', '.join(names)}")
        if as_json:
            print(json.dumps({"ok": True, "ref": ref, "labels": names}, ensure_ascii=False))
        return 0
    if verb == "module":
        # An item into a module of its project, by the module's name (DGO-3322's run, 2026-12-14: 489 open items had
        # none, and no verb could put one in — the plan's step 1). Only an EXISTING module: a typo never makes one.
        name = " ".join(more).strip()
        if not name:
            sys.exit("[project-pln] tasks module <REF> <module name>")
        place_in_module(p, P, pid, modules, it["id"], module_by_name(p, P, pid, modules, proj["identifier"], name))
        log(f"{ref} in module «{name}»")
        if as_json:
            print(json.dumps({"ok": True, "ref": ref, "module": name}, ensure_ascii=False))
        return 0
    if verb == "unlabel":
        # The deliberate inverse of `label`, by name: only the labels named are taken off, never all of them.
        # A label put on wrongly is otherwise there for good (the owner's order, 2026-11-02, DGO-1117).
        names = [n.strip() for a in more for n in a.split(",") if n.strip()]
        if not names:
            sys.exit("[project-pln] tasks unlabel <REF> <label>[,<label>…]")
        by_name = {v: k for k, v in labels.items()}
        drop = {by_name[n] for n in names if n in by_name}
        have = [l if isinstance(l, str) else l.get("id") for l in (it.get("label_ids") or it.get("labels") or [])]
        keep = [l for l in have if l not in drop]
        if len(keep) != len(have):
            p.call("PATCH", f"{P}/issues/{it['id']}/", {"labels": keep})
            it["label_ids"] = it["labels"] = keep      # the cached item, for the next action of a `batch`
        log(f"{ref} unlabelled {', '.join(names)} ({len(have) - len(keep)} removed)")
        if as_json:
            print(json.dumps({"ok": True, "ref": ref, "removed": len(have) - len(keep)}, ensure_ascii=False))
        return 0
    if verb == "link":
        # A meeting and every item opened from it, RELATED: Plane's `relates_to` is symmetric, so each side
        # shows the other in its own Relations, in any project (DGO-1005: «all the tickets created from
        # that meeting linked to that meeting»). A ref is resolved by its identifier, one request each; an
        # item already related is not related twice.
        if not more:
            sys.exit("[project-pln] tasks link <REF> <REF> [<REF>…]")
        R = f"{P}/work-items/{it['id']}/relations/"
        known = p.call("GET", R)
        known = {str(x.get("issue_id")) for x in (known.get("relates_to") or [])} if isinstance(known, dict) else set()
        new = []
        for o in more:
            got, code = http("GET", f"{p.base}/work-items/{o}/", None, p.h)
            if code != 200 or not isinstance(got, dict) or not got.get("id"):
                sys.exit(f"[project-pln] no work item {o} (HTTP {code})")
            if str(got["id"]) != str(it["id"]) and str(got["id"]) not in known and str(got["id"]) not in new:
                new.append(str(got["id"]))
        if new:
            p.call("POST", R, {"relation_type": "relates_to", "issues": new})
        log(f"{ref} relates to {', '.join(more)} ({len(new)} new)")
        if as_json:
            print(json.dumps({"ok": True, "ref": ref, "related": more, "new": len(new)}, ensure_ascii=False))
        return 0
    if verb == "attach":
        # A request's files belong ON its work item (the owner, 2026-10-07): Plane signs a form for
        # each, the file goes to the store through it, and the item is told it arrived — the same
        # three steps its own screen takes. The paths are this container's (hooks/tasks brings them).
        # …and NOT the value of a flag: `--as azaria` is two arguments, and the second is a name, not
        # a file (measured 2026-10-08: `attach DGO-500 --as azaria shot.png` tried to open `azaria`).
        # Each file is its own: one that Plane or the store refuses is said by its name and the reason, and the
        # rest still go (DGO-1628: Plane takes no .html, the first file of three was a mock, and the run ended
        # there — the two sheets after it never went, and the one line named an API path, not a file). The exit
        # says whether ALL of them landed: 0; ANSWERED_REFUSED when Plane answered and refused some for good; 1 when a
        # refusal may pass another time (`final()` below). Only a
        # Plane that does not ANSWER stops the run, with the words hooks/tasks keeps the write by (nothing after
        # it would get through either).
        paths = words
        if not paths:
            sys.exit("[project-pln] tasks attach <REF> <file> [<file>…]")
        A = f"{P}/issues/{it['id']}/issue-attachments/"

        def no_answer(method: str, path: str, out) -> None:
            sys.exit(f"[project-pln] {method} {path} → HTTP -1: {out.get('error') if isinstance(out, dict) else out}")

        def said(out) -> str:
            """Plane's own words: its refusals are JSON inside the error text `http()` keeps."""
            words_ = out.get("error") if isinstance(out, dict) else out
            try:
                inner = json.loads(words_)
                words_ = (inner.get("error") or inner.get("detail") or words_) if isinstance(inner, dict) else words_
            except (TypeError, ValueError):
                pass
            return str(words_ or "")[:200]

        def final(code: int, out=None) -> bool:
            """A refusal that sending again cannot change: Plane or its store ANSWERED, and about the file (a type
            it takes not, a size). A door between routes (an empty 404), a restart (5xx), a limit (408, 429), a
            sign-in (401, 403) and no answer (-1) pass — a replay that meets one keeps the write (the second
            reader of DGO-1628: a replay runs just as the path comes back, which is when these are seen)."""
            if code in (401, 403, 408, 429) or not 400 <= code < 500:
                return False
            return not (code == 404 and said(out).startswith("the door answered 404 with no body"))

        # What is on the item already, by name and size: a kept attach that the outbox replays, or a person who
        # runs it again after one file was refused, must not put the files that landed there a second time.
        # Plane lists only files whose upload it confirmed. (A name Plane cleans — `..`, a leading dot — never
        # matches, so such a file is sent again; a DIFFERENT file of the same name and size is taken as there.)
        got, code = http("GET", f"{p.base}{A}", None, p.h)
        if code == -1:
            no_answer("GET", A, got)
        if code != 200 or not isinstance(got, list):
            log(f"what is on {ref} already could not be read (HTTP {code}) — every file is sent")

        def size_of(a: dict) -> int:
            try:
                return int((a.get("attributes") or {}).get("size") or 0)
            except (TypeError, ValueError):
                return -1
        have = {((a.get("attributes") or {}).get("name"), size_of(a))
                for a in (got if code == 200 and isinstance(got, list) else []) if isinstance(a, dict)}
        landed, refused, passing = [], [], False   # passing: a failure that may not be one next time
        for path in paths:
            name = os.path.basename(path)
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            try:
                with open(path, "rb") as f:
                    blob = f.read()
            except OSError as e:
                refused.append({"name": name, "why": f"it cannot be read here ({e.strerror or e})"})
                log(f"{name}: NOT attached — {refused[-1]['why']}")
                continue
            if (name, len(blob)) in have:
                landed.append(name)
                log(f"{name} ({len(blob)} bytes) is on {ref} already")
                continue
            made, code = http("POST", f"{p.base}{A}", {"name": name, "size": len(blob), "type": kind}, p.h)
            if code == -1:
                no_answer("POST", A, made)
            why, last = "", True
            if code not in (200, 201, 204) or not isinstance(made, dict) or not made.get("asset_id"):
                why, last = f"Plane refused it (HTTP {code}: {said(made)})", final(code, made)
            else:
                form = made.get("upload_data") or {}
                up = upload(form.get("url") or "", form.get("fields") or {}, kind, blob)
                if up not in (200, 201, 204):
                    # (a 404 from the store is never about the file — it is the link door between routes,
                    # whose empty body upload() does not keep: it passes, like the API's own)
                    why, last = f"the store did not take it (HTTP {up})", final(up) and up != 404
                else:
                    done_out, done = http("PATCH", f"{p.base}{A}{made['asset_id']}/", {}, p.h)
                    if done == -1:
                        no_answer("PATCH", f"{A}{made['asset_id']}/", done_out)
                    if done not in (200, 201, 204):
                        why, last = f"Plane did not confirm it (HTTP {done}: {said(done_out)})", final(done, done_out)
            if why:
                passing = passing or not last
                if not last:
                    why += " — send it again later"
                refused.append({"name": name, "why": why})
                log(f"{name}: NOT attached — {why}")
                continue
            have.add((name, len(blob)))
            landed.append(name)
            log(f"{name} ({len(blob)} bytes) is on {ref}")
        t = shape(it)
        if as_json:
            print(json.dumps({"ok": not refused, "ref": ref, "attached": len(landed), "files": landed,
                              "refused": refused, "url": t["url"]}, ensure_ascii=False))
        elif refused:
            print(f"  {t['ref']}  {len(landed)} of {len(paths)} file(s) attached — not: "
                  f"{', '.join(r['name'] for r in refused)}  {t['url']}")
        else:
            print(f"  {t['ref']}  {len(landed)} file(s) attached  {t['url']}")
        # 0: all of them are on it. ANSWERED_REFUSED: the rest are, and every refusal is final — a replay lets it go.
        # 1: something may yet go another time — a replay keeps the write, a person reads the line above.
        return 0 if not refused else 1 if passing else ANSWERED_REFUSED
    if verb == "comment":
        # the words after the ref, never a flag's VALUE: joining every non-flag argument made `--as azaria`
        # part of the comment ("… azaria"), and a batch action without text post its slug alone
        body = comment or " ".join(words)
        if not body:
            sys.exit("[project-pln] tasks comment <REF> \"…\"")
        p.call("POST", f"{P}/issues/{it['id']}/comments/", {"comment_html": para(body, "\n")})
        log(f"commented on {ref}")
        if as_json:
            print(json.dumps({"ok": True, "ref": ref, "comment": body}, ensure_ascii=False))
        return 0

    if verb == "edit":
        change = {}
        if new_name.strip():
            change["name"] = new_name.strip()[:255]
        if priority:
            change["priority"] = priority
        if due:
            change["target_date"] = None if due == "none" else due
        if comment:
            # the words being replaced are kept ON the item first: a request quoted verbatim must never be lost
            # to an edit (the owner's own words are the brief, AGENTS.md)
            got, code = http("GET", f"{p.base}{P}/issues/{it['id']}/", None, p.h)
            if code != 200 or not isinstance(got, dict) or "description_html" not in got:
                # an answer without the field is not «no description»: what is there could not be kept
                sys.exit(f"[project-pln] {ref}: its description could not be read (HTTP {code}), so it is not replaced")
            old = got.get("description_html") or ""
            if old.strip() and old.strip() not in ("<p></p>", "<p><br></p>"):   # an image alone is words too
                p.call("POST", f"{P}/issues/{it['id']}/comments/",
                       {"comment_html": "<p>%s</p>\n" % (BEFORE_EDIT.get(LANGUAGE) or BEFORE_EDIT["he"]) + old})
            change["description_html"] = para(comment)
        if not change:
            sys.exit('[project-pln] tasks edit <REF> [--name "…"] [--priority p] [--due YYYY-MM-DD|none] '
                     '[--comment "new description" | --comment @file]')
        p.call("PATCH", f"{P}/issues/{it['id']}/", change)
        log(f"{ref} edited: {', '.join(k.replace('_html', '') for k in change)}")
    elif verb == "rm":
        # Never a delete (an item's history, its files and its relations would go with it): the project's
        # cancelled state, with the reason on the item — `tasks start` brings it back.
        if not comment:
            sys.exit('[project-pln] tasks rm <REF> --comment "why" — an item is cancelled with its reason, never deleted')
        st = states.get("cancelled")
        if not st:
            sys.exit(f"[project-pln] {proj['identifier']} has no state in group cancelled — nothing was changed")
        # the reason first: if the second request fails, the item says why it was to be cancelled, and is not
        # cancelled with no reason
        p.call("POST", f"{P}/issues/{it['id']}/comments/", {"comment_html": para(comment, "\n")})
        p.call("PATCH", f"{P}/issues/{it['id']}/", {"state": st["id"]})
        log(f"{ref} → {st['name']} (cancelled), with the reason")
    elif verb == "park":
        # Out of «started» with its reason, NOT cancelled (DGO-3095, 2026-12-10 03:02): the hourly «likely» sweep found
        # items started for days that nobody works now (DGO-1084), and the only verbs were done, rm and start — so a
        # verdict could only be a comment, and «started» kept lying. Back to the queue: unstarted, else backlog.
        if not comment:
            sys.exit('[project-pln] tasks park <REF> --comment "why" — an item leaves «started» with its reason')
        st = states.get("unstarted") or states.get("backlog")
        if not st:
            sys.exit(f"[project-pln] {proj['identifier']} has no state in group unstarted or backlog — nothing was changed")
        p.call("POST", f"{P}/issues/{it['id']}/comments/", {"comment_html": para(comment, "\n")})   # the reason first, as rm
        p.call("PATCH", f"{P}/issues/{it['id']}/", {"state": st["id"]})
        log(f"{ref} → {st['name']} ({st.get('group')}), with the reason")
    elif verb == "take":
        mine = [my_id] if my_id else []
        others = ids_of(it)
        p.call("PATCH", f"{P}/issues/{it['id']}/", {"assignees": others + mine})
        it["assignees"] = others + mine                # the cached item, for the next action of a `batch`
        log(f"{ref} assigned to {uid_name(my_id) if my_id else slug}")
    else:
        group = "started" if verb == "start" else "completed"
        st = states.get(group)
        if not st:
            sys.exit(f"[project-pln] {proj['identifier']} has no state in group {group}")
        p.call("PATCH", f"{P}/issues/{it['id']}/", {"state": st["id"]})
        log(f"{ref} → {st['name']} ({group})")
        if comment:
            p.call("POST", f"{P}/issues/{it['id']}/comments/", {"comment_html": para(comment, "\n")})
            log("…with the closing comment")
    # the state AFTER the change: one direct read of this item, not another page through all of them
    fresh, code = http("GET", f"{p.base}{P}/issues/{it['id']}/?expand=labels,assignees", None, p.h)
    after = shape(fresh if code == 200 and isinstance(fresh, dict) and fresh.get("id") else it)
    if as_json:
        print(json.dumps({"ok": True, **{k: after[k] for k in ("ref", "id", "state", "group", "url")}},
                         ensure_ascii=False))
    else:
        print(f"  {after['ref']}  {after['state']}  {after['url']}")
    return 0


def check(argv: list[str]) -> int:
    """PLN_CHECK_ONLY — is what this write keeps in the DGO's language? Asked by the hook on its own machine, before
    any path or queue; nothing is sent. 0; or LANGUAGE_REFUSED, the refusal said once for every part (each of a
    batch's lines by its number) — and for a comment whose head says it was written later than the clock
    (kept_language.stamp_ahead, DGO-3829), each by its stamp: a dated one only, since the hub asks this again of a
    replay it cannot tell from a write; 2 when the rule is not beside this file (the hook says so and lets the write
    go)."""
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            main(argv)
        except SystemExit:
            pass                                       # a usage error is the run's own to say, as it always was
    here = os.path.dirname(os.path.abspath(globals().get("__file__") or "."))
    if not os.path.isfile(os.path.join(here, "kept_language.py")):
        print(f"[project-pln] the language rule is not beside tasks.py ({here}) — not checked")
        return 2
    sys.path.insert(0, here)
    import kept_language
    lang = kept_language.declared()
    said = [kept_language.stamp_refusal(lang, where, got) for where, text in KEPT
            if where.endswith("— the comment") for got in [kept_language.stamp_ahead(text, bare=False)] if got]
    bad = [(where, text) for where, text in KEPT if kept_language.foreign(text, lang)]
    if bad:
        said.append(kept_language.refusal(lang, "; ".join(w for w, _ in bad), " ".join(t for _, t in bad)))
    if not said:
        return 0
    for s in said:
        print("[project-pln] " + s)
    return LANGUAGE_REFUSED


if __name__ == "__main__":
    sys.exit(check(sys.argv[1:]) if CHECK_ONLY else main(sys.argv[1:]))
