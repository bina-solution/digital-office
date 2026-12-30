"""ical.py — an iCalendar file (RFC 5545, what Google, Outlook and iCloud publish) → the entries of one calendar here.

    read(text(bytes), tz, at) → {"name", "events": [store.py's entries, each with its `key`], "left": {why: how many}}

A rule this calendar keeps (recur.py) stays a rule; any other («the second Tuesday») is written out, one entry for each
time in the window. A time of a series that was moved or cancelled is taken out of it, and the moved one stands alone.
The file is another's: nothing in it is trusted, a finer step than a day is not walked, and what cannot be placed is
counted by its reason and left out, never guessed. What one file may cost — time, memory — is bounded, whatever it says.
No network, no state.
"""
from __future__ import annotations

import calendar
import datetime as dt
import html
import io
import re
import time

import recur

UTC = dt.timezone.utc
BACK, AHEAD = dt.timedelta(days=731), dt.timedelta(days=550)      # what is kept: two years back, a year and a half ahead
MOST = 4000                                                       # the entries nearest to now, when there are more
SECONDS = 120                                                     # what the reading of one file may take
LONGEST = dt.timedelta(days=366)
KEPT = ("FREQ", "INTERVAL", "BYDAY", "COUNT", "UNTIL")
WALKED = {*KEPT, "WKST", "BYMONTH", "BYMONTHDAY", "BYSETPOS"}
#: Outlook names its zones by Windows' names (CLDR windowsZones)
WINDOWS = {"Israel Standard Time": "Asia/Jerusalem", "UTC": "UTC", "GMT Standard Time": "Europe/London",
           "Greenwich Standard Time": "Atlantic/Reykjavik", "W. Europe Standard Time": "Europe/Berlin",
           "Central Europe Standard Time": "Europe/Budapest", "Central European Standard Time": "Europe/Warsaw",
           "Romance Standard Time": "Europe/Paris", "E. Europe Standard Time": "Europe/Chisinau",
           "FLE Standard Time": "Europe/Kiev", "GTB Standard Time": "Europe/Bucharest", "Turkey Standard Time": "Europe/Istanbul",
           "Russian Standard Time": "Europe/Moscow", "Egypt Standard Time": "Africa/Cairo", "Jordan Standard Time": "Asia/Amman",
           "Arab Standard Time": "Asia/Riyadh", "Arabian Standard Time": "Asia/Dubai", "India Standard Time": "Asia/Kolkata",
           "China Standard Time": "Asia/Shanghai", "Tokyo Standard Time": "Asia/Tokyo", "Singapore Standard Time": "Asia/Singapore",
           "AUS Eastern Standard Time": "Australia/Sydney", "Eastern Standard Time": "America/New_York",
           "Central Standard Time": "America/Chicago", "Mountain Standard Time": "America/Denver",
           "Pacific Standard Time": "America/Los_Angeles", "E. South America Standard Time": "America/Sao_Paulo"}


class Not(ValueError):
    """The text is no calendar."""


class Left(ValueError):
    """An entry that is left out, and why."""


def text(raw: bytes) -> str:
    """The file's bytes → its text, unfolded first: a line may be folded in the middle of a letter."""
    return re.sub(rb"\r?\n[ \t]", b"", raw).decode("utf-8", "replace")


LINE = re.compile(r'([A-Za-z0-9-]{1,60})((?:;[A-Za-z0-9-]+=(?:"[^"]*"|[^":;]*))*):')
PARAM = re.compile(r';([A-Za-z0-9-]+)=("[^"]*"|[^":;]*)')


def lines(text: str, only: tuple = ()):
    """The file's lines → (NAME, {PARAM: value}, value), one at a time; `only`: those whose name begins so."""
    for line in io.StringIO(text):
        m = LINE.match(line) if not only or line.startswith(only) else None
        if m:
            yield m[1].upper(), {k.upper(): v.strip('"') for k, v in PARAM.findall(m[2])} if m[2] else {}, line[m.end():].rstrip("\r\n")


def words(v: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], v)


def plain(v: str) -> str:
    """Google keeps an entry's notes as HTML: its words."""
    v = words(v[:40000])
    if re.search(r"</?[a-zA-Z][^<>]*>", v):
        v = html.unescape(re.sub(r"<[^<>]*>", "", re.sub(r"(?i)<br\s*/?>|</(?:p|li|div|ul|ol)>", "\n", v)))
    return re.sub(r"\n{3,}", "\n\n", v).strip()


def zone(name: str) -> str:
    """A TZID as the file writes it → a zone's name."""
    if len(name) > 100:
        raise Left("an unknown time zone")
    m = re.search(r"\b[A-Z][A-Za-z_]+/[A-Za-z_+-]+(?:/[A-Za-z_]+)?$", name)
    for n in (WINDOWS.get(name), name, m and m[0]):
        try:
            if n:
                recur.zone(n)
                return n
        except recur.Bad:
            continue
    raise Left("an unknown time zone")


class Time:
    """One DATE or DATE-TIME: its wall clock and that clock's zone."""

    def __init__(self, params: dict, value: str, tz: str):
        m = re.fullmatch(r"(\d{8})(?:T(\d{6})(Z?))?", value.strip())
        if not m:
            raise Left("a time that is none")
        try:
            self.day = not m[2]
            self.wall = dt.datetime.strptime(m[1] + (m[2] or "0000")[:4], "%Y%m%d%H%M")
        except ValueError as e:
            raise Left("a time that is none") from e
        if self.wall.year not in recur.YEARS:
            raise Left("a time that is none")
        self.tz = tz if self.day else "UTC" if m[3] else zone(params["TZID"]) if params.get("TZID") else tz

    def at(self, tz: str) -> dt.datetime:
        """Its wall clock in another zone."""
        if self.day or tz == self.tz:
            return self.wall
        return self.wall.replace(tzinfo=recur.zone(self.tz)).astimezone(recur.zone(tz)).replace(tzinfo=None)


def length(v: str) -> dt.timedelta:
    m = re.fullmatch(r"\+?P(?:(\d{1,4})W)?(?:(\d{1,4})D)?(?:T(?:(\d{1,5})H)?(?:(\d{1,6})M)?(?:(\d{1,7})S)?)?", v.strip())
    if not m:
        raise Left("a length that is none")
    w, d, h, mi, s = (int(x or 0) for x in m.groups())
    return dt.timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


def kept(r: dict, start: dt.datetime) -> str | None:
    """The rule as recur.py's line; None when it keeps no such rule."""
    r = dict(r)
    freq, wkst = r["FREQ"], r.pop("WKST", "MO")
    if freq == "MONTHLY" and r.get("BYMONTHDAY") == str(start.day):          # what the start says already
        r.pop("BYMONTHDAY")
    if freq == "YEARLY" and r.get("BYMONTH") == str(start.month) and r.get("BYMONTHDAY", str(start.day)) == str(start.day):
        r.pop("BYMONTH"), r.pop("BYMONTHDAY", None)
    if r.get("INTERVAL", "1") != "1" and wkst != "SU" and r.get("BYDAY", recur.DAYS[start.weekday()]) != recur.DAYS[start.weekday()]:
        return None                                                          # its weeks begin on another day than ours
    if freq == "WEEKLY" and "BYDAY" in r and recur.DAYS[start.weekday()] not in r["BYDAY"].split(","):
        return None                                                          # here the first day always counts
    if set(r) - set(KEPT) or ("COUNT" in r and "UNTIL" in r):
        return None
    try:
        return recur.line(";".join(f"{k}={v}" for k, v in r.items()))
    except recur.Bad:
        return None


def numbers(r: dict, name: str, most: int, below: bool = True) -> list[int]:
    got = [int(x) for x in r[name].split(",") if re.fullmatch(r"[+-]?\d{1,3}", x)] if name in r else []
    if name in r and (not got or len(got) > 400 or any(not n or abs(n) > most or (n < 0 and not below) for n in got)):
        raise Left("a repeat that is not kept here")
    return got


def walk(r: dict, start: dt.date, lo: dt.date, hi: dt.date):
    """Every day of a rule from its start to `hi`, soonest first (from about `lo` on, when it has no COUNT): a step at a
    time, the days of that step that the rule names."""
    freq, n = r["FREQ"], int(r.get("INTERVAL", "1")) if re.fullmatch(r"[1-9]\d{0,3}", r.get("INTERVAL", "1")) else 0
    named = [re.fullmatch(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)", d) for d in r["BYDAY"].split(",")] if "BYDAY" in r else []
    if not n or set(r) - WALKED or not all(named) or (freq in ("DAILY", "WEEKLY") and any(m[1] for m in named)) or r.get("WKST", "MO") not in recur.DAYS:
        raise Left("a repeat that is not kept here")
    days = [(int(m[1] or 0), recur.DAYS.index(m[2])) for m in named]
    months, dates, places = numbers(r, "BYMONTH", 12, False), numbers(r, "BYMONTHDAY", 31), numbers(r, "BYSETPOS", 366)
    one = dt.timedelta(days=1)
    first = start - one * ((start.weekday() - recur.DAYS.index(r.get("WKST", "MO"))) % 7) if freq == "WEEKLY" else start
    step = {"DAILY": n, "WEEKLY": 7 * n}.get(freq)
    i = max(0, (lo - first).days // step - 1) if step and "COUNT" not in r else 0

    def right(d: dt.date, begin: dt.date, end: dt.date) -> bool:
        """Is the day named — an ordinal («the second Tuesday») is counted from begin to end."""
        if months and d.month not in months:
            return False
        if dates and d.day not in dates and d.day - calendar.monthrange(d.year, d.month)[1] - 1 not in dates:
            return False
        return not days or any(w == d.weekday() and k in (0, (d - begin).days // 7 + 1, -((end - d).days // 7) - 1) for k, w in days)

    while True:
        if step:
            begin = first + one * (i * step)
            end = begin + one * (6 if freq == "WEEKLY" else 0)
        else:
            y, m = divmod(start.year * 12 + (start.month - 1 if freq == "MONTHLY" else 0) + i * n * (1 if freq == "MONTHLY" else 12), 12)
            begin = dt.date(y, m + 1, 1)
            end = dt.date(y, 12, 31) if freq == "YEARLY" else dt.date(y, m + 1, calendar.monthrange(y, m + 1)[1])
        if begin > hi:
            return
        i += 1
        spans = [(begin, end)]
        if freq == "YEARLY" and months:                                      # there an ordinal is of the month
            spans = [(dt.date(y, k, 1), dt.date(y, k, calendar.monthrange(y, k)[1])) for k in sorted(set(months))]
        got = []
        for a, b in spans:
            if freq == "WEEKLY" and not days:
                a = b = a + one * ((start.weekday() - a.weekday()) % 7)
            elif freq in ("MONTHLY", "YEARLY") and not days and not dates:   # the start's own day, when there is one
                if freq == "YEARLY" and not months:
                    a = dt.date(y, start.month, 1)
                if start.day > calendar.monthrange(a.year, a.month)[1]:
                    continue
                a = b = a.replace(day=start.day)
            got += [d for d in (a + one * k for k in range((b - a).days + 1)) if right(d, a, b)]
        if places:
            got = sorted({got[p - 1 if p > 0 else p] for p in places if abs(p) <= len(got)})
        yield from (d for d in got if start <= d <= hi)


def series(e: dict, start: Time, at: dt.datetime, till: float) -> tuple[str, list | None]:
    """The entry's rule → (recur.py's line, None), or ("", each of its starts in the window, on the wall clock)."""
    r = dict(p.split("=", 1) for p in e["RRULE"][1].upper().strip().strip(";").split(";") if "=" in p) if "RRULE" in e else {}
    more = [Time(p, v, start.tz).at(start.tz) for p, vs in e["RDATE"] if p.get("VALUE") != "PERIOD" for v in vs.split(",")]
    if not r:
        return ("", sorted({start.wall, *more})) if more else ("", None)
    if r.get("FREQ") not in recur.FREQS[:4] or {"BYHOUR", "BYMINUTE", "BYSECOND"} & set(r):
        raise Left("a repeat finer than a day")
    if "UNTIL" in r:
        end = Time({}, r["UNTIL"], start.tz)
        last = end.at(start.tz)
        if not end.day and not start.day and last.time() < start.wall.time():
            last -= dt.timedelta(days=1)                                     # that day's time is after it
        r["UNTIL"] = last.date().isoformat()
        if last.date() < start.wall.date():
            return "", sorted({start.wall, *more})                           # only the first
    line = None if more else kept(r, start.wall)
    if line:
        return line, None
    lo, hi = (at - BACK).date(), (at + AHEAD).date()
    if "UNTIL" in r:
        hi = min(hi, dt.date.fromisoformat(r["UNTIL"]))
    count = r.get("COUNT", "")
    if count and not re.fullmatch(r"[1-9]\d{0,4}", count):
        raise Left("a repeat that is not kept here")
    starts = []
    for i, d in enumerate(walk(r, start.wall.date(), lo, hi)):
        if (count and i >= int(count)) or time.monotonic() > till:
            break
        if d >= lo:
            starts.append(dt.datetime.combine(d, start.wall.time()))
    return "", sorted({*starts, *more})


def entry(e: dict, start: Time, tz: str) -> dict:
    """What an entry says, but its repeat."""
    if "DTEND" in e:
        end = Time(*e["DTEND"], start.tz)
        if end.day != start.day:
            raise Left("a day that ends at an hour")
        long = end.at(start.tz) - start.wall
    else:
        long = length(e["DURATION"][1]) if "DURATION" in e else dt.timedelta(days=1 if start.day else 0)
    if start.day:
        long -= dt.timedelta(days=1)                                         # the file's end is the day after the last
    long = min(max(long, dt.timedelta()), LONGEST)
    text = lambda k: e[k][1] if k in e else ""                               # noqa: E731
    link = next((v for v in (words(text(k)).strip() for k in ("X-GOOGLE-CONFERENCE", "URL"))
                 if re.match(r"https://\S+$", v) and len(v) <= 1000), "")
    return {"title": " ".join(words(text("SUMMARY")).split())[:200] or "—", "all_day": start.day, "tz": start.tz, "long": long,
            "place": " ".join(words(text("LOCATION")).split())[:300], "link": link, "notes": plain(text("DESCRIPTION"))[:4000]}


def stamped(e: dict, wall: dt.datetime, tz: str) -> dict:
    """One entry at its wall clock. One that happens once is written on this DGO's clock."""
    e, long = dict(e), e["long"]
    del e["long"]
    end = wall + long
    if not e["all_day"] and not e.get("repeat") and e["tz"] != tz:
        there, here = recur.zone(e["tz"]), recur.zone(tz)
        wall, end = ((w.replace(tzinfo=there).astimezone(here).replace(tzinfo=None)) for w in (wall, end))
        end = max(wall, end)
        e["tz"] = tz
    return {**e, "start": recur.key(wall, e["all_day"]), "end": recur.key(end, e["all_day"])}


def vevents(text: str, only: tuple = ()):
    """The file's VEVENTs, one at a time: {NAME: (params, value), EXDATE and RDATE: every one}; its own name and zone
    come first, as {"X-WR-CALNAME": …, "X-WR-TIMEZONE": …} — wherever in it they are."""
    if not re.match(r"\ufeff?\s*BEGIN:VCALENDAR", text, re.I):
        raise Not("this address gives no calendar")
    if not re.search(r"END:VCALENDAR\s*\Z", text[-200:], re.I):             # cut short: the rest is not «gone»
        raise Not("this calendar came cut short")
    yield {k.upper(): v.strip() for k, v in re.findall(r"(?im)^(X-WR-CALNAME|X-WR-TIMEZONE)[^:\r\n]{0,200}:([^\r\n]{0,300})", text)}
    e, inside = None, []
    for k, p, v in lines(text, only):
        if k == "BEGIN":
            inside = [*inside[-9:], v.strip().upper()]
            if inside[-1] == "VEVENT":
                e = {"EXDATE": [], "RDATE": []}
        elif k == "END":
            if inside and inside.pop() == "VEVENT" and e is not None:
                yield e
                e = None
        elif inside and inside[-1] == "VEVENT" and e is not None:            # not an alarm's own lines
            if k in ("EXDATE", "RDATE"):
                e[k].append((p, v))
            else:
                e.setdefault(k, (p, v))


def title(text: str) -> str:
    return words(next(vevents(text)).get("X-WR-CALNAME", ""))[:60].strip()


def read(text: str, tz: str, at: dt.datetime | None = None) -> dict:
    at, till = (at or dt.datetime.now(UTC)).astimezone(UTC), time.monotonic() + SECONDS
    rows = vevents(text, ("BEGIN", "END", "UID", "RECURRENCE-ID"))
    own = next(rows).get("X-WR-TIMEZONE", "")
    try:
        own = zone(own) if own else tz
    except Left:
        own = tz
    moved, out, left, now = {}, {}, {}, at.replace(tzinfo=None)
    for e in rows:                                       # the times of a series that stand alone, by the moment they were
        if "RECURRENCE-ID" in e and "UID" in e:
            moved.setdefault(e["UID"][1], []).append(e["RECURRENCE-ID"])
    lo, hi, far = (at - BACK).date(), (at + AHEAD).date(), 0

    def nearest() -> int:
        """The MOST entries nearest to now stay → how many went. A rule is one entry, and always now."""
        if len(out) <= MOST:
            return 0
        away = sorted(out, key=lambda k: dt.timedelta() if out[k].get("repeat") else abs(dt.datetime.fromisoformat(out[k]["start"]) - now))
        for k in away[MOST:]:
            del out[k]
        return len(away) - MOST

    rows = vevents(text)
    next(rows)
    for n, e in enumerate(rows):
        if time.monotonic() > till:
            raise Not("this calendar is too big")
        try:
            if e.get("STATUS", ("", ""))[1].strip().upper() == "CANCELLED":
                continue
            if "DTSTART" not in e:
                raise Left("a time that is none")
            start = Time(*e["DTSTART"], own)
            uid, one = e["UID"][1] if "UID" in e else f"no-uid-{n}", "RECURRENCE-ID" in e
            if one and "RANGE" in e["RECURRENCE-ID"][0]:
                left["the later times of a series that was moved"] = left.get("the later times of a series that was moved", 0) + 1
            whole, line, starts, skips = entry(e, start, tz), "", None, set()
            if not one:
                line, starts = series(e, start, at, till)
                skips = {Time(p, v, start.tz).at(start.tz) for p, vs in e["EXDATE"] for v in vs.split(",") if v.strip()}
                skips |= {Time(p, v, start.tz).at(start.tz) for p, v in moved.get(uid, ())}
            key = f"{uid}/{e['RECURRENCE-ID'][1]}" if one else uid
            if line:
                made = {**stamped({**whole, "repeat": line}, start.wall, tz), "key": key}
                last = recur.rule(line)["until"]
                if start.wall.date() > hi or (last and last + whole["long"] < lo):
                    continue
                made["skips"] = sorted(recur.key(w, start.day) for w in skips)[-1000:]
                out[key] = made
                continue
            if starts is not None:
                whole["notes"] = whole["notes"][:1000]
            for w in [start.wall] if starts is None else starts:
                if w in skips or w.date() > hi or (w + whole["long"]).date() < lo:
                    continue
                k = key if starts is None else f"{key}/{recur.key(w, start.day)}"
                out[k] = {**stamped(whole, w, tz), "key": k}
            if len(out) > 2 * MOST:
                far += nearest()
        except (Left, recur.Bad, OverflowError) as x:
            why = str(x) if isinstance(x, Left) else "a time that is none"
            left[why] = left.get(why, 0) + 1
    far += nearest()
    if far:
        left["too many: the farthest from today"] = far
    return {"name": title(text), "events": list(out.values()), "left": left}
