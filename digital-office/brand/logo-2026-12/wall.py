#!/usr/bin/env python3
"""wall.py — the logo wall behind the sign-in card, redrawn with the new mark (DGO-2994, after DGO-1501).

The owner chose the wall (2026-09-25 17:58, DGO-1501): a hundred versions of the mark, 10 x 10, each tile either a
dark box with the mark cut out of it («pos») or a dark ground with a light box and a dark mark («neg»). The switch
(msgs 3818, 3829: «כל מקום שיש את הלוגו») keeps that wall and changes what stands on it:
  * the glyph is the new mark, drawn from logo.py's numbers (measure.json), never typed in;
  * each tile keeps the owner's polarity and the side of its box, so the wall keeps its rhythm;
  * the box's shape is a choice (`shapes`). The first switch made every box a square with no corners (`square`). On
    seeing the two side by side he asked for a mix (msg 3960, «תעשה מיקס מהשתיים»), and the wall is now `keep`: every
    tile keeps the old wall's own box (square, rounded or disc), with the new mark at his ratios, 75% of a square
    image and 50% in a round frame (msg 3818), a rounded box in between by its corner. `two` is the same wall with
    only the two official frames, a square or a disc, by whichever is nearer.

The layout is read once from the old wall's own path (`layout`), exactly, not refitted: the fit behind it needs numpy
and the study's iomark, and its result is already in the file. It is kept in wall-layout.json.

    python3 wall.py layout <old bina-wall.svg> [wall-layout.json]   # the owner's polarity, box and corner per tile
    python3 wall.py svg <out.svg> [keep|square|two] [keep|pos|neg]  # the wall, from wall-layout.json + measure.json

The SVG names no colour, as before: a mask reads only its alpha, so a screen paints the wall with the palette. Each
tile is one evenodd sub-path set; half a gap on each side of every tile, so the wall repeats without a seam.
Pure Python.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
OFFICIAL, ROUND = 0.75, 0.50     # the glyph's share of its image's side, square and round (logo.py)


def _f(v: float) -> str:
    s = f"{v:.1f}"
    return "0" if s in ("0.0", "-0.0") else (s[:-2] if s.endswith(".0") else s)


def _rrect(x0, y0, x1, y1, r):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    if r < 0.05:
        return f"M{_f(x0)} {_f(y0)}H{_f(x1)}V{_f(y1)}H{_f(x0)}Z"
    a = f"A{_f(r)} {_f(r)} 0 0 1 "
    return (f"M{_f(x0 + r)} {_f(y0)}H{_f(x1 - r)}{a}{_f(x1)} {_f(y0 + r)}V{_f(y1 - r)}{a}{_f(x1 - r)} {_f(y1)}"
            f"H{_f(x0 + r)}{a}{_f(x0)} {_f(y1 - r)}V{_f(y0 + r)}{a}{_f(x0 + r)} {_f(y0)}Z")


def _bbox(sub: str):
    """The extreme end points of one sub-path of M/H/V/A commands."""
    tok = re.findall(r"[MHVAZ]|-?\d+(?:\.\d+)?", sub)
    X, Y, k, cmd = [], [], 0, None
    while k < len(tok):
        if tok[k] in "MHVAZ":
            cmd = tok[k]; k += 1
            continue
        if cmd == "M":
            X.append(float(tok[k])); Y.append(float(tok[k + 1])); k += 2
        elif cmd == "H":
            X.append(float(tok[k])); k += 1
        elif cmd == "V":
            Y.append(float(tok[k])); k += 1
        elif cmd == "A":
            X.append(float(tok[k + 5])); Y.append(float(tok[k + 6])); k += 7
        else:
            raise ValueError(f"unexpected path command {cmd}")
    return min(X), min(Y), max(X), max(Y)


# ── the owner's layout, from the old wall ────────────────────────────────────────────────────────────────────
def layout(old: pathlib.Path, out: pathlib.Path) -> None:
    svg = old.read_text(encoding="utf-8")
    W = int(float(re.search(r'viewBox="0 0 ([\d.]+) ', svg).group(1)))
    d = re.search(r' d="([^"]+)"', svg).group(1)
    P, T, C = 130, 120, 10                                  # old wall.py: pitch, tile, cols (wall100.json)
    assert W == C * P, f"the old wall is {W} wide, not {C} x {P}"
    g = (P - T) / 2
    subs, rads = {}, {}
    for s in re.findall(r"M[^M]+", d):
        b = _bbox(s)
        subs.setdefault((int(b[1] // P), int(b[0] // P)), []).append(b)
        rads.setdefault((int(b[1] // P), int(b[0] // P)), []).append(s)
    tiles = []
    for (r, c), bs in sorted(subs.items()):
        ox, oy = c * P + g, r * P + g
        # «neg» starts with the whole tile, sharp; then the box. «pos» starts with the box.
        neg = abs(bs[0][0] - ox) < 0.05 and abs(bs[0][1] - oy) < 0.05 and abs(bs[0][2] - ox - T) < 0.05
        x0, y0, x1, y1 = bs[1] if neg else bs[0]
        side = round(((x1 - x0) + (y1 - y0)) / 2, 1)
        off = max(abs((x0 + x1) / 2 - ox - T / 2), abs((y0 + y1) / 2 - oy - T / 2))
        assert off < 0.15, f"tile {r},{c}: the box is {off} off the tile's centre"
        arc = re.search(r"A([\d.]+) ", rads[(r, c)][1 if neg else 0])
        tiles.append(dict(i=r * C + c, pol="neg" if neg else "pos", box=side,
                          corner=min(float(arc.group(1)), side / 2) if arc else 0.0))
    assert len(tiles) == C * C, f"{len(tiles)} tiles"
    rep = dict(source=f"{old.name}, the owner's wall of DGO-1501 (fitted by digital-office/brand/io/tools/wall.py)",
               tile=T, pitch=P, cols=C, rows=C, tiles=tiles)
    out.write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(out, len(tiles), "tiles:", sum(t["pol"] == "neg" for t in tiles), "neg, box",
          min(t["box"] for t in tiles), "to", max(t["box"] for t in tiles))


# ── the wall ─────────────────────────────────────────────────────────────────────────────────────────────────
def corner_of(t: dict, shapes: str) -> float:
    """A tile's box corner: `keep` — the owner's wall's own (square, rounded or disc; msg 3960 «מיקס מהשתיים»);
    `square` — none; `two` — the nearer of the two official frames, a square or a disc."""
    B, r = t["box"], t.get("corner", 0.0)
    if shapes == "square":
        return 0.0
    if shapes == "two":
        return B / 2 if r >= B / 4 else 0.0
    return r


def wall(out: pathlib.Path, lay: pathlib.Path = HERE / "wall-layout.json", meas: pathlib.Path = HERE / "measure.json",
         shapes: str = "keep", polarity: str = "keep") -> None:
    """polarity: `keep` — each tile's own (the owner's wall); `pos` — every box dark; `neg` — every ground dark."""
    L, M = json.loads(lay.read_text(encoding="utf-8")), json.loads(meas.read_text(encoding="utf-8"))
    U, els = M["U"], M["new"]["els"]
    glyph = 6 * U                                           # the mark is 6 u square (logo.py)
    # the image's centre, where logo.py's rule put the ink's medians: the mark's top-left + the medians — (500, 500)
    gx, gy = (b + m * U for b, m in zip(M["new"]["bbox"][:2], M["new"]["medians_u"]))
    T, P, C = L["tile"], L["pitch"], L["cols"]
    g = (P - T) / 2
    paths = []
    for t in L["tiles"]:
        r, c = divmod(t["i"], C)
        ox, oy = c * P + g, r * P + g
        cx, cy, B = ox + T / 2, oy + T / 2, t["box"]
        rc = corner_of(t, shapes)
        # the owner's two ratios (msg 3818): 75% of a square image, 50% in a round frame; a rounded box between them
        s = (OFFICIAL - (OFFICIAL - ROUND) * (2 * rc / B)) * B / glyph

        def part(e):
            x0, y0, x1, y1, rr = e
            return _rrect(cx + (x0 - gx) * s, cy + (y0 - gy) * s, cx + (x1 - gx) * s, cy + (y1 - gy) * s, rr * s)
        mark = _rrect(cx - B / 2, cy - B / 2, cx + B / 2, cy + B / 2, rc) \
            + "".join(part(els[k]) for k in ("line", "outer", "inner", "apps"))
        pol = t["pol"] if polarity == "keep" else polarity
        paths.append(mark if pol == "pos" else _rrect(ox, oy, ox + T, oy + T, 0) + mark)
    W, H = C * P, L["rows"] * P
    out.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">'
        f'<!-- the logo wall (DGO-1501, DGO-2994): the owner\'s {len(paths)} tiles, {C} x {L["rows"]}, each with the new mark '
        f'in its box ({shapes}), by digital-office/brand/logo-2026-12/wall.py. Shapes only, no colour: '
        f'a screen paints it through a mask. -->'
        f'<path fill-rule="evenodd" d="{"".join(paths)}"/></svg>\n', encoding="utf-8", newline="\n")
    print(out, f"{W}x{H}", len(paths), "tiles")


if __name__ == "__main__":
    if sys.argv[1:2] == ["layout"] and len(sys.argv) in (3, 4):
        layout(pathlib.Path(sys.argv[2]), pathlib.Path(sys.argv[3]) if len(sys.argv) == 4 else HERE / "wall-layout.json")
    elif (sys.argv[1:2] == ["svg"] and len(sys.argv) in (3, 4, 5) and sys.argv[3:4] in ([], ["keep"], ["square"], ["two"])
          and sys.argv[4:5] in ([], ["keep"], ["pos"], ["neg"])):
        wall(pathlib.Path(sys.argv[2]), shapes=(sys.argv[3] if len(sys.argv) > 3 else "keep"),
             polarity=(sys.argv[4] if len(sys.argv) > 4 else "keep"))
    else:
        sys.exit(__doc__)
