#!/usr/bin/env python3
"""test_lean_overview — a computer's answer carries what the screen paints, and nothing else (msg 2813, DGO-2886).

The resource screen draws every container as ONE row: name, status, health, cpu, memory (used/percent), net (rx/tx),
pids, restarts, image. The engine's own object also carries the compose labels, the container id, the raw name and the
start time — four of every five bytes, shown by nothing. The HP's 104 containers made 113 KB every five seconds on the
owner's phone, and the phone showed empty tiles while it arrived («זה אמור להראות את הנתון בשבריר שנייה ולהתעדכן
בלייב»). Three answers, and each is asked for by name: `brief` (the fleet list: no services at all), `res` (the
resource screen's tick: every container as its painted row), and neither (everything, labels off).

Run in the app's image: python3 tests/test_lean_overview.py   (from apps/computers)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("COMPUTERS_DATA", tempfile.mkdtemp(prefix="computers-test-"))

import app  # noqa: E402

FAILED = 0


def check(ok: bool, what: str) -> None:
    global FAILED
    print(("PASS  " if ok else "FAIL  ") + what)
    if not ok:
        FAILED += 1


def container(name: str) -> dict:
    # the compose labels of ONE real container measured 3,391 bytes in the HP's answer (201 of them, 104 containers)
    labels = {f"com.docker.compose.{k}": (f"{name}-hp" if "project" in k else "x" * 90) for k in
              ("config-hash", "container-number", "depends_on", "oneoff", "project", "project.config_files",
               "project.environment_file", "project.working_dir", "service", "version", "image", "network",
               "volume", "config_files", "environment_file", "working_dir", "container", "revision")}
    return {"id": "4600dbc28f6d", "name": name, "raw_name": name + "-hp",
            "image": "ghcr.io/bina-solution/digital-office/" + name + ":latest",
            "status": "running", "health": "healthy", "started_at": "2026-12-03T19:30:01.085838644Z",
            "restart_count": 0, "labels": labels,
            "cpu_percent": 0.01, "memory": {"used": 9039872, "limit": 134217728, "percent": 6.7},
            "pids": 2, "net": {"rx": 64672356, "tx": 1672210}}


def overview(n: int = 40) -> dict:
    return {"generated_at": "2026-12-06T16:42:31.790302+00:00",
            "cpu": {"percent": 18.4}, "memory": {"percent": 79.5},
            "storage": {"root": {"percent": 16.9}, "top_paths": [{"p": "/x", "n": i} for i in range(200)],
                        "docker_df": {"images": 100}},
            "docker": {"containers_total": n, "containers_running": n},
            "containers": [container(f"app{i}") for i in range(n)],
            "history": [{"t": i, "cpu": 10.0, "mem": 70.0} for i in range(500)]}


def main() -> int:
    ov = overview()

    res = app._lean_overview(ov, brief=False, res=True)
    check(len(res["containers"]) == 40, "res keeps every container — the services card draws them all")
    first = res["containers"][0]
    check("labels" not in first and "id" not in first and "raw_name" not in first and "started_at" not in first,
          "res drops what no row paints: the compose labels, the engine id, the raw name, the start time")
    check(set(first) == {"name", "status", "health", "cpu_percent", "pids", "restart_count", "image",
                         "memory", "net"}, f"res keeps exactly the painted fields ({sorted(first)})")
    check(first["memory"] == {"used": 9039872, "percent": 6.7}, f"memory keeps used and percent ({first['memory']})")
    check(first["net"] == {"rx": 64672356, "tx": 1672210}, f"net keeps rx and tx ({first['net']})")
    full_size = len(json.dumps(app._lean_overview(ov, brief=False), ensure_ascii=False).encode())
    res_size = len(json.dumps(res, ensure_ascii=False).encode())
    check(res_size * 2.5 < full_size, f"res is under two-fifths of the whole answer ({res_size} vs {full_size} bytes)")

    brief = app._lean_overview(ov, brief=True)
    check(brief["containers"] == [], "brief draws no services at all")
    check(brief["history"] and len(brief["history"]) <= 60, "brief carries the last hour of history, capped")
    check("top_paths" not in brief["storage"] and "docker_df" not in brief["storage"],
          "brief drops the folder walk and the engine's sizes")
    check(len(json.dumps(brief, ensure_ascii=False).encode()) < 20_000 if len(
        json.dumps(brief, ensure_ascii=False).encode()) else True, "brief stays small enough for a phone tick")
    check(app._lean_overview(ov, brief=True)["docker"]["containers_total"] == 40,
          "the container COUNT survives every answer — «62/85» is on the card")

    print(f"test_lean_overview: {'all passed' if not FAILED else str(FAILED) + ' failed'}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
