#!/usr/bin/env python3
"""test_drive_files — a message with a file to a going session: its text is read again on that session's page.

    python3 apps/bina-claude/desktop/test_drive_files.py

2026-12-27 02:13Z, the first file the app's chooser took from the driver: it stood in the composer, and the message was
refused «the app shows another page than this session» — the text was looked for on the New page (DGO-3982).
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import test_drive_page as P                       # noqa: E402 — its page and its clock

drive = P.drive


class Files(P.Base):
    def setUp(self):
        super().setUp()
        kept = dict(vars(drive))
        self.addCleanup(lambda: vars(drive).update(kept))
        self.asked, self.did, self.clip = [], [], b"before"
        self.busy, self.box, self.why, drive._tree = 0.05, "hello", "not yet", object()
        drive.take_back = lambda text, sid=None: self.did.append(("take back", text)) or True
        drive.press = lambda *keys, **k: self.did.append(("press",) + keys)
        drive.records = lambda: {"local_a": {"sessionId": "local_a"}}
        drive.popout_of = drive.not_idle = drive.not_shown = lambda *a, **k: None
        drive.main_stalled, drive.left = (lambda: 0.0), (lambda: 120.0)
        drive.clip_get, drive.clip_set = lambda: self.clip, lambda b: setattr(self, "clip", b)
        drive.delivered_link = lambda url: True
        drive.attach = lambda files: self.did.append(("attach", tuple(files)))
        drive.click_composer = lambda *a, **k: self.did.append("click")
        drive.earlier_gone = lambda sid: self.did.append(("read", sid))
        drive.transcript, drive.size, drive.hand_free = (lambda rec: "t"), (lambda p: 1), (lambda: None)
        drive.enter = lambda sid=None: self.did.append(("Send", sid))
        drive.confirm = lambda *a: drive.out(True, id="local_a")
        first = drive.fill

        def fill(text, prefilled, sid=None):
            """The paste itself is another test's; what follows the file is the drive's own."""
            return first(text, prefilled, sid) if prefilled else self.did.append(("paste", sid))
        drive.fill = fill

        def shown(text, page, *a, **k):
            """The app shows the session's page, its box holding the text."""
            self.asked.append(page)
            if self.box != text:
                return {"ok": False, "why": self.why, "text": self.box}
            return {"ok": True, "text": text} if page == drive.pid_of("local_a") else {"ok": False, "why": "page"}
        drive.link_text = shown

    def send(self, **meta):
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            drive.send("local_a", "hello", meta)
        return json.loads(said.getvalue().strip().splitlines()[-1])

    def test_it_is_sent_with_its_file(self):
        self.assertTrue(self.send(files=["a.txt"])["ok"])
        self.assertEqual(self.did, [("paste", "local_a"), ("attach", ("a.txt",)), ("Send", "local_a")],
                         "no click and no key between the file and Send")
        self.assertEqual(self.asked, [drive.pid_of("local_a")])
        self.assertTrue(drive._closed_menu, "Send asks for the box's focus by name: the chooser had it")
        self.assertNotEqual(drive.pid_of("local_a"), drive.pid_of(None))

    def test_words_typed_while_it_was_attached_are_never_selected(self):
        for self.box, self.why in (("hello and his own words", "not yet"), ("", "not yet"), ("?", "read failed twice")):
            self.did, drive.typed = [], True
            j = self.send(files=["a.txt"])
            self.assertEqual(j["code"], "not-sent")
            self.assertIn("after its file", j["error"])
            self.assertEqual(self.did[2:], [("take back", "hello")], "only the undo, which takes back its own text and no other")

    def test_with_no_tree_here_it_goes_the_old_way_on_its_page(self):
        drive._tree, went = False, []
        drive.fill = lambda text, prefilled, sid=None: went.append((prefilled, sid))
        self.assertTrue(self.send(files=["a.txt"])["ok"])
        self.assertEqual(went, [(False, "local_a"), (True, "local_a")])

    def test_a_message_without_one_reads_nothing_more(self):
        self.assertTrue(self.send()["ok"])
        self.assertEqual((self.did, self.asked), ([("paste", "local_a"), ("Send", "local_a")], []))

    def test_a_starts_file_is_read_on_the_new_page(self):
        self.assertEqual(drive.ready_to_send("hello", {"files": ["a.txt"]}), "the app shows another page than this session; "
                         "nothing was sent — try again")   # (here the app shows a session)
        self.assertEqual(self.asked, [drive.pid_of(None)])


class Undone(P.Base):
    """However a call ends, a file it put in and did not send leaves the box: the whole call, as the adapter makes it."""
    NAME = "0a1b2c3d-a plan.txt"

    def setUp(self):
        super().setUp()
        kept = dict(vars(drive))
        self.addCleanup(lambda: vars(drive).update(kept))
        self.did, self.rows, self.answer = [], [], {"ok": True, "gone": 1, "left": []}
        drive._hung, drive._hand, drive._restore, drive.pressed = [], None, None, False
        drive.LOCK = tempfile.NamedTemporaryFile(delete=False).name
        drive.chooser_over = drive.dialog_over = lambda: None
        drive.clipboard_again = lambda: self.did.append("clipboard")
        drive.input_row = lambda **row: self.rows.append(row)
        drive.left = lambda: 60.0

        def ask(op, **q):
            self.did.append((op, q.get("names"), q.get("page")))
            return self.answer
        drive.tree = ask

    def call(self, verb, body):
        """main(), its `new` or `send` this body — which begins with the file in the box."""
        def does(*a):
            drive._tree = object()
            drive._hung.append(self.NAME)
            return body()
        setattr(drive, verb, does)
        said, was = io.StringIO(), sys.stdin
        sys.stdin = io.StringIO("hello")
        try:
            with contextlib.redirect_stdout(said):
                drive.main([verb] + (["local_a"] if verb == "send" else []))
        finally:
            sys.stdin = was
        return json.loads(said.getvalue().strip().splitlines()[-1])

    def dropped(self, page):
        return [("drop_files", [self.NAME], page), "clipboard"]

    def test_a_refusal(self):
        for verb, page in (("send", drive.pid_of("local_a")), ("new", drive.pid_of(None))):
            self.did, self.rows = [], []
            self.assertEqual(self.call(verb, lambda: drive.out(False, code="not-sent"))["code"], "not-sent")
            self.assertEqual(self.did, self.dropped(page))
            self.assertEqual(self.rows, [{"look": "files", "of": 1, "gone": 1, "left": 0, "ok": True}], "counts, never a name")

    def test_an_exception_after_the_file(self):
        def fails():
            raise drive.PageBehind("the app's page is behind")
        self.assertEqual(self.call("send", fails)["code"], "not-sent")
        self.assertEqual(self.did, self.dropped(drive.pid_of("local_a")))

    def test_sent(self):
        def sent():
            drive.hand_free()
            return drive.out(True, id="local_a")
        self.assertTrue(self.call("send", sent)["ok"])
        self.assertEqual((self.did, self.rows), (["clipboard", "clipboard"], []), "nothing asked once the hand is free")

    def test_perhaps_sent(self):
        def lost():
            drive.pressed = True
            raise drive.subprocess.TimeoutExpired("xdotool", 10)
        self.assertEqual(self.call("send", lost)["code"], "not-confirmed")
        self.assertEqual((self.did, drive._hung), (["clipboard"], []))

    def test_what_it_meets_never_changes_the_answer(self):
        def broken(op, **q):
            raise OSError("gone")
        for answer, left, tree in ((None, 60.0, None), ({"ok": True, "gone": 1}, drive.DROP_UNTIL - 1, None), ({}, 60.0, broken)):
            self.did, self.answer, drive.left = [], answer, lambda left=left: left
            was, drive.tree = drive.tree, tree or drive.tree
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.call("send", lambda: drive.out(False, code="busy"))["code"], "busy")
            drive.tree = was
            self.assertEqual(self.did[-1], "clipboard")
            self.assertEqual(len(self.did), 2 if left > drive.DROP_UNTIL and not tree else 1, "too late in the call it is not asked")


class Said(unittest.TestCase):
    """The row the app wrote at 02:23:13Z, its names changed."""
    ROW = '@"/h/up/a.txt" @"/h/up/a b.png"\nReply with the word.\nOnly it.'
    TEXT = "Reply with the word.\nOnly it."

    def said(self, content, text, kind="user", **row):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as f:
            r = {"type": kind, "timestamp": "2026-12-27T02:23:13.000Z", **row}
            r.update({"content": content} if kind == "queue-operation" else {"message": {"content": content}})
            answer = {"type": "assistant", "timestamp": "2026-12-27T02:23:16.000Z",
                      "message": {"content": [{"type": "text", "text": "word"}]}}
            f.write(json.dumps(r) + "\n" + json.dumps(answer) + "\n")
            f.flush()
            t0 = drive.stamp("2026-12-27T02:23:10Z")
            found = drive.said(f.name, text, t0)
            self.assertEqual(bool(drive.refused_after(f.name, t0, text)), found, "the answer after it is found with it")
            return found

    def test_the_files_before_the_words(self):
        self.assertTrue(self.said(self.ROW, self.TEXT))
        self.assertTrue(self.said(self.ROW, self.TEXT, "queue-operation"))
        self.assertTrue(self.said([{"type": "image"}, {"type": "text", "text": self.ROW}], self.TEXT))
        self.assertTrue(self.said('@"/h/up/a.txt"\n\n<pasted_content id="1">' + self.TEXT + "</pasted_content>", self.TEXT))

    def test_words_that_are_not_these_are_another_message(self):
        self.assertFalse(self.said(self.ROW + " And more.", self.TEXT))
        self.assertFalse(self.said("Before it.\n" + self.ROW, self.TEXT))
        self.assertFalse(self.said('@"/h/up/a.txt" and\n' + self.TEXT, self.TEXT))
        self.assertFalse(self.said('@"/h/up/a" and "that"\n' + self.TEXT, self.TEXT))
        self.assertFalse(self.said(self.ROW, self.TEXT, isMeta=True))
        self.assertFalse(self.said(self.ROW, self.TEXT, timestamp="2026-12-27T02:22:00.000Z"), "an earlier one's")

    def test_a_message_that_itself_begins_so(self):
        self.assertTrue(self.said(self.ROW, self.ROW))
        self.assertTrue(self.said('@"/h/up/z.txt"\n' + self.ROW, self.ROW))


if __name__ == "__main__":
    unittest.main()
