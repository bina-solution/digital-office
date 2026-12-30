"""earth.py — the whole Earth beyond the country: its picture and its heights, and any town of it by name (msg 9269).

The picture (Copernicus Sentinel-2, 10 metres; NASA Blue Marble from afar) and the heights are open data, as Mapterhorn packs
them. This DGO brings a tile once, when somebody first looks there, and keeps it: whoever looks at the Earth is known to this
DGO alone, never to the map's makers. The towns are one file, `places.sqlite` (tools/bake_earth.py), and a name that is looked
for is answered out of it and goes nowhere. With no file the Earth is there and only the search in it is not.
"""
from __future__ import annotations

import base64
import gzip
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from country import KINDS, plain

ROOT = Path(os.environ.get("SKYCITY_EARTH", "/earth"))
FROM = os.environ.get("SKYCITY_EARTH_FROM", "https://tiles.mapterhorn.com")
LAYERS = {"photo": ("/imagery/{z}/{x}/{y}.webp", 13), "high": ("/{z}/{x}/{y}.webp", 12),      # where, and the deepest that covers the whole Earth
          "town": ("/{z}/{x}/{y}.pbf", 14)}                                                   # the houses and streets of a place, of this depth alone
STREETS = os.environ.get("SKYCITY_STREETS_FROM", "https://tiles.openfreemap.org/planet")       # OpenStreetMap as OpenFreeMap packs it: this address says where the newest stand
MOST = int(float(os.environ.get("SKYCITY_EARTH_GB", "2")) * 1e9)                              # what is kept on the disk, the least looked at goes first
SPARE = 2_000_000_000                                                                         # and with less than this free on the disk, nothing is
FOR_GOOD, ASK = "private, max-age=2592000, immutable", "no-store"
SEA = base64.b64decode("UklGRiwAAABXRUJQVlA4TCAAAAAv/8F/AAcQBYz+BwQCyf7eMxTR/4z//Oc///nPf/7zfw==")             # heights of nothing but nought: the makers pack no tile for the open sea, and the globe needs one
POINT = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*°?\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)\s*°?\s*$")


def room(size: int) -> int:
    """What a file takes of the disk: a tile of open sea is five hundred bytes, and still a block and an inode."""
    return max(4096, size)


def bring(url: str, **more) -> tuple:
    """(what stands there, how long it was said to be); None where there is nothing."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "map-tile-cache", **more}), timeout=8) as r:
            return r.read(4_000_000), r.headers.get("content-length")
    except urllib.error.HTTPError as e:
        if e.code in (204, 404):
            return None, None
        raise


class Earth:
    streets, asked = "", 0.0                               # where the streets' tiles stand today: their makers put a new map up every week

    def __init__(self, root: Path = ROOT, bring=None, most: int = MOST):
        self.root, self.most, self.bring = root, most, bring or self._bring
        self.lock, self.line, self.busy = threading.Lock(), threading.Semaphore(12), {}
        self.disk, self.held = threading.Lock(), None      # what is kept, in bytes: counted once, at the first tile that is brought
        self.names, self.db, self.was = threading.Lock(), None, None
        self.failed, self.until = 0, 0.0                   # failures in a row, and until when nobody is asked

    # ── the tiles ──
    @classmethod
    def _street(cls, path: str) -> bytes | None:
        """The houses and streets of one tile, kept packed as they came and unpacked by the visitor's browser."""
        if not cls.streets or time.time() - cls.asked > 86400:
            told, _ = bring(STREETS)
            cls.streets, cls.asked = json.loads(told or b"{}")["tiles"][0].split("/{z}")[0], time.time()
        body, told = bring(cls.streets + path, **{"Accept-Encoding": "gzip"})
        if not body:
            return None
        if told and int(told) != len(body):
            raise ValueError(f"{len(body)} bytes of {told}, no whole tile")
        whole = gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body      # cut short, it does not open: EOFError
        if whole[:1] != b"\x1a":
            raise ValueError("no vector tile")
        return body if whole is not body else gzip.compress(body, 6)

    @classmethod
    def _bring(cls, path: str) -> bytes | None:
        """The tile as its makers give it; None where they have none (the open sea has no heights). What came cut short, or is
        no picture, is a failure and is not kept: it would stand on the disk, and in the visitor's phone, for good."""
        if path.endswith(".pbf"):
            return cls._street(path)
        body, told = bring(FROM + path)
        if body is None:
            return None
        if body[:4] != b"RIFF" or int.from_bytes(body[4:8], "little") + 8 > len(body) or (told and int(told) != len(body)):
            raise ValueError(f"{len(body)} bytes of {told}, no whole picture")
        return body

    def tile(self, layer: str, z: int, x: int, y: int) -> tuple:
        """(status, headers, body)"""
        path, deepest = LAYERS.get(layer, ("", -1))
        if not ((z == deepest if layer == "town" else 0 <= z <= deepest) and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            return 404, {"cache-control": ASK}, b""
        file = self.root / "tiles" / layer / str(z) / str(x) / (str(y) + path[path.rindex("."):])
        body = self._kept(file)
        if body is None:
            with self.lock:                                # two who look at one place bring it once
                gate = self.busy.setdefault(file, threading.Lock())
            try:
                with gate:
                    body = self._kept(file)
                    if body is None:
                        if time.monotonic() < self.until:
                            raise OSError("the makers do not answer; asked again in a moment")
                        with self.line:
                            body = self.bring(path.format(z=z, x=x, y=y)) or b""
                        self.failed = 0
                        self._keep(file, body)
            except (OSError, ValueError, EOFError, KeyError, IndexError) as e:      # URLError is an OSError
                if time.monotonic() >= self.until:         # while nobody is asked there is nothing new to say
                    self.failed += 1
                    if self.failed >= 4:                   # they are down: the next fifteen seconds cost nobody eight
                        self.failed, self.until = 0, time.monotonic() + 15
                    print(f"skycity earth: {layer}/{z}/{x}/{y}: {type(e).__name__}: {str(e)[:100]}", flush=True)
                return 502, {"cache-control": ASK}, b""
            finally:
                with self.lock:
                    self.busy.pop(file, None)
        if not body and layer == "high":
            body = SEA
        if not body:
            return 204, {"cache-control": FOR_GOOD}, b""
        if layer == "town":
            return 200, {"cache-control": FOR_GOOD, "content-type": "application/x-protobuf", "content-encoding": "gzip"}, body
        return 200, {"cache-control": FOR_GOOD, "content-type": "image/webp"}, body

    @staticmethod
    def _kept(file: Path) -> bytes | None:
        try:
            body = file.read_bytes()
        except OSError:
            return None
        try:
            if time.time() - file.stat().st_mtime > 86400:  # looked at: it is among the last to go
                os.utime(file)
        except OSError:                                    # it went between the two
            pass
        return body

    def _tiles(self) -> list:
        return [f for f in (self.root / "tiles").rglob("*") if f.suffix in (".webp", ".pbf")]

    def _keep(self, file: Path, body: bytes) -> None:
        """A disk that is full or closed keeps nothing, and the tile is handed over all the same."""
        half = file.with_suffix(f".{threading.get_ident()}")
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(file.parent).free < SPARE:
                return
            half.write_bytes(body)
            half.replace(file)
        except OSError as e:
            print(f"skycity earth: not kept: {type(e).__name__}: {str(e)[:100]}", flush=True)
            try:
                half.unlink(missing_ok=True)
            except OSError:
                pass
            return
        with self.disk:
            if self.held is None:
                self.held = sum(room(f.stat().st_size) for f in self._tiles())
            else:
                self.held += room(len(body))
            if self.held <= self.most:
                return
            files = sorted(((s.st_mtime, room(s.st_size), f) for f in self._tiles() for s in [f.stat()]), key=lambda x: x[0])
            self.held = sum(s for _, s, _ in files)
            for _, size, f in files:
                if self.held <= self.most * 0.8:
                    break
                f.unlink(missing_ok=True)
                self.held -= size

    # ── a town of the world, a country, or a point ──
    def find(self, text: str, most: int = 6) -> list[dict]:
        text = str(text or "")[:120]
        p = POINT.match(text)
        if p and abs(float(p[1])) <= 85 and abs(float(p[2])) <= 180:
            return [self._row("point", f"{float(p[1]):g}, {float(p[2]):g}", "", "", float(p[2]), float(p[1]), 0)]
        words = plain(text).split()
        if not words:
            return []
        with self.names:
            try:
                return self._look(words, most) if self._open() else []
            except sqlite3.Error as e:                     # half a file, or one that is being replaced: the country's own search goes on
                print(f"skycity earth: places.sqlite: {type(e).__name__}: {str(e)[:100]}", flush=True)
                self.db = self.was = None
                return []

    def _open(self) -> bool:
        """The file as it is now: a new one takes the old one's place while the app runs."""
        try:
            st = (self.root / "places.sqlite").stat()
        except OSError:
            self.db = self.was = None
            return False
        now = (st.st_ino, st.st_mtime_ns, st.st_size)
        if self.db is None or now != self.was:
            self.db, self.was = sqlite3.connect(f"file:{self.root / 'places.sqlite'}?mode=ro&immutable=1", uri=True, check_same_thread=False), now
        return True

    def _look(self, words: list, most: int) -> list[dict]:
        for n in range(len(words), 0, -1):             # «פריז צרפת»: the town, and what is after it says which
            key, rest = " ".join(words[:n]), words[n:]
            rows = self.db.execute("SELECT DISTINCT p.kind, p.he, p.en, p.cc, p.lon, p.lat, p.people, p.land FROM alias a JOIN place p ON p.id = a.id WHERE a.key = ? ORDER BY p.kind = 'land' DESC, p.people DESC LIMIT 40", (key,)).fetchall()
            rows = [r for r in rows if all(w in f" {r[7]} " for w in rest)]
            if rows:
                return [self._row(*r[:7]) for r in rows[:most]]
        if len(words) == 1 and len(words[0]) > 2:
            rows = self.db.execute("SELECT DISTINCT p.kind, p.he, p.en, p.cc, p.lon, p.lat, p.people FROM alias a JOIN place p ON p.id = a.id WHERE a.key >= ? AND a.key < ? ORDER BY p.people DESC LIMIT ?", (words[0], words[0] + "\U0010ffff", most)).fetchall()
            return [{**self._row(*r), "exact": False} for r in rows]
        return []

    @staticmethod
    def _row(kind: str, he: str, en: str, cc: str, lon: float, lat: float, people: int) -> dict:
        far = {"land": 2_600_000, "point": 12_000}.get(kind) or (60_000 if people > 3_000_000 else 34_000 if people > 400_000 else 16_000)
        return {"kind": "world", "what": kind, "name": he or en, "en": en or he, "cc": cc, "town": "", "town_en": "", "lon": lon, "lat": lat, "number": "", "exact": True, "size": 6, "people": people, "far": far}


def both(text: str, here: list, there: list) -> list:
    """One answer out of two maps. An address is the country's; a name is the world's when nobody at home carries it whole, or when
    it is a great town's or a land's and at home only a street's."""
    if not there or (not POINT.match(text or "") and (KINDS.search(text or "") or re.search(r"\d", text or ""))):
        return here
    home = next((h for h in here if h.get("kind") == "place" and h.get("exact") and not h.get("part")), None)
    first = there[0]["exact"] and not home and (there[0]["what"] != "town" or there[0]["people"] > 100_000 or not here or here[0].get("part"))
    return ([*there, *(h for h in here if not h.get("part"))] if first else [*here, *(t for t in there if t["exact"])])[:8]
