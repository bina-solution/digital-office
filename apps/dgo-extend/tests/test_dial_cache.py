#!/usr/bin/env python3
"""test_dial_cache — the plane asks the HOST for a peer's address at most once per name per DIAL_HOST_TTL (DGO-3095).

`converge._dial_address` resolves a peer's name in the container first and, when the container cannot, asks the host
(`getent` through the computers app: one root SSH sign-in). The plane's builder (`app._dial_endpoint`) runs every
PROJECTION_SECONDS for every linked peer, so on the HP, after the 2026-12-08 boot left the containers without outside
DNS, it signed in to the host ~800 times an hour for 32 hours. Held here, with the host and the resolver stubbed:
a timer's caller (`host_ttl`) asks the host once per name and reuses its address until it is older than the TTL, and a
failure for a minute only (the second reading: a channel down for a moment must not hide its recovery for the TTL);
a value of the TTL's env that is no number is the default; a step a person started (`host_ttl` 0) always asks afresh; the container's own resolver is asked every
time and, when it answers, the host never is; and the plane's builder passes its TTL.

Run: python3 apps/dgo-extend/tests/test_dial_cache.py  (inside the app's image, or with its deps)
"""
from __future__ import annotations

import re
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import converge  # noqa: E402

FAIL: list[str] = []


def check(cond: bool, what: str) -> None:
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


class Host:
    """The computers app's exec on the local machine: counts the asks, answers what it is told."""

    def __init__(self) -> None:
        self.asks, self.answer, self.broken = 0, "203.0.113.7\n", False

    def must(self, machine, command, timeout=120, what="", stdin=None):  # noqa: ARG002 — converge.must's shape
        self.asks += 1
        if self.broken:
            raise converge.StepFailed("שירות המחשבים לא ענה", "", "")
        return self.answer


def main() -> int:
    """The stubs below replace converge.must, time.monotonic and socket.gethostbyname for the process: put back after."""
    saved = converge.must, converge.time.monotonic, converge.socket.gethostbyname
    try:
        return _run()
    finally:
        converge.must, converge.time.monotonic, converge.socket.gethostbyname = saved


def _run() -> int:
    host, clock = Host(), [1000.0]
    converge.must = host.must
    converge.time.monotonic = lambda: clock[0]

    def no_dns(name):
        raise socket.gaierror(-3, "Temporary failure in name resolution")
    converge.socket.gethostbyname = no_dns

    def dial(name: str, ttl: float = 900):
        try:
            return converge._dial_address(name, host_ttl=ttl)
        except converge.StepFailed:
            return "FAILED"

    converge._HOST_ANSWERS.clear()
    got = [dial("link.example.org") for _ in range(5)]
    check(got == ["203.0.113.7"] * 5 and host.asks == 1,
          f"a timer's caller asks the host ONCE for five passes (asks={host.asks}, got={got[0]})")
    dial("console.example.org")
    check(host.asks == 2, "…once per name: a second peer is its own ask")
    clock[0] += 899
    dial("link.example.org")
    check(host.asks == 2, "…the answer is reused until it is older than the TTL")
    clock[0] += 2
    dial("link.example.org")
    check(host.asks == 3, "…and asked again once it is")

    converge._HOST_ANSWERS.clear()
    host.asks, host.answer = 0, ""
    got = [dial("gone.example.org") for _ in range(4)]
    check(got == ["FAILED"] * 4 and host.asks == 1, f"a name the host cannot resolve either: asked once, failed four "
                                                    f"times (asks={host.asks})")
    host.answer = "203.0.113.8\n"
    clock[0] += 59
    check(dial("gone.example.org") == "FAILED" and host.asks == 1, "…the failure is kept for a minute")
    clock[0] += 2
    check(dial("gone.example.org") == "203.0.113.8" and host.asks == 2,
          "…and not the TTL: a host that resolves it again is asked within a minute, and its address is used")

    converge._HOST_ANSWERS.clear()
    host.asks, host.answer, host.broken = 0, "203.0.113.7\n", True
    got = [dial("link.example.org") for _ in range(4)]
    check(got == ["FAILED"] * 4 and host.asks == 1, f"the computers app itself failing: asked once, not every pass "
                                                    f"(asks={host.asks})")
    host.broken = False
    clock[0] += 61
    check(dial("link.example.org") == "203.0.113.7" and host.asks == 2,
          "…and asked again a minute later: a channel down for a moment does not read «cannot resolve» for the TTL")

    converge._HOST_ANSWERS.clear()
    host.asks, host.broken = 0, False
    for _ in range(3):
        dial("link.example.org", ttl=0)
    check(host.asks == 3, f"a step a person started (host_ttl 0) asks the host every time (asks={host.asks})")
    check(converge._dial_address.__defaults__ == (0,), "…and 0 is the default: converge's own steps are unchanged")

    converge._HOST_ANSWERS.clear()
    host.asks = 0
    converge.socket.gethostbyname = lambda name: "198.51.100.9"
    got = [dial("link.example.org") for _ in range(3)]
    check(got == ["198.51.100.9"] * 3 and host.asks == 0,
          "the container resolving the name: its answer, every time, and the host never asked")
    check(dial("192.0.2.4:51820") == "192.0.2.4", "an address is its own answer")

    src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    body = re.search(r"^def _dial_endpoint\(.*?^(?=\S)", src, re.M | re.S)
    check(bool(body) and "host_ttl=DIAL_HOST_TTL" in body.group(0),
          "app._dial_endpoint (the plane, every PROJECTION_SECONDS) passes its TTL")
    fn = re.search(r"^def _dial_host_ttl\(.*?^(?=\S)", src, re.M | re.S)
    check(bool(fn) and bool(re.search(r"^DIAL_HOST_TTL = _dial_host_ttl\(\)$", src, re.M)),
          "app.DIAL_HOST_TTL is read by _dial_host_ttl()")
    if fn:                                  # the function itself, run on its own: app.py needs the whole image to import
        import os
        space: dict = {"os": os}
        exec(compile(fn.group(0), "app.py:_dial_host_ttl", "exec"), space)
        got = {}
        for value in (None, "", "abc", "15m", "-5", "120"):
            if value is None:
                os.environ.pop("DGO_EXTEND_DIAL_HOST_TTL_S", None)
            else:
                os.environ["DGO_EXTEND_DIAL_HOST_TTL_S"] = value
            got[value] = space["_dial_host_ttl"]()
        os.environ.pop("DGO_EXTEND_DIAL_HOST_TTL_S", None)
        check(300 <= got[None] <= 3600 and got[""] == got[None], f"…of 5 to 60 minutes by default ({got[None]:.0f} s)")
        check(got["abc"] == got["15m"] == got[None], "…a value that is no number is the default, not a plane that "
                                                     "cannot start")
        check(got["-5"] == 0.0 and got["120"] == 120.0, "…a negative value is 0 (no keeping), a number is itself")

    print(f"\n{'FAIL' if FAIL else 'PASS'}: test_dial_cache.py — {len(FAIL)} failing")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
