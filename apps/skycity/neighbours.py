"""neighbours.py — who is in number 1 of Cloud Boulevard: every DGO of this herd (DGO-4576; msg 9269).

A herd is one organisation and has ONE building, whatever number of computers it runs on. So the herd's DGOs are never houses
beside each other: they are all inside number 1, and what each brings is the apps it gives. A house on another plot is another
organisation's, and stands only when it agreed to be seen; until that can be said there is none, and the plots are free.
A DGO is TRUE or he is not there: he is in `herd.offices.json`, his apps are what he gives over the link
(`remote.<office>.<alias>.json`, written by the compiler; this DGO's own from `office.apps.json`), and he is `up` when one of
those apps answers now. Another organisation's DGO is in the registry too, and nothing of it leaves this file.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

REGISTRY = Path(os.environ.get("SKYCITY_REGISTRY_DIR", "/registry"))
FRESH, DOORS = 60.0, 3                                     # seconds one knock is good · how many of his apps are knocked on before he is out


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _app(d: dict, office: str) -> dict:
    alias = str(d.get("alias") or "")
    return {"id": f"{alias}.{office}" if office else alias, "name": str(d.get("name") or alias), "name_en": str(d.get("name_en") or alias), "icon": str(d.get("icon") or "")[:40]}


def herd(registry: Path = REGISTRY, inside: str = "") -> list[dict]:
    """The herd as the registry has it, before anybody knocked. `inside`: the DGO whose people work here; empty, this one."""
    names = _read(registry / "herd.offices.json").get("offices") or {}
    known = {n: k for k, v in names.items() for n in [k, *((v or {}).get("aliases") or [])]}
    far: dict[str, dict] = {}
    for p in sorted(registry.glob("remote.*.json")):
        d = _read(p)
        r = d.get("remote") or {}
        name = known.get(str(r.get("office") or ""))
        if not name:
            continue
        o = far.setdefault(name, {"office": r["office"], "label": r.get("label") or {}, "commit": str(r.get("commit") or "")[:9], "apps": [], "doors": []})
        if (d.get("module") or {}).get("kind") and d.get("alias"):
            o["apps"].append(_app(d, r["office"]))
        base = str((d.get("door") or {}).get("base") or "")
        if base.startswith("http"):
            o["doors"].append((base.rstrip("/"), str((d.get("door") or {}).get("host") or "")))
    own = [_app(a, "") for a in _read(registry / "office.apps.json").get("apps") or [] if a.get("alias")]
    version, me = _read(registry / "version.json"), known.get(inside or "", "")
    away = [n for n in names if n not in far and n != me]  # one of these is this DGO: the registry has no word that says which
    stem = str(version.get("branch") or "").removesuffix("-dgo")
    mine = away[0] if len(away) == 1 else known.get(stem) or (next((n for n in away if n.startswith(stem)), "") if stem else "")
    if own and mine in away:
        far[mine] = {"office": "", "label": {}, "commit": str(version.get("commit") or "")[:9], "apps": own, "doors": []}
    out = []
    for name in names:                                     # by the herd's own list, whoever is linked now
        o = far.get(name)
        if not o:
            continue
        label = o["label"]
        out.append({"id": name, "home": name == (me or mine), "he": str(label.get("he") or name), "en": str(label.get("en") or name), "here": not o["office"],
                    "commit": o["commit"], "apps": o["apps"], "doors": o["doors"]})
    return out


def knock(base: str, host: str = "", seconds: float = 4) -> bool:
    """Any answer is an answer: a door that refuses is a DGO that is up."""
    u = urlsplit(base)
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=seconds)
    try:
        c.request("GET", "/healthz", headers={"Host": host} if host else {})
        return c.getresponse().status < 502                # 502-504 is the link's own word that nobody is behind it
    except (OSError, http.client.HTTPException):
        return False
    finally:
        c.close()


class Herd:
    """Knocked on at most once a minute, and only while somebody looks; the reader never waits for a DGO that is off."""

    def __init__(self, inside: str = "", registry: Path = REGISTRY, knock=knock):
        self.inside, self.registry, self.knock = inside, registry, knock
        self.held, self.at, self.busy, self.lock = (None, ""), 0.0, False, threading.Lock()      # held: the list and its key, always of one moment

    def look(self) -> list | None:
        """None until the first knock was answered: not known yet is not «nobody»."""
        with self.lock:
            if time.time() - self.at > FRESH and not self.busy:
                self.busy = True
                threading.Thread(target=self._again, daemon=True).start()
        return self.held[0]

    def told(self, known: str) -> dict:
        """What a page is told: the list, or only its key when the page has that very list already."""
        self.look()
        rows, key = self.held
        return {"herd": None if known and known == key else rows, "herd_key": key}

    def _again(self) -> None:
        try:
            rows = self.now()
            self.held = rows, hashlib.sha1(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:10]
        except Exception as e:                             # noqa: BLE001 — the herd is told as it was last known
            print(f"skycity herd: {type(e).__name__}: {str(e)[:120]}", flush=True)
        finally:
            self.at, self.busy = time.time(), False

    def now(self) -> list:
        rows = herd(self.registry, self.inside)
        with ThreadPoolExecutor(8) as pool:
            asked = [[pool.submit(self.knock, *d) for d in n["doors"][:DOORS]] for n in rows]
            for n, doors in zip(rows, asked):
                n["up"] = n["here"] or any([d.result() for d in doors])
                del n["doors"]
        return rows
