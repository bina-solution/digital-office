#!/usr/bin/env python3
"""test_follow_lock_mode.py — the follow lock opens for every runner of the cycle (DGO-3129).

    python3 scripts/test_follow_lock_mode.py        (G72 runs it; bash and python3 only)

The follow timer runs every cycle as the checkout's owner, the follow-runner and `dgo.cmd` as root. flock(1) opens its
lock file read-only (O_CREAT, 0666 minus the umask), so a lock root made under umask 022 still opens for the owner —
but under a root umask of 077 data/.locks is 700 and the lock 600, and every later timer cycle would exit before it
starts, said only in the journal. data/.locks is made by `dgo run` too, before any cycle. follow.sh `lock_ready`, run
by the wrapper before flock, makes the folder and the lock under umask 022, and gives a folder or lock that is there
read (and the folder search) for every runner — only ever added. A link is never followed. The function is lifted out
of scripts/follow.sh as it is; the wrapper is checked to call it before flock, in place of its old mkdir.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FAILS: list[str] = []
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
NAME = "lock_ready"


def function(src: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{[^\n]*\n.*?^\}\n", src, re.M | re.S)
    return m.group(0) if m else ""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def run(body: str, lock: Path, umask: str = "077") -> str:
    script = f"set -uo pipefail\numask {umask}\n{body}\n{NAME} \"$1\"; rc=$?\necho \"rc=$rc\"\n"
    out = subprocess.run(["bash", "-c", script, "_", str(lock)], capture_output=True, text=True, env=ENV)
    return out.stdout + out.stderr


def mode(p: Path) -> int | None:
    return stat.S_IMODE(p.stat().st_mode) if p.exists() else None


def main() -> int:
    src = (REPO / "scripts" / "follow.sh").read_text(encoding="utf-8")
    body = function(src, NAME)
    check(f"{NAME} is defined in scripts/follow.sh exactly once",
          bool(body) and len(re.findall(r"^" + NAME + r"\(\) \{", src, re.M)) == 1)
    wrapper = re.search(r'^\s*""\|--dry-run\|heal\)\n(.*?)^\s*cycle ;;', src, re.M | re.S)
    w = wrapper.group(1) if wrapper else ""
    at, fl = re.search(r"^\s*" + NAME + r' "\$\{REPO_ROOT\}/data/\.locks/follow" \|\| exit 1', w, re.M), w.find("flock -n")
    check(f"the wrapper calls {NAME} on data/.locks/follow before flock, in place of its old mkdir",
          at is not None and fl > 0 and at.start() < fl and 'mkdir -p "${REPO_ROOT}/data/.locks"' not in w, w[:400])
    if not body:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        # a fresh office, a runner with umask 077: every folder 755, the lock 644 — every runner opens it, none writes it
        (t / "fresh").mkdir()
        lock = t / "fresh" / "data" / ".locks" / "follow"
        out = run(body, lock)
        check("under umask 077 a fresh folder (and data/) is made 755 and a fresh lock 644",
              "rc=0" in out and mode(lock.parent.parent) == 0o755 and mode(lock.parent) == 0o755
              and mode(lock) == 0o644 and lock.stat().st_size == 0,
              f"{out!r} data={mode(lock.parent.parent)!r} folder={mode(lock.parent)!r} lock={mode(lock)!r}")
        # a folder and lock that another runner made closed: read (and search) added, what is in the lock kept
        lock = t / "there" / ".locks" / "follow"
        lock.parent.mkdir(parents=True)
        lock.write_text("held\n")
        os.chmod(lock, 0o600)
        os.chmod(lock.parent, 0o700)
        out = run(body, lock)
        check("a closed folder and lock that are there get read for every runner, nothing taken, content kept",
              "rc=0" in out and mode(lock) == 0o644 and lock.read_text() == "held\n" and mode(lock.parent) == 0o755,
              f"{out!r} lock={mode(lock)!r} folder={mode(lock.parent)!r}")
        # nothing is ever taken away: a lock and folder wider than needed stay as they are
        lock = t / "wide" / ".locks" / "follow"
        lock.parent.mkdir(parents=True)
        lock.write_text("")
        os.chmod(lock, 0o666)
        os.chmod(lock.parent, 0o777)
        out = run(body, lock)
        check("a mode is only ever added to, never taken from", "rc=0" in out and mode(lock) == 0o666
              and mode(lock.parent) == 0o777, f"{out!r} lock={mode(lock)!r} folder={mode(lock.parent)!r}")
        # a dangling link in the lock's place: never followed — nothing made where it points, the link left to flock
        (t / "dangling" / ".locks").mkdir(parents=True)
        lock = t / "dangling" / ".locks" / "follow"
        target = t / "dangling" / "elsewhere"
        os.symlink(target, lock)
        out = run(body, lock)
        check("a dangling link in the lock's place is never followed", "rc=0" in out and not target.exists()
              and lock.is_symlink(), f"{out!r} target-exists={target.exists()}")
        # a link to a file in the lock's place, and a folder that is a link: neither is chmodded through
        (t / "linked" / ".locks").mkdir(parents=True)
        real = t / "linked" / "real-lock"
        real.write_text("")
        os.chmod(real, 0o600)
        lock = t / "linked" / ".locks" / "follow"
        os.symlink(real, lock)
        out = run(body, lock)
        (t / "linkdir").mkdir()
        realdir = t / "linkdir" / "real"
        realdir.mkdir()
        os.chmod(realdir, 0o700)
        os.symlink(realdir, t / "linkdir" / ".locks")
        out2 = run(body, t / "linkdir" / ".locks" / "follow")
        realdir_mode = stat.S_IMODE(os.lstat(realdir).st_mode)
        os.chmod(realdir, 0o755)
        check("a link, to a lock or as the folder, is never chmodded through", "rc=0" in out and mode(real) == 0o600
              and "rc=0" in out2 and realdir_mode == 0o700, f"{out!r} {out2!r} real={mode(real)!r} dir={realdir_mode!r}")
        # a folder that cannot be made: the cycle stops, as `mkdir -p … || exit 1` did
        blocker = t / "blocked"
        blocker.write_text("a file where the folder goes\n")
        out = run(body, blocker / ".locks" / "follow")
        check("a folder that cannot be made answers non-zero", "rc=1" in out, out)
        # a lock that cannot be made (a folder this user may not write): no new failure — flock decides, as today
        if os.getuid() != 0:
            ro = t / "ro" / ".locks"
            ro.mkdir(parents=True)
            os.chmod(ro, 0o555)
            out = run(body, ro / "follow")
            os.chmod(ro, 0o755)
            check("a lock that cannot be made is no new failure", "rc=0" in out and not (ro / "follow").exists(), out)
    print("ok" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
