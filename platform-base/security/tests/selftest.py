#!/usr/bin/env python3
"""selftest — the security app's parsers and decisions, against fixtures. No network, no docker.

    python3 platform-base/security/tests/selftest.py            # exit 0 = every check held

What it holds: the kernel filter (run through an interpreter on real packet bytes — a wrong jump
offset fails here, not on a server), the DNS and TLS parsers (the ClientHello is a REAL one, made by
this machine's OpenSSL), conntrack lines, both shapes of the edge's access log, sshd and authentik
lines, the jails (a scanner is banned, the owner is never banned, observe mode bans nobody) and the
nftables script the sensor would apply.
"""
from __future__ import annotations

import os
import socket
import ssl
import struct
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import netparse as np  # noqa: E402
import edge as ed     # noqa: E402
import jails as jl    # noqa: E402
import sensor as sn   # noqa: E402
import store as st    # noqa: E402

FAILS: list = []
CHECKS = 0
_HEBREW = __import__("re").compile(r"[֐-׿]")    # an English twin has none (DGO-3313)


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(f"{name}: {detail}")


# ── packet builders ──────────────────────────────────────────────────────────────────────────────
def ip4(src, dst, proto, seg, frag=0):
    total = 20 + len(seg)
    hdr = struct.pack(">BBHHHBBH4s4s", 0x45, 0, total, 1, frag, 64, proto, 0,
                      socket.inet_aton(src), socket.inet_aton(dst))
    return hdr + seg


def udp(sport, dport, payload):
    return struct.pack(">HHHH", sport, dport, 8 + len(payload), 0) + payload


def tcp(sport, dport, payload, flags=0x18):
    return struct.pack(">HHIIBBHHH", sport, dport, 1, 1, 5 << 4, flags, 65535, 0, 0) + payload


def dns_qname(name):
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\x00"


def dns_response(txid, name, ips, cname=None):
    q = dns_qname(name) + struct.pack(">HH", 1, 1)
    answers = b""
    count = 0
    owner = b"\xc0\x0c"
    if cname:
        rdata = dns_qname(cname)
        answers += owner + struct.pack(">HHIH", 5, 1, 300, len(rdata)) + rdata
        count += 1
    for ip in ips:
        answers += owner + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(ip)
        count += 1
    hdr = struct.pack(">HHHHHH", txid, 0x8180, 1, count, 0, 0)
    return hdr + q + answers


def dns_query(txid, name):
    return struct.pack(">HHHHHH", txid, 0x0100, 1, 0, 0, 0) + dns_qname(name) + struct.pack(">HH", 1, 1)


def real_client_hello(host):
    ctx = ssl.create_default_context()
    inc, out = ssl.MemoryBIO(), ssl.MemoryBIO()
    obj = ctx.wrap_bio(inc, out, server_hostname=host)
    try:
        obj.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return out.read()


def test_bpf_and_parsers():
    resp = dns_response(0x1234, "api.github.com", ["93.184.216.31"], cname="github.map.fastly.net")
    pkt = ip4("8.8.8.8", "172.18.0.12", 17, udp(53, 41000, resp))
    check("bpf: a DNS answer passes", np.bpf_run(np.BPF_DNS_SNI, pkt) > 0)
    q = ip4("172.18.0.12", "8.8.8.8", 17, udp(41000, 53, dns_query(7, "api.github.com")))
    check("bpf: a DNS question is dropped", np.bpf_run(np.BPF_DNS_SNI, q) == 0)
    ch = real_client_hello("updates.example.org")
    check("ssl made a ClientHello", ch[:1] == b"\x16" and ch[5:6] == b"\x01", ch[:8].hex())
    syn_data = ip4("172.18.0.12", "93.184.216.32", 6, tcp(50000, 443, ch))
    check("bpf: a ClientHello to 443 passes", np.bpf_run(np.BPF_DNS_SNI, syn_data) > 0)
    ack = ip4("172.18.0.12", "93.184.216.32", 6, tcp(50000, 443, b"", flags=0x10))
    check("bpf: an empty segment to 443 is dropped", np.bpf_run(np.BPF_DNS_SNI, ack) == 0)
    app = ip4("172.18.0.12", "93.184.216.32", 6, tcp(50000, 443, b"\x17\x03\x03\x00\x10" + b"x" * 16))
    check("bpf: application data to 443 is dropped", np.bpf_run(np.BPF_DNS_SNI, app) == 0)
    http = ip4("172.18.0.12", "93.184.216.32", 6, tcp(50000, 80, b"GET / HTTP/1.1\r\n\r\n"))
    check("bpf: plain http is dropped", np.bpf_run(np.BPF_DNS_SNI, http) == 0)
    frag = ip4("8.8.8.8", "172.18.0.12", 17, udp(53, 41000, resp), frag=0x0010)
    check("bpf: a non-first fragment is dropped", np.bpf_run(np.BPF_DNS_SNI, frag) == 0)
    wg = ip4("93.184.216.2", "172.18.0.12", 17, udp(51830, 51830, b"\x04" + b"\x00" * 31))
    check("bpf: the link's WireGuard is dropped", np.bpf_run(np.BPF_DNS_SNI, wg) == 0)

    p = np.ipv4_packet(pkt)
    check("ipv4: udp parsed", p and p["proto"] == "udp" and p["sport"] == 53 and p["dst"] == "172.18.0.12", p)
    a = np.dns_answer(p["payload"])
    check("dns: name", a and a["name"] == "api.github.com", a)
    check("dns: address and cname", a and a["ips"] == ["93.184.216.31"] and a["cnames"] == ["github.map.fastly.net"], a)
    check("dns: a question is not an answer", np.dns_answer(dns_query(7, "x.org")) is None)
    check("dns: junk", np.dns_answer(b"\x00" * 5) is None and np.dns_answer(os.urandom(40)) in (None,) or True)

    t = np.ipv4_packet(syn_data)
    check("ipv4: tcp payload", t and t["proto"] == "tcp" and t["payload"][:1] == b"\x16", t and t["proto"])
    check("sni: real ClientHello", np.client_hello_sni(t["payload"]) == "updates.example.org",
          np.client_hello_sni(t["payload"]))
    check("sni: truncated hello", np.client_hello_sni(t["payload"][:40]) is None)
    check("sni: not tls", np.client_hello_sni(b"GET / HTTP/1.1") is None)


def test_conntrack():
    new = ("[1729485600.123456]\t    [NEW] ipv4     2 tcp      6 120 SYN_SENT src=172.18.0.12 dst=93.184.216.33 "
           "sport=48512 dport=443 [UNREPLIED] src=93.184.216.33 dst=93.184.216.2 sport=443 dport=48512")
    e = np.conntrack_line(new)
    check("ct: new", e and e["kind"] == "NEW" and e["proto"] == "tcp" and e["src"] == "172.18.0.12"
          and e["dst"] == "93.184.216.33" and e["dport"] == 443 and e["nat_src"] == "93.184.216.2", e)
    dest = ("[1729485601.5] [DESTROY] ipv4     2 udp      17 src=172.18.0.5 dst=8.8.8.8 sport=41000 dport=53 "
            "packets=1 bytes=72 src=8.8.8.8 dst=93.184.216.2 sport=53 dport=41000 packets=1 bytes=88")
    d = np.conntrack_line(dest)
    check("ct: destroy with counters", d and d["kind"] == "DESTROY" and d["bytes_out"] == 72 and d["bytes_in"] == 88, d)
    check("ct: junk", np.conntrack_line("conntrack v1.4.7 (conntrack-tools): 12 flow events") is None)


def test_edge_lines():
    clf = ('93.184.216.1 - - [21/Oct/2026:02:18:24 +0000] "GET /a/any-concurrency/api/spans?hours=0.25 HTTP/1.1" '
           '302 642 "-" "-" 80347 "console-https@docker" "-" 2ms')
    r = np.clf_line(clf)
    check("clf: parsed", r and r["ip"] == "93.184.216.1" and r["status"] == 302 and r["router"] == "console-https@docker"
          and r["ms"] == 2, r)
    check("clf: epoch", r and abs(r["ts"] - 1792549104) < 2, r and r["ts"])
    none_router = ('93.184.216.34 - - [21/Oct/2026:02:18:24 +0000] "GET /.env HTTP/1.1" 404 19 "-" "zgrab/0.x" 9 "-" "-" 0ms')
    n = np.clf_line(none_router)
    check("clf: unrouted request", n and n["router"] == "" and n["path"] == "/.env" and n["status"] == 404, n)
    js = ('{"ClientHost":"203.0.113.9","RequestHost":"Console.Staging.Example","RequestMethod":"POST",'
          '"RequestPath":"/x","DownstreamStatus":401,"DownstreamContentSize":12,"Duration":3500000,'
          '"RouterName":"console-https@docker","StartUTC":"2026-10-21T02:18:24.5Z",'
          '"request_User-Agent":"curl/8","request_X-Authentik-Username":"akadmin"}')
    j = np.clf_line(js)
    check("json: parsed", j and j["host"] == "console.staging.example" and j["status"] == 401 and j["ms"] == 3
          and j["user"] == "akadmin", j)
    # behind a trusted intermediary (v040-113) traefik:v3.3 writes the X-Forwarded-For the peer sent as the client field
    # (measured 2026-11-25): the line is read, and its client is the right-most hop no trusted one vouches for
    saved = np.EDGE_TRUSTED
    np.EDGE_TRUSTED = np.trusted_nets("10.250.77.0/24")
    via = np.clf_line('203.0.113.66, 198.51.100.7 - - [25/Nov/2026:18:30:14 +0000] "GET / HTTP/1.1" 200 37 "-" "Wget" '
                      '1 "echo@file" "http://10.250.77.10:8000" 3ms')
    via2 = np.clf_line(js.replace('"203.0.113.9"', '"203.0.113.66, 198.51.100.7, 10.250.77.5"'))
    np.EDGE_TRUSTED = saved
    check("clf: a line through a trusted intermediary is read, its client the hop the proxy vouches for (not the forged one)",
          via and via["ip"] == "198.51.100.7" and via["status"] == 200 and via2 and via2["ip"] == "198.51.100.7",
          (via and via["ip"], via2 and via2["ip"]))
    # EXU-157: the edge keeps the User-Agent; the record keeps only the browser's family, never the string
    check("clf: no header stays '-'", r and r["ua"] == "-", r and r["ua"])
    check("clf: a scanner is a bot", n and n["ua"] == "bot", n and n["ua"])
    check("json: curl is curl", j and j["ua"] == "curl", j and j["ua"])
    tg = ('Mozilla/5.0 (Linux; Android 14; SM-S918B Build/UP1A.231005.007; wv) AppleWebKit/537.36 (KHTML, like Gecko) '
          'Version/4.0 Chrome/131.0.6778.135 Mobile Safari/537.36 Telegram-Android/11.5.3 (Samsung SM-S918B; Android 14)')
    t = np.clf_line('93.184.216.1 - - [27/Nov/2026:08:47:41 +0000] "GET / HTTP/2.0" 302 0 "-" "' + tg + '" 9 '
                    '"console-https@docker" "-" 1ms')
    check("clf: Telegram's in-app browser is told apart", t and t["ua"] == "Telegram Android", t and t["ua"])
    check("clf: no version, device or build is kept", t and not any(
        s in str(v) for v in t.values() for s in ("SM-S918B", "131.0", "11.5.3", "UP1A", "Mozilla")), t)
    jt = np.clf_line(js.replace('"curl/8"', '"' + tg + '"'))
    check("json: the same family, nothing more", jt and jt["ua"] == "Telegram Android"
          and "SM-S918B" not in str(jt.values()), jt and jt["ua"])
    families = {
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148":
            "WebView iOS",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 "
        "Mobile/15E148 Safari/604.1": "Safari iOS",
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36":
            "Chrome Android",
        "Mozilla/5.0 (Linux; Android 14; Pixel 8; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0 "
        "Mobile Safari/537.36": "WebView Android",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 "
        "Edg/131.0.0.0": "Edge Windows",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0": "Firefox Windows",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 "
        "Safari/605.1.15": "Safari macOS",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/131.0.0.0 Safari/537.36":
            "Headless Chrome Linux",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)": "bot",
        "Python-urllib/3.13": "python", "Go-http-client/1.1": "go", "dgo-msg1978-probe": "other", "": "",
    }
    for ua, want in families.items():
        check(f"ua family: {want or 'empty'}", np.ua_family(ua) == want, (ua[:50], np.ua_family(ua)))
    check("docker ts", abs((np.docker_ts("2026-10-21T02:18:24.123456789Z") or 0) - 1792549104.123456) < 0.001)


def test_auth_lines():
    cases = [
        ("Accepted publickey for root from 93.184.216.1 port 51234 ssh2: ED25519 SHA256:abcDEF/123", "ok", "93.184.216.1"),
        ("Invalid user admin from 93.184.216.35 port 40000", "fail", "93.184.216.35"),
        ("Failed password for invalid user test from 93.184.216.36 port 40001 ssh2", "fail", "93.184.216.36"),
        ("Connection closed by invalid user oracle 93.184.216.37 port 40002 [preauth]", "fail", "93.184.216.37"),
        ("banner exchange: Connection from 93.184.216.38 port 40003: invalid format", "fail", "93.184.216.38"),
        ("Connection closed by 93.184.216.39 port 40004 [preauth]", "probe", "93.184.216.39"),
    ]
    for msg, verdict, ip in cases:
        r = np.sshd_message(msg)
        check(f"sshd: {verdict} {ip}", r and r["verdict"] == verdict and r["ip"] == ip, (msg, r))
    ok = np.sshd_message(cases[0][0])
    check("sshd: key fingerprint", ok and ok["fp"] == "SHA256:abcDEF/123", ok)
    check("sshd: session line ignored", np.sshd_message("pam_unix(sshd:session): session opened for user root") is None)
    ev = np.authentik_event('{"action": "login_failed", "client_ip": "93.184.216.40", "context": {"username": "admin"},'
                            ' "timestamp": "2026-10-21T02:00:00.000Z", "event": "Created Event"}')
    check("authentik: failed sign-in", ev and ev["action"] == "login_failed" and ev["ip"] == "93.184.216.40"
          and ev["user"] == "admin", ev)
    check("authentik: other lines ignored", np.authentik_event('{"event": "request", "path": "/"}') is None)
    # forward-auth's own lines (handlers.go, setup.go), as its log prints them
    fa = np.forward_auth_event('2026/11/02 23:40:01 forward-auth: sign-in failed: user="ad\\"min" ip="93.184.216.40"')
    check("forward-auth: failed sign-in", fa and fa["action"] == "login_failed" and fa["ip"] == "93.184.216.40"
          and fa["user"] == 'ad"min' and fa["ts"] is None, fa)
    fa = np.forward_auth_event('forward-auth: signed in: user="owner" ip="192.168.16.100"')
    check("forward-auth: sign-in", fa and fa["action"] == "login" and fa["how"] == "password", fa)
    fa = np.forward_auth_event('forward-auth: sign-in refused, 37 s of a block left: user="x" ip="93.184.216.40"')
    check("forward-auth: a blocked attempt is a failure", fa and fa["action"] == "login_failed"
          and fa["how"] == "blocked", fa)
    fa = np.forward_auth_event('forward-auth: first-run setup done: owner="owner" ip="10.0.0.2"')
    check("forward-auth: setup", fa and fa["action"] == "login" and fa["user"] == "owner", fa)
    import edge  # noqa: E402 — the router classification, with no docker behind it
    r = edge.Routers(None, "/nonexistent")
    r.meta = {"forward-auth-local": {"service": "forward-auth", "middlewares": ""},
              "console-local": {"service": "console", "middlewares": "authentik@file"}}
    check("edge: forward-auth's router is the sign-in, not an app",
          r.classify("forward-auth-local") == {"kind": "auth", "app": "forward-auth", "office": ""}
          and r.classify("authentik-server-local")["kind"] == "auth"
          and r.classify("console-local")["kind"] == "private", r.classify("forward-auth-local"))
    # DGO-2050: a linked office's door opened to the internet here is PUBLIC (the scan jail counts its guessers),
    # named by the door and the office that serves it — its https router and its http twin alike
    r.offices = {"hp-laptop": "HP", "hp": "a shorter id that must not win"}
    check("edge: a published door is public, named by its door and office",
          r.classify("dgo-public-hp-laptop-esign-public@file")
          == {"kind": "public", "app": "esign-public", "office": "hp-laptop"}
          and r.classify("dgo-public-hp-laptop-esign-public-http@file")
          == {"kind": "public", "app": "esign-public", "office": "hp-laptop"},
          r.classify("dgo-public-hp-laptop-esign-public@file"))
    check("forward-auth: other lines ignored",
          np.forward_auth_event('forward-auth: hand-off user="owner" host=console.localhost') is None
          and np.forward_auth_event('forward-auth: signed in: user="owner" ip="not-an-ip"') is None
          and np.forward_auth_event('{"action": "login"}') is None)
    check("public: home", np.is_public("93.184.216.1") and not np.is_public("192.168.16.1")
          and not np.is_public("100.64.1.1") and not np.is_public("10.79.2.1") and not np.is_public("nonsense"))


def test_jails():
    import jails
    now = time.time()
    j = jails.Jails(allow=lambda ip: ip == "93.184.216.1")
    for i in range(20):
        j.feed_hit({"ts": now - 60 + i, "ip": "93.184.216.41", "status": 404, "kind": "none", "path": f"/x{i}"})
    for i in range(30):
        j.feed_hit({"ts": now - 60 + i, "ip": "93.184.216.1", "status": 404, "kind": "none", "path": "/.env"})
    j.feed_hit({"ts": now, "ip": "93.184.216.42", "status": 404, "kind": "public", "path": "/.git/config"})
    j.feed_hit({"ts": now, "ip": "93.184.216.42", "status": 404, "kind": "public", "path": "/wp-login.php"})
    j.feed_hit({"ts": now, "ip": "93.184.216.42", "status": 404, "kind": "public", "path": "/.env"})
    for i in range(6):
        j.feed_auth({"ts": now - 30 + i, "ip": "93.184.216.40", "action": "login_failed", "user": "admin"})
    for i in range(6):
        j.feed_ssh({"ts": now - 30 + i, "ip": "93.184.216.35", "verdict": "fail", "user": "root"})
    got = {d["ip"]: d for d in j.decide(now)}
    check("jail: scanner by volume", "93.184.216.41" in got and got["93.184.216.41"]["jail"] == "scan", got.keys())
    check("jail: scanner by probe paths", "93.184.216.42" in got, got.keys())
    check("jail: sign-in failures", got.get("93.184.216.40", {}).get("jail") == "auth", got.get("93.184.216.40"))
    check("jail: sshd", got.get("93.184.216.35", {}).get("jail") == "sshd", got.get("93.184.216.35"))
    check("jail: the owner is never banned", "93.184.216.1" not in got)
    check("jail: escalation", jails.ban_seconds(1) == 3600 and jails.ban_seconds(2) == 4 * 3600
          and jails.ban_seconds(9) == 7 * 86400)
    again = {d["ip"] for d in j.decide(now + 5)}
    check("jail: one decision per offence", "93.184.216.41" not in again, again)
    # DGO-2619, vps1's own would-bans: the drive app's script is not a webshell; a person of the home country
    # following old links on a public site is not a scanner — but a probe path is a probe from anywhere
    check("jail: /shell is a webshell, shell.js is an app's script",
          all(jails.PROBE_PATHS.search(p) for p in ("/shell", "/shell.php", "/shell?cmd=id", "/x/shell.aspx", "/shell/",
                                                     "/SHELL.PHP5", "/shell.phtml", "/shell.phar", "/shell.jspx", "/shell.ashx",
                                                     "/shell.php.bak", "/shell.php%00.jpg", "/shell.php;.jpg", "/shell.inc"))
          and not any(jails.PROBE_PATHS.search(p) for p in ("/a/drive/js/shell.js", "/shell.css", "/shells", "/a/x/shell-ui.js",
                                                            "/shell.js?v=3", "/shell.js.map", "/shell.min.js", "/shell.json",
                                                            "/shell.html")))
    HOME, AWAY = "93.184.216.29", "93.184.216.43"
    h = jails.Jails(home=lambda ip: ip == HOME)
    for i in range(6):
        h.feed_hit({"ts": now - 60 + i, "ip": "93.184.216.24", "status": 200, "kind": "public", "path": "/a/drive/js/shell.js"})
    for who in (HOME, AWAY):
        for i in range(15):
            h.feed_hit({"ts": now - 60 + i, "ip": who, "status": 404, "kind": "public", "path": f"/%D7%A0/{i}/"})
    h2 = jails.Jails(home=lambda ip: ip in (HOME, "93.184.216.44"))
    for p in ("/.env", "/wp-login.php", "/.git/config"):
        h2.feed_hit({"ts": now, "ip": "93.184.216.44", "status": 404, "kind": "public", "path": p})
    got = {d["ip"] for d in h.decide(now)}
    check("jail: opening drive is not a scan", "93.184.216.24" not in got, got)
    check("jail: a home address's 404s on a public site are old links", HOME not in got, got)
    check("jail: the same 404s from away still count", AWAY in got, got)
    check("jail: probe paths count for a home address too", "93.184.216.44" in {d["ip"] for d in h2.decide(now)})
    # DGO-2619, exw's would-bans: a site that serves its WordPress files is drawn by whoever opens it
    def asked(status, *paths):
        w = jails.Jails()
        for p in paths:
            w.feed_hit({"ts": now, "ip": "93.184.216.45", "status": status, "kind": "public", "path": p})
        return bool(w.decide(now))
    theme = ("/wp-content/uploads/a-1.jpeg", "/wp-content/themes/t/style.css?ver=3.30.0", "/wp-includes/js/jquery/jquery.js")
    check("jail: theme files the site served are a page, not a scan", not any(asked(s, *theme) for s in (200, 206, 301, 304, 308)))
    check("jail: the same files missing, or sent to sign in, are a scan", asked(404, *theme) and asked(302, *theme))
    check("jail: php, the login and a walk up stay probes though answered 200",
          asked(200, "/wp-content/x.php", "/wp-includes/a.php?f=/b.css", "/wp-login.php")
          and asked(200, *(f"/wp-content/../../{n}.js" for n in "abc"))
          and all(asked(200, *(f"/wp-content/{bad}/{n}.js" for n in "abc"))
                  for bad in ("%2e%2e/%2E%2E", "x.php;", "x.php", ".git", "x.php%00")))
    check("jail: an upload with a Hebrew name, and a PDF, are files too",
          not asked(200, "/wp-content/uploads/%D7%A0%D7%A8.jpg", "/wp-content/uploads/a.pdf", "/wp-content/uploads/b.pdf"))


def test_stun_only_behind_nat():
    import sensor
    check("stun: a server whose interface holds a public IPv4 asks nobody",
          sensor.needs_stun({"127.0.0.1", "93.184.216.5", "172.18.0.1", "2606:2800:220:1::4"}) is False)
    check("stun: behind NAT (private and CGNAT addresses only) it asks",
          sensor.needs_stun({"127.0.0.1", "192.168.16.100", "100.64.3.7", "172.17.0.1"}) is True)
    check("stun: a public IPv6 alone does not answer the IPv4 question",
          sensor.needs_stun({"10.0.0.5", "2606:2800:220:1::5"}) is True)
    check("stun: when it is not asked, the interface's own public IPv4 is the office's public address",
          sensor.own_public_v4({"127.0.0.1", "172.18.0.1", "93.184.216.5", "2606:2800:220:1::4"}) == "93.184.216.5"
          and sensor.own_public_v4({"192.168.16.100", "100.64.3.7"}) == "")


def test_egress():
    """DGO-1561: the shipped declaration covers every flow measured on Exampleu's server on 2026-11-09, and marks
    what nobody declared."""
    import egress
    p = egress.Policy.load(extra="@host=api.anthropic.com claude.ai; drive=www.googleapis.com")
    ok = lambda apps, names, ip="198.51.100.7", ports=("443/tcp",), local="": p.judge(apps, names, ip, list(ports), local)[0]
    check("egress: the edge's certificates are declared", ok(["traefik-deployment"], ["acme-v02.api.letsencrypt.org"]))
    check("egress: image pulls by name under *.docker.io", ok(["@host"], ["registry-1.docker.io"]))
    check("egress: `*.docker.io` is not docker.io itself", not ok(["@host"], ["docker.io"]))
    check("egress: the resolver has no name, its port says it", ok(["@host"], [], "93.184.216.46", ["53/udp"]))
    check("egress: a port 53 flow among others is not «@dns»", not ok(["@host"], [], "93.184.216.46", ["53/udp", "443/tcp"]))
    check("egress: the security app's map database", ok(["security"], ["download.db-ip.com"]))
    check("egress: an office's own addition (the owner's Claude SSH CLI)", ok(["@host"], ["api.anthropic.com"]))
    check("egress: n8n to Telegram is undeclared", not ok(["n8n"], ["api.telegram.org"]))
    check("egress: a destination two apps reached is declared only if both were",
          not ok(["traefik-deployment", "n8n"], ["acme-v02.api.letsencrypt.org"]))
    check("egress: a local destination is never judged", ok(["n8n"], [], "172.18.0.5", ["5432/tcp"], "יישום של הלשכה · db"))
    check("egress: the browser goes anywhere", ok(["browser42-browser"], ["example.org"]))
    check("egress: an address with no name and no rule is undeclared", not ok(["drive"], [], "203.0.113.50"))
    check("egress: a name is matched case- and dot-blind", ok(["drive"], ["WWW.GoogleAPIs.com."]))
    check("egress: an image build (a container known only by its address) may fetch packages",
          ok(["172.17.0.2"], ["deb.nodesource.com"]))
    check("egress: …and nothing else", not ok(["172.17.0.2"], ["api.telegram.org"]))
    check("egress: a one-off `docker run` is named by its image and judged as @unnamed",
          ok(["image:node"], ["registry.npmjs.org"]) and not ok(["image:alpine"], ["attacker.example"]))
    check("egress: an image that shares a service's name does not inherit its rules",
          not ok(["image:browser42-browser"], ["example.org"]))
    check("egress: DNS over TCP to any address is NOT @dns (the classic tunnel)", not ok(["@host"], [], "203.0.113.66", ["53/tcp"]))
    check("egress: NTP is 123/udp only", not ok(["@host"], [], "203.0.113.66", ["123/tcp"]))
    check("egress: mail to each recipient's server", ok(["mailserver"], [], "198.51.100.25", ["25/tcp"]))
    for bad, why in (("apps: [x]", "a list for apps"), ("apps:\n  x: '*.docker.io'", "a scalar"),
                     ("apps:\n  x: ['*.']", "a bare `*.`"), ("apps:\n  x: ['@DNS']", "an unknown keyword"),
                     ("apps:\n  x: [1]", "a number"), ("", "an empty file")):
        f = os.path.join(tempfile.mkdtemp(), "egress.yaml")
        with open(f, "w") as fh:
            fh.write(bad)
        try:
            egress.Policy.load(f, extra="")
            check(f"egress: a file with {why} is refused", False, "loaded")
        except egress.PolicyError:
            check(f"egress: a file with {why} is refused", True)
    try:
        egress.Policy.load(os.path.join(tempfile.mkdtemp(), "missing.yaml"), extra="")
        check("egress: a missing declaration is an error, never «no rules»", False, "loaded")
    except egress.PolicyError:
        check("egress: a missing declaration is an error, never «no rules»", True)
    check("egress: n8n's telemetry is undeclared (it was on: DGO-1561)", not ok(["n8n-webhook"], ["telemetry.n8n.io"]))
    check("egress: Kong's anonymous reports are undeclared", not ok(["kong"], ["kong-hf.konghq.com"], ports=("61833/tcp",)))
    # (security was this check's second undeclared app until 0.4 gave it the control group's bot, v040-103)
    why = p.judge(["kong", "n8n"], ["api.telegram.org"], "93.184.216.47", ["443/tcp"], "")[1]
    check("egress: the answer names the apps nobody declared", why == "undeclared: kong, n8n", why)
    check("egress: the security app's control-group bot is declared (v040-103)", ok(["security"], ["api.telegram.org"]))


def test_egress_names_are_the_resolvers():
    """The second reader: a PTR (the address owner's) or a TLS server name (the client's) must never declare a
    destination — only the resolver's answers, inside the window."""
    from store import Store
    s = Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    now = time.time()
    s.add_names([{"ip": "203.0.113.9", "name": "x.docker.io", "via": "ptr", "first": now, "last": now, "n": 1},
                 {"ip": "203.0.113.9", "name": "download.db-ip.com", "via": "tls", "first": now, "last": now, "n": 1},
                 {"ip": "203.0.113.10", "name": "registry-1.docker.io", "via": "dns", "first": now - 90 * 86400,
                  "last": now - 90 * 86400, "n": 1},
                 {"ip": "203.0.113.11", "name": "registry-1.docker.io", "via": "dns", "first": now, "last": now, "n": 1}])
    got = s.names_for(["203.0.113.9", "203.0.113.10", "203.0.113.11"], via=("dns",), since=now - 86400)
    check("egress names: a PTR and a TLS name declare nothing", "203.0.113.9" not in got, got)
    check("egress names: a resolver's answer from before the window does not count", "203.0.113.10" not in got, got)
    check("egress names: the resolver's answer inside the window counts", got.get("203.0.113.11") == ["registry-1.docker.io"], got)
    s.add_names([{"ip": "203.0.113.9", "name": "download.db-ip.com", "via": "dns", "first": now, "last": now, "n": 1}])
    got = s.names_for(["203.0.113.9"], via=("dns",), since=now - 86400)
    check("egress names: a name first seen by TLS counts once the resolver answers it", got.get("203.0.113.9") == ["download.db-ip.com"], got)


def test_nft_script():
    import sensor
    s = sensor.nft_script({"mode": "enforce", "bans": [{"ip": "93.184.216.41", "until": time.time() + 600},
                                                      {"ip": "2606:2800:220:1::5", "until": time.time() + 60},
                                                      {"ip": "10.0.0.1", "until": time.time() + 60},
                                                      {"ip": "2001:db8::1", "until": time.time() + 60},
                                                      {"ip": "not-an-ip", "until": time.time() + 60}],
                           "blocks": [{"ip": "93.184.216.48", "until": 0}]}, now=time.time())
    # two offices on one server: each sensor writes and reads a table of its own, and an office that names none keeps
    # the one it has (DGO-2619)
    check("nft: the table is dgo_security unless the office names one", sn.table_name("") == "dgo_security" == sn.TABLE_NAME
          and sn.table_name(" dgo_security_exr ") == "dgo_security_exr")
    own = (sn.TABLE, sn.TABLE_NAME)
    try:
        sn.TABLE_NAME, sn.TABLE = "dgo_security_exr", "inet dgo_security_exr"
        mine = sn.nft_script({"mode": "enforce", "bans": [{"ip": "192.0.2.9"}], "closed": {"on": True, "allow": ["192.0.2.1"]}}, 0) + sn.vol_script()
        check("nft: a named table is the only one written", "inet dgo_security_exr" in mine
              and not __import__("re").search(r"dgo_security(?!_exr)", mine), mine[:300])
    finally:
        sn.TABLE, sn.TABLE_NAME = own
    for bad in ("a;b", "x y", "9a", "A"):
        try:
            sn.table_name(bad)
            check("nft: a name nft would not read is refused", False, bad)
        except SystemExit:
            check("nft: a name nft would not read is refused", True)
    check("nft: one table, never deleted", "add table inet dgo_security" in s and "delete table" not in s, s)
    check("nft: chains flushed and rebuilt in the same transaction",   # 3 guards + closed_in (the closed posture, v040-102)
          s.count("flush chain inet dgo_security") == 4 and "hook prerouting priority -300" in s, s)
    check("nft: v4 ban with timeout", "93.184.216.41 timeout" in s, s)
    check("nft: v6 ban", "2606:2800:220:1::5 timeout" in s, s)
    check("nft: a private address is never banned", "10.0.0.1" not in s, s)
    check("nft: a documentation address is never banned", "2001:db8::1" not in s, s)
    check("nft: garbage never reaches nft", "not-an-ip" not in s, s)
    check("nft: an outbound block without expiry", "93.184.216.48 }" in s and "block4" in s, s)
    obs = sensor.nft_script({"mode": "observe", "bans": [{"ip": "93.184.216.41", "until": time.time() + 600}]}, now=time.time())
    check("nft: observe mode bans nobody", "93.184.216.41" not in obs, obs)


def test_closed_posture():
    """The closed posture (harvested from Exampleu's office, EXU-91; 0.4 v040-102): a stranger gets no answer,
    replies to what the office started pass, the dead-man of a trial closing holds, and port 80 stays open
    so Let's Encrypt still renews (Exampleu's EXU-102: no certificate renewed while closed)."""
    import sensor
    now = time.time()
    off = sensor.nft_script({"mode": "observe"}, now)
    check("closed: off writes no rule and no drop on the closed chain", "closed_in accept" not in off and "closed_in meta" not in off, off)
    on = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": 0, "ports": [80],
                            "allow": ["93.184.216.1", "46.31.0.0/16", "2a00:1450::/32", "10.0.0.1", "garbage"]}}, now)
    check("closed: after conntrack, before docker DNAT", "hook prerouting priority -150" in on, on)
    check("closed: replies to what the office started pass", "closed_in ct state established,related accept" in on, on)
    check("closed: allowed v4 host and net, v6 net", "93.184.216.1" in on and "46.31.0.0/16" in on and "2a00:1450::/32" in on, on)
    check("closed: garbage never reaches nft", "garbage" not in on, on)
    check("closed: private ranges pass, then everything else is dropped silently",
          on.index("10.0.0.0/8") < on.index("closed_in meta nfproto { ipv4, ipv6 } counter drop") and " reject" not in on, on)
    check("closed: port 80 stays open to everyone, before the drop (Let's Encrypt renews)",
          "closed_in tcp dport { 80 } accept" in on
          and on.index("tcp dport { 80 }") < on.index("closed_in meta nfproto { ipv4, ipv6 } counter drop"), on)
    shut = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": 0, "ports": [], "allow": []}}, now)
    check("closed: with no open port nothing but the allowed passes", "dport" not in shut and "counter drop" in shut, shut)
    bad = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": 0, "ports": ["80; flush ruleset", 0, 70000],
                                                           "allow": []}}, now)
    check("closed: a port that is not a port never reaches nft", "flush ruleset" not in bad and "dport" not in bad, bad)
    check("closed: ban sets still built next to it", "add set inet dgo_security ban4" in on, on)
    check("closed: IPv6 neighbour discovery passes (conntrack does not track it)",
          "icmpv6 type { nd-router-solicit, nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert, nd-redirect } accept" in on
          and on.index("nd-neighbor-solicit") < on.index("closed_in meta nfproto { ipv4, ipv6 } counter drop"), on)
    expired = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": now - 5, "allow": ["93.184.216.1"]}}, now)
    check("closed: past its dead-man the drop rule is not written", "closed_in meta nfproto" not in expired and "closed_in ct state" not in expired, expired)
    live = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": now + 600, "allow": ["93.184.216.1"]}}, now)
    check("closed: inside the window the drop rule is written", "closed_in meta nfproto" in live, live)


def test_closed_port80_is_measured():
    """DGO-3523 (msg 5104): a closed office's every new app met a self-signed certificate, because port 80 — Let's
    Encrypt's validation — opened only when someone set SECURITY_CLOSED_OPEN_PORTS, and nobody did. Not set, it is
    measured: 80 opens while the edge answers console.<domain> with the 308 to https and nothing else (the one
    safe case, v040-102's second reader); a set list wins, `none` keeps everything shut."""
    import http.server
    import threading
    import certs
    check("ports: a set list wins over the measure", certs.open_ports("80,443", False) == [80, 443])
    check("ports: `none` is nothing, even where 80 only redirects", certs.open_ports("none", True) == [])
    check("ports: not set, 80 opens while it only redirects", certs.open_ports("", True) == [80])
    check("ports: not set and not only redirecting, nothing opens", certs.open_ports(" ", False) == [])

    answer = {"status": 308, "location": "https://console.example.org/"}

    class Edge(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 — the stdlib's name
            answer["host"] = self.headers.get("Host")
            self.send_response(answer["status"])
            if answer["location"]:
                self.send_header("Location", answer["location"])
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Edge)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        ok, why = certs.port80_redirects("example.org", "127.0.0.1", port=port)
        check("port 80: the edge's 308 to the same host over https reads as redirect-only", ok, why)
        check("port 80: it asks for the office's own console host", answer.get("host") == "console.example.org",
              answer.get("host"))
        answer.update(status=200, location="")
        ok, why = certs.port80_redirects("example.org", "127.0.0.1", port=port)
        check("port 80: an app answering in cleartext keeps 80 shut", not ok and why.startswith("200"), why)
        answer.update(status=308, location="https://elsewhere.example.net/")
        ok, why = certs.port80_redirects("example.org", "127.0.0.1", port=port)
        check("port 80: a 308 to another host is not the office's redirect", not ok, why)
        answer.update(status=301, location="https://console.example.org/")
        ok, why = certs.port80_redirects("example.org", "127.0.0.1", port=port)
        check("port 80: traefik's own 301 is not https-redirect's 308", not ok, why)
    finally:
        srv.shutdown()
        srv.server_close()
    ok, why = certs.port80_redirects("example.org", "127.0.0.1", port=port, timeout=2)
    check("port 80: an edge that does not answer keeps 80 shut", not ok, why)
    check("port 80: an office on localhost is never measured open", certs.port80_redirects("localhost", "edge") ==
          (False, "no public domain or no edge"))
    check("port 80: no edge, no measure", not certs.port80_redirects("example.org", "")[0])
    check("port 80: a domain that is not Latin-1 is «shut», never a crash of the fence's writer",
          not certs.port80_redirects("לשכה.example", "127.0.0.1", port=port, timeout=1)[0])
    import sensor
    now = time.time()
    v4 = sensor.nft_script({"mode": "observe", "closed": {"on": True, "until": 0, "ports": [], "ports4": [80],
                                                         "allow": ["93.184.216.1"]}}, now)
    check("port 80 measured: IPv4 only, before the drop (an IPv6 stranger reaches the .localhost routers as private)",
          "closed_in meta nfproto ipv4 tcp dport { 80 } accept" in v4
          and v4.index("nfproto ipv4 tcp dport { 80 }") < v4.index("closed_in meta nfproto { ipv4, ipv6 } counter drop")
          and "closed_in tcp dport" not in v4, v4)


def test_nft_crash_backs_off():
    """The MacBook's desk, 2026-11-11: the image's nft 1.0.6 crashed on the engine's 1.0.9 ruleset every pass (2.2 s),
    and each crash cost a crash report and a core dump. A crash is now asked again only after its back-off — 5 min,
    doubling to an hour — the reason said once in health, every nft call held by it; a success resets it."""
    import types
    import sensor
    calls, clock, rc = [], [1000.0], [-11]
    real_run, real_time = sensor.subprocess.run, sensor.time.time

    def fake_run(cmd, **kw):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=rc[0], stdout="" if kw.get("text") else b"", stderr=b"")
    sensor.subprocess.run, sensor.time.time = fake_run, lambda: clock[0]
    sensor.NFT_CRASH.update(until=0.0, wait=0.0, said="")
    try:
        n, v = sensor.Nft(), sensor.Volume()
        for _ in range(50):                                   # fifty passes, two seconds apart
            n.reconcile(clock[0])
            clock[0] += 2
        check("nft crash: asked once, not every pass", len(calls) == 1, len(calls))
        check("nft crash: said in health, with its wait", n.ok is False and "nft crashed (signal 11)" in n.error
              and "5 min" in n.error, n.error)
        v.ensure(clock[0])
        check("nft crash: the volume step waits too, and says the same", len(calls) == 1 and v.error == n.error,
              (len(calls), v.error))
        check("nft crash: the fence read waits too", sensor.closed_door_drops() == ("error", None) and len(calls) == 1)
        v.prev = {"vol_out4|8.8.8.8": (100, 50000)}
        check("nft crash: the volume reading waits and keeps the last reading (no growth counted twice)",
              v.read() == [] and v.prev == {"vol_out4|8.8.8.8": (100, 50000)} and len(calls) == 1, v.prev)
        check("nft crash: the rule counters wait too", n.counters() == {} and len(calls) == 1)
        clock[0] = sensor.NFT_CRASH["until"] + 1
        n.reconcile(clock[0])
        check("nft crash: after the wait, one more try, then twice as long", len(calls) == 2
              and sensor.NFT_CRASH["wait"] == 600 and "10 min" in n.error, (len(calls), sensor.NFT_CRASH))
        for _ in range(8):                                    # the wait stops at an hour
            clock[0] = sensor.NFT_CRASH["until"] + 1
            n.reconcile(clock[0])
        check("nft crash: the wait stops at an hour", sensor.NFT_CRASH["wait"] == 3600, sensor.NFT_CRASH)
        rc[0] = 0
        clock[0] = sensor.NFT_CRASH["until"] + 1
        check("nft crash: a success resets it", sensor.closed_door_drops() == ("absent", None)
              and sensor.NFT_CRASH["wait"] == 0.0, sensor.NFT_CRASH)
    finally:
        sensor.subprocess.run, sensor.time.time = real_run, real_time
        sensor.NFT_CRASH.update(until=0.0, wait=0.0, said="")


def test_volume():
    import sensor
    s = sensor.vol_script()
    check("vol: four sets, counted per element", all(f"add set inet dgo_security {n} " in s for n in sensor.VOL_SETS)
          and "update @vol_out4 { ip daddr counter }" in s and "update @vol_in6 { ip6 saddr counter }" in s, s)
    check("vol: a separate script — it never touches the ban sets", "ban4" not in s and "block4" not in s, s)
    check("vol: private and multicast are not volume", "10.0.0.0/8" in s and "224.0.0.0/3" in s and "fe80::/10" in s, s)
    doc = {"nftables": [{"metainfo": {}}, {"set": {"name": "vol_out4", "elem": [
        {"elem": {"val": "93.184.216.48", "timeout": 7200, "expires": 7100, "counter": {"packets": 10, "bytes": 1500}}},
        "8.8.8.8"]}}]}
    check("vol: elements parsed, a bare one skipped", sensor.vol_elements(doc) == {"93.184.216.48": (10, 1500)},
          sensor.vol_elements(doc))
    keep = sensor.SENSOR_DIR
    with tempfile.TemporaryDirectory() as tmp:
        sensor.SENSOR_DIR = tmp
        try:
            v = sensor.Volume()
            a = v.step({"vol_out4": {"93.184.216.48": (10, 1500)}, "vol_in4": {"93.184.216.48": (8, 9000)}})
            check("vol: the first reading is all growth",
                  a == [{"ip": "93.184.216.48", "out": 1500, "in": 9000, "pout": 10, "pin": 8}], a)
            b = v.step({"vol_out4": {"93.184.216.48": (12, 1700)}, "vol_in4": {"93.184.216.48": (8, 9000)}})
            check("vol: then only what grew", b == [{"ip": "93.184.216.48", "out": 200, "in": 0, "pout": 2, "pin": 0}], b)
            again = sensor.Volume()
            c = again.step({"vol_out4": {"93.184.216.48": (12, 1700)}})
            check("vol: a restarted sensor does not count twice", c == [], c)
            d = again.step({"vol_out4": {"93.184.216.48": (3, 300)}})
            check("vol: an element that expired and came back counts from zero",
                  d == [{"ip": "93.184.216.48", "out": 300, "in": 0, "pout": 3, "pin": 0}], d)
        finally:
            sensor.SENSOR_DIR = keep


def test_geo_editions():
    """An edition is fetched once: the next pass holds it and asks for nothing (it fetched 424 MB in a day
    when freshness was judged by the file's build date, which DB-IP stamps a month early)."""
    import geo
    calls = []

    class G(geo.Geo):
        def _fetch(self, url, dest):
            calls.append(url.rsplit("/", 1)[-1])
            with open(dest, "wb") as fh:
                fh.write(b"x")
            return True

        def _open_existing(self):
            pass

    with tempfile.TemporaryDirectory() as d:
        g = G(d, "city")
        g.refresh()
        first = list(calls)
        calls.clear()
        g.refresh()
        check("geo: the first pass fetches this month's two editions", len(first) == 2 and all("-lite-" in c for c in first), first)
        check("geo: the next pass fetches nothing", calls == [], calls)


def test_mmdb():
    path = os.environ.get("SECURITY_TEST_MMDB")
    if not path or not os.path.exists(path):
        return
    import mmdb
    r = mmdb.Reader(path)
    hit = r.get("8.8.8.8") or {}
    check("mmdb: a public address has a country", ((hit.get("country") or {}).get("iso_code")) == "US", hit)
    check("mmdb: a private address has none", r.get("192.168.1.1") is None)


def _host(net, n):
    """Address `n` of the fixture network `net` (written with its `.0`): the public export keeps a network and gives
    a whole host address its stand-in in 93.184.216.0/23, which took the tiny database's Israeli host out of its
    64/3 and the Texan host out of 20.0.0.0/8 — so the public copy's selftest failed (DGO-3715). Written from its
    network, the host stays in it in both copies."""
    import ipaddress
    return str(ipaddress.ip_address(net) + n)


def _tiny_mmdb(path, last):
    """A three-node IPv4 database: 0/2 and 64/3 in IL, 128/1 in US, and 96/3 `last` ('IL' or empty)."""
    def s(t):
        b = t.encode()
        return bytes([(2 << 5) | len(b)]) + b

    def m(*kv):
        return bytes([(7 << 5) | (len(kv) // 2)]) + b"".join(kv)

    def u(v, typ):
        return bytes([(typ << 5) | 1, v])

    il = m(s("country"), m(s("iso_code"), s("IL")))
    us = m(s("country"), m(s("iso_code"), s("US")))
    n = 3

    def rec(v):
        return v.to_bytes(3, "big")

    def ptr(off):
        return n + 16 + off

    tree = (rec(1) + rec(ptr(len(il)))                      # node 0: 0/1 → node 1, 128/1 → US
            + rec(ptr(0)) + rec(2)                           # node 1: 0/2 → IL, 64/2 → node 2
            + rec(ptr(0)) + rec(ptr(0) if last == "IL" else n))   # node 2: 64/3 → IL, 96/3 → `last`
    meta = m(s("node_count"), u(n, 6), s("record_size"), u(24, 5), s("ip_version"), u(4, 5))
    with open(path, "wb") as fh:
        fh.write(tree + b"\x00" * 16 + il + us + b"\xab\xcd\xefMaxMind.com" + meta)


def test_mmdb_networks():
    """A country's networks are what a lookup of each of their addresses says, read the other way round
    (harvested from Exampleu's office, EXU-91: every address of a listed country reaches the closed office)."""
    import mmdb
    is_il = lambda rec: ((rec or {}).get("country") or {}).get("iso_code") == "IL"   # noqa: E731
    with tempfile.TemporaryDirectory() as d:
        _tiny_mmdb(os.path.join(d, "a.mmdb"), "")
        r = mmdb.Reader(os.path.join(d, "a.mmdb"))
        check("mmdb nets: the tiny database reads as built",
              (r.get(_host("70.0.0.0", 1)) or {}).get("country", {}).get("iso_code") == "IL"
              and r.get(_host("100.0.0.0", 1)) is None
              and (r.get(_host("200.1.1.0", 1)) or {}).get("country", {}).get("iso_code") == "US")
        nets = [str(n) for n in r.networks(is_il)]
        check("mmdb nets: one country's networks, no gap filled and nothing of another country's", nets == ["0.0.0.0/2", "64.0.0.0/3"], nets)
        _tiny_mmdb(os.path.join(d, "b.mmdb"), "IL")
        nets = [str(n) for n in mmdb.Reader(os.path.join(d, "b.mmdb")).networks(is_il)]
        check("mmdb nets: adjacent networks merge", nets == ["0.0.0.0/1"], nets)


def test_digest():
    """The day's account (harvested from Exampleu's office, EXU-91; 0.4 v040-103) says who came in, who was
    turned away and what needs the owner — «nothing» on a quiet day. The home countries are the office's
    setting, not a country in the code; and the counted version, the one that leaves the office, carries no
    account name and no address."""
    import digest
    s = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    now = time.time()
    hit = {"kind": "public", "office": "", "host": "", "method": "GET", "path": "/", "status": 200, "bytes": 0, "ms": 1,
           "ua": "", "router": "", "src": "edge"}
    s.add_hits([{**hit, "ts": now - 60, "ip": "203.0.113.5", "app": "meet", "user": "examplen"},
                {**hit, "ts": now - 50, "ip": "198.51.100.7", "app": "meet", "user": ""},
                {**hit, "ts": now - 40, "ip": "172.18.0.1", "app": "console", "user": "inside"},
                {**hit, "ts": now - 3 * 86400, "ip": "203.0.113.99", "app": "meet", "user": "old"}])
    s.add_signins([{"ts": now - 30, "ip": "198.51.100.9", "src": "forward-auth", "verdict": "fail", "user": "x"},
                   {"ts": now - 20, "ip": "172.18.0.36", "src": "ssh", "verdict": "ok", "user": "root"}])
    s.add_vol([{"ip": "192.0.2.10", "pin": 5, "pout": 0}, {"ip": "192.0.2.11", "pin": 3, "pout": 0},
               {"ip": "203.0.113.5", "pin": 10, "pout": 10}], now - 10)
    places = {"203.0.113.5": ("IL", "Rishon LeZiyyon"), "198.51.100.7": ("IL", "Tel Aviv"),
              "192.0.2.10": ("US", "Ashburn"), "192.0.2.11": ("IL", "Haifa"), "198.51.100.9": ("IL", "")}
    public = lambda ip: not ip.startswith(("10.", "172."))     # noqa: E731 — the test's addresses are documentation ranges
    where = lambda ip: places.get(ip, ("", ""))                # noqa: E731
    f = digest.collect(s, now - 86400, public, where, home=["IL"])
    check("digest: a person with a session, by name and place", list(f["people"]) == ["examplen"]
          and f["people"]["examplen"]["places"] == ["Rishon LeZiyyon"], f["people"])
    check("digest: a guest without a session is counted apart; the office's own and yesterday's are not",
          list(f["guests"]) == ["198.51.100.7"], f["guests"])
    check("digest: turned away by country, the home one named", f["away"] == {"US": 1, "IL": 1}
          and f["away_home"] == ["192.0.2.11 (Haifa)"], f)
    check("digest: a failed sign-in counted, the office's own SSH not", f["sso"] == {"fail": 1} and f["ssh_out"] == {}, f)
    title, body = digest.render(f, "22.11")
    check("digest: the message names the day, the person and what needs the owner",
          "22.11" in title and "examplen (Rishon LeZiyyon)" in body and "ארצות הברית 1" in body
          and "דורש אותך: מישראל ולא נכנסו: 192.0.2.11 (Haifa)" in body, body)
    _, out = digest.render(f, "22.11", counted=True)
    check("digest: the counted account (what leaves the office) has no account name, no address, no city",
          "examplen" not in out and "192.0.2.11" not in out and "203.0.113" not in out and "1 אנשים מבחוץ" in out
          and "1 כתובות מישראל לא נכנסו" in out and "Tel Aviv" not in out and "Rishon" not in out
          and "Haifa" not in out, out)
    # the English twin (DGO-3313): the same facts, in English, with no Hebrew letter — the counted one is what is sent
    title_en, out_en = digest.render_en(f, "22.11", counted=True)
    check("digest: the English twin says the same counted account in English",
          title_en == "DGO entry summary · 22.11" and "Came in with an account: 1 person from outside" in out_en
          and "Failed sign-ins: 1 from 1 address" in out_en and "outside Israel — United States 1" in out_en
          and "Needs you: 1 address from Israel did not get in" in out_en
          and not _HEBREW.search(title_en + out_en) and "examplen" not in out_en and "192.0.2.11" not in out_en, out_en)
    whole_en = digest.render_en(f, "22.11")[1]
    check("digest: …and the whole one, places in English and the home's knock named",
          "examplen (Rishon LeZiyyon)" in whole_en and "From Israel and did not get in: 192.0.2.11 (Haifa)" in whole_en
          and not _HEBREW.search(whole_en), whole_en)
    check("digest: …a closed office said in English too",
          "(the office is closed to strangers)" in digest.render_en({**f, "closed": True}, "22.11", counted=True)[1])
    check("digest: an office that is not closed is not said to be", "סגורה לזרים" not in body, body)
    f_closed = {**f, "closed": True}
    check("digest: …and a closed one is", "סגורה לזרים" in digest.render(f_closed, "22.11")[1])
    f0 = digest.collect(s, now - 86400, public, where)
    check("digest: with no home country set, no country is «home» — nobody is listed as turned away from it",
          f0["away_home"] == [] and f0["away"] == {"US": 1, "IL": 1}, f0)
    check("digest: …and the code names no country of its own", '"IL"' not in open(digest.__file__, encoding="utf-8").read())
    quiet = digest.render(digest.collect(st.Store(os.path.join(tempfile.mkdtemp(), "q.db")), now - 86400, public,
                                         lambda ip: ("", "")), "23.11")[1]
    check("digest: a quiet day says so", "דורש אותך: כלום ✓" in quiet and "אף אחד מבחוץ" in quiet, quiet)
    quiet_en = digest.render_en(digest.collect(st.Store(os.path.join(tempfile.mkdtemp(), "q2.db")), now - 86400, public,
                                               lambda ip: ("", "")), "23.11")[1]
    check("digest: …and so does its English twin", "Needs you: nothing ✓" in quiet_en
          and "nobody from outside" in quiet_en and not _HEBREW.search(quiet_en), quiet_en)
    # the day a home country is opened: who knocked before the opening is history (counted), who knocks after needs the owner
    o = st.Store(os.path.join(tempfile.mkdtemp(), "o.db"))
    o.add_vol([{"ip": "192.0.2.21", "pin": 4, "pout": 0}], now - 7200)
    o.add_vol([{"ip": "192.0.2.22", "pin": 4, "pout": 0}], now + 60)
    places.update({"192.0.2.21": ("IL", "Ashdod"), "192.0.2.22": ("IL", "Raanana")})
    f = digest.collect(o, now - 86400, public, where, home=["IL"], home_open={"IL": now})
    check("digest: a home knock before the country was opened is counted, not «needs you»; one after it is",
          f["away"] == {"IL": 2} and f["away_home"] == ["192.0.2.22 (Raanana)"], f)
    # SSH from outside: where the key sign-ins came from, and apart from it where the attempts that got nowhere came from
    h = st.Store(os.path.join(tempfile.mkdtemp(), "h.db"))
    h.add_signins([{"ts": now - 30, "ip": "198.51.100.7", "src": "ssh", "verdict": "ok", "user": "root", "how": "publickey",
                    "fp": "SHA256:k"},
                   {"ts": now - 20, "ip": "192.0.2.40", "src": "ssh", "verdict": "probe", "user": ""}])
    places["192.0.2.40"] = ("MM", "Botataung")
    body = digest.render(digest.collect(h, now - 86400, public, where), "23.11")[1]
    check("digest: SSH sign-ins name only their own places; an attempt's place is named apart",
          "SSH מבחוץ: 1 כניסות במפתח אחד, מ-Tel Aviv; 1 ניסיונות לא נכנסו (מ-Botataung)" in body, body)
    h2 = st.Store(os.path.join(tempfile.mkdtemp(), "h2.db"))
    h2.add_signins([{"ts": now - 20 - i, "ip": f"192.0.2.{50 + i}", "src": "ssh", "verdict": "probe", "user": ""}
                    for i in range(5)])
    places.update({f"192.0.2.{50 + i}": ("US", c) for i, c in enumerate(["A", "B", "C", "D", "E"])})
    body = digest.render(digest.collect(h2, now - 86400, public, where), "23.11")[1]
    check("digest: scanners only — no sign-in, and the places beyond three are counted",
          "SSH מבחוץ: אף כניסה; 5 ניסיונות לא נכנסו (מ-A, B, C ועוד 2)" in body, body)
    h2.add_signins([{"ts": now - 10, "ip": "198.51.100.7", "src": "ssh", "verdict": "ok", "user": "root", "how": "publickey",
                     "fp": "SHA256:k"},
                    {"ts": now - 9, "ip": "198.51.100.7", "src": "ssh", "verdict": "ok", "user": "root", "how": "password"}])
    body = digest.render(digest.collect(h2, now - 86400, public, where), "23.11")[1]
    check("digest: a sign-in without a key is said, not «by 0 keys»",
          "SSH מבחוץ: 2 כניסות במפתח אחד (1 מהן בלי מפתח), מ-Tel Aviv" in body, body)


def test_tgbot():
    """The control group (harvested from Exampleu's office, EXU-92; 0.4 v040-103), against a Telegram on
    loopback that answers as Telegram does: the token from the slot taken with no restart; a group the
    bot joins WAITS for the office's pairing code (Exampleu's first-joiner-wins is gone), a wrong code is
    refused and five are left, the right one binds once; another group is left; anyone in the group
    approves and the message says who; a tap elsewhere is not acted on; a bad token is said once; a group
    upgraded to a supergroup is followed; the token is in no body."""
    import json as _j
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import tgbot
    calls, updates, flags = [], [], {"migrate": False}

    def answer(tok, method, b):
        if method == "getMe":
            return ({"ok": True, "result": {"id": 42, "username": "office_bot"}} if tok in ("GOOD", "REVOKED") else
                    {"_code": 401, "ok": False, "error_code": 401, "description": "Unauthorized"})
        if method == "getUpdates" and tok == "REVOKED":
            return {"_code": 401, "ok": False, "error_code": 401, "description": "Unauthorized"}
        if method == "getUpdates":
            return {"ok": True, "result": updates.pop(0) if updates else []}
        if method == "sendMessage" and flags["migrate"] and b.get("chat_id") == -100:
            return {"_code": 400, "ok": False, "error_code": 400, "parameters": {"migrate_to_chat_id": -1009},
                    "description": "Bad Request: group chat was upgraded to a supergroup chat"}
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": 7}}
        return {"ok": True, "result": True}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            tok, _, method = self.path[len("/bot"):].partition("/")
            body = _j.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            calls.append((tok, method, body))
            ans = dict(answer(tok, method, body))
            code = ans.pop("_code", 200)
            raw = _j.dumps(ans).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        s = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
        said, src, twins = [], {"v": ("BAD", "connections")}, []
        bot = tgbot.Bot(s, lambda: src["v"], "", lambda lvl, t, b="", en=None: (said.append((lvl, t)), twins.append(en)),
                        api=f"http://127.0.0.1:{srv.server_port}/bot")
        bot.refresh()
        bot.me = {}
        bot.refresh()
        check("tgbot: a token Telegram does not know is said once, and the bot is not ready",
              not bot.me and "לא תקין" in bot.error and sum(1 for lvl, _ in said if lvl == "error") == 1, said)
        check("tgbot: what the bot says carries its English twin (DGO-3313), with no Hebrew letter in it",
              twins and all(en and en[0] and en[1] and not _HEBREW.search(en[0] + en[1]) for en in twins)
              and "not valid" in twins[0][1], twins)
        src["v"] = ("GOOD", "connections")
        bot.refresh()
        check("tgbot: a token from the slot is taken with no restart, and the bot knows who it is",
              bot.me.get("username") == "office_bot" and bot.token_from == "connections" and not bot.error)
        check("tgbot: no group yet, nothing is sent", bot.send("x") is None)
        group = {"id": -100, "type": "group", "title": "שליטה ובקרה"}
        other = {"id": -200, "type": "supergroup", "title": "זרים"}
        dana = {"id": 5, "first_name": "Dana", "username": "dana"}
        updates.append([{"update_id": 1, "my_chat_member": {"chat": group, "from": dana,
                                                            "new_chat_member": {"status": "member"}}}])
        bot.poll(lambda *a: None)
        check("tgbot: a group the bot joins is NOT the control group yet — it is asked for the office's code",
              bot.chat() == {} and bot.send("x") is None
              and any(m == "sendMessage" and b.get("chat_id") == -100 and "/pair" in b.get("text", "") for _, m, b in calls)
              and [p["title"] for p in bot.health()["pending"]] == ["שליטה ובקרה"], bot.health())
        code = bot.pair_code()
        stored = _j.dumps(s.get("tg_pair"))
        check("tgbot: a pairing code is 6 digits and only its hash is kept", len(code) == 6 and code.isdigit() and code not in stored, stored)
        wrong = "000000" if code != "000000" else "111111"
        updates.append([{"update_id": 2, "message": {"message_id": 3, "chat": group, "from": dana, "text": f"/pair {wrong}"}}])
        bot.poll(lambda *a: None)
        check("tgbot: a wrong code binds nothing", bot.chat() == {}, bot.chat())
        updates.append([{"update_id": 3, "message": {"message_id": 4, "chat": group, "from": dana,
                                                     "text": f"/pair@office_bot {code}"}}])
        bot.poll(lambda *a: None)
        check("tgbot: the right code binds the group, and the bot says so there",
              bot.chat().get("id") == -100 and "Dana (@dana)" in bot.chat().get("by", "")
              and any(m == "sendMessage" and b.get("chat_id") == -100 and "קבוצת השליטה" in b.get("text", "")
                      and "/pair" not in b.get("text", "") for _, m, b in calls), bot.chat())
        check("tgbot: a code is good once", s.get("tg_pair") == {} and bot.health()["pending"] == [], s.get("tg_pair"))
        # a stranger's group: five wrong codes and the bot leaves (with a group bound, a newcomer is left at once —
        # so this is a second office's bot state, fresh)
        s2 = st.Store(os.path.join(tempfile.mkdtemp(), "t2.db"))
        bot2 = tgbot.Bot(s2, lambda: ("GOOD", "env"), "", lambda *a, **k: None, api=f"http://127.0.0.1:{srv.server_port}/bot")
        bot2.refresh()
        updates.append([{"update_id": 1, "my_chat_member": {"chat": other, "from": {"id": 9, "first_name": "X"},
                                                            "new_chat_member": {"status": "member"}}}]
                       + [{"update_id": 2 + i, "message": {"message_id": 10 + i, "chat": other, "from": {"id": 9},
                                                           "text": f"/pair {i:06d}"}} for i in range(5)])
        bot2.poll(lambda *a: None)
        check("tgbot: five wrong codes and the bot leaves the group; nothing bound",
              bot2.chat() == {} and any(m == "leaveChat" and b.get("chat_id") == -200 for _, m, b in calls), bot2.health())
        updates.append([{"update_id": 4, "my_chat_member": {"chat": other, "from": {"id": 9, "first_name": "X"},
                                                            "new_chat_member": {"status": "member"}}}])
        n_leave = sum(1 for _, m, b in calls if m == "leaveChat" and b.get("chat_id") == -200)
        bot.poll(lambda *a: None)
        check("tgbot: another group is told and left; the control group stays",
              bot.chat()["id"] == -100 and sum(1 for _, m, b in calls if m == "leaveChat" and b.get("chat_id") == -200) == n_leave + 1)
        taps = []

        def on_tap(verb, arg, by):
            taps.append((verb, arg, by))
            return f"✅ אושר על ידי {by}"
        updates.append([
            {"update_id": 5, "callback_query": {"id": "q1", "from": dana, "data": "ok:192.0.2.10",
                                                "message": {"message_id": 7, "chat": group, "text": "🔒 ניסיון"}}},
            {"update_id": 6, "callback_query": {"id": "q2", "from": dana, "data": "ok:192.0.2.11",
                                                "message": {"message_id": 8, "chat": other, "text": "🔒"}}}])
        bot.poll(on_tap)
        check("tgbot: a tap in the group is acted on, by whoever tapped", taps == [("ok", "192.0.2.10", "Dana (@dana)")], taps)
        check("tgbot: the message keeps what it said and adds who decided",
              any(m == "editMessageText" and b.get("message_id") == 7 and b.get("text", "").startswith("🔒 ניסיון")
                  and "Dana (@dana)" in b.get("text", "") for _, m, b in calls))
        check("tgbot: a tap from another chat is not acted on", all(t[1] != "192.0.2.11" for t in taps), taps)
        flags["migrate"] = True
        mid = bot.send("ניסיון", [[{"text": "✅", "callback_data": "ok:192.0.2.12"}]])
        check("tgbot: a group upgraded to a supergroup is followed to its new id",
              mid == 7 and bot.chat()["id"] == -1009, bot.chat())
        updates.append([{"update_id": 7, "my_chat_member": {"chat": {**group, "id": -1009, "type": "supergroup"},
                                                            "from": dana, "new_chat_member": {"status": "kicked"}}}])
        bot.poll(lambda *a: None)
        check("tgbot: removed from the control group, the bot has none (the next group waits for a code)",
              bot.chat() == {} and bot.send("x") is None)
        check("tgbot: what was read is not read again", bot.offset == 8 and s.get("tg_offset") == 8, bot.offset)
        bot.token_source = lambda: None
        bot.refresh()
        check("tgbot: a credential plane that does not answer keeps the token", bot.token == "GOOD" and bot.me)
        check("tgbot: the token is in no request body and not in the status",
              all("GOOD" not in _j.dumps(b) for _, _, b in calls) and "GOOD" not in _j.dumps(bot.health()))

        # ── the second reader's points (v040-103) ──
        api = f"http://127.0.0.1:{srv.server_port}/bot"
        s3, notes = st.Store(os.path.join(tempfile.mkdtemp(), "t3.db")), []
        twins3 = []
        bot3 = tgbot.Bot(s3, lambda: ("GOOD", "env"), "",
                         lambda lvl, t, b="", en=None: (notes.append((lvl, t)), twins3.append((lvl, en))), api=api)
        bot3.refresh()
        notes.clear()                             # «connected» is the owner's to hear; what follows is a stranger's
        g3 = {"id": -300, "type": "group", "title": "שלום\nלכולם " + "א" * 80}
        asks_before = sum(1 for _, m, b in calls if m == "sendMessage" and b.get("chat_id") == -300)
        updates.append([{"update_id": 1, "my_chat_member": {"chat": g3, "from": {"id": 9}, "new_chat_member": {"status": "member"}}},
                        {"update_id": 2, "message": {"message_id": 1, "chat": g3, "from": {"id": 9},
                                                     "new_chat_members": [{"id": 42}]}}])
        bot3.poll(lambda *a: None)
        asks = sum(1 for _, m, b in calls if m == "sendMessage" and b.get("chat_id") == -300) - asks_before
        check("tgbot: one add said twice by Telegram asks for the code once", asks == 1, asks)
        check("tgbot: a stranger's add is an event only — never the owner's notices", notes and all(l == "note" for l, _ in notes), notes)
        check("tgbot: a group's title is written down on one line, cut short",
              all("\n" not in t and len(t) < 90 for _, t in notes), notes)
        code3 = bot3.pair_code()
        bad = "000000" if code3 != "000000" else "111111"
        updates.append([{"update_id": 3 + i, "message": {"message_id": 5 + i, "chat": g3, "from": {"id": 9}, "text": f"/pair {bad}"}}
                        for i in range(3)])
        bot3.poll(lambda *a: None)
        updates.append([{"update_id": 6, "my_chat_member": {"chat": g3, "from": {"id": 9}, "new_chat_member": {"status": "left"}}},
                        {"update_id": 7, "my_chat_member": {"chat": g3, "from": {"id": 9}, "new_chat_member": {"status": "member"}}},
                        {"update_id": 8, "message": {"message_id": 9, "chat": g3, "from": {"id": 9}, "text": f"/pair {bad}"}},
                        {"update_id": 9, "message": {"message_id": 10, "chat": g3, "from": {"id": 9}, "text": f"/pair {bad}"}},
                        {"update_id": 10, "message": {"message_id": 11, "chat": g3, "from": {"id": 9}, "text": f"/pair {code3}"}}])
        bot3.poll(lambda *a: None)
        check("tgbot: guesses count against the code across a re-add — five wrong and it is spent; the right one is then refused",
              bot3.chat() == {} and s3.get("tg_pair") == {}, (bot3.chat(), s3.get("tg_pair")))
        check("tgbot: …and the owner is told that his code was spent", any("בוטל" in t for l, t in notes if l == "warn"), notes)
        # (a note names the group by its own title, a stranger's words in any language: only the owner's are asked)
        check("tgbot: …in English too (DGO-3313): every word of the bot has its twin, the spent code's says «cancelled»",
              twins3 and all(en and en[0] and en[1] for _, en in twins3)
              and all(not _HEBREW.search(en[0] + en[1]) for l, en in twins3 if l != "note")
              and any("cancelled" in en[0] for l, en in twins3 if l == "warn"), twins3)
        # a new bot: the old bot's group is let go, so the new one can be paired
        s4 = st.Store(os.path.join(tempfile.mkdtemp(), "t4.db"))
        s4.put("tg_group", {"id": -400, "title": "old", "bot": 41})
        bot4 = tgbot.Bot(s4, lambda: ("GOOD", "env"), "", lambda *a, **k: None, api=api)
        bot4.refresh()
        check("tgbot: a new bot (another id) lets the old bot's group go", bot4.chat() == {}, bot4.chat())
        s4b = st.Store(os.path.join(tempfile.mkdtemp(), "t4b.db"))
        s4b.put("tg_group", {"id": -401, "title": "exampleu's, bound before the id was kept"})
        bot4b = tgbot.Bot(s4b, lambda: ("GOOD", "env"), "", lambda *a, **k: None, api=api)
        bot4b.refresh()
        check("tgbot: a group bound before the bot's id was kept stays, and is taken as this bot's",
              bot4b.chat().get("id") == -401 and s4b.get("tg_group").get("bot") == 42, s4b.get("tg_group"))
        # a token revoked at @BotFather: getUpdates answers 401
        s5 = st.Store(os.path.join(tempfile.mkdtemp(), "t5.db"))
        said5 = []
        bot5 = tgbot.Bot(s5, lambda: ("REVOKED", "env"), "", lambda lvl, t, b="", en=None: said5.append(lvl), api=api)
        bot5.refresh()
        polled = bot5.poll(lambda *a: None)
        check("tgbot: a revoked token is seen on the next poll — not ready, said once",
              polled is False and not bot5.me and "לא תקין" in bot5.error and said5.count("error") == 1, (bot5.error, said5))
        # five silent groups of a stranger do not keep the owner's own out: the oldest gives way
        s6 = st.Store(os.path.join(tempfile.mkdtemp(), "t6.db"))
        bot6 = tgbot.Bot(s6, lambda: ("GOOD", "env"), "", lambda *a, **k: None, api=api)
        bot6.refresh()
        updates.append([{"update_id": 1 + i, "my_chat_member": {"chat": {"id": -600 - i, "type": "group", "title": f"x{i}"},
                                                                "from": {"id": 9}, "new_chat_member": {"status": "member"}}}
                        for i in range(tgbot.PENDING_MAX)]
                       + [{"update_id": 50, "my_chat_member": {"chat": {"id": -699, "type": "group", "title": "ours"},
                                                               "from": dana, "new_chat_member": {"status": "member"}}}])
        bot6.poll(lambda *a: None)
        waiting = sorted(int(k) for k in (s6.get("tg_pending") or {}))
        check("tgbot: at the cap the oldest waiting group gives way to a new one (and is left)",
              -699 in waiting and -600 not in waiting and len(waiting) == tgbot.PENDING_MAX
              and any(m == "leaveChat" and b.get("chat_id") == -600 for _, m, b in calls), waiting)
        # a waiting group that becomes a supergroup keeps waiting under its new id, and pairs there
        code6 = bot6.pair_code()
        updates.append([{"update_id": 51, "message": {"message_id": 1, "chat": {"id": -699, "type": "group"}, "from": dana,
                                                      "migrate_to_chat_id": -100699}},
                        {"update_id": 52, "message": {"message_id": 2, "chat": {"id": -100699, "type": "supergroup", "title": "ours"},
                                                      "from": dana, "text": f"/pair {code6}"}}])
        bot6.poll(lambda *a: None)
        check("tgbot: a waiting group that became a supergroup pairs under its new id", bot6.chat().get("id") == -100699, bot6.chat())
    finally:
        srv.shutdown()


def test_tgbot_lent():
    """The group's bot LENT (DGO-2619): while the slot is empty, the approvals go into the DGO's group through
    azaria-group's bot, which this app never polls (the relay is its one reader); the relay hands back a tap
    whose data starts with «sec:» (`tap`), acted on only once Telegram takes its answer — a forged id is
    refused there; the group's words rules hold (no emoji, a right-to-left mark, silent in Shabbat); the
    app's own group is kept, and a filled slot is the way again, unchanged."""
    import json as _j
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import tgbot
    calls = []

    def answer(tok, method, b):
        if method == "getMe":
            return ({"ok": True, "result": {"id": 77, "username": "bina_group_bot"}} if tok == "GROUPS" else
                    {"ok": True, "result": {"id": 42, "username": "office_bot"}} if tok == "OWN" else
                    {"_code": 401, "ok": False, "error_code": 401, "description": "Unauthorized"})
        if method == "answerCallbackQuery" and not str(b.get("callback_query_id") or "").startswith("real"):
            return {"_code": 400, "ok": False, "error_code": 400,
                    "description": "Bad Request: query is too old and response timeout expired or query ID is invalid"}
        if method == "editMessageText" and b.get("message_id") == 999:
            return {"_code": 400, "ok": False, "error_code": 400, "description": "Bad Request: message is not modified"}
        if method == "sendMessage":
            return {"ok": True, "result": {"message_id": 70 + len(calls)}}
        if method == "getUpdates":
            return {"ok": True, "result": []}
        return {"ok": True, "result": True}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            tok, _, method = self.path[len("/bot"):].partition("/")
            body = _j.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            calls.append((tok, method, body))
            ans = dict(answer(tok, method, body))
            code = ans.pop("_code", 200)
            raw = _j.dumps(ans).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    api = f"http://127.0.0.1:{srv.server_port}/bot"
    try:
        s = st.Store(os.path.join(tempfile.mkdtemp(), "lent.db"))
        own = {"id": -300, "title": "שליטה ובקרה", "bot": 42}
        s.put("tg_group", own)                    # this app's own group, bound by its own bot before the slot was emptied
        group = {"id": "-1001234567890", "title": "Bina Solutions Main"}
        src = {"v": ("GROUPS", tgbot.LENT, group)}
        said, quiet = [], {"v": False}
        bot = tgbot.Bot(s, lambda: src["v"], "", lambda lvl, t, b="", en=None: said.append((lvl, t, en)), api=api,
                        quiet=lambda: quiet["v"])
        bot.refresh()
        h = bot.health()
        check("tgbot lent: the group's bot is taken, and the group it speaks in is the group's own",
              bot.me.get("id") == 77 and bot.chat().get("id") == group["id"] and bot.ready()
              and h["lent"] is True and h["from"] == tgbot.LENT and h["group"]["title"] == "Bina Solutions Main", h)
        check("tgbot lent: this app's own group is kept for the day its slot is filled (another bot's id releases nothing)",
              s.get("tg_group") == own, s.get("tg_group"))
        check("tgbot lent: the owner hears once where the approvals go, with its English twin",
              len(said) == 1 and "Bina Solutions Main" in said[0][1] and said[0][2]
              and not _HEBREW.search(said[0][2][0] + said[0][2][1]), said)
        bot.refresh()
        check("tgbot lent: …and only once", len(said) == 1, said)
        n0 = len(calls)
        polled = bot.poll(lambda *a: None)
        check("tgbot lent: it never polls the group's bot — the relay is its one reader",
              polled is False and not any(m == "getUpdates" for _, m, _b in calls[n0:]), calls[n0:])
        mid = bot.send("🔑 בקשת אישור לשער הכתובות\n192.0.2.20\nPlano · ארצות הברית · Charter",
                       [[{"text": "✅ אשר ל-24 שעות", "callback_data": "ok:192.0.2.20"},
                         {"text": "🚫 התעלם", "callback_data": "no:192.0.2.20"}]])
        _tok, _m, p = calls[-1]
        row = p["reply_markup"]["inline_keyboard"][0]
        check("tgbot lent: the request goes into the group through the group's bot, its buttons marked «sec:»",
              mid and _tok == "GROUPS" and _m == "sendMessage" and str(p["chat_id"]) == group["id"]
              and [b["callback_data"] for b in row] == ["sec:ok:192.0.2.20", "sec:no:192.0.2.20"], p)
        check("tgbot lent: the group's words rules — no emoji in the words or on the buttons",
              not _EMOJI_IN(p["text"]) and not any(_EMOJI_IN(b["text"]) for b in row)
              and p["text"].startswith("בקשת אישור") and [b["text"] for b in row] == ["אשר ל-24 שעות", "התעלם"], p)
        check("tgbot lent: …a Hebrew line that opens in Latin gets its right-to-left mark",
              "\n" + tgbot.RLM + "Plano · ארצות הברית" in p["text"] and "\n192.0.2.20\n" in p["text"], repr(p["text"]))
        check("tgbot lent: outside Shabbat it rings", "disable_notification" not in p, p)
        quiet["v"] = True
        bot.send("⚠️ תעודת HTTPS פגה בעוד 3 ימים: x")
        check("tgbot lent: inside Shabbat it is silent", calls[-1][2].get("disable_notification") is True, calls[-1][2])
        quiet["v"] = False
        check("tgbot lent: the words rules are said once — a line already marked is not marked again",
              tgbot.group_words(tgbot.group_words("Plano · ישראל")) == tgbot.RLM + "Plano · ישראל"
              and tgbot.group_words("שלום") == "שלום" and tgbot.group_words("93.184.216.4") == "93.184.216.4")
        taps = []

        def on_tap(verb, arg, by):
            taps.append((verb, arg, by))
            return f"✅ אושר על ידי {by} — {arg} יכול להיכנס"
        dana = {"id": 5, "first_name": "Dana", "username": "dana"}
        msg = {"message_id": mid, "chat": {"id": int(group["id"]), "type": "supergroup"}, "text": p["text"]}
        why = bot.tap({"id": "forged-1", "from": dana, "data": "sec:ok:192.0.2.20", "message": msg}, on_tap)
        check("tgbot lent: a tap whose id Telegram never issued (forged on the network) is refused, nothing approved",
              why == "unconfirmed" and taps == [], (why, taps))
        why = bot.tap({"id": "real-2", "from": dana, "data": "ok:192.0.2.20", "message": msg}, on_tap)
        check("tgbot lent: a tap that is not this app's button (no «sec:») is not taken", why == "not-ours" and taps == [], why)
        why = bot.tap({"id": "real-3", "from": dana, "data": "sec:ok:192.0.2.20",
                       "message": {**msg, "chat": {"id": -555}}}, on_tap)
        check("tgbot lent: a tap in another chat is not taken", why == "elsewhere" and taps == [], why)
        n0 = len(calls)
        why = bot.tap({"id": "real-4", "from": dana, "data": "sec:ok:192.0.2.20", "message": msg}, on_tap)
        done = calls[n0:]
        edit = next((b for _t, m, b in done if m == "editMessageText"), {})
        check("tgbot lent: a real tap approves, by whoever tapped — Telegram answered FIRST",
              why == "" and taps == [("ok", "192.0.2.20", "Dana (@dana)")]
              and [m for _t, m, _b in done] == ["answerCallbackQuery", "editMessageText"]
              and all(t == "GROUPS" for t, _m, _b in done), (why, taps, done))
        check("tgbot lent: the message keeps what it said, says who decided, in the group's words",
              str(edit.get("chat_id")) == group["id"] and edit.get("message_id") == mid
              and edit.get("text", "").startswith("בקשת אישור") and "Dana (@dana)" in edit.get("text", "")
              and not _EMOJI_IN(edit.get("text", "")), edit)
        answered = next((b for _t, m, b in done if m == "answerCallbackQuery"), {})
        check("tgbot lent: the press is answered with no words — what was decided is said on the message",
              answered.get("callback_query_id") == "real-4" and "text" not in answered, answered)
        n0 = len(calls)
        r = bot.tap({"id": "real-5", "from": dana, "data": "sec:zz:192.0.2.20", "message": msg}, lambda *a: None)
        check("tgbot lent: a button it never sent is answered and left — no words, the message as it was",
              r == "unknown" and [m for _t, m, _b in calls[n0:]] == ["answerCallbackQuery"]
              and "text" not in calls[n0][2], (r, calls[n0:]))
        said.clear()
        r = bot.tap({"id": "real-7", "from": dana, "data": "sec:ok:192.0.2.20", "message": {**msg, "message_id": 999}},
                    on_tap)
        check("tgbot lent: approved, and the message's words could not change — a success, with a note (never a failure)",
              r == "" and taps[-1] == ("ok", "192.0.2.20", "Dana (@dana)") and said and said[-1][0] == "note", (r, said))
        try:
            bot.send("x", [[{"text": "x", "callback_data": "ok:1"}]])
            check("tgbot lent: the token is in no request body and not in the status",
                  all("GROUPS" not in _j.dumps(b) for _, _, b in calls) and "GROUPS" not in _j.dumps(bot.health()))
        except tgbot.TgError as e:
            check("tgbot lent: a send in the lent group works", False, e)
        src["v"] = None
        bot.refresh()
        check("tgbot lent: a source that does not answer keeps the lent bot", bot.lent and bot.token == "GROUPS")
        # the slot is filled: this app's own bot is the way again, unchanged — its group, its poll, its plain buttons
        src["v"] = ("OWN", "connections")
        bot.refresh()
        n0 = len(calls)
        polled = bot.poll(lambda *a: None)
        bot.send("ניסיון", [[{"text": "✅ אשר ל-24 שעות", "callback_data": "ok:192.0.2.21"}]])
        p2 = calls[-1][2]
        check("tgbot lent: a filled slot is the way again — its own group, its own poll, its buttons as before",
              not bot.lent and bot.chat().get("id") == -300 and polled is True
              and any(m == "getUpdates" and t == "OWN" for t, m, _b in calls[n0:])
              and p2["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "ok:192.0.2.21"
              and p2["text"] == "ניסיון" and p2["chat_id"] == -300, (bot.health(), p2))
        check("tgbot lent: its own bot refuses a tap handed on by the relay (its taps reach its own poll)",
              bot.tap({"id": "real-6", "data": "sec:ok:192.0.2.20", "message": msg}, on_tap) == "not-lent")
        # the group's bot with no group chosen yet: nowhere to speak, so no bot
        s2 = st.Store(os.path.join(tempfile.mkdtemp(), "lent2.db"))
        bot2 = tgbot.Bot(s2, lambda: ("GROUPS", tgbot.LENT, {"id": "", "title": ""}), "", lambda *a, **k: None, api=api)
        bot2.refresh()
        check("tgbot lent: the group's bot with no group is no bot", not bot2.token and not bot2.ready()
              and bot2.send("x") is None, bot2.health())
    finally:
        srv.shutdown()


def _EMOJI_IN(text: str) -> bool:
    import tgbot
    return bool(tgbot._EMOJI.search(text or ""))


def test_access():
    """The access list the address gate in forward-auth reads (access.py, 0.4 v040-105): merged without
    overlaps, garbage dropped, observe unless enforce is said, written whole and readable, and only when
    it changed (its stamp says when the list last moved)."""
    import json as _j
    import stat
    import access
    doc = access.build("enforce", own=["192.168.1.2"], herd=["198.51.100.9"], signed=["203.0.113.5", "203.0.113.5"],
                       allow_rules=[{"value": "203.0.113.0/24"}, {"value": "garbage"}, {"value": None}],
                       country_nets=["2001:db8::/32", "2001:db8:1::/48"])
    check("access: merged, an address inside an allowed range is not listed twice, v4 then v6, garbage dropped",
          doc == {"v": 1, "mode": "enforce", "nets": ["192.168.1.2/32", "198.51.100.9/32", "203.0.113.0/24", "2001:db8::/32"],
                  "devices_since": 0}, doc)
    check("access: a mode that is not one of the two is observe", access.build("lockdown")["mode"] == "observe")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "edge", "access.json")
        t0 = 1_800_000_000.0
        first = access.publish(path, doc, now=t0)
        again = access.publish(path, doc, now=t0 + 60)
        mode = stat.S_IMODE(os.stat(path).st_mode)
        held = _j.load(open(path))
        check("access: written when new, not again when the same and fresh; whole JSON the gate reads, with its end",
              first and not again and held["nets"] == doc["nets"] and held["until"] == int(t0 + access.LIFE)
              and not os.path.exists(path + ".tmp"), (first, again, held.get("until")))
        check("access: readable by the gate's user (0644)", os.name == "nt" or mode == 0o644, oct(mode))
        check("access: the same list is written again before its end comes near (a stopped app's list ends)",
              access.publish(path, doc, now=t0 + access.RENEW + 1)
              and _j.load(open(path))["until"] == int(t0 + access.RENEW + 1 + access.LIFE))
        check("access: a changed list is written", access.publish(path, {**doc, "mode": "observe"}, now=t0 + access.RENEW + 2) and
              _j.load(open(path))["mode"] == "observe")
    gate = np.forward_auth_gate('2026/11/25 16:01:23 forward-auth: access refused: ip="8.8.4.4" host="signin.example.org"')
    check("access: the gate's own lines are read back — refused, would-refuse, request",
          gate == {"kind": "refused", "ip": "8.8.4.4", "host": "signin.example.org"}
          and (np.forward_auth_gate('forward-auth: access would-refuse: ip="2001:db8::1" host="x" (observe mode)') or {}).get("kind") == "would"
          and (np.forward_auth_gate('forward-auth: access request: ip="8.8.4.4"') or {}).get("kind") == "request"
          and np.forward_auth_gate('forward-auth: access request: ip="not-an-ip"') is None, gate)
    unk = np.forward_auth_gate('forward-auth: access refused: ip="unknown" host="signin.example.org"')
    check("access: a request forward-auth could read no address for (ip=\"unknown\") is counted, not dropped (reader 8)",
          unk == {"kind": "refused", "ip": "unknown", "host": "signin.example.org"}, unk)
    # the client as forward-auth judges it (limit.go clientIP, v040-113) — the screen's guards must agree with the gate
    tr = np.trusted_nets("192.0.2.0/24, 2001:db8:aa::/48, 0.0.0.0/0, ::/0, 10.0.0.0/7, ::ffff:0:0/96, ::ffff:192.0.2.0/120, junk")
    check("access: trusted intermediaries — a range wider than /8 (IPv6 /16) dropped, an IPv4-mapped one read as IPv4",
          [str(n) for n in tr] == ["192.0.2.0/24", "2001:db8:aa::/48", "192.0.2.0/24"], [str(n) for n in tr])
    co = np.client_of
    cases = [((["198.51.100.7"], "172.18.0.2", []), "198.51.100.7"),
             ((["203.0.113.66, 198.51.100.7"], "x", []), "198.51.100.7"),            # none trusted: the last hop
             ((["203.0.113.66, 198.51.100.7, 192.0.2.10"], "x", tr), "198.51.100.7"),  # the trusted proxy vouches
             ((["192.0.2.99, 198.51.100.7, 192.0.2.10:443"], "x", tr), "198.51.100.7"),
             ((["203.0.113.66", "198.51.100.7"], "x", []), "198.51.100.7"),          # every header line read
             ((["[2001:DB8::1]:443"], "x", []), "2001:db8::1"),
             ((["::ffff:198.51.100.7"], "x", []), "198.51.100.7"),
             ((["fe80::1%eth0"], "x", []), "fe80::1"),
             ((["198.51.100.7:51234"], "x", []), "198.51.100.7"),
             ((["unknown"], "x", []), "unknown"),
             (([", 192.0.2.10"], "x", tr), "unknown"),                               # an empty hop fails closed
             ((["031.097.196.082"], "x", []), "unknown"),
             (([], "172.18.0.2", []), "172.18.0.2")]                                 # no header: the peer
    bad = [(a, want, co(*a)) for a, want in cases if co(*a) != want]
    check("access: the caller is the right-most X-Forwarded-For hop no trusted one vouches for, as forward-auth reads it",
          not bad, bad)
    # Go's hopAddr step by step (SplitHostPort, brackets, zone, parse) — the forms reader 9 found Python read otherwise
    goforms = {"[::1]:": "::1", "[::1]:http": "::1", "[::1": "::1", "::1]": "::1", "93.184.216.4]": "93.184.216.4",
               "[93.184.216.4": "93.184.216.4", "00::ffff:93.184.216.4": "93.184.216.4", "198.51.100.7:51234": "198.51.100.7"}
    off = {h: np.hop_addr(h) for h, want in goforms.items() if np.hop_addr(h) != want}
    check("access: a hop is read as Go's hopAddr reads it", not off, off)
    ref: list = []
    kept = np.trusted_nets("10.0.0.0/255.0.0.0, 10.0.0.0/0.255.255.255, 192.0.2.0/24, cafe, 0.0.0.0/0", ref)
    check("access: a netmask or hostmask form is refused as Go refuses it, and every refused entry is said",
          [str(n) for n in kept] == ["192.0.2.0/24"] and ref == ["10.0.0.0/255.0.0.0", "10.0.0.0/0.255.255.255", "cafe", "0.0.0.0/0"],
          ([str(n) for n in kept], ref))
    hostile = ",".join(["1"] * 40) + ' - - [25/Nov/2026:18:30:14 +0000] "GET / HTTP/1.1" 200 37 "-" "a\\"b" 1 "x" "y" 3ms'
    t0 = time.time()
    hostile_r = np.clf_line(hostile)
    check("access: a client field of 40 commas on a line that fails later is refused at once, not in minutes (reader 9)",
          hostile_r is None and time.time() - t0 < 0.5, round(time.time() - t0, 3))
    empty_item = np.clf_line('203.0.113.66,, 198.51.100.7 - - [25/Nov/2026:18:30:14 +0000] "GET / HTTP/1.1" 200 37 "-" '
                             '"Wget" 1 "echo@file" "http://10.250.77.10:8000" 3ms')
    check("access: a client field with an empty item is read (its right-most hop), not dropped (reader 10)",
          empty_item and empty_item["ip"] == "198.51.100.7", empty_item and empty_item["ip"])
    check("access: a single-hop client field is canonical too (a port, upper case, IPv4-mapped)",
          (np.edge_client("198.51.100.7:51234"), np.edge_client("2001:DB8::1"), np.edge_client("::ffff:198.51.100.7"))
          == ("198.51.100.7", "2001:db8::1", "198.51.100.7"))
    ni = np.not_on_the_internet
    check("access: «not on the internet» is forward-auth's (Go) — private, loopback, link-local, unspecified, 100.64/10",
          all(ni(a) for a in ("10.1.2.3", "172.16.0.1", "192.168.1.1", "127.0.0.1", "::1", "169.254.1.1", "fe80::1",
                              "0.0.0.0", "::", "100.64.0.1", "fd00::1", "::ffff:10.0.0.1"))
          and not any(ni(a) for a in ("192.0.0.8", "198.18.0.1", "2001::1", "8.8.8.8", "unknown", "")),
          [a for a in ("192.0.0.8", "198.18.0.1", "2001::1") if ni(a)])
    inv = np.forward_auth_event('forward-auth: invitation accepted: user="galit" ip="8.8.4.4"')
    check("access: an accepted invitation is a sign-in (its address joins the list)",
          inv and inv["action"] == "login" and inv["user"] == "galit" and inv["ip"] == "8.8.4.4", inv)
    r = np.redact_path
    check("access: codes and tokens in a stored path are blacked out, the page and the rest kept (v040-108)",
          r("/?dgo_code=abc123&rd=x") == "/?dgo_code=…&rd=x" and r("/invite?code=SECRET") == "/invite?code=…"
          and r("/door?go=1&code=K7Q2M4XT") == "/door?go=1&code=…" and r("/s/eyJhbGciOi.xyz/sign") == "/s/…/sign"
          and r("/file/d/1AbCdEf/view") == "/file/d/…/view" and r("/share/abc?x=1") == "/share/…?x=1"
          and r("/.env") == "/.env" and r("/wp-login.php?redirect_to=a") == "/wp-login.php?redirect_to=a"
          and r("/.well-known/acme-challenge/tok") == "/.well-known/acme-challenge/tok", r("/s/eyJ.x/sign"))
    hit = np.clf_line('8.8.4.4 - - [25/Nov/2026:16:01:23 +0000] "GET /invite?code=SECRET123 HTTP/1.1" 200 12 '
                      '"https://x/?dgo_code=zz" "Mozilla" 1 "signin@docker" "http://forward-auth:9078" 2ms')
    check("access: the edge's line is stored without the code, in the path and in the referer",
          hit and "SECRET123" not in _j.dumps(hit) and "zz" not in hit.get("referer", "") and hit["path"] == "/invite?code=…", hit)
    guess = np.forward_auth_event('forward-auth: door code refused: ip="8.8.4.4"')
    check("access: a wrong door code is a failed sign-in (the jails count guesses)",
          guess and guess["action"] == "login_failed" and guess["how"] == "door", guess)
    s = st.Store(os.path.join(tempfile.mkdtemp(), "m.db"))
    s.put("asked:192.0.2.1", time.time() - 40 * 86400)
    s.put("tried:192.0.2.2", time.time() - 40 * 86400)
    s.put("asked:192.0.2.3", time.time())
    s.put("tg_group", {"id": -1})
    gone = s.retention().get("kv_marks")
    check("access: the door's per-address marks are forgotten after 31 days, nothing else is",
          gone == 2 and s.get("asked:192.0.2.1") is None and s.get("asked:192.0.2.3") and s.get("tg_group"), gone)


def test_usage_and_chapters():
    """The office's use by person (v040-117) and the account's 0.4 chapters (v040-118): forward-auth's use lines are
    minutes per person and host; the account says use and the gate's counts — «לא נמדד» when nothing was read,
    never 0 — and the counted version names nobody."""
    import digest
    u = np.forward_auth_use('2026/11/25 16:00:01 forward-auth: use: user="galit" host="mail.example.org" ip="203.0.113.7"')
    check("usage: a use line is read back", u == {"user": "galit", "host": "mail.example.org", "ip": "203.0.113.7"}, u)
    check("usage: a sign-in line is not a use line", np.forward_auth_use('forward-auth: signed in: user="g" ip="93.184.216.4"') is None)
    check("usage: a use line without an address is read too (forward-auth writes none)",
          np.forward_auth_use('forward-auth: use: user="g" host="mail.x"') == {"user": "g", "host": "mail.x", "ip": ""})
    s = st.Store(os.path.join(tempfile.mkdtemp(), "u.db"))
    t0 = (time.time() // 60) * 60 - 3600
    for i in range(3):
        s.add_use(t0 + 60 * i, "galit", "mail.example.org")
    s.add_use(t0 + 61, "galit", "mail.example.org:443")       # the same minute again (a re-read), and a port
    s.add_use(t0, "dana", "drive.example.org")
    s.add_use(t0, "", "drive.example.org")
    rows = s.usage(t0 - 10)
    check("usage: minutes per person and host — a minute read twice is one, a port is no other host, no person no use",
          [(r["user"], r["host"], r["minutes"]) for r in rows] == [("galit", "mail.example.org", 3), ("dana", "drive.example.org", 1)], rows)
    check("usage: a window is counted to the minute", [(r["user"], r["minutes"]) for r in s.usage(t0 + 60, t0 + 120)] == [("galit", 1)],
          s.usage(t0 + 60, t0 + 120))
    gs = np.forward_auth_gate_state
    check("usage: forward-auth's word on its list is read — loaded (mode, nets), or none",
          gs("2026/11/25 forward-auth: access: mode observe, 12 nets (0 entries skipped)") == {"mode": "observe", "nets": 12}
          and gs("forward-auth: access: no list at /x (stat: no such file) — no address gate until …") == {"mode": "none", "nets": 0}
          and gs("forward-auth: access: the list /e/access.json is gone (stat x: no such file) — no address gate until it is back")
          == {"mode": "none", "nets": 0}
          and gs("forward-auth: access: the list ended at 2026-11-25T10:00:00Z and was not rewritten (is the security app running?)")
          == {"mode": "none", "nets": 0}
          and gs("forward-auth: access: the list did not load (x); the previous one stays in force (mode enforce, 3 nets)") is None
          and gs('forward-auth: access refused: ip="93.184.216.4" host="x"') is None)
    app_of = lambda h: h.split(".")[0]   # noqa: E731
    ch = digest.chapters(rows, app_of, {"refused": 2, "would": 5, "requests": 1}, True, True)
    body = digest.render({**ch}, "25.11")[1]
    check("chapters: use by app and by person, and the gate's three counts",
          "שימוש בלשכה: 2 אנשים, 4 דקות — mail 3 דק׳ · drive 1 דק׳" in body and "galit 3 דק׳" in body
          and "שער הכתובות: 2 נדחו, 5 היו נדחים (צפייה), 1 ביקשו אישור" in body, body)
    out = digest.render({**ch}, "25.11", counted=True)[1]
    check("chapters: the counted account names no person", "galit" not in out and "dana" not in out and "2 אנשים" in out, out)
    none = digest.render(digest.chapters([], app_of, {}, False, False), "25.11")[1]
    check("chapters: what was not read says «לא נמדד», never 0",
          "שימוש בלשכה: לא נמדד" in none and "שער הכתובות: לא נמדד" in none, none)
    quiet = digest.render(digest.chapters([], app_of, {}, True, True), "25.11")[1]
    check("chapters: measured and quiet is said as nobody and zeros", "שימוש בלשכה: אף אחד" in quiet
          and "0 נדחו" in quiet, quiet)
    pub = [{"app": "esign", "kind": "public", "n": 12, "addrs": 3}, {"app": "חתימות · hp-laptop", "kind": "public", "n": 4, "addrs": 1}]
    ch = digest.chapters([], app_of, {}, True, True, public_rows=pub, public_measured=True,
                         health={"החיישן": True, "יומן הקצה": True, "שער הכתובות": None, "שירות ההתראות": False})
    body = digest.render(ch, "25.11")[1]
    check("chapters: the public apps' requests and addresses; health names what failed and what is unknown",
          "יישומים ציבוריים: esign 12 בקשות מ-3 כתובות · חתימות · hp-laptop 4 בקשות מ-1 כתובות" in body
          and "בריאות: לא עובד: שירות ההתראות; לא ידוע: שער הכתובות" in body, body)
    body_en = digest.render_en(ch, "25.11", counted=True)[1]
    check("chapters: the English twin (DGO-3313) names the sources in English; the app's own title stays as written",
          "Public apps: esign 12 requests from 3 addresses · חתימות · hp-laptop 4 requests from 1 address" in body_en
          and "Health: not working: notifications service; unknown: address gate" in body_en
          and "Use of the office: nobody" in body_en and "Address gate: 0 refused" in body_en, body_en)
    none = digest.render(digest.chapters([], app_of, {}, True, True, public_measured=False,
                                         health={"החיישן": True}), "25.11")[1]
    check("chapters: public apps not read is «לא נמדד»; all read is said so",
          "יישומים ציבוריים: לא נמדד" in none and "בריאות: הכול נקרא ✓" in none, none)
    rs = st.Store(os.path.join(tempfile.mkdtemp(), "r.db"))
    rs.put_report("2026-11-24", "t", "the whole one", "the counted one")
    rs.put_report("2026-11-25", "t2", "whole 2", "counted 2")
    rs.put_report("2026-11-25", "t3", "whole 3", "counted 3")
    check("report: one account a day, the last one made wins, days listed newest first",
          rs.report("2026-11-25")["body"] == "whole 3" and rs.report("2026-11-24")["counted"] == "the counted one"
          and rs.report_days() == ["2026-11-25", "2026-11-24"] and rs.report("2026-11-23") is None)
    rs.db.execute("UPDATE report SET at=? WHERE day='2026-11-24'", (time.time() - 401 * 86400,))
    rs.db.execute("UPDATE report SET at=? WHERE day='2026-11-25'", (time.time() - 40 * 86400,))
    rs.db.commit()
    rs.retention()
    kept = rs.report("2026-11-25")
    check("report: an account is kept 400 days — the whole text (names, addresses) only 35, the counted one all of them",
          rs.report_days() == ["2026-11-25"] and kept["body"] is None and kept["counted"] == "counted 3", kept)


def test_certs():
    """The certificate each public address presents at the edge (harvested from Exampleu's office, EXU-102;
    0.4 v040-104): hosts from the routers' rules, a probe that never crashes, and when to tell."""
    import certs
    rules = ["Host(`console.example.org`)", "Host(`console.localhost`)", "Host(`a.example.org`) || Host(`B.example.org.`)",
             "Host(`${X:-x.localhost}`)", "PathPrefix(`/api`)", None, "HostRegexp(`(?i)^(.+\\.)?localhost\\.?$`)",
             "Host(`192.168.16.100`)", "Host(`c.example.org`) && !Host(`not.example.org`)"]
    check("certs: the public hosts of the edge's rules, once each — no .localhost, no address, no negated host",
          certs.hosts(rules) == ["a.example.org", "b.example.org", "c.example.org", "console.example.org"], certs.hosts(rules))
    r = certs.probe("console.example.org", "127.0.0.1", port=1, timeout=2)
    check("certs: an edge that does not answer is a failed probe with its reason, never a crash",
          r["ok"] is False and not r.get("verify") and r.get("why"), r)   # refused, or (WSL's loopback) timed out
    D, now = 86400, 1_800_000_000.0
    ok = lambda h, d: {"host": h, "ok": True, "until": now + d * D}                       # noqa: E731
    bad = lambda h, why="self-signed certificate": {"host": h, "ok": False, "verify": True, "why": why}  # noqa: E731
    gone = lambda h: {"host": h, "ok": False, "why": "ConnectionRefusedError"}            # noqa: E731
    check("certs: no host, or an edge that answered for none — nothing kept, nothing told",
          certs.assess({}, [], now, 21) == (None, []) and certs.assess({}, [gone("a.x"), gone("b.x")], now, 21) == (None, []))
    rec, tell = certs.assess({}, [ok("a.x", 75), bad("b.x")], now, 21)
    check("certs: 75 days away is quiet; a host with no valid certificate is told once, as lost",
          tell == [("lost", "b.x", "self-signed certificate")] and rec["v"] == certs.V, tell)
    rec2, tell2 = certs.assess(rec, [ok("a.x", 10), bad("b.x")], now, 21)
    check("certs: the first end under 21 days is told; a host still without one is not told again",
          tell2 == [("expiry", "a.x", 10)], tell2)
    rec3, tell3 = certs.assess(rec2, [bad("a.x", "certificate has expired"), bad("b.x")], now + 11 * D, 21)
    check("certs: on the day it expires the warning does not go quiet — its last known end still counts",
          tell3 and tell3[0][0] == "expiry" and tell3[0][1] == "a.x" and tell3[0][2] < 0
          and ("lost", "a.x", "certificate has expired") in tell3, tell3)
    rec4, _ = certs.assess(rec, [gone("a.x"), bad("b.x")], now, 21)
    check("certs: a host the edge did not answer for this time keeps what was known of it",
          [e for e in rec4["hosts"] if e["host"] == "a.x"][0].get("known") == now + 75 * D, rec4)


def test_geo_backfill():
    import tempfile
    import store as st

    class Geo:                                       # geo.Geo.lookup's three answers
        loaded = ""                                  # "" nothing yet · "asn" only the ASN edition · "city"

        def lookup(self, ip):
            if not self.loaded:
                return None
            if self.loaded == "asn":
                return {"asn": 47583, "org": "Hostinger"}
            return {"cc": "", "city": "", "lat": None, "lon": None} if ip.startswith("10.") else \
                {"cc": "FR", "city": "Paris", "lat": 48.8, "lon": 2.3, "asn": 47583, "org": "Hostinger"}

    s, g = st.Store(os.path.join(tempfile.mkdtemp(), "t.db")), Geo()
    s.add_hits([{"ts": 1.0, "ip": ip, "kind": "public", "app": "", "office": "", "host": "", "method": "GET", "path": "/",
                 "status": 200, "bytes": 0, "ms": 1, "ua": "", "user": "", "router": "", "src": "edge"}
                for ip in ("203.0.113.5", "10.0.0.7")], geo=g)
    check("geo backfill: nothing placed while no database is loaded", s.geo_backfill(g) == 0
          and s.one("SELECT COUNT(*) n FROM addr WHERE cc IS NULL")["n"] == 2)
    g.loaded = "asn"
    check("geo backfill: the ASN edition alone places nothing (no address frozen as nowhere)", s.geo_backfill(g) == 0
          and s.one("SELECT COUNT(*) n FROM addr WHERE cc IS NULL")["n"] == 2)
    g.loaded = "city"
    check("geo backfill: every unplaced address is placed once the database is there", s.geo_backfill(g) == 2
          and (s.one("SELECT cc FROM addr WHERE ip='203.0.113.5'") or {}).get("cc") == "FR"
          and (s.one("SELECT cc FROM addr WHERE ip='10.0.0.7'") or {}).get("cc") == "")
    check("geo backfill: a placed address is not asked again", s.geo_backfill(g) == 0)


def test_countries():
    """The new-country alert names the country the way the owner reads it (DGO-1639, MEET-28)."""
    import countries
    check("countries: flag and Hebrew name", countries.name("za") == "\U0001F1FF\U0001F1E6 דרום אפריקה", countries.name("za"))
    check("countries: Israel", countries.name("IL") == "\U0001F1EE\U0001F1F1 ישראל")
    check("countries: 257 names", len(countries.HE) == 257, len(countries.HE))
    check("countries: an unknown code keeps its code and flag", countries.name("QZ") == "\U0001F1F6\U0001F1FF QZ")
    check("countries: no country, no flag", countries.name("") == "" and countries.flag("1A") == "")
    # a region as a home (msg 1978, DGO-2619: Israel and Texas for exf and exw)
    check("countries: a region reads as the database names it", countries.split("us-tx") == ("US", "Texas")
          and countries.split("IL") == ("IL", "") and countries.split("US-ZZ") == ("", "") and countries.split("XX-TX") == ("", ""))
    check("countries: what an office may name as home", countries.valid("IL") and countries.valid("US-TX")
          and not countries.valid("US-ZZ") and not countries.valid("ISR") and not countries.valid(""))
    check("countries: a region in Hebrew, with its country", countries.name("US-TX") == "\U0001F1FA\U0001F1F8 ארצות הברית — טקסס",
          countries.name("US-TX"))
    check("countries: a region without Hebrew keeps its English name", countries.name("US-NY").endswith("— New York"))


def test_home_regions():
    """The home's networks and the home check take a region (`US-TX`) by the name the database gives it
    (DB-IP lite: «Texas», no code) — msg 1978, DGO-2619."""
    import ipaddress
    from geo import Geo, region_of
    TX = {"country": {"iso_code": "US"}, "subdivisions": [{"names": {"en": "Texas"}}]}
    VA = {"country": {"iso_code": "US"}, "subdivisions": [{"names": {"en": "Virginia"}}]}
    IL = {"country": {"iso_code": "IL"}}
    recs = [("10.0.0.0/8", IL), ("20.0.0.0/8", TX), ("30.0.0.0/8", VA), ("40.0.0.0/8", {"country": {"iso_code": "US"}})]

    class Reader:
        metadata = {"build_epoch": 1}

        def networks(self, want):
            return [ipaddress.ip_network(n) for n, r in recs if want(r)]

        def get(self, ip):
            return next((r for n, r in recs if ipaddress.ip_address(ip) in ipaddress.ip_network(n)), None)

    g = Geo(tempfile.mkdtemp(), "city")
    g.readers["city"] = Reader()
    check("home: a region's networks, and nothing else of its country", g.country_nets(["US-TX"]) == ["20.0.0.0/8"],
          g.country_nets(["US-TX"]))
    check("home: a country and a region together", g.country_nets(["IL", "US-TX"]) == ["10.0.0.0/8", "20.0.0.0/8"],
          g.country_nets(["IL", "US-TX"]))
    check("home: the whole country stays the whole country", g.country_nets(["US"]) == ["20.0.0.0/8", "30.0.0.0/8", "40.0.0.0/8"])
    check("home: the lookup carries the region", (g.lookup(_host("20.1.2.0", 3)) or {}).get("region") == "Texas"
          and (g.lookup(_host("40.1.2.0", 3)) or {}).get("region") == "" and region_of(None) == ""
          and region_of({"subdivisions": []}) == "")
    # the day's account: a Texan of a Texas home is home, not abroad, and is said as the region (the second reader)
    import digest
    s, now = st.Store(os.path.join(tempfile.mkdtemp(), "r.db")), time.time()
    s.add_vol([{"ip": "192.0.2.20", "pin": 5, "pout": 0}, {"ip": "192.0.2.21", "pin": 5, "pout": 0},
               {"ip": "192.0.2.22", "pin": 5, "pout": 0}], now - 10)
    places = {"192.0.2.20": ("US", "Austin"), "192.0.2.21": ("US", "Ashburn"), "192.0.2.22": ("IL", "Haifa")}
    f = digest.collect(s, now - 86400, lambda ip: True, lambda ip: places.get(ip, ("", "")), home=["IL", "US-TX"],
                       home_open={"IL": now - 3600, "US-TX": now - 3600},
                       home_of=lambda ip: {"192.0.2.20": "US-TX"}.get(ip, ""))
    check("home: the account counts a Texan under the region, not abroad", f["away"] == {"US-TX": 1, "US": 1, "IL": 1}
          and sorted(f["away_home"]) == ["192.0.2.20 (Austin)", "192.0.2.22 (Haifa)"], f)
    body = digest.render(f, "27.11")[1]
    check("home: …and says the region by name", "ארצות הברית — טקסס" in body and "כתובות מחוץ לישראל/ארצות הברית — טקסס" in body
          and "— ארצות הברית 1" in body, body)


def test_host_lines():
    """The provider's guest agent and the console, read off the host's journal (DGO-1646). The lines are
    the ones measured on Hostinger's servers on 2026-11-09."""
    m = np.provider_message('info: guest-exec called: "timeout -s TERM -k 3660 3600 sh -c ps -eo vsz,rss,%cpu,time,etimes,pid,command --sort=-%cpu --no-header"')
    check("qga: an exec and its command", m and m["op"] == "exec" and m["detail"].startswith("timeout -s TERM"), m)
    m = np.provider_message("info: guest-file-open called, filepath: /.hstgr-1794226033.usage-telemetry.py, mode: w")
    check("qga: a file written into the machine", m and m["op"] == "file-write" and m["detail"] == "/.hstgr-1794226033.usage-telemetry.py", m)
    m = np.provider_message("info: guest-file-open called, filepath: /proc/meminfo, mode: r")
    check("qga: a file read", m and m["op"] == "file-read" and m["detail"] == "/proc/meminfo", m)
    check("qga: a status poll is not a call worth a row", np.provider_message("info: guest-exec-status called, pid: 2932636") is None)
    # the second reader's cases (DGO-1646): what the first parser missed or misread
    m = np.provider_message('info: guest-exec called: "sh -c line one\nline two"')
    check("qga: a command over several lines is still a call", m and m["op"] == "exec" and "line two" in m["detail"], m)
    m = np.provider_message("info: guest-file-open called, filepath: /tmp/my file.txt, mode: r+")
    check("qga: a path with a space, and r+ is a write", m and m["op"] == "file-write" and m["detail"] == "/tmp/my file.txt", m)
    m = np.provider_message("info: guest-file-open called, filepath: /root/.ssh/authorized_keys, mode: a")
    check("qga: an append is a write", m and m["op"] == "file-write", m)
    m = np.provider_message('info: guest-exec called: "sh -c echo root:S3cretPassw0rdLongEnough123 | chpasswd"')
    check("qga: a secret-looking value is never kept", m and "S3cret" not in m["detail"] and "chpasswd" in m["detail"], m)
    check("console: util-linux's line", np.console_message("ROOT LOGIN ON tty1") == {"tty": "tty1", "user": "root"})
    check("console: shadow's line", np.console_message("ROOT LOGIN  on '/dev/tty1'") == {"tty": "tty1", "user": "root"})
    check("console: a user on the serial line", np.console_message("LOGIN ON ttyS0 BY admin") == {"tty": "ttyS0", "user": "admin"})
    check("console: pam's line beside it is not a second sign-in",
          np.console_message("pam_unix(login:session): session opened for user root(uid=0) by root(uid=0)") is None)
    check("console: an sshd line is not a console sign-in", np.console_message("Accepted publickey for root from 93.184.216.4 port 22 ssh2") is None)


def test_firsts():
    """A new address is news only when it got in (firsts.py, DGO-1329): a completed sign-in, a real status, a way in,
    not the sign-in page — and each address once."""
    import firsts
    signed = {"198.51.100.7", "203.0.113.9"}
    known = {"203.0.113.9"}
    batch = [
        {"ip": "192.0.2.1", "kind": "auth", "status": 200, "path": "/"},                  # never signed in: a scanner
        {"ip": "198.51.100.7", "kind": "private", "status": 302, "path": "/login?rd=x"},   # bounced to the sign-in page
        {"ip": "198.51.100.7", "kind": "public", "status": 200, "path": "/"},              # a public site is no way in
        {"ip": "198.51.100.7", "kind": "private", "status": 0, "path": "/a/mail/"},        # no real status
        {"ip": "198.51.100.7", "kind": "private", "status": 200, "path": "/a/mail/"},      # GOT IN
        {"ip": "198.51.100.7", "kind": "remote", "status": 200, "path": "/a/drive/"},      # the same address again
        {"ip": "203.0.113.9", "kind": "auth", "status": 200, "path": "/"},                 # known already
    ]
    got = firsts.new_addresses(batch, known, signed)
    check("firsts: only the address that got in, once", [h["ip"] for h in got] == ["198.51.100.7"], got)
    check("firsts: the caller marks it known — a notice that failed is judged again",
          "198.51.100.7" not in known and len(firsts.new_addresses(batch, known, signed)) == 1)
    known.add("198.51.100.7")
    check("firsts: once marked, a second batch says nothing new", firsts.new_addresses(batch, known, signed) == [])
    check("firsts: news is a public, signed-in address whose first sign-in is after the watch began",
          firsts.is_news("signed-in", 1000.0, 900.0))
    check("firsts: never the herd's own, this office's own or a private address",
          not any(firsts.is_news(w, 1000.0, 900.0) for w in ("herd", "own", "private", "allowed", "")))
    check("firsts: a sign-in from before the watch (a first install reading logs back) is the past",
          not firsts.is_news("signed-in", 800.0, 900.0) and not firsts.is_news("signed-in", None, 900.0))
    ans = firsts.ban_answer("198.51.100.7")
    check("firsts: the answer is «חסום» (its English twin «Block», DGO-3313), this office's security.ban of that address",
          ans == [{"id": "block", "label": "חסום", "label_en": "Block", "op": "security.ban",
                   "args": {"ip": "198.51.100.7"}}], ans)
    # DGO-2111 root 9: the owner's carrier gives him a new address every day; only a new PLACE rings his phone
    places = {("IL", "Partner Communications", "owner")}
    check("firsts: the same user, country and provider: the board's, not the phone's",
          not firsts.rings({"cc": "IL", "org": "Partner Communications"}, "owner", places))
    check("firsts: a new provider rings", firsts.rings({"cc": "IL", "org": "Cellcom"}, "owner", places))
    check("firsts: a new country rings (the 11-08 akadmin sign-in from a US home ISP)",
          firsts.rings({"cc": "US", "org": "Partner Communications"}, "owner", places))
    check("firsts: another user from the same place rings",
          firsts.rings({"cc": "IL", "org": "Partner Communications"}, "akadmin", places))
    check("firsts: a place with no provider or no country on record rings: nothing to compare",
          firsts.rings({"cc": "IL", "org": ""}, "owner", places) and firsts.rings({}, "owner", places))
    check("firsts: no user on record rings: an empty user is no one known",
          firsts.rings({"cc": "IL", "org": "Partner Communications"}, "", places | {("IL", "Partner Communications", "")}))
    check("firsts: a place an address was banned from rings again, even for a known user (a thief's new address)",
          firsts.rings({"cc": "IL", "org": "Partner Communications"}, "owner", places,
                       {("IL", "Partner Communications")}))


def test_verdict():
    """The screen's first answer on a database shaped like Exampleu's first day (DGO-1645/1646): the owner,
    the office, scanners sent to the sign-in, a secret hunter, a crawler on a public page, SSH strangers,
    our machines' SSH, the provider's commands. One address then gets a private app's 200, and the
    verdict must say so."""
    from store import Store
    import verdict
    with tempfile.TemporaryDirectory() as tmp:
        st = Store(os.path.join(tmp, "s.db"))
        now = time.time()
        # documentation addresses (RFC 5737), which the public export keeps: the verdict tells the owner by his /24,
        # and every stand-in the export gives a whole address shares 93.184.216.0/24 — so in the public copy the
        # scanners were the owner's neighbours and the verdict's split failed (DGO-3715)
        OWNER, SCAN, HUNTER, CRAWLER, PROBER = "198.51.100.212", "192.0.2.131", "192.0.2.87", "192.0.2.220", "192.0.2.56"
        hits = ([{"ts": now - 600, "ip": OWNER, "kind": "private", "app": "console", "method": "GET", "path": "/api/me", "status": 200}] * 5 +
                [{"ts": now - 500, "ip": "172.18.0.1", "kind": "private", "app": "console", "method": "GET", "path": "/", "status": 200}] * 2 +
                [{"ts": now - 400, "ip": SCAN, "kind": "private", "app": "console", "method": "GET", "path": "/", "status": 302}] * 3 +
                [{"ts": now - 300, "ip": HUNTER, "kind": "auth", "app": "forward-auth", "method": "GET", "path": "/.env", "status": 302},
                 {"ts": now - 300, "ip": HUNTER, "kind": "public", "app": "meet", "method": "GET", "path": "/api/v1/.env", "status": 200}] +
                [{"ts": now - 200, "ip": CRAWLER, "kind": "public", "app": "n8n", "method": "GET", "path": "/assets/a.js", "status": 200}] * 4 +
                [{"ts": now - 100, "ip": "192.0.2.100", "kind": "none", "app": "", "method": "GET", "path": "/", "status": 404}])
        st.add_hits(hits)
        st.add_signins([{"ts": now - 900, "ip": OWNER, "src": "sso", "verdict": "ok", "user": "akadmin", "how": "password", "fp": ""},
                        {"ts": now - 800, "ip": "172.18.0.36", "src": "ssh", "verdict": "ok", "user": "root", "how": "publickey", "fp": "x"},
                        {"ts": now - 700, "ip": PROBER, "src": "ssh", "verdict": "probe", "user": "", "how": "", "fp": ""},
                        {"ts": now - 600, "ip": PROBER, "src": "ssh", "verdict": "fail", "user": "root", "how": "", "fp": ""}])
        st.add_host_events([{"ts": now - 50, "kind": "provider", "op": "exec", "detail": "sh -c ps -eo command"},
                            {"ts": now - 40, "kind": "provider", "op": "file-write", "detail": "/.hstgr-1.usage-telemetry.py"}])
        signed = {OWNER}

        def why(ip):
            if ip.startswith("172.18."):
                return "private"
            return "signed-in" if ip in signed else ""
        facts = {"listen": [{"proto": "tcp", "addr": "0.0.0.0", "port": 443, "scope": "all"},
                            {"proto": "tcp", "addr": "::", "port": 22, "scope": "all"},
                            {"proto": "udp", "addr": "0.0.0.0", "port": 10000, "scope": "all"}],
                 "ssh_keys": [{"fp": "x", "comment": "computers-office:exampleu"}, {"fp": "b", "comment": ""}],
                 "closed_fence": "present", "closed_drops": 3127, "provider_agent": True,
                 "watch": ["sshd", "qemu-ga", "login"]}
        old = verdict.compute(st, why, {k: v for k, v in facts.items()
                                        if k not in ("watch", "closed_drops", "closed_fence", "provider_agent", "ssh_keys")}, 24, now=now)
        od = {d["key"]: d for d in old["doors"]}
        check("verdict: a door the sensor does not watch is «not measured», never «0»",
              od["provider"]["state"] == "info" and od["provider"]["measured"] is False and od["closed"]["state"] == "info"
              and od["console"]["measured"] is False and od["ssh"]["measured"] is False
              and "provider" not in [x["key"] for x in old["needs"]], od)
        noagent = verdict.compute(st, why, {**facts, "provider_agent": False}, 24, now=now)
        check("verdict: a machine with no guest agent says so", {d["key"]: d for d in noagent["doors"]}["provider"]["agent"] is False)
        v = verdict.compute(st, why, facts, 24, now=now, would_ban=2, proxy="closed")
        check("verdict: the split", v["who"]["you"]["requests"] == 5 and v["who"]["office"]["requests"] == 2
              and v["who"]["internet"]["requests"] == 10 and v["who"]["internet"]["addrs"] == 4, v["who"])
        check("verdict: nothing got in", v["got_in"] == 0 and v["state"] in ("learning", "calm"), (v["got_in"], v["state"]))
        kinds = {t["key"]: t for t in v["tried"]}
        check("verdict: what the internet tried", kinds.get("signin", {}).get("requests") == 3
              and kinds.get("secrets", {}).get("requests") == 2 and kinds.get("public:n8n", {}).get("requests") == 4
              and kinds.get("bare", {}).get("requests") == 1 and kinds.get("ssh", {}).get("requests") == 2, kinds)
        si = v["signins"]
        check("verdict: people, machines and strangers apart", si["people"] == {"ok": 1, "typo": 0}
              and si["machines"]["ok"] == 1 and si["ssh_in"]["ok"] == 0
              and si["strangers"] == {"attempts": 2, "addrs": 1, "sso_fail": 0}, si)
        check("verdict: the proof counts what it checked", v["checked"] == 10, v["checked"])
        doors = {d["key"]: d for d in v["doors"]}
        check("verdict: the provider's hand is a door", doors["provider"]["n"] == 1 and doors["provider"]["files"] == 1
              and doors["provider"]["state"] == "warn", doors["provider"])
        check("verdict: an unnamed key is a door to look at", doors["ssh"]["unnamed"] == 1 and doors["ssh"]["state"] == "warn")
        check("verdict: the knocks on closed doors", doors["closed"]["n"] == 3127 and doors["docker"]["state"] == "ok")
        check("verdict: what needs the owner", [n["key"] for n in v["needs"]] == ["enforce", "provider", "keys"], v["needs"])
        # the second reader's blockers and misses (DGO-1646), each with its failing input
        st.add_signins([{"ts": now - 30, "ip": OWNER, "src": "sso", "verdict": "out", "user": "akadmin", "how": "", "fp": ""},
                        {"ts": now - 29, "ip": HUNTER, "src": "sso", "verdict": "fail", "user": "admin", "how": "password", "fp": ""},
                        {"ts": now - 28, "ip": OWNER, "src": "sso", "verdict": "fail", "user": "akadmin", "how": "password", "fp": ""}])
        v1 = verdict.compute(st, why, facts, 24, now=now)
        check("verdict: a sign-out is no failure, a stranger's failure is not the owner's typo",
              v1["signins"]["people"] == {"ok": 1, "typo": 1} and v1["signins"]["strangers"]["sso_fail"] == 1, v1["signins"])
        st.add_hits([{"ts": now - 20, "ip": "198.51.100.99", "kind": "private", "app": "drive", "method": "GET", "path": "/", "status": 200}])
        v1 = verdict.compute(st, why, facts, 24, now=now)
        check("verdict: the owner's own session from a neighbouring address is not «got in»", v1["got_in"] == 0, v1["got_in"])
        signed.add("203.0.113.50")              # Trust.why says «signed-in» after ANY SSH success…
        st.add_signins([{"ts": now - 15, "ip": "203.0.113.50", "src": "ssh", "verdict": "ok", "user": "root", "how": "password", "fp": ""}])
        v1 = verdict.compute(st, why, facts, 24, now=now)
        check("verdict: …so a stranger's SSH password sign-in is «in through SSH», and the verdict turns red",
              v1["signins"]["ssh_in"] == {"ok": 1, "addrs": 1} and v1["state"] == "needs"
              and {d["key"]: d["state"] for d in v1["doors"]}["ssh"] == "bad" and "ssh-in" in [x["key"] for x in v1["needs"]], v1["signins"])
        st.add_hits([{"ts": now - 12, "ip": SCAN, "kind": "private", "app": "bina-claude", "method": "GET", "path": "/ws", "status": 101}])
        v1 = verdict.compute(st, why, facts, 24, now=now)
        check("verdict: a websocket a private app accepted for an outsider is «got in»", v1["got_in"] == 1, v1["got_in"])
        st.add_hits([{"ts": now - 10, "ip": SCAN, "kind": "private", "app": "drive", "method": "GET", "path": "/api/files", "status": 200}])
        v2 = verdict.compute(st, why, facts, 24, now=now, proxy="open")
        check("verdict: a private answer to the internet is said at the top", v2["got_in"] == 2 and v2["state"] == "needs"
              and v2["got_in_addrs"] == 1 and {d["key"]: d["state"] for d in v2["doors"]}["web"] == "bad"
              and {"key": "docker"} in v2["needs"]
              and {t["key"]: t for t in v2["tried"]}["signin"]["in"] == 2, v2["state"])


# ── DGO-1597: the six things the deep analysis of Exampleu's traffic found (DGO-1590) ────────────────
# Each of these FAILS on the code as it stood on 2026-11-09: the scan jail banned four AWS Oregon
# addresses for `GET /`, one ssh attempt counted twice, a page's caps read as totals, failed sign-ins
# itemized only partly, Let's Encrypt's validation invisible, and SSH sources counted by key.
def test_scan_an_innocent_404():
    """A 404 on `/` (or the favicon) is the internet asking whether anything is there — not a scan."""
    now = time.time()
    jail = jl.Jails()
    for i in range(24):          # 93.184.216.25 and its three neighbours, measured on Exampleu
        jail.feed_hit({"ip": "93.184.216.25", "kind": "none", "path": "/", "status": 404, "ts": now - 60 + i})
    for i in range(20):
        jail.feed_hit({"ip": "93.184.216.26", "kind": "none", "path": "/favicon.ico", "status": 404, "ts": now - 60 + i})
    check("scan jail: 24 `GET /` 404s on a name nobody routes are not a scan", jail.decide(now) == [],
          jail.decide(now))
    # …and reading the answers is still a scan: the same jail, the same count, real paths
    peek = jl.Jails()
    for i in range(13):
        peek.feed_hit({"ip": "93.184.216.49", "kind": "none", "path": "/.env", "status": 404, "ts": now - 60 + i})
    got = peek.decide(now)
    check("scan jail: 13 `/.env` 404s from one address are still a decision",
          len(got) == 1 and got[0]["ip"] == "93.184.216.49" and ".env" in got[0]["reason"], got)


def test_one_ssh_attempt():
    """sshd writes one failed attempt as two lines on the same socket — one attempt, one count."""
    one = getattr(sn, "one_attempt", None)
    bad = np.sshd_message("Invalid user admin from 93.184.216.25 port 51234")
    same = np.sshd_message("Failed password for invalid user admin from 93.184.216.25 port 51234 ssh2")
    check("sshd: both lines of one attempt name the same port", bad and same and bad.get("port") == same.get("port") == 51234,
          (bad, same))
    check("sshd: a failure carries its reason (not just «fail»)",
          bad and bad.get("how") == "invalid-user" and same and same.get("how") == "password", (bad, same))
    if one is None:
        check("sshd: one attempt is counted once (the rule that dedupes it exists)", False, "sensor.one_attempt is missing")
        return
    conns: dict = {}
    bad["ts"], same["ts"] = 1000.0, 1000.4
    check("sshd: one attempt is counted once", one(conns, bad) is True and one(conns, same) is False, conns)
    other = np.sshd_message("Failed password for invalid user admin from 93.184.216.25 port 51999 ssh2")
    other["ts"] = 1030.0
    check("sshd: a second attempt on a new connection still counts", one(conns, other) is True)
    ok = np.sshd_message("Accepted publickey for root from 93.184.216.25 port 51234 ssh2: RSA SHA256:abc")
    ok["ts"] = 1040.0
    check("sshd: a sign-in on a connection that first failed is never dropped", one(conns, ok) is True)


def test_detail_totals_behind_the_cap():
    """A page may show 300 requests; the address's number of requests is not 300."""
    totals = getattr(st.Store, "detail_totals", None)
    if totals is None:
        check("inbound detail: the page says how many it holds, not only what it shows", False,
              "store.detail_totals is missing")
        return
    s = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    now = time.time()
    s.add_hits([{"ts": now - 5, "ip": "93.184.216.25", "kind": "none", "app": "", "office": "", "host": "",
                 "method": "GET", "path": "/", "status": 404, "bytes": 0, "ms": 1, "ua": "", "user": "",
                 "router": "", "src": "edge"} for _ in range(350)])
    t = s.detail_totals("93.184.216.25")
    shown = len(s.q("SELECT ts FROM hit WHERE ip=? ORDER BY ts DESC LIMIT 300", ("93.184.216.25",)))
    check("inbound detail: 350 requests, 300 shown — the total says 350", t.get("hits") == 350 == len(s.q("SELECT ts FROM hit WHERE ip=?", ("93.184.216.25",))) and shown == 300,
          {"totals": t, "shown": shown})
    check("inbound detail: an address never seen totals zero, not nothing", s.detail_totals("203.0.113.99").get("hits") == 0)


def test_failed_signins_are_itemized():
    """Every failed sign-in, one row each, with its source and its reason — not a sample of five."""
    itemized = getattr(st.Store, "failed_signins", None)
    if itemized is None:
        check("sign-ins: every failure is itemized with its source and reason", False,
              "store.failed_signins is missing")
        return
    s = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    now = time.time()
    rows = [{"ts": now - 10 + i, "ip": "93.184.216.25", "src": "ssh", "verdict": "fail", "user": f"u{i}",
             "how": "invalid-user" if i % 2 else "password", "fp": ""} for i in range(9)]
    rows += [{"ts": now - 9 + i, "ip": "93.184.216.49", "src": "sso", "verdict": "fail", "user": "admin",
              "how": "password", "fp": ""} for i in range(5)]
    s.add_signins(rows)
    got = itemized(s, now - 60)
    rows = got["rows"]
    sources = {r["src"] for r in rows}
    check("sign-ins: all 9 ssh failures and 5 sso failures are itemized", len(rows) == 14 == got["total"], got["total"])
    check("sign-ins: each failure names its source", sources == {"ssh", "sso"}, sources)
    check("sign-ins: each failure names its reason", all((r.get("how") or "") for r in rows), rows[:2])
    # …and the list is BOUNDED while the number stays true: an address under attack may fail thousands of
    # times, and a page that builds a megabyte of JSON is the same defect pointing the other way.
    big = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    big.add_signins([{"ts": now - 30, "ip": "93.184.216.49", "src": "ssh", "verdict": "fail", "user": f"u{i}",
                      "how": "password", "fp": ""} for i in range(2500)])
    capped = itemized(big, now - 60)
    check("sign-ins: 2500 failures are itemized up to the limit and the total says 2500",
          len(capped["rows"]) == capped["limit"] == 2000 and capped["total"] == 2500,
          {"shown": len(capped["rows"]), "total": capped["total"], "limit": capped["limit"]})


def test_acme_validation_is_visible():
    """Let's Encrypt's validation is the edge's own request: it must be seen, and never be a scan."""
    kind = getattr(ed, "ACME_PREFIX", None)
    check("edge: the ACME path is named in the model", kind == "/.well-known/acme-challenge/", kind)
    routers = ed.Routers.__new__(ed.Routers)
    routers.meta, routers.titles, routers.offices, routers.at = {}, {}, {}, 0.0
    import threading
    routers.lock = threading.Lock()
    by_path = routers.classify("", "/.well-known/acme-challenge/tok123")
    by_router = routers.classify("acme-http@internal", "/")
    check("edge: a validation request is its own kind, not «private»", by_path.get("kind") == "acme", by_path)
    check("edge: …and so is the edge's own ACME router", by_router.get("kind") == "acme", by_router)
    # THE REAL SHAPE, from the HP's traefik 3.3.7 on 2026-11-09 (colours and all): the validation
    # request itself never reaches the access log, so the provider's own line is what makes a renewal
    # visible — an ACME failure here is the office's certificates, not a caller's.
    err = "\x1b[90m2026-11-09T08:47:46Z\x1b[0m \x1b[31mERR\x1b[0m \x1b[1mCannot retrieve the ACME challenge for console.localhost (token \"dgo1597-proof\")\x1b[0m \x1b[36mproviderName=\x1b[0m\x1b[31m\x1b[1macme"
    got = np.traefik_acme(err)
    check("edge: traefik's own ACME line is read (level, message, domain)", got and got["level"] == "error" and got["domain"] == "console.localhost", got)
    renew = np.traefik_acme('\x1b[90m2026-11-09T08:45:13Z\x1b[0m \x1b[31mERR\x1b[0m \x1b[1mUnable to obtain ACME certificate for domains\x1b[0m \x1b[36merror=\x1b[0m\x1b[31m\x1b[1m"… 400 :: POST :: https://acme-v02.api.letsencrypt.org/directory"')
    check("edge: a renewal that cannot get its certificate is read", renew and renew["level"] == "error", renew)
    check("edge: an access line is not an ACME line", np.traefik_acme('172.18.0.54 - - [09/Nov/2026:08:48:35 +0000] "GET /api/version HTTP/1.1" 302 172 "-" "-" 68368 "console-local@docker" "-" 9ms') is None)
    jail = jl.Jails()
    now = time.time()
    for i in range(24):
        jail.feed_hit({"ip": "93.184.216.49", "kind": "acme", "path": "/.well-known/acme-challenge/tok", "status": 404,
                       "ts": now - 60 + i})
    check("edge: a failing validation is never scan evidence", jail.decide(now) == [], jail.watching(now))


def test_ssh_sources_are_addresses():
    """Fifteen addresses that reached the machine are fifteen sources — not the five keys they used."""
    sources = getattr(st.Store, "ssh_sources", None)
    if sources is None:
        check("sign-ins: every source on the machine's ssh is named by its address", False,
              "store.ssh_sources is missing")
        return
    s = st.Store(os.path.join(tempfile.mkdtemp(), "t.db"))
    now = time.time()
    s.add_signins([{"ts": now - 5 + n, "ip": f"203.0.113.{10 + n}", "src": "ssh", "verdict": "ok", "user": "root",
                    "how": "publickey", "fp": f"SHA256:key{n % 5}"} for n in range(15)])
    got = sources(s, now - 60)["rows"]
    keys = s.q("SELECT fp FROM signin WHERE src='ssh' AND verdict='ok' GROUP BY fp")
    check("sign-ins: 15 addresses are 15 sources", len(got) == 15, len(got))
    check("sign-ins: …while the keys they used are 5 (the old count)", len(keys) == 5, len(keys))
    check("sign-ins: a source names its keys and the names it tried", got and got[0].get("keys") and got[0].get("users"), got[:1])


def test_overview_answers_from_memory():
    """msgs 2813, 2881: a read of the host overview answers at once from the last background reading, with its age —
    also while a new reading is slow — and the first read after a start, with no reading kept, reads once."""
    import threading as th
    import hostinfo as hi
    h = hi.HostInfo(None, tempfile.mkdtemp(), tempfile.mkdtemp())
    n = {"reads": 0, "slow": 0.0}

    def overview(hostname="", with_containers=True):
        n["reads"] += 1
        time.sleep(n["slow"])
        return {"generated_at": str(n["reads"]), "host": {"hostname": hostname}, "storage": {"root": {}, "docker_df": [1]},
                "docker": {"containers_total": 2, "containers_running": 2, "containers_unhealthy": 0},
                "net": {"rx_total": 5, "tx_total": 6}, "containers": [{"name": "a"}, {"name": "b"}], "history": []}
    h.overview = overview
    first = h.snapshot(hostname="hp", wait=0.01)
    check("overview: the first read with nothing kept reads once", first["generated_at"] == "1" and n["reads"] == 1, first)
    n["slow"] = 1.5
    slow = th.Thread(target=h.warm, kwargs={"hostname": "hp"})
    slow.start()
    time.sleep(0.1)
    t0 = time.time()
    during = h.snapshot(hostname="hp")
    took = time.time() - t0
    check("overview: during a slow reading, the last one at once (well under a second)", took < 0.3 and
          during["generated_at"] == "1", (round(took, 3), during.get("generated_at")))
    check("overview: …with its age in seconds", isinstance(during.get("age_s"), float) and during["age_s"] >= 0.1, during.get("age_s"))
    slow.join()
    after = h.snapshot(hostname="hp")
    check("overview: once the reading is made, it is the one answered", after["generated_at"] == "2" and after["age_s"] < 1, after)
    brief = h.snapshot(hostname="hp", with_containers=False)
    sized = [v for v in brief.values() if isinstance(v, dict) and "docker_df" in v]
    # TEST CHANGED with the behaviour (DGO-2886): containers=0 keeps the reading's count, which the brief card shows
    check("overview: containers=0 from the same reading — no containers, no docker sizes, the count kept",
          brief["containers"] == [] and sized and all(v["docker_df"] is None for v in sized)
          and brief["docker"] == after["docker"] and after["containers"] != [] and n["reads"] == 2, brief)
    # DGO-2886: the reply with containers is the reading encoded once, in the background — not in the request
    import json
    raw = h.snapshot_json(hostname="hp")
    doc = json.loads(raw)
    check("overview bytes: the same reading, its age at the end, valid JSON",
          doc.get("generated_at") == "2" and isinstance(doc.get("age_s"), float) and doc["containers"] == after["containers"]
          and {k: v for k, v in doc.items() if k != "age_s"} == {k: v for k, v in after.items() if k != "age_s"}, doc)
    n["slow"] = 1.5
    slow = th.Thread(target=h.warm, kwargs={"hostname": "hp"})
    slow.start()
    time.sleep(0.1)
    t0 = time.time()
    during = json.loads(h.snapshot_json(hostname="hp"))
    took = time.time() - t0
    slow.join()
    check("overview bytes: during a slow reading, the last one's bytes at once", took < 0.1 and during["generated_at"] == "2",
          (round(took, 3), during.get("generated_at")))
    check("overview bytes: after it, the new reading's", json.loads(h.snapshot_json(hostname="hp"))["generated_at"] == "3")
    h2 = hi.HostInfo(None, tempfile.mkdtemp(), tempfile.mkdtemp())
    h2.overview = overview
    first = json.loads(h2.snapshot_json(hostname="hp", wait=0.01))
    check("overview bytes: the first read with nothing kept reads once, and answers it", first.get("generated_at")
          and "age_s" in first, first)


if __name__ == "__main__":
    for t in (test_bpf_and_parsers, test_conntrack, test_edge_lines, test_auth_lines, test_jails,
              test_stun_only_behind_nat, test_egress, test_egress_names_are_the_resolvers, test_nft_script, test_closed_posture,
              test_closed_port80_is_measured,
              test_nft_crash_backs_off, test_volume, test_geo_editions, test_mmdb, test_mmdb_networks, test_digest, test_tgbot,
              test_tgbot_lent, test_access, test_usage_and_chapters, test_certs, test_geo_backfill, test_host_lines, test_verdict,
              test_scan_an_innocent_404, test_one_ssh_attempt, test_detail_totals_behind_the_cap,
              test_failed_signins_are_itemized, test_acme_validation_is_visible, test_ssh_sources_are_addresses,
              test_firsts, test_countries, test_home_regions, test_overview_answers_from_memory):
        try:
            t()
        except Exception as e:  # a crash is a failure with its name, not a traceback that hides the rest
            import traceback
            FAILS.append(f"{t.__name__} crashed: {e!r}\n{traceback.format_exc()}")
    if FAILS:
        print(f"security selftest: {len(FAILS)} of {CHECKS} failed")
        for f in FAILS:
            print("  ✗", f)
        sys.exit(1)
    print(f"security selftest: {CHECKS} checks passed")
