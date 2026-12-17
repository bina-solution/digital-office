"""office.roster(): an account as the office has it — the sign-in's line, this app's link, the entity (DGO-2632).

    python3 apps/accounts/tests/test_office.py      (plain python3: no service, no network)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import office  # noqa: E402

FAIL: list = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


ENT = {
    "ent_310248f43bb9": {"id": "ent_310248f43bb9", "name": "ישראל ישראלי", "kind": "person", "archived": False,
                         "email": "person8@example.com", "phone": "050-0000001", "telegram": "+972500000001, 249080408"},
    "ent_ad84a28d406a": {"id": "ent_ad84a28d406a", "name": "דוגמה פרידברג", "kind": "person", "archived": False,
                         "email": "person6@example.com", "phone": "", "telegram": ""},
    "ent_fbee216f6d89": {"id": "ent_fbee216f6d89", "name": "אדל", "kind": "person", "archived": False,
                         "email": "", "phone": "", "telegram": ""},
}
FA = {
    "roads": {"mail": False, "telegram": True},
    "accounts": [
        {"name": "akadmin", "display": "authentik-Default-Admin", "email": "person8@example.com", "uid": "2f3a",
         "role": "admin", "usable": True, "codes": {"mail": False, "telegram": True}},
        {"name": "agent", "display": "סוכן-הלשכה", "email": "agent@office.local", "uid": "agent--x", "role": "agent",
         "usable": False, "codes": {"mail": False, "telegram": False}},
        {"name": "AnonymousUser", "display": "AnonymousUser", "email": "(none)", "uid": "03b5", "role": "member",
         "usable": False, "codes": {"mail": False, "telegram": False}},
        {"name": "dana", "display": "דנה", "email": "dana@other.example", "uid": "d1", "role": "member",
         "usable": True, "codes": {"mail": False, "telegram": False}},
    ],
    "invites": [],
}
LINKS = [
    {"name": "akadmin", "entity": "ent_310248f43bb9", "role": "admin"},
    {"name": "examplen", "entity": "ent_ad84a28d406a", "role": "admin"},
    {"name": "adel", "entity": "ent_fbee216f6d89", "role": "admin"},
    {"name": "dana", "entity": "ent_310248f43bb9", "role": "member"},
]

asked = []


def ent_of(eid):
    asked.append(eid)
    return ENT.get(eid)


got = office.roster(FA, LINKS, ent_of)
by = {a["name"]: a for a in got["accounts"]}

# who is listed, and who is counted apart
check(set(by) == {"akadmin", "examplen", "adel", "dana"}, f"the accounts: {sorted(by)}")
check(sorted(x["name"] for x in got["apart"]) == ["AnonymousUser", "agent"], f"apart: {got['apart']}")
check(got["roads"] == {"password": True, "mail": False, "telegram": True}, f"roads: {got['roads']}")

# the owner: active, the sign-in's role, his entity's name shown, his Telegram code open, nothing missing
a = by["akadmin"]
check(a["state"] == "active" and a["role"] == "admin" and a["role_he"] == "הרשאות מלאות", f"akadmin: {a}")
check(a["display"] == "ישראל ישראלי", "an account is shown by its entity's name")
check(a["ways"] == {"password": True, "mail": False, "telegram": True}, f"akadmin ways: {a['ways']}")
check(a["needs"] == [], f"akadmin needs nothing: {a['needs']}")

# Examplen: not in the sign-in yet — planned, admin as the link says, ready for an invitation to his entity's mail
n = by["examplen"]
check(n["state"] == "planned" and n["role"] == "admin", f"examplen: {n['state']} {n['role']}")
check(not any(n["ways"].values()), "a planned account has no way in")
check([x["key"] for x in n["needs"]] == ["invite"], f"examplen needs: {n['needs']}")

# Adel: no mail in her entity — the one missing fact, said
d = by["adel"]
check([x["key"] for x in d["needs"]] == ["email"], f"adel needs: {d['needs']}")

# a member whose account mail is not her entity's, with the office's Telegram road on and no id in the entity
m = by["dana"]
check(m["role"] == "member", "the sign-in's role counts for an account that exists, not the link's")
check({x["key"] for x in m["needs"]} == {"telegram-link", "email-differs"},
      f"dana needs (her entity is the owner's, which holds an id): {m['needs']}")

# order: active first, admins first, then by name
check([a["name"] for a in got["accounts"]][:2] == ["akadmin", "dana"], f"order: {[a['name'] for a in got['accounts']]}")

# an invitation is «invited», with its role and date; an account with no link says so
inv = office.roster({"roads": {}, "accounts": [], "invites": [
    {"user": "examplen", "email": "person6@example.com", "display": "דוגמה", "until": "2026-12-17", "admin": True}]}, [], ent_of)
i = inv["accounts"][0]
check(i["state"] == "invited" and i["role"] == "admin" and i["until"] == "2026-12-17", f"invited: {i}")
check([x["key"] for x in i["needs"]] == ["entity"], f"an invitation with no link needs one: {i['needs']}")

# an entity that is gone, or archived
gone = office.account("x", None, None, {"name": "x", "entity": "ent_000000000000", "role": "member"}, None, {})
check([x["key"] for x in gone["needs"]] == ["entity-gone"], f"gone: {gone['needs']}")

# «ישויות» away: said as such, and nothing claimed about what the entity lacks
un = office.account("examplen", None, None, {"name": "examplen", "entity": "ent_ad84a28d406a", "role": "admin"},
                    {"id": "ent_ad84a28d406a", "name": "", "unreachable": True}, {})
check([x["key"] for x in un["needs"]] == ["entity-unreachable"] and un["entity"] is None and un["entity_unreachable"],
      f"entities away: {un['needs']}")

# the sign-in away: the links still listed, nothing claimed about ways in
away = office.roster({}, LINKS[:1], ent_of)
check(away["accounts"][0]["state"] == "planned" and not any(away["accounts"][0]["ways"].values()), f"away: {away}")

# a Telegram user id: a number on its own, never a phone or part of one
for field, want in [("+972500000001, 249080408", "249080408"), ("+972500000001", ""), ("0500000001", ""),
                    ("@owner", ""), ("249080408", "249080408"), ("id 7351234567 (bot chat)", ""), ("@examplen; 7351234567", "7351234567"), ("", ""),
                    # the digits of a phone are no id, however it is written (the second reader)
                    ("050-0000001", ""), ("+972-50-0000001", ""), ("(058) 3100333", ""), ("050 0000001", "")]:
    check(office.telegram_id(field) == want, f"telegram_id({field!r}) = {office.telegram_id(field)!r}, want {want!r}")

if FAIL:
    print("FAIL\n  " + "\n  ".join(FAIL))
    sys.exit(1)
print("ok — test_office")
