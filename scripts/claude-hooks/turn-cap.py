#!/usr/bin/env python3
"""turn-cap — a Claude session starts another session's turn only while fewer than N run on its machine (DGO-2126).

On 2026-11-20 08:26–08:34Z the HP's manager session relayed the king's messages into nine existing lanes with the
desktop app's own send_message: ten turns at once in its Claude Desktop, 3.5 of 5 GiB, load 92 on 6 CPUs, swap full
(issues/the-hps-claude-desktop-keeps-a-claude-process-per-request-and-starves-the-hp.yaml). The adapter's line
(apps/bina-claude/adapter/turn-queue.mjs) holds the turns that come through agent.v1; a session's own messages to
other sessions and the sessions it starts never pass it. This hook sits where those start. Before a message to a
session that is not in a turn (it would start one), and before a session started now, it counts the machine's turns:
Claude Code's live files (~/.claude/sessions/*.json) that are busy or waiting and whose process is alive. At N it says
so — stage one of AGENTS.md rule 8, a warning; `DGO_TURN_CAP=refuse` refuses, `off` stops it.

N: BINA_CLAUDE_MAX_TURNS (the environment, else the office's .env), 4 when it says nothing, 0 = no cap. Nothing new
starts, so nothing is judged, for: a message to a session already in its turn (it waits in that session); a
subscription with no message; a message to «main», a teammate or an agent of this process; a card a person may start
later (`initiation` offer or own_initiative); a session started in the cloud or on another machine. A process is
alive unless that is shown: Claude Code writes `procStart` as `ps -o lstart=` in UTC, and that is what is compared.
It never wedges a session: anything it cannot read lets the call go.

What it says names the count, N and the machine (the office's branch and its host), so the words still say where when
they are relayed; the person sees it, and so does the model. Every warning and refusal is also one line of the
machine's own log, ~/.claude/turn-cap.jsonl: after a day of warnings it shows whether they fire only on real waves —
the condition for that office's DGO_TURN_CAP=refuse (the king, DGO-2126).

    registered in .claude/settings.json as a PreToolUse hook on SendMessage|mcp__ccd_session_mgmt__send_message|
    mcp__ccd_session__start_session|mcp__ccd_session__hand_off_to_session|mcp__scheduled-tasks__run_scheduled_task —
    never with a failure mode that blocks: it asks ps once per live file, and a slow ps must not hold a message
"""
from __future__ import annotations

import glob
import json
import os
import re
import socket
import subprocess
import sys
import time

DEFAULT_CAP = 4
MID_TURN = ("busy", "waiting")
SENDS = ("SendMessage", "mcp__ccd_session_mgmt__send_message")
STARTS = ("mcp__ccd_session__start_session", "mcp__ccd_session__hand_off_to_session",
          "mcp__scheduled-tasks__run_scheduled_task")


def office_value(name: str, root: str) -> str:
    """`name` from the environment, else from `<root>/.env` — the last assignment wins, quotes dropped. Only this one
    key is read; nothing of the file is printed."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    try:
        with open(os.path.join(root, ".env"), encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                m = re.match(r"^\s*(?:export\s+)?" + re.escape(name) + r"\s*=\s*(.*?)\s*$", line)
                if m:
                    value = m.group(1).strip().strip('"').strip("'")
    except OSError:
        pass
    return value


def cap_of(raw: str) -> int:
    """A whole number 0…64; nothing or anything else is the default (as the adapter reads the same key)."""
    raw = (raw or "").strip()
    return int(raw) if re.fullmatch(r"[0-9]{1,2}", raw) and int(raw) <= 64 else DEFAULT_CAP


def started(pid: int) -> str | None:
    """The process's start as Claude Code writes `procStart`: `LC_ALL=C TZ=UTC ps -o lstart= -p <pid>` («Fri Nov 20
    07:53:04 2026», measured on the Mac 2026-11-20: equal for every live file). "" when no process has the pid; None
    when `ps` cannot be asked."""
    try:
        p = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=2,
                           env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    except (OSError, subprocess.SubprocessError):
        return None
    out = " ".join(p.stdout.split())
    if out:
        return out
    # no such process: ps answers 1 and says nothing (Linux and the Mac); any other failure is not known
    return "" if p.returncode == 1 and not p.stderr.strip() else None


def pid_domain() -> str:
    """This system's pid space, as Claude Code names it in a live file's `pidDomain`: «darwin» on the Mac; on Linux
    (and WSL) «linux:<machine-id>:<pid namespace>» (read in Claude Code 2.1.326's Linux build)."""
    if sys.platform != "linux":
        return sys.platform
    try:
        with open("/etc/machine-id", encoding="utf-8") as f:
            machine = f.read().strip()
    except OSError:
        machine = ""
    try:
        ns = os.readlink("/proc/self/ns/pid")
    except OSError:
        ns = ""
    return f"linux:{machine}:{ns}"


def alive(j: dict) -> bool:
    """Is the live file's process running? Dead only when that is SHOWN: no process has its pid, or another process
    now has it (its start is not the file's `procStart`). A file this cannot judge counts, so the cap errs on the side
    of fewer turns."""
    try:
        pid = int(j.get("pid"))
    except (TypeError, ValueError):
        return True
    if os.name == "nt" or (j.get("pidDomain") and j.get("pidDomain") != pid_domain()):
        return True                                   # Windows (signal 0 there is a Ctrl+C), or another system's pid
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass                                          # it exists (another user's: EPERM)
    start = " ".join(str(j.get("procStart") or "").split())
    if not start:
        return True
    if start.isdigit():                               # a start in clock ticks (/proc/<pid>/stat field 22)
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            return len(fields) <= 19 or fields[19] == start
        except (OSError, IndexError):
            return True
    now = started(pid)                                # "" (no process) and another start are both «gone»
    return now is None or now == start


def sessions(home: str) -> list[dict]:
    """The sessions of this machine with a live process: their names (the app's id, Claude Code's, the title) and
    whether they are in a turn."""
    out: list[dict] = []
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude")   # where Claude Code keeps them
    for p in glob.glob(os.path.join(config, "sessions", "*.json")):
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(j, dict) and alive(j):
            out.append({"key": str(j.get("hostSessionId") or j.get("sessionId") or p),
                        "names": {str(x) for x in (j.get("hostSessionId"), j.get("sessionId"), j.get("name")) if x},
                        "turn": j.get("status") in MID_TURN})
    return out


def judge(tool: str, given: dict, home: str, cap: int) -> str | None:
    """None when the call may go; else what to say."""
    if not cap or tool not in SENDS + STARTS:
        return None
    if tool in STARTS:
        if str(given.get("initiation") or "") in ("offer", "own_initiative"):
            return None                               # a card: nothing starts until a person starts it
        if str(given.get("target") or "local") not in ("local", "") or given.get("preset") or given.get("host"):
            return None                               # the cloud, another machine (a preset may be one): not judged here
        what = "starts a new session's turn"
        live = sessions(home)
    else:
        if not str(given.get("message") or "").strip():
            return None                               # a subscription (notify_when_idle) or nothing: no turn
        target = str(given.get("to") or given.get("session_id") or "").strip()
        name = re.sub(r"\s*\[[^\]]*\]$", "", target)  # «name [ref]» → name
        live = sessions(home)
        hit = [s for s in live if name in s["names"]]
        if any(s["turn"] for s in hit):
            return None                               # it waits in that session's own turn: nothing new starts
        if tool == "SendMessage" and not hit and not name.startswith("local_"):
            return None                               # «main», a teammate, an agent in this process: not a session here
        if name == "parent":
            return None                               # a report to the session that started this one: its own work
        what = f"starts a turn in {name or 'another session'}"
    now = {s["key"] for s in live if s["turn"]}
    if len(now) < cap:
        return None
    return (f"{len(now)} turns already run on {machine()} (N = {cap}, BINA_CLAUDE_MAX_TURNS) and this call {what}. "
            f"Wait until one of them ends, then send it (the HP starved on ten at once, DGO-2126).")


def machine() -> str:
    """Which machine, said so that the words still name it when they are relayed: the office (its branch) and host."""
    office = office_value("DGO_BRANCH", os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    host = socket.gethostname() or "?"
    return f"{office} ({host})" if office else host


def record(entry: dict) -> None:
    """Every warning and refusal, one JSON line in ~/.claude/turn-cap.jsonl — the machine's own log, which says after a
    day whether they fire only on real waves (the HP refuses only then). Kept under 1 MB; never in the way."""
    try:
        p = os.path.join(os.path.expanduser("~"), ".claude", "turn-cap.jsonl")
        if os.path.exists(p) and os.path.getsize(p) > 1 << 20:
            with open(p, encoding="utf-8", errors="ignore") as f:
                keep = f.readlines()[-2000:]
            with open(p, "w", encoding="utf-8") as f:
                f.writelines(keep)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        tool = str(payload.get("tool_name") or "")
        if tool not in SENDS + STARTS:
            return 0
        root = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
        mode = office_value("DGO_TURN_CAP", root).lower() or "warn"
        if mode == "off":
            return 0
        said = judge(tool, payload.get("tool_input") or {}, os.path.expanduser("~"), cap_of(office_value("BINA_CLAUDE_MAX_TURNS", root)))
    except Exception:                                 # never wedge a session on the guard's own bug
        return 0
    if not said:
        return 0
    given = payload.get("tool_input") or {}
    record({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "mode": mode, "tool": tool,
            "to": str(given.get("to") or given.get("session_id") or given.get("title") or "")[:80],
            "from": str(payload.get("session_id") or "")[:80], "said": said})
    if mode == "refuse":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": f"turn-cap: {said}"}}))
    else:                                             # the person sees the message; the model, the context
        warn = f"turn-cap: {said} (a warning for now: DGO_TURN_CAP=refuse holds it)"
        print(json.dumps({"systemMessage": warn,
                          "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": warn}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
