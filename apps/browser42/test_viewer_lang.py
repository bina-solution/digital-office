#!/usr/bin/env python3
"""The office's language on the browser's screen (DGO-4763, msg 4658): noVNC's words, and the page that names it.

§4b of start-browser.sh runs here as it is written, on a small stand-in of noVNC's folder."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SETUP = "    _setupLanguage(supportedLanguages) {\n        for (;;) {}\n    }\n"
PAGE = "<html><head>\n</head><body>\n            <!-- Extra manual keys -->\n</body></html>\n"


class ViewerLanguage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "app/locale").mkdir(parents=True)
        (self.root / "vnc.html").write_text(PAGE, encoding="utf-8")
        (self.root / "app/localization.js").write_text(SETUP, encoding="utf-8")
        (self.root / "app/browser42-lang.js").write_text((HERE / "browser-lang.js").read_text(encoding="utf-8"), encoding="utf-8")

    def stamp(self, active=None):
        if active:
            (self.root / "locale.json").write_text(json.dumps({"active": active}), encoding="utf-8")
        script = (HERE / "start-browser.sh").read_text(encoding="utf-8")
        step = re.search(r"^python3 - <<'PY'\n(import re\n.*?vnc\.html.*?)^PY$", script, re.S | re.M)[1]
        step = (step.replace("/usr/share/novnc", str(self.root)).replace("/registry/locale.json", str(self.root / "locale.json"))
                .replace("/usr/local/share/browser42/novnc.he.json", str(HERE / "viewer/novnc.he.json")))
        subprocess.run([sys.executable, "-c", step], check=True, timeout=60)
        return (self.root / "vnc.html").read_text(encoding="utf-8"), (self.root / "app/localization.js").read_text(encoding="utf-8")

    def test_novnc_speaks_the_offices_language_and_a_second_start_changes_nothing(self):
        page, loc = self.stamp("en")
        self.assertIn('<meta name="bina-lang" content="en">', page)
        self.assertEqual(loc.count("this.language = officeLang();"), 1)
        self.assertTrue((self.root / "app/locale/he.json").exists())
        self.assertEqual(self.stamp("en"), (page, loc))
        self.assertIn('content="he"', self.stamp("he")[0])
        self.assertEqual(self.stamp("he")[0].count("bina-lang"), 1)

    def test_no_registry_or_another_novnc_never_loses_the_screen(self):
        (self.root / "app/localization.js").write_text("another version\n", encoding="utf-8")
        page, loc = self.stamp()
        self.assertEqual(loc, "another version\n")
        self.assertNotIn("bina-lang", page)

    def test_the_hebrew_is_hebrew(self):
        words = json.loads((HERE / "viewer/novnc.he.json").read_text(encoding="utf-8"))
        self.assertGreater(len(words), 70)
        self.assertEqual([k for k, v in words.items() if not re.search("[א-ת]", v)], [])
        # a sentence noVNC ends with a space is joined to a name: the space is kept
        self.assertEqual([k for k, v in words.items() if k.endswith(" ") != v.endswith(" ")], [])


if __name__ == "__main__":
    unittest.main()
