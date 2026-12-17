#!/usr/bin/env python3
"""test_link_secret_held — a link's secret is read once and held until the vault's list says it changed (DGO-3549).

The vault's instance list carries `updated_at` (when each secret last changed) and reading the list is no grant.
The door that signs a link's identity (`link-proxy.py`, in dgo-net) re-read every link's secret each minute, and
the projection (`links.token`) every link's tokens on every pass: 77 + ~115 of the HP's 411 grants in an hour on
2026-12-16, for secrets that had not changed. Both now ask the list (at most once a minute) and read a secret
only when its row's `updated_at` moved. A re-paired link is read again within that minute; a vault whose list has
no `updated_at` is read as before; a row the list does not show is asked for as before; links.py's own writes
forget what they touch. The vault is stood in for; no network.

    python3 apps/dgo-extend/tests/test_link_secret_held.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import types
import urllib.error
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


class Vault:
    """dgo_link rows with their tokens; counts what the release gate counts (secret reads) apart from list reads."""

    def __init__(self, stamped=True):
        self.rows = {"dgo_link-vps1": {"token": "t1", "updated_at": 100, "hint": "hp-laptop<->vps1"}}
        self.stamped, self.secret_reads, self.list_reads = stamped, 0, 0

    def listing(self):
        self.list_reads += 1
        return {"instances": [{"id": i, "protocol": "dgo_link", "account_hint": r["hint"],
                               **({"updated_at": r["updated_at"]} if self.stamped else {})}
                              for i, r in self.rows.items()]}

    def secret(self, iid):
        if iid not in self.rows:
            return None
        self.secret_reads += 1
        return {"secret": {"token": self.rows[iid]["token"]}}

    def repair(self, iid, token, at):
        self.rows[iid].update(token=token, updated_at=at)


# ── link-proxy.py: the door that signs (dgo-net) ──────────────────────────────────────────────────
def load_door(vault, clock):
    spec = importlib.util.spec_from_file_location("dgo_door_held", APP / "link-proxy.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def urlopen(url, timeout=None):
        if url.endswith("/api/instances?protocol=dgo_link"):
            return io.BytesIO(json.dumps(vault.listing()).encode())
        body = vault.secret(url.rsplit("/", 2)[-2])
        if body is None:
            raise urllib.error.URLError("404")
        return io.BytesIO(json.dumps(body).encode())

    m.urllib = types.SimpleNamespace(request=types.SimpleNamespace(urlopen=urlopen), error=urllib.error)
    m.time = types.SimpleNamespace(time=lambda: clock[0])
    m.log = lambda *a: None
    return m


clock = [1_000_000.0]
v = Vault()
door = load_door(v, clock)
check(door.link_secret("vps1") == "t1" and v.secret_reads == 1, "the door reads a link's secret once")
for _ in range(60):                                           # an hour of requests, the list asked once a minute
    clock[0] += door.SIG_TTL
    door.link_secret("vps1")
check(v.secret_reads == 1 and 55 <= v.list_reads <= 62,
      f"an hour of signing reads it no more ({v.list_reads} list reads, no grant)")
v.repair("dgo_link-vps1", "t2", 200)                          # re-paired
check(door.link_secret("vps1") == "t1", "…within the minute the held secret still signs")
clock[0] += door.SIG_TTL
check(door.link_secret("vps1") == "t2" and v.secret_reads == 2, "a re-paired link signs with its new secret a minute later")

old = Vault(stamped=False)
clock2 = [1_000_000.0]
door_old = load_door(old, clock2)
for _ in range(5):
    door_old.link_secret("vps1")
    clock2[0] += door_old.SIG_TTL
check(old.secret_reads == 5, "a vault whose list has no updated_at is read each SIG_TTL, as before")

# ── links.py: the projection's tokens (dgo-extend) ────────────────────────────────────────────────
import links  # noqa: E402

lv = Vault()
lclock = [2_000_000.0]
links.time = types.SimpleNamespace(time=lambda: lclock[0])
DOWN = {"list": False, "put": False}
DURING = []                                                   # run while a secret read is in flight
DURING_LIST = []                                              # run while a list read is in flight


def fake_send(req, timeout):
    """The network half of links._call: `_call` itself (and the forget on every write) is the module's own."""
    method, path = req.get_method(), req.full_url[len(links.CONNECTIONS_URL):]
    body = json.loads(req.data) if req.data else None
    if method == "GET" and path == "/api/instances?protocol=dgo_link":
        if DOWN["list"]:
            raise links.LinkError("vault down", 0)
        listed = lv.listing()
        for hook in DURING_LIST:
            hook()
        return listed
    iid = path.split("/api/instances/", 1)[1].split("/", 1)[0] if "/api/instances/" in path else ""
    if method == "GET" and path.endswith("/secret"):
        got = lv.secret(iid)
        for hook in DURING:
            hook()
        if got is None:
            raise links.LinkError("no such row", 404)
        return got
    if method == "PUT" and path.endswith("/secret"):
        lv.rows[iid]["token"] = (body or {}).get("secret", {}).get("token", "")
        lv.rows[iid]["updated_at"] += 1
        if DOWN["put"]:
            raise links.LinkError("the answer did not come back", 0)
        return {"ok": True}
    if method == "DELETE":
        lv.rows.pop(iid, None)
        return {"ok": True}
    if method == "POST" and path == "/api/instances":
        lv.rows[body["id"]] = {"token": body["secret"]["token"], "updated_at": 1, "hint": body.get("account_hint", "")}
        return {"ok": True}
    return {"ok": True}


links._send = fake_send
for _ in range(20):
    links.token("dgo_link-vps1")
check(lv.secret_reads == 1 and lv.list_reads == 1, "twenty projection passes in a minute: one list read, one secret read")
lclock[0] += links.LIST_TTL * 30
for _ in range(10):
    links.token("dgo_link-vps1")
check(lv.secret_reads == 1, "half an hour later, the secret unchanged: still not read again")
lv.repair("dgo_link-vps1", "t9", 999)
lclock[0] += links.LIST_TTL
check(links.token("dgo_link-vps1") == "t9" and lv.secret_reads == 2, "a secret changed in the vault is read again")
links.put({"id": "dgo_link-vps1", "secret": {"token": "t10"}})
check(links.token("dgo_link-vps1") == "t10", "this module's own write is read back at once, not the held one")
# the second reader's 1: the pairing API unpairs and re-pairs through links._call directly — the same minute
links._call("DELETE", "/api/instances/dgo_link-vps1")
try:
    links.token("dgo_link-vps1")
    check(False, "an unpair through _call is seen at once: the deleted token is never answered")
except links.LinkError as e:
    check(e.status == 404, "an unpair through _call is seen at once: the deleted token is never answered")
links._call("POST", "/api/instances", {"id": "dgo_link-vps1", "account_hint": "hp-laptop<->vps1",
                                       "secret": {"token": "NEW"}})
check(links.token("dgo_link-vps1") == "NEW", "…and a re-pair: the new token at once, the old never again")
DOWN["put"] = True
try:
    links._call("PUT", "/api/instances/dgo_link-vps1/secret", {"secret": {"token": "LANDED"}})
except links.LinkError:
    pass
DOWN["put"] = False
check(links.token("dgo_link-vps1") == "LANDED", "a write whose answer failed may have landed: the held token is dropped")
reads = lv.secret_reads
links.token("dgo_link-vps1")
links.pair_tokens("hp-laptop", "vps1", fresh=True)
check(lv.secret_reads == reads + 1, "fresh=True (a check that authorizes) reads the vault, whatever is held")
# the second reader's 4: a read in flight that a write overtakes is not kept
links._forget_held()
DURING.append(lambda: links._call("PUT", "/api/instances/dgo_link-vps1/secret", {"secret": {"token": "AFTER"}}))
links.token("dgo_link-vps1")
DURING.clear()
check(links.token("dgo_link-vps1") == "AFTER", "a read a write overtook is not kept: the next asks again")
# the second reader's third pass: the guard itself — a LIST answer a write overtook is not kept as fresh
links._forget_held()
DURING_LIST.append(lambda: links._call("PUT", "/api/instances/dgo_link-vps1/secret", {"secret": {"token": "AFTER2"}}))
links.token("dgo_link-vps1")
DURING_LIST.clear()
lists = lv.list_reads
check(links.token("dgo_link-vps1") == "AFTER2" and lv.list_reads == lists + 1,
      "a list answer a write overtook is not kept: the next lookup asks the list again")
try:
    links.token("dgo_link-nowhere")
    check(False, "a row the vault does not hold is asked for, and refused, as before")
except links.LinkError as e:
    check(e.status == 404, "a row the vault does not hold is asked for, and refused, as before")
DOWN["list"] = True
links._forget_held("dgo_link-vps1")
check(links.token("dgo_link-vps1") == lv.rows["dgo_link-vps1"]["token"],
      "a list that fails: the token is read as before, not refused")
DOWN["list"] = False

print(f"\n{'FAILED: ' + str(len(FAIL)) if FAIL else 'ALL PASS'}")
sys.exit(1 if FAIL else 0)
