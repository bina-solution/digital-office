"""The board's day, for the group's «חדשות הלוח» report (azg-503, DGO-2504): what opened, started, closed or was
cancelled on the office's board in the last 24 hours — counted, and the newest few of each kind by name.

Read from the dashboard's own reading of Plane (http://dashboard/data/state.json → `feed`: {ts, kind, text, ref},
apps/dashboard/feed.py plane_loop), never from Plane itself. So this app holds no Plane key, and the three faults the
second reader found in Examplex's live board news (DGO-2271) cannot happen here:
- no flood after a refused message: it is ONE message a day, through the reports' outbox (reports.py);
- no old item told as new: the dashboard says when each thing happened (`ts`), and only the last 24 hours count;
- no project's text that should not leave: only the project the dashboard was given (DASHBOARD_PLANE_PROJECT), and
  only item names — never a comment.
"""
import os
import time

import language
from reports import RLM, Waits, _get

LRM = chr(0x200E)                   # LEFT-TO-RIGHT MARK: an English line's opening, as RLM opens a Hebrew one
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "http://dashboard").rstrip("/")
#: the owner's own items («בעלים: …» — a password, a hand on a machine, his errands) are counted, never named: the group
#: holds the office's people, not only him (measured on the HP's board 2026-11-25: «בעלים: EXF — sheet price…»)
OWNER_ONLY = "בעלים"  # @i18n-ok: the prefix the item's name is matched by
DAY_S = 24 * 3600
#: the kinds, in the order the owner reads them
KINDS = ("done", "start", "cancel", "open")
#: what the report says, in the DGO's language (DGO-3486, msg 4834): each kind's (the heading of its list, the words of
#: its count); `mark` opens each line
WORDS = {
    "he": {"done": ("נסגרו", "נסגרו %d"), "start": ("התחילו", "התחילו %d"), "cancel": ("בוטלו", "בוטלו %d"),
           "open": ("נפתחו (האחרונים)", "נפתחו %d"), "more": "· ועוד %d",
           "quiet": "📰 הלוח: יום שקט — שום פריט לא נפתח, התחיל או נסגר ב-24 השעות האחרונות.",
           "head": "📰 הלוח ב-24 השעות האחרונות: ",
           "down": "לוח הבקרה לא ענה", "no_feed": "לוח הבקרה ענה בלי רשימת היום", "mark": RLM},
    "en": {"done": ("Closed", "%d closed"), "start": ("Started", "%d started"), "cancel": ("Cancelled", "%d cancelled"),
           "open": ("Opened (latest)", "%d opened"), "more": "· and %d more",
           "quiet": "📰 The board: a quiet day — no item opened, started or closed in the last 24 hours.",
           "head": "📰 The board in the last 24 hours: ",
           "down": "the dashboard did not answer", "no_feed": "the dashboard answered with no list of the day",
           "mark": LRM},
}


def board_report(fetch=None, now=None, limit: int = 5) -> str:
    get = fetch or _get
    now = time.time() if now is None else now
    w = language.words(WORDS)
    mark = w["mark"]
    try:
        doc = get(DASHBOARD_URL + "/data/state.json") or {}
    except Exception as e:  # noqa: BLE001 — no dashboard here, or it is down: the screen says so
        raise Waits(w["down"]) from e
    if not isinstance(doc.get("feed"), list):
        raise Waits(w["no_feed"])
    rows = {k: [] for k in KINDS}
    for e in doc["feed"]:
        try:
            ts = float(e.get("ts") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if isinstance(e, dict) and e.get("ref") and e.get("kind") in rows and 0 <= now - ts <= DAY_S:
            rows[e["kind"]].append((ts, e))
    total = sum(len(v) for v in rows.values())
    if not total:
        return mark + w["quiet"]
    counts = " · ".join(w[k][1] % len(rows[k]) for k in KINDS if rows[k])
    lines = [mark + w["head"] + counts]
    for kind in KINDS:
        items = sorted(rows[kind], key=lambda x: -x[0])
        if not items:
            continue
        lines.append(mark + w[kind][0] + ":")
        named = []
        for _, e in items:
            text = str(e.get("text") or "")
            name = " ".join((text.split(": ", 1)[1] if ": " in text else text).split())   # «נסגר: <name>» → <name>
            if not name.startswith(OWNER_ONLY):
                named.append((name, e))
        for name, e in named[:limit]:
            name = name[:80] + "…" if len(name) > 80 else name
            lines.append(mark + "· %s (%s)" % (name or "…", e.get("ref")))
        if len(items) > min(limit, len(named)):
            lines.append(mark + w["more"] % (len(items) - min(limit, len(named))))
    return "\n".join(lines)
