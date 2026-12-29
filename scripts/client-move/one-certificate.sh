#!/usr/bin/env bash
# one-certificate.sh <name> <computer id> <office's folder on it> [--record] — an office gets its ONE certificate:
# `<name>.digital-office.co.il` + `*.<name>…`, by DNS-01, so a new app's address is valid the moment it appears
# (DGO-2614, DGO-3523). Run it from the office whose Computers app reaches both vps1 and the client's server.
#
#   scripts/client-move/one-certificate.sh exf computer_ssh-beb1b295 /opt/digital-office/examplef --record
#
# Three steps, each stopping at the first thing that is not as it should be:
#   1. the record `_acme-challenge.<name>` → vps1's answerer (--record writes it by the InterNIC app), and BOTH of the
#      zone's name servers answer it: an edge that asks before that keeps the empty answer for hours;
#   2. vps1 grants the office's name (`dgo dgo-cloud office`). The secret goes from stdout to stdin, never to a screen;
#   3. on the office: a copy of .env, the edge's store and its config in /root/dgo-2614-<name>; the three settings; a
#      render; the edge alone is recreated (its addresses are away for ~15 s) and asked for a name no app has.
# An edge that already differs from its declarations is left alone: recreating it would change more than this.
# Back: put `env.before` (the first run's; `env.run` is the last one's) over .env, `reconcile.py render`, `scripts/dc up -d --no-deps traefik-deployment`.
set -uo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
ZONE="${DGO_OFFICES_ZONE:-digital-office.co.il}"
ANSWERS="${DGO_ACME_ZONE:-acme.techglob.co.il}"
FRONT="${DGO_ACME_FRONT:-https://dgo-cloud.bina-solutions.digital-office.co.il/api/acme}"
HUB="${DGO_HUB_COMPUTER:-computer_ssh-00000005}"          # vps1, as this office's Computers app names it
HUB_DIR="${DGO_HUB_DIR:-/root/digital-office}"
die() { echo "one-certificate: $*" >&2; exit 1; }

# ── on the office ─────────────────────────────────────────────────────────────────────────────────────────────────
on_the_office() {   # <folder> <name> <front> check|set; `set` reads the secret, stdin's one line
  local dir="$1" name="$2" front="$3" act="$4" secret svc=traefik-deployment edge want has keep port domain t0 san
  cd "${dir}" || return 1
  edge=$(docker ps --filter "label=com.docker.compose.project.working_dir=${dir}" \
                   --filter "label=com.docker.compose.service=${svc}" --format '{{.Names}}' | head -1)
  [ -n "${edge}" ] || { echo "no edge of ${dir} runs here"; return 1; }
  want=$(bash scripts/dc config --hash "${svc}" 2>/dev/null | tail -1 | awk '{print $NF}')
  has=$(docker inspect "${edge}" --format '{{index .Config.Labels "com.docker.compose.config-hash"}}')
  [ -n "${want}" ] && [ "${want}" = "${has}" ] || { echo "the running edge differs from its declarations: nothing done"; return 1; }
  keep="/root/dgo-2614-${name}"          # private: it holds secrets and keys. The render below keeps the office's own umask
  mkdir -p "${keep}" && chmod 700 "${keep}" && cp -p .env "${keep}/env.run" && docker exec "${edge}" cat /etc/traefik/acme.json > "${keep}/acme.run.json" \
    || { echo "no copy could be kept in ${keep}: nothing done"; return 1; }
  [ -f "${keep}/env.before" ] || mv "${keep}/env.run" "${keep}/env.before"              # the first run's copies stay
  [ -f "${keep}/acme.before.json" ] || cp "${keep}/acme.run.json" "${keep}/acme.before.json"
  [ "${act}" = set ] || { echo "ready: ${edge}"; return 0; }
  cp -p .env "${keep}/env.run" || return 1
  put_back() { cp -p "${keep}/env.run" .env && python3 platform/manager/reconcile.py render >/dev/null 2>&1 \
                 && echo "$1; .env and its render are put back" || echo "$1; AND NOT PUT BACK: ${keep}/env.run is the .env to restore"; }
  read -r secret; [ -n "${secret}" ] || { echo "no secret came"; return 1; }
  ( . scripts/lib.sh >/dev/null 2>&1
    env_set TRAEFIK_WILDCARD_ENDPOINT "${front}" && env_set TRAEFIK_WILDCARD_USER "${name}" \
      && env_set TRAEFIK_WILDCARD_SECRET "${secret}" ) \
    && python3 platform/manager/reconcile.py render > "${keep}/render.log" 2>&1 \
    || { tail -3 "${keep}/render.log" 2>/dev/null; put_back "not declared"; return 1; }
  domain=$(sed -n 's/.*main: "\(.*\)"/\1/p' platform-base/traefik/config/zz-wildcard.yaml 2>/dev/null | head -1)
  [ -n "${domain}" ] || { put_back "this office's version renders no one certificate"; return 1; }
  # a second office on one server is not on 443 of this host: ask where ITS edge listens
  port=$(docker inspect "${edge}" --format '{{with index .HostConfig.PortBindings "443/tcp"}}{{(index . 0).HostIp}}:{{(index . 0).HostPort}}{{end}}')
  case "${port}" in 0.0.0.0:*|:*) port="127.0.0.1:${port##*:}" ;; esac
  t0=$(date +%s)
  bash scripts/dc up -d --no-deps "${svc}" > "${keep}/up.log" 2>&1 \
    || { tail -3 "${keep}/up.log"; echo "THE EDGE WAS NOT RECREATED: look at it now (docker ps, ${keep}/up.log)"; return 1; }
  while [ $(( $(date +%s) - t0 )) -lt 180 ]; do
    san=$(timeout 5 openssl s_client -connect "${port}" -servername "a-name-no-app-has.${domain}" </dev/null 2>/dev/null \
          | openssl x509 -noout -ext subjectAltName 2>/dev/null)
    case "${san}" in *"*.${domain}"*) echo "one certificate for *.${domain}, $(( $(date +%s) - t0 )) s after the edge was recreated"; return 0 ;; esac
    sleep 2
  done
  echo "the edge is up and no certificate came in 3 min; every app keeps its own. Its log:"
  docker logs --since 4m "${edge}" 2>&1 | grep -iE 'acme|wild' | tail -4 | cut -c1-400
  return 1
}

# ── here ──────────────────────────────────────────────────────────────────────────────────────────────────────────
answered_by_all() {   # <challenge name> — every name server of the zone answers its CNAME
  python3 - "$1" "${ZONE}" <<'PY'
import random, socket, struct, sys


def ask(server, name, kind):
    q = struct.pack(">HHHHHH", random.randrange(65536), 0x100, 1, 0, 0, 0)
    q += b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0" + struct.pack(">HH", kind, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(6)
    s.sendto(q, (server, 53))
    return s.recv(4096), len(q)


def name_at(r, i):
    out = []
    while r[i]:
        if r[i] & 0xC0:
            i = ((r[i] & 0x3F) << 8) | r[i + 1]
            continue
        out.append(r[i + 1:i + 1 + r[i]].decode())
        i += r[i] + 1
    return ".".join(out)


try:
    r, i = ask("1.1.1.1", sys.argv[2], 2)
    servers = []
    for _ in range(struct.unpack(">H", r[6:8])[0]):
        i += 2 if r[i] & 0xC0 else len(name_at(r, i)) + 2
        kind, _c, _ttl, size = struct.unpack(">HHIH", r[i:i + 10])
        i += 10
        if kind == 2:
            servers.append(name_at(r, i))
        i += size
    silent = [s for s in servers if not struct.unpack(">H", ask(socket.gethostbyname(s), sys.argv[1], 5)[0][6:8])[0]]
except OSError as e:
    sys.exit(f"the zone's name servers could not be asked: {e}")
sys.exit(f"not answered yet by {', '.join(silent)}" if silent else 0 if servers else "the zone names no server")
PY
}

main() {
  local name="${1:-}" computer="${2:-}" dir="${3:-}" secret script run
  [ -n "${dir}" ] || { sed -n '2,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2; }
  [[ "${name}" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] || die "«${name}» is not one DNS label"
  [[ "${dir}" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "«${dir}» is not a plain folder path"
  cd "${REPO}" || exit 1
  if [ "${4:-}" = --record ] && ! answered_by_all "_acme-challenge.${name}.${ZONE}" 2>/dev/null; then
    ./dgo domain-internic add-record "${ZONE}" CNAME "_acme-challenge.${name}" "_acme-challenge.${name}.${ANSWERS}" \
      || die "the record was not written"
  fi
  answered_by_all "_acme-challenge.${name}.${ZONE}" || die "run again once every name server answers the record"
  # the office first: a grant ends the secret it had, so nothing may be found wrong only after it
  script=$(declare -f on_the_office | base64 | tr -d '\n')
  run="eval \"\$(printf %s ${script} | base64 -d)\"; on_the_office ${dir} ${name} ${FRONT}"
  ./dgo computers exec "${computer}" --timeout 90 -- "${run} check" || die "the office is not ready; nothing was changed"
  secret=$(./dgo computers exec "${HUB}" -- "cd ${HUB_DIR} && ./dgo dgo-cloud office ${name}" 2>/dev/null \
           | sed -n 's/^ *TRAEFIK_WILDCARD_SECRET=//p')
  [ "${#secret}" -gt 20 ] || die "vps1 granted nothing"
  printf '%s\n' "${secret}" | ./dgo computers exec "${computer}" --timeout 290 --stdin -- "${run} set" \
    || die "not done. vps1 has already given ${name} a new secret, so an office that had its one certificate cannot renew it until this runs through"
}
main "$@"
