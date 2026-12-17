"""store — what this office sent through 019, kept in the app's own volume (sqlite, /data/sms.db).

One row per message: our id (also the `external_id` 019 reports back on), the number, the text, who asked
(`caller`, `ref` — e.g. examplex and its order), what 019 answered, and the delivery report once it arrives.
It is the history the screen, `history` and `GET /api/history` read. No credential is ever written here.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone

FIELDS = ("id", "at", "phone", "text", "source", "caller", "ref", "idempotency_key", "test", "state",
          "shipment_id", "error", "provider_status", "dlr_status", "dlr_text", "dlr_at", "operator", "updated_at",
          "send_at", "batch")

#: one row per CALL that sends something (a campaign of up to 500, a WhatsApp message, a one-time code): the
#: idempotency key is reserved here BEFORE 019 is asked. No text, no whole number and no code is in it.
SEND_FIELDS = ("id", "at", "key", "digest", "kind", "state", "count", "parts", "name", "campaign_name", "send_at",
               "shipment_id", "target", "test", "caller", "ref", "error", "provider_status", "updated_at")

#: states a message can be in. `sent` = 019 accepted it; the rest are what its delivery report said, or why
#: it never left (`failed`).
FINAL = {"delivered", "undelivered", "sent_no_receipt", "failed", "test"}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id() -> str:
    return "dgo" + uuid.uuid4().hex[:16]


class Store:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, at TEXT, phone TEXT, text TEXT,"
                " source TEXT, caller TEXT, ref TEXT, idempotency_key TEXT UNIQUE, test INTEGER, state TEXT,"
                " shipment_id TEXT, error TEXT, provider_status INTEGER, dlr_status TEXT, dlr_text TEXT,"
                " dlr_at TEXT, operator TEXT, updated_at TEXT)")
            have = {r[1] for r in self._db.execute("PRAGMA table_info(messages)")}
            for col in ("send_at", "batch"):                 # added 2026-11-24, over the rows already kept
                if col not in have:
                    self._db.execute(f"ALTER TABLE messages ADD COLUMN {col} TEXT")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS sends (id TEXT PRIMARY KEY, at TEXT, key TEXT UNIQUE NOT NULL, digest TEXT,"
                " kind TEXT, state TEXT, count INTEGER, parts INTEGER, name TEXT, campaign_name TEXT, send_at TEXT,"
                " shipment_id TEXT, target TEXT, test INTEGER, caller TEXT, ref TEXT, error TEXT,"
                " provider_status INTEGER, updated_at TEXT)")
            self._db.execute("CREATE INDEX IF NOT EXISTS messages_batch ON messages(batch)")
            self._db.execute("CREATE INDEX IF NOT EXISTS messages_at ON messages(at)")
            self._db.execute("CREATE INDEX IF NOT EXISTS messages_state ON messages(state)")

    @staticmethod
    def _row(r) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        d["test"] = bool(d.get("test"))
        return d

    def add(self, **rec) -> dict:
        rec.setdefault("id", new_id())
        rec.setdefault("at", now_iso())
        rec["updated_at"] = rec.get("updated_at") or rec["at"]
        rec["test"] = 1 if rec.get("test") else 0
        cols = [f for f in FIELDS if f in rec]
        with self._lock, self._db:
            self._db.execute(f"INSERT INTO messages ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                             [rec[c] for c in cols])
        return self.get(rec["id"])

    def update(self, mid: str, **changes) -> dict | None:
        changes = {k: v for k, v in changes.items() if k in FIELDS and k != "id"}
        changes["updated_at"] = now_iso()
        with self._lock, self._db:
            self._db.execute(f"UPDATE messages SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                             [*changes.values(), mid])
        return self.get(mid)

    def get(self, mid: str) -> dict | None:
        with self._lock:
            return self._row(self._db.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone())

    def by_key(self, key: str) -> dict | None:
        if not key:
            return None
        with self._lock:
            return self._row(self._db.execute("SELECT * FROM messages WHERE idempotency_key=?", (key,)).fetchone())

    def history(self, n: int = 50, phone: str = "", state: str = "", ref: str = "") -> list[dict]:
        q, args = "SELECT * FROM messages WHERE 1=1", []
        if phone:
            q, args = q + " AND phone=?", args + [phone]
        if state:
            q, args = q + " AND state=?", args + [state]
        if ref:
            q, args = q + " AND ref=?", args + [ref]
        q += " ORDER BY at DESC, rowid DESC LIMIT ?"
        args.append(max(1, min(500, int(n))))
        with self._lock:
            return [self._row(r) for r in self._db.execute(q, args).fetchall()]

    def awaiting_receipt(self, since_iso: str) -> list[dict]:
        """Messages 019 accepted (or may have: `unknown`) whose delivery report has not come yet and are young enough
        to ask about; a scheduled one from the moment it was to leave."""
        with self._lock:
            return [self._row(r) for r in self._db.execute(
                "SELECT * FROM messages WHERE test=0 AND COALESCE(send_at,at)>=? AND (state IN ('sent','pending','unknown')"
                " OR (state='scheduled' AND send_at<=?)) ORDER BY at", (since_iso, now_iso())).fetchall()]

    # ── one row per call that sends ─────────────────────────────────────────────────────────────────────
    def reserve(self, **rec) -> dict | None:
        """The row of a send about to happen, or None where its key is already taken — atomically, so two requests
        with one key can never both reach 019."""
        rec.update(id=rec.get("id") or new_id(), at=now_iso(), updated_at=now_iso(), state="sending",
                   test=1 if rec.get("test") else 0)
        cols = [f for f in SEND_FIELDS if f in rec]
        try:
            with self._lock, self._db:
                self._db.execute(f"INSERT INTO sends ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                 [rec[c] for c in cols])
        except sqlite3.IntegrityError:
            return None
        return self.get_send(rec["id"])

    def _send_row(self, q: str, arg: str) -> dict | None:
        with self._lock:
            return self._row(self._db.execute(q, (arg,)).fetchone())

    def get_send(self, sid: str) -> dict | None:
        return self._send_row("SELECT * FROM sends WHERE id=?", sid)

    def send_by_key(self, key: str) -> dict | None:
        return self._send_row("SELECT * FROM sends WHERE key=?", key)

    def update_send(self, sid: str, **changes) -> dict | None:
        changes = {k: v for k, v in changes.items() if k in SEND_FIELDS and k != "id"}
        changes["updated_at"] = now_iso()
        with self._lock, self._db:
            self._db.execute(f"UPDATE sends SET {', '.join(f'{k}=?' for k in changes)} WHERE id=?",
                             [*changes.values(), sid])
        return self.get_send(sid)

    def sends(self, n: int = 50, state: str = "", kind: str = "") -> list[dict]:
        q, args = "SELECT * FROM sends WHERE 1=1", []
        if state:
            q, args = q + " AND state=?", args + [state]
        if kind:
            q, args = q + " AND kind=?", args + [kind]
        with self._lock:
            return [self._row(r) for r in self._db.execute(
                q + " ORDER BY at DESC, rowid DESC LIMIT ?", [*args, max(1, min(200, int(n)))]).fetchall()]

    def add_batch(self, batch: str, recs: list[dict]) -> None:
        at = now_iso()
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO messages (id,at,phone,text,source,caller,ref,test,state,send_at,batch,updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,'sending',?,?,?)",
                [(r["id"], at, r["phone"], r["text"], r["source"], r["caller"], r["ref"], 1 if r["test"] else 0,
                  r["send_at"], batch, at) for r in recs])

    def update_batch(self, batch: str, only: str = "", **changes) -> None:
        changes = {k: v for k, v in changes.items() if k in FIELDS and k != "id"}
        changes["updated_at"] = now_iso()
        q = f"UPDATE messages SET {', '.join(f'{k}=?' for k in changes)} WHERE batch=?" + (" AND state=?" if only else "")
        with self._lock, self._db:
            self._db.execute(q, [*changes.values(), batch, *([only] if only else [])])

    def recover(self) -> int:
        """At start: a send the process died in the middle of was perhaps sent. It is `unknown`, never sent again by
        its key; the delivery reports say what happened."""
        with self._lock, self._db:
            self._db.execute("UPDATE messages SET state='unknown' WHERE state='sending' AND batch IS NOT NULL")
            return self._db.execute("UPDATE sends SET state='unknown' WHERE state='sending'").rowcount

    def counts(self) -> dict:
        with self._lock:
            return {r[0]: r[1] for r in self._db.execute("SELECT state, COUNT(*) FROM messages GROUP BY state")}


def dumps(rec) -> str:
    return json.dumps(rec, ensure_ascii=False)
