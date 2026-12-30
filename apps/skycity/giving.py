"""giving.py — what every app of the herd gives to build with (DGO-4701, msg 9269).

An app gives its things at one address, the same everywhere, as it gives its calendar (apps/calendar/feeds.py):
`GET /.well-known/world.json`

    {"schema": "world.v1",
     "pieces": [{"id": "week", "he": "לוח השבוע", "en": "The week", "on": "wall", "path": "/week", "pics": ["/week.webp"]}],
     "floor":  [{"i": "week-1", "p": "wall", "x": -4, "z": 2, "t": 90, "path": "/week"}]}

`on` is a piece of the core's (static/world/pieces.js), inherited with all it does, or one of the app's own (`shapes`). `path` is a page of the app; with `text` in its place the piece carries words. `pics`
are pictures of its own that are seen on the piece before anybody touches it.
`floor` is how the app's own floor begins (DGO-4700): the records a place is made of (built.py), in metres from the floor's
middle, x to the lift and z to the south; what a person builds there afterwards stands in its place.
`pictures`, {"calendar": ["/f/calendar-wide.webp", "/f/calendar-phone.webp"]}, is for an app that holds pictures of others: how
each looks when it is open, the wide one first. Every screen in the world that shows that app then shows its face.
`tanks`, an address there too, is for an app that is in charge of something there is only so much of: how much it has (tanks.py).
`now`, an address in the app under /.well-known/, is for an app whose things stand otherwise from minute to minute: what it answers
there is written on them while somebody is on its floor (standing.py).
`shapes` are things that only this app has, a studio's camera, a stand of newspapers: [{"id": "kolnoa-camera", "he", "en", "w", "d",
"h", "make": [["box", "black", 0, 1.3, 0, 0.2, 0.26, 0.46], …]}]. The app says of what it is made and the world draws it, out of
its own materials and in its own light: `box` material x y z w h d [turn y, z, x], `tube` material x y z x y z radius [sides,
radius at the far end], `beam` material x y z x y z width height, `ball` material x y z radius; metres round the thing's middle, y
from what it stands on, its face to +z. Its id begins with the app's own name, so that nobody gives another's. `top`, `flat`,
`small`, `holds` and `face` are what they are for the core's pieces.
An app that answers something else gives nothing of its own, and still everybody has what every app gives: its desk, its wall,
its sign. No app is named here. Nobody waits: who asks gets what is known by now, and an app is asked again after an hour,
or when its computer moved to another version. An app that is stopped is not started by the question (dgo-extend/link-proxy.py):
what it gave before stands until it answers again, also when this server rose in between.
"""
from __future__ import annotations

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from built import PICS, Wrong, record
from neighbours import REGISTRY, _read

WELL_KNOWN, SCHEMA = "/.well-known/world.json", "world.v1"
AGAIN, SOON, MOST = 3600, 600, 24                          # an app is asked again · one that did not answer at all · things of one app
RULES = 1                                                  # one more whenever what an app may give is made narrower: what was kept by the rules before is not used
FLOOR, HALF = 120, (17.0, 11.6)                            # things an app may begin its floor with · how far from its middle the floor goes
SHAPES, PARTS, REACH = 24, 160, 12.0                       # an app's own things · what one is made of · metres from its middle
ID, ON, PATH = re.compile(r"[a-z0-9][a-z0-9-]{0,40}"), re.compile(r"[a-z][a-z0-9-]{0,30}"), re.compile(r"/[^\s\\]{0,300}")
FACES, NAME = 300, re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}")          # apps one app may hold pictures of · an app's name in its DGO
PIC, HELD, FRESH = 2_000_000, 24_000_000, 900              # a picture's bytes · the bytes of all that are kept in hand · for how long
KIND = ("image/webp", "image/png", "image/jpeg", "image/avif")          # never svg: it is a page that can act


class _Stay(urllib.request.HTTPRedirectHandler):
    """A redirect is a sign-in page, never an app's things."""

    def redirect_request(self, *_a, **_k):
        return None


OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


def ask(base: str) -> dict | None:
    """What the app gives, {"pieces", "floor"}; None when nothing answered, so that it is asked again soon."""
    try:
        with OPEN.open(urllib.request.Request(base + WELL_KNOWN, headers={"Accept": "application/json"}), timeout=60) as r:      # nobody waits for it, and a busy computer takes its time
            raw = r.read(200_001)
    except urllib.error.HTTPError as e:
        return {} if e.code in (404, 405, 410) and not e.headers.get("X-Dgo-Door") else None      # it has none; any other refusal is not its word on what it gives
    except (OSError, http.client.HTTPException):
        return None
    try:
        d = json.loads(raw) if len(raw) <= 200_000 else None
        return {k: v for k, v in (("pieces", things(d)), ("floor", floor(d)), ("pictures", pictures(d)), ("shapes", shapes(d)), ("now", now(d)), ("tanks", now(d, "tanks"))) if v}
    except (ValueError, RecursionError):                   # no json, or json made to be too deep: this app gives nothing, and the others are asked
        return {}


def fetch(base: str, path: str) -> tuple[str, bytes] | None:
    """One picture of an app; None for whatever is not one."""
    try:
        with OPEN.open(urllib.request.Request(base + path, headers={"Accept": ", ".join(KIND)}), timeout=20) as r:
            kind, raw = r.headers.get_content_type(), r.read(PIC + 1)
    except (OSError, http.client.HTTPException, ValueError):
        return None
    return (kind, raw) if kind in KIND and 0 < len(raw) <= PIC else None


def _pics(p: dict) -> dict:
    """The pictures a thing names, as far as they are addresses in its app."""
    got = [x for x in p["pics"] if isinstance(x, str) and PATH.fullmatch(x)][:PICS] if isinstance(p.get("pics"), list) else []
    return {"pics": got} if got else {}


def now(d, key: str = "now") -> str:
    """Where the app says how its things stand this minute (standing.py), when it has such a word: beside this file, where a question
    starts no app that sleeps."""
    at = d.get(key) if isinstance(d, dict) and d.get("schema") == SCHEMA else None
    return at if isinstance(at, str) and at.startswith("/.well-known/") and ".." not in at and PATH.fullmatch(at) else ""


def pictures(d) -> dict:
    """{an app's name in its DGO: how it looks when it is open}, from an app that holds such pictures."""
    got = d.get("pictures") if isinstance(d, dict) and d.get("schema") == SCHEMA else None
    rows = {k: _pics({"pics": v}) for k, v in list(got.items())[:FACES] if isinstance(k, str) and NAME.fullmatch(k)} if isinstance(got, dict) else {}
    return {k: v["pics"] for k, v in rows.items() if v}


def _numbers(row, least: int, most: int, bound: float = REACH) -> bool:
    return least <= len(row) <= most and all(isinstance(v, (int, float)) and not isinstance(v, bool) and abs(v) <= bound for v in row)      # nan is not <= anything


# what one is made of: how many numbers come after its material, and which of them is a count of sides
MADE = {"box": (6, 9, None), "tube": (7, 9, 7), "beam": (8, 8, None), "ball": (4, 4, None)}


def _part(p) -> list | None:
    if not (isinstance(p, list) and len(p) > 2 and isinstance(p[0], str) and p[0] in MADE and isinstance(p[1], str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,20}", p[1])):
        return None
    least, most, sides = MADE[p[0]]
    n = p[2:]
    if not least <= len(n) <= most or not _numbers([v for i, v in enumerate(n) if i != sides], 1, most):
        return None
    if sides is not None and len(n) > sides and not (isinstance(n[sides], int) and not isinstance(n[sides], bool) and 3 <= n[sides] <= 48):
        return None
    return [p[0], p[1], *n]


def shapes(d) -> list:
    """The things that are this app's alone, as far as they are things. Whose they are is asked where the app is known (Giving.round)."""
    out, seen = [], set()
    for s in d["shapes"] if isinstance(d, dict) and d.get("schema") == SCHEMA and isinstance(d.get("shapes"), list) else []:
        if not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("id", "he")) or not ON.fullmatch(s["id"]) or s["id"] in seen or not s["he"].strip():
            continue
        make = s.get("make")
        if not _numbers([s.get(k) for k in ("w", "d", "h")], 3, 3) or min(s["w"], s["d"], s["h"]) <= 0 or not isinstance(make, list) or not 1 <= len(make) <= PARTS:
            continue
        parts, face = [_part(p) for p in make], s.get("face")
        if None in parts:
            continue
        name = " ".join(s["he"].split())[:60]
        one = {"id": s["id"], "he": name, "en": " ".join(str(s.get("en") or name).split())[:60], **{k: s[k] for k in ("w", "d", "h")}, "make": parts,
               **{k: True for k in ("flat", "small") if s.get(k) is True}, **({"holds": s["holds"]} if s.get("holds") in ("app", "words", "both") else {}), **({"top": s["top"]} if _numbers([s.get("top")], 1, 1) else {})}
        if isinstance(face, dict) and _numbers([face.get(k) for k in ("w", "h", "y", "z")], 4, 4) and min(face["w"], face["h"]) >= 0.02:
            one["face"] = {k: face[k] for k in ("w", "h", "y", "z")} | ({"lean": face["lean"]} if _numbers([face.get("lean")], 1, 1, 1.6) else {})
        seen.add(s["id"])
        out.append(one)
    return out[:SHAPES]


def whose(i: str, names) -> str | None:
    """The app a thing's id begins with: the longest name that fits, «dgo-extend-door» is not «dgo»'s."""
    return max((n for n in names if i.startswith(n + "-")), key=len, default=None)


def floor(d) -> list:
    """How the app's floor begins: records as a person's own (built.py), inside the floor. What is not one is left out."""
    out, seen = [], set()
    for p in d["floor"] if isinstance(d, dict) and d.get("schema") == SCHEMA and isinstance(d.get("floor"), list) else []:
        try:
            r = record(p)
        except Wrong:
            continue
        if r["i"] in seen or len(r["i"]) > 60 or abs(r["x"]) > HALF[0] or abs(r["z"]) > HALF[1]:      # the world puts a word of its own before the name
            continue
        seen.add(r["i"])
        out.append(r)
    return out[:FLOOR]


def things(d) -> list:
    """The app's list as far as it is one: what is not a thing is left out, and the rest is given."""
    out, seen = [], set()
    for p in d.get("pieces") or [] if isinstance(d, dict) and d.get("schema") == SCHEMA and isinstance(d.get("pieces"), list) else []:
        if not isinstance(p, dict) or not all(isinstance(p.get(k), str) for k in ("id", "he", "on")) or not ID.fullmatch(p["id"]) or not ON.fullmatch(p["on"]) or p["id"] in seen or not p["he"].strip():
            continue
        path, text = p.get("path"), p.get("text")
        if not (isinstance(path, str) and PATH.fullmatch(path)) and not (isinstance(text, str) and text.strip()):
            continue
        seen.add(p["id"])
        name = " ".join(p["he"].split())[:60]
        out.append({"id": p["id"], "he": name, "en": " ".join(str(p.get("en") or name).split())[:60], "on": p["on"], **({"path": path} if isinstance(path, str) and PATH.fullmatch(path) else {"text": text.strip()[:400]}), **_pics(p)})
    return out[:MOST]


class Giving:
    def __init__(self, registry: Path = REGISTRY, ask=ask, fetch=fetch, shows=lambda _app, _path: False, kept: Path | None = None):
        self.registry, self.ask, self.fetch, self.shows, self.lock, self.busy = registry, ask, fetch, shows, threading.Lock(), False
        # an app → (what it gives, when it is asked again, its computer's version). `kept`: the same on the disk, so that an app
        # which sleeps while this server rises has its floor all the same; everybody is asked again at once
        self.kept, was = kept, _read(kept) if kept else {}
        gave = was.get("gave") if was.get("rules") == RULES else None
        self.known: dict = {k: (v, 0, "") for k, v in gave.items() if isinstance(v, dict)} if isinstance(gave, dict) else {}
        self.whole = False                                 # was everybody asked once: until then what is known is a part
        self.base: dict = {}                               # an app → where it answers, as of the last round
        self.seen: dict = {}                               # (app, path) → (until when, kind, bytes), the newest last

    def doors(self) -> dict:
        """Every app of this herd → (where it answers, its computer's version). Another organisation's app gives nothing here."""
        names = _read(self.registry / "herd.offices.json").get("offices") or {}
        ours = {n for k, v in names.items() for n in [k, *((v or {}).get("aliases") or [])]}
        out = {}
        for p in self.registry.glob("remote.*.json"):
            d = _read(p)
            r, base = d.get("remote") or {}, str((d.get("door") or {}).get("base") or "")
            if str(r.get("office") or "") in ours and d.get("alias") and base.startswith("http"):
                out[f"{d['alias']}.{r['office']}"] = (base.rstrip("/"), str(r.get("commit") or ""))
        here = str(_read(self.registry / "version.json").get("commit") or "")
        for a in _read(self.registry / "office.apps.json").get("apps") or []:
            if isinstance(a, dict) and a.get("alias") and a.get("service") and a.get("port"):
                out[str(a["alias"])] = (f"http://{a['service']}:{a['port']}", here)
        return out

    def pic(self, app: str, path: str) -> tuple[str, bytes] | None:
        """A picture the app itself named among its things, or one that stands on a thing somebody kept (`shows`, built.py), and no
        other address: nobody reads an app through this one."""
        held = self.seen.get((app, path))
        if held and held[0] > time.time():
            return held[1:]
        if app not in self.known:                          # this server has just risen: who asks again finds it
            self.look()
        base, gives = self.base.get(app), (self.known.get(app) or ({},))[0]
        if not base or not (any(path in p.get("pics", ()) for k in ("pieces", "floor") for p in gives.get(k, ())) or any(path in v for v in gives.get("pictures", {}).values()) or PATH.fullmatch(path) and self.shows(app, path)):
            return None
        got = self.fetch(base, path)
        if got is None:
            return held[1:] if held else None              # the app sleeps: the picture of before stands
        with self.lock:
            self.seen.pop((app, path), None)
            self.seen[app, path] = (time.time() + FRESH, *got)
            while sum(len(v[2]) for v in self.seen.values()) > HELD:
                self.seen.pop(next(iter(self.seen)))
        return got

    def look(self) -> dict:
        """What is known now, {app: {"pieces", "floor"}}; a round of asking goes on behind it, one at a time."""
        with self.lock:
            if not self.busy:
                self.busy = True
                threading.Thread(target=self.round, daemon=True).start()
        return {k: v[0] for k, v in list(self.known.items()) if v[0]}

    def faces(self) -> dict:
        """{an app's name: whose pictures of it there are, and which}: of two who hold some, the first by name."""
        return {name: {"of": app, "pics": pics} for app, v in sorted(list(self.known.items()), key=lambda kv: kv[0], reverse=True) for name, pics in v[0].get("pictures", {}).items()}

    def round(self) -> None:
        try:
            doors, now = self.doors(), time.time()
            self.base = {k: v[0] for k, v in doors.items()}
            names = {k.split(".")[0] for k in doors}
            due= [(k, *v) for k, v in doors.items() if k not in self.known or self.known[k][1] < now or self.known[k][2] != v[1]]
            with ThreadPoolExecutor(6) as pool:
                for (k, _base, commit), got in zip(due, pool.map(lambda row: self.ask(row[1]), due)):
                    old = self.known.get(k)
                    if got and got.get("shapes"):          # nobody gives a thing in another app's name, nor in the core's
                        got = {**got, "shapes": [s for s in got["shapes"] if whose(s["id"], names) == k.split(".")[0]]}
                    self.known[k] = (got if got is not None else old[0] if old else {}, time.time() + (AGAIN if got is not None else SOON), commit)
            for k in set(self.known) - set(doors):
                self.known.pop(k, None)
            self.whole = True
            if due and self.kept:
                new = json.dumps({"rules": RULES, "gave": {k: v[0] for k, v in self.known.items() if v[0]}}, ensure_ascii=False)
                part = self.kept.with_suffix(".part")
                part.write_text(new, encoding="utf-8")
                part.replace(self.kept)
        except Exception as e:                             # a round that fell is the next one's work
            print(f"skycity giving: {type(e).__name__}: {str(e)[:120]}", flush=True)
        finally:
            self.busy = False
