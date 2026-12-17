#!/usr/bin/env python3
"""test_connections_held — the engine holds an account's secret while the vault's list says it has not changed (DGO-3549).

The engine read its instance's secret on every op: 14 grants an hour at rest on the HP (2026-12-16) for a secret that
had not changed. The vault's list (no grant) carries `updated_at`; the engine's 30-second view of it already exists.
Now the secret is read again only when that moved; the engine's own write-back is read back at once; a vault whose
list has no `updated_at`, or that does not answer, is read as before. The vault is stood in for; no network.

    python3 test_connections_held.py        (in the engine's image, from apps/drive-local)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import connections_client as cc  # noqa: E402
import requests  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


VAULT = {"id": "drive_local-a", "secret": {"root": "/data/a"}, "updated_at": 100, "stamped": True, "down": False}
READS = {"secret": 0}


class Resp:
    def __init__(self, body, code=200):
        self._body, self.status_code, self.ok, self.content = body, code, code < 400, b"x"

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def fake_get(url, params=None, timeout=None):
    if VAULT["down"]:
        raise requests.ConnectionError("vault down")
    if url.endswith("/api/instances"):
        row = {"id": VAULT["id"], "protocol": "drive_local"}
        if VAULT["stamped"]:
            row["updated_at"] = VAULT["updated_at"]
        return Resp({"instances": [row]})
    READS["secret"] += 1
    return Resp({"protocol": "drive_local", "secret": dict(VAULT["secret"])})


def fake_put(url, json=None, timeout=None):
    VAULT["secret"].update((json or {}).get("secret") or {})
    VAULT["updated_at"] += 1
    return Resp({"ok": True})


cc.requests.get, cc.requests.put = fake_get, fake_put
clock = [1_000_000.0]
cc.time = type("T", (), {"time": staticmethod(lambda: clock[0])})
a = VAULT["id"]

for _ in range(20):
    got = cc.get_secret(a)
check(READS["secret"] == 1 and got["secret"]["root"] == "/data/a", "twenty ops read the secret once")
got["secret"]["root"] = "changed by a caller"
check(cc.get_secret(a)["secret"]["root"] == "/data/a", "a caller that changes its copy does not change the held one")
clock[0] += 3600
cc.get_secret(a)
check(READS["secret"] == 1, "an hour later, unchanged in the vault: still not read again")
VAULT["secret"]["root"], VAULT["updated_at"] = "/data/b", 200      # changed on the Secrets page
clock[0] += cc._INSTANCE_TTL + 1
check(cc.get_secret(a)["secret"]["root"] == "/data/b" and READS["secret"] == 2, "a secret changed in the vault is read again")
cc.update_secret(a, {"token": "t2"})
check(cc.get_secret(a)["secret"].get("token") == "t2" and READS["secret"] == 3, "the engine's own write-back is read back at once")
VAULT["stamped"] = False
cc.forget()
cc.get_secret(a)
cc.get_secret(a)
check(READS["secret"] == 5, "a vault whose list has no updated_at is read on every op, as before")
VAULT["stamped"], VAULT["down"] = True, True
cc.forget()
check(cc.get_secret(a) is None, "a vault that does not answer: None, as before")
VAULT["down"] = False

print(f"\n{'FAILED: ' + str(len(FAIL)) if FAIL else 'ALL PASS'}")
sys.exit(1 if FAIL else 0)
