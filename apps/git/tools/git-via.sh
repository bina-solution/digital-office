#!/usr/bin/env bash
# git-via.sh — this checkout's git, carried through another office's computer that can reach GitHub, with no secret
# moving anywhere. DGO-2623.
#
# WHY. The HP reaches GitHub only through the MacBook's git door (remote `macbook-git`), and the MacBook sleeps, or its
# engine hangs (2026-11-27: virtiofs stuck, 85 processes in D, load 82). The owner: «אני רוצה שכמה שפחות דברים יעברו
# דרך המק». vps1 pushes with its own credential (credential.helper store, `git push --dry-run` authorised 12:25). So the
# commits travel as a git bundle over `dgo computers exec` (the computers app's own SSH), and that computer's checkout
# pushes them — fast-forward only, never --force. Nothing here reads, prints or copies a credential.
#
#   apps/git/tools/git-via.sh push  <computer> <branch>…   this checkout's <branch> → <computer>'s origin (fast-forward)
#   apps/git/tools/git-via.sh fetch <computer> <branch>…   <computer>'s origin/<branch> → refs/remotes/via/<branch> here
#   <computer> is an id of `dgo computers list` (vps1: computer_ssh-00000005).
set -euo pipefail
cd "$(dirname "$0")/../../.."   # apps/git/tools/ → the checkout
verb="${1:-}"; comp="${2:-}"; shift 2 2>/dev/null || true
[ -n "${verb}" ] && [ -n "${comp}" ] && [ $# -gt 0 ] || { sed -n 's/^#   //p' "$0"; exit 2; }
CHUNK=100000
rx() {  # rx <command> — run on the computer, its output here
  ./dgo computers exec "${comp}" --timeout 280 -- "$1"
}
# the office checkout on that computer: the working dir its compose project was brought up from
DIR="$(rx 'docker inspect -f "{{index .Config.Labels \"com.docker.compose.project.working_dir\"}}" $(docker ps -q --filter label=com.docker.compose.service=dgo-link | head -1) 2>/dev/null' | tail -1)"
case "${DIR}" in /*) ;; *) echo "git-via: no office checkout found on ${comp} (${DIR})" >&2; exit 1 ;; esac
tmp="$(mktemp -d)"; trap 'rm -rf "${tmp}"' EXIT

for br in "$@"; do
  case "${verb}" in
  push)
    tip="$(git rev-parse --verify "refs/heads/${br}")"
    base="$(rx "cd '${DIR}' && git ls-remote origin refs/heads/${br} | cut -f1" | tail -1)"
    if [ "${base}" = "${tip}" ]; then echo "${br}: up to date on GitHub (${tip:0:9})"; continue; fi
    range="${br}"; if [ -n "${base}" ] && git cat-file -e "${base}^{commit}" 2>/dev/null; then
      git merge-base --is-ancestor "${base}" "${tip}" || { echo "${br}: GitHub's ${base:0:9} is not under ours — not a fast-forward, nothing pushed" >&2; exit 1; }
      range="${base}..${br}"
    fi
    git bundle create "${tmp}/b" "${range}" >/dev/null 2>&1
    base64 -w0 "${tmp}/b" > "${tmp}/b64"; size="$(stat -c %s "${tmp}/b64")"
    rx "rm -f /tmp/git-via.b64" >/dev/null
    for ((off = 0; off < size; off += CHUNK)); do
      rx "printf '%s' '$(dd if="${tmp}/b64" bs=1 skip="${off}" count="${CHUNK}" status=none)' >> /tmp/git-via.b64" >/dev/null
    done
    rx "cd '${DIR}' && git fetch -q origin ${br} 2>/dev/null; base64 -d /tmp/git-via.b64 > /tmp/git-via.bundle && git fetch -q /tmp/git-via.bundle ${br}:refs/via/${br} && git push origin refs/via/${br}:refs/heads/${br} 2>&1 | tail -1; git update-ref -d refs/via/${br}; rm -f /tmp/git-via.b64 /tmp/git-via.bundle"
    ;;
  fetch)
    have="$(git rev-parse -q --verify "refs/remotes/via/${br}" || git rev-parse -q --verify "refs/remotes/origin/${br}" || true)"
    out="$(rx "cd '${DIR}' && git fetch -q origin ${br} && t=\$(git rev-parse FETCH_HEAD) && echo TIP \$t && { [ '${have}' = \"\$t\" ] && echo SAME || { if [ -n '${have}' ] && git cat-file -e '${have}^{commit}' 2>/dev/null; then git bundle create /tmp/git-via.out ${have}..FETCH_HEAD >/dev/null 2>&1; else git bundle create /tmp/git-via.out FETCH_HEAD >/dev/null 2>&1; fi; echo SIZE \$(base64 -w0 /tmp/git-via.out | wc -c); }; }")"
    t="$(sed -n 's/^TIP //p' <<<"${out}")"
    if grep -q '^SAME' <<<"${out}"; then git update-ref "refs/remotes/via/${br}" "${t}"; echo "${br}: here already (${t:0:9})"; continue; fi
    size="$(sed -n 's/^SIZE //p' <<<"${out}")"; : > "${tmp}/in.b64"
    for ((off = 0; off < size; off += CHUNK)); do
      rx "base64 -w0 /tmp/git-via.out | cut -c$((off + 1))-$((off + CHUNK))" | tr -d '\n' >> "${tmp}/in.b64"
    done
    rx "rm -f /tmp/git-via.out" >/dev/null
    base64 -d "${tmp}/in.b64" > "${tmp}/in.bundle"
    git fetch -q "${tmp}/in.bundle" "FETCH_HEAD" 2>/dev/null || git fetch -q "${tmp}/in.bundle"
    git update-ref "refs/remotes/via/${br}" "${t}"
    echo "${br}: refs/remotes/via/${br} = ${t:0:9}"
    ;;
  *) sed -n 's/^#   //p' "$0"; exit 2 ;;
  esac
done
