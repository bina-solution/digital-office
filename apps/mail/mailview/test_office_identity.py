"""test_office_identity — the office's sign-in opens mail as the person (DGO-3561, context/dgo/office-accounts.md).

    python3 apps/mail/mailview/test_office_identity.py

The contract's six, asked of office_identity.py with a real HTTP provider in this process (forward-auth's answer: 200
and the identity headers for a cookie it knows, 302 for any other) and mailapi's own-mailbox answer stood in:
an undeclared office account opens its OWN mailbox, made through mailapi by its uid; `people` is never the main
account, not even under the owner's name; a declared account still opens the main account; the same browser is
found again (asked once a minute, not per call) and a returning account gets the same mailbox; a removed mailbox is
not restored and its account is not opened as the main one instead; a forged header never signs in. And what an own
mailbox may do: its own connection only, none of the office's mail management. Standard library only.
"""
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import office_identity as oi  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


# ── a provider that answers like forward-auth's /auth/traefik ─────────────────────────────────────
PEOPLE = {
    "dgo_session=owner": {"username": "akadmin", "uid": "u-owner", "groups": "admins", "name": "Owner"},
    "dgo_session=boss2": {"username": "rivka", "uid": "u-rivka", "groups": "admins", "name": "Rivka"},
    "dgo_session=dana": {"username": "dana", "uid": "u-dana", "groups": "people", "name": "דנה כהן"},
    "dgo_session=fake-owner": {"username": "akadmin", "uid": "u-fake", "groups": "people", "name": "x"},
    "dgo_session=nouid": {"username": "ghost", "uid": "", "groups": "people", "name": "g"},
}
ASKED = []


class Provider(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        cookie = self.headers.get("Cookie") or ""
        ASKED.append({"cookie": cookie, "uri": self.headers.get("X-Forwarded-Uri"),
                      "forged": self.headers.get("X-authentik-username")})
        who = PEOPLE.get(cookie)
        if not who:
            self.send_response(302)
            self.send_header("Location", "https://auth.office.test/login")
            self.end_headers()
            return
        self.send_response(200)
        for k, v in who.items():
            # forward-auth writes UTF-8; http.client reads header bytes as Latin-1 — the bridge undoes that
            self.send_header("X-authentik-" + k, v.encode("utf-8").decode("latin-1"))
        self.send_header("X-authentik-email", who["username"] + "@mail.example")
        self.end_headers()

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider)
threading.Thread(target=server.serve_forever, daemon=True).start()
OUTPOST = "http://127.0.0.1:%d/auth/traefik" % server.server_address[1]

MAP = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
MAP.write(open(os.path.join(HERE, "office-identity.json"), encoding="utf-8").read())   # the shipped declaration
MAP.close()

MADE = {}         # account → (status, body) mailapi would answer
MAKES = []


def make(account, local, name):
    MAKES.append((account, local, name))
    return MADE.get(account) or (201, {"connection_id": "mail_imap_local-" + local, "address": local + "@office.test",
                                       "profile": local})


NOW = [1000.0]


def door(groups_count=True):
    cfg = {"outpost": OUTPOST, "groups_count": groups_count, "map_file": MAP.name, "timeout": 4, "ttl": 60}
    return oi.Door(cfg, ask=lambda c, h, p: oi.ask_provider(OUTPOST, c, h, p, 4), make=make, clock=lambda: NOW[0])


D = door()
own_dana = oi.own_username("u-dana")

# ── an undeclared account gets its own mailbox ───────────────────────────────────────────────────
who = D.who("dgo_session=dana; theme=dark", "mail.office.test")
check(who == oi.own("mail_imap_local-dana", "dana@office.test", "dana"), "an invited account opens its OWN mailbox")
check(MAKES[-1] == (own_dana, "dana", "דנה כהן"),
      "…asked of mailapi by its uid's digest, its sign-in name and its display name (UTF-8 kept)")
check(own_dana == "dgo-own-" + hashlib.sha256(b"u-dana").hexdigest()[:40], "the account id is the contract's shape")
check(ASKED[-1]["cookie"] == "dgo_session=dana", "only the office's own cookie is passed to the provider")
check(ASKED[-1]["uri"] == "/", "the question names no URI the provider could spend a sign-in code from")

# ── `people` is never the main one ───────────────────────────────────────────────────────────────
who = D.who("dgo_session=fake-owner")
check(who["kind"] == "own", "an invited person named «akadmin» is not the owner: their own mailbox, not the main one")

# ── a declared account still maps ────────────────────────────────────────────────────────────────
n = len(MAKES)
check(D.who("dgo_session=owner") == oi.main(), "the owner (by name) opens the main account")
check(D.who("dgo_session=boss2") == oi.main(), "an admin (by group, forward-auth) opens the main account")
check(len(MAKES) == n, "…and no mailbox is made for either")
check(door(groups_count=False).who("dgo_session=boss2")["kind"] == "own",
      "on an authentik office a group is no identity: an admin the map does not name gets their own mailbox")

# ── found again ──────────────────────────────────────────────────────────────────────────────────
asked = len(ASKED)
again = D.who("dgo_session=dana")
check(again["connection_id"] == "mail_imap_local-dana" and len(ASKED) == asked,
      "the same browser within a minute: the same mailbox, the provider not asked again")
NOW[0] += 61
MADE[own_dana] = (200, {"connection_id": "mail_imap_local-dana", "address": "dana@office.test", "profile": "dana"})
again = D.who("dgo_session=dana")
check(again["connection_id"] == "mail_imap_local-dana" and len(ASKED) == asked + 1,
      "a minute later the provider is asked again, and mailapi finds the same mailbox")

# ── a removed one is not restored ────────────────────────────────────────────────────────────────
NOW[0] += 61
MADE[own_dana] = (410, {"error": "התיבה של החשבון הזה הוסרה, ואינה נוצרת מחדש מעצמה.", "removed": True})
who = D.who("dgo_session=dana")
check(who["kind"] == "refused" and who["status"] == 410, "a removed mailbox: refused (410), not made again")
check(oi.gate(who, "GET", "/api/messages")[0] == 410, "…and no mail opens — not the main account in its place")
MADE[own_dana] = (409, {"error": "הכתובת dana@office.test כבר שייכת לתיבה אחרת", "taken": True})
NOW[0] += 61
who = D.who("dgo_session=dana")
check(who["kind"] == "refused" and who["status"] == 409 and "dana@" in who["error"],
      "an address another mailbox holds: refused with mailapi's own sentence, never the main account")
NOW[0] += 61
MADE.pop(own_dana)
MADE[own_dana] = (0, {"error": "connection refused"})
who = D.who("dgo_session=dana")
check(who["kind"] == "refused" and who["status"] == 503, "mailapi away: refused (503), never the main account")
MADE[own_dana] = (200, {"connection_id": "mail_imap_local-dana", "address": "dana@office.test"})
check(D.who("dgo_session=dana")["kind"] == "own", "…and a 503 is not kept: the next request asks again")
check(D.who("dgo_session=nouid")["status"] == 403, "an account with no uid: refused, no mailbox made for it")

# ── a forged header never signs in ───────────────────────────────────────────────────────────────
NOW[0] += 61
OWNER_SAYS = {"username": "akadmin", "groups": "admins", "uid": "u-owner"}
DANA_SAYS = {"username": "dana", "groups": "people", "uid": "u-dana"}
who = D.who("dgo_session=dana", claimed=OWNER_SAYS)
check(who["kind"] == "own" and who["connection_id"] == "mail_imap_local-dana",
      "a real cookie with forged owner headers: the cookie's person, never the main account")
n = len(MAKES)
check(oi.office_cookies("dgo_session=dana; x-authentik-username=akadmin; authentik_proxy_1=z")
      == "dgo_session=dana; authentik_proxy_1=z", "nothing but the office's cookies is passed to the provider")
# a request no cookie of this office vouches for (another container, a link's door, the phone's core, sign-in off)
check(D.who("") == oi.main() and D.who("theme=dark") == oi.main(),
      "no office cookie and nothing claimed: the main account it always had")
check(D.who("", claimed=OWNER_SAYS) == oi.main(), "…and the owner arriving that way (a link's door) keeps it")
for cookie, label in (("", "no office cookie"), ("dgo_session=forged", "a cookie the provider does not know")):
    who = D.who(cookie, claimed=DANA_SAYS)
    check(who["kind"] == "refused" and who["status"] == 403,
          f"{label}, claiming an invited person: refused — not the main account")
    who = D.who(cookie, claimed={"username": "rivka"})
    check(who["kind"] == "refused", f"{label}, claiming someone the declaration does not name: refused")
check(len(MAKES) == n, "headers never make or open anyone's own mailbox: mailapi was not asked once")
check(D.who("dgo_session=forged") == oi.main() and len(MAKES) == n,
      "a cookie the provider does not know, claiming nothing: no more than a bare request — the main account")

# ── the provider away: refused, not the main account ──────────────────────────────────────────────
dead = oi.Door({"outpost": "http://127.0.0.1:9/auth/traefik", "groups_count": True, "map_file": MAP.name,
                "timeout": 1, "ttl": 60}, make=make)
who = dead.who("dgo_session=dana", claimed=DANA_SAYS)
check(who["kind"] == "refused" and who["status"] == 503,
      "a provider that cannot be asked, for an invited person: refused (503) — not the main account")
check(dead.who("dgo_session=owner", claimed=OWNER_SAYS) == oi.main(),
      "…for the owner, as the edge wrote it: the main account, mail does not stop with the provider")
check(dead.who("dgo_session=dana") == oi.main(), "…with nothing said at all: no more than a bare request")

# ── one question per browser ─────────────────────────────────────────────────────────────────────
import time as _time  # noqa: E402
calls = {"ask": 0, "make": 0}


def slow_ask(c, h, p):
    calls["ask"] += 1
    _time.sleep(0.3)
    return PEOPLE.get(c)


def slow_make(a, l, n):
    calls["make"] += 1
    return 201, {"connection_id": "mail_imap_local-x", "address": "dana@office.test", "profile": "dana"}


one = oi.Door({"outpost": "-", "groups_count": True, "map_file": MAP.name, "timeout": 1, "ttl": 60},
              ask=slow_ask, make=slow_make)
answers = []
burst = [threading.Thread(target=lambda: answers.append(one.who("dgo_session=dana"))) for _ in range(5)]
for t in burst:
    t.start()
for t in burst:
    t.join()
check(calls == {"ask": 1, "make": 1} and all(a["connection_id"] == "mail_imap_local-x" for a in answers),
      "five parallel calls of one browser's first load: one question to the provider, one to mailapi")

# ── what an own mailbox may do here ───────────────────────────────────────────────────────────────
mine = oi.own("mail_imap_local-dana", "dana@office.test")
for method, path in (("GET", "/api/messages"), ("GET", "/api/message/12"), ("POST", "/api/send"),
                     ("POST", "/api/mark"), ("GET", "/api/connections"), ("GET", "/api/account")):
    check(oi.gate(mine, method, path) is None, f"an own mailbox may {method} {path}")
for method, path in (("GET", "/api/mailboxes"), ("POST", "/api/mailboxes"), ("POST", "/api/connections/select"),
                     ("POST", "/api/connections"), ("DELETE", "/api/connections/x"), ("PUT", "/api/organizer/defaults"),
                     ("GET", "/api/setup/status"), ("GET", "/oauth/google/start"), ("GET", "/api/some-new-route"),
                     ("GET", "/api/organizer/defaults"), ("GET", "/api/label-map")):
    check(oi.gate(mine, method, path)[0] == 403, f"an own mailbox may not {method} {path}")
check(oi.gate(oi.main(), "POST", "/api/connections/select") is None, "the main account keeps every route")
check(oi.pinned(mine, None) == ("mail_imap_local-dana", None), "an own mailbox acts on its own connection")
check(oi.pinned(mine, "mail_imap_local-dana") == ("mail_imap_local-dana", None), "…named or not")
check(oi.pinned(mine, "mail_imap_app_password-env")[1], "another mailbox named by the screen is refused")
check(oi.pinned(oi.main(), "mail_imap_app_password-env") == (None, None), "the main account's choice stands")

# ── the declaration ───────────────────────────────────────────────────────────────────────────────
pairs = oi.parse_map(json.dumps({"users": [{"office": ["a"], "mail": "main"}, {"office": ["b"], "mail": "hello"},
                                           {"groups": ["people"], "mail": "main"}]}))
check(pairs == [{"office": ["a"], "groups": []}, {"office": [], "groups": ["people"]}],
      "only `mail: main` is read: a declaration cannot hand one person another's mailbox")
check(not oi.declared_main(pairs, {"username": "x", "groups": "people"}, True), "`people` never maps, even declared")
bad = oi.Door({"outpost": OUTPOST, "groups_count": True, "map_file": "/nonexistent.json", "timeout": 1, "ttl": 60},
              ask=lambda c, h, p: oi.ask_provider(OUTPOST, c, h, p, 4), make=make)
check(bad.who("dgo_session=boss2") == oi.main(), "an unreadable declaration: the office's other accounts keep the "
      "main account, as before the bridge")
check(bad.who("dgo_session=dana")["kind"] == "own" and bad.who("", claimed=DANA_SAYS)["kind"] == "refused",
      "…and an invited person is still never the main account")

server.shutdown()
os.unlink(MAP.name)
print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
