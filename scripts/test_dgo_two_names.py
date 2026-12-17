#!/usr/bin/env python3
"""test_dgo_two_names.py — a setting's two names for one release (cli-105c, DGO-2484), run where G72 runs tests.

    python3 scripts/test_dgo_two_names.py

G72 runs `scripts/test_*.py`; the cases are a shell suite, scripts/test_dgo_two_names.sh, because what they test is
lib.sh being sourced: the move of DGO_TWO_NAMES from BBOX_<S> to DGO_<S>, the .env's key under either name, the
hand-off's subshell, and gate G127 reading the same list. Without bash it says NOT RUN and fails, as a test that cannot
run must. cli-108 deletes both files with the bridge.
"""
from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = "test_dgo_two_names.sh"

if not shutil.which("bash"):
    print("NOT RUN needs bash (as the offices run)")
    sys.exit(1)

# ON THE CI, ONLY WHEN WHAT IT TESTS CHANGED SINCE THE LAST GREEN (scripts/ci/since_green.py): the suite, the lib.sh it
# sources and the gate whose list it compares
SUBJECTS = ("scripts/test_dgo_two_names.py", f"scripts/{SUITE}", "scripts/lib.sh", "scripts/refactor/dgo-caller-lint.py")
_spec = importlib.util.spec_from_file_location("since_green", HERE / "ci" / "since_green.py")
since_green = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(since_green)
since_green.or_not_run(HERE.parent, SUBJECTS)

got = subprocess.run(["bash", str(HERE / SUITE)], capture_output=True, text=True, timeout=300)
lines = (got.stdout + got.stderr).strip().splitlines()
for line in lines:
    if line.startswith("FAIL"):
        print(f"  {line}")
print(f"{'ok  ' if got.returncode == 0 else 'FAIL'} {SUITE}: {lines[-1] if lines else '(no output)'}")
sys.exit(got.returncode)
