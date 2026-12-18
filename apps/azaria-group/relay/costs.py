#!/usr/bin/env python3
"""costs — what a request cost: the sessions of its lanes, and the session's cost when it took it (DGO-3507, msg 5002).

The harness's cost-meter plugin folds the money a session has spent (`costMeter`); the desk is told only the
request. A lane KEEPS one session across requests (lanes.py: «ONE SESSION PER LANE, KEPT»), so a request's cost is
the DELTA of its session's cost: between the moment the lane took the request and the moment it handed the session
to its next request (`until`), or now while it still carries it.

ON CLAUDE (DGO-3630, msg 5683: «ביחס לטוקנים, למחיר של התוכנית ולכמות שמקבלים, אפשר לחשב את המחיר»). A lane on Claude
Desktop spends no money per request — the office pays a subscription. Its door (bina-claude, usage-cost.mjs) says the
session's tokens at the API's list prices (`usd`) and what an API dollar costs out of the plan (`plan.per_api_usd`, an
estimate until the owner states the plan's price: O7 on DGO-3571). The request's row keeps the same delta, marked
`api`, with the plan's figures when the lane left it, and is said as two figures: what the work would cost on the API,
and its share of the subscription — with the plan's price and, while it is an estimate, why that one.

STORAGE. `dgo:desk:costs` — request key («chat:msg») → [{session, base, at, until?, api?, plan?}] in USD. Its own
hash, so the relay never rewrites a record the answerer edits; it renews the desk's TTL.
"""
import json
import time

COSTS = "dgo:desk:costs"
#: in COSTS: «left:<session>» → the request a Claude session left with no figure (freeze), closed by its next note
LEFT = "left:"
#: as long as the desk keeps its record (desk.py) — a closed request still answers «what did it cost»
TTL = 60 * 24 * 3600
#: A lane session that runs on Claude Desktop (bina-claude's `local_…`; Azaria's own are `session-…`). Its door says
#: what its tokens are worth at the API's list prices (DGO-3630); a door that says nothing leaves a `via` row — the
#: request is said to have run through Claude, never priced (DGO-3507, measured 2026-12-16: every lane on Claude left
#: its request with no cost at all).
CLAUDE_PREFIX = ("local_", "pending-")   # pending-…: a Claude app at its cap promises the session (lanes.py)
VIA = {"he": {"claude": "דרך Claude (מנוי)"}, "en": {"claude": "through Claude (subscription)"}}
#: the two figures of a request on Claude, and the plan's price they rest on (usage-cost.mjs `why`)
WORDS = {
    "he": {"api": "{usd} לפי מחירון ה-API", "sub": "{usd} מהמנוי", "sub_unknown": "החלק מהמנוי עוד לא נמדד",
           "declared": "{plan} ${month:g} לחודש",
           "no-five-hour-limit": "הערכה לפי {plan} ${month:g} לחודש — האפליקציה לא מראה מגבלת 5 שעות",
           "five-hour-limit": "הערכה לפי {plan} ${month:g} לחודש — האפליקציה מראה מגבלת 5 שעות"},
    "en": {"api": "{usd} at API list prices", "sub": "{usd} of the subscription",
           "sub_unknown": "the subscription's share is not measured yet",
           "declared": "{plan} ${month:g}/month",
           "no-five-hour-limit": "estimated as {plan} ${month:g}/month — the app shows no 5-hour limit",
           "five-hour-limit": "estimated as {plan} ${month:g}/month — the app shows a 5-hour limit"},
}
#: what a row keeps of the plan its door said (usage-cost.mjs planShare)
PLAN_KEEP = ("name", "month_usd", "estimate", "why", "per_api_usd")


def _code(code: str = "") -> str:
    if not code:
        try:
            import language
            code = language.office()
        except ImportError:
            code = "he"
    code = str(code).split("-")[0]
    return code if code in VIA else "he"


def via_words(code: str = "") -> dict:
    """The words for a request that ran through Claude, in the DGO's language (relay/language.py); Hebrew without it."""
    return VIA[_code(code)]


def said(v):
    """(usd, plan) of what a door said of a session: a number (the money it spent: bina-ds' costMeter), or a Claude
    session's {usd, plan} — its tokens at the API's list prices and its share of the subscription (DGO-3630).
    (None, None) when it said nothing usable."""
    plan = None
    if isinstance(v, dict):
        plan = {k: v["plan"][k] for k in PLAN_KEEP if k in v["plan"]} if isinstance(v.get("plan"), dict) else None
        v = v.get("usd")
    if v is None or isinstance(v, bool):
        return None, None
    try:
        return float(v), plan
    except (TypeError, ValueError):
        return None, None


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


def note(r, key: str, session: str, usd, at: float = None) -> None:
    """The lane took `key` on `session` when the session had spent `usd` so far (a number, or a Claude door's
    {usd, plan}) — or, on a Claude session whose door says nothing, that it took it there (a `via` row: no delta,
    and the request says it ran through Claude). A promise (`pending-…`) has not started: it starts from nothing."""
    if not key or not session:
        return
    claude = str(session).startswith(CLAUDE_PREFIX)
    base, _ = said(usd)
    if base is None and claude and str(session).startswith("pending-"):
        base = 0.0
    if base is not None:                        # the request this session left with no figure ends where this one begins
        left = r.cmd("HGET", COSTS, LEFT + str(session))
        if left and left != key:
            freeze(r, left, session, usd)
        if left:
            r.cmd("HSET", COSTS, LEFT + str(session), "")
    rows = entries(r, key)
    if any(e.get("session") == session and "until" not in e for e in rows):
        return                                  # the same session already carries this request
    if base is None:
        if not claude:
            return
        rows.append({"session": session, "via": "claude", "at": at or time.time()})
    else:
        rows.append(dict({"session": session, "base": base, "at": at or time.time()}, **({"api": True} if claude else {})))
    _put(r, key, rows)


def freeze(r, key: str, session: str, usd) -> None:
    """The lane handed `key` on: its session's cost at that moment closes the delta (`until`), and on Claude the
    plan's figures of that moment stay with it. A Claude door that says nothing now (its transcripts still being
    read: the second reader) leaves the row open and the session marked (LEFT): the next request it takes closes
    this one at its own base — nothing ran in between — so the next one's work is never charged here."""
    rows = entries(r, key)
    end, plan = said(usd)
    if end is None:
        if any(e.get("session") == session and e.get("api") and "until" not in e for e in rows):
            r.cmd("HSET", COSTS, LEFT + str(session), key)
        return
    changed = False
    for e in rows:
        if e.get("session") == session and "until" not in e and "via" not in e:
            e["until"] = end
            if plan and e.get("api"):
                e["plan"] = plan
            changed = True
    if changed:
        _put(r, key, rows)


def parts(r, key: str, usd_of) -> dict:
    """The request's figures so far: `usd` the money its sessions spent, `api` the Claude sessions' tokens at list
    prices (None when none answered), `sub` their share of the subscription (None while no rate is known), `plan` the
    newest plan said, `claude` whether it ran on Claude at all. Each row is the session's figure now (or when the lane
    left it) minus its base. `usd_of(session)` answers a number, a Claude door's {usd, plan}, or None/raises for a
    session the door does not have: that row is skipped, never counted as free."""
    money, api, sub, unrated, plan, priced, known = 0.0, 0.0, 0.0, 0.0, None, False, None
    rows = entries(r, key)
    for e in rows:
        if e.get("via"):
            continue                            # a row with no base is no delta, whatever its door says later
        try:
            if "until" in e:
                end, p = float(e["until"]), e.get("plan")
            else:
                end, p = said(usd_of(str(e.get("session") or "")))
                if end is None:
                    continue
            d = max(0.0, end - float(e.get("base") or 0))
        except (TypeError, ValueError, ConnectionError, OSError):
            continue
        if not e.get("api"):
            money += d
            continue
        priced, api = True, api + d
        plan = p or plan
        rate = (p or {}).get("per_api_usd")
        if isinstance(rate, (int, float)) and not isinstance(rate, bool):
            sub, known = sub + d * rate, rate
        else:
            unrated += d
    rate = known if known is not None else (plan or {}).get("per_api_usd")   # the last rate said, even when the
                                                                                # newest plan said none
    if unrated and isinstance(rate, (int, float)) and not isinstance(rate, bool):
        sub, unrated = sub + unrated * rate, 0.0
    return {"usd": round(money, 6), "api": round(api, 6) if priced else None,
            "sub": round(sub, 6) if priced and not unrated else None, "plan": plan,
            "claude": any(e.get("via") or e.get("api") for e in rows)}


def total(r, key: str, usd_of) -> float:
    """USD the request's sessions moved so far — money, and on Claude its tokens at list prices (parts() tells them
    apart)."""
    p = parts(r, key, usd_of)
    return round(p["usd"] + (p["api"] or 0.0), 6)


def plan_words(plan, code: str = "") -> str:
    """The plan's price as the cost line says it: «Ultra $200 a month», and while it is an estimate, why that one."""
    if not isinstance(plan, dict) or not plan.get("month_usd"):
        return ""
    w = WORDS[_code(code)]
    why = plan.get("why") if plan.get("estimate") and plan.get("why") in w else "declared"
    try:
        return w[why].format(plan=plan.get("name") or "", month=float(plan["month_usd"])).replace("  ", " ").strip()
    except (TypeError, ValueError):
        return ""


def words(c: dict, code: str = "") -> str:
    """The cost line's text for a record's cost (attach) or an item's sum (say_group.item_total), in the DGO's
    language: the money, the work at API list prices and its share of the subscription, or «through Claude»."""
    w, out = WORDS[_code(code)], []
    if c.get("usd"):
        out.append("$%.4f" % c["usd"])
    if c.get("api_usd") is not None:
        out.append(w["api"].format(usd="$%.4f" % c["api_usd"]))
        if c.get("sub_usd") is not None:
            plan = plan_words(c.get("plan"), code)
            out.append(w["sub"].format(usd="$%.4f" % c["sub_usd"]) + (" (%s)" % plan if plan else ""))
        else:
            out.append(w["sub_unknown"])
    elif c.get("via"):
        out.append(via_words(code)["claude"])
    return " · ".join(out)


def attach(r, key: str, usd_of) -> dict:
    """The record's `cost`: the money (`usd`), on Claude the work at list prices (`api_usd`) and its share of the
    subscription (`sub_usd`, `plan`), and the text the screens read; for a request on Claude no figure of which is
    known yet, that it ran there (`via`); or {} for a request that spent nothing yet."""
    p = parts(r, key, usd_of)
    out = {}
    if p["usd"] > 0:
        out["usd"] = p["usd"]
    if p["api"]:
        out["api_usd"] = p["api"]
        if p["sub"] is not None:
            out["sub_usd"] = p["sub"]
        if p["plan"]:
            out["plan"] = p["plan"]
    elif p["claude"]:
        out["via"] = "claude"
    if not out:
        return {}
    out["text"] = words(out)
    return out
