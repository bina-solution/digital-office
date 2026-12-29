#!/usr/bin/env python3
"""A room used again is a meeting of its own (DGO-3853).

dgo101 met on 2026-12-03 (processed: a flow folder in its recording's session) and again on 2026-12-20 15:07
(recorded, 22 minutes, not processed yet). «פגישות» kept one row per ROOM, and every page door was the room's: the
3.12 flow folder claimed dgo101, so the 20.12 meeting had no row and no page, and once it was processed the 3.12 one
would have lost its own. A meeting is its room on one day (the day «קבצים» keeps a folder for); the room's first day
keeps the room as its address, each later day is «<room>~<date>». These tests need nothing but this file and
server.py (run: python3 test_reused_room.py, or pytest).
"""
import http.client
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from urllib.parse import urljoin

HERE = pathlib.Path(__file__).resolve().parent
TMP = os.path.realpath(tempfile.mkdtemp(prefix="meet-reused-room-"))
os.environ["MEET_RECORDINGS"] = TMP
os.environ["MEET_FLOW_DATA"] = os.path.join(TMP, "store")
os.environ["MEET_DRIVE_URL"] = ""
os.environ["MEET_RECORDER_WATCH_SECRET"] = "test"
os.environ["TZ"] = "Asia/Jerusalem"                       # the container's own (docker-compose.yml)
time.tzset()
os.environ.pop("MEET_SPEECH_URL", None)
os.environ.pop("MEET_PLANE_API_URL", None)
os.makedirs(os.environ["MEET_FLOW_DATA"])
sys.path.insert(0, str(HERE))
import server  # noqa: E402

FIRST = "020214e4-05c6-444e-ab5a-e285855c04ce"           # dgo101, 2026-12-03 20:14, processed
AGAIN = "87ad5f06-dc4f-42d8-aa38-6a2af9309174"           # dgo101, 2026-12-20 15:07, 22 minutes, not processed
ONCE = "5b1f0c55-0000-4000-8000-000000000102"            # dgo102, a room used once
REJOIN = ("6c2a0d11-0000-4000-8000-000000000107", "6c2a0d11-0000-4000-8000-000000000207")   # exu107 twice, one day
NOW = time.mktime((2026, 12, 21, 2, 0, 0, 0, 0, -1))
BASE = "https://meet.example"
TITLE = "סיור בלשכה לדוגמה"


def recording(session, name, seconds, people=("שלמה",)):
    folder = os.path.join(TMP, session)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".capture.json"), "w", encoding="utf-8") as f:
        json.dump({"recorded_seconds": seconds}, f)
    with open(os.path.join(folder, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump({"participants": [{"name": p} for p in people]}, f)
    for ext in (".mp4", ".ogg"):
        with open(os.path.join(folder, name + ext), "wb") as f:
            f.write(b"\0" * 64)
    ended = server.recording_start(name + ".mp4") + seconds
    for x in os.listdir(folder):
        os.utime(os.path.join(folder, x), (ended, ended))


def flow(session, room, started, title):
    folder = os.path.join(TMP, session, "flow")
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "flow.json"), "w", encoding="utf-8") as f:
        json.dump({"room": room, "title": title, "started": started, "session": session, "length": 2540.3}, f,
                  ensure_ascii=False)
    data = {"meeting": {"title": title, "duration": 2540.3},
            "turns": [{"id": "t1", "s": 1, "e": 3, "who": "שלמה", "text": "שלום"}],
            "tasks": [{"text": "לסדר את הפגישות"}]}
    with open(os.path.join(folder, "data.js"), "w", encoding="utf-8") as f:
        f.write("window.MEETING = " + json.dumps(data, ensure_ascii=False) + ";\n")
    return folder


def door(rooms=()):
    """prosody's captions door with no records (vps1 kept none for dgo101) and these rooms live now."""
    def answer(path, body=None):
        if path == "/rooms":
            return list(rooms)
        return [] if path == "/meetings" else {}
    server.captions_door = answer


class ReusedRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        recording(FIRST, "dgo101_2026-12-03-20-14-28", 2540)
        cls.first_flow = flow(FIRST, "dgo101", "2026-12-03 20:14", TITLE)
        recording(AGAIN, "dgo101_2026-12-20-15-07-18", 1320)
        recording(ONCE, "dgo102_2026-12-20-15-44-02", 600)
        recording(REJOIN[0], "exu107_2026-12-15-10-00-00", 600)
        recording(REJOIN[1], "exu107_2026-12-15-10-31-00", 900)

    def setUp(self):
        door()

    def rows(self):
        return {r["room"]: r for r in server._list_meetings(NOW)[0]["meetings"]}

    def test_the_address(self):
        self.assertEqual(server.meeting_of("dgo101~2026-12-20"), ("dgo101", "2026-12-20"))
        self.assertEqual(server.meeting_of("dgo101"), ("dgo101", "2026-12-03"))     # the room alone: its first day
        self.assertEqual(server.meeting_of("dgo103"), ("dgo103", None))             # a meeting still ahead
        for bad in ("dgo101~20.12", "dgo101~2026-12-20~x", "~2026-12-20", "../x", ""):
            self.assertEqual(server.meeting_of(bad), ("", None), bad)

    def test_a_series_goes_on_from_its_highest_number(self):        # DGO-3951, msg 6987
        go = server.series_room
        self.assertEqual(go("dgo101", "2026-12-22"), "dgo103")       # dgo101 again, next day: after dgo102
        self.assertEqual(go("dgo102", "2026-12-22"), "dgo103")
        self.assertEqual(go("dgo103", "2026-12-22"), "dgo103")       # the next number itself
        self.assertEqual(go("dgo150", "2026-12-22"), "dgo150")       # a number above the highest is taken as typed
        self.assertEqual(go("dgo101", "2026-12-20"), "dgo101")       # the room met that day: the same meeting
        self.assertEqual(go("dgo100", "2026-12-20"), "dgo102")       # the highest met that day: join it
        self.assertEqual(go("dgo101", "2026-12-22", {"dgo101"}), "dgo101")   # live now: stay
        self.assertEqual(go("exu107", "2026-12-22"), "exu108")
        self.assertEqual(go("xyz5", "2026-12-22"), "xyz5")           # a series that never met
        for plain in ("bina-261222-abcdef", "2026", "standup"):
            self.assertEqual(go(plain, "2026-12-22"), plain)

    def test_the_second_meeting_is_listed_as_its_own(self):
        rows = self.rows()
        again = rows.get("dgo101~2026-12-20")
        self.assertIsNotNone(again, sorted(rows))
        self.assertEqual((again["started"], again["state"], again["length_min"], again["recording"]),
                         ("2026-12-20 15:07", "first", 22, True))
        self.assertEqual((again["title"], again["series"], again["n"]), ("dgo101", "dgo", 101))
        first = rows["dgo101"]                                       # the 3.12 meeting keeps its address
        self.assertEqual((first["started"], first["state"], first["title"]), ("2026-12-03 20:14", "ready", TITLE))
        self.assertEqual(rows["dgo102"]["state"], "first")            # a room used once keeps its room
        self.assertEqual([k for k in rows if k.startswith("exu107")], ["exu107"])   # one day, two recordings: one meeting

    def test_the_meetings_as_a_calendar(self):                       # DGO-4175: what «יומן» reads
        rows = list(self.rows().values())
        doc = server.meetings_calendar(rows)
        self.assertEqual((doc["schema"], doc["he"]), ("calendar.v1", "פגישות"))
        got = {e["key"]: e for e in doc["events"]}
        again = got["dgo101~2026-12-20"]
        self.assertEqual((again["start"], again["end"], again["path"]),
                         ("2026-12-20T15:07", "2026-12-20T15:29", "flow/dgo101~2026-12-20/"))
        self.assertEqual(got["dgo101"]["title"], TITLE)
        row = {"room": "tst101", "title": "x" * 300, "start_ts": NOW, "ended_ts": NOW + 40, "length_min": 1, "state": "first"}
        self.assertEqual(server.meetings_calendar([row])["events"], [])          # a try, not a meeting
        live, = server.meetings_calendar([{**row, "state": "live", "ended_ts": None, "length_min": 0}])["events"]
        self.assertNotIn("end", live)                                           # still on: no end yet
        self.assertEqual(len(live["title"]), 200)
        night = time.mktime((2026, 10, 25, 1, 40, 0, 0, 0, 1))                   # the clock goes back at 02:00
        back, = server.meetings_calendar([{**row, "title": " ", "state": "ready", "start_ts": night, "ended_ts": night + 2400}])["events"]
        self.assertEqual((back["start"], back["title"]), ("2026-10-25T01:40", "tst101"))
        self.assertNotIn("end", back)                                           # 01:40 to 01:20 on the wall

    def test_a_calendar_keeps_what_the_list_lets_go(self):         # DGO-4175: an unprocessed one leaves the list after 14 days
        saved, server.time.time = server.time.time, lambda: NOW + 30 * 86400
        try:
            rows = server._list_meetings(NOW + 30 * 86400)[0]["meetings"]
            self.assertNotIn("dgo101~2026-12-20", {r["room"] for r in rows})
            kept = {e["key"]: e for e in server.meetings_calendar(server.with_older(rows))["events"]}
            self.assertEqual(kept["dgo101~2026-12-20"]["start"], "2026-12-20T15:07")
            self.assertEqual(len([k for k in kept if k.startswith("dgo101")]), 2)
        finally:
            server.time.time = saved

    def test_each_meeting_has_its_own_page(self):
        self.assertEqual(server.flow_file("dgo101~2026-12-20", "data.js"), (None, None))
        got, path = server.flow_file("dgo101", "data.js")
        self.assertEqual((got["session"], path), (FIRST, os.path.join(self.first_flow, "data.js")))
        doc = server.meeting_doc("dgo101~2026-12-20")
        self.assertEqual(doc["video"]["src"], f"../../recordings/{AGAIN}/dgo101_2026-12-20-15-07-18.mp4")
        self.assertEqual((doc["meeting"]["id"], doc["meeting"]["title"]), ("dgo101~2026-12-20", "dgo101"))
        info = server.flow_meeting("dgo101~2026-12-20", BASE)
        self.assertEqual((info["room"], info["state"], info["recording"]["session"]), ("dgo101~2026-12-20", "first", AGAIN))
        self.assertEqual((info["data"], info["meet_url"]), ("flow/dgo101~2026-12-20/data.js", BASE + "/dgo101"))
        old = server.flow_meeting("dgo101", BASE)
        self.assertEqual((old["state"], old["recording"]["session"], old["title"]), ("ready", FIRST, TITLE))

    def test_processed_too_both_stay(self):
        later = flow(AGAIN, "dgo101", "2026-12-20 15:07", "dgo101 · השבוע")
        try:
            rows = self.rows()
            self.assertEqual((rows["dgo101"]["title"], rows["dgo101~2026-12-20"]["title"]), (TITLE, "dgo101 · השבוע"))
            self.assertEqual(server.flow_file("dgo101~2026-12-20", "data.js")[1], os.path.join(later, "data.js"))
            self.assertEqual(server.flow_file("dgo101", "data.js")[1], os.path.join(self.first_flow, "data.js"))
            self.assertEqual(server.data_item("dgo101~2026-12-20", "task", "T1")["text"], "לסדר את הפגישות")
        finally:
            shutil.rmtree(os.path.join(TMP, AGAIN, "flow"))

    def test_its_store_is_its_own(self):
        mine, old = server.store_file("dgo101~2026-12-20", "items.json"), server.store_file("dgo101", "items.json")
        self.assertEqual(mine, os.path.join(TMP, "store", "dgo101~2026-12-20", "items.json"))
        self.assertNotEqual(mine, old)
        names, real = ["2026-12-03 · dgo101", "2026-12-20 · dgo101", "2026-12-20 · dgo102"], server.drive_folders
        server.drive_folders, server._room_folders = (lambda: names), {}
        try:                                                 # in «קבצים»: each meeting's own day folder
            self.assertEqual(server.drive_folder("dgo101"), f"/{server.DRIVE_FOLDER}/2026-12-03 · dgo101")
            self.assertEqual(server.drive_folder("dgo101~2026-12-20"), f"/{server.DRIVE_FOLDER}/2026-12-20 · dgo101")
            self.assertEqual(server.meeting_date("dgo101~2026-12-20"), "2026-12-20")
        finally:
            server.drive_folders, server._room_folders = real, {}

    def test_live_again_is_a_third_meeting(self):
        door([{"room": "dgo101", "since": NOW - 600, "people": 2, "names": ["שלמה", "עזריה"], "recording": "on"}])
        doc = server._list_meetings(NOW)[0]
        rows = {r["room"]: r for r in doc["meetings"]}
        self.assertEqual(rows["dgo101~2026-12-21"]["state"], "live")
        self.assertEqual((rows["dgo101"]["state"], rows["dgo101~2026-12-20"]["state"]), ("ready", "first"))
        self.assertEqual([(x["room"], x["key"]) for x in doc["live"]], [("dgo101", "dgo101~2026-12-21")])
        self.assertIsNone(server.live_meeting("dgo101~2026-12-20")["now"])     # the room live now is not 20.12

    def test_one_meeting_one_address(self):
        self.assertEqual(server.canonical("dgo101~2026-12-03"), "dgo101")       # its first day under a dated address
        self.assertEqual(server.canonical("dgo101~2026-12-20"), "dgo101~2026-12-20")
        self.assertEqual(server.canonical("dgo102"), "dgo102")

    def test_its_first_day_under_a_dated_address_leads_home(self):
        # the page and every file under it: one level up for each of its folders, never a loop
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Door)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        saved, server.trusted_ips = server.trusted_ips, (lambda: {"127.0.0.1"})     # the edge, a person signed in
        try:
            for path, home in (("/flow/dgo101~2026-12-03/", "/flow/dgo101/"),
                               ("/flow/dgo101~2026-12-03/meeting.json?v=2", "/flow/dgo101/meeting.json?v=2"),
                               ("/flow/dgo101~2026-12-03/uploads/a.pdf", "/flow/dgo101/uploads/a.pdf")):
                c = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
                c.request("GET", path, headers={"X-authentik-username": "owner"})
                r = c.getresponse()
                self.assertEqual((r.status, urljoin(path, r.getheader("Location") or "")), (302, home), path)
                c.close()
        finally:
            server.trusted_ips = saved
            httpd.shutdown()
            httpd.server_close()

    def test_a_first_day_never_falls_out_of_the_newest(self):
        # the room's first day is its bare address: read over the whole volume, never the newest recordings alone
        real = server.recordings
        old = {"session": "s-old", "room": "rep1", "started": "2026-01-02 10:00", "initiator": None}
        many = [{"session": f"s{i}", "room": "rep1", "started": "2026-12-01 10:00", "initiator": None} for i in range(400)]
        try:
            server.recordings = lambda limit=50: (many + [old])[:limit]
            server._days["at"] = 0.0
            self.assertEqual(server.meeting_of("rep1"), ("rep1", "2026-01-02"))
            self.assertEqual(server.canonical("rep1~2026-12-01"), "rep1~2026-12-01")
        finally:
            server.recordings, server._days["at"] = real, 0.0

    def test_a_room_used_once_live_across_midnight(self):
        # it began at 23:50 on 20.12 and its recording is stamped 00:05 on 21.12: one meeting, its room, live
        recording("7d3e0000-0000-4000-8000-000000000001", "late1_2026-12-21-00-05-00", 60)
        door([{"room": "late1", "since": time.mktime((2026, 12, 20, 23, 50, 0, 0, 0, -1)), "people": 1,
               "names": ["שלמה"], "recording": "on"}])
        doc = server._list_meetings(NOW)[0]
        self.assertEqual([(x["room"], x["key"]) for x in doc["live"]], [("late1", "late1")])
        self.assertIsNotNone(server.live_meeting("late1")["now"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
