#!/usr/bin/env python3
"""test_publish_release — `getReleaseByTag` finds a tag's DRAFT, and `publishRelease` publishes it with one PATCH on its
id, says 501 where it cannot, and refuses a word for a switch (DGO-2737: a version tag's run makes a draft release, and
the office had no way to publish it but a browser).

The GitHub adapter is built without its credential (its `_req` is a recorder that answers as GitHub does), and the
routes are driven through FastAPI's TestClient with `_run` replaced, so nothing reaches GitHub. Run it where the app's
own packages are, in the git container:  docker exec -i <git container> python - < apps/git/tests/test_publish_release.py
(cwd /app)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.getcwd())

FAIL: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def rel(rid, tag, draft):
    return {"id": rid, "tag_name": tag, "name": f"DGO {tag[1:]}", "body": "notes", "draft": draft, "prerelease": False,
            "html_url": f"https://github.com/acme/site/releases/tag/{tag}"}


def recorder(listing, stays_draft=False):
    """GitHub as the adapter meets it: the list (drafts in it, as for an account that can push) and the PATCH's answer."""
    sent = []

    def _req(method, path, **kw):
        sent.append((method, path, kw.get("params"), kw.get("json")))
        if method == "GET" and path == "/repos/acme/site/releases":
            return listing
        if method == "PATCH":
            r = next(r for r in listing if path.endswith(f"/releases/{r['id']}"))
            return {**r, **(kw.get("json") or {}), "draft": stays_draft}
        if method == "GET" and "/releases/tags/" in path:   # past the list: a published release by its tag, none here
            from adapters.base import GitError
            raise GitError("Not Found", status=404, kind="provider")
        raise AssertionError(f"unexpected call {method} {path}")
    return sent, _req


def main() -> int:
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    from adapters.github import GitHubAdapter
    from adapters.gitlab import GitLabAdapter

    def gh_with(listing, **kw):
        gh = GitHubAdapter.__new__(GitHubAdapter)
        gh.host = "github.com"
        sent, gh._req = recorder(listing, **kw)
        return gh, sent

    listing = [rel(11, "v0.3.11", True), rel(10, "v0.3.10", False), rel(9, "v0.3.9", False)]

    # getReleaseByTag: the draft is found in the list, never by /releases/tags/<tag> (which answers 404 for a draft)
    gh, sent = gh_with(listing)
    out = gh.get_release_by_tag("acme/site", "v0.3.11")
    check(out.get("id") == 11 and out.get("draft") is True, "a tag's draft is found, by its tag")
    check([s[:2] for s in sent] == [("GET", "/repos/acme/site/releases")] and sent[0][2] == {"per_page": 100},
          "one GET of the list (100 newest), no /releases/tags/")
    try:
        gh.get_release_by_tag("acme/site", "v9.9.9")
        check(False, "a tag with no release is a 404")
    except GitError as e:
        check(e.status == 404 and "v9.9.9" in e.he_message, "a tag with no release is a 404, said by tag")
    gh, _ = gh_with(listing + [rel(12, "v0.3.11", True)])
    try:
        gh.get_release_by_tag("acme/site", "v0.3.11")
        check(False, "two releases on one tag: refused")
    except GitError as e:
        check(e.status == 409 and "11" in e.he_message and "12" in e.he_message,
              "two releases on one tag: 409 naming both ids, none picked")

    # publishRelease: one PATCH on the draft's id, draft false; make_latest, the name and the notes only when given
    gh, sent = gh_with(listing)
    out = gh.publish_release("acme/site", "v0.3.11")
    check(sent[-1][:2] == ("PATCH", "/repos/acme/site/releases/11") and sent[-1][3] == {"draft": False},
          "one PATCH /releases/<id>: draft false, nothing else (GitHub makes it «latest» by itself)")
    check(len([s for s in sent if s[0] != "GET"]) == 1, "exactly one write")
    check(out.get("draft") is False and out.get("was_draft") is True and out.get("applied") == "native",
          "the answer: published now, a draft before, native")
    gh, sent = gh_with(listing)
    gh.publish_release("acme/site", "v0.3.11", name="DGO 0.3.11", body="new notes", make_latest="false")
    check(sent[-1][3] == {"draft": False, "make_latest": "false", "name": "DGO 0.3.11", "body": "new notes"},
          "name and body are sent only when given, make_latest as asked")
    gh, sent = gh_with(listing)
    out = gh.publish_release("acme/site", "v0.3.10")
    check(out.get("was_draft") is False and out.get("applied") == "already" and not [s for s in sent if s[0] != "GET"],
          "a release already published, nothing asked of it: left as it is, said, nothing written (hp-dgo's a97823b2a)")
    gh, sent = gh_with(listing)
    out = gh.publish_release("acme/site", "v0.3.10", body="corrected notes")
    check(sent[-1][:2] == ("PATCH", "/repos/acme/site/releases/10") and sent[-1][3] == {"draft": False, "body":
          "corrected notes"} and out.get("was_draft") is False, "…its notes given: one PATCH carrying them")
    gh, _ = gh_with(listing, stays_draft=True)
    try:
        gh.publish_release("acme/site", "v0.3.11")
        check(False, "a release GitHub left a draft is a failure")
    except GitError as e:
        check(e.status == 502, "a release GitHub left a draft is a failure (502)")
    gh, sent = gh_with(listing)
    try:
        gh.publish_release("acme/site", "v9.9.9")
    except GitError as e:
        check(e.status == 404 and not [s for s in sent if s[0] == "PATCH"], "no release for the tag: 404, nothing written")

    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        for op, call in (("get_release_by_tag", lambda: a.get_release_by_tag("acme/site", "v1")),
                         ("publish_release", lambda: a.publish_release("acme/site", "v1", make_latest="true"))):
            try:
                call()
                check(False, f"{cls.__name__}.{op}: refused")
            except GitError as e:
                check(e.status == 501, f"{cls.__name__}.{op}: 501, nothing sent")

    # the routes: make_latest is GitHub's word or a boolean, a blank text is never sent to clear the notes
    import app as appmod
    from fastapi.testclient import TestClient
    calls = []
    appmod._run = lambda op, body, fn: (calls.append((op, body, fn)) or {"ok": True, "op": op})
    c = TestClient(appmod.app)
    r = c.post("/getReleaseByTag", json={"account": "x", "repo": "acme/site", "tag": "v0.3.11"})
    check(r.status_code == 200 and calls[-1][0] == "getReleaseByTag", "getReleaseByTag goes to the account's adapter")
    r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site", "tag": "v0.3.11"})
    check(r.status_code == 200 and calls[-1][0] == "publishRelease", "publishRelease goes to the account's adapter")
    seen = {}
    fake = type("A", (), {"publish_release": lambda self, repo, tag, **kw: seen.update(repo=repo, tag=tag, **kw)})()
    calls[-1][2](fake)
    check(seen == {"repo": "acme/site", "tag": "v0.3.11", "name": "", "body": "", "make_latest": ""},
          "by default: make_latest not sent (GitHub's own), name and body untouched")
    c.post("/publishRelease", json={"account": "x", "repo": "acme/site", "tag": "v0.3.11", "make_latest": False})
    seen.clear()
    calls[-1][2](fake)
    check(seen.get("make_latest") == "false", "make_latest false (a boolean) is GitHub's «false»")
    n = len(calls)
    for bad in ({"make_latest": "yes"}, {"body": "  "}, {"name": ""}, {"body": 5}):
        r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site", "tag": "v0.3.11", **bad})
        check(r.status_code == 400 and len(calls) == n, f"{bad} is refused before any call")
    for bad_repo in ("acme/site/releases/1", "../orgs/acme", "acme"):
        for op in ("/publishRelease", "/getReleaseByTag"):
            r = c.post(op, json={"account": "x", "repo": bad_repo, "tag": "v0.3.11"})
            check(r.status_code == 400 and len(calls) == n, f"{op} «{bad_repo}» is not owner/name: refused")
    r = c.post("/publishRelease", json={"account": "x", "repo": "acme/site"})
    check(r.status_code == 400 and len(calls) == n, "no tag: refused")

    check("publishRelease" in appmod.READONLY_OPS, "publishRelease: a read-only account refuses it, as every write")
    check("getReleaseByTag" not in appmod.READONLY_OPS, "getReleaseByTag: a read")
    check(appmod.OPS.get("publishRelease") is appmod.op_publish_release
          and appmod.OPS.get("getReleaseByTag") is appmod.op_get_release_by_tag, "both listed in OPS")
    ops = c.get("/ops").json()
    check("publishRelease" not in ops["read_only_safe"] and "getReleaseByTag" in ops["read_only_safe"],
          "/ops: the read is read-only safe, the write is not")
    declared = json.loads((Path(appmod.__file__).parent / "app.json").read_text(encoding="utf-8"))
    check({"getReleaseByTag", "publishRelease"} <= set(declared["capabilities"][0]["optional_ops"]),
          "app.json names both among its optional ops")

    print("test_publish_release:", "FAILED " + str(len(FAIL)) if FAIL else "ok")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
