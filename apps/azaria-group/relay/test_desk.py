#!/usr/bin/env python3
"""The group desk's rules (desk.py) and the relay's line (relay_group.py), without redis or Telegram:
    python3 apps/azaria-group/relay/test_desk.py
Each case is a failure read in the group's thread of 2026-11-03/04 (DGO-1352)."""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
# the Plane outbox in a folder of these tests' own, set before desk reads it at import: a note queued by a run of
# this file landed in the office's REAL outbox (`.state/outbox/project-pln/pending/000023`, 2026-12-07 10:38 UTC — a
# «Plane answered 201» comment for the real DGO-3086), first in line to be sent (DGO-3094)
import tempfile      # noqa: E402
os.environ["DGO_OUTBOX_DIR"] = tempfile.mkdtemp()
import desk          # noqa: E402
import relay_group   # noqa: E402

# the relay's cursor in a folder of these tests' own — never the machine's /state/last-id, a real path (in the relay's
# container too): a cursor another run left there made the loop test skip its message (measured 2026-11-25)
import tempfile      # noqa: E402
os.environ["STATE_FILE"] = os.path.join(tempfile.mkdtemp(), "last-id")    # set, never setdefault (the reader)

GROUP = -1001234567890
#: the bot's names as this group's getMe gave them — the relay's code holds none of an office's own (DGO-2276)
BOTS = set(relay_group.DEFAULT_BOT_NAMES) | {"Bina Agent", "BinaSolutionsAgentBot"}


def own_settings(test, model=None):
    """The group's settings (`azaria.model`, DGO-3338) in a folder of the test's own, with no flow event: inside the
    relay's container server.SETTINGS is the office's real /data/settings.json and flowpub is importable — a test that
    writes the setting (route.set_group_model) must touch neither. → the settings module."""
    import route  # noqa: PLC0415
    srv = route._server()
    folder = tempfile.mkdtemp()
    for name, value in (("DATA", folder), ("SETTINGS", os.path.join(folder, "settings.json")), ("flowpub", None)):
        patcher = mock.patch.object(srv, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)
    if model is not None:
        route.set_group_model(model)          # the relay's own write: a Hebrew name kept as the name it means
    return srv


class FakeRedis:
    """The few commands the desk speaks, over dicts — enough to prove what is stored and read back."""

    def __init__(self, refuse_writes=False, lose_socket=False):
        self.h, self.stream, self.ttl, self.refuse, self.lose = {}, [], {}, refuse_writes, lose_socket
        self.sock = None

    def connect(self):
        self.sock = object()

    def close(self):
        self.sock = None

    def cmd(self, op, *a):
        h = self.h
        if self.lose:
            raise ConnectionError("redis closed the connection")
        if self.refuse and op in ("HSET", "HSETNX", "XADD", "HDEL"):
            raise ConnectionError("redis refused: OOM command not allowed when used memory > 'maxmemory'.")
        if op == "EXPIRE":
            self.ttl[a[0]] = int(a[1])
            return 1
        if op == "HSETNX":
            if str(a[1]) in h.get(a[0], {}):
                return 0
            h.setdefault(a[0], {})[str(a[1])] = a[2]
            return 1
        if op == "HSET":
            h.setdefault(a[0], {})[str(a[1])] = a[2]
            return 1
        if op == "HGET":
            return h.get(a[0], {}).get(str(a[1]))
        if op == "HGETALL":
            out = []
            for k, v in h.get(a[0], {}).items():
                out += [k, v]
            return out
        if op == "HLEN":
            return len(h.get(a[0], {}))
        if op == "HKEYS":
            return list(h.get(a[0], {}))
        if op == "HDEL":
            return 1 if h.get(a[0], {}).pop(str(a[1]), None) is not None else 0
        if op == "XADD":
            self.stream.append(a)
            return "1-0"
        if op == "SET" and a[0] == relay_group.STATUS_KEY:   # the relay's own status (DGO-2501), not the desk's
            self.status = a[1]
            return "OK"
        raise AssertionError("unexpected redis command " + op)


class FakePublisher:
    """flowpub's emit, recorded (DGO-1402: the desk's events go through the office's one publisher)."""

    def __init__(self):
        self.events = []

    def emit(self, app, type_, title, data=None, link=""):
        self.events.append((app, type_, title, data or {}))
        return True


# no test here reaches a real redis: every event the desk publishes is recorded instead
desk._flowpub = FakePublisher()


def owner_msg(mid, text, reply_to=None, media=None):
    return {"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": mid, "sender": "ED",
            "text": text, "reply_to": reply_to, "media": media}


T0 = "2026-11-04T11:26:00Z"


class Notes(unittest.TestCase):
    """A session's research, progress and complications stay with the request — msg 3749: «כדי שהמידע לא יישאר רק בסשן»."""

    def test_a_note_is_kept_with_its_kind_and_time(self):
        rec = desk.take(desk.new_record(owner_msg(7, "…"), T0), ["DGO-3086"], at=T0)
        desk.note(rec, "the desk kept no place for research", "research", at=T0)
        desk.note(rec, "desk note writes it to the item", at=T0)       # the default kind is progress
        self.assertEqual([n["kind"] for n in rec["notes"]], ["research", "progress"])
        self.assertEqual(rec["notes"][0]["at"], T0)
        self.assertEqual(rec["updated"], T0)

    def test_a_note_with_neither_words_nor_a_known_kind_is_refused(self):
        rec = desk.new_record(owner_msg(8, "…"), T0)
        for what, kind in (("", "progress"), ("something", "guess")):
            with self.assertRaises(ValueError):
                desk.note(rec, what, kind)

    def test_the_comment_on_the_item_says_the_kind_and_the_message(self):
        rec = desk.take(desk.new_record(owner_msg(9, "…"), T0), ["DGO-3086"], at=T0)
        row = desk.note(rec, "Plane answered 201", "incident", at=T0)["notes"][-1]
        said = desk.one_comment(rec, row)
        self.assertIn("תקלה", said)
        self.assertIn("9", said)                     # the message it belongs to
        self.assertIn("Plane answered 201", said)

    def test_a_record_with_no_item_says_the_note_is_on_the_messages_alone(self):
        rec = desk.new_record(owner_msg(10, "…"), T0)
        row = desk.note(rec, "measured, nothing filed", at=T0)["notes"][-1]
        self.assertEqual(desk.to_items(rec, row), [])          # nothing to queue against, and nothing invented

    def test_an_item_gets_the_note_queued_without_waiting_on_plane(self):
        rec = desk.take(desk.new_record(owner_msg(11, "…"), T0), ["DGO-3086", "DGO-3581"], at=T0)
        row = desk.note(rec, "queued, not sent", at=T0)["notes"][-1]
        mod = mock.Mock()
        mod.queue.return_value = 5
        with mock.patch.object(desk, "_outbox", return_value=(mod, "/tmp/outbox")):
            said = desk.to_items(rec, row)
        # the verb first, as hooks/tasks keeps a write: a replay runs `tasks <args>` (DGO-3094) — and on the item that
        # holds the request alone: DGO-3581, only touched and not named in the note, gets nothing (DGO-3835)
        self.assertEqual([m.args[2][:2] for m in mod.queue.call_args_list], [["comment", "DGO-3086"]])
        self.assertTrue(all("queued for Plane (5 waiting)" in line for line in said))
        self.assertEqual(row["on"], ["DGO-3086"], "where it went, kept on the note")

    def test_items_kept_as_one_string_are_queued_one_by_one(self):
        # msg 825's record held «DGO-1805,DGO-2118,DGO-1972,DGO-1797» as ONE item: its note was queued on that string,
        # Plane refused it at every replay, and the office's outbox stood behind it
        rec = desk.new_record(owner_msg(13, "…"), T0)
        rec.update(state="working", items=["DGO-1805", "DGO-1805,DGO-2118,DGO-1972,DGO-1797", "DGO-2118"])
        row = desk.note(rec, "one each", at=T0)["notes"][-1]
        mod = mock.Mock()
        mod.queue.return_value = 1
        with mock.patch.object(desk, "_outbox", return_value=(mod, "/tmp/outbox")):
            desk.to_items(rec, row)
        self.assertEqual([m.args[2][1] for m in mod.queue.call_args_list],
                         ["DGO-1805", "DGO-2118", "DGO-1972", "DGO-1797"])

    def test_take_splits_a_list_said_in_one_word(self):
        rec = desk.take(desk.new_record(owner_msg(14, "…"), T0), ["dgo-1805, DGO-2118,DGO-1805", "(DGO-3087).", "main"],
                        at=T0)
        self.assertEqual(rec["items"], ["DGO-1805", "DGO-2118", "DGO-3087"])     # a ref's punctuation and a stray word
        self.assertEqual(desk.refs(["DGO-1805."]), ["DGO-1805"])                 # never reach Plane as a ref

    def test_an_item_that_could_not_be_queued_is_said_so_and_the_note_stays(self):
        rec = desk.take(desk.new_record(owner_msg(12, "…"), T0), ["DGO-3086"], at=T0)
        row = desk.note(rec, "the queue refused it", at=T0)["notes"][-1]
        mod = mock.Mock()
        mod.queue.side_effect = OSError("no such folder")
        with mock.patch.object(desk, "_outbox", return_value=(mod, "/tmp/outbox")):
            said = desk.to_items(rec, row)
        self.assertTrue(said[0].startswith("DGO-3086: NOT queued"))
        self.assertEqual(len(rec["notes"]), 1)                 # the record keeps it either way
        self.assertEqual(row["on"], [], "a comment not queued is on no item: the next note is not held by it")


class OnceWhereItBelongs(unittest.TestCase):
    """DGO-3835 (the owner's msg 6298: «נראה שאתה רק מגיב במלא מקומות אותו דבר ולא באמת מתקדם»). On 2026-12-20 09:47Z
    one session noted the same words on three requests that wait on v0.4.3 — 4658 (held by DGO-3313, touching 3535 and
    3557), 4989 (DGO-3540, touching 3510) and 5069 (DGO-3540, touching 3520) — and to_items posted each on every item:
    seven comments, two of them on DGO-3540 in one minute. Measured from plane-db-hp, the item's first comment."""
    WAIT = ("נמדד 20.12 09:4xZ: השערים של המועמד השביעי ל-v0.4.3 (9925aaaa1) נגמרו באדום ב-09:37Z, אבל לא על קוד. "
            "ב-G72, הבדיקה scripts/test_follow_suite.py עברה 341 מתוך 342 ונחתכה בתקרת הזמן.")

    def requests(self, r):
        for mid, items in ((4658, ["DGO-3313", "DGO-3535", "DGO-3557"]), (4989, ["DGO-3540", "DGO-3510"]),
                           (5069, ["DGO-3540", "DGO-3520"])):
            desk.create(r, desk.take(desk.new_record(owner_msg(mid, "…"), T0), items, at=T0))

    #: the round's own afternoon: its notes' «20.12 09:4xZ» heads are judged against it, never against the day a test
    #: runs (DGO-3829: a head ahead of the desk's clock is refused — on a 19.12 they would be)
    CLOCK = "2026-12-20T12:00:00Z"

    def cli(self, r, *argv, at=None, fail=False, rc=0):
        out, err, mod = io.StringIO(), io.StringIO(), mock.Mock()
        mod.queue.return_value = 1
        if fail:
            mod.queue.side_effect = OSError("No space left on device")
        with mock.patch.dict(os.environ, {"DGO_LANGUAGE": "he"}), mock.patch.object(desk, "_redis", return_value=r), \
                mock.patch.object(desk, "_outbox", return_value=(mod, "/tmp/outbox")), \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(desk, "now", return_value=at or self.CLOCK), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            got = desk.main(["desk"] + list(argv) + ["--chat", str(GROUP)])
        self.assertEqual(got, rc, err.getvalue())
        if rc:
            return err.getvalue(), [m.args[2][1] for m in mod.queue.call_args_list]
        return out.getvalue(), [m.args[2][1] for m in mod.queue.call_args_list if not fail]

    def test_the_measured_round_is_one_comment_per_item_that_holds_a_request(self):
        r = FakeRedis()
        self.requests(r)
        posted = []
        said = {}
        for mid in ("4658", "4989", "5069"):
            said[mid], on = self.cli(r, "note", mid, self.WAIT, "--kind", "research")
            posted += on
        self.assertEqual(posted, ["DGO-3313", "DGO-3540"], "seven comments on 12-20: one per item that holds one now")
        self.assertIn("DGO-3540: not posted — the same words are on it since", said["5069"])
        self.assertIn("(the note of msg 4989); once in 24h", said["5069"])
        # …and the session is told the way to write it once: on the blocker's item
        self.assertIn("the same words are on DGO-3313 too (the note of msg 4658)", said["4989"])
        self.assertIn("--on DGO-n", said["4989"])
        for mid in (4658, 4989, 5069):           # every request keeps the note: `desk show` reads it on each
            self.assertEqual(desk.load(r, GROUP, mid)["notes"][-1]["text"], self.WAIT)
        self.assertEqual(desk.load(r, GROUP, 4658)["notes"][-1]["on"], ["DGO-3313"])
        last = desk.load(r, GROUP, 5069)["notes"][-1]
        self.assertEqual((last["on"], last["already"]), ([], ["DGO-3540"]))
        # the session follows the hint: the same words, on the blocker's item — never refused as «nothing new» (the
        # second reader), and the next request that does the same finds them there
        _, on = self.cli(r, "note", "4989", self.WAIT, "--kind", "research", "--on", "DGO-3520")
        self.assertEqual(on, ["DGO-3520"])
        out, on = self.cli(r, "note", "5069", self.WAIT, "--kind", "research", "--on", "DGO-3520")
        self.assertEqual(on, [], out)
        self.assertIn("DGO-3520: not posted", out)

    def test_a_wait_several_requests_share_is_written_once_on_the_blockers_item(self):
        r = FakeRedis()
        self.requests(r)
        posted = []
        for mid in ("4658", "4989", "5069"):
            posted += self.cli(r, "note", mid, self.WAIT, "--kind", "research", "--on", "DGO-3520")[1]
        self.assertEqual(posted, ["DGO-3520"], "v0.4.3's wait, on v0.4.3's item, once")

    def test_a_touched_item_gets_the_note_only_when_the_note_names_it(self):
        r = FakeRedis()
        self.requests(r)
        _, on = self.cli(r, "note", "4658", "נמדד: DGO-3557 עדיין פתוח, והקו של vps1 מאחורי dgo-stable", "--kind",
                         "research")
        self.assertEqual(on, ["DGO-3313", "DGO-3557"], "the holder, and the touched item the note is about")

    def test_a_note_that_only_restamps_the_last_one_is_neither_kept_nor_posted(self):
        r = FakeRedis()
        self.requests(r)
        _, first = self.cli(r, "note", "4658", "נמדד 20.12 09:4xZ: v0.4.3 עדיין לא תויגה", "--kind", "research")
        out, again = self.cli(r, "note", "4658", "נמדד 20.12 10:5xZ: v0.4.3 עדיין לא תויגה", "--kind", "research")
        self.assertEqual((first, again), (["DGO-3313"], []))
        self.assertIn("nothing new", out)
        self.assertEqual(len(desk.load(r, GROUP, 4658)["notes"]), 1, "a «still waiting» that moved nothing is not kept")
        _, moved = self.cli(r, "note", "4658", "נמדד 20.12 11:0xZ: v0.4.3 תויגה", "--kind", "research")
        self.assertEqual(moved, ["DGO-3313"], "a note that says something new is posted")

    def test_a_note_whose_comment_failed_is_kept_and_posted_when_said_again(self):
        # the second reader: «nothing new» was asked of the words alone, so a note whose queueing failed could never
        # reach its item again
        r = FakeRedis()
        self.requests(r)
        out, _ = self.cli(r, "note", "4658", self.WAIT, "--kind", "research", fail=True)
        self.assertIn("DGO-3313: NOT queued (No space left on device)", out)
        self.assertEqual(desk.load(r, GROUP, 4658)["notes"][-1]["on"], [])
        _, again = self.cli(r, "note", "4658", self.WAIT, "--kind", "research")
        self.assertEqual(again, ["DGO-3313"])
        self.assertEqual(len(desk.load(r, GROUP, 4658)["notes"]), 2)

    def test_a_note_the_relay_kept_without_a_comment_holds_no_item(self):
        rec = desk.take(desk.new_record(owner_msg(4658, "…"), T0), ["DGO-3313"], at=T0)
        desk.note(rec, self.WAIT, "incident", by="relay", at="2026-12-20T09:47:00Z")     # route.py: never to_items
        self.assertEqual(desk.said_on([rec], {"text": self.WAIT, "at": "2026-12-20T09:48:00Z"}), {})
        self.assertIsNone(desk.repeats(rec, self.WAIT), "on no item: said again, it is kept and posted")

    def test_only_stamps_are_set_aside_never_a_version_a_duration_or_a_measure(self):
        self.assertEqual(desk.gist("נמדד 20.12 09:4xZ: נפל ב-09:37Z"), desk.gist("נמדד 20.12 10:1xZ: נפל ב-10:02Z"))
        self.assertEqual(desk.gist("ב-2026-12-20T09:47:38Z, 21:1x–21:3xZ"),
                         desk.gist("ב-2026-12-21T01:00:00Z, 01:0x–01:1xZ"))
        self.assertEqual(desk.gist("ב-2026-12-20 09:47Z"), desk.gist("ב-2026-12-21 10:00Z"))
        for one, other in (("מחכה ל-v0.4.3", "מחכה ל-v0.4.2"), ("נשארו 1.5 GB פנויים", "נשארו 2.5 GB פנויים"),
                           ("341 מתוך 342", "342 מתוך 342"), ("G72 רץ 28:41 מתוך 30:00", "G72 רץ 12:05 מתוך 30:00"),
                           ("נמשך 1:52:03", "נמשך 0:04:10"), ("Python 3.14 10:02Z", "Python 3.12 10:02Z"),
                           ("Python 3.12 10:02Z", "Python 3.11 10:02Z"),
                           # a date is kept: «3.12» may be a version, and the same words on another day are news
                           ("נמדד 20.12 09:4xZ: עדיין", "נמדד 21.12 09:4xZ: עדיין")):
            self.assertNotEqual(desk.gist(one), desk.gist(other), (one, other))
        self.assertIn("16:10", desk.gist("יחס 16:10"))

    def test_no_item_gets_the_same_words_twice_in_a_day_and_a_note_kept_before_counts_on_every_item(self):
        r = FakeRedis()
        old = desk.take(desk.new_record(owner_msg(4989, "…"), T0), ["DGO-3540", "DGO-3510"], at=T0)
        desk.note(old, self.WAIT, "research", at="2026-12-20T09:47:38Z")
        old["notes"][-1].pop("on")                                  # kept before DGO-3835: it went to every item
        desk.create(r, old)
        for mid in (5069, 5070):
            desk.create(r, desk.take(desk.new_record(owner_msg(mid, "…"), T0), ["DGO-3540", "DGO-3520"], at=T0))
        out, on = self.cli(r, "note", "5069", self.WAIT, "--kind", "research", at="2026-12-20T20:00:00Z")
        self.assertEqual(on, [], out)
        self.assertIn("DGO-3540: not posted — the same words are on it since 2026-12-20 09:47 UTC (the note of msg "
                      "4989)", out)
        # a day after the one comment, 14 h after the note that posted nothing: that one never moves the day on
        _, on = self.cli(r, "note", "5070", self.WAIT, "--kind", "research", at="2026-12-21T09:48:00Z")
        self.assertEqual(on, ["DGO-3540"], "a day later the same words are news on it again")
        out, on = self.cli(r, "note", "5069", self.WAIT, "--kind", "research", at="2026-12-21T09:49:00Z")
        self.assertEqual(on, [], "…but not from a request whose own last note already says them")
        self.assertIn("nothing new", out)

    # ── DGO-3829 (the owner's msg 6227): «20.12 01:0xZ» written at 19.12 22:5xZ, Israel time marked Z ──────────────────
    ORPHANS = ("שולחן הקבוצה, 20.12 01:0xZ: עבודה שלא נעשה לה commit, והסשן שכתב אותה כבר לא מחזיק אף דלת "
               "(./dgo agent orphans, DGO-3671).")

    def test_a_note_whose_head_is_ahead_of_the_clock_is_refused_and_kept_nowhere(self):
        r = FakeRedis()
        self.requests(r)
        err, on = self.cli(r, "note", "4658", self.ORPHANS, "--kind", "progress", at="2026-12-19T22:58:00Z", rc=6)
        self.assertEqual(on, [], "nothing queued")
        self.assertIn("«20.12 01:0xZ», 122 minutes after the clock now (19.12 22:58Z by `date -u`)", err)
        self.assertNotIn("notes", desk.load(r, GROUP, 4658), "nothing kept")

    def test_a_note_stamped_from_the_clock_is_kept_and_a_due_time_after_it_too(self):
        r = FakeRedis()
        self.requests(r)
        _, on = self.cli(r, "note", "4658", "נמדד 19.12 22:5xZ (סבב השולחן), על ההבטחה (עד 20.12 18:26Z): הבדיקה "
                         "עברה על כל הפריטים שהשולחן מחזיק", "--kind", "progress", at="2026-12-19T22:58:00Z")
        self.assertEqual(on, ["DGO-3313"])


class KeptLanguage(unittest.TestCase):
    """What the desk keeps from a session is in the DGO's language (DGO-3486): refused by the verb itself, before
    redis or the outbox — a note's replay happens after the session is gone. 18 of 32 notes and 54 of 89 promises of
    the 48 h before 2026-12-16 20:45Z were English."""
    EN = "Reproduced: the session fails without effort; the fix is already committed and the helper started"

    def cli(self, r, lang, *argv):
        out, err, mod = io.StringIO(), io.StringIO(), mock.Mock()
        mod.queue.return_value = 1
        with mock.patch.dict(os.environ, {"DGO_LANGUAGE": lang}), mock.patch.object(desk, "_redis", return_value=r), \
                mock.patch.object(desk, "_outbox", return_value=(mod, "/tmp/outbox")), \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = desk.main(["desk"] + list(argv) + ["--chat", str(GROUP)])
        return rc, err.getvalue(), mod.queue.call_count

    def record(self, r, mid):
        desk.create(r, desk.take(desk.new_record(owner_msg(mid, "…"), T0), ["DGO-3486"], at=T0))

    def test_an_english_note_is_refused_and_neither_kept_nor_queued(self):
        r = FakeRedis()
        self.record(r, 4991)
        rc, err, queued = self.cli(r, "he", "note", "4991", self.EN)
        self.assertEqual((rc, queued), (6, 0), err)
        self.assertIn("Write it again in Hebrew", err)
        self.assertIn("כתוב אותו מחדש בעברית", err)
        self.assertNotIn("notes", desk.load(r, GROUP, 4991))
        rc, err, queued = self.cli(r, "he", "note", "4991", "שוחזר: הסשן נכשל בלי effort, והתיקון כבר ב-commit")
        self.assertEqual((rc, queued), (0, 1), err)

    def test_every_verb_that_keeps_words_holds_the_rule(self):
        r = FakeRedis()
        self.record(r, 4992)
        for argv in (("promise", "4992", self.EN), ("drop", "4992", self.EN), ("reopen", "4992", self.EN),
                     ("keep", "4992", "--proof", self.EN), ("done", "4992", "--proof", self.EN),
                     ("block", "4992", "לאשר את ההתקנה", "--proof", self.EN)):
            rc, err, _ = self.cli(r, "he", *argv)
            self.assertEqual(rc, 6, argv)
        self.assertEqual(desk.load(r, GROUP, 4992)["state"], "working", "nothing moved")
        # each text on its own: a long Hebrew reason never carries an English proof in (the second reader)
        rc, err, _ = self.cli(r, "he", "block", "4992", "לאשר את ההתקנה בטלפון שלו, להיכנס עם הקוד שנשלח אליו ולחכות "
                                                       "שהמסך יציג את הרשימה המלאה", "--proof", self.EN)
        self.assertEqual(rc, 6, err)

    def test_a_reopen_with_no_words_keeps_its_reason_in_the_dgos_language(self):
        r = FakeRedis()
        self.record(r, 4995)
        self.assertEqual(self.cli(r, "he", "reopen", "4995")[0], 0)
        self.assertEqual(desk.load(r, GROUP, 4995)["history"][-1]["note"], "הבעלים אומר שזה לא עובד")

    def test_a_link_with_a_few_words_is_a_proof_not_a_text(self):
        r = FakeRedis()
        desk.create(r, desk.promise(desk.take(desk.new_record(owner_msg(4993, "…"), T0), ["DGO-3486"], at=T0),
                                    "צילום המסך יגיע לכאן", at=T0))
        rc, err, _ = self.cli(r, "he", "keep", "4993", "--proof",
                              "https://console.bina-solutions.digital-office.co.il/#/m/bina-claude — seen at 375×812")
        self.assertEqual(rc, 0, err)

    def test_the_same_rule_holds_an_english_dgo(self):
        r = FakeRedis()
        self.record(r, 4994)
        self.assertEqual(self.cli(r, "en", "note", "4994", self.EN)[0], 0)
        self.assertEqual(self.cli(r, "en", "note", "4994", "שוחזר: הסשן נכשל בלי מאמץ, והתיקון כבר נשמר והעוזר הופעל")[0], 6)


class Words(unittest.TestCase):
    def test_a_long_request_is_kept_whole_up_to_telegrams_own_limit(self):
        # DGO-3354: msg 4728 reached the desk cut mid-word at 1200 characters; a message is at most 4096
        long = "מילה " * 600                                      # 3000 characters
        self.assertEqual(desk.new_record(owner_msg(9, long), T0)["text"], long.strip())
        self.assertEqual(len(desk.new_record(owner_msg(10, "א" * 5000), T0)["text"]), 4096)


class Ledger(unittest.TestCase):
    def test_a_message_is_received_then_taken(self):
        rec = desk.new_record(owner_msg(160, "זה לא עובד לא פותח לי שום דפדפן", reply_to=159), T0)
        self.assertEqual(rec["state"], "received")
        self.assertEqual(rec["reply_to"], 159)
        desk.take(rec, ["dgo-1336"])
        self.assertEqual((rec["state"], rec["items"]), ("working", ["DGO-1336"]))
        self.assertEqual(desk.MARKS[rec["state"]], "👨‍💻")

    def test_done_needs_proof_he_can_see(self):
        rec = desk.take(desk.new_record(owner_msg(122, "מה קורה עם האפלקציה"), T0), ["DGO-1338"])
        for not_proof in ("", "נכנס לקוד", "pushed c6ed3b05, live in the next build"):
            with self.assertRaises(ValueError):
                desk.done(rec, not_proof)
        desk.done(rec, "https://console.staging.digital-office.co.il/ — the phone shot of the app")
        self.assertEqual(desk.MARKS[rec["state"]], "💯")
        rec2 = desk.take(desk.new_record(owner_msg(123, "…"), T0), ["DGO-1338"])
        desk.done(rec2, "ci-artifacts/dgo1338-phone.png")
        self.assertEqual(rec2["state"], "done")

    def test_a_question_is_dropped_not_swept_forever(self):
        rec = desk.new_record(owner_msg(187, "מי אנחנו ?"), T0)
        with self.assertRaises(ValueError):
            desk.drop(rec, "")
        desk.drop(rec, "a question, answered in msg 188", at=T0)
        self.assertEqual((rec["state"], desk.MARKS[rec["state"]]), ("dropped", "💯"))
        self.assertEqual(desk.open_requests([rec], desk.parse_at(T0) + 86400), [])
        taken = desk.take(desk.new_record(owner_msg(191, "…"), T0), ["DGO-1351"])
        with self.assertRaises(ValueError):
            desk.drop(taken, "a request with an item ends in done")

    def test_a_message_that_never_reached_its_model_is_failed_not_finished(self):
        """msg 4661 (2026-12-13): the door refused «@opus» (HTTP 409) and the desk marked it 💯, the mark of a request
        finished. A failure is 💔 (msg 4665, DGO-3316): it ends, out of every sweep, and is never read as done."""
        rec = desk.new_record(owner_msg(4661, "@opus ועכשו ? תברר ותדווח"), T0)
        with self.assertRaises(ValueError):
            desk.fail(rec, "")
        desk.fail(rec, "«@claude/claude-opus-5-5» did not reach its provider (HTTP 409) (msg 4662)", at=T0)
        self.assertEqual((rec["state"], desk.MARKS[rec["state"]]), ("failed", "💔"))
        self.assertNotIn("💔", [desk.MARKS[s] for s in desk.STATES if s != "failed"])     # its own mark, no other's
        self.assertEqual((rec["history"][-1]["by"], rec["history"][-1]["note"][:12]), ("route", "«@claude/cla"))
        self.assertEqual(desk.open_requests([rec], desk.parse_at(T0) + 86400), [])
        with self.assertRaises(ValueError):
            desk.take(rec, ["DGO-3316"])                                   # reopened first, like any finished one
        r = FakeRedis()
        desk.create(r, rec)
        self.assertEqual(desk.prune(r, desk.parse_at(T0) + 3 * 86400), 0)  # kept to be read back…
        self.assertEqual(desk.prune(r, desk.parse_at(T0) + 15 * 86400), 1)  # …and leaves after two weeks, as done does

    def test_done_before_take_is_refused(self):
        rec = desk.new_record(owner_msg(10, "…"), T0)
        with self.assertRaises(ValueError):
            desk.done(rec, "https://example.org/proof")

    def test_a_promise_comes_due(self):
        rec = desk.new_record(owner_msg(15, "תטפל בזה גם תעדכן כשהכל מושלם פה"), T0)
        desk.promise(rec, "צילום הוכחה מהמסך האמיתי יגיע כאן", hours=2, at=T0)
        t = desk.parse_at(T0)
        self.assertEqual(desk.overdue(rec, t + 3600), [])
        self.assertEqual(len(desk.overdue(rec, t + 3 * 3600)), 1)

    def test_the_sweep_puts_unanswered_first_and_skips_closed(self):
        t = desk.parse_at(T0) + 4 * 3600
        answered = desk.answered(desk.take(desk.new_record(owner_msg(138, "מחקר אבטחה"), T0), ["DGO-1344"], at=T0), 140)
        silent = desk.new_record(owner_msg(141, "מה קרה לכל התפעול של הקבוצה"), "2026-11-04T11:40:00Z")
        closed = desk.move(desk.new_record(owner_msg(128, "hello@"), T0), "closed", "test")
        fresh = desk.new_record(owner_msg(150, "ויאללה קדימה"), "2026-11-04T15:20:00Z")
        got = desk.open_requests([answered, silent, closed, fresh], t, stale_s=1800)
        self.assertEqual([r["message_id"] for r in got], [141, 138])      # fresh is not stale; closed is closed
        text = desk.sweep_text(got, t)
        self.assertIn("a reply is not progress", text)
        # the capacity wait is gone (the owner, 2026-11-27, DGO-2620: «תוריד את הכלל»): it turned every request into
        # «waiting for capacity»; a promise that only moves a request out of the list is said not to be progress
        self.assertNotIn("at most two workers", text)
        self.assertIn("a promise is not progress", text)
        self.assertIn("NOT ANSWERED", text.splitlines()[1])

    def test_a_new_promise_supersedes_the_open_one(self):
        rec = desk.take(desk.new_record(owner_msg(748, "…"), T0), ["DGO-1765"], at=T0)
        desk.promise(rec, "measure Google and DuckDuckGo again with a screenshot, here", hours=3, at=T0)
        desk.promise(rec, "DDG measured; Google next", hours=24, at="2026-11-04T13:00:00Z")
        t = desk.parse_at(T0) + 5 * 3600
        self.assertEqual(desk.overdue(rec, t), [])                       # the 3-hour one no longer sweeps
        self.assertEqual(desk.open_requests([rec], t), [])               # the 24-hour one carries it
        self.assertFalse(rec["promises"][0]["kept"])                     # superseded, not claimed kept
        self.assertTrue(rec["promises"][0]["superseded"])

    def test_a_promise_records_who_made_it_when_told(self):
        # DGO-2685: a lane's own promise must not re-arm what it parks; first, the desk keeps who said it
        rec = desk.take(desk.new_record(owner_msg(825, "…"), T0), ["DGO-2118"], at=T0)
        desk.promise(rec, "the next step, with its link", hours=4, at=T0)
        desk.promise(rec, "worker measured it", hours=4, at=T0, by=" lane-2 ")
        self.assertNotIn("by", rec["promises"][0])                       # not told: nothing claimed
        self.assertEqual(rec["promises"][1]["by"], "lane-2")

    def test_a_kept_promise_is_not_swept(self):
        rec = desk.take(desk.new_record(owner_msg(15, "…"), T0), ["DGO-1321"])
        desk.promise(rec, "proof shot", hours=1, at=T0)
        desk.done(rec, "ci-artifacts/dgo1321-phone.png, posted as a reply to his message")
        self.assertEqual(desk.open_requests([rec], desk.parse_at(T0) + 86400), [])


class OnlyAnAnswer(unittest.TestCase):
    """DGO-3095's desk finding: a «done» whose proof is only a message of the chat is an answer, not the thing working."""

    def test_a_link_back_into_the_chat_is_only_an_answer(self):
        self.assertTrue(desk.only_an_answer("https://t.me/c/1234567890/2910"))
        self.assertTrue(desk.only_an_answer("msg 3276 — https://t.me/c/1234567890/2779 + https://t.me/c/1234567890/2780"))

    def test_the_thing_itself_is_a_proof(self):
        self.assertFalse(desk.only_an_answer("https://www.digital-office.co.il/vision — live"))
        self.assertFalse(desk.only_an_answer("https://t.me/c/1234567890/2910 + ci-artifacts/desk/3196/emulator.png"))
        self.assertFalse(desk.only_an_answer("committed"))                   # no link at all is done()'s own refusal


class DoneIsClosed(unittest.TestCase):
    """DGO-3094's table (12-04 → 12-09): 72 of 106 «done» pointed at open items, and «kept» was written on every promise
    by `done` itself (206 of 338). DGO-3116: done only when every item it carries is closed — said first (non-negotiable
    8), refused once the callers close the item."""

    def plane(self, groups):
        def read(ref):
            g = groups[ref]
            if isinstance(g, Exception):
                raise g
            return {"id": "x", "state": {"name": g.title(), "group": g}}
        return read

    def test_a_done_on_an_open_item_is_said_and_kept_on_the_record(self):
        rec = desk.take(desk.new_record(owner_msg(3790, "…"), T0), ["DGO-3116", "DGO-3113"], at=T0)
        desk.done(rec, "https://console.staging.digital-office.co.il/ — the hour's line, his phone")
        said = desk.open_items(rec, self.plane({"DGO-3116": "started", "DGO-3113": "completed"}))
        self.assertEqual(rec["open_items"], {"DGO-3116": "started"})
        self.assertIn("still open in Plane — DGO-3116 (started)", said)
        self.assertIn("./dgo project-pln tasks done <DGO-n>", said)
        self.assertEqual(rec["state"], "done", "said, not refused yet (warn first)")

    def test_every_item_closed_says_nothing(self):
        rec = desk.take(desk.new_record(owner_msg(3791, "…"), T0), ["DGO-3113", "DGO-3087"], at=T0)
        rec["open_items"] = {"DGO-3113": "started"}                       # an earlier done that left it open
        self.assertEqual(desk.open_items(rec, self.plane({"DGO-3113": "completed", "DGO-3087": "cancelled"})), "")
        self.assertNotIn("open_items", rec)

    def test_no_such_item_and_no_answer_are_said_as_they_are_never_as_closed(self):
        rec = desk.take(desk.new_record(owner_msg(3792, "…"), T0), ["DGO-3581", "DGO-3116"], at=T0)
        del rec["holder"]                  # taken before the holder existed: every item it carries is read (DGO-3363)
        gone = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        said = desk.open_items(rec, self.plane({"DGO-3581": gone, "DGO-3116": TimeoutError("timed out")}))
        self.assertEqual(rec["open_items"], {"DGO-3581": "missing", "DGO-3116": ""})
        self.assertIn("DGO-3581 (no such item), DGO-3116 (Plane did not say)", said)

    def test_done_ends_the_promises_it_does_not_keep_them(self):
        rec = desk.take(desk.new_record(owner_msg(15, "…"), T0), ["DGO-1321"], at=T0)
        desk.promise(rec, "proof shot", hours=1, at=T0)
        desk.done(rec, "ci-artifacts/dgo1321-phone.png", at="2026-11-04T12:00:00Z")
        (p,) = rec["promises"]
        self.assertFalse(p["kept"])
        self.assertEqual(p["ended"], "2026-11-04T12:00:00Z")
        desk.move(rec, "working", "answerer", "he says it does not work")       # reopen: nothing old nags
        self.assertEqual(desk.overdue(rec, desk.parse_at(T0) + 86400), [])
        self.assertEqual(desk.carried(rec, desk.parse_at(T0)), [])

    def test_a_promise_is_kept_only_on_its_own_proof(self):
        rec = desk.take(desk.new_record(owner_msg(16, "…"), T0), ["DGO-1321"], at=T0)
        with self.assertRaises(ValueError):
            desk.keep(rec, "https://example.org/x")                         # nothing promised
        desk.promise(rec, "the phone shot, here", hours=2, at=T0)
        desk.promise(rec, "the phone shot after the rebuild", hours=4, at="2026-11-04T12:00:00Z")
        with self.assertRaises(ValueError):
            desk.keep(rec, "sent it")                                       # no proof he can see
        desk.keep(rec, "ci-artifacts/dgo1321-phone.png", at="2026-11-04T13:00:00Z")
        first, last = rec["promises"]
        self.assertFalse(first["kept"], "superseded, never kept by the newer one's proof")
        self.assertEqual((last["kept"], last["proof"], last["kept_at"]),
                         (True, "ci-artifacts/dgo1321-phone.png", "2026-11-04T13:00:00Z"))
        self.assertEqual(desk.overdue(rec, desk.parse_at(T0) + 86400), [])

    def test_the_item_route_gives_the_state_by_its_id_and_the_projects_states_name_it(self):
        # measured on the HP 12-09: /work-items/DGO-3116/ → {"state": "<id>", "project": "<id>"}, no object
        calls = []

        class Plane:
            def call(self, path, body=None, timeout=20):
                calls.append(path)
                if path.startswith("/projects/"):
                    return {"results": [{"id": "s1", "name": "בתהליך", "group": "started"},
                                        {"id": "s2", "name": "בוצע", "group": "completed"}]}
                return {"id": "i", "project": "p1", "state": {"/work-items/DGO-3116/": "s1"}.get(path, "s2")}
        with mock.patch.object(desk, "_PLANE", [Plane()]), mock.patch.object(desk, "_STATES", {}):
            got = desk.item_groups(["DGO-3116", "DGO-3119", "DGO-3113"])
        self.assertEqual(got, {"DGO-3116": "started", "DGO-3119": "completed", "DGO-3113": "completed"})
        self.assertEqual(sum(c.startswith("/projects/") for c in calls), 1, "the states once per project")

    def run_cli(self, r, *argv, group="started"):
        out, err = io.StringIO(), io.StringIO()
        plane = (mock.patch.object(desk, "_plane_item", side_effect=TimeoutError("timed out")) if group is None else
                 mock.patch.object(desk, "_plane_item", return_value={"id": "x", "state": {"group": group}}))
        with mock.patch.object(desk, "_redis", return_value=r), plane, \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = desk.main(["desk"] + list(argv) + ["--chat", str(GROUP)])
        return rc, out.getvalue(), err.getvalue()

    def test_the_cli_refuses_a_done_while_plane_names_its_item_open(self):
        # DGO-3116's second stage (2026-12-13): the warning left 228 of 524 «done» on open items — now refused
        r = FakeRedis()
        desk.create(r, desk.take(desk.new_record(owner_msg(3793, "…"), T0), ["DGO-3116"], at=T0))
        rc, out, err = self.run_cli(r, "done", "3793", "--proof", "https://console.staging.digital-office.co.il/x")
        self.assertEqual(rc, 2, out)
        self.assertIn("still open in Plane — DGO-3116 (started)", err)
        self.assertNotEqual(desk.load(r, GROUP, 3793)["state"], "done", "the request stays where it was")
        rc, out, err = self.run_cli(r, "done", "3793", "--proof", "https://console.staging.digital-office.co.il/x",
                                    group="completed")
        self.assertEqual((rc, desk.load(r, GROUP, 3793)["state"]), (0, "done"), err)

    def test_a_done_says_which_session_and_lane_made_it(self):
        # DGO-3837: every «done» read «answerer», so what the lanes close by themselves could not be counted
        r = FakeRedis()
        r.h["dgo:desk:lanes"] = {"lane-3": "not json", "lane-1": json.dumps({"session": "local_46e6efd7-6622", "key": "x"}),
                                 "lane-2": json.dumps({"session": "local_b41d3af3-47f6"})}
        for msg, sid, want in ((3801, "46e6efd7-6622", ("46e6efd7-6622", "lane-1")),
                               (3802, "695a338d-5212", ("695a338d-5212", None)), (3803, "", (None, None))):
            desk.create(r, desk.take(desk.new_record(owner_msg(msg, "…"), T0), ["DGO-3116"], at=T0))
            with mock.patch.dict(os.environ, {"DESK_SESSION": sid}):
                rc, out, err = self.run_cli(r, "done", str(msg), "--proof", "https://x.example/y", group="completed")
            self.assertEqual(rc, 0, err)
            hist = desk.load(r, GROUP, msg)["history"]
            self.assertEqual((hist[-1].get("session"), hist[-1].get("lane")), want)
            self.assertEqual((hist[-1]["state"], hist[-1]["by"]), ("done", "answerer"), "the relay reads `by`")
            self.assertNotIn("session", hist[0], "only the row this verb made")
        desk.create(r, desk.take(desk.new_record(owner_msg(3804, "…"), T0), ["DGO-3116"], at=T0))
        with mock.patch.dict(os.environ, {"DESK_SESSION": "b41d3af3-47f6"}):
            rc, out, err = self.run_cli(r, "block", "3804", "the owner enters a key", "--proof", "https://x.example/y")
        self.assertEqual((rc, desk.load(r, GROUP, 3804)["history"][-1].get("lane")), (0, "lane-2"), err)

    def test_an_item_plane_says_does_not_exist_never_locks_the_request(self):
        # the second reader: a typo'd or deleted item (404 «missing») refused for good — no verb removes an item
        import urllib.error
        r = FakeRedis()
        desk.create(r, desk.take(desk.new_record(owner_msg(3796, "…"), T0), ["DGO-31166"], at=T0))
        gone = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "_redis", return_value=r), mock.patch.object(desk, "_plane_item", side_effect=gone), \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = desk.main(["desk", "done", "3796", "--proof", "https://console.staging.digital-office.co.il/x",
                            "--chat", str(GROUP)])
        self.assertEqual(rc, 0, err.getvalue())
        self.assertIn("DGO-31166 (no such item)", err.getvalue())

    def test_the_refusal_reads_plane_once_per_item_and_says_it_once(self):
        r = FakeRedis()
        rec = desk.take(desk.new_record(owner_msg(3797, "…"), T0), ["DGO-3116", "DGO-3113"], at=T0)
        del rec["holder"]                  # taken before the holder existed: every item it carries is read (DGO-3363)
        desk.create(r, rec)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "_redis", return_value=r), \
                mock.patch.object(desk, "_plane_item", return_value={"id": "x", "state": {"group": "started"}}) as read, \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = desk.main(["desk", "done", "3797", "--proof", "https://console.staging.digital-office.co.il/x",
                            "--chat", str(GROUP)])
        self.assertEqual((rc, read.call_count), (2, 2), err.getvalue())
        self.assertEqual(err.getvalue().count("desk done:"), 1, err.getvalue())

    # ── one holder (DGO-3363): 10 of 50 open requests carried more than one item, and done waited for every one ──
    def cli_on(self, r, groups, *argv):
        """desk.main with Plane answering each item from `groups` → (rc, the items Plane was asked for, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "_redis", return_value=r), \
                mock.patch.object(desk, "_plane_item", side_effect=self.plane(groups)) as read, \
                mock.patch.object(desk, "_mark", return_value="marked"), \
                mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
            rc = desk.main(["desk"] + list(argv) + ["--chat", str(GROUP)])
        return rc, [c.args[0] for c in read.call_args_list], err.getvalue()

    def test_the_first_item_a_take_names_holds_it_and_a_later_take_moves_it(self):
        # msg 2597's shape: taken under DGO-2753, then under its own item DGO-3362
        rec = desk.take(desk.new_record(owner_msg(2597, "…"), T0), ["DGO-2753"], at=T0)
        self.assertEqual((rec["holder"], desk.holders(rec)), ("DGO-2753", ["DGO-2753"]))
        n = len(rec["history"])
        desk.take(rec, ["dgo-3362"], at=T0)
        self.assertEqual((rec["holder"], rec["items"]), ("DGO-3362", ["DGO-2753", "DGO-3362"]))
        self.assertEqual(desk.holders(rec), ["DGO-3362"])
        self.assertEqual([(m["from"], m["to"]) for m in rec["holder_moves"]], [("DGO-2753", "DGO-3362")], "counted")
        self.assertEqual(len(rec["history"]), n, "never a «working» entry the reports would count as a take")
        desk.take(rec, ["DGO-3362", "DGO-2753"], at=T0)
        self.assertEqual((rec["holder"], len(rec["holder_moves"])), ("DGO-3362", 1), "the same holder moves nothing")

    def test_a_record_taken_before_the_holder_is_held_by_every_item(self):
        rec = desk.take(desk.new_record(owner_msg(4665, "…"), T0), ["DGO-3316", "DGO-3317"], at=T0)
        del rec["holder"]
        self.assertEqual(desk.holders(rec), ["DGO-3316", "DGO-3317"])
        rec["holder"] = "DGO-9999"                     # a holder that is not one of its items is no holder
        self.assertEqual(desk.holders(rec), ["DGO-3316", "DGO-3317"])

    def test_done_waits_for_the_holder_alone_never_for_an_item_it_touched(self):
        # msg 4665's shape: its own item closed, the two it touched still started
        r = FakeRedis()
        desk.create(r, desk.take(desk.new_record(owner_msg(4665, "…"), T0), ["DGO-3316", "DGO-3317", "DGO-3314"],
                                 at=T0))
        rc, read, err = self.cli_on(r, {"DGO-3316": "completed", "DGO-3317": "started", "DGO-3314": "started"},
                                    "done", "4665", "--proof", "https://console.staging.digital-office.co.il/x")
        self.assertEqual((rc, read), (0, ["DGO-3316"]), err)
        self.assertEqual(desk.load(r, GROUP, 4665)["state"], "done")

    def test_done_is_refused_while_the_holder_is_open_whatever_it_touched(self):
        r = FakeRedis()
        rec = desk.take(desk.new_record(owner_msg(2597, "…"), T0), ["DGO-2753"], at=T0)
        desk.create(r, desk.take(rec, ["DGO-3362"], at=T0))
        rc, read, err = self.cli_on(r, {"DGO-2753": "completed", "DGO-3362": "backlog"},
                                    "done", "2597", "--proof", "https://console.staging.digital-office.co.il/x")
        self.assertEqual((rc, read), (2, ["DGO-3362"]), err)
        self.assertIn("still open in Plane — DGO-3362 (backlog)", err)
        self.assertNotIn("DGO-2753", err)
        self.assertEqual(desk.load(r, GROUP, 2597)["state"], "working")

    def test_a_record_taken_before_the_holder_is_still_refused_on_any_open_item(self):
        r = FakeRedis()
        rec = desk.take(desk.new_record(owner_msg(4666, "…"), T0), ["DGO-3316", "DGO-3317"], at=T0)
        del rec["holder"]
        desk.create(r, rec)
        rc, read, err = self.cli_on(r, {"DGO-3316": "completed", "DGO-3317": "started"},
                                    "done", "4666", "--proof", "https://console.staging.digital-office.co.il/x")
        self.assertEqual((rc, read), (2, ["DGO-3316", "DGO-3317"]), err)
        self.assertIn("DGO-3317 (started)", err)

    def test_a_holder_plane_cannot_name_never_hands_the_check_to_an_item_it_touched(self):
        # the second reader: «missing» (no such item) and «» (Plane did not answer) are not refused, as for one item
        import urllib.error
        gone = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        for n, said in ((3798, gone), (3799, TimeoutError("timed out"))):
            r = FakeRedis()
            desk.create(r, desk.take(desk.new_record(owner_msg(n, "…"), T0), ["DGO-31166", "DGO-3317"], at=T0))
            rc, read, err = self.cli_on(r, {"DGO-31166": said, "DGO-3317": "started"},
                                        "done", str(n), "--proof", "https://console.staging.digital-office.co.il/x")
            self.assertEqual((rc, read), (0, ["DGO-31166"]), err)
            self.assertNotIn("DGO-3317", err)

    def test_drop_names_the_item_that_holds_it(self):
        rec = desk.take(desk.new_record(owner_msg(4714, "…"), T0), ["DGO-3351", "DGO-3322"], at=T0)
        with self.assertRaises(ValueError) as e:
            desk.drop(rec, "answered")
        self.assertIn("carried under DGO-3351 —", str(e.exception))

    def test_the_cli_closes_when_plane_does_not_answer_and_says_so(self):
        # an outage of Plane never holds the desk: the item is «not said», the done goes through with the warning
        r = FakeRedis()
        desk.create(r, desk.take(desk.new_record(owner_msg(3795, "…"), T0), ["DGO-3116"], at=T0))
        rc, out, err = self.run_cli(r, "done", "3795", "--proof", "https://console.staging.digital-office.co.il/x",
                                    group=None)
        self.assertEqual(rc, 0, err)
        self.assertIn("msg 3795 → done", out)
        self.assertIn("DGO-3116 (Plane did not say)", err)

    def test_the_cli_keeps_a_promise_on_its_proof(self):
        r = FakeRedis()
        rec = desk.take(desk.new_record(owner_msg(3794, "…"), T0), ["DGO-3116"], at=T0)
        desk.create(r, desk.promise(rec, "the phone shot, here", hours=2, at=T0))
        self.assertEqual(self.run_cli(r, "keep", "3794", "--proof", "said")[0], 2)
        rc, out, _ = self.run_cli(r, "keep", "3794", "--proof", "ci-artifacts/desk/3794/phone.png")
        self.assertEqual((rc, out.strip()), (0, "msg 3794: promise kept, on ci-artifacts/desk/3794/phone.png"))
        self.assertTrue(desk.load(r, GROUP, 3794)["promises"][0]["kept"])


class AnAnsweredQuestionUnderABigItem(unittest.TestCase):
    """DGO-3357, msg 4572 («היי דיפסיק מה עם הלשכה של דנה ?», 2026-12-12): a question taken under DGO-2366 (all of
    EXW's move) and answered, measured, in msg 4727 still led every sweep 32 hours later. drop refused any request with
    an item, done refused while DGO-2366 is open (DGO-3116), and the refusal's advice — an item of its own — could not
    work: take only adds items. It ends now on its answer, the item left as it is; done is as strong as it was."""

    run_cli = DoneIsClosed.run_cli
    WHY = "שאלה, נענתה ונמדדה בהודעה 4727"      # in the DGO's language: the desk refuses an English reason (DGO-3486)

    def record(self):
        rec = desk.take(desk.new_record(owner_msg(4572, "היי דיפסיק מה עם הלשכה של דנה ?"), T0), ["DGO-2366"], at=T0)
        for a in (4573, 4574, 4727):
            desk.answered(rec, a)
        return rec

    def test_it_ends_on_one_of_its_answers_and_its_item_stays(self):
        rec = self.record()
        with self.assertRaises(ValueError) as refused:
            desk.drop(rec, self.WHY)
        said = str(refused.exception)
        self.assertIn('`./dgo telegram desk drop 4572 "<why>" --answer <M>`', said)
        self.assertIn("its answers: 4573, 4574, 4727", said)
        self.assertNotIn("item of its own", said)
        for not_its in ("4575", "9999", "msg 4727", " ", "²"):
            with self.assertRaises(ValueError, msg=not_its):
                desk.drop(rec, self.WHY, answer=not_its)
        self.assertEqual((rec["state"], len(rec["history"])), ("working", 2), "a refusal moves nothing")
        desk.drop(rec, self.WHY, answer="4727", at=T0)
        self.assertEqual((rec["state"], desk.MARKS[rec["state"]]), ("dropped", "💯"))
        self.assertEqual(rec["items"], ["DGO-2366"], "the item is the work: never removed, never closed")
        self.assertEqual((rec["history"][-1]["answer"], rec["history"][-1]["note"]), (4727, self.WHY))
        self.assertEqual(desk.open_requests([rec], desk.parse_at(T0) + 32 * 3600), [])

    def test_an_answer_not_recorded_on_it_never_ends_it(self):
        # 4618 «מה יצא ?» as it would be before any answer: --answer names nothing it has, and the refusal says the two
        # ways an answer gets recorded; a message with no item is told only that, never the items' route
        rec = desk.take(desk.new_record(owner_msg(4618, "מה יצא ?"), T0), ["DGO-2366"], at=T0)
        with self.assertRaises(ValueError) as refused:
            desk.drop(rec, "answered", answer="4619")
        self.assertIn("none is recorded yet: record the bot's message that answered it, `./dgo telegram desk answer "
                      "4618 <M>`, or answer it, `./dgo telegram say-group --for 4618 \"<text>\"`", str(refused.exception))
        self.assertEqual(rec["state"], "working")
        bare = desk.new_record(owner_msg(187, "מי אנחנו ?"), T0)
        with self.assertRaises(ValueError) as refused:
            desk.drop(bare, "answered", answer=" 188 ")
        self.assertIn("--answer «188» is not one of msg 187's answers", str(refused.exception))
        self.assertNotIn("items stay open", str(refused.exception))

    def test_done_still_refuses_it_and_hands_no_ready_way_around(self):
        # the second reader: nearly every request taken has the bot's reply as an answer, so done's refusal names the
        # verb a question ends with, never the ready `--answer` command — that one is drop's own refusal's to say
        r = FakeRedis()
        desk.create(r, self.record())
        rc, out, err = self.run_cli(r, "done", "4572", "--proof", "https://console.staging.digital-office.co.il/x")
        self.assertEqual(rc, 2, out)                                    # DGO-3116's guard, as it was
        self.assertIn("still open in Plane — DGO-2366 (started)", err)
        self.assertIn("is not done but dropped, on the answer it got (`./dgo telegram desk drop`, DESK.md)", err)
        self.assertNotIn("--answer", err)
        self.assertNotIn("item of its own", err)
        self.assertEqual(desk.load(r, GROUP, 4572)["state"], "working")

    def test_the_cli_ends_it_on_the_answer_the_relay_recorded(self):
        # the flag after the words (as DESK.md writes it) and before them (main's comment): one call either way
        for order in ((self.WHY, "--answer", "4727"), ("--answer", "4727", *self.WHY.split())):
            r = FakeRedis()
            desk.create(r, desk.take(desk.new_record(owner_msg(4572, "היי דיפסיק מה עם הלשכה של דנה ?"), T0),
                                     ["DGO-2366"], at=T0))
            for a in (4573, 4574, 4727):
                desk.add_answer(r, GROUP, 4572, a)                      # as the relay records a reply
            rc, out, err = self.run_cli(r, "drop", "4572", self.WHY)
            self.assertEqual(rc, 2, out)
            self.assertIn('`./dgo telegram desk drop 4572 "<why>" --answer <M>`', err)
            rc, out, err = self.run_cli(r, "drop", "4572", self.WHY, "--answer", "4728")
            self.assertEqual(rc, 2, out)
            self.assertIn("--answer «4728» is not one of msg 4572's answers (its answers: 4573, 4574, 4727)", err)
            rc, out, err = self.run_cli(r, "drop", "4572", *order)
            self.assertEqual(rc, 0, err)
            self.assertIn("msg 4572 → dropped", out)
            back = desk.load(r, GROUP, 4572)
            self.assertEqual((back["state"], back["items"], back["history"][-1]["answer"],
                              back["history"][-1]["note"]), ("dropped", ["DGO-2366"], 4727, self.WHY), order)


class Carried(unittest.TestCase):
    def test_a_promise_in_force_holds_a_request_out_of_the_sweep_until_it_is_due(self):
        rec = desk.take(desk.new_record(owner_msg(176, "תברר לעומק…"), T0), ["DGO-1349"], at=T0)
        desk.promise(rec, "carried by the herd session (DGO-1353): the tiles through vps1", hours=24, at=T0)
        t = desk.parse_at(T0)
        self.assertEqual(desk.open_requests([rec], t + 3 * 3600), [])          # someone is on it
        self.assertEqual(len(desk.open_requests([rec], t + 25 * 3600)), 1)     # due: back in front of the answerer


class GoneOrCarriedByALane(unittest.TestCase):
    """DGO-3534, measured on the HP 2026-12-16 ~18:00Z: msg 4663 headed every DESK SWEEP on an overdue promise while
    lane-2 carried its item DGO-3313 through msg 4658 (the lane's brief named 4663); and a promise whose maker session
    is gone could be retired only by writing a new one — the move the sweep's own text forbids."""

    T = desk.parse_at("2026-12-16T18:00:00Z")
    GONE = "local_c54675c9"

    def item(self, by="worker local_c54675c9"):
        """lane-2's request (4658) and its sibling (4663) on DGO-3313, the sibling owing a promise long overdue."""
        lane = desk.take(desk.new_record(owner_msg(4658, "EXW באנגלית"), "2026-12-13T11:21:57Z"), ["DGO-3313"],
                         at="2026-12-13T11:22:53Z")
        rec = desk.take(desk.new_record(owner_msg(4663, "Indox לא רלוונטי בכלל ל exw"), "2026-12-13T11:45:52Z"),
                        ["DGO-3314"], at="2026-12-13T11:46:00Z")
        desk.take(rec, ["DGO-3313"], at="2026-12-16T17:54:34Z")         # its holder moved to lane-2's item
        desk.promise(rec, "worker local_c54675c9 carries DGO-3313: app by app to 0 Hebrew on EXW", hours=8,
                     at="2026-12-14T04:37:22Z", by=by)
        return lane, rec

    def test_a_request_a_lane_carries_through_its_item_is_not_handed_over_overdue_or_not(self):
        lane, rec = self.item()
        other = desk.take(desk.new_record(owner_msg(4700, "…"), "2026-12-13T12:00:00Z"), ["DGO-3352"],
                          at="2026-12-13T12:00:00Z")
        self.assertEqual([r["message_id"] for r in desk.open_requests([lane, rec, other], self.T)], [4658, 4663, 4700])
        self.assertIn("promise overdue", desk.one_line(rec, self.T), "the measured line")
        held = {"%s:4658" % GROUP}                                       # lanes.Lanes.keys_held, from dgo:desk:lanes
        self.assertEqual([r["message_id"] for r in desk.open_requests([lane, rec, other], self.T, held=held)], [4700],
                         "4658 is the lane's, and 4663 is in its brief: neither is handed over, overdue or not")
        self.assertEqual(desk.by_lanes([lane, rec, other], held), {"%s:4658" % GROUP, "%s:4663" % GROUP})
        self.assertEqual(len(desk.open_requests([lane, rec, other], self.T, held={"%s:4700" % GROUP})), 2,
                         "a lane on another item carries nothing of DGO-3313")
        desk.block(rec, "his approval on the release page", "https://console.example/release",
                   at="2026-12-16T17:00:00Z")
        with mock.patch.object(desk.time, "time", return_value=self.T):   # a block holds for a week (BLOCK_S): of this day's
            self.assertEqual(desk.by_lanes([lane, rec, other], held), {"%s:4658" % GROUP},
                             "his step is no lane's sibling (lanes.siblings), as in the lane's brief")

    def test_a_promise_whose_maker_session_is_gone_ends_with_its_reason_and_comes_back_once(self):
        _, rec = self.item()
        self.assertEqual(desk.makers(rec), {self.GONE})
        import copy
        before = copy.deepcopy(rec)
        before["updated"] = relay_group.iso(self.T)                    # the answerer handled it in this sweep…
        self.assertEqual(len(desk.open_requests([before], self.T + 600)), 1, "…and the next sweep had it first again")
        asked = []
        why = "its maker, session %s, is on none of this DGO's doors" % self.GONE
        gone = lambda sid: asked.append(sid) or (why if sid == self.GONE else "")    # noqa: E731
        hour = relay_group.iso(self.T + desk.MISSING_S)
        self.assertEqual(desk.end_gone(rec, gone, at="2026-12-16T18:00:00Z"), [], "one listing missed it: no death")
        p = rec["promises"][-1]
        self.assertEqual((p["missing_since"], "ended" in p), ("2026-12-16T18:00:00Z", False))
        self.assertEqual(desk.end_gone(rec, lambda sid: "", at="2026-12-16T18:10:00Z"), [])
        self.assertNotIn("missing_since", p, "a listing that holds it clears the mark (a file read mid-write)")
        self.assertEqual(desk.end_gone(rec, gone, at="2026-12-16T18:20:00Z"), [])
        self.assertEqual(desk.end_gone(rec, gone, at=relay_group.iso(self.T + 20 * 60 + desk.MISSING_S - 60)), [],
                         "missed again, but not yet an hour since it was first missed again")
        ended = desk.end_gone(rec, gone, at=relay_group.iso(self.T + 20 * 60 + desk.MISSING_S))
        self.assertEqual((asked, len(ended)), ([self.GONE] * 4, 1))
        self.assertEqual((p["ended"], p["ended_why"], p["kept"]), (relay_group.iso(self.T + 20 * 60 + desk.MISSING_S),
                                                                   why, False),
                         "ended with its reason — never claimed kept")
        self.assertEqual(desk.end_gone(rec, gone, at=hour), [], "ended once")
        self.assertEqual(desk.overdue(rec, self.T), [])
        self.assertEqual(desk.makers(rec), set(), "an ended promise is never asked about again")
        got = desk.open_requests([rec], self.T)
        self.assertEqual(len(got), 1, "nobody carries it: handed over, once")
        self.assertNotIn("promise overdue", desk.one_line(rec, self.T))
        rec["updated"] = relay_group.iso(self.T)
        self.assertEqual(desk.open_requests([rec], self.T + 600), [], "touched: out until it idles, not every sweep")

    def test_unknown_is_never_a_death_and_the_words_name_no_maker(self):
        for by, sid in (("worker local_c54675c9", "local_c54675c9"),
                        (" local_c54675c9-bfb6-4c6c ", "local_c54675c9-bfb6-4c6c"),
                        ("Worker LOCAL_C54675C9", "local_c54675c9"),   # the doors' ids are lowercase
                        ("lane-2", ""), ("desk", ""), ("dell", ""), ("", ""), ("worker local_c54675c9 on the Dell", ""),
                        ("worker local_c546", "")):
            self.assertEqual(desk.maker({"by": by}), sid, by)
        _, words = self.item(by="")                     # the measured record: the session named in the words only
        self.assertEqual(desk.makers(words), set(), "the words name a session of another office — never read")
        dead = lambda sid: "gone"                       # noqa: E731 — a door that would call anything dead
        self.assertEqual(desk.end_gone(words, dead), [])
        _, alive = self.item()
        self.assertEqual(desk.end_gone(alive, lambda sid: ""), [], "held by a door, or none could say: kept")
        self.assertEqual(len(desk.overdue(alive, self.T)), 1)
        _, done = self.item()
        desk.done(done, "https://console.example/exw — the phone shot")
        self.assertEqual(desk.end_gone(done, dead), [], "a finished request owes nothing")
        _, newer = self.item()
        desk.promise(newer, "lane-2 carries it", hours=6, at="2026-12-16T18:03:19Z", by="lane-2")
        self.assertEqual(desk.end_gone(newer, dead), [], "a superseded promise is not ended again")

    def test_a_listed_maker_that_stopped_mid_work_carries_nothing_and_its_request_never_reads_working(self):
        """DGO-3646: on 2026-12-17 a worker killed by the app's restart was still on the Claude door's list, so its
        promise held its request «working» until due; the door now says `stopped`, and that is no carrier either."""
        sid = self.GONE + "-bfb6-4c6c-b6f6-4114988d16b0"
        stopped = {"kind": "killed", "at": "2026-12-17T23:07:34+00:00", "cli": "9deff16c-e253",
                   "why": "killed mid-turn, after the answer of Bash (the app restarted, or its process died)"}
        r = FakeRedis()
        for x in self.item():
            desk.create(r, x)
        listing = {"sessions": [{"id": sid, "stopped": stopped}, {"id": "local_f209371b-614d"}]}
        got = {}
        with mock.patch.object(relay_group, "door_json", lambda *a, **k: listing), \
                mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bc")):
            self.assertEqual(relay_group.door_sessions("", got), {sid, "local_f209371b-614d"})
            self.assertEqual(got, {sid: stopped}, "what the door says of each stopped session")
            for t in (self.T, self.T + desk.MISSING_S):
                relay_group.end_gone_promises(r, desk.all_records(r), "", t)
        rec = desk.load(r, GROUP, 4663)
        p = rec["promises"][-1]
        self.assertIn("stopped at 2026-12-17T23:07:34+00:00 (`./dgo bina-claude resume 9deff16c` continues it): killed "
                      "mid-turn", p.get("ended_why", ""),
                      "listed but stopped: ended an hour after it was first seen, with how it goes on and why")
        line = desk.one_line(rec, self.T + desk.MISSING_S)
        self.assertTrue(line.startswith("msg 4663  stopped  "), line)
        self.assertIn("nobody carries it: «its maker, session %s, stopped" % self.GONE, line)
        self.assertEqual(desk.nobody_carries(rec, self.T, held={desk.lane_key(rec)}), "", "a lane holds it: carried")
        self.assertIn("working", desk.one_line(rec, self.T, held={desk.lane_key(rec)}))
        desk.promise(rec, "lane-3 carries it", hours=6, at=relay_group.iso(self.T), by="lane-3")
        self.assertEqual(desk.nobody_carries(rec, self.T), "", "a promise in force: carried again")
        self.assertEqual(desk.nobody_carries(rec, self.T + 7 * 3600), "",
                         "only overdue, its maker never called dead: not «nobody's» (the second reader)")
        listing["sessions"][0].pop("stopped")
        _, fresh = self.item()
        r2 = FakeRedis()
        desk.create(r2, fresh)
        with mock.patch.object(relay_group, "door_json", lambda *a, **k: listing), \
                mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bc")):
            for t in (self.T, self.T + desk.MISSING_S):
                relay_group.end_gone_promises(r2, desk.all_records(r2), "", t)
        self.assertNotIn("ended", desk.load(r2, GROUP, 4663)["promises"][-1], "listed and not stopped: alive, kept")

    def test_the_sweep_ends_it_on_the_record_and_hands_it_once_and_never_what_a_lane_carries(self):
        listed = {"sessions": [{"id": "local_4e051a4b-299a-45d2-8ab0-49d9e05b0bb0"}, {"id": "local_f209371b-614d"}]}
        calls = []

        def door(answer):
            def call(method, path, body, token_path, timeout=60, door=None):
                calls.append((path, door))
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return call

        def run(answer, held=frozenset(), by="worker local_c54675c9", at=None):
            """Sweeps at the times `at` over one ledger → 4663's last promise, the last sweep's text and its line."""
            import time as clock
            r = FakeRedis()
            for x in self.item(by=by):
                desk.create(r, x)
            told = []
            for t in at or (self.T,):
                now = types.SimpleNamespace(time=lambda t=t: t, gmtime=clock.gmtime, strftime=clock.strftime)
                told.clear()
                with mock.patch.object(relay_group, "door_json", door(answer)), \
                        mock.patch.object(relay_group, "time", now), \
                        mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bc")), \
                        mock.patch.object(relay_group, "commands", None), \
                        mock.patch.object(relay_group, "agent_busy", lambda s, p: False), \
                        mock.patch.object(relay_group, "log", lambda m: None), \
                        mock.patch.object(relay_group, "tell_agent",
                                          lambda s, text, p, group=False: told.append(text)):
                    said, _ = relay_group.sweep(r, "local_s", "", 1800, held)
            return desk.load(r, GROUP, 4663)["promises"][-1], told, said

        import types
        T, HOUR = self.T, self.T + desk.MISSING_S
        p, told, _ = run(ConnectionError("the agent door: HTTP 502"), at=(T, HOUR))
        self.assertEqual(("ended" in p, "missing_since" in p), (False, False), "a door that cannot say marks nothing")
        self.assertIn("promise overdue", told[0])
        p, _, _ = run({"sessions": []}, at=(T, HOUR))
        self.assertNotIn("ended", p, "a door that lists nobody (cold) ends nothing")
        p, _, _ = run(dict(listed, partial=True), at=(T, HOUR))
        self.assertNotIn("ended", p, "a partial list (bina-ds without the Claude app's) ends nothing")
        calls.clear()
        p, told, _ = run(listed)
        listings = [c for c in calls if c[0].startswith("/v1/sessions?")]
        self.assertEqual(len(listings), 2, "both doors asked, once each: %s" % calls)
        self.assertTrue(all(c[0].endswith("all=1") for c in listings), "archived sessions are sessions too")
        self.assertEqual([c for c in calls if c not in listings],
                         [("/v1/sessions/local_s/messages?limit=60", None),
                          ("/v1/orphans", ("http://bina-claude:3091", "bc"))],
                         "the swept session's last events once — did a person stop it (DGO-3936) — and the Claude "
                         "door once for the work nobody carries (DGO-3671)")
        self.assertEqual((p.get("missing_since"), "ended" in p), (relay_group.iso(T), False),
                         "one sweep missed it: marked on the record, not ended")
        self.assertIn("promise overdue", told[0])
        p, told, _ = run(listed, at=(T, HOUR))
        self.assertIn(self.GONE, p.get("ended_why", ""), "missed still an hour later: ended on the record, with why")
        self.assertIn("msg 4663 ", told[0])
        self.assertNotIn("promise overdue", told[0])
        p, _, _ = run({"sessions": listed["sessions"] + [{"id": "LOCAL_C54675C9-bfb6-4c6c-b6f6-4114988d16b0"}]},
                      at=(T, HOUR))
        self.assertEqual(("ended" in p, "missing_since" in p), (False, False), "a door that holds it: alive, kept")
        calls.clear()
        run(listed, by="")
        self.assertEqual([c for c in calls if c[0] not in ("/v1/orphans", "/v1/sessions/local_s/messages?limit=60")],
                         [], "no promise names its maker: no door is asked for its sessions")
        _, told, said = run(listed, held=frozenset({"%s:4658" % GROUP}))
        self.assertEqual((told, said.split(" (")[0]), ([], "nothing open"),
                         "lane-2's request and its sibling: the lane's")


class DroppedWorker(unittest.TestCase):
    """DGO-3670, measured on the HP 2026-12-18: the desk started a worker for DGO-3642 (msg 5720) and the Claude door
    answered `pending-53002f31-…`, «#3 in line». The line dropped it «stale» at 02:28:56Z; at 06:5xZ the sweep still
    listed «worker pending-53002f31: dgo agent orphans…» as only overdue. The promise named its worker in its words
    only — no `by`. A promise of the door's line is asked of that door by its id, and the door's «dropped» ends it at
    once: «the worker never started»."""

    T = desk.parse_at("2026-12-18T02:35:00Z")
    PID = "pending-53002f31"
    WHAT = "worker pending-53002f31: dgo agent orphans, עבודה לא מחויבת של סשנים שנעלמו, ושורה בסוויפ (DGO-3642)"
    DROPPED = {"id": "pending-53002f31-8627-441a-8533-5cfc876605fc", "title": "", "running": False, "blank": True,
               "starting": False, "failed": "stale", "maybe": False, "failed_at": "2026-12-18T02:28:56.318Z",
               "error": "never started: it waited 31 min in the line"}

    def record(self, by=""):
        rec = desk.take(desk.new_record(owner_msg(5720, "תתכונן לסיום השימוש בחשבון קלוד"), "2026-12-17T23:34:45Z"),
                        ["DGO-3642"], at="2026-12-17T23:35:00Z")
        desk.promise(rec, self.WHAT, hours=3, at="2026-12-18T01:59:05Z", by=by)
        return rec

    def test_the_worker_a_promise_names_is_its_maker_from_by_or_from_its_words(self):
        self.assertEqual(desk.maker({"by": "worker pending-53002f31"}), self.PID)
        self.assertEqual(desk.maker({"by": "", "what": self.WHAT}), self.PID, "the measured promise: its words only")
        self.assertEqual(desk.maker({"by": "lane-2", "what": "lane-2 started worker PENDING-53002F31-8627"}),
                         "pending-53002f31-8627")
        for words in ("pending-53002f31 was dropped; re-sent as worker pending-9a1b2c3d",
                      "worker pending-9a1b2c3d replaces pending-53002f31",
                      "worker pending-9a1b2c3d, then worker local_c54675c9 checks it",
                      "pending-53002f31 was dropped: the desk does it itself"):
            self.assertEqual(desk.maker({"by": "", "what": words}), "",
                             "two ids, or no «worker»: never guessed (the second reader) — %s" % words)
        self.assertEqual(desk.maker({"by": "", "what": "worker local_c54675c9 on the Dell"}), "",
                         "a session's id in the words is never read (DGO-3534): only a promise of the line")
        self.assertEqual(desk.maker({"by": "worker local_c54675c9", "what": self.WHAT}), "local_c54675c9",
                         "`by` names its maker first")
        self.assertEqual(desk.makers(self.record()), {self.PID})

    def test_a_dropped_worker_ends_its_promise_at_once_and_unknown_changes_nothing(self):
        rec = self.record()
        p = rec["promises"][-1]
        self.assertEqual(desk.end_gone(rec, lambda sid: None, at="2026-12-18T02:30:00Z"), [],
                         "the door could not say: nothing")
        self.assertNotIn("missing_since", p)
        why = "the worker never started: the Claude door's line dropped it"
        ended = desk.end_gone(rec, lambda sid: why if sid == self.PID else None, at="2026-12-18T02:30:00Z")
        self.assertEqual((len(ended), p.get("ended"), p.get("ended_why")), (1, "2026-12-18T02:30:00Z", why),
                         "a drop the door says is no listing that may miss: ended at once, with why")
        local = desk.take(desk.new_record(owner_msg(5800, "…"), "2026-12-18T02:00:00Z"), ["DGO-1"], at=T0)
        desk.promise(local, "carries it", hours=1, at="2026-12-18T02:00:00Z", by="worker local_c54675c9")
        desk.end_gone(local, lambda sid: "gone", at="2026-12-18T02:30:00Z")
        lp = local["promises"][-1]
        self.assertEqual((lp.get("missing_since"), "ended" in lp), ("2026-12-18T02:30:00Z", False),
                         "a session missed by a listing still waits its hour (DGO-3534)")
        desk.end_gone(local, lambda sid: None, at="2026-12-18T02:40:00Z")
        self.assertEqual(lp.get("missing_since"), "2026-12-18T02:30:00Z", "a door that could not say keeps the mark")
        self.assertIn("never started", desk.one_line(rec, self.T), "the sweep's line says why nobody carries it")

    def test_the_sweep_asks_the_claude_door_by_id_and_says_the_worker_never_started(self):
        import time as clock
        import types

        def run(answer):
            calls = []

            def door_json(method, path, body, token_path, timeout=60, door=None):
                calls.append((path, door))
                if path.startswith("/v1/sessions?"):
                    return {"sessions": [{"id": "local_4e051a4b-299a-45d2-8ab0-49d9e05b0bb0"}]}
                if isinstance(answer, Exception):
                    raise answer
                return answer
            r = FakeRedis()
            desk.create(r, self.record())
            told = []
            now = types.SimpleNamespace(time=lambda: self.T, gmtime=clock.gmtime, strftime=clock.strftime)
            with mock.patch.object(relay_group, "door_json", door_json), \
                    mock.patch.object(relay_group, "time", now), \
                    mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bina-claude")), \
                    mock.patch.object(relay_group, "commands", None), \
                    mock.patch.object(relay_group, "agent_busy", lambda s, p: False), \
                    mock.patch.object(relay_group, "log", lambda m: None), \
                    mock.patch.object(relay_group, "tell_agent", lambda s, text, p, group=False: told.append(text)):
                relay_group.sweep(r, "local_s", "", 1800)
            return desk.load(r, GROUP, 5720)["promises"][-1], told, calls

        p, told, calls = run(self.DROPPED)
        self.assertIn(("/v1/sessions/" + self.PID, ("http://bina-claude:3091", "bina-claude")), calls,
                      "asked of the Claude door, by the id its words name: %s" % calls)
        self.assertIn("never started", p.get("ended_why", ""))
        self.assertIn("2026-12-18T02:28:56", p.get("ended_why", ""), "with the drop's time")
        self.assertIn("never started", told[0])
        self.assertNotIn("promise overdue", told[0])
        for alive in (dict(self.DROPPED, failed=None, starting=True, queued=True, queue=3),
                      {"id": "local_4e051a4b-299a-45d2-8ab0-49d9e05b0bb0", "title": "the worker", "running": True},
                      dict(self.DROPPED, failed="not-confirmed", maybe=True),
                      ConnectionError('the agent door: HTTP 404 {"code":"no-session"}'),
                      TimeoutError("timed out")):                  # a hung door: unknown, and asked no more this sweep
            p, _, _ = run(alive)
            self.assertEqual(("ended" in p, "missing_since" in p), (False, False), alive)


class WorkNobodyCarries(unittest.TestCase):
    """DGO-3671: uncommitted files whose writing session left every door get one line in the sweep, by item — found
    on 2026-12-18 only by searching the transcripts by hand (DGO-3642)."""
    ORPHANS = {"checkout": "/home/owner/MyDGO", "orphans": [
        {"path": "apps/x/a.py", "session": "local_aaaaaaaa-1", "item": "DGO-3565"},
        {"path": "apps/x/b.py", "session": "local_aaaaaaaa-1", "item": "DGO-3565"},
        {"path": "apps/y/c.mjs", "session": "local_bbbbbbbb-2", "item": "DGO-3313"},
        {"path": "notes.md", "session": None, "cli": "cccccccc-3", "item": None}]}

    def test_the_line_counts_files_and_sessions_and_names_the_items(self):
        line = desk.orphans_line(self.ORPHANS)
        self.assertIn("4 files changed by 3 sessions that left every door", line)
        self.assertIn("`./dgo azaria orphans`", line)
        self.assertIn("By item: DGO-3565 (2), DGO-3313 (1), no item (1)", line)
        one = desk.orphans_line({"orphans": self.ORPHANS["orphans"][:1]})
        self.assertIn("1 file changed by 1 session that", one, "counted, never «file(s)»")

    def test_the_sweep_ends_with_the_line_and_without_it_when_none_or_the_door_cannot_say(self):
        import time as clock
        import types
        T = 1797559200.0                                            # 2026-12-18T02:00:00Z

        def sweep(answer):
            def door_json(method, path, body, token_path, timeout=60, door=None):
                if isinstance(answer, Exception):
                    raise answer
                return answer
            r = FakeRedis()
            desk.create(r, desk.take(desk.new_record(owner_msg(5800, "…"), "2026-12-18T01:00:00Z"), ["DGO-1"],
                                     at="2026-12-18T01:01:00Z"))
            told = []
            now = types.SimpleNamespace(time=lambda: T, gmtime=clock.gmtime, strftime=clock.strftime)
            with mock.patch.object(relay_group, "door_json", door_json), \
                    mock.patch.object(relay_group, "time", now), \
                    mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bc")), \
                    mock.patch.object(relay_group, "commands", None), \
                    mock.patch.object(relay_group, "agent_busy", lambda s, p: False), \
                    mock.patch.object(relay_group, "log", lambda m: None), \
                    mock.patch.object(relay_group, "tell_agent", lambda s, text, p, group=False: told.append(text)):
                relay_group.sweep(r, "local_s", "", 1800)
            self.assertEqual(len(told), 1, "one open request: one sweep")
            return told[0]

        self.assertTrue(sweep(self.ORPHANS).splitlines()[-1].startswith(
            "· UNCOMMITTED WORK NOBODY CARRIES: 4 files"), "the last line of the sweep")
        for nothing in ({"orphans": []}, {"orphans": None}, ["not", "a", "dict"], TimeoutError("hung")):
            self.assertEqual(desk.orphans_line(nothing if isinstance(nothing, dict) else None), "", nothing)
            text = sweep(nothing)
            self.assertNotIn("NOBODY CARRIES", text, nothing)
            self.assertIn("msg 5800", text.splitlines()[-1], "the sweep as before: its last line is the request's")

    def test_the_relay_asks_the_claude_door_and_goes_on_without_it(self):
        asked = []

        def door(answer):
            def call(method, path, body, token_path, timeout=60, door=None):
                asked.append((method, path, door, timeout))
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return call

        with mock.patch.object(relay_group, "cli_door", lambda: ("http://bina-claude:3091", "bc")):
            with mock.patch.object(relay_group, "door_json", door(self.ORPHANS)):
                self.assertEqual(relay_group.door_orphans(""), self.ORPHANS)
            self.assertEqual(asked, [("GET", "/v1/orphans", ("http://bina-claude:3091", "bc"), 30)])
            for cannot in (ConnectionError('the agent door: HTTP 404 {"code":"not-found"}'), TimeoutError("hung"),
                           ValueError("not json"), {"error": "no-checkout"}, {"orphans": "x"}, None):
                with mock.patch.object(relay_group, "door_json", door(cannot)):
                    self.assertIsNone(relay_group.door_orphans(""), cannot)
            bad = dict(self.ORPHANS, orphans=[None, "x", 3] + self.ORPHANS["orphans"])
            with mock.patch.object(relay_group, "door_json", door(bad)):
                got = relay_group.door_orphans("")
            self.assertEqual(got["orphans"], self.ORPHANS["orphans"], "a row that is no record is dropped, the rest kept")
        self.assertIn("4 files changed by 3 sessions", desk.orphans_line(bad), "one bad row never fails the sweep")
        self.assertIn("2 files", desk.orphans_line({"orphans": [{"item": ["DGO-1"], "session": ["x"]}, {}]}))


class WaitsOnHim(unittest.TestCase):
    """DGO-3246: msg 1598 waited on ONE upload of his for 18 days and every sweep measured it again; his msg 4478:
    «תעביר למצב מחכה לאימות בעלים כדי שלא תצטרך לחזור לזה שוב ושוב»."""

    def test_a_blocked_request_leaves_the_sweep_and_the_lanes_until_it_moves(self):
        import lanes
        rec = desk.take(desk.new_record(owner_msg(1598, "תדווח באג של לבן בפינות"), T0), ["DGO-2186"], at=T0)
        desk.promise(rec, "the next sweep measures it", hours=1, at=T0)
        t = desk.parse_at(T0) + 3 * 3600
        self.assertEqual(len(desk.open_requests([rec], t)), 1, "overdue: handed out again — the bug")
        desk.block(rec, "one upload of the social preview, on GitHub's settings page",
                   "https://github.com/settings — no API for it (REST nor GraphQL)", at=T0)
        self.assertEqual(desk.open_requests([rec], t), [], "his step: no sweep")
        self.assertEqual(desk.overdue(rec, t), [], "the owed promise ended with the block")
        self.assertEqual(lanes.candidates([rec], set(), {}, t, desk.OPEN, desk.parse_at), [], "and no lane")
        self.assertIn("WAITS ON HIM", desk.one_line(rec, t))
        desk.move(rec, "working", "answerer", "he uploaded it", at=T0)         # it moved: back in reach
        self.assertNotIn("blocked", rec)
        self.assertEqual(len(desk.open_requests([rec], t + 3600)), 1)

    def test_a_block_says_what_he_must_do_and_what_shows_it(self):
        rec = desk.new_record(owner_msg(1, "x"), T0)
        with self.assertRaises(ValueError):
            desk.block(rec, "", "https://x")
        with self.assertRaises(ValueError):
            desk.block(rec, "his password", "")
        desk.move(rec, "dropped", "answerer", "a thanks", at=T0)
        with self.assertRaises(ValueError):                       # a finished request waits on nobody (the reader)
            desk.block(rec, "his password", "https://x")

    def test_a_block_nobody_lifted_comes_back_after_a_week_and_is_never_stuck_meanwhile(self):
        rec = desk.take(desk.new_record(owner_msg(1598, "x"), T0), ["DGO-2186"], at=T0)
        desk.block(rec, "one upload", "https://github.com/settings", at=T0)
        t = desk.parse_at(T0)
        self.assertEqual(relay_group.stuck([rec], t + 3 * 86400), [], "his step is not the desk's stuck")
        self.assertEqual(desk.open_requests([rec], t + 6 * 86400), [])
        self.assertEqual(len(desk.open_requests([rec], t + desk.BLOCK_S + 60)), 1, "a week: back as the reminder")


class Storage(unittest.TestCase):
    def test_stored_records_read_back_and_publish_an_event(self):
        # the event goes through the office's ONE publisher (flowpub, DGO-1402), not this ledger's redis client
        pub = desk._flowpub = FakePublisher()
        r = FakeRedis()
        self.assertTrue(desk.create(r, desk.new_record(owner_msg(202, "אנרואיד צריך לעבוד בדיוק כמו מק"), T0)))
        self.assertEqual(desk.load(r, GROUP, 202)["text"], "אנרואיד צריך לעבוד בדיוק כמו מק")
        self.assertEqual(len(desk.all_records(r)), 1)
        self.assertEqual(pub.events[0][:2], ("telegram", "desk.request"))
        self.assertEqual(pub.events[0][3]["message_id"], 202)
        self.assertEqual(r.stream, [])                       # no copy of the contract left in the desk

    def test_the_state_word_follows_the_office_language(self):
        # DGO-3313 (msg 4658): a Hebrew office's telegram tile showed «msg 4675 · working» — the raw English state
        with mock.patch.object(desk.language, "office", return_value="he"):
            self.assertEqual(desk.state_word("working"), "בעבודה")
            self.assertEqual(desk.state_word("received"), "התקבלה")
        with mock.patch.object(desk.language, "office", return_value="en"):
            self.assertEqual(desk.state_word("working"), "working")
            self.assertEqual(desk.state_word("received"), "received")

    def test_the_published_event_title_is_in_the_office_language(self):
        was = desk._flowpub
        desk._flowpub = pub = FakePublisher()
        try:
            r = FakeRedis()
            with mock.patch.object(desk.language, "office", return_value="he"):
                desk.create(r, desk.new_record(owner_msg(203, "אנרואיד צריך לעבוד בדיוק כמו מק"), T0))
            self.assertEqual(pub.events[-1][2], "msg 203 · התקבלה")
            with mock.patch.object(desk.language, "office", return_value="en"):
                desk.create(r, desk.new_record(owner_msg(204, "…"), T0))
            self.assertEqual(pub.events[-1][2], "msg 204 · received")
        finally:
            desk._flowpub = was

    def test_every_key_has_a_ttl_so_the_redis_backup_passes(self):
        r = FakeRedis()
        desk.create(r, desk.new_record(owner_msg(202, "…"), T0))
        desk.add_answer(r, GROUP, 202, 206)
        desk.remember(r, owner_msg(202, "…"), T0)
        for key in r.h:
            self.assertGreater(r.ttl.get(key, 0), 0, key)
        # the stream's TTL is the one publisher's now (renewed in its own MULTI — platform-base/redis/test_flowpub.py)

    def test_a_replay_never_resets_a_record_that_moved_on(self):
        r = FakeRedis()
        desk.create(r, desk.new_record(owner_msg(160, "…"), T0))
        rec = desk.take(desk.load(r, GROUP, 160), ["DGO-1336"])
        desk.store(r, rec)
        self.assertFalse(desk.create(r, desk.new_record(owner_msg(160, "…"), T0)))
        self.assertEqual(desk.load(r, GROUP, 160)["state"], "working")

    def test_the_answer_and_the_answerers_edit_do_not_erase_each_other(self):
        r = FakeRedis()
        desk.create(r, desk.new_record(owner_msg(15, "…"), T0))
        mine = desk.load(r, GROUP, 15)                    # the answerer reads the record…
        desk.add_answer(r, GROUP, 15, 18)                 # …the relay records the bot's reply meanwhile…
        desk.store(r, desk.promise(mine, "the proof shot", 2, at=T0))   # …and the answerer writes back
        back = desk.load(r, GROUP, 15)
        self.assertEqual(back["answers"], [18])
        self.assertEqual(len(back["promises"]), 1)

    def test_a_saved_file_puts_its_drive_path_on_the_record(self):
        # DGO-1805: the owner's 97 MB video (#825) is saved to the drive; the request it is carries the path, so the
        # answerer opens the file from the record. The state does not move, and no second desk event is published.
        pub = desk._flowpub = FakePublisher()
        r = FakeRedis()
        video = {"kind": "video", "label": "וידאו", "size": 97153903, "mime": "video/mp4", "name": ""}
        desk.create(r, desk.new_record(owner_msg(825, "", media=video), T0))
        sent = len(pub.events)
        path = "/טלגרם/Bina Solutions Main/825-video.mp4"
        ev = {"type": "media.saved", "at": T0, "data": {"chat_id": GROUP, "chat": "Bina Solutions Main",
                                                         "message_id": 825, "path": path}}
        mine = desk.load(r, GROUP, 825)                      # the answerer reads the record…
        self.assertTrue(relay_group.note_saved_file(r, ev))  # …the relay hears the file was saved meanwhile…
        desk.store(r, desk.take(mine, ["DGO-1805"]))         # …and the answerer writes back: neither loses
        back = desk.load(r, GROUP, 825)
        self.assertEqual(back["media"]["path"], path)
        self.assertEqual(back["media"]["size"], 97153903)
        self.assertEqual((back["state"], back["items"]), ("working", ["DGO-1805"]))
        self.assertEqual(len(pub.events), sent + 1)          # the answerer's take only — the relay published none
        self.assertEqual(r.ttl.get(desk.FILES, 0) > 0, True)  # renewed like every desk key (the backup's rule)
        # …and every listing shows it, not only load(): `desk list --json` and the sweep read all_records
        listed = [x for x in desk.all_records(r) if x["message_id"] == 825]
        self.assertEqual(listed[0]["media"]["path"], path)
        # a message with no request (the bot's own, or one before the desk) is left alone
        self.assertFalse(relay_group.note_saved_file(r, {**ev, "data": {**ev["data"], "message_id": 826}}))
        self.assertIsNone(desk.load(r, GROUP, 826))

    def test_an_edited_request_shows_the_words_he_means_now(self):
        # DGO-1995: msg 1129 arrived as «…ותצרף לאזור חיפה» and was edited to «…אולי כגליל מערבי»; the desk kept the
        # first, and a worker built what he had replaced. The record shows his words as they are now, keeps the
        # first beside them, and the answerer's write-back loses neither.
        r = FakeRedis()
        first = "בחלוקת האזורים: אזור נהריה ועכו תפצל מאזור צפון וגליל ותצרף לאזור חיפה"
        now = "בחלוקת האזורים: אזור נהריה ועכו תפצל מאזור צפון וגליל אולי כגליל מערבי"
        desk.create(r, desk.new_record(owner_msg(1129, first), T0))
        desk.remember(r, owner_msg(1129, first), T0)
        mine = desk.load(r, GROUP, 1129)                       # the answerer reads the record…
        ev = {"type": "message.edited", "at": "2026-11-15T21:40:00Z", "data": owner_msg(1129, now)}
        told = relay_group.note_edit(r, ev)                    # …the relay hears the edit meanwhile…
        self.assertEqual((told["text"], told["text_at_receipt"], told["was"]), (now, first, first))
        desk.store(r, desk.take(mine, ["DGO-1897"]))           # …and the answerer writes back: neither loses
        back = desk.load(r, GROUP, 1129)
        self.assertEqual((back["text"], back["text_at_receipt"], back["edited"]), (now, first, "2026-11-15T21:40:00Z"))
        self.assertEqual((back["state"], back["items"]), ("working", ["DGO-1897"]))
        self.assertEqual([x["text"] for x in desk.all_records(r) if x["message_id"] == 1129], [now])
        self.assertEqual(desk.recall(r, GROUP, 1129)["text"], now)       # a quote of it is his words now…
        self.assertEqual(desk.recall(r, GROUP, 1129)["at"], T0)          # …at the time he sent it
        self.assertGreater(r.ttl.get(desk.EDITS, 0), 0)                  # renewed like every desk key
        # the record the answerer stores keeps the words it arrived with: the edit lives in EDITS alone
        self.assertEqual(json.loads(r.cmd("HGET", desk.REQUESTS, desk.field(GROUP, 1129)))["text"], first)
        # the same words again (an edit of the preview alone) tells nobody; a message with no request neither
        self.assertEqual(relay_group.note_edit(r, ev), {})
        self.assertEqual(relay_group.note_edit(r, {**ev, "data": owner_msg(1130, "x")}), {})
        self.assertIsNone(desk.load(r, GROUP, 1130))
        # edited twice: the last words win, the first stay the first
        desk.add_edit(r, GROUP, 1129, "שוב אחרת", "2026-11-15T22:00:00Z")
        self.assertEqual((desk.load(r, GROUP, 1129)["text"], desk.load(r, GROUP, 1129)["text_at_receipt"]),
                         ("שוב אחרת", first))

    def test_closed_records_are_pruned_after_two_weeks(self):
        r = FakeRedis()
        old = desk.drop(desk.new_record(owner_msg(187, "מי אנחנו ?"), T0), "answered", at=T0)
        desk.create(r, old)
        desk.add_file(r, GROUP, 187, "/טלגרם/x/187-video.mp4")
        desk.add_edit(r, GROUP, 187, "מי אנחנו בעצם ?", T0)
        self.assertEqual(desk.prune(r, desk.parse_at(T0) + 3 * 86400), 0)
        self.assertEqual(r.cmd("HKEYS", desk.FILES), [desk.field(GROUP, 187)])   # kept while its request is
        self.assertEqual(desk.prune(r, desk.parse_at(T0) + 15 * 86400), 1)
        self.assertEqual(desk.all_records(r), [])
        self.assertEqual(r.cmd("HKEYS", desk.FILES) or [], [])                  # …and leaves with it
        self.assertEqual(r.cmd("HKEYS", desk.EDITS) or [], [])                  # …and so does its edit

    def test_the_group_is_remembered_by_number_for_quotes(self):
        r = FakeRedis()
        desk.remember(r, {"chat_id": GROUP, "message_id": 159, "sender": "Bina Agent",
                          "text": "מוכן: לחץ Continue with Google"}, T0)
        self.assertEqual(desk.recall(r, GROUP, 159)["sender"], "Bina Agent")
        self.assertIsNone(desk.recall(r, GROUP, 158))


class Relay(unittest.TestCase):
    """The loop's ledger step (note_group_message) and the busy check, without the network."""

    def ev(self, data):
        return {"type": "message.new", "at": T0, "data": data}

    def test_a_full_redis_costs_the_record_not_the_message(self):
        recorded, mark = relay_group.note_group_message(FakeRedis(refuse_writes=True),
                                                        self.ev(owner_msg(202, "…")), BOTS)
        self.assertEqual((recorded, mark), (False, "⚡"))      # delivered without a record, never dropped

    def test_a_bot_reply_is_recorded_on_the_request_it_answers(self):
        r, bots = FakeRedis(), BOTS
        self.assertEqual(relay_group.note_group_message(r, self.ev(owner_msg(202, "…")), bots), (True, "⚡"))
        bot = {"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": 206, "sender": "Bina Agent",
               "text": "…", "reply_to": 202}
        self.assertEqual(relay_group.note_group_message(r, self.ev(bot), bots), (False, ""))
        self.assertEqual(desk.load(r, GROUP, 202)["answers"], [206])

    def test_the_bot_named_azaria_is_the_bot(self):
        r, bots = FakeRedis(), BOTS
        relay_group.note_group_message(r, self.ev(owner_msg(968, "…")), bots)
        reply = {"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": 979, "sender": "Azaria",
                 "text": "…", "reply_to": 968}
        notice = {"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": 977, "sender": "Azaria",
                  "text": "🟢 🦅 vps1: …"}
        self.assertEqual(relay_group.note_group_message(r, self.ev(reply), bots), (False, ""))
        self.assertEqual(relay_group.note_group_message(r, self.ev(notice), bots), (False, ""))
        self.assertEqual(desk.load(r, GROUP, 968)["answers"], [979])
        self.assertEqual([x["message_id"] for x in desk.all_records(r)], [968])

    def test_a_replayed_message_keeps_its_records_mark(self):
        r, bots = FakeRedis(), BOTS
        relay_group.note_group_message(r, self.ev(owner_msg(160, "…")), bots)
        desk.store(r, desk.take(desk.load(r, GROUP, 160), ["DGO-1336"]))
        self.assertEqual(relay_group.note_group_message(r, self.ev(owner_msg(160, "…")), bots), (True, "👨‍💻"))

    def test_busy_is_read_from_running_and_queue(self):
        self.assertTrue(relay_group.busy_of({"running": True, "queue": 0}))
        self.assertTrue(relay_group.busy_of({"running": False, "queue": 3}))
        self.assertFalse(relay_group.busy_of({"running": False, "queue": 0}))
        self.assertTrue(relay_group.busy_of(None))


class RelayRoundTwo(unittest.TestCase):
    def ev(self, data):
        return {"type": "message.new", "at": T0, "data": data}

    def test_a_lost_connection_is_raised_so_the_loop_reconnects_first(self):
        with self.assertRaises(ConnectionError):
            relay_group.note_group_message(FakeRedis(lose_socket=True), self.ev(owner_msg(202, "…")),
                                           BOTS)

    def test_no_sender_no_request(self):
        r = FakeRedis()
        msg = dict(owner_msg(300, "…"), sender="")
        self.assertEqual(relay_group.note_group_message(r, self.ev(msg), BOTS),
                         (False, "⚡"))
        self.assertEqual(desk.all_records(r), [])

    def test_a_finished_request_is_reopened_not_taken(self):
        rec = desk.drop(desk.new_record(owner_msg(187, "מי אנחנו ?"), T0), "answered in msg 188", at=T0)
        with self.assertRaises(ValueError):
            desk.take(rec, ["DGO-1"])

    def test_a_dropped_record_owes_no_promise(self):
        rec = desk.new_record(owner_msg(187, "…"), T0)
        desk.promise(rec, "x", hours=1, at=T0)
        desk.drop(rec, "answered", at=T0)
        self.assertEqual(desk.open_requests([rec], desk.parse_at(T0) + 5 * 86400), [])

    def test_answers_from_the_relay_and_the_cli_never_overwrite_each_other(self):
        r = FakeRedis()
        desk.create(r, desk.new_record(owner_msg(15, "…"), T0))
        desk.add_answer(r, GROUP, 15, 18)
        desk.add_answer(r, GROUP, 15, 21)
        desk.add_answer(r, GROUP, 15, 18)
        self.assertEqual(desk.load(r, GROUP, 15)["answers"], [18, 21])

    def test_prune_takes_orphan_answers_and_old_done_records(self):
        r = FakeRedis()
        done = desk.done(desk.take(desk.new_record(owner_msg(1, "…"), T0), ["DGO-1"], at=T0),
                         "https://example.org/x", at=T0)
        desk.create(r, done)
        desk.create(r, desk.new_record(owner_msg(2, "still open"), T0))
        desk.add_answer(r, GROUP, 99, 100)                     # a reply to a message that is not a request
        self.assertEqual(desk.prune(r, desk.parse_at(T0) + 15 * 86400), 1)
        self.assertEqual([x["message_id"] for x in desk.all_records(r)], [2])
        self.assertEqual(r.cmd("HKEYS", desk.ANSWERS), [])


class Loop(unittest.TestCase):
    def setUp(self):
        # main() keeps its session in SESSION_FILE (DGO-2501): a temporary one, never the real /state/session
        import tempfile
        self._sf = os.environ.get("SESSION_FILE")
        os.environ["SESSION_FILE"] = os.path.join(tempfile.mkdtemp(), "session")

    def tearDown(self):
        if self._sf is None:
            os.environ.pop("SESSION_FILE", None)
        else:
            os.environ["SESSION_FILE"] = self._sf

    """main() end to end over a fake stream: the first delivery fails, the message is offered again — not lost. Since
    DGO-2805 it is not READ again (the cursor passes it, so it never holds the messages behind it): it waits in
    relay_group.WAITING and is offered at Stuck's next round — taken here as «now», the pause itself is test_relay_stuck's;
    the rest is test_waiting.py."""

    def test_a_failed_first_delivery_is_offered_again_and_delivered_once(self):
        r = FakeRedis()
        stream = [("1-0", ["type", "message.new", "at", T0, "data",
                           json.dumps(owner_msg(202, "אנרואיד צריך לעבוד בדיוק כמו מק"), ensure_ascii=False)])]
        state = {"xread": 0, "sent": [], "fail": 1}

        def cmd(op, *a, _orig=r.cmd):
            if op == "XREVRANGE":
                return []                                    # «from now on» on an empty stream = 0-0
            if op == "XREAD":
                state["xread"] += 1
                if state["xread"] > 3:
                    raise KeyboardInterrupt                  # end the test's loop
                after = a[-1]
                new = [e for e in stream if after in ("0-0", "$") or e[0] > after]
                return [[relay_group.STREAM, new]] if new else None
            return _orig(op, *a)
        r.cmd = cmd

        def tell(session, text, token_path, group=False):
            if state["fail"]:
                state["fail"] -= 1
                raise ConnectionError("the agent door did not take the message: HTTP 502")
            state["sent"].append(text)

        saved = (relay_group.Redis, relay_group.tell_agent, relay_group.bot_token, relay_group.mark_received,
                 relay_group.time.sleep, relay_group.write_state, relay_group.Stuck.failed)
        relay_group.Redis = lambda *a, **k: r
        relay_group.tell_agent = tell
        relay_group.bot_token = lambda label: ""
        relay_group.mark_received = lambda *a, **k: None
        relay_group.time.sleep = lambda s: None
        relay_group.write_state = lambda path, eid: None
        relay_group.Stuck.failed = lambda self_, eid, why: (0, False)       # the next round is due at the next pass
        try:
            with self.assertRaises(KeyboardInterrupt):
                relay_group.main(["relay", "--session", "s1", "--sweep", "0", "--chat", "Bina Solutions Main"])
        finally:
            (relay_group.Redis, relay_group.tell_agent, relay_group.bot_token, relay_group.mark_received,
             relay_group.time.sleep, relay_group.write_state, relay_group.Stuck.failed) = saved
        self.assertEqual(len(state["sent"]), 1)               # delivered once, after the failure — not lost, not twice
        self.assertIn("msg 202", state["sent"][0])
        self.assertEqual(desk.load(r, GROUP, 202)["state"], "received")


class Line(unittest.TestCase):
    """The answerer answered «זה לא עובד» about the wrong app because the line carried no reply (msg 160 → 166)."""

    def ev(self, data):
        return {"type": "message.new", "at": "2026-11-04T09:26:11Z", "data": data}

    def test_the_line_carries_the_number_and_the_message_he_replied_to(self):
        line = relay_group.line_for(
            self.ev(owner_msg(160, "זה לא עובד לא פותח לי שום דפדפן", reply_to=159)),
            {"message_id": 159, "sender": "Bina Agent", "at": "2026-11-04T09:24:00Z",
             "text": "מוכן: באריח … לחץ Continue with Google — ההתחברות נפתחת בדפדפן הלשכה"}, ledger=True)
        first, quote, hint = line.splitlines()
        self.assertTrue(first.startswith("TG: ED 09:26 UTC msg 160 "))
        self.assertIn("↩ msg 159 (Bina Agent, 09:24)", quote)
        self.assertIn("Continue with Google", quote)
        self.assertIn("desk take 160", hint)

    def test_a_reply_whose_quote_is_unknown_still_says_so(self):
        line = relay_group.line_for(self.ev(owner_msg(168, "הקישור לא עובד", reply_to=163)))
        self.assertIn("↩ msg 163 (not found", line)
        self.assertIn("answer THAT message's subject", line)

    def test_a_plain_message_is_one_line_as_before(self):
        line = relay_group.line_for(self.ev(owner_msg(169, "מה המצב הלשכה בכללי איך העדר שלנו ?")))
        self.assertEqual(len(line.splitlines()), 1)

    def test_the_bot_is_never_a_request(self):
        bots = BOTS
        ev = self.ev({"chat_id": GROUP, "chat": "Bina Solutions Main", "message_id": 206, "sender": "Bina Agent"})
        self.assertFalse(relay_group.wanted(ev, "Bina Solutions Main", "", bots))
        self.assertTrue(relay_group.wanted(self.ev(owner_msg(202, "…")), "Bina Solutions Main", "", bots))


class TellAgent(unittest.TestCase):
    """The door's answers to one send (DGO-1878): msg 986 was typed into the session again and again, because a 502
    «not-confirmed» — the text typed, only not yet seen in the transcript — was read as «not delivered»."""

    def door(self, code, answer):
        sends = []

        def urlopen(req, timeout=None):
            sends.append(req)
            raise urllib.error.HTTPError(req.full_url, code, "door", {}, io.BytesIO(answer.encode("utf-8")))
        return sends, urlopen

    def tell(self, urlopen):
        with mock.patch.object(relay_group.urllib.request, "urlopen", urlopen), \
                mock.patch.object(relay_group.time, "sleep", lambda s: None), \
                mock.patch.object(relay_group, "agent_token", lambda p: "t"), \
                mock.patch.object(relay_group, "log", lambda *a: None):
            relay_group.tell_agent("local_x", "TG: …", "/bc/api-token")

    def test_typed_but_not_yet_seen_is_delivered_once(self):
        sends, urlopen = self.door(502, json.dumps({"error": "Return pressed, but the transcript does not show the "
                                                    "text yet — look at the app's screen", "code": "not-confirmed"}))
        self.tell(urlopen)
        self.assertEqual(len(sends), 1)

    def test_text_left_in_the_apps_composer_is_retried_then_raised(self):
        # the driver refuses a composer that is not empty, so a retry never pastes it twice; a lasting refusal is
        # raised, so the cursor stays and Stuck tells the group (DGO-2126)
        sends, urlopen = self.door(409, json.dumps({"error": "the session is mid-turn (busy); nothing was sent (the text "
                                                    "stays in its composer, unsent)", "code": "left-in-composer"}))
        with self.assertRaises(ConnectionError):
            self.tell(urlopen)
        self.assertEqual(len(sends), 3)

    def test_it_asks_not_to_be_queued_and_a_429_is_retried_then_raised(self):
        # a door with a cap of running turns (bina-claude, DGO-2126) would queue it, and a 202 is taken as delivered:
        # the relay asks never to be held in a line; a 429 from any door is retried, then raised — the cursor stays
        sends, urlopen = self.door(429, json.dumps({"error": "too many requests: nothing was sent", "code": "rate"}))
        with self.assertRaises(ConnectionError):
            self.tell(urlopen)
        self.assertEqual(len(sends), 3)
        self.assertEqual(json.loads(sends[0].data.decode("utf-8")).get("queue"), False, "it asks not to be queued")

    def test_busy_is_retried_and_then_raised(self):
        sends, urlopen = self.door(409, json.dumps({"error": "the session is mid-turn (busy); nothing was sent"}))
        with self.assertRaises(ConnectionError):
            self.tell(urlopen)
        self.assertEqual(len(sends), 3)

    def test_another_502_is_still_retried(self):
        sends, urlopen = self.door(502, "Bad Gateway")
        with self.assertRaises(ConnectionError):
            self.tell(urlopen)
        self.assertEqual(len(sends), 3)


class MarkInShabbat(unittest.TestCase):
    """2026-12-04/05: requests 1842, 3192 and 3085 were marked 👌 inside Shabbat — a reaction Telegram tells him of. The
    hook reads the clock as `say` does and hands the reason on (DESK_MARK_HELD); the record moves, the mark waits."""
    REC = {"chat_id": -100, "message_id": 7, "state": "done"}

    def test_a_held_mark_is_not_set(self):
        with mock.patch.dict(os.environ, {"DESK_MARK_HELD": "Shabbat until 17:15"}), \
                mock.patch.object(desk, "set_mark") as sm:
            said = desk._mark(dict(self.REC), "bot")
        sm.assert_not_called()
        self.assertEqual(said, "not marked (Shabbat until 17:15)")

    def test_outside_shabbat_the_hook_hands_on_nothing_and_the_mark_is_set(self):
        with mock.patch.dict(os.environ, {"DESK_MARK_HELD": ""}), \
                mock.patch.object(relay_group, "bot_token", return_value="tok"), \
                mock.patch.object(desk, "set_mark") as sm:
            said = desk._mark(dict(self.REC), "bot")
        sm.assert_called_once_with("tok", -100, 7, "💯")
        self.assertEqual(said, "marked 💯")


class Recent(unittest.TestCase):
    """DGO-3143, msg 4173: «המודל פשוט מדבר שטויות ולא שם לב למה שאני אומר». A plain message opens a session of its own
    (msg 4031), so the session is handed the group's last few messages with its own."""

    def test_the_last_messages_before_his_oldest_first_and_without_the_bot(self):
        r = FakeRedis()
        for mid, sender, text in ((10, "ED", "תראה את ההודעה שלי"), (11, "BinaSolutionsAgentBot", "הנה"),
                                  (12, "ED", "ומה עם השנייה?"), (13, "ED", "ואם אני עונה על 12")):
            desk.remember(r, {"chat_id": GROUP, "message_id": mid, "sender": sender, "text": text})
        os.environ["RELAY_BOT_USERNAME"] = "BinaSolutionsAgentBot"
        try:
            got = desk.recent(r, GROUP, 13, 4)
        finally:
            os.environ.pop("RELAY_BOT_USERNAME", None)
        self.assertEqual([m for m, _s, _a, _t in got], [10, 12])      # 13 itself is not context; the bot's is dropped
        self.assertEqual(got[-1][3], "ומה עם השנייה?")                # oldest first, so the newest is last

    def test_the_relays_own_bot_names_leave_it_out_without_the_env(self):
        r = FakeRedis()                                               # the HP: RELAY_BOT_USERNAME unset (DGO-3244)
        for mid, sender, text in ((20, "ED", "שאלה"), (21, "Bina Agent", "תשובה"), (22, "ED", "עוד")):
            desk.remember(r, {"chat_id": GROUP, "message_id": mid, "sender": sender, "text": text})
        got = desk.recent(r, GROUP, 23, bots=("Bina Agent", "BinaSolutionsAgentBot"))
        self.assertEqual([m for m, _s, _a, _t in got], [20, 22])

    def test_nothing_to_show_is_an_empty_list(self):
        self.assertEqual(desk.recent(FakeRedis(), GROUP, 5), [])
        self.assertEqual(desk.recent(FakeRedis(), None, 5), [])

    def test_only_what_he_said_another_members_text_is_never_handed_on(self):
        r = FakeRedis()                                               # the second reader, DGO-3244
        for mid, sender, text in ((30, "ED", "שלי"), (31, "Dana", "של מישהי אחרת"), (32, "ED", "שוב שלי")):
            desk.remember(r, {"chat_id": GROUP, "message_id": mid, "sender": sender, "text": text})
        self.assertEqual([m for m, _s, _a, _t in desk.recent(r, GROUP, 33, sender="ED")], [30, 32])


if __name__ == "__main__":
    unittest.main(verbosity=1)
