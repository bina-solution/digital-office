#!/usr/bin/env python3
"""test_dispatch_workflow — `dispatchWorkflow` runs a workflow on a ref with no push (DGO-2918, msg 3314).

The office's line is woken by a push whose commit ASKS for the gates. When the asking stopped — three days of
dgo-stable batches wrote `Gates: run — fast lane 70/70 PASS` glued under a prose line, so `gates-asked` answered
false and the workflow skipped (DGO-2918) — nothing could ask again short of writing a commit for the purpose, and
every office's follow skipped cycle after cycle behind a `refs/green` that could not advance. A dispatch is that
way: the same proof a push would have made, on a tree the office already has, with nothing landing from it.

The GitHub adapter is built without its credential (its `_req` is a recorder), so nothing reaches GitHub. Run it
where the app's own packages are, in the git container:
    docker exec -i <git container> python - < apps/git/tests/test_dispatch_workflow.py   (cwd /app)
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


def adapter():
    from adapters.github import GitHubAdapter
    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host = "github.com"
    sent = []

    def req(method, path, **kw):
        sent.append((method, path, kw.get("json"), kw.get("allow")))
        return None
    gh._req = req
    return gh, sent


def main() -> int:
    gh, sent = adapter()
    got = gh.dispatch_workflow("acme/site", "gates-hosted.yml", "dgo-stable")
    check(len(sent) == 1 and sent[0][0] == "POST",
          "a dispatch is one POST")
    check(sent[0][1] == "/repos/acme/site/actions/workflows/gates-hosted.yml/dispatches",
          "…to the workflow's own dispatches endpoint: " + sent[0][1])
    check(sent[0][2] == {"ref": "dgo-stable"}, "…naming the ref, and nothing else: " + str(sent[0][2]))
    check(204 in (sent[0][3] or ()), "…and 204 is an ANSWER (GitHub dispatches with no body)")
    check(got.get("ref") == "dgo-stable" and got.get("workflow") == "gates-hosted.yml",
          "the answer says what was asked; the run is found afterwards by listRuns")

    # inputs travel when they are given, and never as an empty object (GitHub refuses `{}` against no declared inputs)
    gh2, sent2 = adapter()
    gh2.dispatch_workflow("acme/site", "gates.yml", "main", inputs={"full": "1"})
    check(sent2[0][2] == {"ref": "main", "inputs": {"full": "1"}}, "declared inputs travel with the ref")
    gh3, sent3 = adapter()
    gh3.dispatch_workflow("acme/site", "gates.yml", "main", inputs={})
    check(sent3[0][2] == {"ref": "main"}, "no inputs at all is `{ref}` alone")

    # the local forge has no Actions: the refusal is a sentence and a 501, never an AttributeError
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    fg = ForgejoAdapter.__new__(ForgejoAdapter)
    try:
        fg.dispatch_workflow("acme/site", "gates.yml", "main")
        check(False, "the forge refused a dispatch")
    except GitError as e:
        check(getattr(e, "status", None) == 501, "the forge answers 501 — nothing sent — not AttributeError: " + str(e)[:60])

    # …and the op itself: the three names are read, and a missing one is refused before anything is sent
    sys.argv = ["x"]
    import app as gitapp
    from fastapi.testclient import TestClient
    calls = []
    gitapp._run = lambda op, body, fn: (calls.append((op, body)) or {"ok": True, "op": op})
    c = TestClient(gitapp.app)
    r = c.post("/dispatchWorkflow", json={"account": "x", "repo": "acme/site",
                                          "workflow": "gates-hosted.yml", "ref": "dgo-stable"})
    check(r.status_code == 200 and calls and calls[-1][0] == "dispatchWorkflow",
          "dispatchWorkflow reads repo, workflow and ref")
    n = len(calls)
    for missing in ("repo", "workflow", "ref"):
        body = {"account": "x", "repo": "acme/site", "workflow": "g.yml", "ref": "main"}
        body.pop(missing)
        r = c.post("/dispatchWorkflow", json=body)
        check(r.status_code == 400 and len(calls) == n, f"no `{missing}`: refused before any call")
    check("dispatchWorkflow" in gitapp.READONLY_OPS,
          "a read-only account cannot start a run (the op is in READONLY_OPS)")

    print("\n%d failed" % len(FAIL) if FAIL else "\nall passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
