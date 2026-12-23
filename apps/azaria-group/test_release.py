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
import time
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
        self.saved = (release.REGISTRY, release.CHOICE, release._get, release._where, release._door)
        release._door = lambda *a, **k: None                  # no Updates door: an office before DGO-3844 step 3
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
        release.REGISTRY, release.CHOICE, release._get, release._where, release._door = self.saved
        self.tmp.cleanup()

    def the_real_github(self, url, *a, **k):
        raise AssertionError("this test asked the real GitHub for %s — a read its fake was not handed" % url)

    def put(self, name, doc):
        with open(os.path.join(self.reg, name), "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def on(self, version, ahead=0, origin="bina-solution/digital-office"):
        self.put("version.json", {"schema": "dgo.version.v1", "version": version, "tag": "v" + version,
                                  "ahead": ahead, "commit": "a" * 40, "branch": "main", "origin": origin})

    def door(self, release_tag="v0.4.0", ok_at="2026-12-20T18:00:00Z", error=None, man="same", choice=None, answer=None,
             checked=None):
        """The Updates app's door (DGO-3844 step 3) as the card reads it: GET its facts and its choice; a POST answers
        `answer` (a record, a Refused or an OSError to raise). `self.posts` keeps what was sent. Checked NOW unless
        `checked` (epoch) says when: the card reads the real clock, and facts nobody refreshes are no answer."""
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if checked is None else checked))
        facts = {"schema": "dgo.updates.v1", "follow": "main", "checked_at": stamp, "ok_at": ok_at,
                 "error": error, "release": release_tag, "published_at": "2026-12-19T10:00:00Z", "running": "v0.3.12",
                 "manifest": manifest((release_tag or "v0").lstrip("v")) if man == "same" else man,
                 "manifest_error": None}
        self.posts = []

        def fake(path="/api/updates", body=None, timeout=4):
            if body is None:
                return {"facts": facts, "choice": choice or {}}
            self.posts.append((path, body))
            if isinstance(answer, Exception):
                raise answer
            return {"choice": answer if answer is not None else dict(body, at=5.0)}
        release._door = fake

    def test_the_updates_apps_facts_are_the_answer_and_github_is_never_asked(self):
        self.door()
        st = release.state()                                  # _get is the_real_github: any read of it fails the test
        self.assertEqual((st["state"], st["via"], st["latest"]["version"], st["latest"]["at"], st["manifest_state"]),
                         ("waiting", "updates", "0.4.0", "2026-12-19T10:00:00Z", "ok"))
        self.assertEqual([a["id"] for a in st["manifest"]["apps"]], ["drive", "mail", "old"])
        self.assertTrue(st["latest"]["url"].endswith("/bina-solution/digital-office/releases/tag/v0.4.0"))

    def test_the_updates_apps_failed_check_is_an_outage_with_its_last_answer(self):
        self.door(error="the public repository did not answer git ls-remote")
        st = release.state()
        self.assertEqual((st["state"], st["latest"]["version"], st["error"]), ("waiting", "0.4.0", "unreachable"))
        self.assertIn("did not answer", st["detail"])
        self.door(release_tag=None, ok_at=None, error="the public repository did not answer", man=None)
        self.assertEqual(release.state()["state"], "unreadable")
        self.door(release_tag=None, man=None)
        self.assertEqual(release.state()["state"], "none")
        self.door(man=manifest("0.3.9"))
        self.assertEqual(release.state()["manifest_state"], "none")

    def test_a_door_that_never_checked_leaves_the_card_on_github(self):
        self.door()
        fake = release._door
        release._door = lambda path="/api/updates", body=None, timeout=4: {"facts": {}, "choice": {}}
        st = release.state(now=1000, get=GitHub())
        self.assertEqual((st["via"], st["state"], st["latest"]["version"]), ("github", "waiting", "0.4.0"))
        release._door = fake

    def test_facts_nobody_refreshes_are_no_answer_and_github_is_read(self):
        self.door(checked=time.time() - 2 * 3600)
        self.assertEqual(release.state()["via"], "updates")
        self.door(checked=time.time() - release.UPDATES_STALE - 60)
        release._seen.update(at=0.0)
        release._get = GitHub()                               # the card reads GitHub again, as before step 3
        st = release.state()
        self.assertEqual((st["via"], st["state"], st["latest"]["version"]), ("github", "waiting", "0.4.0"))
        rec = release.choose({"version": "0.4.0", "choice": "later"})
        self.assertEqual((self.posts, rec["choice"]), ([], "later"), "never sent to a door nobody refreshes")
        self.assertTrue(os.path.exists(release.CHOICE), "the card keeps its own record there, as before")

    def test_the_choice_goes_to_updates_and_its_refusal_is_said(self):
        self.door()
        rec = release.choose({"version": "0.4.0", "choice": "chosen", "apps": ["mail", "drive"]}, by="owner")
        self.assertEqual(self.posts, [("/api/updates/choice", {"version": "0.4.0", "choice": "chosen",
                                                                "apps": ["drive", "mail"], "by": "owner"})])
        self.assertEqual(rec["apps"], ["drive", "mail"])
        self.assertFalse(os.path.exists(release.CHOICE), "nothing written beside the one record")
        self.door(answer=release.Refused("v0.4.0 is a patch of v0.3.12: follow takes it by itself"))
        with self.assertRaisesRegex(ValueError, "«עדכונים» לא רשם את הבחירה: v0.4.0 is a patch"):
            release.choose({"version": "0.4.0", "choice": "later"})
        self.door(answer=OSError("Updates did not answer"))
        with self.assertRaisesRegex(ValueError, "לא ענה, וייתכן שהבחירה לא נרשמה"):
            release.choose({"version": "0.4.0", "choice": "all"})
        self.assertFalse(os.path.exists(release.CHOICE), "a door that fails is said, never written around")

    def test_the_choice_shown_is_the_later_one_as_follow_reads_it(self):
        os.makedirs(os.path.dirname(release.CHOICE), exist_ok=True)
        with open(release.CHOICE, "w", encoding="utf-8") as f:
            json.dump({"version": "0.4.0", "choice": "all", "apps": [], "at": 100.0, "by": ""}, f)
        theirs = {"version": "0.4.0", "choice": "later", "apps": [], "at": 200.0, "by": ""}
        self.door(choice=theirs)
        self.assertEqual(release.state()["choice"]["choice"], "later")
        self.door(choice=dict(theirs, at=50.0))
        self.assertEqual(release.state()["choice"]["choice"], "all")
        self.door(choice=dict(theirs, at=100.0))
        self.assertEqual(release.state()["choice"]["choice"], "later", "a tie: Updates', as follow")
        # whole seconds, as follow's choice_lines reads them: 100.9 and 100.1 are the same second — Updates' stands
        self.door(choice=dict(theirs, at=100.1))
        with open(release.CHOICE, "w", encoding="utf-8") as f:
            json.dump({"version": "0.4.0", "choice": "all", "apps": [], "at": 100.9, "by": ""}, f)
        self.assertEqual(release.state()["choice"]["choice"], "later", "the same second as follow reads it")
        # a stamp that is no positive number is no choice there either
        for at in (True, 0, -5.0):
            self.door(choice=dict(theirs, at=at))
            self.assertEqual(release.state()["choice"]["choice"], "all", repr(at))
        self.door(choice=dict(theirs, version="0.3.9", at=900.0))
        self.assertEqual(release.state()["choice"]["choice"], "all", "another version's choice is none")

    def test_facts_dated_ahead_of_the_clock_are_no_answer(self):
        self.door(checked=time.time() + release.UPDATES_AHEAD + 600)
        release._get = GitHub()
        self.assertEqual(release.state()["via"], "github")
        self.door(checked=time.time() + 60)                   # a minute of skew between two clocks is no wrong one
        self.assertEqual(release.state()["via"], "updates")

    def test_a_post_that_timed_out_is_read_back_from_the_door(self):
        self.door(answer=OSError("Updates did not answer"))
        fake = release._door
        held = {}

        def door(path="/api/updates", body=None, timeout=4):
            doc = fake(path, body, timeout)
            if body is None and held:
                doc = dict(doc, choice=held)
            return doc
        release._door = door
        held.update({"version": "0.4.0", "choice": "later", "apps": [], "at": 7.0, "by": ""})
        self.assertEqual(release.choose({"version": "0.4.0", "choice": "later"})["at"], 7.0, "written all the same")
        with self.assertRaisesRegex(ValueError, "וייתכן שהבחירה לא נרשמה"):
            release.choose({"version": "0.4.0", "choice": "all"})        # the door holds another one: said
        self.assertFalse(os.path.exists(release.CHOICE))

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

    def test_the_door_over_http_answers_refuses_fails_or_is_not_there(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def reply(self, code, doc):
                body = json.dumps(doc).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply(200, {"facts": {"schema": "dgo.updates.v1"}, "choice": {}})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.reply(*{"later": (409, {"error": "a patch is taken by itself"}),
                             "all": (500, {"error": "disk full"})}.get(body["choice"], (200, {"choice": body})))

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        door, saved_url = self.saved[4], release.UPDATES          # the real one (setUp stubbed it)
        try:
            release.UPDATES = "http://127.0.0.1:%d" % srv.server_address[1]
            self.assertEqual(door()["facts"], {"schema": "dgo.updates.v1"})
            self.assertEqual(door("/api/updates/choice", {"choice": "chosen"})["choice"], {"choice": "chosen"})
            with self.assertRaisesRegex(release.Refused, "a patch is taken by itself"):
                door("/api/updates/choice", {"choice": "later"})
            with self.assertRaisesRegex(OSError, "Updates answered 500: disk full"):
                door("/api/updates/choice", {"choice": "all"})
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertIsNone(door(), "no door: the card reads GitHub, as before step 3")
        with self.assertRaisesRegex(OSError, "Updates did not answer"):
            door("/api/updates/choice", {"choice": "all"})
        # a reply that is no HTTP at all (a half-started door, another service on its port): none, never a 500 here
        import socketserver

        class Garbage(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                self.request.sendall(b"NOT HTTP AT ALL\r\n\r\n")
        bad = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Garbage)
        threading.Thread(target=bad.serve_forever, daemon=True).start()
        try:
            release.UPDATES = "http://127.0.0.1:%d" % bad.server_address[1]
            self.assertIsNone(door())
            with self.assertRaisesRegex(OSError, "Updates did not answer"):
                door("/api/updates/choice", {"choice": "all"})
        finally:
            bad.shutdown()
            bad.server_close()
        release.UPDATES = saved_url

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
