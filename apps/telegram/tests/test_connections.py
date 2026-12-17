#!/usr/bin/env python3
"""test_connections — «מה מחובר» says every Telegram connection of the office as Telegram answers now (msg 2184).

    python3 apps/telegram/tests/test_connections.py     (fastapi, requests, telethon: the telegram image)

The owner: «אפשרות לחיבור חשבונות של משתמשים ושל בוטים שיהיה ברור מה מחובר». On the HP the vault said `ok` for the one
user account while Telegram had revoked it, and the screen listed no bot at all. Here the REAL /api/connections runs
with the vault and Telegram's getMe stood in for.

What it asks: the active user account is «ok» only while its session answers, and «bad» with Telegram's reason when
it does not, whatever the vault wrote; another user account is «kept»; a bot is «ok» with the username getMe gives,
«bad» when Telegram does not know its token or the vault holds none, «unknown» when Telegram does not answer; getMe
is asked at most once a minute per bot; the token appears in no answer.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import types as pytypes
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
os.environ.setdefault("TG_DATA_DIR", tempfile.mkdtemp(prefix="tg-test-"))
try:                                                         # the stream's reader only: stood in for when absent
    import redis  # noqa: F401
except ImportError:
    _r = pytypes.ModuleType("redis")
    _r.asyncio = pytypes.ModuleType("redis.asyncio")
    _r.asyncio.Redis = lambda **kw: None
    sys.modules["redis"], sys.modules["redis.asyncio"] = _r, _r.asyncio
try:
    import fastapi  # noqa: F401
    import requests  # noqa: F401
    import telethon  # noqa: F401
except ImportError as e:                                     # G72's convention: one NOT RUN line, a non-zero exit
    print(f"NOT RUN needs the package `{e.name}` (the telegram image has it)")
    sys.exit(1)
import app  # noqa: E402

FAIL: list[str] = []
TOKEN = "123456:SECRET-TOKEN-NEVER-SHOWN"


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


class Resp:
    def __init__(self, code, body):
        self.status_code, self._body, self.content = code, body, b"x"

    def json(self):
        return self._body


def run(users, bots, secrets, getme, active="u1", ok=True, reason=None):
    """One /api/connections with the vault holding `users`, `bots` and `secrets` ({id: token}), and Telegram's getMe
    answering `getme(token)` (a Resp, or an exception to raise). Returns (the answer, the tokens getMe was asked)."""
    asked = []

    async def vault(method, path, body=None):
        if path.startswith("/api/instances?protocol="):
            proto = path.split("=", 1)[1]
            return {"instances": users if proto == "telegram_user" else bots}, 200
        if path.endswith("/secret"):
            iid = path.split("/")[3]
            return ({"secret": {"token": secrets[iid]}}, 200) if iid in secrets else ({}, 404)
        return {}, 404

    def get(url, timeout=None):
        tok = url.split("/bot", 1)[1].split("/", 1)[0]
        asked.append(tok)
        a = getme(tok)
        if isinstance(a, Exception):
            raise a
        return a

    real = (app.vault, app.requests.get, app.active_id, app.ACCOUNT.client, app.ACCOUNT.reason, app.ACCOUNT.me)
    app.vault, app.requests.get, app.active_id = vault, get, (lambda: active)
    # the account is live when it has a client and no reason against it (Account.ok)
    app.ACCOUNT.client, app.ACCOUNT.reason = (object(), None) if ok else (None, reason or "לא מחובר")
    app.ACCOUNT.me = {"username": "ed_bina"} if ok else {}
    try:
        return asyncio.run(app.api_connections()), asked
    finally:
        app.vault, app.requests.get, app.active_id, app.ACCOUNT.client, app.ACCOUNT.reason, app.ACCOUNT.me = real


U = [{"id": "u1", "label": "ED", "account_hint": "972500000001", "status": "ok"},
     {"id": "u2", "label": "משרד", "account_hint": "972500000000", "status": "ok"}]
B = [{"id": "b1", "label": "בוט טלגרם ראשי", "account_hint": "@BinaSolutionsAgentBot", "status": "ok"}]
good = lambda tok: Resp(200, {"ok": True, "result": {"username": "BinaSolutionsAgentBot", "first_name": "עזריה"}})

app._BOT_SEEN.clear()
d, asked = run(U, B, {"b1": TOKEN}, good, ok=False, reason="ההרשאה בוטלה בטלגרם — יש להתחבר מחדש")
rows = {r["id"]: r for r in d["connections"]}
check(rows["u1"]["state"] == "bad" and rows["u1"]["why"].startswith("ההרשאה בוטלה"),
      "the vault says ok, Telegram revoked it: the active account is «bad», with Telegram's reason")
check(rows["u2"]["state"] == "kept" and not rows["u2"]["active"], "another user account is kept, not in use")
check(rows["b1"]["state"] == "ok" and rows["b1"]["username"] == "BinaSolutionsAgentBot" and rows["b1"]["kind"] == "bot",
      "the bot is live: getMe answered with its username")
check(TOKEN not in repr(d), "the token is in no answer")

d, asked = run(U, B, {"b1": TOKEN}, good, ok=True)
check({r["id"]: r for r in d["connections"]}["u1"]["state"] == "ok", "a session that answers: the account is «ok»")
check(asked == [], "getMe is asked at most once a minute per bot")

app._BOT_SEEN.clear()
d, _ = run(U, B, {"b1": TOKEN}, lambda t: Resp(401, {"ok": False, "description": "Unauthorized"}))
b = {r["id"]: r for r in d["connections"]}["b1"]
check(b["state"] == "bad" and "טוקן" in b["why"], "a token Telegram does not know: «bad», said in words")

app._BOT_SEEN.clear()
d, _ = run(U, B, {}, good)
b = {r["id"]: r for r in d["connections"]}["b1"]
check(b["state"] == "bad" and b["why"] == "אין טוקן בחיבורים", "no token in the vault: «bad», without asking Telegram")

app._BOT_SEEN.clear()
d, _ = run(U, B, {"b1": TOKEN}, lambda t: app.requests.ConnectionError("down"))
check({r["id"]: r for r in d["connections"]}["b1"]["state"] == "unknown", "Telegram does not answer: «unknown», never «ok»")

print(f"{len(FAIL)} failing" if FAIL else "test_connections: ok")
sys.exit(1 if FAIL else 0)
