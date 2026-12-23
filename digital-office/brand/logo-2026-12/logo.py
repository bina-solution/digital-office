#!/usr/bin/env python3
"""logo.py — the office's new logo, Azaria's mark and the character, all derived from today's logo.svg (DGO-2994).

The owner's decision (bs114 24:46–27:03, bs115 22:41–25:45, 2026-12-05):
  * keep today's «i0» 1:1 — colours, line widths, corners;
  * the i's dot, gap and body become ONE white line, the same length, no gap;
  * the whole mark turns 90°, the line lies at the bottom («נראה כמו לפטופ»);
  * Azaria's mark is that line standing; the line becomes a character (head, body, two arms, two legs);
  * animations: walking or turning while something loads, the clock when it takes long, scratching his head on a
    404, a hand on his face.
Three colours, ever: #1b5e4a (tile), #fbfcfc (the mark), #7ecfad (mint).

Every number below is MEASURED from platform-base/bina-ui/brand/logo.svg (never typed in): the module u is its
stroke, the tile and its corner are its own, and the placement follows the rule the mark was built with
(digital-office/brand/io/tools/oldstyle.py: Design(..., centre="median")) — the tile's centre lines halve the ink.
The tool first proves that rule reproduces today's file, then applies it to the turned mark.

    python3 logo.py [--root <repo>] [--out <dir>]          # measure, SVGs, rig, CSS/SVG loops, GIFs, page

Pure Python + Pillow (no numpy), so it runs on the HP's Windows Python and in WSL alike.
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import pathlib
import re
import sys

from PIL import Image, ImageDraw

HERE = pathlib.Path(__file__).resolve().parent
TILE, WHITE, MINT = "#1b5e4a", "#fbfcfc", "#7ecfad"
CAP = 0.27                       # every stroke end, × the stroke (oldstyle.py CAP)
# The owner's pick, 2026-12-09 (msgs 3810, 3811, 3816, 3818): no frame — no rounded tile, no corners at all — the glyph
# a fixed share of the image's side: 75% is the official mark everywhere, 50% wherever a round frame shows it (a profile
# picture). Both marks, the office's and Azaria's. The square is the tile's own colour: the logo has three colours and no
# other (the owner, msgs 1103-1104, theme-tokens.css), so the demo's dark ground (#0f1915) is not one of them.
OFFICIAL, ROUND = 0.75, 0.50


def f2(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


# ── 1. today's mark, read from its file ──────────────────────────────────────────────────────────────────────
def read_today(path: pathlib.Path) -> dict:
    svg = path.read_text(encoding="utf-8")
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]
    rects = []
    for m in re.finditer(r"<rect\b([^>]*)/>", svg):
        a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
        rects.append({k: (float(v) if re.fullmatch(r"-?[\d.]+", v) else v) for k, v in a.items()})
    path_d = re.search(r'<path d="([^"]+)"', svg).group(1)
    tile = next(r for r in rects if r.get("fill") == TILE)
    parts = [r for r in rects if r is not tile]
    dot = next((r for r in parts if r["fill"] == MINT and r["height"] == r["width"]), None)
    if dot is None:                                             # the switch already landed: there is no i0 here
        return dict(svg=svg, dot=None)
    body = next(r for r in parts if r["fill"] == WHITE)
    apps = next(r for r in parts if r["fill"] == MINT and r is not dot)
    def box(d):
        """The extreme end points of one sub-path of M/H/V/A commands, and its arc radius."""
        tok = re.findall(r"[MHVAZ]|-?\d+(?:\.\d+)?", d)
        X, Y, r, k, cmd = [], [], 0.0, 0, None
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
                r = float(tok[k]); X.append(float(tok[k + 5])); Y.append(float(tok[k + 6])); k += 7
            else:
                raise ValueError(f"unexpected path command {cmd}")
        return min(X), min(Y), max(X), max(Y), r
    subs = [s + "Z" for s in path_d.split("Z") if s]
    o = box(subs[0]); i = box(subs[1])
    return dict(svg=svg, vb=vb, tile=tile, dot=dot, body=body, apps=apps, outer=o, inner=i, path_d=path_d)


# ── 2. the ink: area profiles of rounded boxes, the medians, and the rule ────────────────────────────────────
def rr_len(t: float, a0: float, a_len: float, b_len: float, r: float) -> float:
    """Length of a rounded box's cross-section at t along its a-axis (a0..a0+a_len), b_len across."""
    if t < a0 or t > a0 + a_len:
        return 0.0
    d = min(t - a0, a0 + a_len - t)
    if d >= r:
        return b_len
    return b_len - 2 * (r - math.sqrt(max(0.0, r * r - (r - d) ** 2)))


def medians(parts: list[tuple], step: float = 2e-4) -> tuple[float, float]:
    """parts: (sign, x0, y0, w, h, r) in modules. The point whose vertical and horizontal lines halve the ink."""
    out = []
    for axis in (0, 1):
        lo = min(p[1 + axis] for p in parts); hi = max(p[1 + axis] + p[3 + axis] for p in parts)
        n = int((hi - lo) / step) + 1
        cum, acc = [], 0.0
        for k in range(n):
            t = lo + (k + 0.5) * step
            v = 0.0
            for s, x0, y0, w, h, r in parts:
                v += s * (rr_len(t, x0, w, h, r) if axis == 0 else rr_len(t, y0, h, w, r))
            acc += v * step
            cum.append(acc)
        half = acc / 2
        k = next(k for k, c in enumerate(cum) if c >= half)
        prev = cum[k - 1] if k else 0.0
        frac = (half - prev) / (cum[k] - prev) if cum[k] > prev else 0.0
        out.append(lo + (k + frac) * step)
    return out[0], out[1]


def ink_area(parts):
    return sum(s * (w * h - (4 - math.pi) * r * r) for s, x0, y0, w, h, r in parts)


def turn_ccw(parts, side=6.0):
    """Turn the whole mark 90° counter-clockwise on screen: the left side lies at the bottom. (x, y) → (y, side − x)."""
    return [(s, y0, side - (x0 + w), h, w, r) for s, x0, y0, w, h, r in parts]


def rpath(x0, y0, x1, y1, r, cw=True):
    if cw:
        return (f"M{f2(x0 + r)} {f2(y0)}H{f2(x1 - r)}A{f2(r)} {f2(r)} 0 0 1 {f2(x1)} {f2(y0 + r)}V{f2(y1 - r)}"
                f"A{f2(r)} {f2(r)} 0 0 1 {f2(x1 - r)} {f2(y1)}H{f2(x0 + r)}A{f2(r)} {f2(r)} 0 0 1 {f2(x0)} {f2(y1 - r)}"
                f"V{f2(y0 + r)}A{f2(r)} {f2(r)} 0 0 1 {f2(x0 + r)} {f2(y0)}Z")
    return (f"M{f2(x0 + r)} {f2(y0)}A{f2(r)} {f2(r)} 0 0 0 {f2(x0)} {f2(y0 + r)}V{f2(y1 - r)}"
            f"A{f2(r)} {f2(r)} 0 0 0 {f2(x0 + r)} {f2(y1)}H{f2(x1 - r)}A{f2(r)} {f2(r)} 0 0 0 {f2(x1)} {f2(y1 - r)}"
            f"V{f2(y0 + r)}A{f2(r)} {f2(r)} 0 0 0 {f2(x1 - r)} {f2(y0)}Z")


def measure(today: dict) -> dict:
    U = today["body"]["width"]                                   # the stroke = the module
    vb = today["vb"]; side = vb[2]; cx = vb[0] + side / 2; cy = vb[1] + side / 2
    t, d, b, a = today["tile"], today["dot"], today["body"], today["apps"]
    ox0, oy0, ox1, oy1, orad = today["outer"]; ix0, iy0, ix1, iy1, irad = today["inner"]
    left, top = d["x"], d["y"]                                   # the mark's top-left = the dot's
    m = lambda v, o: (v - o) / U
    r = d["rx"] / U
    parts_today = [
        (1, m(d["x"], left), m(d["y"], top), d["width"] / U, d["height"] / U, r),
        (1, m(b["x"], left), m(b["y"], top), b["width"] / U, b["height"] / U, r),
        (1, m(ox0, left), m(oy0, top), (ox1 - ox0) / U, (oy1 - oy0) / U, orad / U),
        (-1, m(ix0, left), m(iy0, top), (ix1 - ix0) / U, (iy1 - iy0) / U, irad / U),
        (1, m(a["x"], left), m(a["y"], top), a["width"] / U, a["height"] / U, r),
    ]
    mx, my = medians(parts_today)
    # the rule, checked: today's dot sits where «ink medians on the tile's centre» puts it
    pred_left, pred_top = cx - mx * U, cy - my * U
    rule_err = max(abs(pred_left - left), abs(pred_top - top))
    # the merge: the dot, the gap and the body become one line — from the dot's top to the body's bottom
    i_top, i_bot = d["y"], b["y"] + b["height"]
    line = (1, m(d["x"], left), m(i_top, top), d["width"] / U, (i_bot - i_top) / U, r)
    merged = [line] + parts_today[2:]
    mark_side = max(p[1] + p[3] for p in merged)                # 6 u: the mark is 1:1
    turned = turn_ccw(merged, mark_side)
    nx, ny = medians(turned)
    X = lambda x: cx + (x - nx) * U
    Y = lambda y: cy + (y - ny) * U
    els = {}
    names = ["line", "outer", "inner", "apps"]
    for name, (s, x0, y0, w, h, rr) in zip(names, turned):
        els[name] = (X(x0), Y(y0), X(x0 + w), Y(y0 + h), rr * U)
    # pure rotation, for comparison: the merged mark left where today's stands, the whole picture turned about the
    # tile's centre — where its ink centre lands. (x, y) → (cx + (y − cy), cy − (x − cx))
    mx2, my2 = medians(merged)
    ink_x_today, ink_y_today = left + mx2 * U, top + my2 * U      # the merged mark's ink centre, placed as today
    pure_ink = (cx + (ink_y_today - cy), cy - (ink_x_today - cx))
    tile_x0, tile_x1 = t["x"], t["x"] + t["width"]
    bb = (min(e[0] for e in els.values()), min(e[1] for e in els.values()),
          max(e[2] for e in els.values()), max(e[3] for e in els.values()))
    clear_new = min(bb[0] - tile_x0, bb[1] - tile_x0, tile_x1 - bb[2], tile_x1 - bb[3]) / U
    bb_today = (left, top, ox1, oy1)
    clear_today = min(bb_today[0] - tile_x0, bb_today[1] - tile_x0, tile_x1 - bb_today[2], tile_x1 - bb_today[3]) / U
    return dict(
        U=U, side=side, cx=cx, cy=cy, tile_rx=t["rx"], cap=d["rx"], r=r,
        today=dict(parts=parts_today, medians=(mx, my), ink=ink_area(parts_today), clear=clear_today,
                   rule_err=rule_err, pred=(pred_left, pred_top), dot_at=(left, top)),
        new=dict(parts=turned, medians=(nx, ny), ink=ink_area(turned), clear=clear_new, els=els, bbox=bb),
        pure=dict(ink_centre=pure_ink, off=((pure_ink[0] - cx) / U, (pure_ink[1] - cy) / U)),
    )


# ── 3. the SVGs ─────────────────────────────────────────────────────────────────────────────────────────────
def framing(M: dict, ratio=None):
    """The image around the glyph → (t0, side, corner, colour): today's rounded tile when ratio is None; else the
    owner's pick, a square of the tile's colour with no corners whose side is the glyph's 6 u ÷ ratio, on the same
    centre (the medians rule above placed the glyph on it)."""
    if ratio is None:
        return M["cx"] - M["side"] / 2, M["side"], M["tile_rx"], TILE
    side = 6 * M["U"] / ratio
    return M["cx"] - side / 2, side, 0, TILE


def office_svg(M: dict, inline=False, full_bleed=False, ratio=None) -> str:
    t0, side, corner, ground = framing(M, ratio)
    vb = f"{f2(M['cx'] - side / 2)} {f2(M['cy'] - side / 2)} {f2(side)} {f2(side)}"
    e = M["new"]["els"]; cap = f2(M["cap"])
    lx0, ly0, lx1, ly1, _ = e["line"]; ax0, ay0, ax1, ay1, _ = e["apps"]
    o, i = e["outer"], e["inner"]
    d = rpath(o[0], o[1], o[2], o[3], o[4]) + rpath(i[0], i[1], i[2], i[3], i[4], cw=False)
    fill = (lambda c, k: f' class="{k}"') if inline else (lambda c, k: f' fill="{c}"')
    rx = "" if full_bleed or not corner else f' rx="{f2(corner)}"'
    tile = (f'<rect{fill(ground, "t")} x="{f2(t0)}" y="{f2(t0)}" width="{f2(side)}" height="{f2(side)}"{rx}/>')
    body = (f'<rect x="{f2(lx0)}" y="{f2(ly0)}" width="{f2(lx1 - lx0)}" height="{f2(ly1 - ly0)}" rx="{cap}"{fill(WHITE, "m")}/>'
            f'<path d="{d}"{fill(WHITE, "m")}/>'
            f'<rect x="{f2(ax0)}" y="{f2(ay0)}" width="{f2(ax1 - ax0)}" height="{f2(ay1 - ay0)}" rx="{cap}"{fill(MINT, "a")}/>')
    if inline:
        return f'<svg viewBox="{vb}" aria-hidden="true" focusable="false">{tile}{body}</svg>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}"><title>הלשכה הדיגיטלית</title>{tile}{body}</svg>'


def azaria_svg(M: dict, full_bleed=False, inline=False, ratio=None) -> str:
    """Azaria's mark: the same line, standing, on the same tile, centred (a line halves its own ink)."""
    U, cx, cy = M["U"], M["cx"], M["cy"]
    t0, side, corner, ground = framing(M, ratio)
    L = M["new"]["parts"][0]                                      # the line: 6 u × 1 u lying → standing 1 u × 6 u
    w, h = L[4] * U, L[3] * U
    vb = f"{f2(t0)} {f2(t0)} {f2(side)} {f2(side)}"
    rx = "" if full_bleed or not corner else f' rx="{f2(corner)}"'
    if inline:
        return (f'<svg viewBox="{vb}" aria-hidden="true" focusable="false"><rect class="t" x="{f2(t0)}" y="{f2(t0)}" '
                f'width="{f2(side)}" height="{f2(side)}"{rx}/><rect class="m" x="{f2(cx - w / 2)}" y="{f2(cy - h / 2)}" '
                f'width="{f2(w)}" height="{f2(h)}" rx="{f2(M["cap"])}"/></svg>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}"><title>עזריה</title>'
            f'<rect fill="{ground}" x="{f2(t0)}" y="{f2(t0)}" width="{f2(side)}" height="{f2(side)}"{rx}/>'
            f'<rect x="{f2(cx - w / 2)}" y="{f2(cy - h / 2)}" width="{f2(w)}" height="{f2(h)}" rx="{f2(M["cap"])}" fill="{WHITE}"/></svg>')


# ── 4. a tiny rasterizer (polygons, supersampled) — the same shapes the SVGs draw ───────────────────────────
def hex_rgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rr_poly(x0, y0, w, h, r, seg=10):
    r = min(r, w / 2, h / 2)
    pts = []
    for (ccx, ccy, a0) in ((x0 + w - r, y0 + r, -90), (x0 + w - r, y0 + h - r, 0), (x0 + r, y0 + h - r, 90), (x0 + r, y0 + r, 180)):
        for k in range(seg + 1):
            a = math.radians(a0 + 90 * k / seg)
            pts.append((ccx + r * math.cos(a), ccy + r * math.sin(a)))
    return pts


def circ_poly(cx, cy, r, seg=40):
    return [(cx + r * math.cos(2 * math.pi * k / seg), cy + r * math.sin(2 * math.pi * k / seg)) for k in range(seg)]


def band_poly(cx, cy, r, wid, a0, a1, seg=40):
    """An arc band between radii r±wid/2 from angle a0 to a1 (degrees, screen: 0 = right, 90 = down)."""
    outer = [(cx + (r + wid / 2) * math.cos(math.radians(a0 + (a1 - a0) * k / seg)),
              cy + (r + wid / 2) * math.sin(math.radians(a0 + (a1 - a0) * k / seg))) for k in range(seg + 1)]
    inner = [(cx + (r - wid / 2) * math.cos(math.radians(a0 + (a1 - a0) * k / seg)),
              cy + (r - wid / 2) * math.sin(math.radians(a0 + (a1 - a0) * k / seg))) for k in range(seg + 1)]
    return outer + inner[::-1]


def band_d(cx, cy, r, wid, a0, a1):
    p = lambda rad, a: (cx + rad * math.cos(math.radians(a)), cy + rad * math.sin(math.radians(a)))
    ro, ri = r + wid / 2, r - wid / 2
    large = 1 if abs(a1 - a0) > 180 else 0
    o0, o1, i1, i0 = p(ro, a0), p(ro, a1), p(ri, a1), p(ri, a0)
    return (f"M{f2(o0[0])} {f2(o0[1])}A{f2(ro)} {f2(ro)} 0 {large} 1 {f2(o1[0])} {f2(o1[1])}"
            f"L{f2(i1[0])} {f2(i1[1])}A{f2(ri)} {f2(ri)} 0 {large} 0 {f2(i0[0])} {f2(i0[1])}Z")


def render_mark_png(svg_kind: str, M: dict, px: int, full_bleed=False, ss=4, today=None, ratio=None) -> Image.Image:
    """Rasterize the office mark ('office'), Azaria's ('azaria') or today's i0 ('today', needs read_today's dict) to
    px×px — for the PNG/JPG copies the switch finds and writes. A ratio draws the owner's pick (framing())."""
    t0, side, corner, ground = framing(M, ratio)
    S = px * ss; k = S / side
    T = lambda x, y: ((x - t0) * k, (y - t0) * k)
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
    tile = rr_poly(t0, t0, side, side, 0 if full_bleed else corner, 24)
    dr.polygon([T(*p) for p in tile], fill=hex_rgb(ground) + (255,))
    if svg_kind == "today":
        for key, col in (("dot", MINT), ("body", WHITE)):
            r = today[key]
            dr.polygon([T(*p) for p in rr_poly(r["x"], r["y"], r["width"], r["height"], r["rx"])], fill=hex_rgb(col) + (255,))
        for box, col in ((today["outer"], WHITE), (today["inner"], TILE)):
            x0, y0, x1, y1, r = box
            dr.polygon([T(*p) for p in rr_poly(x0, y0, x1 - x0, y1 - y0, r)], fill=hex_rgb(col) + (255,))
        a = today["apps"]
        dr.polygon([T(*p) for p in rr_poly(a["x"], a["y"], a["width"], a["height"], a["rx"])], fill=hex_rgb(MINT) + (255,))
    elif svg_kind == "office":
        e = M["new"]["els"]
        for name, col in (("line", WHITE), ("outer", WHITE), ("inner", ground), ("apps", MINT)):   # the 0's hole: the ground
            x0, y0, x1, y1, r = e[name]
            dr.polygon([T(*p) for p in rr_poly(x0, y0, x1 - x0, y1 - y0, r)], fill=hex_rgb(col) + (255,))
    else:
        U = M["U"]; w, h = U, 6 * U
        dr.polygon([T(*p) for p in rr_poly(M["cx"] - w / 2, M["cy"] - h / 2, w, h, M["cap"])], fill=hex_rgb(WHITE) + (255,))
    return im.resize((px, px), Image.LANCZOS)


# ── 5. the character: a rig of rounded strokes, 1 u wide, ends at 0.27 u — the line with joints ─────────────
# Units: 1 u = 10. Rest, standing: head 0..10 (the i's dot, 1 u × 1 u), neck gap 5, torso 15..40, shoulder 20, hip 35,
# upper arm 13 + forearm 12, thigh 15 + shin 15 → feet at 65. Closed (the line): the head drops 5 → one line 5..65 = 6 u.
# Angles in degrees, SVG's sense (positive turns clockwise on screen): a limb hanging down at +a swings its end left.
UNIT = 10.0
RC = CAP * UNIT


def R(x, y, w, h, fill="fg", rx=RC):
    return ("rect", x, y, w, h, rx, fill)


def N(nid, at, *items):
    return ("node", nid, at, list(items))


def limb(kind, side, l1, l2, at):
    """Two strokes and a round joint: the upper one turns at `at`, the lower one at the joint."""
    up, lo = ("arm", "elb") if kind == "arm" else ("leg", "knee")
    return N(f"{up}{side}", at, R(-5, 0, 10, l1), ("circle", 0, l1, 5, "fg"), N(f"{lo}{side}", (0, l1), R(-5, 0, 10, l2)))


# Head 0..10, neck gap 10..15, torso 15..45, shoulder 20, hip 40, arms 15 + 14, legs 17 + 18 → feet at 75: 7.5 u.
# Closed, the head drops 5 and the root stands at 6/7 of its height: one line, 1 u × 6 u — Azaria's mark, exactly.
CLOSED_SY = 6 / 7
FIGURE = N("root", (0, 40),
           limb("leg", "L", 17, 18, (0, 0)), limb("leg", "R", 17, 18, (0, 0)),
           N("torso", (0, 0),
             limb("arm", "L", 15, 14, (0, -20)),
             R(-5, -25, 10, 30),
             N("neck", (0, -25), R(-5, -15, 10, 10, "head"), N("cover", (0, 0), R(-5, -15, 10, 10, "fg"))),
             limb("arm", "R", 15, 14, (0, -20))),
           N("line", (0, 0), R(-5, -35, 10, 70)))
# props, in the canvas's own space
QMARK = N("q", (-20, -3), ("band", 0, 0, 5.5, 3.2, 190, 445, "acc"), R(-1.6, 5.2, 3.2, 4.5, "acc", 0.9), R(-1.8, 11.5, 3.6, 3.6, "acc", 0.97))
CLOCK = N("clock", (-33, 5), ("ring", 0, 0, 9, 2.4, "acc"), N("hourh", (0, 0), R(-1.2, -5.5, 2.4, 6.2, "acc", 0.65)),
          N("minh", (0, 0), R(-1, -7.6, 2, 8.3, "acc", 0.54)), ("circle", 0, 0, 1.6, "acc"))
GROUND = N("groundclip", (0, 0), N("ground", (0, 0), *[R(-80 + 20 * k, 77, 9, 2.6, "acc", 0.7) for k in range(9)]))
# the office's mark around the line (DGO-3813, «שקם מהלוגו העדכני ועושה שלום»): its screen, 6 × 4 u with the 4 × 2 u hole
# and the 2 × 1 u apps bar, at measure()'s `new.els` in units of 10 around the mark's centre. Its line is the figure's
# own: closed, turned −90° and lowered 30 (root ty), the figure lies exactly on the mark's line (−30..30 × 65..75).
LOGO_CY = 44.87
SCREEN = N("screen", (0, LOGO_CY), R(-30, -29.87, 60, 40, "fg"), R(-20, -19.87, 40, 20, "bg"), R(-10, -14.87, 20, 10, "acc"))
PROPS = [CLOCK, GROUND, QMARK, SCREEN]
VIEW = (-50, -14, 100, 100)
GCLIP = (-42, 70, 84, 14)

REST = {"armL": {"rot": 38}, "armR": {"rot": -38}, "legL": {"rot": 16}, "legR": {"rot": -16},
        "cover": {"op": 0}, "line": {"op": 0}, "q": {"op": 0, "s": 1}, "clock": {"op": 0},
        "ground": {"op": 0}, "screen": {"op": 0}}
CH_DEFAULT = {"tx": 0.0, "ty": 0.0, "rot": 0.0, "s": 1.0, "sx": 1.0, "sy": 1.0, "op": 1.0}


def rest(nid, ch):
    return REST.get(nid, {}).get(ch, CH_DEFAULT[ch])


EASE = {"io": (0.42, 0, 0.58, 1), "o": (0, 0, 0.58, 1), "i": (0.42, 0, 1, 1), "lin": (0, 0, 1, 1)}

# Each loop: seconds, and keys (t 0..1, easing from this key to the next, {node: {channel: value}}). A channel a
# key does not name keeps its previous value (its rest at t = 0). The last key should equal the first: it loops.
S0 = {"armL": {"rot": 0}, "armR": {"rot": 0}, "legL": {"rot": 0}, "legR": {"rot": 0}, "neck": {"ty": 5},
      "cover": {"op": 1}, "line": {"op": 1}, "elbL": {"rot": 0}, "elbR": {"rot": 0}, "root": {"sy": CLOSED_SY, "ty": 0}}
ANIMS = {
    # his DGO-1788 sketch, in its order: the i → legs split → arms out → the figure
    "transform": (4.8, [
        (0.00, "io", S0),
        (0.12, "io", {}),
        (0.18, "io", {"line": {"op": 0}, "neck": {"ty": 3}}),
        (0.26, "io", {"neck": {"ty": 0}, "cover": {"op": 0}, "legL": {"rot": 14}, "legR": {"rot": -14}, "root": {"sy": 1}}),
        (0.34, "o", {"armL": {"rot": 55}, "armR": {"rot": -55}, "elbL": {"rot": 5}, "elbR": {"rot": -5}}),
        (0.42, "io", {"armL": {"rot": 150}, "armR": {"rot": -150}, "elbL": {"rot": 8}, "elbR": {"rot": -8}, "root": {"ty": -2.5},
                      "legL": {"rot": 18}, "legR": {"rot": -18}}),
        (0.48, "io", {"root": {"ty": 0}}),
        (0.58, "io", {}),
        (0.68, "io", {"armL": {"rot": 38}, "armR": {"rot": -38}, "elbL": {"rot": 0}, "elbR": {"rot": 0}, "legL": {"rot": 16}, "legR": {"rot": -16}}),
        (0.78, "io", {"armL": {"rot": 0}, "armR": {"rot": 0}, "legL": {"rot": 0}, "legR": {"rot": 0}, "neck": {"ty": 5}, "cover": {"op": 1},
                      "root": {"sy": CLOSED_SY}}),
        (0.82, "io", {"line": {"op": 1}}),
        (1.00, "io", {}),
    ]),
    # Documents is working: he walks, the ground runs under him
    "walk": (1.0, [
        (0.00, "io", {"legR": {"rot": -24}, "kneeR": {"rot": 0}, "legL": {"rot": 20}, "kneeL": {"rot": 28},
                      "armR": {"rot": 22}, "elbR": {"rot": -12}, "armL": {"rot": -22}, "elbL": {"rot": -22},
                      "torso": {"rot": 4}, "root": {"ty": 0}, "ground": {"op": 1, "tx": 0}}),
        (0.25, "io", {"legR": {"rot": -2}, "kneeR": {"rot": 2}, "legL": {"rot": -10}, "kneeL": {"rot": 50},
                      "armR": {"rot": 0}, "elbR": {"rot": -16}, "armL": {"rot": 0}, "elbL": {"rot": -16}, "root": {"ty": -1.6},
                      "ground": {"tx": -5}}),
        (0.50, "io", {"legR": {"rot": 20}, "kneeR": {"rot": 28}, "legL": {"rot": -24}, "kneeL": {"rot": 0},
                      "armR": {"rot": -22}, "elbR": {"rot": -22}, "armL": {"rot": 22}, "elbL": {"rot": -12}, "root": {"ty": 0},
                      "ground": {"tx": -10}}),
        (0.75, "io", {"legR": {"rot": -10}, "kneeR": {"rot": 50}, "legL": {"rot": -2}, "kneeL": {"rot": 2},
                      "armR": {"rot": 0}, "elbR": {"rot": -16}, "armL": {"rot": 0}, "elbL": {"rot": -16}, "root": {"ty": -1.6},
                      "ground": {"tx": -15}}),
        (1.00, "io", {"legR": {"rot": -24}, "kneeR": {"rot": 0}, "legL": {"rot": 20}, "kneeL": {"rot": 28},
                      "armR": {"rot": 22}, "elbR": {"rot": -12}, "armL": {"rot": -22}, "elbL": {"rot": -22}, "root": {"ty": 0},
                      "ground": {"tx": -20}}),
    ]),
    # still loading: he turns — a cartwheel, the loader's own circle
    "spin": (1.6, [
        (0.00, "lin", {"armL": {"rot": 135}, "armR": {"rot": -135}, "legL": {"rot": 28}, "legR": {"rot": -28}, "root": {"rot": 0, "ty": -2}}),
        (0.50, "lin", {"root": {"rot": 180}}),
        (1.00, "lin", {"root": {"rot": 360}}),
    ]),
    # it takes long: hands on his hips, he looks up at the clock, his foot taps; the minute hand runs
    "clock": (3.2, [
        (0.00, "io", {"clock": {"op": 1}, "minh": {"rot": 0}, "hourh": {"rot": 60}}),
        (0.10, "io", {"armL": {"rot": 40}, "elbL": {"rot": -90}, "armR": {"rot": -40}, "elbR": {"rot": 90},
                      "neck": {"rot": -14, "tx": -1.2}}),
        (0.22, "io", {"legR": {"rot": -28}, "kneeR": {"rot": -36}}),
        (0.30, "io", {"legR": {"rot": -16}, "kneeR": {"rot": 0}}),
        (0.38, "io", {"legR": {"rot": -28}, "kneeR": {"rot": -36}}),
        (0.46, "io", {"legR": {"rot": -16}, "kneeR": {"rot": 0}}),
        (0.54, "io", {"legR": {"rot": -28}, "kneeR": {"rot": -36}, "neck": {"rot": -14, "tx": -1.2}}),
        (0.62, "io", {"legR": {"rot": -16}, "kneeR": {"rot": 0}, "neck": {"rot": 6, "tx": 0.5}, "torso": {"rot": 0}}),
        (0.72, "io", {"neck": {"rot": -16, "tx": -1.4}, "torso": {"rot": -3}}),
        (0.88, "io", {"armL": {"rot": 38}, "elbL": {"rot": 0}, "armR": {"rot": -38}, "elbR": {"rot": 0}, "neck": {"rot": 0, "tx": 0}, "torso": {"rot": 0}}),
        (1.00, "io", {"minh": {"rot": 720}}),
    ], {"minh": "lin"}),
    # 404: he scratches his head; a «?» comes up
    "scratch": (2.4, [
        (0.00, "io", {"q": {"op": 0, "s": 0.4, "ty": 4}}),
        (0.14, "io", {"armR": {"rot": -150}, "elbR": {"rot": -50}, "neck": {"rot": -10}, "q": {"op": 1, "s": 1, "ty": 0}}),
        (0.22, "io", {"elbR": {"rot": -36}}), (0.30, "io", {"elbR": {"rot": -62}}), (0.38, "io", {"elbR": {"rot": -36}}),
        (0.46, "io", {"elbR": {"rot": -62}}), (0.54, "io", {"elbR": {"rot": -36}}), (0.62, "io", {"elbR": {"rot": -54}, "neck": {"rot": -14}}),
        (0.70, "io", {"elbR": {"rot": -40}}),
        (0.84, "io", {"armR": {"rot": -38}, "elbR": {"rot": 0}, "neck": {"rot": 0}, "q": {"op": 0, "s": 0.6, "ty": -3}}),
        (1.00, "io", {"q": {"op": 0, "s": 0.4, "ty": 4}}),
    ]),
    # oops: a hand on his face
    "facepalm": (3.0, [
        (0.00, "io", {}),
        (0.16, "io", {"armR": {"rot": -107}, "elbR": {"rot": -122}, "neck": {"rot": 6}}),
        (0.26, "io", {"neck": {"rot": 18, "ty": 2}, "torso": {"rot": 4}, "root": {"ty": 1}}),
        (0.40, "io", {"neck": {"rot": 13, "ty": 2}}),
        (0.50, "io", {"neck": {"rot": 20, "ty": 2}}),
        (0.60, "io", {"neck": {"rot": 13, "ty": 2}}),
        (0.70, "io", {"neck": {"rot": 18, "ty": 2}}),
        (0.86, "io", {"armR": {"rot": -38}, "elbR": {"rot": 0}, "neck": {"rot": 0, "ty": 0}, "torso": {"rot": 0}, "root": {"ty": 0}}),
        (1.00, "io", {}),
    ]),
    # hello (DGO-3813, msg 6190): the office's mark; its line stands up out of it as the screen sinks away, opens into him
    # (transform's order), and he waves — the mail's header, played once and held on the wave (write_gif once=True)
    "hello": (5.6, [
        (0.00, "io", {**S0, "root": {"sy": CLOSED_SY, "ty": 30, "rot": -90}, "screen": {"op": 1, "ty": 0}}),
        (0.14, "o", {}),
        (0.25, "io", {"root": {"ty": 0, "rot": 0}, "screen": {"op": 0, "ty": 8}}),
        (0.29, "io", {}),
        (0.34, "io", {"line": {"op": 0}, "neck": {"ty": 3}}),
        (0.41, "io", {"neck": {"ty": 0}, "cover": {"op": 0}, "legL": {"rot": 14}, "legR": {"rot": -14}, "root": {"sy": 1}}),
        (0.47, "o", {"armL": {"rot": 55}, "armR": {"rot": -55}, "elbL": {"rot": 5}, "elbR": {"rot": -5}}),
        (0.53, "io", {"armL": {"rot": 38}, "armR": {"rot": -38}, "elbL": {"rot": 0}, "elbR": {"rot": 0},
                      "legL": {"rot": 16}, "legR": {"rot": -16}, "root": {"ty": -1.5}}),
        (0.57, "io", {"root": {"ty": 0}}),
        # the upper arm out to his side (−100°), the forearm swinging between −150° and upright (−180°) from hanging: the
        # hand stays clear of his head (the shoulder is on his centre line; at −120° the hand crossed it: scratching)
        (0.63, "o", {"armR": {"rot": -100}, "elbR": {"rot": -55}, "neck": {"rot": 3}}),
        (0.68, "io", {"elbR": {"rot": -80}}),
        (0.73, "io", {"elbR": {"rot": -48}}),
        (0.78, "io", {"elbR": {"rot": -80}}),
        (0.83, "io", {"elbR": {"rot": -48}}),
        (0.88, "io", {"elbR": {"rot": -74}}),
        (0.93, "io", {"elbR": {"rot": -60}}),
        (1.00, "io", {}),
    ]),
}
TITLES = {"transform": ("הקו הופך לדמות", "the line becomes him"), "walk": ("הולך — בזמן טעינה", "walking: loading"),
          "spin": ("מסתובב — עדיין טוען", "turning: still loading"), "clock": ("מסתכל על השעון — זה לוקח זמן", "the clock: it takes long"),
          "scratch": ("מגרד בראש — 404", "scratching his head: 404"), "facepalm": ("יד על הפנים — אופס", "hand on face: oops"),
          "hello": ("קם מהלוגו ועושה שלום — המייל", "rises from the mark and waves: the mail")}


def nodes_of(tree, out=None):
    out = [] if out is None else out
    if tree[0] == "node":
        out.append(tree[1])
        for it in tree[3]:
            nodes_of(it, out)
    return out


ALL_NODES = nodes_of(FIGURE) + sum((nodes_of(p) for p in PROPS), [])


def tracks(name):
    """Per node, per channel: [(t, value, ease)]. A node holds its value from key to key (every key of the loop is
    one of its keys), except a FREE node: its keys are only where it is named, eased as the loop says (the clock's
    minute hand runs straight through)."""
    dur, keys, *rest_ = ANIMS[name]
    free = rest_[0] if rest_ else {}
    touched = {}
    for _, _, vals in keys:
        for nid, chs in vals.items():
            touched.setdefault(nid, set()).update(chs)
    out = {}
    for nid, chs in touched.items():
        for ch in chs:
            v = rest(nid, ch); seq = []
            for t, ease, vals in keys:
                named = nid in vals
                if nid in free and not named and t not in (0.0, 1.0):
                    continue
                v = vals.get(nid, {}).get(ch, v)
                seq.append((t, v, free.get(nid, ease)))
            out.setdefault(nid, {})[ch] = seq
    return dur, out


def bez(p, x):
    x1, y1, x2, y2 = p
    if (x1, y1, x2, y2) == (0, 0, 1, 1):
        return x
    lo, hi = 0.0, 1.0
    for _ in range(40):
        t = (lo + hi) / 2
        bx = 3 * (1 - t) ** 2 * t * x1 + 3 * (1 - t) * t * t * x2 + t ** 3
        lo, hi = (t, hi) if bx < x else (lo, t)
    t = (lo + hi) / 2
    return 3 * (1 - t) ** 2 * t * y1 + 3 * (1 - t) * t * t * y2 + t ** 3


def value_at(seq, t):
    if t <= seq[0][0]:
        return seq[0][1]
    for (t0, v0, e), (t1, v1, _) in zip(seq, seq[1:]):
        if t0 <= t <= t1:
            u = 0 if t1 == t0 else (t - t0) / (t1 - t0)
            return v0 + (v1 - v0) * bez(EASE[e], u)
    return seq[-1][1]


def pose_at(name, phase):
    _, tr = tracks(name)
    return {nid: {ch: value_at(seq, phase) for ch, seq in chs.items()} for nid, chs in tr.items()}


def node_ch(pose, nid, ch):
    return (pose or {}).get(nid, {}).get(ch, rest(nid, ch))


def transform_of(pose, nid):
    tx, ty, rot = node_ch(pose, nid, "tx"), node_ch(pose, nid, "ty"), node_ch(pose, nid, "rot")
    s, sx, sy = node_ch(pose, nid, "s"), node_ch(pose, nid, "sx"), node_ch(pose, nid, "sy")
    return tx, ty, rot, s * sx, s * sy


# ── the figure as SVG: animated by CSS classes, or posed by attributes ──────────────────────────────────────
def shape_svg(sh):
    k = sh[0]
    if k == "rect":
        _, x, y, w, h, rx, fill = sh
        return f'<rect class="{fill}" x="{f2(x)}" y="{f2(y)}" width="{f2(w)}" height="{f2(h)}" rx="{f2(rx)}"/>'
    if k == "circle":
        _, cx, cy, r, fill = sh
        return f'<circle class="{fill}" cx="{f2(cx)}" cy="{f2(cy)}" r="{f2(r)}"/>'
    if k == "ring":
        _, cx, cy, r, w, fill = sh
        return f'<circle class="{fill}-s" cx="{f2(cx)}" cy="{f2(cy)}" r="{f2(r)}" fill="none" stroke-width="{f2(w)}"/>'
    if k == "band":
        _, cx, cy, r, w, a0, a1, fill = sh
        return f'<path class="{fill}" d="{band_d(cx, cy, r, w, a0, a1)}"/>'
    raise ValueError(k)


def tree_svg(tree, pose=None, posed=False, clip_ground=True):
    if tree[0] != "node":
        return shape_svg(tree)
    _, nid, at, items = tree
    inner = "".join(tree_svg(it, pose, posed) for it in items)
    if nid == "groundclip":
        return f'<g clip-path="url(#gclip)">{inner}</g>'
    attr = ""
    if posed:
        tx, ty, rot, sx, sy = transform_of(pose, nid)
        op = node_ch(pose, nid, "op")
        tr = []
        if tx or ty: tr.append(f"translate({f2(tx)} {f2(ty)})")
        if rot: tr.append(f"rotate({f2(rot)})")
        if sx != 1 or sy != 1: tr.append(f"scale({f2(sx)} {f2(sy)})")
        attr = (f' transform="{" ".join(tr)}"' if tr else "") + (f' opacity="{f2(op)}"' if op != 1 else "")
        if op <= 0:
            return ""
    g = f'<g class="n-{nid}"{attr}>{inner}</g>'
    return g if at == (0, 0) else f'<g transform="translate({f2(at[0])} {f2(at[1])})">{g}</g>'


def figure_svg(pose=None, posed=False, cls="fig", w=None, standalone=False, style="", bg=None):
    vb = " ".join(f2(v) for v in VIEW)
    props = "".join(tree_svg(p, pose, posed) for p in PROPS)
    defs = (f'<defs><clipPath id="gclip"><rect x="{f2(GCLIP[0])}" y="{f2(GCLIP[1])}" width="{f2(GCLIP[2])}" '
            f'height="{f2(GCLIP[3])}"/></clipPath></defs>')
    size = f' width="{w}" height="{w}"' if w else ""
    xmlns = ' xmlns="http://www.w3.org/2000/svg"' if standalone else ""
    bgr = f'<rect class="bg" x="{f2(VIEW[0])}" y="{f2(VIEW[1])}" width="{f2(VIEW[2])}" height="{f2(VIEW[3])}"/>' if bg else ""
    return (f'<svg{xmlns} class="{cls}" viewBox="{vb}"{size} role="img">{style}{defs}{bgr}{props}'
            f'{tree_svg(FIGURE, pose, posed)}</svg>')


def css_for(name, scope):
    """The loop as CSS: one @keyframes per node; durations scale with --spd, a frozen phase with --ph."""
    dur, tr = tracks(name)
    out = []
    for nid, chs in tr.items():
        times = sorted({t for seq in chs.values() for t, _, _ in seq})
        frames = []
        for t in times:
            vals = {ch: next(v for tt, v, _ in seq if tt == t) for ch, seq in chs.items()}
            ease = next(e for tt, _, e in next(iter(chs.values())) if tt == t)
            g = lambda ch: vals.get(ch, rest(nid, ch))
            props = []
            if any(c in chs for c in ("tx", "ty", "rot", "s", "sx", "sy")) or "rot" in REST.get(nid, {}):
                tx, ty, rot = g("tx"), g("ty"), g("rot")
                s = g("s")
                props.append(f"transform:translate({f2(tx)}px,{f2(ty)}px) rotate({f2(rot)}deg) "
                             f"scale({f2(g('sx') * s)},{f2(g('sy') * s)})")
            if "op" in chs:
                props.append(f"opacity:{f2(g('op'))}")
            props.append(f"animation-timing-function:cubic-bezier({','.join(f2(v) for v in EASE[ease])})")
            frames.append(f"{f2(t * 100)}%{{{';'.join(props)}}}")
        kf = f"k-{name}-{nid}"
        out.append(f"@keyframes {kf}{{{''.join(frames)}}}")
        out.append(f"{scope} .n-{nid}{{animation:{kf} calc({dur}s * var(--spd,1)) infinite;"
                   f"animation-delay:calc({dur}s * var(--spd,1) * var(--ph,0) * -1);animation-play-state:var(--play,running)}}")
    return "\n".join(out)


def rest_css(scope=".fig"):
    out = []
    for nid, chs in REST.items():
        props = []
        if "rot" in chs:
            props.append(f"transform:rotate({f2(chs['rot'])}deg)")
        if "op" in chs:
            props.append(f"opacity:{f2(chs['op'])}")
        out.append(f"{scope} .n-{nid}{{{';'.join(props)}}}")
    return "\n".join(out)


FIG_BASE_CSS = """.fig .fg{fill:var(--fig-fg,#fbfcfc)}.fig .head{fill:var(--fig-head,#7ecfad)}.fig .acc{fill:var(--fig-acc,#7ecfad)}
.fig .acc-s{stroke:var(--fig-acc,#7ecfad)}.fig .bg{fill:var(--fig-bg,#1b5e4a)}.fig g{transform-box:view-box}"""


def anim_svg_file(name, light=False):
    fg, head, bg = (TILE, MINT, WHITE) if light else (WHITE, MINT, TILE)
    style = (f"<style>.fig{{--fig-fg:{fg};--fig-head:{head};--fig-acc:{MINT};--fig-bg:{bg}}}"
             f"{FIG_BASE_CSS}\n{rest_css()}\n{css_for(name, '.fig')}</style>")
    return figure_svg(standalone=True, style=style, bg=True)


# ── the same figure, rasterized (GIF frames) ─────────────────────────────────────────────────────────────────
def mat_mul(a, b):
    return (a[0] * b[0] + a[2] * b[1], a[1] * b[0] + a[3] * b[1], a[0] * b[2] + a[2] * b[3], a[1] * b[2] + a[3] * b[3],
            a[0] * b[4] + a[2] * b[5] + a[4], a[1] * b[4] + a[3] * b[5] + a[5])


def mat_of(tx, ty, rot, sx, sy):
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return (c * sx, s * sx, -s * sy, c * sy, tx, ty)


def apply(m, p):
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def raster_tree(tree, m, pose, layer_draw, colours, opacity, layers, clip=None):
    if tree[0] != "node":
        k = tree[0]
        if k == "rect":
            _, x, y, w, h, rx, fill = tree; poly = rr_poly(x, y, w, h, rx)
        elif k == "circle":
            _, cx, cy, r, fill = tree; poly = circ_poly(cx, cy, r)
        elif k == "band":
            _, cx, cy, r, w, a0, a1, fill = tree; poly = band_poly(cx, cy, r, w, a0, a1)
        elif k == "ring":
            _, cx, cy, r, w, fill = tree
            poly = circ_poly(cx, cy, r + w / 2, 60) ; hole = circ_poly(cx, cy, r - w / 2, 60)
            layers.append(("poly", [apply(m, p) for p in poly], colours[fill], opacity, clip))
            layers.append(("hole", [apply(m, p) for p in hole], None, opacity, clip))
            return
        layers.append(("poly", [apply(m, p) for p in poly], colours[fill], opacity, clip))
        return
    _, nid, at, items = tree
    if nid == "groundclip":
        clip = (GCLIP[0], GCLIP[1], GCLIP[0] + GCLIP[2], GCLIP[1] + GCLIP[3])
    m = mat_mul(m, (1, 0, 0, 1, at[0], at[1]))
    tx, ty, rot, sx, sy = transform_of(pose, nid)
    m = mat_mul(m, mat_of(tx, ty, rot, sx, sy))
    op = opacity * node_ch(pose, nid, "op")
    if op <= 0.001:
        return
    for it in items:
        raster_tree(it, m, pose, layer_draw, colours, op, layers, clip)


def render_frame(pose, px=160, light=False, ss=4):
    fg, head, bg = (TILE, MINT, WHITE) if light else (WHITE, MINT, TILE)
    colours = {"fg": hex_rgb(fg), "head": hex_rgb(head), "acc": hex_rgb(MINT), "bg": hex_rgb(bg)}
    S = px * ss
    k = S / VIEW[2]
    base = (k, 0, 0, k, -VIEW[0] * k, -VIEW[1] * k)
    layers = []
    for p in PROPS:
        raster_tree(p, base, pose, None, colours, 1.0, layers)
    raster_tree(FIGURE, base, pose, None, colours, 1.0, layers)
    im = Image.new("RGB", (S, S), hex_rgb(bg))
    dr = ImageDraw.Draw(im)
    for kind, poly, col, op, clip in layers:
        if op >= 0.999 and not clip:                      # the common case: straight onto the frame
            dr.polygon(poly, fill=hex_rgb(bg) if kind == "hole" else col)
            continue
        lay = Image.new("L", (S, S), 0)
        ImageDraw.Draw(lay).polygon(poly, fill=255)
        if clip:
            cm = Image.new("L", (S, S), 0)
            ImageDraw.Draw(cm).rectangle([apply(base, (clip[0], clip[1])), apply(base, (clip[2], clip[3]))], fill=255)
            lay = Image.composite(lay, Image.new("L", (S, S), 0), cm)
        if op < 1:
            lay = lay.point(lambda v: int(v * op))
        if kind == "hole":
            im.paste(Image.new("RGB", (S, S), hex_rgb(bg)), (0, 0), lay)
        else:
            im.paste(Image.new("RGB", (S, S), col), (0, 0), lay)
    return im.resize((px, px), Image.LANCZOS)


def write_gif(name, path, px=160, fps=20, light=False, once=False):
    """The loop as a GIF; once=True plays it one time and stays on its last frame (a mail's header: no loop extension)."""
    dur, _ = tracks(name)
    n = max(2, round(dur * fps))
    frames = [render_frame(pose_at(name, i / n), px, light) for i in range(n)]
    pal = Image.new("P", (1, 1))
    # one palette for the whole loop, made of the three colours and their blends only
    strip = Image.new("RGB", (px, px * min(n, 8)))
    for i in range(min(n, 8)):
        strip.paste(frames[i * n // min(n, 8)], (0, i * px))
    pal = strip.quantize(colors=32, method=Image.Quantize.MEDIANCUT)
    q = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    if once:
        q[0].save(path, save_all=True, append_images=q[1:], duration=round(1000 / fps), optimize=True, disposal=1)
    else:
        q[0].save(path, save_all=True, append_images=q[1:], duration=round(1000 / fps), loop=0, optimize=True, disposal=1)
    return n


# ── the poses of the sheet ──────────────────────────────────────────────────────────────────────────────────
SHEET_POSES = [
    ("הקו", "the line", ("transform", 0.0)),
    ("הראש יוצא", "the head", ("transform", 0.20)),
    ("הרגליים", "the legs", ("transform", 0.27)),
    ("הידיים", "the arms", ("transform", 0.33)),
    ("הדמות", "him", None),
    ("תא-דה", "ta-da", ("transform", 0.46)),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=str(HERE.parents[2]))
    ap.add_argument("--out", default=str(HERE))
    ap.add_argument("--gif-px", type=int, default=160)
    a = ap.parse_args()
    root = pathlib.Path(a.root); out = pathlib.Path(a.out)
    for sub in ("svg", "anim", "png"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    today = read_today(root / "platform-base/bina-ui/brand/logo.svg")
    M = measure(today)
    # proof the writer speaks today's dialect: today's 0, re-drawn from the measured numbers, equals the file's
    o, i = today["outer"], today["inner"]
    redrawn = rpath(*o) + rpath(i[0], i[1], i[2], i[3], i[4], cw=False)
    num = lambda s: [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", s)]
    same_shape = re.sub(r"-?\d+(?:\.\d+)?", "#", redrawn) == re.sub(r"-?\d+(?:\.\d+)?", "#", today["path_d"])
    # today's file was written from unrounded floats (caps 0.27 u = 19.2375): the last digit may differ by one
    M["writer_matches_today"] = same_shape and max(abs(p - q) for p, q in zip(num(redrawn), num(today["path_d"]))) <= 0.0101
    files = {
        "svg/logo.svg": office_svg(M), "svg/favicon.svg": office_svg(M), "svg/logo-dark.svg": office_svg(M),
        "svg/mark-full.svg": office_svg(M, full_bleed=True), "svg/mark-inline.svg": office_svg(M, inline=True),
        "svg/azaria-mark.svg": azaria_svg(M), "svg/azaria-mark-full.svg": azaria_svg(M, full_bleed=True),
        "svg/azaria-mark-inline.svg": azaria_svg(M, inline=True),
        "svg/today-logo.svg": today["svg"],
        # the owner's pick (msg 3818): the official mark, 75%, and the round-frame one, 50%, of both marks
        "svg/official.svg": office_svg(M, ratio=OFFICIAL), "svg/official-inline.svg": office_svg(M, inline=True, ratio=OFFICIAL),
        "svg/official-round.svg": office_svg(M, ratio=ROUND),
        "svg/azaria-official.svg": azaria_svg(M, ratio=OFFICIAL),
        "svg/azaria-official-inline.svg": azaria_svg(M, inline=True, ratio=OFFICIAL),
        "svg/azaria-round.svg": azaria_svg(M, ratio=ROUND),
    }
    for name in ANIMS:
        files[f"anim/{name}.svg"] = anim_svg_file(name)
        files[f"anim/{name}-light.svg"] = anim_svg_file(name, light=True)
    css = FIG_BASE_CSS + "\n" + rest_css() + "\n" + "\n".join(css_for(n, f".a-{n}") for n in ANIMS)
    files["anim/character.css"] = css
    for rel, txt in files.items():
        (out / rel).write_text(txt, encoding="utf-8", newline="\n")
    for name in ANIMS:
        write_gif(name, out / "anim" / f"{name}.gif", a.gif_px)
        write_gif(name, out / "anim" / f"{name}-light.gif", a.gif_px, light=True)
    render_mark_png("azaria", M, 640, full_bleed=True).convert("RGB").save(out / "png/azaria-avatar-640.jpg", quality=95)
    render_mark_png("office", M, 512).save(out / "png/logo-512.png")
    render_mark_png("azaria", M, 512).save(out / "png/azaria-512.png")
    for kind, official, round_ in (("office", "official", "official-round"), ("azaria", "azaria-official", "azaria-round")):
        render_mark_png(kind, M, 512, ratio=OFFICIAL).save(out / f"png/{official}-512.png")
        render_mark_png(kind, M, 640, ratio=ROUND).convert("RGB").save(out / f"png/{round_}-640.jpg", quality=95)
    rep = {
        "U": M["U"], "tile_side_u": M["side"] / M["U"], "tile_rx_pct": 100 * M["tile_rx"] / M["side"], "cap_u": M["cap"] / M["U"],
        "today": {"medians_u": M["today"]["medians"], "rule_reproduces_today_px": M["today"]["rule_err"],
                  "ink_u2": M["today"]["ink"], "clearance_u": M["today"]["clear"]},
        "new": {"medians_u": M["new"]["medians"], "ink_u2": M["new"]["ink"], "clearance_u": M["new"]["clear"],
                "bbox": M["new"]["bbox"], "els": M["new"]["els"]},
        "pure_rotation_ink_offset_u": M["pure"]["off"],
        "writer_matches_today": M["writer_matches_today"],
        "anims": {n: {"seconds": ANIMS[n][0], "keys": len(ANIMS[n][1])} for n in ANIMS},
    }
    (out / "measure.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    print(json.dumps(rep, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
