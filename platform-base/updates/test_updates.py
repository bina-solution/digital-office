"""test_updates — «עדכונים» step 1 (DGO-3844): what is installed, what is offered, what a version changes.

Every case runs on throwaway git repositories under a temporary folder: a «public» repository with releases, a DGO
installed from it, one with commits of its own, and a DGO of ours on a «line» the public commits copy. The engine's
REPO and DATA point there, and setUp refuses to run if they do not (a runner that misses its folder must not write
into the live checkout).

    python3 platform-base/updates/test_updates.py
"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("updates", HERE / "updates.py")
U = importlib.util.module_from_spec(spec)
spec.loader.exec_module(U)

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t",
           GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_TERMINAL_PROMPT="0")


def sh(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=ENV).stdout.strip()


def write(root: pathlib.Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(root, msg) -> str:
    sh(root, "add", "-A")
    sh(root, "commit", "-q", "-m", msg)
    return sh(root, "rev-parse", "HEAD")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="dgo-updates-test-"))
        # until a case names its repository (office()/use()), the engine points at one that cannot exist: a case that
        # forgets fails on «not a git repository», and never reads or writes the live checkout (the module's default)
        U.REPO, U.DATA = self.tmp / "no-repository-named-yet", self.tmp / "no-repository-named-yet" / "data"
        self.pub = self.tmp / "public"          # the public repository's working copy (where releases are made)
        self.bare = self.tmp / "public.git"     # …and what DGOs fetch from
        self.pub.mkdir()
        sh(self.pub, "init", "-q", "-b", "main")
        write(self.pub, "README.md", "dgo\n")
        write(self.pub, "apps/mail/app.json", json.dumps({"id": "mail", "title": {"he": "דואר", "en": "Mail"}}))
        write(self.pub, "platform-base/console/x.css", "a\n")
        self.v1 = commit(self.pub, "DGO v0.1.0")
        sh(self.pub, "tag", "v0.1.0")
        write(self.pub, "apps/mail/send.py", "send\n")
        write(self.pub, "apps/drive/app.json", json.dumps({"id": "drive", "title": {"he": "קבצים", "en": "Files"}}))
        write(self.pub, "apps/drive/b.py", "b\n")
        write(self.pub, "platform-base/console/y.css", "b\n")
        write(self.pub, "dgo", "#!/bin/sh\n")
        self.v2 = commit(self.pub, "DGO v0.2.0")
        sh(self.pub, "tag", "v0.2.0")
        write(self.pub, "apps/mail/rc.py", "rc\n")
        self.rc = commit(self.pub, "DGO v0.3.0-rc.1")
        sh(self.pub, "tag", "v0.3.0-rc.1")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.pub), str(self.bare)], check=True, env=ENV)
        # follow names its cycle's source in the environment: a case sets it itself, never inherits the caller's
        self.said_source = os.environ.pop("DGO_UPDATES_FOLLOW_SOURCE", None)

    def tearDown(self):
        os.environ.pop("DGO_UPDATES_FOLLOW_SOURCE", None)
        os.environ.pop("DGO_UPDATES_SOURCE", None)
        if self.said_source is not None:
            os.environ["DGO_UPDATES_FOLLOW_SOURCE"] = self.said_source
        shutil.rmtree(self.tmp, ignore_errors=True)

    def office(self, name, at="v0.1.0", channel="stable") -> pathlib.Path:
        """A DGO installed from the public repository at a tag (detached), its .env naming the source."""
        d = self.tmp / name
        subprocess.run(["git", "clone", "-q", str(self.bare), str(d)], check=True, env=ENV)
        sh(d, "checkout", "-q", "--detach", at)
        (d / ".env").write_text(f"DGO_UPDATES_SOURCE={self.bare}\nDGO_UPDATES_CHANNEL={channel}  # a comment\n")
        self.use(d)
        return d

    def use(self, d: pathlib.Path) -> None:
        U.REPO, U.DATA = d, d / "data" / "updates"
        self.assertTrue(str(U.REPO).startswith(str(self.tmp)), "the engine must point at the throwaway repository")
        os.environ.update({k: ENV[k] for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                                               "GIT_COMMITTER_EMAIL", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM")})


class Versions(unittest.TestCase):
    def test_order(self):
        tags = ["v0.3.9", "v0.3.10", "v0.4.0-rc.1", "v0.4.0", "v0.4.0-rc.2", "android-0.2.406", "machine-arm64-x"]
        self.assertEqual(sorted([t for t in tags if U.version_key(t)], key=U.version_key),
                         ["v0.3.9", "v0.3.10", "v0.4.0-rc.1", "v0.4.0-rc.2", "v0.4.0"])
        self.assertIsNone(U.version_key("android-0.2.406"))

    def test_channels(self):
        tags = ["v0.4.1", "v0.4.2", "v0.5.0-rc.1"]
        self.assertEqual(U.newest(tags, "stable"), "v0.4.2")
        self.assertEqual(U.newest(tags, "preview"), "v0.5.0-rc.1")
        self.assertIsNone(U.newest(["v0.5.0-rc.1"], "stable"))


class Split(unittest.TestCase):
    PATHS = ["apps/azaria/a", "apps/azaria/b", "apps/mail/x", "platform-base/console/s.css", "dgo", "apps/README.md",
             "platform-base/x.md", "scripts/lib.sh"]

    def test_folders(self):
        apps, base, core = U.split(self.PATHS)
        self.assertEqual(apps, [("azaria", 2), ("mail", 1)])
        self.assertEqual(base, [("console", 1)])
        self.assertEqual(core, 4)              # dgo, a file lying in apps/, one in platform-base/, scripts/lib.sh

    def test_same_as_release_json(self):
        """The release publishes its own copy of this rule (scripts/release/changes.py, internal): the two must say
        the same numbers until changes.py imports this one."""
        rel = HERE.parents[1] / "scripts" / "release" / "changes.py"
        if not rel.exists():
            self.skipTest("no scripts/release here (a public copy)")
        spec2 = importlib.util.spec_from_file_location("changes", rel)
        c = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(c)
        self.assertEqual(U.split(self.PATHS), c.split(self.PATHS))


class Installed(Base):
    def test_as_published(self):
        self.office("clean", at="v0.1.0")
        h = U.installed()
        self.assertEqual((h["kind"], h["version"], h["own_commits"], h["changed_files"]), ("release", "v0.1.0", 0, 0))

    def test_own_commits_are_a_finding(self):
        d = self.office("fork", at="v0.1.0")
        sh(d, "switch", "-q", "-c", "office/fork")
        write(d, "apps/mail/local-fix.py", "x\n")
        commit(d, "a fix made here")
        write(d, "README.md", "changed, not committed\n")
        h = U.installed()
        self.assertEqual((h["kind"], h["version"], h["own_commits"], h["changed_files"]), ("release+own", "v0.1.0", 1, 1))

    def test_line_holds_the_release_it_copies(self):
        # the line: a DGO of ours. Its commit L1 is what public v0.2.0 copies; it is two commits ahead of it
        line = self.tmp / "line"
        line.mkdir()
        sh(line, "init", "-q", "-b", "dgo-stable")
        write(line, "a", "1\n")
        l0 = commit(line, "line start")
        sh(line, "tag", "v0.0.9-rc.1")         # a tag of the line's own: never a public release
        write(line, "a", "2\n")
        l1 = commit(line, "batch 1")
        write(line, "a", "3\n")
        commit(line, "batch 2")
        sh(self.pub, "commit", "-q", "--allow-empty", "-m", f"DGO v0.2.1\n\nPublic-copy-of: {l1}")
        sh(self.pub, "tag", "v0.2.1")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.2.1")
        sh(line, "fetch", "-q", str(self.bare), "refs/tags/*:refs/tags/*")
        (line / ".env").write_text(f"DGO_UPDATES_SOURCE={self.bare}\nDGO_FOLLOW=dgo-stable\n")
        self.use(line)
        h = U.installed()
        self.assertEqual((h["kind"], h["version"], h["line_commit"]), ("line", "v0.2.1", l1))
        U.check()                               # now only the public repository's tags count
        self.assertNotIn("v0.0.9-rc.1", U.releases())
        self.assertEqual(U.installed()["version"], "v0.2.1")
        st = U.status()
        self.assertEqual((st["line"], st["offered"], st["behind"]), ("dgo-stable", "v0.2.1", []))
        self.assertTrue(l0)

    def test_unknown(self):
        d = self.tmp / "alone"
        d.mkdir()
        sh(d, "init", "-q")
        write(d, "x", "1\n")
        commit(d, "nothing to do with any release")
        self.use(d)
        self.assertEqual(U.installed()["kind"], "unknown")

    def test_a_client_never_holds_the_line_commit_a_release_copies(self):
        """Every public release names a line commit («Public-copy-of») that no client holds: git says 128 for it,
        which is «not under HEAD», never «not read» (the second reader, 20.12)."""
        d = self.office("client", at="v0.1.0")
        sh(d, "switch", "-q", "-c", "office/client")
        write(d, "apps/mail/client-fix.py", "x\n")
        commit(d, "the client's own")
        sh(self.pub, "commit", "-q", "--allow-empty", "-m", "DGO v0.2.3\n\nPublic-copy-of: " + "ab" * 20)
        sh(self.pub, "tag", "v0.2.3")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.2.3")
        self.assertEqual(U.check()["fetched"], "v0.2.3")
        h = U.installed()
        self.assertEqual((h["kind"], h["version"], h["own_commits"]), ("release+own", "v0.1.0", 1))
        self.assertEqual(U.status()["behind"], ["v0.2.0", "v0.2.3"])

    def test_a_line_tag_of_the_same_name_is_not_the_release(self):
        """The line tags its own candidates; one that shares a public tag's name (another commit) never stands in for
        it: the check fetches the public object under NS, and the release is that commit (the second reader, 20.12)."""
        d = self.office("same-name", at="v0.1.0", channel="preview")
        sh(d, "switch", "-q", "-c", "office/line")
        write(d, "apps/mail/line-only.py", "x\n")
        own = commit(d, "the line's own candidate")
        sh(d, "tag", "-f", "v0.3.0-rc.1", own)       # the public rc's name, the line's commit
        st = U.check()
        self.assertEqual((st["newest"], st["fetched"]), ("v0.3.0-rc.1", "v0.3.0-rc.1"))
        self.assertEqual(U.releases()["v0.3.0-rc.1"], self.rc)
        h = U.installed()
        self.assertEqual((h["kind"], h["version"], h["own_commits"]), ("release+own", "v0.1.0", 1))

    def test_git_that_does_not_answer_is_not_read_as_nothing(self):
        d = self.office("slow", at="v0.1.0")
        sh(d, "switch", "-q", "-c", "office/slow")
        write(d, "apps/mail/local.py", "x\n")
        commit(d, "own")
        real = U.git

        def timing_out(when):
            def fake(*a, **k):
                if not when(a):
                    return real(*a, **k)
                if k.get("need"):                   # as git() does on a timeout
                    raise U.Unread(f"git {a[0]} did not answer in {k.get('timeout', 30)} s")
                return 124, ""
            return fake
        try:
            U.git = timing_out(lambda a: a[0] in ("rev-list", "status"))
            h = U.installed()
            self.assertEqual((h["kind"], h["own_commits"], h["changed_files"]), ("release+own", None, None))
            U.git = timing_out(lambda a: a[0] == "for-each-ref" and "--merged" in a)
            h = U.installed()
            self.assertEqual(h["kind"], "unread")
            self.assertIn("did not answer", h["unread"])
        finally:
            U.git = real


class Check(Base):
    def test_check_reads_the_source_and_moves_nothing_else(self):
        d = self.office("o", at="v0.1.0")
        # a release published AFTER this DGO was installed: its objects are not here until the check fetches them
        write(self.pub, "apps/mail/v022.py", "new\n")
        v22 = commit(self.pub, "DGO v0.2.2")
        sh(self.pub, "tag", "v0.2.2")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.2.2")
        self.assertNotEqual(subprocess.run(["git", "-C", str(d), "cat-file", "-e", v22], env=ENV,
                                           capture_output=True).returncode, 0, "the new release must not be here yet")
        # tracked files only: data/updates/ is where the app keeps its answer (ignored in a real checkout, /data/*/)
        before = (sh(d, "rev-parse", "HEAD"), sh(d, "for-each-ref", "refs/tags/"),
                  sh(d, "status", "--porcelain", "--untracked-files=no"))
        st = U.check()
        self.assertIsNone(st["error"])
        self.assertEqual(list(st["tags"]), ["v0.1.0", "v0.2.0", "v0.2.2", "v0.3.0-rc.1"])
        self.assertEqual((st["newest"], st["fetched"]), ("v0.2.2", "v0.2.2"))
        self.assertEqual(sh(d, "rev-parse", f"{U.NS}v0.2.2"), v22)
        self.assertFalse((d / ".git" / "FETCH_HEAD").exists(), "a check writes no FETCH_HEAD")
        after = (sh(d, "rev-parse", "HEAD"), sh(d, "for-each-ref", "refs/tags/"),
                 sh(d, "status", "--porcelain", "--untracked-files=no"))
        self.assertEqual(before, after, "HEAD, refs/tags and the working tree must not move")
        saved = json.loads((U.DATA / "state.json").read_text())
        self.assertEqual(saved["newest"], "v0.2.2")
        self.assertNotIn(str(self.bare), json.dumps(saved), "the source's address is never kept or printed")
        st2 = U.status()
        self.assertEqual((st2["offered"], st2["behind"]), ("v0.2.2", ["v0.2.0", "v0.2.2"]))

    def test_a_release_the_follower_fetched_is_not_fetched_again(self):
        """follow.sh keeps the release tags under refs/follow/tags; a check reads them there (DGO-3844)."""
        d = self.office("followed", at="v0.1.0")
        write(self.pub, "apps/mail/v022.py", "new\n")
        v22 = commit(self.pub, "DGO v0.2.2")
        sh(self.pub, "tag", "v0.2.2")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.2.2")
        sh(d, "fetch", "-q", "--no-tags", str(self.bare), "+refs/tags/v*:refs/follow/tags/v*")
        st = U.check()
        self.assertEqual((st["error"], st["newest"], st["fetched"]), (None, "v0.2.2", None))
        # named under the app's own namespace with no fetch: the follower may prune its tag, the release stays known
        self.assertEqual(sh(d, "rev-parse", f"{U.NS}v0.2.2"), v22)
        sh(d, "update-ref", "-d", "refs/follow/tags/v0.2.2")
        self.assertEqual(U.releases()["v0.2.2"], v22)
        # the follower's tag of that name on ANOTHER object is not the release: the public one is fetched
        sh(d, "update-ref", "-d", f"{U.NS}v0.2.2")
        sh(d, "update-ref", "refs/follow/tags/v0.2.2", sh(d, "rev-parse", "HEAD"))
        self.assertEqual(U.check()["fetched"], "v0.2.2")
        self.assertEqual(U.releases()["v0.2.2"], v22)
        # and an installed release known only by the follower's tag is still told
        sh(d, "update-ref", "-d", f"{U.NS}v0.2.2")
        sh(d, "update-ref", "refs/follow/tags/v0.2.2", v22)
        sh(d, "checkout", "-q", v22)
        self.assertEqual(U.installed()["version"], "v0.2.2")

    def test_a_failed_check_keeps_the_last_good_answer(self):
        d = self.office("keep", at="v0.1.0")
        good = U.check()
        self.assertIsNone(good["error"])
        sh(d, "tag", "v0.0.9-rc.1")                 # a line's own tag: never a release, outage or not
        (d / ".env").write_text(f"DGO_UPDATES_SOURCE={self.tmp / 'gone.git'}\n")
        bad = U.check()
        self.assertIn("did not answer", bad["error"])
        self.assertEqual((bad["tags"], bad["newest"], bad["ok_at"]), (good["tags"], "v0.2.0", good["ok_at"]))
        st = U.status()
        self.assertEqual((st["offered"], st["check_error"]), ("v0.2.0", bad["error"]))
        self.assertNotIn("v0.0.9-rc.1", U.releases())

    def test_preview_channel_offers_the_rc(self):
        self.office("p", at="v0.2.0", channel="preview")
        st = U.check()
        self.assertEqual(st["newest"], "v0.3.0-rc.1")
        self.assertEqual(U.status()["behind"], ["v0.3.0-rc.1"])

    def test_a_source_that_does_not_answer_is_said(self):
        d = self.office("x", at="v0.1.0")
        (d / ".env").write_text(f"DGO_UPDATES_SOURCE={self.tmp / 'nowhere.git'}\n")
        st = U.check()
        self.assertIn("did not answer", st["error"])
        self.assertEqual(U.main(["check"]), 2)
        self.assertEqual(U.status()["check_error"], st["error"])

    def test_the_source_follow_names_wins_over_the_env_file(self):
        """follow's cycle runs the check through ITS source (DGO_UPDATES_FOLLOW_SOURCE, a name only the cycle sets:
        origin, or the linked office's git door) — the release the facts describe is the one follow takes from there."""
        d = self.office("y", at="v0.1.0")
        (d / ".env").write_text(f"DGO_UPDATES_SOURCE={self.tmp / 'nowhere.git'}\n")
        os.environ["DGO_UPDATES_FOLLOW_SOURCE"] = "origin"          # follow's SRC: a remote's name
        st = U.check()
        self.assertEqual((st["error"], st["newest"]), (None, "v0.2.0"))
        self.assertIn("remote origin", U.source()["via"])
        os.environ["DGO_UPDATES_FOLLOW_SOURCE"] = str(self.bare)     # …or the URL resolve_src() made
        self.assertEqual(U.check()["error"], None)
        del os.environ["DGO_UPDATES_FOLLOW_SOURCE"]                  # no cycle: .env's word, as before
        self.assertIn("did not answer", U.check()["error"])
        os.environ["DGO_UPDATES_SOURCE"] = "origin"                  # a shell's export of .env's key is no cycle's word
        self.assertIn("did not answer", U.check()["error"])


class Changes(Base):
    def test_what_the_next_version_changes(self):
        self.office("c", at="v0.1.0")
        U.check()
        c = U.changes()
        self.assertEqual((c["from"], c["to"], c["files"], c["core"]), ("v0.1.0", "v0.2.0", 5, 1))
        self.assertEqual([(a["id"], a["files"], a["title"]["he"]) for a in c["apps"]], [("drive", 2, "קבצים"), ("mail", 1, "דואר")])
        self.assertEqual([(b["id"], b["files"]) for b in c["base"]], [("console", 1)])
        self.assertEqual(U.main(["apps", "--json"]), 0)

    def test_a_moved_file_counts_where_it_was_and_where_it_went(self):
        """An app retired with `git mv` into legacy/ (G34) is that app's change too, as release.json counts it
        (manifest.py diffs with --no-renames)."""
        self.office("mv", at="v0.2.0")
        (self.pub / "legacy").mkdir()
        sh(self.pub, "mv", "apps/drive", "legacy/drive")
        commit(self.pub, "DGO v0.2.1")
        sh(self.pub, "tag", "v0.2.1")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.2.1")
        U.check()
        c = U.changes()
        # apps/drive's 2 files gone + legacy/drive's 2 come, and the rc's apps/mail/rc.py on the way
        self.assertEqual((c["to"], c["files"], c["core"]), ("v0.2.1", 5, 2))
        self.assertEqual([(a["id"], a["files"]) for a in c["apps"]], [("drive", 2), ("mail", 1)])

    def test_nothing_offered_after_a_good_check_is_said_so(self):
        self.office("none", at="v0.1.0")
        U.write_state({"checked_at": "2026-12-20T00:00:00Z", "ok_at": "2026-12-20T00:00:00Z",
                       "tags": {"v0.1.0": self.v1}, "newest": None, "error": None})
        with self.assertRaisesRegex(LookupError, "nothing is offered on the stable channel"):
            U.changes()

    def test_nothing_to_compare_before_a_check(self):
        self.office("n", at="v0.1.0")
        with self.assertRaises(LookupError):
            U.changes()
        self.assertEqual(U.main(["apps"]), 3)

    def test_history_lists_public_releases(self):
        self.office("h", at="v0.2.0")
        U.check()
        h = U.history()
        self.assertEqual([r["version"] for r in h["releases"]], ["v0.3.0-rc.1", "v0.2.0", "v0.1.0"])
        self.assertEqual([(r["version"], r["from"], r["part"]) for r in h["installs"]], [("v0.2.0", None, False)],
                         "the first line is what ran when the record began")


class Choose(Base):
    """Step 2: the ONE choice about the newest release, in the shape follow's release_gate reads (choice_lines)."""

    def client(self, at="v0.1.0") -> pathlib.Path:
        d = self.office("cl-" + at, at=at)
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW=main\n")
        U.check()
        return d

    def test_all_writes_the_one_record_follow_reads(self):
        d = self.client()
        rec = U.choose("v0.2.0", "all", by="test")
        on_disk = json.loads((d / "data" / "updates" / "choice.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk, rec)
        self.assertEqual((rec["version"], rec["choice"], rec["apps"], rec["by"]), ("0.2.0", "all", [], "test"))
        self.assertGreater(rec["at"], 0)
        # 0644: a follow cycle may run as another user (the follow-runner runs it as root, reading as anyone)
        self.assertEqual(oct((d / "data" / "updates" / "choice.json").stat().st_mode & 0o777), "0o644")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(U.main(["choice", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"auto": None, "choice": rec})

    def test_chosen_names_apps_the_version_changes_in_its_order(self):
        self.client()
        rec = U.choose("0.2.0", "chosen", ["mail", "drive", "mail"])
        self.assertEqual(rec["apps"], ["drive", "mail"])          # most files first, each once — the stages' order
        for apps, said in ((["calendar"], "does not change calendar"), ([], "names its apps"),
                           (["../etc"], "names its apps")):
            with self.assertRaisesRegex(ValueError, said):
                U.choose("v0.2.0", "chosen", apps)
        self.assertEqual(U.read_choice()["apps"], ["drive", "mail"], "a refused choice leaves the last one as it was")

    def release(self, tag, path, text) -> None:
        write(self.pub, path, text)
        commit(self.pub, f"DGO {tag}")
        sh(self.pub, "tag", tag)
        sh(self.pub, "push", "-q", str(self.bare), "main", tag)

    def refused(self, said, *args) -> None:
        with self.assertRaisesRegex(ValueError, said):
            U.choose(*args)
        self.assertFalse((U.DATA / "choice.json").exists(), "nothing is written when refused")

    def test_a_removed_app_is_not_one_to_take_in_part(self):
        self.client(at="v0.2.0")
        sh(self.pub, "rm", "-r", "-q", "apps/drive")
        commit(self.pub, "DGO v0.3.0")
        sh(self.pub, "tag", "v0.3.0")
        sh(self.pub, "push", "-q", str(self.bare), "main", "v0.3.0")
        self.refused("does not change drive — it changes: mail", "v0.3.0", "chosen", ["drive"])
        self.assertEqual(U.choose("v0.3.0", "chosen", ["mail"])["apps"], ["mail"])

    def test_a_choice_follow_would_never_read_is_refused(self):
        d = self.office("line", at="v0.1.0")
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW=dgo-stable\n")
        self.refused("follows dgo-stable .* never be read", "v0.2.0", "all")
        d = self.client()
        self.refused("--apps goes with «chosen»", "v0.2.0", "all", ["mail"])
        self.refused("the newest release is v0.2.0: follow takes that one", "v0.1.0", "later")
        self.client(at="v0.2.0")
        self.refused("v0.2.0 is not newer than v0.2.0", "v0.2.0", "later")
        # asked NOW: a source that does not answer refuses, whatever the last check said
        with open(U.REPO / ".env", "a", encoding="utf-8") as f:
            f.write(f"DGO_UPDATES_SOURCE={self.tmp / 'nowhere.git'}\n")
        self.refused("the public repository was not read now", "v0.2.0", "all")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(U.main(["choose", "v0.2.0", "later", "--json"]), 4)
        self.assertIn("was not read now", json.loads(out.getvalue())["error"], "--json says a refusal as JSON")

    def test_an_rc_is_never_chosen_whatever_the_channel(self):
        """follow takes a release by its own vX.Y.Z tag; the preview channel SHOWS the rc, and the choice is still
        about the newest release."""
        d = self.office("pv", at="v0.1.0", channel="preview")
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW=main\n")
        U.check()
        self.assertEqual(U.status()["offered"], "v0.3.0-rc.1")
        self.refused("the newest release is v0.2.0", "v0.3.0-rc.1", "later")
        self.assertEqual(U.choose("v0.2.0", "later")["version"], "0.2.0")

    def test_a_patch_is_taken_by_itself_so_only_all_is_recorded(self):
        self.client(at="v0.2.0")
        self.release("v0.2.1", "apps/mail/fix.py", "fix\n")
        self.refused("v0.2.1 is a patch of v0.2.0: follow takes it by itself, and «later» is never read", "v0.2.1", "later")
        self.refused("runs here whole: follow takes it whole", "v0.2.1", "chosen", ["mail"])
        self.assertEqual(U.choose("v0.2.1", "all")["choice"], "all")

    def test_a_patch_of_a_version_taken_in_part_can_be_chosen(self):
        """follow's release_build left one commit naming v0.2.0 and its apps over v0.1.0: v0.2.1 is a patch of the
        version that runs here IN PART, and release_gate reads «chosen» for it."""
        d = self.client(at="v0.1.0")
        write(d, "apps/mail/send.py", "send\n")
        sh(d, "add", "apps/mail/send.py")
        sh(d, "commit", "-q", "-m", "follow: v0.2.0 in part\n\nRelease-Chosen: v0.2.0\nRelease-Apps: mail")
        self.assertEqual(U.running(), ("v0.2.0", True))
        self.release("v0.2.1", "apps/mail/fix.py", "fix\n")
        self.refused("is a patch of v0.2.0: follow takes it by itself", "v0.2.1", "later")
        self.assertEqual(U.choose("v0.2.1", "chosen", ["mail"])["apps"], ["mail"])

    def test_the_hook_prints_only_what_follow_parses(self):
        """follow reads the REAL hook's stdout as JSON (updates_choice): one line more and it reads no choice."""
        hook = pathlib.Path(__file__).resolve().parent / "hooks" / "choice"
        data = self.tmp / "hook-data"
        env = dict(os.environ, DGO_UPDATES_DATA=str(data))
        p = subprocess.run([str(hook), "--json"], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual((p.returncode, json.loads(p.stdout)), (0, {"auto": None, "choice": {}}))
        data.mkdir(parents=True)
        rec = {"version": "0.2.0", "choice": "later", "apps": [], "at": 1797500000.5, "by": "t"}
        (data / "choice.json").write_text(json.dumps(rec), encoding="utf-8")
        (data / "settings.json").write_text('{"auto": true}', encoding="utf-8")
        p = subprocess.run([str(hook), "--json"], capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual((p.returncode, json.loads(p.stdout)), (0, {"auto": True, "choice": rec}))

    def test_none_recorded_and_a_broken_record_are_no_choice(self):
        d = self.client()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(U.main(["choice", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"auto": None, "choice": {}})
        (d / "data" / "updates").mkdir(parents=True, exist_ok=True)
        (d / "data" / "updates" / "choice.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(U.read_choice(), {})


class Facts(Base):
    """Step 3: the check's answer as facts.json — what the door serves and decides a choice on with no git."""
    client, release = Choose.client, Choose.release

    def test_a_check_writes_the_facts_the_screen_shows_in_release_json_shape(self):
        d = self.client()
        f = json.loads((d / "data" / "updates" / "facts.json").read_text(encoding="utf-8"))
        self.assertEqual(oct((d / "data" / "updates" / "facts.json").stat().st_mode & 0o777), "0o644")
        self.assertEqual((f["schema"], f["follow"], f["release"], f["running"], f["in_part"], f["error"]),
                         ("dgo.updates.v1", "main", "v0.2.0", "v0.1.0", False, None))
        self.assertRegex(f["published_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        m = f["manifest"]
        self.assertEqual((m["version"], m["from"]), ("0.2.0", "0.1.0"))
        self.assertEqual([a["id"] for a in m["apps"]], ["drive", "mail"])
        self.assertTrue(all("removed" not in a and a["title"] for a in m["apps"]))
        self.assertEqual(m["files"], m["core"]["files"] + sum(x["files"] for x in m["base"] + m["apps"]))

    def test_a_removed_app_is_marked_and_a_failed_check_keeps_its_last_facts(self):
        d = self.client("v0.2.0")
        sh(self.pub, "rm", "-rq", "apps/drive")
        self.release("v0.3.0", "apps/mail/x.txt", "v3\n")
        U.check()
        f = U.read_facts()
        self.assertEqual({a["id"]: a.get("removed", False) for a in f["manifest"]["apps"]},
                         {"drive": True, "mail": False})
        (d / ".env").write_text(f"DGO_UPDATES_SOURCE={self.tmp / 'gone.git'}\nDGO_FOLLOW=main\n")
        U.check()
        f2 = U.read_facts()
        self.assertIn("did not answer", f2["error"])
        self.assertEqual((f2["release"], f2["manifest"]), (f["release"], f["manifest"]), "an outage keeps the offer")
        with self.assertRaisesRegex(ValueError, "was not read at the last check"):
            U.choose_on(f2, "v0.3.0", "all")

    def test_on_preview_the_release_a_choice_is_about_is_fetched_too(self):
        d = self.office("pv3", at="v0.2.0", channel="preview")
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW=main\n")
        self.release("v0.4.0", "apps/mail/x.txt", "v4\n")          # published after this DGO was installed
        self.release("v0.5.0-rc.1", "apps/mail/x.txt", "rc\n")
        st = U.check()
        self.assertEqual((st["newest"], st["error"]), ("v0.5.0-rc.1", None))
        self.assertTrue(sh(d, "rev-parse", "-q", "--verify", f"{U.NS}v0.4.0"), "the release follow takes is held")
        f = U.read_facts()
        self.assertEqual((f["release"], f["manifest"]["version"]), ("v0.4.0", "0.4.0"))
        self.assertIn("mail", [a["id"] for a in f["manifest"]["apps"]])

    def test_a_choice_is_decided_on_the_facts_alone_with_no_git(self):
        self.client()
        f = U.read_facts()
        saved = U.git
        U.git = lambda *a, **k: self.fail("choose_on asked git %r: the door's container has none" % (a,))
        try:
            rec = U.choose_on(f, "v0.2.0", "chosen", ["mail"], by="card")
            self.assertEqual((rec["version"], rec["choice"], rec["apps"], rec["by"]), ("0.2.0", "chosen", ["mail"], "card"))
            for args, said in ((("v0.2.0", "later"), None), (("v0.1.0", "all"), "the newest release is v0.2.0"),
                               (("v0.2.0", "chosen", ["calendar"]), "does not change calendar"),
                               (("v0.2.0", "soon"), "unknown choice"), (("v0.2.0", "chosen", "mail"), "are a list"),
                               (("v0.2.0", "chosen", [["mail"], {}]), "list of app ids")):
                if said is None:
                    self.assertEqual(U.choose_on(f, *args)["choice"], "later")
                    continue
                with self.assertRaisesRegex(ValueError, said):
                    U.choose_on(f, *args)
            for broken, said in (({}, "has not read the public repository yet"),
                                 ({**f, "checked_at": "2026-01-01T00:00:00Z"}, "nobody refreshes it"),
                                 ({**f, "checked_at": "soon"}, "nobody refreshes it"),
                                 ({**f, "checked_at": "2099-01-01T00:00:00Z"}, "ahead of this clock"),
                                 ({**f, "follow": "dgo-stable"}, "follows dgo-stable"),
                                 ({**f, "unread": "git timed out"}, "what runs here was not read"),
                                 ({**f, "manifest": None, "manifest_error": "v0.2.0 is not known here"},
                                  "only «all» can be chosen for v0.2.0: v0.2.0 is not known here")):
                with self.assertRaisesRegex(ValueError, said):
                    U.choose_on(broken, "v0.2.0", "chosen", ["mail"])
        finally:
            U.git = saved
        self.assertEqual(U.read_choice()["choice"], "later", "the last recorded choice stands after the refusals")


class Settings(Base):
    """«הגדרות» (DGO-4559): what a person set in the app, and what another app hands over."""

    def test_defaults_then_what_was_set_and_a_broken_file_is_the_defaults(self):
        self.office("s")
        self.assertEqual(U.prefs(), {"auto": None, "tell": True, "channel": ""})
        self.assertEqual(U.settings()["channel"], "stable")
        self.assertEqual(U.set_prefs({"auto": True}, "ed"), {"auto": True, "tell": True, "channel": ""})
        U.set_prefs({"tell": False, "channel": "preview"}, "ed")
        self.assertEqual(U.prefs(), {"auto": True, "tell": False, "channel": "preview"})
        self.assertEqual(U.settings()["channel"], "preview", "the channel chosen here is over .env's")
        for text in ("{not json", "[1]", '{"auto": "yes", "tell": 0, "channel": "nightly"}'):
            (U.DATA / "settings.json").write_text(text, encoding="utf-8")
            self.assertEqual(U.prefs(), U.PREFS, text)

    def test_what_is_no_setting_is_refused_and_nothing_written(self):
        self.office("s")
        for bad in ({}, [], {"colour": True}, {"auto": "on"}, {"tell": 1}, {"channel": "nightly"}, {"auto": True, "x": 1}):
            with self.assertRaises(ValueError, msg=bad):
                U.set_prefs(bad)
        self.assertFalse((U.DATA / "settings.json").exists())

    def test_a_value_handed_over_never_undoes_a_persons_choice(self):
        self.office("s")
        self.assertEqual(U.set_prefs({"auto": True}, "azaria-group", adopt=True)["auto"], True)
        U.set_prefs({"auto": False}, "ed")
        self.assertEqual(U.set_prefs({"auto": True}, "azaria-group", adopt=True)["auto"], False)

    def test_the_command_sets_and_says(self):
        self.office("s")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(U.main(["settings"]), 0)
            self.assertEqual(U.main(["settings", "auto=on", "channel=preview"]), 0)
            self.assertEqual(U.main(["settings", "auto=maybe"]), 4)
        said = out.getvalue().splitlines()
        self.assertIn("auto not set", said[0])
        self.assertIn("auto on", said[1])
        self.assertIn("channel preview", said[1])
        self.assertIn("not set: auto is on or off", said[2])


class Offer(Base):
    """What the group is told (offer(), DGO-4559), and the facts it and the screen read beside the manifest."""
    client, release = Choose.client, Choose.release

    def test_a_version_waits_with_what_it_changes_and_the_choice_about_it_alone(self):
        self.client()
        f = U.read_facts()
        o = U.offer(f, {})
        self.assertEqual((o["state"], o["version"], o["running"], o["choice"]), ("waiting", "0.2.0", "0.1.0", None))
        self.assertEqual([a["id"] for a in o["list"]["apps"]], ["drive", "mail"])
        self.assertEqual(U.offer(f, U.choose("v0.2.0", "later", by="ed"))["choice"]["choice"], "later")
        self.assertIsNone(U.offer(f, {"version": "0.1.9", "choice": "all"})["choice"], "a choice for another version")
        self.assertIsNone(U.offer(f, {"version": "0.2.0", "choice": "soon"})["choice"])

    def test_the_states(self):
        self.client()
        f = U.read_facts()
        for change, state in (({}, "waiting"), ({"release": "v0.1.1"}, "patch"), ({"running": "v0.2.0"}, "current"),
                              ({"running": None}, "unknown"), ({"follow": "dgo-stable"}, "line"), ({"release": None}, "none"),
                              ({"release": None, "error": "did not answer"}, "unread"), ({"unread": "git"}, "unread"),
                              ({"checked_at": "2026-01-01T00:00:00Z"}, "unread"), ({"checked_at": "2099-01-01T00:00:00Z"}, "unread"),
                              ({"checked_at": None}, "unread"), ({"schema": "x"}, "unread")):
            self.assertEqual(U.offer({**f, **change})["state"], state, change)
        self.assertEqual(U.offer({})["state"], "unread")

    def test_every_version_that_came_to_run_here_is_one_line(self):
        d = self.client()
        U.check()
        sh(d, "checkout", "-q", "--detach", "v0.2.0")
        U.check()
        U.check()
        rows = U.read_facts()["installs"]
        self.assertEqual([(r["version"], r["from"]) for r in rows], [("v0.1.0", None), ("v0.2.0", "v0.1.0")])
        with open(U.DATA / "history.jsonl", "a", encoding="utf-8") as f:
            f.write('{"version": "v0.3')                      # a power cut: that line alone is lost
        self.assertEqual(len(U.installs()), 2)

    def test_a_line_dgo_is_told_what_the_version_brought(self):
        d = self.office("ln", at="v0.2.0")
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW=dgo-stable\n")
        U.check()
        f = U.read_facts()
        self.assertEqual([a["id"] for a in f["brings"]["apps"]], ["drive", "mail"], "against the version before it")
        o = U.offer(f)
        self.assertEqual((o["state"], [a["id"] for a in o["list"]["apps"]]), ("line", ["drive", "mail"]))

    def test_a_hold_and_a_take_that_failed_are_in_the_facts(self):
        d = self.client()
        with open(d / ".env", "a", encoding="utf-8") as f:
            f.write("DGO_FOLLOW_HOLD=till Sunday\n")
        (d / "data" / "follow").mkdir(parents=True)
        (d / "data" / "follow" / "state").write_text(
            f"FAILED_TARGET={sh(d, 'rev-parse', 'v0.2.0^{commit}')}\nFAILED_AT=2026-12-28 10:00:00 UTC\n", encoding="utf-8")
        U.check()
        o = U.offer(U.read_facts())
        self.assertEqual((o["hold"], o["failed"]), ("till Sunday", {"version": "v0.2.0", "at": "2026-12-28T10:00:00Z"}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
