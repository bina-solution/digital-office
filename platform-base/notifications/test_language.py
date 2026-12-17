"""test_language — a notice's English twin, and the one its office reads (DGO-3313, AGENTS.md non-negotiable 8).

A poster sends its words in Hebrew (`title`, `body`) and their English twin (`title_en`, `body_en`, or `meta.en`).
The board keeps the twin in `meta.en`; the screen and the phones show the one in the office's language. A notice
with Hebrew words and no twin is WARNED, once per source — never refused.

    python -m unittest -v test_language          (from this directory; stdlib + the image's own packages)
"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# the folder's ONE environment (test_flow.py says why): importing test_push sets the database before app.py
import test_push  # noqa: E402,F401

import app  # noqa: E402
import push  # noqa: E402

DOOR = "10.79.0.9"


def row(source, source_id):
    with app._db() as c:
        r = c.execute("SELECT * FROM notifications WHERE source=? AND source_id IS ?", (source, source_id)).fetchone()
    return app._row(r) if r else None


class TwinTest(unittest.TestCase):
    def setUp(self):
        self._flow = app._flowpub
        app._flowpub = None
        app._UNTWINNED.clear()
        self.c = app.app.test_client()

    def tearDown(self):
        app._flowpub = self._flow
        app._DOOR.update(at=0.0, addrs=set())

    def post(self, addr="172.18.0.5", office=None, **b):
        headers = {"x-dgo-office": office} if office else {}
        return self.c.post("/api/notifications", json=b, headers=headers, environ_base={"REMOTE_ADDR": addr})

    def test_the_twin_is_kept_in_meta_en(self):
        r = self.post(source="lang-t", source_id="a", title="הדיסק מלא", body="נשארו 2%", title_en="The disk is full",
                      body_en="2% left", meta={"count": 1})
        self.assertEqual(r.status_code, 201, r.get_json())
        n = row("lang-t", "a")
        self.assertEqual(n["title"], "הדיסק מלא", "the Hebrew stays the row's own words")
        self.assertEqual(n["meta"]["en"], {"title": "The disk is full", "body": "2% left"})
        self.assertEqual(n["meta"]["count"], 1, "the rest of meta is kept")
        listed = self.c.get("/api/notifications?source=lang-t").get_json()["notifications"][0]
        self.assertEqual(listed["meta"]["en"]["title"], "The disk is full", "the list carries it to the screen")

    def test_meta_en_is_a_twin_too_and_a_malformed_one_is_not_kept(self):
        self.post(source="lang-t", source_id="b", title="כותרת", meta={"en": {"title": "A title"}})
        self.assertEqual(row("lang-t", "b")["meta"]["en"], {"title": "A title"})
        self.post(source="lang-t", source_id="c", title="כותרת", meta={"en": "A title"}, title_en=" ")
        self.assertNotIn("en", row("lang-t", "c")["meta"], "a twin that is not {title, body} strings is not kept")

    def test_no_twin_is_warned_once_per_source_never_refused(self):
        with self.assertLogs(app.app.logger, level="WARNING") as said:
            r1 = self.post(source="lang-w", source_id="1", title="אין תאום")
            r2 = self.post(source="lang-w", source_id="2", title="עוד אחד")
        self.assertEqual((r1.status_code, r2.status_code), (201, 201), "a notice without a twin still reaches the board")
        warned = [m for m in said.output if "lang-w" in m]
        self.assertEqual(len(warned), 1, said.output)
        self.assertIn("no English twin", warned[0])

    def test_a_refused_notice_does_not_use_up_the_warning(self):
        app._DOOR.update(at=time.time(), addrs={DOOR})
        r = self.post(DOOR, "../etc", source="lang-r", source_id="x", title="נדחה")
        self.assertEqual(r.status_code, 403)
        with self.assertLogs(app.app.logger, level="WARNING") as said:
            self.post(source="lang-r", source_id="y", title="אין תאום")
        self.assertTrue(any("lang-r" in m for m in said.output), said.output)

    def test_the_stream_carries_the_twin(self):
        said = []

        class Pub:
            def emit(self, app_id, type_, title, data=None, link=""):
                said.append((title, data))
        app._flowpub = Pub()
        self.post(source="lang-f", source_id="1", title="הדיסק מלא", body="נשארו 2%", title_en="The disk is full",
                  body_en="2% left")
        self.post(source="lang-f", source_id="2", title="בלי תאום")
        self.assertEqual(said[0][1].get("en"), {"title": "The disk is full", "body": "2% left"})
        self.assertNotIn("en", said[1][1], "no twin: the event is as it was")
        # an answer's English label rides with it; an answer without one is as it was
        self.post(source="lang-f", source_id="3", title="כתובת חדשה", title_en="A new address",
                  meta={"actions": [{"id": "block", "label": "חסום", "label_en": "Block", "op": "security.ban",
                                     "args": {"ip": "192.0.2.1"}},
                                    {"id": "x", "label": "אחר", "op": "security.ban", "args": {}}]})
        acts = said[2][1]["actions"]
        self.assertEqual((acts[0].get("label_en"), "label_en" in acts[1]), ("Block", False))

    def test_english_words_need_no_twin(self):
        logger = app.app.logger
        with self.assertRaises(AssertionError):     # nothing at WARNING: assertLogs fails when nothing is logged
            with self.assertLogs(logger, level="WARNING"):
                self.post(source="lang-e", source_id="1", title="disk full", body="2% left")

    def test_a_linked_offices_twin_names_the_office_too(self):
        app._DOOR.update(at=time.time(), addrs={DOOR})
        r = self.post(DOOR, "macbook", source="machine", source_id="lang-disk", title="הדיסק מלא",
                      title_en="The disk is full")
        self.assertEqual(r.status_code, 201, r.get_json())
        n = row("machine", "macbook:lang-disk")
        self.assertEqual(n["title"], "macbook · הדיסק מלא")
        self.assertEqual(n["meta"]["en"]["title"], "macbook · The disk is full")


class PushLanguageTest(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("NOTIFICATIONS_LOCALE")
        self.dir = tempfile.mkdtemp()
        self.file = os.path.join(self.dir, "locale.json")
        os.environ["NOTIFICATIONS_LOCALE"] = self.file

    def tearDown(self):
        if self._env is None:
            os.environ.pop("NOTIFICATIONS_LOCALE", None)
        else:
            os.environ["NOTIFICATIONS_LOCALE"] = self._env
        push._lang_seen.update(at=0.0, lang="he")

    def lang(self, active):
        if active is None:
            if os.path.exists(self.file):
                os.remove(self.file)
        else:
            with open(self.file, "w", encoding="utf-8") as f:
                f.write("{ not json" if active == "broken" else json.dumps({"active": active}))
        push._lang_seen.update(at=0.0)
        return push.office_lang()

    def test_the_offices_language_from_its_locale(self):
        self.assertEqual(self.lang("en"), "en")
        self.assertEqual(self.lang("he"), "he")
        self.assertEqual(self.lang(None), "he", "no locale: Hebrew")
        self.assertEqual(self.lang("broken"), "he", "a locale that does not read: Hebrew")

    def test_the_words_a_phone_reads(self):
        meta = {"en": {"title": "The disk is full"}}
        self.assertEqual(push.in_language("הדיסק מלא", "נשארו 2%", meta, "en"), ("The disk is full", "נשארו 2%"),
                         "each word that has a twin")
        self.assertEqual(push.in_language("הדיסק מלא", "נשארו 2%", meta, "he"), ("הדיסק מלא", "נשארו 2%"))
        self.assertEqual(push.in_language("הדיסק מלא", "", {}, "en"), ("הדיסק מלא", ""), "no twin: the Hebrew")
        m = json.loads(push.message("", "", "", "t", "error", lang="en"))["notification"]
        self.assertEqual((m["title"], m["lang"]), ("A notice from the office", "en"))
        m = json.loads(push.message("", "", "", "t", "error"))["notification"]
        self.assertEqual((m["title"], m["lang"]), ("התראה מהמשרד", "he"))


if __name__ == "__main__":
    unittest.main()
