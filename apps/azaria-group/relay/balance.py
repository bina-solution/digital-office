#!/usr/bin/env python3
"""balance — the office says that a model provider's balance runs out BEFORE it does (DGO-3139).

WHY. On 2026-12-09 at 14:42:50Z DeepSeek's balance ran out for the fifth time (DGO-1882, DGO-1909, DGO-2024,
DGO-2137), and each time the owner learned it from Azaria's silence: nothing read the balance before it reached zero.
The fallback (dropped.py, DGO-3119) answers him once it is zero; this says it days before. The ask to top up is
DGO-2750.

WHAT. run.py calls `tick` on a thread of its own (run.check_balance: every 30 s from the watch, every minute while
the relay is idle); a provider is asked no more often than CHECK_S.
- Its own balance endpoint (DeepSeek: GET /user/balance), asked by quick.Quick.balance through Azaria's app (bina-ds
  GET /v1/opening/balance, DGO-3143), which holds the key: the relay never does, and never says one.
- Each answer is a sample per currency (time, amount, currency) in the relay's store, BALANCE_FILE
  (/data/relay/balance.json, set by run.main). Unset, nothing is read or written: a test, or a tool run by hand, never
  touches the live record. Only the last WEEK_S is kept. An entry without a readable amount is no sample.
- Days left, per currency = its amount ÷ its spend per day: the drops between consecutive samples, over the hours the
  samples cover; a rise (a top-up) is not spend. The account's days are the longest of its currencies' (money left in
  any currency is money left); a currency with money and no spend measured — under MIN_SPAN_S of history, or nothing
  spent from it — is no estimate, and nothing is said.
- Under WARN_DAYS: one line in the DGO's language (the top-up page with it) as a comment on DGO-2750, at most once
  in SAY_EVERY_S, each way recorded apart: a way that did not take it is tried again the next hour. The group is not one of the ways:
  run.check_balance passes no `say` (the owner, msg 4714: the balance is never said in the group). Nothing
  while the provider is off the route (dropped.py), unavailable or at zero: its 402 line says that.
- A time recorded in the future (the clock stepped back) is no time: it is asked, or said, again.
"""
import json
import os
import threading
import time

import language

CHECK_S = 3600                   # a provider's balance is asked at most this often
WEEK_S = 7 * 86400               # the samples kept, and the spend measured over them
MIN_SPAN_S = 12 * 3600           # less history than this is no estimate
WARN_DAYS = 3.0                  # fewer days left than this is said
SAY_EVERY_S = 86400              # … at most once a day, in each way
ITEM = "DGO-2750"                # the item that holds the ask to top up
NAMES = {"deepseek-official": "DeepSeek"}
TOP_UP = {"deepseek-official": "https://platform.deepseek.com/top_up"}
#: the line kept on ITEM, in the DGO's language (DGO-3486, msg 4834: what the DGO keeps is in its language)
WORDS = {
    "he": {"days": "%d הימים האחרונים", "hours": "%d השעות האחרונות",
           "line": "⚠️ היתרה של %s תיגמר בעוד כ-%.1f ימים: נשארו %.2f %s, והשימוש ב-%s הוא כ-%.2f %s ליום. "
                   "כשהיא נגמרת %s מפסיק לענות ללשכה — לעזריה ולכל סוכן שעונה דרכו. להטענה: %s (%s)"},
    "en": {"days": "the last %d days", "hours": "the last %d hours",
           "line": "⚠️ %s's balance runs out in about %.1f days: %.2f %s left, and the spend over %s is about %.2f "
                   "%s a day. When it runs out %s stops answering the DGO — Azaria and every agent that answers "
                   "through it. To top up: %s (%s)"},
}
_LOCK = threading.Lock()


def path() -> str:
    return os.environ.get("BALANCE_FILE") or ""


def where(data: str) -> str:
    """The record's file in the relay's data directory, beside dropped.json."""
    return os.path.join(data, "relay", "balance.json")


def _read(p: str = "") -> dict:
    p = p or path()
    if not p:
        return {}
    try:
        with open(p, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(doc: dict, p: str = "") -> None:
    p = p or path()
    if not p:
        return
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    os.replace(tmp, p)


def _num(v, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _due(last, now: float, every: float) -> bool:
    """Not done within `every` — and a time in the future (the clock stepped back) is no time."""
    return not 0 <= now - _num(last, -1.0e18) < every


def amounts_of(answer: dict) -> tuple:
    """DeepSeek's answer {"is_available": bool, "balance_infos": [{"currency", "total_balance", …}]} → (available,
    [(currency, amount)]): every entry whose amount reads as a number; one without is no sample, never a zero."""
    out = []
    for i in answer.get("balance_infos") or []:
        if not isinstance(i, dict):
            continue
        amount = _num(i.get("total_balance"), None)
        if amount is not None:
            out.append((str(i.get("currency") or ""), amount))
    return bool(answer.get("is_available")), out


def _rows(samples) -> list:
    return [s for s in samples or [] if isinstance(s, list) and len(s) >= 3 and _num(s[1], None) is not None]


def per_day(samples: list, now: float, currency: str) -> tuple:
    """(spend per day, the seconds it was measured over) for one currency, from [[t, amount, currency], …] (oldest
    first) within the week: the drops between consecutive samples over the time they cover; a rise is a top-up, not
    spend. (0.0, span) when the samples cover less than MIN_SPAN_S, or nothing was spent."""
    rows = [s for s in _rows(samples) if s[2] == currency and _num(s[0]) >= now - WEEK_S]
    if len(rows) < 2:
        return 0.0, 0.0
    span = _num(rows[-1][0]) - _num(rows[0][0])
    if span < MIN_SPAN_S:
        return 0.0, span
    spent = sum(max(0.0, _num(a[1]) - _num(b[1])) for a, b in zip(rows, rows[1:]))
    return (spent * 86400 / span if spent > 0 else 0.0), span


def estimate(samples: list, now: float, amounts: list) -> tuple:
    """The account's days left → (days, currency, amount, rate, span), or None for no estimate: the longest of its
    currencies with money left; None when one of them has money and no measured spend, or none has money."""
    best = None
    for currency, amount in amounts:
        if amount <= 0:
            continue
        rate, span = per_day(samples, now, currency)
        if rate <= 0:
            return None                                  # money that is not being spent: no end to say
        got = (amount / rate, currency, amount, rate, span)
        if best is None or got[0] > best[0]:
            best = got
    return best


def span_words(span: float, code: str = "") -> str:
    w, days = language.words(WORDS, code), int(span // 86400)
    return (w["days"] % days) if days >= 2 else (w["hours"] % int(span // 3600))


def line(pid: str, amount: float, currency: str, rate: float, days: float, span: float, code: str = "") -> str:
    """The item's line, in the DGO's language (`code`'s when given): the numbers and the time they were measured
    over, what stops at zero, and where to top up — no key, no error text."""
    name = NAMES.get(pid, pid)
    return (language.words(WORDS, code)["line"]
            % (name, days, amount, currency, span_words(span, code), rate, currency, name, TOP_UP.get(pid, ""),
               ITEM)).replace(" ()", "")


def span_he(span: float) -> str:
    return span_words(span, "he")


def line_he(pid: str, amount: float, currency: str, rate: float, days: float, span: float) -> str:
    return line(pid, amount, currency, rate, days, span, "he")


def tick(q, say=None, note=None, clock=time.time, log=None, p: str = "", is_down=None,
         providers=("deepseek-official",)) -> list:
    """One pass (run.check_balance). `q` is quick.py's Quick; `say(text)` posts one line in the owner's group and
    `note(ref, text)` comments on an item, each → True when it went; `is_down(pid)` is dropped.is_down. → [(provider,
    days left or None)] for the providers asked in this pass."""
    asked = []
    if not (p or path()):
        return asked             # no store, no memory of the last ask: a test or a by-hand run asks nothing
    for pid in providers:
        if q is None or not q.can_balance(pid):
            continue
        with _LOCK:
            doc = _read(p)
            rec = doc.get(pid) if isinstance(doc.get(pid), dict) else {}
            now = clock()
            if not _due(rec.get("asked"), now, CHECK_S):
                continue
            rec["asked"] = now
            doc[pid] = rec
            _write(doc, p)
        try:
            status, answer = q.balance(pid)
        except Exception as e:  # noqa: BLE001 — no answer is no sample: the next check asks again
            if log:
                log("balance: %s was not asked (%s)" % (pid, type(e).__name__))
            continue
        if status != 200:
            if log:
                log("balance: %s answered %s — no sample" % (pid, status))
            continue
        available, amounts = amounts_of(answer)
        with _LOCK:
            doc = _read(p)
            rec = doc.get(pid) if isinstance(doc.get(pid), dict) else {}
            samples = [s for s in _rows(rec.get("samples")) if now - WEEK_S <= _num(s[0]) <= now]
            samples += [[now, amount, currency] for currency, amount in amounts]
            est = estimate(samples, now, amounts)
            rec.update({"asked": now, "samples": samples, "amounts": amounts, "available": available,
                        "days": None if est is None else round(est[0], 2),
                        "per_day": None if est is None else round(est[3], 4)})
            doc[pid] = rec
            _write(doc, p)
        asked.append((pid, None if est is None else est[0]))
        if log:
            log("balance: %s %s%s · %s" % (
                pid, ", ".join("%.2f %s" % (a, c) for c, a in amounts) or "no amount",
                "" if available else " (not available)",
                "%.2f %s/day over %.0f h, %.1f days left" % (est[3], est[1], est[4] / 3600, est[0]) if est
                else "no estimate yet (%d sample(s), or no spend)" % len(samples)))
        if est is None or est[0] >= WARN_DAYS:
            continue
        if not available or (is_down is not None and is_down(pid)):
            continue                 # spent already: the next turn's 402 drops it, and dropped.py's line says so
        days, currency, amount, rate, span = est
        text = line(pid, amount, currency, rate, days, span)
        for key, what, send in (("said_group", "the group", lambda: say(text) if say else False),
                                ("said_item", ITEM, lambda: note(ITEM, text) if note else False)):
            if not _due(rec.get(key), now, SAY_EVERY_S):
                continue
            try:
                ok = bool(send())
            except Exception as e:  # noqa: BLE001 — one way that failed is that way's; the other still goes
                ok = False
                if log:
                    log("balance: the warning did not reach %s (%s)" % (what, type(e).__name__))
            if not ok:
                continue             # not recorded: the next hour tries this way again
            with _LOCK:
                doc = _read(p)
                doc.setdefault(pid, {})[key] = now
                rec[key] = now
                _write(doc, p)
            if log:
                log("balance: %s has %.1f days left — said in %s" % (pid, days, what))
    return asked
