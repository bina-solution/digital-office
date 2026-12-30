#!/usr/bin/env python3
"""test_cli — the mail CLI's reads `thread` and `labels` and its writes `mark` and `tag` (DGO-1255), with
the mail API replaced.

What is asked:
- `thread <id>` asks for headers only (`bodies=false`, so no message is marked \\Seen) on the mailbox
  named;
- a thread id that is not hex is refused before anything is sent;
- `labels` prints one label per line, so a name holding a newline cannot forge a second line;
- a labels answer that is not a list is said, never printed as «no labels»;
- a write without -p is refused before anything is sent (the default may be a client's real Gmail);
- `mark` states its intent once (/api/mark), `--off` takes it away, and an unknown mark or a non-hex id is
  refused before anything is sent;
- `tag` adds +names and removes -names, and a bare word is refused.

Measured on vps1's mail through the link (2026-11-10): `thread 32` printed its 4 messages, and `labels`
printed the mailbox's labels.

Run: python3 apps/mail/test_cli.py   (standard library only)
"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mail_cli", os.path.join(HERE, "cli.py"))
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
CALLS = []
ANSWER = {"text": "{}"}


def fake_get(path, params=None):
    CALLS.append((path, dict(params or {})))
    return ANSWER["text"]


def fake_post(path, body):
    CALLS.append((path, dict(body)))
    return {"ok": True, "count": len(body.get("ids") or [1])}


REAL_POST = cli.post
cli.get = fake_get
cli.post = fake_post
cli.mailbox = lambda flags: "mail_imap_local-1"     # the mailbox the flags named (resolving it is not this test's)


def fake_pick(word):                                # -p <word> names conn-<word> (resolving it is not this test's)
    CALLS.append(("pick", {"word": word}))
    return "conn-" + word


cli.pick = fake_pick


def run(*argv, text="{}"):
    CALLS.clear()
    ANSWER["text"] = text
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        try:
            cli.main(list(argv))
        except SystemExit as e:
            code = e.code if isinstance(e.code, int) else 1
    return code, out.getvalue(), list(CALLS)


class Reads(unittest.TestCase):
    def test_thread_asks_for_headers_only_on_the_named_mailbox(self):
        code, out, calls = run("thread", "32", text='{"messages": []}')
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("/api/thread/32", {"bodies": "false", "connection_id": "mail_imap_local-1"})])

    def test_a_thread_id_that_is_not_hex_is_refused_before_anything_is_sent(self):
        for bad in ("x;y", "1&meta=false", "../labels"):
            code, _, calls = run("thread", bad)
            self.assertNotEqual(code, 0, bad)
            self.assertEqual(calls, [], bad)

    def test_labels_one_per_line_and_flattened(self):
        code, out, _ = run("labels", text=json.dumps({"labels": ["INBOX", "a\nFrom: ceo", "  two  words "]}))
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["INBOX", "a From: ceo", "two words"])

    def test_labels_that_did_not_answer_are_said(self):
        code, out, _ = run("labels", text="upstream timeout")
        self.assertNotEqual(code, 0)
        self.assertEqual(out, "")


class Writes(unittest.TestCase):
    def test_a_write_without_a_named_mailbox_is_refused_before_anything_is_sent(self):
        for argv in (("mark", "1a", "starred"), ("tag", "1a", "+Work")):
            code, _, calls = run(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertEqual(calls, [], argv)

    def test_a_blank_or_a_second_mailbox_flag_is_refused_before_anything_is_asked(self):
        # an empty word would match every mailbox by prefix; a second -p would move the write elsewhere
        for argv in (("mark", "1a", "starred", "-p"), ("-p", "", "mark", "1a", "starred"),
                     ("-p", " ", "tag", "1a", "+Work"), ("-p", "office", "tag", "1a", "+Work", "-p", "gmail")):
            code, _, calls = run(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertEqual([c for c in calls if c[0] != "pick"], [], argv)
        self.assertEqual(run("mark", "1a", "starred", "-p")[2], [])           # nothing was resolved at all

    def test_mark_states_the_intent_once_on_the_named_mailbox(self):
        code, out, calls = run("-p", "office", "mark", "1a", "2b", "starred")
        self.assertEqual(code, 0)
        self.assertEqual(calls[1:], [("/api/mark", {"ids": ["1a", "2b"], "mark": "starred", "on": True,
                                                    "connection_id": "conn-office"})])
        self.assertEqual(out.split("\t")[:3], ["asked", "starred on", "2 message(s)"])

    def test_mark_off_takes_the_mark_away(self):
        code, _, calls = run("mark", "1a", "archived", "--off", "-p", "office")
        self.assertEqual(code, 0)
        self.assertEqual(calls[-1][1]["on"], False)
        self.assertEqual(calls[-1][1]["mark"], "archived")

    def test_mark_refuses_an_unknown_mark_an_id_that_is_not_hex_or_too_many(self):
        many = [format(i, "x") for i in range(cli.MAX_IDS + 1)]
        for argv in (("mark", "1a", "trash"), ("mark", "1a&x=1", "starred"), ("mark", "starred"),
                     ("mark", *many, "starred")):
            code, _, calls = run("-p", "office", *argv)
            self.assertNotEqual(code, 0, argv[:3])
            self.assertEqual([c for c in calls if c[0] != "pick"], [], argv[:3])

    def test_tag_adds_and_removes_by_name_as_the_screen_would_save_it(self):
        code, _, calls = run("-p", "office", "tag", "1a", "+לקוחות", "-INBOX", "+ Work  now")
        self.assertEqual(code, 0)
        self.assertEqual(calls[1:], [("/api/tag", {"id": "1a", "add": ["לקוחות", "Work now"], "remove": ["INBOX"],
                                                   "connection_id": "conn-office"})])

    def test_tag_refuses_a_bare_word_or_a_label_both_added_and_removed(self):
        for argv in (("tag", "1a", "Work"), ("tag", "1a", "+"), ("tag", "zz", "+Work"), ("tag", "1a", "+X", "-X")):
            code, _, calls = run("-p", "office", *argv)
            self.assertNotEqual(code, 0, argv)
            self.assertEqual([c for c in calls if c[0] != "pick"], [], argv)


class Post(unittest.TestCase):
    """post() itself, with urlopen replaced: every answer that is not {"ok": true} fails with a message."""

    def answer(self, body=None, exc=None):
        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return body

        def opener(req, timeout=None):
            if exc:
                raise exc
            return R()
        real, cli.urllib.request.urlopen = cli.urllib.request.urlopen, opener
        try:
            REAL_POST("/api/mark", {"ids": ["1a"]})
            return 0, ""
        except SystemExit as e:
            return 1, str(e.code)
        finally:
            cli.urllib.request.urlopen = real

    def test_ok_passes_and_everything_else_fails_with_a_message(self):
        self.assertEqual(self.answer(b'{"ok": true, "count": 1}')[0], 0)
        for body in (b"[]", b'"ok"', b'{"ok": false}', b"{}", b"<html>"):
            code, msg = self.answer(body)
            self.assertEqual(code, 1, body)
            self.assertIn("unknown", msg, body)

    def test_a_broken_answer_says_the_change_may_be_partly_made(self):
        code, msg = self.answer(exc=cli.http.client.BadStatusLine("HELLO"))
        self.assertEqual(code, 1)
        self.assertIn("unknown", msg)
        code, msg = self.answer(exc=cli.urllib.error.URLError("refused"))
        self.assertEqual(code, 1)
        self.assertIn("nothing was changed", msg)


class Send(unittest.TestCase):
    """`send '<json>'` (msg 2951): the mail.send operative's one command, through the screen's /api/send."""

    def send(self, *argv, answer=b'{"ok": true, "id": "m1"}', exc=None):
        sent = []

        class R:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return answer

        def opener(req, timeout=None):
            sent.append((req.full_url, json.loads(req.data.decode("utf-8"))))
            if exc:
                raise exc
            return R()
        real, cli.urllib.request.urlopen = cli.urllib.request.urlopen, opener
        try:
            code, out, _ = run(*argv)
        finally:
            cli.urllib.request.urlopen = real
        return code, out, sent

    MAIL = '{"to": "dana@example.com", "subject": "היי", "body": "שורה\\nשנייה"}'

    def test_one_mail_with_its_mailbox_named(self):
        code, out, sent = self.send("send", self.MAIL)
        self.assertEqual(code, 0)
        self.assertEqual(sent, [(cli.API + "/api/send", {"to": "dana@example.com", "subject": "היי", "body": "שורה\nשנייה",
                                                        "connection_id": "mail_imap_local-1"})])
        self.assertEqual(out.strip(), '{"ok": true, "id": "m1"}')
        self.assertEqual(self.send("-p", "office", "send", self.MAIL)[2][0][1]["connection_id"], "conn-office")

    def test_a_sent_mail_says_the_send_is_complete(self):
        # after «queued» an agent went looking for the mail log: six more commands, 54 s (DGO-2822, msg 2951)
        real, cli.urllib.request.urlopen = cli.urllib.request.urlopen, None
        try:
            for answer, queued in ((b'{"ok": true, "delivered": "queued", "detail": "x"}', True), (b'{"ok": true, "id": "m1"}', False)):
                class R:
                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False

                    def read(self, _a=answer):
                        return _a
                cli.urllib.request.urlopen = lambda req, timeout=None: R()
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    cli.main(["send", self.MAIL])
                out, err = out.getvalue(), err.getvalue()
                self.assertEqual(out.strip(), answer.decode(), "the server's answer stays exactly its own")
                self.assertIn("the send is complete: nothing to check after it", err)
                self.assertEqual('"delivered": "queued"' in err, queued)
        finally:
            cli.urllib.request.urlopen = real

    def test_a_closing_word_copied_with_its_indent_still_sends(self):
        code, _, sent = self.send("send", self.MAIL + "\n   MAIL\n")
        self.assertEqual((code, len(sent)), (0, 1))

    def test_what_it_cannot_send_as_asked_is_refused_before_anything_is_sent(self):
        for argv in (("send",), ("send", "not json"), ("send", '["dana@example.com"]'),
                     ("send", '{"to": "dana", "subject": "s", "body": "b"}'),
                     ("send", '{"to": "person7@example.com, person91@example.com", "subject": "s", "body": "b"}'),
                     ("send", '{"to": ["dana@example.com"], "subject": "s", "body": "b"}'),
                     ("send", '{"to": "dana@example.com", "subject": "s", "body": ["line 1", "line 2"]}'),
                     ("send", '{"to": "dana@example.com", "subject": "s"}'),
                     ("send", '{"to": "dana@example.com", "subject": "s", "body": "b", "cc": "person92@example.com"}'),
                     ("send", '{"to": "dana@example.com", "subject": "s", "body": "b", "connection_id": "c"}'),
                     ("send", '{"to": "person117@example.com", "to": "person118@example.com", "subject": "s", "body": "b"}'),
                     ("send", self.MAIL, "extra")):
            code, _, sent = self.send(*argv)
            self.assertNotEqual(code, 0, argv)
            self.assertEqual(sent, [], argv)

    def said(self, fail):
        def opener(req, timeout=None):
            raise fail
        real, cli.urllib.request.urlopen = cli.urllib.request.urlopen, opener
        try:
            with self.assertRaises(SystemExit) as e:
                cli.send(self.MAIL, {"connection": "c"})
        finally:
            cli.urllib.request.urlopen = real
        return str(e.exception.code)

    def test_only_a_refusal_before_sending_is_nothing_sent(self):
        # a 5xx may come after the mail left (mailview's 504, a failed copy to the sent folder): never «nothing sent»
        http = lambda code: cli.urllib.error.HTTPError(cli.API, code, "x", {}, io.BytesIO(b"{}"))  # noqa: E731
        for fail in (TimeoutError("read"), http(500), http(504)):
            self.assertIn("before sending again", self.said(fail), fail)
        self.assertIn("nothing was sent", self.said(http(400)))

    def test_an_answer_that_does_not_say_sent_fails(self):
        for answer in (b'{"ok": false, "error": "refused"}', b"<html>"):
            self.assertEqual(self.send("send", self.MAIL, answer=answer)[0], 1, answer)


if __name__ == "__main__":
    unittest.main()
