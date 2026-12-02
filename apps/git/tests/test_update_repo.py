#!/usr/bin/env python3
"""test_update_repo — `updateRepo` sends only the fields given, refuses words for switches, and says 501 where it
cannot (DGO-2591: GitHub Discussions, a place for early users to talk to us).

The GitHub adapter is built without its credential (its `_req` is a recorder), and the route is driven through
FastAPI's TestClient with `_run` replaced, so nothing reaches GitHub. Run it where the app's own packages are, in
the git container:  docker exec -i <git container> python - < apps/git/tests/test_update_repo.py   (cwd /app)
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

    # the adapter: one PATCH on the repository, the body exactly the fields given, the answer read back
    sent = []
    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host = "github.com"
    gh._req = lambda method, path, **kw: (sent.append((method, path, kw.get("json"))) or
                                          {"full_name": "acme/site", "name": "site", "owner": {"login": "acme"},
                                           "has_discussions": True, "html_url": "https://github.com/acme/site"})
    out = gh.update_repo("acme/site", has_discussions=True)
    check(sent == [("PATCH", "/repos/acme/site", {"has_discussions": True})], "one PATCH /repos/<repo> with only the field given")
    check(out.get("settings") == {"has_discussions": True}, "the answer says what took, as GitHub returned it")
    try:
        gh.update_repo("acme/site", has_wiki=True)          # the recorder answers without has_wiki: GitHub dropped it
        check(False, "a field GitHub did not take is a failure")
    except GitError as e:
        check(e.status == 502 and "has_wiki" in e.he_message, "a field GitHub did not take is a failure, said by name")

    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        try:
            a.update_repo("acme/site", has_discussions=True)
            check(False, f"{cls.__name__}: refused")
        except GitError as e:
            check(e.status == 501, f"{cls.__name__}: 501, nothing sent")

    # the route: the switches are booleans, the texts are text, and an empty change asks nothing
    import app as appmod
    from fastapi.testclient import TestClient
    calls = []
    appmod._run = lambda op, body, fn: (calls.append((op, body)) or {"ok": True, "op": op})
    c = TestClient(appmod.app)
    r = c.post("/updateRepo", json={"account": "x", "repo": "acme/site", "has_discussions": True})
    check(r.status_code == 200 and calls and calls[-1][0] == "updateRepo", "a switch set to true goes to the account's adapter")
    n = len(calls)
    r = c.post("/updateRepo", json={"account": "x", "repo": "acme/site", "has_discussions": "yes"})
    check(r.status_code == 400 and len(calls) == n, "a word for a switch is refused before any call")
    r = c.post("/updateRepo", json={"account": "x", "repo": "acme/site"})
    check(r.status_code == 400 and len(calls) == n, "nothing to change: refused, nothing asked")
    r = c.post("/updateRepo", json={"account": "x", "has_discussions": True})
    check(r.status_code == 400 and len(calls) == n, "no repository: refused")
    for bad_repo in ("acme/site/labels/bug", "../orgs/acme", "acme"):
        r = c.post("/updateRepo", json={"account": "x", "repo": bad_repo, "has_discussions": True})
        check(r.status_code == 400 and len(calls) == n, f"«{bad_repo}» is not owner/name: refused")
    r = c.post("/updateRepo", json={"account": "x", "repo": "acme/site", "description": "  "})
    check(r.status_code == 400 and len(calls) == n, "a blank description is refused, never sent to clear it")
    check("updateRepo" in appmod.READONLY_OPS, "a read-only account refuses it, as every write")
    check(appmod.OPS.get("updateRepo") is appmod.op_update_repo, "listed in OPS, so /ops and /manifest name it")

    print("test_update_repo:", "FAILED " + str(len(FAIL)) if FAIL else "ok")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
