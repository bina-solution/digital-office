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
        # (DGO-3678: a Hebrew body with no twin is not rung in an English office; it was, as «נשארו 2%»)
        self.assertEqual(push.in_language("הדיסק מלא", "נשארו 2%", meta, "en"), ("The disk is full", ""),
                         "the twin's title, and no body in the other language")
        self.assertEqual(push.in_language("הדיסק מלא", "נשארו 2%", meta, "he"), ("הדיסק מלא", "נשארו 2%"))
        # (DGO-3678: no twin was rung in Hebrew in an English office)
        self.assertEqual(push.in_language("הדיסק מלא", "", {}, "en"), ("A notice written in Hebrew", ""),
                         "no twin: a line that names the language it was written in")
        m = json.loads(push.message("", "", "", "t", "error", lang="en"))["notification"]
        self.assertEqual((m["title"], m["lang"]), ("A notice from the office", "en"))
        m = json.loads(push.message("", "", "", "t", "error"))["notification"]
        self.assertEqual((m["title"], m["lang"]), ("התראה מהמשרד", "he"))


class ReadInLanguageTest(unittest.TestCase):
    """DGO-3678: a notice is read in the office's language at the time of reading, whatever the language it was written
    in. On EXW, 36 strings stayed Hebrew after the office went English (msg 4658)."""

    def setUp(self):
        self._flow = app._flowpub
        app._flowpub = None
        app._UNTWINNED.clear()
        self._env = os.environ.get("NOTIFICATIONS_LOCALE")
        self.file = os.path.join(tempfile.mkdtemp(), "locale.json")
        os.environ["NOTIFICATIONS_LOCALE"] = self.file
        self.c = app.app.test_client()

    def tearDown(self):
        app._flowpub = self._flow
        app._DOOR.update(at=0.0, addrs=set())
        if self._env is None:
            os.environ.pop("NOTIFICATIONS_LOCALE", None)
        else:
            os.environ["NOTIFICATIONS_LOCALE"] = self._env
        push._lang_seen.update(at=0.0, lang="he")

    def office(self, active):
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump({"active": active}, f)
        push._lang_seen.update(at=0.0)

    def post(self, addr="172.18.0.5", office=None, **b):
        headers = {"x-dgo-office": office} if office else {}
        return self.c.post("/api/notifications", json=b, headers=headers, environ_base={"REMOTE_ADDR": addr})

    def shown(self, source, source_id, lang=None):
        q = f"/api/notifications?source={source}" + (f"&lang={lang}" if lang else "")
        return [n for n in self.c.get(q).get_json()["notifications"] if n["source_id"] == source_id][0]["shown"]

    def test_a_row_written_before_any_twin_is_folded_in_an_english_office_and_never_rewritten(self):
        # as EXW's rows are: written straight into the board, with no language and no twin
        app.create_notification("read-legacy", "ה-swap בשרת 98% מלא", source_id="swap", body="הזיכרון בשרת לחוץ",
                                level="warning", meta={})
        self.office("en")
        self.assertEqual(self.shown("read-legacy", "swap"),
                         {"title": "A notice written in Hebrew", "body": "", "lang": "en", "written": "he",
                          "folded": True})
        n = row("read-legacy", "swap")
        self.assertEqual((n["title"], n["body"], n["level"]), ("ה-swap בשרת 98% מלא", "הזיכרון בשרת לחוץ", "warning"),
                         "its own words stay as they were written: nothing is rewritten or deleted")
        self.office("he")
        self.assertEqual(self.shown("read-legacy", "swap")["title"], "ה-swap בשרת 98% מלא")

    def test_a_notice_written_with_its_twin_follows_a_switch_both_ways(self):
        self.office("he")
        self.post(source="read-t", source_id="load", title="המחשב עמוס", body="עומס 8.4 על 2 ליבות",
                  title_en="The computer is busy", body_en="Load 8.4 on 2 cores", level="warn")
        self.assertEqual(self.shown("read-t", "load")["title"], "המחשב עמוס")
        self.office("en")      # the office's language switched after the notice was written: EXW's case
        w = self.shown("read-t", "load")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("The computer is busy", "Load 8.4 on 2 cores", False))
        self.office("he")
        self.assertEqual(self.shown("read-t", "load")["body"], "עומס 8.4 על 2 ליבות")

    def test_the_reverse_a_notice_written_in_english_in_a_hebrew_office(self):
        self.office("he")
        self.post(source="read-r", source_id="up", lang="en", title="The site is back", body="200 in 43ms",
                  title_he="האתר חזר לענות", body_he="200 תוך 43ms")
        self.assertEqual(row("read-r", "up")["meta"]["he"], {"title": "האתר חזר לענות", "body": "200 תוך 43ms"},
                         "a twin in any language the office knows is kept, as meta.<code>")
        self.assertEqual(self.shown("read-r", "up")["title"], "האתר חזר לענות")
        self.post(source="read-r", source_id="bare", lang="en", title="The site is back")
        self.assertEqual(self.shown("read-r", "bare"),
                         {"title": "התראה שנכתבה באנגלית", "body": "", "lang": "he", "written": "en", "folded": True})
        self.office("en")
        self.assertEqual(self.shown("read-r", "bare")["title"], "The site is back")

    def test_words_of_no_languages_own_letters_read_the_same_everywhere(self):
        # a GlitchTip exception is code, not English: a Hebrew office reads it as it is, as it always did
        app.create_notification("glitchtip-issue", "KeyError: 'office'", source_id="g1", body="app.py in load", meta={})
        for lang in ("he", "en"):
            self.office(lang)
            w = self.shown("glitchtip-issue", "g1")
            self.assertEqual((w["title"], w["body"], w["folded"], w["written"]),
                             ("KeyError: 'office'", "app.py in load", False, None), lang)
        self.post(source="read-n", source_id="1", title="disk-guard: 98%")
        self.assertNotIn("lang", row("read-n", "1")["meta"], "no language is guessed for words that have none")

    def test_the_reader_asks_its_own_language_and_one_by_id_carries_it_too(self):
        self.office("en")
        self.post(source="read-q", source_id="1", title="הדיסק מלא", title_en="The disk is full")
        self.assertEqual(self.shown("read-q", "1", lang="he")["title"], "הדיסק מלא", "the screen's language wins")
        self.assertEqual(self.shown("read-q", "1", lang="xx")["title"], "The disk is full", "an unknown one: the office's")
        nid = row("read-q", "1")["id"]
        self.assertEqual(self.c.get(f"/api/notifications/{nid}").get_json()["shown"]["title"], "The disk is full")

    def test_a_twin_in_the_other_language_is_not_shown_in_it(self):
        self.office("en")
        # an «English» twin that is Hebrew is no twin
        self.post(source="read-s", source_id="join", title="המחשב הלבן מבקשת להצטרף", title_en="המחשב הלבן מבקשת להצטרף")
        self.assertEqual(self.shown("read-s", "join")["title"], "A notice written in Hebrew")
        # a reason written in the office's language of that moment, put into both bodies (sites' DNS or TLS reason):
        # the twin's title, and the body only when the row is opened. The address does not make the body English.
        self.post(source="read-s", source_id="down", title="האתר לא עונה", body="השם אינו נפתר ב-DNS · https://x.example/",
                  title_en="The site does not answer", body_en="השם אינו נפתר ב-DNS · https://x.example/")
        w = self.shown("read-s", "down")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("The site does not answer", "", True))

    def test_a_sentence_is_in_the_language_of_most_of_its_letters(self):
        # the second reader of DGO-3678: one Hebrew letter used to fold a whole English notice
        self.office("en")
        self.post(source="read-m", source_id="file", title="New file uploaded", body="חשבונית מרץ.pdf")
        self.assertEqual(self.shown("read-m", "file"),
                         {"title": "New file uploaded", "body": "", "lang": "en", "written": None, "folded": True},
                         "an English notice that names a Hebrew file: its title, and the name when it is opened")
        self.post(source="read-m", source_id="site", title="The site “אתר הבית” does not answer",
                  body="The site returned 503 · https://e.co.il/")
        w = self.shown("read-m", "site")
        self.assertEqual((w["title"], w["folded"]), ("The site “אתר הבית” does not answer", False),
                         "an English sentence that names a Hebrew site is English (the name itself: DGO-3679)")
        self.post(source="read-m", source_id="redis", title="Redis של הלשכה לא מצליח לשמור לדיסק",
                  body="rdb_last_bgsave_status=err — authentik (SSO) ייפול. https://exw.example/a/b")
        self.assertEqual(row("read-m", "redis")["meta"]["lang"], "he", "a Hebrew sentence that names Redis is Hebrew")
        self.assertTrue(self.shown("read-m", "redis")["folded"])

    def test_what_the_second_reading_found(self):
        # a correct English twin around a long Hebrew name in quotes is the twin (it was folded: the name outvoted it)
        self.office("he")
        self.post(source="read-2", source_id="long", title="האתר „בינה פתרונות דיגיטליים” חזר לענות", body="200 תוך 43ms",
                  title_en="The site “בינה פתרונות דיגיטליים” is back", body_en="200 in 43ms")
        w = self.shown("read-2", "long", lang="en")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("The site “בינה פתרונות דיגיטליים” is back", "200 in 43ms",
                                                                False))
        # in a Hebrew reading, an English notice's own body is not shown where its twin has none…
        self.post(source="read-2", source_id="en", lang="en", title="The disk is full", body="Only 2% left",
                  title_he="הדיסק מלא")
        w = self.shown("read-2", "en")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("הדיסק מלא", "", True))
        # …nor a twin that repeats the notice's own words (sites' DNS reason, written in one language at the probe)
        self.post(source="read-2", source_id="dns", lang="en", title="The site does not answer",
                  body="The name does not resolve in DNS · https://e.co.il/", title_he="האתר לא עונה",
                  body_he="The name does not resolve in DNS · https://e.co.il/")
        w = self.shown("read-2", "dns")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("האתר לא עונה", "", True))
        # a linked office's old row: its name is no word of the sentence
        app.create_notification("machine", "portable-ubuntu · הדיסק מלא", source_id="portable-ubuntu:d", body="נשארו 2%",
                                meta={"office": "portable-ubuntu"})
        self.office("en")
        self.assertEqual(self.shown("machine", "portable-ubuntu:d")["title"], "portable-ubuntu · A notice written in Hebrew")
        # a twin with a body and no title: the line names the language, and the body is the twin's
        self.post(source="read-2", source_id="body-only", title="הדיסק מלא", body="נשארו 2%", body_en="2% left")
        w = self.shown("read-2", "body-only")
        self.assertEqual((w["title"], w["body"], w["folded"]), ("A notice written in Hebrew", "2% left", True))

    def test_a_twin_is_read_even_when_the_poster_did_not_say_its_language(self):
        self.office("he")
        self.post(source="read-n", source_id="back", title="The site is back", title_he="האתר חזר לענות")
        self.assertEqual(self.shown("read-n", "back")["title"], "האתר חזר לענות")

    def test_a_language_that_is_not_a_word_is_no_language_and_no_error(self):
        for i, b in enumerate(({"lang": ["en"]}, {"lang": {}}, {"meta": {"lang": ["he"]}}, {"meta": {"lang": {"a": 1}}})):
            r = self.post(source="read-x", source_id=str(i), title="הדיסק מלא", **b)
            self.assertEqual(r.status_code, 201, (b, r.get_json()))
            self.assertEqual(row("read-x", str(i))["meta"]["lang"], "he", b)
        # a row written by a direct caller with such a meta.lang does not break the list it is in
        app.create_notification("read-x", "הדיסק מלא", source_id="raw", meta={"lang": ["he"]})
        self.office("en")
        self.assertEqual(self.c.get("/api/notifications?source=read-x").status_code, 200)
        self.assertTrue(self.shown("read-x", "raw")["folded"])

    def test_the_language_its_words_are_in_is_kept(self):
        self.post(source="read-l", source_id="he", title="הדיסק מלא")
        self.post(source="read-l", source_id="en", title="The disk is full", lang="en")
        self.post(source="read-l", source_id="bad", title="הדיסק מלא", lang="xx", meta={"lang": "zz"})
        self.post(source="read-l", source_id="meta", title="The disk is full", meta={"lang": "en"})
        self.assertEqual([row("read-l", s)["meta"].get("lang") for s in ("he", "en", "bad", "meta")],
                         ["he", "en", "he", "en"], "said, else by its letters; a language the office lacks is not kept")

    def test_an_english_notice_without_a_hebrew_twin_is_warned(self):
        with self.assertLogs(app.app.logger, level="WARNING") as said:
            self.post(source="read-w", source_id="1", title="The disk is full", lang="en")
        self.assertTrue(any("read-w" in m and "English words and no Hebrew twin" in m for m in said.output),
                        said.output)

    def test_a_linked_offices_folded_line_still_names_the_office(self):
        app._DOOR.update(at=time.time(), addrs={DOOR})
        self.office("en")
        r = self.post(DOOR, "macbook", source="machine", source_id="read-disk", title="הדיסק מלא")
        self.assertEqual(r.status_code, 201, r.get_json())
        self.assertEqual(self.shown("machine", "macbook:read-disk")["title"], "macbook · A notice written in Hebrew")


if __name__ == "__main__":
    unittest.main()
