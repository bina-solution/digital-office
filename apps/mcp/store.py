""": store — everything this app must remember, in ONE file it owns.

What is kept, and why each one exists:

  clients  OAuth clients registered through DCR (Claude's connector registers itself). A client is
           public (`token_endpoint_auth_method: none`), so a `client_secret` is never stored.
  codes    authorization codes, single use, 10 minutes, bound to the client, the redirect URI and
           the PKCE challenge — the four things a code must not be repurposed for.
  tokens   access + refresh tokens, stored HASHED (sha256). The plaintext is printed ONCE, to the
           person who minted it, and exists nowhere afterwards — a store that could re-print a token
           is a store that hands out access to whoever reads the file.
  calls    one line per tool call, on its own file (append-only jsonl): who, which tool, what it
           answered. This is the office's answer to "the security app shows each call with who made
           it" — the edge shows the flow, this shows the person and the tool.

Writes are atomic (tmp + rename) and serialized by one lock: a code lost to a half-written file is a
connector that never comes back. Nothing here is a database: the volume is small, the state is small,
and a single JSON file is what a person can read.
"""
import hashlib
import json
import os
import secrets
import threading
import time

DATA = os.environ.get("MCP_DATA_DIR") or "/data"
STATE_PATH = os.path.join(DATA, "state.json")
CALLS_PATH = os.path.join(DATA, "calls.jsonl")

TOKEN_PREFIX = "dgo_mcp_"
CODE_TTL = 600                   # seconds a code lives
ACCESS_TTL = int(os.environ.get("MCP_TOKEN_TTL") or 60 * 60 * 24 * 30)   # 30 days
REFRESH_TTL = int(os.environ.get("MCP_REFRESH_TTL") or 60 * 60 * 24 * 365)

_LOCK = threading.RLock()


def _empty() -> dict:
    return {"schema_version": 1, "clients": {}, "codes": {}, "tokens": {}}


def _load() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            out = json.load(fh)
        if not isinstance(out, dict):
            raise ValueError("state is not an object")
    except FileNotFoundError:
        return _empty()
    except (OSError, ValueError):
        # A corrupt file must not take the office's connector down silently: keep it for a person to
        # read and start from nothing (every client re-registers itself, which is the documented
        # behaviour of a remote MCP server whose store was lost).
        try:
            os.replace(STATE_PATH, STATE_PATH + f".corrupt-{int(time.time())}")
        except OSError:
            pass
        return _empty()
    for k, v in _empty().items():
        out.setdefault(k, v)
    return out


def _save(state: dict) -> None:
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, STATE_PATH)


def sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_id(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(24).replace("-", "").replace("_", "")[:32]


# ── OAuth clients ────────────────────────────────────────────────────────────────────────────────

def put_client(client: dict) -> dict:
    with _LOCK:
        st = _load()
        st["clients"][client["client_id"]] = client
        _save(st)
    return client


def get_client(client_id: str):
    return _load()["clients"].get(client_id or "")


def clients() -> list:
    return sorted(_load()["clients"].values(), key=lambda c: c.get("created_at") or 0, reverse=True)


# ── codes ────────────────────────────────────────────────────────────────────────────────────────

def put_code(code: str, record: dict) -> None:
    with _LOCK:
        st = _load()
        now = time.time()
        st["codes"] = {c: r for c, r in st["codes"].items() if (r.get("expires_at") or 0) > now}
        record["expires_at"] = now + CODE_TTL
        st["codes"][sha(code)] = record
        _save(st)


def take_code(code: str):
    """The record, removed — a code is answered ONCE, whether the exchange succeeds or fails."""
    with _LOCK:
        st = _load()
        rec = st["codes"].pop(sha(code), None)
        _save(st)
    if rec and (rec.get("expires_at") or 0) < time.time():
        return None
    return rec


# ── tokens ──────────────────────────────────────────────────────────────────────────────────────

def mint(person: str, label: str, client_id: str = "", kind: str = "access",
         ttl: int = ACCESS_TTL, with_refresh: bool = False, scope: str = "", admin: bool = False) -> dict:
    """One token, printed to the caller ONCE: the answer carries `token`, the store carries its hash.
    `ttl` 0 = until revoked. `scope` narrows what the token may call (mcp.SCOPES; "" = every tool). `admin` says
    the person was one of the DGO's admins when the token was made — the one thing that admits a tool another app
    lends (mcp.LENT: the command line is root on the engine, DGO-4062); a token made before it existed has none."""
    token = new_id(TOKEN_PREFIX)
    rec = {"person": person or "", "label": label or "", "client_id": client_id or "",
           "created_at": time.time(), "last_used": 0, "calls": 0, "revoked": False, "scope": scope or "",
           "admin": bool(admin)}
    rec["expires_at"] = time.time() + ttl if ttl else 0
    rec["hash"] = sha(token)
    rec["id"] = rec["hash"][:12]
    with _LOCK:
        st = _load()
        st["tokens"][rec["hash"]] = rec
        if with_refresh:
            refresh = new_id(TOKEN_PREFIX + "r_")
            rec["refresh_for"] = rec["hash"]
            st["tokens"][sha(refresh)] = {
                "person": rec["person"], "label": rec["label"], "client_id": rec["client_id"],
                "created_at": time.time(), "last_used": 0, "calls": 0, "revoked": False,
                "kind": "refresh", "expires_at": time.time() + REFRESH_TTL,
                # what the refreshed token is minted with again — never wider than the token it renews
                "scope": rec["scope"], "admin": rec["admin"],
                "hash": sha(refresh), "id": sha(refresh)[:12], "refresh_for": rec["hash"]}
        _save(st)
    out = {"token": token, "record": rec}
    if with_refresh:
        out["refresh_token"] = refresh
    return out


def lookup(token: str, touch: bool = True):
    """The record behind a bearer token, or None. `touch` counts the use — one write per call."""
    if not token:
        return None
    h = sha(token)
    with _LOCK:
        st = _load()
        rec = st["tokens"].get(h)
        if not rec or rec.get("revoked"):
            return None
        if rec.get("expires_at") and rec["expires_at"] < time.time():
            return None
        if touch:
            rec["last_used"] = time.time()
            rec["calls"] = int(rec.get("calls") or 0) + 1
            st["tokens"][h] = rec
            _save(st)
        return dict(rec)


def revoke(tok_id: str) -> bool:
    with _LOCK:
        st = _load()
        hit = False
        for h, rec in list(st["tokens"].items()):
            if rec.get("id") == tok_id or h == tok_id or (rec.get("refresh_for") or "") == tok_id:
                st["tokens"][h]["revoked"] = True
                hit = True
        if hit:
            _save(st)
        return hit


def tokens() -> list:
    """What the screen shows: no hash, no token — only what names the token for a person."""
    out = []
    for rec in _load()["tokens"].values():
        out.append({k: rec.get(k) for k in ("id", "person", "label", "client_id", "created_at",
                                            "last_used", "calls", "revoked", "kind", "expires_at", "scope")})
    return sorted(out, key=lambda r: r.get("created_at") or 0, reverse=True)


def drop_client(client_id: str) -> bool:
    with _LOCK:
        st = _load()
        had = st["clients"].pop(client_id, None) is not None
        for h, rec in list(st["tokens"].items()):
            if rec.get("client_id") == client_id:
                st["tokens"][h]["revoked"] = True
        if had:
            _save(st)
        return had


# ── the call log ────────────────────────────────────────────────────────────────────────────────

def add_call(entry: dict) -> dict:
    os.makedirs(DATA, exist_ok=True)
    entry = dict(entry)
    entry.setdefault("at", time.time())
    with _LOCK, open(CALLS_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def calls(limit: int = 100) -> list:
    """The last `limit` calls, newest first — read from the tail, never the whole file."""
    try:
        size = os.path.getsize(CALLS_PATH)
        with open(CALLS_PATH, "rb") as fh:
            back = min(size, max(4096, limit * 400))
            fh.seek(size - back)
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return list(reversed(out))


def call_count() -> int:
    try:
        with open(CALLS_PATH, "rb") as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0
