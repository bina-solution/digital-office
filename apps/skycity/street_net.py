"""street_net.py — this organisation on the street everybody shares (DGO-4702, msg 9269). The network itself is apps/skycity-net.

What goes out is what an admin chose, name by name (`act`): the organisation's name, the apps he picked for its front, and its door.
It is said again every few minutes, which is how the street knows that the house answers. What comes in is who else stands there.
From the street a house is seen by everybody. Its door is that DGO's own console: whoever goes in signs in there, so nobody is let
into a DGO from here.

The account, with its key, is one file beside what people built (/built/net/account.json): it cannot be made again.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from neighbours import _read

URL = os.environ.get("SKYCITY_NET_URL", "http://skycity-net:8962").rstrip("/")
FILE = Path(os.environ.get("SKYCITY_BUILT", "/built")) / "net" / "account.json"
BEAT, SOON, STALE = 240, 60, 900                           # seconds: we are here · asked again after a silence · what the street said stands
APPS, BYTES = 40, 4_000_000                                # names on a front · the most a street's answer is read
SPOTS = (2, 3, 4, 5, 6, 8)                                 # the free plots round the building (static/world/city.js); number 1 is where whoever looks lives
DOOR = re.compile(r"(?=.{4,120}$)[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)*\.(?!(localhost|local|lan|internal|home|test)/)[a-z]{2,}/[a-z0-9][a-z0-9.-]{0,60}")      # as skycity-net/net.py has it


class Refused(RuntimeError):
    """The network's own answer, in its words, or that there was none (`.code` 0)."""

    def __init__(self, words: str, code: int = 0):
        super().__init__(words)
        self.code = code


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):                        # a key goes to the address it is for, and nowhere else
        return None


OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}), _Stay)


def http_json(url: str, method: str = "GET", body=None, key: str = "", seconds: float = 20) -> dict:
    head = {"Accept": "application/json", **({"Content-Type": "application/json"} if body is not None else {}), **({"Authorization": "Bearer " + key} if key else {})}
    try:
        with OPEN.open(urllib.request.Request(url, None if body is None else json.dumps(body, ensure_ascii=False).encode(), head, method=method), timeout=seconds) as r:
            d = json.loads(r.read(BYTES))
    except urllib.error.HTTPError as e:
        try:
            words = str(json.loads(e.read(10_000)).get("detail") or "")
        except (ValueError, AttributeError, OSError):
            words = ""
        raise Refused(words[:200] or f"HTTP {e.code}", e.code) from None
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as e:
        raise Refused(type(e).__name__) from None
    if not isinstance(d, dict):
        raise Refused("not an answer")
    return d


def word(v) -> str:
    """A name as it may stand on a front: no mark that nobody sees, one space between words."""
    s = "".join(c if c.isprintable() else " " if c.isspace() else "" for c in v) if isinstance(v, str) else ""
    return " ".join(s.split())[:60].strip()


def front(herd: list | None) -> list[dict] | None:
    """The names of the herd's apps, each once: what an admin picks from. None while the herd was not read yet."""
    if herd is None:
        return None
    rows = {}
    for a in (a for o in herd for a in o["apps"]):
        he = word(a["name"])
        if he:
            rows.setdefault(he, {"he": he, "en": word(a["name_en"]) or he, "icon": a["icon"]})
    return list(rows.values())


def _house(h) -> dict | None:
    """One house as the street said it, as far as it is one."""
    text = lambda v: v if isinstance(v, str) and 0 < len(v) <= 60 and v.isprintable() else ""
    if not isinstance(h, dict) or not text(h.get("id")) or not text(h.get("he")) or type(h.get("plot")) is not int:
        return None
    door = h.get("door")
    apps = [{"id": f"{h['id']}:{n}", "name": a["he"], "name_en": text(a.get("en")) or a["he"], "icon": text(a.get("icon"))}
            for n, a in enumerate(h.get("apps") if isinstance(h.get("apps"), list) else []) if isinstance(a, dict) and text(a.get("he"))]
    return {"id": h["id"], "plot": h["plot"], "he": h["he"], "en": text(h.get("en")) or h["he"], "up": h.get("up") is True, "apps": apps[:APPS], "door": door if isinstance(door, str) and DOOR.fullmatch(door) else ""}


class StreetNet:
    def __init__(self, url: str = URL, file: Path = FILE, herd=lambda: [], ask=http_json, now=time.time):
        self.url, self.file, self.herd, self.ask, self.now, self.lock = url, file, herd, ask, now, threading.RLock()
        self.me = _read(file)                              # id, key, he, en, apps (the names he picked), door, published, plot (our number, as last heard)
        self.known, self.heard = [], 0.0                   # the houses, and when the street last answered
        self.house, self.lost = {}, False                  # what the network says of ours: its number, whether it was opened · it knows our key no more

    # ── what an admin does ──
    def _keep(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        part.touch(mode=0o600)
        part.write_text(json.dumps(self.me, ensure_ascii=False), encoding="utf-8")
        part.replace(self.file)

    def _address(self) -> None:
        """Our number, as the network last said it, is kept with the account: the sign over the door does not wait for the network."""
        if self.me:
            self.me = {**self.me, "plot": self._stands()}
        self._keep()

    def _stands(self) -> int | None:
        return self.house.get("plot") if self.house.get("open") else None

    def number(self) -> int | None:
        return self.me.get("plot")

    def state(self) -> dict:
        return {"reached": self.now() - self.heard < STALE, "lost": self.lost, **{k: self.me.get(k) for k in ("id", "he", "en")}, "apps": self.me.get("apps") or [], "door": self.me.get("door") or "",
                "published": bool(self.me.get("published")), "plot": self.house.get("plot"), "open": bool(self.house.get("open")),
                "front": front(self.herd()) or [], "street": [{k: h[k] for k in ("id", "plot", "he", "en", "up")} for h in self.known]}

    def act(self, d: dict) -> dict:
        """publish {id, he, en, apps: [names], door} · hide · leave. Nothing is kept here that the network refused."""
        does = d.get("act")
        with self.lock:
            if does == "publish":
                he, picked = word(d.get("he")), d.get("apps")
                if not he:
                    raise Refused("a house has a name", 400)
                if not self.me.get("key"):
                    got = self._net("/v1/accounts", "POST", {"id": d.get("id"), "he": he, "en": word(d.get("en")) or he})
                    self.me = {"id": str(got["id"]), "key": str(got["key"])}
                    self._keep()                           # the key is said once: it is on the disk before anything else is asked
                new = {**self.me, "he": he, "en": word(d.get("en")) or he, "apps": [a for a in picked if isinstance(a, str)][:APPS] if isinstance(picked, list) else [], "door": d.get("door") or "", "published": True}
                self._say(new)
                self.me = new
            elif does == "hide" and self.me.get("key"):
                self.house, self.me = self._net("/v1/house", "DELETE"), {**self.me, "published": False}
            elif does == "leave" and self.me.get("key"):
                try:
                    self._net("/v1/accounts", "DELETE")
                except Refused as e:
                    if e.code != 401:                      # it was removed there already: here too, then
                        raise
                self.house, self.me, self.lost = {}, {}, False
            else:
                raise Refused("there is no such act here", 400)
            self._address()
        self.look()
        return self.state()

    # ── the network ──
    def _net(self, path: str, method: str = "GET", body=None) -> dict:
        key = self.me.get("key") or ""
        try:
            got = self.ask(self.url + path, method, body, "" if path == "/v1/city" else key)
        except Refused as e:
            if key and e.code == 401:
                self.lost = True
            raise
        if key and path != "/v1/city":
            self.lost = False
        return got

    def _say(self, me: dict) -> bool:
        """Our house, as he chose it → whether its apps could be said: not before the herd was read, and then the street keeps what it has."""
        rows, wants = front(self.herd()), me.get("apps") or []
        apps = [] if not wants else None if rows is None else [a for a in rows if a["he"] in wants][:APPS]
        self.house = self._net("/v1/house", "PUT", {"he": me["he"], "en": me["en"], "door": me.get("door") or "", **({} if apps is None else {"apps": apps})})
        return apps is not None

    def look(self) -> None:
        try:
            rows = self._net("/v1/city").get("houses")
            self.known, self.heard = [h for h in map(_house, rows if isinstance(rows, list) else []) if h], self.now()
        except Refused as e:
            print(f"skycity street: {self.url}: {e}", flush=True)

    def beat(self) -> float:
        """Once round: we are here, and who else is → seconds until the next."""
        if not self.url:
            return 3600
        whole = True
        with self.lock:
            if self.me.get("published"):
                try:
                    whole = self._say(self.me)
                    if self.number() != self._stands():
                        self._address()
                except Refused as e:                       # an account that was removed there stays off the street; the file is his to clear (`leave`)
                    print(f"skycity street: our house: {e}", flush=True)
        self.look()
        return BEAT if whole and self.now() - self.heard < BEAT else SOON

    def run(self) -> None:
        while True:
            try:
                wait = self.beat()
            except Exception as e:                         # noqa: BLE001 — a round that fell is the next one's work
                print(f"skycity street: {type(e).__name__}: {str(e)[:120]}", flush=True)
                wait = SOON
            time.sleep(wait)

    # ── what the world is told ──
    def neighbours(self) -> list[dict]:
        """The others, each on a plot of this world. A number is an organisation's everywhere; the plot under number 1 is this very
        building, so whoever has it, and whoever's number has no plot here, stands on the first that is free."""
        fresh = self.now() - self.heard < STALE
        rows = [h for h in self.known if h["id"] != self.me.get("id")]
        free = [s for s in SPOTS if s not in {h["plot"] for h in rows}]
        out = []
        for h in rows:
            at = h["plot"] if h["plot"] in SPOTS else free.pop(0) if free else 0
            if at:
                out.append({**h, "no": h["plot"], "plot": at, "up": h["up"] and fresh})
        return out
