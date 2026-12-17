#!/usr/bin/env python3
"""site-copy-lint — gate G125: digital-office.co.il has ONE tracked source, and what vps1 serves is its bytes
(C15, v040-1015).

    python3 scripts/refactor/site-copy-lint.py                 # offline: the tracked tree is one place, and only the site
    python3 scripts/refactor/site-copy-lint.py --live          # + vps1, read only: its files, the app's cache, the home
    python3 scripts/refactor/site-copy-lint.py --live --computer computer_ssh-00000005 --json

WHY. Until 2026-11-28 the site the world reads lived only in /opt/bina-sites/digital-office/site/ on vps1: no git, 12 MB,
edited in place, with 28 hand-made copies beside it (site.bak-*, site.junk-*). The tracked copy is
`digital-office/website/site/` (digital-office/website/README.md says why there, and how vps1 comes to serve it). A
tracked copy is worth something only while it IS the site, so this check says when the two part: a file changed on
vps1 and not here (or here and not deployed) is named the same day.

OFFLINE (no network, every run):
  1. `digital-office/website/site/index.html` exists and the tree holds files; an empty scan fails.
  2. nothing in it is a backup or an editor's leftover (`*.bak*`, `*.orig`, `*~`, `*.swp`, `.DS_Store`, `._*`) nor any
     dot-file: the sites app serves no dot-file, so one here is a file no visitor sees. A backup lives OUTSIDE the
     served folder (context/private/docs/sites-content-mapping.md).
  3. no other tracked file carries the bytes of one of its pages: a second copy in the repository is a second place
     (one declared copy, KNOWN_COPIES, with its reason).
LIVE (`--live`; it only reads — `find | sha256sum` and `curl` — and writes nothing on vps1):
  4. the served directory on vps1 (the sites record's `root`/`dir`): every file's sha256 against the tracked tree.
  5. the sites app's cache of it (`data/sites/state/public/digital-office`, the bytes the app actually sends).
  6. the home over https against the tracked index.html. The app rewrites every `data-da` text from digital-assets'
     `/api/bundle` while it serves (apps/sites/public.py `apply_assets`; it says how many in `X-Assets`), so the home
     may differ from an equal FILE: the report then says that is the bundle, not drift. Drift is judged on FILES.
Exit 0 when everything is equal, 1 on a difference, 2 when the check could not ask.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TRACKED = "digital-office/website/site"
SERVED_DIR = "/opt/bina-sites/digital-office/site"                     # vps1's sites record: root + content.dir
CACHE_DIR = "/root/digital-office/data/sites/state/public/digital-office"   # the app's copy it serves from
HOME = "https://digital-office.co.il/"
LEFTOVERS = ("*.bak", "*.bak*", "*.orig", "*~", "*.swp", ".DS_Store", "._*")
#: a tracked file outside the site that holds one of its pages' bytes ON PURPOSE, with why. A declaration whose file
#: no longer holds those bytes (or is gone) fails, so the list cannot outlive what it declares.
KNOWN_COPIES: dict[str, str] = {}   # the paper's research run (context/private/research/DGO paper 2026-11-19) left the
                                    # list when /paper/ moved on from it: dgo, not bbox, then «All You Need Is DGO»


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", TRACKED], cwd=REPO, capture_output=True, timeout=60)
    return sorted(p for p in out.stdout.decode("utf-8", "replace").split("\0") if p)


def local_manifest(files: list[str]) -> dict[str, str]:
    return {p[len(TRACKED) + 1:]: sha((REPO / p).read_bytes()) for p in files if (REPO / p).is_file()}


def offline(files: list[str]) -> list[str]:
    bad = []
    if not files or f"{TRACKED}/index.html" not in files:
        bad.append(f"{TRACKED}/index.html is not tracked (scanned {len(files)} files)")
    for p in files:
        rel = p[len(TRACKED) + 1:]
        name = rel.rsplit("/", 1)[-1]
        if any(part.startswith(".") for part in rel.split("/")) or any(fnmatch.fnmatch(name, g) for g in LEFTOVERS):
            bad.append(f"{p}: a backup, a leftover or a dot-file inside the served tree")
    pages = {sha((REPO / p).read_bytes()): p for p in files if p.endswith(".html") and (REPO / p).is_file()}
    every = subprocess.run(["git", "ls-files", "-z", "--", "*.html", "*.htm"], cwd=REPO, capture_output=True, timeout=60)
    seen = set()
    for p in every.stdout.decode("utf-8", "replace").split("\0"):
        if not p or p.startswith(TRACKED + "/") or not (REPO / p).is_file():
            continue
        try:
            h = sha((REPO / p).read_bytes())
        except OSError:
            continue
        if h in pages and p in KNOWN_COPIES:
            seen.add(p)
        elif h in pages:
            bad.append(f"{p}: the same bytes as {pages[h]} — a second copy of the site in the repository")
    for p in sorted(set(KNOWN_COPIES) - seen):
        bad.append(f"{p}: declared in KNOWN_COPIES, but it no longer holds a page of the site — drop the line")
    return bad


def vps1_id() -> str:
    """The vps1 computer as THIS office knows it: its label starts with «vps1» (the ids differ per office)."""
    out = subprocess.run([str(REPO / "dgo"), "computers", "list", "--json"], cwd=REPO, capture_output=True,
                         text=True, timeout=120)
    try:
        rows = json.loads(out.stdout).get("computers") or []
    except ValueError:
        return ""
    ids = [r["id"] for r in rows if str(r.get("label", "")).startswith("vps1") and "." not in r["id"]]
    return ids[0] if len(ids) == 1 else ""


def remote_manifest(computer: str, directory: str) -> dict[str, str] | None:
    cmd = f"cd {directory} && find . -type f -print0 | sort -z | xargs -0 sha256sum"
    out = subprocess.run([str(REPO / "dgo"), "computers", "exec", computer, "--timeout", "120", "--", cmd],
                         cwd=REPO, capture_output=True, text=True, timeout=180)
    rows = {}
    for line in out.stdout.splitlines():
        h, _, path = line.partition("  ./")
        if len(h) == 64 and path:
            rows[path] = h
    return rows if out.returncode == 0 and rows else None


def compare(here: dict[str, str], there: dict[str, str]) -> dict:
    return {"equal": sorted(p for p in here if there.get(p) == here[p]),
            "differ": sorted(p for p in here if p in there and there[p] != here[p]),
            "only_there": sorted(p for p in there if p not in here),
            "only_here": sorted(p for p in here if p not in there)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--live", action="store_true", help="also ask vps1 (read only) and the public home")
    ap.add_argument("--computer", default="", help="vps1's computer id here (default: the one labelled vps1)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    files = tracked_files()
    report: dict = {"tracked": TRACKED, "files": len(files), "offline": offline(files)}
    here = local_manifest(files)
    code = 1 if report["offline"] else 0
    if a.live:
        computer = a.computer or vps1_id()
        if not computer:
            print("site-copy-lint: no computer labelled vps1 here (--computer <id>)", file=sys.stderr)
            return 2
        report["computer"] = computer
        for key, directory in (("served", SERVED_DIR), ("cache", CACHE_DIR)):
            there = remote_manifest(computer, directory)
            if there is None:
                print(f"site-copy-lint: could not read {directory} on {computer}", file=sys.stderr)
                return 2
            c = compare(here, there)
            report[key] = {"dir": directory, **{k: (len(v) if k == "equal" else v) for k, v in c.items()}}
            if c["differ"] or c["only_there"] or c["only_here"]:
                code = 1
        try:
            with urllib.request.urlopen(urllib.request.Request(HOME, headers={"User-Agent": "dgo-site-copy-lint/1"}),
                                        timeout=30) as r:
                body, assets = r.read(), r.headers.get("X-Assets")
        except OSError as e:
            print(f"site-copy-lint: {HOME} did not answer ({e})", file=sys.stderr)
            return 2
        file_hash = here.get("index.html", "")
        report["home"] = {"url": HOME, "served_sha256": sha(body), "tracked_sha256": file_hash,
                          "equal": sha(body) == file_hash, "x_assets": assets,
                          "why": "" if sha(body) == file_hash else
                          ("digital-assets rewrote data-da texts while serving (X-Assets)" if assets
                           else "the served home is not the tracked file")}
        if not report["home"]["equal"] and not assets:
            code = 1
    if a.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f"site-copy-lint: {report['files']} tracked files under {TRACKED}/; offline findings: "
              f"{len(report['offline'])}")
        for f in report["offline"]:
            print(f"  ✗ {f}")
        for key in ("served", "cache"):
            if key in report:
                r = report[key]
                print(f"  {key:6} {r['dir']}: {r['equal']} equal, {len(r['differ'])} differ, "
                      f"{len(r['only_there'])} only on vps1, {len(r['only_here'])} only tracked")
                for k in ("differ", "only_there", "only_here"):
                    for p in r[k]:
                        print(f"    {k}: {p}")
        if "home" in report:
            h = report["home"]
            print(f"  home   {h['url']}: served {h['served_sha256'][:16]}… tracked {h['tracked_sha256'][:16]}… "
                  f"{'EQUAL' if h['equal'] else 'DIFFER — ' + h['why']}")
        print("site-copy-lint: " + ("OK" if code == 0 else "DIFFERENT"))
    return code


if __name__ == "__main__":
    sys.exit(main())
