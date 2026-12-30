"""guests.py — who is on the sites and the apps right now: they sit outside, round Sky City's café and its pond (msg 9039, DGO-4672).

The source is the security app's own reading of the edge's log (`/api/inbound`): this DGO's, and that of the herd's
other DGOs (`herd.offices.json`) that give theirs over the link — the public sites live on another machine. A client's
DGO is never read. A guest is one address (msg 9509: «דמות שמקושרת לכתובת ip»), told as it is to whoever may open this app, the
DGO's admins, who read the same address in the security app: where from, what he holds (a telephone, a tablet, a computer, or
the box of a machine that has no screen) and what he asked for. A path is shown for our own sites only and for the bare door,
and never a part of it that looks like a secret.

EVERY request of a stranger is somebody (msg 9509: «כל כניסה לדף כל דפיקה בדלת וכל נסיון»), and `did` says what it was: `page` a
page that opened · `knock` refused, or sent to sign in · `file` a file, a feed, a call. What stands at the edge and is no app is
a `door`: `signin` · `edge` (the bare address of the machine, port 80) · `link` · `ssh` (a sign-in that failed, `/api/signins`).

Person or robot is a judgement, said as one: a signed-in person is a person; an address of a hosting company, a
browser that calls itself a bot, one page asked for again and again, or whoever took none of the pictures and
styles of what he asked for (what a monitor does, from another city every minute) is a robot; whoever else came is a person.

They may be hundreds: the detail of an address is read once, and again only after it moved.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REGISTRY = Path(os.environ.get("SKYCITY_REGISTRY_DIR", "/registry"))
OWN = os.environ.get("SKYCITY_SECURITY_URL", "http://security:8995").rstrip("/")
FRESH, WITHIN, MOST, ROBOTS = 6.0, 600, 280, 120           # seconds one reading is good · «now» is ten minutes · how many the world is given, and how many robots at most when there are that many
READ, HOLD = 400, 90.0                                     # addresses of one DGO whose detail is read, the last to come first; the others are only counted · seconds a door's last word stands when it misses a call
HOSTING = re.compile(r"hosting|hostinger|digitalocean|amazon|aws|google|microsoft|azure|cloudflare|huawei|alibaba|tencent|oracle|ovh|hetzner|contabo|linode|akamai|vultr|datacamp|m247|leaseweb|scaleway|censys|shodan|server|data ?cent|cloud|\bvps\b|colo", re.I)
BOT = re.compile(r"bot|crawl|spider|slurp|curl|python|wget|headless|monitor|scan|http-client|go-http|facebookexternalhit|preview|^(?:go|node|okhttp|postman|other)$", re.I)      # the last ones as the security app shortens them (netparse.ua_family)
FILE = re.compile(r"\.(?:js|mjs|css|map|png|jpe?g|webp|avif|gif|svg|ico|woff2?|ttf|json|txt|xml|webmanifest|mp4|webm|php|env)$", re.I)
LOOKS = re.compile(r"\.(?:js|mjs|css|png|jpe?g|webp|avif|gif|svg|woff2?|ttf|mp4|webm)$", re.I)      # what a browser takes to draw a page
SECRET = re.compile(r"(?=[^/]*\d)[A-Za-z0-9_=.~+%-]{16,}")    # one long run with a digit in it: words of an address have hyphens between them
KEY = secrets.token_bytes(32)
MACHINE = {"link", "acme"}                                 # one machine asking another in a person's name, and the check of our certificates: nobody
EDGE = re.compile(r"dgo-(?:port80|former)")                # the edge's own: whoever came to port 80, or by a name of before, and is sent on
KEEP = ("ts", "kind", "app", "office", "title", "host", "method", "path", "status", "ua")      # of a line of the log: no more of it is held than what is read here
OF: dict[str, str] = {}                                    # a door → the DGO behind it; this DGO's own has no name here


def _json(url: str, host: str = "", seconds: float = 9):
    req = urllib.request.Request(url, headers={"Host": host} if host else {})
    with urllib.request.urlopen(req, timeout=seconds) as r:
        return json.loads(r.read())


def doors(registry: Path = REGISTRY, own: str = OWN, inside: str = os.environ.get("SKYCITY_AGENT_OFFICE", "")) -> list[tuple[str, str]]:
    """Whose edge is read: this DGO's, then the herd's. [(base, the Host it is asked by)]. `inside`: the DGO whose people work here,
    by the name this one's own settings give it (the HP is «white-laptop» in the herd's list, and its link says «hp-laptop»)."""
    out = [(own, "")]
    try:
        herd = json.loads((registry / "herd.offices.json").read_text(encoding="utf-8")).get("offices") or {}
    except (OSError, ValueError):
        return out
    ours = set(herd) | ({inside} if any(inside in (o or {}).get("aliases", []) for o in herd.values()) else set())      # no other alias: a client's machine may be called one of those
    for p in sorted(registry.glob("remote.*.security.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        door, office = d.get("door") or {}, (d.get("remote") or {}).get("office")
        if office in ours and door.get("base"):
            out.append((door["base"].rstrip("/"), door.get("host") or ""))
            OF[out[-1][0]] = office
    return out


def hide(part: str) -> str:
    """One part of a path as it may be shown: a word, or «…» for what looks like a key."""
    return "…" if SECRET.fullmatch(part) and part.count("-") < 2 or re.fullmatch(r"[0-9a-fA-F-]{24,}", part) else part


def told(h: dict) -> dict | None:
    """What one line of the log says he did: {did, site, path}, with the `app` and `of` of an app or the `door` of what is none. None for
    what is no guest's: a machine of ours at the link's door, or whoever is in this world."""
    raw, kind, app, status = str(h.get("path") or "/"), h.get("kind"), str(h.get("app") or ""), int(h.get("status") or 0)
    if kind in MACHINE or kind == "door" and status < 400 or app == "skycity" and 200 <= status < 300:
        return None
    if kind == "auth":                                     # the sign-in page, and whose door he was on his way to
        to = re.search(r"[?&]rd=https?(?::|%3A)(?:/|%2F){2}([a-z0-9-]{1,40})\.", raw, re.I)
        return {"did": "knock", "door": "signin", "site": "", "path": to[1].lower() if to else ""}
    if kind in ("door", "ssh"):
        return {"did": "knock", "door": "link" if kind == "door" else "ssh", "site": "", "path": ""}
    path, title = re.split(r"[?#]", urllib.parse.unquote(raw))[0], str(h.get("title") or app)
    shown = "/".join(hide(p) for p in path.split("/"))[:80]
    if kind == "none" or EDGE.match(app):
        return {"did": "knock", "door": "edge", "site": "", "path": shown}
    sent = kind != "public" and status in (301, 302, 303, 307, 308)      # an app behind the sign-in that sends him on, sends him to sign in
    file = h.get("method") != "GET" or FILE.search(path) or "/api/" in path + "/" or "/static/" in path or "/healthz" in path or "/.well-known/" in path
    did = "knock" if sent or not 200 <= status < 400 else "file" if file else "page"
    if kind == "public":
        return {"did": did, "site": str(h.get("host") or "").removeprefix("www.") or title.removeprefix("site:"), "path": shown if app.startswith("site:") else ""}
    return {"did": did, "site": title, "path": "", "app": app, "of": str(h.get("office") or "")}


def holds(ua: str) -> str:
    """What he looks with, as his browser says of itself, whole or as the security app shortens it («Chrome Android», where a
    tablet is not told from a telephone): phone · tablet · computer · server (a program, a browser with no screen) · "" (not said)."""
    if ua in ("", "-"):
        return ""
    if BOT.search(ua):
        return "server"
    short = re.fullmatch(r"[A-Za-z/ ]+ (Android|iOS|Windows|macOS|Linux|ChromeOS)", ua)
    if short:
        return "phone" if short[1] in ("Android", "iOS") else "computer"
    if re.search(r"iPad|Tablet|PlayBook|Silk/|Android(?!.*Mobile)", ua):
        return "tablet"
    if re.search(r"iPhone|iPod|Mobile|Windows Phone", ua):
        return "phone"
    return "computer" if re.search(r"Windows NT|Macintosh|X11|CrOS|Linux (?:x86|aarch|arm)", ua) else ""


def guest(row: dict, hits: list, now: float, of: str = "") -> dict | None:
    """One address of the log as a guest, or None when it is nobody who came from outside."""
    users = [u if isinstance(u, str) else str((u or {}).get("user") or (u or {}).get("name") or "") for u in row.get("users") or []]
    if row.get("local"):
        return None                                        # this machine and its own containers, a linked DGO: not a guest
    near = [h for h in hits if now - float(h.get("ts") or 0) <= WITHIN]
    did, first = {}, {}
    for h in near:                                         # the newest first
        p = told(h)
        key = p and (p["did"], p.get("door", ""), p["site"], p["path"])
        if p and key not in did:
            did[key], first[key] = {**p, "ago": max(0, int(now - float(h["ts"])))}, h      # another machine's clock may be ahead of ours
    if not did:
        return None
    # where he is: the page that opened last, and the console after any other; who opened none is where he knocked last; a file says it only when nothing else does
    rank = {"page": 0, "knock": 2, "file": 3}
    top = sorted(did, key=lambda k: rank[k[0]] + (k[0] == "page" and k[2] in ("המרכז", "Console")))
    pages = [k for k in top if k[0] == "page"]
    top = [k for k in top if k[0] != "file" or k is top[0]][:6]
    agents = {str(h.get("ua") or "") for h in near}
    bot, files = any(BOT.search(a) for a in agents), any(LOOKS.search(str(h.get("path") or "").split("?")[0]) and 200 <= int(h.get("status") or 0) < 400 for h in near)
    again = len(near) >= 4 and len({h.get("path") for h in near}) == 1
    robot = not users and bool(bot or HOSTING.search(str(row.get("org") or "")) or again or (not files and len(pages) < 2))
    at = did[top[0]]                                       # what is before him now: its sign stands beside him, and with this browser he asked for it
    one = "user " + users[0] if users and users[0] else "address " + str(row.get("ip"))      # a signed-in person is one, wherever he is seen
    return {"id": hmac.new(KEY, one.encode(), hashlib.sha256).hexdigest()[:12], "robot": robot, "who": users[0] if users else "", "ip": str(row.get("ip") or ""),
            "sure": bool(users) or bot or files, "city": str(row.get("city") or ""), "cc": str(row.get("cc") or ""), "org": str(row.get("org") or "")[:60],
            "on": holds(str(first[top[0]].get("ua") or "")) or ("server" if robot else ""), "app": at.get("app", ""), "of": (at["of"] or of) if at.get("app") else "",
            "last": min(p["ago"] for p in did.values()), "pages": [{k: did[t][k] for k in ("did", "door", "site", "path", "ago") if k in did[t]} for t in top]}


def tried(rows: list) -> dict[str, tuple[dict, list]]:
    """Who failed to sign in at the machine's own door: {his address: (his row, its lines as the edge's)}. Whoever passed keeps the machine."""
    out: dict = {}
    for r in rows:
        try:
            if r["src"] == "ssh" and r["verdict"] != "ok" and ipaddress.ip_address(r["ip"]).is_global:
                out.setdefault(r["ip"], ({k: r.get(k) for k in ("ip", "city", "cc", "org")}, []))[1].append({"ts": float(r["ts"]), "kind": "ssh"})
        except (KeyError, TypeError, ValueError):
            continue
    return out


class Guests:
    """The last reading, given at once; an old one is read again behind the back of whoever asked. Each DGO is read by itself, so one that
    is slow or away holds nobody else's guests back."""

    def __init__(self, sources=doors, read=_json):
        self.sources, self.read, self.lock, self.at, self.list, self.busy = sources, read, threading.Lock(), 0.0, [], set()
        self.count, self.seen = {"people": 0, "robots": 0, "more": 0}, {}      # how many there are, seated or not, and how many beyond those judged · an address → (when it last moved, its lines)
        self.held: dict = {}                               # a door → (when it last answered, whom it told of): one that misses a call does not empty the terrace
        self.more, self.away = {}, set()                   # a door → how many beyond those judged · the doors that do not answer, said once each

    def look(self) -> list:
        with self.lock:
            late = time.time() - self.at > FRESH
            self.at = time.time() if late else self.at
            go = [d for d in self.sources() if d[0] not in self.busy] if late else []
            self.busy |= {base for base, _host in go}
        for d in go:
            threading.Thread(target=self._again, args=d, daemon=True).start()
        return self.list

    def _again(self, base: str, host: str) -> None:
        try:
            self._door(base, host)
        finally:
            with self.lock:
                self.busy.discard(base)
                self.list = self._all()

    def _hits(self, base: str, host: str, r: dict, now: float) -> list:
        """The lines of one address, read again only when it moved since."""
        key, mark = (base, str(r["ip"])), (r.get("last"), r.get("n"))
        was = self.seen.get(key)
        if not was or was[0] != mark:
            hits = self.read(f"{base}/api/inbound/{urllib.parse.quote(key[1])}", host).get("hits") or []
            was = self.seen[key] = (mark, [{k: h[k] for k in KEEP if k in h} for h in hits if now - float(h.get("ts") or 0) <= WITHIN])
        return was[1]

    def _tried(self, base: str, host: str) -> dict:
        """An older security app, or one that is busy, tells nothing of the machine's own door, and the sites are seen as before."""
        try:
            return tried(self.read(f"{base}/api/signins?hours={WITHIN / 3600:.3f}&limit=500", host).get("rows") or [])
        except (OSError, ValueError, AttributeError, TypeError, http.client.HTTPException):
            return {}

    def _door(self, base: str, host: str) -> None:
        """One DGO's edge, as it is now."""
        now = time.time()
        with ThreadPoolExecutor(6) as pool:
            ssh = pool.submit(self._tried, base, host)
            try:
                rows = self.read(f"{base}/api/inbound?hours={WITHIN / 3600:.3f}&limit=2000", host).get("rows") or []
            except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
                if base not in self.away:
                    print(f"skycity guests: {base} did not answer: {str(e)[:120]}", flush=True)
                self.away.add(base)
                return
            self.away.discard(base)
            rows = [r for r in rows if isinstance(r, dict) and not r.get("local") and set(r.get("kinds") or []) - MACHINE and now - float(r.get("last") or 0) < WITHIN]
            rows, self.more[base] = sorted(rows, key=lambda r: -float(r.get("last") or 0))[:READ], max(0, len(rows) - READ)
            knocks, here = ssh.result(), {str(r.get("ip")) for r in rows}

            def one(r):
                try:
                    lines = self._hits(base, host, r, now) + knocks.get(str(r["ip"]), ({}, []))[1]
                    return guest(r, sorted(lines, key=lambda h: -float(h.get("ts") or 0)), now, OF.get(base, ""))
                except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
                    return None
            self.held[base] = now, [g for g in [*pool.map(one, rows), *(guest(r, lines, now) for ip, (r, lines) in knocks.items() if ip not in here)] if g]
        for key in [k for k in list(self.seen) if k[0] == base and k[1] not in here]:
            self.seen.pop(key, None)                       # nothing of an address is held after it left

    def _all(self) -> list:
        """Everybody the doors told of, one of each, as many as the world is given."""
        found, now = {}, time.time()
        for base, (at, held) in list(self.held.items()):
            if now - at >= HOLD:                           # away for long: its guests are gone, and nothing of them is held
                self.held.pop(base, None), self.more.pop(base, None)
                for key in [k for k in list(self.seen) if k[0] == base]:
                    self.seen.pop(key, None)
                continue
            for g in held:
                if g["id"] not in found or g["last"] < found[g["id"]]["last"]:
                    found[g["id"]] = g
        people = sorted((g for g in found.values() if not g["robot"]), key=lambda g: g["last"])
        robots = sorted((g for g in found.values() if g["robot"]), key=lambda g: g["last"])
        self.count = {"people": len(people), "robots": len(robots), "more": sum(self.more.values())}
        people = people[:MOST - min(ROBOTS, len(robots))] if len(people) + len(robots) > MOST else people
        return people + robots[:MOST - len(people)]

    def now(self) -> list:
        """All of them, asked now and waited for."""
        doors_ = self.sources()
        with ThreadPoolExecutor(max(1, len(doors_))) as pool:
            list(pool.map(lambda d: self._door(*d), doors_))
        return self._all()
