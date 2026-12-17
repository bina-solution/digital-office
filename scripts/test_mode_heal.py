#!/usr/bin/env python3
"""test_mode_heal.py — a tracked executable whose file lost its mode is given it back, and nothing else (DGO-3121).

    python3 scripts/test_mode_heal.py        (bash, git and python3 only)

On 2026-12-09 18:48 an edit of `dgo` over the WSL share wrote it 644: every `./dgo` in the office answered «Permission
denied», and git (core.fileMode=false) showed a clean tree. lib.sh `mode_heal`, run by follow.sh's office_heal at the
start of every cycle, gives the index's 100755 back. The function is lifted out of scripts/lib.sh as it is and run on
a throwaway repository, with git's own environment (a hook's GIT_DIR, GIT_INDEX_FILE…) kept out of it, so the test
can never write into the checkout it runs from.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FAILS: list[str] = []
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")     # a Hebrew file name prints on Windows too (G10)


def function(src: str, name: str) -> str:
    m = re.search(r"^" + re.escape(name) + r"\(\) \{\n.*?^\}\n", src, re.M | re.S)
    return m.group(0) if m else ""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


#: follow.sh's own wrapper, in its shape: `git` is a function that adds -c options and its own `-C "${REPO_ROOT}"`
WRAPPER = 'git() { command git -c core.quotePath=false -c gc.auto=0 -C "${REPO_ROOT}" "$@"; }'


def run(root: Path | str, body: str, dry: bool = False, opts: str = "", cwd: Path | None = None
        ) -> tuple[list[str], str, int]:
    env = {**ENV, "REPO_ROOT": str(root), "MODE_HEAL_DRY": "1" if dry else "0"}
    out = subprocess.run(["bash", "-c", "umask 022\n" + opts + "\n" + body + "\nmode_heal\necho \"rc=$?\"\n"],
                         capture_output=True, text=True, env=env, cwd=cwd)
    lines = out.stdout.splitlines()
    return [x for x in lines if not x.startswith("rc=")], out.stderr, out.returncode if "rc=0" in lines else -1


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args], check=True, capture_output=True, env=ENV)


def mode(p: Path) -> int:
    return stat.S_IMODE(p.lstat().st_mode)


def main() -> int:
    body = function((REPO / "scripts" / "lib.sh").read_text(encoding="utf-8"), "mode_heal")
    check("mode_heal is found in scripts/lib.sh", bool(body))
    if not body:
        return 1
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as away:
        root, outside = Path(tmp) / "repo", Path(away)
        root.mkdir()
        git(root, "init", "-q")
        git(root, "config", "core.fileMode", "false")
        execs = ["dgo", "scripts/a b.sh", "-lead.sh", "כלי.sh", "gone.sh", "tool", "sub/run.sh", "touched.sh"]
        for name in execs + ["plain.txt", "kept.sh"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("#!/bin/sh\n")
        os.symlink("dgo", root / "link")
        git(root, "add", "-A")
        git(root, "update-index", "--chmod=+x", "--", *execs)
        git(root, "commit", "-qm", "t")
        for name in ("dgo", "scripts/a b.sh", "-lead.sh", "כלי.sh", "plain.txt"):
            os.chmod(root / name, 0o644)
        os.chmod(root / "kept.sh", 0o755)                 # the index says 100644: an x git does not record is kept
        os.unlink(root / "gone.sh")
        # an executable git sees only as touched (":100755 100755", its stat changed): nothing to give back
        os.chmod(root / "touched.sh", 0o755)
        (root / "touched.sh").write_text("#!/bin/sh\n")
        st = (root / "touched.sh").stat()
        os.utime(root / "touched.sh", ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))
        # a tracked executable replaced by a link to a 644 file, and a folder replaced by a link to one outside
        os.unlink(root / "tool")
        (root / "target.txt").write_text("t\n")
        os.chmod(root / "target.txt", 0o644)
        os.symlink("target.txt", root / "tool")
        (root / "sub" / "run.sh").unlink()
        (root / "sub").rmdir()
        (outside / "run.sh").write_text("#!/bin/sh\n")
        os.chmod(outside / "run.sh", 0o644)
        os.symlink(outside, root / "sub")
        want = sorted(["dgo", "scripts/a b.sh", "-lead.sh", "כלי.sh"])

        said, err, rc = run(root, body, dry=True)
        check("a dry run names the four and changes nothing", sorted(said) == want and mode(root / "dgo") == 0o644,
              f"{said} {err}")
        said, err, rc = run(root, body)
        check("the index's 100755 is given back as git's checkout writes it (755): a space, a leading dash and Hebrew"
              " in the name too", sorted(said) == want and all(mode(root / n) == 0o755 for n in want), f"{said} {err}")
        check("a 100644 file is never made executable", mode(root / "plain.txt") == 0o644)
        check("an x the index does not record is not taken away", mode(root / "kept.sh") == 0o755)
        check("a link in a tracked executable's place is left, and its 644 target too; a tracked link stays a link",
              (root / "tool").is_symlink() and mode(root / "target.txt") == 0o644 and (root / "link").is_symlink())
        check("a file under a folder that is a link out of the checkout is never touched",
              mode(outside / "run.sh") == 0o644)
        check("a file gone from the disk is not made again", not (root / "gone.sh").exists())
        touched = subprocess.run(["git", "-C", str(root), "-c", "core.fileMode=true", "diff-files", "--raw", "--",
                                  "touched.sh"], capture_output=True, text=True, env=ENV).stdout
        check("an executable git finds only touched is not named (git does list it)",
              "touched.sh" not in said and touched.startswith(":100755 100755 "), f"{said} {touched!r}")
        check("a second cycle names nothing", run(root, body)[0] == [])
        # the function's own guards, past git's: records that name the link, the path through the folder that is a link
        # out, and the deleted file as if each had lost its mode (git itself never lists them so)
        crafted = (r"""git() { local f; for f in sub/run.sh tool gone.sh; do """
                   r"""printf ':100755 100644 %040d %040d M\0%s\0' 0 0 "$f"; done; }""")
        said, err, rc = run(root, body, opts=crafted)
        check("its own guards hold past git: the link, the folder out of the checkout and the deleted file, unsaid",
              said == [] and rc == 0 and mode(outside / "run.sh") == 0o644 and mode(root / "target.txt") == 0o644
              and not (root / "gone.sh").exists() and err == "", f"{said} rc={rc} {err!r}")
        # follow.sh's wrapper adds its own -C "${REPO_ROOT}": with a relative REPO_ROOT a second relative -C would fail
        os.chmod(root / "dgo", 0o644)
        said, err, rc = run("repo", body, opts=WRAPPER, cwd=Path(tmp))
        check("through follow's git wrapper, with a relative REPO_ROOT", said == ["dgo"] and mode(root / "dgo") == 0o755,
              f"{said} rc={rc} {err!r}")
        # a chmod that is refused (a file root owns, run as its owner): said, nothing named, the caller goes on
        os.chmod(root / "dgo", 0o644)
        said, err, rc = run(root, body, opts="chmod() { return 1; }")
        check("a refused chmod is said and never named as given back", said == [] and rc == 0
              and "dgo could not be given its mode" in err and mode(root / "dgo") == 0o644, f"{said} rc={rc} {err!r}")
        # a mount where chmod answers 0 and changes nothing (drvfs without metadata): never named as given back
        said, err, rc = run(root, body, opts="chmod() { return 0; }")
        check("a chmod that «succeeds» and changes nothing is said, never named", said == [] and rc == 0
              and "dgo could not be given its mode" in err, f"{said} rc={rc} {err!r}")
        # a conflicted path whose «ours» is 100755 and whose file the merge left 644: not the heal's to judge
        conf = Path(tmp) / "conflict"
        conf.mkdir()
        git(conf, "init", "-q")
        git(conf, "config", "core.fileMode", "false")
        (conf / "c.sh").write_text("a\n")
        git(conf, "add", "c.sh")
        git(conf, "update-index", "--chmod=+x", "c.sh")
        git(conf, "commit", "-qm", "a")
        first = subprocess.run(["git", "-C", str(conf), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                               text=True, env=ENV).stdout.strip()
        git(conf, "checkout", "-q", "-b", "other")
        (conf / "c.sh").write_text("b\n")
        git(conf, "commit", "-qam", "b")
        git(conf, "checkout", "-q", first)
        (conf / "c.sh").write_text("c\n")
        git(conf, "commit", "-qam", "c")
        subprocess.run(["git", "-C", str(conf), "-c", "user.email=t@t", "-c", "user.name=t", "-c",
                        "core.hooksPath=/dev/null", "merge", "-q", "other"], capture_output=True, env=ENV)
        os.chmod(conf / "c.sh", 0o644)
        plain = subprocess.run(["git", "-C", str(conf), "-c", "core.fileMode=true", "diff-files", "--raw"],
                               capture_output=True, text=True, env=ENV).stdout
        said, err, rc = run(conf, body)
        check("a conflicted path is left to the merge (git without -0 would name it)",
              said == [] and mode(conf / "c.sh") == 0o644 and ":100755 100644 " in plain, f"{said} {plain!r} {err!r}")
        # a git that cannot answer: said, and the caller goes on — under set -e and pipefail too
        # …with a repository ABOVE the checkout: git must never answer from it (the ceiling), and git's reason is said
        git(Path(tmp), "init", "-q")
        (root / ".git" / "HEAD").rename(root / ".git" / "HEAD.away")
        os.chmod(root / "dgo", 0o644)
        said, err, rc = run(root, body, opts="set -euo pipefail")
        check("a git that cannot answer is said with its reason, never answered from a repository above, and never"
              " stops a set -euo pipefail caller", said == [] and rc == 0 and "mode_heal: git could not compare" in err
              and "not a git repository" in err, f"{said} rc={rc} {err!r}")
    print("ok" if not FAILS else f"{len(FAILS)} FAILED: {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
