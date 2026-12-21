"""versions.py against a real git repository built here (DGO-2612): the line, three offices, a stale remote.

    line (first parent, remote `origin`):  w1 (hp-laptop) ── b1 «line: batch 1 — …» ── w2 (dell) ── b2 «line: batch 2 — …»
    origin/hp-dgo:    b1 ── h1 (its own commit, under apps/demo/)     → holds batch 1, one batch behind, one ahead
    origin/vps1-dgo:  b2                                              → holds batch 2, current
    origin/odd-dgo:   an unrelated root                               → off the line
    old/dgo-stable:   w1 (older than origin's)                        → never the line
    local hp-dgo:     b1 ── h1 ── h2                                  → THIS office's truth when DGO_BRANCH=hp-dgo
"""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import versions  # noqa: E402


def sh(cwd, *args, env=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout.strip()


class VersionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        r = cls.root = cls.tmp.name
        sh(r, "init", "-q", "-b", "dgo-stable")
        t = [1_800_000_000]

        def commit(path, msg, author="user"):
            t[0] += 60
            p = os.path.join(r, path)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(msg + "\n")
            sh(r, "add", "-A")
            env = dict(os.environ, GIT_AUTHOR_NAME=author, GIT_AUTHOR_EMAIL="a@b", GIT_COMMITTER_NAME="c",
                       GIT_COMMITTER_EMAIL="c@d", GIT_AUTHOR_DATE=f"{t[0]} +0000", GIT_COMMITTER_DATE=f"{t[0]} +0000")
            sh(r, "commit", "-q", "-m", msg, env=env)
            return sh(r, "rev-parse", "HEAD")

        w1 = commit("platform/a.txt", "platform: one", "Bina Claude (hp-laptop)")
        b1 = commit("BATCHES", "line: batch 1 — the first")
        sh(r, "checkout", "-q", "-b", "hp-dgo")
        h1 = commit("apps/demo/x.txt", "demo: the HP's own")
        sh(r, "update-ref", "refs/remotes/origin/hp-dgo", h1)
        commit("apps/demo/y.txt", "demo: not pushed yet")
        sh(r, "checkout", "-q", "dgo-stable")
        commit("apps/demo/z.txt", "demo: the Dell's", "Bina Claude (dell)")
        commit("platform-base/console/c.txt", "console: a change", "Bina Claude (dell)")
        b2 = commit("BATCHES", "line: batch 2 — the second")
        sh(r, "update-ref", "refs/remotes/origin/dgo-stable", b2)
        sh(r, "update-ref", "refs/remotes/origin/vps1-dgo", b2)
        sh(r, "update-ref", "refs/remotes/old/dgo-stable", w1)
        sh(r, "checkout", "-q", "--orphan", "odd")
        sh(r, "rm", "-rq", "--cached", ".")
        odd = commit("odd.txt", "an unrelated root")
        sh(r, "update-ref", "refs/remotes/origin/odd-dgo", odd)
        sh(r, "checkout", "-q", "-f", "dgo-stable")
        cls.b1 = b1
        versions.GIT_DIR = os.path.join(r, ".git")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_reading(self):
        d = versions.read("hp-dgo", "dgo-stable")
        self.assertEqual(d["remote"], "origin")                       # the newest line, never the stale remote
        self.assertEqual(d["line"]["label"], "batch 2")
        by = {o["branch"]: o for o in d["offices"]}
        hp = by["hp-dgo"]
        self.assertTrue(hp["here"])
        self.assertEqual(hp["from"], "local")                         # this office reads its own branch
        self.assertEqual((hp["holds"], hp["behind"], hp["batches_behind"], hp["ahead"]), ("batch 1", 3, 1, 2))
        self.assertEqual(hp["name"], "HP")
        self.assertEqual(d["offices"][0]["branch"], "hp-dgo")         # this office first
        vps1 = by["vps1-dgo"]
        self.assertEqual((vps1["holds"], vps1["behind"], vps1["batches_behind"], vps1["ahead"]), ("batch 2", 0, 0, 0))
        self.assertEqual(by["odd-dgo"]["behind"], -1)                 # off the line: holds nothing read
        self.assertEqual(by["odd-dgo"]["holds"], "")

    def test_batches_and_waiting(self):
        d = versions.read("hp-dgo", "")
        self.assertEqual(d["follow"], "dgo-stable")
        b = {x["label"]: x for x in d["batches"]}
        self.assertEqual(list(b), ["batch 2", "batch 1"])             # newest first
        self.assertEqual(b["batch 2"]["by"], ["Dell"])                # the offices whose commits the batch carries
        self.assertEqual(b["batch 1"]["by"], ["HP"])
        self.assertEqual(b["batch 2"]["summary"], "the second")
        self.assertFalse(b["batch 2"]["here"])
        self.assertTrue(b["batch 1"]["here"])
        w = {(x["kind"], x["id"]): x["files"] for x in d["waiting"]}
        self.assertEqual(w, {("app", "demo"): 1, ("core", "console"): 1, ("other", "BATCHES"): 1})

    def test_follow_state(self):
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8") as f:
            f.write("LAST_AT=2026-12-03 14:10:45 UTC\nLAST_RESULT=blocked\nLAST_DETAIL=local changes in a b\nNOTICE=1\n")
        try:
            self.assertEqual(versions.follow_state(f.name), {"last_at": "2026-12-03 14:10:45 UTC",
                                                            "last_result": "blocked",
                                                            "last_detail": "local changes in a b"})
            self.assertEqual(versions.follow_state(f.name + ".none"), {})
        finally:
            os.unlink(f.name)

    def test_failed_reading_keeps_the_good_one(self):
        versions._cache.update(at=0.0, body=None, busy=False)
        versions._keep({"ok": False, "error": "EIO"})                 # nothing good yet: the failure is the answer
        self.assertEqual(versions._cache["body"]["error"], "EIO")
        versions._keep({"ok": True, "line": "b2"})
        versions._keep({"ok": False, "error": "EIO again"})           # a good one stays, saying the last try failed
        self.assertEqual(versions._cache["body"], {"ok": True, "line": "b2", "last_error": "EIO again"})
        self.assertLess(versions._cache["at"], versions.time.time() - versions.TTL + versions.RETRY + 1)
        versions._cache.update(at=0.0, body=None, busy=False)

    def test_a_client_office_follows_the_public_main(self):
        """A client office (DGO-3540): origin is the public copy — main and dev only, one tagged commit per release —
        and the office stands on office/<name>, its own commits over the release it took. Read as dgo-stable, its
        card said «no remote here carries dgo-stable» and never offered the update (Kol BaRama, 2026-12-19)."""
        saved = versions.GIT_DIR
        with tempfile.TemporaryDirectory() as r:
            sh(r, "init", "-q", "-b", "main")
            env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@b", GIT_COMMITTER_NAME="c",
                       GIT_COMMITTER_EMAIL="c@d")

            def commit(path, msg):
                with open(os.path.join(r, path), "a", encoding="utf-8") as f:
                    f.write(msg + "\n")
                sh(r, "add", "-A")
                sh(r, "commit", "-q", "-m", msg, env=env)
                return sh(r, "rev-parse", "HEAD")

            r12 = commit("VERSION", "DGO 0.3.12 — n8n starts")
            sh(r, "tag", "-a", "v0.3.12", "-m", "0.3.12", env=env)      # annotated: read through its peeled commit
            sh(r, "checkout", "-q", "-b", "office/examplen")
            commit("own.txt", "the office's own fix")
            sh(r, "checkout", "-q", "main")
            r40 = commit("VERSION", "DGO v0.4.0 — the line 3131f028")
            sh(r, "update-ref", "refs/follow/tags/v0.4.0", r40)          # where follow.sh keeps a fetched tag
            r42 = commit("VERSION", "DGO v0.4.2 — the line f6db0136")
            sh(r, "tag", "v0.4.2")
            sh(r, "update-ref", "refs/remotes/origin/main", r42)
            sh(r, "update-ref", "refs/remotes/origin/dev", r12)
            sh(r, "checkout", "-q", "office/examplen")
            versions.GIT_DIR = os.path.join(r, ".git")
            try:
                d = versions.read("office/examplen", "main")
                self.assertEqual((d["remote"], d["follow"], d["line"]["label"]), ("origin", "main", "v0.4.2"))
                me = next(o for o in d["offices"] if o["here"])
                self.assertEqual((me["branch"], me["name"], me["from"]), ("office/examplen", "examplen", "local"))
                self.assertEqual((me["holds"], me["behind"], me["batches_behind"], me["ahead"]), ("v0.3.12", 2, 2, 1))
                self.assertEqual([b["label"] for b in d["batches"]], ["v0.4.2", "v0.4.0", "v0.3.12"])
                self.assertEqual([b["here"] for b in d["batches"]], [False, False, True])
                self.assertEqual(len(d["offices"]), 1)                   # origin/main and origin/dev are no offices
                sh(r, "merge", "-q", "--no-edit", "v0.4.2", env=env)     # the office takes the release
                versions.GIT_DIR = os.path.join(r, ".git")
                me = next(o for o in versions.read("office/examplen", "main")["offices"] if o["here"])
                self.assertEqual((me["holds"], me["behind"]), ("v0.4.2", 0))
                with self.assertRaisesRegex(versions.GitError, "no remote here carries dgo-stable"):
                    versions.read("office/examplen", "")                     # the old reading: the line is never found
            finally:
                versions.GIT_DIR = saved

    def test_no_line(self):
        saved = versions.GIT_DIR
        with tempfile.TemporaryDirectory() as r:
            sh(r, "init", "-q")
            versions.GIT_DIR = os.path.join(r, ".git")
            try:
                with self.assertRaises(versions.GitError):
                    versions.read("hp-dgo", "")
            finally:
                versions.GIT_DIR = saved


if __name__ == "__main__":
    unittest.main()
