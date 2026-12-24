#!/usr/bin/env python3
"""progress.py — the office measures its own progress every hour, and says what the next hour must do better (DGO-3113).

The owner, 2026-12-09 ~18:00 (DGO-3111): «every hour, check the last hour, make sure it got the most progress it could
that hour, and it doesn't like fade over time … It keeps improving … I don't want to need to make all these sessions and
tell you to watch him … It needs to be solved at product level … the progress that built-in should be measurable». Until
then one Claude session measured another from its own scratchpad; this is that audit, in the office, run every hour by
the host's timer (`install`) with no session at all.

    python3 scripts/progress.py                  # the last hour, one line
    python3 scripts/progress.py --hours 3 --json # any window, as JSON
    python3 scripts/progress.py --record         # …and keep it: a line in the history, in the run's log, and ONE
                                                 #   correction in the run's queue when a target was missed
    python3 scripts/progress.py --table          # the run's hours (else the last day's) as one table, for a report
    python3 scripts/progress.py --closes         # what `--record` would close by its commit, written nowhere
    python3 scripts/progress.py install          # the hourly timer (systemd, as the checkout's owner)

DONE IS CLOSED (DGO-3116: «unclosed tickets that were already completed … it should really work from there already
automatically»). A commit that finishes an item says so in its own message — a `Closes: DGO-12 DGO-13` line and a
`Proof:` paragraph (what was seen working) — and `--record` closes those items once the commit is on this office's
branch, with a comment carrying the commit and its proof. Only an item still open, and moved by nobody since the
commit: a person's later move is a decision a trailer does not overrule. Naming an item in a subject never closes it
(most commits are a step of one). And every hour names the «started» items whose newest commit here is NEWER than
their last word in Plane — the likeliest done-and-not-closed (the run's sweep found 11 in its first 40) — as the
target `unclosed`.

An hour is judged by counts, never by words:
  closed   — the project's items closed in it, and how many carry a comment written in it (the close's proof);
             of those born from his words («msg NNNN», his quoted words), how many show it WORKING — a number
             measured, an address, a picture — and not only a commit (seen_live);
  folded   — items cancelled in it (a duplicate folded into the item that holds it is progress too);
  opened   — items created in it; started — items still «started» now, against the hour before;
  commits  — commits on any branch in it, and how many name an item other than the run's own (its `parent` file);
  cells    — during a run (scripts/shabbat.py): the cells that ended in it, and how many were WORKED (check_cell).
Targets (DGO_PROGRESS_CLOSED, DGO_PROGRESS_SHARE): ≥ 10 closed; every close with its proof; opened ≤ a third of the
closed; «started» falls; no «started» item with a commit newer than its last word; ≥ 80 % of the ended cells worked;
≥ 80 % of the commits name their item; and no FADE — an hour
that closes fewer than 90 % of the hour before. The first target missed, in that order, is the ONE correction; the
next hour says whether it was applied. Plane is read for counts and item numbers only, never a secret.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("shabbat_clock", ROOT / "scripts" / "shabbat.py")
clock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(clock)
TZ = clock.TZ

PROJECT = re.sub(r"[^A-Z0-9]", "", os.environ.get("DGO_PROGRESS_PROJECT") or "DGO")
T_CLOSED = int(os.environ.get("DGO_PROGRESS_CLOSED") or 10)
T_SHARE = float(os.environ.get("DGO_PROGRESS_SHARE") or 0.8)
FADE = 0.9
HISTORY = ROOT / "context/private/daily/progress.jsonl"
ITEM = re.compile(r"\b(?:DGO|MEET)-\d+\b")
UNIT = "dgo-progress"
# «live» (his asks whose proof shows it working) is counted and shown, never judged: words cannot tell. At 18:27 on
# 12-09 it flagged five honest closes (a getChat check, «Examplen verified it», a rule, a research) and the one false close
# of the day passed it — DGO-3055 carried a phone shot of the WRONG «⋯» (he meant the group's, DGO-3115).
ORDER = ("closed", "proof", "opened", "started", "unclosed", "cells", "naming", "fade")
CLOSES_DIR = ROOT / "context/private/daily/progress-closes"   # the close comments' text (git-ignored, like HISTORY)
LOOKBACK_DAYS = 14                                            # how far back a commit names a «started» item
CLOSE_DAYS = 2                                                # how far back a `Closes:` trailer is still acted on


# ── what happened ─────────────────────────────────────────────────────────────────────────────────────────────
def deployment() -> str:
    try:
        for ln in open(ROOT / ".env", encoding="utf-8", errors="replace"):
            ln = re.sub(r"^\s*export\s+", "", ln)
            if ln.startswith("DEPLOYMENT_NAME="):
                return re.sub(r"\s+#.*$", "", ln.split("=", 1)[1]).strip().strip("'\"")
    except OSError:
        pass
    return "hp"


def socks() -> list:
    """The engine's sockets as scripts/lib.sh names them, the project's first and then the former one — read from its
    one definition, so the CLI rename (dgo-caller-lint, cli-108) changes them there and here at once. The reading is
    scripts/engine_sock.py's (one reader of lib.sh for Python); the order — the project's first — stays this one's."""
    here = str(ROOT / "scripts")   # this checkout's helper first — never another one's on the path (the second reader)
    if not sys.path or sys.path[0] != here:
        sys.path.insert(0, here)
    import engine_sock
    found = engine_sock.socks()
    return [found[k] for k in ("DGO_PROJECT_SOCK", "DGO_FORMER_SOCK") if k in found]


def engine() -> dict:
    """The environment docker is run with: this office's own engine socket when DOCKER_HOST names none (the first of
    lib.sh's sockets that exists)."""
    env = dict(os.environ)
    if not env.get("DOCKER_HOST"):
        for sock in socks():
            try:
                if stat.S_ISSOCK(os.stat(sock).st_mode):
                    env["DOCKER_HOST"] = "unix://" + sock
                    break
            except OSError:
                continue
    return env


def psql(q: str):
    """Rows from Plane's own database on this office, or None when it does not answer (or the query fails: ON_ERROR_STOP,
    so a schema this script does not know is a silence it says, never a zero)."""
    try:
        r = subprocess.run(["docker", "exec", "-i", f"plane-db-{deployment()}", "sh", "-c",
                            'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "\x1f" -R "\x1e"'],
                           input=q, capture_output=True, text=True, timeout=120, env=engine())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [ln.strip("\n").split("\x1f") for ln in r.stdout.split("\x1e") if ln.strip()]


def plane(since: dt.datetime, until: dt.datetime) -> dict:
    a, b = since.isoformat(), until.isoformat()

    def inw(col: str) -> str:
        return f"{col} >= '{a}' and {col} < '{b}'"

    group = lambda g: 's."group" = ' + "'" + g + "'"
    # Moved INTO its present state in the hour, by Plane's own record of state changes: `completed_at` is set again on
    # every save of a done item, so an edit of an old one would count as a close (the second reader, DGO-3113).
    moved = ("exists (select 1 from issue_activities a where a.issue_id = i.id and a.deleted_at is null and "
             "a.field = 'state' and a.new_identifier = i.state_id and " + inw("a.created_at") + ")")
    closed = group("completed") + " and " + moved
    proof = ("exists (select 1 from issue_comments c where c.issue_id = i.id and c.deleted_at is null and "
             + inw("c.created_at") + ")")
    count = lambda cond: "(select count(*) from i join states s on s.id = i.state_id where " + cond + ")"
    ids = lambda cond: ("(select coalesce(string_agg('" + PROJECT + "-' || i.sequence_id, ' ' order by i.sequence_id), '') "
                        "from i join states s on s.id = i.state_id where " + cond + ")")
    q = ("with i as (select i.* from issues i join projects p on p.id = i.project_id where p.identifier = '" + PROJECT
         + "' and i.deleted_at is null and p.deleted_at is null) select "
         + ", ".join([count(closed), count(closed + " and " + proof),
                      count(group("cancelled") + " and " + moved), count(inw("i.created_at")),
                      count(group("started")), ids(closed + " and not " + proof), ids(inw("i.created_at"))]) + ";")
    rows = psql(q)
    if not rows or len(rows[0]) < 7:
        return {"plane": False}
    c = rows[0]
    said = psql("with i as (select i.* from issues i join projects p on p.id = i.project_id where p.identifier = '"
                + PROJECT + "' and i.deleted_at is null) select '" + PROJECT + "-' || i.sequence_id, "
                "regexp_replace(i.name, '[\\x1e\\x1f]', ' ', 'g'), coalesce((select regexp_replace(left(c.comment_stripped, "
                "2000), '[\\x1e\\x1f]', ' ', 'g') from issue_comments c where c.issue_id = i.id and c.deleted_at is null "
                "order by c.created_at desc limit 1), '') from i join states s on s.id = i.state_id where " + closed + ";")
    return {"plane": True, "closed": int(c[0]), "proof": int(c[1]), "folded": int(c[2]), "opened": int(c[3]),
            "started": int(c[4]), "no_proof": c[5].split(), "opened_ids": c[6].split(),
            **seen_live([r for r in (said or []) if len(r) == 3])}


# What makes a close TRUE for something he said (the owner, 2026-12-09 ~18:00: «watch over how it closes stuff that were
# said in the group»): its proof shows it working — a message of the group, a number measured, an address answered, a
# picture. A commit in the branch alone proves the code, not his ask (DGO-3055 was closed on one at 17:34 and he saw the
# same three dots at 18:00).
SAID = re.compile(r"\bmsgs? ?\d{3,5}\b|«[^»]{6,}»")
LIVE = re.compile(r"https?://\S+|\b\d+(?:[.,]\d+)? ?(?:ms|s|sec|MB|GB|KB|%|px)\b|\b(?:HTTP|answers|returns|→) ?[1-5]\d\d\b"
                  r"|screenshot|צילום|\.png\b|\bcurl\b", re.I)            # the word «measured» alone is no number


def seen_live(closes: list) -> dict:
    """Of the hour's closes born from his words (a «msg NNNN» or his quoted words in the title), those whose proof
    shows it working, and those whose proof is code alone."""
    his = [(ref, proof) for ref, title, proof in closes if SAID.search(title)]
    code_only = [ref for ref, proof in his if not LIVE.search(proof)]
    return {"his_closed": len(his), "his_live": len(his) - len(code_only), "code_only": code_only}


def commits(since: dt.datetime, until: dt.datetime, parents: set) -> dict:
    try:                                         # root reads the owner's checkout too (safe.directory), merges and the
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "--no-optional-locks", "log",   # stash
                            "--no-merges", "--exclude=refs/stash", "--all", f"--since={since.isoformat()}",  # are no work
                            f"--until={until.isoformat()}", "--format=%H%x1f%s"], capture_output=True, text=True,
                           timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return {"git": False, "commits": 0, "naming": 0}
    if r.returncode != 0:
        return {"git": False, "commits": 0, "naming": 0}
    seen, named, total = set(), 0, 0
    for ln in r.stdout.splitlines():
        h, _, subject = ln.partition("\x1f")
        if not h or h in seen:
            continue
        seen.add(h)
        total += 1
        if set(ITEM.findall(subject)) - parents:
            named += 1
    return {"git": True, "commits": total, "naming": named}


def run_of(now: dt.datetime):
    """(the run's folder, its cells) while a run is on or its report is due, else (None, [])."""
    job, start, end, weights = clock.duty(now)
    if job not in ("shabbat", "report"):
        return None, []
    notes = ROOT / clock.notes(start)
    return notes, [s for p in clock.phases(start, end, weights) for s in clock.slices(p)]


def cells(notes, all_cells: list, since: dt.datetime, until: dt.datetime) -> dict:
    ended = [s for s in all_cells if since < dt.datetime.fromisoformat(s["ends"]) <= until]
    worked, short = 0, []
    for s in ended:
        try:                                     # a cell a container wrote as root, 600, is said, not a crash
            text = (notes / s["file"]).read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            text = ""
        except OSError:
            short.append(f"{s['n']} unreadable")
            continue
        got = clock.check_cell(text, dt.datetime.fromisoformat(s["starts"]), dt.datetime.fromisoformat(s["ends"]))
        if got["worked"]:
            worked += 1
        else:
            short.append(f"{s['n']} {got['cover_pct']}%")
    return {"cells_ended": len(ended), "cells_worked": worked, "cells_short": short}


def parents_of(notes) -> set:
    """The run's own items, which a commit names besides the one it finishes: its folder's `parent` file."""
    try:
        return set(ITEM.findall((notes / "parent").read_text(encoding="utf-8")))
    except (OSError, TypeError):
        return set()


# ── done, and not closed (DGO-3116) ───────────────────────────────────────────────────────────────────────────
CLOSES = re.compile(r"^closes:(.*)$", re.I | re.M)
# the git trailers a proof ends at — only known keys: «HTTP: 200» or «After: 0.7 s» is evidence, not a trailer
TRAILER = re.compile(r"^(?:closes|co-authored-by|signed-off-by|reviewed-by|acked-by|tested-by|reported-by|"
                     r"helped-by|refs|fixes|see-also):\s", re.I)
CLOSE_BUDGET_S, CLOSE_CALL_S = 150, 60                  # the unit has 5 minutes; the measure is kept before any close
OUTBOX = ROOT / ".state" / "outbox" / "project-pln"     # apps/project-pln/outbox.py: pending/<seq>/entry.json


def trailer(body: str) -> tuple:
    """(this project's items a commit message closes, its proof) — ([], "") unless it has both. The items are the run
    of refs that opens the `Closes:` line, to the first other word: «Closes: DGO-3116 (split from DGO-3113)» closes
    DGO-3116 only. The proof is the text after `Proof:` to the end of its paragraph or the first trailer line; an empty
    one is no proof (the second reader)."""
    body = (body or "").replace("\r\n", "\n")
    lead = re.compile(r"\s*((?:" + PROJECT + r"-\d+[\s,.]*)+)", re.I)
    refs = sorted({r.upper() for line in CLOSES.findall(body) for m in [lead.match(line)] if m
                   for r in re.findall(PROJECT + r"-\d+", m.group(1), re.I)})
    proof, taking = [], False
    for row in body.split("\n"):
        if not taking and re.match(r"proof:", row, re.I):
            taking, row = True, row.split(":", 1)[1]
        elif taking and (not row.strip() or TRAILER.match(row)):
            break
        if taking:
            proof.append(row.strip())
    text = "\n".join(proof).strip()
    return (refs, text) if refs and text else ([], "")


def head_log(days: float, fmt: str):
    """[fields] of each commit that ARRIVED on this office's own branch (HEAD — what runs here) in the last `days`,
    newest first; None when git does not answer.

    Arrived, not dated: a commit made on another office reaches this branch only when this office takes the line, by
    a merge and often days later, and a window on the commit's own date never sees it — the Dell's `Closes:` of 12-19
    and 12-20 still wait for the HP's take, already past their two days (2026-12-23). So the window starts at the
    newest first-parent commit older than `days` (this branch's own history: its commits and its takes); with none,
    the whole branch."""
    git = ["git", "-c", "safe.directory=*", "-C", str(ROOT), "--no-optional-locks"]
    try:
        b = subprocess.run(git + ["rev-list", "--first-parent", "-1", f"--before={days} days ago", "HEAD"],
                           capture_output=True, text=True, timeout=60)
        if b.returncode != 0:
            return None
        base = b.stdout.strip()
        r = subprocess.run(git + ["log", "--no-merges", f"--format={fmt}%x1e", f"{base}..HEAD" if base else "HEAD"],
                           capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [rec.strip("\n").split("\x1f") for rec in r.stdout.split("\x1e") if rec.strip()]


def utc(text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(text + "+00:00")


def started_words():
    """{item: its last word — the newest of its creation, any activity and any comment, UTC} of the «started» items;
    None when Plane does not answer."""
    last = lambda t: ("coalesce((select max(x.created_at) from " + t + " x where x.issue_id = i.id and "
                      "x.deleted_at is null), i.created_at)")
    rows = psql("select '" + PROJECT + "-' || i.sequence_id, to_char(greatest(i.created_at, " + last("issue_activities")
                + ", " + last("issue_comments") + ") at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS') from issues i "
                "join projects p on p.id = i.project_id join states s on s.id = i.state_id where p.identifier = '"
                + PROJECT + "' and i.deleted_at is null and p.deleted_at is null and s.\"group\" = 'started';")
    return None if rows is None else {r[0]: utc(r[1]) for r in rows if len(r) == 2}


def likely_done(words: dict, rows: list, parents: set) -> list:
    """The «started» items whose newest commit on this branch is newer than their last word in Plane, the oldest first:
    work landed and nobody said so on the item. `rows` = [committed ISO, sha, subject]."""
    newest = {}
    for at, _sha, subject in rows:
        t = dt.datetime.fromisoformat(at)
        for ref in set(ITEM.findall(subject)) - parents:
            if ref in words and (ref not in newest or t > newest[ref]):
                newest[ref] = t
    return [r for r in sorted(newest, key=lambda r: newest[r]) if newest[r] > words[r]]


def unclosed(parents: set) -> dict:
    words, rows = started_words(), head_log(LOOKBACK_DAYS, "%cI%x1f%h%x1f%s")
    if words is None or rows is None:
        return {}
    return {"likely": likely_done(words, [r for r in rows if len(r) == 3], parents)}


def states_of(refs: list):
    """{item: (its state's group, when it last CHANGED — its last state move or, with none, its creation — UTC)};
    None when Plane does not answer. Creation counts: Plane records no state activity for it, and an item made after
    the commit (a typo'd number, a msg id read as an item) is not the commit's to close (the second reader)."""
    nums = ",".join(r.split("-", 1)[1] for r in refs if r.startswith(PROJECT + "-"))
    if not nums:
        return {}
    rows = psql("select '" + PROJECT + "-' || i.sequence_id, s.\"group\", to_char(greatest(i.created_at, coalesce(("
                "select max(a.created_at) from issue_activities a where a.issue_id = i.id and a.deleted_at is null and "
                "a.field = 'state'), i.created_at)) at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS') from issues i join "
                "projects p on p.id = i.project_id join states s on s.id = i.state_id where p.identifier = '" + PROJECT
                + "' and i.deleted_at is null and p.deleted_at is null and i.sequence_id in (" + nums + ");")
    return None if rows is None else {r[0]: (r[1], utc(r[2])) for r in rows if len(r) == 3 and r[2]}


def to_close(commits: list, states: dict) -> list:
    """[(item, sha, subject, proof)] to close: a `Closes:` trailer with its proof, the item still open, and neither made
    nor moved after the commit. `commits` = [sha, committed ISO, subject, body], newest first — the newest closing
    commit speaks for its item."""
    out, seen = [], set()
    for sha, at, subject, body in commits:
        refs, proof = trailer(body)
        for ref in refs:
            if ref in seen or ref not in states:
                continue
            seen.add(ref)
            group, changed = states[ref]
            if group in ("completed", "cancelled") or changed > dt.datetime.fromisoformat(at):
                continue
            out.append((ref, sha, subject, proof))
    return out


#: An app's completion proof must show the TILE IN THE CONSOLE THE OWNER OPENS — a link to the console's module
#: route (`#/m/<id>`) or a screenshot (DGO-3522, msg 5095): the app's health, its API and a direct `/a/<alias>/`
#: URL are necessary but not a proof by themselves.
TILE_PROOF = re.compile(r"#/m/|screenshot|צילום|\.png\b", re.I)


def _added_apps(sha: str) -> set:
    """The app ids whose app.json this commit ADDED (a new app, not a change to an existing one)."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "--no-optional-locks", "show", "--name-status", "--format=", sha],
                           capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return set()
    apps = set()
    for row in (r.stdout or "").splitlines():
        parts = row.split("\t")
        if len(parts) >= 2 and parts[0][:1] == "A":
            m = re.match(r"^apps/([^/]+)/app\.json$", parts[1])
            if m:
                apps.add(m.group(1))
    return apps


def needs_tile_proof(sha: str, proof: str) -> bool:
    """True when the commit adds an app and its `Proof:` names no owner-console tile (DGO-3522)."""
    return bool(_added_apps(sha)) and not TILE_PROOF.search(proof or "")


def dgo_language() -> str:
    """The DGO's language as the compiler declared it (.generated/registry/locale.json `active`, the file the console,
    forward-auth and the relay read); Hebrew when there is none, as relay/language.py."""
    try:
        active = json.loads((ROOT / ".generated" / "registry" / "locale.json").read_text(encoding="utf-8")).get("active")
    except (OSError, ValueError, AttributeError):
        active = None
    return active if active in ("he", "en") else "he"


def close_text(ref: str, sha: str, subject: str, proof: str, lang: str | None = None) -> str:
    """The comment that closes an item, in the DGO's language (the owner, msg 4834, DGO-3486: what the DGO keeps is in
    its language). The commit's own subject and Proof are English by the repo's rule, so they are quoted, «…»."""
    # tasks.py wraps a comment in <p> unescaped: an angle bracket of the subject or proof would be read as a tag
    safe = lambda s: s.replace("<", "‹").replace(">", "›")
    if (lang or dgo_language()) == "en":
        return (f"Closed by its commit {sha[:9]}, on this office's branch ({deployment()}): «{safe(subject)}»\n\n"
                f"Proof: {safe(proof)}\n\n— scripts/progress.py (DGO-3116): a commit with `Closes: {ref}` and a "
                f"`Proof:` paragraph closes its item once it is on the office's branch.\n")
    return (f"נסגר בקומיט שלו, {sha[:9]}, על הענף של הלשכה ({deployment()}): «{safe(subject)}»\n\n"
            f"ההוכחה, מתוך הקומיט: «{safe(proof)}»\n\n— scripts/progress.py (DGO-3116): קומיט עם `Closes: {ref}` "
            f"ופסקת `Proof:` סוגר את הפריט שלו ברגע שהוא על הענף של הלשכה.\n")


def queued(ref: str) -> bool:
    """A `tasks done <ref>` still waiting in the office's Plane outbox (pending/ or being built)."""
    for d in ("pending", "building"):
        for f in (OUTBOX / d).glob("*/entry.json"):
            try:
                t = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if '"done"' in t and f'"{ref}"' in t:
                return True
    return False


def closes(write: bool) -> dict:
    """The items this office's commits close (DGO-3116), written to Plane only with `write` (the hourly `--record`).
    A close is tried once per (item, commit) — its comment file is the mark — for as long as it WAITS in the outbox:
    `tasks done` answers 0 also when it only queued the close, and the item reads open until the outbox sends it, so a
    second try would close it twice. A mark whose item is still open and whose close no longer waits there (refused, or
    cut by a timeout while the outbox sent older entries first) is tried again (the second reader). All the closes share
    a budget of CLOSE_BUDGET_S, so a slow outbox never eats the unit's five minutes."""
    rows = head_log(CLOSE_DAYS, "%H%x1f%cI%x1f%s%x1f%B")
    if rows is None:
        return {}
    rows = [r for r in rows if len(r) == 4]
    named = sorted({ref for r in rows for ref in trailer(r[3])[0]})
    states = states_of(named) if named else {}
    if states is None:
        return {}
    todo, done, tried, failed = to_close(rows, states), [], [], []
    no_tile = []
    kept = []
    for t in todo:                              # DGO-3522: a new app closes only on its console-tile proof
        if needs_tile_proof(t[1], t[3]):
            no_tile.append(t[0])
            continue
        kept.append(t)
    todo = kept
    start = dt.datetime.now().timestamp()
    for ref, sha, subject, proof in todo:
        path = CLOSES_DIR / f"{ref}-{sha[:9]}.md"
        if path.exists() and queued(ref):
            tried.append(ref)
            continue
        if not write:
            continue
        left = CLOSE_BUDGET_S - (dt.datetime.now().timestamp() - start)
        if left < 10:
            failed.append(f"{ref} (no time left this hour)")
            continue
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            own_like_checkout(path.parent)
            path.write_text(close_text(ref, sha, subject, proof), encoding="utf-8")
            own_like_checkout(path)
            r = subprocess.run([str(ROOT / "dgo"), "project-pln", "tasks", "done", ref, "--comment", f"@{path}"],
                               cwd=str(ROOT), capture_output=True, text=True, errors="replace",
                               timeout=min(CLOSE_CALL_S, left))
            if r.returncode == 0:
                done.append(ref)
                continue
            why = ((r.stderr or r.stdout or "").strip().splitlines() or [f"rc {r.returncode}"])[-1][:120]
        except subprocess.TimeoutExpired:
            why = "no answer in time"                 # it may be in the outbox: the next hour reads it there (queued)
            failed.append(f"{ref} ({why})")
            continue
        except OSError as e:
            why = str(e)[:120]
        failed.append(f"{ref} ({why})")
        try:
            path.unlink()                             # refused: tried again next hour
        except OSError:
            pass
    return {"to_close": [t[0] for t in todo], "closed_by_commit": done, "close_tried": tried, "close_failed": failed,
            "no_tile_proof": no_tile}


# ── the judgement ─────────────────────────────────────────────────────────────────────────────────────────────
def history(path: Path = HISTORY) -> list:
    try:
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except (OSError, ValueError):
        return []


def adjacent(prev, m: dict):
    """The hour before, only when it IS the one before: it ended within 10 minutes of where this one starts and was as
    long. A skipped tick, a sleeping host or a manual `--hours 3` is compared with nothing (the second reader)."""
    try:
        gap = abs((dt.datetime.fromisoformat(prev["at"]) - dt.datetime.fromisoformat(m["since"])).total_seconds())
        return prev if gap <= 600 and float(prev.get("hours", 0)) == float(m["hours"]) else None
    except (TypeError, KeyError, ValueError):
        return None


def judge(m: dict, prev, best: int) -> dict:
    """The targets missed, in ORDER, the ONE correction for the next hour, and the targets this hour could CHECK at all
    — the last correction is «applied» only when its target was checked and met. `prev` is adjacent() or None."""
    checked = []
    if m.get("plane"):
        checked += ["closed", "proof", "opened"]
        if prev and prev.get("plane"):
            checked += ["started", "fade"]
    if "likely" in m:
        checked.append("unclosed")
    if m.get("cells_ended"):
        checked.append("cells")
    if m.get("git") and m.get("commits"):
        checked.append("naming")
    rules = {"closed": lambda: m["closed"] < T_CLOSED,
             "proof": lambda: m["closed"] > m["proof"],
             "opened": lambda: m["opened"] * 3 > m["closed"],
             "started": lambda: m["started"] >= prev["started"],
             "unclosed": lambda: bool(m["likely"]),
             "cells": lambda: m["cells_worked"] < T_SHARE * m["cells_ended"],
             "naming": lambda: m["naming"] < T_SHARE * m["commits"],
             "fade": lambda: m["closed"] < FADE * prev["closed"]}
    missed = [k for k in ORDER if k in checked and rules[k]()]
    return {"missed": missed, "checked": checked, "correction": missed[0] if missed else "", "best": best}


def correction(key: str, m: dict, prev) -> str:
    p = prev or {}
    return {
        "closed": f"closes {m.get('closed')} < {T_CLOSED}: the next hour closes before it opens — the oldest «started» "
                  f"items of the hour's subject first, each with its proof, ≥ {T_CLOSED}",
        "proof": f"{m.get('closed', 0) - m.get('proof', 0)} closed with no comment in the hour "
                 f"({' '.join(m.get('no_proof', [])[:5])}): each close carries its commit or its measurement — add them now",
        "opened": f"opened {m.get('opened')} > closed {m.get('closed')}/3 ({' '.join(m.get('opened_ids', [])[:5])}): a new ask is "
                  f"folded into the item that already holds it; open only what no item holds",
        "started": f"«started» did not fall ({p.get('started')} → {m.get('started')}): an item is «started» only while a lane "
                   f"works it — return the rest to the backlog with one line why, or close it",
        "unclosed": f"{len(m.get('likely', []))} «started» items have a commit newer than their last word "
                    f"({' '.join(m.get('likely', [])[:8])}): close each with its live proof, or one comment saying what "
                    f"is missing — and a commit that finishes an item says `Closes: DGO-N` with a `Proof:` paragraph",
        "cells": f"cells worked {m.get('cells_worked')}/{m.get('cells_ended')} ({', '.join(m.get('cells_short', [])[:4])}): stamp "
                 f"a cell from its first minute to its last; an answered cell spends the rest of its window closing items "
                 f"of its subject",
        "naming": f"commits naming their item {m.get('naming')}/{m.get('commits')}: every commit's subject names the item it "
                  f"works on, e.g. «(DGO-1340, DGO-3095)», and the one that finishes it says `Closes: DGO-1340`",
        "fade": f"closes fell {p.get('closed')} → {m.get('closed')}: write in the log why, and do again what the best hour "
                f"({m.get('best')} closed) did",
    }.get(key, "")


def trim_failed(path: Path = None) -> str:
    """The host's last disk trim, when it failed: platform-disk-trim.ps1 writes data/power/fstrim.json and nothing else
    read it, so a trim failing every hour while C: sat at 97 % was said nowhere (DGO-1393, 2026-12-14). Where the guest
    trims itself (scripts/wsl/guest-trim.sh, DGO-3991: data/power/guest-trim.json, a day old at most) its word is the
    one that counts: Windows' own try fails whenever wsl.exe cannot get in, and nothing is lost by it."""
    path = path or ROOT / "data" / "power" / "fstrim.json"
    try:
        own = json.loads(path.with_name("guest-trim.json").read_text(encoding="utf-8"))
        if -300 < dt.datetime.now().timestamp() - int(own.get("at") or 0) < 90000:       # a time ahead of the clock is no time
            if own.get("exit") in (0, None):
                return ""
            return (f"the guest's own disk trim FAILED at {dt.datetime.fromtimestamp(int(own['at'])).strftime('%m-%d %H:%M')} "
                    f"(exit {own.get('exit')}: {' '.join(str(own.get('output') or '').split())[:80]})")
    except (OSError, ValueError, OverflowError, TypeError, AttributeError):
        pass
    try:
        t = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(t, dict) or t.get("running") or t.get("exit") in (0, None):
            return ""
        at = dt.datetime.fromtimestamp(int(t.get("last_started") or 0)).strftime("%m-%d %H:%M")
    except (OSError, ValueError, OverflowError, TypeError):
        return ""
    return f"the disk trim FAILED at {at} (exit {t.get('exit')}: {' '.join(str(t.get('output') or '').split())[:80]})"


def groups_down(read=None) -> str:
    """The herd's groups that are not ok, by each group's own grade (`dgo computers herd --json`, DGO-2514): the
    HP's own group sat «down» for two hours on 12-14 while three of the owner's messages went nowhere, and the round
    that would have said so ran only when someone typed it. `read` gives the herd's JSON text (the tests).
    60 s at most (42 s measured): the hour runs in a 5-minute unit before it is saved and before the closes, and a
    timeout kills the herd's whole process group, whose `docker exec` children would otherwise hold the pipes."""
    try:
        if read:
            text = read()
        else:
            proc = subprocess.Popen([str(ROOT / "dgo"), "computers", "herd", "--json"], cwd=ROOT, env=engine(),
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                    start_new_session=True)
            try:
                text = proc.communicate(timeout=60)[0]
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, 9)
                proc.communicate()
                return "groups unread: the herd did not answer in 60 s"
        offices = json.loads(text or "{}").get("offices") or {}
        bad = [f"{name} {' '.join(str(o['group'].get('line') or '').split())[:120]}"
               for name, o in sorted(offices.items())
               if isinstance(o, dict) and isinstance(o.get("group"), dict) and o["group"].get("ok") is False]
    except (OSError, ValueError, AttributeError, TypeError, ImportError, subprocess.SubprocessError):
        return ""
    return f"groups not ok {len(bad)}: " + " | ".join(bad) if bad else ""


def plans_unapplied(ledger: Path = None) -> dict:
    """Plans changed since their last full apply (DGO-3471): seven plans sat unapplied for up to five weeks and
    nothing said so. hooks/plan records each full apply's blob in data/project-pln/plans-applied.json; a plan whose
    blob in git is not the recorded one is NAMED; one the ledger has not met yet is only COUNTED (the ledger starts
    empty, and «unapplied» would be a guess)."""
    try:
        led = json.loads((ledger or ROOT / "data" / "project-pln" / "plans-applied.json").read_text(encoding="utf-8"))
        rows = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "-z", "apps/project-pln/plans/"],
                              capture_output=True, text=True, timeout=30).stdout.split("\0")
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    if not isinstance(led, dict):
        return {}
    blobs = {r.split("\t", 1)[1]: r.split()[1] for r in rows if "\t" in r and r.endswith(".yaml")}
    changed = sorted(Path(p).stem for p, b in blobs.items()
                     if isinstance(led.get(p), dict) and led[p].get("blob") != b)
    return {"plans_changed": changed, "plans_unrecorded": sum(1 for p in blobs if p not in led)}


def line(m: dict, j: dict, prev, now: dt.datetime) -> str:
    out = [f"{now:%H:%M} progress (office, {m['hours']} h)"]
    if m.get("plane"):
        was = f" (was {prev['started']})" if prev and prev.get("plane") else ""
        out.append(f"closed {m['closed']} (with proof {m['proof']}) · folded {m['folded']} · opened {m['opened']} · "
                   f"started {m['started']}{was}")
        if m.get("his_closed"):
            out.append(f"his asks closed {m['his_closed']} (seen working {m['his_live']})")
    else:
        out.append("Plane did not answer — its targets not judged")
    out.append(f"commits {m['commits']} (naming their item {m['naming']})" if m.get("git", True)
               else "git did not answer — commits not judged")
    if m.get("likely"):
        out.append(f"likely done, not closed {len(m['likely'])} ({' '.join(m['likely'][:5])})")
    if m.get("cells_ended"):
        out.append(f"cells worked {m['cells_worked']} of {m['cells_ended']}")
    if prev and prev.get("plane") and m.get("plane"):
        d = m["closed"] - prev["closed"]
        out.append(f"vs the hour before {'+' if d >= 0 else ''}{d}, best {j['best']}")
    elif not prev:
        out.append("no hour just before to compare")
    if prev and prev.get("correction"):
        k = prev["correction"]
        out.append(f"the last correction ({k}): " + (("NOT applied" if k in j["missed"] else "applied")
                                                    if k in j.get("checked", ()) else "not measurable this hour"))
    out.append(f"missed: {', '.join(j['missed'])}" if j["missed"] else
               "every target checked was met" if j.get("checked") else "nothing could be judged")
    if m.get("trim"):
        out.append(m["trim"])
    if m.get("groups"):
        out.append(m["groups"])
    if m.get("plans_changed"):
        out.append(f"plans changed since their last apply {len(m['plans_changed'])} "
                   f"({' '.join(m['plans_changed'][:5])}; not yet in the ledger {m.get('plans_unrecorded', 0)})")
    return " — ".join(out[:1]) + ": " + " / ".join(out[1:])


# ── keeping it ────────────────────────────────────────────────────────────────────────────────────────────────
def own_like_checkout(path: Path) -> None:
    """What root writes into the checkout belongs to the checkout's owner, folders included: a root-owned file there
    breaks the next run as the owner (bbox-from-wsl-vs-container)."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        st = ROOT.stat()
        try:
            os.chown(path, st.st_uid, st.st_gid)
        except OSError:
            pass


def append(path: Path, text: str) -> None:
    made, d = [], path.parent
    while not d.exists():
        made.append(d)
        d = d.parent
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text if text.endswith("\n") else text + "\n")
    for p in made + [path]:
        own_like_checkout(p)


def keep(path: Path, text: str, skipped: list) -> None:
    """append(), and a file that cannot be written (a container's root 600) is named in the output, not a crash."""
    try:
        append(path, text)
    except OSError:
        skipped.append(str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path))


def measure(now: dt.datetime, hours: float) -> tuple:
    since = now - dt.timedelta(hours=hours)
    notes, all_cells = run_of(now)
    parents = parents_of(notes)
    m = {"at": now.isoformat(timespec="minutes"), "since": since.isoformat(timespec="minutes"), "hours": hours,
         **plane(since, now), **commits(since, now, parents), **unclosed(parents),
         **(cells(notes, all_cells, since, now) if notes else {}), "trim": trim_failed(), "groups": groups_down(), **plans_unapplied()}
    return m, notes


def units(root: Path, owner: str) -> tuple:
    """The service and the timer, as text. The path is quoted and its % doubled: a checkout's path may hold a space, and
    the MacBook's ends in one (follow.sh)."""
    script = str(root / "scripts" / "progress.py").replace("%", "%%")
    svc = "\n".join(["[Unit]", "Description=DGO progress: the last hour measured, and its one correction (scripts/progress.py)",
                     "After=docker.service", "", "[Service]", "Type=oneshot", f"User={owner}",
                     f"WorkingDirectory=-{str(root).replace('%', '%%')}",
                     f'ExecStart=/usr/bin/env python3 "{script}" --record', "Nice=10", "TimeoutStartSec=5min"]) + "\n"
    tim = "\n".join(["[Unit]", "Description=DGO progress, every hour at :02 (scripts/progress.py)", "", "[Timer]",
                     "OnCalendar=*-*-* *:02:00", "Persistent=false", "", "[Install]", "WantedBy=timers.target"]) + "\n"
    return svc, tim


def unit_name(d: Path) -> str:
    """dgo-progress, or dgo-progress-<project> beside another office's on the same server (scripts/office_unit.py,
    DGO-3588: one fixed name let the second office's install rewrite the first's unit with its own checkout)."""
    try:
        spec = importlib.util.spec_from_file_location("office_unit", Path(__file__).resolve().parent / "office_unit.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.name(UNIT, ROOT, d)
    except Exception:                            # the name it always had: a run that cannot ask still installs
        return UNIT


def install() -> int:
    if not (Path("/run/systemd/system").is_dir()):
        print("progress: this host has no systemd — the hourly measure is not installed here")
        return 0
    sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
    owner = ROOT.owner()
    svc, tim = units(ROOT, owner)
    d = Path("/etc/systemd/system")
    unit = unit_name(d)
    for name, body in ((f"{unit}.service", svc), (f"{unit}.timer", tim)):
        if (d / name).exists() and (d / name).read_text() == body:
            continue
        try:
            r = subprocess.run(sudo + ["tee", str(d / name)], input=body, text=True, capture_output=True)
        except OSError:                          # no sudo at all
            r = None
        if r is None or r.returncode != 0:
            print(f"progress: could not write {d / name} (needs root or passwordless sudo)")
            return 1
    for cmd in (["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", f"{unit}.timer"]):
        if subprocess.run(sudo + cmd, capture_output=True).returncode != 0:
            print(f"progress: `{' '.join(cmd)}` failed")
            return 1
    print(f"progress: {unit}.timer installed — every hour at :02, as {owner}")
    return 0


def table(past: list, since: dt.datetime) -> str:
    """The run's hours as one table, for its report and the day's (DGO-3113: «the daily report carries the hours»)."""
    rows = [h for h in past if float(h.get("hours", 0)) == 1.0 and h.get("at")
            and dt.datetime.fromisoformat(h["at"]) > since]
    out = ["| hour | closed | with proof | his asks (seen working) | folded | opened | started | commits (naming) "
           "| cells worked | missed |", "|---|---|---|---|---|---|---|---|---|---|"]
    for h in rows:
        cell = lambda k, d="–": str(h[k]) if h.get("plane") and k in h else d
        out.append(f"| {h['since'][11:16]}–{h['at'][11:16]} | {cell('closed')} | {cell('proof')} | "
                   f"{cell('his_closed', '0')} ({cell('his_live', '0')}) | {cell('folded')} | {cell('opened')} | "
                   f"{cell('started')} | {h.get('commits', '–')} ({h.get('naming', '–')}) | "
                   f"{h.get('cells_worked', '–')}/{h.get('cells_ended', '–')} | {', '.join(h.get('missed') or []) or '—'} |")
    closed = [h["closed"] for h in rows if h.get("plane")]
    if closed:
        out.append(f"\n{len(rows)} hours · {sum(closed)} closed · best hour {max(closed)} · last hour {closed[-1]}")
    return "\n".join(out)


def main(argv: list) -> int:
    if argv[:1] == ["install"]:
        return install()
    if "--table" in argv:                        # the run's hours (or the last day's), from the history
        now = dt.datetime.now(TZ)
        notes, _ = run_of(now)
        since = (clock.duty(now)[1] if notes is not None else now - dt.timedelta(days=1))
        print(table(history(), since))
        return 0
    if "--closes" in argv:                       # what --record would close by its commit, nothing written
        c = closes(write=False)
        print(json.dumps(c, ensure_ascii=False) if c else "progress: git or Plane did not answer")
        return 0
    try:
        hours = float(argv[argv.index("--hours") + 1]) if "--hours" in argv else 1.0
    except (IndexError, ValueError):
        print("usage: progress.py [--hours H] [--json] [--record] | --table | --closes | install")
        return 2
    now = dt.datetime.now(TZ).replace(second=0, microsecond=0)
    m, notes = measure(now, hours)
    past = history()
    prev = adjacent(past[-1], m) if past else None
    best = max([h.get("closed", 0) for h in past[-24:] if h.get("plane") and float(h.get("hours", 0)) == hours]
               + [m.get("closed", 0)])
    j = judge(m, prev, best)
    text = line(m, j, prev, now)
    fix = correction(j["correction"], {**m, "best": j["best"]}, prev)
    skipped = []
    if "--record" in argv:
        keep(HISTORY, json.dumps({**m, "missed": j["missed"], "correction": j["correction"]}, ensure_ascii=False),
             skipped)
        if notes is not None and notes.is_dir():
            keep(notes / "log.md", f"- {text}", skipped)
            if fix:
                keep(notes / "queue.md", f"- **the run's manager** · {now:%H:%M} progress: {fix} · "
                                         f"scripts/progress.py (DGO-3113)", skipped)
    # The closes come AFTER the hour is kept: a slow outbox never costs the measure; what they close the next hour
    # counts (the second reader). Their own line says what was closed, and what was not and why.
    shut = closes(write=True) if "--record" in argv else {}
    said = ""
    if shut.get("closed_by_commit") or shut.get("close_failed"):
        said = (f"{now:%H:%M} closed by their commit {len(shut.get('closed_by_commit', []))} "
                f"({' '.join(shut.get('closed_by_commit', []))})"
                + (f" · NOT closed: {'; '.join(shut['close_failed'])}" if shut.get("close_failed") else "")
                + " — scripts/progress.py (DGO-3116)")
        if notes is not None and notes.is_dir():
            keep(notes / "log.md", f"- {said}", skipped)
    if "--json" in argv:
        print(json.dumps({**m, **j, "line": text, "fix": fix, "closes": shut, "skipped": skipped}, ensure_ascii=False))
    else:
        print(text + (f"\n  → {fix}" if fix else "") + (f"\n  {said}" if said else "")
              + (f"\n  not written: {', '.join(skipped)}" if skipped else ""))
    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
