#!/usr/bin/env python3
"""test_list_runs — `listRuns` names each run's WHOLE commit and its workflow FILE (DGO-3101).

An office whose origin is its own git app cannot read GitHub's API in follow (gh_api needs a github.com origin), so
from 2026-12-05 it read only refs/green — which sat in a rewritten history — and said «none green» for four days
while the line was green. follow now asks this app's /listRuns, and decides by the run's workflow file (`path`) and
matches commits exactly (`git rev-list | grep -Fx`): the 12-character `sha` cannot be matched, `head_sha` can.

The GitHub adapter is built without its credential (its `_req` answers a canned GitHub reply), so nothing reaches
GitHub. Run it where the app's own packages are, in the git container:
    docker exec -i <git container> python - < apps/git/tests/test_list_runs.py   (cwd /app)
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.getcwd())

FAIL: list[str] = []
SHA = "d4017298064ee7ae5be2ef4d399393436e7fbabc"


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def main() -> int:
    from adapters.github import GitHubAdapter
    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host = "github.com"
    asked = []

    def req(method, path, **kw):
        asked.append((method, path, kw.get("params")))
        return {"workflow_runs": [{"id": 47813495633, "name": "gates-hosted", "path": ".github/workflows/gates-hosted.yml",
                                   "head_sha": SHA, "head_branch": "dgo-stable", "event": "push",
                                   "status": "completed", "conclusion": "success", "created_at": "2026-12-07T11:47:01Z",
                                   "run_started_at": "2026-12-07T11:47:01Z", "updated_at": "2026-12-07T13:02:44Z",
                                   "run_attempt": 2,
                                   "html_url": "https://github.com/acme/site/actions/runs/47813495633"}]}
    gh._req = req
    got = gh.list_runs("acme/site", branch="dgo-stable", limit=100)
    r = (got.get("runs") or [{}])[0]
    check(asked and asked[0][1] == "/repos/acme/site/actions/runs" and asked[0][2].get("branch") == "dgo-stable"
          and asked[0][2].get("per_page") == 100, "asks GitHub for the branch's runs, a page of 100")
    check(r.get("head_sha") == SHA, "the run names its WHOLE commit (head_sha), as follow matches it")
    check(r.get("sha") == SHA[:12], "…and still its short sha, as every reader before it")
    check(r.get("path") == ".github/workflows/gates-hosted.yml", "the run names its workflow FILE (path)")
    check(r.get("workflow") == "gates-hosted" and r.get("conclusion") == "success", "the name and the verdict, as before")
    check((r.get("started_at"), r.get("updated_at"), r.get("attempt")) ==
          ("2026-12-07T11:47:01Z", "2026-12-07T13:02:44Z", 2), "when the attempt began, last moved, and which it is")
    asked.clear()
    gh.list_runs("acme/site", branch="dgo-stable", limit=100, workflow="gates-hosted.yml")
    check(asked and asked[0][1] == "/repos/acme/site/actions/workflows/gates-hosted.yml/runs",
          "a workflow named → that workflow's runs only (a page of all workflows covers only a few pushes)")

    # listRunJobs: every step as GitHub recorded it, beside the failed ones (DGO-3579, run 50001029906's go job)
    def jobs(method, path, **kw):
        asked.append((method, path, kw.get("params")))
        return {"jobs": [{"id": 154227007400, "name": "go", "status": "completed", "conclusion": "failure",
                          "started_at": "2026-12-17T10:23:22Z", "completed_at": "2026-12-17T10:58:47Z",
                          "runner_name": "portable-ssd", "html_url": "https://github.com/acme/site/actions/runs/1/job/2",
                          "steps": [{"number": 1, "name": "Set up job", "status": "completed", "conclusion": "success",
                                     "started_at": "2026-12-17T10:23:28Z", "completed_at": "2026-12-17T10:23:38Z"},
                                    {"number": 9, "name": "vet, gofmt and the tests of the native core",
                                     "status": "completed", "conclusion": "failure",
                                     "started_at": "2026-12-17T10:34:26Z", "completed_at": "2026-12-17T10:58:39Z"},
                                    {"number": 10, "name": "The proof's next job goes next", "status": "completed",
                                     "conclusion": "skipped", "started_at": "2026-12-17T10:58:39Z",
                                     "completed_at": "2026-12-17T10:58:39Z"}]}]}
    gh._req = jobs
    asked.clear()
    j = (gh.list_run_jobs("acme/site", 50001029906).get("jobs") or [{}])[0]
    check(asked and asked[0][1] == "/repos/acme/site/actions/runs/50001029906/jobs", "asks for the run's jobs")
    check(j.get("failed_steps") == ["vet, gofmt and the tests of the native core"], "the failed steps, as before")
    check([s["number"] for s in j.get("steps") or []] == [1, 9, 10]
          and j["steps"][1] == {"number": 9, "name": "vet, gofmt and the tests of the native core", "status": "completed",
                                "conclusion": "failure", "started_at": "2026-12-17T10:34:26Z",
                                "completed_at": "2026-12-17T10:58:39Z"},
          "every step, the skipped one too, with its times and verdict")
    check((j.get("started_at"), j.get("completed_at"), j.get("runner")) ==
          ("2026-12-17T10:23:22Z", "2026-12-17T10:58:47Z", "portable-ssd"), "the job's own times and its runner")
    print(f"test_list_runs: {len(FAIL)} failing")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
