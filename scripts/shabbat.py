#!/usr/bin/env python3
"""The office's Shabbat clock: when this week's Shabbat starts and ends, and which of its ten phases is now.

The owner, 2026-11-27: «there should be a shabat protocol where you analyse the entire week on all dgos all tasks
progress and goals and you create the next [version] … from now you need to be aware on when shabat start and be
prapared for full autonomous beeing. Alwase plan your time devide the 24h to 10». The protocol is
context/private/docs/shabbat-protocol.md; this file is only its clock — no network, no state.

    python3 scripts/shabbat.py            # this week's window and its ten phases
    python3 scripts/shabbat.py --now      # one JSON line: in Shabbat or not, the phase, minutes to the start
    python3 scripts/shabbat.py --date 2026-12-04 --now
    python3 scripts/shabbat.py start [hours] [w1,…,w10]       # «פרוטוקול שבת»: a run from now (none if one is on)
    python3 scripts/shabbat.py daily HH:MM [hours] [w1,…,w10] # every day a run (`daily off` to stop)
    python3 scripts/shabbat.py kick       # the host timer's: a run whose window opened is started by the office
    python3 scripts/shabbat.py install    # that timer (systemd, every 5 minutes, as the checkout's owner)

STARTING (DGO-3118, the owner 2026-12-09 ~17:58: «every day has like a basic schedule of working like Sabbath … the
time is divided into 10 … «פרוטוקול שבת» starts it»). `start` and `daily` write the declared windows below; `kick`,
every 5 minutes from the host's timer, finds a run whose window has opened and has no `.started` mark in its notes,
and runs `scripts/shabbat-on-start.sh <notes> <start> <end>` — where the manager session is started (the bina-claude
door). The mark is the run's own (`.started-HHMM`, its start: two runs may share a date's folder), claimed before
the hook runs and kept when it answers 0, with a log line. No hook: nothing is marked, the run waits for it. A hook
that fails is tried again, three times in all, each try after a failure through the next app of VIA (as a revive is:
one blocked driver never takes the whole run, DGO-4334), then said once in the log; one that does not answer in
DGO_SHABBAT_HOOK_S (120) may have started the session, so it keeps the mark and is never run again for that run. The
hook is the one judge of a run already being worked by hand: it must start nothing twice. An app asks for a run by
writing `shabbat-start` ([hours] [weights]) in its state folder (data/<app>/state/ — the group's «פרוטוקול שבת»):
`kick` takes each such file once, by its path and time, never deletes it (the folder may be root's), and only
remembers one first seen over 30 minutes after it was written. `start` and `daily` say who will kick the run here.

`--now` also says the run's DUTY, so a run that wakes by itself knows its job from the clock alone (the owner,
2026-12-04: «זה גם נכנס לאט לאט כפיצר של הלשכה ואני לא יצתרך להגיד את זה כל פעם לפני שבת»): «prep» in the
DGO_SHABBAT_PREP_HOURS (8) before the start, «shabbat» inside the window, «report» in the 3 hours after its end,
«none» otherwise — and `notes`, that Shabbat's folder: context/private/daily/<Friday>-fri/shabbat/ (the owner,
2026-11-29: «דיילי ואז בתוכו … תיקייה לכל תאריך»).

The window: candle lighting (Friday's sunset − DGO_SHABBAT_CANDLES_MIN, 18 by default) to the stars of Saturday
night (the sun 8.5° under the horizon). Sun times by the NOAA almanac formula, good to a minute or two — the 18 minutes
are the margin. The place: DGO_SHABBAT_LAT / DGO_SHABBAT_LON / DGO_SHABBAT_TZ, Tel Aviv by default.
"""
import contextlib
import datetime as dt
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import zoneinfo
from pathlib import Path

# the phases and slices print Hebrew: on Windows stdout is the ANSI codepage and would die on them (G10)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

LAT =float(os.environ.get("DGO_SHABBAT_LAT") or 32.0853)
LON = float(os.environ.get("DGO_SHABBAT_LON") or 34.7818)
TZ = zoneinfo.ZoneInfo(os.environ.get("DGO_SHABBAT_TZ") or "Asia/Jerusalem")
CANDLES_MIN = int(os.environ.get("DGO_SHABBAT_CANDLES_MIN") or 18)
PREP_HOURS = float(os.environ.get("DGO_SHABBAT_PREP_HOURS") or 8)
REPORT_HOURS = 3
NOTES_ROOT = "context/private/daily"
EXTRA_FILE = os.environ.get("DGO_SHABBAT_EXTRA_FILE") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", NOTES_ROOT, "extra-windows.txt")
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


def declared(now: dt.datetime | None = None) -> list[tuple[dt.datetime, dt.datetime, tuple]]:
    """Windows the owner declared on other days (the owner, 2026-12-09: «it's not about the day. It's about just a
    period of 24 hours … just like Shabbat»): one per line of EXTRA_FILE, «<start, ISO> <hours> [<w1,…,w10>]», #
    comments allowed; a bare start is local time. The optional ten weights size the phases (2,2,2,3,3,3,3,2,2,2: the
    phases fitted to four quarters of six hours — last Shabbat's review, 2026-12-09). A line that cannot be read is
    skipped, never fatal.
    «daily <HH:MM> <hours> [<w1,…,w10>]» is the same window EVERY day (the owner, 2026-12-09 ~17:58: «every day has like a
    basic schedule of working like Sabbath … the time is divided into 10», DGO-3118) — expanded around `now`; a day whose
    window would touch this week's Shabbat is left out: Shabbat runs as itself."""
    out = []
    try:
        with open(EXTRA_FILE, encoding="utf-8") as f:
            rows = f.read().splitlines()
    except OSError:
        return out
    for row in rows:
        parts = row.split("#", 1)[0].split()
        daily = bool(parts) and parts[0] == "daily"
        if daily:
            parts = parts[1:]
        if len(parts) not in (2, 3):
            continue
        try:
            hours = float(parts[1])
            weights = tuple(float(w) for w in parts[2].split(",")) if len(parts) == 3 else ()
            starts = ([dt.datetime.combine(d, dt.time.fromisoformat(parts[0]), TZ) for d in _days_around(now)]
                      if daily else [dt.datetime.fromisoformat(parts[0])])
        except ValueError:
            continue
        if weights and (len(weights) != len(PHASES) or min(weights) <= 0):
            weights = ()
        for at in starts:
            at = at.astimezone(TZ) if at.tzinfo else at.replace(tzinfo=TZ)
            span = (at.replace(second=0, microsecond=0),
                    (at + dt.timedelta(hours=hours)).replace(second=0, microsecond=0), weights)
            if daily:
                s_start, s_end = window(span[0])
                # …and a day that starts on Shabbat's date: notes() would give both one folder (DGO-3118's reader)
                if s_start.date() == span[0].date() or (span[0] < s_end and s_start <= span[0]):
                    continue
                # a day that runs INTO Shabbat ends where Shabbat begins: dropping it left the day before Shabbat
                # with no run at all — Thursday 18:00 to Friday's candles, 22 hours a week (DGO-4099's reader)
                if span[0] < s_start < span[1]:
                    span = (span[0], s_start.replace(second=0, microsecond=0), weights)
            out.append(span)
    return out


def _days_around(now: dt.datetime | None) -> list[dt.date]:
    """The days a daily window is expanded on: yesterday (a run still going) to a week ahead."""
    today = (now or dt.datetime.now(TZ)).astimezone(TZ).date()
    return [today + dt.timedelta(days=k) for k in range(-1, 8)]


def window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime]:
    """This week's Shabbat around `now`: the one in progress, else the next one — (start, end), nothing else. Other
    code loads this function from the file and unpacks two (the group relay's quiet hours, apps/azaria-group/relay/
    reports.py, on every office), and the relay is quiet on SHABBAT only: a declared window is a work clock, not
    silence — so declared windows live in run_window(), never here."""
    local = now.astimezone(TZ).date()
    friday = local - dt.timedelta(days=(local.weekday() - 4) % 7)          # weekday(): Friday = 4
    for f in (friday, friday + dt.timedelta(days=7)):
        start = (_sun(f, SUNSET_ZENITH) - dt.timedelta(minutes=CANDLES_MIN)).astimezone(TZ)
        end = _sun(f + dt.timedelta(days=1), STARS_ZENITH).astimezone(TZ)
        start, end = start.replace(second=0, microsecond=0), end.replace(second=0, microsecond=0)  # what is printed
        if now < end:
            return start, end
    raise AssertionError("unreachable")


def run_window(now: dt.datetime) -> tuple[dt.datetime, dt.datetime, tuple]:
    """The run's window around `now`: this week's Shabbat or a declared window (EXTRA_FILE), whichever comes first
    among those not yet ended — and its phase weights (() = ten equal phases)."""
    start, end = window(now)
    return min([(start, end, ())] + [w for w in declared(now) if now < w[1]], key=lambda w: w[0])


_PROGRESS = re.compile(r"^- (\d\d:\d\d) progress .*?likely done, not closed \d+ \(([^)]*)\)")
_SWEPT = re.compile(r"sweep of «likely»", re.I)


def sweep_due(log_path) -> dict | None:
    """The hour's «likely» sweep, while it is still owed (the audit, 2026-12-10 00:28: «corrections that travel by message
    fade — put this one in the protocol»). progress.py writes each hour's line into the run's log.md with «likely done,
    not closed N (refs)»; until a line after it says «sweep of «likely»», `--now` carries it, so a manager (or its
    successor) does it first, before the cell's lens: each item a live read and a close, or one line of what is left."""
    try:
        lines = Path(log_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for i in range(len(lines) - 1, -1, -1):
        m = _PROGRESS.match(lines[i])
        if m:
            if any(_SWEPT.search(x) for x in lines[i + 1:]):
                return None
            refs = m.group(2).split()
            return {"since": m.group(1), "likely": refs,
                    "do": "first, before the cell's lens: each a live read and a close, or one line of what is left; "
                          "then a line in log.md that says «sweep of «likely»»"} if refs else None
    return None


def notes(start: dt.datetime) -> str:
    """The Shabbat's folder: its Friday's day folder, named by date and weekday (2026-12-04-fri)."""
    return f"{NOTES_ROOT}/{start:%Y-%m-%d}-{start:%a}".lower() + "/shabbat"


def duty(now: dt.datetime) -> tuple[str, dt.datetime, dt.datetime, tuple]:
    """What a run does now, and the Shabbat it concerns: the one just ended while its report is due, else this week's."""
    cur = run_window(now)
    if cur[0] <= now < cur[1]:                 # a run that began outranks yesterday's report hours (back-to-back days)
        return ("shabbat",) + cur
    start, end, weights = run_window(now - dt.timedelta(hours=REPORT_HOURS))
    if end <= now:
        if not (ROOT / notes(start) / "report.md").exists():
            return "report", start, end, weights
        # its report is out: the next run's prep, not three more hours of «report» — on 12-11 the 12-10 run's report
        # hours hid that Shabbat's prep, and the tick read «report written» as «manager, go» (DGO-3244)
        start, end, weights = cur
    if start <= now:
        return "shabbat", start, end, weights
    return ("prep" if start - now <= dt.timedelta(hours=PREP_HOURS) else "none"), start, end, weights


def phases(start: dt.datetime, end: dt.datetime, weights: tuple = ()) -> list[dict]:
    weights = weights or (1,) * len(PHASES)
    unit, edges = (end - start) / sum(weights), [0.0]
    for w in weights:
        edges.append(edges[-1] + w)
    at = lambda i: (start + unit * edges[i]).isoformat(timespec="minutes")
    return [{"n": i + 1, "key": k, "name": name, "starts": at(i), "ends": at(i + 1)} for i, (k, name) in enumerate(PHASES)]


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


REAL = (re.compile(r"\b[0-9a-f]{9,40}\b"),                  # a commit
        re.compile(r"\b(?:DGO|MEET)-\d+\b"),                  # an item opened, closed, folded
        re.compile(r"`[^`]+`[^\n]*\d"))                       # a command with a number beside it


def check_cell(text: str, starts: dt.datetime, ends: dt.datetime) -> dict:
    """A cell is WORKED, not written (the owner, 2026-12-09 16:06, DGO-3103: «you must use 100% of each cells time … ask
    all the right questions and complete real work»): its stamped entries («- HH:MM …») cover ≥ 80 % of its window, and
    ≥ 3 of its lines carry real work — a commit, an item, a command with its number. Counted, never judged."""
    stamps = []
    for m in re.finditer(r"^- (\d{2}):(\d{2})\b", text, re.M):
        at = starts.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        if at < starts - dt.timedelta(hours=12):
            at += dt.timedelta(days=1)                        # a window across midnight
        stamps.append(at)
    window = (ends - starts).total_seconds()
    cover = 0.0
    if stamps and window > 0:
        lo, hi = max(min(stamps), starts), min(max(stamps), ends)
        cover = max(0.0, (hi - lo).total_seconds()) / window
    real = sum(1 for line in text.splitlines() if any(r.search(line) for r in REAL))
    return {"stamps": len(stamps), "cover_pct": round(cover * 100), "real": real,
            "worked": cover >= 0.8 and real >= 3}


# ── starting a run (DGO-3118) ─────────────────────────────────────────────────────────────────────────────────
ROOT = Path(os.environ.get("DGO_SHABBAT_ROOT") or Path(__file__).resolve().parent.parent)
WEIGHTS = "2,2,2,3,3,3,3,2,2,2"        # the phases fitted to four quarters of six hours (last Shabbat's review)
UNIT = "dgo-shabbat"
HOOK = "scripts/shabbat-on-start.sh"
REQUESTS = os.environ.get("DGO_SHABBAT_REQUESTS") or "data/*/state/shabbat-start"
TRIES = 3
FRESH_MIN = 30                         # a request first seen older than this is remembered, never run
HOOK_S = int(os.environ.get("DGO_SHABBAT_HOOK_S") or 120)
SILENT_MIN = 60                        # a started run whose manager wrote nothing this long is revived (DGO-3244)
OFFICE_WRITES = ("log.md", "queue.md", "live.md")  # what the office writes into a run by itself — its hourly progress
                                       # (scripts/progress.py) and Azaria Live's guard (scripts/azaria-live.py): no manager
LIVE = "scripts/azaria-live.py"        # Azaria Live (DGO-4099): its guard runs on this clock's tick, and while it is on it
                                       # is the one judge of a silent manager — it watches every slot, not every hour
VIA = ("bina-claude", "office")        # who the revives open the manager in, in turn: the Claude app, then the office's
                                       # own agent — whichever app declares office-agent (azaria on the HP since DGO-3933;
                                       # a name here broke the revive the day bina-ds was switched off)
UNIT_DIR = Path(os.environ.get("DGO_SHABBAT_UNIT_DIR") or "/etc/systemd/system")
_held = 0                              # the declared windows' lock, held by this process (requests → start_run)


@contextlib.contextmanager
def _locked():
    """One writer of the declared windows at a time: the timer's kick taking a request and a `start` by hand."""
    global _held
    try:
        import fcntl
    except ImportError:                 # Windows: no second writer runs there
        fcntl = None
    if _held or fcntl is None:
        _held += 1
        try:
            yield
        finally:
            _held -= 1
        return
    path = EXTRA_FILE + ".lock"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        _own(path)
        fcntl.flock(f, fcntl.LOCK_EX)
        _held += 1
        try:
            yield
        finally:
            _held -= 1
            fcntl.flock(f, fcntl.LOCK_UN)


def unit_name() -> str:
    """dgo-shabbat, or dgo-shabbat-<project> beside another office's on the same server (scripts/office_unit.py,
    DGO-3588: one fixed name let the second office's install rewrite the first's unit with its own checkout)."""
    try:
        spec = importlib.util.spec_from_file_location("office_unit", Path(__file__).resolve().parent / "office_unit.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.name(UNIT, ROOT, UNIT_DIR)
    except Exception:                            # the name it always had: a run that cannot ask still installs
        return UNIT


def _kicker() -> str:
    """Who starts a declared run on this host: the timer, when it is enabled here — else nobody, and it is said. In a
    container the host's own unit dir is not this one's — unless a unit dir was named (DGO_SHABBAT_UNIT_DIR): then
    that dir is the answer, wherever it runs (the tests on the CI runner, itself a container; G72 on a170cc8ce)."""
    unit = unit_name()
    if Path("/.dockerenv").exists() and not os.environ.get("DGO_SHABBAT_UNIT_DIR"):
        return f"the host's {unit}.timer, where it is enabled (this ran in a container)"
    if (UNIT_DIR / "timers.target.wants" / f"{unit}.timer").exists():
        return f"{unit}.timer"
    return f"nothing on this host: `dgo shabbat install` puts {unit}.timer here"


WORKED_MIN = 30


def _worked(d: Path, now: dt.datetime) -> str:
    """A run's folder written by people in the last WORKED_MIN: it is being worked by hand (a manager started in its
    prep), so the start hook is not run for it. The kick's own marks (dot files) never count; a time ahead of `now`
    neither (a clock not trusted is no proof of work)."""
    try:
        files = [(p.stat().st_mtime, p.name) for p in d.iterdir() if not p.name.startswith(".") and p.is_file()]
    except OSError:
        return ""
    if not files:
        return ""
    t, name = max(files)
    at = dt.datetime.fromtimestamp(t, TZ)
    return f"{name} written {at:%H:%M}" if dt.timedelta(0) <= now - at <= dt.timedelta(minutes=WORKED_MIN) else ""


def _own(path) -> None:
    """What root writes here belongs to the checkout's owner: a root file breaks the owner's next run."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        st = ROOT.stat()
        try:
            os.chown(path, st.st_uid, st.st_gid)
        except OSError:
            pass


def _lines() -> list[str]:
    try:
        with open(EXTRA_FILE, encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _write(lines: list[str]) -> None:
    folder = os.path.dirname(os.path.abspath(EXTRA_FILE))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".extra-windows.", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, EXTRA_FILE)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    _own(EXTRA_FILE)


def _shape(hours: str, weights: str) -> tuple[float, str]:
    h = float(hours)
    w = [float(x) for x in weights.split(",")]
    if not (math.isfinite(h) and 1 <= h <= 72) or len(w) != len(PHASES) or not all(math.isfinite(x) and x > 0 for x in w):
        raise ValueError(f"hours 1–72 and ten positive weights (got {hours} {weights})")
    return h, ",".join(_num(x) for x in w)


def _num(x: float) -> str:
    """A number as the declared windows hold it: short, and read back as the very same number (7h17m stays 7h17m)."""
    return f"{x:g}" if float(f"{x:g}") == x else repr(x)


def start_run(now: dt.datetime, hours: str = "24", weights: str = WEIGHTS) -> dict:
    """«פרוטוקול שבת»: a run from now — unless one is on, which is said and nothing is written. A run that would reach
    into this week's Shabbat ends where it starts (Shabbat runs as itself); one that would be under an hour is refused."""
    with _locked():
        job, s, e, _ = duty(now)
        if job == "shabbat":
            return {"started": False, "running": f"{s:%Y-%m-%d %H:%M} → {e:%m-%d %H:%M}"}
        h, w = _shape(hours, weights)
        at = now.astimezone(TZ).replace(second=0, microsecond=0)
        # a run's notes are its date's folder (notes()): a second run starting on that date would read the first one's
        # report and phases as its own — so a date holds one run (per-run folders: the protocol's, after a run ends)
        s_start, _ = window(at)
        other = [w0 for w0, _, _ in declared(at) if w0.date() == at.date() and w0 != at]
        if s_start.date() == at.date() or other:
            raise ValueError(f"today's folder ({notes(at)}) is the run of "
                             f"{(s_start if s_start.date() == at.date() else other[0]):%a %H:%M}: one run a date")
        clipped = {}
        if at < s_start < at + dt.timedelta(hours=h):
            h = (s_start - at).total_seconds() // 60 / 60
            clipped = {"clipped": f"ends as Shabbat starts ({s_start:%a %H:%M})"}
        _write(_lines() + [f"{at.isoformat(timespec='minutes')} {_num(h)} {w}  "
                           f"# started {at:%Y-%m-%d %H:%M} (shabbat.py start)"])
    return {"started": True, "window": f"{at:%Y-%m-%d %H:%M} → {at + dt.timedelta(hours=h):%m-%d %H:%M}", **clipped,
            "kick": _kicker()}


def set_daily(spec: list[str]) -> dict:
    """`daily HH:MM [hours] [weights]` — the ONE daily line, replacing any before it; `daily off` removes it."""
    if not spec:
        raise ValueError("daily HH:MM [hours] [w1,…,w10] — or `daily off`")
    with _locked():
        keep = [ln for ln in _lines() if ln.split("#", 1)[0].split()[:1] != ["daily"]]
        if spec[:1] == ["off"]:
            _write(keep)
            return {"daily": "off"}
        hhmm = dt.time.fromisoformat(spec[0]).strftime("%H:%M")
        h, w = _shape(spec[1] if len(spec) > 1 else "24", spec[2] if len(spec) > 2 else WEIGHTS)
        _write(keep + [f"daily {hhmm} {_num(h)} {w}  # every day (shabbat.py daily)"])
    return {"daily": f"{hhmm} {h:g} h", "kick": _kicker()}


def requests(now: dt.datetime) -> list[dict]:
    """Runs asked for by apps (see the module's STARTING): each `shabbat-start` file once, keyed by its path and time;
    what was taken is remembered beside the declared windows."""
    seen_path = EXTRA_FILE + ".requests"
    out = []
    with _locked():
        try:
            with open(seen_path, encoding="utf-8") as f:
                seen = set(f.read().splitlines())
        except OSError:
            seen = set()
        for p in sorted(ROOT.glob(REQUESTS)):
            try:
                st = p.stat()
            except OSError:
                continue
            name = p.relative_to(ROOT).as_posix()
            key = f"{name}@{st.st_mtime_ns}"
            if key in seen:
                continue
            with open(seen_path, "a", encoding="utf-8", newline="\n") as f:   # remembered FIRST: never a loop
                f.write(key + "\n")
            _own(seen_path)
            asked = dt.datetime.fromtimestamp(st.st_mtime, TZ)
            if now - asked > dt.timedelta(minutes=FRESH_MIN):
                out.append({"from": name, "started": False,
                            "stale": f"asked {asked:%Y-%m-%d %H:%M}, seen over {FRESH_MIN} min later"})
                continue
            try:
                words = p.read_text(encoding="utf-8", errors="replace").split("#", 1)[0].split()[:2]
            except OSError:                      # a root-600 file: its time still says «now», with the defaults
                words = []
            try:
                got = start_run(now, *words)
            except ValueError as ex:
                got = {"started": False, "refused": str(ex)}
            except OSError as ex:                # said with the request's name: it is remembered, never silently lost
                got = {"started": False, "error": f"{type(ex).__name__}: {ex}"[:200]}
            out.append({"from": name, **got})
    return out


def _log(d: Path, line: str) -> None:
    with open(d / "log.md", "a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
    _own(d / "log.md")


def kick(now: dt.datetime) -> dict:
    """The office starts its run by itself (see the module's STARTING). Outside a run, or once marked: nothing. What it
    cannot write is answered, never raised: the timer runs it every 5 minutes."""
    try:
        return _kick(now)
    except OSError as ex:
        return {"kicked": False, "error": f"{type(ex).__name__}: {ex}"[:240]}


def _kick(now: dt.datetime) -> dict:
    asked = requests(now)
    job, s, e, _ = duty(now)
    said = {"asked": asked} if asked else {}
    if job != "shabbat":
        return {**said, "kicked": False, "duty": job}
    d = ROOT / notes(s)
    run = f"{s:%H%M}"                            # a run's own key: two runs may start on one date (a folder per date)
    mark = d / f".started-{run}"
    if mark.exists():
        marked = {**said, "kicked": False, "duty": job, "marked": mark.read_text(encoding="utf-8").strip()}
        return (None if _live_on() else _revive(d, run, now, s, e)) or marked
    failed = sorted(d.glob(f".start-failed-{run}-*")) if d.is_dir() else []
    if len(failed) >= TRIES:
        return {**said, "kicked": False, "duty": job, "gave_up": f"{HOOK} failed {len(failed)} times"}
    hook = ROOT / HOOK
    if not hook.is_file():
        return {**said, "kicked": False, "duty": job, "waiting": f"no {HOOK}: nothing starts this run, nothing marked"}
    for p in [d.parent, d]:
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
            _own(p)
    worked = "" if failed else _worked(d, now)   # after a failed try the folder holds the hook's own files
    try:                                         # the claim: one kick of two starts the run
        fd = os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return {**said, "kicked": False, "duty": job, "marked": "another kick took it"}
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{now:%Y-%m-%dT%H:%M} " + (f"already being worked ({worked})" if worked else "started by the office")
                + "\n")
    _own(mark)
    if worked:
        return {**said, "kicked": False, "duty": job, "marked": f"already being worked ({worked})"}
    # The first try goes where the hook's environment says; each try after a failure goes to the next app of VIA, as a
    # revive does. The 12-25 Shabbat's three tries all went to one blocked Claude driver and the run was lost (DGO-4334).
    rc, hook_said = _hook(d, s, e, VIA[len(failed) % len(VIA)] if failed else "")
    if rc == "timeout":                          # it may have started the session: never a second one
        with open(mark, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{now:%Y-%m-%dT%H:%M} the start hook did not answer: state unknown, not tried again\n")
        _log(d, f"- {now:%H:%M} the office ran this run's start hook and it did not answer — not tried again: "
                f"{hook_said} (scripts/shabbat.py kick, DGO-3118)")
        return {**said, "kicked": "unknown", "duty": job, "hook": hook_said}
    if rc != 0:                                  # not started: the mark goes, the next kick tries again
        os.replace(mark, d / f".start-failed-{run}-{now:%Y%m%dT%H%M%S}")
        if len(failed) + 1 >= TRIES:
            _log(d, f"- {now:%H:%M} the office could NOT start this run: {hook_said} ({TRIES} tries; "
                    f"scripts/shabbat.py kick, DGO-3118)")
        return {**said, "kicked": False, "duty": job, "failed": hook_said}
    # a start the door only queued is said as queued from the line's first words, never «started» (DGO-3703)
    began = "QUEUED this run's manager (not started yet)" if "QUEUED" in hook_said else "started this run by itself"
    _log(d, f"- {now:%H:%M} the office {began}: {s:%Y-%m-%d %H:%M} → {e:%m-%d %H:%M}, ten phases "
            f"(scripts/shabbat.py kick, DGO-3118) — {hook_said}")
    return {**said, "kicked": True, "notes": d.relative_to(ROOT).as_posix(), "hook": hook_said}


def _hook(d: Path, s: dt.datetime, e: dt.datetime, via: str = "") -> tuple:
    """Run the start hook for the run s → e; (rc, what it said). rc is "timeout" when it did not answer."""
    env = {**os.environ, "DGO_SHABBAT_VIA": via} if via else None
    # the hook's words go to a file, never a pipe: a child it leaves behind cannot hold this kick open
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out:
        try:
            r = subprocess.run(["bash", str(ROOT / HOOK), str(d), s.isoformat(timespec="minutes"),
                                e.isoformat(timespec="minutes")], cwd=str(ROOT), stdout=out, env=env,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=HOOK_S)
            rc = r.returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
        except OSError as ex:
            rc = None
            out.write(f"could not run it: {ex}")
        out.seek(0)
        words = out.read().strip()
    # the last line carries the start script's reason, the driver's own words (DGO-4334): room for both
    tail = words.splitlines()[-1][:300] if words else ""
    return rc, (f"{HOOK} " + (f"did not answer in {HOOK_S} s" if rc == "timeout" else f"rc {rc}")
                + (f": {tail}" if tail else ""))


def _revive(d: Path, run: str, now: dt.datetime, s: dt.datetime, e: dt.datetime) -> dict | None:
    """A started run whose manager went silent gets a new one (the 12-10 run: its manager stopped at 16:16 and the
    office counted «closed 0» for 22 hours, DGO-3244). Silent: nothing but OFFICE_WRITES written for SILENT_MIN —
    the office's own hourly progress writes log.md and queue.md, so neither is proof of a manager (the 12-16 run: its
    manager died at 23:09, queue.md took a line every hour, and nobody came for 16 hours). At most one revive per
    SILENT_MIN, each through the next app of VIA, so one provider's quota never holds the run."""
    try:
        times = [p.stat().st_mtime for p in [*d.glob("*"), *d.glob("*/*")] if p.is_file() and p.name not in OFFICE_WRITES
                 and not any(part.startswith(".") for part in p.relative_to(d).parts)]
    except OSError:
        return None
    last = dt.datetime.fromtimestamp(max(times), TZ) if times else s
    if now - max(last, s) < dt.timedelta(minutes=SILENT_MIN):
        return None
    revives = sorted(d.glob(f".revived-{run}-*"))
    if revives and now - dt.datetime.fromtimestamp(revives[-1].stat().st_mtime, TZ) < dt.timedelta(minutes=SILENT_MIN):
        return None
    if not (ROOT / HOOK).is_file():
        return None
    via = VIA[len(revives) % len(VIA)]
    m = d / f".revived-{run}-{now:%Y%m%dT%H%M%S}"
    try:                                         # the claim before the hook: two kicks never revive twice
        os.close(os.open(m, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
        os.utime(m, (now.timestamp(),) * 2)
    except OSError:
        return None
    rc, hook_said = _hook(d, s, e, via)
    try:
        m.write_text(f"{now:%Y-%m-%dT%H:%M} through {via}: {hook_said}\n", encoding="utf-8")
        os.utime(m, (now.timestamp(),) * 2)
        _own(m)
    except OSError:
        pass
    _log(d, f"- {now:%H:%M} the run's manager was silent since {last:%m-%d %H:%M}: revived through {via} — "
            f"{hook_said} (scripts/shabbat.py kick, DGO-3244)")
    return {"kicked": "revived", "via": via, "silent_since": f"{last:%Y-%m-%dT%H:%M}", "hook": hook_said}


def _live_on() -> bool:
    """Azaria Live is on: its state file says so (scripts/azaria-live.py, DGO_LIVE_FILE)."""
    path = os.environ.get("DGO_LIVE_FILE") or ROOT / NOTES_ROOT / "azaria-live.json"
    try:
        return bool(json.loads(Path(path).read_text(encoding="utf-8")).get("on"))
    except (OSError, ValueError, AttributeError):
        return False


def live_watch() -> dict | None:
    """Azaria Live's guard, on this tick (DGO-4099): off, or not here → nothing. It is handed off, never waited for —
    its doors may take minutes under load and the timer's oneshot has three — and it says what it did in the run's
    live.md and in its state; one guard at a time is its own lock's to hold."""
    if not (_live_on() and (ROOT / LIVE).is_file()):
        return None
    try:
        p = subprocess.Popen([sys.executable, str(ROOT / LIVE), "watch"], cwd=str(ROOT), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as ex:
        return {"live": "on", "error": f"could not run the guard: {ex}"}
    return {"live": "on", "guard": p.pid}


def units(root: Path, owner: str) -> tuple[str, str]:
    """The service and the timer, as text; the path quoted and its % and $ doubled (systemd expands both).
    KillMode=process: what the start hook hands off outlives the oneshot (the hook should still hand off to a
    container — `docker exec -d`, HTTP — and leave nothing of its own)."""
    pct = lambda p: p.as_posix().replace("%", "%%")            # every setting expands %
    cmd = lambda p: pct(p).replace("$", "$$")                   # a command line expands $ too
    svc = "\n".join(["[Unit]", "Description=DGO run clock: a run whose window opened is started (scripts/shabbat.py kick)",
                     "After=docker.service", "", "[Service]", "Type=oneshot", f"User={owner}",
                     f"WorkingDirectory=-{pct(root)}",
                     f'ExecStart=/usr/bin/env python3 "{cmd(root / "scripts" / "shabbat.py")}" kick', "KillMode=process",
                     "Nice=10", "TimeoutStartSec=3min"]) + "\n"
    tim = "\n".join(["[Unit]", "Description=DGO run clock, every 5 minutes (scripts/shabbat.py)", "", "[Timer]",
                     "OnCalendar=*:0/5", "Persistent=false", "", "[Install]", "WantedBy=timers.target"]) + "\n"
    return svc, tim


def install() -> int:
    if not Path("/run/systemd/system").is_dir():
        print("shabbat: this host has no systemd — nothing here starts a declared run (`dgo shabbat start` says so)")
        return 1
    sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
    owner = ROOT.owner()
    d = UNIT_DIR
    unit = unit_name()
    for name, body in zip((f"{unit}.service", f"{unit}.timer"), units(ROOT, owner)):
        if (d / name).exists() and (d / name).read_text() == body:
            continue
        try:
            r = subprocess.run(sudo + ["tee", str(d / name)], input=body, text=True, capture_output=True)
        except OSError:
            r = None
        if r is None or r.returncode != 0:
            print(f"shabbat: could not write {d / name} (needs root or passwordless sudo)")
            return 1
    for cmd in (["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", f"{unit}.timer"]):
        if subprocess.run(sudo + cmd, capture_output=True).returncode != 0:
            print(f"shabbat: `{' '.join(cmd)}` failed")
            return 1
    print(f"shabbat: {unit}.timer installed — every 5 minutes, as {owner}")
    return 0


def main(argv: list[str]) -> int:
    now = dt.datetime.now(TZ)
    rest, when = list(argv), None
    if "--date" in rest:                        # anywhere: `--date X start` is `start --date X`
        i = rest.index("--date")
        when = rest[i + 1] if i + 1 < len(rest) else ""
        del rest[i:i + 2]
    verb = rest[0] if rest and not rest[0].startswith("-") else ""
    if verb == "install":
        return install()
    if verb in ("start", "daily", "kick"):
        try:
            if when is not None:                # the tests' clock, read as the old path reads it
                try:
                    now = dt.datetime.combine(dt.date.fromisoformat(when), dt.time(12), TZ)
                except ValueError:
                    at = dt.datetime.fromisoformat(when.replace("Z", "+00:00"))
                    now = at.astimezone(TZ) if at.tzinfo else at.replace(tzinfo=TZ)
            got = (start_run(now, *rest[1:3]) if verb == "start" else set_daily(rest[1:4]) if verb == "daily"
                   else kick(now))
            if verb == "kick" and when is None:  # the guard reads the real clock only: never a test's date
                live = live_watch()
                if live is not None:
                    got["live"] = live
        except ValueError as ex:
            print(f"shabbat {verb}: {ex}", file=sys.stderr)
            return 2
        except OSError as ex:                   # a file it could not write: said, never a traceback
            print(f"shabbat {verb}: {type(ex).__name__}: {ex}", file=sys.stderr)
            return 1
        print(json.dumps(got, ensure_ascii=False))
        return 1 if "error" in got else 0
    if verb:
        print("usage: shabbat.py [--now] [--date D] [--all] | start [hours] [weights] | daily HH:MM [hours] [weights] "
              "| daily off | kick | install", file=sys.stderr)
        return 2
    if "--date" in argv:
        arg = argv[argv.index("--date") + 1]
        try:                                    # a date alone is its noon
            now = dt.datetime.combine(dt.date.fromisoformat(arg), dt.time(12), TZ)
        except ValueError:                      # a moment: its own offset kept, a bare one read as local
            at = dt.datetime.fromisoformat(arg.replace("Z", "+00:00"))
            now = at.astimezone(TZ) if at.tzinfo else at.replace(tzinfo=TZ)
    job, start, end, weights = duty(now)
    ps = phases(start, end, weights)
    if "--check-cell" in argv:                  # `--check-cell 1.7`: that cell of the current run, read from its notes
        n = argv[argv.index("--check-cell") + 1]
        cell = next((s for p in ps for s in slices(p) if s["n"] == n), None)
        if cell is None:
            print(json.dumps({"cell": n, "error": "no such cell in this run"}))
            return 2
        path = Path(__file__).resolve().parent.parent / notes(start) / cell["file"]
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        got = check_cell(text, dt.datetime.fromisoformat(cell["starts"]), dt.datetime.fromisoformat(cell["ends"]))
        print(json.dumps({"cell": n, "file": cell["file"], **got}, ensure_ascii=False))
        return 0 if got["worked"] else 1
    if "--now" in argv:
        inside = lambda x: dt.datetime.fromisoformat(x["starts"]) <= now < dt.datetime.fromisoformat(x["ends"])
        cur = next((p for p in ps if inside(p)), None)
        if cur is not None:
            cur = {**cur, "slice": next((s for s in slices(cur) if inside(s)), None)}
        # `quiet`: nothing reaches the owner's phone — on Shabbat ONLY. `in_shabbat` says a run is on, and a declared
        # window is a work clock, not silence (window()); the group's say/desk hooks read `quiet`. A daily 24 h window
        # back to back read as silence kept the office mute for good (2026-12-09 15:00, DGO-3118's first day).
        s_start, s_end = window(now)
        print(json.dumps({"now": now.isoformat(timespec="minutes"), "in_shabbat": cur is not None,
                          "quiet": cur is not None and s_start <= now < s_end,
                          "minutes_to_start": max(0, round((start - now).total_seconds() / 60)),
                          "shabbat_start": start.isoformat(timespec="minutes"),
                          "shabbat_end": end.isoformat(timespec="minutes"), "duty": job, "notes": notes(start),
                          "phase": cur,
                          "sweep": sweep_due(Path(__file__).resolve().parent.parent / notes(start) / "log.md")
                          if cur is not None else None}, ensure_ascii=False))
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
