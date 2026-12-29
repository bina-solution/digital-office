#!/usr/bin/env python3
"""issue-file-lint — gate G75: a bug is an item in Plane, and `issues/` stays gone.

    python3 scripts/refactor/issue-file-lint.py              # exit 1 if a file is there
    python3 scripts/refactor/issue-file-lint.py --self-test

The owner, 2026-12-23, msg 7655: «פרוייקטים יהיה המקום היחיד למשימות ותקלות» (DGO-3910). `issues/*.yaml` was where a
defect was measured and argued, and each file had a status of its own that nothing updated when its item closed: on
2026-12-24, 766 of 1,029 said open, 49 of them with every item they name done. The folder left the tree that day, its
open defects as items. A name in a comment (`issues/<name>.yaml`) is history: `git show 6aa64b619:issues/<name>.yaml`.

A file is refused whether it is tracked or only lies there: a session that wrote one has not told anybody of its bug.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

REPO = pathlib.Path(__file__).resolve().parents[2]


def check(repo: pathlib.Path) -> int:
    out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--",
                          "issues"], capture_output=True)
    if out.returncode:
        print(f"issue-file-lint — G75: git did not answer: {out.stderr.decode(errors='replace').strip()[:200]}")
        return 1
    found = sorted({f.decode(errors="replace") for f in out.stdout.split(b"\0") if f})
    for f in found[:20]:
        print(f"FAIL  {f}")
    if found:
        print(f"issue-file-lint — G75: {len(found)} file(s) under issues/. A bug is an item in Plane, not a file here:\n"
              '        ./dgo project-pln tasks new DGO "באג: <title>" --comment @<the measurements>   (AGENTS.md rule 12)')
        return 1
    print("issue-file-lint — G75: no issues/ folder; a bug is an item in Plane")
    return 0


def self_test() -> int:
    failed = 0
    with tempfile.TemporaryDirectory() as t:
        repo = pathlib.Path(t)
        subprocess.run(["git", "init", "-q", t], check=True)
        (repo / "apps" / "indox" / "issues").mkdir(parents=True)
        (repo / "apps" / "indox" / "issues" / "note.md").write_text("an app's own notes\n")
        steps = [("a tree without the folder, an app's own issues/ notes aside", None, 0),
                 ("a file nobody committed", "issues/a-bug.yaml", 1),
                 ("a tracked one", "issues/a-bug.yaml", 1)]
        for n, (name, path, want) in enumerate(steps):
            if path:
                (repo / path).parent.mkdir(exist_ok=True)
                (repo / path).write_text("title: x\n")
            if n == 2:
                subprocess.run(["git", "-C", t, "add", "issues"], check=True)
            got = check(repo)
            failed += got != want
            print(f"  {'ok  ' if got == want else 'FAIL'} {name}")
        got = check(repo / "nowhere")
        failed += got != 1
        print(f"  {'ok  ' if got == 1 else 'FAIL'} git that does not answer is a failure, never «nothing there»")
    print("issue-file-lint self-test:", "PASS" if not failed else f"{failed} FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else check(REPO))
