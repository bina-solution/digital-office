"""spans.py — this office's work items, as spans the ‏כל מקביל timeline can draw  (DGO-10)

    GET /timeline/spans?since=<unix_ms>   →   {"spans": [ … ]}
    GET /search/items[?project=MEET|?skip=MEET][&offset=&limit=]   →   {"items": [ … ]}   every item kept, for
        «חיפוש» (DGO-4127) and nobody else: its container's address (search_peer)
    GET /timeline/standing   →   which work moves and which only says it does (standing.py, msg 9428)
    GET /timeline/book, /timeline/book.json, /.well-known/world.json   →   every project as a book (book.py, DGO-4674)

WHY IT LIVES IN THE APP. ‏כל מקביל shows one picture of "who is doing what, when"; a service that knows
WHEN something started and WHEN it ended beside the agent who did it belongs next to what it shows.
A task in Plane has exactly that shape — one work item, one actor, a start and an end — so the timeline
does not need Plane's database or its UI: it needs one honest feed, and this is it.

THE CONTRACT (frozen by the timeline session's comment on DGO-10, comment ee50afb8):

    {"spans": [{"id": <stable string>, "svc": "DGO-12 · הכותרת", "svcid": "<item uuid>",
                "label": "DGO-12", "status": "running|ok", "s": <unix ms>, "e": <unix ms|null>,
                "meta": {"project", "module", "assignees", "priority", "state"}}]}

* times are **unix milliseconds**; `e` is null while the span is open;
* `since` is **incremental**: only spans touched after that timestamp are returned, so a poller can
  ask for the delta;
* `svc` is "<ref> · <title>" and `svcid` is the item's uuid — one span per work item, not one per
  agent, because the ITEM is what the timeline draws a bar for.

WHERE THE TIMES COME FROM, stated plainly because it decides how much the picture can be trusted:
the item's own record. `completed_at` closes a finished span; an item still in a `started` state is
open from the moment of its LAST transition (Plane's `updated_at` for that state) — a transition
history is not exposed by the public API, so a span's start is exact for "how long has this been in
progress", and a project's past is not reconstructed retroactively. `meta.state` carries the way to
verify it: the state the item is in now.
"""
from __future__ import annotations

import html
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# The office's ONE flow.v1 publisher, mounted at /opt/dgo by the compose file: a work item that MOVED between two
# builds — in Plane's own screen or by any verb — is told on dgo:flow:project-pln (`tell_moves`, DGO-1885). No
# publisher mounted (an image run on its own) is no stream, and the feed is what it was.
sys.path.insert(0, "/opt/dgo")
try:
    import flowpub
except ImportError:                                                  # noqa: BLE001 — the stream is optional
    flowpub = None
# The books stand beside this file: in the checkout, and in the folder of it that is mounted into the container. Run where they
# are not (an older image's own copy of this file), the feed is what it was and the books answer 404.
sys.path.append("/app/proxy")
try:
    import book
except ImportError:                                                  # noqa: BLE001
    book = None
try:
    import standing
except ImportError:
    standing = None

PORT = int(os.environ.get("PLANE_SPANS_PORT", "3006"))
BASE = (os.environ.get("PLANE_API_URL") or "http://127.0.0.1").rstrip("/")
VAULT = (os.environ.get("CONNECTIONS_URL") or "http://connections:8990").rstrip("/")
WS = os.environ.get("PLANE_WORKSPACE") or "bina"
DEFAULT_PROJECTS = [p.strip() for p in (os.environ.get("PLANE_SPANS_PROJECTS") or "").split(",") if p.strip()]
# Never two builds closer than this. 30 s while every build read every item (a pause of N × the build was the only
# rest Plane got); 300 since a build reads what changed (DGO-3095): a build of seconds times N was otherwise a build
# every minute or two, all day, for a picture nobody needs fresher than five minutes — and still fresher than the
# half hour a whole build every 8 × 231 s gave it.
CACHE_SECONDS = float(os.environ.get("PLANE_SPANS_CACHE", "300"))
# A rebuild reads every item of every project through Plane's own API, and that read IS the load. Measured
# 2026-11-17 on the HP: one build took 231 s, so a fixed 30 s pause after it kept Plane busy with this feed
# ~88% of the time, and every agent's `tasks show`/`list` queued behind it (DGO-1340). So the pause scales
# with the build: the next one starts no sooner than this many times the last one's length after it ended
# (never sooner than CACHE_SECONDS), which holds this feed to about 1/(1+N) of Plane on an office of any size.
REBUILD_SPACING = float(os.environ.get("PLANE_SPANS_SPACING", "4"))
# …and never later than this: the group hears of an item that moved from the build that sees it (`tell_moves`), and one
# first build of 22 minutes at spacing 8 held the next back three hours, on 2026-12-29, with nothing told (msg 9428)
PAUSE_MAX = float(os.environ.get("PLANE_SPANS_PAUSE_MAX", "1800"))
# The last good build's span ids and when it began (unix ms), as `_cache` has them: kept on the disk too, so the first
# build after a restart tells what moved since, as if the feed had never stopped. In memory alone they were lost at every start: 48 of the 61 items finished in the 24
# hours before msg 9428 were told to nobody.
TOLD = os.environ.get("PLANE_SPANS_TOLD", "/app/data/spans-told.json")

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "spans": [], "tried": 0.0, "took": 0.0, "ids": None, "ids_at": 0}
#: the most moves one build tells one by one; more is one line (a first build after a long stop, a bulk edit)
TELL_MAX = int(os.environ.get("PLANE_FLOW_TELL_MAX", "50"))
APP = "project-pln"
# One rebuild at a time, however many pollers — the FIRST one too. The timeline gives up on a call after 25 s
# (SPAN_SOURCE_TIMEOUT_S) and asks again 5 s later, while the request thread it left keeps building; with the
# first build unguarded, a restart ran ~8 full builds side by side on the HP (2026-11-17, DGO-1340).
_refreshing = threading.Event()


def log(msg: str) -> None:
    print(f"[project-pln/spans] {msg}", flush=True)


def http(method: str, url: str, body=None, headers=None, tries: int = 4):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read().decode("utf-8", "replace")
            return (json.loads(raw) if raw.strip() else {}), r.status
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries - 1:
                time.sleep(4 * (attempt + 1))
                continue
            return {"error": e.read().decode("utf-8", "replace")[:200]}, e.code
        except Exception as e:                                       # noqa: BLE001
            if attempt < tries - 1:
                time.sleep(2)
                continue
            return {"error": f"{type(e).__name__}: {e}"}, -1
    return {"error": "giving up"}, -1


def token() -> str:
    tok = os.environ.get("PLANE_LOCAL_API_TOKEN")
    if tok:
        return tok
    out, code = http("GET", f"{VAULT}/api/instances/plane_local_api_token-local/secret")
    sec = (out or {}).get("secret") or {}
    if not sec.get("token"):
        log(f"no API key from the credential plane (HTTP {code})")
        return ""
    return sec["token"]


def ms(value) -> int | None:
    """Plane's timestamps are ISO-8601 with an offset; the contract wants unix milliseconds."""
    if not value:
        return None
    try:
        import datetime
        return int(datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:                                                # noqa: BLE001
        return None


def page(key: str, path: str, until_ms: int | None = None) -> list | None:
    """Every page, transparently — or `None` when Plane could not be read at all.

    `None` and `[]` are different answers and the difference is the whole reason this returns one:
    an empty list means "Plane says there is nothing here", `None` means "I could not ask". Caching
    the second as if it were the first is how a slow API turns into a timeline that reads "nothing
    is happening" — measured 2026-10-01, when a loaded engine made `/projects/` answer in 71s while
    the request timeout was 20s and the endpoint reported zero spans with a straight face.

    `until_ms`, for rows asked newest first (`order_by=-updated_at`): the pages down to the first row updated before
    it, and no further — every row after it is older still.
    """
    sep = "&" if "?" in path else "?"
    out, code = http("GET", f"{BASE}/api/v1/workspaces/{WS}{path}{sep}per_page=100",
                     headers={"X-API-Key": key})
    if code not in (200, 201):
        return None
    if not isinstance(out, dict):                                    # a body we cannot read
        return None
    rows = list(out.get("results") or [])
    older = lambda got: until_ms is not None and bool(got) and (ms(got[-1].get("updated_at")) or 0) < until_ms
    while out.get("next_page_results") and out.get("next_cursor") and not older(rows):
        out, code = http("GET", f"{BASE}/api/v1/workspaces/{WS}{path}{sep}per_page=100"
                                 f"&cursor={out['next_cursor']}", headers={"X-API-Key": key})
        if code not in (200, 201) or not isinstance(out, dict):
            # Some pages are not all of them: a partial read would be KEPT as the whole project until the next whole
            # read (six hours — project_rows), or taken for all that changed, its watermark moved past the rest. Before
            # DGO-3095 the rows read so far were returned, and the hole lasted one build (the second reader).
            return None
        rows += list(out.get("results") or [])
    return rows


# A project's items, kept between builds (DGO-3095). Every page of a project's items costs Plane about the same,
# whatever the page's size: its list counts sub-items, links and attachments for every item of the project before it
# pages. A build that read every item every time read DGO's 3,099 in 31 such pages, and with the control centre and the
# company page reading the same way, Plane and its database averaged two thirds of a core with nobody looking (32.7% +
# 33.0%, the HP, 2026-12-09 14:23–14:53). So a project is read whole on the first build and every FULL_EVERY seconds; in
# between, only the items Plane changed since the newest change it has already read (Plane's own `updated_at`, never this
# reader's clock; less OVERLAP_MS, for a save that took its time to land), newest first — one page in an ordinary five
# minutes — merged into what was kept.
# - The whole read is newest first too. It takes minutes; in Plane's own order (newest made first) a page read late can
#   hold an item changed after an earlier page was read, and its stamp would carry the mark past that earlier item's
#   change. Newest first, an item changed during the read moves above the pages already read: the mark is the newest
#   stamp of the read's first page, and every later change is newer than it (the second reader).
# - A whole read that fails keeps what was kept: what changed is read as on any build, and the whole read is tried
#   again in WHOLE_RETRY seconds — the timeline never freezes on the one read Plane finds hardest.
# - States are read every build (one small page: a state renamed or moved to another group shows at once); modules
#   when a changed item names one that is not kept, and at every whole read.
# - Put right only at the next whole read: what moves no item's `updated_at` (an item deleted or archived, a module
#   renamed), and a row an offset page skipped because one before it left the list as it was read.
FULL_EVERY = float(os.environ.get("PLANE_SPANS_FULL_EVERY") or 6 * 3600)
WHOLE_RETRY = 1800.0
OVERLAP_MS = 120_000
_kept: dict = {}          # project id → {"items": {id: row}, "states": [...], "modules": [...], "full": s, "mark": ms}


def _newest(rows: list, mark: int = 0) -> int:
    """The newest `updated_at` among `rows` (unix ms), never under `mark`."""
    return max([mark] + [ms(r.get("updated_at")) or 0 for r in rows])


def _module_ids(it: dict) -> list:
    return [m if isinstance(m, str) else (m.get("module_id") or m.get("id")) for m in (it.get("module_ids") or [])]


_members: dict = {}       # item id → the ids of the modules it is in, as the last read of them said


def _reader(connect=None):
    """A session with Plane's database that can write nothing."""
    if connect is None:
        import psycopg                                               # Plane's own driver, in the image (dbstats.py)
        connect = psycopg.connect
    return connect(os.environ["DATABASE_URL"], autocommit=True, connect_timeout=10, keepalives=1, keepalives_idle=15,
                   keepalives_interval=5, keepalives_count=4, tcp_user_timeout=60000,      # a database that went away does not hold the feed for ever
                   options="-c default_transaction_read_only=on -c statement_timeout=120000")


# An item as the public list gives it, the fields this feed and the books read; who is left out is whom Plane's own list leaves out
# (`IssueManager`, plane/db/models/issue.py): a draft, an archived one, one that waits in the triage, one of an archived project.
# `description_stripped` stays empty, as the list leaves it: Plane's glues the last word of a paragraph to the first of the next, and
# neither is found then; `_text` takes the words from the html.
_FIELDS = ("id", "name", "description_html", "description_stripped", "state", "sequence_id", "priority", "parent", "created_by", "created_at",
           "updated_at", "completed_at", "start_date", "target_date", "archived_at", "deleted_at", "is_draft", "assignees", "labels")
_ITEMS = """SELECT i.id::text, i.name, i.description_html, NULL, i.state_id::text, i.sequence_id, i.priority, i.parent_id::text,
  i.created_by_id::text, i.created_at, i.updated_at, i.completed_at, i.start_date, i.target_date, i.archived_at, i.deleted_at, i.is_draft,
  (SELECT json_agg(json_build_object('id', u.id, 'display_name', u.display_name, 'first_name', u.first_name, 'last_name', u.last_name,
     'email', u.email) ORDER BY a.created_at) FROM issue_assignees a JOIN users u ON u.id = a.assignee_id WHERE a.issue_id = i.id AND a.deleted_at IS NULL),
  (SELECT json_agg(json_build_object('id', l.id, 'name', l.name, 'color', l.color) ORDER BY t.created_at)
     FROM issue_labels t JOIN labels l ON l.id = t.label_id WHERE t.issue_id = i.id AND t.deleted_at IS NULL AND l.deleted_at IS NULL)
  FROM issues i JOIN projects p ON p.id = i.project_id JOIN workspaces w ON w.id = i.workspace_id LEFT JOIN states s ON s.id = i.state_id
  WHERE i.project_id = %s AND w.slug = %s AND i.updated_at >= to_timestamp(%s) AND i.deleted_at IS NULL AND i.archived_at IS NULL
    AND NOT i.is_draft AND p.archived_at IS NULL AND s."group" IS DISTINCT FROM 'triage' ORDER BY i.updated_at DESC"""


def items_of(key: str, pid: str, since_ms: int | None = None, connect=None) -> list | None:
    """A project's items, or those changed since, newest first: from Plane's own tables in one question, and by its public list only where
    they are not reached. That list is a page for every hundred: DGO's N items are 48 of them, and on the HP at its busiest
    (2026-12-29, load 110) one did not come in a minute four times over, so the first build after a start failed, and the pause after it
    left the timeline, the search and the books with nothing for 40 minutes. The tables answer the whole workspace in 1.8 s (DGO-4674)."""
    if os.environ.get("DATABASE_URL"):
        try:
            with _reader(connect) as conn:
                rows = [dict(zip(_FIELDS, r)) for r in conn.execute(_ITEMS, (pid, WS, (since_ms or 0) / 1000))]
            for it in rows:
                it.update({k: v.isoformat() for k, v in it.items() if hasattr(v, "isoformat")}, assignees=it["assignees"] or [], labels=it["labels"] or [])
            return rows
        except Exception as e:                                       # noqa: BLE001 — by its type only: the text can carry the address
            log(f"items not read from the tables: {type(e).__name__}")
    return page(key, f"/projects/{pid}/issues/?expand=labels,assignees&order_by=-updated_at", until_ms=since_ms)


# What stands round the items: every project's states and modules, the fields this feed and the books read. Asked of the API they are two
# pages for each project, one after the other: on the HP at its busiest (2026-12-29, load 95, 1 to 47 s a page) the first build after a
# start took 22 minutes, and the timeline, the books and the calendar of the tasks answered 503 until it was done (DGO-4771).
_LISTS = {
    "states": """SELECT s.project_id::text AS pid, s.id::text, s.name, s."group" FROM states s JOIN workspaces w ON w.id = s.workspace_id
  WHERE w.slug = %s AND s.deleted_at IS NULL AND NOT s.is_triage ORDER BY s.sequence""",
    "modules": """SELECT m.project_id::text AS pid, m.id::text, m.name, NULL FROM modules m JOIN workspaces w ON w.id = m.workspace_id
  WHERE w.slug = %s AND m.deleted_at IS NULL AND m.archived_at IS NULL ORDER BY m.sort_order"""}
_lists: dict = {}         # "states" and "modules" → {project id: rows}, as this build read them; empty where the tables are not reached
_owner: list = [""]       # the id of the workspace's owner: what waits on his word is in his own book (book.py, DGO-4670)


def lists(connect=None) -> None:
    """Both, for the whole workspace, once at the head of a build."""
    _lists.clear()
    if not os.environ.get("DATABASE_URL"):
        return
    got: dict = {}
    try:
        with _reader(connect) as conn:
            for what, sql in _LISTS.items():
                got[what] = {}
                for pid, one, name, group in conn.execute(sql, (WS,)):
                    got[what].setdefault(pid, []).append({"id": one, "name": name, **({"group": group} if what == "states" else {})})
            for (one,) in conn.execute("SELECT owner_id::text FROM workspaces WHERE slug = %s AND deleted_at IS NULL", (WS,)):
                _owner[0] = one or ""
        _lists.update(got)
    except Exception as e:                                           # noqa: BLE001 — by its type only: the text can carry the address
        log(f"states and modules not read from the tables: {type(e).__name__}")


def listed(key: str, pid: str, what: str) -> list | None:
    """A project's states or modules: from the tables where they were read, and by Plane's public list where they were not."""
    return list(_lists[what].get(pid, [])) if what in _lists else page(key, f"/projects/{pid}/{what}/")


def memberships(connect=None) -> dict:
    """item id → the ids of its modules. Plane's public list of items carries them on none (measured 2026-12-29: not on one of
    4,700, so every span said module "" since the feed was made), and its public way to them is a page for every module, 232 in DGO
    alone. So they are read where Plane keeps them, one small table (N rows), once a build, by a session that can write nothing.
    A read that failed leaves what was known; an office whose database is not reached here goes without, as before (DGO-4674)."""
    if not os.environ.get("DATABASE_URL"):
        return _members
    try:
        got: dict = {}
        with _reader(connect) as conn:
            for item, module in conn.execute("SELECT i.issue_id, i.module_id FROM module_issues i JOIN modules m ON m.id = i.module_id"
                                              " WHERE i.deleted_at IS NULL AND m.deleted_at IS NULL AND m.archived_at IS NULL ORDER BY i.created_at"):
                got.setdefault(str(item), []).append(str(module))
        _members.clear()
        _members.update(got)
    except Exception as e:                                           # noqa: BLE001 — by its type only: the text can carry the address
        log(f"modules of the items not read: {type(e).__name__}")
    return _members


def _placed(rows: list) -> list:
    """The same rows, each with the modules it is in: before it is kept, so that nobody reads an item that is in none (the second
    reader: a whole read is kept while it still reads what changed meanwhile, and a book had no chapters until it was done)."""
    if _members:
        for it in rows:
            it["module_ids"] = _members.get(it.get("id"), [])
    return rows


def project_rows(key: str, pid: str, now: float | None = None) -> tuple | None:
    """(states, modules, items) of one project — whole, or what changed merged into what was kept (above). `None` when
    Plane could not be read; what was kept is then left as it was, its watermark too, so nothing is skipped."""
    now = time.time() if now is None else now
    k = _kept.get(pid)
    if k is None or now - k["full"] >= FULL_EVERY:
        states, modules = listed(key, pid, "states"), listed(key, pid, "modules")
        items = items_of(key, pid) if states is not None and modules is not None else None
        if items is not None:
            k = _kept[pid] = {"items": {it["id"]: it for it in _placed(items) if it.get("id")}, "states": states,
                              "modules": modules, "full": now, "mark": _newest(items)}
            # what changed while it read: an item changed then moved above the pages already read (skipped by them,
            # its place taken twice by another) — one page more, so this build already has it, once (the second
            # reader); not read, the next build reads it as it reads any change
            late = items_of(key, pid, k["mark"] - OVERLAP_MS)
            if late is not None:
                k["items"].update({it["id"]: it for it in _placed(late) if it.get("id")})
                k["mark"] = _newest(late, k["mark"])
            return states, modules, list(k["items"].values())
        if k is None:
            return None
        k["full"] = now - FULL_EVERY + WHOLE_RETRY          # the whole read again in WHOLE_RETRY; what changed now
    changed = items_of(key, pid, k["mark"] - OVERLAP_MS)
    if changed is None:
        return None
    states, modules = listed(key, pid, "states"), k["modules"]
    if {m for it in changed for m in _module_ids(it)} - {None} - {m.get("id") for m in modules}:
        modules = listed(key, pid, "modules")
    if states is None or modules is None:
        return None
    k["states"], k["modules"], k["mark"] = states, modules, _newest(changed, k["mark"])
    k["items"].update({it["id"]: it for it in _placed(changed) if it.get("id")})
    return states, modules, list(k["items"].values())


def build(since_ms: int | None) -> list | None:
    key = token()
    if not key:
        return None
    spans: list = []
    projects = page(key, "/projects/")
    if projects is None:
        return None
    wanted = [p for p in projects if not DEFAULT_PROJECTS or p.get("identifier") in DEFAULT_PROJECTS]
    _identifiers.update({p["id"]: p.get("identifier") or "" for p in wanted if p.get("id")})
    _projects.update({p["id"]: {"key": p.get("identifier") or "", "name": " ".join(str(p.get("name") or "").split()),
                                "about": str(p.get("description") or "").strip()[:1200], "away": bool(p.get("archived_at"))}
                      for p in wanted if p.get("id") and p.get("identifier")})
    for gone in set(_projects) - {p.get("id") for p in wanted}:      # a project that was deleted has no book
        _projects.pop(gone)
    members = memberships()
    lists()
    for proj in wanted:
        pid = proj["id"]
        # A read that could not happen makes the WHOLE build unusable, not just that project: measured
        # 2026-10-01, one project's issue page timed out at 60s and the endpoint answered ONE span
        # (the other project's) with a straight face — a partial timeline is read as "the work
        # stopped", which is worse than serving the previous complete one.
        rows = project_rows(key, pid)
        if rows is None:
            return None
        raw_states, raw_modules, raw_items = rows
        if members:
            _placed(raw_items)                # every one, not only what changed: an item that enters a module may keep its `updated_at`
            if {m for it in raw_items for m in it["module_ids"]} - {m.get("id") for m in raw_modules}:      # a module opened since they were read
                raw_modules = listed(key, pid, "modules") or raw_modules
                _kept[pid]["modules"] = raw_modules
        states = {s["id"]: s for s in raw_states}
        modules = {m["id"]: m.get("name", "") for m in raw_modules}
        for it in raw_items:
            st = states.get(it.get("state")) or {}
            group, state_name = st.get("group", ""), st.get("name", "")
            if group not in ("started", "completed"):
                continue                      # only work that is in progress or finished has a bar
            start = ms(it.get("updated_at") if group == "started" else it.get("start_date")
                       or it.get("created_at"))
            end = ms(it.get("completed_at")) if group == "completed" else None
            if end is None and group == "completed":
                end = ms(it.get("updated_at"))
            if start is None:
                continue
            if since_ms and max(start, end or 0) < since_ms:
                continue                      # incremental: nothing about this item changed since
            ref = f"{proj['identifier']}-{it.get('sequence_id')}"
            mod = next((modules.get(m if isinstance(m, str) else m.get("module_id") or m.get("id"), "")
                        for m in (it.get("module_ids") or [])), "")
            who = [a.get("display_name") or a.get("email") or "" for a in (it.get("assignees") or [])
                   if isinstance(a, dict)]
            spans.append({"id": f"{proj['identifier']}:{it['id']}:{group}",
                          "svc": f"{ref} · {it.get('name', '')}",
                          "svcid": it["id"], "label": ref,
                          "status": "running" if group == "started" else "ok",
                          "s": start, "e": end,
                          "meta": {"project": proj["identifier"], "module": mod,
                                   "assignees": [w for w in who if w], "state": state_name,
                                   "priority": it.get("priority") or "none",
                                   "url": f"{BASE}/{WS}/projects/{pid}/issues/{it['id']}"}})
    return spans


def told() -> tuple:
    """(ids, when) of TOLD as the last run of this feed left it; (None, 0) when it left none."""
    try:
        with open(TOLD, encoding="utf-8") as f:
            got = json.load(f)
        return {str(i) for i in got["ids"]}, max(0, int(got["at"]))
    except (OSError, ValueError, TypeError, KeyError):
        return None, 0


def _keep_told(ids: set, at: int) -> None:
    try:
        with open(TOLD + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"at": at, "ids": sorted(ids)}, f)
        os.replace(TOLD + ".tmp", TOLD)
    except OSError as e:
        log(f"told: {type(e).__name__}")


def _refresh() -> list:
    """Rebuild the snapshot and store it. Runs on the request thread for the FIRST call, and on a
    background thread afterwards, so a slow Plane never makes the timeline wait (see `cached`).

    A build that could not read Plane (`None`) does NOT become the snapshot: the previous one is
    kept, timestamp and all, so the next caller tries again instead of being told "no work" for a
    cache period by a read that failed. A failed build still counts as a build for the pause
    (`tried`, `took`): it cost Plane the same reads, and retrying it at once is the same load.
    A build that RAISES is a failed build too: before, it skipped `_refreshing.clear()` in the
    background thread, and the feed served one stale snapshot until the process restarted."""
    t0 = time.time()
    try:
        spans = build(None)
    except Exception as e:                                           # noqa: BLE001
        log(f"build failed: {type(e).__name__}: {e}")
        spans = None
    with _lock:
        _cache.update(tried=time.time(), took=time.time() - t0)
        if spans is None:
            return _cache["spans"]
        _cache.update(at=_cache["tried"], spans=spans)
        prev, _cache["ids"] = _cache["ids"], {sp["id"] for sp in spans}
        prev_at, _cache["ids_at"] = _cache["ids_at"], int(t0 * 1000)
    # a move is news only when its own time is after the build before began (less a minute): an item a partial
    # build left out comes back in the next one with its old times, and is not a move (the second reader, DGO-1885)
    if prev is None:                     # the first build of this run goes on from the last run's last one
        prev, prev_at = told()
    tell_moves(prev, spans, after=prev_at - 60_000 if prev_at else 0)
    _keep_told({sp["id"] for sp in spans}, int(t0 * 1000))
    return spans


def tell_moves(prev: set | None, spans: list, pub=None, after: int = 0) -> int:
    """Tell every work item that moved since the build before: a span id this build has and that one did not
    (`<PROJECT>:<item>:started` or `…:completed`) is the item entering that group — whoever moved it, in Plane's own
    screen or by a verb — when the move's own time (a started item's last transition, a completed one's end) is not
    before `after`. The first build after a start tells what moved since the last run's last build (`told`); with
    none kept it is the baseline and tells nothing: its past is the plane lane's, not news. The title is the item's ref and name and its state now; never a description or a comment.
    Returns how many events were queued. Never raises: the stream is not the feed's business."""
    pub = pub or flowpub
    if pub is None or prev is None:
        return 0
    moved = [sp for sp in spans if sp["id"] not in prev and sp["id"].rsplit(":", 1)[-1] in ("started", "completed")
             and ((sp["e"] if sp["id"].endswith(":completed") else sp["s"]) or 0) >= after]
    told = 0
    try:
        for sp in moved[:TELL_MAX]:
            meta = sp.get("meta") or {}
            done = sp["id"].endswith(":completed")
            state = meta.get("state") or ("הושלם" if done else "בתהליך")
            told += bool(pub.emit(APP, "task.done" if done else "task.in_progress", f"{sp['svc']} → {state}"[:200],
                                  data={"ref": sp["label"], "project": meta.get("project", ""), "state": state,
                                        "module": meta.get("module", ""), "via": "board"}))
        if len(moved) > TELL_MAX:
            told += bool(pub.emit(APP, "task.moved", f"עוד {len(moved) - TELL_MAX} פריטים זזו מאז הבנייה הקודמת",
                                  data={"count": len(moved) - TELL_MAX, "via": "board"}))
    except Exception as e:                                           # noqa: BLE001
        log(f"flow: {type(e).__name__}: {e}")
    return told


# ── what «חיפוש» reads (DGO-4127) ───────────────────────────────────────────────────────────────────────────────────
# The search app indexes every work item, not only the started and finished ones the timeline draws — and this file
# already keeps every item of every project (`_kept`, read for the timeline), so the search reads THAT, never Plane
# again: no request of its own reaches Plane's API. project-pln declares it in apps/project-pln/search.json (tasks,
# and the meetings that are the MEET project's items); this answers it. Read-only, like everything on this port.
_identifiers: dict = {}   # project id → its identifier (DGO, MEET…), as the last build read the projects
_projects: dict = {}      # project id → {"key", "name", "about", "away"}, as the last build read them (book.py)
_TAG = re.compile(r"<[^>]+>")
SEARCH_TEXT_MAX = 6000    # what of a description the search gets: its start is what a person recognises


def _text(it: dict) -> str:
    d = it.get("description_stripped")
    if not d:
        d = html.unescape(_TAG.sub(" ", it.get("description_html") or ""))
    return " ".join(str(d or "").split())[:SEARCH_TEXT_MAX]


SEARCH_PAGE_MAX = 1000    # items in one answer: the search pages (offset, limit), so no answer is the whole estate
#: who may read /search/items: the search's own container, by the address its service name resolves to on the network
#: this one shares with it (descriptions and the MEET project's transcripts are an admins' record there)
SEARCH_PEER = os.environ.get("PLANE_SEARCH_PEER", "search")
_peer: dict = {"at": 0.0, "addrs": frozenset()}


#: who may read /.well-known/calendar.json: the calendar's own container, in the same way (an item's name is its people's)
CALENDAR_PEER = os.environ.get("PLANE_CALENDAR_PEER", "calendar")
_calendar_peer: dict = {"at": 0.0, "addrs": frozenset()}


def search_peer(name: str = "", seen: dict | None = None) -> frozenset:
    """The search's address(es), re-read once a minute (15 s while none resolves). A name that answers with two
    addresses of one family is not one container — another declared the name as its alias: then nobody reads (the
    link door's rule, platform-base/forward-auth/signin.py `Link.addresses`). Loopback is this container itself."""
    now, seen = time.monotonic(), _peer if seen is None else seen
    if seen["at"] and 0 <= now - seen["at"] < (60 if seen["addrs"] else 15):
        return seen["addrs"]
    try:
        got = {str(i[4][0]) for i in socket.getaddrinfo(name or SEARCH_PEER, None, proto=socket.IPPROTO_TCP)}
    except OSError:
        got = set()
    v4 = {a for a in got if ":" not in a}
    addrs = frozenset() if len(v4) > 1 or len(got - v4) > 1 else frozenset(got)
    seen.update(at=now, addrs=addrs)
    return addrs


def search_items(only: str = "", skip: str = "", offset: int = 0, limit: int = SEARCH_PAGE_MAX) -> list:
    """Every kept item as the search declares it (apps/project-pln/search.json): its key, its title, the start of its
    description, its state, when it changed and the console route of its key — by key order, `limit` of them from
    `offset`. `only`/`skip`: a project's identifier.

    It goes through `cached` — the timeline's own way: a rebuild only when the pause after the last one allows it
    (REBUILD_SPACING × its length, DGO-1340), one builder however many ask, NotReady before the first build. So the
    search reads the items no fresher than the timeline does, and never adds a build of its own to Plane's load."""
    cached(None)
    chosen = []
    for pid, k in list(_kept.items()):
        ident = _identifiers.get(pid, "")
        if not ident or (only and ident != only) or (skip and ident == skip):
            continue
        states = {st.get("id"): st.get("name", "") for st in (k.get("states") or [])}
        for it in list(dict(k.get("items") or {}).values()):
            if it.get("archived_at") or it.get("deleted_at") or it.get("sequence_id") is None:
                continue
            chosen.append((ident, int(it["sequence_id"]), it, states))
    chosen.sort(key=lambda c: (c[0], c[1]))
    out = []
    for ident, seq, it, states in chosen[max(0, offset):max(0, offset) + max(1, min(limit, SEARCH_PAGE_MAX))]:
        ref = f"{ident}-{seq}"
        out.append({"ref": ref, "project": ident, "title": it.get("name") or "", "text": _text(it),
                    "state": states.get(it.get("state"), ""), "at": it.get("updated_at") or "",
                    "route": f"{WS}/browse/{ref}/"})
    return out


# ── what «יומן» reads (DGO-4175): the work items with a due date, whole days on that date ────────────────────────────
def calendar() -> dict:
    """The items that have a due date as a calendar (calendar.v1, apps/calendar/feeds.py): one whole day each, opening
    the item's page. A cancelled or archived item is not there (an archived one goes at the next
    whole read, as from the timeline); a finished one stays on its day, marked. From what the
    timeline keeps, at its own pace, as the search's (search_items) — never a read of Plane of its own."""
    cached(None)
    events = []
    for pid, k in list(_kept.items()):
        ident = _identifiers.get(pid, "")
        states = {st.get("id"): st for st in (k.get("states") or [])}
        for it in list(dict(k.get("items") or {}).values()):
            st = states.get(it.get("state")) or {}
            if (not ident or not it.get("target_date") or it.get("archived_at") or it.get("deleted_at")
                    or it.get("sequence_id") is None or st.get("group") == "cancelled"):
                continue
            ref = f"{ident}-{it['sequence_id']}"
            done = "✓ " if st.get("group") == "completed" else ""
            events.append({"key": ref, "title": f"{done}{' '.join(str(it.get('name') or ref).split())}"[:200],
                           "start": str(it["target_date"])[:10], "all_day": True, "path": f"{WS}/browse/{ref}/",
                           "notes": " · ".join(x for x in (ref, st.get("name", "")) if x)})
    return {"schema": "calendar.v1", "he": "משימות", "en": "Tasks", "colour": "violet",
            "events": sorted(events, key=lambda e: (e["start"], e["key"]))}


class NotReady(Exception):
    """No snapshot yet — a first build is running, or the last one failed and the pause holds. Answered 503,
    never as an empty 200: the timeline takes its FIRST 200 as its seed and asks only for deltas after it, so an
    empty seed would keep every item that opened before this restart off the timeline for good."""


def at_hand() -> None:
    """The kept items are here, or NotReady at once: `cached` has the first caller after a start build and wait, minutes on a busy
    machine, and a person who opened a book would be told that the app did not answer (book.py). The build goes on behind him."""
    if _cache["at"]:
        cached(None)
        return
    if not _refreshing.is_set():
        def first() -> None:
            try:
                cached(None)
            except NotReady:
                pass                                                 # another builds, or the pause after a failed build holds
        threading.Thread(target=first, name="first-build", daemon=True).start()
    raise NotReady("the first build of Plane's items is running — ask again")


def _rebuild_behind() -> None:
    try:
        _refresh()
    finally:
        _refreshing.clear()


def cached(since_ms: int | None) -> list:
    """The snapshot now, a rebuild behind it — and the `since` filter never triggers a refetch.

    Measured 2026-10-01 on the loaded office engine: one full build is ~17s of Plane API calls and a
    single call has been seen at 71s, so the old shape had two failures at once — a poller asking
    `since=<last>` rebuilt the whole estate on every tick (the delta is a FILTER over the same list,
    not a cheaper read), and when a call timed out the answer was `{"spans": []}`, which reads as
    "nothing is happening" rather than "the read failed". Stale-but-real beats empty-but-fast: the
    last good snapshot is served while a background thread refreshes it, and only the very first
    call after a restart waits for Plane.
    """
    with _lock:
        have = _cache["at"] > 0
        due = _cache["tried"] == 0 or (time.time() - _cache["tried"]
                                       >= max(CACHE_SECONDS, min(PAUSE_MAX, REBUILD_SPACING * _cache["took"])))
        claim = due and not _refreshing.is_set()   # tested and taken under one lock: one builder
        if claim:
            _refreshing.set()
        spans = _cache["spans"]
    if claim and not have:
        # No snapshot yet: this caller builds and waits. Another caller meanwhile, or one inside the pause
        # after a failed first build, is told it is not ready (NotReady) and asks again later.
        try:
            _refresh()
        finally:
            _refreshing.clear()
        with _lock:
            have, spans = _cache["at"] > 0, _cache["spans"]
    elif claim:
        try:
            threading.Thread(target=_rebuild_behind, daemon=True).start()
        except RuntimeError as e:                                    # no thread to be had: try next time
            _refreshing.clear()
            log(f"rebuild not started: {e}")
    if not have:
        raise NotReady("no snapshot yet: the first build of Plane's items is running or failed — ask again")
    if since_ms:
        spans = [s for s in spans if max(s["s"], s["e"] or 0) >= since_ms]
    return spans


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):                                                # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.rstrip("/") == "/search/items":
            return self._search(urllib.parse.parse_qs(parsed.query))
        if parsed.path == "/.well-known/calendar.json":
            return self._calendar()
        if book and parsed.path in (book.PAGE, book.DATA, book.WELL_KNOWN):
            return self._book(parsed)
        if standing and parsed.path == standing.PATH:
            return self._standing()
        if parsed.path.rstrip("/") not in ("/timeline/spans", ""):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        q = urllib.parse.parse_qs(parsed.query)
        try:
            since = int(q["since"][0]) if q.get("since") else None
        except (ValueError, IndexError):
            since = None
        try:
            spans = cached(since)
            body = json.dumps({"spans": spans}, ensure_ascii=False).encode()
            self.send_response(200)
        except NotReady as e:
            body = json.dumps({"error": str(e)}).encode()
            self.send_response(503)
        except Exception as e:                                       # noqa: BLE001
            body = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode()
            self.send_response(500)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _standing(self):
        """What stands and what moves (standing.py). The reason of a failure is its type only: the text can carry the database's address."""
        try:
            body, code = json.dumps(standing.answer(_reader, WS), ensure_ascii=False).encode(), 200
        except Exception as e:                                       # noqa: BLE001
            log(f"what stands was not read: {type(e).__name__}")
            body, code = json.dumps({"error": type(e).__name__}).encode(), 503
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _book(self, parsed):
        """A project's book (book.py): the page itself, what is on its pages for whoever this session is, and the books' covers."""
        kind, keep = "application/json; charset=utf-8", "private, no-store"
        try:
            if parsed.path == book.PAGE:
                body, code, kind, keep = book.page(), 200, "text/html; charset=utf-8", "no-cache"
            else:
                at_hand()
                plane = {"kept": _kept, "projects": dict(_projects), "base": BASE, "ws": WS}
                cookie = "; ".join(self.headers.get_all("Cookie") or [])
                got = book.covers(cookie, **plane) if parsed.path == book.WELL_KNOWN else book.answer(urllib.parse.parse_qs(parsed.query), cookie, owner=_owner[0], **plane)
                body, code = json.dumps(got, ensure_ascii=False).encode(), 200
        except NotReady as e:
            body, code = json.dumps({"error": str(e)}).encode(), 503
        except ValueError:
            body, code = json.dumps({"error": "`t` is a number"}).encode(), 400
        except Exception as e:                                       # noqa: BLE001 — book.Closed says its own code
            body, code = json.dumps({"error": str(e) if hasattr(e, "code") else type(e).__name__}, ensure_ascii=False).encode(), getattr(e, "code", 500)
        self.send_response(code)
        if parsed.path == book.DATA and urllib.parse.parse_qs(parsed.query).get("p") == [book.ME]:      # his desk in Sky City asks from its own address (DGO-4670)
            self.send_header("Vary", "Origin")
            if world := book.reader(self.headers.get("Origin") or "", self.headers.get("X-Forwarded-Host") or ""):
                self.send_header("Access-Control-Allow-Origin", world)
                self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", keep)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _calendar(self):
        try:
            if (self.client_address or ("",))[0] not in search_peer(CALENDAR_PEER, _calendar_peer):
                raise PermissionError(f"only «יומן» reads this ({CALENDAR_PEER}'s address)")
            got, code = calendar(), 200
        except PermissionError as e:
            got, code = {"error": str(e)}, 403
        except NotReady as e:                         # 503, never an empty calendar: that would take every date out of it
            got, code = {"error": str(e)}, 503
        except Exception as e:                                       # noqa: BLE001
            got, code = {"error": f"{type(e).__name__}: {e}"}, 500
        body = json.dumps(got, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _search(self, q: dict):
        try:
            peer = (self.client_address or ("",))[0] if hasattr(self, "client_address") else ""
            # the search's container and nobody else — not this container's own loopback either: Plane's own fetchers
            # of a URL (a link's title, a webhook) run here, and the search never calls from here (second reader)
            if peer not in search_peer():
                raise PermissionError(f"only «חיפוש» reads this ({SEARCH_PEER}'s address)")
            items = search_items((q.get("project") or [""])[0], (q.get("skip") or [""])[0],
                                 int((q.get("offset") or ["0"])[0]), int((q.get("limit") or [str(SEARCH_PAGE_MAX)])[0]))
            body, code = json.dumps({"items": items}, ensure_ascii=False).encode(), 200
        except PermissionError as e:
            body, code = json.dumps({"error": str(e)}).encode(), 403
        except ValueError:
            body, code = json.dumps({"error": "offset and limit are numbers"}).encode(), 400
        except NotReady as e:
            body, code = json.dumps({"error": str(e)}).encode(), 503
        except Exception as e:                                       # noqa: BLE001
            body, code = json.dumps({"error": f"{type(e).__name__}: {e}"}).encode(), 500
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):                                       # quiet: Caddy logs the requests
        pass


def main() -> int:
    log(f"serving /timeline/spans on :{PORT} for workspace {WS}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
