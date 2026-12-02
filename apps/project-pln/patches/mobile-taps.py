#!/usr/bin/env python3
"""
mobile-taps.py — on a phone, a tap inside the side menu's «עוד» panel reaches what it was aimed at.  RUN at build time.

    RUN python3 /app/patches/mobile-taps.py        (Dockerfile, after hebrew-strings.py, before bundle-version.py)

WHY. Below 768px Plane closes its side menu on any press outside it (layout's `K(ref, …innerWidth<768…)`). The
panels «עוד» opens — the workspace's (views, analytics, archives) and the projects' (every project, to open or
reorder) — are drawn BESIDE the menu, not inside it, so every press in them counted as outside: the menu closed on
the press, the panel with it (it closes when the menu does), and the tap landed on the page underneath. On the
owner's phone (msgs 2258–2259, DGO-2689) nothing in either panel could be opened — measured 2026-11-29 at 412px:
a tap on «Examplex» in the projects panel closed everything and stayed on the home page.

WHAT IT DOES. Plane's own outside-press detectors skip anything inside `[data-prevent-outside-click]`. The panels'
one component gets that attribute, so a press in a panel is no longer «outside» the menu: «Examplex» unfolds there, and
its «פריטי עבודה» opens the project (Plane's own link closes the menu after it, as from the menu itself — measured with
the attribute set by hand on the live page). Its own outside-press still closes a panel, and on a computer — where
the menu never closes on an outside press — nothing changes.

WHAT IT REFUSES. The anchor is the component's JSX call, by its class string: exactly one in the bundle, or the build
fails — upstream moving it would leave the panels as unusable as before, silently. Re-running is a no-op.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
# `{id:o,ref:r,className:A(`shadow-sm absolute z-[21] flex h-full transform flex-col …` — the panels' root div
ANCHOR = re.compile(r"\{id:([\w$]+),ref:([\w$]+),className:([\w$]+)\(`shadow-sm absolute z-\[21\] flex h-full transform flex-col")
DONE = re.compile(r'"data-prevent-outside-click":"true",className:[\w$]+\(`shadow-sm absolute z-\[21\] flex h-full transform flex-col')


def main() -> int:
    assets = sorted(p for p in WEB.glob("assets*/*.js") if p.is_file())
    if not assets:
        print(f"mobile-taps: no JavaScript under {WEB}/assets* — the layout is not what this expects")
        return 1
    hits, done = [], 0
    for p in assets:
        text = p.read_text(encoding="utf-8", errors="surrogateescape")
        done += len(DONE.findall(text))
        hits += [(p, m) for m in ANCHOR.finditer(text)]
    if done and not hits:
        print("mobile-taps: the «עוד» panels already carry the attribute — nothing to do")
        return 0
    if len(hits) != 1:
        print(f"mobile-taps: {len(hits)} matches of the «עוד» panels' component, not 1 — upstream moved it; refusing")
        return 1
    p, m = hits[0]
    text = p.read_text(encoding="utf-8", errors="surrogateescape")
    new = text[:m.start()] + f'{{id:{m.group(1)},ref:{m.group(2)},"data-prevent-outside-click":"true",className:{m.group(3)}(`' \
        + text[m.end() - len("shadow-sm absolute z-[21] flex h-full transform flex-col"):]
    p.write_text(new, encoding="utf-8", errors="surrogateescape")
    print(f"mobile-taps: the «עוד» panels' component in {p.parent.name}/{p.name} no longer counts as outside the menu")
    return 0


if __name__ == "__main__":
    sys.exit(main())
