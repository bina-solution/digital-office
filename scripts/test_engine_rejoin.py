#!/usr/bin/env python3
"""test_engine_rejoin.py — what the engine stopped while it started is started again, and nothing else is (DGO-4520).

    python3 scripts/test_engine_rejoin.py        (G72 runs it; bash and python3 only)

On 2026-12-28 dockerd crashed on the HP at 00:27:46, was back at 00:28:16, and had stopped the office's 80 containers on
its way up; the office was dark until 11:10. The functions are taken out of lib.sh and follow.sh and run on a played
engine and a played systemd:
- lib.sh `engine_rejoin` (each cycle and each heal of follow.sh, before any lock): a container that finished between the engine's start and the moment it
  was ready is started; one a person stopped before or after, one that runs, a one-shot, and any on a host that cannot
  say when its engine started, are left alone; one that does not start is named, and the rest are started.
- follow.sh `install_engine_heal`: the drop-in that runs the heal after each start of the engine, written once.
- follow.sh `install_engine_keep`: live-restore, so the apps go on running through a crash of the engine: added to the
  engine's file beside its other keys and loaded by a reload; a `false` a person wrote, a swarm and a file that is not
  JSON are left alone; an engine that does not take it gets its file back.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


def function(text, name):
    m = re.search(rf"^{name}\(\) \{{.*?^\}}$", text, re.M | re.S)
    return m.group(0) + "\n" if m else sys.exit(f"FAIL  {name} is not in the script")


LIB = (REPO / "scripts" / "lib.sh").read_text(encoding="utf-8")
FOLLOW = (REPO / "scripts" / "follow.sh").read_text(encoding="utf-8")
CODE = function(LIB, "engine_window") + function(LIB, "engine_rejoin") + function(FOLLOW, "install_engine_heal") \
    + function(FOLLOW, "install_engine_keep")

DOCKER = r"""#!/bin/bash
case "$1" in
  inspect) cat "$T/rows" ;;
  start) echo "START $2" >> "$T/log"; [ ! -f "$T/fails.$2" ] ;;
  info) case "$3" in *Swarm*) echo "$(cat "$T/live") $(cat "$T/swarm")" ;; *) cat "$T/live" ;; esac ;;
  *) exit 1 ;;
esac
"""
SYSTEMCTL = r"""#!/bin/bash
case "$1" in
  show) [ "${TZ:-}" = UTC ] || exit 1   # and no option that one of them refuses
        case "$*" in *--timestamp*) echo "Invalid value: unix." >&2; exit 1 ;; esac
        cat "$T/unit" 2>/dev/null ;;
  list-unit-files) cat "$T/units" 2>/dev/null ;;
  daemon-reload) echo RELOAD >> "$T/log" ;;
  reload) echo "ENGINE-RELOAD $2" >> "$T/log"   # the engine reads its file, unless this one refuses the key
          [ -f "$T/refuses" ] || ! grep -q '"live-restore": true' "$DGO_ENGINE_CONF" || echo true > "$T/live" ;;
  restart|stop) echo "ENGINE-STOPPED" >> "$T/log" ;;
esac
"""
HEAD = r"""set -euo pipefail
c0=""; cy=""; UNIT=dgo-follow
say() { echo "SAY $*" >> "$T/log"; }
sleep() { :; }
_dcx_run() { [ "$*" = "ps -a -q" ] && cut -d' ' -f1 "$T/rows"; }
"""

TEE = r"""#!/bin/bash
[ -f "$T/full" ] && { head -c 9 > "$1"; echo "tee: $1: No space left on device" >&2; exit 1; }
exec /usr/bin/env -i /bin/sh -c 'cat > "$1"' sh "$1"
"""

with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp)
    (t / "bin").mkdir()
    for name, text in (("docker", DOCKER), ("systemctl", SYSTEMCTL), ("tee", TEE)):
        (t / "bin" / name).write_text(text)
        (t / "bin" / name).chmod(0o755)

    def run(call):
        (t / "log").unlink(missing_ok=True)
        r = subprocess.run(["bash", "-c", HEAD + CODE + f'{call}\necho "rc=$?" >> "$T/log"\n'], text=True, capture_output=True,
                           # the caller's own environment beside them: a CI runner's python3 finds its library by LD_LIBRARY_PATH
                           timeout=60, env={**os.environ, "PATH": f"{t}/bin:{os.environ['PATH']}", "T": str(t),
                                            "DGO_DNS_WAIT_DIR": str(t / "d"), "DGO_ENGINE_CONF": str(t / "etc" / "daemon.json")})
        return ((t / "log").read_text() if (t / "log").exists() else "") + r.stderr

    # the engine began to start an hour ago and was ready 28 s later, as that night
    began = int(time.time()) - 3600
    ready = began + 28

    def said(s, zone="UTC"):                              # as systemd 249 (the HP) and 259 (the Dell) print it under TZ=UTC
        return datetime.fromtimestamp(s, timezone.utc).strftime("%a %Y-%m-%d %H:%M:%S ") + zone

    def unit(state="active", a=began, b=ready):
        (t / "unit").write_text(f"ActiveState={state}\nExecMainStartTimestamp={said(a)}\nActiveEnterTimestamp={said(b)}\n")

    def at(s):
        return datetime.fromtimestamp(s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")

    def rows(*cs):
        (t / "rows").write_text("".join(f"{i} /{i}-hp {pol} {st} {at(fin)} {net[0] if net else 'dgo_net'}\n" for i, pol, st, fin, *net in cs))

    unit()
    night = (("redis", "unless-stopped", "exited", began + 7), ("relay", "always", "exited", began + 15),
             ("asleep", "unless-stopped", "exited", began - 7800), ("by-hand", "unless-stopped", "exited", ready + 600),
             ("alive", "unless-stopped", "running", began + 7), ("one-shot", "no", "exited", began + 7))
    rows(*night)
    out = run("engine_rejoin")
    check("what finished while the engine started is started, in its order", re.findall(r"START (\S+)", out) == ["redis", "relay"], out)
    check("…and named", "SAY started again: redis-hp relay-hp" in out and "rc=0" in out, out)
    check("an app stopped before the crash or after it, one that runs and a one-shot are left alone",
          not re.search(r"START (asleep|by-hand|alive|one-shot)", out), out)
    rows(("carry", "unless-stopped", "exited", began + 7, "container:abc"), *night)
    out = run("engine_rejoin")
    check("one that lives in another's network is started after the rest", re.findall(r"START (\S+)", out) == ["redis", "relay", "carry"], out)
    rows(*night)
    (t / "fails.redis").write_text("")
    out = run("engine_rejoin")
    check("one that does not start is named, and the next is started all the same",
          "START relay" in out and "did not start, the next heal tries again: redis-hp" in out and "rc=0" in out, out)
    (t / "fails.redis").unlink()
    rows(*night[2:])
    check("nothing stopped by the engine: nothing said, nothing done", run("engine_rejoin") == "rc=0\n", run("engine_rejoin"))
    rows(*night)
    for why, put in (("an engine that is not up yet", lambda: unit(state="activating")),
                     ("a unit that never started", lambda: (t / "unit").write_text(
                         "ActiveState=active\nExecMainStartTimestamp=\nActiveEnterTimestamp=\n")),
                     ("stamps in another zone", lambda: (t / "unit").write_text(
                         f"ActiveState=active\nExecMainStartTimestamp={said(began, 'IST')}\nActiveEnterTimestamp={said(ready, 'IST')}\n")),
                     ("a host with no systemd", lambda: (t / "unit").unlink())):
        put()
        out = run("engine_rejoin")
        check(f"{why}: nothing is started", out == "rc=0\n", out)

    top = FOLLOW[FOLLOW.index('  ""|--dry-run|heal)'):]
    check("follow asks it before the lock and the heavy slot", 0 < top.index("engine_rejoin") < top.index("flock -n"))

    conf = t / "d" / "30-dgo-follow-heal.conf"
    out = run('install_engine_heal ""')
    check("no engine unit on the host: no drop-in", not conf.exists() and out == "rc=0\n", out)
    (t / "units").write_text("docker.service enabled\n")
    out = run('install_engine_heal ""')
    check("the drop-in starts this office's heal, and never waits for it",
          conf.exists() and "ExecStartPost=-/bin/systemctl --no-block start dgo-follow-heal.service" in conf.read_text() and "RELOAD" in out, out)
    check("…and is written once", "RELOAD" not in run('install_engine_heal ""'))

    engine = t / "etc" / "daemon.json"

    def keep(text=None, live="false", swarm="inactive"):
        (t / "live").write_text(live + "\n")
        (t / "swarm").write_text(swarm + "\n")
        engine.parent.mkdir(exist_ok=True)
        engine.unlink(missing_ok=True)
        if text is not None:
            engine.write_text(text)
        return run('install_engine_keep "" || echo "rc=$?" >> "$T/log"')

    logs = '{"log-driver":"json-file","log-opts":{"max-size":"10m"}}'
    out = keep(logs)
    check("live-restore joins the engine's other keys, by a reload and no restart",
          json.loads(engine.read_text()) == {**json.loads(logs), "live-restore": True}
          and "ENGINE-RELOAD docker.service" in out and "ENGINE-STOPPED" not in out and "go on running" in out, out)
    out = keep()
    check("a host whose engine has no file gets one", json.loads(engine.read_text()) == {"live-restore": True} and "go on running" in out, out)
    for why, kw in (("on already", {"live": "true"}), ("in a swarm, which refuses it", {"swarm": "active"}),
                    ("a person's own `false`", {"text": '{"live-restore": false}'}),
                    ("an engine that does not answer", {"live": ""})):
        text = kw.pop("text", logs)
        out = keep(text, **kw)
        check(f"{why}: the file is left as it was, and the engine is not asked", engine.read_text() == text and out == "rc=0\n", out)
    out = keep("{not json")
    check("a file that is not JSON is said and left as it was", engine.read_text() == "{not json" and "is not JSON" in out and "ENGINE" not in out, out)
    (t / "full").write_text("")
    out = keep(logs)
    check("a full disk leaves the engine its own whole file, and the engine is not asked",
          engine.read_text() == logs and "could not write" in out and "ENGINE" not in out and not engine.with_name("daemon.json.new").exists(), out)
    (t / "full").unlink()
    (t / "refuses").write_text("")
    out = keep(logs)
    check("an engine that did not take it gets its file back, and that is said",
          engine.read_text() == logs and "did not take live-restore" in out and out.count("ENGINE-RELOAD") == 2, out)
    keep()
    check("…and no file where there was none", not engine.exists())

print("\ntest_engine_rejoin: " + (f"{len(FAILS)} FAILED" if FAILS else "all passed"))
sys.exit(1 if FAILS else 0)
