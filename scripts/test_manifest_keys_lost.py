#!/usr/bin/env python3
"""test_manifest_keys_lost.py — a key the release had and the checkout lost is named; a line rewritten is not (6.1).

    python3 scripts/test_manifest_keys_lost.py        (git and python3 only)

A throwaway repo with one app's manifest at a tag, then a local rewrite that drops `data.moved_from` and the
tab of a routing module (as an office branch did) while it rewrites another value with only a comma: the tool names
the two lost keys — the parent once, not its children — exits 1, and says nothing of the rewritten line. An app the
checkout does not carry at all is no loss. Back on the tag's content, it exits 0.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "manifest-keys-lost.py"


def sh(repo, *a):
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)


def main() -> int:
    bad = []
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        sh(repo, "init", "-q")
        app = repo / "apps" / "one" / "app.json"
        gone_app = repo / "apps" / "two" / "app.json"
        app.parent.mkdir(parents=True)
        gone_app.parent.mkdir(parents=True)
        release = {"id": "one", "required": False,
                   "data": {"moved_from": {"data/one/state": "one_state"}, "paths": ["state"]},
                   "routing": [{"host": "one", "module": {"tab": "center", "name": "One"}}]}
        app.write_text(json.dumps(release, indent=2))
        gone_app.write_text(json.dumps({"id": "two"}))
        sh(repo, "add", "-A")
        sh(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "release")
        sh(repo, "tag", "v9")
        local = {"id": "one", "required": False, "service": ["one"],
                 "routing": [{"host": "one", "module": {"name": "One"}}]}
        app.write_text(json.dumps(local, indent=4))
        gone_app.unlink()
        r = subprocess.run([sys.executable, str(TOOL), "v9", "--json"], cwd=repo, capture_output=True, text=True)
        out = json.loads(r.stdout or "{}")
        got = out.get("keys", {}).get("apps/one/app.json", [])
        if out.get("verdict") != "lost":
            bad.append(f"the release is an ancestor, so the verdict is lost: {out.get('verdict')!r}")
        if r.returncode != 1 or got != [".data", ".routing[one].module.tab"]:
            bad.append(f"the loss: exit {r.returncode}, {got!r}")
        if "apps/two/app.json" in r.stdout:
            bad.append("an app the checkout does not carry was called a loss")
        # a ref AHEAD of HEAD (an office behind its line): its newer keys are not taken yet — said so, exit 0
        sh(repo, "stash", "-q", "--include-untracked")
        sh(repo, "checkout", "-q", "-b", "ahead")
        newer = dict(release, page="one")
        app.write_text(json.dumps(newer))
        sh(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "line moves on")
        sh(repo, "checkout", "-q", "v9")
        r = subprocess.run([sys.executable, str(TOOL), "ahead"], cwd=repo, capture_output=True, text=True)
        if r.returncode != 0 or "NOT TAKEN YET" not in r.stdout or ".page" not in r.stdout:
            bad.append(f"a ref ahead: exit {r.returncode} {r.stdout.strip()[-120:]!r}")
        app.write_text(json.dumps(release, indent=4))
        r = subprocess.run([sys.executable, str(TOOL), "v9"], cwd=repo, capture_output=True, text=True)
        if r.returncode != 0:
            bad.append(f"back on the release's keys: exit {r.returncode} {r.stdout.strip()[:120]!r}")
    for b in bad:
        print("FAIL ", b)
    if bad:
        return 1
    print("test_manifest_keys_lost: a lost release key is named (its parent once), a rewritten line is not, "
          "a missing app is no loss, and a ref ahead of HEAD is «not taken yet», not lost")
    return 0


if __name__ == "__main__":
    sys.exit(main())
