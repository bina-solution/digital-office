"""sessions — how long one visitor stayed, and how many came back.

The hourly counts in `visits.py` answer «how many»: hits, bots, addresses seen in that hour. They
cannot answer «how long», because a stay is the distance between a visitor's FIRST and LAST request
before they went quiet — a fact that lives between two rows, not inside one. This module owns that
arithmetic and nothing else: no clock, no database, no HTTP. Callers hand it a timestamp and a key,
it hands back the sessions that just ended.

Vocabulary, and the one rule that makes the number honest:

  * a **session** is a run of requests by one address with no gap longer than `SESSION_GAP`
    (30 minutes, the session timeout every analytics tool uses since the 1990s — a different number
    would make this figure incomparable with anything the owner has seen before);
  * **time on site** is `last - first` of a session that has at least TWO requests. A session with
    one request is a **bounce**: it has no stay, and folding its zero into the average answers
    «nobody stays» on a site where the truth is «the numbers do not know» — it is reported on its
    own (`bounce`), which is what a site owner actually acts on;
  * the key is a HASH of the client address, never the address: the office needs «the same person
    came twice», not «who». `key_for` is the one place that turns an address into a key, so both
    counting paths (the office serving a page, and a site's own nginx log) agree byte for byte.

What is deliberately NOT tracked: a session that never closes (a visitor who came once and left)
stays open until a later request of the same address arrives, or until `sweep` is called by the
scheduler. Its stay is then recorded in the hour it STARTED, so `visits_total` reads it in the
window it belongs to. An office restart loses the open ones — a session of a few minutes — and
double counts nothing: a closed session is never recorded twice, and the visitor key is written
`INSERT OR IGNORE` against a primary key of (site, day, key).
"""
from __future__ import annotations

import hashlib

#: Idle time that ends a session. 30 minutes: the industry default, so the number can be compared
#: with anything the owner has seen in GA or in a hosting panel.
SESSION_GAP = 30 * 60

#: Open sessions held in memory at once, per process. Past it the oldest-idle are closed first —
#: bounded memory on a site that is being mined by fresh addresses, and a fleet of crawlers is
#: already counted separately as bots, never here.
MAX_OPEN = 100_000


def key_for(site_id: str, address: str) -> str:
    """The visitor key: a hash of (site, address), short and stable. Stable is what makes «came
    back on Tuesday» visible across days; short keeps the visitor table small. Nothing else is kept,
    so the digest is not reversible to an address, which is the point."""
    return hashlib.sha256(f"{site_id}\0{address or ''}".encode()).hexdigest()[:16]


class Tracker:
    """The open sessions, keyed by (site, visitor). Pure: it is fed timestamps, it never reads one."""

    def __init__(self, gap: int = SESSION_GAP, max_open: int = MAX_OPEN):
        self.gap = int(gap)
        self.max_open = int(max_open)
        self.open: dict[tuple[str, str], dict] = {}

    def span(self, site_id: str, key: str, first: int, last: int | None = None,
             hits: int = 1) -> dict | None:
        """One visitor's activity in [first, last] → the session it just ENDED, or None.

        A single request is `span(sid, key, ts)`. A log's hourly fold passes both ends of what it
        saw, so a stay that crossed that fold is not cut in two.
        """
        if not key or not site_id:
            return None
        first = int(first or 0)
        if not first:
            return None
        last = max(int(last or first), first)
        cur = self.open.get((site_id, key))
        if cur is not None and 0 <= first - cur["last"] <= self.gap:
            cur["last"] = max(cur["last"], last)
            cur["hits"] += max(1, int(hits or 1))
            return None
        closed = self._close(site_id, key) if cur is not None else None
        if len(self.open) >= self.max_open:
            self.sweep(first)
            while len(self.open) >= self.max_open:             # everything is fresh: close the eldest
                oldest = min(self.open, key=lambda k: self.open[k]["last"])
                self._close(*oldest)
        self.open[(site_id, key)] = {"started": first, "last": last, "hits": max(1, int(hits or 1))}
        return closed

    def touch(self, site_id: str, key: str, ts: int) -> dict | None:
        """One request. The sugar every counting path that sees a single request needs."""
        return self.span(site_id, key, ts)

    def _close(self, site_id: str, key: str) -> dict | None:
        cur = self.open.pop((site_id, key), None)
        if cur is None:
            return None
        return {"site_id": site_id, "started": cur["started"], "last": cur["last"],
                "secs": max(0, cur["last"] - cur["started"]), "hits": cur["hits"]}

    def sweep(self, now: int) -> list[dict]:
        """Every session quiet for longer than the gap → closed. Run by the scheduler, so a
        one-request visitor's bounce is counted without waiting for another visitor to arrive."""
        now = int(now or 0)
        if not now:
            return []
        closed = []
        for site_id, key in [k for k, v in self.open.items() if now - v["last"] > self.gap]:
            s = self._close(site_id, key)
            if s is not None:
                closed.append(s)
        return closed

    def __len__(self) -> int:                                  # observability, and the tests
        return len(self.open)

