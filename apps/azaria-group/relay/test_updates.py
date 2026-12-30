#!/usr/bin/env python3
"""The items' events in the group (updates.py, DGO-3317, msg 4661), without redis, Plane or Telegram:
python3 -m unittest test_updates. One message per window, each ref a hidden link to the main console, the pictures as
an album told by their bytes — and each event told ONCE, whatever a timeout, a refusal or a restart does (DGO-2147)."""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)

import reports
import updates

LINK = "https://console.bina-solutions.digital-office.co.il/go/"
T0 = 1797150000.0                     # 2026-12-13 08:20 UTC
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (824).to_bytes(4, "big") + (1830).to_bytes(4, "big") + b"\0" * 40
JPG = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
       b"\xff\xc0\x00\x11\x08" + (600).to_bytes(2, "big") + (800).to_bytes(2, "big") + b"\x03" + b"\0" * 30)
TALL = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (500).to_bytes(4, "big") + (12000).to_bytes(4, "big") + b"\0" * 40


class Redis:
    """A stream and a few keys, as the relay's client answers: lists of strings."""

    def __init__(self):
        self.stream, self.kv = [], {}

    def add(self, t, etype, ref, title="", link=LINK):
        eid = "%d-0" % int(t * 1000)
        verb = {"task.created": "new", "task.commented": "comment", "task.attached": "attach"}.get(etype)
        data = {"ref": ref, "verb": verb} if verb else {"ref": ref, "state": "בוצע", "via": "board"}
        self.stream.append([eid, ["type", etype, "title", title or "x", "at", "2026-12-13T00:00:00Z", "app",
                                  "project-pln", "link", (link or "") + ref, "data", json.dumps(data)]])
        return eid

    def cmd(self, op, *a):
        key = lambda e: tuple(int(x) for x in e[0].split("-"))           # noqa: E731
        if op == "XRANGE":
            after = tuple(int(x) for x in a[1].lstrip("(").split("-"))
            return [e for e in self.stream if key(e) > after][:int(a[-1])]
        if op == "XREVRANGE":
            return list(reversed(self.stream))[:int(a[-1])]
        if op == "SET":
            self.kv[a[0]] = a[1]
            return "OK"
        raise AssertionError(op)


class Plane:
    """Plane's answers for a few items: their names, comments and files (created_at as Plane writes it)."""
    base, key = "http://project-pln:80/api/v1/workspaces/bina", "k"

    def __init__(self, items=None, down=False):
        self.items, self.down, self.calls = items or {}, down, []

    def call(self, path, body=None, timeout=20):
        self.calls.append(path)
        if self.down:
            raise ConnectionError("Plane did not answer")
        if path.startswith("/work-items/"):
            ref = path.split("/")[2]
            it = self.items.get(ref) or {}
            return {"id": "i-" + ref, "project": "p1", "name": it.get("name", "")}
        ref = path.split("/issues/i-")[1].split("/")[0]
        it = self.items.get(ref) or {}
        if "/comments/" in path:
            return {"results": [{"id": "c%d" % n, "created_at": at, "comment_html": "<p>%s</p>" % words}
                                for n, (at, words) in enumerate(it.get("comments") or [])]}
        if "/issue-attachments/" in path:
            return [{"id": aid, "created_at": at, "attributes": {"name": name, "type": typ, "size": len(data)}}
                    for aid, (at, name, typ, data) in (it.get("files") or {}).items()]
        raise AssertionError(path)


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat()


class Window(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        # these tests read the Hebrew message: a Hebrew DGO, whatever /registry/locale.json says where they run
        import language
        hebrew = os.path.join(self.dir, "locale.json")
        with open(hebrew, "w", encoding="utf-8") as f:
            json.dump({"active": "he"}, f)
        was = os.environ.get("OFFICE_LOCALE_FILE")
        os.environ["OFFICE_LOCALE_FILE"] = hebrew
        language._SEEN.update(mtime=None, doc=language.FALLBACK)

        def language_back():
            if was is None:
                os.environ.pop("OFFICE_LOCALE_FILE", None)
            else:
                os.environ["OFFICE_LOCALE_FILE"] = was
            language._SEEN.update(mtime=None, doc=language.FALLBACK)
        self.addCleanup(language_back)
        self.r, self.plane = Redis(), Plane()
        self.t = [T0]
        self.posts, self.failures, self.at, self.echoed = [], [], [], []
        # every kind, every 5 minutes: what these cases are about. An office starts quieter (DGO-4636; its own case below)
        self.full = {"window": 5, "photos": True, "kinds": {"created": True, "comment": True, "files": True}}
        self.settings = self.full
        self.quiet = False
        self.r.add(T0 - 600, "task.commented", "DGO-1")             # the past: never posted
        self.up = self.make()
        self.up.tick()                                              # the first start: the stream's end

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def make(self, files_down=False):
        files = {aid: data for it in self.plane.items.values() for aid, (_, _, _, data) in (it.get("files") or {}).items()}

        def fetch(plane, f):
            if files_down:
                raise ConnectionError("the store did not answer")
            return files[f["aid"]]
        return updates.Updates(lambda: {"updates": self.settings} if self.settings else {}, lambda: self.r,
                               lambda: self.plane, self.post, os.path.join(self.dir, "updates.json"), LINK,
                               clock=lambda: self.t[0], quiet=lambda t: self.quiet, log=lambda *a: None,
                               fetch=fetch, zone=(datetime.timezone.utc, "UTC"),
                               echo=lambda m: self.echoed.append(m) or "")

    def post(self, method, fields, files=()):
        """Telegram: the Message(s) it made — one per picture of an album, the caption on the first."""
        if self.failures:
            raise self.failures.pop(0)
        self.posts.append((method, fields, [(f, n) for f, n, _ in files]))
        self.at.append(self.t[0])
        words = fields.get("text") or fields.get("caption") or (fields.get("media") or [{}])[0].get("caption")
        made = [{"message_id": 9000 + 10 * len(self.posts) + n, "chat": {"id": -100},
                 ("text" if method == "sendMessage" else "caption"): words if n == 0 else None}
                for n in range(len(fields.get("media") or [0]))]
        return made if method == "sendMediaGroup" else made[0]

    def run_to(self, t):
        while self.t[0] < t:
            self.t[0] += 15
            self.up.tick()

    def text(self, n=0):
        method, fields, _ = self.posts[n]
        return fields.get("text") or fields.get("caption") or fields["media"][0].get("caption")

    def test_an_english_dgo_reads_its_task_updates_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — Examplef's group is English and read
        # «עדכוני משימות». The language comes the way the relay reads it: language.py, from a compiled locale.json.
        import language
        d = tempfile.mkdtemp()
        path = os.path.join(d, "locale.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"active": "en"}, f)
        old = os.environ.get("OFFICE_LOCALE_FILE")
        os.environ["OFFICE_LOCALE_FILE"] = path

        def back():
            if old is None:
                os.environ.pop("OFFICE_LOCALE_FILE", None)
            else:
                os.environ["OFFICE_LOCALE_FILE"] = old
            language._SEEN.update(mtime=None, doc=language.FALLBACK)
            shutil.rmtree(d, ignore_errors=True)
        self.addCleanup(back)
        self.plane.items = {"DGO-3318": {"name": "Rebuild every old image from its sources"},
                            "DGO-3316": {"comments": [(iso(T0 + 59), "Progress 12:20Z: issue committed and pushed "
                                                                     "(d061dd55d, issues/x.yaml). More.")]}}
        self.r.add(T0 + 10, "task.created", "DGO-3318", link="http://console.localhost/go/")
        self.r.add(T0 + 60, "task.commented", "DGO-3316")
        self.r.add(T0 + 200, "task.done", "DGO-3318")
        self.run_to(T0 + 10 + 300 + updates.GRACE_S + 15)
        (method, fields, files), = self.posts
        lines = fields["text"].split("\n")
        self.assertEqual(lines[0], updates.LRM + "Task updates · " + updates.LRM + "08:20–08:25 UTC" + updates.LRM)
        self.assertEqual(lines[1], updates.LRM + "DGO-3318 opened: " + updates.own(
            "Rebuild every old image from its sources") + " · done")
        self.assertEqual(lines[2], updates.LRM + "DGO-3316 a comment: " + updates.own("issue committed and pushed"))
        self.assertNotRegex(fields["text"], "[א-ת]", "no Hebrew word of the DGO's own")
        text = fields["text"].encode("utf-16-le")
        for e in [e for e in fields["entities"] if e["type"] == "text_link"]:
            shown = text[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le")
            self.assertEqual(e["url"], LINK + shown, "the one-character mark keeps every link on its ref")

    def test_the_words_are_hebrews_where_the_language_cannot_be_told_and_more_is_said_in_either(self):
        self.assertIs(updates.words("fr"), updates.WORDS["he"])
        self.assertEqual(updates.more(1, updates.WORDS["he"]), "ועוד משימה אחת")
        self.assertEqual(updates.more(3, updates.WORDS["he"]), "ועוד 3 משימות")
        self.assertEqual(updates.more(1, updates.WORDS["en"]), "and one more item")
        self.assertEqual(updates.more(3, updates.WORDS["en"]), "and 3 more items")
        self.assertEqual(set(updates.WORDS["he"]), set(updates.WORDS["en"]), "every word in both languages")

    def test_one_window_is_one_message_each_ref_a_hidden_link_to_the_main_console(self):
        self.plane.items = {"DGO-3318": {"name": "עדכון לשכה כפעולה אחת: בונה מחדש כל תמונה ישנה מהמקורות"},
                            "DGO-3316": {"comments": [(iso(T0 + 59), "Progress 12:20Z: issue committed and pushed "
                                                                     "(d061dd55d, issues/x.yaml). More.")]}}
        self.r.add(T0 + 10, "task.created", "DGO-3318", link="http://console.localhost/go/")
        self.r.add(T0 + 60, "task.commented", "DGO-3316")
        self.r.add(T0 + 200, "task.done", "DGO-3318")
        self.run_to(T0 + 10 + 300)
        self.assertEqual(self.posts, [], "the window is still open")
        self.run_to(T0 + 10 + 300 + updates.GRACE_S + 15)
        (method, fields, files), = self.posts
        self.assertEqual(method, "sendMessage")
        text = fields["text"]
        lines = text.split("\n")
        self.assertEqual(lines[0], updates.RLM + "עדכוני משימות · " + updates.LRM + "08:20–08:25 UTC" + updates.LRM)
        self.assertEqual(lines[1], updates.RLM + "DGO-3318 נפתחה: " + updates.own(
            "עדכון לשכה כפעולה אחת: בונה מחדש כל תמונה ישנה מהמקורות") + " · הושלמה")
        self.assertEqual(lines[2], updates.RLM + "DGO-3316 תגובה: " + updates.own("issue committed and pushed"))
        links = [e for e in fields["entities"] if e["type"] == "text_link"]
        utf16 = text.encode("utf-16-le")
        for e in links:
            shown = utf16[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le")
            self.assertEqual(e["url"], LINK + shown, "the ref is the link, the address never shown")
        self.assertEqual([e["url"] for e in links], [LINK + "DGO-3318", LINK + "DGO-3316"])
        self.assertNotIn("localhost", json.dumps(fields))
        self.assertTrue(fields["link_preview_options"]["is_disabled"])
        # the bot never hears itself: the message it made goes on the group's stream, and its number is kept
        (made,), = [self.echoed]
        self.assertEqual((made["message_id"], made["text"]), (9010, text))
        self.assertEqual(self.up.state["last"]["msgs"], [9010])

    def test_at_most_one_message_in_a_window_the_next_event_opens_the_next(self):
        self.r.add(T0 + 10, "task.created", "DGO-1", title="נפתח DGO-1: אחת")
        self.r.add(T0 + 320, "task.created", "DGO-2", title="נפתח DGO-2: שתיים")
        self.run_to(T0 + 320 + 300 + updates.GRACE_S + 30)
        self.assertEqual(len(self.posts), 2)
        self.assertIn("DGO-1", self.text(0))
        self.assertNotIn("DGO-2", self.text(0))
        self.assertIn("DGO-2", self.text(1))

    def test_a_kind_switched_off_is_left_out_and_edits_are_off_as_an_office_starts(self):
        self.settings = {**self.full, "kinds": {**self.full["kinds"], "comment": False}}
        self.r.add(T0 + 10, "task.commented", "DGO-1")
        self.r.add(T0 + 20, "task.edited", "DGO-2")
        self.r.add(T0 + 30, "task.cancelled", "DGO-3")
        self.run_to(T0 + 400)
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn("DGO-1", self.text())
        self.assertNotIn("DGO-2", self.text())
        self.assertIn("DGO-3 בוטלה", self.text())

    def test_an_answer_that_was_lost_is_never_sent_again(self):
        self.failures = [reports.MaybeSent("טלגרם לא ענה אחרי השליחה")]
        self.r.add(T0 + 10, "task.done", "DGO-7")
        self.run_to(T0 + 2000)
        self.assertEqual(self.posts, [], "never a second try of what may be in the group already")
        self.assertTrue(self.up.state["last"]["result"].startswith(updates.MAYBE))

    def test_a_refusal_is_tried_again_and_the_message_goes_once(self):
        self.failures = [RuntimeError("טלגרם לא הושג — ננסה שוב")]
        self.r.add(T0 + 10, "task.done", "DGO-7")
        self.run_to(T0 + 340)
        self.assertEqual(self.posts, [])
        self.run_to(T0 + 340 + updates.RETRY_S + 30)
        self.assertEqual(len(self.posts), 1)
        self.run_to(T0 + 3000)
        self.assertEqual(len(self.posts), 1, "once")

    def test_a_restart_in_the_middle_of_a_send_never_sends_it_twice(self):
        self.r.add(T0 + 10, "task.done", "DGO-7")

        def crash(method, fields, files=()):
            raise KeyboardInterrupt                     # the service stopped while Telegram was being asked
        self.run_to(T0 + 300)                           # gathered on time (one look at T0+400 alone is a backlog)
        self.up.post = crash
        self.t[0] = T0 + 400
        with self.assertRaises(KeyboardInterrupt):
            self.up.tick()
        self.up = self.make()                           # the next run reads the record
        self.run_to(T0 + 3000)
        self.assertEqual(self.posts, [])

    def test_an_event_told_once_is_never_told_again_even_from_an_older_cursor(self):
        self.r.add(T0 + 10, "task.done", "DGO-7")
        self.run_to(T0 + 400)
        self.assertEqual(len(self.posts), 1)
        self.up.state["cursor"] = self.r.stream[0][0]   # a record from before it was told — the keys still hold
        self.run_to(T0 + 3000)
        self.assertEqual(len(self.posts), 1)

    def test_pictures_go_as_one_album_told_by_their_bytes_the_text_its_caption(self):
        self.plane.items = {"DGO-3313": {"files": {
            "a1": (iso(T0 + 11), "exw-report.json", "application/json", b'{"a": 1}'),
            "a2": (iso(T0 + 11), "tg--1001234567890-4655", "application/octet-stream", PNG),   # the group's photo
            "a3": (iso(T0 + 12), "computers.jpg", "image/jpeg", JPG)}}}
        self.up = self.make()
        self.r.add(T0 + 12, "task.attached", "DGO-3313")
        self.run_to(T0 + 400)
        (method, fields, files), = self.posts
        self.assertEqual(method, "sendMediaGroup")
        self.assertEqual([n for _, n in files], ["p0.png", "p1.jpg"])
        cap = fields["media"][0]
        self.assertIn("DGO-3313 2 צילומים, קובץ", cap["caption"])
        self.assertEqual(cap["caption_entities"][1]["url"], LINK + "DGO-3313")
        self.assertEqual(self.up.state["last"]["photos"], 2)
        self.assertEqual([m["caption"] for m in self.echoed], [cap["caption"]], "the album's words, once")
        self.assertEqual(self.up.state["last"]["msgs"], [9010, 9011])

    def test_one_picture_is_a_photo_and_a_picture_past_telegrams_limits_is_a_file(self):
        self.plane.items = {"DGO-9": {"files": {"a1": (iso(T0 + 11), "shot.png", "image/png", PNG),
                                                "a2": (iso(T0 + 11), "page.png", "image/png", TALL)}}}
        self.up = self.make()
        self.r.add(T0 + 12, "task.attached", "DGO-9")
        self.run_to(T0 + 400)
        (method, fields, files), = self.posts
        self.assertEqual((method, files), ("sendPhoto", [("photo", "p0.png")]))
        self.assertNotIn("photo", fields, "the file is the field itself, never an attach:// of a group")
        self.assertIn("DGO-9 צילום, קובץ", fields["caption"])

    def test_a_long_message_goes_as_words_then_its_album(self):
        long = "x" * 60
        self.plane.items = {"DGO-%d" % n: {"name": long + str(n), "comments": [(iso(T0 + 20), "y" * 70)]}
                            for n in range(1, 13)}
        self.plane.items["DGO-1"]["files"] = {"a1": (iso(T0 + 11), "a.png", "image/png", PNG),
                                              "a2": (iso(T0 + 11), "b.png", "image/png", PNG)}
        self.up = self.make()
        self.r.add(T0 + 10, "task.attached", "DGO-1")
        for n in range(2, 13):
            self.r.add(T0 + 10 + n, "task.created", "DGO-%d" % n)
            self.r.add(T0 + 30 + n, "task.commented", "DGO-%d" % n)
        self.run_to(T0 + 400)
        self.assertGreater(updates.u16(self.posts[0][1]["text"]), updates.CAPTION)
        self.assertEqual([m for m, _, _ in self.posts], ["sendMessage", "sendMediaGroup"])
        self.assertNotIn("caption", self.posts[1][1]["media"][0])

    def test_pictures_telegram_refuses_leave_the_words_to_go_alone(self):
        self.plane.items = {"DGO-9": {"files": {"a1": (iso(T0 + 11), "a.png", "image/png", PNG),
                                                "a2": (iso(T0 + 11), "b.png", "image/png", PNG)}}}
        self.up = self.make()
        refused = RuntimeError("Telegram: Bad Request: PHOTO_INVALID_DIMENSIONS")
        refused.kind = updates.kind_of_failure(400)
        self.failures = [refused]
        self.r.add(T0 + 12, "task.attached", "DGO-9")
        self.run_to(T0 + 400)
        (method, fields, files), = self.posts
        self.assertEqual(method, "sendMessage")
        self.assertIn("DGO-9 2 צילומים", fields["text"])

    # ── the second reader's cases (DGO-3317) ──
    def test_a_comment_written_at_a_windows_edge_is_told_once_never_again_as_a_bare_line(self):
        self.plane.items = {"DGO-5": {"comments": [(iso(T0 + 10), "first words here"),
                                                   (iso(T0 + 315), "second words here")]}}
        self.r.add(T0 + 10, "task.commented", "DGO-5")
        self.r.add(T0 + 316, "task.commented", "DGO-5")        # its event after the close, its write inside the grace
        self.run_to(T0 + 2000)
        self.assertEqual(len(self.posts), 1, [self.text(n) for n in range(len(self.posts))])
        self.assertIn("DGO-5 2 תגובות, האחרונה: " + updates.own("second words here"), self.text())

    def test_a_backlog_after_a_restart_is_one_message_never_one_a_tick(self):
        for n, at in enumerate((10, 420, 840, 1260, 1680, 2100), start=1):
            self.r.add(T0 + at, "task.done", "DGO-%d" % n)
        self.t[0] = T0 + 3000                                   # the relay was down for all of it
        self.run_to(T0 + 3600)
        self.assertEqual(len(self.posts), 1)
        for n in range(1, 7):
            self.assertIn("DGO-%d הושלמה" % n, self.text())

    def test_a_message_waits_a_whole_window_after_the_last_one_went(self):
        self.failures = [RuntimeError("טלגרם לא הושג — ננסה שוב")] * 8      # Telegram away for eight minutes
        self.r.add(T0 + 10, "task.done", "DGO-1")
        self.r.add(T0 + 320, "task.done", "DGO-2")
        self.run_to(T0 + 3000)
        self.assertEqual(len(self.posts), 2, "never lost to five tries of a Telegram that was not reached")
        self.assertGreaterEqual(self.at[1] - self.at[0], 300, "a whole window after the one that went")
        self.assertIn("DGO-1", self.text(0))
        self.assertIn("DGO-2", self.text(1))

    def test_pictures_that_cannot_be_read_again_after_a_restart_leave_the_words_to_go(self):
        self.plane.items = {"DGO-9": {"files": {"a1": (iso(T0 + 11), "a.png", "image/png", PNG),
                                                "a2": (iso(T0 + 11), "b.png", "image/png", PNG)}}}
        self.up = self.make()
        self.failures = [RuntimeError("טלגרם לא הושג — ננסה שוב")]
        self.r.add(T0 + 12, "task.attached", "DGO-9")
        self.run_to(T0 + 340)                                   # built, its album not sent
        self.assertEqual(self.posts, [])
        self.up = self.make(files_down=True)                    # the restart: the bytes are gone, the store is away
        self.run_to(T0 + 600)
        (method, fields, files), = self.posts
        self.assertEqual(method, "sendMessage")
        self.assertIn("DGO-9 2 צילומים", fields["text"])

    def test_a_telegram_5xx_may_have_posted_it_and_it_is_never_sent_again(self):
        def http(url, body, ctype, timeout):
            # the real poster, its HTTP call answered 502 (Telegram's front, after its back may have posted)
            err = RuntimeError("Telegram: Bad Gateway")
            err.code, err.description = 502, "Telegram: Bad Gateway"
            raise err
        self.up.post = updates.telegram_send(lambda: "123:TOKEN", lambda: "-100", send=http)
        self.r.add(T0 + 10, "task.done", "DGO-7")
        self.run_to(T0 + 3000)
        self.assertTrue(self.up.state["last"]["result"].startswith(updates.MAYBE), self.up.state["last"])
        self.assertNotIn("TOKEN", json.dumps(self.up.state, ensure_ascii=False))

    def test_an_item_plane_returns_without_its_id_keeps_the_streams_counts(self):
        self.plane.call = lambda path, body=None, timeout=20: {"name": "שם"}       # no id, no project
        self.r.add(T0 + 10, "task.commented", "DGO-8")
        self.r.add(T0 + 20, "task.attached", "DGO-8")
        self.run_to(T0 + 400)
        self.assertIn("DGO-8 תגובה · צורפו קבצים", self.text())

    def test_an_echo_that_breaks_after_the_message_went_never_sends_it_again(self):
        self.up.echo = lambda message: 1 / 0
        self.r.add(T0 + 10, "task.done", "DGO-7")
        self.run_to(T0 + 3000)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.up.state["last"]["result"], updates.SENT)

    def test_flood_control_never_drops_the_pictures(self):
        self.plane.items = {"DGO-9": {"files": {"a1": (iso(T0 + 11), "a.png", "image/png", PNG),
                                                "a2": (iso(T0 + 11), "b.png", "image/png", PNG)}}}
        self.up = self.make()
        later = RuntimeError("Telegram: Too Many Requests: retry after 30")
        later.kind = updates.kind_of_failure(429)
        self.failures = [later]
        self.r.add(T0 + 12, "task.attached", "DGO-9")
        self.run_to(T0 + 600)
        self.assertEqual([m for m, _, _ in self.posts], ["sendMediaGroup"])

    def test_plane_away_the_lines_are_said_from_the_streams_own_titles(self):
        self.plane.down = True
        self.r.add(T0 + 10, "task.created", "KNST-30", title="נפתח KNST-30: ענן הכנסת: תקציר של פוסט")
        self.r.add(T0 + 20, "task.done", "DGO-1651", title="DGO-1651 · הסיסמה של redis → בוצע")
        self.r.add(T0 + 30, "task.attached", "DGO-5")
        self.run_to(T0 + 400)
        text = self.text()
        self.assertIn("KNST-30 נפתחה: " + updates.own("ענן הכנסת: תקציר של פוסט"), text)
        self.assertIn("DGO-1651 הושלמה: " + updates.own("הסיסמה של redis"), text)
        self.assertIn("DGO-5 צורפו קבצים", text)

    def test_on_shabbat_everything_is_gathered_and_goes_out_once_at_its_end(self):
        self.quiet = True
        self.r.add(T0 + 10, "task.done", "DGO-1")
        self.r.add(T0 + 3600, "task.done", "DGO-2")
        self.run_to(T0 + 7200)
        self.assertEqual(self.posts, [])
        self.quiet = False
        self.run_to(T0 + 7300)
        self.assertEqual(len(self.posts), 1)
        self.assertIn("DGO-1", self.text())
        self.assertIn("DGO-2", self.text())

    def test_switched_off_nothing_goes_and_switched_on_the_past_never_does(self):
        self.settings = {**self.full, "on": False}
        self.r.add(T0 + 10, "task.done", "DGO-1")
        self.run_to(T0 + 600)
        self.settings = {**self.full, "on": True}
        self.r.add(T0 + 700, "task.done", "DGO-2")
        self.run_to(T0 + 1100)
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn("DGO-1", self.text())

    def test_no_emoji_reaches_the_group_and_the_screen_reads_the_next_and_the_last(self):
        self.plane.items = {"DGO-3316": {"name": "Desk marks 💯 on a group message — a failure must be 💔"}}
        self.r.add(T0 + 10, "task.created", "DGO-3316")
        self.run_to(T0 + 100)
        mirror = json.loads(self.r.kv[updates.STATE_KEY])
        self.assertEqual((mirror["next"]["events"], mirror["next"]["items"]), (1, 1))
        self.run_to(T0 + 400)
        self.assertNotIn("💯", self.text())
        mirror = json.loads(self.r.kv[updates.STATE_KEY])
        self.assertIsNone(mirror["next"])
        self.assertEqual((mirror["last"]["result"], mirror["last"]["lines"]), (updates.SENT, 1))
        self.assertTrue(mirror["examples"]["created"].startswith("DGO-3316 נפתחה: "))


class Words(unittest.TestCase):
    """The simulation's own lines (DGO-3317, 13:31Z), ported word for word."""

    def test_an_english_dgo_reads_why_a_message_did_not_go_out_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the screen says is in the DGO's language too; the state words it
        # compares («נשלח», «אולי נשלח») stay as reports.py keeps them
        tests_offline.speak(self, "en")
        post = updates.telegram_send(lambda: "", lambda: "")
        with self.assertRaisesRegex(reports.Waits, r"^no group with an id is chosen"):
            post("sendMessage", {"text": "x"})
        post = updates.telegram_send(lambda: "", lambda: "-100")
        with self.assertRaisesRegex(reports.Waits, r"^the bot has no token \(Secrets\)$"):
            post("sendMessage", {"text": "x"})
        self.assertEqual(updates.words()["retry"] % "timed out", "failed: timed out — it will be tried again")
        self.assertEqual((updates.SENT, updates.MAYBE), (reports.SENT, reports.MAYBE))

    def test_a_gist_drops_a_heads_time_a_path_and_keeps_its_first_sentence(self):
        self.assertEqual(updates.gist("Progress 12:20Z: issue committed and pushed (d061dd55d, issues/a.yaml). More.",
                                      "DGO-3316"), "issue committed and pushed")
        self.assertEqual(updates.gist("**Baseline — EXW read as its client reads it (step 6 of the plan)**\nrest",
                                      "DGO-3313"), "Baseline — EXW read as its client reads it (step 6 of the plan)")
        self.assertEqual(updates.gist("מחקר · 2026-12-13 12:19 UTC (הודעה 4656)\n\nDGO-3314 — the search", "DGO-3314"),
                         "the search")
        self.assertEqual(updates.gist("HP worker, end of this round (03:24–04:3xZ):\n- one", "DGO-3299"),
                         "HP worker, end of this round (03:24–04:3xZ)", "a heading's colon is not the gist's end")
        # the desk's stamp head, a date and a time ending in «x», with an aside: the gist is what follows (msg 6227)
        self.assertEqual(updates.gist("שולחן הקבוצה, 20.12 01:0xZ: עבודה שלא נעשה לה commit, והסשן שכתב אותה כבר לא "
                                      "מחזיק אף דלת (./dgo agent orphans, DGO-3671). הקבצים נשארים.", "DGO-3700"),
                         "עבודה שלא נעשה לה commit, והסשן שכתב אותה כבר לא מחזיק אף דלת")
        self.assertEqual(updates.gist("נמדד 20.12 00:5xZ (סבב השולחן): ברשימה של עזריה יש שיחות.", "DGO-3636"),
                         "ברשימה של עזריה יש שיחות")
        self.assertEqual(updates.short_name("msg 4658 · שפת המוצר", 60), "שפת המוצר")
        self.assertEqual(len(updates.cut("א" * 100, 70)), 70)

    def test_a_file_a_line_names_opens_in_the_files_app_never_on_the_web(self):
        # the owner, msg 5821 (DGO-3660): msg 5820's line «DGO-3540 תגובה: …איך follow.sh מחיל את הבחירה…» linked to
        # the web site follow.sh; the office's file is said with its address in «קבצים» inside it
        import say_group
        saved = (say_group.FILES, say_group.DRIVE, os.environ.get("DGO_OFFICE_ID"))
        say_group.FILES, say_group.DRIVE = (lambda: ["scripts/follow.sh"]), (lambda: "drive_host-dgo")
        os.environ["DGO_OFFICE_ID"] = "hp-laptop"
        try:
            msg = updates.compose([{"ref": "DGO-3540", "n_comments": 1,
                                    "comments": ["ההחלטה איך follow.sh מחיל את הבחירה"]}], T0, T0 + 300, LINK)
        finally:
            say_group.FILES, say_group.DRIVE = saved[0], saved[1]
            os.environ.pop("DGO_OFFICE_ID", None) if saved[2] is None else os.environ.update(DGO_OFFICE_ID=saved[2])
        utf16 = msg["text"].encode("utf-16-le")
        links = [(utf16[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le"), e["url"])
                 for e in msg["entities"] if e["type"] == "text_link"]
        self.assertEqual(links, [("DGO-3540", LINK + "DGO-3540"),
                                 ("follow.sh", "https://console.bina-solutions.digital-office.co.il/go/drive.hp-laptop"
                                               "/open/pc2NyaXB0cy9mb2xsb3cuc2g?drive=drive_host-dgo")])

    def test_the_same_words_on_many_items_are_one_line_with_every_ref(self):
        # the owner, msg 6227 («מה זה מה קורה פה זה באג») on msg 6226: one note of the desk on ten items came as ten
        # lines of the same cut words, and one more note on two items as two (DGO-3829). Now: one line each.
        orphans = ("שולחן הקבוצה, 20.12 01:0xZ: עבודה שלא נעשה לה commit, והסשן שכתב אותה כבר לא מחזיק אף דלת "
                   "(./dgo agent orphans, DGO-3671). הקבצים נשארים.")
        sweep = "נמדד 20.12 00:5xZ (סבב השולחן): ברשימה של עזריה יש מ-18.12 12:00 שיחות."
        ten = ["DGO-3360", "DGO-3605", "DGO-3635", "DGO-3646", "DGO-3650", "DGO-3686", "DGO-3700", "DGO-3703",
               "DGO-3799", "EXW-12"]
        items = ([{"ref": r_, "n_comments": 1, "comments": [sweep]} for r_ in ("DGO-3636", "DGO-3676")]
                 + [{"ref": r_, "n_comments": 1, "comments": [orphans]} for r_ in ten])
        msg = updates.compose(items, T0, T0 + 300, LINK)
        lines = msg["text"].split("\n")
        self.assertEqual(len(lines), 3, "the header and one line for each distinct note")
        self.assertEqual(lines[1], updates.RLM + "DGO-3636, DGO-3676 תגובה: " + updates.own("ברשימה של עזריה יש מ-18.12 12:00 שיחות"))
        self.assertEqual(lines[2], updates.RLM + ", ".join(ten) + " תגובה: "
                         + updates.own("עבודה שלא נעשה לה commit, והסשן שכתב אותה כבר לא מחזיק אף דלת"))
        self.assertNotIn("20.12", msg["text"], "the desk's stamp head is no gist")
        utf16 = msg["text"].encode("utf-16-le")
        links = [(utf16[2 * e["offset"]:2 * (e["offset"] + e["length"])].decode("utf-16-le"), e["url"])
                 for e in msg["entities"] if e["type"] == "text_link"]
        self.assertEqual(links, [(r_, LINK + r_) for r_ in ["DGO-3636", "DGO-3676"] + ten], "every ref is its own link")
        self.assertEqual(msg["lines"], ["DGO-3636", "DGO-3676"] + ten, "every item is told")

    def test_the_poster_hands_back_the_message_telegram_made_and_never_the_token(self):
        calls = []

        def http(url, body, ctype, timeout):
            calls.append((url.split("/")[-1], ctype.split(";")[0], json.loads(body)["chat_id"]))
            return {"ok": True, "result": {"message_id": 4776, "chat": {"id": -100}}}
        post = updates.telegram_send(lambda: "123:TOKEN", lambda: "-100", send=http)
        self.assertEqual(post("sendMessage", {"text": "x"}), {"message_id": 4776, "chat": {"id": -100}})
        self.assertEqual(calls, [("sendMessage", "application/json", "-100")])

    def test_a_picture_is_told_by_its_first_bytes_and_telegrams_limits(self):
        self.assertEqual(updates.picture(PNG), ("png", 824, 1830))
        self.assertEqual(updates.picture(JPG), ("jpg", 800, 600))
        self.assertIsNone(updates.picture(b'{"a": 1}'))
        self.assertEqual(updates.photo_ok(PNG), "png")
        self.assertIsNone(updates.photo_ok(TALL), "12000 high: Telegram refuses it as a photo")

    def test_the_settings_are_the_defaults_under_what_the_office_chose(self):
        st = updates.settings_of({"updates": {"window": 10, "kinds": {"comment": False, "nope": True}, "on": "yes"}})
        self.assertEqual((st["window"], st["on"], st["kinds"]["comment"], st["kinds"]["created"], st["kinds"]["edits"]),
                         (10, True, False, False, False))
        self.assertNotIn("nope", st["kinds"])
        st = updates.settings_of({})                                # the owner, msg 9222: the group hears little unasked
        self.assertEqual((st["on"], st["window"], st["photos"], [k for k, v in st["kinds"].items() if v]), (True, 60, False, ["status"]))


if __name__ == "__main__":
    unittest.main()
