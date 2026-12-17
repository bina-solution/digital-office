"""«חשבונות»' API end to end, behind the office's real door (platform-base/forward-auth/signin.py) — DGO-2632.

  * who may call: nobody without a token or a session (401); a person who is not an admin (403); an admin reads
    the screen and the accounts and changes links — as JSON exactly (a form post, 415), from the app's own page (a
    sibling host's request, 403); the token can; the CLI's loopback is off here (ACCOUNTS_TRUST_LOOPBACK=0);
  * the roster: the sign-in's accounts (asked with this app's token, never anything else), this app's links and the
    entities, joined; the office's agent apart; a sign-in that does not answer leaves the links listed and says so;
  * a link: only to a person «ישויות» knows (an organization, an unknown id — refused), never a bad name; removing
    it removes the link only; every change is in the history with who made it.

    python3 apps/accounts/tests/test_api.py      (in the app's image: fastapi + uvicorn; signin.py on the path)
"""
from __future__ import annotations

import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAIL: list = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


SEEN = {"signin_auth": [], "entities_auth": []}
SIGNIN_UP = {"on": True}
SIGNIN = {"roads": {"mail": False, "telegram": True}, "invites": [], "accounts": [
    {"name": "akadmin", "display": "x", "email": "person8@example.com", "uid": "u1", "role": "admin", "usable": True,
     "codes": {"mail": False, "telegram": True}},
    {"name": "agent", "display": "a", "email": "agent@office.local", "uid": "a1", "role": "agent", "usable": False,
     "codes": {"mail": False, "telegram": False}}]}
ENTS = {"ent_310248f43bb9": {"id": "ent_310248f43bb9", "kind": "person", "name": "ישראל ישראלי", "archived": False,
                             "fields": {"email": "person8@example.com", "mobile": "050-0000001", "telegram": "249080408"}},
        "ent_aaaaaaaaaaaa": {"id": "ent_aaaaaaaaaaaa", "kind": "organization", "name": "בינה סולושנס", "archived": False, "fields": {}}}


class Office(http.server.BaseHTTPRequestHandler):
    """forward-auth's /whoami and /api/accounts, and «ישויות»' /api/entities, as the app asks them."""

    def _json(self, code, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        if p.path == "/whoami":
            who = {"dgo_session=admin": ("owner", ["admins"]), "dgo_session=staff": ("staff", [])}.get(self.headers.get("Cookie", ""))
            return self._json(200, {"signed_in": True, "username": who[0], "groups": who[1]}) if who else self._json(401, {})
        if p.path == "/api/accounts":
            SEEN["signin_auth"].append(self.headers.get("authorization"))
            return self._json(200, SIGNIN) if SIGNIN_UP["on"] else self._json(502, {})
        if p.path == "/api/entities":
            SEEN["entities_auth"].append(self.headers.get("authorization"))
            q = urllib.parse.parse_qs(p.query)
            return self._json(200, {"entities": [{"id": e["id"], "name": e["name"], "key": ""} for e in ENTS.values()
                                                 if e["kind"] == (q.get("kind") or [""])[0]]})
        if p.path.startswith("/api/entities/"):
            e = ENTS.get(p.path.rsplit("/", 1)[1])
            return self._json(200, e) if e else self._json(404, {"detail": "no such entity"})
        self._json(404, {})

    def log_message(self, *a):
        pass


op = free_port()
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", op), Office).serve_forever, daemon=True).start()
os.environ.update(ACCOUNTS_DATA=tempfile.mkdtemp(prefix="accounts-"), ACCOUNTS_API_TOKEN="tok-acc",
                  ENTITIES_API_TOKEN="tok-ent", ACCOUNTS_TRUST_LOOPBACK="0",
                  ACCOUNTS_WHOAMI_URL=f"http://127.0.0.1:{op}/whoami",
                  ACCOUNTS_SIGNIN_URL=f"http://127.0.0.1:{op}/api/accounts", ENTITIES_URL=f"http://127.0.0.1:{op}",
                  no_proxy="127.0.0.1,localhost", NO_PROXY="127.0.0.1,localhost")
sys.path.insert(0, str(HERE.parent))
for _up in HERE.parents:                                  # signin.py: the tree's copy; in the app's image, /opt/dgo's
    if (_up / "platform-base" / "forward-auth" / "signin.py").is_file():
        sys.path.insert(0, str(_up / "platform-base" / "forward-auth"))
        break

import uvicorn  # noqa: E402

import app as accounts_app  # noqa: E402

port = free_port()
server = uvicorn.Server(uvicorn.Config(accounts_app.app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
for _ in range(100):
    if server.started:
        break
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{port}"


def call(method, path, body=None, *, token=None, cookie=None, form=False, headers=None):
    data, headers = None, dict(headers or {})
    if body is not None:
        if form:
            data, headers["content-type"] = urllib.parse.urlencode(body).encode(), "application/x-www-form-urlencoded"
        else:
            data, headers["content-type"] = json.dumps(body).encode(), "application/json"
    if token:
        headers["authorization"] = f"Bearer {token}"
    if cookie:
        headers["cookie"] = cookie
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw.startswith(("{", "[")) else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        return e.code, (json.loads(raw) if raw.startswith(("{", "[")) else raw)


T, ADMIN = "tok-acc", "dgo_session=admin"
# 1. who may call
check(call("GET", "/api/accounts")[0] == 401, "no token, no session → 401")
check(call("GET", "/healthz")[0] == 200, "/healthz is open")
check(call("GET", "/api/accounts", cookie="dgo_session=staff")[0] == 403, "a non-admin person → 403")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_310248f43bb9"}, cookie="dgo_session=staff")[0] == 403,
      "a non-admin may not link")
check(call("GET", "/", cookie=ADMIN)[0] == 200, "an admin opens the screen")
check(call("GET", "/u/akadmin", cookie=ADMIN)[0] == 200, "a link to a card opens the screen")

# 2. the roster before any link: the owner's account, the agent apart, the token used and nothing else
s, r = call("GET", "/api/accounts", cookie=ADMIN)
check(s == 200 and [a["name"] for a in r["accounts"]] == ["akadmin"] and [x["name"] for x in r["apart"]] == ["agent"],
      f"roster: {s} {r}")
check(r["signin"] == {"ok": True} and r["roads"]["telegram"] is True, f"signin/roads: {r.get('signin')} {r.get('roads')}")
check(set(SEEN["signin_auth"]) == {"Bearer tok-acc"}, f"the sign-in is asked with this app's token only: {SEEN['signin_auth']}")

# 3. links: an admin from the page, as JSON
s, row = call("PUT", "/api/accounts/akadmin", {"entity": "ent_310248f43bb9", "role": "admin"}, cookie=ADMIN,
              headers={"sec-fetch-site": "same-origin"})
check(s == 200 and row["entity"] == "ent_310248f43bb9", f"link akadmin: {s} {row}")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_310248f43bb9"}, cookie=ADMIN, form=True)[0] == 415, "a form post is refused")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_310248f43bb9"}, cookie=ADMIN,
           headers={"sec-fetch-site": "same-site"})[0] == 403, "a sibling host's change is refused")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_aaaaaaaaaaaa"}, token=T)[0] == 400, "an organization is no account's person")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_bbbbbbbbbbbb"}, token=T)[0] == 404, "an unknown entity is refused")
check(call("PUT", "/api/accounts/examplen", {"entity": "../etc"}, token=T)[0] == 400, "a bad entity id is refused before any call")
check(call("PUT", "/api/accounts/examplen", {"entity": "ent_310248f43bb9?kind=x"}, token=T)[0] == 400, "an id with a query is refused")
check(call("PUT", "/api/accounts/examplen", {"entity": 7}, token=T)[0] == 400, "an id that is not text is refused")
check(call("PUT", "/api/accounts/-bad", {"entity": "ent_310248f43bb9"}, token=T)[0] == 400, "a bad name is refused")
check(call("PUT", "/api/accounts/examplen", {"role": "root"}, token=T)[0] == 400, "a role off the list is refused")
s, row = call("PUT", "/api/accounts/examplen", {"entity": "ent_310248f43bb9", "role": "admin"}, token=T)
check(s == 200 and row["role"] == "admin", f"the token links a planned account: {s} {row}")

s, r = call("GET", "/api/accounts", cookie=ADMIN)
by = {a["name"]: a for a in r["accounts"]}
check(by["akadmin"]["display"] == "ישראל ישראלי" and by["akadmin"]["entity"]["telegram"] == "249080408"
      and by["akadmin"]["ways"]["telegram"], f"akadmin, linked: {by.get('akadmin')}")
check(by["examplen"]["state"] == "planned" and [n["key"] for n in by["examplen"]["needs"]] == ["invite"], f"examplen planned: {by.get('examplen')}")
check(set(SEEN["entities_auth"]) <= {"Bearer tok-ent"}, f"«ישויות» is asked with its token: {SEEN['entities_auth']}")
s, one = call("GET", "/api/accounts/examplen", cookie=ADMIN)
check(s == 200 and one["name"] == "examplen" and "roads" in one, f"one account: {s}")
check(call("GET", "/api/accounts/nobody", cookie=ADMIN)[0] == 404, "an account that is not there → 404")

# 4. the people picker: persons only
s, pp = call("GET", "/api/people?q=", cookie=ADMIN)
check(s == 200 and [p["id"] for p in pp["people"]] == ["ent_310248f43bb9"], f"people: {s} {pp}")

# 5. unlink: the link only; history says who
check(call("DELETE", "/api/accounts/examplen", cookie=ADMIN, headers={"sec-fetch-site": "same-origin"})[0] == 200, "unlink")
check(call("DELETE", "/api/accounts/examplen", token=T)[0] == 404, "unlink twice → 404")
s, ev = call("GET", "/api/events", cookie=ADMIN)
actors = [e["actor"] for e in ev["events"]]
check(s == 200 and len(ev["events"]) == 3 and actors[0] == "owner (המסך)" and "service" in actors,
      f"history: {s} {ev}")

# 6. the sign-in away: the links still shown, said, no way in claimed
SIGNIN_UP["on"] = False
s, r = call("GET", "/api/accounts", cookie=ADMIN)
check(s == 200 and r["signin"]["ok"] is False and r["accounts"][0]["name"] == "akadmin"
      and not any(r["accounts"][0]["ways"].values()), f"sign-in away: {s} {r}")

server.should_exit = True
if FAIL:
    print("FAIL\n  " + "\n  ".join(FAIL))
    sys.exit(1)
print("ok — test_api")
