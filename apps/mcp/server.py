""": server — the office's MCP server: one door for AI applications, in the office's own name.

WHAT IS SERVED HERE, and why each surface exists:

  POST /mcp                  MCP over Streamable HTTP (JSON-RPC 2.0, one JSON answer per request).
                             `initialize`, `notifications/initialized`, `ping`, `tools/list`,
                             `tools/call`. A bearer token is required on EVERY call — this is the
                             office, and a tool call can install an app.
  GET  /oauth/authorize      The consent screen. It sits BEHIND the edge's sign-in, so the person
                             approving a connector is a person authentik proved for this browser.
  POST /oauth/token          Code → token (PKCE S256) and refresh.
  POST /oauth/register       Dynamic client registration (RFC 7591) — how Claude's app introduces
                             itself with no human typing a secret.
  GET  /.well-known/…        RFC 9728 (protected resource) and RFC 8414 (authorization server).
  GET  /                     The screen: the connection URL, the tokens, the clients, the calls.
  GET  /healthz              liveness only.

WHY `/mcp` AND `/oauth/{token,register}` ARE NOT BEHIND THE SIGN-IN. An MCP client is not a browser:
it has no office cookie, and forwardAuth would answer it a login page it cannot fill. Those paths are
declared in app.json's `auth_exclude` and served by this app's OWN edge routers (docker-compose.yml),
with the bearer token as the gate — and the one path that DOES show a person something,
`/oauth/authorize`, stays behind the sign-in, because that is where identity comes from.

THE IDENTITY RULE (the same one the console keeps, DGO-1304). `X-authentik-username` is believed only
when the request came from the office's own edge (traefik), the link door, or the console — resolved
by name at start, never by taking a header's word. Any other caller on `traefik-network` can write
that header, and a container that believed it would hand out a token in somebody else's name.
"""
import json
import os
import socket
import secrets
import time
import urllib.parse

from fastapi import FastAPI, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, RedirectResponse,
                               Response)
from fastapi.staticfiles import StaticFiles

import mcp
import office  # noqa: F401 — imported for the apps it names in its own docstring; used by tools
import oauth
import store
from oauth import L   # what a person reads, in the DGO's language

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(HERE, "static", "index.html")

DEPLOYMENT = os.environ.get("DEPLOYMENT_NAME") or ""
DOMAIN = os.environ.get("DEPLOYMENT_DOMAIN") or "localhost"
FALLBACK_BASE = oauth.home(os.environ.get("MCP_BASE_URL") or "", DOMAIN)
CONSOLE_HOST = os.environ.get("CONSOLE_BASE_URL") or f"console.{DOMAIN}"
TRUSTED_NAMES = [n.strip() for n in (os.environ.get("MCP_TRUSTED_PROXIES")
                                     or f"traefik,console,dgo-link,traefik-{DEPLOYMENT},"
                                        f"console-{DEPLOYMENT},dgo-link-{DEPLOYMENT}").split(",")
                 if n.strip()]
OFFICE_NAME = os.environ.get("OFFICE_NAME") or DEPLOYMENT or "office"

SUPPORTED = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-06-18"
SERVER_INFO = {"name": "dgo-office", "version": "1.0.0"}   # its title is said at each `initialize`, in the DGO's language
INSTRUCTIONS = (
    "This is a digital office (DGO): apps in containers, declarations compiled to a running stack, "
    "work items in Plane, files in the drive. Start with office_status, then apps_list and "
    "tasks_list. A tool whose name says (change) alters the office and refuses to act unless the "
    "call carries \"confirm\": true — pass it only when the person asked for that change."
)

app = FastAPI(title="DGO MCP", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")

_SESSIONS = {}


# ── who is asking (the console's rule, kept here) ───────────────────────────────────────────────

_HOPS = {"at": 0.0, "ips": set()}


def hops() -> set:
    """The office's own edge, link door and console — by ADDRESS, resolved by name."""
    if _HOPS["ips"] and time.time() - _HOPS["at"] < 60:
        return _HOPS["ips"]
    ips = set()
    for name in TRUSTED_NAMES:
        try:
            ips |= {str(info[4][0]) for info in socket.getaddrinfo(name, None,
                                                                   proto=socket.IPPROTO_TCP)}
        except OSError:
            continue
    _HOPS.update(at=time.time(), ips=ips)
    return ips


def peer(request: Request) -> str:
    return (request.client.host if request.client else "") or ""


def from_edge(request: Request) -> bool:
    return peer(request) in hops()


def person(request: Request) -> str:
    """The signed-in person, or '' — never a header from somebody who is not the edge."""
    if not from_edge(request):
        return ""
    return (request.headers.get("x-authentik-username") or "").strip()


# The DGO's admins, as forward-auth names them in X-authentik-groups (`|`-joined) — the console's own set
# (platform-base/console/app.py ADMIN_GROUPS, DGO-1755): forward-auth's two names and authentik's own.
ADMIN_GROUPS = {"admins", "authentik-admins", "authentik Admins"}


def is_admin(request: Request) -> bool:
    """Whether the signed-in person is one of the DGO's admins — from the edge only, like person()."""
    if not from_edge(request):
        return False
    groups = {g.strip() for g in (request.headers.get("x-authentik-groups") or "").split("|")}
    return bool(groups & ADMIN_GROUPS)


def base_of(request: Request) -> str:
    """This app's own origin, from the edge's forwarded facts (it rebuilds them, a client cannot
    set them) — and only from the edge."""
    if from_edge(request):
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        proto = request.headers.get("x-forwarded-proto") or "http"
        if host:
            return oauth.base_of(proto.split(",")[0].strip(), host.split(",")[0].strip())
    if FALLBACK_BASE:
        return FALLBACK_BASE
    host = request.headers.get("host") or "mcp.localhost"
    return oauth.base_of(request.url.scheme or "http", host)


def own_base(request: Request) -> str:
    """Where this app itself answers — what a person copies and where the sign-in lives, also when the request came
    in on the console's host (oauth.own_base, DGO-4825)."""
    return oauth.own_base(base_of(request), CONSOLE_HOST, FALLBACK_BASE,
                          linked=bool(request.headers.get("x-dgo-office")))   # the link door writes it


def bearer(request: Request) -> str:
    head = request.headers.get("authorization") or ""
    return head[7:].strip() if head.lower().startswith("bearer ") else ""


def unauthorized(request: Request, why: str = "") -> Response:
    """401 with the RFC 9728 pointer — this is the one answer that teaches a client where the
    authorization server is. Without it the client reports "no authentication method", not a URL."""
    base = base_of(request)
    hdr = f'Bearer realm="dgo", resource_metadata="{base}/.well-known/oauth-protected-resource"'
    body = {"error": "unauthorized",
            "error_description": why or "this office needs a bearer token from its own sign-in"}
    resp = JSONResponse(body, status_code=401)
    resp.headers["WWW-Authenticate"] = hdr
    return resp


# ── health ──────────────────────────────────────────────────────────────────────────────────────

@app.get("/healthz")
def healthz():
    return {"ok": True, "tools": len(mcp.TOOLS), "writes": mcp.WRITES_ON,
            "store": os.path.exists(store.STATE_PATH)}


@app.get("/manifest")
def manifest():
    """The LIVE contract (platform-service.v1): what this service speaks, and what it offers."""
    return {"id": "mcp", "protocols": [{"name": "mcp.v1", "transport": "streamable-http",
                                        "endpoint": "/mcp", "auth": "oauth2-bearer"}],
            "ops": [{"name": "tools", "method": "POST", "path": "/mcp", "op": "tools/list"},
                    {"name": "call", "method": "POST", "path": "/mcp", "op": "tools/call"}],
            "capabilities": [{"name": "mcp", "type": "service", "interface": "mcp.v1"}],
            "tools": [{"name": t["name"], "read_only": t["annotations"]["readOnlyHint"],
                       "title": t["title"]} for t in mcp.TOOLS],
            "writes": mcp.WRITES_ON,
            "state": {"tools": len(mcp.TOOLS), "tokens": len(store.tokens()),
                      "clients": len(store.clients()), "calls": store.call_count()}}


# ── MCP over Streamable HTTP ────────────────────────────────────────────────────────────────────

def _rpc_error(mid, code: int, message: str, data=None) -> dict:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": mid, "error": err}


def _rpc_result(mid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _handle(rpc: dict, request: Request, token_rec: dict) -> dict | None:
    """One JSON-RPC message → its answer, or None for a notification (which is answered with 202)."""
    if not isinstance(rpc, dict) or rpc.get("jsonrpc") != "2.0":
        return _rpc_error((rpc or {}).get("id") if isinstance(rpc, dict) else None,
                          -32600, "not a JSON-RPC 2.0 message")
    mid, method = rpc.get("id"), rpc.get("method") or ""
    params = rpc.get("params") or {}
    if mid is None:                                   # a notification: act, answer nothing
        if method == "notifications/initialized":
            return None
        if method == "notifications/cancelled":
            return None
        return None
    if method == "initialize":
        asked = str(params.get("protocolVersion") or "")
        version = asked if asked in SUPPORTED else DEFAULT_PROTOCOL
        sess = secrets.token_urlsafe(18)
        _SESSIONS[sess] = {"at": time.time(), "version": version,
                           "client": (params.get("clientInfo") or {}).get("name") or "",
                           "token": token_rec.get("id")}
        return _rpc_result(mid, {"protocolVersion": version,
                                 "capabilities": {"tools": {"listChanged": False}},
                                 "serverInfo": {**SERVER_INFO, "title": L("הלשכה הדיגיטלית", "Digital Office (DGO)")}, "instructions": INSTRUCTIONS,
                                 "_session": sess})
    if method == "ping":
        return _rpc_result(mid, {})
    if method == "tools/list":
        return _rpc_result(mid, {"tools": mcp.wire_tools(token_rec.get("scope") or "",
                                                         admin=bool(token_rec.get("admin")))})
    if method == "resources/list":
        return _rpc_result(mid, {"resources": []})
    if method == "prompts/list":
        return _rpc_result(mid, {"prompts": []})
    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        started = time.time()
        result, log = mcp.call(name, args, {
            "person": token_rec.get("person") or "", "label": token_rec.get("label") or "",
            "client_id": token_rec.get("client_id") or "", "token_id": token_rec.get("id") or "",
            "scope": token_rec.get("scope") or "", "admin": bool(token_rec.get("admin")),
            "office": OFFICE_NAME})
        log["at"] = started
        log["base"] = base_of(request)
        store.add_call(log)
        mid_out = {k: v for k, v in result.items() if k in ("content", "structuredContent",
                                                            "isError")}
        return _rpc_result(mid, mid_out)
    return _rpc_error(mid, -32601, f"method not found: {method}")


@app.post("/mcp")
async def mcp_http(request: Request):
    token = bearer(request)
    rec = store.lookup(token) if token else None
    if not rec:
        return unauthorized(request, "" if token else "no Authorization: Bearer <token> header")
    if rec.get("kind") == "refresh":
        return unauthorized(request, "a refresh token is not a bearer token")
    try:
        body = await request.body()
        rpc = json.loads(body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError) as e:
        return JSONResponse(_rpc_error(None, -32700, f"parse error: {e}"), status_code=400)

    if isinstance(rpc, list):
        # 2025-06-18 removed batching. Answering a batch with one result would be answered as if it
        # were the whole batch; refuse it and say what to do.
        return JSONResponse(_rpc_error(None, -32600,
                                       "batch requests are not supported by this server; send one "
                                       "JSON-RPC message per HTTP request"), status_code=400)

    session = request.headers.get("mcp-session-id") or ""
    if session and session not in _SESSIONS:
        return JSONResponse(_rpc_error(None, -32600, "unknown session; initialize again"),
                            status_code=404)

    answer = _handle(rpc, request, rec)
    if answer is None:
        return Response(status_code=202)
    new_session = answer.get("result", {}).get("_session") if isinstance(answer.get("result"),
                                                                         dict) else None
    if new_session:
        answer["result"] = {k: v for k, v in answer["result"].items() if k != "_session"}
    resp = JSONResponse(answer)
    if new_session:
        resp.headers["Mcp-Session-Id"] = new_session
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/mcp")
def mcp_get():
    """No server-initiated stream: this office answers a call and is done. 405 is what the transport
    spec says to answer, and a client that asked for SSE falls back to plain POST."""
    return Response(status_code=405, headers={"Allow": "POST, DELETE"})


@app.delete("/mcp")
def mcp_delete(request: Request):
    _SESSIONS.pop(request.headers.get("mcp-session-id") or "", None)
    return Response(status_code=204)


# ── OAuth: discovery, registration, consent, tokens ─────────────────────────────────────────────

@app.get("/.well-known/oauth-protected-resource")
@app.get("/.well-known/oauth-protected-resource/mcp")
def prm(request: Request):
    return oauth.protected_resource_metadata(base_of(request), own_base(request))


@app.get("/.well-known/oauth-authorization-server")
def asm(request: Request):
    return oauth.authorization_server_metadata(own_base(request))


@app.post("/oauth/register")
async def register(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return JSONResponse({"error": "invalid_client_metadata",
                             "error_description": "the body must be JSON"}, status_code=400)
    uris = body.get("redirect_uris") or []
    if isinstance(uris, str):
        uris = [uris]
    uris = [u.strip() for u in uris if isinstance(u, str) and u.strip()]
    if not uris:
        return JSONResponse({"error": "invalid_redirect_uri",
                             "error_description": "redirect_uris is required"}, status_code=400)
    for uri in uris:
        problem = oauth.redirect_problem(uri)
        if problem:
            return JSONResponse({"error": "invalid_redirect_uri",
                                 "error_description": f"{uri}: {problem}"}, status_code=400)
    client = store.put_client({"client_id": store.new_id("dgo_mcp_client_"),
                               "client_name": (body.get("client_name") or "").strip()[:120],
                               "redirect_uris": uris, "created_at": time.time(),
                               "token_endpoint_auth_method": "none",
                               "software_id": (body.get("software_id") or "")[:120],
                               "software_version": (body.get("software_version") or "")[:40]})
    return JSONResponse(oauth.register_answer(client, base_of(request)), status_code=201)


_PENDING = {}


def _authorize_params(source: dict) -> dict:
    return {"response_type": (source.get("response_type") or "code"),
            "client_id": (source.get("client_id") or "").strip(),
            "redirect_uri": (source.get("redirect_uri") or "").strip(),
            "code_challenge": (source.get("code_challenge") or "").strip(),
            "code_challenge_method": (source.get("code_challenge_method") or "").strip(),
            "state": source.get("state") or "",
            "scope": (source.get("scope") or oauth.SCOPE).strip(),
            "resource": source.get("resource") or ""}


def _problem(p: dict) -> str:
    if p["response_type"] != "code":
        return "response_type must be 'code'"
    client = store.get_client(p["client_id"])
    if not client:
        return "unknown client_id — register first (/oauth/register)"
    if p["redirect_uri"] not in (client.get("redirect_uris") or []):
        return "redirect_uri is not one this client registered"
    if not p["code_challenge"]:
        return "code_challenge is required (PKCE, S256)"
    if p["code_challenge_method"].upper() != "S256":
        return "code_challenge_method must be S256"
    return ""


def _redirect_with(uri: str, params: dict) -> RedirectResponse:
    place = urllib.parse.urlsplit(uri)
    query = dict(urllib.parse.parse_qsl(place.query, keep_blank_values=True))
    query.update({k: v for k, v in params.items() if v != ""})
    return RedirectResponse(urllib.parse.urlunsplit(
        (place.scheme, place.netloc, place.path, urllib.parse.urlencode(query), "")), status_code=302)


@app.get("/oauth/authorize")
async def authorize_get(request: Request):
    who = person(request)
    if not who:
        return HTMLResponse(
            oauth.page_head() + "</head><body style=\"font:16px system-ui;padding:32px\"><h1>"
            + L("צריך להיכנס ללשכה", "Sign in to the DGO first") + "</h1><p>"
            + L("דף האישור הזה נועד לאדם מחובר. היכנסו ללשכה ואז חזרו לקישור.",
                "This approval page is for someone who is signed in. Sign in to the DGO, then open the link again.")
            + "</p></body></html>", status_code=401)
    p = _authorize_params(dict(request.query_params))
    problem = _problem(p)
    if problem:
        return JSONResponse({"error": "invalid_request", "error_description": problem},
                            status_code=400)
    rid = secrets.token_urlsafe(12)
    _PENDING[rid] = {"params": p, "person": who, "at": time.time()}
    client_name = store.get_client(p["client_id"]).get("client_name") or ""
    return HTMLResponse(oauth.consent_page(
        action=base_of(request) + "/oauth/authorize", request_id=rid, client_name=client_name,
        person=who, redirect=p["redirect_uri"]))


@app.post("/oauth/authorize")
async def authorize_post(request: Request):
    who = person(request)
    if not who:
        return JSONResponse({"error": "unauthorized", "error_description": "office sign-in needed"},
                            status_code=401)
    form = dict(await request.form())
    rid = (form.get("request_id") or "").strip()
    pending = _PENDING.pop(rid, None)
    if not pending or time.time() - pending["at"] > 900:
        return JSONResponse({"error": "invalid_request",
                             "error_description": "this consent request expired — start again"},
                            status_code=400)
    p = pending["params"]
    if form.get("decision") != "allow":
        return _redirect_with(p["redirect_uri"], {"error": "access_denied",
                                                  "error_description": "the person declined",
                                                  "state": p["state"]})
    code = secrets.token_urlsafe(32)
    store.put_code(code, {"client_id": p["client_id"], "redirect_uri": p["redirect_uri"],
                          "challenge": p["code_challenge"], "person": who, "admin": is_admin(request),
                          "scope": p["scope"], "resource": p["resource"],
                          "created_at": time.time()})
    return _redirect_with(p["redirect_uri"], {"code": code, "state": p["state"]})


async def _token_body(request: Request) -> dict:
    """`application/x-www-form-urlencoded` (what OAuth says) or JSON (what people test with)."""
    ctype = (request.headers.get("content-type") or "").lower()
    if "application/json" in ctype:
        try:
            return dict(await request.json())
        except ValueError:
            return {}
    return dict(await request.form())


@app.post("/oauth/token")
async def token(request: Request):
    body = await _token_body(request)
    grant = (body.get("grant_type") or "").strip()
    base = base_of(request)
    if grant == "authorization_code":
        code = (body.get("code") or "").strip()
        verifier = (body.get("code_verifier") or "").strip()
        client_id = (body.get("client_id") or "").strip()
        redirect = (body.get("redirect_uri") or "").strip()
        rec = store.take_code(code)
        if not rec:
            return JSONResponse({"error": "invalid_grant",
                                 "error_description": "unknown, used or expired code"},
                                status_code=400)
        if client_id and client_id != rec.get("client_id"):
            return JSONResponse({"error": "invalid_grant",
                                 "error_description": "this code was not issued to that client"},
                                status_code=400)
        if redirect and redirect != rec.get("redirect_uri"):
            return JSONResponse({"error": "invalid_grant",
                                 "error_description": "redirect_uri does not match the code"},
                                status_code=400)
        problem = oauth.pkce_problem(rec.get("challenge") or "", "S256", verifier)
        if problem:
            return JSONResponse({"error": "invalid_grant", "error_description": problem},
                                status_code=400)
        minted = store.mint(rec.get("person") or "", label=_label_for(rec), client_id=client_id,
                            with_refresh=True, admin=bool(rec.get("admin")))
        return {"access_token": minted["token"], "token_type": "Bearer",
                "expires_in": store.ACCESS_TTL, "refresh_token": minted["refresh_token"],
                "scope": rec.get("scope") or oauth.SCOPE}

    if grant == "refresh_token":
        old = (body.get("refresh_token") or "").strip()
        rec = store.lookup(old, touch=False)
        if not rec or rec.get("kind") != "refresh":
            return JSONResponse({"error": "invalid_grant",
                                 "error_description": "unknown or revoked refresh token"},
                                status_code=400)
        store.revoke(rec["id"])
        minted = store.mint(rec.get("person") or "", rec.get("label") or "",
                            client_id=rec.get("client_id") or "", with_refresh=True,
                            scope=rec.get("scope") or "", admin=bool(rec.get("admin")))
        return {"access_token": minted["token"], "token_type": "Bearer",
                "expires_in": store.ACCESS_TTL, "refresh_token": minted["refresh_token"],
                "scope": oauth.SCOPE}

    return JSONResponse({"error": "unsupported_grant_type",
                         "error_description": f"grant_type '{grant}' is not served here "
                                              f"(authorization_code, refresh_token)"},
                        status_code=400)


def _label_for(rec: dict) -> str:
    """The token's name for a person: the client that asked, so the screen says which app it was."""
    client = store.get_client(rec.get("client_id") or "") or {}
    return (client.get("client_name") or client.get("software_id") or "connector")[:80]


@app.post("/oauth/revoke")
async def revoke(request: Request):
    body = await _token_body(request)
    tok = (body.get("token") or "").strip()
    rec = store.lookup(tok, touch=False) if tok else None
    if rec:
        store.revoke(rec["id"])
    return Response(status_code=200)


# ── the screen ─────────────────────────────────────────────────────────────────────────────────

@app.get("/")
def screen(request: Request):
    who = person(request)
    if not who and os.environ.get("MCP_SCREEN_OPEN", "").lower() in ("1", "true", "yes"):
        who = "anonymous"
    if not who:
        return HTMLResponse(
            oauth.page_head() + "</head><body style=\"font:16px system-ui;padding:32px\"><h1>"
            + L("MCP — חיבור סוכנים ללשכה", "MCP — connect agents to the DGO") + "</h1><p>"
            + L("המסך הזה נפתח מתוך הלשכה, אחרי כניסה. היכנסו לקונסול ופתחו את האריח «MCP».",
                "This screen opens from inside the DGO, after signing in. Open the console and press the “MCP” tile.")
            + "</p></body></html>",
            status_code=401)
    return FileResponse(INDEX, media_type="text/html")


def _require_person(request: Request):
    who = person(request)
    if not who and os.environ.get("MCP_SCREEN_OPEN", "").lower() not in ("1", "true", "yes"):
        return None
    return who or "anonymous"


@app.get("/api/state")
def api_state(request: Request):
    who = _require_person(request)
    if not who:
        return JSONResponse({"error": "open this screen from the office console"}, status_code=401)
    return {"office": OFFICE_NAME, "endpoint": own_base(request) + "/mcp", "person": who,
            "writes": mcp.WRITES_ON, "tools": len(mcp.TOOLS),
            "auth_note": L("אסימון נדרש לכל קריאה. בלי אסימון השרת מחזיר 401 עם כתובת ה-OAuth, והקליינט נרשם בעצמו.",
                           "Every call needs a token. Without one the server answers 401 with the OAuth address, and the client registers itself."),
            "tokens": store.tokens(), "clients": store.clients(),
            "calls": store.calls(50), "call_count": store.call_count()}


@app.post("/api/tokens")
async def api_mint(request: Request):
    who = _require_person(request)
    if not who:
        return JSONResponse({"error": "open this screen from the office console"}, status_code=401)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    label = (body.get("label") or "").strip()[:80] or "manual"
    minted = store.mint(who, label, admin=is_admin(request))
    return {"token": minted["token"], "id": minted["record"]["id"], "label": label, "person": who,
            "expires_in": store.ACCESS_TTL}


@app.post("/api/tokens/{tok_id}/revoke")
def api_revoke(tok_id: str, request: Request):
    who = _require_person(request)
    if not who:
        return JSONResponse({"error": "open this screen from the office console"}, status_code=401)
    return {"revoked": store.revoke(tok_id)}


@app.post("/api/clients/{client_id}/drop")
def api_drop(client_id: str, request: Request):
    who = _require_person(request)
    if not who:
        return JSONResponse({"error": "open this screen from the office console"}, status_code=401)
    return {"dropped": store.drop_client(client_id)}


@app.get("/api/tools")
def api_tools(request: Request):
    """The tool list, for a person reading rather than a client asking (the same registry) — what THIS person's
    connector would be offered."""
    return {"tools": mcp.wire_tools(admin=is_admin(request))}


# ── the container's own door (hooks/, and only from inside this container) ───────────────────────
#
# `dgo mcp …` reaches the app through `docker exec` and asks LOOPBACK — there is no sign-in on that
# hop, and there is nobody to sign in: the operator is already root on the engine. Anything that is
# not the container's own loopback is refused, so this is not a second way into the office from the
# network.

#: a header that says a request came through somebody else — the operator's own call (docker exec, loopback) never
#: carries one, so a request that does is not the operator's, whatever its peer says
_FORWARDED = ("x-forwarded-for", "forwarded", "x-real-ip", "x-forwarded-host")


def _loopback(request: Request) -> bool:
    """The operator inside this container: the raw peer is loopback (the image runs uvicorn with --no-proxy-headers, so
    no header can set it) and nothing says the request was forwarded. No peer at all is not loopback (DGO-3062)."""
    if any(request.headers.get(h) for h in _FORWARDED):
        return False
    return peer(request) in ("127.0.0.1", "::1")


@app.get("/api/local/state")
def local_state(request: Request):
    if not _loopback(request):
        return JSONResponse({"error": "this door is the container's own loopback only"},
                            status_code=403)
    return {"office": OFFICE_NAME, "base": FALLBACK_BASE, "writes": mcp.WRITES_ON,
            "tools": [{"name": t["name"], "read_only": t["annotations"]["readOnlyHint"],
                       "title": t["title"], "description": t["description"]} for t in mcp.TOOLS],
            "tokens": store.tokens(), "clients": store.clients(), "calls": store.calls(20),
            "call_count": store.call_count()}


@app.post("/api/local/token")
async def local_token(request: Request):
    if not _loopback(request):
        return JSONResponse({"error": "this door is the container's own loopback only"},
                            status_code=403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    who = (os.environ.get("OFFICE_OWNER") or "").strip() or L("מפעיל הלשכה", "The DGO's operator")
    label = (body.get("label") or "office operator").strip()[:80]
    # The operator's own door may say how long (`ttl` seconds, 0 = until revoked — a token an office keeps in its vault
    # and serves to a linked office, DGO-3062) and what it may call (`scope`, mcp.SCOPES). Both are refused, not
    # guessed, when they are not what they claim to be.
    ttl = body.get("ttl", store.ACCESS_TTL)
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 0:
        return JSONResponse({"error": "ttl is a whole number of seconds, 0 = until revoked"}, status_code=400)
    scope = body.get("scope") or ""
    if scope not in mcp.SCOPES:
        return JSONResponse({"error": f"no scope «{scope}» — known: {', '.join(s for s in mcp.SCOPES if s)}"},
                            status_code=400)
    # the operator's own door is the machine itself (loopback inside this container): an admin's act by definition
    minted = store.mint(who, label, ttl=ttl, scope=scope, admin=True)
    return {"token": minted["token"], "id": minted["record"]["id"], "person": who, "label": label,
            "scope": scope, "expires_at": minted["record"]["expires_at"]}


@app.post("/api/local/revoke")
async def local_revoke(request: Request):
    if not _loopback(request):
        return JSONResponse({"error": "this door is the container's own loopback only"},
                            status_code=403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    return {"revoked": store.revoke((body.get("id") or "").strip())}
