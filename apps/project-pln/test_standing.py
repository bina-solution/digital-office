"""test_standing.py — what moves and what only says it does (standing.py, msg 9428), no network and no database.

    python3 apps/project-pln/test_standing.py
"""
import importlib.util
import io
import json
import os
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DAY = 86400
NOW = 1_798_500_000


def load(name):
    spec = importlib.util.spec_from_file_location(name + "_under_test", os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.dict(os.environ, {"PLANE_WORKSPACE": "bina"}):
        spec.loader.exec_module(mod)
    return mod


def row(key, n, days, priority="none", owner=False):
    return (key, n, "name %d" % n, priority, float(NOW - days * DAY), owner, None)


ROWS = [row("DGO", 1, 0.5), row("DGO", 2, 3), row("DGO", 3, 40), row("DGO", 4, 5, "urgent"), row("DGO", 5, 2.9), row("BS", 6, 9, "high"),
        row("BS", 7, 90, "urgent", owner=True), (None,) * 6 + (58,)]


class Conn:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def execute(self, sql, args):
        self.asked.append((sql, args))
        return self

    def fetchall(self):
        return self.rows


class Count(unittest.TestCase):
    def test_what_stands_what_moved_and_the_most_urgent_first(self):
        got = load("standing").count(ROWS, NOW)
        self.assertEqual({k: got[k] for k in ("started", "standing", "moved", "done", "owner")},
                         {"started": 7, "standing": 4, "moved": 1, "done": 58, "owner": 1}, "three days to the second is standing")
        self.assertEqual([(i["ref"], i["days"]) for i in got["oldest"]], [("DGO-4", 5), ("BS-6", 9), ("DGO-3", 40), ("DGO-2", 3)],
                         "what waits on the owner is never named as work that stopped")
        self.assertEqual(got["projects"], [{"key": "DGO", "started": 5, "standing": 3}, {"key": "BS", "started": 2, "standing": 1}])

    def test_a_board_with_nothing_on_it(self):
        got = load("standing").count([(None,) * 6 + (0,)], NOW)
        self.assertEqual((got["started"], got["standing"], got["done"], got["oldest"], got["projects"]), (0, 0, 0, [], []))


class Answer(unittest.TestCase):
    def test_one_question_a_minute_and_a_failure_is_not_kept(self):
        mod, conn, clock = load("standing"), Conn(ROWS), [NOW]
        ask = lambda: mod.answer(lambda: conn, "bina", lambda: clock[0])                                  # noqa: E731
        self.assertEqual(ask(), ask())
        self.assertEqual(len(conn.asked), 1)
        self.assertEqual(conn.asked[0][1], {"ws": "bina", "owner": "בעלים", "day": NOW - DAY})
        clock[0] += 61
        ask()
        self.assertEqual(len(conn.asked), 2)
        clock[0] += 61
        with self.assertRaises(OSError):
            mod.answer(mock.Mock(side_effect=OSError("away")), "bina", lambda: clock[0])
        ask()
        self.assertEqual(len(conn.asked), 3, "the next one asks again")


class Route(unittest.TestCase):
    def get(self, spans, path):
        h = spans.Handler.__new__(spans.Handler)
        h.path, h.headers, h.wfile, h.request_version, h.requestline, h.client_address = path, {}, io.BytesIO(), "HTTP/1.1", "GET", ("x", 1)
        h.do_GET()
        head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
        return int(head.split()[1]), body

    def test_the_feed_gives_it_and_a_failure_says_its_type_only(self):
        spans = load("spans")
        spans.standing = load("standing")
        with mock.patch.object(spans, "_reader", lambda: Conn(ROWS)):
            code, body = self.get(spans, "/timeline/standing")
        self.assertEqual((code, json.loads(body)["standing"] >= 4), (200, True))
        spans.standing._last.clear()
        with mock.patch.object(spans, "_reader", side_effect=OSError("postgres://user:secret@db")), mock.patch.object(spans, "log"):
            code, body = self.get(spans, "/timeline/standing")
        self.assertEqual((code, json.loads(body)), (503, {"error": "OSError"}))
        spans.standing = None
        self.assertEqual(self.get(spans, "/timeline/standing")[0], 404, "an image without the module")


if __name__ == "__main__":
    unittest.main()
