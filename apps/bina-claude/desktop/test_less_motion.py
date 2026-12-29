#!/usr/bin/env python3
"""test_less_motion — the launcher asks the desktop for less motion, once, and leaves a choice already made (DGO-4219).

The block is read out of the launcher (desktop/autostart, which the image installs as /usr/local/bin/bina-claude-desktop)
and run by sh in a HOME of its own. That the app heeds the setting is proven on a real display (the item).

    python3 apps/bina-claude/desktop/test_less_motion.py
"""
import configparser
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

TEXT = Path(__file__).with_name("autostart").read_text(encoding="utf-8")
BLOCK = re.search(r'^GTK="\$\{HOME\}.*?^fi$', TEXT, re.S | re.M)


class LessMotion(unittest.TestCase):
    def run_in(self, before=None, times=1):
        with tempfile.TemporaryDirectory() as home:
            ini = Path(home, ".config/gtk-3.0/settings.ini")
            if before is not None:
                ini.parent.mkdir(parents=True)
                ini.write_text(before, encoding="utf-8")
            for _ in range(times):
                r = subprocess.run(["sh", "-eu", "-c", BLOCK.group(0)], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                                   capture_output=True, text=True, timeout=20)
                self.assertEqual((r.returncode, r.stderr), (0, ""))
            return ini.read_text(encoding="utf-8")

    def test_before_the_app_starts(self):
        self.assertTrue(BLOCK)
        self.assertLess(BLOCK.start(), TEXT.index("while :; do"), "the app reads the setting as it starts")

    def test_a_new_home_gets_it_once(self):
        for before in (None, ""):
            got = self.run_in(before=before, times=3)
            self.assertEqual(got.strip(), "[Settings]\ngtk-enable-animations=0")

    def test_the_rest_of_the_file_stays(self):
        # its last line may have no end, and another group may stand after this one (the reader)
        for before in ("[Settings]\ngtk-font-name=Sans 10\n", "[Settings]\ngtk-font-name=Sans 10", "[Settings]",
                       "[Settings]\ngtk-font-name=Sans 10\n[Other]\na=1", "[Other]\na=1"):
            with self.subTest(before=before):
                had, ini = configparser.ConfigParser(), configparser.ConfigParser()
                had.read_string(before)
                ini.read_string(self.run_in(before=before, times=2))
                want = {g: dict(had[g]) for g in had.sections()}
                want.setdefault("Settings", {})["gtk-enable-animations"] = "0"
                self.assertEqual({g: dict(ini[g]) for g in ini.sections()}, want)

    def test_a_choice_already_made_is_left(self):
        for had in ("[Settings]\ngtk-enable-animations=1\n", "[Settings]\ngtk-enable-animations = 0\n"):
            self.assertEqual(self.run_in(before=had), had)

    def test_a_file_that_is_a_link_stays_one(self):
        # its person's own file elsewhere is what the app reads through it (the reader)
        with tempfile.TemporaryDirectory() as home:
            own, ini = Path(home, "own.ini"), Path(home, ".config/gtk-3.0/settings.ini")
            own.write_text("[Settings]\ngtk-font-name=Sans 10\n", encoding="utf-8")
            ini.parent.mkdir(parents=True)
            ini.symlink_to(own)
            subprocess.run(["sh", "-eu", "-c", BLOCK.group(0)], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                           check=True, timeout=20)
            self.assertTrue(ini.is_symlink())
            self.assertEqual(own.read_text(encoding="utf-8"),
                             "[Settings]\ngtk-enable-animations=0\ngtk-font-name=Sans 10\n")


if __name__ == "__main__":
    unittest.main()
