"""people.py — whose desks stand in the gallery (DGO-4670).

The gallery is the place of the DGO's people: everybody who came into the world has a desk of his own there, and whoever is in it
now sits at it. Nothing is asked of another app: the sign-in door names each person to this app (`dgo.person`), and an open page
asks for the world every five seconds, so being here is having asked a moment ago. Whoever of them guests.py sees on another app
of ours sits at his desk too, and not with the guests. A desk is his for a month after he was last here, which is also how somebody
who came by a link for one day leaves no desk behind for ever. The DGO's agent has the reception.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

FILE = Path(os.environ.get("SKYCITY_BUILT", "/built")) / "people"      # not a place somebody built in: those end with .json (built.py)
AGENTS = frozenset(os.environ.get("SKYCITY_AGENT_PERSON", "azaria").split(","))
DESKS = 10                                                 # as many as stand in the row (static/world/start.js ROW)
HERE, KEPT, WRITE = 25.0, 30 * 86400.0, 3600.0             # seconds after his last word that he is here · that his desk is his · between two writings of the same


def short(name: str) -> str:
    return name.split("@")[0].strip()


class People:
    def __init__(self, file: Path = FILE, clock=time.time):
        self.file, self.clock, self.lock, self.rows, self.saved = file, clock, threading.Lock(), None, {}

    def _held(self) -> dict:
        if self.rows is None:
            try:
                got = json.loads(self.file.read_text(encoding="utf-8"))
                self.rows = {str(n): {"desk": int(r["desk"]), "last": float(r["last"])} for n, r in got.items() if 0 <= int(r["desk"]) < DESKS}
            except FileNotFoundError:
                self.rows = {}
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:      # a broken list is an empty gallery, and not a closed world
                print(f"skycity people: {type(e).__name__}: {str(e)[:100]}", flush=True)
                self.rows = {}
        return self.rows

    def _keep(self) -> None:
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            half = self.file.with_suffix(".half")
            half.write_text(json.dumps(self.rows, ensure_ascii=False), encoding="utf-8")
            half.replace(self.file)
        except OSError as e:
            print(f"skycity people: not kept: {type(e).__name__}", flush=True)

    def came(self, name: str, on: str = "") -> None:
        """He asked for the world now, with a phone, a tablet or a computer (`on`). The first time, a desk is found for him: a free
        one, or that of whoever has been away longest."""
        if not name or short(name) in AGENTS:
            return
        with self.lock:
            rows, now = self._held(), self.clock()
            for n in [n for n, r in rows.items() if now - r["last"] > KEPT]:
                del rows[n]
            row = rows.get(name)
            if row is None:
                free = sorted(set(range(DESKS)) - {r["desk"] for r in rows.values()})
                if not free:
                    away = min(rows, key=lambda n: rows[n]["last"])
                    if now - rows[away]["last"] <= HERE:
                        return                             # ten are here at once: the eleventh walks about
                    free = [rows.pop(away)["desk"]]
                row = rows[name] = {"desk": free[0], "last": now}
                self.saved.pop(name, None)
            row.update(last=now, on=on)
            if now - self.saved.get(name, 0) > WRITE:
                self.saved[name] = now
                self._keep()

    def told(self, you: str, guests: list) -> tuple:
        """Everybody's desk but the asker's own (his is «My desk», and it is the page that sets it), and the guests who have none."""
        with self.lock:
            now = self.clock()
            rows = sorted(((n, dict(r)) for n, r in self._held().items() if now - r["last"] <= KEPT), key=lambda o: o[1]["desk"])
        at, desks = {short(g["who"]): g for g in reversed(guests) if g.get("who")}, []
        for n, r in rows:
            here, g = now - r["last"] <= HERE, at.get(short(n))
            if n != you:
                desks.append({"name": short(n), "desk": r["desk"], "here": here or g is not None, "on": r.get("on", ""), "ago": int(now - r["last"]), **({"g": g} if g and not here else {})})
        seated = {short(n) for n, _r in rows}
        return desks, [g for g in guests if not g.get("who") or short(g["who"]) not in seated]
