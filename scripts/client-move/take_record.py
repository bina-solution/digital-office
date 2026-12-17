#!/usr/bin/env python3
"""take_record — what a client's office is, read before a take and again after it, and the difference (DGO-2344).

    take_record.py record <office> [--via macbook] [--computer ID] [--timeout S]   > before.json
    take_record.py diff <a.json> <b.json>       only what changed; nothing printed and exit 0 when the two are equal

WHY. A take on a client's office (its follow, or a merge by hand) is watched, and watching it needs a before and an
after measured the same way. Until now each look at a client was a script of its own, read by eye (the EXF lane's
c1–c19 probes, context/private/notes/exf-king/). This tool makes one record, the same every time, and prints the
difference between two of them. Nothing printed means nothing changed.

WHAT A RECORD HOLDS. Each field comes from one probe, and every probe only reads:
  checkout         the compose working directory of the machine's containers (the one that holds a ./dgo), with its
                   commit, branch, commit date and `git describe` against the public tags (v*)
  local            `git status --porcelain`: modified files (with git's XY) and untracked ones, by name, with counts
  excluded         what a take can overwrite that git status does not show: .git/info/exclude's lines, and files
                   marked skip-worktree or assume-unchanged
  containers       every container on the machine: name, image, state, health and compose project, with counts
  follow           the lines of `./dgo follow status`. It is called only when the office's follow.sh has that arm,
                   because a bare `dgo follow` runs a cycle
  room             free room on / (df)
  backups          how many archives /var/backups/bbox holds, and the newest one's name, time, age and size
  data_management  when data-management runs: its targets' names and when each one's last good backup finished
                   (names and times only, never a target's address)
A probe that fails is written in its field as {"error": …} and the record is still printed. The exit is 0 when every
probe was read, 1 when one was not, and 2 when the office could not be asked at all. A one-line headline goes to
stderr.

HOW THE OFFICE IS REACHED. Only through the office's own doors, never a hand SSH:
  an office the HP links   ./dgo computers exec computer_local-local.<office> -- <probe>
  one the Mac links        ./dgo via macbook via <office> computers exec computer_local-local -- <probe>
The probe is one bash text sent as one argument (`bash -c '…'`). Every hop shell-quotes it, so it arrives exactly
as written here.

WHAT READ-ONLY MEANS HERE. git runs with GIT_OPTIONAL_LOCKS=0, so `status` writes no refreshed index. docker is only
asked: `ps`, and an `exec` of python3 that reads data-management's state files. No container is started or stopped,
and the probe writes no file. Two things outside the probe's own text write as they always do: `./dgo follow status`
runs follow.sh from a private copy in /tmp that it removes when it ends, and the door logs the call (the Computers
app's log of every exec).

WHAT `diff` LEAVES OUT. It ignores the record's own time and door, the backup's age (time passes), the counts (they
follow their lists), the containers per directory, and a change in free room under 1 GiB (logs grow). Lists are
compared as sets: a container by its name, a file by its path. Each line is `+` (only in b), `-` (only in a) or `~`
(a → b). A container or file that is only in one record is printed as one line.

A record can name a client's files. Keep records in a scratch folder and never commit them.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOL = "take_record/1"
BACKUP_DIR = "/var/backups/bbox"
ROOM_STEP = 1 << 30                 # free room that moved less than this is not a change (diff)
DEFAULT_TIMEOUT = 240               # the probe's own run on the office; the Computers app allows up to 600 s

# The probe: ONE bash text, every section a read. `p` frames each section so that one probe's failure is that
# section's, never the whole answer's: «@@begin <name>», the section's stdout, a newline, its stderr as «@@err» lines,
# «@@rc <exit>». The stderr is held in a variable, never in a file: nothing is written on the office.
PROBE = r'''# take_record probe (scripts/client-move/take_record.py, DGO-2344): reads only
export GIT_OPTIONAL_LOCKS=0 LC_ALL=C
set -o pipefail
exec 3>&1
p() {
  local out rc
  printf '@@begin %s\n' "$1"
  out=$( { "$2" 2>&1 1>&3 3>&-; printf '@@rc %s' "$?"; } )
  rc=${out##*@@rc }; out=${out%@@rc *}; out=${out%$'\n'}
  printf '\n'
  [ -z "$out" ] || printf '%s\n' "$out" | sed 's/^/@@err /'
  printf '@@rc %s\n' "$rc"
}
# the checkout: the compose working directory that the most containers name and that holds the office's command —
# ./dgo, or on a release from before 0.4 only its alias (until cli-108): a client's office may be on any release
W=$(timeout 30 docker ps -a --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null \
  | awk 'NF' | sort | uniq -c | sort -rn \
  | while read -r n d; do { [ -x "$d/dgo" ] || [ -x "$d/bbox" ]; } && { printf '%s\n' "$d"; break; }; done)
C=./dgo; [ -n "$W" ] && [ ! -x "$W/dgo" ] && C=./bbox
g() { git -c safe.directory="$W" -c core.quotepath=off -C "$W" "$@"; }
need_w() { [ -n "$W" ] || { echo "no container's compose working directory holds the office's command" >&2; return 3; }; }
DM_PY='
import json, os, pathlib
d = pathlib.Path(os.environ.get("DATA_STATE_DIR") or "/state")
t = pathlib.Path(os.environ.get("DATA_REPO_TARGETS") or d / "backup-targets.json")
print("state\t" + str(d) + "\t" + ("yes" if d.is_dir() else "no"))
if t.is_file():
    got = json.loads(t.read_text(encoding="utf-8"))
    ts = got.get("targets") if isinstance(got, dict) else None
    if isinstance(ts, list):
        ts = {str(x.get("id")): x for x in ts if isinstance(x, dict)}
    for n in sorted(ts) if isinstance(ts, dict) else []:
        print("target\t" + n)
else:
    print("targets\tnone")
for f in sorted(d.glob("last-backup-*.json")) if d.is_dir() else []:
    n = f.name[len("last-backup-"):-len(".json")]
    try:
        print("last\t" + n + "\t" + str(json.loads(f.read_text(encoding="utf-8")).get("finished") or "?"))
    except (OSError, ValueError) as e:
        print("last\t" + n + "\tunreadable (" + type(e).__name__ + ")")
'
pr_clock() { date -u +%s; }
pr_dirs() { timeout 30 docker ps -a --format '{{.Label "com.docker.compose.project.working_dir"}}' | sort | uniq -c; }
pr_checkout() {
  local c b d t
  need_w || return 3
  c=$(g rev-parse HEAD) && b=$(g rev-parse --abbrev-ref HEAD) && t=$(g log -1 --format=%cI HEAD) || return 4
  d=$(g describe --tags --match 'v[0-9]*' --always HEAD) || return 4
  printf 'path %s\ncommit %s\nbranch %s\ndescribe %s\ndate %s\n' "$W" "$c" "$b" "$d" "$t"
}
pr_local() { need_w || return 3; g status --porcelain=v1; }
pr_excluded() {
  local f
  need_w || return 3
  f=$(g rev-parse --git-path info/exclude) || return 4
  case "$f" in /*) ;; *) f="$W/$f" ;; esac
  [ ! -f "$f" ] || awk '!/^#/ && NF {print "exclude " $0}' "$f" || return 4
  g ls-files -v | awk '/^S / {print "skip-worktree " substr($0, 3)} /^[a-z] / {print "assume-unchanged " substr($0, 3)}'
}
pr_containers() {
  timeout 30 docker ps -a --format '{{.Names}}	{{.Image}}	{{.Status}}	{{.Label "com.docker.compose.project"}}'
}
pr_follow() {
  need_w || return 3
  grep -qE '^[[:space:]]*status\)[[:space:]]*status' "$W/scripts/follow.sh" 2>/dev/null \
    || { echo "scripts/follow.sh has no status arm here: not called (a bare follow runs a cycle)" >&2; return 3; }
  ( cd "$W" && timeout 90 "$C" follow status )
}
pr_room() { df -P -B1 /; }
pr_backups() {
  local n
  [ -d "$BD" ] || { echo absent; return 0; }
  find "$BD" -mindepth 1 -maxdepth 1 ! -name '.*' -printf 'entry\t%T@\t%y\t%f\n' || return 4
  n=$(find "$BD" -mindepth 1 -maxdepth 1 ! -name '.*' -printf '%T@\t%f\n' | sort -rn | awk -F '\t' 'NR == 1 {print $2}')
  [ -z "$n" ] || printf 'size\t%s\t%s\n' "$(timeout 30 du -sb -- "$BD/$n" | cut -f1)" "$n"
}
pr_dm() {
  local c
  c=$(timeout 20 docker ps --filter label=com.docker.compose.service=data-management --format '{{.Names}}' \
    | awk 'NR == 1')
  [ -n "$c" ] || { echo absent; return 0; }
  printf 'container\t%s\n' "$c"
  timeout 30 docker exec "$c" python3 -c "$DM_PY"
}
BD=@BACKUP_DIR@
p clock pr_clock; p dirs pr_dirs; p checkout pr_checkout; p local pr_local; p excluded pr_excluded
p containers pr_containers; p follow pr_follow; p room pr_room; p backups pr_backups; p data_management pr_dm
printf '@@done\n'
'''.replace("@BACKUP_DIR@", BACKUP_DIR)

FIELDS = ("checkout", "local", "excluded", "containers", "follow", "room", "backups", "data_management")


# ── reaching the office ─────────────────────────────────────────────────────────────────────────────────────────────
def door_argv(office: str, via: str | None, computer: str | None, timeout: int) -> list[str]:
    """The ./dgo command that runs the probe on `office`, through the HP's link or through `via`'s."""
    dgo = ["bash", os.path.join(REPO, "dgo")]
    cmd = "bash -c " + shlex.quote(PROBE)
    t = max(1, min(600, int(timeout)))
    if via:
        return dgo + ["via", via, "--timeout", str(min(600, t + 90)),
                       "via", office, "--timeout", str(min(600, t + 45)),
                       "computers", "exec", computer or "computer_local-local", "--timeout", str(t), "--", cmd]
    return dgo + ["computers", "exec", computer or f"computer_local-local.{office}", "--timeout", str(t), "--", cmd]


def door_name(office: str, via: str | None, computer: str | None) -> str:
    if via:
        return f"dgo via {via} via {office} computers exec {computer or 'computer_local-local'}"
    return f"dgo computers exec {computer or 'computer_local-local.' + office}"


def ask(argv: list[str], timeout: int) -> tuple[int, str, str]:
    """(exit, stdout, stderr) of the door; (2, "", why) when it could not be run at all."""
    try:
        p = subprocess.run(argv, capture_output=True, cwd=REPO, timeout=timeout + 240)
    except subprocess.TimeoutExpired:
        return 124, "", f"the door did not answer within {timeout + 240} s"
    except OSError as e:
        return 2, "", f"the door could not be started ({type(e).__name__})"
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


# ── reading the probe's answer ──────────────────────────────────────────────────────────────────────────────────────
def sections(text: str) -> dict:
    """The probe's framed answer → {name: {"out": [lines], "err": [lines], "rc": int | None}}. A section whose
    «@@rc» never came (the answer was cut) has rc None."""
    got, cur = {}, None
    for line in text.splitlines():
        if line.startswith("@@begin "):
            cur = got[line[8:].strip()] = {"out": [], "err": [], "rc": None}
        elif cur is None:
            continue
        elif line == "@@err" or line.startswith("@@err "):
            cur["err"].append(line[6:])
        elif line.startswith("@@rc "):
            try:
                cur["rc"] = int(line[5:].strip())
            except ValueError:
                cur["rc"] = -1
            cur = None
        else:
            cur["out"].append(line)
    for s in got.values():                      # the newline `p` prints after a section's stdout
        if s["out"] and s["out"][-1] == "":
            s["out"].pop()
    return got


_ESC = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
_QUOTED = r'"(?:[^"\\]|\\.)*"'


def unquote(s: str) -> str:
    """A path as git prints one it had to quote ("a\\"b", octal escapes for bytes) → the path."""
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        return s
    body, out, i = s[1:-1], bytearray(), 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            n = body[i + 1]
            if n in _ESC:
                out.append(_ESC[n])
                i += 2
                continue
            if re.fullmatch(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
        out += c.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def parse_clock(out: list) -> int:
    return int(out[0].strip())


def parse_dirs(out: list) -> dict:
    dirs = {}
    for line in out:
        m = re.match(r"^\s*(\d+)\s?(.*)$", line)
        if not m:
            raise ValueError(f"not a count line: {line[:80]!r}")
        dirs[m.group(2) or "(no compose project)"] = int(m.group(1))
    return dirs


def parse_checkout(out: list) -> dict:
    got = {}
    for line in out:
        k, _, v = line.partition(" ")
        got[k] = v
    if not re.fullmatch(r"[0-9a-f]{40}", got.get("commit", "")):
        raise ValueError("no commit in the answer")
    return {"path": got.get("path", ""), "commit": got["commit"], "branch": got.get("branch", ""),
            "describe": got.get("describe", ""), "date": got.get("date", "")}


def parse_local(out: list) -> dict:
    modified, untracked = [], []
    for line in out:
        if len(line) < 4 or line[2] != " ":
            raise ValueError(f"not a porcelain line: {line[:80]!r}")
        xy, rest = line[:2], line[3:]
        if xy == "??":
            untracked.append(unquote(rest))
            continue
        if xy == "!!":
            continue
        row = {"path": unquote(rest), "xy": xy}
        if xy[0] in "RC" or xy[1] in "RC":
            m = re.fullmatch(rf"({_QUOTED}|.*?) -> ({_QUOTED}|.*)", rest)
            if m:
                row = {"path": unquote(m.group(2)), "xy": xy, "from": unquote(m.group(1))}
        modified.append(row)
    return {"modified": modified, "untracked": untracked,
            "counts": {"modified": len(modified), "untracked": len(untracked)}}


def parse_excluded(out: list) -> dict:
    got = {"exclude": [], "skip_worktree": [], "assume_unchanged": []}
    for line in out:
        kind, _, rest = line.partition(" ")
        key = kind.replace("-", "_")
        if key not in got:
            raise ValueError(f"not an exclusion line: {line[:80]!r}")
        got[key].append(unquote(rest) if key != "exclude" else rest)
    got["counts"] = {k: len(v) for k, v in got.items()}
    return got


def container_state(status: str) -> tuple[str, str]:
    """`docker ps`'s STATUS text → (state, health), with the times taken out so that two records compare."""
    low = status.strip().lower()
    if low.startswith("up"):
        state = "paused" if "(paused)" in low else "running"
    elif low.startswith("exited"):
        m = re.match(r"exited \((-?\d+)\)", low)
        state = f"exited ({m.group(1)})" if m else "exited"
    elif low.startswith("restarting"):
        state = "restarting"
    elif low.startswith("created"):
        state = "created"
    elif low.startswith("dead"):
        state = "dead"
    elif low.startswith("removal"):
        state = "removing"
    else:
        state = low.split(" ")[0] if low else "unknown"
    health = ("unhealthy" if "(unhealthy)" in low else "healthy" if "(healthy)" in low
              else "starting" if "health: starting" in low else "none")
    return state, health


def parse_containers(out: list) -> dict:
    rows = []
    for line in out:
        parts = line.split("\t")
        if len(parts) < 3 or not parts[0]:
            raise ValueError(f"not a container line: {line[:80]!r}")
        state, health = container_state(parts[2])
        rows.append({"name": parts[0], "image": parts[1], "state": state, "health": health,
                     "project": parts[3] if len(parts) > 3 else ""})
    rows.sort(key=lambda r: r["name"])
    running = [r for r in rows if r["state"] == "running"]
    counts = {"total": len(rows), "running": len(running),
              "healthy": sum(r["health"] == "healthy" for r in rows),
              "unhealthy": sum(r["health"] == "unhealthy" for r in rows),
              "starting": sum(r["health"] == "starting" for r in rows),
              "no_check": sum(r["health"] == "none" for r in running),
              "restarting": sum(r["state"] == "restarting" for r in rows),
              "exited": sum(r["state"].startswith("exited") for r in rows)}
    return {"list": rows, "counts": counts}


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def parse_follow(out: list) -> dict:
    lines = [_ANSI.sub("", line).rstrip() for line in out]
    lines = [line for line in lines if line]
    if not lines:
        raise ValueError("follow status printed nothing")
    return {"lines": lines}


def parse_room(out: list) -> dict:
    if len(out) < 2:
        raise ValueError("df printed no filesystem line")
    f = out[-1].split()
    size, used, avail, pct, mount = int(f[-5]), int(f[-4]), int(f[-3]), f[-2], f[-1]
    return {"mount": mount, "size": size, "used": used, "avail": avail, "use_pct": int(pct.rstrip("%"))}


def parse_backups(out: list, now: float) -> dict:
    if out == ["absent"]:
        return {"dir": BACKUP_DIR, "present": False, "count": 0, "newest": None}
    entries, sizes = [], {}
    for line in out:
        parts = line.split("\t")
        if parts[0] == "entry" and len(parts) == 4:
            entries.append((float(parts[1]), parts[2], parts[3]))
        elif parts[0] == "size" and len(parts) == 3:
            sizes[parts[2]] = int(parts[1]) if parts[1].isdigit() else None
        else:
            raise ValueError(f"not a backups line: {line[:80]!r}")
    newest = None
    if entries:
        mtime, kind, name = max(entries)
        newest = {"name": name, "kind": "dir" if kind == "d" else "file",
                  "mtime": datetime.fromtimestamp(int(mtime), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "age_s": max(0, int(now - mtime)), "bytes": sizes.get(name)}
    return {"dir": BACKUP_DIR, "present": True, "count": len(entries), "newest": newest}


def parse_dm(out: list) -> dict:
    if out == ["absent"]:
        return {"running": False}
    got = {"running": True, "container": "", "state_dir": "", "targets_file": True, "targets": [], "last": {}}
    for line in out:
        parts = line.split("\t")
        if parts[0] == "container" and len(parts) == 2:
            got["container"] = parts[1]
        elif parts[0] == "state" and len(parts) == 3:
            got["state_dir"] = parts[1] + ("" if parts[2] == "yes" else " (absent)")
        elif parts[0] == "target" and len(parts) == 2:
            got["targets"].append(parts[1])
        elif parts[0] == "targets" and len(parts) == 2:
            got["targets_file"] = False             # «none»: no targets file in the state directory
        elif parts[0] == "last" and len(parts) == 3:
            got["last"][parts[1]] = parts[2]
        else:
            raise ValueError(f"not a data-management line: {line[:80]!r}")
    return got


def _clip(lines: list, n: int = 3) -> str:
    return "; ".join(x.strip()[:200] for x in lines[:n] if x.strip())


def field(secs: dict, name: str, parse, *args):
    """One probe's field, or {"error": why}: a probe that failed, did not run or printed what cannot be read is
    written down, never raised."""
    s = secs.get(name)
    if s is None:
        return {"error": "not read: the answer has no such section (the probe did not run)"}
    if s["rc"] is None:
        return {"error": "not read: the probe did not finish (its answer was cut)"}
    if s["rc"] != 0:
        why = _clip(s["err"]) or _clip(s["out"])
        return {"error": f"the probe exited {s['rc']}" + (f": {why}" if why else "")}
    try:
        got = parse(s["out"], *args)
    except Exception as e:                                # noqa: BLE001 — the record says it, the tool goes on
        return {"error": f"the probe's output could not be read ({type(e).__name__}: {str(e)[:200]})"}
    if s["err"]:
        got["warnings"] = [x[:200] for x in s["err"][:5]]
    return got


def build(office: str, door: str, rc: int, stdout: str, stderr: str) -> dict:
    """The record of one probe's answer. Every field is there, an error or a value."""
    secs = sections(stdout)
    asked = bool(secs)
    clock = secs.get("clock")
    try:
        now = parse_clock(clock["out"]) if clock and clock["rc"] == 0 else None
    except (ValueError, IndexError):
        now = None
    at = now if now is not None else int(time.time())
    rec = {"tool": TOOL, "office": office,
           "at": datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "door": {"how": door, "exit": rc, "complete": "@@done" in stdout.splitlines()}}
    if not asked:
        why = _clip(stderr.strip().splitlines()[-3:]) or f"the door exited {rc} and printed nothing"
        rec["door"]["error"] = why
        for f in FIELDS:
            rec[f] = {"error": f"not read: the office could not be asked ({why})"}
        return rec
    if not rec["door"]["complete"] and stderr.strip():
        rec["door"]["error"] = _clip(stderr.strip().splitlines()[-3:])
    rec["checkout"] = field(secs, "checkout", parse_checkout)
    dirs = field(secs, "dirs", parse_dirs)
    if "error" not in rec["checkout"]:
        rec["checkout"]["dirs"] = dirs if "error" not in dirs else {"error": dirs["error"]}
    rec["local"] = field(secs, "local", parse_local)
    rec["excluded"] = field(secs, "excluded", parse_excluded)
    rec["containers"] = field(secs, "containers", parse_containers)
    rec["follow"] = field(secs, "follow", parse_follow)
    rec["room"] = field(secs, "room", parse_room)
    rec["backups"] = field(secs, "backups", parse_backups, float(at))
    rec["data_management"] = field(secs, "data_management", parse_dm)
    return rec


def failed(rec: dict) -> list:
    return [f for f in FIELDS if isinstance(rec.get(f), dict) and "error" in rec[f]]


def _gb(n) -> str:
    return f"{n / 1e9:.1f} GB" if isinstance(n, (int, float)) else "?"


def _age(s) -> str:
    if not isinstance(s, (int, float)):
        return "?"
    return f"{s / 3600:.1f} h" if s < 86400 else f"{s / 86400:.1f} d"


def _n(n: int, one: str, many: str) -> str:
    return one if n == 1 else f"{n} {many}"


def headline(rec: dict) -> str:
    """One line: the commit, the local files, the health, the room and the newest backup's age."""
    parts = [rec.get("office", "?")]
    c = rec.get("checkout") or {}
    parts.append(f"checkout {c['error']}" if "error" in c else
                 f"{c['commit'][:9]} on {c['branch']} ({c['describe']}) at {c['path']}")
    lo = rec.get("local") or {}
    parts.append(f"local {lo['error']}" if "error" in lo else
                 f"{lo['counts']['modified']} modified, {lo['counts']['untracked']} untracked")
    ex = rec.get("excluded") or {}
    if "error" not in ex and any(ex["counts"].values()):
        parts.append("excluded " + ", ".join(f"{v} {k.replace('_', '-')}" for k, v in ex["counts"].items() if v))
    co = rec.get("containers") or {}
    if "error" in co:
        parts.append(f"containers {co['error']}")
    else:
        n = co["counts"]
        parts.append(f"{_n(n['total'], 'one container', 'containers')}: {n['running']} running, "
                     f"{n['healthy']} healthy, {n['unhealthy']} unhealthy, {n['starting']} starting, "
                     f"{n['no_check']} with no check, {n['exited']} exited, {n['restarting']} restarting")
    ro = rec.get("room") or {}
    parts.append(f"room {ro['error']}" if "error" in ro else f"{_gb(ro['avail'])} free on {ro['mount']} "
                 f"({ro['use_pct']}% used)")
    bk = rec.get("backups") or {}
    if "error" in bk:
        parts.append(f"backups {bk['error']}")
    elif not bk["present"]:
        parts.append(f"no {bk['dir']}")
    elif not bk["newest"]:
        parts.append(f"no archive in {bk['dir']}")
    else:
        nw = bk["newest"]
        parts.append(f"{_n(bk['count'], 'one archive', 'archives')}, newest {nw['mtime']} "
                     f"({_age(nw['age_s'])} old, {_gb(nw['bytes'])})")
    dm = rec.get("data_management") or {}
    if "error" in dm:
        parts.append(f"data-management {dm['error']}")
    elif dm.get("running") and not dm.get("targets_file"):
        parts.append(f"data-management: no targets file, {len(dm['last'])} with a last backup")
    elif dm.get("running"):
        parts.append(f"data-management: {_n(len(dm['targets']), 'one target', 'targets')}, "
                     f"{len(dm['last'])} with a last backup")
    else:
        parts.append("no data-management")
    bad = failed(rec)
    if bad:
        parts.append("NOT READ: " + ", ".join(bad))
    return " · ".join(parts)


def record(office: str, via: str | None = None, computer: str | None = None, timeout: int = DEFAULT_TIMEOUT,
           runner=None) -> tuple[dict, int]:
    """(the record, the exit: 0 all read, 1 a probe not read, 2 the office not asked)."""
    rc, out, err = (runner or ask)(door_argv(office, via, computer, timeout), timeout)
    rec = build(office, door_name(office, via, computer), rc, out, err)
    if "error" in rec["door"] and not sections(out):
        return rec, 2
    return rec, 1 if failed(rec) else 0


# ── the difference between two records ─────────────────────────────────────────────────────────────────────────────
_SKIP = re.compile(r"^(tool|at|door)(\.|$)|(^|\.|\])(counts|warnings)(\.|\[|$)|^checkout\.dirs(\.|$)"
                   r"|^backups\.newest\.age_s$|^room\.(used|use_pct)$")


def flat(v, path: str = "", out: dict | None = None, owner: str | None = None) -> dict:
    """A record → {path: (value, owner)}. A list of named things is keyed by the name (a container) or the path (a
    file), and each of its paths is owned by that thing (`containers.list[x]`); a list of plain values is a set of
    keys. An empty list or dict has no paths: what is added to it later shows as added, nothing else."""
    out = {} if out is None else out
    if isinstance(v, dict):
        for k, x in v.items():
            flat(x, f"{path}.{k}" if path else k, out, owner)
    elif isinstance(v, list):
        for i, x in enumerate(v):
            if isinstance(x, dict):
                key = f"{path}[{x.get('name') or x.get('path') or i}]"
                rest = {k: y for k, y in x.items() if k not in ("name", "path")}
                if rest:
                    flat(rest, key, out, key)
                else:
                    out[key] = ("present", key)
            else:
                out[f"{path}[{x}]"] = ("present", owner)
    else:
        out[path] = (v, owner)
    return out


def _show(v) -> str:
    if v is None:
        return "null"
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)


def diff(a: dict, b: dict) -> list[str]:
    """The lines that differ between two records; [] when they are equal (see WHAT `diff` LEAVES OUT)."""
    ta = {k: v for k, v in flat(a).items() if not _SKIP.search(k)}
    tb = {k: v for k, v in flat(b).items() if not _SKIP.search(k)}
    fa, fb = {k: v[0] for k, v in ta.items()}, {k: v[0] for k, v in tb.items()}
    owner = {**{k: v[1] for k, v in tb.items()}, **{k: v[1] for k, v in ta.items()}}
    keys, prev = list(fa), None                  # b's own paths go in after their neighbour in b: one order
    for k in fb:
        if k not in fa:
            keys.insert(keys.index(prev) + 1 if prev is not None else 0, k)
        prev = k
    lines, done = [], set()
    for k in keys:
        if k in done:
            continue
        ent = owner.get(k)
        if ent is not None and (k not in fa or k not in fb):
            mine_a = [x for x in fa if ta[x][1] == ent]
            mine_b = [x for x in fb if tb[x][1] == ent]
            if not mine_a or not mine_b:                     # the whole thing is only on one side: one line
                side, mine, sign = (fb, mine_b, "+") if not mine_a else (fa, mine_a, "-")
                tail = ", ".join(f"{x[len(ent) + 1:]}={_show(side[x])}" for x in mine if x != ent)
                lines.append(f"{sign} {ent}" + (f": {tail}" if tail else ""))
                done.update(mine)
                continue
        done.add(k)
        if k not in fb:
            lines.append(f"- {k}" + ("" if fa[k] == "present" else f": {_show(fa[k])}"))
        elif k not in fa:
            lines.append(f"+ {k}" + ("" if fb[k] == "present" else f": {_show(fb[k])}"))
        elif fa[k] != fb[k]:
            if k == "room.avail" and isinstance(fa[k], int) and isinstance(fb[k], int):
                if abs(fa[k] - fb[k]) < ROOM_STEP:
                    continue
                lines.append(f"~ {k}: {_gb(fa[k])} → {_gb(fb[k])}")
                continue
            lines.append(f"~ {k}: {_show(fa[k])} → {_show(fb[k])}")
    return lines


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        got = json.load(f)
    if not isinstance(got, dict) or got.get("tool") != TOOL:
        raise ValueError(f"{path} is not a {TOOL} record")
    return got


def main(argv: list | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(prog="take_record.py", description="A client office's record before and after a "
                                 "take, and the difference between two records (DGO-2344).")
    sub = ap.add_subparsers(dest="verb", required=True)
    r = sub.add_parser("record", help="print one JSON record of <office>, read-only")
    r.add_argument("office")
    r.add_argument("--via", help="the office whose link reaches <office> (macbook for examplek, examplef, examplex)")
    r.add_argument("--computer", help="the computer id to exec on (default: computer_local-local.<office>, or "
                                      "computer_local-local on the far side of --via)")
    r.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT, help="seconds for the probe on the office")
    d = sub.add_parser("diff", help="print what changed between two records; exit 0 when equal, 1 when not")
    d.add_argument("a")
    d.add_argument("b")
    args = ap.parse_args(argv)
    if args.verb == "record":
        rec, code = record(args.office, args.via, args.computer, args.timeout)
        print(json.dumps(rec, ensure_ascii=False, indent=1))
        print(headline(rec), file=sys.stderr)
        return code
    try:
        a, b = _load(args.a), _load(args.b)
    except (OSError, ValueError) as e:
        print(f"take_record diff: {e}", file=sys.stderr)
        return 2
    lines = diff(a, b)
    for line in lines:
        print(line)
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main())
