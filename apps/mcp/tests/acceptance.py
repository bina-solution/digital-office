#!/usr/bin/env python3
""": acceptance — the promises of this app, checked against the RUNNING app, over its own HTTP.

    docker exec -i mcp-hp python3 - < apps/mcp/tests/acceptance.py
    python3 apps/mcp/tests/acceptance.py http://127.0.0.1:8080     # from inside the container

It proves, in order, the chain a real MCP client walks: discovery documents, the 401 that carries
`resource_metadata`, registration, the initialize handshake, the tool list, a REAL read tool against
the office, the write guard, the transport's refusals, and revocation. Every check prints one line
and its exit status is the verdict (0 = every promise held).

Reads only. The one write it performs is minting a token through the container's own loopback door
and revoking it at the end, so a run leaves nothing behind.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MCP_URL")
        or "http://127.0.0.1:8080").rstrip("/")
TIMEOUT = float(os.environ.get("MCP_ACCEPT_TIMEOUT") or 60)
FAILS = []
PASSES = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    (PASSES if ok else FAILS).append(name)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"   — {detail}" if detail and not ok else ""))
    return ok


def http(method: str, path: str, body=None, headers=None, token: str = ""):
    """(status, headers, parsed-or-text). A 4xx is an ANSWER here, not an exception."""
    url = path if path.startswith("http") else BASE + path
    data = None
    hdrs = {"Accept": "application/json, text/event-stream"}
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if token:
        hdrs["Authorization"] = "Bearer " + token
    hdrs.update(headers or {})
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
            status, head = r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status, head = e.code, dict(e.headers)
    except (urllib.error.URLError, OSError) as e:
        return -1, {}, {"error": f"{type(e).__name__}: {e}"}
    try:
        return status, head, json.loads(raw) if raw.strip() else {}
    except ValueError:
        return status, head, raw


def rpc(method: str, params=None, token: str = "", session: str = "", mid=1):
    headers = {"Mcp-Session-Id": session} if session else {}
    body = {"jsonrpc": "2.0", "id": mid, "method": method}
    if params is not None:
        body["params"] = params
    return http("POST", "/mcp", body, headers, token=token)


def main() -> int:
    print(f"\n  acceptance against {BASE}\n")

    status, _, doc = http("GET", "/healthz")
    check("healthz answers", status == 200 and (doc or {}).get("ok") is True, str(doc)[:120])

    status, _, doc = http("GET", "/manifest")
    check("manifest declares the tool list", status == 200 and len((doc or {}).get("tools") or []) >= 12,
          f"HTTP {status}")

    status, _, doc = http("GET", "/.well-known/oauth-protected-resource")
    check("RFC 9728: the resource is the /mcp endpoint",
          status == 200 and str((doc or {}).get("resource")).endswith("/mcp"), str(doc)[:160])
    check("RFC 9728: an authorization server is named",
          bool((doc or {}).get("authorization_servers")), str(doc)[:160])

    status, _, doc = http("GET", "/.well-known/oauth-authorization-server")
    doc = doc or {}
    check("RFC 8414: authorization/token/registration endpoints",
          all(doc.get(k) for k in ("authorization_endpoint", "token_endpoint",
                                   "registration_endpoint")), str(doc)[:200])
    check("RFC 8414: PKCE S256 only", doc.get("code_challenge_methods_supported") == ["S256"])

    status, head, doc = http("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    www = head.get("WWW-Authenticate") or head.get("www-authenticate") or ""
    check("a call without a token is 401", status == 401, f"HTTP {status}")
    check("the 401 points at the resource metadata", "resource_metadata=" in www, www[:160])

    status, _, doc = http("POST", "/oauth/register", {
        "client_name": "acceptance", "redirect_uris": ["http://127.0.0.1:45789/callback"],
        "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        "token_endpoint_auth_method": "none"})
    client = (doc or {}).get("client_id")
    check("a client registers itself (DCR)", status == 201 and bool(client), f"HTTP {status}")

    status, _, doc = http("POST", "/oauth/register", {
        "client_name": "bad", "redirect_uris": ["http://evil.example/cb"]})
    check("a redirect that is not loopback or https is refused", status == 400, f"HTTP {status}")

    status, _, doc = http("GET", "/oauth/authorize?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": client or "x", "redirect_uri": "http://127.0.0.1:45789/callback",
        "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
        "code_challenge_method": "S256", "state": "s"}))
    check("the consent screen needs the office's sign-in (no identity here)",
          status == 401, f"HTTP {status}")

    status, _, doc = http("POST", "/api/local/token", {"label": "acceptance"})
    token = (doc or {}).get("token") if isinstance(doc, dict) else None
    if not token:                                     # through the edge: use a token given to us
        token = os.environ.get("MCP_TOKEN") or ""
    check("a token exists to call with", bool(token), str(doc)[:160])
    if not token:
        return summary()

    status, head, doc = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                           "clientInfo": {"name": "acceptance", "version": "1"}},
                            token=token)
    doc = doc or {}
    session = head.get("Mcp-Session-Id") or head.get("mcp-session-id") or ""
    check("initialize answers a protocol version",
          status == 200 and bool((doc.get("result") or {}).get("protocolVersion")), str(doc)[:160])
    check("initialize names the server",
          ((doc.get("result") or {}).get("serverInfo") or {}).get("name") == "dgo-office")
    check("a session id is issued", bool(session))

    status, _, doc = rpc("tools/list", token=token, session=session)
    tools = ((doc or {}).get("result") or {}).get("tools") or []
    names = {t.get("name") for t in tools}
    check("tools/list answers the office's tools", len(tools) >= 12, f"{len(tools)} tools")
    check("the read set is there",
          {"office_status", "apps_list", "tasks_list", "drive_list"} <= names, str(sorted(names)))
    check("the change set is there", {"app_enable", "app_install", "task_open"} <= names)
    check("every tool declares a schema and annotations",
          all(t.get("inputSchema") and isinstance((t.get("annotations") or {}).get("readOnlyHint"),
                                                  bool) for t in tools))

    status, _, doc = rpc("tools/call", {"name": "office_status", "arguments": {}}, token=token,
                         session=session, mid=2)
    result = (doc or {}).get("result") or {}
    text = "\n".join(c.get("text", "") for c in result.get("content") or [])
    check("a REAL read tool answers from the office", status == 200 and not result.get("isError")
          and "apps:" in text, text[:200])

    status, _, doc = rpc("tools/call", {"name": "apps_list", "arguments": {"layer": 3}},
                         token=token, session=session, mid=3)
    result = (doc or {}).get("result") or {}
    check("apps_list answers rows", status == 200 and not result.get("isError"),
          json.dumps(result)[:200])

    status, _, doc = rpc("tools/call", {"name": "app_disable", "arguments": {"id": "calculator"}},
                         token=token, session=session, mid=4)
    result = (doc or {}).get("result") or {}
    text = "\n".join(c.get("text", "") for c in result.get("content") or [])
    check("a change tool refuses without confirm", "Not done" in text and "confirm" in text,
          text[:200])

    status, _, doc = rpc("tools/call", {"name": "no_such_tool", "arguments": {}}, token=token,
                         session=session, mid=5)
    check("an unknown tool is a tool error, not a crash",
          ((doc or {}).get("result") or {}).get("isError") is True, json.dumps(doc)[:160])

    status, _, doc = rpc("no/such/method", token=token, session=session, mid=6)
    check("an unknown method is JSON-RPC -32601",
          ((doc or {}).get("error") or {}).get("code") == -32601, json.dumps(doc)[:160])

    status, _, _ = http("POST", "/mcp", [{"jsonrpc": "2.0", "id": 1, "method": "ping"}],
                        token=token)
    check("a JSON-RPC batch is refused with a sentence", status == 400, f"HTTP {status}")

    status, _, _ = http("GET", "/mcp", token=token)
    check("GET /mcp answers 405 (no server-initiated stream)", status == 405, f"HTTP {status}")

    status, _, doc = rpc("tools/list", token=token)   # before revoking: this must still work
    check("a live token still works", ((doc or {}).get("result") or {}).get("tools") is not None,
          json.dumps(doc)[:120])

    # revoke, then prove the token is dead
    status, _, state = http("GET", "/api/local/state")
    mine = [t for t in ((state or {}).get("tokens") or []) if t.get("label") == "acceptance"]
    if mine:
        http("POST", "/api/local/revoke", {"id": mine[0]["id"]})
        status, head, _ = http("POST", "/mcp", {"jsonrpc": "2.0", "id": 9, "method": "tools/list"},
                               token=token)
        check("a revoked token is refused", status == 401, f"HTTP {status}")
    else:
        check("a revoked token is refused (skipped: token was not minted here)", False,
              "no minted token to revoke")

    return summary()


def summary() -> int:
    print(f"\n  {len(PASSES)} passed, {len(FAILS)} failed")
    if FAILS:
        print("  failed: " + "; ".join(FAILS))
    print()
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
