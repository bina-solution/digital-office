#!/usr/bin/env python3
"""exec-guard.py — an agent's `docker exec` into the browser never outlives the one who asked (msg 2975).

THE INCIDENT. 2026-12-03 11:52Z: an agent's `docker exec browser42-browser-… grep …` kept running after the agent's own
command had timed out — docker does not end an exec'd process when its client goes away — and the browser's container
paid for a search nobody was waiting for (msg 2968). The owner (msg 2975): «מה העניין עם הgrep ?? כל דבר כזה חייב
להפתר ברמת המוצר».

THE RULE. A process `docker exec` started is the child of no process in the container: its parent is 0, while docker-init
is PID 1 and everything the container starts itself descends from it (docker-compose.yml `init: true`). Such a session
that runs one of the tools an agent types to LOOK at things (INSPECT: grep, find, du, tail …) anywhere in its tree, and
is older than BROWSER42_EXEC_MAX_S (120 s; 0 = off), is ended: SIGTERM to its whole tree, SIGKILL after
BROWSER42_EXEC_GRACE_S (5 s) to what is left, and one line in the container's log. The product's own execs run python3
(group-manager.py, handoff.py, logins.py, the hooks' probes) and none of those tools, so an `await` that waits a
person's minutes is never touched — and neither is anything the container started itself.

Started by start-browser.sh under `keep`; one pass every BROWSER42_EXEC_GUARD_S (30 s), reading /proc only.
"""
import os
import signal
import sys
import time

# the tools an agent runs to look at a container — never what the product's own execs run (they run python3)
INSPECT = frozenset({
    "grep", "egrep", "fgrep", "zgrep", "rg", "ag", "find", "du", "ls", "tree", "cat", "zcat", "tail", "head", "less",
    "more", "sort", "uniq", "wc", "xargs", "strings", "od", "hexdump", "xxd", "md5sum", "sha256sum", "locate", "watch",
})


def snapshot(proc="/proc"):
    """{pid: (ppid, comm, start_ticks, argv)} of every process now; one that ends while it is read is skipped"""
    out = {}
    for d in os.listdir(proc):
        if not d.isdigit():
            continue
        try:
            with open(os.path.join(proc, d, "stat"), "rb") as f:
                stat = f.read().decode(errors="replace")
            with open(os.path.join(proc, d, "cmdline"), "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        # comm sits in parentheses and may hold spaces or «)»: the fields after the LAST «)» are fixed
        r = stat.rindex(")")
        rest = stat[r + 2:].split()
        out[int(d)] = (int(rest[1]), stat[stat.index("(") + 1:r], int(rest[19]), argv)
    return out


def stale_sessions(procs, uptime_s, hz, max_s, inspect=INSPECT):
    """the exec'd sessions to end: [(root pid, age in s, [every pid of its tree], what it runs)], oldest first"""
    kids = {}
    for pid, (ppid, _comm, _start, _argv) in procs.items():
        kids.setdefault(ppid, []).append(pid)
    out = []
    for pid, (ppid, comm, start, argv) in procs.items():
        if ppid != 0 or pid == 1:
            continue
        if uptime_s - start / hz < max_s:     # its tools are no older than the session itself
            continue
        tree, todo = [], [pid]
        while todo:
            p = todo.pop()
            tree.append(p)
            todo.extend(kids.get(p, []))
        # the age that counts is the inspection tool's OWN (the second reader): a long-lived `docker exec … bash` that
        # runs a quick `ls` this second is not a search nobody waits for — a grep that has run past max_s is
        looking = [procs[p][2] for p in tree if procs[p][1] in inspect]
        age = uptime_s - min(looking) / hz if looking else 0
        if looking and age >= max_s:
            out.append((pid, int(age), tree, " ".join(argv)[:200] or comm))
    return sorted(out, key=lambda s: -s[1])


def running(p, proc="/proc"):
    """the process is there and not a zombie (a zombie is gone: waiting on it only cost the grace and a false «killed»)"""
    try:
        with open(os.path.join(proc, str(p), "stat"), "rb") as f:
            stat = f.read().decode(errors="replace")
        return stat[stat.rindex(")") + 2:][:1] != "Z"
    except (OSError, ValueError):
        return False


def end(tree, grace_s, kill=os.kill, alive=running, sleep=time.sleep):
    """TERM the whole tree, KILL what is still there after grace_s; how many were KILLed"""
    for p in tree:
        try:
            kill(p, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    waited = 0.0
    while waited < grace_s and any(alive(p) for p in tree):
        sleep(0.25)
        waited += 0.25
    killed = 0
    for p in tree:
        if alive(p):
            try:
                kill(p, signal.SIGKILL)
                killed += 1
            except (ProcessLookupError, PermissionError):
                pass
    return killed


def knob(name, default, low):
    """a number from the environment, never below `low`; a value that is no number is the default (a guard that crashed
    on one would be restarted by `keep` every second, and one at 0 s would spin)"""
    try:
        return max(low, float(os.environ.get(name, default)))
    except ValueError:
        return float(default)


def main():
    max_s = knob("BROWSER42_EXEC_MAX_S", "120", 0)
    every = knob("BROWSER42_EXEC_GUARD_S", "30", 1)
    grace = knob("BROWSER42_EXEC_GRACE_S", "5", 0)
    if max_s <= 0:
        print("exec-guard: off (BROWSER42_EXEC_MAX_S=0)", flush=True)
        while True:                       # `keep` starts again whatever exits: an «off» guard stays, asleep
            time.sleep(3600)
    hz = os.sysconf("SC_CLK_TCK")
    print(f"exec-guard: on — an exec'd {'/'.join(sorted(INSPECT)[:4])}… older than {max_s:.0f} s is ended", flush=True)
    while True:
        try:
            with open("/proc/uptime") as f:
                up = float(f.read().split()[0])
            for root, age, tree, what in stale_sessions(snapshot(), up, hz, max_s):
                killed = end(tree, grace)
                print(f"exec-guard: ended «{what}» (pid {root}, {age} s, {len(tree)} process(es), {killed} killed) — "
                      "a docker exec nobody waits for (msg 2975)", flush=True)
        except Exception as e:            # noqa: BLE001 — one bad pass never ends the guard
            print(f"exec-guard: a pass failed: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        time.sleep(every)


if __name__ == "__main__":
    main()
