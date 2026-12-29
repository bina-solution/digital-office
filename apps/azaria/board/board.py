#!/usr/bin/env python3
"""board.py — the board of Azaria as a product: every row read from its source, now (DGO-4430).

The rows are declared in rows.yaml beside this file: what must be true, its target, and how its number is read. This
reads them and says, aspect by aspect, which are green. A row nothing measures is «אין מדידה» and is never green: an
aspect is closed by its rows, not by its work items (the proposal of DGO-4339).

    ./dgo azaria board                 # the board, by aspect
    ./dgo azaria board --aspect 4      # one aspect
    ./dgo azaria board --json          # for a program
    ./dgo azaria board --record        # …and keep the reading; the rows that were green and are not any more are
                                       #   ONE notice on the DGO's notice board, ended when they are green again

It runs no test and changes nothing of the product: it reads git and the checkout's files, Plane's counts, the logs
and the JSON answers of this DGO's own containers, and what `./dgo qa list` and `./dgo azaria-group` say (`qa list`
refreshes QA's own report file as it answers). A check that never ran is red, and running it is `./dgo qa run`.
Python's standard library and PyYAML.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import fnmatch
import functools
import importlib.util
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

import yaml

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


class Unmeasured(Exception):
    """A number that could not be read here. Its row is «אין מדידה», with this reason, and never green."""


@functools.cache
def office():
    """The DGO's own readers of its engine and of Plane (scripts/progress.py: deployment, engine, psql): one
    definition of each, read where it is."""
    spec = importlib.util.spec_from_file_location("dgo_progress", ROOT / "scripts" / "progress.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def out(cmd: list, timeout: int = 180, stdin: str | None = None, both: bool = False) -> str:
    """What a read-only command printed (with `both`, its two streams as one), or Unmeasured with what it said."""
    name = Path(cmd[0]).name
    try:
        r = subprocess.run(cmd, cwd=ROOT, input=stdin, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                           errors="replace", stderr=subprocess.STDOUT if both else subprocess.PIPE, timeout=timeout,
                           env=office().engine())
    except OSError as e:
        raise Unmeasured(f"אי אפשר להריץ כאן את {name}") from e
    except subprocess.TimeoutExpired as e:
        raise Unmeasured(f"{name} לא ענה בתוך {timeout} שניות") from e
    if r.returncode != 0:
        said = [x.strip() for x in (r.stderr or r.stdout or "").splitlines() if x.strip()]
        raise Unmeasured((said[-1] if said else f"{name} יצא {r.returncode}")[:160])
    return r.stdout


def said_json(cmd: list, timeout: int = 180):
    """The JSON a command of this DGO prints."""
    try:
        return json.loads(out(cmd, timeout))
    except ValueError as e:
        raise Unmeasured(f"{' '.join(Path(x).name for x in cmd[:3])} לא ענה ב־JSON") from e


def once(memo: dict, key, read):
    """One read per reading of the board, also when it failed: a verb that hangs costs its wait once, not per row."""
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
    try:
        return (ROOT / path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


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
    other DGO, and a mounted container may already be running it."""
    said = out(["git", "status", "--porcelain", "-z", "--untracked-files=all", "--", *p["paths"]]).split("\0")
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
    rows = office().psql(q)
    if not rows:
        raise Unmeasured("Plane לא ענה")
    return int(rows[0][0]), ""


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


STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")      # how `docker logs -t` opens each line, in UTC


def logs(p: dict, memo: dict):
    """Lines of a container's log in the last hours: how many, or the median of the number in them. The log is read as
    docker holds it, each line with its time and its two streams in one order, and its first line says what it covers:
    docker cuts an old log by its size and a container made again starts a new one, so a log younger than its window
    proves nothing by being empty. A pattern meets the lines as the container wrote them, without docker's time."""
    name = container(p["container"])
    held = once(memo, ("logs", name), lambda: sorted(
        line.partition(" ")[::2] for line in out(["docker", "logs", "-t", name], both=True).split("\n") if STAMP.match(line)))
    if not held:
        raise Unmeasured("היומן ריק")
    hours = int((now() - when(held[0][0])).total_seconds() // 3600)
    short = f"היומן מכסה רק {counted(hours, 'שעה אחת', 'שעות')} מתוך {p['since']}" if hours < p["since"] else ""
    since = f"{now() - dt.timedelta(hours=p['since']):%Y-%m-%dT%H:%M:%S}"
    found = re.findall(p["pattern"], "\n".join(said for stamp, said in held if stamp[:19] >= since), re.M)
    if p["stat"] == "count":
        if short and not found:
            raise Unmeasured(short)
        return len(found), short
    if not found:
        raise Unmeasured(short or "אין שורות כאלה ביומן בחלון הזה")
    return (statistics.median(float(x) for x in found),
            " · ".join(x for x in (counted(len(found), "מדידה אחת", "מדידות"), short) if x))


def qa_checks(memo: dict) -> dict:
    """Every check of this DGO by its id, with its app and its last result, as `./dgo qa list` says them."""
    def read():
        doc = said_json([DGO, "qa", "list", "--json"])
        try:
            return {c["id"]: dict(c, app=a["id"]) for a in doc["data"]["apps"] for c in a["checks"]}
        except (KeyError, TypeError) as e:
            raise Unmeasured("dgo qa list ענה בצורה שהלוח לא מכיר") from e
    return once(memo, "qa", read)


QA_SAYS = {"ok": "עברו", "bad": "נכשלו", "new": "לא רצו אף פעם", "none": "לא ניתן להריץ כאן", "due": "צריכות ריצה חוזרת",
           "unknown": "לא קיימות ב־qa"}


def qa(p: dict, memo: dict):
    """How many checks do not hold: failed, never ran, could not run, unknown to qa, or due again since their files
    changed. With no check at all, nothing holds the row."""
    known = qa_checks(memo)
    checks = ([c for c in known.values() if c["app"] in p["apps"]] if "apps" in p
              else [known.get(c) or {"v": "unknown"} for c in p["checks"]])
    if not checks:
        raise Unmeasured("אין ל־qa בדיקות כאלה")
    seen = collections.Counter("due" if c.get("v") == "ok" and (c.get("due") or c.get("old")) else c.get("v")
                               for c in checks)
    return len(checks) - seen["ok"], " · ".join(f"{QA_SAYS.get(k, k)} {n}" for k, n in seen.most_common())


def unrun(p: dict, memo: dict):
    known = {c.get("file") for c in qa_checks(memo).values()}
    lost = [f for f in tracked(p["paths"], [])
            if f not in known and any(fnmatch.fnmatch(Path(f).name, n) for n in p["names"])]
    folders = collections.Counter(str(Path(f).parent) for f in lost)
    return len(lost), " · ".join(f"{d}: {n}" for d, n in folders.most_common(3))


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


PROBES = {f.__name__: f for f in (ahead, grep, longest, uncommitted, plane, fetch, context, steer, logs, qa, unrun,
                                  desk, access)}
LATE = "unmeasured"     # the one row that counts the others, so it is read after them
STATS = {"max": max, "median": statistics.median}
# what the declaration of each kind must say, and the words it may say it in, checked before anything is read
NEEDS = {"ahead": ("base",), "grep": ("pattern", "paths"), "longest": ("paths",), "uncommitted": ("paths",),
         "plane": ("project",), "fetch": ("container", "url", "pick"), "context": ("container", "url", "stat", "days"),
         "steer": ("doors",), "logs": ("container", "since", "pattern", "stat"), "qa": (), "unrun": ("paths", "names"),
         "desk": ("what",), "access": (), LATE: ()}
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
            if probe["kind"] == "qa" and not (probe.get("apps") or probe.get("checks")):
                lacks.append("apps or checks")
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


def read(rows: list, probes: dict = PROBES) -> list:
    """Every row with its number, read now. A probe that breaks is its own row unmeasured, never the board."""
    memo, got = {}, []
    for row in rows:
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
        got.append((probe.get("kind"), one))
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
        out(["docker", "exec", "-i", container("notifications"), "python3", "-c", post], timeout=30,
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


def text(doc: dict, got: list, only: int | None = None) -> str:
    count = collections.Counter(r["state"] for r in got)
    lines = [f"הלוח של עזריה · {now().astimezone():%d.%m.%Y %H:%M} · ירוקות {count[GREEN]} מתוך {len(got)} · "
             f"אדומות {count[RED]} · אין מדידה {count[NONE]}"]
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


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dgo azaria board", description="The board of Azaria as a product: every row "
                                 "read from its source, now. A row nothing measures is never green.")
    ap.add_argument("--aspect", type=int, help="one aspect, by its number")
    ap.add_argument("--json", action="store_true", help="the rows as JSON")
    ap.add_argument("--record", action="store_true", help="keep the reading, and notify the rows that stopped being green")
    a = ap.parse_args(argv)
    doc = load()
    if a.aspect is not None and a.aspect not in doc["aspects"]:
        ap.error(f"no aspect {a.aspect}: the board has {min(doc['aspects'])} to {max(doc['aspects'])}")
    got = read(doc["rows"])
    readings = kept()
    if a.record:
        record(got, readings)
    before = green_before(readings, now().astimezone().date())
    for r in got:
        r["days_green"] = 1 + before[r["id"]] if r["state"] == GREEN else 0
    if a.json:
        print(json.dumps({"at": now().strftime("%Y-%m-%dT%H:%M:%SZ"), "aspects": doc["aspects"],
                          "rows": [r for r in got if a.aspect in (None, r["aspect"])]}, ensure_ascii=False, indent=1))
    else:
        print(text(doc, got, a.aspect))
    return 0


if __name__ == "__main__":
    sys.exit(main())
