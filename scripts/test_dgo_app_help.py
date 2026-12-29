#!/usr/bin/env python3
"""test_dgo_app_help.py — `dgo <app> help|-h|--help` prints that app's verbs, not «error: unknown» (5.8, 2026-12-16).

    python3 scripts/test_dgo_app_help.py        (bash and python3 only; no docker)

Every app but agent answered `--help` with «[dgo] error: unknown: dgo computers --help (…)» and exit 1. The
dispatcher now hands help, -h and --help (when the app has no hooks/help and no cli.fallback) to app_help_block
for that one app. This holds: exit 0; the app's own rows; the section is the same text `dgo help` prints for it
(one source); an app WITH a fallback keeps its own, richer help (entities, link — the first version of this fix
took it away, 5.8 02:10); `dgo apps --help` prints its rows of `dgo help`; an unknown verb still fails.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, NO_COLOR="1", TERM="dumb")


def dgo(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(REPO / "dgo"), *args], cwd=REPO, env=ENV,
                          capture_output=True, text=True, timeout=120)


def plain(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def main() -> int:
    bad: list[str] = []
    full = plain(dgo("help").stdout)
    for app, verb in (("computers", "exec"), ("project-pln", "backup")):
        for flag in ("help", "-h", "--help"):
            r = dgo(app, flag)
            out = plain(r.stdout)
            if r.returncode != 0 or "error: unknown" in r.stderr:
                bad.append(f"dgo {app} {flag}: exit {r.returncode} {r.stderr.strip()[:120]}")
                continue
            if not re.search(r"^  \S+ %s %s\b" % (re.escape(app), verb), out, re.M):
                bad.append(f"dgo {app} {flag}: no row for «{verb}»")
            if out.strip() and out.strip() not in full:
                bad.append(f"dgo {app} {flag}: its section is not the text `dgo help` prints")
    for app, own in (("entities", "./dgo entities list"), ("link", "usage: dgo link")):
        r = dgo(app, "help")
        if own not in plain(r.stdout + r.stderr):
            bad.append(f"dgo {app} help: not the app's own help (its fallback's «{own}…»)")
    # a .mjs hook says what it does with //: (# is not JavaScript) — dgo's described() and scripts/context.py alike
    if not re.search(r"^  \S+ indox dup-guard-test +no-regression proof", full, re.M):
        bad.append("dgo help: indox dup-guard-test's //: line is not read")
    ctx = subprocess.run([sys.executable, str(REPO / "scripts/context.py"), "indox"], cwd=REPO, env=ENV,
                         capture_output=True, text=True, timeout=120).stdout
    if "dup-guard-test" in ctx and "no-regression proof" not in ctx:
        bad.append("scripts/context.py: indox dup-guard-test's //: line is not read")
    r = dgo("apps", "--help")
    if r.returncode != 0 or not re.search(r"^  \S+ apps enable", plain(r.stdout), re.M):
        bad.append(f"dgo apps --help: exit {r.returncode}, {r.stdout[:80]!r}")
    # `dgo --version`, every CLI's first question, answers as `dgo version` (6.1: it was «unknown command»)
    r = dgo("--version")
    if r.returncode != 0 or "public release" not in plain(r.stdout):
        bad.append(f"dgo --version: exit {r.returncode}, {(r.stdout + r.stderr).strip()[:100]!r}")
    # an app with no hooks has no section in `dgo help`: `help` and the bare name each say what answers for it, never
    # nothing (DGO-4469: 18 apps printed 0 bytes with exit 0, and the bare name ended at `set -e` without a word)
    r = dgo("calculator", "help")
    if r.returncode != 0 or "no verbs of its own" not in plain(r.stdout):
        bad.append(f"dgo calculator help: exit {r.returncode}, {r.stdout[:80]!r} — an app without hooks must say what answers")
    r = dgo("calculator")
    if r.returncode == 0 or "no verbs of its own" not in plain(r.stderr):
        bad.append(f"dgo calculator: exit {r.returncode}, {r.stderr[:100]!r} — the usage line must name what answers")
    r = dgo("computers", "no-such-verb")
    if r.returncode == 0 or "unknown" not in r.stderr:
        bad.append(f"dgo computers no-such-verb: exit {r.returncode} — an unknown verb must still fail")
    for b in bad:
        print("FAIL ", b)
    if bad:
        return 1
    print("test_dgo_app_help: help, -h and --help give the app's rows of `dgo help`; a fallback app keeps its own help; "
          "an unknown verb still fails")
    return 0


if __name__ == "__main__":
    sys.exit(main())
