#!/usr/bin/env python3
"""test_group_bot — approval in the DGO's group with no bot of security's own (DGO-2619).

    python3 platform-base/security/tests/test_group_bot.py      # in the security image: exit 0 = it holds

The slot `security-telegram-bot-token` is empty and .env seeds none, so the app takes the group's bot (azaria-group's
«telegram_bot» row in the vault), only where the group is heard through that bot (`group.source: bot`: the relay is its
one reader). Against a vault, a group app and a Telegram on loopback: the token source answers the group's bot and its
group; a stranger's «בקש אישור» lands in the group with «sec:» buttons; the relay's POST /callback approves the address
once Telegram took the answer, and a forged one approves nothing; the day's account is not posted a second time (the
group's own «door-daily» brings it); pairing is refused while lent; the Shabbat clock silences; a filled slot wins.

It needs the app's own packages (fastapi), so off the image it prints NOT RUN and exits 2: never a pass.
"""
import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

try:
    import fastapi  # noqa: F401
except ImportError:
    print("NOT RUN test_group_bot: fastapi is not importable here — run it in the security image")
    sys.exit(2)

CALLS, STATE = [], {"source": "bot", "chat_id": "-1001234567890", "rows": True, "slot": "", "settings": 200, "lease": 200}


def answer(method, path, body):
    u = urlparse(path)
    if u.path == "/api/broker/lease":
        if STATE["lease"] != 200:
            return STATE["lease"], {"error": "refused"}
        return 200, {"env": {"SECURITY_TELEGRAM_TOKEN": STATE["slot"]} if STATE["slot"] else {}}
    if u.path == "/api/settings":
        if STATE["settings"] != 200:
            return STATE["settings"], {"ok": False}
        return 200, {"group": {"title": "Bina Solutions Main", "chat_id": STATE["chat_id"], "source": STATE["source"]}}
    if u.path == "/api/instances":
        rows = [{"id": "i1", "protocol": "telegram_bot", "label": "בוט טלגרם ראשי"},
                {"id": "i2", "protocol": "telegram_bot", "label": "another office's"}] if STATE["rows"] else []
        return 200, {"instances": rows}
    if u.path == "/api/instances/i1/secret":
        return 200, {"protocol": "telegram_bot", "secret": {"token": "GROUPS"}}
    if u.path.startswith("/bot"):
        tok, _, m = u.path[len("/bot"):].partition("/")
        if m == "getMe":
            return 200, {"ok": True, "result": {"id": 77 if tok == "GROUPS" else 42,
                                                "username": "bina_group_bot" if tok == "GROUPS" else "office_bot"}}
        if m == "answerCallbackQuery" and not str(body.get("callback_query_id")).startswith("real"):
            return 400, {"ok": False, "error_code": 400, "description": "Bad Request: query ID is invalid"}
        if m == "sendMessage":
            return 200, {"ok": True, "result": {"message_id": 900 + len(CALLS)}}
        return 200, {"ok": True, "result": True}
    return 404, {"error": "no"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _do(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        CALLS.append((self.command, self.path, body))
        code, doc = answer(self.command, self.path, body)
        raw = json.dumps(doc).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = _do


SRV = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=SRV.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{SRV.server_port}"

ROOT = tempfile.mkdtemp(prefix="groupbot-")
for name in ("data", "sensor", "registry"):
    os.makedirs(os.path.join(ROOT, name), exist_ok=True)
CLOCK = os.path.join(ROOT, "shabbat.py")
with open(CLOCK, "w", encoding="utf-8") as f:     # a clock whose Shabbat is now: an hour each side
    f.write("import datetime as dt\nSAY = {'now': False}\n"
            "def window(now):\n"
            "    d = dt.timedelta(hours=1) if SAY['now'] else dt.timedelta(days=-3)\n"
            "    return (now - d, now + d) if SAY['now'] else (now + d, now + d + dt.timedelta(hours=25))\n")
os.environ.update(SECURITY_DATA=os.path.join(ROOT, "data"), SENSOR_DIR=os.path.join(ROOT, "sensor"),
                  SECURITY_REGISTRY=os.path.join(ROOT, "registry"), DOCKER_SOCK=os.path.join(ROOT, "no.sock"),
                  CONNECTIONS_URL=BASE, SECURITY_GROUP_APP_URL=BASE, SECURITY_SHABBAT_CLOCK=CLOCK,
                  SECURITY_TELEGRAM_TOKEN="", SECURITY_TELEGRAM_CHAT="", SECURITY_HERD_APPROVERS="",
                  # …and no office's own doors, wherever this runs: inside an office's security container its env
                  # names the LIVE gate list (/edge/access.json, which forward-auth reads), the office's redis (the
                  # event stream) and its notices — a test's approvals must reach none of them (measured 12-24)
                  SECURITY_ACCESS_FILE=os.path.join(ROOT, "access.json"), REDIS_HOST_INTERNAL="127.0.0.1",
                  REDIS_PORT_INTERNAL="9", REDIS_PASSWORD="", NOTIFICATIONS_URL="")

import app  # noqa: E402
import tgbot  # noqa: E402

app.BOT.api = BASE + "/bot"
FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def tg(method):
    return [(p, b) for c, p, b in CALLS if p.startswith("/bot") and p.endswith("/" + method)]


class Req:
    def __init__(self, body=None, headers=None):
        self.body, self.headers = body, headers or {}

    async def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


# ── the source: the group's bot and its group, only where the group is heard through it ──
got = app.group_bot()
check("group_bot: the group's row in the vault, and the group the group's app chose",
      got == ("GROUPS", tgbot.LENT, {"id": "-1001234567890", "title": "Bina Solutions Main"}), got)
STATE["source"] = "account"
check("group_bot: a group heard through the owner's account lends nothing (nobody would hand back the taps)",
      app.group_bot() == (), app.group_bot())
STATE["source"], STATE["chat_id"] = "bot", ""
check("group_bot: a group not chosen yet lends nothing", app.group_bot() == ())
STATE["chat_id"], STATE["rows"] = "-1001234567890", False
check("group_bot: no bot row in the vault, and none in .env, lends nothing", app.group_bot() == ())
app.GROUP_BOT_TOKEN_ENV = "FROMENV"
check("group_bot: no row in the vault, the office's .env token (EXF's way) is the group's bot",
      (app.group_bot() or ("",))[0] == "FROMENV", app.group_bot())
app.GROUP_BOT_TOKEN_ENV = ""
STATE["rows"] = True
real = app.GROUP_APP_URL
app.GROUP_APP_URL = "http://127.0.0.1:9"
check("group_bot: a group app that does not answer is «not asked» (None), never «none»", app.group_bot() is None)
app.GROUP_APP_URL = ""
check("group_bot: an office whose group app declared nothing (none installed) lends nothing — asked of nobody",
      app.group_bot() == ())
app.GROUP_APP_URL = real
STATE["settings"] = 503
check("group_bot: a group app answering 503 (a restart) is «not asked», so a lent bot is kept", app.group_bot() is None)
STATE["settings"] = 404
check("group_bot: a 404 there is «none»", app.group_bot() == ())
STATE["settings"] = 200
STATE["lease"] = 503
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
check("a refused lease never switches to the group's bot (as before: no bot)", not app.BOT.lent and not app.BOT.token,
      app.BOT.health())
STATE["lease"] = 200

app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
h = app.telegram_get()
check("the bot: with the slot and .env empty, the group's bot is lent — the group's own group, ready",
      h["lent"] is True and h["from"] == tgbot.LENT and h["bot"] == "bina_group_bot" and h["ready"]
      and h["group"]["title"] == "Bina Solutions Main", h)
check("the bot: the token is in no answer of the app", "GROUPS" not in json.dumps(h))
STATE["settings"] = 503
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
check("the bot: the group app restarting (503) keeps the lent bot — no «disconnected», no flapping",
      app.BOT.lent and app.BOT.token == "GROUPS", app.BOT.health())
STATE["settings"] = 200

# ── a stranger presses «בקש אישור» on the gate's card: the request lands in the group ──
ip = "198.51.100.9"
n0 = len(CALLS)
app.on_gate(0, {"kind": "request", "ip": ip})
sends = [b for c, p, b in CALLS[n0:] if p.endswith("/sendMessage")]
s = sends[0] if sends else {}
buttons = [b["callback_data"] for b in (s.get("reply_markup") or {}).get("inline_keyboard", [[]])[0]]
check("a request: it lands in the DGO's group, through the group's bot, with «sec:» buttons",
      len(sends) == 1 and str(s.get("chat_id")) == "-1001234567890"
      and any(p == "/botGROUPS/sendMessage" for c, p, b in CALLS[n0:])
      and buttons == [f"sec:ok:{ip}", f"sec:no:{ip}"] and not tgbot._EMOJI.search(s.get("text", "")), s)

# ── the relay hands back the tap ──
msg = {"message_id": 901, "chat": {"id": -1001234567890, "type": "supergroup"}, "text": s.get("text", "")}
forged = asyncio.run(app.telegram_callback(Req({"id": "forged", "from": {"id": 5, "first_name": "Eve"},
                                                "data": f"sec:ok:{ip}", "message": msg})))
check("a forged tap (an id Telegram never issued) approves nothing",
      forged == {"ok": False, "why": "unconfirmed"} and not any(r["value"] == ip for r in app.store.rules("allow")), forged)
ok = asyncio.run(app.telegram_callback(Req({"id": "real-1", "from": {"id": 5, "first_name": "Dana", "username": "dana"},
                                            "data": f"sec:ok:{ip}", "message": msg})))
rules = [r for r in app.store.rules("allow") if r["value"] == ip]
edits = tg("editMessageText")
check("the relay's tap: the address is approved for 24 hours, by whoever pressed",
      ok == {"ok": True, "why": ""} and len(rules) == 1 and float(rules[0]["until"]) > 0
      and "Dana (@dana)" in (rules[0].get("note") or ""), (ok, rules))
check("the relay's tap: the group's message says who approved",
      edits and "Dana (@dana)" in edits[-1][1].get("text", "") and str(edits[-1][1].get("chat_id")) == "-1001234567890",
      edits[-1:] if edits else None)
try:
    asyncio.run(app.telegram_callback(Req(ValueError("no json"))))
    check("a body that is not JSON is refused", False)
except fastapi.HTTPException as e:
    check("a body that is not JSON is refused", e.status_code == 400, e.detail)
try:
    asyncio.run(app.telegram_callback(Req({"id": "real-2", "data": f"sec:ok:{ip}", "message": msg},
                                          headers={"x-dgo-office": "hp-laptop"})))
    check("a linked office cannot hand a tap in", False)
except fastapi.HTTPException as e:
    check("a linked office cannot hand a tap in", e.status_code == 403, e.detail)

# ── the day's account is not posted twice: the group's «door-daily» brings it ──
n0 = len(CALLS)
app.DIGEST_HOUR, app.DIGEST_MINUTE = 0, 0
app.store.put("digest_day", "")
app.digest_tick()
check("the day's account: not posted through the group's bot (its «door-daily» report brings it)",
      app.store.get("digest_day") and not any(p.endswith("/sendMessage") for c, p, b in CALLS[n0:]), CALLS[n0:])

# ── pairing is refused while lent ──
try:
    app.telegram_pair(Req())
    check("pairing is refused while the group's bot is lent", False)
except fastapi.HTTPException as e:
    check("pairing is refused while the group's bot is lent", e.status_code == 409 and e.detail.get("error") == "lent",
          e.detail)

# ── the Shabbat clock ──
check("the Shabbat clock: not Shabbat → not quiet", app.in_shabbat() is False)
clock = app._SHABBAT["window"].__globals__      # the loaded clock's own module: its SAY says «now»
clock["SAY"]["now"] = True
check("the Shabbat clock: inside Shabbat → quiet", app.in_shabbat() is True)
n0 = len(CALLS)
app.BOT.send("⚠️ תעודת HTTPS פגה בעוד 3 ימים: x")
s = [b for c, p, b in CALLS[n0:] if p.endswith("/sendMessage")]
check("the Shabbat clock: what goes into the group inside Shabbat is silent", s and s[0].get("disable_notification") is True, s)
clock["SAY"]["now"] = False
app._SHABBAT.clear()
app.SHABBAT_CLOCK = os.path.join(ROOT, "none.py")
check("the Shabbat clock: no clock mounted → never quiet, never an error", app.in_shabbat() is False)

# ── a filled slot wins, unchanged ──
STATE["slot"] = "OWN"
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
h = app.telegram_get()
check("a filled slot is the way again: this app's own bot, nothing lent", h["lent"] is False and h["from"] == "connections"
      and h["bot"] == "office_bot", h)

# ── …but the GROUP's bot typed in the slot is still one bot: lent, never polled (DGO-4636) ──
STATE["slot"] = "GROUPS"
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
h, n0 = app.telegram_get(), len(CALLS)
check("the slot holds the group's own bot: it is lent, into the group's own group", h["lent"] is True and h["ready"]
      and h["bot"] == "bina_group_bot" and h["group"]["title"] == "Bina Solutions Main", h)
check("…and it is never polled: the group's relay is its one reader",
      app.BOT.poll(lambda *a: None) is False and not any("/getUpdates" in p for c, p, b in CALLS[n0:]), CALLS[n0:])
STATE["settings"] = 503
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
check("…while the group app restarts it stays lent, and is asked again within the minute",
      app.BOT.lent and app.BOT.token == "GROUPS" and app.TG_LEASE["at"] == 0.0, app.BOT.health())


def started():
    """This app just started: no bot yet, and what it kept is in its store."""
    app.BOT.token, app.BOT.me, app.BOT.lent = "", {}, {}
    app.TG_LEASE["at"] = 0.0
    app.BOT.refresh()


n0 = len(CALLS)
started()
check("…and at a start before the group app answers, the group's bot is not taken for this app's own, nor polled",
      not app.BOT.token and app.BOT.poll(lambda *a: None) is False and app.TG_LEASE["at"] == 0.0
      and not any("/getUpdates" in p for c, p, b in CALLS[n0:]), (app.BOT.health(), CALLS[n0:]))
STATE["settings"] = 200
app.BOT.refresh()
check("…and once it answers, it is lent", app.BOT.lent and app.BOT.token == "GROUPS", app.BOT.health())
STATE["slot"] = "OWN"
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
STATE["settings"] = 503
started()
check("a token already found to be this app's own works at a start with the group app down",
      app.BOT.token == "OWN" and not app.BOT.lent, app.BOT.health())
STATE["settings"], STATE["slot"] = 200, "OWN"
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
STATE["slot"] = ""
app.TG_LEASE["at"] = 0.0
app.GROUP_APP_URL = "http://127.0.0.1:9"
app.BOT.refresh()
check("…and emptied again while the group app does not answer, the own token is let go (never kept)",
      not app.BOT.token and not app.BOT.lent, app.BOT.health())
app.GROUP_APP_URL = ""
STATE["slot"] = "OWN"
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
STATE["slot"] = ""
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
check("…and on an office with no group app at all, the same", not app.BOT.token and not app.BOT.lent, app.BOT.health())

# ── an office with no group asks a linked office's group: only reads cross the link ──
# (the link is `herd.each`, faked: what the other office's GET answered, as its door would hand it)
LINK = {"asks": [], "decisions": []}
app.herd.each = lambda alias, path: (
    [{"ok": True, "office": "vps1", "label": "vps1", "data": {"office": "vps1", "asks": list(LINK["asks"])}}]
    if path == "/api/herd/asks" else
    [{"ok": True, "office": "hp-laptop", "label": "המחשב הלבן", "data": {"decisions": list(LINK["decisions"])}}])

check("herd: this office has no bot now", not app.BOT.ready(), app.BOT.health())
ip2, ip3 = "198.51.100.44", "198.51.100.45"
app.on_gate(0, {"kind": "request", "ip": ip2})
asks = app.herd_asks_get(Req(headers={"x-dgo-office": "hp-laptop"}))["asks"]
check("herd (vps1's side): a request with no group of its own is kept and shown to the herd, with an id of its own",
      [a["ip"] for a in asks] == [ip2] and asks[0]["where"] and "בקש אישור" in asks[0]["why"]
      and len(asks[0].get("id") or "") == 12, asks)
app.on_gate(0, {"kind": "request", "ip": ip3})
id2, id3 = (app.store.get("herd_asks")[x]["id"] for x in (ip2, ip3))
LINK["decisions"] = [{"ip": ip3, "id": "an-earlier-request", "verb": "ok", "by": "x", "at": 9e12},  # not THIS request
                     {"ip": "198.51.100.99", "id": id2, "verb": "ok", "by": "x", "at": 1.0},      # never asked here
                     "not a decision", {"ip": None},                                               # a peer's junk
                     {"ip": ip2, "id": id2, "verb": "ok", "by": "שלמה (@solomon)", "at": 1.0}]     # its clock: no matter
app.herd_decisions()
allowed = {r["value"]: r for r in app.store.rules("allow")}
check("herd (vps1's side): the group's «אשר» approves HERE, by its own act, and says whose group decided — matched "
      "by the request's id, whatever the other office's clock says",
      ip2 in allowed and "המחשב הלבן" in allowed[ip2]["note"] and "שלמה" in allowed[ip2]["note"]
      and ip2 not in (app.store.get("herd_asks") or {}), allowed.get(ip2))
check("herd (vps1's side): an answer to an earlier request, or for an address never asked, or junk, approves nothing",
      ip3 not in allowed and "198.51.100.99" not in allowed and ip3 in (app.store.get("herd_asks") or {}), allowed)
app.HERD_APPROVERS = {"macbook"}
LINK["decisions"] = [{"ip": ip3, "id": id3, "verb": "ok", "by": "x", "at": 1.0}]
app.herd_decisions()
check("herd (vps1's side): with its approvers named, another office's answer approves nothing, and it reads no asks",
      ip3 not in {r["value"] for r in app.store.rules("allow")}
      and app.herd_asks_get(Req(headers={"x-dgo-office": "hp-laptop"}))["asks"] == [])
app.HERD_APPROVERS = set()
LINK["decisions"] = [{"ip": ip3, "id": id3, "verb": "no", "by": "שלמה", "at": 1.0}]
app.herd_decisions()
check("herd (vps1's side): «התעלם» there is «not this month» here", app.store.get(f"tg_no:{ip3}")
      and ip3 not in (app.store.get("herd_asks") or {}), app.store.get(f"tg_no:{ip3}"))

# the HP's side: its bot works (the group's, lent) — it reads vps1's requests and puts them in its group
app.GROUP_APP_URL = real
app.TG_LEASE["at"] = 0.0
app.BOT.refresh()
check("herd (the HP's side): the bot works here", app.BOT.ready() and app.BOT.lent, app.BOT.health())
check("herd: an office with a bot asks nobody", app.herd_asks_get(Req(headers={"x-dgo-office": "vps1"}))["asks"] == [])
ip5 = "203.0.113.5"
real_each = app.herd.each
app.herd.each = lambda alias, path: [{"ok": True, "office": "x", "label": "x", "data": ["not", "a", "dict"]},
                                     {"ok": True, "office": "y", "label": "y", "data": {"asks": ["junk", {"ip": 5}]}}]
try:
    app.herd_post()
    check("herd (the HP's side): a linked office's junk answer is passed over, never a fault", True)
except Exception as e:                                       # noqa: BLE001
    check("herd (the HP's side): a linked office's junk answer is passed over, never a fault", False, repr(e))
app.herd.each = real_each
LINK["asks"] = [{"ip": ip5, "id": "a1b2c3", "where": "Paris · צרפת · OVH",
                 "why": "לחצו «בקש אישור» בכרטיס של שער הכתובות", "at": 1000.0}]
n0 = len(CALLS)
app.herd_post()
sends = [b for c, p, b in CALLS[n0:] if p.endswith("/sendMessage")]
s = sends[0] if sends else {}
kb = [b["callback_data"] for b in (s.get("reply_markup") or {}).get("inline_keyboard", [[]])[0]]
check("herd (the HP's side): vps1's request is in this group, named by its office, its buttons for vps1",
      len(sends) == 1 and "vps1" in s.get("text", "") and ip5 in s.get("text", "")
      and kb == [f"sec:hok:vps1:{ip5}", f"sec:hno:vps1:{ip5}"], s)
n0 = len(CALLS)
app.herd_post()
check("herd (the HP's side): the same request is put in the group once",
      not any(p.endswith("/sendMessage") for c, p, b in CALLS[n0:]))
LINK["asks"] = [dict(LINK["asks"][0], id="d4e5f6")]
app.herd_post()
check("herd (the HP's side): a new request of the same address is a new message",
      sum(1 for c, p, b in CALLS[n0:] if p.endswith("/sendMessage")) == 1)
LINK["asks"] = [{"ip": "2001:db8:aaaa:bbbb:cccc:dddd:eeee:ffff", "id": "z1", "where": "", "why": "", "at": 1.0}]
app.herd.each = lambda alias, path: ([{"ok": True, "office": "a-very-long-office-name", "label": "x",
                                       "data": {"asks": list(LINK["asks"])}}] if path == "/api/herd/asks" else [])
n0 = len(CALLS)
app.herd_post()
check("herd: a request whose button would pass Telegram's 64 bytes is not sent with a broken button",
      not any(p.endswith("/sendMessage") for c, p, b in CALLS[n0:]))
app.herd.each = real_each
msg5 = {"message_id": 905, "chat": {"id": -1001234567890, "type": "supergroup"}, "text": "בקשת אישור לשער הכתובות · vps1"}
r = asyncio.run(app.telegram_callback(Req({"id": "real-9", "from": {"id": 5, "first_name": "שלמה", "username": "solomon"},
                                           "data": f"sec:hok:vps1:{ip5}", "message": msg5})))
check("herd (the HP's side): «אשר» on vps1's request is kept for vps1 — nothing of vps1 is written from here",
      r == {"ok": True, "why": ""} and (app.store.get("herd_dec:vps1") or {}).get(ip5, {}).get("verb") == "ok"
      and ip5 not in {x["value"] for x in app.store.rules("allow")}, (r, app.store.get("herd_dec:vps1")))
got = app.herd_decisions_get(Req(headers={"x-dgo-office": "vps1"}))["decisions"]
check("herd: vps1 reads its answer — the office the door stamped — with its request's own id echoed back",
      [(d["ip"], d.get("id")) for d in got] == [(ip5, "d4e5f6")], got)
check("herd: another office reads none of vps1's answers, and a caller from inside the office none at all",
      app.herd_decisions_get(Req(headers={"x-dgo-office": "macbook"}))["decisions"] == []
      and app.herd_decisions_get(Req(headers={}))["decisions"] == [])
check("herd: a press on a request this group never got is not taken",
      app.herd_tap("hok", "vps1:203.0.113.200", "x") is None and app.herd_tap("hok", "vps1:not-an-ip", "x") is None)

SRV.shutdown()
if FAILS:
    print(f"test_group_bot: FAIL — {len(FAILS)}: " + "; ".join(FAILS))
    sys.exit(1)
print("test_group_bot: all passed")
