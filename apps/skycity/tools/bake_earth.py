"""bake_earth.py — what the Earth of Sky City is made of, beside its tiles: python3 tools/bake_earth.py <sources dir> <places.sqlite>

Into static/baked: `earth-names.json` (the countries and the large towns, as they are written on the globe), `stars.bin` (every star an
eye can see), `moon.webp`, `night.webp` (the lights of the towns), `day.webp` (the whole Earth, small: what lies under the tiles). Into <places.sqlite>: every town of five thousand people and more,
under every name it has, for the search (earth.py). Run on the Dell; it needs Pillow. The sources, in one directory:

    countries50.json  ne_50m_admin_0_countries.geojson          Natural Earth, public domain (github.com/nvkelso/natural-earth-vector)
    places.json       ne_10m_populated_places.geojson           the same
    cities5000.zip    download.geonames.org/export/dump         GeoNames, CC BY 4.0
    bsc5.dat.gz       tdc-www.harvard.edu/catalogs              the Yale Bright Star Catalogue, 5th edition
    moon.jpg          svs.gsfc.nasa.gov/4720                    NASA's Moon (LRO), public domain
    night.jpg         BlackMarble_2016_01deg.jpg                NASA Earth Observatory, public domain
    day/3-X-Y.webp    tiles.mapterhorn.com/imagery/3/X/Y.webp   NASA's Blue Marble, public domain; all 64
"""
import gzip
import io
import json
import math
import sqlite3
import struct
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from country import plain  # noqa: E402

FROM, OUT, DATA = Path(sys.argv[1]), Path(sys.argv[2]), HERE / "static/baked"
HOME = {"IL", "PS"}                                        # the country's own file answers for these, down to the house (country.py)
hebrew = lambda s: any("א" <= c <= "ת" for c in s)      # noqa: E731


def features(name):
    return [f["properties"] for f in json.loads((FROM / name).read_text(encoding="utf-8"))["features"]]


# ── the names on the globe ──
lands = [(p["NAME_HE"] or p["NAME_EN"] or p["NAME"], p["NAME_EN"] or p["NAME"], p["LABEL_X"], p["LABEL_Y"], int(p["POP_EST"] or 0), p["ISO_A2_EH"], float(p["MIN_LABEL"] or 5)) for p in features("countries50.json")]
towns = [(p["NAME_HE"] or p["NAME_EN"] or p["NAME"], p["NAME_EN"] or p["NAME"], p["LONGITUDE"], p["LATITUDE"], int(p["POP_MAX"] or 0), p["ISO_A2"], int(p["SCALERANK"])) for p in features("places.json")]
named = sorted((t for t in towns if t[4] > 60000 or t[6] < 6), key=lambda t: (t[6], -t[4]))[:3200]
DATA.joinpath("earth-names.json").write_text(json.dumps({
    "lands": [[he, en, round(x, 2), round(y, 2), round(least, 1), cc if len(cc) == 2 and cc.isalpha() else ""] for he, en, x, y, _, cc, least in sorted(lands, key=lambda a: (a[6], -a[4]))],
    "towns": [[he, en, round(x, 3), round(y, 3), rank] for he, en, x, y, _, _, rank in named]}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# ── the stars: where (right ascension, declination, J2000), how bright, what colour ──
sky = []
for row in gzip.decompress((FROM / "bsc5.dat.gz").read_bytes()).decode("latin-1").splitlines():
    try:
        ra = (int(row[75:77]) + int(row[77:79]) / 60 + float(row[79:83]) / 3600) * 15
        dec = (int(row[84:86]) + int(row[86:88]) / 60 + int(row[88:90]) / 3600) * (-1 if row[83] == "-" else 1)
        light, tint = float(row[102:107]), float(row[109:114].strip() or 0.6)
    except ValueError:
        continue                                           # fourteen of its entries are novae and clusters, with no place
    if light <= 6.2:
        sky.append((light, ra, dec, tint))
sky.sort()
DATA.joinpath("stars.bin").write_bytes(b"".join(struct.pack("<HhBB", round(ra / 360 * 65535), round(dec / 90 * 32767), round((light + 1.6) * 30), round(min(2.05, max(-0.4, tint)) * 100 + 40)) for light, ra, dec, tint in sky))

# ── two pictures ──
from PIL import Image  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
for name, size, much in (("moon", (1024, 512), 82), ("night", (4096, 2048), 62)):
    if (FROM / f"{name}.jpg").is_file():
        with Image.open(FROM / f"{name}.jpg") as im:
            b = io.BytesIO()
            im.convert("L" if name == "night" else "RGB").resize(size, Image.LANCZOS).save(b, "WEBP", quality=much, method=6)
            DATA.joinpath(f"{name}.webp").write_bytes(b.getvalue())

if (FROM / "day").is_dir():                                # Mercator's tiles laid out by degrees, a row at a time; the poles past 85° are the last row
    whole = Image.new("RGB", (4096, 4096))
    for x in range(8):
        for y in range(8):
            with Image.open(FROM / "day" / f"3-{x}-{y}.webp") as im:
                whole.paste(im.convert("RGB"), (x * 512, y * 512))
    flat = Image.new("RGB", (4096, 2048))
    for row in range(2048):
        lat = math.radians(max(-85, min(85, 90 - (row + 0.5) / 2048 * 180)))
        flat.paste(whole.crop((0, y := min(4095, int((1 - math.asinh(math.tan(lat)) / math.pi) / 2 * 4096)), 4096, y + 1)), (0, row))
    b = io.BytesIO()
    flat.resize((2048, 1024), Image.LANCZOS).save(b, "WEBP", quality=80, method=6)
    DATA.joinpath("day.webp").write_bytes(b.getvalue())

# ── every town, for the search ──
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.unlink(missing_ok=True)
db = sqlite3.connect(OUT)
db.executescript("CREATE TABLE place(id INTEGER PRIMARY KEY, kind, he, en, cc, lon REAL, lat REAL, people INTEGER, land); CREATE TABLE alias(key, id INTEGER);")
said, known, n = {}, {}, 0
for he, en, x, y, people, cc, _ in lands:
    said[cc] = " ".join({plain(he), plain(en), cc.lower()})
    n += 1
    db.execute("INSERT INTO place VALUES(?,?,?,?,?,?,?,?,?)", (n, "land", he, en, cc, x, y, people, said[cc]))
    db.executemany("INSERT INTO alias VALUES(?,?)", {(plain(a), n) for a in (he, en) if a})
for he, en, x, y, _, cc, _ in towns:
    if hebrew(he):
        known.setdefault((cc, plain(en)), []).append((x, y, he))
with zipfile.ZipFile(FROM / "cities5000.zip") as z:
    for line in z.read("cities5000.txt").decode("utf-8").splitlines():
        c = line.split("\t")
        if c[8] in HOME:
            continue
        x, y, also = float(c[5]), float(c[4]), [a for a in c[3].split(",") if a]
        mine = next((h for a in {plain(c[1]), plain(c[2])} for hx, hy, h in known.get((c[8], a), []) if abs(hx - x) + abs(hy - y) < 0.7), "") or next((a for a in also if hebrew(a)), "")
        n += 1
        db.execute("INSERT INTO place VALUES(?,?,?,?,?,?,?,?,?)", (n, "town", mine, c[1], c[8], x, y, int(c[14] or 0), said.get(c[8], c[8].lower())))
        db.executemany("INSERT INTO alias VALUES(?,?)", {(k, n) for k in {plain(a) for a in [c[1], c[2], mine, *also]} if k and len(k) < 60})
db.execute("CREATE INDEX by_key ON alias(key)")
db.commit()
db.execute("VACUUM")
db.close()
print({"lands": len(lands), "named": len(named), "stars": len(sky), "places": n, "bytes": OUT.stat().st_size, **{f.name: f.stat().st_size for f in map(DATA.joinpath, ("earth-names.json", "stars.bin", "moon.webp", "night.webp", "day.webp")) if f.is_file()}})
