#!/usr/bin/env python3
"""A new version told in the group and followed there until it runs (release_news.py, DGO-3510, DGO-4559), without the
Updates app or Telegram: python3 -m unittest test_release_news. Each version told ONCE — whatever a lost answer, a refusal
or a restart does — the first look silent unless a version waits here, the choice and the take each said once as a new
message, Shabbat and «לספר בקבוצה» kept, the office's language, and the button to «עדכונים»."""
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
CARD = "https://console.bina-solutions.digital-office.co.il/go/updates.examplef"
REL_URL = "https://github.com/bina-solution/digital-office/releases/tag/v0.4.0"


def manifest(apps=8):
    return {"schema": "dgo.release.v1", "version": "0.4.0", "from": "0.3.12", "core": {"files": 41},
            "base": [{"id": "traefik", "files": 2, "title": {"he": "טרפיק", "en": "Traefik"}}],
            "apps": [{"id": "app%d" % i, "files": 1, "title": {"he": "יישום %d" % i, "en": "App %d" % i}}
                     for i in range(apps)] + [{"id": "old", "files": 1, "removed": True}]}


def state(kind="waiting", version="0.4.0", running="0.3.12", doc=0, **more):
    """server/release.py state(): what the Updates app offers."""
    return {"state": kind, "repo": "bina-solution/digital-office", "running": running, "version": version, "url": REL_URL,
            "list": manifest() if doc == 0 else doc, "choice": {}, "auto": False, "hold": "", "failed": None,
            "in_part": False, "tell": True, **more}


def chose(kind, apps=(), at=T0 + 60, by="", version="0.4.0"):
    return {"version": version, "choice": kind, "apps": list(apps), "at": at, "by": by}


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
        return release_news.ReleaseNews(lambda: self.st, self.post, self.path, card=CARD,
                                        clock=lambda: self.now, quiet=lambda t: self.shabbat, log=lambda *_: None)

    def later(self, n, s=release_news.EVERY_S):
        self.now += s
        return n.tick()

    def test_a_release_that_waits_here_is_told_on_the_first_look_with_its_core_apps_and_button(self):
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
        self.assertIn("ב«עדכונים»", t)
        self.assertNotIn("עזריה בקבוצה", t)                              # the choice is in Updates now (DGO-4559)
        rows = f["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["url"] for r in rows], [CARD, REL_URL])
        self.assertTrue(f["link_preview_options"]["is_disabled"])
        # ONCE: the next look, and a new process reading the same file, tell nothing
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.later(self.news()), "")
        self.assertEqual(len(self.post.sent), 1)

    def test_later_is_reminded_once_the_next_day_at_nine_of_the_offices_clock(self):
        # «אחר כך» chosen in «עדכונים» (DGO-3510 step 5b): follow keeps the version, and ONE reminder goes out the next
        # day at 09:00 office time — none before it, none twice, a new «later» a new one; a refusal is tried again
        import datetime
        zone = datetime.timezone(datetime.timedelta(hours=2))            # Jerusalem in December
        n = release_news.ReleaseNews(lambda: self.st, self.post, self.path, card=CARD,
                                     clock=lambda: self.now, quiet=lambda t: self.shabbat, log=lambda *_: None, zone=zone)
        self.assertEqual(n.tick(), "0.4.0: " + reports.SENT)             # the release itself, told
        picked = T0 + 600                                                # 11:43 office time, 17.12
        self.st = state(choice=chose("later", at=picked))
        due = release_news.remind_due(picked, zone)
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
        self.st = state(choice=chose("later", at=self.now))
        self.now += 26 * 3600
        self.assertEqual(self.later(n), "0.4.0: reminded (%s)" % reports.SENT)   # a new «later», a new reminder
        self.st = state(choice=chose("all", at=self.now))
        self.now += 26 * 3600
        self.assertEqual(self.later(n), "0.4.0: chosen (%s)" % reports.SENT)     # chosen otherwise: said, no reminder
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 4)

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
        self.assertEqual([r[0]["url"] for r in rows], [REL_URL])        # a line office is never offered it
        self.assertEqual(self.later(n), "")

    def test_an_office_already_on_the_release_at_first_look_is_silent(self):
        self.st = state("current")
        n = self.news()
        self.assertEqual(n.tick(), "0.4.0: before")
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.post.sent, [])

    def test_a_version_whose_list_was_not_read_is_told_without_it(self):
        self.st = state(doc=None)
        self.assertEqual(self.news().tick(), "0.4.0: " + reports.SENT)
        t = self.post.sent[0][1]["text"]
        self.assertIn("אפשר רק «עדכן הכול»", t)
        self.assertNotIn("הליבה", t)

    def test_a_line_office_told_without_a_list_has_no_two_blank_lines(self):
        self.st = state("line", "0.3.12")
        n = self.news()
        n.tick()                                                         # 0.3.12: before
        self.st = state("line", "0.4.0", doc=None)
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)
        self.assertNotIn("\n\n\n", self.post.sent[0][1]["text"])        # v0.4.0's went with two blank lines

    def test_a_fix_is_told_as_one_that_installs_by_itself(self):
        self.st = state("patch", "0.4.1", "0.4.0")
        self.assertEqual(self.news().tick(), "0.4.1: " + reports.SENT)
        f = self.post.sent[0][1]
        self.assertIn("תיקון לגרסה של הלשכה: ", f["text"])
        self.assertIn("הוא מותקן לבד", f["text"])
        self.assertNotIn("אחר כך", f["text"])                            # nothing to choose
        self.assertEqual(f["reply_markup"]["inline_keyboard"][0][0], {"text": "מה משתנה, ב«עדכונים»", "url": CARD})

    def test_a_version_the_switch_takes_and_one_on_hold_say_so(self):
        self.st = state(auto=True)
        self.news().tick()
        self.assertIn("«לעדכן בלי לשאול» פועל", self.post.sent[0][1]["text"])
        self.st = state(version="0.5.0", auto=True, hold="עד יום ראשון")
        self.later(self.news())
        t = self.post.sent[1][1]["text"]
        self.assertIn("מושהים", t)
        self.assertIn("עד יום ראשון", t)
        self.assertNotIn("מותקנת לבד", t)

    def test_the_offer_goes_on_the_choice_then_the_version_that_runs_each_once_and_each_a_new_message(self):
        """The owner, msg 9045: «להמשיך את הצעת העדכון בזמן אמת בקבוצה»; msg 3844: a message that went is never edited."""
        n = self.news()
        n.tick()
        self.st = state(choice=chose("all", by="willi"))
        self.assertEqual(self.later(n), "0.4.0: chosen (%s)" % reports.SENT)
        t = self.post.sent[1][1]["text"]
        self.assertIn("נבחר (", t)
        self.assertIn("willi", t)
        self.assertIn("לעדכן הכול ל-", t)
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.later(self.news()), "")                    # a new process: said already
        self.st = state("current", running="0.4.0")
        self.assertEqual(self.later(self.news()), "0.4.0: installed (%s)" % reports.SENT)
        self.assertIn("הלשכה עודכנה ל-", self.post.sent[2][1]["text"])
        self.assertEqual(self.later(self.news()), "")
        self.assertEqual([m for m, _ in self.post.sent], ["sendMessage"] * 3)

    def test_the_version_that_runs_is_said_also_when_a_newer_one_is_out_already(self):
        n = self.news()
        n.tick()
        self.st = state("patch", "0.4.1", "0.4.0")
        self.assertEqual(self.later(n), "0.4.0: installed (%s)" % reports.SENT)
        self.assertEqual(self.later(n), "0.4.1: " + reports.SENT)
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 3)

    def test_a_choice_of_some_apps_names_them_and_a_new_choice_is_said_again(self):
        n = self.news()
        n.tick()
        self.st = state(choice=chose("chosen", ["app1", "app3"]))
        self.later(n)
        self.assertIn("את הליבה ואת יישום 1, יישום 3.", self.post.sent[1][1]["text"])
        self.st = state(choice=chose("chosen", [], at=T0 + 90))
        self.later(n)
        self.assertIn("לעדכן רק את הליבה", self.post.sent[2][1]["text"])
        self.st = state(choice=chose("all", at=T0 + 120))
        self.assertEqual(self.later(n), "0.4.0: chosen (%s)" % reports.SENT)
        self.assertEqual(len(self.post.sent), 4)

    def test_what_was_never_offered_here_is_not_followed(self):
        n = self.news()
        self.st = state("current", running="0.4.0")
        self.assertEqual(n.tick(), "0.4.0: before")
        self.assertEqual(self.later(n), "")
        self.assertEqual(self.post.sent, [])

    def test_a_take_in_part_is_follows_to_say(self):
        n = self.news()
        n.tick()
        self.st = state("current", running="0.4.0", in_part=True)
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 1)

    def test_a_step_that_did_not_go_out_is_said_at_the_next_look(self):
        n = self.news()
        n.tick()
        self.st = state(choice=chose("all"))
        self.post.fail = reports.Waits("no bot")
        self.assertEqual(self.later(n), "")
        self.post.fail = reports.MaybeSent("timeout")                    # a lost answer counts as sent
        self.assertEqual(self.later(n), "0.4.0: chosen (%s)" % reports.MAYBE)
        self.post.fail = None
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 1)

    def test_telling_switched_off_tells_and_marks_nothing(self):
        self.st = state(tell=False)
        n = self.news()
        self.assertEqual(n.tick(), "")
        self.assertFalse(os.path.exists(self.path))
        self.st = state()
        self.assertEqual(self.later(n), "0.4.0: " + reports.SENT)

    def test_the_message_that_went_is_numbered_and_on_the_groups_stream(self):
        """v0.4.0 on the HP, 17.12 22:26Z: told, and missing from the feed and `telegram history` — a bot never hears
        itself, and the teller echoed nothing. Its number is kept and the message echoed, once; a broken echo is said,
        and the message still counts as sent."""
        echoed = []
        n = release_news.ReleaseNews(lambda: self.st, self.post, self.path, card=CARD,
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
        n = release_news.ReleaseNews(lambda: self.st, self.post, self.path, card=CARD,
                                     clock=lambda: self.now, quiet=lambda t: self.shabbat, log=said.append, echo=broken)
        self.assertEqual(self.later(n), "0.4.1: " + reports.SENT)
        self.assertTrue(any("its record did not" in s for s in said), said)
        self.assertEqual(self.later(n), "")
        self.assertEqual(len(self.post.sent), 2)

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

    def test_a_link_telegram_cannot_open_is_left_out_not_the_message(self):
        n = release_news.ReleaseNews(lambda: self.st, self.post, self.path,
                                     card="http://console.localhost/go/updates", clock=lambda: self.now,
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
        for kind in ("none", "unknown", "unread"):
            self.st = dict(state(), state=kind)
            self.assertEqual(self.later(self.news()), "", kind)
        self.st = {"state": "unread", "version": None}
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
        self.st = state(choice=chose("chosen", ["app1"], by="willi"))
        self.later(self.news())
        t = self.post.sent[1][1]["text"]
        self.assertIn("update the core and App 1 to", t)
        self.assertNotIn("לשכה", t)

    def test_no_emoji_and_every_hebrew_line_opens_right_to_left(self):
        self.news().tick()
        t = self.post.sent[0][1]["text"]
        for ln in t.split("\n"):
            if ln:
                self.assertTrue(ln.startswith(release_news.RLM), ln)
        self.assertFalse(any(ord(c) >= 0x1F000 for c in t))


if __name__ == "__main__":
    unittest.main()
