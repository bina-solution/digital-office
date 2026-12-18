#!/usr/bin/env python3
"""ps1-encoding-lint — gate G140: a PowerShell script with a byte outside ASCII starts with a UTF-8 BOM (GitHub #6).

    python3 scripts/refactor/ps1-encoding-lint.py               # every tracked *.ps1
    python3 scripts/refactor/ps1-encoding-lint.py --self-test   # proves it tells the shapes apart

WHY. Windows PowerShell 5.1 reads a script WITHOUT a byte-order mark in the system's ANSI code page — 1255 on a Hebrew
Windows. A UTF-8 em dash is E2 80 94 and a Hebrew letter D7 9x; read in 1255, 0x93 and 0x94 are the curly quotes “ ”,
which PowerShell takes for string delimiters. So `firewall-converge.ps1` failed to parse on every `dgo.cmd run` on a
Hebrew Windows («The string is missing the terminator», «Missing closing '}'») and its firewall rules were never
applied (bina-solution/digital-office#6, the owner's msg 5697). With the BOM, PowerShell 5.1 reads the file as UTF-8
and the Hebrew it prints («ניהול רשת») stays Hebrew; an ASCII-only script needs none. pwsh 7 reads both.

FAILS: a tracked .ps1 that is not ASCII and has no BOM; a .ps1 that is not UTF-8 at all. Says how many files it read —
a scan that read none fails.
"""
import os
import subprocess
import sys
import tempfile

BOM = b"\xef\xbb\xbf"


def verdict(data: bytes) -> str:
    """'' when the bytes are fine for PowerShell 5.1 on any code page, else why not."""
    if data.startswith(BOM):
        try:
            data[3:].decode("utf-8")
        except UnicodeDecodeError:
            return "has a UTF-8 BOM but is not UTF-8"
        return ""
    try:
        data.decode("ascii")
        return ""
    except UnicodeDecodeError:
        pass
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return "is not UTF-8"
    n = sum(1 for b in data if b > 127)
    return f"has {n} byte(s) outside ASCII and no UTF-8 BOM: Windows PowerShell 5.1 reads it in the ANSI code page"


def tracked(root: str) -> list:
    out = subprocess.run(["git", "-C", root, "ls-files", "-z", "*.ps1"], capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8").split("\0") if p]


def check(root: str) -> int:
    files = tracked(root)
    if not files:
        print("ps1-encoding-lint — G140 FAIL: no tracked .ps1 file was found — a scan that read nothing proves nothing")
        return 1
    bad = []
    for rel in files:
        with open(os.path.join(root, rel), "rb") as f:
            why = verdict(f.read())
        if why:
            bad.append(f"  {rel}: {why}")
    if bad:
        print(f"ps1-encoding-lint — G140 FAIL: {len(bad)} of {len(files)} .ps1 file(s):")
        print("\n".join(bad))
        print("  fix: save it as UTF-8 with a BOM (or keep it ASCII-only) — GitHub #6")
        return 1
    print(f"ps1-encoding-lint — G140: {len(files)} .ps1 file(s) read, each ASCII or UTF-8 with a BOM")
    return 0


def self_test() -> int:
    cases = [
        ("ASCII only", b"Write-Output 'ok'\n", True),
        ("UTF-8 with a BOM", BOM + "Write-Output 'ניהול רשת — ok'\n".encode("utf-8"), True),
        ("UTF-8 em dash, no BOM", "Write-Output 'a — b'\n".encode("utf-8"), False),
        ("Hebrew, no BOM", "# «ניהול רשת»\n".encode("utf-8"), False),
        ("a BOM over bytes that are not UTF-8", BOM + b"\xff\xfe\n", False),
        ("not UTF-8 at all", b"Write-Output '\xe9'\n", False),
    ]
    bad = 0
    for name, data, ok in cases:
        got = verdict(data) == ""
        if got != ok:
            bad += 1
            print(f"  FAIL {name}: passed={got}, wanted {ok}")
    with tempfile.TemporaryDirectory() as d:                 # the whole run, on a repository of its own
        subprocess.run(["git", "init", "-q", d], check=True)
        open(os.path.join(d, "a.ps1"), "wb").write("# — \n".encode("utf-8"))
        subprocess.run(["git", "-C", d, "add", "a.ps1"], check=True)
        if check(d) != 1:
            bad += 1
            print("  FAIL a repository with one BOM-less non-ASCII .ps1 was not refused")
        open(os.path.join(d, "a.ps1"), "wb").write(BOM + "# — \n".encode("utf-8"))
        if check(d) != 0:
            bad += 1
            print("  FAIL the same file with a BOM was refused")
    with tempfile.TemporaryDirectory() as empty:
        subprocess.run(["git", "init", "-q", empty], check=True)
        if check(empty) != 1:
            bad += 1
            print("  FAIL a scan that read no file passed")
    print(f"ps1-encoding-lint --self-test: {len(cases) + 3 - bad}/{len(cases) + 3} cases hold")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")      # the gate runs on Windows too (G10): a path it names may be Hebrew
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.abspath(os.path.join(here, "..", ".."))
    sys.exit(self_test() if "--self-test" in sys.argv[1:] else check(root))
