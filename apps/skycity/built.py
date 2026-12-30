"""built.py — what people built in the world, kept (DGO-4701, msg 9269).

A place is the city, or one app's floor, and it is one file: the list of what stands there (static/world/build.js says what a
record is) and a version. Whoever saves says which version he built on; when somebody else saved meanwhile his is refused with
what stands now, so nobody's work is written over by a page that did not see it. The ten versions before are kept beside it.
A record is checked for its form alone: which pieces there are is the page's business, and one it does not know is not drawn.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
from pathlib import Path

ROOT = Path(os.environ.get("SKYCITY_BUILT", "/built"))
PLACE = re.compile(r"city|floor/[A-Za-z0-9][A-Za-z0-9_-]{0,60}")
MOST, BACK = 200, 10                                       # things in one place · versions kept behind the one that stands
FORM = {"i": re.compile(r"[A-Za-z0-9:._-]{1,120}"), "p": re.compile(r"[a-z][a-z0-9-]{0,30}"), "app": re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,90}"),
        "path": re.compile(r"/[^\s\\]{0,300}"), "name": re.compile(r"[^\n\r]{1,60}"), "text": re.compile(r"[\s\S]{1,400}")}
SPAN = {"x": 400.0, "z": 400.0, "y": 60.0, "t": 360.0}
PICS = 3                                                   # pictures side by side on one thing's face


class Wrong(ValueError):
    """Not a place, or not a list of things."""


class Late(Exception):
    """Somebody saved this place meanwhile; `.now` is what stands there."""

    def __init__(self, now: dict):
        super().__init__("somebody else built here meanwhile")
        self.now = now


def record(d) -> dict:
    if not isinstance(d, dict):
        raise Wrong("a thing is not a record")
    out = {}
    for k, form in FORM.items():
        v = d.get(k)
        if v is None and k not in ("i", "p"):
            continue
        if not isinstance(v, str) or not form.fullmatch(v):
            raise Wrong(f"a thing's `{k}` is not one")
        out[k] = v
    pics = d.get("pics")                                   # addresses of pictures inside the app it holds, drawn on its face
    if pics is not None:
        if not isinstance(pics, list) or not 1 <= len(pics) <= PICS or not all(isinstance(p, str) and FORM["path"].fullmatch(p) for p in pics):
            raise Wrong("a thing's `pics` are not addresses in an app")
        out["pics"] = list(pics)
    for k, most in SPAN.items():
        v = d.get(k, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or abs(v) > most:
            raise Wrong(f"a thing's `{k}` is out of the world")
        out[k] = round(v, 2)
    return out


class Built:
    def __init__(self, root: Path = ROOT):
        self.root, self.lock, self.held = root, threading.Lock(), None      # held: every place's version, read once

    def _file(self, at: str) -> Path:
        if not PLACE.fullmatch(str(at)):
            raise Wrong("no such place")
        return self.root / (at.replace("/", "~") + ".json")

    def _read(self, file: Path) -> dict:
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"v": 0, "pieces": [], "known": []}
        return {"v": int(d["v"]), "pieces": list(d["pieces"]), "known": list(d.get("known") or [])}

    def marks(self) -> dict:
        """{place: version} of every place somebody built in: a page brings only what is newer than what it has."""
        with self.lock:
            if self.held is None:
                held = {}
                for p in sorted(self.root.glob("*.json")) if self.root.is_dir() else []:
                    try:
                        held[p.stem.replace("~", "/")] = self._read(p)["v"]
                    except (OSError, ValueError, KeyError, TypeError) as e:      # one broken file is one place, not the world
                        print(f"skycity built: {p.name}: {type(e).__name__}: {str(e)[:100]}", flush=True)
                self.held = held
            return dict(self.held)

    def get(self, at: str) -> dict:
        return self._read(self._file(at))

    def shows(self, app: str, path: str) -> bool:
        """Does a thing somebody left standing show this picture of that app."""
        for at in self.marks():
            try:
                if any(r.get("app") == app and path in r.get("pics", ()) for r in self.get(at)["pieces"]):
                    return True
            except (OSError, ValueError, KeyError, TypeError, AttributeError):      # the broken place said so already (`marks`)
                continue
        return False

    def put(self, at: str, v, pieces, known) -> dict:
        file = self._file(at)
        if not isinstance(pieces, list) or len(pieces) > MOST:
            raise Wrong(f"more than {MOST} things in one place")
        rows = [record(d) for d in pieces]
        if len({r["i"] for r in rows}) != len(rows):
            raise Wrong("two things of one name")
        if not isinstance(known, list) or len(known) > MOST or not all(isinstance(k, str) and FORM["app"].fullmatch(k) for k in known):
            raise Wrong("`known` is not a list of apps")
        self.marks()
        with self.lock:
            now = self._read(file)
            if v != now["v"]:
                raise Late(now)
            new = {"v": now["v"] + 1, "pieces": rows, "known": known}
            self.root.mkdir(parents=True, exist_ok=True)
            if now["v"]:
                back = self.root / "back"
                back.mkdir(exist_ok=True)
                (back / f"{file.stem}.{now['v']}.json").write_bytes(file.read_bytes())
                (back / f"{file.stem}.{now['v'] - BACK}.json").unlink(missing_ok=True)
            half = file.with_suffix(".half")
            half.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
            half.replace(file)
            self.held[at] = new["v"]
            return new
