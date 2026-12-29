#!/usr/bin/env python3
"""test_office_relight.py — an installed office that is off is started before anything is built (DGO-4533).

    python3 scripts/test_office_relight.py        (bash and python3 only; the engine is played)

On 2026-12-28 «Start» on a stopped, whole office built 37 images for 22 minutes before it started one container.
lib.sh `office_relight` starts what stands; `dgo run` calls it on a whole-stack run, after the data moves and before the
hooks and builds.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LIB = (REPO / "scripts/lib.sh").read_text(encoding="utf-8")
DGO = (REPO / "dgo").read_text(encoding="utf-8")
FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


FN = re.search(r"^_relight_wait\(\) \{.*?^\}\noffice_relight\(\) \{.*?^\}$", LIB, re.M | re.S)
if not FN:
    sys.exit("FAIL  office_relight is not in lib.sh")

HEAD = r"""set -euo pipefail
c0=""; cy=""; REPO_ROOT="$T"
say() { echo "SAY $*" >> "$T/log"; }
asleep_containers() { cat "$T/asleep"; }
_dcx_run() { echo "PS $*" >> "$T/log"; [ ! -f "$T/dead" ] || return 1; cat "$T/ids"; }
timeout() { shift; "$@"; }
docker() {
  case "$1" in
    inspect) cat "$T/rows" ;;
    start) echo "START $2" >> "$T/log"; [ "$2" != bad ] ;;
  esac
}
"""


def box(name, policy="unless-stopped", vol=None, needs="", net="dgo", status="exited"):
    return {"Id": name, "Name": f"/{name}", "HostConfig": {"RestartPolicy": {"Name": policy}, "NetworkMode": net},
            "Config": {"Labels": {"com.docker.compose.service": name, "com.docker.compose.depends_on": needs}},
            "State": {"Status": status}, "Mounts": [{"Type": "volume", "Name": vol, "Destination": "/data"}] if vol else []}


def play(rows, off=(), asleep="", dead=False):
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        (d / "ids").write_text("".join(r["Id"] + "\n" for r in rows))
        (d / "rows").write_text(json.dumps(rows, indent=1))
        (d / "asleep").write_text(asleep)
        (d / "log").write_text("")
        on = [r["Id"] for r in rows if r["Id"] not in off]
        (d / ".generated").mkdir()
        (d / ".generated/compose.yml").write_text("include:\n- a.yml\n- path: .generated/b.yml\n")
        (d / "a.yml").write_text(json.dumps({"services": {s: {} for s in on[::2]}}))
        (d / ".generated/b.yml").write_text(json.dumps({"services": {s: {} for s in on[1::2]}}))
        (d / "data/.moves/app").mkdir(parents=True)
        (d / "data/.moves/app/book.json").write_text(json.dumps({"app": "app", "volume": "o_moved"}))
        (d / "data/.moves/app/files.json").write_text(json.dumps({"app": "app", "volume": "/o/apps/app/files"}))
        if dead:
            (d / "dead").write_text("")
        r = subprocess.run(["bash", "-c", HEAD + FN.group(0) + "\noffice_relight\n"], env={**os.environ, "T": t},
                           capture_output=True, text=True, timeout=30)
        log = (d / "log").read_text()
        return r.returncode, re.findall(r"^START (.*)$", log, re.M), log + r.stderr


rc, up, log = play([box("app", needs="zdb:service_healthy:false,job:service_completed_successfully:false"),
                    box("link", net="container:net"), box("net"), box("zdb", "always"), box("job", "no"), box("nap"),
                    box("gone"), box("runs", status="running")], off=["gone"], asleep="nap\n")
check("what should run is started, what others need first", len(up) == 4 and set(up[:2]) == {"net", "zdb"}
      and set(up[2:]) == {"app", "link"}, log)
check("one that runs, a one-shot, an app asleep on demand and a switched-off service are left alone",
      not {"runs", "job", "nap", "gone"} & set(up), log)
check("it asks in the shape the engine answers by itself (lib.sh _ps_direct)", "PS ps -a -q\n" in log, log)
check("it says how many", "SAY started 4 containers" in log, log)

bound = [box("old"), box("deep"), box("near")]
for b, src in zip(bound, ("/o/apps/app/files", "/o/apps/app/files/in", "/o/apps/app/files2")):
    b["Mounts"] = [{"Type": "bind", "Source": src, "Destination": "/f"}]
rc, up, log = play([box("moved", vol="o_moved"), box("kept", vol="o_kept"), *bound])
check("one still made for the volume or the folder its store has left is not started", rc == 0 and sorted(up) == ["kept", "near"], log)

rc, up, log = play([box("a", needs="b:service_started:false"), box("b", needs="a:service_started:false")])
check("two that name each other are started all the same", sorted(up) == ["a", "b"], log)

rc, up, log = play([box("bad"), box("ok")])
check("one that does not start is named, and the rest are started", rc == 0 and sorted(up) == ["bad", "ok"]
      and "started 1 containers" in log and "bad" in log.split("did not start")[-1], log)

rc, up, log = play([box(f"c{i:02}") for i in range(19)])
check("nineteen, eight at a time: each once", rc == 0 and sorted(up) == [f"c{i:02}" for i in range(19)]
      and "started 19 containers" in log, log)

rc, up, log = play([])
check("nothing stopped: no word", rc == 0 and not up and "SAY" not in log, log)
rc, up, log = play([box("db")], dead=True)
check("an engine that does not answer: no word, and the run goes on", rc == 0 and not up and "SAY" not in log, log)

run = DGO[DGO.index("\n  run)\n"):DGO.index("\n  stop)\n")]
code = "\n".join(l for l in run.splitlines() if not l.lstrip().startswith("#"))
order = [code.find(w) for w in ("heavy_admit ", "datahome.py ensure", "office_relight", "run_app_hooks prepare",
                                "build_in_turn ", "dc up -d ${_bf}")]
check("dgo run: after the slot and the data moves, before the hooks and the builds", -1 not in order and order == sorted(order), order)
line = next((l for l in code.splitlines() if "office_relight" in l), "")
check("dgo run: not on a targeted run, and not going back", "[ $# -gt 0 ]" in line and "DGO_ALLOW_ROLLBACK" in line, line)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
