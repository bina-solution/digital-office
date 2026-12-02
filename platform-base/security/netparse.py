"""netparse — the pure parsers of the security app: no I/O, no clock, each one a function of bytes or text.

Everything the sensor and the app read from the outside world is parsed here, so every parser is
testable on a fixture (tests/selftest.py) and none of them can block, write or reach the network:

  conntrack_line(text)   one line of `conntrack -E -o timestamp,extended` → a flow event
  dns_answer(payload)    one DNS response (UDP payload) → the name asked and the addresses answered
  client_hello_sni(data) the first bytes of a TLS connection → the server name the client asked for
  ipv4_packet(buf)       one IPv4 packet (cooked capture) → protocol, addresses, ports, payload
  clf_line(text)         one traefik access-log line, common-log format OR json → a request record
  sshd_message(text)     one sshd journal message → (verdict, address, user, key fingerprint)
  authentik_event(text)  one authentik server log line → a sign-in event
  BPF_DNS_SNI            the kernel filter that hands the sniffer only DNS answers and TLS ClientHellos
"""
from __future__ import annotations

import ipaddress
import json
import re
import struct
from datetime import datetime, timezone

# ── conntrack ────────────────────────────────────────────────────────────────────────────────────
_CT_TS = re.compile(r"^\s*\[(\d+(?:\.\d+)?)\]\s*")
_CT_KIND = re.compile(r"\[(NEW|UPDATE|DESTROY)\]")
_CT_KV = re.compile(r"(src|dst|sport|dport|packets|bytes)=(\S+)")
_CT_PROTOS = ("tcp", "udp", "icmp", "icmpv6", "sctp", "udplite", "dccp", "gre")


def conntrack_line(line: str) -> dict | None:
    """`[1729485600.123456]  [NEW] ipv4 2 tcp 6 120 SYN_SENT src=A dst=B sport=1 dport=443 [UNREPLIED] src=B dst=C …`

    The first src/dst/sport/dport are the ORIGINAL direction (who opened it); the second set is the
    reply as the kernel expects it — after NAT, so the reply's dst is the address the outside world
    saw. packets/bytes appear only when the kernel counts them (nf_conntrack_acct=1)."""
    m = _CT_TS.match(line)
    ts = float(m.group(1)) if m else None
    k = _CT_KIND.search(line)
    if not k:
        return None
    proto = None
    for tok in line[k.end():].split():
        if tok in _CT_PROTOS:
            proto = tok
            break
    orig: dict = {}
    reply: dict = {}
    for key, val in _CT_KV.findall(line):
        side = orig if key not in orig else reply
        if key in side:
            continue
        side[key] = val
    if "src" not in orig or "dst" not in orig:
        return None
    out = {
        "ts": ts,
        "kind": k.group(1),
        "proto": proto or "?",
        "src": orig.get("src"),
        "dst": orig.get("dst"),
        "sport": _int(orig.get("sport")),
        "dport": _int(orig.get("dport")),
        "nat_src": reply.get("dst"),          # what the far end saw as the source (after SNAT)
        "packets_out": _int(orig.get("packets")),
        "bytes_out": _int(orig.get("bytes")),
        "packets_in": _int(reply.get("packets")),
        "bytes_in": _int(reply.get("bytes")),
    }
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ── IPv4 packet (cooked AF_PACKET capture: the buffer starts at the IP header) ──────────────────
def ipv4_packet(buf: bytes) -> dict | None:
    if len(buf) < 20 or buf[0] >> 4 != 4:
        return None
    ihl = (buf[0] & 0x0F) * 4
    if ihl < 20 or len(buf) < ihl:
        return None
    proto = buf[9]
    src = ".".join(str(b) for b in buf[12:16])
    dst = ".".join(str(b) for b in buf[16:20])
    seg = buf[ihl:]
    if proto == 17 and len(seg) >= 8:
        sport, dport = struct.unpack_from(">HH", seg, 0)
        return {"proto": "udp", "src": src, "dst": dst, "sport": sport, "dport": dport, "payload": seg[8:]}
    if proto == 6 and len(seg) >= 20:
        sport, dport = struct.unpack_from(">HH", seg, 0)
        thl = (seg[12] >> 4) * 4
        if thl < 20 or len(seg) < thl:
            return None
        return {"proto": "tcp", "src": src, "dst": dst, "sport": sport, "dport": dport, "payload": seg[thl:]}
    return {"proto": str(proto), "src": src, "dst": dst, "sport": None, "dport": None, "payload": b""}


# ── DNS ──────────────────────────────────────────────────────────────────────────────────────────
def _dns_name(msg: bytes, off: int, depth: int = 0):
    labels = []
    jumped = False
    end = off
    guard = 0
    while True:
        guard += 1
        if guard > 128 or off >= len(msg):
            return None, end
        ln = msg[off]
        if ln == 0:
            off += 1
            if not jumped:
                end = off
            break
        if ln & 0xC0 == 0xC0:
            if off + 1 >= len(msg) or depth > 16:
                return None, end
            ptr = ((ln & 0x3F) << 8) | msg[off + 1]
            if not jumped:
                end = off + 2
            jumped = True
            off = ptr
            depth += 1
            continue
        off += 1
        if off + ln > len(msg):
            return None, end
        labels.append(msg[off:off + ln].decode("ascii", "replace").lower())
        off += ln
    return ".".join(labels), end


def dns_answer(payload: bytes) -> dict | None:
    """A DNS RESPONSE → {id, name, qtype, rcode, ips[], cnames[], ttl}. Queries and junk → None."""
    if len(payload) < 12:
        return None
    txid, flags, qd, an, _ns, _ar = struct.unpack_from(">HHHHHH", payload, 0)
    if not flags & 0x8000 or qd != 1:
        return None
    rcode = flags & 0x000F
    name, off = _dns_name(payload, 12)
    if not name or off + 4 > len(payload):
        return None
    qtype = struct.unpack_from(">H", payload, off)[0]
    off += 4
    ips: list = []
    cnames: list = []
    ttl_min = None
    for _ in range(min(an, 64)):
        _rname, off = _dns_name(payload, off)
        if off + 10 > len(payload):
            break
        rtype, _rclass, ttl, rdlen = struct.unpack_from(">HHIH", payload, off)
        off += 10
        rdata = payload[off:off + rdlen]
        rd_off = off
        off += rdlen
        if len(rdata) < rdlen:
            break
        if rtype == 1 and rdlen == 4:
            ips.append(".".join(str(b) for b in rdata))
        elif rtype == 28 and rdlen == 16:
            ips.append(str(ipaddress.IPv6Address(rdata)))
        elif rtype == 5:
            cname, _ = _dns_name(payload, rd_off)
            if cname:
                cnames.append(cname)
        else:
            continue
        ttl_min = ttl if ttl_min is None else min(ttl_min, ttl)
    return {"id": txid, "name": name, "qtype": qtype, "rcode": rcode, "ips": ips, "cnames": cnames,
            "ttl": ttl_min}


# ── TLS ClientHello → SNI ────────────────────────────────────────────────────────────────────────
def client_hello_sni(data: bytes) -> str | None:
    try:
        if len(data) < 9 or data[0] != 0x16 or data[5] != 0x01:
            return None
        p = 9                       # record header (5) + handshake type (1) + length (3)
        p += 2 + 32                 # client_version + random
        sid = data[p]
        p += 1 + sid
        cs = struct.unpack_from(">H", data, p)[0]
        p += 2 + cs
        comp = data[p]
        p += 1 + comp
        ext_total = struct.unpack_from(">H", data, p)[0]
        p += 2
        end = min(len(data), p + ext_total)
        while p + 4 <= end:
            etype, elen = struct.unpack_from(">HH", data, p)
            p += 4
            if etype == 0x0000:
                q = p + 2           # server_name_list length
                while q + 3 <= p + elen and q + 3 <= len(data):
                    ntype = data[q]
                    nlen = struct.unpack_from(">H", data, q + 1)[0]
                    q += 3
                    if ntype == 0 and q + nlen <= len(data):
                        name = data[q:q + nlen].decode("ascii", "replace").lower()
                        return name if _HOSTNAME.match(name) else None
                    q += nlen
                return None
            p += elen
    except (IndexError, struct.error):
        return None
    return None


_HOSTNAME = re.compile(r"^[a-z0-9_]([a-z0-9_.-]{0,251}[a-z0-9_])?\Z")

# ── the kernel filter: UDP from port 53, or a TCP segment to 443 whose payload opens a ClientHello ──
# A cooked (SOCK_DGRAM) AF_PACKET socket hands the filter packets that start at the IP header. Every
# other packet — the office's own HTTP between containers, the link's WireGuard, the edge's
# traffic — stays in the kernel, so the sniffer costs nothing on a busy box. (opcode, jt, jf, k)
BPF_DNS_SNI = [
    (0x30, 0, 0, 9),            # 0  ldb [9]               ip protocol
    (0x15, 0, 5, 17),           # 1  jeq #17  →2 : →7      udp?
    (0x28, 0, 0, 6),            # 2  ldh [6]               flags + fragment offset
    (0x45, 19, 0, 0x1FFF),      # 3  jset #0x1fff → drop   a fragment carries no header
    (0xB1, 0, 0, 0),            # 4  ldxb 4*([0]&0xf)      x = ip header length
    (0x48, 0, 0, 0),            # 5  ldh [x+0]             udp source port
    (0x15, 15, 16, 53),         # 6  jeq #53  → accept : drop
    (0x15, 0, 15, 6),           # 7  jeq #6   →8 : drop    tcp?
    (0x28, 0, 0, 6),            # 8  ldh [6]
    (0x45, 13, 0, 0x1FFF),      # 9  jset #0x1fff → drop
    (0xB1, 0, 0, 0),            # 10 ldxb 4*([0]&0xf)
    (0x48, 0, 0, 2),            # 11 ldh [x+2]             tcp destination port
    (0x15, 0, 10, 443),         # 12 jeq #443 →13 : drop
    (0x50, 0, 0, 12),           # 13 ldb [x+12]            data offset
    (0x54, 0, 0, 0xF0),         # 14 and #0xf0
    (0x74, 0, 0, 2),            # 15 rsh #2                = tcp header length
    (0x0C, 0, 0, 0),            # 16 add x
    (0x07, 0, 0, 0),            # 17 tax                   x = ip + tcp header length
    (0x50, 0, 0, 0),            # 18 ldb [x+0]             first payload byte
    (0x15, 0, 3, 0x16),         # 19 jeq #0x16 →20 : drop  a TLS handshake record
    (0x50, 0, 0, 5),            # 20 ldb [x+5]             handshake type
    (0x15, 0, 1, 1),            # 21 jeq #1 → accept : drop ClientHello
    (0x06, 0, 0, 0x40000),      # 22 accept (up to 256 KiB)
    (0x06, 0, 0, 0),            # 23 drop
]


def bpf_run(prog, pkt: bytes) -> int:
    """A classic-BPF interpreter for the instructions BPF_DNS_SNI uses — the self-test runs the very
    program the kernel gets against real packets, so a wrong jump offset fails here, not on a server."""
    a = x = 0
    pc = 0
    n = len(prog)
    while pc < n:
        code, jt, jf, k = prog[pc]
        pc += 1
        try:
            if code == 0x30:
                a = pkt[k]
            elif code == 0x28:
                a = struct.unpack_from(">H", pkt, k)[0]
            elif code == 0x20:
                a = struct.unpack_from(">I", pkt, k)[0]
            elif code == 0x50:
                a = pkt[x + k]
            elif code == 0x48:
                a = struct.unpack_from(">H", pkt, x + k)[0]
            elif code == 0xB1:
                x = 4 * (pkt[k] & 0x0F)
            elif code == 0x15:
                pc += jt if a == k else jf
            elif code == 0x45:
                pc += jt if a & k else jf
            elif code == 0x54:
                a &= k
            elif code == 0x74:
                a >>= k
            elif code == 0x0C:
                a = (a + x) & 0xFFFFFFFF
            elif code == 0x07:
                x = a
            elif code == 0x06:
                return k
            else:
                raise ValueError(f"opcode {code:#x} not in the interpreter")
        except (IndexError, struct.error):
            return 0                # the kernel returns 0 on a load past the packet's end
    return 0


# ── traefik access log ───────────────────────────────────────────────────────────────────────────
# The client field is ONE address — or, for a peer in the edge's trusted intermediaries (v040-113), the X-Forwarded-For
# that peer sent, as traefik:v3.3 writes it: «203.0.113.66, 198.51.100.7 - - [...» (measured 2026-11-25). See edge_client.
# The field's items exclude the comma itself, so it splits one way only: `\S+(?:,\s*\S+)*` backtracked
# exponentially on `1,1,1,…` (22 commas: 15 s, holding the interpreter lock — reader 9); this one is linear (8000
# commas: 14 ms) and costs 4.7 µs a line against 4.2. An empty item (`a,, b`, `,b`) is read too, as Go's walk
# reads it (reader 10).
_CLF = re.compile(
    r'^(?P<ip>[^\s,]+(?:,\s*[^\s,]*)*|(?:,\s*[^\s,]*)+)\s+-\s+(?P<user>\S+)\s+\[(?P<ts>[^\]]+)\]\s+'
    r'"(?P<method>\S+)\s+(?P<path>[^"]*?)\s+(?P<proto>[^"]+)"\s+'
    r'(?P<status>\d+)\s+(?P<bytes>\d+|-)\s+'
    r'"(?P<referer>[^"]*)"\s+"(?P<ua>[^"]*)"\s+'
    r'(?P<rcount>\d+)\s+"(?P<router>[^"]*)"\s+"(?P<svcurl>[^"]*)"\s+'
    r'(?P<dur>\d+)ms\s*$'
)


# What an address bar carries that is a key, not a page (0.4 v040-108): the one-time codes of the sign-in
# (`dgo_code`, the first-run, invitation and door `code`, the hand-off `state`/`st`), and the tokens that ARE the
# page — a signer's link (`/s/<token>`), a shared file (`/file/d/<id>`), a shared screen (`/share/<id>`). The
# access log and `hit.path` keep them three days and show them to whoever reads the screen; they are stored
# blacked out (`…`), and every count stays as it was.
_SECRET_QUERY = re.compile(r"([?&](?:dgo_code|code|state|st|token|key|secret|password|access_token)=)[^&#\s]*", re.I)
_SECRET_PATH = re.compile(r"(/(?:s|share|file/d)/)[^/?#\s]+")


def redact_path(path: str) -> str:
    """A request path with its codes and tokens blacked out (the shape, the app and the counts unchanged)."""
    if not path:
        return path
    return _SECRET_PATH.sub(r"\1…", _SECRET_QUERY.sub(r"\1…", path))


# ── the browser's FAMILY, never its string (EXU-157) ──────────────────────────────────────────────
# The edge keeps the User-Agent header in its access log so that «sent to sign in» can be told apart: a
# Telegram in-app browser from the person's own Chrome. A full User-Agent is a fingerprint (versions, device
# model, build), so it is reduced HERE, before anything is stored, to the family the question needs — the
# app or browser and the system, never a version. "-" (the edge kept no header) stays "-".
_UA_TOOLS = (("curl/", "curl"), ("wget", "wget"), ("python-requests", "python"), ("python-urllib", "python"),
             ("aiohttp", "python"), ("httpx", "python"), ("go-http-client", "go"), ("okhttp", "okhttp"),
             ("node-fetch", "node"), ("undici", "node"), ("axios", "node"), ("postmanruntime", "postman"))
_UA_BOTS = ("bot", "crawler", "spider", "zgrab", "masscan", "nmap", "censys", "expanse", "scanner", "nuclei")


def _ua_system(u: str) -> str:
    if "android" in u:
        return "Android"
    if "iphone" in u or "ipad" in u or "ipod" in u:
        return "iOS"
    if "cros" in u:
        return "ChromeOS"
    if "windows" in u:
        return "Windows"
    if "macintosh" in u or "mac os x" in u:
        return "macOS"
    if "linux" in u:
        return "Linux"
    return ""


def ua_family(ua: str) -> str:
    """A User-Agent → its family: «Chrome Android», «Telegram Android», «WebView iOS», «Safari iOS», «curl»,
    «bot», «other». Never a version or a device. "" stays "", "-" stays "-"."""
    if not ua or ua == "-":
        return ua or ""
    u = ua.lower()
    for mark, name in _UA_TOOLS:
        if u.startswith(mark) or (mark in u and "mozilla" not in u):
            return name
    if any(b in u for b in _UA_BOTS):
        return "bot"
    if "mozilla" not in u:
        return "other"
    system = _ua_system(u)
    if "telegram" in u:
        app = "Telegram"
    elif "fban" in u or "fbav" in u or "instagram" in u:
        app = "Facebook/Instagram"
    elif "headlesschrome" in u:
        app = "Headless Chrome"
    elif "; wv)" in u:
        app = "WebView"
    elif "edg/" in u or "edga/" in u or "edgios/" in u:
        app = "Edge"
    elif "opr/" in u:
        app = "Opera"
    elif "samsungbrowser/" in u:
        app = "Samsung Internet"
    elif "firefox/" in u or "fxios/" in u:
        app = "Firefox"
    elif "crios/" in u or "chrome/" in u:
        app = "Chrome"
    elif system == "iOS" and "safari/" not in u:
        app = "WebView"            # an app's own page view on iOS (Telegram's included) names no Safari
    elif "safari/" in u:
        app = "Safari"
    else:
        app = "other"
    return f"{app} {system}".strip()


def clf_line(line: str) -> dict | None:
    """A traefik access-log line → {ts, ip, method, path, status, bytes, ms, ua, referer, router, host, user}.

    Reads both shapes traefik writes: the default common-log format (what every office runs today)
    and `--accesslog.format=json` (RequestHost and kept headers). `ts` is epoch seconds. `ua` is the
    browser's family (ua_family), never the header itself."""
    line = line.strip()
    if not line:
        return None
    if line[0] == "{":
        try:
            d = json.loads(line)
        except ValueError:
            return None
        if "ClientHost" not in d:
            return None
        ts = _iso_ts(d.get("StartUTC") or d.get("time"))
        return {
            "ts": ts, "ip": edge_client(d.get("ClientHost") or ""), "method": d.get("RequestMethod") or "",
            "path": redact_path(d.get("RequestPath") or "")[:400], "status": int(d.get("DownstreamStatus") or 0),
            "bytes": int(d.get("DownstreamContentSize") or 0), "ms": int((d.get("Duration") or 0) / 1e6),
            "ua": ua_family(d.get("request_User-Agent") or ""), "referer": redact_path(d.get("request_Referer") or "")[:200],
            "router": d.get("RouterName") or "", "host": (d.get("RequestHost") or "").lower(),
            "user": d.get("request_X-Authentik-Username") or "",
        }
    m = _CLF.match(line)
    if not m:
        return None
    try:
        ts = datetime.strptime(m.group("ts"), "%d/%b/%Y:%H:%M:%S %z").timestamp()
    except ValueError:
        return None
    user = m.group("user")
    return {
        "ts": ts, "ip": edge_client(m.group("ip")), "method": m.group("method"), "path": redact_path(m.group("path"))[:400],
        "status": int(m.group("status")), "bytes": 0 if m.group("bytes") == "-" else int(m.group("bytes")),
        "ms": int(m.group("dur")), "ua": ua_family(m.group("ua")), "referer": redact_path(m.group("referer"))[:200],
        "router": m.group("router") if m.group("router") != "-" else "", "host": "",
        "user": "" if user == "-" else user,
    }


def _iso_ts(v):
    if not v:
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def docker_ts(prefix: str) -> float | None:
    """The RFC 3339 nano timestamp docker puts in front of a log line → epoch seconds."""
    try:
        base, _, frac = prefix.rstrip("Z").partition(".")
        t = datetime.strptime(base, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        return t + (float("0." + frac[:6]) if frac else 0.0)
    except ValueError:
        return None


# ── traefik's own lines about certificates ──────────────────────────────────────────────────────
# Let's Encrypt's validation is NOT in the edge's ACCESS log: traefik 3.3 answers
# `/.well-known/acme-challenge/…` from its internal ACME handler and writes no access line for it
# (measured on the HP, 2026-11-09: the request answered 404 and the access log had nothing). What it
# does write is the provider's own line on stdout —
#   ERR  Cannot retrieve the ACME challenge for console.localhost (token "…")  providerName=acme
#   ERR  Unable to obtain ACME certificate for domains … error="… 400 :: POST :: https://acme-v02…
# — and the app tails that same stream. Until DGO-1597 those lines were dropped, so a renewal that was
# failing (three domains on Exampleu) was invisible. They are coloured (ANSI) and logfmt-shaped.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_ACME_WORDS = ("acme", "challenge", "certificate")
_LOG_TAG = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z?\s+(?P<level>TRC|DBG|INF|WRN|ERR|FTL)\s+(?P<msg>.*)$")
_PROVIDER = re.compile(r"providerName=(?P<provider>[^\s\]]+)")


def traefik_acme(line: str) -> dict | None:
    """A traefik line about a certificate → {level, message, provider, domain, token}, or None.

    Only the certificate provider's lines: an access-log line is `clf_line`'s, and every other message
    traefik writes is none of this app's business.
    """
    text = _ANSI.sub("", line or "").strip()
    m = _LOG_TAG.match(text)
    if not m:
        return None
    msg = m.group("msg").strip()
    low = msg.lower()
    if not any(w in low for w in _ACME_WORDS):
        return None
    if "acme" not in low and "providerName=acme" not in text:
        return None
    provider = _PROVIDER.search(text)
    domain = re.search(r"for (?:domains )?(?:\[)?([a-z0-9*.-]+\.[a-z]{2,})", low)
    token = re.search(r'token\s+"?([^"\s\]]+)', low)
    return {"level": {"TRC": "info", "DBG": "info", "INF": "info", "WRN": "warn", "ERR": "error", "FTL": "error"}[m.group("level")],
            "message": msg[:300], "provider": (provider.group("provider") if provider else ""),
            "domain": (domain.group(1) if domain else ""), "token": (token.group(1) if token else "")}


# ── sshd ─────────────────────────────────────────────────────────────────────────────────────────
# The PORT is captured in every rule on purpose. One attempt at one connection is written by sshd as
# TWO lines — «Invalid user x from 93.184.216.3 port 51234» and then «Failed password for invalid user x from
# 93.184.216.3 port 51234 ssh2» (or «Connection closed by invalid user …») — and both carry the same port
# because they are the same socket. Measured 2026-11-09 (DGO-1590): without it one attempt counted twice,
# so the sshd jail's 5 failures were really 2½ attempts and every try showed twice on the screen.
# `how` also carries the REASON of a failure (invalid-user, the method it tried, preauth): the item asks
# that every failed sign-in is itemized with its source and its reason, and a row that says «fail» only
# is not itemized.
_SSH_RULES = [
    ("ok", re.compile(r"^Accepted (?P<how>\S+) for (?P<user>\S+) from (?P<ip>\S+) port (?P<port>\d+)(?: ssh2(?:: (?P<keytype>\S+) (?P<fp>SHA256:\S+))?)?")),
    ("fail", re.compile(r"^Invalid user (?P<user>\S*) from (?P<ip>\S+) port (?P<port>\d+)")),
    ("fail", re.compile(r"^Failed (?P<how>\S+) for (?:invalid user )?(?P<user>\S+) from (?P<ip>\S+) port (?P<port>\d+)")),
    ("fail", re.compile(r"^Connection closed by (?P<how>authenticating|invalid) user (?P<user>\S*) (?P<ip>\S+) port (?P<port>\d+) \[preauth\]")),
    ("fail", re.compile(r"^Disconnected from (?P<how>authenticating|invalid) user (?P<user>\S*) (?P<ip>\S+) port (?P<port>\d+) \[preauth\]")),
    ("fail", re.compile(r"^banner exchange: Connection from (?P<ip>\S+) port (?P<port>\d+): invalid format")),
    ("fail", re.compile(r"^Unable to negotiate with (?P<ip>\S+) port (?P<port>\d+)")),
    ("probe", re.compile(r"^Connection closed by (?P<ip>\S+) port (?P<port>\d+) \[preauth\]")),
    ("probe", re.compile(r"^Connection closed by (?P<ip>\S+) port (?P<port>\d+)$")),
]
#: The reason for the lines that name none themselves — they say it in what they lead with.
_SSH_DEFAULT_HOW = (("Invalid user", "invalid-user"), ("banner exchange", "banner"),
                    ("Unable to negotiate", "protocol"), ("Connection closed by", "preauth"),
                    ("Disconnected from", "preauth"))


#: THE PROVIDER'S HAND INSIDE THE MACHINE (DGO-1646). The QEMU guest agent runs what the hypervisor sends
#: it, as root, and it never crosses the network, so no flow or edge log can show it. It does write each
#: call to the journal. Measured on Hostinger's servers on 2026-11-09:
#:   - an hourly telemetry script written into /, run and deleted (`guest-file-open … mode: w`, then
#:     `guest-exec called: "… /.hstgr-…usage-telemetry.py"`);
#:   - a listing of every process's command line;
#:   - fstrim and the disk's provisioning mode;
#:   - a freeze for snapshots.
#: What QEMU's agent writes is what it logs (qga/commands-posix.c): exec with its command line, and file-open
#: with the path and the mode. It writes nothing for setting a password or for the SSH-key calls, so no
#: rule here pretends to catch those. Watching the files they change is the auditd item (DGO-1659).
_QGA_EXEC = re.compile(r'^info: guest-exec called: "(?P<d>.*)"\s*$', re.S)
_QGA_FILE = re.compile(r"^info: guest-file-open called, filepath: (?P<d>.+?), mode: (?P<m>\S+)\s*$", re.S)
_QGA_FREEZE = re.compile(r"^info: guest-fsfreeze(?:-freeze)? called(?P<d>.*)$", re.S)
#: A sign-in at the console (the provider's VNC or serial screen), which never passes through sshd. ONE
#: line per sign-in: util-linux writes «ROOT LOGIN ON tty1», shadow writes «ROOT LOGIN  on '/dev/tty1'»;
#: both also write a pam_unix line, which is not counted, so a sign-in is never counted twice.
_CONSOLE = re.compile(r"^(?:ROOT LOGIN|LOGIN)\s+on\s+'?(?:/dev/)?(?P<tty>[^\s']+)'?(?:\s+by\s+'?(?P<user>[^\s']+)'?)?",
                      re.I)
#: what may never be shown or kept of a command line: a value after `=`, a long token, a quoted string
_SECRETISH = re.compile(r"(=)\S+|\b[A-Za-z0-9+/_-]{24,}={0,2}\b|'[^']{8,}'|\"[^\"]{8,}\"")


def redact(cmd: str) -> str:
    """A command line as the screen may show it: what ran, without any value that could be a secret."""
    return _SECRETISH.sub(lambda m: (m.group(1) or "") + "…", " ".join(cmd.split()))[:300]


def provider_message(msg: str) -> dict | None:
    """One line of the guest agent's journal as {op, detail}; None for a line that is not a call. A
    file opened with w, a or + is a write; r alone is a read."""
    msg = msg.strip()
    m = _QGA_EXEC.match(msg)
    if m:
        return {"op": "exec", "detail": redact(m.group("d"))}
    m = _QGA_FILE.match(msg)
    if m:
        write = any(c in m.group("m") for c in "wa+")
        return {"op": "file-write" if write else "file-read", "detail": m.group("d")[:300]}
    m = _QGA_FREEZE.match(msg)
    if m:
        return {"op": "freeze", "detail": ""}
    return None


def console_message(msg: str) -> dict | None:
    """One line of login(1) as {tty, user}; None for a line that is not a sign-in."""
    m = _CONSOLE.match(msg.strip())
    if not m:
        return None
    return {"tty": m.group("tty") or "", "user": m.group("user") or "root"}


def sshd_message(msg: str) -> dict | None:
    text = msg.strip()
    for verdict, rx in _SSH_RULES:
        m = rx.match(text)
        if m:
            g = m.groupdict()
            ip = g.get("ip") or ""
            try:
                ipaddress.ip_address(ip)
            except ValueError:
                return None
            how = g.get("how") or next((v for k, v in _SSH_DEFAULT_HOW if text.startswith(k)), "")
            try:
                port = int(g.get("port") or 0)
            except ValueError:
                port = 0
            return {"verdict": verdict, "ip": ip, "user": g.get("user") or "", "how": how,
                    "fp": g.get("fp") or "", "port": port}
    return None


# ── authentik ────────────────────────────────────────────────────────────────────────────────────
AUTH_ACTIONS = ("login", "login_failed", "logout", "suspicious_request")


def authentik_event(line: str) -> dict | None:
    line = line.strip()
    if not line.startswith("{") or '"action"' not in line:
        return None
    try:
        d = json.loads(line)
    except ValueError:
        return None
    action = d.get("action")
    if action not in AUTH_ACTIONS:
        return None
    user = d.get("user") or {}
    ctx = d.get("context") or {}
    username = user.get("username") if isinstance(user, dict) else ""
    if not username and isinstance(ctx, dict):
        username = ctx.get("username") or ""
    return {"ts": _iso_ts(d.get("timestamp")), "action": action, "ip": d.get("client_ip") or "",
            "user": username or "", "how": (ctx.get("auth_method") if isinstance(ctx, dict) else "") or ""}


# ── forward-auth (r030-002) ──────────────────────────────────────────────────────────────────────
# Its own lines, one per event, the name and the address and never a password
# (platform-base/forward-auth/handlers.go, setup.go): `forward-auth: signed in: user="…" ip="…"`.
# Go's %q quotes both, so a value is a quoted string with backslash escapes.
_FA_EVENTS = (
    ("signed in:", "login", "password"),
    ("sign-in failed:", "login_failed", "password"),
    ("sign-in refused,", "login_failed", "blocked"),
    ("signed out:", "logout", ""),
    ("first-run setup done:", "login", "setup"),
    ("first-run setup refused,", "login_failed", "setup"),
    # an invited person's first sign-in (invite.go): their address joins the access list like any sign-in's
    ("invitation accepted:", "login", "invite"),
    # a wrong door code (device.go, v040-107): a guess, counted by the jails like a failed sign-in
    ("door code refused:", "login_failed", "door"),
)
_FA_FIELD = re.compile(r'\b(user|owner|ip|host)="((?:[^"\\]|\\.)*)"')

# The address gate's lines (forward-auth access.go, 0.4 v040-106/108): `access refused: ip="…" host="…"`,
# `access would-refuse: ip="…" host="…" (observe mode)`, `access request: ip="…"`. One per address in ten
# minutes, said by forward-auth itself.
_FA_GATE = (("access refused:", "refused"), ("access would-refuse:", "would"), ("access request:", "request"))


def forward_auth_use(line: str) -> dict | None:
    """`forward-auth: use: user="…" host="…" ip="…"` — a minute of a signed-in person's use of a host (handlers.go
    noteUse, v040-117)."""
    i = line.find("forward-auth: use: ")
    if i < 0:
        return None
    f = {k: v.replace('\\"', '"').replace("\\\\", "\\") for k, v in _FA_FIELD.findall(line[i:])}
    if not f.get("user") or not f.get("host"):
        return None
    return {"user": f["user"], "host": f["host"], "ip": f.get("ip") or ""}


_FA_LIST = re.compile(r"forward-auth: access: mode (observe|enforce), (\d+) nets")
_FA_NO_LIST = ("forward-auth: access: no list at", "no address gate until it is back", "was not rewritten",
               "no address gate until it does")


def forward_auth_gate_state(line: str) -> dict | None:
    """What forward-auth said of its list (access.go): `access: mode observe, 12 nets …` → {"mode", "nets"};
    a list it has not, lost or found past its end → {"mode": "none"}. The proof the gate runs (v040-109)."""
    if "forward-auth: access:" not in line:
        return None
    m = _FA_LIST.search(line)
    if m:
        return {"mode": m.group(1), "nets": int(m.group(2))}
    if any(s in line for s in _FA_NO_LIST):
        return {"mode": "none", "nets": 0}
    return None


def forward_auth_gate(line: str) -> dict | None:
    i = line.find("forward-auth: ")
    if i < 0:
        return None
    rest = line[i + len("forward-auth: "):]
    hit = next((g for g in _FA_GATE if rest.startswith(g[0])), None)
    if not hit:
        return None
    f = {k: v.replace('\\"', '"').replace("\\\\", "\\") for k, v in _FA_FIELD.findall(rest)}
    if f.get("ip") != UNKNOWN_CLIENT:            # forward-auth's word for a hop that is no address: counted too
        try:
            ipaddress.ip_address(f.get("ip") or "")
        except ValueError:
            return None
    return {"kind": hit[1], "ip": f["ip"], "host": (f.get("host") or "")[:120]}


def forward_auth_event(line: str) -> dict | None:
    i = line.find("forward-auth: ")
    if i < 0:
        return None
    rest = line[i + len("forward-auth: "):]
    hit = next((e for e in _FA_EVENTS if rest.startswith(e[0])), None)
    if not hit:
        return None
    f = {k: v.replace('\\"', '"').replace("\\\\", "\\") for k, v in _FA_FIELD.findall(rest)}
    ip = f.get("ip") or ""
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        return None
    # no timestamp of its own here: the log's prefix is the container's local clock, and the caller
    # has the engine's own (docker's) for the line
    return {"ts": None, "action": hit[1], "ip": ip, "user": f.get("user") or f.get("owner") or "",
            "how": hit[2]}


# ── address classes ──────────────────────────────────────────────────────────────────────────────
_CGNAT = ipaddress.ip_network("100.64.0.0/10")

# ── the client behind the edge, as forward-auth reads it (limit.go clientIP, v040-113) ─────────────
#: forward-auth's word for a request whose X-Forwarded-For has a hop that is no address
UNKNOWN_CLIENT = "unknown"
#: what forward-auth's notOnTheInternet (access.go) passes unjudged — Go's IsPrivate, loopback, link-local
#: unicast, unspecified, and the carrier range; NOT Python's is_global, which also spares 192.0.0.0/24,
#: 198.18/15, Teredo 2001::/32 and more (reader 8 of round 5: the screen's guard and the gate must agree)
_GO_PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))


def _addr(ip: str):
    """An address as forward-auth would judge it: an IPv4-mapped IPv6 address is its IPv4 one; None if not one."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return a.ipv4_mapped if a.version == 6 and a.ipv4_mapped else a


def not_on_the_internet(ip: str) -> bool:
    """forward-auth's notOnTheInternet, exactly: an address the address gate never judges."""
    a = _addr(ip)
    if a is None:
        return False
    if a.is_loopback or a.is_link_local or a.is_unspecified:   # 127/8 ::1 · 169.254/16 fe80::/10 · 0.0.0.0 ::
        return True
    return any(a.version == n.version and a in n for n in _GO_PRIVATE) or (a.version == 4 and a in _CGNAT)


#: an entry as Go's ParseCIDR / ParseIP take it: an address, or an address and a prefix length — never Python's
#: netmask or hostmask forms (`10.0.0.0/255.0.0.0`), which Go refuses (reader 9: the two would trust different hops)
_NET_ENTRY = re.compile(r"[0-9A-Fa-f:.]+(?:/\d{1,3})?")


def trusted_nets(raw: str, refused: list | None = None) -> list:
    """EDGE_TRUSTED_PROXIES as forward-auth reads it (limit.go trustedNets): addresses or ranges, comma-separated;
    one wider than an IPv4 /8 or an IPv6 /16 is dropped (an IPv4-mapped range measured as the IPv4 one it holds).
    What is dropped is appended to `refused` — the edge (traefik) takes the list as written, so a dropped entry is
    one the edge trusts and the gate does not: the app says so (app.py boot)."""
    out = []
    for item in (raw or "").split(","):
        item = item.strip()
        if not item:
            continue
        n = None
        if _NET_ENTRY.fullmatch(item):
            try:
                n = ipaddress.ip_network(item, strict=False)
            except ValueError:
                n = None
        if n is not None and n.version == 6 and n.network_address.ipv4_mapped is not None:
            n = (ipaddress.ip_network(f"{n.network_address.ipv4_mapped}/{n.prefixlen - 96}", strict=False)
                 if n.prefixlen >= 96 else None)       # wider than the mapped /96: every IPv4 address and more
        if n is None or n.prefixlen < (8 if n.version == 4 else 16):
            if refused is not None:
                refused.append(item)
            continue
        out.append(n)
    return out


def _go_host(h: str) -> str | None:
    """Go's net.SplitHostPort, its host part — or None where Go refuses (no port, too many colons, a stray bracket)."""
    i = h.rfind(":")
    if i < 0:
        return None
    j = k = 0
    if h.startswith("["):
        end = h.find("]")
        if end < 0 or end + 1 == len(h) or end + 1 != i:
            return None
        host, j, k = h[1:end], 1, end + 1
    else:
        host = h[:i]
        if ":" in host:
            return None
    if "[" in h[j:] or "]" in h[k:]:
        return None
    return host


def hop_addr(hop: str) -> str:
    """One X-Forwarded-For hop as an address in canonical form (port, brackets, zone dropped; IPv4-mapped as IPv4),
    or "" when it is none — limit.go hopAddr, step by step: SplitHostPort, trim the brackets, cut the zone, parse.
    (Python's ipaddress, like Go's netip, refuses an IPv4 octet with a leading zero.)"""
    h = (hop or "").strip()
    host = _go_host(h)
    if host is not None:
        h = host
    h = h.removeprefix("[").removesuffix("]").split("%")[0]
    a = _addr(h)
    return str(a) if a is not None else ""


#: EDGE_TRUSTED_PROXIES as this app reads it (SECURITY_TRUSTED_PROXIES): set once at start
EDGE_TRUSTED = []


def edge_client(field: str) -> str:
    """The client of an edge access-log line, in canonical form. traefik writes the socket's peer — or, for a peer
    in its trusted intermediaries, the FIRST X-Forwarded-For line that peer sent (the peer itself not in it): then
    the right-most hop no trusted one vouches for, as forward-auth judges it. Without this, every line through a
    trusted proxy failed to parse and was dropped (2026-11-25, traefik:v3.3). Only the first header LINE reaches the
    log: an intermediary that adds its hop as a line of its own leaves the log a line the visitor wrote — so with
    intermediaries set, the edge's lines do not feed the jails (app.py ingest_hits)."""
    if not field:
        return ""
    if "," not in field and ":" not in field:
        return field                     # a bare IPv4 address, as traefik writes a direct client: already canonical
    return client_of([field], "", EDGE_TRUSTED)


def client_of(xff: list, peer: str, trusted: list) -> str:
    """The address a request came from, as forward-auth judges it (limit.go clientIP): the right-most
    X-Forwarded-For hop that is not a trusted intermediary, every header line read; a hop that is no address →
    UNKNOWN_CLIENT; no header → the socket's peer."""
    joined = ",".join(xff or [])
    if joined.strip():
        hops = joined.split(",")
        for i in range(len(hops) - 1, -1, -1):
            ip = hop_addr(hops[i])
            if not ip:
                return UNKNOWN_CLIENT
            a = ipaddress.ip_address(ip)
            if i == 0 or not any(a.version == n.version and a in n for n in trusted):
                return ip
    return peer or ""


def is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 4 and a in _CGNAT:
        return False
    return a.is_global
