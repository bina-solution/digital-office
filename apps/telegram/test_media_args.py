#!/usr/bin/env python3
"""test_media_args — `telegram media <chat_id> <message_id> [path]` refuses what is not a number or not a path, and
leaves no file behind (2026-12-04). A flag in the path's place (`media <chat> --chat <id>`, `… --help`) skipped the
message_id check, saved the app's refusal under the flag's name in the checkout's root, and `rm -f` read that name as
its own options: «-1001234567890», «--help», «--forward» and «--out» stood there. Run in an empty folder, against a
Telegram address nothing answers; every case here is refused before any call.

    python3 apps/telegram/test_media_args.py
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().with_name("hooks") / "media"


def media(*args):
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run(["bash", str(HOOK), *args], cwd=cwd, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "TELEGRAM_URL": "http://127.0.0.1:9"})
        return r.returncode, r.stderr, sorted(os.listdir(cwd))


class Args(unittest.TestCase):
    def test_a_flag_in_the_paths_place_is_refused_and_leaves_no_file(self):
        for bad in (["-1001234567890", "3150", "--help"], ["-1001234567890", "3150", "--forward"],
                    ["-1001234567890", "3150", "--out"], ["-1001234567890", "3150", "-x"]):
            rc, err, left = media(*bad)
            self.assertEqual((rc, left), (2, []), (bad, err))
            self.assertIn("is a file", err)

    def test_a_message_id_that_is_not_a_number_is_refused_with_a_path_too(self):
        rc, err, left = media("@group", "--chat", "-1001234567890")
        self.assertEqual((rc, left), (2, []), err)
        rc, err, left = media("-1001234567890", "--chat", "out.png")
        self.assertEqual((rc, left), (2, []), err)
        self.assertIn("message_id is a number", err)

    def test_a_chat_id_that_is_not_a_number_is_refused(self):
        for chat in ("--chat", "a=b", "1/2", "-", "1 2"):
            rc, err, left = media(chat, "3150")
            self.assertEqual((rc, left), (2, []), (chat, err))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    unittest.main()
