#!/usr/bin/env python3
"""board.py — the board of Azaria as a product: every row read from its source, now (DGO-4430).

The rows are declared in rows.yaml beside this file: what must be true, its target, and how its number is read. This
reads them and says, aspect by aspect, which are green. A row nothing measures is «אין מדידה» and is never green: an
aspect is closed by its rows, not by its work items (the proposal of DGO-4339).

    ./dgo azaria board                 # the board, by aspect
    ./dgo azaria board --aspect 4      # one aspect
    ./dgo azaria board --json          # for a program
    ./dgo azaria board --models        # how each model does in the group: answered, first word, answer; two weeks
    ./dgo azaria board --record        # …and keep the reading; the rows that were green and are not any more are
                                       #   ONE notice on the DGO's notice board, ended when they are green again;
                                       #   and ask qa for the next run of the checks the rows lean on

It runs no test and changes nothing of the product: it reads git and the checkout's files, Plane's counts, the logs
and the JSON answers of this DGO's own containers, and what `./dgo qa list --kept` and `./dgo azaria-group` say (qa's
last count with every result since: nothing of qa's is counted for the board, and its look asks qa's runner for a new
count; a count older than a day is no measure). A check holds its row for a day after it passed, and a check that
never ran is red: the kept reading asks qa's runner for them (`./dgo qa ask`), and does not wait for it.

A reading takes a minute at most, on any machine: the rows are read all at once, a source gets what is left of the
minute, and one that does not answer in it is «אין מדידה» for this reading, its own rows only. So the hour always
keeps a reading.
Python's standard library and PyYAML.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import contextlib
import datetime as dt
import fnmatch
import functools
import importlib.util
import json
import os
import re
import signal
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import model_table  # noqa: E402 — beside this file

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ROWS = HERE / "rows.yaml"
KEPT = ROOT / "data" / "azaria" / "board" / "readings.jsonl"
DGO = str(ROOT / "dgo")
GREEN, RED, NONE = "green", "red", "none"
SAID = {GREEN: "ירוק", RED: "אדום", NONE: "אין מדידה"}
WEEK = 7          # an aspect is complete when every row of it has been green this many days running
# The hour's measure ends the board at two minutes (scripts/progress.py BOARD_S), and then no reading is kept. So a
# kept reading spends them by a plan: the sources, the notice, the question to qa. What is left is for starting.
READ_S, TELL_S, ASK_S = 60, 20, 15
UNTIL = float("inf")        # when the reading in hand ends, on time.monotonic's clock; outside a reading, never


class Unmeasured(Exception):
    """A number that could not be read here. Its row is «אין מדידה», with this reason, and never green."""


def in_time(most: float = float("inf")) -> float:
    """The seconds a source may take: its own bound, or what is left of the reading in hand when that is less. With
    nothing left it is not asked at all: its row is unmeasured, and the reading is kept in time."""
    left = min(most, UNTIL - time.monotonic())
    if left <= 0:
        raise Unmeasured("הקריאה של הלוח נגמרה לפני שהמקור נשאל")
    return left


@functools.cache
def office():
    """The DGO's own readers of its engine and of Plane (scripts/progress.py: deployment, engine, psql): one
    definition of each, read where it is."""
    spec = importlib.util.spec_from_file_location("dgo_progress", ROOT / "scripts" / "progress.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# The commands in flight. Each leads a group of its own, so only the board ends one: at its bound, and when the
# reading is stopped. One in flight when the board itself is killed (the hour, at BOARD_S) goes on to its own end.
LIVE: set = set()


def end(proc: subprocess.Popen) -> None:
    """End a command with everything it started."""
    with contextlib.suppress(OSError):      # it ended by itself at this very moment
        os.killpg(proc.pid, signal.SIGKILL)


def out(cmd: list, timeout: float = 180, stdin: str | None = None, both: bool = False) -> str:
    """What a read-only command printed (with `both`, its two streams as one), or Unmeasured with what it said. It gets
    its own bound, or what is left of the reading. One that does not answer in it is ended with everything it started:
    the reader is a grandchild of `dgo`, and would go on for nobody."""
    name = Path(cmd[0]).name
    in_time()                   # with nothing left of the reading, it is not started at all
    try:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdin=None if stdin is None else subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT if both else subprocess.PIPE, text=True, encoding="utf-8",
                                errors="replace", env=office().engine(), start_new_session=True)
    except OSError as e:
        raise Unmeasured(f"אי אפשר להריץ כאן את {name}") from e
    LIVE.add(proc)
    left = min(timeout, UNTIL - time.monotonic())       # taken once it started: the reading may have ended meanwhile
    try:
        with proc:
            try:
                said, aside = proc.communicate(stdin, left)
            except subprocess.TimeoutExpired as e:
                end(proc)
                raise Unmeasured(f"{name} לא ענה בתוך {timeout:.0f} שניות" if left == timeout
                                 else f"{name} לא ענה עד סוף הקריאה של הלוח") from e
    finally:
        LIVE.discard(proc)
    if proc.returncode != 0:
        lines = [x.strip() for x in (aside or said or "").splitlines() if x.strip()]
        raise Unmeasured((lines[-1] if lines else f"{name} יצא {proc.returncode}")[:160])
    return said


def said_json(cmd: list, timeout: float = 180):
    """The JSON a command of this DGO prints."""
    try:
        return json.loads(out(cmd, timeout))
    except ValueError as e:
        raise Unmeasured(f"{' '.join(Path(x).name for x in cmd[:3])} לא ענה ב־JSON") from e


def once(memo: dict, key, read):
    """One read per reading of the board, also when it failed: a verb that hangs costs its wait once, not per row. Rows
    are read all at once, so the first that asks reads, and the others wait for what it got."""
    with memo.setdefault(("once", key), threading.Lock()):
        if key not in memo:
            try:
                memo[key] = read()
            except Unmeasured as e:
                memo[key] = e
    if isinstance(memo[key], Unmeasured):
        raise memo[key]
    return memo[key]


def container(app: str) -> str:
    return f"{app}-{office().deployment()}"


def ask(app: str, url: str):
    """The JSON a container of this DGO answers at <url>, asked from inside it: its own loopback, no port opened, and
    with the container's own token where it holds one (the token never leaves it). A page it does not have (404) is
    None; any other refusal (401, 500) is no answer."""
    js = ("const fs = require('fs'), f = process.env.AGENT_TOKEN_FILE;"
          "const headers = f && fs.existsSync(f) ? {authorization: 'Bearer ' + fs.readFileSync(f, 'utf8').trim()} : {};"
          "fetch(process.argv[1], {headers})"
          ".then(r => r.status === 404 ? 'null' : r.ok ? r.text() : Promise.reject(`HTTP ${r.status}`))"
          ".then(t => process.stdout.write(t)).catch(e => { console.error(String(e)); process.exit(1) })")
    return said_json(["docker", "exec", container(app), "node", "-e", js, url], timeout=60)


def pick(doc, path: str):
    """One value of a JSON document: `a.b[key=value].c` — a key, or the first item of a list whose key says value."""
    for step in re.findall(r"\[[^\]]+\]|[^.\[\]]+", path):
        if step.startswith("["):
            key, _, value = step[1:-1].partition("=")
            doc = next((x for x in doc if isinstance(x, dict) and str(x.get(key)) == value), None) \
                if isinstance(doc, list) else None
        else:
            doc = doc.get(step) if isinstance(doc, dict) else None
        if doc is None:
            raise Unmeasured(f"אין {path} בתשובה")
    return doc


def tracked(paths: list, skip: list) -> list:
    """The tracked files these pathspecs name, without the names to skip. `*` stays inside its folder, `**` crosses
    folders, and a folder is all of it. A path that names no tracked file is no answer: a folder that moved would read
    as nothing, and nothing is not a zero."""
    files = {}
    for path in paths:
        found = [f for f in out(["git", "--glob-pathspecs", "ls-files", "-z", "--", path]).split("\0") if f]
        if not found:
            raise Unmeasured(f"אין קובץ במעקב בנתיב {path}")
        files.update(dict.fromkeys(found))
    return [f for f in files if not any(fnmatch.fnmatch(Path(f).name, s) for s in skip)]


def lines_of(path: str) -> list:
    in_time()           # a row that reads thousands of files ends with the reading, like one that asks a command
    try:
        return (ROOT / path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def newer(path: str, than: dt.datetime) -> bool:
    """Whether a file of the checkout was written after this time. One that is not there was not."""
    try:
        return (ROOT / path).stat().st_mtime > than.timestamp()
    except OSError:
        return False


def when(stamp: str) -> dt.datetime:
    """A time as the DGO's tools write it: ISO, with «Z», with any fraction of a second."""
    return dt.datetime.fromisoformat(re.sub(r"\.\d+", "", stamp).replace("Z", "+00:00"))


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def counted(n: int, one: str, many: str) -> str:
    """A count with its noun, as Hebrew says it: «שיחה אחת», «3 שיחות»."""
    return one if n == 1 else f"{n:,} {many}"


# ── the probes: each reads one number from its source, and returns it with a word about it ─────────────────────────
def ahead(p: dict, memo: dict):
    """Commits that one line has and another lacks: of each tip (HEAD when none is named) and not in the base."""
    counts = {tip: int(out(["git", "rev-list", "--count", f"{p['base']}..{tip}", "--", *p.get("paths", [])]))
              for tip in p.get("tips", ["HEAD"])}
    return sum(counts.values()), " · ".join(f"{tip.split('/')[-1]}: {n:,}" for tip, n in counts.items() if "tips" in p)


def grep(p: dict, memo: dict):
    """Lines that match (`count: files` → the files that hold one). `code: true` leaves out a line that is only a
    comment."""
    pattern, lines, files = re.compile(p["pattern"]), 0, 0
    for f in tracked(p["paths"], p.get("except", [])):
        hits = sum(1 for ln in lines_of(f) if pattern.search(ln) and not (p.get("code") and ln.lstrip().startswith("#")))
        lines, files = lines + hits, files + bool(hits)
    if p.get("count") == "files":
        return files, counted(lines, "שורה אחת", "שורות") if lines else ""
    return lines, ("בקובץ אחד" if files == 1 else f"ב־{files:,} קבצים") if lines else ""


def longest(p: dict, memo: dict):
    sizes = sorted(((len(lines_of(f)), f) for f in tracked(p["paths"], p.get("except", []))), reverse=True)
    if not sizes:
        raise Unmeasured("אין קבצים כאלה")
    return sizes[0][0], " · ".join(f"{Path(name).name} {size:,}" for size, name in sizes[:4])


def uncommitted(p: dict, memo: dict):
    """Files of the product that differ from the last commit, or that git does not know: code like that runs in no
    other DGO, and a mounted container may already be running it. Git writes nothing for it and takes no lock: a
    status that the end of a reading cuts in the middle would leave its lock on the checkout every writer shares."""
    said = out(["git", "--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=all", "--",
                *p["paths"]]).split("\0")
    changed = []
    while said:
        entry = said.pop(0)
        if entry:
            changed.append(entry[3:])
            if entry[0] in "RC":
                said.pop(0)                 # a rename names its old path after it
    folders = collections.Counter("/".join(f.split("/")[:2]) for f in changed)
    return len(changed), " · ".join(f"{d}: {n}" for d, n in folders.most_common())


def plane(p: dict, memo: dict):
    def lit(x) -> str:
        return "'" + str(x).replace("'", "''") + "'"
    q = ("select count(*) from issues i join states s on s.id = i.state_id join projects pr on pr.id = i.project_id "
         "where i.deleted_at is null and s.\"group\" not in ('completed', 'cancelled') and pr.identifier = "
         + lit(p["project"]))
    if p.get("priority"):
        q += " and i.priority in (%s)" % ", ".join(lit(x) for x in p["priority"])
    if p.get("label"):
        q += (" and exists (select 1 from issue_labels il join labels l on l.id = il.label_id "
              "where il.issue_id = i.id and il.deleted_at is null and l.name = %s)" % lit(p["label"]))
    if p.get("families"):                       # every label that begins so; an item of two families is one item
        q += (" and exists (select 1 from issue_labels il join labels l on l.id = il.label_id "
              "where il.issue_id = i.id and il.deleted_at is null and starts_with(l.name, %s))" % lit(p["families"]))
    rows = office().psql(q, in_time(120))
    if not rows:
        raise Unmeasured("Plane לא ענה")
    n, each = int(rows[0][0]), []
    if n and p.get("families"):                 # …and how many items each family holds
        each = office().psql(q.replace("select count(*) from issues i", "select f.name, count(*) from issues i "
                                       "join issue_labels fl on fl.issue_id = i.id and fl.deleted_at is null "
                                       "join labels f on f.id = fl.label_id and starts_with(f.name, %s)" % lit(p["families"]), 1)
                             + " group by f.name order by 2 desc, 1", in_time(120))
    return n, " · ".join(f"{name.removeprefix(p['families']).strip()}: {k}" for name, k in each)


def fetch(p: dict, memo: dict):
    return pick(ask(p["container"], p["url"]), p["pick"]), ""


def context(p: dict, memo: dict):
    """The context of the group's conversations, as «שיח» measures each: the peak of a conversation that came from a
    group message, over the last days."""
    said = once(memo, ("ask", p["container"], p["url"]), lambda: ask(p["container"], p["url"]))
    since = (now() - dt.timedelta(days=p["days"])).timestamp() * 1000
    peaks = [s["peak"] for s in pick(said, "sessions") if s.get("msg") and s.get("peak") and (s.get("updated") or 0) >= since]
    if not peaks:
        raise Unmeasured("אין שיחות מהקבוצה בחלון הזה")
    return STATS[p["stat"]](peaks), counted(len(peaks), "שיחה אחת", "שיחות")


def steer(p: dict, memo: dict):
    """Doors that do not declare a mid-turn message: one with no such page declares nothing. A door that does not
    answer is not one that said no."""
    silent = []
    for door in p["doors"]:
        try:
            said = ask(door["container"], f"http://127.0.0.1:{door['port']}/v1/limits")
        except Unmeasured as e:
            raise Unmeasured(f"{door['container']}: {e}") from e
        if not (isinstance(said, dict) and said.get("steer") is True):
            silent.append(door["container"])
    return len(silent), ("לא מצהירים: " + ", ".join(silent)) if silent else ""


def contract(p: dict, memo: dict):
    """What the providers break of the one contract: its suite only reads (no conversation is opened, no model is called)
    and runs inside each one's own container, so its token never leaves it. One that does not answer is no zero."""
    suite, broken, at = (ROOT / p["suite"]).read_text(encoding="utf-8"), 0, []
    for door in p["doors"]:
        try:
            said = json.loads(out(["docker", "exec", "-i", container(door["container"]), "node", "--input-type=module",
                                   "-", str(door["port"])], stdin=suite).strip().splitlines()[-1])
            failed = len(said["failed"])
        except Unmeasured as e:
            raise Unmeasured(f"{door['container']}: {e}") from e
        except (ValueError, LookupError, TypeError) as e:
            raise Unmeasured(f"{door['container']}: הסדרה לא הגיעה לסופה") from e
        broken += failed
        if failed:
            at.append(f"{door['container']}: {failed}")
    return broken, " · ".join(at)


STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")      # how `docker logs -t` opens each line, in UTC
CARRIED = "carried logs"    # the memo's key for what the kept readings found in the logs (CARRY, on the disk)
CARRY = KEPT.parent / "logs.json"
GAP_H = 2                   # a reading is kept every hour; one that was late still goes on, two that were missed do not


def carry(path: Path = CARRY) -> dict:
    """What the kept readings found in the logs. A file that cannot be read is none: the logs are then read alone."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in doc.items() if v["from"] and v["to"] and isinstance(v["lines"], list)}
    except FileNotFoundError:
        return {}
    except (ValueError, TypeError, KeyError, AttributeError):
        print(f"board: {path} is not what the readings kept, read without it", file=sys.stderr)
        return {}


def keep_logs(carried: dict, path: Path = CARRY) -> None:
    """Keep them for the next reading, whole or not at all; a row that is read no more is forgotten after a week."""
    week = f"{now() - dt.timedelta(days=7):%Y-%m-%dT%H:%M:%S}"
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new")
    new.write_text(json.dumps({k: v for k, v in carried.items() if v["to"] >= week}, ensure_ascii=False), encoding="utf-8")
    new.replace(path)


def lines_held(p: dict, memo: dict) -> tuple:
    """→ (the (stamp, line) pairs of a container's log that meet the pattern in the last hours, how many hours of them it
    covers, what of the window nobody saw, in words). The log is read as
    docker holds it, each line with its time and its two streams in one order, and its first line says what it covers:
    docker cuts an old log by its size and a container made again starts a new one, so a log younger than its window
    proves nothing by being empty. A pattern meets the lines as the container wrote them, without docker's time.

    A container of this DGO is made again several times a day, and each time its log began anew, so a window of a day was
    never covered. What a kept reading found (memo[CARRIED]: this pattern's lines and nothing else) goes on into the
    next one, where the log here begins within GAP_H of that reading: the time nobody saw is at most that, and is said."""
    name = container(p["container"])
    held = once(memo, ("logs", name), lambda: sorted(
        line.partition(" ")[::2] for line in out(["docker", "logs", "-t", name], both=True).split("\n") if STAMP.match(line)))
    if not held:
        raise Unmeasured("היומן ריק")
    since = f"{now() - dt.timedelta(hours=p['since']):%Y-%m-%dT%H:%M:%S}"
    first, unseen = held[0][0][:19], 0
    lines = {(stamp, said) for stamp, said in held if stamp[:19] >= since and re.search(p["pattern"], said, re.M)}
    carried, key = memo.get(CARRIED), f"{name}|{p['since']}|{p['pattern']}"
    before = (carried or {}).get(key)
    if before and before["from"] < first:
        gap = max(0.0, (when(first + "Z") - when(before["to"] + "Z")).total_seconds() / 60)
        if gap <= GAP_H * 60:
            first, unseen = before["from"], before.get("unseen", 0) + round(gap)
            lines |= {(stamp, said) for stamp, said in before["lines"] if stamp[:19] >= since}
    if carried is not None:
        carried[key] = {"from": first, "to": f"{now():%Y-%m-%dT%H:%M:%S}", "unseen": unseen, "lines": sorted(lines)}
    hours = int((now() - when(first + "Z")).total_seconds() // 3600)
    short = f"היומן מכסה רק {counted(hours, 'שעה אחת', 'שעות')} מתוך {p['since']}" if hours < p["since"] else ""
    if unseen:
        short = " · ".join(x for x in (short, f"{counted(unseen, 'דקה אחת', 'דקות')} סביב הפעלות מחדש לא נקראו") if x)
    return sorted(lines), hours, short


def logs(p: dict, memo: dict):
    """How many lines of a container's log say it in the last hours, or the median of the number in them."""
    lines, hours, short = lines_held(p, memo)
    found = [m for _, said in lines for m in re.findall(p["pattern"], said, re.M)]
    if p["stat"] == "count":
        if hours < p["since"] and not found:
            raise Unmeasured(short)
        return len(found), short
    if not found:
        raise Unmeasured(short or "אין שורות כאלה ביומן בחלון הזה")
    return (statistics.median(float(x) for x in found),
            " · ".join(x for x in (counted(len(found), "מדידה אחת", "מדידות"), short) if x))


TABLE = "model table"       # the memo's key for the rows of it, for `--models`


def models(p: dict, memo: dict):
    """How many models do worse in the group this week than in the week before it (model_table.py), off the relay's log.
    The table itself is left in the memo. A model with too few messages in either week is not compared, and while none
    can be compared nothing is said to be well."""
    lines, _, short = lines_held({**p, "since": 2 * model_table.WEEK_H, "pattern": model_table.LINES}, memo)
    rows = memo[TABLE] = model_table.table(lines, now())
    compared = [r for r in rows if model_table.compared(r)]
    asked = counted(sum(r["now"]["asked"] for r in rows), "הודעה אחת", "הודעות")
    if not compared:
        raise Unmeasured(" · ".join(x for x in (
            f"הטבלה נאספת: {counted(len(rows), 'מודל אחד', 'מודלים')}, {asked} השבוע, ועוד אין שבוע קודם להשוות אליו", short) if x))
    down = [f"{r['model']}: {', '.join(model_table.NAMES[x] for x in r['worse'])}" for r in compared if r["worse"]]
    return len(down), " · ".join([*down, f"הושוו {counted(len(compared), 'מודל אחד', 'מודלים')}"] + ([short] if short else []))


def qa_checks(memo: dict) -> dict:
    """Every check of this DGO by its id, with its app and its last result, as qa keeps them (`./dgo qa list --kept`):
    its last count with every result since. Counting them anew took a busy machine six minutes, and the reading has
    one. When qa last looked for its checks, where it says so, is left in the memo beside them (QA_SEEN). A count
    holds as long as a check does, a day: an older one names the checks of another day, and is no measure."""
    def read():
        doc = said_json([DGO, "qa", "list", "--kept", "--json"])
        try:
            seen = doc["data"].get("seen") or doc["data"].get("at")
            memo[QA_SEEN] = when(seen) if seen else None
            old = bool(seen) and memo[QA_SEEN] < now() - dt.timedelta(hours=HOLDS_H)
            checks = {c["id"]: dict(c, app=a["id"]) for a in doc["data"]["apps"] for c in a["checks"]}
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise Unmeasured("dgo qa list ענה בצורה שהלוח לא מכיר") from e
        if old:
            raise Unmeasured("qa לא ספר את הבדיקות שלו מעל יממה" + (f" · {QA_OFF}" if qa_off(memo) else ""))
        return checks
    return once(memo, "qa", read)


def qa_off(memo: dict) -> bool:
    """Whether the app that runs the checks is turned off on this DGO: then nothing runs them each day, and a check
    that only waited says nothing about the product (DGO-4842). The state is a long file: read once per reading."""
    def read():
        try:
            with (ROOT / "platform.state.yaml").open(encoding="utf-8") as f:
                app = yaml.load(f, getattr(yaml, "CSafeLoader", yaml.SafeLoader))["apps"]["qa"]
            return app.get("state") == "disabled" or app.get("enabled") is False
        except (OSError, ValueError, yaml.YAMLError, KeyError, TypeError, AttributeError):
            return False
    return once(memo, "qa off", read)


def waited(seen: collections.Counter, said: str, memo: dict) -> None:
    """With qa turned off, a row whose checks hold but for those that did not run lately has no measure. One that
    failed, could not run here or is unknown keeps its row red as ever."""
    if seen["aged"] + seen["new"] and not set(+seen) - {"ok", "aged", "new"} and qa_off(memo):
        raise Unmeasured(f"{said} · {QA_OFF}")


QA_OFF = "היישום «אבטחת איכות» כבוי"
QA_SEEN = "qa seen"
QA_SAYS = {"ok": "עברו", "bad": "נכשלו", "new": "לא רצו אף פעם", "none": "לא ניתן להריץ כאן",
           "aged": "לא רצו מעל יממה", "unknown": "לא קיימות ב־qa"}
HOLDS_H = 26        # a check that passed holds its row for a day: «ran every day, and passed» (the proposal's rule).
ASKED_H = 22        # Its next run is asked for at this age, so a runner that is busy for hours still makes it in time


def aged(check: dict, hours: int) -> bool:
    """Whether a check's last run is older than this, or was never made."""
    return not check.get("at") or when(check["at"]) < now() - dt.timedelta(hours=hours)


def qa(p: dict, memo: dict):
    """How many checks do not hold: failed, never ran, could not run, unknown to qa, or passed more than a day ago.
    What changed since a check passed does not count against it: qa calls a check due at every edit of its app's
    folder and nobody ran it again, so a row whose checks only waited was told as one that fell (DGO-4482). With no
    check at all, nothing holds the row."""
    known = qa_checks(memo)
    checks = ([c for c in known.values() if c["app"] in p["apps"]] if "apps" in p
              else [known.get(c) or {"v": "unknown"} for c in p["checks"]])
    if not checks:
        raise Unmeasured("אין ל־qa בדיקות כאלה")
    seen = collections.Counter("aged" if c.get("v") == "ok" and aged(c, HOLDS_H) else c.get("v") for c in checks)
    said = " · ".join(f"{QA_SAYS.get(k, k)} {n}" for k, n in seen.most_common())
    waited(seen, said, memo)
    return len(checks) - seen["ok"], said


def screens(p: dict, memo: dict):
    """How many screens of these apps do not look as a person said is right, as qa's pictures tell it: they moved since,
    did not draw, or were not taken for a day."""
    shot = [c for c in qa_checks(memo).values() if c["app"] in p["apps"] and "tile" in c]
    if not shot:
        raise Unmeasured("אין ל־qa מסכים של היישומים האלה")
    if any("moved" not in c for c in shot):
        raise Unmeasured("qa לא אמר אילו מסכים זזו")
    off = collections.Counter("moved" if c["moved"] else "aged" if c.get("v") == "ok" and aged(c, HOLDS_H) else c.get("v")
                              for c in shot)
    said = " · ".join(f"{dict(QA_SAYS, moved='השתנו מאז שאושרו', ok='כמו שאושרו').get(k, k)} {n}"
                      for k, n in off.most_common())
    waited(off, said, memo)
    return len(shot) - off["ok"], said


def ask_qa(rows: list, memo: dict) -> None:
    """Ask qa's runner for the next run of what the rows lean on, and do not wait for it. An app of theirs is asked
    for whole, once a day: when a check of it is ASKED_H old or never ran. A check they name is asked for at that age
    too, and with every kept reading while it does not hold: one that a busy machine cut off is back within the hour.
    What goes wrong here is said aside and stops nothing: the reading is kept by now."""
    probes = [r["probe"] for r in rows if (r.get("probe") or {}).get("kind") == "qa"]
    try:
        known = qa_checks(memo) if probes else {}
        apps, named = ({x for p in probes for x in p.get(k, [])} for k in ("apps", "checks"))
        whole = {c["app"] for c in known.values() if c["app"] in apps and aged(c, ASKED_H)}
        want = sorted(whole | {c["id"] for c in known.values() if c["id"] in named and c["app"] not in whole
                               and (c.get("v") != "ok" or aged(c, ASKED_H))})
        if want:
            out([DGO, "qa", "ask", *want], timeout=ASK_S)
    except (Unmeasured, ValueError, TypeError) as e:    # qa is silent, its ask did not end well, a time of its is not one
        print(f"board: asking qa for the next run did not end well ({e})", file=sys.stderr)


def unrun(p: dict, memo: dict):
    """Test files of the product that no check of qa runs. One written after qa last looked for its checks is not
    judged yet: qa has not seen it, so it is said beside the number, and qa's next count decides."""
    known, seen = {c.get("file") for c in qa_checks(memo).values()}, memo.get(QA_SEEN)
    lost = [f for f in tracked(p["paths"], [])
            if f not in known and any(fnmatch.fnmatch(Path(f).name, n) for n in p["names"])]
    late = [f for f in lost if seen and newer(f, seen)]
    folders = collections.Counter(str(Path(f).parent) for f in lost if f not in late)
    return len(lost) - len(late), " · ".join([f"{d}: {n}" for d, n in folders.most_common(3)]
                                             + ([f"עוד לא נספרו ב־qa: {len(late)}"] if late else []))


def desk(p: dict, memo: dict):
    asked = once(memo, "desk", lambda: said_json([DGO, "azaria-group", "desk", "list", "--all", "--json"]))
    if not isinstance(asked, list):
        raise Unmeasured("השולחן של הקבוצה לא ענה ברשימה")
    if p["what"] == "stale":
        day = now() - dt.timedelta(days=1)
        rows = [r for r in asked if r.get("state") == "working" and when(r.get("updated") or r["at"]) < day]
    else:
        rows = [r for r in asked if r.get("state") == "done" and not r.get("proof")]
    return len(rows), "מתוך " + counted(len(asked), "בקשה אחת", "בקשות")


def access(p: dict, memo: dict):
    said = said_json([DGO, "azaria-group", "access"])
    if not isinstance(said, dict):
        raise Unmeasured("ניהול הגישה של הקבוצה לא ענה")
    return bool(said.get("only_approved")), counted(len(said.get("people") or []), "מאושר אחד", "מאושרים")


def sections(p: dict, memo: dict):
    """The declared kinds of section this product does not hold live, as «מוצרים» itself judges each. One it has no
    section for at all is not live."""
    said = said_json([DGO, "product", "list", "--json"])
    said = said.get("data", said) if isinstance(said, dict) else {}
    ours = next((x for x in said.get("products") or [] if x.get("id") == p["product"]), None)
    kinds = [k.get("id") if isinstance(k, dict) else k for k in said.get("kinds") or []]
    if not ours or not kinds:
        raise Unmeasured("«מוצרים» לא אמר מה המדורים של המוצר")
    state = {x.get("kind"): x for x in ours.get("sections") or []}
    off = [k for k in kinds if (state.get(k) or {}).get("as") != "live"]
    named = [((state.get(k) or {}).get("name") or {}).get("he") or k for k in off]
    return len(off), "לא חיים: " + ", ".join(named) if off else ""


PROBES = {f.__name__: f for f in (ahead, grep, longest, uncommitted, plane, fetch, context, steer, contract, logs, qa,
                                  unrun, desk, access, sections, screens, models)}
LATE = "unmeasured"     # the one row that counts the others, so it is read after them
STATS = {"max": max, "median": statistics.median}
# what the declaration of each kind must say, and the words it may say it in, checked before anything is read
NEEDS = {"ahead": ("base",), "grep": ("pattern", "paths"), "longest": ("paths",), "uncommitted": ("paths",),
         "plane": ("project",), "fetch": ("container", "url", "pick"), "context": ("container", "url", "stat", "days"),
         "steer": ("doors",), "contract": ("doors", "suite"), "logs": ("container", "since", "pattern", "stat"), "qa": (), "unrun": ("paths", "names"),
         "desk": ("what",), "access": (), "sections": ("product",), "screens": ("apps",), "models": ("container",), LATE: ()}
WORDS = {("context", "stat"): tuple(STATS), ("logs", "stat"): ("count", "median"), ("desk", "what"): ("stale", "unproved"),
         ("grep", "count"): ("files",)}


# ── the board ─────────────────────────────────────────────────────────────────────────────────────────────────────
def faults(doc: dict) -> list:
    """What is wrong in the declaration itself, said before anything is measured."""
    wrong, seen = [], set()
    for row in doc.get("rows") or []:
        rid = row.get("id") or "?"
        probe = row.get("probe")
        if rid in seen:
            wrong.append(f"{rid}: the id is used twice")
        seen.add(rid)
        if row.get("aspect") not in (doc.get("aspects") or {}):
            wrong.append(f"{rid}: no such aspect")
        if not row.get("he") or not row.get("source"):
            wrong.append(f"{rid}: a row says what must be true (he) and where it comes from (source)")
        if len({"max", "is"} & set(row.get("target") or {})) != 1:
            wrong.append(f"{rid}: its target is one of max, is")
        if bool(probe) == bool(row.get("why")):
            wrong.append(f"{rid}: a row says how it is read (probe) or why it is not (why), one of the two")
        if probe and probe.get("kind") not in NEEDS:
            wrong.append(f"{rid}: no probe of kind {probe.get('kind')}")
        elif probe:
            lacks = [k for k in NEEDS[probe["kind"]] if k not in probe]
            if probe["kind"] == "qa" and bool(probe.get("apps")) == bool(probe.get("checks")):
                lacks.append("apps or checks, one of the two")
            if lacks:
                wrong.append(f"{rid}: its probe does not say {', '.join(lacks)}")
            wrong += [f"{rid}: its {key} is one of {', '.join(words)}" for (kind, key), words in WORDS.items()
                      if kind == probe["kind"] and key in probe and probe[key] not in words]
    return wrong


def load(path: Path = ROWS) -> dict:
    """The declaration, refused whole when a row of it is wrong. A list of paths may hold a list named elsewhere
    (`*product`): each row gets one flat list, so a set of paths is written once."""
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    wrong = faults(doc)
    if wrong:
        raise SystemExit("board: " + "\nboard: ".join(wrong))
    for row in doc["rows"]:
        if "paths" in (row.get("probe") or {}):
            row["probe"]["paths"] = [p for x in row["probe"]["paths"] for p in (x if isinstance(x, list) else [x])]
    return doc


def meets(target: dict, value) -> bool:
    if "is" in target:
        return value == target["is"]
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value <= target["max"]


def read(rows: list, probes: dict = PROBES, memo: dict | None = None, within: float = READ_S) -> list:
    """Every row with its number, read now: all the rows at once, a source that several rows share once, inside
    `within` seconds, of which a source gets what is left. A probe that breaks, or a source that does not answer in
    time, is its own rows unmeasured, never the board and never another row. What the sources answered is left in
    `memo`, for a caller that asks them again."""
    global UNTIL
    memo = {} if memo is None else memo

    def read_one(row: dict) -> tuple:
        probe = row.get("probe") or {}
        one = {"id": row["id"], "aspect": row["aspect"], "he": row["he"], "source": row["source"],
               "target": row["target"], "value": None, "note": row.get("why", ""), "state": NONE}
        if probe and probe["kind"] != LATE:
            try:
                one["value"], one["note"] = probes[probe["kind"]](probe, memo)
            except Unmeasured as e:
                one["note"] = str(e)
            except Exception as e:      # noqa: BLE001 — whatever a source answered, the other rows are still read
                one["note"] = "הקריאה של השורה נכשלה"
                print(f"board: {row['id']}: {type(e).__name__}: {e}", file=sys.stderr)
        return probe.get("kind"), one

    UNTIL = time.monotonic() + within
    try:
        with concurrent.futures.ThreadPoolExecutor(len(rows) or 1) as pool:
            try:
                got = list(pool.map(read_one, rows))
            except BaseException:               # stopped by hand: the terminal's Ctrl-C does not reach the sources
                UNTIL = float("-inf")           # no source is asked any more,
                for proc in list(LIVE):         # and those in flight end now, not at the end of their bound
                    end(proc)
                raise
    finally:
        UNTIL = float("inf")            # what comes after the reading (the notice, the question to qa) has its own time
    for kind, one in got:
        if kind == LATE:
            one["value"] = sum(1 for k, other in got if k != LATE and other["value"] is None)
        if one["value"] is not None:
            one["state"] = GREEN if meets(one["target"], one["value"]) else RED
    return [one for _, one in got]


def kept(path: Path = KEPT) -> list:
    """The readings kept so far, oldest first: each a time, every row's [state, value], and the rows that were down.
    A line that is not one (a write cut in the middle, another program's line) is said and passed over, so no reader
    of them meets it."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    readings = []
    for n, line in enumerate(lines, 1):
        try:
            reading = json.loads(line)
            when(reading["at"])
            if not (all(isinstance(said, list) and said for said in reading["rows"].values())
                    and isinstance(reading.get("down", []), list)):
                raise ValueError(line)
            readings.append(reading)
        except (ValueError, TypeError, KeyError, AttributeError):
            if line.strip():
                print(f"board: {path}:{n} is not a reading, passed over", file=sys.stderr)
    return readings


def green_before(readings: list, today: dt.date) -> collections.Counter:
    """For each row, how many days running, up to yesterday, the day's last reading had it green. A day is this
    machine's day, and a day with no reading ends the count: nobody measured it. Today is not counted here: its state
    is the reading in hand."""
    last = {}
    for r in readings:
        last[when(r["at"]).astimezone().date()] = r["rows"]
    days, day, green = collections.Counter(), today - dt.timedelta(days=1), None
    while day in last:
        still = {rid for rid, said in last[day].items() if said[0] == GREEN}
        green = still if green is None else green & still
        days.update(green)
        day -= dt.timedelta(days=1)
    return days


def record(got: list, before: list, path: Path = KEPT, tell=None) -> list:
    """Keep this reading after the ones kept before it, and keep the DGO's notice board right about the rows that are
    DOWN: green once, not green now. The notice is posted when that list changes, and again while a post was not
    taken. → the rows that fell now."""
    last = before[-1] if before else {}
    now_is = {r["id"]: r for r in got}
    fell = [r for r in got if r["state"] != GREEN and last.get("rows", {}).get(r["id"], [NONE])[0] == GREEN]
    still = [rid for rid in last.get("down", []) if rid in now_is and now_is[rid]["state"] != GREEN]
    down = still + [r["id"] for r in fell]
    reading = {"at": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "rows": {r["id"]: [r["state"], r["value"]] for r in got},
               "down": down}
    if (down != last.get("down", []) or last.get("untold")) and (tell or notice)([now_is[rid] for rid in down]) is False:
        reading["untold"] = True
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab+") as f:
        if f.seek(0, 2):                    # a write cut in the middle left no end of line: this reading would be
            f.seek(-1, 2)                   # glued to it, and passed over with it
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write((json.dumps(reading, ensure_ascii=False) + "\n").encode())
    return fell


def notice(down: list) -> bool:
    """The board's ONE notice on the DGO's notice board («התראות»), upserted by its source: the rows that are down, or,
    with none left, that the episode is over. Posted from inside the notifications container, whose port is open to no
    one else. → whether it was taken."""
    doc = {"source": "azaria", "source_id": "board", "link": "/#/m/bina"}
    if down:
        doc.update(level="warning", title="הלוח של עזריה: שורה שהייתה ירוקה כבר לא ירוקה",
                   body=" · ".join(f"{r['he']} ({shown(r['value']) or SAID[r['state']]})" for r in down)[:600],
                   title_en="Azaria's board: a row that was green is not any more",
                   body_en=", ".join(r["id"] for r in down)[:600])
    else:
        doc.update(level="info", title="הלוח של עזריה: אין עוד שורה שירדה", body="",
                   title_en="Azaria's board: no row is down any more", body_en="", meta={"state": "resolved"})
    post = ("import sys, urllib.request; urllib.request.urlopen(urllib.request.Request("
            "'http://127.0.0.1:8977/api/notifications', data=sys.stdin.buffer.read(), method='POST', "
            "headers={'content-type': 'application/json; charset=utf-8'}), timeout=15)")
    try:
        out(["docker", "exec", "-i", container("notifications"), "python3", "-c", post], timeout=TELL_S,
            stdin=json.dumps(doc, ensure_ascii=False))
    except Unmeasured as e:
        print(f"board: the notice board did not take the notice ({e})", file=sys.stderr)
        return False
    return True


def shown(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "כן" if value else "לא"
    if isinstance(value, float):
        return f"{value:,.3f}".rstrip("0").rstrip(".")
    return f"{value:,}" if isinstance(value, int) else str(value)


def text(doc: dict, got: list, only: int | None = None, off: bool = False) -> str:
    count = collections.Counter(r["state"] for r in got)
    lines = [f"הלוח של עזריה · {now().astimezone():%d.%m.%Y %H:%M} · ירוקות {count[GREEN]} מתוך {len(got)} · "
             f"אדומות {count[RED]} · אין מדידה {count[NONE]}" + (f" · {QA_OFF}, ובדיקה שלא רצה מעל יממה לא נמדדת" if off else "")]
    for n, name in doc["aspects"].items():
        rows = [r for r in got if r["aspect"] == n]
        if only not in (None, n) or not rows:
            continue
        green = [r for r in rows if r["state"] == GREEN]
        done = all(r.get("days_green", 0) >= WEEK for r in rows)        # a row not green now has no green days
        lines += ["", f"{n}. {name}: {len(green)} מתוך {len(rows)} ירוקות" + (" · הושלמה" if done else "")]
        for r in rows:
            said = [SAID[r["state"]], r["he"]]
            if r["value"] is not None:
                aim = shown(r["target"]["is"]) if "is" in r["target"] else "עד " + shown(r["target"]["max"])
                said.append(f"{shown(r['value'])} (היעד: {aim})")
            lines.append("  " + " · ".join(said + ([r["note"]] if r["note"] else [])))
    return "\n".join(lines)


def show_models(doc: dict, as_json: bool) -> int:
    """`--models`: the table alone, read now, off its own source."""
    row = next((r for r in doc["rows"] if (r.get("probe") or {}).get("kind") == "models"), None)
    memo: dict = {CARRIED: carry()}
    note = ""
    try:
        note = models(row["probe"], memo)[1] if row else "אין בלוח שורה של מודלים"
    except Unmeasured as e:
        note = str(e)
    if TABLE not in memo:
        print(f"board: {note}", file=sys.stderr)
        return 1
    print(json.dumps(memo[TABLE], ensure_ascii=False, indent=1) if as_json else f"{model_table.text(memo[TABLE])}\n{note}")
    return 0


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dgo azaria board", description="The board of Azaria as a product: every row "
                                 "read from its source, now. A row nothing measures is never green.")
    ap.add_argument("--aspect", type=int, help="one aspect, by its number")
    ap.add_argument("--json", action="store_true", help="the rows as JSON")
    ap.add_argument("--record", action="store_true", help="keep the reading, and notify the rows that stopped being green")
    ap.add_argument("--models", action="store_true", help="how each model does in the group, this week beside the one before")
    a = ap.parse_args(argv)
    doc = load()
    if a.models:
        return show_models(doc, a.json)
    if a.aspect is not None and a.aspect not in doc["aspects"]:
        ap.error(f"no aspect {a.aspect}: the board has {min(doc['aspects'])} to {max(doc['aspects'])}")
    memo: dict = {CARRIED: carry()}
    office()                    # loaded once, before every row asks for it at the same moment
    got = read(doc["rows"], memo=memo)
    readings = kept()
    if a.record:
        record(got, readings)
        keep_logs(memo[CARRIED])
        ask_qa(doc["rows"], memo)
    before = green_before(readings, now().astimezone().date())
    for r in got:
        r["days_green"] = 1 + before[r["id"]] if r["state"] == GREEN else 0
    if a.json:
        print(json.dumps({"at": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "aspects": doc["aspects"],
                          "rows": [r for r in got if a.aspect in (None, r["aspect"])]}, ensure_ascii=False, indent=1))
    else:
        print(text(doc, got, a.aspect, qa_off(memo)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
