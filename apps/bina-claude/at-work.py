#!/usr/bin/env python3
"""at-work.py count|ids — the Claude sessions at work in this desktop (run inside it, where its home is /config).

The office asks it before it recreates the desktop (hooks/busy, DGO-2129), and before-recreate notes with it whom to
resume. Claude Code keeps one file per running session, .claude/sessions/<pid>.json, and a file counts only while its
process runs: the pid's start tick in /proc is the file's own `procStart`. So a session whose process died, or a pid
the kernel has since given to another process, is not taken for one at work. Measured on the HP, 2026-11-20: 31 files,
12 of them alive. One dead file still said `busy`, and the adapter's count, which reads the status alone, counted it as
at work for good: the office would never have found the desktop idle. A file without `procStart` counts while its pid
started no later than its `startedAt` + 60 s (measured: 5–22 s before it).
The rest is the adapter's rule (adapter/server.mjs `live`):
  * a file from before the running app's SingletonLock (minus 5 s) is from a life that is over;
  * of two files for one session, the newer counts;
  * a session is at work while its status is busy (a turn runs) or waiting (a question is open, still inside the turn).
One more, which the status cannot show: a session whose turn ended while work it started still runs is at work too.
That is its background Bash or Monitor jobs, each a shell under its process (`bash -c source …/.claude/shell-snapshots/…`).
Its status says idle, and a recreate kills the job and leaves it waiting for a notice that never comes; gates and builds
run that way (DGO-2129's second reader, measured on the HP: an idle session with a `sleep 60` watcher under it).
A file that cannot be read twice in a row, while its process runs, is counted as at work: a recreate is never taken on
a guess.
The warm pool's own sessions are left out (DGO-3349): by what was typed into them — only the pool's brief, primed or
still being primed (the_pools) — and, where no transcript can be read, as the pool's record names them (the hooks read
it and pass the ids in BINA_AT_WORK_SKIP, hooks/pool.sh). Anybody's words in one make it theirs, at work as any other. A primed session waits idle in the reaper's keep list, which counts as at work below
(the Shabbat manager's clock): so it held every recreate back as «busy», and the 18:46Z recreate on the Dell, 2026-12-14,
resumed the primed local_834f85cc with «Nothing was cut…» — a second turn, and the pool gave it back as somebody's, a
stray «Ready». It is the pool's: never at work, never resumed; one a recreate cuts mid-prime the pool's round spends.
    count → the number at work · ids → their session ids (local_…), one per line
"""
import glob
import json
import os
import sys
import time

HOME = os.environ.get("CLAUDE_DESKTOP_HOME", "/config")
BRIEF_HEAD = "A session the office opened in advance (DGO-3349)"   # adapter/pool.mjs's own first words (BRIEF_HEAD)
# what the app writes into a turn by itself, nobody typing (isMeta; found in the Dell's transcripts by the third reader):
# a stream cut mid-answer, an answer of thinking only — a brief's «ready» can end either way. And the feedback of the
# office's own Stop hook (scripts/claude-hooks/work-left.py), which blocks the first stop of every turn, a brief's
# included: measured on the Dell 2026-12-15, the primed local_5543de2c (07:18Z) and local_cdcedf4d (08:53Z) each hold
# one after their «ready», so both read as somebody's, and the 08:50Z recreate listed 5543de2c at work and resumed it
APP_NUDGES = ("Your response above was cut off mid-stream", "[Your previous response had no visible output",
              "Stop hook feedback:")


def typed_in(block):
    """The words typed in one text block of a user message: the app's own <system-reminder> note is none, and a paste
    comes wrapped in <pasted_content id=…> (measured: the brief of the primed local_24885bbc, 2026-12-14 19:5xZ)."""
    t = str(block or "").lstrip(" \t\r\n‎‏")
    if t.startswith("<system-reminder>"):
        return ""
    if t.startswith("<pasted_content"):
        t = t.split("\n", 1)[1].lstrip(" \t\r\n‎‏") if "\n" in t else ""
    return t.strip()


def the_pools(j):
    """Whose a session is, by what was typed into it — True: the warm pool's, every message so far its brief (primed,
    or still being primed before the pool's record names it: the pool adds a session once the app shows it, ~40 s
    after the brief); False: somebody's — a request, anything written in from the app's sidebar, an image or a file;
    None: nothing to read (no transcript, none typed yet, or it cannot be read) — then the pool's record decides.
    The transcript is read before the record, which lags: a primed session somebody types into stays «primed» until
    that turn ends, and a spent one somebody opens later stays «spent» (the second reader)."""
    try:
        sid = j.get("sessionId")
        found = glob.glob(os.path.join(HOME, ".claude/projects/*", f"{sid}.jsonl")) if sid else []
        if not found:
            return None
        said = 0
        with open(found[0], encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh):
                if n > 2000:
                    return False                       # a long transcript is no fresh pool session
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(r, dict):
                    continue
                # what came in WHILE a turn ran is no user record: the app keeps it as a `queued_command` attachment
                # (the door reads it so, adapter/server.mjs parse). Measured on the Dell 2026-12-15, every transcript:
                # 375 a background job's notice (origin «task-notification», the app's own), 3 typed by a person (a
                # steer, «human»), 48 another session's message («peer»), 6 a coordinator's, 1 with no origin. A
                # brief's turn runs long enough for one (the office's Stop hook sends it back once): all but the app's
                # own notice are somebody's (DGO-3349's reader)
                a = r.get("attachment")
                if r.get("type") == "attachment" and isinstance(a, dict) and a.get("type") == "queued_command":
                    o = a.get("origin")
                    if isinstance(o, dict) and o.get("kind") == "task-notification":
                        continue
                    return False
                if r.get("type") != "user":
                    continue
                # a background job's notice that came while no turn ran is a user record, not isMeta, its origin on the
                # record (312 here, «<task-notification>…»): the app's own, as its queued form above (round 2)
                o = r.get("origin")
                if isinstance(o, dict) and o.get("kind") == "task-notification":
                    continue
                # isMeta too: another session's message or a scheduled prompt comes that way, and is somebody's (the
                # second reader, round 2). Measured on the Dell 2026-12-14, the 26 sessions the pool's brief opened:
                # 4 hold isMeta records — 23 cross-session messages and one skill's note, all in turns somebody gave
                # them; the one still the pool's (the primed local_24885bbc) holds none
                m = r.get("message")
                c = m.get("content") if isinstance(m, dict) else None
                blocks = []
                for x in [c] if isinstance(c, str) else c if isinstance(c, list) else []:
                    if isinstance(x, str):
                        blocks.append(x)
                    elif isinstance(x, dict) and x.get("type") == "text":
                        blocks.append(x.get("text", ""))
                    elif isinstance(x, dict) and x.get("type") != "tool_result":
                        return False                   # an image, a file: somebody put it there
                words = [w for w in (typed_in(b) for b in blocks) if w]
                if r.get("isMeta") and words and all(w.startswith(APP_NUDGES) for w in words):
                    continue                           # the app's own nudge or the office's hook: nobody typed it
                if not words:
                    continue                           # a tool's result, or the app's own note: nothing typed in
                if not all(w.startswith(BRIEF_HEAD) for w in words):
                    return False
                said += 1
        return True if said else None
    except Exception:                                  # noqa: BLE001 — nothing read is nothing said: the record decides
        return None


def start_tick(pid):
    """The kernel's start tick of process <pid> (/proc/<pid>/stat, field 22), or None when it does not run."""
    try:
        with open(f"/proc/{int(pid)}/stat", encoding="ascii", errors="replace") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def runs(pid, j):
    tick = start_tick(pid)
    if tick is None:
        return False
    if j.get("procStart") is not None:
        return str(j["procStart"]) == str(tick)
    try:
        with open("/proc/stat", encoding="ascii") as fh:
            boot = next(int(line.split()[1]) for line in fh if line.startswith("btime "))
        return boot + tick / os.sysconf("SC_CLK_TCK") <= (j.get("startedAt") or 0) / 1000 + 60
    except (OSError, ValueError, StopIteration):
        return True                                    # it runs, and when it started cannot be read


def with_jobs():
    """The pids that have a shell of the Claude app's tools under them (a Bash or Monitor job still running)."""
    parent, jobs = {}, []
    for d in glob.glob("/proc/[0-9]*"):
        pid = d[len("/proc/"):]
        try:
            with open(f"{d}/stat", encoding="ascii", errors="replace") as fh:
                parent[pid] = fh.read().rsplit(")", 1)[1].split()[1]
            with open(f"{d}/cmdline", "rb") as fh:
                if b"/.claude/shell-snapshots/" in fh.read():
                    jobs.append(pid)
        except (OSError, IndexError):
            continue                                   # it ended meanwhile
    found = set()
    for pid in jobs:
        seen = 0
        while pid in parent and pid not in ("0", "1") and seen < 64:
            pid, seen = parent[pid], seen + 1
            found.add(pid)
    return found


def read(f):
    for _ in range(2):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
            return j if isinstance(j, dict) else {}
        except ValueError:
            time.sleep(0.2)                            # mid-write
        except OSError:
            return None                                # gone: the session ended
    return {}


def at_work():
    """(the ids of the sessions at work, how many more are at work without an id)."""
    try:
        since = os.lstat(os.path.join(HOME, ".config/Claude/SingletonLock")).st_mtime * 1000 - 5000
    except OSError:
        since = 0
    live, unknown, jobs = {}, 0, with_jobs()
    pool = set(os.environ.get("BINA_AT_WORK_SKIP", "").split())   # the warm pool's, as its record names them
    for f in glob.glob(os.path.join(HOME, ".claude/sessions/*.json")):
        pid = os.path.basename(f)[:-len(".json")]
        j = read(f)
        if j is None:
            continue
        if not j:
            unknown += start_tick(pid) is not None     # unreadable: at work while its process runs
            continue
        sid, started = j.get("hostSessionId"), j.get("startedAt") or 0
        if since and started < since:
            continue
        if not runs(j.get("pid") or pid, j):
            continue
        if sid:
            # the pool's — never at work, never resumed (DGO-3349): by what was typed into it, and only where nothing
            # can be read there by the pool's own record (which lags a session somebody just typed into)
            mine = the_pools(j)
            if mine or (mine is None and sid in pool):
                continue
        key = sid or f"pid:{pid}"                      # a session the app did not start counts, and cannot be resumed
        if key not in live or started > (live[key].get("startedAt") or 0):
            live[key] = dict(j, _jobs=str(j.get("pid") or pid) in jobs)
    # A kept session (~/.claude/bina-keep, one `local_…` per line) is at work while it lives, idle or not: the Shabbat
    # protocol's manager holds its hourly clock in its own process, and a recreate in a quiet minute between two ticks
    # would end the clock with the process (DGO-2623) — the same file keeps it off the live-session cap (drive reap).
    try:
        with open(os.path.join(HOME, ".claude/bina-keep"), encoding="utf-8") as fh:
            kept = {ln.strip() for ln in fh if ln.strip().startswith("local_")}
    except OSError:
        kept = set()
    busy = sorted(k for k, j in live.items() if j.get("status") in ("busy", "waiting") or j["_jobs"] or k in kept)
    return [k for k in busy if not k.startswith("pid:")], unknown + sum(k.startswith("pid:") for k in busy)


if __name__ == "__main__":
    ids, more = at_work()
    if sys.argv[1:] == ["ids"]:
        print("\n".join(ids))
    else:
        print(len(ids) + more)
