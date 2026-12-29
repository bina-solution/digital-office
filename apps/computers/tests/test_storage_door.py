#!/usr/bin/env python3
"""test_storage_door — the storage cleanup through the link: the one write a linked office may make here besides running
on the shared machine (DGO-4073; dgo-security.md §3.11).

Two doors, both on this app:
- `POST /api/hosts/<where>/machine/storage/apply` — the screen's: here (`local`, to this computer's machine) or on a
  computer of the herd (through the link, to THAT office's computers). An identified caller of this office only; a
  request that came through a door never goes on to a third office.
- `POST /api/storage/apply` — the link's: a door caller whose signature verified and whom the door called the herd's,
  else refused; machine is then called with that office and user, `via: link`.

The app runs for real (uvicorn on loopback); who is asking, the machine and the link are fakes that record.
Run: python3 tests/test_storage_door.py   (from apps/computers, in its image)
"""
from __future__ import annotations

import logging
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("COMPUTERS_DATA", tempfile.mkdtemp(prefix="computers-test-"))

import requests  # noqa: E402
import uvicorn  # noqa: E402

import app  # noqa: E402
import caller as callermod  # noqa: E402
import link_identity as linkid  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


# ── identify marks a verified signature, and only that ──────────────────────────────────────────────────────────────
print("── identify: a door caller is `signed` only when its signature verified")
now = int(time.time())
pol = callermod.Policy(door_addrs={"10.9.0.2"}, share_to={"macbook", "examplen"},
                       secret_of=lambda o: {"macbook": "pair-secret", "examplen": ""}.get(o, ""))
claim = f"v1 macbook owner {now} {linkid.signature('pair-secret', 'macbook', 'owner', now)}"
c = callermod.identify(callermod.Facts(client="10.9.0.2", office="macbook", claim=claim), pol)
check(c.ok and c.way == "door" and c.signed and c.who == "office:macbook/owner", f"a signed door caller ({c})")
c = callermod.identify(callermod.Facts(client="10.9.0.2", office="examplen", user="owner"), pol)
check(c.ok and c.way == "door" and not c.signed, f"a pair with no secret: a door caller, NOT signed ({c})")
c = callermod.identify(callermod.Facts(client="10.9.0.7", office="macbook", claim=claim), pol)
check(not c.ok, "not from the door's address: no caller at all")
D = callermod.Caller(True, "door", "office:macbook/owner", signed=True)
check(callermod.door_may_clean("POST", "/api/storage/apply", D, True) == "", "signed + the herd's: may clean")
check(callermod.door_may_clean("POST", "/api/storage/apply", D, False) != "", "not the herd's: refused")
check(callermod.door_may_clean("POST", "/api/storage/apply",
                               callermod.Caller(True, "door", "office:examplen/owner"), True) != "", "unsigned: refused")
check(callermod.door_may_clean("POST", "/api/cleanup/x", D, True) != "", "another path: refused")
check(callermod.door_may_clean("GET", "/api/storage/apply", D, True) != "", "another method: refused")
check(callermod.door_may_clean("POST", "/api/storage/apply", callermod.Caller(True, "sso", "user:o"), True) != "",
      "the screen's own caller does not use the link's door")

# ── the app, with fakes ─────────────────────────────────────────────────────────────────────────────────────────────
CALLERS = {
    "signed-herd": callermod.Caller(True, "door", "office:macbook/owner", signed=True),
    "unsigned": callermod.Caller(True, "door", "office:examplen/owner", note="unsigned door: …"),
    "sso": callermod.Caller(True, "sso", "user:owner"),
    "unknown": callermod.Caller(False, "none", "172.18.0.9", "לא ידוע מי מבקש"),
}
app.identify_request = lambda request: CALLERS[request.headers.get("x-test-caller") or "unknown"]
MACHINE: list = []
LINK: list = []


def fake_machine(nodes, by):
    MACHINE.append((list(nodes), dict(by)))
    return app.JSONResponse({"started": True, "items": len(nodes)}, status_code=202)


app._machine_apply = fake_machine
OFFICE_APP = {"office": "macbook", "label": "MacBook", "base": "http://computers.macbook:1", "host": "computers.macbook"}
app.remote.apps = lambda *a, **k: [OFFICE_APP]
app.remote.fetch = lambda a, method, path, body=None, timeout=10.0: (LINK.append((a["office"], method, path, body))
                                                                       or (202, {"started": True}))
app.AUTH_MODE = "warn"                    # the mode that lets an unknown caller through the middleware: refused anyway


class _Keep(logging.Handler):
    lines: list[str] = []

    def emit(self, rec):
        _Keep.lines.append(rec.getMessage())


logging.getLogger().addHandler(_Keep())
logging.getLogger().setLevel(logging.INFO)

sock = socket.socket()
sock.bind(("127.0.0.1", 0))
PORT = sock.getsockname()[1]
sock.close()
server = uvicorn.Server(uvicorn.Config(app.app, host="127.0.0.1", port=PORT, log_level="warning", lifespan="off"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(100):
    if server.started:
        break
    time.sleep(0.05)
B = f"http://127.0.0.1:{PORT}"
IDS = ["0123456789ab", "ba9876543210"]


def post(path, who, body=None, herd=True):
    h = {"x-test-caller": who}
    if herd:
        h[linkid.HERD_HEADER] = "1"
    return requests.post(B + path, json={"nodes": IDS} if body is None else body, headers=h, timeout=10)


print("── the link's door: /api/storage/apply")
r = post("/api/storage/apply", "signed-herd")
check(r.status_code == 202 and MACHINE[-1:] == [(IDS, {"office": "macbook", "user": "owner", "verified": "true",
                                                      "via": "link"})],
      f"signed + the herd's: machine is asked, as that office and user via the link ({r.status_code} {MACHINE[-1:]})")
check(any("STORAGE APPLY via link by office:macbook/owner" in x for x in _Keep.lines), "…and it is logged here")
n = len(MACHINE)
for who, herd, what in (("unsigned", True, "a pair with no secret"), ("signed-herd", False, "not the herd's"),
                        ("sso", True, "the screen's caller"), ("unknown", True, "an unknown caller, in warn")):
    r = post("/api/storage/apply", who, herd=herd)
    check(r.status_code == 403 and len(MACHINE) == n, f"{what}: 403, machine not asked ({r.status_code})")
r = post("/api/storage/apply", "signed-herd", body={"nodes": ["../../etc"]})
check(r.status_code == 400 and len(MACHINE) == n, f"a node that is not an id: 400 ({r.status_code})")
r = post("/api/storage/apply", "signed-herd", body={"nodes": ["0123456789ab"] * 501})
check(r.status_code == 400 and len(MACHINE) == n, f"past 500 nodes: 400, never cut ({r.status_code})")
r = post("/api/hosts/local/machine/cleanup/build_cache", "signed-herd")
check(r.status_code == 403 and len(MACHINE) == n, f"a door caller still cannot reach the other cleanup ({r.status_code})")

print("── the screen's door: /api/hosts/<where>/machine/storage/apply")
r = post("/api/hosts/local/machine/storage/apply", "sso")
check(r.status_code == 202 and MACHINE[-1] == (IDS, {"user": "user:owner", "via": "local"}),
      f"here: this computer's machine, with who asked ({r.status_code} {MACHINE[-1]})")
r = post("/api/hosts/macbook/machine/storage/apply", "sso")
check(r.status_code == 202 and LINK[-1:] == [("macbook", "POST", "/api/storage/apply", {"nodes": IDS})],
      f"on the herd's computer: through the link to ITS computers, node ids only ({r.status_code} {LINK[-1:]})")
check(any("STORAGE APPLY on macbook asked by user:owner" in x for x in _Keep.lines), "…and who asked is logged here")
m, k = len(MACHINE), len(LINK)
r = post("/api/hosts/macbook/machine/storage/apply", "signed-herd")
check(r.status_code == 403 and len(LINK) == k, f"a request that came through a door does not go on ({r.status_code})")
r = post("/api/hosts/local/machine/storage/apply", "unknown")
check(r.status_code == 403 and len(MACHINE) == m, f"an unknown caller, in warn: 403 ({r.status_code})")
r = post("/api/hosts/nosuch/machine/storage/apply", "sso")
check(r.status_code == 404 and len(LINK) == k, f"an office that is not linked: 404 ({r.status_code})")
r = post("/api/hosts/Bad_Office/machine/storage/apply", "sso")
check(r.status_code == 400 and len(LINK) == k, f"a name that is no office id: 400 ({r.status_code})")

server.should_exit = True
print()
print("all passed" if not FAIL else f"{len(FAIL)} FAILED")
sys.exit(1 if FAIL else 0)
