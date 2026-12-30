"""The stopped sessions (stops.py, DGO-3646) — what a stop is, its item, the line on it, the list and the resume.

    python3 -m unittest apps/bina-claude/test_stops.py

What these hold, on the shapes measured on the HP 2026-12-17/18: a session cut by the account's limit (its transcript's
error line, or the app's record naming the limit) and one killed mid-turn (its last line a tool's call or a tool's
answer) are stops; a turn that ended, the owner's own stop, a scheduled run, an archived session, one the door says is in
a turn or waits, and one whose transcript moved in the last ten minutes are not. Every account's records are read, the
signed-in one's only with the door's word. Its item is the title's, else the one its first words name at least twice
(the group's brief cites DGO-2753 once in every session). One line on the item per stop, never twice, never for a stop
from before the office watched, at most three tries; the resume opens a new session from the transcript, is refused
while the signed-in account is the one the limit cut, and is never offered again.
"""
import contextlib
import datetime as dt
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).parent
UTC = dt.timezone.utc


def load():
    loader = importlib.machinery.SourceFileLoader("bina_claude_stops", str(HERE / "stops.py"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


S = load()

OLD = "0aaaaaa1-0001-4001-8001-000000000001"       # the account cut on 2026-12-17
NOW_ACCT = "0aaaaaa2-0002-4002-8002-000000000002"  # the one signed in after the switch
ORG = "0aaaaaa3-0003-4003-8003-000000000003"


def user(text, uuid="u1", ts="2026-12-17T22:50:00.000Z"):
    return {"type": "user", "uuid": uuid, "timestamp": ts, "isSidechain": False,
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def call(name="Bash", tid="toolu_1", uuid="a1", ts="2026-12-17T22:59:18.136Z"):
    return {"type": "assistant", "uuid": uuid, "timestamp": ts, "isSidechain": False,
            "message": {"role": "assistant", "stop_reason": "tool_use",
                        "content": [{"type": "tool_use", "id": tid, "name": name, "input": {"command": "git log -3"}}]}}


def answer(tid="toolu_1", uuid="r1", ts="2026-12-17T23:07:34.878Z"):
    """9deff16c's last line: a tool's answer, and nothing after it (the app restarted at 23:07, exit 137)."""
    return {"type": "user", "uuid": uuid, "timestamp": ts, "isSidechain": False,
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}


def said(text="Done.", uuid="a2", ts="2026-12-17T23:00:00.000Z"):
    return {"type": "assistant", "uuid": uuid, "timestamp": ts, "isSidechain": False,
            "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}


def cut(uuid="38620cd1", ts="2026-12-17T23:26:42.631Z", text="You've hit your weekly limit · resets Dec 23, 6am (UTC)"):
    """85db2907's last line (the release), trimmed to what matters."""
    return {"type": "assistant", "uuid": uuid, "timestamp": ts, "isSidechain": False, "isApiErrorMessage": True,
            "apiError": "usage_limit_reached",
            "message": {"role": "assistant", "stop_reason": "stop_sequence", "content": [{"type": "text", "text": text}]}}


BOOK = [{"type": "last-prompt"}, {"type": "cost-state"}]   # the app's bookkeeping after the last line


class StopOf(unittest.TestCase):
    def test_the_weekly_cut_is_a_limit_with_its_reset(self):
        s = S.stop_of([user("go"), call(), answer(), cut()] + BOOK)
        self.assertEqual((s["kind"], s["key"], s["reset"]), ("limit", "38620cd1", dt.datetime(2026, 12, 23, 6, tzinfo=UTC)))

    def test_the_apps_record_names_the_limit_the_transcript_has_not(self):
        rec = {"error": "You've hit your weekly limit · resets Dec 23, 6am (UTC)", "errorAt": 1797550016299}
        s = S.stop_of([user("go"), said(ts="2026-12-17T23:20:00.000Z")], rec)
        self.assertEqual((s["kind"], s["reset"]), ("limit", dt.datetime(2026, 12, 23, 6, tzinfo=UTC)))
        old = {"error": rec["error"], "errorAt": 1797000000000}          # an error the session went on past
        self.assertIsNone(S.stop_of([user("go"), said(ts="2026-12-17T23:20:00.000Z")], old))

    def test_killed_after_a_tools_answer_and_in_a_tools_call(self):
        s = S.stop_of([user("go"), call("Edit"), answer()] + BOOK)
        self.assertEqual((s["kind"], s["key"], s["step"]), ("killed", "r1", "after the answer of Edit"))
        s = S.stop_of([user("go"), call("mcp__ccd_turn__wrap_up")] + BOOK)
        self.assertEqual((s["kind"], s["step"]), ("killed", "in its call to mcp__ccd_turn__wrap_up"))

    def test_an_ended_turn_the_owners_stop_and_a_waiting_message_are_no_stop(self):
        self.assertIsNone(S.stop_of([user("go"), call(), answer(), said()] + BOOK))
        self.assertIsNone(S.stop_of([user("go"), call(), user("[Request interrupted by user for tool use]")]))
        self.assertIsNone(S.stop_of([said(), user("one more thing")]))
        self.assertIsNone(S.stop_of(BOOK))


class ItemOf(unittest.TestCase):
    GROUP = ("You are Azaria («עזריה», always masculine in Hebrew), the office's agent … by writing a new message, "
             "which is always a session of its own (DGO-2753, msg 4031). This session is that message's own.")

    def test_the_title_then_a_brief_that_names_its_item_again(self):
        self.assertEqual(S.item_of("DGO-3546 and DGO-3600 release"), "DGO-3546")
        brief = ("opened by lane-1 for msg 5763 (DGO-3643). ONE item: DGO-3646. `tasks show DGO-3646` … Closes: DGO-3646")
        self.assertEqual(S.item_of(brief, 2), "DGO-3646", "named most, not first")

    def test_the_groups_one_citation_is_no_item(self):
        self.assertIsNone(S.item_of(self.GROUP, 2))
        self.assertIsNone(S.item_of("<system-reminder>DGO-2758 DGO-2758</system-reminder> hello", 1))
        self.assertIsNone(S.item_of("UTF-8 and ISO-8601", 1))


class Home:
    """A fake app home: every account's records and the transcripts, all quiet for an hour unless said."""

    def __init__(self, root):
        self.root = root
        self.desk = os.path.join(root, "desk")
        self.state = os.path.join(root, "state")
        os.makedirs(self.state)
        self.proj = os.path.join(self.desk, ".claude/projects/-home-owner-MyDGO")
        os.makedirs(self.proj)

    def session(self, sid, cli, acct, lines, title="", age=3600, **rec):
        d = os.path.join(self.desk, ".config/Claude/claude-code-sessions", acct, ORG)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % sid), "w") as fh:
            json.dump(dict({"sessionId": sid, "cliSessionId": cli, "title": title, "isArchived": False}, **rec), fh)
        tr = os.path.join(self.proj, "%s.jsonl" % cli)
        with open(tr, "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
        os.utime(tr, (time.time() - age, time.time() - age))
        return tr

    def where(self):
        return {"desk": self.desk, "state": self.state, "token": "", "adapter": "http://127.0.0.1:1",
                "log": os.path.join(self.state, "stops.log"), "snap": os.path.join(self.state, "stopped.json"),
                "cancels": os.path.join(self.state, "cancels.jsonl")}


def recent(ts_offset=0):
    """A timestamp within the week (the stops' window), ts_offset seconds from an hour ago."""
    return (dt.datetime.now(UTC) - dt.timedelta(seconds=3600 - ts_offset)).isoformat().replace("+00:00", "Z")


class Rounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.h = Home(self.tmp.name)
        self.w = self.h.where()
        t = recent()
        # the old account: the release, cut at the weekly limit; a worker killed mid-turn; a turn that ended
        # its title names no item in the shared shape («DGO-3520/3510»: a «/» after it reads as a path); its brief does
        self.h.session("local_ccbe18ca", "85db2907-12aa", OLD,
                       [user("Release owner of DGO-3520 … `tasks show DGO-3520` … Closes: DGO-3520", ts=t), cut(ts=t)] + BOOK,
                       title="DGO-3520/3510 release mechanism")
        self.h.session("local_aed49b4a", "9deff16c-e253", OLD, [user("go", ts=t), call(ts=t), answer(ts=t)] + BOOK,
                       title="DGO-3546 and DGO-3600 release")
        self.h.session("local_done0001", "d0d0d0d0-0000", OLD, [user("go", ts=t), said(ts=t)], title="DGO-1 done")
        # the signed-in account: one killed (idle now), one in a turn, one killed whose transcript moved 2 min ago
        self.h.session("local_95bdcc2d", "95bdcc2d-1111", NOW_ACCT, [user(ItemOf.GROUP, ts=t), call(ts=t), answer(ts=t)],
                       title="דיגיטלית לשכה CI/CD בדיקה")
        self.h.session("local_running1", "aaaa1111-2222", NOW_ACCT, [user("go", ts=t), call(ts=t)], title="DGO-7 busy")
        self.h.session("local_fresh001", "bbbb1111-2222", NOW_ACCT, [user("go", ts=t), call(ts=t)], title="DGO-8",
                       age=120)
        # never stops: the owner's stop, a scheduled run, an archived one
        self.h.session("local_owner001", "cccc1111-2222", NOW_ACCT, [user("go", ts=t), call(ts=t)], title="DGO-9",
                       interruptedAwaitingPerson=True)
        self.h.session("local_task0001", "dddd1111-2222", NOW_ACCT, [user("go", ts=t), call(ts=t)], title="DGO-10",
                       scheduledTaskId="shabbat")
        self.h.session("local_arch0001", "eeee1111-2222", NOW_ACCT, [user("go", ts=t), call(ts=t)], title="DGO-11",
                       isArchived=True)
        self.listed = {"local_95bdcc2d": {"id": "local_95bdcc2d"}, "local_running1": {"id": "local_running1", "running": True},
                       "local_fresh001": {"id": "local_fresh001"}, "local_owner001": {"id": "local_owner001"},
                       "local_task0001": {"id": "local_task0001"}, "local_arch0001": {"id": "local_arch0001"}}
        self.comments = []
        self.ok = True
        self.patches = [patch.object(S, "door", lambda w: self.listed),
                        patch.object(S, "comment", lambda item, text, timeout=60: (self.comments.append((item, text)) or
                                                                                   (self.ok, "commented on %s" % item)))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def stops(self):
        return {s["session"]: s for s in S.gather(self.w, time.time())[0]}

    def test_every_accounts_stops_and_only_those(self):
        got = self.stops()
        self.assertEqual(set(got), {"local_ccbe18ca", "local_aed49b4a", "local_95bdcc2d"})
        self.assertEqual((got["local_ccbe18ca"]["kind"], got["local_ccbe18ca"]["signed_in"], got["local_ccbe18ca"]["item"]),
                         ("limit", False, "DGO-3520"))
        self.assertEqual((got["local_aed49b4a"]["kind"], got["local_aed49b4a"]["item"]), ("killed", "DGO-3546"))
        self.assertEqual((got["local_95bdcc2d"]["signed_in"], got["local_95bdcc2d"]["item"]), (True, None),
                         "the group's citation of DGO-2753 is no item")

    def interrupted(self, sid, ts, by="hung", cancelled=True, began=-2, at=3, **rec):
        """A session whose last line is the app's interruption, and the door's line on it (none when `by` is None)."""
        self.h.session(sid, sid[6:] + "-cli", NOW_ACCT, [user("go", ts=ts), call(ts=ts), answer(ts=ts),
                       user("[Request interrupted by user for tool use]", uuid="i-" + sid, ts=ts)], title="DGO-77 " + sid, **rec)
        self.listed[sid] = {"id": sid}
        if by:
            t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
            line = {"began": (t + dt.timedelta(seconds=began)).isoformat(), "at": (t + dt.timedelta(seconds=at)).isoformat(),
                    "session": sid, "by": by, "cancelled": cancelled}
            with open(self.w["cancels"], "a") as fh:
                fh.write(json.dumps(line) + "\nnot json\n")

    def test_a_stop_the_office_pressed_is_a_stop_and_a_persons_is_not(self):
        t = recent()                                                                     # DGO-3796
        self.interrupted("local_hung", t)
        self.interrupted("local_ques", t, by="question", interruptedAwaitingPerson=True)
        self.interrupted("local_mayb", t, by="yield", cancelled=None)                    # its answer was lost: may have been
        self.interrupted("local_pers", t, by=None)
        self.interrupted("local_door", t, by="door")
        self.interrupted("local_refu", t, by="refused")
        self.interrupted("local_none", t, cancelled=False)
        self.interrupted("local_othr", t, began=-900, at=-890)                           # an older one: this is a person's
        got = {k: v for k, v in self.stops().items() if v["kind"] == "stopped"}
        self.assertEqual({k: v["step"] for k, v in got.items()},
                         {"local_hung": "hung", "local_ques": "question", "local_mayb": "yield"})
        self.assertEqual(set(self.stops()) - set(got), {"local_ccbe18ca", "local_aed49b4a", "local_95bdcc2d"})
        self.assertIn("הלשכה עצרה אותו", S.item_line(got["local_hung"]))
        self.assertIn("stopped by the office", S.brief(got["local_ques"]))

    def test_a_door_that_cannot_say_says_nothing(self):
        with patch.object(S, "door", lambda w: None):
            self.assertEqual(S.gather(self.w, time.time()), ([], False))

    def test_a_session_the_door_missed_is_left_for_the_next_round(self):
        del self.listed["local_95bdcc2d"]
        self.assertNotIn("local_95bdcc2d", self.stops())

    def test_a_killed_process_whose_busy_file_stayed_is_a_stop(self):
        # 2026-12-18: one `claude` killed while the app ran on kept its «busy» file, and the door said running for
        # minutes after the app recorded «exited with code 137» — the door's process_gone says it is no turn
        self.listed["local_running1"]["process_gone"] = True
        got = self.stops()
        self.assertEqual((got["local_running1"]["kind"], got["local_running1"]["item"]), ("killed", "DGO-7"))
        self.listed["local_running1"]["waiting_for"] = "the owner"
        self.assertIn("local_running1", self.stops(), "a dead process asks nothing either")
        del self.listed["local_running1"]["process_gone"]
        self.assertNotIn("local_running1", self.stops(), "a live process in a turn is never a stop")

    def test_a_process_the_app_recorded_as_exited_is_a_stop_before_the_door_knows(self):
        # the app's own record says so after the transcript's last line, while an adapter not yet restarted still
        # says running from the file the process left (the proof session of DGO-3680, 2026-12-18)
        def record(error, error_at_ago):
            self.h.session("local_running1", "aaaa1111-2222", NOW_ACCT, [user("go", ts=recent()), call(ts=recent())],
                           title="DGO-7 busy", error=error, errorAt=int((time.time() - error_at_ago) * 1000))
        record("Claude Code process exited with code 137", 3000)
        self.assertEqual(self.stops()["local_running1"]["kind"], "killed")
        record("Claude Code process exited with code 137", 4000)
        self.assertNotIn("local_running1", self.stops(), "an exit before its last line: a turn began since")
        record("some other error", 3000)
        self.assertNotIn("local_running1", self.stops(), "only an exit says the process is gone")

    def round(self, apply=True):
        with contextlib.redirect_stdout(io.StringIO()):
            return S.main(["round"] + (["--apply"] if apply else []))

    def test_the_first_round_writes_nothing_of_what_stopped_before_it(self):
        with patch.object(S, "where", lambda: self.w):
            self.assertEqual(self.round(), 0)
            self.assertEqual(self.comments, [], "stops from before the office watched are listed, never written")
            snap = json.load(open(self.w["snap"]))
            self.assertEqual(set(snap["stopped"]), {"local_ccbe18ca", "local_aed49b4a", "local_95bdcc2d"})

    def test_a_new_stop_is_written_once_on_its_item_with_its_transcript(self):
        with patch.object(S, "where", lambda: self.w):
            with open(self.w["log"], "w") as fh:          # the office watched since a day ago
                fh.write(json.dumps({"at": (dt.datetime.now(UTC) - dt.timedelta(days=1)).isoformat(), "op": "start"}) + "\n")
            self.assertEqual(self.round(), 0)
            items = sorted(i for i, _ in self.comments)
            self.assertEqual(items, ["DGO-3520", "DGO-3546"], "no item, no line: 95bdcc2d is listed only")
            text = dict(self.comments)["DGO-3546"]
            for part in ("local_aed49b4a", "9deff16c-e253", "נהרג באמצע צעד", "./dgo bina-claude resume 9deff16c",
                         "בחשבון Claude הקודם"):
                self.assertIn(part, text)
            # the cut's text says «resets Dec 23, 6am» with no year: the year is the next Dec 23 after the stop, which moves
            # with the clock (a test that pinned 2026 went red on 12-24, the day after that Dec 23: DGO-3646)
            self.assertRegex(dict(self.comments)["DGO-3520"], r"מגבלת השימוש של חשבון Claude \(מתאפסת ב-20\d\d-12-23 06:00Z\)")
            self.round()
            self.assertEqual(len(self.comments), 2, "never twice")

    def test_an_items_line_is_in_the_dgos_language_by_the_doors_own_rule(self):
        """DGO-4835: an English DGO's Plane refused every one of them. Judged by project-pln's own kept_language."""
        spec = importlib.util.spec_from_file_location("kept", str(HERE.parent / "project-pln" / "kept_language.py"))
        kept = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kept)
        at = dt.datetime(2026, 12, 30, 11, 25, tzinfo=UTC)
        base = {"session": "local_42d32a1b", "cli": "9deff16c-e253", "title": "בדיקה של הדלת אחרי השדרוג של היום",
                "account": OLD, "at": at, "reset": at, "rate": None, "text": "You've hit your weekly limit"}
        kinds = [dict(base, kind="limit", signed_in=True), dict(base, kind="limit", signed_in=True, rate="five_hour"),
                 dict(base, kind="stopped", step="hung", signed_in=False),
                 dict(base, kind="killed", step="after the answer of Bash", signed_in=False)]
        for lang, other in (("en", "he"), ("he", "en")):
            with patch.dict(os.environ, {"DGO_LANGUAGE": lang}):
                for line in [S.item_line(s) for s in kinds] + [S.resumed_line(kinds[0], "local_new", q) for q in (0, 1)]:
                    self.assertFalse(kept.foreign(line, lang), line)
                    self.assertTrue(kept.foreign(line, other), "the rule does tell them apart: " + line)
                    self.assertIn("local_42d32a1b", line)

    def test_the_language_is_the_one_the_dgo_declares(self):
        with tempfile.TemporaryDirectory() as d, patch.object(S, "office", lambda: d), \
                patch.dict(os.environ, {"DGO_LANGUAGE": ""}):
            self.assertEqual(S.language(), "he", "nothing declared")
            os.makedirs(os.path.join(d, ".generated", "registry"))
            with open(os.path.join(d, ".generated", "registry", "locale.json"), "w") as fh:
                json.dump({"active": "en"}, fh)
            self.assertEqual(S.language(), "en")

    def test_a_line_its_item_refuses_is_tried_three_times(self):
        self.ok = False
        with patch.object(S, "where", lambda: self.w):
            with open(self.w["log"], "w") as fh:
                fh.write(json.dumps({"at": (dt.datetime.now(UTC) - dt.timedelta(days=1)).isoformat(), "op": "start"}) + "\n")
            for _ in range(5):
                self.round()
            self.assertEqual(len(self.comments), 2 * S.WRITE_TRIES)

    def test_a_dry_round_writes_nothing(self):
        with patch.object(S, "where", lambda: self.w):
            self.round(apply=False)
        self.assertEqual((self.comments, os.path.exists(self.w["log"]), os.path.exists(self.w["snap"])), ([], False, False))

    def resume(self, *args):
        out = io.StringIO()
        with patch.object(S, "where", lambda: self.w), contextlib.redirect_stdout(out):
            rc = S.main(["resume", *args, "--json"])
        return rc, json.loads(out.getvalue().strip().splitlines()[-1])

    def test_resume_opens_a_new_session_from_the_transcript_once(self):
        posted = []
        with patch.object(S, "call", lambda w, m, p, body=None, timeout=60: posted.append((m, p, body)) or
                          (201, {"id": "local_new00001"})):
            rc, j = self.resume("9deff16c")
            self.assertEqual((rc, j["code"], j["session"], j["item"]), (0, "started", "local_new00001", "DGO-3546"))
            (m, p, body), = posted
            self.assertEqual((m, p), ("POST", "/v1/sessions"))
            for part in ("DGO-3546 — resume of the Claude session", "9deff16c-e253.jsonl", "the previous Claude account",
                         "./dgo project-pln tasks show DGO-3546 --body --comments", "Bash git log -3"):
                self.assertIn(part, body["text"])
            self.assertLessEqual(len(body["text"]), S.BRIEF_MOST)
            self.assertIn("local_new00001", self.comments[-1][1], "the resume is written on its item")
            rc, j = self.resume("9deff16c")
            self.assertEqual((rc, j["code"], j["session"]), (3, "resumed", "local_new00001"), "never offered again")
        out = io.StringIO()
        with patch.object(S, "where", lambda: self.w), contextlib.redirect_stdout(out):
            S.main(["list", "--json"])
        self.assertNotIn("local_aed49b4a", out.getvalue(), "a resumed stop leaves the list")

    def test_resume_is_refused_while_the_signed_in_account_is_the_one_cut(self):
        t = recent()
        self.h.session("local_cutnow01", "ffff1111-2222", NOW_ACCT, [user("go", ts=t), cut(ts=t)], title="DGO-12")
        self.listed["local_cutnow01"] = {"id": "local_cutnow01"}
        with patch.object(S, "call", lambda *a, **k: self.fail("nothing is posted")):
            rc, j = self.resume("ffff1111")
        self.assertEqual((rc, j["code"]), (3, "account-out"))

    def test_an_unknown_id_is_not_stopped(self):
        rc, j = self.resume("12345678")
        self.assertEqual((rc, j["code"]), (4, "not-stopped"))

    # ── the second reader's findings, each held ─────────────────────────────────────────────────────────────────────
    def test_a_cut_the_waker_wakes_is_written_but_never_said_stopped(self):
        """A 5-hour cut of the signed-in account goes on by itself (wake-cut): said stopped, its promise would end at
        the hour and its request go to a second worker before the waker's."""
        t = recent()
        five = cut(text="You've hit your session limit · resets 5:10am (Asia/Jerusalem)", ts=t)
        self.h.session("local_cut5h001", "abab1111-2222", NOW_ACCT, [user("go", ts=t), five], title="DGO-13 work")
        self.listed["local_cut5h001"] = {"id": "local_cut5h001"}
        s = self.stops()["local_cut5h001"]
        self.assertTrue(S.wakes(s))
        self.assertIn("wake-cut יעיר אותו לבד", S.item_line(s))
        with patch.object(S, "where", lambda: self.w):
            self.round()
        self.assertNotIn("local_cut5h001", json.load(open(self.w["snap"]))["stopped"])
        self.assertIn("local_95bdcc2d", json.load(open(self.w["snap"]))["stopped"])

    def test_a_door_that_did_not_answer_leaves_the_last_snapshot(self):
        with patch.object(S, "where", lambda: self.w):
            self.round()
            before = open(self.w["snap"]).read()
            with patch.object(S, "door", lambda w: None):
                self.round()
        self.assertEqual(open(self.w["snap"]).read(), before)

    def test_a_round_killed_mid_comment_never_writes_it_again_and_an_outbox_write_counts(self):
        with patch.object(S, "where", lambda: self.w):
            with open(self.w["log"], "w") as fh:
                fh.write(json.dumps({"at": (dt.datetime.now(UTC) - dt.timedelta(days=1)).isoformat(), "op": "start"}) + "\n")
            stops = S.gather(self.w, time.time())[0]
            S.note(self.w, "writing", next(s for s in stops if s["item"] == "DGO-3546"))   # the round died here
            with patch.object(S, "comment", lambda item, text, timeout=60: (self.comments.append((item, text)) or
                                                                           (True, "נשמרה בתור, תישלח כשהקונסול יענה"))):
                self.round()
                self.round()
        self.assertEqual([i for i, _ in self.comments], ["DGO-3520"], "the one under way is not written again; a kept "
                                                                       "write (exit 0, no «commented») is not retried")

    def test_a_resume_that_got_no_answer_is_never_sent_twice_and_a_refused_one_is(self):
        def timeout(*a, **k):
            raise TimeoutError("timed out")
        with patch.object(S, "call", timeout):
            rc, j = self.resume("9deff16c")
        self.assertEqual((rc, j["code"]), (1, "maybe"))
        with patch.object(S, "call", lambda *a, **k: self.fail("a second start")):
            rc, j = self.resume("9deff16c")
        self.assertEqual((rc, j["code"]), (3, "resumed"), "it may have started: never a second one without --again")

        import urllib.error
        def refused(*a, **k):
            raise urllib.error.HTTPError("u", 409, "x", {}, io.BytesIO(b'{"code":"locked"}'))
        with patch.object(S, "call", refused):
            rc, j = self.resume("85db2907")
        self.assertEqual(j["code"], "locked")
        with patch.object(S, "call", lambda *a, **k: (201, {"id": "local_new00002"})):
            rc, j = self.resume("85db2907")
        self.assertEqual((rc, j["session"]), (0, "local_new00002"), "the door took nothing: it may be resumed")

    def test_no_resume_while_another_session_says_the_account_is_out(self):
        t = recent()
        week = cut(ts=t, text="You've hit your weekly limit · resets Dec 23, 2099, 6am (UTC)")
        week["apiErrorParams"] = {"rate_limit_info": {"resetsAt": 4102466400, "rateLimitType": "seven_day"}}
        self.h.session("local_week0001", "acac1111-2222", NOW_ACCT, [user("go", ts=t), week], title="DGO-14")
        self.listed["local_week0001"] = {"id": "local_week0001"}
        with patch.object(S, "call", lambda *a, **k: self.fail("nothing is posted")):
            rc, j = self.resume("9deff16c")
        self.assertEqual((rc, j["code"]), (3, "account-out"), "a killed one too: the account it would run in is out")

    def test_signed_out_the_door_lists_every_account_and_none_is_signed_in(self):
        self.listed.update({"local_ccbe18ca": {"id": "local_ccbe18ca"}, "local_aed49b4a": {"id": "local_aed49b4a"}})
        got = self.stops()
        self.assertEqual({k: v["signed_in"] for k, v in got.items()},
                         {"local_ccbe18ca": False, "local_aed49b4a": False, "local_95bdcc2d": False})
        self.listed["local_aed49b4a"]["running"] = True
        self.assertNotIn("local_aed49b4a", self.stops(), "listed and in a turn: never a stop, whatever its account")


if __name__ == "__main__":
    unittest.main()
