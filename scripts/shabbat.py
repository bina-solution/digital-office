#!/usr/bin/env python3
"""The office's Shabbat clock: when this week's Shabbat starts and ends, and which of its ten phases is now.

The owner, 2026-11-27: «there should be a shabat protocol where you analyse the entire week on all dgos all tasks
progress and goals and you create the next [version] … from now you need to be aware on when shabat start and be
prapared for full autonomous beeing. Alwase plan your time devide the 24h to 10». The protocol is
context/private/docs/shabbat-protocol.md; this file is only its clock — no network, no state.

    python3 scripts/shabbat.py            # this week's window and its ten phases
    python3 scripts/shabbat.py --now      # one JSON line: in Shabbat or not, the phase, minutes to the start
    python3 scripts/shabbat.py --date 2026-12-04 --now

The window: candle lighting (Friday's sunset − DGO_SHABBAT_CANDLES_MIN, 18 by default) to the stars of Saturday
night (the sun 8.5° under the horizon). Sun times by the NOAA almanac formula, good to a minute or two — the 18 minutes
are the margin. The place: DGO_SHABBAT_LAT / DGO_SHABBAT_LON / DGO_SHABBAT_TZ, Tel Aviv by default.
"""
import datetime as dt
import json
import math
import os
import sys
import zoneinfo

# the phases and slices print Hebrew: on Windows stdout is the ANSI codepage and would die on them (G10)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

LAT =float(os.environ.get("DGO_SHABBAT_LAT") or 32.0853)
LON = float(os.environ.get("DGO_SHABBAT_LON") or 34.7818)
TZ = zoneinfo.ZoneInfo(os.environ.get("DGO_SHABBAT_TZ") or "Asia/Jerusalem")
CANDLES_MIN = int(os.environ.get("DGO_SHABBAT_CANDLES_MIN") or 18)
SUNSET_ZENITH = 90.833          # the official sunset: refraction and the sun's radius
STARS_ZENITH = 98.5             # three stars: the sun 8.5° under the horizon

# The owner's ten, in his order and his words.
PHASES = [
    ("idea", "The idea — study it at its most basic level and its biggest ambitions"),
    ("owner-will", "Owner will"),
    ("context", "Context build"),
    ("action-plan", "Aggressive action plan"),
    ("repair", "Repair and cleanup, optimisation attention"),
    ("consolidation", "Full source code and plan consolidation"),
    ("finality", "Critical finality assessment — what makes it really final, real world, end game"),
    ("glim", "Glim — the ideal interface: everything facing out from the product, unified, DGO quality"),
    ("basic", "Basic — draw the final basic shapes and minimal bits of the product's source and release the version"),
    ("kinghood", "Kinghood — every resource; every available DGO on the version like real users; their feedback "
                 "heard and solved wisely; the final version released"),
]


def _sun(day: dt.date, zenith: float) -> dt.datetime:
    """The evening moment the sun reaches `zenith` on `day`, in UTC (NOAA's almanac algorithm)."""
    rad, deg = math.radians, math.degrees
    n = day.timetuple().tm_yday
    lng_hour = LON / 15
    t = n + (18 - lng_hour) / 24
    m = 0.9856 * t - 3.289
    l = (m + 1.916 * math.sin(rad(m)) + 0.020 * math.sin(rad(2 * m)) + 282.634) % 360
    ra = deg(math.atan(0.91764 * math.tan(rad(l)))) % 360
    ra = (ra + (math.floor(l / 90) * 90 - math.floor(ra / 90) * 90)) / 15
    sin_dec = 0.39782 * math.sin(rad(l))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(rad(zenith)) - sin_dec * math.sin(rad(LAT))) / (cos_dec * math.cos(rad(LAT)))
    h = deg(math.acos(max(-1.0, min(1.0, cos_h)))) / 15
    ut = (h + ra - 0.06571 * t - 6.622 - lng_hour) % 24
    return dt.datetime.combine(day, dt.time(0), dt.timezone.utc) + dt.timedelta(hours=ut)


def window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """This week's Shabbat around `now`: the one in progress, else the next one."""
    local = now.astimezone(TZ).date()
    friday = local - dt.timedelta(days=(local.weekday() - 4) % 7)          # weekday(): Friday = 4
    for f in (friday, friday + dt.timedelta(days=7)):
        start = (_sun(f, SUNSET_ZENITH) - dt.timedelta(minutes=CANDLES_MIN)).astimezone(TZ)
        end = _sun(f + dt.timedelta(days=1), STARS_ZENITH).astimezone(TZ)
        if now < end:
            return start, end
    raise AssertionError("unreachable")


def phases(start: dt.datetime, end: dt.datetime) -> list[dict]:
    step = (end - start) / len(PHASES)
    return [{"n": i + 1, "key": k, "name": name, "starts": (start + step * i).isoformat(timespec="minutes"),
             "ends": (start + step * (i + 1)).isoformat(timespec="minutes")} for i, (k, name) in enumerate(PHASES)]


def slices(phase: dict) -> list[dict]:
    """A phase cut again into ten, each one the phase seen through one of the ten (the owner, 2026-11-27: «לחלק כל
    עשירית לעוד עשר ולעבור על כל ההקשרים בהקשר של העשירית שרץ עכשו» — the idea through the idea, the idea through the
    owner's will, the idea through the context … then the owner's will through the idea, and so on)."""
    a, b = dt.datetime.fromisoformat(phase["starts"]), dt.datetime.fromisoformat(phase["ends"])
    step = (b - a) / len(PHASES)
    return [{"n": f"{phase['n']}.{j + 1}", "lens": k, "lens_name": name,
             "file": f"{phase['n']:02d}-{phase['key']}/{j + 1:02d}-{k}.md",
             "starts": (a + step * j).isoformat(timespec="minutes"),
             "ends": (a + step * (j + 1)).isoformat(timespec="minutes")} for j, (k, name) in enumerate(PHASES)]


def main(argv: list[str]) -> int:
    now = dt.datetime.now(TZ)
    if "--date" in argv:
        now = dt.datetime.fromisoformat(argv[argv.index("--date") + 1]).replace(hour=12, tzinfo=TZ)
    start, end = window(now)
    ps = phases(start, end)
    if "--now" in argv:
        inside = lambda x: dt.datetime.fromisoformat(x["starts"]) <= now < dt.datetime.fromisoformat(x["ends"])
        cur = next((p for p in ps if inside(p)), None)
        if cur is not None:
            cur = {**cur, "slice": next((s for s in slices(cur) if inside(s)), None)}
        print(json.dumps({"now": now.isoformat(timespec="minutes"), "in_shabbat": cur is not None,
                          "minutes_to_start": max(0, round((start - now).total_seconds() / 60)),
                          "shabbat_start": start.isoformat(timespec="minutes"),
                          "shabbat_end": end.isoformat(timespec="minutes"), "phase": cur}, ensure_ascii=False))
        return 0
    print(f"Shabbat {start:%a %Y-%m-%d %H:%M} → {end:%a %H:%M} ({TZ.key}; {(end - start).total_seconds() / 3600:.1f} h)")
    for p in ps:
        print(f"  {p['n']:>2}. {p['starts'][11:16]}–{p['ends'][11:16]}  {p['name']}")
        if "--all" in argv:
            for s in slices(p):
                print(f"      {s['n']:>5} {s['starts'][11:16]}–{s['ends'][11:16]}  through «{s['lens']}»")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
