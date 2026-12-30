#!/usr/bin/env python3
"""test_git_hooks_stale_index — a commit never takes back work that is on the branch already (DGO-4642).

    python3 scripts/test_git_hooks_stale_index.py

Many sessions share one checkout and commit through indexes of their own. Real git, a temporary repository whose
`core.hooksPath` is THIS checkout's scripts/git-hooks. Held here:
  post-commit   a commit through another index brings the checkout's own index with it (a changed, a new and a deleted
                file; an amend too), and what somebody else staged there stays staged, untouched;
  pre-commit    a commit from an index older than HEAD is refused and nothing is saved: a changed, a new and a deleted
                file that would go back, from the checkout's index and from one of the session's own, and also when the
                same index carries a real change; the command it names mends that index alone. A change made over an
                older version of a file is refused too, when it takes lines out that HEAD and the working copy both
                hold, or brings back lines that neither does. A real revert, a real deletion, a file that leaves git
                and stays on the disk, a file committed without the edits others have open in it, a line that moves,
                and the override all pass.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HOOKS = pathlib.Path(__file__).resolve().parent / "git-hooks"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("DGO_BRANCH", "CDPATH", "DGO_GIT_OVERRIDE")}
ENV.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
            "GIT_CONFIG_NOSYSTEM": "1", "HOME": tempfile.mkdtemp()})


class Checkout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name) / "office"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "core.hooksPath", str(HOOKS))
        for name in ("a", "b", "gone", "קובץ בעברית"):
            self.write(name, "one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")

    def git(self, *args, index=None, ok=True, **env):
        p = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, encoding="utf-8",
                           env={**ENV, **env, **({"GIT_INDEX_FILE": str(index)} if index else {})})
        if ok and p.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[:600]}")
        return p

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def text(self, name):
        return self.git("show", f"HEAD:{name}").stdout

    def staged(self):
        return self.git("diff", "--cached", "--name-status", "--no-renames").stdout.split("\n")[:-1]

    def other(self, name="mine"):
        """An index of a session's own, as it is made: from HEAD, now."""
        index = pathlib.Path(self.tmp.name) / name
        self.git("read-tree", "HEAD", index=index)
        return index

    def work(self, index=None):
        """A session's commit: one file changed, one new, one deleted."""
        self.write("a", "two\n")
        self.write("קובץ בעברית", "two\n")
        self.write("new", "new\n")
        (self.root / "gone").unlink()
        self.git("add", "-A", "--", "a", "קובץ בעברית", "new", "gone", index=index)
        self.git("commit", "-q", "-m", "the work", index=index)

    def refused(self, p, *names):
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("REFUSED", p.stderr)
        self.assertIn("the work", p.stderr)                      # the commit it would undo is named
        way = next(line for line in p.stderr.splitlines() if "git reset -q --" in line)
        for name in names:
            self.assertIn(f" '{name}'", way)
        return way.strip()


class AfterACommitThroughAnotherIndex(Checkout):
    def test_the_checkouts_index_comes_with_it(self):
        self.work(self.other())
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.git("status", "--porcelain").stdout, "")

    def test_what_somebody_staged_stays_theirs(self):
        self.write("a", "theirs\n")
        self.git("add", "a")
        self.write("b", "theirs\n")
        self.git("add", "b")
        self.work(self.other())
        self.assertEqual(self.staged(), ["M\ta", "M\tb"])
        self.assertEqual(self.git("show", ":a").stdout, "theirs\n")

    def test_a_commit_that_is_amended_brings_it_too(self):
        self.work(self.other("first"))
        mine = self.other("second")
        self.write("a", "three\n")
        self.git("add", "a", index=mine)
        self.git("commit", "-q", "--amend", "-m", "the work, amended", index=mine)
        self.assertEqual(self.staged(), [])
        self.assertEqual(self.git("show", ":a").stdout, "three\n")

    def test_the_first_commit_of_a_repository(self):
        self.git("checkout", "-q", "--orphan", "again")
        self.git("commit", "-q", "-m", "first", index=self.other_of_all())
        self.assertEqual(self.staged(), [])

    def other_of_all(self):
        index = pathlib.Path(self.tmp.name) / "all"
        self.git("add", "-A", index=index)
        return index


class ACommitFromAnOldIndex(Checkout):
    def old_checkout_index(self):
        """The checkout's index as it stood before the work (what an office has whose hooks did not run)."""
        kept = (self.root / ".git/index").read_bytes()
        self.work(self.other())
        (self.root / ".git/index").write_bytes(kept)

    def test_from_the_checkouts_index_it_is_refused(self):
        self.old_checkout_index()
        at = self.head()
        self.refused(self.git("commit", "-m", "mine", ok=False), "a", "new", "gone", "קובץ בעברית")
        self.assertEqual(self.head(), at)

    def way_out(self, p):
        """The command the refusal names, run as it is printed; and then the same commit goes in."""
        way = self.refused(p)
        subprocess.run(["bash", "-c", way], cwd=self.root, env=ENV, check=True)

    def test_with_a_real_change_in_it_too(self):
        self.old_checkout_index()
        at = self.head()
        self.write("b", "mine\n")
        self.git("add", "b")
        p = self.git("commit", "-m", "mine", ok=False)
        self.refused(p, "a", "new", "gone")
        self.assertNotIn("'b'", p.stderr)
        self.assertEqual(self.head(), at)
        self.way_out(p)
        self.git("commit", "-q", "-m", "mine")
        self.assertEqual((self.text("a"), self.text("b"), self.text("new")), ("two\n", "mine\n", "new\n"))

    def test_from_an_index_of_the_sessions_own(self):
        mine = self.other("mine")                                # taken before the other session's commit
        self.work(self.other("theirs"))
        at = self.head()
        self.write("b", "mine\n")
        self.git("add", "b", index=mine)
        self.write("a", "two\ntheirs, open\n")
        self.git("add", "a")                                     # …and what a third one has staged in the checkout's
        p = self.git("commit", "-m", "mine", index=mine, ok=False)
        self.refused(p, "a", "new", "gone")
        self.assertEqual(self.head(), at)
        self.way_out(p)
        self.git("commit", "-q", "-m", "mine", index=mine)
        self.assertEqual((self.text("a"), self.text("b"), self.text("new")), ("two\n", "mine\n", "new\n"))
        self.assertEqual(self.git("show", ":a").stdout, "two\ntheirs, open\n")

    def test_a_link_that_would_go_back(self):
        (self.root / "link").symlink_to("a")
        self.git("add", "link")
        self.git("commit", "-q", "-m", "a link")
        kept = (self.root / ".git/index").read_bytes()
        (self.root / "link").unlink()
        (self.root / "link").symlink_to("b")
        self.git("commit", "-q", "-am", "the work")
        (self.root / ".git/index").write_bytes(kept)
        self.refused(self.git("commit", "-m", "mine", ok=False), "link")

    def test_work_that_came_by_a_merge_is_held_too(self):
        self.git("checkout", "-q", "-b", "line")
        self.work()
        self.git("checkout", "-q", "main")
        self.write("b", "main\n")
        self.git("commit", "-q", "-am", "main moves")
        kept = (self.root / ".git/index").read_bytes()
        self.git("merge", "-q", "-m", "the work, merged", "line")
        (self.root / ".git/index").write_bytes(kept)
        self.refused(self.git("commit", "-m", "mine", ok=False), "a", "new")

    def test_every_file_is_in_the_command(self):
        for i in range(12):
            self.write(f"n{i:02}", "one\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "twelve")
        kept = (self.root / ".git/index").read_bytes()
        for i in range(12):
            self.write(f"n{i:02}", "two\n")
        self.git("commit", "-q", "-am", "the work")
        (self.root / ".git/index").write_bytes(kept)
        p = self.git("commit", "-m", "mine", ok=False)
        self.refused(p, *(f"n{i:02}" for i in range(12)))
        self.assertIn("12 file(s)", p.stderr)


class AChangeMadeOverAnOlderVersion(Checkout):
    """3243b7b52, 2026-12-29: the tree was made at 21:36 and committed at 21:38; between the two, ten lines of DGO-3683
    went into the same file."""
    BASE = "first line\nsecond line\nthird line\nfourth line\n"

    def setUp(self):
        super().setUp()
        self.write("a", self.BASE)
        self.git("commit", "-q", "-am", "the file")

    def mine_over_the_old_one(self, theirs, mine, disk):
        """`mine` is staged in an index of my own, the other session's commit goes in, and the disk holds both."""
        index = self.other("mine")
        self.write("a", mine)
        self.git("add", "a", index=index)
        self.write("a", theirs)
        self.git("commit", "-q", "-m", "the work", "--", "a")
        self.git("read-tree", "HEAD", index=self.other("fresh"))
        blob = self.git("rev-parse", ":a", index=index).stdout.strip()
        self.git("read-tree", "HEAD", index=index)
        self.git("update-index", "--cacheinfo", f"100644,{blob},a", index=index)
        self.write("a", disk)
        return index

    def test_lines_that_would_go(self):
        theirs = self.BASE.replace("second line\n", "second line\ntheir new line\n")
        both = theirs.replace("fourth", "my fourth")
        index = self.mine_over_the_old_one(theirs, self.BASE.replace("fourth", "my fourth"), both)
        at = self.head()
        p = self.git("commit", "-m", "mine", index=index, ok=False)
        way = self.refused(p, "a")
        self.assertIn("-their new line", p.stderr)
        self.assertNotIn("fourth", p.stderr)                      # my own change is not what is refused
        self.assertEqual(self.head(), at)
        subprocess.run(["bash", "-c", way], cwd=self.root, env=ENV, check=True)
        self.git("add", "a", index=index)
        self.git("commit", "-q", "-m", "mine", index=index)
        self.assertEqual(self.text("a"), both)

    def test_lines_that_would_come_back(self):
        theirs = self.BASE.replace("second line\n", "")
        index = self.mine_over_the_old_one(theirs, self.BASE.replace("fourth", "my fourth"), theirs.replace("fourth", "my fourth"))
        p = self.git("commit", "-m", "mine", index=index, ok=False)
        self.refused(p, "a")
        self.assertIn("+second line", p.stderr)

    def test_the_override_here_too(self):
        theirs = self.BASE.replace("second line\n", "second line\ntheir new line\n")
        index = self.mine_over_the_old_one(theirs, self.BASE.replace("fourth", "my fourth"), theirs)
        self.git("commit", "-q", "-m", "back, meant", index=index, DGO_GIT_OVERRIDE="1")
        self.assertNotIn("their new line", self.text("a"))

    def test_a_line_taken_out_on_purpose_beside_open_edits(self):
        self.write("a", self.BASE + "a line of last week\n")
        self.git("commit", "-q", "-am", "the work")
        index = self.other("mine")
        mine = self.BASE + "what I say in its place\n"
        self.write("a", mine)
        self.git("add", "a", index=index)
        self.write("a", mine + "another session's open line\n")
        self.git("commit", "-q", "-m", "said better", index=index)
        self.assertEqual(self.text("a"), mine)

    def test_a_line_that_moves(self):
        self.write("a", self.BASE + "a line of last week\n")
        self.git("commit", "-q", "-am", "the work")
        index = self.other("mine")
        moved = "a line of last week\n" + self.BASE
        self.write("a", moved)
        self.git("add", "a", index=index)
        self.write("a", moved + "another session's open line\n")
        self.git("commit", "-q", "-m", "moved", index=index)
        self.assertEqual(self.text("a"), moved)

    def test_what_is_older_than_the_last_commits(self):
        self.write("a", self.BASE + "an old line, still there\n")
        self.git("commit", "-q", "-am", "the work")
        for i in range(61):
            self.git("commit", "-q", "--allow-empty", "--no-verify", "-m", f"n{i}")
        index = self.other("mine")
        self.write("a", self.BASE)
        self.git("add", "a", index=index)
        self.write("a", self.BASE + "an old line, still there\n")
        self.git("commit", "-q", "-m", "a change from another tree", index=index)
        self.assertEqual(self.text("a"), self.BASE)


class WhatIsMeant(Checkout):
    def test_a_real_revert(self):
        self.work()
        self.git("revert", "--no-edit", "HEAD")
        self.assertEqual(self.text("a"), "one\n")
        self.write("a", "two\n")
        self.git("commit", "-q", "-am", "again")
        self.write("a", "one\n")
        self.git("commit", "-q", "-am", "by hand")
        self.assertEqual(self.text("a"), "one\n")

    def test_a_file_that_came_and_is_deleted(self):
        self.work()
        self.git("rm", "-q", "new")
        self.git("commit", "-q", "-m", "not needed")
        self.assertEqual(self.staged(), [])

    def test_a_file_that_leaves_git_and_stays_on_the_disk(self):
        self.work()
        self.write(".git/info/exclude", "new\n")
        self.git("rm", "-q", "--cached", "new")
        self.git("commit", "-q", "-m", "an office's own file")
        self.assertTrue((self.root / "new").exists())

    def test_a_merge_that_takes_a_file_out_of_git(self):          # follow.sh's keep_untracked
        self.work()
        self.git("checkout", "-q", "-b", "line")
        self.git("rm", "-q", "new")
        self.git("commit", "-q", "-m", "out of the line")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-commit", "--no-ff", "line")
        self.write("new", "the office's own\n")
        self.git("commit", "-q", "-m", "take the line")
        self.assertNotEqual(self.git("cat-file", "-e", "HEAD:new", ok=False).returncode, 0)

    def test_a_name_that_git_quotes(self):
        name = 'q"x'
        for text in ("one\n", "two\n", "one\n"):
            self.write(name, text)
            self.git("add", "-A")
            self.git("commit", "-q", "-m", text.strip())
        self.assertEqual(self.text(name), "one\n")

    def test_my_lines_without_the_edits_others_have_open(self):
        self.work()
        mine = self.other()
        self.write("a", "two\nmine\n")
        self.git("add", "a", index=mine)
        self.write("a", "two\nmine\ntheirs, open\n")
        self.git("commit", "-q", "-m", "mine", index=mine)
        self.assertEqual(self.text("a"), "two\nmine\n")
        self.assertEqual(self.staged(), [])

    def test_the_override(self):
        self.work()
        self.git("update-index", "--cacheinfo", f"100644,{self.git('rev-parse', 'HEAD~1:a').stdout.strip()},a")
        self.git("commit", "-q", "-m", "back, meant", DGO_GIT_OVERRIDE="1")
        self.assertEqual(self.text("a"), "one\n")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):          # a failure prints Hebrew: a Windows console would die on it (G10)
        stream.reconfigure(encoding="utf-8")
    sys.exit(unittest.main())
