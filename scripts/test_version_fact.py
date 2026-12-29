#!/usr/bin/env python3
"""version_fact.py (DGO-3510) on a real throwaway repository: the fact from the v* tags, written only where the checkout
is compiled, readable by every app (0644 under a 077 umask), and moved by the office's own reference-transaction hook on
every move of HEAD — a commit, an amend, a merge, a checkout, a tag, a `reset --keep` (no other hook runs for it), a
switch on the same commit, a rebase's abort — while a write that cannot happen never stops git.

    python3 scripts/test_version_fact.py
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
HOOKS = HERE / "git-hooks"
spec = importlib.util.spec_from_file_location("version_fact", HERE / "version_fact.py")
version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version)

ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "DGO_BRANCH": ""}
# a git of the caller's (a hook) must never be where these commits and tags land
OUTER = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
         "GIT_NAMESPACE", "GIT_COMMON_DIR")


class Version(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.env = mock.patch.dict(os.environ, ENV)
        self.env.start()
        for k in OUTER:
            os.environ.pop(k, None)                    # restored by the patch's stop
        self.git("init", "-q", "-b", "main")
        self.commit(".gitignore", ".generated/\n")       # compiled, never tracked — as in every office
        self.commit("a", "1")

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def git(self, *args, check=True):
        r = subprocess.run(["git", "-C", self.repo, *args], capture_output=True, text=True)
        if check and r.returncode:
            self.fail("git %s: %s" % (" ".join(args), r.stderr))
        return r.stdout.strip() if check else r

    def commit(self, name, text):
        Path(self.repo, name).write_text(text, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", name)

    def read(self):
        return json.loads(Path(self.repo, ".generated", "registry", "version.json").read_text(encoding="utf-8"))

    def wire(self):
        """The office's hooks as every office wires them (core.hooksPath), and the script where they look for it."""
        os.makedirs(os.path.join(self.repo, "scripts"))
        shutil.copy(HERE / "version_fact.py", Path(self.repo, "scripts", "version_fact.py"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "scripts")
        os.makedirs(os.path.join(self.repo, ".generated", "registry"))
        self.git("config", "core.hooksPath", str(HOOKS))

    def test_the_nearest_tag_and_the_commits_after_it(self):
        self.git("tag", "v0.3.12")
        self.commit("b", "2")
        self.commit("c", "3")
        f = version.fact(self.repo)
        self.assertEqual((f["version"], f["tag"], f["ahead"], f["branch"]), ("0.3.12", "v0.3.12", 2, "main"))
        self.assertEqual(f["commit"], self.git("rev-parse", "HEAD"))
        self.git("tag", "v0.4.0-rc.1")
        self.assertEqual((version.fact(self.repo)["version"], version.fact(self.repo)["ahead"]), ("0.4.0-rc.1", 0))

    def test_a_line_office_is_on_the_newest_release_whose_source_it_holds(self):
        """Since v0.4.1 a v* tag sits on the PUBLIC copy, beside the line, and the copy names its source; `git describe`
        passed over it, so every line office said «0.4.0-rc.1 + 1,329» while it held 0.4.2's source (DGO-3791)."""
        self.git("tag", "v0.4.0-rc.1")
        self.commit("b", "2")
        src = self.git("rev-parse", "HEAD")

        def copy(tag, source, parent="main"):
            self.git("checkout", "-q", "--orphan", "pub-" + tag)
            self.git("commit", "-q", "--allow-empty", "-m", "DGO %s — the line %s\n\nPublic-copy-of: %s" % (tag, source, source))
            self.git("tag", tag)
            self.git("checkout", "-q", parent)

        copy("v0.3.12", src)                              # an older release than the tag described: never chosen
        copy("v0.4.2", src)
        self.git("checkout", "-q", "-b", "side")
        self.commit("s", "x")
        copy("v0.4.3", self.git("rev-parse", "HEAD"), "main")  # its source is on a branch HEAD does not hold
        self.commit("c", "3")
        self.commit("d", "4")
        f = version.fact(self.repo)
        self.assertEqual((f["version"], f["tag"], f["ahead"], f["source"]), ("0.4.2", "v0.4.2", 2, src))
        self.assertTrue(f["describe"].startswith("v0.4.0-rc.1-3-g"), f["describe"])   # git's own answer, kept beside it
        self.git("checkout", "-q", "--orphan", "pub-v0.9.0")
        self.git("commit", "-q", "--allow-empty", "-m", "DGO v0.9.0 — a copy that names no source")
        self.git("tag", "v0.9.0")
        self.git("checkout", "-q", "main")
        self.assertEqual(version.fact(self.repo)["version"], "0.4.2")     # a newer tag naming no source: passed over
        self.git("tag", "-d", "v0.4.2")
        f = version.fact(self.repo)                            # left in HEAD: v0.3.12's source alone, older than rc.1
        self.assertEqual((f["version"], f["ahead"], f["source"]), ("0.4.0-rc.1", 3, ""))
        self.git("tag", "v0.4.4")                              # a tag in the line itself, newer: git describe's again
        f = version.fact(self.repo)
        self.assertEqual((f["version"], f["ahead"], f["source"]), ("0.4.4", 0, ""))

    def test_the_repository_it_follows_by_name_never_its_address(self):
        self.assertEqual(version.fact(self.repo)["origin"], "")
        # in two strings: whole, the public export reads a token there, blanks it to the end, and the copy's test is red
        for url, want in (("https://x-access-token:" "SECRET" "@github.com/bina-solution/digital-office.git",
                           "bina-solution/digital-office"),
                          ("http://git:8978/bina-solution/digital-office", "bina-solution/digital-office"),
                          ("git@github.com:bina-solution/digital-office.git", "bina-solution/digital-office")):
            self.git("remote", "remove", "origin", check=False)
            self.git("remote", "add", "origin", url)
            self.assertEqual(version.fact(self.repo)["origin"], want)
            self.assertNotIn("SECRET", json.dumps(version.fact(self.repo)))

    def test_no_tag_yet(self):
        self.commit("b", "2")
        f = version.fact(self.repo)
        self.assertEqual((f["version"], f["tag"], f["ahead"], f["describe"]), ("", "", 3, ""))   # every commit

    def test_a_release_taken_in_part_is_said_until_a_whole_later_one(self):
        # follow's release_build (DGO-3510 step 5b): one commit naming the release and its chosen apps
        self.git("tag", "v0.4.0")
        self.assertIsNone(version.fact(self.repo)["part"])
        Path(self.repo, "b").write_text("2", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "follow: take v0.5.0 in part\n\nRelease-Chosen: v0.5.0\nRelease-Apps: mail drive")
        f = version.fact(self.repo)
        self.assertEqual((f["version"], f["part"]), ("0.4.0", {"version": "0.5.0", "apps": ["mail", "drive"]}))
        self.commit("c", "3")                                  # a session's commit on top: still in part
        self.assertEqual(version.fact(self.repo)["part"]["version"], "0.5.0")
        self.git("tag", "v0.5.0")                              # the whole release (here: a tag on top) ends it
        self.assertIsNone(version.fact(self.repo)["part"])

    def test_written_only_where_compiled_and_readable_by_every_app(self):
        self.assertIsNone(version.write(self.repo))
        os.makedirs(os.path.join(self.repo, ".generated", "registry"))
        old = os.umask(0o077)
        try:
            path = version.write(self.repo)
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o644)
        self.assertEqual(self.read()["commit"], self.git("rev-parse", "HEAD"))
        before = os.stat(path).st_mtime_ns
        version.write(self.repo)                       # nothing moved: the same file, never rewritten
        self.assertEqual(os.stat(path).st_mtime_ns, before)
        self.assertEqual([n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")], [])

    def test_every_move_of_head_writes_it(self):
        self.wire()
        self.git("tag", "v0.3.12")                                                # a tag at HEAD
        self.assertEqual((self.read()["version"], self.read()["ahead"]), ("0.3.12", 0))
        self.commit("b", "2")                                                     # a commit
        self.assertEqual((self.read()["version"], self.read()["ahead"]), ("0.3.12", 1))
        self.git("commit", "-q", "--amend", "-m", "b again")                      # an amend
        self.assertEqual(self.read()["commit"], self.git("rev-parse", "HEAD"))
        self.git("reset", "-q", "--keep", "HEAD~1")                               # a follow's going back: no other hook
        self.assertEqual((self.read()["commit"], self.read()["ahead"]), (self.git("rev-parse", "HEAD"), 0))
        self.git("checkout", "-q", "--detach", "v0.3.12")                         # a checkout of the tag
        self.assertEqual((self.read()["version"], self.read()["branch"]), ("0.3.12", ""))
        self.git("checkout", "-q", "main")
        self.git("switch", "-q", "-c", "side")                                    # a switch on the same commit
        self.assertEqual(self.read()["branch"], "side")
        self.commit("s", "1")
        self.git("switch", "-q", "main")
        self.commit("m", "1")
        self.git("merge", "-q", "--no-edit", "side")                              # a merge commit
        self.assertEqual((self.read()["commit"], self.read()["ahead"]), (self.git("rev-parse", "HEAD"), 3))

    def test_a_rebase_that_completes_leaves_the_branch_it_was(self):
        # a git before 2.46 reports HEAD's return to its branch to no reference-transaction: post-rewrite writes it
        self.wire()
        self.git("switch", "-q", "-c", "side")
        self.commit("s", "side")
        self.git("switch", "-q", "main")
        self.commit("m", "main")
        self.git("rebase", "-q", "side")
        self.assertEqual((self.read()["commit"], self.read()["branch"]), (self.git("rev-parse", "HEAD"), "main"))

    def test_a_rebase_that_is_aborted_leaves_the_branch_it_was(self):
        self.wire()
        self.git("switch", "-q", "-c", "side")
        self.commit("x", "side")
        self.git("switch", "-q", "main")
        self.commit("x", "main")
        here = self.git("rev-parse", "HEAD")
        self.assertNotEqual(self.git("rebase", "-q", "side", check=False).returncode, 0)   # the conflict
        self.assertEqual(self.read()["branch"], "")                  # mid-rebase: the fact moved with HEAD…
        self.assertNotEqual(self.read()["commit"], here)
        self.git("rebase", "--abort")                                 # …and the abort is what brings it back
        self.assertEqual((self.read()["commit"], self.read()["branch"]), (here, "main"))

    def test_a_write_that_cannot_happen_never_stops_git(self):
        self.wire()
        reg = os.path.join(self.repo, ".generated", "registry")
        os.chmod(reg, 0o555)
        try:
            if os.access(reg, os.W_OK):
                self.skipTest("root writes anywhere")
            r = self.git("commit", "-q", "--allow-empty", "-m", "c", check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("version_fact.py: the version fact was not written", r.stderr)
        finally:
            os.chmod(reg, 0o755)


if __name__ == "__main__":
    unittest.main()
