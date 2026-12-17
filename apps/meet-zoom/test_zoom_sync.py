#!/usr/bin/env python3
"""meet-zoom — the Zoom client and one round of the sync, against a stand-in for Zoom (no network, a temp folder).

Run: python3 apps/meet-zoom/test_zoom_sync.py
"""
import base64
import hashlib
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sync                                             # noqa: E402
import zoom                                             # noqa: E402

ACCOUNT, CLIENT, SECRET = "acc-1", "client-1", "s3cr3t-value-never-shown"


def rf(kind, rtype, size, status="completed", name=None):
    return {"id": name or (kind + rtype), "file_type": kind, "recording_type": rtype, "status": status, "file_size": size,
            "download_url": "https://files.zoom.test/%s" % (name or (kind + "-" + rtype))}


def meeting(uuid, start, files, topic="פגישה עם ספק", host="shmulik@exampleu.test"):
    return {"uuid": uuid, "id": 9000 + len(uuid), "topic": topic, "start_time": start, "duration": 42, "host_email": host,
            "recording_files": files}


class FakeZoom:
    """Zoom's doors as zoom.http calls them. `meetings` is what the account holds; `bodies` what each file is."""

    def __init__(self):
        self.meetings, self.bodies, self.calls = [], {}, []
        self.tokens, self.refuse_token, self.expire_next, self.list_answer, self.page_size = 0, False, 0, None, 2

    def __call__(self, method, url, headers, data=None, dest=None, timeout=60):
        self.calls.append((method, url.split("?")[0], "dest" if dest else ""))
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.netloc == "zoom.us" and u.path == "/oauth/token":
            want = "Basic " + base64.b64encode(("%s:%s" % (CLIENT, SECRET)).encode()).decode()
            if self.refuse_token or headers.get("Authorization") != want or q.get("account_id") != ACCOUNT:
                return 401, {}, json.dumps({"reason": "Invalid client_id or client_secret", "error": "invalid_client"}).encode()
            self.tokens += 1
            return 200, {}, json.dumps({"access_token": "tok-%d" % self.tokens, "expires_in": 3600}).encode()
        if headers.get("Authorization") != "Bearer tok-%d" % self.tokens or self.expire_next > 0:
            self.expire_next -= 1 if self.expire_next > 0 else 0
            return 401, {}, json.dumps({"code": 124, "message": "Invalid access token."}).encode()
        if u.netloc == "files.zoom.test":
            body = self.bodies.get(u.path.lstrip("/"))
            if body is None:
                return 404, {}, b""
            with open(dest, "wb") as f:
                f.write(body)
            return 200, {}, {"bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        if u.path.startswith("/v2/users/") and u.path.endswith("/recordings"):
            if self.list_answer:
                return self.list_answer
            inside = [m for m in self.meetings if q["from"] <= m["start_time"][:10] <= q["to"]]
            at = int(q.get("next_page_token") or 0)
            page, more = inside[at:at + self.page_size], at + self.page_size < len(inside)
            return 200, {}, json.dumps({"meetings": page, "next_page_token": str(at + self.page_size) if more else ""}).encode()
        return 404, {}, json.dumps({"code": 1001, "message": "not here"}).encode()

    def downloads(self):
        return [c for c in self.calls if c[2] == "dest"]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1_795_500_000.0]                    # 2026-11-24
        self.fake = FakeZoom()
        self.z = zoom.Zoom(ACCOUNT, CLIENT, SECRET, http=self.fake, clock=lambda: self.now[0])
        self.ledger = sync.Ledger(os.path.join(self.tmp.name, "data"), clock=lambda: self.now[0])
        self.events = []
        self.today = date(2026, 11, 24)
        # the machine's own free disk is not what these tests are about: the sync keeps DISK_RESERVE (2 GB) free and
        # refuses a download below it, and the Dell's runner had less than that during a proof — every recording was
        # refused there, «not enough values to unpack» (209's proof, 2026-12-03). The test of that rule sets its own.
        self._disk_usage = sync.shutil.disk_usage
        sync.shutil.disk_usage = lambda p: type("U", (), {"free": sync.DISK_RESERVE + (1 << 40)})()

    def tearDown(self):
        sync.shutil.disk_usage = self._disk_usage
        self.tmp.cleanup()

    def poll(self, **kw):
        return sync.poll(self.z, self.ledger, "shmulik@exampleu.test", today=self.today,
                         publish=lambda kind, data: self.events.append((kind, data)), **kw)

    def full(self, uuid="u/1+a==", start="2026-11-24T08:00:00Z"):
        self.fake.bodies.update({"MP4-shared_screen_with_speaker_view": b"V" * 900, "M4A-audio_only": b"A" * 300,
                                 "TRANSCRIPT-audio_transcript": b"WEBVTT"})
        m = meeting(uuid, start, [rf("MP4", "shared_screen_with_speaker_view", 900), rf("MP4", "gallery_view", 5000, name="gal"),
                                  rf("M4A", "audio_only", 300), rf("TRANSCRIPT", "audio_transcript", 6)])
        self.fake.meetings.append(m)
        return m


class ZoomClient(Base):
    def test_the_token_is_asked_once_and_again_only_when_it_ends(self):
        self.assertEqual(self.z.token(), "tok-1")
        self.assertEqual(self.z.token(), "tok-1")
        self.assertEqual(self.fake.tokens, 1)
        self.now[0] += 3600 - 30                         # inside its last minute
        self.assertEqual(self.z.token(), "tok-2")

    def test_missing_and_refused_values_have_their_own_states(self):
        with self.assertRaises(zoom.ZoomError) as c:
            zoom.Zoom(ACCOUNT, "", SECRET)
        self.assertEqual(c.exception.state, "key-missing")
        self.fake.refuse_token = True
        with self.assertRaises(zoom.ZoomError) as c:
            self.z.token()
        self.assertEqual(c.exception.state, "key-refused")
        self.assertIn("Invalid client_id", c.exception.detail)

    def test_a_token_that_ended_early_is_renewed_once(self):
        self.full()
        self.z.token()
        self.fake.expire_next = 1
        got = self.z.recordings("shmulik@exampleu.test", date(2026, 11, 1), self.today)
        self.assertEqual(len(got), 1)
        self.assertEqual(self.fake.tokens, 2)

    def test_scope_and_rate_have_their_own_states(self):
        self.fake.list_answer = (400, {}, json.dumps({"code": 4711, "message": "Invalid access token, does not contain scopes:[cloud_recording:read:list_user_recordings:admin]."}).encode())
        with self.assertRaises(zoom.ZoomError) as c:
            self.z.recordings("x@y", date(2026, 11, 1), self.today)
        self.assertEqual(c.exception.state, "scope-missing")
        self.assertIn("cloud_recording:read:list_user_recordings:admin", c.exception.detail)
        self.fake.list_answer = (429, {"Retry-After": "17"}, json.dumps({"message": "You have reached the maximum per-second rate limit"}).encode())
        with self.assertRaises(zoom.ZoomError) as c:
            self.z.recordings("x@y", date(2026, 11, 1), self.today)
        self.assertEqual((c.exception.state, c.exception.retry_after), ("rate-limited", 17))

    def test_recordings_are_asked_a_month_at_a_time_page_by_page_once_each(self):
        for i, day in enumerate(("2026-10-05", "2026-10-20", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-23")):
            self.fake.meetings.append(meeting("u%d" % i, day + "T10:00:00Z", [rf("M4A", "audio_only", 1)]))
        got = self.z.recordings("shmulik@exampleu.test", date(2026, 10, 1), self.today)
        self.assertEqual([m["uuid"] for m in got], ["u0", "u1", "u2", "u3", "u4", "u5"])
        lists = [c for c in self.fake.calls if c[1].endswith("/recordings")]
        # 1.10–30.10 holds two meetings (one page of two); 31.10–24.11 holds four (two pages): three asks, no more
        self.assertEqual(len(lists), 3, "a window of 30 days at most, and a page at a time")
        self.assertIn("shmulik@exampleu.test", lists[0][1])

    def test_the_video_is_the_shared_screen_with_the_speaker_and_only_finished_files_count(self):
        m = meeting("u", "2026-11-24T08:00:00Z", [rf("MP4", "gallery_view", 50), rf("MP4", "shared_screen_with_speaker_view", 10),
                                                 rf("M4A", "audio_only", 3), rf("CHAT", "chat_file", 1)])
        got = zoom.pick_files(m)
        self.assertEqual((got["video"]["recording_type"], got["audio"]["file_type"], got["pieces"]),
                         ("shared_screen_with_speaker_view", "M4A", 1))
        self.assertTrue(zoom.ready(m))
        m["recording_files"].append(rf("TRANSCRIPT", "audio_transcript", 0, status="processing"))
        self.assertTrue(zoom.ready(m), "Zoom's own transcript still being made does not hold the meeting back")
        m["recording_files"].append(rf("MP4", "speaker_view", 0, status="processing", name="sv"))
        self.assertFalse(zoom.ready(m), "Zoom is still writing one of its videos")
        self.assertFalse(zoom.ready(meeting("e", "2026-11-24T08:00:00Z", [])))

    def test_a_recording_in_several_pieces_is_counted(self):
        a = dict(rf("MP4", "shared_screen_with_speaker_view", 10, name="p1"), recording_start="2026-11-24T08:00:00Z")
        b = dict(rf("MP4", "shared_screen_with_speaker_view", 12, name="p2"), recording_start="2026-11-24T08:40:00Z")
        self.assertEqual(zoom.pick_files(meeting("u", "2026-11-24T08:00:00Z", [a, b]))["pieces"], 2)
        self.assertEqual(zoom.pick_files(meeting("u", "2026-11-24T08:00:00Z", [a]))["pieces"], 1)

    def test_the_key_never_follows_a_redirect(self):
        seen = []

        class Stop(Exception):
            pass

        def opener(req, timeout=60):
            seen.append(req)
            raise Stop()
        real = zoom.urllib.request.urlopen
        zoom.urllib.request.urlopen = opener
        try:
            with self.assertRaises(Stop):
                zoom.http("GET", "https://zoom.test/file", {"Authorization": "Bearer t", "Accept": "x"})
        finally:
            zoom.urllib.request.urlopen = real
        req, = seen
        self.assertEqual(req.unredirected_hdrs.get("Authorization"), "Bearer t", "sent on this request…")
        self.assertNotIn("Authorization", req.headers, "…and not copied to the CDN a 302 leads to")

    def test_the_secret_is_in_no_word_the_client_says(self):
        self.fake.refuse_token = True
        try:
            self.z.token()
        except zoom.ZoomError as e:
            said = "%s %r %s" % (e, e, e.detail)
        self.assertNotIn(SECRET, said + repr(self.z) + str(self.z))


class OneRound(Base):
    def test_a_finished_meeting_is_fetched_and_offered(self):
        self.full()
        out = self.poll()
        self.assertEqual((out["ok"], out["listed"], out["new"], len(out["fetched"])), (True, 1, 1, 1), out)
        rid = out["fetched"][0]
        folder = os.path.join(self.ledger.outbox, rid)
        self.assertEqual(sorted(os.listdir(folder)), ["video.mp4"], "one file: the one «פגישות» takes")
        self.assertEqual([c[1] for c in self.fake.calls if c[2] == "dest"], ["https://files.zoom.test/MP4-shared_screen_with_speaker_view"])
        self.assertEqual(os.path.getsize(os.path.join(folder, "video.mp4")), 900, "the shared-screen view, not the gallery")
        item, = self.ledger.outbox_items()
        self.assertEqual((item["source"], item["source_id"], item["take"], item["when"], item["room_hint"], item["title"]),
                         ("zoom", "u/1+a==", "video.mp4", "2026-11-24 08:00:00", "zoom-261124-0800", "פגישה עם ספק"))
        self.assertEqual([k for k, _ in self.events], ["zoom.recording.seen", "zoom.recording.fetched"])
        self.assertTrue(self.ledger.file_path(rid, "video.mp4").endswith("video.mp4"))
        self.assertIsNone(self.ledger.file_path(rid, "../ledger.json"))
        self.assertIsNone(self.ledger.file_path("nope", "video.mp4"))

    def test_the_second_round_fetches_nothing_again(self):
        self.full()
        self.poll()
        n = len(self.fake.downloads())
        out = self.poll()
        self.assertEqual((out["new"], out["fetched"], len(self.fake.downloads())), (0, [], n))

    def test_a_meeting_zoom_is_still_writing_waits_and_is_fetched_later(self):
        m = self.full()
        m["recording_files"][0]["status"] = "processing"
        out = self.poll()
        self.assertEqual((out["fetched"], len(out["waiting"])), ([], 1))
        self.assertEqual(self.ledger.get(m["uuid"])["state"], "seen")
        self.assertFalse(os.listdir(self.ledger.outbox))
        m["recording_files"][0]["status"] = "completed"
        self.assertEqual(len(self.poll()["fetched"]), 1)

    def test_a_file_that_arrives_short_fails_the_fetch_and_is_tried_again_later(self):
        m = self.full()
        self.fake.bodies["MP4-shared_screen_with_speaker_view"] = b"V" * 10         # Zoom lists 900
        out = self.poll()
        r = self.ledger.get(m["uuid"])
        self.assertEqual((out["fetched"], r["state"], r["tries"]), ([], "failed", 1))
        self.assertIn("900", r["why"])
        self.assertFalse(os.listdir(self.ledger.outbox), "a half fetch is never offered")
        self.assertEqual(self.ledger.outbox_items(), [])
        self.assertEqual(self.events[-1][0], "zoom.sync.failed")
        self.fake.bodies["MP4-shared_screen_with_speaker_view"] = b"V" * 900
        self.assertEqual(self.poll()["fetched"], [], "not before its time")
        self.now[0] += 301
        self.assertEqual(len(self.poll()["fetched"]), 1)

    def test_zoom_saying_not_now_is_said_and_remembered(self):
        self.fake.list_answer = (429, {"Retry-After": "5"}, b'{"message": "rate"}')
        out = self.poll()
        self.assertEqual((out["ok"], out["state"]), (False, "rate-limited"))
        self.assertEqual(sync.Ledger(self.ledger.folder).data["poll"]["state"], "rate-limited")
        self.fake.list_answer = None
        self.fake.refuse_token, self.z._token = True, ""
        self.assertEqual(self.poll()["state"], "key-refused")

    def test_taken_lets_go_of_our_copy_once(self):
        m = self.full()
        rid = self.poll()["fetched"][0]
        r = self.ledger.taken(rid, "zoom-abc", "zoom-261124-0800_2026-11-24-08-00-00.mp4")
        self.assertEqual((r["state"], r["session"]), ("taken", "zoom-abc"))
        self.assertFalse(os.path.exists(os.path.join(self.ledger.outbox, rid)))
        self.assertEqual(self.ledger.outbox_items(), [])
        self.assertIsNone(self.ledger.file_path(rid, "video.mp4"))
        self.assertEqual(self.ledger.taken(rid, "other", "x.mp4")["session"], "zoom-abc", "said twice, kept as first said")
        self.assertIsNone(self.ledger.taken("nope", "s", "f"))
        self.assertEqual(self.poll()["fetched"], [], "and a taken meeting is not fetched again")
        self.assertEqual(self.ledger.get(m["uuid"])["state"], "taken")

    def test_a_recording_in_several_pieces_is_not_taken_in_part(self):
        self.fake.bodies.update({"p1": b"V" * 10, "p2": b"W" * 12})
        self.fake.meetings.append(meeting("u/2", "2026-11-24T08:00:00Z", [
            dict(rf("MP4", "shared_screen_with_speaker_view", 10, name="p1"), recording_start="2026-11-24T08:00:00Z"),
            dict(rf("MP4", "shared_screen_with_speaker_view", 12, name="p2"), recording_start="2026-11-24T08:40:00Z")]))
        out = self.poll()
        self.assertEqual((out["fetched"], len(out["failed"])), ([], 1), out)
        r = self.ledger.get("u/2")
        self.assertEqual(r["state"], "failed")
        self.assertTrue(r["why"].startswith("several-pieces"), r["why"])
        self.assertEqual([c for c in self.fake.calls if c[2] == "dest"], [], "not a byte of a part")
        self.assertEqual(self.poll()["failed"], [], "and not tried again every round")

    def test_a_disk_without_room_is_said_and_nothing_is_fetched(self):
        self.full()
        real = sync.shutil.disk_usage
        sync.shutil.disk_usage = lambda p: type("U", (), {"free": sync.DISK_RESERVE + 899})()
        try:
            out = self.poll()
        finally:
            sync.shutil.disk_usage = real
        self.assertEqual((out["ok"], out["state"], out["fetched"]), (False, "disk-low", []), out)
        self.assertEqual(self.ledger.data["poll"]["state"], "disk-low")
        self.assertEqual(self.ledger.get("u/1+a==")["state"], "seen", "not failed: it waits in Zoom's cloud")
        self.assertEqual(self.poll()["fetched"], [self.ledger.get("u/1+a==")["id"]], "the next round with room fetches it")

    def test_no_more_than_two_wait_for_meetings(self):
        for i in range(3):
            self.full(uuid="u%d" % i, start="2026-11-24T0%d:00:00Z" % (i + 1))
        out = self.poll()
        self.assertEqual((len(out["fetched"]), out["held"]), (2, 1), out)
        self.assertEqual(len(self.ledger.outbox_items()), 2)
        first = self.ledger.outbox_items()[0]["id"]
        self.ledger.taken(first, "zoom-x", "x.mp4")
        self.assertEqual(len(self.poll()["fetched"]), 1, "«פגישות» took one: the next one comes")

    def test_a_ledger_that_cannot_be_read_is_kept_beside_and_said(self):
        with open(self.ledger.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        again = sync.Ledger(self.ledger.folder, clock=lambda: 1700000000)
        self.assertEqual(again.data["recordings"], {})
        self.assertTrue(again.set_aside.startswith("ledger.json.bad-1700000000"), again.set_aside)
        with open(os.path.join(self.ledger.folder, "ledger.json.bad-1700000000"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "{not json", "what the office knew is kept, not overwritten")
        with open(self.ledger.path, "w", encoding="utf-8") as f:
            f.write("[1, 2]")
        self.assertEqual(sync.Ledger(self.ledger.folder, clock=lambda: 1700000001).data["recordings"], {}, "a list is not a ledger")

    def test_what_meetings_said_about_an_offered_recording_is_kept_until_it_is_taken(self):
        self.full()
        rid = self.poll()["fetched"][0]
        item, = self.ledger.outbox_items()
        self.assertEqual(item["start_time"], "2026-11-24T08:00:00Z", "Zoom's own time, in UTC: «פגישות» stamps it on its own clock")
        r = self.ledger.refused(rid, "not enough room on the recorder's disk")
        self.assertEqual((r["state"], r["meet_says"]["why"]), ("ready", "not enough room on the recorder's disk"))
        self.assertEqual(len(self.ledger.outbox_items()), 1, "it stays offered")
        self.assertTrue(self.ledger.file_path(rid, "video.mp4"), "and our copy stays")
        again = sync.Ledger(self.ledger.folder)
        self.assertEqual(again.by_id(rid)["meet_says"]["why"], "not enough room on the recorder's disk", "kept across a restart")
        self.assertIsNone(self.ledger.refused("nope", "x"))
        r = self.ledger.taken(rid, "zoom-abc", "a.mp4")
        self.assertNotIn("meet_says", r, "taken: what was said before is no longer true")
        self.assertIsNone(self.ledger.refused(rid, "late"), "a taken recording is not «refused» afterwards")

    def test_a_dry_run_writes_nothing(self):
        self.full()
        out = self.poll(dry_run=True)
        self.assertEqual((len(out["would_fetch"]), out["fetched"]), (1, []))
        self.assertEqual((self.ledger.all(), os.listdir(self.ledger.outbox), self.events, self.fake.downloads()), ([], [], [], []))
        self.assertFalse(os.path.exists(self.ledger.path))

    def test_sound_alone_is_offered_as_sound(self):
        self.fake.bodies["M4A-audio_only"] = b"A" * 300
        self.fake.meetings.append(meeting("only-sound", "2026-11-23T15:30:00Z", [rf("M4A", "audio_only", 300)]))
        self.poll()
        item, = self.ledger.outbox_items()
        self.assertEqual((item["take"], item["room_hint"]), ("audio.m4a", "zoom-261123-1530"))

    def test_the_ledger_is_read_back_and_holds_no_secret(self):
        self.full()
        self.poll()
        again = sync.Ledger(self.ledger.folder)
        self.assertEqual([r["state"] for r in again.all()], ["ready"])
        for folder, _, names in os.walk(self.ledger.folder):
            for n in names:
                with open(os.path.join(folder, n), "rb") as f:
                    body = f.read()
                self.assertNotIn(SECRET.encode(), body, n)
                self.assertNotIn(b"tok-", body, n)

    def test_one_meeting_can_be_asked_by_name(self):
        self.full("a", "2026-11-20T08:00:00Z")
        self.full("b", "2026-11-21T08:00:00Z")
        out = self.poll(only_uuid="b")
        self.assertEqual(len(out["fetched"]), 1)
        self.assertEqual([r["uuid"] for r in self.ledger.all()], ["b"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
