#!/usr/bin/env python3
"""test_ps_direct.py — «which containers are this office's» is asked of the engine, not of a compose that parses every app (DGO-4206).

    python3 scripts/test_ps_direct.py        (G72 runs it; bash and python3 only)

After every `up`, lib.sh asks it four or five times (netns_rejoin, image_refresh, filemount_refresh, cpu_caps_apply), all
while the command holds the heavy-job slot. This lifts `_dcx_run` and `_ps_direct` out of scripts/lib.sh as they are, with
docker, office_project and the compose binary stood in, and holds which question takes which way.
"""
from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FAILS: list[str] = []
SRC = (REPO / "scripts" / "lib.sh").read_text(encoding="utf-8")


def function(name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{\n.*?^\}\n", SRC, re.M | re.S)
    return m.group(0) if m else ""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


FUNCS = function("_dcx_run") + function("_ps_direct")
STUBS = r"""
LOG="$1"; ANSWER="$2"; PROJECT="$3"; DOCKER_RC="$4"; shift 4
REPO_ROOT=/; BBOX_DOCKER_SOCK=/x; DGO_COMPOSE=compose_stub
compose_args() { :; }
office_project() { printf '%s\n' "$PROJECT"; }
compose_stub() { echo "COMPOSE $*" >> "$LOG"; echo from-compose; }
docker() {   # $ANSWER holds «<id> <service> <state>» a line; what is printed is the fields --format asks for, in its order
  local f="${@: -1}" id svc st; echo "DOCKER $*" >> "$LOG"
  [ -z "$ANSWER" ] || while read -r id svc st; do
    f="${@: -1}"; f="${f//'{{.Label "com.docker.compose.service"}}'/$svc}"; f="${f//'{{.ID}}'/$id}"; f="${f//'{{.Names}}'/$svc-1}"; printf '%s\n' "${f//'{{.State}}'/$st}"
  done <<< "$ANSWER"
  return "$DOCKER_RC"
}
"""


def ask(*argv: str, answer: str = "aaa web running\nbbb db exited", project: str = "office", rc: int = 0) -> tuple[str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp, "log")
        log.touch()
        r = subprocess.run(["bash", "-c", "set -euo pipefail\n" + STUBS + FUNCS + '\n_dcx_run "$@"\n', "bash", str(log), answer,
                            project, str(rc), *argv], input="", capture_output=True, text=True, timeout=30)
        return r.stdout.strip(), log.read_text()


ROW = "{{.ID}} {{.Service}}"
check("_dcx_run and _ps_direct are in scripts/lib.sh", FUNCS.count("() {") == 2, "not found as functions")
if FAILS:
    sys.exit(1)

out, log = ask("ps", "--format", ROW)
check("the id-and-service list comes from the engine, by the containers' names as compose gives it", out == "bbb db\naaa web" and "COMPOSE" not in log, log)
check("…of this office's project alone, and never a one-off `run`",
      "label=com.docker.compose.project=office" in log and "label=com.docker.compose.oneoff=False" in log, log)
check("…running ones, with whole ids", " -a " not in log and "--no-trunc" in log, log)
out, log = ask("ps", "-a", "--format", ROW)
check("`-a` asks for the stopped ones too", "DOCKER ps -a " in log and "COMPOSE" not in log, log)
out, log = ask("ps", "-q")
check("`-q` is the ids alone", out == "bbb\naaa" and "COMPOSE" not in log, log)
out, log = ask("ps", "-a", "--format", "{{.Service}} {{.State}}")
check("each service with its state", out == "db exited\nweb running" and "COMPOSE" not in log, log)
out, log = ask("ps", "-a", "-q", "db")
check("one service named: its container alone", out == "bbb" and "COMPOSE" not in log, log)
out, log = ask("ps", "-a", "-q", "db", "web")
check("two named: both", out == "bbb\naaa" and "COMPOSE" not in log, log)
out, log = ask("ps", "-q", "web", "nobody")
check("a named service with no container goes to compose, whose word it is that there is none",
      out == "from-compose" and "COMPOSE ps -q web nobody\n" in log, log)

for name, argv, more in (("a flag it does not know", ("ps", "-q", "--services"), {}), ("another format", ("ps", "--format", "json"), {}),
                         ("a plain `ps`", ("ps",), {}), ("an engine that fails", ("ps", "-q"), {"rc": 1}),
                         ("an answer with nobody in it", ("ps", "-q"), {"answer": ""}),
                         ("an office with no project name", ("ps", "-q"), {"project": ""})):
    out, log = ask(*argv, **more)
    check(f"{name} goes to compose, as asked", out == "from-compose" and f"COMPOSE {' '.join(argv)}\n" in log, log)
out, log = ask("up", "-d", "web")
check("every other command is compose's", "DOCKER" not in log and "COMPOSE up -d web" in log, log)

print(f"\n{'FAIL' if FAILS else 'PASS'}: test_ps_direct.py — {len(FAILS)} failing")
sys.exit(1 if FAILS else 0)
