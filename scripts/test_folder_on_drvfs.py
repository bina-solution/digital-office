#!/usr/bin/env python3
"""test_folder_on_drvfs — a DGO folder on the Windows drive is named, and the way off it is given (DGO-2778).

Holds:
  * folder_on_drvfs (scripts/lib.sh) names drvfs as `stat -f` reports it under WSL — v9fs, measured on the HP's C:\\
    folder on 2026-12-03 — and 9p and drvfs, and nothing for the distro's own ext4 or an empty answer; off WSL (no
    «microsoft» in the kernel's release, as here) it says nothing at all;
  * `dgo run` says the one command — `dgo.cmd home move` — when it does;
  * both installers' Windows branch (packaging/install.sh and the site's copy) end on `dgo.cmd home move`, after
    `dgo.cmd run`, and say why.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
fails = 0


def check(name, ok, got=""):
    global fails
    print(("  ok   " if ok else "  FAIL ") + name + ("" if ok else f"  — got {got!r}"))
    fails += 0 if ok else 1


def fn(env_fs=None):
    """folder_on_drvfs, cut out of lib.sh and run alone; env_fs None = no stand-in (this machine's own answer)."""
    body = subprocess.run(["sed", "-n", "/^folder_on_drvfs() {/,/^}/p", str(REPO / "scripts/lib.sh")],
                          capture_output=True, text=True, check=True).stdout
    env = {k: v for k, v in os.environ.items() if k != "DGO_FOLDER_FS_TEST"}
    env["REPO_ROOT"] = str(REPO)
    if env_fs is not None:
        env["DGO_FOLDER_FS_TEST"] = env_fs
    p = subprocess.run(["bash", "-c", "set -euo pipefail\n" + body + "\nfolder_on_drvfs; echo \"rc=$?\""],
                       capture_output=True, text=True, env=env)
    return p.stdout


for kind in ("v9fs", "9p", "drvfs", "virtiofs"):
    check(f"the Windows drive as {kind} is named", fn(kind) == f"{kind}\nrc=0\n", fn(kind))
for kind in ("ext2/ext3", "", "tmpfs", "overlayfs"):
    check(f"{kind or 'an empty answer'} is not the Windows drive, and is not an error", fn(kind) == "rc=0\n", fn(kind))
wsl = "microsoft" in Path("/proc/sys/kernel/osrelease").read_text(errors="replace").lower() \
    if Path("/proc/sys/kernel/osrelease").exists() else False
if not wsl:
    check("off WSL nothing is said, whatever the folder is on", fn() == "rc=0\n", fn())
else:
    # this machine's own answer, read the way the function reads it: an office still on C: is named, never a failure
    own = subprocess.run(["stat", "-f", "-c", "%T", str(REPO)], capture_output=True, text=True).stdout.strip()
    want = (own + "\n" if own in ("9p", "v9fs", "drvfs", "virtiofs") else "") + "rc=0\n"
    check(f"on WSL, this checkout ({own}) is named only if it is the Windows drive", fn() == want, fn())
    # …and the real path — the kernel's release and `stat -f` — with stat answering as the HP's C: did
    with tempfile.TemporaryDirectory() as t:
        Path(t, "stat").write_text("#!/bin/sh\necho v9fs\n"); Path(t, "stat").chmod(0o755)
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{t}:{old_path}"
        try:
            check("on WSL, a folder stat calls v9fs is named through the real path", fn() == "v9fs\nrc=0\n", fn())
        finally:
            os.environ["PATH"] = old_path

dgo = (REPO / "dgo").read_text(encoding="utf-8")
check("dgo run says the one command when the folder is on the Windows drive",
      '_wfs="$(folder_on_drvfs)"' in dgo and "dgo.cmd home move" in dgo.split('_wfs="$(folder_on_drvfs)"', 1)[1][:400])

for rel in ("packaging/install.sh", "digital-office/website/site/install.sh"):
    with tempfile.TemporaryDirectory() as t:
        shim = Path(t, "uname")
        shim.write_text("#!/bin/sh\necho MINGW64_NT-10.0-19045\n")
        shim.chmod(0o755)
        env = dict(os.environ, PATH=f"{t}:{os.environ.get('PATH', '')}", HOME=t)
        out = subprocess.run(["bash", str(REPO / rel)], capture_output=True, text=True, env=env, timeout=60)
    text = out.stdout + out.stderr
    run_at, move_at = text.find("dgo.cmd run"), text.find("dgo.cmd home move")
    check(f"{rel}: on Windows it ends on dgo.cmd home move, after dgo.cmd run, and exits 0",
          out.returncode == 0 and 0 <= run_at < move_at, text)
    check(f"{rel}: …and says why", "WSL's own disk" in text, text)

print("test_folder_on_drvfs: " + ("PASS" if not fails else f"{fails} FAILED"))
sys.exit(1 if fails else 0)
