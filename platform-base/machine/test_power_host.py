#!/usr/bin/env python3
"""test_power_host.py — /api/power carries the host's own memory fact (DGO-3095 S1). A job that must not starve the
machine under the VM (newsflow's scheduled pass) admits on it, as a build admits on data/power/host.json, and asks
this door because /api/overview wakes the collector. Fresh → the fact; stale or absent → None. A fake host; no docker.
    python3 platform-base/machine/test_power_host.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def power_with(doc):
    """/api/power's answer while host.json reads as `doc` (None: no file)."""
    real = app._power_read
    app._power_read = lambda name: doc if name == "host.json" else real(name)
    try:
        return app.power()
    finally:
        app._power_read = real


now = time.time()
fresh = power_with({"os": "windows", "mem_total": 16 << 30, "mem_free": 900 << 20, "updated_at": now - 30})
host = fresh.get("host") or {}
check(host.get("mem_free") == 900 << 20 and host.get("mem_total") == 16 << 30, "a fresh fact: its free and total bytes")
check(host.get("os") == "windows" and fresh.get("host_os") == "windows", "the host's OS, in the fact and as before")
check(host.get("short") is True, "900 MB of 16 GiB is short (under 1 GiB)")
check(power_with({"os": "windows", "mem_total": 16 << 30, "mem_free": 9 << 30, "updated_at": now - 3600})["host"]
      is None, "a fact an hour old is no fact")
none = power_with(None)
check(none["host"] is None and none["host_os"] == "", "no host.json: no fact, no OS")
for key in ("policy", "status", "agent", "heavy", "generated_at"):
    check(key in fresh, f"the answer still carries {key}")

print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
