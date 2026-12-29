#!/usr/bin/env python3
"""«נוכחות»'s server against a database of its own: what a new office opens with, whose the projects are, who is an admin.

    python3 apps/attendance/test_server.py
"""
import importlib.util
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True


def server(data: str):
    os.environ.update(ATTENDANCE_DATA=data, ACCOUNTS_API_TOKEN="", ATTENDANCE_OWNER="akadmin")
    spec = importlib.util.spec_from_file_location("attendance_server", os.path.join(HERE, "core", "server.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.init()
    return mod


ADMIN = {"X-authentik-username": "dana", "X-authentik-groups": "people|admins"}
MEMBER = {"X-authentik-username": "gil", "X-authentik-groups": "people"}


class Attendance(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.s = server(self.dir.name)

    def state(self, who):
        return self.s.build_state({"view": ["all"]}, who)

    def test_a_new_office_opens_with_one_project_and_no_hours(self):
        st = self.state(ADMIN)
        self.assertEqual([p["name"] for p in st["projects"]], ["הלשכה"])
        self.assertEqual((st["entries"], st["running"]), ([], []))
        self.assertEqual([p["account"] for p in st["people"]], ["dana"])      # whoever looks, and nobody else

    def test_an_office_with_projects_keeps_them_as_they_are(self):
        db = os.path.join(self.dir.name, "attendance.db")
        con = sqlite3.connect(db)
        con.execute("DELETE FROM projects")
        con.executemany("INSERT INTO projects VALUES (?,?,?,?)", [("a", "אלף", "client", 0), ("b", "בית", "internal", 1)])
        con.execute("INSERT INTO entries (person,project,date,minutes,created_at,updated_at) VALUES ('dana','a','2026-12-01',60,'','')")
        con.commit()
        con.close()
        self.s.init()
        con = sqlite3.connect(db)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT * FROM projects ORDER BY ord").fetchall(),
                         [("a", "אלף", "client", 0), ("b", "בית", "internal", 1)])
        self.assertEqual(con.execute("SELECT count(*) FROM entries").fetchone(), (1,))

    def test_an_admin_adds_a_project_and_renames_it(self):
        out, code = self.s.do_project({"name": "  לקוח   ראשון "}, ADMIN)
        self.assertEqual((code, out["name"]), (200, "לקוח ראשון"))
        entry, code = self.s.do_entry({"project": out["id"], "minutes": 30}, ADMIN)
        self.assertEqual((code, entry["project"]), (201, out["id"]))
        self.assertEqual(self.s.do_project({"id": out["id"], "name": "לקוח שני"}, ADMIN)[1], 200)
        self.assertEqual([p["name"] for p in self.state(ADMIN)["projects"]], ["הלשכה", "לקוח שני"])

    def test_a_project_is_refused_with_its_reason(self):
        self.assertEqual(self.s.do_project({"name": "x"}, MEMBER)[1], 403)
        self.assertEqual(self.s.do_project({"name": " "}, ADMIN)[1], 400)
        self.assertEqual(self.s.do_project({"name": "x" * 81}, ADMIN)[1], 400)
        self.assertEqual(self.s.do_project({"name": "הלשכה"}, ADMIN)[1], 409)
        self.assertEqual(self.s.do_project({"id": "none", "name": "x"}, ADMIN)[1], 404)
        self.assertEqual(self.s.do_entry({"project": "none", "minutes": 5}, ADMIN)[1], 400)
        self.assertEqual(self.s.do_timer({"action": "start", "project": "none"}, ADMIN)[1], 400)

    def test_an_admin_is_who_the_sign_in_says(self):
        self.assertTrue(self.state(ADMIN)["me"]["admin"])
        self.assertFalse(self.state(MEMBER)["me"]["admin"])
        self.assertFalse(self.state({"X-authentik-username": "gil", "X-authentik-groups": "not-admins"})["me"]["admin"])
        self.assertEqual(self.s.do_timer({"action": "start", "project": "office", "person": "dana"}, MEMBER)[1], 403)

    def test_the_offices_agent_is_no_admin_here(self):
        con = self.s.connect()
        con.execute("INSERT INTO people (account, display, role) VALUES ('azaria','עזריה','agent')")
        con.commit()
        con.close()
        self.assertFalse(self.state({**ADMIN, "X-authentik-username": "azaria"})["me"]["admin"])

    def test_hours_of_someone_with_no_record_are_shown(self):
        self.s.do_entry({"project": "office", "minutes": 30, "person": "gone"}, ADMIN)
        st = self.state(ADMIN)
        self.assertEqual([e["person"] for e in st["entries"]], ["gone"])
        self.assertEqual([p["account"] for p in st["people"]], ["dana", "gone"])


if __name__ == "__main__":
    unittest.main()
