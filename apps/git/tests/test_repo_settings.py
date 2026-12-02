#!/usr/bin/env python3
"""test_repo_settings — `setRepoSecret` and `setRepoTopics` against a stand-in GitHub (C12, DGO-2623, DGO-2592).

The stand-in is a small HTTP server on 127.0.0.1 that answers the three GitHub calls the two ops make, with a Curve25519
key pair made here: its public half is what «GitHub» hands out, its private half is how this test opens what the app
sent. The routes are driven through FastAPI's TestClient with the REAL `_run`; only the vault is replaced (one GitHub
account, and a read-only one), and `adapter_for` hands back a GitHub adapter whose API root is the stand-in. Nothing
reaches GitHub, no key of the office is made or read, and every log line of every logger is kept and searched.

Claims: the value is sealed with the stand-in's public key and opens back with its private key; it is in no request
body, no response and no log line, not even when the provider echoes the request in an error; the answer is
{repo, name, result: created|updated}; a bad name, a bad value, a bad repository and a read-only account are refused
before any request; topics are validated and sent whole; Forgejo and GitLab answer 501.

Run where the app's packages are (fastapi, httpx, PyNaCl), from the app's directory or as a file:
  python3 apps/git/tests/test_repo_settings.py                                          # exit 0 = every claim held
  docker exec -i <git container> python - < apps/git/tests/test_repo_settings.py        # cwd /app
"""
from __future__ import annotations

import base64
import json
import logging
import os
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
except NameError:                                   # `python - < file`: the app is the working directory
    sys.path.insert(0, os.getcwd())

FAIL: list[str] = []
CLAIMS: list[str] = []
VALUE = "-----BEGIN TEST KEY-----\nnot-a-real-key-7f3a9c1e\n-----END TEST KEY-----\n"   # made here, for this test only


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    CLAIMS.append(what)
    if not cond:
        FAIL.append(what)


class Logs(logging.Handler):
    """Every record of every logger, formatted with its arguments, the way a log file would hold it."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(self.format(record))
        except Exception:                           # a record that cannot format is still a line to search
            self.lines.append(f"{record.msg!r} {record.args!r}")


def stand_in(private_key):
    """The stand-in GitHub: a public key per repository, its secrets (as sealed bytes), its topics, every request."""
    from nacl import encoding

    state = {"requests": [], "secrets": {}, "topics": {}}
    public_b64 = private_key.public_key.encode(encoding.Base64Encoder).decode("ascii")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):                  # quiet: the test reads the record, not stderr
            pass

        def _answer(self, status, payload=None):
            raw = b"" if payload is None else json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _do(self):
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n).decode("utf-8") if n else ""
            state["requests"].append((self.command, self.path, body))
            parts = self.path.strip("/").split("/")            # repos/<o>/<r>/...
            repo = "/".join(parts[1:3])
            tail = parts[3:]
            if self.command == "GET" and tail == ["actions", "secrets", "public-key"]:
                if repo == "acme/badkey":
                    return self._answer(200, {"key_id": "kid-bad", "key": "bm90IGEga2V5"})   # not 32 bytes
                return self._answer(200, {"key_id": "kid-1", "key": public_b64})
            if self.command == "PUT" and tail[:2] == ["actions", "secrets"] and len(tail) == 3:
                if repo == "acme/echo":                     # a provider that hands the request back in its error
                    return self._answer(422, {"message": "Validation Failed", "request": json.loads(body)})
                key = (repo, tail[2])
                existed = key in state["secrets"]
                state["secrets"][key] = json.loads(body)
                return self._answer(204 if existed else 201, None if existed else {})
            if self.command == "PUT" and tail == ["topics"]:
                names = json.loads(body)["names"]
                if repo == "acme/drop":                     # GitHub keeping less than it was sent
                    names = names[1:]
                state["topics"][repo] = names
                return self._answer(200, {"names": names})
            return self._answer(404, {"message": "Not Found"})

        do_GET = do_PUT = _do

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state


def main() -> int:
    import httpx
    from nacl import encoding, public

    logs = Logs()
    logs.setFormatter(logging.Formatter("%(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(logs)
    root.setLevel(logging.DEBUG)

    priv = public.PrivateKey.generate()
    srv, gh_state = stand_in(priv)
    reqs = gh_state["requests"]
    api = f"http://127.0.0.1:{srv.server_address[1]}"

    import app as appmod
    from adapters.base import GitError
    from adapters.forge import ForgejoAdapter
    from adapters.github import GitHubAdapter
    from adapters.gitlab import GitLabAdapter
    from fastapi.testclient import TestClient

    def github(cid):
        a = GitHubAdapter.__new__(GitHubAdapter)      # no credential: the stand-in asks for none
        a.secret, a.cid, a.kind = {}, cid, "pat"
        a.host, a.api, a.base_url, a.official = "github.test", api, api, False
        a.default_namespace = ""
        a.cred = types.SimpleNamespace(api_headers={"Accept": "application/vnd.github+json"})
        a._c = httpx.Client(timeout=httpx.Timeout(10.0), follow_redirects=False, trust_env=False)
        return a

    vault = {"acct-1": {"token": "stand-in"}, "acct-ro": {"token": "stand-in", "readonly": True}}
    appmod.accounts.resolve = lambda cid: ({"id": cid or "acct-1", "protocol": "git_github_token"},
                                           vault[cid or "acct-1"], None)
    appmod.adapter_for = lambda provider, sec, cid: github(cid)
    c = TestClient(appmod.app)
    answers: list[str] = []

    def post(op, body):
        r = c.post(f"/{op}", json=body)
        answers.append(r.text)
        return r

    # ── setRepoSecret: sealed with the stand-in's key, opened back with its private key ──────────────────────────
    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/site", "name": "DGO_RELEASE_KEY", "value": VALUE})
    j = r.json()
    check(r.status_code == 200 and j.get("ok") and j.get("data") == {"repo": "acme/site", "name": "DGO_RELEASE_KEY",
                                                                   "result": "created"},
          "a new secret: 200, and the answer is only {repo, name, result: created}")
    check([(m, p) for m, p, _ in reqs] == [("GET", "/repos/acme/site/actions/secrets/public-key"),
                                           ("PUT", "/repos/acme/site/actions/secrets/DGO_RELEASE_KEY")],
          "one GET of the repository's public key, then one PUT of the secret by name")
    put = json.loads(reqs[-1][2])
    check(set(put) == {"encrypted_value", "key_id"} and put["key_id"] == "kid-1",
          "the PUT carries exactly {encrypted_value, key_id}, the id of the key it was sealed to")
    sealed = base64.b64decode(put["encrypted_value"])
    opened = public.SealedBox(priv).decrypt(sealed).decode("utf-8")
    check(opened == VALUE, "the sealed box opens with the stand-in's private key, back to the value, byte for byte")
    check(VALUE.encode() not in sealed and "not-a-real-key" not in reqs[-1][2],
          "the value is in no request body: only the sealed bytes left")
    try:
        public.SealedBox(public.PrivateKey.generate()).decrypt(sealed)
        check(False, "another key cannot open it")
    except Exception:
        check(True, "another key cannot open it")

    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/site", "name": "DGO_RELEASE_KEY", "value": VALUE})
    check(r.status_code == 200 and r.json()["data"]["result"] == "updated", "the same name again: result updated (204)")
    check(json.loads(reqs[-1][2])["encrypted_value"] != put["encrypted_value"], "each seal is fresh (an ephemeral key)")

    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/site", "name": "DGO_KEYS_JSON",
                               "value": json.dumps({"k": VALUE})})
    check(r.status_code == 200 and r.json()["data"]["name"] == "DGO_KEYS_JSON", "the second key, a JSON text: created")

    n = len(reqs)
    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/echo", "name": "DGO_KEYS_JSON", "value": VALUE})
    check(r.status_code == 422 and not r.json().get("ok"),
          "a provider that refuses: its failure is answered (422), not a 200")
    check("not-a-real-key" not in r.text, "even a provider that echoes the request: the value is not in the answer")
    check(len(reqs) == n + 2, "…after the key and the one PUT, nothing more")

    n = len(reqs)
    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/badkey", "name": "DGO_KEYS_JSON", "value": VALUE})
    check(r.status_code == 502 and len(reqs) == n + 1 and reqs[-1][0] == "GET",
          "a public key that is not Curve25519: 502, and nothing is PUT")

    # ── refused before any request ────────────────────────────────────────────────────────────────────────────────
    n = len(reqs)
    for bad in ("dgo_release_key", "1KEY", "GITHUB_TOKEN", "DGO-KEY", "DGO KEY", "A" * 101, "KEY/../X", "ÄKEY", 5):
        r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/site", "name": bad, "value": VALUE})
        check(r.status_code == 400 and len(reqs) == n, f"name {bad!r:.24}: refused (400) before any request")
    r = post("setRepoSecret", {"account": "acct-1", "repo": "acme/site", "name": "A" * 100, "value": VALUE})
    check(r.status_code == 200, "a name of exactly 100 is GitHub's limit, and taken")
    n = len(reqs)
    for what, val in (("missing", None), ("empty", ""), ("blank", " \n "), ("a number", 7), ("a list", [VALUE]),
                      ("over 48 KB", "x" * (48 * 1024 + 1))):
        body = {"account": "acct-1", "repo": "acme/site", "name": "DGO_KEYS_JSON"}
        if val is not None:
            body["value"] = val
        r = post("setRepoSecret", body)
        check(r.status_code == 400 and len(reqs) == n, f"a value {what}: refused (400) before any request")
    for bad_repo in ("acme/site/labels/x", "../orgs/acme", "acme", ["acme/site"]):
        r = post("setRepoSecret", {"account": "acct-1", "repo": bad_repo, "name": "DGO_KEYS_JSON", "value": VALUE})
        check(r.status_code == 400 and len(reqs) == n, f"repo {bad_repo!r}: refused (400) before any request")
    r = post("setRepoSecret", {"account": "acct-ro", "repo": "acme/site", "name": "DGO_KEYS_JSON", "value": VALUE})
    check(r.status_code == 403 and len(reqs) == n, "a read-only account: 403, nothing asked of the provider")

    # ── setRepoTopics ─────────────────────────────────────────────────────────────────────────────────────────────
    topics = ["digital-office", "installer", "hebrew", "self-hosted"]
    r = post("setRepoTopics", {"account": "acct-1", "repo": "acme/site", "topics": topics})
    check(r.status_code == 200 and r.json()["data"] == {"repo": "acme/site", "topics": topics},
          "topics: 200, and the answer is the topics as the provider now has them")
    check(reqs[-1][:2] == ("PUT", "/repos/acme/site/topics") and json.loads(reqs[-1][2]) == {"names": topics},
          "one PUT /repos/<repo>/topics with {names}, the whole list")
    r = post("setRepoTopics", {"account": "acct-1", "repo": "acme/site", "topics": ["a1", "a1", "b-2"]})
    check(r.status_code == 200 and json.loads(reqs[-1][2]) == {"names": ["a1", "b-2"]}, "a repeated topic is sent once")
    r = post("setRepoTopics", {"account": "acct-1", "repo": "acme/site", "topics": []})
    check(r.status_code == 200 and json.loads(reqs[-1][2]) == {"names": []}, "[] is sent as asked: it clears them")
    r = post("setRepoTopics", {"account": "acct-1", "repo": "acme/drop", "topics": topics})
    check(r.status_code == 502, "a list the provider did not keep whole is a failure (502), not ok")
    n = len(reqs)
    for bad in (["Installer"], ["-lead"], ["a" * 51], ["under_score"], ["two words"], [""], [7], "installer", None,
                [f"t{i}" for i in range(21)]):
        body = {"account": "acct-1", "repo": "acme/site"}
        if bad is not None:
            body["topics"] = bad
        r = post("setRepoTopics", body)
        check(r.status_code == 400 and len(reqs) == n, f"topics {str(bad):.28}: refused (400) before any request")
    r = post("setRepoTopics", {"account": "acct-1", "repo": "acme/site", "topics": ["a" * 50] + [f"t{i}" for i in range(19)]})
    check(r.status_code == 200, "20 topics, one of 50 characters: GitHub's limits, and taken")
    n = len(reqs)
    r = post("setRepoTopics", {"account": "acct-ro", "repo": "acme/site", "topics": topics})
    check(r.status_code == 403 and len(reqs) == n, "topics on a read-only account: 403, nothing asked")

    # ── the other providers, and the contract ─────────────────────────────────────────────────────────────────────
    for cls in (ForgejoAdapter, GitLabAdapter):
        a = cls.__new__(cls)
        for op, call in (("set_repo_secret", lambda: a.set_repo_secret("acme/site", "DGO_KEYS_JSON", VALUE)),
                         ("set_repo_topics", lambda: a.set_repo_topics("acme/site", topics))):
            try:
                call()
                check(False, f"{cls.__name__}.{op}: refused")
            except GitError as e:
                check(e.status == 501 and "not-a-real-key" not in json.dumps(e.body(), ensure_ascii=False),
                      f"{cls.__name__}.{op}: 501, nothing sent")
    for op, fn in (("setRepoSecret", appmod.op_set_repo_secret), ("setRepoTopics", appmod.op_set_repo_topics)):
        check(op in appmod.READONLY_OPS and appmod.OPS.get(op) is fn, f"{op}: a write (READONLY_OPS) and listed in OPS")
        check(op not in c.get("/ops").json()["read_only_safe"], f"{op}: /ops does not call it read-only safe")
    declared = json.loads((Path(appmod.__file__).parent / "app.json").read_text(encoding="utf-8"))
    optional = declared["capabilities"][0]["optional_ops"]
    check({"setRepoSecret", "setRepoTopics"} <= set(optional), "app.json names both among its optional ops")

    # ── the value is nowhere it could stay ────────────────────────────────────────────────────────────────────────
    srv.shutdown()
    sealed_only = all("not-a-real-key" not in s["encrypted_value"] for s in gh_state["secrets"].values())
    check(sealed_only, "what the stand-in kept is sealed bytes only")
    check(not any("not-a-real-key" in a for a in answers), f"the value is in none of the {len(answers)} answers")
    check(len(logs.lines) > 0 and not any("not-a-real-key" in line for line in logs.lines),
          f"the value is in none of the {len(logs.lines)} log lines (every logger, DEBUG)")
    check(any("acme/site/actions/secrets/DGO_RELEASE_KEY" in line for line in logs.lines),
          "…and the log was really listening: it holds the PUT's address")

    print("test_repo_settings:", f"FAILED {len(FAIL)} of {len(CLAIMS)}" if FAIL else f"ok, {len(CLAIMS)} claims")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
