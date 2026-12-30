"""model_table.py — how each model does in the group: how many it was asked, how many it answered, how long to its first
word and to its answer, this week beside the week before (DGO-3360, examination 3 of DGO-4339).

Read off the relay's own log lines (apps/azaria-group/relay/route.py), which name the message, the model and the end of
every one. A message counts once, by its end: answered at any attempt is answered; one a person stopped is nobody's
failure and is left out; one still open is not counted yet.
"""
from __future__ import annotations

import datetime as dt
import re
import statistics

WEEK_H = 7 * 24
ENOUGH = 5              # fewer than this many ends in a week say nothing about a model
SHARE = 10              # percentage points of answered messages a model may lose between two weeks
SLOWER, AT_LEAST_S = 1.5, 1.0      # its first word: half as long again, and a second more, is worse
LONGER = 2.0            # its answer: the work asked differs from week to week, so only twice as long is worse

# the lines the table is read from, as the relay writes them; the board keeps these and nothing else of the log
LINES = (r"msg \d+: «@[^»]+» (?:opened by \S+ through Azaria's app: its first word|→ \S+(?: on the preset \S+)?, session|"
         r"→ \S+ continues the session|→ \S+ (?:refused|was stopped by a person|ended its turn with nothing said)|"
         r"→ \S+ [a-z]+ \(|→ \S+ its turn |broke \(|— .*said so)")
SAID = re.compile(r"msg (\d+): «@([^»]+)» (.*)")
OPENED = re.compile(r"opened by (\S+) through Azaria's app: its first word (?:([0-9.]+) s|never)")
ROUTED = re.compile(r"→ (\S+?)[:,]? (.*)")
STARTS = ("session ", "continues ", "on the preset ")        # how a routed message goes into its session


def ends(lines: list) -> dict:
    """→ {message: {model, first, took, at, ok}} of (stamp, line) pairs in their order; `ok` None: not ended, or stopped."""
    names: dict = {}
    got: dict = {}
    for stamp, line in lines:
        said = SAID.search(line)
        if not said:
            continue
        number, name, rest = said.groups()
        one = got.setdefault(number, {"model": None, "first": None, "began": None, "took": None, "at": None, "ok": None})
        opened, routed = OPENED.match(rest), ROUTED.match(rest)
        if one["began"] is None and (opened or routed and routed[2].startswith(STARTS)):
            one["began"] = stamp        # an end whose start is not in the log has no time of its own
        if opened:
            if opened[2] and one["first"] is None:
                one["first"] = float(opened[2])
            one["model"] = one["model"] or opened[1]
        elif routed:
            one["model"] = names[name] = routed[1]
            how = routed[2]
            if how.startswith("answer ("):
                one.update(ok=True, at=stamp, took=(at(stamp) - at(one["began"])).total_seconds() if one["began"] else None)
            elif how.startswith(("stopped (", "was stopped by a person")):
                one["ok"], one["stopped"] = None, True
            elif not how.startswith(STARTS) and one["ok"] is None and not one.get("stopped"):
                one.update(ok=False, at=stamp)
        elif one["ok"] is None and not one.get("stopped"):         # «broke (…)», «— … said so»: the model is the name's
            one.update(ok=False, at=stamp)
            one["model"] = one["model"] or names.get(name) or (name if "/" in name else None)
    return {n: one for n, one in got.items() if one["ok"] is not None and one["model"]}


def at(stamp: str) -> dt.datetime:
    return dt.datetime.fromisoformat(stamp[:19]).replace(tzinfo=dt.timezone.utc)


def week(rows: list) -> dict:
    firsts, took = [r["first"] for r in rows if r["first"] is not None], [r["took"] for r in rows if r["took"] is not None]
    return {"asked": len(rows), "answered": sum(1 for r in rows if r["ok"]),
            "first_s": statistics.median(firsts) if firsts else None, "firsts": len(firsts),
            "answer_s": statistics.median(took) if took else None, "timed": len(took)}


def table(lines: list, now: dt.datetime) -> list:
    """→ a row a model, the most asked first: this week, the week before, and what of it got worse."""
    by: dict = {}
    for one in ends(lines).values():
        age = (now - at(one["at"])).total_seconds() / 3600
        if age < 2 * WEEK_H:
            by.setdefault(one["model"], ([], []))[age >= WEEK_H].append(one)
    rows = [{"model": m, "now": week(a), "before": week(b)} for m, (a, b) in by.items()]
    for r in rows:
        r["worse"] = worse(r["now"], r["before"])
    return sorted(rows, key=lambda r: (-r["now"]["asked"], r["model"]))


def compared(row: dict) -> bool:
    return min(row["now"]["asked"], row["before"]["asked"]) >= ENOUGH


def worse(new: dict, old: dict) -> list:
    if min(new["asked"], old["asked"]) < ENOUGH:
        return []
    out = []
    if 100 * old["answered"] / old["asked"] - 100 * new["answered"] / new["asked"] >= SHARE:
        out.append("answered")
    if min(new["firsts"], old["firsts"]) >= ENOUGH and new["first_s"] > SLOWER * old["first_s"] \
            and new["first_s"] - old["first_s"] >= AT_LEAST_S:
        out.append("first_s")
    if min(new["timed"], old["timed"]) >= ENOUGH and new["answer_s"] > LONGER * old["answer_s"]:
        out.append("answer_s")
    return out


def span(seconds: float | None) -> str:
    if seconds is None:
        return "אין"
    return f"{seconds:.1f} שנ׳" if seconds < 60 else f"{seconds / 60:.0f} דק׳"


NAMES = {"answered": "עונה פחות", "first_s": "המילה הראשונה איטית יותר", "answer_s": "התשובה ארוכה פי שניים"}


def text(rows: list) -> str:
    """The table as lines of words: a table of columns falls apart between Hebrew and a model's Latin name."""
    out = []
    for r in rows:
        for what, w in (("השבוע", r["now"]), ("בשבוע שלפניו", r["before"])):
            if what == "השבוע":
                out.append(r["model"] + (" · ירד: " + ", ".join(NAMES[x] for x in r["worse"]) if r["worse"] else ""))
            out.append(f"  {what}: " + (f"ענה על {w['answered']} מתוך {w['asked']} · מילה ראשונה {span(w['first_s'])} · "
                                       f"תשובה {span(w['answer_s'])}" if w["asked"] else "אין הודעות"))
    return "\n".join(out) or "אין ביומן הודעה שנגמרה אצל מודל"
