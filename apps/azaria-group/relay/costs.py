#!/usr/bin/env python3
"""costs — what a request cost: the sessions of its lanes, and the session's cost when it took it (DGO-3507, msg 5002).

The harness's cost-meter plugin folds the money a session has spent (`costMeter`); the desk is told only the
request. A lane KEEPS one session across requests (lanes.py: «ONE SESSION PER LANE, KEPT»), so a request's cost is
the DELTA of its session's cost: between the moment the lane took the request and the moment it handed the session
to its next request (`until`), or now while it still carries it.

STORAGE. `dgo:desk:costs` — request key («chat:msg») → [{session, base, at, until?}] in USD. Its own hash, so the
relay never rewrites a record the answerer edits; it renews the desk's TTL.
"""
import json
import time

COSTS = "dgo:desk:costs"
#: as long as the desk keeps its record (desk.py) — a closed request still answers «what did it cost»
TTL = 60 * 24 * 3600
#: A lane session that runs on Claude Desktop (bina-claude's `local_…`; Azaria's own are `session-…`). Its door says no
#: money — the office's subscription, not a price per request — so the request is said to run through Claude, never
#: priced from tokens (DGO-3507, measured 2026-12-16: every lane on Claude left its request with no cost at all).
CLAUDE_PREFIX = ("local_", "pending-")   # pending-…: a Claude app at its cap promises the session (lanes.py)
VIA = {"he": {"claude": "דרך Claude (מנוי)"}, "en": {"claude": "through Claude (subscription)"}}


def via_words(code: str = "") -> dict:
    """The words for a request that ran through Claude, in the DGO's language (relay/language.py); Hebrew without it."""
    if not code:
        try:
            import language
            code = language.office()
        except ImportError:
            code = "he"
    return VIA.get(str(code).split("-")[0]) or VIA["he"]


def entries(r, key: str) -> list:
    """The lane-session rows of one request, oldest first (a bad value reads as none, never raises)."""
    try:
        got = json.loads(r.cmd("HGET", COSTS, key) or "[]")
    except (TypeError, ValueError):
        return []
    return [e for e in got if isinstance(e, dict)] if isinstance(got, list) else []


def _put(r, key: str, rows: list) -> None:
    r.cmd("HSET", COSTS, key, json.dumps(rows))
    r.cmd("EXPIRE", COSTS, TTL)


def note(r, key: str, session: str, usd: float, at: float = None) -> None:
    """The lane took `key` on `session` when the session had spent `usd` so far — or, on a Claude session whose door
    says no money, that it took it there (a `via` row: no delta, and the request says it ran through Claude)."""
    if not key or not session:
        return
    if usd is None:
        if not str(session).startswith(CLAUDE_PREFIX):
            return
        rows = entries(r, key)
        if not any(e.get("session") == session and "until" not in e for e in rows):
            rows.append({"session": session, "via": "claude", "at": at or time.time()})
            _put(r, key, rows)
        return
    try:
        base = float(usd)
    except (TypeError, ValueError):
        return
    rows = entries(r, key)
    if any(e.get("session") == session and "until" not in e for e in rows):
        return                                  # the same session already carries this request
    rows.append({"session": session, "base": base, "at": at or time.time()})
    _put(r, key, rows)


def freeze(r, key: str, session: str, usd: float) -> None:
    """The lane handed `key` on: its session's cost at that moment closes the delta (`until`)."""
    rows = entries(r, key)
    try:
        end = float(usd)
    except (TypeError, ValueError):
        return
    changed = False
    for e in rows:
        if e.get("session") == session and "until" not in e:
            e["until"] = end
            changed = True
    if changed:
        _put(r, key, rows)


def total(r, key: str, usd_of) -> float:
    """USD the request cost so far: for each row, the session's cost now (or when the lane left it) minus its base.
    `usd_of(session) -> float | None` raises or answers None for a session the door does not have: that row is
    skipped, never counted as free."""
    out = 0.0
    for e in entries(r, key):
        if e.get("via"):
            continue                            # a row with no base is no delta, whatever its door says later
        try:
            end = float(e["until"]) if "until" in e else usd_of(str(e.get("session") or ""))
            if end is None:
                continue
            out += max(0.0, float(end) - float(e.get("base") or 0))
        except (TypeError, ValueError, ConnectionError, OSError):
            continue
    return round(out, 6)


def attach(r, key: str, usd_of) -> dict:
    """The record's `cost`: USD and the money text the screens read; for a request that ran only through Claude, that
    (`via`, no USD); or {} for a request that spent nothing yet."""
    usd = total(r, key, usd_of)
    claude = any(e.get("via") == "claude" for e in entries(r, key))
    if usd > 0:
        text = "$%.4f" % usd
        return {"usd": usd, "text": text + " · " + via_words()["claude"] if claude else text}
    if claude:
        return {"via": "claude", "text": via_words()["claude"]}
    return {}
