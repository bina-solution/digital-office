"""middleware.py — the office's own sign-in opens GlitchTip (DGO-3333, msg 4696).

The owner: every app with profiles comes with the office's accounts, everyone on the main account to start («כשהכל
מרוכז בתור התחלה בחשבון הראשי»). Plane (apps/project-pln/office_identity.py), n8n
(apps/n8n/office-identity/office-identity.js) and wb-cpq (apps/wb-cpq/office-identity/office_identity.py) do it; this
is the same door for GlitchTip, whose own login knows only the admin account .env holds (registration off), so an
admin of the office passed the office's gate and was then asked again by GlitchTip's form.

HOW IT IS LOADED. settings.py beside this file is GlitchTip's own settings with this middleware last, after Django's
session and auth middleware it needs; the compose's glitchtip service mounts this directory read-only at
/code/office_identity and names it (DJANGO_SETTINGS_MODULE) when settings.py is there to read. The worker and the
migration keep GlitchTip's own settings.

WHERE IT ACTS. Only on the office's own hosts for GlitchTip (OFFICE_IDENTITY_HOSTS, the edge's routers), on a page
navigation (a GET; never one another site started — `Sec-Fetch-Site: cross-site` — and never a script's, an image's
or a style's fetch) that carries no session GlitchTip accepts, and the office's cookie (`dgo_session…` /
`authentik…`), which the browser holds on that host because the edge's admins gate stands in front of it. The
internal glitchtip:8000 (every DSN, the notifications poller) is never touched. Every other request goes on exactly
as without this file.

WHAT IT TRUSTS. Only the office's provider's answer about this browser's own cookie — the request the edge's own gate
makes (forward-auth `/auth/traefik/admins`; authentik's outpost on an authentik office). Never an `X-authentik-*`
header on the incoming request: any container on the office's network can reach glitchtip:8000 and write them.

WHO the answer is, is DECLARED (office-identity.json beside this file): an office user, or a group on a forward-auth
office, → one GlitchTip account, by e-mail, or `main` for the main account — the admin .env holds
(GLITCHTIP_ADMIN_EMAIL, made by hooks/push). The group `people` (a person the owner invited) never maps. Names are
asked before groups. An undeclared person, or a declared account that is missing or inactive: GlitchTip's own form
stands, and the reason is logged.

HOW IT SIGNS IN. With Django's own login() into GlitchTip's own session (the cookie GlitchTip's form would set), on
this very request, so the page and the SPA's first call are already the person. No account is created and no password
is read, typed or stored. The page that comes back carries GlitchTip's own «signed in» mark for its SPA as well
(`localStorage.isAuthenticated`, one inline script with the page's own CSP nonce): the SPA's route guard reads that mark
BEFORE it asks the server, so a browser that had never signed in to GlitchTip opened on its form although its session
was already the person (measured on vps1 at phone size, 2026-12-16).

Nothing here can stop GlitchTip: the compose loads settings.py only when it is there, settings.py keeps GlitchTip's
middleware unchanged when this file cannot be imported, a setting this file cannot read takes it out of the chain
(MiddlewareNotUsed), and a failure inside a request (the provider down, the account gone) lets the request go on as it
came.

Tests: python3 platform-base/glitchtip/test_office_identity.py
"""
import asyncio
import inspect
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    # Django's own test of an async middleware, and its own mark (GlitchTip's image has asgiref)
    from asgiref.sync import iscoroutinefunction, markcoroutinefunction
except ImportError:                               # this file's tests, outside the image
    if hasattr(inspect, "markcoroutinefunction"):                 # Python 3.12+
        iscoroutinefunction, markcoroutinefunction = inspect.iscoroutinefunction, inspect.markcoroutinefunction
    else:                                                         # Python 3.11: asyncio's marker, as asgiref sets it
        def markcoroutinefunction(func):
            func._is_coroutine = asyncio.coroutines._is_coroutine
            return func
        iscoroutinefunction = asyncio.iscoroutinefunction

PROVIDERS = {
    "forward-auth": "http://forward-auth:9078/auth/traefik/admins",
    "authentik": "http://authentik-server:9000/outpost.goauthentik.io/auth/traefik",
}
COOKIE_PREFIX = ("authentik", "dgo_session")
#: The group of a person the owner invited (platform-base/forward-auth/invite.go): never a declared account.
INVITED = "people"
#: The declaration's word for GlitchTip's main account: the admin .env holds (OFFICE_IDENTITY_MAIN).
MAIN = "main"
#: GlitchTip's own first backend (its settings' AUTHENTICATION_BACKENDS), so the session's user is read back by it.
BACKEND = "apps.users.auth_backends.ModelBackend"
HERE = os.path.dirname(os.path.abspath(__file__))


def log(message):
    print(f"office identity: {message}", file=sys.stderr, flush=True)


def host_name(value):
    """`glitchtip.example.com`, `https://glitchtip.example.com/` or `glitchtip.localhost:80` → its host name."""
    value = str(value or "").strip().lower()
    return urllib.parse.urlsplit(value if "://" in value else "//" + value).hostname or ""


def settings(env=os.environ):
    identity = env.get("DGO_IDENTITY", "")
    named = PROVIDERS.get(identity, PROVIDERS["authentik"])
    outpost = env.get("OFFICE_IDENTITY_OUTPOST") or named
    return {
        "outpost": outpost,
        # a group is an identity only on forward-auth, whose `admins` is the office's /setup owner (DGO-1982)
        "groups_count": outpost == PROVIDERS["forward-auth"],
        "hosts": {host_name(h) for h in env.get("OFFICE_IDENTITY_HOSTS", "").split(",") if host_name(h)},
        "main": env.get("OFFICE_IDENTITY_MAIN", "").strip(),
        "map_file": env.get("OFFICE_IDENTITY_MAP") or os.path.join(HERE, "office-identity.json"),
        "timeout": float(env.get("OFFICE_IDENTITY_TIMEOUT") or 4),
    }


def _as_list(value):
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [str(v).strip() for v in items if str(v).strip()]


def parse_map(text):
    """The declared office-identity → GlitchTip-account pairs of one map file's text."""
    pairs = []
    for entry in (json.loads(text) or {}).get("users") or []:
        if not isinstance(entry, dict):
            continue
        account = str(entry.get("glitchtip") or "").strip()
        names, groups = _as_list(entry.get("office")), _as_list(entry.get("groups"))
        if account and (names or groups):
            pairs.append({"glitchtip": account, "office": names, "groups": groups})
    return pairs


def declared_account(pairs, identity, groups_count):
    """The GlitchTip account the office declared for this identity — names before groups, `people` never."""
    groups = {g.strip() for g in str(identity.get("groups") or "").split("|") if g.strip()}
    if INVITED in groups:
        return ""
    claimed = {str(identity.get(k) or "").strip() for k in ("username", "email", "uid")} - {""}
    for pair in pairs:
        if any(n in claimed for n in pair["office"]):
            return pair["glitchtip"]
    if groups_count:
        for pair in pairs:
            if any(g in groups for g in pair["groups"]):
                return pair["glitchtip"]
    return ""


#: GlitchTip's SPA (6.2.2) starts its guard from `localStorage.getItem("isAuthenticated") === "true"` and redirects to
#: /login while it waits for the server; it writes the same key itself once the server answers.
SIGNED_IN_MARK = b'try{localStorage.setItem("isAuthenticated","true")}catch(e){}'
FIRST_SCRIPT = re.compile(rb"<script\b[^>]*>")
NONCE = re.compile(rb'\snonce="([A-Za-z0-9+/=_-]+)"')


def mark_signed_in(html):
    """The page with the SPA's «signed in» mark set before its first script runs — in an inline script carrying the
    nonce of the page's FIRST script tag (GlitchTip's own, its CSP's per-request nonce). None when that tag has none."""
    first = FIRST_SCRIPT.search(html)
    nonce = NONCE.search(first.group(0)) if first else None
    if not nonce:
        return None
    tag = b'<script nonce="' + nonce.group(1) + b'">' + SIGNED_IN_MARK + b"</script>"
    return html[:first.start()] + tag + html[first.start():]


def parse_cookies(header):
    """`[name, raw value]` pairs, as the browser sent them — passed on to the provider unchanged."""
    pairs = []
    for part in str(header or "").split(";"):
        name, eq, value = part.partition("=")
        if eq and name.strip():
            pairs.append((name.strip(), value.strip()))
    return pairs


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The provider's 302 («sign in first») is an answer, never a page to follow."""

    def redirect_request(self, *args, **kwargs):
        return None


#: never through a proxy from the environment: the browser's office cookie goes to the provider and nowhere else
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def django_deps():
    """GlitchTip's own pieces: is this request signed in, the active account of an e-mail, and Django's login()."""
    from asgiref.sync import sync_to_async
    from django.contrib.auth import get_user_model, login

    def find(email):
        return get_user_model().objects.filter(email__iexact=email, is_active=True).first()

    return {
        "signed_in": lambda request: bool(request.user.is_authenticated),
        "find": find,
        "login": lambda request, user: login(request, user, backend=BACKEND),
        # Django's own way to run a sync piece in an async stack: one thread, the one its ORM keeps connections on
        "offload": sync_to_async,
    }


class OfficeIdentityMiddleware:
    """The last of GlitchTip's middleware. `deps` are GlitchTip's own pieces (see `django_deps`), handed in so tests
    can stand in; `cfg` is `settings()`."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response, cfg=None, deps=None):
        self.get_response = get_response
        try:
            self.cfg = cfg or settings()
            self.deps = deps or django_deps()
        except Exception as exc:                  # a door that cannot be set up is no door, and GlitchTip still starts
            log(f"not installed, GlitchTip's own sign-in stands ({type(exc).__name__}: {exc})")
            from django.core.exceptions import MiddlewareNotUsed
            raise MiddlewareNotUsed(str(exc)) from exc
        self._map = None                          # (mtime, pairs)
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)
        if cfg is None:
            log(f"installed — asks {self.cfg['outpost']} on {', '.join(sorted(self.cfg['hosts'])) or 'no host'}, "
                f"declared in {self.cfg['map_file']}")

    def __call__(self, request):
        if self.is_async:
            return self.__acall__(request)
        signed_in = False
        if self.wanted(request.META):
            try:
                signed_in = self.enter(request)
            except Exception as exc:              # a sign-in helper never breaks a request
                log(f"skipped ({type(exc).__name__}: {exc})")
        response = self.get_response(request)
        return self.marked(response) if signed_in else response

    async def __acall__(self, request):
        signed_in = False
        if self.wanted(request.META):
            try:
                signed_in = await self.deps["offload"](self.enter)(request)
            except Exception as exc:              # a sign-in helper never breaks a request
                log(f"skipped ({type(exc).__name__}: {exc})")
        response = await self.get_response(request)
        return self.marked(response) if signed_in else response

    @staticmethod
    def marked(response):
        """GlitchTip's page, a signed-in browser's, with the SPA's «signed in» mark (mark_signed_in) — any other answer
        (not a 200, not HTML, streamed, no nonce to carry) exactly as it came."""
        try:
            if (response.status_code != 200 or getattr(response, "streaming", False)
                    or not str(response.get("Content-Type", "")).startswith("text/html")
                    or response.has_header("Content-Encoding")):
                return response
            html = mark_signed_in(response.content)
            if html is not None:
                response.content = html
                if response.has_header("Content-Length"):
                    response["Content-Length"] = str(len(html))
        except Exception as exc:                  # the page goes out unmarked, never broken
            log(f"the page was not marked ({type(exc).__name__}: {exc})")
        return response

    def wanted(self, meta):
        """A page the person opens on the office's GlitchTip host, with the office's cookie — asked of headers only, so
        every other request (the SPA's API calls, an event, the health probe) pays nothing."""
        if meta.get("REQUEST_METHOD") != "GET":
            return False
        if str(meta.get("HTTP_HOST") or "").split(":")[0].lower() not in self.cfg["hosts"]:
            return False
        # never a request another site started (a forged link would run as the main account), and never an asset's or a
        # script's fetch (one provider call per page, not per call)
        if str(meta.get("HTTP_SEC_FETCH_SITE") or "").lower() == "cross-site":
            return False
        mode = str(meta.get("HTTP_SEC_FETCH_MODE") or "").lower()
        # a browser that sends no Sec-Fetch-* (an old one) says «a page» by asking for HTML
        if mode != "navigate" and (mode or "text/html" not in str(meta.get("HTTP_ACCEPT") or "")):
            return False
        return any(k.lower().startswith(COOKIE_PREFIX) for k, _ in parse_cookies(meta.get("HTTP_COOKIE")))

    def mapping(self):
        try:
            stamp = os.stat(self.cfg["map_file"]).st_mtime
        except OSError:
            return []
        if not self._map or self._map[0] != stamp:
            try:
                with open(self.cfg["map_file"], encoding="utf-8") as fh:
                    self._map = (stamp, parse_map(fh.read()))
            except (OSError, ValueError, AttributeError, TypeError) as exc:     # not JSON, or not an object
                log(f"the declaration {self.cfg['map_file']} cannot be read ({exc}) — GlitchTip's own form stands")
                self._map = (stamp, [])
        return self._map[1]

    def who_is_this(self, meta, office_cookies):
        """Ask the office's own provider about this browser, as the edge does. None = not signed in, or not an admin."""
        uri = urllib.parse.quote(str(meta.get("PATH_INFO") or "/"), safe="/%:@!$&'()*+,;=-._~")
        if meta.get("QUERY_STRING"):
            uri += "?" + str(meta["QUERY_STRING"])
        ask = urllib.request.Request(self.cfg["outpost"], headers={
            "Cookie": "; ".join(f"{k}={v}" for k, v in office_cookies),
            "X-Forwarded-Host": str(meta.get("HTTP_HOST") or ""),
            "X-Forwarded-Proto": str(meta.get("HTTP_X_FORWARDED_PROTO") or "https"),
            "X-Forwarded-Uri": uri,
        })
        try:
            with _OPENER.open(ask, timeout=self.cfg["timeout"]) as answer:
                status, headers = answer.status, answer.headers
        except urllib.error.HTTPError:
            return None                           # 302/401 → «sign in first»; 403 → signed in, not an admin
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"the provider could not be asked ({exc}) — GlitchTip's own form stands")
            return None
        if not 200 <= status < 300:
            return None
        identity = {k: headers.get(f"X-Authentik-{k.capitalize()}") or ""
                    for k in ("username", "email", "uid", "groups")}
        return identity if identity["username"] or identity["email"] else None

    def enter(self, request):
        """Sign this browser's office identity in as its declared GlitchTip account. True when the request is signed in
        once this ran (by this door, or already); False, and why in the log, when GlitchTip's own form stands."""
        if self.deps["signed_in"](request):
            return True                           # a session GlitchTip accepts: left alone
        pairs = self.mapping()
        if not pairs:
            return False                          # nothing declared: GlitchTip's own form is the door
        office = [(k, v) for k, v in parse_cookies(request.META.get("HTTP_COOKIE"))
                  if k.lower().startswith(COOKIE_PREFIX)]
        identity = self.who_is_this(request.META, office)
        if not identity:
            return False
        who = identity["username"] or identity["email"]
        account = declared_account(pairs, identity, self.cfg["groups_count"])
        if account == MAIN:
            account = self.cfg["main"]
        if not account:
            invited = INVITED in str(identity.get("groups") or "").split("|")
            log(f"{who} is a person the owner invited ({INVITED}), never a GlitchTip account — GlitchTip's own form "
                "stands" if invited else f"{who} is not declared as a GlitchTip account ({self.cfg['map_file']}) — "
                "GlitchTip's own form stands")
            return False
        user = self.deps["find"](account)
        if user is None:
            log(f"the declared account {account} is not an active GlitchTip user — GlitchTip's own form stands")
            return False
        self.deps["login"](request, user)
        log(f"signed in {account} (the office's own {who})")
        return True
