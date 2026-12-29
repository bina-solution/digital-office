#!/usr/bin/env python3
"""Azaria Live («עזריה לייב») — the Shabbat protocol as a standing feature of Azaria, with a guard on every slot (DGO-4099).

The owner, msg 7598 (2026-12-23 16:40 UTC): «תהפוך את פרוטוקול השבת לפיצר קבוע בעזריה שנקרא עזרייה לייב … ברגע שזה דלוק
אז זה מחלק את הזמן לפי מחזור של 24 שעות מ 18:00 ומחלק למשבצות של 10*10 בדיוק כמו הפרוטוקול המקורי ובעצם כל עוד זה דלוק
זה בודק כל הזמן שהסשן המוגדר רץ ועובד בהקשר של המשבצת של נקודת הזמן ושהוא באמת רץ 100% הזמן של כל משבצת».

    python3 scripts/azaria-live.py status [--json]      # on or off, the cycle, the slot now, the session, the 100 cells
    python3 scripts/azaria-live.py on [HH:MM]            # every day a 24-hour cycle from HH:MM (18:00), ten by ten
    python3 scripts/azaria-live.py off                   # the cycle stops; nothing else of the office changes
    python3 scripts/azaria-live.py session <app> <id>    # the session the guard keeps on the slot (app: a Claude app|office)
    python3 scripts/azaria-live.py session release [<id>]  # the manager is done: Live holds no session (with <id>: only if it holds that one)
    python3 scripts/azaria-live.py watch [--dry]         # the guard, once: `shabbat.py kick` runs it every 5 minutes
    python3 scripts/azaria-live.py retired               # JSON: the sessions it let go, which no one wakes (DGO-4347)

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

THE MODEL is the one chosen for Live in Azaria's settings (`dgo azaria faces live`, DGO-4344), read on every tick: a
session opens on it — the other doors only when its own did not hold one, and the log says so —, and a choice changed
while Live runs is taken on the next tick: the session itself is moved to it, or, on another engine, the slot goes on in
a new session there and the one before is let go.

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
LOST_READS = 3                        # a promise read failed/gone this many ticks in a row is let go (DGO-4147)
QUEUED_MIN = 30                       # …and one the door shows waiting in its line: another opened now would only wait
                                      # behind it (12-23 22:35 one opened at #3, 22:50 called dead and dropped)
VIA = ("bina-claude", "office")       # where a session is opened, in turn (shabbat.py's own order), after the door of
#                                       the model chosen for Live in Azaria's settings (`choice`, DGO-4344)
MODEL = os.environ.get("DGO_SHABBAT_MODEL") or "anthropic/claude-opus-5-6"   # the office's agent: never its default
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


KEEP_DAYS = 8                         # a session this guard opened or let go is remembered this long: a week's limit
#                                       resets within 7 days, and `opened` (40 entries) and `dropped` (one run) are
#                                       too short for it — the waker read 14 of 40 names it could never match (DGO-4347)


def remember(st: dict, key: str, sid: str, now: dt.datetime, **rec) -> None:
    """One record per session under `key` — `ran` (opened by this guard, or what a promise of its became) or `let_go`
    (replaced, told to stand down, a start lost) —, entries older than KEEP_DAYS dropped as it is written."""
    if not sid:
        return
    old = st.get(key) if isinstance(st.get(key), dict) else {}
    since = now - dt.timedelta(days=KEEP_DAYS)

    def fresh(v):
        try:
            return dt.datetime.fromisoformat(str(v.get("at"))) >= since
        except (TypeError, ValueError):
            return False
    keep = {k: v for k, v in old.items() if isinstance(v, dict) and fresh(v)}
    had = keep.get(str(sid), {})                      # the first why stays: replaced, then told to stand down
    keep[str(sid)] = {**had, **rec, **({"why": had["why"]} if had.get("why") else {}), "at": stamp(now)}
    st[key] = keep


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
    if not re.fullmatch(r"office|(bina-claude|claude-code)(-[A-Za-z0-9_.-]+)?", app) or not sid:
        raise ValueError("session <bina-claude|claude-code|office> <id>")
    st = load()
    st["session"] = {"app": app, "id": sid, "since": stamp(now), "how": "set", "run": ""}
    save(st)
    return {"session": st["session"]}


def release_session(sid: str, now: dt.datetime) -> dict:
    """`session release [<id>]` (DGO-4448): the manager that wrote its report lets go, so the next run's slots are not
    told to a finished session. With an id it lets go only of that id, so a manager names its own and never releases its
    successor; with none it lets go of whatever is held. The id joins the run's dropped ones, which `adopt` skips: the
    run's manager, still titled for this run, is not taken back at the next tick."""
    st = load()
    ses = st.get("session") or {}
    if not ses or (sid and ses.get("id") != sid):
        return {"released": False, "session": ses}
    st.pop("session")
    ids = st.setdefault("dropped", {}).setdefault(run_now(now)["key"], [])
    if ses.get("id") and ses["id"] not in ids:
        ids.append(ses["id"])
    save(st)
    return {"released": True, "was": ses}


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


TICK_MIN = 5                          # the run clock's tick (`shabbat.py kick`): how often the guard looks


def reading(st: dict, run: dict, now: dt.datetime, cells: list[dict], q: dict) -> dict:
    """What the screen tells beside the grades (DGO-4128), read from what the guard already keeps — nothing is written
    here. Into each slot of `cells`: its question, its last stamped line, the session that wrote in it. Answered, for
    the status: where the slot of the moment stands with the guard (`now`: when it looked and looks again, how often it
    told the slot, silent since when, another session opened when), a state that says on while no slot runs (`armed`,
    `starts_at`), and the run's `account`."""
    key, ses = run["key"], st.get("session") or {}
    mine = ses if ses.get("id") and ses.get("run") in ("", key) else {}      # as the guard takes it (watch, step 1)
    held = st.get("held")
    held = held.get(key) if isinstance(held, dict) else None
    held = held if isinstance(held, dict) else {}     # a state damaged by hand costs the names, not the reading
    last_line = None                                  # the run's latest stamped line so far
    for row, c in zip(cells, run["cells"]):
        row["question"] = q.get(c["n"], "")
        if row["state"] == "future":
            continue
        a, b = dt.datetime.fromisoformat(c["starts"]), dt.datetime.fromisoformat(c["ends"])
        row["written_at"] = written_since(run["notes"] / c["file"], a, min(b, now))
        if row["written_at"]:
            lo = a.replace(second=0, microsecond=0)
            t = lo.replace(hour=int(row["written_at"][:2]), minute=int(row["written_at"][3:]))
            last_line = t if t >= lo else t + dt.timedelta(days=1)       # a slot across midnight
        # who wrote in it, as the guard saw it; the slot of the moment: the run's session, a promise of the door's
        # line («pending-…») being no session yet
        sid = held.get(c["n"]) or (mine.get("id", "") if row["state"] == "now" else "")
        if sid and isinstance(sid, str) and not sid.startswith("pending-"):
            row["session"] = sid
    done = [r for r in cells if r["state"] in ("worked", "thin", "empty")]
    out = {"account": {"closed": len(done), "real": sum(r.get("real", 0) for r in done),
                       "cover_avg": round(sum(r.get("cover", 0) for r in done) / len(done)) if done else 0}}
    cur = run["now"]
    if not st.get("on"):
        return out
    if cur is None:                                   # never with the 24-hour line: a slot always runs then
        out["armed"] = True
        if run["start"] > now:
            out["starts_at"] = run["start"].isoformat(timespec="minutes")
        return out
    look, heard = st.get("last") or {}, st.get("unheard") or {}
    unheard = heard.get("n", 0) if mine and heard.get("id") == mine["id"] else 0
    at = dt.datetime.fromisoformat(look["at"]) if look.get("at") else None
    if at and at < run["start"]:                      # a look of the run before is not this run's
        at = None
    told = [x for x in st.get("nudges", []) if x.get("run") == key and x.get("slot") == cur["n"]]
    # `unheard` is the guard's own count, in a row and across slots — what `replace_at` goes by: it also counts a look
    # that found its last word still waiting in the door's line, which is no nudge of the slot
    cell = {"nudges": sum(1 for x in told if x.get("ok")), "nudges_failed": sum(1 for x in told if not x.get("ok")),
            "unheard": unheard}
    # a guard whose next look is overdue (a stopped timer, a look held in a door) promises no hour
    late = bool(at) and now - at > dt.timedelta(minutes=TICK_MIN + 1)
    if at:
        cell["checked_at"] = stamp(at)
        cell.update({"guard_late": True} if late else {"next_tick": stamp(at + dt.timedelta(minutes=TICK_MIN))})
    # silent: no stamped line for the guard's stale time. A run with no line yet is quiet since it began — or since Live
    # was switched on — and is given the same time: a slot one minute old is not silent (the screen calls it stalled)
    on = dt.datetime.fromisoformat(st["since"]) if st.get("since") else run["start"]
    quiet = last_line or max(run["start"], on)
    if now - quiet > dt.timedelta(minutes=STALE_MIN):
        cell["silent_since"] = stamp(quiet)
        # told NUDGES times in a row with nothing written, the look after that opens another session (watch, `dead`):
        # the earliest hour of it — a look that finds the driver busy, or a door that does not answer, puts it off
        if at and not late and 1 <= unheard <= NUDGES:
            cell["replace_at"] = stamp(at + dt.timedelta(minutes=TICK_MIN * (NUDGES - unheard + 1)))
    out["now"] = cell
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


# ── the model chosen for Live (Azaria's settings, DGO-4344) ─────────────────────────────────────────────────────
def choice(st: dict) -> dict:
    """The model Live runs on, as Azaria's settings have it now (GET /v1/faces, `live`); a door that does not say
    leaves the last one read. {} when it was never read: the guard opens as it did before there was a choice."""
    rc, out = dgo(["azaria", "faces", "live", "--json"], timeout=40)
    got = js(out) if rc == 0 else None
    got = got.get("live") if isinstance(got, dict) else None
    # (Azaria's own with no model named: the door did not read its catalog — no choice was made)
    if isinstance(got, dict) and (got.get("engine") == "claude" or got.get("model")):
        st["choice"] = {k: got[k] for k in ("engine", "app", "provider", "model", "effort") if got.get(k)}
    return st.get("choice") or {}


def door_of(pick: dict) -> str:
    return str(pick.get("app") or "") if pick.get("engine") == "claude" else "office" if pick else ""


def model_of(pick: dict) -> str:
    """The choice as `dgo azaria … --model` takes it; "" for a Claude app on its own model."""
    return (f"{pick.get('provider') or 'anthropic'}/{pick['model']}" + (f"@{pick['effort']}" if pick.get("effort") else "")
            if pick.get("model") else "")


def key_of(pick: dict) -> str:
    return f"{door_of(pick)} {model_of(pick)}".strip()


def new_args(app: str, pick: dict) -> list[str]:
    """What `new` is given to open on the choice — or, through another door than the choice's, what it always was."""
    mine = app == door_of(pick)
    named = ["--model", model_of(pick)] if mine and model_of(pick) else []
    if app != "office":
        return ["--lane", "owner", *named]
    return ["--engine", "azaria", *named] if named else ["--model", MODEL]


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


def adopt(run: dict, skip: tuple = (), pick: dict | None = None) -> dict | None:
    """The run's manager when the run clock's start hook opened it (its title: «Run <date> — manager»), or one this
    guard opened for this run (its title: «עזריה לייב <date> — <slot>»): the newest such session made since the run
    began — never the previous run's, which shares no date with this one's title."""
    for app in doors(pick or {}):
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
            # and the run clock's own start (scripts/shabbat-on-start.sh, `-t "Run <date> — manager"`) may be named from
            # its brief's first words (12-24 18:02: «The run 2026-12-24T18:00+02:00 → …»), which carry the run's date
            if (t.startswith(f"Run {run['start']:%Y-%m-%d}") or t.startswith(f"{TITLE} {run['start']:%Y-%m-%d}")
                    or t.startswith(f"The run {run['start']:%Y-%m-%d}T")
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


def open_session(run: dict, cell: dict, text: str, app: str, pick: dict) -> dict:
    title = f"{TITLE} {run['start']:%Y-%m-%d} — {cell['n']}"
    # the door's own patience, as the group's relay gives it (`--timeout 270`): under load the Claude app's driver takes
    # minutes to open a page, and the guard runs handed off from the clock's tick, so it can wait for it
    args = ["azaria", *app_args(app), "--timeout", "270", "new", "--json", "-t", title]
    rc, out = dgo(args + new_args(app, pick) + [text], timeout=290)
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


def writers(run: dict, i: int, ses: dict, was: str, since: dt.datetime, now: dt.datetime) -> dict:
    """Who wrote in the slot a look found at work, and in the slot before it — {"now": {slot: id}, "before": {slot:
    id}} — for the screen's «to the conversation» of a slot (DGO-4128). Only the session the look began with (`was`:
    its id then, or the promise of the door's line it grew out of), and only lines stamped since it took the run
    (`since`): one adopted, opened or set wrote nothing of what stood there before it. The slot before: its last
    lines may have come after its last look."""
    sid = ses.get("id", "")
    if not sid or sid.startswith("pending-") or was not in (sid, ses.get("from")):
        return {}
    out, cur = {}, run["cells"][i]
    a = dt.datetime.fromisoformat(cur["starts"]) - dt.timedelta(minutes=1)   # a stamp a minute early is the slot too
    if written_since(run["notes"] / cur["file"], max(a, since), now):
        out["now"] = {cur["n"]: sid}
    if i > 0:
        p = run["cells"][i - 1]
        a, b = dt.datetime.fromisoformat(p["starts"]), dt.datetime.fromisoformat(p["ends"])
        if since < b and written_since(run["notes"] / p["file"], max(a, since), b):
            out["before"] = {p["n"]: sid}
    return out


def log(run: dict, now: dt.datetime, line: str) -> None:
    d = run["notes"]
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        clock._own(d)
    with open(d / LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"- {now:%H:%M} {line}\n")
    clock._own(d / LOG)


def doors(pick: dict) -> list[str]:
    return list(dict.fromkeys([d for d in (door_of(pick), *VIA) if d]))


def next_door(st: dict, run: dict, pick: dict) -> str:
    """The door the next open goes through: the chosen model's, then VIA in turn, counted by this run's opens on this
    choice since one last worked, past a door whose session refused."""
    tries = 0
    for t in reversed([t for t in st.get("opened", []) if t.get("run") == run["key"] and not t.get("dropped")]):
        if t.get("worked") or t.get("pick", key_of(pick)) != key_of(pick):
            break
        tries += 1
    order = [a for a in doors(pick) if a not in (st.get("refused") or {}).get(run["key"], [])] or doors(pick)
    return order[tries % len(order)]


def watch(now: dt.datetime, dry: bool = False) -> dict:
    """The guard, once (see the module's THE GUARD). Answers what it found and what it did; never raises."""
    st = load()
    if not st.get("on"):
        return {"live": "off"}
    run = run_now(now)
    cell = run["now"]
    if cell is None:
        return {"live": "on", "duty": run["duty"], "next": f"{run['start']:%Y-%m-%d %H:%M}"}
    pick = choice(st)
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
        ses = adopt(run, skip=tuple(dropped), pick=pick) or {}
        if ses:
            ses.update(run=run["key"], since=stamp(now))
    elif not ses.get("run"):
        # one set by hand (`session <app> <id>` names no run) is this run's from the tick that takes it, and so not
        # the next run's: 12-24 18:01, the session set at 04:39 for the 12-23 run was told the 12-24 run's slot 1.1
        # while the run clock's own manager was starting (DGO-4147)
        ses["run"] = run["key"]
    state = session_state(ses) if ses.get("id") else {"state": "none"}
    if state.get("id") and state["id"] != ses.get("id") and not str(state["id"]).startswith("pending-"):
        ses["from"], ses["id"] = ses.get("id", ""), state["id"]   # a promise of the door's line became its session
        if not dry and ses["from"] in (st.get("ran") or {}):     # the session it became is this guard's too
            remember(st, "ran", ses["id"], now, run=st["ran"][ses["from"]].get("run", run["key"]), was=ses["from"])
    since = dt.datetime.fromisoformat(ses["since"]) if ses.get("since") else now
    late = now - since > dt.timedelta(minutes=GRACE_MIN)
    if fresh:                                         # it works: whatever it was told before was heard
        unheard = busy = 0
        for t in st.get("opened", []):
            if t.get("run") == run["key"] and t.get("id") in (ses.get("id"), ses.get("from") or ses.get("id")):
                t["worked"] = True
    # the model chosen for Live was changed since this session took it: on the same door the session itself is moved to
    # it, on another the slot goes on in a new session there. One that was never told a choice is on the one there is
    moved = ""
    if pick and ses.get("id") and ses.setdefault("pick", key_of(pick)) != key_of(pick):
        refused = (st.get("refused") or {}).get(run["key"], [])
        if door_of(pick) in refused:                  # refused on the model before this one
            refused.remove(door_of(pick))
        if ses.get("app") != door_of(pick) or not model_of(pick):
            moved = f"Live's model was changed to {key_of(pick)}"
        elif state["state"] in ("running", "waiting", "idle") and not dry:
            rc, out = dgo(["azaria", *app_args(ses["app"]), "model", ses["id"], "--set", model_of(pick)], timeout=120)
            log(run, now, f"Live's model was changed to {key_of(pick)}: {ses['id'][:18]} "
                          + ("is on it" if rc == 0 else f"is NOT on it yet: {gist(rc, out)}") + " (scripts/azaria-live.py, DGO-4344)")
            if rc == 0:
                ses["pick"] = key_of(pick)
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
    wait = QUEUED_MIN if next_door(st, run, pick) == ses.get("app") else GRACE_MIN
    dead = (state["state"] in ("none", "gone", "failed") or bool(moved)
            or (state["state"] == "starting"
                and now - since > dt.timedelta(minutes=wait + GRACE_MIN if ses.get("queued") else GRACE_MIN))
            or (state["state"] == "queued" and now - since > dt.timedelta(minutes=wait))
            or (unheard >= NUDGES and not fresh))     # told the slot NUDGES times in a row, across slots, unheard
    missed = any(t.get("run") == run["key"] and t.get("failed") and t.get("pick") == key_of(pick) for t in st.get("opened", []))
    if dead and (missed if moved else state["state"] in ("none", "gone", "failed", "queued", "starting")):
        # an open the door called failed may have started all the same (12-23 19:35: «did not answer», and the session
        # began at 19:37): one of this run's that is up is taken before another is opened
        alt = adopt(run, skip=(ses.get("id"), *dropped), pick=pick)
        alt_state = session_state(alt) if alt else {}
        if (alt and alt_state.get("state") in ("running", "waiting", "idle")
                and (not moved or alt["app"] == door_of(pick) and str(alt.get("title")).startswith(TITLE))):
            if not dry:
                log(run, now, f"adopted {alt['id'][:18]} ({alt_state['state']}), this run's — the session "
                              f"{ses.get('id', '')[:18]} is {state['state']}{'; ' + moved if moved else ''} (scripts/azaria-live.py, DGO-4099)")
                if moved:                             # the one before is let go, and told to stand down in step 3
                    remember(st, "let_go", ses["id"], now, run=run["key"], slot=cell["n"], why="replaced: Live's model was changed")
                    st.setdefault("opened", []).append({"run": run["key"], "slot": cell["n"], "at": stamp(now),
                                                        "via": ses.get("app", ""), "id": ses["id"], "dropped": True})
            ses = {**alt, "run": run["key"], "since": stamp(now), **({"pick": key_of(pick)} if pick else {})}
            state, unheard, dead = alt_state, 0, False
    if dead:
        # a door whose session refused every turn is not tried again this run (a driver that missed is: it is
        # intermittent); when every door refused, they are all tried again in turn
        refused = st.setdefault("refused", {})
        if state.get("refused") and ses.get("app") and not moved:
            refused[run["key"]] = sorted(set(refused.get(run["key"], [])) | {ses["app"]})
        st["refused"] = {k: v for k, v in refused.items() if k == run["key"]}
        app = next_door(st, run, pick)
        why = (f"the session {ses.get('id', '')[:18]} is {state['state']}"
               + (f" ({state['said'][:120]})" if state.get("said") else "") if ses.get("id") else "no session on this run")
        if (moved or unheard >= NUDGES and not fresh) and state["state"] not in ("none", "gone", "failed"):
            why = moved or f"the session {ses['id'][:18]} was told its slot {unheard} times in a row and wrote nothing"
            let_go = "replaced: Live's model was changed" if moved else "replaced for never hearing its slot"
            if not dry and ses["id"] not in dropped:
                dropped.append(ses["id"])             # its own key, never trimmed with `opened` (the second reader)
                for was, ids in (st.get("dropped") or {}).items():   # a run before's, dropped from the list next:
                    for sid in ids if was != run["key"] and isinstance(ids, list) else []:   # kept as let go
                        remember(st, "let_go", sid, now, run=was, why="replaced")
                st["dropped"] = {run["key"]: dropped}
                for sid in {ses["id"], ses.get("from") or ses["id"]}:   # never woken to go on (DGO-4347)
                    remember(st, "let_go", sid, now, run=run["key"], slot=cell["n"], why=let_go)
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
            got = open_session(run, cell, brief(run, cell, q, qfrom, now, True), app, pick)
            if pick and app != door_of(pick):         # never another model in silence
                why += f" — not on the model chosen for Live ({key_of(pick)}): its door did not hold a session"
            st.setdefault("opened", []).append({"run": run["key"], "slot": cell["n"], "at": stamp(now), "via": app,
                                                **({"pick": key_of(pick)} if pick else {}),
                                                **({"id": got["id"]} if got["ok"] else {"failed": got["said"]})})
            for t in st["opened"][:-40]:              # trimmed away: still remembered as this guard's (DGO-4347)
                if t.get("id"):
                    remember(st, "ran", t["id"], now, run=t.get("run", ""), slot=t.get("slot", ""))
            st["opened"] = st["opened"][-40:]
            if got["ok"]:
                remember(st, "ran", got["id"], now, run=run["key"], slot=cell["n"])
                ses = {"app": app, "id": got["id"], "since": stamp(now), "how": "opened", "run": run["key"],
                       **({"pick": key_of(pick)} if pick else {}), **({"queued": True} if got["queued"] else {})}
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
            if oid != t["id"] and not str(oid).startswith("pending-"):   # what a promise of this guard's became
                remember(st, "ran", oid, now, run=t.get("run", run["key"]), was=t["id"])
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
                    for sid in {t["id"], oid}:        # never woken to go on (DGO-4347)
                        remember(st, "let_go", sid, now, run=run["key"], slot=t.get("slot", ""),
                                 why="told to stand down: another session is the run's manager")
                log(run, now, f"{other['id'][:18]} started beside the manager {ses['id'][:18]}: told to stand down "
                              f"({'delivered' if ok2 else 'NOT delivered, try ' + str(t['down_tries'])}) "
                              "(scripts/azaria-live.py, DGO-4099)")
            elif other["state"] in ("failed", "gone"):
                # a promise of the door's line read failed or gone may start all the same: 12-24 04:10 one was released
                # on one such read and began at 04:14 beside the manager, never told (DGO-4147) — a promise is let go
                # on its LOST_READS-th such read in a row; a session's own id read gone is gone
                t["lost"] = t.get("lost", 0) + 1
                if not str(t["id"]).startswith("pending-") or t["lost"] >= LOST_READS:
                    t["released"] = stamp(now)
                    remember(st, "let_go", t["id"], now, run=run["key"], slot=t.get("slot", ""),
                             why=f"its start was read {other['state']}")
            elif other["state"] in ("queued", "starting"):
                t.pop("lost", None)                   # in the door's line again: not in a row any more (a door that
                #                                       did not answer, «unknown», says nothing of it: the second reader)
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
        # who wrote in the slots this look saw (DGO-4128): read before the state is loaded for the save
        wrote = writers(run, i, ses, json.loads(ses0).get("id", ""), since, now) if verdict["ok"] else {}
        # the save is the guard's own fields only, onto the state as it is NOW: a switch pressed off, or a session set,
        # while this tick spent minutes in the doors is never written back over (the second reader, DGO-4099)
        cur = load()
        mine = {"last": verdict, "unheard": {"id": ses.get("id", ""), "n": unheard, "busy": busy}}
        if wrote:                                     # one run's map (≤ 100 slots): the run before's goes with its key
            had = cur.get("held")
            had = had.get(run["key"]) if isinstance(had, dict) else None
            mine["held"] = {run["key"]: {**wrote.get("before", {}), **(had if isinstance(had, dict) else {}),
                                         **wrote.get("now", {})}}
        for k in ("nudges", "opened", "refused", "dropped", "ran", "let_go", "choice"):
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
    try:                                              # the screen's reading: a fault in it never costs the status
        more = reading(st, run, now, cells, q)
        if "now" in more:
            out["now"].update(more.pop("now"))
        out.update(more)
    except Exception as e:                            # noqa: BLE001
        out["reading_failed"] = f"{type(e).__name__}: {e}"[:200]
    try:
        lines = (run["notes"] / LOG).read_text(encoding="utf-8").splitlines()
        out["log"] = lines[-8:]
    except OSError:
        out["log"] = []
    return out


def kept(st: dict) -> list:
    """The run's manager while Live is on — its id and the promise it began as: never let go (DGO-4347)."""
    ses = st.get("session") or {}
    return sorted({ses.get("id"), ses.get("from")} - {None, ""}) if st.get("on") else []


def retired(st: dict | None = None, now: dt.datetime | None = None) -> dict:
    """{session id: why} of the sessions Azaria Live let go — the Claude app's waker (apps/bina-claude/wake-cut.py)
    leaves each of them, so none goes on with a slot that is over (DGO-4347).

    On 2026-12-26 at 20:00 the account's week reset, and the waker woke 15 sessions of the 12-24 run, each told to
    «continue your item»: every one of them had been replaced and told to stand down on 12-25 03:35–08:25, and the
    owner had switched Live off at 11:10. Let go means:
      * replaced for never hearing its slot, told to stand down, or a start read lost (`let_go`, kept KEEP_DAYS; and
        what `dropped` and `opened` still hold of a replacement). Not `released` alone: a start is marked released
        also when it becomes the manager (the second reader);
      * a session this guard opened (`ran`, and `opened`) for a run other than the one the clock is in now. Switched
        off, the clock is in no daily run any more: the owner's switch ends them; a Shabbat goes on without Live, and
        a manager Live opened for it is still that Shabbat's (the second reader).
    Never the run's manager while Live is on (`kept`, which the waker also keeps out of what a promise became), and
    never one this guard only adopted or was given."""
    st = load() if st is None else st
    on = bool(st.get("on"))
    keep = kept(st)
    run = run_now(now or dt.datetime.now(TZ))
    current = run["key"] if run["duty"] == "shabbat" else None
    out = {}

    def add(sid, why):
        if sid and str(sid) not in keep:
            out.setdefault(str(sid), why)
    for sid, rec in (st.get("let_go") or {}).items():
        if isinstance(rec, dict):
            add(sid, f"{rec.get('why') or 'let go'} ({rec.get('run', '')} run, slot {rec.get('slot', '')}, "
                     f"{rec.get('at', '')})")
    for run, ids in (st.get("dropped") or {}).items():
        for sid in ids if isinstance(ids, list) else []:
            add(sid, f"replaced for never hearing its slot ({run} run)")
    opened = [t for t in st.get("opened") or [] if isinstance(t, dict) and t.get("id")]
    for t in opened:
        if t.get("dropped") or t.get("dropped_at"):
            add(t["id"], f"replaced for never hearing its slot ({t.get('run', '')} run, slot {t.get('slot', '')})")
    ran = [(sid, rec.get("run", "")) for sid, rec in (st.get("ran") or {}).items() if isinstance(rec, dict)]
    for sid, of in ran + [(t["id"], t.get("run", "")) for t in opened]:
        if of != current:
            add(sid, f"opened by the {of} run, which is over")
    if not on:
        off = f"Azaria Live switched off at {st.get('off_since') or st.get('since') or '?'} by {st.get('by') or '?'}"
        out = {k: f"{v}; {off}" for k, v in out.items()}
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
        elif verb == "session" and rest[:1] == ["release"]:
            got = release_session(rest[1] if len(rest) > 1 else "", now)
        elif verb == "session":
            got = set_session(*(rest + ["", ""])[:2], now)
        elif verb == "new-args":                      # scripts/shabbat-on-start.sh: Live's manager opens on its model
            pick = choice(load()) if load().get("on") else {}
            print("\n".join([door_of(pick), *new_args(door_of(pick), pick)]) if pick else "")
            return 0
        elif verb == "watch":
            held = one_guard()
            got = (watch(now, dry="--dry" in rest) if held is not False
                   else {"live": "on", "busy": "another guard is watching this tick"})
        elif verb == "retired":
            st = load()
            if not st and STATE.is_file() and STATE.stat().st_size:   # an answer of «none» would wake them all
                raise ValueError(f"{STATE} cannot be read")
            got = {"live": bool(st.get("on")), "retired": retired(st, now), "kept": kept(st)}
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
