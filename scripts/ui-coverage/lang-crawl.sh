#!/usr/bin/env bash
#: dgo lang crawl [--on <computer>:<checkout>] [--browser <computer>] [--only id,id] [--out DIR] — every screen of an office, read at the phone profile in its language; exits 1 on a letter of the other script, 3 when a screen was not read
# lang-crawl.sh — the office's screens against the office's language (DGO-3313, step 6 of its plan).
#
# The crawler (lang-crawl.py, beside this file) needs two things: the office's console address and a browser
# signed in to it. This gets both the way the office gives them — the address from the office's own .env
# (DEPLOYMENT_DOMAIN), the sign-in from `dgo forward-auth enter-link` run ON that office (15 minutes, once, as its
# agent) — and runs the crawler in the ui-capture image (Playwright + Chromium + the Hebrew fonts), so nothing is
# installed and nothing changes on the office.
#
#   dgo lang crawl                                                  this office, a browser on this machine
#   dgo lang crawl --on computer_ssh-00000008:/opt/digital-office/exw-vps         an office this one reaches by SSH
#   dgo lang crawl --on … --browser computer_ssh-00000004           the browser on another computer of the herd
#   dgo lang crawl --on … --only computers,mail                     some tiles only (the home and sign-in always)
#
# --browser: a Chromium is ~1 GB of memory, and the HP — the herd's always-on centre — ran out of it under the
# first crawl (OOM-killed, exit 137, swap full, 2026-12-13); the herd's heavy work belongs on the Dell. The crawl
# there is detached (one exec may last 600 s, a crawl lasts longer), its log is read every 30 s, and the report and
# the shots come back here when it ends. The crawl builds its image (ui-capture, scripts/ui-coverage/Dockerfile) where
# the browser runs whenever that machine has none: the office's own prune takes it (the Dell lost it twice, 18.12 and
# 20.12, and the crawl ended «pull access denied»). The Dockerfile copies nothing, so it builds with an empty context
# (`-f Dockerfile <empty dir>`); the stdin form `docker build -t ui-capture -` failed there.
#
# The report (report.json), the log and a phone-profile shot of every screen land in ci-artifacts/lang-crawl/
# (gitignored), with state.json — the signed-in session; it never leaves the machine that ran the browser.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
case "${1:-}" in -h|--help) sed -n 's/^#: //p' "${BASH_SOURCE[0]}"; exit 0 ;; esac

on="" browser="" out="" pass=()
while [ $# -gt 0 ]; do
  case "$1" in
    --on) on="${2:?--on needs <computer>:<checkout>}"; shift 2 ;;
    --browser) browser="${2:?--browser needs a computer id}"; shift 2 ;;
    --out) out="${2:?--out needs a directory}"; shift 2 ;;
    *) pass+=("$1"); shift ;;
  esac
done
exec_on() { local c="$1"; shift; "${REPO_ROOT}/dgo" computers exec "${c}" --timeout "${EXEC_TIMEOUT:-110}" "$@"; }

if [ -n "${on}" ]; then
  computer="${on%%:*}" checkout="${on#*:}"
  [ "${computer}" != "${on}" ] && [ -n "${checkout}" ] || { echo "[lang-crawl] --on wants <computer>:<checkout>" >&2; exit 2; }
  run_there() { exec_on "${computer}" -- "cd '${checkout}' && $1"; }
  domain="$(run_there "grep -E '^DEPLOYMENT_DOMAIN=' .env | tail -1 | cut -d= -f2-" | tr -d '\r"'"'" | tail -1)"
  name="${computer}"
else
  run_there() { ( cd "${REPO_ROOT}" && bash -c "$1" ); }
  domain="$(grep -E '^DEPLOYMENT_DOMAIN=' "${REPO_ROOT}/.env" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '\r"'"'" || true)"
  name="local"
fi
[ -n "${domain}" ] || { echo "[lang-crawl] the office has no DEPLOYMENT_DOMAIN in its .env: no console address to read" >&2; exit 2; }
console="https://console.${domain}"

stamp="$(date -u +%Y%m%dT%H%M%S)"
out="${out:-${REPO_ROOT}/ci-artifacts/lang-crawl/${name}-${stamp}}"
mkdir -p "${out}"
# A browser is a heavy job: a memory limit always, and on this machine the engine's one heavy slot with the memory it
# needs (heavy_admit, scripts/lib.sh). The first crawl had neither and ran the HP into its swap's end while the owner's
# desktop was next for the OOM killer (2026-12-13 14:02, stopped by the Shabbat manager).
mem="${DGO_LANG_CRAWL_MEM:-1536m}"
dir=".cache/dgo-lang-crawl/${stamp}"     # the crawl's own folder on the browser's computer (--browser)
gone() { [ -z "${browser}" ] || exec_on "${browser}" -- "rm -rf ~/${dir}" >/dev/null 2>&1 || true; }

# The image comes BEFORE the sign-in link: the link lasts 15 minutes, and the slot or a Chromium build may not.
if [ -z "${browser}" ]; then
  . "${REPO_ROOT}/scripts/lib.sh"
  heavy_admit "dgo lang crawl" "${DGO_LANG_CRAWL_MIN_MB:-1500}"
  if ! docker image inspect ui-capture >/dev/null 2>&1; then
    echo "[lang-crawl] this machine has no ui-capture image: building it (a few minutes)"
    ctx="$(mktemp -d)"
    docker build -t ui-capture -f "$(npath "${REPO_ROOT}/scripts/ui-coverage/Dockerfile")" "$(npath "${ctx}")" > "${out}/build.log" 2>&1 \
      || { rmdir "${ctx}"; echo "[lang-crawl] the ui-capture build failed: ${out}/build.log" >&2; tail -5 "${out}/build.log" >&2; exit 2; }
    rmdir "${ctx}"
  fi
else
  exec_on "${browser}" -- "mkdir -p ~/${dir}/scripts/ui-coverage ~/${dir}/out" >/dev/null
  has="$(exec_on "${browser}" -- "docker image inspect ui-capture >/dev/null 2>&1 && echo present || echo absent" 2>&1 \
         | tr -d '\r' || true)"
  case "$(grep -xE 'present|absent' <<<"${has}" | tail -1 || true)" in
    present) ;;
    absent)
      # built there, detached like the crawl (a Chromium build outlasts one exec), its log read every 30 s
      echo "[lang-crawl] ${browser} has no ui-capture image: building it there (a few minutes)"
      exec_on "${browser}" -- "mkdir -p ~/${dir}/build/ctx" >/dev/null
      exec_on "${browser}" --stdin -- "cat > ~/${dir}/build/Dockerfile" < "${REPO_ROOT}/scripts/ui-coverage/Dockerfile" >/dev/null
      exec_on "${browser}" -- "cd ~/${dir}/build && (setsid nohup sh -c 'echo \$\$ > build.pid; docker build -t ui-capture -f Dockerfile ctx > build.log 2>&1; echo \"exit \$?\" >> build.log' >/dev/null 2>&1 < /dev/null &)" >/dev/null
      b="" blog="" end=$((SECONDS + 2400))   # 40 min by the clock, each exec's own time included
      while [ "${SECONDS}" -lt "${end}" ]; do
        sleep 30
        blog="$(exec_on "${browser}" -- "tail -3 ~/${dir}/build/build.log 2>/dev/null" || true)"
        b="$(grep -oE '^exit [0-9]+' <<<"${blog}" | tail -1 | cut -d' ' -f2 || true)"
        [ -n "${b}" ] && break
      done
      if [ "${b}" != 0 ]; then
        exec_on "${browser}" -- "tail -200 ~/${dir}/build/build.log 2>/dev/null" > "${out}/build.log" 2>/dev/null || true
        # out of time: the build (its own process group, setsid) goes too, so a second run does not build beside it
        [ -n "${b}" ] || exec_on "${browser}" -- "kill -TERM -- -\$(cat ~/${dir}/build/build.pid) 2>/dev/null" >/dev/null 2>&1 || true
        gone
        echo "[lang-crawl] the ui-capture build on ${browser} failed (exit ${b:-none in 40 min}): ${out}/build.log" >&2
        tail -5 "${out}/build.log" >&2 || true
        exit 2
      fi
      echo "[lang-crawl] ui-capture built on ${browser}" ;;
    *) gone; echo "[lang-crawl] ${browser} did not say whether it has the ui-capture image: «$(tail -1 <<<"${has}")»" >&2; exit 2 ;;
  esac
fi

link="$(run_there "./dgo forward-auth enter-link ${console}/ 2>&1" | grep -o 'https://auth[^ ]*' | head -1 || true)"
[ -n "${link}" ] || { gone; echo "[lang-crawl] the office gave no sign-in link (dgo forward-auth enter-link on it)" >&2; exit 2; }
echo "[lang-crawl] ${console} · signed in by a one-time link · browser on ${browser:-this machine} · report in ${out}"
args=(--console "${console}" --enter "${link}" --out /out "${pass[@]+"${pass[@]}"}")

if [ -z "${browser}" ]; then
  # a throwaway container: it reads this folder's scripts and writes the report folder, nothing else
  docker run --rm --memory "${mem}" --memory-swap "${mem}" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "${REPO_ROOT}/scripts/ui-coverage:/repo/scripts/ui-coverage:ro" -v "${out}:/out" \
    ui-capture python3 /repo/scripts/ui-coverage/lang-crawl.py "${args[@]}" 2>&1 | tee "${out}/crawl.log"
  exit "${PIPESTATUS[0]}"
fi

# the browser on another computer: in its own folder (made above), the three files the crawler reads, a detached container
for f in lang-crawl.py lang-crawl.yaml view-profiles.yaml; do
  exec_on "${browser}" --stdin -- "cat > ~/${dir}/scripts/ui-coverage/${f}" < "${REPO_ROOT}/scripts/ui-coverage/${f}" >/dev/null
done
# the arguments (the sign-in link among them) travel as a file, quoted once, never through a second shell's quoting
printf 'python3 /repo/scripts/ui-coverage/lang-crawl.py %s > /out/crawl.log 2>&1\necho "exit $?" >> /out/crawl.log\n' \
  "$(printf '%q ' "${args[@]}")" | exec_on "${browser}" --stdin -- "cat > ~/${dir}/scripts/ui-coverage/run.sh" >/dev/null
exec_on "${browser}" -- "cd ~/${dir} && docker run -d --rm --name dgo-lang-crawl-${stamp} --memory ${mem} --memory-swap ${mem} --user \$(id -u):\$(id -g) \
  -e HOME=/tmp -v \$PWD/scripts/ui-coverage:/repo/scripts/ui-coverage:ro -v \$PWD/out:/out ui-capture \
  bash /repo/scripts/ui-coverage/run.sh" >/dev/null
# Stopped here, it stops there: a crawl of EXW ended on the HP went on for three hours on the Dell, its signed-in
# state.json beside it (DGO-4766).
stopped() { trap - INT TERM; exec_on "${browser}" -- "docker stop -t 5 dgo-lang-crawl-${stamp}" >/dev/null 2>&1 || true; gone
  echo "[lang-crawl] stopped, on ${browser} too" >&2; exit 130; }
trap stopped INT TERM
# Only a word from that computer ends the wait. A computer that does not answer says nothing about the crawl: on
# 2026-12-29 one exec timed out (the HP at load 110), was read as «the container is gone», and a crawl that was at its
# 9th screen of 26 went on alone, its report left behind. The container is asked for BEFORE its log is read, so one
# that ended in between has its exit line in that same answer.
seen=0 heard="${SECONDS}"
while :; do
  sleep 30
  said="$(exec_on "${browser}" -- "ps=\$(docker ps -q --filter name=dgo-lang-crawl-${stamp}) && { [ -n \"\$ps\" ] && echo '@crawl runs' || echo '@crawl gone'; cat ~/${dir}/out/crawl.log 2>/dev/null; }" | tr -d '\r' || true)"
  state="$(grep -m1 -xE '@crawl (runs|gone)' <<<"${said}" || true)"
  if [ -z "${state}" ]; then
    [ $((SECONDS - heard)) -lt 900 ] && continue
    echo "[lang-crawl] ${browser} has not answered for 15 minutes; the crawl's report, if it ended, is there in ~/${dir}/out" >&2; exit 2
  fi
  heard="${SECONDS}"
  log="$(sed -n '/^@crawl /,$p' <<<"${said}" | sed 1d)"
  total="$(printf '%s\n' "${log}" | wc -l)"
  printf '%s\n' "${log}" | sed -n "$((seen + 1)),\$p" | grep -E 'lang-crawl\]|Traceback|Error|^exit ' || true
  seen="${total}"
  grep -qE '^exit [0-9]+' <<<"${log}" && break
  [ "${state}" = "@crawl runs" ] || { echo "[lang-crawl] the crawl's container on ${browser} is gone and wrote no exit line" >&2; exit 2; }
done
# fetched before it is removed there: one unanswered call must not cost the only copy of the report
got=""
for _ in 1 2 3 4 5; do
  if EXEC_TIMEOUT=300 exec_on "${browser}" -- "cd ~/${dir}/out && tar czf - \$(ls -d report.json crawl.log shots 2>/dev/null) | base64 -w0" \
      | base64 -d | tar xzf - -C "${out}"; then got=1; break; fi
  sleep 30
done
[ -n "${got}" ] || { echo "[lang-crawl] the report did not come over from ${browser}; it is there in ~/${dir}/out" >&2; exit 2; }
gone
code="$(grep -oE '^exit [0-9]+' "${out}/crawl.log" | tail -1 | cut -d' ' -f2)"
exit "${code:-2}"
