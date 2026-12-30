"""bake_country.py — the whole country as ONE file the app reads (DGO-4577): `country.sqlite`.

    bake_country.py <src dir> <out file> [read|town|ground|names …]      (no stage: all of them)

What stands in <src>, all of it open and named on the page (`about` in the file):
  osm.pbf        OpenStreetMap, Geofabrik's israel-and-palestine extract (ODbL): buildings, roads, land use, streets, house numbers
  dem_LL_OOO.tif Copernicus GLO-30, the height of the ground every 30 m, a degree a file
  ms_*.gz        Microsoft's Global ML Building Footprints (ODbL): buildings nobody drew yet, off satellite pictures
  survey.json    a city's own survey, when there is one (bake_city.py): it wins

What comes out, by Web Mercator tiles: `ground` a picture (z 7-12), `dem` 65x65 heights in decimetres (z 7-13), `town` (z 14) every
building's outline and height, every road, every park and water; and the names: `street`, `house`, `place`, found by `look`.
A height that was not measured is written below zero, and the page says «estimated»: Copernicus sees roofs too, so what rises above
the ground around it, with the outline's size and what is known of its neighbours, is fitted to the buildings whose height IS known. Runs in a container of the office's Dell:
    docker run --rm --cpus 3 -v <dir>:/w -v <apps/skycity>:/t:ro python:3.12-slim sh -c 'apt-get update -qq && apt-get install -qq -y libexpat1 &&
        pip install -q osmium numpy pillow tifffile imagecodecs && python /t/tools/bake_country.py /w/src /w/country.sqlite'
"""
import gzip
import json
import math
import pickle
import re
import sqlite3
import sys
import time
import zlib
from array import array
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from country import plain  # noqa: E402 — a name is written here as it will be asked for there

WEST, SOUTH, EAST, NORTH = 34.15, 29.42, 35.95, 33.42
TOWN, GROUND, LOW, EXTENT = 14, 12, 7, 8192              # the zoom of the outlines · of the finest picture · of the coarsest · units in a town tile
ROADS = {"motorway": 0, "trunk": 1, "primary": 2, "secondary": 3, "tertiary": 4, "unclassified": 5, "residential": 5, "living_street": 5,
         "pedestrian": 6, "service": 7, "track": 8, "footway": 9, "cycleway": 9, "path": 9, "steps": 9}
LAND = {"sea": 0, "water": 1, "wood": 2, "park": 3, "farm": 4, "built": 5, "sand": 6, "works": 7, "rock": 8, "square": 9}
KIND = [("natural", {"water": "water", "wood": "wood", "beach": "sand", "sand": "sand", "scrub": "rock", "bare_rock": "rock"}),
        ("landuse", {"forest": "wood", "grass": "park", "recreation_ground": "park", "village_green": "park", "cemetery": "park", "farmland": "farm",
                     "orchard": "farm", "vineyard": "farm", "meadow": "farm", "residential": "built", "commercial": "works", "retail": "works",
                     "industrial": "works", "reservoir": "water", "basin": "water", "quarry": "rock"}),
        ("leisure", {"park": "park", "garden": "park", "pitch": "park", "golf_course": "park"}), ("aeroway", {"aerodrome": "works", "runway": "square", "apron": "square"}),
        ("amenity", {"parking": "square"}), ("waterway", {"riverbank": "water"})]
PAINT = {"sea": (36, 88, 116), "water": (52, 112, 140), "wood": (92, 118, 74), "park": (124, 150, 92), "farm": (168, 172, 116), "built": (190, 182, 168),
         "sand": (226, 208, 166), "works": (178, 172, 164), "rock": (176, 160, 130), "square": (150, 148, 146)}
HAZE = (206, 216, 222)                                   # past the edge of the map there is air (static/world/land.js has the same)
T0 = time.time()


def say(*a):
    print(f"{time.time() - T0:6.0f}s", *a, flush=True)


def tile_of(lon, lat, z):
    n = 1 << z
    lat = np.radians(lat)
    return (np.asarray(lon) + 180) / 360 * n, (1 - np.log(np.tan(lat) + 1 / np.cos(lat)) / math.pi) / 2 * n


def lonlat(x, y, z):
    n = 1 << z
    return x / n * 360 - 180, np.degrees(np.arctan(np.sinh(math.pi * (1 - 2 * y / n))))


def span(z):
    (x0, x1), (y0, y1) = [np.floor(v).astype(int) for v in tile_of([WEST, EAST], np.array([NORTH, SOUTH]), z)]
    return range(x0, x1 + 1), range(y0, y1 + 1)


# ── 1. the map as it was drawn, kept beside the source so a later stage need not read it again ──
class Shapes:
    """Many outlines in flat arrays: the n-th is pts[at[n]:at[n+1]], in degrees."""

    def __init__(self):
        self.pts, self.at, self.tag = array("d"), array("q", [0]), []

    def add(self, ring, tag):
        for lon, lat in ring:
            self.pts.append(lon)
            self.pts.append(lat)
        self.at.append(len(self.pts) // 2)
        self.tag.append(tag)

    def done(self):
        return np.frombuffer(self.pts, dtype="f8").reshape(-1, 2), np.frombuffer(self.at, dtype="i8"), self.tag


def metres(tags):
    for key, times in (("height", 1.0), ("building:height", 1.0), ("building:levels", 3.2)):
        m = re.match(r"\s*(\d+(?:\.\d+)?)", tags.get(key) or "")
        if m and 0 < float(m[1]) * times < 330:
            return max(2.5, float(m[1]) * times)
    return 0.0


def read(src: Path):
    import osmium
    built, roads, land, coast, bounds = Shapes(), Shapes(), Shapes(), [], Shapes()
    houses, places = [], []
    keys = osmium.filter.KeyFilter("building", "highway", "natural", "landuse", "leisure", "aeroway", "amenity", "waterway", "place", "addr:housenumber", "boundary")
    for o in osmium.FileProcessor(str(src / "osm.pbf")).with_locations().with_areas().with_filter(keys):
        t = o.tags
        if o.is_node():
            if t.get("place") and t.get("name"):
                places.append((t.get("name:he") or t["name"], t.get("name:en") or "", t["place"], int(re.sub(r"\D", "", t.get("population") or "") or 0), o.lon, o.lat))
            if t.get("addr:housenumber"):
                houses.append((t.get("addr:street") or "", t["addr:housenumber"], t.get("addr:city") or "", o.lon, o.lat))
            continue
        try:
            if o.is_way():
                if t.get("natural") == "coastline":
                    coast.append([(n.lon, n.lat) for n in o.nodes])
                elif t.get("highway") in ROADS and t.get("area") != "yes":
                    roads.add([(n.lon, n.lat) for n in o.nodes], (ROADS[t["highway"]], t.get("name:he") or t.get("name") or "", t.get("name:en") or "", bool(t.get("tunnel"))))
            elif o.is_area():
                if t.get("building") and t["building"] != "no":
                    ring = [(n.lon, n.lat) for n in next(iter(o.outer_rings()))]
                    built.add(ring, metres(t))
                    if t.get("addr:housenumber"):
                        houses.append((t.get("addr:street") or "", t["addr:housenumber"], t.get("addr:city") or "", sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)))
                elif t.get("boundary") == "administrative" and t.get("admin_level") == "8" and t.get("name"):
                    for r in o.outer_rings():
                        bounds.add([(n.lon, n.lat) for n in r], (t.get("name:he") or t["name"], t.get("name:en") or ""))
                else:
                    for key, of in KIND:
                        if t.get(key) in of:
                            for r in o.outer_rings():
                                land.add([(n.lon, n.lat) for n in r], of[t[key]])
                            break
        except (osmium.InvalidLocationError, StopIteration):
            continue
    say("osm:", len(built.tag), "buildings,", sum(1 for h in built.tag if h), "with a height,", len(roads.tag), "roads,", len(land.tag), "areas,", len(houses), "house numbers,", len(places), "places,", len(bounds.tag), "towns")

    # what nobody drew: a footprint off a satellite picture counts only where no drawn building stands
    cell = 8e-5
    seen = set()
    pts, at, _ = built.done()
    for i in range(len(at) - 1):
        r = np.floor(pts[at[i]:at[i + 1]] / cell).astype(int)
        (a, b), (c, d) = r.min(0), r.max(0)
        seen.update((x << 24) + y for x in range(a, min(c, a + 60) + 1) for y in range(b, min(d, b + 60) + 1))
    drawn, more = len(built.tag), 0
    del pts, at
    extra = Shapes()
    for f in sorted(src.glob("ms_*.gz")):
        with gzip.open(f, "rt") as lines:
            for line in lines:
                ring = json.loads(line)["geometry"]["coordinates"][0]
                x, y = sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)
                if (math.floor(x / cell) << 24) + math.floor(y / cell) not in seen:
                    extra.add(ring, 0.0)
                    more += 1
    say("satellite footprints added:", more, "to", drawn)
    with open(src / "read.pickle", "wb") as f:
        pickle.dump({"built": built.done(), "extra": extra.done(), "roads": roads.done(), "land": land.done(), "bounds": bounds.done(), "coast": coast, "houses": houses, "places": places}, f, protocol=5)


def shores(coast):
    """The sea as rings: the long shore closed over the west, the gulf of Eilat closed over the south."""
    parts = [list(c) for c in coast]
    ends = {tuple(p[0]): i for i, p in enumerate(parts)}
    used, chains = set(), []
    starts = set(ends) - {tuple(p[-1]) for p in parts}
    for s in [*starts, *ends]:
        i, line = ends[s], []
        while i is not None and i not in used:
            used.add(i)
            line += parts[i][1 if line else 0:]
            i = ends.get(tuple(line[-1]))
        if len(line) > 1:
            chains.append(line)
    out = []
    for c in chains:
        if c[0] == c[-1]:
            continue                                       # an islet or a quay: too small to be a sea
        a, b = c[0], c[-1]
        if max(p[1] for p in c) < 30:
            out.append([*c, (b[0], 29), (a[0], 29)] if abs(a[1] - b[1]) < 0.5 else c)
        else:
            out.append([*c, (33, b[1]), (33, a[1])])
    say("shores:", [(len(c), round(c[0][1], 2), round(c[-1][1], 2)) for c in out if len(c) > 200])
    return out


# ── 2. heights of the ground ──
class Relief:
    """Copernicus' tiles as one sheet, read between its points."""

    def __init__(self, src: Path):
        import tifffile
        self.w, self.n = 34, 34
        self.a = np.zeros((5 * 3600, 2 * 3600), "i2")
        for f in src.glob("dem_*.tif"):
            la, lo = map(int, f.stem.split("_")[1:])
            t = tifffile.imread(f)
            assert t.shape == (3600, 3600), (f, t.shape)
            self.a[(self.n - la - 1) * 3600:(self.n - la) * 3600, (lo - self.w) * 3600:(lo - self.w + 1) * 3600] = np.clip(np.round(t * 10), -4500, 30000)

    def at(self, lon, lat):
        u, v = np.clip((np.asarray(lon) - self.w) * 3600, 0, 7198.99), np.clip((self.n - np.asarray(lat)) * 3600, 0, 17998.99)
        i, j = u.astype(int), v.astype(int)
        f, g = u - i, v - j
        a = self.a
        return (a[j, i] * (1 - f) + a[j, i + 1] * f) * (1 - g) + (a[j + 1, i] * (1 - f) + a[j + 1, i + 1] * f) * g

    def grid(self, x, y, z, n):
        """n x n heights over a tile, its two edges included; each the mean of what lies around it, so a roof is not a hill."""
        k = max(1, min(6, round((360 / (1 << z)) / (n - 1) * 3600 / 1.0)))
        s = (np.arange(n)[:, None] + (np.arange(k) - (k - 1) / 2)[None, :] / k).reshape(-1) / (n - 1)
        lon, _ = lonlat(x + s, 0.0, z)
        _, lat = lonlat(0.0, y + s, z)
        g = self.at(*np.meshgrid(lon, lat))
        return g.reshape(n, k, n, k).mean((1, 3))


# ── 3. what stands on it ──
def clip(p, lo, hi):
    """A ring cut to a square (Sutherland-Hodgman)."""
    for ax in (0, 1):
        for side, edge in ((1, lo), (-1, hi)):
            out, n = [], len(p)
            for i in range(n):
                a, b = p[i], p[(i + 1) % n]
                ia, ib = (a[ax] - edge) * side >= 0, (b[ax] - edge) * side >= 0
                if ia:
                    out.append(a)
                if ia != ib:
                    t = (edge - a[ax]) / (b[ax] - a[ax])
                    out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            p = out
            if len(p) < 3:
                return []
    return p


def thin(p, by):
    """A line without the points nobody would miss (Douglas-Peucker)."""
    if len(p) < 3:
        return p
    keep, stack = np.zeros(len(p), bool), [(0, len(p) - 1)]
    keep[0] = keep[-1] = True
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        d = p[b] - p[a]
        L = math.hypot(*d)
        q = p[a + 1:b] - p[a]
        off = np.abs(q[:, 0] * d[1] - q[:, 1] * d[0]) / L if L else np.hypot(q[:, 0], q[:, 1])
        k = int(off.argmax())
        if off[k] > by:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return p[keep]


def spread(shapes, z, margin=0.0):
    """tile → the numbers of the shapes whose box touches it."""
    pts, at, _ = shapes
    x, y = tile_of(pts[:, 0], pts[:, 1], z)
    of = defaultdict(list)
    lo = [np.floor(np.minimum.reduceat(v, at[:-1]) - margin).astype(int) for v in (x, y)]
    hi = [np.floor(np.maximum.reduceat(v, at[:-1]) + margin).astype(int) for v in (x, y)]
    for i in range(len(at) - 1):
        for tx in range(lo[0][i], hi[0][i] + 1):
            for ty in range(lo[1][i], hi[1][i] + 1):
                of[tx, ty].append(i)
    return x, y, of


def guessed(relief, size, high, lon, lat):
    """How high a building nobody measured is: a line through those that were, tried on a tenth it never saw."""
    a = relief.a

    def slide(f, m, r):
        for ax in (0, 1):
            o = m.copy()
            for k in range(1, r + 1):
                o = f(f(o, np.roll(m, k, ax)), np.roll(m, -k, ax))
            m = o
        return m

    def look(m):
        j, i = np.clip(((relief.n - lat) * 3600).round().astype(int), 1, m.shape[0] - 2), np.clip(((lon - relief.w) * 3600).round().astype(int), 1, m.shape[1] - 2)
        return sum(m[j + s, i + t].astype(float) for s in (-1, 0, 1) for t in (-1, 0, 1)) / 90
    near, wide = look(a - slide(np.maximum, slide(np.minimum, a, 2), 2)), look(a - slide(np.maximum, slide(np.minimum, a, 5), 5))
    ok, cell = high > 0, 0.0025
    held = np.random.default_rng(5).random(len(high)) < 0.1        # these are asked, never taught
    taught = ok & ~held
    u, v = np.floor(lon / cell).astype(int), np.floor(lat / cell).astype(int)
    key = u * 100000 + v
    order = np.argsort(key)
    at, first, n = np.unique(key[order], return_index=True, return_counts=True)
    total, many = (np.add.reduceat(np.where(taught, w, 0.0)[order], first) for w in (np.log(np.maximum(high, 1)), np.ones(len(high))))
    T, N = np.zeros(len(high)), np.zeros(len(high))
    crowd = np.zeros(len(high))
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            k = np.searchsorted(at, (u + i) * 100000 + v + j)
            k[k == len(at)] = 0
            hit = at[k] == (u + i) * 100000 + v + j
            T, N, crowd = T + total[k] * hit, N + many[k] * hit, crowd + n[k] * hit
    own = np.where(taught, np.log(np.maximum(high, 1)), 0.0)          # nobody is his own neighbour
    T, N = T - own, N - taught
    s, c = np.log(np.maximum(size, 10)), np.log(np.maximum(crowd, 1))
    base = [np.ones(len(high)), s, s * s, np.sqrt(np.clip(near, 0, 80)), np.sqrt(np.clip(wide, 0, 80)), np.sqrt(np.clip(near, 0, 80)) * s, c]
    some = N >= 4
    out = np.zeros(len(high))
    for who, X in ((~some, np.stack(base, 1)), (some, np.stack([*base, T / np.maximum(N, 1), T / np.maximum(N, 1) * s, np.log1p(N)], 1))):
        w = who & taught
        if w.sum() < 500:
            out[who] = 6.0
            continue
        by, *_ = np.linalg.lstsq(X[w], np.log(high[w]), rcond=None)
        out[who] = np.exp(X[who] @ by)
    out = np.clip(out, 2.8, 90)
    for name, w in (("with known neighbours", some), ("with none", ~some)):
        w = w & ok & held
        if w.any():
            e = np.abs(out[w] - high[w])
            say(f"height {name}: tried on {w.sum()}, half are within {np.median(e):.1f} m, nine in ten within {np.percentile(e, 90):.1f} m; always saying {np.median(high[ok]):.0f} m: {np.median(np.abs(high[w] - np.median(high[ok]))):.1f} m")
    return out


def town(src: Path, db):
    d = pickle.load(open(src / "read.pickle", "rb"))
    # every building: its place in its tile, its height
    rows, known, all_ = defaultdict(list), Counter(), []
    survey = {}
    if (src / "survey.json").exists():
        for e in json.loads((src / "survey.json").read_text())["elements"]:
            g = [p for p in e.get("geometry") or [] if p]
            h = metres(e.get("tags") or {})
            if len(g) > 2 and h:
                survey[round(sum(p["lon"] for p in g) / len(g) / 1.2e-4), round(sum(p["lat"] for p in g) / len(g) / 1.2e-4)] = h
        say("surveyed heights:", len(survey))
    for name in ("built", "extra"):
        pts, at, tag = d[name]
        x, y = tile_of(pts[:, 0], pts[:, 1], TOWN)
        n = np.diff(at)
        cx, cy = np.add.reduceat(x, at[:-1]) / n, np.add.reduceat(y, at[:-1]) / n
        lon, lat = np.add.reduceat(pts[:, 0], at[:-1]) / n, np.add.reduceat(pts[:, 1], at[:-1]) / n
        for i in range(len(tag)):
            tx, ty = int(cx[i]), int(cy[i])
            p = np.stack([(x[at[i]:at[i + 1]] - tx) * EXTENT, (y[at[i]:at[i + 1]] - ty) * EXTENT], 1)
            if len(p) > 7:
                p = thin(p, 2.4)                           # half a metre
            q = np.round(p[:-1] if (p[0] == p[-1]).all() else p).astype(int)
            size = 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1))) * 0.0634 * (math.cos(math.radians(lat[i])) / 0.8526) ** 2
            if len(q) < 3 or size < 14 or np.abs(q).max() > 32000:
                continue
            h, a, b = tag[i], round(lon[i] / 1.2e-4), round(lat[i] / 1.2e-4)
            for k in ((a + s, b + t) for s in (0, -1, 1) for t in (0, -1, 1)) if survey else ():
                if k in survey:
                    h = survey[k]
                    break
            known[bool(h)] += 1
            all_.append((tx, ty, size, h, lon[i], lat[i], q))
    size, high, lon, lat = (np.array([r[k] for r in all_]) for k in (2, 3, 4, 5))
    guess = guessed(Relief(src), size, high, lon, lat)
    for (tx, ty, a, h, _, _, q), g in zip(all_, guess):
        rows[tx, ty].append((a, h or -g, q))
    del all_
    say("buildings:", sum(map(len, rows.values())), "in", len(rows), "tiles; height known of", known[True], "estimated of", known[False])

    rx, ry, on = spread(d["roads"], TOWN, 0.01)
    shore = Shapes()
    for ring in shores(d["coast"]):
        shore.add(ring, "sea")
    seas, land = shore.done(), d["land"]
    ax, ay, under = spread(land, TOWN, 0.0)
    sx, sy = tile_of(seas[0][:, 0], seas[0][:, 1], TOWN)
    order = {"sea": 0, "built": 1, "farm": 2, "rock": 3, "works": 4, "wood": 5, "sand": 6, "park": 7, "square": 8, "water": 9}
    X, Y = span(TOWN)
    out, size = [], 0
    keys = sorted({k for k in (*rows, *on, *under) if k[0] in X and k[1] in Y})
    for done, (tx, ty) in enumerate(keys):
        if done % 500 == 0:
            say("town", done, "of", len(keys))
        B = sorted(rows.get((tx, ty), ()), key=lambda r: -r[0] * abs(r[1]))       # the largest first: a slow phone draws the head of the list
        R, A = [], []
        for i in on.get((tx, ty), ()):
            a, b = d["roads"][1][i:i + 2]
            cls, _, _, tunnel = d["roads"][2][i]
            if tunnel:
                continue
            p = np.stack([(rx[a:b] - tx) * EXTENT, (ry[a:b] - ty) * EXTENT], 1)
            p = thin(p, 3)
            near = np.nonzero((np.maximum(p[:-1], p[1:]) > -200).all(1) & (np.minimum(p[:-1], p[1:]) < EXTENT + 200).all(1))[0]
            for run in np.split(near, np.nonzero(np.diff(near) > 1)[0] + 1) if len(near) else ():
                R.append((cls, np.clip(np.round(p[run[0]:run[-1] + 2]), -32000, 32000).astype(int)))
        for i in range(len(seas[2])):
            a, b = seas[1][i:i + 2]
            c = clip([*zip((sx[a:b] - tx) * EXTENT, (sy[a:b] - ty) * EXTENT)], -160, EXTENT + 160) if sx[a:b].min() < tx + 1.02 and sx[a:b].max() > tx - 0.02 and sy[a:b].min() < ty + 1.02 and sy[a:b].max() > ty - 0.02 else ()
            if len(c) > 2:
                A.append(("sea", np.round(thin(np.array(c), 3)).astype(int)))
        for i in under.get((tx, ty), ()):
            a, b = land[1][i:i + 2]
            c = clip([*zip((ax[a:b] - tx) * EXTENT, (ay[a:b] - ty) * EXTENT)], -160, EXTENT + 160)
            if len(c) > 2:
                c = np.round(thin(np.array(c), 5)).astype(int)
                if len(c) > 2:
                    A.append((land[2][i], c))
        A.sort(key=lambda r: order[r[0]])
        R.sort(key=lambda r: -r[0])
        i2 = lambda v: np.array(v, "<i2").tobytes()          # noqa: E731
        body = np.array([len(B), sum(len(b[2]) for b in B), len(R), sum(len(r[1]) for r in R), len(A), sum(len(a[1]) for a in A)], "<u4").tobytes()
        for heads, ns, ps in (([round(b[1] * 10) for b in B], [len(b[2]) for b in B], [b[2] for b in B]), ([r[0] for r in R], [len(r[1]) for r in R], [r[1] for r in R]),
                              ([LAND[a[0]] for a in A], [len(a[1]) for a in A], [a[1] for a in A])):
            body += i2(heads) + i2(ns) + (np.concatenate(ps).astype("<i2").tobytes() if ps else b"")
        z = gzip.compress(body, 7, mtime=0)
        size += len(z)
        out.append(("town", TOWN, tx, ty, z))
    db.executemany("INSERT OR REPLACE INTO tile VALUES (?,?,?,?,?)", out)
    db.commit()
    say("town:", len(out), "tiles,", round(size / 1e6, 1), "MB, the heaviest", round(max(len(r[4]) for r in out) / 1e3), "KB")


# ── 4. the ground from above ──
G = {}


def picture(key):
    x, y = key
    r, d, (ax, ay, under), (rx, ry, on), (seas, sx, sy) = G["relief"], G["d"], G["under"], G["on"], G["sea"]
    S = 1024
    s = (np.arange(S) + 0.5) / S
    lon, _ = lonlat(x + s, 0.0, GROUND)
    _, lat = lonlat(0.0, y + s, GROUND)
    h = r.at(*np.meshgrid(lon, lat)) / 10
    # the bare land: green where it rains, straw in the middle, sand and rock in the south and down in the rift
    wet = np.clip((lat[:, None] - 31.0) / 1.9, 0, 1) * np.clip(1 + h / 900, 0.15, 1.25)
    stops = np.array([(206, 182, 142), (196, 186, 140), (150, 158, 104)], float)
    base = np.where(wet[..., None] < 0.5, stops[0] + (stops[1] - stops[0]) * (wet[..., None] * 2), stops[1] + (stops[2] - stops[1]) * (np.clip(wet[..., None], 0.5, 1) * 2 - 1))
    if lat.max() > 33.12:                                 # north of the extract nobody drew the shore: where the ground is at the sea's own height, it is the sea
        base[(np.abs(h) < 0.05) & (lat[:, None] > 33.12) & (lon[None, :] < 35.45)] = PAINT["sea"]
    img = Image.fromarray(np.clip(base, 0, 255).astype("u1"))
    dr = ImageDraw.Draw(img)
    for i in range(len(seas[2])):
        a, b = seas[1][i:i + 2]
        if sx[a:b].min() < x + 1 and sx[a:b].max() > x and sy[a:b].min() < y + 1 and sy[a:b].max() > y:
            c = clip([*zip((sx[a:b] - x) * S, (sy[a:b] - y) * S)], -20, S + 20)
            if len(c) > 2:
                dr.polygon(c, fill=PAINT["sea"])
    order = {"built": 1, "farm": 0, "rock": 0, "works": 2, "wood": 3, "sand": 4, "park": 5, "square": 6, "water": 7}
    for i in sorted(under.get(key, ()), key=lambda i: order[d["land"][2][i]]):
        a, b = d["land"][1][i:i + 2]
        c = [*zip((ax[a:b] - x) * S, (ay[a:b] - y) * S)]
        if len(c) > 2 and (np.ptp(ax[a:b]) + np.ptp(ay[a:b])) * S > 3:
            dr.polygon(c, fill=PAINT[d["land"][2][i]])
    for wide, tone, most in ((6, (120, 116, 112), 1), (4, (134, 129, 122), 2), (2, (150, 144, 136), 3)):
        for i in on.get(key, ()):
            if d["roads"][2][i][0] <= most and (d["roads"][2][i][0] == most or most == 1):
                a, b = d["roads"][1][i:i + 2]
                dr.line([*zip((rx[a:b] - x) * S, (ry[a:b] - y) * S)], fill=tone, width=wide)
    px = 40075016 * math.cos(math.radians(float(lat.mean()))) / (1 << GROUND) / S
    gy, gx = np.gradient(h, px)
    shade = np.clip((0.55 * 1 + (gx * 0.62 + gy * 0.55) * 1.5 + 0.3) / 0.85, 0.52, 1.32)          # the sun from the north-west, as maps have it
    a = np.asarray(img, float) * (0.35 + 0.65 * shade)[..., None]
    edge = np.clip(np.minimum(np.minimum(lon - WEST, EAST - lon)[None, :], np.minimum(lat - SOUTH, NORTH - lat)[:, None]) / 0.07, 0, 1)[..., None]
    a = a * edge + np.array(HAZE, float) * (1 - edge)
    img = Image.fromarray(np.clip(a, 0, 255).astype("u1")).resize((512, 512), Image.LANCZOS)
    return key, np.asarray(img)


def webp(a):
    import io
    b = io.BytesIO()
    Image.fromarray(a).save(b, "WEBP", quality=72, method=5)
    return b.getvalue()


def ground(src: Path, db):
    d = pickle.load(open(src / "read.pickle", "rb"))
    shore = Shapes()
    for ring in shores(d["coast"]):
        shore.add(ring, "sea")
    seas = shore.done()
    big = [i for i, t in enumerate(d["roads"][2]) if t[0] <= 3]
    pts, at, tag = d["roads"]
    fewer = Shapes()
    for i in big:
        fewer.add(pts[at[i]:at[i + 1]], tag[i])
    d["roads"] = fewer.done()
    G.update(relief=Relief(src), d=d, under=spread(d["land"], GROUND), on=spread(d["roads"], GROUND, 0.01), sea=(seas, *tile_of(seas[0][:, 0], seas[0][:, 1], GROUND)))
    say("relief is in; lowest", G["relief"].a.min() / 10, "highest", G["relief"].a.max() / 10)
    X, Y = span(LOW)
    keys = [(x, y) for x in range(X[0] << GROUND - LOW, X[-1] + 1 << GROUND - LOW) for y in range(Y[0] << GROUND - LOW, Y[-1] + 1 << GROUND - LOW)]
    A, B = span(GROUND)
    inside = [k for k in keys if k[0] in A and k[1] in B]
    now, size = {}, 0
    with Pool(3) as pool:
        for i, (k, a) in enumerate(pool.imap_unordered(picture, inside, chunksize=4)):
            now[k] = a
            if i % 200 == 0:
                say("ground", i, "of", len(inside))
    for z in range(GROUND, LOW - 1, -1):
        rows = [("ground", z, *k, webp(a)) for k, a in now.items()]
        size += sum(len(r[4]) for r in rows)
        db.executemany("INSERT OR REPLACE INTO tile VALUES (?,?,?,?,?)", rows)
        up = {}
        for (x, y), a in now.items():
            t = up.setdefault((x // 2, y // 2), np.full((1024, 1024, 3), HAZE, "u1"))
            t[(y % 2) * 512:(y % 2) * 512 + 512, (x % 2) * 512:(x % 2) * 512 + 512] = a
        now = {k: np.asarray(Image.fromarray(a).resize((512, 512), Image.LANCZOS)) for k, a in up.items()}
    say("ground:", round(size / 1e6, 1), "MB")
    size = 0
    for z in range(LOW, GROUND + 2):
        X, Y = span(z)
        rows = []
        for x in X:
            for y in Y:
                g = np.round(G["relief"].grid(x, y, z, 65)).astype("<i2")
                g[:, 1:] -= g[:, :-1].copy()
                rows.append(("dem", z, int(x), int(y), gzip.compress(g.tobytes(), 9, mtime=0)))
        size += sum(len(r[4]) for r in rows)
        db.executemany("INSERT OR REPLACE INTO tile VALUES (?,?,?,?,?)", rows)
    db.commit()
    say("dem:", round(size / 1e6, 1), "MB")


# ── 5. the names ──
def names(src: Path, db):
    d = pickle.load(open(src / "read.pickle", "rb"))
    # which town is it: the municipality's border, and where there is none the nearest named place
    px = 1e-3
    W, H = int((EAST - WEST) / px), int((NORTH - SOUTH) / px)
    sheet = Image.new("I", (W, H), 0)
    dr = ImageDraw.Draw(sheet)
    pts, at, tag = d["bounds"]
    towns = [("", "")]
    for i in sorted(range(len(tag)), key=lambda i: -np.ptp(pts[at[i]:at[i + 1], 0])):
        if "מועצה אזורית" in tag[i][0]:
            continue
        towns.append(tag[i])
        dr.polygon([((a - WEST) / px, (NORTH - b) / px) for a, b in pts[at[i]:at[i + 1]]], fill=len(towns) - 1)
    border = np.asarray(sheet)
    kinds = {"city": 5, "town": 4, "village": 3, "suburb": 2, "neighbourhood": 1, "quarter": 2, "hamlet": 2, "kibbutz": 3, "moshav": 3, "locality": 0, "isolated_dwelling": 0}
    live = [p for p in d["places"] if kinds.get(p[2], 0) >= 3 or p[2] == "hamlet"]
    grid = defaultdict(list)
    for p in live:
        grid[round(p[4] / 0.03), round(p[5] / 0.03)].append(p)

    def where(lon, lat):
        u, v = int((lon - WEST) / px), int((NORTH - lat) / px)
        t = towns[border[v, u]] if 0 <= u < W and 0 <= v < H else ("", "")
        if t[0]:
            return t
        a, b = round(lon / 0.03), round(lat / 0.03)
        near = [p for i in (-1, 0, 1) for j in (-1, 0, 1) for p in grid.get((a + i, b + j), ())]
        best = min(near, key=lambda p: math.hypot((p[4] - lon) * 0.85, p[5] - lat), default=None)
        return (best[0], best[1]) if best else ("", "")

    streets, pts, at = {}, d["roads"][0], d["roads"][1]
    for i, (cls, name, en, _) in enumerate(d["roads"][2]):
        if not name or cls > 7:
            continue
        p = pts[at[i]:at[i + 1]]
        m = p[len(p) // 2]
        t = where(*m)
        s = streets.setdefault((plain(name), t[0]), {"name": name, "en": en, "town": t, "at": [], "house": {}})
        s["en"] = s["en"] or en
        s["at"].append((len(p), m[0], m[1]))
    lone = 0
    for street, number, _, lon, lat in d["houses"]:
        n = re.match(r"\s*(\d+)\s*([א-תA-Za-z]?)", number)
        if not n or not street:
            lone += 1
            continue
        t = where(lon, lat)
        s = streets.setdefault((plain(street), t[0]), {"name": street, "en": "", "town": t, "at": [], "house": {}})
        s["house"].setdefault(n[1] + n[2], (lon, lat))
    db.executescript("""DROP TABLE IF EXISTS street; DROP TABLE IF EXISTS house; DROP TABLE IF EXISTS place; DROP TABLE IF EXISTS look;
        CREATE TABLE street (id INTEGER PRIMARY KEY, name TEXT, en TEXT, town TEXT, town_en TEXT, lon REAL, lat REAL, houses INTEGER);
        CREATE TABLE house (street INTEGER, number TEXT, n INTEGER, lon REAL, lat REAL, PRIMARY KEY (street, number)) WITHOUT ROWID;
        CREATE INDEX house_at ON house (lat, lon);
        CREATE TABLE place (id INTEGER PRIMARY KEY, name TEXT, en TEXT, town TEXT, town_en TEXT, kind INTEGER, people INTEGER, lon REAL, lat REAL);
        CREATE VIRTUAL TABLE look USING fts5(words, kind UNINDEXED, id UNINDEXED, weight UNINDEXED, tokenize="unicode61 remove_diacritics 2", prefix='1 2 3');""")
    size = {plain(p[0]): p[3] for p in live}
    for k, ((_, town_), s) in enumerate(sorted(streets.items()), 1):
        if s["at"]:
            mx, my = np.average([a[1] for a in s["at"]], weights=[a[0] for a in s["at"]]), np.average([a[2] for a in s["at"]], weights=[a[0] for a in s["at"]])
            _, lon, lat = min(s["at"], key=lambda a: math.hypot((a[1] - mx) * 0.85, a[2] - my))
        else:
            lon, lat = next(iter(s["house"].values()))
        db.execute("INSERT INTO street VALUES (?,?,?,?,?,?,?,?)", (k, s["name"], s["en"], s["town"][0], s["town"][1], round(lon, 6), round(lat, 6), len(s["house"])))
        db.executemany("INSERT INTO house VALUES (?,?,?,?,?)", [(k, n, int(re.match(r"\d+", n)[0]), round(a, 6), round(b, 6)) for n, (a, b) in s["house"].items()])
        db.execute("INSERT INTO look VALUES (?,?,?,?)", (" ".join((plain(s["name"]), plain(s["town"][0]), plain(s["en"]), plain(s["town"][1]))), "street", k, size.get(plain(town_), 0)))
    n = 0
    for name, en, kind, people, lon, lat in d["places"]:
        k = kinds.get(kind, 0)
        k = 4 if k == 5 and 0 < people < 20000 else k              # called a city, and hardly anybody lives there
        if not k or not (WEST < lon < EAST and SOUTH < lat < NORTH):
            continue
        n += 1
        t = where(lon, lat) if k < 3 else ("", "")                             # a neighbourhood says whose it is
        t = t if plain(t[0]) != plain(name) else ("", "")
        db.execute("INSERT INTO place VALUES (?,?,?,?,?,?,?,?,?)", (n, name, en, *t, k, people, round(lon, 5), round(lat, 5)))
        db.execute("INSERT INTO look VALUES (?,?,?,?)", (" ".join(map(plain, (name, t[0], en, t[1]))), "place", n, people + k * 1000))
    db.commit()
    say("names:", len(streets), "streets,", sum(len(s["house"]) for s in streets.values()), "house numbers,", n, "places;", lone, "numbers with no street left out")


def main(src: str, out: str, *stages) -> None:
    src = Path(src)
    db = sqlite3.connect(out)
    db.execute("CREATE TABLE IF NOT EXISTS tile (layer TEXT, z INTEGER, x INTEGER, y INTEGER, body BLOB, PRIMARY KEY (layer, z, x, y)) WITHOUT ROWID")
    db.execute("CREATE TABLE IF NOT EXISTS about (name TEXT PRIMARY KEY, value TEXT)")
    want = stages or ("read", "town", "ground", "names")
    if "read" in want:
        read(src)
    for name, do in (("town", town), ("ground", ground), ("names", names)):
        if name in want:
            do(src, db)
    about = {"box": [WEST, SOUTH, EAST, NORTH], "zooms": {"ground": [LOW, GROUND], "dem": [LOW, GROUND + 1], "town": [TOWN, TOWN]}, "extent": EXTENT,
             "from": ["© OpenStreetMap contributors (ODbL)", "Microsoft Building Footprints (ODbL)", "Copernicus GLO-30 © DLR / Airbus, ESA"], "made": time.strftime("%Y-%m-%d")}
    db.executemany("INSERT OR REPLACE INTO about VALUES (?,?)", [(k, json.dumps(v)) for k, v in about.items()])
    db.commit()
    db.execute("VACUUM")
    db.close()
    say("done", round(Path(out).stat().st_size / 1e6, 1), "MB", zlib.crc32(Path(out).read_bytes()))


if __name__ == "__main__":
    main(*sys.argv[1:])
