#!/usr/bin/env python3
"""meet-zoom — the doors (app.py), asked as «פגישות», the tile and the CLI ask them. Zoom and the credential plane are
played by stand-ins; no network, a temp folder.

Run: python3 apps/meet-zoom/test_app.py     — where fastapi and httpx are installed (the app's image has fastapi; a
developer's venv has both). Where they are not, every test here says «skipped» and why: the client and the sync are
held by test_zoom_sync.py, which needs nothing.
"""
import importlib.util
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
HAVE = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))
TMP = tempfile.TemporaryDirectory()
os.environ.update(MEET_ZOOM_STATE_DIR=TMP.name, MEET_ZOOM_POLL_SECONDS="0", REDIS_HOST_INTERNAL="127.0.0.1")

if HAVE:
    from fastapi.testclient import TestClient
    import app as mz                                    # noqa: E402
    import sync                                         # noqa: E402
    import test_zoom_sync as tz                         # noqa: E402 — the stand-in for Zoom, and its meetings
    import zoom                                         # noqa: E402

KEY = {"ZOOM_ACCOUNT_ID": "acc-1", "ZOOM_CLIENT_ID": "client-1", "ZOOM_CLIENT_SECRET": "s3cr3t-value-never-shown",
       "ZOOM_USER": "shmulik@exampleu.test"}


def tearDownModule():
    TMP.cleanup()


@unittest.skipUnless(HAVE, "fastapi and httpx are not installed here")
class Doors(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.fake = tz.FakeZoom()
        self.fake.bodies.update({"MP4-shared_screen_with_speaker_view": b"V" * 900, "M4A-audio_only": b"A" * 300})
        self.fake.meetings.append(tz.meeting("u/1+a==", "2026-11-24T08:00:00Z", [
            tz.rf("MP4", "shared_screen_with_speaker_view", 900), tz.rf("M4A", "audio_only", 300)]))
        mz.LEDGER = sync.Ledger(self.dir.name)
        self.real = (mz.lease, mz.zoom.Zoom, mz.publish, mz._is_peer)
        real_zoom = zoom.Zoom
        mz.zoom.Zoom = lambda a, c, s: real_zoom(a, c, s, http=self.fake)
        mz.lease = lambda: dict(KEY)
        self.events = []
        mz.publish = lambda kind, data: self.events.append(kind)
        self.said = []
        self.c = TestClient(mz.app)

    def tearDown(self):
        mz.lease, mz.zoom.Zoom, mz.publish, mz._is_peer = self.real
        for text in self.said:
            self.assertNotIn(KEY["ZOOM_CLIENT_SECRET"], text, "the secret is in no answer")
        self.dir.cleanup()

    def get(self, path):
        r = self.c.get(path)
        self.said.append(r.text if "file/" not in path else "")
        return r

    def post(self, path, body=None):
        r = self.c.post(path, json=body or {})
        self.said.append(r.text)
        return r

    def test_who_it_is(self):
        self.assertEqual(self.get("/healthz").json(), {"ok": True})
        ops = self.get("/ops").json()
        self.assertEqual((ops["interface"], ops["service"], ops["provider"], ops["for"], ops["kind"], ops["origin"]),
                         ("meeting-provider.v1", "meet-zoom", "zoom", "meet", "external", "https://zoom.us"))
        self.assertEqual(ops["ops"], ["health", "listMeetings", "listRecordings", "sync", "outbox", "file", "taken", "refused"])
        self.assertEqual([r["rung"] for r in ops["ladder"]], ["official-api", "webapp-api", "desktop"])

    def test_with_no_key_every_door_says_so_and_nothing_breaks(self):
        def no_key():
            raise zoom.ZoomError("key-missing", "the row meet-zoom-s2s is not filled yet")
        mz.lease = no_key
        self.assertEqual(self.get("/v1/health").json()["state"], "never-polled")
        r = self.post("/v1/sync", {"dry_run": True})
        self.assertEqual((r.status_code, r.json()["ok"], r.json()["state"]), (200, False, "key-missing"))
        self.assertEqual(self.get("/v1/health").json()["state"], "key-missing", "the tile's «מה חדש?» is a dry run: its answer is the chip")
        self.assertEqual(sync.Ledger(self.dir.name).data["poll"]["state"], "key-missing", "…and it is still so after a restart")
        self.assertEqual(self.post("/v1/sync", {"wait": True}).json()["state"], "key-missing")
        self.assertEqual(self.get("/v1/meetings").json()["state"], "key-missing")
        self.assertEqual(self.get("/v1/recordings").json(), {"ok": True, "state": "listed", "recordings": []})

    def test_a_round_fetches_and_offers_and_meetings_takes(self):
        dry = self.post("/v1/sync", {"dry_run": True}).json()
        self.assertEqual((dry["ok"], dry["listed"], len(dry["would_fetch"]), dry["fetched"]), (True, 1, 1, []))
        out = self.post("/v1/sync", {"wait": True}).json()            # the CLI's way: the round's own answer
        self.assertEqual((out["ok"], len(out["fetched"])), (True, 1), out)
        rid = out["fetched"][0]
        rec, = self.get("/v1/recordings").json()["recordings"]
        self.assertEqual((rec["id"], rec["state"], rec["topic"], rec["uuid"]), (rid, "ready", "פגישה עם ספק", "u/1+a=="))
        health = self.get("/v1/health").json()
        self.assertEqual((health["state"], health["waiting_for_meet"], health["round_running"]), ("ready", 1, False))
        r = self.get("/v1/outbox")
        self.assertEqual((r.status_code, r.json()["state"]), (403, "not-for-you"), "what waits for «פגישות» is for «פגישות»")
        mz._is_peer = lambda request: True
        item, = self.get("/v1/outbox").json()["items"]
        mz._is_peer = self.real[3]
        self.assertEqual((item["id"], item["take"], item["start_time"]), (rid, "video.mp4", "2026-11-24T08:00:00Z"))
        # a recording's bytes, and the words about it, are for «פגישות» alone
        for r in (self.get("/v1/outbox/%s/file/video.mp4" % rid), self.post("/v1/outbox/%s/taken" % rid, {"session": "s", "file": "f"}),
                  self.post("/v1/outbox/%s/refused" % rid, {"why": "x"})):
            self.assertEqual((r.status_code, r.json()["state"]), (403, "not-for-you"))
        mz._is_peer = lambda request: True
        self.assertEqual(self.get("/v1/outbox/%s/file/video.mp4" % rid).content, b"V" * 900)
        self.assertEqual(self.get("/v1/outbox/%s/file/ledger.json" % rid).status_code, 404)
        self.assertEqual(self.get("/v1/outbox/nope/file/video.mp4").status_code, 404)
        r = self.post("/v1/outbox/%s/refused" % rid, {"why": "not enough room on the recorder's disk"}).json()
        self.assertEqual((r["state"], r["recording"]["meet_says"]["why"]), ("noted", "not enough room on the recorder's disk"))
        r = self.post("/v1/outbox/%s/taken" % rid, {"session": "zoom-abc", "file": "zoom-261124-1000_2026-11-24-10-00-00.mp4"}).json()
        self.assertEqual((r["state"], r["recording"]["state"], r["recording"]["session"], r["recording"]["meet_says"]),
                         ("taken", "taken", "zoom-abc", None))
        self.assertEqual(self.get("/v1/outbox").json()["items"], [])
        self.assertFalse(os.path.exists(os.path.join(mz.LEDGER.outbox, rid)), "our copy is let go")
        self.assertEqual(self.post("/v1/outbox/nope/taken", {}).status_code, 404)
        self.assertEqual(self.events.count("zoom.recording.synced"), 1)
        self.post("/v1/outbox/%s/taken" % rid, {"session": "again", "file": "f"})
        self.assertEqual(self.events.count("zoom.recording.synced"), 1, "said once, however often «taken» is told")

    def test_the_tiles_round_runs_on_its_own_and_is_followed(self):
        import time
        r = self.post("/v1/sync")
        self.assertEqual((r.status_code, r.json()["state"]), (202, "started"), "longer than any proxy waits: it runs on its own")
        for _ in range(100):
            h = self.get("/v1/health").json()
            if not h["round_running"] and h["last_round"]:
                break
            time.sleep(0.05)
        self.assertEqual((h["state"], h["waiting_for_meet"]), ("ready", 1), h)

    def test_a_number_that_is_not_one_is_not_an_error(self):
        self.assertEqual(self.post("/v1/sync", {"dry_run": True, "days": "many"}).status_code, 200)
        self.assertEqual(self.post("/v1/sync", ["not", "an", "object"]).status_code in (200, 202), True)
        import time
        for _ in range(200):                                  # that one started a real round: let it end before tearDown
            if not mz._round.locked():
                break
            time.sleep(0.02)
        time.sleep(0.1)
        self.assertEqual(mz._days("400"), 365)
        self.assertEqual(mz._days("400", type("R", (), {"client": type("C", (), {"host": "10.0.0.9"})()})()), 31,
                         "from the shared network a round looks back a month at most")

    def test_zooms_own_list_is_read_now(self):
        m, = self.get("/v1/meetings?days=30").json()["meetings"]
        self.assertEqual((m["topic"], m["finished"], m["files"]), ("פגישה עם ספק", True, ["M4A", "MP4"]))

    def test_the_stream_that_does_not_answer_is_a_state_not_an_error(self):
        r = self.get("/v1/flow?n=5")
        self.assertEqual((r.status_code, r.json()["ok"], r.json()["events"]), (200, False, []))


if __name__ == "__main__":
    unittest.main(verbosity=1)
