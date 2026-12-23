"""connections_client — this engine's view of the credential plane (connections :8990).

Every drive of this engine is a vault INSTANCE of protocol `drive_host`, made at start from the
declaration (engine.py `reconcile`) under a fixed id, `drive_host-<drive id>`: two workers making it at
once make one (the second is told it exists). The row carries no credential — the folder is the
engine's own mount — so no secret is read per call. Which drive the office's agents use by default (the
BINDING) is the generic «קבצים»'s, never an engine's (apps/drive/ENGINES.md).
"""
import logging
import os
import time

import requests

from opsupport import AdapterError

log = logging.getLogger(__name__)

CONNECTIONS_URL = os.environ.get("CONNECTIONS_URL", "http://connections:8990")
PROTOCOLS = ("drive_host",)
_TIMEOUT = 10
_INSTANCE_TTL = 30
_inst_cache = {"at": 0.0, "rows": None}


def vault_instances():
    """(instances, error) of this engine's protocol — the reason when the vault could not answer."""
    out = []
    try:
        for proto in PROTOCOLS:
            r = requests.get(f"{CONNECTIONS_URL}/api/instances", params={"protocol": proto}, timeout=_TIMEOUT)
            r.raise_for_status()
            out += [i for i in (r.json() or {}).get("instances", []) if i.get("protocol") == proto]
    except (requests.RequestException, ValueError) as e:
        log.warning("vault_instances: %r", e)
        return [], "שירות החשבונות אינו זמין"
    _inst_cache.update(at=time.time(), rows=out)
    return out, None


def rename_instance(cid, label):
    """Ask the vault to show an instance under a new label (PATCH /api/instances/<iid>) — best-effort: a
    failed rename never breaks a drive op, and the next reconcile tries again. Returns True when the row
    now carries the label."""
    if not cid or not label:
        return False
    try:
        r = requests.patch(f"{CONNECTIONS_URL}/api/instances/{cid}", json={"label": label}, timeout=_TIMEOUT)
        if not r.ok:
            print(f"[drive-host] rename of {cid} refused: {r.status_code} {r.text[:200]}", flush=True)
        _inst_cache.update(at=0.0, rows=None)
        return r.ok
    except requests.RequestException as e:
        print(f"[drive-host] rename of {cid} failed: {e}", flush=True)
        return False


def get_instance(cid):
    """One of this engine's instances by id (a 30-second view of the vault). None: the vault has no such
    drive; a vault that cannot answer is a 503 that says so."""
    rows = _inst_cache["rows"]
    if rows is None or time.time() - _inst_cache["at"] > _INSTANCE_TTL or not any(i.get("id") == cid for i in rows):
        fresh, err = vault_instances()
        if err:
            hit = next((i for i in (rows or []) if i.get("id") == cid), None)
            if hit:
                return hit
            raise AdapterError(f"{err} — לא ניתן לאמת את הכונן {cid}", 503)
        rows = fresh
    return next((i for i in rows if i.get("id") == cid), None)


def forget():
    _inst_cache.update(at=0.0, rows=None)


def add_instance(protocol, label, secret, account_hint=None, iid=None):
    """(payload, status) — the credential plane's own verdict, passed through."""
    if protocol not in PROTOCOLS:
        return {"error": f"this engine does not serve {protocol!r}"}, 400
    body = {"protocol": protocol, "label": label, "secret": secret}
    if account_hint:
        body["account_hint"] = account_hint
    if iid:
        body["id"] = iid
    try:
        r = requests.post(f"{CONNECTIONS_URL}/api/instances", json=body, timeout=_TIMEOUT)
        forget()
        return (r.json() if r.content else {}), r.status_code
    except ValueError:
        return {"error": "credential plane returned a non-JSON response"}, 502
    except requests.RequestException as e:
        return {"error": f"credential plane unreachable: {type(e).__name__}"}, 502


def delete_instance(cid):
    try:
        r = requests.delete(f"{CONNECTIONS_URL}/api/instances/{cid}", timeout=_TIMEOUT)
        forget()
        return (r.json() if r.content else {"ok": r.ok}), r.status_code
    except ValueError:
        return {"error": "credential plane returned a non-JSON response"}, 502
    except requests.RequestException as e:
        return {"error": f"credential plane unreachable: {type(e).__name__}"}, 502
