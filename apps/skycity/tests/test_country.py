"""An address is found in our own file, as a person writes it, and what is not exactly it is said to be so."""
import gzip
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from country import Country, plain  # noqa: E402


def make(file: Path):
    db = sqlite3.connect(file)
    db.executescript("""CREATE TABLE tile (layer TEXT, z INTEGER, x INTEGER, y INTEGER, body BLOB, PRIMARY KEY (layer, z, x, y)) WITHOUT ROWID;
        CREATE TABLE about (name TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE street (id INTEGER PRIMARY KEY, name TEXT, en TEXT, town TEXT, town_en TEXT, lon REAL, lat REAL, houses INTEGER);
        CREATE TABLE house (street INTEGER, number TEXT, n INTEGER, lon REAL, lat REAL, PRIMARY KEY (street, number)) WITHOUT ROWID;
        CREATE TABLE place (id INTEGER PRIMARY KEY, name TEXT, en TEXT, town TEXT, town_en TEXT, kind INTEGER, people INTEGER, lon REAL, lat REAL);
        CREATE VIRTUAL TABLE look USING fts5(words, kind UNINDEXED, id UNINDEXED, weight UNINDEXED, tokenize="unicode61 remove_diacritics 2", prefix='1 2 3');""")
    towns = [("תל אביב-יפו", "Tel Aviv-Yafo", 5, 460000, 34.78, 32.08), ("חיפה", "Haifa", 5, 285000, 34.99, 32.8), ("הרצליה", "Herzliya", 5, 97000, 34.84, 32.16), ("ירושלים", "Jerusalem", 5, 970000, 35.21, 31.78), ("בת ים", "Bat Yam", 5, 128000, 34.75, 32.02), ("שדרות", "Sderot", 4, 27600, 34.6, 31.5),
             ("מודיעין-מכבים-רעות", "Modiin", 4, 0, 35.0, 31.9), ("דגניה א'", "Degania Alef", 3, 0, 35.57, 32.7), ("קיבוץ גלויות", "Kibbutz Galuyot", 1, 0, 34.76, 32.05), ("הרצל", "Herzl", 1, 0, 35.28, 33.0), ("נתניה", "Netanya", 4, 276000, 34.86, 32.33)]
    streets = [("הרצל", "Herzl", "תל אביב-יפו", "Tel Aviv-Yafo", 34.77, 32.06), ("הרצל", "Herzl", "חיפה", "Haifa", 35.0, 32.81), ("שדרות רוטשילד", "Rothschild Boulevard", "תל אביב-יפו", "Tel Aviv-Yafo", 34.774, 32.064), ("ז'בוטינסקי", "Jabotinsky", "הרצליה", "Herzliya", 34.85, 32.17), ("הרצל", "Herzl", "בת ים", "Bat Yam", 34.75, 32.02), ("הרצל", "Herzl", "ירושלים", "Jerusalem", 35.2, 31.78), ("הבתים", "HaBatim", "ירושלים", "Jerusalem", 35.21, 31.77),
               ("דיזנגוף", "Dizengoff", "נתניה", "Netanya", 34.86, 32.33), ("דיזנגוף", "Dizengoff", "תל\u05BEאביב\u2013יפו", "Tel Aviv", 34.77, 32.08), ("מודיעין", "Modiin", "ירושלים", "Jerusalem", 35.2, 31.79), ("הרצל", "Herzl", "שדרות", "Sderot", 34.6, 31.5),
               ("1004", "", "חיפה", "Haifa", 35.0, 32.8), ("השלום", "HaShalom", "תל אביב-יפו", "Tel Aviv-Yafo", 34.79, 32.07), ("דרך השלום", "Derech HaShalom", "חיפה", "Haifa", 35.0, 32.8)]
    people = {plain(t[0]): t[3] for t in towns}
    for i, (n, e, k, p, x, y) in enumerate(towns, 1):
        db.execute("INSERT INTO place VALUES (?,?,?,?,?,?,?,?,?)", (i, n, e, "", "", k, p, x, y))
        db.execute("INSERT INTO look VALUES (?,?,?,?)", (f"{plain(n)} {plain(e)}", "place", i, p + k * 1000))
    for i, (n, e, t, te, x, y) in enumerate(streets, 1):
        db.execute("INSERT INTO street VALUES (?,?,?,?,?,?,?,?)", (i, n, e, t, te, x, y, 4 if i < 3 else 0))
        db.execute("INSERT INTO look VALUES (?,?,?,?)", (" ".join(map(plain, (n, t, e, te))), "street", i, people[plain(t)]))
    db.execute("UPDATE street SET houses = 4 WHERE name = 'דיזנגוף'")
    for s, base in ((1, 34.77), (2, 35.0), *((i, 34.7) for i, n in enumerate(streets, 1) if n[0] == "דיזנגוף")):
        db.executemany("INSERT INTO house VALUES (?,?,?,?,?)", [(s, str(n), n, base + n / 1e4, 32.06) for n in (1, 2, 5, 8)])
    db.execute("INSERT INTO tile VALUES ('town', 14, 9774, 6650, ?)", (gzip.compress(b"x"),))
    db.execute("INSERT INTO about VALUES ('from', ?)", (json.dumps(["OpenStreetMap"]),))
    db.commit()
    db.close()


class Find(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.file = Path(cls.dir.name) / "country.sqlite"
        make(cls.file)
        cls.c = Country(cls.file)

    @classmethod
    def tearDownClass(cls):
        cls.c.db.close()
        cls.dir.cleanup()

    def first(self, q):
        r = self.c.find(q)[0]
        return r["name"], r["town"], r["number"], r["exact"]

    def test_as_a_person_writes_it(self):
        for q in ("הרצל 5 חיפה", "רחוב הרצל 5, חיפה", "חיפה הרצל 5", "herzl 5 haifa", "רח' הרצל 5 חיפה 3303212"):
            self.assertEqual(self.first(q), ("הרצל", "חיפה", "5", True), q)
        self.assertEqual(self.first('הרצל 8 ת"א'), ("הרצל", "תל אביב-יפו", "8", True))
        self.assertEqual(self.first("הרצל 5 בת ים")[:2], ("הרצל", "בת ים"), "a town's name is not short for another")
        self.assertEqual(self.first('הרצל 5 י"ם')[:2], ("הרצל", "ירושלים"))
        self.assertEqual(self.first("שד' רוטשילד תל אביב")[:2], ("שדרות רוטשילד", "תל אביב-יפו"))
        self.assertEqual(self.first("שדרות"), ("שדרות", "", "", True), "a town whose name is a kind of street")
        self.assertEqual(self.first("הרצל 5 שדרות")[:2], ("הרצל", "שדרות"))
        self.assertEqual(self.first("שדרות רוטשילד תל אביב")[:2], ("שדרות רוטשילד", "תל אביב-יפו"))
        self.assertEqual(self.first("זבוטינסקי הרצליה")[:2], ("ז'בוטינסקי", "הרצליה"))

    def test_a_town_is_a_town_and_a_street_of_the_larger_one_comes_first(self):
        self.assertEqual([(r["name"], r["town"]) for r in self.c.find("חיפה")], [("חיפה", "")], "a town, and not every street in it")
        self.assertEqual(self.first("מודיעין")[0], "מודיעין-מכבים-רעות", "the town before a street that has its name elsewhere")
        self.assertEqual(self.first("דיזנגוף 5")[1], "תל\u05BEאביב\u2013יפו", "whatever hyphen the map writes")
        self.assertEqual(self.first("הרצל")[:2], ("הרצל", "ירושלים"), "and before a neighbourhood of that name")
        self.assertFalse(self.first("מודיעין")[3], "a part of a town's name is not that town for sure")
        self.assertEqual(self.first("הרצל 1"), ("הרצל", "תל אביב-יפו", "1", True), "asked for a house: the street whose houses are known")

    def test_a_word_too_many(self):
        r = self.c.find("קיבוץ דגניה"); self.assertEqual((r[0]["name"], r[0].get("part")), ("דגניה א'", None))
        r = self.c.find("דרך השלום תל אביב"); self.assertEqual((r[0]["name"], r[0]["town"]), ("השלום", "תל אביב-יפו"), "the town that was said is kept")
        r = self.c.find("הרצל הקטן חיפה"); self.assertEqual((r[0]["name"], r[0]["town"], r[0]["part"], r[0]["exact"]), ("הרצל", "חיפה", True, False), "and it is said that this is a part")

    def test_the_house_a_person_touched(self):
        self.assertEqual([(r["name"], r["town"], r["number"], r["exact"]) for r in self.c.near(34.77051, 32.06003)], [("הרצל", "תל אביב-יפו", "5", True)])
        self.assertEqual(self.c.near(34.9, 31.0), [])

    def test_a_house_that_is_not_there_is_said_to_be_near(self):
        self.assertEqual(self.first("הרצל 7 חיפה"), ("הרצל", "חיפה", "5", False))
        self.assertEqual(self.first("הרצל 30 חיפה")[2:], ("", False), "twenty numbers away is another place")
        self.assertEqual(self.first("הרצל 400 חיפה")[2:], ("", False))

    def test_nothing_is_an_answer(self):
        for q in ("", "   ", "17", "קשקושבלבוש", '" OR *', "a" * 5000, None):
            self.assertEqual(self.c.find(q), [], repr(q)[:40])
        self.assertEqual(self.first("הרצל\x005 חיפה"), ("הרצל", "חיפה", "5", True), "a control character parts two words and breaks nothing")

    def test_a_tile_and_the_versions(self):
        v = self.c.about()["v"]
        self.assertEqual(self.c.tile(v, "town", 14, 9774, 6650)[0], 200)
        self.assertEqual(self.c.tile(v, "town", 14, 1, 1)[0], 204)
        self.assertEqual(self.c.tile("old", "town", 14, 9774, 6650)[0], 410)
        self.assertEqual(self.c.tile(v, "about", 0, 0, 0)[0], 404)

    def test_with_no_file_there_is_no_country(self):
        c = Country(Path(self.dir.name) / "none")
        self.assertEqual((c.about(), c.find("חיפה"), c.tile("x", "town", 1, 1, 1)[0]), ({"here": False}, [], 404))


if __name__ == "__main__":
    unittest.main()
