#!/usr/bin/env python3
"""small-spinner.py — the mark shown while the app loads is light, and is there from the start.  RUN at build time (DGO-2989).

    RUN python3 /app/patches/small-spinner.py      (Dockerfile, before patches/bundle-version.py, which renames assets/)

WHY. It is the first thing every opening draws, 24px high on a phone and 44 elsewhere, and upstream ships it as a 552x308 GIF:
428 KB, and 976 KB in the dark theme, on the same line as the code the person is waiting for (measured 2026-12-27). And it is
drawn by that code: an empty screen until some thirty chunks had run, 3 s, and 6 once first-paint.py asked for the rest too.

WHAT IT DOES. patches/spinner/{light,dark}.webp are those two GIFs, every frame, the same 2.31 s, at 88px high (44 at a
double-density screen): 67 KB and 104 KB. They take the GIFs' place in assets/ and in the one chunk that names them.
And the page draws the mark itself, by style alone, where and as large as the app will: for as long as the page's own empty
<div> is empty, which is until the app has drawn anything. Behind everything: whatever the app draws covers it. Its picture is
asked for before the stylesheet, which the first drawing waits for, or it would only be asked for after it.
Made with Pillow: each frame resized by LANCZOS, then WEBP quality 50, alpha_quality 60.

They are pictures of THESE GIFs: another one (upstream changed its mark) must FAIL THE BUILD, so that ours is made again
rather than shown in its place. Re-running is a no-op.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
OURS = pathlib.Path(__file__).resolve().parent / "spinner"
MADE_FROM = {"light": "8472d720d622f79af01542c7feb70e436199064f5e71a752ef4c2e5729b8f641",
             "dark": "73f6a4fe1e6ec9d4a7853b1cce42d58303e8dda2197b681ceb1f26405fa49eaf"}


MARK = "bina:small-spinner"
EMPTY = "<div></div>"                                       # what the page's body holds until the app draws
WAITING = "body:has(>div:empty:not([id]))::before"          # the page's other empty ones, the app's portals, carry an id
SHEET = '<link rel="stylesheet"'
#: the theme as the page's own script reads it a moment later: a dark one of another name (dark-contrast) has the light mark
AHEAD = ('<script data-by="' + MARK + '">(function(){var t,l=document.createElement("link");try{t=localStorage.getItem("theme")}catch(e){}'
         'l.rel="preload";l.as="image";l.fetchPriority="high";l.href=t==="dark"||(!t||t==="system")&&'
         'matchMedia("(prefers-color-scheme: dark)").matches?"/assets/%(dark)s":"/assets/%(light)s";document.head.appendChild(l)})()</script>')
STYLE = ('<style data-by="' + MARK + '">' + WAITING + '{content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;'
         'background:url(/assets/%(light)s) center/auto 24px no-repeat}'
         'html[data-theme=dark] ' + WAITING + '{background-image:url(/assets/%(dark)s)}'
         '@media(min-width:640px){' + WAITING + '{background-size:auto 44px}}</style>')


def refuse(why: str) -> None:
    print(f"REFUSING small-spinner: {why}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    assets = WEB / "assets"
    if not assets.is_dir():
        refuse(f"{assets} is not there (this runs before bundle-version.py)")
    page = WEB / "index.html"
    html = page.read_text(encoding="utf-8")
    if MARK in html:
        print("small-spinner: already in the bundle")
        return 0
    if html.count("</head>") != 1 or not 0 < html.find(SHEET) < html.find("</head>") or EMPTY not in html:
        refuse("the page has no single </head> with a stylesheet in it, or no empty <div> the app draws in: its shape changed")
    plan, names = [], {}
    for theme, made_from in MADE_FROM.items():
        gifs, ours = sorted(assets.glob(f"logo-spinner-{theme}-*.gif")), (OURS / f"{theme}.webp").read_bytes()
        if len(gifs) != 1:
            refuse(f"{len(gifs)} spinners for the {theme} theme in {assets}, not 1")
        if hashlib.sha256(gifs[0].read_bytes()).hexdigest() != made_from:
            refuse(f"{gifs[0].name} is not the picture patches/spinner/{theme}.webp was made from: make it again from this one")
        # a name of its own bytes: a browser that holds the old name keeps the old picture
        names[theme] = f"logo-spinner-{theme}-{hashlib.sha256(ours).hexdigest()[:8]}.webp"
        plan.append((gifs[0], names[theme], ours))
    texts = {p: p.read_text(encoding="utf-8", errors="surrogateescape") for p in (*assets.glob("*.js"), *assets.glob("*.css"))}
    for gif, _, _ in plan:
        if not any(gif.name in text for text in texts.values()):
            refuse(f"nothing names {gif.name}")
    for gif, name, ours in plan:
        naming = [p for p, text in texts.items() if gif.name in text]
        for p in naming:
            texts[p] = texts[p].replace(gif.name, name)
            p.write_text(texts[p], encoding="utf-8", errors="surrogateescape")
        before = gif.stat().st_size
        (assets / name).write_bytes(ours)
        gif.unlink()
        print(f"small-spinner: {gif.name} ({before} bytes) is {name} ({len(ours)}), in {', '.join(p.name for p in naming)}")
    html = html.replace(SHEET, AHEAD % names + SHEET, 1).replace("</head>", STYLE % names + "</head>")
    page.write_text(html, encoding="utf-8")
    print(f"small-spinner: {page} draws it until the app does")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
