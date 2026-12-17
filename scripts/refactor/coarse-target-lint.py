#!/usr/bin/env python3
"""coarse-target-lint — gate G132: a control a thumb must hit is never smaller than 44 px where the pointer is coarse.

    python3 scripts/refactor/coarse-target-lint.py              # report, exit 0
    python3 scripts/refactor/coarse-target-lint.py --strict     # a control under 44 fails

THE BUG (the owner's msg 2253: «תסרוק לפדיחות כאלה וניווט מכוער או פריטים מיותרים בעין»). Every screen
carried its own button family, each with its own height — 28, 29, 30, 32, 34, 37, 39 — so a phone showed
controls a finger misses. Measured on the live office on 2026-12-12 with a phone profile: app-management
28×28, newsflow 37, esign 39, bs-group 30, git 29, telegram 32. They shipped because nothing looked: the
palette gate reads colours, the layout gates read widths, and no gate ever measured a HEIGHT against a
pointer.

WHAT IT READS. For every app's stylesheet and inline <style>, a control's selector whose declaration gives
it an explicit `height` or `min-height` under 44 px — and whether the same file lifts that same selector
inside a `@media (pointer:coarse)` block. A control with its own small height and no coarse rule beside it
is the finding. A file that never sets a height is not one: its height comes from padding.

A KNOWN OVER-REPORT, said here so nobody "fixes" the list blind. The lift is matched by the SAME selector
string. A file may lift a control by a more specific one — `apps/drive/static/files.css` sets
`.seg button{height:36px}` at line 118 and later `.fx:not([data-tiny]) .seg button{height:44px}` at 859,
which IS the lift, and this gate still reports line 118. So the list is candidates, not verdicts: read the
file before changing it, and prefer making the small rule the base and the coarse rule explicit, which both
satisfies this gate and reads better.

WHY THE PARSER IS NOT A REGEX. The first version of this gate walked braces with one regex over `{`,
`}` and a flat body. It reported 0 findings on a file that clearly set `height: 29px` — a green gate with
a red world, the exact failure it exists to catch. So the file is parsed properly: comments dropped,
`@media` blocks entered and left on BALANCED braces with their condition remembered, and each body
checked for the property. `--selftest` proves both directions on strings in this file: the pre-fix shape
must be found, the post-fix shape must not.
"""
from __future__ import annotations

import os
import re
import sys

# it prints Hebrew: UTF-8 io, or a Windows console's code page crashes the print (G10, portability-lint)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FLOOR = 44

CONTROL = re.compile(r"(?:^|[\s,>+~])(?:button|\.btn|\.tab|\.chip|\.mode|\.icon|\.bnv-act|\.bnv-burger"
                     r"|\.bnv-collapse|\.bnv-item|\.bnv-primary|\.link-btn|\[role=button\]|input\[type=submit\])"
                     r"(?![\w-])")
HEIGHT = re.compile(r"(?:^|[;{\s])(min-height|height)\s*:\s*(\d+(?:\.\d+)?)px", re.I)
SKIP = ("/vendor/", "/node_modules/", "/dist/", "/sim/", "legacy/", "/test", "_test")


def strip_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def walk(text: str):
    """Yield (selector, body, in_coarse, in_fine) for every style rule, by balanced braces.

    A rule inside a `pointer:fine` (or `hover:hover`) block describes the MOUSE, not the finger: it is yielded with
    in_fine so the caller can leave it alone. The flag rides on the same stack as the others, so a nested media block
    can never lose it — the first attempt at this skipped the block by returning early and desynchronised the braces.
    """
    text = strip_comments(text)
    stack, i, n = [], 0, len(text)
    buf_start = 0
    while i < n:
        c = text[i]
        if c == "{":
            head = text[buf_start:i].strip()
            up_coarse = stack[-1][1] if stack else False
            up_fine = stack[-1][3] if stack else False
            is_media = head.startswith("@media")
            coarse = bool(up_coarse or (is_media and re.search(r"pointer\s*:\s*coarse", head, re.I)))
            fine = bool(up_fine or (is_media and re.search(r"pointer\s*:\s*fine|hover\s*:\s*hover", head, re.I)))
            stack.append((head, coarse, is_media, fine))
            buf_start = i + 1
        elif c == "}":
            body = text[buf_start:i]
            if stack:
                head, coarse, is_media, fine = stack.pop()
                if not is_media and head:
                    yield head, body, coarse, fine
            buf_start = i + 1
        i += 1


#: a drawn thing inside a control is not a target: a spinner, a badge dot, an icon. The target is the button.
DECOR = re.compile(r"::?(?:before|after|first-line|marker)|\bsvg\b", re.I)


def findings_in(text: str) -> list[tuple[str, str, float]]:
    """[(selector, property, px)] for a control whose own height is under the floor and has no coarse lift."""
    small, lifted = [], set()
    for sel, body, in_coarse, in_fine in walk(text):
        if in_fine or not CONTROL.search(sel) or DECOR.search(sel):
            continue
        sel_key = ",".join(sorted(p.strip() for p in sel.split(",")))
        heights = [(p, float(v)) for p, v in HEIGHT.findall(body)]
        if not heights:
            continue
        if in_coarse:
            lifted.add(sel_key)
            continue
        if any(v < FLOOR for _p, v in heights):
            small.append((sel_key, heights[0][0], min(v for _p, v in heights)))
    # a control lifted by a MORE SPECIFIC selector is lifted too: `.fx:not([data-tiny]) .seg button` answers
    # `.seg button`. Only the coarse rules' own selectors are compared, never the small ones, so a file that says
    # the floor once, more specifically, is not reported for its base rule (apps/drive/static/files.css).
    def covered(sel_key: str) -> bool:
        if sel_key in lifted:
            return True
        parts = [p.strip() for p in sel_key.split(",") if p.strip()]
        for lift in lifted:
            for lp in (q.strip() for q in lift.split(",")):
                if not lp:
                    continue
                if all(lp.endswith(part) or part in lp for part in parts):
                    return True
        return False

    return [f for f in small if not covered(f[0])]


def files():
    for base in ("apps", "platform-base"):
        for dirpath, dirnames, names in os.walk(os.path.join(ROOT, base)):
            dirnames[:] = [d for d in dirnames if d not in ("node_modules", "vendor", "dist", "__pycache__")]
            for name in names:
                if not name.endswith((".css", ".html")):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, name), ROOT).replace(os.sep, "/")
                if any(s in rel for s in SKIP):
                    continue
                yield os.path.join(dirpath, name), rel


SELFTEST = [
    # the pre-fix shape (the bug): 29 px and nothing beside it → MUST be found
    (".btn{display:inline-flex;height:29px;padding:0 12px}", True),
    # the fix: the same selector lifted on a coarse pointer → MUST NOT be found
    (".btn{height:29px}@media (pointer:coarse){.btn{min-height:44px}}", False),
    # a MOUSE rule is not a finger rule: 32 px under pointer:fine is fine (the burger's own shape)
    (".bnv-burger{height:44px}@media (pointer:fine){.bnv-burger{width:32px;height:32px}}", False),
    # a media block with a nested rule and a comment, the shape that broke the first parser
    ("@media (max-width:600px){.tab{padding:4px}} .tab{height:32px}"
     "/* x */ @media (pointer:coarse){.tab{min-height:44px}}", False),
]


def selftest() -> int:
    bad = 0
    for text, must_find in SELFTEST:
        got = findings_in(text)
        ok = bool(got) == must_find
        print(("ok   " if ok else "FAIL ") + ("found" if got else "clean") + "  " + text[:70])
        bad += 0 if ok else 1
    print("selftest: %d/%d" % (len(SELFTEST) - bad, len(SELFTEST)))
    return 1 if bad else 0


def main(argv) -> int:
    if "--selftest" in argv or "--self-test" in argv:    # gates.sh calls the house spelling (DGO-3322)
        return selftest()
    strict = "--strict" in argv
    found = []
    for path, rel in files():
        text = open(path, encoding="utf-8", errors="replace").read()
        got = findings_in(text)
        if got:
            found.append((rel, got))
    for rel, got in found:
        print("SMALL %s" % rel)
        for sel, prop, px in got[:4]:
            print("      %s: %.0fpx  %s" % (prop, px, sel[:80]))
    print("coarse-target-lint: %d file(s) with a control under %dpx and no coarse rule beside it" % (
        len(found), FLOOR))
    return 1 if (strict and found) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
