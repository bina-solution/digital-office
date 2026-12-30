#!/usr/bin/env python3
"""test_wsl_disk — under WSL the disk a machine reports is the Windows drive, not the virtual disk's claim (DGO-4813).

On the HP `/` said 801 GB free while the C: that holds it had 4.8. The probe's own shell runs here, with `df` and the
kernel's words stood in for: WSL with a fuller C:, WSL with no C: mounted, WSL whose disk is on D:, and plain Linux.

Run: python3 tests/test_wsl_disk.py   (from apps/computers)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("COMPUTERS_DATA", tempfile.mkdtemp(prefix="computers-test-"))

import app  # noqa: E402

DF = r"""#!/bin/sh
echo 'Filesystem 1048576-blocks Used Available Capacity Mounted on'
for a in "$@"; do case "$a" in
  /) echo '/dev/sdc 1031019 159314 819261 17% /';;
  /mnt/c) if [ "$HAS_C" = 1 ]; then echo 'C:\ 487133 482328 4805 99% /mnt/c'; else echo '/dev/sdc 1031019 159314 819261 17% /'; fi;;
  /mnt/d) echo 'D:\ 900000 400000 500000 45% /mnt/d';;
esac; done
"""
GREP = r"""#!/bin/sh
for a in "$@"; do [ "$a" = /proc/version ] && { [ "$WSL" = 1 ]; exit; }; done
exec %s "$@"
"""
#: the office's own facts, where a machine has them: which drive holds the distro's disk
CAT = r"""#!/bin/sh
case "$*" in *host.json*) [ -z "$FACT" ] || echo "$FACT"; exit;; esac
exec %s "$@"
"""
ON_D = r'{"os":"windows","vhdx_path":"D:\\WSL\\ext4.vhdx","swap_vhdx_path":"C:\\t\\swap.vhdx"}'


def disk(wsl: int, has_c: int, fact: str) -> tuple[dict, str]:
    with tempfile.TemporaryDirectory() as d:
        for name, body in (("df", DF), ("grep", GREP % shutil.which("grep")),
                           ("cat", CAT % shutil.which("cat"))):
            Path(d, name).write_text(body)
            Path(d, name).chmod(0o755)
        env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "WSL": str(wsl), "HAS_C": str(has_c),
               "FACT": fact}
        out = subprocess.run(["sh", "-c", app.PROBE_SH], env=env, capture_output=True, text=True, timeout=30).stdout
        line = "\n".join(x for x in app.AUDIT_SH.splitlines() if x.startswith(("win_at=", "disk_at=")))
        rest = next(x for x in app.AUDIT_SH.splitlines() if x.startswith('echo "disk_used_pct='))
        pct = subprocess.run(["sh", "-c", line + "\n" + rest], env=env, capture_output=True, text=True, timeout=30).stdout
    return app.parse_disk(json.loads(out)["disk"]), pct.strip()


def main() -> int:
    mb, fail = 1024 * 1024, []
    for wsl, has_c, fact, free, used, what in (
            (1, 1, "", 4805, "99", "WSL: the drive under the virtual disk"),
            (1, 1, ON_D, 500000, "45", "WSL whose disk is on D:: D:, not the full C:"),
            (1, 0, "", 819261, "17", "WSL with no C: mounted: / as it is"),
            (0, 1, "", 819261, "17", "plain Linux: / as it is")):
        got, pct = disk(wsl, has_c, fact)
        if got["available"] != free * mb or pct != f"disk_used_pct={used}":
            fail.append(f"{what}: {got} / {pct}")
    print("\n".join(fail) or "ok: 4 machines, each by the disk it really has")
    return 1 if fail else 0


def test_wsl_disk() -> None:
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
