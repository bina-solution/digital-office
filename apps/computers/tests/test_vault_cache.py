#!/usr/bin/env python3
"""test_vault_cache — the fleet asks the vault once per VAULT_TTL, not on every request (DGO-2216).

Measured on the HP, 2026-11-24: with nobody at work, «מחשבים» read the vault's list 294 times and machines' secrets
188 times in 30 minutes — a linked office's dashboard asks this app for the fleet and each machine's status all day,
and every vault read decrypts the whole vault. Now the list is kept VAULT_TTL seconds and each secret
COMPUTERS_SECRET_TTL (3600; 2026-12-12: at 30 s the status polls still asked each machine's secret every ~33 s); a route that
ACTS on a machine reads them now; a vault that did not answer is never kept; a write here forgets them; a machine
that refuses its key forgets its secret. The vault is stood in for; no network.

Run in the app's image: python3 tests/test_vault_cache.py   (from apps/computers)
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("COMPUTERS_DATA", tempfile.mkdtemp(prefix="computers-vault-"))

import app  # noqa: E402
import requests  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


ROWS = [{"id": "computer_ssh-a", "protocol": "computer_ssh", "label": "a", "account_hint": "root@10.0.0.5:22"}]
READS = {"list": 0, "secret": 0}
DOWN = {"on": False}


class Resp:
    def __init__(self, body, code=200):
        self._body, self.status_code, self.content = body, code, b"x"

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def fake_get(url, params=None, timeout=None, **_kw):
    if DOWN["on"]:
        raise requests.ConnectionError("vault down")
    if url.endswith("/api/instances"):
        READS["list"] += 1
        return Resp({"instances": [dict(r) for r in ROWS]})
    if url.endswith("/secret"):
        READS["secret"] += 1
        return Resp({"secret": {"host": "10.0.0.5", "port": 22, "user": "root"}})
    raise AssertionError(url)


def reset():
    app.forget_vault()
    READS.update(list=0, secret=0)


def main() -> int:
    real_get = app.requests.get
    app.requests.get = fake_get
    try:
        reset()
        for _ in range(20):
            insts, err = app.vault_list()
            app.secret_for(insts[0])
        check(err is None and READS == {"list": 1, "secret": 1},
              f"twenty fleet reads ask the vault once for the list and once for the secret ({READS})")

        reset()
        app.vault_list()
        ROWS.append({"id": "computer_ssh-b", "protocol": "computer_ssh", "label": "b", "account_hint": "root@10.0.0.6:22"})
        rec, bad = app._resolve("computer_ssh-b", "172.18.0.1")
        check(bad is None and READS["list"] == 2,
              "a machine added elsewhere is found at once: the kept fleet is asked again before «unknown»")
        ROWS.pop()

        reset()
        app.vault_list()
        app._resolve_now("computer_ssh-a", "172.18.0.1")
        check(READS["list"] == 2 and READS["secret"] >= 1, "a route that acts on a machine reads the vault now")

        reset()
        DOWN["on"] = True
        _, err = app.vault_list()
        check(err is not None and app.secret_for(ROWS[0]) == {}, "a vault that does not answer says so")
        DOWN["on"] = False
        app.secret_for(ROWS[0])
        check(READS["secret"] == 0, "…its silence is not asked again for _SECRET_RETRY_S (a listing does not wait on it)")
        old_retry, app._SECRET_RETRY_S = app._SECRET_RETRY_S, 0
        try:
            app.vault_list()
            app.secret_for(ROWS[0])
        finally:
            app._SECRET_RETRY_S = old_retry
        check(READS == {"list": 1, "secret": 1}, "…and nothing of the outage was kept: after it, the vault is asked again")

        reset()
        app.vault_list()
        app.forget_vault("computer_ssh-a")
        app.vault_list()
        check(READS["list"] == 2, "a write here (forget_vault) drops the kept fleet")

        reset()
        old = app.VAULT_TTL
        app.VAULT_TTL = 0
        try:
            app.vault_list()
            app.vault_list()
            check(READS["list"] == 2, "COMPUTERS_VAULT_TTL=0 asks on every call, as before")
        finally:
            app.VAULT_TTL = old

        reset()
        app.secret_for(ROWS[0])
        real_run = app.ssh_run
        app.ssh_run = lambda *a, **k: {"code": 255, "stdout": "", "stderr": "root@10.0.0.5: Permission denied (publickey)."}
        try:
            app.probe("computer_ssh-a", "10.0.0.5", 22, "root", {"host": "10.0.0.5"}, max_age=0)
        finally:
            app.ssh_run = real_run
        app.secret_for(ROWS[0])
        check(READS["secret"] == 2, "a machine that refuses its key: its secret is read again on the next try")

        app.secret_for(ROWS[0])
        real_probe = app.probe_computer
        app.probe_computer = lambda rec, sec, max_age=0: {"state": "ok"}
        try:
            app.api_computer_status("computer_ssh-a", fresh=1)
        finally:
            app.probe_computer = real_probe
        check(READS["secret"] == 3, "«בדוק מחדש» (status ?fresh=1) reads the secret now: an address changed elsewhere")
        if not os.environ.get("COMPUTERS_SECRET_TTL"):
            check(app._SECRET_TTL == 3600, "a secret is kept an hour by default (DGO-3520: 8 machines × 12 an hour at 300 s)")
    finally:
        app.requests.get = real_get
    print(f"{'OK' if not FAIL else 'FAILED'}: {len(FAIL)} failure(s)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
