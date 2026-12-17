"""kolnoa/paper.py — the 2.5D cut-paper look, drawn as vector SVG in the brand's own tokens.

Every colour is a CSS variable read from the brand file (its light block, below); the shapes name roles (C["navy"],
shade(C["teal"], 70)), never a hex (G82). Depth comes from layered
cut-outs, each with a soft drop shadow whose offset grows with its distance from the back (d1 … d4), a warm paper
grain over the whole frame, and a light edge on every cut. Faces are a pair of dots and a line: never realistic.

A drawing is a string of SVG for a 1920x1080 stage. Anything a film animates is an INNER <g> with an id and a
style: the outer group places it (transform attribute), the inner one moves (CSS), so the two never fight.

THE BRAND (DGO-2629). By default the office's own palette, Olive Grove (platform-base/bina-ui/theme-tokens.css). An
office that films in a brand of its own (a client's) names its file and font in its .env: KOLNOA_BRAND_CSS and
KOLNOA_BRAND_FONT (a .ttf, faced as «Heebo»). A brand file that names the roles itself (--x-navy …) is read as it is;
the palette names its own hues, and ROLES says which hue plays which role — so no colour is written here.
"""
import math
import os
import random
import re
from html import escape
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def _brand_path(name):
    """a brand file the office's .env names: relative to the checkout, resolved ONCE — the page's file:// address and
    the render container's mount (tools.py) are this same path; None when unset"""
    v = os.environ.get(name, "").strip()
    if not v:
        return None
    p = Path(v)
    return (p if p.is_absolute() else REPO / p).resolve()


BRAND_CSS = _brand_path("KOLNOA_BRAND_CSS") or REPO / "platform-base/bina-ui/theme-tokens.css"
FONT = _brand_path("KOLNOA_BRAND_FONT")
W, H = 1920, 1080

# a role → the palette's hue that plays it, for a brand file that does not name the roles (the office's palette)
ROLES = {
    "x-navy": "mark-tile", "x-navy-2": "accent-d", "x-navy-mut": "muted", "x-navy-line": "side-line",
    "x-navy-ink": "side-ink", "x-logo": "mark-tile",
    "x-teal": "sky", "x-teal-d": "sky-d", "x-teal-soft": "sky-soft", "x-teal-line": "sky-line",
    "x-amber": "lime", "x-amber-d": "lime-d", "x-amber-soft": "lime-soft", "x-amber-line": "lime-line",
    "x-mint": "olive", "x-mint-d": "olive-d", "x-mint-line": "olive-line", "x-err": "plum", "x-err-soft": "plum-soft",
}


def tokens(path=None):
    """the --x-* tokens of the LIGHT block of the brand file, and the plain roles beside them (--bg, --ink…)"""
    path = path or BRAND_CSS
    text = Path(path).read_text(encoding="utf-8")
    m = re.search(r':root,:root\[data-theme="light"\]\{(.*?)\n\}', text, re.S)
    block = m.group(1) if m else text
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    out = {}
    for k, v in re.findall(r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\))", block):
        out[k] = v
    for role, hue in ROLES.items():
        if role not in out and hue in out:
            out[role] = out[hue]
    return out


def root_css(path=None):
    path = path or BRAND_CSS
    t = tokens(path)
    if not {"x-navy", "x-teal", "x-amber"} <= set(t):
        raise ValueError(f"{path}: the brand tokens --x-navy, --x-teal and --x-amber are missing")
    vars_ = ";".join(f"--{k}:{v}" for k, v in t.items())
    if FONT and not FONT.is_file():
        raise ValueError(f"KOLNOA_BRAND_FONT: {FONT} is not a file")
    face = (f'@font-face{{font-family:"Heebo";src:url("file://{FONT}") format("truetype");font-weight:100 900}}\n'
            if FONT else "")
    return face + f":root{{{vars_}}}"


# the roles a drawing uses — each one a token
C = {k: f"var(--{v})" for k, v in {
    "navy": "x-navy", "navy2": "x-navy-2", "navymut": "x-navy-mut", "navyline": "x-navy-line", "navyink": "x-navy-ink",
    "logo": "x-logo", "teal": "x-teal", "teald": "x-teal-d", "tealsoft": "x-teal-soft", "teall": "x-teal-line",
    "amber": "x-amber", "amberd": "x-amber-d", "ambersoft": "x-amber-soft", "amberl": "x-amber-line",
    "mint": "x-mint", "mintd": "x-mint-d", "mintl": "x-mint-line", "err": "x-err", "errsoft": "x-err-soft",
    "bg": "bg", "white": "surface", "paper": "surface-2", "ink": "ink", "muted": "muted", "line": "line",
}.items()}
SKIN = [C["ambersoft"], C["amberl"], "color-mix(in srgb,var(--x-amber-line) 70%,var(--x-amber-d))"]


def shade(c, pct=75, to="var(--x-navy)"):
    """c darkened toward the navy (pct = how much of c is left)"""
    return f"color-mix(in srgb,{c} {pct}%,{to})"


def tint(c, pct=60):
    return f"color-mix(in srgb,{c} {pct}%,var(--surface))"


def f(c, extra=""):
    return f'style="fill:{c};{extra}"'


# ── the defs every frame carries ──────────────────────────────────────────────────────────────────
def defs(uid="p"):
    sh = ""
    for i, (dy, sd, op) in enumerate([(3, 2.5, .22), (7, 5, .26), (12, 8, .28), (20, 13, .30)], 1):
        sh += (f'<filter id="{uid}d{i}" x="-20%" y="-20%" width="140%" height="160%">'
               f'<feDropShadow dx="0" dy="{dy}" stdDeviation="{sd}" style="flood-color:var(--x-navy);flood-opacity:{op}"/>'
               f'<feDropShadow dx="0" dy="-1.2" stdDeviation=".3" style="flood-color:var(--surface);flood-opacity:.35"/></filter>')
    sky = ""
    for name, stops in {
        "night": [(0, "x-navy"), (.7, "x-navy-2"), (1, "x-navy-line")],
        "predawn": [(0, "x-navy"), (.55, "x-navy-2"), (.85, "x-teal-d"), (1, "x-amber-line")],
        "dawn": [(0, "x-navy-2"), (.45, "x-teal-d"), (.78, "x-amber-line"), (1, "x-amber")],
        "golden": [(0, "x-teal-line"), (.5, "x-amber-soft"), (1, "x-amber-line")],
        "day": [(0, "x-teal-line"), (.6, "x-teal-soft"), (1, "surface")],
    }.items():
        st = "".join(f'<stop offset="{o}" style="stop-color:var(--{v})"/>' for o, v in stops)
        sky += f'<linearGradient id="{uid}sky-{name}" x1="0" y1="0" x2="0" y2="1">{st}</linearGradient>'
    glow = (f'<radialGradient id="{uid}glow"><stop offset="0" style="stop-color:var(--x-amber);stop-opacity:.55"/>'
            f'<stop offset="1" style="stop-color:var(--x-amber);stop-opacity:0"/></radialGradient>'
            f'<radialGradient id="{uid}tglow"><stop offset="0" style="stop-color:var(--x-teal-line);stop-opacity:.7"/>'
            f'<stop offset="1" style="stop-color:var(--x-teal-line);stop-opacity:0"/></radialGradient>'
            f'<radialGradient id="{uid}vig" cx=".5" cy=".5" r=".75"><stop offset=".6" style="stop-color:var(--x-navy);stop-opacity:0"/>'
            f'<stop offset="1" style="stop-color:var(--x-navy);stop-opacity:.35"/></radialGradient>')
    grain = (f'<filter id="{uid}grain" x="0" y="0" width="100%" height="100%"><feTurbulence type="fractalNoise" '
             f'baseFrequency=".85" numOctaves="2" seed="7"/><feColorMatrix values="0 0 0 0 .35  0 0 0 0 .25  0 0 0 0 .12  '
             f'0 0 0 .10 0"/></filter>')
    return f"<defs>{sh}{sky}{glow}{grain}</defs>"


def finish(uid="p"):
    """the paper grain and a soft vignette, over everything"""
    return (f'<rect width="{W}" height="{H}" filter="url(#{uid}grain)" style="mix-blend-mode:multiply"/>'
            f'<rect width="{W}" height="{H}" fill="url(#{uid}vig)"/>')


def frame(body, uid="p", vb=f"0 0 {W} {H}", extra=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" preserveAspectRatio="xMidYMid slice" {extra}>'
            f"{defs(uid)}{body}{finish(uid)}</svg>")


def layer(body, depth=2, uid="p", id_=None, style="", transform=""):
    i = f' id="{id_}"' if id_ else ""
    t = f' transform="{transform}"' if transform else ""
    return f'<g{i}{t} filter="url(#{uid}d{depth})"><g style="{style}">{body}</g></g>'


def anim(body, id_, style="", transform="", origin=None):
    """an inner group that moves: placed by `transform`, animated by `style`; origin = 'x% y%' on its own box"""
    o = f"transform-box:fill-box;transform-origin:{origin};" if origin else ""
    t = f' transform="{transform}"' if transform else ""
    return f'<g{t}><g id="{id_}" style="{o}{style}">{body}</g></g>'


# ── text ──────────────────────────────────────────────────────────────────────────────────────────
def text(x, y, s, size=40, color=None, weight=700, anchor="middle", extra=""):
    color = color or C["ink"]
    return (f'<text x="{x}" y="{y}" direction="rtl" text-anchor="{anchor}" '
            f'style="font-family:Heebo;font-size:{size}px;font-weight:{weight};fill:{color};{extra}">{escape(s)}</text>')


# ── sky, land, city ───────────────────────────────────────────────────────────────────────────────
def sky(kind="night", uid="p"):
    return f'<rect width="{W}" height="{H}" fill="url(#{uid}sky-{kind})"/>'


def stars(n=60, seed=1, ymax=600, color=None):
    r = random.Random(seed)
    color = color or C["amberl"]
    s = ""
    for _ in range(n):
        x, y, rr = r.uniform(0, W), r.uniform(0, ymax), r.choice([1.5, 2, 2.5, 3.5])
        s += f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{rr}" {f(color, f"opacity:{r.uniform(.4, .95):.2f}")}/>'
    return s


def moon(x, y, r=60):
    return (f'<circle cx="{x}" cy="{y}" r="{r * 2.4}" fill="url(#pglow)" opacity=".35"/>'
            f'<path d="M{x} {y - r} a{r} {r} 0 1 0 {r * .01} {2 * r} a{r * .78} {r * .82} 0 1 1 0 {-2 * r}z" '
            f'{f(C["ambersoft"])}/>')


def sun(x, y, r=90, color=None):
    color = color or C["amber"]
    return (f'<circle cx="{x}" cy="{y}" r="{r * 3}" fill="url(#pglow)"/>'
            f'<circle cx="{x}" cy="{y}" r="{r}" {f(color)}/>'
            f'<circle cx="{x}" cy="{y}" r="{r * .78}" {f(tint(color, 70))}/>')


def hills(y, color, seed=1, amp=60, n=5, h=H):
    r = random.Random(seed)
    pts = [(0, y)]
    step = W / n
    d = f"M0 {h} L0 {y} "
    for i in range(n):
        x0 = i * step
        cy = y - r.uniform(.3, 1) * amp
        d += f"Q{x0 + step / 2:.0f} {cy:.0f} {x0 + step:.0f} {y + r.uniform(-.2, .2) * amp:.0f} "
    d += f"L{W} {h} Z"
    del pts
    return f'<path d="{d}" {f(color)}/>'


def city(base, color, seed=3, n=14, hmin=140, hmax=420, lit=None, lit_share=.25, x0=-40, x1=W + 40, win=C["amberl"]):
    """a row of cut-paper buildings standing on y=base; lit windows in `win`; returns the svg"""
    r = random.Random(seed)
    s, x = "", x0
    lit = lit_share if lit is None else lit
    while x < x1:
        w = r.uniform(90, 190)
        h = r.uniform(hmin, hmax)
        s += f'<rect x="{x:.0f}" y="{base - h:.0f}" width="{w:.0f}" height="{h + 4:.0f}" {f(color)}/>'
        if r.random() < .3:  # a roof shape
            s += f'<path d="M{x:.0f} {base - h:.0f} l{w / 2:.0f} {-r.uniform(20, 50):.0f} l{w / 2:.0f} {r.uniform(20, 50):.0f}z" {f(color)}/>'
        cols, rows = max(1, int(w // 38)), max(1, int(h // 52))
        for c in range(cols):
            for rr in range(rows - 1):
                if r.random() < lit:
                    wx = x + 14 + c * (w - 20) / cols
                    wy = base - h + 22 + rr * 52
                    s += f'<rect x="{wx:.0f}" y="{wy:.0f}" width="16" height="24" rx="2" {f(win)}/>'
        x += w + r.uniform(-10, 18)
    return s


def ground(y, color, h=H):
    return f'<rect x="-50" y="{y}" width="{W + 100}" height="{h - y + 50}" {f(color)}/>'


# ── interiors and props ───────────────────────────────────────────────────────────────────────────
def window_frame(x, y, w, h, inner, uid="p", cid="win", frame_c=None):
    """a window showing `inner` (drawn in stage coordinates), clipped to the pane"""
    frame_c = frame_c or C["white"]
    return (f'<clipPath id="{uid}{cid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/></clipPath>'
            f'<g clip-path="url(#{uid}{cid})">{inner}</g>'
            f'<rect x="{x - 14}" y="{y - 14}" width="{w + 28}" height="{h + 28}" rx="14" style="fill:none;stroke:{frame_c};stroke-width:20"/>'
            f'<rect x="{x + w / 2 - 6}" y="{y}" width="12" height="{h}" {f(frame_c)}/>'
            f'<rect x="{x}" y="{y + h / 2 - 6}" width="{w}" height="12" {f(frame_c)}/>')


def desk(x, y, w=760, color=None):
    color = color or C["amberd"]
    return (f'<rect x="{x}" y="{y}" width="{w}" height="34" rx="6" {f(color)}/>'
            f'<rect x="{x + 30}" y="{y + 30}" width="30" height="{H - y}" {f(shade(color, 80))}/>'
            f'<rect x="{x + w - 60}" y="{y + 30}" width="30" height="{H - y}" {f(shade(color, 80))}/>'
            f'<rect x="{x + w - 300}" y="{y + 34}" width="230" height="170" rx="6" {f(shade(color, 88))}/>'
            f'<rect x="{x + w - 210}" y="{y + 90}" width="50" height="10" rx="5" {f(C["amberl"])}/>')


def lamp(x, y, on=True, id_=None):
    glow = f'<circle cx="{x + 120}" cy="{y + 120}" r="300" fill="url(#pglow)"/>' if on else ""
    g = (f'{glow}<rect x="{x - 40}" y="{y + 210}" width="80" height="16" rx="8" {f(C["navy2"])}/>'
         f'<path d="M{x} {y + 212} L{x + 40} {y + 60} L{x + 110} {y + 20}" style="fill:none;stroke:{C["navy2"]};stroke-width:12;stroke-linecap:round"/>'
         f'<path d="M{x + 70} {y - 20} l110 40 l-30 70 z" {f(C["teal"])}/>'
         f'<path d="M{x + 150} {y + 90} l-28 -12" style="stroke:{C["amberl"]};stroke-width:6"/>')
    return f'<g id="{id_}">{g}</g>' if id_ else g


def paper_sheet(x, y, w=150, h=200, rot=0, lines=5, color=None, stamp=None):
    color = color or C["white"]
    s = f'<g transform="translate({x},{y}) rotate({rot})"><rect x="{-w / 2}" y="{-h / 2}" width="{w}" height="{h}" rx="4" {f(color)}/>'
    for i in range(lines):
        lw = w * (.7 if i % 3 else .5)
        s += f'<rect x="{-w / 2 + 16}" y="{-h / 2 + 24 + i * (h - 50) / max(lines, 1)}" width="{lw}" height="8" rx="4" {f(C["line"])}/>'
    if stamp:
        s += f'<rect x="{w / 2 - 66}" y="{h / 2 - 46}" width="52" height="30" rx="5" style="fill:none;stroke:{stamp};stroke-width:4"/>'
    return s + "</g>"


def paper_pile(x, y, n=14, seed=4, spread=90, mess=14):
    r = random.Random(seed)
    s = ""
    for i in range(n):
        s += paper_sheet(x + r.uniform(-spread, spread), y - i * 7, 170, 120, r.uniform(-mess, mess), 3)
    return s


def mug(x, y, color=None):
    color = color or C["teal"]
    return (f'<rect x="{x}" y="{y}" width="56" height="64" rx="10" {f(color)}/>'
            f'<path d="M{x + 54} {y + 14} q30 4 0 34" style="fill:none;stroke:{color};stroke-width:9"/>')


def clock(x, y, r=70, h=11, m=40, id_hand=None):
    ha, ma = (h % 12 + m / 60) * 30, m * 6
    hand = (f'<line x1="{x}" y1="{y}" x2="{x + r * .5 * math.sin(math.radians(ha)):.1f}" y2="{y - r * .5 * math.cos(math.radians(ha)):.1f}" '
            f'style="stroke:{C["navy"]};stroke-width:8;stroke-linecap:round"/>')
    mhand = (f'<line x1="{x}" y1="{y}" x2="{x}" y2="{y - r * .78}" style="stroke:{C["navy"]};stroke-width:5;stroke-linecap:round"/>')
    mh = anim(mhand, id_hand, origin="50% 100%", transform=f"rotate({ma} {x} {y})") if id_hand else \
        f'<g transform="rotate({ma} {x} {y})">{mhand}</g>'
    ticks = "".join(f'<line x1="{x + r * .82 * math.sin(i * math.pi / 6):.1f}" y1="{y - r * .82 * math.cos(i * math.pi / 6):.1f}" '
                    f'x2="{x + r * .92 * math.sin(i * math.pi / 6):.1f}" y2="{y - r * .92 * math.cos(i * math.pi / 6):.1f}" '
                    f'style="stroke:{C["navymut"]};stroke-width:5"/>' for i in range(12))
    return (f'<circle cx="{x}" cy="{y}" r="{r + 10}" {f(C["teald"])}/><circle cx="{x}" cy="{y}" r="{r}" {f(C["white"])}/>'
            f'{ticks}{hand}{mh}<circle cx="{x}" cy="{y}" r="7" {f(C["amber"])}/>')


def shelf_unit(x, y, w=520, h=560, rows=4, seed=5, empty_row=None, colors=None):
    """a store shelf with product boxes and bottles; empty_row leaves one row bare"""
    r = random.Random(seed)
    colors = colors or [C["teal"], C["amber"], C["teall"], C["navymut"], C["mintl"], C["amberl"], C["teald"]]
    s = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" {f(shade(C["amberd"], 85))}/>'
    s += f'<rect x="{x + 14}" y="{y + 14}" width="{w - 28}" height="{h - 28}" {f(C["amberl"])}/>'
    rh = (h - 28) / rows
    for i in range(rows):
        by = y + 14 + (i + 1) * rh
        s += f'<rect x="{x + 6}" y="{by - 12}" width="{w - 12}" height="16" rx="3" {f(shade(C["amberd"], 80))}/>'
        if i == empty_row:
            continue
        px = x + 26
        while px < x + w - 70:
            kind = r.random()
            c = r.choice(colors)
            if kind < .55:
                bw, bh = r.uniform(44, 70), r.uniform(rh * .45, rh * .75)
                s += f'<rect x="{px:.0f}" y="{by - 12 - bh:.0f}" width="{bw:.0f}" height="{bh:.0f}" rx="4" {f(c)}/>'
                s += f'<rect x="{px + 8:.0f}" y="{by - 12 - bh * .6:.0f}" width="{bw - 16:.0f}" height="{bh * .25:.0f}" rx="3" {f(C["white"], "opacity:.8")}/>'
            else:
                bw, bh = 30, rh * .68
                s += (f'<path d="M{px:.0f} {by - 12:.0f} v{-bh * .6:.0f} q0 -14 9 -20 v{-bh * .2:.0f} h12 v{bh * .2:.0f} '
                      f'q9 6 9 20 v{bh * .6:.0f}z" {f(c)}/>')
            px += bw + r.uniform(6, 14)
    return s


def crate(x, y, w=150, h=110, color=None, label=None):
    color = color or C["amberd"]
    s = (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" {f(color)}/>'
         f'<rect x="{x}" y="{y + h * .45}" width="{w}" height="12" {f(shade(color, 80))}/>'
         f'<rect x="{x + 10}" y="{y + 10}" width="{w - 20}" height="{h * .3}" rx="4" {f(tint(color, 55))}/>')
    if label:
        s += text(x + w / 2, y + h * .82, label, 26, C["white"], 800)
    return s


def truck(x, y, s=1.0, label="", body=None, id_=None):
    body = body or C["white"]
    g = (f'<rect x="0" y="-230" width="420" height="200" rx="14" {f(body)}/>'
         f'<rect x="0" y="-80" width="420" height="22" {f(C["teal"])}/>'
         f'<path d="M420 -170 h110 l70 80 v60 h-180z" {f(C["teal"])}/>'
         f'<path d="M440 -150 h80 l46 54 h-126z" {f(C["tealsoft"])}/>'
         f'<rect x="-6" y="-36" width="610" height="20" rx="8" {f(C["navy2"])}/>')
    for wx in (90, 480):
        g += f'<circle cx="{wx}" cy="-14" r="44" {f(C["navy"])}/><circle cx="{wx}" cy="-14" r="18" {f(C["navymut"])}/>'
    if label:
        g += text(210, -140, label, 44, C["navy"], 800)
    g = f'<g transform="translate({x},{y}) scale({s})">{g}</g>'
    return f'<g id="{id_}">{g}</g>' if id_ else g


def awning(x, y, w=700, a=None, b=None, n=7):
    a, b = a or C["teal"], b or C["white"]
    s = ""
    sw = w / n
    for i in range(n):
        c = a if i % 2 == 0 else b
        s += f'<path d="M{x + i * sw:.0f} {y} h{sw:.0f} v70 q{-sw / 2:.0f} 34 {-sw:.0f} 0z" {f(c)}/>'
    return s


def phone(x, y, w=230, screen="", rot=0, color=None, id_=None, glow=False):
    """a phone; `screen` is drawn in a 0..100 x 0..200 box (scaled to the screen)"""
    color = color or C["navy"]
    h = w * 2
    sc = (w - 24) / 100
    g = ""
    if glow:
        g += f'<circle cx="{w / 2}" cy="{h / 2}" r="{w * 1.4}" fill="url(#ptglow)"/>'
    g += (f'<rect x="0" y="0" width="{w}" height="{h}" rx="{w * .16}" {f(color)}/>'
          f'<rect x="12" y="14" width="{w - 24}" height="{h - 28}" rx="{w * .11}" {f(C["white"])}/>'
          f'<g transform="translate(12,14) scale({sc})"><clipPath id="sc{id_ or "x"}"><rect width="100" height="{(h - 28) / sc:.1f}" rx="10"/></clipPath>'
          f'<g clip-path="url(#sc{id_ or "x"})">{screen}</g></g>'
          f'<rect x="{w / 2 - 22}" y="22" width="44" height="8" rx="4" {f(color)}/>')
    g = f'<g transform="translate({x},{y}) rotate({rot})">{g}</g>'
    return f'<g id="{id_}">{g}</g>' if id_ else g


def desk_phone(x, y, color=None, id_=None):
    color = color or C["navy2"]
    g = (f'<path d="M{x} {y} h170 l20 70 h-210z" {f(color)}/>'
         f'<rect x="{x + 40}" y="{y + 12}" width="90" height="40" rx="6" {f(C["tealsoft"])}/>'
         f'<path d="M{x - 30} {y - 10} q100 -60 230 0 v18 h-60 v-14 q-55 -20 -110 0 v14 h-60z" {f(shade(color, 80))}/>')
    return f'<g id="{id_}">{g}</g>' if id_ else g


def note(x, y, lines, rot=-4, w=230, color=None, id_=None):
    """a paper note (פתק) with handwritten-ish lines of Hebrew"""
    color = color or C["ambersoft"]
    g = f'<g transform="translate({x},{y}) rotate({rot})"><rect x="0" y="0" width="{w}" height="{70 + 46 * len(lines)}" {f(color)}/>'
    g += f'<rect x="{w / 2 - 40}" y="-14" width="80" height="28" {f(C["teall"], "opacity:.85")}/>'
    for i, ln in enumerate(lines):
        g += text(w - 22, 66 + i * 46, ln, 34, C["navy2"], 500, "start")
    g += "</g>"
    return f'<g id="{id_}">{g}</g>' if id_ else g


def bubble(x, y, s, w=None, color=None, ink=None, tail="right", size=34):
    """a speech/notification bubble; (x, y) its top-left"""
    color, ink = color or C["white"], ink or C["navy"]
    w = w or (len(s) * size * .52 + 60)
    h = size + 40
    t = (f'<path d="M{x + w - 40} {y + h - 2} l26 26 l-4 -28z" {f(color)}/>' if tail == "right" else
         f'<path d="M{x + 40} {y + h - 2} l-26 26 l4 -28z" {f(color)}/>' if tail == "left" else "")
    return (f'<rect x="{x}" y="{y}" width="{w:.0f}" height="{h}" rx="{h / 2}" {f(color)}/>{t}'
            + text(x + w / 2, y + h / 2 + size * .36, s, size, ink, 700))


# ── the people ────────────────────────────────────────────────────────────────────────────────────
CAST = {
    # shirt, trousers, hair, skin, extras
    "moshe": dict(shirt=C["teall"], vest=C["teald"], pants=C["navy2"], hair=C["navymut"], skin=SKIN[1], cap=C["teald"],
                  mustache=True, build=1.12),
    "noa": dict(shirt=C["white"], apron=C["teal"], pants=C["navy2"], hair=C["amberd"], skin=SKIN[0], ponytail=True, build=.95),
    "dani": dict(shirt=C["navymut"], pants=C["navy2"], hair=C["navy2"], skin=SKIN[1], glasses=True, build=1.0),
    "agent": dict(shirt=C["amber"], pants=C["navy2"], hair=C["navy"], skin=SKIN[2], cap=C["navy"], build=1.0),
    "customer": dict(shirt=C["mintl"], pants=C["navyline"], hair=C["navy2"], skin=SKIN[2], build=1.0),
}


def face(cx, cy, r, mood="calm", look=0, glasses=False, skin=None):
    e = r * .32
    ex = cx + look * r * .12
    s = ""
    if mood == "sleep":
        for dx in (-e, e):
            s += f'<path d="M{ex + dx - 9} {cy - 2} q9 7 18 0" style="fill:none;stroke:{C["navy"]};stroke-width:4;stroke-linecap:round"/>'
    else:
        for dx in (-e, e):
            s += f'<ellipse cx="{ex + dx}" cy="{cy - 4}" rx="6" ry="{8 if mood != "wide" else 11}" {f(C["navy"])}/>'
    mouth = {"calm": f"M{cx - 12} {cy + r * .42} q12 8 24 0", "smile": f"M{cx - 18} {cy + r * .36} q18 18 36 0",
             "sleep": f"M{cx - 6} {cy + r * .45} h12", "worried": f"M{cx - 14} {cy + r * .5} q14 -9 28 0",
             "wide": f"M{cx - 10} {cy + r * .4} a10 12 0 1 0 20 0z", "busy": f"M{cx - 12} {cy + r * .46} h24"}[mood]
    fill = C["navy"] if mood == "wide" else "none"
    s += f'<path d="{mouth}" style="fill:{fill};stroke:{C["navy"]};stroke-width:4;stroke-linecap:round"/>'
    s += f'<circle cx="{cx - r * .55}" cy="{cy + r * .2}" r="{r * .13}" {f(C["amber"], "opacity:.35")}/>'
    s += f'<circle cx="{cx + r * .55}" cy="{cy + r * .2}" r="{r * .13}" {f(C["amber"], "opacity:.35")}/>'
    if glasses:
        for dx in (-e, e):
            s += f'<circle cx="{ex + dx}" cy="{cy - 4}" r="16" style="fill:none;stroke:{C["navy"]};stroke-width:4"/>'
        s += f'<path d="M{ex - e + 16} {cy - 6} h{2 * e - 32}" style="stroke:{C["navy"]};stroke-width:4"/>'
    return s


def person(x, y, who="dani", s=1.0, mood="calm", arm_l=10, arm_r=-10, look=0, pid=None, holding_r="", holding_l="",
           tl=None, anims=None, seated=False):
    """a cut-paper person standing with feet at (x, y). arm angles in degrees (0 = hanging, 90 = forward/up).
    pid: id prefix; anims: {part: css-animation} for 'body', 'head', 'armL', 'armR' (inner groups)."""
    c = CAST[who]
    b = c.get("build", 1.0)
    anims = anims or {}
    pid = pid or who
    tw = 120 * b
    g = ""
    # legs
    if seated:
        g += (f'<path d="M{-tw / 2 + 10} -190 h{tw - 20} v40 h70 v150 h-44 v-110 h{-tw - 6}z" {f(c["pants"])}/>'
              f'<rect x="{tw / 2 + 30}" y="-14" width="70" height="20" rx="10" {f(C["navy"])}/>')
    else:
        g += (f'<rect x="{-tw / 2 + 12}" y="-200" width="{tw / 2 - 16}" height="200" rx="16" {f(c["pants"])}/>'
              f'<rect x="4" y="-200" width="{tw / 2 - 16}" height="200" rx="16" {f(shade(c["pants"], 88))}/>'
              f'<rect x="{-tw / 2 + 2}" y="-18" width="{tw / 2 - 2}" height="22" rx="11" {f(C["navy"])}/>'
              f'<rect x="2" y="-18" width="{tw / 2 - 2}" height="22" rx="11" {f(C["navy"])}/>')
    # torso
    top = -380
    torso = (f'<path d="M{-tw / 2} -190 L{-tw / 2 + 8} {top + 30} Q0 {top - 10} {tw / 2 - 8} {top + 30} L{tw / 2} -190 Z" {f(c["shirt"])}/>')
    if c.get("vest"):
        torso += (f'<path d="M{-tw / 2 + 4} -195 L{-tw / 2 + 10} {top + 40} L-18 {top + 30} L-10 -195Z" {f(c["vest"])}/>'
                  f'<path d="M{tw / 2 - 4} -195 L{tw / 2 - 10} {top + 40} L18 {top + 30} L10 -195Z" {f(c["vest"])}/>')
    if c.get("apron"):
        torso += (f'<path d="M{-tw / 2 + 14} {top + 70} h{tw - 28} v{190 + 30} q{-(tw - 28) / 2} 16 {-(tw - 28)} 0z" {f(c["apron"])}/>'
                  f'<circle cx="0" cy="{top + 130}" r="14" {f(C["white"], "opacity:.9")}/>')
    def arm(side, ang, hold, part):
        sx = side * (tw / 2 - 6)
        a = (f'<rect x="{sx - 18}" y="{top + 30}" width="36" height="160" rx="18" {f(shade(c["shirt"], 90))}/>'
             f'<circle cx="{sx}" cy="{top + 196}" r="20" {f(c["skin"])}/>{hold}')
        return (f'<g transform="rotate({-side * ang} {sx} {top + 40})"><g id="{pid}-{part}" '
                f'style="transform-box:view-box;transform-origin:{sx}px {top + 40}px;{anims.get(part, "")}">{a}</g></g>')
    hd = top - 70
    r = 58
    head = ""
    if c.get("ponytail"):
        head += f'<path d="M{r * .6} {hd - r * .5} q{r * 1.3} {r * .2} {r * .9} {r * 1.6} q-20 -40 -60 -70z" {f(c["hair"])}/>'
    head += f'<rect x="-18" y="{hd + r - 10}" width="36" height="40" {f(shade(c["skin"], 90))}/>'
    head += f'<circle cx="0" cy="{hd}" r="{r}" {f(c["skin"])}/>'
    head += f'<path d="M{-r} {hd - 4} Q{-r} {hd - r - 14} 0 {hd - r - 8} Q{r} {hd - r - 14} {r} {hd - 4} Q{r * .4} {hd - r * .55} {-r} {hd - 4}z" {f(c["hair"])}/>'
    if c.get("cap"):
        head += (f'<path d="M{-r - 2} {hd - 16} Q0 {hd - r - 40} {r + 2} {hd - 16}z" {f(c["cap"])}/>'
                 f'<path d="M{-r - 2} {hd - 18} h{-44} q8 14 44 14z" {f(shade(c["cap"], 80))}/>')
    head += face(0, hd + 6, r, mood, look, c.get("glasses"))
    if c.get("mustache"):
        head += f'<path d="M-24 {hd + r * .34} q24 -14 48 0 q-24 10 -48 0z" {f(C["navymut"])}/>'
    head = (f'<g id="{pid}-head" style="transform-box:view-box;transform-origin:0px {hd + r}px;{anims.get("head", "")}">{head}</g>')
    g += (arm(1, arm_l, holding_l, "armL") + torso + head + arm(-1, arm_r, holding_r, "armR"))
    g = f'<g id="{pid}-body" style="transform-box:fill-box;transform-origin:50% 100%;{anims.get("body", "")}">{g}</g>'
    return f'<g transform="translate({x},{y}) scale({s})">{g}</g>'


def sleeper(x, y, who="dani", s=1.0, pid=None, anims=None):
    """a person asleep at a desk: seated torso leaning forward, head on folded arms. (x, y) = the desk edge under the head"""
    c = CAST[who]
    anims = anims or {}
    pid = pid or who + "s"
    r = 58
    g = (f'<path d="M80 40 Q60 -150 160 -170 Q240 -160 250 40z" {f(c["shirt"])}/>'
         f'<rect x="-90" y="-46" width="230" height="46" rx="23" {f(shade(c["shirt"], 88))}/>'
         f'<circle cx="-92" cy="-24" r="22" {f(c["skin"])}/>'
         f'<g id="{pid}-head" style="transform-box:fill-box;transform-origin:50% 80%;{anims.get("head", "")}">'
         f'<g transform="rotate(-62 40 -92)"><circle cx="40" cy="-92" r="{r}" {f(c["skin"])}/>'
         f'<path d="M{40 - r} -96 Q{40 - r} {-92 - r - 14} 40 {-92 - r - 8} Q{40 + r} {-92 - r - 14} {40 + r} -96 Q{40 + r * .4} {-92 - r * .55} {40 - r} -96z" {f(c["hair"])}/>'
         f'{face(40, -86, r, "sleep", 0, c.get("glasses"))}</g></g>')
    g = f'<g id="{pid}-body" style="transform-box:fill-box;transform-origin:50% 100%;{anims.get("body", "")}">{g}</g>'
    return f'<g transform="translate({x},{y}) scale({s})">{g}</g>'


# ── the office's helpers (film A): paper things with a face and two small arms ─────────────────────
def critter(x, y, kind, s=1.0, mood="smile", id_=None, style="", label=None):
    """kind: envelope (mail), folder (files), scanner (OCR), clipboard (tasks), camera (meetings), crate (orders),
    lantern (the agent). Feet at (x, y)."""
    body = {
        "envelope": (f'<rect x="-90" y="-150" width="180" height="120" rx="10" {f(C["white"])}/>'
                     f'<path d="M-90 -146 L0 -80 L90 -146" style="fill:none;stroke:{C["teall"]};stroke-width:8;stroke-linejoin:round"/>', -98),
        "folder": (f'<path d="M-95 -170 h70 l18 20 h102 v130 h-190z" {f(C["amber"])}/>'
                   f'<rect x="-95" y="-138" width="190" height="118" rx="6" {f(C["amberl"])}/>', -82),
        "scanner": (f'<rect x="-80" y="-180" width="160" height="150" rx="22" {f(C["teal"])}/>'
                    f'<rect x="-60" y="-160" width="120" height="70" rx="10" {f(C["tealsoft"])}/>'
                    f'<rect x="-60" y="-128" width="120" height="8" {f(C["amber"])}/>', -60),
        "clipboard": (f'<rect x="-75" y="-190" width="150" height="170" rx="10" {f(C["amberd"])}/>'
                      f'<rect x="-60" y="-172" width="120" height="140" rx="4" {f(C["white"])}/>'
                      f'<rect x="-28" y="-200" width="56" height="24" rx="8" {f(C["navymut"])}/>'
                      + "".join(f'<path d="M-44 {-150 + i * 34} l8 8 l14 -16" style="fill:none;stroke:{C["teal"]};stroke-width:6"/>'
                                f'<rect x="-14" y="{-152 + i * 34}" width="60" height="8" rx="4" {f(C["line"])}/>' for i in range(3)), -100),
        "camera": (f'<rect x="-90" y="-150" width="140" height="110" rx="20" {f(C["navy2"])}/>'
                   f'<path d="M50 -125 l45 -25 v110 l-45 -25z" {f(C["navy2"])}/>'
                   f'<circle cx="-20" cy="-95" r="30" {f(C["tealsoft"])}/>', -10),
        "crate": (f'<rect x="-95" y="-140" width="190" height="120" rx="10" {f(C["teald"])}/>'
                  f'<rect x="-95" y="-90" width="190" height="12" {f(shade(C["teald"], 80))}/>'
                  f'<path d="M-60 -160 l20 22 M60 -160 l-20 22" style="stroke:{C["teald"]};stroke-width:10;stroke-linecap:round"/>', -112),
        "lantern": (f'<circle cx="0" cy="-130" r="170" fill="url(#ptglow)"/>'
                    f'<path d="M-70 -200 Q-100 -120 -60 -40 h120 Q100 -120 70 -200z" {f(C["amber"])}/>'
                    f'<path d="M-40 -196 Q-56 -120 -32 -44" style="fill:none;stroke:{C["amberl"]};stroke-width:6"/>'
                    f'<rect x="-46" y="-222" width="92" height="26" rx="8" {f(C["teald"])}/>'
                    f'<rect x="-40" y="-44" width="80" height="20" rx="6" {f(C["teald"])}/>', -130),
    }[kind]
    shape, fy = body
    g = (f'<ellipse cx="0" cy="-4" rx="70" ry="12" {f(C["navy"], "opacity:.18")}/>'
         f'<rect x="-40" y="-36" width="14" height="36" rx="7" {f(C["navy2"])}/><rect x="26" y="-36" width="14" height="36" rx="7" {f(C["navy2"])}/>'
         f'<path d="M-88 {fy + 20} q-40 10 -50 50" style="fill:none;stroke:{C["navy2"]};stroke-width:10;stroke-linecap:round"/>'
         f'<path d="M88 {fy + 20} q40 -20 54 -60" style="fill:none;stroke:{C["navy2"]};stroke-width:10;stroke-linecap:round"/>'
         f'{shape}')
    fx = -20 if kind == "camera" else 0
    g += face(fx, fy, 42, mood)
    if label:
        g += bubble(-len(label) * 9 - 30, -330 if kind == "lantern" else -290, label, size=30, color=C["navy"], ink=C["white"], tail="none")
    inner = f'<g id="{id_}" style="transform-box:fill-box;transform-origin:50% 100%;{style}">{g}</g>' if id_ else g
    return f'<g transform="translate({x},{y}) scale({s})">{inner}</g>'


# ── props (a client's own screens, logo and link card are its films' drawings: pipeline/scenes.py) ───────────
def paper_plane(x, y, s=1.0, rot=0, color=None):
    color = color or C["white"]
    return (f'<g transform="translate({x},{y}) rotate({rot}) scale({s})"><path d="M0 0 L120 -40 L40 20z" {f(color)}/>'
            f'<path d="M40 20 L120 -40 L52 40z" {f(shade(color, 85))}/></g>')


def store_pin(x, y, on=True, id_=None, style=""):
    c = C["amber"] if on else C["navymut"]
    g = (f'<circle cx="0" cy="0" r="70" fill="url(#pglow)" style="opacity:{1 if on else 0}"/>'
         f'<path d="M0 0 q-34 -40 -34 -64 a34 34 0 0 1 68 0 q0 24 -34 64z" {f(c)}/>'
         f'<circle cx="0" cy="-64" r="13" {f(C["white"])}/>')
    inner = f'<g id="{id_}" style="transform-box:fill-box;transform-origin:50% 100%;{style}">{g}</g>' if id_ else g
    return f'<g transform="translate({x},{y})">{inner}</g>'
