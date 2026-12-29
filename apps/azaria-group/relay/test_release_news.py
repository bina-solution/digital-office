#!/usr/bin/env python3
"""A new public release told in the group (release_news.py, DGO-3510, msg 4989), without GitHub or Telegram:
python3 -m unittest test_release_news. Each release told ONCE — whatever a lost answer, a refusal or a restart does —
the first look silent unless a release waits here, the list waited for, Shabbat kept, the office's language, the core
and every app in the words, and the card's button for an office it waits for."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "server"))

import language  # noqa: E402
import release_news  # noqa: E402
import reports  # noqa: E402

T0 = 1797500000.0                     # 2026-12-17 09:33 UTC
CARD = "https://console.bina-solutions.digital-office.co.il/go/azaria-group.examplef/reports"
REL_URL = "https://github.com/bina-solution/digital-office/releases/tag/v0.4.0"


def iso(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def manifest(apps=8):
    return {"schema": "dgo.release.v1", "version": "0.4.0", "from": "0.3.12", "core": {"files": 41},
            "base": [{"id": "traefik", "files": 2, "title": {"he": "טרפיק", "en": "Traefik"}}],
            "apps": [{"id": "app%d" % i, "files": 1, "title": {"he": "יישום %d" % i, "en": "App %d" % i}}
                     for i in range(apps)] + [{"id": "old", "files": 1, "removed": True}]}


def state(kind="waiting", version="0.4.0", at=T0 - 7200, doc=None, ms="ok", mine="0.3.12"):
    return {"state": kind, "repo": "bina-solution/digital-office", "mine": {"version": mine},
            "latest": {"version": version, "tag": "v" + version, "url": REL_URL, "at": iso(at)},
            "manifest": (manifest() if doc is None else doc) if kind == "waiting" else None,
            "manifest_state": ms if kind == "waiting" else ""}


class Post:
    def __init__(self):
        self.sent, self.fail = [], None

    def __call__(self, method, fields):
        if self.fail is not None:
            raise self.fail
        self.sent.append((method, fields))
        return {"message_id": 5691 + len(self.sent), "chat": {"id": -1001234567890}, "text": fields["text"]}


class News(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "relay", "release-news.json")
        self.now = T0
        self.st = state()
        self.listed = {"latest": {"version": "0.4.0"}, "manifest": manifest(), "manifest_state": "ok"}
        self.post = Post()
        self.shabbat = False
        self.locale("he")
        self.was = os.environ.get("OFFICE_LOCALE_FILE")
        os.environ["OFFICE_LOCALE_FILE"] = os.path.join(self.tmp.name, "locale.json")

    def locale(self, code):
        """The office's language, as its compiled locale.json says (test_updates' way)."""
        with open(os.path.join(self.tmp.name, "locale.json"), "w", encoding="utf-8") as f:
            json.dump({"active": code}, f)
        language._SEEN.update(mtime=None)

    def tearDown(self):
        if self.was is None:
            os.environ.pop("OFFICE_LOCALE_FILE", None)
        else:
            os.environ["OFFICE_LOCALE_FILE"] = self.was
        language._SEEN.update(mtime=None)
        self.tmp.cleanup()

    def news(self):
        return release_news.ReleaseNews(lambda now: self.st, lambda now: self.listed, self.post, self.path, card=CARD,
                                        clock=lambda: self.now, quiet=lambda t: self.shabbat, log=lambda *_: None)

    def later(self, n, s=release_news.EVERY_S):
        self.now += s
        return n.tick()

    def test_a_release_that_waits_here_is_told_on_the_first_look_with_its_core_apps_and_card(self):
        n = self.news()
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)
        (method, f), = self.post.sent
        self.assertEqual(method, "sendMessage")
        t = f["text"]
        self.assertIn("גרסה חדשה של הלשכה הדיגיטלית", t)
        self.assertNotIn("DGO", t)
        self.assertIn("v0.4.0", t)
        self.assertIn("v0.3.12", t)
        self.assertIn("הליבה: 41 קבצים", t)
        self.assertIn("רכיבי בסיס (1): טרפיק", t)
        self.assertIn("יישומים שמתעדכנים (8): יישום 0, יישום 1, יישום 2, יישום 3, יישום 4, יישום 5, ועוד 2", t)
        self.assertIn("יישומים שיוצאים מהגרסה (1)", t)
        self.assertIn("עזריה בקבוצה › עדכונים", t)
        rows = f["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["url"] for r in rows], [CARD, REL_URL])
        self.assertTrue(f["link_preview_options"]["is_disabled"])
        # ONCE: the next look, and a new process reading the same file, tell nothing
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.later(self.news()), "")
        self.assertEqual(len(self.post.sent), 1)

    def test_later_is_reminded_once_the_next_day_at_nine_of_the_offices_clock(self):
        # «אחר כך» chosen on the card (DGO-3510 step 5b): follow keeps the version, and ONE reminder goes out the next
        # day at 09:00 office time — none before it, none twice, a new «later» a new one; a refusal is tried again
        import datetime
        zone = datetime.timezone(datetime.timedelta(hours=2))            # Jerusalem in December
        n = release_news.ReleaseNews(lambda now: self.st, lambda now: self.listed, self.post, self.path, card=CARD,
                                     clock=lambda: self.now, quiet=lambda t: self.shabbat, log=lambda *_: None, zone=zone)
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)             # the release itself, told
        chose = T0 + 600                                                 # 11:43 office time, 17.12
        self.st = dict(state(), choice={"version": "0.4.0", "choice": "later", "apps": [], "at": chose})
        due = release_news.remind_due(chose, zone)
        self.assertEqual(datetime.datetime.fromtimestamp(due, zone).strftime("%Y-%m-%d %H:%M"), "2026-12-18 09:00")
        self.now = due - 60
        self.assertEqual(self.later(n, 0), "")                           # not before nine
        self.assertEqual(len(self.post.sent), 1)
        self.now = due - release_news.EVERY_S + 1
        self.post.fail = reports.Waits("no group")                       # nothing went out: looked at again
        self.assertEqual(self.later(n), "")
        self.post.fail = None
        self.assertEqual(self.later(n), "0.4.0: reminded (%s)" % reports.SENT)
        (method, f) = self.post.sent[-1]
        self.assertIn("תזכורת", f["text"])
        self.assertIn("v0.3.12", f["text"])
        self.assertEqual(f["reply_markup"]["inline_keyboard"][0][0]["url"], CARD)
        self.assertEqual(self.later(n), "")                              # once
        self.assertEqual(self.later(self.news()), "")                    # …a new process too
        self.st = dict(state(), choice={"version": "0.4.0", "choice": "later", "apps": [], "at": self.now})
        self.now += 26 * 3600
        self.assertEqual(self.later(n), "0.4.0: reminded (%s)" % reports.SENT)   # a new «later», a new reminder
        self.st = dict(state(), choice={"version": "0.4.0", "choice": "all", "apps": [], "at": self.now})
        self.now += 26 * 3600
        self.assertEqual(self.later(n), "")                              # chosen otherwise: no reminder
        self.assertEqual(len(self.post.sent), 3)

    def test_the_first_look_of_a_line_office_records_the_release_out_there_and_tells_the_next(self):
        self.st = state("line", "0.3.12")
        n = self.news()
        self.assertEqual(n.tick(), "0.3.12: before")
        self.assertEqual(self.post.sent, [])
        self.st = state("line", "0.4.0")
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)
        t = self.post.sent[0][1]["text"]
        self.assertIn("v0.4.0", t)
        self.assertIn("פורסמה ברפו הציבורי", t)
        self.assertIn("bina-solution/digital-office", t)
        self.assertIn("הליבה: 41 קבצים", t)
        self.assertIn("כל לשכה שעל גרסה ציבורית", t)
        rows = self.post.sent[0][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["url"] for r in rows], [REL_URL])        # a line office is never offered the card
        self.assertEqual(self.later(n), "")

    def test_an_office_already_on_the_release_at_first_look_is_silent(self):
        self.st = state("current")
        n = self.news()
        self.assertEqual(n.tick(), "0.4.0: before")
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.post.sent, [])

    def test_the_list_is_waited_for_then_told_without_it(self):
        self.st = state(at=T0 - 60, doc={}, ms="none")
        self.st["manifest"] = None
        n = self.news()
        self.assertEqual(n.tick(), "")                                   # a minute old, no list yet: waits
        self.now = T0 - 60 + release_news.LIST_WAIT_S
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)
        t = self.post.sent[0][1]["text"]
        self.assertIn("רשימת השינויים של הגרסה לא צורפה", t)
        self.assertNotIn("הליבה", t)

    def test_a_release_read_without_the_api_waits_for_its_list_from_its_first_sight(self):
        """server/release.py read it from github.com (the API's keyless limit spent on the HP, 17.12): no published_at.
        Its wait counts from the first look that saw it — across a restart — never from 1970, which is no wait."""
        self.st = state("line", "0.3.12")
        n = self.news()
        n.tick()                                                         # 0.3.12: before
        self.st = state("line", "0.4.0")
        self.st["latest"]["at"] = ""
        self.listed = {"latest": {"version": "0.4.0"}, "manifest": None, "manifest_state": "none"}
        self.assertEqual(self.later(n), "")
        first = self.now
        self.assertEqual(self.later(self.news()), "")                    # a restart keeps the first sight
        self.now = first + release_news.LIST_WAIT_S - 1
        self.assertEqual(self.news().tick(), "")
        self.now = first + release_news.LIST_WAIT_S
        self.assertEqual(self.news().tick(), "0.4.0: " + reports.SENT)
        (_, f), = self.post.sent
        self.assertIn("v0.4.0", f["text"])
        self.assertNotIn("הליבה", f["text"])
        self.assertNotIn("\n\n\n", f["text"])                            # v0.4.0's went with two blank lines
        self.assertEqual(self.later(self.news()), "")                    # and once

    def test_the_message_that_went_is_numbered_and_on_the_groups_stream(self):
        """v0.4.0 on the HP, 17.12 22:26Z: told, and missing from the feed and `telegram history` — a bot never hears
        itself, and the teller echoed nothing. Its number is kept and the message echoed, once; a broken echo is said,
        and the message still counts as sent."""
        echoed = []
        n = release_news.ReleaseNews(lambda now: self.st, lambda now: self.listed, self.post, self.path, card=CARD,
                                     clock=lambda: self.now, quiet=lambda t: self.shabbat, log=lambda *_: None,
                                     echo=lambda m: echoed.append(m) or "")
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)
        self.assertEqual([(m["message_id"], m["text"]) for m in echoed], [(5692, self.post.sent[0][1]["text"])])
        with open(self.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["told"]["0.4.0"]["msg"], 5692)
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(echoed), 1)
        self.st = state(version="0.4.1")                                 # an echo that breaks: said, sent all the same

        def broken(m):
            raise OSError("redis is down")
        said = []
        n = release_news.ReleaseNews(lambda now: self.st, lambda now: self.listed, self.post, self.path, card=CARD,
                                     clock=lambda: self.now, quiet=lambda t: self.shabbat, log=said.append, echo=broken)
        self.assertEqual(self.later(n), "0.4.1: " + reports.SENT)
        self.assertTrue(any("its record did not" in s for s in said), said)
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 2)

    def test_a_publish_time_once_read_is_kept_when_a_later_read_has_none(self):
        """Read through the API first (its time said), then from github.com once the keyless limit is spent: the wait
        still counts from when it was published, not again from the later read."""
        self.st = state(at=T0 - 60, ms="none")
        self.st["manifest"] = None
        n = self.news()
        self.assertEqual(n.tick(), "")
        self.st["latest"]["at"] = ""
        self.now = T0 - 60 + release_news.LIST_WAIT_S - release_news.EVERY_S
        self.assertEqual(n.tick(), "")                                   # still within its hour: no «1970»
        self.now = T0 - 60 + release_news.LIST_WAIT_S
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)             # its hour from publishing, not a new one

    def test_a_list_that_comes_while_it_waits_is_in_the_message(self):
        self.st = state(at=T0 - 60, ms="none")
        n = self.news()
        self.assertEqual(n.tick(), "")
        self.st = state(at=T0 - 60)
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)
        self.assertIn("הליבה: 41 קבצים", self.post.sent[0][1]["text"])

    def test_a_dgo_that_skipped_versions_is_offered_update_all_only(self):
        self.st = state(ms="partial", mine="0.3.10")
        self.news().tick()
        self.assertIn("אפשר רק «עדכן הכל»", self.post.sent[0][1]["text"])

    def test_a_lost_answer_counts_as_sent(self):
        self.post.fail = reports.MaybeSent("timeout")
        n = self.news()
        self.assertEqual(n.tick(), "0.4.0: " + reports.MAYBE)
        self.post.fail = None
        self.assertEqual(self.later(n, 10 * release_news.RETRY_S), "")
        self.assertEqual(self.post.sent, [])

    def test_a_restart_cut_in_the_middle_never_tells_it_twice(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"seen": "0.4.0", "told": {"0.4.0": {"at": T0, "result": reports.MAKING, "tries": 1}}}, f)
        self.assertEqual(self.news().tick(), "")
        self.assertEqual(self.post.sent, [])

    def test_a_refusal_is_tried_again_apart_and_at_most_tries_times(self):
        self.post.fail = RuntimeError("Telegram: Bad Request: chat not found")
        n = self.news()
        self.assertIn("chat not found", n.tick())
        self.assertEqual(self.later(n), "")                              # EVERY_S later: not yet RETRY_S
        for _ in range(release_news.TRIES - 1):
            self.assertIn("chat not found", self.later(n, release_news.RETRY_S))
        self.assertEqual(self.later(n, release_news.RETRY_S), "")        # TRIES spent
        self.post.fail = None
        self.assertEqual(self.later(n, release_news.RETRY_S), "")
        self.assertEqual(self.post.sent, [])

    def test_an_outage_or_a_429_is_tried_again_without_counting(self):
        later = RuntimeError("Telegram: Too Many Requests: retry after 30")
        later.kind = "later"                           # updates.kind_of_failure's word for «nothing went out»
        self.post.fail = later
        n = self.news()
        for _ in range(release_news.TRIES + 3):
            self.assertIn("Too Many Requests", self.later(n, release_news.RETRY_S))
        self.post.fail = None
        self.assertEqual(self.later(n, release_news.RETRY_S), "0.4.0: " + reports.SENT)
        self.assertEqual(len(self.post.sent), 1)

    def test_a_card_link_telegram_cannot_open_is_left_out_not_the_message(self):
        n = release_news.ReleaseNews(lambda now: self.st, lambda now: self.listed, self.post, self.path,
                                     card="http://console.localhost/go/azaria-group/reports", clock=lambda: self.now,
                                     quiet=lambda t: False, log=lambda *_: None)
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)
        rows = self.post.sent[0][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["url"] for r in rows], [REL_URL])

    def test_no_group_waits_and_counts_no_try(self):
        self.post.fail = reports.Waits("no group")
        n = self.news()
        for _ in range(release_news.TRIES + 2):
            self.assertIn("no group", self.later(n))
        self.post.fail = None
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)

    def test_shabbat_holds_it_until_it_ends(self):
        self.shabbat = True
        n = self.news()
        self.assertEqual(n.tick(), "")
        self.assertEqual(self.later(n), "")
        self.shabbat = False
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)

    def test_an_older_release_than_the_last_one_seen_is_never_told(self):
        self.st = state("line", "0.4.0")
        n = self.news()
        n.tick()
        self.st = state("line", "0.3.12")
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.post.sent, [])

    def test_states_with_nothing_to_tell_are_silent(self):
        for kind in ("none", "unknown", "unreadable"):
            self.st = dict(state(), state=kind)
            self.assertEqual(self.later(self.news()), "", kind)
        self.st = {"state": "none", "latest": None}
        self.assertEqual(self.later(self.news()), "")
        self.assertEqual(self.post.sent, [])

    def test_an_english_dgo_reads_english(self):
        self.locale("en")
        self.news().tick()
        f = self.post.sent[0][1]
        t = f["text"]
        self.assertIn("A new DGO version: v0.4.0 — this DGO is on v0.3.12", t)
        self.assertIn("Core: 41 files", t)
        self.assertIn("Apps that update (8): App 0, App 1, App 2, App 3, App 4, App 5, and 2 more", t)
        self.assertNotIn("לשכה", t)
        self.assertEqual(f["reply_markup"]["inline_keyboard"][0][0]["text"], "Update all, or choose apps")

    def test_no_emoji_and_every_hebrew_line_opens_right_to_left(self):
        self.news().tick()
        t = self.post.sent[0][1]["text"]
        for ln in t.split("\n"):
            if ln:
                self.assertTrue(ln.startswith(release_news.RLM), ln)
        self.assertFalse(any(ord(c) >= 0x1F000 for c in t))


if __name__ == "__main__":
    unittest.main()
