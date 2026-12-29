"""git.adapters.github — the GitHub adapter (github.com, and GitHub Enterprise Server).

REST v3. `host` absent means github.com (`https://api.github.com`); any other host is treated as a
GitHub Enterprise Server appliance, whose API root is `https://<host>/api/v3` — and which is locked
to its appliance release, so the `X-GitHub-Api-Version` header is sent only for github.com.

Two GitHub facts shape this file:

  * a pull request IS an issue (`/issues` returns PRs too, and they must be filtered out), while
    comments on a PR go to the ISSUE comment endpoint — so `kind` is always explicit;
  * creating a repository is ONE call with `auto_init` + `gitignore_template` + `license_template`,
    which is the opposite of GitLab and the reason the canonical op takes those as flags.
"""
from __future__ import annotations

import base64
import json
import math
import time

import httpx

from credentials import CredentialError, credential_for
from credentials import normalize_host as credential_host

from .base import GitError, b64, describe, norm_repo, split_repo, unb64
from .pacing import PACER, Paced

API_VERSION = "2022-11-28"          # pinned; the default drifts, and the drift is silent
UA = "bina-office-git/0.1 (+digital-office)"


class GitHubAdapter:
    provider = "github"

    def __init__(self, secret: dict, cid: str | None = None):
        self.secret = secret or {}
        self.cid = cid
        # Every auth kind in the catalogue (classic PAT, fine-grained PAT, App installation token,
        # OAuth with refresh) is resolved HERE, once, into headers — including minting an App token
        # or refreshing an expired OAuth one. The rest of the adapter never sees a token.
        try:
            self.cred = credential_for("github", self.secret, cid)
        except CredentialError as e:
            raise GitError(e.he_message, status=e.status, detail=e.detail, kind="account")
        self.kind = self.cred.kind
        self.host = credential_host("github", self.secret.get("host") or "")
        official = self.host.lower() in ("github.com", "www.github.com", "api.github.com")
        self.api = "https://api.github.com" if official else f"https://{self.host}/api/v3"
        self.base_url = f"https://{self.host}"
        self.official = official
        if not self.cred.api_usable:
            raise GitError("החיבור הזה אינו תומך ב-API (קוד בלבד).", status=400, kind="account")
        self.default_namespace = (self.secret.get("namespace") or "").strip().strip("/")
        self._c = httpx.Client(timeout=httpx.Timeout(60.0), follow_redirects=False)

    # ── plumbing ────────────────────────────────────────────────────────────────────────────────
    def _headers(self) -> dict:
        h = dict(self.cred.api_headers)
        if self.official:
            h["X-GitHub-Api-Version"] = API_VERSION
        return h

    def _req(self, method: str, path: str, *, params=None, json=None, allow=(200, 201, 204)):
        return self._send(method, path, params=params, json=json, allow=allow)[1]

    def _send(self, method: str, path: str, *, params=None, json=None, allow=(200, 201, 204)) -> tuple[int, object]:
        """`_req` with the status beside the answer, for the one call whose status IS the answer (201 created, 204
        replaced: an Actions secret)."""
        # GitHub's secondary limits (80 writes a minute, 500 an hour, per account), kept here before GitHub has to
        # enforce them in the owner's name (adapters/pacing.py, DGO-2155)
        try:
            PACER.take(f"{self.host}|{self.cid or self.default_namespace or 'account'}", method)
        except Paced as e:
            m = max(1, math.ceil(e.retry_after / 60))
            when = "דקה אחת" if m == 1 else f"{m} דקות"
            raise GitError(f"הגבלת הכתיבה של GitHub (80 בדקה, 500 בשעה) — אפשר לנסות שוב בעוד {when}.",
                           status=429, detail=f"paced: retry after {e.retry_after:.0f}s", kind="rate")
        try:
            r = self._c.request(method, f"{self.api}{path}", headers=self._headers(),
                                params=params, json=json)
        except httpx.HTTPError as e:
            raise GitError(f"לא ניתן להגיע ל-{self.host}.",
                           status=502, detail=str(e), kind="network")
        if r.status_code not in allow:
            try:
                payload = r.json()
            except ValueError:
                payload = r.text
            raise describe(r.status_code, payload)
        if r.status_code == 204 or not r.content:
            return r.status_code, {}
        try:
            return r.status_code, r.json()
        except ValueError:
            raise GitError("הספק החזיר תשובה שאינה JSON.", status=502, kind="provider")

    def _paged(self, path: str, params: dict | None = None, limit: int = 50) -> list[dict]:
        """One page, sized to the caller's need. GitHub's Link header is the only paging signal that
        exists on every endpoint, and the office asks for "the first N", never for a full crawl."""
        per = max(1, min(100, limit))
        p = dict(params or {})
        p["per_page"] = per
        out = self._req("GET", path, params=p)
        if isinstance(out, list):
            return out
        return []

    # ── identity ────────────────────────────────────────────────────────────────────────────────
    def whoami(self) -> dict:
        if self.kind == "app":
            return self._whoami_app()
        r = self._c.request("GET", f"{self.api}/user", headers=self._headers())
        if r.status_code != 200:
            try:
                payload = r.json()
            except ValueError:
                payload = r.text
            raise describe(r.status_code, payload)
        me = r.json()
        scopes = r.headers.get("x-oauth-scopes")
        # A fine-grained token sends NO scope header. Empty is therefore "unknown", never "no
        # permissions" — the difference decides whether the UI promises repo creation.
        scopes_list = [s.strip() for s in scopes.split(",") if s.strip()] if scopes else None
        caps = {"createRepo": "unknown", "deleteRepo": "unknown", "writeContents": "unknown"}
        if scopes_list is not None:
            caps = {
                "createRepo": True,
                "deleteRepo": "delete_repo" in scopes_list,
                "writeContents": "repo" in scopes_list or "public_repo" in scopes_list,
                "webhooks": "admin:repo_hook" in scopes_list or "write:repo_hook" in scopes_list,
            }
        return {"login": me.get("login"), "name": me.get("name"), "id": me.get("id"),
                "type": me.get("type"), "scopes": scopes_list, "capabilities": caps,
                "auth_kind": "classic-pat" if scopes_list is not None else "fine-grained-or-app",
                "base_url": self.base_url}

    def _whoami_app(self) -> dict:
        """A GitHub App installation token has no /user — it identifies an APP and an INSTALLATION.

        Asking /user here returns 403 "Resource not accessible by integration", which would read as
        "your token is broken" for a credential that is working perfectly. So the probe asks the
        question this credential can actually answer.
        """
        app = self._req("GET", "/app")
        login = self.cred.login_hint
        instal = {}
        try:
            items = self._req("GET", "/app/installations")
            instal = (items or [{}])[0] if isinstance(items, list) and items else {}
            login = login or (instal.get("account") or {}).get("login")
        except GitError:
            pass
        return {"login": f"{app.get('slug') or app.get('name')} → {login}" if login
                else (app.get("slug") or app.get("name")),
                "name": app.get("name"), "id": app.get("id"), "type": "app",
                "scopes": None,
                "capabilities": {"createRepo": "unknown", "deleteRepo": "unknown",
                                 "writeContents": "unknown"},
                "auth_kind": "github-app",
                "expires_in": self.cred.expires_in,
                "base_url": self.base_url,
                "note": "GitHub App: ההרשאות נקבעות בהתקנה, וטוקן ההתקנה מונפק מחדש בכל שעה.",
                "note_en": "GitHub App: the permissions are set by the installation, and its token is reissued "
                           "every hour."}

    # ── repositories ────────────────────────────────────────────────────────────────────────────
    def list_repos(self, limit: int = 50, search: str = "") -> dict:
        if self.kind == "app":
            # An installation token cannot use /user/repos; the App's own endpoint is the answer.
            raw = self._req("GET", "/installation/repositories", params={"per_page": min(100, limit)})
            return {"repos": [norm_repo(x, "github", self.host)
                              for x in ((raw or {}).get("repositories") or [])][:limit], "total": None}
        if search:
            raw = self._paged("/search/repositories", {"q": search}, limit=limit)
            items = [norm_repo(x, "github", self.host)
                     for x in ((raw if isinstance(raw, list) else raw.get("items")) or [])]
            return {"repos": items[:limit], "total": None, "paging": "search"}
        raw = self._paged("/user/repos",
                          {"affiliation": "owner,collaborator,organization_member",
                           "sort": "pushed"}, limit=limit)
        return {"repos": [norm_repo(x, "github", self.host) for x in raw], "total": None}

    def get_repo(self, repo: str) -> dict:
        raw = self._req("GET", f"/repos/{repo}")
        out = norm_repo(raw, "github", self.host)
        out["permissions"] = raw.get("permissions") or {}
        out["fork"] = bool(raw.get("fork"))
        out["has_issues"] = bool(raw.get("has_issues", True))
        return out

    def create_repo(self, name: str, *, owner: str = "", private: bool = True,
                    description: str = "", readme: bool = True, license_key: str = "",
                    gitignore: str = "", default_branch: str = "") -> dict:
        owner = (owner or self.default_namespace or "").strip().strip("/")
        body: dict = {"name": name, "description": description, "private": bool(private),
                      "auto_init": bool(readme)}
        if license_key:
            body["license_template"] = license_key
        if gitignore:
            body["gitignore_template"] = gitignore
        if default_branch and readme:
            body["default_branch"] = default_branch
        path = f"/orgs/{owner}/repos" if owner and owner != self._login() else "/user/repos"
        raw = self._req("POST", path, json=body)
        out = norm_repo(raw, "github", self.host)
        out["initialized"] = bool(readme)
        out["namespace"] = owner or (raw.get("owner") or {}).get("login")
        out["applied"] = "native"
        out["note"] = ("המאגר נוצר עם README" if readme else "המאגר נוצר ריק") + \
                      (" וכולל .gitignore" if gitignore else "") + \
                      (" ורשיון" if license_key else "") + "."
        return out

    def delete_repo(self, repo: str) -> dict:
        self._req("DELETE", f"/repos/{repo}", allow=(204, 202))
        return {"deleted": repo, "mode": "immediate",
                "note": "המחיקה ב-GitHub מיידית ובלתי הפיכה."}

    def update_repo(self, repo: str, **fields) -> dict:
        """The repository's own settings, only the fields given: its features (Discussions, issues, wiki, projects),
        its description and its homepage (DGO-2591: Discussions, where early users talk to us). GitHub answers with
        the repository as it now is, so what is returned is what took, not what was asked."""
        raw = self._req("PATCH", f"/repos/{repo}", json=fields)
        out = norm_repo(raw, "github", self.host)
        out["settings"] = {k: raw.get(k) for k in fields}
        # GitHub drops a field it will not take and still answers 200: what did not take is a failure, said by name
        missed = [k for k, v in fields.items() if raw.get(k) != v]
        if missed:
            raise GitError("GitHub לא החיל: " + ", ".join(missed), status=502, kind="provider",
                           detail=f"asked {fields}, the repository now says {out['settings']}")
        return out

    def set_repo_secret(self, repo: str, name: str, value: str) -> dict:
        """One Actions secret on one repository (C12: the signed release's two keys). GitHub takes a secret only sealed
        to the repository's own public key — libsodium's sealed box — so the key is asked for, the value is sealed HERE,
        and only the sealed bytes and the key's id leave. The value is never logged, never answered and never kept, and
        no error below can carry it: the answer is whether the secret was created (201) or replaced (204)."""
        from nacl import encoding, exceptions, public   # lazy, as PyJWT in credentials.py: only this op needs it
        key = self._req("GET", f"/repos/{repo}/actions/secrets/public-key")
        key_id = key.get("key_id") if isinstance(key, dict) else None
        pk = key.get("key") if isinstance(key, dict) else None
        if not key_id or not isinstance(pk, str):
            raise GitError("GitHub לא החזיר את המפתח הציבורי של הסודות במאגר.", status=502, kind="provider")
        try:
            box = public.SealedBox(public.PublicKey(pk.encode("ascii"), encoding.Base64Encoder))
        except (exceptions.CryptoError, ValueError, TypeError):
            raise GitError("המפתח הציבורי שהחזיר GitHub אינו מפתח Curve25519 תקף.", status=502, kind="provider")
        sealed = base64.b64encode(box.encrypt(value.encode("utf-8"))).decode("ascii")
        status, _ = self._send("PUT", f"/repos/{repo}/actions/secrets/{name}",
                               json={"encrypted_value": sealed, "key_id": key_id}, allow=(201, 204))
        return {"repo": repo, "name": name, "result": "created" if status == 201 else "updated"}

    def set_repo_topics(self, repo: str, topics: list[str]) -> dict:
        """The repository's topics, the whole list at once: GitHub REPLACES it, so an empty list clears them. GitHub
        answers with the topics as they now are, and a list that is not the one sent is a failure, said."""
        raw = self._req("PUT", f"/repos/{repo}/topics", json={"names": topics})
        now = list(raw.get("names") or []) if isinstance(raw, dict) else []
        if sorted(now) != sorted(topics):
            raise GitError("GitHub לא החיל את הנושאים (topics) כפי שנשלחו.", status=502, kind="provider",
                           detail=f"asked {topics}, the repository now says {now}")
        return {"repo": repo, "topics": now}

    # ── branches, commits, files ────────────────────────────────────────────────────────────────
    def list_branches(self, repo: str, limit: int = 50) -> dict:
        raw = self._paged(f"/repos/{repo}/branches", None, limit=limit)
        return {"branches": [{"name": b.get("name"),
                              "sha": (b.get("commit") or {}).get("sha"),
                              "protected": bool(b.get("protected"))} for b in raw]}

    def _ref_sha(self, repo: str, ref: str) -> str:
        raw = self._req("GET", f"/repos/{repo}/git/ref/heads/{ref}")
        return ((raw.get("object") or {}).get("sha")) or ""

    def create_branch(self, repo: str, name: str, from_ref: str = "") -> dict:
        base = from_ref or (self.get_repo(repo).get("default_branch") or "main")
        sha = self._ref_sha(repo, base)
        if not sha:
            raise GitError(f"לא נמצא הענף {base} במאגר.", status=404, kind="input")
        self._req("POST", f"/repos/{repo}/git/refs",
                  json={"ref": f"refs/heads/{name}", "sha": sha})
        return {"branch": name, "from": base, "sha": sha}

    def list_commits(self, repo: str, ref: str = "", path: str = "", limit: int = 20) -> dict:
        params = {"path": path} if path else {}
        if ref:
            params["sha"] = ref
        raw = self._paged(f"/repos/{repo}/commits", params, limit=limit)
        return {"commits": [{"sha": c.get("sha"),
                             "message": ((c.get("commit") or {}).get("message") or "").strip(),
                             "author": (((c.get("commit") or {}).get("author") or {}).get("name")
                                        or (c.get("author") or {}).get("login")),
                             "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
                             "url": c.get("html_url")} for c in raw]}

    def list_dir(self, repo: str, path: str = "", ref: str = "") -> dict:
        """The entries of ONE directory, for the app's own file browser.

        `get_file` refuses a directory on purpose (a caller that asked for a file must not receive an
        array), so the listing gets its own op. The SAME endpoint answers both — GitHub returns a list
        for a directory and an object for a file — and a file path therefore comes back as a
        one-entry listing rather than an error: the caller asked "what is here", and answering
        "this" is truthful.
        """
        p = (path or "").strip("/")
        params = {"ref": ref} if ref else {}
        raw = self._req("GET", f"/repos/{repo}/contents" + (f"/{p}" if p else ""), params=params)
        if isinstance(raw, dict):
            raw = [raw]
        return {"path": p, "ref": ref or None,
                "entries": [self._entry(x) for x in raw if isinstance(x, dict)]}

    @staticmethod
    def _entry(x: dict) -> dict:
        return {"name": x.get("name"), "path": x.get("path"),
                "type": "dir" if x.get("type") == "dir" else "file",
                "size": x.get("size"), "sha": x.get("sha")}

    def get_file(self, repo: str, path: str, ref: str = "") -> dict:
        params = {"ref": ref} if ref else {}
        raw = self._req("GET", f"/repos/{repo}/contents/{path}", params=params)
        if isinstance(raw, list):
            raise GitError(f"{path} הוא תיקייה, לא קובץ.", status=400, kind="input")
        content = unb64(raw.get("content") or "") if raw.get("encoding") != "none" else ""
        return {"path": path, "ref": ref or None, "sha": raw.get("sha"),
                "size": raw.get("size"), "content": content,
                "encoding": "utf-8", "truncated": raw.get("encoding") == "none",
                "url": raw.get("html_url")}

    def put_file(self, repo: str, path: str, content: str, message: str, branch: str = "",
                 sha: str = "") -> dict:
        cur: dict = {}
        try:
            cur = self.get_file(repo, path, branch)
        except GitError as e:
            if e.status != 404:
                raise
        body = {"message": message or f"Update {path}", "content": b64(content)}
        if branch:
            body["branch"] = branch
        existing = sha or cur.get("sha")
        if existing:
            body["sha"] = existing
        raw = self._req("PUT", f"/repos/{repo}/contents/{path}", json=body, allow=(200, 201))
        commit = raw.get("commit") or {}
        return {"path": path, "sha": (raw.get("content") or {}).get("sha"),
                "commit": commit.get("sha"), "commit_url": commit.get("html_url"),
                "created": not existing, "applied": "native"}

    # ── issues ──────────────────────────────────────────────────────────────────────────────────
    def list_issues(self, repo: str, state: str = "open", labels: str = "",
                    limit: int = 30) -> dict:
        params = {"state": state or "open"}
        if labels:
            params["labels"] = labels
        raw = self._paged(f"/repos/{repo}/issues", params, limit=limit)
        # GitHub returns PULL REQUESTS from /issues too. Dropping them here rather than in the caller
        # is the whole point of a canonical layer: a "issue list" that silently contains PRs is a bug
        # every consumer would otherwise have to know about.
        items = [self._norm_issue(i) for i in raw if "pull_request" not in i]
        return {"issues": items}

    @staticmethod
    def _norm_issue(i: dict) -> dict:
        return {"id": i.get("number"), "kind": "issue", "title": i.get("title"),
                "body": i.get("body") or "", "state": i.get("state"),
                "state_reason": i.get("state_reason"),
                "labels": [l.get("name") for l in (i.get("labels") or [])],
                "author": (i.get("user") or {}).get("login"),
                "comments": i.get("comments"), "url": i.get("html_url"),
                "created_at": i.get("created_at"), "updated_at": i.get("updated_at")}

    def create_issue(self, repo: str, title: str, body: str = "", labels=None,
                     assignees=None) -> dict:
        payload: dict = {"title": title, "body": body or ""}
        if labels:
            payload["labels"] = labels if isinstance(labels, list) else \
                [s.strip() for s in str(labels).split(",") if s.strip()]
        if assignees:
            payload["assignees"] = assignees if isinstance(assignees, list) else \
                [s.strip() for s in str(assignees).split(",") if s.strip()]
        raw = self._req("POST", f"/repos/{repo}/issues", json=payload)
        return self._norm_issue(raw)

    def update_issue(self, repo: str, number: int, *, title: str = "", body: str = "",
                     state: str = "", labels=None) -> dict:
        payload: dict = {}
        if title:
            payload["title"] = title
        if body:
            payload["body"] = body
        if state in ("open", "closed"):
            payload["state"] = state
            if state == "closed":
                payload["state_reason"] = "completed"
        if labels is not None:
            payload["labels"] = labels if isinstance(labels, list) else \
                [s.strip() for s in str(labels).split(",") if s.strip()]
        if not payload:
            raise GitError("לא צוין מה לשנות ב-issue.", status=400, kind="input")
        raw = self._req("PATCH", f"/repos/{repo}/issues/{number}", json=payload)
        return self._norm_issue(raw)

    def comment_issue(self, repo: str, number: int, body: str) -> dict:
        raw = self._req("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})
        return {"id": raw.get("id"), "body": raw.get("body"),
                "author": (raw.get("user") or {}).get("login"), "url": raw.get("html_url")}

    def update_comment(self, repo: str, comment: int, body: str) -> dict:
        """Its words replaced, read first: a repository's owner may edit anyone's comment on GitHub, and here only the
        account's own is touched."""
        author = ((self._req("GET", f"/repos/{repo}/issues/comments/{comment}") or {}).get("user") or {}).get("login") or ""
        me = (self._req("GET", "/user") or {}).get("login") or ""
        if not me or author.lower() != me.lower():
            raise GitError(f"התגובה נכתבה בידי {author or 'חשבון לא ידוע'}, ולא בידי החשבון הזה — היא לא שונתה.",
                           status=403, kind="input")
        raw = self._req("PATCH", f"/repos/{repo}/issues/comments/{comment}", json={"body": body})
        return {"id": raw.get("id"), "body": raw.get("body"), "author": author, "url": raw.get("html_url")}

    # ── pull requests ───────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _norm_pr(p: dict) -> dict:
        head = p.get("head") or {}
        return {"id": p.get("number"), "kind": "pr", "title": p.get("title"),
                "body": p.get("body") or "", "state": p.get("state"),
                "draft": bool(p.get("draft")), "merged": bool(p.get("merged")),
                "source_branch": head.get("ref"), "source_sha": head.get("sha"),
                "target_branch": (p.get("base") or {}).get("ref"),
                "author": (p.get("user") or {}).get("login"),
                "mergeable": p.get("mergeable"),
                "merge_state": p.get("mergeable_state"),
                "labels": [l.get("name") for l in (p.get("labels") or [])],
                "url": p.get("html_url"), "created_at": p.get("created_at"),
                "updated_at": p.get("updated_at")}

    def list_prs(self, repo: str, state: str = "open", limit: int = 30) -> dict:
        raw = self._paged(f"/repos/{repo}/pulls", {"state": state or "open"}, limit=limit)
        return {"pulls": [self._norm_pr(p) for p in raw], "noun": "PR"}

    def get_pr(self, repo: str, number: int) -> dict:
        return self._norm_pr(self._req("GET", f"/repos/{repo}/pulls/{number}"))

    def create_pr(self, repo: str, title: str, head: str, base: str, body: str = "",
                  draft: bool = False) -> dict:
        payload = {"title": title, "head": head, "base": base, "body": body or ""}
        if draft:
            payload["draft"] = True
        out = self._norm_pr(self._req("POST", f"/repos/{repo}/pulls", json=payload))
        out["applied"] = "native"
        return out

    def merge_pr(self, repo: str, number: int, method: str = "merge",
                 commit_title: str = "", commit_message: str = "") -> dict:
        payload: dict = {"merge_method": method if method in ("merge", "squash", "rebase")
                         else "merge"}
        if commit_title:
            payload["commit_title"] = commit_title
        if commit_message:
            payload["commit_message"] = commit_message
        raw = self._req("PUT", f"/repos/{repo}/pulls/{number}/merge", json=payload)
        return {"merged": bool(raw.get("merged")), "sha": raw.get("sha"),
                "message": raw.get("message"), "method_applied": method, "applied": "native"}

    def comment_pr(self, repo: str, number: int, body: str) -> dict:
        raw = self._req("POST", f"/repos/{repo}/issues/{number}/comments", json={"body": body})
        return {"id": raw.get("id"), "body": raw.get("body"), "url": raw.get("html_url")}

    def submit_review(self, repo: str, number: int, verdict: str, body: str = "") -> dict:
        event = {"approve": "APPROVE", "request_changes": "REQUEST_CHANGES",
                 "comment": "COMMENT"}.get(verdict)
        if not event:
            raise GitError("verdict חייב להיות approve | request_changes | comment.",
                           status=400, kind="input")
        raw = self._req("POST", f"/repos/{repo}/pulls/{number}/reviews",
                        json={"event": event, "body": body or ""})
        return {"review_id": raw.get("id"), "state": (raw.get("state") or "").lower(),
                "author": (raw.get("user") or {}).get("login"),
                "applied": "native", "blocks_merge": event == "REQUEST_CHANGES"}

    # ── releases ────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _norm_release(r: dict) -> dict:
        return {"id": r.get("id"), "tag": r.get("tag_name"), "name": r.get("name"),
                "body": r.get("body") or "", "draft": bool(r.get("draft")),
                "prerelease": bool(r.get("prerelease")),
                "published_at": r.get("published_at"), "created_at": r.get("created_at"),
                "author": (r.get("author") or {}).get("login"), "url": r.get("html_url"),
                "tarball_url": r.get("tarball_url"),
                "assets": [a.get("name") for a in (r.get("assets") or [])]}

    def list_releases(self, repo: str, limit: int = 20) -> dict:
        raw = self._paged(f"/repos/{repo}/releases", None, limit=limit)
        return {"releases": [self._norm_release(r) for r in raw]}

    def list_runs(self, repo: str, branch: str = "", limit: int = 20, workflow: str = "") -> dict:
        """The repository's Actions runs, newest first — which workflow, on which commit, how it ended (DGO-2623: the
        office follows only a green dgo-stable, and the night has to see what is red without a browser). `workflow`
        (a file such as gates-hosted.yml) narrows it to that workflow's runs: a page of 100 of ALL workflows covers
        only a handful of pushes (DGO-3101, the second reader)."""
        params = {"per_page": max(1, min(int(limit or 20), 100))}
        if branch:
            params["branch"] = branch
        path = (f"/repos/{repo}/actions/workflows/{workflow}/runs" if workflow else f"/repos/{repo}/actions/runs")
        raw = self._req("GET", path, params=params) or {}
        # `head_sha` whole and `path` (the workflow's FILE) beside the short forms: an office's follow decides by them —
        # it reads GitHub only through this app when its origin is the app, and matches commits exactly (DGO-3101)
        # `started_at`, `updated_at` and `attempt`: when this attempt began and last moved — a run asked again keeps its
        # id, so a reader that keeps what it read of a run knows it by them (DGO-3579)
        return {"runs": [{"id": r.get("id"), "workflow": r.get("name"), "sha": (r.get("head_sha") or "")[:12],
                          "head_sha": r.get("head_sha") or "", "path": r.get("path") or "",
                          "branch": r.get("head_branch"), "event": r.get("event"), "status": r.get("status"),
                          "conclusion": r.get("conclusion"), "created_at": r.get("created_at"),
                          "started_at": r.get("run_started_at"), "updated_at": r.get("updated_at"),
                          "attempt": r.get("run_attempt"),
                          "url": r.get("html_url")} for r in (raw.get("workflow_runs") or [])]}

    def job_log_tail(self, repo: str, job_id: int, lines: int = 80) -> dict:
        """The last `lines` lines of one Actions job's log — GitHub answers with a redirect to the log itself."""
        try:
            r = self._c.request("GET", f"{self.api}/repos/{repo}/actions/jobs/{int(job_id)}/logs",
                                headers=self._headers(), follow_redirects=True)
        except httpx.HTTPError as e:
            raise GitError(f"לא ניתן להגיע ל-{self.host}.", status=502, detail=str(e), kind="network")
        if r.status_code != 200:
            raise describe(r.status_code, r.text[:300])
        tail = r.text.splitlines()[-max(1, min(int(lines or 80), 3000)):]
        return {"job": int(job_id), "lines": tail}

    def list_run_jobs(self, repo: str, run_id: int) -> dict:
        """One run's jobs and, for each, the steps that did not succeed — where a red run is red — and EVERY step as
        GitHub recorded it: its name, when it began and ended, how it ended (DGO-3579: the release page lists the
        line's last run whole, from the run's own record)."""
        raw = self._req("GET", f"/repos/{repo}/actions/runs/{int(run_id)}/jobs", params={"per_page": 100}) or {}
        return {"jobs": [{"id": j.get("id"), "name": j.get("name"), "conclusion": j.get("conclusion"), "url": j.get("html_url"),
                          "status": j.get("status"), "started_at": j.get("started_at"),
                          "completed_at": j.get("completed_at"), "runner": j.get("runner_name") or "",
                          "failed_steps": [s.get("name") for s in (j.get("steps") or [])
                                           if s.get("conclusion") not in (None, "success", "skipped")],
                          "steps": [{"number": s.get("number"), "name": s.get("name"), "status": s.get("status"),
                                     "conclusion": s.get("conclusion"), "started_at": s.get("started_at"),
                                     "completed_at": s.get("completed_at")} for s in (j.get("steps") or [])]}
                         for j in (raw.get("jobs") or [])]}

    def create_release(self, repo: str, tag: str, *, name: str = "", body: str = "",
                       target: str = "", publish: bool = True, prerelease: bool = False) -> dict:
        payload: dict = {"tag_name": tag, "name": name or tag, "body": body or "",
                         "draft": not publish, "prerelease": bool(prerelease)}
        if target:
            payload["target_commitish"] = target
        out = self._norm_release(self._req("POST", f"/repos/{repo}/releases", json=payload))
        out["applied"] = "native"
        return out

    def delete_release(self, repo: str, tag: str) -> dict:
        # by get_release_by_tag, drafts included: /releases/tags/<tag> answers 404 for a draft, and a draft made for a
        # probe could not be deleted by this op (DGO-3605, 2026-12-17 21:4xZ)
        rel = self.get_release_by_tag(repo, tag)
        self._req("DELETE", f"/repos/{repo}/releases/{rel.get('id')}", allow=(204,))
        return {"deleted": tag, "note": "התג נשאר במאגר — מחיקת release אינה מוחקת את התג."}

    def get_release_by_tag(self, repo: str, tag: str) -> dict:
        """A tag's release, a draft included (DGO-2737). GitHub's /releases/tags/<tag> answers a published release only,
        and a version tag's run (desktop-app.yml) makes a DRAFT; the list holds drafts for an account that can push, so
        the tag is looked for there, among the newest 100 — and past them a PUBLISHED release is still found by its tag
        (hp-dgo's a97823b2a, its second reader). Two releases on one tag are said, never one picked."""
        found = [r for r in self._paged(f"/repos/{repo}/releases", None, limit=100) if r.get("tag_name") == tag]
        if len(found) > 1:
            ids = ", ".join(str(r.get("id")) for r in found)
            raise GitError(f"לתג {tag} יש {len(found)} releases ({ids}) — לא נבחר אחד מהם.", status=409, kind="input")
        if found:
            return self._norm_release(found[0])
        try:
            return self._norm_release(self._req("GET", f"/repos/{repo}/releases/tags/{tag}"))
        except GitError as e:
            if e.status != 404:
                raise
        raise GitError(f"לא נמצא release לתג {tag}.", status=404, kind="input")

    def publish_release(self, repo: str, tag: str, *, name: str = "", body: str = "",
                        make_latest: str = "") -> dict:
        """A tag's release published: one PATCH on its id, draft false, and whether it becomes «latest» (DGO-2737: the
        draft a tag's run made, published once its page is checked — on 2026-12-03 the drafts of 0.3.8–0.3.12 waited
        34 hours on the owner's «פרסם», msg 2723). The name and the notes change only when given, in the same PATCH
        (0.3.12's draft held one line), and `make_latest` only when asked — GitHub makes a newly published release
        «latest» by itself. A release already published is left as it is when nothing else is asked of it: `applied`
        «already», nothing sent. `was_draft` says which it was."""
        rel = self.get_release_by_tag(repo, tag)
        if not rel["draft"] and not name and not body:
            return {**rel, "was_draft": False, "applied": "already"}
        payload: dict = {"draft": False}
        if make_latest:
            payload["make_latest"] = make_latest
        if name:
            payload["name"] = name
        if body:
            payload["body"] = body
        out = self._norm_release(self._req("PATCH", f"/repos/{repo}/releases/{rel['id']}", json=payload))
        if out["draft"]:
            raise GitError(f"GitHub השאיר את ה-release של {tag} טיוטא.", status=502, kind="provider")
        out["was_draft"] = rel["draft"]
        out["applied"] = "native"
        return out

    def _release_assets(self, repo: str, tag: str) -> tuple[dict, list]:
        """A tag's release (a draft included, get_release_by_tag) as GitHub holds it, and its files with their ids. A
        release made a moment ago can be missing from GitHub's list for a second or two (measured: createRelease, then
        this, answered «no release» once, 2026-12-17 21:4xZ), so a 404 is asked again twice before it is said."""
        for wait in (2.0, 4.0, None):
            try:
                rel = self.get_release_by_tag(repo, tag)
                break
            except GitError as e:
                if e.status != 404 or wait is None:
                    raise
                time.sleep(wait)
        raw = self._req("GET", f"/repos/{repo}/releases/{rel['id']}") or {}
        return raw, list(raw.get("assets") or [])

    @staticmethod
    def _norm_asset(a: dict) -> dict:
        return {"id": a.get("id"), "name": a.get("name"), "size": a.get("size"), "state": a.get("state"),
                "digest": a.get("digest") or "", "content_type": a.get("content_type") or "",
                "url": a.get("browser_download_url")}

    def upload_release_asset(self, repo: str, tag: str, name: str, content: bytes, *,
                             content_type: str = "application/octet-stream", replace: bool = False) -> dict:
        """One file onto a tag's release, a draft included (990a7982b, DGO-3605): the office had createRelease and no
        way to put a file on it, so v0.4.0 went out with no release.json and no APK — the owner's phone link and the
        update card had nothing to read, and the APK's copy needed a `gh` no office has. A file of that name already
        there is refused unless `replace`, and then removed first (GitHub keeps one name once). The answer is the file
        as GitHub holds it after the upload: its size, its state and its digest, read back, never assumed."""
        if not name or "/" in name:
            raise GitError("שם הקובץ חסר או מכיל «/».", status=400, kind="input")
        raw, assets = self._release_assets(repo, tag)
        same = [a for a in assets if a.get("name") == name]
        if same and not replace:
            raise GitError(f"ב-release של {tag} כבר יש קובץ בשם {name} — replace כדי להחליף.", status=409,
                           kind="input")
        target = str(raw.get("upload_url") or "").split("{", 1)[0]
        # the account's token goes to GitHub's own upload host only — never to a host another answer named
        uploads = "uploads.github.com" if self.official else self.host
        url = httpx.URL(target) if target else None
        if url is None or url.scheme != "https":
            raise GitError(f"GitHub לא נתן כתובת העלאה ל-release של {tag}.", status=502, kind="provider")
        if url.host != uploads:
            raise GitError(f"כתובת ההעלאה של {tag} אינה של {uploads}.", status=502, kind="provider", detail=target[:200])
        # A replacement goes up under a name of its own first; the old file is removed, and the new one renamed, only
        # once GitHub holds it whole — a refusal or a lost connection never leaves the release with no file at all
        up = f"{name}.uploading-{int(time.time())}" if same else name
        self._upload(target, up, content, content_type)
        got = [a for a in self._release_assets(repo, tag)[1] if a.get("name") == up]
        if not got or got[0].get("size") != len(content) or got[0].get("state") != "uploaded":
            raise GitError(f"GitHub לא מחזיק את {name} כפי שנשלח ({len(content)} בתים).", status=502, kind="provider",
                           detail=json.dumps([self._norm_asset(a) for a in got])[:300])
        if same:
            for a in same:
                self._req("DELETE", f"/repos/{repo}/releases/assets/{a.get('id')}", allow=(204,))
            got = [self._req("PATCH", f"/repos/{repo}/releases/assets/{got[0].get('id')}", json={"name": name})]
            if got[0].get("name") != name:
                raise GitError(f"GitHub לא קרא לקובץ החדש {name}.", status=502, kind="provider")
        return {**self._norm_asset(got[0]), "tag": tag, "replaced": bool(same), "applied": "native"}

    def _upload(self, target: str, name: str, content: bytes, content_type: str) -> None:
        """One POST of the bytes to GitHub's upload host, paced as every write is (adapters/pacing.py)."""
        try:
            PACER.take(f"{self.host}|{self.cid or self.default_namespace or 'account'}", "POST")
        except Paced as e:
            raise GitError("הגבלת הכתיבה של GitHub — אפשר לנסות שוב בעוד דקה.", status=429,
                           detail=f"paced: retry after {e.retry_after:.0f}s", kind="rate")
        try:
            r = self._c.request("POST", target, params={"name": name}, content=content,
                                headers={**self._headers(), "Content-Type": content_type or "application/octet-stream"},
                                timeout=httpx.Timeout(900.0, connect=30.0))
        except httpx.HTTPError as e:
            raise GitError(f"לא ניתן להגיע ל-{self.host}.", status=502, detail=str(e), kind="network")
        if r.status_code != 201:
            try:
                payload = r.json()
            except ValueError:
                payload = r.text
            raise describe(r.status_code, payload)

    def download_release_asset(self, repo: str, tag: str, name: str, *, max_bytes: int = 0) -> dict:
        """One file of a tag's release, as bytes (DGO-3605): a private repository's APK, which opens only with the
        account. GitHub answers the asset's API address with a redirect to its storage; that hop is followed here by
        hand and WITHOUT the account's token, which belongs to GitHub's API alone. A file over `max_bytes` (when given)
        is refused before a byte of it is fetched."""
        found = [a for a in self._release_assets(repo, tag)[1] if a.get("name") == name]
        if not found:
            raise GitError(f"ב-release של {tag} אין קובץ בשם {name}.", status=404, kind="input")
        a = found[0]
        if max_bytes and int(a.get("size") or 0) > max_bytes:
            raise GitError(f"{name} גדול מ-{max_bytes // 1048576} MB — לא דרך הפעולה הזו.", status=413, kind="input")
        try:
            r = self._c.request("GET", f"{self.api}/repos/{repo}/releases/assets/{a.get('id')}",
                                headers={**self._headers(), "Accept": "application/octet-stream"},
                                timeout=httpx.Timeout(900.0, connect=30.0))
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                r = self._c.request("GET", r.headers["location"], timeout=httpx.Timeout(900.0, connect=30.0))
        except httpx.HTTPError as e:
            raise GitError(f"לא ניתן להגיע ל-{self.host}.", status=502, detail=str(e), kind="network")
        if r.status_code != 200:
            raise describe(r.status_code, r.text[:300])
        if len(r.content) != a.get("size"):
            raise GitError(f"{name} הגיע חלקי: {len(r.content)} מתוך {a.get('size')} בתים.", status=502, kind="provider")
        return {**self._norm_asset(a), "tag": tag, "content": r.content}

    def rerun_failed_jobs(self, repo: str, run_id: int) -> dict:
        """A run's failed jobs, asked again on the same commit — a release's job that failed where the same code passed
        the run before (v0.3.12's Linux desktop job, DGO-2737) is built again without a new tag."""
        self._req("POST", f"/repos/{repo}/actions/runs/{int(run_id)}/rerun-failed-jobs", allow=(201,))
        return {"run": int(run_id), "asked": "failed jobs"}

    def cancel_run(self, repo: str, run_id: int) -> dict:
        """A run stopped where it stands (GitHub answers 202). A dgo-stable candidate whose gates had already failed held
        the Dell's one runner with an hour of APK work nobody could ship, every go-test queued behind it; with no verb, it
        was cancelled through the adapter by hand (2026-12-10 06:03, DGO-3095). `rerunFailedJobs` asks it again."""
        self._req("POST", f"/repos/{repo}/actions/runs/{int(run_id)}/cancel", allow=(202,))
        return {"run": int(run_id), "asked": "cancel"}

    def dispatch_workflow(self, repo: str, workflow: str, ref: str, inputs: dict | None = None) -> dict:
        """A workflow RUN NOW on a ref, with no push (DGO-2918). GitHub answers 204 and the run appears a moment later,
        so the answer is what was asked, not a run id: the caller polls `list_runs` for the ref."""
        payload = {"ref": ref}
        if inputs:
            payload["inputs"] = inputs
        self._req("POST", f"/repos/{repo}/actions/workflows/{workflow}/dispatches", json=payload, allow=(204, 201))
        return {"repo": repo, "workflow": workflow, "ref": ref, "asked": "a run now"}

    # ── helpers ─────────────────────────────────────────────────────────────────────────────────
    def _login(self) -> str:
        me = getattr(self, "_me", None)
        if not me:
            me = self.whoami().get("login") or ""
            self._me = me
        return me
