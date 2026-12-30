"""text.py — what a written answer becomes before the engine: short first piece, bounded pieces, nothing for the eye.

    python3 apps/voice/tests/test_text.py        (standard library only)
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from voice.text import GAPS, LEAD, LEAD_MAX, PIECE_MAX, pieces  # noqa: E402


def said(text, language="he"):
    return [p.text for p in pieces(text, language)]


class Text(unittest.TestCase):
    def test_a_sentence_is_a_piece(self):
        got = pieces("כן, אני כאן. יש לך שתי פגישות היום! מה עוד?\nשורה חדשה.")
        self.assertEqual([p.text for p in got], ["כן, אני כאן.", "יש לך שתי פגישות היום!", "מה עוד?", "שורה חדשה."])
        self.assertEqual([p.gap for p in got], [GAPS["sentence"], GAPS["sentence"], GAPS["paragraph"], 0.0])

    def test_a_long_sentence_is_cut_at_a_comma_until_there_is_audio_ahead(self):
        s = "הפגישה הראשונה בעשר עם הלקוח מתל אביב, והשנייה באחת בצהריים בזום עם רואה החשבון."
        halves = ["הפגישה הראשונה בעשר עם הלקוח מתל אביב,", "והשנייה באחת בצהריים בזום עם רואה החשבון."]
        self.assertGreater(len(s), LEAD_MAX)
        self.assertEqual(said(s), halves)
        self.assertEqual(said("כן. " + s), ["כן.", *halves])
        opening = "מילה " * (LEAD // 5) + "סוף."
        self.assertEqual(said(opening + " " + s), [opening, s])

    def test_no_piece_is_longer_than_the_bound_and_no_word_is_lost(self):
        s = " ".join(f"מילה{'א' * (n % 7)}" for n in range(300))
        got = said(s)
        self.assertLessEqual(max(map(len, got)), PIECE_MAX)
        self.assertEqual(" ".join(got), s)
        self.assertEqual("".join(said("א" * 1000)), "א" * 1000)

    def test_numbers_and_abbreviations_do_not_end_a_sentence(self):
        self.assertEqual(said("המחיר 3.5 מיליון. סוף."), ["המחיר 3.5 מיליון.", "סוף."])
        self.assertEqual(said("Dr. Cohen is here. Bye.", "en"), ["Dr. Cohen is here.", "Bye."])
        self.assertEqual(said("1. לקנות חלב"), ["1. לקנות חלב"])

    def test_what_is_for_the_eye_is_not_said(self):
        self.assertEqual(said("**חשוב:** ראה [המסמך](https://a.co/x_y)."), ["חשוב: ראה המסמך."])
        self.assertEqual(said("פתח https://a.co/x?y=1 עכשיו."), ["פתח קישור עכשיו."])
        self.assertEqual(said("הנה:\n```python\nprint(1)\n```\nזהו."), ["הנה:", "זהו."])
        self.assertEqual(said("| שם | סכום |\n|---|---|\n| דנה | 5 |"), ["שם סכום", "דנה 5"])
        self.assertEqual(said("# כותרת\n- פריט ראשון"), ["כותרת", "פריט ראשון"])
        self.assertEqual(said("🎉 … --- !!!"), [])

    def test_text_that_only_looks_like_markup_is_said(self):
        self.assertEqual(said("השתמש ב-``` כדי לסמן. ועוד."), ["השתמש ב- כדי לסמן.", "ועוד."])
        self.assertEqual(said("אם a<b וגם c>d אז", "en"), ["אם a b וגם c d אז"])
        self.assertEqual(said("<b>שלום</b><br/>דנה <a href=\"x\">כאן</a>"), ["שלום דנה כאן"])
        self.assertEqual(said("ל-<person125@example.com> היום"), ["ל- person125@example.com היום"])
        self.assertEqual(said("ראה https://x.co/a. ואז נמשיך."), ["ראה קישור.", "ואז נמשיך."])
        self.assertEqual(said("[כאן](http://a.com/b_(c)) הכול."), ["כאן הכול."])
        self.assertEqual(said("5*3=15, ~5 דקות"), ["5 כפול 3=15, בערך 5 דקות"])
        self.assertEqual(said("א.ב. יהושע כתב."), ["א.ב. יהושע כתב."])

    def test_a_hostile_text_is_quick(self):
        import time
        t = time.monotonic()
        for text in ("[" * 20000, "A. " * 6666, "[" + "a" * 19999, "<a " * 6666, "```\n" * 5000, "(" * 20000, "1" * 20000):
            pieces(text)
        self.assertLess(time.monotonic() - t, 3)

    def test_the_words_shown_carry_no_marks(self):
        p = pieces("פתחתי את Zoom.")[0]
        self.assertEqual((p.text, p.shown), ("פתחתי את <en>Zoom</en>.", "פתחתי את Zoom."))

    def test_money_is_words(self):
        self.assertEqual(said("המחיר ₪5 מיליון, או ₪3K בלבד."), ["המחיר 5 מיליון שקלים, או 3 אלף שקלים בלבד."])
        self.assertEqual(said("$50 ו-€20"), ["50 דולר ו-20 אירו"])
        self.assertEqual(said("It costs ₪50 today.", "en"), ["It costs 50 shekels today."])
        self.assertEqual(said("עלה 1,250 ₪ היום, ועוד ₪30."), ["עלה 1,250 שקלים היום, ועוד 30 שקלים."])

    def test_latin_words_are_marked_and_codes_are_left_to_the_engine(self):
        self.assertEqual(said("פתחתי את Zoom ושלחתי."), ["פתחתי את <en>Zoom</en> ושלחתי."])
        self.assertEqual(said("ה-API של Claude Code עובד."), ["ה-<en>A P I</en> של <en>Claude Code</en> עובד."])
        self.assertEqual(said("המשימה DGO-3809 ב-vps1."), ["המשימה DGO-3809 ב-vps1."])
        self.assertEqual(said("כתוב ל-person126@example.com היום."), ["כתוב ל-person126@example.com היום."])
        self.assertEqual(said("Open Zoom now.", "en"), ["Open Zoom now."])


if __name__ == "__main__":
    unittest.main()
