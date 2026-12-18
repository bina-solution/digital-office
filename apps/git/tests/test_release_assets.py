#!/usr/bin/env python3
"""test_release_assets — `uploadReleaseAsset` puts one file on a tag's release (a draft too) and reads it back, refuses a
name already there unless `replace`, and `downloadReleaseAsset` gives the bytes back without sending the account's token
past GitHub's API (990a7982b, DGO-3605: v0.4.0 went out with no release.json and no APK — the office had no op for a
release's files, and the APK's public copy needed a `gh` no office has).

The GitHub adapter is built without its credential: `_req` is a recorder that answers as GitHub does, and its HTTP client
is a stand-in that records every request with its headers. The routes are driven through FastAPI's TestClient with `_run`
replaced, so nothing reaches GitHub. Run it where the app's own packages are, in the git container:
  docker exec -i <git container> python - < apps/git/tests/test_release_assets.py      (cwd /app)
"""
from __future__ import annotations

import base64
import os
import sys

sys.path.insert(0, os.getcwd())

FAIL: list[str] = []
TOKEN = "Bearer test-token-not-real"


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


class Resp:
    def __init__(self, status, content=b"", headers=None, payload=None):
        self.status_code, self.content, self.headers = status, content, headers or {}
        self._payload = payload
        self.text = content.decode("latin-1") if isinstance(content, bytes) else str(content)

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def github(assets, *, upload_status=201, stored_size=None, redirect=True,
           upload_url="https://uploads.github.com/repos/acme/site/releases/7/assets{?name,label}"):
    """A GitHub of one release, id 7 on tag v1 (a draft), holding `assets` — with the requests it was sent."""
    from adapters.base import GitError
    from adapters.github import GitHubAdapter
    gh = GitHubAdapter.__new__(GitHubAdapter)
    gh.host, gh.api, gh.official, gh.cid, gh.default_namespace = "github.com", "https://api.github.com", True, "t", ""
    gh._headers = lambda: {"Authorization": TOKEN, "X-GitHub-Api-Version": "2022-11-28"}
    held = [dict(a) for a in assets]
    sent, http = [], []

    def _req(method, path, **kw):
        sent.append((method, path))
        if method == "GET" and path == "/repos/acme/site/releases":
            return [{"id": 7, "tag_name": "v1", "name": "v1", "draft": True, "prerelease": False, "assets": held}]
        if method == "GET" and path == "/repos/acme/site/releases/7":
            return {"id": 7, "tag_name": "v1", "draft": True, "assets": list(held), "upload_url": upload_url}
        if method == "DELETE" and path == "/repos/acme/site/releases/7":
            return {}
        if method == "PATCH" and path.startswith("/repos/acme/site/releases/assets/"):
            aid = int(path.rsplit("/", 1)[1])
            for a in held:
                if a["id"] == aid:
                    a["name"] = kw["json"]["name"]
                    return dict(a)
        if method == "DELETE" and path.startswith("/repos/acme/site/releases/assets/"):
            aid = int(path.rsplit("/", 1)[1])
            held[:] = [a for a in held if a["id"] != aid]
            return {}
        if method == "GET" and "/releases/tags/" in path:
            raise GitError("Not Found", status=404, kind="provider")
        raise AssertionError(f"unexpected call {method} {path}")
    gh._req = _req

    class Client:
        def request(self, method, url, **kw):
            http.append((method, url, kw.get("params"), dict(kw.get("headers") or {}), kw.get("content")))
            if method == "POST" and url.startswith("https://uploads.github.com/"):
                name, blob = kw["params"]["name"], kw["content"]
                if upload_status == 201:
                    held.append({"id": 99, "name": name, "size": len(blob) if stored_size is None else stored_size,
                                 "state": "uploaded", "digest": "sha256:" + "cd" * 32, "content_type": "x",
                                 "browser_download_url": f"https://github.com/acme/site/releases/download/v1/{name}"})
                    return Resp(201, b"{}", payload={})
                return Resp(upload_status, b'{"message":"nope"}', payload={"message": "nope"})
            if method == "GET" and url.startswith("https://api.github.com/repos/acme/site/releases/assets/"):
                if redirect:
                    return Resp(302, headers={"location": "https://objects.githubusercontent.com/blob?sig=1"})
                return Resp(200, b"APKBYTES")
            if method == "GET" and url.startswith("https://objects.githubusercontent.com/"):
                return Resp(200, b"APKBYTES")
            raise AssertionError(f"unexpected http {method} {url}")
    gh._c = Client()
    return gh, sent, http, held


def main() -> int:
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    from adapters.gitlab import GitLabAdapter

    apk = {"id": 5, "name": "dgo-android-0.2.9.apk", "size": 8, "state": "uploaded", "digest": "sha256:" + "ab" * 32,
           "content_type": "application/vnd.android.package-archive",
           "browser_download_url": "https://github.com/acme/site/releases/download/v1/dgo-android-0.2.9.apk"}

    # upload: to the release's own upload_url (its template cut), the name as a parameter, the bytes as the body
    gh, sent, http, held = github([])
    out = gh.upload_release_asset("acme/site", "v1", "release.json", b'{"v":1}', content_type="application/json")
    post = [h for h in http if h[0] == "POST"]
    check(len(post) == 1 and post[0][1] == "https://uploads.github.com/repos/acme/site/releases/7/assets"
          and post[0][2] == {"name": "release.json"} and post[0][4] == b'{"v":1}',
          "one POST to the release's upload_url, ?name=, the bytes as they are")
    check(post[0][3].get("Content-Type") == "application/json" and post[0][3].get("Authorization") == TOKEN,
          "…with its content type and the account's token (GitHub's own upload host)")
    check(out.get("name") == "release.json" and out.get("size") == 7 and out.get("state") == "uploaded"
          and out.get("replaced") is False and out.get("applied") == "native",
          "the answer is the file as GitHub holds it, read back: size, state, not replaced")
    check(("GET", "/repos/acme/site/releases") in sent, "a DRAFT's release is found by its tag (the list, as getReleaseByTag)")

    # a name already there: refused, nothing sent — unless replace, which removes the old one first
    gh, sent, http, held = github([apk])
    try:
        gh.upload_release_asset("acme/site", "v1", apk["name"], b"NEWBYTES")
        check(False, "a name already on the release is refused")
    except GitError as e:
        check(e.status == 409 and not [h for h in http if h[0] == "POST"] and not [s for s in sent if s[0] == "DELETE"],
              "a name already on the release: 409, nothing deleted, nothing uploaded")
    gh, sent, http, held = github([apk])
    out = gh.upload_release_asset("acme/site", "v1", apk["name"], b"NEWBYTES", replace=True)
    post = [h for h in http if h[0] == "POST"]
    writes = [s for s in sent if s[0] in ("DELETE", "PATCH")]
    check(len(post) == 1 and post[0][2]["name"].startswith(apk["name"] + ".uploading-")
          and writes == [("DELETE", "/repos/acme/site/releases/assets/5"), ("PATCH", "/repos/acme/site/releases/assets/99")],
          "replace: the new file goes up under its own name, THEN the old one is removed and the new one renamed")
    check(out.get("replaced") is True and out.get("name") == apk["name"] and [a["name"] for a in held] == [apk["name"]]
          and held[0]["id"] == 99, "…the release ends with one file of that name, the new one")
    gh, sent, http, held = github([apk], upload_status=422)
    try:
        gh.upload_release_asset("acme/site", "v1", apk["name"], b"NEWBYTES", replace=True)
        check(False, "a refused replacement is said")
    except GitError:
        check([a["id"] for a in held] == [5] and not [s for s in sent if s[0] == "DELETE"],
              "a replacement GitHub refuses: the old file is still there, nothing deleted")

    # the token goes to GitHub's upload host only
    gh, sent, http, _ = github([], upload_url="https://evil.example/repos/acme/site/releases/7/assets{?name}")
    try:
        gh.upload_release_asset("acme/site", "v1", "a.apk", b"x")
        check(False, "an upload_url on another host is refused")
    except GitError as e:
        check(e.status == 502 and not http, "an upload_url on another host: 502, nothing sent there")

    # GitHub keeps something other than what was sent: a failure, never a success line with nothing behind it
    gh, *_ = github([], stored_size=3)
    try:
        gh.upload_release_asset("acme/site", "v1", "a.apk", b"12345678")
        check(False, "a size GitHub does not hold is a failure")
    except GitError as e:
        check(e.status == 502, "GitHub holds another size: 502, not «uploaded»")
    gh, *_ = github([], upload_status=422)
    try:
        gh.upload_release_asset("acme/site", "v1", "a.apk", b"x")
        check(False, "GitHub's refusal is said")
    except GitError as e:
        check(e.status >= 400, "GitHub refuses the upload: its refusal, said")
    for bad in ("", "a/b.apk"):
        gh, sent, http, _ = github([])
        try:
            gh.upload_release_asset("acme/site", "v1", bad, b"x")
            check(False, f"name {bad!r} refused")
        except GitError as e:
            check(e.status == 400 and not http, f"name {bad!r}: 400, nothing sent")

    # download: the API address with the token, then the storage's redirect WITHOUT it
    gh, sent, http, _ = github([apk])
    out = gh.download_release_asset("acme/site", "v1", apk["name"])
    gets = [h for h in http if h[0] == "GET"]
    check(out.get("content") == b"APKBYTES" and out.get("size") == 8 and out.get("name") == apk["name"],
          "the bytes come back, with the file's name and size")
    check(gets[0][1] == "https://api.github.com/repos/acme/site/releases/assets/5"
          and gets[0][3].get("Accept") == "application/octet-stream" and gets[0][3].get("Authorization") == TOKEN,
          "the asset's API address, asked for its bytes, with the token")
    check(len(gets) == 2 and gets[1][1].startswith("https://objects.githubusercontent.com/")
          and "Authorization" not in gets[1][3], "the storage's redirect is followed WITHOUT the account's token")
    gh, sent, http, _ = github([apk])
    try:
        gh.download_release_asset("acme/site", "v1", apk["name"], max_bytes=4)
        check(False, "a file over max_bytes is refused")
    except GitError as e:
        check(e.status == 413 and not http, "a file over max_bytes: 413 before a byte of it is fetched")
    gh, *_ = github([dict(apk, size=99)])
    try:
        gh.download_release_asset("acme/site", "v1", apk["name"])
        check(False, "a short download is a failure")
    except GitError as e:
        check(e.status == 502, "bytes fewer than the file's size: 502")
    gh, *_ = github([])
    try:
        gh.download_release_asset("acme/site", "v1", "none.apk")
        check(False, "no such file")
    except GitError as e:
        check(e.status == 404 and "none.apk" in e.he_message, "a name the release does not hold: 404, said by name")

    # a release made a moment ago, missing from GitHub's list at first (measured 21:4xZ): looked for again, then found
    import adapters.github as ghmod
    slept = []
    ghmod.time.sleep, real_sleep = slept.append, ghmod.time.sleep
    try:
        gh, sent, http, _ = github([])
        listed = gh._req
        state = {"n": 0}

        def lagging(method, path, **kw):
            if method == "GET" and path == "/repos/acme/site/releases":
                state["n"] += 1
                if state["n"] == 1:
                    return []
            return listed(method, path, **kw)
        gh._req = lagging
        out = gh.upload_release_asset("acme/site", "v1", "release.json", b"{}")
        check(out.get("state") == "uploaded" and slept == [2.0],
              "a release GitHub does not list yet: asked again after 2 s, then uploaded")
        gh, *_ = github([])
        try:
            gh.upload_release_asset("acme/site", "v9", "a.apk", b"x")
            check(False, "no release for the tag")
        except GitError as e:
            check(e.status == 404 and slept[-2:] == [2.0, 4.0], "no release at all: asked three times, then a 404")
    finally:
        ghmod.time.sleep = real_sleep

    # deleteRelease finds a DRAFT too (its tag is not at /releases/tags/): the probe's draft could not be deleted
    gh, sent, http, _ = github([])
    gh.delete_release("acme/site", "v1")
    check(("DELETE", "/repos/acme/site/releases/7") in sent and not [s for s in sent if "/releases/tags/" in s[1]],
          "deleteRelease: a draft found in the list and deleted by its id")

    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        for op, call in (("upload_release_asset", lambda: a.upload_release_asset("acme/site", "v1", "f", b"x")),
                         ("download_release_asset", lambda: a.download_release_asset("acme/site", "v1", "f"))):
            try:
                call()
                check(False, f"{cls.__name__}.{op}: refused")
            except GitError as e:
                check(e.status == 501, f"{cls.__name__}.{op}: 501, nothing sent")

    # the routes: base64 in, base64 out; a bad body is refused before any account is touched
    import app as appmod
    from fastapi.testclient import TestClient
    calls = []
    appmod._run = lambda op, body, fn: (calls.append((op, body, fn)) or {"ok": True, "op": op})
    c = TestClient(appmod.app)
    good = {"account": "x", "repo": "acme/site", "tag": "v1", "name": "a.apk",
            "content_b64": base64.b64encode(b"APK").decode()}
    r = c.post("/uploadReleaseAsset", json=good)
    check(r.status_code == 200 and calls[-1][0] == "uploadReleaseAsset", "uploadReleaseAsset goes to the account's adapter")
    seen = {}
    fake = type("A", (), {"upload_release_asset": lambda self, repo, tag, name, blob, **kw:
                          seen.update(repo=repo, tag=tag, name=name, blob=blob, **kw)})()
    calls[-1][2](fake)
    check(seen == {"repo": "acme/site", "tag": "v1", "name": "a.apk", "blob": b"APK",
                   "content_type": "application/octet-stream", "replace": False},
          "…with the decoded bytes, octet-stream by default, replace false by default")
    n = len(calls)
    for what, bad in (("no content", {**good, "content_b64": ""}), ("not base64", {**good, "content_b64": "@@@"}),
                      ("replace as a word", {**good, "replace": "yes"}), ("no name", {**good, "name": ""}),
                      ("a name GitHub would rename", {**good, "name": "my file.apk"}),
                      ("a path for a repo", {**good, "repo": "acme/site/../x"})):
        r = c.post("/uploadReleaseAsset", json=bad)
        check(r.status_code in (400, 413) and len(calls) == n, f"upload with {what}: refused, nothing run")
    r = c.post("/uploadReleaseAsset", content=b"{}", headers={"Content-Type": "application/json",
                                                              "Content-Length": str(appmod.ASSET_MAX * 2)})
    check(r.status_code == 413 and len(calls) == n, "a body that says it is over the cap: 413 before it is read")
    r = c.post("/downloadReleaseAsset", json={"account": "x", "repo": "a/b/c", "tag": "v1", "name": "a.apk"})
    check(r.status_code == 400 and len(calls) == n, "download names its repository exactly owner/name too")
    r = c.post("/downloadReleaseAsset", json={"account": "x", "repo": "acme/site", "tag": "v1", "name": "a.apk"})
    check(r.status_code == 200 and calls[-1][0] == "downloadReleaseAsset", "downloadReleaseAsset goes to the account's adapter")
    fake = type("A", (), {"download_release_asset": lambda self, repo, tag, name, max_bytes=0:
                          {"name": name, "size": 3, "content": b"APK", "max": max_bytes}})()
    got = calls[-1][2](fake)
    check(got == {"name": "a.apk", "size": 3, "max": appmod.ASSET_MAX, "content_b64": base64.b64encode(b"APK").decode()},
          "…its bytes answered as content_b64, never raw bytes in the JSON, the cap passed down")
    check("uploadReleaseAsset" in appmod.READONLY_OPS and "downloadReleaseAsset" not in appmod.READONLY_OPS,
          "a read-only account refuses the upload, and may download")
    check({"uploadReleaseAsset", "downloadReleaseAsset"} <= set(appmod.OPS), "both ops are in the app's op table")
    import json
    from pathlib import Path
    declared = json.loads((Path(appmod.__file__).parent / "app.json").read_text(encoding="utf-8"))
    check({"uploadReleaseAsset", "downloadReleaseAsset"} <= set(declared["capabilities"][0]["optional_ops"]),
          "app.json names both among its optional ops")

    print(f"\n{'ALL PASS' if not FAIL else f'{len(FAIL)} FAILED'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
