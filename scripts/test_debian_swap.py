#!/usr/bin/env python3
"""test_debian_swap — a fresh server gets swap from its installer (DGO-1991, DGO-1984 line 14).
    python3 scripts/test_debian_swap.py
ensure_swap runs from debian-install.sh (its last line, `main`, left out) with the machine's facts as files and the
privileged tools as stubs — swapon, fallocate, mkswap, df, id — so nothing on this machine is touched.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "debian-install.sh"

STUBS = {
    "id": '#!/bin/bash\necho 0\n',
    "swapon": '#!/bin/bash\nif [ "$1" = --show ]; then echo -n "$SWAP_ON"; exit 0; fi\necho "swapon $*" >> "$LOG"\n'
              '[ -z "$SWAPON_FAILS" ] || { echo "swapon: Operation not permitted" >&2; exit 1; }\n',
    "swapoff": '#!/bin/bash\necho "swapoff $*" >> "$LOG"\n',
    "systemd-detect-virt": '#!/bin/bash\n[ -n "$CONTAINER" ]\n',
    "fallocate": '#!/bin/bash\necho "fallocate $*" >> "$LOG"\n: > "${@: -1}"\n',
    "mkswap": '#!/bin/bash\necho "mkswap $*" >> "$LOG"\n',
    "df": '#!/bin/bash\nprintf "Filesystem 1024-blocks Used Available Capacity Mounted\\n/dev/sda 1 1 %s 1%% /\\n" '
          '"$FREE_KB"\n',
}


def run(mem_gb=8, free_gb=50, wsl=False, swap_on="", gb=None, fails=False, container=False, there=False):
    with tempfile.TemporaryDirectory() as d:
        top = Path(d)
        b = top / "bin"
        b.mkdir()
        for name, body in STUBS.items():
            (b / name).write_text(body)
            (b / name).chmod(0o755)
        (top / "meminfo").write_text("MemTotal: %d kB\n" % (mem_gb * 1024 * 1024 - 4096))
        (top / "version").write_text("Linux version 6.1 (%s)\n" % ("microsoft-standard-WSL2" if wsl else "debian"))
        fstab, log = top / "fstab", top / "log"
        fstab.write_text("UUID=x / ext4 defaults 0 1\n")
        log.touch()
        if there:
            (top / "swapfile").write_text("")
        body = "\n".join(SOURCE.read_text().rstrip("\n").split("\n")[:-1])     # all of it but `main`
        env = {"PATH": "%s:/usr/bin:/bin" % b, "LOG": str(log), "SWAP_ON": swap_on,
               "FREE_KB": str(int(free_gb * 1048576)),
               "DGO_SWAP_FILE": str(top / "swapfile"), "DGO_SWAP_FSTAB": str(fstab),
               "DGO_MEMINFO": str(top / "meminfo"), "DGO_PROC_VERSION": str(top / "version"), "HOME": d}
        if gb is not None:
            env["DGO_SWAP_GB"] = str(gb)
        env.update({"SWAPON_FAILS": "1"} if fails else {}, **({"CONTAINER": "1"} if container else {}))
        p = subprocess.run(["/bin/bash", "-c", body + "\nensure_swap\necho SWAP_DONE\n"], capture_output=True,
                           text=True, timeout=30, env=env)
        return (p.returncode, p.stdout + p.stderr, log.read_text(), fstab.read_text(),
                (top / "swapfile").exists())


def main() -> int:
    bad = []

    def want(cond, what):
        if not cond:
            bad.append(what)

    rc, out, log, fstab, _ = run()
    want(rc == 0 and "fallocate -l 4G" in log and "mkswap" in log and "swapon" in log, "8 GB, no swap: 4 GB made (%s)"
         % log)
    want(fstab.count(" none swap sw 0 0") == 1, "kept in fstab, once (%s)" % fstab)
    rc, out, log, _, _ = run(mem_gb=2)
    want("fallocate -l 1G" in log, "2 GB of memory: 1 GB of swap (%s)" % log)
    for case, kw in (("WSL", {"wsl": True}), ("swap already on", {"swap_on": "/swapfile file 2G 0B -2"}),
                     ("DGO_SWAP_GB=0", {"gb": 0}), ("5 GB free", {"free_gb": 5}),
                     ("just under 6 GB free", {"free_gb": 5.99}),
                     ("a container", {"container": True}), ("DGO_SWAP_GB=2G", {"gb": "2G"}),
                     ("a swap file there and off", {"there": True})):
        rc, out, log, fstab, _ = run(**kw)
        want(rc == 0 and "SWAP_DONE" in out and "swapon /" not in log and "fallocate" not in log
             and "swap sw" not in fstab,
             "%s: nothing made, the install goes on (%d: %s / %s)" % (case, rc, out, log))
    rc, out, log, fstab, left = run(fails=True)
    want(rc == 0 and "SWAP_DONE" in out and "could not be turned on" in out and not left and "swap sw" not in fstab,
         "swapon refused: said, the file taken back, the install goes on (%d: %s / left=%s)" % (rc, out, left))
    rc, out, log, _, _ = run(gb=2)
    want("fallocate -l 2G" in log, "DGO_SWAP_GB=2: 2 GB (%s)" % log)
    for b in bad:
        print("FAIL:", b)
    if not bad:
        print("test_debian_swap: a server gets half its memory as swap, up to 4 GB; never under WSL, over swap, "
              "or into the last 2 GB; a refusal never stops the install")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
