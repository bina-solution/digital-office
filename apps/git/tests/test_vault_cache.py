#!/usr/bin/env python3
"""test_vault_cache — an account's secret is read from the vault once per GIT_SECRET_TTL, not on every git request
(DGO-3520).

Measured on the HP, 2026-12-16: every request through the proxy resolves its account and every resolve asked the
vault, so one push or fetch (two to four requests) read the same token two to four times — 105 reads in an hour for
one token that never changed (stbl-306: the vault ≤ 1 read a minute at rest). Now the answer is kept GIT_SECRET_TTL
(3600) seconds; a write this service makes forgets it; a vault that did not answer is never kept; a forget that
overtakes a read in flight wins. The vault is stood in for; no network.

  python3 apps/git/tests/test_vault_cache.py        # exit 0 = every claim held (needs httpx, as the image has)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import accounts  # noqa: E402
import httpx  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


VAULT = {"git_github_pat-a": {"token": "one"}}
READS = {"secret": 0, "put": 0}
DOWN = {"on": False}
DURING_READ: list = []                       # a hook run while a read is in flight


class Client:
    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get(self, url):
        if DOWN["on"]:
            raise httpx.ConnectError("vault down")
        READS["secret"] += 1
        cid = url.rsplit("/", 2)[-2]
        body = {"secret": dict(VAULT.get(cid) or {})}
        for hook in DURING_READ:
            hook()
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    def put(self, url, json=None):
        READS["put"] += 1
        cid = url.rsplit("/", 2)[-2]
        VAULT.setdefault(cid, {}).update((json or {}).get("secret") or {})
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("PUT", url))

    def delete(self, url):
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("DELETE", url))


accounts.httpx.Client = Client
clock = [1_000_000.0]
accounts.time = type("T", (), {"time": staticmethod(lambda: clock[0])})

a = "git_github_pat-a"
check(accounts.vault_secret(a) == {"token": "one"} and READS["secret"] == 1, "the first read asks the vault")
for _ in range(20):
    accounts.vault_secret(a)
check(READS["secret"] == 1, "twenty more reads inside the hour ask it no more (a push is 2–4 of them)")

mine = accounts.vault_secret(a)
mine["token"] = "changed by a caller"
check(accounts.vault_secret(a) == {"token": "one"}, "a caller that changes its copy does not change the kept one")

clock[0] += accounts._SECRET_TTL
check(accounts.vault_secret(a) == {"token": "one"} and READS["secret"] == 2, "after GIT_SECRET_TTL it is read again")

accounts.vault_update_secret(a, {"token": "two"})
check(accounts.vault_secret(a) == {"token": "two"} and READS["secret"] == 3,
      "a write this service makes (a refreshed token) is read back at once, never the kept old one")

accounts.forget_secret(a)                    # what proxy.py does on a 401/403 from the provider
VAULT[a] = {"token": "three"}
check(accounts.vault_secret(a) == {"token": "three"} and READS["secret"] == 4,
      "a token the provider refused is read again on the next try")

accounts.forget_secret()
DOWN["on"] = True
check(accounts.vault_secret(a) is None, "a vault that does not answer is said as None")
DOWN["on"] = False
check(accounts.vault_secret(a) == {"token": "three"} and READS["secret"] == 5, "…and is never kept: the next read asks")

accounts.forget_secret()
DURING_READ.append(lambda: accounts.forget_secret(a))
accounts.vault_secret(a)
DURING_READ.clear()
accounts.vault_secret(a)
check(READS["secret"] == 7, "an answer a forget overtook is not kept")

accounts.vault_delete(a)
accounts.vault_secret(a)
check(READS["secret"] == 8, "an instance this service deletes is not kept")

accounts.vault_secret(a, max_age=0)
check(READS["secret"] == 9, "max_age=0 asks now (the webhook drain: its secrets are set outside this service)")
clock[0] += 30
accounts.vault_secret(a, max_age=60)
check(READS["secret"] == 9, "a kept answer younger than max_age is used (a push: no older than a minute)")
clock[0] += 31
accounts.vault_secret(a, max_age=60)
check(READS["secret"] == 10, "…and one older is read again")


class Timeout(Client):
    def put(self, url, json=None):
        cid = url.rsplit("/", 2)[-2]
        accounts.vault_secret(cid)              # another request reads (and keeps) the secret before the write lands…
        VAULT.setdefault(cid, {}).update((json or {}).get("secret") or {})
        raise httpx.ReadTimeout("the write landed, its answer did not")


accounts.httpx.Client = Timeout
accounts.vault_update_secret(a, {"token": "four"})
accounts.httpx.Client = Client
check(accounts.vault_secret(a) == {"token": "four"},
      "a write whose answer timed out is not trusted to have failed: the kept secret is dropped anyway")

print(f"\n{'FAILED: ' + str(len(FAIL)) if FAIL else 'ALL PASS'}")
sys.exit(1 if FAIL else 0)
