#!/usr/bin/env python3
"""test_follow_state_owner.py — a follow cycle run as root leaves the cycle's own folder its checkout owner's (DGO-3124).

    python3 scripts/test_follow_state_owner.py        (G72 runs it; bash and python3 only)

The follow timer runs every cycle as the checkout's owner (install_timer: User=), and the follow-runner and `dgo.cmd`
run cycles as root. On the HP a root cycle left data/follow, its state and its log as root's, and from 2026-12-07 every
timer cycle answered «Permission denied» on state.new and log: its state and its log lines were lost, the keys that keep
a notice from being said twice (NOTICE, HELD_TOLD) too. follow.sh `state_dir_to_owner`, run first in every cycle, gives
them back, and `st_set` writes the state 644 under any umask. The functions are lifted out of scripts/follow.sh as they
are (the name is checked to be defined once and called by cycle(): an earlier draft took `own_state`, a name follow.sh
already gives a different function, and bash ran that one); `id`, `stat` and `chown` are stubs, and one case runs the
real chown through a stub that records the call.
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
NAME = "state_dir_to_owner"


def function(src: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{[^\n]*\n.*?^\}\n", src, re.M | re.S)   # `{` may carry a comment
    return m.group(0) if m else ""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def run(root: Path, body: str, uid: str, owner: str, dry: str = "0", chown: str = "stub",
        state_dir: Path | None = None, call: str = NAME) -> tuple[str, str]:
    """The function with `id -u` answering uid and `stat -c %u:%g <checkout>` answering owner. chown: «stub» records
    the call, «real» records it and runs the real one, «none» leaves the real one alone."""
    calls = root.parent / (root.name + ".calls")
    stubs = f"""
id() {{ [ "${{1:-}}" = -u ] && {{ echo {uid}; return 0; }}; command id "$@"; }}
stat() {{ if [ "$1" = -c ] && [ "$2" = %u:%g ]; then echo {owner}; return 0; fi; command stat "$@"; }}
"""
    if chown == "stub":
        stubs += f'chown() {{ printf "%s\\n" "$*" >> "{calls}"; }}\n'
    elif chown == "real":
        stubs += (f'chown() {{ printf "%s\\n" "$*" >> "{calls}"; command chown "$@"; local rc=$?; '
                  f'echo "exit=$rc" >> "{calls}"; return $rc; }}\n')
    env = {**ENV, "REPO_ROOT": str(root), "STATE_DIR": str(state_dir or root / "data" / "follow"), "DRY": dry}
    script = ('set -uo pipefail\nREPO_ROOT="$REPO_ROOT"; STATE_DIR="$STATE_DIR"; DRY="$DRY"\n' + stubs + body
              + f'\n{call}\necho "rc=$?"\n')
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
    return out.stdout + out.stderr, calls.read_text() if calls.exists() else ""


def main() -> int:
    src = (REPO / "scripts" / "follow.sh").read_text(encoding="utf-8")
    body = function(src, NAME)
    check(f"{NAME} is defined in scripts/follow.sh exactly once",
          bool(body) and len(re.findall(r"^" + NAME + r"\(\) \{", src, re.M)) == 1)
    cyc = function(src, "cycle")
    at = re.search(r"^\s*" + NAME + r"\b", cyc, re.M)
    first_return = re.search(r"\breturn\b", cyc)
    check(f"cycle() calls {NAME} before any of its returns (heal-only and empty-DGO_FOLLOW cycles run it too)",
          at is not None and (first_return is None or at.start() < first_return.start()))
    check("the name own_state still belongs to one function only (the platform.state.yaml check)",
          len(re.findall(r"^own_state\(\) \{", src, re.M)) == 1)
    if not body:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        for case, uid, owner, dry, called in (
            ("a root cycle on the owner's checkout gives the folder back", "0", "1000:1000", "0", True),
            ("a cycle as the owner changes nothing", "1000", "1000:1000", "0", False),
            ("a root cycle on a checkout root owns changes nothing", "0", "0:0", "0", False),
            ("a dry run changes nothing", "0", "1000:1000", "1", False),
        ):
            root = Path(os.path.realpath(tmp)) / case.replace(" ", "-")
            root.mkdir()
            out, calls = run(root, body, uid, owner, dry)
            state = root / "data" / "follow"
            if called:
                check(case + ": the folder and its log, to the owner's uid:gid",
                      calls.strip() == f"-R -- 1000:1000 {state}" and (state / "log").is_file() and "rc=0" in out,
                      f"calls={calls!r} out={out!r}")
            else:
                check(case, calls == "" and not state.exists() and "rc=0" in out, f"calls={calls!r} out={out!r}")
        # the folder is a link (to outside the checkout), or reaches outside through a linked data/: never followed
        root = Path(tmp) / "linked"
        (root / "data").mkdir(parents=True)
        away = Path(tmp) / "away"
        away.mkdir()
        os.symlink(away, root / "data" / "follow")
        out, calls = run(root, body, "0", "1000:1000")
        root2 = Path(tmp) / "linked-data"
        root2.mkdir()
        (Path(tmp) / "away2" / "follow").mkdir(parents=True)
        os.symlink(Path(tmp) / "away2", root2 / "data")
        out2, calls2 = run(root2, body, "0", "1000:1000")
        check("a folder that is a link, or lies outside the checkout, is never touched",
              calls == "" and calls2 == "" and not (away / "log").exists() and not (Path(tmp) / "away2" / "follow" / "log")
              .exists() and "rc=0" in out and "rc=0" in out2, f"{calls!r} {calls2!r} {out!r} {out2!r}")
        # a folder that links to a folder inside the checkout: the physical folder is given back, not the link
        root = Path(os.path.realpath(tmp)) / "inside-link"
        (root / "data" / "real-follow").mkdir(parents=True)
        os.symlink(root / "data" / "real-follow", root / "data" / "follow")
        out, calls = run(root, body, "0", "1000:1000")
        check("a folder that links inside the checkout is given back by its physical path",
              calls.strip() == f"-R -- 1000:1000 {root / 'data' / 'real-follow'}" and "rc=0" in out
              and (root / "data" / "real-follow" / "log").is_file(), f"{calls!r} {out!r}")
        # the real chown, through a stub that records the call and its exit status. Without root it moves the files to
        # one of this user's other groups (allowed), so a chown that never ran cannot look like one that did.
        root = Path(os.path.realpath(tmp)) / "real"
        (root / "data" / "follow").mkdir(parents=True)
        (root / "data" / "follow" / "state").write_text("LAST_AT=1\n")
        if os.getuid() == 0:
            me = "65534:65534"                                    # run as root: nobody's
        else:
            other = next((g for g in os.getgroups() if g != os.getgid()), os.getgid())
            me = f"{os.getuid()}:{other}"
        out, calls = run(root, body, "0", me, chown="real")
        st = (root / "data" / "follow" / "state").stat()
        lg = root / "data" / "follow" / "log"
        check("the real chown is called on the folder, exits 0, moves the files, and the cycle goes on",
              calls.split() == ["-R", "--", me, str(root / "data" / "follow"), "exit=0"] and "rc=0" in out
              and f"{st.st_uid}:{st.st_gid}" == me and lg.is_file() and f"{lg.stat().st_uid}:{lg.stat().st_gid}" == me,
              f"{calls!r} {out!r} state={st.st_uid}:{st.st_gid}")
        # a chown that fails (a mount that refuses it) is never the cycle's failure, and the line was reached
        root = Path(os.path.realpath(tmp)) / "refused"
        root.mkdir()
        patched = body.replace("chown -R", "false -R")
        out, _ = run(root, patched, "0", "1000:1000", chown="none")
        check("a chown that is refused never stops the cycle", "false -R" in patched and "rc=0" in out
              and (root / "data" / "follow" / "log").is_file(), out)
        # st_set writes the state 644 under a root umask of 077, so the owner's cycle can still read its keys
        st_set = function(src, "st_set")
        root = Path(tmp) / "umask"
        sd = root / "data" / "follow"
        sd.mkdir(parents=True)
        script = (f'set -uo pipefail\numask 077\nDRY=0; STATE_DIR="{sd}"; STATE="{sd}/state"\n{st_set}\n'
                  'st_set NOTICE abc HELD_TOLD 1\necho "rc=$?"\n')
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=ENV)
        m = stat.S_IMODE((sd / "state").stat().st_mode) if (sd / "state").exists() else None
        check("st_set writes the state 644 under a umask of 077", bool(st_set) and m == 0o644 and "rc=0" in out.stdout
              and "NOTICE=abc" in (sd / "state").read_text(), f"mode={m!r} {out.stdout!r} {out.stderr!r}")
    print("ok" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
