"""security — «אבטחה»: the one place an office (and the owner, for the whole herd) sees and controls what it
exposes and what it calls.

  inbound    every request to every public and private app, by address, place and network (the edge's
             log), every sign-in (the identity provider, the machine's sshd) and every request another
             office made through the link door
  outbound   every connection the machine and its containers open, by destination, name and app
  defence    the built-in fail2ban (jails.py) enforced in the kernel by the sensor (sensor.py), the
             owner's allow and block lists, observe → enforce
  machine    processor, memory, disk and containers (hostinfo.py — what the machine app showed)
  herd       the same for every linked office, through the link (herd.py)

Every route is behind the office's sign-in (the compiler emits it: routing auth sso). A request that
crossed a link (`X-Dgo-Office`, written by the serving door) may read, and may change nothing here
unless this office says so (`SECURITY_REMOTE_CONTROL=1`): a peer never writes another office's
defences by default (the rule G85 holds for the link's own declaration).
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import access
import certs
import digest
import english
import netparse as np
import tgbot
from dockerapi import Docker, DockerError, container_addresses
from edge import Routers, Tail
from geo import Geo
from herd import Herd
from hostinfo import HostInfo
from firsts import ban_answer, is_news, new_addresses, rings
from jails import Jails, ban_seconds
from store import Store, day_of
from egress import Policy as EgressPolicy, PolicyError as EgressPolicyError
import countries
import verdict

DATA = os.environ.get("SECURITY_DATA", "/data")
SENSOR = os.environ.get("SENSOR_DIR", "/sensor")
REGISTRY = os.environ.get("SECURITY_REGISTRY", "/registry")
OFFICE = os.environ.get("DGO_OFFICE_ID") or os.environ.get("DEPLOYMENT_NAME") or "office"
EDGE_CONTAINER = os.environ.get("SECURITY_EDGE_CONTAINER", "")
# The sign-in service whose log is read: the office's one switch, DGO_IDENTITY — the value the edge's
# middleware reads — names it (r030-002); SECURITY_AUTH_CONTAINER, when set, still wins.
AUTH_CONTAINER = os.environ.get("SECURITY_AUTH_CONTAINER") or (
    ("forward-auth-" if os.environ.get("DGO_IDENTITY") == "forward-auth" else "authentik-server-")
    + (os.environ.get("DEPLOYMENT_NAME") or "bina-deployment"))
# The LAN door's own sign-in (apps/lan-console, lan-signin): the same lines, from its own log.
LAN_AUTH_CONTAINER = os.environ.get("SECURITY_LAN_AUTH_CONTAINER") or (
    "lan-signin-" + (os.environ.get("DEPLOYMENT_NAME") or "bina-deployment"))
NOTIFY_URL = os.environ.get("NOTIFICATIONS_URL", "").rstrip("/")
DOOR_SOURCE = os.environ.get("SECURITY_DOOR_SOURCE", "")
LINK_SOURCE = os.environ.get("SECURITY_LINK_SOURCE", "")
REMOTE_CONTROL = os.environ.get("SECURITY_REMOTE_CONTROL", "0") == "1"
# Countries whose every address reaches the office while it is closed to strangers (harvested from
# Exampleu's office, EXU-91, v040-102). Their networks come from the office's own location database, so
# nobody approves an address by hand; they open the door and nothing else — a ban still applies to them.
# EMPTY by default: a product default that names a country lets all of it through every office's fence.
# A region of a country is written as its ISO 3166-2 code (`IL,US-TX`: exf's and exw's people are in Texas;
# msg 1978, DGO-2619); countries.REGIONS says which regions are known.
CLOSED_COUNTRIES = [c.strip().upper() for c in os.environ.get("SECURITY_CLOSED_COUNTRIES", "").split(",")
                    if countries.valid(c)]
# Ports a stranger still reaches while the office is closed. `80` lets Let's Encrypt validate (traefik's
# httpchallenge), so a closed office gets its new apps' certificates and renews the old ones (Exampleu's EXU-102) —
# but only where port 80 does nothing but redirect: elsewhere it serves the apps themselves, in cleartext, and the
# fence would only seem to hold (the second reader of v040-102). SECURITY_CLOSED_OPEN_PORTS set wins (`none`:
# nothing). Not set, that condition is MEASURED, not asked of anyone (DGO-3523, msg 5104: a closed office's every
# new app met a self-signed certificate): certs.port80_redirects asks the edge, every PORT80_EVERY_S while closed —
# from its own loop (port80_tick), never inside a request or under _DESIRED_LOCK (the second reader: a 5 s probe
# would hold the event loop), and the measured port opens for IPv4 only (sensor.closed_lines `ports4`).
PORT80_EVERY_S = 300
_PORT80 = {"at": 0.0, "redirects": False, "why": "not measured yet"}


def port80_tick() -> None:
    if os.environ.get("SECURITY_CLOSED_OPEN_PORTS", "").strip() or not (store.get("closed", {}) or {}).get("on"):
        # open (or a set list): forget the last answer, so the next closing opens 80 only on a fresh measure
        _PORT80.update(at=0.0, redirects=False, why="not measured since the office was closed")
        return
    was = _PORT80["redirects"]
    ok, why = certs.port80_redirects(os.environ.get("DEPLOYMENT_DOMAIN", ""), EDGE_CONTAINER)
    _PORT80.update(at=time.time(), redirects=ok, why=why)
    if ok != was:                       # the fence follows the measure now, not at the next unrelated write
        write_desired()


def closed_open_ports() -> dict:
    """What a stranger still reaches while closed: `ports`, the set list (both families), or `ports4`, the measured
    opening (IPv4 only) — from the last measure, never measured here."""
    raw = os.environ.get("SECURITY_CLOSED_OPEN_PORTS", "")
    if raw.strip():
        return {"ports": certs.open_ports(raw, False), "ports4": []}
    return {"ports": [], "ports4": certs.open_ports("", _PORT80["redirects"])}


def port80_open() -> bool:
    o = closed_open_ports()
    return 80 in o["ports"] or 80 in o["ports4"]
# When the owner gets the day's account of the door (digest.py): HH:MM in the office's time zone.
# SECURITY_DIGEST_HOUR (Exampleu's whole-hour setting) still wins when an office's .env sets it.
_DIGEST_AT = (os.environ.get("SECURITY_DIGEST_HOUR", "").strip() + ":00" if os.environ.get("SECURITY_DIGEST_HOUR", "").strip()
              else os.environ.get("SECURITY_DIGEST_AT", "").strip() or "07:30")
try:
    DIGEST_HOUR, DIGEST_MINUTE = (int(x) for x in _DIGEST_AT.split(":")[:2])
    if not (0 <= DIGEST_HOUR < 24 and 0 <= DIGEST_MINUTE < 60):
        raise ValueError(_DIGEST_AT)
except ValueError:
    DIGEST_HOUR, DIGEST_MINUTE = 7, 30
# the office's clock (the day's account and the certificate dates): SECURITY_DIGEST_TZ; else the office's TZ
# when it names a place; else Asia/Jerusalem — an office whose .env says TZ=Etc/UTC (the HP) would otherwise
# send its account at an hour its owner does not read (the same choice as BINA_CLAUDE_TZ, DGO-1357)
_OFFICE_TZ = (os.environ.get("SECURITY_OFFICE_TZ", "") or os.environ.get("TZ", "")).strip()
DIGEST_TZ = (os.environ.get("SECURITY_DIGEST_TZ", "").strip()
             or (_OFFICE_TZ if _OFFICE_TZ and _OFFICE_TZ.replace("Etc/", "").upper() not in ("UTC", "GMT", "UCT", "ZULU", "UNIVERSAL")
                 else "Asia/Jerusalem"))
STATIC =os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
# Where each app may go outside the office (egress.yaml + SECURITY_EGRESS_EXTRA): every outbound row says whether
# it was declared (DGO-1561, slice 1 — marked, not yet dropped). A declaration that does not load is a health
# error, never «no rules» and never a crash: bans and the inbound view do not depend on it.
try:
    EGRESS: EgressPolicy | None = EgressPolicy.load()
    EGRESS_ERROR = ""
except EgressPolicyError as _e:
    EGRESS, EGRESS_ERROR = None, str(_e)

store = Store(os.path.join(DATA, "security.db"))
geo = Geo(os.path.join(DATA, "geo"), os.environ.get("SECURITY_GEO", "city"))
docker = Docker(os.environ.get("DOCKER_SOCK", "/var/run/docker.sock"))
routers = Routers(docker, REGISTRY)
herd = Herd(REGISTRY)
host = HostInfo(docker, DATA, SENSOR)
STOP = threading.Event()
hits_q: "queue.Queue[dict]" = queue.Queue(maxsize=200000)
notices_q: "queue.Queue[dict]" = queue.Queue(maxsize=1000)
HEALTH: dict = {"sensor": {}, "door": {"ok": None, "error": ""}, "notify": {"ok": None, "error": ""}, "started": time.time()}
TAILS: dict = {}
COUNTRY_NETS: dict = {"codes": CLOSED_COUNTRIES, "nets": [], "at": 0}


# ── trust: who is never banned ───────────────────────────────────────────────────────────────────
class Trust:
    def __init__(self):
        self.own: set = set()
        self.herd: set = set()
        self.signed: set = set()
        self.allow_nets: list = []
        # what an address that is not on the internet IS — read from the engine and the registry, so a
        # row never says «unknown place» about this very machine (on the Mac every browser request
        # arrives through the engine's port forward, as the bridge's gateway address)
        self.gateways: set = set()
        self.containers: dict = {}
        self.offices: dict = {}
        self.at = 0.0

    def refresh(self) -> None:
        facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
        own = set()
        for it in facts.get("interfaces") or []:
            for a in it.get("addrs") or []:
                own.add(a.split("/")[0])
        herd_ips = set()
        for o in herd.offices().values():
            if o.get("address"):
                herd_ips.add(o["address"])
        for item in (link_items() or []):
            for key in ("endpoint", "via", "peer"):
                v = ((item.get("tunnel") or {}).get(key)) or item.get(key)
                if isinstance(v, str):
                    herd_ips.add(v.split(":")[0])
        nets = []
        for r in store.rules("allow"):
            try:
                nets.append(ipaddress.ip_network(r["value"], strict=False))
            except ValueError:
                pass
        self.own, self.herd, self.allow_nets = own, herd_ips, nets
        self.signed = store.trusted_signins(30)
        try:
            gws = {cfg["Gateway"] for net in (docker.get_json("/networks") or [])
                   for cfg in ((net.get("IPAM") or {}).get("Config") or []) if cfg.get("Gateway")}
            self.gateways, self.containers = gws, container_addresses(docker.containers())
        except (DockerError, OSError, ValueError, TypeError):
            pass                                   # the engine blinked: keep the last good answer
        self.offices = {o["address"]: o.get("label") or o["office"] for o in herd.offices().values() if o.get("address")}
        self.at = time.time()

    def label(self, ip: str) -> str:
        """A Hebrew name for an address that is not a stranger on the internet; '' for one that is."""
        if ip in self.offices:
            return "לשכה מקושרת · " + self.offices[ip]
        if ip in self.gateways:
            return "המחשב הזה, דרך המנוע"
        if ip in self.containers:
            return "יישום של הלשכה · " + self.containers[ip]["name"]
        if ip in self.own:
            return "המחשב הזה"
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return ""
        if a.is_loopback:
            return "המחשב הזה"
        if a.is_multicast:
            return "שידור ברשת המקומית"            # mDNS and its kin: nobody outside hears it
        if a.version == 4 and a in ipaddress.ip_network("100.64.0.0/10"):
            return "רשת הספק (CGNAT)"
        if not np.is_public(ip):
            return "הרשת הפנימית"
        return ""

    def why(self, ip: str) -> str:
        """'' when the address may be judged; otherwise the reason it never is."""
        if not np.is_public(ip):
            return "private"
        if ip in self.own:
            return "own"
        if ip in self.herd:
            return "herd"
        if ip in self.signed:
            return "signed-in"
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            return "invalid"
        if any(a in n for n in self.allow_nets if n.version == a.version):
            return "allowed"
        return ""


trust = Trust()
jails = Jails(allow=lambda ip: bool(trust.why(ip)), home=lambda ip: at_home(ip))


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def said(e: urllib.error.HTTPError, who: str) -> str:
    """What a service SAID when it refused — its own words off the error's body (an HTTPError is a
    response), in a sentence a person reads; never the exception's class name (it was «HTTPError»)."""
    words = ""
    try:
        raw = e.read() or b""
        d = json.loads(raw) if raw[:1] in (b"{", b"[") else {}
        if isinstance(d, dict):
            words = d.get("message") or d.get("error") or d.get("detail") or ""
    except (OSError, ValueError):
        words = ""
    return f"{who} ענה בשגיאה" + (f": {str(words)[:160]}" if words else "")


def write_json(path, doc) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    os.replace(tmp, path)


_link_cache = (0.0, None)


def link_items():
    global _link_cache
    if not LINK_SOURCE:
        return []
    at, items = _link_cache
    if items is not None and time.time() - at < 60:
        return items
    try:
        with urllib.request.urlopen(LINK_SOURCE, timeout=5) as r:      # noqa: S310 — the office network
            items = (json.loads(r.read() or b"{}") or {}).get("items") or []
    except urllib.error.HTTPError as e:
        HEALTH["links"] = {"ok": False, "error": said(e, "שירות הקישור")}
        items = items or []
    except (urllib.error.URLError, OSError, ValueError):
        items = items or []                                            # the link app is not here: no links
    else:
        HEALTH["links"] = {"ok": True, "error": ""}
    _link_cache = (time.time(), items)
    return items


def mode() -> str:
    return store.get("mode", "observe")


def notify(title: str, body: str, level: str = "info", source_id: str = "", actions=None, en=None) -> None:
    """A row in the notice centre; `actions` are the answers it offers (meta.actions — «חסום», firsts.ban_answer).
    `en`: the English twin (DGO-3313), (title_en, body_en) — sent as `title_en`/`body_en` when given."""
    if not NOTIFY_URL:
        return
    meta = {"office": OFFICE}
    if actions:
        meta["actions"] = actions
    n = {"source": "security", "title": title, "body": body, "level": level, "source_id": source_id or title, "meta": meta}
    # the twin given, else what the table knows (a sentence it does not know stays without one); a reason inside a given
    # twin is Hebrew from its source (jails.py), and goes through the table too
    twin = [english.english(v) if isinstance(v, str) else "" for v in (en or (title, body))]
    n.update({k: v for k, v in zip(("title_en", "body_en"), twin) if v.strip() and (en or not english.HEBREW.search(v))})
    try:
        notices_q.put_nowait(n)
    except queue.Full:
        pass


# ── collectors ───────────────────────────────────────────────────────────────────────────────────
#: Traefik's own lines about certificates, said once an hour each (DGO-1597): a renewal that keeps failing
#: writes one line per retry, and an inbox of the same sentence is not more information than one.
_ACME_SAID: dict = {}
_ACME_QUIET = 3600


_ACCESS_TAIL = re.compile(r'"\s+\d+ms\s*$')     # the end of traefik's common-format access line: `"<svc url>" 3ms`


def on_edge_line(ts: float, line: str) -> bool:
    r = np.clf_line(line)
    if not r:
        # Not an access line — but the edge's stream also carries the CERTIFICATE provider's own words,
        # and Let's Encrypt's validation never appears in the access log at all (traefik 3.3 answers
        # `/.well-known/acme-challenge/…` from its internal handler and logs no access line for it —
        # measured on the HP, 2026-11-09). A renewal that cannot get a certificate was therefore
        # invisible; it is an event and, when it fails, a notice (DGO-1597). A line that ENDS like an access line
        # (`… 12ms`) is one the access reader refused — behind a trusted intermediary its start is a header a
        # visitor wrote, and must not pass for the certificate provider's words (reader 10).
        if _ACCESS_TAIL.search(line):
            return False
        a = np.traefik_acme(line)
        if not a:
            return False
        key = (a.get("domain") or "", a.get("message", "")[:60])
        now = time.time()
        if now - _ACME_SAID.get(key, 0) >= _ACME_QUIET:
            _ACME_SAID[key] = now
            title = ("אימות תעודה: " + (a.get("domain") or "הקצה")) if a.get("domain") else "תעודה: " + a["message"][:80]
            store.event("acme", a.get("level") or "info", title, a.get("message") or "", ref=a.get("domain") or "")
            if a.get("level") == "error":
                # the English twin (DGO-3313); the provider's message is English already
                title_en = ("Certificate validation: " + a["domain"]) if a.get("domain") else "Certificate: " + a["message"][:80]
                notify(title, a.get("message") or "", "warn", f"acme:{a.get('domain') or a.get('message')[:40]}",
                       en=(title_en, a.get("message") or ""))
        return True
    if not r.get("ip"):
        return False
    # the PATH is asked as well as the router: Let's Encrypt's validation is the edge's own request and
    # is not always attributed to a router of the office's (DGO-1597).
    c = routers.classify(r.get("router") or "", r.get("path") or "")
    r["ts"] = r.get("ts") or ts
    r.update(kind=c["kind"], app=c["app"], office=c["office"], src="edge")
    try:
        hits_q.put_nowait(r)
    except queue.Full:
        pass
    return True


def on_auth_line(ts: float, line: str) -> bool:
    g = np.forward_auth_gate(line)
    if g:
        on_gate(ts, g)
        return True
    u = np.forward_auth_use(line)
    if u:
        store.add_use(ts or time.time(), u["user"], u["host"])   # a minute of use (v040-117)
        if store.get("use_seen") is None:
            store.put("use_seen", ts or time.time())              # from now on «no use» is a measured nobody
        return True
    gs = np.forward_auth_gate_state(line)
    if gs:
        # forward-auth said it loaded the list (or has none): the proof the gate runs (readiness, the account)
        # `since`: from when its heartbeats come with no gap, in this mode — a gate that was down saw nobody
        at, was = ts or time.time(), store.get("gate_loaded") or {}
        going = was.get("since") and was.get("mode") == gs.get("mode") and at - float(was.get("at") or 0) < GATE_HEARTBEAT
        store.put("gate_loaded", {**gs, "at": at, "since": was["since"] if going else at})
        return True
    e = np.authentik_event(line) or np.forward_auth_event(line)
    if not e or not e.get("ip"):
        return False
    e["ts"] = e.get("ts") or ts
    verdict = {"login": "ok", "login_failed": "fail", "logout": "out", "suspicious_request": "fail"}[e["action"]]
    store.add_signins([{"ts": e["ts"], "ip": e["ip"], "src": "sso", "verdict": verdict, "user": e.get("user") or "",
                        "how": e.get("how") or ""}], geo)
    jails.feed_auth(e)
    if verdict == "ok":
        trust.signed.add(e["ip"])
        seen = float(store.get(f"would:{e['ip']}", 0) or 0)
        if seen and e["ts"] - seen < 48 * 3600:
            # a person of the office the gate would have refused (observe mode) — v040-109's readiness
            people = (store.get("would_people") or [])[-(WOULD_PEOPLE_KEEP - 1):]
            store.put("would_people", people + [e["ts"]])
    return True


#: what the address gate said, per hour of the office's clock: {"YYYY-MM-DD HH": {"refused": n, "would": n,
#: "requests": n}} — summed by day for /api/access's `days`, by the account's own window for its chapter (an hour
#: is the finest a window is counted in; whole days double-counted the hours two accounts share — the reader)
GATE_DAYS = 60
WOULD_PEOPLE_KEEP = 500
READY_HOURS = 48        # so long with nobody of the office it would have refused, and the gate may enforce
#: forward-auth says «access: mode …» each time it loads the list, which access.py renews every 10 minutes: a
#: heartbeat older than this means the gate is not reading the list (a broken mount, an old image, a stopped tail)
GATE_HEARTBEAT = 30 * 60


def _gate_hours() -> dict:
    """The gate's hourly counts — taking in, once, the daily counts 32cdf1372 kept (`gate_days`) as each day's 00 hour."""
    hours = store.get("gate_hours") or {}
    old = store.get("gate_days")
    if old:
        for day, c in old.items():
            h = hours.setdefault(f"{day} 00", {"refused": 0, "would": 0, "requests": 0})
            for k in ("refused", "would", "requests"):
                h[k] += int((c or {}).get(k) or 0)
        store.put("gate_hours", hours)
        store.put("gate_days", {})
    return hours
REQUEST_QUIET = 6 * 3600     # one notice per address asking for approval in this long
REQUEST_PER_HOUR = 6         # notices of requests for the whole office in an hour: a script cycling addresses
                             # must not fill the owner's notices or hold the log's thread (the third reader)


def on_gate(ts: float, g: dict) -> None:
    """A line of forward-auth's address gate (v040-106): counted by day; a request for approval («בקש אישור»)
    becomes a notice with its answers — the address for 24 hours, or a ban — once per address in REQUEST_QUIET."""
    hour = _local(ts or time.time(), "%Y-%m-%d %H")
    hours = _gate_hours()
    d = hours.setdefault(hour, {"refused": 0, "would": 0, "requests": 0})
    d[{"refused": "refused", "would": "would", "request": "requests"}[g["kind"]]] += 1
    for old in sorted(hours)[:-GATE_DAYS * 24]:
        hours.pop(old, None)
    store.put("gate_hours", hours)
    if g["ip"] == np.UNKNOWN_CLIENT:
        # forward-auth could not read an address in X-Forwarded-For (an intermediary in EDGE_TRUSTED_PROXIES that
        # does not append its peer): counted above; a request says so once in REQUEST_QUIET, with nothing to approve
        now = time.time()
        if g["kind"] == "request" and now - float(store.get("asked:unknown", 0) or 0) >= REQUEST_QUIET:
            store.put("asked:unknown", now)
            title = "מישהו ביקש אישור, אבל הקצה לא העביר את הכתובת שלו"
            body = ("שער הכתובות קיבל בקשה שבה הכתובת לא נקראה — מתווך לפני הקצה (EDGE_TRUSTED_PROXIES) לא כותב את "
                    "הכתובת של מי שפנה אליו. אין כתובת לאשר; כל בקשה כזאת נדחית.")
            store.event("gate", "warn", title, body, "")
            notify(title, body, "warning", "access:unknown",
                   en=("Someone asked for approval, but the edge did not pass on their address",
                       "The address gate got a request whose address could not be read — an intermediary in front of "
                       "the edge (EDGE_TRUSTED_PROXIES) does not write the address of whoever reached it. There is no "
                       "address to approve; every such request is refused."))
        return
    if g["kind"] == "would":
        # remembered by address: if it signs in later, it was one of the office's people the gate would have
        # refused — what v040-109's readiness counts (on_auth_line); forgotten after 31 days (store.retention)
        store.put(f"would:{g['ip']}", ts or time.time())
    if g["kind"] != "request":
        return
    ip = g["ip"]
    now = time.time()
    if now - float(store.get(f"asked:{ip}", 0) or 0) < REQUEST_QUIET:
        return
    if now - float(store.get(f"tg_no:{ip}", 0) or 0) < 30 * 86400:
        return                                   # the group said «התעלם» about it this month
    hour = store.get("asked_hour") or {}
    if now - float(hour.get("at") or 0) >= 3600:
        hour = {"at": now, "n": 0}
    if int(hour.get("n") or 0) >= REQUEST_PER_HOUR:
        return                                   # a flood of addresses asking: counted by day (above), not messaged
    store.put("asked_hour", {**hour, "n": int(hour.get("n") or 0) + 1})
    store.put(f"asked:{ip}", now)
    store.put(f"tried:{ip}", time.time())        # the bot may approve an address the office was asked about
    place = {**(geo.lookup(ip) or {}), **{k: v for k, v in (store.one("SELECT cc, city, org FROM addr WHERE ip=?", (ip,)) or {}).items() if v}}
    where = " · ".join(x for x in (place.get("city"), countries.name(place["cc"]) if place.get("cc") else "",
                                   (place.get("org") or "")[:40]) if x) or "מקום לא ידוע"
    title = f"מבקשים אישור להיכנס ללשכה: {ip}"
    body = f"{where}. מישהו לחץ «בקש אישור» בכרטיס של שער הכתובות. אם זה מישהו מהמשרד, אשר את הכתובת ל-24 שעות."
    store.event("gate", "warn", title, body, ip)
    # the English twin (DGO-3313)
    where_en = " · ".join(x for x in (place.get("city"), countries.name_en(place["cc"]) if place.get("cc") else "",
                                      (place.get("org") or "")[:40]) if x) or "unknown place"
    notify(title, body, "warning", f"access:{ip}",
           [{"id": "allow", "label": "אשר ל-24 שעות", "label_en": "Allow for 24 hours", "op": "security.allow",
             "args": {"ip": ip, "hours": 24}}]
           + ban_answer(ip),
           en=(f"Asking for approval to enter the DGO: {ip}",
               f"{where_en}. Someone pressed «Ask for approval» on the address gate's card. If it is someone of "
               "yours, approve the address for 24 hours."))
    sent = None
    try:
        sent = BOT.send(f"🔑 בקשת אישור לשער הכתובות\n{ip}\n{where}",
                        [[{"text": "✅ אשר ל-24 שעות", "callback_data": f"ok:{ip}"},
                          {"text": "🚫 התעלם", "callback_data": f"no:{ip}"}]])
    except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
        store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])
    if not sent:
        herd_ask(ip, where, "לחצו «בקש אישור» בכרטיס של שער הכתובות")   # no group here: a linked office's group


def cursor(name):
    return (lambda: store.get(f"cursor:{name}", 0)), (lambda v: store.put(f"cursor:{name}", v))


def _exists(name: str) -> bool:
    try:
        return bool(docker.inspect(name))
    except Exception:                                      # noqa: BLE001 — absent is the common answer
        return False


def follow_lan_signin() -> None:
    """The LAN door's sign-in (lan-signin), only where this office has one — a container that is not
    there would only read as a broken stream — and from the moment it appears, not only at this app's
    start: the door is often made after this app is up (Tail itself copes with a recreate)."""
    if "auth-lan" in TAILS or not LAN_AUTH_CONTAINER or not _exists(LAN_AUTH_CONTAINER):
        return
    g, p = cursor("auth-lan")
    t = Tail(docker, LAN_AUTH_CONTAINER, g, p, on_auth_line, "auth-lan")
    TAILS["auth-lan"] = t
    t.start()


def start_tails() -> None:
    follow_lan_signin()
    for name, cname, fn in (("edge", EDGE_CONTAINER, on_edge_line), ("auth", AUTH_CONTAINER, on_auth_line)):
        if not cname:
            continue
        g, p = cursor(name)
        t = Tail(docker, cname, g, p, fn, name)
        TAILS[name] = t
        t.start()


_known_countries: set = set()
_known_addrs: set = set()      # addresses decided about (firsts.py); seeded from Trust.signed at the first read
_known_places: set = set()     # (country, provider, user) that got in already: firsts.rings (DGO-2111 root 9)
_addr_watch = {"since": 0.0}   # when this process began watching for new addresses (firsts.is_news)
_addr_sent: list = []          # times of the last hour's new-address notices
ADDR_PER_HOUR = 6              # more than this in an hour is the board's (the events), not the owner's phone


def ingest_hits() -> None:
    batch = []
    try:
        while len(batch) < 5000:
            batch.append(hits_q.get_nowait())
    except queue.Empty:
        pass
    if not batch:
        return
    store.add_hits(batch, geo)
    # With trusted intermediaries (v040-113) the edge's log names the client from the FIRST X-Forwarded-For line —
    # a line the visitor may have written (netparse.edge_client) — and a ban is on the kernel's socket peer, which
    # behind an intermediary is the intermediary: the edge's lines then feed no jail. Sign-ins still do (forward-auth
    # reads every line). (reader 9)
    if not TRUSTED_PROXIES and not TRUSTED_REFUSED:   # a refused entry is one the edge still trusts (reader 10)
        for h in batch:
            jails.feed_hit(h)
    # A country never seen before on what is behind the sign-in is worth a line to the owner — but ONLY
    # when someone from it actually got in. A request bounced to the sign-in page is not a way in, and
    # the edge produces those by the thousand: a WordPress/WooCommerce scan is answered with the login
    # page itself (200 on `/login?rd=https://…/wp-json/wp/v2/users/me`) or with a 302 to it, and BOTH
    # pass `status < 400`. That is how the 2026-11-04 burst happened — ZA, JM, EC and MZ inside two
    # minutes, and 40 such alerts in three days, every one from an address with no sign-in on record
    # and no user (the `signin` table was empty for all 40). So a hit must also come from an address
    # that COMPLETED a sign-in here (SSO or SSH in 30 days — Trust.signed), its `status` must be a real
    # one (an unparsed status is 0, and `0` used to pass as success through the default), and the
    # sign-in page's own path is never evidence of a way in.
    if not _known_countries:
        _known_countries.update(r["cc"] for r in store.q(
            "SELECT DISTINCT a.cc FROM hit_day d JOIN addr a ON a.ip=d.ip WHERE d.kind IN ('private','remote','auth') AND a.cc!=''"))
        _known_countries.add("")
    for h in batch:
        if h.get("kind") not in ("private", "remote", "auth"):
            continue
        status = int(h.get("status") or 0)
        if not 200 <= status < 400:
            continue
        if (h.get("path") or "").startswith("/login"):
            continue
        if not h.get("ip") or h["ip"] not in trust.signed:
            continue
        row = store.one("SELECT cc FROM addr WHERE ip=?", (h["ip"],))
        cc = (row or {}).get("cc") or ""
        if cc and cc not in _known_countries:
            _known_countries.add(cc)
            # the country as the owner reads it — its flag and its Hebrew name, never only its code (DGO-1639)
            title = f"כניסה ממדינה חדשה: {countries.name(cc)}"
            store.event("country", "warn", title, f"{h['ip']} → {h.get('app')}", h["ip"])
            notify(title, f"הכתובת {h['ip']} התחברה ללשכה ({h.get('app') or 'הלשכה'}) מ־{countries.name(cc)} ({cc}) — "
                          f"מדינה שלא נראתה קודם, וההתחברות הזו הצליחה.", "warning", f"country:{cc}",
                   en=(f"Sign-in from a new country: {countries.name_en(cc)}",          # the English twin (DGO-3313)
                       f"The address {h['ip']} connected to the DGO ({h.get('app') or 'the DGO'}) from "
                       f"{countries.name_en(cc)} ({cc}) — a country not seen before, and this connection succeeded."))
    # An ADDRESS that got in for the first time (firsts.py, DGO-1329): one line with «חסום» — the owner answers it in
    # the group, and this office's own mode decides what a ban does. Only once Trust has read the sign-ins: the
    # addresses already in at that moment are the past, never a burst at start.
    if trust.at:
        if not _addr_watch["since"]:
            _addr_watch["since"] = time.time()
            _known_addrs.update(trust.signed)
            _known_addrs.add("")
            # the places (country, provider, user) sign-ins already came from: a new address of one of them is the
            # board's, not the phone's (firsts.rings, DGO-2111 root 9). Only a public address that signed in (never the
            # herd's own or this office's, which share a provider with strangers) and was never banned (its reader).
            try:
                _known_places.update((r["cc"] or "", r["org"] or "", r["user"] or "") for r in store.q(
                    "SELECT DISTINCT s.ip, a.cc, a.org, s.user FROM signin s JOIN addr a ON a.ip=s.ip "
                    "WHERE s.verdict='ok' AND s.ip NOT IN (SELECT ip FROM ban UNION SELECT ip FROM ban_log)")
                    if trust.why(r["ip"]) == "signed-in")
            except Exception as e:                 # noqa: BLE001 — no places known: every new address rings, as before
                print(f"security: the known places were not read: {type(e).__name__}: {e}"[:300], flush=True)
        now = time.time()
        for h in new_addresses(batch, _known_addrs, trust.signed):
            ip = h["ip"]
            try:
                first = store.one("SELECT MIN(ts) t FROM signin WHERE ip=? AND verdict='ok'", (ip,)) or {}
                if is_news(trust.why(ip), first.get("t"), _addr_watch["since"]):
                    who = store.one("SELECT user FROM signin WHERE ip=? AND verdict='ok' ORDER BY ts DESC LIMIT 1",
                                    (ip,)) or {}
                    place = store.one("SELECT cc, org FROM addr WHERE ip=?", (ip,)) or {}
                    where = " · ".join(x for x in (place.get("cc"), place.get("org")) if x) or "מקום לא ידוע"
                    title = f"כתובת חדשה נכנסה ללשכה: {ip}"
                    body = ((f"נכנסו ל־{h['app']}" if h.get("app") else "נכנסו ללשכה") + f" מהכתובת {ip} ({where})"
                            + (f", כמשתמש {who['user']}" if who.get("user") else "")
                            + " — כתובת שלא נכנסה לכאן קודם.")
                    # the English twin (DGO-3313)
                    title_en = f"A new address got into the DGO: {ip}"
                    body_en = ((f"Got into {h['app']}" if h.get("app") else "Got into the DGO")
                               + f" from the address {ip} ({where if where != 'מקום לא ידוע' else 'unknown place'})"
                               + (f", as the user {who['user']}" if who.get("user") else "")
                               + " — an address that has not come in here before.")
                    store.event("address", "info", title, body, ip)
                    _addr_sent[:] = [t for t in _addr_sent if now - t < 3600]
                    banned = {(r["cc"] or "", r["org"] or "") for r in store.q(
                        "SELECT DISTINCT a.cc, a.org FROM addr a WHERE a.ip IN (SELECT ip FROM ban UNION SELECT ip FROM ban_log)")}
                    ring = rings(place, who.get("user"), _known_places, banned)
                    told = False
                    if ring and len(_addr_sent) < ADDR_PER_HOUR:
                        _addr_sent.append(now)
                        notify(title, body, "warning", f"addr:{ip}", ban_answer(ip), en=(title_en, body_en))
                        told = True
                    if told or not ring:   # a place is learned only once the owner was told of it (never by the cap)
                        _known_places.add((place.get("cc") or "", place.get("org") or "", who.get("user") or ""))
                _known_addrs.add(ip)               # decided: news told, or the past/the herd's own — never asked again
            except Exception as e:                 # noqa: BLE001 — judged again at its next hit, never lost
                print(f"security: a new address was not judged ({ip}): {type(e).__name__}: {e}"[:300], flush=True)


def ingest_spool() -> None:
    d = os.path.join(SENSOR, "spool")
    try:
        files = sorted(os.listdir(d))
    except OSError:
        return
    flows, names, signins = [], [], []
    # only a FINISHED batch: the sensor writes `<name>.json.tmp-<pid>` and renames it into place, and a tmp file
    # deleted here under it made its rename fail and the sensor die (2026-11-12 12:13:25Z on the Mac, DGO-1838)
    for f in [f for f in files if f.endswith(".json")][:200]:
        p = os.path.join(d, f)
        doc = read_json(p)
        try:
            os.unlink(p)
        except OSError:
            pass
        if not doc:
            continue
        flows.extend(doc.get("flows") or [])
        store.add_vol(doc.get("vol") or [], float(doc.get("at") or time.time()))
        for n in doc.get("names") or []:
            names.append({"ip": n["ip"], "name": n["name"], "via": "dns", "first": n["first"], "last": n["last"], "n": n["n"]})
        for n in doc.get("sni") or []:
            names.append({"ip": n["ip"], "name": n["name"], "via": "tls", "first": n["first"], "last": n["last"], "n": n["n"]})
        store.add_host_events(doc.get("host") or [])
        for a in doc.get("auth") or []:
            signins.append({"ts": a.get("ts") or time.time(), "ip": a["ip"], "src": "ssh", "verdict": a["verdict"],
                            "user": a.get("user") or "", "how": a.get("how") or "", "fp": a.get("fp") or ""})
            jails.feed_ssh(a)
            if a.get("verdict") == "ok":
                trust.signed.add(a["ip"])
    if flows:
        # name each flow's app NOW, seconds after it happened: an address names a container only until
        # that container is recreated (outbound: its source; inbound: the app it reached)
        who = _who({f["src"] if f.get("dir") == "out" else f["dst"] for f in flows})
        for f in flows:
            name = who.get(f["src"] if f.get("dir") == "out" else f["dst"])
            f["who"] = name if name and name != (f["src"] if f.get("dir") == "out" else f["dst"]) else None
    store.add_flows(flows, geo)
    store.add_names(names)
    store.add_signins(signins, geo)


def ingest_door() -> None:
    """Every request another office made through this office's link door (dgo-extend's access log)."""
    if not DOOR_SOURCE:
        return
    since = store.get("cursor:door", 0)
    try:
        with urllib.request.urlopen(f"{DOOR_SOURCE}?since={since}", timeout=5) as r:   # noqa: S310
            doc = json.loads(r.read() or b"{}")
        HEALTH["door"] = {"ok": True, "error": ""}
    except urllib.error.HTTPError as e:
        HEALTH["door"] = {"ok": False, "error": said(e, "יומן הדלת")}
        return
    except (urllib.error.URLError, OSError, ValueError):
        HEALTH["door"] = {"ok": False, "error": "אין תשובה מיומן הדלת"}
        return
    rows = doc.get("items") or []
    hits = []
    last = since
    for it in rows:
        ts = float(it.get("ts") or 0)
        last = max(last, ts)
        hits.append({"ts": ts, "ip": it.get("peer_ip") or it.get("office") or "", "kind": "link", "app": it.get("app") or "",
                     "office": it.get("office") or "", "host": it.get("host") or "", "method": it.get("method") or "",
                     "path": (it.get("path") or "")[:400], "status": int(it.get("status") or 0), "bytes": int(it.get("bytes_out") or 0),
                     "ms": int(it.get("ms") or 0), "ua": "", "user": it.get("user") or "", "router": "", "src": "door"})
    if hits:
        store.add_hits(hits, None)
        store.put("cursor:door", last)


def decide() -> None:
    now = time.time()
    m = mode()
    for d in jails.decide(now):
        if trust.why(d["ip"]):
            continue
        current = store.one("SELECT active, mode FROM ban WHERE ip=?", (d["ip"],))
        if current and current["active"] and current["mode"] == m:
            continue
        seconds = ban_seconds(store.offences(d["ip"]) + 1)
        b = store.ban(d["ip"], d["jail"], d["reason"], seconds, m, "jail")
        place = store.one("SELECT cc, org FROM addr WHERE ip=?", (d["ip"],)) or {}
        hours = round(seconds / 3600, 1)
        if m == "enforce":
            title = f"נחסם {d['ip']}"
            body = f"{JAIL_HE.get(d['jail'], d['jail'])}: {d['reason']}. חסום ל־{hours} שעות (עבירה מס׳ {b['offences']}). {place.get('cc') or ''} {place.get('org') or ''}".strip()
            store.event("ban", "warn", title, body, d["ip"], d["jail"])
            body_en = (f"{JAIL_EN.get(d['jail'], d['jail'])}: {d['reason']}. Blocked for {hours} hours (offence no. "
                       f"{b['offences']}). {place.get('cc') or ''} {place.get('org') or ''}").strip()
            if d["jail"] == "auth":              # failed sign-ins may be a person of the office: a row of its own
                notify(title, body, "warning", f"ban:{d['ip']}", en=(f"Blocked {d['ip']}", body_en))   # the English twin (DGO-3313)
            else:                                # a scanner asks nothing of anyone: one row, the last with the day's count —
                n = scans_blocked(now)           # vps1 had 392 rows in two weeks, one per address (DGO-4636, msg 9222)
                notify(f"סריקות שנחסמו ביממה האחרונה: {n}", f"האחרונה: {d['ip']}. {body}", "info", "ban:scans")
        else:
            title = f"היה נחסם: {d['ip']}"
            body = f"{JAIL_HE.get(d['jail'], d['jail'])}: {d['reason']}. מצב צפייה — לא נחסם בפועל."
            store.event("would-ban", "info", title, body, d["ip"], d["jail"])
    for r in store.expire_bans():
        store.event("unban", "info", f"החסימה של {r['ip']} הסתיימה", "", r["ip"], r["jail"])
    write_desired()


def scans_blocked(now: float) -> int:
    """The addresses the jails blocked in the last 24 hours, failed sign-ins and hand-made bans apart."""
    r = store.one("SELECT COUNT(DISTINCT ip) n FROM ban_log WHERE action='ban' AND by='jail' AND mode='enforce' "
                  "AND jail<>'auth' AND ts>?", (now - 86400,))
    return int((r or {}).get("n") or 0)


JAIL_HE = {"scan": "סריקה", "auth": "כניסות שנכשלו", "sshd": "SSH", "manual": "ידני"}
#: the English twin (DGO-3313), for the ban notice
JAIL_EN = {"scan": "Scan", "auth": "Failed sign-ins", "sshd": "SSH", "manual": "Manual"}


def closed_wish(now: float) -> dict:
    """The private posture the sensor writes into the kernel (sensor.closed_lines), harvested from Exampleu's
    office (EXU-91, v040-102). Who may reach the office: this machine, the offices linked to it, whoever
    signed in (SSO or an SSH key) in the last 30 days, and what the owner allowed by hand. Everyone else
    gets no answer at all, except on closed_open_ports (Let's Encrypt's validation). `until` is the
    dead-man of a trial closing; a confirmed one (until 0) LAPSES — the kernel fence comes down and the
    office's sign-in stands alone — when nobody but this machine could pass it any more (no sign-in in
    30 days and no linked office): the fence never shuts out the last person who could open it."""
    c = store.get("closed", {}) or {}
    if not c.get("on"):
        return {"on": False}
    if not (trust.signed or trust.herd or trust.allow_nets or COUNTRY_NETS["nets"]):
        return {"on": False, "lapsed": True}
    return {"on": True, "until": c.get("until") or 0, "allow": closed_allow(), **closed_open_ports()}


def closed_allow() -> list:
    """Who passes the fence (the countries' networks apart): this machine, the linked offices, whoever signed
    in within 30 days, the `allow` rules — and the trusted intermediaries in front of the edge (v040-113): the
    kernel judges the socket's peer, which for everyone behind one IS the intermediary (reader 9: closing the
    office would drop all of them, the owner included)."""
    return sorted(set(trust.own) | set(trust.herd) | set(trust.signed) | {str(n) for n in trust.allow_nets}
                  | {str(n) for n in TRUSTED_PROXIES})


def _passes_fence(addr: str) -> bool:
    """Would the fence let this address in — on its list, a country let through, or not on the internet?"""
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if not np.is_public(addr):
        return True
    for n in closed_allow() + COUNTRY_NETS["nets"]:
        try:
            net = ipaddress.ip_network(n, strict=False)
        except ValueError:
            continue
        if net.version == ip.version and ip in net:
            return True
    return False


_LAPSE_SAID = {"v": False}
#: one writer of desired.json at a time: write_json's temporary file has one name, and the Telegram thread
#: (an approval), the geo thread (the countries) and the HTTP handlers all write it (the second reader)
_DESIRED_LOCK = threading.Lock()


def closed_now(now: float | None = None) -> bool:
    """Is the fence up right now — on, inside a trial's window, and not lapsed? What everything that SPEAKS
    of the closed office asks (attempts, the account, /api/closed); the store's `on` alone is the wish."""
    now = time.time() if now is None else now
    w = closed_wish(now)
    return bool(w.get("on")) and not (w.get("until") and float(w["until"]) <= now)


def write_desired() -> None:
    with _DESIRED_LOCK:
        _write_desired()


def _write_desired() -> None:
    now = time.time()
    m = mode()
    bans = [{"ip": b["ip"], "until": b["until"]} for b in store.active_bans() if b["mode"] == "enforce" and (not b["until"] or b["until"] > now)]
    blocks = [{"ip": r["value"], "until": r["until"]} for r in store.rules("block")]
    c = store.get("closed", {}) or {}
    if c.get("on") and c.get("until") and float(c["until"]) <= now:
        # a trial closing nobody confirmed: the office is open again, in the store too — not only in the kernel
        store.put("closed", {"on": False})
        store.event("closed", "info", "הלשכה נפתחה שוב: הבדיקה הסתיימה בלי אישור", "")
    closed = closed_wish(now)
    if closed.get("lapsed") and not _LAPSE_SAID["v"]:
        _LAPSE_SAID["v"] = True
        title = "הגדר של הלשכה הורד: אף אחד מבחוץ לא יכול היה לעבור אותו"
        body = ("אין כניסה מוצלחת ב-30 הימים האחרונים ואין לשכה מקושרת, ולכן הגדר בליבה ירדה והכניסה של הלשכה "
                "שומרת לבד. היא תעלה שוב מעצמה עם הכניסה הבאה.")
        store.event("closed", "warn", title, body)
        notify(title, body, "warning", "closed:lapsed",
               en=("The DGO's fence was taken down: nobody from outside could have passed it",   # the English twin (DGO-3313)
                   "There was no successful sign-in in the last 30 days and no linked DGO, so the fence in the kernel "
                   "came down and its own sign-in guards it alone. It will come up again by itself with the next "
                   "sign-in."))
    elif closed.get("on"):
        _LAPSE_SAID["v"] = False
        # the countries' networks go to the kernel only: the screen's list stays the addresses a person
        # or a sign-in let in (closed_get), not three thousand ranges. Merged into one list without
        # overlaps: an interval set refuses an allowed address that falls inside a country's range, or
        # a hand-allowed range that holds a signed-in address («conflicting intervals»), and nft then
        # refuses the whole script, bans included (Exampleu, 2026-11-22)
        nets = []
        for item in list(closed["allow"]) + COUNTRY_NETS["nets"]:
            try:
                nets.append(ipaddress.ip_network(str(item).strip(), strict=False))
            except ValueError:
                pass
        closed = {**closed, "allow": [str(n) for v in (4, 6)
                                      for n in ipaddress.collapse_addresses(x for x in nets if x.version == v)]}
    try:
        os.makedirs(SENSOR, exist_ok=True)
        write_json(os.path.join(SENSOR, "desired.json"), {"at": now, "mode": m, "bans": bans, "blocks": blocks,
                                                          "closed": closed})
    except OSError:
        pass
    write_access()


# ── the access list forward-auth's address gate reads (access.py, 0.4 v040-105) ─────────────────────
ACCESS_FILE = os.environ.get("SECURITY_ACCESS_FILE", "")
ACCESS_HEALTH = {"ok": None, "error": "", "written": 0.0}


def access_now() -> dict:
    return access.build(store.get("access_mode") or "observe", trust.own, trust.herd, trust.signed,
                        store.rules("allow"), COUNTRY_NETS["nets"], store.get("access_devices_since") or 0)


def write_access() -> None:
    """The list, where forward-auth reads it — only when it changed (access.publish). An office with no
    SECURITY_ACCESS_FILE (an old compose) writes nothing, and forward-auth has no gate."""
    if not ACCESS_FILE:
        return
    try:
        if access.publish(ACCESS_FILE, access_now()):
            ACCESS_HEALTH["written"] = time.time()
        ACCESS_HEALTH.update(ok=True, error="")
        if store.get("access_observe_since") is None:
            store.put("access_observe_since", time.time())   # the 48 hours of v040-109 count from the first list
    except OSError as e:
        if ACCESS_HEALTH.get("ok") is not False:
            store.event("access", "error", "רשימת הגישה לא נכתבה", f"{type(e).__name__}: {str(e)[:200]}")
        ACCESS_HEALTH.update(ok=False, error=f"{type(e).__name__}: {str(e)[:200]}")


def _tz():
    import zoneinfo
    try:
        return zoneinfo.ZoneInfo(DIGEST_TZ)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return zoneinfo.ZoneInfo("UTC")


def _local(ts: float, fmt: str) -> str:
    from datetime import datetime
    return datetime.fromtimestamp(ts, _tz()).strftime(fmt)


def country_refresh() -> None:
    """The networks of CLOSED_COUNTRIES, from the location database (geo.country_nets: a minute's walk
    the first time an edition is seen, the kept answer after that), into the closed posture. When they
    were first let in is kept by itself (`countries_open_at`), so the daily account does not list as
    «needs you» a person of those countries turned away before they were opened."""
    if not CLOSED_COUNTRIES:
        return
    if geo.want != "city" and any("-" in c for c in CLOSED_COUNTRIES) and not store.get("regions_unplaced_said"):
        # the country database names no region: a region home would match nothing, in silence (the second reader)
        store.put("regions_unplaced_said", time.time())
        store.event("closed", "warn", "אזור כבית הלשכה דורש את מסד המיקום המלא",
                    f"{', '.join(c for c in CLOSED_COUNTRIES if '-' in c)} לא יימצא כל עוד SECURITY_GEO={geo.want}; "
                    "כתובות האזור לא ייחשבו מהבית. SECURITY_GEO=city פותר.")
    nets = geo.country_nets(CLOSED_COUNTRIES)
    if nets is None or nets == COUNTRY_NETS["nets"]:
        return                                   # no database yet (the next pass asks again), or no change
    COUNTRY_NETS.update(nets=nets, at=time.time())
    said = f"{','.join(CLOSED_COUNTRIES)}:{len(nets)}"
    if store.get("country_nets_said") != said:
        store.put("country_nets_said", said)
        opened = store.get("countries_open_at") or {}
        for cc in CLOSED_COUNTRIES:
            opened.setdefault(cc, time.time())
        store.put("countries_open_at", opened)
        store.event("closed", "info", f"כל כתובת מ{'/'.join(countries.name(c) for c in CLOSED_COUNTRIES)} נכנסת ללשכה גם כשהיא סגורה לזרים",
                    f"{len(nets)} טווחים ממסד המיקום של הלשכה; חסימה עדיין חלה עליהן")
    write_desired()


APPLIED_STALE = 600      # the sensor writes the rules to the kernel every minute; so long without one, they stand still


def _booted() -> float:
    """When the machine started (/proc/stat btime: the host's, in a container too), or 0 when it does not say."""
    try:
        with open("/proc/stat") as f:
            return next((float(x.split()[1]) for x in f if x.startswith("btime ")), 0.0)
    except (OSError, ValueError, IndexError):
        return 0.0


def kernel_applied(now: float | None = None) -> dict:
    """What the sensor last wrote to the kernel (applied.json, written only when it SUCCEEDS) with its age judged:
    `stale` and `error` once it is older than APPLIED_STALE, and `ok` false. Exampleu's rules stood still from 22.12 to
    30.12 — every write crashed — while the screen went on saying they were applied (EXU-228). `gone`: the machine
    started since, and the kernel keeps no rules across that — nothing is in force. {} = never wrote."""
    a = read_json(os.path.join(SENSOR, "applied.json"), {}) or {}
    if not a:
        return {}
    now = time.time() if now is None else now
    at = float(a.get("at") or 0)
    if -60 <= now - at <= APPLIED_STALE:          # (one from the future: the clock was set back, and says nothing)
        return {**a, "stale": False}
    if at < _booted() - 60:
        a = {**a, "gone": True, "bans": 0, "blocks": 0, "closed": False}
    nft = ((read_json(os.path.join(SENSOR, "facts.json"), {}) or {}).get("health") or {}).get("nft") or {}
    return {**a, "ok": False, "stale": True, "error": str(nft.get("error") or "")[:300]}


def watch_kernel() -> None:
    """Says once a day that the kernel's rules stand still — on the second look in a row, a minute apart: a machine that
    woke has an old file for the seconds until the sensor writes. And says once when they are written again."""
    now, a = time.time(), kernel_applied()
    said = store.get("kernel_stale") or {}
    if not a:
        return                                    # no word from the sensor is not «it is back»
    if not a.get("stale"):
        if said.get("told"):
            store.event("kernel", "info", "חומת האש מתעדכנת שוב", "")
            notify("חומת האש מתעדכנת שוב", "החסימות והכתובות המאושרות מוחלות שוב בכל דקה.", "info", "kernel:stale",
                   en=("The firewall is being updated again", "Bans and approved addresses are applied every minute again."))
        if said:
            store.put("kernel_stale", {})
        return
    if not said:
        store.put("kernel_stale", {"seen": now, "told": 0})
        return
    if now - float(said.get("seen") or now) < 60 or now - float(said.get("told") or 0) < 86400:
        return
    since = _local(float(a.get("at") or 0), "%d.%m.%Y %H:%M")
    title = "חומת האש לא מתעדכנת"
    body = f"העדכון האחרון שהוחל: {since}. חסימה חדשה או כתובת שאושרה מאז לא מוחלת; מה שהוחל קודם בתוקף עד שיפוג."
    en = (f"The last update applied: {since}. A ban or an approved address since then is not applied; what was applied "
          "before holds until it ends.")
    if a.get("gone"):
        body = f"המחשב הופעל מחדש אחרי העדכון האחרון ({since}), ולכן כרגע שום חסימה לא בתוקף."
        en = f"The machine started again after the last update ({since}), so no ban is in force now."
    store.event("kernel", "warn", title, f"{body} {a['error']}".strip())
    notify(title, body, "warning", "kernel:stale", en=("The firewall is not being updated", en))
    store.put("kernel_stale", {**said, "told": now})


def countries_applied() -> bool:
    """The countries' networks are in the KERNEL, not only in the wish: the sensor applied a closed
    posture after they were loaded. Until then a knock from those countries is still worth an alert."""
    if not COUNTRY_NETS["nets"]:
        return False
    a = read_json(os.path.join(SENSOR, "applied.json"), {}) or {}     # (its age aside: what was applied still holds)
    return bool(a.get("ok")) and bool(a.get("closed")) and float(a.get("at") or 0) > COUNTRY_NETS["at"]


def cc_of(ip: str) -> str:
    """The country of an address: the store's row, else the location database now (a fresh address
    has no row until the backfill reaches it)."""
    row = store.one("SELECT cc FROM addr WHERE ip=?", (ip,)) or {}
    if row.get("cc"):
        return row["cc"]
    return (geo.lookup(ip) or {}).get("cc") or ""


def home_of(ip: str) -> str:
    """The office's home (CLOSED_COUNTRIES) the address is in: its country's code, or a region's (`US-TX`), by the
    location database; '' for none, and when the office names no home."""
    if not CLOSED_COUNTRIES:
        return ""
    cc = cc_of(ip)
    if cc in CLOSED_COUNTRIES:
        return cc
    regions = {countries.split(c): c for c in CLOSED_COUNTRIES if "-" in c}
    if not any(country == cc for country, _ in regions):
        return ""
    return regions.get((cc, (geo.lookup(ip) or {}).get("region") or ""), "")


def at_home(ip: str) -> bool:
    return bool(home_of(ip))


# ── the day's account of the door (digest.py, harvested from Exampleu's EXU-91/92, v040-103) ───────────
def digest_tick() -> None:
    """Once a day, at DIGEST_HOUR:DIGEST_MINUTE in the office's time zone: the day's account of the door
    to the owner's notices (and through them the office's group), to the control group when one is bound,
    and into the events. Kept by day in the store, so a restart does not repeat it (an office down from
    that hour to midnight skips that day). The day is marked before the account is made: one that fails
    is one fault event, not one every five minutes. What leaves the office (the notice, Telegram) is the
    COUNTED account — no account names, no addresses; the full one stays in the events and /api/digest."""
    from datetime import datetime
    local = datetime.now(_tz())
    day = local.strftime("%Y-%m-%d")
    if (local.hour, local.minute) < (DIGEST_HOUR, DIGEST_MINUTE) or store.get("digest_day") == day:
        return
    store.put("digest_day", day)
    facts = digest_facts(24)                             # gathered once, said twice
    title, body = digest_say(facts)
    title_out, body_out = digest_say(facts, counted=True)
    en = en_whole = None
    try:
        en = digest_say(facts, counted=True, lang="en")  # the English twin (DGO-3313): a fault in it never costs the notice
        en_whole = digest_say(facts, lang="en")          # …and its whole one, kept for /api/report (DGO-15)
    except Exception as e:                               # noqa: BLE001
        print(f"security: the account's English twin was not made: {type(e).__name__}: {e}"[:300], flush=True)
    # one row, today's over yesterday's: 37 unread accounts stood in Exampleu's list (DGO-4636). Sent first: keeping it
    # must never cost the sending
    notify(title_out, body_out, "info", "daily:latest", en=en)
    try:
        # the control group, when there is one — never through the group's lent bot: the group app's own «door-daily»
        # report already brings this account there, so it would come twice
        if not BOT.lent:
            said = en if en and office_language() == "en" else (title_out, body_out)
            BOT.send(f"🛡️ {said[0]}\n{said[1]}")
    except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
        store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])
    store.event("digest", "info", *(en_whole if en_whole and office_language() == "en" else (title, body)))
    store.put_report(day, title, body, body_out)        # kept: /api/report, `dgo security report` (v040-118)
    if en or en_whole:
        keep_report_en(day, (en or en_whole)[0], (en or ("", ""))[1], (en_whole or ("", ""))[1])


def keep_report_en(day: str, title_en: str, counted_en: str, body_en: str = "") -> None:
    """The English twin of a day's kept counted account (DGO-3313), beside the Hebrew one (store.report), so a resend
    carries it too: one kv entry by day, kept for the days the report table still keeps. `body_en` — the whole English
    account — is kept apart (DGO-15), so the counted twin's own shape does not change."""
    kept = store.get("report_en") or {}
    kept[day] = {"title": title_en, "counted": counted_en}
    days = set(store.report_days())
    store.put("report_en", {d: v for d, v in kept.items() if d in days})
    if body_en:
        whole = store.get("report_en_full") or {}
        whole[day] = {"title": title_en, "body": body_en}
        store.put("report_en_full", {d: v for d, v in whole.items() if d in days})


def office_language() -> str:
    """The office's declared language, read from the compiled locale artifact (`.generated/registry/locale.json`,
    reconcile.py `language_artifact`); «he» when there is none or it names a language this app has no digest for."""
    try:
        with open(os.path.join(REGISTRY, "locale.json"), encoding="utf-8") as f:
            code = str((json.load(f) or {}).get("active") or "").strip().lower()
    except (OSError, ValueError, AttributeError):
        return "he"
    return code if code in ("he", "en") else "he"


def in_office_words(v):
    """`v` (a sentence, or a whole answer) in the office's language: as it is in Hebrew, through english.py in English."""
    return english.walk(v) if office_language() == "en" else v


store.words = in_office_words
routers.language = office_language


def digest_now(hours: float, counted: bool = False, lang: str = "") -> tuple:
    return digest_say(digest_facts(hours, lang=lang), counted=counted, lang=(lang or "").strip().lower() or office_language())


def digest_say(facts: dict, counted: bool = False, lang: str = "he") -> tuple:
    """(title, body) of the account with the certificates' line; `lang="en"`: its English twin (DGO-3313)."""
    from datetime import datetime
    day = datetime.now(_tz()).strftime("%d.%m")
    if lang == "en":
        title, body = digest.render_en(facts, day, counted=counted)
        line = certs_line_en()
        return title, (f"{body}\n{line}" if line else body)
    title, body = digest.render(facts, day, counted=counted)
    line = certs_line()
    return title, (f"{body}\n{line}" if line else body)


def digest_facts(hours: float, lang: str = "") -> dict:
    lang = (lang or "").strip().lower() or office_language()
    def place(ip):
        g = geo.lookup(ip) or {}
        return g.get("cc") or "", g.get("city") or ""
    since = window(hours)
    facts = digest.collect(store, since, np.is_public, place, lambda a: routers.title(a, "", lang),
                           home=CLOSED_COUNTRIES, home_open=store.get("countries_open_at") or {}, home_of=home_of)
    facts["closed"] = closed_now()
    # the 0.4 chapters (v040-118): use by person and app (to the minute), and what the address gate said — by the
    # COMPLETE hours whose end falls in the window: an hour is its finest, and an account 24 hours after the last one
    # counts each hour once (one whose start fell in the window lost its rest to the next account — the reader)
    import datetime as _dt
    now = time.time()
    hours_in = set()
    t = _dt.datetime.fromtimestamp(since, _tz()).replace(minute=0, second=0, microsecond=0)
    while t.timestamp() <= now:
        end = (t + _dt.timedelta(hours=1)).timestamp()
        if since < end <= now:
            hours_in.add(t.strftime("%Y-%m-%d %H"))
        t += _dt.timedelta(hours=1)
    gh = _gate_hours()
    gate = {k: sum(int((gh.get(h) or {}).get(k) or 0) for h in hours_in) for k in ("refused", "would", "requests")}
    loaded = store.get("gate_loaded") or {}
    tail = getattr(TAILS.get("auth"), "health", {}) or {}
    edge_tail = getattr(TAILS.get("edge"), "health", {}) or {}
    gate_fresh = loaded.get("mode") in ("observe", "enforce") and now - float(loaded.get("at") or 0) < GATE_HEARTBEAT
    # The public apps: what answered without a sign-in — kind `public` (an app's open path, a site, a door another
    # office published here); NOT `door`, which is the link's own door between offices (edge.py). From the edge's
    # raw lines, kept 3 days: a longer window is «לא נמדד» for this chapter, not a short count. Requests and
    # addresses on the internet (the office's own containers and the link are not visitors).
    public = None
    if now - since <= 3 * 86400 - 60:
        agg: dict = {}
        for r in store.q("SELECT office, app, ip, COUNT(*) n FROM hit WHERE ts >= ? AND kind = 'public' "
                         "GROUP BY office, app, ip", (since,)):
            if not np.is_public(r["ip"]):
                continue
            a = agg.setdefault((r["office"] or "", r["app"] or ""), {"n": 0, "addrs": 0})
            a["n"] += int(r["n"] or 0)
            a["addrs"] += 1
        public = [{"app": routers.title(app, office, lang) or app, "kind": "public", "n": v["n"], "addrs": v["addrs"]}
                  for (office, app), v in sorted(agg.items(), key=lambda kv: -kv[1]["n"])]
    health = {"החיישן": (HEALTH.get("sensor") or {}).get("ok"),
              "יומן הקצה": edge_tail.get("ok") if "edge" in TAILS else None,
              "יומן הכניסה": tail.get("ok") if "auth" in TAILS else None}
    if NOTIFY_URL and (HEALTH.get("notify") or {}).get("ok") is not None:
        health["שירות ההתראות"] = HEALTH["notify"]["ok"]   # known only once a notice was sent since the start
    if ACCESS_FILE:
        health["רשימת הגישה"] = ACCESS_HEALTH.get("ok")
        # a heartbeat seen and then gone stale is a fault (a broken mount, an old image); never seen is unknown
        health["שער הכתובות"] = True if gate_fresh else (False if loaded.get("at") else None)
    facts.update(digest.chapters(store.usage(since), lambda h: _host_app(h, lang), gate,
                                 use_measured=store.get("use_seen") is not None and tail.get("ok") is not False
                                 and "auth" in TAILS,
                                 gate_measured=gate_fresh,
                                 public_rows=public or [], public_measured=public is not None and "edge" in TAILS
                                 and edge_tail.get("ok") is not False,
                                 health=health))
    return facts


# ── certificates measured at the edge (certs.py, harvested from Exampleu's EXU-102, v040-104) ──────────
#: a certificate this close to its end has failed to renew for 9 days already (Traefik renews 30 days ahead)
CERT_WARN_DAYS = 21
CERT_EVERY = 6 * 3600   # a full pass; a pass the edge did not answer is tried again on the next 10-minute tick


def certs_tick() -> None:
    """The certificate each public address presents at the edge (certs.py): a pass every 6 hours, only for
    the routers Traefik serves and asks a certificate for. The first to end within CERT_WARN_DAYS is told
    once a day — the events, the owner's notices and the control group — because by then renewal has
    failed for days and the address stops opening on its last day; a host that loses its certificate is
    told once. A pass the edge did not answer leaves the last record standing."""
    if not EDGE_CONTAINER:
        return
    now = time.time()
    prev = store.get("certs") or {}
    if prev.get("v") != certs.V:
        prev = {}                                # a record of another shape is not read: measured afresh
    if now - float(prev.get("at") or 0) < CERT_EVERY:
        return
    rules = [m.get("rule") for m in list(routers.meta.values()) if m.get("served") and m.get("certresolver")]
    record, tell = certs.assess(prev, [certs.probe(h, EDGE_CONTAINER) for h in certs.hosts(rules)], now,
                                CERT_WARN_DAYS)
    if record is None:
        return
    store.put("certs", record)
    day = _local(now, "%Y-%m-%d")
    closed = bool((store.get("closed", {}) or {}).get("on"))
    shut80 = closed and not port80_open()
    why_closed = (" הלשכה סגורה לזרים ופורט 80 סגור בה, ולכן Let's Encrypt לא מגיעים אליה: הוא נפתח מעצמו רק כשהוא "
                  f"מפנה ל-https ותו לא (נמדד: {_PORT80['why']}), או לפי SECURITY_CLOSED_OPEN_PORTS." if shut80 else "")
    why_closed_en = (" The DGO is closed to strangers and port 80 is shut, so Let's Encrypt cannot reach it: it opens by "
                     f"itself only while it does nothing but redirect to https (measured: {_PORT80['why']}), or as "
                     "SECURITY_CLOSED_OPEN_PORTS says." if shut80 else "")
    for kind, host, what in tell:
        if kind == "expiry":
            if store.get("certs_warned") == day:
                continue
            store.put("certs_warned", day)
            title = (f"תעודת HTTPS פגה בעוד {what} ימים: {host}" if what >= 0 else
                     f"תעודת HTTPS פגה לפני {-what} ימים: {host}")
            body = "החידוש האוטומטי לא מצליח כבר כמה ימים. ביום שהיא פגה הכתובת מפסיקה להיפתח." + why_closed
            # the English twin (DGO-3313)
            en = ((f"HTTPS certificate expires in {what} days: {host}" if what >= 0 else
                   f"HTTPS certificate expired {-what} days ago: {host}"),
                  "Automatic renewal has been failing for several days. On the day it expires the address stops "
                  "opening." + why_closed_en)
        else:
            title = f"אין תעודת HTTPS תקפה: {host}"
            body = f"הכתובת לא נפתחת בלי אזהרה ({what})." + why_closed
            en = (f"No valid HTTPS certificate: {host}",
                  f"The address does not open without a warning ({what})." + why_closed_en)
        store.event("certs", "warn", title, body, host)
        notify(title, body, "error", f"certs:{kind}:{host}:{day}", en=en)
        try:
            BOT.send(f"⚠️ {title}\n{body}")
        except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
            store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])


def certs_line() -> str:
    """The daily account's line about the certificates: the first to end, and the addresses with none."""
    rec = store.get("certs") or {}
    hs = (rec.get("hosts") or []) if rec.get("v") == certs.V else []
    known = [h for h in hs if h.get("known")]
    bad = [h["host"] for h in hs if not h.get("ok")]
    parts = []
    if known:
        f = min(known, key=lambda h: h["known"])
        days = int((f["known"] - time.time()) // 86400)
        parts.append(f"תעודות HTTPS: הראשונה פגה ב-{_local(f['known'], '%d.%m.%Y')} "
                     + (f"(בעוד {days} ימים, {f['host']})" if days >= 0 else f"(פגה לפני {-days} ימים, {f['host']})"))
    if bad:
        parts.append("בלי תעודה תקפה: " + ", ".join(bad[:5]) + (f" ועוד {len(bad) - 5}" if len(bad) > 5 else ""))
    return " · ".join(parts)


def certs_line_en() -> str:
    """`certs_line` in English: the English twin of the account's line (DGO-3313)."""
    rec = store.get("certs") or {}
    hs = (rec.get("hosts") or []) if rec.get("v") == certs.V else []
    known = [h for h in hs if h.get("known")]
    bad = [h["host"] for h in hs if not h.get("ok")]
    parts = []
    if known:
        f = min(known, key=lambda h: h["known"])
        days = int((f["known"] - time.time()) // 86400)
        parts.append(f"HTTPS certificates: the first expires on {_local(f['known'], '%d.%m.%Y')} "
                     + (f"(in {days} days, {f['host']})" if days >= 0 else f"(expired {-days} days ago, {f['host']})"))
    if bad:
        parts.append("No valid certificate: " + ", ".join(bad[:5]) + (f" and {len(bad) - 5} more" if len(bad) > 5 else ""))
    return " · ".join(parts)


def sender() -> None:
    while not STOP.is_set():
        try:
            n = notices_q.get(timeout=2)
        except queue.Empty:
            continue
        try:
            req = urllib.request.Request(f"{NOTIFY_URL}/api/notifications", data=json.dumps(n).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()                  # noqa: S310
            HEALTH["notify"] = {"ok": True, "error": ""}
        except urllib.error.HTTPError as e:
            HEALTH["notify"] = {"ok": False, "error": said(e, "שירות ההתראות")}
        except (urllib.error.URLError, OSError, ValueError):
            HEALTH["notify"] = {"ok": False, "error": "אין תשובה משירות ההתראות"}


_PTR_TRIED: dict = {}


def reverse_names() -> None:
    """Name the public destinations nobody named. A connection made to a bare address (an SSH to a
    server, the clock's NTP) carries no DNS answer and no TLS name, and the outbound list said
    «ללא שם» for every one of them. Their reverse name (PTR) is asked once a day per address — the
    question itself goes out through this machine's resolver, and is listed like every other call —
    and stored with a zero count, so a name the traffic itself carried always ranks first."""
    since = time.time() - 24 * 3600
    rows = store.q("SELECT f.dst ip FROM flow f LEFT JOIN name n ON n.ip=f.dst WHERE f.dir='out' AND f.last>=? "
                   "AND n.ip IS NULL GROUP BY f.dst ORDER BY SUM(f.n) DESC LIMIT 60", (since,))
    now = time.time()
    todo = [r["ip"] for r in rows if np.is_public(r["ip"]) and now - _PTR_TRIED.get(r["ip"], 0) > 24 * 3600][:20]
    if not todo:
        return
    for ip in todo:
        _PTR_TRIED[ip] = now
    found = []
    # not `with`: leaving that block waits for every lookup, and a resolver that never answers would hold
    # this pass forever; a lookup that outlives its four seconds finishes on its own thread and is dropped
    pool = ThreadPoolExecutor(max_workers=4)
    futs = {ip: pool.submit(socket.gethostbyaddr, ip) for ip in todo}
    for ip, fut in futs.items():
        try:
            name = (fut.result(timeout=4)[0] or "").rstrip(".").lower()
        except (OSError, FutureTimeout):
            continue
        if name and name != ip:
            found.append({"ip": ip, "name": name, "via": "ptr", "first": now, "last": now, "n": 0})
    pool.shutdown(wait=False, cancel_futures=True)
    store.add_names(found)


# ── an attempt from an address the office does not know: tell the owner, let him approve at once ───
# Harvested from Exampleu's office (EXU-92, 0.4 v040-103). The bot and its control group are tgbot.py's.
# Its token lives in «חיבורים ומפתחות» (slot TG_SLOT, this app's connections[]); SECURITY_TELEGRAM_TOKEN in
# .env is the seed when the slot is empty. With neither, the office's group bot (its group app's) is LENT
# to send the approvals and alerts into the group, and the group's relay hands back their taps (group_bot,
# /callback; DGO-2619). No token and no lent bot = no bot: nothing here reaches Telegram, and the
# owner's notices (and through them the office's group) carry what there is to say. What the control group
# SAYS to the bot is not read here: Azaria in the group is v040-203, which moves receiving to the
# Telegram app (one getUpdates reader per bot) — until then the bot hears taps, joins and /pair only.
TG_TOKEN_SEED = os.environ.get("SECURITY_TELEGRAM_TOKEN", "")
TG_CHAT = os.environ.get("SECURITY_TELEGRAM_CHAT", "")
TG_SLOT = "security-telegram-bot-token"
CONNECTIONS_URL = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
TG_LEASE = {"at": 0.0, "error": ""}
#: an approval from the control group opens the office to that address for this long — a sign-in from it
#: then keeps it in for 30 days (Trust.signed); Exampleu's approval was for ever, for any address
APPROVE_SECONDS = 24 * 3600
#: how long after the bot asked about an address a tap on it still counts
ASKED_SECONDS = 7 * 86400


def _container_id() -> str:
    """This container's id — the credential plane's second factor (platform-base/connections/identity.py),
    read out of mountinfo as every consumer reads it."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                i = line.find("/containers/")
                c = line[i + 12:i + 76] if i != -1 else ""
                if len(c) == 64 and all(ch in "0123456789abcdef" for ch in c):
                    return c
    except OSError:
        pass
    return ""


def tg_token():
    """(token, where) for the bot: the slot in «חיבורים ומפתחות», leased under this container's identity,
    else the .env seed. None when the plane could not be asked — the bot keeps the token it has. Asked
    every minute while the bot is not working (the owner is filling the slot), every ten once it is: each
    lease is a line in the plane's grant log."""
    # every 10 minutes once the bot works; every 30 while it does not — an office with no bot writes 48 grant
    # lines a day, not 1,440 — and at once after a pairing code is asked for (telegram_pair resets the clock)
    if time.time() - TG_LEASE["at"] < (600 if BOT.me else 1800):
        return None
    headers = {"Content-Type": "application/json"}
    cid = _container_id()
    if cid:
        headers["X-Conn-Container"] = cid
    req = urllib.request.Request(f"{CONNECTIONS_URL}/api/broker/lease", method="POST", headers=headers,
                                 data=json.dumps({"service": "security", "connections": [TG_SLOT]}).encode())
    try:
        with urllib.request.urlopen(req, timeout=10) as r:                    # noqa: S310 — the office network
            env = (json.loads(r.read()) or {}).get("env") or {}
        TG_LEASE.update(at=time.time(), error="")
    except urllib.error.HTTPError as e:
        TG_LEASE.update(at=time.time(), error=f"חיבורים ומפתחות סירב: HTTP {e.code}")
        env, refused = {}, True
    except (urllib.error.URLError, OSError, ValueError):
        return None
    else:
        refused = False
    tok = (env.get("SECURITY_TELEGRAM_TOKEN") or "").strip()
    own = (tok, "connections") if tok else (TG_TOKEN_SEED, "env") if TG_TOKEN_SEED else None
    if own:
        # The group's own bot typed here as well is still ONE bot, and its one reader is the group's relay: it is lent,
        # sent with and never polled. Measured on an office on 2026-12-28: both apps held the one bot, this one polled
        # it, and Azaria heard nothing of the group (DGO-4636)
        lent, mark = group_bot(), hashlib.sha256(own[0].encode()).hexdigest()
        if lent is None:
            # Not known now: what stands is kept, and it is asked again in a minute. At a start nothing stands yet, and
            # the group's app starts beside this one: the token is taken only if it was already found to be this app's
            # own (`tg_own`), or this would poll the group's bot and lose what the group said (the second reader)
            TG_LEASE["at"] = 0.0
            return own if not BOT.me and store.get("tg_own") == mark else None
        groups = bool(lent) and lent[0] == own[0]
        if store.get("tg_own") != ("" if groups else mark):
            store.put("tg_own", "" if groups else mark)
        return lent if groups else own
    if refused:
        # the plane refused the slot: as before for this app's own bot; never a switch to the group's on a refusal
        return None if BOT.lent else ("", "")
    lent = group_bot()
    if lent is None:
        # the group's app or the vault did not answer: a lent bot is kept; this app's own token, emptied from its
        # slot, is let go as before
        return None if BOT.lent else ("", "")
    return lent or ("", "")


#: the office's group app, as THAT app declares it (`contributes.env` in its app.json — this base app never names a
#: layer-3 app, G9): its address, and its bot's token where the office keeps it in .env rather than in the vault. Its
#: bot is LENT to this app while TG_SLOT is empty (tgbot.py, DGO-2619). Empty = the office has no group app.
GROUP_APP_URL = os.environ.get("SECURITY_GROUP_APP_URL", "").strip().rstrip("/")
GROUP_BOT_TOKEN_ENV = os.environ.get("SECURITY_GROUP_BOT_TOKEN", "").strip()
GROUP_BOT_PROTOCOL = "telegram_bot"
GROUP_BOT_LABEL = os.environ.get("TELEGRAM_BOT_LABEL") or "בוט טלגרם ראשי"


def _get_json(url: str, timeout: float = 10):
    headers = {"X-Conn-Container": _container_id()} if url.startswith(CONNECTIONS_URL) and _container_id() else {}
    req = urllib.request.Request(url, headers=headers)          # the vault's grant log names this container
    with urllib.request.urlopen(req, timeout=timeout) as r:                        # noqa: S310 — the office network
        return json.loads(r.read() or b"{}")


def group_bot():
    """(token, tgbot.LENT, {"id", "title"}) — the bot of the office's group and its group, for this app to SEND with
    while its own slot is empty; () when there is none to lend; None when the group's app or the vault did not answer
    (a restart, a 5xx): the caller keeps what it has.

    Lent only where the group is heard THROUGH that bot (`group.source: bot`): there the group's relay is the bot's one
    reader and hands this app its taps (POST /callback). Heard through the owner's account, nobody would hand them
    back, and a button nobody answers is worse than the owner's notices. The token is the one the relay takes: the
    vault's «telegram_bot» row by its label, or the only one; else the office's .env (GROUP_BOT_TOKEN_ENV)."""
    if not GROUP_APP_URL:
        return ()
    try:
        group = (_get_json(GROUP_APP_URL + "/api/settings") or {}).get("group") or {}
    except urllib.error.HTTPError as e:
        return () if e.code < 500 else None
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if group.get("source") != "bot" or not str(group.get("chat_id") or "").strip():
        return ()
    tok = ""
    try:
        rows = (_get_json(f"{CONNECTIONS_URL}/api/instances?protocol={GROUP_BOT_PROTOCOL}") or {}).get("instances") or []
        rows = [r for r in rows if isinstance(r, dict) and r.get("protocol") == GROUP_BOT_PROTOCOL]
        pick = next((r for r in rows if (r.get("label") or "").strip() == GROUP_BOT_LABEL), None) or \
            (rows[0] if len(rows) == 1 else None)
        if pick is not None:
            secret = _get_json(f"{CONNECTIONS_URL}/api/instances/{pick['id']}/secret") or {}
            tok = str((secret.get("secret") or {}).get("token") or "").strip()
    except urllib.error.HTTPError as e:
        if e.code >= 500:
            return None
    except (urllib.error.URLError, OSError, ValueError):
        return None
    tok = tok or GROUP_BOT_TOKEN_ENV
    if not tok:
        return ()
    return tok, tgbot.LENT, {"id": str(group["chat_id"]).strip(), "title": str(group.get("title") or "")}


def tg_say(level: str, title: str, body: str = "", en=None) -> None:
    """What the bot has to tell the owner (connected, bound, removed, a bad token): an event, and his
    notices — these happen a few times in the bot's life, not a few times a day. `note` is an event only:
    what anyone who knows the bot's @name can cause (adding it to a group) never reaches his notices.
    `en`: the notice's English twin (DGO-3313), (title_en, body_en)."""
    if level == "note":
        store.event("telegram", "info", title, body)
        return
    store.event("telegram", level, title, body)
    notify(title, body, "error" if level == "error" else "warning" if level == "warn" else "info", f"telegram:{title}",
           en=en)


#: the office's Shabbat clock (scripts/shabbat.py, mounted read-only as the group's relay mounts it): while it says
#: Shabbat, what this app says in the DGO's group through its lent bot goes out silent — the group's rule
SHABBAT_CLOCK = os.environ.get("SECURITY_SHABBAT_CLOCK", "/opt/dgo/scripts/shabbat.py")
_SHABBAT: dict = {}


def in_shabbat() -> bool:
    """Inside Shabbat by the office's clock; False where the clock is not mounted or cannot say (nothing is held)."""
    if "window" not in _SHABBAT:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("dgo_shabbat", SHABBAT_CLOCK)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _SHABBAT["window"] = mod.window
        except Exception:                                  # noqa: BLE001 — no clock here: nothing is held
            _SHABBAT["window"] = None
    if _SHABBAT["window"] is None:
        return False
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    try:
        start, end = _SHABBAT["window"](now)[:2]
        return start <= now < end
    except Exception:                                      # noqa: BLE001 — a clock that cannot say is not Shabbat
        return False


BOT = tgbot.Bot(store, tg_token, TG_CHAT, tg_say, quiet=in_shabbat)
BOT.words = in_office_words


def allow_address(ip: str, note: str, who: str, seconds: float = APPROVE_SECONDS) -> float:
    """An address let through the closed office for `seconds` (0 = until taken off by hand): the
    `allow` rule with its expiry. Returns the expiry."""
    a = ipaddress.ip_address(ip)
    # an IPv6 person is their /64 — a phone's privacy address changes inside it within the day
    value = str(ipaddress.ip_network(f"{a}/64", strict=False)) if a.version == 6 else str(a)
    until = time.time() + seconds if seconds else 0
    with RULES_LOCK:                             # one change of the allow-list at a time, as the screen's (reader 9)
        for r in store.rules("allow"):
            try:
                covers = a in ipaddress.ip_network(r["value"], strict=False)
            except ValueError:
                covers = False
            if covers and (not r.get("until") or (until and float(r["until"]) >= until)):
                return float(r.get("until") or 0)    # allowed already, for as long or longer: a tap never shortens it
        store.set_rule("allow", value, note[:200], until, who)
        store.event("rule", "info", f"הותרה {value}" + (f" עד {_local(until, '%d.%m %H:%M')}" if until else ""), note, value)
    trust.refresh()
    write_desired()
    return until


def _plausible(ip: str) -> bool:
    """Is this stranger worth waking the owner for? The internet sends a few of these an hour, all
    scanners; the office's people arrive from the same provider range as an address that already signed
    in (a phone, a laptop on another line). Anything else is silence. (Exampleu's office also took any
    address of its own country — with Israel let through its fence, that asked about nobody; as a product
    default «a country someone signed in from» makes every scanner of the home country «near».)"""
    try:
        a = ipaddress.ip_address(ip)
        if a.version == 4:
            net = ipaddress.ip_network(f"{ip}/16", strict=False)
            return any(ipaddress.ip_address(k) in net for k in trust.signed if ":" not in k)
    except ValueError:
        pass
    return False


#: an address knocking at the closed office, as attempts() saw it: [first pass, packets then, passes it grew in]
_KNOCKS: dict = {}
# A person reloading keeps at it for minutes and sends many packets; ONE connect() of a scanner already
# resends its SYN at 1, 3, 7, 15, 31, 63 and 127 s — across three 20-s passes, which Exampleu's 40 s / 3 passes
# took for a person (the second reader of v040-103). So: 3 minutes, 4 passes, 20 packets.
KNOCK_SPAN = 180         # seconds of knocking again and again
KNOCK_PASSES = 4         # passes of attempts() (20 s apart) in which its count grew
KNOCK_PACKETS = 20       # packets with no answer, at least


def attempts() -> None:
    """Every address that knocks at the closed office and got no answer. What looks like a PERSON — near
    an address that signed in (`_plausible`), or one that keeps trying (`KNOCK_PASSES` passes over
    `KNOCK_SPAN` seconds: a browser retrying and a person reloading, where a scanner sends one burst
    and leaves) — is put to the control group with an approve button, or, with no group, to the
    owner's notices (only a plausible one). The rest, the internet's background of scanners, is counted
    by the day's account (digest.py), not messaged one by one."""
    if not closed_now():
        return                                   # open, a trial that ended, or a lapsed fence: nobody is unanswered
    now = time.time()
    for ip in [k for k, v in _KNOCKS.items() if now - v[0] > 3600]:
        del _KNOCKS[ip]
    allowed = set(closed_wish(now).get("allow") or [])
    for r in store.q("SELECT ip, pin, pout FROM vol WHERE last>=? AND pin>=3", (now - 120,)):
        ip = r["ip"]
        if r["pout"] or ip in allowed or trust.why(ip) or not np.is_public(ip):
            continue
        if countries_applied() and at_home(ip):
            continue                             # its country is let in already: nothing to approve
        k = _KNOCKS.setdefault(ip, [now, r["pin"], 1])
        if r["pin"] > k[1]:
            k[1], k[2] = r["pin"], k[2] + 1
        near = _plausible(ip)
        keeps = k[2] >= KNOCK_PASSES and now - k[0] >= KNOCK_SPAN and r["pin"] >= KNOCK_PACKETS
        if not (near or keeps):
            continue
        if now - float(store.get(f"tried:{ip}", 0) or 0) < 6 * 3600:
            continue
        if now - float(store.get(f"tg_no:{ip}", 0) or 0) < 30 * 86400:
            continue                             # the group said «התעלם» this month
        store.put(f"tried:{ip}", now)
        place = {k2: v for k2, v in (store.one("SELECT cc, city, org FROM addr WHERE ip=?", (ip,)) or {}).items() if v}
        place = {**(geo.lookup(ip) or {}), **place}
        where = " · ".join(x for x in (place.get("city"), countries.name(place["cc"]) if place.get("cc") else "",
                                       (place.get("org") or "")[:40]) if x) or "מקום לא ידוע"
        why = ("ברשת של כתובת שכבר נכנסה ללשכה" if near else
               f"מנסה שוב ושוב כבר {int(now - k[0])} שניות — כך נראה אדם, לא סורק")
        title = f"מישהו מנסה להתחבר ללשכה: {ip}"
        body = f"{where}. הלשכה סגורה לכתובות לא מוכרות ולא ענתה לו. אם זה אתה או מישהו מהמשרד, אשר."
        store.event("attempt", "warn", title, f"{body} ({why})", ip)
        sent = None
        try:
            sent = BOT.send(f"🔒 ניסיון כניסה ללשכה\n{ip}\n{where}\n{why}; {r['pin']} חבילות בלי תשובה.\n"
                            "מכירים? «אשר ל-24 שעות» פותח לו את הלשכה; כניסה ממנה מחזיקה אותו 30 יום.",
                            [[{"text": "✅ אשר ל-24 שעות", "callback_data": f"ok:{ip}"},
                              {"text": "🚫 התעלם", "callback_data": f"no:{ip}"}]])
        except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
            store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])
        if not sent:
            herd_ask(ip, where, why)             # no group here: a linked office's group is asked (herd_post)
        if not sent and near:
            # the English twin (DGO-3313)
            where_en = " · ".join(x for x in (place.get("city"), countries.name_en(place["cc"]) if place.get("cc") else "",
                                              (place.get("org") or "")[:40]) if x) or "unknown place"
            notify(title, body, "warning", f"attempt:{ip}",
                   en=(f"Someone is trying to connect to the DGO: {ip}",
                       f"{where_en}. The DGO is closed to unknown addresses and did not answer. If it is you or "
                       "someone of yours, approve."))


def on_tap(verb: str, arg: str, by: str):
    """A tap in the control group: what the message says now, or None for a button we never sent. Only
    an address the bot itself asked about in the last ASKED_SECONDS counts (Exampleu's took any address a
    modified client sent), and «אשר» opens it for APPROVE_SECONDS, not for ever. «hok» / «hno» are a linked
    office's request, put in this group by herd_post: their answer is kept for that office (herd_tap)."""
    if verb in ("hok", "hno"):
        return herd_tap(verb, arg, by)
    try:
        ip = str(ipaddress.ip_address(arg))
    except ValueError:
        return None
    if time.time() - float(store.get(f"tried:{ip}", 0) or 0) > ASKED_SECONDS:
        return None
    if verb == "ok":
        until = allow_address(ip, f"אושר בקבוצת השליטה בטלגרם על ידי {by}", "telegram")
        if not until:
            return f"✅ {ip} מותרת כבר ללא הגבלת זמן — לא שונה דבר"
        return f"✅ אושר על ידי {by} — {ip} יכול להיכנס עד {_local(until, '%d.%m %H:%M')}"
    if verb == "no":
        store.put(f"tg_no:{ip}", time.time())
        store.event("attempt", "info", f"{ip} לא אושר", f"בקבוצת השליטה בטלגרם, על ידי {by}", ip)
        return f"🚫 {by} לא אישר — לא נשאל עליו שוב החודש"
    return None


def telegram_poll() -> None:
    """The group's taps, and the bot joining or leaving a group (tgbot.py): this machine asks Telegram,
    outbound only, so it works while the office is closed to everyone."""
    try:
        if not BOT.poll(on_tap):
            STOP.wait(10)
    except (tgbot.TgError, urllib.error.URLError, OSError, ValueError):
        STOP.wait(10)


# ── an office with no group asks a linked office's group (DGO-2619): only READS cross the link ────────
# vps1, the public hub, has no group app and so no bot to lend. Its approval requests are kept here and shown
# (GET /api/herd/asks, empty while this office has a bot). A linked office whose bot works — the HP, through its
# group's lent bot — reads them over the link (herd_post), puts each in ITS group with «אשר» / «התעלם», and keeps
# what was pressed (herd_tap). The asking office reads those answers over the link (GET /api/herd/decisions: the
# serving door stamps X-Dgo-Office, so each office reads only its own) and approves by its OWN act, and only an
# address it asked about itself, after it asked (herd_decisions). Neither office writes the other's state (the
# pairing contract's §9), and SECURITY_REMOTE_CONTROL is not touched. Two linked offices with a working bot would
# each put the same request in their own group; the herd has one (the HP's).
HERD_ASKS_MAX = 50           # requests kept for the herd, the newest
HERD_POST_MAX = 10           # requests one pass puts into the group, at most
CALLBACK_DATA_MAX = 64       # Telegram's limit on a button's data, in bytes
#: the linked offices whose group may answer this office's requests (comma-separated office ids, as this office's
#: registry names them); empty = any linked office that gives this office its security app. Either way an answer
#: only lets the address see the sign-in page: whoever comes still signs in.
HERD_APPROVERS = {o.strip().lower() for o in os.environ.get("SECURITY_HERD_APPROVERS", "").split(",") if o.strip()}
HERD_LOCK = threading.Lock()  # herd_asks and herd_dec:* are read, changed and written back by more than one thread


def _canon_ip(ip: str) -> str:
    try:
        return str(ipaddress.ip_address(str(ip)))
    except ValueError:
        return str(ip)


def herd_ask(ip: str, where: str, why: str) -> None:
    """A request this office could not put to a group of its own: kept for a linked office's group. Each request
    has an id of its own, which the answering office echoes back: an answer is matched to THIS request by it,
    never by comparing two offices' clocks. An office with a bot (whose send failed) keeps none."""
    import secrets
    if BOT.ready():
        return
    ip, now = _canon_ip(ip), time.time()
    with HERD_LOCK:
        asks = {k: v for k, v in (store.get("herd_asks") or {}).items() if now - float(v.get("at") or 0) < ASKED_SECONDS}
        asks[ip] = {"ip": ip, "id": secrets.token_hex(6), "where": " ".join(str(where).split())[:120],
                    "why": " ".join(str(why).split())[:160], "at": now}
        for old in sorted(asks, key=lambda k: asks[k]["at"])[:-HERD_ASKS_MAX]:
            asks.pop(old)
        store.put("herd_asks", asks)


def _herd_label(office: str) -> str:
    return str((herd.offices().get(office) or {}).get("label") or office)


def herd_post() -> None:
    """This office's bot works: every linked office's open requests (their GET /api/herd/asks) go into this
    office's group, each once per request (a new request of the same address after an answer is a new message)."""
    if not BOT.ready():
        return
    now, n = time.time(), 0
    for row in herd.each("security", "/api/herd/asks"):
        data = row.get("data") if row.get("ok") else None
        asks = data.get("asks") if isinstance(data, dict) else None
        if not isinstance(asks, list):
            continue                                       # not answered, an older office (404), or not this shape
        office = str(row["office"]).lower()
        for a in asks[-HERD_ASKS_MAX:]:
            if not isinstance(a, dict):
                continue
            try:
                ip = str(ipaddress.ip_address(str(a.get("ip") or "")))
            except ValueError:
                continue
            ask_id = str(a.get("id") or "")[:24]
            if not ask_id:
                continue
            key = f"herd_posted:{office}:{ip}"
            if (store.get(key) or {}).get("id") == ask_id:
                continue                                   # this request is in the group already
            ok, no = f"hok:{office}:{ip}", f"hno:{office}:{ip}"
            if len((tgbot.SEC + ok).encode()) > CALLBACK_DATA_MAX:
                store.event("telegram", "warn", f"בקשת אישור מ{row['label']} לא נשלחה לקבוצה: {ip}",
                            "שם הלשכה והכתובת ארוכים מהמקום שטלגרם נותן לכפתור")
                store.put(key, {"id": ask_id, "posted": 0})
                continue
            if n >= HERD_POST_MAX:
                return
            where = " ".join(str(a.get("where") or "").split())[:120]
            why = " ".join(str(a.get("why") or "").split())[:160]
            try:
                sent = BOT.send(f"🔑 בקשת אישור לשער הכתובות · {row['label']}\n{ip}\n{where}\n{why}".rstrip(),
                                [[{"text": "✅ אשר ל-24 שעות", "callback_data": ok},
                                  {"text": "🚫 התעלם", "callback_data": no}]])
            except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
                store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])
                return
            if sent:
                n += 1
                store.put(key, {"id": ask_id, "posted": now})
                store.event("gate", "info", f"בקשת אישור מ{row['label']} נשלחה לקבוצה: {ip}", where, ip)


def herd_tap(verb: str, arg: str, by: str):
    """«אשר» / «התעלם» on a linked office's request: kept for that office to read (GET /api/herd/decisions) —
    nothing of that office is written from here. Only a request this office put in its group counts."""
    office, _, ip = str(arg).partition(":")
    office = office.lower()
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        return None
    now = time.time()
    posted = store.get(f"herd_posted:{office}:{ip}") or {}
    if now - float(posted.get("posted") or 0) > ASKED_SECONDS:
        return None
    with HERD_LOCK:
        decs = {k: v for k, v in (store.get(f"herd_dec:{office}") or {}).items()
                if now - float(v.get("at") or 0) < ASKED_SECONDS}
        # the request's own id goes back with the answer: the asking office matches it, never a time of this clock
        decs[ip] = {"ip": ip, "id": posted.get("id") or "", "verb": "ok" if verb == "hok" else "no", "by": by[:60],
                    "at": now}
        store.put(f"herd_dec:{office}", decs)
    label = _herd_label(office)
    store.event("rule", "info", f"{'אושרה' if verb == 'hok' else 'לא אושרה'} {ip} · {label}", f"בקבוצה, על ידי {by}", ip)
    if verb == "hok":
        return f"✅ אושר על ידי {by} — {ip} יוכל להיכנס בעוד דקה, ל-24 שעות · {label}"
    return f"🚫 {by} לא אישר — לא נשאל עליו שוב החודש · {label}"


def herd_decisions() -> None:
    """This office asked a linked office's group: its answers (that office's GET /api/herd/decisions, about this
    office alone) are read, and an «אשר» approves the address HERE — only an address this office asked about, and
    only an answer given after it asked."""
    if not store.get("herd_asks"):
        return
    for row in herd.each("security", "/api/herd/decisions"):
        if HERD_APPROVERS and str(row.get("office") or "").lower() not in HERD_APPROVERS:
            continue                                       # not an office this one lets answer it
        data = row.get("data") if row.get("ok") else None
        decs = data.get("decisions") if isinstance(data, dict) else None
        if not isinstance(decs, list):
            continue
        for d in decs:
            if not isinstance(d, dict):
                continue
            ip = _canon_ip(d.get("ip") or "")
            with HERD_LOCK:
                asks = store.get("herd_asks") or {}
                a = asks.get(ip)
                # this request's own id, echoed back: an answer to an earlier request (or to none) is not this one's
                if not a or not a.get("id") or str(d.get("id") or "") != a["id"]:
                    continue
                if time.time() - float(store.get(f"tried:{ip}", 0) or 0) > ASKED_SECONDS:
                    continue
                if d.get("verb") not in ("ok", "no"):
                    continue
                asks.pop(ip, None)
                store.put("herd_asks", asks)
            by = " ".join(str(d.get("by") or "?").split())[:60]
            if d.get("verb") == "ok":
                allow_address(ip, f"אושר בקבוצה של {row['label']} על ידי {by}", "telegram")
            else:
                store.put(f"tg_no:{ip}", time.time())
                store.event("attempt", "info", f"{ip} לא אושר", f"בקבוצה של {row['label']}, על ידי {by}", ip)


def herd_tick() -> None:
    for step in (herd_post, herd_decisions):                # one that breaks never keeps the other from its pass
        try:
            step()
        except Exception as e:                             # noqa: BLE001
            store.event("fault", "error", f"{step.__name__}: {type(e).__name__}", str(e)[:400])


def loop(name: str, every: float, fn) -> None:
    def run():
        while not STOP.is_set():
            t0 = time.time()
            try:
                fn()
            except Exception as e:                                         # noqa: BLE001 — one bad pass must not end the loop
                store.event("fault", "error", f"{name}: {type(e).__name__}", str(e)[:400])
            STOP.wait(max(0.5, every - (time.time() - t0)))
    threading.Thread(target=run, daemon=True, name=name).start()


#: seconds the refresher rests after each whole reading of the machine, however long the reading took — a machine slow to
#: answer is not read back to back (the `loop` helper would start again at once after a pass longer than its period)
OVERVIEW_REST_S = 5.0
#: …and while NOBODY has looked at the whole overview for LOOKED_S, it rests this long (DGO-3095 cell 5.4): a reading is
#: ~80 `docker stats`, which kept this app at 7.9 % of a core and dockerd busy at midnight with no screen open. A look
#: (hostinfo.look) wakes it at once, so the first answer is the kept reading with its age, and the next is fresh.
OVERVIEW_IDLE_REST_S = 60.0
LOOKED_S = 120.0


def overview_rest() -> float:
    return OVERVIEW_REST_S if host.looked_within(LOOKED_S) else OVERVIEW_IDLE_REST_S


def refresh_overview() -> None:
    """The host overview, read in the background for as long as the app runs (host.warm); a request answers from it."""
    while not STOP.is_set():
        try:
            facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
            host.warm(hostname=facts.get("hostname") or "")
        except Exception as e:                                             # noqa: BLE001 — one bad reading must not end it
            store.event("fault", "error", f"overview: {type(e).__name__}", str(e)[:400])
        host.looked.clear()
        host.looked.wait(overview_rest())


def sensor_watch() -> None:
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    age = time.time() - (facts.get("at") or 0)
    was = HEALTH["sensor"].get("ok")
    ok = age < 120
    HEALTH["sensor"] = {"ok": ok, "age_s": int(age) if facts else None}
    if was is True and not ok:
        store.event("sensor", "error", "החיישן לא כותב", f"facts.json לא עודכן {int(age)} שניות")
        notify("החיישן של האבטחה הפסיק לעבוד", "החיישן לא כתב כבר יותר משתי דקות: אין מעקב יציאות ואין אכיפת חסימות.", "error", "sensor-down",
               en=("The security sensor stopped working",                     # the English twin (DGO-3313)
                   "The sensor has not written for more than two minutes: no tracking of outbound traffic and no "
                   "enforcement of bans."))


def boot() -> None:
    if store.get("mode") is None:
        store.put("mode", "observe")
        store.put("learning_until", time.time() + 24 * 3600)
        store.event("mode", "info", "האבטחה הופעלה במצב צפייה", "לומדת את התנועה הרגילה; חסימות נרשמות ולא נאכפות עד שהבעלים עובר לאכיפה.")
    routers.refresh()
    trust.refresh()
    if TRUSTED_REFUSED:
        # the edge (traefik) takes EDGE_TRUSTED_PROXIES as written; the gate and this app drop an entry too wide or
        # not an address — then the edge trusts a hop the gate does not, and the edge's log names what a visitor
        # wrote (reader 9). Said once per start.
        title = "EDGE_TRUSTED_PROXIES: רשומה שהקצה סומך עליה והשער לא"
        body = (f"{len(TRUSTED_REFUSED)} רשומות ברשימת המתווכים נדחו כאן (רחבות מ-/8, או לא כתובת) — הקצה עדיין סומך "
                "עליהן. הסר אותן מ-.env והפעל את הקצה מחדש.")
        store.event("access", "warn", title, body, "")
        notify(title, body, "warning", "access:trusted-refused",
               en=("EDGE_TRUSTED_PROXIES: an entry the edge trusts and the gate does not",   # the English twin (DGO-3313)
                   f"{len(TRUSTED_REFUSED)} entries in the intermediaries list were refused here (wider than /8, or "
                   "not an address) — the edge still trusts them. Remove them from .env and restart the edge."))
    if CLOSED_COUNTRIES:
        # the countries' kept networks before the first fence is written: a restart must not drop them for
        # the minutes a walk takes (the second reader of v040-102); a missing or stale answer waits for `geo`
        nets = geo.country_nets(CLOSED_COUNTRIES, cached_only=True)
        if nets:
            COUNTRY_NETS.update(nets=nets, at=time.time())
    write_desired()
    start_tails()
    # (no thread of its own for the location database: the `geo` loop below runs at once, and a second
    #  start beside it downloaded every edition twice on each restart)
    threading.Thread(target=sender, daemon=True, name="notify").start()
    loop("ingest", 2, lambda: (ingest_hits(), ingest_spool()))
    loop("decide", 10, decide)
    loop("door", 10, ingest_door)
    loop("routers", 60, lambda: (routers.refresh(), follow_lan_signin()))
    loop("trust", 30, trust.refresh)
    loop("host", 10, host.tick)
    threading.Thread(target=refresh_overview, daemon=True, name="overview").start()
    loop("sensor", 15, sensor_watch)
    loop("kernel", 60, watch_kernel)
    loop("port80", PORT80_EVERY_S, port80_tick)
    loop("retention", 3600, store.retention)
    loop("geo", 6 * 3600, geo.refresh)
    # the countries' networks, in a loop of their own: a walk that fails (or runs out of memory) never stops
    # the location database from refreshing; every 10 minutes, so a new edition is walked soon after it lands
    loop("countries", 600, country_refresh)
    loop("geo-fill", 300, lambda: store.geo_backfill(geo))
    loop("ptr", 120, reverse_names)
    loop("addrs", 5, remember_addrs)
    loop("attempts", 20, attempts)
    loop("telegram", 1, telegram_poll)
    loop("telegram-token", 60, BOT.refresh)
    loop("herd-asks", 30, herd_tick)           # a linked office's requests into this group, and its answers back
    loop("digest", 300, digest_tick)
    loop("certs", 600, certs_tick)           # a full pass every CERT_EVERY; an unanswered one again in 10 minutes


# ── HTTP ─────────────────────────────────────────────────────────────────────────────────────────


class Said(JSONResponse):
    """Every answer of this app, in the office's language: in an English one its Hebrew sentences — a ban's reason, a
    kept event, a refusal — go out through the table of english.py (DGO-3868). A Hebrew office's answers are untouched."""

    def render(self, content) -> bytes:
        return super().render(in_office_words(content))


app = FastAPI(title="security", docs_url=None, redoc_url=None, openapi_url=None, default_response_class=Said)


@app.on_event("startup")
def _startup() -> None:
    boot()


def actor(req: Request) -> str:
    return req.headers.get("x-authentik-username") or "?"


def guard_write(req: Request) -> None:
    if req.headers.get("x-dgo-office") and not REMOTE_CONTROL:
        raise HTTPException(403, {"error": "remote-write", "message": "לשכה מקושרת יכולה לראות את האבטחה כאן ולא לשנות אותה. השינוי נעשה במסך של הלשכה הזאת."})


def window(hours: float) -> float:
    return time.time() - max(0.1, min(float(hours), 24 * 120)) * 3600


#: WHY a sign-in failed, in the words a person reads — said by the line itself (`how`): sshd names the
#: reason it refused (an unknown name, the method it tried, a disconnect before authentication) and the
#: identity provider names the `auth_method`. A failed sign-in that shows only «נכשלה» is not itemized
#: (DGO-1597), so every row carries one of these beside its source.
_REASON = {
    "invalid-user": "משתמש לא קיים",
    "password": "סיסמה שגויה",
    "publickey": "מפתח לא מתאים",
    "keyboard-interactive": "אימות אינטראקטיבי",
    "keyboard": "אימות אינטראקטיבי",
    "hostbased": "אימות מהמארח",
    "gssapi-with-mic": "אימות GSSAPI",
    "preauth": "ניתוק לפני אימות",
    "authenticating": "ניתוק לפני אימות",
    "invalid": "משתמש לא קיים",
    "banner": "באנר לא תקין",
    "protocol": "פרוטוקול לא נתמך",
    "suspicious_request": "בקשה חשודה",
    "none": "בלי שיטה",
}
#: forward-auth's own words (`_FA_EVENTS`): the account was refused, or the sign-in never got its data.
_REASON_PLAIN = {"blocked": "המשתמש חסום", "setup": "ההתחברות לא הוגדרה"}


def reason(src: str, how: str, verdict: str = "fail") -> str:
    """Why it ended as it did — the source is the row's own `src` (`sso`, `ssh`), this is the reason.

    Asked of `how`, which is not one vocabulary: sshd writes `invalid-user` or the method it tried, and the
    identity provider writes its own (`default-authentication-password`, forward-auth's `blocked`/`setup`).
    So the exact word is tried first and then the WORDS INSIDE it — a stage name still says `password`, and
    a reason nobody listed is shown as written rather than replaced by a guess (the second reader's point).
    """
    key = (how or "").lower()
    word = _REASON.get(key)
    if not word:
        word = next((v for k, v in _REASON.items() if k and k in key and len(k) > 3), "")
    if not word and key in _REASON_PLAIN:
        word = _REASON_PLAIN[key]
    if verdict == "ok":
        return word or (how or "כניסה")
    return word or (how or "כניסה שנכשלה")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-store"})


@app.get("/api/summary")
def summary(hours: float = 24):
    since = window(hours)
    day0 = day_of(since)
    k = store.one("SELECT COUNT(DISTINCT d.ip) addrs, SUM(d.n) requests, SUM(d.fails) fails, "
                  # an internal address has no country (cc ''): it is not «one more country»
                  "COUNT(DISTINCT NULLIF(a.cc,'')) countries FROM hit_day d LEFT JOIN addr a ON a.ip=d.ip "
                  "WHERE d.day>=? AND d.last>=?",
                  (day0, since)) or {}
    kinds = {r["kind"]: r["n"] for r in store.q("SELECT kind, SUM(n) n FROM hit_day WHERE day>=? AND last>=? GROUP BY kind", (day0, since))}
    out = store.one("SELECT COUNT(DISTINCT dst) dests, SUM(n) conns FROM flow WHERE dir='out' AND last>=?", (since,)) or {}
    sig = {r["verdict"]: r["n"] for r in store.q("SELECT verdict, COUNT(*) n FROM signin WHERE ts>=? GROUP BY verdict", (since,))}
    bans = store.active_bans()
    top_c = store.q("SELECT a.cc, COUNT(DISTINCT d.ip) addrs, SUM(d.n) n FROM hit_day d JOIN addr a ON a.ip=d.ip "
                    "WHERE d.day>=? AND d.last>=? AND a.cc!='' GROUP BY a.cc ORDER BY n DESC LIMIT 8", (day0, since))
    top_a = store.q("SELECT app, kind, office, COUNT(DISTINCT ip) addrs, SUM(n) n FROM hit_day WHERE day>=? AND last>=? "
                    "GROUP BY app, kind, office ORDER BY n DESC LIMIT 10", (day0, since))
    for r in top_a:
        r["title"] = routers.title(r["app"], r["office"]) if r["app"] else ""
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    kernel = kernel_applied()
    try:
        undeclared = undeclared_count(hours)
    except Exception:                                                   # noqa: BLE001 — a count never takes the summary down
        undeclared = None
    return {"office": OFFICE, "at": time.time(), "hours": hours, "mode": mode(),
            "kpi": {"requests": k.get("requests") or 0, "addrs": k.get("addrs") or 0, "countries": k.get("countries") or 0,
                    "fails": k.get("fails") or 0, "kinds": kinds, "out_dests": out.get("dests") or 0, "out_conns": out.get("conns") or 0,
                    "out_undeclared": undeclared,
                    "signin_ok": sig.get("ok", 0), "signin_fail": sig.get("fail", 0),
                    "bans": sum(1 for b in bans if b["mode"] == "enforce"), "would_ban": sum(1 for b in bans if b["mode"] != "enforce"),
                    "watching": len(jails.watching(time.time()))},
            "top": {"countries": top_c, "apps": top_a},
            "health": {"edge": TAILS["edge"].health if "edge" in TAILS else {"ok": None, "error": "no edge container declared"},
                       "auth": TAILS["auth"].health if "auth" in TAILS else {"ok": None, "error": "no sign-in container declared"},
                       **({"auth_lan": TAILS["auth-lan"].health} if "auth-lan" in TAILS else {}),
                       "kernel": {"ok": None if not kernel else not kernel["stale"], "at": kernel.get("at"), "error": kernel.get("error") or ""},
                       "sensor": HEALTH["sensor"], "sensor_parts": (facts.get("health") or {}),
                       "geo": geo.status, "door": HEALTH["door"], "notify": HEALTH["notify"],
                       "egress": {"ok": EGRESS is not None, "error": EGRESS_ERROR}},
            "host": {"hostname": facts.get("hostname") or "", "kernel": facts.get("kernel") or ""}}


def _state(ip: str, banned: dict) -> str:
    b = banned.get(ip)
    if b:
        return "banned" if b["mode"] == "enforce" else "would"
    why = trust.why(ip)
    return {"signed-in": "trusted", "allowed": "allowed", "herd": "herd", "own": "own"}.get(why, "seen")


#: THE DOCKER DOOR, TESTED FROM WHERE AN APP STANDS (DGO-1647, DGO-1652). The edge reads the engine through
#: docker-socket-proxy. Until 2026-11-09 that door sat on traefik-network, where every app is, and it handed
#: any app every container's environment and files. Now it sits on an internal network only the edge
#: shares. This app is on traefik-network, the apps' network, and from there it asks:
#:   - a name that does not resolve, or a refusal, means no app can reach the door: «closed»;
#:   - if the door answers, its own inspect carrying an `Env` means «open»;
#:   - so does a 200 for one harmless file (`/etc/hostname`).
#: It reads no other container's secret, and it asks at most every ten minutes.
PROXY_URL = os.environ.get("SECURITY_DOCKER_PROXY", "http://docker-socket-proxy:2375").rstrip("/")
_PROXY = {"at": 0.0, "state": None}


def own_container_id() -> str:
    """This container's id, read from the engine's own bind mount of /etc/hostname in /proc/self/mountinfo.
    The hostname is NOT the id: compose sets `hostname: security`, and inspecting «security» answered 404,
    so the check never ran (the second reader, DGO-1646). Falls back to the compose container name."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as fh:
            m = re.search(r"/containers/([0-9a-f]{64})/hostname", fh.read())
        if m:
            return m.group(1)
    except OSError:
        pass
    return "security-" + (os.environ.get("DEPLOYMENT_NAME") or OFFICE)


def proxy_check() -> str | None:
    if time.time() - _PROXY["at"] < 600:
        return _PROXY["state"]
    me = own_container_id()
    state = None
    try:
        with urllib.request.urlopen(f"{PROXY_URL}/v1.24/containers/{me}/json", timeout=5) as r:  # noqa: S310
            doc = json.loads(r.read() or b"{}")
        state = "open" if (doc.get("Config") or {}).get("Env") else "closed"
        if state == "closed":
            req = urllib.request.Request(f"{PROXY_URL}/v1.24/containers/{me}/archive?path=/etc/hostname", method="HEAD")
            try:
                with urllib.request.urlopen(req, timeout=5):                           # noqa: S310
                    state = "open"
            except urllib.error.HTTPError:
                pass                                                                    # 403: the door refused
    except urllib.error.URLError as e:
        # The door does not answer an app at all: its name does not resolve, or it refuses the connection.
        # Since DGO-1652 it lives on a network only the edge shares, and that is the best state there is.
        reason = getattr(e, "reason", None)
        state = "closed" if isinstance(reason, (socket.gaierror, ConnectionRefusedError)) else None
    except (OSError, ValueError):
        state = None                                                                    # it blinked
    _PROXY.update(at=time.time(), state=state)
    return state


@app.get("/api/verdict")
def verdict_view(hours: float = 24):
    """The screen's first answer (verdict.py): who the traffic is, whether anything got in, what the
    internet tried, who signed in, and every door into the machine."""
    hours = max(0.1, min(float(hours), 24 * 120))
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    would = sum(1 for b in store.active_bans() if b["mode"] != "enforce")
    out = verdict.compute(store, trust.why, facts, hours, mode=mode(), would_ban=would, proxy=proxy_check())
    out["mode"] = mode()
    return out


@app.get("/api/inbound")
def inbound(hours: float = 24, kind: str = "", q: str = "", limit: int = 1000):
    since = window(hours)
    args = [day_of(since), since]
    where = "d.day>=? AND d.last>=?"
    if kind:
        where += " AND d.kind=?"
        args.append(kind)
    rows = store.q(f"SELECT d.ip, SUM(d.n) n, SUM(d.fails) fails, MIN(d.first) first, MAX(d.last) last, "
                   f"GROUP_CONCAT(DISTINCT d.kind) kinds, GROUP_CONCAT(DISTINCT d.app || '|' || d.office) apps, "
                   f"a.cc, a.city, a.org, a.asn, a.users FROM hit_day d LEFT JOIN addr a ON a.ip=d.ip WHERE {where} "
                   f"GROUP BY d.ip ORDER BY n DESC LIMIT ?", (*args, max(1, min(limit, 5000))))
    banned = {b["ip"]: b for b in store.active_bans()}
    out = []
    ql = q.lower().strip()
    for r in rows:
        apps = []
        for pair in (r.pop("apps") or "").split(","):
            app_id, _, office = pair.partition("|")
            if app_id:
                apps.append({"app": app_id, "office": office, "title": routers.title(app_id, office)})
        r["apps"] = apps
        r["kinds"] = sorted(set((r.get("kinds") or "").split(",")) - {""})
        r["users"] = json.loads(r.get("users") or "[]")
        r["state"] = _state(r["ip"], banned)
        r["local"] = trust.label(r["ip"])
        if ql and ql not in json.dumps(r, ensure_ascii=False).lower():
            continue
        out.append(r)
    return {"hours": hours, "rows": out}


@app.get("/api/inbound/{ip}")
def inbound_one(ip: str):
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise HTTPException(400, {"error": "ip", "message": "כתובת לא תקינה"})
    addr = store.one("SELECT * FROM addr WHERE ip=?", (ip,)) or {"ip": ip}
    addr["users"] = json.loads(addr.get("users") or "[]")
    addr["local"] = trust.label(ip)
    hits = store.q("SELECT ts, kind, app, office, host, method, path, status, bytes, ms, ua, user, src FROM hit WHERE ip=? "
                   "ORDER BY ts DESC LIMIT 300", (ip,))
    for h in hits:
        h["title"] = routers.title(h["app"], h["office"]) if h["app"] else ""
    days = store.q("SELECT day, app, kind, office, n, fails FROM hit_day WHERE ip=? ORDER BY day DESC LIMIT 200", (ip,))
    signins = store.q("SELECT ts, src, verdict, user, how, fp FROM signin WHERE ip=? ORDER BY ts DESC LIMIT 100", (ip,))
    for s in signins:
        s["reason"] = reason(s.get("src") or "", s.get("how") or "", s.get("verdict") or "")
    flows = store.q("SELECT day, dir, src, dst, port, proto, n, last FROM flow WHERE src=? OR dst=? ORDER BY last DESC LIMIT 100", (ip, ip))
    ban = store.one("SELECT * FROM ban WHERE ip=?", (ip,))
    log = store.q("SELECT * FROM ban_log WHERE ip=? ORDER BY ts DESC LIMIT 50", (ip,))
    return {"addr": addr, "trust": trust.why(ip), "ban": ban, "ban_log": log, "hits": hits, "days": days,
            "signins": signins, "flows": flows,
            # WHAT THE PAGE HOLDS, beside what it shows: every list above is capped, and a reader must
            # not take the cap for the truth (DGO-1597 — eight addresses read that way on Exampleu).
            "totals": store.detail_totals(ip),
            "capped": {"hits": 300, "days": 200, "signins": 100, "flows": 100, "ban_log": 50}}


# WHO HELD AN ADDRESS, for the last quarter of an hour. A connection is reported when it ENDS, and a
# short-lived container (a `docker run --rm`, a build step, a one-off job) is often gone by then: its
# calls showed as a bare address — or, worse, under whichever app had that address before it. So the
# engine's map is read every five seconds and kept; a container with no compose name is named by its
# image, which is what says what it was.
_RECENT: dict = {}
_RECENT_LOCK = threading.Lock()


def remember_addrs() -> dict:
    try:
        cs = docker.containers()
    except DockerError:
        return {}
    now = time.time()
    addrs = container_addresses(cs)
    images = {}
    for c in cs:
        labels = c.get("Labels") or {}
        if not labels.get("com.docker.compose.service"):
            image = (c.get("Image") or "").split("@")[0].rsplit("/", 1)[-1].split(":")[0]
            for net in ((c.get("NetworkSettings") or {}).get("Networks") or {}).values():
                if net.get("IPAddress") and image:
                    # `image:` says it is no app of the office: egress judges it as @unnamed, and an image that
                    # happens to share a service's name never inherits that service's rules (DGO-1561)
                    images[net["IPAddress"]] = "image:" + image
    with _RECENT_LOCK:
        for ip, a in addrs.items():
            _RECENT[ip] = (images.get(ip) or a["name"], now)
        for ip in [k for k, v in _RECENT.items() if now - v[1] > 900]:
            _RECENT.pop(ip, None)
    return addrs


def _who(ips) -> dict:
    """container address → app (the compose service, or the image of a one-off), from the engine and the
    last quarter hour of it; the machine itself → host."""
    remember_addrs()
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    own = {a.split("/")[0] for it in (facts.get("interfaces") or []) for a in (it.get("addrs") or [])}
    out = {}
    with _RECENT_LOCK:
        recent = dict(_RECENT)
    for ip in ips:
        if ip in recent:
            out[ip] = recent[ip][0]
        elif ip in own:
            out[ip] = "@host"
        else:
            out[ip] = ip
    return out


@app.get("/api/outbound")
def outbound(hours: float = 24, q: str = "", limit: int = 1000):
    since = window(hours)
    rows = store.q("SELECT dst, SUM(n) n, SUM(bytes_out) bytes_out, SUM(bytes_in) bytes_in, MIN(first) first, MAX(last) last, "
                   "GROUP_CONCAT(DISTINCT src) srcs, GROUP_CONCAT(DISTINCT port || '/' || proto) ports, "
                   "GROUP_CONCAT(DISTINCT src || '|' || COALESCE(who, '')) pairs "
                   "FROM flow WHERE dir='out' AND last>=? GROUP BY dst ORDER BY n DESC LIMIT ?", (since, max(1, min(limit, 5000))))
    names = store.names_for([r["dst"] for r in rows])
    dns_names = store.names_for([r["dst"] for r in rows], via=("dns",), since=since)
    srcs = set()
    for r in rows:
        r["srcs"] = sorted(set((r.get("srcs") or "").split(",")) - {""})
        srcs.update(r["srcs"])
    who_now = _who(srcs)
    # the app named when the flow was ingested wins; a row from before that column is named now
    for r in rows:
        named = set()
        for pair in (r.pop("pairs") or "").split(","):
            src, _, w = pair.partition("|")
            if src:
                named.add(w or who_now.get(src, src))
        r["_apps"] = named
    who = {}
    geo_rows = {}
    ips = [r["dst"] for r in rows]
    for i in range(0, len(ips), 400):
        chunk = ips[i:i + 400]
        for g in store.q(f"SELECT ip, cc, city, org, asn, lat, lon FROM addr WHERE ip IN ({','.join('?' * len(chunk))})", chunk):
            geo_rows[g["ip"]] = g
    blocked = {r["value"] for r in store.rules("block")}
    # the VOLUME, from the sensor's kernel counters (per address and day): what conntrack alone cannot say
    vols = store.vol_for(ips, day_of(since))
    ql = q.lower().strip()
    out = []
    for r in rows:
        v = vols.get(r["dst"])
        if v:
            r["bytes_out"], r["bytes_in"] = v["bout"], v["bin"]
        r["names"] = (names.get(r["dst"]) or [])[:4]
        r["apps"] = sorted(r.pop("_apps", None) or {who.get(s, s) for s in r["srcs"]})
        r["ports"] = sorted(set((r.get("ports") or "").split(",")) - {""})
        g = geo_rows.get(r["dst"]) or {}
        r.update({"cc": g.get("cc") or "", "city": g.get("city") or "", "org": g.get("org") or "", "asn": g.get("asn")})
        r["local"] = trust.label(r["dst"])
        r["state"] = "blocked" if r["dst"] in blocked else "seen"
        # judged by the names the office's resolver answered INSIDE THE WINDOW — never a TLS server name (the
        # client's choice) or a PTR (the address owner's), which could declare a leak by naming it (the second reader)
        if EGRESS is None:
            r["declared"], r["declared_by"] = None, "egress: " + EGRESS_ERROR
        else:
            r["declared"], r["declared_by"] = EGRESS.judge(r["apps"], dns_names.get(r["dst"]) or [], r["dst"], r["ports"], r["local"])
        if ql and ql not in json.dumps(r, ensure_ascii=False).lower():
            continue
        out.append(r)
    inbound_flows = store.q("SELECT dst port_owner, port, proto, COUNT(DISTINCT src) addrs, SUM(n) n, MAX(last) last FROM flow "
                            "WHERE dir='in' AND last>=? GROUP BY port, proto ORDER BY n DESC LIMIT 50", (since,))
    return {"hours": hours, "rows": out, "inbound_ports": inbound_flows}


@app.get("/api/egress")
def egress_view(hours: float = 24):
    """The declaration and what it did not cover: every outbound destination no rule of its app declares."""
    if EGRESS is None:
        return {"hours": hours, "error": EGRESS_ERROR, "rules": {}, "declared": 0, "undeclared": []}
    rows = outbound(hours=hours, limit=5000)["rows"]
    return {"hours": hours, "rules": EGRESS.rules, "declared": sum(1 for r in rows if r.get("declared")),
            "undeclared": [r for r in rows if r.get("declared") is False]}


_UNDECLARED: dict = {}


def undeclared_count(hours: float) -> int | None:
    """How many destinations some app went to undeclared — every one, not the busiest 2000 (a one-off leak is the
    rarest row), from what ingest recorded (no engine call: the overview must not wait on a stalled engine);
    a minute's cache, since the overview asks every minute and every linked office asks too."""
    if EGRESS is None:
        return None
    now = time.time()
    hit = _UNDECLARED.get(hours)
    if hit and now - hit[0] < 60:
        return hit[1]
    since = window(hours)
    rows = store.q("SELECT dst, GROUP_CONCAT(DISTINCT COALESCE(NULLIF(who, ''), src)) apps, "
                   "GROUP_CONCAT(DISTINCT port || '/' || proto) ports FROM flow WHERE dir='out' AND last>=? GROUP BY dst",
                   (since,))
    names = store.names_for([r["dst"] for r in rows], via=("dns",), since=since)
    n = 0
    for r in rows:
        apps = sorted(set((r.get("apps") or "").split(",")) - {""})
        ports = sorted(set((r.get("ports") or "").split(",")) - {""})
        if not EGRESS.judge(apps, names.get(r["dst"]) or [], r["dst"], ports, trust.label(r["dst"]))[0]:
            n += 1
    _UNDECLARED[hours] = (now, n)
    return n


@app.get("/api/outbound/{ip}")
def outbound_one(ip: str):
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise HTTPException(400, {"error": "ip", "message": "כתובת לא תקינה"})
    flows = store.q("SELECT day, src, port, proto, n, bytes_out, bytes_in, first, last, who FROM flow WHERE dir='out' AND dst=? "
                    "ORDER BY last DESC LIMIT 300", (ip,))
    who = _who({f["src"] for f in flows if not f.get("who")})
    for f in flows:
        f["app"] = f.pop("who", None) or who.get(f["src"], f["src"])
    names = store.q("SELECT name, via, first, last, n FROM name WHERE ip=? ORDER BY n DESC LIMIT 20", (ip,))
    addr = store.one("SELECT * FROM addr WHERE ip=?", (ip,)) or {"ip": ip}
    blocked = store.one("SELECT * FROM rule WHERE kind='block' AND value=?", (ip,))
    return {"addr": addr, "names": names, "flows": flows, "blocked": blocked}


@app.get("/api/place")
def place_of(ip: str = ""):
    """The country of ONE address, for an app that must count where its visitors came from without ever keeping the
    address (apps/sites, the owner's msg 3412: «מאיפה המבקרים הייחודיים כמה מישראל וכמה משאר המדינות»). The same
    reading as this app's own `cc_of`, and nothing is stored: an address asked about here leaves no row."""
    addr = (ip or "").strip()
    if not addr:
        return {"ip": "", "cc": ""}
    cc = cc_of(addr)
    return {"ip": addr, "cc": cc}


@app.get("/api/map")
def map_points(hours: float = 24):
    since = window(hours)
    day0 = day_of(since)
    banned = {b["ip"]: b for b in store.active_bans()}
    inbound_rows = store.q("SELECT d.ip, SUM(d.n) n, SUM(d.fails) fails, GROUP_CONCAT(DISTINCT d.kind) kinds, a.cc, a.city, a.lat, a.lon "
                           "FROM hit_day d JOIN addr a ON a.ip=d.ip WHERE d.day>=? AND d.last>=? AND a.lat IS NOT NULL "
                           "GROUP BY d.ip", (day0, since))
    pins: dict = {}
    for r in inbound_rows:
        key = ("in", round(r["lat"], 1), round(r["lon"], 1))
        p = pins.setdefault(key, {"dir": "in", "lat": r["lat"], "lon": r["lon"], "cc": r["cc"], "city": r["city"], "n": 0, "fails": 0,
                                  "ips": 0, "banned": 0, "private": 0, "public": 0})
        p["n"] += r["n"] or 0
        p["fails"] += r["fails"] or 0
        p["ips"] += 1
        kinds = r.get("kinds") or ""
        p["private"] += 1 if ("private" in kinds or "remote" in kinds or "auth" in kinds) else 0
        p["public"] += 1 if ("public" in kinds or "none" in kinds or "door" in kinds) else 0
        p["banned"] += 1 if r["ip"] in banned else 0
    out_rows = store.q("SELECT f.dst, SUM(f.n) n, a.cc, a.city, a.lat, a.lon FROM flow f JOIN addr a ON a.ip=f.dst "
                       "WHERE f.dir='out' AND f.last>=? AND a.lat IS NOT NULL GROUP BY f.dst", (since,))
    names = store.names_for([r["dst"] for r in out_rows])
    for r in out_rows:
        key = ("out", round(r["lat"], 1), round(r["lon"], 1))
        p = pins.setdefault(key, {"dir": "out", "lat": r["lat"], "lon": r["lon"], "cc": r["cc"], "city": r["city"], "n": 0, "ips": 0, "names": []})
        p["n"] += r["n"] or 0
        p["ips"] += 1
        for nm in (names.get(r["dst"]) or [])[:1]:
            if len(p["names"]) < 6:
                p["names"].append(nm)
    return {"hours": hours, "office": OFFICE, "me": whereami(), "pins": sorted(pins.values(), key=lambda p: -p["n"])[:1500],
            "attribution": "IP geolocation by DB-IP (db-ip.com), CC BY 4.0"}


def whereami() -> dict | None:
    """The office on its own map: its public address (an interface that has one, else what STUN said),
    placed by the same database as everyone else."""
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    pub = facts.get("public_ip") or ""
    if not pub:
        for it in facts.get("interfaces") or []:
            for a in it.get("addrs") or []:
                if np.is_public(a.split("/")[0]):
                    pub = a.split("/")[0]
                    break
    if not pub:
        return None
    g = geo.lookup(pub) or {}
    if g.get("lat") is None:
        return {"ip": pub, "lat": None, "lon": None, "cc": g.get("cc") or "", "city": ""}
    return {"ip": pub, "lat": g["lat"], "lon": g["lon"], "cc": g.get("cc") or "", "city": g.get("city") or "", "org": g.get("org") or ""}


@app.get("/api/signins")
def signins(hours: float = 168, limit: int = 500):
    since = window(hours)
    rows = store.q("SELECT s.ts, s.ip, s.src, s.verdict, s.user, s.how, s.fp, a.cc, a.city, a.org FROM signin s "
                   "LEFT JOIN addr a ON a.ip=s.ip WHERE s.ts>=? ORDER BY s.ts DESC LIMIT ?", (since, max(1, min(limit, 5000))))
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    keys = {k["fp"]: k for k in (facts.get("ssh_keys") or [])}
    for r in rows:
        k = keys.get(r.get("fp") or "")
        r["key_label"] = (k or {}).get("comment") or ""
        r["reason"] = reason(r.get("src") or "", r.get("how") or "", r.get("verdict") or "")
    by_key = store.q("SELECT fp, COUNT(*) n, COUNT(DISTINCT ip) addrs, MAX(ts) last FROM signin WHERE src='ssh' AND verdict='ok' "
                     "AND ts>=? GROUP BY fp ORDER BY n DESC", (since,))
    for r in by_key:
        k = keys.get(r["fp"] or "")
        r["label"] = (k or {}).get("comment") or ""
        r["type"] = (k or {}).get("type") or ""
        r["authorized"] = bool(k)
    # EVERY SOURCE, and EVERY FAILURE — never a sample (DGO-1597). `keys` above is grouped by the key a
    # sign-in used, which is not a source: five keys read as «five sources» while fifteen addresses had
    # connected. `sources` is per address; `failed` is one row per failed attempt, each with its source
    # (`src`) and its reason (`reason`), and `totals` says how many there were whatever `limit` showed.
    failed = store.failed_signins(since)
    for f in failed["rows"]:
        f["reason"] = reason(f.get("src") or "", f.get("how") or "", "fail")
    sources = store.ssh_sources(since)
    return {"hours": hours, "rows": rows, "keys": by_key, "authorized": list(keys.values()),
            "sources": sources["rows"], "failed": failed["rows"],
            "totals": {"rows": store.one("SELECT COUNT(*) n FROM signin WHERE ts>=?", (since,))["n"],
                       "failed": failed["total"], "sources": sources["total"],
                       "ssh_lines": store.one("SELECT COUNT(*) n FROM signin WHERE src='ssh' AND ts>=?", (since,))["n"]},
            # what each list is capped at, beside the numbers above: a cap is never a total (DGO-1597)
            "capped": {"rows": max(1, min(limit, 5000)), "failed": failed["limit"], "sources": sources["limit"]}}


@app.get("/api/links")
def links(hours: float = 24):
    since = window(hours)
    served = store.q("SELECT office, app, user, COUNT(*) n, SUM(CASE WHEN status>=400 THEN 1 ELSE 0 END) fails, MAX(ts) last, "
                     "SUM(bytes) bytes FROM hit WHERE src='door' AND ts>=? GROUP BY office, app, user ORDER BY n DESC", (since,))
    for r in served:
        r["title"] = routers.title(r["app"])
    used = store.q("SELECT office, app, COUNT(*) n, COUNT(DISTINCT ip) addrs, SUM(fails) fails, MAX(last) last FROM "
                   "(SELECT office, app, ip, n, fails, last FROM hit_day WHERE kind='remote' AND day>=? AND last>=?) GROUP BY office, app "
                   "ORDER BY n DESC", (day_of(since), since))
    for r in used:
        r["title"] = routers.title(r["app"], r["office"])
    recent = store.q("SELECT ts, office, app, user, method, path, status, ms, bytes FROM hit WHERE src='door' AND ts>=? "
                     "ORDER BY ts DESC LIMIT 300", (since,))
    for r in recent:
        r["title"] = routers.title(r["app"])
    return {"hours": hours, "served": served, "used": used, "recent": recent, "door": HEALTH["door"],
            "offices": {o: v["label"] for o, v in herd.offices().items()}}


@app.get("/api/bans")
def bans():
    now = time.time()
    active = store.active_bans()
    watching = jails.watching(now)
    for w in watching:
        w["trust"] = trust.why(w["ip"])
    hist = store.q("SELECT l.*, a.cc, a.org FROM ban_log l LEFT JOIN addr a ON a.ip=l.ip ORDER BY l.ts DESC LIMIT 300")
    applied = kernel_applied()
    return {"mode": mode(), "active": active, "watching": watching, "history": hist, "applied": applied,
            "jails": {k: {**v, "enabled": jails.enabled.get(k, True)} for k, v in jails.rules.items()},
            "learning_until": store.get("learning_until", 0)}


@app.post("/api/bans")
async def ban_add(req: Request):
    guard_write(req)
    body = await req.json()
    ip = str(body.get("ip") or "").strip()
    try:
        ip = str(ipaddress.ip_address(ip))
    except ValueError:
        raise HTTPException(400, {"error": "ip", "message": "כתובת לא תקינה"})
    why = trust.why(ip)
    if why in ("private", "own"):
        raise HTTPException(409, {"error": "trusted", "message": "זו כתובת של הלשכה עצמה או של הרשת הפרטית — לא חוסמים אותה."})
    minutes = int(body.get("minutes") or 0)
    reason = str(body.get("reason") or "חסימה ידנית")[:200]
    b = store.ban(ip, "manual", reason, minutes * 60, "enforce" if mode() == "enforce" else mode(), actor(req))
    store.event("ban", "warn", f"נחסם ידנית: {ip}", reason, ip, "manual")
    write_desired()
    return {"ok": True, "ban": b, "trust_note": why}


@app.delete("/api/bans/{ip}")
def ban_drop(ip: str, req: Request):
    guard_write(req)
    ok = store.unban(ip, actor(req), "ידני")
    if ok:
        store.event("unban", "info", f"החסימה של {ip} הוסרה", f"על ידי {actor(req)}", ip)
    write_desired()
    return {"ok": ok}


@app.get("/api/rules")
def rules():
    return {"allow": store.rules("allow"), "block": store.rules("block")}


@app.post("/api/rules")
async def rule_add(req: Request):
    guard_write(req)
    body = await req.json()
    kind = body.get("kind")
    value = str(body.get("value") or "").strip()
    if kind not in ("allow", "block"):
        raise HTTPException(400, {"error": "kind", "message": "סוג כלל לא מוכר"})
    try:
        value = str(ipaddress.ip_network(value, strict=False)) if kind == "allow" else str(ipaddress.ip_address(value))
    except ValueError:
        raise HTTPException(400, {"error": "value", "message": "כתובת או טווח לא תקינים"})
    if kind == "block" and not np.is_public(value):
        raise HTTPException(409, {"error": "private", "message": "חוסמים יציאה רק ליעד ציבורי."})
    try:
        minutes = int(body.get("minutes") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, {"error": "minutes", "message": "התוקף הוא מספר דקות"})
    until = time.time() + minutes * 60 if minutes else 0
    with RULES_LOCK:
        old = next((r for r in store.rules(kind) if r["value"] == value), None) if kind == "allow" else None
        if old is not None and (not old.get("until") or (until and float(old["until"]) > until)):
            until = float(old.get("until") or 0)      # an approval is never shortened by approving it again (access_add)
        store.set_rule(kind, value, str(body.get("note") or "")[:200], until, actor(req))
        store.event("rule", "info", f"{'הותרה' if kind == 'allow' else 'נחסמה יציאה ל'} {value}", str(body.get("note") or ""), value)
        if kind == "allow":
            try:
                store.unban(value, actor(req), "הותרה")
            except Exception:                                              # noqa: BLE001
                pass
    trust.refresh()
    write_desired()
    return {"ok": True}


@app.delete("/api/rules/{kind}/{value:path}")
def rule_drop(kind: str, value: str, req: Request):
    guard_write(req)
    with RULES_LOCK:
        if kind == "allow" and store.get("access_mode") == "enforce":
            # the screen never takes away the address it is used from while the gate enforces (v040-119): removed,
            # the person pressing would meet the card at their next sign-in, with no second approved record to come
            # back by. What still covers them must last at least as long as what is removed (reader 9).
            me = _caller(req)
            gone = next((r for r in store.rules("allow") if r["value"] == value), None)
            # only a rule that covers the caller can lock them out (reader 10: removing someone else's refused)
            if gone is not None and not np.not_on_the_internet(me) and _on_list(me, [gone["value"]]) \
                    and _on_access_list(me) \
                    and not _on_list(me, _cover_nets(without=value, lasting=float(gone.get("until") or 0))):
                raise HTTPException(409, {"error": "self", "message": "זו הכתובת שממנה אתה עובד עכשיו, והשער אוכף — "
                                          "הסרה הייתה נועלת אותך בחוץ. כדי להסיר אותה, החזר קודם את השער לצפייה."})
        ok = store.drop_rule(kind, value)
    # outside the lock: the refresh asks the link app and docker (seconds), and an async handler waiting on the
    # lock would hold every request of the app meanwhile (reader 9)
    trust.refresh()
    write_desired()
    return {"ok": ok}


@app.get("/api/settings")
def settings():
    return {"mode": mode(), "remote_control": REMOTE_CONTROL, "office": OFFICE, "geo": geo.status,
            "learning_until": store.get("learning_until", 0)}


@app.put("/api/settings")
async def settings_put(req: Request):
    guard_write(req)
    body = await req.json()
    m = body.get("mode")
    if m not in ("observe", "enforce"):
        raise HTTPException(400, {"error": "mode", "message": "מצב לא מוכר"})
    prev = mode()
    store.put("mode", m)
    if prev != m:
        # the bans that were only recorded become real (or the real ones stand down) at the next write
        with store.lock:
            store.db.execute("UPDATE ban SET mode=? WHERE active=1", (m,))
            store.db.commit()
        store.event("mode", "warn" if m == "enforce" else "info",
                    "האבטחה עברה לאכיפה" if m == "enforce" else "האבטחה עברה לצפייה", f"על ידי {actor(req)}")
    write_desired()
    return {"ok": True, "mode": m}


@app.get("/api/closed")
def closed_get():
    """The closed posture (the kernel fence, harvested from Exampleu's office): on, its dead-man, how many
    addresses pass and which, what the sensor applied, and the countries let in. `lapsed`: confirmed
    closed, but nobody could pass it any more, so the fence is down (closed_wish). The fence holds
    only for visitors who reach THIS machine's own edge: one who comes through another office's
    published door arrives as a private address and passes (that is v040-106's gate in forward-auth)."""
    c = store.get("closed", {}) or {}
    wish, kernel = closed_wish(time.time()), kernel_applied()
    return {"on": bool(c.get("on")), "now": closed_now(), "until": c.get("until") or 0, "lapsed": bool(wish.get("lapsed")),
            "allowed": len(wish.get("allow") or []), "allow": wish.get("allow") or [],
            **closed_open_ports(), "port80": dict(_PORT80),
            "applied": kernel.get("closed"),       # it holds even while it stands still: `kernel` says which
            "kernel": {k: kernel.get(k) for k in ("at", "closed", "stale", "gone", "error")},
            "countries": {"codes": CLOSED_COUNTRIES, "nets": len(COUNTRY_NETS["nets"]), "at": COUNTRY_NETS["at"]}}


@app.put("/api/closed")
async def closed_put(req: Request):
    """{"on": true, "minutes": 10} closes the office to strangers for 10 minutes unless confirmed;
    {"on": true, "confirm": true} keeps it closed (until nobody could pass it: closed_wish); {"on": false}
    opens it again."""
    guard_write(req)
    body = await req.json()
    trust.refresh()
    if not body.get("on"):
        store.put("closed", {"on": False})
        store.event("closed", "info", "הלשכה נפתחה מחדש", f"על ידי {actor(req)}")
    elif body.get("confirm"):
        # Kept closed only with a way back in for an address that changes (a phone, a café): a working control
        # group to approve it, or a country let through — else the owner's next address is dropped before it
        # could ever sign in (the second reader of v040-102). And never from an address the fence would drop.
        if not _passes_fence(_caller(req)):
            raise HTTPException(409, {"error": "self", "message": "הכתובת שממנה אתה עובד עכשיו לא ברשימה — "
                                      "סגירה הייתה נועלת אותך בחוץ."})
        if not (BOT.ready() or COUNTRY_NETS["nets"] or body.get("no_way_back")):
            raise HTTPException(409, {"error": "no-way-back", "message": "אין דרך לאשר כתובת חדשה מבחוץ: לא מחוברת "
                                      "קבוצת שליטה בטלגרם ואין מדינה פתוחה. חברו קבוצה (dgo security telegram pair) "
                                      "או שלחו no_way_back: true אם זה מכוון."})
        store.put("closed", {"on": True, "until": 0})
        store.event("closed", "warn", "הלשכה סגורה לזרים: כתובת שאינה ברשימה לא מקבלת שום תגובה",
                    f"אושר על ידי {actor(req)}" + ("" if port80_open() else
                                                   "; פורט 80 סגור — תעודות HTTPS לא יתחדשו בזמן שהלשכה סגורה"))
    else:
        minutes = max(1, min(60, int(body.get("minutes") or 10)))
        store.put("closed", {"on": True, "until": time.time() + minutes * 60})
        store.event("closed", "warn", f"הלשכה נסגרת לזרים לבדיקה של {minutes} דקות", f"על ידי {actor(req)}; בלי אישור היא נפתחת שוב לבד")
    write_desired()
    return closed_get()


@app.get("/api/access")
def access_get():
    """The access list the address gate reads (access.py, v040-105): the mode, the addresses allowed by hand
    (who, why, until when), how many come from sign-ins, linked offices and this machine, the countries,
    whether the file was written, since when devices are approved (forward-auth's device cookie, v040-107),
    and what the gate said by day — refused, would refuse (observe mode), asked, and how many addresses
    (`days`, from forward-auth's own lines: v040-108/109)."""
    doc = access_now()
    rows = [{"value": r["value"], "note": r.get("note") or "", "by": r.get("by") or "", "since": r.get("since"),
             "until": r.get("until") or 0} for r in store.rules("allow")]
    days: dict = {}
    for h, c in sorted(_gate_hours().items()):
        d = days.setdefault(h[:10], {"refused": 0, "would": 0, "requests": 0})
        for k in d:
            d[k] += int(c.get(k) or 0)
    return {"mode": doc["mode"], "file": ACCESS_FILE, "health": ACCESS_HEALTH, "nets": len(doc["nets"]),
            "allowed": rows, "signed_in": len(trust.signed), "herd": sorted(trust.herd), "own": sorted(trust.own),
            "countries": {"codes": CLOSED_COUNTRIES, "nets": len(COUNTRY_NETS["nets"])},
            "devices_since": doc.get("devices_since") or 0, "days": days, "readiness": access_readiness()}


def _host_app(host: str, lang: str = "he") -> str:
    """The app a host is, as the owner knows it: its first label through the routers' titles (in the
    office's language, `lang`: the manifest's name_en where it declares one — DGO-15)."""
    label = (host or "").split(":")[0].split(".")[0]
    return routers.title(label, "", lang) or label


@app.get("/api/usage")
def usage_get(day: str = "", hours: float = 0):
    """The office's use by person and app (v040-117): from forward-auth's `use:` lines, one per calendar minute per
    person and host a signed-in request reached. `day=YYYY-MM-DD` (a day of the office's clock), or the last
    `hours` (default 24). Minutes WITH A REQUEST, not requests: a screen that polls counts while it is open."""
    import datetime as _dt
    if day:
        try:
            start = _dt.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=_tz())
        except ValueError:
            raise HTTPException(400, {"error": "day", "message": "היום הוא YYYY-MM-DD"})
        since, until = start.timestamp(), (start + _dt.timedelta(days=1)).timestamp()
    else:
        since, until = window(hours or 24), time.time()
    rows = [{**r, "app": _host_app(r["host"], office_language())} for r in store.usage(since, until)]
    people = sorted({r["user"] for r in rows})
    return {"since": since, "until": until, "people": len(people), "minutes": sum(r["minutes"] for r in rows),
            "rows": rows}


def access_readiness(now: float | None = None) -> dict:
    """Is this office ready for the gate to enforce (v040-109)? After 48 hours of observing, with no PERSON the
    gate would have refused in them — an address it said «would refuse» that then signed in (it was someone of
    the office, without a device or a session). Counted, never listed. Only the LAST 48 hours are asked, and a
    person is counted once: exampleu was «not ready, 3 people» for a week over one person's three sign-ins of one
    minute (22.12, DGO-2619). Who it was is asked of the sign-in itself; one whose row is gone counts as its own."""
    now = time.time() if now is None else now
    since = float(store.get("access_observe_since") or now)
    first = max(since, now - READY_HOURS * 3600)
    people = len({(store.one("SELECT user FROM signin WHERE ts=? AND verdict='ok'", (t,)) or {}).get("user") or t
                  for t in store.get("would_people") or [] if first <= float(t) <= now})
    # the hours watched are those the gate RAN with no gap (`since`, on_auth_line): one that was down saw nobody
    loaded = store.get("gate_loaded") or {}
    hours = max(0.0, now - max(since, float(loaded.get("since") or now))) / 3600
    # evidence that the gate RAN in observe mode through the window — forward-auth said it loaded the list (its
    # «access: mode observe» line), and the list is being written — else zero refusals mean nothing (the reader)
    ran = (loaded.get("mode") == "observe" and now - float(loaded.get("at") or 0) < GATE_HEARTBEAT
           and bool(ACCESS_HEALTH.get("ok")))
    alive = loaded.get("mode") in access.MODES and now - float(loaded.get("at") or 0) < GATE_HEARTBEAT
    return {"observing_since": since, "hours": round(hours, 1), "people_would_be_refused": people,
            "gate_seen": loaded, "gate_alive": alive, "ready": store.get("access_mode", "observe") == "observe" and ran
            and hours >= READY_HOURS and people == 0}


#: the intermediaries in front of the edge this office trusts (EDGE_TRUSTED_PROXIES, v040-113) — the same list, read
#: the same way, as forward-auth's: the screen's guards must judge the address the gate judges
TRUSTED_REFUSED: list = []      # entries the gate refuses (too wide, not an address) while the edge trusts them
TRUSTED_PROXIES = np.EDGE_TRUSTED = np.trusted_nets(os.environ.get("SECURITY_TRUSTED_PROXIES", ""), TRUSTED_REFUSED)
#: an approval that ends sooner than this is no cover for taking another away (rule_drop): it would lock the
#: person out when it ends (reader 8)
COVER_HORIZON = 3600
#: one write of the allow-list at a time: a guard's check and the change it guards are one step (reader 8: two
#: removals at once each passed the check made before the other)
RULES_LOCK = threading.Lock()


def _caller(req: Request) -> str:
    """The address the person pressing came from, as forward-auth's gate judges it: the right-most X-Forwarded-For
    hop that is not a trusted intermediary (limit.go clientIP). NOT `req.client`: uvicorn, told to trust every proxy
    (the image's --forwarded-allow-ips=*), puts the LEFT-most hop there — the one a client can write."""
    return np.client_of(req.headers.getlist("x-forwarded-for"), (req.client.host if req.client else "") or "",
                        TRUSTED_PROXIES)


def _on_access_list(addr: str) -> bool:
    """Would the address gate let this address see the sign-in page — on the list, or not on the internet?"""
    return _on_list(addr, access_now()["nets"])


def _cover_nets(without: str = "", lasting: float | None = None) -> list:
    """The gate's list as it will STAND: the `allow` rules but `without` that outlast COVER_HORIZON — and, when
    `lasting` is given, that last at least that long (0: only those with no end) — with this machine, the herd and
    the sign-ins as they are. A guard that counted an approval ending in five minutes as cover locked the person
    out five minutes later (reader 9)."""
    soon = time.time() + COVER_HORIZON

    def lasts(r) -> bool:
        u = float(r.get("until") or 0)
        if not u:
            return True
        if lasting == 0:
            return False
        return u > max(soon, lasting or 0)
    rules = [r for r in store.rules("allow") if r["value"] != without and lasts(r)]
    return access.build("enforce", trust.own, trust.herd, trust.signed, rules, COUNTRY_NETS["nets"])["nets"]


def _on_list(addr: str, nets) -> bool:
    """The gate's own judgement (forward-auth access.go judge): passes unjudged off the internet, else on the list."""
    ip = np._addr(addr)
    if ip is None:
        return False
    if np.not_on_the_internet(str(ip)):
        return True
    for n in nets:
        net = ipaddress.ip_network(n, strict=False)
        if net.version == 6 and net.network_address.ipv4_mapped is not None and net.prefixlen >= 96:
            net = ipaddress.ip_network(f"{net.network_address.ipv4_mapped}/{net.prefixlen - 96}", strict=False)
        if net.version == ip.version and ip in net:
            return True
    return False


@app.post("/api/access")
async def access_add(req: Request):
    """{"value": "203.0.113.7" | "203.0.113.0/24", "note": "…", "hours": 24} — an address allowed through
    the gate (an `allow` rule; hours 0 = until taken off). The file follows at once."""
    guard_write(req)
    body = await req.json()
    try:
        value = str(ipaddress.ip_network(str(body.get("value") or "").strip(), strict=False))
    except ValueError:
        raise HTTPException(400, {"error": "value", "message": "כתובת או טווח לא תקינים"})
    try:
        hours = max(0.0, min(float(body.get("hours") or 0), 24 * 400))
    except (TypeError, ValueError):
        raise HTTPException(400, {"error": "hours", "message": "התוקף הוא מספר שעות"})
    until = time.time() + hours * 3600 if hours else 0
    with RULES_LOCK:
        # approving an address again never SHORTENS its approval (reader 8: the form's «24 שעות» over the owner's
        # own approval «ללא הגבלה» turned it into a day, and locked them out the next one). To shorten: remove, add.
        old = next((r for r in store.rules("allow") if r["value"] == value), None)
        if old is not None and (not old.get("until") or (until and float(old["until"]) > until)):
            until = float(old.get("until") or 0)
        store.set_rule("allow", value, str(body.get("note") or "")[:200], until, actor(req))
        store.event("rule", "info", f"הותרה {value}" + (f" עד {_local(until, '%d.%m %H:%M')}" if until else ""),
                    str(body.get("note") or ""), value)
    trust.refresh()
    write_desired()
    return access_get()


@app.put("/api/access")
async def access_mode_put(req: Request):
    """{"mode": "enforce" | "observe"}. Enforce is refused while the caller's own address would be refused —
    the switch never locks out the person who pressed it. {"forget_devices": true}: every approved device
    issued until now no longer passes (a lost phone); people sign in again from an approved address."""
    guard_write(req)
    body = await req.json()
    if body.get("forget_devices"):
        if store.get("access_mode") == "enforce" and not _on_list(_caller(req), _cover_nets()):
            raise HTTPException(409, {"error": "self", "message": "הכתובת שממנה אתה עובד עכשיו לא ברשימה, והשער אוכף — "
                                      "שכחת המכשירים הייתה נועלת אותך בחוץ. הוסף אותה קודם."})
        store.put("access_devices_since", int(time.time()))
        store.event("access", "warn", "שער הכתובות שכח את כל המכשירים המאושרים", f"על ידי {actor(req)}")
        write_desired()
        if "mode" not in body:
            return access_get()
    m = body.get("mode")
    if m not in access.MODES:
        raise HTTPException(400, {"error": "mode", "message": "המצב הוא observe או enforce"})
    if m == "enforce":
        if not ACCESS_FILE:
            raise HTTPException(409, {"error": "no-gate", "message": "בלשכה הזאת אין קובץ גישה לשער (SECURITY_ACCESS_FILE) — "
                                      "אכיפה לא הייתה סוגרת דבר."})
        if not _on_list(_caller(req), _cover_nets()):
            raise HTTPException(409, {"error": "self", "message": "הכתובת שממנה אתה עובד עכשיו לא ברשימה לזמן "
                                      "שמספיק — אכיפה הייתה נועלת אותך בחוץ. אשר אותה קודם לזמן ארוך יותר."})
    if store.get("access_mode") != m:
        store.put("access_mode", m)
        if m == "observe":
            store.put("access_observe_since", time.time())   # a new window of watching before enforce (v040-109)
        title = ("שער הכתובות אוכף: רק כתובת מאושרת רואה את דף הכניסה" if m == "enforce"
                 else "שער הכתובות במצב צפייה: אף אחד לא נדחה, ונרשם מי היה נדחה")
        store.event("mode", "warn" if m == "enforce" else "info", title, f"על ידי {actor(req)}")
        title_en = ("The address gate enforces: only an approved address sees the sign-in page" if m == "enforce"
                    else "The address gate is in watch mode: nobody is refused, and who would have been is recorded")
        notify(title, f"על ידי {actor(req)}", "warning", f"access-mode:{m}",
               en=(title_en, f"By {actor(req)}"))                              # the English twin (DGO-3313)
    write_desired()
    return access_get()


@app.get("/api/digest")
def digest_get(hours: float = 24, counted: int = 0, lang: str = ""):
    """The account the owner gets once a day (digest_tick), for any window, now; `counted=1` is the
    version that leaves the office. `lang` (`en`|`he`) overrides the office's compiled language (DGO-15)."""
    title, body = digest_now(hours, counted=bool(counted), lang=lang)
    # in the language asked for already: never through Said
    return JSONResponse({"title": title, "body": body, "at": f"{DIGEST_HOUR:02d}:{DIGEST_MINUTE:02d}", "tz": DIGEST_TZ,
                         "sent": store.get("digest_day")})


@app.get("/api/report")
def report_get(day: str = "", counted: int = 0, lang: str = ""):
    """The account of a day as it was made and sent (kept 400 days, v040-118); with no `day`, the days kept. A day
    with no account kept (the office was down at the hour, or the day has not reached it) says so — it is not made
    up afterwards: `/api/digest` makes one for any window, now. `lang` (`en`|`he`) picks the language of the kept
    account; the office's compiled language by default (DGO-15)."""
    if not day:
        return {"days": store.report_days(), "at": f"{DIGEST_HOUR:02d}:{DIGEST_MINUTE:02d}", "tz": DIGEST_TZ}
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(400, {"error": "day", "message": "היום הוא YYYY-MM-DD"})
    r = store.report(day)
    if not r:
        raise HTTPException(404, {"error": "no-report", "message": f"אין דוח שמור ל-{day}: הלשכה לא הייתה למעלה בשעה "
                                  f"{DIGEST_HOUR:02d}:{DIGEST_MINUTE:02d}, או שהיום עוד לא הגיע אליה."})
    whole = r["body"] is not None and not counted
    code = (lang or "").strip().lower() or office_language()
    title, body = r["title"], (r["body"] if whole else r["counted"])
    if code == "en":
        en = (store.get("report_en") or {}).get(day) or {}
        full = (store.get("report_en_full") or {}).get(day) or {}
        if en:
            title = en.get("title") or title
            if whole and full.get("body"):
                body = full["body"]
            else:
                body = en.get("counted") or r["counted"]
                whole = False          # this day has no whole English account kept: its counted twin is what there is
    note = ("The full report is kept for 35 days; this is the counted one." if code == "en"
            else "הדוח המלא נשמר 35 יום; זה הדוח הסופר.")
    return JSONResponse({"day": r["day"], "at": r["at"], "title": title, "counted": not whole,
                         "body": body, **({} if whole or counted else {"note": note})})


@app.post("/api/report/resend")
async def report_resend(req: Request):
    """{"day": "YYYY-MM-DD"} — the kept COUNTED account of that day, sent again to the notices (and the bot)."""
    guard_write(req)
    body = await req.json()
    day = str(body.get("day") or "")
    r = store.report(day) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else None
    if not r:
        raise HTTPException(404, {"error": "no-report", "message": f"אין דוח שמור ל-{day or '?'}"})
    en = (store.get("report_en") or {}).get(day) or {}       # its English twin, kept beside it (DGO-3313)
    notify(r["title"], r["counted"], "info", f"daily:{day}:again:{int(time.time())}",
           en=(en["title"], en.get("counted") or "") if en.get("title") else None)
    try:
        if not BOT.lent:                          # the group's lent bot: its «door-daily» carries the account (digest_tick)
            english_office = en.get("title") and office_language() == "en"
            BOT.send(f"🛡️ {en['title']}\n{en.get('counted') or ''}" if english_office
                     else f"🛡️ {r['title']}\n{r['counted']}")
    except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
        store.event("telegram", "warn", "שליחה לטלגרם נכשלה", str(e)[:200])
    store.event("digest", "info", f"הדוח של {day} נשלח שוב", f"על ידי {actor(req)}")
    return {"ok": True, "day": day}


@app.get("/api/telegram")
def telegram_get():
    """The bot and its control group (tgbot.py): is there a token and where from, which bot, which group
    and who added it, groups waiting for their pairing code, and what is wrong — never the token."""
    return {**BOT.health(), "slot": TG_SLOT, "lease_error": TG_LEASE["error"],
            "herd_asks": len(store.get("herd_asks") or {})}      # requests waiting for a linked office's group


@app.post("/api/telegram/pair")
def telegram_pair(req: Request):
    """A pairing code for the control group (tgbot.Bot.pair_code): said in the group as `/pair <code>`."""
    guard_write(req)
    if BOT.lent:
        TG_LEASE["at"] = 0.0                      # a slot filled a moment ago is this app's own bot now, before the code
        BOT.refresh()
    if BOT.lent:
        raise HTTPException(409, {"error": "lent", "message": f"בקשות האישור יוצאות לקבוצה «{BOT.lent.get('title') or BOT.lent['id']}» "
                                  "דרך הבוט של הקבוצה; אין מה לצמד. בוט משלה: ממלאים את המשבצת "
                                  f"{TG_SLOT} ומבקשים קוד שוב."})
    if TG_CHAT:
        raise HTTPException(409, {"error": "pinned", "message": "SECURITY_TELEGRAM_CHAT קובע את הקבוצה; אין מה לצמד."})
    if not BOT.me:
        TG_LEASE["at"] = 0.0                      # a slot filled a moment ago is read within the minute
        BOT.refresh()
    code = BOT.pair_code()
    store.event("telegram", "info", "נוצר קוד צימוד לקבוצת השליטה", f"על ידי {actor(req)}, ל-{tgbot.PAIR_TTL // 60} דקות")
    return {"code": code, "minutes": tgbot.PAIR_TTL // 60, "bot": BOT.me.get("username") or ""}


@app.post("/callback")
async def telegram_callback(req: Request):
    """A tap on one of this app's buttons in the DGO's group, handed on by the group's relay — the lent bot's one
    reader (botsource.py forwards a callback_query whose data starts with «sec:», and nothing else). The callback_query
    as Telegram gave it; acted on by tgbot.Bot.tap only while the bot is lent, only in the group, and only once
    Telegram took the tap's answer. → {"ok", "why"}: why it was not acted on, "" when it was."""
    guard_write(req)
    try:
        cq = await req.json()
    except ValueError:
        raise HTTPException(400, {"error": "json", "message": "גוף הבקשה הוא callback_query של טלגרם (JSON)"})
    if not isinstance(cq, dict):
        raise HTTPException(400, {"error": "json", "message": "גוף הבקשה הוא callback_query של טלגרם (JSON)"})
    try:
        # Telegram is asked up to twice, 15 s each: on a worker thread, never on the loop every other request waits on
        from starlette.concurrency import run_in_threadpool
        why = await run_in_threadpool(BOT.tap, cq, on_tap)
    except (tgbot.TgError, urllib.error.URLError, OSError, ValueError) as e:
        store.event("telegram", "warn", "לחיצה בקבוצה לא הושלמה", str(e)[:200])
        raise HTTPException(502, {"error": "telegram", "message": str(e)[:200]})
    if why and why not in ("not-ours",):
        store.event("telegram", "info", "לחיצה בקבוצה לא נלקחה", why)
    return {"ok": not why, "why": why}


# as kept, never through Said: the group it goes to speaks ITS office's language, not this one's
@app.get("/api/herd/asks", response_class=JSONResponse)
def herd_asks_get(req: Request):
    """This office's approval requests for a linked office's group to put to its people (herd_post) — while this
    office has no bot of its own; with one it asks nobody. A read: a linked office takes it over the link."""
    if BOT.ready():
        return {"office": OFFICE, "asks": []}
    office = (req.headers.get("x-dgo-office") or "").strip().lower()
    if HERD_APPROVERS and office not in HERD_APPROVERS:
        return {"office": OFFICE, "asks": []}             # only to an office this one lets answer it
    now = time.time()
    asks = [a for a in (store.get("herd_asks") or {}).values() if now - float(a.get("at") or 0) < ASKED_SECONDS]
    return {"office": OFFICE, "asks": sorted(asks, key=lambda a: a["at"])}


@app.get("/api/herd/decisions", response_class=JSONResponse)
def herd_decisions_get(req: Request):
    """What this office's group answered to a linked office's requests (herd_tap) — to THAT office alone: the one
    the serving door stamped (X-Dgo-Office). A caller that did not come over a link has no office, and no answers."""
    office = (req.headers.get("x-dgo-office") or "").strip().lower()
    if not office:
        return {"office": OFFICE, "decisions": []}
    now = time.time()
    decs = [d for d in (store.get(f"herd_dec:{office}") or {}).values() if now - float(d.get("at") or 0) < ASKED_SECONDS]
    return {"office": OFFICE, "decisions": decs}


@app.get("/api/certs")
def certs_get():
    """The HTTPS certificate of each public address as the edge presents it (certs_tick, every 6 hours):
    {at, hosts: [{host, ok, until | why}], line} — `line` is what the daily account says about them."""
    return {**(store.get("certs") or {"at": 0, "hosts": []}), "line": certs_line_en() if office_language() == "en" else certs_line(),
            "warn_days": CERT_WARN_DAYS}


@app.get("/api/network")
def network():
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    applied = kernel_applied()
    published = {}
    try:
        for c in docker.containers():
            name = (c.get("Labels") or {}).get("com.docker.compose.service") or (c.get("Names") or ["?"])[0].lstrip("/")
            for p in c.get("Ports") or []:
                if p.get("PublicPort"):
                    published.setdefault((p.get("Type"), p.get("PublicPort")), set()).add(name)
    except DockerError:
        pass
    # one door, said once: a port open on 0.0.0.0 AND on :: is one row (it was every port twice)
    merged, seen = [], {}
    for row in facts.get("listen") or []:
        row["apps"] = sorted(published.get((row["proto"], row["port"]), set()))
        key = (row.get("proto"), row.get("port"), row.get("scope"), tuple(row["apps"]))
        if row.get("addr") in ("0.0.0.0", "::") and key in seen and seen[key].get("addr") in ("0.0.0.0", "::"):
            seen[key]["addr"] = "0.0.0.0 · ::"
            continue
        seen[key] = row
        merged.append(row)
    facts["listen"] = merged
    # a bridge's name is its network's (`br-1cb7e0fd3f54` is the office network), the id one line below
    bridges = {"docker0": "bridge"}
    try:
        for net in docker.get_json("/networks") or []:
            if net.get("Driver") == "bridge" and net.get("Id"):
                bridges["br-" + net["Id"][:12]] = net.get("Name") or ""
    except (DockerError, OSError, ValueError, TypeError):
        pass
    return {"facts": facts, "applied": applied, "office": OFFICE, "bridges": bridges}


@app.get("/api/host/overview")
def host_overview(containers: int = 1):
    """The machine's overview from memory, with its age (`age_s`): hostinfo.HostInfo.snapshot, kept fresh by
    refresh_overview (msgs 2813, 2881 — a reading made in the request took a minute on the loaded HP). With containers,
    the bytes `warm` encoded once (DGO-2886: encoding ~60 KB here took 0.6–1.4 s beside the background reading)."""
    facts = read_json(os.path.join(SENSOR, "facts.json"), {}) or {}
    if containers:
        return Response(host.snapshot_json(hostname=facts.get("hostname") or ""), media_type="application/json")
    return host.snapshot(hostname=facts.get("hostname") or "", with_containers=False)


@app.get("/api/herd")
def herd_view(hours: float = 24):
    rows = herd.each("security", f"/api/summary?hours={hours}")
    return {"office": OFFICE, "self": summary(hours), "offices": rows}


@app.get("/api/events")
def events(hours: float = 168, limit: int = 300):
    rows = store.q("SELECT * FROM event WHERE ts>=? ORDER BY ts DESC LIMIT ?", (window(hours), max(1, min(limit, 2000))))
    if office_language() == "en":
        # a day's account kept in Hebrew (before DGO-3868): its whole English twin, where the day has one
        twins = store.get("report_en_full") or {}
        rows = [{**r, "detail": (twins.get(_local(r["ts"], "%Y-%m-%d")) or {}).get("body") or r["detail"]}
                if r["kind"] == "digest" and str(r["title"]).startswith("סיכום הכניסה ללשכה") else r for r in rows]
    return {"rows": rows}


@app.get("/timeline/spans")
def spans(hours: float | None = None, since: float | None = None):
    """The office timeline's lane «אבטחה» (contributed as SPAN_SOURCE_SECURITY): bans as spans (running
    while they hold), requests through the link door, new countries, faults. `?hours=` for the window,
    `?since=<ms>` for what changed."""
    t0 = (since / 1000.0) if since else window(hours or 24)
    out = []
    for b in store.q("SELECT ip, jail, reason, since, until, mode, active FROM ban WHERE since>=? OR active=1 ORDER BY since DESC LIMIT 1000", (t0,)):
        end = None if b["active"] and (not b["until"] or b["until"] > time.time()) else (b["until"] or b["since"])
        out.append({"id": f"ban:{b['ip']}:{int(b['since'])}", "svc": "חסימות", "svcid": b["ip"],
                    "label": f"{b['ip']} · {JAIL_HE.get(b['jail'], b['jail'])}", "s": int(b["since"] * 1000),
                    "e": int(end * 1000) if end else None,
                    "status": ("running" if b["mode"] == "enforce" else "waiting") if end is None else "success",
                    "meta": {"reason": b["reason"], "mode": b["mode"], "office": OFFICE}})
    for h in store.q("SELECT ts, office, app, user, method, path, status, ms FROM hit WHERE src='door' AND ts>=? ORDER BY ts DESC LIMIT 1500", (t0,)):
        out.append({"id": f"door:{int(h['ts'] * 1e6)}", "svc": f"קישור · {h['office']}", "svcid": h["office"],
                    "label": f"{h['app']} {h['method']} {h['path'][:60]}", "s": int(h["ts"] * 1000), "e": int(h["ts"] * 1000 + (h["ms"] or 1)),
                    "status": "error" if h["status"] >= 500 else ("canceled" if h["status"] >= 400 else "success"),
                    "meta": {"office": h["office"], "app": h["app"], "user": h["user"], "code": h["status"]}})
    for e in store.q("SELECT ts, kind, level, title, detail, ip FROM event WHERE ts>=? AND kind IN ('country','sensor','fault','mode') ORDER BY ts DESC LIMIT 300", (t0,)):
        out.append({"id": f"ev:{e['kind']}:{int(e['ts'] * 1000)}", "svc": "אירועי אבטחה", "svcid": e["kind"], "label": e["title"],
                    "s": int(e["ts"] * 1000), "e": int(e["ts"] * 1000) + 1,
                    "status": "error" if e["level"] == "error" else ("waiting" if e["level"] == "warn" else "success"),
                    "meta": {"detail": e["detail"], "ip": e["ip"]}})
    return {"spans": out, "reachable": True, "total": len(out)}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}")
def page(path: str):
    """A view opened at its path (G83: the console frames `/a/security/<view>/<arg>`) is the page,
    which moves the path into its hash. Declared last, so every API answers first; an unknown
    `api/…` stays a JSON 404."""
    if path.startswith(("api/", "static/")):
        return Said({"error": "not-found", "message": "לא נמצא"}, status_code=404)
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-store"})


@app.exception_handler(HTTPException)
async def _http_error(_req: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"error": "error", "message": str(exc.detail)}
    return Said(detail, status_code=exc.status_code)
