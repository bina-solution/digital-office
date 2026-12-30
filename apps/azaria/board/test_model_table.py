#!/usr/bin/env python3
"""How each model does in the group is read off the relay's own lines, a message once by its end, and a model that does
worse than the week before is named (DGO-3360). The lines here are the relay's, as it wrote them on the HP on 2026-12-29.

    python3 apps/azaria/board/test_model_table.py
"""
import datetime as dt
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board  # noqa: E402
import model_table as t  # noqa: E402

NOW = dt.datetime(2026, 12, 29, 20, 0, tzinfo=dt.timezone.utc)
M = "claude/claude-opus-5-6"


def line(hours, msg, rest, name=M):
    """A line of the relay's log `hours` ago, as the board holds it: (docker's stamp, the line)."""
    at = NOW - dt.timedelta(hours=hours)
    return f"{at:%Y-%m-%dT%H:%M:%S}.000000000Z", f"[route] {at:%Y-%m-%dT%H:%M:%SZ} msg {msg}: «@{name}» {rest}"


def opened(hours, msg, first=3.0, model=M):
    return line(hours, msg, f"opened by {model} through Azaria's app: its first word {first:.2f} s after the route began, "
                            f"the reply msg {msg + 1} at 4.36 s")


def answered(hours, msg, model=M, name=M, minutes=5):
    return [line(hours + minutes / 60, msg, f"→ {model}, session local_1 (the office's default: kept)", name),
            line(hours, msg, f"→ {model}: answer (msg {msg + 1})", name)]


class Ends(unittest.TestCase):
    def test_a_message_counts_once_by_its_end(self):
        got = t.ends([opened(2, 1), *answered(1, 1, minutes=30)])
        self.assertEqual({k: got["1"][k] for k in ("model", "first", "took", "ok")},
                         {"model": M, "first": 3.0, "took": 3600.0, "ok": True})       # from its first line, the opening's
        nothing = [line(1, 2, f"→ {M} ended its turn with nothing said (done), session local_1 — said, handed to nobody (msg 4613)"),
                   line(1, 2, f"→ {M}: empty (msg 9421)")]
        self.assertIs(t.ends([opened(2, 2), *nothing])["2"]["ok"], False)              # two lines of one end: one failure
        self.assertIs(t.ends(nothing + answered(0.5, 2, minutes=1))["2"]["ok"], True)  # answered at a second attempt

    def test_open_stopped_and_unknown_are_nobodys_failure(self):
        still = line(1, 3, f"→ {M} after 180 min, session local_1 — NOT stopped: its turn still works and is followed")
        self.assertIsNone(re.search(t.LINES, still[1]))
        self.assertEqual(t.ends([opened(2, 3)]), {})
        stopped = [line(1, 4, f"→ {M} was stopped by a person, session local_1 — said, handed to nobody"),
                   line(1, 4, f"→ {M}: stopped (msg 5)")]
        self.assertEqual(t.ends([opened(2, 4), *stopped]), {})
        self.assertEqual(t.ends([line(1, 5, "broke (timed out)", name="nobody")]), {})     # whose it was is not known
        self.assertEqual(t.ends([line(1, 6, "broke (timed out)")])["6"]["model"], M)

    def test_an_end_whose_start_is_not_in_the_log_has_no_time(self):
        self.assertIsNone(t.ends([line(1, 7, f"→ {M}: answer (msg 8)")])["7"]["took"])

    def test_a_local_models_name_keeps_its_colon(self):
        self.assertEqual(t.ends(answered(1, 8, model="ollama/gemma4:12b", name="gemma"))["8"]["model"], "ollama/gemma4:12b")

    def test_every_line_the_table_reads_is_a_line_the_board_keeps(self):
        for one in [opened(1, 1), *answered(1, 1), line(1, 1, f"→ {M} refused: 429 limit — said so, handed to nobody"),
                    line(1, 1, f"→ {M}: its turn was cut before it finished (idle), session local_1"),
                    line(1, 1, f"→ {M} continues the session of msg 9393 (local_1)"), line(1, 1, "broke (timed out)"),
                    line(1, 1, "— timed out; said so, and it stays open on the desk (DGO-3538)")]:
            self.assertRegex(one[1], t.LINES)


class Weeks(unittest.TestCase):
    def rows(self, now, before, **more):
        """`now`, `before`: (answered, not answered) messages in each week."""
        n, lines = 0, []
        for (good, bad), hours in ((now, 10), (before, 200)):
            for k in range(good + bad):
                n += 10
                lines.append(opened(hours + 1, n, more.get("first", 3.0) if hours == 10 else 3.0))
                lines += answered(hours, n) if k < good else [line(hours, n, f"→ {M}: empty (msg 1)")]
        return t.table(sorted(lines), NOW)

    def test_a_model_that_answers_less_or_slower_is_named(self):
        (row,) = self.rows((8, 2), (10, 0))
        self.assertEqual((row["now"]["answered"], row["now"]["asked"], row["worse"]), (8, 10, ["answered"]))
        self.assertEqual(self.rows((10, 0), (8, 2))[0]["worse"], [])
        self.assertEqual(self.rows((10, 0), (10, 0), first=5.0)[0]["worse"], ["first_s"])
        self.assertIn("ירד: עונה פחות", t.text(self.rows((8, 2), (10, 0))))

    def test_too_few_messages_say_nothing(self):
        (row,) = self.rows((0, 4), (10, 0))
        self.assertEqual((t.compared(row), row["worse"]), (False, []))

    def test_the_row_is_unmeasured_until_two_weeks_can_be_compared(self):
        was = board.container, board.now
        self.addCleanup(lambda: (setattr(board, "container", was[0]), setattr(board, "now", was[1])))
        board.container, board.now = (lambda app: "relay-test"), (lambda: NOW)

        def read(lines):
            memo = {("logs", "relay-test"): sorted(lines)}
            return board.models({"container": "relay"}, memo), memo[board.TABLE]
        this = [x for n in range(6) for x in [opened(11, n * 10), *answered(10, n * 10)]]
        last = [x for n in range(6) for x in [opened(301, 500 + n * 10), *answered(300, 500 + n * 10)]]
        with self.assertRaisesRegex(board.Unmeasured, "הטבלה נאספת: מודל אחד, 6 הודעות השבוע"):
            read(this)
        (value, said), table = read(this + last)
        self.assertEqual((value, table[0]["before"]["asked"]), (0, 6))
        self.assertIn("הושוו מודל אחד", said)


if __name__ == "__main__":
    unittest.main()
