"""login_flows — what a site's sign-in IS, derived from the card in «חיבורים ומפתחות».

The owner's sentence (DGO-1640, 2026-11-09): «תיכנס לפייסבוק ותייצר פוסט, והוא לא צריך את הסיסמה».
That worked for exactly one site, because the flow was hand-written per site
(`LOGIN_FLOWS = {"facebook": …}`) and everything else answered `unknown_login_site`. He named four
(Facebook, Google, Ostrander, Claude), and the honest generalisation is not four more dictionaries —
it is a flow DERIVED from the card: the address to open, the user name and the password, all leased at
the moment of typing.

This module holds the DECISION and nothing else (no Playwright, no network, no browser): which
selectors to try, which credential to lease, and the three refusals that must be named instead of
guessed. `group-manager.py` runs it; `test_login_flow.py` pins it.

THE THREE REFUSALS, each one a mistake somebody already made:
  * `credential_not_configured` — there is no card. The sentence names the id to fill and the screen
    to fill it in, because that turns a dead end into a two-minute job for the owner.
  * `credential_no_address` — a card with a password and no address. Guessing a host is how a
    password reaches the wrong site; the fix is on the card, and the answer says so.
  * `login_selector_missing` (raised by the caller, from this module's lists) — a page where nothing
    resolved. Inventing a box to type a password into is the one unrecoverable mistake, so the error
    carries every selector tried.

A HAND-WRITTEN FLOW WINS where one exists (`SITES`): a page we have measured is worth more than a
general rule, and facebook's selectors are kept exactly as they were measured.
"""
from __future__ import annotations

from urllib.parse import urlsplit

#: The credential id convention: `browser42-login-<site>` — the SAME string the app declares in its own
#: app.json (`connections[]` + `contributes.connection_providers`), so adding a site is a declaration
#: there plus one row on the screen, and there is no third place that could disagree.
CREDENTIAL_PREFIX = "browser42-login-"
#: A SLOT in «סודות» (v04b-305): `browser-login-<host>` — the row an agent declares for a site and a person fills, the
#: same id a card or the bridge's harvest makes for that address. `task login <slug> <slot id>` signs in with it.
SLOT_PREFIX = "browser-login-"
#: A site that asks for a ONE-TIME CODE has a second row (`browser42-totp-<site>`, kind `totp`). The
#: secret never arrives here: the plane mints the code, it is typed, and it is forgotten.
TOTP_PREFIX = "browser42-totp-"

#: Where a login form puts its fields, per the HTML standard FIRST — `autocomplete=username` and
#: `autocomplete=current-password` are what a form that follows the standard declares, so a conforming
#: page needs no code at all — and only then the name/type heuristics every older page uses.
GENERIC_SELECTORS = {
    "user": [
        "input[autocomplete=username]",
        "input[type=email]",
        "input[name=username]", "input[name=user]", "input[name=email]",
        "input[id=username]", "input[id=user]", "input[id=email]",
        "input[name*=user i]", "input[id*=user i]",
    ],
    "pass": [
        "input[autocomplete=current-password]",
        "input[type=password]",
        "input[name=password]", "input[id=password]", "input[name*=pass i]",
    ],
    "submit": [
        "button[type=submit]",
        "input[type=submit]",
        "button[name=login]", "button[name=signin]", "button[id*=login i]",
    ],
}

#: Measured flows. Selector LISTS, tried in order: a login page is markup we do not own and it drifts,
#: so the first candidate that resolves wins.
SITES = {
    "facebook": {
        "url": "https://www.facebook.com/login",
        "user_env": "BROWSER42_LOGIN_FACEBOOK_USER",
        "pass_env": "BROWSER42_LOGIN_FACEBOOK_PASSWORD",
        "user": ["input#email", "input[name=email]", "input[type=email]", "input[type=text]"],
        "pass": ["input#pass", "input[name=pass]", "input[type=password]"],
        "submit": ["button[name=login]", "#loginbutton", "button[type=submit]"],
        # "still signed out" is this element being ON the page; signed in is it being gone.
        "logged_out": "input[name=pass]",
    },
}


class LoginError(RuntimeError):
    """A refusal with a NAME. `group-manager` turns each one into a `BrowserTaskError`, so the code
    survives every hop (AGENTS.md rule 8) and the sentence the agent gets is the one written here."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def credential_id_for(site: str) -> str:
    return CREDENTIAL_PREFIX + (site or "").strip().lower()


def totp_id_for(site: str) -> str:
    return TOTP_PREFIX + (site or "").strip().lower()


def _env_url(env: dict) -> str:
    """The address the card names, as a `*_URL` companion field (what `logins.py` writes when it
    harvests a browser login, and what the card's «כתובת» is stored as)."""
    for key in sorted(env):
        if key.endswith("_URL"):
            value = str(env.get(key) or "").strip()
            if value.lower().startswith(("http://", "https://")):
                return value
    return ""


def credential_for(site: str, lease) -> tuple:
    """(flow, username, password) for `site` — `lease(cid) -> {ENV_KEY: value}` is the vault call.

    The lease is asked EVERY time: a revoked card must stop the very next sign-in, so nothing here
    caches a value. `lease` is a parameter rather than an import so this stays testable without a
    vault, and so the caller keeps its own identity (the broker names the caller from outside the
    request — see connections/broker.py).
    """
    site = (site or "").strip().lower()
    hand = SITES.get(site)
    # a slot's id is its own credential id; a site's name gets the browser's (`browser42-login-<site>`)
    cid = site if site.startswith(SLOT_PREFIX) else credential_id_for(site)
    if site.startswith(SLOT_PREFIX):
        hand = None
    env = lease(cid) or {}

    if hand:
        user = env.get(hand["user_env"], "")
        password = env.get(hand["pass_env"], "")
        if not password:
            raise LoginError("credential_not_configured", _missing(cid))
        return dict(hand), user, password

    if site.startswith(SLOT_PREFIX):
        # a slot's OWN keys, never the first key that happens to end the same way (the second reader of v04b-305)
        prefix = "BROWSER_LOGIN_" + site[len(SLOT_PREFIX):].replace("-", "_").upper()
        env = {k: env[k] for k in (prefix + "_PASSWORD", prefix + "_USER", prefix + "_URL") if k in env}
    password = next((str(v) for k, v in sorted(env.items())
                     if k.endswith("_PASSWORD") and v), "")
    if not password:
        raise LoginError("credential_not_configured", _missing(cid))
    url = _env_url(env)
    if not url:
        raise LoginError(
            "credential_no_address",
            f"the card '{cid}' holds a password and no address, and this sign-in "
            f"opens the address from the card — guessing a host is how a password reaches the wrong "
            f"site. Open סודות (/a/connections/) and fill «כתובת» on that card "
            f"(the sign-in page, e.g. https://internic.co.il/login), then run this again.")
    parts = urlsplit(url)
    if not (parts.hostname or "") or parts.scheme.lower() not in ("http", "https"):
        # an address with no host would turn the host check OFF (fill_first checks only a host it is given)
        raise LoginError("credential_no_address",
                         f"the card '{cid}' holds an address with no site in it — fill «כתובת» with the sign-in page "
                         f"(https://…), then run this again.")
    user = next((str(v) for k, v in sorted(env.items())
                 if (k.endswith("_USER") or k.endswith("_USERNAME") or k.endswith("_EMAIL")) and v), "")
    flow = {"url": url, "user_env": "", "pass_env": "",
            "user": list(GENERIC_SELECTORS["user"]),
            "pass": list(GENERIC_SELECTORS["pass"]),
            "submit": list(GENERIC_SELECTORS["submit"]),
            # the same "still signed out" rule the measured flow uses: the password box's presence
            "logged_out": "input[type=password]",
            # the password is typed only on the host the card names, read once its field is there (v04b-305): a
            # redirect to another host gets `login_wrong_page` and nothing typed — as the Google flow's `pass_host`
            "pass_host": (parts.hostname or "").lower(),
            # …and on its scheme: an https slot is never typed into a plain-http page of the same host
            "pass_scheme": parts.scheme.lower()}
    return flow, user, password


def _missing(cid: str) -> str:
    return (f"the credential plane holds no password for '{cid}'. Open סודות "
            f"(/a/connections/) and add the login once — then the browser signs in by itself and no "
            f"agent ever sees the value")
