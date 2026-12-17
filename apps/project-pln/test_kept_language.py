"""test_kept_language.py — the rule kept_language.py holds: what the DGO keeps is in its language (DGO-3486).

    cd apps/project-pln && python3 test_kept_language.py        # or: python -m pytest test_kept_language.py -q

Every shape here is a comment the HP's Plane kept in the 48 h before 2026-12-16 20:45Z (the corpus the rule was
measured on), cut to what the case needs. KEPT_LANGUAGE_UNDER_TEST names another copy of the file, to measure it
(a lifted copy: apps/azaria-group/relay/, apps/mcp/, apps/meet/start/).
"""
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
MODULE = os.environ.get("KEPT_LANGUAGE_UNDER_TEST") or os.path.join(HERE, "kept_language.py")
spec = importlib.util.spec_from_file_location("kept_language_under_test", MODULE)
k = importlib.util.module_from_spec(spec)
spec.loader.exec_module(k)

#: the desk's note as one_comment writes it: a fixed Hebrew frame around a session's English body (stage 1 missed it)
DESK_NOTE = ("התקדמות · 2026-12-15 14:00 UTC (הודעה 4992)\n\nReproduced: session on glm/glm-5.3 without effort fails "
             "INVALID_REQUEST 1210; fix c8e0e60c2 already committed (customize.sh: lowest supported level when off is "
             "not supported); bina-ds self-update helper started 13:58")
#: Hebrew, dense with the tech it is about: ids, commits, paths, an env name, a container
HEBREW_TECH = ("בוצע 2026-12-16 16:05–16:15Z (lane-2, msg 5109): שלב go-live נכנס ל-_apply של app-management — "
               "קומיטים 650e2a12d + 8a68b4f8e (origin/hp-dgo 3887b2d61). התמונה נבנתה מחדש (hp-dgo@8a68b4f8e-dirty) "
               "והקונטיינר app-management-hp הועלה מחדש — healthy, GO_LIVE_S=45.")
#: a Hebrew summary line over an English body (0.23 Hebrew): the frame is not the text
SUMMARY_OVER_ENGLISH = ("תיקון להערה הקודמת (O6): במסך החדש של אפליקציית Claude אין צורך בצעד שלך כרגע.  CORRECTION to "
                        "comment 21's O6, the conductor on the Dell. On the Claude app's new screen the page's own "
                        "permission mode is already set, so there is no step of yours here; the toggle that comment "
                        "named sits under the session's own settings, and it stays where it is")


class Foreign(unittest.TestCase):
    def test_the_desks_note_is_foreign_though_it_carries_hebrew(self):
        self.assertTrue(k.foreign(DESK_NOTE, "he"))

    def test_english_with_no_hebrew_is_foreign(self):
        self.assertTrue(k.foreign("deepseek-official refuses the office: HTTP 402 (its balance is spent). Not said in "
                                  "the group (msg 4714).", "he"))

    def test_hebrew_dense_with_tech_is_not(self):
        self.assertFalse(k.foreign(HEBREW_TECH, "he"))

    def test_a_hebrew_summary_line_does_not_carry_an_english_body(self):
        self.assertTrue(k.foreign(SUMMARY_OVER_ENGLISH, "he"))

    def test_a_short_line_is_never_a_text(self):
        self.assertFalse(k.foreign("Duplicate of DGO-3505 (same msg 4991)", "he"))
        self.assertFalse(k.foreign("", "he"))

    def test_quotes_are_kept_as_said(self):
        # an English report quoting the owner's Hebrew is still English; Hebrew quoting an English line is Hebrew
        self.assertTrue(k.foreign("The owner's clause «מקום ברור להחליף שפה בהגדרות» (msg 4658, DGO-3313): the "
                                  "console's Settings page now has the language switch at its top", "he"))
        self.assertFalse(k.foreign("עזריה ענה «Answer him in English, as he wrote in English, and keep the reply short "
                                   "and plain» כמו שצריך", "he"))
        self.assertFalse(k.foreign('הלוג אמר "Calculated total display size is zero. Aborting the pipeline now" '
                                   "ולכן המסך היה ריק", "he"))
        self.assertFalse(k.foreign("> the page opens with the list, measured at phone size and signed in\n"
                                   "נבדק בטלפון ונמצא תקין", "he"))

    def test_a_quote_inside_a_quote_is_one_quote(self):
        # scripts/progress.py's close: Hebrew around a commit's English subject that carries «…» of its own
        self.assertFalse(k.foreign("נסגר בקומיט שלו, b3beed1f5, על הענף של הלשכה (hp-dgo): «azaria-group: the group's "
                                   "task updates speak the DGO's language — an English DGO reads «Task updates», not "
                                   "«עדכוני משימות»»\n\nההוכחה, מתוך הקומיט: «the digest renders in each language and "
                                   "the «he» output is byte-identical to before»", "he"))
        self.assertTrue(k.foreign("The digest «עדכוני משימות «שבוע»» renders in each language now, and the output is "
                                  "byte-identical to before", "he"))

    def test_gershayim_are_part_of_the_word_not_a_quote(self):
        # read as a quote, «"ח … המע"» would take the Hebrew between them away, and this would turn foreign
        text = ('הדו"ח של החודש נשלח אל רואה החשבון יחד עם חישוב המע"מ, ו-Plane updated the item with the new '
                "numbers")
        self.assertFalse(k.foreign(text, "he"))
        self.assertGreaterEqual(k.words(text)["hebrew"], 10)

    def test_a_prefix_letter_before_a_quote_is_no_gershayim(self):
        # the second reader: «ה"שרת"» read as gershayim paired its closing quote with «וה"דלת"»'s and erased the Hebrew
        text = ('ה"שרת" עלה מחדש אחרי שהחלפנו את הקונפיגורציה ובדקנו את כל המסכים, וה"דלת" עונה: status healthy, '
                "deploy done, logs clean, checks green")
        self.assertFalse(k.foreign(text, "he"))
        self.assertEqual(k.words('ב"לב" ו-"מע"מ"')["hebrew"], 3)     # ב, ו, מעמ: the quoted «לב» is a quote
        self.assertEqual(k.words('ה"דלת הראשית" נפתחה')["hebrew"], 2)  # a quote of two words after its prefix

    def test_a_plural_acronym_is_a_word_not_a_quote(self):
        # the second reader's second pass: «דו"חות» read as a quote paired with the next one and erased the Hebrew
        text = ('הדו"חות של החודש נקלטו מחדש ונשלחו לרואה החשבון, והוא אישר את כל הדו"חות; the OCR pass on the '
                "invoices finished without errors and the queue drained")
        self.assertFalse(k.foreign(text, "he"))
        self.assertEqual(k.words('מנכ"לים, עו"דים וסמנכ"לים ושילמו 50 ש"ח')["hebrew"], 5)

    def test_a_list_of_names_is_not_prose(self):
        self.assertFalse(k.foreign("הופעלו מחדש: drive, mail, chat, console, plane, redis, postgres, traefik, authentik "
                                   "— כולם בריאים", "he"))
        self.assertTrue(k.foreign("Restarted drive, mail, chat and console; all of them answer and the page loads fine "
                                  "now", "he"))
        # alone — with no words of the DGO's own around it — a list is the text (the second reader's second pass)
        self.assertTrue(k.foreign("Reproduced, confirmed, fixed, committed, deployed, verified, closed. Tests, gates, "
                                  "review all green", "he"))

    def test_code_paths_ids_and_urls_are_never_words(self):
        self.assertEqual(k.words("```\n./dgo project-pln tasks done DGO-1 --comment ok\nTraceback (most recent call "
                                 "last): File x\n```")["latin"], 0)
        self.assertEqual(k.words("`./dgo project-pln tasks show DGO-3486 --comments` "
                                 "https://console.bina-solutions.digital-office.co.il/#/m/project-pln/bina/browse/"
                                 "DGO-3486/ apps/project-pln/tasks.py:1087 scripts/progress.py c8e0e60c2 "
                                 "claude@hp-laptop.invalid")["latin"], 0)
        self.assertEqual(k.words("project-pln forward-auth GO_LIVE_S ownAccount iPhone API HTTP DGO's --as -h "
                                 "customize.sh 16:05Z v1.4.2 375×812")["latin"], 0)
        self.assertEqual(k.words("<p>שלום</p><br>&nbsp;")["latin"], 0)

    def test_hebrew_grammar_around_a_latin_name_is_hebrew(self):
        self.assertEqual(k.words("ה-API ב־Dell"), {"hebrew": 2, "latin": 1})

    def test_the_same_rule_both_ways(self):
        self.assertTrue(k.foreign(HEBREW_TECH, "en"))
        self.assertFalse(k.foreign(DESK_NOTE, "en"))
        self.assertFalse(k.foreign("Duplicate של DGO-3505 — אותה בקשה בדיוק", "en"))         # 4 Hebrew words
        self.assertTrue(k.foreign("Duplicate של DGO-3505 — אותה בקשה בדיוק, אותו מספר", "en"))   # 6

    def test_a_language_with_no_rule_finds_nothing_foreign(self):
        self.assertFalse(k.foreign(DESK_NOTE, "fr"))
        self.assertFalse(k.foreign(DESK_NOTE, ""))
        self.assertFalse(k.foreign(DESK_NOTE, None))


class Declared(unittest.TestCase):
    def setUp(self):
        self.saved = {k2: os.environ.get(k2) for k2 in ("DGO_LANGUAGE", "OFFICE_LOCALE_FILE")}
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        for k2, v in self.saved.items():
            if v is None:
                os.environ.pop(k2, None)
            else:
                os.environ[k2] = v

    def locale(self, text: str) -> str:
        path = os.path.join(self.dir, "locale.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_what_the_caller_read_wins_then_the_compiled_file(self):
        os.environ.pop("DGO_LANGUAGE", None)
        os.environ["OFFICE_LOCALE_FILE"] = self.locale('{"active": "en", "default": "he"}')
        self.assertEqual(k.declared(), "en")
        os.environ["DGO_LANGUAGE"] = "he"
        self.assertEqual(k.declared(), "he")

    def test_a_half_written_file_is_passed_over_never_trusted(self):
        os.environ.pop("DGO_LANGUAGE", None)
        os.environ["OFFICE_LOCALE_FILE"] = self.locale('{"active": "e')
        self.assertIn(k.declared(), ("he", "en"))      # the next place: /registry, the checkout's, or DEFAULT

    def test_the_cli_says_it(self):
        os.environ["DGO_LANGUAGE"] = "en"
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(k.main(["--declared"]), 0)
        self.assertEqual(out.getvalue().strip(), "en")


class Refusal(unittest.TestCase):
    def test_the_message_says_what_to_do_in_both_languages(self):
        m = k.refusal("he", "the comment", DESK_NOTE)
        self.assertIn("נדחה (the comment)", m)
        self.assertIn("כתוב אותו מחדש בעברית", m)
        self.assertIn("Write it again in Hebrew", m)
        self.assertIn("English words", m)
        self.assertIn("DGO-3486", m)
        en = k.refusal("en", "the comment", HEBREW_TECH)          # an English DGO reads it in its own language alone
        self.assertIn("Write it again in English", en)
        self.assertNotIn("כתוב", en)

    def test_the_cli_refuses_with_its_own_exit_and_warns_when_told(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(k.main(["--lang", "he", "--", DESK_NOTE]), k.REFUSED)
            self.assertEqual(k.main(["--lang", "he", "--warn", "--", DESK_NOTE]), 0)
            self.assertEqual(k.main(["--lang", "he", "--", HEBREW_TECH]), 0)
        self.assertIn("Refused", err.getvalue())
        self.assertIn("WARNING (kept, not refused)", err.getvalue())
        self.assertEqual(k.REFUSED, 6)        # hooks/tasks, outbox.py and the desk read this number


if __name__ == "__main__":
    sys.exit(0 if unittest.main(exit=False, verbosity=1).result.wasSuccessful() else 1)
