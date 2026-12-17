"""store — «חשבונות»' own records: one SQLite file in the app's folder (msg 1980, DGO-2632).

  accounts   an office user name → the entity it is (an id of «ישויות»), and the role it is to have — the role the
             invitation carries while the account is not in the office's sign-in yet; once it is, the sign-in's role
             is the one that counts (office.py says which)
  events     every change: who, when, which account, before and after

Nothing else: the person's details are the entity's, the password, the code roads and the role in force are the
sign-in's (forward-auth). A row is removed outright — it is a link, and removing it signs no one out.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

DATA = Path(os.environ.get("ACCOUNTS_DATA", "/data"))
ROLES = ("admin", "member")
# a sign-in name as forward-auth writes it (hooks/invite, hooks/telegram): a migrated one may have capitals
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
# an entity's id as «ישויות» makes it (entities/store.py: `ent_` and 12 hex)
ENTITY = re.compile(r"^ent_[0-9a-f]{6,32}$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
  name TEXT PRIMARY KEY, entity TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'member',
  created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  at INTEGER NOT NULL, name TEXT NOT NULL, summary TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '',
  detail TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_by_name ON events(name);
"""


class Refused(ValueError):
    """A change the store does not take, in words a person can act on."""


_lock = threading.Lock()
_local = threading.local()


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        DATA.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DATA / "accounts.db", timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        _local.c = c
    return c


@contextlib.contextmanager
def _tx():
    """One write: alone (the lock), and whole — committed, or rolled back when anything in it fails."""
    with _lock:
        c = conn()
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise


def init() -> None:
    with _tx() as c:
        c.executescript(SCHEMA)


def now() -> int:
    return int(time.time())


def _row(c, name: str) -> dict | None:
    r = c.execute("SELECT name, entity, role, created_at, updated_at FROM accounts WHERE name = ?", (name,)).fetchone()
    return dict(r) if r else None


def _event(c, name: str, summary: str, actor: str, before, after) -> None:
    c.execute("INSERT INTO events (at, name, summary, actor, detail) VALUES (?, ?, ?, ?, ?)",
              (now(), name, summary, actor, json.dumps({"before": before, "after": after}, ensure_ascii=False)))


def listing() -> list[dict]:
    return [dict(r) for r in conn().execute(
        "SELECT name, entity, role, created_at, updated_at FROM accounts ORDER BY name")]


def get(name: str) -> dict | None:
    return _row(conn(), name)


def put(name: str, entity: str | None = None, role: str | None = None, actor: str = "") -> dict:
    """An account's link and role: a new row, or the fields given changed. `entity` "" unlinks."""
    name = (name or "").strip()
    if not NAME.match(name):
        raise Refused(f"«{name}» is not an office user name (letters, digits, . _ -; up to 32)")
    if entity is not None:
        entity = entity.strip()
        if entity and not ENTITY.match(entity):
            raise Refused(f"«{entity}» is not an entity's id (ent_…)")
    if role is not None and role not in ROLES:
        raise Refused(f"a role is one of {', '.join(ROLES)}, not «{role}»")
    with _tx() as c:
        before = _row(c, name)
        t = now()
        if before is None:
            c.execute("INSERT INTO accounts (name, entity, role, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                      (name, entity or "", role or "member", t, t))
        else:
            c.execute("UPDATE accounts SET entity = ?, role = ?, updated_at = ? WHERE name = ?",
                      (before["entity"] if entity is None else entity, before["role"] if role is None else role, t, name))
        after = _row(c, name)
        if before is None or (before["entity"], before["role"]) != (after["entity"], after["role"]):
            what = "נוצר" if before is None else "השתנה"
            _event(c, name, f"החשבון {name} {what}", actor,
                   before and {k: before[k] for k in ("entity", "role")}, {k: after[k] for k in ("entity", "role")})
        return after


def remove(name: str, actor: str = "") -> None:
    with _tx() as c:
        before = _row(c, name)
        if before is None:
            raise LookupError(name)
        c.execute("DELETE FROM accounts WHERE name = ?", (name,))
        _event(c, name, f"הקישור של {name} הוסר", actor, {k: before[k] for k in ("entity", "role")}, None)


def events(name: str = "", limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit or 50), 500))
    q, args = "SELECT at, name, summary, actor, detail FROM events", []
    if name:
        q, args = q + " WHERE name = ?", [name]
    rows = conn().execute(q + " ORDER BY rowid DESC LIMIT ?", (*args, limit)).fetchall()
    return [dict(r, detail=json.loads(r["detail"] or "{}")) for r in rows]
