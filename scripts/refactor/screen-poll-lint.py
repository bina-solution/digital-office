#!/usr/bin/env python3
"""screen-poll-lint — gate G124: a screen asks its server again only while somebody can see it (DGO-2224, DGO-2229).

    python3 scripts/refactor/screen-poll-lint.py            # report; exit 0 (warn — the staged first release)
    python3 scripts/refactor/screen-poll-lint.py --strict   # a poll with no visibility gate fails
    python3 scripts/refactor/screen-poll-lint.py --self-test

THE BUG (measured 2026-11-24/25, DGO-2201): office screens kept polling while their tab was hidden or their console
window minimised — the machine screen every 5 s (each read kept its collector listing, inspecting and measuring every
container), app-management every 5 s, «כל מקביל» every 3.5 s, the terminal three times a second, the dashboard,
ci-runner, bs-group, the emulator. Nothing in the gates read a screen's timers.

WHAT IT FINDS. In the browser files of every app and platform service (static/, web/, front/, screen/, viewer/, every
*.html and *.ejs, the INDOX webapp's sources): every `setInterval(`, every self-rescheduling `setTimeout(` (by name,
or an arrow calling the function it sits in), and every endless `for (;;)`/`while (true)` loop that sleeps on a
timer, whose callback or body — inline, or a function of that name in the same file, one level of calls deep — asks
the network (`fetch(`, `api(`, `jf(`, `EventSource`, `XMLHttpRequest`, `load(`/`refresh(`/`poll(` calling one of
those). A run that read fewer than MIN_FILES files says so and fails under --strict (rule 8). It passes when the callback, its
line or the function it calls reads `document.hidden`, `visibilityState`, `shownNow(` or `binaPoll(`, or when the
line (or a comment-only line right above it) carries a waiver with its reason: `poll: transient` (a watcher bounded by a job, a login, a
payment, an outage) or `poll: needed` (a clock that must run in a hidden tab and asks only on a person's own act).

Stage (AGENTS.md rule 8): warn first — the report names every hit; `--strict` is the flip once each owner lane has
gated its screens.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
BROWSER_DIRS = ("/static/", "/web/", "/front/", "/screen/", "/webapp/src/", "/viewer/", "/flow/")
SKIP = ("/vendor/", "node_modules", ".min.", "/test", "/tests/", "/qa/", "digital-office/", "/dist/", "/legacy/")
NET = re.compile(r"\bfetch\s*\(|\bapi\s*\(|\bjf\s*\(|EventSource|XMLHttpRequest")
GATED = re.compile(r"document\.hidden|visibilityState|shownNow\s*\(|binaPoll\s*\(|checkVisibility")
WAIVER = re.compile(r"poll: (?:transient|needed)\b")
COMMENT_LINE = re.compile(r"^\s*(?://|/\*|\*|<!--)")
# setInterval(cb, …); setTimeout(name, …) or setTimeout(() => name(…), …) — the last two count only INSIDE `name` (a loop)
TIMER = re.compile(r"\bsetInterval\s*\(\s*(?P<cb>[^,]+?)\s*,|\bsetTimeout\s*\(\s*(?P<cb2>[A-Za-z_$][\w$]*)\s*,"
                   r"|\bsetTimeout\s*\(\s*(?:async\s*)?\(\s*\)\s*=>\s*(?P<cb3>[A-Za-z_$][\w$]*)\s*\(")
# an endless loop that sleeps between its asks: for (;;) { await load(); await new Promise(r => setTimeout(r, n)); }
LOOP = re.compile(r"\b(?:while\s*\(\s*(?:true|1)\s*\)|for\s*\(\s*;\s*;\s*\))\s*\{")
MIN_FILES = 50          # rule 8: a gate that read (almost) nothing proves nothing — 206 browser files on 2026-11-25


def tracked() -> list[str]:
    try:
        out = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return []
    files = []
    for p in out.splitlines():
        q = "/" + p
        if not p.startswith(("apps/", "platform-base/")) or any(s in q for s in SKIP):
            continue
        if p.endswith((".js", ".mjs", ".html", ".ejs", ".tsx", ".ts")) and (
                any(d in q for d in BROWSER_DIRS) or p.endswith((".ejs", ".html"))):
            files.append(p)
    return files


def function_span(src: str, name: str):
    """(start, end) of `function name(...) {…}` or `name = (...) => {…}` / `const name = async () => {…}`; None."""
    m = re.search(r"(?:function\s+%s\s*\(|\b(?:const|let|var)\s+%s\s*=|\b%s\s*=\s*(?:async\s*)?(?:function|\())"
                  % ((re.escape(name),) * 3), src)
    if not m:
        return None
    i = src.find("{", m.end())
    if i < 0:
        return None
    depth = 0
    for j in range(i, min(len(src), i + 20000)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return (i, j + 1)
    return (i, min(len(src), i + 20000))


def body_of(src: str, name: str) -> str:
    span = function_span(src, name)
    return src[span[0]:span[1]] if span else ""


def asks(src: str, text: str, depth: int = 0) -> bool:
    if NET.search(text):
        return True
    if depth >= 1:
        return False
    for called in set(re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", text)):
        if called in ("if", "for", "while", "catch", "function", "setTimeout", "setInterval", "Promise"):
            continue
        b = body_of(src, called)
        if b and asks(src, b, depth + 1):
            return True
    return False


def gated(src: str, text: str) -> bool:
    if GATED.search(text):
        return True
    for called in set(re.findall(r"\b([A-Za-z_$][\w$]*)\s*\(", text)):
        b = body_of(src, called)
        if b and GATED.search(b):
            return True
    return False


def waived(lines: list[str], ln: int) -> bool:
    """A waiver on the timer's own line, or on a comment-only line right above it — never a trailing comment of the
    code line above (that one waives ITS timer, not the next)."""
    line = lines[ln - 1] if ln - 1 < len(lines) else ""
    prev = lines[ln - 2] if ln >= 2 else ""
    return bool(WAIVER.search(line) or (COMMENT_LINE.match(prev) and WAIVER.search(prev)))


def brace_span(src: str, i: int):
    """(i, end) of the block whose `{` is at i."""
    depth = 0
    for j in range(i, min(len(src), i + 20000)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return (i, j + 1)
    return (i, min(len(src), i + 20000))


def scan(path: str, src: str) -> list[tuple[int, str]]:
    hits = []
    lines = src.split("\n")                                     # the same line breaks src.count("\n") counts
    for m in TIMER.finditer(src):
        ln = src.count("\n", 0, m.start()) + 1
        line = lines[ln - 1] if ln - 1 < len(lines) else ""
        if waived(lines, ln):
            continue
        inner = m.group("cb2") or m.group("cb3")
        cb = (m.group("cb") or inner or "").strip()
        if inner:                                               # a setTimeout: only one INSIDE the function it
            span = function_span(src, cb)                       # schedules (a loop), never a debounce or a one-shot
            if not span or not span[0] <= m.start() <= span[1]:
                continue
        name = re.fullmatch(r"(?:async\s*)?([A-Za-z_$][\w$]*)", cb)
        text = body_of(src, name.group(1)) if name else src[m.start():m.start() + 600]
        if not text:
            continue
        if asks(src, text) and not gated(src, text) and not GATED.search(line):
            hits.append((ln, line.strip()[:110]))
    for m in LOOP.finditer(src):                                # an endless loop that sleeps on a timer and asks
        body = src[slice(*brace_span(src, m.end() - 1))]
        ln = src.count("\n", 0, m.start()) + 1
        if "setTimeout" not in body or waived(lines, ln):
            continue
        if asks(src, body) and not gated(src, body):
            hits.append((ln, (lines[ln - 1] if ln - 1 < len(lines) else "").strip()[:110]))
    return hits


def self_test() -> int:
    bad = "function load(){ return fetch('api/x'); }\nsetInterval(load, 5000);\n"
    good = "function load(){ return fetch('api/x'); }\nsetInterval(() => { if (!document.hidden) load(); }, 5000);\n"
    waived = "function w(){ return fetch('api/job'); }\n// poll: transient — a job's own watcher\nsetInterval(w, 1000);\n"
    clock = "function draw(){ el.textContent = Date.now(); }\nsetInterval(draw, 1000);\n"
    resched = "async function poll(){ await fetch('x'); setTimeout(poll, 320); }\npoll();\n"
    needed = "function t(){ if (touched) fetch('me'); }\nsetInterval(t, 10000);   // poll: needed — a sign-out clock\n"
    word = "function w(){ return fetch('api/job'); }\n// poll: transients are fine\nsetInterval(w, 1000);\n"
    arrow = "async function poll(x){ await fetch('x'); setTimeout(() => poll(false), 1200); }\npoll(true);\n"
    sleeper = "async function go(){ for (;;) { await fetch('x'); await new Promise(r => setTimeout(r, 5000)); } }\n"
    sleeper_ok = ("async function go(){ while (true) { if (!document.hidden) await fetch('x');"
                  " await new Promise(r => setTimeout(r, 5000)); } }\n")
    trailing = ("function w(){ return fetch('api/job'); }\nsetInterval(w, 1000);   // poll: transient — a job\n"
                "setInterval(w, 5000);\n")
    cases = [("an ungated poll is found", bool(scan("a", bad))), ("a gated one is not", not scan("a", good)),
             ("a waived one is not", not scan("a", waived)), ("a local clock is not", not scan("a", clock)),
             ("a self-rescheduling setTimeout poll is found", bool(scan("a", resched))),
             ("a `poll: needed` one is not", not scan("a", needed)),
             ("a waiver word must be whole", bool(scan("a", word))),
             ("an arrow rescheduling its own function is found", bool(scan("a", arrow))),
             ("an endless loop sleeping between asks is found", bool(scan("a", sleeper))),
             ("a gated endless loop is not", not scan("a", sleeper_ok)),
             ("a trailing waiver does not waive the next line's timer", len(scan("a", trailing)) == 1),
             ("a run that read too few files fails under --strict", main(["--strict"], files=[]) == 1),
             ("… and still exits 0 in warn mode, saying so", main([], files=[]) == 0)]
    for what, ok in cases:
        print(("  ok  " if ok else "  FAIL ") + what)
    return 0 if all(ok for _, ok in cases) else 1


def main(argv: list[str], files=None) -> int:
    if "--self-test" in argv:
        return self_test()
    files = tracked() if files is None else files
    if len(files) < MIN_FILES:
        print(f"screen-poll-lint: read only {len(files)} browser file(s), fewer than {MIN_FILES} — `git ls-files` "
              f"failed or the tree moved; this run proves nothing")
        return 1 if "--strict" in argv else 0
    total = []
    for p in files:
        try:
            with open(os.path.join(ROOT, p), encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        for ln, line in scan(p, src):
            total.append((p, ln, line))
    print(f"screen-poll-lint: {len(files)} browser files read; {len(total)} poll(s) with no visibility gate")
    for p, ln, line in total:
        print(f"  {'FAIL' if '--strict' in argv else 'WARN'}  {p}:{ln}  {line}")
    if total and "--strict" in argv:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
