#!/usr/bin/env bash
# host-power.sh — a laptop that runs an office stays on, stays cool, and comes back by itself (DGO-1750).
#
#   bash scripts/host-power.sh status [--machine]   # what this host does now: sleep, lid, heat, panic, watchdog, wake
#   ./dgo host-power install                       # declare it on the host (host policy; gets root itself: as-host-root.sh)
#   ./dgo host-power uninstall                     # take it off again
#   host-power.sh guard [--once]                    # the heat guard itself — run by its unit, as root
#
# WHY. The Dell (portable-ubuntu, i7-5500U, Ubuntu 26.04) powered off again and again with nothing in its journal:
# its own memory log read 98°C, 100°C and 101°C in the last samples before its three last stops (11-05 12:42Z,
# 11-09 21:50Z, 11-10 09:32Z), at a load of 2–4 with turbo on. The laptop's controller cuts the power before the
# kernel's 105°C trip, so nothing is logged. thermald runs there and binds no zone, so it never acts. A stopgap
# container (privileged, by hand) held it at 57–69°C from 09:45Z; this is the same guard, declared, on the host.
#
# WHAT install DECLARES (every file names this script; uninstall removes exactly these):
# 1. The heat guard: a host unit (dgo-heat-guard.service, Restart=always), started before the engine (the kernel
#    turns turbo back on at every boot, and the containers' start is the hottest minute) and running `guard`:
#    turbo off, and a CPU ceiling (intel_pstate max_perf_pct) that falls as the CPU warms — 75% under 76°C, 55%
#    from 76, 40% from 83, 25% from 88 — read from the CPU's own sensors (coretemp) where there are any.
# 2. Back by itself after a power loss: the guard keeps the clock's wake alarm armed ten minutes ahead, so a
#    machine whose power was cut (the firmware's heat cut-off, a pulled plug) is switched on again where the
#    firmware honours the alarm. A CLEAN stop clears it — a laptop the owner shuts down stays down.
# 3. A frozen or panicked kernel restarts the machine: kernel.panic=10, softlockup_panic=1, hardlockup_panic=1
#    (/etc/sysctl.d), and the chipset's hardware watchdog (iTCO_wdt — Ubuntu blacklists it, so the unit loads it by
#    name at every start) fed by systemd (RuntimeWatchdogSec=30s, RebootWatchdogSec=2min): a hung host is reset.
# 4. It never sleeps by itself: sleep, suspend, hibernate and hybrid-sleep masked; the lid and idleness ignored
#    (a logind drop-in) — on AC, on battery and docked.
# 5. A lost network does not flood its logs: the engine's per-query DNS warnings while it is gone are dropped by
#    journald (a docker.service drop-in, DGO-3095).
# A host with no battery is not a laptop: install refuses there unless HOST_POWER_FORCE=1 (a server has its own
# posture, scripts/ops/host-baseline.sh). Nothing here touches the BIOS; what only the firmware can do (power on
# when AC returns) is the owner's, on DGO-1409.
set -uo pipefail
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
# Every host path is under ROOT: "" on a host; a test points it at a folder shaped like one.
ROOT="${HOST_POWER_ROOT:-}"
UNIT="dgo-heat-guard"
LIB="/usr/local/lib/dgo/host-power.sh"
LOGIND="/etc/systemd/logind.conf.d/90-dgo-laptop.conf"
ENGINE_LOG="/etc/systemd/system/docker.service.d/30-dgo-quiet-outage.conf"
FILES=(
  "/etc/systemd/system/${UNIT}.service"
  "/etc/sysctl.d/90-dgo-recover.conf"
  "/etc/modules-load.d/dgo-watchdog.conf"
  "/etc/systemd/system.conf.d/90-dgo-watchdog.conf"
  "${LOGIND}"
  "${ENGINE_LOG}"
  "${LIB}"
)
SLEEP_TARGETS="sleep.target suspend.target hibernate.target hybrid-sleep.target"
PSTATE="/sys/devices/system/cpu/intel_pstate"
RTC="/sys/class/rtc/rtc0/wakealarm"
say() { echo "[host-power] $*"; }
die() { echo "[host-power] error: $*" >&2; exit 1; }

# ── the guard ──────────────────────────────────────────────────────────────────────────────────────────────────
# The ceiling for a temperature (°C). The steps are the stopgap's, measured on the Dell: 75°C → 62°C in 20 s.
set_ceiling() {   # CEIL = the ceiling for $1 °C
  if [ "$1" -ge 88 ]; then CEIL=25
  elif [ "$1" -ge 83 ]; then CEIL=40
  elif [ "$1" -ge 76 ]; then CEIL=55
  else CEIL=75
  fi
}
ceiling() { set_ceiling "$1"; echo "${CEIL}"; }

# The hottest CPU sensor, in whole °C: the coretemp chip's when the host has one (a disk's or a stuck sensor
# would hold the CPU down for nothing), every sensor otherwise. 0 when none can be read — the guard then keeps
# turbo off at 75%, never full speed.
#
# WHAT A LOOK COSTS (DGO-3095). The guard looks every 3 s, all day, on a laptop that should rest: measured on the Dell
# 2026-12-09, 2.3 % of a core at Nice -5 — each look started 10–15 processes (a subshell for the sensors, a `cat` per
# sensor's name and per reading, a subshell for the ceiling) and wrote both settings. Now a look is bash's own reads
# into variables: no process; the sensors' folders are found every 20th look, not every look — and at once when they
# read nothing (renumbered); a setting is read each look and written only when it is not what the guard wants, so
# anything that put it back (intel_pstate's own re-init, a power daemon) is overruled at the next look, as before,
# not a minute later (the second reader). What is left per look is the one `sleep`. The 3 s stay: the laptop's
# controller cuts the power before the kernel's trip, so a fast climb must meet a ceiling within seconds.
sensors() {   # SENSORS = the CPU's sensor folders
  local d n
  SENSORS=()
  for d in "${ROOT}"/sys/class/hwmon/hwmon*; do
    n=""; { read -r n < "$d/name"; } 2>/dev/null
    [ "$n" = coretemp ] && SENSORS+=("$d")
  done
  [ "${#SENSORS[@]}" -gt 0 ] || SENSORS=("${ROOT}"/sys/class/hwmon/hwmon*)
}
read_hottest() {   # HOT = the hottest reading of SENSORS, whole °C
  local t=0 f v d
  for d in "${SENSORS[@]}"; do
    for f in "$d"/temp*_input; do
      [ -r "$f" ] || continue
      v=""; { read -r v < "$f"; } 2>/dev/null
      case "$v" in ''|*[!0-9]*) continue ;; esac
      [ "$v" -gt "$t" ] && t="$v"
    done
  done
  HOT=$((t / 1000))
}
hottest() { sensors; read_hottest; echo "${HOT}"; }

arm_alarm() {   # ten minutes ahead, relative to the clock's own time (right whether it keeps UTC or local time)
  [ -w "${ROOT}${RTC}" ] || return 0
  { echo 0 > "${ROOT}${RTC}"; echo +600 > "${ROOT}${RTC}"; } 2>/dev/null
}

clear_alarm() { [ -w "${ROOT}${RTC}" ] && { echo 0 > "${ROOT}${RTC}"; } 2>/dev/null; return 0; }

guard_step() {   # guard_step <n>: one look; every 20th finds the sensors again, re-arms the wake alarm and prints a line
  local n="$1" turbo pct
  if [ $((n % 20)) -eq 1 ] || [ "${#SENSORS[@]}" -eq 0 ]; then sensors; fi
  read_hottest
  [ "${HOT}" -eq 0 ] && [ $((n % 20)) -ne 1 ] && { sensors; read_hottest; }      # renumbered: find them now
  set_ceiling "${HOT}"
  turbo=""; { read -r turbo < "${ROOT}${PSTATE}/no_turbo"; } 2>/dev/null
  pct=""; { read -r pct < "${ROOT}${PSTATE}/max_perf_pct"; } 2>/dev/null
  if [ "${turbo}" != 1 ] || [ "${pct}" != "${CEIL}" ]; then
    { echo 1 > "${ROOT}${PSTATE}/no_turbo"; echo "${CEIL}" > "${ROOT}${PSTATE}/max_perf_pct"; } 2>/dev/null
    turbo=""; { read -r turbo < "${ROOT}${PSTATE}/no_turbo"; } 2>/dev/null
    pct=""; { read -r pct < "${ROOT}${PSTATE}/max_perf_pct"; } 2>/dev/null
  fi
  if [ $((n % 20)) -eq 1 ]; then
    arm_alarm
    case "${turbo}" in 1) turbo=off ;; 0) turbo=ON ;; *) turbo="not settable here" ;; esac
    echo "$(date -u +%FT%TZ) temp=${HOT}C max_perf=${pct:--}% turbo=${turbo}"
  fi
}
SENSORS=()

guard() {
  [ -d "${ROOT}${PSTATE}" ] || say "no intel_pstate here — the ceiling cannot be set; the wake alarm is still kept"
  # the recovery settings are also files (install); set again here so a host that lost them keeps them
  if [ -z "${ROOT}" ]; then
    sysctl -q -w kernel.panic=10 kernel.softlockup_panic=1 kernel.hardlockup_panic=1 2>/dev/null || true
  fi
  local n=0
  while :; do
    n=$((n + 1))
    guard_step "$n"
    [ "${1:-}" = --once ] && return 0
    sleep "${HOST_POWER_EVERY:-3}"
  done
}

# ── what install writes ────────────────────────────────────────────────────────────────────────────────────────
render() {   # render <path>: the content declared for that file
  case "$1" in
    "/etc/systemd/system/${UNIT}.service") cat <<EOF
# DGO-1750 — written by \`dgo host-power install\` (scripts/host-power.sh); removed by \`dgo host-power uninstall\`.
[Unit]
Description=DGO heat guard: no turbo, a CPU ceiling that falls as the laptop warms, the wake alarm kept
# before the engine: the kernel turns turbo back on at every boot, and the office's start is the hottest minute
Before=docker.service

[Service]
# the hardware watchdog, by name: Ubuntu blacklists iTCO_wdt, so modules-load.d alone does not load it
ExecStartPre=-/sbin/modprobe iTCO_wdt
ExecStart=/bin/bash ${LIB} guard
# a CLEAN stop (shutdown, reboot, uninstall) clears the wake alarm: a laptop the owner shuts down stays down
ExecStopPost=/bin/bash ${LIB} clear-alarm
Restart=always
RestartSec=5
Nice=-5

[Install]
WantedBy=multi-user.target
EOF
    ;;
    /etc/sysctl.d/90-dgo-recover.conf) cat <<'EOF'
# DGO-1750 — a frozen or panicked kernel restarts the machine instead of sitting dead (dgo host-power).
kernel.panic = 10
kernel.softlockup_panic = 1
kernel.hardlockup_panic = 1
EOF
    ;;
    /etc/modules-load.d/dgo-watchdog.conf) cat <<'EOF'
# DGO-1750 — the chipset's hardware watchdog (dgo host-power). Ubuntu blacklists it, so the heat guard's unit
# also loads it by name at every start; this line is for a distribution that does not.
iTCO_wdt
EOF
    ;;
    /etc/systemd/system.conf.d/90-dgo-watchdog.conf) cat <<'EOF'
# DGO-1750 — systemd feeds the hardware watchdog; a host that stops feeding it is reset (dgo host-power).
[Manager]
RuntimeWatchdogSec=30s
RebootWatchdogSec=2min
EOF
    ;;
    "${LOGIND}") cat <<'EOF'
# DGO-1750 — an office never sleeps by itself: the lid and idleness are ignored (dgo host-power).
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
HandleSuspendKey=ignore
HandleHibernateKey=ignore
IdleAction=ignore
EOF
    ;;
    "${ENGINE_LOG}") cat <<'EOF'
# DGO-3095 — written by `dgo host-power install` (scripts/host-power.sh); removed by `dgo host-power uninstall`.
# A network outage does not flood the logs. A laptop loses its network (Wi-Fi, a lid, a move), and while it is gone
# the engine's DNS logs one warning for every name a container asks: on the Dell, 2026-12-09, 375,642 lines of
# `[resolver] connect failed … network is unreachable` in 24 h, the journal past its cap and syslog's copy 662 MB.
# journald drops exactly those lines (systemd 253 and later; an older one ignores the key), every other line of the
# engine stays. A rate limit could not do it: journald multiplies a unit's burst by up to ~4.5 on a disk with room.
# From the engine's next start. (`.` for each space: one pattern, however the value is split.)
[Service]
LogFilterPatterns=~connect.failed.*network.is.unreachable
EOF
    ;;
    "${LIB}") cat "${SELF}" ;;
    *) return 1 ;;
  esac
}

laptop() { ls "${ROOT}"/sys/class/power_supply/BAT* >/dev/null 2>&1; }

CHANGED=()
install_files() {   # writes every declared file under ROOT; records and prints each one that changed
  local f tmp rc=0
  for f in "${FILES[@]}"; do
    mkdir -p "$(dirname "${ROOT}${f}")" || { rc=1; continue; }
    tmp="${ROOT}${f}.dgo-new"
    if ! render "$f" > "$tmp"; then rm -f "$tmp"; rc=1; continue; fi
    if cmp -s "$tmp" "${ROOT}${f}" 2>/dev/null; then rm -f "$tmp"; continue; fi
    if chmod 0644 "$tmp" && mv -f "$tmp" "${ROOT}${f}"; then CHANGED+=("$f"); echo "  wrote ${f}"; else rm -f "$tmp"; rc=1; fi
  done
  return "$rc"
}

changed() { local c; for c in "${CHANGED[@]+"${CHANGED[@]}"}"; do [ "$c" = "$1" ] && return 0; done; return 1; }

# The Dell's hand-made sampler (DGO-1122, 2026-11-02): a user's crontab line that ran ~/dgo-memlog/sample.sh every
# minute, outside the office (msg 825 ask 7: «everything it runs an app of the office»). The machine app records that
# minute now — load, memory, swap and the CPU package's heat (platform-base/machine/history.py, `dgo machine week`) —
# so install takes the line off the host. Only that line: a crontab that cannot be read is left as it is, and the
# sampler's log stays where it is.
MEMLOG_CRON="dgo-memlog/sample.sh"
retire_memlog() {
  local tab user cur keep
  # a fixed string in the C locale: a line that is not valid UTF-8 (a Latin-1 comment) is kept, never withheld
  for tab in "${ROOT}"/var/spool/cron/crontabs/*; do
    [ -f "$tab" ] && LC_ALL=C grep -qF -- "${MEMLOG_CRON}" "$tab" 2>/dev/null || continue
    user="$(basename "$tab")"
    if [ -n "${ROOT}" ]; then
      LC_ALL=C grep -vF -- "${MEMLOG_CRON}" "$tab" > "$tab.dgo-new"; mv -f "$tab.dgo-new" "$tab"
    else
      cur="$(crontab -u "$user" -l 2>/dev/null)" || continue
      keep="$(printf '%s\n' "$cur" | LC_ALL=C grep -vF -- "${MEMLOG_CRON}")"
      if [ -n "$keep" ]; then
        printf '%s\n' "$keep" | crontab -u "$user" - || continue
      else
        crontab -u "$user" -r || continue                     # it was the only line: no crontab is left
      fi
    fi
    say "retired ${user}'s hand-made sampler (${MEMLOG_CRON}, DGO-1122): the machine app records its minute; its log stays"
  done
}

install() {
  [ -n "${ROOT}" ] || [ "$(id -u)" = 0 ] || die "this writes host policy and needs root: ./dgo host-power install gets it itself (sudo, or this host's docker engine)"
  laptop || [ "${HOST_POWER_FORCE:-}" = 1 ] || die "no battery here: not a laptop (HOST_POWER_FORCE=1 to declare it anyway)"
  [ -d "${ROOT}${PSTATE}" ] || say "no intel_pstate on this host: the heat ceiling cannot be set here (the rest is declared)"
  install_files || die "a file could not be written"
  retire_memlog
  [ -n "${ROOT}" ] && return 0                     # a test stops at the files
  local t
  for t in ${SLEEP_TARGETS}; do systemctl mask -q "$t" 2>/dev/null; done
  sysctl -q --system >/dev/null 2>&1 || true
  modprobe iTCO_wdt 2>/dev/null || say "iTCO_wdt did not load (no TCO watchdog on this chipset?) — a kernel that panics still restarts"
  systemctl daemon-reload
  if changed /etc/systemd/system.conf.d/90-dgo-watchdog.conf; then
    systemctl daemon-reexec 2>/dev/null || true    # systemd re-reads RuntimeWatchdogSec only on a re-exec
  fi
  if changed "${LOGIND}"; then
    systemctl reload systemd-logind 2>/dev/null || systemctl kill -s HUP systemd-logind 2>/dev/null || true
  fi
  systemctl enable -q "${UNIT}.service" 2>/dev/null
  if changed "${LIB}" || changed "/etc/systemd/system/${UNIT}.service"; then
    systemctl restart "${UNIT}.service" || die "${UNIT}.service did not start: journalctl -u ${UNIT}"
  else
    systemctl start "${UNIT}.service" || die "${UNIT}.service did not start: journalctl -u ${UNIT}"
  fi
  say "installed. Undo: ./dgo host-power uninstall"
  status
}

uninstall() {
  [ -n "${ROOT}" ] || [ "$(id -u)" = 0 ] || die "this removes host policy and needs root: ./dgo host-power uninstall gets it itself"
  [ -n "${ROOT}" ] || systemctl disable --now "${UNIT}.service" >/dev/null 2>&1 || true
  clear_alarm
  local f
  for f in "${FILES[@]}"; do rm -f "${ROOT}${f}"; done
  [ -n "${ROOT}" ] && return 0
  systemctl daemon-reload
  say "removed; the sleep targets stay masked (unmask them by hand if the machine should sleep again)"
}

# ── status ─────────────────────────────────────────────────────────────────────────────────────────────────────
status() {
  local machine="${1:-}" k v bad=0 masked=0 t wd
  local -a rows=()
  row() { rows+=("$1=$2"); }
  laptop && row laptop yes || row laptop no
  for t in ${SLEEP_TARGETS}; do [ "$(systemctl is-enabled "$t" 2>/dev/null)" = masked ] && masked=$((masked + 1)); done
  row sleep_masked "${masked}/4"
  row lid "$(grep -hs '^HandleLidSwitch=' "${ROOT}"/etc/systemd/logind.conf "${ROOT}"/etc/systemd/logind.conf.d/*.conf | tail -1 | cut -d= -f2)"
  row guard "$(systemctl is-active "${UNIT}.service" 2>/dev/null || true)"
  row temp_c "$(hottest)"
  row no_turbo "$(cat "${ROOT}${PSTATE}/no_turbo" 2>/dev/null || echo -)"
  row max_perf_pct "$(cat "${ROOT}${PSTATE}/max_perf_pct" 2>/dev/null || echo -)"
  row panic "$(cat "${ROOT}/proc/sys/kernel/panic" 2>/dev/null || echo -)"
  row panic_persisted "$([ -f "${ROOT}/etc/sysctl.d/90-dgo-recover.conf" ] && echo yes || echo no)"
  # a watchdog is expected only where one can exist: the module loaded and found no device (an AMD laptop, a
  # firmware that locks the reboot bit) is «none on this host», never a fault that nothing could fix
  if ls "${ROOT}"/dev/watchdog0 >/dev/null 2>&1; then wd=present
  elif [ -d "${ROOT}/sys/module/iTCO_wdt" ]; then wd=none-on-this-host
  elif [ -z "${ROOT}" ] && modinfo -n iTCO_wdt >/dev/null 2>&1; then wd=absent
  else wd=none-on-this-host; fi
  row watchdog "${wd}"
  row watchdog_fed "$(systemctl show -p RuntimeWatchdogUSec --value 2>/dev/null | sed 's/^$/-/')"
  v="$(cat "${ROOT}${RTC}" 2>/dev/null)"; row wake_alarm "${v:-none}"
  if [ "${machine}" = --machine ]; then printf '%s\n' "${rows[@]}"; return 0; fi
  for k in "${rows[@]}"; do printf '  %-16s %s\n' "${k%%=*}" "${k#*=}"; done
  laptop || { say "not a laptop: nothing is declared here"; return 0; }
  [ "${masked}" = 4 ] || bad=1
  systemctl is-active -q "${UNIT}.service" 2>/dev/null || bad=1
  [ -f "${ROOT}/etc/sysctl.d/90-dgo-recover.conf" ] || bad=1
  [ "${wd}" != absent ] || bad=1
  if [ "${bad}" = 0 ]; then say "this laptop stays on, cool, and comes back by itself"
  else say "not all of it is in place — fix: ./dgo host-power install (it gets root itself)"; fi
  return "${bad}"
}

case "${1:-status}" in
  status)      shift || true; status "${1:-}" ;;
  guard)       shift; guard "${1:-}" ;;
  clear-alarm) clear_alarm ;;
  install)     install ;;
  uninstall)   uninstall ;;
  render)      render "${2:?render <path>}" ;;
  ceiling)     ceiling "${2:?ceiling <°C>}" ;;
  *) die "usage: host-power.sh status [--machine] | install | uninstall | guard [--once]" ;;
esac
