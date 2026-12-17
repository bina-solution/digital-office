#!/usr/bin/env python3
"""texture.py — the logo wall's texture as a family: its variations and its uses, on one page (DGO-2994, DGO-3138).

The owner, msg 3961, on the sign-in wall: «בכללי אני אוהב את הטקסטורה שזה יוצר צריך להמציא עוד כל מיני ווריאציות שימושים
אפשריים ולארגן הכל בנכסים דיגיטליים». The texture is drawn exactly as the sign-in draws it (bina-ui/bina-card.css): a
layer of tiles and a layer of the wall's shapes, each painted through a mask in the palette's own colours, so every
variation here is one a screen can use as it is.
  * variations — the wall's shapes (wall.py: keep = the mix of msg 3960, two, square) × polarity (keep, pos, neg);
    four palettes, every colour an Olive Grove token (theme-tokens.css); three densities (the cell's size);
  * uses — the sign-in wall, the site hero, a social cover, a slide background, phone and desktop wallpapers, an
    empty state, each at its own size.

    python3 texture.py --walls <dir with wall-<shapes>-<polarity>.svg> --out <page.html> [--signin <phone shot>]
    <page.html>?use=<id>     # one use alone, at the window's size, for its picture
"""
from __future__ import annotations

import argparse
import base64
import html
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SHAPES = [("keep", "המיקס (חי בכניסה)"), ("two", "ריבוע ועיגול"), ("square", "ריבועים")]
POLARITY = [("keep", "כמו בקיר"), ("pos", "משבצות כהות"), ("neg", "רקע כהה")]
# ground, tile, ink: every one a token of the palette, or a mix of two
PALETTES = [
    ("mint", "מנטה — הכניסה", "var(--bg)", "var(--surface)", "var(--accent-line)"),
    ("green", "ירוק הסמל", "var(--mark-tile)", "var(--mark-tile)", "color-mix(in srgb,var(--mark-accent) 38%,var(--mark-tile))"),
    ("olive", "זית", "var(--olive-soft)", "var(--surface)", "var(--olive-line)"),
    ("sky", "שמיים", "var(--sky-soft)", "var(--surface)", "color-mix(in srgb,var(--sky) 38%,var(--surface))"),
]
DENSITY = [(28, "צפוף"), (44, "כמו בטלפון"), (72, "מרווח")]
TILES = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 260 260'%3E%3Cpath "
         "d='M5 5h120v120H5zM135 5h120v120H135zM5 135h120v120H5zM135 135h120v120H135z'/%3E%3C/svg%3E")
# id, title, where it is used, width × height of its picture, palette, density, wall
USES = [
    ("hero", "כותרת האתר", "digital-office.co.il — מאחורי הכותרת הראשית", (1440, 600), "green", 64, "keep-keep"),
    ("cover", "תמונת נושא ברשתות", "פייסבוק, לינקדאין, X, יוטיוב", (1500, 500), "green", 56, "keep-keep"),
    ("slide", "רקע לשקף", "מצגות הלשכה — שקף פתיחה", (1920, 1080), "olive", 72, "keep-keep"),
    ("phone", "רקע לטלפון", "טפט לטלפון", (390, 844), "green", 44, "two-keep"),
    ("desktop", "רקע למחשב", "טפט למחשב ולשולחן הקונסולה", (1280, 720), "sky", 56, "keep-keep"),
    ("empty", "מצב ריק", "כרטיס «אין כאן עדיין כלום» ביישומים", (600, 360), "mint", 28, "keep-keep"),
]


def svg_uri(p: pathlib.Path) -> str:
    return "data:image/svg+xml;base64," + base64.b64encode(p.read_bytes()).decode()


def tx(pal: str, cell: int, wall: str, inner: str = "", cls: str = "", style: str = "") -> str:
    return (f'<div class="tx p-{pal}{" " + cls if cls else ""}" style="--cell:{cell}px;--wall:var(--w-{wall});{style}">'
            f'{inner}</div>')


def mark_svg() -> str:
    """The official mark, its tile and parts from logo.py's own file (svg/official-inline.svg, classes t/m/a)."""
    return (HERE / "svg" / "official-inline.svg").read_text(encoding="utf-8").strip()


def use_html(u, mark: str, signin: str | None) -> str:
    uid, title, where, (w, h), pal, cell, wall = u
    name = '<b>הלשכה הדיגיטלית</b><small>DIGITAL OFFICE · מבית בינה סולושנס</small>'
    inner = {
        "hero": f'<div class="hero-in"><span class="mk big">{mark}</span><h1>הלשכה הדיגיטלית</h1>'
                f'<p>המשרד שעובד בשבילכם — מסמכים, חשבוניות, לקוחות וסוכן אחד שמכיר את הכול</p></div>',
        "cover": f'<div class="cover-in"><span class="mk big">{mark}</span><div class="nm">{name}</div></div>',
        "slide": '<div class="slide-in"><h2>כותרת השקף</h2><p>שורת משנה של המצגת</p></div>',
        "phone": f'<div class="phone-in"><span class="mk">{mark}</span></div>',
        "desktop": "",
        "empty": f'<div class="empty-in"><span class="mk">{mark}</span><b>אין כאן עדיין כלום</b><span>כשיגיע משהו, הוא יופיע כאן</span></div>',
    }[uid]
    return tx(pal, cell, wall, inner, f"use u-{uid}", f"aspect-ratio:{w}/{h}")


def page(walls: pathlib.Path, signin: pathlib.Path | None) -> str:
    tokens = (ROOT / "platform-base/bina-ui/theme-tokens.css").read_text(encoding="utf-8")
    wall_vars = ";".join(f"--w-{s}-{p}:url({svg_uri(walls / f'wall-{s}-{p}.svg')})" for s, _ in SHAPES for p, _ in POLARITY)
    pal_css = "".join(f".p-{k}{{--g:{g};--t:{t};--i:{i}}}" for k, _, g, t, i in PALETTES)
    mark = mark_svg()
    sw = lambda label, body: f'<figure class="sw">{body}<figcaption>{label}</figcaption></figure>'
    grid1 = "".join(sw(f"{sl} · {pl}", tx("mint", 22, f"{s}-{p}")) for s, sl in SHAPES for p, pl in POLARITY)
    grid2 = "".join(sw(label, tx(k, 22, "keep-keep")) for k, label, *_ in PALETTES)
    grid3 = "".join(sw(f"{label} · {c}px", tx("mint", c, "keep-keep")) for c, label in DENSITY)
    sig = (f'<figure class="usef"><img class="shot" src="data:image/png;base64,{base64.b64encode(signin.read_bytes()).decode()}" '
           f'alt=""><figcaption><b>קיר הכניסה</b> · auth.bina-solutions.digital-office.co.il — חי</figcaption></figure>') if signin else ""
    uses = sig + "".join(f'<figure class="usef" id="{u[0]}">{use_html(u, mark, None)}<figcaption><b>{html.escape(u[1])}</b> · '
                         f'{html.escape(u[2])} · {u[3][0]}×{u[3][1]}</figcaption></figure>' for u in USES)
    css = f"""{tokens}
:root{{{wall_vars}}}
{pal_css}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI",system-ui,"Noto Sans Hebrew",Arial,sans-serif}}
header{{padding:14px 16px;background:var(--surface);border-bottom:1px solid var(--line)}}h1.t{{font-size:19px;margin:0}}.sub{{color:var(--muted);font-size:13px;margin:2px 0 0}}
main{{max-width:1240px;margin:0 auto;padding:12px 16px 40px}}h2.s{{font-size:16px;margin:22px 0 8px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px}}
.sw{{margin:0}}.sw .tx{{aspect-ratio:1;border-radius:10px;border:1px solid var(--line)}}.sw figcaption{{font-size:12px;color:var(--muted);margin-top:4px}}
.uses{{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px;align-items:start}}
.usef{{margin:0}}.usef figcaption{{font-size:12px;color:var(--muted);margin-top:6px}}.usef .tx,.shot{{width:100%;border-radius:10px;border:1px solid var(--line);display:block}}
.tx{{position:relative;isolation:isolate;overflow:hidden;background:var(--g);container-type:inline-size}}
.tx::before,.tx::after{{content:"";position:absolute;inset:0;z-index:-1;pointer-events:none;-webkit-mask-repeat:repeat;mask-repeat:repeat;-webkit-mask-position:center;mask-position:center}}
.tx::before{{background:var(--t);-webkit-mask-image:url("{TILES}");mask-image:url("{TILES}");-webkit-mask-size:calc(var(--cell)*2);mask-size:calc(var(--cell)*2)}}
.tx::after{{background:var(--i);-webkit-mask-image:var(--wall);mask-image:var(--wall);-webkit-mask-size:calc(var(--cell)*10);mask-size:calc(var(--cell)*10)}}
.mk{{display:inline-block;width:56px;height:56px}}.mk svg{{display:block;width:100%;height:100%}}.mk.big{{width:84px;height:84px}}
.mk .t{{fill:var(--mark-tile)}}.mk .m{{fill:var(--mark-glyph)}}.mk .a{{fill:var(--mark-accent)}}
.p-green .mk .t{{fill:var(--mark-glyph)}}.p-green .mk .m{{fill:var(--mark-tile)}}
.hero-in{{position:absolute;inset:0;display:grid;place-content:center;justify-items:center;text-align:center;color:var(--mark-glyph);gap:6px;padding:4%}}
.hero-in h1{{margin:6px 0 0;font-size:clamp(18px,5cqi,64px)}}.hero-in p{{margin:0;font-size:clamp(11px,1.8cqi,22px);opacity:.9}}
.cover-in{{position:absolute;inset:0;display:flex;align-items:center;gap:3cqi;padding:0 7cqi;color:var(--mark-glyph)}}
.cover-in .nm b{{display:block;font-size:clamp(16px,4.2cqi,64px)}}.cover-in .nm small{{font-size:clamp(9px,1.4cqi,20px);letter-spacing:.06em;opacity:.85}}
.slide-in{{position:absolute;inset:10% 12%;background:var(--surface);border-radius:2cqi;display:grid;place-content:center;text-align:center;box-shadow:var(--shadow)}}
.slide-in h2{{margin:0;font-size:clamp(16px,4cqi,72px)}}.slide-in p{{margin:0;color:var(--muted);font-size:clamp(10px,1.6cqi,28px)}}
.phone-in{{position:absolute;inset:auto 0 9% 0;display:grid;place-items:center}}
.empty-in{{position:absolute;inset:18% 20%;background:var(--surface);border-radius:14px;display:grid;place-content:center;justify-items:center;gap:4px;text-align:center;box-shadow:var(--shadow)}}
.empty-in span:last-child{{color:var(--muted);font-size:13px}}
html.one,html.one body{{margin:0;height:100%;background:var(--bg)}}html.one header,html.one main>:not(.uses),html.one .usef:not(.on){{display:none}}
html.one main{{padding:0;max-width:none}}html.one .uses{{display:block}}html.one .usef.on .tx{{border:0;border-radius:0;aspect-ratio:auto;height:100vh}}
html.one .usef figcaption{{display:none}}"""
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
            f'initial-scale=1"><title>הטקסטורה — משפחה</title><style>{css}</style></head><body>'
            f'<header><h1 class="t">הטקסטורה של הסמל — משפחה</h1><p class="sub">DGO-2994 · DGO-3138 · מתוך קיר הכניסה (הודעה 3961). '
            f'כל צבע כאן הוא צבע של «עלה זית»</p></header><main>'
            f'<h2 class="s">צורות × קוטביות</h2><div class="grid">{grid1}</div>'
            f'<h2 class="s">פלטות</h2><div class="grid">{grid2}</div>'
            f'<h2 class="s">צפיפות</h2><div class="grid">{grid3}</div>'
            f'<h2 class="s">שימושים</h2><div class="uses">{uses}</div></main>'
            f'<script>const u=new URLSearchParams(location.search).get("use");if(u){{document.documentElement.classList.add("one");'
            f'const f=document.getElementById(u);if(f)f.classList.add("on")}}</script></body></html>')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--walls", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--signin")
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.write_text(page(pathlib.Path(a.walls), pathlib.Path(a.signin) if a.signin else None), encoding="utf-8")
    print(out, out.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
