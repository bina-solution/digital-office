#!/usr/bin/env python3
"""test_onboarding_no_n8n — an office that runs no n8n finishes onboarding at once (DGO-1990, DGO-1984 line 7).
    python3 scripts/test_onboarding_no_n8n.py
scripts/onboarding runs in a throwaway tree: its own text, a lib.sh of stubs (the colours, REPO_ROOT, N8N_CONTAINER,
host_is_server noting each ask), a `dgo` that notes its call and a `docker` whose `inspect` says whether the n8n
container exists. Nothing real is started or asked.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

LIB = """REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
c0= c1= cr= cy= cg=
N8N_CONTAINER=n8n-test
host_is_server(){ echo "host asked" >> "$LOG"; return 1; }
host_public_addresses(){ :; }
ensure_network(){ :; }
office_unnamed(){ return 1; }
office_holds_data(){ return 1; }
office_project(){ echo test; }
read_env(){ :; }
dcx(){ :; }
"""
DGO = '#!/bin/bash\necho "dgo $*" >> "$LOG"\n'
DOCKER = """#!/bin/bash
echo "docker $*" >> "$LOG"
case "$1" in
  inspect|exec) [ "$N8N_THERE" = 1 ] ;;                  # no container: docker says so, to both
  *) exit 0 ;;
esac
"""


RECONCILE = """import os, sys
if os.environ.get("APPS") == "unreadable":
    sys.exit(1)
print("platform-base containers")
if os.environ.get("APPS") == "with-n8n":
    print("apps n8n")
"""


def run(n8n_there: bool, apps: str):
    with tempfile.TemporaryDirectory() as d:
        top = Path(d)
        (top / "scripts").mkdir()
        shutil.copy(ROOT / "scripts" / "onboarding", top / "scripts" / "onboarding")
        (top / "scripts" / "lib.sh").write_text(LIB)
        (top / ".env").write_text("BUSINESS_NAME=Test\n")
        (top / "platform" / "manager").mkdir(parents=True)
        (top / "platform" / "manager" / "reconcile.py").write_text(RECONCILE)
        for name, body in (("dgo", DGO), ("bin/docker", DOCKER)):
            f = top / name
            f.parent.mkdir(exist_ok=True)
            f.write_text(body)
            f.chmod(0o755)
        log = top / "log"
        log.touch()
        t = time.monotonic()
        p = subprocess.run(["/bin/bash", str(top / "scripts" / "onboarding")], capture_output=True, text=True,
                           timeout=60, env={"PATH": "%s:/usr/bin:/bin" % (top / "bin"), "LOG": str(log),
                                            "N8N_THERE": "1" if n8n_there else "0", "APPS": apps,
                                            "HOME": d})
        return p.returncode, p.stdout + p.stderr, log.read_text(), time.monotonic() - t


def main() -> int:
    bad = []

    def want(cond, what):
        if not cond:
            bad.append(what)

    rc, out, log, took = run(False, "without-n8n")
    want(rc == 0 and "runs no n8n" in out, "no n8n: done, and said (%d: %s)" % (rc, out))
    want("dgo run" in log, "no n8n: the bring-up still ran (%s)" % log)
    want("docker exec" not in log and "app n8n verify" not in log, "no n8n: n8n never asked (%s)" % log)
    want(log.count("host asked") == 2, "no n8n: the host's posture still comes last (%s)" % log)
    want(took < 10, "no n8n: no wait (%.1f s)" % took)
    rc, out, log, took = run(False, "with-n8n")
    want(rc == 1 and "NOT READY" in out and "onboarding done" not in out and "docker exec" not in log,
         "n8n enabled, its container missing: a failure, said, never «done» (%d: %s)" % (rc, out))
    want(log.count("host asked") == 2, "n8n missing: the host's posture still comes last (%s)" % log)
    rc, out, log, took = run(True, "with-n8n")
    want(rc == 0 and "n8n REST ready" in out and "docker exec n8n-test" in log and "dgo app n8n verify" in log,
         "with n8n: waited for and verified, as before (%d: %s)" % (rc, out))
    rc, out, log, took = run(True, "unreadable")
    want(rc == 0 and "n8n REST ready" in out, "the list unreadable: the waits as before (%d: %s)" % (rc, out))
    for b in bad:
        print("FAIL:", b)
    if not bad:
        print("test_onboarding_no_n8n: no n8n → done at once; enabled but missing → NOT READY; there → waited for")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
