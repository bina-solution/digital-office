"""connections — the single credential plane for digital-office.

One declarative catalog (providers/*.yaml) describes EVERY secret/connection in the estate; a
per-service manifest (manifests/*.yaml) declares what each service requires. Values are the only
state and warm-start from .env, resolved in a fixed order:

    vault store  ->  .env seed  ->  install-wizard prompt

- Fully declarative: behaviour is git YAML; adding a connection = a catalog entry, no code.
- Secret-zero: the vault is encrypted at rest; ONE root key (CONNECTIONS_ROOT_KEY) unlocks it.
- Health != presence: probes hit the live services (http/tcp/redis/derived/qr) so green means it works.
- Never leaks values: the API/UI return masked values + a source badge only.

Interfaces: HTTP API + this UI + cli.py (declarative-driven throughout).
"""
import base64, copy, glob, hashlib, hmac, html, http.client, json, os, pathlib, re, secrets, socket, string, tempfile, threading, time, urllib.parse, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import yaml
from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from flask import Flask, jsonify, request, Response
from flask.json.provider import DefaultJSONProvider

import broker
import english
import identity
import totp

ROOT = os.path.dirname(os.path.abspath(__file__))
VAULT_PATH = os.path.join(ROOT, "data", "vault.enc")
GROUPS = {"10": "Infra & Edge", "20": "n8n (automation core)", "30": "Google", "40": "Apps & Data"}
# WhatsApp bot: connections surfaces its pairing QR + live state so "connect WhatsApp from the console"
# is real (the bot owns the Baileys session; connections is the single onboarding pane over it).
# Contributed by the chat app's app.json; empty when no chat app is installed, and _wa_request
# then reports "unreachable" rather than dialling a container that is not there.
WA_BOT_URL = os.environ.get("WA_BOT_URL", "").rstrip("/")

class _InOfficeWords(DefaultJSONProvider):
    """Every JSON answer, its sentences in the office's language (english.py, DGO-3868)."""

    def response(self, *args, **kwargs):
        return super().response(english.answer(self._prepare_response_obj(args, kwargs)))


app = Flask(__name__)
app.json = _InOfficeWords(app)


# ── vault: encrypted-at-rest KV, unlocked by ONE root key (secret-zero) ──
#: The key a vault falls back to when CONNECTIONS_ROOT_KEY is unset. It is in this file, so a vault under it is
#: readable by anyone who has the vault file (S26, hos-002); an office still on it is told so at start and moves
#: off it with the two-key step below.
DEV_ROOT_KEY = "dev-root-key-not-for-production"


def _key(root):
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(root.encode()).digest()))


def _fernet():
    """The vault's keys. CONNECTIONS_ROOT_KEY encrypts; CONNECTIONS_ROOT_KEY_OLD (comma-separated) still
    decrypts. That is how a key is REPLACED without losing a byte (hos-002): set the new key with the old
    one beside it, restart, `rekey()` re-encrypts the vault under the new key, then drop the old."""
    root = os.environ.get("CONNECTIONS_ROOT_KEY") or DEV_ROOT_KEY
    olds = [k.strip() for k in (os.environ.get("CONNECTIONS_ROOT_KEY_OLD") or "").split(",") if k.strip()]
    return MultiFernet([_key(root)] + [_key(k) for k in olds if k != root])


class VaultUnreadable(RuntimeError):
    """The vault file exists and none of the configured keys opens it."""


#: Keys that are public: the code's fallback and .env.ex's placeholder.
PUBLIC_ROOT_KEYS = {DEV_ROOT_KEY, "CHANGE_ME"}

if (os.environ.get("CONNECTIONS_ROOT_KEY") or DEV_ROOT_KEY) in PUBLIC_ROOT_KEYS:
    print("[connections] WARNING: the vault is encrypted with a PUBLIC key (the one in app.py or .env.ex's "
          "placeholder): anyone with the vault file can open it. Replace it: a new CONNECTIONS_ROOT_KEY with the "
          "old one in CONNECTIONS_ROOT_KEY_OLD, then restart — the vault re-encrypts itself (hos-002).", flush=True)


# Connection ids that were RENAMED. {old: new} — applied on every read, so a deployment that predates
# a rename keeps working before anything is re-minted.
#
# Renaming a connection in a provider catalog changes what the injector LOOKS UP; it does nothing to
# what is already in the vault. Without this the lookup misses, the injector emits nothing, and the
# consuming service silently falls back to its compiled-in default password — while the connections UI
# still shows a healthy, auto-minted credential. Nothing errors; the service just stops authenticating.
RENAMED_CONNECTIONS = {"wadmin-auth": "chat-auth"}


def _apply_renames(store):
    """Surface old keys under their new id. Read-side only, and the NEW key always wins — a
    re-minted credential must never be shadowed by the stale one it replaced. Companion keys
    ("<id>:KEY") move too, including their env-name segment where that was renamed with the id."""
    for old, new in RENAMED_CONNECTIONS.items():
        if old in store:
            store.setdefault(new, store[old])
        for k, v in list(store.items()):
            if k.startswith(f"{old}:"):
                env = k.split(":", 1)[1]
                store.setdefault(f"{new}:{env.replace('WADMIN_', 'CHAT_')}", v)
    return store


def vault_read():
    """The vault's store. A vault the keys cannot open RAISES (VaultUnreadable): it used to read as `{}`, and
    the next write persisted that empty store over every secret, so one changed CONNECTIONS_ROOT_KEY would
    have wiped the vault with no error anywhere (found while making the key replaceable, hos-002)."""
    if not os.path.exists(VAULT_PATH):
        return {}
    raw = open(VAULT_PATH, "rb").read()
    try:
        plain = _fernet().decrypt(raw)
    except InvalidToken:
        raise VaultUnreadable(f"{VAULT_PATH}: no configured key opens the vault (CONNECTIONS_ROOT_KEY, "
                              f"CONNECTIONS_ROOT_KEY_OLD) — refusing to read it as empty") from None
    try:
        return _apply_renames(json.loads(plain.decode()))
    except ValueError:
        raise VaultUnreadable(f"{VAULT_PATH}: decrypted but not a vault (not JSON)") from None


def rekey() -> int:
    """Re-encrypt the vault under CONNECTIONS_ROOT_KEY. Returns the number of top-level entries carried over.
    Run by the SERVER itself at start while CONNECTIONS_ROOT_KEY_OLD is set (below), before it serves: a
    `docker exec` process would hold its own lock, not the server's, and race a request's write."""
    with _vault_lock:
        store = vault_read()
        vault_write(store)
        return len(store)


def vault_write(store):
    """Write-then-rename, and the tmp name must be unique PER WRITE, not per process: flask serves
    this app threaded, so a pid-scoped tmp is one shared path — writer B truncates writer A's tmp
    mid-write, A renames B's half-written bytes over the vault, every later decrypt fails, vault_read
    swallows that as `{}`, and the next write persists the empty store. The whole vault is gone, with
    no error anywhere. Observed under two concurrent secret writes; mkstemp makes it unreachable."""
    os.makedirs(os.path.dirname(VAULT_PATH), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(VAULT_PATH), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(_fernet().encrypt(json.dumps(store).encode()))
            f.flush()
            os.fsync(f.fileno())    # a sleep or a crash between write and rename must not leave a 0-byte vault
        os.replace(tmp, VAULT_PATH)
    except Exception:
        try:
            os.unlink(tmp)          # never leave a stray encrypted fragment next to the vault
        except OSError:
            pass
        raise


# ── chat bridge: the chat service serves its own QR/state; connections proxies it with the admin
#    basic-auth (chat-auth) so the console shows/scans the QR without leaving the credential plane. ──
def _wa_auth():
    """The chat service's admin basic-auth.

    Catalog id is chat-auth (CHAT_AUTH_USER/PASS); the service code reads AUTH_USERNAME/AUTH_PASSWORD
    — we bridge both, defaulting to the service's own defaults.

    The pre-rename `wadmin-auth` vault key is handled centrally by RENAMED_CONNECTIONS in vault_read,
    so it does not need a second fallback here. The env fallbacks stay because a deployment can still
    be configured entirely from .env with nothing in the vault at all.
    """
    store = vault_read()
    user = (store.get("chat-auth:CHAT_AUTH_USER")
            or os.environ.get("CHAT_AUTH_USER") or os.environ.get("WADMIN_AUTH_USER")
            or os.environ.get("AUTH_USERNAME") or "admin")
    pw = (store.get("chat-auth")
          or os.environ.get("CHAT_AUTH_PASS") or os.environ.get("WADMIN_AUTH_PASS")
          or os.environ.get("AUTH_PASSWORD") or "1234")
    return user, pw


def _wa_request(path, method="GET"):
    """Call the bot with basic auth. Returns (status, content_type, raw_bytes) or (None, None, None)."""
    if not WA_BOT_URL:
        return None, None, None
    user, pw = _wa_auth()
    tok = base64.b64encode(f"{user}:{pw}".encode()).decode()
    req = urllib.request.Request(WA_BOT_URL + path, method=method,
                                 headers={"Authorization": f"Basic {tok}"})
    try:
        with urllib.request.urlopen(req, timeout=4) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else "", e.read()
    except Exception:
        return None, None, None


def _wa_state():
    """Live pairing state from the bot: {reachable, is_connected, has_qr, botNumber}."""
    st, ct, body = _wa_request("/api/bot/state")
    if st != 200 or not body:
        return {"reachable": False, "is_connected": False, "has_qr": False, "botNumber": None}
    try:
        d = json.loads(body)
    except Exception:
        return {"reachable": True, "is_connected": False, "has_qr": False, "botNumber": None}
    return {"reachable": True, "is_connected": bool(d.get("is_connected")),
            "has_qr": bool(d.get("qr_text")), "botNumber": d.get("botNumber")}


# ── declarative layers ──
_YAML = {}                                             # path -> (what the file was when read, its content)
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def _yaml_file(path):
    """A YAML file's content, parsed again only when the file is another one or changed; each caller gets a copy of
    its own, since catalog() writes into what it reads.

    Every request that touches the catalog, /healthz among them, parsed its five files anew in Python: 530 ms of
    processor, measured on the HP on 2026-12-29. At load 80 the service answered nothing for 22 s, its health check
    failed five times of five, and no computer could be reached through the office (DGO-3520)."""
    with open(path, encoding="utf-8") as f:
        st = os.fstat(f.fileno())
        was = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)   # ctime: no copy sets it back
        kept = _YAML.get(path)
        if kept is None or kept[0] != was:
            kept = _YAML[path] = (was, yaml.load(f, Loader=_YAML_LOADER))
    return copy.deepcopy(kept[1])


def catalog():
    """Secret/connection catalog. `consumers` is DERIVED, never authored.

    Each provider used to carry a hand-written `consumers: [n8n, apitools, incoming-documents]`
    back-link — a layer-1 base app naming layer-3 apps, which goes stale the moment one is
    uninstalled (the lists still named `feature-validation`). The forward direction is the only
    one anyone maintains: each app declares the secrets it needs in its own `connections[]`.
    So invert it here and compute the back-link from the compiled manifest."""
    out = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "providers", "*.yaml"))):
        grp = GROUPS.get(os.path.basename(f)[:2], "Other")
        for p in _yaml_file(f) or []:
            p["group"] = grp
            p["core_probe"] = True       # the probe is layer 1's own, not one an installed app contributed
            out[p["id"]] = p
    # Providers an APP owns, compiled from its contributes.connection_providers. Loaded before the
    # consumer join so an app-owned secret gets its back-link like any other. providers/*.yaml is
    # layer-1 config, so a secret that exists only because a layer-3 app exists — portainer's admin
    # password — had to be authored there, which is a base app naming an installable one. Now the
    # app declares it, and uninstalling the app removes the secret from the catalog rather than
    # leaving an entry probing a container nobody has.
    try:
        for p in (_yaml_file(os.path.join(GENERATED, "connections.providers.yaml")) or []):
            p.setdefault("group", GROUPS.get("40", "Other"))
            p.pop("_app", None)                  # provenance for the registry, not for the API
            out[p["id"]] = p
    except (OSError, ValueError):
        pass
    for sid, users in manifest().items():
        if sid in out:
            out[sid]["consumers"] = sorted({u["service"] for u in users})
    # A probe URL that names a layer-3 service is contributed BY that app
    # (contributes.connection_probes) and compiled into the registry — this file must not
    # hardcode http://apitools:8080/health.
    try:
        with open(os.path.join(GENERATED, "connections.probes.json"), encoding="utf-8") as f:
            for sid, spec in (json.load(f) or {}).items():
                if sid in out:
                    out[sid]["core_probe"] = False
                    # a bare string is the common http case; an object is a structured probe
                    out[sid]["probe"] = ({"type": "http", "url": spec}
                                         if isinstance(spec, str) else spec)
    except (OSError, ValueError):
        pass
    return out


# connections is a layer-1 base app: it must not author the list of services that need secrets.
# Each app declares its own `connections[]` and reconcile.py compiles them into
# .generated/registry/connections.consumers.yaml, mounted here read-only. manifests/ remains as
# the fallback so the service still boots if it is run without a render.
GENERATED = os.getenv("GENERATED_REGISTRY", "/app/generated")


def _manifest_files():
    gen = os.path.join(GENERATED, "connections.consumers.yaml")
    if os.path.exists(gen):
        return [gen]
    return sorted(glob.glob(os.path.join(ROOT, "manifests", "*.yaml")))


def manifest():
    reqs = {}
    for f in _manifest_files():
        for svc in _yaml_file(f) or []:
            for r in svc.get("requires", []):
                reqs.setdefault(r["id"], []).append(
                    {"service": svc["service"], "required": r.get("required", False)})
    return reqs


def service_requires(service):
    """The connections ONE compose service declares — i.e. its capability list.

    This is the whole authorization input for the broker: an app may be granted what its own
    app.json `connections[]` names and nothing else, so this function is the manifest half of
    "narrow, declared, refusable". Empty list = declares nothing = gets nothing."""
    for f in _manifest_files():
        for svc in _yaml_file(f) or []:
            if svc.get("service") == service:
                # `slot:<protocol>` says WHICH slots a service reads (slot_readers) — not a connection it is granted:
                # a lease that named nothing logged an `allow` for it and exported nothing (the second reader)
                return [r for r in (svc.get("requires", []) or []) if not str(r.get("id", "")).startswith("slot:")]
    return []


# Values that .env.ex ships as fill-me-in markers. `present` must not mistake any of them for a
# configured secret — see probe().
_PLACEHOLDER_MARKERS = ("your-", "your_", "change_me", "changeme", "example.com", "<", "todo",
                        "placeholder", "xxx", "fill-me", "fillme", "replace_me", "replace-me",
                        # belt-and-braces: the fabricated stand-in this code used to mint itself.
                        # resolve() no longer produces it, but a vault written by an older build
                        # still can — and it must never read as configured again.
                        "derived:")


def _is_placeholder(v):
    low = str(v).strip().lower()
    return any(m in low for m in _PLACEHOLDER_MARKERS)


def mask(v):
    if not v:
        return None
    return (v[:3] + "…" + v[-2:]) if len(v) > 6 else "•••"


# ── secret-base pillars: app-password | auth | infra (explicit `pillar:` or inferred) ──
_AUTH_KINDS = {"oauth-client", "oauth-grant", "qr-session", "sa-key", "cert", "app-password", "totp"}
_APP_PW_HINTS = ("admin", "-auth", "bootstrap", "dashboard", "owner", "login")


def _pillar(prov):
    if prov.get("pillar"):
        return prov["pillar"]
    kind = prov.get("kind")
    if kind in _AUTH_KINDS:
        return "auth"
    cid = prov.get("id", "")
    if kind in ("password", "basic-auth") and any(h in cid for h in _APP_PW_HINTS):
        return "app-password"
    if kind == "text-secret" and cid.endswith(("-key", "-token", "-api-token")) \
            and "encryption" not in cid and "secret-key" not in cid:
        return "auth"        # api keys are outbound auth, not infra
    return "infra"


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _public_url(value):
    """Turn a `*_BASE_URL` env (a BARE HOST — see .env.ex) into a URL that actually opens.

    THE HOST DECIDES THE SCHEME. This used to be a flat `"https://" + url`, which is right on the
    VPS and dead in dev: the platform's edge convention (platform/manager/reconcile.py
    `routing_labels`) serves `<host>.localhost` on the plain **web** entrypoint, and ACME cannot
    issue a certificate for a `.localhost` name — so there is no TLS listener behind
    `https://portainer.localhost` and every "open app" link on this page was a dead link locally.
    Identical rule and rationale as `_public_n8n_url()` in apps/any-concurrency/app.py.

    An explicit scheme is preserved for real domains, so a TLS deployment is unchanged.
    """
    url = (value or "").strip()
    if not url:
        return ""
    parts = urllib.parse.urlsplit(url if "://" in url else "//" + url)
    netloc = parts.netloc
    if not netloc:
        return ""
    host = netloc.split("@")[-1].rsplit(":", 1)[0].strip("[]").lower()
    local = host in _LOCAL_HOSTS or host.endswith(".localhost")
    scheme = "http" if local else (parts.scheme or "https")
    return urllib.parse.urlunsplit((scheme, netloc, parts.path.rstrip("/"), parts.query, ""))


def _resolve_app(prov):
    """For app-password rows: resolve the catalog `app:` block into a concrete
    {name, url, user} the UI can render an 'open app' link + login hint from.
    `url_env`/`user_env` are read live from the environment (deployment-aware:
    portainer.<domain> in prod, portainer.localhost in dev) so nothing is hardcoded."""
    app = prov.get("app")
    if not app:
        return None
    url = app.get("url") or (os.environ.get(app["url_env"], "") if app.get("url_env") else "")
    url = _public_url(url)
    user = app.get("user") or (os.environ.get(app["user_env"], "") if app.get("user_env") else "")
    return {"name": app.get("name", prov.get("title", prov.get("id"))),
            "url": url or None, "user": user or None}


# ── auth protocol: explicit `protocol:` or inferred from kind/id ──
# The auth pillar is a protocol-aware credential manager; this names the protocol
# so the UI can label it + pick the right connect/test lifecycle.
_KIND_PROTOCOL = {"oauth-client": "oauth2", "oauth-grant": "oauth2", "qr-session": "qr",
                  "sa-key": "service-account", "cert": "certificate", "app-password": "basic-auth",
                  "totp": "totp"}


def _protocol(prov, pillar):
    if prov.get("protocol"):
        return prov["protocol"]
    if pillar != "auth":
        return None
    kind = prov.get("kind")
    if kind in _KIND_PROTOCOL:
        return _KIND_PROTOCOL[kind]
    cid = prov.get("id", "")
    if kind in ("password", "basic-auth"):
        return "basic-auth"
    if cid.endswith("-token") or "bearer" in cid:
        return "bearer-token"
    return "api-key"     # remaining auth-pillar text-secrets are outbound API keys


# ── platform protocol: capability + auth method (drive_google_oauth, mail_imap_app_password…) ──
# _protocol() above names the AUTH METHOD of a catalog row (oauth2, basic-auth) — that is what the
# credential UI labels. The platform services (drive, mail) need the capability too, and no catalog
# row can infer it: ONE Google grant feeds BOTH Drive and Gmail. So a provider that backs a platform
# service says so explicitly, as a single value or a list when one grant covers several.
_PLATFORM_CAPS = ("drive_", "mail_")


def _platform_protocols(prov):
    """The platform protocol(s) this provider's credential can back. Explicit yaml wins; otherwise
    accept `protocol:`/_protocol() only when it already IS a platform protocol (never a bare
    'oauth2' — that would create instances no platform service can resolve)."""
    ps = prov.get("platform_protocols") or prov.get("platform_protocol")
    if ps:
        return [ps] if isinstance(ps, str) else list(ps)
    p = _protocol(prov, _pillar(prov))
    return [p] if p and str(p).startswith(_PLATFORM_CAPS) else []


# ── a consent for ONE protocol, and an office that connects one READ-ONLY (EXU-24, from Exampleu's 9810127) ──
# One Google grant backs Drive AND Gmail with full access. An office that reads a client's Drive must never be
# able to write to it: it declares the protocol in OAUTH_READONLY_PROTOCOLS, and then every consent that would
# mint that protocol's account asks Google for its read-only scopes alone. Offices that declare nothing are
# untouched: a start by provider is the provider-wide grant, as before.
def _readonly_protocols():
    """Protocols this office connects READ-ONLY (`OAUTH_READONLY_PROTOCOLS` in .env, comma-separated)."""
    return {p.strip() for p in os.environ.get("OAUTH_READONLY_PROTOCOLS", "").split(",") if p.strip()}


def _oauth_provider(cid, hint=None):
    """(provider, protocol) for an OAuth start or callback id, else (None, None). The id is a provider
    (`google-workspace-grant`: one consent for every protocol it declares) or a PLATFORM PROTOCOL a provider
    declares (`drive_google_oauth`: a consent for that protocol alone). `hint` is the protocol the app that asks
    serves (the drive door names its engine's): with a provider id it narrows the start to that protocol only
    where this office connects it read-only, so an office without the declaration gets the grant it always got."""
    cat = catalog()
    prov = cat.get(cid or "")
    if prov and "oauth" in prov:
        # honoured where this office connects one of the provider's protocols read-only: there every consent names
        # what it is for (the drive door its Drive, read-only; mailview its Gmail, without Drive)
        protos = _platform_protocols(prov)
        if hint and hint in protos and set(protos) & _readonly_protocols():
            return prov, hint
        return prov, None
    for p in cat.values():
        if "oauth" in p and cid and cid in _platform_protocols(p):
            return p, cid
    return None, None


def oauth_scopes(prov, proto=None):
    """The scopes a consent asks for: the provider's list for a provider-wide start; `protocol_scopes[proto]`
    for a protocol start — its `readonly` list where this office declares the protocol read-only. A read-only
    declaration with no read-only list is REFUSED (ValueError), never widened to full access."""
    o = prov["oauth"]
    if not proto:
        return list(o["scopes"])
    per = (o.get("protocol_scopes") or {}).get(proto) or {}
    ro = _readonly_protocols()
    if proto in ro:
        if not per.get("readonly"):
            raise ValueError(f"{proto} is declared read-only here (OAUTH_READONLY_PROTOCOLS), but {prov['id']} "
                             f"declares no read-only scopes for it")
        return list(per["readonly"])
    if not per.get("full"):
        covered = sorted(set(_platform_protocols(prov)) & ro)
        if covered:
            # the provider's full list would reach the read-only protocol's scopes too (Drive write, for Gmail)
            raise ValueError(f"{proto} declares no scopes of its own, and {prov['id']}'s full list would reach "
                             f"{', '.join(covered)}, read-only here")
    return list(per.get("full") or o["scopes"])


_SCOPE_ALIAS = {"email": "https://www.googleapis.com/auth/userinfo.email",
                "profile": "https://www.googleapis.com/auth/userinfo.profile"}


def _scope_refusal(prov, proto, secret):
    """Why a token of `proto` carries more than `proto` asks for (oauth_scopes), or None. Google answers
    `email`/`profile` as their userinfo URLs; a token that states no scope is refused, never assumed narrow."""
    try:
        want = set(oauth_scopes(prov, proto))
    except ValueError as e:
        return str(e)
    want |= {_SCOPE_ALIAS[s] for s in list(want) if s in _SCOPE_ALIAS}
    raw = (secret or {}).get("scope") if isinstance(secret, dict) else None
    got = set(raw.split()) if isinstance(raw, str) else set()
    beyond = sorted(got - want)
    if not got or beyond:
        return (f"החשבון של {proto} נושא יותר ממה שהוא מבקש: "
                f"{', '.join(beyond) if beyond else 'הרשאה שלא פורטה'} — שום דבר לא נשמר")
    return None


def readonly_refusal(prov, proto, tok=None):
    """Why this start or grant would break the office's read-only declaration, or None.
    1. A PROVIDER-WIDE consent of a provider that backs a read-only protocol asks for full access and mints that
       protocol's account too — refused; the app's own «connect an account» (a protocol start) is the way in.
    2. A PROTOCOL consent's token may carry no scope beyond what that protocol asks for — any protocol, not only a
       read-only one: the scope in the consent's address is not signed, and Google can fold earlier grants into a
       new token, so what was granted is checked, not assumed (a Gmail consent widened to Drive is refused too)."""
    ro = _readonly_protocols()
    if not proto:
        covered = sorted(set(_platform_protocols(prov)) & ro)
        if covered:
            return (f"בלשכה הזו {', '.join(covered)} מחובר לקריאה בלבד (OAUTH_READONLY_PROTOCOLS), והסכמה של "
                    f"{prov['id']} כולה הייתה נותנת גישה מלאה — מחברים את החשבון מתוך היישום שלו («קבצים»), "
                    f"או ב-/oauth/{covered[0]}/start?as_instance=1")
        return None
    if tok is None:
        try:
            oauth_scopes(prov, proto)
        except ValueError as e:
            return str(e)
        return None
    return _scope_refusal(prov, proto, tok)


def secret_readonly_refusal(protocol, secret):
    """Why a secret of `protocol` may not be stored or handed out here, or None. Where the office connects one of a
    provider's protocols read-only, EVERY protocol of that provider is held to its own scopes (oauth_scopes): the
    read-only one to its read-only list, a sibling to its own `full` list — a Gmail account from a provider-wide
    consent made before the declaration carries Drive write too. Whichever way the secret comes (a consent, an
    account added by hand, a renewal written back) or goes (an engine's read); such an account then reads «connect
    again». An office that declares nothing is untouched."""
    ro = _readonly_protocols()
    if not ro or not protocol:
        return None
    prov = next((p for p in catalog().values() if "oauth" in p and protocol in _platform_protocols(p)), None)
    if not prov:
        return f"{protocol} is declared read-only here, but no OAuth provider declares it" if protocol in ro else None
    if not set(_platform_protocols(prov)) & ro:
        return None
    return _scope_refusal(prov, protocol, secret)


# ── multi-field credentials: a credential is its primary env + envs_extra companions.
# The operator edits ALL of them here (n8n = email + password + names), never .env. ──
_FIELD_LABELS = [("_TOTP", "סוד TOTP"), ("USERNAME", "שם משתמש"), ("_USER", "שם משתמש"), ("EMAIL", "אימייל"),
                 ("PASSWORD", "סיסמה"), ("_PASS", "סיסמה"), ("_PW", "סיסמה"),
                 ("FIRSTNAME", "שם פרטי"), ("LASTNAME", "שם משפחה"), ("_NAME", "שם"),
                 ("API_TOKEN", "טוקן API"), ("_TOKEN", "טוקן"), ("APIKEY", "מפתח API"),
                 ("API_KEY", "מפתח API"), ("_KEY", "מפתח"), ("SECRET", "סוד"),
                 ("_URL", "כתובת"), ("_HOST", "מארח"), ("_PORT", "פורט"),
                 ("_EMAIL", "אימייל"), ("_ID", "מזהה"), ("_IPS", "כתובות IP"), ("_DSN", "DSN")]
_SECRET_HINT = ("PASSWORD", "_PASS", "_PW", "TOKEN", "SECRET", "_KEY", "APIKEY", "DSN", "TOTP")
# …and the same names in English, by the same suffix, for a screen shown in an English office (DGO-3313)
_FIELD_LABELS_EN = {"_TOTP": "TOTP secret", "USERNAME": "Username", "_USER": "Username", "EMAIL": "Email",
                    "PASSWORD": "Password", "_PASS": "Password", "_PW": "Password",
                    "FIRSTNAME": "First name", "LASTNAME": "Last name", "_NAME": "Name",
                    "API_TOKEN": "API token", "_TOKEN": "Token", "APIKEY": "API key",
                    "API_KEY": "API key", "_KEY": "Key", "SECRET": "Secret",
                    "_URL": "Address", "_HOST": "Host", "_PORT": "Port",
                    "_EMAIL": "Email", "_ID": "ID", "_IPS": "IP addresses", "_DSN": "DSN"}


def _field_label(key, en=False):
    for suf, label in _FIELD_LABELS:
        if key.endswith(suf) or suf.strip("_") == key or suf in key:
            # (a suffix added without its English twin says the field's own name, never the Hebrew one)
            return (_FIELD_LABELS_EN.get(suf) or key.split("_")[-1].capitalize()) if en else label
    return key.split("_")[-1].capitalize()


def _field_is_secret(key):
    return any(h in key for h in _SECRET_HINT)


def _primary_is_secret(prov):
    # config = plain operator settings (emails, IPs, hosts) — shown in the clear.
    return prov.get("kind") != "config"


def _fixed(prov):
    """{field: value} a provider FIXES — shown, given to whoever reads the credential (browser42 takes a login's
    address from its `*_URL` field), never edited (DGO-1825: the Google sign-in address)."""
    fixed = (prov or {}).get("fixed")
    return {str(k): str(v) for k, v in fixed.items()} if isinstance(fixed, dict) else {}


def _reveal_to(prov):
    """The compose services a provider's secret is revealed to (`reveal_to:`), or an empty set: every caller, as
    before. A row that names them says no character of its value anywhere else (`masked` is dots)."""
    names = (prov or {}).get("reveal_to")
    return {str(n) for n in names} if isinstance(names, list) else set()


def _from_a_page(req):
    """A request a WEB PAGE made: a browser always sends `Origin` or a `Sec-Fetch-*` header with a fetch, and a page
    cannot remove them; urllib (logins.py, the task runner, the injector) sends neither (DGO-1825: the agent drives
    the office browser, and a page it opens must not read what that browser's own container may)."""
    if req is None:
        return False
    return bool(req.headers.get("Origin")) or any(k.lower().startswith("sec-fetch-") for k in req.headers.keys())


def _may_have(prov, ident, req=None):
    """May THIS caller be given a `reveal_to` secret? Only a caller the broker VERIFIED as one of the named services
    (its container id matches its address — never an address alone, never in the broker's warn mode) of THIS office's
    compose project (the office network is shared by every office on one docker host: another office's task runner
    is the same service name — the fifth reader; /api/agent-token holds the same rule), or the operator inside this
    container; never a request a page made. A vault that cannot tell its own project gives it to no container. A
    provider that names no one: as before, yes."""
    to = _reveal_to(prov)
    if not to:
        return True
    ident = ident or {}
    if ident.get("method") == "loopback":
        return True
    if _from_a_page(req) or not ident.get("ok") or ident.get("method") != "container-id+ip" \
            or ident.get("service") not in to:
        return False
    project = identity.own_project()
    return bool(project) and ident.get("project") == project


def _login_user(cid, prov, store):
    """A login's user name as saved HERE (its USER/EMAIL companion, never a secret) — shown on its row, as an app's
    `user_env` is (DGO-1825: the Gmail address of the office's Google account)."""
    for k in prov.get("envs_extra") or []:
        if re.search(r"(USER|USERNAME|EMAIL)", k) and not _field_is_secret(k):
            v = store.get(f"{cid}:{k}") or os.environ.get(k)
            if v:
                return {"name": None, "url": None, "user": v}
    return None


def _label(prov, key):
    """A field's label: the provider's own words for it (`labels:`), else the one its name implies."""
    labels = (prov or {}).get("labels")
    return str(labels[key]) if isinstance(labels, dict) and labels.get(key) else _field_label(key)


def _label_en(prov, key):
    """The same label in English: the provider's `labels_en:`, else the one the field's name implies — never its
    Hebrew `labels:` words (an English screen falls back to the generic name, not to Hebrew)."""
    labels = (prov or {}).get("labels_en")
    return str(labels[key]) if isinstance(labels, dict) and labels.get(key) else _field_label(key, en=True)


def _cred_fields(cid, prov, store):
    """Every editable field of a credential: primary (prov.env) + envs_extra companions.
    Secret fields are masked + reveal-gated; non-secret fields (user/email/name) show clear; a field the provider
    fixes is its value, marked `fixed`, and is not stored."""
    out = []
    fixed, hidden = _fixed(prov), bool(_reveal_to(prov))
    # a secret revealed only to named services: no character of it here, and no «reveal» offered on the screen
    shut = (lambda val: "•••" if val else None) if hidden else mask
    primary = prov.get("env")
    if primary:
        src, val = resolve(cid, prov, store)
        sec = _primary_is_secret(prov)
        out.append({"key": primary, "label": _label(prov, primary), "label_en": _label_en(prov, primary), "primary": True,
                    "secret": sec, "source": src,
                    **({"reveal": False} if sec and hidden else {}),
                    "masked": shut(val) if sec else val,
                    "clear": (None if sec else val),
                    "derived": str(val or "").startswith("derived:")})
    for k in prov.get("envs_extra", []) or []:
        dbv = store.get(f"{cid}:{k}")
        if k in fixed:
            src, val = "env", fixed[k]
        elif dbv is not None:
            src, val = "db", dbv
        elif os.environ.get(k):
            src, val = "env", os.environ[k]
        else:
            src, val = "unset", None
        sec = _field_is_secret(k) and k not in fixed
        out.append({"key": k, "label": _label(prov, k), "label_en": _label_en(prov, k), "primary": False,
                    "secret": sec, "source": src,
                    **({"reveal": False} if sec and hidden else {}),
                    "masked": shut(val) if sec else val,
                    "clear": (None if sec else val), "derived": False,
                    **({"fixed": True} if k in fixed else {})})
    return out


def _field_store_key(cid, prov, field):
    """DB vault key for a field: the primary env stores at <cid>, companions at <cid>:<KEY>."""
    if not field or field == (prov or {}).get("env"):
        return cid
    return f"{cid}:{field}"


# ── audit log (append-only, in the vault): reveal/edit/rotate/connect/revoke ──
# ── the fourth channel: what was done to a connection, on `dgo:flow:connections` (flow.v1, DGO-1402) ──
# Through the office's ONE publisher, platform-base/redis/flowpub.py, mounted read-only at /opt/dgo
# (docker-compose.yml) — «כל מקביל» draws it as the row «חיבורים ומפתחות», agents hear it (`./dgo
# connections flow`). WHAT goes out: the act, the connection's or instance's id and scalar facts (a
# test's status, a field's name). NEVER a value, a masked value, a token or a key list — the stream is
# read by every agent of the office. An image run without the mount publishes nothing and works the same.
import sys as _sys

_sys.path.insert(0, "/opt/dgo")
try:
    import flowpub as _flowpub
except ImportError:
    _flowpub = None

#: audit event → (flow type, what a person reads; {id} is the connection or the instance)
_FLOW_ACTS = {
    "reveal": ("connection.revealed", "ערך של «{id}» הוצג"),
    "test": ("connection.tested", "החיבור «{id}» נבדק"),
    "edit": ("connection.changed", "החיבור «{id}» שונה"),
    "rotate": ("connection.rotated", "הסוד של «{id}» הוחלף"),
    "add": ("connection.added", "נוסף החיבור «{id}»"),
    "clear": ("connection.reverted", "החיבור «{id}» חזר לברירת המחדל"),
    "disconnect": ("connection.disconnected", "החיבור «{id}» נותק"),
    "instance-create": ("instance.created", "נוסף המופע «{id}»"),
    "instance-delete": ("instance.deleted", "המופע «{id}» הוסר"),
    "instance-secret-update": ("instance.changed", "הפרטים של המופע «{id}» עודכנו"),
    # a slot (v04b-302): declared empty by an agent, then filled by a person — the agent waits on the second
    "slot-declare": ("slot.declared", "הוכן מקום בסודות: «{id}» — מחכה שאדם ימלא"),
    "slot-filled": ("slot.filled", "המקום «{id}» בסודות מולא"),
    # its pickup (DGO-2757): a link a person opens anywhere to paste the value — the link itself never goes out here
    "pickup-made": ("slot.pickup", "נוצר קישור להדבקת הסוד «{id}»"),
    "slot-used": ("slot.used", "נעשה שימוש במקום «{id}» שבסודות"),
}


def _flow(event, cid, **extra):
    if _flowpub is None or event not in _FLOW_ACTS:
        return
    type_, title = _FLOW_ACTS[event]
    facts = {k: v for k, v in extra.items() if isinstance(v, (bool, int, float)) or k in ("status", "field", "protocol", "source")}
    facts = {k: (str(v)[:80] if isinstance(v, str) else v) for k, v in facts.items()}
    if event == "test" and extra.get("status") not in (None, "healthy"):
        type_ = "connection.tested.failed"                   # drawn red: the probe did not find it healthy
    _flowpub.emit("connections", type_, english.words(title.format(id=str(cid)[:80])), {"id": str(cid)[:80], **facts})


def _audit(event, cid, **extra):
    _flow(event, cid, **extra)
    try:
        with _vault_lock:                   # a whole-vault rewrite: never beside another writer's (see _vault_lock)
            store = vault_read()
            log = store.get("__audit__", [])
            log.append({"t": int(time.time()), "event": event, "id": cid, **extra})
            store["__audit__"] = log[-500:]
            vault_write(store)
    except Exception:
        pass


# ── auto-mint: generate absent machine secrets so .env entries are OPTIONAL ──
def generate(spec):
    """Cryptographically strong value per the catalog's automint spec."""
    t = (spec or {}).get("type", "hex")
    if t == "hex":
        return secrets.token_hex(int(spec.get("bytes", 32)))            # == openssl rand -hex N
    if t == "password":
        alpha = string.ascii_letters + string.digits
        return "".join(secrets.choice(alpha) for _ in range(int(spec.get("chars", 24))))
    return secrets.token_urlsafe(32)


def mint_pass(cat, store):
    """For every automint connection NOT overridden in the DB and NOT present in .env: generate it,
    store it (encrypted), and record it as minted. Runs once, sequentially (safe before parallel probes)."""
    todo = [cid for cid, prov in cat.items()
            if "automint" in prov
            and cid not in store                                   # user override or already minted -> keep
            and not (prov.get("env") and os.environ.get(prov["env"]))]   # .env supplied it -> respect .env
    if not todo:
        return store
    # Written from a FRESH read under the vault's lock, never from the copy the caller read before it: every
    # /api/connections runs this, and a rewrite of a stale copy put back a vault without a value a person had just
    # saved (v04b-302, the second reader's re-check). The caller's copy is brought up to date in place.
    with _vault_lock:
        fresh = vault_read()
        minted = set(fresh.get("__minted__", []))
        for cid in todo:
            if cid not in fresh:
                fresh[cid] = generate(cat[cid]["automint"])        # not set anywhere -> mint it
                minted.add(cid)
        fresh["__minted__"] = sorted(minted)
        vault_write(fresh)
    store.clear()
    store.update(fresh)
    return store


# ── resolution chain: DB override -> .env (live default) -> derived -> unset ──
# The .env stays the source of defaults; a value the user saves is stored ENCRYPTED in the DB
# (vault) and WINS. Un-overridden connections track .env live. resolve() is read-only.
def resolve(cid, prov, store):
    if cid in store:                       # user override (encrypted DB) — highest precedence
        return "db", store[cid]
    env_key = prov.get("env")
    if env_key and os.environ.get(env_key):  # .env default, read live
        return "env", os.environ[env_key]
    if prov.get("kind") == "derived":
        # A derived value is MINTED by something else (glitchtip-push mints the DSNs/token into
        # .env). Its base existing proves only that minting is POSSIBLE — not that it HAPPENED.
        # This used to return a sha of the base as if it were the value; `probe: present` then saw a
        # non-empty string and reported healthy, so an EMPTY GLITCHTIP_API_TOKEN/SENTRY_DSN showed
        # green and masked as `der…57`, looking exactly like a real stored secret. That is how the
        # alert path stayed "healthy" while dead. The base is reported for diagnosis; it is NOT the
        # value, so `present` can never pass on it.
        base = os.environ.get(prov.get("derive_from", ""))
        if base:
            return "derivable", None
    return "unset", None


# ── health probes: green only if it actually works ──
# A name lookup takes no timeout: urlopen's `timeout` starts after it, and a service this office does not run
# answered "no such name" only after 8-12s - the whole list waited for it. Bounded here, for every network probe.
_LOOKUPS = ThreadPoolExecutor(max_workers=32, thread_name_prefix="probe-lookup")
LOOKUP_SECONDS = 1.0


# One lookup per name at a time: a timed-out lookup holds its thread until the resolver answers, and twelve
# overlapping loads of the screen filled the pool - a LIVE name then timed out too and read as degraded.
_LOOKING, _LOOKING_LOCK = {}, threading.Lock()


def _must_resolve(host, port):
    with _LOOKING_LOCK:
        found = _LOOKING.get((host, port))
        if found is None or found.done():
            found = _LOOKING[(host, port)] = _LOOKUPS.submit(socket.getaddrinfo, host, port, 0, socket.SOCK_STREAM)
    try:
        found.result(timeout=LOOKUP_SECONDS)
    except FutureTimeout:
        raise OSError("no answer for the name " + str(host)) from None


def probe(prov, source, value):
    p = prov.get("probe") or {}
    t = p.get("type")
    # A PLACEHOLDER is not a configuration, and no probe run against one can produce a meaningful
    # answer — so it is answered before any probe runs. This check used to live inside the `present`
    # branch only, which meant a provider with a CONTRIBUTED probe took the other path: for
    # `gmail-app-password`, `.env.ex`'s own `your-gmail-app-password` was probed, failed, and was
    # reported `degraded` — "configured, and the dependency is down". It was never configured. Every
    # other untouched integration on that panel correctly read "not configured yet", so the one
    # integration nobody had set up was also the only one demanding attention.
    # …a value a PERSON typed into a custom row (a card, a slot) is never .env.ex's placeholder: a real password with a
    # `<` or `todo` in it read «missing» and made its card an install blocker (v04b-302, the second reader)
    placeholder = bool(value) and not (prov.get("custom") and source == "db") and _is_placeholder(value)
    if placeholder:
        return "missing", "placeholder value — not configured yet"
    try:
        if prov.get("kind") == "qr-session":
            wa = _wa_state()                         # ask the live bot, not the filesystem
            if not wa["reachable"]:
                # Bot not up yet: fall back to the session dir the OWNING app mounts here
                # (WA_SESSION_DIR, contributed with the mount). No env = that app isn't installed,
                # and "not paired" is the honest answer. The old fallback joined the catalog's
                # `session_path` onto ROOT/../.. — a production/ path the platform-OS refactor
                # renamed away, and once that key was dropped the join collapsed to "/", which IS a
                # directory: an unpaired device read as "paired" whenever the bot was down.
                path = os.environ.get("WA_SESSION_DIR")
                return (("healthy", "paired (session on disk)") if path and os.path.isdir(path)
                        else ("needs_action", "bot offline — start it to pair"))
            if wa["is_connected"]:
                return "healthy", f"paired{(' · ' + wa['botNumber']) if wa['botNumber'] else ''}"
            return "needs_action", "scan QR to pair" if wa["has_qr"] else "bot connecting…"
        if prov.get("kind") in ("oauth-grant",):
            return ("healthy", "token stored") if source == "db" else ("needs_action", "click Connect")
        if prov.get("kind") == "totp" and value:
            # A stored secret that cannot mint a code is a failure the login would otherwise be the
            # first to discover (a `.env`-seeded value is never validated on write). The parser
            # names the fault, never the value.
            try:
                totp.parse(value)
            except ValueError as e:
                return "degraded", f"not a usable TOTP secret: {e}"
        if (t in ("http", "tcp", "redis") and not value and prov.get("env")
                and prov.get("kind") in ("text-secret", "password")):
            # The probe asks whether the SERVICE answers; an empty slot is not configured whatever it answers
            # (sms-019-api read healthy with none of its fields filled).
            return "missing", "not configured"
        if t == "http":
            u = urllib.parse.urlsplit(p["url"])
            _must_resolve(u.hostname, u.port or (443 if u.scheme == "https" else 80))
            with urllib.request.urlopen(p["url"], timeout=2.5) as r:
                return ("healthy", f"HTTP {r.status}") if r.status < 400 else ("degraded", f"HTTP {r.status}")
        if t in ("tcp", "redis"):
            _must_resolve(p["host"], int(p["port"]))
            with socket.create_connection((p["host"], int(p["port"])), timeout=2.0):
                return "healthy", f"{p['host']}:{p['port']} open"
        if t == "present" or not t:
            if source in ("db", "minted", "env", "derived") and value:
                # A string is not a secret. .env.ex ships placeholders (`your-google-client-id…`,
                # `change_me_to_…`), and reporting them healthy is worse than reporting nothing:
                # the owner clicks "בדוק חיבור", sees green, and is MORE confident than before he
                # tested. GEMINI_API_KEY=`your-…-key` passed this check while every AI extraction
                # was impossible.
                if placeholder:
                    return "missing", "placeholder value — not configured yet"
                return "healthy", source
            return "missing", "not configured"
    except urllib.error.HTTPError as e:
        # The dependency ANSWERED, with a refusal: urlopen raises on a 4xx/5xx, so the `r.status`
        # test above only ever saw a success, and the answer was shown as "probe failed: HTTP Er…".
        return "degraded", f"HTTP {e.code}"
    except Exception as e:
        # a probe error when the value IS set = the dependency is down, not the secret missing
        if source in ("db", "minted", "env", "derived") and value:
            return "degraded", f"probe failed: {str(e)[:40]}"
        return "missing", "not configured"
    return ("healthy", source) if value else ("missing", "not configured")


def _row(cid, prov, reqs, store, minted=frozenset()):
    source, value = resolve(cid, prov, store)
    if source == "db" and cid in minted:
        source = "minted"
    # Each consumer declares in its OWN app.json whether it merely USES a connection or cannot run
    # without it. That flag was read here and then thrown away — requiredness came from the
    # provider's `optional` alone, so ANY declared consumer made a connection an install blocker.
    # It is why the install screen demanded an `n8n-api-key` n8n itself declares `required: false`,
    # and told a deployment syncing only local drive+mail to authorise Google first. The consuming
    # app owns this fact; layer 1 may not overrule it.
    declared = {}
    for u in reqs.get(cid, []):
        declared[u["service"]] = declared.get(u["service"], False) or bool(u.get("required"))
    for s in prov.get("consumers", []):   # provider naming its own consumers — no flag to read
        declared.setdefault(s, not prov.get("optional"))
    cons = list(declared)                 # insertion-ordered, declarations first (was: dedupe loop)
    # `optional: true` on the provider stays an absolute veto: a catalog row may declare that it is
    # never a blocker whoever asks for it. Otherwise ONE consumer saying "required" is enough.
    required = (not prov.get("optional")) and any(declared.values())
    # A core row nobody consumes is not probed over the network: its service is not part of this office (authentik's
    # three rows, after forward-auth replaced it), the answer was thrown away below, and the whole list waited for it.
    # An app-contributed probe is asked all the same: that app is installed, or the probe would not be here.
    if (prov.get("core_probe") and not cons and value and not _is_placeholder(value)
            and (prov.get("probe") or {}).get("type") in ("http", "tcp", "redis")
            and prov.get("kind") not in ("qr-session", "oauth-grant", "totp")):
        state, detail = "unset", "no service in this office uses it"
    else:
        state, detail = probe(prov, source, value)
    if state == "missing" and not required:
        state = "unset"
    # A row NOBODY in this office consumes cannot be degraded. Its probe asks a service that is not
    # part of the office (the name does not even resolve), and "configured, and the dependency is
    # down" about a dependency that was never brought up kept a red dot on a healthy office for as
    # long as that app stayed off — GlitchTip's two secrets on hp-laptop, 2026-10-07.
    # Nor can it need anyone's ACTION: «2 דורשים טיפול» stood over that office for a WhatsApp pairing
    # ("bot offline — start it to pair") and a Google grant ("click Connect") that no app in it uses.
    # The row keeps its connect / pair control — that is offered by the row's kind, not its status.
    if state in ("degraded", "needs_action") and not cons:
        state, detail = "unset", "no service in this office uses it"
    pillar = _pillar(prov)
    secret = _primary_is_secret(prov)
    is_derived = str(value or "").startswith("derived:")
    n_extra = len(prov.get("envs_extra", []) or [])
    return {"id": cid, "group": prov["group"], "pillar": pillar,
            "protocol": _protocol(prov, pillar),
            "app": _resolve_app(prov) or (_login_user(cid, prov, store) if prov.get("pin") else None),
            "title": prov.get("title", cid), "title_he": prov.get("title_he"),
            "kind": prov.get("kind"), "source": source,
            # a value revealed only to named services says none of its characters here (the row is read by anyone)
            "masked": ("•••" if value else None) if _reveal_to(prov) else mask(value),
            "secret": secret, "clear": (None if (secret or is_derived) else value),
            "fields_count": (1 if prov.get("env") else 0) + n_extra,
            "reveal_ok": prov.get("reveal_ok", True) and not is_derived and prov.get("kind") != "totp"
                         and not _reveal_to(prov),
            "rotatable": ("automint" in prov) or bool(prov.get("rotate")),
            "impact": prov.get("impact") or cons, "rotate_warn": prov.get("rotate_warn"),
            "status": state, "detail": detail, "required": required, "optional": bool(prov.get("optional")),
            "env": prov.get("env"), "consumers": cons, "now": prov.get("now", "").strip(),
            # an entry every office has, shown first with what it is for (its provider's `pin`, DGO-1825)
            "pin": bool(prov.get("pin")), "purpose_he": prov.get("purpose_he"), "about_he": prov.get("about_he"),
            # …and the provider's English words, when it has them, for a screen shown in an English office (DGO-3313)
            "purpose_en": prov.get("purpose_en"), "about_en": prov.get("about_en"),
            # a slot's last use, for the person (v04b-308): when, and by which service — never a value
            "used": ({"at": (prov.get("slot") or {}).get("last_used"), "by": (prov.get("slot") or {}).get("last_used_by")}
                     if (prov.get("slot") or {}).get("last_used") else None)}


_HEBREW = re.compile("[֐-׿]")
_LOGIN_HE = re.compile(r"^כניסה ל-(\S+)")


def _custom_titles(meta, cid):
    """(title, title_he) of a custom row: `title` is the English slot and `title_he` the Hebrew, as on a catalog row.
    A row whose Hebrew was written into the English slot — browser42's harvested logins («כניסה ל-<host>») and this
    file's login card, until DGO-3313: an English office read «כניסה ל-auth.localhost» on its secrets screen — is
    read as the Hebrew it is, and its English is said here: «Sign-in to <host>» for a login, its id otherwise.
    A SLOT's title is the label an agent asked for it by, and the slot code matches on it as a value (the second
    reader): it is left exactly as stored."""
    title, title_he = str(meta.get("title") or cid), meta.get("title_he")
    if title_he or meta.get("slot") or meta.get("protocol") or not _HEBREW.search(title):
        return title, title_he
    m = _LOGIN_HE.match(title)
    if not m:
        return cid, title
    kept = " — kept before it was replaced" if "לפני החלפה" in title else ""
    return f"Sign-in to {m.group(1)}{kept}", title


def custom_catalog(store):
    """User-added ad-hoc secrets (not in the git catalog) live under __custom__ in the vault."""
    out = {}
    for cid, meta in (store.get("__custom__") or {}).items():
        title, title_he = _custom_titles(meta, cid)
        out[cid] = {"id": cid, "group": "Custom (user-added)", "title": title,
                    "kind": meta.get("kind", "text-secret"), "consumers": meta.get("consumers", []),
                    "probe": {"type": "present"}, "custom": True,
                    "now": meta.get("now") or "added by a user directly in the connections UI/CLI/API"}
        if title_he:
            out[cid]["title_he"] = title_he
        if meta.get("env"):
            out[cid]["env"] = meta["env"]
        if meta.get("envs_extra"):
            out[cid]["envs_extra"] = meta["envs_extra"]
        if meta.get("app"):
            # A custom row may carry the same `app:` block a catalog row does (DGO-1640): a login card
            # is "a password plus the page it opens", and both the screen and browser42's bridge read
            # it from here rather than from a second field with a second spelling.
            out[cid]["app"] = meta["app"]
        if meta.get("wizard"):
            out[cid]["wizard"] = meta["wizard"]
        if meta.get("pillar"):
            out[cid]["pillar"] = meta["pillar"]
        # a declared SLOT (v04b-302) carries its protocol's rules on the row itself, so every read path holds them
        # exactly as it holds a catalog row's: who its value is revealed to, and the address it is fixed to
        for key in ("protocol", "origin", "slot", "fixed", "reveal_to", "optional", "about_he", "about_en"):
            if meta.get(key):
                out[cid][key] = meta[key]
        if meta.get("slot") and not meta.get("reveal_to"):
            out[cid]["reveal_to"] = ["(no reader)"]        # a slot never opens to every caller: it fails closed
    return out


def status_rows():
    cat, reqs, store = catalog(), manifest(), vault_read()
    mint_pass(cat, store)                       # auto-generate absent machine secrets -> DB
    cat = {**cat, **custom_catalog(store)}
    minted = set(store.get("__minted__", []))
    with ThreadPoolExecutor(max_workers=16) as ex:
        return list(ex.map(lambda kv: _row(kv[0], kv[1], reqs, store, minted), cat.items()))


# ── API ──
@app.get("/healthz")
def healthz():
    """`broker` is reported here on purpose: "the credential plane is up" and "the credential plane
    can still tell who is calling it" are different facts, and the second one degrading silently
    (docker socket gone -> every caller unidentified -> warn mode serves everyone) is precisely the
    failure this whole feature exists to prevent."""
    try:
        vault_read()
        vault = "readable"
    except VaultUnreadable:
        vault = "unreadable"
    return jsonify(ok=True, providers=len(catalog()), vault=vault,
                   broker={"mode": broker.MODE, "docker": identity.docker_available()})


@app.errorhandler(VaultUnreadable)
def _vault_unreadable(e):
    """Every route that reads the vault says WHY when it cannot (a 503 with the reason), instead of a bare 500
    that a consumer's inject.sh prints as HTML and boot-loops on (hos-002's second reader)."""
    return jsonify(ok=False, error=str(e), vault="unreadable"), 503


@app.get("/api/connections")
def api_connections():
    rows = status_rows()
    blockers = [r["id"] for r in rows if r["required"] and r["status"] in ("missing", "needs_action")]
    by = {}
    for r in rows:
        by.setdefault(r["status"], 0)
        by[r["status"]] += 1
    return jsonify(connections=rows,
                   summary={"total": len(rows), "by_status": by, "install_blockers": blockers})


@app.post("/api/resolve/<cid>")
def api_resolve(cid):
    prov = catalog().get(cid)
    if not prov:
        return jsonify(error="unknown connection"), 404
    source, value = resolve(cid, prov, vault_read())
    # a value revealed only to named services says none of its characters to anyone (DGO-1825, the third reader)
    shown = ("•••" if value else None) if _reveal_to(prov) else mask(value)
    return jsonify(id=cid, source=source, masked=shown, resolved=bool(value))


@app.get("/api/is-set/<cid>")
def api_is_set(cid):
    """Is this connection SET — a value the office holds for it (its vault override or its .env key), not a
    placeholder — yes or no, and nothing else. (Not `/api/set/<id>`: that path WRITES a value, POST, and clears
    it, DELETE.)

    For a gate that runs before something leaves the office (DGO-1814: the Drive agent asks it before its OpenAI
    nodes, and n8n keeps every node's answer in the execution's record). So: no value and no mask of one
    (`/api/resolve` masks: three characters and two of the key), and no live probe (`/api/connections` probes
    every provider of the office, some of them outside it). Unknown id → 404, `set: false`."""
    prov = {**catalog(), **custom_catalog(vault_read())}.get(cid)
    if not prov:
        return jsonify(id=cid, set=False, known=False), 404
    source, value = resolve(cid, prov, vault_read())
    # a custom row's value saved HERE was typed by a person, never .env.ex's placeholder (as probe() reads it)
    typed = bool(prov.get("custom")) and source == "db"
    return jsonify(id=cid, set=bool(value) and (typed or not _is_placeholder(value)), known=True)


@app.get("/api/cred/<cid>")
def api_cred(cid):
    """The full editable field-set of one credential (primary + envs_extra companions) so the
    operator can view/edit EVERY field here (user, email, password, token…) — never .env."""
    store = vault_read()
    prov = catalog().get(cid) or custom_catalog(store).get(cid)
    if not prov:
        return jsonify(error="unknown connection"), 404
    return jsonify(id=cid, title=prov.get("title", cid), title_he=prov.get("title_he"),
                   app=_resolve_app(prov), now=prov.get("now", "").strip(),
                   fields=_cred_fields(cid, prov, store),
                   # the card's own metadata (DGO-1640): «להציע בדפדפן הלשכה» and nothing secret
                   prefs=((store.get("__prefs__") or {}).get(cid) or {}))


@app.post("/api/reveal/<cid>")
def api_reveal(cid):
    """Reveal the ACTUAL resolved value of a field — the ONE route that returns a real secret.
    Deliberate, audit-logged. Optional {field} targets a companion; default = the primary."""
    store = vault_read()
    prov = catalog().get(cid) or custom_catalog(store).get(cid)
    if not prov:
        return jsonify(error="unknown connection"), 404
    if prov.get("kind") == "totp":
        # Write-once. A TOTP secret is never read back by a human — the plane mints codes from it —
        # so the one route that returns real secrets refuses this kind over the network; only the
        # operator inside this container (docker exec — the root key's holder anyway) still can.
        # The screen never offers the button: `reveal_ok` is false for the kind (_row).
        ident = broker.caller()
        if ident.get("method") != "loopback":
            broker.audit("reveal", "refuse", ident, connection=cid,
                         reason="a TOTP secret is written once and never revealed over the network")
            return jsonify(error="a TOTP secret is written once and never revealed over the network — "
                                 "GET /api/totp/<id> mints its code; to move it, re-enrol at the provider"), 403
    reveal_to = _reveal_to(prov)
    if reveal_to:
        # REVEALED ONLY TO THE SERVICES IT NAMES (DGO-1825: the office's Google password goes to the office
        # browser's own containers, verified by container id, and to no other — not an agent's container on the same
        # network, not a page the browser opened, not a person's screen; it is written once). The operator inside
        # this container still can.
        ident = broker.caller()
        if not _may_have(prov, ident, request):
            broker.audit("reveal", "refuse", ident, connection=cid,
                         reason=f"revealed only to {', '.join(sorted(reveal_to))}")
            return jsonify(error=f"{cid} is revealed only to {', '.join(sorted(reveal_to))}"), 403
    field = (request.get_json(silent=True) or {}).get("field")
    if field and field in _fixed(prov):            # a value the provider fixes is that value, wherever it is read
        return jsonify(id=cid, field=field, source="env", value=_fixed(prov)[field], revealed=True)
    if field and field != prov.get("env"):        # companion field
        dbv = store.get(f"{cid}:{field}")
        src, value = ("db", dbv) if dbv is not None else \
            (("env", os.environ[field]) if os.environ.get(field) else ("unset", None))
        _audit("reveal", cid, field=field)
        _record_reveal(cid, prov, field)
        return jsonify(id=cid, field=field, source=src, value=value, revealed=bool(value))
    source, value = resolve(cid, prov, store)
    if str(value or "").startswith("derived:"):
        return jsonify(id=cid, source=source, value=None,
                       note="ערך נגזר אוטומטית ממפתח אחר — אין ערך גולמי להצגה")
    _audit("reveal", cid, source=source)
    _record_reveal(cid, prov)
    # a value another office gave (a row copy, _COPIES) says whose it is: a holder never passes one on (one hop)
    given_by = _copy_of(store, cid) if source == "db" else ""
    return jsonify(id=cid, source=source, value=value, revealed=bool(value), **({"copy_of": given_by} if given_by else {}))


def _record_reveal(cid, prov, field=None):
    """WHO read a value, in the grant log — v04b-307's first stage (rule 8: warn, then refuse).

    `/api/reveal` answers any caller on the office network for a row that names no reader, and the agents' shells sit
    on that network (apps/bina-claude/AGENT.md). Its callers in the tree (2026-11-25, 7242 tracked files): the browser
    bridge (apps/browser42/logins.py) and the screen (ui.html) — and whoever else calls it live is what this line
    finds out. A reveal by a reader the row NAMES, or by the operator inside this container, is `allow`; any other is
    `warn`, served as before. The refusal is switched on only by the owner's word, with the broker's (autofill-008).
    Ids and the caller only — never a value."""
    ident = broker.caller()
    named = bool(_reveal_to(prov)) or ident.get("method") == "loopback"
    broker.audit("reveal", "allow" if named else "warn", ident, connection=cid, **({"field": field} if field else {}),
                 **({} if named else {"reason": "this row names no reader, so any caller on the office network is "
                                                "served — v04b-307 names its readers"}))


@app.get("/api/audit")
def api_audit():
    """Recent secret-base events (reveal/edit/rotate/connect/revoke), newest first."""
    return jsonify(audit=list(reversed(vault_read().get("__audit__", [])))[:200])


@app.get("/api/totp/<cid>")
def api_totp(cid):
    """Mint the CURRENT one-time code of a `totp` connection — `{code, next, expires_in}` — so a
    consumer (the office browser passing «אימות דו-שלבי») types a code it was handed and never holds
    the secret that makes it. The only read path for the kind: export and lease skip it, and `reveal`
    stays the owner's deliberate, audited act.

    Stricter than a lease, in EVERY mode: the caller must be identified from outside the request
    (broker.caller — the docker socket, or loopback for the operator inside this container), must be
    the service it names (`?service=`), and that service must declare this row in its own app.json
    connections[]. `warn` mode's "serve the unidentified" exists for the boot injector's staged
    rollout; a one-time code has no rollout. Every answer lands in the grant log; the code never does.

    404 with the FIELD name when the row holds no secret yet — the consumer turns that into its named
    refusal (`needs_totp_secret`) and the human handoff, instead of a guess."""
    store = vault_read()
    prov = catalog().get(cid) or custom_catalog(store).get(cid)
    if not prov or prov.get("kind") != "totp":
        return jsonify(error="not a totp connection", id=cid), 404
    ident = broker.caller()
    want = (request.args.get("service") or "").strip() or None
    try:
        if not ident.get("ok"):
            # Before `authorize`, which serves an unidentified caller in warn mode: a caller the
            # socket cannot name, or one presenting a container id it does not own, gets nothing
            # here whatever the mode. The attempt is in the grant log.
            raise broker.Refusal("caller could not be identified — a one-time code is never served to "
                                 "an unidentified caller, in any mode: " + (ident.get("reason") or "unknown"))
        svc, declared = broker.authorize(ident, want, service_requires)
        if cid not in declared:
            raise broker.Refusal(f"'{cid}' is not in {svc}'s declared connections[]")
    except broker.Refusal as e:
        broker.audit("totp", "refuse", ident, connection=cid, service_requested=want, reason=e.reason)
        return jsonify(error=e.reason, decision="refuse", mode=broker.MODE), e.status
    source, value = resolve(cid, prov, store)
    if not value:
        return jsonify(error="no TOTP secret stored", id=cid, field=prov.get("env")), 404
    try:
        minted = totp.mint(totp.parse(value))
    except ValueError as e:
        return jsonify(error=f"stored TOTP secret is not usable: {e}", id=cid, field=prov.get("env")), 409
    # The grant log is this mint's record (who, which row, when). Not `_audit`: that is a whole-vault
    # read-modify-write outside `_vault_lock`, racing every secret write — see api_instance_secret_put.
    broker.audit("totp", "allow", ident, connection=cid, service_requested=svc, source=source)
    return jsonify(id=cid, **minted)


@app.post("/api/conn/<cid>/test")
def api_conn_test(cid):
    """On-demand live test of a single connection — re-runs its probe against the real
    dependency right now (vs the passive status in /api/connections) and reports back."""
    store = vault_read()
    prov = catalog().get(cid) or custom_catalog(store).get(cid)
    if not prov:
        return jsonify(error="unknown connection"), 404
    source, value = resolve(cid, prov, store)
    state, detail = probe(prov, source, value)
    _audit("test", cid, status=state)
    return jsonify(id=cid, status=state, detail=detail, source=source,
                   ok=(state == "healthy"))


# ── a LOGIN card: address + user name + password + «להציע בדפדפן» (DGO-1640) ───────────────────
#
# THE OWNER'S SENTENCE (product review of Exampleu's office, 2026-11-09): «צריך שיהיה לי … הקישור, באיזה
# דף זה מופעל (accounts.google.com) … השם משתמש … הסיסמה … ואז כל פעם שאני נכנס בדפדפן … זה פשוט אמור
# להציע לי את זה … או שזה פשוט ישלים אוטומטית». The form he had offered a name, a title, a category and
# a value — none of the three things he named — which is why the browser bridge could already harvest a
# login into a card but nobody could CREATE one.
#
# Three decisions live here:
#   * ONE CALL. Three fields, one route: making the owner press "add" four times is how a form gets
#     half-filled. The id is DERIVED from the address, so the same site twice updates one row instead
#     of creating a second one that a sync would then fight.
#   * THE ADDRESS AND THE USER NAME ARE NOT SECRETS. Both the screen and `browser42`'s bridge have to
#     read them to offer anything at all, and asking for a reveal per page load would defeat the point.
#     Only the password is `secret`, and it is masked on every read.
#   * THE CHECKBOX IS METADATA. `prefs.autofill` says whether the office browser may hold this value in
#     Chromium's password store — a real decision (that store is not encrypted), so it never rides in a
#     companion field and every change is one audit line.
#
# (Written 2026-11-10 with the screen's button; the route was left out when hp-laptop took dgo-stable 71848a04b
# on 2026-11-11 — kept in 25f6138e6 — while the button came back with 711524071, so the live screen offered a
# button whose route answered 404. Landed from that commit's own code, v04b-301 / DGO-2412.)
LOGIN_PREFIX = "browser-login-"


def _address(address):
    """(origin, sign-in address) of an address, or (None, why — one Hebrew sentence).

    http(s) only, with a host, and never a user name or password inside it. The address keeps its path and loses its
    query and fragment: a sign-in page's query can carry a person's details, and the vault keeps none."""
    refusal = "כתובת צריכה להיות כתובת מלאה של דף הכניסה, כולל https:// — למשל https://internic.co.il/login"
    try:
        u = urllib.parse.urlsplit(str(address or "").strip())
        host, port = u.hostname, u.port
    except ValueError:
        return None, refusal
    scheme = u.scheme.lower()
    if scheme not in ("http", "https") or not host:
        return None, refusal
    if u.username is not None or u.password is not None:
        return None, "כתובת שיש בתוכה שם משתמש או סיסמה לא נשמרת — רק כתובת הדף"
    if ":" in host:
        host = f"[{host}]"
    else:
        # A Hebrew host is its IDNA form, as Chrome keeps it and the bridge reads it (`xn--…`): two Hebrew sites
        # were one slug (`browser-login-co-il`) and the second card replaced the first site's password
        try:
            host = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            return None, refusal
    origin = f"{scheme}://{host}" + (f":{port}" if port and port != {"http": 80, "https": 443}[scheme] else "")
    # the path is kept PERCENT-ENCODED: a quote, a backslash or a bracket stored here reached the screen's «פתח» as
    # script (`window.open('…')`, ui.html) — any caller declares a slot or a card (the second reader of landing 2)
    return origin, origin + urllib.parse.quote(u.path or "/", safe="/-._~!$&()*+,;=:@%")


def _origin_slug(origin):
    """(row id, env prefix) of the ONE row an origin has — the browser bridge's own rule (apps/browser42/logins.py
    `custom_id`), so a card, a declared slot and a login harvested from Chrome meet on one row per site: the host and
    its port, and the scheme when it is not https."""
    scheme, _, rest = origin.partition("://")
    slug = re.sub(r"[^a-z0-9]+", "-", rest.lower()).strip("-") or "login"
    if scheme.lower() != "https":
        slug = f"{scheme.lower()}-{slug}"
    return LOGIN_PREFIX + slug, "BROWSER_LOGIN_" + slug.replace("-", "_").upper()


def _login_env_prefix(cid: str) -> str:
    return "BROWSER_LOGIN_" + cid[len(LOGIN_PREFIX):].replace("-", "_").upper()


@app.post("/api/logins")
def api_login_add():
    """Create or update ONE login card. Never returns the password; never stores it in clear form."""
    b = request.get_json(force=True, silent=True) or {}
    username = str(b.get("username") or "").strip()
    password = b.get("password")
    origin, address = _address(b.get("address"))
    if not origin:
        return jsonify(error=address), 400
    if not password or not isinstance(password, str):
        return jsonify(error="סיסמה חסרה — הכניסה נשמרת בכספת רק כשהסיסמה מוזנת כאן"), 400
    autofill = b.get("autofill", True)
    if not isinstance(autofill, bool):
        return jsonify(error="התיבה «להציע בדפדפן הלשכה» מקבלת true או false"), 400
    cid = _origin_slug(origin)[0]
    if b.get("id") and str(b["id"]).strip() != cid:
        # a card's id IS its address's: an id from the body would name another row — a catalog row, another site's
        # card, a password the bridge kept aside (`…-kept-…`) — and this route writes its primary value
        return jsonify(error=f"המזהה של כרטיס כניסה נגזר מהכתובת שלו ({cid})", id=cid), 400
    if cid in catalog():
        return jsonify(error=f"{cid} is a row of the catalog, not a card", id=cid), 409
    env = _login_env_prefix(cid)
    host = urllib.parse.urlsplit(origin).hostname
    with _vault_lock:
        store = vault_read()
        meta = (store.get("__custom__") or {}).get(cid) or {}
        if meta and not meta.get("slot") and origin not in _row_origins(cid, custom_catalog(store)[cid], store):
            # two sites, one id (`my-bank.co.il` and `my.bank.co.il` are one slug, the bridge's rule): the second
            # card would silently replace the first site's password — refused, and said (the second reader)
            return jsonify(error="כבר יש בסודות כניסה לאתר אחר באותו מזהה — לא נדרסת", id=cid), 409
        if meta.get("slot"):
            # A SLOT an agent declared for this site (v04b-302) is filled here and keeps its rules: its address is
            # fixed (a card for another address is another row), its value goes only to its protocol's readers, and
            # the browser's own password store never holds it, whatever the checkbox said.
            if meta.get("origin") != origin:
                return jsonify(error="הכתובת של מקום בסודות קבועה — לכתובת אחרת פותחים מקום חדש", id=cid), 409
            prov = custom_catalog(store)[cid]
            was = _slot_filled(cid, prov, store)
            store[cid] = password
            if username:
                store[f"{cid}:{env}_USER"] = username
            store.setdefault("__prefs__", {})[cid] = {"autofill": False}
            vault_write(store)
            _audit("login", cid, autofill=False, slot=True)
            if not was and _slot_filled(cid, prov, store):
                _audit("slot-filled", cid, protocol=prov.get("protocol"))
            return jsonify(ok=True, id=cid, source="db", masked="•••", slot=True, prefs={"autofill": False})
        # a card updated with no user name keeps the one it has (the form's field left empty is not «no user»)
        username = username or str(store.get(f"{cid}:{env}_USER") or "")
        store[cid] = password                                  # the primary (and only) secret
        store[f"{cid}:{env}_USER"] = username
        store[f"{cid}:{env}_URL"] = address
        store.setdefault("__custom__", {})[cid] = {
            "title": b.get("title") or f"כניסה ל-{host}",
            "kind": "login", "pillar": b.get("pillar") or "app-password",
            "env": f"{env}_PASSWORD",
            "envs_extra": [f"{env}_USER", f"{env}_URL"],
            "app": {"name": host, "url": address, "user": username},
            "wizard": "כתובת, שם משתמש וסיסמה; הדפדפן של הלשכה מציע אותם בכניסה",
            # no app named by default (gate G9: layer 1 never names one); the bridge finds a card by its address
            "consumers": [str(c) for c in (b.get("consumers") or [])],
            # a card waits on a person, never on an install: it is not a blocker of the office coming up
            "optional": True,
        }
        store.setdefault("__prefs__", {})[cid] = {"autofill": autofill}
        vault_write(store)
        _audit("login", cid, autofill=autofill)
    return jsonify(ok=True, id=cid, source="db", masked=mask(password),
                   prefs={"autofill": autofill})


@app.put("/api/cred/<cid>/prefs")
def api_cred_prefs(cid):
    """«להציע בדפדפן הלשכה» and its siblings — metadata, never a secret, always audited."""
    b = request.get_json(force=True, silent=True) or {}
    if "autofill" in b and not isinstance(b.get("autofill"), bool):
        return jsonify(error="התיבה «להציע בדפדפן הלשכה» מקבלת true או false"), 400
    with _vault_lock:
        store = vault_read()
        prov = catalog().get(cid) or custom_catalog(store).get(cid)
        if not prov:
            return jsonify(error="unknown connection"), 404
        if prov.get("slot") and b.get("autofill") is True:
            # a slot's value is typed by the office at the moment of a task and never kept in the browser's store,
            # where a page the agent drives could read it (v04b-302, the rule the office's Google row keeps)
            return jsonify(error="ערך של מקום בסודות מוקלד בזמן משימה ולא נשמר בדפדפן", id=cid), 409
        prefs = dict((store.get("__prefs__") or {}).get(cid) or {})
        if "autofill" in b:
            prefs["autofill"] = b["autofill"]
        store.setdefault("__prefs__", {})[cid] = prefs
        vault_write(store)
        _audit("prefs", cid, **prefs)
    return jsonify(ok=True, id=cid, prefs=prefs)


def vault_report() -> dict:
    """What protects the vault file, in facts — and never a value.

    The owner asked («תוודא שזה באמת מוצפן בפנים … לפי הסטנדרטים הכי גבוהים») and the answer must be
    something he can RUN, not something a docstring claims. Read-only: it opens the file to check it
    is a Fernet token, and reports size, mode, whether the configured key is the public development
    one, and how the grant log is protected. A public key is named as a finding, not a boolean.
    """
    path = pathlib.Path(VAULT_PATH)
    report = {"path": VAULT_PATH, "exists": path.is_file(), "bytes": 0, "mode": 0,
              "fernet": False, "key_is_public": False, "old_key_set": bool(os.environ.get("CONNECTIONS_ROOT_KEY_OLD")),
              "entries": 0, "audit_entries": 0, "grant_log": {}, "sentences": []}
    if path.is_file():
        st = path.stat()
        with path.open("rb") as fh:
            head = fh.read(6)
        report.update(bytes=st.st_size, mode=st.st_mode & 0o777,
                      # every Fernet token opens with the version byte 0x80, base64'd as "gA…"
                      fernet=head.startswith(b"gAAAAA"))
    root = os.environ.get("CONNECTIONS_ROOT_KEY") or DEV_ROOT_KEY
    report["key_is_public"] = root in PUBLIC_ROOT_KEYS
    try:
        store = vault_read()
        report["entries"] = len([k for k in store if not k.startswith("__") and k != "instances"])
        report["audit_entries"] = len(store.get("__audit__") or [])
    except VaultUnreadable:
        report["sentences"].append("הכספת אינה נפתחת במפתח המוגדר — שום דבר לא נמחק, אבל צריך את המפתח הנכון")
    glog = pathlib.Path(broker.GRANT_LOG)
    if glog.parent.is_dir():
        report["grant_log"] = {"exists": glog.is_file(),
                               "mode": (glog.stat().st_mode & 0o777) if glog.is_file() else 0}
        if glog.is_file() and report["grant_log"]["mode"] & 0o077:
            report["sentences"].append("יומן ההרשאות קריא לכל משתמש במכונה — שמים עליו 0600")
    if not report["fernet"]:
        report["sentences"].append("הקובץ אינו נראה כטוקן Fernet — כדאי לבדוק לפני שמסתמכים עליו")
    if report["key_is_public"]:
        report["sentences"].append("הכספת מוצפנת במפתח הציבורי שכתוב בקוד: כל מי שיש לו את הקובץ יכול לפתוח אותו. "
                                   "מחליפים: מפתח חדש ב-CONNECTIONS_ROOT_KEY, הישן ב-CONNECTIONS_ROOT_KEY_OLD, "
                                   "הרצה מחדש — הכספת נצפנת מחדש")
    return report


@app.get("/api/vault/check")
def api_vault_check():
    """`./dgo connections vault-check` — read-only, and it answers in words a person can act on."""
    return jsonify(vault_report())


# ── a SLOT: an outside service's place in «סודות», declared EMPTY (v04b-302, DGO-2413) ──────────────────────────
#
# The owner's standing rule (DGO-2367, 2026-11-24): an outside service is always a slot in «סודות» with a ready
# link, used by injection into the office browser or by an office app — and the agent never answers «I don't put
# passwords in a browser». Until this, an agent could not MAKE that place: /api/add, /api/logins and /api/instances
# all take the value, and the value is the one thing an agent never holds. So a slot is DECLARED with no value — a
# protocol, a label, an address — the person fills it in the screen, and `slot.filled` tells the agent.
#
# What a slot can be is ONE registry, protocols.yaml (data, not code). `web_login` is the generic form of the
# office's Google row (DGO-1825), and it is the same row the login card above and the browser bridge's harvest make
# for that address: one id per site (`_origin_slug`), whoever comes first. A slot keeps three rules from birth:
#   1. its value is revealed only to the readers its PROTOCOL names (`reveal_to`, verified by container id) — never
#      to the agent that declared it, and nothing in a request widens the list;
#   2. the office browser's own password store never holds it (`prefs.autofill` false): it is typed at the moment
#      of a task, as the Google row is;
#   3. its address is FIXED (`fixed`): another address is another slot, so no caller points a saved password at
#      another site.
PROTOCOLS_FILE = os.path.join(ROOT, "protocols.yaml")
#: what a declaration may never carry: a slot is declared empty, and its values are typed by a person in the screen
_SLOT_VALUE_KEYS = ("password", "value", "secret", "token", "totp", "username", "user", "env", "envs_extra")


def slot_readers(protocol):
    """The compose services that read `protocol`'s slots: those whose OWN app.json `connections[]` declares
    `slot:<protocol>` (compiled into connections.consumers.yaml). Layer 1 never names them (gate G9)."""
    return sorted({r["service"] for r in manifest().get(f"slot:{protocol}", []) if r.get("service")})


def slot_protocols():
    """The registry (protocols.yaml) as {name: spec}. A missing file declares none; a broken one is an error."""
    try:
        data = _yaml_file(PROTOCOLS_FILE)
    except FileNotFoundError:
        return {}
    protos = data.get("protocols") if isinstance(data, dict) else None
    return {str(k): v for k, v in protos.items() if isinstance(v, dict)} if isinstance(protos, dict) else {}


def _slot_fields(cid, prov, store, protos=None):
    """[{key, label, set, required}] of a row: whether each field HOLDS a value — never the value, never a mask of it
    (a mask is characters of the value). A declared slot's required fields are its protocol's; any other row's, its
    primary value."""
    spec = (protos if protos is not None else slot_protocols()).get(prov.get("protocol")) if prov.get("slot") else None
    needed = [f.get("suffix") for f in ((spec or {}).get("fields") or {}).values()
              if isinstance(f, dict) and f.get("required") and f.get("suffix")]
    primary, fixed, out = prov.get("env"), _fixed(prov), []
    for k in ([primary] if primary else []) + list(prov.get("envs_extra") or []):
        v = resolve(cid, prov, store)[1] if k == primary else (fixed.get(k) or store.get(f"{cid}:{k}")
                                                               or os.environ.get(k))
        # a catalog row's value may be .env.ex's placeholder; a custom row's was typed by a person
        held = bool(v) and (bool(prov.get("custom")) or not _is_placeholder(v))
        out.append({"key": k, "label": _label(prov, k), "set": held,
                    "required": any(k.endswith(s) for s in needed) if spec else k == primary,
                    **({"fixed": True} if k in fixed else {})})
    return out


def _slot_filled(cid, prov, store, protos=None):
    fields = _slot_fields(cid, prov, store, protos)
    return bool(fields) and all(f["set"] for f in fields if f["required"])


def _bare_host(origin):
    host = (urllib.parse.urlsplit(origin).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _row_origins(cid, prov, store):
    """The origins a row is FOR — a slot's own, a fixed or `app:` address, a clear `*_URL` field — to find it by one."""
    seen = [prov.get("origin"), *_fixed(prov).values(), (_resolve_app(prov) or {}).get("url")]
    seen += [store.get(f"{cid}:{k}") or os.environ.get(k)
             for k in (prov.get("envs_extra") or []) if k.endswith("_URL") and not _field_is_secret(k)]
    return [o for o in (_address(a)[0] for a in seen if a) if o]


def _slot_view(cid, prov, store, protos=None):
    """One slot as an agent sees it: what it is, whether it is filled, its fields' names, who reads it, its link."""
    fields = _slot_fields(cid, prov, store, protos)
    filled = bool(fields) and all(f["set"] for f in fields if f["required"])
    origins = _row_origins(cid, prov, store)
    return {"id": cid, "protocol": prov.get("protocol") or _protocol(prov, _pillar(prov)),
            "kind": "slot" if prov.get("slot") else ("custom" if prov.get("custom") else "catalog"),
            "label": prov.get("title_he") or prov.get("title") or cid,
            "origin": prov.get("origin") or (origins[0] if origins else None),
            "filled": filled, "state": "filled" if filled else "waiting", "fields": fields,
            "used_by": sorted(_reveal_to(prov)) or list(prov.get("consumers") or []),
            # ids only in a link — never an address or a person's detail (links.py; v04b-303 opens the slot itself)
            "link": f"/go/connections/slot/{cid}",
            # whether a pickup link waits for it, and until when — never the link itself, which only its mint answers
            "pickup": _pickup_live(store, cid)}


@app.get("/api/slots")
def api_slots():
    """Find a slot: by address (`origin=`), by a word of its service (`service=` — its id, title or app name), by
    `id=`; with none of them, every slot declared so far. Rows and accounts (instances) both answer a `service=`.
    Each answer says whether the slot is FILLED and names its fields; it never carries a value or a mask of one."""
    origin_q = (request.args.get("origin") or "").strip()
    service_q = (request.args.get("service") or "").strip().lower()
    id_q = (request.args.get("id") or "").strip()
    want_host = None
    if origin_q:
        origin, why = _address(origin_q if "://" in origin_q else "https://" + origin_q)
        if not origin:
            return jsonify(error=why), 400
        want_host = _bare_host(origin)
    store, protos = vault_read(), slot_protocols()
    found = []
    for cid, prov in {**catalog(), **custom_catalog(store)}.items():
        if id_q and cid != id_q:
            continue
        if not (origin_q or service_q or id_q) and not prov.get("slot"):
            continue
        if want_host and want_host not in {_bare_host(o) for o in _row_origins(cid, prov, store)}:
            continue
        if service_q and not any(service_q in str(x or "").lower() for x in
                                 (cid, prov.get("title"), prov.get("title_he"), (prov.get("app") or {}).get("name"))):
            continue
        found.append(_slot_view(cid, prov, store, protos))
    accounts = []
    if service_q and not (origin_q or id_q):
        accounts = [{**_instance_public(iid, rec), "kind": "instance", "filled": True}
                    for iid, rec in sorted(_instances(store).items())
                    if any(service_q in str(x or "").lower() for x in (iid, rec.get("protocol"), rec.get("label")))]
    return jsonify(slots=found, instances=accounts, protocols=sorted(protos))


@app.post("/api/slots")
def api_slot_declare():
    """Declare an EMPTY slot: {protocol, origin, label?, login_url?} -> {id, state: "waiting", link, …}.

    The same address twice is the same slot (200, `created: false`) — an agent asks again freely, and nothing about
    an existing slot (its address, its readers, its label) is changed by asking. A declaration that carries a value
    is refused before anything is stored: the person types the value in the screen."""
    b = request.get_json(force=True, silent=True)
    if not isinstance(b, dict):
        return jsonify(error="the body is a JSON object: {protocol, origin, label?}"), 400
    carried = sorted(k for k in b if k in _SLOT_VALUE_KEYS)
    if carried:
        return jsonify(error="מקום בסודות נפתח ריק: את הערכים מקליד אדם במסך הסודות, והם לא נשלחים לכאן",
                       refused_fields=carried), 400
    protos = slot_protocols()
    name = str(b.get("protocol") or "").strip()
    spec = protos.get(name)
    if not spec:
        return jsonify(error=f"no protocol '{name}' in the registry (platform-base/connections/protocols.yaml)",
                       protocols=sorted(protos)), 400
    if spec.get("kind") == "secret":
        return _declare_secret(b, name, spec, protos)          # one value, no address: «A PICKUP» below
    origin, address = _address(b.get("origin") or b.get("url") or b.get("address"))
    if not origin:
        return jsonify(error=address), 400
    if b.get("login_url"):
        login_origin, login_address = _address(b["login_url"])
        if login_origin != origin:
            return jsonify(error="דף הכניסה צריך להיות באותה כתובת של המקום (אותו אתר)"), 400
        address = login_address
    readers = slot_readers(name)
    if not readers:
        # no installed app reads this protocol's slots: a slot no one may be handed is not made (and an empty reader
        # list would mean «every caller» to the reveal rule)
        return jsonify(error=f"no app of this office reads «{name}» slots — the app that would use one declares "
                             f"`slot:{name}` in its own app.json connections[]", protocol=name), 409
    host = urllib.parse.urlsplit(origin).hostname
    label = " ".join(str(b.get("label") or "").split())[:120] or f"{spec.get('title_he') or name} — {host}"
    cid, env = _origin_slug(origin)
    fields = {k: f for k, f in (spec.get("fields") or {}).items() if isinstance(f, dict) and f.get("suffix")}
    primary = next((env + f["suffix"] for f in fields.values() if f.get("primary")), None)
    url_key = env + str(spec.get("address_suffix") or "_URL")
    ident = broker.caller()
    with _vault_lock:
        store = vault_read()
        if cid in catalog():
            return jsonify(error=f"{cid} is a row of the catalog — not a slot", id=cid), 409
        meta = (store.get("__custom__") or {}).get(cid)
        if meta and meta.get("slot"):
            return jsonify(**_slot_view(cid, custom_catalog(store)[cid], store, protos), created=False)
        upgraded = None
        if meta:
            # The site already has a row — a card a person made, a login the bridge harvested from Chrome. It BECOMES
            # the slot: its values kept, its rules the protocol's. Handed back as it was, the person filled a row any
            # caller could read or point at another site (the second reader). A row of another site under this id,
            # or of another shape, is not taken over: refused, and said.
            prov = custom_catalog(store)[cid]
            if origin not in _row_origins(cid, prov, store) or meta.get("env") != primary \
                    or url_key not in (meta.get("envs_extra") or []):
                return jsonify(error=f"{cid} is already a row for another site or of another shape — "
                                     "it is not made a slot", id=cid), 409
            kept = _address(store.get(f"{cid}:{url_key}") or "")
            address = kept[1] if kept[0] == origin else address      # the person's own sign-in page, when it is one
            label = meta.get("title") or label
            upgraded = str(meta.get("kind") or "custom")
        else:
            # a NEW slot starts empty: a value under its id that no row owns (a removed row's field, one written
            # ahead of the declaration) would make it «filled» before a person typed anything (the second reader)
            for k in [k for k in store if k == cid or k.startswith(cid + ":")]:
                del store[k]
        store.setdefault("__custom__", {})[cid] = {
            "title": label, "kind": str(spec.get("kind") or "login"), "protocol": name,
            "pillar": str(spec.get("pillar") or "app-password"),
            "env": primary,
            "envs_extra": [env + f["suffix"] for f in fields.values() if not f.get("primary")] + [url_key],
            # the row is titled by what the agent called it («פריוריטי»), not by its host (v04b-303's simulation)
            "app": {"name": label, "url": address},
            "about_he": (f"מקום שנפתח לכניסה ל-{host}. ממלאים כאן שם משתמש וסיסמה, פעם אחת: הדפדפן של הלשכה מקליד "
                         f"אותם בזמן משימה, והסוכן לא רואה את הסיסמה. הכתובת קבועה."),
            # (no quote character in a stored row — test_slots: an address never carries a quote to the screen)
            "about_en": (f"A slot opened for signing in to {host}. The username and the password are typed here once: the "
                         f"office browser types them during a task, and Azaria never sees the password. The address is fixed."),
            "fixed": {url_key: address},
            "reveal_to": readers,
            "origin": origin,
            "consumers": readers,
            "wizard": str(spec.get("wizard") or ""),
            # a slot waits on a person, never on an install: it is not a blocker of the office coming up
            "optional": True,
            "slot": {"declared_at": int(time.time()),
                     "declared_by": ident.get("service") or ident.get("method") or "unknown",
                     **({"made_from": upgraded} if upgraded else {})},
        }
        store.setdefault("__prefs__", {})[cid] = {"autofill": bool(spec.get("autofill", False))}
        vault_write(store)
        _audit("slot-declare", cid, protocol=name, upgraded=bool(upgraded))
        view = _slot_view(cid, custom_catalog(store)[cid], store, protos)
    if upgraded:
        # said, never silent (the re-check): the person's row changed hands — its password is now the office browser's
        # to type and no longer shown on the screen, and a copy the bridge put in Chromium's store before stays there
        return jsonify(**view, created=False, made_from=upgraded,
                       note="this site's existing row is now the slot: its values are kept, its password is revealed "
                            "only to the protocol's reader and no longer shown on the screen; a copy already in the "
                            "office browser's own password store stays there until it is removed")
    return jsonify(**view, created=True), 201


# ── A PICKUP: the one link a person opens anywhere to paste a secret into ONE slot (DGO-2757, msg 2609) ──
# The owner, 2026-11-30: «a perfect flow for creating a secret so whenever you need a new token … it will be few clicks
# away from link with a ready secret, I just paste and save and you can continue». A slot's own link opens the Secrets
# screen, which only this office's console reaches: the hub withholds the vault (herd.yaml `admin_apps`), and the HP
# console refuses its vault door to a link's caller (admins only, DGO-1755). So declaring a `secret` slot also mints a
# PICKUP: a random token bound to that slot's primary value, good once, until it expires. Its page (`/pickup/<token>`)
# takes one value and answers nothing back — no value, no mask, no other row. The office's console serves it on a
# narrow door of its own (console app.py `/pickup/`), which the hub reaches through the office's console tile, so the
# value is written once, here, and never copied. Only the token's SHA-256 is kept; one live pickup per row.
_PICKUPS = "__pickups__"
PICKUP_TTL = int(os.environ.get("CONN_PICKUP_TTL") or 24 * 3600)
PICKUP_TTL_MAX = 7 * 24 * 3600
#: what a person may paste through a pickup: one typed value. A derived row, a grant, a QR session or a certificate is
#: made elsewhere, and a login has two fields (its screen)
_PICKUP_KINDS = ("text-secret", "password", "app-password", "totp")
_PICKUP_TOKEN = re.compile(r"[A-Za-z0-9_-]{40,64}")
_SECRET_ID = re.compile(r"[a-z0-9][a-z0-9-]{1,62}")
#: the app tile a hub link reaches: «חיבורים» itself, because `/pickup/<token>` is a screen of THIS app
#: (`/#/m/<app>/pickup/<token>`). It was "console-home", and the console is not a tile — measured 2026-12-06
#: (DGO-2753): `/go/console-home.<office>/pickup/<token>` answers 404 «אין בלשכה הזאת מסך בשם …», while
#: `/go/connections.<office>/pickup/<token>` answers 200 and lands on the paste page. Every pickup link this office
#: minted went out broken — four of them for the GLM key alone, each one a person asked to paste and finding nothing
#: (the owner's msg 2597 waited six days on it).
CONSOLE_TILE = "connections"
VALUE_MAX = 8192


def _pickup_hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def _pickup_live(store, cid):
    """{expires_at} of the row's live pickup, or None. Never the token: only its mint answers that."""
    now = int(time.time())
    for rec in (store.get(_PICKUPS) or {}).values():
        if isinstance(rec, dict) and rec.get("id") == cid and int(rec.get("exp") or 0) > now:
            return {"expires_at": int(rec["exp"])}
    return None


def _pickup_find(store, tok):
    """The row id a live token is for, or None: a malformed, unknown, used or expired token is all the same «no»."""
    if not isinstance(tok, str) or not _PICKUP_TOKEN.fullmatch(tok):
        return None
    rec = (store.get(_PICKUPS) or {}).get(_pickup_hash(tok))
    return rec.get("id") if isinstance(rec, dict) and int(rec.get("exp") or 0) > int(time.time()) else None


def _pickup_mint(store, cid, ttl, by):
    """A new token for `cid`, in `store` (the caller holds the lock and writes it): the row's earlier pickup and every
    expired one go, so a row has one live link and the table never grows."""
    now = int(time.time())
    table = {h: r for h, r in (store.get(_PICKUPS) or {}).items()
             if isinstance(r, dict) and r.get("id") != cid and int(r.get("exp") or 0) > now}
    tok = secrets.token_urlsafe(32)
    table[_pickup_hash(tok)] = {"id": cid, "exp": now + ttl, "made": now, "by": str(by)[:64]}
    store[_PICKUPS] = table
    return tok, now + ttl


def _pickup_links(tok):
    """{path, link}: the path on this office's console, and the address a person opens from anywhere. An office whose
    console is a `.localhost` name (the HP's) links the hub's console (CONSOLE_PUBLIC_URL, herd.yaml `hub_console`)
    through its own console tile (`/go/<tile>.<office>/…`, DGO-1433); an office with a public console links that."""
    path = f"/pickup/{tok}"
    own = (os.environ.get("CONSOLE_BASE_URL") or "").strip().rstrip("/")
    hub = (os.environ.get("CONSOLE_PUBLIC_URL") or "").strip().rstrip("/")
    office = (os.environ.get("DGO_OFFICE_ID") or "").strip()
    host = re.sub(r"^[a-z]+://", "", own).split("/", 1)[0].rsplit(":", 1)[0].lower()
    local = not host or host == "localhost" or host.endswith(".localhost") or host.startswith("127.")
    if hub and office and local and _SECRET_ID.fullmatch(office):
        return {"path": path, "link": f"{hub if '://' in hub else 'https://' + hub}/go/{CONSOLE_TILE}.{office}{path}"}
    return {"path": path, "link": f"{own if '://' in own else 'https://' + own}{path}" if own else path}


def _declare_secret(b, name, spec, protos):
    """A `secret` slot — one typed value — and its pickup: {id, state, …, pickup: {link, path, expires_at}}.

    `id` of a row that exists (the catalog's deepseek-key, a row a person made): the row stays exactly as it is — its
    readers are its own apps' declarations — and only a pickup is minted. `label` (and an optional new `id`) for a new
    secret: a row is made EMPTY, revealed only to the apps that declare `slot:secret`, or to the one of them `for`
    names; the same label twice is the same slot. Asking again mints a fresh link and retires the old one."""
    try:
        ttl = int(b.get("ttl") or PICKUP_TTL)
    except (TypeError, ValueError):
        return jsonify(error="ttl is a number of seconds"), 400
    ttl = max(300, min(ttl, PICKUP_TTL_MAX))
    want_id = str(b.get("id") or "").strip()
    label = " ".join(str(b.get("label") or "").split())[:120]
    ident = broker.caller()
    by = ident.get("service") or ident.get("method") or "unknown"
    with _vault_lock:
        store = vault_read()
        cat, custom = catalog(), custom_catalog(store)
        prov = cat.get(want_id) or custom.get(want_id) if want_id else None
        if prov is None and want_id and not label:
            return jsonify(error=f"no row «{want_id}» in the office's secrets — a new secret is declared with a label",
                           id=want_id), 404
        if prov is not None:
            cid = want_id
            if str(prov.get("kind") or "") not in _PICKUP_KINDS:
                return jsonify(error=f"«{cid}» is a {prov.get('kind')} row — it is not one pasted value, so it has no "
                                     "pickup", id=cid), 409
            if prov.get("slot") and prov.get("protocol") not in (None, name):
                return jsonify(error=f"«{cid}» is a {prov.get('protocol')} slot, filled in the Secrets screen", id=cid), 409
            created = False
        else:
            if not label:
                return jsonify(error="the body is {protocol: secret, id} for a row that exists, or {protocol: secret, "
                                     "label, id?, for?} for a new secret"), 400
            hit = next((k for k, p in custom.items() if p.get("slot") and p.get("protocol") == name
                        and p.get("title") == label), None)
            readers = slot_readers(name)
            if hit:
                cid, prov, created = hit, custom[hit], False
            elif not readers:
                return jsonify(error=f"no app of this office reads «{name}» slots — the app that would use one declares "
                                     f"`slot:{name}` in its own app.json connections[]", protocol=name), 409
            else:
                asked = sorted({s.strip() for s in str(b.get("for") or "").split(",") if s.strip()})
                if asked and not set(asked) <= set(readers):
                    return jsonify(error="«for» names a service that does not read secret slots",
                                   readers=readers), 400
                slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40]
                cid = want_id or f"secret-{slug or secrets.token_hex(3)}"
                if not _SECRET_ID.fullmatch(cid) or cid in cat or cid in custom:
                    return jsonify(error=f"«{cid}» is not a free id for a new secret", id=cid), 409
                env = re.sub(r"^SECRET_", "", re.sub(r"[^A-Z0-9]+", "_", cid.upper())) + "_SECRET"
                if any(p.get("env") == env for p in {**cat, **custom}.values()):
                    return jsonify(error=f"another row already holds {env}", id=cid), 409
                for k in [k for k in store if k == cid or k.startswith(cid + ":")]:
                    del store[k]                  # a new slot starts empty (as a web_login slot does)
                store.setdefault("__custom__", {})[cid] = {
                    "title": label, "kind": "text-secret", "protocol": name,
                    "pillar": str(spec.get("pillar") or "text-secret"), "env": env, "envs_extra": [],
                    "app": {"name": label},
                    "about_he": "סוד שהלשכה ביקשה. מדביקים אותו בקישור או כאן ושומרים, פעם אחת: הוא לא מוצג שוב, "
                                "ונמסר רק לשירות שקורא אותו.",
                    "about_en": "A secret the office asked for. Paste it in the link or here and save, once: it is not shown "
                                "again, and is handed only to the service that reads it.",
                    "reveal_to": asked or readers, "consumers": asked or readers,
                    "wizard": str(spec.get("wizard") or ""), "optional": True,
                    "slot": {"declared_at": int(time.time()), "declared_by": by},
                }
                store.setdefault("__prefs__", {})[cid] = {"autofill": False}
                prov, created = custom_catalog(store)[cid], True
        tok, exp = _pickup_mint(store, cid, ttl, by)
        vault_write(store)
        if created:
            _audit("slot-declare", cid, protocol=name)
        _audit("pickup-made", cid, protocol=name)
        view = _slot_view(cid, prov, store, protos)
    # the mint is the one answer that carries the link (the view says only that one waits)
    return jsonify(**{**view, "pickup": {**_pickup_links(tok), "expires_at": exp}}, created=created), \
        201 if created else 200


def _pickup_answer(page_status, **said):
    """A pickup's answer: JSON to a call, the page to a browser — never cached, never sent onward as a referrer."""
    if "application/json" in (request.headers.get("Accept") or "") or request.method == "POST":
        resp = jsonify(**said)
    else:
        resp = Response(_pickup_page(said), mimetype="text/html")
    resp.status_code = page_status
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


@app.get("/pickup/<tok>")
def pickup_open(tok):
    """The page a person opens: what is asked (the row's name), and one field. 410 for a link that is no longer live."""
    store = vault_read()
    cid = _pickup_find(store, tok)
    prov = (catalog().get(cid) or custom_catalog(store).get(cid)) if cid else None
    if not prov:
        return _pickup_answer(410, ok=False, state="gone")
    # `label_en`: the provider's English name, for a page shown in an English office (DGO-3313)
    return _pickup_answer(200, ok=True, state="waiting", label=prov.get("title_he") or prov.get("title") or cid,
                          label_en=prov.get("title") or cid,
                          expires_at=(_pickup_live(store, cid) or {}).get("expires_at"))


@app.post("/pickup/<tok>")
def pickup_save(tok):
    """Save the pasted value into the token's row — the row's own write (`edit` in the log, `slot.filled` on the flow)
    — and spend the token. The answer names the row and nothing of the value."""
    b = request.get_json(force=True, silent=True)
    v = b.get("value") if isinstance(b, dict) else None
    v = v.strip() if isinstance(v, str) else ""
    if not v or len(v) > VALUE_MAX:
        return _pickup_answer(400, ok=False, error="מדביקים את הסוד עצמו (עד 8,192 תווים)",
                              error_en="Paste the secret itself (up to 8,192 characters)")
    with _vault_lock:
        store = vault_read()
        cid = _pickup_find(store, tok)
        prov = (catalog().get(cid) or custom_catalog(store).get(cid)) if cid else None
        if not prov:
            return _pickup_answer(410, ok=False, state="gone", error="הקישור הזה כבר לא פעיל",
                                  error_en="This link is no longer active")
        if prov.get("kind") == "totp":
            try:
                v = totp.canonical(v)
            except ValueError as e:
                return _pickup_answer(400, ok=False, error=f"not a usable TOTP secret: {e}")
        store[cid] = v
        (store.get(_COPIES) or {}).pop(cid, None)     # a value pasted here is this office's own, never a copy
        store[_PICKUPS].pop(_pickup_hash(tok), None)  # good once
        vault_write(store)
        _audit("edit", cid, via="pickup")
        # the agent that asked continues on this — every pickup save is the slot's filling, even over an older value
        _audit("slot-filled", cid, protocol=prov.get("protocol") or "secret", pickup=True)
    return _pickup_answer(200, ok=True, id=cid, state="filled",
                          label=prov.get("title_he") or prov.get("title") or cid)


PICKUP_PAGE = ""


def _pickup_page(said):
    """pickup.html with the office's palette: the token block of this app's own screen (ui.html), so the page names
    no colour of its own (G27/G82) and never drifts from the screen."""
    global PICKUP_PAGE
    if not PICKUP_PAGE:
        try:
            raw = open(os.path.join(ROOT, "pickup.html"), encoding="utf-8").read()
        except OSError:
            raw = "<!doctype html><meta charset=utf-8><title>סודות</title><p>/*STATE*/</p>"
        m = re.search(r"/\* @bina-theme-tokens:start \*/.*?/\* @bina-theme-tokens:end \*/", PAGE, re.S)
        PICKUP_PAGE = raw.replace("/*TOKENS*/", m.group(0) if m else "")
    # a row's title is a caller's words: inside the page's script it can never close the tag or open another
    state = json.dumps(said, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return PICKUP_PAGE.replace("/*STATE*/", state)


@app.post("/api/set/<cid>")
def api_set(cid):
    """View/change: store a user override in the encrypted DB (wins over .env). Optional {field}
    targets a companion (stored at <cid>:<KEY>); default = the primary value (at <cid>)."""
    b = request.get_json(force=True) or {}
    v, field = b.get("value"), b.get("field")
    if v is None or v == "":
        return jsonify(error="value required"), 400
    copy_of = str(b.get("copy_of") or "")
    if copy_of:                             # a linked office's copy of this row (DGO-1330, C21): its own rules
        refused = _refuse_relayed("row-copy", cid)
        if refused:
            return refused
        if field or not isinstance(v, str) or not _OFFICE_ID.fullmatch(copy_of):
            return jsonify(error="a row copy is the row's primary value, given by an office id", id=cid), 400
    with _vault_lock:                       # read -> write -> audit as one step (a slot's password is not lost)
        store = vault_read()
        if copy_of:
            return _set_copy(store, cid, v, copy_of)
        # A custom row (a login card, a declared slot) is held to its own declaration exactly as a catalog row is:
        # its PRIMARY field is stored at <cid>, where every reader looks — the screen saves every field by name, and
        # a custom row's primary went to <cid>:<KEY>, where nothing reads it — its fixed address is not edited (a
        # slot's, v04b-302), and a value revealed only to named services answers none of its characters.
        prov = catalog().get(cid) or custom_catalog(store).get(cid) or {}
        if field and field in _fixed(prov):
            # a value the provider FIXES (the address a login is for, DGO-1825) is not the operator's to change
            return jsonify(error=f"{field} is fixed by its provider", id=cid, field=field), 400
        key = _field_store_key(cid, prov, field)
        kind = prov.get("kind")                                          # a custom row has a kind too
        was_filled = _slot_filled(cid, prov, store) if prov.get("slot") else None
        if kind == "totp" and key == cid:
            # Validated on WRITE and stored in ONE canonical form (an otpauth:// URI carrying digits /
            # period / algorithm), so a login never meets a mistyped secret and an authenticator can
            # import the value back. The refusal names the fault and the field, never the value.
            try:
                v = totp.canonical(v, digits=b.get("digits"), period=b.get("period"), algorithm=b.get("algorithm"))
            except ValueError as e:
                return jsonify(error=f"not a usable TOTP secret: {e}", id=cid, field=prov.get("env")), 400
        store[key] = v
        if key == cid:
            (store.get(_COPIES) or {}).pop(cid, None)   # a value saved here is this office's own, never a copy
        vault_write(store)
        _audit("edit", cid, **({"field": field} if field else {}))
        if was_filled is False and _slot_filled(cid, prov, store):
            _audit("slot-filled", cid, protocol=prov.get("protocol"))   # the agent that declared it waits on this
    return jsonify(ok=True, id=cid, field=field, source="db",
                   masked="•••" if _reveal_to(prov) and (_field_is_secret(field) if field else _primary_is_secret(prov))
                   else mask(v))


@app.delete("/api/set/<cid>")
def api_clear(cid):
    """Clear an override -> the field reverts to its live .env default. Optional {field}."""
    body = request.get_json(silent=True) or {}
    field = body.get("field")
    copy_of = str(body.get("copy_of") or "")
    if copy_of:
        # a linked office's pull removes ITS copy, and only that: never a value of this office's own (links.forget)
        refused = _refuse_relayed("row-copy-clear", cid)
        if refused:
            return refused
        with _vault_lock:
            store = vault_read()
            if field or _copy_of(store, cid) != copy_of:
                return jsonify(ok=True, id=cid, dropped=False)
            store.pop(cid, None)
            store[_COPIES].pop(cid, None)
            vault_write(store)
            _audit("clear", cid, copy_of=copy_of)
        return jsonify(ok=True, id=cid, dropped=True, reverted_to="env")
    # the operator alone, inside this container (`docker exec … python`: loopback), removes a slot for good
    operator_removes = body.get("remove") is True and broker.caller().get("method") == "loopback"
    with _vault_lock:
        store = vault_read()
        prov = catalog().get(cid) or custom_catalog(store).get(cid) or {}  # a custom row's primary is at <cid> too
        store.pop(_field_store_key(cid, prov, field), None)
        if not field:
            (store.get(_COPIES) or {}).pop(cid, None)   # the value went, and with it whose copy it was
        emptied = False
        if not field and prov.get("slot") and not operator_removes:
            # A SLOT is EMPTIED, never removed here: its values go (the next sign-in answers that nothing is set), its
            # rules stay. Removed, its id could be made again by /api/add or a card as a row with no rules, and the
            # person filling the slot's link would then type into a row any caller reads (the second reader's
            # re-check). Removing a slot for good is the operator's, inside this container.
            for k in [k for k in store if k.startswith(cid + ":")]:
                del store[k]
            emptied = True
        elif not field and cid in (store.get("__custom__") or {}):
            # the ROW goes, and everything that was its — a field left behind came back as the value of the next row
            # made under the same id. Not for an entry under a CATALOG id: those fields are the catalog row's own.
            del store["__custom__"][cid]
            if cid not in catalog():
                for k in [k for k in store if k.startswith(cid + ":")]:
                    del store[k]
            (store.get("__prefs__") or {}).pop(cid, None)
        vault_write(store)
    _flow("clear", cid, **({"field": field} if field else {}), **({"emptied": True} if emptied else {}))
    if emptied:
        return jsonify(ok=True, id=cid, field=None, emptied=True, reverted_to="waiting")
    return jsonify(ok=True, id=cid, field=field, reverted_to="env")


# ── a ROW COPY: a catalog row's value another office gave this one (DGO-1330, C21) ──
# A linked office's dgo-extend keeps a row its holder names for it (`DGO_SERVE_SECRETS=<office>=row:<id>`) through the
# row's own route, /api/set with `copy_of`, as it keeps an instance copy: the value is the row's like any value saved
# here (it wins over .env), and `_COPIES` says whose it is. A value this office set itself (a person, a mint) is never
# replaced by a copy, a copy is removed only by the office it came from, and a person who saves the row makes it own.
_COPIES = "__copies__"
_OFFICE_ID = re.compile(r"[a-z0-9][a-z0-9_.\-]{0,62}")


def _copy_of(store, cid):
    """The office whose copy this vault's value of `cid` is, or "" when the value is this office's own (or absent)."""
    mark = (store.get(_COPIES) or {}).get(cid)
    return str(mark.get("office") or "") if isinstance(mark, dict) and cid in store else ""


def _set_copy(store, cid, v, office):
    """/api/set's copy branch, under the vault's lock: the row's value becomes `office`'s copy — only a catalog row
    with an env of its own that may be revealed (no totp, no `reveal_to`, not the link plane's own token), and only
    where this vault holds no value of its own for it."""
    prov = catalog().get(cid)
    if not prov or not prov.get("env") or prov.get("kind") == "totp" or _reveal_to(prov) or cid.startswith("dgo-link"):
        return jsonify(error=f"{cid} is not a catalog row this office keeps a copy of", id=cid), 404
    if cid in store and _copy_of(store, cid) != office:
        return jsonify(error=f"{cid} here is this office's own value (or another office's copy) — kept as it is",
                       id=cid, code="not_a_copy"), 409
    changed = store.get(cid) != v
    if changed:
        store[cid] = v
        store.setdefault(_COPIES, {})[cid] = {"office": office, "at": int(time.time())}
        if cid in store.get("__minted__", []):
            store["__minted__"] = [m for m in store["__minted__"] if m != cid]
        vault_write(store)
        _audit("edit", cid, copy_of=office)
    return jsonify(ok=True, id=cid, source="db", copy_of=office, changed=changed)


@app.get("/api/copies")
def api_copies():
    """The catalog rows whose value here is a copy another office gave: id, office, env and its rotate_warn — never a
    value. What a linked office's pull sweeps (a copy no longer given goes), and what `dgo secrets take` reads before
    it writes a copy into .env (scripts/env-secrets.py)."""
    store, cat = vault_read(), catalog()
    out = []
    for cid, mark in sorted((store.get(_COPIES) or {}).items()):
        office = _copy_of(store, cid)
        if office:
            prov = cat.get(cid) or {}
            out.append({"id": cid, "office": office, "env": prov.get("env"), "at": mark.get("at"),
                        **({"rotate_warn": prov["rotate_warn"]} if prov.get("rotate_warn") else {})})
    return jsonify(copies=out)


#: (fullmatch: `$` alone lets a trailing newline through; 255 holds the bridge's `browser-login-<host>-kept-<14>-n`)
_CUSTOM_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,254}")


@app.post("/api/add")
def api_add():
    """Add a brand-new secret not in the git catalog (stored + registered as Custom)."""
    b = request.get_json(force=True) or {}
    cid, v = b.get("id"), b.get("value")
    if not cid or not v:
        return jsonify(error="id and value required"), 400
    if not _CUSTOM_ID.fullmatch(str(cid)):
        # an id is a path segment (/api/set/<id>) and the screen puts it inside its own script (`revealField('<id>')`):
        # a quote or a space in one was script on the Secrets screen (the second reader of landing 2), as an
        # instance id is held to its alphabet (_ID_CHARS)
        return jsonify(error="מזהה: אותיות לטיניות, ספרות ו- . _ : - בלבד (למשל my-service-token)", id=None), 400
    if b.get("kind") == "totp":
        try:
            v = totp.canonical(v)                         # same rule as /api/set: validated, canonical
        except ValueError as e:
            return jsonify(error=f"not a usable TOTP secret: {e}", id=cid), 400
    with _vault_lock:
        store = vault_read()
        if ((store.get("__custom__") or {}).get(cid) or {}).get("slot"):
            # A SLOT's rules (its readers, its fixed address) are its row's declaration: rewriting the row here would
            # drop them, and the person would then fill a slot any caller can read or point elsewhere (v04b-302, the
            # second reader). A slot is filled in the screen and removed by a person; it is not re-made here.
            return jsonify(error=f"{cid} is a slot in «סודות» — it is filled in the screen, not made again here",
                           id=cid), 409
        _add_custom(store, cid, v, b)
        vault_write(store)
    _flow("add", cid)
    return jsonify(ok=True, id=cid, source="db", masked=mask(v))


def _add_custom(store, cid, v, b):
    store[cid] = v
    store.setdefault("__custom__", {})[cid] = {"title": b.get("title", cid), "title_he": b.get("title_he") or None,
                                               "kind": b.get("kind", "text-secret"),
                                               "pillar": b.get("pillar") or None,
                                               # A custom secret can be MULTI-FIELD, exactly like a
                                               # catalog one: `env` names the primary field and
                                               # `envs_extra` the companions, so the screen renders
                                               # labelled inputs (שם משתמש / סיסמה / כתובת) and edits
                                               # them through the same /api/set route. Without this a
                                               # secret a human (or a bridge) creates at runtime could
                                               # only ever hold ONE value, which is why site logins —
                                               # a URL, a username and a password — had nowhere to live
                                               # that the owner could see or fix.
                                               "env": b.get("env") or None,
                                               "envs_extra": list(b.get("envs_extra") or []),
                                               "wizard": b.get("wizard") or "",
                                               "consumers": b.get("consumers", [])}


@app.post("/api/regenerate/<cid>")
def api_regenerate(cid):
    """Rotate an auto-mintable secret to a fresh strong value (stored in the DB)."""
    prov = catalog().get(cid)
    if not prov or "automint" not in prov:
        return jsonify(error="not an auto-mintable connection"), 400
    with _vault_lock:                       # a whole-vault rewrite (see _vault_lock)
        store = vault_read()
        store[cid] = generate(prov["automint"])
        store.setdefault("__minted__", [])
        if cid not in store["__minted__"]:
            store["__minted__"] = sorted(set(store["__minted__"] + [cid]))
        vault_write(store)
    _audit("rotate", cid)
    impact = prov.get("impact") or prov.get("consumers", [])
    return jsonify(ok=True, id=cid, source="minted", masked=mask(store[cid]),
                   impact=impact, rotate_warn=prov.get("rotate_warn"))


@app.get("/api/export-all")
def api_export_all():
    """Resolve EVERY catalog secret to its env KEY=value (through DB override / mint / .env / derived).
    ?format=env returns a dotenv body — the connections-sourced secret set that services run off.

    LOOPBACK ONLY (broker.guard_export_all): this route is the documented kill chain's final step,
    and no service needs it — a service needs ITS OWN declared connections, which is what
    /api/broker/lease grants. `cli.py` runs inside this container, so the operator path is intact."""
    try:
        ident = broker.guard_export_all()
    except broker.Refusal as e:
        broker.audit("export-all", "refuse", broker.caller(), reason=e.reason)
        return jsonify(error=e.reason, decision="refuse", mode=broker.MODE), e.status
    broker.audit("export-all", "allow", ident)
    cat, store = catalog(), vault_read()
    mint_pass(cat, store)
    out = {}
    for cid, prov in cat.items():
        env_key = prov.get("env")
        if not env_key or prov.get("kind") == "totp":     # a totp secret is minted, never exported
            continue
        _, val = resolve(cid, prov, store)
        if val and not str(val).startswith("derived:"):
            out[env_key] = val
    if request.args.get("format") == "env":
        return Response("".join(f"{k}={v}\n" for k, v in sorted(out.items())), mimetype="text/plain")
    return jsonify(count=len(out), keys=sorted(out.keys()))


def _slot_claims(service, store=None):
    """The declared SLOTS whose readers include `service` (`reveal_to`, fixed at declaration from the apps' own
    `slot:<protocol>` declarations, v04b-305) — the slot's half of "a service is granted what is declared for it": a
    slot is declared at runtime, by an agent, so it is in no app.json, and the request that declared it named no reader."""
    store = store if store is not None else vault_read()
    return [{"id": cid, "required": False, "slot": True}
            for cid, meta in sorted((store.get("__custom__") or {}).items())
            if isinstance(meta, dict) and meta.get("slot") and service in (meta.get("reveal_to") or [])]


def declared_for(service):
    """What a service may be granted: its own app.json `connections[]`, and a slot that names it (v04b-305) — only when
    THIS request names that slot and only to a caller the slot may be revealed to. So a lease that names nothing, a
    token (it names one `connection`, never `connections`) and an unverified caller are refused the slot by name, in the
    grant log, instead of being logged as granted while nothing was handed out (the second reader of landing 2)."""
    named = set(_named_in_request())
    claims = [c for c in _slot_claims(service) if c["id"] in named] if named else []   # nothing named: no vault read
    if claims:
        custom, ident = custom_catalog(vault_read()), broker.caller()
        claims = [c for c in claims if _may_have(custom.get(c["id"]) or {"reveal_to": ["(no reader)"]}, ident, request)]
    return list(service_requires(service)) + claims


def _named_in_request():
    """The ids this request NAMED (`connections:[…]` of a lease) — a slot is handed out only when it is named, never
    in a whole-service answer (a boot injector's, a lease that names nothing): a slot's password is leased at the
    moment of typing, for that sign-in, and never sits in a container's environment."""
    try:
        if request.path != "/api/broker/lease":     # only a LEASE names slots: a token's body never does
            return []
        body = request.get_json(silent=True)
    except RuntimeError:                    # outside a request (a direct call): nothing was named
        return []
    named = body.get("connections") if isinstance(body, dict) else None   # a list or a string body names nothing
    return [str(c) for c in named] if isinstance(named, list) else []


def export_env(service, only=None, caller=None, req=None, named=None):
    """{ENV_KEY: value} for the connections `service` declares — the resolve chain, narrowed.

    `only` is the broker's authorization result: the subset of the service's declared connections
    this particular call may have. Passing None means "everything it declares", which is what the
    boot-time injector asks for. Nothing outside the declaration can be produced here even when
    `only` names it, because the loop iterates the MANIFEST, not the request — and a declared slot
    (v04b-305) only when the request `named` it."""
    cat, store = catalog(), vault_read()
    custom = custom_catalog(store)
    out, used = {}, []
    rows = list(service_requires(service)) + [c for c in _slot_claims(service, store) if c["id"] in set(named or [])]
    for r in rows:
        if only is not None and r["id"] not in only:
            continue
        prov = cat.get(r["id"]) or (custom.get(r["id"]) if r.get("slot") else None)
        if not prov or prov.get("kind") == "totp":
            continue        # a totp secret never leaves the plane — GET /api/totp/<id> mints the code
        if not _may_have(prov, caller, req):
            continue        # a `reveal_to` secret goes only to a verified caller it names (DGO-1825), by every path
        prod = {}                                   # what this ONE connection produces (env -> value)
        _, val = ("db", store.get(r["id"])) if r.get("slot") else resolve(r["id"], prov, store)
        if val and prov.get("env"):
            prod[prov["env"]] = val
        # companion keys (e.g. LOCALMAIL_PW, GMAIL_IMAP_USER): DB override "<id>:<KEY>" wins, else .env
        for k in prov.get("envs_extra", []) or []:
            # a value the provider fixes is that value in a lease too (DGO-1825: one truth for a login's address);
            # a slot's values are the person's alone — never a same-named variable of this container's .env
            v = _fixed(prov).get(k) or store.get(f"{r['id']}:{k}") or (None if r.get("slot") else os.environ.get(k))
            if v:
                prod[k] = v
        out.update(prod)
        if r.get("slot") and prov.get("env") in prod:      # a USE is its password handed out, not its fixed address
            used.append(r["id"])
        # per-consumer aliases: a service that reads a DIFFERENT env name for the same secret
        # declares `as: {CANONICAL_ENV: SERVICE_ENV}` in its manifest, and we also emit it there.
        for src, tgt in (r.get("as") or {}).items():
            if src in prod:
                out[tgt] = prod[src]
    if used:
        _slots_used(used, service)
    return out


def _slots_used(ids, service):
    """The person sees every use of a slot (v04b-308): when, and by which service, it was last handed out — on its row
    («שימש את <service>, <time>») and as `slot.used` on the flow. Never a value; the grant log keeps every lease too."""
    now = int(time.time())
    with _vault_lock:
        store = vault_read()
        for cid in ids:
            meta = (store.get("__custom__") or {}).get(cid) or {}
            if meta.get("slot"):
                meta["slot"] = {**meta["slot"], "last_used": now, "last_used_by": str(service)[:64]}
        vault_write(store)
    for cid in ids:
        _audit("slot-used", cid)


@app.get("/api/export/<service>")
def api_export(service):
    """INJECTOR (legacy route): resolve every connection a service requires into KEY=value pairs.

    Kept for backward compatibility — an unmigrated consumer still boots against it — but it is now
    behind the SAME policy as the broker: the caller is identified from the docker socket, and a
    caller that is provably a different service is refused whatever it puts in the URL. Prefer
    POST /api/broker/lease, which also records a lease id and per-connection grants."""
    try:
        ident, service = broker.guard_export(service, service_requires)
    except broker.Refusal as e:
        broker.audit("export", "refuse", broker.caller(), service_requested=service, reason=e.reason)
        return jsonify(error=e.reason, decision="refuse", mode=broker.MODE), e.status
    out = export_env(service, caller=ident, req=request)
    broker.audit("export", "allow", ident, service_requested=service,
                 connections=[r["id"] for r in service_requires(service)],
                 unidentified=not ident.get("ok"))
    if request.args.get("format") == "env":
        body = "\n".join(f"{k}={v}" for k, v in out.items()) + "\n"
        return Response(body, mimetype="text/plain")
    return jsonify(service=service, env={k: mask(v) for k, v in out.items()}, count=len(out))


@app.get("/api/manifest")
def api_manifest():
    return jsonify(manifest=manifest())


# ── WhatsApp QR: surface the bot's pairing QR + state INSIDE the credential plane ──
@app.get("/api/qr/<cid>")
def api_qr_state(cid):
    """Live pairing state for a qr-session connection (default: the WhatsApp bot)."""
    prov = catalog().get(cid)
    if not prov or prov.get("kind") != "qr-session":
        return jsonify(error="not a qr-session connection"), 404
    wa = _wa_state()
    return jsonify(id=cid, **wa, qr_png=f"/api/qr/{cid}/png" if wa["has_qr"] else None)


@app.get("/api/qr/<cid>/png")
def api_qr_png(cid):
    """Proxy the bot's QR PNG so the console renders it without touching the bot directly."""
    prov = catalog().get(cid)
    if not prov or prov.get("kind") != "qr-session":
        return jsonify(error="not a qr-session connection"), 404
    st, ct, body = _wa_request("/api/bot/qr")
    if st == 200 and body:
        return Response(body, mimetype=ct or "image/png")
    return jsonify(error="qr unavailable", detail="bot offline or already paired"), 404


@app.post("/api/disconnect/<cid>")
def api_disconnect(cid):
    """Unified disconnect: oauth-grant -> drop token; qr-session -> log the bot out; else clear override.
    The connection reverts to unset/needs_action so it can be re-connected cleanly."""
    prov = catalog().get(cid)
    if not prov:
        return jsonify(error="unknown connection"), 404
    kind = prov.get("kind")
    if kind == "qr-session":
        st, _, _ = _wa_request("/api/bot/disconnect", method="POST")
        return jsonify(ok=st in (200, 204), id=cid, action="whatsapp-logout", bot_status=st)
    with _vault_lock:                       # a whole-vault rewrite (see _vault_lock)
        store = vault_read()
        store.pop(cid, None)                   # oauth token or user override both live under cid
        vault_write(store)
    _flow("disconnect", cid)
    return jsonify(ok=True, id=cid, action=("revoke-grant" if kind == "oauth-grant" else "clear-override"),
                   reverted_to="needs_action" if kind == "oauth-grant" else "env")


# ── feature enable/disable: a per-service flag the console reflects (grey out a module) ──
@app.get("/api/features")
def api_features():
    disabled = set(vault_read().get("__disabled__", []))
    services = sorted({s["service"] for f in glob.glob(os.path.join(ROOT, "manifests", "*.yaml"))
                       for s in (yaml.safe_load(open(f)) or [])})
    return jsonify(features=[{"service": s, "enabled": s not in disabled} for s in services])


@app.post("/api/features/<service>")
def api_feature_toggle(service):
    enabled = bool((request.get_json(force=True) or {}).get("enabled", True))
    with _vault_lock:                       # a whole-vault rewrite (see _vault_lock)
        store = vault_read()
        dis = set(store.get("__disabled__", []))
        dis.discard(service) if enabled else dis.add(service)
        store["__disabled__"] = sorted(dis)
        vault_write(store)
    return jsonify(ok=True, service=service, enabled=enabled)


# ── connection INSTANCES: many accounts per protocol ──
# The provider model above is strictly one id -> one env var, which cannot express "a second Drive
# account": there is nowhere to put the second value. Instances are the parallel concept the platform
# services (drive :8975, mail :8970) consume — id-keyed records under the vault's `instances` key,
# each holding its own live secret. Purely additive: providers/.env/injection are untouched.
_INSTANCES = "instances"
_PROTO_CHARS = set(string.ascii_lowercase + string.digits + "_")
# An instance id is a URL path segment too (`/api/instances/<iid>`), and a caller-proposed one
# (see create_instance) may carry `-` and `.` on top of the protocol's alphabet.
_ID_CHARS = set(string.ascii_lowercase + string.digits + "_.-")

# The vault is a whole-file read-modify-write (vault_read -> mutate -> vault_write): the write itself
# is atomic (tmp + os.replace) but the READ->WRITE window is not, so two concurrent mutations both
# start from the same store and the loser's change vanishes. This lock closes that window for the
# secret-update path, which is the one that races in practice: drive and mail can renew the same
# Google token at the same moment. Flask serves this app in ONE process (app.run, threaded), so a
# process-local lock is sufficient here — it would NOT be under multiple workers, and it does not
# guard the other writers (create/delete/features), which stay as they were.
# REENTRANT since v04b-302 (DGO-2413): `_audit` takes it too — every reveal rewrites the whole vault for its audit
# line, and from outside the lock that rewrite could put back a store without a password a person had just typed
# into a slot (/api/set, the second reader) — and a locked writer that calls `_audit` must not deadlock on itself.
_vault_lock = threading.RLock()


def _rekey_at_start():
    """A key replacement finishes itself (hos-002): while CONNECTIONS_ROOT_KEY_OLD is set, the server
    re-encrypts the vault under the new key once, before it serves; then the old key can be dropped from .env.
    A vault no key opens is left as it is and said (every route answers 503 with the reason)."""
    if not (os.environ.get("CONNECTIONS_ROOT_KEY_OLD") or "").strip() or not os.path.exists(VAULT_PATH):
        return
    try:
        n = rekey()
        print(f"[connections] the vault is re-encrypted under CONNECTIONS_ROOT_KEY ({n} entries); "
              f"CONNECTIONS_ROOT_KEY_OLD can now be removed from .env", flush=True)
    except VaultUnreadable as e:
        print(f"[connections] ERROR: {e}", flush=True)


_rekey_at_start()


def _instances(store):
    return store.get(_INSTANCES) or {}


def _secret_stamp(rec):
    """When an instance's secret changed, as a holder compares it: strictly later than the record's last one (a float,
    never a whole second), so two writes in one second — or a row deleted and made again — still move it. A holder
    that read between two writes of one second would otherwise keep the first secret for good (DGO-3549's reader)."""
    prev = (rec or {}).get("updated_at") or (rec or {}).get("created_at") or 0
    try:
        prev = float(prev)
    except (TypeError, ValueError):
        prev = 0.0
    return max(time.time(), prev + 1e-6)


def _instance_public(iid, rec):
    """The Instance shape — deliberately built field-by-field rather than by popping `secret` off the
    record, so a future field added to the record can never leak through the list endpoint.

    `updated_at` is when its secret last changed (every write of an instance's secret stamps it; one never
    written since its creation answers `created_at`): the change signal a service holding the secret asks
    for instead of reading the secret again on a timer — a list read is no grant (DGO-3549, stbl-306)."""
    return {"id": iid, "protocol": rec.get("protocol"), "label": rec.get("label"),
            "account_hint": rec.get("account_hint"), "status": rec.get("status", "ok"),
            "created_at": rec.get("created_at"), "updated_at": rec.get("updated_at") or rec.get("created_at")}


def _protocol_match(protocol, pattern):
    """Trailing-* glob only (drive_*): callers filter by capability, not by arbitrary expression."""
    if not pattern or pattern == "*":
        return True
    if pattern.endswith("*"):
        return (protocol or "").startswith(pattern[:-1])
    return protocol == pattern


def create_instance(protocol, label, secret, account_hint=None, status="ok", iid=None):
    """Mint an instance and vault its secret. Shared by the API and the OAuth broker so a
    browser-consented account and a hand-entered one are the same kind of thing afterwards.

    `iid` lets the CALLER name the instance. That is not a convenience: a platform service's own
    built-in engine has a canonical id (`<protocol>-local`) — the name the whole estate already uses
    for "the thing this deployment runs by itself" — and a row addressed by a freshly minted hex id
    moves on every restart, so every stale copy reads as an ordinary, deletable account. The caller
    proposes the id; this plane is free to refuse it, and does when it is taken or malformed.
    """
    with _vault_lock:                       # a whole-vault rewrite (see _vault_lock)
        store = vault_read()
        if iid:
            if set(str(iid)) - _ID_CHARS:
                raise ValueError("instance id must be lowercase [a-z0-9_.-]")
            if iid in _instances(store):
                raise ValueError(f"instance {iid} already exists")
        else:
            iid = f"{protocol}-{secrets.token_hex(4)}"
        store.setdefault(_INSTANCES, {})[iid] = {
            "protocol": protocol, "label": label or protocol, "account_hint": account_hint,
            "status": status, "created_at": int(time.time()), "updated_at": _secret_stamp(None), "secret": secret or {}}
        vault_write(store)
    _audit("instance-create", iid, protocol=protocol)
    return iid


@app.get("/api/instances")
def api_instances():
    """List instances, optionally filtered by protocol glob (?protocol=drive_*). Never returns secrets."""
    pattern = request.args.get("protocol")
    return jsonify(instances=[_instance_public(i, r)
                              for i, r in sorted(_instances(vault_read()).items())
                              if _protocol_match(r.get("protocol"), pattern)])


@app.post("/api/instances")
def api_instance_add():
    """Add an account for a protocol: {protocol,label,secret{},account_hint?,id?}.

    `id` is optional and, when given, is the caller's proposed instance name (see create_instance) —
    a platform service declaring its own built-in engine as `<protocol>-local`. Everything else about
    the call is unchanged, and an id it may not have (taken, or not id-shaped) is a 409/400 naming
    which, never a silent mint of a different one.
    """
    b = request.get_json(force=True, silent=True) or {}
    protocol, secret = b.get("protocol"), b.get("secret")
    if not protocol or not isinstance(secret, dict) or not secret:
        return jsonify(error="protocol and a non-empty secret{} are required"), 400
    # the protocol is half the instance id, and the id is a URL path segment — keep it inert
    if set(str(protocol)) - _PROTO_CHARS:
        return jsonify(error="protocol must be lowercase [a-z0-9_]"), 400
    refused = secret_readonly_refusal(protocol, secret)     # an account added by hand is held to it too (EXU-24)
    if refused:
        return jsonify(error=refused), 409
    try:
        return jsonify(id=create_instance(protocol, b.get("label"), secret, b.get("account_hint"),
                                          iid=b.get("id")))
    except ValueError as e:
        return jsonify(error=str(e), requested_id=b.get("id")), 409


@app.patch("/api/instances/<iid>")
def api_instance_rename(iid):
    """Rename an instance: {label}. The ONLY field a caller may move here — the protocol, account_hint and
    secret are the instance's identity and credential (they have their own routes, or none).

    Why it exists: the label is how the account is shown in «קבצים» and «מייל», and an engine's declared
    names follow the office's language (DGO-3868) — an English office's drives read «DGO folder», not the
    Hebrew name the row was made with. A rename leaves the credential alone and never re-mints: the key,
    the id and every reference to them stay what they were."""
    refused = _refuse_relayed("instance-rename", iid)
    if refused:
        return refused
    b = request.get_json(force=True, silent=True) or {}
    label = str(b.get("label") or "").strip()
    if not label or len(label) > 200:
        return jsonify(error="a non-empty label (up to 200 chars) is required"), 400
    with _vault_lock:
        store = vault_read()
        rec = _instances(store).get(iid)
        if not rec:
            return jsonify(error="unknown instance"), 404
        old = rec.get("label")
        if old == label:
            return jsonify(ok=True, label=label, changed=False)
        rec["label"] = label
        rec["updated_at"] = _secret_stamp(rec)
        vault_write(store)
        _audit("instance-rename", iid, protocol=rec.get("protocol"), label=label)
    return jsonify(ok=True, label=label, changed=True)


@app.delete("/api/instances/<iid>")
def api_instance_del(iid):
    with _vault_lock:                       # a whole-vault rewrite (see _vault_lock)
        store = vault_read()
        if iid not in _instances(store):
            return jsonify(error="unknown instance"), 404
        del store[_INSTANCES][iid]
        vault_write(store)
    _audit("instance-delete", iid)
    return jsonify(ok=True)


#: Headers only a RELAYED request carries: one that came through the edge (traefik), the console's app proxy
#: or another office's link door. An instance's secret is for this office's own services, which call
#: `connections:8990` directly and send none of them; a relayed caller is a browser or another office, and
#: before this gate a linked office (mapped to akadmin) read and wrote every secret in the vault (hos-001,
#: context/private/docs/dgo-herd-os.md §3).
_RELAYED_BY = ("X-Forwarded-For", "X-Forwarded-Host", "X-Real-Ip", "X-authentik-username",
               "X-DGO-Office", "X-Dgo-Identity", "X-DGO-From")


def _relayed() -> str:
    """The first relay header on this request, or "" for a direct in-network call."""
    return next((h for h in _RELAYED_BY if request.headers.get(h)), "")


def _refuse_relayed(action, iid):
    """A 403 for a relayed request to an instance's secret, in the grant log; None when the call is direct."""
    via = _relayed()
    if not via:
        return None
    why = f"an instance's secret is for this office's own services, not a request relayed through {via}"
    broker.audit(action, "refuse", broker.caller(), instance=iid, reason=why)
    return jsonify(error=why, decision="refuse"), 403


@app.get("/api/instances/<iid>/secret")
def api_instance_secret(iid):
    """Service-only, in-network: platform services fetch the live secret here at op time, so
    credentials live in exactly one place.

    Deliberately kept OUT of the vault's `_audit` trail (it fires on every drive op and would drown
    the reveal/edit history), but it IS written to the broker grant log with the caller's identity —
    a secret leaving the plane with no record of who took it is exactly what the grant log exists to
    end. ⚠ Not yet POLICY-gated: connection instances are per-account OAuth grants with no manifest
    declaration to check against, and `drive` reads them live today. See README residual risks.
    Refused when RELAYED (`_relayed`): only a direct in-network call reads it."""
    refused = _refuse_relayed("instance-secret", iid)
    if refused:
        return refused
    rec = _instances(vault_read()).get(iid)
    if not rec:
        return jsonify(error="unknown instance"), 404
    # a grant wider than this office's read-only declaration (one from before it) is never handed out (EXU-24)
    refused = secret_readonly_refusal(rec.get("protocol"), rec.get("secret") or {})
    if refused:
        broker.audit("instance-secret", "refuse", broker.caller(), instance=iid,
                     protocol=rec.get("protocol"), gated=False, reason="read-only")
        return jsonify(error=refused + " — יש לחבר את החשבון מחדש, לקריאה בלבד", read_only=True), 409
    broker.audit("instance-secret", "allow", broker.caller(), instance=iid,
                 protocol=rec.get("protocol"), gated=False)
    return jsonify(protocol=rec.get("protocol"), secret=rec.get("secret") or {})


#: Who may read an agent's action token here. One service always: the link plane hands it to the offices this
#: office serves its agent to (DGO-32, DGO-1127). Anything else asks the agent with its own token — or is one
#: of the readers the compiler declares for that agent (agent_readers, below).
AGENT_TOKEN_READERS = {"dgo-extend"}
_SERVICE_NAME = re.compile(r"^[a-z0-9][a-z0-9_.\-]{0,63}$")


def agent_readers(agent):
    """The services the COMPILER says may read `agent`'s token (DGO-1152): registry/agent-token-readers.json,
    {agent service: [reader services]}, derived from the manifests — the services of an app that `use`s a
    capability the agent's app is the one provider of (newsflow uses `browser`: browser42-task-runner's token).
    Never authored here, never widened by a request: a file that is missing or not that shape grants nothing."""
    try:
        with open(os.path.join(GENERATED, "agent-token-readers.json"), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return set()
    readers = data.get(agent) if isinstance(data, dict) else None
    return {r for r in readers if isinstance(r, str) and r} if isinstance(readers, list) else set()


@app.get("/api/agent-token/<service>")
def api_agent_token(service):
    """An `agent.v1` provider's action token, read out of its container (identity.agent_token).

    Both factors in EVERY mode (container id AND address), or the operator on loopback: this token
    drives the office's agent, and "warn" serving an unidentified caller would hand that to anyone on
    the network. And THIS office's reader: the office network is shared by every office on one docker
    host, so a dgo-extend of another compose project is refused too. Each answer is in the grant log."""
    ident = broker.caller()
    project = identity.own_project()
    if not _SERVICE_NAME.match(service or ""):
        return jsonify(error="not a service name"), 400
    readers = AGENT_TOKEN_READERS | agent_readers(service)
    allowed = ident.get("method") == "loopback" or (
        ident.get("ok") and ident.get("method") == "container-id+ip"
        and ident.get("service") in readers
        and bool(project) and ident.get("project") == project)
    if not allowed:
        why = (f"only this office's {', '.join(sorted(AGENT_TOKEN_READERS))} or a reader the compiler names for "
               f"{service}, identified by container id and address, reads its token (caller: "
               f"{ident.get('service') or 'unidentified'}, {ident.get('method')}, project {ident.get('project') or '?'})")
        broker.audit("agent-token", "refuse", ident, agent=service, reason=why)
        return jsonify(error=why, decision="refuse"), 403
    token, why = identity.agent_token(service)
    if not token:
        broker.audit("agent-token", "miss", ident, agent=service, reason=why)
        return jsonify(error=why), 404
    broker.audit("agent-token", "allow", ident, agent=service)
    return jsonify(service=service, token=token)


@app.put("/api/instances/<iid>/secret")
def api_instance_secret_put(iid):
    """Service-only, in-network: persist a secret a service just rotated. {secret:{...}, replace?}.

    Why this exists: an OAuth access token is renewed by whichever service hits the wall first, and a
    renewal that lives only in that process's memory is lost on the next container restart — the
    account then breaks for no visible reason. Worse, if Google ever rotates the refresh_token, an
    unshared renewal strands every other consumer holding the dead one. The renewer writes back here
    so the vault stays the single copy everyone reads (§5).

    MERGE by default, because a Google refresh response carries ONLY access_token/expires_in: a blind
    overwrite would drop the refresh_token and silently downgrade a routine renewal into "reconnect
    the account". `replace:true` is the explicit escape hatch for a real re-consent, where the old
    grant's leftovers must NOT survive.

    Never returns the secret: this is the write half: reads have their own endpoint above. Audited
    (unlike the read) — a write is rare and rotation is exactly what the audit trail is for; the
    logged key NAMES tell an operator what moved, the values never leave. Refused when RELAYED.
    """
    refused = _refuse_relayed("instance-secret-put", iid)
    if refused:
        return refused
    b = request.get_json(force=True, silent=True) or {}
    secret, replace = b.get("secret"), bool(b.get("replace"))
    if not isinstance(secret, dict) or not secret:
        return jsonify(error="a non-empty secret{} is required"), 400
    with _vault_lock:                       # see _vault_lock — keep this block read->write only
        store = vault_read()
        rec = _instances(store).get(iid)
        if not rec:
            return jsonify(error="unknown instance"), 404
        # Assign the two fields rather than rec.update(the body): protocol/label/account_hint/
        # created_at are the instance's identity, and a token write must never be able to move them.
        stored = rec.get("secret") or {}
        merged = dict(secret) if replace else {**stored, **secret}
        # a renewal from an older, wider grant (an engine that still held it) never widens a read-only account back;
        # a write that brings ANOTHER refresh token is another grant, so it states its own scope — the record's
        # read-only one would only label it
        refused = secret_readonly_refusal(rec.get("protocol"), merged)
        if not refused and secret.get("refresh_token") and secret.get("refresh_token") != stored.get("refresh_token"):
            refused = secret_readonly_refusal(rec.get("protocol"), secret)
        if refused:
            _audit("instance-secret-refused", iid, protocol=rec.get("protocol"), keys=sorted(secret))   # store untouched
            return jsonify(error=refused, read_only=True), 409
        rec["secret"] = merged
        rec["updated_at"] = _secret_stamp(rec)
        vault_write(store)
        # Inside the lock: _audit is itself a read-modify-write of the whole store, so from out here
        # it would race the next request's write and could put back a store without this secret.
        _audit("instance-secret-update", iid, replace=replace, keys=sorted(secret))
    return jsonify(ok=True)


# ── OAuth broker: the WHOLE connect flow lives here (nothing on the consumer side) ──
def resolve_value(cid):
    cat, store = catalog(), vault_read()
    prov = cat.get(cid)
    if not prov:
        return None
    _, v = resolve(cid, prov, store)
    return v


def callback_base():
    # public callback the OAuth provider redirects back to (single redirect URI for all connections)
    return os.environ.get("CONNECTIONS_PUBLIC_URL", "https://connections.localhost").rstrip("/")


def authorize_url(prov, as_instance=False, state=None, redirect_uri=None, proto=None):
    o = prov["oauth"]
    client_id = resolve_value(o["client_ref"] + "-id") or resolve_value(o["client_ref"]) \
        or os.environ.get("N8N_GOOGLE_OAUTH_CLIENT_ID", "")
    # `state` is the only channel that survives the round-trip to the provider, so the as_instance
    # choice rides in it (the callback is a bare provider redirect — it carries nothing of ours).
    # A relayed consent (below) brings its own signed state and the relay's address. A protocol start
    # puts the PROTOCOL in it, so the callback mints that protocol's account only.
    params = {"client_id": client_id, "response_type": "code",
              "redirect_uri": redirect_uri or f"{callback_base()}/oauth/callback",
              "scope": " ".join(oauth_scopes(prov, proto)),
              "state": state or ((proto or prov["id"]) + ("|as_instance" if as_instance else ""))}
    params.update(o.get("extra", {}))
    if proto:
        # include_granted_scopes folds every scope this client was EVER granted by the account into the new
        # token: a read-only start would come back with full access after any earlier full grant
        params.pop("include_granted_scopes", None)
    from urllib.parse import urlencode
    return o["authorize_url"] + "?" + urlencode(params), client_id


@app.post("/api/vault/wipe")
def api_vault_wipe():
    """Reset the credential plane: DESTROY everything the vault holds — every user override, every
    OAuth grant/token, every connection INSTANCE, minted machine-secrets, custom connections, and
    the audit log — and fall the whole estate back to its .env defaults.

    This is the "leave no client secret on the host" button. The vault is the ONLY place a value
    that is not in .env can live (resolve() order is db-vault -> .env -> derived), so emptying it is
    exactly "delete all secrets except what .env provides". .env is never touched — it is the
    deployment's declared baseline, not a secret store.

    Destructive and irreversible (OAuth grants must be re-consented, instances re-created). Requires
    an explicit {"confirm": "wipe"} body so a stray call cannot nuke the estate. Leaves ONE fresh
    audit entry recording the wipe itself, so there is a trace of when the plane was reset without
    keeping any of the old material.
    """
    body = request.get_json(silent=True) or {}
    if body.get("confirm") != "wipe":
        return jsonify(ok=False, error="confirmation required",
                       hint='POST {"confirm":"wipe"} — this destroys every stored secret'), 400
    try:
        before = vault_read()
    except VaultUnreadable:
        # the one way back from a lost key: the unreadable file is set aside (never deleted — the key may yet
        # be found) and the plane starts from an empty vault, as this button promises
        aside = f"{VAULT_PATH}.unreadable-{int(time.time())}"
        os.replace(VAULT_PATH, aside)
        before = {}
    reserved = {"__audit__", "__minted__", "__custom__", "__prefs__", "instances"}
    counts = {
        "overrides": sum(1 for k in before if k not in reserved),
        "instances": len(before.get("instances") or {}),
        "minted": len(before.get("__minted__") or []),
        "custom": len(before.get("__custom__") or {}),
    }
    # Overwrite with a fresh store carrying only the wipe marker — no old key survives.
    vault_write({"__audit__": [{"t": int(time.time()), "event": "vault-wiped", "id": None,
                                "cleared": counts}]})
    return jsonify(ok=True, wiped=counts,
                   note="all stored secrets cleared; every connection now resolves from .env "
                        "(OAuth grants + instances must be re-created)")


@app.get("/oauth/<cid>/start")
def oauth_start(cid):
    """Begin consent IN connections. ?go=1 issues the real 302 to the provider.
    ?as_instance=1 makes the callback create connection instance(s) instead of injecting into n8n.
    <cid> is a provider or one of its platform protocols (a consent for that protocol alone); ?protocol= is the
    protocol the asking app serves, honoured where this office connects it read-only (_oauth_provider)."""
    prov, proto = _oauth_provider(cid, (request.args.get("protocol") or "").strip())
    if not prov:
        return jsonify(error="not an oauth connection"), 404
    as_instance = request.args.get("as_instance") == "1"

    def said(text, status):     # a browser sent here (?go=1, the console's «חבר») reads a page, never raw JSON
        if request.args.get("go") == "1":
            return Response(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                            f"<body dir={'ltr' if english.on() else 'rtl'} style='font-family:system-ui,sans-serif;max-width:36em;margin:2em auto;"
                            f"padding:0 1em;line-height:1.6'><p>{html.escape(english.words(text))}</p></body>",
                            status=status, mimetype="text/html")
        return jsonify(error=text), status
    if proto and not as_instance:
        # a protocol grant exists only to become that protocol's account — it is never injected into n8n
        return said(f"a consent for {proto} alone connects an account: start it with as_instance=1", 400)
    refused = readonly_refusal(prov, proto)
    if refused:
        return said(refused, 409)
    ret = (request.args.get("ret") or "").strip()
    if ret:
        # a RELAYED consent: an app of this office asks, and the browser comes back to that app (`ret`)
        if not as_instance:
            return jsonify(error="a relayed consent connects an account (as_instance=1) — nothing else comes back this way"), 400
        if len(ret) > 600 or not _ret_allowed(ret):
            return jsonify(error="ret must be an app's own return page (…/oauth/google/return) on this herd's names"), 400
        if not _state_key(prov):
            # no client secret on this office: said as the refusal it is, in the same plain words (DGO-1634) — and
            # told apart from no client at all, whose fix is another (a new client vs. its secret pasted here)
            _url, client_id = authorize_url(prov, as_instance)
            return _refusal_answer("no_secret" if _real_client(client_id) else "no_client",
                                   _relay_base() + "/oauth/relay", client_id)
        # Bound to the BROWSER that asked (DGO-1418): the app keeps a secret in that window's own storage and gives
        # here only its sha256. /oauth/relayed completes the consent only with the secret — so a consent link that
        # somebody else opens and approves comes back to a page that cannot finish it.
        bind = (request.args.get("bind") or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{64}", bind):
            return jsonify(error="a relayed consent is bound to the window that asked for it: bind=<sha256 hex of its secret>"), 400
        redirect = _relay_base() + "/oauth/relay"
        nonce = secrets.token_urlsafe(18)
        exp = int(time.time()) + _STATE_TTL
        with _STATES_LOCK:
            for k in [k for k, v in _OAUTH_STATES.items() if v["t"] < time.time()]:
                _OAUTH_STATES.pop(k, None)
            while len(_OAUTH_STATES) >= _STATES_MAX:          # a flood of starts cannot grow it without end
                _OAUTH_STATES.pop(next(iter(_OAUTH_STATES)))
            _OAUTH_STATES[nonce] = {"c": prov["id"], "p": proto or "", "r": ret, "t": exp, "b": bind}
        # the provider's id, never a protocol's, in `c` (open_state finds the provider by it); the protocol in `p`
        state = sign_state(prov, {"c": prov["id"], "p": proto or "", "i": 1 if as_instance else 0, "n": nonce,
                                  "r": ret, "u": redirect, "t": exp})
        url, client_id = authorize_url(prov, as_instance, state=state, redirect_uri=redirect, proto=proto)
        refused = _provider_refusal(url) if _real_client(client_id) else "no_client"
        if refused:
            return _refusal_answer(refused, redirect, client_id)
        return jsonify(id=cid, authorize_url=url, client_id_present=bool(client_id), redirect_uri=redirect,
                       relayed=True, as_instance=as_instance,
                       platform_protocols=[proto] if proto else _platform_protocols(prov),
                       read_only=bool(proto and proto in _readonly_protocols()))
    url, client_id = authorize_url(prov, as_instance, proto=proto)
    # The broker's own consent is asked FIRST too (DGO-1634). The console's «חיבור חשבון חדש» comes here, and it
    # opened Google's English error page in a new window — «פתח חלון הרשאות … לא ברור לי מה זה אומר» on Exampleu,
    # where the office's client was gone at Google. Its return address is this office's own callback, which Google
    # knows only when it was registered on the client, so a live client refuses it as redirect_uri_mismatch: said.
    refused = _provider_refusal(url) if _real_client(client_id) else "no_client"
    if refused:
        said, status = _refusal_answer(refused, f"{callback_base()}/oauth/callback", client_id)
        if request.args.get("go") == "1":       # a browser sent here: a page of the same words, never Google's
            d = said.get_json()
            return Response(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                            f"<body dir={'ltr' if english.on() else 'rtl'} style='font-family:system-ui,sans-serif;max-width:36em;margin:2em auto;"
                            f"padding:0 1em;line-height:1.6'><p>{html.escape(d['error'])}</p>"
                            f"<p><a href='{html.escape(_REFUSAL_HELP)}' target=_blank rel=noopener>"
                            f"{english.words('Google Cloud — מזהי התחברות')}</a></p></body>", status=status, mimetype="text/html")
        return said, status
    if request.args.get("go") == "1":
        return Response(status=302, headers={"Location": url})
    return jsonify(id=cid, authorize_url=url, client_id_present=bool(client_id),
                   redirect_uri=f"{callback_base()}/oauth/callback",
                   as_instance=as_instance, platform_protocols=[proto] if proto else _platform_protocols(prov),
                   read_only=bool(proto and proto in _readonly_protocols()),
                   note="the user is sent here BY connections and returns TO connections — n8n is never visited")


@app.get("/oauth/callback")
def oauth_callback():
    """Provider redirects here. Exchange code -> tokens, store in vault, inject into the consumer
    (default, unchanged) — or, with as_instance in `state`, create connection instance(s) instead."""
    code = request.args.get("code")
    cid, _, flag = (request.args.get("state") or "").partition("|")
    as_instance = flag == "as_instance"
    prov, proto = _oauth_provider(cid)      # this state is not signed: the declaration is checked again here
    if not code or not prov or (proto and not as_instance):
        return Response("<h3>connections: invalid oauth callback</h3>", mimetype="text/html", status=400)
    refused = readonly_refusal(prov, proto)
    if refused:
        return Response(f"<h3>connections: refused</h3><p>{html.escape(refused)}</p>", mimetype="text/html", status=409)
    tok, refused = _exchange(prov, code, f"{callback_base()}/oauth/callback")
    if refused:
        return Response(f"<h3>connections: token exchange {html.escape(refused)}</h3>", mimetype="text/html", status=502)
    refused = readonly_refusal(prov, proto, tok)
    if refused:
        return Response(f"<h3>connections: refused</h3><p>{html.escape(refused)}</p>", mimetype="text/html", status=409)
    if not proto:
        # the provider-wide grant is the provider's value; a protocol grant is narrower (one protocol, maybe
        # read-only) and would pass for the full grant there and in /oauth/<id>/reinject: its one home is its account
        with _vault_lock:                   # a whole-vault rewrite (see _vault_lock)
            store = vault_read(); store[prov["id"]] = json.dumps(tok); vault_write(store)   # grant now owned by connections
    if as_instance:
        made = instances_from_grant(prov, tok, [proto] if proto else None)
        if not made:
            return Response(f"<h3>connections: {cid} has no platform protocol</h3><p>the grant is vaulted, but "
                            f"the provider declares no platform_protocol(s) — nothing to create an instance of.</p>",
                            mimetype="text/html", status=400)
        return Response(f"<h3>connections: {cid} connected ✓</h3><p>tokens stored in the vault; created "
                        f"{len(made)} connection instance(s): {', '.join(made)}. You can close this tab.</p>",
                        mimetype="text/html")
    injected = inject_into_n8n(prov, tok)
    return Response(f"<h3>connections: {cid} connected ✓</h3><p>tokens stored in the vault; injected into "
                    f"{injected} n8n credential(s). You can close this tab.</p>", mimetype="text/html")


def _exchange(prov, code, redirect_uri):
    """(tokens, None) for a consent code, or (None, the refusal in words). The redirect_uri is the one
    the consent was ASKED with — Google refuses the code under any other."""
    o = prov["oauth"]
    client_id = resolve_value(o["client_ref"] + "-id") or os.environ.get("N8N_GOOGLE_OAUTH_CLIENT_ID", "")
    client_secret = resolve_value(o["client_ref"] + "-secret") or os.environ.get("N8N_GOOGLE_OAUTH_CLIENT_SECRET", "")
    body = urllib.parse.urlencode({"code": code, "client_id": client_id, "client_secret": client_secret,
                                   "redirect_uri": redirect_uri, "grant_type": "authorization_code"}).encode()
    try:
        req = urllib.request.Request(o["token_url"], data=body, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r), None
    except urllib.error.HTTPError as e:
        # The provider answered, and its body names the reason (`invalid_grant`,
        # `redirect_uri_mismatch`, `invalid_client`) — "HTTP Error 400: Bad Request" names nothing.
        return None, f"refused ({e.code}): {e.read().decode('utf-8', 'replace')[:400]}"
    except Exception as e:
        return None, f"failed: {e}"


# ── A CONSENT THAT COMES BACK THROUGH THE HERD'S DOOR (DGO-1390) ────────────────────────────────────
# Google returns a person only to an address registered on the OAuth client: https, on a public name.
# An office at home (the HP, a laptop — `*.localhost`) has none, and registering one per office is a
# Google Cloud form per office. So the product registers ONE: `OAUTH_RELAY_URL/oauth/relay`, on the
# herd's public door. The office that starts a consent for one of its apps SIGNS the state (HMAC under the
# OAuth client's secret, which only our offices hold) and names where the browser comes back: `ret`, the
# app's own return page as the browser saw it, through whichever console it was opened in. The relay
# checks the signature and sends the browser there with Google's code — it exchanges nothing and keeps
# nothing. The app hands the code to ITS office's connections (`/oauth/relayed`), which takes it only for
# a nonce it issued itself (so a consent finished on another office — another of our clients — cannot be
# planted here) and only with the secret of the BROWSER that started it (DGO-1418: the app's start keeps a
# secret in that window, connections only its sha256 — a consent link somebody else approves cannot be
# finished), exchanges it, and keeps the account. The grant never reaches the relay's vault.
_STATE_TTL = 15 * 60
_STATES_MAX = 1000
_STATES_LOCK = threading.Lock()
_OAUTH_STATES = {}      # nonce -> {c: provider id, r: ret, t: expiry, b: sha256 of the browser's secret} — once each


def _relay_base():
    """Where Google sends the browser back for a relayed consent: the declared relay, else this office."""
    return (os.environ.get("OAUTH_RELAY_URL") or callback_base()).rstrip("/")


#: The only page a consent comes back to: an app's own return page (drive's, mailview's), at any mount — the
#: console's /a/<alias>[.<office>]/ or the app's own host.
_RETURN_PATH = re.compile(r"^(/[A-Za-z0-9._~%!$&'()*+,;=:@-]+)*/oauth/google/return$")


def _ret_allowed(ret):
    """Is `ret` one of OUR apps' return pages? The relay is public and hands Google's code to the address a state
    names, so that address is held to the herd's own names — `*.localhost` (an office at home, seen through its
    console) and the product's domain (OAUTH_RETURN_DOMAINS), plus this office's own — and to the return path.
    Checked where the state is made (/start) and again where it is used (/oauth/relay)."""
    try:
        u = urllib.parse.urlsplit(str(ret or ""))
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not host or u.username or u.password or u.query or u.fragment:
        return False
    domains = [d.strip().lower().lstrip(".") for d in
               (os.environ.get("OAUTH_RETURN_DOMAINS") or "localhost,digital-office.co.il").split(",") if d.strip()]
    own = (urllib.parse.urlsplit(callback_base()).hostname or "").lower().split(".", 1)
    if len(own) == 2 and "." in own[1]:
        domains.append(own[1])                           # connections.<this office's domain> → <domain>
    return any(host == d or host.endswith("." + d) for d in domains) and bool(_RETURN_PATH.match(u.path))


#: What the person is told when the provider would refuse the consent before it starts — said in the window
#: they are in, instead of the provider's English error page after a new one opened. Plain words first (what is
#: missing, and who fixes it), the address to register last (DGO-1634: «יותר ברור מה צריך לעשות»).
_REFUSAL_HE = {
    "no_client": "ההתחברות עם Google עוד לא פתוחה בלשכה הזו: אין לה עדיין מזהה התחברות של Google (OAuth client). "
                 "מי שמנהל את Google Cloud של העסק יוצר אחד, עם כתובת החזרה {uri}",
    "no_secret": "ההתחברות עם Google עוד לא פתוחה בלשכה הזו: יש לה מזהה התחברות (OAuth client), אבל לא את הסוד שלו "
                 "(client secret). מי שמנהל את Google Cloud של העסק מעתיק אותו ממסך המזהה ומוסיף אותו ב«חיבורים ומפתחות»",
    "invalid_client": "ההתחברות עם Google עוד לא פתוחה בלשכה הזו: מזהה ההתחברות שלה (OAuth client) נמחק אצל Google. "
                      "מי שמנהל את Google Cloud של העסק יוצר מזהה חדש, עם כתובת החזרה {uri}",
    "redirect_uri_mismatch": "ההתחברות עם Google עוד לא פתוחה בלשכה הזו: Google לא מכיר את כתובת החזרה שלה. "
                             "מי שמנהל את Google Cloud של העסק מוסיף אותה למזהה ההתחברות: {uri}",
    "disabled_client": "ההתחברות עם Google עוד לא פתוחה בלשכה הזו: מזהה ההתחברות שלה הושבת ב־Google Cloud",
    "*": "Google מסרב לפתוח את ההתחברות עם המזהה שמוגדר בלשכה",
}
#: Where that is done: Google Cloud's credentials page, where an OAuth client is created and its return addresses
#: are listed («שיהיה פה קישור לזה»). Every refusal answer carries it; the screens show it as a link.
_REFUSAL_HELP = "https://console.cloud.google.com/apis/credentials"


def _refusal_answer(refused, redirect, client_id):
    """The 409 a consent that the provider would refuse gets, from either start: the sentence, what Google said,
    the address to register, and where to do it."""
    return jsonify(error=_REFUSAL_HE.get(refused, _REFUSAL_HE["*"]).format(uri=redirect), provider_error=refused,
                   redirect_uri=redirect, client_id_present=_real_client(client_id), help_url=_REFUSAL_HELP), 409


#: A Google OAuth client id has a shape of its own: one in it is real whatever its random part spells (`xxx`, `todo`
#: are placeholder markers anywhere else).
_GOOGLE_CLIENT_ID = re.compile(r"\d+-[0-9a-z]+\.apps\.googleusercontent\.com")


def _real_client(client_id):
    """Is an OAuth client configured at all — not absent, not a template's placeholder?"""
    v = str(client_id or "").strip()
    return bool(v) and (bool(_GOOGLE_CLIENT_ID.fullmatch(v)) or not _is_placeholder(v))


def _provider_refusal(url):
    """The provider's refusal of this consent request ("invalid_client", "redirect_uri_mismatch", …), or "".
    Google refuses a dead client or an unregistered address BEFORE anyone signs in — by redirecting the
    first request to its error page — so asking it costs one request and no person. Measured 2026-11-05:
    every office's client answered `invalid_client: The OAuth client was not found`."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    key = ((q.get("client_id") or [""])[0], (q.get("redirect_uri") or [""])[0])
    hit = _REFUSALS.get(key)
    if hit and hit[0] > time.time():             # one question a minute per client and address, not one per start
        return hit[1]

    class _Stop(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        r = urllib.request.build_opener(_Stop).open(
            urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (DGO connections)"}), timeout=8)
        loc = r.headers.get("Location") or ""
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location") or ""
    except Exception:
        # the provider cannot be asked from here: the person sees its own answer — and the next start for a minute
        # does not wait the whole timeout again (every start of the broker's own asks now too, DGO-1634)
        _REFUSALS[key] = (time.time() + 60, "")
        return ""
    said = ""
    if "/oauth/error" in loc:
        err = (urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query).get("authError") or [""])[0]
        try:
            raw = base64.urlsafe_b64decode(err + "=" * (-len(err) % 4))
        except Exception:
            raw = b""
        m = re.search(rb"(invalid_client|redirect_uri_mismatch|disabled_client|invalid_request|access_denied)", raw)
        said = m.group(1).decode() if m else "error"
    _REFUSALS[key] = (time.time() + 60, said)
    return said


_REFUSALS = {}          # (client id, return address) -> (until, the provider's answer) — _provider_refusal


def _state_key(prov):
    o = prov.get("oauth") or {}
    sec = resolve_value(o.get("client_ref", "") + "-secret") or os.environ.get("N8N_GOOGLE_OAUTH_CLIENT_SECRET", "")
    return hashlib.sha256(b"dgo-oauth-relay\x1f" + sec.encode()).digest() if sec and not _is_placeholder(sec) else b""


def _b64u(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def sign_state(prov, payload):
    body = _b64u(json.dumps(payload, separators=(",", ":")).encode())
    return "r1." + body + "." + _b64u(hmac.new(_state_key(prov), body.encode(), hashlib.sha256).digest())


def open_state(state):
    """(payload, provider, "") for a state one of our offices signed and that has not expired, else
    (None, None, why)."""
    parts = str(state or "").split(".")
    if len(parts) != 3 or parts[0] != "r1":
        return None, None, "not a relayed consent"
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except Exception:
        return None, None, "an unreadable state"
    prov = catalog().get(str(payload.get("c") or "")) if isinstance(payload, dict) else None
    if not prov or "oauth" not in prov:
        return None, None, "an unknown provider"
    key = _state_key(prov)
    want = _b64u(hmac.new(key, parts[1].encode(), hashlib.sha256).digest()) if key else ""
    if not key or not hmac.compare_digest(want, parts[2]):
        return None, None, "a state no office of ours signed"
    if time.time() > float(payload.get("t") or 0):
        return None, None, "a consent older than 15 minutes"
    if not re.match(r"^https?://[^\s/]+/", str(payload.get("r") or "")):
        return None, None, "no address to return to"
    return payload, prov, ""


@app.get("/oauth/relay")
def oauth_relay():
    """Google's ONE return address for the whole herd. Served without the office's sign-in (the person
    returning from Google may be a client's, with no account on this office), so it does one thing: a
    state one of our offices signed → 302 to the return page that state names, with Google's answer.
    It never exchanges a code and never writes the vault."""
    payload, _prov, why = open_state(request.args.get("state"))
    if payload and not _ret_allowed(payload.get("r")):
        payload, why = None, "a return address that is not one of our apps' return pages"
    if not payload:
        return Response(f"<!doctype html><meta charset=utf-8><h3>{english.words('החיבור לא הושלם')}</h3><p>{html.escape(why)}</p>",
                        mimetype="text/html", status=400)
    back = {k: request.args[k] for k in ("code", "state", "error") if request.args.get(k)}
    ret = payload["r"]
    return Response(status=302, headers={"Location": ret + ("&" if "?" in ret else "?") + urllib.parse.urlencode(back),
                                         "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _upsert_grant_instances(prov, tok, protocols=None):
    """One instance per platform protocol the grant covers (one Google consent is Drive AND Gmail; `protocols`
    narrows it to a protocol consent's own). An account connected again is the SAME instance with a fresh token,
    never a second row."""
    hint = _grant_account_hint(prov, tok)
    made = []
    for proto in (protocols or _platform_protocols(prov)):
        # the whole read-modify-write, its audit line included, under the vault's lock (api_instance_secret_put
        # says why: an audit written from outside it can put back a store without this token)
        with _vault_lock:
            store = vault_read()
            same = next((iid for iid, rec in _instances(store).items()
                         if rec.get("protocol") == proto and rec.get("account_hint") == hint and hint != prov.get("id")), None)
            if same:
                rec = store[_INSTANCES][same]
                rec["secret"], rec["status"], rec["updated_at"] = dict(tok), "ok", _secret_stamp(rec)
                vault_write(store)
                _audit("instance-secret-update", same, replace=True, keys=sorted(tok))
                made.append({"id": same, "protocol": proto, "account_hint": hint, "again": True})
            else:
                made.append({"id": create_instance(proto, f"{hint} ({proto.split('_')[0]})", dict(tok), hint),
                             "protocol": proto, "account_hint": hint, "again": False})
    return made


@app.post("/oauth/relayed")
def oauth_relayed():
    """An app of THIS office hands over the code its return page received: {code, state, bind} (or {error,
    state, bind}). Only for a consent this office started (its nonce, once), only with the secret of the
    browser that started it (`bind`, DGO-1418), and only from this office's own services — a request relayed
    through the edge, the console or a link is refused."""
    if _relayed():
        return jsonify(ok=False, error="a consent is completed by this office's own app, not through a relay"), 403
    b = request.get_json(force=True, silent=True)
    if not isinstance(b, dict):
        return jsonify(ok=False, error="the body is a JSON object: {code, state, bind}"), 400
    payload, prov, why = open_state(b.get("state"))
    if not payload:
        return jsonify(ok=False, error=why), 400
    with _STATES_LOCK:
        mine = _OAUTH_STATES.pop(str(payload.get("n") or ""), None)
    if not mine or mine["r"] != payload.get("r") or mine["c"] != payload.get("c") \
            or mine.get("p", "") != str(payload.get("p") or ""):
        return jsonify(ok=False, error="this consent was not started on this office, or it was already used"), 409
    proto = str(payload.get("p") or "") or None
    if proto and proto not in _platform_protocols(prov):
        return jsonify(ok=False, error=f"{proto} is not a protocol of {prov['id']}"), 400
    refused = readonly_refusal(prov, proto)      # the declaration as it is NOW, not when the consent started
    if refused:
        return jsonify(ok=False, error=refused), 409
    secret = str(b.get("bind") or "")
    if not mine.get("b") or not secret or len(secret) > 200 or not hmac.compare_digest(
            hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest(), mine["b"]):
        return jsonify(ok=False, error="this consent was started in another browser — connect the account from the "
                                       "window that asked for it"), 403
    if b.get("error"):
        return jsonify(ok=False, error=f"Google: {b['error']}"), 400
    if not b.get("code"):
        return jsonify(ok=False, error="no code came back from Google"), 400
    if not payload.get("i"):                     # before the exchange: a code is spent once, and never for nothing
        return jsonify(ok=False, error="only an account consent (as_instance) is completed this way"), 400
    tok, refused = _exchange(prov, b["code"], payload["u"])
    if refused:
        return jsonify(ok=False, error=f"Google: the code was {refused}"), 502
    refused = readonly_refusal(prov, proto, tok)
    if refused:
        return jsonify(ok=False, error=refused), 409
    made = _upsert_grant_instances(prov, tok, [proto] if proto else None)
    return jsonify(ok=True, made=made, account_hint=(made[0]["account_hint"] if made else None),
                   read_only=bool(proto and proto in _readonly_protocols()))


def _grant_account_hint(prov, tok):
    """Display-only hint. An OpenID provider returns an id_token JWT carrying the email; read its
    payload WITHOUT signature verification — this token came straight back from the token endpoint
    over TLS, is never trusted for authz, and a wrong hint is a cosmetic bug, not a breach.
    Falls back to the provider id when the grant carries no id_token (scopes without openid)."""
    raw = (tok or {}).get("id_token")
    if raw:
        try:
            payload = raw.split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode())
            if claims.get("email"):
                return claims["email"]
        except Exception:
            pass
    return prov.get("id")


def instances_from_grant(prov, tok, protocols=None):
    """One instance per platform protocol the grant covers, each holding the same token dict — the
    single Google consent authorises Drive AND Gmail, and each platform service looks its own
    protocol up independently. `protocols` narrows it to a protocol consent's own."""
    hint = _grant_account_hint(prov, tok)
    return [create_instance(proto, f"{hint} ({proto.split('_')[0]})", dict(tok), hint)
            for proto in (protocols or _platform_protocols(prov))]


def inject_into_n8n(prov, tok):
    """Push the grant into n8n's Google credentials via its REST API (owner login).
    This is what replaces the manual 'open n8n and click Connect' — connections does it."""
    inj = prov["oauth"].get("inject", {})
    if inj.get("target") != "n8n":
        return 0
    base = os.environ.get("N8N_INTERNAL_URL") or "http://n8n:5678"   # empty-string env must fall back
    email = os.environ.get("N8N_OWNER_EMAIL", ""); pw = os.environ.get("N8N_OWNER_PASSWORD", "")
    op = urllib.request.build_opener()
    try:
        r = op.open(urllib.request.Request(base + "/rest/login", method="POST",
                    data=json.dumps({"emailOrLdapLoginId": email, "password": pw}).encode(),
                    headers={"Content-Type": "application/json"}), timeout=10)
        # Carry the auth cookie by hand. With N8N_SECURE_COOKIE=true (right for a browser on an
        # https deployment) n8n marks the cookie Secure, so a CookieJar correctly REFUSES to send
        # it back over this internal http://n8n:5678 call — login 200s, then every credential
        # request 401s and the grant silently injects into 0 credentials. CI never hit this
        # because CI runs N8N_SECURE_COOKIE=false.
        cookie = "; ".join(c.split(";", 1)[0] for c in (r.headers.get_all("Set-Cookie") or []))
    except urllib.error.HTTPError as e:
        # n8n ANSWERED, with a refusal — what it said is why the grant reaches no credential (G66: it was dropped)
        print(f"[connections] n8n refused the owner sign-in for the grant's injection: HTTP {e.code} {_said(e)}",
              flush=True)
        return 0
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        print(f"[connections] n8n did not answer the owner sign-in for the grant's injection: {type(e).__name__}",
              flush=True)
        return 0
    if not cookie:
        return 0
    hdrs = {"Content-Type": "application/json", "Cookie": cookie}
    n = 0
    for cred_id in inj.get("credential_ids", []):
        try:
            # n8n PATCH validates name+type; fetch them, then set only the token data
            g = op.open(urllib.request.Request(base + f"/rest/credentials/{cred_id}", headers=hdrs), timeout=10)
            meta = json.load(g).get("data", {})
            payload = {"name": meta.get("name"), "type": meta.get("type"),
                       "data": {"oauthTokenData": tok}}
            op.open(urllib.request.Request(base + f"/rest/credentials/{cred_id}", method="PATCH",
                    data=json.dumps(payload).encode(), headers=hdrs), timeout=10)
            n += 1
        except urllib.error.HTTPError as e:
            print(f"[connections] n8n refused the grant for credential {cred_id}: HTTP {e.code} {_said(e)}", flush=True)
        except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, AttributeError, TypeError) as e:
            # AttributeError/TypeError: an answer that is not the {data: {…}} object n8n sends — skipped, as before
            print(f"[connections] credential {cred_id} was not reached for the grant: {type(e).__name__}", flush=True)
    return n


def _said(e):
    """What an HTTP refusal says, in one short line: its JSON `message` — never the whole body, which can quote what
    was sent (a token, here)."""
    try:
        body = json.loads(e.read().decode("utf-8", "replace") or "{}")
    except (OSError, ValueError, http.client.HTTPException):      # a cut body (IncompleteRead) says nothing either
        return "(no readable answer)"
    msg = body.get("message") if isinstance(body, dict) else None
    return f"«{str(msg)[:120]}»" if msg else "(no message)"


@app.get("/oauth/<cid>/reinject")
def oauth_reinject(cid):
    """Re-push an already-vaulted grant into the consumer (repair path — no re-consent)."""
    prov = catalog().get(cid or "")
    if not prov or "oauth" not in prov:
        return jsonify(error="not an oauth connection"), 404
    refused = readonly_refusal(prov, None)      # a provider-wide grant kept from before a read-only declaration
    if refused:
        return jsonify(error=refused), 409
    store = vault_read(); raw = store.get(cid)
    if not raw:
        return jsonify(error="no vaulted grant for this connection"), 404
    tok = json.loads(raw)
    injected = inject_into_n8n(prov, tok)
    return jsonify(id=cid, injected=injected)


# ── the broker surface (identity-authenticated, manifest-checked, fully logged) ──
# Registered last so every dependency it is handed (service_requires, export_env) is defined. The
# dependencies are passed IN rather than imported by broker.py, so the vault/catalog/resolve chain
# stays owned by this file and the import graph stays one-way.
# …and every value the broker hands out (a lease, a token's redeem) is asked with THIS request's caller, so a
# `reveal_to` secret reaches only a verified caller it names, by every path (DGO-1825)
broker.register(app, declared_for=declared_for,
                export_env=lambda service, only=None: export_env(service, only, caller=broker.caller(), req=request,
                                                                 named=_named_in_request()))


PAGE = open(os.path.join(ROOT, "ui.html")).read() if os.path.exists(os.path.join(ROOT, "ui.html")) else ""


@app.get("/")
def index():
    return Response(PAGE, mimetype="text/html")


# The screen's own addresses (ui.html routeOf): a pillar, or a pillar and ONE row - the link a person is sent to
# fill a slot (msg 3519: «קישור למשבצת עצמה למילוי»). The page reads the rest from its address.
@app.get("/<any('app-password', 'auth', 'infra'):pillar>")
@app.get("/<any('app-password', 'auth', 'infra'):pillar>/<row>")
def index_route(pillar, row=None):
    return Response(PAGE, mimetype="text/html")


if __name__ == "__main__":
    app.run("0.0.0.0", int(os.environ.get("PORT", 8990)))
