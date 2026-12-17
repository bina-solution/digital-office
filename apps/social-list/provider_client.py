"""provider_client — social-list's door to its PROVIDER APPS (context/dgo/provider-apps.md).

The generic app holds no provider's code: a provider is its own app, `social-<provider>` (social-facebook first), and
this module is how social-list finds it and asks it — the way apps/domains/provider_client.py finds `domain-*`.

FINDING THEM — by name, in what the compiler already writes (no list of providers lives here):
  - an app of THIS office: `.generated/registry/office.apps.json`, an entry whose `app` is `social-*` (not this app),
    reached at http://<service>:<agent_api_port or port>;
  - an app a LINKED office gives this one: `.generated/registry/remote.<office>.<alias>.json` with `app: social-*`.
  Ours first. SOCIAL_PROVIDER_<ID>_URL overrides the address.

ASKING THEM — social-provider.v1: `GET /ops` (interface, kind, ladder, ops) and `GET /api/status`. Only reads go
through here; a provider's write is taken at the provider's own shell (provider-apps.md «Writes and consent»).
"""
from __future__ import annotations

import glob
import json
import os
import time

import requests

REGISTRY = os.environ.get("SOCIAL_REGISTRY_DIR", "/registry")
PREFIX, SELF = "social-", "social-list"
TIMEOUT = float(os.environ.get("SOCIAL_PROVIDER_TIMEOUT", "60"))
_cache: dict = {"at": 0.0, "found": {}}


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def providers(force: bool = False) -> dict:
    """{provider id: {"app", "office" (None = this office), "url"}} — every social-* app but this one."""
    if not force and time.time() - _cache["at"] < 30:
        return _cache["found"]
    found: dict = {}
    for entry in (_read(os.path.join(REGISTRY, "office.apps.json")).get("apps") or []):
        app = entry.get("app") or ""
        port = entry.get("agent_api_port") or entry.get("port")
        if app.startswith(PREFIX) and app != SELF and port and app[len(PREFIX):] not in found:
            found[app[len(PREFIX):]] = {"app": app, "office": None, "url": f"http://{entry.get('service') or app}:{port}"}
    for path in sorted(glob.glob(os.path.join(REGISTRY, "remote.*.json"))):
        entry = _read(path)
        app = entry.get("app") or ""
        host = (entry.get("module") or {}).get("host")
        port = entry.get("link_port") or entry.get("port")
        if app.startswith(PREFIX) and app != SELF and host and port and app[len(PREFIX):] not in found:
            found[app[len(PREFIX):]] = {"app": app, "office": (entry.get("remote") or {}).get("office"),
                                        "url": f"http://{host}:{port}"}
    for pid in found:
        override = os.environ.get(f"SOCIAL_PROVIDER_{pid.upper().replace('-', '_')}_URL", "").strip()
        if override:
            found[pid]["url"] = override.rstrip("/")
    _cache.update(at=time.time(), found=found)
    return found


def _get(url: str, path: str) -> dict:
    try:
        r = requests.get(url + path, timeout=TIMEOUT)
        body = r.json()
        return body if isinstance(body, dict) else {"ok": False, "state": "bad_answer"}
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "state": "unreachable", "error": type(e).__name__}


def describe(status: bool = False) -> list[dict]:
    """Every provider with its /ops (and, asked, its /api/status). A provider that does not answer says so."""
    out = []
    for pid, p in sorted(providers().items()):
        row = {"id": pid, **p, "ops": _get(p["url"], "/ops")}
        if status:
            row["status"] = _get(p["url"], "/api/status")
        out.append(row)
    return out
