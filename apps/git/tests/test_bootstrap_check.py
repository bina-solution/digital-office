#!/usr/bin/env python3
"""test_bootstrap_check — the forge credential is minted only on a definite answer, and a lost web-login password is
set again without a new token (DGO-2818: the HP's move ran hooks/prepare before the vault answered, read «no
account», changed the forge's password and lost it — the vault then held one the forge refused, HTTP 401).

The vault (`accounts`) and the forge (`httpx.Client`) are recorders, so nothing is reached. Run it where the app's
own packages are, in the git container (BOOTSTRAP names another copy of bootstrap.py, e.g. one not yet built in):
    docker exec -i <git container> python - < apps/git/tests/test_bootstrap_check.py   (cwd /app)
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types

sys.path.insert(0, os.getcwd())
import httpx  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


class Vault:
    """What the vault answers: `insts` (None: it does not answer), `secret` (None: it does not give it)."""
    def __init__(self, insts=(), secret=None):
        self.insts, self.secret, self.writes = insts, secret, []

    def module(self):
        m = types.ModuleType("accounts")
        m.vault_list = lambda: (None, "down") if self.insts is None else (list(self.insts), None)
        m.vault_secret = lambda cid: None if self.secret is None else dict(self.secret)
        m.vault_update_secret = lambda cid, s: (self.writes.append(s) or ({}, 200))
        m.vault_add = lambda *a, **k: ({"id": "new"}, 201)
        m.active_id = lambda: "i1"
        m.set_active = lambda cid: None
        m.forget_probe = lambda cid: None
        m.OWNED_PROTOCOLS = []
        return m


class Forge:
    """`token`: the status the token gets (an exception class: no answer); `password`: the same for basic auth."""
    def __init__(self, token=200, password=200):
        self.token, self.password = token, password

    def client(self):
        forge = self

        class Client:
            def __init__(self, *a, **k): pass
            def __enter__(self): return self
            def __exit__(self, *a): return False

            def get(self, url, headers=None, auth=None):
                st = forge.password if auth else forge.token
                if isinstance(st, type):
                    raise st("no answer")
                return httpx.Response(st, json={"login": "office"}, request=httpx.Request("GET", url))
        return Client


def load(vault, forge):
    sys.modules["accounts"] = vault.module()
    spec = importlib.util.spec_from_file_location("bootstrap_t", os.environ.get("BOOTSTRAP") or "bootstrap.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    b.httpx = types.SimpleNamespace(**{k: getattr(httpx, k) for k in ("HTTPError", "Timeout", "Response")},
                                    Client=forge.client())
    return b


INST = [{"id": "i1", "protocol": "git_forge_local"}]
SEC = {"token": "t", "username": "office", "base_url": "http://forge:3000", "password": "p"}


def run(vault, forge, fn="check", payload=None):
    b = load(vault, forge)
    return b.check() if fn == "check" else b.set_password(payload)


# ── check(): `has_account` only on a definite answer ────────────────────────────────────────────────────────────────
r = run(Vault(insts=None), Forge())
check("has_account" not in r and r["vault"] is False, "a vault that does not answer: no has_account (the hook mints nothing)")
r = run(Vault(insts=INST, secret=None), Forge())
check("has_account" not in r, "a vault that lists the account but does not give its secret: no has_account")
r = run(Vault(insts=INST, secret=SEC), Forge(token=httpx.ConnectError))
check("has_account" not in r, "a forge the git service cannot reach yet: no has_account")
r = run(Vault(insts=INST, secret=SEC), Forge(token=503))
check("has_account" not in r, "a forge that fails (5xx): no has_account")
r = run(Vault(insts=INST, secret=SEC), Forge(token=401))
check(r.get("has_account") is False, "a forge that refuses the token (401): has_account false — a lost token is minted again")
r = run(Vault(insts=[], secret=SEC), Forge())
check(r.get("has_account") is False, "a vault with no account: has_account false (a fresh office)")
r = run(Vault(insts=INST, secret={**SEC, "token": ""}), Forge())
check(r.get("has_account") is False, "an account without a token: has_account false")

# ── check(): the web login's password works, not merely exists ─────────────────────────────────────────────────────
r = run(Vault(insts=INST, secret=SEC), Forge(password=200))
check(r.get("has_account") is True and r.get("has_password") is True, "the stored password opens the forge: has_password")
r = run(Vault(insts=INST, secret=SEC), Forge(password=401))
check(r.get("has_account") is True and r.get("has_password") is False,
      "the stored password the forge refuses (the HP after its move): has_password false")
r = run(Vault(insts=INST, secret={**SEC, "password": ""}), Forge())
check(r.get("has_password") is False, "no stored password: has_password false")
r = run(Vault(insts=INST, secret=SEC), Forge(password=httpx.ReadTimeout))
check(r.get("has_password") is True, "a password check with no answer keeps what is stored")
r = run(Vault(insts=INST, secret={**SEC, "password_check": "unverifiable"}), Forge(password=401))
check(r.get("has_password") is True, "a password marked unverifiable is not changed again on every run")

# ── set_password(): the password only, beside the token ─────────────────────────────────────────────────────────────
v = Vault(insts=INST, secret=SEC)
r = run(v, Forge(), "set", {"password": "n"})
check(r["password_check"] == "pending" and v.writes == [{"password": "n", "password_check": "pending"}],
      "stored before the forge takes it: the password and its mark only (the vault merges, the token is kept)")
v = Vault(insts=INST, secret=SEC)
r = run(v, Forge(password=200), "set", {"password": "n", "verify": True})
check(r["password_check"] == "verified", "after the change, a password that opens: verified")
v = Vault(insts=INST, secret=SEC)
r = run(v, Forge(password=401), "set", {"password": "n", "verify": True})
check(r["password_check"] == "unverifiable", "after the change, a password the API refuses: unverifiable")
v = Vault(insts=INST, secret=SEC)
r = run(v, Forge(password=httpx.ConnectError), "set", {"password": "n", "verify": True})
check(r["password_check"] == "unchecked", "after the change, no answer: unchecked (the next check asks again)")
for what, vault in (("a vault that does not give the secret", Vault(insts=INST, secret=None)),
                    ("no account", Vault(insts=[], secret=SEC))):
    try:
        run(vault, Forge(), "set", {"password": "n"})
        check(False, f"set_password with {what} refuses")
    except RuntimeError:
        check(not vault.writes, f"set_password with {what} refuses and writes nothing")

print(f"\n{'FAIL' if FAIL else 'PASS'} — {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
