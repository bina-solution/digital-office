#!/usr/bin/env python3
"""Azaria Live («עזריה לייב») — the Shabbat protocol as a standing feature of Azaria, with a guard on every slot (DGO-4099).

The owner, msg 7598 (2026-12-23 16:40 UTC): «תהפוך את פרוטוקול השבת לפיצר קבוע בעזריה שנקרא עזרייה לייב … ברגע שזה דלוק
אז זה מחלק את הזמן לפי מחזור של 24 שעות מ 18:00 ומחלק למשבצות של 10*10 בדיוק כמו הפרוטוקול המקורי ובעצם כל עוד זה דלוק
זה בודק כל הזמן שהסשן המוגדר רץ ועובד בהקשר של המשבצת של נקודת הזמן ושהוא באמת רץ 100% הזמן של כל משבצת».

    python3 scripts/azaria-live.py status [--json]      # on or off, the cycle, the slot now, the session, the 100 cells
    python3 scripts/azaria-live.py on [HH:MM]            # every day a 24-hour cycle from HH:MM (18:00), ten by ten
    python3 scripts/azaria-live.py off                   # the cycle stops; nothing else of the office changes
    python3 scripts/azaria-live.py session <app> <id>    # the session the guard keeps on the slot (app: bina-claude|office)
    python3 scripts/azaria-live.py watch [--dry]         # the guard, once: `shabbat.py kick` runs it every 5 minutes

THE CYCLE is the office's run clock, scripts/shabbat.py, and nothing of its own: `on` writes the ONE daily line of the
declared windows («daily 18:00 24 1,1,1,1,1,1,1,1,1,1» — ten equal phases of 2.4 h, each cut into ten slots of 14.4
minutes, as on Shabbat), `off` removes it. Shabbat itself stays Shabbat: the clock gives the run that began first.

THE GUARD (`watch`) runs inside `shabbat.py kick`, so wherever the office's run clock ticks, the guard ticks with it. On
each tick, while Live is on and a run is inside its window, it reads three things and acts on the first that fails:
  1. the session — the one set by `session`, else the run's manager (adopted by its title), else none: none, gone, or a
     start that never began → it opens one, with the slot's brief (through bina-claude, then the office's own agent);
  2. the slot — its file in the run's folder (`<notes>/<pp>-<phase>/<ss>-<lens>.md`) given a stamped entry («- HH:MM»,
     what the grade counts) in the last STALE_MIN minutes: none → the session is told the slot's context (steered
     into its running turn, or a new turn): the slot's phase and lens, its question from cells.md, its file, the
     minutes left, and how a slot is judged;
  3. nothing failed → «working», said once per slot.
Every act is one line in `<notes>/live.md` and the last verdict is kept in the state, which `status` and the screen read.
At most NUDGES nudges per slot (one per tick): a session that heard the slot three times and still wrote nothing is
replaced. The verdicts are measured, never assumed: a start is «started» only when the session itself is seen.

THE STATE is one file, context/private/daily/azaria-live.json (DGO_LIVE_FILE), beside the declared windows it drives.
"""
import datetime as dt
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("shabbat_clock", HERE / "shabbat.py")
clock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clock)

ROOT = clock.ROOT
TZ = clock.TZ
STATE = Path(os.environ.get("DGO_LIVE_FILE") or ROOT / clock.NOTES_ROOT / "azaria-live.json")
AT = "18:00"                          # the owner: «מחזור של 24 שעות מ 18:00»
EQUAL = ",".join(["1"] * len(clock.PHASES))   # «10*10 בדיוק כמו הפרוטוקול המקורי»: ten equal phases
STALE_MIN = 6                         # a slot's file with no stamped entry this long: the session is not on the slot
BOUNDARY_MIN = 3                      # a new slot's first minutes, covered by the slot before it being written
RETRY_S = int(os.environ.get("DGO_LIVE_RETRY_S") or 20)   # a driver busy with another call is told again this soon
# the Claude app's driver busy with another call (its adapter's `locked`, apps/bina-claude/adapter/server.mjs) — the one
# «nothing was sent» that passes by itself; its others (the account refused, a draft in the composer, a prompt only its
# person can answer) last, and count as any nudge unheard (the second reader, DGO-4099)
BUSY = "another call is driving the app right now"
STAMP = re.compile(r"^- (\d{2}):(\d{2})\b", re.M)          # a stamped entry, as the run clock counts it (check_cell)
NUDGES = 3                            # nudges per slot before the session is replaced
GRACE_MIN = 10                        # a start the door has not shown in this long is a start that did not happen
QUEUED_MIN = 30                       # …and one the door shows waiting in its line: another opened now would only wait
                                      # behind it (12-23 22:35 one opened at #3, 22:50 called dead and dropped)
VIA = ("bina-claude", "office")       # where a session is opened, in turn (shabbat.py's own order)
MODEL = os.environ.get("DGO_SHABBAT_MODEL") or "anthropic/claude-opus-5-5"   # the office's agent: never its default
DGO = os.environ.get("DGO_LIVE_DGO") or str(ROOT / "dgo")
LOG = "live.md"                       # the guard's own lines in a run's folder (shabbat.py OFFICE_WRITES: not a manager)
TITLE = "עזריה לייב"


# ── the state ─────────────────────────────────────────────────────────────────────────────────────────────────
def load() -> dict:
    try:
        st = json.loads(STATE.read_text(encoding="utf-8"))
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def save(st: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".azaria-live.", dir=str(STATE.parent))
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATE)
    clock._own(STATE)


def stamp(now: dt.datetime) -> str:
    return now.isoformat(timespec="seconds")


def turn_on(now: dt.datetime, at: str = AT, by: str = "") -> dict:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at or ""):
        raise ValueError("on HH:MM — the hour the 24-hour cycle starts, 18:00 by default")
    got = clock.set_daily([at, "24", EQUAL])
    st = load()
    st.update({"on": True, "at": at, "since": stamp(now), "by": by or st.get("by") or "cli"})
    save(st)
    return {"live": "on", "at": at, "cycle": "24 h, 10 × 10", **got}


def turn_off(now: dt.datetime, by: str = "") -> dict:
    clock.set_daily(["off"])
    st = load()
    st.update({"on": False, "off_since": stamp(now), "by": by or "cli"})
    save(st)
    return {"live": "off"}


def set_session(app: str, sid: str, now: dt.datetime) -> dict:
    if app not in VIA or not sid:
        raise ValueError("session <bina-claude|office> <id>")
    st = load()
    st["session"] = {"app": app, "id": sid, "since": stamp(now), "how": "set", "run": ""}
    save(st)
    return {"session": st["session"]}


# ── the run and its slots ─────────────────────────────────────────────────────────────────────────────────────
def run_now(now: dt.datetime) -> dict:
    """The run the clock gives now, with its folder, its hundred slots and the one now."""
    job, s, e, w = clock.duty(now)
    ps = clock.phases(s, e, w)
    cells = [dict(c, phase=p["n"], phase_key=p["key"], phase_name=p["name"]) for p in ps for c in clock.slices(p)]
    inside = lambda x: dt.datetime.fromisoformat(x["starts"]) <= now < dt.datetime.fromisoformat(x["ends"])
    cur = next((c for c in cells if inside(c)), None) if job == "shabbat" else None
    return {"duty": job, "start": s, "end": e, "key": f"{s:%Y-%m-%dT%H:%M}", "notes": ROOT / clock.notes(s),
            "cells": cells, "now": cur}


QUESTION = re.compile(r"^- (\d{1,2}\.\d{1,2}) (.+)$")


def questions(notes: Path) -> tuple[dict, str]:
    """Each slot's question from the run's cells.md; a run that has none yet reads the latest one before it (the
    managers carried the grid from run to run, the 12-22 run from 12-20's)."""
    mine = notes / "cells.md"
    pool = [mine] if mine.is_file() else []
    if not pool:
        older = sorted((p for p in (ROOT / clock.NOTES_ROOT).glob("*/shabbat/cells.md")
                        if p.parent.parent.name < notes.parent.name), key=lambda p: p.parent.parent.name)
        pool = older[-1:]
    if not pool:
        return {}, ""
    out = {}
    for line in pool[0].read_text(encoding="utf-8", errors="replace").splitlines():
        m = QUESTION.match(line.strip())
        if m and m.group(1) not in out:
            out[m.group(1)] = m.group(2).strip()
    return out, pool[0].relative_to(ROOT).as_posix()


def grade(run: dict, now: dt.datetime) -> list[dict]:
    """The hundred slots as the screen draws them: future, now, worked, thin (written, not worked), empty."""
    out = []
    for c in run["cells"]:
        a, b = dt.datetime.fromisoformat(c["starts"]), dt.datetime.fromisoformat(c["ends"])
        f = run["notes"] / c["file"]
        row = {"n": c["n"], "starts": c["starts"][11:16], "ends": c["ends"][11:16], "lens": c["lens"]}
        if a > now:
            row["state"] = "future"
        else:
            text = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
            got = clock.check_cell(text, a, b)
            row.update(real=got["real"], cover=got["cover_pct"])
            row["state"] = ("now" if now < b else "worked" if got["worked"] else "thin" if text.strip() else "empty")
        out.append(row)
    return out


# ── the session, read from its own door ───────────────────────────────────────────────────────────────────────
def dgo(args: list[str], timeout: int = 90, err: bool = False) -> tuple[int, str]:
    """(exit code, stdout — and stderr when it failed, or when `err`: a write whose door speaks there on success)."""
    try:
        r = subprocess.run([DGO, *args], cwd=str(ROOT), capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + ("" if r.returncode == 0 and not err else "\n" + (r.stderr or ""))
    except subprocess.TimeoutExpired:
        return 124, f"`dgo {' '.join(args[:3])}` did not answer in {timeout} s"
    except OSError as ex:
        return 127, f"could not run dgo: {ex}"


def gist(rc: int, out: str) -> str:
    """What a failed call said, for the log: its exit code and the last whole line that is not one of dgo's «[dgo]»
    notices. 12-23 19:30 the last 200 characters were logged instead — a notice cut mid-line, the error never said."""
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    said = [ln for ln in lines if not ln.startswith("[dgo]")] or lines
    return (f"exit {rc}: " if rc else "") + (said[-1][:200] if said else "no output")


def app_args(app: str) -> list[str]:
    return [] if app == "office" else ["--app", app]


def js(text: str):
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except ValueError:
            return None


def session_state(ses: dict) -> dict:
    """What the session is, read now: running / idle / waiting / starting / queued / failed / gone."""
    rc, out = dgo(["azaria", *app_args(ses["app"]), "--json", "show", ses["id"]], timeout=45)
    # only the door's own «not found» (the CLI's exit 4) is a session gone; a door that is slow, restarting or answers
    # a 502 says nothing of the session, and a second manager opened on that would run beside the first
    if rc == 4:
        return {"state": "gone", "said": gist(rc, out)}
    s = js(out) if rc == 0 else None
    if not isinstance(s, dict):
        return {"state": "unknown", "said": gist(rc, out)}
    real = str(s.get("id") or ses["id"])
    tok = s.get("tokens")
    if (not s.get("running") and isinstance(tok, dict) and tok and (s.get("turns") or 0) >= 1
            and not any(isinstance(v, (int, float)) and v > 0 for v in tok.values())):
        # every turn it ran ended at once, with not one token: its route refuses (the 12-23 19:05 and 19:25 managers,
        # «turn 1 ended · 2s · 0 tool calls ✗ INVALID_REQUEST») — a session that cannot work, not one at rest.
        # A door that counts no tokens at all (the Claude app's: `tokens: {}`) says nothing of a refusal: 12-23 20:05
        # its manager, at rest after its turn, was called failed on that empty count
        return {"state": "failed", "id": real, "refused": True, "updated": s.get("updated_at") or "",
                "said": "its turns end at once with 0 tokens: its route refuses"}
    st = ("waiting" if s.get("running") and s.get("waiting_for") else "running" if s.get("running")
          else "queued" if real.startswith("pending-") and s.get("queued")
          else "starting" if real.startswith("pending-") and s.get("starting")
          else "failed" if s.get("failed") and real.startswith("pending-")
          else "idle")
    failed = [x for x in (s.get("line_failed") or []) if isinstance(x, dict)]
    return {"state": st, "id": real, "updated": s.get("updated_at") or "", "title": s.get("title") or "",
            "said": str(s.get("error") or "")[:200],
            # what still waits in the door's line for it, and why the door last failed to send one (not-focused …)
            "line": len(s.get("line") or []), "line_failed": str(failed[-1].get("code") or "") if failed else ""}


def adopt(run: dict, skip: tuple = ()) -> dict | None:
    """The run's manager when the run clock's start hook opened it (its title: «Run <date> — manager»), or one this
    guard opened for this run (its title: «עזריה לייב <date> — <slot>»): the newest such session made since the run
    began — never the previous run's, which shares no date with this one's title."""
    for app in VIA:
        rc, out = dgo(["azaria", *app_args(app), "--json", "list"], timeout=40)
        rows = js(out) if rc == 0 else None
        if isinstance(rows, dict):
            rows = rows.get("sessions") or []
        best = None
        for s in rows if isinstance(rows, list) else []:
            # the office's agent lists no created_at: its last change is the latest it can have been made
            t, made = str(s.get("title") or ""), str(s.get("created_at") or s.get("updated_at") or "")
            try:
                at = dt.datetime.fromisoformat(made.replace("Z", "+00:00"))
            except ValueError:
                continue
            if at < run["start"] - dt.timedelta(minutes=15) or s.get("archived") or s.get("id") in skip:
                continue
            # the Claude app may name a session from its first words, not from `-t` (12-23 19:37: «עזריה לייב — you are
            # this…»): such a one is this run's only when it was made inside the run
            if (t.startswith(f"Run {run['start']:%Y-%m-%d}") or t.startswith(f"{TITLE} {run['start']:%Y-%m-%d}")
                    or (t.startswith(f"{TITLE} — ") and at >= run["start"])):
                if best is None or made > str(best.get("created_at") or best.get("updated_at") or ""):
                    best = s
        if best:
            return {"app": app, "id": best["id"], "how": "adopted", "title": best.get("title") or ""}
    return None


def brief(run: dict, cell: dict, q: dict, qfrom: str, now: dt.datetime, first: bool) -> str:
    left = max(0, round((dt.datetime.fromisoformat(cell["ends"]) - now).total_seconds() / 60))
    notes = run["notes"].relative_to(ROOT).as_posix()
    ask = q.get(cell["n"]) or "(none written yet — write it first, in plain words, as the top of the slot's file)"
    head = (f"{TITLE} — you are this run's manager ({run['key']} → 24 h, ten by ten). Use the skill «shabbat»: "
            f"`python3 scripts/shabbat.py --now`, the run's folder {notes}/ (its HANDOFF.md, cells.md, log.md). "
            "Never ask the owner anything.\n\n") if first else ""
    return (head + f"{TITLE}: slot {cell['n']} is now — {cell['starts'][11:16]}–{cell['ends'][11:16]}, {left} min left. "
            f"Phase {cell['phase']} «{cell['phase_name']}» seen through «{cell['lens_name']}».\n"
            f"Its question{f' ({qfrom})' if qfrom else ''}: {ask}\n"
            f"Its file: {notes}/{cell['file']} — open it NOW (the question as its first line) and work this question "
            "for the slot's whole time: understand the slot's context, ask the right questions, find out, and act to "
            "full completion — commits, items closed with proof, items opened with acceptance. Stamp every act as it "
            "happens («- HH:MM …» from `date`); a slot is worked with ≥80% of its window stamped and ≥3 real lines "
            "(a commit, an item, a command with its number) — `python3 scripts/shabbat.py --check-cell "
            f"{cell['n']}`. When the slot ends, go straight on to the next one.")


def open_session(run: dict, cell: dict, text: str, app: str) -> dict:
    title = f"{TITLE} {run['start']:%Y-%m-%d} — {cell['n']}"
    # the door's own patience, as the group's relay gives it (`--timeout 270`): under load the Claude app's driver takes
    # minutes to open a page, and the guard runs handed off from the clock's tick, so it can wait for it
    args = ["azaria", *app_args(app), "--timeout", "270", "new", "--json", "-t", title]
    args += ["--lane", "owner"] if app == "bina-claude" else ["--model", MODEL]
    rc, out = dgo(args + [text], timeout=290)
    got = js(out) if rc == 0 else None
    if not isinstance(got, dict) or not got.get("id"):
        return {"ok": False, "said": gist(rc, out)}
    return {"ok": True, "id": got["id"], "queued": bool(got.get("queued")), "queue": got.get("queue")}


def tell(ses: dict, text: str, steer: bool) -> tuple[bool, str, bool]:
    """(taken by the door, what it said, busy). The Claude app's driver busy with another call (BUSY; 12-23 21:10,
    21:15, 21:40, 21:55) is told again in this tick, twice, RETRY_S apart. Taken is not delivered: a door that only put
    it in the session's line says so (its note, on stderr), and that is what is said — 12-23 22:25 and 22:30 the log
    read «sent … its context» for two messages the door held, and failed to deliver, «not-focused»."""
    for n in range(3):
        rc, out = dgo(["azaria", *app_args(ses["app"]), "send", *(["--steer"] if steer else []), ses["id"], text],
                      timeout=40, err=True)
        if rc == 0 or BUSY not in out or n == 2:
            break
        time.sleep(RETRY_S)
    if rc:
        return False, gist(rc, out), BUSY in out
    note = [ln.strip() for ln in out.splitlines() if ln.strip() and not ln.strip().startswith(
        ("[dgo]", "queued for ", "steered into "))]                  # the CLI's own «queued for <id>» says nothing
    return True, (note[-1][:200] if note else ""), False


def written_since(f: Path, since: dt.datetime, until: dt.datetime | None = None) -> str:
    """The latest stamped entry («- HH:MM …») of the slot's file from `since` to `until`, as HH:MM; "" for none. What
    the grade counts (shabbat.check_cell), not the file's own time: 12-23 21:21–21:36 slot 2.5 was edited till 21:31
    with its stamps 21:27–21:30, and the guard read «written» while the grade read 20 % — thin."""
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lo = since.replace(second=0, microsecond=0)
    best = None
    for m in STAMP.finditer(text):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 23 or mi > 59:                         # «- 24:00» is no time: skipped, never the tick's end
            continue
        t = lo.replace(hour=h, minute=mi)
        if t < lo - dt.timedelta(hours=12):
            t += dt.timedelta(days=1)                 # a slot across midnight
        elif t > lo + dt.timedelta(hours=12):
            t -= dt.timedelta(days=1)
        if t >= lo and (until is None or t <= until) and (best is None or t > best):
            best = t
    return f"{best:%H:%M}" if best else ""


def log(run: dict, now: dt.datetime, line: str) -> None:
    d = run["notes"]
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        clock._own(d)
    with open(d / LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"- {now:%H:%M} {line}\n")
    clock._own(d / LOG)


def next_door(st: dict, run: dict) -> str:
    """The door the next open goes through: VIA in turn, counted by this run's opens, past a door whose session refused."""
    tries = [t for t in st.get("opened", []) if t.get("run") == run["key"] and not t.get("dropped")]
    order = [a for a in VIA if a not in (st.get("refused") or {}).get(run["key"], [])] or list(VIA)
    return order[len(tries) % len(order)]


def watch(now: dt.datetime, dry: bool = False) -> dict:
    """The guard, once (see the module's THE GUARD). Answers what it found and what it did; never raises."""
    st = load()
    if not st.get("on"):
        return {"live": "off"}
    run = run_now(now)
    cell = run["now"]
    if cell is None:
        return {"live": "on", "duty": run["duty"], "next": f"{run['start']:%Y-%m-%d %H:%M}"}
    q, qfrom = questions(run["notes"])
    f = run["notes"] / cell["file"]
    a = dt.datetime.fromisoformat(cell["starts"])
    stale = dt.timedelta(minutes=STALE_MIN)
    fresh = written_since(f, now - stale, now)        # the slot's own file: a stamp a minute early is the slot too
    i = run["cells"].index(cell)
    # the slot just began: the one before it, written lately, is a manager moving on, not idle — for BOUNDARY_MIN, not
    # STALE_MIN (12-23 slot 2.5 began 21:21 and was opened 21:27: six minutes were a third of it)
    if not fresh and now - a < dt.timedelta(minutes=BOUNDARY_MIN) and i > 0:
        fresh = written_since(run["notes"] / run["cells"][i - 1]["file"], now - stale, now)
    ses = st.get("session") or {}
    ses0 = json.dumps(ses, sort_keys=True)           # who else set it during this tick is read again at the save
    heard = st.get("unheard") or {}
    unheard = heard.get("n", 0) if heard.get("id") == ses.get("id") else 0
    busy = heard.get("busy", 0) if heard.get("id") == ses.get("id") else 0   # ticks the driver was busy: two are one
    # sessions this run replaced for never hearing their slot are never taken back (12-23 22:50: the one dropped at
    # 22:35 was adopted again, idle, its last word still stuck in the door's line). Kept under their own key, never
    # trimmed; and among the run's `opened` too, so one that wakes when its door delivers that word is told to stand
    # down like any second manager (step 3)
    dropped = list((st.get("dropped") or {}).get(run["key"], []))
    verdict = {"at": stamp(now), "slot": cell["n"], "file": cell["file"], "written": fresh}
    acted = kind = ""

    # 1. the session: the one set, else the run's manager, else one opened now
    if ses.get("run") not in ("", run["key"]) or not ses.get("id"):
        ses = adopt(run, skip=tuple(dropped)) or {}
        if ses:
            ses.update(run=run["key"], since=stamp(now))
    state = session_state(ses) if ses.get("id") else {"state": "none"}
    if state.get("id") and state["id"] != ses.get("id") and not str(state["id"]).startswith("pending-"):
        ses["from"], ses["id"] = ses.get("id", ""), state["id"]   # a promise of the door's line became its session
    since = dt.datetime.fromisoformat(ses["since"]) if ses.get("since") else now
    late = now - since > dt.timedelta(minutes=GRACE_MIN)
    if fresh:                                         # it works: whatever it was told before was heard
        unheard = busy = 0
    # the run clock's own start hook opened (or queued) its manager on this tick or just before: it is given
    # GRACE_MIN to show in the door's list before a second one is opened
    mark = run["notes"] / f".started-{run['start']:%H%M}"
    try:                                              # the start's own time: a cycle switched on mid-way starts late
        marked = dt.datetime.fromtimestamp(mark.stat().st_mtime, TZ)
        # a mark that only says «already being worked» started nothing (the kick's _worked counts any write)
        if "already being worked" in mark.read_text(encoding="utf-8", errors="replace"):
            marked = None
    except OSError:
        marked = None
    if state["state"] == "none" and marked and now - marked < dt.timedelta(minutes=GRACE_MIN):
        state = {"state": "starting", "said": "the run clock started its manager: given time to show"}
    # a start in the door's line waits QUEUED_MIN only when the next open would go through that same door (another
    # would wait behind it); through the other door, GRACE_MIN as for any start. One that was queued is given its
    # GRACE_MIN to show AFTER that wait: it leaves the line `starting`, and was killed as it began (the second reader)
    wait = QUEUED_MIN if next_door(st, run) == ses.get("app") else GRACE_MIN
    dead = (state["state"] in ("none", "gone", "failed")
            or (state["state"] == "starting"
                and now - since > dt.timedelta(minutes=wait + GRACE_MIN if ses.get("queued") else GRACE_MIN))
            or (state["state"] == "queued" and now - since > dt.timedelta(minutes=wait))
            or (unheard >= NUDGES and not fresh))     # told the slot NUDGES times in a row, across slots, unheard
    if dead and state["state"] in ("none", "gone", "failed", "queued", "starting"):
        # an open the door called failed may have started all the same (12-23 19:35: «did not answer», and the session
        # began at 19:37): one of this run's that is up is taken before another is opened
        alt = adopt(run, skip=(ses.get("id"), *dropped))
        alt_state = session_state(alt) if alt else {}
        if alt and alt_state.get("state") in ("running", "waiting", "idle"):
            if not dry:
                log(run, now, f"adopted {alt['id'][:18]} ({alt_state['state']}), this run's — the session "
                              f"{ses.get('id', '')[:18]} is {state['state']} (scripts/azaria-live.py, DGO-4099)")
            ses = {**alt, "run": run["key"], "since": stamp(now)}
            state, unheard, dead = alt_state, 0, False
    if dead:
        # a door whose session refused every turn is not tried again this run (a driver that missed is: it is
        # intermittent); when every door refused, they are all tried again in turn
        refused = st.setdefault("refused", {})
        if state.get("refused") and ses.get("app"):
            refused[run["key"]] = sorted(set(refused.get(run["key"], [])) | {ses["app"]})
        st["refused"] = {k: v for k, v in refused.items() if k == run["key"]}
        app = next_door(st, run)
        why = (f"the session {ses.get('id', '')[:18]} is {state['state']}"
               + (f" ({state['said'][:120]})" if state.get("said") else "") if ses.get("id") else "no session on this run")
        if unheard >= NUDGES and not fresh and state["state"] not in ("none", "gone", "failed"):
            why = f"the session {ses['id'][:18]} was told its slot {unheard} times in a row and wrote nothing"
            if not dry and ses["id"] not in dropped:
                dropped.append(ses["id"])             # its own key, never trimmed with `opened` (the second reader)
                st["dropped"] = {run["key"]: dropped}
                # step 3 reaches it through `opened`: its own start's entry (by its id, or the promise it came from) is
                # marked, and still counts as an open; one this guard never opened gets an entry that does not
                mine = [t for t in st.get("opened", []) if t.get("run") == run["key"]
                        and t.get("id") in (ses["id"], ses.get("from") or ses["id"])]
                for t in mine:
                    t["dropped_at"] = stamp(now)
                    t.pop("released", None)
                if not mine:
                    st.setdefault("opened", []).append({"run": run["key"], "slot": cell["n"], "at": stamp(now),
                                                        "via": ses.get("app", ""), "id": ses["id"], "dropped": True})
        if dry:
            acted = f"would open a session through {app}: {why}"
        else:
            got = open_session(run, cell, brief(run, cell, q, qfrom, now, True), app)
            st.setdefault("opened", []).append({"run": run["key"], "slot": cell["n"], "at": stamp(now), "via": app,
                                                **({"id": got["id"]} if got["ok"] else {"failed": got["said"]})})
            st["opened"] = st["opened"][-40:]
            if got["ok"]:
                ses = {"app": app, "id": got["id"], "since": stamp(now), "how": "opened", "run": run["key"],
                       **({"queued": True} if got["queued"] else {})}
                unheard = busy = 0
                try:                                  # the run's start claimed: the clock's hook never opens a second
                    fd = os.open(mark, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(f"{now:%Y-%m-%dT%H:%M} started by Azaria Live: {got['id']}\n")
                    clock._own(mark)
                except OSError:
                    pass
                acted = (f"{why} — opened a session through {app}: {got['id']}"
                         + (f" (QUEUED #{got.get('queue') or '?'} in the door's line, not started yet)" if got["queued"] else ""))
                kind = "opened_queued" if got["queued"] else "opened"
                state = {"state": "queued" if got["queued"] else "starting", "id": got["id"]}
            else:
                acted = f"{why} — could NOT open a session through {app}: {got['said']}"
                kind = "open_failed"
    # 2. the slot: written lately, or the session is told the slot
    elif not fresh and ses.get("id") and state["state"] in ("running", "waiting", "idle"):
        # (a session still in the door's line, or one the door did not answer about, is left to the next tick)
        steer = state["state"] in ("running", "waiting")
        if dry:
            acted = f"would {'steer' if steer else 'send'} slot {cell['n']} into {ses['id'][:18]} ({state['state']})"
        else:
            why = f"slot {cell['n']}'s file " + (f"no stamped entry in {STALE_MIN} min" if f.exists() else "not opened")
            if state.get("line"):
                # what was said before still waits in the door's line (12-23 22:25, 22:30: two briefs held there, the
                # door failing to send them, «not-focused»): one more would only queue behind them — unheard all the same
                unheard += 1
                acted = (f"{why} — {state['line']} message(s) still wait in the door's line for {ses['id'][:18]}"
                         + (f" (its last try: {state['line_failed']})" if state.get("line_failed") else "")
                         + ": not told again")
                kind = "nudge_failed"
            else:
                first = ses.get("told_run") != run["key"]
                ok, said, was_busy = tell(ses, brief(run, cell, q, qfrom, now, first), steer)
                st.setdefault("nudges", []).append({"run": run["key"], "slot": cell["n"], "at": stamp(now), "ok": ok})
                st["nudges"] = st["nudges"][-60:]
                if was_busy:                          # the driver busy with another call passes: two such ticks are one
                    busy += 1                         # nudge unheard, so a manager that works is not replaced for it,
                    if busy >= 2:                     # and a driver busy for good still is, in twice the time
                        unheard, busy = unheard + 1, 0
                else:
                    unheard += 1
                if ok:
                    ses["told_run"] = run["key"]
                acted = (f"{why} — {'steered into' if steer else 'sent to'} {ses['id'][:18]} ({state['state']}): "
                         + (f"its context, question and file" + (f" — the door: {said}" if said else "")
                            if ok else f"NOT delivered: {said}"))
                kind = "nudged" if ok else "nudge_failed"
    # 3. one manager: a session this guard opened for the run, that started after all while another is the manager,
    # is told to stand down (an open called failed, or queued in the door's line, may start minutes later)
    if not dry and ses.get("id"):
        cands = [t for t in st.get("opened", []) if t.get("run") == run["key"] and t.get("id")
                 and not t.get("released") and t["id"] != ses["id"]]
        cands.sort(key=lambda t: bool(t.get("held")))  # oldest first; one held back by the door's line goes last
        seen = set()
        for t in cands[:3]:                           # three reads of the door at most, once per session
            other = session_state({"app": t["via"], "id": t["id"]})
            oid = other.get("id") or t["id"]
            if oid in seen:                           # one session behind two entries (its start's, its drop's)
                continue
            seen.add(oid)
            if oid == ses["id"]:                      # a start that became this run's manager: nothing to stand down
                t["released"] = stamp(now)
                continue
            if other["state"] == "idle" and other.get("line"):
                # at rest with words still in the door's line (a session dropped for never hearing them): a stand-down
                # would only queue behind them and be called told — it is told when they wake it (the second reader)
                t["held"] = stamp(now)
                continue
            t.pop("held", None)
            if other["state"] in ("running", "waiting", "idle") and other.get("id") and other["id"] != ses["id"]:
                ok2, _, _ = tell({"app": t["via"], "id": other["id"]},
                                 f"{TITLE}: another session ({ses['id']}) is this run's manager. Do not work this run: "
                                 "say so in one line and end your turn.", other["state"] != "idle")
                # not delivered (the Claude app's driver under load, 12-23 19:55): told again on the next ticks
                t["down_tries"] = t.get("down_tries", 0) + 1
                if ok2 or t["down_tries"] >= NUDGES:
                    for x in st.get("opened", []):    # every entry of that session: its start's and its drop's
                        if x.get("run") == run["key"] and x.get("id") in (t["id"], oid):
                            x["released"] = stamp(now)
                log(run, now, f"{other['id'][:18]} started beside the manager {ses['id'][:18]}: told to stand down "
                              f"({'delivered' if ok2 else 'NOT delivered, try ' + str(t['down_tries'])}) "
                              "(scripts/azaria-live.py, DGO-4099)")
            elif other["state"] in ("failed", "gone"):
                t["released"] = stamp(now)
    ok_now = bool(fresh) and state["state"] in ("running", "idle", "waiting") and not acted
    # `kind`: what the screen says in the office's language; `did` is the log's own line
    verdict.update(session=ses.get("id", ""), app=ses.get("app", ""), session_state=state["state"], ok=ok_now,
                   did=acted, kind=kind if acted and not dry else "worked" if ok_now else "waiting")
    if not dry:
        last = st.get("last") or {}
        said = "worked" if verdict["ok"] else f"waiting: {state.get('said') or state['state']}"
        if acted:
            log(run, now, acted + " (scripts/azaria-live.py, DGO-4099)")
        elif last.get("slot") != cell["n"] or bool(last.get("ok")) != verdict["ok"] or last.get("did"):
            log(run, now, f"slot {cell['n']} {said}: {cell['file']}" + (f" written {fresh}" if fresh else "")
                          + (f", {ses['id'][:18]} {state['state']}" if ses.get("id") else "") + " (scripts/azaria-live.py)")
        # the save is the guard's own fields only, onto the state as it is NOW: a switch pressed off, or a session set,
        # while this tick spent minutes in the doors is never written back over (the second reader, DGO-4099)
        cur = load()
        mine = {"last": verdict, "unheard": {"id": ses.get("id", ""), "n": unheard, "busy": busy}}
        for k in ("nudges", "opened", "refused", "dropped"):
            if k in st:
                mine[k] = st[k]
        if json.dumps(cur.get("session") or {}, sort_keys=True) == ses0:
            mine["session"] = ses
        cur.update(mine)
        save(cur)
    return {"live": "on", **verdict}


def status(now: dt.datetime) -> dict:
    st = load()
    run = run_now(now)
    q, qfrom = questions(run["notes"])
    cur = run["now"]
    out = {"live": bool(st.get("on")), "at": st.get("at") or AT, "since": st.get("since") or "",
           "daily": next((ln.split("#", 1)[0].strip() for ln in clock._lines() if ln.split()[:1] == ["daily"]), ""),
           "duty": run["duty"], "run": {"start": run["start"].isoformat(timespec="minutes"),
                                        "end": run["end"].isoformat(timespec="minutes"),
                                        "notes": run["notes"].relative_to(ROOT).as_posix()},
           "session": st.get("session") or {}, "last": st.get("last") or {}, "questions_from": qfrom}
    if cur:
        f = run["notes"] / cur["file"]
        out["now"] = {**{k: cur[k] for k in ("n", "lens", "lens_name", "phase", "phase_name", "file", "starts", "ends")},
                      "question": q.get(cur["n"], ""), "opened": f.is_file(),
                      "written": written_since(f, dt.datetime.fromisoformat(cur["starts"]), now),
                      "left_min": max(0, round((dt.datetime.fromisoformat(cur["ends"]) - now).total_seconds() / 60))}
    cells = grade(run, now) if run["duty"] == "shabbat" else []
    out["cells"] = cells
    out["count"] = {k: sum(1 for c in cells if c["state"] == k) for k in ("worked", "thin", "empty", "now", "future")}
    try:
        lines = (run["notes"] / LOG).read_text(encoding="utf-8").splitlines()
        out["log"] = lines[-8:]
    except OSError:
        out["log"] = []
    return out


def one_guard():
    """One guard at a time (the kick hands it off and does not wait): the lock, held until this process ends; False
    when another holds it; None where there is no flock (a guard then runs as it is asked)."""
    try:
        import fcntl
    except ImportError:
        return None
    try:                                              # a lock file another user made (root, from a container): no lock
        STATE.parent.mkdir(parents=True, exist_ok=True)
        fh = open(STATE.parent / ".azaria-live.lock", "a")
        os.chmod(fh.name, 0o666)
    except OSError:
        return None
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    globals()["_lock_fh"] = fh                        # kept open: the lock lives as long as the guard
    return True


def main(argv: list[str]) -> int:
    now = dt.datetime.now(TZ)
    verb, rest = (argv[0] if argv else "status"), argv[1:]
    try:
        if verb == "on":
            got = turn_on(now, rest[0] if rest and not rest[0].startswith("-") else AT,
                          by=os.environ.get("DGO_LIVE_BY", ""))
        elif verb == "off":
            got = turn_off(now, by=os.environ.get("DGO_LIVE_BY", ""))
        elif verb == "session":
            got = set_session(*(rest + ["", ""])[:2], now)
        elif verb == "watch":
            held = one_guard()
            got = (watch(now, dry="--dry" in rest) if held is not False
                   else {"live": "on", "busy": "another guard is watching this tick"})
        elif verb == "status":
            got = status(now)
            if "--json" not in rest:
                n = got.get("now") or {}
                print(f"{TITLE}: {'ON' if got['live'] else 'off'} — {got['daily'] or 'no daily cycle'}; "
                      f"run {got['run']['start'][:16]} → {got['run']['end'][11:16]} ({got['duty']})")
                if n:
                    print(f"  slot {n['n']} {n['starts'][11:16]}–{n['ends'][11:16]} · {n['phase_name']} × {n['lens']} · "
                          f"{'written ' + n['written'] if n['written'] else 'NOT written'} · {n['left_min']} min left")
                    print(f"  question: {n['question'] or '(none)'}")
                s = got["session"]
                print(f"  session: {s.get('app', '-')} {s.get('id', '-')} ({s.get('how', '')})  last: "
                      f"{(got['last'] or {}).get('did') or ('working' if (got['last'] or {}).get('ok') else '-')}")
                c = got["count"]
                print(f"  cells: worked {c['worked']} · thin {c['thin']} · empty {c['empty']} · future {c['future']}")
                return 0
        else:
            print(__doc__.split("\n\n")[1], file=sys.stderr)
            return 2
    except ValueError as ex:
        print(f"azaria-live {verb}: {ex}", file=sys.stderr)
        return 2
    except OSError as ex:
        print(f"azaria-live {verb}: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 1
    print(json.dumps(got, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
