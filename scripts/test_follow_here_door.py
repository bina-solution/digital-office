#!/usr/bin/env python3
"""test_follow_here_door.py — a follow cycle reaches THIS office's own git app wherever it runs (DGO-3131).

    python3 scripts/test_follow_here_door.py        (G72 runs it; bash and python3 only)

With DGO_FOLLOW_VIA=here a cycle fetched from `http://git:8978<path>`, the git service's name, which only the office's
own network resolves (the follow-runner's, DGO-2623). dgo-follow.timer runs the cycle on the host, where that name is
nothing: every timer cycle ended «Could not resolve host: git» (the HP: 40 in 24 h until 2026-12-09, said only in the
journal while the cycle's log was root's, DGO-3124). follow.sh `here_url` keeps the name where it resolves, and on the
host takes the address of the git service's running container of this office's compose project, from the engine.
The function is lifted out of scripts/follow.sh as it is; `getent`, `docker` and `office_project` are stubs that
record their calls.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FAILS: list[str] = []
NAME = "here_url"
PATH = "/git/gh/conn/owner/repo"


def function(src: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{[^\n]*\n.*?^\}\n", src, re.M | re.S)
    return m.group(0) if m else ""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def run(body: str, calls: Path, resolves: bool, ids: str, ips: str) -> str:
    """here_url with `getent hosts git` answering or not, `docker ps -q …` printing ids, `docker inspect …` ips."""
    stubs = f"""
getent() {{ printf 'getent %s\\n' "$*" >> "{calls}"; {'echo "172.18.0.9 git"; return 0' if resolves else 'return 2'}; }}
docker() {{ printf 'docker %s\\n' "$*" >> "{calls}"
  case "$1" in ps) printf '%b' '{ids}' ;; inspect) printf '%b' '{ips}' ;; esac; }}
office_project() {{ printf mydgo; }}
"""
    script = "set -uo pipefail\n" + stubs + body + f'\n{NAME} "{PATH}"; rc=$?; echo; echo "rc=$rc"\n'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    return out.stdout + out.stderr


def main() -> int:
    src = (REPO / "scripts" / "follow.sh").read_text(encoding="utf-8")
    body = function(src, NAME)
    check(f"{NAME} is defined in scripts/follow.sh exactly once",
          bool(body) and len(re.findall(r"^" + NAME + r"\(\) \{", src, re.M)) == 1)
    rs = function(src, "resolve_src")
    here = re.search(r'if \[ "\$\{office\}" = here \]; then\n(.*?)\n\s*else\n', rs, re.S)
    check(f"resolve_src takes «here»'s address from {NAME}, and nowhere writes git:8978 itself",
          here is not None and re.search(r'url="\$\(' + NAME + r' "\$\{path\}"\)"', here.group(1)) is not None
          and '"http://git:8978' not in rs, (here.group(1) if here else rs)[:300])
    # a take that recreated the git app gives its container a new address: the push asks here_url again, with the path
    # resolve_src kept, right before `git push`
    pb = function(src, "push_branch")
    ask = pb.find('[ "${VIA_USED}" != here ] || SRC="$(here_url "${HERE_PATH}")"')
    check("the push asks here_url again (the path kept by resolve_src) before it pushes",
          ask > 0 and ask < pb.find('git push -q "${SRC}"') and here is not None
          and 'HERE_PATH="${path}"' in here.group(1) and 'HERE_PATH=""' in rs, pb[:300])
    if not body:
        print(f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        # inside the office's network: the service's name, and the engine is never asked
        c = t / "in"
        out = run(body, c, True, "", "")
        check("where `git` resolves, the address is the service's name and the engine is not asked",
              f"http://git:8978{PATH}\n" in out and "docker" not in c.read_text(), f"{out!r} {c.read_text()!r}")
        # on the host: the running git container of THIS office's project, its address on its network
        c = t / "host"
        out = run(body, c, False, "4f2a9c\\n", "172.18.0.41 \\n")
        calls = c.read_text()
        ps = next((l for l in calls.splitlines() if l.startswith("docker ps")), "")
        check("on the host, the address is the office's running git container's, from the engine",
              f"http://172.18.0.41:8978{PATH}\n" in out and "label=com.docker.compose.project=mydgo" in ps
              and "label=com.docker.compose.service=git" in ps and "status=running" in ps
              and "docker inspect" in calls and "4f2a9c" in calls, f"{out!r} {calls!r}")
        # two networks: the first address
        c = t / "two"
        out = run(body, c, False, "4f2a9c\\n", "172.18.0.41 10.5.0.7 \\n")
        check("a container on two networks gives its first address", f"http://172.18.0.41:8978{PATH}\n" in out, out)
        # two containers (a recreate in flight): the first only is asked
        c = t / "twoc"
        out = run(body, c, False, "4f2a9c\\n77e1b0\\n", "172.18.0.41 \\n")
        calls = c.read_text()
        check("of two containers only the first is asked",
              f"http://172.18.0.41:8978{PATH}\n" in out and "77e1b0" not in calls, f"{out!r} {calls!r}")
        # no running git container, or no engine: the name is kept, and the probe after it says why
        c = t / "none"
        out = run(body, c, False, "", "")
        check("with no running git container the name is kept (the probe then says why)",
              f"http://git:8978{PATH}\n" in out and "rc=0" in out, out)
        c = t / "noaddr"
        out = run(body, c, False, "4f2a9c\\n", " \\n")
        check("a container with no address keeps the name", f"http://git:8978{PATH}\n" in out, out)
    print("ok" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
