#!/usr/bin/env python3
"""test_release_publish — `publishRelease` publishes a tag's DRAFT found among the releases, and `rerunFailedJobs`
asks a run's failed jobs again; both 501 where the provider has none (DGO-2737: four drafts, 0.3.8–0.3.12, waited 34
hours on «פרסם» with no op that could take the step).

The GitHub adapter is built without its credential (its `_req` and `_paged` are recorders), so nothing reaches GitHub.
Run it where the app's own packages are, in the git container:
    docker exec -i <git container> python - < apps/git/tests/test_release_publish.py   (cwd /app)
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


def adapter(releases, by_tag=None):
    """`releases`: the first page GitHub lists; `by_tag`: what GET releases/tags/<tag> answers (None: 404)."""
    from adapters.base import GitError
    from adapters.github import GitHubAdapter
    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host = "github.com"
    sent = []

    def req(method, path, **kw):
        sent.append((method, path, kw.get("json"), kw.get("allow")))
        if method == "PATCH":
            rid = int(path.rsplit("/", 1)[1])
            return {**next(r for r in releases if r["id"] == rid), "draft": False}
        if "/releases/tags/" in path:
            if by_tag is None:
                raise GitError("not found", status=404, kind="provider")
            return by_tag
        return {}
    gh._paged = lambda path, params=None, limit=50: (sent.append(("GET", path)) or releases)
    gh._req = req
    return gh, sent


def main() -> int:
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    from adapters.gitlab import GitLabAdapter

    drafts = [{"id": 3, "tag_name": "v0.3.12", "name": "DGO 0.3.12", "draft": True,
               "assets": [{"name": "dgo-desktop-win-x64.exe"}]},
              {"id": 2, "tag_name": "v0.3.7", "name": "DGO 0.3.7", "draft": False, "assets": []}]

    # a draft: found by tag among the releases, one PATCH draft=false, the answer read back
    gh, sent = adapter(drafts)
    out = gh.publish_release("acme/site", "v0.3.12")
    check(sent[0] == ("GET", "/repos/acme/site/releases"), "the draft is looked for among the releases (never by tag)")
    check(len(sent) == 2 and sent[1][:3] == ("PATCH", "/repos/acme/site/releases/3", {"draft": False}),
          "exactly one PATCH draft=false on its id")
    check(out.get("draft") is False and out.get("applied") == "native", "the answer says it is published")
    check(out.get("assets") == ["dgo-desktop-win-x64.exe"], "the release's files are named in the answer")

    # notes given: replaced in the same PATCH; none given: the draft's own notes are not touched
    gh, sent = adapter(drafts)
    gh.publish_release("acme/site", "v0.3.12", body="The notes, as checked.")
    check(sent[1][2] == {"draft": False, "body": "The notes, as checked."}, "notes given go in the same PATCH")
    # (no notes asked: the first case's PATCH is exactly {"draft": False})

    # an already published release: nothing sent, said
    gh, sent = adapter(drafts)
    out = gh.publish_release("acme/site", "v0.3.7")
    check(len(sent) == 1 and out.get("applied") == "already", "a published release is left as it is, and said")

    # past the first page: a published release is still found by its tag, and left
    old = {"id": 1, "tag_name": "v0.1.0", "name": "DGO 0.1.0", "draft": False, "assets": []}
    gh, sent = adapter(drafts, by_tag=old)
    out = gh.publish_release("acme/site", "v0.1.0")
    check(out.get("applied") == "already" and not any(s[0] == "PATCH" for s in sent),
          "a published release beyond the first page is found by tag and left as it is")

    # no release for the tag anywhere: refused with the tag named
    gh, sent = adapter(drafts)
    try:
        gh.publish_release("acme/site", "v9.9.9")
        check(False, "a tag with no release is refused")
    except GitError as e:
        check(e.status == 404 and "v9.9.9" in e.he_message, "a tag with no release is refused, the tag named")

    # two drafts of one tag: refused, nothing published
    twins = drafts + [{"id": 4, "tag_name": "v0.3.12", "name": "DGO 0.3.12 (b)", "draft": True, "assets": []}]
    gh, sent = adapter(twins)
    try:
        gh.publish_release("acme/site", "v0.3.12")
        check(False, "two drafts of one tag are refused")
    except GitError as e:
        check(e.status == 409 and not any(s[0] == "PATCH" for s in sent), "two drafts of one tag: refused, nothing sent")

    # rerun: one POST to the run's rerun-failed-jobs, 201 only
    gh, sent = adapter(drafts)
    out = gh.rerun_failed_jobs("acme/site", 47051870829)
    check(sent == [("POST", "/repos/acme/site/actions/runs/47051870829/rerun-failed-jobs", None, (201,))],
          "one POST to rerun-failed-jobs, 201 expected")
    check(out == {"run": 47051870829, "asked": "failed jobs"}, "the answer names the run")

    # the other providers say 501, send nothing
    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        for call in (lambda: a.publish_release("x/y", "v1"), lambda: a.rerun_failed_jobs("x/y", 1)):
            try:
                call()
                check(False, f"{cls.__name__}: 501")
            except GitError as e:
                check(e.status == 501 and e.kind == "unsupported", f"{cls.__name__}: 501 unsupported")

    # the route: both ops are registered, both refused on a read-only account
    import app as gitapp
    check("publishRelease" in gitapp.OPS and "rerunFailedJobs" in gitapp.OPS, "both ops are in the op table")
    check({"publishRelease", "rerunFailedJobs"} <= gitapp.READONLY_OPS, "both are writes: refused on a read-only account")

    # the routes themselves: the fields they read, and what they refuse before any call (`_run` replaced)
    from fastapi.testclient import TestClient
    calls = []
    gitapp._run = lambda op, body, fn: (calls.append((op, body)) or {"ok": True, "op": op})
    c = TestClient(gitapp.app)
    r = c.post("/rerunFailedJobs", json={"account": "x", "repo": "acme/site", "run": 123})
    check(r.status_code == 200 and calls and calls[-1][0] == "rerunFailedJobs", "rerunFailedJobs reads `run`, as listRunJobs")
    n = len(calls)
    r = c.post("/rerunFailedJobs", json={"account": "x", "repo": "acme/site", "run": "abc"})
    check(r.status_code == 400 and len(calls) == n, "a run that is no number is refused before any call")
    r = c.post("/rerunFailedJobs", json={"account": "x", "repo": "acme/site", "run_id": 123})
    check(r.status_code == 400 and len(calls) == n, "no `run`: refused")
    r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site", "tag": "v0.3.12"})
    check(r.status_code == 200 and calls[-1][0] == "publishRelease", "publishRelease reads `repo` and `tag`")
    n = len(calls)
    r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site"})
    check(r.status_code == 400 and len(calls) == n, "no tag: refused before any call")
    r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site", "tag": "v1", "body": ["not", "text"]})
    check(r.status_code == 400 and len(calls) == n, "notes that are not text: refused before any call")

    print("\n%d failed" % len(FAIL) if FAIL else "\nall passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
