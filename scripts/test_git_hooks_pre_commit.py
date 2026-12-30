#!/usr/bin/env python3
"""test_git_hooks_pre_commit — a hook is committed executable even where git cannot read the file's mode (DGO-2623).

    python3 scripts/test_git_hooks_pre_commit.py

Real git, in a temporary repository with `core.fileMode=false` (the HP's C: checkout) whose `core.hooksPath` is THIS
checkout's scripts/git-hooks. Each case commits and reads the mode git recorded (`ls-files -s`), never the hook's words
alone: a new hook with a shebang → 100755, by `commit` and by `commit -- <path>` (and that one leaves the index 100755
and nothing staged: post-commit); a hook rewritten 644 → 100755 again; a module beside the hooks with no shebang, and
a script outside any hooks/ folder → left 100644. And a brief over the bytes an agent is given (DGO-4760) is said, with
how much is over, and committed; one that fits, and a long AGENT.md that is no app's brief, are not mentioned. The number
in the hook is the compiler's own.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

HOOKS = pathlib.Path(__file__).resolve().parent / "git-hooks"
FAIL: list[str] = []
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("DGO_BRANCH", "CDPATH")}
ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "GIT_CONFIG_NOSYSTEM": "1", "HOME": tempfile.mkdtemp()})


def git(cwd, *args):
    p = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
    return p


def mode(cwd, path):
    return git(cwd, "ls-files", "-s", "--", path).stdout.split(" ")[0]


def tree_mode(cwd, path):
    return git(cwd, "ls-tree", "HEAD", "--", path).stdout.split(" ")[0]


def check(name, cond, detail=""):
    if not cond:
        FAIL.append(f"{name}: {detail}")


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    os.chmod(p, 0o644)


def main():
    root = pathlib.Path(tempfile.mkdtemp())
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "core.fileMode", "false")
    git(root, "config", "core.hooksPath", str(HOOKS))
    write(root, "README", "x\n")
    git(root, "add", "README")
    git(root, "commit", "-q", "-m", "base")

    write(root, "apps/telegram/hooks/group-new", "#!/usr/bin/env bash\necho new\n")
    write(root, "platform-base/data-management/hooks/_client.py", "# shared transport, imported\n")
    write(root, "scripts/tool.sh", "#!/usr/bin/env bash\necho tool\n")
    git(root, "add", "-A")
    p = git(root, "commit", "-q", "-m", "add")
    check("a new hook with a shebang", mode(root, "apps/telegram/hooks/group-new") == "100755",
          mode(root, "apps/telegram/hooks/group-new"))
    check("the fix is said", "apps/telegram/hooks/group-new" in p.stderr, p.stderr)
    check("a module beside the hooks", mode(root, "platform-base/data-management/hooks/_client.py") == "100644",
          mode(root, "platform-base/data-management/hooks/_client.py"))
    check("a script outside hooks/", mode(root, "scripts/tool.sh") == "100644", mode(root, "scripts/tool.sh"))

    write(root, "apps/azaria-group/hooks/media", "#!/bin/sh\necho media\n")
    git(root, "add", "apps/azaria-group/hooks/media")
    git(root, "commit", "-q", "-m", "by path", "--", "apps/azaria-group/hooks/media")
    check("commit -- <path>", tree_mode(root, "apps/azaria-group/hooks/media") == "100755",
          tree_mode(root, "apps/azaria-group/hooks/media"))
    # …and git re-adds the path from the disk (644) after such a commit: post-commit puts the bit back, so nothing
    # is left staged (a staged mode change is fresh work that holds the follow's take)
    check("commit -- <path> leaves the index executable", mode(root, "apps/azaria-group/hooks/media") == "100755",
          mode(root, "apps/azaria-group/hooks/media"))
    check("commit -- <path> leaves nothing staged", git(root, "diff", "--cached", "--name-only").stdout == "",
          git(root, "diff", "--cached", "--raw").stdout)

    git(root, "update-index", "--chmod=-x", "apps/telegram/hooks/group-new")
    write(root, "apps/telegram/hooks/group-new", "#!/usr/bin/env bash\necho rewritten\n")
    git(root, "add", "apps/telegram/hooks/group-new")
    git(root, "commit", "-q", "-m", "rewrite")
    check("a hook rewritten 644", mode(root, "apps/telegram/hooks/group-new") == "100755",
          mode(root, "apps/telegram/hooks/group-new"))

    for rel, size in (("apps/long/AGENT.md", 6120), ("apps/fits/AGENT.md", 6000), ("apps/long/docs/AGENT.md", 9000)):
        write(root, rel, "x" * size)
    git(root, "add", "-A")
    p = git(root, "commit", "-q", "-m", "briefs")
    check("a long brief is said", "apps/long/AGENT.md is 6120 bytes" in p.stderr and "move 120 bytes" in p.stderr, p.stderr)
    check("only the long brief", p.stderr.count("AGENT.md is") == 1, p.stderr)
    check("it is committed", tree_mode(root, "apps/long/AGENT.md") == "100644", p.stderr)
    compiler = (HOOKS.parent.parent / "platform/manager/reconcile.py").read_text(encoding="utf-8")
    check("the hook's number is the compiler's", "\nMAX_BRIEF_BYTES = 6000\n" in compiler, "change the hook with it")

    if FAIL:
        print("FAIL\n  " + "\n  ".join(FAIL))
        return 1
    print("OK — 12 cases: hooks committed 100755 where git cannot read the mode, others left as they are; a long brief said")
    return 0


if __name__ == "__main__":
    sys.exit(main())
