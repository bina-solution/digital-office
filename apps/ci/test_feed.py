#!/usr/bin/env python3
"""test_feed.py — the app's own pull and its «what runs now» (feed.py, DGO-3855): python3 apps/ci/test_feed.py"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import ci                                                          # noqa: E402
import feed                                                        # noqa: E402

RUNS = [
    {"id": 5, "path": ".github/workflows/go-test.yml", "branch": "hp-dgo", "head_sha": "a" * 40, "status": "in_progress",
     "conclusion": None, "created_at": "2026-12-30T10:00:00Z", "started_at": "2026-12-30T10:00:00Z"},
    {"id": 4, "path": ".github/workflows/phone.yml", "branch": "hp-dgo", "head_sha": "b" * 40, "status": "queued",
     "conclusion": None, "created_at": "2026-12-30T09:59:00Z"},
    {"id": 3, "path": "x/wrap.yml", "status": "completed", "conclusion": "skipped", "updated_at": "2026-12-30T10:09:00Z"},
    {"id": 2, "path": "x/gates.yml", "status": "completed", "conclusion": "success", "updated_at": "2026-12-30T09:00:00Z"},
]
JOBS = {"jobs": [{"name": "test", "status": "in_progress", "runner": "portable-ssd", "steps": [
    {"name": "Set up job", "status": "completed"}, {"name": "Set up runner", "status": "in_progress"},
    {"name": "test", "status": "pending"}]}]}


def engine(asked, fail=()):
    def call(api, op, body, timeout=0):
        asked.append(op)
        if op in fail:
            raise ci.GitAppError(f"{op}: HTTP 502", 502)
        return RUNS if op == "listRuns" else JOBS
    return types.SimpleNamespace(git_app=lambda: asked.append("door") or ("http://git:1", "acc", "o/r"), call=call)


class Now(unittest.TestCase):
    def feed(self, *a, **k):
        asked: list = []
        return feed.Feed(engine(asked, *a, **k), pathlib.Path("/nowhere")), asked

    def test_the_unfinished_runs_come_with_their_jobs_and_the_step_they_stand_on(self):
        f, _ = self.feed()
        d, said = f.now()
        self.assertEqual(said, "")
        self.assertEqual([(r["id"], r["workflow"], r["status"]) for r in d["runs"]],
                         [(5, "go-test.yml", "in_progress"), (4, "phone.yml", "queued")])
        j = d["runs"][0]["jobs"][0]
        self.assertEqual((j["step"], j["steps_done"], j["steps"], j["runner"]), ("Set up runner", 1, 3, "portable-ssd"))
        self.assertEqual([r["id"] for r in d["ended"]], [2])       # a skipped run ran nothing

    def test_ten_viewers_are_one_question(self):
        f, asked = self.feed()
        for _ in range(10):
            f.now()
        self.assertEqual((asked.count("listRuns"), asked.count("door")), (1, 1))

    def test_a_run_whose_jobs_were_not_read_is_still_shown(self):
        f, _ = self.feed(fail=("listRunJobs",))
        d, _ = f.now()
        self.assertEqual([r["jobs"] for r in d["runs"]], [None, None])

    def test_no_answer_is_said_never_an_empty_line_and_the_door_is_looked_for_again(self):
        f, asked = self.feed(fail=("listRuns",))
        self.assertIsNone(f.now()[0])
        self.assertTrue(f.now()[1])
        self.assertEqual(asked.count("door"), 2)

    def test_an_office_with_no_door_says_so(self):
        def none():
            raise SystemExit("ci: … nothing to read")
        d, said = feed.Feed(types.SimpleNamespace(git_app=none), pathlib.Path("/nowhere")).now()
        self.assertIsNone(d)
        self.assertIn("דלת git", said)


class Pull(unittest.TestCase):
    def test_a_pull_that_breaks_is_said_and_never_ends_the_loop(self):
        f = feed.Feed(None, pathlib.Path("/nowhere"))
        with mock.patch.object(feed, "tree", side_effect=UnicodeDecodeError("utf-8", b"x", 0, 1, "bad")):
            f.pull()
        self.assertFalse(f.last["ok"])
        self.assertIn("UnicodeDecodeError", f.last["said"])

    def test_only_an_office_that_declares_no_door_waits_the_long_wait(self):
        r = subprocess.CompletedProcess([], 1, "", "ci: no git app " + "x" * 400 + " — nothing to read\n")
        for via, none in (("", True), ("hp-laptop:/git/gh/a/o/r.git", False)):
            f = feed.Feed(None, pathlib.Path("/nowhere"))
            with mock.patch.object(feed, "tree", return_value=""), mock.patch.object(feed.subprocess, "run", return_value=r), \
                    mock.patch.dict(os.environ, {"DGO_FOLLOW_VIA": via}):
                f.pull()
            self.assertEqual((f.none, f.last["ok"]), (none, False))


class Tree(unittest.TestCase):
    def test_head_is_written_without_what_git_does_not_track_and_follows_it(self):
        with tempfile.TemporaryDirectory() as t:
            src, out = pathlib.Path(t, "src"), pathlib.Path(t, "work", "tree")
            src.mkdir()
            clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

            def git(*a):
                subprocess.run(["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
                                "-c", "core.hooksPath=/dev/null", *a], check=True, capture_output=True, env=clean)
            git("init", "-q")
            (src / "a.txt").write_text("1")
            (src / "gone.txt").write_text("1")
            (src / ".env").write_text("SECRET=1")
            git("add", "a.txt", "gone.txt")
            git("commit", "-qm", "1")
            env = {**clean, "GIT_DIR": str(src / ".git"), "GIT_INDEX_FILE": str(pathlib.Path(t, "work", "index")),
                   # the app's own store, not there yet: without the folder git knows no repository at all
                   "GIT_OBJECT_DIRECTORY": str(pathlib.Path(t, "work", "objects")),
                   "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(src / ".git/objects")}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(feed.tree(out), "")
                self.assertEqual(sorted(p.name for p in out.iterdir()), ["a.txt", "gone.txt"])
                (src / "a.txt").write_text("2")
                git("rm", "-q", "gone.txt")
                git("commit", "-qam", "2")
                pathlib.Path(t, "work", "index.lock").touch()      # a pull that was killed midway
                self.assertEqual(feed.tree(out), "")
                self.assertEqual([(p.name, p.read_text()) for p in out.iterdir()], [("a.txt", "2")])


class Commits(unittest.TestCase):
    def test_a_commit_the_checkout_lacks_is_read_into_the_apps_own_store_and_the_checkout_is_not_written(self):
        with tempfile.TemporaryDirectory() as t:
            far, here, own = (pathlib.Path(t, n) for n in ("git/gh/acc/o/r.git", "here", "own"))
            clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}

            def git(at, *a):
                return subprocess.run(["git", "-C", str(at), "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c",
                                       "core.hooksPath=/dev/null", *a], check=True, capture_output=True, text=True,
                                      env=clean).stdout.strip()
            for d in (far, here):
                d.mkdir(parents=True)
                git(d, "init", "-q")
            git(far, "commit", "-q", "--allow-empty", "-m", "1")
            git(far, "config", "uploadpack.allowAnySHA1InWant", "true")
            sha, gone = git(far, "rev-parse", "HEAD"), "f" * 40
            env = {**clean, "GIT_DIR": str(here / ".git"), "GIT_OBJECT_DIRECTORY": str(own),
                   "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(here / ".git/objects")}
            before = sorted(str(p) for p in (here / ".git").rglob("*"))
            with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(ci, "REPO", here), \
                    mock.patch.object(ci, "history", lambda days: ([{"head_sha": sha}, {"head_sha": gone}], {})):
                self.assertEqual(ci.fetch_commits(f"file://{t}", "acc", "o/r"), 1)      # the one nobody has
                self.assertTrue(ci.tree_of(sha, {}))
                self.assertEqual(sorted(str(p) for p in (here / ".git").rglob("*")), before)
                del os.environ["GIT_OBJECT_DIRECTORY"]                                  # a checkout: never written
                with mock.patch.object(ci.subprocess, "run", side_effect=AssertionError):
                    self.assertEqual(ci.fetch_commits(f"file://{t}", "acc", "o/r"), 0)


class Port(unittest.TestCase):
    def test_the_links_port_is_read_from_the_compiled_registry_where_there_is_no_dgo_to_ask(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"DGO_CI_REGISTRY": t}):
            pathlib.Path(t, "remote.hp.git-accounts.json").write_text(json.dumps({"link_port": 9004, "port": 8978}))
            self.assertEqual(ci.link_port("hp"), 9004)
            self.assertIsNone(ci.link_port("mac"))


if __name__ == "__main__":
    unittest.main()
