"""The Earth beyond the country: a tile is brought once and kept, the disk is not filled, and a name finds its town."""
import gzip
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import earth  # noqa: E402
from country import plain  # noqa: E402


class Tiles(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.at, self.asked = Path(self.dir.name), []

    def tearDown(self):
        self.dir.cleanup()

    def bring(self, path):
        self.asked.append(path)
        return b"RIFF" + path.encode()

    def test_brought_once_and_kept(self):
        e = earth.Earth(self.at, self.bring)
        status, headers, body = e.tile("photo", 3, 4, 5)
        self.assertEqual((status, body, headers["content-type"]), (200, b"RIFF/imagery/3/4/5.webp", "image/webp"))
        self.assertEqual(earth.Earth(self.at, self.bring).tile("photo", 3, 4, 5)[2], body, "after a restart it is there")
        self.assertEqual(self.asked, ["/imagery/3/4/5.webp"])

    def test_only_what_is_on_the_earth(self):
        e = earth.Earth(self.at, self.bring)
        for bad in (("photo", 14, 0, 0), ("high", 13, 0, 0), ("photo", 2, 4, 0), ("photo", -1, 0, 0), ("photo", 2, 0, -1), ("../x", 0, 0, 0)):
            self.assertEqual(e.tile(*bad)[0], 404, bad)
        self.assertEqual(self.asked, [])

    def test_two_who_look_at_one_place_bring_it_once(self):
        gate = threading.Event()

        def slow(path):
            gate.wait(5)
            return self.bring(path)
        e, got = earth.Earth(self.at, slow), []
        them = [threading.Thread(target=lambda: got.append(e.tile("high", 1, 1, 1)[0])) for _ in range(6)]
        [t.start() for t in them]
        gate.set()
        [t.join() for t in them]
        self.assertEqual((got, len(self.asked)), ([200] * 6, 1))

    def test_a_failure_is_not_kept_and_nothing_there_is(self):
        def down(path):
            raise urllib.error.URLError("no way out")
        self.assertEqual(earth.Earth(self.at, down).tile("photo", 0, 0, 0)[:2], (502, {"cache-control": "no-store"}))
        self.assertEqual(earth.Earth(self.at, self.bring).tile("photo", 0, 0, 0)[0], 200, "asked again the next time")
        e = earth.Earth(self.at, lambda p: self.asked.append(p))
        self.assertEqual([e.tile("photo", 2, 1, 1)[0] for _ in range(2)], [204, 204])
        self.assertEqual([e.tile("high", 2, 1, 1)[0::2] for _ in range(2)], [(200, earth.SEA)] * 2, "the open sea is flat, never a hole")
        self.assertEqual(self.asked.count("/2/1/1.webp"), 1)

    def test_the_disk_holds_what_it_may(self):
        for size, least, most in ((5000, 20_000, 50_000), (500, 1000, 6000)):       # a tile of open sea is counted as the block it takes
            with self.subTest(size), tempfile.TemporaryDirectory() as at:
                e = earth.Earth(Path(at), lambda p: b"x" * size, most=50_000)       # noqa: B023
                for x in range(40):
                    self.assertEqual(e.tile("photo", 8, x, 0)[0], 200)
                held = sum(f.stat().st_size for f in Path(at).rglob("*.webp"))
                self.assertTrue(least <= held <= most, held)

    def test_a_disk_nearly_full_keeps_nothing_and_shows_the_earth(self):
        was, earth.SPARE = earth.SPARE, 10 ** 18
        try:
            self.assertEqual(earth.Earth(self.at, self.bring).tile("photo", 1, 0, 0)[0], 200)
        finally:
            earth.SPARE = was
        self.assertEqual(list(self.at.rglob("*.webp")), [])

    def test_makers_that_are_down_are_left_alone_for_a_moment(self):
        def down(path):
            self.asked.append(path)
            raise urllib.error.URLError("no way out")
        e = earth.Earth(self.at, down)
        self.assertEqual({e.tile("photo", 6, x, 0)[0] for x in range(30)}, {502})
        self.assertEqual(len(self.asked), 4, "the fifth is answered at once, with nobody asked")
        e.until, e.bring = 0, self.bring
        self.assertEqual(e.tile("photo", 6, 0, 0)[0], 200, "and then they are asked again")

    def test_what_is_cut_short_is_no_tile(self):
        whole, told = b"RIFF" + (92).to_bytes(4, "little") + b"WEBP" + b"x" * 88, 100

        class Answer:
            def __init__(self, body):
                self.body, self.headers = body, {"content-length": str(told)}

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self, _most):
                return self.body
        was = urllib.request.urlopen
        try:
            for body, status in ((whole, 200), (whole[:60], 502), (b"<html>" + b"x" * 94, 502), (b"", 502)):
                urllib.request.urlopen = lambda *_, _b=body, **__: Answer(_b)
                with tempfile.TemporaryDirectory() as at:
                    self.assertEqual(earth.Earth(Path(at)).tile("high", 3, 1, 1)[0], status, body[:8])
                    self.assertEqual(len(list(Path(at).rglob("*.webp"))), int(status == 200))
        finally:
            urllib.request.urlopen = was

    def test_the_streets_of_a_place_come_packed_and_stay_so(self):
        body, was, asked = gzip.compress(b"\x1a" + os.urandom(500)), urllib.request.urlopen, []

        class Answer(io.BytesIO):
            headers = {}
        answers = {"planet": json.dumps({"tiles": ["https://maker/planet/2026/{z}/{x}/{y}.pbf"]}).encode(), "1.pbf": body, "2.pbf": b"\x1a" + b"x" * 500, "3.pbf": b"<html>", "4.pbf": body[:40], "5.pbf": b""}

        def door(r, timeout):
            asked.append(r.full_url)
            return Answer(answers[r.full_url.rsplit("/", 1)[1]])
        try:
            urllib.request.urlopen, earth.Earth.streets = door, ""
            with tempfile.TemporaryDirectory() as at:
                e = earth.Earth(Path(at))
                for y, status in ((1, 200), (2, 200), (3, 502), (4, 502), (5, 204)):
                    got, headers, out = e.tile("town", 14, 7, y)
                    self.assertEqual(got, status, y)
                    if status == 200:
                        self.assertEqual((headers["content-encoding"], gzip.decompress(out)[:1]), ("gzip", b"\x1a"))
                self.assertEqual(e.tile("town", 14, 7, 1)[0], 200)
                self.assertEqual(asked[:2], [earth.STREETS, "https://maker/planet/2026/14/7/1.pbf"])
                self.assertEqual(len(asked), 6, "a tile that is kept, or where the tiles stand, was asked again")
                self.assertEqual([e.tile("town", z, 1, 1)[0] for z in (0, 13, 15)], [404, 404, 404], "one depth alone")
                self.assertEqual(len(list(Path(at).rglob("*.pbf"))), 3)
                self.assertGreater(sum(earth.room(f.stat().st_size) for f in e._tiles()), 0)
        finally:
            urllib.request.urlopen, earth.Earth.streets = was, ""

    def test_the_door_lets_a_person_to_it(self):
        text = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        under = text[text.index("class Under(frozenset)"):text.index("class Linked(")]
        room = {}
        exec(under, room)                                  # noqa: S102 — the class alone: the app itself needs the platform's door
        self.assertTrue(all(p in room["Under"]({"/"}) for p in ("/", "/earth/photo/3/4/5.webp", "/land/v/ground/1/2/3", "/static/x.js")))
        self.assertNotIn("/api/anything", room["Under"]({"/"}))

    def test_a_disk_that_is_closed_still_shows_the_earth(self):
        (self.at / "tiles").write_text("not a directory")
        self.assertEqual(earth.Earth(self.at, self.bring).tile("photo", 1, 0, 0)[0], 200)


class Names(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        at = Path(self.dir.name)
        db = sqlite3.connect(at / "places.sqlite")
        db.executescript("CREATE TABLE place(id INTEGER PRIMARY KEY, kind, he, en, cc, lon REAL, lat REAL, people INTEGER, land); CREATE TABLE alias(key, id INTEGER);")
        for i, (kind, he, en, cc, people, land) in enumerate([("town", "פריז", "Paris", "FR", 2_100_000, "צרפת france fr"), ("town", "", "Paris", "US", 25_000, "ארצות הברית united states us"), ("land", "יפן", "Japan", "JP", 126_000_000, "יפן japan jp"), ("town", "", "Haifa Springs", "US", 6000, "us")]):
            db.execute("INSERT INTO place VALUES(?,?,?,?,?,?,?,?,?)", (i, kind, he, en, cc, 2.35, 48.85, people, land))
            db.executemany("INSERT INTO alias VALUES(?,?)", [(plain(n), i) for n in (he, en) if n])
        db.commit()
        db.close()
        self.e = earth.Earth(at, lambda p: b"")

    def tearDown(self):
        self.e.db and self.e.db.close()
        self.dir.cleanup()

    def test_a_town_in_two_languages_the_larger_first(self):
        self.assertEqual([(f["name"], f["cc"]) for f in self.e.find("פריז")], [("פריז", "FR")])
        self.assertEqual([f["cc"] for f in self.e.find("paris")], ["FR", "US"])
        self.assertEqual([f["cc"] for f in self.e.find("Paris, United States")], ["US"])

    def test_a_land_a_point_and_the_beginning_of_a_name(self):
        self.assertEqual([(f["what"], f["far"]) for f in self.e.find("יפן")], [("land", 2_600_000)])
        p = self.e.find("48.8584, 2.2945")[0]
        self.assertEqual((p["what"], p["lat"], p["lon"]), ("point", 48.8584, 2.2945))
        self.assertEqual([(f["en"], f["exact"]) for f in self.e.find("japa")], [("Japan", False)])
        self.assertEqual([self.e.find(t) for t in ("", "99, 500", "אין דבר כזה")], [[], [], []])

    def test_the_country_answers_first_for_what_is_its_own(self):
        street = [{"kind": "street", "name": "פריז", "exact": False}]
        town = [{"kind": "place", "name": "פריז", "exact": True}]
        both = lambda text, here: [f["kind"] for f in earth.both(text, here, self.e.find("פריז"))]      # noqa: E731
        self.assertEqual(both("פריז", street), ["world", "street"], "a great town before a street that is named for it")
        self.assertEqual(both("רחוב פריז", street), ["street"])
        self.assertEqual(both("פריז 5 חיפה", street), ["street"])
        self.assertEqual(both("פריז", town), ["place", "world"])
        self.assertEqual(both("פריז", []), ["world"])

    def test_no_file_no_search(self):
        self.assertEqual(earth.Earth(Path(self.dir.name) / "none").find("paris"), [])


if __name__ == "__main__":
    unittest.main()
