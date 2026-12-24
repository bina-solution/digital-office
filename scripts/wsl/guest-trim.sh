#!/usr/bin/env bash
# guest-trim.sh — the WSL guest gives C: back what it frees, by itself, from inside the guest (DGO-3991).
#
#     guest-trim.sh tick                     one pass: what the guest's own timer runs every five minutes
#     guest-trim.sh status                   the last trim, how the disk is mounted now, and the timer
#     guest-trim.sh install [--office DIR]   as root: this script onto the distro's own disk, the unit and its timer
#                                            (idempotent; scripts/follow.sh install runs it, so every `dgo run` in a
#                                            guest does). DIR is the office's checkout: its data/power takes the state
#     guest-trim.sh uninstall                as root: the unit, the timer and the copy gone
#
# WHY. The distro's disk is one sparse file on C: (ext4.vhdx). What is deleted inside goes back to C: only when the guest
# TELLS the disk, by a discard. Until this script only Windows asked for that (scripts/windows/platform-disk-trim.ps1,
# through wsl.exe -u root), and wsl.exe cannot get in exactly when the guest is short of memory: on 2026-12-22/23 every
# one of its trims failed (Wsl/Service/0x8007274c), while the disk was mounted without `discard` by hand — and C: lost
# 0.7–2.6 GB an hour with the office's data not growing at all, down to 2.5 GB.
#
# MEASURED ON THE HP, 2026-12-23 04:46Z, one 300 MB file written, synced and emptied, C: read by statfs:
#   mounted without discard                    3,933 → 3,624 → 3,618 MB: nothing comes back until a trim
#   mounted with discard, limit 1 MiB (twice)  3,931 → 3,631 → 3,931 MB: all of it, within seconds
#   fstrim from inside the guest               12 s, with no wsl.exe
#
# WHAT AN ORDINARY TRIM SKIPS. ext4 marks a group of blocks «trimmed» and skips it at the next fstrim; while the disk is
# mounted with discard nothing takes the mark off (5.15), so a discard the host dropped is never asked again, and small
# deletes that together free a whole 1 MiB block are never told: such a trim says «0 B». A trim with a SMALLER least size
# than the one before it skips nothing (ext4_trim_all_free: minblocks < s_last_trim_minblks). So a trim here is two: one
# with the largest least size there is (128 MiB, a group: ~1 s), then the one that counts. On the HP, 2026-12-23 04:38Z:
# 806.8 GiB of free blocks told in 392 s at idle priority (every trim before it: 368 at most), C: 3,918 → 7,045 MB, the
# file 216 → 213 GiB. What it holds beyond its data after that (157 GiB) is 1 MiB blocks still partly in use: only an
# offline compaction moves those (DGO-3876).
#
# WHAT A PASS DOES (root; a few ms when nothing is due):
#   1. each discard is kept within 1 MiB: a longer one that crosses a block the file never allocated is dropped by the
#      host for good (microsoft/WSL#42179). The limit lives until the VM restarts, so every pass looks.
#   2. the root is mounted with `discard`, WSL's own default, put back when a hand took it away: from there every delete
#      goes back at once. Never without the limit, never on a root mounted read-only, and with the options the root has
#      now, not /etc/fstab's. (DGO_GUEST_DISCARD=keep leaves it alone.)
#   3. a trim when one is due: the first pass of a VM's life, when the office asks (data/power/fstrim.request), when this
#      pass put `discard` back, once a day, every two hours while C: is under 20 GB (DGO_GUEST_TRIM_MIN_GB), and every
#      hour while the disk stays without discard. One that failed is tried again after ten minutes. A pass that cannot
#      write down that it trims does not trim: it would trim at every pass.
#   4. the trim's state: /run/dgo/guest-trim.json, and guest-trim.json in the data/power of every office of this guest,
#      which the hourly progress reads.
#
# Nothing is ever deleted: a trim tells the disk which blocks are free already.
set -uo pipefail

PROC="${GT_PROC:-/proc}"
SYS="${GT_SYS:-/sys}"
RUN_DIR="${GT_RUN:-/run/dgo}"
ETC_DIR="${GT_ETC:-/etc}"
LIB_DIR="${GT_LIB:-/usr/local/lib/dgo}"
UNIT=dgo-guest-trim
LIMIT=1048576
HOUR=3600
DAY=86400

# The office's own settings, when a person wrote any (DGO_GUEST_TRIM_MIN_GB, DGO_GUEST_DISCARD, and GT_C where Windows'
# drive is mounted elsewhere): install never writes this file
[ -r "${ETC_DIR}/dgo/guest-trim.env" ] && . "${ETC_DIR}/dgo/guest-trim.env"
C_DIR="${GT_C:-/mnt/c}"

num() {   # num VALUE DEFAULT — a whole number of 1–15 digits, or the default
  case "$1" in ''|*[!0-9]*|????????????????*) printf '%s' "$2" ;; *) printf '%s' "$((10#$1))" ;; esac
}
MIN_GB="$(num "${DGO_GUEST_TRIM_MIN_GB:-}" 20)"
DISCARD="${DGO_GUEST_DISCARD:-online}"

say() { printf '[guest-trim] %s\n' "$*"; }
die() { printf '[guest-trim] %s\n' "$*" >&2; exit 1; }
is_wsl() { grep -qi microsoft "${PROC}/sys/kernel/osrelease" 2>/dev/null; }

#: the data/power of each office installed here, one a line. An office may live on C:, whose mount can hang: every touch
#: of these folders is bounded (timeout), as every look at C: is.
powers() {
  local o
  while IFS= read -r o; do [ -n "${o}" ] && printf '%s/data/power\n' "${o}"; done < "${ETC_DIR}/dgo/guest-trim.offices" 2>/dev/null
}

#: the root's device and its mount options, from the kernel's own table (the last line for «/» is the one in force)
root_row() { awk '$2 == "/" { d = $1; o = $4 } END { if (d) print d, o }' "${PROC}/mounts" 2>/dev/null; }
has_discard() { case ",$1," in *,discard,*|*,discard=*) return 0 ;; esac; return 1; }

#: C:'s free bytes, or -1 when it could not be read. A folder that is no mount of its own is the guest's disk, not C:.
c_free() {
  local v=""
  if awk -v d="${C_DIR}" '$2 == d { f = 1 } END { exit !f }' "${PROC}/mounts" 2>/dev/null; then
    v="$(timeout 5 stat -f -c '%a %S' "${C_DIR}" 2>/dev/null | awk 'NF == 2 { printf "%.0f", $1 * $2 }')"
  fi
  num "${v}" -1
}

#: keep each discard of this device within LIMIT; 0 when it is so now. A partition's queue is its whole disk's.
limited() {
  local n q
  n="$(basename "$1")"
  for q in "${SYS}/block/${n}/queue" "$(readlink -f "${SYS}/class/block/${n}" 2>/dev/null)/../queue"; do
    [ -f "${q}/discard_max_bytes" ] || continue
    [ "$(num "$(cat "${q}/discard_max_bytes" 2>/dev/null)" 0)" -le "${LIMIT}" ] || echo "${LIMIT}" 2>/dev/null > "${q}/discard_max_bytes"
    [ "$(num "$(cat "${q}/discard_max_bytes" 2>/dev/null)" 0)" -le "${LIMIT}" ]; return
  done
  return 1
}

cmd_tick() {
  local dev opts now last=0 code=0 free why="" acted="" out="" start rc=0 online=false limit=false doc p again
  now="$(date +%s)"
  read -r dev opts <<<"$(root_row)"
  [ -n "${dev:-}" ] || die "no row for / in ${PROC}/mounts"
  mkdir -p "${RUN_DIR}" 2>/dev/null || true
  { exec 9>"${RUN_DIR}/guest-trim.lock"; } 2>/dev/null || die "cannot write in ${RUN_DIR}: nothing was done"
  flock -n 9 || return 0                                    # a trim still running is left to finish

  if limited "${dev}"; then limit=true; else acted="the discard limit of ${dev} could not be set"; fi
  has_discard "${opts}" && online=true
  case ",${opts}," in
    *,ro,*) ;;                                              # read-only on purpose or by an error: not ours to touch
    *) if [ "${online}" = false ] && [ "${DISCARD}" = online ] && [ "${limit}" = true ]; then
         mount -o "remount,${opts},discard" "${dev}" / 2>/dev/null || true
         read -r dev again <<<"$(root_row)"                 # what the kernel says now, not what mount answered
         if has_discard "${again}"; then online=true; why=mount; acted="${acted}${acted:+, }mounted with discard again"
         else acted="${acted}${acted:+, }could not mount with discard"; fi
       fi ;;
  esac

  # «<when the last trim ended, or began when it never ended> <its exit>». A time ahead of the clock is no time.
  read -r last code < "${RUN_DIR}/guest-trim.last" 2>/dev/null || true
  last="$(num "${last:-}" 0)"; code="$(num "${code:-}" 0)"; [ "${last}" -le "${now}" ] || last=0
  free="$(c_free)"
  while IFS= read -r p; do
    if timeout 5 test -e "${p}/fstrim.request"; then
      timeout 5 rm -f "${p}/fstrim.request" 2>/dev/null && ! timeout 5 test -e "${p}/fstrim.request" && why=asked
    fi
  done <<<"$(powers)"
  if [ -n "${why}" ]; then :
  elif [ "${last}" = 0 ]; then why=boot
  elif [ "${code}" != 0 ]; then [ $((now - last)) -lt 600 ] || why=again
  elif [ $((now - last)) -ge "${DAY}" ]; then why=daily
  elif [ "${online}" = false ] && [ $((now - last)) -ge "${HOUR}" ]; then why=nodiscard
  elif [ "${free}" -ge 0 ] && [ "${free}" -lt $((MIN_GB * 1073741824)) ] && [ $((now - last)) -ge $((2 * HOUR)) ]; then why=low
  fi
  if [ -n "${why}" ]; then
    # written BEFORE the trim, as one that failed: a pass that is killed half-way is tried again, never every pass
    { printf '%s 1\n' "${now}" > "${RUN_DIR}/guest-trim.last"; } 2>/dev/null || die "cannot write in ${RUN_DIR}: not trimmed"
    start="${now}"
    nice -n 10 ionice -c3 timeout 300 fstrim -m 128M / >/dev/null 2>&1 || true
    out="$(nice -n 10 ionice -c3 timeout 1200 fstrim -v / 2>&1)" || rc=$?
    out="$(printf '%s' "${out}" | LC_ALL=C tr -d '"\\' | LC_ALL=C tr -c '[:print:]' ' ' | cut -c1-200)"
    now="$(date +%s)"
    printf '%s %s\n' "${now}" "${rc}" > "${RUN_DIR}/guest-trim.last" 2>/dev/null
    doc="$(printf '{"at":%s,"why":"%s","exit":%s,"seconds":%s,"c_free_before":%s,"c_free_after":%s,"discard":%s,"limit":%s,"output":"%s"}' \
      "${now}" "${why}" "${rc}" "$((now - start))" "${free}" "$(c_free)" "${online}" "${limit}" "${out}")"
    while IFS= read -r p; do
      [ -n "${p}" ] || continue
      timeout 5 sh -c '[ -d "$2" ] && printf "%s\n" "$1" > "$2/guest-trim.json.tmp" && mv -f "$2/guest-trim.json.tmp" "$2/guest-trim.json"' \
        _ "${doc}" "${p}" 2>/dev/null || true
    done <<<"${RUN_DIR}
$(powers)"
    acted="${acted}${acted:+, }trim (${why}) exit ${rc}: ${out}"
  fi
  [ -z "${acted}" ] || say "${acted}"
  return 0
}

cmd_status() {
  local dev opts free
  cat "${RUN_DIR}/guest-trim.json" 2>/dev/null || say "no trim since this guest started"
  read -r dev opts <<<"$(root_row)"; free="$(c_free)"
  say "/ is ${dev:-?}, $(has_discard "${opts:-}" && echo "with discard: a delete goes back to C: at once" || echo "WITHOUT discard: a delete goes back only at the next trim"); C: $([ "${free}" -ge 0 ] && echo "has $((free / 1048576)) MB free" || echo "could not be read at ${C_DIR}")"
  command -v systemctl >/dev/null 2>&1 && systemctl is-active "${UNIT}.timer" 2>/dev/null | sed 's/^/[guest-trim] timer: /'
  return 0
}

put() {   # put FILE TEXT [MODE] — the text into FILE, whole or not at all: a timer never reads a half-written one
  printf '%s\n' "$2" > "$1.new" && chmod "${3:-0644}" "$1.new" && mv -f "$1.new" "$1" || die "cannot write $1"
}

cmd_install() {
  local office="" force=0 self stamp offices o kept=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --office) [ $# -ge 2 ] || die "install: --office names a folder"; office="${2%/}"; shift 2 ;;
      --force) force=1; shift ;;
      *) die "install: unknown argument $1" ;;
    esac
  done
  [ "$(id -u)" = 0 ] || [ "${force}" = 1 ] || die "install runs as root"
  [ "${force}" = 1 ] || is_wsl || die "this is not a WSL guest: its disk is no file on C:"
  command -v systemctl >/dev/null 2>&1 && [ -d "${GT_SYSTEMD_RUN:-/run/systemd/system}" ] \
    || die "the guest runs no systemd (/etc/wsl.conf [boot] systemd=true): there is no timer to install"
  self="$(readlink -f "${BASH_SOURCE[0]}")"
  mkdir -p "${LIB_DIR}" "${ETC_DIR}/dgo" "${ETC_DIR}/systemd/system" || die "cannot create ${LIB_DIR}"
  # every office of this guest, this one added; one whose folder is gone is dropped
  offices="${ETC_DIR}/dgo/guest-trim.offices"
  while IFS= read -r o; do
    [ -n "${o}" ] && [ "${o}" != "${office}" ] && [ -d "${o}" ] && kept="${kept}${o}"$'\n'
  done < <(cat "${offices}" 2>/dev/null)
  kept="${kept}${office}"; kept="${kept%$'\n'}"
  # what is installed, in one line, written last: where it matches, every step below was done and nothing is touched
  stamp="$(printf '%s %s' "$(sha256sum "${self}" | cut -c1-64)" "$(printf '%s' "${kept}" | sha256sum | cut -c1-64)")"
  if [ "$(cat "${ETC_DIR}/dgo/guest-trim.stamp" 2>/dev/null)" = "${stamp}" ] && cmp -s "${self}" "${LIB_DIR}/guest-trim.sh" \
     && systemctl is-enabled --quiet "${UNIT}.timer" 2>/dev/null && systemctl is-active --quiet "${UNIT}.timer" 2>/dev/null; then
    return 0
  fi
  # onto the distro's own disk: a guard read from the office's folder would stop with that folder's mount
  install -m 0755 "${self}" "${LIB_DIR}/guest-trim.sh.new" && mv -f "${LIB_DIR}/guest-trim.sh.new" "${LIB_DIR}/guest-trim.sh" \
    || die "cannot copy the guard to ${LIB_DIR}"
  put "${offices}" "${kept}"
  put "${ETC_DIR}/systemd/system/${UNIT}.service" "[Unit]
Description=DGO: give C: back what this guest freed (scripts/wsl/guest-trim.sh)

[Service]
Type=oneshot
ExecStart=${LIB_DIR}/guest-trim.sh tick
TimeoutStartSec=30min"
  put "${ETC_DIR}/systemd/system/${UNIT}.timer" "[Unit]
Description=DGO: one pass of the guest's disk trim every five minutes

[Timer]
OnBootSec=60s
OnUnitInactiveSec=5min
AccuracySec=15s

[Install]
WantedBy=timers.target"
  systemctl daemon-reload || die "systemctl daemon-reload failed"
  systemctl enable --now "${UNIT}.timer" >/dev/null 2>&1 || die "the timer did not start"
  systemctl start --no-block "${UNIT}.service" >/dev/null 2>&1 || true      # one pass now, not in five minutes
  put "${ETC_DIR}/dgo/guest-trim.stamp" "${stamp}"
  say "installed: ${LIB_DIR}/guest-trim.sh, ${UNIT}.timer (every 5 minutes)${office:+, state in ${office}/data/power/guest-trim.json}"
}

cmd_uninstall() {
  [ "$(id -u)" = 0 ] || [ -n "${GT_ETC:-}" ] || die "uninstall runs as root"
  systemctl disable --now "${UNIT}.timer" >/dev/null 2>&1 || true
  rm -f "${ETC_DIR}/systemd/system/${UNIT}.service" "${ETC_DIR}/systemd/system/${UNIT}.timer" \
        "${ETC_DIR}/dgo/guest-trim.offices" "${ETC_DIR}/dgo/guest-trim.stamp" "${LIB_DIR}/guest-trim.sh"
  systemctl daemon-reload >/dev/null 2>&1 || true
  say "removed (the disk stays mounted as it is until the guest restarts)"
}

case "${1:-}" in
  tick) cmd_tick ;;
  status) cmd_status ;;
  install) shift; cmd_install "$@" ;;
  uninstall) cmd_uninstall ;;
  *) sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
