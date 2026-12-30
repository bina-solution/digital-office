#!/usr/bin/env python3
"""whats-new: what an update of Azaria brought, in the owner's words, and which of its parts did not come up (DGO-4613, r23).

    whats-new.py list <since> [<until>]    one line for each work item whose commits touched this app in between
    whats-new.py parts < <the log>         what the harness says did not start, one line each; nothing: all of them did

The image is built from the office's checkout, so what is new in it is what was committed here between the two builds.
The words are the work items' own titles; a commit that names no item is left out: its subject is for whoever reads code.
"""
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[1]
MOST = 10


def out(cmd, seconds):
    """The words a command printed; "" when it fell or took too long: a list is never worth holding an update for."""
    try:
        r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=seconds)
        return r.stdout if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def refs(subjects):
    """The items the commits name, the newest first, each once."""
    return list(dict.fromkeys(re.findall(r"\bDGO-\d+\b", subjects)))


def title(shown, ref):
    """An item's title off `tasks show` (its first line: «DGO-1  the title»), without the app's name before it. The desk's
    own record of a request («msg 12 · …») is no title: what was done for it has items of its own."""
    m = re.search(rf"^{ref}\s+(\S.*)$", shown, re.M)
    return re.sub(r"^(?:באג: )?עזריה: ", "", m[1].strip()) if m and not re.match(r"msg \d", m[1]) else ""


def listed(since, until="", run=out):
    log = run(["git", "log", "--no-merges", f"--since={since}", *([f"--until={until}"] if until else []), "--format=%s", "--", f"apps/{APP.name}"], 60)
    found = refs(log)
    with ThreadPoolExecutor(4) as side:                      # on a busy machine one answer takes a minute (56 s, load 80)
        lines = [t for t in side.map(lambda r: title(run([str(REPO / "dgo"), "project-pln", "tasks", "show", r], 240), r), found[:MOST]) if t]
    if lines and len(found) > MOST:
        lines.append(f"ועוד {len(found) - MOST}")
    return lines


def parts(log):
    """The parts that did not start, after the last start in this log."""
    last = log.rsplit("entries did not activate", 1) if "entries did not activate" in log else log.rsplit("entry did not activate", 1)
    if len(last) < 2:
        return []
    # the harness names them right under its warning: «id (package): pending (waiting for …)» or «failed (…)»
    return [m[0] for m in re.findall(r"^((\S+) \([^)]*\): (?:pending|failed).*)$", last[1], re.M)]


if __name__ == "__main__":
    if sys.argv[1:2] == ["list"] and len(sys.argv) in (3, 4):
        print("\n".join(listed(*sys.argv[2:])))
    elif sys.argv[1:] == ["parts"]:
        print("\n".join(parts(sys.stdin.read())))
    else:
        sys.exit(__doc__)
