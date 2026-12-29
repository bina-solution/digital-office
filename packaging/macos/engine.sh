#!/usr/bin/env bash
# engine.sh — the PROJECT ENGINE on macOS: start/stop/inspect the Lima/vz guest that runs Docker 28.
#
#   ./dgo engine start        boot the engine (first run: fetch Lima, download the guest image,
#                              install Docker CE 28.5.2 pinned — ~5 min on a normal line)
#   ./dgo engine stop         stop the guest (images/volumes/containers persist on its disk)
#   ./dgo engine status       one line: Running / Stopped / not created
#   ./dgo engine shell [cmd]  a root shell in the guest, cwd = this repo
#   ./dgo engine socket       print the host-side path of the engine's docker socket
#   ./dgo engine doctor       versions, sizing, paths, and whether the pair tunnel's UDP port is
#                              forwarded — what to paste into an issue
#   ./dgo engine forwards [status|--apply]   the pair tunnel's UDP forward: is this office dialable,
#                              and apply the template's rule to an engine created without it
#                              (STOPS the office and boots it again — run it from the Mac itself)
#   ./dgo engine provision [--apply]   engine.yaml's provision blocks this engine was made without; --apply
#                              runs the ones marked `# bbox: live-apply` in the running guest (start does too)
#   ./dgo engine power [status|start|stop]   the Mac-side keep-awake agent (policy: console settings)
#   ./dgo engine health       one line: is the guest's systemd (PID 1) alive, or frozen so nothing can start, or
#                              alive over a home share that stalled (tasks pile up in D waiting on it)
#   ./dgo engine recover [--force]   boot a FROZEN engine again: dockerd stopped gently, the disk synced, the VM
#                              stopped and started (the power agent does this by itself; --force: any engine)
#   ./dgo engine freeze-for-recovery   a STALLED engine's systemd frozen on purpose (kill -ABRT 1), so `recover`
#                              boots it (the power agent does this by itself)
#   ./dgo engine destroy --force   delete the guest and EVERYTHING in it (images, volumes)
#
# `./dgo <anything else>` on macOS is handed here as `engine.sh exec -- ./dgo …` by dgo itself
# and runs INSIDE the guest as root, cwd = the same repo path — the exact shape of dgo.cmd → WSL
# on Windows. One checkout, one engine, no Docker Desktop.
#
# Everything this creates lives under ~/.bbox/macos (Lima binaries + LIMA_HOME with the VM disk);
# nothing is written outside it or the repo, and no step needs admin.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${HERE}/../.." && pwd)"
TEMPLATE="${HERE}/engine.yaml"

BBOX_MACOS_HOME="${BBOX_MACOS_HOME:-${HOME}/.bbox/macos}"
# A private LIMA_HOME: the user's own Lima/Colima instances (if any) are never listed, touched or
# confused with ours, and `rm -rf ~/.bbox/macos` removes the whole engine in one go.
export LIMA_HOME="${LIMA_HOME:-${BBOX_MACOS_HOME}/lima}"
INSTANCE="${BBOX_VM_NAME:-bbox}"

c1=$'\033[36m'; cg=$'\033[32m'; cy=$'\033[33m'; cr=$'\033[31m'; c0=$'\033[0m'
say() { echo "${c1}[dgo engine]${c0} $*"; }
ok()  { echo "  ${cg}ok${c0}   $*"; }
die() { echo "${cr}[dgo engine] error:${c0} $*" >&2; exit 1; }

[ "$(uname -s)" = Darwin ] || die "this is the macOS engine; on Linux/WSL dgo talks to dockerd directly"

LIMACTL=""
ensure_runtime() {
  bash "${HERE}/fetch-runtime.sh" >&2
  LIMACTL="$(bash "${HERE}/fetch-runtime.sh" --print)"
  [ -x "${LIMACTL}" ] || die "limactl not found at ${LIMACTL}"
}
lima() { "${LIMACTL}" "$@"; }

# ── sizing ───────────────────────────────────────────────────────────────────────────────────
# The guest is the docker host, so its memory is what platform/profiles/perf-profiles.yml
# measures (`requires.mem`), exactly as the WSL VM is on Windows. The floor profile (ci-small)
# needs 5 GiB, so on an 8 GB Mac the guest gets 5 and macOS keeps 3 — tight, and deliberate: the
# alternative is a guest that satisfies no profile at all. Larger hosts hand over 60%, capped.
# Override any of these with BBOX_VM_MEM (GiB), BBOX_VM_CPUS, BBOX_VM_DISK (GiB) — in the environment, or
# DECLARED in the office's .env, which is where a size belongs: "tight, and deliberate" assumed a Mac doing
# nothing else, and the owner's command-center Mac (Claude Desktop + Chrome, ~9 GB of their own) kept a 5 GiB
# guest in macOS's swap — the guest stalled on page-ins and read load 60–120 while the Mac sat 68% idle (2026-11-02,
# issues/the-macbook-runs-14-gb-on-8-gb-and-its-engine-stalls.yaml).
host_mem_gib() { echo $(( $(sysctl -n hw.memsize) / 1073741824 )); }
# A declared size is a plain number (GiB may be fractional); anything else ("3GiB", "3 # small") is said on stderr
# — these run inside $(…) — and ignored, so the engine is never created or edited with a value lima refuses.
declared_num() {   # <NAME> → its value if it is a number, else nothing
  local v="${!1:-$(env_value "$1")}"
  [ -z "${v}" ] && return 0
  if printf '%s' "${v}" | grep -Eq '^[0-9]+(\.[0-9]+)?$'; then printf '%s' "${v}"
  else echo "[dgo engine] ${1}=${v} is not a number — ignored (the default size applies)" >&2; fi
}
declared_mem()  { declared_num BBOX_VM_MEM; }
declared_cpus() { declared_num BBOX_VM_CPUS; }
vm_mem()  { local d; d="$(declared_mem)"; if [ -n "${d}" ]; then echo "${d}"; else local h; h="$(host_mem_gib)"; if [ "${h}" -le 8 ]; then echo 5; else local m=$(( h * 60 / 100 )); [ "${m}" -gt 12 ] && m=12; echo "${m}"; fi; fi; }
vm_cpus() { local d; d="$(declared_cpus)"; if [ -n "${d}" ]; then echo "${d}"; else local n; n="$(sysctl -n hw.ncpu)"; [ "${n}" -gt 4 ] && n=4; echo "${n}"; fi; }
vm_disk() { echo "${BBOX_VM_DISK:-60}"; }

# Rosetta lets the guest run linux/amd64 images that have no arm64 build. It is Apple's, not
# ours to ship, and installing it is an admin step (`softwareupdate --install-rosetta`). So: use
# it when present, say so when absent, never require it.
rosetta_flags() {
  if [ -f /Library/Apple/usr/share/rosetta/rosetta ] && arch -x86_64 /usr/bin/true 2>/dev/null; then
    printf '%s' "--set=.vmOpts.vz.rosetta.enabled=true | .vmOpts.vz.rosetta.binfmt=true"
  fi
}

state() {   # Running | Stopped | Broken | … | "" (not created)
  lima list --format '{{.Name}} {{.Status}}' 2>/dev/null | awk -v n="${INSTANCE}" '$1==n {print $2}'
}

# An engine keeps the size it was CREATED with: `lima start` of a stopped instance takes no --memory/--cpus.
# A size the office declares (BBOX_VM_MEM / BBOX_VM_CPUS, .env or environment) is applied here, while the
# engine is stopped. Never fatal: if the edit fails, say so and start at the old size.
resize_if_declared() {
  local mem cpus cur
  mem="$(declared_mem)"; cpus="$(declared_cpus)"
  [ -n "${mem}${cpus}" ] || return 0
  cur="$(lima list --format '{{.Name}} {{.CPUs}} {{.Memory}}' 2>/dev/null | awk -v n="${INSTANCE}" '$1==n {printf "%s %g", $2, $3/1073741824}')" || cur=""
  if [ "${cur}" = "${cpus:-${cur%% *}} ${mem:-${cur##* }}" ]; then return 0; fi
  say "resizing the engine to the declared size: ${cpus:-${cur%% *}} cpus / ${mem:-${cur##* }} GiB (was ${cur%% *} cpus / ${cur##* } GiB)"
  # shellcheck disable=SC2086
  lima edit --tty=false ${cpus:+--cpus="${cpus}"} ${mem:+--memory="${mem}"} "${INSTANCE}" \
    || say "${cy}the engine could not be resized (${LIMACTL} edit ${INSTANCE}); starting it at its old size${c0}"
}
host_socket() { printf '%s/%s/sock/docker.sock\n' "${LIMA_HOME}" "${INSTANCE}"; }

cmd_start() {
  ensure_runtime
  local st; st="$(state)"
  case "${st}" in
    Running) ok "engine already running"; provision_converge || true; return 0 ;;
    "")
      say "creating the engine: Ubuntu 24.04 + Docker 28.5.2, $(vm_cpus) cpus / $(vm_mem) GiB / $(vm_disk) GiB disk (host has $(sysctl -n hw.ncpu) cores, $(host_mem_gib) GiB)"
      local rs; rs="$(rosetta_flags)"
      [ -n "${rs}" ] && ok "Rosetta present — amd64 images will run too" || say "${cy}Rosetta not installed — only arm64 images will run (optional: softwareupdate --install-rosetta)${c0}"
      # --mount "$HOME:w": the repo is under the user's home and must appear at the SAME path in
      # the guest (compose bind-mounts ${REPO_ROOT}/… and dockerd resolves them in-guest). Mounting
      # the home, not the repo, also sidesteps a checkout directory with spaces/non-ASCII in its
      # name — the mount point is then a plain path and the checkout is just a subdirectory of it.
      case "${REPO_ROOT}" in "${HOME}"/*) ;; *) die "the repo must live under ${HOME} to be visible in the guest (it is at ${REPO_ROOT})" ;; esac
      # shellcheck disable=SC2086
      lima start --name="${INSTANCE}" --tty=false \
        --cpus="$(vm_cpus)" --memory="$(vm_mem)" --disk="$(vm_disk)" \
        --mount="${HOME}:w" ${rs:+"${rs}"} "${TEMPLATE}" \
        || die "the engine did not come up. Diagnose: ${LIMACTL} --debug start ${INSTANCE}   (LIMA_HOME=${LIMA_HOME})" ;;
    *)
      # only a Stopped engine is edited: a Broken or Starting one may be another process's boot in progress
      [ "${st}" = Stopped ] && resize_if_declared
      say "starting the engine (${st})…"
      # An engine made before a probe fix keeps the old probe (its lima.yaml is the one it was created with): this
      # Mac's still formats `docker version` with Go-template braces that Lima renders to «<no value>», so the probe
      # never passes and `limactl start` waits its full 10 minutes for a «running» it never sends, while the VM runs
      # and dockerd answers (2026-11-17 22:02–22:12 +03, DGO-1964). The engine's readiness is dockerd answering,
      # asked right below; a running VM whose start did not report ready goes on to that question, after 4 minutes.
      lima start --tty=false --timeout=4m "${INSTANCE}" || {
        [ "$(state)" = Running ] || die "the engine did not start. Diagnose: ${LIMACTL} --debug start ${INSTANCE}"
        say "${cy}lima did not report the engine ready, but it runs — asking dockerd directly (${LIMA_HOME}/${INSTANCE}/ha.stderr.log)${c0}"
      } ;;
  esac
  # The template's probe already waited for dockerd; prove it from here once more. A start that went on without
  # Lima's word (above) may be a slow boot, so dockerd is asked for two minutes before this says it does not answer.
  local v="" i
  for i in $(seq 1 24); do
    v="$(lima shell --workdir / "${INSTANCE}" sudo docker version --format '{{.Server.Version}}' 2>/dev/null || true)"
    [ -n "${v}" ] && break
    sleep 5
  done
  [ -n "${v}" ] || die "engine is up but dockerd does not answer inside it"
  ok "project engine: Docker ${v}  socket: $(host_socket)"
  start_link_stack
  # The template's blocks that this engine was made without, applied live (see provision_converge). Among them
  # the guest's SSH host keys kept across restarts (DGO-1359: Lima boots every start as a new cloud-init
  # instance, and cloud-init's ssh module regenerated the keys, so this office's Computers app read «the host
  # key does not match» for its own machine) and the 11-02 memory floor (herd-407). Until 2026-11-09 the host
  # keys had a line of their own here, and the memory floor had none.
  provision_converge || say "the guest's SSH host keys or memory floor may be off until the next start: \`dgo engine provision\` says which"
  power_agent_start
  lan_door_start
  console_door_start
}

# ── the LAN door: the one guest port a peer office on this LAN dials ───────────────────────────
# The engine forwards a guest port to the Mac's 127.0.0.1 only, and a forward to 0.0.0.0 is a rule
# of the template that takes effect only when the VM restarts. A peer on the LAN (the HP beside this
# MacBook) dials the Mac's own address, so lan-door.py takes the LAN's TCP 51443 and hands it to
# 127.0.0.1:51444, which the engine forwards to dgo-net's carrier (apps/dgo-extend/carrier) — the
# TCP path of a link that can never carry a UDP packet. Private sources only; the carrier still
# admits nobody who does not hold the pair's key. One per Mac, tied to the engine's host-agent PID
# like the power agent. BBOX_LAN_DOOR=0 turns it off.
DOOR_PID="${BBOX_MACOS_HOME}/lan-door.pid"
DOOR_LOG="${BBOX_MACOS_HOME}/lan-door.log"
DOOR_PORT=51443   # what the LAN dials
DOOR_TO=51444     # the Mac's loopback port the engine forwards to dgo-net's carrier (DGO_CARRY_PUBLISH_PORT)
lan_door_running() { local p; p="$(cat "${DOOR_PID}" 2>/dev/null || true)"; [ -n "${p}" ] && kill -0 "${p}" 2>/dev/null; }
# OPEN, not merely running: the process holds the LAN port (a door still waiting for the port to be
# free is running and lets nobody in). This is what the hand-off tells the guest.
lan_door_open() {
  lan_door_running || return 1
  lsof -nP -a -p "$(cat "${DOOR_PID}")" -iTCP:"${DOOR_PORT}" -sTCP:LISTEN >/dev/null 2>&1
}
lan_door_start() {
  [ "${BBOX_LAN_DOOR:-1}" = 0 ] && return 0
  lan_door_running && return 0
  local ha; ha="$(cat "${LIMA_HOME}/${INSTANCE}/ha.pid" 2>/dev/null || true)"
  [ -n "${ha}" ] && kill -0 "${ha}" 2>/dev/null || return 0
  nohup /usr/bin/python3 "${HERE}/lan-door.py" --listen "0.0.0.0:${DOOR_PORT}" --to "127.0.0.1:${DOOR_TO}" \
    --watch-pid "${ha}" >>"${DOOR_LOG}" 2>&1 </dev/null &
  echo $! > "${DOOR_PID}"
  local i; for i in 1 2 3 4 5 6 7 8 9 10; do lan_door_open && break; sleep 0.2; done
}
lan_door_stop() {
  local p; p="$(cat "${DOOR_PID}" 2>/dev/null || true)"
  [ -n "${p}" ] && kill "${p}" 2>/dev/null || true
  rm -f "${DOOR_PID}"
  console_door_stop
}

# ── the console's door: this office's console on the LAN, for a phone on the same Wi-Fi (DGO-1125) ──
# The same lan-door.py in HTTP's shape: it runs with the engine but LISTENS only while
# data/lan/policy.json says on (written by the network screen), on that file's LAN address, never 0.0.0.0
# and never 127.0.0.1:8080, the engine's own forward. It hands each connection to the guest's `lan` entry
# (CONSOLE_DOOR_TO), whose routes need no host name. Private sources only, 12 at a time and 60 new a
# minute from any one. BBOX_CONSOLE_DOOR=0 turns it off.
CONSOLE_DOOR_PID="${BBOX_MACOS_HOME}/console-door.pid"
CONSOLE_DOOR_LOG="${BBOX_MACOS_HOME}/console-door.log"
CONSOLE_DOOR_TO="${BBOX_CONSOLE_DOOR_TO:-8081}"
console_door_running() { local p; p="$(cat "${CONSOLE_DOOR_PID}" 2>/dev/null || true)"; [ -n "${p}" ] && kill -0 "${p}" 2>/dev/null; }
console_door_start() {
  [ "${BBOX_CONSOLE_DOOR:-1}" = 0 ] && return 0
  console_door_running && return 0
  local ha; ha="$(cat "${LIMA_HOME}/${INSTANCE}/ha.pid" 2>/dev/null || true)"
  [ -n "${ha}" ] && kill -0 "${ha}" 2>/dev/null || return 0
  nohup /usr/bin/python3 "${HERE}/lan-door.py" --policy "${REPO_ROOT}/data/lan/policy.json" \
    --to "127.0.0.1:${CONSOLE_DOOR_TO}" --first-bytes 0 --per-source 12 --rate 60 \
    --watch-pid "${ha}" >>"${CONSOLE_DOOR_LOG}" 2>&1 </dev/null &
  echo $! > "${CONSOLE_DOOR_PID}"
}
console_door_stop() {
  local p; p="$(cat "${CONSOLE_DOOR_PID}" 2>/dev/null || true)"
  [ -n "${p}" ] && kill "${p}" 2>/dev/null || true
  rm -f "${CONSOLE_DOOR_PID}"
}

# ── the power agent: keeps the Mac awake while the office should be working ────────────────────
# A sleeping Mac freezes the VM and every agent in it (measured 2026-09-29: the Mac idle-slept ~7 s
# after the display went off, and the running agents spent 28 of 43 hours frozen). The owner sets
# per situation (screen locked, lid closed; on power / on battery) what the office does, in the
# console's settings view; power-agent.py enforces it on the host. One per Mac, tied to the
# engine's host-agent PID: it releases everything and exits when the engine stops.
# BBOX_POWER_AGENT=0 turns it off.
POWER_PID="${BBOX_MACOS_HOME}/power-agent.pid"
POWER_LOG="${BBOX_MACOS_HOME}/power-agent.log"
power_agent_running() { local p; p="$(cat "${POWER_PID}" 2>/dev/null || true)"; [ -n "${p}" ] && kill -0 "${p}" 2>/dev/null; }
power_agent_start() {
  [ "${BBOX_POWER_AGENT:-1}" = 0 ] && return 0
  power_agent_running && return 0
  local ha; ha="$(cat "${LIMA_HOME}/${INSTANCE}/ha.pid" 2>/dev/null || true)"
  [ -n "${ha}" ] && kill -0 "${ha}" 2>/dev/null || return 0
  nohup /usr/bin/python3 "${HERE}/power-agent.py" --repo "${REPO_ROOT}" --watch-pid "${ha}" \
    >>"${POWER_LOG}" 2>&1 </dev/null &
  echo $! > "${POWER_PID}"
  ok "power agent running — the office's sleep/lid policy is in the console → הגדרות › מחשבים ורשת" >&2
}
power_agent_stop() {
  local p; p="$(cat "${POWER_PID}" 2>/dev/null || true)"
  [ -n "${p}" ] && kill "${p}" 2>/dev/null || true   # SIGTERM: it releases what it holds first
  rm -f "${POWER_PID}"
}
cmd_power() {
  case "${1:-status}" in
    start)  ensure_runtime; power_agent_start ;;
    stop)   power_agent_stop; ok "power agent stopped; the Mac sleeps as macOS decides" ;;
    status)
      power_agent_running && ok "power agent: running (pid $(cat "${POWER_PID}"))" || say "power agent: not running"
      /usr/bin/python3 - "${REPO_ROOT}/data/power/status.json" <<'PY' || true
import json, sys, time
try: s = json.load(open(sys.argv[1]))
except Exception: sys.exit(0)
e, p, l = s["effective"], s["power"], s["lid"]
print("  %ss ago · on %s %s%% · lid %s · locked %s · thermal %s" % (int(time.time() - s["updated_at"]), p["source"], p["percent"],
      "closed" if l["closed"] else "open", s["screen_locked"], s["thermal"]["name"]))
print("  screen lock/display off → %s · lid closed → %s%s" % (e["lock"], e["lid"], "" if s["lid_permission"] else " (one-time admin rule not installed)"))
if e["guards"]: print("  guards: " + ", ".join(e["guards"]))
PY
      ;;
    *) die "usage: dgo engine power [status|start|stop]" ;;
  esac
}

# ── what the guest cannot see about its own machine (the pairing contract's "engine's half") ────
# Two facts live on the Mac and nowhere else: its LAN address, and whether this engine really
# forwards the pair tunnel's UDP port into the guest. dgo hands both across in the same
# `limactl shell` every command already goes through, and only when BOTH hold: the guest then
# declares the office as dialable (apps/dgo-extend/hooks/prepare). Without them it stays
# `engine-guest` — a guest that claims an address nothing routes to is worse than one that says it
# can only dial (context/dgo/dgo-pairing-contract.md §C).
lan_addr() {   # this Mac's LAN IPv4 — the interface its default route uses, never a guess
  local iface
  iface="$(route -n get default 2>/dev/null | awk '/interface:/{print $2}')"
  [ -n "${iface}" ] || return 0
  ipconfig getifaddr "${iface}" 2>/dev/null || true
}

# A deliberately narrow reader for `portForwards`, asked ONE question: which UDP rules are bound to a
# wildcard host address (a peer on the network can reach those; the default `127.0.0.1` it cannot).
# Lima writes the block flat (`- guestPort: 51830` + two-space `key: value`), so this reads no YAML
# beyond that shape, and when it cannot tell it prints NOTHING — "nothing is forwarded" is the safe
# answer, because it leaves the guest on the dial-only path instead of declaring an unreachable
# address. The instance's own lima.yaml is read (not the template): that is what is in effect NOW,
# and the two differ until `dgo engine forwards --apply` has run.
ports_yaml() {   # <file> <ports|json>
  [ -f "${1:-}" ] || return 0
  /usr/bin/python3 - "${1}" "${2}" <<'PY'
import json, re, sys
path, mode = sys.argv[1], sys.argv[2]
rules, cur, inside = [], None, False

def bare(v):
    # a YAML comment — `#` at the start or after a space — is not part of the value: `hostIP: "127.0.0.1"  # loopback`
    # read as a WILDCARD address and declared the tunnel reachable from the network (DGO-614). The Go twin
    # (platform-base/containers/core/engine.go, commentRE) strips the same way: a space or a TAB before the `#`, as
    # YAML has it — `\s` would also take a no-break space, which Go's `\s` does not (the second reader).
    return re.sub(r"(?:^|[ \t]+)#.*$", "", v).strip()

for line in open(path, encoding="utf-8"):
    line = line.rstrip("\n")
    if re.match(r"^[A-Za-z_]", line):              # a new top-level key ends the block
        if inside:
            break
        inside = line.startswith("portForwards:")
        continue
    if not inside:
        continue
    m = re.match(r"^\s*-\s*([\w-]+):\s*(.*)$", line)          # a new rule
    if m:
        cur = {m.group(1): bare(m.group(2))}
        rules.append(cur)
        continue
    m = re.match(r"^\s+([\w-]+):\s*(.*)$", line)             # one more key on the current rule
    if m and cur is not None:
        cur[m.group(1)] = bare(m.group(2))

def val(rule, key):
    return str(rule.get(key, "")).strip().strip('"').strip("'")

udp = [r for r in rules
       if val(r, "proto").lower() in ("udp", "any")
       and val(r, "hostIP") not in ("", "127.0.0.1", "localhost", "::1")]
udp = [r for r in udp if val(r, "guestPort").isdigit()]
if mode == "json":
    print(json.dumps([{"proto": val(r, "proto").lower() or "udp",
                       "guestPort": int(val(r, "guestPort")),
                       "hostPort": int(val(r, "hostPort") or val(r, "guestPort")),
                       "hostIP": val(r, "hostIP")} for r in udp]))
else:
    print(" ".join(val(r, "guestPort") for r in udp))
PY
}

instance_ports()  { ports_yaml "${LIMA_HOME}/${INSTANCE}/lima.yaml" ports; }
instance_udp_json() { ports_yaml "${LIMA_HOME}/${INSTANCE}/lima.yaml" json; }
template_udp_json() { ports_yaml "${TEMPLATE}" json; }

# ── provision blocks: what engine.yaml declares and an engine made before it never got ───────────
# Lima copies the template into the instance's lima.yaml ONCE, when the engine is created, and runs that
# copy's provision blocks at every boot. A block added to engine.yaml later reaches a NEW engine only: the
# MacBook's engine, made 2026-09-17, ran without the 11-02 memory floor for a week, through two jams
# (herd-407, DGO-1620). So the two lists are compared, block by block, by the block's first comment line.
#   - `doctor` and `provision` report each template block that is MISSING from the engine or CHANGED since.
#   - `provision --apply` and every `start` run each MISSING block in the running guest, but only a block
#     that says it is safe live (a `# bbox: live-apply` line) and uses no Lima template variable (`{{…}}`,
#     which only a boot renders). A block that restarts a service the office runs on (the Docker
#     endpoint's `systemctl restart docker.service`) is never run live: it is reported, and it lands with
#     the engine's next edit (stop → limactl edit → start, the owner's step at the machine).
#   - A block applied live is stamped in the instance's own directory (APPLIED: its id, its version, when),
#     so it runs once per version and not at every start, and a destroyed engine takes its stamps with it.
#     It stays missing from lima.yaml, so a BOOT does not re-run it: what it wrote on the guest's disk does.
#   - A CHANGED block is reported, never re-run: its old version already runs at every boot.
# Every provision script is idempotent by Lima's own contract (it runs at every boot), so a run of a
# missing live-apply block is what the next boot would have done anyway.
APPLIED="${LIMA_HOME}/${INSTANCE}/bbox-provision-applied"
provision_yaml() {   # <file> list | <file> script <id> → blocks as "id<TAB>sha<TAB>live", or one block's script
  [ -f "${1:-}" ] || return 0
  /usr/bin/python3 - "$@" <<'PY'
import hashlib, re, sys
path, mode = sys.argv[1], sys.argv[2]
want = sys.argv[3] if len(sys.argv) > 3 else None
blocks, inside, cur, body, ind = [], False, None, None, None
for raw in open(path, encoding="utf-8"):
    line = raw.rstrip("\n")
    if re.match(r"^[A-Za-z_]", line):                      # a top-level key opens or closes the section
        if inside:
            break
        inside = line.startswith("provision:")
        continue
    if not inside:
        continue
    if re.match(r"^\s*-\s+mode:\s*", line):                # a new block
        cur = {"mode": line.split(":", 1)[1].strip(), "lines": []}
        blocks.append(cur); body = False; ind = None
        continue
    if cur is None:
        continue
    if re.match(r"^\s+script:\s*\|[-+]?\s*$", line):        # the script's literal block begins
        body = True
        continue
    if body:
        if line.strip() == "":
            cur["lines"].append("")
            continue
        n = len(line) - len(line.lstrip(" "))
        if ind is None:
            ind = n
        if n < ind:                                          # back out of the literal block
            body = False
            continue
        cur["lines"].append(line[ind:])
out = []
for b in blocks:
    text = "\n".join(b["lines"]).rstrip("\n") + "\n"
    rest = [l.strip() for l in b["lines"] if l.strip() and not l.startswith("#!")]
    comments = [l for l in rest if l.startswith("#") and not l.startswith("# bbox:")]
    ident = (comments or rest or [hashlib.sha256(text.encode()).hexdigest()[:12]])[0][:100].replace("\t", " ")
    live = int(b["mode"] == "system" and "# bbox: live-apply" in text and "{{" not in text)
    out.append((ident, hashlib.sha256(text.encode()).hexdigest()[:12], live, text))
if mode == "list":
    for ident, sha, live, _ in out:
        print("%s\t%s\t%d" % (ident, sha, live))
elif mode == "script":                                       # only ever a LIVE block: this is what converge runs
    for ident, _, live, text in out:
        if ident == want and live:
            sys.stdout.write(text)
            break
PY
}

# → one line per template block the engine lacks or has in another version:
#   "missing|applied|changed<TAB>live<TAB>sha<TAB>id<TAB>when applied"
provision_drift() {
  local inst="${LIMA_HOME}/${INSTANCE}/lima.yaml" have ident sha live when
  [ -f "${inst}" ] || return 0
  have="$(provision_yaml "${inst}" list)"
  while IFS=$'\t' read -r ident sha live; do
    [ -n "${ident}" ] || continue
    # ENVIRON, not -v: awk would read a backslash in a comment line as an escape
    if ! printf '%s\n' "${have}" | I="${ident}" awk -F'\t' '$1 == ENVIRON["I"] {f = 1} END {exit !f}'; then
      when="$(I="${ident}" S="${sha}" awk -F'\t' '$1 == ENVIRON["I"] && $2 == ENVIRON["S"] {w = $3} END {print w}' "${APPLIED}" 2>/dev/null || true)"
      if [ -n "${when}" ]; then
        printf 'applied\t%s\t%s\t%s\t%s\n' "${live}" "${sha}" "${ident}" "${when}"
      else
        printf 'missing\t%s\t%s\t%s\t\n' "${live}" "${sha}" "${ident}"
      fi
    elif ! printf '%s\n' "${have}" | I="${ident}" S="${sha}" awk -F'\t' '$1 == ENVIRON["I"] && $2 == ENVIRON["S"] {f = 1} END {exit !f}'; then
      printf 'changed\t%s\t%s\t%s\t\n' "${live}" "${sha}" "${ident}"
    fi
  done <<< "$(provision_yaml "${TEMPLATE}" list)"
}

provision_report() {   # for doctor and `provision`: the drift, one line a block (Go twin: engine.go provisionReport)
  local drift kind live sha ident when
  if [ ! -f "${LIMA_HOME}/${INSTANCE}/lima.yaml" ]; then
    printf 'provision: no engine yet — the first `start` makes it from this engine.yaml\n'
    return 0
  fi
  drift="$(provision_drift)"
  if [ -z "${drift}" ]; then
    printf 'provision: every block of engine.yaml is in this engine\n'
    return 0
  fi
  printf 'provision: this engine was made from an older engine.yaml\n'
  while IFS=$'\t' read -r kind live sha ident when; do
    case "${kind}:${live}" in
      applied:*) printf '  applied live %s (not in lima.yaml; its effect is on the guest'"'"'s disk): %s\n' "${when}" "${ident}" ;;
      missing:1) printf '  missing, applied live by the next `start` or `provision --apply`: %s\n' "${ident}" ;;
      missing:0) printf '  missing, lands only with the engine'"'"'s next edit (owner, at the machine): %s\n' "${ident}" ;;
      changed:*) printf '  changed since this engine was made (its old version runs at boot): %s\n' "${ident}" ;;
    esac
  done <<< "${drift}"
}

provision_converge() {   # run each missing live-apply block in the RUNNING guest, stamp it; quiet when none
  [ "$(state)" = Running ] || return 0
  local kind live sha ident when script bad=0
  while IFS=$'\t' read -r kind live sha ident when; do
    [ "${kind}" = missing ] && [ "${live}" = 1 ] || continue
    script="$(provision_yaml "${TEMPLATE}" script "${ident}")"
    if [ -n "${script}" ] && printf '%s\n' "${script}" | lima shell "${INSTANCE}" sudo bash -s >/dev/null 2>&1; then
      printf '%s\t%s\t%s\n' "${ident}" "${sha}" "$(date -u +%FT%TZ)" >> "${APPLIED}"
      ok "provision applied live: ${ident:0:80}"
    else
      bad=$((bad + 1)); say "${cy}provision block failed in the guest (tried again at the next start): ${ident:0:80}${c0}"
    fi
  done <<< "$(provision_drift)"
  [ "${bad}" = 0 ]
}

cmd_provision() {
  ensure_runtime
  local rc=0
  case "${1:-}" in
    --apply) [ "$(state)" = Running ] || die "the engine is not running — \`dgo engine start\` applies the missing blocks itself"
             provision_converge || rc=1
             provision_report
             return "${rc}" ;;
    ""|status) provision_report ;;
    *) die "usage: dgo engine provision [--apply]" ;;
  esac
}

# The chain is three links, owned by three places, and they close IN ORDER — this order is the whole
# reason nothing here may gate on the last one:
#   1. the INSTANCE declares the rule        engine.yaml → this Mac's lima.yaml (`forwards --apply`)
#   2. the GUEST listens on that UDP port    dgo-net's docker-proxy, once `.env` publishes it —
#                                            written by dgo-extend's hook, which needs the handoff
#   3. the MAC holds the socket              Lima creates it from the guest's port EVENT
#                                            (hostagent.go: only `static: true` rules are bound at
#                                            startup, and those go through `forwardTCP` — TCP only)
# So handing over the two facts only AFTER link 3 exists would be a closed loop: no handoff → the hook
# declares nothing → nothing in the guest listens → Lima never opens the socket → no handoff. A fresh
# Mac would stay `engine-guest` forever. The handoff therefore requires links 1 and 2 of the DECISION
# (the rule is declared, the Mac has an address to hand over) and never the socket; the socket stays a
# MEASUREMENT, reported by `forward_report` and by the note after a Mac `dgo run`.
udp_listening() {   # <port> → 0 when a UDP socket for it is bound beyond loopback on THIS Mac
  [ -n "${1:-}" ] || return 1
  lsof -nP -iUDP:"${1}" 2>/dev/null | awk -v want=":${1}" '
    NR > 1 && index($9, want) && $9 !~ /^(127\.|localhost|\[::1\])/ { held = 1 }
    END { exit(held ? 0 : 1) }'
}

guest_udp_bound() {   # <port> → 0 when something IN THE GUEST is listening on that UDP port
  [ -n "${1:-}" ] || return 1
  [ "$(state)" = Running ] || return 1
  # `ss -lunH`: one line per socket, the LOCAL address in the 4th field (`0.0.0.0:51830`) and the
  # peer column after it — matched as "the port, then whitespace" so a peer address can never satisfy
  # it and neither can a header row.
  lima shell "${INSTANCE}" -- ss -lunH 2>/dev/null | grep -qE "[:.]${1}[[:space:]]"
}

env_value() {   # <NAME> → the last value of that key in the mounted .env (host side, no guest)
  # `|| true`: a key that is not there yet is the NORMAL case (the office has not published anything
  # on its first run), and under `set -e` + `pipefail` a grep that finds nothing would abort the verb.
  [ -f "${REPO_ROOT}/.env" ] || return 0
  grep -E "^[[:space:]]*${1}[[:space:]]*=" "${REPO_ROOT}/.env" 2>/dev/null | tail -1 |
    sed "s/^[^=]*=//; s/[\"']//g; s/[[:space:]]*$//" || true
}

guest_udp_handoff() {   # → "ADDR PORT" when this engine forwards a UDP port from the Mac's LAN
  local addr port
  addr="$(lan_addr)"
  port="$(instance_ports | awk '{print $1}')"
  [ -n "${addr}" ] && [ -n "${port}" ] || return 0
  printf '%s %s\n' "${addr}" "${port}"
}

# The one expression for "what this engine hands to the guest", so both doors below cannot drift.
handoff_env() {
  local h; h="$(guest_udp_handoff)"
  [ -n "${h}" ] && printf 'BBOX_HOST_LAN_ADDR=%s BBOX_HOST_UDP_PORT=%s ' "${h%% *}" "${h##* }"
  # …and the LAN door, when it is OPEN: a peer's carrier can reach this office's. hooks/prepare turns
  # it into DGO_CARRY_ACCEPT=1 and DGO_CARRY_PUBLISH_PORT=<DOOR_TO> (so this office's TCP pairs wait
  # to be dialed, at the port the door hands them to), and empties both when a hand-off says nothing.
  lan_door_open && printf 'BBOX_HOST_CARRY_PORT=%s BBOX_HOST_CARRY_TO=%s' "${DOOR_PORT}" "${DOOR_TO}"
  return 0
}

# ONE hand-off line for every door into the guest (`dgo …` and an interactive shell), so the two
# cannot drift. `udp_env` is read from the caller's scope (bash scopes locals dynamically) — empty
# whenever this engine has no UDP port to hand over.
guest_shell() {   # shellcheck disable=SC2086
  # `guest_limit` (cmd_exec's, from DGO_GUEST_TIMEOUT; read like udp_env, by bash's dynamic scope): the guest ends
  # the command itself — `timeout -k 5 <seconds>` in front of it. sshd keeps a hand-off's session for as long as the
  # GUEST command runs, so a caller on this Mac that waits with a limit of its own sets it (DGO-1783), or its
  # abandoned calls hold the guest's sessions until it refuses every new one. Digits only, so the split is safe.
  case "${guest_limit:-}" in ''|*[!0-9]*) ;; *) set -- timeout -k 5 "${guest_limit}" "$@" ;; esac
  # The same caller's ceiling for the CLI's Plane read (PLANE_READ_DEADLINE, below its own limit; project-pln's
  # hooks/tasks carries it into the container), so a `list` it gave up on stops reading too (DGO-3095). Digits only.
  local read_ceiling=""
  case "${PLANE_READ_DEADLINE:-}" in ''|*[!0-9]*) ;; *) read_ceiling="PLANE_READ_DEADLINE=${PLANE_READ_DEADLINE}" ;; esac
  "${LIMACTL}" shell --workdir "${REPO_ROOT}" "${INSTANCE}" -- \
    sudo --preserve-env=OVERLAYS,DGO_DOCKER_HOST,BBOX_WITH_BROWSER42,FORCE,PERFORMANCE_PROFILE \
      env DGO_IN_GUEST=1 ${udp_env} ${read_ceiling} ${DGO_GIT_OVERRIDE:+DGO_GIT_OVERRIDE=${DGO_GIT_OVERRIDE}} \
        ${DGO_OWNER_EMAIL:+DGO_OWNER_EMAIL=${DGO_OWNER_EMAIL}} ${DGO_MANAGER_EMAIL:+DGO_MANAGER_EMAIL=${DGO_MANAGER_EMAIL}} \
        ${DGO_OWNER_TELEGRAM:+DGO_OWNER_TELEGRAM=${DGO_OWNER_TELEGRAM}} "$@"
}

# After the one command that can DECLARE the tunnel's published port (.env, written inside the guest
# by dgo-extend's prepare hook): look at both halves, and name the open link of the chain only when
# one is open. A warning here has to be true — "declared but the Mac holds nothing" is the NORMAL
# state until the guest listens (dgo-net recreated with the published port), and blaming the firewall
# for that is how a fresh Mac gets sent to look at the wrong thing.
post_run_udp_note() {
  local port; port="$(env_value DGO_WG_PUBLISH_PORT)"
  [ -n "${port}" ] || return 0
  udp_listening "${port}" && return 0
  say "${cy}.env now declares ${port}/udp, and the Mac holds no socket for it yet.${c0}"
  if guest_udp_bound "${port}"; then
    say "  the guest IS listening, so this is a real fault — two candidates, in this order:"
    say "    1. macOS incoming-connection consent denied: System Settings → Network → Firewall → Options"
    say "    2. LIMA_SSH_PORT_FORWARDER=true: the SSH forwarder cannot do UDP at all"
  else
    say "  nothing in the guest listens yet either — that is the link to close first: run \`dgo run\` again"
    say "  (dgo-net is recreated with the published port, and Lima opens the Mac's socket after it)"
  fi
}

cmd_exec() {
  [ "${1:-}" = "--" ] && shift
  [ $# -gt 0 ] || die "exec needs a command"
  # DGO_GUEST_TIMEOUT is THIS call's limit (guest_shell), read before the dispatch below and already out of the
  # environment, so the office's host daemons this may start never carry one caller's limit for life (a door's LAN
  # re-render cut mid-recreate); `dgo run` is never limited.
  local guest_limit="${GUEST_LIMIT_ASKED:-}"
  [ "${2:-}" = run ] && guest_limit=""
  ensure_runtime
  [ "$(state)" = Running ] || cmd_start >&2
  power_agent_start
  lan_door_start
  console_door_start
  # root in the guest, like dgo.cmd's `-u root`: the engine is root's, the drop-in it may rewrite
  # is root's, and the mount maps writes back to the host user regardless of the guest uid.
  # DGO_IN_GUEST stops dgo from handing itself across a second time (BBOX_IN_GUEST before cli-105, which every reader
  # still takes for one release: a shell in the guest started before the update has it). --workdir is this repo,
  # visible in the guest at the same path through the home mount.
  local udp_env; udp_env="$(handoff_env)"
  # `dgo run` is the one hand-off whose RESULT matters to the host, so it runs to completion here
  # (not `exec`) and is followed by the one honest look at the chain. Everything else stays a plain
  # hand-off, with no wrapper between an interactive command and the terminal.
  if [ "${2:-}" = run ]; then
    local rc=0
    guest_shell "$@" || rc=$?
    post_run_udp_note
    return "${rc}"
  fi
  guest_shell "$@"
}

# `sudo -H`, never `sudo -i`: -i re-parses its arguments through a login shell, so every `$var`
# and `$(…)` in the command string was expanded a second time (as empty) before bash -c saw it.
# The two host facts ride along here too — a hand-off is a hand-off, and a `dgo run` typed inside an
# interactive shell must see exactly what dgo itself hands across, or the guest's answer to "can
# this office be dialed" would depend on which door was used.
cmd_shell()  { ensure_runtime; [ "$(state)" = Running ] || cmd_start >&2; local udp_env; udp_env="$(handoff_env)"; exec "${LIMACTL}" shell --workdir "${REPO_ROOT}" "${INSTANCE}" -- sudo -H env DGO_IN_GUEST=1 HOME=/root ${udp_env} bash -c "cd '${REPO_ROOT}'; ${*:-exec bash}"; }
cmd_stop()   { ensure_runtime; power_agent_stop; lan_door_stop; case "$(state)" in Running) lima stop "${INSTANCE}"; ok "engine stopped (state kept)";; "") say "engine not created";; *) ok "engine already stopped";; esac; }
cmd_status() { ensure_runtime; local st; st="$(state)"; echo "${st:-not created}"; [ "${st}" = Running ]; }
cmd_socket() { host_socket; }
cmd_destroy() {
  [ "${1:-}" = "--force" ] || die "destroy deletes the guest disk — every image, container and volume of this stack on this Mac. Re-run with --force to confirm."
  ensure_runtime; [ -n "$(state)" ] || { say "engine not created"; return 0; }
  lima delete --force "${INSTANCE}"; ok "engine deleted (${LIMA_HOME}/${INSTANCE})"
}

# ── a frozen engine: the guest's systemd (PID 1) stopped for good, and nothing in the guest can start ───────────
# Measured 2026-11-14 → 11-17 (DGO-1964). An unattended libc6 upgrade re-executed systemd at 03:06Z while the home
# mount was stalled (DGO-1838), and the new systemd went into its freeze(): every file of its own closed, blocked in
# waitid() reaping children, nothing else. Running containers ran on, but none could START (runc asks PID 1 over
# D-Bus for a cgroup: «Failed to activate service 'org.freedesktop.systemd1': timed out»). So the link stack that a
# peer's catalog change recreated on 11-15 09:09Z stayed in «Created», every link of this Mac was down for 2 days
# 10 hours, and the other offices' agents told the owner to come to the Mac. No signal or systemctl reaches a frozen
# PID 1; only a boot ends it. The check reads /proc only, so it answers while systemd does not: a live systemd waits
# in epoll with ~150 files open, a frozen one in do_wait with 3. Both are required, because a live systemd also
# blocks in waitid for a moment while it runs its generators.
# Every call into the guest here runs from / (`limactl shell` otherwise first cd's to the caller's folder, which is on
# the home mount — the mount whose stall began the freeze of 11-14) and under a time limit in the guest, so a stalled
# mount or a hung guest says «unknown» and leaves no session behind (the second reader of DGO-1964).
# A live PID 1 over a home share that stopped answering reads «stalled» (2026-11-27, DGO-1838): a walk from `computers
# exec` reached ~/Desktop, macOS held the share behind a privacy prompt from 11:11Z, and every read of it waited — 2,338
# tasks in D by 02:05 local, ~180 more an hour — while systemd lived, so this said «ok» all night and the office waited
# for a person. The same one call counts, from /proc only, the tasks in D whose wait is FUSE's (the guest's kernel
# shows `request_wait_answer`, under fuse_lookup_name / fuse_do_getattr): a task's stat and wchan are the kernel's own,
# so reading them never waits on the share (a stat or a walk of the share would hang, and join the pile).
# A share that answers holds a task in its wait for milliseconds, so a look finds a few at most, even under the office's
# own bursts of reads; the stall of 11-27 had 73 at 24 minutes and 2,338 after 13 hours. 50 is past any burst and is
# reached within about 20 minutes of a stall, and the power agent wants it at two checks in a row, 300 s apart.
SHARE_STALL_TASKS=50
pid1_state() {   # → "ok: …" | "frozen: …" (status 3) | "stalled: …" (status 4) | "unknown: …" (status 1)
  [ "$(state)" = Running ] || { echo "unknown: the engine is not running"; return 1; }
  # `read` is the shell's own, so the walk of /proc starts no process per task (thousands, in a guest already loaded),
  # and the one line «<files> <wchan> <tasks>» is printed at the end: a probe the limit cuts says nothing («unknown»).
  local probe='n=0; for p in /proc/[0-9]*; do read -r s 2>/dev/null < "$p/stat" || continue; s="${s##*) }"; '\
'[ "${s%% *}" = D ] || continue; w=; read -r w 2>/dev/null < "$p/wchan"; '\
'case "$w" in (*fuse*|request_wait_answer) n=$((n + 1)) ;; esac; done; '\
'echo "$(ls /proc/1/fd | wc -l) $(cat /proc/1/wchan) $n"'
  local out fds wchan stuck rest
  out="$(lima shell --workdir / "${INSTANCE}" sudo timeout -k 5 20 sh -c "${probe}" 2>/dev/null || true)"
  read -r fds wchan stuck rest <<< "${out}" || true
  case "${fds}" in ''|*[!0-9]*) echo "unknown: the guest did not answer"; return 1 ;; esac
  if [ "${fds}" -lt 8 ] && [ "${wchan}" = do_wait ]; then
    echo "frozen: the guest's systemd (PID 1) holds ${fds} open files and waits in ${wchan}; no container can start until the engine boots again"
    return 3
  fi
  # a count the guest did not give never makes a live systemd «stalled», as «unknown» never makes it «frozen»
  case "${stuck}" in ''|*[!0-9]*) echo "ok: the guest's systemd holds ${fds} open files and waits in ${wchan}"; return 0 ;; esac
  if [ "${stuck}" -ge "${SHARE_STALL_TASKS}" ]; then
    echo "stalled: ${stuck} tasks in the guest wait in state D on its home share (FUSE/virtiofs) while its systemd lives (${fds} open files, waits in ${wchan}); nothing that reads the checkout finishes until the share answers or the engine boots again"
    return 4
  fi
  echo "ok: the guest's systemd holds ${fds} open files and waits in ${wchan}; ${stuck} tasks wait on the home share"
}
cmd_health() { ensure_runtime; pid1_state; }

# The office's door (dgo-net, and dgo-link and dgo-carry in its network namespace) when compose CREATED it and
# nothing started it: its start was refused while PID 1 was frozen, and a boot does not start it (dockerd brings
# back only what was running), so every link of this Mac stayed down after the boot until a hand started it
# (2026-11-17). The office's heal (follow.sh heal → netns_rejoin) rejoins dgo-link/dgo-carry only once dgo-net
# runs, so dgo-net goes first. ONLY the link plane and its door, only «created», only this office's own (the compose
# project of its link plane, dgo-extend — the running one, else the one created beside the door, as a `dgo run`
# during a freeze recreates both; never a one-off `compose run`, never another project's): the Mac also keeps
# containers a `dgo run` created and the owner never wanted running (n8n's workers, 2026-11-17 — a first version that
# started every created container with a restart policy started six of them; they were stopped a minute later), and
# a door that was STOPPED is somebody's decision.
start_link_stack() {
  lima shell --workdir / "${INSTANCE}" sudo timeout -k 5 120 bash -s <<'SH' || true
proj="$(docker ps --filter label=com.docker.compose.service=dgo-extend --filter label=com.docker.compose.oneoff=False \
  --format '{{.Label "com.docker.compose.project"}}' | head -1)"
[ -n "${proj}" ] || proj="$(docker ps -a --filter status=created --filter label=com.docker.compose.service=dgo-extend \
  --filter label=com.docker.compose.oneoff=False --format '{{.Label "com.docker.compose.project"}}' | head -1)"
[ -n "${proj}" ] || { echo "  this office has no link plane (dgo-extend): its door is left as it is"; exit 0; }
for svc in dgo-extend dgo-net dgo-link dgo-carry; do
  for id in $(docker ps -aq --filter status=created --filter "label=com.docker.compose.project=${proj}" \
      --filter "label=com.docker.compose.service=${svc}" --filter label=com.docker.compose.oneoff=False); do
    name="$(docker inspect -f '{{.Name}}' "${id}")"
    if docker start "${id}" >/dev/null; then echo "  started ${name#/} (created, never ran)"; else echo "  could not start ${name#/}"; fi
  done
done
SH
}

# recover [--force]: boot a frozen engine again, gently. dockerd is stopped first (systemctl cannot stop it while
# PID 1 is frozen): it stops every container within its shutdown timeout and records them as running, so the
# `unless-stopped` ones come back at the boot. Then the disk is synced and the VM stopped from outside, because a
# frozen PID 1 never shuts down. 2026-11-17 by hand: dockerd gone in 45 s, the office back 2 minutes after the
# boot. A healthy engine is left alone unless --force, and then it is stopped the ordinary way (its systemd would
# start a SIGTERMed dockerd again in 2 s); an engine whose state cannot be read is left alone too. The power agent
# runs this by itself when it finds PID 1 frozen twice (power-agent.py, ENGINE_*), so a freeze no longer waits for
# the owner at the Mac. One recovery at a time (RECOVER_PID), and the stamp the agent spaces its recoveries by
# (data/power/engine-recover.json) is written here, at the stop, so only a boot that really happens counts.
RECOVER_PID="${BBOX_MACOS_HOME}/engine-recover.pid"
recover_stamp() {   # <why> — data/power/engine-recover.json: when this recovery stopped the engine, and why
  mkdir -p "${REPO_ROOT}/data/power" &&
  /usr/bin/python3 -c 'import json, sys, time
json.dump({"started_at": int(time.time()), "pid": int(sys.argv[3]), "why": sys.argv[2],
           "log": "data/power/engine-recover.log"}, open(sys.argv[1], "w"), ensure_ascii=False)' \
    "${REPO_ROOT}/data/power/engine-recover.json" "$1" "$$"
}
recover_lock() {   # 0: this run holds the lock (made atomically); 1: another `engine.sh recover` holds it
  local other i
  for i in 1 2; do
    if ( set -C; echo "$$" > "${RECOVER_PID}" ) 2>/dev/null; then return 0; fi
    other="$(cat "${RECOVER_PID}" 2>/dev/null || true)"
    # alive AND a recovery: a pid the system reused after the owner of a left-behind lock was killed is neither
    if [ -n "${other}" ] && ps -p "${other}" -o command= 2>/dev/null | grep -q 'engine\.sh'; then return 1; fi
    rm -f "${RECOVER_PID}"
  done
  return 1
}
cmd_recover() {
  ensure_runtime
  local why rc=0
  recover_lock || die "a recovery is already running (pid $(cat "${RECOVER_PID}" 2>/dev/null || echo '?'))"
  trap 'rm -f "${RECOVER_PID}"' EXIT
  why="$(pid1_state)" || rc=$?
  if [ "${rc}" != 3 ] && [ "${1:-}" != --force ]; then
    [ "${rc}" = 0 ] && { ok "nothing to recover — ${why#ok: } (--force boots it anyway)"; return 0; }
    [ "${rc}" = 4 ] && die "${why} — nothing done: \`dgo engine freeze-for-recovery\` makes it the freeze this boots (--force boots it anyway)"
    die "${why#unknown: } — nothing done (--force boots it anyway)"
  fi
  # Whatever happens below, the office's host helpers come back: a start that dies half-way must not leave this Mac
  # with no keep-awake and no doors until somebody runs dgo (each one is a no-op when it already runs).
  trap 'rm -f "${RECOVER_PID}"; power_agent_start >/dev/null 2>&1 || true; lan_door_start || true; console_door_start || true' EXIT
  say "recovering the engine — ${why}"
  # The power agent's keep-awake goes with it (power_agent_stop below), and this Mac idle-sleeps after one minute
  # (pmset `sleep 1`): a recovery that the Mac sleeps through is a boot frozen half-way. Held only while this runs.
  /usr/bin/caffeinate -i -w "$$" >/dev/null 2>&1 &
  # No stop without the stamp: it is what keeps the power agent from booting the engine in a loop.
  local nostamp="could not write data/power/engine-recover.json — not stopping the engine without it"
  if [ "${rc}" != 3 ]; then
    # --force on an engine whose systemd answers, or that did not answer in time (alive but slow is possible): the
    # ordinary stop, since a live systemd would start a SIGTERMed dockerd again in 2 s and the cut would hit it
    recover_stamp "forced: ${why}" || die "${nostamp}"
    power_agent_stop; lan_door_stop
    lima stop "${INSTANCE}" >/dev/null 2>&1 || lima stop --force "${INSTANCE}" >/dev/null 2>&1 \
      || die "the engine did not stop: ${LIMACTL} stop --force ${INSTANCE}"
  else
    # Bounded from here too: a guest that does not answer at all must not hold the boot that ends it (macOS has no
    # `timeout`, so the call runs beside a 5-minute watch; the guest's own wait for dockerd is 4 minutes). The PID
    # is the host dockerd's own file: `pidof` would also name a dockerd in another namespace.
    lima shell --workdir / "${INSTANCE}" sudo bash -s <<'SH' &
p="$(cat /run/docker.pid 2>/dev/null || true)"
[ -n "${p}" ] && kill -TERM "${p}"
for i in $(seq 1 48); do [ -n "${p}" ] && kill -0 "${p}" 2>/dev/null || break; sleep 5; done
if [ -n "${p}" ] && kill -0 "${p}" 2>/dev/null; then echo "  dockerd still running after 240 s"; else echo "  dockerd stopped"; fi
sync
echo "  disk synced"
SH
    local stopping=$! i
    for i in $(seq 1 60); do kill -0 "${stopping}" 2>/dev/null || break; sleep 5; done
    if kill "${stopping}" 2>/dev/null; then say "${cy}the guest did not finish the graceful stop in 5 minutes; stopping the engine anyway${c0}"; fi
    recover_stamp "${why}" || die "${nostamp}"
    power_agent_stop; lan_door_stop
    lima stop --force "${INSTANCE}" >/dev/null 2>&1 || die "the engine did not stop: ${LIMACTL} stop --force ${INSTANCE}"
  fi
  ok "engine stopped"
  cmd_start
  why="$(pid1_state)" || true
  say "after the boot: ${why}"
  case "${why}" in ok:*) return 0 ;; *) return 1 ;; esac
}

# freeze-for-recovery: a STALLED engine (above: its home share does not answer, its systemd lives) made the one state
# `recover` boots, as the prep of 2026-11-27 did it by hand (context/private/daily/2026-11-27-fri/shabbat/prep/mac-engine-recovery.md
# §2, §5). SIGABRT is systemd's own crash path: it dumps core (into core_pattern's /bin/false) and goes into freeze(),
# every file of its own closed and waiting in waitid — the «frozen» above — and `recover` (by hand, or the power agent at
# its next two checks) boots the VM. No signal or systemctl reaches the pile in D, and a `recover --force` stops a live
# systemd the ordinary way, whose shutdown may wait on that share too. Only an engine that reads «stalled» at this verb's
# own look is touched, and never one whose systemd is set to reboot or open a shell on a crash (CrashReboot=,
# CrashShell=, CrashAction=, or systemd.crash_* on the kernel's command line): a guest that reboots ends the VM, and
# nothing starts it again (prep §2). The power agent runs this by itself after «stalled» twice in a row, at most once
# per ENGINE_RECOVER_GAP_S and only when a recovery may follow (power-agent.py). The guest's files read here are on its
# own disk, never the share.
cmd_freeze_for_recovery() {
  ensure_runtime
  local why rc=0 out
  why="$(pid1_state)" || rc=$?
  case "${rc}" in
    4) ;;
    3) ok "already frozen — \`dgo engine recover\` boots it (${why#frozen: })"; return 0 ;;
    0) ok "nothing to freeze — ${why#ok: }"; return 0 ;;
    *) die "${why#unknown: } — nothing done" ;;
  esac
  say "freezing the guest's systemd for the recovery (kill -ABRT 1) — ${why}"
  local freeze='if grep -qsE "systemd[.]crash_(reboot|shell|action)" /proc/cmdline || '\
'grep -qsiE "^[[:space:]]*Crash(Reboot|Shell|Action)[[:space:]]*=[[:space:]]*[^[:space:]fn0]" /etc/systemd/system.conf '\
'/etc/systemd/system.conf.d/*.conf /run/systemd/system.conf.d/*.conf /usr/lib/systemd/system.conf.d/*.conf; '\
'then echo refused; else kill -ABRT 1 && echo sent; fi'
  # [^fn0]: a setting that is no, false, 0 or freeze leaves the freeze; anything else (yes, reboot, poweroff…) refuses
  out="$(lima shell --workdir / "${INSTANCE}" sudo timeout -k 5 20 sh -c "${freeze}" 2>/dev/null || true)"
  case "${out}" in
    sent) ;;
    refused) die "the guest's systemd is set to reboot or open a shell on a crash, and a guest that reboots ends the engine — nothing done" ;;
    *) die "the guest did not take the signal (${out:-no answer}) — nothing done" ;;
  esac
  sleep 3
  rc=0; why="$(pid1_state)" || rc=$?
  if [ "${rc}" = 3 ]; then
    ok "${why} — \`dgo engine recover\` boots it (the power agent does at its next two checks)"
    return 0
  fi
  say "${cy}the signal was sent, and PID 1 does not read frozen yet: ${why}${c0}"
  return 1
}
cmd_doctor() {
  ensure_runtime
  echo "macOS $(sw_vers -productVersion) $(uname -m) · $(sysctl -n hw.ncpu) cores · $(host_mem_gib) GiB"
  echo "lima:      ${LIMACTL} ($(lima --version 2>/dev/null))"
  echo "LIMA_HOME: ${LIMA_HOME}"
  echo "template:  ${TEMPLATE}"
  echo "sizing:    cpus=$(vm_cpus) mem=$(vm_mem)GiB disk=$(vm_disk)GiB  (BBOX_VM_CPUS/BBOX_VM_MEM/BBOX_VM_DISK override)"
  echo "rosetta:   $([ -n "$(rosetta_flags)" ] && echo present || echo absent)"
  echo "state:     $(state || true)"
  echo "socket:    $(host_socket)"
  provision_report
  forward_report
  [ "$(state)" = Running ] && lima shell "${INSTANCE}" sudo docker version --format '  engine:    Docker {{.Server.Version}} (API {{.Server.APIVersion}}, min {{.Server.MinAPIVersion}})' 2>/dev/null || true
}

# ── the pair tunnel's UDP forward: the chain, its three links, and how an older engine gets the rule ─
# engine.yaml is what a NEW engine is created from, and an instance keeps the config it was created
# with — so a Mac whose engine predates the rule has to be edited to match. What is reported is the
# CHAIN (see `udp_listening` above): the instance's rule, whether the guest listens, and whether the
# Mac holds the socket. Each fails on its own, and only the last one, with the middle one up, is a
# fault on this machine — the other states are "not yet", and the report says which step closes them.
forward_report() {
  local lan ports port bound held wanted handoff
  lan="$(lan_addr)"
  ports="$(instance_ports)"
  wanted="$(template_udp_json)"
  printf 'lan:       %s\n' "${lan:-none — this Mac has no default route, so nothing on the network can dial it}"
  if [ -n "${ports}" ]; then
    for port in ${ports}; do
      bound="no"; guest_udp_bound "${port}" && bound="yes"
      held="no";  udp_listening  "${port}" && held="yes"
      printf 'udp:       %s/udp from 0.0.0.0 — instance: declared · guest listening: %s · Mac socket: %s\n' "${port}" "${bound}" "${held}"
      if [ "${bound}" = no ]; then
        printf '           the office has not published it yet: `dgo run` writes DGO_WG_PUBLISH_PORT /\n'
        printf '           DGO_WG_PUBLISH_BIND=0.0.0.0 and dgo-net then listens. Lima opens the Mac socket\n'
        printf '           only after that (a rule is bound at startup only with `static: true`, TCP only)\n'
      elif [ "${held}" = no ]; then
        printf '           the guest listens and the Mac holds nothing — two candidates, in this order:\n'
        printf '             1. macOS incoming-connection consent denied: System Settings → Network → Firewall → Options\n'
        printf '             2. LIMA_SSH_PORT_FORWARDER=true: the SSH forwarder cannot do UDP at all\n'
      fi
    done
  else
    printf 'udp:       none — this engine forwards TCP only, so the guest can only DIAL\n'
    [ -n "${wanted}" ] && [ "${wanted}" != "[]" ] && printf '           the template declares it; apply it to this instance: ./dgo engine forwards --apply\n'
  fi
  handoff="$(guest_udp_handoff)"
  if [ -n "${handoff}" ]; then
    printf 'guest:     BBOX_HOST_LAN_ADDR=%s BBOX_HOST_UDP_PORT=%s → hooks/prepare declares this office dialable\n' "${handoff%% *}" "${handoff##* }"
  else
    printf 'guest:     no handoff — hooks/prepare keeps DGO_WG_DIAL_ONLY=engine-guest\n'
  fi
}

# Applying it to an engine that already exists. `limactl edit` refuses a RUNNING instance, so the
# order is stop → edit → start, and the office is down for the length of a boot. Nothing in this
# stack declares a restart policy, so no container comes back on its own: the same run calls
# `dgo run` afterwards. Run it from the Mac's Terminal, never from inside the office — the guest it
# stops is the one an agent inside that office is running in.
#
# What this converges is the DECLARATION (the instance's lima.yaml) and nothing else. The socket is
# not the target and never a reason to restart: it appears by itself once the office publishes the
# port and something in the guest listens (see the chain above). An office that already declares the
# rule therefore costs nothing here — no stop, no downtime.
cmd_forwards_apply() {
  local declared want_json want_ports
  declared="$(instance_ports)"
  want_json="$(template_udp_json)"
  want_ports="$(printf '%s' "${want_json}" | /usr/bin/python3 -c 'import json,sys; print(" ".join(str(r["guestPort"]) for r in json.load(sys.stdin)))' 2>/dev/null || true)"
  [ -n "${want_ports}" ] || die "engine.yaml declares no UDP port forward — nothing to apply"
  if [ "${declared}" = "${want_ports}" ]; then
    ok "this instance already declares ${want_ports}/udp — nothing to edit (no restart)"
    forward_report
    post_run_udp_note
    return 0
  fi
  say "this STOPS the office and boots it again (a Lima instance can only be edited while stopped)"
  cmd_stop
  lima edit --tty=false "${INSTANCE}" --set ".portForwards += ${want_json}" \
    || die "limactl edit refused — the instance is still stopped; bring it back with: dgo engine start"
  ok "instance config updated: $(instance_ports)"
  cmd_start
  say "bringing the office back up (no service here restarts by itself after a guest reboot)…"
  "${REPO_ROOT}/dgo" run || say "${cy}dgo run reported an issue — run it again from this Terminal${c0}"
  forward_report
  post_run_udp_note
}

cmd_forwards() {
  ensure_runtime
  case "${1:-}" in
    ""|status|--status) forward_report ;;
    apply|--apply)      cmd_forwards_apply ;;
    *) die "usage: dgo engine forwards [status|--apply]" ;;
  esac
}

# DGO_GUEST_TIMEOUT is one hand-off's limit (cmd_exec, guest_shell): read once here and out of the environment for
# every verb, so nothing this script starts — the office's host daemons, `engine start`, `doctor`'s `dgo run` —
# carries a limit a caller set for one call (DGO-1783).
GUEST_LIMIT_ASKED="${DGO_GUEST_TIMEOUT:-${BBOX_GUEST_TIMEOUT:-}}"; unset DGO_GUEST_TIMEOUT BBOX_GUEST_TIMEOUT   # its former name: until cli-108
cmd="${1:-}"; shift || true
case "${cmd}" in
  start)   cmd_start "$@" ;;
  exec)    cmd_exec "$@" ;;
  shell)   cmd_shell "$@" ;;
  stop)    cmd_stop ;;
  status)  cmd_status ;;
  socket)  cmd_socket ;;
  doctor)  cmd_doctor ;;
  forwards) cmd_forwards "$@" ;;
  provision) cmd_provision "$@" ;;
  power)   cmd_power "$@" ;;
  health)  cmd_health ;;
  recover) cmd_recover "$@" ;;
  freeze-for-recovery) cmd_freeze_for_recovery ;;
  destroy) cmd_destroy "$@" ;;
  ""|-h|--help|help) sed -n '2,24p' "$0" ;;
  *) die "unknown: dgo engine ${cmd}  (start|stop|status|shell|socket|doctor|forwards|power|health|recover|freeze-for-recovery|destroy)" ;;
esac
