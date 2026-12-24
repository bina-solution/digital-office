#!/usr/bin/env python3
"""test_c_drive_api.py — machine serves C: as Windows measured it (DGO-4072): the overview's storage carries the account's
totals, /api/storage its rows too, and `_host_facts` keeps its shape with the vhdx's three facts added. A fake
data/power (host.json + disk-survey.json in a temporary folder); no docker, no Windows.
    python3 platform-base/machine/test_c_drive_api.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []
GB = 10 ** 9
VHDX = "C:\\Users\\user\\AppData\\Local\\Packages\\CanonicalGroupLimited.Ubuntu_79rhkp1fndgsc\\LocalState\\ext4.vhdx"


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


now = int(time.time())
host = {"updated_at": now - 60, "os": "windows", "mem_total": 16805117952, "mem_free": 1060581376,
        "c_free": 16 * GB, "c_total": 510 * GB, "vhdx_path": VHDX, "vhdx_size": 269 * GB, "vhdx_sparse": True,
        "vhdx_on_disk": 219 * GB, "recycle_bin": 0, "recycle_bin_items": 0, "survey_state": "done"}
survey = {"updated_at": now - 3600, "seconds": 3486, "items": [
    {"path": "C:\\Users", "bytes": 280 * GB}, {"path": "C:\\Users\\user\\AppData", "bytes": 275 * GB},
    {"path": "C:\\Users\\user\\AppData\\Local\\Packages", "bytes": 270 * GB},
    {"path": VHDX, "bytes": 269 * GB, "file": True}, {"path": "C:\\Windows", "bytes": 41 * GB},
    {"path": "C:\\pagefile.sys", "bytes": 4 * GB, "file": True}]}

with tempfile.TemporaryDirectory() as t:
    power = Path(t)
    (power / "host.json").write_text(json.dumps(host))
    (power / "disk-survey.json").write_text(json.dumps(survey))
    app.POWER_DIR = power
    app.HOST_ROOT = power           # the guest's disk measured on the temporary folder (no host root in a test)

    hf = app._host_facts()
    check(hf["c_free"] == 16 * GB and hf["mem_free"] == 1060581376 and hf["age_s"] >= 60 and "short" in hf,
          "_host_facts: its old figures, as before")
    check(hf["vhdx_size"] == 269 * GB and hf["vhdx_on_disk"] == 219 * GB and hf["vhdx_sparse"] is True,
          "_host_facts: the vhdx's length, what it holds on C: and whether it is sparse, no longer dropped")

    st = app._storage_overview(measure=False)
    cd = st.get("c_drive") or {}
    check(cd.get("used") == 494 * GB and cd["measured"] + cd["unmeasured"] == cd["used"],
          "the overview's storage: C:'s used, accounted for")
    check(all("items" not in c for c in cd["categories"]), "the overview carries the totals, not the rows")
    off = {c["id"]: c["bytes"] for c in cd["categories"]}
    check(off["office_disk"] == 219 * GB and off["windows"] == 45 * GB,
          "the DGO's disk at what the vhdx holds (219, not its 269 length); Windows and its page file")
    check(app._lean({"storage": st, "containers": []})["storage"].get("c_drive") == cd,
          "the lean overview keeps the account (it drops only the docker sizes and the folder walk)")
    full = app.storage()["c_drive"]
    rows = {i["path"]: i["bytes"] for c in full["categories"] for i in c["items"]}
    check(rows.get(VHDX) == 219 * GB and rows.get("C:\\Users\\user\\AppData\\Local\\Packages") == 1 * GB,
          "/api/storage: each category's rows, the vhdx out of its folder")
    # the person's Windows profile in /api/storage only: never in vm_host, /api/power or an overview's account
    check("vhdx_path" not in hf and full["vhdx"].get("vhdx_path") == VHDX and "vhdx_path" not in cd["vhdx"],
          "the vhdx's path: at the storage door, not in _host_facts nor the overview")

    (power / "host.json").write_text(json.dumps({**host, "updated_at": now - 3600}))
    check(app._storage_overview(measure=False).get("c_drive") is None, "a stale host fact: no account of C:")

print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
