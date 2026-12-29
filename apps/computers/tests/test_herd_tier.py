#!/usr/bin/env python3
"""test_herd_tier — how critical each computer of the herd is (the owner's msg 7401, DGO-4045), on the list the screen
and the group's report read (`/api/herd`): from the compiled herd.offices.json, by the name or alias an office goes by.

Run: python3 tests/test_herd_tier.py   (from apps/computers)
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from herd import Herd  # noqa: E402

OFFICES = {"offices": {"white-laptop": {"aliases": ["hp-laptop"], "tier": "base"}, "dell": {"aliases": ["portable"], "tier": "extra"},
                       "macbook": {"aliases": [], "tier": "other"}}, "keys": []}


class Tier(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for office in ("macbook", "portable", "client-box"):
            (self.dir / f"remote.{office}.machine.json").write_text(json.dumps(
                {"app": "machine", "alias": "machine", "port": 8080, "remote": {"office": office}}), encoding="utf-8")

    def read(self, office, offices=OFFICES):
        if offices is not None:
            (self.dir / "herd.offices.json").write_text(json.dumps(offices), encoding="utf-8")
        return {c["where"]: c["tier"] for c in Herd(str(self.dir), {}, office=office).computers()}

    def test_each_by_its_name_or_alias_and_a_client_has_none(self):
        self.assertEqual(self.read("hp-laptop"), {"local": "base", "macbook": "other", "portable": "extra", "client-box": ""})

    def test_an_office_that_is_not_of_the_herd_takes_no_tier_from_the_file_it_carries(self):
        self.assertEqual(set(self.read("client-office").values()), {""})

    def test_no_file_an_old_one_and_a_broken_one_say_nothing(self):
        for offices in (None, {"offices": {"hp-laptop": {"aliases": []}, "macbook": {}}}, {"offices": []}, []):
            self.assertEqual(set(self.read("hp-laptop", offices).values()), {""}, offices)


if __name__ == "__main__":
    unittest.main()
