#!/usr/bin/env python3
"""test_group_new — a public group of the office is opened once, named first, and said when it cannot be (msg 1966).

    python3 apps/telegram/tests/test_group_new.py     (telethon, fastapi, requests: the telegram image)

The owner asked for a public Telegram group of the digital office; the Bot API creates no chat, so the group is the
connected account's act (app.create_group, POST /api/groups). Here the REAL route and create_group run with Telegram
stood in for: a client that knows which @names are held and by whom, and records every request it is sent. Each
request is RESOLVED and SERIALISED as Telethon's own client does before sending (`req.resolve(client, utils)`, then
`bytes(req)`), with Telethon's rule for an input peer (an Input* passes through, an entity becomes its InputPeer), so
a call built with the wrong types fails here as it would against Telegram. Refusals are Telethon's real error classes.

What it asks: a free name opens ONE supergroup and gives it that name, its bots invited and made admins, the event
published; asked again — in any name order — the group this account already holds answers, its missing admins added,
and nothing is opened; a name someone else holds, or one Telegram refuses for that name alone, passes to the next; no
free name opens nothing; two calls at once open one group; a refusal about the account (too many public groups, a
flood wait, too many groups) is said with its reason, not a 500; a naming that fails after the group is opened
deletes the group; a bot that is not a user is said and the group stands; bad input is a 400 before Telegram is asked.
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
from fastapi import HTTPException  # noqa: E402
from telethon import errors, utils  # noqa: E402
from telethon.tl import functions, types  # noqa: E402
from telethon.tl.tlobject import TLObject  # noqa: E402

FAIL: list[str] = []
#: crc32 of InputPeer, InputUser, InputChannel: what Telethon's session hands back as it is
INPUT_KINDS = (0xc91c90b6, 0xe669bf46, 0x40f202fd)


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def channel(cid: int, title: str, creator: bool, megagroup: bool = True) -> types.Channel:
    return types.Channel(id=cid, title=title, photo=types.ChatPhotoEmpty(), date=None, creator=creator,
                         megagroup=megagroup, access_hash=7)


class Client:
    """Telegram as the account sees it: `held` maps an @name to its chat; `fail` maps a request kind (or a name, for
    the name check) to the error it raises; every request sent is kept in `sent`, resolved and serialised first."""

    def __init__(self, held=None, fail=None):
        self.held, self.fail, self.sent, self.next_id = dict(held or {}), dict(fail or {}), [], 1000

    async def get_entity(self, name):
        await asyncio.sleep(0)                               # a network turn: lets a second call interleave
        if "get_entity" in self.fail:
            raise self.fail["get_entity"]
        if name in self.held:
            return self.held[name]
        raise ValueError(f'No user has "{name}" as username')

    async def get_input_entity(self, peer):
        if isinstance(peer, TLObject) and peer.SUBCLASS_OF_ID in INPUT_KINDS:
            return peer                                      # Telethon's session: an Input* is already input
        if not isinstance(peer, str):
            return utils.get_input_peer(peer)
        if peer == "@nobot":
            raise ValueError("no such bot")
        if peer == "@somechannel":
            return types.InputPeerChannel(channel_id=9, access_hash=1)
        return types.InputPeerUser(user_id=abs(hash(peer)) % 10 ** 9, access_hash=1)

    async def __call__(self, req):
        await asyncio.sleep(0)
        await req.resolve(self, utils)                       # as TelegramClient.__call__ does
        bytes(req)                                           # every argument is of the type Telegram takes
        self.sent.append(req)
        kind = type(req).__name__
        if isinstance(req, functions.channels.CheckUsernameRequest):
            if req.username in self.fail:
                raise self.fail[req.username]
            return req.username not in self.held
        if kind in self.fail:
            raise self.fail[kind]
        if isinstance(req, functions.channels.CreateChannelRequest):
            self.next_id += 1
            self.created = channel(self.next_id, req.title, creator=True)
            return pytypes.SimpleNamespace(chats=[self.created])
        if isinstance(req, functions.channels.UpdateUsernameRequest):
            self.held[req.username] = self.created
        return True

    def kinds(self, t) -> int:
        return sum(isinstance(r, t) for r in self.sent)


published: list = []


async def fake_publish(type_, title, data=None, link=""):
    published.append((type_, title, data, link))


app.FLOW.publish = fake_publish
NEW_ID = -(10 ** 12 + 1001)                                  # Telethon's marked id of the first group opened


def connect(client):
    app.ACCOUNT.client, app.ACCOUNT.reason = client, None


async def post(body):
    try:
        return 200, await app.api_group_new(body)
    except HTTPException as e:
        return e.status_code, e.detail


async def main():
    ch = functions.channels
    # a free name: one group, named, its bot an admin, the event published
    c = Client()
    connect(c)
    code, res = await post({"title": "הלשכה הדיגיטלית", "about": "קהילה", "username": ["digital_office_il"],
                            "admins": ["@azaria_bot"]})
    check(code == 200 and res["link"] == "https://t.me/digital_office_il" and res["existed"] is False,
          "a free name opens the group and answers its t.me link")
    made = [r for r in c.sent if isinstance(r, ch.CreateChannelRequest)]
    check(len(made) == 1 and made[0].megagroup is True and made[0].about == "קהילה",
          "one supergroup (megagroup) is created, not a channel, with its description")
    check(c.kinds(ch.UpdateUsernameRequest) == 1, "the group is given its public name")
    check(c.kinds(ch.InviteToChannelRequest) == 1 and c.kinds(ch.EditAdminRequest) == 1
          and res["admins"] == ["@azaria_bot"], "the bot is invited and made an admin")
    check(published and published[-1][0] == "group.created" and published[-1][3] == res["link"],
          "group.created is published with the link")
    check(res["id"] == NEW_ID, "the id is the marked peer id of the supergroup (-100…)")

    # asked again, with a new bot: the same group answers, nothing is opened, the new bot is added
    code, again = await post({"title": "הלשכה הדיגיטלית", "username": "digital_office_il", "admins": "@second_bot"})
    check(code == 200 and again["existed"] is True and again["id"] == res["id"]
          and c.kinds(ch.CreateChannelRequest) == 1, "asked again, the account's own group answers")
    check(again["admins"] == ["@second_bot"], "asked again, a bot it lacks is added (and `admins` may be one string)")

    # our group under the SECOND name, the first free: still the same group, whatever the order
    c = Client(held={"bbbbb": channel(4, "ours", creator=True)})
    connect(c)
    code, res = await post({"title": "x", "username": ["aaaaa", "bbbbb"]})
    check(code == 200 and res["existed"] is True and res["username"] == "bbbbb"
          and c.kinds(ch.CreateChannelRequest) == 0, "our group under any of the names answers; a free first name "
                                                     "does not open a second")

    # a name someone else holds passes to the next, and is not even checked
    c = Client(held={"digital_office": channel(5, "someone", creator=False)})
    connect(c)
    code, res = await post({"title": "x", "username": ["digital_office", "digital_office_il"]})
    check(code == 200 and res["username"] == "digital_office_il", "a name held by someone else passes to the next")
    check(not any(isinstance(r, ch.CheckUsernameRequest) and r.username == "digital_office" for r in c.sent),
          "a held name is not even checked")

    # a name Telegram refuses for itself alone (for sale on Fragment) passes to the next
    c = Client(fail={"shortnm": errors.UsernamePurchaseAvailableError(request=None)})
    connect(c)
    code, res = await post({"title": "x", "username": ["shortnm", "digital_office_il"]})
    check(code == 200 and res["username"] == "digital_office_il", "a name refused for itself passes to the next")

    # a broadcast channel of ours by that name is not «the group»
    c = Client(held={"digital_office": channel(6, "ours", creator=True, megagroup=False)})
    connect(c)
    code, res = await post({"title": "x", "username": ["digital_office"]})
    check(code == 409 and c.kinds(ch.CreateChannelRequest) == 0,
          "our broadcast channel holding the name is not taken for the group, and nothing is opened")

    # no free name: nothing opened, every name said
    c = Client(held={"aaaaa": channel(7, "a", creator=False)}, fail={"bbbbb": errors.UsernameInvalidError(None)})
    connect(c)
    code, detail = await post({"title": "x", "username": ["aaaaa", "bbbbb"]})
    check(code == 409 and "aaaaa" in detail and "bbbbb: UsernameInvalidError" in detail
          and c.kinds(ch.CreateChannelRequest) == 0, "no free name: 409 that says each name's reason, nothing opened")

    # two calls at once: one group
    c = Client()
    connect(c)
    (c1, r1), (c2, r2) = await asyncio.gather(post({"title": "x", "username": "twice_group"}),
                                              post({"title": "x", "username": "twice_group"}))
    check(c1 == c2 == 200 and c.kinds(ch.CreateChannelRequest) == 1 and r1["id"] == r2["id"]
          and sorted([r1["existed"], r2["existed"]]) == [False, True], "two calls at once open one group")

    # refusals about the account: said with their reason, nothing opened
    for fail, reason, what in (
            ({"some_group": errors.ChannelsAdminPublicTooMuchError(request=None)}, "ChannelsAdminPublicTooMuchError",
             "too many public groups on the account"),
            ({"get_entity": errors.FloodWaitError(request=None, capture=300)}, "FloodWaitError",
             "a flood wait while looking a name up"),
            ({"CreateChannelRequest": errors.ChannelsTooMuchError(request=None)}, "ChannelsTooMuchError",
             "too many groups to open one more")):
        c = Client(fail=fail)
        connect(c)
        code, detail = await post({"title": "x", "username": "some_group"})
        check(code == 409 and reason in detail and c.kinds(ch.UpdateUsernameRequest) == 0,
              f"{what}: a 409 that names {reason}, no group named")
    check(c.kinds(ch.CreateChannelRequest) == 1, "…and the refused creation was asked once")

    # the naming fails after the group is opened — by Telegram or by the network: the group is deleted, not left
    for err, what in ((errors.UsernameOccupiedError(request=None), "a name lost to a race"),
                      (ConnectionError("dropped"), "a dropped connection")):
        c = Client(fail={"UpdateUsernameRequest": err})
        connect(c)
        code, detail = await post({"title": "x", "username": "race_group"})
        deleted = [r for r in c.sent if isinstance(r, ch.DeleteChannelRequest)]
        check(code == 409 and len(deleted) == 1 and "נמחקה" in detail,
              f"{what} while naming: the opened group is deleted and that is said")

    # a bot that cannot be found, and a «bot» that is a channel: the group stands, both said
    c = Client()
    connect(c)
    published.clear()
    code, res = await post({"title": "x", "username": "bots_group", "admins": ["@nobot", "@somechannel"]})
    check(code == 200 and res["admins"] == [] and len(res["admins_refused"]) == 2
          and "TypeError" in res["admins_refused"][1], "a bot that cannot be added is said, and the group stands")
    check(published and published[-1][0] == "group.created", "…and the group's event is still published")

    # refused before Telegram is asked
    c = Client()
    connect(c)
    for body, what in (({"title": "x", "username": "ab"}, "a name under 5"),
                       ({"title": "x", "username": "1abcde"}, "a name starting with a digit"),
                       ({"title": "x", "username": "ab__cd"}, "a name with __"),
                       ({"title": "x", "username": "abcde_"}, "a name ending with _"),
                       ({"title": "x", "username": [123]}, "a name that is a number"),
                       ({"title": "x"}, "no name"),
                       ({"username": "abcdef"}, "no title")):
        code, _ = await post(body)
        check(code == 400, f"{what} is a 400")
    check(not c.sent, "none of those reached Telegram")

    app.ACCOUNT.client, app.ACCOUNT.reason = None, "ההרשאה בוטלה בטלגרם — יש להתחבר מחדש"
    code, detail = await post({"title": "x", "username": "abcdef"})
    check(code == 409 and "ההרשאה" in detail, "no connected account: 409 with the account's own reason")


asyncio.run(main())
print(f"\n{'FAIL' if FAIL else 'OK'}: {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
