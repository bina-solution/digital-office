#!/usr/bin/env python3
"""test_twin_functions.py — a function that lives twice, because two containers cannot share a file, stays ONE function.

    python3 scripts/test_twin_functions.py        (python3 only)

G110 holds a whole file lifted into another app; nothing held a FUNCTION written twice. Shabbat 6.5 (2026-12-16)
measured 55 function bodies identical in more than one file, and two pairs are security answers that would fail
silently if they drifted apart: whether the console may frame an app (`_csp_allows`, asked by the console at the
click and by the manager on enable) and whether a request really came through a link's door (`verify`,
`from_the_door`, in computers and in connections). Neither copy can import the other (each runs in its own
container). This compares each pair by its AST, docstrings set aside, and names the pair that drifted; a twin that
was removed or renamed is named too, so the list is kept honest.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

TWINS = [   # (file, function) pairs that must stay one function
    (("platform-base/console/app.py", "_csp_allows"), ("platform/manager/framecheck.py", "_csp_allows")),
    (("apps/computers/link_identity.py", "verify"), ("platform-base/connections/link_identity.py", "verify")),
    (("apps/computers/link_identity.py", "from_the_door"), ("platform-base/connections/link_identity.py", "from_the_door")),
]


def body(path: str, name: str) -> str | None:
    tree = ast.parse((REPO / path).read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            stmts = [s for s in n.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
            return ast.dump(ast.Module(body=stmts, type_ignores=[])) + ast.dump(n.args)
    return None


def main() -> int:
    bad = []
    for (fa, na), (fb, nb) in TWINS:
        a, b = body(fa, na), body(fb, nb)
        if a is None or b is None:
            bad.append(f"{fa}:{na} or {fb}:{nb} is gone — update TWINS (or the twins were made one)")
        elif a != b:
            bad.append(f"{fa}:{na} and {fb}:{nb} drifted apart — the same answer is now two answers")
    for x in bad:
        print("FAIL ", x)
    if bad:
        return 1
    print(f"test_twin_functions: {len(TWINS)} pairs of twin functions are each still one function")
    return 0


if __name__ == "__main__":
    sys.exit(main())
