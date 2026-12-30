"""How the world's files are handed out: the page says what it brings, a file belongs to a version, and an update is said."""
import gzip
import json
import posixpath
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from shelf import LATER, Shelf  # noqa: E402

SHELF = Shelf(APP / "static")


def listed(shelf):
    return json.loads(re.search(r'<script type="application/json" id="load-list">(.*?)</script>', shelf.html, re.S).group(1))


class Files(unittest.TestCase):
    def test_the_first_screen_is_one_answer(self):
        status, headers, body = SHELF.page()
        page = body.decode("utf-8")
        self.assertEqual((status, headers["cache-control"]), (200, "no-cache"))
        self.assertIn("#load-bar{", page.split("</head>")[0])                                   # its style is in it
        self.assertNotIn("static/app.css", page)

    def test_the_page_brings_every_module_and_the_light_and_knows_their_weight(self):
        got = listed(SHELF)
        self.assertEqual(set(got["files"]), ({p.relative_to(APP / "static").as_posix() for p in (APP / "static").rglob("*.js")} | {"baked/light.bin", "baked/floor.webp"}) - LATER)
        for name, n in got["files"].items():
            status, headers, body = SHELF.file(got["at"][len("static/"):] + name, "gzip, br")
            whole = gzip.decompress(body) if headers.get("content-encoding") == "gzip" else body
            self.assertEqual((status, len(whole)), (200, n))
            self.assertIn("immutable", headers["cache-control"])
            if name.endswith(".js"):
                self.assertTrue(headers["content-type"].startswith("text/javascript"))

    def test_the_first_screen_stays_light(self):
        """Before packing. A file that joins it by its name alone («every .js that is not LATER») is seen here: the reader of his body weighs 530 KB."""
        self.assertLess(sum(listed(SHELF)["files"].values()), 1_450_000)

    def test_three_js_is_packed_with_every_name_that_is_asked_of_it(self):
        """tools/pack_vendor.sh packs the names in use and no more: a new one has to be packed too, or it is `undefined` on the phone."""
        packed = (APP / "static/vendor/three.min.js").read_text(encoding="utf-8")
        has = {n.split(" as ")[-1].strip() for n in packed[packed.rindex("export{") + 7:packed.rindex("}")].split(",")}
        asked = {n for p in [*(APP / "static/world").glob("*.js"), *(APP / "tests").glob("*.mjs")] for n in re.findall(r"\bTHREE\.([A-Za-z_]\w*)", p.read_text(encoding="utf-8"))}
        asked |= {n.split(" as ")[0].strip() for names in re.findall(r'import\{([^}]*)\}from"three"', (APP / "static/vendor/earth-tiles.min.js").read_text(encoding="utf-8")) for n in names.split(",")}
        self.assertGreater(len(asked), 80)
        self.assertEqual(asked - has, set(), "run tools/pack_vendor.sh")

    def test_every_import_of_the_world_is_in_the_list(self):
        """What waits for its own door (LATER) may ask for more; what the first screen brings may not ask for it."""
        first = set(listed(SHELF)["files"])
        for p in (APP / "static/world").glob("*.js"):
            have = first | LATER if "world/" + p.name in LATER else first
            for name in re.findall(r'^import .* from "([^"]+)"', p.read_text(encoding="utf-8"), re.M):
                self.assertIn("vendor/three.min.js" if name == "three" else posixpath.normpath("world/" + name), have)

    def test_a_file_of_another_version_says_so_and_is_never_served_as_this_one(self):
        status, headers, _ = SHELF.file("0123456789abcdef/world/main.js")
        self.assertEqual((status, headers["cache-control"]), (410, "no-store"))

    def test_the_plain_address_is_asked_again_by_its_tag(self):
        status, headers, body = SHELF.file("app.css")
        self.assertEqual((status, headers["cache-control"], body), (200, "no-cache", (APP / "static/app.css").read_bytes()))
        self.assertEqual(SHELF.file("app.css", "", headers["etag"])[0], 304)

    def test_nothing_outside_the_shelf_has_an_address(self):
        for path in ("../app.py", "world/../../app.py", "", "nothing.js", SHELF.version, SHELF.version + "/../shelf.py"):
            self.assertEqual(SHELF.file(path)[0], 404, path)

    def test_a_changed_file_is_another_version(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(APP / "static", Path(d) / "s")
            (Path(d) / "s/world/kit.js").open("a").write("\n")
            self.assertNotEqual(Shelf(Path(d) / "s").version, SHELF.version)


if __name__ == "__main__":
    unittest.main()
