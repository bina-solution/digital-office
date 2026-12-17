"""dbstats.py — Plane's database keeps its planner's statistics current: ANALYZE after every start, then once a day.

    python3 /app/dbstats.py      # supervisord runs it (supervisor.conf, [program:dbstats]); one ANALYZE, then it exits

WHY (DGO-3095). Measured on the HP, 2026-12-09: one page of DGO's work items through Plane's own list (/api/v1/…/issues/,
any page size) held its database 4.2–5.3 s, and every reader of Plane paid it on every page — the control centre, the
company page, the timeline feed, every agent's `tasks list` — so Plane and its database averaged two thirds of a core
with nobody at a screen (32.7% + 33.0%, 14:23–14:53). The list counts each item's sub-items in a subquery, and the
planner ran that subquery as a scan of `states` for every project, for every item: 43,386 scans for N items, 1.0–1.3
ms an item. Its statistics said `projects` had 2 rows (it had 18) and `states` 81 (105). Autovacuum analyzes a table
again only after 50 changes and a tenth of its rows — a table of 18 projects does not get there in months — and a
database stopped uncleanly (the engine's SIGKILL, a frozen WSL) forgets the changes it had counted. Analyzed, the same
query took 0.26–0.38 s (EXPLAIN ANALYZE before and after, in one transaction, rolled back). The whole database is 13 MB:
an ANALYZE is seconds, once a day.

It runs here, under supervisord, and not as a loop beside postgres in plane-db: there postgres is PID 1, and a stray
child of its container that exits with an error is taken for a crashed backend, which restarts every connection.
Never prints DATABASE_URL, nor an error's text (a connection error can carry the address).
"""
import os
import sys
import time

TRIES = 30           # the database may still be starting with the office: 30 tries, 10 s apart
WAIT_S = 10.0


def main(connect=None, sleep=time.sleep) -> int:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        print("dbstats: no DATABASE_URL — nothing analyzed", flush=True)
        return 0
    if connect is None:
        import psycopg                                  # Plane's own driver, in the image
        connect = psycopg.connect
    t0, last = time.time(), ""
    for _ in range(TRIES):
        try:
            with connect(url, autocommit=True, connect_timeout=10) as conn:
                conn.execute("ANALYZE")
            print(f"dbstats: ANALYZE in {time.time() - t0:.1f}s", flush=True)
            return 0
        except Exception as e:                          # noqa: BLE001 — named by its type only
            last = type(e).__name__
            sleep(WAIT_S)
    print(f"dbstats: ANALYZE failed {TRIES} times ({last}) — the next run tries again", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
