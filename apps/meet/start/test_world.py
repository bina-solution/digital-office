#!/usr/bin/env python3
"""The meetings as a place in Sky City (world.py, DGO-4674): what it gives fits the city's contract, a meeting keeps its table from its
first minute to its last, a check's meeting is nobody's, and neither door says which meeting it is. Run: python3 test_world.py"""
import http.client
import json
import os
import pathlib
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="meet-world-")
os.environ.update(MEET_RECORDINGS=TMP, MEET_FLOW_DATA=os.path.join(TMP, "store"), MEET_DRIVE_URL="", MEET_RECORDER_WATCH_SECRET="test", TZ="Asia/Jerusalem")
time.tzset()
sys.path.insert(0, str(HERE))
import server  # noqa: E402
import world  # noqa: E402

T0 = 1798558800                                            # 2026-12-29 17:40 in Jerusalem


def room(name, people=2, since=T0, node=None):
    return {"room": name, "node": node or name + "-node", "people": people, "hosts": 1, "names": ["Dana Levi"], "since": since}


class TheFloor(unittest.TestCase):
    def test_fits_the_citys_contract(self):
        doc = world.world()
        self.assertEqual((doc["schema"], doc["now"]), ("world.v1", "/.well-known/world-now.json"))
        ids = [r["i"] for r in doc["floor"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(len(ids), 120)
        for r in doc["floor"]:
            self.assertRegex(r["i"], r"^[A-Za-z0-9_.-]{1,60}$")
            self.assertLessEqual(abs(r["x"]), 17)
            self.assertLessEqual(abs(r["z"]), 11.6)
        self.assertTrue(set(world.TABLES) | {"meetings"} <= set(ids), "it speaks of a thing that does not stand there")

    def test_no_page_that_does_something_by_being_looked_at(self):
        self.assertFalse([r for r in world.FLOOR + world.PIECES if re.match(r"/(new|r/)", r.get("path", ""))])


class TheHall(unittest.TestCase):
    def hall(self, *rounds, quiet=lambda r: False):
        it = iter(rounds)
        h = world.Hall(lambda: next(it), quiet)
        return [h.told(h.rooms() or [])["now"] for _ in rounds]

    def test_nobody_meets(self):
        for none in ([], None, [room("empty", people=0)]):
            self.assertEqual(self.hall(none)[0], {"meetings": {"s": "quiet", "he": "אין פגישה כרגע", "en": "No meeting right now"}})

    def test_a_meeting_keeps_its_table(self):
        a, b, c = room("a"), room("b", people=1, since=T0 + 600), room("c", since=T0 + 900)
        first, second, third = self.hall([b, a], [b], [c, b])
        self.assertEqual(first["table-1"], {"s": "ok", "he": "פגישה עכשיו · 2 משתתפים · מ־17:40", "en": "Meeting now · 2 people · since 17:40"})
        self.assertIn("משתתף אחד", first["table-2"]["he"])
        self.assertEqual(first["meetings"]["he"], "2 פגישות מתקיימות עכשיו")
        self.assertEqual(set(second), {"table-2", "meetings"}, "a meeting moved because another ended")
        self.assertEqual(second["meetings"]["he"], "פגישה אחת מתקיימת עכשיו")
        self.assertIn("17:55", third["table-1"]["he"])

    def test_more_meetings_than_tables(self):
        now = self.hall([room(str(n), since=T0 + n) for n in range(6)])[0]
        self.assertEqual(set(now), {*world.TABLES, "meetings"})
        self.assertEqual(now["meetings"]["en"], "6 meetings are held now")

    def test_a_check_is_nobodys_meeting(self):
        asked = []
        got = self.hall([room("qa"), room("a")], [room("qa"), room("a")], quiet=lambda r: asked.append(r["room"]) or r["room"] == "qa")
        self.assertEqual((asked.count("qa"), set(got[1])), (1, {"table-1", "meetings"}))

    def test_a_meeting_a_check_came_into_later_is_a_checks(self):
        users = [[], ["qa-host"]]
        got = self.hall([room("a")], [room("a")], quiet=lambda r: bool(users.pop(0)))
        self.assertEqual([len(g) for g in got], [2, 1], "that it was nobody's check a minute ago is not for ever")

    def test_who_does_not_answer_is_not_asked_by_each_who_waits(self):
        asked = []

        def away():
            asked.append(1)
            raise OSError("away")
        h = world.Hall(away)
        for _ in range(5):
            with self.assertRaises(OSError):
                h.now()
        self.assertEqual(len(asked), 1)

    def test_what_is_no_room(self):
        self.assertEqual(set(self.hall([None, "x", {"people": 3}, room("a"), {**room("b"), "since": "soon"}])[0]), {"table-1", "meetings"})


class TheDoors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Door)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        c.request("GET", path)
        r = c.getresponse()
        return r.status, r.read().decode("utf-8")

    def setUp(self):
        self.was, server.HALL = server.captions_door, world.Hall(lambda: server.captions_door("/rooms"), server.a_check)

    def tearDown(self):
        server.captions_door = self.was

    def test_with_no_sign_in_and_never_which_meeting(self):
        def door(path, body=None):
            return {"/rooms": [room("secret-room-7"), room("qa-room")], "/meetings": [{"id": "1", "room": "secret-room-7", "live": True}, {"id": "2", "room": "QA-room", "live": True}],
                    "/meetings/1": {"users": ["dana"]}, "/meetings/2": {"users": ["qa-host"]}}[path]
        server.captions_door = door
        self.assertEqual(json.loads(self.get("/.well-known/world.json")[1])["schema"], "world.v1")
        self.assertEqual([server.a_check({"room": "x", "users": u}) for u in (["qa-host"], ["dana"], [])], [True, False, False])
        code, text = self.get("/.well-known/world-now.json")
        self.assertEqual((code, set(json.loads(text)["now"])), (200, {"table-1", "meetings"}))
        for word in ("secret", "Dana", "node", "dana"):
            self.assertNotIn(word, text)
        self.assertEqual(self.get("/recordings")[0], 401, "a page of a person's opened to nobody")

    def test_a_server_that_does_not_answer_is_not_no_meeting(self):
        def away(path, body=None):
            raise OSError("away")
        server.captions_door = away
        self.assertEqual(self.get("/.well-known/world-now.json")[0], 503)


if __name__ == "__main__":
    unittest.main()
