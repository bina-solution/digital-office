#!/usr/bin/env python3
"""attendance — «נוכחות»: the office's time clock (DGO-3503, msg 4979).

Hours per person, per project: a start/stop timer, manual entries, a day journal, a month calendar,
reports, and a paid/unpaid mark on every entry. All of it in one SQLite file under $ATTENDANCE_DATA
(data/attendance/state).

People are «חשבונות» (GET /api/accounts with ACCOUNTS_API_TOKEN) — the office's accounts, each with its
entity; they are cached in the people table, so a moment the accounts app is down still shows the names.
Projects are the office's own rows, added and renamed on the screen by an admin; a new office has one.

Who is looking: forward-auth's X-authentik-username (the console's /a/ proxy writes it, proved). An
account with full permissions (admins) may look at any person and may switch the «who» select.

API (JSON): GET /api/state?view=me|all|<account>&month=YYYY-MM · POST /api/timer {action, project, person}
· POST /api/entries {id?, person, project, date, minutes, note, paid} · DELETE /api/entries/<id>
· POST /api/projects {id?, name} · POST /api/paid {month, person?} · GET /api/people · GET /healthz
"""
from __future__ import annotations

import datetime
import http.server
import json
import os
import re
import secrets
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

#: a new office's one project. Every other is the office's own, added on the screen and kept in its database: no
#: client, no person and no hour is written here (DGO-4149)
FIRST_PROJECT = ("office", "הלשכה", "internal")

#: the office's admins, as forward-auth names them in X-authentik-groups (`|`-joined) — the console's own set. A linked
#: office's word for its people never carries the header (dgo-extend/link-proxy.py)
ADMIN_GROUPS = {"admins", "authentik-admins", "authentik Admins"}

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
    if not con.execute("SELECT 1 FROM projects").fetchone():
        con.execute("INSERT INTO projects (id, name, kind, ord) VALUES (?,?,?,0)", FIRST_PROJECT)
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
    return rows


def viewer(headers) -> str:
    name = (headers.get("X-authentik-username") or "").strip()
    return name or OWNER


def me_of(headers, people: list[dict] | None = None) -> dict:
    """Who is looking: the office's record of them, and an admin when the sign-in says so — an office with no «חשבונות»
    (a phone) has no other word for it. The office's agent signs in with the admins' group and is still not one here."""
    who = viewer(headers)
    me = next((p for p in (people_list() if people is None else people) if p["account"] == who), None) or {
        "account": who, "display": who, "role": "member", "entity_id": "", "email": "", "state": "active"}
    if me["role"] != "agent" and ADMIN_GROUPS & {g.strip() for g in (headers.get("X-authentik-groups") or "").split("|")}:
        me = {**me, "role": "admin"}
    return me


def known_project(con: sqlite3.Connection, pid: str) -> bool:
    return con.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone() is not None


# ── the API's answers ────────────────────────────────────────────────────────────────────────────────


def build_state(query: dict, headers) -> dict:
    who = viewer(headers)
    people = people_list()
    me = me_of(headers, people)
    if not any(p["account"] == who for p in people):
        people = [*people, me]
    con = connect()
    known = {p["account"] for p in people}   # …and whoever has hours here and no record: their hours are not hidden
    people = [*people, *({"account": a, "display": a, "role": "member", "entity_id": "", "email": "", "state": ""}
                         for (a,) in con.execute("SELECT DISTINCT person FROM entries ORDER BY person") if a not in known)]
    con.close()
    by_account = {p["account"]: p for p in people}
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


def do_timer(body: dict, headers) -> tuple[dict, int]:
    action = str(body.get("action") or "")
    person = str(body.get("person") or viewer(headers))
    who = viewer(headers)
    me = me_of(headers)
    if person != who and me.get("role") != "admin":
        return {"error": "אין הרשאה"}, 403
    con = connect()
    try:
        if action == "start":
            project = str(body.get("project") or "")
            if not known_project(con, project):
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
    me = me_of(headers)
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
        if not known_project(con, project):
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
    me = me_of(headers)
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


def do_project(body: dict, headers) -> tuple[dict, int]:
    """A project of the office: added, or — with its id — renamed. Its hours are kept under the id, so a new name is on
    every hour it has."""
    if me_of(headers).get("role") != "admin":
        return {"error": "אין הרשאה"}, 403
    name = " ".join(str(body.get("name") or "").split())
    if not 0 < len(name) <= 80:
        return {"error": "לפרויקט צריך שם, עד 80 תווים"}, 400
    pid = str(body.get("id") or "")
    con = connect()
    try:
        if pid and not known_project(con, pid):
            return {"error": "פרויקט לא ידוע"}, 404
        if con.execute("SELECT 1 FROM projects WHERE name=? AND id<>?", (name, pid)).fetchone():
            return {"error": "כבר יש פרויקט בשם הזה"}, 409
        if pid:
            con.execute("UPDATE projects SET name=? WHERE id=?", (name, pid))
        else:
            pid = "p-" + secrets.token_hex(4)
            con.execute("INSERT INTO projects (id, name, kind, ord) SELECT ?,?,'',COALESCE(MAX(ord),-1)+1 FROM projects",
                        (pid, name))
        con.commit()
        return {"id": pid, "name": name}, 200
    finally:
        con.close()


def do_paid(body: dict, headers) -> tuple[dict, int]:
    who = viewer(headers)
    me = me_of(headers)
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
            elif path == "/api/projects":
                out, code = do_project(body, self.headers)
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
