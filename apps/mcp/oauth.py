""": oauth — the office's own authorization server, the smallest one a connector needs.

WHY THIS EXISTS AT ALL. A remote MCP server is used by an application that is not a browser and has
no office session: Claude's desktop app reaches the URL, is told 401 with a `resource_metadata`
pointer (RFC 9728), reads the authorization server's metadata (RFC 8414), registers itself (RFC
7591 dynamic client registration), sends the person to `/oauth/authorize`, and exchanges the code
for a bearer token with PKCE (RFC 7636, S256). Every one of those steps is here, and nothing else is:

  * a client is PUBLIC (`token_endpoint_auth_method: none`) — there is no client secret to leak,
    and a code is only ever redeemed with the verifier the sender of that code made;
  * the PERSON is the office's own sign-in: `/oauth/authorize` sits behind the edge's forwardAuth,
    so the identity the consent screen shows, and the identity the token carries, is the one
    authentik proved for this browser — never a header a caller could write;
  * a token is opaque, stored hashed, and names a person (`dgo_mcp_…`). It is not a JWT: revoking it
    is a write, not a wait.

What it is NOT: an identity provider. It does not authenticate anyone, holds no password, and can
mint nothing for a browser that has not already signed in to the office.
"""
import base64
import hashlib
import html
import os
import re
import urllib.parse

import kept_language

SCOPE = "office"
ALLOWED_GRANTS = ["authorization_code", "refresh_token"]


def L(he: str, en: str) -> str:
    """What a person reads from this server, in the DGO's declared language, asked at every page: a switch of the
    language needs no restart (DGO-3868; the screen has the same `L` from bina-lang.js)."""
    return en if kept_language.declared() == "en" else he


def page_head() -> str:
    """The opening of a page this server writes itself: its language and direction."""
    return '<!doctype html><html lang="' + L('he" dir="rtl', 'en" dir="ltr') + '"><head><meta charset="utf-8">'


def base_of(scheme: str, host: str) -> str:
    """The origin this request arrived at — from the edge's own forwarded facts, which traefik
    rebuilds from the request and a client cannot set."""
    return f"{scheme or 'http'}://{host}".rstrip("/")


def home(base_url: str, domain: str) -> str:
    """This app's own address when no request says it — `MCP_BASE_URL` is a bare host in .env (the compiler's routers
    want it bare), so the scheme is decided here: https on a public name, http on the DGO's own computer."""
    host = (base_url or "").strip().rstrip("/")
    if "//" in host:
        return host
    if not host:
        host = "mcp.localhost:8080" if (domain or "localhost") == "localhost" else f"mcp.{domain}"
    local = host.partition(":")[0].endswith("localhost")
    return f"{'http' if local else 'https'}://{host}"


def own_base(base: str, console: str, home_base: str, linked: bool = False) -> str:
    """The address an app is given, never the console's that frames this screen (DGO-4825): `base` is where the request
    arrived, and inside the console that is `console.<domain>`. On the DGO's own console the answer is this app's own
    host by the same scheme and port; on a linked DGO's console it is `home_base`, whole — `linked` says so, because
    every DGO has a `console.localhost` and its name alone does not tell whose it is."""
    at = urllib.parse.urlsplit(base)
    name = (at.hostname or "").lower()
    if name != (console or "").partition(":")[0].lower() and not name.startswith("console."):
        return base
    if linked:
        return home_base
    own = urllib.parse.urlsplit(home_base).hostname or ""
    if name == "console.localhost":
        own = "mcp.localhost"
    elif name != (console or "").partition(":")[0].lower():
        return home_base
    return f"{at.scheme}://{own}" + (f":{at.port}" if at.port else "")


def resource(base: str) -> str:
    """The MCP endpoint's canonical URI — the audience a token is issued for."""
    return base + "/mcp"


def _clean(uri: str) -> str:
    u = urllib.parse.urlsplit(uri or "")
    return urllib.parse.urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path or "/", u.query, ""))


def redirect_problem(uri: str) -> str:
    """'' for an acceptable redirect, else the sentence that refuses it.

    A remote MCP client's only two homes are a loopback callback (RFC 8252, the native app) and an
    https URL (a hosted client). Anything else — a bare http origin that is not the person's own
    machine, a scheme like `javascript:`, a fragment — is refused, because an open redirect here is
    an access token handed to whoever asked first.
    """
    if not uri:
        return "redirect_uri is required"
    u = urllib.parse.urlsplit(uri)
    if u.fragment:
        return "redirect_uri must not carry a fragment"
    if u.scheme == "https" and u.netloc:
        return ""
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost", "::1") and u.netloc:
        return ""
    return "redirect_uri must be https, or http on the client's own loopback (127.0.0.1/localhost)"


def register_answer(client: dict, base: str) -> dict:
    return {"client_id": client["client_id"], "client_name": client.get("client_name") or "",
            "redirect_uris": client.get("redirect_uris") or [],
            "grant_types": ALLOWED_GRANTS, "response_types": ["code"],
            "token_endpoint_auth_method": "none", "scope": SCOPE,
            "client_id_issued_at": int(client.get("created_at") or 0)}


def authorization_server_metadata(base: str) -> dict:
    """RFC 8414. The endpoints are absolute, on the SAME origin the client discovered — one host for
    everything is what makes a connector's configuration one URL."""
    return {
        "issuer": base,
        "authorization_endpoint": base + "/oauth/authorize",
        "token_endpoint": base + "/oauth/token",
        "registration_endpoint": base + "/oauth/register",
        "revocation_endpoint": base + "/oauth/revoke",
        "scopes_supported": [SCOPE],
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ALLOWED_GRANTS,
        "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
        "code_challenge_methods_supported": ["S256"],
        "service_documentation": base + "/",
        "ui_locales_supported": ["he", "en"],
    }


def protected_resource_metadata(base: str, server: str = "") -> dict:
    """RFC 9728 — what a 401 points at, and the one place that names the authorization server. The resource is the
    address the client itself used (it compares the two); `server` is where the sign-in lives, when that is another
    host: the console's `/mcp` is this door too, its sign-in is on this app's own host (DGO-4825)."""
    return {"resource": resource(base), "authorization_servers": [server or base],
            "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"],
            "resource_name": L("הלשכה הדיגיטלית", "Digital Office (DGO)"),
            "resource_documentation": base + "/"}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def pkce_challenge(verifier: str, method: str = "S256") -> str:
    return _b64(hashlib.sha256(verifier.encode("ascii")).digest())


def pkce_problem(challenge: str, method: str, verifier: str) -> str:
    """'' when the verifier answers the challenge the client registered.

    S256 only. `plain` is refused on purpose: it turns a leaked code into a usable one, which is the
    single thing PKCE exists to prevent.
    """
    if not challenge:
        return "code_challenge is required (PKCE, S256)"
    if (method or "").upper() != "S256":
        return "code_challenge_method must be S256 (plain is refused)"
    if not verifier:
        return "code_verifier is required"
    if not re.fullmatch(r"[A-Za-z0-9\-._~]{43,128}", verifier):
        return "code_verifier must be 43–128 characters of [A-Za-z0-9-._~]"
    if _b64(hashlib.sha256(verifier.encode("ascii")).digest()) != challenge:
        return "code_verifier does not answer the code_challenge"
    return ""


CONSENT_HTML = """{head}
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{--bg:#f3f5f7;--ink:#1f2a17;--muted:#6a7068;--line:#dcdfde;--accent:#56693f;--btn:#475734}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,
"Segoe UI",Roboto,"Noto Sans Hebrew",sans-serif;display:flex;min-height:100vh;align-items:center;
justify-content:center;padding:24px}}
.card{{width:100%;max-width:520px;background:#fff;border:1px solid var(--line);border-radius:16px;
padding:28px}}
h1{{font-size:20px;margin:0 0 6px}}
p{{margin:10px 0;color:var(--muted)}}
.who{{font-weight:600;color:var(--ink)}}
dl{{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;margin:18px 0;font-size:14px}}
dt{{color:var(--muted)}}dd{{margin:0;overflow-wrap:anywhere;font-family:ui-monospace,monospace}}
.acts{{display:flex;gap:10px;margin-top:22px}}
button{{flex:1;padding:12px 16px;border-radius:10px;border:1px solid var(--line);background:#fff;
color:var(--ink);font:inherit;cursor:pointer}}
button.ok{{background:var(--btn);color:#fff;border-color:var(--btn)}}
footer{{margin-top:18px;font-size:13px;color:var(--muted)}}
</style></head><body><div class="card">
<h1>{ask}</h1>
<p>{wants} <span class="who">{person}</span>.</p>
<dl><dt>{t_app}</dt><dd>{client}</dd>
<dt>{t_back}</dt><dd>{redirect}</dd>
<dt>{t_may}</dt><dd>{may}</dd></dl>
<form method="post" action="{action}">
<input type="hidden" name="request_id" value="{request_id}">
<div class="acts"><button name="decision" value="deny">{deny}</button>
<button class="ok" name="decision" value="allow">{allow}</button></div>
</form>
<footer>{footer}</footer>
</div></body></html>"""


def consent_page(action: str, request_id: str, client_name: str, person: str, redirect: str) -> str:
    client = html.escape(client_name or L("אפליקציה", "an app"))
    return CONSENT_HTML.format(
        head=page_head(), action=html.escape(action), request_id=html.escape(request_id), client=client,
        person=html.escape(person or "—"), redirect=html.escape(redirect),
        title=L("חיבור אפליקציה ללשכה", "Connect an app to the DGO"),
        ask=L("לחבר את {} ללשכה?", "Connect {} to the DGO?").format(client),
        wants=L("האפליקציה מבקשת גישה ללשכה הדיגיטלית בשם", "The app asks for access to the DGO in the name of"),
        t_app=L("אפליקציה", "App"), t_back=L("תחזור אל", "Returns to"), t_may=L("הרשאה", "Permission"),
        may=L("קריאה ומשימות, ופעולות שינוי רק באישור מפורש", "Reading and work items; changes only with explicit approval"),
        deny=L("ביטול", "Cancel"), allow=L("אישור החיבור", "Approve"),
        footer=L("כל קריאה של האפליקציה נרשמת בלשכה עם שמך. אפשר לנתק בכל רגע במסך «MCP».",
                 "Every call the app makes is recorded in the DGO under your name. You can disconnect it at any time on the “MCP” screen."))
