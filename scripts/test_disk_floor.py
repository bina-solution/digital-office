#!/usr/bin/env python3
"""test_disk_floor.py — the disk floor every heavy job passes (scripts/lib.sh disk_free_gb, disk_reclaim, disk_admit).

    python3 scripts/test_disk_floor.py

WHY (DGO-1393). On 2026-11-05 the HP's Windows drive C: was at 100% (3.2 GB of 476 GB free) and every build, image pull
and recording of five parallel sessions stopped there; on 2026-10-15 the same drive at 2.3 GB had the WSL VM stopped from
outside for three hours (DGO-625). Nothing looked at the disk before starting a heavy job, and inside the VM the engine's
ext4 read 865 GB free while the drive that holds it was full.

What is held, with `df` and `docker` played by stubs on PATH (a temp dir — the engine of the machine that runs this is
never asked anything, and nothing of it is pruned):
  * the emptier of the checkout's filesystem and the engine's is the number that counts;
  * above the floor: admitted, nothing pruned;
  * under it: the rebuildable is given back first — dangling images and the build cache above its cap — and the job is
    admitted when that made room;
  * still under it: refused and said where the office declares DGO_DISK_ENFORCE=1 (environment or .env), and started
    with a warning everywhere else — warn first, then refuse (AGENTS.md, «tightening a contract»); either way nothing but
    those two prunes ran (no volume, no tagged image, no container);
  * the prune after a take (disk_reclaim without --cache) gives back the dangling images only: the build cache keeps
    its weekly prune;
  * between two serial builds (ccr_room_before) under CCR_DISK_MIN_GB, the build cache above its cap goes back — the
    Dell's / filled inside one take on 2026-11-30 while that branch pruned dangling cache only;
  * the floor is DGO_DISK_MIN_GB from the environment or .env; else 20 for a checkout on a Windows drive under WSL
    (/mnt/<drive>/…, where the drive also holds the .vhdx) and 5 anywhere else; 0 turns it off; a nested heavy step
    passes on DGO_DISK_ADMITTED; a disk that cannot be read admits.
  * under WSL, the Windows drive that holds the distro's disk (wsl_volume, DGO-2318): on the HP the follow's container
    read ext4's 896 GB free while C: sat at 97 %. Read where it is mounted, else from data/power/host.json while that is
    at most 15 minutes old; under the floor a caller that declares DGO_DISK_WSL_ENFORCE=1 (the follow) is refused with
    a line that names the drive and what frees it, every other one starts with that line said; not WSL: unchanged.
    Whether it is WSL is played by DGO_OSRELEASE_TEST — the machine running this may itself be WSL.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
WSL = {"DGO_OSRELEASE_TEST": "93.184.216.60-microsoft-standard-WSL2"}
GIB = 1 << 30

DF = """#!/bin/sh
# df -Pk <path>: the free GiB of $STUB/free.repo for the checkout, $STUB/free.engine for anything else; a Windows drive
# (/mnt/<x>) is mounted only while $STUB/free.drive exists, and df names that mount
[ -e "$STUB/df.broken" ] && exit 1
case "$2" in
  "$REPO_UNDER_TEST"*) f="$STUB/free.repo" ;;
  /mnt/*) [ -f "$STUB/free.drive" ] || exit 1
          echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
          echo "X: 500000000 1 $(( $(cat "$STUB/free.drive") * 1048576 )) 1% $2"; exit 0 ;;
  *) f="$STUB/free.engine" ;;
esac
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/x 1000000000 1 $(( $(cat "$f") * 1048576 )) 1% /"
"""

DOCKER = """#!/bin/sh
echo "$*" >> "$STUB/calls"
case "$*" in
  "info --format {{.DockerRootDir}}") echo "$STUB/engine-root" ;;
  "image prune -f") [ -f "$STUB/repo.after.prune" ] && cp "$STUB/repo.after.prune" "$STUB/free.repo"; true ;;
  "builder prune -f --keep-storage "*) true ;;
  *) exit 1 ;;
esac
"""


def run(stub: pathlib.Path, repo: str, script: str, env: dict | None = None) -> tuple[int, str]:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("DGO_", "BBOX_"))}   # a setting under either name (cli-105c)
    e.update({"PATH": f"{stub / 'bin'}:{os.environ.get('PATH', '')}", "STUB": str(stub),
              "REPO_ROOT": str(repo), "REPO_UNDER_TEST": str(repo), "NO_COLOR": "1",
              "DGO_OSRELEASE_TEST": ""})   # not WSL, unless the case says so (WSL)
    e.update(env or {})
    p = subprocess.run(["bash", "-c", f'. "{REPO}/scripts/lib.sh" >/dev/null 2>&1; {script}'],
                       env=e, capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout + p.stderr


def case(repo_gb: int, engine_gb: int, script: str = 'disk_admit "a build"; echo "rc=$?"', after_prune: int | None = None,
         env: dict | None = None, dotenv: str = "", broken: bool = False, repo_root: str = "",
         host: dict | None = None, drive_gb: int | None = None) -> tuple[str, list[str]]:
    with tempfile.TemporaryDirectory() as t:
        base = pathlib.Path(t).resolve()   # the physical path: lib.sh resolves REPO_ROOT with pwd -P
        stub, repo = base / "stub", base / "repo"
        (stub / "bin").mkdir(parents=True)
        (stub / "engine-root").mkdir()
        repo.mkdir()
        if host is not None:   # what the Windows side wrote (platform-disk-facts.ps1)
            (repo / "data" / "power").mkdir(parents=True)
            (repo / "data" / "power" / "host.json").write_text(json.dumps(host))
        if drive_gb is not None:
            (stub / "free.drive").write_text(f"{drive_gb}\n")
        for name, body in (("df", DF), ("docker", DOCKER)):
            (stub / "bin" / name).write_text(body)
            (stub / "bin" / name).chmod(0o755)
        (stub / "free.repo").write_text(f"{repo_gb}\n")
        (stub / "free.engine").write_text(f"{engine_gb}\n")
        if after_prune is not None:
            (stub / "repo.after.prune").write_text(f"{after_prune}\n")
        if dotenv:
            (repo / ".env").write_text(dotenv)
        if broken:
            (stub / "df.broken").write_text("")
        _, out = run(stub, repo_root or str(repo), script, env)
        calls = (stub / "calls").read_text().splitlines() if (stub / "calls").exists() else []
        return out, calls


fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        fails += 1
        for line in detail.splitlines()[-8:]:
            print("      | " + line)


def prunes(calls: list[str]) -> list[str]:
    return [c for c in calls if "prune" in c or " rm" in f" {c}" or "rmi" in c or "volume" in c]


# WSL: the checkout is on C: (3 GiB free), the engine's ext4 reads 865 GiB free — the 3 is the truth
out, calls = case(3, 865, 'disk_free_gb')
check("the emptier filesystem counts (C: 3, ext4 865 → 3)", out.strip() == "3", out)
out, calls = case(865, 7, 'disk_free_gb')
check("…whichever of the two it is (engine 7 → 7)", out.strip() == "7", out)

out, calls = case(50, 865)
check("above the floor: admitted, nothing pruned", "rc=0" in out and not prunes(calls), out + "\n".join(calls))

out, calls = case(3, 865, after_prune=40)
check("under the floor: the rebuildable given back, then admitted",
      "rc=0" in out and prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"], out + "\n".join(calls))

ENFORCE = {"DGO_DISK_ENFORCE": "1"}
out, calls = case(3, 865, env=ENFORCE)
check("still under the floor, enforced: refused, and said", "rc=1" in out and "is not started" in out and "floor of 5 GiB" in out,
      out)
check("…and nothing but the two prunes ran (no volume, no tagged image, no container)",
      prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"], "\n".join(calls))

out, calls = case(3, 865)
check("still under the floor, not enforced: started, with the warning", "rc=0" in out and "starts with only 3 GiB" in out
      and prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"], out + "\n".join(calls))
out, calls = case(3, 865, dotenv="DGO_DISK_ENFORCE=1\n")
check("DGO_DISK_ENFORCE=1 in .env is the office's declaration", "rc=1" in out and "is not started" in out, out)
out, calls = case(12, 865, repo_root="/mnt/c/Users/t/MyDGO", env=ENFORCE)
check("a checkout on a Windows drive under WSL: the floor is 20 (12 GiB refused)", "rc=1" in out and "floor of 20 GiB" in out, out)
out, calls = case(12, 865)
check("anywhere else the floor is 5 (12 GiB admitted)", "rc=0" in out and not prunes(calls), out)

out, calls = case(3, 865, env={"DGO_DISK_MIN_GB": "0"})
check("DGO_DISK_MIN_GB=0: admitted, nothing pruned", "rc=0" in out and not prunes(calls), out)
out, calls = case(12, 865, dotenv="DGO_DISK_MIN_GB=15\n", env=ENFORCE)
check("the floor from .env (15): 12 GiB refused, where the default would admit", "rc=1" in out and "floor of 15 GiB" in out, out)
out, calls = case(12, 865, dotenv="DGO_DISK_MIN_GB=15\n", env={"DGO_DISK_MIN_GB": "10"})
check("the environment wins over .env (10): 12 GiB admitted", "rc=0" in out, out)
out, calls = case(3, 865, dotenv="DGO_BUILD_CACHE_GB=4\n")
check("the build cache cap from .env (4 GB)", "builder prune -f --keep-storage 4GB" in calls, "\n".join(calls))
out, calls = case(50, 865, script='disk_reclaim')
check("the prune after a take: dangling images only, the build cache kept", prunes(calls) == ["image prune -f"], "\n".join(calls))
out, calls = case(3, 865, script='ccr_room_before web')
check("between serial builds, short of room: the build cache above its cap goes back, not the dangling cache only",
      "builder prune -f --keep-storage 10GB" in calls and "builder prune -f" not in calls, "\n".join(calls))
out, calls = case(50, 865, script='ccr_room_before web')
check("between serial builds, with room: nothing pruned", not prunes(calls), "\n".join(calls))

out, calls = case(3, 865, env=ENFORCE,
                  script='disk_admit "a build" >/dev/null 2>&1; DGO_DISK_ADMITTED=1 disk_admit "its nested build"; echo "rc=$?"')
check("a nested heavy step passes on DGO_DISK_ADMITTED", out.strip().endswith("rc=0"), out)
out, calls = case(50, 865, script='disk_admit "a build" >/dev/null 2>&1; bash -c "echo admitted=\\${DGO_DISK_ADMITTED:-}"')
check("an admission is exported to the job's children (read in a child process)", "admitted=1" in out, out)
out, calls = case(3, 865, env={**ENFORCE, "DGO_HEAVY": "off"},
                  script='compose_admit build web; echo "rc=$?"; compose_admit up -d web; echo "recreate=$?"; echo after')
check("a refused build returns to its caller (said there), and a recreate is never refused for the disk",
      "rc=1" in out and "recreate=0" in out and "after" in out and "is not started" in out, out)
out, calls = case(3, 865, broken=True, env=ENFORCE)
check("a disk that cannot be read admits (the check is not the job)", "rc=0" in out and not prunes(calls), out)


def hp(free: int = 16852545536, sparse: bool = True, age: int = 10,
       vhdx: str = "C:\\Users\\user\\AppData\\Local\\Packages\\CanonicalGroupLimited.Ubuntu_79rhkp1fndgsc\\LocalState\\ext4.vhdx"):
    """data/power/host.json as the HP's keepalive wrote it on 2026-12-05: C: at 97 %, 15.7 GiB free."""
    return {"updated_at": int(time.time()) - age, "os": "windows", "c_free": free, "c_total": 510888243200,
            "vhdx_path": vhdx, "vhdx_size": 222863294464, "vhdx_sparse": sparse}


# under WSL, the Windows drive under the distro's disk (DGO-2318): ext4 reads 865 GiB free, C: holds 15
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp())
check("wsl_volume in a container: C: from host.json", out.strip() == "C 16852545536 510888243200 1", out)
out, _ = case(865, 865, 'wsl_volume', host=hp())
check("…nothing when it is not WSL", out.strip() == "", out)
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp(age=3600))
check("…nor from a host.json over 15 minutes old", out.strip() == "", out)
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp(), drive_gb=40)
check("the drive where it is mounted wins over host.json", out.strip() == f"C {40 * GIB} {500000000 * 1024} 1", out)
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp(vhdx="D:\\WSL\\ext4.vhdx", sparse=False))
check("a .vhdx on D: never takes C:'s figures (D: not mounted here: nothing)", out.strip() == "", out)
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp(vhdx="D:\\WSL\\ext4.vhdx", sparse=False), drive_gb=7)
check("…and D: is read where it is mounted", out.strip() == f"D {7 * GIB} {500000000 * 1024} 0", out)
out, _ = case(865, 865, 'wsl_volume', env=WSL, host=hp(vhdx="\\\\?\\D:\\WSL\\ext4.vhdx", sparse=False), drive_gb=7)
check("…its letter read through a \\\\?\\ prefix too", out.strip().startswith("D "), out)
out, _ = case(865, 865, 'wsl_volume; echo "rc=$?"', env=WSL, host=[])   # type: ignore[arg-type]
check("a host.json that is no object: nothing read, nothing thrown", out.strip() == "rc=0", out)

FOLLOW = {**WSL, "DGO_DISK_ENFORCE": "1", "DGO_DISK_WSL_ENFORCE": "1"}
out, calls = case(865, 865, env=FOLLOW, host=hp())
check("WSL, C: full, the follow's take: refused, the line names the drive, its free space and what frees it",
      "rc=1" in out and "is not started: C: 15 GiB free (97 % used)" in out and "under the floor of 20 GiB" in out
      and "the .vhdx is sparse" in out, out)
check("…once the rebuildable was given back", prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"],
      "\n".join(calls))
out, calls = case(865, 865, env=FOLLOW, host=hp(sparse=False))
check("…a .vhdx that is not sparse: the line says the sparse switch",
      "rc=1" in out and "sparseVhd=true" in out and "wsl --manage Ubuntu --set-sparse true" in out, out)
out, calls = case(865, 865, env=FOLLOW, host=hp(free=200 * GIB))
check("WSL, C: with room: admitted, nothing said of it, nothing pruned",
      "rc=0" in out and "C:" not in out and not prunes(calls), out + "\n".join(calls))
out, calls = case(865, 865, env={**WSL, "DGO_DISK_ENFORCE": "1"}, host=hp())
check("WSL, C: full, any other heavy job (stage one): started, the drive said, nothing pruned",
      "rc=0" in out and "starts while C: 15 GiB free (97 % used)" in out and not prunes(calls), out + "\n".join(calls))
out, calls = case(865, 865, env={"DGO_DISK_ENFORCE": "1", "DGO_DISK_WSL_ENFORCE": "1"}, host=hp())
check("not WSL: unchanged — admitted on its own disk, the drive never read", "rc=0" in out and "C:" not in out
      and not prunes(calls), out + "\n".join(calls))
out, calls = case(865, 865, env={**FOLLOW, "DGO_DISK_MIN_GB": "0"}, host=hp())
check("DGO_DISK_MIN_GB=0 turns the drive's floor off too", "rc=0" in out and not prunes(calls), out)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
