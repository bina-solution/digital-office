#!/usr/bin/env python3
"""Tests for scripts/desktop_app.py (DGO-3546): the order of versions, what `dgo run` decides for the desktop app, and
the download that is kept only when it matches its digest. No network: GitHub is a stand-in, the download a local
server. Run: python3 scripts/test_desktop_app.py"""
import hashlib
import http.server
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import desktop_app as d  # noqa: E402


class Order(unittest.TestCase):
    def test_numbers(self):
        self.assertTrue(d.newer("0.4.0", "0.3.12"))
        self.assertTrue(d.newer("0.10.0", "0.9.9"))
        self.assertFalse(d.newer("0.3.12", "0.4.0"))
        self.assertFalse(d.newer("0.4.0", "0.4.0"))

    def test_a_release_after_its_prereleases(self):
        self.assertTrue(d.newer("0.4.0", "0.4.0-rc.1"))
        self.assertFalse(d.newer("0.4.0-rc.1", "0.4.0"))
        # the HP's own build: 0.3.8-hp.9 is before 0.3.8, and long before 0.4.0
        self.assertTrue(d.newer("0.4.0", "0.3.8-hp.9"))

    def test_prerelease_identifiers(self):
        self.assertTrue(d.newer("0.4.0-rc.2", "0.4.0-rc.1"))
        self.assertTrue(d.newer("0.4.0-rc.10", "0.4.0-rc.9"))     # numbers as numbers
        self.assertTrue(d.newer("0.4.0-rc.1.1", "0.4.0-rc.1"))
        self.assertTrue(d.newer("0.4.0-rc", "0.4.0-1"))            # a word after a number

    def test_shapes(self):
        self.assertEqual(d.parse("v0.4.0"), ((0, 4, 0), ()))
        self.assertEqual(d.parse("0.4.0~rc.1"), ((0, 4, 0), ("rc", 1)))   # a deb's version
        self.assertIsNone(d.parse(""))
        self.assertIsNone(d.parse("latest"))
        self.assertFalse(d.newer("latest", "0.1.0"))
        self.assertFalse(d.newer("0.1.0", "latest"))


class Plan(unittest.TestCase):
    def run_plan(self, office, installed, *, latest="", published=None):
        # a release is published with every system's installer unless the case says which versions have this one
        real = d.office_version
        d.office_version = lambda repo: office
        has = (lambda v, a: v == latest) if published is None else (lambda v, a: v in published)
        try:
            return d.plan("win-x64.exe", installed, "/nowhere", ask_latest=lambda: latest, ask_published=has)
        finally:
            d.office_version = real

    def test_the_hp_today(self):
        # measured 2026-12-17: the HP is on v0.4.0-rc.1 +991, its app 0.3.8-hp.9, the public «latest» 0.3.12
        p = self.run_plan(("0.4.0-rc.1", 991), "0.3.8-hp.9", latest="0.3.12")
        self.assertEqual(p["action"], "none")
        self.assertEqual(p["office"], "0.4.0-rc.1+991")
        self.assertIn("0.3.12, older", p["line"])
        self.assertEqual(p["url"], "")

    def test_a_newer_latest_with_no_installer_is_not_called_older(self):
        # measured 2026-12-17 22:10Z: «latest» is v0.4.0, published with no file at all (DGO-3605); the HP is on
        # v0.4.0-rc.1 +1122 — the line said «the public one is 0.4.0, older»
        p = self.run_plan(("0.4.0-rc.1", 1122), "0.3.8-hp.9", latest="0.4.0", published=())
        self.assertEqual((p["action"], p["url"]), ("none", ""))
        self.assertIn("the public one, 0.4.0, has no installer for this system", p["line"])
        self.assertNotIn("older", p["line"])
        none_out = self.run_plan(("0.4.0", 0), "", latest="", published=())["line"]
        self.assertIn("the public one is not out", none_out)
        self.assertNotIn("older", none_out)       # it said «the public one is not out, older»

    def test_never_an_older_app_than_the_dgo(self):
        # 0.3.12 is the white window (DGO-3532): a DGO on 0.4.0 is not given it, installed or not
        for installed in ("", "0.3.8-hp.9"):
            self.assertEqual(self.run_plan(("0.4.0", 0), installed, latest="0.3.12")["action"], "none")

    def test_latest_without_this_systems_installer(self):
        # a release published with one system's build failed: the DGO's own tag when it has the file, else none
        p = self.run_plan(("0.4.0", 0), "0.3.8-hp.9", latest="0.4.1", published={"0.4.0"})
        self.assertEqual((p["action"], p["offered"]), ("update", "0.4.0"))
        self.assertEqual(self.run_plan(("0.4.0", 0), "", latest="0.4.1", published=())["action"], "none")

    def test_install_the_dgos_own_version(self):
        p = self.run_plan(("0.4.0", 0), "", latest="0.4.0")
        self.assertEqual((p["action"], p["offered"]), ("install", "0.4.0"))
        self.assertEqual(p["url"], "https://github.com/bina-solution/digital-office/releases/download/v0.4.0/"
                                   "dgo-desktop-win-x64.exe")

    def test_update(self):
        p = self.run_plan(("0.4.0", 3), "0.3.8-hp.9", latest="0.4.0")
        self.assertEqual((p["action"], p["offered"]), ("update", "0.4.0"))
        self.assertIn("0.3.8-hp.9 installed", p["line"])

    def test_current(self):
        p = self.run_plan(("0.4.0", 0), "0.4.0", latest="0.4.0")
        self.assertEqual(p["action"], "current")
        self.assertEqual(self.run_plan(("0.4.0", 0), "0.4.1", latest="0.4.0")["action"], "current")

    def test_a_newer_public_app_for_an_older_dgo(self):
        # the app is a thin shell: an office on 0.4.0 takes 0.4.1's app when that is the public one
        self.assertEqual(self.run_plan(("0.4.0", 0), "0.4.0", latest="0.4.1")["action"], "update")

    def test_the_dgos_own_tag_when_latest_is_older(self):
        # an office ahead of the public line (a release candidate published as such) gets its own tag's app
        p = self.run_plan(("0.4.0-rc.1", 0), "", latest="0.3.12", published={"0.3.12", "0.4.0-rc.1"})
        self.assertEqual((p["action"], p["offered"]), ("install", "0.4.0-rc.1"))

    def test_github_that_does_not_answer(self):
        real = d.office_version
        d.office_version = lambda repo: ("0.4.0", 0)

        def down():
            raise OSError("GitHub did not answer: timed out")
        try:
            p = d.plan("mac-arm64.dmg", "0.4.0", "/nowhere", ask_latest=down, ask_published=lambda v, a: False)
        finally:
            d.office_version = real
        self.assertEqual(p["action"], "none")
        self.assertIn("timed out", p["line"])

    def test_no_version_tag(self):
        p = self.run_plan(("", 4200), "0.4.0", latest="0.4.0")
        self.assertEqual(p["action"], "none")
        self.assertIn("no version tag", p["line"])

    def test_no_git(self):
        real = d.office_version

        def broken(repo):
            raise RuntimeError("HEAD is no commit")
        d.office_version = broken
        try:
            p = d.plan("win-x64.exe", "", "/nowhere", ask_latest=lambda: "0.4.0", ask_published=lambda v, a: True)
        finally:
            d.office_version = real
        self.assertEqual(p["action"], "none")
        self.assertIn("could not be read", p["line"])


class Declared(unittest.TestCase):
    def test_off_by_the_dgos_env(self):
        repo = tempfile.mkdtemp()
        saved = os.environ.pop("DGO_DESKTOP_APP", None)
        try:
            self.assertFalse(d.declared_off(repo))                       # no .env: on
            for text, off in (("DGO_DESKTOP_APP=0\n", True), ("DGO_DESKTOP_APP='0'\r\n", True),
                              ("DGO_DESKTOP_APP=\n", False), ("# DGO_DESKTOP_APP=0\n", False),
                              ("DGO_DESKTOP_APP=01\n", False)):
                with open(os.path.join(repo, ".env"), "w") as f:
                    f.write("BUSINESS_NAME=x\n" + text)
                self.assertEqual(d.declared_off(repo), off, text)
            os.environ["DGO_DESKTOP_APP"] = "0"
            os.remove(os.path.join(repo, ".env"))
            self.assertTrue(d.declared_off(repo))
        finally:
            os.environ.pop("DGO_DESKTOP_APP", None)
            if saved is not None:
                os.environ["DGO_DESKTOP_APP"] = saved


class Fetch(unittest.TestCase):
    """A local server stands in for the release: the installer and the digest file beside it."""

    @classmethod
    def setUpClass(cls):
        cls.files = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = cls.files.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                if body is not None:
                    self.wfile.write(body)

            def log_message(self, *a):
                pass
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def serve(self, body, digest_of=None):
        self.files["/dgo-desktop-win-x64.exe"] = body
        digest = hashlib.sha256(digest_of if digest_of is not None else body).hexdigest()
        self.files["/dgo-desktop-win-x64.exe.sha256"] = ("%s  dgo-desktop-win-x64.exe\n" % digest).encode()
        return digest

    def test_kept_when_it_matches(self):
        digest = self.serve(b"MZ" + os.urandom(3 << 20))
        to = os.path.join(self.dir, "setup.exe")
        self.assertEqual(d.fetch(self.base + "/dgo-desktop-win-x64.exe", to), digest)
        with open(to, "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest)
        self.assertEqual(os.listdir(self.dir), ["setup.exe"])          # no leftover part

    def test_refused_when_it_does_not(self):
        self.serve(b"MZ tampered", digest_of=b"MZ built")
        to = os.path.join(self.dir, "setup.exe")
        with self.assertRaises(ValueError):
            d.fetch(self.base + "/dgo-desktop-win-x64.exe", to)
        self.assertEqual(os.listdir(self.dir), [])                       # nothing kept, not even the part

    def test_githubs_own_digest_when_no_file_is_beside_it(self):
        # v0.3.12 has no .sha256 files; GitHub's record of each asset has its digest (measured 2026-12-17)
        body = b"MZ" + os.urandom(1 << 16)
        self.files.clear()
        self.files["/x/releases/download/v0.3.12/dgo-desktop-win-x64.exe"] = body
        self.files["/api/releases/tags/v0.3.12"] = (
            '{"assets": [{"name": "dgo-desktop-mac-x64.dmg", "digest": "sha256:%s"},'
            ' {"name": "dgo-desktop-win-x64.exe", "digest": "sha256:%s"}]}'
            % ("0" * 64, hashlib.sha256(body).hexdigest())).encode()
        real = d.API
        d.API = self.base + "/api"
        try:
            to = os.path.join(self.dir, "setup.exe")
            self.assertEqual(d.fetch(self.base + "/x/releases/download/v0.3.12/dgo-desktop-win-x64.exe", to),
                             hashlib.sha256(body).hexdigest())
            # …and an asset GitHub has no digest for is refused, never installed unchecked
            self.files["/api/releases/tags/v0.3.12"] = b'{"assets": []}'
            with self.assertRaises(ValueError):
                d.fetch(self.base + "/x/releases/download/v0.3.12/dgo-desktop-win-x64.exe", to + "2")
        finally:
            d.API = real

    def test_a_digest_that_is_not_one(self):
        self.files["/dgo-desktop-win-x64.exe"] = b"MZ"
        self.files["/dgo-desktop-win-x64.exe.sha256"] = b"<html>Not Found</html>"
        with self.assertRaises(ValueError):
            d.fetch(self.base + "/dgo-desktop-win-x64.exe", os.path.join(self.dir, "setup.exe"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
