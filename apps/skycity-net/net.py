"""net — who has a house in Sky City, and what is seen of it from the street (DGO-4702, msg 9269).

An ACCOUNT is an organisation: a name of its own, and a key only its own DGO holds (here is its hash). A HOUSE is what that DGO
chose to show: its name, whether it answers now, and, when it said so, names of its apps and its DOOR, the address of its own
console. A house stands in the city when two agreed: the organisation published it, and whoever runs the network opened it
(`Net.open`) as it was then, by its name and its door, so that nobody stands on the street in the name of a business that is not
his, or sends people to a door that is not its. A plot is a number on Cloud Boulevard and stays the organisation's.

What is inside a house never comes here. Whoever goes in signs in at that DGO's own console, which knows him or does not.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from pathlib import Path

ID = re.compile(r"[a-z][a-z0-9-]{1,30}")
ICON = re.compile(r"[a-z0-9-]{1,40}")
DOOR = re.compile(r"(?=.{4,120}$)[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)*\.(?!(localhost|local|lan|internal|home|test)/)[a-z]{2,}/[a-z0-9][a-z0-9.-]{0,60}")      # a console's host, and what its Sky City is called there
MOST, WAITING, APPS, PLOTS = 500, 100, 40, 999             # accounts · of them, ones nobody opened yet · apps on a front (street.js has 40 bays) · house numbers
UP, IDLE = 900, 3600                                       # seconds since a house was last heard of, and its lamps still burn · an account with nothing on it, never opened, is kept


class Wrong(ValueError):
    """What was asked cannot be; the words are for a person. `.code` is what HTTP says of it."""

    def __init__(self, words: str, code: int = 400):
        super().__init__(words)
        self.code = code


def _name(v, what: str) -> str:
    s = " ".join(v.split()) if isinstance(v, str) else ""
    if not s or len(s) > 60 or not s.isprintable():
        raise Wrong(f"{what} is not a name (1 to 60 letters)")
    return s


def _apps(v) -> list[dict]:
    if not isinstance(v, list) or len(v) > APPS:
        raise Wrong(f"`apps` is a list of up to {APPS}")
    out = []
    for a in v:
        if not isinstance(a, dict):
            raise Wrong("an app is {he, en, icon}")
        he = _name(a.get("he"), "an app's `he`")
        icon = a.get("icon")
        out.append({"he": he, "en": _name(a.get("en") or he, "an app's `en`"), "icon": icon if isinstance(icon, str) and ICON.fullmatch(icon) else ""})
    return out


def _door(v) -> str:
    if v and not (isinstance(v, str) and DOOR.fullmatch(v)):
        raise Wrong("`door` is <a console's public host>/<the name of Sky City there>, or nothing")
    return v or ""


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()       # a key is 32 random bytes: there is nothing to guess, and no salt is needed


def _opened(a: dict) -> bool:
    """It was opened, and is still what was opened: that name, and that door or none."""
    he, en, door = a.get("as") or (None, None, "")
    return (a["he"], a["en"]) == (he, en) and (a.get("house") or {}).get("door", "") in ("", door)


class Net:
    def __init__(self, file: Path, now=time.time):
        self.file, self.now, self.lock, self.seen = file, now, threading.RLock(), {}      # seen: when each house was last heard of; not kept, a beat brings it back
        try:
            self.of = json.loads(file.read_text(encoding="utf-8"))["accounts"]
        except FileNotFoundError:
            self.of = {}                                   # a street with nobody on it. A broken file stops the server: it is not «nobody»

    def _keep(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        part = self.file.with_suffix(".part")
        part.write_text(json.dumps({"accounts": self.of}, ensure_ascii=False, indent=1), encoding="utf-8")
        part.replace(self.file)

    def _one(self, aid) -> dict:
        a = self.of.get(aid) if isinstance(aid, str) else None
        if a is None:
            raise Wrong("there is no such account", 404)
        return a

    # ── an organisation's own acts ──
    def join(self, d: dict) -> dict:
        aid = d.get("id")
        if not isinstance(aid, str) or not ID.fullmatch(aid):
            raise Wrong("`id` is 2 to 31 of a-z, 0-9 and -, a letter first")
        he, key = _name(d.get("he"), "`he`"), secrets.token_urlsafe(32)
        en = _name(d.get("en") or he, "`en`")
        with self.lock:
            for k in [k for k, a in self.of.items() if not a.get("plot") and not a.get("house") and self.now() - a["made"] > IDLE]:
                del self.of[k]                             # it came and did nothing. Whoever published and waits is never pushed out by who comes after
            if aid in self.of:
                raise Wrong("this name is taken", 409)
            if len(self.of) >= MOST or sum(not a.get("plot") for a in self.of.values()) >= WAITING:
                raise Wrong("the city is full for now", 503)
            self.of[aid] = {"he": he, "en": en, "key": _hash(key), "made": int(self.now())}
            self._keep()
        return {"id": aid, "key": key}

    def who(self, authorization: str | None) -> str:
        """The account a key opens. Every key is compared, so the time it takes says nothing."""
        key = _hash(authorization[7:].strip()) if (authorization or "").startswith("Bearer ") else ""
        got = [aid for aid, a in list(self.of.items()) if hmac.compare_digest(a["key"], key)]
        if not got:
            raise Wrong("this key opens nothing here", 401)
        return got[0]

    def mine(self, aid: str) -> dict:
        a = self._one(aid)
        return {"id": aid, "he": a["he"], "en": a["en"], "door": (a.get("house") or {}).get("door", ""), "plot": a.get("plot"), "open": _opened(a), "published": bool(a.get("house"))}

    def publish(self, aid: str, d: dict) -> dict:
        """The house as it is now; `apps` or `door` that is not said stays as it was. The same call is the beat that keeps its lamps
        on, and the file is written only when something changed."""
        with self.lock:
            a = self._one(aid)
            was = a.get("house") or {}
            he = _name(d["he"], "`he`") if d.get("he") else a["he"]
            en = _name(d["en"], "`en`") if d.get("en") else a["en"] if he == a["he"] else he
            new = {"he": he, "en": en, "house": {"apps": _apps(d["apps"]) if "apps" in d else was.get("apps", []), "door": _door(d["door"]) if "door" in d else was.get("door", "")}}
            self.seen[aid] = self.now()
            if any(a.get(k) != v for k, v in new.items()):
                a.update(new)
                self._keep()
            return self.mine(aid)

    def hide(self, aid: str) -> dict:
        with self.lock:
            if self._one(aid).pop("house", None) is not None:
                self._keep()
            return self.mine(aid)

    def leave(self, aid: str) -> None:
        with self.lock:
            self._one(aid)
            del self.of[aid]
            self.seen.pop(aid, None)
            self._keep()

    # ── whoever runs the network ──
    def open(self, aid: str, plot: int | None = None) -> dict:
        with self.lock:
            a, taken = self._one(aid), {x.get("plot") for k, x in self.of.items() if k != aid}
            if plot is None:
                plot = a.get("plot") or next(n for n in range(1, PLOTS + 1) if n not in taken)
            if not 1 <= plot <= PLOTS or plot in taken:
                raise Wrong(f"number {plot} is taken, or is no number on the boulevard", 409)
            a.update({"plot": plot, "as": [a["he"], a["en"], (a.get("house") or {}).get("door", "")]})
            self._keep()
            return self.mine(aid)

    def close(self, aid: str) -> dict:
        with self.lock:
            self._one(aid).pop("as", None)
            self._keep()
            return self.mine(aid)

    def all(self) -> list[dict]:
        with self.lock:
            return [{**self.mine(aid), "made": a["made"], "up": self._up(aid)} for aid, a in self.of.items()]

    # ── what everybody sees ──
    def _up(self, aid: str) -> bool:
        return self.now() - self.seen.get(aid, 0) < UP

    def city(self) -> list[dict]:
        with self.lock:
            rows = [{"id": aid, "plot": a["plot"], "he": a["he"], "en": a["en"], "up": self._up(aid), "apps": a["house"]["apps"], "door": a["house"].get("door", "")}
                    for aid, a in self.of.items() if a.get("plot") and a.get("house") and _opened(a)]
        return sorted(rows, key=lambda r: r["plot"])
