#!/usr/bin/env python3
"""
mobile-sidebar.py — on a phone, Plane opens with its side menu closed.  RUN at build time.

    RUN python3 /app/patches/mobile-sidebar.py     (Dockerfile, with mobile-taps.py, before bundle-version.py)

WHY. Opened on a phone through the console, Plane drew its side menu over the page: two thirds of a 375px screen,
and the item's title beside it one letter per line (DGO-3904; the daily run's shot 2026-12-20 21:14). The menu's
starting state comes from `localStorage.app_sidebar_collapsed`, read once when the app mounts, and only when the key
is there (store-wrapper: `let e=…getItem(`app_sidebar_collapsed`);e&&m===void 0&&h(e?e===`true`:!1)`). A phone that
never chose has no key, so the menu starts open; and after one visit Plane itself stores `false` (measured on
Examplex's Plane at 375, 2026-12-21 09:43), so «fill the missing key» would leave every phone that ever opened Plane
the same. Below 768px Plane already closes the menu after every tap on a link (layout's `innerWidth<768`), so on a
phone «open» was never a choice that lasts.

WHAT IT DOES. At that mount, on a phone — below 768px AND a touch screen (`pointer: coarse`) — the menu starts
closed whatever is stored: `h(!0)`. Anywhere else the read is upstream's, unchanged: a stored choice is applied, no
key leaves upstream's default. The touch test is what keeps it to phones: on a computer the console opens Plane in a
672px window (measured at 1280×800), under 768 too, and that window's menu is not what was broken. The menu opens
and closes by its button as before; the change is only where it starts.

WHAT IT REFUSES. The anchor is that read, by its key: exactly one in the bundle, or the build fails — upstream moving
it would leave phones opening under the menu, silently. Re-running is a no-op (the patched read is looked for first).
Run once per frontend: PLANE_WEB_DIR=/app/web-en for the English office's (DGO-3535).
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
# `let e=localStorage&&localStorage.getItem(`app_sidebar_collapsed`);e&&m===void 0&&h(e?e===`true`:!1)`
ANCHOR = re.compile(r"let ([\w$]+)=localStorage&&localStorage\.getItem\(`app_sidebar_collapsed`\);"
                    r"\1&&([\w$]+)===void 0&&([\w$]+)\(\1\?\1===`true`:!1\)")
DONE = re.compile(r"getItem\(`app_sidebar_collapsed`\);[\w$]+===void 0&&\(window\.innerWidth<768&&")
PHONE = 'window.innerWidth<768&&window.matchMedia&&window.matchMedia("(pointer: coarse)").matches'


def patched(m: re.Match) -> str:
    e, state, toggle = m.group(1), m.group(2), m.group(3)
    return (f"let {e}=localStorage&&localStorage.getItem(`app_sidebar_collapsed`);"
            f"{state}===void 0&&({PHONE}?{toggle}(!0):{e}&&{toggle}({e}===`true`))")


def main() -> int:
    assets = sorted(p for p in WEB.glob("assets*/*.js") if p.is_file())
    if not assets:
        print(f"mobile-sidebar: no JavaScript under {WEB}/assets* — the layout is not what this expects")
        return 1
    hits, done = [], 0
    for p in assets:
        text = p.read_text(encoding="utf-8", errors="surrogateescape")
        done += len(DONE.findall(text))
        hits += [(p, m) for m in ANCHOR.finditer(text)]
    if done and not hits:
        print("mobile-sidebar: the side menu already starts closed on a phone — nothing to do")
        return 0
    if len(hits) != 1:
        print(f"mobile-sidebar: {len(hits)} matches of the side menu's starting read, not 1 — upstream moved it; refusing")
        return 1
    p, m = hits[0]
    text = p.read_text(encoding="utf-8", errors="surrogateescape")
    p.write_text(text[:m.start()] + patched(m) + text[m.end():], encoding="utf-8", errors="surrogateescape")
    print(f"mobile-sidebar: in {p.parent.name}/{p.name} the side menu starts closed on a phone (below 768px, a touch screen)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
