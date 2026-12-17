#!/usr/bin/env python3
"""error-tracking-lint — gate G128: an app that declares its error tracking starts it.

    python3 scripts/refactor/error-tracking-lint.py              # the tree; WARN lines, exit 0 (staged: warn first)
    python3 scripts/refactor/error-tracking-lint.py --strict     # exit 1 on any finding (when the WARN lines are gone)
    python3 scripts/refactor/error-tracking-lint.py --self-test

DGO-3155 (found by the Windows phase worker in cell 5.9, 2026-12-10): a manifest's `sentry_platform` gives the app a
GlitchTip DSN in its environment (the connections' error_tracking contract), but the DSN does nothing until the app's
own code calls the SDK's init. 21 of 35 apps that declare it never call one, so their errors reach nobody, while the
manifest says they are watched. This gate reads every manifest (apps/*/app.json, platform-base/*/app.json), and for each
one that declares `sentry_platform` it looks for the init its runtime needs in the app's own source, tests left out:

    python  sentry_sdk.init(        node  Sentry.init(        go  sentry.Init(

It says how many manifests and source files it read, and reading none is a failure. Staged as the office stages a
tightened contract (AGENTS.md, non-negotiable 8): it warns until the list is empty, then runs with --strict. The shared
init per runtime (DGO-3155's second half) is what empties it.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INIT = {   # platform → (the call, as found; as said; the files it may be in)
    "python": (re.compile(r"\bsentry_sdk\.init\("), "sentry_sdk.init(", (".py",)),
    "node": (re.compile(r"\bSentry\.init\("), "Sentry.init(", (".js", ".mjs", ".cjs", ".ts")),
    "go": (re.compile(r"\bsentry\.Init\("), "sentry.Init(", (".go",)),
}
SKIP_DIRS = {"node_modules", "vendor", ".git", "__pycache__", "dist", "build", "tests", "test", "testdata"}


def platform_of(doc) -> str:
    """The first `sentry_platform` anywhere in a manifest (observability or error_tracking), or ""."""
    if isinstance(doc, dict):
        v = doc.get("sentry_platform")
        if isinstance(v, str) and v:
            return v
        for x in doc.values():
            got = platform_of(x)
            if got:
                return got
    elif isinstance(doc, list):
        for x in doc:
            got = platform_of(x)
            if got:
                return got
    return ""


def is_test(name: str) -> bool:
    return name.startswith("test_") or name.endswith(("_test.py", "_test.go")) or ".test." in name or ".spec." in name


def sources(app_dir: Path, exts) -> list[Path]:
    out = []
    for base, dirs, files in os.walk(app_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        out += [Path(base) / f for f in files if f.endswith(exts) and not is_test(f)]
    return out


def scan(root: Path):
    """→ (manifests read, declaring, files read, findings [(app, platform, n_files, why)])."""
    manifests = sorted(list(root.glob("apps/*/app.json")) + list(root.glob("platform-base/*/app.json")))
    declaring, files_read, findings = 0, 0, []
    for mf in manifests:
        try:
            doc = json.loads(mf.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            findings.append((mf.parent.name, "?", 0, f"its manifest cannot be read: {e}"))
            continue
        plat = platform_of(doc)
        if not plat:
            continue
        declaring += 1
        rule = INIT.get(plat)
        if not rule:
            findings.append((mf.parent.name, plat, 0, f"no init rule for platform {plat!r} (this gate knows {sorted(INIT)})"))
            continue
        pattern, said, exts = rule
        files = sources(mf.parent, exts)
        files_read += len(files)
        if not files:      # an upstream image (traefik): nothing here can call an init — the declaration is the fault
            findings.append((mf.parent.name, plat, 0, f"declares sentry_platform={plat} but has no {'/'.join(exts)} source of "
                             "its own to start it in (an upstream image?): the manifest promises tracking nothing gives"))
        elif not any(pattern.search(f.read_text(encoding="utf-8", errors="replace")) for f in files):
            findings.append((mf.parent.name, plat, len(files), f"declares sentry_platform={plat} but no {said} in its "
                             f"{len(files)} source file(s): its errors reach nobody"))
    return manifests, declaring, files_read, findings


def report(root: Path, strict: bool) -> int:
    manifests, declaring, files_read, findings = scan(root)
    for app, _plat, _nf, why in findings:
        print(f"{'FAIL' if strict else 'WARN'} G128 {app}: {why}")
    print(f"error-tracking-lint — G128: {len(manifests)} manifests read, {declaring} declare error tracking, {files_read} "
          f"source files read; {len(findings)} without an init")
    # the test is on the globbed list itself, not on a count taken from it (unread-error-lint's rule C)
    if not manifests:
        print("error-tracking-lint: no manifest read — a gate that reads nothing proves nothing")
        return 1
    return 1 if (strict and findings) else 0


def self_test() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)

        def app(path, plat, files):
            p = root / path
            p.mkdir(parents=True)
            doc = {"id": p.name, **({"observability": {"sentry_platform": plat}} if plat else {})}
            (p / "app.json").write_text(json.dumps(doc), encoding="utf-8")
            for name, body in files.items():
                (p / name).parent.mkdir(parents=True, exist_ok=True)
                (p / name).write_text(body, encoding="utf-8")
        app("apps/good-py", "python", {"app.py": "import sentry_sdk\nsentry_sdk.init(dsn=x)\n"})
        app("apps/bad-py", "python", {"app.py": "print('no init')\n", "test_app.py": "sentry_sdk.init()\n"})
        app("apps/good-node", "node", {"src/services/sentry.js": "Sentry.init({ dsn })\n"})
        app("apps/bad-go", "go", {"main.go": "package main\n"})
        app("platform-base/quiet", "", {"app.py": "x = 1\n"})
        app("apps/odd", "erlang", {"a.erl": ""})
        (root / "apps/nested").mkdir()
        (root / "apps/nested/app.json").write_text(json.dumps({"error_tracking": {"sentry_platform": "python"}}))
        manifests, declaring, files_read, findings = scan(root)
        names = sorted(f[0] for f in findings)
        if len(manifests) != 7 or declaring != 6:
            bad.append(f"read {len(manifests)} manifests, {declaring} declaring (want 7, 6)")
        if names != ["bad-go", "bad-py", "nested", "odd"]:
            bad.append(f"findings {names} (want bad-go, bad-py — a test's init does not count —, nested, odd)")
        if report(root, strict=True) != 1 or report(root, strict=False) != 0:
            bad.append("--strict must fail on findings, the default only warn")
    with tempfile.TemporaryDirectory() as d:
        if report(Path(d), strict=False) != 1:
            bad.append("a tree with no manifest must fail: reading nothing proves nothing")
    for b in bad:
        print("SELF-TEST FAIL:", b)
    print("error-tracking-lint self-test:", "FAILED" if bad else "OK")
    return 1 if bad else 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--self-test" in args:
        sys.exit(self_test())
    sys.exit(report(ROOT, strict="--strict" in args))
