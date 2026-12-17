#!/usr/bin/env python3
"""test_drive_account — the driver knows only the sessions of the account the app is signed in to (2026-12-04). The
app keeps every account's sessions on disk (claude-code-sessions/<account>/<org>/local_*.json); after the HP's app moved
to another account, a message to the old account's group answerer was refused «another page» — a refusal the relay
never renews on — because the driver still found its record. Now the record of another account is «no session», which
the relay's answerer renews. Checked against a fake app HOME; it presses nothing and takes no lock.

    python3 apps/bina-claude/desktop/test_drive_account.py
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8")

HOME = Path(tempfile.mkdtemp())
os.environ["HOME"] = str(HOME)
_loader = importlib.machinery.SourceFileLoader("drive", str(Path(__file__).with_name("drive")))
_spec = importlib.util.spec_from_loader("drive", _loader)
drive = importlib.util.module_from_spec(_spec)
_loader.exec_module(drive)


def _no_display(*args, **kw):
    raise AssertionError("the test reached the app or the display: %r" % (args[:2],))


# nothing here may search a window, press, copy or hand a link: run against the old driver, send() went on to link(),
# and `claude-desktop <url>` under this fake HOME opened a second app on the office's display, which took the real
# app's keys for 25 minutes (2026-12-04)
drive.run = _no_display

APP = HOME / ".config" / "Claude"
OLD, NEW, ORG = "44b14dc9-old-account", "c30fc91b-new-account", "3fe4294e-org"


def record(account, sid):
    p = APP / "claude-code-sessions" / account / ORG / f"{sid}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"sessionId": sid, "title": sid, "cliSessionId": sid + "-cli"}), encoding="utf-8")


def signed_in(account):
    APP.mkdir(parents=True, exist_ok=True)
    (APP / "config.json").write_text(json.dumps({"lastKnownAccountUuid": account} if account else {}), encoding="utf-8")


class Account(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        record(OLD, "local_old-answerer")
        record(NEW, "local_new-manager")

    def test_only_the_signed_in_accounts_sessions(self):
        signed_in(NEW)
        self.assertEqual(sorted(drive.records()), ["local_new-manager"])

    def test_another_accounts_session_is_no_session_before_any_key(self):
        signed_in(NEW)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = drive.send("local_old-answerer", "hello")
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(buf.getvalue())["code"], "no-session")

    def test_a_config_that_names_no_account_keeps_every_store(self):
        signed_in(None)
        self.assertEqual(sorted(drive.records()), ["local_new-manager", "local_old-answerer"])
        for odd in ("not json", "[1, 2]", '"a string"', '{"lastKnownAccountUuid": 7}',
                    '{"lastKnownAccountUuid": {"id": "x"}}'):
            (APP / "config.json").write_text(odd, encoding="utf-8")
            self.assertEqual(sorted(drive.records()), ["local_new-manager", "local_old-answerer"], odd)


if __name__ == "__main__":
    unittest.main()
