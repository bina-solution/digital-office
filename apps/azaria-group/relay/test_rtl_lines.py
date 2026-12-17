#!/usr/bin/env python3
"""test_rtl_lines — a Hebrew line that opens with a Latin word reads right-to-left (Shabbat queue A9, the owner's 4519).

    python3 test_rtl_lines.py        (from apps/azaria-group/relay)

Telegram sets each paragraph's direction by its first strong letter. The route put ONE RLM before the whole reply, so
a later paragraph that opened with a commit, an item or a model read left-to-right: 8 of 296 Hebrew answers.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import commands  # noqa: E402

R = commands.RLM


class RtlLines(unittest.TestCase):
    def test_a_hebrew_line_that_opens_latin_is_marked(self):
        got = commands.rtl_lines(R + "תוקן ונדחף:\n8cb98dc55 — הקו ירוק\nDGO-2784 נשאר פתוח")
        self.assertEqual(got.split("\n"), [R + "תוקן ונדחף:", R + "8cb98dc55 — הקו ירוק", R + "DGO-2784 נשאר פתוח"])

    def test_a_line_that_opens_in_hebrew_is_left_as_it_is(self):
        self.assertEqual(commands.rtl_lines("המודל של הקבוצה: עזריה"), "המודל של הקבוצה: עזריה")

    def test_a_line_with_no_hebrew_stays_left_to_right(self):
        # a command a person copies must not carry an invisible mark into the shell
        self.assertEqual(commands.rtl_lines("הפקודה:\n./dgo follow status"), "הפקודה:\n./dgo follow status")

    def test_an_isolate_does_not_set_the_direction(self):
        # «⁦/exampleu⁩ — מודל מקומי»: the isolate's letters do not count (Unicode bidi); the line opens Hebrew
        line = commands.LRI + "/exampleu" + commands.PDI + " — מודל מקומי"
        self.assertEqual(commands.rtl_lines(line), line)

    def test_a_line_already_marked_is_not_marked_twice(self):
        self.assertEqual(commands.rtl_lines(R + "DGO-1 נסגר"), R + "DGO-1 נסגר")

    def test_code_stays_as_written(self):
        got = commands.rtl_lines("```\nDGO-1 בקוד\n```")
        self.assertEqual(got, "```\nDGO-1 בקוד\n```")

    def test_clean_marks_and_command_output_does_not(self):
        self.assertEqual(commands.clean("DGO-3220 נסגר"), R + "DGO-3220 נסגר")
        self.assertEqual(commands.clean("DGO-3220 נסגר", rtl=False), "DGO-3220 נסגר")


if __name__ == "__main__":
    unittest.main()
