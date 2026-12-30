"""country.py — the whole country under Sky City, out of one file (DGO-4577).

`country.sqlite` is made once by `tools/bake_country.py` from open maps, and only read here: pictures of the ground, its heights,
every building's outline, and the names of the streets. **An address a person types is looked for in this file and nowhere else**:
no map service is asked, it is not kept, and it comes in the body of a POST because an address in a URL is written in logs.
With no file the world is the same world without the country (`about()["here"]` is false and the page offers nothing).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import threading
from pathlib import Path

FILE = Path(os.environ.get("SKYCITY_COUNTRY", "/country/country.sqlite"))
LAYERS = {"ground": "image/webp", "dem": "application/octet-stream", "town": "application/octet-stream"}
SURE = {"תא", "ראשלצ", "tlv"}                              # the rest are words too («בת ים»): short only where a quote mark says so
FOR_GOOD = "private, max-age=31536000, immutable"
SHORT = {"תא": "תל אביב", "ראשלצ": "ראשון לציון", "פת": "פתח תקוה", "בש": "באר שבע", "כס": "כפר סבא", "רג": "רמת גן", "ים": "ירושלים", "קש": "קרית שמונה", "tlv": "tel aviv"}


KINDS = re.compile(r"\b(רחוב|רח|שדרות|שדרת|שד|סמטת|street|st|sderot|blvd|road|rd)\b")
LOOSE = {"דרך", "קיבוץ", "מושב", "ישוב", "עיר", "העיר", "שכונת", "שכונה"}      # left out when nobody answers to them


def plain(s: str) -> str:
    """How a name is compared, in the file and in what is typed: no points or quotes, no «street», a hyphen is a space, and the
    two ways to write a vav or a yod are one."""
    s = re.sub(r"[-–—\u05BE/_\x00-\x1f]+", " ", str(s or "").lower())      # the Hebrew hyphen first: it stands among the points
    s = re.sub(r"[\u0591-\u05C7'\"`׳״’”“.,()]", "", s).replace("וו", "ו").replace("יי", "י")
    return " ".join(KINDS.sub(" ", s).split()) or " ".join(s.split())         # «שדרות» is a town too: a name that is only this keeps it


class Country:
    def __init__(self, file: Path = FILE):
        self.file, self.lock, self.db, self.was, self.said = file, threading.Lock(), None, None, {"here": False}

    def _open(self):
        """The file as it is now: a new one takes the old one's place while the app runs."""
        try:
            st = self.file.stat()
        except OSError:
            self.db, self.was, self.said = None, None, {"here": False}
            return None
        now = (st.st_ino, st.st_mtime_ns, st.st_size)
        if now != self.was:
            db = sqlite3.connect(f"file:{self.file}?mode=ro&immutable=1", uri=True, check_same_thread=False)
            about = {k: json.loads(v) for k, v in db.execute("SELECT name, value FROM about")}
            towns = [[n, e, k, p, x, y] for n, e, k, p, x, y in db.execute("SELECT name, en, kind, people, lon, lat FROM place WHERE kind >= 3 ORDER BY people + kind * 1000 DESC LIMIT 1500")]
            self.db, self.was = db, now
            self.said = {"here": True, "v": hashlib.sha256(repr(now).encode()).hexdigest()[:12], **about, "places": towns}
        return self.db

    def about(self) -> dict:
        with self.lock:
            self._open()
            return self.said

    def tile(self, version: str, layer: str, z: int, x: int, y: int) -> tuple:
        """(status, headers, body): what a tile holds never changes under one version, and «nothing is here» is an answer too."""
        with self.lock:
            db = self._open()
            if db is None or layer not in LAYERS:
                return 404, {"cache-control": "no-store"}, b""
            if version != self.said["v"]:
                return 410, {"cache-control": "no-store"}, b""
            row = db.execute("SELECT body FROM tile WHERE layer=? AND z=? AND x=? AND y=?", (layer, z, x, y)).fetchone()
        if row is None:
            return 204, {"cache-control": FOR_GOOD}, b""
        packed = {} if layer == "ground" else {"content-encoding": "gzip"}
        return 200, {"cache-control": FOR_GOOD, "content-type": LAYERS[layer], **packed}, row[0]

    def find(self, text: str, most: int = 8) -> list[dict]:
        """An address, a street or a town as a person writes it: «הרצל 5 חיפה», «אלנבי 99 ת"א», «קיבוץ דגניה». What answers to a part
        of the words alone says so (`part`)."""
        words, raws = [], str(text or "")[:120].split()
        for n, raw in enumerate(raws):
            w = plain(raw)
            if w == "שדרות" and any(re.search("[א-תa-z]", x.lower()) for x in raws[n + 1:]):
                continue                                                             # a boulevard's; as the last word it is the town
            words += (SHORT[w] if w in SURE or (w in SHORT and re.search(r"['\"`׳״’”]", raw)) else "" if KINDS.fullmatch(w) and w != "שדרות" else w).split()
        number = next((w for w in reversed(words) if re.fullmatch(r"\d{1,4}[א-תa-z]?", w)), "")
        rest = [w for w in words if w != number and not re.fullmatch(r"\d{5,7}", w)]     # a post code finds nothing
        with self.lock:
            db = self._open()
            if db is None or not rest:
                return []
            bare, part, hits = [w for w in rest if w not in LOOSE], False, self._look(db, rest)
            if not hits and bare and bare != rest:
                rest = bare
                hits = self._look(db, rest)
            if not hits and len(rest) > 1:                 # nobody answers to them all: whoever answers to all but one
                part, seen = True, {}
                for i in range(min(6, len(rest))):
                    seen |= {(h[0], h[-1]): h for h in self._look(db, rest[:i] + rest[i + 1:])}
                hits = list(seen.values())
            ranked = [(self._rank(h, rest), h) for h in hits]
            top = max((min(r, 2) for r, _ in ranked), default=0)
            rows = []
            for whole, (kind, name, en, town, town_en, at, houses, weight, i) in sorted((x for x in ranked if min(x[0], 2) >= top), key=lambda x: (x[0], x[1][7]), reverse=True)[:60]:
                row = {"kind": kind, "name": name, "en": en or name, "town": town, "town_en": town_en or town, "lon": at[0], "lat": at[1], "number": "", "exact": kind == "place" and whole == 3 and not part,
                       "size": weight_of(i, kind, db)}
                if kind == "street" and number and houses:
                    row.update(self._house(db, i, number))
                if part:
                    row["part"] = True
                town_first = kind == "place" and row["size"] >= 3 and not number
                rows.append(((town_first, kind == "street" and bool(number), bool(row["number"]) and row["exact"], whole, bool(row["number"]), weight), row))
            return [r for _, r in sorted(rows, key=lambda x: x[0], reverse=True)[:most]]

    @staticmethod
    def _rank(h, asked: list) -> int:
        """How much of the name itself was said, beside its town: 3 all of it and nothing else, 2 whole words of it, 1 a beginning, 0 its town alone."""
        best = 0
        for name, town in ((plain(h[1]).split(), plain(h[3]).split()), (plain(h[2]).split(), plain(h[4]).split())):
            for said in ([w for w in asked if w not in town], asked):
                if not said or not name:
                    continue
                best = max(best, 3 if said == name else 2 if set(said) <= set(name) or set(name) <= set(said) else 1 if " ".join(name).startswith(" ".join(said)) else 0)
        return best

    def near(self, lon: float, lat: float, most: float = 40) -> list[dict]:
        """Which house stands there: for a building a person touched."""
        a, b = most / 94000, most / 110900
        with self.lock:
            db = self._open()
            if db is None:
                return []
            rows = db.execute("SELECT s.name, s.en, s.town, s.town_en, h.number, h.lon, h.lat FROM house h JOIN street s ON s.id = h.street "
                              "WHERE h.lat BETWEEN ? AND ? AND h.lon BETWEEN ? AND ?", (lat - b, lat + b, lon - a, lon + a)).fetchall()
        rows = sorted((metres((lon, lat), (r[5], r[6])), r) for r in rows)
        return [{"kind": "street", "name": n, "en": e or n, "town": t, "town_en": te or t, "number": no, "lon": x, "lat": y, "exact": d < 12}
                for d, (n, e, t, te, no, x, y) in rows[:1] if d <= most]

    @staticmethod
    def _look(db, words: list) -> list:
        q = " ".join('"' + w.replace('"', "") + '"*' for w in words)
        out = []
        for i, weight in db.execute("SELECT id, weight FROM look WHERE look MATCH ? AND kind='street' ORDER BY weight DESC LIMIT 80", (q,)).fetchall():
            n, e, t, te, x, y, h = db.execute("SELECT name, en, town, town_en, lon, lat, houses FROM street WHERE id=?", (i,)).fetchone()
            out.append(("street", n, e, t, te, (x, y), h, weight, i))
        for i, weight in db.execute("SELECT id, weight FROM look WHERE look MATCH ? AND kind='place' ORDER BY weight DESC LIMIT 40", (q,)).fetchall():
            n, e, t, te, x, y = db.execute("SELECT name, en, town, town_en, lon, lat FROM place WHERE id=?", (i,)).fetchone()
            out.append(("place", n, e, t, te, (x, y), 0, weight, i))
        return out

    @staticmethod
    def _house(db, street: int, number: str) -> dict:
        """The house itself; else the nearest number on its own side of the street, and then it is said that this is not it."""
        n = int(re.match(r"\d+", number)[0])
        rows = db.execute("SELECT number, n, lon, lat FROM house WHERE street=?", (street,)).fetchall()
        same = [r for r in rows if r[0].lower() == number] or [r for r in rows if r[1] == n]
        if same:
            return {"lon": same[0][2], "lat": same[0][3], "number": same[0][0], "exact": same[0][1] == n}
        if not rows:
            return {}
        near = min(rows, key=lambda r: (abs(r[1] - n) + (r[1] % 2 != n % 2) * 3, r[1]))
        return {"lon": near[2], "lat": near[3], "number": near[0], "exact": False} if abs(near[1] - n) <= 12 else {}


def weight_of(i: int, kind: str, db) -> int:
    """A town's own size (5 a city … 1 a neighbourhood): from how high it is looked at."""
    return db.execute("SELECT kind FROM place WHERE id=?", (i,)).fetchone()[0] if kind == "place" else 0


def metres(a: tuple, b: tuple) -> float:
    """Between two points (lon, lat)."""
    return math.hypot((a[0] - b[0]) * 111320 * math.cos(math.radians(a[1])), (a[1] - b[1]) * 110900)
