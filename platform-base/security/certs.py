"""certs — the HTTPS certificate each of the office's addresses presents, and when it expires (EXU-102).

    certs.hosts(rules)                  # the public hosts the edge's routers name (`Host(`…`)`)
    certs.probe(host, edge)             # {"host", "ok", "until"} · {"host", "ok": False, "verify": True, "why"}
                                        #                         · {"host", "ok": False, "why"} (no answer)
    certs.assess(prev, found, now, d)   # (the record to keep, or None) and what to tell, as (kind, host, days)
    certs.port80_redirects(domain, edge)  # (True, why) when the edge answers port 80 only with the 308
    certs.open_ports(explicit, redirects) # the ports a stranger still reaches while the office is closed

WHY IT EXISTS. A closed office (EXU-87/EXU-91) drops Let's Encrypt's validators like any stranger, so a new
host gets no certificate and every renewal fails, silently: Traefik only logs it. The first certificate of
Exampleu's office expires 6.2.2027, and nothing said so. This measures what a browser meets: a TLS handshake
with the edge (Traefik) for each host, the certificate verified against the system's trust store, its
notAfter read. Nothing is read from Traefik's acme.json and no secret is touched.

Only routers Traefik serves AND asks a certificate for are measured (app.py passes those rules): a container
without `traefik.enable=true`, and the plain-HTTP `lan` routers, would read «no certificate» forever.
Not yet measured: the routers of Traefik's file provider (linked offices' apps, public sites on their own
domains) — none on Exampleu's office; the next step on EXU-102.
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl

HOST_RE = re.compile(r"(?<!!)Host\(`([^`]+)`\)")       # not a negated `!Host(…)`, not HostRegexp/HostSNI
V = 2                                                   # the record's shape (`known` per host); another is not read


def hosts(rules) -> list:
    out = set()
    for rule in rules:
        for h in HOST_RE.findall(rule or ""):
            h = h.strip().lower().rstrip(".")
            if "." not in h or h.endswith(".localhost") or "$" in h:
                continue
            try:
                ipaddress.ip_address(h)
                continue                                 # an address is never a certificate's name here
            except ValueError:
                out.add(h)
    return sorted(out)


def probe(host: str, edge: str, port: int = 443, timeout: float = 8) -> dict:
    try:
        with socket.create_connection((edge, port), timeout=timeout) as s:
            with ssl.create_default_context().wrap_socket(s, server_hostname=host) as t:
                cert = t.getpeercert()
        return {"host": host, "ok": True, "until": ssl.cert_time_to_seconds(cert["notAfter"])}
    except ssl.SSLCertVerificationError as e:
        return {"host": host, "ok": False, "verify": True, "why": str(e.verify_message or e)[:120]}
    except (OSError, ValueError, KeyError) as e:
        return {"host": host, "ok": False, "why": f"{type(e).__name__}: {str(e)[:100]}"}


def port80_redirects(domain: str, edge: str, port: int = 80, timeout: float = 5) -> tuple:
    """Does the edge answer port 80 with nothing but the 308 (DGO-3523, msg 5104)? (True, why) when it answers the
    office's own console host with https-redirect's 308 to the same host over https. Traefik cannot answer 308 by
    itself (DGO-1595), so that answer IS https-redirect behind `dgo-port80`, the router the compiler renders for
    every host the office serves, its apps' own names included (f9f946c4a), with Let's Encrypt's path left out.
    That is the one condition under which port 80 may open while the office is closed (v040-102's second reader):
    nothing on it serves an app in cleartext. (False, why) for anything else, said as measured."""
    domain = (domain or "").strip().lower().rstrip(".")
    if not edge or "." not in domain or domain.endswith(".localhost"):
        return False, "no public domain or no edge"
    host = f"console.{domain}"
    try:
        conn = http.client.HTTPConnection(edge, port, timeout=timeout)
        try:
            conn.request("GET", "/", headers={"Host": host})
            r = conn.getresponse()
            location = r.getheader("Location") or ""
            r.read(4096)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — a name that is not Latin-1 raises UnicodeEncodeError: any failure is «shut»
        return False, f"{type(e).__name__}: {str(e)[:100]}"
    if r.status == 308 and location.startswith(f"https://{host}/"):
        return True, f"308 → {location[:100]}"
    return False, f"{r.status} {location[:100]}".strip()


def open_ports(explicit: str, redirects: bool) -> list:
    """The ports a stranger still reaches while the office is closed. SECURITY_CLOSED_OPEN_PORTS set: exactly
    those (`none`: nothing at all). Not set: port 80 while the edge's port 80 only redirects (port80_redirects),
    so Let's Encrypt validates a closed office's new app and renews its certificates; nothing otherwise."""
    raw = (explicit or "").replace(" ", "")
    if raw:
        return sorted({int(p) for p in raw.split(",") if p.isdigit() and 0 < int(p) < 65536})
    return [80] if redirects else []


def assess(prev: dict, found: list, now: float, warn_days: int) -> tuple:
    """What this pass learned, against the last record. Returns (record, tell):

    - record None — nothing to keep: no host, or the edge answered for none of them (Traefik restarting); the
      last record stands, and the caller tries again soon.
    - each host keeps `known`, the last expiry it was seen with, so a certificate that has EXPIRED (it now
      fails verification) still counts as the first to end — the warning does not go quiet on the day it
      matters. A host the edge did not answer for this time keeps what was known of it.
    - tell: ("expiry", host, days) when the first `known` end is under warn_days away (days < 0: ended);
      ("lost", host, why) for each host that fails verification now and did not before (or is new)."""
    if not found or not any(h["ok"] or h.get("verify") for h in found):
        return None, []
    before = {h["host"]: h for h in (prev or {}).get("hosts") or []}
    hosts_now, tell = [], []
    for h in found:
        p = before.get(h["host"])
        if h["ok"]:
            e = {"host": h["host"], "ok": True, "until": h["until"], "known": h["until"]}
        elif h.get("verify"):
            e = {"host": h["host"], "ok": False, "why": h["why"], "known": (p or {}).get("known")}
            if p is None or p.get("ok"):
                tell.append(("lost", h["host"], h["why"]))
        else:
            e = dict(p) if p else {"host": h["host"], "ok": False, "why": h["why"], "known": None}
        hosts_now.append(e)
    known = [e for e in hosts_now if e.get("known")]
    if known:
        first = min(known, key=lambda e: e["known"])
        days = int((first["known"] - now) // 86400)
        if days < warn_days:
            tell.insert(0, ("expiry", first["host"], days))
    return {"v": V, "at": now, "hosts": hosts_now}, tell
