"""test_flowtell.py — a message sent or filed through mailapi is one event on dgo:flow:mail, as a count (DGO-1885).

    python3 apps/mail/mailapi/test_flowtell.py

Why: the owner asked to see every app on «כל מקביל», and mail told nothing on the office's stream. What is asked: a
send is `message.sent` with how many recipients (to, cc and bcc; a list or a `,`/`;` string) and attachments; a
refusal is `message.sent_failed`; a file into a folder is `message.filed`; nothing of the message travels — no
address, subject, body or file name; no publisher is nothing; a publisher that raises never fails the mail.
"""
import importlib.util
import json
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("flowtell_under_test", os.path.join(HERE, "flowtell.py"))
ft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ft)

BODY = {"to": ["person109@example.com", "person110@example.com"], "cc": "person111@example.com; ", "bcc": "", "subject": "חוזה סודי",
        "body_text": "המחיר הוא", "attachments": [{"filename": "חוזה.pdf", "content": "…"}]}


class Pub:
    def __init__(self, raises=False):
        self.events, self.raises = [], raises

    def emit(self, app, typ, title, data=None, link=""):
        if self.raises:
            raise RuntimeError("redis away")
        self.events.append((app, typ, title, data))
        return True


class Tell(unittest.TestCase):
    def test_a_send_is_counted(self):
        pub = Pub()
        self.assertTrue(ft.tell("sent", BODY, {"ok": True, "id": "m1"}, "LocalBackend", pub))
        self.assertEqual(pub.events, [("mail", "message.sent", "נשלח מייל · 3 נמענים",
                                       {"backend": "LocalBackend", "status": 200, "recipients": 3, "attachments": 1})])

    def test_nothing_of_the_message_travels(self):
        pub = Pub()
        ft.tell("sent", BODY, ({"ok": False}, 502), "GmailBackend", pub)
        said = json.dumps(pub.events, ensure_ascii=False)
        for secret in ("dana", "client.co.il", "חוזה", "המחיר", "ofer"):
            self.assertNotIn(secret, said)
        self.assertEqual((pub.events[0][1], pub.events[0][2]), ("message.sent_failed", "שליחת מייל נכשלה"))

    def test_a_file_into_a_folder(self):
        pub = Pub()
        ft.tell("filed", {"folder": "לקוחות/דנה", "raw": "…"}, {"ok": True}, "LocalBackend", pub)
        self.assertEqual(pub.events[0][1:], ("message.filed", "הודעה נשמרה בתיבה", {"backend": "LocalBackend", "status": 200}))

    def test_no_publisher_and_a_failing_one(self):
        ft.flowpub = None
        self.assertFalse(ft.tell("sent", BODY, {"ok": True}, "LocalBackend"))
        self.assertFalse(ft.tell("sent", BODY, {"ok": True}, "LocalBackend", Pub(raises=True)))
        self.assertFalse(ft.tell("sent", None, {"ok": True}, "LocalBackend", Pub(raises=True)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
