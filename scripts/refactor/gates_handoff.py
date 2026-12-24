#!/usr/bin/env python3
"""gates_handoff — run a gate run in a throwaway container when the run starts inside the Claude app's sandbox.

WHY. Inside the app (`/proc/self/attr/current` = `claude-desktop//&docker-default`) no process may signal another,
so a deadline set by `timeout` or `subprocess.run(timeout=…)` ends nothing: a hung child holds the office's heavy
slot until heavy-hold's 6 h limit (issue: inside-the-claude-apps-sandbox-timeout-cannot-end-a-process…). The docker
DAEMON is not inside the sandbox: `docker kill <name>` from here is delivered by the daemon, measured 2026-12-15.
So the launcher only polls (sleep is not a signal) and asks the daemon to kill the container at the deadline.

WHAT IT DOES. In the app: take the heavy slot here (the outer process holds it), start one container of the gates
image with the checkout mounted read-write as this uid, run `run-gates.py` in it with the locks marked as held, poll
its state, kill it by name at the deadline, free the slot, and keep the log beside the run. Outside the app: nothing
changes; `run()` returns None and the caller runs in-process as before.

    python3 gates_handoff.py --self-test          # real docker when there is one; `skip` (not pass) when there is none

Environment:
    DGO_GATES_HANDOFF   off | container (default: container inside the app, off elsewhere)
    DGO_GATES_IMAGE     the image (default: the azaria app's image, which has python3, node, git, bash)
    DGO_GATES_DEADLINE  seconds for the whole run (default 3600)
Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import secrets
import subprocess
import sys
import time

ATTR = "/proc/self/attr/current"
DEFAULT_IMAGE = "ghcr.io/bina-solution/digital-office/azaria:latest"
DEFAULT_DEADLINE = 3600
POLL_S = 2.0


def in_app(attr_path: str = ATTR) -> bool:
    """True inside the Claude app's own AppArmor profile (where a signal cannot reach a child)."""
    try:
        with open(attr_path, encoding="utf-8", errors="replace") as f:
            return "claude-desktop" in f.read()
    except OSError:
        return False


def mode() -> str:
    """`container` or `off`. The default is the container inside the app and in-process elsewhere."""
    v = os.environ.get("DGO_GATES_HANDOFF", "")
    if v in ("off", "container"):
        return v
    return "container" if in_app() else "off"


def deadline_s() -> int:
    v = os.environ.get("DGO_GATES_DEADLINE", "")
    return int(v) if v.isdigit() and int(v) > 0 else DEFAULT_DEADLINE


def _docker(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def run_in_container(gate_argv: list[str], checkout: pathlib.Path, image: str | None = None,
                     deadline: int | None = None, name: str | None = None, entrypoint: str = "python3") -> dict:
    """Run `gate_argv` (the args after `python3 scripts/refactor/run-gates.py`) in a container and return the result.

    Result: {name, status: pass|fail|timeout|error, exit, seconds, log, run_dir}. The container is NOT started with
    --rm: its exit code is read with `docker inspect` before it is removed (--rm removes it before we can read it).
    """
    image = image or os.environ.get("DGO_GATES_IMAGE", DEFAULT_IMAGE)
    deadline = deadline or deadline_s()
    name = name or f"gates-{int(time.time())}-{secrets.token_hex(4)}"
    run_dir = checkout / "data" / "gates-runs" / name
    run_dir.mkdir(parents=True, exist_ok=True)
    uid, gid = os.getuid(), os.getgid()
    began = time.monotonic()
    env_pass = ["-e", "DGO_GATES_LOCK_HELD=1", "-e", "DGO_HEAVY_HELD=1", "-e", "DGO_GATES_HANDOFF=off", "-e", "DGO_GATES_IN_CONTAINER=1",
                "-e", "PYTHONIOENCODING=utf-8", "-e", "PYTHONDONTWRITEBYTECODE=1"]
    started = _docker("run", "-d", "--name", name, "--network", "none", "--user", f"{uid}:{gid}",
                      "--cpus", os.environ.get("DGO_GATES_CPUS", "1"),
                      "-v", f"{checkout}:/work", "-w", "/work", *env_pass, "--entrypoint", entrypoint,
                      image, *gate_argv)
    if started.returncode != 0:
        return {"name": name, "status": "error", "exit": None, "seconds": 0.0,
                "log": started.stderr.strip(), "run_dir": str(run_dir)}
    print(f"gates: this run is in container {name} (deadline {deadline} s; log → {run_dir / 'log'})",
          file=sys.stderr, flush=True)
    status, exit_code = "running", None
    try:
        while True:
            if time.monotonic() - began >= deadline:
                _docker("kill", name)                       # the daemon signals; nothing in the sandbox does
                status = "timeout"
                break
            st = _docker("inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", name)
            parts = st.stdout.split()
            if st.returncode == 0 and parts and parts[0] == "exited":
                exit_code = int(parts[1])
                status = "pass" if exit_code == 0 else "fail"
                break
            time.sleep(POLL_S)
        waited = _docker("wait", name)                      # the code after a kill is 137
        if status == "timeout" and waited.stdout.strip().isdigit():
            exit_code = int(waited.stdout.strip())
    finally:
        logs = _docker("logs", name, timeout=120)
        text = (logs.stdout or "") + (logs.stderr or "")
        (run_dir / "log").write_text(text, encoding="utf-8")
        _docker("rm", "-f", name)
    result = {"name": name, "status": status, "exit": exit_code,
              "seconds": round(time.monotonic() - began, 1), "log": str(run_dir / "log"),
              "run_dir": str(run_dir), "deadline": deadline, "image": image}
    (run_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"gates: container {name} → {status} (exit {exit_code}) in {result['seconds']} s", file=sys.stderr,
          flush=True)
    return result


# ── self-test ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _daemon_ok() -> bool:
    try:
        return _docker("version", "--format", "{{.Server.Version}}", timeout=15).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def split_run(args: list) -> tuple:
    """(what argparse reads, the command after --run or None). Everything after --run is the command and never
    argparse's to read: Python 3.13's argparse refuses a REMAINDER that starts with «--» («unrecognized arguments:
    -- bash scripts/ci/gates.sh --fast»), the very line gates.sh hands itself over with, so inside the Claude app
    no gate ran at all (DGO-3618)."""
    if "--run" not in args:
        return args, None
    cut = args.index("--run")
    return args[:cut], args[cut + 1:]


def self_test() -> int:
    import tempfile
    ok = True

    def check(label: bool, text: str) -> None:
        nonlocal ok
        ok = ok and label
        print(f"  [{'ok ' if label else 'FAIL'}] {text}")

    # 1. detection reads the label it is given
    with tempfile.TemporaryDirectory() as d:
        a = pathlib.Path(d, "in")
        a.write_text("claude-desktop//&docker-default (mixed)\n")
        b = pathlib.Path(d, "out")
        b.write_text("unconfined\n")
        check(in_app(str(a)) is True and in_app(str(b)) is False, "detection: the app's label is in, another label is out")
        check(in_app(str(pathlib.Path(d, "none"))) is False, "detection: no attr file is not in the app")

    # 1b. gates.sh's own handoff line reaches the container whole, «--» and the gate's flags included (DGO-3618)
    check(split_run(["--run", "--", "bash", "scripts/ci/gates.sh", "--fast"])
          == ([], ["--", "bash", "scripts/ci/gates.sh", "--fast"]), "handoff: «--run -- bash gates.sh --fast» is kept whole")
    check(split_run(["--mode"]) == (["--mode"], None), "handoff: no --run leaves the flags to argparse")

    if not _daemon_ok():
        print("  [skip] no docker daemon here: the container checks did not run (this is not a pass)")
        return 0 if ok else 1

    # 2. a deadline ends a container that would run for ever, from outside it
    with tempfile.TemporaryDirectory() as d:
        r = run_in_container(["-c", "import time; time.sleep(600)"], pathlib.Path(d), deadline=6)
        check(r["status"] == "timeout" and r["seconds"] < 30,
              f"deadline: a sleep-600 run ends at its deadline (status {r['status']}, {r['seconds']} s)")
        check(_docker("inspect", r["name"]).returncode != 0, "deadline: the container is removed afterwards")
        check(pathlib.Path(r["log"]).exists(), "deadline: the log is kept beside the run")

    # 3. a clean exit is a pass with its log; a non-zero exit is a fail with its code
    with tempfile.TemporaryDirectory() as d:
        r = run_in_container(["-c", "print('hello')"], pathlib.Path(d), deadline=60)
        check(r["status"] == "pass" and r["exit"] == 0, f"pass: exit 0 is pass ({r['status']})")
        check("hello" in pathlib.Path(r["log"]).read_text(encoding="utf-8"), "pass: the log comes back")
    with tempfile.TemporaryDirectory() as d:
        r = run_in_container(["-c", "import sys; sys.exit(3)"], pathlib.Path(d), deadline=60)
        check(r["status"] == "fail" and r["exit"] == 3, f"fail: exit 3 is fail, never pass ({r['status']} {r['exit']})")

    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


def read_run(name: str, checkout: pathlib.Path) -> dict | None:
    """The saved result of a run, by its container name (the reader for data/gates-runs/)."""
    f = checkout / "data" / "gates-runs" / name / "result.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--mode", action="store_true", help="print container or off, and exit")
    ap.add_argument("--read", metavar="RUN", help="print the saved result of a run by its container name")
    ap.add_argument("--run", nargs=argparse.REMAINDER, help="-- <argv>: run argv in the gates image, return its result")
    args, run = split_run(sys.argv[1:])
    a = ap.parse_args(args)
    if run is not None:
        a.run = run
    repo = pathlib.Path(__file__).resolve().parents[2]
    if a.self_test:
        return self_test()
    if a.mode:
        print(mode())
        return 0
    if a.read:
        r = read_run(a.read, repo)
        if r is None:
            print(f"no saved result for {a.read}", file=sys.stderr)
            return 2
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0
    if a.run is not None:
        argv = a.run[1:] if a.run and a.run[0] == "--" else a.run
        if not argv:
            print("usage: gates_handoff.py --run -- <argv>", file=sys.stderr)
            return 2
        r = run_in_container(argv[1:], repo, entrypoint=argv[0])
        if r["status"] == "pass":
            return 0
        if r["status"] == "timeout":
            return 124
        return r["exit"] if isinstance(r["exit"], int) and r["exit"] != 0 else 1
    print(f"mode={mode()} in_app={in_app()} deadline={deadline_s()} image={os.environ.get('DGO_GATES_IMAGE', DEFAULT_IMAGE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
