"""office — an account as the office has it: the sign-in's line, this app's link, and the entity it points at.

Three sources, each the only one for what it holds (the owner, msg 1980: an account is only the office's user name,
its link to an entity and its permissions; everything about the person is the entity's):

  * the office's sign-in (forward-auth, GET /api/accounts with this app's token): which accounts and invitations
    exist, each one's role in force, and which ways in it has — a password, a code by mail, a code on Telegram;
  * this app's store (store.py): the account's entity, and the role an invitation is to carry;
  * «ישויות» (GET /api/entities/<id> with its token): the person's name, mail, phones and Telegram.

`roster()` joins them. It never decides a way in: the sign-in does. It says what is missing for one, in words.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

SIGNIN_URL = os.environ.get("ACCOUNTS_SIGNIN_URL", "http://forward-auth:9078/api/accounts")
SIGNIN_TOKEN = os.environ.get("ACCOUNTS_API_TOKEN", "")
ENTITIES_URL = os.environ.get("ENTITIES_URL", "http://entities:8999").rstrip("/")
ENTITIES_TOKEN = os.environ.get("ENTITIES_API_TOKEN", "")

ROLE_HE = {"admin": "הרשאות מלאות", "member": "חבר/ה", "agent": "הסוכן של הלשכה"}
STATE_HE = {"active": "פעיל", "invited": "הוזמן", "planned": "עוד לא בלשכה"}
# the same in English: the screen says one of the two (DGO-3313)
ROLE_EN = {"admin": "Full permissions", "member": "Member", "agent": "The DGO's agent"}
STATE_EN = {"active": "Active", "invited": "Invited", "planned": "Not in the DGO yet"}
# a Telegram user id in the entity's «טלגרם» field: a part of its own (between commas or semicolons) that is only a
# number — never a phone (+ or 0 first) and never the digits of one: «(058) 0000001» holds no id (the second reader)
TG_ID = re.compile(r"^[1-9]\d{4,15}$")


class Unreachable(RuntimeError):
    """A source did not answer; its words say which and why."""


def _get(url: str, token: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(url, headers={"authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LookupError(url) from None
        raise Unreachable(f"{url} answered {e.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unreachable(f"{url} did not answer: {getattr(e, 'reason', e)}") from None


def signin() -> dict:
    """The sign-in's accounts, invitations and roads. Without the token the office's sign-in has no door for us."""
    if not SIGNIN_TOKEN:
        raise Unreachable("ACCOUNTS_API_TOKEN is not set: the office's sign-in does not open its accounts to this app")
    try:
        return _get(SIGNIN_URL, SIGNIN_TOKEN)
    except LookupError:
        raise Unreachable("the office's sign-in has no accounts door (FORWARD_AUTH_ACCOUNTS_TOKEN is not set there)") from None


def entity(eid: str) -> dict | None:
    """One entity as the account shows it; None when «ישויות» has no such entity."""
    try:
        e = _get(f"{ENTITIES_URL}/api/entities/{eid}", ENTITIES_TOKEN)
    except LookupError:
        return None
    f = e.get("fields") or {}
    return {"id": e.get("id") or eid, "name": e.get("name") or "", "kind": e.get("kind") or "",
            "archived": bool(e.get("archived")), "email": f.get("email") or "",
            "phone": f.get("mobile") or f.get("phone") or "", "telegram": f.get("telegram") or ""}


def people(q: str = "") -> list[dict]:
    """The persons of «ישויות», for choosing whom an account is."""
    from urllib.parse import urlencode
    got = _get(f"{ENTITIES_URL}/api/entities?{urlencode({'kind': 'person', 'q': q})}", ENTITIES_TOKEN)
    return [{"id": e.get("id"), "name": e.get("name"), "key": e.get("key") or ""} for e in got.get("entities") or []]


def telegram_id(field: str) -> str:
    """The Telegram user id the entity's «טלגרם» field holds, or "" (a phone or a @name is not one)."""
    return next((w for w in (p.strip() for p in re.split(r"[,;]", field or "")) if TG_ID.match(w)), "")


def _need(key: str, he: str, en: str) -> dict:
    return {"key": key, "he": he, "en": en}


def account(name: str, line: dict | None, invite: dict | None, link: dict | None, ent: dict | None,
            roads: dict) -> dict:
    """One account, whole: what it is, the entity it points at, its ways in, and what is missing for them."""
    state = "active" if line else "invited" if invite else "planned"
    if line:
        role = line.get("role") or "member"
    elif invite:
        role = "admin" if invite.get("admin") else "member"
    else:
        role = (link or {}).get("role") or "member"
    codes = (line or {}).get("codes") or {}
    ways = {"password": bool(line and line.get("usable")), "mail": bool(codes.get("mail")),
            "telegram": bool(codes.get("telegram"))}
    email = (line or invite or {}).get("email") or ""
    needs = []
    eid = (link or {}).get("entity") or ""
    if not eid:
        needs.append(_need("entity", "לקשר לישות", "Link to an entity"))
    elif ent and ent.get("unreachable"):
        # «ישויות» did not answer: nothing is said about what the entity holds
        needs.append(_need("entity-unreachable", "«ישויות» לא ענתה — פרטי האדם לא נקראו",
                           "Entities did not answer — the person's details were not read"))
        ent = None
    elif ent is None:
        needs.append(_need("entity-gone", "הישות שהחשבון מצביע עליה לא נמצאה ב«ישויות»", "The entity this account points to was not found in Entities"))
    elif ent.get("archived"):
        needs.append(_need("entity-archived", "הישות שהחשבון מצביע עליה בארכיון", "The entity this account points to is archived"))
    if ent and state == "planned":
        if ent.get("email"):
            needs.append(_need("invite", "מוכן להזמנה: המייל שבישות יקבל קישור לבחירת סיסמה",
                               "Ready to invite: the entity's email gets a link to choose a password"))
        else:
            needs.append(_need("email", "מייל בישות — בלי מייל אין הזמנה, ובלי הזמנה אין כניסה",
                               "An email in the entity — no email, no invitation; no invitation, no sign-in"))
    if ent and state == "active":
        if roads.get("telegram") and not ways["telegram"]:
            needs.append(_need("telegram-link", "לקשר את הטלגרם שבישות לכניסה בקוד", "Link the entity's Telegram for sign-in codes") if telegram_id(ent.get("telegram"))
                         else _need("telegram-id", "מזהה טלגרם (מספר) בישות, לכניסה בקוד בטלגרם",
                                    "A Telegram id (a number) in the entity, for sign-in codes by Telegram"))
        if email and ent.get("email") and email.strip().lower() != ent["email"].strip().lower():
            needs.append(_need("email-differs", "המייל בחשבון שונה מהמייל בישות", "The account's email differs from the entity's"))
    display = (ent or {}).get("name") or (line or invite or {}).get("display") or name
    return {"name": name, "display": display, "state": state, "state_he": STATE_HE[state], "state_en": STATE_EN[state], "role": role,
            "role_he": ROLE_HE.get(role, role), "role_en": ROLE_EN.get(role, role), "email": email, "uid": (line or {}).get("uid") or "",
            "until": (invite or {}).get("until") or "", "entity_id": eid, "entity": ent, "ways": ways, "needs": needs,
            "entity_unreachable": any(n["key"] == "entity-unreachable" for n in needs)}


def roster(fa: dict, links: list[dict], ent_of) -> dict:
    """Every account: the sign-in's people and invitations, and this app's links — one row per user name. The
    office's agent and the accounts that cannot sign in at all (a migrated service account) are counted apart."""
    roads = fa.get("roads") or {}
    lines = {a["name"]: a for a in fa.get("accounts") or []}
    invites = {v["user"]: v for v in fa.get("invites") or []}
    by_link = {r["name"]: r for r in links}
    rows, apart = [], []
    for name in sorted(set(lines) | set(invites) | set(by_link)):
        line = lines.get(name)
        if line and (line.get("role") == "agent" or not line.get("usable")) and name not in by_link:
            apart.append({"name": name, "role": line.get("role") or "", "role_he": ROLE_HE.get(line.get("role"), "")})
            continue
        link = by_link.get(name)
        ent = ent_of(link["entity"]) if link and link.get("entity") else None
        rows.append(account(name, line, invites.get(name) if not line else None, link, ent, roads))
    order = {"active": 0, "invited": 1, "planned": 2}
    rows.sort(key=lambda a: (order[a["state"]], a["role"] != "admin", a["display"]))
    return {"accounts": rows, "apart": apart, "roads": {"password": True, "mail": bool(roads.get("mail")),
                                                       "telegram": bool(roads.get("telegram"))}}
