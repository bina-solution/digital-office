"""a phone given to this office is a row of «מחשבים» (DGO-4437): only its status is read, and only what the row shows.

    python3 apps/computers/tests/test_herd_phone.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import herd  # noqa: E402


class Phone(unittest.TestCase):
    def rows(self, *apps):
        with tempfile.TemporaryDirectory() as d:
            for a in apps:
                with open(os.path.join(d, f"remote.ph.{a}.json"), "w", encoding="utf-8") as f:
                    json.dump({"app": a, "alias": a, "port": 9005, "remote": {"office": "ph", "label": {"he": "הטלפון"}}}, f)
            h = herd.Herd(d, {"machine": "http://machine:8080"}, office="t")
            return h.computers(), h.url("ph", "phone", "api/status")

    def test_an_office_that_gives_a_phone_and_no_machine_is_a_phone(self):
        rows, url = self.rows("phone")
        self.assertEqual([(r["where"], r.get("kind", "computer")) for r in rows], [("local", "computer"), ("ph", "phone")])
        self.assertEqual(url, "http://phone.ph:9005/api/status")

    def test_a_machine_is_a_computer_and_a_phone_not_given_is_not_read(self):
        rows, url = self.rows("machine")
        self.assertEqual((rows[1]["kind"], url), ("computer", ""))

    def test_its_status_is_the_only_read(self):
        self.assertEqual(herd.allowed("phone", "api/status"), "api/status")
        for p in ("api/sms", "api/screen", "api/calls", "api/status/x", "api/../api/sms", "api/give"):
            self.assertEqual(herd.allowed("phone", p), "", p)

    def test_only_what_the_row_shows_leaves_the_door(self):
        got = herd.phone_facts({"ok": True, "status": {"model": "SM-S711U", "battery": 72, "network": "wifi", "operator": "019",
                                                      "number": "05", "allowed": {"sms": True, "calls": "yes", "contacts": True}}})
        self.assertEqual(got, {"model": "SM-S711U", "battery": 72, "network": "wifi", "allowed": {"control": False, "sms": True, "calls": False}})
        self.assertEqual(herd.phone_facts(None), {"allowed": {"control": False, "sms": False, "calls": False}})


if __name__ == "__main__":
    unittest.main()
