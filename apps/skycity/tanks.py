"""tanks.py — what the DGO has and how much of it is taken, as every app that is in charge of a thing says it (msg 9469).

The owner, 2026-12-29, of the bar at the reception: tanks, grouped, for all the resources of the organisation; «היישום שאחראי על אותו
משאב יהיה אחראי לייצר את הדבר הזה». So nothing is measured here and no app is named: an app that is in charge of something says where it
is, `"tanks": "/.well-known/world-tanks.json"` in its world.json (giving.py), and there it answers

    {"tanks": [{"id": "hp-laptop", "he": "המחשב הלבן", "en": "White", "s": "ok | look | off | quiet", "path": "/c/local",
                "holds": [{"k": "memory", "he": "זיכרון", "en": "Memory", "unit": "byte", "of": 16000000000, "in": 9000000000}]}]}

One group is one owner of things: a computer, a plan at a model's provider. In a tank `of` is how much there is and `in` how much of it is
taken; with `"left": true`, `in` is how much is LEFT. `unit`: core, byte, percent, usd. `of` null is no end; `in` null is a thing that
does not say how much, and it is shown so. `why` is a line of the app's own, for whoever stands near.

Who asks gets what is known, and a round goes on behind him, only while somebody asks. A word older than OLD is no word. Two apps that speak
of the same thing (two DGOs of one herd, each with its «computers») are one group: the word with more in it stands.
"""
from __future__ import annotations

import http.client
import json
import math
import re
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

FRESH, OLD, MOST, EACH, FIRST = 25.0, 300.0, 32, 6, 4.0      # seconds a round stands · until a word is none · groups · tanks of one · how long the very first is waited for
SAYS, UNITS = ("ok", "look", "off", "quiet"), ("core", "byte", "percent", "usd")
ID, KIND, PATH = re.compile(r"[a-z0-9][a-z0-9.-]{0,60}"), re.compile(r"[a-z][a-z0-9-]{0,20}"), re.compile(r"/[^\s\\]{0,200}")


def _line(v, most: int) -> str:
    return " ".join(v.split())[:most] if isinstance(v, str) else ""


def _much(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v < 1e18 else None


def _tank(t) -> dict | None:
    if not isinstance(t, dict) or not isinstance(t.get("k"), str) or not KIND.fullmatch(t["k"]) or t.get("unit") not in UNITS or not _line(t.get("he"), 30):
        return None
    of, held = _much(t.get("of")), _much(t.get("in"))
    he = _line(t["he"], 30)
    return {"k": t["k"], "he": he, "en": _line(t.get("en"), 30) or he, "unit": t["unit"], "of": of or None, "in": min(held, of) if held is not None and of else held,
            **({"left": True} if t.get("left") is True else {})}


def groups(raw: bytes) -> list:
    """The app's answer as far as it is one: what is not a group is left out, and the rest is given."""
    try:
        rows = json.loads(raw)["tanks"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return []
    out, seen = [], set()
    for g in rows[:MOST] if isinstance(rows, list) else []:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or not ID.fullmatch(g["id"]) or g["id"] in seen or g.get("s") not in SAYS or not _line(g.get("he"), 40):
            continue
        seen.add(g["id"])
        he, why, path = _line(g["he"], 40), _line(g.get("why"), 90), g.get("path")
        out.append({"id": g["id"], "he": he, "en": _line(g.get("en"), 40) or he, "s": g["s"], "holds": [t for t in map(_tank, (g.get("holds") or [])[:EACH] if isinstance(g.get("holds"), list) else []) if t],
                    **({"why": why, "why_en": _line(g.get("why_en"), 90) or why} if why else {}), **({"path": path} if isinstance(path, str) and PATH.fullmatch(path) else {})})
    return out


class Tanks:
    def __init__(self, giving, open_):
        self.giving, self.open, self.lock, self.busy, self.at = giving, open_, threading.Lock(), False, -1e9
        self.known: dict = {}                              # an app → (when it answered, its groups)

    def _ask(self, row) -> None:
        app, base, path = row
        try:
            with self.open(urllib.request.Request(base + path, headers={"Accept": "application/json"}), timeout=20) as r:
                self.known[app] = (time.monotonic(), groups(r.read(200_000)))
        except (OSError, http.client.HTTPException, ValueError):
            pass                                           # its last word stands for OLD seconds, and then it has none

    def _round(self, rows: list) -> None:
        try:
            with ThreadPoolExecutor(6, thread_name_prefix="tanks") as pool:
                list(pool.map(self._ask, rows))
            self.at = time.monotonic()
        finally:
            self.busy = False

    def look(self) -> dict:
        self.giving.look()
        rows = [(app, self.giving.base[app], v[0]["tanks"]) for app, v in list(self.giving.known.items()) if v[0] and v[0].get("tanks") and self.giving.base.get(app)]
        now = time.monotonic()
        with self.lock:
            due = bool(rows) and not self.busy and (now - self.at > FRESH or any(app not in self.known for app, *_ in rows) and now - self.at > 5)
            if due:
                self.busy = True
        if due:
            first = not self.known                         # asked before the round goes out: one quick answer is not yet what everybody says
            try:
                t = threading.Thread(target=self._round, args=(rows,), name="tanks", daemon=True)
                t.start()
                if first:
                    t.join(FIRST)
            except RuntimeError:                           # no thread to be had this moment: asked with the next question
                self.busy = False
        now, best = time.monotonic(), {}
        for app, _base, _path in sorted(rows):
            at, got = self.known.get(app, (-1e9, []))
            for g in got if now - at < OLD else []:
                was = best.get(g["id"])
                if was is None or len(g["holds"]) > len(was["holds"]):
                    best[g["id"]] = {**g, "app": app}
        return {"tanks": list(best.values())[:MOST], "asking": not self.giving.whole or any(app not in self.known for app, *_ in rows)}
