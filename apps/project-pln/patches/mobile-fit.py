#!/usr/bin/env python3
"""
mobile-fit.py — Plane on a phone: the office's own layout fixes, added to the bundle's stylesheet.  RUN at build time.

    RUN python3 /app/patches/mobile-fit.py        (Dockerfile, after hebrew-strings.py, before bundle-version.py)

WHY. The owner opens Plane on his phone through the console, and upstream's layout is not ready for it: the
command search in the top bar is a fixed 364px inside a box that may not shrink, so on a 375px screen it
runs past the edge (his photo, msg 2179, DGO-2689). Like hebrew-strings.py, the right home is `plane-he`'s
sources (a push to that repository); this is the same edit on the BUILT bundle, so his phone has it today.

WHAT IT DOES. Appends `mobile.css` (beside this file) to the stylesheet index.html links as `globals-*.css`
— Tailwind v4's output, where every utility lives in `@layer utilities`. The appended rules are UNLAYERED,
and unlayered CSS beats every layer whatever the specificity, so no `!important` is needed; every rule but
the first three is inside `@media (width < 48rem)`, Tailwind's `md` boundary, so a computer is untouched — those
are wrong at every width: Hebrew's (`[dir="rtl"]`: an empty state upstream wrote `text-left`, the activity's line
at `left`), and the blank lines of a comment that is read. Nothing is added to
the HTML: the SPA hydrates its <head> and an extra tag there is React's to remove; a stylesheet's bytes are
not. Runs BEFORE bundle-version.py, so the changed file is part of the hash and a phone that holds the old
stylesheet is sent the new address.

WHAT IT REFUSES. Every utility class the rules lean on must exist in that stylesheet: upstream renaming one
would leave a rule that matches nothing, a fix that quietly stops applying. So a missing one fails the build.

Re-running is a no-op: the marker at the top of mobile.css is looked for first.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web")
CSS = pathlib.Path(__file__).with_name("mobile.css")
MARK = "/* office: mobile-fit"
# the compiled selectors (as Tailwind writes them) that mobile.css's rules depend on
ANCHORS = [r".z-\[27\]{", r".min-h-10{", r".shrink-0{", r".w-\[364px\]{", r".w-\[554px\]{", r".w-\[574px\]{",
           r".justify-end{", r".max-w-\[25rem\]{", r".text-left{", r".my-auto{", r".text-11{", r".text-placeholder{",
           r".vertical-scrollbar{", r".z-\[21\]{", r".p-\[8px\]{", r".pb-2{", r".box-border{",
           r":where(.group\/sticky)", r".left-\[13px\]{", r"p.editor-paragraph-block", r".px-9{", r".py-5{",
           r".sticky{", r".bottom-0{", r".z-\[4\]{"]


def main() -> int:
    index = WEB / "index.html"
    if not index.is_file():
        print(f"mobile-fit: no index.html under {WEB}")
        return 1
    # before bundle-version.py the stylesheet is still under /assets/
    m = re.search(r'href="/(assets[^"/]*)/(globals-[A-Za-z0-9_-]+\.css)"', index.read_text(encoding="utf-8"))
    if not m:
        print("mobile-fit: index.html links no globals-*.css — the layout is not what this expects")
        return 1
    sheet = WEB / m.group(1) / m.group(2)
    text = sheet.read_text(encoding="utf-8")
    add = CSS.read_text(encoding="utf-8")
    if not add.startswith(MARK):
        print(f"mobile-fit: {CSS.name} must start with its marker {MARK!r}")
        return 1
    if MARK in text:
        print(f"mobile-fit: {sheet.name} already carries it — nothing to do")
        return 0
    missing = [a for a in ANCHORS if a not in text]
    if missing:
        print(f"mobile-fit: {sheet.name} no longer defines {', '.join(missing)} — a rule would match nothing; refusing")
        return 1
    sheet.write_text(text.rstrip("\n") + "\n" + add, encoding="utf-8")
    print(f"mobile-fit: {len(add)} bytes appended to {m.group(1)}/{sheet.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
