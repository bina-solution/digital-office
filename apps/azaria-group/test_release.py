#!/usr/bin/env python3
"""server/release.py (DGO-3510): the card's states from this DGO's version and the public release (a fake GitHub here),
the release's manifest read once per tag, an outage said with the last answer kept, an office on the release line never
offered a release (and linking its release request), a DGO that skipped versions offered «all» only, the office's
choice recorded only for the version that waits and only with its apps, and refusals in the office's language.

    python3 apps/azaria-group/test_release.py
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "server"))
import release  # noqa: E402

URL = "https://api.github.com/repos/bina-solution/digital-office/releases/latest"
ASSET_URL = "https://github.com/bina-solution/digital-office/releases/download/v0.4.0/release.json"
LATEST_PAGE = "https://github.com/bina-solution/digital-office/releases/latest"
TAG_PAGE = "https://github.com/bina-solution/digital-office/releases/tag/"


def manifest(version="0.4.0"):
    return {"schema": "dgo.release.v1", "version": version, "from": "0.3.12", "files": 9, "core": {"files": 4},
            "base": [{"id": "traefik", "files": 1, "title": {"he": "טרפיק", "en": "Traefik"}}],
            "apps": [{"id": "drive", "files": 2, "title": {"he": "דרייב", "en": "Drive"}},
                     {"id": "mail", "files": 1, "title": {"he": "דואר", "en": "Mail"}},
                     {"id": "old", "files": 1, "removed": True}]}


class GitHub:
    """api.github.com and the asset's download, as far as the card reads them; `calls` counts the reads. `limited`: the
    API's 60 keyless calls an hour are spent (403), and github.com's own pages answer — `where` its redirect (`to`)."""
    def __init__(self, tag="v0.4.0", asset=True, doc=None, fail=None, limited=False, to=None):
        self.tag, self.asset, self.doc, self.fail, self.calls = tag, asset, doc, fail, []
        self.limited, self.to, self.wheres = limited, to, []

    def __call__(self, url, timeout=10, limit=0):
        self.calls.append(url)
        if self.fail:
            raise self.fail
        if url == URL:
            if self.limited:
                raise urllib.error.HTTPError(URL, 403, "rate limit exceeded", {}, None)
            return {"tag_name": self.tag, "name": "DGO " + self.tag[1:], "published_at": "2026-12-20T10:00:00Z",
                    "html_url": "https://github.com/bina-solution/digital-office/releases/tag/" + self.tag,
                    "assets": [{"name": "release.json", "browser_download_url": ASSET_URL}] if self.asset else []}
        if url in (ASSET_URL, ASSET_URL.replace("v0.4.0", self.tag)):
            if not self.asset:                        # read without the API, a missing asset is github.com's 404
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return self.doc if self.doc is not None else manifest(self.tag[1:])
        raise AssertionError(url)

    def where(self, url):
        self.wheres.append(url)
        assert url == LATEST_PAGE, url
        return self.to if self.to is not None else TAG_PAGE + self.tag


class Release(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.reg = os.path.join(self.tmp.name, "registry")
        os.makedirs(self.reg)
        self.saved = (release.REGISTRY, release.CHOICE, release._get, release._where)
        release.REGISTRY, release.CHOICE = self.reg, os.path.join(self.tmp.name, "data", "release-choice.json")
        # no test here reads the real GitHub — its API, or its pages behind a faked 403: a state() or a choose() whose
        # last read went stale would, and would then pass or fail by whichever release is public that day (DGO-3520).
        # The redirect reader itself is tested against a loopback server of the test's own, and that it may read.
        where = release._where
        release._get = self.the_real_github
        release._where = lambda url, *a, **k: (where(url, *a, **k) if url.startswith("http://127.0.0.1:")
                                               else self.the_real_github(url))
        release._seen.update(at=0.0, read=0.0, ok=False, latest=None, asset="", listed=0.0, manifest=None,
                             manifest_state="", error="", detail="")
        self.on("0.3.12")
        self.put("locale.json", {"active": "he"})

    def tearDown(self):
        release.REGISTRY, release.CHOICE, release._get, release._where = self.saved
        self.tmp.cleanup()

    def the_real_github(self, url, *a, **k):
        raise AssertionError("this test asked the real GitHub for %s — a read its fake was not handed" % url)

    def put(self, name, doc):
        with open(os.path.join(self.reg, name), "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def on(self, version, ahead=0, origin="bina-solution/digital-office"):
        self.put("version.json", {"schema": "dgo.version.v1", "version": version, "tag": "v" + version,
                                  "ahead": ahead, "commit": "a" * 40, "branch": "main", "origin": origin})

    def test_versions_in_order_a_pre_release_before_its_release(self):
        k = release.vkey
        self.assertTrue(k("0.3.12") < k("v0.4.0-rc.1") < k("0.4.0-rc.2") < k("0.4.0") < k("0.4.1") < k("0.10.0"))
        self.assertIsNone(k("main"))

    def test_a_new_version_waits_with_what_it_changes(self):
        st = release.state(now=1000, get=GitHub())
        self.assertEqual((st["state"], st["latest"]["version"], st["manifest_state"]), ("waiting", "0.4.0", "ok"))
        self.assertEqual([a["id"] for a in st["manifest"]["apps"]], ["drive", "mail", "old"])
        self.assertEqual((st["next"], st["page"], st["choice"], st["lang"]), ("", "", {}, "he"))

    def test_no_manifest_yet_and_one_that_is_not_this_release(self):
        self.assertEqual(release.state(now=1000, get=GitHub(asset=False))["manifest_state"], "none")
        release._seen["at"] = 0
        st = release.state(now=2000, get=GitHub(doc=manifest("0.3.9")))
        self.assertEqual((st["state"], st["manifest_state"], st["manifest"]), ("waiting", "unreadable", None))

    def test_up_to_date(self):
        self.on("0.4.0", ahead=2)
        self.assertEqual(release.state(now=1000, get=GitHub())["state"], "current")

    def test_a_release_taken_in_part_is_said_with_its_apps_and_still_offers_all(self):
        # follow took the core and two apps of 0.4.0 (DGO-3510 step 5b): version.json's «part» names them; the version
        # is still 0.3.12's, so the card still waits — «all» brings the rest
        self.put("version.json", {"schema": "dgo.version.v1", "version": "0.3.12", "tag": "v0.3.12", "ahead": 1,
                                  "commit": "a" * 40, "branch": "main", "origin": "bina-solution/digital-office",
                                  "part": {"version": "0.4.0", "apps": ["mail", "drive"]}})
        st = release.state(now=1000, get=GitHub())
        self.assertEqual((st["state"], st["part"]), ("waiting", {"version": "0.4.0", "apps": ["mail", "drive"]}))
        release._seen["at"] = release.time.time()                      # what the screen just read stays fresh
        self.assertEqual(release.choose({"version": "0.4.0", "choice": "all"})["choice"], "all")
        self.put("version.json", {"schema": "dgo.version.v1", "version": "0.3.12", "tag": "v0.3.12", "ahead": 1,
                                  "commit": "a" * 40, "origin": "bina-solution/digital-office",
                                  "part": {"version": "0.3.13", "apps": ["mail"]}})
        self.assertIsNone(release.state(now=1000, get=GitHub())["part"])   # another release's part is not this one's

    def test_an_office_on_the_release_line_is_never_offered_a_release(self):
        """The HP: its code comes from the dev repository; publishing tags the PUBLIC copy, so after 0.4.0 is out the HP
        is still «0.4.0-rc.1 and 977 commits» — a version compare alone would offer it its own release."""
        self.on("0.4.0-rc.1", ahead=974, origin="bina-solution/digital-office")
        self.put("office.apps.json", {"apps": [{"app": "drive", "alias": "drive"},
                                               {"app": "bs-group", "alias": "bs-group"}]})
        gh = GitHub(tag="v0.3.12")
        st = release.state(now=1000, get=gh)
        self.assertEqual((st["state"], st["next"], st["page"], st["manifest"], st["choice"]),
                         ("line", "0.4.0", "/#/m/bs-group/release-request", None, {}))
        self.assertEqual(gh.calls, [URL])                           # a list nobody here shows is never read
        release._seen["at"] = 0
        st = release.state(now=2000, get=GitHub(tag="v0.4.0"))      # its release is out; nothing to offer it
        self.assertEqual((st["state"], st["next"]), ("line", ""))
        os.remove(os.path.join(self.reg, "office.apps.json"))      # an office without bs-group: no link to promise
        self.assertEqual(release.state(now=2001)["page"], "")
        release._seen["at"] = release.time.time()
        with self.assertRaises(ValueError):
            release.choose({"version": "0.4.0", "choice": "all"})

    def test_a_dgo_that_skipped_versions_is_offered_all_only(self):
        self.on("0.3.10")
        st = release.state(now=1000, get=GitHub())                  # the list is 0.3.12 → 0.4.0
        self.assertEqual((st["state"], st["manifest_state"], st["manifest"]["from"]), ("waiting", "partial", "0.3.12"))
        release._seen["at"] = release.time.time()
        with self.assertRaises(ValueError) as said:
            release.choose({"version": "0.4.0", "choice": "chosen", "apps": ["drive"]})
        self.assertIn("עדכן הכל", str(said.exception))
        self.assertEqual(release.choose({"version": "0.4.0", "choice": "all"})["choice"], "all")

    def test_answers_of_the_wrong_shape_are_an_outage_or_an_unreadable_list(self):
        st = release.state(now=1000, get=lambda url, **k: ["not", "an", "object"])
        self.assertEqual((st["state"], st["error"]), ("unreadable", "unreachable"))
        release._seen["at"] = 0
        bad = manifest()
        bad["apps"].append(None)
        st = release.state(now=2000, get=GitHub(doc=bad))
        self.assertEqual((st["state"], st["manifest_state"]), ("waiting", "unreadable"))
        gh = GitHub()                     # a WRONG list waits for the release's own reading: never a call in 2 minutes
        release.state(now=2000 + release.KEEP_FAILED + 1, get=gh)
        self.assertEqual(gh.calls, [])
        release.state(now=2000 + release.KEEP + 1, get=gh)
        self.assertEqual(gh.calls, [URL, ASSET_URL])
        self.assertEqual(release.state(now=2000 + release.KEEP + 2)["manifest_state"], "ok")

    def test_a_list_whose_download_failed_is_tried_again_alone(self):
        class Flaky(GitHub):
            def __call__(self, url, timeout=10, limit=0):
                if url == ASSET_URL and len(self.calls) < 2:
                    self.calls.append(url)
                    raise urllib.error.URLError("reset")
                return super().__call__(url, timeout, limit)
        gh = Flaky()
        self.assertEqual(release.state(now=1000, get=gh)["manifest_state"], "unreachable")
        self.assertEqual(release.state(now=1000 + 60, get=gh)["manifest_state"], "unreachable")   # not yet
        st = release.state(now=1000 + release.KEEP_FAILED + 1, get=gh)
        self.assertEqual((st["manifest_state"], gh.calls), ("ok", [URL, ASSET_URL, ASSET_URL]))

    def test_ahead_of_every_release_with_no_origin_said_is_on_the_line(self):
        self.on("0.4.0-rc.1", ahead=3, origin="")
        st = release.state(now=1000, get=GitHub(tag="v0.3.12"))
        self.assertEqual((st["state"], st["next"]), ("line", "0.4.0"))

    def test_when_github_never_answered_no_next_version_is_claimed(self):
        self.on("0.4.0-rc.1", ahead=3, origin="bina-solution/digital-office")
        st = release.state(now=1000, get=GitHub(fail=urllib.error.URLError("down")))
        self.assertEqual((st["state"], st["next"], st["error"]), ("line", "", "unreachable"))

    def test_a_new_tag_reads_its_own_list(self):
        release.state(now=1000, get=GitHub())
        gh = GitHub(tag="v0.4.1")
        st = release.state(now=1000 + release.KEEP + 1, get=gh)
        self.assertEqual((gh.calls[-1], st["manifest"]["version"]), (ASSET_URL, "0.4.1"))

    def test_an_unknown_version_is_said(self):
        os.remove(os.path.join(self.reg, "version.json"))
        st = release.state(now=1000, get=GitHub())
        self.assertEqual((st["state"], st["mine"], st["latest"]["version"]), ("unknown", None, "0.4.0"))

    def test_read_once_in_fifteen_minutes_and_the_asset_once_per_tag(self):
        gh = GitHub()
        release.state(now=1000, get=gh)
        release.state(now=1000 + release.KEEP - 1, get=gh)
        self.assertEqual(gh.calls, [URL, ASSET_URL])
        release.state(now=1000 + release.KEEP + 1, get=gh)
        self.assertEqual(gh.calls, [URL, ASSET_URL, URL])

    def test_an_outage_is_said_and_the_last_answer_kept(self):
        release.state(now=1000, get=GitHub())
        st = release.state(now=1000 + release.KEEP + 1, get=GitHub(fail=urllib.error.URLError("timed out")))
        self.assertEqual((st["state"], st["error"], st["detail"], st["read"]), ("waiting", "unreachable", "timed out",
                                                                                1000))
        gh = GitHub()
        release.state(now=1000 + release.KEEP + 60, get=gh)          # a failure is read again sooner
        self.assertEqual(gh.calls, [])
        release.state(now=1000 + release.KEEP + 1 + release.KEEP_FAILED, get=gh)
        self.assertEqual(gh.calls, [URL])

    def test_no_release_at_all_and_nothing_ever_read(self):
        st = release.state(now=1000, get=GitHub(fail=urllib.error.HTTPError(URL, 404, "Not Found", {}, None)))
        self.assertEqual((st["state"], st["error"]), ("none", "none"))
        release._seen["at"] = 0
        st = release.state(now=2000, get=GitHub(fail=urllib.error.URLError("no route")))
        self.assertEqual((st["state"], st["error"]), ("none", "unreachable"))   # the last answer: no release
        release._seen.update(at=0, read=0, latest=None, error="")       # never answered at all
        st = release.state(now=3000, get=GitHub(fail=urllib.error.HTTPError(URL, 503, "x", {}, None)))
        self.assertEqual((st["state"], st["detail"]), ("unreadable", "HTTP 503"))

    def test_a_spent_keyless_limit_reads_the_release_from_github_com(self):
        """The HP 17.12: v0.4.0 out at 21:13Z, the API answering 403 for every app on its one address — the card and the
        teller blind. github.com's /releases/latest names the tag, and the list is at the tag's download address."""
        gh = GitHub(limited=True)
        st = release.state(now=1000, get=gh, where=gh.where)
        self.assertEqual((st["state"], st["latest"]["version"], st["manifest_state"], st["error"]),
                         ("waiting", "0.4.0", "ok", ""))
        self.assertEqual((st["latest"]["at"], st["latest"]["url"]), ("", TAG_PAGE + "v0.4.0"))   # published: unknown
        self.assertEqual((gh.calls, gh.wheres), ([URL, ASSET_URL], [LATEST_PAGE]))
        release.state(now=1000 + release.KEEP - 1, get=gh, where=gh.where)                  # kept 15 minutes, as any
        self.assertEqual(len(gh.calls), 2)

    def test_read_without_the_api_a_missing_list_is_none_and_waits_for_the_release(self):
        gh = GitHub(limited=True, asset=False)
        st = release.state(now=1000, get=gh, where=gh.where)
        self.assertEqual((st["state"], st["manifest_state"], st["manifest"]), ("waiting", "none", None))
        release.state(now=1000 + release.KEEP_FAILED + 1, get=gh, where=gh.where)   # not every 2 minutes, as an outage
        self.assertEqual(gh.calls, [URL, ASSET_URL])
        gh.asset = True                                                   # push-public attached it since
        st = release.state(now=1000 + release.KEEP + 1, get=gh, where=gh.where)
        self.assertEqual((st["manifest_state"], gh.calls[2:]), ("ok", [URL, ASSET_URL]))

    def test_a_line_office_reads_the_release_without_the_api_and_no_list(self):
        self.on("0.4.0-rc.1", ahead=974, origin="bina-solution/digital-office")
        gh = GitHub(limited=True)
        st = release.state(now=1000, get=gh, where=gh.where)
        self.assertEqual((st["state"], st["next"], st["latest"]["version"]), ("line", "", "0.4.0"))
        self.assertEqual(gh.calls, [URL])
        self.assertEqual(release.latest(now=1001, get=gh, where=gh.where)["manifest_state"], "ok")   # the teller's

    def test_when_github_com_names_no_release_both_refusals_are_said(self):
        gh = GitHub(limited=True, to="https://github.com/bina-solution/digital-office/releases")
        st = release.state(now=1000, get=gh, where=gh.where)
        self.assertEqual((st["state"], st["error"]), ("unreadable", "unreachable"))
        self.assertIn("HTTP 403", st["detail"])
        self.assertIn("github.com", st["detail"])
        release._seen["at"] = 0
        gh = GitHub(fail=urllib.error.HTTPError(URL, 429, "slow down", {}, None))       # 429: the same way
        st = release.state(now=2000, get=gh, where=lambda url: TAG_PAGE + "v0.4.1")
        self.assertEqual((st["state"], st["latest"]["version"]), ("waiting", "0.4.1"))

    def test_where_reads_a_redirect_and_never_follows_it(self):
        import http.server
        import threading
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                seen.append((self.command, self.path))
                if self.path == "/latest":
                    self.send_response(302)
                    self.send_header("Location", "http://127.0.0.1:1/x/releases/tag/v0.4.0")
                else:
                    self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = "http://127.0.0.1:%d" % srv.server_address[1]
            self.assertEqual(release._where(base + "/latest"), "http://127.0.0.1:1/x/releases/tag/v0.4.0")
            self.assertEqual(release._where(base + "/here"), "")
            self.assertEqual(seen, [("HEAD", "/latest"), ("HEAD", "/here")])     # port 1 was never asked
        finally:
            srv.shutdown()
            srv.server_close()

    def test_the_choice_is_recorded_for_the_waiting_version_with_its_own_apps(self):
        release.state(now=1000, get=GitHub())
        release._seen["at"] = release.time.time()                      # what the screen just read stays fresh
        rec = release.choose({"version": "0.4.0", "choice": "chosen", "apps": ["mail", "drive"]}, by="owner")
        self.assertEqual((rec["apps"], rec["by"], rec["choice"]), (["drive", "mail"], "owner", "chosen"))
        self.assertEqual(release.state()["choice"]["apps"], ["drive", "mail"])
        self.assertEqual(release.choose({"version": "v0.4.0", "choice": "all"})["apps"], [])   # all: everything
        self.assertEqual(release.choose({"version": "0.4.0", "choice": "later"})["apps"], [])
        self.assertEqual([n for n in os.listdir(os.path.dirname(release.CHOICE)) if n.endswith(".tmp")], [])
        self.assertEqual(os.stat(release.CHOICE).st_mode & 0o777, 0o644)       # the apply step reads it, as any user
        for bad in ({"version": "0.4.0", "choice": "now"}, {"version": "0.3.9", "choice": "all"},
                    {"version": "0.4.0", "choice": "chosen", "apps": []},
                    {"version": "0.4.0", "choice": "chosen", "apps": ["old"]},
                    {"version": "0.4.0", "choice": "chosen", "apps": ["../x"]}, ["all"]):
            with self.assertRaises(ValueError, msg=bad):
                release.choose(bad)

    def test_nothing_to_choose_when_up_to_date_and_refusals_in_the_offices_language(self):
        self.on("0.4.0")
        release.state(now=1000, get=GitHub())
        release._seen["at"] = release.time.time()
        with self.assertRaises(ValueError) as he:
            release.choose({"version": "0.4.0", "choice": "all"})
        self.put("locale.json", {"active": "en"})
        with self.assertRaises(ValueError) as en:
            release.choose({"version": "0.4.0", "choice": "all"})
        self.assertIn("אין גרסה", str(he.exception))
        self.assertIn("No version waits", str(en.exception))
        self.assertEqual(release.state()["lang"], "en")


if __name__ == "__main__":
    unittest.main()
