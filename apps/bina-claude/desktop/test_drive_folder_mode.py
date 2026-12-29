#!/usr/bin/env python3
"""test_drive_folder_mode — the app's own permission mode for a folder (DGO-3863).

Measured on Examplex 2026-12-27: the app's preferences (`claude_desktop_config.json`, `preferences.epitaxyPrefs`
«epitaxy-folder-permission-mode-v2.<account>») had the office's folder at «auto», and every session started there
stopped at its first permission prompt; set to bypassPermissions, the next session recorded bypassPermissions and
answered with no prompt. `folder_mode_ensure` writes that record for a start asking bypassPermissions: whole file, a
copy kept beside it, only when the value differs — never the app's screen.
    python3 apps/bina-claude/desktop/test_drive_folder_mode.py
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["HOME"] = tempfile.mkdtemp()
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
drive = importlib.util.module_from_spec(importlib.util.spec_from_loader("drive", _loader))
_loader.exec_module(drive)

ACCT = "acct-1"
KEY = "epitaxy-folder-permission-mode-v2." + ACCT
FOLDER = "/root/digital-office"


def write(prefs, acct=ACCT):
    os.makedirs(os.path.dirname(drive.DESKTOP_PREFS), exist_ok=True)
    if prefs is None:
        if os.path.exists(drive.DESKTOP_PREFS):
            os.unlink(drive.DESKTOP_PREFS)
    else:
        with open(drive.DESKTOP_PREFS, "w", encoding="utf-8") as f:
            json.dump({"preferences": {"epitaxyPrefs": prefs}}, f)
    with open(drive.CONFIG, "w", encoding="utf-8") as f:
        json.dump(({"lastKnownAccountUuid": acct} if acct else {}), f)


def read():
    with open(drive.DESKTOP_PREFS, encoding="utf-8") as f:
        return json.load(f)


class FolderMode(unittest.TestCase):
    def setUp(self):
        for p in (drive.DESKTOP_PREFS, drive.DESKTOP_PREFS + ".bina-bak", drive.CONFIG):
            if os.path.exists(p):
                os.unlink(p)

    def test_auto_is_set_to_bypass_and_a_copy_is_kept(self):
        write({KEY: {FOLDER: "auto"}})
        r = drive.folder_mode_ensure(FOLDER)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["set"])
        self.assertEqual(r["was"], "auto")
        self.assertEqual(read()["preferences"]["epitaxyPrefs"][KEY][FOLDER], "bypassPermissions")
        with open(drive.DESKTOP_PREFS + ".bina-bak", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["preferences"]["epitaxyPrefs"][KEY][FOLDER], "auto")

    def test_the_mode_already_there_is_kept_and_nothing_is_written(self):
        write({KEY: {FOLDER: "bypassPermissions"}})
        before = os.stat(drive.DESKTOP_PREFS).st_mtime_ns
        r = drive.folder_mode_ensure(FOLDER)
        self.assertTrue(r["ok"])
        self.assertFalse(r["set"])
        self.assertEqual(os.stat(drive.DESKTOP_PREFS).st_mtime_ns, before)
        self.assertFalse(os.path.exists(drive.DESKTOP_PREFS + ".bina-bak"))

    def test_a_folder_not_recorded_gets_its_entry(self):
        write({})
        r = drive.folder_mode_ensure(FOLDER)
        self.assertTrue(r["ok"], r)
        self.assertIsNone(r["was"])
        self.assertEqual(read()["preferences"]["epitaxyPrefs"][KEY][FOLDER], "bypassPermissions")

    def test_another_accounts_record_is_left_alone(self):
        write({"epitaxy-folder-permission-mode-v2.other": {FOLDER: "plan"}})
        r = drive.folder_mode_ensure(FOLDER)
        self.assertTrue(r["ok"], r)
        ep = read()["preferences"]["epitaxyPrefs"]
        self.assertEqual(ep["epitaxy-folder-permission-mode-v2.other"][FOLDER], "plan")
        self.assertEqual(ep[KEY][FOLDER], "bypassPermissions")

    def test_no_account_known_is_not_guessed(self):
        write({KEY: {FOLDER: "auto"}}, acct=None)
        r = drive.folder_mode_ensure(FOLDER)
        self.assertFalse(r["ok"])
        self.assertEqual(read()["preferences"]["epitaxyPrefs"][KEY][FOLDER], "auto")

    def test_no_preferences_file_is_not_created(self):
        write(None)
        r = drive.folder_mode_ensure(FOLDER)
        self.assertFalse(r["ok"])
        self.assertFalse(os.path.exists(drive.DESKTOP_PREFS))


if __name__ == "__main__":
    unittest.main()
