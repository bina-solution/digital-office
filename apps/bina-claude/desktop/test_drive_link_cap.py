#!/usr/bin/env python3
"""test_drive_link_cap — which texts the New page's link carries whole (DGO-3982; drive.link_carries).

    python3 apps/bina-claude/desktop/test_drive_link_cap.py
"""
import importlib.machinery
import importlib.util
import unittest
import urllib.parse
from pathlib import Path

_l = importlib.machinery.SourceFileLoader("drive_lc", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive_lc", _l))
_l.exec_module(drive)


def carries(text):
    return drive.link_carries(text, urllib.parse.quote(text))


class LinkCap(unittest.TestCase):
    def test_a_long_hebrew_message_goes_by_the_link(self):
        text = ("שלום עולם. " * 400)[:4000]
        self.assertGreater(len(urllib.parse.quote(text)), drive.Q_MAX, "the size it was pasted for")
        self.assertTrue(carries(text))

    def test_the_apps_character_cap_is_on_the_text_itself(self):
        self.assertTrue(carries("a" * 14336))
        self.assertFalse(carries("a" * 14337))
        self.assertFalse(carries("a" * 14335 + "😀"), "an emoji counts two, as the app counts it")

    def test_a_link_never_passes_the_apps_command_line(self):
        n = (drive.LINK_MAX - len("claude://code/new?q=")) // 6
        self.assertTrue(carries("א" * n))
        self.assertFalse(carries("א" * (n + 1)))
        self.assertLess(drive.LINK_MAX + 512, 26624, "the app cuts a command line over this")


if __name__ == "__main__":
    unittest.main()
