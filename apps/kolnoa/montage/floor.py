"""floor — «קולנוע»'s own floor in Sky City, and the studio's things it gives to build with anywhere (DGO-4700, msg 9269).

`GET /.well-known/world.json` (apps/skycity/giving.py says what it is): the newest film on a screen as big as a wall with rows
of seats before it, three sets that stand ready (a talk, a green screen, a table for a product), and the library: a wall to a
film, its own frames on it, and a touch plays it there. Nothing is named here but the furniture: the films are the ones that
are finished (`kind: master` in a render's record), the newest first, those of one subject together.

`shapes` are the things only a studio has, drawn out of the world's own materials, so that they stand in its light and in its
night as everything else: lengths in metres round the thing's own middle, its face to +z.

Lengths on the floor are metres from its middle: x to the lift, z to the south; t is where a face looks, 0 south, 90 east.
"""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

import om

WELL_KNOWN, SCHEMA = "/.well-known/world.json", "world.v1"
POSTERS = om.WORK / "posters"
ONE = threading.Lock()                                     # one frame is taken at a time: the studio's work is the renders
BARE: dict[str, int] = {}                                  # a film no frame came out of, and when it was written: not tried again until it changes


def _legs(mat: str, top: float, out: float, r: float = 0.016) -> list:
    return [["tube", mat, 0, top, 0, round(x * out, 3), 0, round(z * out, 3), r, 6] for x, z in ((0, -1), (0.87, 0.5), (-0.87, 0.5))]


def _soft(y: float) -> list:
    """A soft light on its stand: the lit side leans down to whoever sits before it."""
    return [*_legs("steel", 0.9, 0.42), ["tube", "steel", 0, 0.85, 0, 0, y, 0, 0.014, 8], ["box", "black", 0, y - 0.3, 0.02, 0.96, 0.72, 0.16, 0, 0, 0.3], ["box", "glow", 0, y - 0.25, 0.12, 0.88, 0.64, 0.02, 0, 0, 0.3]]


def _seat(x: float) -> list:
    return [["box", "book3", x, 0.36, 0.06, 0.52, 0.12, 0.5], ["box", "book3", x, 0.42, -0.24, 0.52, 0.62, 0.12, 0, 0, -0.14], ["box", "black", x, 0, -0.02, 0.1, 0.37, 0.3]]


def _cans(y: float, n: int, seed: int) -> list:
    """A row of film cans on a board, some on their side and some in piles."""
    out, x = [], -1.02
    for i in range(n):
        k = (i * 7 + seed) % 5
        if k < 3:
            out.append(["tube", ("duct", "steel", "black")[k], round(x, 3), round(y + 0.17, 3), -0.15, round(x + 0.045, 3), round(y + 0.17, 3), -0.15, 0.17, 18])
            x += 0.062
        else:
            for j in range(k):
                out.append(["tube", ("duct", "steel")[j % 2], round(x + 0.17, 3), round(y + j * 0.05, 3), -0.13, round(x + 0.17, 3), round(y + 0.044 + j * 0.05, 3), -0.13, 0.16, 18])
            x += 0.37
        if x > 0.86:
            break
    return out


SHAPES = [
    {"id": "kolnoa-camera", "he": "מצלמת אולפן", "en": "Studio camera", "w": 0.9, "d": 1.0, "h": 1.72, "holds": "app",
     "make": [*_legs("black", 1.22, 0.46, 0.02), ["tube", "steel", 0, 1.18, 0, 0, 1.3, 0, 0.05, 12], ["box", "black", 0, 1.3, -0.04, 0.2, 0.26, 0.46], ["tube", "black", 0, 1.43, 0.18, 0, 1.43, 0.42, 0.075, 18, 0.09],
              ["tube", "duct", 0, 1.43, 0.41, 0, 1.43, 0.425, 0.078, 18], ["box", "black", 0, 1.56, 0, 0.05, 0.05, 0.3], ["box", "black", 0.17, 1.44, -0.12, 0.02, 0.13, 0.2, 0.5], ["box", "book3", 0.06, 1.565, 0.17, 0.03, 0.03, 0.02],
              ["tube", "steel", -0.08, 1.24, -0.2, -0.14, 1.1, -0.62, 0.012, 6]]},
    {"id": "kolnoa-light", "he": "פנס רך", "en": "Soft light", "w": 1.0, "d": 0.8, "h": 2.5, "make": _soft(2.1)},
    {"id": "kolnoa-boom", "he": "מיקרופון על זרוע", "en": "Boom microphone", "w": 0.8, "d": 0.8, "h": 2.4,
     "make": [*_legs("black", 0.8, 0.4), ["tube", "steel", 0, 0.75, 0, 0, 2.1, 0, 0.014, 8], ["tube", "steel", 0, 2.05, -0.5, 0, 2.38, 1.3, 0.011, 6], ["tube", "black", 0, 2.38, 1.24, 0, 2.2, 1.42, 0.032, 12], ["box", "black", 0, 1.92, -0.6, 0.1, 0.16, 0.1]]},
    {"id": "kolnoa-green", "he": "מסך ירוק", "en": "Green screen", "w": 6.2, "d": 0.4, "h": 3.9, "make": [["box", "leaf", 0, 0, 0, 6, 3.7, 0.04], ["box", "leaf", 0, -0.06, 0.12, 6, 0.3, 0.03, 0, 0, 0.75], *[["box", "steel", s * 3.05, 0, -0.03, 0.06, 3.9, 0.06] for s in (-1, 1)], ["box", "steel", 0, 3.74, -0.03, 6.16, 0.06, 0.06]]},
    {"id": "kolnoa-sweep", "he": "רצפה ירוקה", "en": "Green floor", "flat": True, "w": 6, "d": 3.4, "h": 0.02, "make": [["box", "leaf", 0, 0.004, 0, 6, 0.012, 3.4]]},
    {"id": "kolnoa-stool", "he": "שרפרף", "en": "Stool", "w": 0.42, "d": 0.42, "h": 0.72, "make": [["tube", "walnut", 0, 0.68, 0, 0, 0.72, 0, 0.19, 20], *_legs("black", 0.69, 0.2, 0.013)]},
    {"id": "kolnoa-director", "he": "כיסא במאי", "en": "Director's chair", "w": 0.66, "d": 0.56, "h": 0.96,
     "make": [["box", "black", 0, 0.47, 0.02, 0.5, 0.03, 0.42], ["box", "black", 0, 0.7, -0.2, 0.5, 0.2, 0.02], *[["beam", "wood", s * 0.27, 0.02, z, -s * 0.27, 0.48, z, 0.03, 0.03] for s in (-1, 1) for z in (-0.18, 0.2)], *[["box", "wood", s * 0.28, 0.66, 0, 0.05, 0.03, 0.46] for s in (-1, 1)], *[["box", "wood", s * 0.28, 0.47, -0.2, 0.03, 0.48, 0.03] for s in (-1, 1)]]},
    {"id": "kolnoa-seats", "he": "שורת מושבי קולנוע", "en": "A row of cinema seats", "w": 2.6, "d": 0.8, "h": 1.05, "make": [*[p for i in range(4) for p in _seat(-0.96 + i * 0.64)], *[["box", "black", -1.28 + i * 0.64, 0.3, 0, 0.07, 0.32, 0.46] for i in range(5)]]},
    {"id": "kolnoa-projector", "he": "מקרן", "en": "Projector", "w": 0.7, "d": 0.9, "h": 1.95, "holds": "app",
     "make": [*_legs("steel", 1.05, 0.42), ["box", "black", 0, 1.05, 0, 0.24, 0.3, 0.44], ["tube", "duct", 0, 1.22, 0.2, 0, 1.22, 0.36, 0.05, 16], ["tube", "glow", 0, 1.22, 0.355, 0, 1.22, 0.362, 0.04, 16], *[["tube", "duct", 0.02, y, z, 0.06, y, z, 0.21, 22] for y, z in ((1.6, 0.14), (1.6, -0.3))], ["box", "steel", 0, 1.34, -0.08, 0.03, 0.28, 0.5]]},
    {"id": "kolnoa-reels", "he": "ארון סרטים", "en": "Film archive", "w": 2.3, "d": 0.42, "h": 2.3, "holds": "app",
     "make": [*[["box", "walnut", s * 1.13, 0, 0, 0.04, 2.3, 0.4] for s in (-1, 1)], ["box", "walnut", 0, 0, -0.18, 2.24, 2.3, 0.03], *[["box", "walnut", 0, y, 0, 2.24, 0.035, 0.4] for y in (0.08, 0.6, 1.12, 1.64, 2.26)], *[p for n, y in enumerate((0.115, 0.635, 1.155, 1.675)) for p in _cans(y, 14, n * 3)]]},
    {"id": "kolnoa-rig", "he": "מצלמה מעל שולחן", "en": "Overhead camera", "w": 2.6, "d": 0.5, "h": 2.4,
     "make": [*[["box", "steel", s * 1.24, 0, 0, 0.05, 2.36, 0.05] for s in (-1, 1)], *[["box", "steel", s * 1.24, 0, 0, 0.05, 0.05, 0.5] for s in (-1, 1)], ["box", "steel", 0, 2.32, 0, 2.53, 0.05, 0.05], ["box", "black", 0, 2.06, 0, 0.2, 0.26, 0.2], ["tube", "black", 0, 2.07, 0, 0, 1.92, 0, 0.07, 16, 0.08], ["box", "glow", 0.7, 2.24, 0, 0.6, 0.02, 0.2], ["box", "glow", -0.7, 2.24, 0, 0.6, 0.02, 0.2]]},
    {"id": "kolnoa-sweeper", "he": "רקע לבן לשולחן", "en": "White table backdrop", "small": True, "w": 2.2, "d": 0.9, "h": 1.0, "make": [["box", "white", 0, 0, 0.05, 2.2, 0.008, 0.8], ["box", "white", 0, 0.1, -0.42, 2.2, 0.9, 0.008], ["box", "white", 0, -0.02, -0.36, 2.2, 0.17, 0.008, 0, 0, -0.75]]},
    {"id": "kolnoa-clapper", "he": "קלאפר", "en": "Clapperboard", "small": True, "holds": "app", "w": 0.34, "d": 0.12, "h": 0.32,
     "make": [["box", "black", 0, 0, 0, 0.32, 0.22, 0.015, 0, 0, -0.2], ["box", "white", 0, 0.225, -0.047, 0.32, 0.03, 0.017, 0, 0, -0.2], ["box", "black", -0.005, 0.262, -0.05, 0.32, 0.03, 0.017, 0, 0.12, -0.2], *[["box", "white", -0.11 + i * 0.09, 0.264 + (-0.11 + i * 0.09) * 0.12, -0.049, 0.035, 0.028, 0.02, 0, 0.12, -0.2] for i in range(3)]]},
    {"id": "kolnoa-marquee", "he": "שלט קולנוע", "en": "Marquee", "holds": "both", "small": True, "w": 6.3, "d": 0.5, "h": 1.2, "face": {"w": 5.8, "h": 0.9, "y": 0.6, "z": 0.232},
     "make": [["box", "black", 0, 0, 0, 6.2, 1.2, 0.44], *[["box", "glow", 0, y, 0.226, 6.1, 0.03, 0.012] for y in (0.04, 1.13)], *[["box", "glow", s * 3.04, 0.04, 0.226, 0.03, 1.12, 0.012] for s in (-1, 1)]]},
]

THINGS = [("camera", "kolnoa-camera", "/pipelines"), ("projector", "kolnoa-projector", "/renders"), ("archive", "kolnoa-reels", "/renders"), ("clapper", "kolnoa-clapper", "/renders")]


def films() -> list[dict]:
    """The finished films by subject, the newest subject first: {title, files}. A film with no record of its own is not one."""
    by: dict[str, dict] = {}
    for f in sorted(om.RENDERS.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict) and d.get("kind") == "master":
            by.setdefault(str(d.get("ref") or f.stem), {"title": str(d.get("title") or f.stem), "files": []})["files"].append(f)
    return list(by.values())


def poster(stem: str) -> Path | None:
    """A frame of a film, taken once and kept beside the store's renders; None when there is no such film, or no frame in it."""
    f = om.RENDERS / f"{stem}.mp4"
    if "/" in stem or not f.is_file():
        return None
    out, written = POSTERS / f"{stem}.webp", f.stat().st_mtime_ns
    there = lambda: out.is_file() and out.stat().st_mtime_ns >= written
    if there():                                            # what is there never waits for one that is being taken
        return out
    if BARE.get(stem) == written or not ONE.acquire(timeout=15):      # one at a time; who waited too long asks again later
        return None
    try:
        if there():
            return out
        POSTERS.mkdir(parents=True, exist_ok=True)
        part = POSTERS / f".{stem}.part.webp"
        for at in ("12", "4", "0"):                        # past the opening; a shorter film gives an earlier frame
            part.unlink(missing_ok=True)                   # half a frame of a time that was cut off is not this one's
            r = subprocess.run(["nice", "ffmpeg", "-y", "-v", "error", "-ss", at, "-i", str(f), "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-quality", "82", str(part)], capture_output=True, timeout=120)
            if r.returncode == 0 and part.is_file() and part.stat().st_size:
                part.replace(out)
                return out
        BARE[stem] = written
        return None
    finally:
        ONE.release()


def _shown(film: dict) -> dict:
    return {"path": f"/film/{film['files'][0].stem}", "name": film["title"][:60], "pics": [f"/posters/{f.stem}.webp" for f in film["files"][:2]]}


def posters() -> None:
    """The frames the floor shows, before anybody comes to it."""
    for film in films():
        for p in _shown(film)["pics"]:
            try:
                poster(p.split("/")[-1].removesuffix(".webp"))
            except (OSError, subprocess.SubprocessError) as e:
                print(f"[kolnoa] no frame of {p}: {e}", flush=True)


def world() -> dict:
    made = films()
    at = lambda i, p, x, z, t=0, **more: {"i": i, "p": p, "x": x, "z": z, "t": t, **more}
    screen = _shown(made[0]) if made else {"text": "עוד אין סרטים"}
    floor = [
        # the cinema: the whole wall one sees as he comes out of the lift
        at("screen", "mural", -16.6, 0, 90, **screen), at("marquee", "kolnoa-marquee", -16.6, 0, 90, y=5.9, text="קולנוע"),
        *[at(f"seats-{r}-{s}", "kolnoa-seats", -9.4 + r * 1.5, s * 1.55, 270) for r in range(3) for s in (-1, 1)],
        at("projector", "kolnoa-projector", -4.4, 0, 270, path="/renders"), at("desk", "desk", 1.6, 0.4, 90),
        # a talk: two chairs before a timber wall
        *[at(f"talk-wall-{n}", "slats", x, -11.2) for n, x in enumerate((7.4, 10.4))], at("talk-rug", "rug", 8.9, -8.8), at("talk-low", "low", 8.9, -9.2),
        at("talk-a", "armchair", 7.4, -9, 50), at("talk-b", "armchair", 10.4, -9, 310), at("talk-pot", "pot", 12.6, -10.8),
        at("talk-light-a", "kolnoa-light", 6.2, -6.4, 145), at("talk-light-b", "kolnoa-light", 11.8, -6.4, 215), at("talk-cam-a", "kolnoa-camera", 8.2, -5, 172, path="/pipelines"), at("talk-cam-b", "kolnoa-camera", 9.8, -5, 188, path="/pipelines"),
        at("talk-boom", "kolnoa-boom", 12.4, -8.6, 270), at("talk-sign", "sign", 13.6, -5.4, 0, text="סט שיחה"),
        # a green screen
        at("green", "kolnoa-green", -0.6, -11.1), at("green-floor", "kolnoa-sweep", -0.6, -9.2), at("green-stool", "kolnoa-stool", -0.6, -9),
        at("green-light-a", "kolnoa-light", -3.6, -6.8, 140), at("green-light-b", "kolnoa-light", 2.4, -6.8, 220), at("green-cam", "kolnoa-camera", -0.6, -5.2, 180, path="/pipelines"), at("green-chair", "kolnoa-director", 0.8, -4.6, 180),
        at("green-sign", "sign", 3.9, -5.4, 0, text="מסך ירוק"),
        # a table for a product, seen from above: what lies on it is this DGO's
        *[at(f"table-wall-{n}", "partition", x, -11.2) for n, x in enumerate((-11.4, -8.4))], at("table", "counter", -9.9, -8.6), at("table-back", "kolnoa-sweeper", -9.9, -8.6, y=0.92), at("table-laptop", "laptop", -10.2, -8.4, y=0.93, path="/renders"), at("table-clapper", "kolnoa-clapper", -8.5, -8.2, 330, y=0.92, path="/renders"),
        at("table-rig", "kolnoa-rig", -9.9, -8.6), at("table-light", "kolnoa-light", -13.2, -7.4, 110), at("table-cam", "kolnoa-camera", -9.4, -5.4, 184, path="/pipelines"), at("table-sign", "sign", -6.6, -5.4, 0, text="שולחן מוצר"),
        # the library: a wall to a film
        *[at(f"film-{n}", "canvas", x, 11.1, 180, **_shown(f)) for n, (x, f) in enumerate(zip((4.6, -0.8, -6.2, -11.6), made[1:]))],
        *[at("film-4", "canvas", 16.7, 2.6, 270, **_shown(f)) for f in made[5:6]],
        *[at(f"library-bench-{n}", "longbench", x, 7.7) for n, x in enumerate((-0.8, -6.2))],
        at("archive-0", "kolnoa-reels", 16.4, -3.7, 270, path="/renders"), at("archive-1", "kolnoa-reels", 16.4, -6.2, 270, path="/renders"), at("archive-sign", "sign", 16.2, -1.4, 270, path="/renders", name="כל הסרטים"),
    ]
    names = {s["id"]: s for s in SHAPES}
    pieces = [{"id": i, "he": names[on]["he"], "en": names[on]["en"], "on": on, "path": path} for i, on, path in THINGS]
    pieces += [{"id": f.get("files")[0].stem[:41].lower().replace("_", "-").strip("-"), "he": f["title"][:60], "en": f["title"][:60], "on": "canvas", **{k: v for k, v in _shown(f).items() if k != "name"}} for f in made[:16]]
    return {"schema": SCHEMA, "shapes": SHAPES, "pieces": pieces, "floor": floor}
