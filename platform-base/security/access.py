"""access — the office's access list, published for the address gate in forward-auth (0.4, v040-105).

    doc = access.build(mode, own, herd, signed, allow_rules, country_nets, devices_since)
    changed = access.publish(path, doc)     # atomic, with its end `until` (LIFE); False when unchanged and fresh

    {"v": 1, "mode": "observe" | "enforce", "nets": [...], "devices_since": <unix>, "until": <unix>}

The gate (platform-base/forward-auth/access.go) lets an address see the sign-in page only when it is on
this list, or is not on the internet at all, or the request carries a session or a live code. The list
is made here, from what the security app already knows: this machine's own addresses, the linked
offices, every address that signed in successfully within 30 days (Trust.signed), the `allow` rules
(with their expiry: an approval for 24 hours leaves the list when it ends) and, when the office set
SECURITY_CLOSED_COUNTRIES, those countries' networks. forward-auth only READS the file
(data/security/edge/access.json, mounted read-only there).

`mode` is the security app's (`access_mode` in its store): `observe` until the owner turns it to
`enforce` (v040-109: a live office watches first; v040-913: whether a fresh one is born enforcing).

The file is written through a temporary file and a rename, so the gate never reads half a list, and
readable by all (0644 in a 0755 directory): forward-auth runs as another user (65534). It is written when
its content changes, and every RENEW to move its end (`until`, LIFE ahead): a list nobody renews — the
security app stopped — ends, and the gate with it, rather than holding 24-hour approvals for ever.
`devices_since`: an approved-device cookie (forward-auth device.go) issued before it no longer passes.
"""
from __future__ import annotations

import ipaddress
import json
import os

MODES = ("observe", "enforce")


#: the list's own end: forward-auth stops gating by a list past it (security stopped, or disabled with its data
#: kept — an approval for 24 hours must not stand for ever); `publish` renews it every RENEW
LIFE = 3600
RENEW = 600


def build(mode: str, own=(), herd=(), signed=(), allow_rules=(), country_nets=(), devices_since: float = 0) -> dict:
    """The list as the gate reads it: merged without overlaps, IPv4 then IPv6. Entries that are not an
    address or a network are dropped (one bad row never costs the list). `until` is set by publish."""
    nets = []
    for item in [*own, *herd, *signed, *[r.get("value") for r in allow_rules or []], *country_nets]:
        try:
            nets.append(ipaddress.ip_network(str(item).strip(), strict=False))
        except ValueError:
            continue
    merged = [str(n) for v in (4, 6) for n in ipaddress.collapse_addresses(x for x in nets if x.version == v)]
    return {"v": 1, "mode": mode if mode in MODES else "observe", "nets": merged,
            "devices_since": int(devices_since or 0)}


def publish(path: str, doc: dict, now: float | None = None) -> bool:
    """Write the list where forward-auth reads it, when it changed or its end comes within LIFE - RENEW.
    True when written."""
    import time
    now = time.time() if now is None else now
    try:
        with open(path, encoding="utf-8") as fh:
            held = json.load(fh)
        if ({k: v for k, v in held.items() if k != "until"} == doc
                and float(held.get("until") or 0) - now > LIFE - RENEW):
            return False
    except (OSError, ValueError, AttributeError):
        pass
    raw = json.dumps({**doc, "until": int(now + LIFE)}, separators=(",", ":"), sort_keys=True)
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    try:
        os.chmod(d, 0o755)
    except OSError:
        pass
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(raw)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
    return True
