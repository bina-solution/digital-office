#!/usr/bin/env python3
"""The board says the truth about a row (DGO-4430): one nothing measures is never green, one whose number could not be
read is never green, a check that did not run does not hold its row, an empty log proves nothing, and the rows that
stopped being green are told once, and told again only while the notice was not taken.

No DGO is needed: the probes here are handed in or fed from a memo, the commands are stubs or small ones of the shell
(and a git of its own, in a temporary folder), and the readings are kept in a temporary folder.

    python3 apps/azaria/board/test_board.py
"""
import contextlib
import datetime as dt
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402


def row(rid, **more):
    return {"id": rid, "aspect": 1, "he": "משהו נכון", "source": "test", "target": {"max": 0}, **more}


def two_hours_east(case: unittest.TestCase) -> None:
    """This machine's clock two hours east of UTC for one test, with no zone file needed."""
    def back(was=os.environ.get("TZ")):
        os.environ.pop("TZ", None) if was is None else os.environ.update(TZ=was)
        time.tzset()
    case.addCleanup(back)
    os.environ["TZ"] = "IST-2"
    time.tzset()


class Case(unittest.TestCase):
    def swap(self, **stubs):
        """Stubs in place of the board's own readers, for this test."""
        for name, stub in stubs.items():
            self.addCleanup(setattr, board, name, getattr(board, name))
            setattr(board, name, stub)


class Declaration(Case):
    def test_the_rows_of_the_product_are_sound(self):
        doc = board.load()
        self.assertEqual(len(doc["aspects"]), 10)
        self.assertTrue(all(any(r["aspect"] == n for r in doc["rows"]) for n in doc["aspects"]), "an aspect with no row")
        self.assertEqual(set(board.NEEDS), set(board.PROBES) | {board.LATE})
        self.assertLessEqual({kind for kind, _ in board.WORDS}, set(board.PROBES))

    def test_a_row_is_never_green_on_text_nobody_committed_without_a_row_that_says_so(self):
        rows = board.load()["rows"]
        held = [p for r in rows if (r.get("probe") or {}).get("kind") == "uncommitted" for p in r["probe"]["paths"]]
        for r in rows:
            probe = r.get("probe") or {}
            for path in probe["paths"] if probe.get("kind") in ("grep", "longest", "unrun") else []:
                self.assertTrue(any(path == h or path.startswith(h + "/") for h in held),
                                f"{r['id']} reads {path}, and no row says when it is not committed")

    def test_a_row_that_could_never_be_read_is_said_before_anything_is_measured(self):
        grep = {"kind": "grep", "pattern": "x", "paths": ["docs"]}
        doc = {"aspects": {1: "מהות"}, "rows": [
            row("a", probe=grep), row("a", why="x"),                                  # the same id twice
            row("b", aspect=9, why="x"),                                              # no such aspect
            row("c", target={"max": 0, "is": True}, why="x"),                         # two targets
            row("d", probe={"kind": "telepathy"}),                                    # no such probe
            row("e"),                                                                 # neither read nor explained
            row("f", probe=grep, why="x"),                                            # both
            row("g", probe={"kind": "grep", "paths": ["docs"]}),                      # a probe that lacks its words
            row("h", probe={"kind": "qa", "checks": []}),                             # held by no check: that is a `why`
            row("n", probe={"kind": "qa", "apps": ["a"], "checks": ["a/b"]}),         # by an app's checks or by named ones
            row("i", probe={"kind": "desk", "what": "stael"}),                        # a word the reader does not know,
            row("k", probe={"kind": "logs", "container": "c", "since": 1, "pattern": "x", "stat": "maximum"}),
            row("l", probe={"kind": "context", "container": "c", "url": "u", "days": 7, "stat": "mean"}),
            row("m", probe={**grep, "count": "lines"}),                               # in each place that has such words
            row("j", he="", why="x")]}                                                # says nothing
        said = "\n".join(board.faults(doc))
        for word in ("a: the id is used twice", "b: no such aspect", "c: its target", "d: no probe of kind telepathy",
                     "e: a row says how", "f: a row says how", "g: its probe does not say pattern",
                     "h: its probe does not say apps or checks", "n: its probe does not say apps or checks, one of the two",
                     "i: its what is one of stale, unproved",
                     "k: its stat is one of count, median", "l: its stat is one of max, median",
                     "m: its count is one of files", "j: a row says what must be true"):
            self.assertIn(word, said)
        self.assertEqual(len(board.faults(doc)), 14)

    def test_a_file_with_a_wrong_row_is_refused_whole(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rows.yaml"
            path.write_text("aspects: {1: מהות}\nrows:\n  - {id: a, aspect: 1, he: x, source: t, target: {max: 0}}\n",
                            encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "a: a row says how it is read"):
                board.load(path)

    def test_a_list_of_paths_that_holds_a_named_list_is_read_as_one_list(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "rows.yaml"
            path.write_text("both: &both [a, b]\naspects: {1: מהות}\nrows:\n  - {id: a, aspect: 1, he: x, source: t, "
                            "target: {max: 0}, probe: {kind: longest, paths: [*both, c]}}\n", encoding="utf-8")
            self.assertEqual(board.load(path)["rows"][0]["probe"]["paths"], ["a", "b", "c"])


class Reading(unittest.TestCase):
    def read(self, rows, **probes):
        return {r["id"]: r for r in board.read(rows, probes)}

    def test_a_row_nothing_measures_is_never_green(self):
        got = self.read([row("a", why="אין מונה")])
        self.assertEqual((got["a"]["state"], got["a"]["value"], got["a"]["note"]), (board.NONE, None, "אין מונה"))

    def test_a_number_that_could_not_be_read_is_not_a_zero(self):
        def down(p, memo):
            raise board.Unmeasured("Plane לא ענה")
        got = self.read([row("a", probe={"kind": "down"})], down=down)
        self.assertEqual((got["a"]["state"], got["a"]["value"], got["a"]["note"]), (board.NONE, None, "Plane לא ענה"))

    def test_a_probe_that_breaks_is_its_own_row_unmeasured_and_the_others_are_read(self):
        def broken(p, memo):
            return {}["no such key"]
        with contextlib.redirect_stderr(io.StringIO()) as said:
            got = self.read([row("a", probe={"kind": "broken"}), row("b", probe={"kind": "n"})],
                            broken=broken, n=lambda p, memo: (0, ""))
        self.assertEqual((got["a"]["state"], got["a"]["value"]), (board.NONE, None))
        self.assertEqual(got["b"]["state"], board.GREEN)
        self.assertIn("board: a: KeyError", said.getvalue())

    def test_a_row_is_green_only_when_its_number_meets_its_target(self):
        got = self.read([row("zero", probe={"kind": "n", "n": 0}), row("one", probe={"kind": "n", "n": 1}),
                         row("near", target={"max": 0.4}, probe={"kind": "n", "n": 0.404}),
                         row("word", probe={"kind": "n", "n": "0"}),
                         row("flag", target={"max": 1}, probe={"kind": "n", "n": True}),    # a yes is not a count
                         row("is", target={"is": True}, probe={"kind": "n", "n": False}),
                         row("off", target={"is": False}, probe={"kind": "n", "n": True}),
                         row("on", target={"is": True}, probe={"kind": "n", "n": True})],
                        n=lambda p, memo: (p["n"], ""))
        self.assertEqual({k: v["state"] for k, v in got.items()},
                         {"zero": board.GREEN, "one": board.RED, "near": board.RED, "word": board.RED, "flag": board.RED,
                          "is": board.RED, "off": board.RED, "on": board.GREEN})

    def test_the_row_that_counts_the_unmeasured_counts_every_other_one(self):
        def down(p, memo):
            raise board.Unmeasured("x")
        got = self.read([row("all", probe={"kind": board.LATE}), row("a", why="x"), row("b", probe={"kind": "down"}),
                         row("c", probe={"kind": "n"})], down=down, n=lambda p, memo: (0, ""))
        self.assertEqual((got["all"]["value"], got["all"]["state"]), (2, board.RED))


class Commands(Case):
    """What a command printed is read only when it ended well: anything else is no answer, with what it said."""

    def test_a_command_that_failed_hung_or_is_not_here_is_no_answer(self):
        self.swap(office=lambda: types.SimpleNamespace(engine=lambda: None))          # these need no engine
        py = [sys.executable, "-c"]
        self.assertEqual(board.out(py + ["print(7)"]), "7\n")
        with self.assertRaisesRegex(board.Unmeasured, "the last word"):
            board.out(py + ["import sys; print('first\\nthe last word', file=sys.stderr); sys.exit(3)"])
        with self.assertRaisesRegex(board.Unmeasured, "יצא 3"):
            board.out(py + ["import sys; sys.exit(3)"])
        with self.assertRaisesRegex(board.Unmeasured, "לא ענה בתוך"):
            board.out(py + ["import time; time.sleep(5)"], timeout=0.2)
        with self.assertRaisesRegex(board.Unmeasured, "אי אפשר להריץ"):
            board.out(["no-such-command-of-the-board"])
        both = board.out(py + ["import sys; print('a'); print('b', file=sys.stderr)"], both=True)
        self.assertEqual(sorted(both.split()), ["a", "b"])

    def test_an_answer_that_is_not_json_is_no_answer(self):
        self.swap(out=lambda cmd, timeout: '{"a": 1}')
        self.assertEqual(board.said_json(["dgo", "x"]), {"a": 1})
        self.swap(out=lambda cmd, timeout: "starting…")
        with self.assertRaises(board.Unmeasured):
            board.said_json(["dgo", "x"])


class InTime(Case):
    """A reading ends in time, whatever a source does: the rows are read all at once, a source gets what is left of the
    reading, and one that does not answer is its own rows unmeasured (the hour kept no reading for four hours)."""
    HANGS = ["sleep", "30"]

    def setUp(self):
        self.swap(office=lambda: types.SimpleNamespace(engine=lambda: None))          # these need no engine

    def test_a_command_that_does_not_answer_is_ended_with_everything_it_started(self):
        with tempfile.TemporaryDirectory() as d:
            beat, began = Path(d) / "beat", time.monotonic()
            size = lambda: beat.stat().st_size if beat.exists() else 0
            # what the command starts writes ten times a second, ten seconds at most; the command itself only waits
            with self.assertRaisesRegex(board.Unmeasured, "לא ענה בתוך 2 שניות"):
                board.out(["sh", "-c", f"(for n in $(seq 100); do echo . >> '{beat}'; sleep 0.1; done) & sleep 30"], timeout=2)
            self.assertLess(time.monotonic() - began, 10, "it waited for the command, or for what the command started")
            was = size()
            time.sleep(0.6)
            self.assertEqual(size(), was, "what the command started went on after the command was ended")

    def test_reading_what_changed_writes_nothing_to_the_checkout(self):
        """`git status` writes the index again when a file's time moved, under a lock: one that the end of a reading
        cuts in the middle would leave index.lock on the checkout that every writer shares."""
        with tempfile.TemporaryDirectory() as d:
            git = lambda *a: subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                            check=True, capture_output=True)
            (Path(d) / "apps").mkdir()
            (Path(d) / "apps" / "a.py").write_text("1\n")
            git("init", "-q"); git("add", "-A"); git("commit", "-qm", "one")
            os.utime(Path(d) / "apps" / "a.py", (1, 1))             # its time moved, its content did not
            index = (Path(d) / ".git" / "index").read_bytes()
            self.swap(ROOT=Path(d))
            self.assertEqual(board.uncommitted({"paths": ["apps"]}, {}), (0, ""))
            self.assertEqual((Path(d) / ".git" / "index").read_bytes(), index, "the reading wrote the checkout's index")

    def test_a_source_gets_what_is_left_of_the_reading_and_with_nothing_left_it_is_not_asked(self):
        self.swap(UNTIL=time.monotonic() + 1)
        began = time.monotonic()
        with self.assertRaisesRegex(board.Unmeasured, "לא ענה עד סוף הקריאה"):
            board.out(self.HANGS)                           # its own bound is three minutes; the reading has a second
        self.assertLess(time.monotonic() - began, 10)
        self.swap(UNTIL=time.monotonic() - 1)
        with tempfile.TemporaryDirectory() as d:
            for asks in (lambda: board.out(["touch", str(Path(d) / "ran")]), lambda: board.lines_of("dgo")):
                with self.assertRaisesRegex(board.Unmeasured, "הקריאה של הלוח נגמרה לפני שהמקור נשאל"):
                    asks()
            self.assertEqual(os.listdir(d), [], "a source was asked after the reading ended")

    def test_the_rows_are_read_at_once_and_stay_in_their_order(self):
        def slow(p, memo):
            time.sleep(0.5)
            return p["n"], ""
        rows = [row(f"r{n}", probe={"kind": "slow", "n": n}) for n in range(12)]
        began = time.monotonic()
        got = board.read(rows, {"slow": slow})
        self.assertLess(time.monotonic() - began, 3, "the rows waited for each other: one after the other is six seconds")
        self.assertEqual([(r["id"], r["value"]) for r in got], [(f"r{n}", n) for n in range(12)])
        self.assertEqual(board.read([], {"slow": slow}), [], "a board with no rows is read as nothing, not an error")

    def test_a_source_that_several_rows_ask_at_once_is_read_once(self):
        asked = []

        def source():
            asked.append(1)
            time.sleep(0.2)
            return 7
        rows = [row(f"r{n}", target={"max": 7}, probe={"kind": "n"}) for n in range(8)]
        got = board.read(rows, {"n": lambda p, memo: (board.once(memo, "the source", source), "")})
        self.assertEqual((len(asked), {r["state"] for r in got}), (1, {board.GREEN}))

    def test_a_source_that_outlasts_the_reading_is_its_own_rows_unmeasured_and_the_reading_ends(self):
        probes = {"hangs": lambda p, memo: (board.out(["sleep", "120"]), ""), "n": lambda p, memo: (0, ""),
                  "asks": lambda p, memo: (len(board.out(["true"])), "")}
        # more rows hang than any pool of readers would hold: the two that answer are read all the same
        rows = ([row("fast", probe={"kind": "n"})] + [row(f"slow{n}", probe={"kind": "hangs"}) for n in range(20)]
                + [row("after", probe={"kind": "asks"})])
        began = time.monotonic()
        got = {r["id"]: r for r in board.read(rows, probes, within=20)}
        self.assertLess(time.monotonic() - began, 60, "the reading waited for a source past its time")
        self.assertEqual((got["fast"]["state"], got["after"]["state"], {got[f"slow{n}"]["state"] for n in range(20)}),
                         (board.GREEN, board.GREEN, {board.NONE}))
        self.assertRegex(got["slow0"]["note"], "לא ענה עד סוף הקריאה|הקריאה של הלוח נגמרה")
        self.assertEqual(board.UNTIL, float("inf"), "what comes after the reading was left no time of its own")

    def test_a_reading_stopped_by_hand_ends_its_sources_and_asks_no_other(self):
        def stops(p, memo):
            time.sleep(0.5)                                 # the row beside it has its source in flight by now
            raise KeyboardInterrupt
        probes = {"stops": stops, "hangs": lambda p, memo: (board.out(self.HANGS), ""),
                  "late": lambda p, memo: (time.sleep(1.5) or board.out(self.HANGS), "")}
        began = time.monotonic()
        with self.assertRaises(KeyboardInterrupt):
            board.read([row(kind, probe={"kind": kind}) for kind in probes], probes, within=30)
        self.assertLess(time.monotonic() - began, 15, "a source went on to the end of its bound after the reading was stopped")
        self.assertEqual((board.LIVE, board.UNTIL), (set(), float("inf")))

    def test_a_command_that_starts_as_the_reading_is_stopped_is_ended_at_once(self):
        def stopped():                  # asked for between the time the command was given and its start
            board.UNTIL = float("-inf")
        self.swap(UNTIL=time.monotonic() + 60, office=lambda: types.SimpleNamespace(engine=stopped))
        began = time.monotonic()
        with self.assertRaises(board.Unmeasured):
            board.out(self.HANGS, timeout=20)
        self.assertLess(time.monotonic() - began, 10, "it ran to its own bound: the sweep had passed before it started")
        self.assertEqual(board.LIVE, set())


def ago(hours: float) -> str:
    """The time this many hours ago, as qa writes a result's."""
    return f"{board.now() - dt.timedelta(hours=hours):%Y-%m-%dT%H:%M:%SZ}"


class TurnedOff(Case):
    def test_whether_qa_is_off_is_read_from_the_state_of_this_dgo_and_no_state_is_not_off(self):
        with tempfile.TemporaryDirectory() as d:
            self.swap(ROOT=Path(d))
            for text, off in ((None, False), ("apps:\n  qa: { state: disabled, by: user }\n", True),
                              ("apps:\n  qa: { enabled: false }\n", True), ("apps:\n  qa: { state: enabled }\n", False), ("apps:\n  azaria: { state: disabled }\n", False),
                              ("", False), ("apps: [", False)):
                if text is not None:
                    Path(d, "platform.state.yaml").write_text(text, encoding="utf-8")
                self.assertEqual(board.qa_off({}), off, text)
            memo = {}
            board.qa_off(memo)
            Path(d, "platform.state.yaml").write_text("apps:\n  qa: { state: disabled }\n", encoding="utf-8")
            self.assertEqual((board.qa_off(memo), board.qa_off({})), (False, True), "the state was read twice in one reading")
        self.assertIn(board.QA_OFF, board.text({"aspects": {}}, [], off=True).splitlines()[0])
        self.assertNotIn(board.QA_OFF, board.text({"aspects": {}}, []))


class Checks(Case):
    """What `./dgo qa` says about a check decides its row: one that passed within the last day holds it, and the kept
    reading asks qa for the next run."""

    def setUp(self):
        self.swap(qa_off=lambda memo: False)

    def test_with_qa_turned_off_a_check_that_only_waited_is_no_measure_and_a_failure_is_still_one(self):
        ok, late = {"id": "azaria/a", "v": "ok", "at": ago(1)}, {"id": "azaria/b", "v": "ok", "at": ago(board.HOLDS_H + 1)}
        new, bad = {"id": "azaria/c", "v": "new"}, {"id": "azaria/d", "v": "bad", "at": ago(1)}
        shot = lambda c: dict(c, app="azaria", tile="t", moved=False)
        for off in (False, True):
            self.swap(qa_off=lambda memo, off=off: off)
            self.assertEqual(self.qa({"apps": ["azaria"]}, [ok]), (0, "עברו 1"))
            self.assertEqual(self.qa({"apps": ["azaria"]}, [ok, late, new, bad])[0], 3, "a failure hid behind qa being off")
            self.assertEqual(self.qa({"checks": ["azaria/b", "azaria/gone"]}, [late])[0], 2)
        for checks in ([ok, late], [ok, new]):
            with self.assertRaisesRegex(board.Unmeasured, "עברו 1 · לא רצו .* 1 · היישום «אבטחת איכות» כבוי"):
                self.qa({"apps": ["azaria"]}, checks)
        with self.assertRaisesRegex(board.Unmeasured, "כבוי"):
            board.screens({"apps": ["azaria"]}, {"qa": {"b": shot(late)}})
        self.assertEqual(board.screens({"apps": ["azaria"]}, {"qa": {"b": dict(shot(late), moved=True)}})[0], 1)
        self.swap(said_json=lambda cmd: {"data": {"seen": ago(board.HOLDS_H + 1), "apps": []}})
        with self.assertRaisesRegex(board.Unmeasured, "כבוי"):
            board.qa_checks({})

    def known(self, checks):
        return {"qa": {c["id"]: dict(c, app=c["id"].split("/")[0]) for c in checks}}

    def qa(self, probe, checks):
        return board.qa(probe, self.known(checks))

    def asked(self, rows, checks):
        """What `ask_qa` asks qa for, over these rows' probes and these results."""
        said = []
        self.swap(out=lambda cmd, **_: said.append(cmd[1:]) or "")
        board.ask_qa([row(f"r{n}", probe=dict(p, kind="qa")) for n, p in enumerate(rows)], self.known(checks))
        return said

    def test_a_check_that_never_ran_failed_or_passed_too_long_ago_does_not_hold(self):
        checks = [{"id": "azaria/a", "v": "ok", "at": ago(board.HOLDS_H - 1), "due": True, "old": True},   # edited since,
                  {"id": "azaria/b", "v": "new"}, {"id": "azaria/c", "v": "bad", "at": ago(1)},   # and it still holds
                  {"id": "azaria/d", "v": "none", "at": ago(1)}, {"id": "azaria/e", "v": "ok", "at": ago(board.HOLDS_H + 1)},
                  {"id": "azaria/f", "v": "ok"}, {"id": "other/a", "v": "bad", "at": ago(1)}]
        n, said = self.qa({"apps": ["azaria"]}, checks)
        self.assertEqual(n, 5)
        for word in ("עברו 1", "לא רצו אף פעם 1", "נכשלו 1", "לא ניתן להריץ כאן 1", "לא רצו מעל יממה 2"):
            self.assertIn(word, said)

    def test_a_check_the_row_names_and_qa_does_not_know_is_said_as_that(self):
        n, said = self.qa({"checks": ["azaria/a", "azaria/gone"]}, [{"id": "azaria/a", "v": "ok", "at": ago(1)}])
        self.assertEqual((n, "לא קיימות ב־qa 1" in said), (1, True))

    def test_the_next_run_is_asked_for_before_a_check_stops_holding(self):
        self.assertLess(board.ASKED_H + 1, board.HOLDS_H, "a reading comes each hour: the ask must come first")
        fresh, aged = ago(board.ASKED_H - 1), ago(board.ASKED_H + 1)
        checks = [{"id": "azaria/a", "v": "ok", "at": fresh}, {"id": "azaria/b", "v": "ok", "at": aged},
                  {"id": "group/a", "v": "ok", "at": fresh}, {"id": "group/b", "v": "bad", "at": fresh},
                  {"id": "code/a", "v": "ok", "at": fresh}, {"id": "code/b", "v": "none", "at": fresh},
                  {"id": "code/c", "v": "ok", "at": aged}, {"id": "code/d", "v": "bad", "at": fresh},
                  {"id": "other/a", "v": "new"}]
        rows = [{"apps": ["azaria", "group"]}, {"checks": ["azaria/b", "code/a", "code/b", "code/c", "gone/a"]}]
        # an app, whole, when a check of it aged, and no check of it beside it; a named check when it aged or does not
        # hold; nothing else: not what holds, not a failure in an app's own suite, not a name qa does not know
        self.assertEqual(self.asked(rows, checks), [["qa", "ask", "azaria", "code/b", "code/c"]])

    def test_nothing_is_asked_while_everything_holds_and_qa_is_not_read_for_rows_it_does_not_hold(self):
        self.assertEqual(self.asked([{"checks": ["azaria/a"]}], [{"id": "azaria/a", "v": "ok", "at": ago(1)}]), [])
        read = []
        self.swap(said_json=lambda cmd, *a: read.append(cmd) or {})
        board.ask_qa([row("r", probe={"kind": "access"}), row("s", why="x")], {})
        self.assertEqual(read, [])

    def test_an_ask_that_went_wrong_is_said_aside_and_stops_nothing(self):
        """The reading is kept before qa is asked: a silent qa, a refused ask, and a time that is not one or has no zone,
        end as a line."""
        asking = [row("r", probe={"kind": "qa", "checks": ["azaria/a"]})]

        def refused(cmd, **_):
            raise board.Unmeasured("no runner waits here")

        def one(v, at):
            return self.known([{"id": "azaria/a", "v": v, "at": at}])
        self.swap(out=refused)
        for memo, word in (({"qa": board.Unmeasured("qa is silent")}, "qa is silent"),
                           (one("bad", ago(1)), "no runner waits here"),
                           (one("ok", "yesterday"), "yesterday"),
                           (one("ok", "2026-12-28T10:00:00"), "offset-naive")):
            with contextlib.redirect_stderr(io.StringIO()) as said:
                board.ask_qa(asking, memo)
            self.assertIn("asking qa for the next run did not end well", said.getvalue())
            self.assertIn(word, said.getvalue())

    def test_an_app_with_no_check_holds_nothing(self):
        with self.assertRaises(board.Unmeasured):
            self.qa({"apps": ["azaria"]}, [{"id": "other/a", "v": "ok"}])

    def test_a_screen_that_moved_since_a_person_approved_it_is_counted(self):
        at = board.now().isoformat()
        shot = lambda i, **k: {"id": i, "app": "azaria", "tile": i, "v": "ok", "at": at, "moved": False, **k}
        read = lambda *c: board.screens({"apps": ["azaria"]}, {"qa": {x["id"]: x for x in c}})
        self.assertEqual(read(shot("a"), {"id": "t", "app": "azaria", "v": "bad"}), (0, "כמו שאושרו 1"))
        self.assertEqual(read(shot("a", moved=True, v="none"), shot("b", at="2020-01-01T00:00:00Z"), shot("c"))[0], 2)
        with self.assertRaises(board.Unmeasured):
            read({"id": "t", "app": "azaria", "v": "ok"})
        with self.assertRaises(board.Unmeasured):
            read({k: v for k, v in shot("a").items() if k != "moved"})

    def test_what_qa_answers_is_read_by_check_and_another_shape_is_no_answer(self):
        check = {"id": "azaria/a", "v": "ok", "file": "apps/azaria/test_a.py"}
        self.swap(said_json=lambda cmd: {"data": {"apps": [{"id": "azaria", "checks": [check]}]}})
        self.assertEqual(board.qa_checks({}), {"azaria/a": dict(check, app="azaria")})
        self.swap(said_json=lambda cmd: {"apps": []})
        with self.assertRaises(board.Unmeasured):
            board.qa_checks({})

    def test_a_test_file_qa_does_not_know_is_counted(self):
        self.swap(tracked=lambda paths, skip: ["apps/azaria/test_a.py", "apps/azaria/test_b.py", "apps/azaria/a.py",
                                               "scripts/dgo_agent/test_c.py"])
        memo = {"qa": {"azaria/a": {"file": "apps/azaria/test_a.py"}}}
        self.assertEqual(board.unrun({"paths": ["apps/azaria"], "names": ["test_*.py"]}, memo),
                         (2, "apps/azaria: 1 · scripts/dgo_agent: 1"))

    def test_qa_is_asked_for_what_it_keeps_and_when_it_last_looked_is_remembered(self):
        asked, apps = [], [{"id": "azaria", "checks": [{"id": "azaria/a", "v": "ok"}]}]
        looked, ended = ago(3), ago(1)
        for kept, seen in (({"seen": looked, "at": ended}, looked), ({"at": ended}, ended)):      # one says only its end
            self.swap(said_json=lambda cmd, kept=kept: asked.append(cmd[1:]) or {"data": {**kept, "apps": apps}})
            memo = {}
            self.assertEqual(list(board.qa_checks(memo)), ["azaria/a"])
            self.assertEqual(memo[board.QA_SEEN], board.when(seen))
        # another shape is no answer, not a broken board: no time, a time that names no zone, no document
        for wrong in ({"seen": "not a time", "apps": apps}, {"seen": "2026-12-28T10:00:00", "apps": apps}, [apps]):
            self.swap(said_json=lambda cmd, wrong=wrong: {"data": wrong})
            with self.assertRaises(board.Unmeasured):
                board.qa_checks({})
        self.assertEqual(asked, [["qa", "list", "--kept", "--json"]] * 2, "the board had qa count its checks anew")

    def test_a_count_of_qa_holds_for_a_day_and_an_older_one_is_no_measure(self):
        apps = [{"id": "azaria", "checks": [{"id": "azaria/a", "v": "ok"}]}]
        self.swap(said_json=lambda cmd: {"data": {"seen": ago(board.HOLDS_H - 1), "at": ago(1), "apps": apps}})
        self.assertEqual(list(board.qa_checks({})), ["azaria/a"])
        self.swap(said_json=lambda cmd: {"data": {"seen": ago(board.HOLDS_H + 1), "at": ago(1), "apps": apps}})
        with self.assertRaisesRegex(board.Unmeasured, "מעל יממה"):
            board.qa_checks({})

    def test_a_test_file_written_after_qa_last_looked_is_not_judged_yet(self):
        with tempfile.TemporaryDirectory() as d:
            self.swap(ROOT=Path(d), tracked=lambda paths, skip: ["old/test_a.py", "new/test_a.py", "gone/test_a.py"])
            for folder, hours in (("old", 3), ("new", 1)):          # and one that is tracked and not on the disk
                (Path(d) / folder).mkdir()
                (Path(d) / folder / "test_a.py").write_text("")
                at = (board.now() - dt.timedelta(hours=hours)).timestamp()
                os.utime(Path(d) / folder / "test_a.py", (at, at))
            memo = {"qa": {}, board.QA_SEEN: board.now() - dt.timedelta(hours=2)}
            self.assertEqual(board.unrun({"paths": ["."], "names": ["test_*.py"]}, memo),
                             (2, "old: 1 · gone: 1 · עוד לא נספרו ב־qa: 1"))


class Logs(Case):
    """A log is read for its window, each line by its own time. One that begins inside the window proves nothing by
    being empty."""

    def setUp(self):
        self.swap(container=lambda app: f"{app}-test")

    def logs(self, lines, hours_held, stat="count", since=24, pattern=r"took ([0-9.]+) s"):
        """`lines`: (hours ago, text). The log's first line is `hours_held` hours old."""
        held = sorted((f"{board.now() - dt.timedelta(hours=hours):%Y-%m-%dT%H:%M:%S}.000000000Z", text)
                      for hours, text in [(hours_held, "started"), *lines])
        return board.logs({"container": "relay", "since": since, "pattern": pattern, "stat": stat},
                          {("logs", "relay-test"): held})

    def test_lines_are_counted_and_a_log_that_covers_its_window_with_none_is_a_zero(self):
        self.assertEqual(self.logs([(1, "took 1 s"), (2, "took 2 s")], 100), (2, ""))
        self.assertEqual(self.logs([], 100), (0, ""))

    def test_a_line_older_than_the_window_is_not_counted(self):
        self.assertEqual(self.logs([(1, "took 1 s"), (30, "took 2 s")], 100), (1, ""))
        self.assertEqual(self.logs([(1, "took 1 s"), (30, "took 2 s")], 100, since=72), (2, ""))

    def test_an_empty_log_that_begins_inside_its_window_is_not_a_zero(self):
        with self.assertRaises(board.Unmeasured):
            self.logs([], 1)                              # made an hour ago, or cut by its size an hour ago
        self.assertEqual(self.logs([(0.5, "took 1 s")], 1), (1, "היומן מכסה רק שעה אחת מתוך 24"))
        with self.assertRaisesRegex(board.Unmeasured, "היומן ריק"):
            board.logs({"container": "relay", "since": 24, "pattern": "x", "stat": "count"}, {("logs", "relay-test"): []})

    def test_the_median_is_not_rounded_before_it_is_judged(self):
        value, said = self.logs([(1, "took 0.4 s"), (2, "took 0.404 s"), (3, "took 0.5 s")], 100, stat="median")
        self.assertEqual((value, said), (0.404, "3 מדידות"))
        self.assertFalse(board.meets({"max": 0.4}, value))
        self.assertEqual(board.shown(value), "0.404")
        with self.assertRaises(board.Unmeasured):
            self.logs([(1, "nothing of the kind")], 100, stat="median")

    def test_the_log_is_asked_with_its_times_and_its_two_streams_are_put_in_one_order(self):
        asked = []

        def out(cmd, timeout=180, stdin=None, both=False):
            asked.append((cmd, both))
            return "2026-12-27T10:00:02.5Z second\na line with no time\n2026-12-27T10:00:01.5Z first\n"
        self.swap(out=out)
        memo = {}
        n, _ = board.logs({"container": "relay", "since": 10 ** 6, "pattern": "first|second", "stat": "count"}, memo)
        self.assertEqual((n, asked), (2, [(["docker", "logs", "-t", "relay-test"], True)]))
        self.assertEqual(memo[("logs", "relay-test")],
                         [("2026-12-27T10:00:01.5Z", "first"), ("2026-12-27T10:00:02.5Z", "second")])

    def test_a_pattern_meets_each_line_as_the_container_wrote_it(self):
        self.assertEqual(self.logs([(1, "took 1 s"), (2, "it took 2 s")], 100, pattern=r"^took"), (1, ""))
        value, _ = self.logs([(1, "ended after 7 s")], 100, stat="median", pattern=r"([0-9.]+)")
        self.assertEqual(value, 7)                        # the line's own number, not one of docker's time

    def again(self, carried, lines, hours_held, at, pattern=r"took ([0-9.]+) s"):
        """A reading made `at` hours ago, of a log whose first line is `hours_held` hours old, with what was carried."""
        real = dt.datetime.now(dt.timezone.utc)
        self.swap(now=lambda: real - dt.timedelta(hours=at))
        held = sorted((f"{real - dt.timedelta(hours=h):%Y-%m-%dT%H:%M:%S}.000000000Z", text)
                      for h, text in [(hours_held, "started"), *lines])
        return board.logs({"container": "relay", "since": 24, "pattern": pattern, "stat": "count"},
                          {("logs", "relay-test"): held, board.CARRIED: carried})

    def test_what_a_kept_reading_found_outlives_the_container_that_wrote_it(self):
        carried = {}
        self.assertEqual(self.again(carried, [(20, "took 1 s"), (5, "took 2 s"), (4, "a word of a person")], 30, at=3), (2, ""))
        self.assertNotIn("a word of a person", str(carried))        # this pattern's lines, and nothing else of the log
        self.assertEqual(self.again(carried, [(1, "took 3 s")], 2.5, at=0.5), (3, "30 דקות סביב הפעלות מחדש לא נקראו"))
        self.assertEqual(self.again(carried, [(1, "took 3 s")], 2.5, at=0)[0], 3)       # the same line is one line
        path = Path(tempfile.mkdtemp()) / "logs.json"
        board.keep_logs(carried, path)
        self.assertEqual(json.dumps(board.carry(path)), json.dumps(carried))

    def test_a_time_nobody_read_is_not_covered_by_an_older_reading(self):
        carried = {}
        self.again(carried, [(20, "took 1 s")], 30, at=10)
        self.assertEqual(self.again(carried, [(1, "took 3 s")], 5, at=0), (1, "היומן מכסה רק 5 שעות מתוך 24"))

    def test_a_file_of_logs_that_is_broken_is_read_as_none(self):
        path = Path(tempfile.mkdtemp()) / "logs.json"
        self.assertEqual(board.carry(path), {})
        path.write_text('{"k": {"from": 1')
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(board.carry(path), {})


class Sources(Case):
    """The readers of a door, of the group's desk, of «שיח», of Plane and of git, each on an answer handed to it."""

    def test_a_source_that_did_not_answer_is_asked_once_in_a_reading(self):
        asked, memo = [], {}

        def silent():
            asked.append(1)
            raise board.Unmeasured("no answer")
        for _ in range(3):
            with self.assertRaises(board.Unmeasured):
                board.once(memo, "x", silent)
        self.assertEqual((len(asked), board.once(memo, "y", lambda: 7), board.once(memo, "y", lambda: 8)), (1, 7, 7))

    def test_a_door_with_no_declaration_is_counted_and_one_that_does_not_answer_is_not_a_no(self):
        answers = {"a": {"steer": True}, "b": {"steer": False}, "c": None, "d": {"steer": "yes"}}
        self.swap(ask=lambda app, url: answers[app])
        doors = [{"container": app, "port": 1} for app in answers]
        self.assertEqual(board.steer({"doors": doors}, {}), (3, "לא מצהירים: b, c, d"))
        self.assertEqual(board.steer({"doors": doors[:1]}, {}), (0, ""))

        def refused(app, url):
            raise board.Unmeasured("HTTP 401")
        self.swap(ask=refused)
        with self.assertRaisesRegex(board.Unmeasured, "a: HTTP 401"):
            board.steer({"doors": doors}, {})

    def test_what_the_providers_break_of_the_contract_is_counted_and_a_suite_that_did_not_end_is_not_a_zero(self):
        said = {"a": '{"failed": [["x", "1"], ["y", "2"]]}', "b": 'a warning\n{"failed": []}\n', "c": "", "d": '{"error": "x"}'}
        self.swap(container=lambda app: app, out=lambda cmd, stdin=None: said[cmd[3]])
        p = {"suite": "apps/azaria/tools/contract.mjs", "doors": [{"container": app, "port": 1} for app in "ab"]}
        self.assertEqual(board.contract(p, {}), (2, "a: 2"))
        for app in "cd":
            with self.assertRaisesRegex(board.Unmeasured, f"{app}: "):
                board.contract({**p, "doors": [{"container": app, "port": 1}]}, {})

    def test_a_section_that_is_not_live_or_not_there_is_counted_and_a_product_nobody_knows_is_no_zero(self):
        doc = {"kinds": [{"id": "base"}, {"id": "films"}, {"id": "pages"}],
               "products": [{"id": "azaria", "sections": [{"kind": "base", "as": "live"}, {"kind": "films", "as": "draft", "name": {"he": "סרטונים", "en": "Films"}}]}]}
        self.swap(said_json=lambda cmd: doc)
        self.assertEqual(board.sections({"product": "azaria"}, {}), (2, "לא חיים: סרטונים, pages"))
        for other in ({**doc, "products": []}, {**doc, "kinds": []}):
            self.swap(said_json=lambda cmd, other=other: other)
            with self.assertRaises(board.Unmeasured):
                board.sections({"product": "azaria"}, {})

    def test_one_value_of_a_door_and_the_groups_access_are_read_as_they_are_said(self):
        self.swap(ask=lambda app, url: {"ok": False, "tok": 7})
        self.assertEqual(board.fetch({"container": "a", "url": "u", "pick": "ok"}, {}), (False, ""))
        self.assertEqual(board.fetch({"container": "a", "url": "u", "pick": "tok"}, {}), (7, ""))
        self.swap(said_json=lambda cmd: {"only_approved": False, "people": [1, 2]})
        self.assertEqual(board.access({}, {}), (False, "2 מאושרים"))
        self.swap(said_json=lambda cmd: {"only_approved": True, "people": [1]})
        self.assertEqual(board.access({}, {}), (True, "מאושר אחד"))
        self.swap(said_json=lambda cmd: ["no access"])
        with self.assertRaises(board.Unmeasured):
            board.access({}, {})

    def test_a_request_is_stale_after_a_day_with_no_step_and_a_done_one_needs_its_proof(self):
        old = (board.now() - dt.timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        new = board.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        asked = [{"state": "working", "at": old, "updated": old}, {"state": "working", "at": old, "updated": new},
                 {"state": "working", "at": old}, {"state": "done", "at": old, "proof": "https://x"},
                 {"state": "done", "at": old}, {"state": "waiting", "at": old}]
        self.assertEqual(board.desk({"what": "stale"}, {"desk": asked}), (2, "מתוך 6 בקשות"))
        self.assertEqual(board.desk({"what": "unproved"}, {"desk": asked}), (1, "מתוך 6 בקשות"))
        with self.assertRaises(board.Unmeasured):
            board.desk({"what": "stale"}, {"desk": {"error": "no desk"}})

    def test_the_context_is_of_the_conversations_that_came_from_the_group_in_the_window(self):
        at = board.now().timestamp() * 1000
        said = {"sessions": [{"msg": 1, "peak": 100, "updated": at}, {"msg": 2, "peak": 300, "updated": at},
                             {"msg": 3, "peak": 900, "updated": at - 9 * 86400000},   # older than the window
                             {"peak": 5000, "updated": at},                           # not from the group
                             {"msg": 4, "peak": 0, "updated": at}]}                   # never measured
        asked, probe = [], {"container": "siach", "url": "u", "days": 7}
        self.swap(ask=lambda app, url: asked.append((app, url)) or said)
        memo = {}
        self.assertEqual(board.context({**probe, "stat": "median"}, memo), (200, "2 שיחות"))
        self.assertEqual(board.context({**probe, "stat": "max"}, memo), (300, "2 שיחות"))
        self.assertEqual(asked, [("siach", "u")])                                     # asked where the row says, once
        near = {"sessions": [{"msg": 1, "peak": 120000, "updated": at}, {"msg": 2, "peak": 120001, "updated": at}]}
        value, _ = board.context({**probe, "stat": "median"}, {("ask", "siach", "u"): near})
        self.assertFalse(board.meets({"max": 120000}, value), "a median is not cut to a whole number before it is judged")
        with self.assertRaises(board.Unmeasured):
            board.context({**probe, "stat": "max"}, {("ask", "siach", "u"): {"sessions": []}})

    def test_open_items_are_counted_and_a_silent_plane_is_not_a_zero(self):
        asked, bounds = [], []

        def psql(q, timeout):
            asked.append(q)
            bounds.append(timeout)
            return [["53"]] if len(asked) == 1 else []
        self.swap(office=lambda: types.SimpleNamespace(psql=psql), UNTIL=time.monotonic() + 50)
        probe = {"project": "D'GO", "label": "באג", "priority": ["urgent", "high"]}
        self.assertEqual(board.plane(probe, {}), (53, ""))
        self.assertTrue(0 < bounds[0] <= 50, "Plane was given more than what is left of the reading")
        for words in ("not in ('completed', 'cancelled')", "pr.identifier = 'D''GO'", "i.priority in ('urgent', 'high')",
                      "l.name = 'באג'"):
            self.assertIn(words, asked[0])
        with self.assertRaises(board.Unmeasured):
            board.plane(probe, {})

    def test_families_are_every_label_that_begins_so_and_each_is_said(self):
        asked, said = [], [[["3"]], [["הרנס: אמת", "2"], ["הרנס: סירובים", "2"]]]

        def psql(q, timeout):
            asked.append(q)
            return said.pop(0) if said else []
        self.swap(office=lambda: types.SimpleNamespace(psql=psql), UNTIL=time.monotonic() + 50)
        probe = {"project": "DGO", "families": "הרנס:"}
        self.assertEqual(board.plane(probe, {}), (3, "אמת: 2 · סירובים: 2"))
        for q in asked:
            self.assertIn("starts_with(l.name, 'הרנס:')", q)
            self.assertIn("not in ('completed', 'cancelled')", q)
        with self.assertRaises(board.Unmeasured):       # a silent Plane is not «no family is open»
            board.plane(probe, {})
        said.append([["0"]])
        self.assertEqual(board.plane(probe, {}), (0, ""))

    def test_commits_are_counted_from_the_base_to_each_tip(self):
        asked = []

        def out(cmd, timeout=180, stdin=None, both=False):
            asked.append(cmd)
            return {"base..HEAD": "3\n", "HEAD..origin/a": "5\n", "HEAD..origin/b": "0\n"}[cmd[3]]
        self.swap(out=out)
        self.assertEqual(board.ahead({"base": "base", "paths": ["apps/x"]}, {}), (3, ""))
        self.assertEqual(asked[0], ["git", "rev-list", "--count", "base..HEAD", "--", "apps/x"])
        self.assertEqual(board.ahead({"base": "HEAD", "tips": ["origin/a", "origin/b"]}, {}), (5, "a: 5 · b: 0"))

    def test_a_changed_file_a_new_one_and_a_renamed_one_are_each_counted_once(self):
        said = " M apps/a/x.py\0?? apps/a/new.py\0R  apps/b/now.py\0apps/b/before.py\0"
        self.swap(out=lambda cmd, timeout=180, stdin=None, both=False: said)
        self.assertEqual(board.uncommitted({"paths": ["apps"]}, {}), (3, "apps/a: 2 · apps/b: 1"))

    def test_a_path_that_names_no_tracked_file_is_no_answer(self):
        files = {"apps/a": "apps/a/x.py\0apps/a/test_x.py\0", "apps/a/*.py": "apps/a/x.py\0", "gone": ""}
        self.swap(out=lambda cmd, timeout=180, stdin=None, both=False: files[cmd[-1]])
        self.assertEqual(board.tracked(["apps/a", "apps/a/*.py"], ["test_*"]), ["apps/a/x.py"])   # once, and no test
        with self.assertRaisesRegex(board.Unmeasured, "gone"):
            board.tracked(["apps/a", "gone"], [])

    def test_lines_are_counted_or_the_files_that_hold_one_and_a_comment_is_not_code(self):
        text = {"a.py": ["send('x')", "  # send('y') in a comment", "send('z')"], "b.py": ["nothing"], "c.py": ["send(1)"]}
        self.swap(tracked=lambda paths, skip: sorted(text), lines_of=lambda f: text[f])
        self.assertEqual(board.grep({"pattern": "send", "paths": []}, {}), (4, "ב־2 קבצים"))
        self.assertEqual(board.grep({"pattern": "send", "paths": [], "code": True}, {}), (3, "ב־2 קבצים"))
        self.assertEqual(board.grep({"pattern": "send", "paths": [], "count": "files"}, {}), (2, "4 שורות"))
        self.assertEqual(board.grep({"pattern": "z", "paths": []}, {}), (1, "בקובץ אחד"))
        self.assertEqual(board.grep({"pattern": "never", "paths": []}, {}), (0, ""))
        self.assertEqual(board.longest({"paths": []}, {}), (3, "a.py 3 · c.py 1 · b.py 1"))


class Pick(unittest.TestCase):
    def test_one_value_of_an_answer(self):
        doc = {"engines": {"azaria": {"parts": [{"kind": "tools", "tok": 7}, {"kind": "system", "tok": 2064}]}}, "ok": False}
        self.assertEqual(board.pick(doc, "engines.azaria.parts[kind=system].tok"), 2064)
        self.assertIs(board.pick(doc, "ok"), False)                                   # a «no» is an answer
        for gone in ("engines.claude.parts[kind=system].tok", "engines.azaria.parts[0]", "ok.more"):
            with self.assertRaises(board.Unmeasured):
                board.pick(doc, gone)
        with self.assertRaises(board.Unmeasured):
            board.pick({"parts": ["a", "b"]}, "parts[kind=system]")                   # a list of words, not of rows


class Kept(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "board" / "readings.jsonl"
        self.told, self.taken = [], True

    def tell(self, down):
        self.told.append([r["id"] for r in down])
        return self.taken

    def record(self, **states):
        got = [{"id": k, "he": k, "state": v, "value": 0} for k, v in states.items()]
        return [r["id"] for r in board.record(got, board.kept(self.path), self.path, self.tell)]

    def test_the_rows_that_are_down_are_told_when_their_list_changes(self):
        self.assertEqual(self.record(a=board.GREEN, b=board.RED, c=board.GREEN), [])   # the first reading tells nothing
        self.assertEqual(self.record(a=board.RED, b=board.RED, c=board.GREEN), ["a"])
        self.assertEqual(self.record(a=board.RED, b=board.NONE, c=board.GREEN), [])    # still down: not told again
        self.assertEqual(self.told, [["a"]])
        self.assertEqual(self.record(a=board.RED, b=board.RED, c=board.NONE), ["c"])   # green → «אין מדידה» is a fall too
        self.assertEqual(self.told[-1], ["a", "c"])                                    # the notice names every row down
        self.assertEqual(self.record(a=board.GREEN, b=board.RED, c=board.NONE), [])
        self.assertEqual(self.told[-1], ["c"])
        self.assertEqual(self.record(a=board.GREEN, b=board.RED, c=board.GREEN), [])
        self.assertEqual(self.told[-1], [])                                            # none left: the episode is ended
        self.assertEqual(self.record(a=board.GREEN, b=board.RED, c=board.GREEN), [])
        self.assertEqual((len(self.told), len(board.kept(self.path))), (4, 7))        # the same list is told once

    def test_a_notice_that_was_not_taken_is_owed_until_it_is(self):
        self.record(a=board.GREEN)
        self.taken = False
        self.assertEqual(self.record(a=board.RED), ["a"])
        self.assertEqual(self.record(a=board.RED), [])                                 # nothing new fell, and it is told again
        self.taken = True
        self.record(a=board.RED)
        self.record(a=board.RED)                                                       # taken: not told any more
        self.assertEqual(self.told, [["a"], ["a"], ["a"]])

    def test_a_row_taken_off_the_board_while_down_ends_its_episode(self):
        self.record(a=board.GREEN, b=board.GREEN)
        self.assertEqual(self.record(a=board.RED, b=board.GREEN), ["a"])
        self.assertEqual(self.record(b=board.GREEN), [])
        self.assertEqual(self.told, [["a"], []])

    def test_a_write_cut_in_the_middle_costs_its_own_reading_only(self):
        self.record(a=board.GREEN)
        with self.path.open("a", encoding="utf-8") as f:
            f.write('{"at": "2026-12-27T10:00:00Z", "rows": {"a": ["gre')             # cut: no end of line
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertEqual(self.record(a=board.RED), ["a"])
            self.assertEqual(len(board.kept(self.path)), 2)                           # the next one is whole, on its own line
        self.assertIn("is not a reading, passed over", said.getvalue())

    def test_a_line_that_is_not_a_reading_is_passed_over(self):
        self.record(a=board.GREEN)
        at = '"at": "2026-12-27T10:00:00Z"'
        with self.path.open("a", encoding="utf-8") as f:
            f.write("\n".join(['null', '{}', '[1]', '{%s, "rows": []}' % at, '{"rows": {}}', '{"at": 5, "rows": {}}',
                               '{"at": "yesterday", "rows": {}}', '{%s, "rows": {"a": null}}' % at,
                               '{%s, "rows": {"a": []}}' % at, '{%s, "rows": {}, "down": 3}' % at]) + "\n")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            readings = board.kept(self.path)
            self.assertEqual(len(readings), 1)
            self.assertEqual(said.getvalue().count("is not a reading, passed over"), 10)
            tomorrow = board.now().astimezone().date() + dt.timedelta(days=1)
            self.assertEqual(board.green_before(readings, tomorrow), {"a": 1})         # no reader of them meets one
            self.assertEqual(self.record(a=board.RED), ["a"])

    def test_green_days_are_counted_by_the_last_reading_of_each_day_up_to_yesterday(self):
        days = [("2026-12-25T10:00:00Z", board.GREEN), ("2026-12-26T08:00:00Z", board.RED),
                ("2026-12-26T12:00:00Z", board.GREEN), ("2026-12-27T10:00:00Z", board.GREEN)]
        readings = [{"at": at, "rows": {"a": [state, 0], "b": [board.RED, 1]}} for at, state in days]
        today = dt.date(2026, 12, 28)
        self.assertEqual(board.green_before(readings, today), {"a": 3})
        self.assertEqual(board.green_before(readings, dt.date(2026, 12, 27))["a"], 2)   # today is the reading in hand
        late = {"at": "2026-12-27T11:00:00Z", "rows": {"a": [board.RED, 1]}}
        self.assertEqual(board.green_before(readings + [late], today)["a"], 0)
        self.assertEqual(board.green_before([readings[0], readings[3]], today)["a"], 1)  # a day nobody read ends the count
        self.assertEqual(board.green_before(readings, dt.date(2027, 1, 8))["a"], 0)     # a week nobody read is not green
        self.assertEqual(board.green_before([], today), {})

    def test_a_day_is_this_machines_day(self):
        two_hours_east(self)
        readings = [{"at": "2026-12-26T10:00:00Z", "rows": {"a": [board.RED, 1]}},
                    {"at": "2026-12-26T22:30:00Z", "rows": {"a": [board.GREEN, 0]}}]   # half past midnight of the 27th
        self.assertEqual(board.green_before(readings, dt.date(2026, 12, 28))["a"], 1)


class Told(Case):
    """The board's one notice on the DGO's notice board: the rows that are down, and its end."""

    def test_the_notice_names_the_rows_that_are_down_and_ends_when_none_is(self):
        posted = []

        def out(cmd, timeout=180, stdin=None, both=False):
            posted.append((cmd, json.loads(stdin)))
            return ""
        self.swap(out=out, container=lambda app: f"{app}-test")
        self.assertIs(board.notice([dict(row("a"), value=3, state=board.RED)]), True)
        self.assertIs(board.notice([]), True)
        (cmd, down), (_, over) = posted
        self.assertEqual(cmd[:4], ["docker", "exec", "-i", "notifications-test"])
        self.assertEqual((down["source"], down["source_id"], down["level"], "meta" in down),
                         ("azaria", "board", "warning", False))
        self.assertIn("משהו נכון (3)", down["body"])
        self.assertEqual((over["source"], over["source_id"], over["meta"]), ("azaria", "board", {"state": "resolved"}))

    def test_a_notice_the_notice_board_did_not_take_is_said_as_not_taken(self):
        def out(cmd, timeout=180, stdin=None, both=False):
            raise board.Unmeasured("no such container")
        self.swap(out=out, container=lambda app: f"{app}-test")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            self.assertIs(board.notice([]), False)
        self.assertIn("did not take the notice", said.getvalue())


class Verb(Case):
    """`dgo azaria board`: a plain read keeps nothing, tells no one and asks qa for nothing."""

    def board(self, *argv, state=board.GREEN, before=()):
        """→ (the readings each `record` was handed, what was printed). `self.asks`: the rows qa was asked about."""
        recorded, self.asks = [], []

        def read(rows, memo):
            memo["qa"] = "what qa answered the reading"
            return [dict(row("a"), value=0, state=state, note="")]
        self.swap(carry=dict, keep_logs=lambda carried: None, qa_off=lambda memo: False,      # never the office's own files
                  load=lambda: {"aspects": {1: "מהות"}, "rows": []}, kept=lambda: list(before), read=read,
                  record=lambda got, readings: recorded.append(readings),
                  ask_qa=lambda rows, memo: self.asks.append((rows, memo)))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.assertEqual(board.main(list(argv)), 0)
        return recorded, said.getvalue()

    def test_only_record_keeps_the_reading_after_the_ones_kept_before_it_and_asks_qa(self):
        earlier = {"at": "2026-12-20T10:00:00Z", "rows": {"a": [board.GREEN, 0]}}
        self.assertEqual((self.board(before=[earlier])[0], self.asks), ([], []))
        self.assertEqual(self.board("--record", before=[earlier])[0], [[earlier]])
        self.assertEqual(self.asks, [([], {board.CARRIED: {}, "qa": "what qa answered the reading"})])      # asked over what was read: once
        rows = json.loads(self.board("--json")[1])["rows"]
        self.assertEqual((rows[0]["id"], rows[0]["days_green"]), ("a", 1))            # green now: its first green day
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.board("--aspect", "9")

    def test_a_kept_reading_fits_in_the_time_the_hour_gives_the_board(self):
        # its sources, its notice and its question to qa, and twenty seconds to start and to keep: the hour's measure
        # ends a board that goes on past its time, and then nothing is kept
        self.assertLessEqual(board.READ_S + board.TELL_S + board.ASK_S + 20, board.office().BOARD_S)

    def test_a_rows_green_days_are_the_days_before_and_today_by_this_machines_day(self):
        two_hours_east(self)
        self.swap(now=lambda: dt.datetime(2026, 12, 27, 22, 30, tzinfo=dt.timezone.utc))    # half past midnight here
        before = [{"at": "2026-12-27T10:00:00Z", "rows": {"a": [board.GREEN, 0]}}]

        def days(**how):
            return json.loads(self.board("--json", before=before, **how)[1])["rows"][0]["days_green"]
        self.assertEqual(days(), 2)                           # yesterday, which is still today in UTC, and today
        self.assertEqual(days(state=board.RED), 0)            # a row not green now has no green days


class Said(unittest.TestCase):
    def test_the_board_names_each_row_its_number_and_its_target(self):
        doc = {"aspects": {1: "מהות", 2: "יכולות"}}
        got = [dict(row("a"), value=3, state=board.RED, note="3 שורות"),
               dict(row("b", aspect=2), value=None, state=board.NONE, note="אין מונה"),
               dict(row("c", aspect=2, target={"is": True}), value=False, state=board.RED, note="")]
        said = board.text(doc, got)
        self.assertIn("ירוקות 0 מתוך 3 · אדומות 2 · אין מדידה 1", said)
        self.assertIn("1. מהות: 0 מתוך 1 ירוקות", said)
        self.assertIn("אדום · משהו נכון · 3 (היעד: עד 0) · 3 שורות", said)
        self.assertIn("אין מדידה · משהו נכון · אין מונה", said)
        self.assertIn("אדום · משהו נכון · לא (היעד: כן)", said)
        self.assertNotIn("יכולות", board.text(doc, got, only=1))

    def test_an_aspect_is_complete_only_after_a_week_of_green_on_every_row(self):
        doc = {"aspects": {1: "מהות"}}
        week = [dict(row("a"), value=0, state=board.GREEN, note="", days_green=7),
                dict(row("b"), value=0, state=board.GREEN, note="", days_green=7)]
        self.assertIn("2 מתוך 2 ירוקות · הושלמה", board.text(doc, week))
        week[1]["days_green"] = 6
        self.assertNotIn("הושלמה", board.text(doc, week))

    def test_a_value_is_shown_as_a_person_reads_it(self):
        self.assertEqual([board.shown(v) for v in (None, True, False, 1500, 9.0, 0.404, 120000.5, "ready")],
                         ["", "כן", "לא", "1,500", "9", "0.404", "120,000.5", "ready"])
        self.assertEqual((board.counted(1, "שיחה אחת", "שיחות"), board.counted(3, "שיחה אחת", "שיחות")),
                         ("שיחה אחת", "3 שיחות"))


if __name__ == "__main__":
    unittest.main()
