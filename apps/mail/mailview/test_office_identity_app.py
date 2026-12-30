"""test_office_identity_app — mailview acts as the person the office's sign-in names (DGO-3561).

    python3 apps/mail/mailview/test_office_identity_app.py        (flask + requests: the mail's image has them)

office_identity.py's decisions, as app.py carries them through Flask: the gate runs before every /api/ call; an own
mailbox's every op travels with ITS connection, whatever the screen or the shared pointer names; the account list
shows it alone; another mailbox named by the screen and the office's mail management are refused before anything
reaches mailapi; its messages are asked about no document; a forged X-authentik header changes nothing; the owner
keeps the pointer's account; a refused browser opens no mail. The provider and mailapi are replaced (`DOOR`, `_HTTP`).
"""
import os
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import app  # noqa: E402
import office_identity as oi  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


PEOPLE = {"dgo_session=dana": {"username": "dana", "uid": "u-dana", "groups": "people", "name": "Dana"},
          "dgo_session=owner": {"username": "akadmin", "uid": "u-owner", "groups": "admins", "name": "Owner"}}
CONNS = {"active": "mail_imap_app_password-env", "connections": [
    {"id": "mail_imap_app_password-env", "protocol": "mail_imap_app_password", "account_hint": "person115@example.com"},
    {"id": "mail_imap_local-7", "protocol": "mail_imap_local", "account_hint": "dana@office.test"}]}
CALLS = []


class Resp:
    def __init__(self, doc, code=200):
        self.status_code, self._doc, self.headers, self.text = code, doc, {"content-type": "application/json"}, ""

    def json(self):
        return self._doc

    def raise_for_status(self):
        pass


class FakeHTTP:
    def get(self, url, params=None, timeout=None, **kw):
        CALLS.append(("GET", url, None))
        return Resp(CONNS if url.endswith("/connections") else {"found": 1, "docs": ["main's"]})

    def request(self, method, url, json=None, timeout=None):
        CALLS.append((method, url, json))
        if url.endswith("/connections"):
            return Resp(CONNS)
        return Resp({"messages": [], "total": 0, "labels": []})


app._HTTP = FakeHTTP()
app.N8N = "http://n8n.invalid"
app.DOOR = oi.Door({"outpost": "-", "groups_count": True, "map_file": os.path.join(HERE, "office-identity.json"),
                    "timeout": 1, "ttl": 60},
                   ask=lambda cookies, host, proto: PEOPLE.get(cookies),
                   make=lambda account, local, name: (200, {"connection_id": "mail_imap_local-7",
                                                            "address": "dana@office.test", "profile": local}))


def browser(session):
    """One browser holding the office's cookie (the test client sends only cookies it set itself)."""
    client = app.app.test_client()
    client.set_cookie("dgo_session", session)
    return client


dana, owner, stolen = browser("dana"), browser("owner"), browser("stolen")
FORGED = {"X-authentik-username": "akadmin", "X-authentik-groups": "admins"}


def ops():
    return [x for x in CALLS if "/connections" not in x[1]]


# ── an own mailbox: pinned ────────────────────────────────────────────────────────────────────────
CALLS.clear()
r = dana.get("/api/messages", headers=FORGED)
search = [x for x in ops() if x[1].endswith("/search")]
check(r.status_code == 200 and search and search[0][2].get("connection_id") == "mail_imap_local-7",
      "an invited person's list is read from their own mailbox — the forged admin header changes nothing")
r = dana.get("/api/connections", headers=FORGED)
d = r.get_json()
check(d == {"active": "mail_imap_local-7", "connections": [CONNS["connections"][1]]},
      "the account list shows their own mailbox alone, as the active one")
r = dana.get("/api/account", headers=FORGED)
check(r.get_json().get("user") == "dana@office.test", "the account line says their own address")
CALLS.clear()
r = dana.get("/api/messages?connection_id=mail_imap_app_password-env", headers=FORGED)
check(r.status_code == 403 and not ops(), "naming the owner's mailbox is refused, and mailapi is never asked")
r = dana.post("/api/send", json={"to": "x@y.z", "subject": "s", "body": "b",
                                "connection_id": "mail_imap_app_password-env"}, headers=FORGED)
check(r.status_code == 403 and not ops(), "…nor can a send go out as the owner's mailbox")
r = dana.post("/api/connections/select", json={"id": "mail_imap_app_password-env"}, headers=FORGED)
check(r.status_code == 403 and not CALLS, "moving the shared pointer is refused before anything is asked")
r = dana.get("/api/mailboxes", headers=FORGED)
check(r.status_code == 403, "the office's mailbox list is not theirs to read")
CALLS.clear()
r = dana.get("/api/doc-context/5", headers=FORGED)
check(r.get_json() == {"found": 0, "docs": []} and not CALLS, "their messages are asked about no document")

# ── the owner: as before ──────────────────────────────────────────────────────────────────────────
CALLS.clear()
r = owner.get("/api/messages")
search = [x for x in ops() if x[1].endswith("/search")]
check(search and search[0][2].get("connection_id") == "mail_imap_app_password-env",
      "the owner's list is read from the account the shared pointer names")
r = owner.get("/api/connections")
check(len(r.get_json()["connections"]) == 2, "the owner's account bar lists every mailbox")

# ── a connection smuggled into a path, and the account line asked about another mailbox ─────────────
SMUGGLED = "1%26connection_id%3Dmail_imap_app_password-env"
for path in (f"/api/message/{SMUGGLED}", f"/api/attachment/{SMUGGLED}/0", f"/api/thread/{SMUGGLED}"):
    CALLS.clear()
    r = dana.get(path)
    named = [urllib.parse.parse_qs(urllib.parse.urlsplit(x[1]).query).get("connection_id") for x in ops()]
    check(named and all(n == ["mail_imap_local-7"] for n in named),
          f"{path.split('/')[2]}: an id carrying «&connection_id=…» still reads their own mailbox only")
CALLS.clear()
r = dana.get("/api/account?connection_id=mail_imap_app_password-env")
check(r.status_code == 403 and "owner@" not in r.get_data(as_text=True),
      "the account line asked about the owner's mailbox: 403, and the owner's address is not said")

# ── no cookie of this office: what the request says can only take the main account away ─────────────
nocookie = app.app.test_client()
CALLS.clear()
r = nocookie.get("/api/messages", headers={"X-authentik-username": "dana", "X-authentik-groups": "people",
                                           "X-authentik-uid": "u-dana"})
check(r.status_code == 403 and not ops(),
      "the phone's core (no cookie) naming an invited person: refused, no mailbox read, none made")
r = nocookie.get("/api/messages", headers=FORGED)
search = [x for x in ops() if x[1].endswith("/search")]
check(search and search[0][2].get("connection_id") == "mail_imap_app_password-env",
      "a link's door naming the owner, with no cookie: the main account, as before")

# ── a cookie this office does not know ────────────────────────────────────────────────────────────
CALLS.clear()
r = stolen.get("/api/account", headers={"X-authentik-username": "dana", "X-authentik-groups": "people"})
check(r.status_code == 403 and r.get_json().get("error") and not CALLS,
      "a cookie the office does not know, saying it is an invited person: 403 in words, no mail read")
check(stolen.get("/").status_code == 200, "the page itself is served as before")

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
