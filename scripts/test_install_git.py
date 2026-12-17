#!/usr/bin/env python3
"""test_install_git — the installer installs git on a fresh Debian instead of stopping (DGO-1987, DGO-1984 line 10).
    python3 scripts/test_install_git.py
need_git runs from packaging/install.sh (its last line, `main "$@"`, left out) on a PATH of stubs only: apt-get notes
what it was asked and «installs» git, sudo notes and runs, id says the uid the case wants. Nothing real is installed.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packaging" / "install.sh"

STUBS = {
    "apt-get": '#!/bin/bash\necho "apt-get $*" >> "$LOG"\n'
               'case " $* " in *" install "*) printf \'#!/bin/bash\\n\' > "$BIN/git" && chmod +x "$BIN/git" ;; esac\n'
               'exit 0\n',
    "sudo": '#!/bin/bash\necho "sudo $*" >> "$LOG"\nexec "$@"\n',
    "id": '#!/bin/bash\necho "$UID_IS"\n',
    "apt-get-fails": '#!/bin/bash\necho "apt-get $*" >> "$LOG"\necho "E: Could not get lock" >&2\nexit 100\n',
}


def run(system: str, uid: str, tools=("apt-get", "sudo", "id"), git=False):
    with tempfile.TemporaryDirectory() as d:
        b = Path(d, "bin")
        b.mkdir()
        for name in tools:
            Path(b, name.replace("-fails", "")).write_text(STUBS[name])
            Path(b, name.replace("-fails", "")).chmod(0o755)
        Path(b, "env").symlink_to("/usr/bin/env")
        if git:
            Path(b, "git").write_text("#!/bin/bash\n")
            Path(b, "git").chmod(0o755)
        log = Path(d, "log")
        log.touch()
        body = "\n".join(SOURCE.read_text().rstrip("\n").split("\n")[:-1])     # all of it but `main "$@"`
        script = body + '\nneed_git "%s"\necho GIT_OK\n' % system
        p = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=30,
                           env={"PATH": str(b), "LOG": str(log), "BIN": str(b), "UID_IS": uid, "HOME": d})
        return p.returncode, p.stdout + p.stderr, log.read_text()


def main() -> int:
    bad = []

    def want(cond, what):
        if not cond:
            bad.append(what)

    rc, out, log = run("Linux", "0")
    want(rc == 0 and "GIT_OK" in out, "root on Debian: git installed and the install goes on (%d: %s)" % (rc, out))
    want("apt-get -o DPkg::Lock::Timeout=120 install -y -qq git" in log and "sudo" not in log,
         "root: apt-get directly, no sudo (%s)" % log)
    rc, out, log = run("Linux", "1000")
    want(rc == 0 and "sudo env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=120 install -y -qq git"
         in log and "through sudo" in out, "a user with sudo: through sudo (%s)" % log)
    rc, out, log = run("Linux", "1000", tools=("apt-get", "id"))
    want(rc == 1 and "git is needed first" in out and not log, "a user without sudo: told, nothing run (%s)" % out)
    rc, out, log = run("Linux", "0", tools=("apt-get-fails", "id"))
    want(rc == 1 and "git could not be installed" in out, "apt-get failing: a clean stop, said (%d: %s)" % (rc, out))
    rc, out, log = run("Darwin", "501")
    want(rc == 1 and "xcode-select" in out and not log, "macOS: told the one command, nothing run (%s)" % out)
    rc, out, log = run("Linux", "0", git=True)
    want(rc == 0 and not log, "git already there: nothing run (%s)" % log)
    for b in bad:
        print("FAIL:", b)
    if not bad:
        print("test_install_git: git is installed on a fresh Debian (root, or sudo); told otherwise; never reinstalled")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
