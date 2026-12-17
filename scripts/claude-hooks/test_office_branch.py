#!/usr/bin/env python3
"""test_office_branch — the office-branch guard judges what a Bash command really runs (DGO-1461).

    python3 scripts/claude-hooks/test_office_branch.py

On 2026-11-06 a Mac session pushed `HEAD:dgo-stable`: the command beside the push carried `git commit -F - <<'MSG'`
with an apostrophe in the message, shlex could not read the whole command, and the guard let it through (it fails
open on what it cannot read). These run the hook itself, as the harness does (JSON on stdin), in a scratch checkout on
`mac-dgo`, and read its verdict.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().with_name("office-branch.py")
FAIL: list[str] = []


def verdict(command: str, cwd: str) -> tuple[str, str]:
    """('deny' | 'warn' | 'allow', what the hook said)."""
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
    env = {**os.environ, "DGO_BRANCH": "mac-dgo"}
    env.pop("DGO_GIT_OVERRIDE", None)
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env)
    out = p.stdout.strip()
    if not out:
        return "allow", ""
    doc = json.loads(out)
    if (doc.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny":
        return "deny", doc["hookSpecificOutput"].get("permissionDecisionReason", "")
    return "warn", doc.get("systemMessage", "")


def check(name: str, got: tuple[str, str], want: str, says: str = "") -> None:
    if got[0] != want or (says and says not in got[1]):
        FAIL.append(f"{name}: got {got[0]} «{got[1][:160]}», want {want}{f' saying «{says}»' if says else ''}")


def main() -> int:
    repo = tempfile.mkdtemp(prefix="office-branch-")
    subprocess.run(["git", "init", "-q", "-b", "mac-dgo", repo], check=True)
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty",
                    "-m", "x"], check=True)

    shape = ("cd /tmp/probe && git -c user.name=a commit -q -F - <<'MSG'\nthe HP's batch, the office's floor\nMSG\n"
             "git log -1; git push origin HEAD:dgo-stable 2>&1 | tail -3")
    check("the 2026-11-06 shape: a here-document with an apostrophe beside a push to dgo-stable",
          verdict(shape, repo), "deny", "dgo-stable")
    check("…the same push with the message in a file", verdict("git commit -q -F /tmp/m.txt && git push origin "
                                                                "HEAD:dgo-stable", repo), "deny", "dgo-stable")
    check("a commit with a here-document message, on the office's branch, is allowed",
          verdict("git commit -q -F - <<'MSG'\nthe office's own work\nMSG", repo), "allow")
    check("a here-document BODY that mentions a push is data, not a command",
          verdict("cat > /tmp/notes.md <<'EOF'\nthen git push origin HEAD:dgo-stable, they said\nEOF\ngit status", repo),
          "allow")
    check("<<- with a tab-indented terminator", verdict("git commit -F - <<-MSG\n\tit's done\n\tMSG\n"
                                                         "git push origin HEAD:hp-dgo", repo), "deny", "hp-dgo")
    check("a `<<` inside quotes with no terminator hides nothing after it",
          verdict('python3 -c "print(1 << 2)" && echo "a << b"\ngit push origin HEAD:dgo-stable', repo), "deny",
          "dgo-stable")
    check("a here-string (<<<) is not a here-document",
          verdict("git commit -F - <<< \"it's fine\"\ngit push origin HEAD:dgo-stable", repo), "deny", "dgo-stable")
    check("a command that still cannot be read and names a push is SAID (stage one of rule 8)",
          verdict("echo \"unbalanced ; git push origin HEAD:dgo-stable", repo), "warn", "cannot be read")
    check("an unreadable command that names no forbidden act passes quietly",
          verdict("echo \"unbalanced and harmless", repo), "allow")
    check("a `;` glued to a word does not hide the command after it",
          verdict("git log -1 --format='%h' | cut -c1-120; git push origin HEAD:dgo-stable", repo), "deny", "dgo-stable")
    check("…nor `&&` or `|` glued to words", verdict("true&&git push origin HEAD:dgo-stable", repo), "deny", "dgo-stable")
    check("a `;` inside quotes is text", verdict("git commit -m 'a; git push origin HEAD:dgo-stable'", repo), "allow")
    check("a redirection is not a refspec (a27f51a9)", verdict("git push origin mac-dgo 2>&1 | tail -3", repo), "allow")
    check("…nor `&>` or `>&2`", verdict("git push origin mac-dgo &>/dev/null; git status >&2", repo), "allow")
    check("the office's own push is allowed", verdict("git push origin mac-dgo", repo), "allow")
    check("a merge of dgo-stable is allowed", verdict("git merge origin/dgo-stable", repo), "allow")
    # DGO-2371, DGO-3178: with -l/--list the words are PATTERNS — a read, refused as a write (the HP, 2026-12-11 21:45)
    check("`git branch -r --list origin/*` lists", verdict("git branch -r --list 'origin/*'", repo), "allow")
    check("`git tag -l 'v*'` lists", verdict("git tag -l 'v*'", repo), "allow")
    check("…and `git tag --list v0.4*`", verdict("git tag --list v0.4*", repo), "allow")
    check("a tag with a name is still a write", verdict("git tag v9.9", repo), "deny", "tag")
    check("…and -d with --list beside it is still a delete", verdict("git tag -l -d v0.1", repo), "deny", "tag")
    check("a branch with a name is still a creation", verdict("git branch feature-x", repo), "deny", "creates")
    # the second reader: -l where an option takes its VALUE is no list — git creates the ref (git 2.47, measured)
    check("`git branch --format -l nb1` creates", verdict("git branch --format -l nb1", repo), "deny")
    check("`git branch --sort -l nb2` creates", verdict("git branch --sort -l nb2", repo), "deny")
    check("`git tag --format -l t1` writes", verdict("git tag --format -l t1", repo), "deny")
    check("`git tag --message -l t3` writes", verdict("git tag --message -l t3", repo), "deny")
    check("`git tag --trailer -l t5` writes", verdict("git tag --trailer -l t5", repo), "deny")
    check("`git tag --message=x t6` writes (the long form)", verdict("git tag --message=x t6", repo), "deny")
    check("`git tag --sort=-v:refname -l 'v*'` still lists", verdict("git tag --sort=-v:refname -l 'v*'", repo), "allow")
    check("a merge of another office's branch is refused", verdict("git merge origin/hp-dgo", repo), "deny")
    # the HP, 2026-12-17: a merge's message goes as one word (--file=), its words are still read as sources
    check("a merge of dgo-stable with its message in a file is allowed",
          verdict("git merge --no-ff --file=msg.txt origin/dgo-stable", repo), "allow")
    check("a message that names dgo-stable does not let another branch in",
          verdict('git merge -m dgo-stable origin/hp-dgo', repo), "deny")
    # the second reader: an option's value that reads as --abort, and a `--`
    check("a message the shell still expands is judged as words", verdict("git merge -m $M", repo), "deny")
    check("`-m --abort` is a message, not an abort", verdict("git merge -m --abort origin/hp-dgo", repo), "deny")
    check("…nor `--into-name --quit`", verdict("git merge --into-name --quit origin/hp-dgo", repo), "deny")
    check("git merge merges what follows a `--`", verdict("git merge -- origin/hp-dgo", repo), "deny")
    check("a real abort still passes", verdict("git merge --abort", repo), "allow")

    for f in FAIL:
        print("FAIL:", f)
    print("test_office_branch:", "all passed" if not FAIL else f"{len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
