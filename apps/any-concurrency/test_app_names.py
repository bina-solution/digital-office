"""test_app_names.py — «כל מקביל» names every app by the name the office already gives it (no network).

    python3 apps/any-concurrency/test_app_names.py

Why: ids the screen's own word list did not hold were drawn raw (`plane`, `project-pln`, `bina_claude`), and the
owner asked to see every app there (DGO-1885). What is asked: the compiled registry's id, alias and service each
name the app, in both spellings a lane uses (`bina_claude` for bina-claude); the first app to claim a key keeps it;
an entry with no name, a key that is not a string and a document that is not one are skipped; a missing file is
no names; a file that stops parsing keeps the last good answer; a changed file is read again.
"""
import importlib.util
import json
import os
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("app_names_under_test", os.path.join(HERE, "app_names.py"))
an = importlib.util.module_from_spec(spec)
spec.loader.exec_module(an)

DOC = {"apps": [
    {"app": "project-pln", "alias": "plane", "name": "ניהול פרויקטים", "service": "project-pln"},
    {"app": "bina-claude", "alias": "bina-claude", "name": "קלוד דסקטופ", "service": "bina-claude-desktop"},
    {"app": "drive", "alias": "drive", "name": "קבצים", "service": "drive"},
    {"app": "drive", "alias": "recorder", "name": "הקלטות", "service": "drive"},
    {"app": "nameless", "alias": "nameless"},
    {"app": 7, "alias": None, "name": "x"},
    "not an app",
]}


class Names(unittest.TestCase):
    def test_id_alias_and_service_in_both_spellings(self):
        n = an.names_of(DOC)
        self.assertEqual((n["project-pln"], n["plane"], n["project_pln"]), ("ניהול פרויקטים",) * 3)
        self.assertEqual((n["bina_claude"], n["bina-claude-desktop"]), ("קלוד דסקטופ",) * 2)

    def test_the_first_app_keeps_its_key(self):
        n = an.names_of(DOC)
        self.assertEqual((n["drive"], n["recorder"]), ("קבצים", "הקלטות"))

    def test_skipped(self):
        n = an.names_of(DOC)
        self.assertNotIn("nameless", n)
        self.assertNotIn("7", n)
        for doc in (None, [], {"apps": "x"}, {}):
            self.assertEqual(an.names_of(doc), {})

    def test_the_file(self):
        self.assertEqual(an.app_names("/nonexistent/office.apps.json"), {})
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "office.apps.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(DOC, f, ensure_ascii=False)
            self.assertEqual(an.app_names(p)["plane"], "ניהול פרויקטים")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{ not json")
            os.utime(p, (time.time() + 5, time.time() + 5))
            self.assertEqual(an.app_names(p)["plane"], "ניהול פרויקטים")     # the last good answer
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"apps": [{"app": "sites", "name": "אתרים"}]}, f, ensure_ascii=False)
            os.utime(p, (time.time() + 10, time.time() + 10))
            self.assertEqual(an.app_names(p), {"sites": "אתרים"})            # read again when it changed


if __name__ == "__main__":
    unittest.main(verbosity=2)
