#!/usr/bin/env python3
"""G145 — packaging/ compiles the product; it holds none of its code (DGO-4043).

    python3 scripts/refactor/product-in-packaging-lint.py
    python3 scripts/refactor/product-in-packaging-lint.py --self-test

The owner, 2026-12-23: «כל דבר בתוך היישום שלו וקוד אחד שעובד גם באנדרואיד וגם בכל מקום אחר … Packaging אחראי רק על קימפול
לכל סוג מערכת הפעלה ואסור לזה לכלול קוד של המוצר עצמו». The Go half of the console, of «הרחבת לשכה» and of others was
written under packaging/dgo/internal beside the app's own Python, with tests that the two answer alike and nothing that
said there must not be two. They drifted: app.py kept an app's redirect inside its mount and the Go copy did not, so
«הרחבת לשכה» opened the console on the owner's phone (DGO-4042).

Each app's Go lives in the app's own folder, a module packaging/dgo's go.mod replaces by its relative path
(platform-base/console/core, apps/dgo-extend/core, platform-base/forward-auth …). DEBT is what is still under packaging/dgo/internal,
with the folder it goes to. The list only shrinks: a package that is not on it fails, and so does a line whose package
has left.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WHERE = "packaging/dgo/internal/"

#: a package still in packaging/dgo/internal → where it goes, or why its place is not decided yet
DEBT = {
    "native": "platform/ (the process that joins the core's servers, once main.go's own place is decided)",
    "store": "to decide: read with the move of its Python original",
    "versions": "to decide: read with the move of its Python original",
    "engine": "to decide: bringing an engine up may be packaging's own",
    "machine": "to decide: bringing a machine up may be packaging's own",
    "adb": "to decide: the phone's pairing by cable or Wi-Fi",
    "ci": "to decide: a tool of the build, not of the product",
}


def packages(tracked: list[str]) -> dict[str, int]:
    """package folder under WHERE → its Go files, tests aside."""
    out: dict[str, int] = {}
    for p in tracked:
        if p.startswith(WHERE) and p.endswith(".go") and "/" in p[len(WHERE):]:
            name = p[len(WHERE):].split("/", 1)[0]
            out[name] = out.get(name, 0) + (not p.endswith("_test.go"))
    return out


def judge(found: dict[str, int], debt: dict[str, str]) -> list[str]:
    bad = [f"{WHERE}{n}: product code under packaging/ — it belongs in its app's own folder, a module packaging/dgo's "
           "go.mod replaces by path (see apps/dgo-extend/core)" for n in sorted(found) if n not in debt]
    bad += [f"{WHERE}{n}: gone, and still on DEBT — take its line out, so it cannot come back" for n in sorted(debt)
            if n not in found]
    return bad


def check(repo: pathlib.Path) -> int:
    tracked = subprocess.run(["git", "ls-files", "-z", "--", WHERE], cwd=repo, capture_output=True, text=True,
                             check=True).stdout.split("\0")
    found = packages([p for p in tracked if p and (repo / p).exists()])
    if not found:
        print(f"product-in-packaging-lint — G145 FAIL: no Go file read under {WHERE} — the scan is blind, not green")
        return 1
    bad = judge(found, DEBT)
    print(f"product-in-packaging-lint — G145: {sum(found.values())} Go file(s) in {len(found)} package(s) under {WHERE} · "
          f"{len(DEBT)} still to move · {len(bad)} finding(s)")
    for b in bad:
        print(f"  {b}")
    return 1 if bad else 0


def self_test() -> int:
    debt = {"console": "platform-base/console"}
    cases = {
        "what is on the list passes": ([f"{WHERE}console/a.go"], 0),
        "a new package fails": ([f"{WHERE}console/a.go", f"{WHERE}notices/n.go"], 1),
        "a new package of tests alone fails": ([f"{WHERE}console/a.go", f"{WHERE}x/x_test.go"], 1),
        "a package that left fails until its line goes": ([f"{WHERE}other.txt"], 1),
        "an app's own folder is not packaging": ([f"{WHERE}console/a.go", "apps/dgo-extend/core/join/join.go"], 0),
    }
    wrong = 0
    for name, (tracked, want) in cases.items():
        got = len(judge(packages(tracked), debt))
        wrong += got != want
        print(f"  {'PASS' if got == want else 'FAIL'}  {name}: {got} finding(s), expected {want}")
    print("product-in-packaging-lint self-test: " + ("ALL PASS" if not wrong else f"{wrong} FAILED"))
    return 1 if wrong else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):          # it prints Hebrew: UTF-8 io on Windows too (G10)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else check(ROOT))
