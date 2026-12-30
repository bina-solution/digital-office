"""store.py — the calendar's one file: its calendars, its entries, and what each wake came to (SQLite, calendar.db).

An entry (calendar.v1):
    {id, calendar, title, start, end, all_day, tz, repeat, skips, place, link, notes, wake, key, by, created, updated}
    start / end   wall-clock, `2026-12-25T15:30`; an all-day entry's are days, the end its last day
    repeat        recur.py's one line, "" once · skips: the occurrences taken out of it
    wake          null, or {who, brief, before}: at the start less `before` minutes the office acts (wake.py)
    key           an app's own name for it in a calendar the app feeds; a person's entry has none
A wake is one row per (entry, occurrence, moment): the row is written BEFORE anything is started, so one moment never
starts two sessions, whatever restarts in the middle. An entry moved to another hour has another moment, and a wake for it.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import secrets
import sqlite3
import threading

import recur

UTC = dt.timezone.utc
COLOURS = ("accent", "olive", "sky", "lime", "violet")
WHO = ("azaria", "claude", "run", "remind")
#: a calendar whose entries come whole from elsewhere: an app's, or an account's (accounts.py)
FED = ("app", "account")
TZ = "Asia/Jerusalem"
#: how long an entry may be: a trip, a semester — not a typing mistake of a century
LONGEST = dt.timedelta(days=366)

SCHEMA = """
CREATE TABLE IF NOT EXISTS calendars(id TEXT PRIMARY KEY, he TEXT NOT NULL, en TEXT NOT NULL, colour TEXT NOT NULL,
  source TEXT NOT NULL, ord INTEGER NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, calendar TEXT NOT NULL REFERENCES calendars(id), key TEXT,
  title TEXT NOT NULL, start TEXT NOT NULL, "end" TEXT NOT NULL, all_day INTEGER NOT NULL, tz TEXT NOT NULL,
  repeat TEXT NOT NULL, skips TEXT NOT NULL, place TEXT NOT NULL, link TEXT NOT NULL, notes TEXT NOT NULL, wake TEXT,
  wake_from TEXT, by TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(calendar, key));
CREATE TABLE IF NOT EXISTS wakes(id INTEGER PRIMARY KEY, event TEXT NOT NULL, occ TEXT NOT NULL, title TEXT NOT NULL,
  who TEXT NOT NULL, due TEXT NOT NULL, state TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0, next TEXT,
  session TEXT NOT NULL DEFAULT '', said TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, ended TEXT, UNIQUE(event, occ, due));
CREATE INDEX IF NOT EXISTS wakes_state ON wakes(state);
"""
#: a calendar of its own for the office, and one for what Azaria does; the Shabbat's is drawn, never stored
FIRST = (("office", "הלשכה", "The DGO", "accent"), ("azaria", "עזריה", "Azaria", "violet"))
SHABBAT = {"id": "shabbat", "he": "שבת", "en": "Shabbat", "colour": "lime", "source": "clock"}


class Refused(ValueError):
    """What the caller asked cannot be kept, in words."""


def now() -> str:
    return dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def moment(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _text(b: dict, name: str, most: int, need: bool = False) -> str:
    v = b.get(name)
    if v is not None and not isinstance(v, str):
        raise Refused(f"{name} is text")
    v = (v or "").strip()
    if need and not v:
        raise Refused(f"{name} is missing")
    if len(v) > most:
        raise Refused(f"{name} is longer than {most} characters")
    return v


def wake(w) -> dict | None:
    """What the office does at the entry's time → checked. `azaria` / `claude`: a session opens with the brief · `run`:
    the office's own run (the Shabbat protocol) is asked for · `remind`: a notice. `model`: the one its session opens on;
    none: the office's."""
    if w in (None, "", False, {}):
        return None
    if not isinstance(w, dict) or w.get("who") not in WHO:
        raise Refused(f"wake is {{who: {' | '.join(WHO)}, brief, before}}")
    before = w.get("before") or 0
    if isinstance(before, bool) or not isinstance(before, int) or not 0 <= before <= 7 * 24 * 60:
        raise Refused("before is minutes, 0 to a week")
    model = _text(w, "model", 200) if w["who"] in ("azaria", "claude") else ""
    if model and not re.fullmatch(r"[\w.-]+/[\w.:/-]+(@[a-z]+)?", model):
        raise Refused("model is provider/model[@effort], or nothing: the office's own")
    odd = set(w) - {"who", "brief", "before", "model"}
    if odd:
        raise Refused(f"wake keeps no «{sorted(odd)[0]}»")
    return {"who": w["who"], "brief": _text(w, "brief", 8000), "before": before, "model": model}


class Store:
    def __init__(self, path, tz: str = TZ):
        self.lock, self.tz = threading.RLock(), tz
        self.trouble: dict = {}                        # entry → why it cannot be placed
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        for i, (cid, he, en, colour) in enumerate(FIRST):
            self.db.execute("INSERT OR IGNORE INTO calendars VALUES(?,?,?,?,?,?,?)", (cid, he, en, colour, "office", i, now()))

    # ── calendars
    def calendars(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT id, he, en, colour, source FROM calendars ORDER BY ord, created").fetchall()
        return [dict(r) for r in rows] + [dict(SHABBAT)]

    def calendar(self, cid: str) -> dict:
        got = next((c for c in self.calendars() if c["id"] == cid), None)
        if got is None:
            raise Refused(f"no calendar «{cid}»")
        return got

    def put_calendar(self, cid: str, b: dict, source: str = "office") -> dict:
        """A calendar made or renamed. An app's (`source` app) is its own: only its feed writes entries in it."""
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,39}", str(cid)):
            raise Refused("a calendar's id is lower-case letters, digits and «-»")
        if cid == "shabbat":
            raise Refused("the Shabbat's calendar is drawn from the clock: nothing is kept in it")
        with self.lock:
            old = self.db.execute("SELECT * FROM calendars WHERE id=?", (cid,)).fetchone()
            if old and old["source"] == "account":
                source = "account"                      # its name and its colour are the person's, whoever fills it
            if old and old["source"] != source:
                raise Refused(f"«{cid}» is {'an app' if old['source'] == 'app' else 'the office'}’s own calendar")
            he = _text(b, "he", 60) or (old["he"] if old else "") or _text(b, "en", 60)
            en = _text(b, "en", 60) or (old["en"] if old else "") or he
            colour = b.get("colour") or (old["colour"] if old else "olive")
            if not he:
                raise Refused("a calendar has a name: he, en")
            if colour not in COLOURS:
                raise Refused(f"colour is one of {', '.join(COLOURS)}")
            n = self.db.execute("SELECT COALESCE(MAX(ord),0)+1 FROM calendars").fetchone()[0]
            self.db.execute("INSERT INTO calendars VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET he=excluded.he, "
                            "en=excluded.en, colour=excluded.colour", (cid, he, en, colour, source, n, now()))
        return self.calendar(cid)

    def drop_calendar(self, cid: str) -> int:
        """A calendar and its entries, gone → how many entries went. The office's two first stay."""
        if cid in [f[0] for f in FIRST] or self.calendar(cid)["source"] == "clock":
            raise Refused(f"«{cid}» stays: the office's own")
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                n = self.db.execute("DELETE FROM events WHERE calendar=?", (cid,)).rowcount
                self.db.execute("DELETE FROM calendars WHERE id=?", (cid,))
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        return n

    # ── entries
    @staticmethod
    def _event(r) -> dict:
        e = {k: r[k] for k in r.keys() if k != "wake_from"}
        e.update(all_day=bool(r["all_day"]), skips=json.loads(r["skips"]), wake=json.loads(r["wake"]) if r["wake"] else None)
        return e

    def event(self, eid: str) -> dict:
        with self.lock:
            r = self.db.execute("SELECT * FROM events WHERE id=?", (eid,)).fetchone()
        if r is None:
            raise Refused(f"no entry «{eid}»")
        return self._event(r)

    def _checked(self, b: dict, old: dict | None = None) -> dict:
        """What was asked, over what was there → a whole entry, or Refused in words."""
        odd = set(b) - {"calendar", "title", "start", "end", "all_day", "tz", "repeat", "skips", "place", "link", "notes",
                        "wake", "key"}
        if odd:
            raise Refused(f"an entry keeps no «{sorted(odd)[0]}»")
        e = {**(old or {"calendar": "office", "tz": self.tz, "all_day": False, "repeat": "", "skips": [], "end": None}), **b}
        e["title"], e["notes"] = _text(e, "title", 200, need=True), _text(e, "notes", 8000)
        e["place"], e["link"] = _text(e, "place", 300), _text(e, "link", 1000)
        if e["link"] and not re.match(r"(https?://|/|#/)", e["link"]):
            raise Refused("link is an address: https://… or a page of the DGO (#/…)")
        if not isinstance(e["all_day"], bool):
            raise Refused("all_day is true or false")
        try:
            recur.zone(e["tz"])
            r = recur.rule(e["repeat"])
            start = recur.wall(e["start"], e["all_day"])
            if b.get("end"):
                end = recur.wall(b["end"], e["all_day"])
            elif old and "start" in b and old["all_day"] == e["all_day"]:     # moved: it keeps its length
                end = start + (recur.wall(old["end"], old["all_day"]) - recur.wall(old["start"], old["all_day"]))
            elif old and "start" not in b and "all_day" not in b:
                end = recur.wall(old["end"], e["all_day"])
            else:
                end = start + (dt.timedelta() if e["all_day"] else dt.timedelta(hours=1))
        except recur.Bad as x:
            raise Refused(str(x)) from x
        if end < start:
            raise Refused("it ends before it starts")
        if end - start > LONGEST:
            raise Refused("an entry is a year long at most")
        if r and r["until"] and r["until"] < start.date():
            raise Refused("the repeat ends before the first one")
        e["repeat"] = recur.line(e["repeat"])
        e["start"], e["end"] = recur.key(start, e["all_day"]), recur.key(end, e["all_day"])
        if not isinstance(e["skips"], list) or any(not isinstance(s, str) for s in e["skips"]) or len(e["skips"]) > 1000:
            raise Refused("skips is a list of occurrences")
        if old and e["skips"] and "skips" not in b and e["repeat"] != "FREQ=SHABBAT":
            # the series moved: the days taken out of it move with it, or a cancelled day would come back
            was = recur.wall(old["start"], old["all_day"])
            if (start, e["all_day"]) != (was, old["all_day"]):
                e["skips"] = [recur.key(recur.wall(s, old["all_day"]) + (start - was), e["all_day"]) for s in e["skips"]]
        e["wake"] = wake(e.get("wake"))
        return e

    def add(self, b: dict, by: str, _feed: bool = False) -> dict:
        e = self._checked(b)
        cal = self.calendar(e["calendar"])
        if cal["source"] == "clock" or (cal["source"] in FED) != _feed:
            raise Refused(f"«{cal['id']}» is not kept by hand" if cal["source"] != "office" else "only an app's calendar is fed")
        eid = "ev_" + secrets.token_hex(6)
        with self.lock:
            self.db.execute('INSERT INTO events(id, calendar, key, title, start, "end", all_day, tz, repeat, skips, place, '
                            "link, notes, wake, wake_from, by, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (eid, e["calendar"], e.get("key"), e["title"], e["start"], e["end"], int(e["all_day"]), e["tz"],
                             e["repeat"], json.dumps(e["skips"]), e["place"], e["link"], e["notes"],
                             json.dumps(e["wake"], ensure_ascii=False) if e["wake"] else None, now() if e["wake"] else None,
                             by, now(), now()))
        return self.event(eid)

    def change(self, eid: str, b: dict, _feed: bool = False) -> dict:
        with self.lock:                                # read, checked and written as one: two changes at once are both kept
            old = self.event(eid)
            if (self.calendar(old["calendar"])["source"] in FED) != _feed:
                raise Refused(f"«{old['title']}» belongs to the app that feeds «{old['calendar']}»: it changes there")
            if "key" in b and not _feed:
                raise Refused("an entry kept by hand has no key")
            e = self._checked(b, old)
            if e["calendar"] != old["calendar"] and self.calendar(e["calendar"])["source"] != "office":
                raise Refused(f"«{e['calendar']}» is not kept by hand")
            # a wake set anew — or an entry moved — wakes from now on: a time that already passed is never made up for
            anew = any(e[k] != old[k] for k in ("wake", "start", "tz", "repeat", "all_day"))
            self.db.execute('UPDATE events SET calendar=?, title=?, start=?, "end"=?, all_day=?, tz=?, repeat=?, skips=?, '
                            "place=?, link=?, notes=?, wake=?, wake_from=CASE WHEN ? THEN ? ELSE wake_from END, updated=? "
                            "WHERE id=?",
                            (e["calendar"], e["title"], e["start"], e["end"], int(e["all_day"]), e["tz"], e["repeat"],
                             json.dumps(e["skips"]), e["place"], e["link"], e["notes"],
                             json.dumps(e["wake"], ensure_ascii=False) if e["wake"] else None,
                             int(anew), now() if e["wake"] else None, now(), eid))
            return self.event(eid)

    def drop(self, eid: str, occ: str = "", _feed: bool = False) -> dict:
        """The entry, gone — or, with `occ`, one occurrence taken out of it (its other days stay). A day alone names
        the occurrence that starts on it."""
        with self.lock:
            e = self.event(eid)
            if (self.calendar(e["calendar"])["source"] in FED) != _feed:
                raise Refused(f"«{e['title']}» belongs to the app that feeds «{e['calendar']}»: it goes there")
            if not occ:
                self.db.execute("DELETE FROM events WHERE id=?", (eid,))
                return e
            if not e["repeat"]:
                raise Refused(f"«{e['title']}» happens once: delete it whole")
            if occ in e["skips"]:
                return e
            try:
                day = dt.datetime.combine(dt.date.fromisoformat(occ[:10]), dt.time(), tzinfo=recur.zone(e["tz"]))
                there = [o["occ"] for o in recur.occurrences(e, day, day + dt.timedelta(days=1)) if o["occ"].startswith(occ)]
            except (ValueError, OverflowError):
                there = []
            if len(there) != 1:
                raise Refused(f"«{e['title']}» does not happen on «{occ}»")
            self.db.execute("UPDATE events SET skips=?, updated=? WHERE id=?", (json.dumps([*e["skips"], there[0]]), now(), eid))
            return self.event(eid)

    def feed(self, cid: str, b: dict, source: str = "app") -> dict:
        """An app's own calendar, whole: what it sends is what there is. Matched by `key`, so an entry it sent before
        keeps its id and its wakes; one it no longer sends goes."""
        rows = b.get("events")
        if not isinstance(rows, list) or len(rows) > 5000:
            raise Refused("events is a list, 5000 at most")
        keys = [r.get("key") if isinstance(r, dict) else None for r in rows]
        if any(not isinstance(k, str) or not k for k in keys) or len(set(keys)) != len(keys):
            raise Refused("each entry of a feed has a key of its own")
        whole = [self._checked({**r, "calendar": cid}) for r in rows]           # all of it, before any of it is written
        if any(e["wake"] and e["wake"]["who"] != "remind" for e in whole):
            raise Refused("an app's entry may remind; only a person's entry wakes an agent")
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                if source == "app" and cid in {c["id"] for c in self.calendars() if c["source"] == "account"}:
                    raise Refused(f"«{cid}» is an account's own calendar")
                self.put_calendar(cid, b, source=source)
                had = {r["key"]: r["id"] for r in self.db.execute("SELECT id, key FROM events WHERE calendar=?", (cid,))}
                for e in whole:
                    if e["key"] in had:
                        self.change(had.pop(e["key"]), e, _feed=True)
                    else:
                        self.add(e, by=f"{source}:{cid}", _feed=True)
                for eid in had.values():
                    self.db.execute("DELETE FROM events WHERE id=?", (eid,))
                self.db.execute("COMMIT")
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
        return {"calendar": cid, "events": len(rows), "gone": len(had)}

    def span(self, lo: dt.datetime, hi: dt.datetime, calendar: str = "") -> list[dict]:
        """What happens in [lo, hi), soonest first: an entry once per occurrence, and the Shabbats."""
        around = [(t.astimezone(UTC).date() + dt.timedelta(days=n)).isoformat() for t, n in ((lo, -2), (hi, 2))]
        with self.lock:                                # one that happens once and is far from the question is not read
            rows = [self._event(r) for r in self.db.execute(
                """SELECT * FROM events WHERE (repeat<>'' OR ("end">=? AND start<=?))""" + (" AND calendar=?" if calendar else ""),
                (*around, calendar) if calendar else around)]
        if calendar in ("", "shabbat"):
            friday = lo.astimezone(recur.zone(self.tz)).date()
            rows.append({"id": "shabbat", "calendar": "shabbat", "title": "", "start": f"{friday - dt.timedelta(days=7)}T00:00",
                         "end": f"{friday - dt.timedelta(days=7)}T00:00", "all_day": False, "tz": self.tz,
                         "repeat": "FREQ=SHABBAT", "skips": [], "wake": None, "place": "", "link": "", "notes": ""})
        out, here = [], recur.zone(self.tz)
        for e in rows:
            try:
                for o in recur.occurrences(e, lo, hi):
                    if not e["all_day"]:               # shown on the office's clock, whatever zone it was written in
                        o = {**o, "start": o["start"].astimezone(here), "end": o["end"].astimezone(here)}
                    out.append({"id": e["id"], "occ": o["occ"], "calendar": e["calendar"], "title": e["title"],
                                "start": o["start"].isoformat(timespec="minutes"), "end": o["end"].isoformat(timespec="minutes"),
                                "all_day": e["all_day"], "repeat": e["repeat"], "place": e["place"], "link": e["link"],
                                "wake": e["wake"] and {"who": e["wake"]["who"], "before": e["wake"]["before"]}})
            except (ValueError, OverflowError) as x:       # one entry that cannot be placed (or no Shabbat clock on this
                self.trouble[e["id"]] = str(x)[:200]       # machine) never hides the others: said in `state`
        done = {(w["event"], w["occ"]): w["state"] for w in reversed(self._wakes("due>=? AND due<?", (
            iso(lo - dt.timedelta(days=8)), iso(hi))))}             # the last moment of an occurrence that was moved
        for o in out:
            if o["wake"]:
                o["wake"]["state"] = done.get((o["id"], o["occ"]), "")
        return sorted(out, key=lambda o: (moment(iso(dt.datetime.fromisoformat(o["start"]))), not o["all_day"], o["title"]))

    # ── wakes
    def _wakes(self, where: str, args=()) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.execute(f"SELECT * FROM wakes WHERE {where} ORDER BY due DESC, id DESC", args)]

    def wakes(self, eid: str = "", states=(), most: int = 50) -> list[dict]:
        where, args = ["1=1"], []
        if eid:
            where.append("event=?")
            args.append(eid)
        if states:
            where.append(f"state IN ({','.join('?' * len(states))})")
            args += states
        return self._wakes(" AND ".join(where), args)[:most]

    def due(self, at: dt.datetime, back: dt.timedelta) -> list[tuple[dict, str, dt.datetime]]:
        """Every wake whose moment came in the last `back` and that has no row yet → (entry, occurrence, its moment)."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM events WHERE wake IS NOT NULL").fetchall()
        out = []
        for r in rows:
            e = self._event(r)
            before = dt.timedelta(minutes=e["wake"]["before"])
            since = max(moment(r["wake_from"] or r["created"]) - dt.timedelta(seconds=60), at - back)
            try:
                for o in recur.occurrences(e, since + before, at + before + dt.timedelta(seconds=1)):
                    due = o["start"].astimezone(UTC) - before
                    if since <= due <= at:
                        out.append((e, o["occ"], due))
            except (ValueError, OverflowError) as x:       # one entry never stops the others' wakes
                self.trouble[e["id"]] = str(x)[:200]
        with self.lock:
            return [x for x in out if not self.db.execute("SELECT 1 FROM wakes WHERE event=? AND occ=? AND due=?",
                                                          (x[0]["id"], x[1], iso(x[2]))).fetchone()]

    @staticmethod
    def next_wake(e: dict, at: dt.datetime) -> str:
        """The moment the entry wakes next, or "" — what a person is told when they set one."""
        if not e["wake"]:
            return ""
        before = dt.timedelta(minutes=e["wake"]["before"])
        for o in recur.occurrences(e, at + before, at + before + dt.timedelta(days=370)):
            if o["start"].astimezone(UTC) - before > at:
                return iso(o["start"].astimezone(UTC) - before)
        return ""

    def stands(self, w: dict) -> dict | None:
        """The entry of a wake that waits, when that moment is still one of its times → the entry, else None."""
        try:
            e = self.event(w["event"])
            if not e["wake"] or e["wake"]["who"] != w["who"]:
                return None
            if w["occ"].startswith("now "):
                return e
            before = dt.timedelta(minutes=e["wake"]["before"])
            start = moment(w["due"]) + before
            return e if any(o["occ"] == w["occ"] and iso(o["start"] - before) == w["due"] for o in recur.occurrences(
                e, start, start + dt.timedelta(seconds=2))) else None
        except (ValueError, OverflowError):
            return None

    def claim(self, e: dict, occ: str, due: dt.datetime, state: str = "again") -> int | None:
        """The row of one wake, written before anything is started → its id, or None: it is somebody's already. `again`
        is «nothing was sent yet»: a restart may start it; `starting` may have been."""
        with self.lock:
            got = self.db.execute("INSERT OR IGNORE INTO wakes(event, occ, title, who, due, state, next, at) VALUES(?,?,?,?,?,?,?,?)",
                                  (e["id"], occ, e["title"], e["wake"]["who"], iso(due), state, iso(due), now()))
            return got.lastrowid if got.rowcount else None

    def take(self, wid: int) -> dict | None:
        """`again` → `starting`, by one caller only → the row, or None: somebody took it, or it ended."""
        with self.lock:
            if not self.db.execute("UPDATE wakes SET state='starting' WHERE id=? AND state='again'", (wid,)).rowcount:
                return None
            return self.wake_row(wid)

    def wake_row(self, wid: int) -> dict:
        with self.lock:
            return dict(self.db.execute("SELECT * FROM wakes WHERE id=?", (wid,)).fetchone() or {})

    def forget(self, wid: int) -> None:
        """A wake that never left: its entry moved or went, so its moment is no longer one."""
        with self.lock:
            self.db.execute("DELETE FROM wakes WHERE id=? AND state='again'", (wid,))

    def mark(self, wid: int, **what) -> dict:
        with self.lock:
            self.db.execute(f"UPDATE wakes SET {', '.join(k + '=?' for k in what)} WHERE id=?", (*what.values(), wid))
            return self.wake_row(wid)
