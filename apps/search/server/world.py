"""world — the search as a place in Sky City (DGO-4674; the owner in dgo103, 40:45: «עמדת חיפוש תלת ממדית כזאת»).

`GET /.well-known/world.json` (world.v1, apps/skycity/giving.py says what it is). A search is one page, and it answers on whatever it
stands: one comes out of the lift before a wall one types on, there are places around it for whoever comes with him, and at the end the
wall of what is searched and how fresh each of it is. Nobody is asked who he is here, for there is nothing here but furniture: the page
itself asks, and shows each person what is his to find. Lengths are metres from the floor's middle: x to the lift, z to the south; t is
where a face looks, 0 south.
"""
from __future__ import annotations

WELL_KNOWN = "/.well-known/world.json"

PIECES = [{"id": "search", "he": "חיפוש בכל הלשכה", "en": "Search the whole DGO", "on": "wall", "path": "/"},
          {"id": "sources", "he": "מה מחפשים בו", "en": "What is searched", "on": "screen", "path": "/sources"}]
FLOOR = [
    {"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90},
    {"i": "desk", "p": "desk", "x": 12.4, "z": -5.2, "t": 90},
    {"i": "disc", "p": "disc", "x": 1.6, "z": 0},
    {"i": "search", "p": "wall", "x": -1.6, "z": 0, "t": 90, "path": "/", "name": "חיפוש בכל הלשכה"},
    {"i": "north", "p": "screen", "x": 2.2, "z": -4.4, "t": 0, "path": "/", "name": "חיפוש"},
    {"i": "south", "p": "screen", "x": 2.2, "z": 4.4, "t": 180, "path": "/", "name": "חיפוש"},
    {"i": "sources", "p": "wall", "x": -10.4, "z": 0, "t": 90, "path": "/sources", "name": "מה מחפשים בו"},
    *({"i": f"shelf-{side}{n}", "p": "shelf", "x": round(8.8 - 2.2 * n, 2), "z": z, "t": t} for side, z, t in (("n", -11.2, 0), ("s", 11.2, 180)) for n in range(11)),
    {"i": "read-n", "p": "sofa", "x": -5.8, "z": -7.4, "t": 0}, {"i": "read-s", "p": "sofa", "x": -5.8, "z": 7.4, "t": 180},
    {"i": "pot-n", "p": "pot", "x": 13.0, "z": 9.6}, {"i": "pot-s", "p": "pot", "x": -13.8, "z": -4.6}, {"i": "pot-w", "p": "pot", "x": -13.8, "z": 4.6},
]


def world() -> dict:
    return {"schema": "world.v1", "pieces": PIECES, "floor": FLOOR}
