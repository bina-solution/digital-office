"""store — what this app keeps: the prepared documents and what became of each. No key, and no copy of morning's book.

The states of a prepared document, and the only moves between them:
  prepared ─► issuing ─► issued            morning answered with the document's number
                    ├──► refused           morning answered that it refused: nothing was created
                    └──► unverified        no answer came: the document MAY exist. Never sent again; `verify` looks for it
  prepared ─► expired / withdrawn          never sent
  unverified ─► issued | not_created       what `verify` found in morning
"""
from __future__ import annotations

import calendar
import json
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS prepared (
  id TEXT PRIMARY KEY, code TEXT NOT NULL, env TEXT NOT NULL, state TEXT NOT NULL, at TEXT NOT NULL, expires TEXT NOT NULL,
  body TEXT NOT NULL, view TEXT NOT NULL, caller TEXT, ref TEXT, approved_by TEXT, words TEXT, sent_at TEXT, ended_at TEXT,
  doc_id TEXT, number TEXT, answer TEXT, error TEXT);
CREATE INDEX IF NOT EXISTS prepared_at ON prepared(at);
"""


AGAIN_S = 7 * 86400      # so long after a document was sent, one like it is taken for the same one asked for twice


def _words(v) -> str:
    return " ".join(str(v or "").split())


def same_client(a: dict, b: dict) -> bool:
    """One customer, however it was named: by its card, by its tax id, or by its name."""
    return any(a.get(k) and _words(a[k]) == _words(b.get(k)) for k in ("id", "tax_id", "name"))


def alike(a: dict, b: dict) -> bool:
    """Two views of what is one document to whoever pays it: its kind, customer, sum and lines. The day, the remarks and
    who is mailed do not make a second one."""
    def lines(v): return ([(_words(r["description"]), r["quantity"], r["price"], r["vat"]) for r in v["rows"]], [(p["by"], p["amount"]) for p in v["payments"]], sorted(v["links"]))
    return _near(a, b) and lines(a) == lines(b)


def _near(a: dict, b: dict) -> bool:
    return a["type"] == b["type"] and a["total"] == b["total"] and same_client(a["client"], b["client"])


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, path: str = ":memory:"):
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:12]

    def add(self, **f) -> dict:
        f["body"], f["view"] = json.dumps(f["body"], ensure_ascii=False), json.dumps(f["view"], ensure_ascii=False)
        with self._lock:
            self._db.execute(f"INSERT INTO prepared ({','.join(f)}) VALUES ({','.join('?' * len(f))})", list(f.values()))
        return self.get(f["id"])

    def get(self, pid: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT * FROM prepared WHERE id = ?", (str(pid),)).fetchone()
        return self._row(r)

    def rows(self, n: int = 50, state: str = "", page: int = 1) -> list[dict]:
        n = max(1, min(int(n), 500))
        with self._lock:
            q = "SELECT * FROM prepared" + (" WHERE state = ?" if state else "") + " ORDER BY at DESC, rowid DESC LIMIT ? OFFSET ?"
            return [self._row(r) for r in self._db.execute(q, ([state] if state else []) + [n, n * (max(1, int(page)) - 1)])]

    def count(self, state: str = "", good_at: str = "") -> int:
        """How many; with `good_at`, only those not expired by then."""
        with self._lock:
            return self._db.execute("SELECT count(*) FROM prepared WHERE (? = '' OR state = ?) AND expires >= ?", (state, state, good_at)).fetchone()[0]

    def taken(self) -> set:
        """morning's documents that are already one of ours."""
        with self._lock:
            return {r[0] for r in self._db.execute("SELECT doc_id FROM prepared WHERE doc_id IS NOT NULL")}

    def begin(self, rec: dict, again: bool, **f):
        """prepared → issuing, or the record that stands in its way — decided and moved under one lock, so of two documents
        alike only one is ever on its way. In the way: one of the same kind, customer and sum whose fate is not known, and a
        credit note that already cancels the same invoice — always; one like it issued in the last week, unless a second
        one is meant (`again`). None: it was not `prepared`."""
        v, since = rec["view"], iso(calendar.timegm(time.strptime(f["sent_at"], "%Y-%m-%dT%H:%M:%SZ")) - AGAIN_S)
        with self._lock:
            for r in self._db.execute("SELECT * FROM prepared WHERE env = ? AND id != ? AND state IN ('issuing', 'unverified', 'issued')", (rec["env"], rec["id"])):
                o = self._row(r)
                if v["cancels"] and o["view"]["cancels"] == v["cancels"]:
                    return ("cancelled" if o["state"] == "issued" else "like"), o
                if o["state"] == "issued":
                    if not again and o["sent_at"] >= since and alike(o["view"], v):
                        return "like", o
                elif _near(o["view"], v):
                    return "like", o
            moved = self.move(rec["id"], "prepared", "issuing", **f)
            return ("moved", moved) if moved else ("lost", None)

    def move(self, pid: str, was: str, now: str, **f) -> dict | None:
        """The one way a state changes: from the state it is known to be in, or not at all (None). Two calls that ask to
        issue the same document at once are told apart here."""
        cols = {"state": now, **{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v) for k, v in f.items()}}
        with self._lock:
            n = self._db.execute(f"UPDATE prepared SET {', '.join(k + ' = ?' for k in cols)} WHERE id = ? AND state = ?",
                                 [*cols.values(), str(pid), was]).rowcount
        return self.get(pid) if n else None

    def recover(self, now: str) -> int:
        """At start: a document that was being sent when this service stopped. Whether morning took it is not known."""
        with self._lock:
            return self._db.execute("UPDATE prepared SET state = 'unverified', ended_at = ?, error = ? WHERE state = 'issuing'",
                                    (now, "the service stopped while morning was asked")).rowcount

    @staticmethod
    def _row(r) -> dict | None:
        if r is None:
            return None
        d = dict(r)
        for k in ("body", "view", "answer"):
            d[k] = json.loads(d[k]) if d.get(k) else None
        return d
