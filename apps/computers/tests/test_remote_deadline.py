#!/usr/bin/env python3
"""test_remote_deadline — a command run on a computer ends where it runs when its caller stops waiting.

Found 2026-12-10 (cell 5.10): five `meet flow` readers ran 2.5–3 days on vps1 after their callers had timed out —
ssh_run's timeout killed only the local ssh. remote_deadline wraps the command in the far side's own deadline. Asked
here for real, in this machine's own shell (the far side's shell is the same POSIX shape): the wrapped command keeps
its output, exit code, stdin and quoting; a long one ends at the deadline (124) with its children; a background start
that exits at once is untouched; and ssh_run gives ssh the wrapped line, never the bare one.

Run: python3 tests/test_remote_deadline.py   (from apps/computers)
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("COMPUTERS_DATA", tempfile.mkdtemp(prefix="computers-test-"))

import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def running(text: str) -> list[str]:
    """The pids whose command line holds `text`, from /proc (no pgrep needed), this test's own process left out."""
    out = []
    for p in os.listdir("/proc"):
        if p.isdigit() and int(p) != os.getpid():
            try:
                if text in Path(f"/proc/{p}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace"):
                    out.append(p)
            except OSError:
                pass
    return out


def far(command: str, timeout: int, stdin: bytes = b"", shell: str = "/bin/bash"):
    """What the far side's login shell does with the line ssh hands it."""
    t = time.time()
    p = subprocess.run([shell, "-c", app.remote_deadline(command, timeout)], input=stdin, capture_output=True,
                       timeout=timeout + 30, env={**os.environ, "SHELL": shell})
    return p.returncode, p.stdout.decode(), p.stderr.decode(), time.time() - t


def main() -> int:
    code, out, err, _ = far("echo \"it's $((6*7))\"; echo e >&2; exit 3", 10)
    check((code, out, err) == (3, "it's 42\n", "e\n"), f"output, quoting and exit code as before: {(code, out, err)}")
    code, out, _, _ = far("cat", 10, stdin=b"secret-on-stdin")
    check(out == "secret-on-stdin", f"stdin reaches the command: {out!r}")

    mark = f"remote-deadline-{os.getpid()}"
    code, _, _, took = far(f"sleep 600 & sleep 601 # {mark}", 1)    # a child, and the shell waiting on it
    check(code == 124, f"a command past its deadline ends with timeout's 124: {code}")
    check(took < 1 + app.REMOTE_GRACE_S + 8, f"…at the deadline plus the grace, not later: {took:.1f}s")
    time.sleep(0.5)
    check(not running(mark) and not running("sleep 600"), f"…and its children with it: {running(mark) + running('sleep 600')}")

    code, _, _, took = far("nohup sleep 3 >/dev/null 2>&1 & echo started", 1)
    check(code == 0 and took < 3, f"a background start that exits at once is not held or killed: {code} {took:.1f}s")

    # the second reader of f0ba831f7: the command is in the line ONCE — a 100 KiB one (via.py sends up to 120) still runs
    big = "x" * (100 << 10)
    code, out, err, _ = far(f"printf %s '{big}' | wc -c", 20)
    check(code == 0 and out.strip() == str(100 << 10), f"a 100 KiB command runs: {code} {out.strip()} {err[:120]}")
    line = app.remote_deadline(f"printf %s '{big}'", 20)
    check(len(line) < len(big) + 2000, f"the command is in the line once: {len(line)} bytes for a {len(big)} command")

    # …and where `timeout` is not GNU's (an old BusyBox has no -k, and none kills the group), perl holds the deadline,
    # its own process group killed with the children
    fake = Path(tempfile.mkdtemp()) / "timeout"
    fake.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo 'BusyBox v1.33.1' && exit 0\necho 'unrecognized option: k' >&2; exit 1\n")
    fake.chmod(0o755)
    path_was = os.environ["PATH"]
    os.environ["PATH"] = f"{fake.parent}:{path_was}"
    try:
        mark2 = f"remote-deadline-perl-{os.getpid()}"
        code, _, err, took = far(f"sleep 602 & sleep 603 # {mark2}", 1)
        check(code == 124 and took < 1 + 5 + 8, f"without GNU timeout, perl ends it at the deadline (124): {code} {took:.1f}s {err[:120]}")
        time.sleep(0.5)
        check(not running(mark2) and not running("sleep 602"), f"…with its children: {running(mark2) + running('sleep 602')}")
        code, out, _, _ = far("echo still; exit 7", 10)
        check((code, out) == (7, "still\n"), f"…and a normal command keeps its output and exit code: {(code, out)}")
    finally:
        os.environ["PATH"] = path_was

    seen = {}
    app.ensure_key = lambda: True
    app._key_path_for = lambda secret: "/tmp/k"

    class P:
        returncode, stdout, stderr = 0, b"", b""
    real = app.subprocess.run
    app.subprocess.run = lambda cmd, **kw: (seen.update(cmd=cmd, kw=kw), P())[1]
    try:
        app.ssh_run("c1", "h", 22, "root", {}, "./dgo meet flow", 30)
    finally:
        app.subprocess.run = real
    line = seen["cmd"][-1]
    check(line == app.remote_deadline("./dgo meet flow", 30) and "timeout -k 5 35" in line,
          f"ssh is given the wrapped line: {line[:120]}")
    check(seen["kw"].get("timeout") == 30, "the caller's own timeout is unchanged, and comes first")

    for f in FAIL:
        print("FAIL:", f)
    print("test_remote_deadline:", "FAILED" if FAIL else "OK", f"({len(FAIL)} failing)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
