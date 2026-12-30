#!/usr/bin/env bash
# run.sh — the agent's fences, proven on the real harness without a paid provider (DGO-4611, DGO-4607, DGO-4605, DGO-4608, DGO-3360).
#
#   apps/azaria/tools/fence-bench/run.sh                 # this tree's goal-guard, on the image that is here
#   GUARD_LIB=<dir> …/run.sh                             # another version of the plugin (the control: an old one must fail)
#   AZARIA_IMAGE=<image> …/run.sh
#
# A throwaway harness: the azaria image, no network, none of the office's folders, 1 GB at most, removed at the end. The
# model beside it is scripted (fake-model.mjs), so what is read here is the harness and the plugin and never a model's mood.
# The cases run two at a time: on a loaded machine over fifteen new conversations at once do not answer in time.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="${AZARIA_IMAGE:-ghcr.io/bina-solution/digital-office/azaria:latest}"
GUARD_LIB="$(cd "${GUARD_LIB:-${HERE}/../../plugins/goal-guard/lib}" && pwd)" || exit 2
NAME="azaria-fence-bench-$$"
IN_IMAGE='/opt/bina/harness/profile/node_modules/.pnpm/@bina+dsh-goal-guard@file+..+..+plugins+goal-guard/node_modules/@bina/dsh-goal-guard/lib'
docker image inspect "${IMAGE}" >/dev/null || exit 2
docker run --rm --network none --label com.docker.compose.project=fence-bench --label com.docker.compose.service=fence-bench --entrypoint test "${IMAGE}" -f "${IN_IMAGE}/index.js" \
  || { echo "fence-bench: the plugin is not where the image keeps it" >&2; exit 2; }   # a mount would hide that
seed="$(mktemp -d)"
trap 'docker rm -f "${NAME}" >/dev/null 2>&1; rm -rf "${seed:?}"' EXIT

# The image carries compose's own labels, and with them this container answers for «azaria»: the vault read ITS token and gave
# it out as the agent's, and for as long as it ran the group and every linked office got 401 (DGO-4636, 2026-12-29). Its own.
docker create --name "${NAME}" --network none --memory 1g --cpus 2 \
  --label com.docker.compose.project=fence-bench --label com.docker.compose.service=fence-bench \
  -e DSH_HOME=/data/dsh -e DSH_PROFILE=bina -e DSH_PORT=3080 -e AGENT_TOKEN_FILE=/data/dsh/api-token \
  -e DSH_OFFICE_ROOT=/workspace/office -e DSH_PERMISSION_MODE=danger-full-access -e FAKE_API_KEY=x -e DEEPSEEK_API_KEY=x \
  -v "${GUARD_LIB}:${IN_IMAGE}:ro" -v "${HERE}:/bench:ro" "${IMAGE}" >/dev/null || exit 2
mkdir -p "${seed}/data/dsh/profiles/bina" "${seed}/workspace/office"
cp "${HERE}/provider.patch.yml" "${seed}/data/dsh/profiles/bina/cordis.patch.yml"
tar -C "${seed}" -c --owner=0 --group=0 data workspace | docker cp - "${NAME}:/" >/dev/null || exit 2
docker start "${NAME}" >/dev/null || exit 2
docker exec -d "${NAME}" node /bench/fake-model.mjs

# up means that a conversation can be opened, not that the door answers: on a loaded machine they are a minute apart
up=0
for _ in $(seq 60); do
  docker exec "${NAME}" sh -c 'curl -fsS -m 20 -o /dev/null -X POST -H "Authorization: Bearer $(cat /data/dsh/api-token)" -H "Content-Type: application/json" -d "{\"preset\":\"azaria\"}" http://127.0.0.1:3081/v1/sessions' 2>/dev/null && { up=1; break; }
  sleep 2
done
[ "${up}" = 1 ] || { echo "fence-bench: the harness did not come up" >&2; docker logs "${NAME}" 2>&1 | tail -20 >&2; exit 2; }

# A group that failed is asked once more after the others, and that answer is its verdict: at load 128 on six cores three
# cases of the 2026-12-29 run had a conversation cut under them («mux closed»), and a fence that is broken fails both times.
rc=0 again=()
for cases in "0" "5 6" "1 4" "2 3" "7 8" "9 10" "11 12" "13" "14" "15" "16 17" "18 19" "20" "21" "22"; do
  # shellcheck disable=SC2086  # the numbers are separate arguments
  said="$(timeout 180 docker exec "${NAME}" node /bench/drive.mjs ${cases} 2>&1)" && { printf '%s\n' "${said}"; continue; }
  again+=("${cases}")
  echo "again later: ${cases} — $(printf '%s\n' "${said}" | sed -n 's/^FAIL //p' | head -1 | cut -c1-160)"
done
for cases in ${again[@]+"${again[@]}"}; do
  # shellcheck disable=SC2086
  timeout 180 docker exec "${NAME}" node /bench/drive.mjs ${cases} || rc=1
done
[ "${rc}" = 0 ] && echo "fence-bench: all held" || echo "fence-bench: FAILED" >&2
exit "${rc}"
