#!/usr/bin/env python3
"""owner-words-lint — gate G130: a screen says the owner's word, not the one he overruled.

    python3 scripts/refactor/owner-words-lint.py              # exit 1 on a finding (strict: it started at 0)
    python3 scripts/refactor/owner-words-lint.py --list       # every line
    python3 scripts/refactor/owner-words-lint.py --self-test

His rulings on words, each said as a ruling, never as taste:
  «יישום», not «אפליקציה» — the owner, msg 2827: «תשנה כל מקום שכתוב אפלקצייה ליישום». 5b2063ab1 changed it across
  the product (12-03); on 2026-12-10 (DGO-3095 cell 8.6) two screens still said it (meet's «לא נמצאה אפליקציה במכשיר
  הזה», my-docs' «…או לכל אפליקציה»), and no gate had ever looked.

It reads every tracked screen file of the office: apps/*/static, apps/*/web (under core/ too, DGO-4049) and platform-base/*/static (html, js, mjs,
css, json), with comments and tests left out (a comment that QUOTES his words is not the screen speaking), and says how
many files it read; reading none fails. A new ruling is one more line in RULINGS.

NOT the public website (digital-office/website): it said the word in 22 lines on 2026-12-10 (the pixel demo 11, seven
articles, where it mostly names OTHER companies' products), and its text is published, his to decide (DGO-3199).
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# it prints the screens' Hebrew lines: UTF-8 out on every OS (G10 — a Windows console is not)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
#: (the overruled word as a pattern, the word he chose, where he said it)
RULINGS = [(re.compile(r"אפליקצי(?:ה|ות|ית|יות)"), "יישום / יישומים", "msg 2827 (5b2063ab1)")]
EXTS = (".html", ".js", ".mjs", ".css", ".json")
COMMENT = re.compile(r"^\s*(//|/?\*|<!--|#)")
SCREENS = re.compile(r"^(apps/[^/]+/(core/)?(static|web)/|platform-base/[^/]+/static/)")


def is_test(rel: str) -> bool:
    name = Path(rel).name
    return (name.startswith("test_") or ".test." in name or ".spec." in name
            or "/test/" in f"/{rel}" or "/tests/" in f"/{rel}")


def tracked(root: Path) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "apps", "platform-base"],
                             capture_output=True, text=True, timeout=60).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        out = []
    if not any(out):   # not a git tree (the self-test's): every file under the folders
        out = [str(p.relative_to(root)) for base in ("apps", "platform-base")
               for p in (root / base).rglob("*") if p.is_file()]
    return [f for f in out if f]


def scan(root: Path, listed: list[str]):
    """→ (files read, findings [(path, line no, the word, his word, where, text)])."""
    read, findings = 0, []
    for rel in listed:
        if not SCREENS.match(rel) or not rel.endswith(EXTS) or is_test(rel):
            continue
        try:
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        read += 1
        for i, line in enumerate(text.split("\n"), 1):
            if COMMENT.match(line):
                continue
            for pat, his, where in RULINGS:
                m = pat.search(line)
                if m:
                    findings.append((rel, i, m.group(0), his, where, line.strip()[:110]))
    return read, findings


def report(root: Path, listing: bool) -> int:
    out = tracked(root)
    # the listed files themselves are tested for emptiness, under the name the glob in tracked() is bound to:
    # unread-error-lint's rule C follows a glob only to that name (G66; `listed` here failed it, DGO-3095 cell 9.3)
    if not out:
        print("owner-words-lint: no file listed — a gate that reads nothing proves nothing")
        return 1
    n, findings = scan(root, out)
    for f, i, word, his, where, t in findings:
        print(f"FAIL G130 {f}:{i}  «{word}» → «{his}» ({where})" + (f"   {t}" if listing else ""))
    print(f"owner-words-lint — G130: {n} screen files read; {len(findings)} line(s) say a word he overruled")
    if n == 0:
        print("owner-words-lint: no screen file read — a gate that reads nothing proves nothing")
        return 1
    return 1 if findings else 0


def self_test() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)

        def put(rel, body):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(body, encoding="utf-8")
        put("apps/meet/web/plugin.head.html", "<p>לא נמצאה אפליקציה במכשיר</p>\n<!-- a comment: אפליקציה -->\n")
        put("apps/docs/static/app.js", "const t = 'לכל יישום';\n// the owner said «כל האפליקציות»\n")
        put("platform-base/console/static/app.js", "x = 'רשימת האפליקציות';\n")
        put("apps/docs/static/test_app.js", "assert('אפליקציה')\n")
        put("apps/docs/server.py", "MSG = 'אפליקציה'\n")          # not a screen folder: not this gate's
        n, findings = scan(root, tracked(root))
        got = sorted(f"{f}:{i}" for f, i, *_ in findings)
        if got != ["apps/meet/web/plugin.head.html:1", "platform-base/console/static/app.js:1"]:
            bad.append(f"findings {got} (want meet's text and the console's; not a comment, a test, a non-screen file)")
        if report(root, False) != 1:
            bad.append("a finding must fail (strict)")
    with tempfile.TemporaryDirectory() as d:
        if report(Path(d), False) != 1:
            bad.append("a tree with no screen file must fail: reading nothing proves nothing")
    for b in bad:
        print("SELF-TEST FAIL:", b)
    print("owner-words-lint self-test:", "FAILED" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--self-test" in a:
        sys.exit(self_test())
    sys.exit(report(ROOT, listing="--list" in a))
