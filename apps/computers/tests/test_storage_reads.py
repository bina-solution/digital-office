#!/usr/bin/env python3
"""test_storage_reads — another computer's storage index crosses the door as reads only (DGO-4073), and an app's
volume is still the app's after the data move took its store to a folder (DGO-4071).

machine's storage index (`api/storage/index`, `api/storage/history`, one node by its id) is read here the way the
resource view is: through herd's ALLOW. The node's id is the last part of the path, so it must BE an id — twelve
hex digits, written back as checked — or the read is refused, the same rule an address follows for the network view.
And a volume an app moved out of (`data.moved_from`, DGO-2019 — 45 apps say one) read as nobody's: on the HP,
supabase's 32 GB volume and Plane's old MinIO were «unknown» (2026-12-23).

Needs PyYAML (herd_map imports it). Run: python3 tests/test_storage_reads.py   (from apps/computers)
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tools"))

import herd  # noqa: E402
import herd_map as hm  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


print("── the storage index is read through the door, and only read")
check(herd.allowed("machine", "api/storage/index") == "api/storage/index", "the index")
check(herd.allowed("machine", "api/storage/history") == "api/storage/history", "its history")
check(herd.allowed("machine", "api/storage/node/0123456789ab") == "api/storage/node/0123456789ab", "one node by its id")
for bad in ("api/storage/node/0123456789aB", "api/storage/node/0123456789a", "api/storage/node/0123456789abc",
            "api/storage/node/..%2f..%2fapi", "api/storage/node/", "api/storage/node/0123456789ab/x",
            "api/storage/plan", "api/storage/apply", "api/storage/scan"):
    check(herd.allowed("machine", bad) == "", f"refused: {bad}")
check(herd.allowed("security", "api/storage/node/0123456789ab") == "", "a node id is machine's, not security's")
check("nodes" in herd.QUERY_KEYS, "the index's `nodes` word crosses")

print("── the network view's one address is checked as before")
check(herd.allowed("security", "api/inbound/10.0.0.1") == "api/inbound/10.0.0.1", "an address")
check(herd.allowed("security", "api/outbound/2001:db8::1") == "api/outbound/2001:db8::1", "an IPv6 address")
check(herd.allowed("security", "api/inbound/fe80::1%eth0") == "", "an IPv6 zone is refused")
check(herd.allowed("security", "api/inbound/not-an-ip") == "", "a name that is not an address is refused")
check(herd.allowed("machine", "api/inbound/10.0.0.1") == "", "machine gives no address reads")

print("── a volume an app moved out of is still the app's")
with tempfile.TemporaryDirectory() as t:
    app = Path(t, "apps", "supabase")
    app.mkdir(parents=True)
    (app / "app.json").write_text(json.dumps({"id": "supabase", "data": {
        "volumes": [], "paths": ["data/supabase/storage"],
        "moved_from": {"data/supabase/storage": "supabase_storage_data"}}}))
    (app / "docker-compose.yml").write_text("services:\n  storage:\n    image: x\n")
    apps, svc2app, vol2app = hm.manifests(Path(t))
    namer = hm.Namer(apps, svc2app, vol2app, {}, {})
    got = namer.volume({"name": "mydgo_supabase_storage_data", "key": "supabase_storage_data", "project": "mydgo"})
    check(got == "supabase", f"mydgo_supabase_storage_data → {got!r}")

print()
print("all passed" if not FAIL else f"{len(FAIL)} FAILED")
sys.exit(1 if FAIL else 0)
