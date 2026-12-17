#!/usr/bin/env python3
"""A meeting approves its own items (DGO-2865). nty101 (2026-11-30) is the case: its page on Examplen's office said «12 פריטים
מחכים לאישור» four days after the owner's «קדימה» — nothing but a click per item ever stored a state, and on vps1 311
decisions of 29 meetings waited the same way. These tests hold server.approve_meeting and the thread's rule, on the
local store (MEET_FLOW_DATA) with Plane played by a stand-in; run: python3 test_flow_approve.py, or pytest.
"""
import os
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="meet-flow-approve-")
os.environ["MEET_RECORDINGS"] = TMP
os.environ["MEET_FLOW_DATA"] = os.path.join(TMP, "store")
os.environ["MEET_DRIVE_URL"] = ""
os.makedirs(os.environ["MEET_FLOW_DATA"])
sys.path.insert(0, str(HERE))
import server  # noqa: E402

ROOM = "nty101"
DATA = [{"kind": "decision", "id": "D1", "text": "הלשכה נקראת «דוגמה»", "t": 10.0},
        {"kind": "decision", "id": "D2", "text": "הכתובת של הלשכה", "t": 20.0},
        {"kind": "task", "id": "T1", "text": "להקים את הלשכה של דוגמה", "t": 30.0, "owner": "שלמה", "due": None,
         "context": None},
        {"kind": "task", "id": "T2", "text": "קבוצת טלגרם לדוגמה", "t": 40.0, "owner": None, "due": None, "context": None},
        {"kind": "question", "id": "Q1", "text": "האם מותר?", "t": 50.0}]


class ApproveMeeting(unittest.TestCase):
    def setUp(self):
        self.filed = []
        self.plane_down = False
        self.saved = (server.flows, server.folder_index, server.file_task, server.PLANE_API)
        server.flows = lambda: [{"room": ROOM, "folder": os.path.join(TMP, "flow")}]
        server.folder_index = lambda folder, text=False: {"items": [dict(i) for i in DATA]}

        self.while_filing = None

        def file_task(room, iid, task, who):
            if self.plane_down:
                return None, "Plane did not answer: timed out"
            if not task["text"]:
                return None, "the task has no text"
            if self.while_filing:
                self.while_filing(iid)
            self.filed.append((room, iid, task["text"], task["owner"]))
            return {"id": f"uuid-{iid}", "key": f"MEET-{len(self.filed)}", "url": f"https://console/#/{iid}"}, None
        server.file_task = file_task
        server.PLANE_API = "http://project-pln:80"
        server.meta_put(ROOM, "items.json", server.meta_dump({}))

    def tearDown(self):
        server.flows, server.folder_index, server.file_task, server.PLANE_API = self.saved

    def stored(self):
        return server.items_of(ROOM, strict=True, fresh=True)

    def test_untouched_items_are_approved_tasks_filed_once(self):
        got = server.approve_meeting(ROOM)
        self.assertEqual(sorted(got["approved"]), ["decision:D1", "decision:D2", "task:T1", "task:T2"])
        self.assertEqual(got["failed"], [])
        st = self.stored()
        self.assertEqual({k: e["state"] for k, e in st.items()},
                         {"decision:D1": "approved", "decision:D2": "approved", "task:T1": "approved",
                          "task:T2": "approved"})
        self.assertEqual(st["task:T1"]["plane"]["key"], "MEET-1")
        self.assertEqual(st["decision:D1"]["by"], {"username": "meeting", "name": "הפגישה"})
        self.assertEqual(self.filed[0], (ROOM, "T1", "להקים את הלשכה של דוגמה", "שלמה"))
        self.assertNotIn("question:Q1", st)                             # a question stays an open question
        self.assertEqual(server.approve_meeting(ROOM), {"approved": [], "failed": []})
        self.assertEqual(len(self.filed), 2)                            # never a second Plane item
        c = server.counts_of({"keys": [f"{i['kind']}:{i['id']}" for i in DATA]}, st)
        self.assertEqual((c["proposed"], c["approved"]), (0, 4))

    def test_what_a_person_did_stands(self):
        who = {"username": "examplen", "name": "דוגמה"}
        server.change_item(ROOM, who, {"kind": "decision", "id": "D1", "action": "reject"})
        server.change_item(ROOM, who, {"kind": "decision", "id": "D2", "action": "reopen"})
        got = server.approve_meeting(ROOM)
        self.assertEqual(sorted(got["approved"]), ["task:T1", "task:T2"])
        st = self.stored()
        self.assertEqual((st["decision:D1"]["state"], st["decision:D2"]["state"]), ("rejected", "proposed"))
        got = server.approve_meeting(ROOM, touched=True)                 # an explicit «קדימה»: the reopened one too
        self.assertEqual(got["approved"], ["decision:D2"])
        self.assertEqual(self.stored()["decision:D1"]["state"], "rejected")

    def test_a_task_plane_refused_waits_for_the_next_pass(self):
        self.plane_down = True
        got = server.approve_meeting(ROOM)
        self.assertEqual(sorted(got["approved"]), ["decision:D1", "decision:D2"])
        self.assertEqual(got["failed"], ["task:T1: Plane did not answer: timed out"])   # the rest wait: no 20 s each
        self.assertNotIn("task:T1", self.stored())
        self.plane_down = False
        self.assertEqual(sorted(server.approve_meeting(ROOM)["approved"]), ["task:T1", "task:T2"])

    def test_one_task_refused_does_not_hold_the_others(self):
        DATA[2]["text"] = ""
        try:
            got = server.approve_meeting(ROOM)
        finally:
            DATA[2]["text"] = "להקים את הלשכה של דוגמה"
        self.assertEqual(got["failed"], ["task:T1: the task has no text"])
        self.assertIn("task:T2", got["approved"])

    def test_the_lock_needs_no_writable_disk(self):                  # meet-start runs read_only: true, no tmpfs
        ro = tempfile.mkdtemp(prefix="ro-", dir=TMP)
        os.chmod(ro, 0o500)
        was = os.environ.get("TMPDIR")
        os.environ["TMPDIR"] = ro
        tempfile.tempdir = None
        try:
            self.assertEqual(len(server.approve_meeting(ROOM)["approved"]), 4)
        finally:
            os.chmod(ro, 0o700)
            os.environ.pop("TMPDIR") if was is None else os.environ.update(TMPDIR=was)
            tempfile.tempdir = None

    def test_a_reject_made_while_plane_is_asked_stands(self):
        who = {"username": "examplen", "name": "דוגמה"}

        def reject(iid):                                             # a person, in the page, while T1 is filed
            if iid == "T1":
                for t in ("T1", "T2"):
                    server.change_item(ROOM, who, {"kind": "task", "id": t, "action": "reject"})
        self.while_filing = reject
        got = server.approve_meeting(ROOM)
        self.assertEqual(sorted(got["approved"]), ["decision:D1", "decision:D2"])
        self.assertEqual(got["failed"], [])
        st = self.stored()
        self.assertEqual((st["task:T1"]["state"], st["task:T2"]["state"]), ("rejected", "rejected"))
        self.assertEqual([f[1] for f in self.filed], ["T1"])                # T2 never asked Plane

    def test_an_office_without_plane_leaves_its_tasks(self):
        server.PLANE_API = ""
        got = server.approve_meeting(ROOM)
        self.assertEqual(got, {"approved": ["decision:D1", "decision:D2"], "failed": []})
        self.assertEqual(self.filed, [])

    def test_a_linked_task_is_kept(self):
        server.meta_put(ROOM, "items.json", server.meta_dump({"task:T1": {
            "kind": "task", "id": "T1", "state": "approved", "fields": {},
            "plane": {"key": "DGO-2740", "url": "https://x", "id": ""}}}))
        got = server.approve_meeting(ROOM)
        self.assertNotIn("task:T1", got["approved"])
        self.assertEqual(self.stored()["task:T1"]["plane"]["key"], "DGO-2740")
        self.assertEqual([f[1] for f in self.filed], ["T2"])


if __name__ == "__main__":
    unittest.main()
