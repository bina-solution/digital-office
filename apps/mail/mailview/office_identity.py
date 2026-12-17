"""office_identity.py — every account of the office opens mail as ITSELF (DGO-3561, owner msg 4823).

The owner: «כל חשבון חדש תמיד מקבל חשבונות בכל היישומים שצריך ושאף פעם לא נצטרך לעשות את זה ידנית». The contract
is context/dgo/office-accounts.md; Plane (apps/project-pln/office_identity.py), n8n and GlitchTip have the same door.

WHAT WAS WRONG. mailview opens through the office's sign-in, and then every browser acted as the ONE mailbox the
shared pointer (/data/active.json) named — the owner's. A person the owner invited opened the owner's mail, and had
no mailbox of their own unless somebody made one by hand.

WHAT IT DOES. Before an /api/ or /oauth/ request, mailview asks the office's identity provider who this browser is —
the request the edge's own gate makes, with the browser's own office cookie (`dgo_session…` / `authentik…`) — and:
  * a person the declaration (office-identity.json beside this file) names, by name or (forward-auth only) by group,
    opens the MAIN account: the account bar as it was, the shared pointer, every screen of the settings;
  * anyone else, the invited group `people` always, opens their OWN mailbox: mailapi finds it by the account's uid
    (`own_username`), or makes it now at <sign-in name>@MAIL_DOMAIN (mailapi profiles.office_profile). Every op is
    pinned to that mailbox's connection, another connection named by the screen is refused, and every route that is
    not reading and writing one's own mail (OWN_ROUTES: mailboxes, connections, the organizer, the DNS checklist,
    Google's consent) answers 403;
  * an address another mailbox holds, a removed mailbox, a provider that cannot be asked, an account it cannot answer
    for: refused with the reason, in words — never the main account in their place.

WHAT IT TRUSTS. Only the provider's answer about this browser's own cookie selects who a request is. A request with no
office cookie the provider accepts here did not pass THIS office's gate — the edge refuses such a browser before it
reaches mailview — so it is another container, a linked office's door (the other office's cookie), the phone's core
(it signs instead of sending a cookie), or a laptop with the sign-in off. It keeps the main account it always had
(such a caller can reach mailapi itself), with one exception: when the `X-authentik-*` headers it carries name someone
who must never be the main account (`people`, or anyone the declaration does not name), it is refused. Those headers
can only take the main account away, never give anyone any mailbox: a forged one gains nothing a bare request lacks.

No password is typed or invented by a person: the own mailbox's password is minted by mailapi and held in the vault,
the way a declared profile's is. This file imports nothing outside the standard library, so its decisions are tested
anywhere (test_office_identity.py beside it); app.py wires them.
"""
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

#: The edge's own question (platform-base/traefik/config/authentik-forwardauth.yaml): mail's routers carry
#: `authentik@file`, everyone signed in. WHICH provider is the office's one switch, DGO_IDENTITY, as for the edge.
PROVIDERS = {
    "forward-auth": "http://forward-auth:9078/auth/traefik",
    "authentik": "http://authentik-server:9000/outpost.goauthentik.io/auth/traefik",
}
COOKIE_PREFIX = ("authentik", "dgo_session")
#: The group of a person the owner invited (platform-base/forward-auth/invite.go): never the main account.
INVITED = "people"
#: The declaration's word for the main account: the one the shared pointer names, as before this file.
MAIN = "main"
#: An office account in mailapi's ledger: the uid's digest, a fixed-length name for any uid (the contract's shape).
OWN_PREFIX = "dgo-own-"
HERE = os.path.dirname(os.path.abspath(__file__))

#: What an own mailbox may do here — (method, path); a path ending in `/` is a prefix. Everything else is the office's
#: mail management and answers 403: a route added later is refused until it is listed, never open by default.
OWN_ROUTES = (
    ("GET", "/api/account"), ("GET", "/api/connections"), ("GET", "/api/labels"), ("POST", "/api/labels"),
    ("GET", "/api/messages"), ("GET", "/api/message/"), ("GET", "/api/attachment/"), ("GET", "/api/doc-context/"),
    ("GET", "/api/thread/"), ("POST", "/api/tag"), ("POST", "/api/mark"), ("POST", "/api/send"),
)


def log(message):
    print(f"office identity: {message}", file=sys.stderr, flush=True)


def own_username(uid):
    """The office account `uid` in mailapi's ledger — a digest, so every uid is a fixed-length, valid name."""
    return OWN_PREFIX + hashlib.sha256(str(uid).encode("utf-8")).hexdigest()[:40]


def settings(env=os.environ):
    outpost = env.get("OFFICE_IDENTITY_OUTPOST") or PROVIDERS.get(env.get("DGO_IDENTITY", ""), PROVIDERS["authentik"])
    return {
        "outpost": outpost,
        # a group is an identity only on forward-auth, whose `admins` is the office's /setup owner (DGO-1982)
        "groups_count": outpost == PROVIDERS["forward-auth"],
        "map_file": env.get("OFFICE_IDENTITY_MAP") or os.path.join(HERE, "office-identity.json"),
        "timeout": float(env.get("OFFICE_IDENTITY_TIMEOUT") or 4),
        # how long one browser's answer is kept: the provider is asked about a browser once a minute, not per call
        "ttl": float(env.get("OFFICE_IDENTITY_TTL") or 60),
    }


def _as_list(value):
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [str(v).strip() for v in items if str(v).strip()]


def parse_map(text):
    """The declared office-identity → main-account pairs of one map file's text. Only `main` is a mail account
    a declaration may name: anyone it does not name gets their own mailbox, never someone else's."""
    pairs = []
    for entry in (json.loads(text) or {}).get("users") or []:
        if not isinstance(entry, dict):
            continue
        names, groups = _as_list(entry.get("office")), _as_list(entry.get("groups"))
        if str(entry.get("mail") or "").strip() == MAIN and (names or groups):
            pairs.append({"office": names, "groups": groups})
    return pairs


def declared_main(pairs, identity, groups_count):
    """Does the office declare this identity the main account? Names before groups; `people` never. With no
    declaration to read (`pairs` None) everyone but `people` is, as before the bridge."""
    groups = {g.strip() for g in str(identity.get("groups") or "").split("|") if g.strip()}
    if INVITED in groups:
        return False
    if pairs is None:
        return True
    claimed = {str(identity.get(k) or "").strip() for k in ("username", "email", "uid")} - {""}
    if any(claimed & set(pair["office"]) for pair in pairs):
        return True
    return bool(groups_count) and any(groups & set(pair["groups"]) for pair in pairs)


def office_cookies(header):
    """The office's own cookies of a `Cookie` header, as the browser sent them — the only thing passed on."""
    out = []
    for part in str(header or "").split(";"):
        name, eq, value = part.partition("=")
        if eq and name.strip().lower().startswith(COOKIE_PREFIX):
            out.append(f"{name.strip()}={value.strip()}")
    return "; ".join(out)


class ProviderDown(Exception):
    """The provider could not be asked: not an answer about the browser."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The provider's 302 («sign in first») is an answer, never a page to follow."""

    def redirect_request(self, *args, **kwargs):
        return None


#: never through a proxy from the environment: the browser's office cookie goes to the provider and nowhere else
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _utf8(value):
    """A header as http.client hands it — its bytes read as Latin-1 — back to the UTF-8 forward-auth wrote."""
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value


def ask_provider(outpost, cookies, host, proto, timeout):
    """Who is this cookie, by the office's own provider. None = not signed in; ProviderDown = not asked.

    `X-Forwarded-Uri` is `/` on purpose: the gate spends a sign-in code it finds in the URI, and the edge has already
    spent the browser's own — this question must change nothing."""
    req = urllib.request.Request(outpost, headers={
        "Cookie": cookies, "X-Forwarded-Host": host or "", "X-Forwarded-Proto": proto or "https",
        "X-Forwarded-Uri": "/", "X-Forwarded-Method": "GET"})
    try:
        answer = _OPENER.open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code in (301, 302, 303, 307, 308, 401, 403):
            return None
        raise ProviderDown(f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ProviderDown(str(exc))
    with answer:
        identity = {k: _utf8(answer.headers.get(f"X-Authentik-{k.capitalize()}") or "")
                    for k in ("username", "email", "uid", "groups", "name")}
    return identity if (identity["username"] or identity["email"]) else None


def ask_mailapi(base, account, local, name, timeout=75):
    """mailapi's answer for this account's own mailbox: (status, body). 0 = mailapi could not be reached."""
    body = json.dumps({"account": account, "local": local, "display_name": name}).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + "/engine/profiles/office", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return 0, {"error": str(exc)}


# ── who a browser is, as this screen acts on it ───────────────────────────────────────────────────────────────────
def main():
    return {"kind": "main"}


def own(connection_id, address, profile=""):
    return {"kind": "own", "connection_id": connection_id, "address": address, "profile": profile}


def refused(status, error):
    return {"kind": "refused", "status": status, "error": error}


NOT_HERE = "הדואר שלך נפתח מהכתובת של הלשכה עצמה, אחרי התחברות אליה."
NOT_ASKED = "לא ניתן היה לברר מול הלשכה מי מחובר — הדואר לא נפתח. נסו שוב בעוד רגע."
NO_UID = "לחשבון הזה אין מזהה בלשכה, ולכן לא נוצרה לו תיבה משלו."
#: the identity family as the edge writes it — read only to take the main account away (see WHAT IT TRUSTS)
CLAIMED = ("username", "email", "uid", "groups")


def gate(who, method, path):
    """(status, body) when this request may not go on as `who`, else None."""
    if who["kind"] == "refused":
        return who["status"], {"error": who["error"], "office_identity": "refused"}
    if who["kind"] == "own":
        for m, p in OWN_ROUTES:
            if method == m and (path == p or (p.endswith("/") and path.startswith(p))):
                return None
        return 403, {"error": "ניהול הדואר של הלשכה שמור למנהליה. התיבה שלך היא %s." % who["address"],
                     "office_identity": "own"}
    return None


def pinned(who, requested):
    """The connection a request acts on, for an own mailbox: its own. (None, None) for the main account (the screen's
    choice and the shared pointer stand); (None, sentence) when the screen named another mailbox."""
    if who["kind"] != "own":
        return None, None
    if requested and requested != who["connection_id"]:
        return None, not_yours(who)
    return who["connection_id"], None


def not_yours(who):
    return "התיבה הזאת אינה שלך. התיבה שלך היא %s." % who.get("address")


class Door:
    """One per mailview process. `ask` and `make` stand in for the provider and mailapi in tests."""

    def __init__(self, cfg=None, mailapi="http://mailapi:8970", ask=None, make=None, clock=time.time):
        self.cfg = cfg or settings()
        self.mailapi = mailapi
        self.ask = ask or (lambda cookies, host, proto: ask_provider(
            self.cfg["outpost"], cookies, host, proto, self.cfg["timeout"]))
        self.make = make or (lambda account, local, name: ask_mailapi(self.mailapi, account, local, name))
        self.clock = clock
        self._lock = threading.Lock()
        self._seen = {}                     # sha256(office cookies) → (when, who); never the cookie itself
        self._asking = {}                   # the same key → an Event, while one request asks for that browser
        self._map = (None, [])              # (file stamp, pairs)

    def pairs(self):
        """The declaration, re-read when its file changes. None when it cannot be read: everyone but `people` is the
        main account, as before the bridge (an image without its declaration is a broken build, said in the log)."""
        try:
            info = os.stat(self.cfg["map_file"])
            stamp = (info.st_mtime, info.st_size)
            if self._map[0] != stamp:
                with open(self.cfg["map_file"], encoding="utf-8") as fh:
                    self._map = (stamp, parse_map(fh.read()))
            return self._map[1]
        except (OSError, ValueError) as exc:
            log(f"the declaration {self.cfg['map_file']} cannot be read ({exc}) — everyone but `people` keeps the "
                f"main account")
            return None

    def who(self, cookie_header, host="", proto="https", claimed=None):
        """`claimed`: the request's own X-authentik-* values, used only when no office cookie is accepted here —
        and only to refuse (see WHAT IT TRUSTS)."""
        pairs = self.pairs()
        cookies = office_cookies(cookie_header)
        if not cookies:
            return self.not_through_gate(pairs, claimed)
        key = hashlib.sha256(cookies.encode("utf-8")).hexdigest()
        # One question per browser at a time: a screen's first load is several calls at once, and each would
        # otherwise ask the provider and mailapi itself — a first open waits there for its new mailbox.
        for _ in range(2):
            with self._lock:
                hit = self._seen.get(key)
                if hit and self.clock() - hit[0] < self.cfg["ttl"]:
                    return hit[1]
                asking = self._asking.get(key)
                if asking is None:
                    asking = self._asking[key] = threading.Event()
                    break
            asking.wait(90)
        else:
            return refused(503, NOT_ASKED)
        try:
            who, keep = self._ask_and_resolve(pairs, cookies, host, proto, claimed)
            if keep:
                with self._lock:
                    if len(self._seen) > 2000:  # a bound, not a policy: the oldest answers go first
                        for k, _v in sorted(self._seen.items(), key=lambda kv: kv[1][0])[:1000]:
                            self._seen.pop(k, None)
                    self._seen[key] = (self.clock(), who)
            return who
        finally:
            with self._lock:
                self._asking.pop(key, None)
            asking.set()

    def _ask_and_resolve(self, pairs, cookies, host, proto, claimed):
        """(who, whether to keep it for this browser)."""
        try:
            identity = self.ask(cookies, host, proto)
        except ProviderDown as exc:
            # Not an answer about this browser. What the edge wrote for it still is (the edge asked the same provider
            # a moment ago): the same rule as a request no cookie vouches for — never anyone's own mailbox, and never
            # the main account for someone it names who is not.
            who = self.not_through_gate(pairs, claimed)
            log(f"the provider could not be asked ({exc}) — {'the main account' if who['kind'] == 'main' else 'refused'}")
            return (who if who["kind"] == "main" else refused(503, NOT_ASKED)), False
        if identity is None:                # a cookie of no session here: never kept either
            return self.not_through_gate(pairs, claimed), False
        who = self.resolve(pairs, identity)
        return who, who["kind"] != "refused" or who["status"] in (403, 409, 410)

    def not_through_gate(self, pairs, claimed):
        """A request no office cookie of this office vouches for: the main account it always had — unless what it says
        of itself names someone who must never be the main account. It is never given anyone's own mailbox."""
        claimed = {k: str((claimed or {}).get(k) or "").strip() for k in CLAIMED}
        if any(claimed.values()) and not declared_main(pairs, claimed, self.cfg["groups_count"]):
            log(f"{claimed['username'] or claimed['email'] or 'a request'} reached mail without this office's sign-in "
                f"and is not its main account — refused")
            return refused(403, NOT_HERE)
        return main()

    def resolve(self, pairs, identity):
        name = identity.get("username") or identity.get("email")
        if declared_main(pairs, identity, self.cfg["groups_count"]):
            return main()
        uid = str(identity.get("uid") or "").strip()
        local = str(identity.get("username") or "").strip().lower()
        if not uid or not local:
            log(f"{name} has no uid or username at the office's identity service — no mailbox of their own")
            return refused(403, NO_UID)
        status, body = self.make(own_username(uid), local, (identity.get("name") or local).strip())
        if status in (200, 201) and body.get("connection_id"):
            if status == 201:
                log(f"made {body.get('address')}, {name}'s own mailbox")
            return own(body["connection_id"], body.get("address") or "", body.get("profile") or "")
        error = body.get("error") or f"mailapi answered {status or 'nothing'}"
        log(f"{name} has no mailbox of their own: {error}")
        if status in (400, 409):
            return refused(409, error)
        if status == 410:
            return refused(410, error)
        return refused(503, error)
