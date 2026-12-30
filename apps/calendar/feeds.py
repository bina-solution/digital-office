"""feeds.py — the calendars the office's apps answer, read from them: beside this one and on the business's other
computers (DGO-4175). An app that has a calendar answers it at one address, the same everywhere —
`GET /.well-known/calendar.json`:

    {"schema": "calendar.v1", "he": "פגישות", "en": "Meetings", "colour": "sky",
     "events": [{"key", "title", "start", "end", "path": "flow/dgo101/", "notes"}]}

An app beside this one is asked when its manifest says it has one: a capability whose interface is `calendar-feed.v1`,
at the capability's endpoint (`agent-context.json`). It may also send its own (`PUT /api/feed/<calendar>`, with the token).
On another computer this asks every app the link gives (`/registry/remote.<office>.<app>.json`, each with its door), of the business's
own DGOs alone (herd.offices.json, as the console tells its tiles apart): a client's DGO is linked too, and what happens
there is not this one's calendar. The link's door asks as the person that DGO maps this one's people to, and only an
admin reads this calendar. No app is named here: one that answers something else has no calendar, and is asked again
hours later, or when its DGO moved to another commit. An app that is stopped is not started by the question
(apps/dgo-extend/link-proxy.py). `path` is a page of the app: the
entry opens it, by the DGO's one link.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

import store as kept

WELL_KNOWN = "/.well-known/calendar.json"
FEED = "calendar-feed.v1"                                # the interface by which an app beside this one says it has a calendar
EVERY, NO_CALENDAR = 600, 6 * 3600                       # how often one is read; when an app without one is asked again
GONE = 3600                                              # how long a calendar is missing before it goes here: a registry is rewritten in place
KEEPS = ("key", "title", "start", "end", "all_day", "tz", "repeat", "place", "notes")


class _Stay(urllib.request.HTTPRedirectHandler):
    """A redirect is a sign-in page, never a calendar."""

    def redirect_request(self, *_a, **_k):
        return None


OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


class Away(OSError):
    """Nothing answers there: the app, or its computer."""


class Closed(OSError):
    """The app does not know who asks: nothing said about a calendar."""


def _json(path: Path) -> dict:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


class Feeds:
    def __init__(self, store: kept.Store, registry, own: str = "", ask=None):
        self.store, self.registry, self.own = store, Path(registry), own.strip().lower()
        self.ask = ask or self._ask
        self.next: dict = {}                              # a tile → when it is asked again
        self.seen: dict = {}                              # a calendar → what it last was
        self.said: dict = {}                              # a tile → its last trouble, said once
        self.gone: dict = {}                              # a calendar → since when it is not given
        self.none: dict = {}                              # a tile that has none → its DGO's commit then

    def herd(self) -> set:
        """The ids of this business's own DGOs — none when this one is not among them (a client's DGO)."""
        ids = set()
        for oid, o in (_json(self.registry / "herd.offices.json").get("offices") or {}).items():
            ids |= {str(oid).lower(), *(str(a).lower() for a in ((o or {}).get("aliases") or []))}
        return ids if self.own in ids else set()

    def rows(self) -> list[dict]:
        """Who is asked, each {id, office, commit, base}: the apps beside this one that say they have a calendar, then
        the linked tiles of the business's own DGOs."""
        herd, out = self.herd(), []
        for app in _json(self.registry / "agent-context.json").get("apps") or []:
            for c in () if app.get("linked") else app.get("capabilities") or []:        # one that runs elsewhere has its tile below
                if c.get("interface") == FEED and app.get("id") and str(c.get("endpoint") or "").startswith("http://"):
                    out.append({"id": str(app["id"]), "office": "", "commit": "", "base": str(c["endpoint"]).rstrip("/")})
                    break
        for f in sorted(self.registry.glob("remote.*.json")) if herd else ():
            r = _json(f)
            office, base = str((r.get("remote") or {}).get("office") or "").lower(), str((r.get("door") or {}).get("base") or "")
            if r.get("id") and office in herd and office != self.own and base.startswith("http://"):
                out.append({"id": str(r["id"]), "office": office, "commit": str(r["remote"].get("commit") or ""),
                            "base": base.rstrip("/")})
        return out

    def tile(self, app: str) -> str:
        """The app's tile here — beside this one, or on the business's own other computers — or "" when there is none."""
        if any(a.get("id") == app and not a.get("linked") for a in _json(self.registry / "agent-context.json").get("apps") or []):
            return app
        herd = self.herd()
        return next((str(r["id"]) for r in map(_json, sorted(self.registry.glob(f"remote.*.{app}.json")))
                     if r.get("id") and str((r.get("remote") or {}).get("office") or "").lower() in herd), "")

    @staticmethod
    def _ask(base: str) -> dict | None:
        """The app's calendar; None when it has none. Raises OSError when it does not say: Away when nothing answers
        there (the round leaves that computer's other apps for the next one), Closed when it does not know who asks."""
        try:
            with OPEN.open(urllib.request.Request(base + WELL_KNOWN, headers={"Accept": "application/json"}), timeout=40) as r:
                raw = r.read(4_000_001)
        except urllib.error.HTTPError as e:
            if e.code >= 500:
                raise (Away if e.code in (502, 503, 504) else OSError)(f"HTTP {e.code}") from e
            if e.headers.get("X-Dgo-Door"):               # the link's door, not the app: its table is being read
                raise OSError(f"the door says {e.headers['X-Dgo-Door']}") from e
            if e.code in (401, 403):
                raise Closed(f"HTTP {e.code}") from e
            return None
        except (OSError, http.client.HTTPException) as e:
            raise Away(str(e) or type(e).__name__) from e
        try:
            got = json.loads(raw) if len(raw) <= 4_000_000 else None
        except ValueError:
            return None
        return got if isinstance(got, dict) and got.get("schema") == "calendar.v1" else None

    def read(self, row: dict) -> int | None:
        """One app's calendar, into the store → how many entries it has now; None: it has no calendar."""
        doc = self.ask(row["base"])
        if doc is None:
            return None
        cid, events, keys, bad = self.calendar(row["id"]), [], set(), []
        for given in doc.get("events") if isinstance(doc.get("events"), list) else ():
            try:                                          # one that cannot be kept is left out: the rest are true
                path, key = str(given.get("path") or "").lstrip("/"), given.get("key")
                e = {**{k: given[k] for k in KEEPS if given.get(k) is not None}, "link": f"/go/{row['id']}/{path}" if path else ""}
                if not isinstance(key, str) or not key or key in keys:
                    raise ValueError("an entry has a key of its own")
                self.store._checked({**e, "calendar": cid})
            except (ValueError, TypeError, AttributeError) as x:
                bad.append(f"{str(given)[:80]}: {x}")
                continue
            keys.add(key)
            events.append(e)
        if bad and not events:
            raise ValueError(bad[0])
        whole = {"he": doc.get("he"), "en": doc.get("en"), "colour": doc.get("colour"), "events": events}
        mark = hashlib.sha256(json.dumps(whole, sort_keys=True).encode()).hexdigest()
        if self.seen.get(cid) != mark or cid not in self.kept():
            self.store.feed(cid, whole)
            self.seen[cid] = mark
            if bad:
                self.say(row["id"], f"{len(bad)} left out: {bad[0]}")
        return len(events)

    def kept(self) -> set:
        """The calendars this has made here."""
        return {c["id"] for c in self.store.calendars() if c["source"] == "app" and c["id"].startswith("from-")}

    @staticmethod
    def say(tile: str, what: str) -> None:
        print(f"[calendar] {kept.iso(dt.datetime.now(kept.UTC))} the calendar of {tile}: {what}", flush=True)

    @staticmethod
    def calendar(tile: str) -> str:
        """`meet.vps1` → `from-meet-vps1`: its calendar's id here, one no app beside this one takes."""
        return ("from-" + re.sub(r"[^a-z0-9]+", "-", tile.lower()).strip("-"))[:40]

    def look(self, at: float | None = None) -> None:
        """One round: every tile whose time has come; and a calendar that is no longer given goes."""
        at = time.time() if at is None else at
        rows, off, here = self.rows(), set(), self.kept()
        for row in rows:
            tile, mine = row["id"], self.calendar(row["id"]) in here
            again = self.none.get(tile, row["commit"]) != row["commit"]
            if (self.next.get(tile, 0) > at and not again) or row["office"] in off:
                continue
            self.next[tile], trouble = at + EVERY, ""
            try:
                none = self.read(row) is None
            except Closed as e:
                none, trouble = not mine, str(e) if mine else ""
            except (OSError, ValueError) as e:            # not answering, or a calendar that cannot be kept: what was, stays
                none, trouble = False, str(e) or type(e).__name__
                if isinstance(e, Away) and row["office"]:
                    off.add(row["office"])                # one computer that is off, never this one
            self.none.pop(tile, None)
            if none:
                self.none[tile] = row["commit"]
                self.next[tile] = at + (EVERY if mine or not row["office"] else NO_CALENDAR)
            if trouble != self.said.get(tile, ""):
                self.say(tile, trouble or "it answers")
            self.said[tile] = trouble
        given = {self.calendar(r["id"]) for r in rows if r["id"] not in self.none}
        for cid in self.kept():
            if cid in given:
                self.gone.pop(cid, None)
            elif at - self.gone.setdefault(cid, at) >= GONE:
                self.store.drop_calendar(cid)
                self.seen.pop(cid, None)

    def run(self, stop) -> None:
        if not self.own:
            print("[calendar] DGO_OFFICE_ID is not set: the business's other computers are not read", flush=True)
        while not stop.wait(15):
            try:
                self.look()
            except Exception as e:                        # noqa: BLE001 — the round after this one still comes
                print(f"[calendar] the linked calendars: {e!r}", flush=True)


def ours(store: kept.Store) -> Feeds:
    return Feeds(store, os.environ.get("CALENDAR_REGISTRY", "/registry"), os.environ.get("DGO_OFFICE_ID", ""))
