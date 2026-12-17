"""test_framecheck_copy — framecheck's verdict is the console's, verbatim, and stays so.

    python3 platform/manager/test_framecheck_copy.py

platform/manager/framecheck.py asks «may the console frame this app?» at enable and update; the console asks the same
at the click (`/api/frame-check`). framecheck's docstring promises `frame_verdict` and `_csp_allows` are «copied from
it, so the two can never judge one answer differently» — they live in two images on two layers, so neither imports
the other. Nothing held that promise: a fix to one copy would have left the other judging the old way. Found by the
Shabbat run's duplicate-code census (2026-12-12, cell 6.5): 16 identical 12-line windows between the two files, and
no test naming both. This one reads both sources and compares the two functions statement for statement.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONSOLE = ROOT / "platform-base" / "console" / "app.py"
FRAMECHECK = ROOT / "platform" / "manager" / "framecheck.py"
COPIED = ("frame_verdict", "_csp_allows")


def functions(path: Path) -> dict[str, str]:
    """name → the function's AST dumped without positions (comments and blank lines do not count; code does)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name: ast.dump(n, annotate_fields=False, include_attributes=False)
            for n in tree.body if isinstance(n, ast.FunctionDef)}


def main() -> int:
    a, b = functions(CONSOLE), functions(FRAMECHECK)
    fail = []
    for name in COPIED:
        if name not in a or name not in b:
            fail.append(f"{name}: in the console {name in a}, in framecheck {name in b}")
        elif a[name] != b[name]:
            fail.append(f"{name}: the console's and framecheck's copies differ — change both, or the enable-time "
                        f"check and the click judge one app differently")
    for f in fail:
        print("FAIL:", f)
    print("test_framecheck_copy:", "all passed" if not fail else f"{len(fail)} failed")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
