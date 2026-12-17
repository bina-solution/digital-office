#!/usr/bin/env python3
"""manifest-keys-lost — which keys of a release's app manifests this checkout no longer has (Shabbat 6.1, 2026-12-16).

    python3 scripts/manifest-keys-lost.py <ref> [--json]     e.g. v0.3.12, origin/dgo-stable

An office branch can hold a release as an ancestor and still lack its keys: a local rewrite of an app.json survived
the merge, and the release's change was dropped without a word (an office lost a home-bar tab and eight apps' data
declarations that way). `git diff --numstat` cannot say it — a line rewritten with a comma counts as removed — so this
walks each manifest as JSON: every key path in <ref>'s apps/*/app.json and platform-base/*/app.json that the
checkout's file lacks. A list item is named by its id, name or host when it has one, else by its place. A manifest
the checkout does not have at all is not a loss here (an app the office does not carry). A key is LOST only when <ref>
is an ancestor of HEAD (the office took it and dropped it); otherwise it is NOT TAKEN YET (an office behind its line
lacks the line's newer keys by being behind). Exit 1 only when keys are lost.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOTS = ("apps", "platform-base")


def paths(o, p: str = "") -> set:
    out = set()
    if isinstance(o, dict):
        for k, v in o.items():
            out |= {f"{p}.{k}"} | paths(v, f"{p}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            key = (v.get("id") or v.get("name") or v.get("host") or i) if isinstance(v, dict) else i
            out |= paths(v, f"{p}[{key}]")
    return out


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def lost(repo: Path, ref: str) -> dict:
    files = [f for f in git(repo, "ls-tree", "-r", "--name-only", ref, "--", *ROOTS).splitlines()
             if f.count("/") == 2 and f.endswith("/app.json")]
    out = {}
    for f in files:
        here = repo / f
        if not here.is_file():
            continue
        try:
            then = paths(json.loads(git(repo, "show", f"{ref}:{f}")))
            now = paths(json.loads(here.read_text(encoding="utf-8")))
        except (ValueError, subprocess.CalledProcessError):
            continue                                   # a manifest that is not JSON on either side is not judged here
        gone = sorted(then - now)
        # a parent that is gone says it all: its children are not listed again
        gone = [g for g in gone if not any(g != q and g.startswith(q) and g[len(q)] in ".[" for q in gone)]
        if gone:
            out[f] = gone
    return out


def main(argv: list) -> int:
    args = [a for a in argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    repo = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    res = lost(repo, args[0])
    taken = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", args[0], "HEAD"]).returncode == 0
    verdict = "lost" if taken else "not taken yet"
    if "--json" in argv:
        print(json.dumps({"ref": args[0], "verdict": verdict, "keys": res}, ensure_ascii=False, indent=2))
    else:
        for f, gone in res.items():
            print(f"{f}: {len(gone)} key(s) of {args[0]} {verdict} — " + "; ".join(gone))
        print(f"manifest-keys-lost: {len(res)} manifest(s) lack keys of {args[0]} — "
              + ("it is an ancestor of HEAD: they were LOST" if taken else "it is not an ancestor of HEAD: NOT TAKEN YET"))
    return 1 if res and taken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
