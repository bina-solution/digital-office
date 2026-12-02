#!/usr/bin/env python3
"""test_history.py — the machine's month of minutes (history.py, DGO-2227): written a line a minute, read back as a
week, the eight largest containers named by their cgroup's CPU, and a day older than the kept days removed.

    python3 platform-base/machine/test_history.py      (stdlib only)
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import history  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


root = Path(tempfile.mkdtemp(prefix="machine-history-"))
host = root / "host"
out = root / "power"
cg = host / "sys/fs/cgroup/system.slice"


def usage(cid, usec):
    d = cg / f"docker-{cid}.scope"
    d.mkdir(parents=True, exist_ok=True)
    (d / "cpu.stat").write_text(f"usage_usec {usec}\nuser_usec 1\nsystem_usec 1\n", encoding="ascii")


rec = history.Recorder(out, host)
names = {"aaa": "browser42-browser-hp", "bbb": "plane-db-hp", "ccc": "redis-hp"}
t0 = 1_764_000_000.0
for cid in names:
    usage(cid, 1_000_000)
first = rec.containers_cpu(names, t0)
check(first == [], "the first minute only sets each container's base")
usage("aaa", 1_000_000 + 90_000_000)      # 90 s of CPU in 60 s = 1.5 cores
usage("bbb", 1_000_000 + 6_000_000)       # 0.1 core
top = rec.containers_cpu(names, t0 + 60)
check(top[0] == ["browser42-browser-hp", 1.5] and top[1] == ["plane-db-hp", 0.1] and top[2][1] == 0.0,
      f"each minute: the cores each one used, largest first ({top})")
check(history.cgroup_usage_usec(host, "zzz") is None, "a container with no cgroup file is skipped")

for i in range(120):                       # two hours, one line a minute
    rec.write({"load15": 14.0 if i < 30 else 2.0, "cores": 6, "cpu": 50.0, "mem": 70.0, "swap_gb": 4.0,
               "top": [["browser42-browser-hp", 1.5], ["plane-db-hp", 0.1]]}, t0 + i * 60)
w = history.week(out, 7, now=t0 + 120 * 60)
check(w["minutes"] == 120 and w["top"][0] == {"name": "browser42-browser-hp", "core_hours": 3.0},
      f"a week read back: 120 minutes, browser42 3.0 core-hours ({w['top'][:1]})")
check(w["hot_minutes"] == 30, f"the minutes the load stood over 2x the cores ({w['hot_minutes']})")
check(len(w["per_hour"]) in (2, 3) and all("load15" in h for h in w["per_hour"]), "per hour: load, CPU, memory, swap")

old = out / "history" / "2000-01-01.jsonl"
old.write_text('{"t": 900000324}\n', encoding="utf-8")
rec.pruned_day = ""
rec.write({"load15": 1.0}, t0 + 200 * 60)
check(not old.exists(), "a day older than the kept days is removed when a new day is written")

print(f"\n{'FAILED ' + str(len(FAIL)) if FAIL else 'all passed'}")
sys.exit(1 if FAIL else 0)
