"""accounts.py — the calendars of a person's accounts elsewhere (Google, Outlook, iCloud), read into this one (DGO-4175).

Each gives an address of its own for one calendar, to read it with no sign-in: Google's «Secret address in iCal format»,
Outlook's published ICS link, iCloud's public calendar. Whoever has the address reads that calendar, so it is a secret:
it is an instance in the vault (`calendar_ical`), read from there for each round, and it is in no answer, no log line and
no entry. What is here is the vault's: an address that left it takes its calendar along. Nothing is ever written there.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import http.client
import ipaddress
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

import ical
import store as kept

VAULT = os.environ.get("CONNECTIONS_URL", "http://connections:8990").rstrip("/")
PROTOCOL = "calendar_ical"
EVERY = 900
MOST, LONG = 8_000_000, 90                               # a file's size, and how long one may take
#: what a person is told; anything else that goes wrong is one of these
NO_ADDRESS = "the address starts with https:// (or webcal://)"
NOT_FOUND = "the other side does not know this address"
NO_ANSWER = "nothing answers at this address"
TOO_BIG = "this calendar is too big"
TWICE = "this calendar is here already"


class Vault:
    """The office's vault, for this app's own instances."""

    OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _call(self, method: str, path: str, body=None) -> dict:
        req = urllib.request.Request(VAULT + path, method=method, headers={"content-type": "application/json"},
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with self.OPEN.open(req, timeout=20) as r:
                return json.loads(r.read())
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise OSError(f"the vault did not answer ({type(e).__name__})") from None

    def list(self) -> list[dict]:
        return [i for i in self._call("GET", f"/api/instances?protocol={PROTOCOL}")["instances"] if i.get("protocol") == PROTOCOL]

    def url(self, iid: str) -> str:
        return str(self._call("GET", f"/api/instances/{urllib.parse.quote(iid, safe='')}/secret")["secret"].get("url") or "")

    def add(self, label: str, host: str, url: str) -> str:
        return str(self._call("POST", "/api/instances", {"protocol": PROTOCOL, "label": label, "account_hint": host,
                                                         "secret": {"url": url}})["id"])

    def drop(self, iid: str) -> None:
        self._call("DELETE", f"/api/instances/{urllib.parse.quote(iid, safe='')}")


# ── the address
def address(given) -> str:
    u = str(given or "").strip()
    u = re.sub(r"(?i)^webcals?://", "https://", u)
    p = urllib.parse.urlsplit(u) if re.fullmatch(r"(?i)https://[!-~]{4,2000}", u) else None
    try:
        good = p and p.hostname and "." in p.hostname and p.port in (None, 443) and not p.username
    except ValueError:
        good = False
    if not good:
        raise kept.Refused(NO_ADDRESS)
    return u


class _Outside(http.client.HTTPSConnection):
    """A connection to the internet, never to this network: looked at once it stands, so no name can point elsewhere."""

    def connect(self):
        http.client.HTTPConnection.connect(self)
        ip = ipaddress.ip_address(self.sock.getpeername()[0].partition("%")[0])
        if not (getattr(ip, "ipv4_mapped", None) or ip).is_global:
            self.sock.close()
            raise OSError("not an address of the internet")
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


class _Https(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Outside, req, context=ssl.create_default_context())


class _Again(urllib.request.HTTPRedirectHandler):
    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise OSError("it leads out of https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open():
    o = urllib.request.OpenerDirector()                   # https alone: no file:, no ftp:, no proxy
    for h in (_Https(), _Again(), urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor()):
        o.add_handler(h)
    return o


def fetch(url: str) -> str:
    """The file at the address. What went wrong is said without the address."""
    till = time.monotonic() + LONG
    try:
        with _open().open(urllib.request.Request(url, headers={"Accept": "text/calendar", "User-Agent": "calendar"}), timeout=30) as r:
            got = bytearray()                             # iCloud sends it packed whatever was asked: opened to the size, no more
            unpack = zlib.decompressobj(31) if "gzip" in (r.headers.get("Content-Encoding") or "").lower() else None
            while piece := r.read1(65536):
                got += unpack.decompress(piece, MOST + 1 - len(got)) if unpack else piece
                if len(got) > MOST:
                    raise kept.Refused(TOO_BIG)
                if time.monotonic() > till:
                    raise OSError("too slow")
    except kept.Refused:
        raise
    except urllib.error.HTTPError as e:
        raise (OSError(NO_ANSWER) if e.code >= 500 or e.code == 429 else kept.Refused(NOT_FOUND)) from None
    except (OSError, ValueError, zlib.error, http.client.HTTPException):
        raise OSError(NO_ANSWER) from None
    return ical.text(bytes(got))


# ── the calendars
class Accounts:
    def __init__(self, store: kept.Store, vault=None, get=fetch):
        self.store, self.vault, self.get = store, vault or Vault(), get
        self.lock = threading.Lock()                      # one round, one addition or one removal at a time
        self.next: dict = {}
        self.seen: dict = {}
        self.about: dict = {}                             # a calendar → {host, read, trouble, left}

    @staticmethod
    def calendar(iid: str) -> str:
        return "acc-" + hashlib.sha256(iid.encode()).hexdigest()[:10]

    def mine(self) -> dict:
        return {c["id"]: c for c in self.store.calendars() if c["source"] == "account"}

    def told(self) -> list[dict]:
        """The calendars, each account's with what is known of it."""
        return [{**c, "account": self.about.get(c["id"], {"host": "", "read": "", "trouble": "", "left": {}})}
                if c["source"] == "account" else c for c in self.store.calendars()]

    def _keep(self, cid: str, text: str, name: str, host: str) -> int:
        """The file, into its calendar. A name and a colour a person gave stay."""
        got = ical.read(text, self.store.tz)
        events, bad = [], 0
        for e in got["events"]:                           # one that cannot be kept is left out: the rest are true
            try:
                self.store._checked({**e, "calendar": cid})
                events.append(e)
            except ValueError:
                bad += 1
        if bad:
            got["left"]["what cannot be kept here"] = bad
        mark = hashlib.sha256()
        for e in events:
            mark.update(json.dumps(e, sort_keys=True).encode())
        with self.store.lock:                             # a name given while the file was read is the one that stays
            was = self.mine().get(cid)
            if was is None or self.seen.get(cid) != mark.digest():
                taken = [c["colour"] for c in self.store.calendars()]
                new = name or got["name"] or host
                was = was or {"he": new, "en": new, "colour": min((*kept.COLOURS[1:], kept.COLOURS[0]), key=taken.count)}
                self.store.feed(cid, {k: was[k] for k in ("he", "en", "colour")} | {"events": events}, source="account")
                self.seen[cid] = mark.digest()
        self.about[cid] = {"host": host, "read": kept.now(), "trouble": "", "left": got["left"]}
        return len(events)

    def add(self, url, name="") -> dict:
        """An address → its calendar, read here before anything is kept: a wrong one is refused while he looks."""
        url = address(url)
        if name is not None and not isinstance(name, str):
            raise kept.Refused("name is text")
        name, host = " ".join((name or "").split())[:60], urllib.parse.urlsplit(url).hostname
        text = self.get(url)
        title = ical.title(text)
        with self.lock:
            if any(self.vault.url(i["id"]) == url for i in self.vault.list()):
                raise kept.Refused(TWICE)
            iid = self.vault.add(name or title or host, host, url)
            cid = self.calendar(iid)
            try:
                n = self._keep(cid, text, name, host)
            except BaseException:
                self.vault.drop(iid)
                raise
            self.next[cid] = time.time() + EVERY
        return {**self.store.calendar(cid), "account": self.about[cid], "events": n}

    def drop(self, cid: str) -> int:
        """The address leaves the vault, and its calendar leaves here."""
        with self.lock:
            for i in self.vault.list():
                if self.calendar(i["id"]) == cid:
                    self.vault.drop(i["id"])
            return self._gone(cid)

    def _gone(self, cid: str) -> int:
        for d in (self.next, self.seen, self.about):
            d.pop(cid, None)
        return self.store.drop_calendar(cid)

    def look(self, at: float | None = None) -> None:
        """One round: each address whose time has come. One that does not answer keeps what it had, and says so."""
        at = time.time() if at is None else at
        with self.lock:
            rows = {self.calendar(i["id"]): i for i in self.vault.list()}
            for cid in set(self.mine()) - set(rows):
                self._gone(cid)
        for cid, i in rows.items():
            if self.next.get(cid, 0) > at:
                continue
            self.next[cid], host, trouble = at + EVERY, str(i.get("account_hint") or ""), ""
            try:
                text = self.get(address(self.vault.url(i["id"])))
                with self.lock:
                    if any(self.calendar(x["id"]) == cid for x in self.vault.list()):      # taken away while it was read
                        self._keep(cid, text, str(i.get("label") or ""), host)
            except (OSError, ValueError) as e:
                trouble = str(e)[:200]
            except Exception as e:                        # noqa: BLE001 — one file never stops the others' round
                trouble = f"it could not be read ({type(e).__name__})"
            old = self.about.get(cid) or {"host": host, "read": "", "trouble": "", "left": {}}
            if trouble != old["trouble"]:
                print(f"[calendar] {kept.now()} {cid}: {trouble}", flush=True)
            if trouble:
                self.about[cid] = {**old, "trouble": trouble}

    def run(self, stop) -> None:
        said = ""
        while not stop.wait(20):
            try:
                self.look()
                now = ""
            except Exception as e:                        # noqa: BLE001 — the round after this one still comes
                now = f"{type(e).__name__}: {e}" if isinstance(e, OSError) else type(e).__name__
            if now and now != said:
                print(f"[calendar] the accounts' calendars: {now}", flush=True)
            said = now
