#!/usr/bin/env python3
"""before_after.py — every place the new mark replaced the old one, before and after, as ONE page he can drive (DGO-2994).

The owner, msg 3897: «תשלח פה הדגמה בכל מקום ששינית את הלוגו איך היה לפני ואיך אפשר שנוכל לבחון את זה». His rule 11:
a display change comes back as a page he can drive, and its pictures.

Each place is shown the way it is seen, from real material only:
  * shot — two pictures of the real page: «before» is the page as it was (the site served from git at the switch's
    parent, or the live page with the old mark put back), «after» is the live page (shots/<id>-before|after.png);
  * file — the file itself at two commits (an icon, a favicon, the bot's picture), on the ground it stands on;
  * code — the mark as that source draws it (an <svg> in a template, a Python constant), at two commits.

    python3 before_after.py --shots <dir> --out <page.html>      # the page (one file, every picture inside)
    <page.html>?only=<id>                                         # one place alone: its before/after picture

Pillow is used to make the phone shots JPEG (the page goes to a phone). The colours are the palette's own tokens,
read from platform-base/bina-ui/theme-tokens.css.
"""
from __future__ import annotations

import argparse
import ast
import base64
import html
import io
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BEFORE = "e0e2f15d4~1"            # the switch's parent: every copy still the old «i0»
BOT_BEFORE = "c574fb150~1"        # the bot's picture moved first, by itself

# (id, title, where, status, kind, spec). status: live | build (live once its app is rebuilt tonight) | release |
# examplex | unused | pending
PLACES = [
    ("signin", "קיר הכניסה", "auth.bina-solutions.digital-office.co.il — מאחורי כרטיס הכניסה; «אחרי» הוא הדף הזה עם הקיר החדש", "line", "shot", {}),
    ("console-phone", "הקונסולה בטלפון", "console.bina-solutions.digital-office.co.il — הסמל בבר העליון, בלי רקע (הודעה 3889)", "line", "shot", {}),
    ("console-desk", "השולחן בקונסולה", "הבר העליון של השולחן — הסמל בלי רקע; הבר עצמו כמו שהיה. ביישום Digital Office ב-HP: אחרי הבנייה הלילה", "line", "shot", {"wide": True}),
    ("site", "האתר", "digital-office.co.il — הכותרת וסמל הלשונית", "live", "shot", {}),
    ("site-bar", "האתר — הצעה: בלי רקע גם בבר של האתר", "כמו בקונסולה (הודעה 3889); עוד לא הוחל", "proposal", "shot", {"pair": ("site-after", "site-bar")}),
    ("azaria", "עזריה", "היישום של עזריה — «ע» במשבצת הוחלף בקו שלו, בלי רקע (הודעה 3889)", "build", "shot", {}),
    ("bot", "התמונה של הבוט", "טלגרם — עזריה, 50% במסגרת עגולה", "live", "file",
     {"path": "apps/azaria-group/server/dgo-mark.jpg", "before": BOT_BEFORE, "round": True}),
    ("favicon", "סמל הלשונית של האתר", "digital-office.co.il/assets/favicon.svg", "live", "file",
     {"path": "digital-office/website/site/assets/favicon.svg", "sizes": (96, 32, 16)}),
    ("touch", "הסמל במסך הבית של הטלפון", "apple-touch-icon.png", "live", "file",
     {"path": "digital-office/website/site/assets/apple-touch-icon.png", "sizes": (96,)}),
    ("console-favicon", "סמל הלשונית של הקונסולה", "platform-base/console/static/favicon.svg", "live", "file",
     {"path": "platform-base/console/static/favicon.svg", "sizes": (96, 32, 16)}),
    ("esign", "דפי החתימה", "esign — fill · signer · viewer · done · sentence; ליד השם, בלי רקע (הודעה 3889)", "build", "code",
     {"path": "apps/esign/templates/signer.html", "px": 22, "ground": "--surface", "bar": True}),
    ("house", "מסמכי הבית", "apitools — הכותרת של כל מסמך", "build", "code",
     {"path": "apps/apitools/src/doc_gen/house/view.py", "const": "I0", "px": 40, "ground": "--surface"}),
    ("my-docs", "השורה של המסמכים שלי", "my-docs — הסמל בשורת המסמך", "build", "code",
     {"path": "apps/my-docs/line/line.py", "const": "MARK", "px": 40, "ground": "--surface"}),
    ("desktop", "יישום Digital Office במחשב", "הסמל של היישום ופס הצד", "release", "file",
     {"path": "packaging/desktop/build/icons/icon-512.png", "sizes": (96, 32)}),
    ("examplex", "הסמל של הלשכה ב-Examplex", "«מבית הלשכה הדיגיטלית»", "examplex", "file",
     {"path": "apps/examplex/static/office-mark.svg", "sizes": (64, 20)}),
    ("docs", "אתר המסמכים", "docs — סמל הלשונית", "build", "file", {"path": "docs/public/favicon.svg", "sizes": (96, 32, 16)}),
    ("dgo-cloud", "DGO Cloud", "סמל הלשונית — אין לשכה שמריצה אותו עדיין", "unused", "file",
     {"path": "apps/dgo-cloud/static/favicon.svg", "sizes": (96, 32)}),
    ("github", "הארגון בגיטהאב", "github.com/bina-solution — התמונה של הארגון, מסגרת עגולה (50%)", "pending", "file",
     {"before_file": "github-before.png", "after_file": "digital-office/brand/logo-2026-12/png/official-round-640.jpg",
      "round": True}),
]
STATUS = {"live": "חי עכשיו", "build": "חי אחרי בניית היישום הלילה", "release": "בגרסה הבאה של היישום",
          "line": "חי כשהשרת הציבורי (vps1) ייקח את השינוי",
          "examplex": "עם הפריסה של Examplex בשרת שלה", "unused": "כשיופעל בלשכה", "pending": "ממתין להעלאה",
          "proposal": "הצעה — עוד לא הוחל"}


def git_bytes(commit: str | None, path: str) -> bytes | None:
    if commit is None:
        p = ROOT / path
        return p.read_bytes() if p.exists() else None
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"{commit}:{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def uri(data: bytes, name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower()
    mime = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}[ext]
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def shot_uri(path: pathlib.Path, width: int = 750) -> str | None:
    """A phone shot as a JPEG data URI, at most `width` wide (the page goes to a phone)."""
    if not path.exists():
        return None
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=84, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def code_svg(src: str, const: str | None) -> str:
    """The mark as a source draws it: a Python constant's value, else the first <svg>…</svg> that holds its frame."""
    if const:
        m = re.search(rf"^{const}\s*=\s*(\((?:.|\n)*?\)|'[^\n]*'|\"[^\n]*\")\s*$", src, re.M)
        val = ast.literal_eval(m.group(1))
        # the colours a document passes in ({tile}, {mark_glyph}…) are the mark's own three: the page's classes
        val = re.sub(r'fill="\{(?:mark_)?(tile|glyph|accent)\}"',
                     lambda f: f'class="{dict(tile="t", glyph="m", accent="a")[f.group(1)]}"', val)
        return re.search(r"<svg\b.*?</svg>", val, re.S).group(0)
    for m in re.finditer(r"<svg\b[^>]*viewBox=\"[^\"]*\"[^>]*>.*?</svg>", src, re.S):
        if "rect" in m.group(0):
            return m.group(0)
    raise ValueError("no mark in the source")


def side(place, when: str, shots: pathlib.Path) -> str:
    """One side of a place (when: before|after) as HTML."""
    pid, _, _, _, kind, spec = place
    if kind == "shot":
        name = (spec["pair"][0 if when == "before" else 1]) if "pair" in spec else f"{pid}-{when}"
        u = shot_uri(shots / f"{name}.png", 1440 if spec.get("wide") else 750)
        return f'<img class="shot" src="{u}" alt="">' if u else '<div class="miss">אין צילום עדיין</div>'
    if kind == "file":
        if when == "before" and "before_file" in spec:
            p = shots / spec["before_file"]
            data, name = (p.read_bytes() if p.exists() else None), spec["before_file"]
        elif when == "after" and "after_file" in spec:
            data, name = git_bytes(None, spec["after_file"]), spec["after_file"]
        else:
            data = git_bytes(spec.get("before", BEFORE) if when == "before" else None, spec["path"])
            name = spec["path"]
        if data is None:
            return '<div class="miss">אין קובץ</div>'
        u = uri(data, name)
        cls = ' class="round"' if spec.get("round") else ""
        sizes = spec.get("sizes", (128,))
        return '<div class="files">' + "".join(f'<img{cls} src="{u}" width="{s}" height="{s}" alt="">' for s in sizes) + "</div>"
    # code
    src = git_bytes(BEFORE if when == "before" else None, spec["path"]).decode("utf-8")
    svg = code_svg(src, spec.get("const"))
    px = spec.get("px", 32)
    big = px * 3
    nog = " nog" if spec.get("bar") and when == "after" else ""        # where its page draws it with no ground
    return (f'<div class="code{nog}" style="background:var({spec.get("ground", "--surface")})">'
            f'<span class="mk" style="width:{big}px;height:{big}px">{svg}</span>'
            f'<span class="mk" style="width:{px}px;height:{px}px">{svg}</span></div>')


CSS = """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 "Segoe UI",system-ui,-apple-system,"Noto Sans Hebrew",Arial,sans-serif}
header{position:sticky;top:0;z-index:5;background:var(--surface);border-bottom:1px solid var(--line);padding:12px 16px}
h1{font-size:18px;margin:0 0 2px} .sub{color:var(--muted);font-size:13px;margin:0 0 10px}
.seg{display:inline-flex;border:1px solid var(--line);border-radius:999px;overflow:hidden}
.seg button{border:0;background:none;color:var(--ink);font:inherit;font-size:13px;padding:6px 14px;cursor:pointer}
.seg button[aria-pressed=true]{background:var(--mark-tile);color:var(--mark-glyph)}
main{max-width:1100px;margin:0 auto;padding:12px 16px 40px;display:grid;gap:14px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:12px}
.card h2{font-size:16px;margin:0} .where{color:var(--muted);font-size:13px;margin:2px 0 8px;overflow-wrap:anywhere}
.chip{display:inline-block;font-size:12px;padding:1px 8px;border-radius:999px;border:1px solid var(--line);margin-inline-start:6px}
.chip.live{background:var(--mark-tile);color:var(--mark-glyph);border-color:var(--mark-tile)}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:8px}
.pair[data-mode=before] figure.after,.pair[data-mode=after] figure.before{display:none}
.pair[data-mode=before],.pair[data-mode=after]{grid-template-columns:1fr}
figure{margin:0;cursor:pointer;min-width:0}
figcaption{font-size:12px;font-weight:700;margin-bottom:4px;color:var(--muted)}
figure.after figcaption{color:var(--mark-tile)}
.shot{display:block;width:100%;height:auto;border:1px solid var(--line);border-radius:10px}
.pair[data-mode=before] .shot:not(.wide),.pair[data-mode=after] .shot:not(.wide){max-width:375px;margin:0 auto}
.files,.code{display:flex;align-items:flex-end;justify-content:center;gap:14px;padding:16px 8px;border:1px solid var(--line);border-radius:10px;min-height:150px;flex-wrap:wrap}
.files img{image-rendering:auto} .files img.round{border-radius:50%}
.mk{display:inline-block} .mk svg{display:block;width:100%;height:100%}
.mk .t{fill:var(--mark-tile)} .mk .m{fill:var(--mark-glyph)} .mk .a{fill:var(--mark-accent)}
.code.nog{color:var(--ink)} .code.nog .mk .t{fill:none} .code.nog .mk .m{fill:currentColor}
.miss{padding:30px;text-align:center;color:var(--muted);border:1px dashed var(--line);border-radius:10px}
html.card-only header,html.card-only .seg{display:none} html.card-only main{padding:10px;max-width:none}
"""

JS = """
const setAll=m=>{document.querySelectorAll('.pair').forEach(p=>p.dataset.mode=m);mark(document.querySelector('header .seg'),m);
  document.querySelectorAll('.card .seg').forEach(s=>mark(s,m))};
const mark=(seg,m)=>seg&&seg.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.m===m));
document.querySelector('header .seg').addEventListener('click',e=>{const b=e.target.closest('button');if(b)setAll(b.dataset.m)});
document.querySelectorAll('.card').forEach(c=>{const p=c.querySelector('.pair'),s=c.querySelector('.seg');
  s.addEventListener('click',e=>{const b=e.target.closest('button');if(b){p.dataset.mode=b.dataset.m;mark(s,b.dataset.m)}});
  p.addEventListener('click',e=>{if(!e.target.closest('figure'))return;const m=p.dataset.mode==='before'?'after':p.dataset.mode==='after'?'before':'after';
    p.dataset.mode=m;mark(s,m)})});
const only=new URLSearchParams(location.search).get('only');
if(only){document.documentElement.classList.add('card-only');document.querySelectorAll('.card').forEach(c=>{if(c.id!==only)c.remove()})}
"""


def page(shots: pathlib.Path) -> str:
    tokens = (ROOT / "platform-base/bina-ui/theme-tokens.css").read_text(encoding="utf-8")
    seg = ('<div class="seg" role="group"><button data-m="both" aria-pressed="true">זה לצד זה</button>'
           '<button data-m="before" aria-pressed="false">לפני</button><button data-m="after" aria-pressed="false">אחרי</button></div>')
    cards = []
    for place in PLACES:
        pid, title, where, status, kind, spec = place
        wide = " wide" if spec.get("wide") else ""
        b, a = side(place, "before", shots), side(place, "after", shots)
        if wide:
            b, a = b.replace('class="shot"', 'class="shot wide"'), a.replace('class="shot"', 'class="shot wide"')
        lab_b, lab_a = ("כמו היום", "ההצעה") if status == "proposal" else ("לפני", "אחרי")
        cards.append(
            f'<section class="card" id="{pid}"><div class="row"><div><h2>{html.escape(title)}'
            f'<span class="chip {status}">{STATUS[status]}</span></h2><p class="where">{html.escape(where)}</p></div>{seg}</div>'
            f'<div class="pair" data-mode="both"><figure class="before"><figcaption>{lab_b}</figcaption>{b}</figure>'
            f'<figure class="after"><figcaption>{lab_a}</figcaption>{a}</figure></div></section>')
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>הסמל החדש — לפני ואחרי</title>'
            f'<style>{tokens}\n{CSS}</style></head><body><header><h1>הסמל החדש — לפני ואחרי, בכל מקום</h1>'
            f'<p class="sub">DGO-2994 · {len(PLACES)} מקומות · לחיצה על תמונה מחליפה בין לפני לאחרי</p>{seg}</header>'
            f'<main>{"".join(cards)}</main><script>{JS}</script></body></html>')


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--shots", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(pathlib.Path(a.shots)), encoding="utf-8")
    print(out, out.stat().st_size, "bytes,", len(PLACES), "places")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
