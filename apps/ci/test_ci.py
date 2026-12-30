#!/usr/bin/env python3
"""test_ci — the CI app's engine (apps/ci/ci.py, DGO-3855) says what its history holds, and never counts a minute twice.

Each case builds a throwaway git repository (three commits: two trees, the third the first's tree again) and a
history beside it in the shape the git app's listRuns / listRunJobs / jobLog give, then reads the engine's answers:

  * gate_lines() reads gates.sh's «PASS <gate> (N s)» / «FAIL …» lines and puts a `held:` line under its «(0 s)» pass;
  * waste() files each run under ONE kind: a tree its workflow had passed on, a red learned again on the same tree, a
    cancelled run — and never a run on a commit the checkout lacks (`unknown_tree_runs`);
  * a rerun's queue wait starts at its own attempt, never at the first ask; a job carried over from an earlier attempt
    is runner time but in no kind; a job no runner took is waiting, never runner time, and a run none was taken for
    waited until it left the queue; an old job GitHub returns without steps still ran;
  * a log GitHub says it lacks is asked again until it is old or said three times, and a 404 of the hop's own never
    marks it gone;
  * gates_report() counts a gate run again on a tree that gate had passed on, and a held gate as held, not ran;
  * inert_folders() reads packaging/dgo/internal/ci/affected.go's `Inert` from this checkout (one list, not two);
  * write_report() puts every answer the screen draws into ONE file (the tests counted by owner), and none without
    a history; server.py serves it as written, says why when there is none, and lets only the console frame it.

    python3 apps/ci/test_ci.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import datetime as dt
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent


def load(repo: pathlib.Path | None, data: pathlib.Path | None):
    for k, v in (("DGO_CI_REPO", repo), ("DGO_CI_DATA", data)):
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(v)
    spec = importlib.util.spec_from_file_location(f"ci_under_test_{id(repo)}", HERE / "ci.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(repo: pathlib.Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def job(name: str, start: str, end: str, conclusion: str = "success", runner: str = "portable-ssd") -> dict:
    return {"id": abs(hash((name, start))) % 10**9, "name": name, "status": "completed", "conclusion": conclusion,
            "started_at": start, "completed_at": end, "runner": runner, "steps": [
                {"name": "Set up job", "started_at": start, "completed_at": start[:-3] + "30Z"}]}


class Engine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name)
        self.repo, self.data = root / "repo", root / "data"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "a.txt").write_text("one\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-qm", "A")
        self.A = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "a.txt").write_text("two\n")
        git(self.repo, "commit", "-qam", "B")
        self.B = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "a.txt").write_text("one\n")                 # C: a new commit on A's very tree
        git(self.repo, "commit", "-qam", "C")
        self.C = git(self.repo, "rev-parse", "HEAD")
        self.ci = load(self.repo, self.data)

    def tearDown(self):
        self.tmp.cleanup()

    def history(self, runs: list[tuple], gates: dict | None = None):
        """runs: (id, sha, conclusion, created, started, attempt, [jobs])"""
        rs, js = {}, {}
        for rid, sha, concl, created, started, attempt, jobs in runs:
            rs[str(rid)] = {"id": rid, "head_sha": sha, "path": ".github/workflows/gates-hosted.yml",
                            "workflow": "gates-hosted", "branch": "dgo-stable", "status": "completed",
                            "conclusion": concl, "created_at": created, "started_at": started, "attempt": attempt}
            js[str(rid)] = {"jobs": jobs, "_attempt": attempt}
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "runs.json").write_text(json.dumps(rs))
        (self.data / "jobs.json").write_text(json.dumps(js))
        if gates is not None:
            (self.data / "gates.json").write_text(json.dumps(gates))

    def test_gate_lines_read_pass_fail_and_held(self):
        log = ["\ufeff2026-12-20T09:50:03.1Z Current runner version: '2.338.2'",
               "2026-12-20T10:00:01.1Z   PASS  ownership-lint  (7 s)",
               "2026-12-20T10:00:02.1Z   PASS  layering-lint  (0 s)",
               "2026-12-20T10:00:02.2Z       held: passed on this tree (run 1)",
               "2026-12-20T10:05:00.1Z   FAIL  plane-tests-lint  (3300 s)",
               "2026-12-20T10:05:00.2Z       held: never under a FAIL"]
        got = self.ci.gate_lines(log)
        self.assertEqual([(g["gate"], g["verdict"], g["secs"]) for g in got],
                         [("ownership-lint", "PASS", 7), ("layering-lint", "PASS", 0), ("plane-tests-lint", "FAIL", 3300)])
        self.assertEqual(got[1]["held"], "passed on this tree (run 1)")
        self.assertEqual(got[0]["held"], "")
        self.assertEqual(got[2]["held"], "", "a held line belongs under a 0 s pass only")

    def ago(self, minutes: int) -> str:
        import datetime
        now = self.ci.now().replace(second=0, microsecond=0)
        return (now - datetime.timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")

    def test_each_run_is_filed_under_one_kind(self):
        a = self.ago
        self.history([
            (1, self.A, "success", a(600), a(600), 1, [job("gates", a(599), a(540))]),             # 59 min, useful
            (2, self.C, "success", a(480), a(480), 1, [job("gates", a(478), a(418))]),             # A's tree: 60
            (3, self.B, "failure", a(360), a(360), 1, [job("gates", a(360), a(330))]),             # a new red: 30
            (4, self.B, "failure", a(300), a(300), 1, [job("gates", a(300), a(250))]),             # same red: 50
            (5, self.B, "cancelled", a(240), a(240), 1, [job("gates", a(240), a(230), "cancelled")]),  # 10
            (6, "f" * 40, "success", a(200), a(200), 1, [job("gates", a(200), a(150))]),           # not here
            (7, self.B, "success", a(120), a(60), 2, [job("gates", a(57), a(30))]),                # attempt 2: 27
        ])
        w = self.ci.waste(7)
        k = w["kinds"]
        self.assertEqual((k["same_tree"]["runs"], k["same_tree"]["min"]), (1, 60.0))
        self.assertEqual((k["failed_then_same"]["runs"], k["failed_then_same"]["min"]), (1, 50.0))
        self.assertEqual((k["cancelled"]["runs"], k["cancelled"]["min"]), (1, 10.0),
                         "a cancelled run is filed as cancelled, even after a red on its tree — once")
        self.assertEqual(w["unknown_tree_runs"], 1)
        self.assertEqual(w["total_min"], 59 + 60 + 30 + 50 + 10 + 50 + 27)
        self.assertEqual(w["reruns_counted_not_timed"], 1)
        self.assertEqual(w["rerun_span_up_to_min"], 60.0)
        # the rerun waited 3 minutes from ITS attempt's start, not 63 from the first ask
        r7 = [r for r in self.ci.recent(10)["runs"] if r["id"] == 7][0]
        self.assertEqual(r7["wait_min"], 3.0)

    def test_a_job_cancelled_in_the_queue_is_waiting_not_runner_time(self):
        a = self.ago
        queued = {"id": 9, "name": "carrier", "status": "completed", "conclusion": "cancelled",
                  "started_at": a(100), "completed_at": a(77), "runner": "", "steps": []}
        self.history([(1, self.A, "cancelled", a(100), a(100), 1, [queued, job("gates", a(90), a(80), "cancelled")])])
        w = self.ci.waste(7)
        self.assertEqual(w["total_min"], 10.0, "the 23 queued minutes of a job no runner took are not runner time")
        self.assertEqual(w["wait_min"], 10.0, "the wait runs to the first job a runner TOOK")
        self.assertEqual(w["wait_self_min"], 10.0)
        r = self.ci.recent(5)["runs"][0]
        self.assertEqual([j["name"] for j in r["jobs"]], ["gates"])

    def test_our_runner_standing_at_its_door_is_said_apart(self):
        a = self.ago

        def at_door(start, end, done, verdict="success", runner=None):
            j = job("test", a(start), a(done), verdict)
            j["steps"] = [{"name": "Set up job", "started_at": a(start), "completed_at": a(start - 1), "conclusion": "success"},
                          {"name": "Set up runner", "started_at": a(start - 1), "completed_at": a(end),
                           "conclusion": "success" if verdict == "success" else "failure"}]
            j["runner"] = runner or j["runner"]
            return j
        self.history([
            (1, self.A, "success", a(400), a(400), 1, [at_door(400, 379, 350)]),               # 20 at the door, 29 work
            (2, self.B, "failure", a(300), a(300), 1, [at_door(300, 254, 254, "failure")]),    # refused there: 45
            (3, self.B, "cancelled", a(200), a(200), 1, [at_door(200, 189, 189, "cancelled")]),   # 10, filed as cancelled
            (4, self.A, "success", a(100), a(100), 1, [at_door(100, 98, 90, runner="GitHub Actions 7")]),
        ])
        w = self.ci.waste(7)
        self.assertEqual((w["door_min"], w["door_apart_min"], w["door_refused"]), (75.0, 65.0, 1))
        self.assertEqual(w["setup_min"], 4 + 1, "the set-up of a job, and GitHub's own machine's — never our door")
        self.assertEqual(sum(d["door_min"] for d in w["by_day"]), 75.0)
        self.assertEqual(sum(d["total_min"] for d in w["by_day"]), w["total_min"])

    def test_a_job_carried_from_an_earlier_attempt(self):
        a = self.ago
        old = job("decide", a(400), a(395))                       # attempt 1's, not run again
        new = job("gates", a(118), a(60), "failure")              # attempt 3's
        self.history([(1, self.B, "failure", a(420), a(120), 3, [old, new])])
        w = self.ci.waste(7)
        self.assertEqual(w["total_min"], 5 + 58, "each listed job ran once: both are runner time")
        self.assertEqual(w["wait_min"], 2.0, "the wait is the last attempt's, to ITS first job — never 0 from the "
                         "carried job, never 302 from the first ask")
        js = {j["name"]: j["carried"] for j in self.ci.recent(5)["runs"][0]["jobs"]}
        self.assertEqual(js, {"decide": True, "gates": False})

    def test_an_old_job_without_steps_still_ran(self):
        a = self.ago
        old = job("gates", a(90), a(60))
        old["steps"] = []                                         # GitHub stops returning an old job's steps
        self.history([(1, self.A, "success", a(100), a(100), 1, [old])])
        self.assertEqual(self.ci.waste(7)["total_min"], 30.0, "a runner named is a job a runner took")

    def test_a_kind_files_the_last_attempt_only(self):
        a = self.ago
        green = job("gates", a(400), a(300))                      # attempt 1's, green, not run again
        stopped = job("phone", a(118), a(110), "cancelled")       # attempt 2's, cancelled
        self.history([(1, self.B, "cancelled", a(420), a(120), 2, [green, stopped])])
        w = self.ci.waste(7)
        self.assertEqual(w["total_min"], 108.0, "both ran: both are runner time")
        self.assertEqual(w["kinds"]["cancelled"]["min"], 8.0, "the carried green 100 minutes were never cancelled")

    def test_a_run_no_runner_took_waited_until_it_left_the_queue(self):
        a = self.ago
        q = {"id": 7, "name": "apk", "status": "completed", "conclusion": "cancelled", "started_at": a(50),
             "completed_at": a(20), "runner": "", "steps": []}
        self.history([(1, self.A, "cancelled", a(50), a(50), 1, [q])])
        w = self.ci.waste(7)
        self.assertEqual((w["total_min"], w["wait_min"], w["wait_never_min"], w["wait_self_min"]), (0.0, 30.0, 30.0, 0.0))
        r = self.ci.recent(5)["runs"][0]
        self.assertEqual((r["jobs"], r["queued"], r["jobs_read"]), ([], ["apk"], True))
        rep = self.ci.runs_report(7)["workflows"]["gates-hosted.yml"]
        self.assertEqual(rep["wait_p50_min"], 30.0)

    def test_a_404_is_gone_only_when_github_said_it_long_enough(self):
        a = self.ago
        self.history([(1, self.A, "success", a(100), a(100), 1, [job("gates", a(90), a(60))])])
        runs = json.loads((self.data / "runs.json").read_text())
        jobs = json.loads((self.data / "jobs.json").read_text())
        jid = str(jobs["1"]["jobs"][0]["id"])
        (self.data / "gates.json").unlink(missing_ok=True)
        asked = []

        def say(code, provider):
            def call(api, op, body, timeout=90):
                asked.append(body["job"])
                raise self.ci.GitAppError("jobLog: HTTP 404", code, provider)
            return call
        self.ci.call = say(404, False)                            # the hop's own 404: no word about the log
        self.ci.pull_gate_logs("x", "acc", "repo", runs, jobs)
        self.assertNotIn(jid, json.loads((self.data / "gates.json").read_text()))
        self.ci.call = say(404, True)                             # GitHub's: a day-old log, asked again twice more
        for n in (1, 2):
            self.ci.pull_gate_logs("x", "acc", "repo", runs, jobs)
            self.assertEqual(json.loads((self.data / "gates.json").read_text())[jid].get("missing"), n)
        self.ci.pull_gate_logs("x", "acc", "repo", runs, jobs)
        self.assertTrue(json.loads((self.data / "gates.json").read_text())[jid].get("gone"))
        self.ci.pull_gate_logs("x", "acc", "repo", runs, jobs)
        self.assertEqual(len(asked), 4, "a gone log is never asked again")

    def test_a_pull_that_read_no_workflow_says_so_and_stamps_nothing(self):
        # DGO-4322: every listRuns refused → «N runs kept», a fresh pulled.json and rc 0, the old history shown as new
        a = self.ago
        self.history([(1, self.A, "success", a(100), a(100), 1, [job("gates", a(90), a(60))])])
        (self.data / "pulled.json").write_text(json.dumps({"at": "2026-12-01T00:00:00+00:00", "runs": 1}))
        before = {p.name: p.read_bytes() for p in self.data.iterdir()}
        self.ci.git_app = lambda: ("http://door", "acc", "own/repo")
        self.ci.workflows = lambda: [{"file": "gates-hosted.yml"}, {"file": "apk.yml"}]

        def refused(api, op, body, timeout=90):
            raise self.ci.GitAppError(f"{op}: HTTP 502", 502, False)
        self.ci.call = refused
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()) as out:
            rc = self.ci.pull(5)
        self.assertEqual(rc, 2)
        self.assertNotIn("runs kept", out.getvalue())
        self.assertIn("no workflow's runs were read through http://door", err.getvalue())
        self.assertIn("the pull of 2026-12-01T00:00:00+00:00", err.getvalue())
        self.assertEqual({p.name: p.read_bytes() for p in self.data.iterdir()}, before, "nothing in data/ci is touched")

    def test_a_pull_that_read_some_workflows_names_the_rest(self):
        self.ci.git_app = lambda: ("http://door", "acc", "own/repo")
        self.ci.workflows = lambda: [{"file": "gates-hosted.yml"}, {"file": "apk.yml"}]
        self.ci.pull_gate_logs = lambda *a: 0

        def half(api, op, body, timeout=90):
            if op == "listRuns" and body["workflow"] == "apk.yml":
                raise self.ci.GitAppError("listRuns: HTTP 502", 502, False)
            return {"runs": []} if op == "listRuns" else {"jobs": []}
        self.ci.call = half
        self.ci.write_report = lambda: None                  # the screen's file is read from whole workflows, not these stubs
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()) as out:
            rc = self.ci.pull(5)
        self.assertEqual(rc, 0)
        self.assertIn("runs kept", out.getvalue())
        self.assertIn("1 of 2 workflows NOT read now: apk.yml", out.getvalue())
        self.assertEqual(json.loads((self.data / "pulled.json").read_text())["unread"], ["apk.yml"],
                         "a fresh `at` says which workflows it is not the age of")

    def test_a_tree_passed_on_another_branch_proves_nothing_here(self):
        a = self.ago
        self.history([(1, self.A, "success", a(300), a(300), 1, [job("gates", a(299), a(280))]),
                      (2, self.C, "success", a(200), a(200), 1, [job("gates", a(199), a(180))])])
        runs = json.loads((self.data / "runs.json").read_text())
        runs["2"]["branch"] = "hp-dgo"
        (self.data / "runs.json").write_text(json.dumps(runs))
        self.assertEqual(self.ci.waste(7)["kinds"]["same_tree"]["runs"], 0)

    def test_cancelled_on_a_new_tree_is_cancelled(self):
        now = self.ci.now().replace(microsecond=0)
        s = lambda m: (now - __import__("datetime").timedelta(minutes=m)).isoformat().replace("+00:00", "Z")
        self.history([(1, self.A, "success", s(300), s(300), 1, [job("gates", s(299), s(240))]),
                      (2, self.B, "cancelled", s(200), s(200), 1, [job("gates", s(199), s(180), "cancelled")])])
        k = self.ci.waste(7)["kinds"]
        self.assertEqual((k["cancelled"]["runs"], k["cancelled"]["min"]), (1, 19.0))
        self.assertEqual(k["same_tree"]["runs"] + k["failed_then_same"]["runs"], 0)

    def test_gates_again_on_a_passed_tree(self):
        self.history([], gates={
            "11": {"sha": self.A, "started_at": "2099-01-01T00:00:00Z", "whole": True,
                   "gates": [{"gate": "g1", "verdict": "PASS", "secs": 40, "at": "2099-01-01T00:01:00", "held": ""}]},
            "12": {"sha": self.C, "started_at": "2099-01-01T01:00:00Z", "whole": True,
                   "gates": [{"gate": "g1", "verdict": "PASS", "secs": 30, "at": "2099-01-01T01:01:00", "held": ""},
                             {"gate": "g2", "verdict": "PASS", "secs": 0, "at": "2099-01-01T01:02:00",
                              "held": "passed on this tree"}]},
        })
        g = self.ci.gates_report(7)["gates"]
        self.assertEqual((g["g1"]["ran"], g["g1"]["again"], g["g1"]["again_secs"]), (2, 1, 30))
        self.assertEqual((g["g2"]["ran"], g["g2"]["held"]), (0, 1))

    def test_no_history_is_said_not_guessed(self):
        with self.assertRaises(SystemExit):
            self.ci.waste(7)
        self.assertEqual(self.ci.main(["runs"]), 2)

    def _small_inventory(self):
        # the throwaway repo has no gates or workflows to read: the report's own work is what is under test
        self.ci.inventory = lambda: {"gates": [], "workflows": [], "tools": [], "lanes": {},
                                     "tests": [{"path": "apps/a/t1.py", "owner": "apps/a"},
                                               {"path": "apps/a/t2.py", "owner": "apps/a"},
                                               {"path": "apps/b/t.py", "owner": "apps/b"}]}

    def test_the_report_is_one_file_with_every_answer(self):
        self._small_inventory()
        # every pull writes all three files (pull_gate_logs writes gates.json even when it read no gates job)
        self.history([(1, self.A, "success", "2026-12-20T10:00:00Z", "2026-12-20T10:00:00Z", 1,
                       [job("gates", "2026-12-20T10:01:00Z", "2026-12-20T10:11:00Z")])], gates={})
        path = self.ci.write_report()
        self.assertEqual(path, self.data / "report.json")
        rep = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(rep), {"measured_at", "days", "inventory", "runs", "gates", "waste", "recent", "tree"})
        # the screen gets the tests counted by their owner, never 795 paths
        self.assertEqual((rep["inventory"]["tests"], rep["inventory"]["tests_by_owner"]), (3, {"apps/a": 2, "apps/b": 1}))
        self.assertEqual(len(rep["recent"]["runs"]), 1)
        self.assertEqual(self.ci.main(["report"]), 0)

    def test_the_tree_counts_tracked_code_and_the_apps_by_layer(self):
        self._small_inventory()
        (self.repo / "x.py").write_text("a = 1\nb = 2\n")
        (self.repo / "apps" / "x").mkdir(parents=True)
        (self.repo / "apps" / "x" / "app.json").write_text(json.dumps({"id": "x", "layer": 3, "core": True}))
        (self.repo / "untracked.py").write_text("c = 3\n")            # not in git: not the DGO's code
        git(self.repo, "add", "x.py", "apps/x/app.json")
        # a.txt and app.json are no code suffix: (root) is x.py's two lines alone
        self.assertEqual(self.ci.tree(), {"lines": {"(root)": 2}, "layers": {"apps:3": 1}, "core": ["x"]})

    def test_runs_without_gate_lines_still_report(self):
        # a first pull cut short after runs.json: the runs are there, the gates section is empty — never «no history»
        self._small_inventory()
        self.history([(1, self.A, "success", "2026-12-20T10:00:00Z", "2026-12-20T10:00:00Z", 1,
                       [job("gates", "2026-12-20T10:01:00Z", "2026-12-20T10:11:00Z")])])
        rep = self.ci.report()
        self.assertEqual((rep["gates"]["jobs"], rep["gates"]["gates"]), (0, {}))
        self.assertEqual(len(rep["recent"]["runs"]), 1)

    def test_no_history_writes_no_report(self):
        self._small_inventory()
        asked = []
        self.ci.inventory = lambda: asked.append(1) or {}           # the slow reading is not done for nothing
        self.assertIsNone(self.ci.write_report())
        self.assertEqual(asked, [])
        self.assertFalse((self.data / "report.json").exists())
        self.assertEqual(self.ci.main(["report"]), 2)

    def test_the_hours_pull_asks_the_whole_repository_once(self):
        """Every workflow by itself was 80 s of the hour's 150, and the pull was cut before the report (DGO-3855)."""
        now, asked = self.ci.now(), []

        def at(hours):
            return (now - dt.timedelta(hours=hours)).isoformat(timespec="seconds")

        def run(i, hours, status="completed"):
            return {"id": i, "status": status, "conclusion": "skipped", "created_at": at(hours), "attempt": 1}
        page = {None: [run(3, 1), run(2, 5)], "a.yml": [run(2, 5), run(1, 90)], "b.yml": []}

        def call(api, op, body, timeout=90):
            asked.append(body.get("workflow"))
            got = page[body.get("workflow")]
            if isinstance(got, Exception):
                raise got
            return {"runs": got}
        self.ci.call, self.ci.git_app = call, lambda: ("http://x", "a", "r")
        self.ci.workflows = lambda: [{"file": "a.yml"}, {"file": "b.yml"}]
        self.ci.write_report = lambda: None

        def pull(**kw):
            asked.clear()
            self.assertEqual(self.ci.pull(100, **kw), 0)
            return list(asked)

        def pulled(**kw):
            p = self.data / "pulled.json"
            p.write_text(json.dumps({**json.loads(p.read_text()), **kw}))
        self.assertEqual(pull(), ["a.yml", "b.yml"])                # the first one reads every workflow
        self.assertEqual(pull(whole=True), ["a.yml", "b.yml"])
        pulled(at=at(3))
        self.assertEqual(pull(), [None])                            # the page reaches past the last pull: one question
        self.assertEqual(set(json.loads((self.data / "runs.json").read_text())), {"1", "2", "3"})
        pulled(at=at(9))
        self.assertEqual(pull(), [None, "a.yml", "b.yml"])          # a gap: the page ends after the last pull
        pulled(at=at(3), whole_at=at(30))
        self.assertEqual(pull(), ["a.yml", "b.yml"])                # once a day, for an old run asked again
        kept = json.loads((self.data / "runs.json").read_text())
        (self.data / "runs.json").write_text(json.dumps({**kept, "9": run(9, 12, "in_progress")}))
        pulled(at=at(3))
        self.assertEqual(pull(), [None, "a.yml", "b.yml"])          # it was running, and is not on the page
        (self.data / "runs.json").write_text(json.dumps(kept))
        page["b.yml"] = OSError("no answer")
        self.assertEqual(pull(whole=True), ["a.yml", "b.yml"])
        self.assertIsNone(json.loads((self.data / "pulled.json").read_text())["whole_at"])
        self.assertEqual(pull(), ["a.yml", "b.yml"])                # one not read: all are owed
        # GitHub does not know a file that is only here (release-bundle.yml, 29.12): an answer, and nothing is owed
        page["b.yml"] = self.ci.GitAppError("listRuns: HTTP 404", 404, True)
        pull(whole=True)
        pulled(at=at(3))
        self.assertEqual(pull(), [None])
        page["a.yml"] = page["b.yml"]                               # …but a 404 for every one is no access: nothing
        before = (self.data / "pulled.json").read_text()            # was read, so nothing is stamped (DGO-4322)
        self.assertEqual(self.ci.pull(100, whole=True), 2)
        self.assertEqual((self.data / "pulled.json").read_text(), before)
        page["a.yml"], page["b.yml"] = [run(1, 90)], []
        pull(whole=True)
        # an old run asked again: made four days ago, started an hour ago, not on the page
        (self.data / "runs.json").write_text(json.dumps({**kept, "9": {**run(9, 96, "in_progress"), "started_at": at(1)}}))
        pulled(at=at(3))
        self.assertEqual(pull(), [None, "a.yml", "b.yml"])

    def test_a_pull_cut_after_the_list_does_not_read_every_workflow_again(self):
        self.ci.git_app = lambda: ("http://x", "a", "r")
        self.ci.workflows = lambda: [{"file": "a.yml"}]
        self.ci.call = lambda *a, **k: {"runs": []}

        def cut(*a):
            raise KeyboardInterrupt
        self.ci.pull_gate_logs = cut
        with self.assertRaises(KeyboardInterrupt):
            self.ci.pull(100)
        self.assertTrue(json.loads((self.data / "pulled.json").read_text())["whole_at"])

    def test_a_pull_that_cannot_write_asks_github_nothing(self):
        self.data.mkdir(parents=True)
        self.data.chmod(0o555)                                      # as a daemon-made root folder is to this user
        asked = []
        self.ci.git_app = lambda: asked.append(1) or ("http://x", "a", "r")
        try:
            if os.access(self.data, os.W_OK):
                self.skipTest("this user writes anywhere (root): the case cannot be made here")
            self.assertEqual(self.ci.pull(10), 1)
            self.assertEqual(asked, [])
        finally:
            self.data.chmod(0o755)


class Screen(unittest.TestCase):
    """server.py serves the page, the report as the engine wrote it, and a sentence — never a guess — without one."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self.tmp.name)
        os.environ["CI_DATA"] = str(self.data)
        spec = importlib.util.spec_from_file_location("ci_screen_under_test", HERE / "server.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)
        import threading
        from http.server import ThreadingHTTPServer
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), self.mod.Screen)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        os.environ.pop("CI_DATA", None)
        self.tmp.cleanup()

    def get(self, path: str):
        import urllib.error
        import urllib.request
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_without_a_report_it_says_why(self):
        code, _, body = self.get("/api/report")
        rep = json.loads(body)
        self.assertEqual((code, rep["ok"], rep["data"]), (200, True, None))
        self.assertIn("./dgo ci pull", rep["said"])
        self.assertEqual(json.loads(self.get("/healthz")[2])["data"]["report"], False)

    def test_the_report_as_written_and_framed_by_the_console_only(self):
        (self.data / "report.json").write_text(json.dumps({"measured_at": "2026-12-20T18:40+00:00", "days": 7}))
        code, headers, body = self.get("/api/report")
        self.assertEqual((code, json.loads(body)["data"]["days"]), (200, 7))
        self.assertEqual(headers.get("Content-Security-Policy"), "frame-ancestors 'self'")
        self.assertEqual(json.loads(self.get("/healthz")[2])["data"]["measured_at"], "2026-12-20T18:40+00:00")
        code, headers, body = self.get("/")
        self.assertEqual((code, headers.get("Content-Type")), (200, "text/html; charset=utf-8"))
        self.assertIn(b"api/report", body)
        self.assertEqual(self.get("/nope")[0], 404)

    def test_a_broken_request_or_report_is_answered_not_crashed(self):
        import socket
        with socket.create_connection(("127.0.0.1", self.srv.server_address[1]), timeout=5) as s:
            s.sendall(b"GARBAGE\r\n\r\n")
            self.assertIn(b"400", s.recv(200))                          # the stdlib's 400, not a dropped connection
        (self.data / "report.json").write_text("[1, 2]")                # JSON, but not the engine's object
        rep = json.loads(self.get("/api/report")[2])
        self.assertEqual(rep["data"], None)
        self.assertEqual(json.loads(self.get("/healthz")[2])["data"]["report"], False)

    def test_the_hubs_console_may_frame_it(self):
        # vps1's console frames the HP's tile on ci.hp-laptop.console.<domain>, another origin: 'self' alone refused it
        os.environ["CI_FRAME_ANCESTORS"] = "https://console.localhost, javascript:alert(1)"
        os.environ["CI_CONSOLE_URL"] = "https://console.bina-solutions.digital-office.co.il/"
        try:
            self.assertEqual(self.mod.frame_ancestors(), "frame-ancestors 'self' https://console.localhost "
                                                         "https://console.bina-solutions.digital-office.co.il")
        finally:
            os.environ.pop("CI_FRAME_ANCESTORS", None)
            os.environ.pop("CI_CONSOLE_URL", None)


class ReadsWhereItIsHeld(unittest.TestCase):
    def test_inert_is_affected_go_s(self):
        ci = load(None, pathlib.Path(tempfile.gettempdir()) / "ci-test-unused")
        inert = ci.inert_folders()
        self.assertIsNotNone(inert, "apps/ci/core/affected.go's Inert could not be read")
        self.assertIn("issues/", inert)


class FindsTheGitDoor(unittest.TestCase):
    """DGO-4320: on the Dell, whose origin is GitHub itself, `dgo ci pull` refused in 0 s while follow.sh fetched
    «via: the git app of hp-laptop, macbook». git_app() now takes that same door when no remote goes through one."""

    KEYS = ("DGO_FOLLOW_VIA", "DGO_FOLLOW_VIA_PATH", "DGO_GIT_APP")

    def setUp(self):
        self.saved = {k: os.environ.pop(k) for k in self.KEYS if k in os.environ}
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = pathlib.Path(self.tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "remote", "add", "origin", "https://github.com/bina-solution/digital-office")
        self.env('DGO_FOLLOW_VIA="hp-laptop:/git/gh/acct-1/own/repo.git macbook"  # the HP first, then the Mac\n'
                 "DGO_FOLLOW_VIA_PATH=/git/gh/acct-2/own/repo.git\n")
        self.ci = load(self.repo, pathlib.Path(self.tmp.name) / "data")
        self.ports = {"hp-laptop": 9004, "macbook": 9010}
        self.ci.link_port = lambda office: self.ports.get(office)
        self.down, self.asked = set(), []          # the doors that do not answer; every door probed, in order

        def answers(url):
            self.asked.append(url)
            return "HTTP 502" if any(f"git-accounts.{o}:" in url for o in self.down) else ""
        self.ci.door_answers = answers

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.update(self.saved)

    def env(self, text):
        (self.repo / ".env").write_text("DEPLOYMENT_NAME=portable\n" + text, encoding="utf-8")

    def test_the_env_value_is_read_as_the_shell_reads_it(self):
        self.assertEqual(self.ci._env("DGO_FOLLOW_VIA"), "hp-laptop:/git/gh/acct-1/own/repo.git macbook")
        self.assertEqual(self.ci._env("DEPLOYMENT_NAME"), "portable")

    def test_a_plain_github_origin_reads_through_the_office_it_follows(self):
        self.assertEqual(self.ci.git_app(), ("http://git-accounts.hp-laptop:9004", "acct-1", "own/repo"))

    def test_an_office_the_link_does_not_publish_is_passed_over_and_the_shared_path_taken(self):
        del self.ports["hp-laptop"]
        self.assertEqual(self.ci.git_app(), ("http://git-accounts.macbook:9010", "acct-2", "own/repo"))

    def test_the_door_probed_is_the_repositorys_own_proxy_path(self):
        self.ci.git_app()
        self.assertEqual(self.asked, ["http://git-accounts.hp-laptop:9004/git/gh/acct-1/own/repo.git"])

    def test_a_published_door_that_does_not_answer_is_passed_over_as_follow_passes_it(self):
        self.down.add("hp-laptop")
        self.assertEqual(self.ci.git_app(), ("http://git-accounts.macbook:9010", "acct-2", "own/repo"))

    def test_a_list_split_by_commas_is_read_as_follow_reads_it(self):
        # follow.sh: ${VIA//,/ }; .env.ex documents `macbook,vps1`
        self.env("DGO_FOLLOW_VIA=hp-laptop,macbook\nDGO_FOLLOW_VIA_PATH=/git/gh/acct-2/own/repo.git\n")
        self.assertEqual(self.ci.git_app(), ("http://git-accounts.hp-laptop:9004", "acct-2", "own/repo"))
        self.down.add("hp-laptop")
        self.assertEqual(self.ci.git_app(), ("http://git-accounts.macbook:9010", "acct-2", "own/repo"))

    def test_when_no_published_door_answers_the_refusal_says_what_each_said(self):
        self.down.update({"hp-laptop", "macbook"})
        with self.assertRaises(SystemExit) as e:
            self.ci.git_app()
        self.assertIn("hp-laptop: HTTP 502", str(e.exception))
        self.assertIn("macbook: HTTP 502", str(e.exception))

    def test_a_remote_in_the_git_apps_form_still_comes_first(self):
        git(self.repo, "remote", "set-url", "origin", "https://gitapp.example/git/gh/acct-0/own/repo.git")
        self.assertEqual(self.ci.git_app(), ("https://gitapp.example", "acct-0", "own/repo"))

    def test_with_no_door_the_refusal_names_both_ways(self):
        self.env("")
        with self.assertRaises(SystemExit) as e:
            self.ci.git_app()
        self.assertIn("github or origin", str(e.exception))
        self.assertIn("DGO_FOLLOW_VIA", str(e.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
