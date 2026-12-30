"""station.py — the computers as one walks among them in Sky City (DGO-4674; the owner in dgo103, 40:24: «ואז אני רואה ממש את
כל אחד מהמחשבים שיש בזה»).

    GET /.well-known/world.json     world.v1 (apps/skycity/giving.py): a cabinet for every computer, its own page on it (`/c/<where>`),
                                    and the hall they stand in
    GET /.well-known/world-now.json how each of them stands now: {"now": {<piece>: {"s", "he", "en"}}}
    GET /.well-known/world-tanks.json the same computers as tanks (msg 9469): what each has of cores, memory, disk and a graphics
                                    card, and how much of it is taken. Our own alone, never a client's; one that is mostly off
                                    by its nature (`other`) is there while it answers

Which computers there are is the herd's own list (herd.py), and how each stands is what its row on this app's screen reads: nothing is
measured for the world. `s` says what a light shows: ok, look (nearly full or working hard), off (it does not answer), quiet (it is
linked, and gives nobody its measurements). Whoever asks gets what is known; a round of asking goes on behind it, one at a time and only
while somebody asks, so a computer that is asleep holds nobody up.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

WELL_KNOWN, NOW, TANKS = "/.well-known/world.json", "/.well-known/world-now.json", "/.well-known/world-tanks.json"
MOST, FRESH, FIRST = 24, 25.0, 8.0                         # computers on a floor · seconds a round stands · how long the very first answer is waited for
FULL = 90                                                  # per cent, from which one is told to look
SAFE = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")


def _own(directory: str) -> list:
    """What this computer is called ([Hebrew, English…], the compiler's agent-context.json): «this computer» is no name for somebody who
    stands elsewhere. Unnamed, it goes by its office's id."""
    try:
        with open(os.path.join(directory, "agent-context.json"), encoding="utf-8") as f:
            names = json.load(f)["where"]["names"]
        return [str(n) for n in names if isinstance(n, str) and n.strip()]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


class Station:
    def __init__(self, herd, phone=lambda body: body):
        self.herd, self.phone, self.lock, self.busy = herd, phone, threading.Lock(), False
        self.known: dict = {}
        self.holds: dict = {}                              # a computer → its tanks, of the same round
        self.at = 0.0

    def rows(self) -> list:
        own, out, herd = _own(self.herd.dir), [], self.herd.named()
        for c in self.herd.computers():
            if not SAFE.fullmatch(c["where"]):
                continue
            he, en = (c["label"], c.get("label_en")) if not c["local"] else (own[0] if own else herd[c["office"]].capitalize() if c["office"] in herd else c["office"], own[1] if len(own) > 1 else "")
            out.append({**c, "id": "pc-" + c["where"], "he": he[:60], "en": (en or he)[:60]})
        order = {"base": 0, "extra": 1, "other": 2}        # ours first, by how much hangs on them, and then those of clients
        return sorted(out, key=lambda c: order.get(c.get("tier") or "", 3))[:MOST]

    def world(self) -> dict:
        rows = self.rows()
        pieces = [{"id": c["id"], "he": c["he"], "en": c["en"], "on": "phone" if c.get("kind") == "phone" else "rack", "path": f"/c/{c['where']}"} for c in rows]
        floor = [{"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90}, {"i": "desk", "p": "desk", "x": 12.4, "z": -5.2, "t": 90},
                 {"i": "all", "p": "wall", "x": -9.6, "z": 0, "t": 90, "path": "/", "name": "כל המחשבים"}]
        for n, c in enumerate(rows):                       # an aisle of cabinets, one side and the other, and past twelve a second row behind each
            line, south = divmod(n, 2)
            back, place = divmod(line, 6)
            floor.append({"i": c["id"], "p": "rack", "x": round(8.6 - 3.0 * place, 2), "z": (3.6 + 4.2 * back) * (1 if south else -1), "t": 180 if south else 0, "path": f"/c/{c['where']}", "name": c["he"]})
        floor += [{"i": f"pot-{n}", "p": "pot", "x": x, "z": z} for n, (x, z) in enumerate([(13.0, 9.8), (13.0, -9.8), (-15.6, 9.8), (-15.6, -9.8)])]
        floor += [{"i": f"see-{n}", "p": "longbench", "x": -12.6, "z": z, "t": 90} for n, z in enumerate((-6.4, 6.4))]
        return {"schema": "world.v1", "now": NOW, "tanks": TANKS, "pieces": pieces, "floor": floor}

    # ── how each stands ──
    def one(self, c: dict) -> dict:
        if c.get("kind") == "phone":
            code, body, _ = self.herd.get(c["where"], "phone", "api/status", ttl=20.0, timeout=9.0)
            if code != 200:
                return {"s": "off", "he": "לא עונה", "en": "not answering"}
            level = self.phone(body).get("battery")
            told = isinstance(level, (int, float)) and not isinstance(level, bool)
            self.holds[c["id"]] = tanks_of(body.get("status") if isinstance(body, dict) and isinstance(body.get("status"), dict) else body)
            return {"s": "look" if told and level < 15 else "ok", "he": f"עונה · סוללה {level:.0f}%" if told else "עונה", "en": f"answers · battery {level:.0f}%" if told else "answers"}
        tried = False
        for service, path in (("machine", "api/overview"), ("security", "api/host/overview")):
            if not c["gives"].get(service):
                continue
            code, body, _ = self.herd.get(c["where"], service, path, {"brief": 1}, ttl=20.0, timeout=9.0)
            tried = tried or code != 404
            if code == 200 and isinstance(body, dict):
                self.holds[c["id"]] = tanks_of(body)
                return self.says(body)
        return {"s": "off", "he": "לא עונה", "en": "not answering"} if tried else {"s": "quiet", "he": "מקושר, בלי מדידות", "en": "linked, not measured"}

    @staticmethod
    def says(body: dict) -> dict:
        def per(*keys):
            v = body
            for k in keys:
                v = v.get(k) if isinstance(v, dict) else None
            return round(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

        read = [("מעבד", "processor", per("cpu", "percent")), ("זיכרון", "memory", per("memory", "percent")), ("דיסק", "disk", per("storage", "root", "percent"))]
        had = [r for r in read if r[2] is not None]
        return {"s": "look" if any(v >= FULL for _h, _e, v in had) else "ok", "he": " · ".join(["עובד", *(f"{h} {v}%" for h, _e, v in had)]), "en": " · ".join(["working", *(f"{e} {v}%" for _h, e, v in had)])}

    def round(self) -> None:
        try:
            rows = self.rows()

            def ask(c: dict) -> None:
                try:
                    got = self.one(c)
                except Exception as e:                     # noqa: BLE001 — one computer's strange answer is its own
                    print(f"station: {c['where']}: {type(e).__name__}", flush=True)
                    got = {"s": "off", "he": "לא עונה", "en": "not answering"}
                self.known[c["id"]] = got
            with ThreadPoolExecutor(8, thread_name_prefix="station") as pool:
                list(pool.map(ask, rows))
            for gone in set(self.known) - {c["id"] for c in rows}:
                self.known.pop(gone, None)
            for gone in set(self.holds) - {k for k, v in self.known.items() if v["s"] in ("ok", "look")}:
                self.holds.pop(gone, None)                 # what a computer that stopped answering had is no measurement
            self.at = time.time()
        finally:
            self.busy = False

    def now(self) -> dict:
        with self.lock:
            due = not self.busy and time.time() - self.at > FRESH
            if due:
                self.busy = True
        if due:
            t = threading.Thread(target=self.round, name="station", daemon=True)
            t.start()
            if not self.at:
                t.join(FIRST)
        return {"now": dict(self.known)}

    # ── what each has, and how much of it is taken ──
    def tanks(self) -> dict:
        """Of the herd's own computers — the offices herd.yaml names, never a client's — and in a DGO that is no herd's, of this one.
        One the herd counts on (`base`, `extra`) is there when it is silent too, and says so; any other is there while it answers."""
        now, rows, herd = self.now()["now"], self.rows(), self.herd.named()
        out = []
        for c in rows:
            if not (c["local"] or c["office"] in herd):
                continue
            s, holds, counted = (now.get(c["id"]) or {}).get("s"), self.holds.get(c["id"]) or [], c["local"] or c.get("tier") in ("base", "extra")
            if s is None or not counted and (s == "off" or s == "quiet" and c.get("tier")):
                continue
            out.append({"id": herd.get(c["office"], c["office"]), "he": c["he"], "en": c["en"], "s": s, "path": f"/c/{c['where']}", "holds": holds})
        return {"tanks": out}


def tanks_of(body) -> list:
    """What a computer's own measurements say it has: cores and how many of them work, memory, the disk, a graphics card's own
    memory. A thing it does not measure is no tank. Where the office runs inside Windows its own disk is a file that can grow to a
    size the computer does not have, so the tank is the drive that file lies on."""
    def at(*keys):
        v = body
        for k in keys:
            v = v.get(k) if isinstance(v, dict) else None
        return v

    def num(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e18 else None

    out = []
    cores, busy = num(at("cpu", "cores")), num(at("cpu", "percent"))
    if cores and busy is not None:
        out.append({"k": "cpu", "he": "ליבות", "en": "Cores", "unit": "core", "of": cores, "in": round(cores * min(busy, 100) / 100, 1)})
    disk = ("storage", "windows") if num(at("storage", "windows", "total")) else ("storage", "root")
    for k, he, en, where in (("memory", "זיכרון", "Memory", ("memory",)), ("disk", "אחסון", "Storage", disk), ("gpu", "כרטיס מסך", "Graphics", ("gpu",))):
        total, used = num(at(*where, "total")), num(at(*where, "used"))
        if total and used is not None:
            out.append({"k": k, "he": he, "en": en, "unit": "byte", "of": total, "in": min(used, total)})
    return out
