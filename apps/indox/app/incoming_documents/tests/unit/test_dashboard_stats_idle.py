"""The dashboard-stats refresher slows when nothing is dirty and nobody looks, and a dashboard read wakes it (DGO-2219).

Measured on an idle office: the 1 s tick asked the database for the instances' list and each instance's dirty rows
every second, for nobody. Now: after `_DASH_STATS_IDLE_AFTER` clean passes in a row it waits `_DASH_STATS_IDLE_S`;
a kick (GET /dashboard/stats) brings the next pass at once; a dirty table keeps the 1 s tick; a database that does
not answer keeps its own backoff, which a kick does not shorten. The transport is a stand-in; no database.
"""
import threading
import time

import incoming_documents.api as api


class Transport:
    def __init__(self):
        self.selects, self.dirty, self.fail = 0, False, False

    def select(self, **kw):
        if self.fail:
            raise ConnectionError("no database")
        self.selects += 1
        return [{"doc_table": "incoming_documents", "dirty": self.dirty}]


def run(monkeypatch, transport, body):
    monkeypatch.setattr(api, "_sync_transport", lambda: transport)
    monkeypatch.setattr(api, "_dashboard_stats_known_tables", lambda: ["incoming_documents"])
    monkeypatch.setattr(api, "_stats_target_schemas", lambda t: [("", "public")])
    monkeypatch.setattr(api, "_compute_dashboard_stats_payload", lambda t, table: {})
    monkeypatch.setattr(api, "_dashboard_stats_write", lambda *a: None)
    monkeypatch.setattr(api, "_DASH_STATS_TICK_S", 0.01)
    monkeypatch.setattr(api, "_DASH_STATS_IDLE_AFTER", 3)
    monkeypatch.setattr(api, "_DASH_STATS_IDLE_S", 5.0)
    monkeypatch.setattr(api, "_DASH_STATS_MIN_INTERVAL", 0.0)
    monkeypatch.setattr(api, "_DASH_STATS_BACKOFF_S", 5.0)
    api._dash_stats_wake.clear()
    stop = threading.Event()
    t = threading.Thread(target=api._dashboard_stats_loop, args=(stop,), daemon=True)
    t.start()
    try:
        body(stop)
    finally:
        stop.set()
        api._dash_stats_wake.set()             # the loop sees the stop at once
        t.join(timeout=2)
        api._dash_stats_wake.clear()


def test_clean_passes_slow_down_and_a_read_wakes_it(monkeypatch):
    tr = Transport()

    def body(stop):
        time.sleep(0.3)
        settled = tr.selects
        assert 3 <= settled <= 5, f"the loop did not slow after three clean passes ({settled})"
        time.sleep(0.3)
        assert tr.selects == settled, "an idle loop kept asking"
        api._dash_stats_kick()
        time.sleep(0.1)
        assert tr.selects > settled, "a dashboard read did not wake the refresher"

    run(monkeypatch, tr, body)


def test_a_dirty_table_keeps_the_one_second_tick(monkeypatch):
    tr = Transport()
    tr.dirty = True

    def body(stop):
        time.sleep(0.3)
        assert tr.selects >= 10, f"dirty work was slowed down ({tr.selects} passes in 0.3 s)"

    run(monkeypatch, tr, body)


def test_a_kick_does_not_shorten_the_backoff_of_a_database_away(monkeypatch):
    tr = Transport()
    tr.fail = True

    def body(stop):
        time.sleep(0.05)
        api._dash_stats_kick()
        time.sleep(0.1)
        tr.fail = False
        time.sleep(0.1)
        assert tr.selects == 0, "a kick broke the backoff of a database that does not answer"

    run(monkeypatch, tr, body)
