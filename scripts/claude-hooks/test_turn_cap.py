#!/usr/bin/env python3
"""test_turn_cap — the turn-cap hook judges a call that would start another session's turn (DGO-2126).

    python3 scripts/claude-hooks/test_turn_cap.py

The hook runs as the harness runs it (JSON on stdin), over a fake HOME whose live files say which sessions are in a
turn, and a fake office whose .env sets the cap and the mode; its verdict is read back. The live files carry
`procStart` as Claude Code writes it (`LC_ALL=C TZ=UTC ps -o lstart= -p <pid>`): this test's own process, with its
real start, stands in for a live `claude`; the same pid with another start for a pid reused after the memory killer;
a pid nobody has for a process that is gone.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOOK = Path(__file__).resolve().with_name("turn-cap.py")
FAIL: list[str] = []
MADE: list[str] = []
ME = os.getpid()
MY_START = " ".join(subprocess.run(["ps", "-o", "lstart=", "-p", str(ME)], capture_output=True, text=True,
                                   env={**os.environ, "LC_ALL": "C", "TZ": "UTC"}).stdout.split())
assert MY_START, "ps -o lstart= gives this process's start"


def gone_pid() -> int:
    pid = 4194000
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid
        except OSError:
            pass
        pid -= 1


def office(running: list[str], dead: list[str] = (), reused: list[str] = (), env_lines: str = "",
           idle: dict | None = None, other_domain: list[str] = ()) -> tuple[str, str]:
    """(home, office root): `running` sessions in a turn by a live process; `dead` ones whose process is gone;
    `reused` ones whose pid another process now has; `idle`: name → id of sessions alive and not in a turn."""
    home, root = tempfile.mkdtemp(), tempfile.mkdtemp()
    MADE.extend([home, root])
    live = Path(home, ".claude", "sessions")
    live.mkdir(parents=True)
    n = 1000
    for sid in running:
        n += 1
        (live / f"{n}.json").write_text(json.dumps({"hostSessionId": sid, "status": "busy", "pid": ME, "procStart": MY_START, "name": f"name of {sid}"}))
    for sid in dead:
        n += 1
        (live / f"{n}.json").write_text(json.dumps({"hostSessionId": sid, "status": "busy", "pid": gone_pid(), "procStart": "Mon Jan  5 01:02:03 2026"}))
    for sid in reused:
        n += 1
        (live / f"{n}.json").write_text(json.dumps({"hostSessionId": sid, "status": "busy", "pid": ME, "procStart": "Mon Jan  5 01:02:03 2026"}))
    for sid in other_domain:                          # a pid of another system's processes: it cannot be judged here
        n += 1
        (live / f"{n}.json").write_text(json.dumps({"hostSessionId": sid, "status": "busy", "pid": gone_pid(), "pidDomain": "win32",
                                                    "procStart": "Mon Jan  5 01:02:03 2026"}))
    for name, sid in (idle or {"idle one": "local_idle"}).items():
        n += 1
        (live / f"{n}.json").write_text(json.dumps({"hostSessionId": sid, "status": "idle", "pid": ME, "procStart": MY_START, "name": name}))
    Path(root, ".env").write_text(env_lines)
    return home, root


def verdict(tool: str, given: dict, home: str, root: str, path: str | None = None) -> tuple[str, str]:
    """('deny' | 'warn' | 'allow', what the hook said — to the model). `path`: a folder put first on PATH."""
    env = {k: v for k, v in os.environ.items() if k not in ("BINA_CLAUDE_MAX_TURNS", "DGO_TURN_CAP", "CLAUDE_CONFIG_DIR")}
    env.update(HOME=home, CLAUDE_PROJECT_DIR=root)
    if path:
        env["PATH"] = path + os.pathsep + env.get("PATH", "")
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps({"tool_name": tool, "tool_input": given}),
                       capture_output=True, text=True, env=env)
    out = p.stdout.strip()
    if not out:
        return "allow", ""
    doc = json.loads(out)
    hso = doc.get("hookSpecificOutput") or {}
    if hso.get("permissionDecision") == "deny":
        return "deny", hso.get("permissionDecisionReason", "")
    return "warn", hso.get("additionalContext", "")              # what the model reads (the person: systemMessage)


def check(name: str, got: tuple[str, str], want: str, says: str = "") -> None:
    if got[0] != want or (says and says not in got[1]):
        FAIL.append(f"{name}: got {got}, want {want}" + (f" saying {says!r}" if says else ""))
        print("FAIL", name)
    else:
        print("ok  ", name)


SEND = "mcp__ccd_session_mgmt__send_message"
START = "mcp__ccd_session__start_session"
HAND = "mcp__ccd_session__hand_off_to_session"
FOUR = ["local_a", "local_b", "local_c", "local_d"]
MSG = {"session_id": "local_idle", "message": "x"}

try:
    h, r = office(FOUR[:3])
    check("under the cap: a message to an idle session goes", verdict(SEND, MSG, h, r), "allow")

    h, r = office(FOUR)
    check("at the cap: a message that would start a turn is warned of — the model reads it (stage one)",
          verdict(SEND, MSG, h, r), "warn", "4 turns already run")
    check("…by its `to` too", verdict(SEND, {"to": "local_idle", "message": "x"}, h, r), "warn")
    check("…the generic SendMessage, to a session's id", verdict("SendMessage", {"to": "local_idle", "message": "x"}, h, r), "warn")
    check("…to an idle session by its name", verdict("SendMessage", {"to": "idle one", "message": "x"}, h, r), "warn")
    check("…to a session with no process now (its id)", verdict(SEND, {"session_id": "local_sleeping", "message": "x"}, h, r), "warn")
    check("at the cap: a message to a session in its own turn starts nothing — it goes",
          verdict(SEND, {"session_id": "local_b", "message": "x"}, h, r), "allow")
    check("…addressed by that session's name, with a [ref]", verdict("SendMessage", {"to": "name of local_b [3fa9c1]", "message": "x"}, h, r), "allow")
    check("a subscription with no message starts nothing", verdict("SendMessage", {"to": "local_idle", "notify_when_idle": True}, h, r), "allow")
    check("«main», a teammate or an agent of this process is not a session here", verdict("SendMessage", {"to": "main", "message": "x"}, h, r), "allow")
    check("at the cap: a session started now is warned of", verdict(START, {"initiation": "user_asked", "title": "t"}, h, r), "warn")
    check("…and a hand-off (it starts a fork's turn)", verdict(HAND, {"title": "t", "remaining_plan": "p"}, h, r), "warn")
    check("a card a person may start later goes", verdict(START, {"initiation": "own_initiative", "title": "t"}, h, r), "allow")
    check("a session started in the cloud is not this machine's", verdict(START, {"initiation": "user_asked", "target": "cloud"}, h, r), "allow")
    check("another tool is not this hook's", verdict("Bash", {"command": "true"}, h, r), "allow")

    h, r = office(FOUR, env_lines="DGO_TURN_CAP=refuse\n")
    check("refuse: at the cap the call is refused, with the reason", verdict(SEND, MSG, h, r), "deny", "Wait until one of them ends")

    h, r = office(FOUR[:3], dead=["local_ghost"], reused=["local_reborn"], env_lines="DGO_TURN_CAP=refuse\n")
    check("a busy file whose process is gone, or whose pid another process has, holds no slot", verdict(SEND, MSG, h, r), "allow")

    h, r = office(FOUR)
    check("a report to the session that started this one («parent») is its own work: not judged",
          verdict(SEND, {"session_id": "parent", "message": "x"}, h, r), "allow")
    check("a message to a session by a name no live file has (no process now) starts a turn: warned of",
          verdict(SEND, {"session_id": "lane-7", "message": "x"}, h, r), "warn")
    check("a scheduled task run now starts a session here: warned of",
          verdict("mcp__scheduled-tasks__run_scheduled_task", {"taskId": "t1"}, h, r), "warn")
    check("a session started with a preset may run elsewhere: not judged",
          verdict(START, {"initiation": "user_asked", "preset": "devbox"}, h, r), "allow")

    h, r = office(FOUR[:3], other_domain=["local_from_windows"])
    check("a file of another system's pids cannot be judged: it counts (the cap errs on fewer turns)",
          verdict(SEND, MSG, h, r), "warn")

    # this system's own pidDomain, built as Claude Code writes it: judged like a file with none
    if sys.platform == "linux":
        try:
            machine_id = open("/etc/machine-id", encoding="utf-8").read().strip()
        except OSError:
            machine_id = ""
        OWN_DOMAIN = f"linux:{machine_id}:{os.readlink('/proc/self/ns/pid')}"
    else:
        OWN_DOMAIN = sys.platform
    h, r = office(FOUR[:3], env_lines="DGO_TURN_CAP=refuse\n")
    live = Path(h, ".claude", "sessions")
    (live / "9001.json").write_text(json.dumps({"hostSessionId": "local_dead_here", "status": "busy", "pid": gone_pid(),
                                                "pidDomain": OWN_DOMAIN, "procStart": "Mon Jan  5 01:02:03 2026"}))
    check(f"a file of this system's own domain ({OWN_DOMAIN[:24]}…) is judged: its gone process holds no slot",
          verdict(SEND, MSG, h, r), "allow")
    (live / "9002.json").write_text(json.dumps({"hostSessionId": "local_other_linux", "status": "busy", "pid": gone_pid(),
                                                "pidDomain": "linux:0123456789abcdef:pid:[4026531836]",
                                                "procStart": "Mon Jan  5 01:02:03 2026"}))
    check("…one of another Linux system's (another machine-id or namespace) is not: it counts",
          verdict(SEND, MSG, h, r), "deny")

    failing = tempfile.mkdtemp()
    MADE.append(failing)
    Path(failing, "ps").write_text("#!/bin/sh\necho 'ps: something went wrong' >&2\nexit 1\n")
    os.chmod(Path(failing, "ps"), 0o755)
    h, r = office(FOUR[:3], reused=["local_maybe"])
    check("ps failing for its own reason says nothing: the process is not known, so it counts — never «gone»",
          verdict(SEND, MSG, h, r, path=failing), "warn")
    check("…while a ps that answers shows that pid is now another process's: gone, it holds no slot",
          verdict(SEND, MSG, h, r), "allow")

    h, r = office(FOUR[:2], env_lines="BINA_CLAUDE_MAX_TURNS=2\nDGO_TURN_CAP=refuse\n")
    check("the office's own cap is read from its .env", verdict(SEND, MSG, h, r), "deny", "N = 2")

    h, r = office(FOUR, env_lines="DGO_BRANCH=test-dgo\n")
    check("the warning names the count, N and the machine — words that still say where when relayed",
          verdict(SEND, MSG, h, r), "warn", "4 turns already run on test-dgo (")
    logged = [json.loads(x) for x in Path(h, ".claude", "turn-cap.jsonl").read_text().splitlines()]
    check("…and it is one line of the machine's own log (a day of them decides refuse)",
          ("allow" if len(logged) == 1 and logged[0]["mode"] == "warn" and logged[0]["to"] == "local_idle" else "other", ""), "allow")

    h, r = office(FOUR + ["local_e", "local_f"], env_lines="BINA_CLAUDE_MAX_TURNS=0\nDGO_TURN_CAP=refuse\n")
    check("cap 0: no cap", verdict(SEND, MSG, h, r), "allow")

    h, r = office(FOUR, env_lines="DGO_TURN_CAP=off\n")
    check("off: nothing is judged", verdict(SEND, MSG, h, r), "allow")

    h, r = office(FOUR, env_lines="DGO_TURN_CAP=refuse\n")
    p = subprocess.run([sys.executable, str(HOOK)], input="{not json", capture_output=True, text=True,
                       env={**os.environ, "HOME": h, "CLAUDE_PROJECT_DIR": r})
    check("what it cannot read lets the call go (it never wedges a session)",
          ("allow" if not p.stdout.strip() and p.returncode == 0 else "other", ""), "allow")
finally:
    for d in MADE:
        shutil.rmtree(d, ignore_errors=True)

print(f"{'FAILED ' + str(len(FAIL)) if FAIL else 'PASS'}")
sys.exit(1 if FAIL else 0)
