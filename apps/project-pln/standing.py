"""standing.py — which work moves and which only says it does (msg 9428; the «king» of DGO-3111).

    GET /timeline/standing   →   {"at": <unix_s>, "days": 3, "started": …, "standing": …, "moved": …, "done": …,
                                  "projects": [{"key", "started", "standing"}], "oldest": [{"ref", "name", "days"}]}

An item «in progress» stands when nobody said a word on it for `DAYS` days: no change, no comment, and none on an item under it
either, so an umbrella whose parts move is not called stuck. What waits on the owner (the label `OWNER`) is not work that stopped:
it is in `started` and never in `standing`, and `owner` says how many. Measured on the HP when he asked (2026-12-29): 358 items were in progress and 225 of them had
not moved for three days, while nothing in the office said so.

`moved` are the items in progress that somebody touched in the last day, `done` the ones that reached «done» in it, by Plane's own
record of the move: `completed_at` is written again on every save of a done item (scripts/progress.py). The items are the ones
Plane's own list gives (spans.py, `_ITEMS`): no draft, none archived, none of an archived project.

One read-only question to Plane's tables, kept `KEEP_S` seconds. Who reads it: the group's daily report «work»
(apps/azaria-group/relay/reports.py).
"""
import os
import threading
import time

DAYS = float(os.environ.get("PLANE_STANDING_DAYS") or 3)
KEEP_S = 60
OLDEST = 5
OWNER = "בעלים"                                            # as book.py: the label of what waits on the owner of the DGO
PATH = "/timeline/standing"

_SQL = """WITH i AS MATERIALIZED (
  SELECT i.id, i.parent_id, i.sequence_id, i.name, i.priority, i.created_at, i.state_id, p.identifier AS key, s."group" AS grp
  FROM issues i JOIN projects p ON p.id = i.project_id JOIN workspaces w ON w.id = i.workspace_id JOIN states s ON s.id = i.state_id
  WHERE w.slug = %(ws)s AND i.deleted_at IS NULL AND i.archived_at IS NULL AND NOT i.is_draft AND p.archived_at IS NULL AND p.deleted_at IS NULL),
live AS (SELECT * FROM i WHERE grp = 'started'),
near AS (SELECT id AS top, id FROM live UNION ALL SELECT l.id, c.id FROM live l JOIN issues c ON c.parent_id = l.id AND c.deleted_at IS NULL),
said AS (
  SELECT a.issue_id AS id, max(a.created_at) AS at FROM issue_activities a WHERE a.issue_id IN (SELECT id FROM near) AND a.deleted_at IS NULL GROUP BY 1
  UNION ALL SELECT c.issue_id, max(c.created_at) FROM issue_comments c WHERE c.issue_id IN (SELECT id FROM near) AND c.deleted_at IS NULL GROUP BY 1
  UNION ALL SELECT x.id, x.created_at FROM issues x WHERE x.id IN (SELECT id FROM near)),
word AS (SELECT n.top, max(said.at) AS at FROM near n JOIN said ON said.id = n.id GROUP BY n.top)
SELECT l.key, l.sequence_id, l.name, l.priority, extract(epoch FROM word.at)::float8,
  EXISTS (SELECT 1 FROM issue_labels t JOIN labels b ON b.id = t.label_id WHERE t.issue_id = l.id AND t.deleted_at IS NULL
    AND b.deleted_at IS NULL AND b.name = %(owner)s), NULL::bigint
FROM live l JOIN word ON word.top = l.id
UNION ALL
SELECT NULL, NULL, NULL, NULL, NULL, NULL, count(DISTINCT i.id) FROM issue_activities a JOIN i ON i.id = a.issue_id AND i.state_id = a.new_identifier
  WHERE a.created_at >= to_timestamp(%(day)s) AND a.deleted_at IS NULL AND a.field = 'state' AND i.grp = 'completed'"""

_WEIGHT = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def count(rows: list, now: float, days: float = DAYS) -> dict:
    """The answer, of the rows `_SQL` gives. The oldest are the most urgent first, and of one urgency the longest silent."""
    done = sum(int(r[6]) for r in rows if r[0] is None)
    items = [r for r in rows if r[0] is not None]
    waits = [r for r in items if r[5]]
    work = [r for r in items if not r[5]]
    still = [r for r in work if now - r[4] >= days * 86400]
    per: dict = {}
    for r in items:
        one = per.setdefault(r[0], {"key": r[0], "started": 0, "standing": 0})
        one["started"] += 1
        one["standing"] += not r[5] and now - r[4] >= days * 86400
    still.sort(key=lambda r: (_WEIGHT.get(r[3], 4), r[4]))
    return {"at": int(now), "days": days, "started": len(items), "standing": len(still), "owner": len(waits), "done": done,
            "moved": sum(now - r[4] < 86400 for r in items),
            "projects": sorted(per.values(), key=lambda p: (-p["standing"], -p["started"], p["key"])),
            "oldest": [{"ref": "%s-%s" % (r[0], r[1]), "name": r[2] or "", "days": int((now - r[4]) // 86400)} for r in still[:OLDEST]]}


_lock = threading.Lock()
_last: dict = {}


def answer(reader, ws: str, clock=time.time) -> dict:
    """What stands now. `reader()` is a session with Plane's tables that can write nothing (spans.py, `_reader`)."""
    with _lock:                                            # one question at a time: who comes during it gets its answer
        now = clock()
        if not _last or not 0 <= now - _last["at"] < KEEP_S:
            with reader() as conn:
                rows = conn.execute(_SQL, {"ws": ws, "owner": OWNER, "day": now - 86400}).fetchall()
            got = count(rows, now)
            _last.clear()
            _last.update(got)
        return dict(_last)
