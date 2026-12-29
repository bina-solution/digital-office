"""«זהות» is the one place the business is defined (DGO-2048): /api/brand answers the WHOLE contract
(brand_fields.CORE) from the active versions, whatever blueprint an office applied; the slots it lacks are
created at start (definitions only); `missing` names what holds nothing; a contract slot's plan says the products
read it live; and the blueprint generator takes its brand map from the same table.

    python3 apps/digital-assets/tests/test_brand.py       (in the app's image: it needs requests + PyYAML)
"""
import importlib.util
import io
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
os.environ["APP_STATE_DIR"] = tempfile.mkdtemp(prefix="da-brand-")
sys.path.insert(0, str(HERE))
import brand_fields  # noqa: E402
import propagate  # noqa: E402
import store  # noqa: E402

FAIL: list = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def put(key, text):
    a = store.add_asset(key, "text", text=text, source="test")
    store.set_active(key, a["id"], by="test")


store.init()

# 1. an office with no blueprint: every contract slot is created once, empty, and every field is missing
made = propagate.ensure_identity()
check(sorted(made) == sorted(f["slots"][0] for f in brand_fields.CORE), f"ensure created {len(made)} slots")
check(propagate.ensure_identity() == [], "a second start creates nothing")
b = propagate.brand()
check(b["brand"] == {}, f"no value → empty brand: {b['brand']}")
check(set(b["missing"]) == set(brand_fields.FIELDS), "every field missing")
sig = store.get_slot("identity.legal.signatory")
check(sig and sig["section"] == "identity" and sig["grp"] == "legal", "the signatory slot is identity/legal")
check(not store.active_of("identity.legal.signatory"), "a created slot holds no value")

# 2. values: the business as its books show it
put("identity.name.brand-he", "בינה סולושנס")
put("identity.legal.business-number", "300000023")
put("identity.legal.entity-type", "עוסק פטור")
put("identity.contact.email", "   ")                      # blank is not a value
put("identity.color.primary", "#002e5f")
b = propagate.brand()
check(b["brand"].get("name") == "בינה סולושנס", "name")
check(b["brand"].get("business_number") == "300000023", "business_number")
check(b["brand"].get("entity_type") == "עוסק פטור", "entity_type")
check(b["brand"].get("color") == "#002e5f", "color")
check("email" not in b["brand"] and "email" in b["missing"], "a blank email is missing, not empty")
check("name" not in b["missing"], "a set field is not missing")

# 3. fallback: the square logo falls back to the primary one
fsha = "ab" * 32
logo = store.add_asset("identity.logo.primary", "image", file={"sha": fsha, "ext": "png", "mime": "image/png"})
store.set_active("identity.logo.primary", logo["id"])
b = propagate.brand("http://x")
check(b["brand"].get("logo", {}).get("url") == f"http://x/files/{fsha}.png", f"logo url {b['brand'].get('logo')}")
check(b["brand"].get("logo_square") == b["brand"].get("logo"), "logo_square falls back to the primary logo")

# 4. a blueprint's extra brand target (the product) still reads; a contract field is never overridden by one
store.upsert_slot({"key": "identity.product.name", "section": "identity", "kind": "text",
                   "targets": [{"channel": "brand", "brand": "product"}]})
store.upsert_slot({"key": "identity.odd", "section": "identity", "kind": "text",
                   "targets": [{"channel": "brand", "brand": "name"}]})
put("identity.product.name", "הלשכה הדיגיטלית")
put("identity.odd", "לא זה")
b = propagate.brand()
check(b["brand"].get("product") == "הלשכה הדיגיטלית", "the product field from a blueprint target")
check(b["brand"].get("name") == "בינה סולושנס", "a stray target never overrides the contract's name")

# 5. the plan of a contract slot says the products read it live — once, even when a target also says so
p = propagate.plan("identity.legal.business-number")
live = [i for i in p["items"] if i["channel"] == "brand"]
check(len(live) == 1 and live[0]["action"] == "live" and live[0]["field"] == "business_number", f"plan {live}")
store.patch_slot("identity.legal.business-number", {"targets": [{"channel": "brand", "brand": "business_number"}]})
live = [i for i in propagate.plan("identity.legal.business-number")["items"] if i["channel"] == "brand"]
check(len(live) == 1, f"one live line with a declared target too: {live}")

# 6. the generator's brand map IS the contract's
src = (HERE / "research" / "build_blueprints.py").read_text(encoding="utf-8")
check("BRAND = dict(brand_fields.BY_SLOT)" in src, "the generator takes its brand map from brand_fields")
check(brand_fields.BY_SLOT["identity.logo.primary"] == "logo" and brand_fields.BY_SLOT["identity.logo.square"] == "logo_square",
      "a slot feeds the FIRST field that names it")

# 7. a logo says the ground it reads on (DGO-3977, the owner's msg 7122: a white logo on white was one red corner)
import files  # noqa: E402

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 10">%s</svg>'


SVG_HERE = importlib.util.find_spec("cairosvg") is not None


def drawing(*rects):
    """A 40×10 picture of rectangles (x, width, height, colour), as `files.put` takes it: an SVG where the app can draw one
    (its image has cairosvg), and the same picture as a PNG where cairosvg is not installed (the gates' runner). One that
    is installed and does not load is no reason for the PNG: the app draws no SVG logo then, and this goes red."""
    if SVG_HERE:
        body = "".join(f'<rect x="{x}" width="{w}" height="{h}" fill="{c}"/>' for x, w, h, c in rects)
        return (SVG % body).encode(), "logo.svg", "image/svg+xml"
    from PIL import Image, ImageDraw
    pic, out = Image.new("RGBA", (400, 100), (0, 0, 0, 0)), io.BytesIO()
    for x, w, h, c in rects:
        ImageDraw.Draw(pic).rectangle((x * 10, 0, (x + w) * 10 - 1, h * 10 - 1), fill=c)
    pic.save(out, "PNG")
    return out.getvalue(), "logo.png", "image/png"


for what, rects, want in (
        ("a white word with a red corner", ((0, 30, 10, "#ffffff"), (32, 8, 8, "#801624")), "dark"),
        ("a dark word", ((0, 30, 10, "#101820"),), "light"),
        ("a colour that reads on both", ((0, 30, 10, "#2a8f6d"),), ""),
        ("an opaque picture", ((0, 40, 10, "#ffffff"), (5, 9, 9, "#111111")), "")):
    f = files.put(*drawing(*rects))
    got = files.ground(f["sha"], f["ext"])
    check(got == want, f"{what}: ground {got!r}, want {want!r}")
    check(files.ground(f["sha"], f["ext"]) == got, f"{what}: the same when read again")
f = files.put(*drawing((0, 30, 10, "#ffffff")))
a = store.add_asset("identity.logo.primary", "image", file=f, source="test")
store.set_active("identity.logo.primary", a["id"], by="test")
b = propagate.brand()["brand"]
check(b["logo"].get("ground") == "dark" and b["logo_square"].get("ground") == "dark", f"/api/brand says it: {b['logo']}")
check(files.ground("0" * 64, "png") == "", "a file that is not here says nothing")
# a file that is no picture (the animated logo's film) is opened once, not on every view of the page
f = files.put(b"\x00\x00\x00\x18ftypmp42 not a picture at all", "logo.mp4", "video/mp4")
check(files.ground(f["sha"], f["ext"]) == "", "a film says nothing")
opened, files.raster = files.raster, None                   # a second measure would call None
check(files.ground(f["sha"], f["ext"]) == "", "…and is not opened again")
files.raster = opened
# a disk that takes no more: the answer is still given, and no empty file, of the picture or of the answer, is left to be
# believed later
f = files.put(*drawing((0, 20, 10, "#ffffff")))
real = Path.write_bytes


def full(self, *a, **k):
    self.touch()
    raise OSError(28, "No space left on device")


Path.write_bytes = full
try:
    got = files.ground(f["sha"], f["ext"])
finally:
    Path.write_bytes = real
check(got == "dark", f"a full disk: ground {got!r}, want 'dark'")
check(not list((files.ROOT / "derived").glob(f"{f['sha']}*")), "a full disk leaves nothing behind")
# …and an empty picture such a disk left before is made again, not measured
(files.ROOT / "derived" / f"{f['sha']}-256.png").touch()
check(files.ground(f["sha"], f["ext"]) == "dark", "an empty picture from before is made again")

if FAIL:
    print("FAIL", *FAIL, sep="\n  ")
    sys.exit(1)
print("ok — test_brand: the contract, the created slots, missing, fallback, extras, the plan, the generator, "
      + ("the ground of an SVG logo" if SVG_HERE else "the ground of a PNG logo (no cairosvg here)"))
