#!/usr/bin/env python3
"""apply.py — the switch, prepared and never run on the live tree by itself (DGO-2994).

Today's «i0» → the new office logo in every file that draws it, and with --azaria Azaria's mark where Azaria is:
the bot's Telegram picture (apps/azaria-group/server/dgo-mark.jpg, which look.py uploads when it changes) and the
«ע» in the Azaria app's header (apps/bina-ds/web/app.js). Nothing goes live before the owner picks (msgs 2850, 3606).

How it finds every copy, mechanically (AGENTS.md non-negotiable 8):
  * vector copies: `git grep -l -F` on today's «0» path; each file must hold the four parts (dot, body, 0, apps) the
    same number of times, or it is refused and named — never half-rewritten. A copy inside an encoded SVG data URI
    («data:image/svg+xml,%3Csvg…», «…;base64,PHN2Zy…») is decoded, counted and rewritten like any other, then encoded
    as it was written;
  * a file that names today's frame (its viewBox) without drawing the mark — a selector, a test — is named, not
    rewritten: what it should select is its owner's call;
  * raster copies: every tracked PNG/JPG/ICO named like an icon, logo, favicon or mark, compared with today's mark
    rendered at its own size (rounded tile and full-bleed); a mean difference under --match (0–255) is a copy;
  * the study's record (digital-office/brand/io/), this folder and legacy/ are never touched.

    python3 apply.py --plan plan.json            # what it would change, and the proof it found every copy
    python3 apply.py --write <checkout>          # rewrite a THROWAWAY checkout (the patch is its git diff)

The patch for the owner's yes is made by make-patch.sh from --write on a copy of HEAD; apply-logo.sh lands it.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import pathlib
import re
import subprocess
import sys
import urllib.parse

from PIL import Image, ImageChops, ImageStat

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import logo  # noqa: E402

# never rewritten: the study's record, this folder, the retired tree, artifacts, and context/ (notes and records —
# the run's own copies of the patches and the page live there and must stay as they were made)
SKIP = ("digital-office/brand/io/", "digital-office/brand/logo-2026-12/", "legacy/", "ci-artifacts/", "context/")
AZARIA_PATHS = {"apps/bina-ds/web/app.js", "apps/bina-ds/web/app.css", "apps/azaria-group/server/dgo-mark.jpg"}
RASTER_NAME = re.compile(r"(icon|logo|favicon|mark|apple-touch)[^/]*\.(png|jpe?g|ico)$", re.I)


def git(root, *args):
    return subprocess.run(["git", "--no-optional-locks", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def grep_l(root, *terms):
    """The tracked files holding any of the terms (none is an answer, exit 1; any other failure is raised)."""
    args = sum((["-e", t] for t in terms), [])
    r = subprocess.run(["git", "--no-optional-locks", "grep", "-l", "-F", *args], cwd=root, capture_output=True, text=True)
    if r.returncode not in (0, 1):
        raise RuntimeError(f"git grep failed ({r.returncode}): {r.stderr.strip()[:300]}")
    return r.stdout.split()


def read(p):
    """A text file exactly as stored: CRLF stays CRLF (write_text(newline="") writes it back the same)."""
    with open(p, encoding="utf-8", newline="") as fh:
        return fh.read()


def patterns(today, M):
    """The four parts of today's mark as regexes (attributes after rx kept), and what each becomes."""
    esc = lambda v: re.escape(logo.f2(v))
    d, b, a = today["dot"], today["body"], today["apps"]
    rect = lambda r: (rf'<rect x="{esc(r["x"])}" y="{esc(r["y"])}" width="{esc(r["width"])}" '
                      rf'height="{esc(r["height"])}" rx="{esc(r["rx"])}"')
    e = M["new"]["els"]; cap = logo.f2(M["cap"])
    lx0, ly0, lx1, ly1, _ = e["line"]; ax0, ay0, ax1, ay1, _ = e["apps"]
    o, i = e["outer"], e["inner"]
    new_d = logo.rpath(o[0], o[1], o[2], o[3], o[4]) + logo.rpath(i[0], i[1], i[2], i[3], i[4], cw=False)
    # the frame (msg 3818): today's viewBox and tile — rounded or full-bleed — become the official square, the glyph
    # 75% of its side, no corners; the tile keeps its own fill or class, so it stays the logo's green
    vb = today["vb"]; t0, side, _, _ = logo.framing(M, logo.OFFICIAL)
    old_vb = " ".join(logo.f2(v) for v in vb)
    new_box = f'x="{logo.f2(t0)}" y="{logo.f2(t0)}" width="{logo.f2(side)}" height="{logo.f2(side)}"'
    return [
        ("viewbox", re.compile(re.escape(f'viewBox="{old_vb}"')), f'viewBox="{logo.f2(t0)} {logo.f2(t0)} {logo.f2(side)} {logo.f2(side)}"'),
        ("tile", re.compile(re.escape(f'x="{logo.f2(vb[0])}" y="{logo.f2(vb[1])}" width="{logo.f2(vb[2])}" height="{logo.f2(vb[3])}"')
                            + r'(?: rx="' + re.escape(logo.f2(today["tile"]["rx"])) + '")?'), new_box),
        ("dot", re.compile(rect(d) + r'([^>]*)/>'), ""),
        ("body", re.compile(rect(b) + r'([^>]*)/>'),
         f'<rect x="{logo.f2(lx0)}" y="{logo.f2(ly0)}" width="{logo.f2(lx1 - lx0)}" height="{logo.f2(ly1 - ly0)}" rx="{cap}"\\1/>'),
        # the 0's path, also where Python source splits it over adjacent string literals ('…'\n    '…')
        ("zero", re.compile(r"(?:'\s*\n\s*')?".join(re.escape(c) for c in today["path_d"])), new_d),
        ("apps", re.compile(rect(a)),
         f'<rect x="{logo.f2(ax0)}" y="{logo.f2(ay0)}" width="{logo.f2(ax1 - ax0)}" height="{logo.f2(ay1 - ay0)}" rx="{cap}"'),
    ]


def drawable(txt, today, M):
    """An Android vector drawable of the i0 (packaging/android/…/ic_launcher_foreground.xml): its four <path>s, in the
    SVG's own coordinates, known by their first point (x + rx, y), become the new logo's three — the dot goes, the
    fills (@color/ink, @color/mint) stay. None unless each of the four is there exactly once."""
    e = M["new"]["els"]; cap = M["cap"]; o, i = e["outer"], e["inner"]
    at = lambda r: f'M{logo.f2(r["x"] + r["rx"])},{logo.f2(r["y"])}'
    new_d = {at(today["dot"]): None,
             at(today["body"]): logo.rpath(*e["line"][:4], cap),
             re.match(r"M[\d.]+ [\d.]+", today["path_d"]).group(0).replace(" ", ","):
                 logo.rpath(*o) + logo.rpath(*i, cw=False),
             at(today["apps"]): logo.rpath(*e["apps"][:4], cap)}
    # each <path> with the one-line comment that names it, so the dot goes with its «<!-- the head -->» (and CRLF whole)
    els = list(re.finditer(r'(?:[ \t]*<!--[^\n]*-->\r?\n)?[ \t]*<path\b[^>]*?android:pathData="([^"]*)"[^>]*/>(?:\r?\n)?', txt))
    found = {k: [m for m in els if re.match(re.escape(k) + r"[A-Za-z]", m.group(1))] for k in new_d}
    if any(len(v) != 1 for v in found.values()):
        return None
    for k, (m,) in sorted(found.items(), key=lambda kv: -kv[1][0].start()):   # from the end: offsets stay true
        rep = "" if new_d[k] is None else m.group(0).replace(m.group(1), new_d[k])
        txt = txt[:m.start()] + rep + txt[m.end():]
    return txt


def encoded_uris(txt, head):
    """Every encoded SVG data URI in a text whose SVG draws today's mark → [(start, end, decoded, encode)] of its
    payload:
      * URL-encoded (the pixel demo's `const MARK = "data:image/svg+xml;charset=utf-8,%3Csvg%20…"`): the safe set is
        read off the payload itself — the characters it leaves unescaped — so the new one is encoded the same way;
      * base64 (the simulation's inlined tab icon, `href="data:image/svg+xml;base64,PHN2Zy…"`).
    A payload that is not a whole SVG once decoded (one split over string literals or wrapped over lines, which the match
    stops short of), or that its encoder does not reproduce exactly, comes back with decoded None, to be refused and
    named — whether or not the part matched shows the mark."""
    out = []

    def whole(dec):
        return dec is not None and dec.rstrip().endswith("</svg>")
    for m in re.finditer(r"data:image/svg\+xml([^,\"'\s]*),([^\"'\s<>]*%3[Cc][^\"'\s<>]*)", txt):
        if "base64" in m.group(1):                                          # the loop below reads those
            continue
        raw = m.group(2)
        dec = urllib.parse.unquote(raw)
        if whole(dec) and head not in dec:
            continue
        safe = "".join(sorted({c for c in re.sub(r"%[0-9A-Fa-f]{2}", "", raw) if not c.isalnum() and c not in "_.-~"}))
        enc = lambda s, safe=safe: urllib.parse.quote(s, safe=safe)
        out.append((m.start(2), m.end(2), dec if whole(dec) and enc(dec) == raw else None, enc))
    for m in re.finditer(r"data:image/svg\+xml[^,\"'\s]*;base64,([A-Za-z0-9+/]+=*)", txt):
        raw = m.group(1)
        try:
            dec = base64.b64decode(raw, validate=True).decode("utf-8")
        except ValueError:
            dec = None
        if whole(dec) and head not in dec:
            continue
        enc = lambda s: base64.b64encode(s.encode("utf-8")).decode("ascii")
        out.append((m.start(1), m.end(1), dec if whole(dec) and enc(dec) == raw else None, enc))
    out.sort(key=lambda u: u[0])
    if any(a[1] > b[0] for a, b in zip(out, out[1:])):                    # one match ran into the next: refuse
        return [(out[0][0], out[-1][1], None, None)]
    return out


def vector_plan(root, today, M):
    head = re.match(r"M[\d.]+ [\d.]+", today["path_d"]).group(0)            # «M429.06 276.79»: the 0's first point
    # …and its comma form, as an Android vector drawable writes it (pathData="M429.06,276.79…"): such a file draws
    # the mark too; drawable() rewrites it, or it is refused and named — never silently left out. And its URL-encoded
    # form («M429.06%20276.79»), as a data URI carries it, and every base64 SVG data URI (decoded below).
    forms = (head, head.replace(" ", ","), urllib.parse.quote(head))
    files = [f for f in grep_l(root, *forms, "data:image/svg+xml;base64,") if not f.startswith(SKIP)]
    pats = patterns(today, M)
    plan, refused = [], []
    for f in files:
        txt = read(root / f)
        uris = encoded_uris(txt, head)
        if not uris and not any(s in txt for s in forms):                 # a base64 SVG that is not the mark
            continue
        if any(dec is None for _, _, dec, _ in uris):
            refused.append({"path": f, "encoded": "a data URI this tool cannot re-encode as it was written"})
            continue
        counts = {name: len(rx.findall(txt)) + sum(len(rx.findall(dec)) for _, _, dec, _ in uris)
                  for name, rx, _ in pats}
        if f.endswith(".xml") and not any(counts.values()) and (new := drawable(txt, today, M)) is not None:
            plan.append({"path": f, "copies": 1, "new": new})
            continue
        if len(set(counts.values())) != 1 or not counts["zero"]:
            refused.append({"path": f, "counts": counts})
            continue

        def switch(s):
            for _, rx, rep in pats:
                s = rx.sub(rep, s)
            return s
        new = txt
        for start, end, dec, enc in reversed(uris):                        # from the end: offsets stay true
            new = new[:start] + enc(switch(dec)) + new[end:]
        plan.append({"path": f, "copies": counts["zero"], "new": switch(new)})
    return plan, refused


def frame_named(root, today, drawn):
    """Files that name today's frame — its viewBox, plain or URL-encoded — and draw no copy of the mark: a selector
    that looks for the mark by its frame, a test. Named, never rewritten."""
    vb = 'viewBox="' + " ".join(logo.f2(v) for v in today["vb"]) + '"'
    return [f for f in grep_l(root, vb, urllib.parse.quote(vb, safe="/")) if not f.startswith(SKIP) and f not in drawn]


def flat(im):
    """An image as RGB on white (ICO: its largest picture)."""
    if getattr(im, "format", "") == "ICO":
        sizes = sorted(im.info.get("sizes", [im.size]))
        im.size = sizes[-1]
    im = im.convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    return Image.alpha_composite(bg, im).convert("RGB")


def score(a, b):
    return sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3


def raster_plan(root, today, M, match):
    out = []
    for f in git(root, "ls-files").split("\n"):
        if not f or f.startswith(SKIP) or "/vendor/" in f or "node_modules/" in f or not RASTER_NAME.search(f):
            continue
        try:
            im = Image.open(root / f)
            fmt = im.format
            ico = sorted(im.info.get("sizes", [])) if fmt == "ICO" else []    # before flat() picks the largest
            pic = flat(im)
        except Exception as e:  # a file Pillow cannot read is named, not guessed
            out.append({"path": f, "error": str(e)[:80]})
            continue
        w, h = pic.size
        if w != h or w < 16:
            continue
        best = None
        for full in (False, True):
            ref = flat(logo.render_mark_png("today", M, w, full_bleed=full, today=today))
            s = score(pic, ref)
            if best is None or s < best[0]:
                best = (s, full)
        rec = {"path": f, "px": w, "format": fmt, "score": round(best[0], 2), "full_bleed": best[1],
               "copy": best[0] <= match}
        if ico:
            rec["ico_sizes"] = [list(s) for s in ico]
        out.append(rec)
    return out


def render_like(rec, M, kind="office"):
    """The new mark in the copy's own size and format — the official one (msg 3818: 75%, no corners), whether the
    copy it replaces was rounded or full-bleed."""
    im = logo.render_mark_png(kind, M, rec["px"], ratio=logo.OFFICIAL)
    buf = io.BytesIO()
    if rec["format"] == "JPEG":
        flat(im).save(buf, "JPEG", quality=92)          # on white: a rounded tile's corners never turn black
    elif rec["format"] == "ICO":
        sizes = [tuple(s) for s in rec.get("ico_sizes") or [(rec["px"], rec["px"])]]   # the file's own set, kept
        big = logo.render_mark_png(kind, M, max(s[0] for s in sizes), ratio=logo.OFFICIAL)
        big.save(buf, "ICO", sizes=sizes)
    else:
        im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# The corners a stylesheet puts back on the mark (msg 3810 «בלי פינות בכלל», 3829 «כל מקום»): every rule that rounds an
# element showing the mark, exactly as each copy spells it — the site's pages each carry their own <style>, so the
# same rule is in ~200 files. A rule is rewritten only where it is spelled exactly so; anything else is left and named.
CORNERS = [
    (".brand .mark{width:34px;height:34px;border-radius:9px;", ".brand .mark{width:34px;height:34px;border-radius:0;"),
    (".brand .mark{border-radius:12px;", ".brand .mark{border-radius:0;"),
    ("img.mark{border-radius:9px}", "img.mark{border-radius:0}"),
    (".dgo-mark{display:inline-block;width:1.35em;height:1.35em;vertical-align:-.34em;margin-inline-start:.3em;border-radius:22%",
     ".dgo-mark{display:inline-block;width:1.35em;height:1.35em;vertical-align:-.34em;margin-inline-start:.3em;border-radius:0"),
]


def corners_plan(root):
    """Every tracked file holding one of CORNERS' rules → its text with the corners taken off."""
    plan = []
    files = set(git(root, "grep", "-l", "-F", *sum((["-e", old] for old, _ in CORNERS), [])).split())
    for f in sorted(files):
        if f.startswith(SKIP):
            continue
        txt = read(root / f)
        new, n = txt, 0
        for old, rep in CORNERS:
            n += new.count(old)
            new = new.replace(old, rep)
        plan.append({"path": f, "copies": n, "new": new})
    return plan


# The site's brand lockup is a bar (msg 3956, on the proposal «בלי רקע גם בבר של האתר»: «כן ואפשר להגדיל גם טיפה»): its
# mark has no ground and is a little larger — the glyph 88% of its box instead of 75% — and nothing is painted behind it.
# The same lockup stands on a light header, over the home's dark hero and in the dark footer, so an image cannot be
# right on all three: the mark is drawn inline, its line and screen in the lockup's own colour (currentColor), the apps
# bar in mint. Every page carries its own <style> and its own lockup, so each is rewritten where spelled exactly so.
BAR_ROOT = "digital-office/website/site/"
BAR_IMG = re.compile(r'<img class="mark" src="/assets/logo\.svg(?:\?v=\d+)?" alt="([^"]*)" width="34" height="34">')
BAR = [
    # the whole rule: its white colour was for a letter on the gradient, and the mark now takes the lockup's own
    (".brand .mark{width:34px;height:34px;border-radius:0;background:linear-gradient(135deg,var(--hero1),var(--green));"
     "display:grid;place-items:center;color:#fff;font-weight:800;font-size:.95rem}",
     ".brand .mark{width:34px;height:34px;border-radius:0;background:none;display:block;flex:none;color:inherit}"),
    (".brand .mark{border-radius:0;box-shadow:0 0 0 1px rgba(255,255,255,.28)}", ".brand .mark{border-radius:0;box-shadow:none}"),
]
BAR_RATIO = 0.88


def bar_svg(label):
    """The mark with no ground, from the official file's own shapes: the tile goes, the white parts take currentColor."""
    off = (HERE / "svg" / "official.svg").read_text(encoding="utf-8")
    side = 427.5 / BAR_RATIO                                       # the glyph's 6 u (logo.py) at BAR_RATIO of the box
    t0 = 500 - side / 2                                            # on the centre the medians rule put it
    shapes = re.sub(r'<rect fill="#1b5e4a"[^>]*/>', "", re.search(r"</title>(.*)</svg>", off, re.S).group(1))
    shapes = shapes.replace('fill="#fbfcfc"', 'fill="currentColor"')
    return (f'<svg class="mark" viewBox="{logo.f2(t0)} {logo.f2(t0)} {logo.f2(side)} {logo.f2(side)}" width="34" '
            f'height="34" role="img" aria-label="{label}">{shapes}</svg>')


def bar_plan(root):
    """Every page of the site with the lockup's image or one of BAR's rules → its text with the mark's ground taken off."""
    plan = []
    for f in sorted(grep_l(root, '<img class="mark" src="/assets/logo.svg', *(old for old, _ in BAR))):
        if not f.startswith(BAR_ROOT):
            continue
        txt = read(root / f)
        new, n = BAR_IMG.subn(lambda m: bar_svg(m.group(1)), txt)
        for old, rep in BAR:
            n += new.count(old)
            new = new.replace(old, rep)
        plan.append({"path": f, "copies": n, "new": new})
    return plan


AZ_SPAN = '<span class="mark" aria-hidden="true">ע</span>'


def azaria_plan(root, M):
    plan = []
    js = root / "apps/bina-ds/web/app.js"
    txt = read(js)
    n = txt.count(AZ_SPAN)
    svg = logo.azaria_svg(M, inline=True, ratio=logo.OFFICIAL)
    new_span = f'<span class="mark mk-az" aria-hidden="true">{svg}</span>'
    plan.append({"path": "apps/bina-ds/web/app.js", "copies": n, "new": txt.replace(AZ_SPAN, new_span), "ok": n == 2})
    css = root / "apps/bina-ds/web/app.css"
    ctext = read(css)
    anchor = re.search(r"^\.mark\{[^\n]*\}\r?\n", ctext, re.M)
    rule = (".mark.mk-az{background:none;border-radius:0;padding:0}.mark.mk-az svg{width:100%;height:100%;display:block}"
            ".mark.mk-az .t{fill:var(--mark-tile)}.mark.mk-az .m{fill:var(--mark-glyph)}"
            + ("\r\n" if "\r\n" in ctext else "\n"))
    plan.append({"path": "apps/bina-ds/web/app.css", "copies": 1 if anchor else 0,
                 "new": (ctext[:anchor.end()] + rule + ctext[anchor.end():]) if anchor else ctext, "ok": bool(anchor)})
    # the bot's picture (apps/azaria-group/server/dgo-mark.jpg) is not rewritten here any more: it is a round frame,
    # so it is logo.py's png/azaria-round-640.jpg (50%), landed by itself on the owner's pick (c574fb150, msg 3818)
    return plan


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", default=None, help="the checkout to read (default: this script's repo)")
    ap.add_argument("--plan", help="write the plan as JSON here (no file changes)")
    ap.add_argument("--write", help="REWRITE this checkout (a throwaway copy of HEAD, never the live tree)")
    ap.add_argument("--azaria", action="store_true", help="also Azaria's mark: the bot's picture and the app's header")
    ap.add_argument("--azaria-only", action="store_true", help="only Azaria's mark (the office's logo is left as it is)")
    ap.add_argument("--match", type=float, default=10.0, help="raster copy threshold, mean difference 0–255")
    ap.add_argument("--corners-only", action="store_true", help="only take off the corners stylesheets put on the mark")
    ap.add_argument("--bar-only", action="store_true", help="only the site's brand lockup: the mark with no ground")
    a = ap.parse_args()
    root = pathlib.Path(a.write or a.root or git(HERE, "rev-parse", "--show-toplevel").strip()).resolve()
    # --write only ever touches make-patch.sh's throwaway copy: any other place (the office, a worktree, the old
    # C: copy, a \\wsl.localhost path) is refused by what it is not, not by one spelling of what it must not be
    if a.write and not str(root).startswith("/tmp/logo-switch."):
        sys.exit("--write rewrites only make-patch.sh's throwaway copy under /tmp/logo-switch.*, never a checkout")
    if a.bar_only:
        plan = bar_plan(root)
        if a.write:
            for p in plan:
                (root / p["path"]).write_text(p["new"], encoding="utf-8", newline="")
        print(json.dumps({"bar_files": len(plan), "bar_rewrites": sum(p["copies"] for p in plan)}))
        return 0
    if a.corners_only:
        plan = corners_plan(root)
        if a.write:
            for p in plan:
                (root / p["path"]).write_text(p["new"], encoding="utf-8", newline="")
        print(json.dumps({"corner_files": len(plan), "corner_rules": sum(p["copies"] for p in plan)}))
        return 0
    today = logo.read_today(root / "platform-base/bina-ui/brand/logo.svg")
    if today["dot"] is None:
        # the switch landed: the record logo.py keeps of the i0 stands in for it, so a run finds the copies left
        today = logo.read_today(HERE / "svg" / "today-logo.svg")
    M = logo.measure(today)
    az = azaria_plan(root, M) if (a.azaria or a.azaria_only) else []
    if a.azaria_only:
        vec, refused, ras, named = [], [], [], []
    else:
        vec, refused = vector_plan(root, today, M)
        named = frame_named(root, today, {p["path"] for p in vec} | {r["path"] for r in refused})
        # the bot's picture is Azaria's by the owner's decision: it moves only with Azaria's patch
        ras = [r for r in raster_plan(root, today, M, a.match) if r["path"] not in AZARIA_PATHS]
    report = {
        "root": str(root), "head": git(root, "rev-parse", "--short", "HEAD").strip(),
        "vector": [{"path": p["path"], "copies": p["copies"]} for p in vec], "refused": refused,
        "frame_named": named,
        "raster": ras, "azaria": [{k: v for k, v in p.items() if k != "new"} for p in az],
        "totals": {"vector_files": len(vec), "vector_copies": sum(p["copies"] for p in vec),
                   "raster_copies": sum(1 for r in ras if r.get("copy")), "raster_checked": len(ras),
                   "refused": len(refused), "frame_named": len(named)},
    }
    if a.write:
        if refused:
            sys.exit(f"refused files (their parts do not add up) — nothing written: {json.dumps(refused)}")
        for p in vec:
            (root / p["path"]).write_text(p["new"], encoding="utf-8", newline="")
        for r in ras:
            if r.get("copy"):
                (root / r["path"]).write_bytes(render_like(r, M))
        for p in az:
            if not p["ok"]:
                sys.exit(f"{p['path']}: expected anchors not found — nothing more written")
            if p.get("binary"):
                (root / p["path"]).write_bytes(render_like(p, M, kind=p["binary"]))
            else:
                (root / p["path"]).write_text(p["new"], encoding="utf-8", newline="")
    if a.plan:
        pathlib.Path(a.plan).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report["totals"], ensure_ascii=False))
    for r in refused:
        print("REFUSED", r["path"], r.get("counts") or r.get("encoded"))
    for f in named:
        print("NAMES TODAY'S FRAME, NOT REWRITTEN", f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
