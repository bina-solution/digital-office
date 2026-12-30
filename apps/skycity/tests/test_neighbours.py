"""Who is in number 1: every DGO of our herd in one building, up only when he answers, and nobody else's."""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import neighbours  # noqa: E402

HERD = {"offices": {"mac": {}, "white": {"aliases": ["hp"]}, "old": {"aliases": ["portable"]}, "vps": {}}}


def remote(office, alias, base="", kind="external"):
    return {"alias": alias, "name": alias + "-he", "name_en": alias, "icon": "calendar", "module": {"kind": kind, "host": f"{alias}.{office}"},
            "door": {"base": base or f"http://{alias}.{office}:9001", "host": f"{alias}.localhost"},
            "remote": {"office": office, "label": {"he": office + "-he", "en": office}, "commit": "a" * 40}}


class Herd(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.at = Path(self.dir.name)
        self.put("herd.offices.json", HERD)
        self.put("office.apps.json", {"apps": [{"alias": "skycity", "name": "סקיי סיטי", "name_en": "Sky City"}, {"alias": "draw", "name": "ציור"}]})
        self.put("version.json", {"commit": "b" * 40})
        for office, alias in (("mac", "bina"), ("hp", "machine"), ("vps", "sites"), ("vps", "meet"), ("client", "books")):
            self.put(f"remote.{office}.{alias}.json", remote(office, alias))

    def tearDown(self):
        self.dir.cleanup()

    def put(self, name, what):
        (self.at / name).write_text(json.dumps(what, ensure_ascii=False), encoding="utf-8")

    def test_the_whole_herd_is_one_building_and_no_client_is_in_it(self):
        got = neighbours.herd(self.at, "hp")
        self.assertEqual([(n["id"], n["home"], n["here"], len(n["apps"])) for n in got], [("mac", False, False, 1), ("white", True, False, 1), ("old", False, True, 2), ("vps", False, False, 2)])
        self.assertTrue(all("plot" not in n for n in got), "a DGO of the herd has no house of its own")
        self.assertNotIn("books", json.dumps(got))
        self.assertEqual([a["id"] for a in got[3]["apps"]], ["meet.vps", "sites.vps"])
        self.assertEqual((got[2]["he"], got[2]["commit"]), ("old", "b" * 9))
        self.assertEqual(got[3]["apps"][0], {"id": "meet.vps", "name": "meet-he", "name_en": "meet", "icon": "calendar"}, "an app's desk says who he is, and nothing of where he runs")

    def test_with_nobody_named_this_dgo_is_the_home(self):
        self.assertEqual([(n["id"], n["home"]) for n in neighbours.herd(self.at)], [("mac", False), ("white", False), ("old", True), ("vps", False)])

    def test_who_does_not_answer_is_still_of_the_herd(self):
        got = neighbours.Herd("hp", self.at, lambda base, host="": "vps" in base).now()
        self.assertEqual({x["id"]: x["up"] for x in got}, {"mac": False, "white": False, "old": True, "vps": True})
        self.assertNotIn("9001", json.dumps(got), "an inner address never reaches the page")

    def test_two_without_a_link_and_the_branch_says_which_is_this_one(self):
        (self.at / "remote.mac.bina.json").unlink()
        self.assertEqual([n["id"] for n in neighbours.herd(self.at, "hp")], ["white", "vps"], "nobody is guessed")
        self.put("version.json", {"commit": "b" * 40, "branch": "old-dgo"})
        self.assertEqual([(n["id"], n["here"]) for n in neighbours.herd(self.at, "hp")], [("white", False), ("old", True), ("vps", False)])
        self.put("version.json", {"commit": "b" * 40, "branch": "ma-dgo"})
        self.assertEqual([(n["id"], n["here"]) for n in neighbours.herd(self.at, "hp")], [("mac", True), ("white", False), ("vps", False)], "a branch may be a short name")

    def test_the_reader_never_waits(self):
        slow = threading.Event()
        n = neighbours.Herd("hp", self.at, lambda *a: slow.wait(10))
        self.assertIsNone(n.look(), "not known yet is not «nobody»")
        slow.set()

    def test_the_list_a_page_has_is_not_sent_again(self):
        n = neighbours.Herd("hp", self.at, lambda *a: True)
        self.assertEqual(n.told(""), {"herd": None, "herd_key": ""}, "not known yet")
        n._again()
        first = n.told("")
        self.assertEqual(len(first["herd"]), 4)
        self.assertEqual(n.told(first["herd_key"]), {"herd": None, "herd_key": first["herd_key"]})
        self.put("remote.vps.zooz.json", remote("vps", "zooz"))
        n._again()
        again = n.told(first["herd_key"])
        self.assertEqual(len(again["herd"][3]["apps"]), 3, "a new app was kept from the page")

    def test_no_registry_no_herd(self):
        self.assertEqual(neighbours.herd(self.at / "none", "hp"), [])


if __name__ == "__main__":
    unittest.main()
