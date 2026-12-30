"""showroom — the floor of «מוצרים» in Sky City: a shop where the products lie on tables and are tried (DGO-4700).

`GET /.well-known/world.json` (apps/skycity/giving.py says what it is). A product has a side of the floor: its name on the wall,
long tables before it, and on every table the apps the product says it is made of (`show`, products/<id>.json), each on a
laptop with its telephone beside it. A device he touches is the app itself, open and working: a shop where nothing is a picture.
What a device shows before that, the city knows by itself; an app this DGO does not have is left out there, and its place is
bare. A product somebody added on the screen has its name and its wall as any other.

Lengths are metres from the floor's middle: x to the lift, z to the south; t is where a face looks, 0 south.
"""
from __future__ import annotations

WELL_KNOWN, SCHEMA = "/.well-known/world.json", "world.v1"
TOP = 0.92                                                 # the height of the core's display table (static/world/pieces.js)
BAYS = (3.0, -5.8, -13.2)                                  # the middles of a side's tables, from the way in inwards; who comes out of the lift has room before the first
TABLE = 4                                                  # apps on one table: two to each of its long sides


def _table(side: str, bay: int, x: float, z: float, apps: list[str]) -> list[dict]:
    """A table and what lies on it: a laptop and a telephone of each app, two apps to whoever stands on either side."""
    out = [{"i": f"{side}-table-{bay}", "p": "counter", "x": x, "z": z, "t": 0}]
    for n, app in enumerate(apps):
        near = n < 2                                       # the first two look at the way through the floor, the others at the wall
        face = 1 if (z < 0) == near else -1                # to the south, or to the north
        at = x + (-0.95 if n % 2 == 0 else 0.95) * face
        for what, off in (("laptop", -0.16), ("handset", 0.24)):
            out.append({"i": f"{side}-{bay}-{n}-{what}", "p": what, "x": round(at + off * face, 2), "z": round(z + 0.34 * face, 2), "y": TOP, "t": 0 if face > 0 else 180, "app": app})
    return out


def world(products: list[dict]) -> dict:
    products = sorted(products, key=lambda p: -len(p.get("show") or []))      # who has the most to try stands on the side one sees first
    floor: list[dict] = [{"i": "name", "p": "plaque", "x": -16.8, "z": 0, "t": 90}, {"i": "desk", "p": "desk", "x": -12.4, "z": 0, "t": 90}]
    pieces = []
    for p in products:
        name = p["name"]["he"]
        pieces.append({"id": p["id"][:41].lower(), "he": name[:60], "en": p["name"]["en"][:60], "on": "wall", "path": f"/{p['id']}"})
    for p, (side, wall, z, t) in zip(products, (("n", -11.0, -5.8, 0), ("s", 11.0, 5.8, 180))):
        show = [a for a in p.get("show") or [] if isinstance(a, str)]
        words = "\n".join(w for w in (p["name"]["he"], p.get("line") or "") if w)
        floor.append({"i": f"{side}-wall-0", "p": "mural", "x": BAYS[0], "z": wall, "t": t, "text": words[:400]})
        for n, (x, piece) in enumerate(zip(BAYS[1:], ("mural", "canvas")), 1):
            if len(show) >= n:
                floor.append({"i": f"{side}-wall-{n}", "p": piece, "x": x, "z": wall, "t": t, "app": show[n - 1]})
        for n, x in enumerate(BAYS):
            if show[n * TABLE:(n + 1) * TABLE]:
                floor += _table(side, n, x, z, show[n * TABLE:(n + 1) * TABLE])
    floor += [{"i": f"tree-{n}", "p": "olive", "x": x, "z": 0} for n, x in enumerate((1.5, -4.2))]
    floor += [{"i": f"bench-{n}", "p": "bench", "x": x, "z": z, "t": 0} for n, (x, z) in enumerate([(1.5, 1.5), (1.5, -1.5), (-4.2, 1.5), (-4.2, -1.5)])]
    return {"schema": SCHEMA, "pieces": pieces[:24], "floor": floor}
