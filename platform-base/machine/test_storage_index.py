#!/usr/bin/env python3
"""test_storage_index.py — the storage index and its cleanup (DGO-4071, DGO-4073), on facts and on a real folder tree.

What the brief asks to be proven, each a section below:
  1. the index's sum equals the disk's used within 1%, and what was not measured is listed with its reason;
     and the walk counts exactly what `du` counts (a real tree, hard links and a sparse file in it);
  2. a copy or a backup is known by its name, with whose it is (a folder, a volume, a Windows folder);
  3. nothing in use is ever offered: written today, mounted, a process in it, named by a memory, a locked worktree, the
     folder Windows' tasks run, a protected one, a live volume, a rollback image — and a folder that holds one of those;
  4. apply refuses an action that is not allowed (by the rules, by MACHINE_STORAGE_ACTIONS, or forged), and does NOTHING;
     what it does run is never wider than its node (one-shot container: no network, only the parent mounted).

Runs in the machine image (pyyaml is there): python3 platform-base/machine/test_storage_index.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("HOST_ROOT", "/host/root")
import storage_apply as sa  # noqa: E402
import storage_index as si  # noqa: E402

FAIL: list[str] = []
NOW = 1_798_050_000.0          # 2026-12-23T19:00Z
DAY = 86400
GB = 10**9


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def rules(env_doc=None) -> si.Rules:
    doc = si.load_rules(HERE / "storage-rules.yaml")
    if env_doc:
        doc.update(env_doc)
    return si.Rules(doc, "/home/o/MyDGO", "/var/lib/docker")


def rec(b, newest=NOW - 30 * DAY, **kw):
    return {"bytes": b, "files": 1, "newest": newest, **kw}


def base_facts(walk: dict, used: int, **kw) -> dict:
    f = {"disks": [{"id": "root", "mount": "/host/root", "host_mount": "/", "majmin": "8:32", "fstype": "ext4"}],
         "stat": {"root": {"total": 1000 * GB, "used": used, "free": 1000 * GB - used}},
         "walks": {"root": walk}, "devs": {"root": 77}, "deleted": {}, "unreadable": {},
         "docker": {"containers": [], "images": [], "volumes": [], "build_cache": []},
         "herd": {"clients": {"exw": {"words": ["exw", "exwpq"]}}, "offices": {"dell": {}, "vps1": {}}},
         "worktrees": [], "process_tokens": {}, "named": {}, "scheduled": {}, "plane": {},
         "processes": {"total": 10, "unreadable": 3}}
    f.update(kw)
    return f


def tree(extra: dict) -> dict:
    """A small disk: the system, a home, the checkout with its work folder — every parent's bytes its children's sum."""
    w = {"/usr": rec(20 * GB), "/var": rec(0), "/var/lib": rec(0), "/var/lib/docker": rec(0),
         "/home": rec(0), "/home/o": rec(0), "/home/o/MyDGO": rec(0), "/home/o/MyDGO/ci-artifacts": rec(0),
         "/home/o/MyDGO/data": rec(0)}
    w.update(extra)
    # parents hold their children (a walk's totals are recursive)
    for p in sorted(w, key=lambda x: -x.count("/")):
        par = p.rsplit("/", 1)[0] or "/"
        if par in w and par != p:
            w[par] = {**w[par], "bytes": w[par]["bytes"] + w[p]["bytes"], "newest": max(w[par]["newest"], w[p]["newest"])}
    w["/"] = rec(sum(v["bytes"] for k, v in w.items() if k.count("/") == 1), newest=max(v["newest"] for v in w.values()))
    return w


def build(facts, r=None) -> dict:
    return si.Builder(r or rules(), facts, NOW).build()


def node(idx, path=None, key=None):
    for n in idx["nodes"].values():
        if (path is not None and n.get("path") == path) or (key is not None and n.get("key") == key):
            return n
    raise KeyError(path or key)


# ── 1. the sum, and what was not measured ─────────────────────────────────────────────────────────────────────────────
print("── 1. the sum equals the disk's used ±1%, the rest listed with why")
w = tree({"/home/o/MyDGO/ci-artifacts/dgo-10": rec(5 * GB)})
total = w["/"]["bytes"]
idx = build(base_facts(w, used=total + int(0.004 * total), deleted={77: int(0.003 * total)}))
d = idx["disks"][0]
check(d["sum"]["ok"] and abs(d["sum"]["diff_pct"]) <= 1, f"walk + deleted-open within 1% of used ({d['sum']['diff_pct']}%)")
reasons = {u["reason"] for u in d["unmeasured"]}
check({"deleted-open", "processes"} <= reasons, f"unmeasured listed with reasons: {sorted(reasons)}")
check(all(u.get("he") and u.get("en") for u in d["unmeasured"]), "every unmeasured reason has its Hebrew and English words")
idx = build(base_facts(w, used=int(total * 1.05)))
d = idx["disks"][0]
res = next(u for u in d["unmeasured"] if u.get("residual"))
check(not d["sum"]["ok"] and res["bytes"] > 0, f"5% missing is NOT ok, and the missing part is listed ({res['bytes']} B)")
check(d["sum"]["used_end"] is None and d["sum"]["diff_pct"] == d["sum"]["diff_start_pct"],
      "with no df at the walk's end the sum is judged on its start, as before")
# a disk that moves while the walk runs (on the HP 94 minutes, after a take rebuilt 55 images): judged between the two
moved = {"root": {"total": 1000 * GB, "used": int(total * 1.01), "free": 1}}
idx = build(base_facts(w, used=int(total * 0.97), stat_end=moved))
d = idx["disks"][0]
res = next(u for u in d["unmeasured"] if u.get("residual"))
check(d["sum"]["ok"] and d["sum"]["diff_pct"] == 0 and d["sum"]["diff_start_pct"] > 2
      and d["sum"]["used_end"] == int(total * 1.01),
      f"a walk that adds up between df at its start and at its end is right, the start's difference kept ({d['sum']})")
check(res["reason"] == "changed" and res["moved"] == int(total * 1.01) - int(total * 0.97) and res["he"] and res["en"],
      f"a walk that counted more than the disk says so in words, with how far the disk moved ({res})")
idx = build(base_facts(w, used=int(total * 1.05), deleted={77: 12288},
                       stat_end={"root": {"total": 1000 * GB, "used": int(total * 1.04), "free": 1}}))
d = idx["disks"][0]
rows = {u["reason"]: u for u in d["unmeasured"]}
check(not d["sum"]["ok"] and d["sum"]["diff_pct"] < -1, f"missing beyond both ends is NOT ok ({d['sum']['diff_pct']}%)")
check(rows.get("deleted-open", {}).get("bytes") == 12288 and rows["deleted-open"].get("measured")
      and (rows.get("walk-rest") or {}).get("residual") and rows["walk-rest"].get("he"),
      "what the walk did not find is walk-rest: deleted-open is only what was measured, never a rest named by 12 KB")

print("── 1b. the walk counts what du counts")
with tempfile.TemporaryDirectory() as t:
    t = os.path.realpath(t)
    root = Path(t, "w")
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "f1").write_bytes(os.urandom(300_000))
    (root / "a" / "b" / "f2").write_bytes(b"x" * 70_000)
    os.link(root / "a" / "f1", root / "a" / "b" / "hard")          # one file, two names
    with open(root / "sparse", "wb") as fh:                          # 50 MB long, a few KB on the disk
        fh.seek(50_000_000)
        fh.write(b"end")
    os.symlink("/etc", root / "a" / "link")
    old = os.environ["HOST_ROOT"]
    si.HOST_ROOT = t
    try:
        r = rules()
        stats: dict = {}
        out = si.walk(str(root), r, si.Cache(None, True), set(), time.time(), {"/w", "/w/a"}, stats)
    finally:
        si.HOST_ROOT = old
    du = int(subprocess.check_output(["du", "-s", "--block-size=1", str(root)], text=True).split()[0])
    check(out.get("/w", {}).get("bytes") == du, f"walk {out.get('/w', {}).get('bytes')} B == du {du} B")
    dua = int(subprocess.check_output(["du", "-s", "--block-size=1", str(root / "a")], text=True).split()[0])
    check(out.get("/w/a", {}).get("bytes") == dua, f"a sub-folder too: {out.get('/w/a', {}).get('bytes')} == {dua}")
    # incremental: the cache gives the same answer without a stat of each file
    with tempfile.TemporaryDirectory() as c:
        si.HOST_ROOT = t
        try:
            cache = si.Cache(Path(c, "cache.sqlite"), True)
            si.walk(str(root), r, cache, set(), time.time() + 3 * DAY, {"/w"}, {})
            cache.close()
            s2: dict = {}
            cache = si.Cache(Path(c, "cache.sqlite"), False)
            out2 = si.walk(str(root), r, cache, set(), time.time() + 3 * DAY, {"/w"}, s2)
            cache.close()
        finally:
            si.HOST_ROOT = old
    check(out2["/w"]["bytes"] == du and s2["statted"] == 0 and s2["reused"] >= 3,
          f"a second pass from the cache: same bytes, {s2['statted']} files stat'ed, {s2['reused']} folders reused")

print("── 1c. the disks: WSL's second mount of the whole disk is skipped, the engine's own bind is not, a second disk is")
mi = si.parse_mountinfo("\n".join([
    "1 0 8:32 / /host/root ro,relatime - ext4 /dev/sdc rw",
    "2 1 8:32 / /host/root/mnt/wslg/distro ro - ext4 /dev/sdc rw",
    "3 1 0:83 / /host/root/mnt/c ro - 9p C:\\134 rw",
    "4 1 8:32 /var/lib/docker /host/root/var/lib/docker ro - ext4 /dev/sdc rw",
    "5 1 8:48 / /host/root/mnt/dgo-data ro - ext4 /dev/sdd rw",
    "6 1 0:5 / /host/root/proc ro - proc proc rw"]))
disks, skip = si.find_disks(mi, "/host/root")
check([d["host_mount"] for d in disks] == ["/", "/mnt/dgo-data"], f"two disks: {[d['host_mount'] for d in disks]}")
check(skip == {"/host/root/mnt/wslg/distro"}, f"skipped: {sorted(skip)}")

# ── 2. copies and backups ─────────────────────────────────────────────────────────────────────────────────────────────
print("── 2. a copy is known by its name, with whose it is")
w = tree({"/home/o/exw-whole-20261201": rec(9 * GB), "/home/o/dgo-set-aside-20261203": rec(2 * GB),
          "/home/o/MyDGO/ci-artifacts/c21-export-3": rec(GB), "/home/o/notes": rec(GB),
          "/home/o/vps1-backup-old": rec(GB), "/usr/lib-backup-x": rec(GB),
          "/var/lib/docker/volumes": rec(0), "/var/lib/docker/volumes/exw-bak-volume": rec(3 * GB)})
idx = build(base_facts(w, used=w["/"]["bytes"],
                       docker={"containers": [], "images": [], "build_cache": [],
                               "volumes": [{"name": "exw-bak-volume", "labels": {}}]}))
a = node(idx, "/home/o/exw-whole-20261201")
check(a["kind"] == "copies" and a["owner"].get("of") == "exw" and a["owner"].get("of_kind") == "client" and a.get("red"),
      f"exw-whole-* → a copy of the client exw, red ({a['kind']}, {a['owner']})")
check(a["action"] == "dir_remove" and a["gain"] == 9 * GB, "…offered for removal, its measured bytes the gain")
b = node(idx, "/home/o/dgo-set-aside-20261203")
check(b["kind"] == "copies" and b["owner"].get("of") == "self", f"*-set-aside-* → this DGO's own copy ({b['owner']})")
c = node(idx, "/home/o/MyDGO/ci-artifacts/c21-export-3")
check(c["kind"] == "copies", "a copy in the work folder is a copy, not work")
e = node(idx, "/home/o/vps1-backup-old")
check(e["owner"].get("of") == "vps1" and e["owner"].get("of_kind") == "dgo", f"*-backup* names its DGO ({e['owner']})")
check(node(idx, "/home/o/notes")["kind"] == "personal", "a plain folder in a home is personal, not a copy")
check(node(idx, "/usr/lib-backup-x")["kind"] == "linux-system", "the system's own folders are never read as copies")
v = node(idx, "/var/lib/docker/volumes/exw-bak-volume")
check(v["kind"] == "copies" and v["action"] == "volume_remove", f"a copy kept as a volume goes by the engine ({v['action']})")
win = {"c": {"total": 500 * GB, "used": 400 * GB, "free": 100 * GB}, "survey_at": NOW - 3600, "notes": [], "gap": None,
       "markers": {"c:\\users\\u\\desktop\\desktop\\mydgo": True},
       "rows": [{"path": "C:\\Users", "bytes": 10 * GB, "category": "other"},
                {"path": "C:\\Users\\u\\dgo-set-aside-20261203", "bytes": 2 * GB, "category": "personal"},
                {"path": "C:\\Users\\u\\Desktop", "bytes": GB, "category": "personal"},
                {"path": "C:\\Users\\u\\Desktop\\Desktop\\MyDGO", "bytes": 6 * GB, "category": "personal"},
                {"path": "C:\\Windows", "bytes": 40 * GB, "category": "windows"}]}
idx = build(base_facts(tree({}), used=tree({})["/"]["bytes"], windows=win))
s = next(n for n in idx["nodes"].values() if n.get("path") == "C:\\Users\\u\\dgo-set-aside-20261203")
check(s["kind"] == "copies" and s["action"] == "dir_remove", f"a Windows copy is a copy, offered ({s['kind']}, {s['action']})")
cd = next(k for k in idx["disks"] if k["id"] == "C")
rest = next(u for u in cd["unmeasured"] if u.get("residual"))
check(rest["reason"] == "survey-rest" and "C:" in rest["en"] and "cannot read" in rest["en"],
      f"C:'s rest under a fresh survey is both what it cannot read and what changed — never one alone ({rest['reason']})")
win2 = {**win, "survey_at": NOW - 2 * DAY, "facts": {"survey_started_at": NOW - 2 * DAY - 4 * 3600}}
rest2 = next(u for u in next(k for k in build(base_facts(tree({}), used=tree({})["/"]["bytes"], windows=win2))["disks"]
                             if k["id"] == "C")["unmeasured"] if u.get("residual"))
check(rest2["reason"] == "survey-age" and rest2["survey_started_at"] == si._iso(NOW - 2 * DAY - 4 * 3600),
      f"an old survey's rest says so, with when the survey walked ({rest2['reason']}, {rest2['survey_started_at']})")

print("── 2b. what the data move left: its set-aside copies, the volumes it moved, and its own records")
mv = "/home/o/MyDGO/data/.moves"
vols = "/var/lib/docker/volumes"
# the apps are made up (xstore, yplan, zdesk): machine names no app of its own (G102)
w = tree({mv: rec(0), mv + "/aside": rec(0), mv + "/aside/xstore": rec(0),
          mv + "/aside/xstore/storage-2026-12-23T18:45:27Z": rec(15 * GB, newest=NOW - 3600),
          mv + "/aside/yplan": rec(0), mv + "/aside/yplan/logs-2026-12-01T00:00:00Z": rec(GB),
          mv + "/xstore": rec(4096),
          vols: rec(0), vols + "/mydgo_xstore_storage_data": rec(32 * GB),
          vols + "/mydgo_yplan_minio": rec(2 * GB),
          vols + "/mydgo_zdesk_home": rec(0),
          vols + "/mydgo_zdesk_home/_data/desktop/.claude/projects": rec(8 * GB)})
moves = {"mydgo_xstore_storage_data": {"app": "xstore", "to": "data/xstore/storage", "state": "failed",
                                         "at": "2026-12-23T18:45:29Z", "verified": False},
         "mydgo_yplan_minio": {"app": "yplan", "to": "data/yplan/files", "state": "moved",
                               "at": "2026-12-23T18:31:23Z", "verified": False}}
ctr = {"name": "xstore-storage-hp", "state": "running", "service": "storage", "image": "x", "layer_bytes": 0, "rw": None,
       "mounts": [{"type": "volume", "name": "mydgo_xstore_storage_data", "source": "", "dest": "/var/lib/storage"}]}
lab = {"com.docker.compose.project": "mydgo"}


class Names:
    """herd_map's Namer, as far as volumes go: only zdesk_home is declared (xstore's comes from its move)."""
    def volume(self, v):
        return {"zdesk_home": "zdesk"}.get(v["key"], "")

    def _known(self, cand):
        return ""

    def container(self, r):
        return ""


idx = build(base_facts(w, used=w["/"]["bytes"], moves=moves, namer=Names(),
                       docker={"containers": [ctr], "images": [], "build_cache": [],
                               "volumes": [{"name": n, "labels": {**lab, "com.docker.compose.volume": n[6:]}}
                                           for n in ("mydgo_xstore_storage_data", "mydgo_yplan_minio",
                                                     "mydgo_zdesk_home")]}))
a = node(idx, mv + "/aside/xstore/storage-2026-12-23T18:45:27Z")
check(a["kind"] == "copies" and a["owner"].get("of") == "self" and a["owner"].get("app") == "xstore",
      f"a copy the move set aside is the app's own copy, by its place ({a['kind']}, {a['owner']})")
check(a["action"] == "none" and (a.get("withheld") or {}).get("why") == "in_use",
      "…written an hour ago, so not offered yet")
o = node(idx, mv + "/aside/yplan/logs-2026-12-01T00:00:00Z")
check(o["action"] == "dir_remove" and o["owner"].get("app") == "yplan", "an old one is offered, with its app")
check(node(idx, mv)["owner"] == {"type": "system", "id": "data-move"}
      and node(idx, mv + "/xstore")["owner"].get("id") == "data-move",
      "data/.moves is the data move's, not an app called «.moves»")
s = node(idx, vols + "/mydgo_xstore_storage_data")
check(s["owner"] == {"type": "app", "id": "xstore"} and s.get("moved", {}).get("state") == "failed"
      and (s["protected"] or {}).get("en") == "a live app's volume" and s["action"] == "none",
      f"a volume whose move failed and that is still mounted: its app's, live ({s['owner']}, {s['protected']})")
p = node(idx, vols + "/mydgo_yplan_minio")
check(p["owner"].get("id") == "yplan" and "verified" in (p["protected"] or {}).get("en", "") and p["action"] == "none",
      f"a moved volume nothing mounts: its app's, kept until the move is verified ({p['protected']})")
c = node(idx, vols + "/mydgo_zdesk_home/_data/desktop/.claude/projects")
check(c["kind"] == "claude-sessions" and c["owner"].get("id") == "zdesk",
      f"a folder inside a volume is the volume's app's ({c['owner']})")

# ── 3. in use is never offered ────────────────────────────────────────────────────────────────────────────────────────
print("── 3. nothing in use is offered")
closed = {"DGO-1": {"group": "completed", "changed": "2026-12-01T00:00:00Z"},
          "DGO-2": {"group": "completed", "changed": "2026-12-01T00:00:00Z"},
          "DGO-3": {"group": "completed", "changed": "2026-12-01T00:00:00Z"},
          "DGO-4": {"group": "completed", "changed": "2026-12-01T00:00:00Z"},
          "DGO-5": {"group": "started", "changed": "2026-12-01T00:00:00Z"},
          "DGO-6": {"group": "completed", "changed": "2026-12-22T00:00:00Z"},
          "DGO-7": {"group": "completed", "changed": "2026-12-01T00:00:00Z"},
          "DGO-3520": {"group": "completed", "changed": "2026-11-01T00:00:00Z"}}
CA = "/home/o/MyDGO/ci-artifacts"
w = tree({f"{CA}/dgo-1": rec(GB), f"{CA}/dgo-2": rec(GB, newest=NOW - 3600), f"{CA}/dgo-3": rec(GB),
          f"{CA}/dgo-4": rec(GB), f"{CA}/dgo-5": rec(GB), f"{CA}/dgo-6": rec(GB), f"{CA}/dgo-7": rec(GB),
          f"{CA}/dgo-7/rig": rec(GB), f"{CA}/dgo-8": rec(GB), f"{CA}/dgo-3520-hp-486021": rec(GB),
          "/home/o/wt-dgo-1": rec(GB), "/home/o/old-backup": rec(GB), "/home/o/old-backup/sub": rec(GB),
          "/var/lib/docker/volumes": rec(0), "/var/lib/docker/volumes/drive_minio": rec(30 * GB),
          "/var/lib/docker/overlay2": rec(0)})
ctrs = [{"id": "c1", "name": "probe-c", "image": "x", "image_id": "", "state": "exited", "labels": {}, "service": "",
         "layers": [], "mounts": [{"type": "bind", "source": f"{CA}/dgo-3/proof", "dest": "/p", "name": ""},
                                  {"type": "bind", "source": "/home/o/MyDGO", "dest": "/repo", "name": ""},
                                  {"type": "volume", "name": "drive_minio", "source": "", "dest": "/data"}]}]
facts = base_facts(w, used=w["/"]["bytes"], plane=closed,
                   docker={"containers": ctrs, "images": [], "build_cache": [], "volumes": [{"name": "drive_minio"}]},
                   process_tokens={f"{CA}/dgo-4/run.log": "tail 4242 (open)", "/home/o/old-backup/sub/x": "vim 7 (folder)"},
                   named={f"{CA}/dgo-7/rig": "memory/rig.md"},
                   worktrees=[{"name": "wt-dgo-1", "path": "/home/o/wt-dgo-1", "host_path": "/home/o/wt-dgo-1",
                               "branch": "dgo-1", "locked": True, "via": ""}])
idx = build(facts)
n1 = node(idx, f"{CA}/dgo-1")
check(n1["action"] == "dir_remove" and n1["owner"].get("id") == "DGO-1", f"a closed item's idle folder IS offered ({n1['action']})")
for path, why in ((f"{CA}/dgo-2", "written"), (f"{CA}/dgo-3", "mounted"), (f"{CA}/dgo-4", "process"),
                  (f"{CA}/dgo-7", "named"), ("/home/o/wt-dgo-1", "worktree"), ("/home/o/old-backup", "process")):
    n = node(idx, path)
    check(n["action"] == "none" and any(u["why"] == why for u in n["in_use"]),
          f"{path.rsplit('/', 1)[-1]}: in use ({why}) → not offered (withheld: {n.get('withheld')})")
check(node(idx, f"{CA}/dgo-5")["action"] == "none" and node(idx, f"{CA}/dgo-5")["withheld"]["why"] == "item_open",
      "an open item's folder is not offered")
check(node(idx, f"{CA}/dgo-6")["withheld"]["why"] == "closed_recently", "an item closed one day ago waits its 7 days")
check(node(idx, f"{CA}/dgo-8")["withheld"]["why"] == "item_unknown", "an item Plane did not answer for is not offered")
rel = node(idx, f"{CA}/dgo-3520-hp-486021")
check(rel["action"] == "none" and rel["protected"], f"the release folder is protected ({rel['protected']})")
vol = node(idx, "/var/lib/docker/volumes/drive_minio")
check(vol["action"] == "none" and vol["protected"] and any(u["why"] == "mounted" for u in vol["in_use"]),
      "a live app's volume: protected and in use")
check(not any(u["why"] == "mounted" for u in node(idx, f"{CA}/dgo-1")["in_use"]),
      "being inside a broad mount (the whole checkout bound into a container) is not using it")
win_idx = build(base_facts(tree({}), used=tree({})["/"]["bytes"], windows=win))
live = next(n for n in win_idx["nodes"].values() if n.get("path") == "C:\\Users\\u\\Desktop\\Desktop\\MyDGO")
check(live["kind"] == "office-code" and live["action"] == "none" and live["in_use"],
      "the Windows folder whose scripts the scheduled tasks run is live, never offered")
# images: each app's newest rollback tag is kept, a used one is in use, an old one goes
imgs = [{"Id": "sha256:aaa", "RepoTags": ["app:previous"], "Created": NOW - 9 * DAY, "layers": ["L1"]},
        {"Id": "sha256:bbb", "RepoTags": ["app:rollback-old"], "Created": NOW - 20 * DAY, "layers": ["L2"]},
        {"Id": "sha256:ccc", "RepoTags": ["app:latest"], "Created": NOW - 2 * DAY, "layers": ["L3"]}]
import prune  # noqa: E402
rm, keep = prune.plan(imgs, [{"ImageID": "sha256:ccc", "Names": ["/app-1"]}], NOW)
w = tree({"/var/lib/docker/overlay2": rec(0), "/var/lib/docker/overlay2/L1": rec(GB), "/var/lib/docker/overlay2/L2": rec(2 * GB),
          "/var/lib/docker/overlay2/L3": rec(3 * GB), "/var/lib/docker/overlay2/L9": rec(GB)})
idx = build(base_facts(w, used=w["/"]["bytes"], prune_remove=rm, prune_keep=keep,
                       docker={"containers": [], "images": imgs, "volumes": [], "build_cache": []}))
ia, ib, ic = (node(idx, key=f"image:sha256:{x}") for x in ("aaa", "bbb", "ccc"))
check(ia["protected"] and ia["action"] == "none", "the newest rollback tag is protected")
check(ib["action"] == "image_remove" and ib["gain"] == 2 * GB, f"an older rollback goes, its own layer the gain ({ib['gain']})")
check(ic["action"] == "none" and ic["in_use"], "an image a container uses is in use")
check(node(idx, key="buildcache")["bytes"] == GB, "a layer nothing names is the build cache's")


class Retagging:
    """An engine an update runs against between two reads: the first images() is before `latest` was retagged
    `previous`, every later one after it, with the old `previous` dangling."""

    def __init__(self):
        self.reads = 0

    def info(self):
        return {"DockerRootDir": "/var/lib/docker", "Driver": "overlay2"}

    def containers(self, all=True):
        return [{"Id": "c1", "Names": ["/app-1"], "ImageID": "sha256:new", "State": "running", "Labels": {}}]

    def images(self):
        self.reads += 1
        if self.reads == 1:
            return [{"Id": "sha256:old", "RepoTags": ["app:previous"], "Created": NOW - 9 * DAY},
                    {"Id": "sha256:mid", "RepoTags": ["app:latest"], "Created": NOW - 3 * DAY},
                    {"Id": "sha256:new", "RepoTags": [], "Created": NOW - 60}]
        return [{"Id": "sha256:old", "RepoTags": [], "Created": NOW - 9 * DAY},
                {"Id": "sha256:mid", "RepoTags": ["app:previous"], "Created": NOW - 3 * DAY},
                {"Id": "sha256:new", "RepoTags": ["app:latest"], "Created": NOW - 60}]

    def volumes(self):
        return {"Volumes": []}

    def inspect_container(self, cid):
        return {}

    def inspect_image(self, iid):
        return {}


dk = si.docker_facts(Retagging(), NOW)
shown = {i["Id"]: i["RepoTags"] for i in dk["images"]}
kept = {k["id"] for k in dk["prune"]["keep"]}
check("sha256:old" in kept and shown["sha256:old"] == ["app:previous"],
      f"the plan is judged on the images the index shows: the `previous` it shows is the one kept ({sorted(kept)})")
dk = si.docker_facts(Retagging(), NOW - 3 * DAY + 600)
check("sha256:mid" in {k["id"] for k in dk["prune"]["keep"]},
      "the plan is judged at the run's own time, not the wall clock's: ten minutes after its build an image is fresh")

print("── 3b. an offer inside an offered folder is not counted twice")
w = tree({"/home/o/x-backup-1": rec(GB), "/home/o/x-backup-1/y-backup-2": rec(GB)})
idx = build(base_facts(w, used=w["/"]["bytes"]))
outer, inner = node(idx, "/home/o/x-backup-1"), node(idx, "/home/o/x-backup-1/y-backup-2")
check(outer["action"] == "dir_remove" and inner["action"] == "none" and inner["withheld"]["why"] == "inside",
      "the outer copy is offered, the inner one says it goes with it")
g = next(r for r in idx["recommendations"] if r["kind"] == "copies")
check(g["gain"] == outer["gain"] == 2 * GB, f"the card's gain counts the bytes once ({g['gain']})")

print("── 3c. what keeps a node keeps what holds it; with no engine nothing is offered; inside a kept volume nothing goes whole")
w = tree({"/home/o/exw-whole-1": rec(2 * GB)})
idx = build(base_facts(w, used=w["/"]["bytes"], docker={"error": "engine down"}))
n = node(idx, "/home/o/exw-whole-1")
check(n["action"] == "none" and n["withheld"]["why"] == "engine_unread",
      f"the engine did not answer: what is mounted is unknown, so nothing is offered ({n.get('withheld')})")
d0 = si.load_rules(HERE / "storage-rules.yaml")
rp = rules({"protect": list(d0.get("protect") or []) + [{"path": "/home/o/x-backup-9/release", "why": {"en": "test"}}]})
w = tree({"/home/o/x-backup-9": rec(GB), "/home/o/x-backup-9/release": rec(GB)})
idx = build(base_facts(w, used=w["/"]["bytes"]), rp)
outer = node(idx, "/home/o/x-backup-9")
check(outer["action"] == "none" and outer["withheld"]["why"] == "holds_kept" and outer["withheld"]["because"] == "protected",
      f"a copy that holds a protected folder is not offered: removing it would take that too ({outer.get('withheld')})")
w = tree({"/home/o/y-backup-1": rec(GB), "/home/o/y-backup-1/run": rec(GB, newest=NOW - 60)})
idx = build(base_facts(w, used=w["/"]["bytes"]))
check(node(idx, "/home/o/y-backup-1")["action"] == "none",
      "a copy with a folder written a minute ago inside is not offered (carried up, whatever the walk's depth)")
vols = "/var/lib/docker/volumes"
cp = vols + "/mydgo_zdesk_home/_data/desktop/.claude/projects"
w = tree({vols: rec(0), vols + "/mydgo_zdesk_home": rec(0),
          vols + "/mydgo_zdesk_home/_data/old-backup": rec(GB),
          cp: rec(8 * GB, newest=NOW - 60, old=4 * GB),
          vols + "/mydgo_x-backup-1": rec(3 * GB)})


class Names2(Names):
    def volume(self, v):
        return {"zdesk_home": "zdesk", "x-backup-1": "x-app"}.get(v["key"], "")


idx = build(base_facts(w, used=w["/"]["bytes"], namer=Names2(),
                       docker={"containers": [], "images": [], "build_cache": [],
                               "volumes": [{"name": n, "labels": {**lab, "com.docker.compose.volume": n[6:]}}
                                           for n in ("mydgo_zdesk_home", "mydgo_x-backup-1")]}))
ob = node(idx, vols + "/mydgo_zdesk_home/_data/old-backup")
check(ob["action"] == "none" and ob["withheld"]["why"] == "inside_kept",
      f"a copy-named folder inside an app's volume is the app's data: never removed whole ({ob.get('withheld')})")
ss = node(idx, cp)
check(ss["action"] == "sessions_archive" and any(u["why"] == "written" for u in ss["in_use"]),
      f"…its conversations, written a minute ago, are still archived file by file, the old ones only ({ss['action']})")
check(sa.vet(ss, rules().allowed("")) is None, "…and apply's own test agrees with the index")
xv = node(idx, vols + "/mydgo_x-backup-1")
check(xv["kind"] == "copies" and xv["action"] == "none" and xv["protected"] and xv["owner"].get("id") == "x-app",
      f"a volume an app declares is the app's, whatever its name says ({xv['owner']}, {xv['protected']})")

# ── 4. apply refuses what is not allowed, and does nothing ────────────────────────────────────────────────────────────
print("── 4. apply refuses an action that is not allowed — and does nothing")


class FakeAPI:
    """The engine, as far as apply asks it: every call recorded; a one-shot's output is `out` (the open-files look's
    lines), and `down` makes the engine not answer."""
    def __init__(self, out=b"1 2\nEND 1 0 0\n", down=False, outs=None):
        self.calls = []
        self.out, self.down, self.outs, self.made = out, down, outs, 0

    def __getattr__(self, name):
        def f(*a, **k):
            self.calls.append((name, a, k))
            if self.down and name == "info":
                raise ConnectionError("engine down")
            if name == "create_container":
                self.made += 1
            if name == "logs" and self.outs:              # each one-shot its own answer, in turn
                return self.outs[min(self.made, len(self.outs)) - 1]
            return {"Id": "x", "StatusCode": 0} if name in ("create_container", "wait", "exec_create") else (
                self.out if name == "logs" else b"" if name == "exec_start" else
                {"ExitCode": 0} if name == "exec_inspect" else [] if name in ("containers", "images") else {})
        return f


w = tree({f"{CA}/dgo-1": rec(GB), "/home/o/exw-whole-1": rec(2 * GB)})
idx = build(base_facts(w, used=w["/"]["bytes"], plane=closed))
ids = [node(idx, f"{CA}/dgo-1")["id"], node(idx, "/home/o/exw-whole-1")["id"]]
r_no = rules()
allowed = r_no.allowed("-dir_remove")
check("dir_remove" not in allowed and "image_remove" in allowed, "MACHINE_STORAGE_ACTIONS=-dir_remove turns it off")
api = FakeAPI()
ctx = {"api": api, "rules": r_no, "image": "machine-img", "floor": lambda: 1, "now": lambda: NOW}
try:
    sa.Applier(ctx).run(idx, ids, {"user": "t"}, allowed)
    check(False, "a turned-off action is refused")
except sa.Refused as e:
    check(e.status == 403, f"a turned-off action is refused: {e.status}")
check(api.calls == [], f"…and nothing reached the engine ({len(api.calls)} calls)")
forged = {**idx, "nodes": {**idx["nodes"]}}
nid = ids[0]
forged["nodes"][nid] = {**forged["nodes"][nid], "action": "rm_everything"}
try:
    sa.Applier(ctx).run(forged, [nid], {}, set(sa.ACTIONS) | {"rm_everything"})
    check(False, "an action the module does not know is refused")
except sa.Refused as e:
    check(e.status == 403 and api.calls == [], "an action the module does not know is refused, even if listed as allowed")
pl = sa.plan(idx, ids + ["000000000000"], rules().allowed(""))
check(not pl["ok"] and pl["refused"] == ["000000000000"] and pl["gain"] == 3 * GB,
      f"the plan says which is refused and why ({[x.get('why') for x in pl['items'] if not x['ok']]}), and the gain of the rest")
in_use_id = None
w2 = tree({f"{CA}/dgo-2": rec(GB, newest=NOW - 60)})
idx2 = build(base_facts(w2, used=w2["/"]["bytes"], plane=closed))
try:
    sa.Applier(ctx).run(idx2, [node(idx2, f"{CA}/dgo-2")["id"]], {}, rules().allowed(""))
    check(False, "a node in use is refused by apply")
except sa.Refused as e:
    check(e.status == 403 and api.calls == [], "a node in use is refused by apply, nothing done")

print("── 4b. what apply runs is no wider than its node")
api = FakeAPI()
seen = []
ctx = {"api": api, "rules": rules(), "image": "machine-img", "floor": lambda: 100, "now": lambda: NOW}
orig = sa.recheck_path
sa.recheck_path = lambda n, *a: seen.append(n["path"])      # the disk itself is not in this test
try:
    job = sa.Applier(ctx).run(idx, [node(idx, "/home/o/exw-whole-1")["id"]], {"user": "t"}, rules().allowed(""))
finally:
    sa.recheck_path = orig
cc = [c for c in api.calls if c[0] == "create_container"]
hc = [c for c in api.calls if c[0] == "create_host_config"]
check(seen == ["/home/o/exw-whole-1"], "the folder was looked at again just before")
check(len(cc) == 2 and cc[0][2]["command"][:2] == ["python", "-c"] and hc[0][2]["binds"] == {}
      and hc[0][2]["pid_mode"] == "host" and hc[0][2]["cap_add"] == ["SYS_PTRACE"] and hc[0][2]["network_mode"] == "none"
      and hc[0][2]["security_opt"] == ["apparmor=unconfined"],
      "first, what every process holds is read by a one-shot that mounts nothing and has no network (AppArmor lifted "
      "for it alone: confined, the kernel hides every host process from it)")
check(cc[-1][2]["command"] == ["rm", "-rf", "--one-file-system", "--", "/w/exw-whole-1"]
      and cc[-1][2]["network_disabled"], f"then one container, no network, rm of exactly /w/<name>: {cc[-1][2]['command']}")
check(hc[-1][2]["binds"] == {"/home/o": {"bind": "/w", "mode": "rw"}} and hc[-1][2]["network_mode"] == "none"
      and "pid_mode" not in hc[-1][2], f"only the parent is mounted, and the rm sees no process: {hc[-1][2]['binds']}")
check(job["items"][0]["result"] == "done" and job["floor"]["free_before"] == 100, "the job says what it did and the floor before")
# the trim that gives the deletes back: whichever side took the request (on the HP, 12-24: Windows' keepalive)
pd = Path(tempfile.mkdtemp())
(pd / "fstrim.json").write_text(json.dumps({"last_started": int(NOW) - 600, "why": "asked", "running": False, "exit": 0}))
(pd / "guest-trim.json").write_text("{not json")
marks = sa.trim_marks(pd, pause_s=0)
check(sa.trim_answer(pd, marks) is None, "the answers already there when the request is written are none")
# Windows writes whole seconds by its own clock: one that starts in the request's own second is still new
(pd / "fstrim.json").write_text(json.dumps({"last_started": int(NOW), "why": "asked", "running": True}))
check(sa.trim_answer(pd, marks) is None, "a trim still running is no answer yet")
(pd / "fstrim.json").write_text(json.dumps({"last_started": int(NOW), "why": "daily", "running": False, "exit": 0}))
check(sa.trim_answer(pd, marks) is None, "a trim for its own reason is not the answer to the request")
(pd / "fstrim.json").write_text(json.dumps({"last_started": int(NOW), "why": "asked", "running": False, "exit": 0}))
check(sa.trim_answer(pd, marks) == {"by": "windows", "exit": 0, "at": si._iso(int(NOW))},
      "a trim Windows ran for the request answers it, by change, never by comparing two clocks")
(pd / "fstrim.json").write_text(json.dumps({"last_started": int(NOW) - 600, "why": "asked", "running": False, "exit": 0}))
(pd / "guest-trim.json").write_text(json.dumps({"at": 1e300, "why": "asked", "exit": 0}))
check(sa.trim_answer(pd, marks) == {"by": "guest", "exit": 0, "at": None},
      "the guest's own pass answers as well, and a time no clock can show is none, not a crash")
for got, want in (({"by": "windows", "exit": -1, "at": "t"}, False), ({"by": "guest", "exit": 0, "at": "t"}, True),
                  (False, False)):
    sa.recheck_path = lambda n, *a: None
    try:
        j = sa.Applier({**ctx, "api": FakeAPI(), "trim": lambda got=got: got}).run(
            idx, [node(idx, "/home/o/exw-whole-1")["id"]], {"user": "t"}, rules().allowed(""))
    finally:
        sa.recheck_path = orig
    check(j["floor"]["after_trim"] is want and j["floor"].get("trim") == (got or None),
          f"the job says whether a trim WORKED, and keeps which side answered with its exit ({j['floor']})")
sel = [node(idx, "/home/o/exw-whole-1")["id"]]
for out, what in ((b"U 7\n1 2\n", "a process it could not read"), (b"", "no process seen at all")):
    api = FakeAPI(out=out)
    try:
        sa.Applier({**ctx, "api": api}).run(idx, sel, {"user": "t"}, rules().allowed(""))
        check(False, f"{what}: refused")
    except sa.Refused as e:
        check(e.status == 503 and not any(c[0] == "create_container" and c[2]["command"][0] == "rm" for c in api.calls),
              f"{what}: refused before anything ({e.status}), no rm")
api = FakeAPI(down=True)
try:
    sa.Applier({**ctx, "api": api}).run(idx, sel, {"user": "t"}, rules().allowed(""))
    check(False, "the engine down: refused")
except sa.Refused as e:
    check(e.status == 503 and not any(c[0] == "create_container" for c in api.calls),
          f"the engine does not answer: what is mounted is unknown — refused, nothing started ({e.status})")
# two folders: the look is taken again before the second, and when it fails there, nothing more is done
two = [node(idx, f"{CA}/dgo-1")["id"], node(idx, "/home/o/exw-whole-1")["id"]]
api = FakeAPI(outs=[b"1 2\nEND 1 0 0\n", b"", b"U 9\n1 2\nEND 1 0 1\n"])   # look 1, rm 1, look 2 (a process unread)
sa.recheck_path = lambda n, *a: None
try:
    job = sa.Applier({**ctx, "api": api}).run(idx, two, {"user": "t"}, rules().allowed(""))
finally:
    sa.recheck_path = orig
rms = [c for c in api.calls if c[0] == "create_container" and c[2]["command"][0] == "rm"]
looks = [c for c in api.calls if c[0] == "create_container" and c[2]["command"][0] == "python"]
check(len(looks) == 2 and len(rms) == 1 and job["items"][0]["result"] == "done"
      and job["items"][1]["result"] == "refused" and "nothing more" in job["items"][1]["why"],
      f"the look again before each folder; it failing stops the rest ({[x['result'] for x in job['items']]})")
api = FakeAPI(out=b"2080 5\nC /tmp/proj\n2080 6\nEND 2 1 0\n")
lk = sa.Applier({**ctx, "api": api}).open_files()
check(lk == {"ids": {(2080, 5), (2080, 6)}, "cwds": ["/tmp/proj"]}, f"the look's lines read: {lk}")
lk = sa.Applier({**ctx, "api": FakeAPI(out=b"2080 5\nC /tmp/a\rb\nEND 1 1 0\n")}).open_files()
check(lk["cwds"] == ["/tmp/a\rb"], "a line is split at the script's own line end only: a \\r in a name breaks nothing")
for out, what in ((b"2080 5\n2080 6\n", "no END line"), (b"2080 5\nEND 2 0 0\n", "fewer lines than its END says")):
    try:
        sa.Applier({**ctx, "api": FakeAPI(out=out)}).open_files()
        check(False, f"a look cut short ({what}): refused")
    except sa.Refused as e:
        check(e.status == 503, f"a look cut short ({what}) is no answer: refused")
old_idx = {**idx, "sources": None}
old_idx.pop("sources")
try:
    sa.Applier({**ctx, "api": FakeAPI()}).run(old_idx, sel, {"user": "t"}, rules().allowed(""))
    check(False, "an index older than the last look: refused")
except sa.Refused as e:
    check(e.status == 409, "an index that does not say where its memories were read: measure again first")
res = subprocess.run([sys.executable, "-c", sa.OPEN_FILES], capture_output=True, text=True, timeout=60)
lines = res.stdout.splitlines()
check(res.returncode == 0 and any(len(x.split()) == 2 and x.split()[0].isdigit() for x in lines)
      and not any(x.startswith("U ") for x in lines) and any(x.startswith("C ") for x in lines)
      and lines and lines[-1].startswith("END "),
      f"the look's own script runs and reads this container's processes ({len(lines)} lines, rc {res.returncode})")

print("── 4c. /tmp clean: only old regular files nobody holds, chosen from the container's own layer, each named")
with tempfile.TemporaryDirectory() as t:
    t = os.path.realpath(t)
    upper = "ab" * 16
    base = Path(t + f"/var/lib/docker/overlay2/{upper}/diff/tmp")
    real = time.time()
    names = ["old.txt", "sub/old2.txt", ".X11-unix/X1", ".X1-lock", "app.lock", "run.pid", "x.sock",
             "claude-1000/wt/f", "claude-1000/w[1]/f", "open.txt", "fresh.txt", "proj/node_modules/m.js",
             "served/page.html", "scripts/watch.py"] + [f"bulk/f{i}" for i in range(450)]
    for nm in names:
        (base / nm).parent.mkdir(parents=True, exist_ok=True)
        (base / nm).write_bytes(b"x" * 10)
        os.utime(base / nm, (real - 30 * DAY, real - 30 * DAY))
    os.utime(base / "fresh.txt", (real + 9 * DAY, real + 9 * DAY))   # written after the cut, by its mtime
    os.mkfifo(base / "pipe")
    os.utime(base / "pipe", (real - 30 * DAY, real - 30 * DAY))
    open_ino = os.stat(base / "open.txt").st_ino
    dir_ino = os.stat(base / "served").st_ino                         # a folder a process holds (its cwd, by inode)
    old = si.HOST_ROOT
    si.HOST_ROOT = t
    try:
        api = FakeAPI()
        later = real + 10 * DAY        # files' ctime is now: "old" by both times needs the clock ahead of it
        ap = sa.Applier({"api": api, "rules": rules(), "keep_tmp": ["/tmp/claude-1000/wt", "/tmp/claude-1000/w[1]"],
                         "now": lambda: later})
        ctr = [{"name": "cd", "id": "cid", "state": "running", "layers": [upper, upper + "-init"]}]
        held_look = {"ids": {(999, open_ino), (998, dir_ino)}, "cwds": ["/tmp/proj", "/tmp", "/"],
                     "tokens": {"/tmp/scripts/watch.py": "python3 5", "/home/x": "bash 6"}}
        res = ap.container_tmp_clean({"owner": {"container": "cd"}, "label": "cd"}, ctr, held_look)
        try:
            ap.container_tmp_clean({"owner": {"container": "cd"}, "label": "cd"}, ctr, None)
            check(False, "unread processes: refused")
        except sa.Refused:
            check(True, "what is open unread: refused, nothing named")
    finally:
        si.HOST_ROOT = old
    cmds = [c[1][1] for c in api.calls if c[0] == "exec_create"]
    named = {x for cmd in cmds for x in cmd if x.startswith("/tmp/")}
    want = {"/tmp/old.txt", "/tmp/sub/old2.txt"} | {f"/tmp/bulk/f{i}" for i in range(450)}
    check(named == want, f"exactly the old regular files nobody holds, none in a folder a process is in (by its name "
                         f"or its inode), none a command line names: {len(named)} named, {len(want)} wanted; "
                         f"extra {sorted(named - want)[:5]}, missing {sorted(want - named)[:5]}")
    per = [sum(1 for x in c if x.startswith("/tmp/")) for c in cmds]
    check(per == [sa.CHUNK, len(want) - sa.CHUNK], f"in parts of at most {sa.CHUNK}, none cut off: {per}")
    check(all(c[0] == "find" and "-type" in c and c[c.index("-type") + 1] == "f" and "-cmin" in c and "-mmin" in c
              and c[-2:] == ["-delete", "-print"] for c in cmds),
          "each part asks again inside: a regular file, old by both its times, as it goes")
    check(res["chosen"] == len(want), f"the answer says how many it chose ({res['chosen']})")

print("── 4d. the last look at a folder, on a real tree")
with tempfile.TemporaryDirectory() as t:
    t = os.path.realpath(t)
    f = Path(t + "/home/o/old-backup/a/b.txt")
    f.parent.mkdir(parents=True)
    f.write_bytes(b"y" * 10)
    real = time.time()
    for p in (f, f.parent, f.parent.parent):
        os.utime(p, (real - 30 * DAY, real - 30 * DAY))
    os.symlink("/home/o", t + "/home/lnk")                   # an absolute link: inside machine it points elsewhere
    st = os.stat(t + "/home/o/old-backup")
    fst = os.stat(f)
    n = {"path": "/home/o/old-backup", "action": "dir_remove", "fid": [st.st_dev, st.st_ino]}
    old = si.HOST_ROOT
    si.HOST_ROOT = t
    try:
        r = rules()
        later = real + 10 * DAY

        def look(node_, now=later, ctrs=(), held=(), open_ids=frozenset({(0, 0)}), tokens=None, rr=None):
            lk = None if open_ids is None else {"ids": set(open_ids), "cwds": [], "tokens": tokens or {}}
            return sa.recheck_path(node_, rr or r, now, list(ctrs), list(held), lk)
        check(look(n) is None, f"an old folder nobody holds: may go ({look(n)})")
        check(look({**n, "fid": None}) == "no_identity", "an index from before the identity check: measure again")
        check((look(n, tokens={"/home/o/old-backup/a/run.py": "python3 77"}) or "").startswith("process"),
              "a script run from inside it (not held open): refused, by its command line")
        rp2 = rules({"protect": list(d0.get("protect") or []) + [{"path": "/home/o/old-backup/a", "why": {"en": "t"}},
                                                                 {"path": "/home/o/old-backup", "why": {"en": "t"}}]})
        check(look(n, rr=rp2) == "protected", "a protect rule names it, read again on the disk: refused")
        rp3 = rules({"protect": list(d0.get("protect") or []) + [{"path": "/home/o/old-backup/a", "why": {"en": "t"}}]})
        check(look(n, rr=rp3) == "protected_inside", "a protect rule names a folder inside it: refused")
        check(sa.holds(t + "/home/o/old-backup", set(), [], si.host_of, None, limit=1) == "too_large",
              "a walk given a limit refuses past it (none by default), and keeps nothing in memory meanwhile")
        # C:: the one walk through the bridge — written, a protect rule on a file inside, a command line
        wd = Path(t + "/mnt/c/Users/u/vm-backup-1/distro")
        wd.mkdir(parents=True)
        (wd / "notes.txt").write_bytes(b"z")
        for q in (wd / "notes.txt", wd, wd.parent):
            os.utime(q, (real - 30 * DAY, real - 30 * DAY))
        wn = {"path": "C:\\Users\\u\\vm-backup-1", "action": "dir_remove"}
        check(look(wn) is None, f"an old C: folder nothing holds: may go ({look(wn)})")
        check(look(wn, now=real) == "written", "a C: folder whose files landed now: written")
        check((look(wn, tokens={"/mnt/c/Users/u/vm-backup-1/run.py": "python 8"}) or "").startswith("process"),
              "a host process runs a script from a C: folder: refused, by its command line")
        check(look(wn, open_ids=None) is None, "on C: no process of ours can hold a file: an unread look does not refuse it")
        (wd / "ext4.vhdx").write_bytes(b"v")
        os.utime(wd / "ext4.vhdx", (real - 30 * DAY, real - 30 * DAY))
        os.utime(wd, (real - 30 * DAY, real - 30 * DAY))
        check(look(wn) == "protected_inside", f"another distro's ext4.vhdx inside a «-backup» folder: refused ({look(wn)})")
        check(look(n, now=real) == "written", "its files' mtimes are old, but they landed here now (ctime): written")
        check(look({**n, "fid": [1, 2]}) == "replaced", "another folder by that name since the index: refused")
        check(look(n, open_ids=None) == "processes_unread", "what processes hold could not be read: refused")
        check(look(n, open_ids={(fst.st_dev, fst.st_ino)}) == "process", "a process holds a file inside: refused")
        check((look(n, held=[("/home/o/old-backup/a", "named by memory/m.md")]) or "").startswith("held"),
              "a memory written since the index names it: refused")
        check(look(n, ctrs=[{"mounts": [{"type": "volume", "source": "/home/o", "name": "v"}]}]) == "mounted",
              "inside a volume a container mounts: refused")
        check(look({**n, "path": "/home/lnk/old-backup", "fid": None}) == "link_in_path",
              "a link on the way (machine and the engine would see two places): refused")
        check(look({**n, "path": "D:\\x"}) == "not_on_c", "a Windows folder on another drive: refused")
        check(look({**n, "action": "sessions_archive"}, now=real, open_ids=None) is None,
              "the archive works file by file: its folder written now is what it is for")
    finally:
        si.HOST_ROOT = old

print()
print("FAILED: " + "; ".join(FAIL) if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
