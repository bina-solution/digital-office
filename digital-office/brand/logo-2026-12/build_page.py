#!/usr/bin/env python3
"""build_page.py — the examples page of the new logo (DGO-2994): page.src.html + the data logo.py measures and draws.

    python3 build_page.py --root <office checkout> --plan <dir of switch-plan.json, switch-lints.txt, the patches>
                          [--his <dir of his frames>] [--out logo-examples.html]

Run logo.py first (it writes svg/, anim/, png/). Everything the page shows is computed here from today's
platform-base/bina-ui/brand/logo.svg; the page is one file (data: URIs), for the drive's /מיתוג/ and an artifact.
"""
import argparse
import base64
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import logo as L  # noqa: E402

HIS = [  # file stem, time, caption, wide — his own drawings: bs114 (2026-12-05) and DGO-1788 (2026-11-10)
    ("bs114-2538-a-laptop", "bs114 · 25:38", "הסימן מסובב בעיגול: המסך, הפס בפנים, והקו למטה. לידו ה-10 של היום", False),
    ("bs114-2551-b-arms-up", "bs114 · 25:51", "שורה: ה-10, איש בידיים פתוחות, ומתנה", False),
    ("bs114-2614-c-page", "bs114 · 26:14", "הדף: הסימנים בעיגולים, והאנשים", False),
    ("bs114-2624-e-line", "bs114 · 26:24", "הקו העומד, ליד ה-i0 בריבוע", False),
    ("bs114-2637-f-line-man", "bs114 · 26:37", "הקו, והאיש שיוצא ממנו", False),
    ("bs114-2654-h-poses", "bs114 · 26:54", "שורה של אנשים בתנוחות", False),
    ("bs114-2707-i-clock", "bs114 · 27:07", "תנוחות, והשעון", False),
    ("dgo-1788-transform", "DGO-1788", "ה-i, ה-i העבה, הרגליים נפרדות, הידיים יוצאות, הדמות. הראש הוא הנקודה", True),
    ("dgo-1788-figures", "DGO-1788", "הדמויות מהסקיצה", False),
    ("dgo-1788-page", "DGO-1788", "הדף כולו", False),
]
SHEET_NOTES = ["1 × 6 u: הסימן של עזריה", "הנקודה עולה מהקו", "הרגליים נפרדות", "הידיים יוצאות", "במנוחה", "תא-דה"]
POSES = [("הולך", ("walk", 0.0)), ("מסתובב", ("spin", 0.12)), ("מחכה, ידיים על המותניים", ("clock", 0.15)),
         ("מקיש ברגל", ("clock", 0.24)), ("מגרד בראש", ("scratch", 0.30)), ("יד על הפנים", ("facepalm", 0.45))]
WHEN = {"transform": "פתיחה: כשעזריה נכנס לשיחה, או בטעינה הראשונה של הלשכה",
        "walk": "כשמשהו עובד: מסמך נקרא, סנכרון, OCR",
        "spin": "עדיין טוען, אחרי כמה שניות של הליכה",
        "clock": "כשזה לוקח הרבה זמן",
        "scratch": "404: הדף לא נמצא",
        "facepalm": "שגיאה: משהו השתבש"}
ANAT = [  # {…} is a number, set left-to-right inside the Hebrew line
    ("הקו: עובי כל איבר", "{1 u}, כלומר {71.25} בלוגו"), ("קצוות", "{0.27 u}, כמו בלוגו"), ("הראש = נקודת ה-i", "{1 × 1 u}, מנטה"),
    ("הצוואר = הרווח של ה-i", "{0.5 u}"), ("הגוף", "{1 × 3 u}"), ("יד: זרוע + אמה", "{1.5 + 1.4 u}"),
    ("רגל: ירך + שוק", "{1.7 + 1.8 u}"), ("מפרקים", "עיגול בקוטר {1 u}"), ("גובה", "{7.5 u}"),
    ("סגור", "{1 × 6 u}: הסימן של עזריה")]


def data_uri(path: pathlib.Path, mime: str) -> str:
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def parts_svg(M, els, title="") -> str:
    """The mark from four boxes in pixels (line, outer, inner, apps), on today's tile, in today's dialect."""
    t0, side = M["cx"] - M["side"] / 2, M["side"]
    f2 = L.f2
    lx0, ly0, lx1, ly1, lr = els["line"]; ax0, ay0, ax1, ay1, ar = els["apps"]; o, i = els["outer"], els["inner"]
    d = L.rpath(*o) + L.rpath(i[0], i[1], i[2], i[3], i[4], cw=False)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{f2(t0)} {f2(t0)} {f2(side)} {f2(side)}"><title>{title}</title>'
            f'<rect fill="{L.TILE}" x="{f2(t0)}" y="{f2(t0)}" width="{f2(side)}" height="{f2(side)}" rx="{f2(M["tile_rx"])}"/>'
            f'<rect x="{f2(lx0)}" y="{f2(ly0)}" width="{f2(lx1 - lx0)}" height="{f2(ly1 - ly0)}" rx="{f2(lr)}" fill="{L.WHITE}"/>'
            f'<path d="{d}" fill="{L.WHITE}"/>'
            f'<rect x="{f2(ax0)}" y="{f2(ay0)}" width="{f2(ax1 - ax0)}" height="{f2(ay1 - ay0)}" rx="{f2(ar)}" fill="{L.MINT}"/></svg>')


def derivation(M):
    """Step 1 (one line, where today's mark stands) and the plain 90° turn of that picture, both in pixels."""
    U, cx, cy = M["U"], M["cx"], M["cy"]
    left, top = M["today"]["dot_at"]
    parts = M["today"]["parts"]
    line = (1, parts[0][1], parts[0][2], parts[0][3], (parts[1][2] + parts[1][4]) - parts[0][2], parts[0][5])
    merged = [line] + parts[2:]
    px = {}
    for name, (s, x0, y0, w, h, r) in zip(["line", "outer", "inner", "apps"], merged):
        px[name] = (left + x0 * U, top + y0 * U, left + (x0 + w) * U, top + (y0 + h) * U, r * U)
    mx, my = L.medians(merged)
    ink1 = (left + mx * U, top + my * U)
    turned = {}
    for name, (x0, y0, x1, y1, r) in px.items():         # (x, y) → (cx + (y − cy), cy − (x − cx)): the line goes down
        turned[name] = (cx + (y0 - cy), cy - (x1 - cx), cx + (y1 - cy), cy - (x0 - cx), r)
    g = lambda els: (min(e[0] for e in els.values()), min(e[1] for e in els.values()))
    return px, ink1, turned, g(px), g(turned)


def tokens_css(root: pathlib.Path) -> str:
    css = (root / "platform-base/bina-ui/theme-tokens.css").read_text(encoding="utf-8")
    # the page is light; a stage asks for dark by its class. The system's own dark (@media) is not followed here.
    a, b = css.find("@media (prefers-color-scheme:dark){"), css.find(':root[data-theme="midnight"]{')
    if a < 0 or b < 0 or b < a:
        raise SystemExit("theme-tokens.css: the dark blocks moved — read it and update tokens_css()")
    css = css[:a] + css[b:]
    css = css.replace(':root,:root[data-theme="light"]{', ':root,:root[data-theme="light"],.scheme-light{', 1)
    css = css.replace(':root[data-theme="midnight"]{', ':root[data-theme="midnight"],.scheme-dark{', 1)
    if ".scheme-light{" not in css or ".scheme-dark{" not in css:
        raise SystemExit("theme-tokens.css: the light/dark block heads moved")
    return css


def uniq(svg: str, k: list) -> str:
    k[0] += 1
    return svg.replace("gclip", f"gclip-s{k[0]}")


def anatomy_svg(k):
    """The resting figure with its two measures drawn on: the height (7.5 u) and the head (1 u)."""
    f2 = L.f2
    marks = ('<g fill="none" stroke="#7ecfad" stroke-width=".8">'
             '<path d="M33 0V75M30 0H36M30 75H36"/><path d="M-12 0V10M-15 0H-9M-15 10H-9"/></g>'
             '<g fill="#7ecfad" font-family="Noto Sans,sans-serif" font-size="5" font-weight="700">'
             '<text x="36" y="39">7.5u</text><text x="-27" y="7">1u</text></g>')
    svg = L.figure_svg(pose={}, posed=True, cls="fig posed")
    return uniq(svg.replace("</svg>", marks + "</svg>"), k)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--root", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--his", default=str(HERE / "his"))
    ap.add_argument("--n", default="context/private/daily/2026-12-09-wed/shabbat/logo")
    ap.add_argument("--out", default=str(HERE / "logo-examples.html"))
    a = ap.parse_args()
    root, plan_dir, his = pathlib.Path(a.root), pathlib.Path(a.plan), pathlib.Path(a.his)
    today = L.read_today(root / "platform-base/bina-ui/brand/logo.svg")
    if today.get("dot") is None:
        raise SystemExit("today's logo.svg is already the new one: the page compares against svg/today-logo.svg — keep that")
    M = L.measure(today)
    px, ink1, turned, g1, gp = derivation(M)
    U = M["U"]
    nb = M["new"]["bbox"]
    k = [0]
    svg = {
        "today": today["svg"],
        "todayFull": re.sub(r'(<rect fill="#1b5e4a"[^>]*?) rx="[^"]+"', r"\1", today["svg"], count=1),
        "step1": parts_svg(M, px, "צעד 1"),
        "neu": L.office_svg(M),
        "pure": parts_svg(M, turned, "סיבוב פשוט"),
        "az": L.azaria_svg(M),
        "azFull": L.azaria_svg(M, full_bleed=True),
    }
    ov = {"today": [*M["today"]["dot_at"], M["cx"], M["cy"]], "step1": [*g1, *ink1],
          "neu": [nb[0], nb[1], M["cx"], M["cy"]], "pure": [*gp, *M["pure"]["ink_centre"]]}
    m = {"rule_err": M["today"]["rule_err"], "tile_u": M["side"] / U, "tile_pct": 100 * M["tile_rx"] / M["side"],
         "cap_u": M["cap"] / U, "ink_today": M["today"]["ink"], "ink_new": M["new"]["ink"],
         "clear_today": M["today"]["clear"], "clear_new": M["new"]["clear"], "pure_off": M["pure"]["off"],
         "pure_off_px": [v * U for v in M["pure"]["off"]], "U": U}
    # the character
    sheet = []
    for (he, en, spec), note in zip(L.SHEET_POSES, SHEET_NOTES):
        pose = L.pose_at(*spec) if spec else {}
        sheet.append({"he": he, "note": note, "svg": uniq(L.figure_svg(pose=pose, posed=True, cls="fig posed"), k)})
    poses = [{"he": he, "svg": uniq(L.figure_svg(pose=L.pose_at(*spec), posed=True, cls="fig posed"), k)} for he, spec in POSES]
    anims = []
    for name in L.ANIMS:
        gif, gifl = HERE / "anim" / f"{name}.gif", HERE / "anim" / f"{name}-light.gif"
        dur = L.ANIMS[name][0]
        anims.append({"key": name, "he": L.TITLES[name][0], "when": WHEN[name], "dur": dur, "frames": max(2, round(dur * 20)),
                      "kb": round(gif.stat().st_size / 1024), "gif": data_uri(gif, "image/gif"), "gifL": data_uri(gifl, "image/gif"),
                      "svg": (HERE / "anim" / f"{name}.svg").read_text(encoding="utf-8"),
                      "svgL": (HERE / "anim" / f"{name}-light.svg").read_text(encoding="utf-8")})
    his_items = []
    for stem, t, cap, wide in HIS:
        p = his / f"{stem}.jpg"
        his_items.append({"key": stem.split("-", 2)[-1] if stem.startswith("bs114") else stem, "src": data_uri(p, "image/jpeg"),
                          "t": t, "cap": cap, "wide": wide})
    # the switch
    plan = json.loads((plan_dir / "switch-plan.json").read_text(encoding="utf-8"))
    az_patch = (plan_dir / "logo-switch-azaria.patch").read_text(encoding="utf-8", errors="replace")
    plan["azaria"] = [{"path": p} for p in re.findall(r"^diff --git a/(\S+) b/", az_patch, re.M)]
    copies = [r["score"] for r in plan["raster"] if r["copy"]]
    others = [r["score"] for r in plan["raster"] if not r["copy"]]
    plan["max_copy"], plan["min_other"] = max(copies), min(others)
    lints = (plan_dir / "switch-lints.txt").read_text(encoding="utf-8")
    secs = re.split(r"^== (.+)$", lints, flags=re.M)[1:]
    secs = {secs[i]: re.sub(r"^\{.*\}$", "", secs[i + 1], flags=re.M).strip() for i in range(0, len(secs), 2)}
    base = next(iter(secs.values()))
    fails = sorted(set(re.findall(r"^(G\d+) FAIL", base, re.M)))
    # [label, Hebrew text, code] rows: what fails on HEAD (others' files), then each patch as a difference
    lines = [["HEAD", f"{plan['head']}: " + (" ו-".join(fails) + " נכשלים כבר, על קבצים שהתיקון לא נוגע בהם" if fails else "הכול עובר"), ""]]
    lines += [["G82", "קובץ של אחרים:", ln.strip()] for ln in base.splitlines() if re.match(r"\s+\S+: \d+ -> \d+", ln)]
    g27 = [m.group(1) for m in re.finditer(r"^FAIL\s+(\S+?):", base, re.M)]
    lines += [["G27", "קובץ של אחרים:", p] for p in g27] or \
             [["G27", "קובץ של אחרים:", ln.split(".")[0]] for ln in base.splitlines() if re.match(r"^\S.*drifted", ln)]
    names = {"after the office patch": "אחרי תיקון הלוגו", "after the Azaria patch": "אחרי תיקון עזריה"}
    for name, body in list(secs.items())[1:]:
        lines.append(["✓" if body == base else "✗", f"{names.get(name, name)}: " +
                      ("אותן שורות בדיוק, אפס כשלונות חדשים" if body == base else "השתנה, לבדוק"), ""])
    data = {"svg": svg, "ov": ov, "m": m, "fig": L.figure_svg(), "his": his_items, "sheet": sheet,
            "anatomy": anatomy_svg(k), "anat": ANAT, "poses": poses, "anims": anims, "plan": plan,
            "where": {"n": a.n}, "lints": lines}
    fig_css = (L.FIG_BASE_CSS + "\n" + L.rest_css(".fig:not(.posed)") + "\n"
               + "\n".join(L.css_for(n, f".a-{n}") for n in L.ANIMS))
    src = (HERE / "page.src.html").read_text(encoding="utf-8")
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    for key, val in (("/*__TOKENS__*/", tokens_css(root)), ("/*__FIG_CSS__*/", fig_css), ("__DATA__", js)):
        if src.count(key) != 1:
            raise SystemExit(f"page.src.html: {key} must occur once")
        src = src.replace(key, val)
    out = pathlib.Path(a.out)
    out.write_text(src, encoding="utf-8", newline="\n")
    print(f"{out}  {out.stat().st_size // 1024} KB  sheet {len(sheet)}  poses {len(poses)}  loops {len(anims)}  "
          f"his {len(his_items)}  switch {plan['totals']}  azaria {len(plan['azaria'])}")
    print("\n".join(" ".join(r) for r in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
