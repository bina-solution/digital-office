#!/usr/bin/env python3
"""test_update_comment — `updateComment` replaces the words of the account's own comment, and only its own (DGO-3631).

Nothing reaches GitHub: the adapter's `_req` is a recorder and the route's `_run` is replaced. In the git container:
docker exec -i <git container> python - < apps/git/tests/test_update_comment.py   (cwd /app)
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

    sent = []

    def req(method, path, **kw):
        if method != "GET":
            sent.append((method, path, kw.get("json")))
            return {"id": 7, "body": kw["json"]["body"], "html_url": "https://github.com/acme/site/issues/1#issuecomment-7"}
        return {"login": "Acme"} if path == "/user" else {"id": 7, "user": {"login": author}}

    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh._req = req
    author = "acme"
    out = gh.update_comment("acme/site", 7, "new words")
    check(sent == [("PATCH", "/repos/acme/site/issues/comments/7", {"body": "new words"})] and out["body"] == "new words",
          "the account's own comment: one PATCH with the new words")
    for author in ("someone", ""):
        try:
            gh.update_comment("acme/site", 7, "x")
            check(False, f"a comment of «{author}» is refused")
        except GitError as e:
            check(e.status == 403 and len(sent) == 1, f"a comment of «{author}» is refused, nothing sent")
    for cls in (ForgejoAdapter, GitLabAdapter):
        try:
            cls.__new__(cls).update_comment("acme/site", 7, "x")
            check(False, f"{cls.__name__}: refused")
        except GitError as e:
            check(e.status == 501, f"{cls.__name__}: 501, nothing sent")

    import app as appmod
    from fastapi.testclient import TestClient
    calls = []
    appmod._run = lambda op, body, fn: (calls.append(op) or {"ok": True, "op": op})
    c = TestClient(appmod.app)
    good = {"account": "x", "repo": "acme/site", "comment": 7, "body": "new words"}
    check(c.post("/updateComment", json=good).status_code == 200 and calls == ["updateComment"], "the route reaches the adapter")
    for bad in ({"body": "  "}, {"body": ["x"]}, {"comment": "abc"}, {"comment": None}, {"repo": "../orgs/acme"}):
        r = c.post("/updateComment", json={**good, **bad})
        check(r.status_code == 400 and len(calls) == 1, f"{bad}: refused before any call")
    check("updateComment" in appmod.READONLY_OPS, "a read-only account refuses it, as every write")
    check(appmod.OPS.get("updateComment") is appmod.op_update_comment, "listed in OPS")
    print("test_update_comment:", "FAILED " + str(len(FAIL)) if FAIL else "ok")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
