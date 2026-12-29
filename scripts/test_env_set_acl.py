#!/usr/bin/env python3
"""test_env_set_acl.py — lib.sh's env_set/env_unset keep the ACL .env was given (DGO-22).

    python3 scripts/test_env_set_acl.py

A root checkout's .env is given to the desktop app's user by ACL (apps/bina-claude/desktop/40-root-traverse,
DGO-2844): the file is root's 0660 and the app's user (uid 1000, abc) reads it through a named `user:1000:rw`
entry. env_set writes the file whole — a fresh inode in the same directory, then one rename — and a fresh inode
carries no ACL, so the grant went with the old one: at 22:25Z on 2026-12-27 (`./dgo follow hold`, DGO-22) `.env`
came back root:root 0660 with no `+`, and from then on every `./dgo` the app's user ran died on
«open .env: permission denied» and the office's group desk on «redis refused: NOAUTH». mode alone is not the grant.

What is held here, with lib.sh's real `env_set`/`env_unset` in a scratch checkout: a rewrite keeps the ACL entry
byte for byte and the mode it implies; unset keeps it too; a file with no ACL gets none invented; and a root
rewrite of root's own file keeps the owner it had (the ACL is the grant, not the owner).
"""
import os
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "scripts", "lib.sh")
ACL = "system.posix_acl_access"
ANY = 0xFFFFFFFF
#: the shape 40-root-traverse writes on a root field's 0660 .env: the owner rw, the app's user rw through the mask.
GRANT = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", t, p, i) for t, p, i in (
    (0x01, 6, ANY), (0x02, 6, 4242), (0x04, 0, ANY), (0x10, 6, ANY), (0x20, 0, ANY)))


def bash(cmd, cwd, env=None):
    e = dict(os.environ, REPO_ROOT=cwd, **(env or {}))
    return subprocess.run(["bash", "-c", f"set -euo pipefail\n. {LIB!r}\n{cmd}"],
                          cwd=cwd, env=e, capture_output=True, text=True, timeout=120)


class EnvSetKeepsTheAcl(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.env = os.path.join(self.dir, ".env")
        with open(self.env, "w", encoding="utf-8") as fh:
            fh.write("DEPLOYMENT_NAME=acme\nDGO_FOLLOW_HOLD='v0.4.6'\n")
        os.chmod(self.env, 0o660)
        try:
            os.setxattr(self.env, ACL, GRANT)
        except OSError as e:                 # no ACLs on this filesystem: nothing here can be measured
            self.skipTest(f"no ACLs on this filesystem ({e})")
        self.addCleanup(self.tmp.cleanup)

    def acl(self, path=None):
        return os.getxattr(path or self.env, ACL)

    def test_a_set_keeps_the_acl_and_the_mode_it_implies(self):
        out = bash('env_set DGO_FOLLOW_HOLD "\'a release window\'"', self.dir)
        self.assertEqual(out.returncode, 0, out.stderr[-400:])
        self.assertEqual(self.acl(), GRANT, "the named user's grant went with the old inode")
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o660)
        with open(self.env, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("DGO_FOLLOW_HOLD='a release window'\n", text)
        self.assertIn("DEPLOYMENT_NAME=acme\n", text)
        self.assertEqual([p for p in os.listdir(self.dir) if p != ".env"], [],
                         "a temp file was left beside .env")

    def test_an_appended_key_keeps_the_acl(self):
        out = bash('env_set A_KEY_ADDED "v"', self.dir)
        self.assertEqual(out.returncode, 0, out.stderr[-400:])
        self.assertEqual(self.acl(), GRANT, "appending a key took the grant away")
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o660)
        with open(self.env, encoding="utf-8") as fh:
            self.assertIn("A_KEY_ADDED=v", fh.read())

    def test_an_unset_keeps_the_acl(self):
        out = bash('env_unset DGO_FOLLOW_HOLD', self.dir)
        self.assertEqual(out.returncode, 0, out.stderr[-400:])
        self.assertEqual(self.acl(), GRANT, "removing a key took the grant away")
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o660)
        with open(self.env, encoding="utf-8") as fh:
            self.assertNotIn("DGO_FOLLOW_HOLD", fh.read())

    def test_a_file_without_an_acl_gets_none_invented(self):
        os.removexattr(self.env, ACL)
        out = bash('env_set SOME_KEY "v"', self.dir)
        self.assertEqual(out.returncode, 0, out.stderr[-400:])
        with self.assertRaises(OSError, msg="an ACL was invented on a file that had none"):
            self.acl()
        self.assertEqual(os.stat(self.env).st_mode & 0o777, 0o660)

    @unittest.skipUnless(getattr(os, "geteuid", lambda: 1)() == 0, "root is the only writer another user's file has")
    def test_a_root_rewrite_keeps_the_owner_and_the_acl(self):
        # the office's shape: root's file in root's checkout, the app's user reading it through the ACL alone
        os.chown(self.env, 0, 0)
        out = bash('env_set SOME_KEY "v"', self.dir)
        self.assertEqual(out.returncode, 0, out.stderr[-400:])
        self.assertEqual((os.stat(self.env).st_uid, os.stat(self.env).st_gid), (0, 0))
        self.assertEqual(self.acl(), GRANT, "root's rewrite took the app user's grant away")


if __name__ == "__main__":
    unittest.main(verbosity=2)
