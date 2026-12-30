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
    a line that names the drive and what frees it, every other one starts with that line said — unless the drive is
    under the danger floor (DGO_DISK_WSL_DANGER_GB, 8), where nothing heavy starts (DGO-4814); not WSL: unchanged.
    Whether it is WSL is played by DGO_OSRELEASE_TEST — the machine running this may itself be WSL.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
WSL = {"DGO_OSRELEASE_TEST": "93.184.216.54-microsoft-standard-WSL2"}
GIB = 1 << 30
PRUNE_PY = (REPO / "platform-base" / "machine" / "prune.py").read_text()
sys.path.insert(0, str(REPO / "platform-base" / "machine"))
import prune  # noqa: E402  — its holder-line check, against the line heavy_admit really writes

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
  # the office's machine container, while $STUB/machine exists, and the declared cleanup piped into it (prune.py)
  "ps -q --filter label=com.docker.compose.project="*" --filter label=com.docker.compose.service=machine")
    [ -f "$STUB/machine" ] && echo m1; true ;;
  "exec -i m1 python - --apply"*)
    cat > "$STUB/prune.stdin"
    if [ -f "$STUB/prune.said" ]; then cat "$STUB/prune.said" >&2; exit 1; fi
    [ -f "$STUB/repo.after.cleanup" ] && cp "$STUB/repo.after.cleanup" "$STUB/free.repo"
    [ -f "$STUB/host.after.cleanup" ] && cp "$STUB/host.after.cleanup" "$REPO_UNDER_TEST/data/power/host.json"
    printf '%s\\n' "machine prune — applied" "stopped containers: removed 0 left behind; kept 3 that are started again" \\
      "images: removed 2, about 86 MB of their own layers by the engine's estimate" "  old/app:1  43 MB  no container uses it" \\
      "kept as rollback: 4" "build cache: removed 12 records, 1.71 GB" "disk free: 6.10 GB → 7.19 GB (1.09 GB measured)" ;;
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
         host: dict | None = None, drive_gb: int | None = None, machine: bool = False, app: bool = False,
         after_cleanup: int | None = None, host_after: dict | None = None,
         prune_said: str = "") -> tuple[str, list[str]]:
    with tempfile.TemporaryDirectory() as t:
        base = pathlib.Path(t).resolve()   # the physical path: lib.sh resolves REPO_ROOT with pwd -P
        stub, repo = base / "stub", base / "repo"
        (stub / "bin").mkdir(parents=True)
        (stub / "engine-root").mkdir()
        repo.mkdir()
        if host is not None:   # what the Windows side wrote (platform-disk-facts.ps1)
            (repo / "data" / "power").mkdir(parents=True)
            (repo / "data" / "power" / "host.json").write_text(json.dumps(host))
        if machine or app:     # the machine app is enabled here: its make-room hook and the prune.py it pipes in
            hooks = repo / "platform-base" / "machine" / "hooks"
            hooks.mkdir(parents=True)
            (hooks.parent / "prune.py").write_text(PRUNE_PY)
            shutil.copy(REPO / "platform-base" / "machine" / "hooks" / "make-room", hooks / "make-room")
            (repo / "scripts").symlink_to(REPO / "scripts")    # the hook sources its checkout's lib.sh
            env = {"DGO_APPS_SNAPSHOT": "platform-base machine", **(env or {})}
        if machine:            # …and its container is up
            (stub / "machine").write_text("")
        if after_cleanup is not None:
            (stub / "repo.after.cleanup").write_text(f"{after_cleanup}\n")
        if host_after is not None:
            (stub / "host.after.cleanup").write_text(json.dumps(host_after))
        if prune_said:
            (stub / "prune.said").write_text(prune_said + "\n")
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
        if (stub / "prune.stdin").exists():   # what was piped into the container: the checkout's prune.py, whole
            calls.append("piped=" + ("prune.py" if (stub / "prune.stdin").read_text() == PRUNE_PY else "something else"))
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
check("WSL, C: full, any other heavy job (stage one): the rebuildable given back first, then started with the drive said",
      "rc=0" in out and "starts while C: 15 GiB free (97 % used)" in out
      and prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"], out + "\n".join(calls))
out, calls = case(865, 865, env=WSL, host=hp(free=7 * GIB))
check("WSL, C: under the danger floor (7 of 8 GiB): refused for every caller, once the rebuildable was given back (DGO-4814)",
      "rc=1" in out and "is not started: only 7 GiB free on C:" in out and "danger floor of 8 GiB" in out
      and prunes(calls) == ["image prune -f", "builder prune -f --keep-storage 10GB"], out + "\n".join(calls))
out, _ = case(865, 865, env=WSL, host=hp(free=8 * GIB))
check("…at 8 GiB: started, with the drive said", "rc=0" in out and "starts while C: 8 GiB free" in out, out)
out, _ = case(865, 865, env=WSL, host=hp(free=11 * GIB), dotenv="DGO_DISK_WSL_DANGER_GB=12\n")
check("…the danger floor from .env (12): 11 GiB refused", "rc=1" in out and "danger floor of 12 GiB" in out, out)
out, _ = case(865, 865, env=WSL, host=hp(), drive_gb=3)
check("…the drive read where it is mounted: 3 GiB refused", "rc=1" in out and "only 3 GiB free on C:" in out, out)
out, _ = case(3, 865, env=WSL, host=hp(free=3 * GIB))
check("…also where the drive is no emptier than what disk_free_gb read (/mnt/c mounted: both say 3)",
      "rc=1" in out and "danger floor" in out, out)
out, _ = case(865, 865, env={**WSL, "DGO_DISK_MIN_GB": "5"}, host=hp(free=6 * GIB))
check("…and above an ordinary floor set lower (5): 6 GiB refused", "rc=1" in out and "danger floor" in out, out)
out, _ = case(865, 865, env={**WSL, "DGO_ALLOW_ROLLBACK": "1"}, host=hp(free=3 * GIB))
check("…going back on purpose is let through", "rc=0" in out and "danger floor" not in out, out)
out, _ = case(865, 865, env={**WSL, "DGO_HEAVY": "off"}, host=hp(free=2 * GIB),
              script='compose_admit build web; echo "rc=$?"; compose_admit up -d web; echo "recreate=$?"')
check("…a build through compose is refused, a recreate never", "rc=1" in out and "recreate=0" in out, out)
out, calls = case(865, 865, env={"DGO_DISK_ENFORCE": "1", "DGO_DISK_WSL_ENFORCE": "1"}, host=hp())
check("not WSL: unchanged — admitted on its own disk, the drive never read", "rc=0" in out and "C:" not in out
      and not prunes(calls), out + "\n".join(calls))
out, calls = case(865, 865, env={**FOLLOW, "DGO_DISK_MIN_GB": "0"}, host=hp())
check("DGO_DISK_MIN_GB=0 turns the drive's floor off too", "rc=0" in out and not prunes(calls), out)


# ── THE DECLARED CLEANUP BEFORE ANY WARNING (DGO-3625, msg 5676) ────────────────────────────────────────────────────
# Still under the floor once the rebuildable was given back: the machine container's prune.py (`dgo machine prune
# --apply`) runs — every image no container uses but each app's newest rollback tag, leftover containers, the build
# cache — and what it freed is said; only then the warning or the refusal. The HP on 2026-12-17: C: at 5.97 GB, and
# every build that day started under the floor with nothing given back.
def cleanups(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith(("exec ", "piped="))]


def execs(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith("exec ")]


def at(out: str, *words: str) -> list[int]:
    return [out.find(w) for w in words]


AFTER = "after the declared cleanup"      # the before/after line: said only when room was made
out, calls = case(3, 865, machine=True)
ex = execs(calls)
check("under the floor after the rebuildable: the declared cleanup runs once, after the two prunes, with --apply",
      "rc=0" in out and len(ex) == 1 and ex[0].startswith("exec -i m1 python - --apply --held-by=")
      and "piped=prune.py" in calls and calls.index("builder prune -f --keep-storage 10GB") < calls.index(ex[0]),
      out + "\n".join(calls))
w = at(out, "giving back dangling images", "the declared cleanup runs", "images: removed 2", "build cache: removed 12",
       "disk free: 6.10 GB → 7.19 GB", "free space before 'a build': 3 → 3 GiB", "starts with only 3 GiB")
check("…what it freed is said, the space before and after, and only then the warning", -1 not in w and w == sorted(w), out)
check("…its summary, not its list of images", "old/app:1" not in out and "kept as rollback" not in out, out)
out, calls = case(3, 865, machine=True, after_cleanup=30)
check("the cleanup made room: admitted, no warning", "rc=0" in out and "3 → 30 GiB" in out and "starts with only" not in out
      and cleanups(calls), out)
out, calls = case(3, 865, machine=True, env=ENFORCE)
check("enforced and still under it after the cleanup: refused — once the cleanup ran",
      "rc=1" in out and "is not started" in out and cleanups(calls)
      and out.find("the declared cleanup runs") < out.find("is not started"), out + "\n".join(calls))
out, calls = case(50, 865, machine=True)
check("above the floor: no cleanup, the machine container never asked", "rc=0" in out and not cleanups(calls)
      and not any(c.startswith("ps ") for c in calls), out + "\n".join(calls))
out, calls = case(3, 865, machine=True, after_prune=40)
check("the rebuildable was enough: no cleanup", "rc=0" in out and not cleanups(calls), out + "\n".join(calls))
out, calls = case(3, 865, app=True)
check("no machine container running: said, and the job goes on as before (the warning)", "rc=0" in out
      and "no machine container is running" in out and "starts with only 3 GiB" in out and not cleanups(calls)
      and AFTER not in out, out)
out, calls = case(3, 865)
check("no app on this office makes room (no hooks/make-room): said, and the job goes on as before",
      "rc=0" in out and "no app on this office makes room before 'a build'" in out and "starts with only 3 GiB" in out
      and not cleanups(calls) and AFTER not in out, out)
out, calls = case(3, 865, machine=True, script='set -e; disk_admit "a build"; echo "rc=$?"', prune_said="boom")
check("a caller under set -e is not ended by a cleanup that did not run", "rc=0" in out and "did not run: boom" in out, out)
OFF = ("machine prune: this office turned it off (-docker_prune_keep_rollback in MACHINE_CLEANUP_ALLOWED_ACTIONS) — "
       "nothing was removed")
out, calls = case(3, 865, machine=True, prune_said=OFF)
check("an office that turned it off: said in its own words, and the job goes on as before — no before/after claimed",
      "rc=0" in out and "did not run: " + OFF in out and "starts with only 3 GiB" in out and AFTER not in out, out)
BUSY = ("machine prune: the heavy-work slot is held (compose build web | pid 7 on dell | since 22:40), and not by the job "
        "that asked (99@hp-dgo): an image it just made may not have its container yet — nothing was removed")
out, calls = case(3, 865, machine=True, prune_said=BUSY, env=ENFORCE)
check("another job's slot: said, and refused as before where enforced", "rc=1" in out and "pid 7 on dell" in out
      and "is not started" in out and AFTER not in out, out)

# at most once in DGO_MAKE_ROOM_EVERY_S: a cleanup before every build of a day under the floor makes each build cold
STAMP = 'mkdir -p "$REPO_ROOT/data/.locks"; echo $(( $(date +%s) - 600 )) > "$REPO_ROOT/data/.locks/make-room.stamp"; '
out, calls = case(3, 865, machine=True, script=STAMP + 'disk_admit "a build"; echo "rc=$?"')
check("room made 10 min ago: not again — said, the rebuildable still given back, then the warning",
      "rc=0" in out and "room was made 10 min ago" in out and not cleanups(calls) and AFTER not in out
      and "builder prune -f --keep-storage 10GB" in calls and "starts with only 3 GiB" in out, out + "\n".join(calls))
out, calls = case(3, 865, machine=True, script=STAMP + 'DGO_MAKE_ROOM_EVERY_S=300 disk_admit "a build"; echo "rc=$?"')
check("…past its window (DGO_MAKE_ROOM_EVERY_S): it runs", "rc=0" in out and len(execs(calls)) == 1, out)
out, calls = case(3, 865, machine=True, script='disk_admit "a build" 2>/dev/null; unset DGO_DISK_ADMITTED; '
                  'disk_admit "the next build"; echo "rc=$?"')
check("a cleanup that made room starts the window: the next job's admission does not run it again",
      "rc=0" in out and len(execs(calls)) == 1 and "room was made 0 min ago" in out, out + "\n".join(calls))
out, calls = case(3, 865, machine=True, prune_said=OFF, script='disk_admit "a build" 2>/dev/null; unset DGO_DISK_ADMITTED; '
                  'disk_admit "the next build"; echo "rc=$?"')
check("…one that did not run starts none: the next job asks again", len(execs(calls)) == 2, "\n".join(calls))

# the caller's own hold: the pid and host heavy_admit wrote on the holder line go with it, and prune.py reads them so
HOLD = 'DGO_HEAVY_MIN_MB=0 DGO_HEAVY_HOST_MIN_MB=0 heavy_admit "a build" 2>/dev/null; '
out, calls = case(3, 865, machine=True, script=HOLD + 'disk_admit "a build"; echo "rc=$?"; '
                  'echo "holder=$(cat "$REPO_ROOT/data/.locks/heavy.holder")"')
held = next((c.split("--held-by=", 1)[1] for c in calls if "--held-by=" in c), "")
holder = next((l.split("holder=", 1)[1] for l in out.splitlines() if l.startswith("holder=")), "")
check("inside its own hold, the job passes the pid and host heavy_admit wrote (--held-by=<pid>@<host>)",
      "rc=0" in out and held and f"| pid {held.split('@')[0]} on {held.split('@', 1)[1]} |" in holder, out + "\n".join(calls))
check("…and prune.py takes that line as the caller's own hold, and a pid one off as someone else's",
      prune.own_hold({"held": True, "holder": holder}, held)
      and not prune.own_hold({"held": True, "holder": holder}, f"{int(held.split('@')[0]) + 1}@{held.split('@', 1)[1]}"),
      f"holder={holder} held-by={held}")
out, calls = case(3, 865, machine=True, script='DGO_HEAVY_PID=4242 disk_admit "a build"; echo "rc=$?"; '
                  'echo "holder=$(cat "$REPO_ROOT/data/.locks/heavy.holder")"')
held = next((c.split("--held-by=", 1)[1] for c in calls if "--held-by=" in c), "")
holder = next((l.split("holder=", 1)[1] for l in out.splitlines() if l.startswith("holder=")), "")
check("not inside a hold (the follow asks before its take holds one): a hold is taken for the cleanup alone, its pid goes",
      "rc=0" in out and held and not held.startswith("4242@") and holder.startswith("make room before 'a build'")
      and prune.own_hold({"held": True, "holder": holder}, held), out + "\n".join(calls))
OTHER = ('mkdir -p "$REPO_ROOT/data/.locks"; ( exec 9>>"$REPO_ROOT/data/.locks/heavy"; flock 9; '
         'echo "compose build web | pid 7 on dell | since 22:40" > "$REPO_ROOT/data/.locks/heavy.holder"; sleep 4 ) & '
         'sleep 1; ')
out, calls = case(3, 865, machine=True, script=OTHER + 'disk_admit "a build"; echo "rc=$?"; wait')
check("…another job holds the slot: no cleanup beside its build — said, never waited for, then the warning",
      "rc=0" in out and "another job holds the heavy-work slot (compose build web | pid 7 on dell" in out
      and not cleanups(calls) and AFTER not in out and "starts with only 3 GiB" in out, out + "\n".join(calls))
out, calls = case(3, 865, machine=True, script='DGO_HEAVY_HELD=1 disk_admit "a build"; echo "rc=$?"')
check("a gate run's hold (DGO_HEAVY_HELD, no DGO_HEAVY_PID): no slot taken, no --held-by — prune.py reads it as Busy",
      "rc=0" in out and execs(calls) == ["exec -i m1 python - --apply"], out + "\n".join(calls))

# …and under WSL, on the Windows drive: the rebuildable, then the cleanup, then the line or the refusal
out, calls = case(865, 865, env={**WSL, "DGO_DISK_ENFORCE": "1"}, host=hp(), machine=True)
w = at(out, "giving back dangling images and build cache before 'a build'", "the declared cleanup runs",
       "C: before 'a build': 15 → 15 GiB free", "starts while C: 15 GiB free")
check("WSL, C: full, any heavy job: the rebuildable, then the cleanup, C: before and after, then the line",
      "rc=0" in out and -1 not in w and w == sorted(w) and cleanups(calls), out + "\n".join(calls))
out, calls = case(865, 865, env={**WSL, "DGO_DISK_ENFORCE": "1"}, host=hp(), machine=True, host_after=hp(free=40 * GIB))
check("…the cleanup gave C: its room back: admitted, no line", "rc=0" in out and "15 → 40 GiB" in out
      and "starts while" not in out, out)
out, calls = case(865, 865, env=FOLLOW, host=hp(), machine=True)
check("the follow's take, C: still full after the cleanup: refused, once the cleanup ran",
      "rc=1" in out and "is not started: C: 15 GiB" in out and cleanups(calls)
      and out.find("the declared cleanup runs") < out.find("is not started"), out + "\n".join(calls))
out, calls = case(12, 865, env=WSL, host=hp(free=10 * GIB), machine=True)
check("the disk and C: both short: one cleanup, not two — and both said", "rc=0" in out
      and "starts with only 12 GiB" in out and "starts while C: 10 GiB free" in out
      and len(execs(calls)) == 1 and calls.count("builder prune -f --keep-storage 10GB") == 1, out + "\n".join(calls))

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
