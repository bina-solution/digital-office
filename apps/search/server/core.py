"""core — «חיפוש»: ONE index over what every app of the DGO gives it (DGO-4127).

WHAT IT IS. An index, not a second store: every record stays in the app it belongs to, and this service READS what
each app declares it gives (its `search.json`, below) into one SQLite FTS5 index on its own store (data/search/state).
Dropped, it is rebuilt from the apps. The matching is Hebrew's, the rule «מסמכים» already searches by (hebrew.py).

HOW AN APP GIVES. The app — never this one — declares it, in its own directory: `apps/<app>/search.json`, which its
`app.json` hands to this service by `contributes.volumes.search` (mounted at /sources/<app>.json), with the token its
door asks for, when it asks for one, by `contributes.env.search`. The compiler merges both only while BOTH apps are
enabled, so a disabled app gives nothing and an uninstalled one leaves nothing behind. This service names no app.

    {"search": "search-source.v1", "app": "drive", "title": {"he": "קבצים", "en": "Files"},
     "sources": [{"id": "files", "title": {"he": "קבצים", "en": "Files"},
                  "url": "http://drive:8975/api/files?view=added",
                  "page": {"size": 1000, "size_param": "limit", "offset_param": "offset"},
                  "items": "files",
                  "fields": {"id": "{id}", "title": "{name}", "text": "{folder}", "at": "{created}"},
                  "link": {"module": "drive", "route": "open/{id}"},
                  "audience": "office", "every": 600}]}

- `title` (the file's) — the app's own name, on the chip that counts its results; a source's `title` names the source.
- `url` — a GET on the office network. `{days:-30}` in it is the date that many days from today (a window).
- `page` — absent: one answer is all of it. `offset_param` + `size_param`: pages until one comes back short.
  `cursor_param` + `next` (a path in the answer): pages while the answer names a next cursor.
- `items` — the path to the list in the answer (`data.rows`); empty: the answer is the list.
- `fields` — each a template over one record: `{a.b}` is a value by path, a list is its values (a dict's `name`, or
  the whole dict's values) joined by spaces, a missing value is empty. `id` and `title` are required; `text` is what
  else is searched and shown; `at` the time the record is of (ISO, a date, or unix seconds / milliseconds); `owner`
  the person a record belongs to, for `audience: owner`.
- `link` — where a result opens in the console: `#/m/<module>/<route>`. A person who came through the link's door
  from another DGO's console gets `#/m/<module>.<this DGO>/<route>`, the tile's name there (module-ref.js).
- `audience` — who may see the records, as the giving app's own door decides it: `office` (whoever is signed in to
  this DGO), `admins` (its admins), `owner` (the person `fields.owner` names, and the admins).
- `auth` — `{"bearer": "<ENV>"}` or `{"header": "<Header>", "env": "<ENV>"}`: the token is read from this
  service's environment, where the giving app's `contributes.env.search` put it. Never in the file.
- `timeout` — seconds one page may take (5…300, default 60): a slow app's source says so.
- `every` — seconds between two reads (60…86400, default 300). An event on the app's stream (`dgo:flow:<app>`)
  reads it again sooner: the index keeps itself current, it is not a nightly job.

WHAT IS NEVER DONE. A read that failed keeps the source's last good rows and says so (`sources`); a read that would
remove half of a source's rows or more, of a source of 50 rows and up, is refused the same way — an app that answered
empty for a moment is not «nothing found» («מסמכים»'s guard; a smaller source may empty). The service writes into no
app, and a token goes to its app's declared address only: a redirect is an error, and a token is never in one.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import hebrew

CONTRACT = "search-source.v1"
EVERY_DEFAULT, EVERY_MIN, EVERY_MAX = 300, 60, 86400
TIMEOUT_DEFAULT, TIMEOUT_MAX = 60.0, 300.0   # one page's answer: a source on a slow app declares more
MAX_PAGES = 400                       # a source that pages on for ever is a broken one, not a big one
MAX_ITEMS = 200_000                   # one source's rows, at most
MAX_ANSWER = 16 * 1024 * 1024         # one page's bytes, at most: a page is read, made rows and dropped (records)
BODY_KEEP = 4000                      # what of a record's text is kept for the snippet
BODY_FOLD = 20000                     # what of it is searched
SHRINK_FLOOR, SHRINK_SHARE = 50, 0.5  # «מסמכים»'s guard: below 50 rows a source may empty freely
AUDIENCES = ("office", "admins", "owner")
BATCH = 1000                          # rows per write transaction: a reader never waits on a long one (WAL)
SOON = 15.0                           # an app's event → its sources read again this many seconds later…
SOON_GAP = 60.0                       # …and never sooner than this after their last read (a bulk upload's events)
RANK_CAP = 3000                       # a query of more matches is ranked among the newest this many (Index.search)
COUNT_CAP = 1000                      # an app's count of matches stops here: «1000+» is what a person reads
_FIELD = re.compile(r"\{([^{}]+)\}")
_SRC_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  key TEXT UNIQUE NOT NULL,
  app TEXT NOT NULL, source TEXT NOT NULL, rid TEXT NOT NULL,
  title TEXT NOT NULL, body TEXT, module TEXT, route TEXT, at TEXT,
  audience TEXT NOT NULL, owner TEXT, digest TEXT, seen REAL);
CREATE INDEX IF NOT EXISTS items_source ON items(app, source);
CREATE INDEX IF NOT EXISTS items_audience ON items(audience, app);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, body, tags, content='', contentless_delete=1,
  tokenize="unicode61 remove_diacritics 0", prefix='2 3');
CREATE TABLE IF NOT EXISTS sources(
  app TEXT NOT NULL, source TEXT NOT NULL, last_ok REAL, last_try REAL, error TEXT, rows INTEGER, took REAL,
  added INTEGER, changed INTEGER, removed INTEGER, PRIMARY KEY(app, source));
"""


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S ") + msg, flush=True)


def _tok(kind: str, value: str) -> str:
    """A tag word of the index: never a word a person writes, and one token to FTS5 whatever the value is."""
    return "z" + kind + hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]


def tags_of(app: str, source: str, audience: str, owner: str) -> str:
    out = [_tok("app", app), _tok("src", f"{app}/{source}"), _tok("aud", audience)]
    if owner:
        out.append(_tok("own", owner))
    return " ".join(out)


# ── who sees what ──────────────────────────────────────────────────────────────────────────────────────────────────

class Viewer:
    """Who is asking: the office's operator (its CLI, its token: everything), or a person (name, admin)."""

    def __init__(self, name: str = "", admin: bool = False, operator: bool = False, via_link: bool = False):
        self.name, self.admin, self.operator, self.via_link = name, admin, operator, via_link

    def allowed(self) -> str:
        """The FTS5 expression of what this viewer may see — part of the match itself, so the top N is the top N of
        what they may see, never a top N with the others filtered out of it afterwards."""
        if self.operator or self.admin:
            return "tags:(" + " OR ".join(_tok("aud", a) for a in AUDIENCES) + ")"
        parts = [_tok("aud", "office")]
        if self.name:
            parts.append(_tok("own", self.name))
        return "tags:(" + " OR ".join(parts) + ")"

    def audiences(self) -> list:
        """The audiences of which this viewer may see something (an `owner` row only when it is theirs)."""
        if self.operator or self.admin:
            return list(AUDIENCES)
        return ["office", "owner"] if self.name else ["office"]

    def may(self, audience: str, owner: str) -> bool:
        if self.operator or self.admin:
            return True
        return audience == "office" or (audience == "owner" and bool(self.name) and owner == self.name)

    def __repr__(self):
        return "operator" if self.operator else f"{self.name or '?'}{' (admin)' if self.admin else ''}"


# ── the declarations ───────────────────────────────────────────────────────────────────────────────────────────────

class Bad(ValueError):
    pass


def _title(t, fallback: str) -> dict:
    if isinstance(t, dict):
        return {"he": str(t.get("he") or t.get("en") or fallback), "en": str(t.get("en") or t.get("he") or fallback)}
    return {"he": str(t or fallback), "en": str(t or fallback)}


def read_declaration(path: str) -> tuple[list, list]:
    """(sources, problems) of one app's search.json. A source that does not hold is a problem said by name, and the
    file's other sources still count."""
    problems, out = [], []
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        return [], [f"{os.path.basename(path)}: {e}"]
    if not isinstance(doc, dict) or doc.get("search") != CONTRACT:
        return [], [f"{os.path.basename(path)}: not a {CONTRACT} declaration"]
    app = str(doc.get("app") or "")
    if not _SRC_ID.match(app):
        return [], [f"{os.path.basename(path)}: `app` is missing or not an app id"]
    app_title = _title(doc.get("title"), app)            # the app's own name, for the chip that counts all its sources
    for i, s in enumerate(doc.get("sources") or []):
        try:
            out.append({**_source(app, s), "app_title": app_title})
        except Bad as e:
            problems.append(f"{app}: source {i + 1}: {e}")
    return out, problems


def _source(app: str, s: dict) -> dict:
    if not isinstance(s, dict):
        raise Bad("not an object")
    sid = str(s.get("id") or "")
    if not _SRC_ID.match(sid):
        raise Bad("`id` is missing or not lower-case letters, digits and '-'")
    url = str(s.get("url") or "")
    if not url.startswith(("http://", "https://")):
        raise Bad("`url` is not an http address")
    fields = s.get("fields") or {}
    if not isinstance(fields, dict) or not fields.get("id") or not fields.get("title"):
        raise Bad("`fields` needs `id` and `title`")
    audience = str(s.get("audience") or "")
    if audience not in AUDIENCES:
        raise Bad(f"`audience` is one of {', '.join(AUDIENCES)} — said, never assumed")
    if audience == "owner" and not fields.get("owner"):
        raise Bad("`audience: owner` needs `fields.owner`")
    page = s.get("page") or {}
    if page and not (("offset_param" in page and "size_param" in page) or ("cursor_param" in page and "next" in page)):
        raise Bad("`page` is offset_param + size_param, or cursor_param + next")
    auth = s.get("auth") or {}
    if auth and not (auth.get("bearer") or (auth.get("header") and auth.get("env"))):
        raise Bad("`auth` is {bearer: ENV} or {header, env}")
    link = s.get("link") or {}
    try:
        every = int(s.get("every") or EVERY_DEFAULT)
        timeout = float(s.get("timeout") or TIMEOUT_DEFAULT)
    except (TypeError, ValueError):
        raise Bad("`every` and `timeout` are seconds") from None
    return {"app": app, "id": sid, "key": f"{app}/{sid}", "title": _title(s.get("title"), sid), "url": url,
            "page": page, "items": str(s.get("items") or ""), "fields": {k: str(v) for k, v in fields.items()},
            "link": {"module": str(link.get("module") or ""), "route": str(link.get("route") or "")},
            "audience": audience, "auth": auth, "every": max(EVERY_MIN, min(EVERY_MAX, every)),
            "timeout": max(5.0, min(TIMEOUT_MAX, timeout))}


def declarations(folder: str) -> tuple[list, list]:
    sources, problems, seen = [], [], set()
    for path in sorted(glob.glob(os.path.join(folder, "*.json"))):
        got, bad = read_declaration(path)
        problems += bad
        for s in got:
            if s["key"] in seen:
                problems.append(f"{s['key']}: declared twice — the first is kept")
                continue
            seen.add(s["key"])
            sources.append(s)
    return sources, problems


# ── reading a source ───────────────────────────────────────────────────────────────────────────────────────────────

def dig(obj, path: str):
    for part in [p for p in path.split(".") if p]:
        if isinstance(obj, dict):
            obj = obj.get(part)
        elif isinstance(obj, list) and part.isdigit() and int(part) < len(obj):
            obj = obj[int(part)]
        else:
            return None
    return obj


def _flat(v) -> str:
    if v is None or v is False:
        return ""
    if isinstance(v, dict):
        if "name" in v:
            return _flat(v["name"])
        return " ".join(_flat(x) for x in v.values() if not isinstance(x, (dict, list)))
    if isinstance(v, list):
        return " ".join(x for x in (_flat(i) for i in v) if x)
    if v is True:
        return ""
    return str(v)


def render(template: str, record: dict) -> str:
    return " ".join(_FIELD.sub(lambda m: _flat(dig(record, m.group(1).strip())), template).split())


def render_route(template: str, record: dict) -> str:
    """A link's route: each value URL-encoded («#» or «?» in an id is the id, not the address's), its «/» kept — a
    value may be a path of its own (Plane's `<workspace>/browse/<ref>/`)."""
    return _FIELD.sub(lambda m: urllib.parse.quote(_flat(dig(record, m.group(1).strip())).strip(), safe="/"),
                      template)


def when(value: str) -> str:
    """A record's time as ISO-8601 UTC, or empty: ISO with or without a zone, a date, unix seconds or milliseconds."""
    v = (value or "").strip()
    if not v:
        return ""
    # one record's odd date is that record's empty date, never the source's failure: «0001-01-01T00:00:00+02:00» and
    # «9999-12-31T23:00:00-05:00» overflow when moved to UTC (OverflowError, not ValueError — the second reader's find)
    try:
        if re.fullmatch(r"\d{9,13}(\.\d+)?", v):
            n = float(v)
            n = n / 1000 if n > 1e11 else n
            return datetime.fromtimestamp(n, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        if d.tzinfo is None:
            return d.strftime("%Y-%m-%dT%H:%M:%S")
        return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError, OSError):
        return ""


def _window(url: str, today: date | None = None) -> str:
    today = today or date.today()
    return re.sub(r"\{days:([+-]?\d{1,5})\}", lambda m: (today + timedelta(days=int(m.group(1)))).isoformat(), url)


def _with(url: str, params: dict) -> str:
    parts = urllib.parse.urlsplit(url)
    q = dict(urllib.parse.parse_qsl(parts.query, keep_blank_values=True))
    q.update({k: str(v) for k, v in params.items()})
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(q)))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A source's token goes to the address its app declared and nowhere else: a redirect is an HTTP error of its
    own (urllib would carry `Authorization` to any host it is sent to)."""

    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_get(url: str, headers: dict, timeout: float = 60.0):
    req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
    with _OPENER.open(req, timeout=timeout) as r:
        raw = r.read(MAX_ANSWER + 1)
    if len(raw) > MAX_ANSWER:
        raise RuntimeError(f"an answer over {MAX_ANSWER // 2**20} MB — the source pages smaller")
    return json.loads(raw)                               # bytes: no decoded copy of the page beside them


def _token(src: dict, env) -> tuple[dict, str]:
    """(headers, the token) of a source, the token from this service's environment, a stray CR/LF of a .env written
    on Windows taken off."""
    auth = src["auth"]
    if not auth:
        return {}, ""
    name = auth.get("bearer") or auth.get("env")
    token = (env.get(name, "") or "").strip()
    if not token:
        raise RuntimeError(f"no token: {name} is not in this service's environment (the app's contributes.env)")
    return ({"Authorization": f"Bearer {token}"} if auth.get("bearer") else {auth["header"]: token}), token


def records(src: dict, env=os.environ, get=http_get):
    """Every record the source gives, as the app answers them, page by page: a page is dropped once its records are
    taken (`items_of` reads them as they come). Raises with the reason on any failure, and the caller keeps what it
    had: a part of a source is never taken for the whole of it."""
    headers, _ = _token(src, env)
    url, page = _window(src["url"]), src["page"]
    offset, cursor, n_items, before = 0, None, 0, None
    size = {page["size_param"]: page.get("size", 500 if "offset_param" in page else 250)} \
        if page.get("size_param") else {}
    for _ in range(MAX_PAGES):
        if "offset_param" in page:
            target = _with(url, {**size, page["offset_param"]: offset})
        elif "cursor_param" in page:
            target = _with(url, {**size, **({page["cursor_param"]: cursor} if cursor else {})})
        else:
            target = url
        answer = get(target, headers, src.get("timeout", TIMEOUT_DEFAULT))
        rows = dig(answer, src["items"]) if src["items"] else answer
        nxt = dig(answer, page["next"]) if "cursor_param" in page else None
        del answer
        if not isinstance(rows, list):
            raise RuntimeError(f"the answer has no list at `{src['items'] or '.'}`")
        rows = [r for r in rows if isinstance(r, dict)]
        # an app that does not page answers the same page whatever the offset or cursor: said, not read 400 times
        first = json.dumps(rows[:1], sort_keys=True, default=str)
        if page and rows and first == before:
            raise RuntimeError("the app answered the same page twice — it does not page by "
                               f"`{page.get('offset_param') or page.get('cursor_param')}`")
        before = first
        n_items += len(rows)
        if n_items > MAX_ITEMS:
            raise RuntimeError(f"over {MAX_ITEMS} records")
        yield from rows
        if "offset_param" in page:
            if not rows or len(rows) < int(page.get("size", 500)):
                return
            offset += len(rows)
        elif "cursor_param" in page:
            cursor = nxt
            if not cursor or not rows:
                return
        else:
            return
    raise RuntimeError(f"still paging after {MAX_PAGES} pages")


def fetch(src: dict, env=os.environ, get=http_get) -> list:
    """`records`, as one list (a caller that wants them all at once: a test, a peek)."""
    return list(records(src, env, get))


def items_of(src: dict, records: list) -> dict:
    """key → the row the index keeps, from the records as the app answered them. A record with no id or no title is
    left out (counted by the caller as the difference)."""
    f, out = src["fields"], {}
    for r in records:
        rid = render(f["id"], r)
        title = render(f["title"], r)
        if not rid or not title:
            continue
        text = render(f.get("text", ""), r)
        owner = render(f.get("owner", ""), r) if src["audience"] == "owner" else ""
        if src["audience"] == "owner" and not owner:
            continue                                     # a personal record that names nobody is nobody's to see
        route = render_route(src["link"]["route"], r) if src["link"]["route"] else ""
        row = {"key": f"{src['key']}/{rid}", "app": src["app"], "source": src["id"], "rid": rid, "title": title[:500],
               "body": text[:BODY_FOLD], "module": src["link"]["module"], "route": route,
               "at": when(render(f.get("at", ""), r)), "audience": src["audience"], "owner": owner}
        row["digest"] = hashlib.sha1(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        out[row["key"]] = row
    return out


# ── the index ──────────────────────────────────────────────────────────────────────────────────────────────────────

class Index:
    def __init__(self, path: str):
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.path = path
        self.write_lock = threading.Lock()
        self.db = self._open()
        with self.write_lock, self.db:
            self.db.executescript(SCHEMA)
            if self.db.execute("PRAGMA user_version").fetchone()[0] != hebrew.FOLD_VERSION:
                self._refold()
        self.local = threading.local()

    def _open(self):
        db = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        db.row_factory = sqlite3.Row
        # the container's root is read-only: nothing SQLite would spill to a temp file can go anywhere but memory
        db.execute("PRAGMA temp_store=MEMORY")
        if self.path != ":memory:":
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=NORMAL")
        return db

    def _reader(self):
        """A reader of its own per thread (WAL): a search never waits for a sync's write."""
        if self.path == ":memory:":
            return self.db
        db = getattr(self.local, "db", None)
        if db is None:
            db = self.local.db = self._open()
        return db

    def _refold(self):
        """The folding changed: every row is folded again from what it keeps (title, the kept body) — at once, so a
        search answers meanwhile — and its digest is forgotten, so its source's next read writes it again whole
        from the app (the kept body is the first BODY_KEEP characters of up to BODY_FOLD searched)."""
        self.db.execute("UPDATE items SET digest=NULL")
        rows = self.db.execute("SELECT id, title, body, app, source, audience, owner FROM items").fetchall()
        self.db.execute("DELETE FROM fts")
        for r in rows:
            self.db.execute("INSERT INTO fts(rowid, title, body, tags) VALUES (?,?,?,?)",
                            (r["id"], hebrew.fold(r["title"]), hebrew.fold(r["body"]),
                             tags_of(r["app"], r["source"], r["audience"], r["owner"] or "")))
        self.db.execute(f"PRAGMA user_version={hebrew.FOLD_VERSION}")

    # a source's rows, replaced by what it answered now: what is the same is left as it is
    def replace(self, src: dict, rows: dict, now: float | None = None, accept_shrink: bool = False) -> dict:
        now = time.time() if now is None else now
        app, sid = src["app"], src["id"]
        with self.write_lock:
            have = {r["key"]: (r["id"], r["digest"]) for r in
                    self.db.execute("SELECT id, key, digest FROM items WHERE app=? AND source=?", (app, sid))}
            gone = [k for k in have if k not in rows]
            # «מסמכים»'s guard: a source of SHRINK_FLOOR rows and up does not lose SHRINK_SHARE of them in one read;
            # a smaller one may — its last entity deleted is gone, not kept findable until someone says so
            if not accept_shrink and len(have) >= SHRINK_FLOOR and len(gone) >= len(have) * SHRINK_SHARE:
                raise RuntimeError(f"it answered {len(rows)} of the {len(have)} kept — kept as they were "
                                   f"(`dgo search reindex {app}/{sid} --accept-shrink` takes the answer)")
            added = changed = 0
            pending = list(rows.values())
            for i in range(0, len(pending), BATCH):
                with self.db:
                    for row in pending[i:i + BATCH]:
                        old = have.get(row["key"])
                        if old and old[1] == row["digest"]:
                            continue
                        if old:
                            self.db.execute("DELETE FROM fts WHERE rowid=?", (old[0],))
                            self.db.execute("DELETE FROM items WHERE id=?", (old[0],))
                            changed += 1
                        else:
                            added += 1
                        cur = self.db.execute(
                            "INSERT INTO items(key, app, source, rid, title, body, module, route, at, audience, owner,"
                            " digest, seen) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (row["key"], app, sid, row["rid"], row["title"], row["body"][:BODY_KEEP], row["module"],
                             row["route"], row["at"], row["audience"], row["owner"], row["digest"], now))
                        self.db.execute("INSERT INTO fts(rowid, title, body, tags) VALUES (?,?,?,?)",
                                        (cur.lastrowid, hebrew.fold(row["title"]), hebrew.fold(row["body"]),
                                         tags_of(app, sid, row["audience"], row["owner"])))
            for i in range(0, len(gone), BATCH):
                with self.db:
                    for k in gone[i:i + BATCH]:
                        self.db.execute("DELETE FROM fts WHERE rowid=?", (have[k][0],))
                        self.db.execute("DELETE FROM items WHERE id=?", (have[k][0],))
        return {"rows": len(rows), "added": added, "changed": changed, "removed": len(gone)}

    def note(self, src: dict, ok: bool, took: float, error: str = "", counts: dict | None = None,
             now: float | None = None):
        now = time.time() if now is None else now
        c = counts or {}
        with self.write_lock, self.db:
            self.db.execute("INSERT INTO sources(app, source) VALUES (?,?) ON CONFLICT DO NOTHING", (src["app"], src["id"]))
            if ok:
                self.db.execute("UPDATE sources SET last_ok=?, last_try=?, error='', rows=?, took=?, added=?, "
                                "changed=?, removed=? WHERE app=? AND source=?",
                                (now, now, c.get("rows"), took, c.get("added"), c.get("changed"), c.get("removed"),
                                 src["app"], src["id"]))
            else:
                self.db.execute("UPDATE sources SET last_try=?, error=?, took=? WHERE app=? AND source=?",
                                (now, error[:500], took, src["app"], src["id"]))

    def forget_undeclared(self, keys: set) -> int:
        """Rows of a source no app declares any more (the app was disabled or uninstalled): gone with it."""
        with self.write_lock:
            stale = [(r["app"], r["source"]) for r in self.db.execute("SELECT DISTINCT app, source FROM items")
                     if f"{r['app']}/{r['source']}" not in keys]
            n = 0
            for app, sid in stale:
                with self.db:
                    ids = [r[0] for r in self.db.execute("SELECT id FROM items WHERE app=? AND source=?", (app, sid))]
                    for rid in ids:
                        self.db.execute("DELETE FROM fts WHERE rowid=?", (rid,))
                    self.db.execute("DELETE FROM items WHERE app=? AND source=?", (app, sid))
                    self.db.execute("DELETE FROM sources WHERE app=? AND source=?", (app, sid))
                    n += len(ids)
            return n

    def status(self) -> dict:
        db = self._reader()
        return {f"{r['app']}/{r['source']}": dict(r) for r in db.execute("SELECT * FROM sources")}

    def count(self) -> int:
        return self._reader().execute("SELECT count(*) FROM items").fetchone()[0]

    def search(self, q: str, viewer: Viewer, app: str = "", limit: int = 20, offset: int = 0) -> dict:
        """The best `limit` rows the viewer may see, and how many each app has of them (to COUNT_CAP; `capped`
        names the apps whose count stopped there)."""
        t0 = time.perf_counter()
        words = hebrew.match_expr(q)
        if not words:
            return {"q": q, "results": [], "by_app": {}, "capped": [], "total": 0, "took_ms": 0.0}
        match = "{title body} : (" + words + ") AND " + viewer.allowed()
        scope = match + (" AND tags:" + _tok("app", app) if app else "")
        db = self._reader()
        # bm25 is computed for EVERY match, so a word in half the index («של») cost 290 ms of N rows on the HP
        # (DGO-4127's measurement) where the index's own order costs 0.6. A query of more than RANK_CAP matches is
        # ranked among its RANK_CAP most recently indexed ones — the rowid bound is the index's own, and cheap.
        floor = db.execute("SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY rowid DESC LIMIT 1 OFFSET ?",
                           (scope, RANK_CAP - 1)).fetchone()
        top = db.execute("SELECT rowid FROM fts WHERE fts MATCH ? AND rowid >= ? "
                         "ORDER BY bm25(fts, 4.0, 1.0, 0.0) LIMIT ? OFFSET ?",
                         (scope, floor[0] if floor else 0, max(1, min(int(limit), 100)),
                          max(0, int(offset)))).fetchall()
        ids = [r[0] for r in top]
        rows = {r["id"]: r for r in db.execute(
            "SELECT * FROM items WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)} if ids else {}
        # each app counted on its own, to COUNT_CAP: the first N matches of all of them are the first-indexed app's
        # alone («של» counted 2000 for one app and none for six, DGO-4127's bench), and the app is a tag — no join
        by_app, capped = {}, []
        auds = viewer.audiences()                        # an app with none of what they may see costs no count
        for (a,) in db.execute("SELECT DISTINCT app FROM items WHERE audience IN (%s)" % ",".join("?" * len(auds)),
                               auds).fetchall():
            n = db.execute("SELECT count(*) FROM (SELECT rowid FROM fts WHERE fts MATCH ? LIMIT ?)",
                           (match + " AND tags:" + _tok("app", a), COUNT_CAP)).fetchone()[0]
            if n:
                by_app[a] = n
                if n >= COUNT_CAP:
                    capped.append(a)
        forms = hebrew.query_forms(q)
        out = []
        for i in ids:
            r = rows.get(i)
            if r is None or not viewer.may(r["audience"], r["owner"] or ""):
                continue                                 # the match said so already; asked twice, on purpose
            out.append({"app": r["app"], "source": r["source"], "id": r["rid"], "title": r["title"],
                        "snippet": snippet(r["body"] or "", forms), "at": r["at"] or "",
                        "link": link(r["module"], r["route"], viewer)})
        return {"q": q, "results": out, "by_app": by_app, "capped": capped, "total": sum(by_app.values()),
                "took_ms": round((time.perf_counter() - t0) * 1000, 1)}


def warm(path: str) -> float:
    """The index read once from disk at a start, so the first person's search is not the one that waits for the disk:
    on the loaded HP the first «עזריה» after a start took 2.8 s and the same search 0.2 s after it (DGO-4127).
    Seconds it took; never raises — a cold index is slower, never wrong."""
    t0 = time.perf_counter()
    for p in (path, path + "-wal"):
        try:
            with open(p, "rb") as f:
                while f.read(1 << 20):
                    pass
        except OSError:
            pass
    return time.perf_counter() - t0


def snippet(body: str, forms: list, width: int = 180) -> str:
    if not body:
        return ""
    at = hebrew.hit(body, forms)
    if at < 0:
        return body[:width].strip() + ("…" if len(body) > width else "")
    start = max(0, at - width // 3)
    text = body[start:start + width].strip()
    return ("…" if start else "") + text + ("…" if start + width < len(body) else "")


OFFICE = os.environ.get("DGO_OFFICE_ID", "").strip()


def link(module: str, route: str, viewer: Viewer, office: str | None = None) -> str:
    """The console's address of a result. Through the link's door the person is on ANOTHER DGO's console, where this
    DGO's tile is `<module>.<this DGO>` — and a bare `<module>` would open that console's own app of the name."""
    if not module:
        return ""
    office = OFFICE if office is None else office
    mod = f"{module}.{office}" if viewer.via_link and office else module
    return f"#/m/{mod}/{route}" if route else f"#/m/{mod}"


# ── keeping it current ─────────────────────────────────────────────────────────────────────────────────────────────

class Keeper:
    """Reads every declared source on its own clock, and sooner when its app says something on its stream."""

    def __init__(self, index: Index, folder: str, env=os.environ, fetcher=records, publish=None):
        self.index, self.folder, self.env, self.fetcher = index, folder, env, fetcher
        self.publish = publish or (lambda *a, **k: None)
        self.sources, self.problems = [], []
        self.due: dict = {}                              # source key → when it is read next (monotonic)
        self.last: dict = {}                             # source key → when its last read ended (monotonic)
        self.tick = time.monotonic()                     # the clock's last turn: /healthz says it
        self.failing: set = set()
        self.running: set = set()
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.reload()

    def reload(self):
        sources, problems = declarations(self.folder)
        with self.lock:
            self.sources, self.problems = sources, problems
            now = time.monotonic()
            for i, s in enumerate(sources):
                self.due.setdefault(s["key"], now + i * 2.0)   # the first reads spread out, not all at once
        for p in problems:
            log("declaration: " + p)
        gone = self.index.forget_undeclared({s["key"] for s in sources})
        if gone:
            log(f"{gone} rows of sources no app declares any more: removed")

    def by_key(self, key: str) -> dict | None:
        return next((s for s in self.sources if s["key"] == key), None)

    def read(self, src: dict, accept_shrink: bool = False) -> dict:
        """One source, now. The answer — or the reason — is what `sources` shows."""
        with self.lock:
            if src["key"] in self.running:
                return {"source": src["key"], "ok": False, "error": "already being read"}
            self.running.add(src["key"])
        t0 = time.perf_counter()
        try:
            rows = items_of(src, self.fetcher(src, self.env))   # page by page: no answer is kept whole
            counts = self.index.replace(src, rows, accept_shrink=accept_shrink)
            took = time.perf_counter() - t0
            self.index.note(src, True, took, counts=counts)
            if src["key"] in self.failing:
                self.failing.discard(src["key"])
                self.publish("source.recovered", f"החיפוש קורא שוב את {src['title']['he']}",
                             {"source": src["key"], "rows": counts["rows"]})
            if counts["added"] or counts["changed"] or counts["removed"]:
                self.publish("index.updated", f"{src['title']['he']}: {counts['added']} חדשים, "
                             f"{counts['changed']} השתנו, {counts['removed']} הוסרו",
                             {"source": src["key"], **counts, "took_s": round(took, 2)})
            return {"source": src["key"], "ok": True, **counts, "took_s": round(took, 2)}
        except Exception as e:                           # noqa: BLE001 — a source's failure is its own, never the service's
            took = time.perf_counter() - t0
            why = f"{type(e).__name__}: {e}" if not isinstance(e, RuntimeError) else str(e)
            if isinstance(e, urllib.error.HTTPError):
                why = f"HTTP {e.code} from {src['url'].split('?')[0]}"
            try:                                         # the reason is kept, published and logged: never the token
                token = _token(src, self.env)[1]
            except RuntimeError:
                token = ""
            if token and len(token) >= 4:
                why = why.replace(token, "…")
            try:
                self.index.note(src, False, took, error=why)
            except Exception as e2:                      # noqa: BLE001 — the index itself failing (disk): said below
                why += f" (and its state was not written: {type(e2).__name__})"
            if src["key"] not in self.failing:
                self.failing.add(src["key"])
                self.publish("source.failed", f"החיפוש לא הצליח לקרוא את {src['title']['he']}: {why}"[:290],
                             {"source": src["key"], "error": why[:300]})
            log(f"{src['key']}: {why}")
            return {"source": src["key"], "ok": False, "error": why}
        finally:
            with self.lock:
                self.running.discard(src["key"])
                self.last[src["key"]] = time.monotonic()
                self.due[src["key"]] = self.last[src["key"]] + src["every"]

    def soon(self, app: str, delay: float = SOON):
        """An app said something: its sources are read again in `delay` seconds (once, however many it said), and
        never sooner than SOON_GAP after their last read — a bulk upload's hundred events are a read a minute."""
        now = time.monotonic()
        with self.lock:
            for s in self.sources:
                at = max(now + delay, self.last.get(s["key"], -SOON_GAP) + SOON_GAP)
                if s["app"] == app and self.due.get(s["key"], at) > at:
                    self.due[s["key"]] = at
        self.wake.set()

    def apps(self) -> list:
        return sorted({s["app"] for s in self.sources})

    def run_forever(self):
        while True:
            self.tick = time.monotonic()
            nxt = self.tick + 60
            try:
                now = time.monotonic()
                with self.lock:
                    ready = [s for s in self.sources
                             if self.due.get(s["key"], 0) <= now and s["key"] not in self.running]
                    nxt = min([self.due.get(s["key"], now + 60) for s in self.sources] or [now + 60])
                for s in ready:
                    self.read(s)
                    self.tick = time.monotonic()
            except Exception as e:                       # noqa: BLE001 — the clock never stops: the next turn tries again
                log(f"the clock: {type(e).__name__}: {e}")
                nxt = time.monotonic() + 30
            self.wake.wait(timeout=max(1.0, min(60.0, nxt - time.monotonic())))
            self.wake.clear()


def listen(keeper: Keeper, stop: threading.Event | None = None):
    """The apps' streams (flow.v1, `dgo:flow:<app>`), read through the platform's ONE redis client (flowpub's): an
    event of an app that gives the search reads that app's sources again soon. Never the index's own stream. Redis
    away is a slower index, never a broken one — the clock still reads every source."""
    try:
        sys.path.insert(0, "/opt/dgo")
        import flowpub
    except ImportError:
        log("flowpub is not mounted: the index is kept by its clock alone")
        return
    last: dict = {}
    while not (stop and stop.is_set()):
        apps = [a for a in keeper.apps() if a != "search"]
        if not apps:
            time.sleep(30)
            continue
        try:
            conn = flowpub._Conn()
            conn.sock.settimeout(40)
            while not (stop and stop.is_set()):
                apps = [a for a in keeper.apps() if a != "search"]
                keys = [flowpub.PREFIX + a for a in apps]
                conn.sock.sendall(flowpub._encode("XREAD", "COUNT", "100", "BLOCK", "25000", "STREAMS", *keys,
                                                  *[last.get(k, "$") for k in keys]))
                got = flowpub._reply(conn.f) or []
                for stream in got:
                    key = stream[0].decode() if isinstance(stream[0], bytes) else str(stream[0])
                    entries = stream[1] or []
                    if entries:
                        last[key] = entries[-1][0].decode() if isinstance(entries[-1][0], bytes) else entries[-1][0]
                        keeper.soon(key[len(flowpub.PREFIX):])
                for k in keys:                           # a stream read once is read from where it was, after
                    last.setdefault(k, "$")
                if set(last) - set(keys):                # an app no longer declared: not read
                    last = {k: v for k, v in last.items() if k in keys}
        except Exception as e:                           # noqa: BLE001
            log(f"the apps' streams: {type(e).__name__}: {e} — again in 30 s")
            try:
                conn.close()
            except Exception:                            # noqa: BLE001
                pass
            time.sleep(30)
