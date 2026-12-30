"""feed — the app keeps its own history and answers «what runs now», in its own container (DGO-3855, msg 6380).

Until 2026-12-30 the hour's progress run of ONE office pulled the history. The owner moved the app to another computer
of the herd (msg 9377), nothing pulled there, and the screen stood still for a day. So the app pulls wherever it runs:

  Feed.loop()   every CI_PULL_S: the checkout's code as HEAD has it (tree()), then `ci.py pull` — the engine, unchanged
  Feed.now()    the runs GitHub holds unfinished, each with its jobs and the step it stands on, and the last that ended;
                asked when somebody looks, kept CI_NOW_S, so ten viewers are one question

THE TREE COMES FROM GIT, never from the disk: the container is given the checkout's .git, read-only, and writes HEAD's
files into its own folder. What git does not track (.env, data/, a certificate) is not there to be read.
No key is here: the git app of this office or of a linked one (DGO_FOLLOW_VIA) asks GitHub.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import os
import pathlib
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
JOBS_OF = 12                    # the unfinished runs whose jobs are read: a line longer than this is counted, not opened
ENDED = 3                       # the last runs that ended, under the live ones
NO_DOOR_S = 3600                # an office with no git door (a client's) is asked again once an hour


def _int(key: str, default: int) -> int:
    try:
        return max(15, int(os.environ.get(key) or default))
    except ValueError:
        return default


def _stamp() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def store() -> None:
    """The app's own object store, before the first git command: where GIT_OBJECT_DIRECTORY names a folder that is not
    there, git calls the whole repository «not a git repository»."""
    if os.environ.get("GIT_OBJECT_DIRECTORY"):
        pathlib.Path(os.environ["GIT_OBJECT_DIRECTORY"]).mkdir(parents=True, exist_ok=True)


def tree(repo: pathlib.Path) -> str:
    """HEAD's tracked files in `repo`, by an index of our own (GIT_INDEX_FILE): only what changed since is written.
    → '' or why not. GIT_DIR names the checkout's .git, mounted read-only."""
    repo.mkdir(parents=True, exist_ok=True)
    store()
    index = pathlib.Path(os.environ["GIT_INDEX_FILE"])
    pathlib.Path(f"{index}.lock").unlink(missing_ok=True)         # one writer, this loop: a lock left is a dead one's
    r = subprocess.run(["git", "read-tree", "--reset", "-u", "HEAD"], cwd=repo, env={**os.environ, "GIT_WORK_TREE": str(repo)}, capture_output=True, text=True,
                       timeout=900)
    return "" if r.returncode == 0 else (r.stderr.strip().splitlines() or [f"git exit {r.returncode}"])[-1][:200]


def step_of(job: dict) -> str:
    """The step a job stands on: the one in progress, else the one after the last that ended."""
    steps = job.get("steps") or []
    for s in steps:
        if s.get("status") == "in_progress":
            return str(s.get("name") or "")
    left = [s for s in steps if s.get("status") != "completed"]
    return str(left[0].get("name") or "") if left else ""


def row(r: dict, jobs: list[dict] | None) -> dict:
    return {"id": r.get("id"), "workflow": str(r.get("path") or "").rsplit("/", 1)[-1] or r.get("workflow") or "?",
            "branch": r.get("branch"), "sha": str(r.get("head_sha") or r.get("sha") or "")[:9],
            "status": r.get("status"), "conclusion": r.get("conclusion"), "attempt": r.get("attempt"),
            "created_at": r.get("created_at"), "started_at": r.get("started_at"), "updated_at": r.get("updated_at"),
            "jobs": None if jobs is None else [
                {"name": j.get("name"), "status": j.get("status"), "conclusion": j.get("conclusion"),
                 "runner": j.get("runner") or "", "started_at": j.get("started_at"),
                 "completed_at": j.get("completed_at"), "step": step_of(j) if j.get("status") != "completed" else "",
                 "steps": len(j.get("steps") or []),
                 "steps_done": sum(s.get("status") == "completed" for s in j.get("steps") or [])} for j in jobs]}


class Feed:
    def __init__(self, engine, repo: pathlib.Path):
        self.ci, self.repo = engine, repo
        self.pull_s, self.now_s = _int("CI_PULL_S", 600), _int("CI_NOW_S", 45)
        self.none = False                                         # no git door is declared here at all
        self.last: dict = {}                                      # the last pull: at, ok, said
        self._door: tuple | None = None
        self._kept: tuple[float, dict] | None = None
        self._lock = threading.Lock()

    # ── now ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def _ask(self, op: str, body: dict):
        api, account, repo = self._door
        return self.ci.call(api, op, {"account": account, "repo": repo, **body}, timeout=30)

    def _read_now(self) -> dict:
        if self._door is None:
            self._door = self.ci.git_app()                        # SystemExit: no door, said below
        got = self._ask("listRuns", {"limit": 100})
        runs = [r for r in ((got.get("runs", got) if isinstance(got, dict) else got) or [])
                if r.get("conclusion") != "skipped"]
        live = [r for r in runs if r.get("status") != "completed"]
        ended = sorted((r for r in runs if r.get("status") == "completed"),
                       key=lambda r: r.get("updated_at") or "", reverse=True)[:ENDED]

        def jobs(r):
            try:
                d = self._ask("listRunJobs", {"run": int(r["id"])})
                return (d.get("jobs") if isinstance(d, dict) else d) or []
            except Exception as e:                                # noqa: BLE001 — the run is still shown, its jobs unread
                print(f"ci: run {r.get('id')}: jobs not read ({e})", file=sys.stderr)
                return None
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            read = list(pool.map(jobs, live[:JOBS_OF]))
        read += [None] * (len(live) - len(read))
        return {"at": _stamp(), "runs": [row(r, j) for r, j in zip(live, read)], "ended": [row(r, None) for r in ended]}

    def now(self) -> tuple[dict | None, str]:
        """(what runs, '') or (None, why it is not known). One question at a time; its answer serves the rest."""
        with self._lock:
            if self._kept and time.monotonic() - self._kept[0] < self.now_s:
                return self._kept[1], ""
            try:
                d = self._read_now()
            except SystemExit as e:
                print(e, file=sys.stderr)
                return None, "אין בלשכה הזו דלת git שקוראת מ-GitHub, ולכן אין מה להציג כאן"
            except Exception as e:                                # noqa: BLE001 — said on the screen, the door asked anew
                self._door = None
                print(f"ci: what runs now was not read: {type(e).__name__}: {e}", file=sys.stderr)
                return None, "GitHub לא ענה כרגע דרך יישום git"
            self._kept = (time.monotonic(), d)
            return d, ""

    # ── the history ─────────────────────────────────────────────────────────────────────────────────────────────────
    def pull(self) -> None:
        at, said, self.none = _stamp(), "", False
        try:
            said = tree(self.repo)
            if not said:
                r = subprocess.run([sys.executable, str(HERE / "ci.py"), "pull"], capture_output=True, text=True,
                                   timeout=1800)
                sys.stderr.write(r.stderr[-2000:])
                if r.returncode:
                    said = (r.stderr.strip().splitlines() or [f"exit {r.returncode}"])[-1]
                    self.none = "nothing to read" in said and not os.environ.get("DGO_FOLLOW_VIA")
                    said = said[:300]
                else:
                    print((r.stdout.strip().splitlines() or [""])[-1], flush=True)
        except Exception as e:                                    # noqa: BLE001 — said, and the next round goes on: a thread
            # that ended would leave the screen as old as it was, with nothing to say why
            said = f"{type(e).__name__}: {str(e)[:200]}"
        if said:
            print(f"ci: the history was not pulled: {said}", file=sys.stderr, flush=True)
        self.last = {"at": at, "ok": not said, "said": said}

    def loop(self) -> None:
        while True:
            began = time.monotonic()
            self.pull()
            wait = NO_DOOR_S if self.none else self.pull_s
            time.sleep(max(30, wait - (time.monotonic() - began)))
