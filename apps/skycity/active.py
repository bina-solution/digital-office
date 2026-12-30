"""active.py — who is at an app now (DGO-4678): the person who has it open, and the agent who did something in it in the last ten minutes.

An app's desk says who is at it only when something here saw it:

    an agent   ran the app's own verb (`dgo <app> …`) in a conversation this world reads anyway (app.py); the hour is the step's own.
               What he ran is not told, only in which app. Working ON an app's files is not being at it, and neither is writing its name.
    a person   has it open on a screen of this world, or has it open in the console the world stands in: his own page says so with its
               question (`at=<id>~<seconds ago>`), and it is told under the name the sign-in door gave, never one the page gives.
               Whoever guests.py knows by name on an app of ours is at it too.

Only an app of the herd has a name here (the registry's), so a page cannot write a word of its own on anybody's desk.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from desk import outside
from people import AGENTS, short

REGISTRY = Path(os.environ.get("SKYCITY_REGISTRY_DIR", "/registry"))
WITHIN, OPEN, KNOWN = 600.0, 6, 120.0                      # seconds one is still said to be at it · apps one page may name · seconds the registry is not read again
VERB = re.compile(r"(?:^|[\s;&|(/])dgo ([a-z][a-z0-9-]{1,40})(?=[\s;&|)]|$)", re.M)
QUOTED = re.compile(r"""'[^']*'|"(?:\\.|[^"\\])*"|(?:^|(?<=\s))#[^\n]*""", re.M)      # words, another computer's command, a remark: he ran none of them here
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}")


def names(office: str, registry: Path = REGISTRY) -> dict:
    """An app → what it is called on a desk of the herd (neighbours.py): `<alias>.<office>`, or its alias alone on this DGO."""
    out: dict = {}
    try:
        if office:
            rows = []
            for p in sorted(registry.glob(f"remote.{office}.*.json")):
                try:
                    rows.append(json.loads(p.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    continue                               # one that is being written now is read the next time
        else:
            rows = json.loads((registry / "office.apps.json").read_text(encoding="utf-8"))["apps"]
        for d in rows:
            if isinstance(d, dict) and d.get("alias") and d.get("app"):
                his = f"{d['alias']}.{office}" if office else str(d["alias"])
                if d["alias"] == d["app"]:
                    out[d["app"]] = his                    # of an app with two doors, the one that has its name
                out.setdefault(d["app"], his)
                out.setdefault(d["alias"], his)            # and a person says the name he sees
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"skycity active: the registry did not say what the apps are called ({type(e).__name__})", flush=True)
    return out


def when(e: dict) -> float:
    """The step's own hour, or 0 for a step that has none: it is then not known to be new."""
    try:
        return datetime.fromisoformat(str(e.get("at") or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class Active:
    def __init__(self, office: str = "", registry: Path = REGISTRY, clock=time.time):
        self.office, self.registry, self.clock, self.lock = office, registry, clock, threading.Lock()
        self.did: dict = {}                                # an app → a conversation → when it last did something in it
        self.open: dict = {}                               # a person → an app → when he was last at it, on whichever of his devices
        self.called: dict = {}                             # a DGO → (when its apps were read, an app → its name on a desk)

    def _names(self, office: str) -> dict:
        now, (at, was) = self.clock(), self.called.get(office, (-1e9, {}))
        if now - at > KNOWN:
            self.called[office] = now, names(office, self.registry) or was
        return self.called[office][1]

    # ── the agents ──
    def read(self, sid: str, events: list) -> None:
        """What a conversation did, read off the same events its desk is read of."""
        now, called = self.clock(), self._names(self.office)
        for e in events:
            if e.get("type") != "tool.call" or not isinstance(e.get("args"), dict) or not isinstance(e["args"].get("command"), str):
                continue
            at = min(when(e), now)
            if now - at > WITHIN:
                continue
            for verb in VERB.findall(QUOTED.sub("''", outside(e["args"]["command"][:20000]))):
                if verb in called:
                    with self.lock:
                        of = self.did.setdefault(called[verb], {})
                        of[sid] = max(at, of.get(sid, 0.0))

    # ── the people ──
    def came(self, name: str, at: str = "") -> None:
        """A person's page asked for the world, and said what he has open: `drive.hp-laptop~0,mail~240`, the seconds since he was at it."""
        if not name or short(name) in AGENTS:
            return
        now = self.clock()
        with self.lock:
            mine = self.open.setdefault(name, {})
            for part in at.split(",")[:OPEN]:
                app, _, ago = part.partition("~")
                if ID.fullmatch(app) and re.fullmatch(r"\d{0,3}", ago):
                    mine[app] = max(now - int(ago or 0), mine.get(app, 0.0))
            for n in list(self.open):
                self.open[n] = {a: t for a, t in self.open[n].items() if now - t <= WITHIN}
                if not self.open[n]:
                    del self.open[n]

    def told(self, you: str, guests: list, herd: list | None) -> dict:
        """{an app: who is at it, the nearest first}: {"who", "ago"} a person, {"n", "ago"} the agent, in n conversations. The app is one that
        stands on a desk: whatever else a page said is told to nobody."""
        now, out = self.clock(), {}
        stands = {a["id"] for h in herd or [] for a in h["apps"]}
        with self.lock:
            for app, of in list(self.did.items()):
                for sid in [s for s, at in of.items() if now - at > WITHIN]:
                    del of[sid]
                if of:
                    out.setdefault(app, []).append({"n": len(of), "ago": int(now - max(of.values()))})
                else:
                    del self.did[app]
            seen = {(app, n): at for n, apps in self.open.items() for app, at in apps.items()}
        for g in guests:
            top = (g.get("pages") or [{}])[0]              # the page before him, which `app` is of: one that opened, and not a door that refused him or a file
            if not g.get("who") or not g.get("app") or short(g["who"]) in AGENTS or top.get("did", "page") != "page" or "ago" not in top:
                continue
            of = g.get("of") or ""
            key = (self._names(of).get(g["app"]) or (f"{g['app']}.{of}" if of else g["app"]), g["who"])
            seen[key] = max(now - top["ago"], seen.get(key, 0.0))
        rows: dict = {}                                    # by the name that is written: one person has a long one at the door and a short one in the edge's log
        for (app, n), at in seen.items():
            if now - at <= WITHIN:
                of = rows.setdefault(app, {}).setdefault(short(n), {"who": short(n), "ago": WITHIN})
                of["ago"] = min(of["ago"], int(now - at))
                if n == you:
                    of["you"] = True
        for app, of in rows.items():
            out.setdefault(app, []).extend(of.values())
        return {app: sorted(at, key=lambda r: (r["ago"], "n" in r)) for app, at in out.items() if app in stands}
