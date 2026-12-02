#!/bin/bash
# install-rseq-workaround.sh stage|canary|default|status|remove
#
# For ONE kind of host only: Windows-on-ARM64 23H2 (build 22631) running WSL, where tasks stall for
# ever in clear_rseq_cs (see runc-norseq for the measurement and the upstream issues). It makes the
# processes of this office start without glibc's rseq registration, in steps that can each be checked:
#
#   stage    put the wrapper in place and REGISTER it as an extra docker runtime. Nothing uses it yet.
#   canary   run one throw-away container through it and show that the variable arrives and that
#            glibc really registered no rseq (__rseq_size 0), for the first process and for an exec.
#   default  make it dockerd's default runtime, and give dockerd itself the variable (a drop-in for
#            docker.service). Containers CREATED from now on use it; running ones are untouched until
#            they are recreated - that is the caller's job, one service at a time.
#   remove   undo `default` and `stage` in the configuration.
#
# dockerd re-reads `runtimes` and `default-runtime` on SIGHUP (`systemctl reload docker`), so neither
# step restarts the daemon. The drop-in only takes effect at dockerd's next start; with live-restore
# that restart does not touch running containers, but it is still left to the caller.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
WRAP=/usr/local/bin/runc-norseq
DJ=/etc/docker/daemon.json
DROPIN=/etc/systemd/system/docker.service.d/90-norseq.conf
VAR='GLIBC_TUNABLES=glibc.pthread.rseq=0'

edit_daemon() {   # $1 = stage | default | remove
  python3 - "$DJ" "$1" "$WRAP" <<'PY'
import json, os, shutil, sys, time
path, mode, wrap = sys.argv[1:4]
cfg = {}
if os.path.exists(path):
    raw = open(path, encoding="utf-8").read().strip()
    cfg = json.loads(raw) if raw else {}
before = json.dumps(cfg, sort_keys=True)
rts = cfg.setdefault("runtimes", {})
if mode in ("stage", "default"):
    rts["runc-norseq"] = {"path": wrap}
    if mode == "default":
        cfg["default-runtime"] = "runc-norseq"
else:
    rts.pop("runc-norseq", None)
    if cfg.get("default-runtime") == "runc-norseq":
        cfg.pop("default-runtime")
if not cfg.get("runtimes"):
    cfg.pop("runtimes", None)
if json.dumps(cfg, sort_keys=True) == before:
    print("daemon.json already as wanted"); sys.exit(0)
if os.path.exists(path):
    shutil.copy2(path, path + ".bak-" + time.strftime("%Y%m%d-%H%M%S"))
os.makedirs(os.path.dirname(path), exist_ok=True)
tmp = path + ".new"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2); f.write("\n")
os.replace(tmp, path)
print("daemon.json changed:", json.dumps(cfg))
PY
}

status() {
  echo "wrapper:          $([ -x "$WRAP" ] && echo present || echo missing)"
  echo "docker runtimes:  $(docker info --format '{{range $k,$v := .Runtimes}}{{$k}} {{end}}| default={{.DefaultRuntime}}' 2>/dev/null || echo '?')"
  echo "dockerd drop-in:  $([ -f "$DROPIN" ] && echo present || echo missing)   dockerd has the variable: $(tr '\0' '\n' < /proc/"$(pidof dockerd)"/environ 2>/dev/null | grep -c GLIBC_TUNABLES)"
  local with=0 without=0 names=""
  for c in $(docker ps -q 2>/dev/null); do
    if [ "$(docker inspect "$c" --format '{{.HostConfig.Runtime}}')" = runc-norseq ]; then with=$((with+1)); else without=$((without+1)); names="$names $(docker inspect "$c" --format '{{.Name}}' | sed 's#^/##; s/-local$//')"; fi
  done
  echo "containers:       $with on runc-norseq, $without on plain runc${names:+:}$names"
}

case "${1:-status}" in
  stage)
    [ "$(uname -m)" = aarch64 ] || { echo "this workaround is for ARM64 hosts; this is $(uname -m) - nothing done"; exit 1; }
    install -m 755 "$HERE/runc-norseq" "$WRAP" && sed -i 's/\r$//' "$WRAP"
    sh -n "$WRAP" || { echo "wrapper does not parse - nothing done"; rm -f "$WRAP"; exit 1; }
    edit_daemon stage && systemctl reload docker && sleep 2
    status
    ;;
  canary)
    img="${2:-$(docker ps --format '{{.Image}}' | grep -m1 -E 'console|connections|domains' || docker ps --format '{{.Image}}' | head -1)}"
    probe='import os,ctypes
try: n=ctypes.c_uint.in_dll(ctypes.CDLL(None),"__rseq_size").value
except Exception as e: n="n/a ("+type(e).__name__+")"
print("GLIBC_TUNABLES=%s  __rseq_size=%s" % (os.environ.get("GLIBC_TUNABLES"), n))'
    echo "image: $img"
    echo "plain runc, first process:   $(docker run --rm --runtime runc        --entrypoint python3 "$img" -c "$probe" 2>&1 | tail -1)"
    echo "runc-norseq, first process:  $(docker run --rm --runtime runc-norseq --entrypoint python3 "$img" -c "$probe" 2>&1 | tail -1)"
    docker rm -f norseq-canary >/dev/null 2>&1
    docker run -d --name norseq-canary --runtime runc-norseq --entrypoint sleep "$img" 300 >/dev/null 2>&1
    echo "runc-norseq, docker exec:    $(docker exec norseq-canary python3 -c "$probe" 2>&1 | tail -1)"
    echo "runc-norseq, exec exit code: $(docker exec norseq-canary sh -c 'exit 7' >/dev/null 2>&1; echo $?) (expect 7)   stdin through exec: $(echo piped | docker exec -i norseq-canary cat 2>&1)"
    echo "canary runtime as docker sees it: $(docker inspect norseq-canary --format '{{.HostConfig.Runtime}} / running={{.State.Running}}')"
    docker stop -t 2 norseq-canary >/dev/null 2>&1; echo "stop + remove through the wrapper: $(docker rm -f norseq-canary 2>&1 | tail -1)"
    ;;
  default)
    [ -x "$WRAP" ] || { echo "run 'stage' first"; exit 1; }
    mkdir -p "$(dirname "$DROPIN")"
    printf '[Service]\nEnvironment=%s\n' "$VAR" > "$DROPIN"
    systemctl daemon-reload
    edit_daemon default && systemctl reload docker && sleep 2
    status
    echo "next: recreate the containers one service at a time; restart dockerd once (live-restore) so it carries the variable itself."
    ;;
  remove)
    edit_daemon remove && systemctl reload docker
    rm -f "$DROPIN"; systemctl daemon-reload
    echo "removed from the configuration (the wrapper file stays: running containers still name it)."
    status
    ;;
  status) status ;;
  *) echo "usage: $0 stage|canary|default|status|remove"; exit 2 ;;
esac
