"""bake_city.py — the real city under Sky City, as two small files the page loads.

    python3 bake_city.py <survey.json> <buildings.json> <ground.json> <out dir>

`survey.json` is the Tel Aviv municipality's own building layer (gisn.tel-aviv.gov.il, IView2, layer 513: every footprint
with the height it was measured at) written as an Overpass answer; `buildings.json` and `ground.json` are Overpass
answers (`out tags geom`) for one box. The survey wins; OpenStreetMap fills only where the survey has nothing — the
towns around Tel Aviv. Out come `city.bin` — one building a row, the largest first, six int16: the middle east/south of
ANCHOR, width, depth and height in fifths of a metre, the angle in 1/10000 rad — and `ground.webp`, the ground from
above: sea, beach, parks and streets. The page names both sources (OpenStreetMap's data is ODbL).
"""
import json
import math
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ANCHOR = (32.0775, 34.7785)             # Sky City stands above this point of Tel Aviv, always
SIDE, HALF = 2048, 3600.0               # the picture's side in pixels, and half of it in metres
FLOOR, UNTAGGED, TALLEST = 3.2, 11.0, 245.0    # a storey, a building nobody measured, and the highest there really is
NEAR = 15.0                             # two sources that say a building this close, in metres, say the same one
SEA, LAND, SAND, PARK = (38, 92, 118), (188, 178, 160), (226, 206, 164), (112, 134, 84)
ROADS = {"motorway": (16, (92, 92, 96)), "trunk": (15, (96, 96, 100)), "primary": (13, (104, 103, 105)),
         "secondary": (11, (110, 109, 110)), "tertiary": (9, (118, 116, 115)), "residential": (6, (132, 129, 125))}


def metres(p: dict) -> tuple[float, float]:
    return ((p["lon"] - ANCHOR[1]) * 111320 * math.cos(math.radians(ANCHOR[0])), (ANCHOR[0] - p["lat"]) * 110900)


def height(tags: dict) -> float:
    for key, times in (("height", 1.0), ("building:levels", FLOOR)):
        try:
            high = float(str(tags[key]).split()[0].replace("m", "")) * times
            if high > 0:
                return max(3.0, min(TALLEST, high))
        except (KeyError, ValueError, IndexError):
            continue
    return UNTAGGED


def box(points: list) -> tuple | None:
    """The rectangle around a footprint, turned as its longest wall is."""
    ax, az, bx, bz = max(((*a, *b) for a, b in zip(points, points[1:])), key=lambda e: math.hypot(e[2] - e[0], e[3] - e[1]))
    turn = math.atan2(bz - az, bx - ax)
    c, s = math.cos(turn), math.sin(turn)
    us, vs = [x * c + z * s for x, z in points], [-x * s + z * c for x, z in points]
    w, d, u, v = max(us) - min(us), max(vs) - min(vs), (max(us) + min(us)) / 2, (max(vs) + min(vs)) / 2
    area = abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(points, points[1:]))) / 2
    if area < 55 or w > 400:
        return None
    fill = math.sqrt(max(0.45, min(1.0, area / max(1.0, w * d))))     # an L or a court takes its own area, not its box's
    return u * c - v * s, u * s + v * c, w * fill, d * fill, turn


def chain(ways: list) -> list:
    """The coast's pieces, tied end to end; the longest line is the shore."""
    parts = [list(w) for w in ways]
    joined = True
    while joined:
        joined = False
        for i, a in enumerate(parts):
            for j, b in enumerate(parts):
                if i != j and a[-1] == b[0]:
                    parts[i] = a + b[1:]
                    del parts[j]
                    joined = True
                    break
            if joined:
                break
    return max(parts, key=lambda p: math.dist(p[0], p[-1]))


def main(survey: str, buildings: str, ground: str, out: str) -> None:
    rows, seen, counts = [], set(), []
    for source in (survey, buildings):
        before, taken = len(rows), set()
        for e in json.loads(Path(source).read_text())["elements"]:
            pts = [metres(p) for p in e.get("geometry") or [] if p]
            got = box(pts) if len(pts) > 3 else None
            if not got or max(abs(got[0]), abs(got[1])) >= HALF:
                continue
            x, z, w, d, turn = got
            cell = (round(x / NEAR), round(z / NEAR))
            if any((cell[0] + i, cell[1] + j) in seen for i in (-1, 0, 1) for j in (-1, 0, 1)):
                continue
            taken.add(cell)
            rows.append((x * 5, z * 5, w * 5, d * 5, height(e.get("tags") or {}) * 5, turn * 10000))
        seen |= taken
        counts.append(len(rows) - before)
    rows.sort(key=lambda r: -r[2] * r[3] * r[4])
    Path(out, "city.bin").write_bytes(b"".join(struct.pack("<6h", *(max(-32767, min(32767, round(v))) for v in r)) for r in rows))

    big = SIDE * 2
    px = lambda p: ((p[0] + HALF) / (2 * HALF) * big, (p[1] + HALF) / (2 * HALF) * big)          # noqa: E731
    img = Image.new("RGB", (big, big), LAND)
    d = ImageDraw.Draw(img)
    els = [(e.get("tags") or {}, [px(metres(p)) for p in e["geometry"] if p]) for e in json.loads(Path(ground).read_text())["elements"] if e.get("geometry")]
    shore = chain([p for t, p in els if t.get("natural") == "coastline"])
    if shore[0][1] < shore[-1][1]:
        shore.reverse()                                                    # from the south up to the north
    d.polygon([(-9, big + 9), (shore[0][0], big + 9), *shore, (shore[-1][0], -9), (-9, -9)], fill=SEA)
    for want, colour in (("park", PARK), ("beach", SAND), ("water", SEA)):
        for t, p in els:
            if want in (t.get("leisure") or "", t.get("natural") or "") or (want == "park" and t.get("leisure") == "garden"):
                if len(p) > 2 and p[0] == p[-1]:
                    d.polygon(p, fill=colour)
    for kind in reversed(ROADS):
        wide, colour = ROADS[kind]
        for t, p in els:
            if t.get("highway") == kind and len(p) > 1:
                d.line(p, fill=colour, width=max(2, round(wide * big / (2 * HALF))), joint="curve")
    img.resize((SIDE, SIDE), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.4)).save(Path(out, "ground.webp"), quality=80)
    print(f"{len(rows)} buildings ({counts[0]} surveyed, {counts[1]} from OpenStreetMap), {sum(1 for r in rows if r[4] != UNTAGGED * 5)} with a known height, highest {max(r[4] for r in rows) / 5:.0f} m")


if __name__ == "__main__":
    main(*sys.argv[1:5])
