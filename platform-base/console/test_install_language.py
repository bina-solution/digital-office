"""DGO-3804 (msg 6127): the first-run wizard has a language step, and it draws itself in the office's language.

The owner asked for one setup link whose screens are the same everywhere — terms, language and apps — and
his first words were «למה זה באנגלית?». The wizard takes the office's language from /api/language (the
document the office owns: `available` is the list, the active code is the office's one) and draws every
screen in it. The write is the same door's POST, which the console hands to app-management (reconcile.py's
`lang`), so the wizard holds no list of its own.

Run: python3 -m unittest platform-base/console/test_install_language.py
"""
import pathlib
import re
import shutil
import subprocess
import unittest

HERE = pathlib.Path(__file__).parent
JS = (HERE / "static" / "install.js").read_text(encoding="utf-8")
HTML = (HERE / "static" / "install.html").read_text(encoding="utf-8")


def _fn(name):
    m = re.search(r"\n(?:async )?function %s\([^)]*\) \{.*?\n\}\n" % name, JS, re.S)
    assert m, name
    return m.group(0)


def lang_view(lang, langs, busy=False, error=""):
    st = {"lang": lang, "langs": langs, "langBusy": busy, "langError": error}
    prog = ("const st = %s;\nconst T = (he, en) => (st.lang === \"en\" ? en : he);\n"
            "const esc = s => String(s);\n%s\n%s\nprocess.stdout.write(langView());"
            % (__import__("json").dumps(st, ensure_ascii=False), _fn("langsList"), _fn("langView")))
    return subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30, check=True).stdout


LANGS = [{"code": "he", "label": "עברית", "label_en": "Hebrew", "dir": "rtl"},
         {"code": "en", "label": "English", "label_en": "English", "dir": "ltr"}]


@unittest.skipUnless(shutil.which("node"), "node is not here")
class LanguageStep(unittest.TestCase):
    def test_the_step_list_has_language_between_welcome_and_the_terms(self):
        # the page holds the places, and install.js names them in the chosen language
        names = re.search(r"const names = \[(.*?)\];", JS, re.S).group(1)
        steps = list(zip(re.findall(r'<li data-step="(\d)"></li>', HTML), re.findall(r'T\("([^"]+)"', names), strict=True))
        self.assertEqual([s for _, s in steps], ["ברוכים הבאים", "שפה", "תנאי שימוש", "הלשכה", "חשבונות", "יישומים", "התקנה"])
        self.assertEqual([n for n, _ in steps], ["0", "1", "2", "3", "4", "5", "6"])

    def test_every_language_the_office_declares_is_offered_and_the_active_one_is_pressed(self):
        out = lang_view("he", LANGS)
        self.assertIn('data-lang="he" aria-pressed="true"', out)
        self.assertIn('data-lang="en" aria-pressed="false"', out)
        self.assertIn("עברית", out)
        # the office's own label for English, as /api/language names it
        self.assertIn("English", out)

    def test_the_screen_is_written_in_the_chosen_language(self):
        he = lang_view("he", LANGS)
        en = lang_view("en", LANGS)
        self.assertIn("כל הלשכה מדברת בשפה אחת", he)
        self.assertIn("The whole DGO speaks one language", en)
        self.assertNotIn("כל הלשכה", en)

    def test_without_the_document_it_says_so_and_offers_nothing(self):
        out = lang_view("he", None)
        self.assertIn("טוען את השפות", out)
        self.assertNotIn("data-lang=", out)

    def test_the_write_goes_through_the_consoles_own_language_door(self):
        """The wizard posts the chosen code to /api/language and never writes the office's state itself."""
        body = _fn("setLang")
        self.assertIn('fetch("/api/language"', body)
        self.assertIn('method: "POST"', body)
        self.assertIn("lang: code", body)
        self.assertIn('fetch("/api/language"', _fn("loadLangs"))

    def test_the_terms_are_read_in_the_language_chosen(self):
        self.assertIn('st.lang === "en"', _fn("terms"))
        self.assertIn("Terms of use", JS)
        self.assertIn("תנאי שימוש", JS)


if __name__ == "__main__":
    unittest.main()
