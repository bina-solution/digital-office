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
