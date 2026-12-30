# ci — «CI/CD», everything that checks and ships the DGO's code

The one place the DGO's CI is seen and, step by step, kept (DGO-3855; the owner's msg 6380: CI's scripts, lints and
gates living outside an app is an escape from the rule that nothing lives outside one). Step 1 READS: what CI exists,
where each piece runs, what each run cost, and how much of that time was spent on nothing. It runs no gate and asks
GitHub only to read. The plan, its research and the simulation: `ci-artifacts/dgo-3855/`; the CI plan it carries on is
`apps/project-pln/plans/ci-wheel.yaml` (DGO-2582) — never a second plan.

## Verbs (the engine is `ci.py`; every verb takes `--json`)
- `./dgo ci inventory` — the gates (scripts/refactor: GATES.md's number, gates.sh's lane, the workflows that name
  each), G72's tests, the workflows and their jobs (self-hosted = the Dell's runner today, or GitHub's machines), the
  tools in scripts/ci, and the lines of CI outside an app against inside. ~25 s on a loaded HP.
- `./dgo ci pull [--limit N]` — reads the Actions runs of every workflow, their jobs and steps, and every gates job's
  per-gate lines (`PASS <gate> (N s)`, `held:`) through the git app's listRuns / listRunJobs / jobLog into
  `data/ci/`. The only writer there. Minutes the first time (one call per run), then under a minute: one page of
  the whole repository when it reaches back to the last pull, each workflow by itself once a day or with `--whole`.
- `./dgo ci runs [--days 7]` — per workflow: runs, verdicts (ok/red/cancelled/skipped), the runner's minutes, the
  wait in the queue p50/p90.
- `./dgo ci gates [--days 7]` — per gate: ran/held/red, median and most seconds, all minutes, when it ran last, and
  the seconds it ran AGAIN on a tree it had already passed on.
- `./dgo ci waste [--days 7]` — the minutes spent on nothing, each kind apart and never added twice: a run on a tree
  its workflow had passed on (same workflow AND branch), a red learned again on the same tree, runs cancelled, the
  queue (clock, in no total), job set-up, gates on a passed tree. A job no runner took (cancelled while queued: GitHub
  still gives it a start and an end) is waiting, never runner time. Reruns under one run id are COUNTED, not timed:
  listRunJobs gives each job's latest instance, so the replaced attempts are not listed (a carried-over job is).
- `./dgo ci recent [--n 30]` — the last runs that ran, each with its jobs (a carried-over job marked).
- `./dgo ci probes [--apply]` — the gates' probe work trees left behind (`probes.py`, DGO-3899): a detached tree nobody
  touched for 48 hours, clean, used by no process and no container, goes; the rest is counted and named. `make-room`
  runs it by itself when a heavy job is under its disk floor (lib.sh `disk_prune`).
- `./dgo ci report` — writes `data/ci/report.json`, every answer above in one object, re-measured without asking
  GitHub (pull writes it too, at its end).
- The app pulls BY ITSELF every ten minutes (`CI_PULL_S`), in its own container, on whatever computer of the herd it is
  on (`feed.py`); a pull by hand writes the same files. No other clock pulls it.
- In `waste`, `door` is our runner taken and standing until the machine is free (GitHub's step «Set up runner» =
  `apps/ci-runner/prejob.sh`), apart from set-up; `by_day` shows whether a fix of the line moved it.

## The screen (`/a/ci/`, admins)
`server.py` + `static/index.html`; the code is mounted, so a change of it needs a restart and no build (the image is
Python with git and PyYAML). `/api/report` is the engine's `report.json`; `/api/now` asks GitHub which runs are
unfinished, their jobs and the step each stands on, when somebody looks (one question in `CI_NOW_S`, 45 s). A number on
the screen is only ever the engine's. Off by default on a client office; one with no git door asks once an hour.
Of the checkout the container gets `.git` alone, read-only: `feed.tree()` writes HEAD's files under `/work/tree`, and the
commits of runs this checkout never saw are fetched through the git app into `/work/objects`. Nothing untracked is there,
and no key: where this office's git app holds no GitHub account, the linked office of `DGO_FOLLOW_VIA` asks.

## Read, never decided here
Every list is read where it is held, never written a second time: gates from `scripts/refactor/run-gates.py`
(discover_all, unwired_gates, table_numbers) and `scripts/ci/gates.sh --list`; G72's tests from
`plane-tests-lint.py`'s discover(); the inert folders from `apps/ci/core/affected.go`. A list that
cannot be read is said (`NOT READ`), never guessed. Until those files move into this app (the plan's later steps),
the app reads them where they are.

## Traps
- The host cannot resolve the git app's network name (`git`): the engine asks docker for the `git-<DEPLOYMENT_NAME>`
  container's address; `DGO_GIT_APP=http://<ip>:8978` overrides it.
- A run on a commit this checkout lacks is not judged (`unknown_tree_runs`): fetch the branch to judge it.
- The native `dgo` binary claims the verb `ci` (apps/ci/core: affected, graph, go/py-affected); those
  stay native, CI calls them on the built binary. The bash `./dgo ci <verb>` reaches this app's hooks.
- The runner itself is `ci-runner` (the Dell's GitHub runner, its job door and heavy slot): this app reads its
  history, it never drives it. Never rerun a release candidate's jobs from here (the release owner's, DGO-3520).
