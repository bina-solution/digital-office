"""museum — the floor of «עיצוב» in Sky City, and the screens it lends to every other floor (DGO-4700).

`GET /.well-known/world.json` (apps/skycity/giving.py says what it is): the app draws no furniture, it says on which piece of the
city's its screens hang. The floor is a museum of what the business designs: a visitor steps out of the lift, walks between walls
of screens, and a wall he touches opens here, on the wall, where he says what to change.

No screen is chosen by its name. The two halls are the first two projects (the products), each by the first screen of every
section it has; the walls in the middle are the projects whose screens were taken last. What was hidden, or has no picture,
does not hang. Lengths are metres from the floor's middle: x to the lift, z to the south; t is where a face looks, 0 south.
"""
from __future__ import annotations

import core

WELL_KNOWN, SCHEMA = "/.well-known/world.json", "world.v1"
LENT = 24                                                  # the most a floor takes of one app's own things
#: the walls of a hall, from the way in inwards: the large one, and the ones after it
NORTH = [("mural", 4.6, -11.0, 0), ("mural", -4.6, -11.0, 0), ("canvas", -12.6, -11.0, 0)]
SOUTH = [("mural", 4.6, 11.0, 180), ("mural", -4.6, 11.0, 180), ("canvas", -12.6, 11.0, 180)]
#: between the halls, back to back: one is seen by who comes in, its other side by who goes out
MIDDLE = [(1.2, 90), (0.8, 270), (-5.4, 90), (-5.8, 270), (-12.0, 90), (-12.4, 270)]


def _pics(store: core.Store, pid: str, keys: list[str]) -> list[str]:
    return [f"/f/thumb/{pid}/{k}" for k in keys if k and (store.place(pid, k) / "thumb.webp").is_file()]


def screens(store: core.Store, pid: str) -> list[dict]:
    """The project's own screens by their order, each with its computer's picture beside its telephone's: the first of every
    section, and then the rest. A mock or an old mark hangs only where there is nothing else."""
    by: dict[str, dict] = {}
    for f in sorted(store.frames(pid), key=lambda f: (f.get("kind") not in ("live", "site"), f.get("order", 0))):
        frame, _, profile = f["key"].partition("/")
        if not f.get("stale") and not f.get("made"):
            by.setdefault(frame, {"name": f.get("name") or frame, "section": f.get("section"), "keys": {}})["keys"][profile] = f["key"]
    out = []
    for s in by.values():
        keys = [s["keys"][p] for p in ("desktop", "phone") if p in s["keys"]] or list(s["keys"].values())[:2]
        pics = _pics(store, pid, keys)
        if pics:
            out.append({**s, "path": f"/{pid}/{keys[0]}", "pics": pics})
    seen: set = set()
    first = [s for s in out if s["section"] not in seen and not seen.add(s["section"])]
    first.sort(key=lambda s: len(s["pics"]) < 2)           # what is seen on a computer and on a telephone fills its wall
    return first + [s for s in out if s not in first]


def world(store: core.Store) -> dict:
    listed = store.listed()
    he = {p["id"]: (p.get("name") or {}).get("he") or p["id"] for p in listed}
    floor: list[dict] = [
        {"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90},
        {"i": "desk", "p": "desk", "x": 9.4, "z": -4.6, "t": 90},
        {"i": "about", "p": "sheet", "x": 3.4, "z": 3.9, "t": 100, "text": "מוזיאון העיצוב\nכל קיר הוא מסך של מוצר.\nנגיעה בקיר פותחת אותו כאן: שם מגיבים, משנים ומדייקים."},
    ]
    halls = [p["id"] for p in sorted(listed, key=lambda p: p.get("kind") != "product")[:2]]
    for pid, row in zip(halls, (NORTH, SOUTH)):
        side = "n" if row is NORTH else "s"
        turn = row[0][3]
        floor.append({"i": f"{side}-sign", "p": "sign", "x": 9.8, "z": row[0][2] * 0.98, "t": turn, "text": he[pid]})
        for n, (s, (piece, x, z, t)) in enumerate(zip(screens(store, pid), row)):
            floor.append({"i": f"{side}-{n}", "p": piece, "x": x, "z": z, "t": t, "path": s["path"], "name": s["name"][:60], "pics": s["pics"]})
        for n, x in enumerate((0, -9)):                    # between two walls, aside of the way one walks in by
            floor.append({"i": f"{side}-bench-{n}", "p": "longbench", "x": x, "z": -7.2 if row is NORTH else 7.2, "t": 0})
    pieces, faces = [], {}
    for p in sorted(listed, key=lambda p: p["at"], reverse=True):
        phone, desktop = p["cover"]
        pics = _pics(store, p["id"], [desktop, phone])
        app = store.project(p["id"]).get("app") or (p["id"] if p.get("kind") != "product" else "")
        if app and _pics(store, p["id"], [desktop]):       # how that app looks when it is open, the wide one first: every screen in the city that shows it shows this
            faces[app] = pics
        if pics:
            pieces.append({"id": p["id"][:41].lower(), "he": he[p["id"]][:60], "en": ((p.get("name") or {}).get("en") or p["id"])[:60], "on": "canvas", "path": f"/{p['id']}/{desktop or phone}", "pics": pics})
    for n, (s, (x, t)) in enumerate(zip([s for s in pieces if s["id"] not in halls], MIDDLE)):
        floor.append({"i": f"m-{n}", "p": "canvas", "x": x, "z": 0, "t": t, "path": s["path"], "name": s["he"], "pics": s["pics"]})
    floor += [{"i": f"pot-{n}", "p": "pot", "x": x, "z": z} for n, (x, z) in enumerate([(-16.4, -8.6), (-16.4, 8.6), (13.2, -11.0), (-2.2, 0), (-8.9, 0)])]
    return {"schema": SCHEMA, "pieces": pieces[:LENT], "floor": floor, "pictures": faces}
