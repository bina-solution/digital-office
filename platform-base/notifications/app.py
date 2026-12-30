"""notifications — התראות: a self-developed notifications microservice.

A generic notifications store + full REST API + a background poller. The FIRST
integration source is GlitchTip: GlitchTip already aggregates errors from every app
(via per-project DSNs), so this service polls GlitchTip's Sentry-compatible issues API
and creates one notification per NEW issue (deduped by GlitchTip issue id). Any other
source (indox, whatsapp, system, …) can later POST into /api/notifications — the schema
is source-agnostic (a `source` + `source_id` pair is the only coupling).

Serves a Hebrew-RTL Bina SPA (static/) at `/` with a thin REST API under /api/.
All UI + API paths are RELATIVE so the app embeds same-origin at console.localhost/a/alerts/.

Stack: stdlib + Flask + requests + gunicorn only. SQLite (single writer) persisted on a
volume at /data. Exactly ONE poller runs (gunicorn 1 worker → post_worker_init).
"""
import json
import os
import socket
import sqlite3
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

import requests
from flask import Flask, request, jsonify, send_from_directory

import push  # the office's notices on the owners' phones (Web Push) — push.py
import flow  # the office's notices on its event stream (flow.v1) — flow.py

# ── Sentry/GlitchTip error reporting (platform standard) ──────────────────────────
# Wired declaratively: glitchtip-push mints this service's project + deterministic DSN into
# NOTIFICATIONS_SENTRY_DSN in .env; compose maps it to SENTRY_DSN. No-op if unset. (Yes, the
# notifications service reports ITS OWN errors to GlitchTip too — dogfooding the platform.)
_SENTRY_DSN = os.getenv("SENTRY_DSN")
if _SENTRY_DSN:
    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=_SENTRY_DSN,
            environment=os.getenv("SENTRY_ENVIRONMENT", os.getenv("DEPLOYMENT_NAME", "production")),
            release=os.getenv("SENTRY_RELEASE"),
            traces_sample_rate=0.0,
            send_default_pii=False,
        )
    except Exception:  # never let telemetry break the app
        pass

app = Flask(__name__, static_folder="static", static_url_path="")

# ── config (all env-driven; safe defaults for local) ─────────────────────────────
DB_PATH = os.getenv("NOTIFICATIONS_DB", "/data/notifications.db")
# GlitchTip on the shared traefik-network. Internal DNS `glitchtip:8000` is proven to
# resolve (apps/connections/providers/40-apps.yaml probes http://glitchtip:8000/_health/).
GLITCHTIP_URL = os.getenv("GLITCHTIP_URL", "http://glitchtip:8000").rstrip("/")
# Slug of GLITCHTIP_ORG_NAME. The default was the literal "example": on any other company the
# poller asked GlitchTip for an org that does not exist, got 404 on every page, and rendered an
# EMPTY alerts screen rather than a failing one. compose passes ${GLITCHTIP_ORG_SLUG}, which
# derives from COMPANY_SLUG — the same slug that names every host.
GLITCHTIP_ORG = os.getenv("GLITCHTIP_ORG", "").strip()
# The token does NOT exist yet in .env / the connection catalog. It must be provisioned
# (mint an APIToken via glitchtip-push ORM and write GLITCHTIP_API_TOKEN). Without it the
# poller logs ONE warning and stays idle; the REST API + manual POSTs still work.
GLITCHTIP_TOKEN = os.getenv("GLITCHTIP_API_TOKEN", "")
GLITCHTIP_QUERY = os.getenv("GLITCHTIP_QUERY", "is:unresolved")  # Sentry grammar (NOT is:unread)
POLL_INTERVAL = int(os.getenv("NOTIFICATIONS_POLL_INTERVAL", "60"))
SOURCE_GLITCHTIP = "glitchtip-issue"
# External, browser-reachable base for GlitchTip permalinks. GlitchTip's own `permalink`
# uses GLITCHTIP_DOMAIN, which historically hardcoded https:// — on an http-only *.localhost
# stack that yields a cert error when the user clicks "פתח במקור". If set, we rewrite the
# permalink's scheme+host to this base (path/query preserved) so the link actually opens.
GLITCHTIP_WEB_URL = os.getenv("GLITCHTIP_WEB_URL", "").rstrip("/")


def _fix_link(permalink: str) -> str:
    """Rewrite a GlitchTip permalink onto GLITCHTIP_WEB_URL (working scheme+host), keeping
    the path. No-op when GLITCHTIP_WEB_URL is unset or the permalink is empty/unparseable."""
    if not permalink or not GLITCHTIP_WEB_URL:
        return permalink or ""
    try:
        from urllib.parse import urlsplit, urlunsplit

        base, p = urlsplit(GLITCHTIP_WEB_URL), urlsplit(permalink)
        if not p.path:
            return permalink
        return urlunsplit((base.scheme, base.netloc, p.path, p.query, p.fragment))
    except Exception:
        return permalink

# Warn-once latch: the "no token → idle" warning is emitted a single time, not every cycle.
_warned_no_token = False

# ── poller liveness (what /healthz actually reports on) ──────────────────────────
# This service has exactly ONE job: turn GlitchTip issues into notifications. If the poller is
# not polling, the service is BROKEN — however cheerfully the Flask process answers HTTP. The
# old /healthz checked only that SQLite was readable and reported `token:false` as a FIELD while
# still returning 200, so Docker called the container healthy for 6.5h while it saw nothing and
# ~1,700 errors went unreported. Health is now derived from the poll loop itself:
#   _poll["ok"]  — did the LAST cycle succeed? (None = no cycle completed yet)
#   _poll["at"]  — monotonic clock of the last SUCCESSFUL cycle (staleness detection: a loop
#                  wedged on a hung socket stops updating this while _poll["ok"] stays True)
_poll = {"ok": None, "at": None, "error": None, "started": time.monotonic()}
_poll_lock = threading.Lock()
# A cycle is late after 3 missed intervals (tolerates one slow/retried poll without flapping).
POLL_STALE_AFTER = POLL_INTERVAL * 3
# Boot grace: 200 until the first cycle has had a fair chance to run, so a cold start does not
# restart-loop. Bounded — after this, "no cycle yet" is a real failure, not a pending state.
POLL_BOOT_GRACE = max(POLL_INTERVAL, 30)


def _record_poll(ok: bool, error: str = "") -> None:
    with _poll_lock:
        _poll["ok"] = ok
        _poll["error"] = error
        if ok:
            _poll["at"] = time.monotonic()


# ── is there an error-tracking provider at all? ──────────────────────────────────
# This app declares error-tracking as `wants` (platform-base/notifications/app.json), and
# glitchtip is a GALLERY app since 2026-09-17: a first run ships without it. "No token" then has
# two very different meanings, and /healthz must tell them apart:
#   * glitchtip is DEPLOYED but no token was minted → blind while issues pile up → 503 (the
#     outage this liveness check was written for; unchanged).
#   * glitchtip is NOT deployed → there is nothing to poll → idle is the correct state → 200.
# The distinction is made the only way that is true by construction: can the provider's
# address be reached? Checked at most once a minute so /healthz stays cheap.
_provider = {"at": 0.0, "reachable": None}


def _provider_reachable() -> bool:
    now = time.monotonic()
    if _provider["reachable"] is not None and now - _provider["at"] < 60:
        return _provider["reachable"]
    parts = urlsplit(GLITCHTIP_URL)
    host, port = parts.hostname or "glitchtip", parts.port or (443 if parts.scheme == "https" else 80)
    try:
        socket.create_connection((host, port), timeout=2).close()
        ok = True
    except OSError:
        ok = False
    _provider.update(at=now, reachable=ok)
    return ok


def poller_health():
    """(ok, detail) for the poll loop. ok=False whenever this service cannot do its job."""
    with _poll_lock:
        state = dict(_poll)
    if not _provider_reachable():
        # Nothing to poll: the provider is not part of this deployment (or not up). The REST
        # API and manual POSTs (indox, mail, system) still work — this service is doing its
        # job, and a token left in .env by a template changes nothing about that.
        return True, "idle: no error-tracking provider deployed (glitchtip unreachable)"
    if not GLITCHTIP_TOKEN:
        # The precise failure that hid tonight's outage: no token → every issues call is a 401 →
        # nothing is ever seen. Blind is not healthy.
        return False, "GLITCHTIP_API_TOKEN not set — poller idle, no issue can ever be seen"
    if state["ok"] is False:
        return False, f"last poll failed: {state['error']}"
    if state["ok"] is None:
        if time.monotonic() - state["started"] < POLL_BOOT_GRACE:
            return True, "starting: first poll cycle pending"
        return False, "no poll cycle has completed since start"
    age = time.monotonic() - (state["at"] or state["started"])
    if age > POLL_STALE_AFTER:
        return False, f"last successful poll {int(age)}s ago (> {POLL_STALE_AFTER}s)"
    return True, f"last successful poll {int(age)}s ago"


# ── storage (SQLite v1 — single writer, lowest-friction; a volume persists it) ───
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the schema. Idempotent — safe to call on every startup and from the poller."""
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with _db() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS notifications(
                 id          INTEGER PRIMARY KEY AUTOINCREMENT,
                 source      TEXT NOT NULL,              -- glitchtip-issue | indox | whatsapp | system | …
                 source_id   TEXT,                       -- dedupe key within a source (glitchtip issue id)
                 title       TEXT NOT NULL,
                 body        TEXT DEFAULT '',
                 level       TEXT DEFAULT 'info',        -- error | warning | info
                 link        TEXT DEFAULT '',            -- deep link back to the source (glitchtip permalink)
                 meta        TEXT DEFAULT '{}',          -- JSON blob (count, project, culprit, …)
                 is_read     INTEGER NOT NULL DEFAULT 0,
                 created_at  TEXT NOT NULL,             -- FIRST occurrence
                 updated_at  TEXT NOT NULL,
                 last_seen   TEXT                       -- LAST occurrence (drives display time + sort)
               )"""
        )
        # migration for pre-existing DBs: add last_seen if missing (sqlite has no ADD COLUMN IF NOT EXISTS)
        cols = [r[1] for r in c.execute("PRAGMA table_info(notifications)")]
        if "last_seen" not in cols:
            c.execute("ALTER TABLE notifications ADD COLUMN last_seen TEXT")
            c.execute("UPDATE notifications SET last_seen=created_at WHERE last_seen IS NULL")
        # dedupe: one row per (source, source_id). Poller relies on INSERT OR IGNORE.
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_source ON notifications(source, source_id)"
        )
        c.execute("CREATE INDEX IF NOT EXISTS ix_read ON notifications(is_read, last_seen)")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row(r):
    d = dict(r)
    d["is_read"] = bool(d["is_read"])
    try:
        d["meta"] = json.loads(d.get("meta") or "{}")
    except Exception:
        d["meta"] = {}
    return d


def create_notification(source, title, *, source_id=None, body="", level="info", link="", meta=None,
                        resolves=None):
    """Upsert-by-(source,source_id). Returns (id, created:bool).

    Dedup with RECURRENCE awareness: re-polling the same GlitchTip issue must not spawn a
    duplicate row, BUT a genuine NEW occurrence (GlitchTip ``count`` went up, or ``lastSeen``
    advanced) should re-surface it — bump ``last_seen`` (which drives the displayed time + sort)
    and mark it unread again, so a recurring error doesn't sit silently as a stale "43m ago".
    A refresh with NO new occurrence only updates display fields and leaves read-state alone.

    A notice can END an episode (DGO-2111). Before this, only GlitchTip rows were ever retired, so a
    producer's «back» never closed its «down». On vps1, 217 of dgo-extend's 218 unread rows were outages
    long over. Two ways to end one:
    - ``meta.state == "resolved"``: this notice's own episode is over, and its row is written READ, even when
      it rewrites the «down» row of the same source_id (meet's watch and autoheal's «works again» do this).
    - ``resolves``: OTHER rows of the same source that this notice ends become read. dgo-extend's
      «link-up-…» ends the «link-down-…» and «link-slow-…» rows of the same episode.
    A producer closes only its own rows (the same ``source``), never another's.
    - ``meta.state == "log"``: a RECORD, nothing to act on (bina-ds' «סדר … נפתח»), is also written read. A
      producer says it; the board never guesses. A take («המשרד התעדכן») is NEWS by the owner's DGO-1329, so it
      stays unread.

    Two-step (INSERT OR IGNORE, then UPDATE-if-existed) so `created` is reliable."""
    now = _now()
    meta = meta or {}
    meta_s = json.dumps(meta, ensure_ascii=False)
    last_seen = meta.get("lastSeen") or now  # GlitchTip's real last-occurrence time
    resolved = meta.get("state") in ("resolved", "log")   # nothing left to act on: the row is written read

    def _cnt(m):
        try:
            return int((json.loads(m) if isinstance(m, str) else m or {}).get("count") or 0)
        except Exception:
            return 0

    recurred, prev_level = False, None
    with _db() as c:
        cur = c.execute(
            """INSERT OR IGNORE INTO notifications
                 (source, source_id, title, body, level, link, meta, is_read, created_at, updated_at, last_seen)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (source, source_id, title, body, level, link, meta_s, 1 if resolved else 0, now, now, last_seen),
        )
        created = cur.rowcount == 1
        if not created:  # already exists
            prev = c.execute(
                "SELECT meta, last_seen, level FROM notifications WHERE source=? AND source_id IS ?",
                (source, source_id),
            ).fetchone()
            prev_level = prev["level"] if prev else None
            recurred = (
                _cnt(meta) > _cnt(prev["meta"] if prev else "{}")
                or (last_seen and prev and (prev["last_seen"] or "") and last_seen > prev["last_seen"])
            )
            if recurred:  # NEW occurrence → re-surface (unread) + advance last_seen
                c.execute(
                    """UPDATE notifications SET title=?, body=?, level=?, link=?, meta=?,
                         updated_at=?, last_seen=?, is_read=0
                       WHERE source=? AND source_id IS ?""",
                    (title, body, level, link, meta_s, now, last_seen, source, source_id),
                )
            else:  # no NEW occurrence → refresh display + last_seen (authoritative), keep is_read
                c.execute(
                    """UPDATE notifications SET title=?, body=?, level=?, link=?, meta=?, updated_at=?, last_seen=?
                       WHERE source=? AND source_id IS ?""",
                    (title, body, level, link, meta_s, now, last_seen, source, source_id),
                )
            if resolved:  # the episode is over: the row is read, whatever the «down» it rewrote was
                c.execute("UPDATE notifications SET is_read=1 WHERE source=? AND source_id IS ?", (source, source_id))
        if resolves:  # …and the rows of the same source this notice ends (never another producer's)
            c.executemany(
                "UPDATE notifications SET is_read=1, updated_at=? WHERE source=? AND source_id=? AND is_read=0",
                [(now, source, s) for s in resolves if s != source_id],
            )
        row = c.execute(
            "SELECT id FROM notifications WHERE source=? AND source_id IS ?", (source, source_id)
        ).fetchone()
    nid = row["id"] if row else None
    # after the write is committed (outside the `with`): the phones, on push.py's own thread
    push.notice_written(nid, source, source_id, title, body, level, link, meta, created, prev_level, bool(recurred))
    # …and the office's event stream, for a notice that is NEW or came back — not for a poller's quiet refresh
    if created or recurred:
        _flow(nid, source, source_id, title, body, level, link, meta, created)
    return (nid, created)


# ── the fourth channel: every notice, also on `dgo:flow:notifications` (flow.v1, DGO-1402) ────────
# Through the office's ONE publisher, platform-base/redis/flowpub.py, mounted read-only at /opt/dgo
# (docker-compose.yml) — «כל מקביל» draws it as the row «התראות», agents hear it (`./dgo notifications
# flow`), and the control centre's relay to the owner's group reads it (apps/dashboard/group.py, DGO-1329).
# The type carries the level (`notice.error` is drawn red). `data` carries the id, who raised it, its
# source_id, its level, `new`, the audience (`to`) and its ANSWERS (`actions`, checked by flow.py) — the
# relay's «חסום» — and the body as the relay prints it: cut, and scrubbed as the title is. A GlitchTip
# notice carries no body at all (its text IS an exception's: a URL's query, a DSN — the second reader of
# DGO-1402). An image run without the mount publishes nothing and works the same.
import re
import sys as _sys

_sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub
except ImportError:
    _flowpub = None


#: the notice's level → the event's verb («כל מקביל» draws `error` red): GlitchTip's fatal/critical are errors
_FLOW_LEVEL = {"fatal": "error", "critical": "error", "error": "error", "warning": "warning", "warn": "warning",
               "success": "success", "info": "info", "debug": "info"}
#: a notice that keeps coming back (a noisy GlitchTip issue recurs on every poll) is told at most this often
_FLOW_REPEAT_S = 15 * 60
_flow_told: dict = {}
#: what an error's own text may carry: a URL's query (tokens), a bot token in a path, a long key
_FLOW_QUERY = re.compile(r"(https?://[^\s?#]+)\?[^\s]*")
_FLOW_LONG = re.compile(r"[A-Za-z0-9_\-:+/=]{28,}")


def _flow_title(source, title) -> str:
    """The title as the stream may carry it. A GlitchTip issue's title IS an exception's text — an HTTPError
    with its URL and query, a DSN — which was on the sign-in-gated notice board only; on the stream every agent
    reads, it is named, not quoted (the second reader, DGO-1402). Any other title loses queries and long keys."""
    if str(source or "").startswith("glitchtip"):
        return "A fault in the error tracker (GlitchTip)" if push.office_lang() == "en" else "תקלה במעקב השגיאות (GlitchTip)"
    t = _FLOW_QUERY.sub(r"\1?…", " ".join(str(title or "").split()))   # flow.v1: the title is ONE line
    return _FLOW_LONG.sub("…", t)[:300]


#: what of a notice's body the event carries — the relay prints at most 300 of it
_FLOW_BODY_MAX = 600


def _flow_body(source, body) -> str:
    """The body as the stream may carry it: none for GlitchTip (see above), else scrubbed as the title is."""
    if str(source or "").startswith("glitchtip"):
        return ""
    t = _FLOW_QUERY.sub(r"\1?…", " ".join(str(body or "").split()))
    return _FLOW_LONG.sub("…", t)[:_FLOW_BODY_MAX]


def _flow(nid, source, source_id, title, body, level, link, meta, created) -> None:
    if _flowpub is None:
        return
    now = time.time()
    if not created and now - _flow_told.get(nid, 0) < _FLOW_REPEAT_S:
        return
    _flow_told[nid] = now
    if len(_flow_told) > 5000:
        for k in sorted(_flow_told, key=_flow_told.get)[:1000]:
            _flow_told.pop(k, None)
    lvl = _FLOW_LEVEL.get(str(level or "info").lower(), "info")
    actions, _ = flow.actions_of(meta)            # checked at the POST already: a bad list never got here
    data = {"id": nid, "source": str(source or "")[:60], "new": bool(created),
            "source_id": "" if source_id is None else str(source_id)[:200],
            "level": str(level or "info").lower()[:20], "to": sorted(flow.audience(meta)), "actions": actions or []}
    text = _flow_body(source, body)
    if text:
        data["body"] = text
    # its English twin (meta.en, DGO-3313), scrubbed as the Hebrew words are: a reader in an English office says it
    en = (meta or {}).get("en") if isinstance(meta, dict) else None
    if isinstance(en, dict):
        twin = {}
        if en.get("title"):
            twin["title"] = _flow_title(source, en["title"])
        if en.get("body") and _flow_body(source, en["body"]):
            twin["body"] = _flow_body(source, en["body"])
        if twin:
            data["en"] = twin
    _flowpub.emit("notifications", f"notice.{lvl}", _flow_title(source, title), data, str(link or "")[:300])


# ── background poller: GlitchTip issues → notifications ───────────────────────────
def poll_glitchtip_once():
    """ONE poll cycle.

    Endpoint (GlitchTip mirrors the Sentry API):
        GET {GLITCHTIP_URL}/api/0/organizations/{org}/issues/?query=is:unresolved&sort=new&limit=100
        Authorization: Bearer <GLITCHTIP_API_TOKEN>

    Each issue → create_notification(source='glitchtip-issue', source_id=issue['id']).
    Dedup by issue id means only genuinely-new issues become unread notifications;
    re-seen issues just refresh count/last-seen in `meta`; an issue no longer unresolved is read."""
    global _warned_no_token
    if not GLITCHTIP_TOKEN:
        if not _warned_no_token:
            app.logger.warning(
                "poll_glitchtip: GLITCHTIP_API_TOKEN not set — poller idle "
                "(REST API + manual POSTs still work). Set GLITCHTIP_API_TOKEN to enable polling."
            )
            _warned_no_token = True
        return 0
    # An empty org slug would build .../organizations//issues/ and 404 forever, which is exactly
    # the silent-empty-screen failure the old literal "example" default produced on every other
    # company. Say so once, then idle — the same contract as a missing token.
    if not GLITCHTIP_ORG:
        if not _warned_no_token:
            app.logger.warning(
                "poll_glitchtip: GLITCHTIP_ORG not set — poller idle. compose passes it from "
                "GLITCHTIP_ORG_SLUG, which derives from COMPANY_SLUG in .env."
            )
            _warned_no_token = True
        return 0
    url = f"{GLITCHTIP_URL}/api/0/organizations/{GLITCHTIP_ORG}/issues/"
    params = {"query": GLITCHTIP_QUERY, "sort": "-first_seen", "limit": 100}
    headers = {"Authorization": f"Bearer {GLITCHTIP_TOKEN}"}
    r = requests.get(url, params=params, headers=headers, timeout=30)
    r.raise_for_status()
    issues = r.json()
    if not isinstance(issues, list):  # defensive: error payloads are dicts
        raise ValueError(f"unexpected GlitchTip response: {type(issues).__name__}")
    new = 0
    for issue in issues:
        meta = {
            "count": issue.get("count"),
            "shortId": issue.get("shortId"),
            "project": (issue.get("project") or {}).get("slug"),
            "firstSeen": issue.get("firstSeen"),
            "lastSeen": issue.get("lastSeen"),
        }
        named = issue.get("title") or (issue.get("metadata") or {}).get("value")
        if not named:              # the board's own word for an issue with no text, in each language (DGO-3678)
            meta.update(lang="he", en={"title": "An error"})
        _id, created = create_notification(
            SOURCE_GLITCHTIP,
            named or "שגיאה",
            source_id=str(issue.get("id")),
            body=issue.get("culprit") or "",
            level=(issue.get("level") or "error"),
            link=_fix_link(issue.get("permalink") or ""),
            meta=meta,
        )
        if created:
            new += 1
    # A notice mirrors an UNRESOLVED issue, so once GlitchTip resolves (or ignores) it the notice is
    # read — before, a fixed error stayed unread for ever (vps1, 2026-10-21: 44 of 67 unread notices
    # were GlitchTip issues, the oldest from July). Only a COMPLETE answer can say an issue is gone, so
    # a full page retires nothing; a regression reopens the issue and create_notification() re-surfaces it.
    if len(issues) < params["limit"]:
        live = {str(i.get("id")) for i in issues}
        with _db() as c:
            unread = c.execute(
                "SELECT source_id FROM notifications WHERE source=? AND is_read=0", (SOURCE_GLITCHTIP,)
            ).fetchall()
            c.executemany(
                "UPDATE notifications SET is_read=1, updated_at=? WHERE source=? AND source_id=?",
                [(_now(), SOURCE_GLITCHTIP, r["source_id"]) for r in unread if r["source_id"] not in live],
            )
    return new


def poll_loop():
    """Daemon thread: init, then poll GlitchTip every POLL_INTERVAL seconds. Never crashes
    the process — each cycle is isolated (network/GlitchTip-restart resilient)."""
    init_db()
    while True:
        try:
            n = poll_glitchtip_once()
            # A cycle that returned because there is no token is NOT a healthy cycle — it did no
            # work. poll_glitchtip_once() returns 0 in both cases, so ask the config, not the
            # count; poller_health() reports the token failure and /healthz goes red.
            if GLITCHTIP_TOKEN:
                _record_poll(True)
            if n:
                app.logger.info("poll_glitchtip: %d new notification(s)", n)
        except Exception as e:  # noqa: BLE001 — the LOOP must survive any error…
            # …but the failure must be VISIBLE. Swallowing it kept the process alive and the
            # container "healthy" while every cycle 401'd. Surface it through /healthz.
            _record_poll(False, f"{type(e).__name__}: {e}")
            app.logger.warning("poll_glitchtip failed: %s", e)
        time.sleep(POLL_INTERVAL)


# ── REST API ─────────────────────────────────────────────────────────────────────
# level buckets: GlitchTip/Sentry emit error|fatal|warning|info; we collapse to 3.
_LEVEL_SQL = {
    "error": "lower(coalesce(level,'info')) IN ('error','fatal','critical')",
    "warning": "lower(coalesce(level,'info')) IN ('warning','warn')",
    "info": "lower(coalesce(level,'info')) NOT IN ('error','fatal','critical','warning','warn')",
}


@app.get("/api/notifications")
def list_notifications():
    """List. Query: unread=1, source=<s>, level=error|warning|info, limit=<n>
    (default 100). Newest first."""
    q = "SELECT * FROM notifications"
    where, args = [], []
    if request.args.get("unread") == "1":
        where.append("is_read=0")
    if request.args.get("source"):
        where.append("source=?"); args.append(request.args["source"])
    lvl = (request.args.get("level") or "").lower()
    if lvl in _LEVEL_SQL:
        where.append(_LEVEL_SQL[lvl])
    if where:
        q += " WHERE " + " AND ".join(where)
    # sort by LAST occurrence so a recurring error jumps back to the top, not by first-seen
    q += " ORDER BY COALESCE(last_seen, created_at) DESC, id DESC LIMIT ?"
    try:
        limit = max(1, min(500, int(request.args.get("limit", 100))))
    except (TypeError, ValueError):
        limit = 100
    args.append(limit)
    with _db() as c:
        rows = [_shown(_row(r)) for r in c.execute(q, args).fetchall()]
    return jsonify(notifications=rows, count=len(rows))


def _shown(d):
    """The row with `shown`: its words in the language the reader asked for (`?lang=`), else the office's
    (push.words_in, DGO-3678). A row written before the board kept a language is read by its letters."""
    lang = request.args.get("lang")
    d["shown"] = push.words_in(d.get("title"), d.get("body"), d.get("meta"),
                               lang if push.known(lang) else push.office_lang())
    return d


@app.get("/api/notifications/<int:nid>")
def get_notification(nid):
    with _db() as c:
        r = c.execute("SELECT * FROM notifications WHERE id=?", (nid,)).fetchone()
    return (jsonify(_shown(_row(r))) if r else (jsonify(error="not_found"), 404))


#: the link's door, by CONTAINER name (`<name>-<deployment>`): apps/computers/caller.py DOOR_HOPS, the same rule.
#: A network alias any compose file could also declare is not the door.
DOOR_HOPS = ("dgo-net", "dgo-link")
_DOOR = {"at": 0.0, "addrs": set()}


def _door_addrs(fresh: bool = False) -> set:
    """The door's addresses, read again once a minute (15 s while there is none: a link made a moment ago is
    noticed soon, and a cached miss is never a permission). `fresh` reads them now, at most every 5 s (a door
    recreated with a new address is found at once, not a minute later)."""
    now = time.time()
    if _DOOR["at"] and now - _DOOR["at"] < (5 if fresh else (60 if _DOOR["addrs"] else 15)):
        return _DOOR["addrs"]
    dep = os.getenv("DEPLOYMENT_NAME", "bina-deployment")
    out: set = set()
    for name in DOOR_HOPS:
        try:
            for info in socket.getaddrinfo(f"{name}-{dep}", None, proto=socket.IPPROTO_TCP):
                out.add(str(info[4][0]))
        except OSError:
            continue
    _DOOR.update(at=now, addrs=out)
    return out


#: an office id, as link_identity.OFFICE_RE reads it (platform-base/connections/link_identity.py)
_OFFICE_RE = r"[a-z][a-z0-9-]{1,30}"


def _from_office():
    """The LINKED office a notice came from (DGO-2111, root 2): the office header the link's door writes, believed
    only from the door's own address — any container on this network can write the header (link_identity.py's
    rule). "" for this office's own posters, which is every notice there was before; None for a request from the
    door that names no valid office, which is refused rather than taken as this office's own."""
    import re
    office = (request.headers.get("x-dgo-office") or "").strip().lower()
    if not office:
        return ""
    addr = request.remote_addr or ""
    if addr not in _door_addrs() and addr not in _door_addrs(fresh=True):
        return ""
    return office if re.fullmatch(_OFFICE_RE, office) else None


# ── the office's language (DGO-3313, AGENTS.md non-negotiable 8) ──────────────────────────────────────────────
# A notice carries its words in Hebrew (`title`, `body`) and, beside them, their English twin: `title_en` /
# `body_en` on the POST (or `meta.en` {title, body}), kept in `meta.en` — no column, so every reader of the row
# (this screen, the phones, the relay to the hub, the phone's own board) carries it as it carries the rest of meta.
# The screen and the phones show the one in the office's language. A notice with Hebrew words and no twin is WARNED
# in this app's log, once per source — never refused: a poster that has not learned English yet still reaches the
# board, and the board says who it is.
#
# A notice is READ in the office's language, not written in it (DGO-3678). The board keeps the language of the
# notice's own words (`meta.lang`: the poster's `lang`, else the language whose letters they carry), and keeps a twin
# for every language the office knows (push.LANGS: `title_<code>`/`body_<code>`, or `meta.<code>`). Every read
# (GET) carries `shown`: the words in the language asked for (`?lang=`, else the office's), from push.words_in. A
# notice with no words in that language is shown as a line that names the language it was written in, and its own
# words open with the row. On EXW, 36 strings stayed Hebrew after the office went English, because each poster had
# chosen one language when it wrote. Nothing is rewritten or deleted for it.
_UNTWINNED = set()


def _twins(b, meta):
    """The twins a poster sent, {code: {title, body}} with only the non-empty strings: for each language of
    push.LANGS, top-level `title_<code>`/`body_<code>`, else `meta.<code>`."""
    got = {}
    for code in push.LANGS:
        sent = meta.get(code) if isinstance(meta, dict) and isinstance(meta.get(code), dict) else {}
        twin = {}
        for k in ("title", "body"):
            v = b.get(f"{k}_{code}")
            if not (isinstance(v, str) and v.strip()):
                v = sent.get(k)
            if isinstance(v, str) and v.strip():
                twin[k] = v
        if twin:
            got[code] = twin
    return got


def _warn_untwinned(source, title, body, lang, twins):
    """Said once per source (this process): words in one language with no twin in another are read folded there."""
    missing = [c for c in push.LANGS if c != lang and c not in twins]
    if source in _UNTWINNED or lang is None or not missing:
        return
    _UNTWINNED.add(source)
    app.logger.warning("notice from %r has %s words and no %s twin (title_<code>/body_<code>): an office in that "
                       "language reads it folded (DGO-3313, DGO-3678)", source, push.LANGS[lang]["name"]["en"],
                       "/".join(push.LANGS[c]["name"]["en"] for c in missing))


@app.post("/api/notifications")
def post_notification():
    """Create a notification from ANY source (the extensibility hook). Body:
    {source, title, [source_id, body, level, link, meta, resolves]}. `meta.actions` are the notice's answers
    ([{id, label, op, args}], flow.py): a list that is not one is refused, never trimmed. `meta.state:
    "resolved"` and `resolves` (the source_ids, of the same source, that this notice ends) close an episode
    (create_notification). A `resolves` that is not a list of up to 50 names is refused, never trimmed."""
    b = request.get_json(silent=True) or {}
    if not b.get("source") or not b.get("title"):
        return jsonify(error="source and title required"), 400
    if b.get("meta") and not isinstance(b.get("meta"), dict):   # a falsy meta was always read as {}
        return jsonify(error="meta is an object"), 400
    _, bad = flow.actions_of(b.get("meta"))
    if bad:
        return jsonify(error=bad), 400
    resolves = b.get("resolves")
    if resolves is not None and (not isinstance(resolves, list) or len(resolves) > 50
                                 or not all(isinstance(s, str) and s.strip() for s in resolves)):
        return jsonify(error="resolves is a list of up to 50 source_ids"), 400
    title, source_id, meta, link = b["title"], b.get("source_id"), b.get("meta"), b.get("link", "")
    # each twin goes into meta.<code> (only there: a malformed one is not kept), and the language of the notice's own
    # words into meta.lang; a source with words and no twin is warned
    meta = dict(meta or {})
    twins = _twins(b, meta)
    for code in push.LANGS:
        meta.pop(code, None)
    meta.update(twins)
    said = next((v for v in (b.get("lang"), meta.pop("lang", None)) if push.known(v)), None)
    lang = said or push.lang_of(title, b.get("body", ""), {})
    if lang:
        meta["lang"] = lang
    office = _from_office()
    if office is None:
        return jsonify(error="the link's door named no valid office"), 403
    # after the door's check: a refused notice does not use up its source's one warning
    _warn_untwinned(b["source"], title, b.get("body", ""), lang, twins)
    if office:
        # A board-less office's notice, carried here over the link (the MacBook's and the Dell's, DGO-2111 root 2).
        # Its episodes are its own: its ids never meet this office's same-named one. It says where it comes from.
        # What would act HERE is dropped: its answers (meta.actions) would run on this office, a relative link would
        # open this office's app, and meta.to names this office's people.
        meta = {k: v for k, v in (meta or {}).items() if k not in ("actions", "to")}
        meta["office"] = office
        source_id = f"{office}:{source_id}" if source_id else None
        resolves = [f"{office}:{s}" for s in resolves] if resolves else resolves
        title = f"{office} · {title}"
        for code in twins:                                                   # each twin names the office too
            if meta[code].get("title"):
                meta[code] = dict(meta[code], title=f"{office} · {meta[code]['title']}")
        link = link if str(link or "").startswith(("http://", "https://")) else ""
    nid, created = create_notification(
        b["source"], title, source_id=source_id, body=b.get("body", ""),
        level=b.get("level", "info"), link=link, meta=meta, resolves=resolves,
    )
    return jsonify(id=nid, created=created), (201 if created else 200)


@app.post("/api/notifications/<int:nid>/read")
def mark_read(nid):
    """Mark read (default) or unread ({read:false})."""
    read = 0 if (request.get_json(silent=True) or {}).get("read") is False else 1
    with _db() as c:
        cur = c.execute(
            "UPDATE notifications SET is_read=?, updated_at=? WHERE id=?", (read, _now(), nid)
        )
    if cur.rowcount == 0:
        return jsonify(error="not_found"), 404
    return jsonify(ok=True, is_read=bool(read))


@app.post("/api/notifications/read-all")
def read_all():
    with _db() as c:
        cur = c.execute("UPDATE notifications SET is_read=1, updated_at=? WHERE is_read=0", (_now(),))
    return jsonify(ok=True, updated=cur.rowcount)


@app.get("/api/notifications/unread-count")
def unread_count():
    with _db() as c:
        n = c.execute("SELECT COUNT(*) n FROM notifications WHERE is_read=0").fetchone()["n"]
    return jsonify(count=n)


def _bucket(level):
    lv = (level or "info").lower()
    if lv in ("error", "fatal", "critical"):
        return "error"
    if lv in ("warning", "warn"):
        return "warning"
    return "info"


@app.get("/api/notifications/stats")
def stats():
    """Aggregate facets for the dashboard KPI strip + filter chips: total, unread,
    counts per level bucket (error/warning/info), and per source. Cheap; UI polls it."""
    with _db() as c:
        rows = c.execute(
            "SELECT source, coalesce(level,'info') level, is_read FROM notifications"
        ).fetchall()
    total = len(rows)
    unread = sum(1 for r in rows if not r["is_read"])
    by_level = {"error": 0, "warning": 0, "info": 0}
    unread_by_level = {"error": 0, "warning": 0, "info": 0}
    by_source = {}
    unread_by_source = {}
    for r in rows:
        b = _bucket(r["level"])
        by_level[b] += 1
        src = r["source"] or "system"
        by_source[src] = by_source.get(src, 0) + 1
        if not r["is_read"]:
            unread_by_level[b] += 1
            unread_by_source[src] = unread_by_source.get(src, 0) + 1
    return jsonify(
        total=total,
        unread=unread,
        by_level=by_level,
        unread_by_level=unread_by_level,
        by_source=by_source,
        unread_by_source=unread_by_source,
    )


@app.delete("/api/notifications/<int:nid>")
def delete_notification(nid):
    """Dismiss a single notification. NOTE: a still-unresolved GlitchTip issue will be
    re-created on the next poll (dedupe by source_id) — that's intended (the error is
    still live); permanent removal = resolve it in GlitchTip."""
    with _db() as c:
        cur = c.execute("DELETE FROM notifications WHERE id=?", (nid,))
    if cur.rowcount == 0:
        return jsonify(error="not_found"), 404
    return jsonify(ok=True)


@app.post("/api/notifications/clear-read")
def clear_read():
    """Bulk-dismiss every already-read notification (declutter). Unread are kept."""
    with _db() as c:
        cur = c.execute("DELETE FROM notifications WHERE is_read=1")
    return jsonify(ok=True, deleted=cur.rowcount)


@app.get("/healthz")
def healthz():
    """RED (503) whenever this service cannot do its job.

    Health = storage readable AND the GlitchTip poller actually polling. It previously
    returned {"ok":true,"token":false} with HTTP 200 — reporting its own blindness in a field
    while telling Docker it was fine. A check that cannot fail is not a check: if we cannot see
    issues, nothing downstream can, and the only honest answer is 503."""
    db_ok = True
    try:
        with _db() as c:
            c.execute("SELECT 1 FROM notifications LIMIT 1")
    except Exception:
        db_ok = False
    poll_ok, poll_detail = poller_health()
    ok = db_ok and poll_ok
    status = 200 if ok else 503
    return jsonify(
        ok=ok,
        token=bool(GLITCHTIP_TOKEN),
        db=db_ok,
        poller=poll_ok,
        detail=poll_detail if not ok else "ok",
        # the stream is said, not judged: notices keep working when redis is away (flowpub, DGO-1402)
        flow={"on": _flowpub is not None, **(_flowpub.stats() if _flowpub is not None else {})},
    ), status


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


# the page names its scripts and styles by their content, and the browser keeps those a year (DGO-4402). Mounted like flowpub;
# without it they are asked about on every opening, as before.
try:
    import asset_version
    asset_version.flask(app, "static", pages={"index"})
except Exception as _e:            # not mounted, or broken: the app starts all the same, and says so
    print("[notifications] its files are asked for on every opening:", _e, file=_sys.stderr, flush=True)


# Start the poller exactly once. Under gunicorn this is invoked from post_worker_init
# with a SINGLE worker, so only one poll loop ever runs (no dedupe race).
def start_poller():
    threading.Thread(target=poll_loop, name="glitchtip-poller", daemon=True).start()


# Ensure the schema exists as soon as the module is imported (gunicorn worker import,
# or `python app.py`) so the REST API is usable before the first poll cycle.
try:
    init_db()
except Exception as e:  # pragma: no cover — never block startup on a transient FS error
    app.logger.warning("init_db at import failed (will retry in poller): %s", e)
try:
    push.setup(app)   # its two tables, /api/push/*, and the VAPID key made at the first start
except Exception as e:  # pragma: no cover — the notices work whatever push does
    app.logger.warning("push setup failed (notices still work): %s", e)


if __name__ == "__main__":
    start_poller()
    app.run("0.0.0.0", int(os.getenv("PORT", "8977")))
