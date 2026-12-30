#!/usr/bin/env bash
# test_guest_trim.sh — guest-trim.sh's pass and its install, against a made-up /proc, /sys and disk: fstrim, mount, stat
# and systemctl are stand-ins that write down how they were called (no root, no disk touched).
#   bash scripts/wsl/test_guest_trim.sh        exit 0 only when every case passes
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GUARD="${HERE}/guest-trim.sh"
T="$(mktemp -d)"; trap 'rm -rf "${T:?}"' EXIT
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); else fail=$((fail + 1)); printf 'FAIL  %s\n      %s\n' "$1" "$2"; fi; }

world() {   # world OPTIONS LIMIT C_FREE_MB
  rm -rf "${T:?}/w"; mkdir -p "${T}/w/proc/sys/kernel" "${T}/w/sys/block/sdc/queue" "${T}/w/run" "${T}/w/etc/dgo" "${T}/w/bin" \
    "${T}/w/lib" "${T}/w/systemd" "${T}/w/office/data/power"
  printf '/dev/sdc / ext4 %s 0 0\nC:\\134 %s 9p rw 0 0\n' "$1" "${T}/w/c" > "${T}/w/proc/mounts"
  echo "$2" > "${T}/w/sys/block/sdc/queue/discard_max_bytes"
  echo '93.184.216.54-microsoft-standard-WSL2' > "${T}/w/proc/sys/kernel/osrelease"
  echo "${T}/w/office" > "${T}/w/etc/dgo/guest-trim.offices"
  echo "$3 1048576" > "${T}/w/free"; echo 0 > "${T}/w/trim.exit"; : > "${T}/w/calls"; : > "${T}/w/holds"
  printf '#!/bin/sh\necho "fstrim $*" >> "%s/w/calls"\nprintf "/: 1.4 GiB \\"trimmed\\" \\033[0m\\r\\n"\nexit "$(cat "%s/w/trim.exit")"\n' "${T}" "${T}" > "${T}/w/bin/fstrim"
  # a mount that holds rewrites the table, as the kernel does; without «holds» it answers 0 and nothing changed
  printf '#!/bin/sh\necho "mount $*" >> "%s/w/calls"\n[ -e "%s/w/holds" ] && sed -i "1s/ext4 /ext4 discard,/" "%s/w/proc/mounts"\nexit 0\n' "${T}" "${T}" "${T}" > "${T}/w/bin/mount"
  printf '#!/bin/sh\ncat "%s/w/free"\n' "${T}" > "${T}/w/bin/stat"
  printf '#!/bin/sh\necho "systemctl $*" >> "%s/w/calls"\ncase "$1" in is-enabled|is-active) [ -f "%s/w/on" ] ;; enable) : > "%s/w/on" ;; daemon-reload) [ ! -f "%s/w/noreload" ] ;; esac\n' "${T}" "${T}" "${T}" "${T}" > "${T}/w/bin/systemctl"
  chmod +x "${T}/w/bin/"*
}
run() {   # run COMMAND [args] — with the made-up machine
  env PATH="${T}/w/bin:${PATH}" GT_PROC="${T}/w/proc" GT_SYS="${T}/w/sys" GT_RUN="${T}/w/run" GT_ETC="${T}/w/etc" GT_LIB="${T}/w/lib" \
    GT_C="${T}/w/c" GT_SYSTEMD_RUN="${T}/w/systemd" ${MORE:-} bash "${GUARD}" "$@" > "${T}/out" 2>&1
}
last() { printf '%s %s\n' "$(( $(date +%s) - $1 ))" "${2:-0}" > "${T}/w/run/guest-trim.last"; }
trims() { grep -c '^fstrim -v /$' "${T}/w/calls"; }
mounts() { grep -c '^mount ' "${T}/w/calls"; }
limit() { cat "${T}/w/sys/block/sdc/queue/discard_max_bytes"; }
state() { grep -q "$1" "${T}/w/office/data/power/guest-trim.json"; }
ON='rw,relatime,discard,errors=remount-ro,data=ordered'; OFF='rw,relatime,errors=remount-ro,data=ordered'

# 1. the first pass of a guest's life: the limit first, then a whole trim, and the state for both readers
world "${ON}" 2147450880 90000
run tick
ok "boot: the limit is 1 MiB" '[ "$(limit)" = 1048576 ]'
ok "boot: a trim that skips nothing, though C: has room" '[ "$(cat "${T}/w/calls")" = "$(printf "fstrim -m 128M /\nfstrim -v /")" ]'
ok "boot: the office's state says why, the exit and C:" \
  'state "\"why\":\"boot\"" && state "\"exit\":0" && state "\"c_free_before\":94371840000" && state "\"discard\":true" && state "\"limit\":true"'
ok "boot: it is JSON, whatever fstrim's words hold" 'python3 -m json.tool "${T}/w/office/data/power/guest-trim.json" >/dev/null'

# 2. the next pass does nothing and says nothing
: > "${T}/w/calls"; run tick
ok "quiet: nothing five minutes later" '[ ! -s "${T}/w/calls" ] && [ ! -s "${T}/out" ]'

# 3. mounted without discard, as a hand left the HP on 2026-12-22: discard is back with the options it had, and a trim
world "${OFF}" 1048576 90000; last 300
run tick
ok "no discard: mounted with it, by the device and the live options, never /etc/fstab's" 'grep -qx "mount -o remount,${OFF},discard /dev/sdc /" "${T}/w/calls"'
ok "no discard: then one trim, and the state says it stands again" '[ "$(trims)" = 1 ] && state "\"why\":\"mount\"" && state "\"discard\":true"'
: > "${T}/w/calls"; run tick; ok "no discard: once" '[ ! -s "${T}/w/calls" ]'
world "${OFF}" 1048576 90000; last 300; rm "${T}/w/holds"
run tick; run tick; run tick
ok "a remount that does not hold: tried at every pass, and no trim storm" '[ "$(mounts)" = 3 ] && [ "$(trims)" = 0 ] && grep -q "could not mount" "${T}/out"'
last 3700; run tick; ok "…a trim every hour, and the state says discard is off" '[ "$(trims)" = 1 ] && state "\"why\":\"nodiscard\"" && state "\"discard\":false"'
world "${OFF}" 1048576 90000; last 300
MORE="DGO_GUEST_DISCARD=keep" run tick
ok "said to keep: nothing is touched" '[ ! -s "${T}/w/calls" ]'
world "ro,relatime" 1048576 90000; last 300
run tick; ok "a read-only root is never remounted" '[ "$(mounts)" = 0 ]'
world "rw,discard=async" 1048576 90000; last 300
run tick; ok "discard=async is discard" '[ ! -s "${T}/w/calls" ]'

# 4. C: under the floor: every two hours; over it: once a day
world "${ON}" 1048576 3900; last 3700
run tick; ok "low, an hour after the last: waits" '[ "$(trims)" = 0 ]'
last 7300; run tick; ok "low, two hours after the last: trims" '[ "$(trims)" = 1 ] && state "\"why\":\"low\""'
world "${ON}" 1048576 90000; last 7300
run tick; ok "room on C:, two hours after: waits" '[ "$(trims)" = 0 ]'
last 86500; run tick; ok "room on C:, a day after: trims" '[ "$(trims)" = 1 ] && state "\"why\":\"daily\""'

# 5. C: that cannot be read is «unknown», never «full»
world "${ON}" 1048576 10; last 7300; sed -i '2d' "${T}/w/proc/mounts"
run tick; ok "no C: mounted: no trim on a reading that is none" '[ "$(trims)" = 0 ]'
run status; ok "…and the status says it could not be read" 'grep -q "could not be read" "${T}/out"'

# 6. a trim that failed is said, and tried again after ten minutes, not a day
world "${ON}" 1048576 90000; echo 1 > "${T}/w/trim.exit"
run tick; ok "failed: the exit is kept" 'state "\"exit\":1"'
: > "${T}/w/calls"; run tick; ok "failed: not again at the next pass" '[ "$(trims)" = 0 ]'
last 700 1; echo 0 > "${T}/w/trim.exit"; run tick; ok "failed: again after ten minutes" '[ "$(trims)" = 1 ] && state "\"why\":\"again\""'

# 7. the office asks
world "${ON}" 1048576 90000; last 300; : > "${T}/w/office/data/power/fstrim.request"
run tick; ok "asked: trimmed at once, and the request is taken" '[ "$(trims)" = 1 ] && [ ! -e "${T}/w/office/data/power/fstrim.request" ]'

# 8. a trim still running is left to finish; a pass that cannot write down its trim does not trim; a clock moved back
world "${ON}" 1048576 90000
( flock 9; sleep 3 ) 9>"${T}/w/run/guest-trim.lock" &
sleep 0.5; run tick; ok "one at a time" '[ "$(trims)" = 0 ]'; wait
world "${ON}" 1048576 90000; mkdir "${T}/w/run/guest-trim.last"
run tick; ok "no place to write «trimming»: no trim" '[ "$(trims)" = 0 ] && grep -q "not trimmed" "${T}/out"'
world "${ON}" 1048576 90000; last -90000
run tick; ok "a last trim ahead of the clock is no last trim" '[ "$(trims)" = 1 ]'

# 9. the limit that cannot be set is said, and discard is not turned on without it; a partition's queue is its disk's
world "${OFF}" 1048576 90000; last 300; sed -i '1s#/dev/sdc#/dev/root#' "${T}/w/proc/mounts"
run tick; ok "no queue for the device: no discard, and it is said" '[ "$(mounts)" = 0 ] && grep -q "limit of /dev/root could not be set" "${T}/out"'
world "${ON}" 2147450880 90000; last 300; sed -i '1s#/dev/sdc#/dev/sdc1#' "${T}/w/proc/mounts"
mkdir -p "${T}/w/sys/block/sdc/sdc1" "${T}/w/sys/class/block"; ln -s ../../block/sdc/sdc1 "${T}/w/sys/class/block/sdc1"
run tick; ok "a partition: its disk's limit" '[ "$(limit)" = 1048576 ]'

# 10. install: the copy, the units, one pass now — and a second install changes nothing
world "${ON}" 1048576 90000
run install --force --office "${T}/w/office/"
ok "install: the script is on the distro's own disk" 'cmp -s "${GUARD}" "${T}/w/lib/guest-trim.sh" && [ -x "${T}/w/lib/guest-trim.sh" ]'
ok "install: the timer runs every five minutes, and once now" \
  'grep -q "^OnUnitInactiveSec=5min$" "${T}/w/etc/systemd/system/dgo-guest-trim.timer" && grep -q "^systemctl start --no-block dgo-guest-trim.service$" "${T}/w/calls"'
: > "${T}/w/calls"; run install --force --office "${T}/w/office"
ok "install again: nothing written, started or said" '! grep -q "daemon-reload\|start" "${T}/w/calls" && [ ! -s "${T}/out" ]'
mkdir -p "${T}/w/second/data/power"; run install --force --office "${T}/w/second"
ok "a second office on the guest: both are kept, once each" '[ "$(cat "${T}/w/etc/dgo/guest-trim.offices")" = "$(printf "%s\n%s" "${T}/w/office" "${T}/w/second")" ]'
run install --force; ok "install with no office named keeps them" '[ "$(wc -l < "${T}/w/etc/dgo/guest-trim.offices")" = 2 ]'
run tick; ok "…and both read the state" 'state "\"exit\":0" && [ -s "${T}/w/second/data/power/guest-trim.json" ]'
rm "${T}/w/etc/dgo/guest-trim.stamp"; : > "${T}/w/noreload"; run install --force; ok "a reload that failed is said" 'grep -q "daemon-reload failed" "${T}/out"'
rm "${T}/w/noreload"; : > "${T}/w/calls"; run install --force; ok "…and done at the next install" 'grep -q "daemon-reload" "${T}/w/calls"'
echo '6.1.0-amd64' > "${T}/w/proc/sys/kernel/osrelease"
run install --office "${T}/w/office"; ok "install outside WSL is refused" 'grep -q "not a WSL guest\|runs as root" "${T}/out"'
run uninstall; ok "uninstall: the units and the copy are gone" '[ ! -e "${T}/w/lib/guest-trim.sh" ] && [ ! -e "${T}/w/etc/systemd/system/dgo-guest-trim.timer" ]'

echo "${pass} passed, ${fail} failed"
[ "${fail}" = 0 ]
