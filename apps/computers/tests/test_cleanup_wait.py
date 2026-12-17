#!/usr/bin/env python3
"""The screen's cleanup waits past machine's own limit and under the edge's (DGO-2874).

At 300 s the screen said «שירות המכונה אינו זמין» while machine's prune ran on for up to 540 s. Read from the three
sources, so a change to any one of them is caught here. Standard library only.

Run: python3 apps/computers/tests/test_cleanup_wait.py
"""
import pathlib
import re
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
computers = (REPO / "apps/computers/app.py").read_text(encoding="utf-8")
machine = (REPO / "platform-base/machine/app.py").read_text(encoding="utf-8")
edge = (REPO / "platform-base/traefik/docker-compose.yml").read_text(encoding="utf-8")

m = re.search(r"^CLEANUP_WAIT_S = (\d+)$", computers, re.M)
wait = int(m.group(1)) if m else 0                  # no constant: the call waits a bare number, read below
calls = re.findall(r'requests\.post\(f"\{MACHINE_URL\}/api/cleanup/[^)]*timeout=([A-Z_0-9]+)\)', computers)
limit = int(re.search(r'MACHINE_CLEANUP_TIMEOUT_S"\) or "(\d+)"', machine).group(1))
door = int(re.search(r"websecure\.transport\.respondingTimeouts\.readTimeout=(\d+)s", edge).group(1))

ok = True
for cond, what in ((calls == ["CLEANUP_WAIT_S"], f"the cleanup call waits CLEANUP_WAIT_S ({calls})"),
                   (limit < wait, f"past machine's own limit: {limit} s < {wait} s"),
                   (wait < door, f"under the edge's: {wait} s < {door} s")):
    print(("PASS " if cond else "FAIL ") + what)
    ok = ok and cond
sys.exit(0 if ok else 1)
