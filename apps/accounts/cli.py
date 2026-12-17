#!/usr/bin/env python3
"""«חשבונות» from the shell — runs inside the app's container, against its API on loopback (hooks/cli):

  ./dgo accounts list [--json]                       every account: state | role | user name | entity | ways in | missing
  ./dgo accounts show <name> [--json]
  ./dgo accounts link <name> <entity-id> [--role admin|member]   the account is that person (a new account: planned)
  ./dgo accounts role <name> admin|member            the role its invitation is to carry
  ./dgo accounts unlink <name>                       the link only — the sign-in is not touched
  ./dgo accounts history [<name>]
  ./dgo accounts invite <name> <mail>                the sign-in's invitation, to the mail in the account's entity
  ./dgo accounts telegram <name> <telegram-id>       the code on Telegram, to the id in the account's entity

`invite` and `telegram` are the office's shell's (hooks/cli): they run `dgo forward-auth invite|telegram` with what the
entity holds. The recipient is said on the command line too, and must be what the entity holds: an entity is written
by more hands than the sign-in, so the one who sends says to whom. `args <name> invite|telegram <recipient>` prints
the arguments, or why there are none.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("ACCOUNTS_SELF_URL", "http://127.0.0.1:8974").rstrip("/")
WAY_HE = (("password", "סיסמה"), ("mail", "קוד במייל"), ("telegram", "קוד בטלגרם"))


def call(method: str, path: str, body=None):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
                                 headers={"content-type": "application/json", "x-actor": "cli"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode() or "{}").get("detail")
        except ValueError:
            detail = ""
        sys.exit(f"[accounts] {e.code}: {detail or e.reason}")
    except urllib.error.URLError as e:
        sys.exit(f"[accounts] {API} did not answer: {e.reason}")


def ways(a: dict) -> str:
    return ",".join(he for k, he in WAY_HE if a["ways"].get(k)) or "-"


def line(a: dict) -> str:
    ent = a.get("entity") or {}
    return " | ".join([a["state_he"], a["role_he"], a["name"], f"{ent.get('name') or '-'} {a.get('entity_id') or ''}".strip(),
                       ways(a), "; ".join(n["he"] for n in a["needs"]) or "-"])


# what an entity's text may become on `dgo forward-auth`'s command line: one word each, never an option. An entity is
# written by more hands than the sign-in (an admin's screen, a flow with «ישויות»' token): a mail «person7@example.com --admin»
# split into words would mint an ADMIN's invitation for a member's account.
MAIL = re.compile(r"^[^\s@\-][^\s@]{0,63}@[^\s@]+\.[^\s@]+$")
WORD = re.compile(r"^[^\s\-][^\s]{0,31}$")


def args_for(name: str, what: str, said: str) -> list[str]:
    """The arguments `dgo forward-auth invite|telegram` takes for this account, from its entity — or exit 1, why.
    One argument per line (hooks/cli reads lines, never words), each checked to be one word and no option; `said` is
    the recipient the caller named, which must be the entity's (an invitation is not sent to a mail nobody named)."""
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$", name):
        sys.exit(f"[accounts] not an office user name: {name!r}")
    a = call("GET", f"/api/accounts/{urllib.parse.quote(name)}")
    ent = a.get("entity") or {}
    if not ent:
        sys.exit(f"[accounts] {name} is linked to no entity «ישויות» answers for: `dgo accounts link {name} <entity-id>`")
    if what == "invite":
        if a["state"] != "planned":
            sys.exit(f"[accounts] {name} is already {'in the office' if a['state'] == 'active' else 'invited'}")
        mail = (ent.get("email") or "").strip()
        if not mail:
            sys.exit(f"[accounts] {ent.get('name') or name}'s entity has no mail: an invitation goes to the entity's mail")
        if not MAIL.match(mail):
            sys.exit(f"[accounts] {ent.get('name') or name}'s entity mail is not one address: {mail!r}")
        if said.strip().lower() != mail.lower():
            sys.exit(f"[accounts] the entity's mail is {mail}, not {said!r}: name the recipient as the entity holds it")
        display = ((ent.get("name") or "").split() or [name])[0]
        if not WORD.match(display):
            display = name
        return ([] if a["role"] != "admin" else ["--admin"]) + [name, mail, display]
    if what == "telegram":
        if a["state"] != "active":
            sys.exit(f"[accounts] {name} is not in the office yet: a Telegram code is for an account that signs in")
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import office
        tid = office.telegram_id(ent.get("telegram") or "")
        if not tid:
            sys.exit(f"[accounts] {ent.get('name') or name}'s entity holds no Telegram user id (a number; a phone or @name is not one)")
        if said.strip() != tid:
            sys.exit(f"[accounts] the entity's Telegram id is {tid}, not {said!r}: name the recipient as the entity holds it")
        return [name, tid]
    sys.exit(f"[accounts] args: invite or telegram, not {what!r}")


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    verb, rest = (argv[0], argv[1:]) if argv else ("list", [])
    if verb in ("help", "-h", "--help"):
        print(__doc__)
        return 0
    if verb == "list":
        got = call("GET", "/api/accounts")
        if as_json:
            print(json.dumps(got, ensure_ascii=False))
            return 0
        if not got["signin"]["ok"]:
            print(f"[accounts] the office's sign-in did not answer — {got['signin']['said']}", file=sys.stderr)
        for a in got["accounts"]:
            print(line(a))
        if got.get("apart"):
            print(f"  (apart: {', '.join(x['name'] for x in got['apart'])} — the office's agent and accounts that cannot sign in)")
        return 0
    if verb == "show" and rest:
        a = call("GET", f"/api/accounts/{urllib.parse.quote(rest[0])}")
        print(json.dumps(a, ensure_ascii=False, indent=None if as_json else 2))
        return 0
    if verb == "link" and len(rest) >= 2:
        role = rest[rest.index("--role") + 1] if "--role" in rest and rest.index("--role") + 1 < len(rest) else None
        r = call("PUT", f"/api/accounts/{urllib.parse.quote(rest[0])}", {"entity": rest[1], "role": role})
        print(f"[accounts] {r['name']} → {r['entity'] or '-'} ({r['role']})")
        return 0
    if verb == "role" and len(rest) == 2:
        r = call("PUT", f"/api/accounts/{urllib.parse.quote(rest[0])}", {"role": rest[1]})
        print(f"[accounts] {r['name']}: {r['role']}")
        return 0
    if verb == "unlink" and rest:
        call("DELETE", f"/api/accounts/{urllib.parse.quote(rest[0])}")
        print(f"[accounts] {rest[0]}: no entity linked (the sign-in is as it was)")
        return 0
    if verb == "history":
        q = f"?name={urllib.parse.quote(rest[0])}" if rest else ""
        for e in call("GET", f"/api/events{q}")["events"]:
            print(f"{e['at']} | {e['name']} | {e['summary']} | {e['actor']}")
        return 0
    if verb == "args" and len(rest) == 3:
        print("\n".join(args_for(rest[0], rest[1], rest[2])))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
