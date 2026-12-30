"""checks/sessions and the span fold — the arithmetic behind «זמן באתר» and «מבקרים ייחודיים».

Run: python3 -m pytest test_sessions.py   (or `python3 test_sessions.py`)
"""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
import pathlib
import sys

HERE = pathlib.Path(__file__).parent


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


sessions = _load("sessions", HERE / "checks" / "sessions.py")
visits = _load("visits", HERE / "checks" / "visits.py")


def _line(ts, ip, ua="Mozilla/5.0", u="/"):
    # the office's own log format: nginx's server clock, ISO 8601 with an offset
    iso = datetime.fromtimestamp(ts, timezone.utc).isoformat()
    return json.dumps({"t": iso, "ip": ip, "m": "GET", "u": u, "s": 200, "b": 10,
                       "r": "", "a": ua})


def test_key_is_stable_and_per_site():
    a = sessions.key_for("bina", "93.184.216.4")
    assert a == sessions.key_for("bina", "93.184.216.4")
    assert a != sessions.key_for("other", "93.184.216.4")
    assert "93.184.216.4" not in a and len(a) == 16


def test_two_requests_are_one_stay():
    t = sessions.Tracker()
    assert t.span("s", "k", 1000) is None
    assert t.span("s", "k", 1300) is None
    closed = t.span("s", "k", 1300 + sessions.SESSION_GAP + 1)
    assert closed == {"site_id": "s", "started": 1000, "last": 1300, "secs": 300, "hits": 2}


def test_a_gap_longer_than_the_session_ends_it():
    t = sessions.Tracker()
    t.span("s", "k", 1000)
    closed = t.span("s", "k", 1000 + sessions.SESSION_GAP + 5)
    assert closed["secs"] == 0 and closed["hits"] == 1        # a bounce, closed on the way in


def test_sweep_counts_a_bounce_without_waiting_for_the_visitor():
    t = sessions.Tracker()
    t.span("s", "k", 1000)
    assert t.sweep(1000 + sessions.SESSION_GAP) == []          # not quiet long enough yet
    closed = t.sweep(1000 + sessions.SESSION_GAP + 1)
    assert closed and closed[0]["hits"] == 1 and len(t) == 0


def test_a_batch_span_is_not_cut_in_two():
    """The log's hourly fold hands both ends: a stay that crossed the fold keeps its full length."""
    t = sessions.Tracker()
    assert t.span("s", "k", 1000, 1180, 3) is None
    closed = t.span("s", "k", 5000, 5100, 1)
    assert closed["started"] == 1000 and closed["last"] == 1180 and closed["secs"] == 180
    assert closed["hits"] == 3


def test_memory_is_bounded():
    t = sessions.Tracker(max_open=10)
    for i in range(50):
        t.span("s", f"k{i}", 1000 + i)
    assert len(t) <= 10


def test_aggregate_reports_each_address_once_per_hour_with_its_span():
    lines = [_line(1000, "1.1.1.1"), _line(1180, "1.1.1.1"), _line(1100, "93.184.216.11"),
             _line(1200, "93.184.216.15", ua="Googlebot/2.1")]
    agg = visits.aggregate(lines)
    hour = list(agg["hours"].values())[0]
    assert hour["hits"] == 4 and hour["bots"] == 1 and hour["uniques"] == 2
    spans = {s["ip"]: s for s in agg["spans"]}
    assert spans["1.1.1.1"]["first"] == 1000 and spans["1.1.1.1"]["last"] == 1180
    assert spans["1.1.1.1"]["hits"] == 2
    assert "93.184.216.15" not in spans                              # a bot is a hit, never a stay


if __name__ == "__main__":
    failed = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"ok   {name}")
            except AssertionError as e:
                failed += 1
                print(f"FAIL {name}: {e}")
    raise SystemExit(1 if failed else 0)
