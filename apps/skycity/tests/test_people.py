"""Whose desks stand in the gallery, and who sits at them (DGO-4670)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from people import DESKS, HERE, KEPT, WRITE, People  # noqa: E402


class Gallery(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file, self.now = Path(self.dir.name) / "built" / "people", 1_000_000.0

    def people(self):
        return People(self.file, lambda: self.now)

    def test_everybody_has_a_desk_of_his_own_and_sits_at_it_while_he_is_here(self):
        p = self.people()
        p.came("dana", "phone")
        self.now += 10
        p.came("person123@example.com")
        self.assertEqual(p.told("me", [])[0], [{"name": "dana", "desk": 0, "here": True, "on": "phone", "ago": 10}, {"name": "noam", "desk": 1, "here": True, "on": "", "ago": 0}])
        self.assertEqual([r["name"] for r in p.told("dana", [])[0]], ["noam"])          # his own is «My desk»
        self.now += HERE + 1
        self.assertEqual([r["here"] for r in p.told("", [])[0]], [False, False])

    def test_his_desk_is_where_it_was_after_a_restart_and_after_others_left(self):
        p = self.people()
        for n in ("a", "b", "c"):
            p.came(n)
        self.now += KEPT - 100
        p.came("c")
        self.now += 200
        p = self.people()
        self.assertEqual([(r["name"], r["desk"]) for r in p.told("", [])[0]], [("c", 2)])
        p.came("d")
        self.assertEqual([(r["name"], r["desk"]) for r in p.told("", [])[0]], [("d", 0), ("c", 2)])

    def test_it_is_not_written_with_every_look(self):
        p = self.people()
        p.came("a")
        first = self.file.read_text()
        self.now += 5
        p.came("a")
        self.assertEqual(self.file.read_text(), first)
        self.now += WRITE + 1
        p.came("a")
        self.assertNotEqual(self.file.read_text(), first)

    def test_a_full_row_gives_the_desk_of_whoever_is_away_longest_and_never_of_who_is_here(self):
        p = self.people()
        for i in range(DESKS):
            p.came(f"p{i}")
        p.came("late")
        self.assertNotIn("late", [r["name"] for r in p.told("", [])[0]])
        self.now += HERE + 1
        for i in range(1, DESKS):
            p.came(f"p{i}")
        p.came("late")
        self.assertEqual([r["name"] for r in p.told("", [])[0] if r["desk"] == 0], ["late"])

    def test_who_is_on_another_app_of_ours_sits_at_his_desk_and_not_with_the_guests(self):
        p, mail = self.people(), {"id": "1", "who": "dana", "app": "mail", "pages": []}
        guests = [mail, {"id": "2", "who": "dana", "app": "drive", "pages": []}, {"id": "3", "who": "", "pages": []}, {"id": "4", "who": "stranger", "pages": []}]
        self.assertEqual(p.told("", guests), ([], guests))                      # he has no desk yet: he is a guest
        p.came("person85@example.com")
        desks, rest = p.told("", guests)
        self.assertEqual(([(d["here"], "g" in d) for d in desks], [g["id"] for g in rest]), ([(True, False)], ["3", "4"]))
        self.now += HERE + 1
        desks, rest = p.told("", guests)
        self.assertEqual((desks[0]["here"], desks[0]["g"], len(rest)), (True, mail, 2))
        self.assertEqual([len(x) for x in p.told("person85@example.com", guests)], [0, 2])      # and the asker does not meet himself outside

    def test_the_agent_and_nobody_have_no_desk(self):
        p = self.people()
        p.came("azaria")
        p.came("person124@example.com")
        p.came("")
        self.assertEqual(p.told("", [])[0], [])
        self.assertFalse(self.file.exists())

    def test_a_broken_list_is_an_empty_gallery(self):
        self.file.parent.mkdir()
        for bad in ("{", "[1]", json.dumps({"a": 1}), json.dumps({"a": {"desk": "x", "last": 1}})):
            self.file.write_text(bad)
            self.assertEqual(self.people().told("", [])[0], [])


if __name__ == "__main__":
    unittest.main()
