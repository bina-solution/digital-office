#!/bin/bash
# install-stall-guard.sh [install|status|remove] - run as root inside the office's WSL distro.
#
# The VM of a Windows-on-ARM 23H2 host has a state between "fine" and "frozen" that nothing else
# notices (measured 2026-10-10, 15:18): a task spins for ever in the kernel (the rseq stall, see
# scripts/wsl/runc-norseq), two of six CPUs are gone, the edge still answers on the others - and
# the WireGuard tunnel to the other office is dead: the handshake keeps succeeding, every TCP
# connection through the tunnel times out, and this end's interface sends nothing but
# handshake-sized packets. The tiles this office serves to the other one are dead for as long as
# it lasts. It lasted 25 minutes; the Windows watchdog saw a healthy office the whole time.
#
# The guard looks for exactly those two signatures, twice a minute:
#   spin  a userland thread that spent (nearly) a whole CPU IN THE KERNEL since the last look, next
#         to none of it in its own code, without once giving the CPU up by itself - six looks in a
#         row (3 minutes). A busy program does not look like that: it runs its own code, or sleeps
#         on the disk.
#   link  the tunnel has a fresh handshake, a TCP connection to the peer office through it times
#         out, AND this end's tunnel interface did not even send the attempt - eight looks (two in
#         a row that are not "dead" end the streak). When the attempt DID leave this machine and
#         only the answer is missing, the fault is on the path or on the peer; that is reported as
#         "dead-remote" and never counted: restarting this VM cannot cure the other office.
# and writes what it sees to /run/office-stall.json - the spin verdict BEFORE the tunnel is probed,
# so a probe that hangs cannot hide it. `office-stall-check` turns the report into an exit code
# for the Windows watchdog (scripts/windows/office-keep-awake.ps1): 3 = spinning task, 4 = dead
# tunnel alone, 5 = no fresh report, 0 = clean. The watchdog restarts the VM - the only cure - on
# 3, and at most once on 4. The guard itself changes nothing.
#
# The guard is a victim of the very stall it watches for like any other process, so its unit
# starts it (and everything it starts) without glibc's rseq registration, never waits for a child
# that will not die, and is stopped by killing only its main process.
set -uo pipefail
BIN=/usr/local/bin/office-stall-guard
CHK=/usr/local/bin/office-stall-check
UNIT=/etc/systemd/system/office-stall-guard.service

case "${1:-install}" in
  install)
    TMP=$(mktemp -d /var/tmp/stall-guard.XXXX)
    cat > "$TMP/guard" <<'PY'
#!/usr/bin/env python3
"""office-stall-guard - see scripts/wsl/install-stall-guard.sh in the office checkout."""
import json, os, subprocess, time

STATE = "/run/office-stall.json"
EVERY = 30
HZ = os.sysconf("SC_CLK_TCK")
SPIN_LOOKS, LINK_LOOKS = 6, 8
PF_KTHREAD = 0x00200000


def tasks():
    """tid -> (comm, utime, stime, pid) for every userland thread."""
    out = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            tids = os.listdir(f"/proc/{pid}/task")
        except OSError:
            continue
        for tid in tids:
            try:
                with open(f"/proc/{pid}/task/{tid}/stat", errors="replace") as f:
                    s = f.read()
                r = s.rindex(")")
                f_ = s[r + 2:].split()
                if int(f_[6]) & PF_KTHREAD:
                    break
                out[tid] = (s[s.index("(") + 1:r], int(f_[11]), int(f_[12]), pid)
            except (OSError, ValueError, IndexError):
                continue
    return out


def gave_up_cpu(pid, tid):
    """How often the thread has left the CPU of its own accord (slept, waited). -1 = unreadable."""
    try:
        with open(f"/proc/{pid}/task/{tid}/status", errors="replace") as f:
            for line in f:
                if line.startswith("voluntary_ctxt_switches:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return -1


def tunnel_pid():
    """PID (as this VM sees it) of the tunnel container's first process - and only that: it must
    be PID 1 of its own PID namespace and its command line must be the tunnel's entrypoint."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                if b"tunnel-entrypoint.sh" not in f.read():
                    continue
            with open(f"/proc/{pid}/status", errors="replace") as f:
                ns = [l.split() for l in f if l.startswith("NSpid:")]
            if ns and len(ns[0]) >= 3 and ns[0][-1] == "1":
                return pid
        except OSError:
            pass
    return None


# Runs inside the tunnel container's network (and mount) namespace. Order matters: the connection
# is attempted FIRST and the handshake read AFTER it, so "fresh" is judged at the moment that counts.
PROBE = r"""
import socket, subprocess, sys, time
def wg(what):
    try: return subprocess.run(["wg", "show", "all", what], capture_output=True, text=True, timeout=8).stdout.split()
    except Exception: return []
ips = wg("allowed-ips")
peer = next((x.split("/")[0] for x in ips if x.endswith("/32")), "")
if not peer: print("idle"); sys.exit(0)
def sent():
    t = wg("transfer")
    return int(t[3]) if len(t) >= 4 and t[3].isdigit() else -1
tx0 = sent()
s = socket.socket(); s.settimeout(6); res = "dead"
try: s.connect((peer, 8983)); res = "alive"
except socket.timeout: res = "dead"
except OSError as e: res = "alive" if getattr(e, "errno", 0) == 111 else "dead"
finally: s.close()
if res == "alive": print("alive"); sys.exit(0)
hs = wg("latest-handshakes")
age = time.time() - int(hs[2]) if len(hs) >= 3 and hs[2].isdigit() and int(hs[2]) else 1e9
if age < 0 or age > 180: print("idle"); sys.exit(0)
tx1 = sent()
# three SYNs in six seconds are ~276 bytes on the wire. Fewer than two of them left this machine:
# the trouble is HERE. They left and nothing came back: it is on the path or at the peer.
print("dead" if tx0 < 0 or tx1 < 0 or tx1 - tx0 < 184 else "dead-remote")
"""

_abandoned = []


def link_state():
    pid = tunnel_pid()
    if not pid:
        return "none"
    if any(p.poll() is None for p in _abandoned):
        return "unknown"          # an earlier probe never died; do not pile another one on it
    del _abandoned[:]
    try:
        # -m as well as -n: `wg` and its python live in the tunnel container's image, not in the VM
        p = subprocess.Popen(["nsenter", "-t", pid, "-n", "-m", "python3", "-c", PROBE],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    except Exception:
        return "unknown"
    try:
        out, _ = p.communicate(timeout=30)
        return (out.strip().splitlines() or ["unknown"])[-1]
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _abandoned.append(p)  # will not die (the stall does that to tasks): leave it, never wait
        return "unknown"
    except Exception:
        return "unknown"


def write(doc):
    try:
        with open(STATE + ".new", "w") as f:
            json.dump(doc, f)
        os.replace(STATE + ".new", STATE)
    except OSError:
        pass


def main():
    prev, prev_at = tasks(), time.monotonic()
    spin = {}                  # tid -> looks in a row
    yields = {}                # tid -> voluntary context switches at the previous look
    link, not_dead, ls = 0, 0, "none"
    while True:
        time.sleep(EVERY)
        now, cur = time.monotonic(), tasks()
        wall = max(1.0, now - prev_at) * HZ
        seen, ynow = {}, {}
        for tid, (comm, ut, st, pid) in cur.items():
            if tid not in prev:
                continue
            dk, du = st - prev[tid][2], ut - prev[tid][1]
            if dk >= 0.9 * wall and du <= 0.05 * wall:
                y = gave_up_cpu(pid, tid)
                ynow[tid] = y
                if tid in yields and y >= 0 and yields[tid] >= 0 and y - yields[tid] > 5:
                    continue       # it sleeps and comes back: a worker, not a stuck task
                seen[tid] = spin.get(tid, 0) + 1
        spin, yields = seen, ynow
        worst = max(spin.values(), default=0)
        who = sorted({cur[t][0] for t in spin if spin[t] == worst}) if spin else []

        def report():
            why = []
            if worst >= SPIN_LOOKS:
                why.append("a task spins in the kernel for %d min: %s" % (worst * EVERY // 60, ", ".join(who)))
            if link >= LINK_LOOKS:
                why.append("the tunnel handshakes but this end sends nothing for %d min" % (link * EVERY // 60))
            kind = "spin" if worst >= SPIN_LOOKS else ("link" if link >= LINK_LOOKS else "")
            write({"at": int(time.time()), "spin": worst, "spin_who": who, "link": link, "link_state": ls,
                   "stalled": bool(why), "kind": kind, "why": "; ".join(why)})

        report()                   # the spin verdict is on disk before the tunnel is touched
        ls = link_state()
        if ls == "dead":
            link, not_dead = link + 1, 0
        else:
            not_dead += 1
            if not_dead >= 2 or ls == "alive":
                link = 0
        report()
        prev, prev_at = cur, now


if __name__ == "__main__":
    main()
PY
    cat > "$TMP/check" <<'SH'
#!/bin/sh
# office-stall-check - the guard's verdict as an exit code, for the Windows watchdog:
#   3  a task has been spinning in the kernel for minutes (this VM's own trouble)
#   4  the tunnel handshakes but this end sends nothing, and nothing spins
#   5  no fresh report (guard not running, or its report is older than 150 s) - unknown
#   0  clean; one line on stdout says what the guard last saw
export GLIBC_TUNABLES=glibc.pthread.rseq=0
f=/run/office-stall.json
[ -s "$f" ] || exit 5
python3 - "$f" <<'PY'
import json, sys, time
try: d = json.load(open(sys.argv[1]))
except Exception: sys.exit(5)
if not 0 <= time.time() - d.get("at", 0) <= 150: sys.exit(5)
if d.get("stalled"):
    print(d.get("why", "")); sys.exit(3 if d.get("kind") == "spin" else 4)
print("ok link=%s spin=%s" % (d.get("link_state"), d.get("spin")))
PY
SH
    # compile the NEW file somewhere else first; the live one is replaced only when it is good
    PYTHONDONTWRITEBYTECODE=1 python3 -c "import sys; compile(open(sys.argv[1]).read(), sys.argv[1], 'exec')" "$TMP/guard" \
      || { echo "guard does not compile - nothing installed"; rm -f "$TMP/guard" "$TMP/check"; rmdir "$TMP"; exit 1; }
    sh -n "$TMP/check" || { echo "check does not parse - nothing installed"; rm -f "$TMP/guard" "$TMP/check"; rmdir "$TMP"; exit 1; }
    install -m 755 "$TMP/guard" "$BIN" && install -m 755 "$TMP/check" "$CHK"
    rm -f "$TMP/guard" "$TMP/check"; rmdir "$TMP"
    cat > "$UNIT" <<EOF
[Unit]
Description=Digital Office: notices the half-frozen VM (kernel-spinning task, tunnel that sends nothing)
After=docker.service

[Service]
ExecStart=$BIN
# the guard and every child it starts run without glibc's rseq registration: the stall it watches
# for is in the kernel's rseq path, and a guard caught in it reports nothing
Environment=GLIBC_TUNABLES=glibc.pthread.rseq=0
Environment=PYTHONDONTWRITEBYTECODE=1
Restart=always
RestartSec=10
Nice=-5
# stop = kill the main process only; a probe child that will not die must not block a restart
KillMode=process
TimeoutStopSec=15

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload && systemctl enable office-stall-guard.service >/dev/null 2>&1
    systemctl restart office-stall-guard.service
    sleep 2; systemctl is-active office-stall-guard.service
    ;;
  status)
    echo "service: $(systemctl is-active office-stall-guard.service 2>/dev/null)   since: $(systemctl show office-stall-guard.service -p ActiveEnterTimestamp --value 2>/dev/null)"
    echo "rseq off for the guard: $(tr '\0' '\n' < /proc/"$(systemctl show office-stall-guard.service -p MainPID --value)"/environ 2>/dev/null | grep -c GLIBC_TUNABLES)"
    echo "report:  $(cat /run/office-stall.json 2>/dev/null || echo none yet)"
    "$CHK"; echo "check exit code: $?"
    ;;
  remove)
    systemctl disable --now office-stall-guard.service >/dev/null 2>&1
    rm -f "$UNIT" "$BIN" "$CHK" /run/office-stall.json; systemctl daemon-reload
    echo removed
    ;;
  *) echo "usage: $0 install|status|remove"; exit 2 ;;
esac
