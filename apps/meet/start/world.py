"""world — the meetings as a place in Sky City (DGO-4674, the owner in dgo103).

`GET /.well-known/world.json` (world.v1, apps/skycity/giving.py says what it is): a hall of four meeting tables, the meetings centre on
the wall one comes out of the lift to, and the recordings at its end. `GET /.well-known/world-now.json` says what is so now: a meeting that
is held stands at a table of its own from its first minute to its last, with how many are in it and since when.

Nobody is asked who he is at these two doors, so they say nothing of WHICH meeting it is: a room's name is the key by which guests come in,
and its title is a person's own business. The page on the wall asks who he is, and shows each his meetings. Lengths are metres from the
floor's middle: x to the lift, z to the south; t is where a face looks, 0 south.
"""
from __future__ import annotations

import http.client
import threading
import time

WELL_KNOWN, NOW = "/.well-known/world.json", "/.well-known/world-now.json"
TABLES = {"table-1": (4.4, -6.0), "table-2": (4.4, 6.0), "table-3": (-4.4, -6.0), "table-4": (-4.4, 6.0)}
FRESH = 10.0                                               # seconds an answer stands: whoever asks, the meetings' server is asked no more than this

PIECES = [{"id": "meetings", "he": "הפגישות שלי", "en": "My meetings", "on": "wall", "path": "/"},
          {"id": "recordings", "he": "ההקלטות", "en": "The recordings", "on": "screen", "path": "/recordings"}]


def _table(i: str, x: float, z: float) -> list:
    seats = [(dx, dz, t) for dx in (-1.2, 0, 1.2) for dz, t in ((-1.05, 0), (1.05, 180))]
    return [{"i": i, "p": "meeting", "x": x, "z": z, "t": 0},
            *({"i": f"{i}-seat-{n}", "p": "chair", "x": round(x + dx, 2), "z": round(z + dz, 2), "t": t} for n, (dx, dz, t) in enumerate(seats))]


FLOOR = [
    {"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90},
    {"i": "desk", "p": "desk", "x": 12.4, "z": -5.2, "t": 90},
    {"i": "meetings", "p": "wall", "x": -0.4, "z": 0, "t": 90, "path": "/", "name": "הפגישות שלי"},
    {"i": "recordings", "p": "wall", "x": -11.2, "z": 0, "t": 90, "path": "/recordings", "name": "ההקלטות"},
    *(r for i, (x, z) in TABLES.items() for r in _table(i, x, z)),
    {"i": "sofa-n", "p": "sofa", "x": -12.0, "z": -7.6, "t": 0}, {"i": "sofa-s", "p": "sofa", "x": -12.0, "z": 7.6, "t": 180},
    {"i": "pot-n", "p": "pot", "x": 13.0, "z": 9.8}, {"i": "pot-w", "p": "pot", "x": -15.6, "z": -9.8}, {"i": "pot-s", "p": "pot", "x": -15.6, "z": 9.8},
]


def world() -> dict:
    return {"schema": "world.v1", "pieces": PIECES, "floor": FLOOR, "now": NOW}


def _many(n: int) -> tuple:
    return ("משתתף אחד", "one person") if n == 1 else (f"{n} משתתפים", f"{n} people")


class Hall:
    """Which meeting sits at which table. `rooms()` answers prosody's rooms now ([{node, people, hosts, since}]); `quiet(room)` says that a
    room is a check's own and nobody's meeting."""

    def __init__(self, rooms, quiet=lambda room: False):
        self.rooms, self.quiet, self.lock = rooms, quiet, threading.Lock()
        self.seats: dict = {}                              # a meeting (its node and its beginning) → its table
        self.checks: set = set()                           # the meetings that are a check's own
        self.last: tuple = (-1e9, None)

    def now(self) -> dict:
        """{"now": {…}} (standing.py of Sky City). What the meetings' server does not answer is raised, never told as «no meeting»."""
        with self.lock:
            if time.monotonic() - self.last[0] > FRESH:
                try:
                    got = self.told(self.rooms() or [])
                except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError, KeyError) as e:
                    got = e                                # that it did not answer stands as long as an answer: who waited here does not ask it again one by one
                self.last = (time.monotonic(), got)
            if isinstance(self.last[1], Exception):
                raise OSError(f"the meetings' server: {type(self.last[1]).__name__}")
            return self.last[1]

    def told(self, rooms: list) -> dict:
        held, live = {}, set()
        for r in rooms:
            try:
                key, people, since = f"{r['node']}@{r.get('since') or ''}", int(r.get("people") or 0), float(r.get("since") or 0)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            if people < 1:
                continue
            live.add(key)
            if key not in self.checks and self.quiet(r):
                self.checks.add(key)                       # a check's it stays; that it is none is asked again, for whoever makes it one may come in later
            if key not in self.checks:
                held[key] = (since, people)
        self.checks &= live
        self.seats = {k: t for k, t in self.seats.items() if k in held}
        for key in sorted(held, key=lambda k: held[k][0]):
            free = next((t for t in TABLES if t not in self.seats.values()), None)
            if key not in self.seats and free:
                self.seats[key] = free
        now = {}
        for key, table in self.seats.items():
            since, people = held[key]
            he, en = _many(people)
            at = time.strftime("%H:%M", time.localtime(since)) if since else ""
            now[table] = {"s": "ok", "he": f"פגישה עכשיו · {he}" + (f" · מ־{at}" if at else ""), "en": f"Meeting now · {en}" + (f" · since {at}" if at else "")}
        n = len(held)
        now["meetings"] = ({"s": "quiet", "he": "אין פגישה כרגע", "en": "No meeting right now"} if not n else
                           {"s": "ok", "he": "פגישה אחת מתקיימת עכשיו" if n == 1 else f"{n} פגישות מתקיימות עכשיו", "en": "One meeting is held now" if n == 1 else f"{n} meetings are held now"})
        return {"now": now}
