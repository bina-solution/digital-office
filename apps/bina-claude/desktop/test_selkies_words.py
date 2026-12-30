#!/usr/bin/env python3
"""selkies-words.py on a stand-in of the bundle, its words read in node for each office (DGO-4763)."""
import importlib.util
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("selkies_words", HERE / "selkies-words.py")
sw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sw)
BUNDLE = ("var Y={},a={},b={};Y.textContent=`Connecting...`;a.textContent=`Play Stream`;b.textContent=`Play Stream`;"
          "var wa=e=>{Y.textContent=e&&e.charAt(0).toUpperCase()+e.slice(1)};\n")
READ = "wa('Waiting for stream...');const w=Y.textContent;wa('downloading 3');console.log(JSON.stringify([w,Y.textContent,a.textContent]))"


class Words(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.core = self.root / "selkies-core.js"
        self.core.write_text(BUNDLE, encoding="utf-8")

    def said(self, meta, browser):
        page = (f"globalThis.document={{querySelector:()=>({json.dumps({'content': meta}) if meta else 'null'})}};"
                f"Object.defineProperty(globalThis,'navigator',{{value:{{language:'{browser}'}},configurable:true}});")
        run = subprocess.run([shutil.which("node"), "-e", page + self.core.read_text(encoding="utf-8") + READ],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout.splitlines()[-1])

    @unittest.skipUnless(shutil.which("node"), "node is not on this machine")
    def test_each_office_reads_its_own_language(self):
        sw.main(str(self.root))
        he, en = ["ממתין לתמונה מהמסך…", "Downloading 3", "הצגת המסך"], ["Waiting for stream...", "Downloading 3", "Play Stream"]
        self.assertEqual(self.said("he", "en-US"), he)
        self.assertEqual(self.said("en", "he-IL"), en)
        self.assertEqual(self.said("", "he-IL"), he)
        self.assertEqual(self.said("", "en-US"), en)       # told nothing: never Hebrew to an English reader

    def test_a_second_run_changes_nothing_and_another_bundle_stops(self):
        sw.main(str(self.root))
        once = self.core.read_text(encoding="utf-8")
        sw.main(str(self.root))
        self.assertEqual(self.core.read_text(encoding="utf-8"), once)
        self.core.write_text("var other=1;", encoding="utf-8")
        with self.assertRaises(SystemExit):
            sw.main(str(self.root))

    def test_the_other_desktops_carry_the_same_file(self):       # element's and meet-zoom's, on the same base image
        mine = (HERE / "selkies-words.py").read_bytes()
        copies = [p for p in HERE.parents[1].glob("*/desktop/selkies-words.py")]
        self.assertEqual([str(p) for p in copies if p.read_bytes() != mine], [])


if __name__ == "__main__":
    unittest.main()
