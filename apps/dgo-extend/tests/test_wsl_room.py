#!/usr/bin/env python3
"""test_wsl_room — a WSL office's free space is the Windows drive's, wherever a step asks for room (DGO-4813).

`/` in a WSL distro said 801 GB free while the C: that holds its virtual disk had 4.8. The steps' own shell runs here,
with `df` and the kernel's words stood in for: WSL with a full C:, WSL with no C: mounted, and a plain Linux machine;
and a backup store on a disk of its own, which C: says nothing of.

Run: python3 apps/dgo-extend/tests/test_wsl_room.py
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import converge  # noqa: E402
import move      # noqa: E402

DF = r"""#!/bin/sh
u=1; [ "$1" = -PB1 ] && u=1048576
echo 'Filesystem blocks Used Available Capacity Mounted on'
for a in "$@"; do case "$a" in
  /|/root|/var/lib/docker) echo "/dev/sdc $((1031019 * u)) $((159314 * u)) $((819261 * u)) 17% /";;
  /mnt/store) echo "/dev/sdd $((400000 * u)) $((100000 * u)) $((300000 * u)) 25% /mnt/store";;
  /mnt/c) if [ "$HAS_C" = 1 ]; then echo "C:\ $((487133 * u)) $((482328 * u)) $((4805 * u)) 99% /mnt/c"
          else echo "/dev/sdc $((1031019 * u)) $((159314 * u)) $((819261 * u)) 17% /"; fi;;
  /mnt/d) echo "D:\ $((900000 * u)) $((400000 * u)) $((500000 * u)) 45% /mnt/d";;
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
ON_D = r'{"os":"windows","vhdx_path":"\\?\D:\WSL\ext4.vhdx","swap_vhdx_path":"C:\t\swap.vhdx"}'


def run(script: str, wsl: int, has_c: int, shell: str = "bash", fact: str = "") -> str:
    with tempfile.TemporaryDirectory() as d:
        for name, body in (("df", DF), ("grep", GREP % shutil.which("grep")),
                           ("cat", CAT % shutil.which("cat")), ("docker", "#!/bin/sh\nexit 1\n")):
            Path(d, name).write_text(body)
            Path(d, name).chmod(0o755)
        env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "WSL": str(wsl), "HAS_C": str(has_c),
               "FACT": fact}
        return subprocess.run([shell, "-c", script], env=env, capture_output=True, text=True, timeout=30).stdout


def line(text: str, start: str) -> str:
    return next(x for x in text.splitlines() if x.startswith(start))


def store_room(uid: int) -> str:
    """The very command step_offsite sends a store reached as `uid` (root, or a user of docker's), off the wire."""
    sent = []

    class Asked(Exception):
        pass

    def exec_on(machine, cmd, timeout=120, stdin=None):
        if "df -PB1" in cmd:
            sent.append(cmd)
            raise Asked
        return {"code": 0, "stdout": f"STORE_UID={uid}\n" if "STORE_UID=" in cmd else "ready\n"}
    kept = {n: getattr(converge, n) for n in ("exec_on", "must", "wait_detached", "start_detached",
                                                "_offsite_key")}
    try:
        converge.exec_on = exec_on
        converge.must = lambda *a, **k: "KEPT=3\n"
        converge.start_detached = lambda *a, **k: None
        converge._offsite_key = lambda *a, **k: ("k" * 64, "")
        converge.wait_detached = lambda *a, **k: (
            "OFFSITE_STAMP=20261022-224700\nOFFSITE_FILE=x-20261022-224700.tar.enc\nOFFSITE_BYTES=123\n"
            f"OFFSITE_SHA={'a' * 64}\n")
        office = {"id": "x", "path": "/opt/o", "machine": "m", "offsite_to": "s"}
        try:
            converge.step_offsite(office, {}, lambda ln: None)
        except Asked:
            pass
    finally:
        for n, f in kept.items():
            setattr(converge, n, f)
    return sent[0]


def move_refuses(avail: str, size: int) -> bool:
    """The move's own preflight, with this machine's room and the app's size given."""
    stand = {"_app_dir": lambda app: "apps/x", "_tree_at": lambda *a: "t", "_dirty_app_files": lambda *a: [],
             "_app_volumes": lambda *a: ["v"], "_dest_project": lambda *a: "p",
             "_exec": lambda m, c, *a: f"{size}\n" if c.startswith("du ") else f"avail={avail}\n"}
    kept = {n: getattr(move, n) for n in stand}
    try:
        for n, f in stand.items():
            setattr(move, n, f)
        move._step_preflight({"id": "x", "machine": "m", "path": "/o"}, "x",
                  {"enabled_apps": ["x"], "home_commit": "c", "machine_record": {"memory": {}, "disk": {}}}, lambda ln: None)
        return False
    except move.MoveFailed as e:
        if "אין מקום כאן" not in str(e.args[0] if e.args else e):
            raise
        return True
    finally:
        for n, f in kept.items():
            setattr(move, n, f)


def main() -> int:
    fail, mb = [], 1048576
    backup = converge.CAP_ROOM + line(converge.BACKUP, "free_mb=") + '\necho "$free_mb"'
    setup = (HERE / "office-setup.sh").read_text(encoding="utf-8")
    setup = 'set -euo pipefail\nf() {\n' + re.search(r'  local win="" at=""\n.*?DISK_FREE_MB.*?\n', setup, re.S).group(0) + "}\nf"
    root, user = store_room(0), store_room(1000)
    for wsl, has_c, free, what in ((1, 1, 4805, "WSL, the drive under it"), (1, 0, 819261, "WSL with no C: mounted"),
                                   (0, 1, 819261, "plain Linux")):
        for shell in ("sh", "bash"):
            got = {"the machine's facts": converge.parse_facts(run(converge.CAP_ROOM + line(
                       converge.FACTS, 'echo "disk_free_gb='), wsl, has_c, shell)).get("disk_free_gb"),
                   "the backup's room": run(backup, wsl, has_c, shell).strip(),
                   "the move's room here": converge.parse_facts(run(move.LOCAL_ROOM, wsl, has_c, shell)).get("avail"),
                   "the store's room": run(root, wsl, has_c, shell).strip(),
                   "a docker user's store": run(user, wsl, has_c, shell).strip()}
            want = {"the machine's facts": str((free + 1023) // 1024), "the backup's room": str(free),
                    "the move's room here": str(free), "the store's room": str(free * mb),
                    "a docker user's store": f"/dev/sdc {free * mb}"}
            fail += [f"{what}, {shell}: {k} is {got[k]!r}, not {want[k]!r}" for k in want if got[k] != want[k]]
        got = run(setup, wsl, has_c).strip()
        if got != f"DISK_FREE_MB={free}":
            fail.append(f"{what}: office-setup says {got!r}, not {free}")
    rows = run(converge.CAP_ROOM + "df -PB1 /var/lib/docker /mnt/store | awk 'NR>1{print $1, $4}' | cap_room -PB1", 1, 1)
    if rows.split() != ["/dev/sdc", str(4805 * mb), "/dev/sdd", str(300000 * mb)]:
        fail.append(f"a store on its own disk is not judged by C:: {rows!r}")
    for what, script, want in (("cap_room", backup, "500000"), ("office-setup", setup, "DISK_FREE_MB=500000")):
        got = run(script, 1, 1, fact=ON_D).strip()
        if got != want:
            fail.append(f"{what}: a distro whose disk is on D: is judged by D:, not {got!r}")
    # the move: 700 MB is less than a 5 GB app needs (it read as «0 GB, unknown» and went on), 1.9 GB holds a 0.9 GB one
    for avail, size, refused in (("700", 5 << 30, True), ("0", 1 << 20, True), ("1945", 1700 << 20, True),
                                 ("1945", 943718400, False), ("", 5 << 30, False)):
        if move_refuses(avail, size) != refused:
            fail.append(f"a move of {size >> 20} MB with «{avail}» MB free: refused must be {refused}")
    print("\n".join(fail) or "ok: six places that ask for room, three machines, a store on its own disk, D:, a move")
    return 1 if fail else 0


def test_wsl_room() -> None:
    assert main() == 0


if __name__ == "__main__":
    sys.exit(main())
