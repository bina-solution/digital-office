#!/usr/bin/env python3
"""attendance — «נוכחות»: the office's time clock (DGO-3503, msg 4979).

Hours per person, per project: a start/stop timer, manual entries, a day journal, a month calendar,
reports, and a paid/unpaid mark on every entry. All of it in one SQLite file under $ATTENDANCE_DATA
(data/attendance/state).

People are «חשבונות» (GET /api/accounts with ACCOUNTS_API_TOKEN) — the office's accounts, each with its
entity; they are cached in the people table, so a moment the accounts app is down still shows the names.
Projects are this app's fixed list (clients / Bina Solutions / the digital office), the one the owner
named in msg 4979.

Who is looking: forward-auth's X-authentik-username (the console's /a/ proxy writes it, proved). An
account with full permissions (admins) may look at any person and may switch the «who» select; the owner
and Examplen both manage hours.

API (JSON): GET /api/state?view=me|all|<account>&month=YYYY-MM · POST /api/timer {action, project, person}
· POST /api/entries {id?, person, project, date, minutes, note, paid} · DELETE /api/entries/<id>
· POST /api/paid {month, person?} · GET /api/people · GET /healthz
"""
from __future__ import annotations

import datetime
import http.server
import json
import os
import re
import socketserver
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

DATA = os.environ.get("ATTENDANCE_DATA", "/data")
DB_PATH = os.path.join(DATA, "attendance.db")
PORT = int(os.environ.get("ATTENDANCE_PORT", "9020"))
ACCOUNTS_URL = (os.environ.get("ACCOUNTS_URL") or "http://accounts:8974").rstrip("/")
ACCOUNTS_TOKEN = os.environ.get("ACCOUNTS_API_TOKEN", "")
OWNER = os.environ.get("ATTENDANCE_OWNER", "akadmin")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

#: the owner's list (msg 4979): a client's project, Bina Solutions's own work, and the digital office
PROJECTS = [
    ("exampleu", "דוגמה", "client"),
    ("kol-barama", "לקוח לדוגמה", "client"),
    ("bina-internal", "בינה פתרונות · שיחות פנימיות", "internal"),
    ("bina-bizdev", "בינה פתרונות · פיתוח עסקי", "internal"),
    ("bina-investors", "בינה פתרונות · משקיעים", "internal"),
    ("bina-sales", "בינה פתרונות · מכירות", "internal"),
    ("dgo", "הלשכה הדיגיטלית", "internal"),
]
PROJECT_IDS = {p[0] for p in PROJECTS}

#: what Examplen already worked (msg 4979): an hour in November (unpaid), the three-hour meeting on the 1st of
#: this month, and today's hour and a half — in the client project, since Examplen manages his hours against דוגמה
SEED = [
    ("examplen", "exampleu", "2026-11-30", 60, "שעה מנובמבר — לא שולמה", 0),
    ("examplen", "exampleu", "2026-12-01", 180, "פגישה של שלוש שעות ב-1.12", 0),
    ("examplen", "exampleu", "2026-12-15", 90, "שעה וחצי היום", 0),
]

#: the last resort when the accounts app did not answer and the cache is empty
FALLBACK_PEOPLE = [
    {"account": "akadmin", "display": "ישראל ישראלי", "entity_id": "ent_310248f43bb9", "email": "", "role": "admin", "state": "active"},
    {"account": "examplen", "display": "דוגמה פרידברג", "entity_id": "ent_ad84a28d406a", "email": "", "role": "admin", "state": "invited"},
]

_people_lock = threading.Lock()
_people_at = 0.0


def now() -> datetime.datetime:
    """The office's clock — TZ is Asia/Jerusalem in the compose."""
    return datetime.datetime.now()


def iso() -> str:
    return now().isoformat(timespec="seconds")


def today() -> str:
    return now().strftime("%Y-%m-%d")


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init() -> None:
    os.makedirs(DATA, exist_ok=True)
    con = connect()
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS people (
            account TEXT PRIMARY KEY, display TEXT, entity_id TEXT, email TEXT,
            role TEXT, state TEXT, updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, name TEXT, kind TEXT, ord INTEGER
        );
        CREATE TABLE IF NOT EXISTS entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person TEXT NOT NULL, project TEXT NOT NULL,
            date TEXT NOT NULL, minutes INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '', paid INTEGER NOT NULL DEFAULT 0,
            started_at TEXT, ended_at TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
        """
    )
    for i, (pid, name, kind) in enumerate(PROJECTS):
        con.execute(
            "INSERT INTO projects (id, name, kind, ord) VALUES (?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, kind=excluded.kind, ord=excluded.ord",
            (pid, name, kind, i),
        )
    if not con.execute("SELECT 1 FROM meta WHERE k='seeded'").fetchone():
        stamp = iso()
        for person, project, date, minutes, note, paid in SEED:
            con.execute(
                "INSERT INTO entries (person, project, date, minutes, note, paid, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (person, project, date, minutes, note, paid, stamp, stamp),
            )
        con.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('seeded', ?)", (stamp,))
    con.commit()
    con.close()


def fetch_accounts() -> list | None:
    if not ACCOUNTS_TOKEN:
        return None
    req = urllib.request.Request(
        f"{ACCOUNTS_URL}/api/accounts",
        headers={"Authorization": f"Bearer {ACCOUNTS_TOKEN}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            doc = json.loads(r.read().decode() or "{}")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    rows = doc.get("accounts") if isinstance(doc, dict) else None
    return rows if isinstance(rows, list) else None


def refresh_people(force: bool = False) -> None:
    global _people_at
    with _people_lock:
        if not force and time.time() - _people_at < 60:
            return
        rows = fetch_accounts()
        if rows is None:
            return
        _people_at = time.time()
        con = connect()
        stamp = iso()
        for a in rows:
            if not isinstance(a, dict) or not a.get("name"):
                continue
            con.execute(
                "INSERT INTO people (account, display, entity_id, email, role, state, updated_at) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(account) DO UPDATE SET "
                "display=excluded.display, entity_id=excluded.entity_id, email=excluded.email, "
                "role=excluded.role, state=excluded.state, updated_at=excluded.updated_at",
                (
                    str(a["name"]),
                    str(a.get("display") or a["name"]),
                    str(a.get("entity_id") or ""),
                    str(a.get("email") or ""),
                    str(a.get("role") or "member"),
                    str(a.get("state") or ""),
                    stamp,
                ),
            )
        con.commit()
        con.close()


def people_list(force: bool = False) -> list[dict]:
    refresh_people(force=force)
    con = connect()
    rows = [
        dict(r)
        for r in con.execute(
            "SELECT account, display, entity_id, email, role, state FROM people "
            "ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, display"
        )
    ]
    con.close()
    return rows or [dict(p) for p in FALLBACK_PEOPLE]


def viewer(headers) -> str:
    name = (headers.get("X-authentik-username") or "").strip()
    return name or OWNER


def person_of(account: str) -> dict | None:
    for p in people_list():
        if p["account"] == account:
            return p
    return None


# ── the API's answers ────────────────────────────────────────────────────────────────────────────────


def build_state(query: dict, headers) -> dict:
    who = viewer(headers)
    people = people_list()
    by_account = {p["account"]: p for p in people}
    me = by_account.get(who) or {
        "account": who, "display": who, "role": "member", "entity_id": "", "email": "", "state": ""}
    is_admin = me.get("role") == "admin"

    view = (query.get("view") or ["me"])[0]
    if view == "all":
        scope = [p["account"] for p in people] if is_admin else [who]
        if not is_admin:
            view = "me"
    elif view in ("", "me"):
        view = "me"
        scope = [who]
    else:
        if is_admin and view in by_account:
            scope = [view]
        else:
            view = "me"
            scope = [who]

    month = (query.get("month") or [""])[0]
    if not re.fullmatch(r"\d{4}-\d{2}", month or ""):
        month = now().strftime("%Y-%m")

    con = connect()
    marks = ",".join("?" * max(1, len(scope)))
    rows = con.execute(
        f"SELECT id, person, project, date, minutes, note, paid, started_at, ended_at "
        f"FROM entries WHERE date LIKE ? AND person IN ({marks}) ORDER BY date, id",
        (month + "%", *scope),
    ).fetchall()
    running = con.execute(
        f"SELECT id, person, project, date, minutes, note, paid, started_at, ended_at "
        f"FROM entries WHERE person IN ({marks}) AND ended_at IS NULL AND started_at IS NOT NULL "
        f"ORDER BY id DESC",
        tuple(scope),
    ).fetchall()
    projects = [dict(r) for r in con.execute("SELECT id, name, kind FROM projects ORDER BY ord")]
    con.close()
    return {
        "me": {"account": me["account"], "display": me["display"], "role": me.get("role") or "member",
               "admin": is_admin, "entity_id": me.get("entity_id") or ""},
        "view": view,
        "people": people,
        "projects": projects,
        "month": month,
        "today": today(),
        "now": iso(),
        "entries": [dict(r) for r in rows],
        "running": [dict(r) for r in running],
    }


def _target_person(body: dict, headers) -> tuple[str, bool]:
    """(the person this write is for, the viewer) — an admin may write for another account."""
    who = viewer(headers)
    me = person_of(who) or {"role": "member"}
    want = str(body.get("person") or who)
    if want == who:
        return who, True
    if me.get("role") == "admin":
        return want, True
    return who, False


def do_timer(body: dict, headers) -> tuple[dict, int]:
    action = str(body.get("action") or "")
    person = str(body.get("person") or viewer(headers))
    who = viewer(headers)
    me = person_of(who) or {"role": "member"}
    if person != who and me.get("role") != "admin":
        return {"error": "אין הרשאה"}, 403
    con = connect()
    try:
        if action == "start":
            project = str(body.get("project") or "")
            if project not in PROJECT_IDS:
                return {"error": "פרויקט לא ידוע"}, 400
            open_row = con.execute(
                "SELECT id FROM entries WHERE person=? AND ended_at IS NULL AND started_at IS NOT NULL "
                "ORDER BY id DESC LIMIT 1", (person,),
            ).fetchone()
            if open_row:
                row = con.execute("SELECT * FROM entries WHERE id=?", (open_row["id"],)).fetchone()
                return dict(row), 200
            stamp = iso()
            cur = con.execute(
                "INSERT INTO entries (person, project, date, minutes, note, paid, started_at, ended_at, created_at, updated_at) "
                "VALUES (?,?,?,0,'',0,?,NULL,?,?)",
                (person, project, today(), stamp, stamp, stamp),
            )
            con.commit()
            row = con.execute("SELECT * FROM entries WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(row), 201
        if action == "stop":
            row = con.execute(
                "SELECT * FROM entries WHERE person=? AND ended_at IS NULL AND started_at IS NOT NULL "
                "ORDER BY id DESC LIMIT 1", (person,),
            ).fetchone()
            if not row:
                return {"error": "אין שעון רץ"}, 404
            try:
                started = datetime.datetime.fromisoformat(row["started_at"])
            except ValueError:
                started = now()
            minutes = max(1, int(round((now() - started).total_seconds() / 60)))
            con.execute(
                "UPDATE entries SET ended_at=?, minutes=?, date=?, updated_at=? WHERE id=?",
                (iso(), minutes, started.strftime("%Y-%m-%d"), iso(), row["id"]),
            )
            con.commit()
            row = con.execute("SELECT * FROM entries WHERE id=?", (row["id"],)).fetchone()
            return dict(row), 200
        return {"error": "פעולה לא ידועה"}, 400
    finally:
        con.close()


def do_entry(body: dict, headers) -> tuple[dict, int]:
    who = viewer(headers)
    me = person_of(who) or {"role": "member"}
    is_admin = me.get("role") == "admin"
    con = connect()
    try:
        eid = body.get("id")
        if eid is not None:
            row = con.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
            if not row:
                return {"error": "רשומה לא נמצאה"}, 404
            if not is_admin and row["person"] != who:
                return {"error": "אין הרשאה"}, 403
            person = row["person"]
            project = str(body.get("project") or row["project"])
            date = str(body.get("date") or row["date"])
            minutes = int(body.get("minutes", row["minutes"]))
            note = str(body.get("note", row["note"]))
            paid = int(bool(body.get("paid", row["paid"])))
        else:
            person = str(body.get("person") or who)
            if person != who and not is_admin:
                return {"error": "אין הרשאה"}, 403
            project = str(body.get("project") or "")
            date = str(body.get("date") or today())
            minutes = int(body.get("minutes") or 0)
            note = str(body.get("note") or "")
            paid = int(bool(body.get("paid") or False))
        if project not in PROJECT_IDS:
            return {"error": "פרויקט לא ידוע"}, 400
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            return {"error": "תאריך לא תקין"}, 400
        if minutes <= 0:
            return {"error": "המשך חייב להיות גדול מאפס"}, 400
        if eid is not None:
            con.execute(
                "UPDATE entries SET project=?, date=?, minutes=?, note=?, paid=?, updated_at=? WHERE id=?",
                (project, date, minutes, note, paid, iso(), int(eid)),
            )
            con.commit()
            row = con.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
            return dict(row), 200
        stamp = iso()
        cur = con.execute(
            "INSERT INTO entries (person, project, date, minutes, note, paid, started_at, ended_at, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,NULL,NULL,?,?)",
            (person, project, date, minutes, note, paid, stamp, stamp),
        )
        con.commit()
        row = con.execute("SELECT * FROM entries WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row), 201
    finally:
        con.close()


def do_delete(eid, headers) -> tuple[dict, int]:
    who = viewer(headers)
    me = person_of(who) or {"role": "member"}
    con = connect()
    try:
        try:
            row = con.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
        except (TypeError, ValueError):
            return {"error": "מזהה לא תקין"}, 400
        if not row:
            return {"error": "רשומה לא נמצאה"}, 404
        if me.get("role") != "admin" and row["person"] != who:
            return {"error": "אין הרשאה"}, 403
        con.execute("DELETE FROM entries WHERE id=?", (int(eid),))
        con.commit()
        return {"ok": True}, 200
    finally:
        con.close()


def do_paid(body: dict, headers) -> tuple[dict, int]:
    who = viewer(headers)
    me = person_of(who) or {"role": "member"}
    month = str(body.get("month") or now().strftime("%Y-%m"))
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        return {"error": "חודש לא תקין"}, 400
    person = str(body.get("person") or "")
    if person not in ("", "all") and person != who and me.get("role") != "admin":
        return {"error": "אין הרשאה"}, 403
    con = connect()
    try:
        if person and person != "all":
            cur = con.execute(
                "UPDATE entries SET paid=1, updated_at=? WHERE date LIKE ? AND person=? AND paid=0",
                (iso(), month + "%", person),
            )
        else:
            if me.get("role") != "admin":
                return {"error": "אין הרשאה"}, 403
            cur = con.execute(
                "UPDATE entries SET paid=1, updated_at=? WHERE date LIKE ? AND paid=0",
                (iso(), month + "%"),
            )
        con.commit()
        return {"ok": True, "changed": cur.rowcount}, 200
    finally:
        con.close()


# ── the HTTP layer ───────────────────────────────────────────────────────────────────────────────────


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def _json(self, payload: dict, code: int = 200) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self) -> dict:
        length = int(self.headers.get("content-length") or 0)
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            doc = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            return {}
        return doc if isinstance(doc, dict) else {}

    def _route(self) -> str:
        return urllib.parse.urlsplit(self.path).path.rstrip("/") or "/"

    def _query(self) -> dict:
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        query = self._query()
        if path == "/healthz":
            return self._json({"ok": True})
        if path.startswith("/api/"):
            try:
                if path == "/api/state":
                    return self._json(build_state(query, self.headers))
                if path == "/api/people":
                    return self._json({"people": people_list(force=True)})
            except Exception as e:  # noqa: BLE001 — a broken read answers its reason, never the traceback
                return self._json({"error": str(e)}, 500)
            return self._json({"error": "not found"}, 404)
        # the screen: static files, and the page itself for every path under the mount (G83: links work)
        rel = path.lstrip("/")
        candidate = os.path.join(ROOT, rel)
        if rel and os.path.isfile(candidate) and ".." not in rel:
            self.path = "/" + rel
        else:
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        body = self._read_body()
        try:
            if path == "/api/timer":
                out, code = do_timer(body, self.headers)
            elif path == "/api/entries":
                out, code = do_entry(body, self.headers)
            elif path == "/api/paid":
                out, code = do_paid(body, self.headers)
            else:
                return self._json({"error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, 500)
        return self._json(out, code)

    def do_DELETE(self):
        path = urllib.parse.urlsplit(self.path).path
        m = re.match(r"^/api/entries/(\d+)$", path)
        if not m:
            return self._json({"error": "not found"}, 404)
        try:
            out, code = do_delete(m.group(1), self.headers)
        except Exception as e:  # noqa: BLE001
            return self._json({"error": str(e)}, 500)
        return self._json(out, code)

    def log_message(self, *a):
        pass


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    init()
    print(f"attendance on :{PORT}", flush=True)
    Server(("0.0.0.0", PORT), Handler).serve_forever()
