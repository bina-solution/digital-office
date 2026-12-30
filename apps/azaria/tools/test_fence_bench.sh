#!/usr/bin/env bash
# test_fence_bench.sh — the agent's fences on the real harness, as a check of the DGO (`./dgo qa`), and not only by hand
# (DGO-3360, requirement 1 of «עזריה מושלם»: a stop ends the turn, what was timed, the process tree and every open call).
#
#   apps/azaria/tools/test_fence_bench.sh
#
# fence-bench/run.sh does the work: a throwaway harness from the azaria image, with no network and none of the office's
# folders. It needs an engine and the image this checkout built; where either is missing it says so and checks nothing.
set -uo pipefail
G72_TIMEOUT_S=1800
IMAGE="${AZARIA_IMAGE:-ghcr.io/bina-solution/digital-office/azaria:latest}"
command -v docker >/dev/null 2>&1 || { echo "NOT RUN no docker here: the bench starts a throwaway harness"; exit 1; }
timeout 120 docker image inspect "${IMAGE}" >/dev/null 2>&1 || { echo "NOT RUN the azaria image is not on this engine"; exit 1; }

# The image that is here may be of another version: a computer that runs gates keeps the image of its own line, and three
# fences «broke» there that the version had mended two days before (DGO-4636, 2026-12-30). A verdict on another version's
# code is no verdict on this one. What is compared is what the bench runs: the plugins, the adapter and the profile, but
# not locale-he's client.js, which the image builds for itself.
other="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && find plugins adapter harness/profile \( -name node_modules -o -name test -o -name tests \) -prune -o -type f \
    \( -name '*.js' -o -name '*.mjs' -o -name '*.json' -o -name '*.yml' -o -name '*.yaml' \) \
    ! -name 'test_*' ! -name '*.test.*' ! -path plugins/locale-he/lib/client.js -print0 \
  | COPYFILE_DISABLE=1 tar --null -T - -c \
  | timeout 120 docker run --rm -i --network none --label com.docker.compose.project=fence-bench --label com.docker.compose.service=fence-bench \
      --entrypoint sh "${IMAGE}" -c 'mkdir /tmp/tree && cd /tmp/tree && tar -x && find . -type f | sed "s#^\./##" | sort > /tmp/list && [ -s /tmp/list ] \
        && while read -r f; do cmp -s "$f" "/opt/bina/$f" || echo "$f"; done < /tmp/list; echo "compared $(wc -l < /tmp/list)"')"
case "${other}" in
  "compared "[1-9]*) ;;
  *"compared "[1-9]*) echo "NOT RUN the azaria image here is of another version: $(printf '%s\n' "${other}" | grep -vc '^compared ') files differ from this checkout, $(printf '%s\n' "${other}" | head -1) for one"; exit 1 ;;
  *) echo "NOT RUN the azaria image here could not be compared with this checkout"; exit 1 ;;
esac

out="$(AZARIA_IMAGE="${IMAGE}" timeout $((G72_TIMEOUT_S - 60)) "$(dirname "${BASH_SOURCE[0]}")/fence-bench/run.sh" 2>&1)" && rc=0 || rc=$?
printf '%s\n' "${out}" | grep -v 'FAIL' | tail -25
# run.sh leaves with 2 when the harness never came up: nothing was checked, and that is no fence that broke
[ "${rc}" != 2 ] || { echo "NOT RUN the throwaway harness did not come up on this machine"; exit 1; }
[ "${rc}" = 0 ] && { echo "every fence held"; exit 0; }
[ "${rc}" = 124 ] && echo "FAIL the bench was still running after $((G72_TIMEOUT_S - 60)) s"
printf '%s\n' "${out}" | grep 'FAIL' | head -3
exit 1
