#!/usr/bin/env python3
"""test_record_host_free.py — the minute record carries the HOST's free memory beside the VM's (DGO-3095, S1).
On 2026-12-09 the record's «mem» (the VM's) said 65 % while Windows had 378 MB free — the band the VM froze in on
12-07 — and nothing kept per minute could show it. Now each line has host_free_mb while the host's fact is fresh, and
None when there is none (a Mac's engine, a server, a keepalive that stopped). A fake host; no docker.
    python3 platform-base/machine/test_record_host_free.py      (inside the machine image: it imports the app)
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


class Rec:
    """The month's recorder: keeps what it was asked to write."""
    def __init__(self):
        self.lines = []

    def containers_cpu(self, names, now):
        return []

    def write(self, sample, now=None):
        self.lines.append(sample)


def minute(facts):
    rec = Rec()
    app._rec.update({"recorder": rec, "names_at": time.time(), "names": {}})
    app._host_facts = lambda: facts
    app._read_text = lambda p: "1.00 0.50 0.40 1/1 1\n"
    app._mem_info = lambda: {"percent": 65.0, "swap_used": 0}
    app._disk_usage = lambda root: {"percent": 18.0}
    app.desk.pkg_temp_c = lambda root: None
    app._record_minute()
    return rec.lines[-1]


line = minute({"os": "windows", "mem_total": 16026 << 20, "mem_free": 378 << 20, "age_s": 60, "short": True})
check(line.get("host_free_mb") == 378, f"a fresh host fact: the minute says Windows had 378 MB free (got {line.get('host_free_mb')})")
check(line.get("mem") == 65.0, "…beside the VM's own figure, unchanged")
line = minute(None)
check("host_free_mb" in line and line["host_free_mb"] is None, "no fresh fact: the field is there, and None — never an old number")
print(f"test_record_host_free: {len(FAIL)} failing")
sys.exit(1 if FAIL else 0)
