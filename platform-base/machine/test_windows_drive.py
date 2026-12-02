#!/usr/bin/env python3
"""test_windows_drive.py — on WSL the overview names the Windows drive its virtual disk and swap live on (group msg 2308,
msg 2300).

The HP's «מחשבים» read the WSL root, 16% with 847 GB free, while C: — where that disk and the swap are files — was 91%.
`_windows_drive()` is pinned here: nothing off WSL, nothing when the drive is the root's own folder, and on a WSL machine
whose drive is mounted (the machine image on the HP) its use under the label «C:».

    python3 platform-base/machine/test_windows_drive.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


real_root, real_version = app.HOST_ROOT, app.PROC_VERSION
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "mnt" / "c").mkdir(parents=True)
    linux, wsl = root / "version-linux", root / "version-wsl"
    linux.write_text("Linux version 6.8.0-49-generic (buildd@lcy02-amd64-103)\n")
    wsl.write_text("Linux version 5.15.146.1-microsoft-standard-WSL2 (root@65c757a075e2)\n")
    app.HOST_ROOT = root

    app.PROC_VERSION = linux
    check(app._windows_drive() is None, "a machine that is not WSL has no Windows drive")
    app.PROC_VERSION = wsl
    check(app._windows_drive() is None, "on WSL, a drive folder on the root's own disk is not a drive (nothing mounted)")
    app.PROC_VERSION = root / "no-such-file"
    check(app._windows_drive() is None, "an unreadable kernel line is an answer of nothing, never an error")

    app.HOST_ROOT, app.PROC_VERSION = real_root, real_version
    on_wsl = real_version.exists() and "microsoft" in real_version.read_text().lower()
    mounted = (real_root / app.WINDOWS_DRIVE).is_dir() and \
        (real_root / app.WINDOWS_DRIVE).stat().st_dev != real_root.stat().st_dev
    if on_wsl and mounted:
        got = app._windows_drive() or {}
        check(got.get("label") == "C:" and got.get("total", 0) > 0 and 0 <= got.get("percent", -1) <= 100,
              f"on this WSL machine the overview reads C: ({got.get('percent')}% of {got.get('total', 0) >> 30} GB)")
        check("windows" in app._storage_overview(), "the storage overview carries it beside the root")
    else:
        print("SKIP the live drive: this machine is not WSL with a Windows drive mounted")

print(f"\n{len(FAIL)} failing" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
