"""The page and the world's files, as a phone gets them (DGO-4599).

The first screen is one answer: the page carries its own style and the list of what it still has to bring, so it says what
happens before a single module has arrived. The files are read and packed once, at the start, and stand at an address that
names the VERSION they belong to:

    /static/<version>/<file>    kept by the phone for good — the next visit asks for the page and for what is true now
    /static/<other version>/…   410: the app was updated while this phone was still loading, and the page opens again
    /static/<file>              the plain address, asked again by its tag
"""
from __future__ import annotations

import gzip
import hashlib
import json
import mimetypes
import re
from pathlib import Path

STYLE = """document.write('<link rel="stylesheet" href="' + window.SKY_ROOT + 'static/app.css">');"""      # the page's own line, for a page that is opened without this server
LIST = '<script type="application/json" id="load-list">{}</script>'
PAGE = {"index.html", "app.css"}                    # already in the page
LIGHT = {"baked/light.bin", "baked/floor.webp"}       # the first picture is lit by them, so they come with the modules
LATER = {"world/land.js", "world/dwelling.js", "world/country.js",                       # brought when the country is entered
         "world/mien.js", "body.js", "body-moves.js", "body-model.js",                    # when somebody first speaks to Azaria
         "world/earth.js", "vendor/earth-tiles.min.js",                                   # when the land is left upwards, for the whole Earth
         "world/stations.js",                                                             # what an app's station is made of, with the pieces
         "world/tanks.js",                                                                # what the DGO has, on the bar, once the world stands
         "world/leave.js",                                                                # the doors of who is deleted and who is archived
         "world/sound.js",                                                                # when a person asks to hear the world
         "world/start.js",                                                                # his own desk, up in the gallery, and the flight that ends at it
         "world/map.js", "world/chart.js", "world/paths.js",                              # where he is, and the way to what he marks: the world stands before it
         "world/active.js",                                                               # who is at an app now, over its desk
         "world/lies.js", "world/terrace.js",                                             # what lies on the desks: they stand without it for a moment; and where the guests sit, once there is one
         "world/there.js", "world/build.js", "world/pieces.js", "world/workshop.js",      # over another place of the Earth; what people built, once the world stands, and when somebody builds
         "world/address.js",                                                              # a neighbour's card, and our own house on the street of all
         "world/telling.js",                                                              # a guest's card, and what Azaria says on a tour
         "world/ar.js", "world/nest.js", "world/scan.js"}                                # on a telephone that puts the DGO in a room; and when a person's own room is scanned or entered
VERSION = re.compile(r"^[0-9a-f]{16}$")
FOR_GOOD, ASK = "private, max-age=31536000, immutable", "no-cache"


class Shelf:
    """Every answer is (status, headers, body): app.py hands it over, a test reads it with no server."""

    def __init__(self, root: Path):
        self.files, sums = {}, hashlib.sha256()
        for p in sorted(p for p in root.rglob("*") if p.is_file()):
            name, raw = p.relative_to(root).as_posix(), p.read_bytes()
            packed = gzip.compress(raw, 9, mtime=0)
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            self.files[name] = (raw, packed if len(packed) < 0.9 * len(raw) else None, "text/javascript" if name.endswith(".js") else kind)
            sums.update(f"{name}\0{len(raw)}\0".encode() + raw)
        self.version = sums.hexdigest()[:16]
        text = {n: self.files[n][0].decode("utf-8") for n in PAGE}
        html = text["index.html"]
        for part in (STYLE, LIST, "</head>"):
            if html.count(part) != 1:
                raise ValueError(f"index.html holds «{part[:40]}» {html.count(part)} times, not once")
        brings = {n: len(f[0]) for n, f in self.files.items() if (n.endswith(".js") and n not in LATER) or n in LIGHT}
        listed = json.dumps({"at": f"static/{self.version}/", "files": brings})
        self.html = html.replace(STYLE, "").replace("</head>", f"<style>\n{text['app.css']}</style>\n</head>").replace(LIST, LIST.replace("{}", listed))

    def page(self) -> tuple:
        return 200, {"cache-control": ASK, "content-type": "text/html; charset=utf-8"}, self.html.encode("utf-8")

    def file(self, path: str, accept: str = "", tag: str = "") -> tuple:
        first, _, rest = path.partition("/")
        dated = bool(VERSION.match(first))
        if dated and first != self.version:
            return 410, {"cache-control": "no-store", "content-type": "text/plain"}, b"another version of the world stands here now"
        found = self.files.get(rest if dated else path)
        if found is None:
            return 404, {"cache-control": "no-store", "content-type": "text/plain"}, b"no such file"
        raw, packed, kind = found
        mine = f'"{self.version}"'
        headers = {"cache-control": FOR_GOOD if dated else ASK, "etag": mine, "vary": "Accept-Encoding"}
        if tag and mine in tag:
            return 304, headers, b""
        headers["content-type"] = kind if not kind.startswith("text/") else f"{kind}; charset=utf-8"
        if packed and "gzip" in accept.lower():
            return 200, {**headers, "content-encoding": "gzip"}, packed
        return 200, headers, raw
