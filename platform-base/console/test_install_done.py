"""DGO-2097: the install wizard's last screen says when an app did not install — never «הלשכה מוכנה» over a failure.

installView() is taken from static/install.js as it is and run under node with the few names it reads (st, esc,
icon); no browser, no DOM."""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

JS = (pathlib.Path(__file__).parent / "static" / "install.js").read_text(encoding="utf-8")


def view(results, done=True, lang="he"):
    body = re.search(r"\nfunction installView\(\) \{.*?\n\}\n", JS, re.S).group(0)
    st = {"done": done, "error": "", "name": "בדיקה", "lang": lang, "chosen": list(results),
          "apps": [{"id": k, "name": k, "icon": "app"} for k in results], "results": results}
    prog = ("const st = %s; st.chosen = new Set(st.chosen); st.rest = []; st.base = [];\n"
            "const T = (he, en) => (st.lang === \"en\" ? en : he);\n"
            "const esc = s => String(s); const icon = () => '';\n%s\nprocess.stdout.write(installView());"
            % (json.dumps(st, ensure_ascii=False), body))
    return subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=30, check=True).stdout


@unittest.skipUnless(shutil.which("node"), "node is not here")
class Done(unittest.TestCase):
    def test_all_installed_is_ready(self):
        out = view({"drive": {"st": "ok", "text": "הותקן"}})
        self.assertIn("הלשכה מוכנה", out)

    def test_a_failed_app_is_said_in_the_heading(self):
        out = view({"drive": {"st": "ok", "text": "הותקן"}, "mail": {"st": "bad", "text": "אין מקום"}})
        self.assertIn("יישום אחד לא הותקן", out)
        self.assertNotIn("הלשכה מוכנה", out)
        out = view({"a": {"st": "bad", "text": "x"}, "b": {"st": "bad", "text": "y"}})
        self.assertIn("2 יישומים לא הותקנו", out)

    def test_the_office_language_draws_the_last_screen(self):
        """DGO-3804: the wizard draws itself in the language chosen at its own language step."""
        out = view({"drive": {"st": "ok", "text": "installed"}}, lang="en")
        self.assertIn("The DGO is ready", out)
        self.assertNotIn("הלשכה מוכנה", out)

    def test_an_app_the_herd_runs_elsewhere_is_not_a_failure(self):
        out = view({"drive": {"st": "ok", "text": "הותקן"},
                    "bina": {"st": "bad", "herd": True, "text": "בעדר הוא רץ ב-HP ומגיע לכאן דרך הקישור"}})
        self.assertIn("הלשכה מוכנה", out)
        self.assertNotIn("לא הותקן", out)


if __name__ == "__main__":
    unittest.main()
