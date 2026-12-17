#!/usr/bin/env python3
"""
english-bundle.py — the frontend an ENGLISH office serves: the same `plane-he` bundle, its language default English.  RUN at build time.

    RUN cp -a /app/web /app/web-en && PLANE_WEB_DIR=/app/web-en python3 /app/patches/english-bundle.py

WHY (DGO-3535, from DGO-3313 — the owner, msg 4658: an American client may not see Hebrew anywhere, an Israeli one
may not see English). One image serves every office, and until now it served ONE frontend: `plane-he`'s build with
the office's Hebrew patched into its chunks (hebrew-strings.py, hebrew-screen.py). An English office (EXW) opened
Plane in Hebrew and right-to-left, because that build decides its language before any profile is read — from
`localStorage.userLanguage`, and when that is empty, from a Hebrew default compiled into it.

So the image now carries TWO copies of the bundle, taken apart before any Hebrew patch runs: `/app/web` (Hebrew,
patched exactly as before — byte for byte the bundle a Hebrew office served yesterday) and `/app/web-en` (this
script's). entrypoint.sh points Caddy at the one the office's locale.json names. Upstream's own English literals
stay in `/app/web-en` untouched, and its i18n catalogue already holds English (`plane-he` added Hebrew beside it).

WHAT IT CHANGES — the four places the build defaults to Hebrew, each anchored on code, never on a variable name the
minifier chose:
  · `localStorage.getItem(`userLanguage`)||`he``           → `||`en`` (the i18n's first language, the root's)
  · `typeof window>`u`?`he`:`                               → `?`en`:` (the same, server-side render)
  · `localStorage.getItem(`userLanguage`)===`en`?void 0:`   → empty reads as English (date-fns' locale)
  · index.html `<html lang="he" dir="rtl">`                 → `lang="en" dir="ltr"` (the page before the app runs)
It REFUSES (exit 1) when an anchor is gone, or when a Hebrew default is still there after the rewrite: a newer
`plane-he` build moved the code, and an English office that quietly opens in Hebrew is the bug this file exists for.
"""

from __future__ import annotations

import os
import pathlib
import re
import sys

WEB = pathlib.Path(os.environ.get("PLANE_WEB_DIR") or "/app/web-en")
ASSETS = WEB / "assets"

# (what the build says, what an English office says) — each must be found at least once in the chunks.
REWRITES: list[tuple[str, str]] = [
    ("localStorage.getItem(`userLanguage`)||`he`", "localStorage.getItem(`userLanguage`)||`en`"),
    ("typeof window>`u`?`he`:", "typeof window>`u`?`en`:"),
    ("window.localStorage.getItem(`userLanguage`)===`en`?void 0:",
     "(window.localStorage.getItem(`userLanguage`)||`en`)===`en`?void 0:"),
]
# What must be gone once the rewrite is done: any Hebrew default for the language the app starts in.
LEFT = re.compile(r"getItem\(`userLanguage`\)\|\|`he`|typeof window>`u`\?`he`")
HTML_HE = '<html lang="he" dir="rtl">'
HTML_EN = '<html lang="en" dir="ltr">'


def main() -> int:
    if not ASSETS.is_dir():
        print(f"english-bundle: {ASSETS} is missing — run before bundle-version.py renames it")
        return 1
    chunks = sorted(ASSETS.glob("*.js"))
    found = {before: 0 for before, _ in REWRITES}
    for path in chunks:
        text = original = path.read_text(encoding="utf-8")
        for before, after in REWRITES:
            found[before] += text.count(before)
            text = text.replace(before, after)
        if text != original:
            path.write_text(text, encoding="utf-8")
    index = WEB / "index.html"
    html = index.read_text(encoding="utf-8") if index.exists() else ""
    if not any(found.values()) and HTML_HE not in html:
        # Upstream's own English build (PLANE_HE_WEB_URL empty): already English, nothing to change.
        print("english-bundle: this bundle has no Hebrew default — upstream's English build, or already applied")
        return 0
    missing = [before for before, n in found.items() if n == 0]
    if missing:
        print("english-bundle: a Hebrew default's anchor is gone — the bundle moved; refusing:")
        for before in missing:
            print(f"    · {before}")
        return 1
    left = [p.name for p in chunks if LEFT.search(p.read_text(encoding="utf-8"))]
    if left:
        print(f"english-bundle: a Hebrew default is still in {', '.join(left)} — refusing")
        return 1
    if HTML_HE not in html:
        print(f"english-bundle: index.html does not open with {HTML_HE} — the page moved; refusing")
        return 1
    index.write_text(html.replace(HTML_HE, HTML_EN, 1), encoding="utf-8")
    print("english-bundle: the language defaults are English — "
          + ", ".join(f"{n}× {before[:40]}" for before, n in found.items()) + "; index.html lang=en dir=ltr")
    return 0


if __name__ == "__main__":
    sys.exit(main())
