#!/usr/bin/env python3
"""test_screen.py — `./dgo bina-claude screen` hands the driver to the desktop as the adapter does: in PARTS.

The regression (2026-12-14, the conductor): every verb failed with «/usr/bin/docker: Argument list too long» at
hooks/screen:28. The hook passed the driver's whole source as ONE argument (`python3 -I -c "${src}"`), and
desktop/drive had grown to 179,309 bytes — over Linux's 131,072-byte cap on one argument (MAX_ARG_STRLEN). The adapter
sends it in parts of at most 100 KiB, cut at line ends and joined inside (adapter/server.mjs driverArgs, DGO-3344).

The real hook runs in a small tree of its own (the hook under test, the real driver, scripts/lib.sh, an .env) with a
fake `docker` first on PATH: `ps` names a desktop, `exec` rebuilds the source from what it was handed and says what it
got. The driver is the REAL one, so the cap is met as it is today.
    python3 apps/bina-claude/test_screen.py            (SCREEN_HOOK=<path>: another copy of the hook, to measure it)
Run it in a throwaway container, never inside the Claude app.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
HOOK = Path(os.environ.get("SCREEN_HOOK") or HERE / "hooks" / "screen")
DRIVE = HERE / "desktop" / "drive"
CAP = 131072
FAILS = []

# The fake RUNS the `-c` it is given, as python3 would (the second reader: reading the parts by hand proved nothing
# about the join): with `sys.argv` as `-c` leaves it, and compile/exec recorded instead of run — so what is checked is
# the source the driver would be compiled from and the argv it would see.
FAKE_DOCKER = r'''#!/usr/bin/env python3
import builtins, json, os, re, sys
a = sys.argv[1:]
root = os.environ["FAKE_ROOT"]
if a and a[0] == "ps":
    print("bina-claude-desktop-t"); sys.exit(0)
if a and a[0] == "exec":
    i = a.index("python3")
    rest = a[i + 1:]
    assert rest[0] == "-I" and rest[1] == "-c", rest[:2]
    seen = {}
    def comp(src, name, mode): seen["source"] = src; seen["name"] = name; return "<code>"
    def run(code, *more): seen["ran"] = code
    here = sys.argv
    sys.argv = ["-c", *rest[3:]]                     # what `python3 -I -c <prog> <args…>` leaves in sys.argv
    try:
        exec(rest[2], {"__builtins__": {**builtins.__dict__, "compile": comp, "exec": run}})
    except Exception as e:                           # a join that is not Python, or that does not run
        seen["error"] = repr(e)
    left, sys.argv = sys.argv, here
    m = re.match(r"import sys; exec\(compile\(.*range\((\d+)\)", rest[2])
    n = int(m.group(1)) if m else 0
    with open(os.path.join(root, "got.json"), "w") as f:
        json.dump({"source": seen.get("source"), "name": seen.get("name"), "ran": seen.get("ran"), "error": seen.get("error"),
                   "parts": [len(p.encode()) for p in rest[3:3 + n]], "part_ends": [p.endswith("\n") for p in rest[3:3 + n]],
                   "verb": left[1:], "stdin": sys.stdin.read(), "longest": max(len(x.encode()) for x in a)}, f)
    print(json.dumps({"ok": True, "did": (left[1:] or [""])[0], "target": {}, "states": [], "page": {}}))
    sys.exit(0)
sys.exit(2)
'''


def check(name, ok, said=""):
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        FAILS.append(name)
        for ln in str(said).splitlines()[-8:]:
            print("        " + ln)


def tree(tmp):
    t = Path(tmp)
    (t / "scripts").mkdir(parents=True)
    (t / "apps/bina-claude/hooks").mkdir(parents=True)
    (t / "apps/bina-claude/desktop").mkdir(parents=True)
    (t / "bin").mkdir()
    shutil.copy(REPO / "scripts/lib.sh", t / "scripts/lib.sh")
    shutil.copy(HOOK, t / "apps/bina-claude/hooks/screen")
    shutil.copy(DRIVE, t / "apps/bina-claude/desktop/drive")
    (t / ".env").write_text("DEPLOYMENT_NAME=t\n")
    (t / "bin/docker").write_text(FAKE_DOCKER)
    os.chmod(t / "bin/docker", 0o755)
    return t


def run(t, args, stdin=""):
    env = {**os.environ, "PATH": f"{t / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}", "FAKE_ROOT": str(t)}
    env.pop("DGO_INSTANCE_ID", None)
    env.pop("REPO_ROOT", None)
    p = subprocess.run(["bash", str(t / "apps/bina-claude/hooks/screen"), *args], input=stdin, capture_output=True,
                       text=True, env=env, timeout=300)
    got = None
    try:
        got = json.loads((t / "got.json").read_text())
    except (OSError, ValueError):
        pass
    return p, got


def main():
    size = DRIVE.stat().st_size
    print(f"the driver: {size} bytes; one argument may hold {CAP}")
    with tempfile.TemporaryDirectory() as tmp:
        t = tree(tmp)
        p, got = run(t, ["look", "--json"])
        check("`screen look` reaches the driver with a driver over the one-argument cap",
              p.returncode == 0 and got is not None, p.stdout + p.stderr)
        if got:
            want = DRIVE.read_text(encoding="utf-8").rstrip("\n")
            check("…the join RUNS: it compiles the driver whole, byte for byte, as «drive», and executes it",
                  not got["error"] and got["source"] is not None and got["source"].rstrip("\n") == want
                  and got["name"] == "drive" and got["ran"] == "<code>", got.get("error") or f"{len(got['source'] or '')} vs {len(want)}")
            check("…the driver's argv is its verb alone, as before (the parts popped off)", got["verb"] == ["look"], got["verb"])
            check("…no argument over the cap", got["longest"] < CAP, f"longest {got['longest']}")
            check("…in parts of at most 100 KiB, at least two, each cut at a line's end",
                  len(got["parts"]) >= 2 and max(got["parts"]) <= 100 * 1024 and all(got["part_ends"][:-1]),
                  f"parts {got['parts']}, ends {got['part_ends']}")
        (t / "got.json").unlink(missing_ok=True)
        p, got = run(t, ["write"], stdin="שלום, hello\n")
        check("`screen write` still reads its text from stdin", p.returncode == 0 and got is not None
              and got["stdin"] == "שלום, hello\n" and got["verb"] == ["write"], p.stdout + p.stderr)
    print("FAILED " + str(len(FAILS)) if FAILS else "PASS")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
