#!/usr/bin/env python3
"""test_cancel_run — `cancelRun` stops a run where it stands; 501 where the provider has none (DGO-3095, 2026-12-10
06:03: a dgo-stable candidate whose gates had failed held the Dell's one runner with an hour of APK work, every go-test
queued behind it, and with no verb it was cancelled through the adapter by hand).

The GitHub adapter is built without its credential (its `_req` is a recorder), so nothing reaches GitHub. Run it where
the app's own packages are, in the git container:
    docker exec -i <git container> python - < apps/git/tests/test_cancel_run.py   (cwd /app)
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.getcwd())

FAIL: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def main() -> int:
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    from adapters.github import GitHubAdapter
    from adapters.gitlab import GitLabAdapter

    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host = "github.com"
    sent = []
    gh._req = lambda method, path, **kw: (sent.append((method, path, kw.get("json"), kw.get("allow"))) or {})
    out = gh.cancel_run("acme/site", 48462449953)
    check(sent == [("POST", "/repos/acme/site/actions/runs/48462449953/cancel", None, (202,))],
          "one POST to the run's cancel, 202 expected")
    check(out == {"run": 48462449953, "asked": "cancel"}, "the answer names the run")

    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        try:
            a.cancel_run("x/y", 1)
            check(False, f"{cls.__name__}: 501")
        except GitError as e:
            check(e.status == 501 and e.kind == "unsupported", f"{cls.__name__}: 501 unsupported, nothing sent")

    import app as gitapp
    check("cancelRun" in gitapp.OPS, "cancelRun is in the op table")
    check("cancelRun" in gitapp.READONLY_OPS, "a write: refused on a read-only account")

    from fastapi.testclient import TestClient
    calls = []
    gitapp._run = lambda op, body, fn: (calls.append((op, body)) or {"ok": True, "op": op})
    c = TestClient(gitapp.app)
    r = c.post("/cancelRun", json={"account": "x", "repo": "acme/site", "run": 123})
    check(r.status_code == 200 and calls and calls[-1][0] == "cancelRun", "cancelRun reads `run`, as listRunJobs")
    n = len(calls)
    r = c.post("/cancelRun", json={"account": "x", "repo": "acme/site", "run": "abc"})
    check(r.status_code == 400 and len(calls) == n, "a run that is no number is refused before any call")
    r = c.post("/cancelRun", json={"account": "x", "repo": "acme/site"})
    check(r.status_code == 400 and len(calls) == n, "no `run`: refused")

    print("\n%d failed" % len(FAIL) if FAIL else "\nall passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
