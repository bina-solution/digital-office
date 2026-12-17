"""apps/community — the one-shot after each start: the office's admin, and the community's space and rooms.

1. The office's admin (COMMUNITY_ADMIN_USER, akadmin) signs in with COMMUNITY_ADMIN_PASSWORD; on the first run,
   when there is no such account, it is registered through the Synapse-style shared-secret door with admin=true —
   the server grants admin to nobody else (grant_admin_to_first_user = false). A name someone else holds is said.
2. The space «הלשכה הדיגיטלית» and its rooms (ROOMS) exist, public, listed in the directory, each a child of the
   space. Every new member joins them (auto_join_rooms, compose). A room that exists is left as it is — if the
   admin opened it; one a stranger opened under the same name is refused.

Idempotent; standard library only. Exit 0 when all is in place, 1 otherwise (compose restarts it, up to 5 times).
"""
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("COMMUNITY_SERVER_URL", "http://community-server:8008").rstrip("/")
SERVER = os.environ["COMMUNITY_SERVER_NAME"]
ADMIN = os.environ.get("COMMUNITY_ADMIN_USER") or "akadmin"
PASSWORD = os.environ.get("COMMUNITY_ADMIN_PASSWORD", "")
SECRET = os.environ.get("COMMUNITY_REGISTRATION_SECRET", "")

SPACE = {"alias": "community", "name": "הלשכה הדיגיטלית",
         "topic": "הקהילה של הלשכה הדיגיטלית: שאלות, רעיונות, עזרה ועדכונים"}
# alias, name, topic, who may write (0 everyone, 50 the moderators)
ROOMS = [
    ("lobby", "כללי", "שיחה חופשית — שלום לכולם", 0),
    ("help", "עזרה ושאלות", "שאלו כאן כל שאלה על הלשכה הדיגיטלית", 0),
    ("news", "עדכונים", "עדכונים מצוות הלשכה — רק הצוות כותב כאן", 50),
]
WELCOME = "ברוכים הבאים לקהילת הלשכה הדיגיטלית! כאן מדברים איתנו ועם כל מי שמשתמש בלשכה."


def call(method, path, body=None, token=None, ok=(200,)):
    req = urllib.request.Request(URL + path, method=method,
                                 data=None if body is None else json.dumps(body).encode())
    req.add_header("Content-Type", "application/json")
    # The server reads the client's address from this header only (ip_source, tuwunel.toml) and refuses a
    # sign-in or a registration without one; the edge writes it for everyone else.
    req.add_header("X-Forwarded-For", "127.0.0.1")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read() or b"{}")
        except ValueError:
            data = {}
        return e.code, data


def wait_for_server():
    for _ in range(90):
        try:
            if call("GET", "/_matrix/client/versions")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    sys.exit("[community-seed] the server did not answer in 3 minutes")


def sign_in():
    code, data = call("POST", "/_matrix/client/v3/login", {
        "type": "m.login.password", "identifier": {"type": "m.id.user", "user": ADMIN},
        "password": PASSWORD, "initial_device_display_name": "community-seed"})
    return data["access_token"] if code == 200 else None


def admin_token():
    """Signed in as the admin; made first when the account does not exist yet. A run after the first only signs in."""
    if not PASSWORD:
        sys.exit("[community-seed] COMMUNITY_ADMIN_PASSWORD is empty — run apps/community/hooks/prepare")
    token = sign_in()
    if token:
        return token
    if not SECRET:
        sys.exit("[community-seed] COMMUNITY_REGISTRATION_SECRET is empty: the admin cannot be made — run hooks/prepare")
    code, data = call("GET", "/_synapse/admin/v1/register")
    if code != 200:
        sys.exit(f"[community-seed] the register door is shut: {code} {data.get('errcode')}")
    nonce = data["nonce"]
    mac = hmac.new(SECRET.encode(), b"\x00".join(
        [nonce.encode(), ADMIN.encode(), PASSWORD.encode(), b"admin"]), hashlib.sha1).hexdigest()
    code, data = call("POST", "/_synapse/admin/v1/register", {
        "nonce": nonce, "username": ADMIN, "password": PASSWORD, "admin": True, "mac": mac})
    if code == 200:
        print(f"[community-seed] made @{ADMIN}:{SERVER}, the server's admin")
        return data["access_token"]
    if data.get("errcode") == "M_USER_IN_USE":
        sys.exit(f"[community-seed] @{ADMIN}:{SERVER} exists and refused COMMUNITY_ADMIN_PASSWORD — "
                 "someone else may hold the name; never re-mint the password to «fix» it")
    sys.exit(f"[community-seed] the register door refused @{ADMIN}: {code} {data}")


def room_id(alias):
    code, data = call("GET", "/_matrix/client/v3/directory/room/" + urllib.parse.quote(f"#{alias}:{SERVER}"))
    return data.get("room_id") if code == 200 else None


def must(what, result):
    code, data = result
    if code != 200:
        sys.exit(f"[community-seed] {what}: {code} {data.get('errcode')} {data.get('error', '')}")
    return data


def ensure_room(token, alias, name, topic, write_level, space=False):
    rid = room_id(alias)
    if rid:
        # A room under one of these names that the admin did not open is a stranger's (a name taken before the seed
        # ran): every new member would be joined to it. Refuse, by name.
        # (The full state, not the create event's content: from room version 11 the creator is only its sender.)
        state = must(f"#{alias} exists, and the admin cannot read it — not the community's room",
                     call("GET", f"/_matrix/client/v3/rooms/{urllib.parse.quote(rid)}/state", None, token))
        creator = next((e.get("sender") for e in state if e.get("type") == "m.room.create"), None)
        if creator != f"@{ADMIN}:{SERVER}":
            sys.exit(f"[community-seed] #{alias}:{SERVER} was opened by {creator}, not the admin")
        return rid, False
    body = {"preset": "public_chat", "visibility": "public", "room_alias_name": alias, "name": name,
            "topic": topic, "creation_content": {"m.federate": False},
            "initial_state": [{"type": "m.room.history_visibility", "state_key": "",
                               "content": {"history_visibility": "world_readable" if space else "shared"}}],
            "power_level_content_override": {"events_default": 100 if space else write_level}}
    if space:
        body["creation_content"]["type"] = "m.space"
    code, data = call("POST", "/_matrix/client/v3/createRoom", body, token)
    if code != 200:
        sys.exit(f"[community-seed] could not open #{alias}: {code} {data}")
    print(f"[community-seed] opened #{alias}:{SERVER} «{name}»")
    return data["room_id"], True


def main():
    wait_for_server()
    token = admin_token()
    space_id, _ = ensure_room(token, SPACE["alias"], SPACE["name"], SPACE["topic"], 100, space=True)
    q = urllib.parse.quote
    for alias, name, topic, level in ROOMS:
        rid, new = ensure_room(token, alias, name, topic, level)
        must(f"#{alias} into the space", call("PUT", f"/_matrix/client/v3/rooms/{q(space_id)}/state/m.space.child/{q(rid)}",
                                              {"via": [SERVER], "suggested": True}, token))
        must(f"the space as #{alias}'s parent", call("PUT", f"/_matrix/client/v3/rooms/{q(rid)}/state/m.space.parent/{q(space_id)}",
                                                     {"via": [SERVER], "canonical": True}, token))
        if new and alias == "lobby":
            must("the welcome", call("PUT", f"/_matrix/client/v3/rooms/{q(rid)}/send/m.room.message/seed-welcome",
                                     {"msgtype": "m.text", "body": WELCOME}, token))
    call("POST", "/_matrix/client/v3/logout", {}, token)   # one sign-in per run, not one more device each start
    print(f"[community-seed] in place: the space #{SPACE['alias']} and {len(ROOMS)} rooms on {SERVER}")


if __name__ == "__main__":
    main()
