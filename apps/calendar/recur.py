"""recur.py — when an entry of the calendar happens: its wall-clock start, its rule, and the days taken out of it.

An entry's times are WALL-CLOCK times in its own zone («every day at 08:00» stays 08:00 over the clock change), and
only an occurrence has a moment in UTC. The rule is a small part of RFC 5545, one line:

    FREQ=DAILY|WEEKLY|MONTHLY|YEARLY [;INTERVAL=n] [;BYDAY=SU,MO,…  (WEEKLY)] [;COUNT=n | ;UNTIL=YYYY-MM-DD]
    FREQ=SHABBAT                      from candle lighting to the stars, every week from the entry's own day on

A month with no such day (the 31st) is skipped, as the standard says. An occurrence is named by its wall-clock start
(`2026-12-25T15:30`); a Shabbat's by its date alone, since its minute follows the sun. No network, no state.
"""
from __future__ import annotations

import datetime as dt
import sys
import zoneinfo

sys.path.insert(0, "/opt/dgo")

DAYS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY", "SHABBAT")
UTC = dt.timezone.utc
#: no question walks further than this many candidates: a rule from 1990 asked about today is a few thousand days
MOST = 20000
#: a year outside these is a slip of the finger («0226»), and one such entry breaks every question about the days
YEARS = range(1900, 2201)


class Bad(ValueError):
    """A time or a rule that says nothing: refused in words, never guessed."""


def zone(name: str) -> zoneinfo.ZoneInfo:
    try:
        return zoneinfo.ZoneInfo(str(name))
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError) as e:
        raise Bad(f"no time zone «{name}»") from e


def wall(text: str, all_day: bool = False) -> dt.datetime:
    """`2026-12-25T15:30` (or the day alone, for an all-day entry) → a naive wall-clock time."""
    s = str(text or "").strip()
    try:
        if all_day:
            got = dt.datetime.combine(dt.date.fromisoformat(s[:10]), dt.time())
        else:
            got = dt.datetime.fromisoformat(s.replace(" ", "T"))
    except ValueError as e:
        raise Bad(f"«{s}» is not a time: YYYY-MM-DDTHH:MM" + (" (an all-day entry: YYYY-MM-DD)" if all_day else "")) from e
    if got.year not in YEARS:
        raise Bad(f"«{s}»: the year is {YEARS[0]} to {YEARS[-1]}")
    if got.tzinfo is not None:
        raise Bad(f"«{s}» carries an offset: the time is the wall clock's, the zone is `tz`")
    if len(s) <= 10 and not all_day:
        raise Bad(f"«{s}» has no hour: YYYY-MM-DDTHH:MM, or all_day")
    return got.replace(second=0, microsecond=0)


def key(w: dt.datetime, all_day: bool = False) -> str:
    return w.strftime("%Y-%m-%d" if all_day else "%Y-%m-%dT%H:%M")


def rule(text: str) -> dict:
    """The rule's line → {freq, interval, byday, count, until}; "" is an entry that happens once ({})."""
    text = str(text or "").strip().upper().removeprefix("RRULE:")
    if not text:
        return {}
    got = {}
    for part in text.split(";"):
        if part:
            k, sep, v = part.partition("=")
            if not sep or k in got:
                raise Bad(f"«{part}» is no part of a rule")
            got[k] = v
    freq = got.pop("FREQ", "")
    if freq not in FREQS:
        raise Bad(f"FREQ is one of {', '.join(FREQS)}")
    out = {"freq": freq, "interval": 1, "byday": [], "count": None, "until": None}
    if freq == "SHABBAT" and got:
        raise Bad("FREQ=SHABBAT stands alone")
    for k, v in got.items():
        if k in ("INTERVAL", "COUNT"):
            if not v.isdigit() or not 1 <= int(v) <= 5000:
                raise Bad(f"{k} is a number from 1")
            out[k.lower()] = int(v)
        elif k == "UNTIL":
            try:
                out["until"] = dt.date.fromisoformat(v[:10] if "-" in v else f"{v[:4]}-{v[4:6]}-{v[6:8]}")
            except ValueError as e:
                raise Bad(f"UNTIL is a day, not «{v}»") from e
            if out["until"].year not in YEARS:
                raise Bad(f"UNTIL: the year is {YEARS[0]} to {YEARS[-1]}")
        elif k == "BYDAY" and freq == "WEEKLY":
            days = [d for d in v.split(",") if d]
            if not days or any(d not in DAYS for d in days):
                raise Bad(f"BYDAY is days of the week ({', '.join(DAYS)}), not «{v}»")
            out["byday"] = sorted(set(days), key=lambda d: (DAYS.index(d) + 1) % 7)       # from Sunday
        else:
            raise Bad(f"{k} is not kept here (with FREQ={freq})")
    if out["count"] and out["until"]:
        raise Bad("COUNT or UNTIL, not both")
    return out


def line(text: str) -> str:
    """The rule written one way, whatever way it came: what the screen compares, and the day of UNTIL as a day."""
    r = rule(text)
    return "" if not r else ";".join(
        [f"FREQ={r['freq']}"] + [f"INTERVAL={r['interval']}"] * (r["interval"] > 1) + [f"BYDAY={','.join(r['byday'])}"] * bool(r["byday"])
        + [f"COUNT={r['count']}"] * bool(r["count"]) + [f"UNTIL={r['until']}"] * bool(r["until"]))


def moment(w: dt.datetime, tz: zoneinfo.ZoneInfo) -> dt.datetime:
    """A wall-clock time as a moment. One the clock change skips (02:30 on that night) is the hour after it."""
    return w.replace(tzinfo=tz).astimezone(UTC).astimezone(tz)


def shabbat(day: dt.date) -> tuple[dt.datetime, dt.datetime]:
    """The Shabbat whose Friday is `day` → (candle lighting, the stars), by the office's one clock (scripts/shabbat.py,
    mounted read-only: the run, the relay and this calendar never read two)."""
    try:
        import shabbat as clock
    except ImportError as e:
        raise Bad("the office's Shabbat clock is not mounted here (scripts/shabbat.py at /opt/dgo)") from e
    return clock.window(dt.datetime.combine(day, dt.time(6), tzinfo=clock.TZ))


def _starts(first: dt.datetime, r: dict):
    """The rule's wall-clock starts from the first on, before COUNT and UNTIL — the standard's first is always one."""
    n = r["interval"]
    if r["freq"] == "DAILY":
        for i in range(MOST):
            yield first + dt.timedelta(days=i * n)
    elif r["freq"] == "WEEKLY":
        days = [DAYS.index(d) for d in r["byday"]] or [first.weekday()]
        if first.weekday() not in days:
            yield first
        week = first - dt.timedelta(days=(first.weekday() + 1) % 7)      # the week starts on Sunday
        days = sorted((d + 1) % 7 for d in days)
        for i in range(MOST // 7):
            for d in days:
                w = week + dt.timedelta(days=7 * i * n + d)
                if w >= first:
                    yield w
    else:
        months = n * (12 if r["freq"] == "YEARLY" else 1)
        for i in range(MOST // 28):
            y, m = divmod(first.year * 12 + first.month - 1 + i * months, 12)
            if y > 9990:
                return
            try:
                yield first.replace(year=y, month=m + 1)
            except ValueError:
                continue                                                # the 31st of a short month


def occurrences(ev: dict, lo: dt.datetime, hi: dt.datetime) -> list[dict]:
    """The entry's occurrences that touch [lo, hi) → [{occ, start, end}], aware times in the entry's zone."""
    tz, all_day, r = zone(ev["tz"]), bool(ev["all_day"]), rule(ev.get("repeat") or "")
    first, last = wall(ev["start"], all_day), wall(ev["end"], all_day)
    long, skips, out = last - first, set(ev.get("skips") or []), []
    if r and r["freq"] == "SHABBAT":
        friday = first.date() + dt.timedelta(days=(4 - first.weekday()) % 7)
        behind = (lo.astimezone(tz).date() - friday).days // 7 - 1
        friday += dt.timedelta(days=7 * max(0, behind))
        while True:
            start, end = shabbat(friday)
            if start >= hi:
                return out
            if end > lo and friday.isoformat() not in skips:
                out.append({"occ": friday.isoformat(), "start": start, "end": end})
            friday += dt.timedelta(days=7)
    if r and not r["count"]:                       # skip whole steps up to the question: a rule from years ago is cheap
        first = _near(first, r, lo.astimezone(tz).replace(tzinfo=None) - long)
    for i, w in enumerate(_starts(first, r) if r else [first]):
        if (r and r["count"] and i >= r["count"]) or (r and r["until"] and w.date() > r["until"]):
            break
        start = moment(w, tz)
        if start >= hi:
            break
        # a day is a whole local day, whatever the clock change made of its hours
        end = moment(w + long + (dt.timedelta(days=1) if all_day else dt.timedelta()), tz)
        if (end > lo or (end == start and start >= lo)) and key(w, all_day) not in skips:
            out.append({"occ": key(w, all_day), "start": start, "end": end})
    return out


def _near(first: dt.datetime, r: dict, want: dt.datetime) -> dt.datetime:
    """The rule's start, moved forward by whole steps to just before `want` (never past it, never off the rule)."""
    gap = (want - first).days
    if gap <= 0:
        return first
    if r["freq"] == "DAILY":
        return first + dt.timedelta(days=gap // r["interval"] * r["interval"])
    if r["freq"] == "WEEKLY":
        step = 7 * r["interval"]
        if gap < step or (r["byday"] and DAYS[first.weekday()] not in r["byday"]):
            return first
        return first + dt.timedelta(days=gap // step * step)
    return first                                   # months and years: a few hundred candidates at most
