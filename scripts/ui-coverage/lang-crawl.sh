#!/usr/bin/env bash
#: dgo lang crawl [--on <computer>:<checkout>] [--browser <computer>] [--only id,id] [--out DIR] — every screen of an office, read at the phone profile in its language; exits 1 on a letter of the other script
# lang-crawl.sh — the office's screens against the office's language (DGO-3313, step 6 of its plan).
#
# The crawler (lang-crawl.py, beside this file) needs two things: the office's console address and a browser
# signed in to it. This gets both the way the office gives them — the address from the office's own .env
# (DEPLOYMENT_DOMAIN), the sign-in from `dgo forward-auth enter-link` run ON that office (15 minutes, once, as its
# agent) — and runs the crawler in the ui-capture image (Playwright + Chromium + the Hebrew fonts), so nothing is
# installed and nothing changes on the office.
#
#   dgo lang crawl                                                  this office, a browser on this machine
#   dgo lang crawl --on computer_ssh-a7f8fb67:/opt/digital-office/exw-vps         an office this one reaches by SSH
#   dgo lang crawl --on … --browser computer_ssh-00000004           the browser on another computer of the herd
#   dgo lang crawl --on … --only computers,mail                     some tiles only (the home and sign-in always)
#
# --browser: a Chromium is ~1 GB of memory, and the HP — the herd's always-on centre — ran out of it under the
# first crawl (OOM-killed, exit 137, swap full, 2026-12-13); the herd's heavy work belongs on the Dell. The crawl
# there is detached (one exec may last 600 s, a crawl lasts longer), its log is read every 30 s, and the report and
# the shots come back here when it ends. That computer needs the image once: `docker build -t ui-capture -` with
# scripts/ui-coverage/Dockerfile on its stdin (it has no build context).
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
link="$(run_there "./dgo forward-auth enter-link ${console}/ 2>&1" | grep -o 'https://auth[^ ]*' | head -1 || true)"
[ -n "${link}" ] || { echo "[lang-crawl] the office gave no sign-in link (dgo forward-auth enter-link on it)" >&2; exit 2; }
echo "[lang-crawl] ${console} · signed in by a one-time link · browser on ${browser:-this machine} · report in ${out}"

args=(--console "${console}" --enter "${link}" --out /out "${pass[@]+"${pass[@]}"}")
# A browser is a heavy job: a memory limit always, and on this machine the engine's one heavy slot with the memory it
# needs (heavy_admit, scripts/lib.sh). The first crawl had neither and ran the HP into its swap's end while the owner's
# desktop was next for the OOM killer (2026-12-13 14:02, stopped by the Shabbat manager).
mem="${DGO_LANG_CRAWL_MEM:-1536m}"
if [ -z "${browser}" ]; then
  . "${REPO_ROOT}/scripts/lib.sh"
  heavy_admit "dgo lang crawl" "${DGO_LANG_CRAWL_MIN_MB:-1500}"
  # a throwaway container: it reads this folder's scripts and writes the report folder, nothing else
  docker run --rm --memory "${mem}" --memory-swap "${mem}" --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "${REPO_ROOT}/scripts/ui-coverage:/repo/scripts/ui-coverage:ro" -v "${out}:/out" \
    ui-capture python3 /repo/scripts/ui-coverage/lang-crawl.py "${args[@]}" 2>&1 | tee "${out}/crawl.log"
  exit "${PIPESTATUS[0]}"
fi

# the browser on another computer: its own folder, the three files the crawler reads, a detached container
dir=".cache/dgo-lang-crawl/${stamp}"
exec_on "${browser}" -- "mkdir -p ~/${dir}/scripts/ui-coverage ~/${dir}/out" >/dev/null
for f in lang-crawl.py lang-crawl.yaml view-profiles.yaml; do
  exec_on "${browser}" --stdin -- "cat > ~/${dir}/scripts/ui-coverage/${f}" < "${REPO_ROOT}/scripts/ui-coverage/${f}" >/dev/null
done
# the arguments (the sign-in link among them) travel as a file, quoted once, never through a second shell's quoting
printf 'python3 /repo/scripts/ui-coverage/lang-crawl.py %s > /out/crawl.log 2>&1\necho "exit $?" >> /out/crawl.log\n' \
  "$(printf '%q ' "${args[@]}")" | exec_on "${browser}" --stdin -- "cat > ~/${dir}/scripts/ui-coverage/run.sh" >/dev/null
exec_on "${browser}" -- "cd ~/${dir} && docker run -d --rm --name dgo-lang-crawl-${stamp} --memory ${mem} --memory-swap ${mem} --user \$(id -u):\$(id -g) \
  -e HOME=/tmp -v \$PWD/scripts/ui-coverage:/repo/scripts/ui-coverage:ro -v \$PWD/out:/out ui-capture \
  bash /repo/scripts/ui-coverage/run.sh" >/dev/null
seen=0
while :; do
  sleep 30
  log="$(exec_on "${browser}" -- "cat ~/${dir}/out/crawl.log 2>/dev/null" || true)"
  total="$(printf '%s\n' "${log}" | wc -l)"
  printf '%s\n' "${log}" | sed -n "$((seen + 1)),\$p" | grep -E 'lang-crawl\]|Traceback|Error|^exit ' || true
  seen="${total}"
  grep -qE '^exit [0-9]+' <<<"${log}" && break
  exec_on "${browser}" -- "docker ps -q --filter name=dgo-lang-crawl-${stamp}" | grep -q . || { echo "[lang-crawl] the crawl's container on ${browser} is gone and wrote no exit line" >&2; exit 2; }
done
EXEC_TIMEOUT=300 exec_on "${browser}" -- "cd ~/${dir}/out && tar czf - report.json crawl.log shots 2>/dev/null | base64 -w0; cd ~ && rm -rf ~/${dir}" \
  | base64 -d | tar xzf - -C "${out}"
code="$(grep -oE '^exit [0-9]+' "${out}/crawl.log" | tail -1 | cut -d' ' -f2)"
exit "${code:-2}"
