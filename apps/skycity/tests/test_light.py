"""The light that was computed belongs to the building that stands: hall.js changed and nobody computed it again is said here."""
import hashlib
import json
import struct
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "static"


class Light(unittest.TestCase):
    def setUp(self):
        self.raw = (DATA / "baked/light.bin").read_bytes()
        n = struct.unpack("<I", self.raw[:4])[0]
        self.head, self.body = json.loads(self.raw[4:4 + n]), self.raw[4 + n:]

    def test_it_was_computed_for_this_building(self):
        self.assertEqual(self.head["of"], hashlib.sha256((DATA / "world/hall.js").read_bytes()).hexdigest()[:16],
                         "hall.js changed: run tools/bake_light.py on the Dell")

    def test_every_grid_is_whole(self):
        self.assertEqual(len(self.body), sum(g["n"][0] * g["n"][1] * g["n"][2] * 12 for g in self.head["grids"]))
        for g in self.head["grids"]:
            self.assertGreater(g["top"], 0)
            self.assertTrue(all(a < b for a, b in zip(g["min"], g["max"])))

    def test_a_phone_carries_it(self):
        self.assertLess(len(self.raw) + (DATA / "baked/floor.webp").stat().st_size, 1_000_000)


if __name__ == "__main__":
    unittest.main()
