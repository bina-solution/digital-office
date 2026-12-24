#!/usr/bin/env python3
"""test_windows_disk.py — the one reader of what Windows measured of C: (DGO-4072). Fake surveys and facts; no Windows,
no docker, standard library only:
    python3 platform-base/machine/test_windows_disk.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import windows_disk as w  # noqa: E402

FAIL: list[str] = []
GB = 10 ** 9
NOW = 1_800_000_000


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


VHDX = r"C:\Users\user\AppData\Local\Packages\Canonical.Ubuntu_x\LocalState\ext4.vhdx"
SWAP = r"C:\Users\user\AppData\Local\Temp\0D3C7DBE-AAAA\swap.vhdx"
SID = r"C:\$Recycle.Bin\S-1-5-21-1111111111-2222222222-3333333333-1001"


def facts(**kw):
    f = {"c_total": 500 * GB, "c_free": 20 * GB, "at": NOW - 60, "vhdx_path": VHDX, "vhdx_size": 260 * GB,
         "vhdx_sparse": True, "vhdx_on_disk": 200 * GB, "swap_vhdx": 6 * GB, "swap_vhdx_path": SWAP,
         "recycle_bin": 2 * GB, "recycle_bin_items": 7}
    f.update(kw)
    return {k: v for k, v in f.items() if v is not None}


def survey(rows, at=NOW - 3600):
    return {"updated_at": at, "seconds": 3486, "items": [{"path": p, "bytes": b, **({"file": True} if f else {})}
                                                          for p, b, f in rows]}


# the shape of the HP's survey since DGO-4072: nested folders, file rows for the vhdx, the swap and C:\'s own files
V2 = survey([
    (r"C:\Users", 300 * GB, False),
    (r"C:\Users\user\AppData", 285 * GB, False),
    (r"C:\Users\user\AppData\Local\Packages", 262 * GB, False),
    (r"C:\Users\user\AppData\Local\Temp", 10 * GB, False),
    (r"C:\Users\user\Desktop", 12 * GB, False),
    (r"C:\Users\user\.gradle", 2 * GB, False),
    (VHDX, 260 * GB, True),
    (SWAP, 6 * GB, True),
    (r"C:\Windows", 40 * GB, False),
    (r"C:\Program Files", 25 * GB, False),
    (r"C:\ProgramData", 5 * GB, False),
    (r"C:\Tools", 1 * GB, False),
    (r"C:\System Volume Information", -1, False),
    (r"C:\pagefile.sys", 3 * GB, True),
    (r"C:\$Recycle.Bin", 1 * GB, False),
    (SID, 1 * GB, False),
])

rows, notes = w.accounted_rows(facts(), V2)
own = {r["path"]: r for r in rows}
check(notes == [], "a survey with its file rows needs nothing made up")
check(own[r"C:\Users\user\AppData\Local\Packages"]["bytes"] == 2 * GB,
      "the vhdx is taken out of its folder at the length robocopy counted (262 - 260)")
check(own[VHDX]["bytes"] == 200 * GB and own[VHDX]["kind"] == "vhdx" and own[VHDX]["category"] == "office_disk",
      "the vhdx is what it holds on C: now (200, not its 260 length), the DGO's disk")
check(own[VHDX]["at"] == NOW - 60 and own[r"C:\Windows"]["at"] == NOW - 3600,
      "a live row carries the tick's time, a surveyed one the survey's")
check(own[r"C:\Users\user\AppData\Local\Temp"]["bytes"] == 4 * GB, "the swap is taken out of Temp (10 - 6)")
check(own[SWAP]["bytes"] == 6 * GB and own[SWAP]["category"] == "windows", "the swap, live, beside the page file")
check(own[r"C:\Users\user\AppData"]["bytes"] == 285 * GB - 262 * GB - 10 * GB,
      "AppData's own is what its surveyed children leave (Local is no row: Packages and Temp are its children)")
check(own[r"C:\Users"]["bytes"] == 300 * GB - 285 * GB - 12 * GB - 2 * GB,
      "C:\\Users' own: the profile folder is no row, so its folders are Users' children")
check(own[SID]["bytes"] == 2 * GB and own[SID]["kind"] == "recycle", "the Recycle Bin is the tick's live figure")
check(own[r"C:\$Recycle.Bin"]["bytes"] == 0, "the bin's own folder holds nothing beyond the user's bin")
check(own[r"C:\System Volume Information"]["bytes"] == 0 and own[r"C:\System Volume Information"].get("unreadable"),
      "an unreadable folder counts nothing and says so")
cat = {r["path"]: r["category"] for r in rows}
check(cat[r"C:\Windows"] == "windows" and cat[r"C:\pagefile.sys"] == "windows", "Windows and its page file: system")
check(cat[r"C:\Program Files"] == "programs" and cat[r"C:\ProgramData"] == "programs"
      and cat[r"C:\Users\user\AppData"] == "programs" and cat[r"C:\Users\user\.gradle"] == "programs",
      "programs: Program Files, ProgramData, AppData, a tool's dot-folder")
check(cat[r"C:\Users\user\Desktop"] == "personal" and cat[SID] == "personal", "personal: the Desktop, the Recycle Bin")
check(cat[r"C:\Tools"] == "other" and cat[r"C:\Users"] == "other", "other: a folder of its own at C:\\, other profiles")
whole = 300 + 40 + 25 + 5 + 1 + 3 + 1   # the roots as surveyed
check(sum(r["bytes"] for r in rows) == (whole - 260 + 200 - 6 + 6 - 1 + 2) * GB,
      "the rows add up once: the roots, with the vhdx, the swap and the bin at their live figures")

d = w.c_drive(facts(), V2, {"device": 1100 * GB, "fs": 1081 * GB, "used": 150 * GB, "overhead": 19 * GB}, NOW)
check(d["used"] == 480 * GB and d["measured"] + d["unmeasured"] == d["used"], "measured and unmeasured make C:'s used")
check({c["id"] for c in d["categories"]} == set(w.CATEGORIES) and all("items" not in c for c in d["categories"]),
      "the overview's answer: every category, no rows")
check(d["vhdx"]["gap"] == (200 - 150 - 19) * GB and d["vhdx"]["fs_overhead"] == 19 * GB,
      "the gap: what the vhdx holds less the guest's used and ext4's own (200 - 150 - 19)")
check(d["swap"] == {"bytes": 6 * GB, "other": 0} and d["recycle_bin"] == {"bytes": 2 * GB, "items": 7, "at": NOW - 60},
      "the swap and the Recycle Bin as the tick measured them (the overview names no path)")
check(d["survey"]["age_s"] == 3600 and d["survey"]["stale"] is False and d["approx"] is False,
      "an hour-old survey is current; nothing approximate")
off = {c["id"]: c for c in d["categories"]}["office_disk"]
check(off["bytes"] == 200 * GB and off["at"] == NOW - 60, "the DGO's disk: the vhdx's live on-disk bytes, live time")
dd = w.c_drive(facts(), V2, None, NOW, detail=True)
items = {c["id"]: c["items"] for c in dd["categories"]}
check(items["office_disk"][0]["path"] == VHDX and items["programs"][0]["bytes"] >= items["programs"][-1]["bytes"],
      "the storage door's answer: each category's rows, largest first")
check(dd["vhdx"].get("gap") is None and dd["vhdx"]["on_disk"] == 200 * GB, "no guest figure: no gap, the on-disk stays")
# the person's Windows profile is named at the storage door only, never in what an overview carries to another DGO
check("vhdx_path" not in d["vhdx"] and "path" not in d["swap"] and d["survey"]["error"] is None
      and dd["vhdx"]["vhdx_path"] == VHDX and dd["swap"]["path"] == SWAP,
      "the paths: in the detailed answer, not in the overview's")
priv = w.without_private(facts(survey_error="at C:\\Users\\user"))
check(not any(k in priv for k in w.PRIVATE_HOST_KEYS) and priv["vhdx_on_disk"] == 200 * GB and w.without_private(None) is None,
      "without_private: the figures, none of the paths or the error's words")

# a gap measured at two moments is never below 0
check(w.vhdx_gap(facts(vhdx_on_disk=100 * GB), {"used": 150 * GB, "overhead": 19 * GB})["gap"] == 0, "gap floor 0")
check(w.vhdx_gap(facts(vhdx_on_disk=None), {"used": 1, "overhead": 1}) is None, "no on-disk figure: no gap")

# the survey of 2026-12-13: no file rows - the tick's lengths stand in, and the answer says it is approximate
V1 = survey([(p, b, False) for p, b, f in [(r[0], r[1], r[2]) for r in
             [(i["path"], i["bytes"], i.get("file")) for i in V2["items"]]] if not f], at=NOW - 10 * 86400)
rows1, notes1 = w.accounted_rows(facts(), V1)
own1 = {r["path"]: r for r in rows1}
check(set(notes1) == {"survey_without_vhdx_row", "survey_without_swap_row"}, "an old survey: the made-up rows are said")
check(own1[r"C:\Users\user\AppData\Local\Packages"]["bytes"] == 2 * GB and own1[VHDX]["bytes"] == 200 * GB,
      "an old survey: the vhdx's length today stands in for what robocopy counted")
d1 = w.c_drive(facts(), V1, None, NOW)
check(d1["approx"] is True and d1["survey"]["stale"] is True, "ten days old and made up: approximate and stale")

# two swap rows (an older VM start's left beside): the live figure once, the other at its surveyed bytes
two = survey([(r"C:\Users\user\AppData\Local\Temp", 20 * GB, False), (SWAP, 6 * GB, True),
              (r"C:\Users\user\AppData\Local\Temp\OLD\swap.vhdx", 5 * GB, True)])
# (these surveys hold Temp alone: the tick names no vhdx, or it would be made up beside them - a survey with file rows
# and none for the vhdx gets it, as below)
r2, _ = w.accounted_rows(facts(swap_vhdx_other=5 * GB, vhdx_path=None), two)
check(sorted(r["bytes"] for r in r2 if r.get("kind") == "swap") == [5 * GB, 6 * GB]
      and sum(r["bytes"] for r in r2) == 20 * GB, "two swap files: each once, nothing counted twice")
# three (second reader: the third took the others' sum again): the tick's at its path, the rest at their bytes
three = survey([(r"C:\Users\user\AppData\Local\Temp", 30 * GB, False),
                (r"C:\Users\user\AppData\Local\Temp\B\swap.vhdx", 5 * GB, True), (SWAP, 6 * GB, True),
                (r"C:\Users\user\AppData\Local\Temp\C\swap.vhdx", 4 * GB, True)])
r3, _ = w.accounted_rows(facts(swap_vhdx=7 * GB, swap_vhdx_other=9 * GB, vhdx_path=None), three)
o3 = {r["path"]: r for r in r3}
check(o3[SWAP]["bytes"] == 7 * GB and o3[SWAP]["at"] == NOW - 60
      and o3[r"C:\Users\user\AppData\Local\Temp\B\swap.vhdx"]["bytes"] == 5 * GB
      and o3[r"C:\Users\user\AppData\Local\Temp\C\swap.vhdx"]["at"] == NOW - 3600
      and sum(r["bytes"] for r in r3) == 30 * GB + 1 * GB,
      "three swap files: the tick's at its path, live; the older two at their surveyed bytes; nothing twice")
# the VM started again since the survey: the tick's swap is in a new folder, the survey's one row is that file
moved = survey([(r"C:\Users\user\AppData\Local\Temp", 10 * GB, False),
                (r"C:\Users\user\AppData\Local\Temp\OLD\swap.vhdx", 6 * GB, True)])
rm, _ = w.accounted_rows(facts(vhdx_path=None), moved)
check([r["bytes"] for r in rm if r.get("kind") == "swap"] == [6 * GB] and sum(r["bytes"] for r in rm) == 10 * GB,
      "a swap row at another path than the tick's: it stands for the live one")

# the survey says each file row's kind: the vhdx is known without the tick's path, and on the hour's own time
KV = survey([(r"C:\Users\user\AppData\Local\Packages", 262 * GB, False), (r"C:\pagefile.sys", 3 * GB, True)])
KV["items"].append({"path": VHDX, "bytes": 260 * GB, "file": True, "kind": "vhdx"})
rk, nk = w.accounted_rows(facts(vhdx_path=None, on_disk_at=NOW - 1800), KV)
ok_ = {r["path"]: r for r in rk}
check(nk == [] and ok_[VHDX]["kind"] == "vhdx" and ok_[VHDX]["bytes"] == 200 * GB and ok_[VHDX]["at"] == NOW - 1800,
      "a row of kind vhdx: the DGO's disk though the tick names no path, measured at the hour's time")
# a survey with file rows but none for the vhdx (its lookup failed): made up; none for the swap (the VM was down): not
NV = survey([(r"C:\Users\user\AppData\Local\Packages", 262 * GB, False),
             (r"C:\Users\user\AppData\Local\Temp", 4 * GB, False), (r"C:\pagefile.sys", 3 * GB, True)])
rn, nn = w.accounted_rows(facts(), NV)
on_ = {r["path"]: r for r in rn}
check(nn == ["survey_without_vhdx_row"] and on_[r"C:\Users\user\AppData\Local\Packages"]["bytes"] == 2 * GB
      and SWAP not in on_ and on_[r"C:\Users\user\AppData\Local\Temp"]["bytes"] == 4 * GB,
      "file rows without the vhdx's: it is made up; without the swap's: Temp is left as surveyed")
# a person's bin whatever the account: an Entra ID user's SID
ENTRA = r"C:\$Recycle.Bin\S-1-12-1-1234567890-1234567890-1234567890-1234567890"
re_, _ = w.accounted_rows(facts(), survey([(r"C:\$Recycle.Bin", 1 * GB, False), (ENTRA, 1 * GB, False)]))
check([r["kind"] for r in re_ if r["path"] == ENTRA] == ["recycle"], "an Entra ID user's bin is the live figure too")

# without C:'s figures there is no account; without a survey only the live parts
check(w.c_drive(None, V2, None, NOW) is None and w.c_drive({"mem_total": 1}, V2, None, NOW) is None,
      "no C: figures: no answer")
d0 = w.c_drive(facts(), None, None, NOW)
b0 = {c["id"]: c["bytes"] for c in d0["categories"]}
check(d0["notes"] == ["no_survey"] and b0["office_disk"] == 200 * GB and b0["windows"] == 6 * GB
      and b0["personal"] == 2 * GB and d0["survey"]["stale"] is True,
      "no survey: the DGO's disk, the swap and the Recycle Bin, the rest unmeasured")
check(w.c_drive(facts(at=None, age_s=60), V2, None, NOW)["at"] == NOW - 60, "the tick's time from its age")
slow = w.c_drive(facts(survey_state="running", survey_started_at=NOW - 4 * 3600), V2, None, NOW)["survey"]
fresh_run = w.c_drive(facts(survey_state="running", survey_started_at=NOW - 600), V2, None, NOW)["survey"]
died = w.c_drive(facts(survey_state="died", survey_error="gone"), V2, None, NOW, detail=True)["survey"]
check(slow["slow"] is True and fresh_run["slow"] is False and died["state"] == "died" and died["error"] == "gone",
      "a survey running 4 h is slow, 10 min is not; a died one says so, with why")

# the survey file as PowerShell writes it, BOM or not; a torn one is no survey
with tempfile.TemporaryDirectory() as t:
    p = Path(t)
    (p / "disk-survey.json").write_bytes(b'\xef\xbb\xbf{"updated_at": 1, "items": [{"path": "C:\\\\Windows", "bytes": 5}]}')
    check((w.read_survey(p) or {}).get("items") == [{"path": "C:\\Windows", "bytes": 5}], "a survey with a BOM is read")
    (p / "disk-survey.json").write_text('{"updated_at": 1, "items": [')
    check(w.read_survey(p) is None, "a torn survey is none")
    check(w.read_survey(p / "nowhere") is None, "no survey file: none")

    # the guest's disk: the block device's size from /sys, less what ext4 counts as its own. Asked of this file's own
    # folder (read only: statvfs and its device) - a temporary folder is often on an overlay, which is no block device
    for root in (Path(__file__).resolve().parent, p):
        st = os.statvfs(root)
        dev = os.stat(root).st_dev
        if os.major(dev) == 0:
            check(w.guest_disk(root, p) is None, f"a root that is no block device: no figure ({root})")
            continue
        blk = p / "sys" / "dev" / "block" / f"{os.major(dev)}:{os.minor(dev)}"
        blk.mkdir(parents=True, exist_ok=True)
        fs = st.f_frsize * st.f_blocks
        (blk / "size").write_text(str((fs + 18 * GB) // 512) + "\n")
        g = w.guest_disk(root, p / "sys")
        check(g is not None and g["fs"] == fs and abs(g["overhead"] - 18 * GB) < 512,
              f"the guest's overhead: its device less ext4's counted blocks ({root})")
        check(w.guest_disk(root, p / "no-sys") is None, "no /sys figure: none")

# host.json's one reader: fresh or nothing; C:'s figures, and what else C: holds, only where the vhdx is on C:
HOST = {"updated_at": NOW - 30, "os": "windows", "mem_total": 16 << 30, "mem_free": 900 << 20, "c_free": 16 * GB,
        "c_total": 510 * GB, "vhdx_path": VHDX, "vhdx_size": 269 * GB, "vhdx_sparse": True, "vhdx_on_disk": 219 * GB,
        "on_disk_at": NOW - 1800, "swap_vhdx_path": SWAP, "swap_vhdx": 6 * GB, "recycle_bin": 0, "recycle_bin_items": 0,
        "survey_at": NOW - 9 * 86400, "survey_state": "died", "survey_started_at": NOW - 3600,
        "survey_error": "the survey process ended without writing an answer"}
f = w.facts_of(HOST, NOW)
check(f["at"] == NOW - 30 and f["age_s"] == 30 and f["short"] is True and f["os"] == "windows",
      "a fresh fact: its time, its age, short at 900 MB of 16 GiB")
check(all(f.get(k) == HOST[k] for k in ("c_free", "c_total", "vhdx_size", "vhdx_on_disk", "vhdx_sparse", "vhdx_path",
                                        "swap_vhdx", "swap_vhdx_path", "recycle_bin", "recycle_bin_items", "on_disk_at", "survey_at",
                                        "survey_state", "survey_started_at", "survey_error")),
      "C:'s figures and the vhdx's three, the swap, the bin and the survey's state are passed on")
check(w.facts_of({**HOST, "updated_at": NOW - 3600}, NOW) is None and w.facts_of(None, NOW) is None
      and w.facts_of({"updated_at": NOW}, NOW) is None, "stale, absent or without memory figures: no fact")
d_drive = w.facts_of({**HOST, "vhdx_path": "D:\\WSL\\ext4.vhdx"}, NOW)
check("c_total" not in d_drive and "vhdx_on_disk" not in d_drive and d_drive["mem_free"] == 900 << 20,
      "a vhdx on D:: C:'s figures are not its drive's, and nothing of C: is passed on")
odd = w.facts_of({**HOST, "vhdx_on_disk": "219", "vhdx_sparse": "true", "recycle_bin": -1, "swap_vhdx": True}, NOW)
check(not any(k in odd for k in ("vhdx_on_disk", "vhdx_sparse", "recycle_bin", "swap_vhdx")),
      "a value of the wrong type or below 0 is left out, never guessed")
swap_d = w.facts_of({**HOST, "swap_vhdx_path": "D:\\swap.vhdx"}, NOW)
check(not any(k in swap_d for k in ("swap_vhdx", "swap_vhdx_path")), "a swap file on D: is not C:'s")
with tempfile.TemporaryDirectory() as t:
    import json as _json
    (Path(t) / "host.json").write_text(_json.dumps(HOST))
    check(w.host_facts(Path(t), NOW) == f and w.host_facts(Path(t) / "x", NOW) is None,
          "host_facts reads the file the same way; no file, no fact")

# files on another drive are not C:'s: a .wslconfig swapFile= on D:, a row of D: from a survey that strayed
DS = {"updated_at": NOW - 3600, "seconds": 10, "items": [
    {"path": r"C:\Users", "bytes": 300 * GB}, {"path": VHDX, "bytes": 260 * GB, "file": True, "kind": "vhdx"},
    {"path": r"D:\swap\swap.vhdx", "bytes": 8 * GB, "file": True, "kind": "swap"}, {"path": r"D:\Data", "bytes": 50 * GB}]}
rd, nd = w.accounted_rows(facts(swap_vhdx_path=r"D:\swap\swap.vhdx", swap_vhdx=None), DS)
_, nd1 = w.accounted_rows(facts(swap_vhdx_path=r"D:\swap\swap.vhdx"), survey([(r"C:\Users", 300 * GB, False)]))
check([r["path"] for r in rd] == [r"C:\Users", VHDX] and sum(r["bytes"] for r in rd) == 300 * GB - 260 * GB + 200 * GB
      and nd1 == ["survey_without_vhdx_row"], "rows of another drive are left out, and a swap file on D: is not made up")
# the vhdx the tick did not measure (the hour's measure failed): its surveyed length stands in, and the answer says so
rn, nn2 = w.accounted_rows(facts(vhdx_on_disk=None, recycle_bin=None), KV)
own_n = {r["path"]: r for r in rn}
check(own_n[VHDX]["bytes"] == 260 * GB and own_n[VHDX]["at"] == KV["updated_at"]
      and "vhdx_from_survey" in nn2 and "swap_from_survey" not in nn2,
      "a vhdx not measured by the tick: its surveyed length, said in the notes (the swap was measured)")
cn = w.c_drive(facts(vhdx_on_disk=None), KV, None, NOW)
check(cn["approx"] is True and "vhdx_from_survey" in cn["notes"], "an unmeasured vhdx makes the answer approximate")

# the tick's own figures for files on another drive, handed in without facts_of: not C:'s either
check(w.c_drive(facts(vhdx_path=r"D:\WSL\ext4.vhdx"), None, None, NOW) is None,
      "a vhdx on D:: no answer for C:, even without facts_of")
c_d = w.c_drive(facts(swap_vhdx_path=r"D:\swap\swap.vhdx", swap_vhdx=8 * GB, swap_vhdx_other=3 * GB), None, None, NOW,
                detail=True)
cat_d = {c["id"]: c for c in c_d["categories"]}
check(c_d["swap"] is None and cat_d["windows"]["bytes"] == 0 and cat_d["office_disk"]["bytes"] == 200 * GB,
      "no survey, the swap on D:: nothing of it under C:'s windows")
OS = survey([(r"C:\Users\user\AppData\Local\Temp", 10 * GB, False), (r"C:\Users\user\AppData\Local\Temp\OLD\swap.vhdx", 4 * GB, True)])
OS["items"][1]["kind"] = "swap"
ro, no_ = w.accounted_rows(facts(swap_vhdx_path=r"D:\swap\swap.vhdx", swap_vhdx=8 * GB, vhdx_path=None), OS)
own_o = {r["path"]: r for r in ro}
check(own_o[r"C:\Users\user\AppData\Local\Temp\OLD\swap.vhdx"]["bytes"] == 4 * GB and "swap_from_survey" in no_
      and sum(r["bytes"] for r in ro) == 10 * GB, "an old C: swap row is never given the D: file's figure")

print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
