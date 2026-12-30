#!/usr/bin/env python3
"""ci.py — the engine of the CI app, «CI/CD» (DGO-3855; the owner's msg 6380): what CI this DGO has, where each piece
of it runs, what each run cost, and how much of that time was spent on nothing.

    ci.py inventory [--json]          every unit of CI in the tree: the gates (GATES.md's number, the lane gates.sh runs
                                      it in, the workflows that name it), G72's tests, the workflows and their jobs (the
                                      machine each runs on), the CI tools in scripts/ci, and how much of it lives outside
                                      an app
    ci.py pull [--limit N]            read the Actions runs of every workflow, and each finished run's jobs and steps,
                                      through the git app (its listRuns/listRunJobs) into data/ci/ — the only writer
    ci.py runs [--days N] [--json]    per workflow, from what pull kept: runs, the runner's minutes, the wait in the
                                      queue, the verdicts
    ci.py gates [--days N] [--json]   per gate, from the gates jobs' logs pull kept: ran/held/red, seconds, last run,
                                      and the seconds it ran again on a tree it had already passed on
    ci.py waste [--days N] [--json]   the minutes spent on nothing, each kind measured on its own (see waste())
    ci.py recent [--n N] [--json]     the last runs that ran, each with its jobs, as the screen draws them
    ci.py report [--json]             data/ci/report.json, everything the screen draws (pull writes it too) — the
                                      screen reads only this file

READ, NEVER DECIDED HERE. Every list is read from the thing that holds it, never written down a second time: the gates
from scripts/refactor/run-gates.py (discover_all, unwired_gates, table_numbers) and scripts/ci/gates.sh --list, G72's
tests from plane-tests-lint.py's own discover(), the folders no app's suite reads from apps/ci/core's
`Inert`. A list that cannot be read is said as unknown, never guessed. Until those files move into this app (the plan,
ci-artifacts/dgo-3855), this app reads them where they are.

NOTHING HERE RUNS A GATE OR A TEST, and nothing here asks GitHub to run anything: inventory reads files, pull reads the
git app, runs and waste read what pull kept. Exit 0 when it answered; 2 when what it needs cannot be read (no history
yet: `ci.py pull` first; the git app did not answer).
"""
from __future__ import annotations

import argparse
import datetime as dt
import http.client
import importlib.util
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = pathlib.Path(__file__).resolve().parent
REPO = pathlib.Path(os.environ.get("DGO_CI_REPO") or HERE.parents[1])
DATA = pathlib.Path(os.environ.get("DGO_CI_DATA") or REPO / "data" / "ci")
WORKFLOWS = REPO / ".github" / "workflows"
REFACTOR = REPO / "scripts" / "refactor"
#: A job log GitHub says it lacks is «gone» (never asked again) past this age, or after this many answers that say so
#: (GitHub keeps a run's logs 90 days by default; a repository may keep fewer).
GONE_DAYS, GONE_MISSES = 30, 3

#: The parts of today's CI that live outside an app, by folder — what the plan moves into this one.
OUTSIDE = ["scripts/refactor", "scripts/ci", ".github/workflows"]
#: Code of CI that already lives in an app.
INSIDE = ["apps/ci", "apps/ci-runner"]
CODE = {".py", ".sh", ".mjs", ".js", ".go", ".yml", ".yaml", ""}


# ── reading the lists where they are ─────────────────────────────────────────────────────────────────────────────────
def _module(path: pathlib.Path, name: str):
    """The file at `path` as a module, or None (it is missing, or importing it failed: said by the caller)."""
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception as e:                                       # noqa: BLE001 — any failure is «cannot be read»
        print(f"ci: {path.relative_to(REPO)} could not be read ({type(e).__name__}: {e})", file=sys.stderr)
        return None


def lines_of(p: pathlib.Path) -> int:
    try:
        with open(p, "rb") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def first_line(p: pathlib.Path) -> str:
    """The first sentence a file says of itself: its docstring's or its header comment's first line."""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for raw in text.splitlines()[:30]:
        s = raw.strip()
        if not s or s.startswith("#!") or s in ('"""', "'''") or s.startswith(("from __future__", "import ", "set -")):
            continue
        s = s.lstrip("#").strip().strip('"').strip("'").strip()
        if s:
            return s[:160]
    return ""


def gates_lane(flag: str) -> list[str] | None:
    """scripts/ci/gates.sh's own list for a lane ('' = all, --fast, --slow), or None when it cannot answer."""
    sh = REPO / "scripts" / "ci" / "gates.sh"
    if not sh.exists():
        return None
    try:
        r = subprocess.run(["bash", str(sh), *([flag] if flag else []), "--list"], cwd=REPO, capture_output=True,
                           text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [s.strip() for s in r.stdout.splitlines() if s.strip()] if r.returncode == 0 else None


def inert_folders() -> list[str] | None:
    """apps/ci/core's `Inert` (the folders no app's suite reads), or None."""
    src = REPO / "apps" / "ci" / "core" / "affected.go"
    try:
        m = re.search(r"^var Inert = \[\]string\{([^}]*)\}", src.read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return re.findall(r'"([^"]+)"', m.group(1)) if m else None


def workflow_doc(p: pathlib.Path) -> dict:
    try:
        import yaml                                               # the runner's and every office's Python has it
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception as e:                                        # noqa: BLE001
        return {"_error": f"{type(e).__name__}: {e}"}


def where(runs_on) -> str:
    """The machine a job's `runs-on` names: the Dell's self-hosted runner, GitHub's machines, or a matrix."""
    labels = runs_on if isinstance(runs_on, list) else [runs_on]
    text = " ".join(str(x) for x in labels)
    if "${{" in text:
        return "matrix"
    if "self-hosted" in text:
        return "self-hosted"                                      # labels portable[,ssd]: the Dell's runner today
    return "github-hosted"


def workflows() -> list[dict]:
    out = []
    for p in sorted(WORKFLOWS.glob("*.yml")):
        d = workflow_doc(p)
        on = d.get(True, d.get("on")) if isinstance(d, dict) else None
        triggers = sorted(on) if isinstance(on, dict) else ([on] if isinstance(on, str) else list(on or []))
        paths = []
        if isinstance(on, dict) and isinstance(on.get("push"), dict):
            paths = list(on["push"].get("paths") or []) + [f"!{x}" for x in on["push"].get("paths-ignore") or []]
        jobs = []
        for jid, j in (d.get("jobs") or {}).items() if isinstance(d, dict) else []:
            j = j or {}
            steps = j.get("steps") or []
            text = json.dumps(steps, ensure_ascii=False)
            jobs.append({"id": jid, "runs_on": j.get("runs-on"), "where": where(j.get("runs-on")),
                         "steps": len(steps), "timeout_min": j.get("timeout-minutes"),
                         "needs": j.get("needs") if isinstance(j.get("needs"), list) else
                         ([j["needs"]] if j.get("needs") else []),
                         "gates_lanes": sorted({lane for lane, rx in (("fast", r"gates\.sh[^\"\n]*--fast"),
                                                                       ("slow", r"gates\.sh[^\"\n]*--slow"))
                                                if re.search(rx, text)}),
                         "_text": text})
        out.append({"file": p.name, "name": (d.get("name") if isinstance(d, dict) else None) or p.stem,
                    "triggers": [str(t) for t in triggers], "push_paths": paths, "lines": lines_of(p),
                    "jobs": jobs, "error": d.get("_error") if isinstance(d, dict) else None})
    return out


def inventory() -> dict:
    rg = _module(REFACTOR / "run-gates.py", "dgo_ci_run_gates")
    g72 = _module(REFACTOR / "plane-tests-lint.py", "dgo_ci_g72")
    wfs = workflows()
    lanes = {"all": gates_lane(""), "fast": gates_lane("--fast"), "slow": gates_lane("--slow")}
    gates_md = (REFACTOR / "GATES.md").read_text(encoding="utf-8", errors="replace") \
        if (REFACTOR / "GATES.md").exists() else ""

    stems = rg.discover_all() if rg else sorted(p.stem for p in REFACTOR.glob("*.py"))
    numbers = dict((s, n) for n, s in rg.table_numbers(stems, gates_md)) if rg else {}
    unwired = set(rg.unwired_gates()) if rg else set()
    gates = []
    for s in stems:
        p = REFACTOR / f"{s}.py"
        lane = ("slow" if s in (lanes["slow"] or []) else "fast") if s in (lanes["all"] or []) else ""
        named_by = sorted({f"{w['file']}:{j['id']}" for w in wfs for j in w["jobs"]
                           if f"refactor/{s}.py" in j["_text"] or (lane and lane in j["gates_lanes"])})
        gates.append({"stem": s, "number": numbers.get(s, ""), "lane": lane, "named_by": named_by,
                      "unwired": s in unwired, "lines": lines_of(p), "says": first_line(p)})

    tests = []
    if g72:
        for t in g72.discover(REPO):
            rel = t.relative_to(REPO).as_posix()
            parts = rel.split("/")
            owner = parts[1] if parts[0] in ("apps", "platform-base") and len(parts) > 2 else parts[0]
            tests.append({"path": rel, "owner": owner, "lines": lines_of(t)})

    tools = [{"path": p.relative_to(REPO).as_posix(), "lines": lines_of(p), "says": first_line(p)}
             for p in sorted((REPO / "scripts" / "ci").iterdir()) if p.is_file()] \
        if (REPO / "scripts" / "ci").is_dir() else []

    def count(folders):
        n = files = 0
        for f in folders:
            for p in (REPO / f).rglob("*"):
                if p.is_file() and p.suffix in CODE and "__pycache__" not in p.parts and "node_modules" not in p.parts \
                        and "screenshots" not in p.parts:
                    n += lines_of(p)
                    files += 1
        return {"folders": folders, "files": files, "lines": n}

    for w in wfs:
        for j in w["jobs"]:
            j.pop("_text", None)
    return {"gates": gates, "lanes": {k: (len(v) if v is not None else None) for k, v in lanes.items()},
            "tests": tests, "workflows": wfs, "tools": tools, "inert": inert_folders(),
            "outside_apps": count(OUTSIDE), "inside_apps": count(INSIDE),
            "unread": [n for n, v in (("run-gates.py", rg), ("plane-tests-lint.py", g72)) if v is None]
            + [f"gates.sh {k}" for k, v in lanes.items() if v is None]}


# ── history: the git app's Actions runs ──────────────────────────────────────────────────────────────────────────────
REMOTE = re.compile(r"^(https?://[^/\s]+)/git/gh/([^/\s]+)/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def git_app() -> tuple[str, str, str]:
    """(api, account, owner/repo) — the git app the checkout's GitHub remote goes through, as follow.sh reads it.
    DGO_GIT_APP overrides the address (the host cannot resolve the network's name `git`: the container's address)."""
    for name in ("github", "origin"):
        r = subprocess.run(["git", "-C", str(REPO), "remote", "get-url", name], capture_output=True, text=True)
        m = REMOTE.match(r.stdout.strip()) if r.returncode == 0 else None
        if m:
            api = os.environ.get("DGO_GIT_APP") or m.group(1)
            if not os.environ.get("DGO_GIT_APP") and m.group(1).startswith("http://git:"):
                dep = os.environ.get("DEPLOYMENT_NAME") or _env("DEPLOYMENT_NAME")
                ip = subprocess.run(["docker", "inspect", "-f",
                                     "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}", f"git-{dep}"],
                                    capture_output=True, text=True).stdout.split()
                if ip:
                    api = f"http://{ip[0]}:{m.group(1).rsplit(':', 1)[1]}"
            return api, m.group(2), f"{m.group(3)}/{m.group(4)}"
    # …or, where no remote goes through a git app of this office (the Dell's origin is GitHub itself), the door the office
    # FOLLOWS through: a linked office's git app, as DGO_FOLLOW_VIA declares it (DGO-4320 — `dgo ci pull` read nothing
    # on the office whose runner runs the proof, while `dgo follow status` fetched «via: the git app of hp-laptop, …»)
    # — the first that ANSWERS, in order, as follow.sh takes it: a published door whose office is down is passed over
    tried = []
    for office, api, account, repo, path in via_doors():
        why = door_answers(api + path)
        if not why:
            return api, account, repo
        tried.append(f"{office}: {why}")
    raise SystemExit("ci: no git app to read runs through — no remote in the git app's form (github or origin), and no "
                     "linked office of DGO_FOLLOW_VIA whose git app the link publishes and answers"
                     + (f" ({'; '.join(tried)})" if tried else "") + " — nothing to read")


#: a DGO_FOLLOW_VIA entry's path, the git app's own form: /git/gh/<account>/<owner>/<repo>[.git]
VIA_PATH = re.compile(r"^/git/gh/([^/\s]+)/([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def via_doors():
    """(office, api, account, owner/repo, path) for each linked office DGO_FOLLOW_VIA names, in its order — yielded one
    at a time, so the link is asked about an office only once the one before it did not answer — the door
    scripts/follow.sh fetches through (resolve_src): the list split on spaces and commas as follow.sh splits it
    (`macbook,vps1`), the port the link publishes for that office's git-accounts app, and the entry's own path or
    DGO_FOLLOW_VIA_PATH. An office the link does not publish is left out, as follow.sh leaves it. `here`, this office's
    own git app, is left out too: this reads a linked office's door only (DGO-4320)."""
    via = os.environ.get("DGO_FOLLOW_VIA") or _env("DGO_FOLLOW_VIA")
    shared = os.environ.get("DGO_FOLLOW_VIA_PATH") or _env("DGO_FOLLOW_VIA_PATH")
    for entry in via.replace(",", " ").split():
        office, _, path = entry.partition(":")
        path = path if path.startswith("/") else shared
        m = VIA_PATH.match(path)
        if not office or office == "here" or not m:
            continue
        port = link_port(office)
        if port:
            yield office, f"http://git-accounts.{office}:{port}", m.group(1), f"{m.group(2)}/{m.group(3)}", path


def door_answers(url: str, timeout: int = 20) -> str:
    """'' when the git app at `url` (its proxy path for the repository) answers what `git ls-remote` asks first —
    follow.sh's probe of a door before it fetches; else what it said, short."""
    req = urllib.request.Request(url.rstrip("/") + "/info/refs?service=git-upload-pack", headers={"User-Agent": "dgo-ci"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "" if r.status == 200 else f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except (OSError, ValueError, http.client.HTTPException) as e:     # a reply that is no HTTP: no answer either
        return f"{type(e).__name__}: {str(e)[:80]}"


def link_port(office: str) -> int | None:
    """The port the link publishes for `office`'s git-accounts app — what `dgo remote` itself calls, as follow.sh asks
    it (registry.link_port, else the app's own port); None when the link does not publish it."""
    # the compiled registry holds the same port, and the app's own container has it and no `dgo` that can run (DGO-3855)
    kept = os.environ.get("DGO_CI_REGISTRY")
    if kept:
        d = _read(pathlib.Path(kept) / f"remote.{office}.git-accounts.json", {})
        return int(d.get("link_port") or 0) or None if isinstance(d, dict) else None
    dgo = REPO / "dgo" if (REPO / "dgo").is_file() else REPO / "bb"
    try:
        r = subprocess.run([str(dgo), "remote", office, "git-accounts", "--json"], capture_output=True, text=True,
                           timeout=60)
        d = json.loads(r.stdout)
        return int((d.get("registry") or {}).get("link_port") or d["app"]["port"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def _env(key: str) -> str:
    """A value of the checkout's .env as the shell reads it: its quotes removed and a comment after it dropped — the
    Dell's `DGO_FOLLOW_VIA="hp-laptop:/git/gh/… macbook"  # the HP first, …` (DGO-4320); a line shlex cannot read is
    taken as before."""
    try:
        for line in (REPO / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith(f"{key}="):
                raw = line.split("=", 1)[1].strip()
                try:
                    return " ".join(shlex.split(raw, comments=True))
                except ValueError:
                    return raw.strip('"')
    except OSError:
        pass
    return ""


class GitAppError(RuntimeError):
    """The git app said no. `code` is the HTTP status (0: no status); `provider` is True when GitHub itself answered
    (the git app passed its words on as provider_error) — a 404 of the hop's own (a route that is not there) is not
    GitHub's «this log does not exist»."""

    def __init__(self, text: str, code: int = 0, provider: bool = False):
        super().__init__(text)
        self.code, self.provider = code, provider


PAGE = 100                      # the runs one question asks for
WHOLE_HOURS = 24                # every workflow is read by itself at least this often


def call(api: str, op: str, body: dict, timeout: int = 90):
    req = urllib.request.Request(f"{api.rstrip('/')}/{op}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "dgo-ci"})
    code = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        # the git app's own words survive the hop (its Hebrew error and the provider's), with the status beside them
        code = e.code
        try:
            got = json.loads(e.read() or b"{}")
        except ValueError:
            got = {}
        got = got if isinstance(got, dict) else {}
        got["error"] = " · ".join(x for x in (f"HTTP {e.code}", str(got.get("error") or ""),
                                              str(got.get("provider_error") or "")) if x)
    if not isinstance(got, dict) or not got.get("ok"):
        got = got if isinstance(got, dict) else {}
        raise GitAppError(f"{op}: {got.get('error') or 'no answer'}", code, bool(got.get("provider_error")))
    return got.get("data")


def _write(path: pathlib.Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        os.chmod(tmp, 0o644)                                      # mkstemp's 0600 would hide it from the screen
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def _read(path: pathlib.Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def newest_runs(api: str, account: str, repo: str, limit: int, runs: dict, last: dict) -> list | None:
    """The repository's newest runs in one question, when they are all that moved since the last pull; None when a page
    per workflow is owed: once in WHOLE_HOURS (an old run asked again keeps its old place in the list, far behind this
    page), when the page does not reach the last pull, or when a run kept unfinished since the last whole reading is not on it."""
    whole, at = ts(last.get("whole_at")), ts(last.get("at"))
    if not runs or not whole or not at or (now() - whole).total_seconds() > WHOLE_HOURS * 3600:
        return None
    try:
        got = call(api, "listRuns", {"account": account, "repo": repo, "limit": limit})
    except Exception as e:                                        # noqa: BLE001 — said, and each workflow asked instead
        print(f"  the whole repository: not read ({e})", file=sys.stderr)
        return None
    rs = (got.get("runs", got) if isinstance(got, dict) else got) or []
    here = {str(r.get("id")) for r in rs}
    made = [t for t in (ts(r.get("created_at")) for r in rs) if t]
    day = whole - dt.timedelta(hours=WHOLE_HOURS)                 # GitHub itself ends a run that waited a day
    gone = [i for i, r in runs.items() if r.get("status") != "completed" and i not in here
            and (ts(r.get("started_at") or r.get("created_at")) or day) > day]     # asked again, it starts anew
    if not made or min(made) > at or gone:
        return None
    return rs


def pull(limit: int, whole: bool = False) -> int:
    # asked before the first call to GitHub, not found at the first write after all of them: the screen's compose binds
    # data/ci, and a daemon that comes up before any pull creates the folder as ITS user (root) — this user cannot write
    try:
        DATA.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"ci: cannot make {DATA} ({e.strerror}) — nothing read", file=sys.stderr)
        return 1
    if not os.access(DATA, os.W_OK):
        print(f"ci: {DATA} is not writable by this user (made by the container's start before the first pull, as "
              f"root?) — nothing read; it must be this user's, as the checkout is", file=sys.stderr)
        return 1
    api, account, repo = git_app()
    runs = _read(DATA / "runs.json", {})
    jobs = _read(DATA / "jobs.json", {})
    last = _read(DATA / "pulled.json", {})
    # one page of the whole repository when it reaches the last pull (2 s), else a page per workflow (22 of them were 80 s
    # of the hour's 150 on a busy HP, and the hour cut the pull before the screen's file was written — DGO-3855)
    missed, read, began = False, 0, now().isoformat(timespec="seconds")
    newest = None if whole else newest_runs(api, account, repo, limit, runs, last)
    for r in newest or []:
        runs[str(r.get("id"))] = r
    if newest is not None:
        print(f"  the whole repository: {len(newest)} runs, back past the last pull", flush=True)
    wfs, unread = workflows() if newest is None else [], []
    for w in wfs:
        try:
            got = call(api, "listRuns", {"account": account, "repo": repo, "workflow": w["file"], "limit": limit})
        except Exception as e:                                    # noqa: BLE001 — said, and the next workflow read
            # GitHub's own 404: a workflow file of this checkout it does not know yet. That is an answer, not a page owed —
            # unless nothing at all was read, where a 404 is a token with no access
            unknown = isinstance(e, GitAppError) and e.code == 404 and e.provider
            missed = missed or not unknown
            print(f"  {w['file']}: not read ({e})", file=sys.stderr)
            unread.append(w["file"])
            continue
        rs = got.get("runs", got) if isinstance(got, dict) else got
        read += 1
        for r in rs or []:
            runs[str(r.get("id"))] = r
        print(f"  {w['file']}: {len(rs or [])} runs", flush=True)
    if wfs and len(unread) == len(wfs):
        # nothing was read now: no «runs kept» line and no fresh pulled.json, which the screen and the reports show as
        # the history's age — what data/ci holds is an earlier pull's (DGO-4322)
        before = _read(DATA / "pulled.json", {}).get("at")
        print(f"ci: no workflow's runs were read through {api} (all {len(wfs)} refused, each said above) — nothing was "
              f"pulled now; data/ci keeps " + (f"the pull of {before}" if before else "no pull yet"), file=sys.stderr)
        return 2
    _write(DATA / "runs.json", runs)
    # kept with the list, before the jobs, the logs and the report: a pull cut after it goes on from here, and never reads
    # every workflow again each hour. A workflow that was not read, or a short page, leaves the next pull to read them all
    whole_at = last.get("whole_at") if newest is not None else \
        None if missed or not read or limit < PAGE else began
    _write(DATA / "pulled.json", {**last, "at": began, "runs": len(runs), "repo": repo, "whole_at": whole_at})
    n = 0
    for rid, r in sorted(runs.items(), key=lambda kv: kv[1].get("created_at") or "", reverse=True):
        done = r.get("status") == "completed"
        if not done or r.get("conclusion") == "skipped":
            continue
        # a run asked again is a new attempt under the same id: its jobs are read again when the attempt moved
        if rid in jobs and jobs[rid].get("_attempt") == r.get("attempt"):
            continue
        try:
            got = call(api, "listRunJobs", {"account": account, "repo": repo, "run": int(rid)})
        except Exception as e:                                    # noqa: BLE001
            print(f"  run {rid}: jobs not read ({e})", file=sys.stderr)
            continue
        got = got if isinstance(got, dict) else {"jobs": got}
        got["_attempt"] = r.get("attempt")
        jobs[rid] = got
        n += 1
        if n % 25 == 0:
            _write(DATA / "jobs.json", jobs)
    _write(DATA / "jobs.json", jobs)
    logs = pull_gate_logs(api, account, repo, runs, jobs)
    _write(DATA / "pulled.json", {"at": began, "runs": len(runs), "jobs_read": n,
                                  "gate_logs_read": logs, "repo": repo, "whole_at": whole_at,
                                  "unread": unread})              # its age is not theirs: the workflows NOT read now
    print(f"ci: {len(runs)} runs kept, the jobs of {n} and the gate lines of {logs} jobs read now — "
          f"{DATA.relative_to(REPO) if DATA.is_relative_to(REPO) else DATA}"
          + (f"; {len(unread)} of {len(wfs)} workflows NOT read now: {', '.join(unread)}" if unread else ""))
    fetch_commits(api, account, repo)
    write_report()
    return 0


# ── the screen's one file ────────────────────────────────────────────────────────────────────────────────────────────
def tree() -> dict:
    """The whole DGO's structure (the owner: «scan the whole structure»): tracked lines of code per top folder, the
    apps per layer, and which apps say `core`."""
    files = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True).stdout.split(b"\0")
    code = {".py", ".sh", ".mjs", ".js", ".go", ".ts", ".tsx", ".ps1", ".cmd", ".yml", ".yaml", ".html", ".css",
            ".kt", ".swift"}
    by: dict[str, int] = {}
    for f in files:
        f = f.decode(errors="replace")
        if not f or "/node_modules/" in f or pathlib.PurePosixPath(f).suffix not in code:
            continue
        top = f.split("/")[0] if "/" in f else "(root)"
        by[top] = by.get(top, 0) + lines_of(REPO / f)
    layers: dict[str, int] = {}
    core = []
    for p in sorted(list((REPO / "apps").glob("*/app.json")) + list((REPO / "platform-base").glob("*/app.json"))):
        try:
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        k = f"{p.parts[-3]}:{m.get('layer')}"
        layers[k] = layers.get(k, 0) + 1
        if m.get("core"):
            core.append(m["id"])
    return {"lines": dict(sorted(by.items(), key=lambda kv: -kv[1])), "layers": layers, "core": core}


def report(days: float = 7, n: int = 40) -> dict:
    """Everything the screen draws, in one object: the inventory (its tests counted by their owner — 795 paths would be
    most of the page), the runs, the gates, the waste, the last runs and the tree. Raises SystemExit with no history —
    asked FIRST, before the inventory's minute of reading."""
    if _read(DATA / "runs.json", None) is None:
        raise SystemExit(2)
    try:
        gates = gates_report(days)
    except SystemExit:                      # runs kept, gate lines not read yet (a first pull cut short): none, as waste()
        gates = {"days": days, "jobs": 0, "gone_logs": 0, "missing_logs": 0, "partial_logs": 0, "gates": {}}
    inv = inventory()
    owners: dict[str, int] = {}
    for t in inv.pop("tests"):
        owners[t["owner"]] = owners.get(t["owner"], 0) + 1
    inv["tests_by_owner"] = dict(sorted(owners.items(), key=lambda kv: -kv[1]))
    inv["tests"] = sum(owners.values())
    return {"measured_at": now().isoformat(timespec="minutes"), "days": days, "inventory": inv,
            "runs": runs_report(days), "gates": gates, "waste": waste(days), "recent": recent(n), "tree": tree()}


def write_report() -> pathlib.Path | None:
    """data/ci/report.json — the one file the screen draws the history from, written after each pull (feed.py's, in the
    app's container, or a `./dgo ci pull` by hand). None when there is no history to report."""
    try:
        rep = report()
    except SystemExit:
        return None
    _write(DATA / "report.json", rep)
    return DATA / "report.json"


#: One gate's line in a gates job's log, as scripts/ci/gates.sh prints it: «  PASS  <gate>  (<n> s)».
GATE_LINE = re.compile(r"^(\S+)\s+(PASS|FAIL)\s+([\w.-]+)\s+\((\d+) s\)\s*$")
HELD_LINE = re.compile(r"^\S+\s+held: (.*)$")


def gate_lines(log: list[str]) -> list[dict]:
    """Each gate a gates job ran, in order: {gate, verdict, secs, at, held} — `held` is why it was not run
    (scripts/ci/held.py's line under a «(0 s)» pass), '' when it ran."""
    out: list[dict] = []
    for line in log:
        m = GATE_LINE.match(line.lstrip("\ufeff"))
        if m:
            out.append({"gate": m.group(3), "verdict": m.group(2), "secs": int(m.group(4)), "at": m.group(1)[:19],
                        "held": ""})
            continue
        h = HELD_LINE.match(line.lstrip("\ufeff"))
        if h and out and out[-1]["secs"] == 0 and not out[-1]["held"]:
            out[-1]["held"] = h.group(1)[:200]
    return out


def pull_gate_logs(api: str, account: str, repo: str, runs: dict, jobs: dict) -> int:
    """The gate lines of every finished job that ran gates.sh (gates-hosted's `gates` and `slow`) and that a runner
    took, each read once — a job's log does not change once it finished (a rerun is a new job id). A log GitHub itself
    says it does not have is asked again by the next pulls, and kept as `gone` (never asked again) only once the job is
    older than GONE_DAYS or GitHub said so GONE_MISSES times: a day-old log GitHub could not find (12-19's 1.5 h gates
    job) is not «past retention», and a 404 of the hop's own is no answer about the log at all. Any other failure, and a
    log that came back empty, is asked again by the next pull."""
    kept = _read(DATA / "gates.json", {})
    n = 0
    for rid, got in jobs.items():
        r = runs.get(rid) or {}
        if not str(r.get("path", "")).endswith("gates-hosted.yml"):
            continue
        for j in got.get("jobs") or []:
            jid = str(j.get("id"))
            if j.get("name") not in ("gates", "slow") or j.get("status") != "completed" or not ran(j) \
                    or (jid in kept and not kept[jid].get("missing")):
                continue
            head = {"run": rid, "job": j.get("name"), "sha": r.get("head_sha") or "", "branch": r.get("branch"),
                    "conclusion": j.get("conclusion"), "started_at": j.get("started_at")}
            try:
                d = call(api, "jobLog", {"account": account, "repo": repo, "job": int(jid), "lines": 3000}, timeout=120)
            except Exception as e:                                # noqa: BLE001
                print(f"  job {jid}: log not read ({e})", file=sys.stderr)
                if isinstance(e, GitAppError) and e.code == 404 and e.provider:
                    misses = int((kept.get(jid) or {}).get("missing") or 0) + 1
                    old = (now() - (ts(j.get("completed_at")) or now())).days >= GONE_DAYS
                    kept[jid] = {**head, "gone": True, "gates": []} if old or misses >= GONE_MISSES else \
                        {**head, "missing": misses, "gates": []}
                continue
            log = (d.get("lines") or []) if isinstance(d, dict) else []
            if not log:
                print(f"  job {jid}: an empty log — asked again next time", file=sys.stderr)
                continue
            kept[jid] = {**head, "log_lines": len(log), "whole": len(log) < 3000, "gates": gate_lines(log)}
            n += 1
            _write(DATA / "gates.json", kept)                     # a pull cut short keeps what it read: the next one goes on
    _write(DATA / "gates.json", kept)
    return n


def gates_report(days: float) -> dict:
    """Per gate, over the gates jobs pull kept: how often it ran, its seconds (median, most, all), when it ran last and
    how, how often it was held, and the seconds it spent running again on a tree it had already PASSED on (the same
    tree: the verdict was known — scripts/ci/held.py holds exactly these since 552ee7ae0)."""
    kept = _read(DATA / "gates.json", None)
    if kept is None:
        raise SystemExit(2)
    since = now() - dt.timedelta(days=days)
    trees: dict = {}
    passed: dict[str, set] = {}
    per: dict[str, dict] = {}
    for jid, j in sorted(kept.items(), key=lambda kv: kv[1].get("started_at") or ""):
        if (ts(j.get("started_at")) or since) < since:
            continue
        tree = tree_of(j.get("sha") or "", trees) if j.get("sha") else ""
        for g in j.get("gates") or []:
            p = per.setdefault(g["gate"], {"ran": 0, "held": 0, "fail": 0, "secs": [], "again_secs": 0, "again": 0,
                                           "last_at": "", "last": ""})
            if g["held"]:
                p["held"] += 1
            else:
                p["ran"] += 1
                p["secs"].append(g["secs"])
                if tree and tree in passed.get(g["gate"], set()):
                    p["again"] += 1
                    p["again_secs"] += g["secs"]
            p["fail"] += g["verdict"] == "FAIL"
            p["last_at"], p["last"] = g["at"], g["verdict"] + (" (held)" if g["held"] else "")
            if g["verdict"] == "PASS" and tree:
                passed.setdefault(g["gate"], set()).add(tree)
    for p in per.values():
        s = sorted(p.pop("secs"))
        p["median_s"] = s[len(s) // 2] if s else 0
        p["max_s"] = s[-1] if s else 0
        p["total_s"] = sum(s)
    jobs_in = [j for j in kept.values() if (ts(j.get("started_at")) or since) >= since]
    read = [j for j in jobs_in if not j.get("gone") and not j.get("missing")]
    return {"days": days, "jobs": len(read), "gone_logs": sum(1 for j in jobs_in if j.get("gone")),
            "missing_logs": sum(1 for j in jobs_in if j.get("missing")),
            "partial_logs": sum(1 for j in read if not j.get("whole")),
            "gates": dict(sorted(per.items(), key=lambda kv: -kv[1]["total_s"]))}


# ── what the history says ────────────────────────────────────────────────────────────────────────────────────────────
def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ts(s) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def secs(a, b) -> float:
    a, b = ts(a), ts(b)
    return max(0.0, (b - a).total_seconds()) if a and b else 0.0


def history(days: float) -> tuple[list[dict], dict]:
    runs = _read(DATA / "runs.json", None)
    if runs is None:
        raise SystemExit(2)
    jobs = _read(DATA / "jobs.json", {})
    since = now() - dt.timedelta(days=days)
    keep = [r for r in runs.values() if (ts(r.get("created_at")) or since) >= since]
    return sorted(keep, key=lambda r: r.get("created_at") or ""), jobs


def ran(j: dict) -> bool:
    """A job that a runner took. GitHub gives a job cancelled while it QUEUED a start and an end too — with no runner
    and no step (910 such jobs in the HP's history of 2026-12-20): that is waiting, never runner time. A runner OR a
    step is enough: GitHub stops returning an old job's steps (665 jobs of July–August named their runner, no step)."""
    return bool(j.get("started_at") and (j.get("runner") or j.get("steps")))


def attempt_start(r: dict) -> dt.datetime | None:
    """When the run's last attempt started (GitHub's run_started_at, `started_at` here), for a run asked again; None for
    a first attempt. listRunJobs gives each job's LATEST instance: a job the rerun did not run again is the earlier
    attempt's, carried over, and the replaced instances of the jobs it did run again are not listed at all."""
    if int(r.get("attempt") or 1) <= 1:
        return None
    a, c = ts(r.get("started_at")), ts(r.get("created_at"))
    return a if a and (c is None or a > c) else None


def carried(r: dict, j: dict) -> bool:
    """A job of an earlier attempt that the last attempt did not run again."""
    a, s = attempt_start(r), ts(j.get("started_at"))
    return bool(a and s and s < a)


def run_cost(r: dict, jobs: dict) -> dict:
    """One run's measures from its jobs:
    - busy: the runner's seconds per machine, each job a runner took from its start to its end — every job listed ran
      once, a carried-over one in an earlier attempt; `now` is THIS attempt's share, the only part whose outcome is the
      run's conclusion (a waste kind files `now`, never the carried minutes).
    - wait: from the ask (this attempt's start, for a rerun) to the first job a runner took in this attempt; when no
      runner took any (all cancelled in the queue), to the last of them leaving the queue. `waited` says it was measured.
    - setup: the steps that set a job up (no check ran in them).
    - door: our own runner taken and standing: GitHub's «Set up runner» step is the runner's job-started hook, and on
      ours that is apps/ci-runner/prejob.sh waiting for the heavy slot, memory and a cool machine (DGO-3654). It was filed as set-up,
      where 307 of a day's 649 minutes read as «checkout and clean-up». `door_refused`: the run is red for a job that
      ended at that door (one cancelled there is not)."""
    js = (jobs.get(str(r.get("id"))) or {}).get("jobs") or []
    busy = {"self-hosted": 0.0, "github-hosted": 0.0}
    now = 0.0
    starts, first_kind, queued_end = [], {}, []
    setup = door = 0.0
    refused = False
    for j in js:
        if carried(r, j):
            if ran(j):
                busy["github-hosted" if str(j.get("runner")).startswith("GitHub Actions") else "self-hosted"] += \
                    secs(j.get("started_at"), j.get("completed_at"))
            continue
        if not ran(j):
            if j.get("completed_at"):
                queued_end.append(j["completed_at"])
            continue
        s = secs(j.get("started_at"), j.get("completed_at"))
        kind = "github-hosted" if str(j.get("runner")).startswith("GitHub Actions") else "self-hosted"
        busy[kind] += s
        now += s
        starts.append(j["started_at"])
        first_kind[j["started_at"]] = kind
        for st in j.get("steps") or []:
            if st.get("name") == "Set up runner" and kind == "self-hosted":
                door += secs(st.get("started_at"), st.get("completed_at"))
                # cancelled while it waited fails this step too (prejob.sh give_up): that is no red
                refused = refused or (st.get("conclusion") == "failure" and r.get("conclusion") == "failure")
            elif st.get("name") in ("Set up job", "Set up runner", "Initialize containers") or \
                    str(st.get("name", "")).startswith(("Run actions/checkout", "Checkout", "Post ", "Complete job")):
                setup += secs(st.get("started_at"), st.get("completed_at"))
    first = min(starts, key=lambda x: ts(x) or now_utc_min()) if starts else None
    # a run asked again waits from its own attempt's start, never from the first ask (GitHub keeps its created_at)
    a = attempt_start(r)
    asked = a.isoformat() if a else r.get("created_at")
    end = first or (max(queued_end, key=lambda x: ts(x) or now_utc_min()) if queued_end else None)
    return {"busy": busy, "now": now, "wait": secs(asked, end) if end else 0.0, "waited": bool(end),
            "wait_on": first_kind.get(first, "") if first else "", "setup": setup,
            "door": door, "door_refused": refused, "jobs_read": bool(js), "head_sha": r.get("head_sha") or "", "branch": r.get("branch") or ""}


def now_utc_min() -> dt.datetime:
    return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def runs_report(days: float) -> dict:
    rs, jobs = history(days)
    by: dict[str, dict] = {}
    for r in rs:
        w = by.setdefault(r.get("path", "").rsplit("/", 1)[-1] or r.get("workflow") or "?",
                          {"runs": 0, "success": 0, "failure": 0, "cancelled": 0, "skipped": 0, "other": 0,
                           "self_min": 0.0, "hosted_min": 0.0, "wait_min": [], "unread": 0})
        w["runs"] += 1
        c = r.get("conclusion") or r.get("status") or "other"
        w[c if c in ("success", "failure", "cancelled", "skipped") else "other"] += 1
        cost = run_cost(r, jobs)
        if not cost["jobs_read"] and r.get("status") == "completed" and r.get("conclusion") != "skipped":
            w["unread"] += 1
        w["self_min"] += cost["busy"]["self-hosted"] / 60
        w["hosted_min"] += cost["busy"]["github-hosted"] / 60
        if cost["waited"]:
            w["wait_min"].append(cost["wait"] / 60)
    for w in by.values():
        ws = sorted(w.pop("wait_min"))
        w["wait_p50_min"] = round(ws[len(ws) // 2], 1) if ws else None
        w["wait_p90_min"] = round(ws[min(len(ws) - 1, int(len(ws) * 0.9))], 1) if ws else None
        w["self_min"] = round(w["self_min"], 1)
        w["hosted_min"] = round(w["hosted_min"], 1)
    return {"days": days, "since": (now() - dt.timedelta(days=days)).isoformat(timespec="minutes"),
            "pulled": _read(DATA / "pulled.json", {}), "workflows": dict(sorted(by.items(),
                                                                               key=lambda kv: -kv[1]["self_min"]))}


def recent(n: int, workflow: str = "") -> dict:
    """The last `n` runs that ran (skipped ones are left out), newest first, each with its jobs as the screen draws
    them: name, machine, start and end, verdict, the steps that failed. `workflow` narrows to one file."""
    runs = _read(DATA / "runs.json", None)
    if runs is None:
        raise SystemExit(2)
    jobs = _read(DATA / "jobs.json", {})
    out = []
    for r in sorted(runs.values(), key=lambda r: r.get("created_at") or "", reverse=True):
        wf = r.get("path", "").rsplit("/", 1)[-1] or r.get("workflow") or "?"
        if r.get("conclusion") == "skipped" or (workflow and wf != workflow):
            continue
        cost = run_cost(r, jobs)
        # the jobs a runner took; one carried over from an earlier attempt is marked, so a timeline never stretches
        # a rerun over the hours between its attempts without saying so
        js = [{"name": j.get("name"), "runner": j.get("runner") or "", "started_at": j.get("started_at"),
               "completed_at": j.get("completed_at"), "conclusion": j.get("conclusion") or j.get("status"),
               "min": round(secs(j.get("started_at"), j.get("completed_at")) / 60, 1),
               "failed_steps": j.get("failed_steps") or [], "carried": carried(r, j)}
              for j in (jobs.get(str(r.get("id"))) or {}).get("jobs") or [] if ran(j)]
        # this attempt's jobs no runner took (cancelled in the queue): named, so «read, nothing ran» is said as such
        queued = [j.get("name") for j in (jobs.get(str(r.get("id"))) or {}).get("jobs") or []
                  if not ran(j) and not carried(r, j) and j.get("status") == "completed"]
        out.append({"id": r.get("id"), "workflow": wf, "branch": r.get("branch"), "sha": (r.get("head_sha") or "")[:9],
                    "event": r.get("event"), "status": r.get("status"), "conclusion": r.get("conclusion"),
                    "attempt": r.get("attempt"), "created_at": r.get("created_at"), "updated_at": r.get("updated_at"),
                    "wait_min": round(cost["wait"] / 60, 1),
                    "runner_min": round((cost["busy"]["self-hosted"] + cost["busy"]["github-hosted"]) / 60, 1),
                    "jobs_read": cost["jobs_read"], "jobs": js, "queued": queued})
        if len(out) >= n:
            break
    return {"runs": out, "pulled": _read(DATA / "pulled.json", {})}


def fetch_commits(api: str, account: str, repo: str, days: float = 7) -> int:
    """The commits of the last runs that this checkout lacks, read through the same git app into an object store of our
    own (GIT_OBJECT_DIRECTORY, the app's container; the checkout's is behind it, read-only): the app may run on an
    office whose checkout never saw another office's branch, and a run on a commit it lacks is not judged — 55 of a
    week's on the Dell (DGO-3855). Without a store of our own nothing is fetched: a checkout is never written here.
    → how many are still missing."""
    if not os.environ.get("GIT_OBJECT_DIRECTORY"):
        return 0
    pathlib.Path(os.environ["GIT_OBJECT_DIRECTORY"]).mkdir(parents=True, exist_ok=True)

    def missing() -> list[str]:
        return sorted(s for s in {r.get("head_sha") or "" for r in history(days)[0]} if s and not tree_of(s, {}))

    def fetch(shas: list[str], timeout: int) -> bool:
        try:
            return subprocess.run(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "fetch", "-q", "--no-tags",
                                   "--no-write-fetch-head", f"{api.rstrip('/')}/git/gh/{account}/{repo}.git", *shas],
                                  cwd=REPO, capture_output=True, timeout=timeout).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
    want = missing()
    if want and not fetch(want, 300):
        for s in want[:10]:                                       # one that GitHub no longer has refuses them all
            fetch([s], 60)
    left = missing() if want else []
    if want:
        print(f"ci: {len(want) - len(left)} commits this checkout lacked were read"
              + (f", {len(left)} are not to be had" if left else ""))
    return len(left)


def tree_of(sha: str, cache: dict) -> str:
    """The commit's tree, or '' when this checkout does not hold the commit (then nothing is said of it)."""
    if sha not in cache:
        r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "-q", "--verify", f"{sha}^{{tree}}"],
                           capture_output=True, text=True)
        cache[sha] = r.stdout.strip() if r.returncode == 0 else ""
    return cache[sha]


def changed_paths(a: str, b: str) -> list[str] | None:
    r = subprocess.run(["git", "-C", str(REPO), "diff", "--name-only", a, b], capture_output=True, text=True)
    return [x for x in r.stdout.splitlines() if x] if r.returncode == 0 else None


def waste(days: float) -> dict:
    """The minutes of the runners spent on nothing, each kind measured on its own and never added twice:

    - same_tree: a workflow run again on a tree it had already PASSED on (a re-push of an identical tree, a batch that
      moved only a ref) — the verdict was known before it started. Measured by the commit's tree in this checkout; a
      commit this checkout lacks is counted under `unknown_tree`, never as waste.
    - inert_only: a run whose change since the same workflow's previous green on its branch touched only the folders
      no app's suite reads (apps/ci/core's Inert) — what the core's gates read may still have changed,
      so this is the APPS' share of waste, said apart.
    - cancelled: the minutes a run held the runner before it was cancelled (superseded, or by hand).
    - failed_then_same: a red run followed on the same branch by a run of the same workflow on the SAME tree — the
      second learned again what the first had said (a rerun with nothing changed).
    - wait: clock minutes between a run being asked for (its last attempt's start, for a rerun) and the first job a
      runner took in that attempt — or, when none was taken, the queue's end (the run was cancelled waiting) — never
      runner time, so never in total_min; `wait_self_min` is the part whose first job was the self-hosted runner's
      (the Dell's one heavy slot today), `wait_never_min` the part of runs no runner ever took.
    A kind files a run's minutes of its LAST attempt only: a carried-over job ran in an earlier attempt whose outcome
    is not listed, so its minutes are in total_min and in no kind.
    - setup: the minutes a job spent setting itself up (GitHub's set-up steps, checkout, post steps) — no check ran.
    - door: the minutes our runner was taken and stood at its own door (run_cost); inside total_min, and across the
      kinds (a cancelled run may have stood there too), so `door_apart_min` is the part no kind already holds.
      `door_refused` counts the runs red for a job that never got past it. `by_day` is the same day by day (the
      office's clock), so a fix of the line is seen on the day it lands.
    A tree «already passed» is per workflow AND branch: one workflow runs other jobs on another branch
    (gates-hosted), so a tree another branch passed proves nothing here.
    Reruns under the same run id (attempt 2, 3 …): listRunJobs gives each job's latest instance, so a job the rerun
    did not run again is listed (its minutes are real, once, and in the total) while the replaced instances of the
    jobs it did run again are not listed at all. Those are COUNTED (`reruns`) with `rerun_span_up_to_min`, the
    clock from the first ask to the last attempt's start — an upper bound that also holds the carried-over jobs and
    the waits between attempts: said, never added to a total."""
    rs, jobs = history(days)
    inert = inert_folders()
    trees: dict = {}
    out = {k: {"min": 0.0, "runs": 0, "examples": []} for k in
           ("same_tree", "inert_only", "cancelled", "failed_then_same")}
    wait = wait_self = wait_never = setup = door = door_apart = total = rerun_span = 0.0
    refused = 0
    by_day: dict[str, dict] = {}
    reruns = unknown = 0
    green: dict[tuple, str] = {}                                  # (workflow, branch) → last green sha
    passed_trees: dict[tuple, set] = {}                           # (workflow, branch) → trees it passed on
    last: dict[tuple, dict] = {}                                  # (workflow, branch) → previous run
    for r in rs:
        if r.get("status") != "completed" or r.get("conclusion") == "skipped":
            continue
        wf = r.get("path", "").rsplit("/", 1)[-1] or r.get("workflow") or "?"
        key = (wf, r.get("branch") or "")
        cost = run_cost(r, jobs)
        total += (cost["busy"]["self-hosted"] + cost["busy"]["github-hosted"]) / 60
        mins = cost["now"] / 60                                   # this attempt's: what a kind may file
        wait += cost["wait"] / 60
        wait_self += cost["wait"] / 60 if cost["wait_on"] == "self-hosted" else 0.0
        wait_never += cost["wait"] / 60 if cost["waited"] and not cost["wait_on"] else 0.0
        setup += cost["setup"] / 60
        door += cost["door"] / 60
        refused += cost["door_refused"]
        at = ts(r.get("started_at") or r.get("created_at"))        # a rerun's minutes are of the day it ran again
        if at and cost["now"]:
            d = by_day.setdefault(at.astimezone().date().isoformat(), {"total_min": 0.0, "door_min": 0.0, "runs": 0})
            d["total_min"] += mins
            d["door_min"] += cost["door"] / 60
            d["runs"] += 1
        filed = False
        if int(r.get("attempt") or 1) > 1:
            reruns += 1
            rerun_span += secs(r.get("created_at"), r.get("started_at")) / 60
        sha = cost["head_sha"]
        tree = tree_of(sha, trees) if sha else ""
        ex = {"run": r.get("id"), "workflow": wf, "branch": key[1], "sha": sha[:9], "min": round(mins, 1),
              "at": (r.get("created_at") or "")[:16]}

        def add(kind):
            nonlocal filed
            filed = True
            out[kind]["min"] += mins
            out[kind]["runs"] += 1
            if len(out[kind]["examples"]) < 6:
                out[kind]["examples"].append(ex)

        if not tree:
            unknown += 1
        elif tree in passed_trees.get(key, set()):
            add("same_tree")
        elif r.get("conclusion") == "cancelled":
            add("cancelled")
        else:
            prev = last.get(key)
            if prev and prev.get("conclusion") == "failure" and tree_of(prev.get("head_sha") or "", trees) == tree:
                add("failed_then_same")
            elif inert is not None and key in green:
                paths = changed_paths(green[key], sha)
                if paths and all(any(p.startswith(d) for d in inert) for p in paths):
                    add("inert_only")
        if not filed:
            door_apart += cost["door"] / 60
        if r.get("conclusion") == "success" and tree:
            passed_trees.setdefault(key, set()).add(tree)
            green[key] = sha
        last[key] = r
    for v in out.values():
        v["min"] = round(v["min"], 1)
    try:
        g = gates_report(days)["gates"]
        gates_again = {"min": round(sum(x["again_secs"] for x in g.values()) / 60, 1),
                       "runs": sum(x["again"] for x in g.values())}
    except SystemExit:
        gates_again = None
    return {"days": days, "total_min": round(total, 1), "wait_min": round(wait, 1),
            "wait_self_min": round(wait_self, 1), "wait_never_min": round(wait_never, 1), "setup_min": round(setup, 1),
            "door_min": round(door, 1), "door_apart_min": round(door_apart, 1), "door_refused": refused,
            "by_day": [{"day": k, **{x: round(y, 1) for x, y in v.items()}} for k, v in sorted(by_day.items())],
            "reruns_counted_not_timed": reruns, "rerun_span_up_to_min": round(rerun_span, 1),
            "gates_again_on_a_passed_tree": gates_again, "unknown_tree_runs": unknown, "inert": inert, "kinds": out,
            "pulled": _read(DATA / "pulled.json", {})}


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────────
def say_inventory(inv: dict) -> None:
    g = inv["gates"]
    print(f"gates: {len(g)} scripts in scripts/refactor — fast lane {inv['lanes']['fast']}, slow lane "
          f"{inv['lanes']['slow']}, numbered in GATES.md {sum(1 for x in g if x['number'])}, "
          f"run by nothing {sum(1 for x in g if x['unwired'])}")
    print(f"tests (G72): {len(inv['tests'])} files")
    wf = inv["workflows"]
    jobs = [j for w in wf for j in w["jobs"]]
    print(f"workflows: {len(wf)}, {len(jobs)} jobs — self-hosted {sum(j['where'] == 'self-hosted' for j in jobs)}, "
          f"github-hosted {sum(j['where'] == 'github-hosted' for j in jobs)}, matrix "
          f"{sum(j['where'] == 'matrix' for j in jobs)}")
    print(f"CI tools in scripts/ci: {len(inv['tools'])}")
    o, i = inv["outside_apps"], inv["inside_apps"]
    print(f"outside an app: {o['lines']} lines in {o['files']} files ({', '.join(o['folders'])}); "
          f"inside: {i['lines']} lines in {i['files']} files ({', '.join(i['folders'])})")
    if inv["unread"]:
        print(f"NOT READ: {', '.join(inv['unread'])}")


def say_runs(rep: dict) -> None:
    p = rep.get("pulled") or {}
    print(f"the last {rep['days']:g} days (history read {p.get('at', 'never')}):")
    print(f"  {'workflow':26} {'runs':>4} {'ok':>4} {'red':>4} {'cxl':>4} {'skip':>4} {'runner min':>10} {'hosted':>7} "
          f"{'wait p50':>8} {'p90':>6}")
    for name, w in rep["workflows"].items():
        print(f"  {name:26} {w['runs']:4} {w['success']:4} {w['failure']:4} {w['cancelled']:4} {w['skipped']:4} "
              f"{w['self_min']:10.0f} "
              f"{w['hosted_min']:7.0f} {w['wait_p50_min'] if w['wait_p50_min'] is not None else '—':>8} "
              f"{w['wait_p90_min'] if w['wait_p90_min'] is not None else '—':>6}")


def say_waste(w: dict) -> None:
    print(f"the last {w['days']:g} days: {w['total_min']:.0f} runner minutes in all")
    names = {"same_tree": "again on a tree it had passed on", "failed_then_same": "a red learned again, nothing changed",
             "cancelled": "held the runner, then cancelled", "inert_only": "only prose/issues changed (apps' share)"}
    for k, v in w["kinds"].items():
        print(f"  {v['min']:7.0f} min  {v['runs']:3} runs  {names[k]}")
    print(f"  {w['wait_min']:7.0f} min  waiting in the queue before a first job (clock, not runner: in no total) — "
          f"{w['wait_self_min']:.0f} of them for the self-hosted runner, {w['wait_never_min']:.0f} of runs no runner "
          f"ever took")
    print(f"  {w['door_min']:7.0f} min  our runner taken and standing at its own door, until the machine is free for it — "
          f"{w['door_refused']} runs are red for a job that ended there, its checks never started")
    print("              by day: " + " · ".join(f"{d['day'][5:]} {d['door_min']:.0f} of {d['total_min']:.0f}"
                                                  for d in w["by_day"]))
    print(f"  {w['setup_min']:7.0f} min  setting jobs up (no check ran)")
    ga = w.get("gates_again_on_a_passed_tree")
    if ga:
        print(f"  {ga['min']:7.0f} min  {ga['runs']:3} gate runs on a tree that gate had already passed on")
    print(f"  reruns under the same id: {w['reruns_counted_not_timed']} — counted, not timed (GitHub lists each "
          f"job's latest instance: the replaced ones are not listed; the clock from first ask to last attempt is "
          f"{w['rerun_span_up_to_min']:.0f} min, an upper bound, in no total); "
          f"runs on commits this checkout lacks: {w['unknown_tree_runs']} (not judged)")


def say_gates(rep: dict) -> None:
    print(f"the last {rep['days']:g} days: {rep['jobs']} gates jobs read"
          + (f" ({rep['partial_logs']} logs longer than the 3,000 lines read: their first gates are missing)"
             if rep["partial_logs"] else ""))
    print(f"  {'gate':34} {'ran':>4} {'held':>4} {'red':>4} {'med s':>6} {'max s':>6} {'all min':>7} "
          f"{'again':>5} {'again min':>9}  last")
    for name, g in rep["gates"].items():
        print(f"  {name:34} {g['ran']:4} {g['held']:4} {g['fail']:4} {g['median_s']:6} {g['max_s']:6} "
              f"{g['total_s'] / 60:7.1f} {g['again']:5} {g['again_secs'] / 60:9.1f}  {g['last_at']} {g['last']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ci.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    s = sub.add_parser("inventory")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("pull")
    s.add_argument("--limit", type=int, default=PAGE)
    s.add_argument("--whole", action="store_true")
    for name in ("runs", "waste", "gates"):
        s = sub.add_parser(name)
        s.add_argument("--days", type=float, default=7)
        s.add_argument("--json", action="store_true")
    s = sub.add_parser("recent")
    s.add_argument("--n", type=int, default=30)
    s.add_argument("--workflow", default="")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("report")
    s.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.verb == "report":
        path = write_report()
        if path is None:
            print("ci: no history kept yet — `./dgo ci pull` reads it from the git app", file=sys.stderr)
            return 2
        if a.json:
            print(path.read_text(encoding="utf-8"))
        else:
            print(f"ci: the screen's report written — {path.relative_to(REPO) if path.is_relative_to(REPO) else path}")
        return 0
    if a.verb == "recent":
        try:
            rep = recent(a.n, a.workflow)
        except SystemExit:
            print("ci: no history kept yet — `./dgo ci pull` reads it from the git app", file=sys.stderr)
            return 2
        if a.json:
            print(json.dumps(rep, ensure_ascii=False, indent=1))
        else:
            for r in rep["runs"]:
                print(f"  {(r['created_at'] or '')[:16]}  {r['workflow']:22} {str(r['branch'])[:12]:12} {r['sha']}  "
                      f"{str(r['conclusion'] or r['status']):9} wait {r['wait_min']:5.1f}  runner {r['runner_min']:6.1f} min"
                      + (f"  attempt {r['attempt']}" if (r.get('attempt') or 1) > 1 else ""))
        return 0
    if a.verb == "inventory":
        inv = inventory()
        print(json.dumps(inv, ensure_ascii=False, indent=1)) if a.json else say_inventory(inv)
        return 0
    if a.verb == "pull":
        return pull(a.limit, a.whole)
    report, say = {"runs": (runs_report, say_runs), "waste": (waste, say_waste),
                   "gates": (gates_report, say_gates)}[a.verb]
    try:
        rep = report(a.days)
    except SystemExit:
        print("ci: no history kept yet — `./dgo ci pull` reads it from the git app", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        say(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
