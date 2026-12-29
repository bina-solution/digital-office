#!/usr/bin/env bash
# office-root.sh <out> — the office root the APK carries for its native core (DGO-1090): the core office's
# state, the manifests of the apps it runs and the one registry file the console reads
# (console.modules.yaml), marked `.dgo-office-root` with the commit it was made from. No checkout, no
# compiler, no dgo and no secret: `dgo be-child` reads it where there is no checkout (DGO_OFFICE_ROOT,
# packaging/dgo main.go officeRoot), and the phone makes its own .env and forward-auth secret at first run.
#
# Made from HEAD in a throwaway copy, so this checkout's platform.state.yaml, .env and .generated are never
# touched; rendered with the phone's own settings (ci-env.sh as the guest's first boot runs it, the edge on
# :8080), whose .env stays in the copy. The root is put together in the copy and checked there — every
# value that run minted is absent from it, every app it runs has its manifest — and marked last, so a
# refused root is never one `dgo` would take; only then is it copied to <out>.
#   DGO             a dgo built for this machine: its compiler renders, so no Python is needed
#   DGO_ROOT_APPS   which manifests the root carries (DGO-3686):
#                     catalog  every app of the catalog — the core's, and each one the install wizard may offer
#                              to an APK that also carries the machine (containers on the phone). The default,
#                              and what an APK built before this switch carried.
#                     core     the core's own apps, and those the core runs itself (below): an APK with no
#                              machine can run nothing else, so it offers nothing else and holds only what it runs
#                              («רק יישומי הליבה», the owner, msg 5982). Every other app of the public edition is
#                              named — what it is called, what it is for, its version and icon (`be-child native
#                              --cards`), and nothing else of it — and shown as one that waits for a virtual machine
#                              («הכל צריך להופיע», the owner, 2026-12-23); an app the edition holds back, a client's
#                              among them, is not.
#   DGO_ROOT_ENGINES  the engines the APK carries, as `dgo be-child native` is started with them on the phone
#                     (--python <path>, --js <path>; none by default). With them the core itself says which apps
#                     it runs with no container (app.json `runtime`, DGO-4049), and their code is carried.
set -euo pipefail
out="${1:?usage: office-root.sh <out>}"
apps="${DGO_ROOT_APPS:-catalog}"
case "${apps}" in catalog|core) ;; *) echo "office-root.sh: DGO_ROOT_APPS is catalog or core, not ${apps}" >&2; exit 2 ;; esac
dgo="$(cd "$(dirname "${DGO:?DGO: a dgo built for this machine}")" && pwd)/$(basename "${DGO}")"
repo="$(git rev-parse --show-toplevel)"
commit="$(git -C "${repo}" rev-parse HEAD)"
mkdir -p "${out}"
chmod 700 "${out}"   # a root is its owner's alone (officeRoot refuses one others may write, as umask 002 makes it)
out="$(cd "${out}" && pwd)"
[ -z "$(ls -A "${out}")" ] || { echo "office-root.sh: ${out} is not empty" >&2; exit 1; }
tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT

mkdir "${tmp}/copy" "${tmp}/root"
git -C "${repo}" archive HEAD | tar -x -C "${tmp}/copy"
cd "${tmp}/copy"
cp platform.state.core.yaml platform.state.yaml
# …and «הטלפון» (DGO-3686), the one core app only a phone has: the device given to its office. Added to the
# phone's own state here, never to platform.state.core.yaml — that file is the core office of every other OS too,
# where there is no phone to give (app.json requires_host: Android's /dev/binder).
# It is written by the state's one writer, told what the machine this state is FOR has: this root is built on a
# workstation, whose /dev says nothing about a phone's.
grep -qE '^  phone:' platform.state.yaml && { echo "office-root.sh: the core state already names phone" >&2; exit 1; }
"${dgo}" set-state --app phone --state enabled --create --by office-root --target-has /dev/binder > set-state.log 2>&1 \
  || { cat set-state.log >&2; echo "office-root.sh: phone was not added to the phone's state" >&2; exit 1; }
grep -qE '^  phone: +\{ state: enabled, by: office-root \}' platform.state.yaml \
  || { echo "office-root.sh: the phone's state does not name phone as enabled" >&2; exit 1; }
# no secret and no domain of the host's in reach: a phone's root is rendered for the phone alone
N8N_ENCRYPTION_KEY_SECRET= OFFICE_DOMAIN= \
  CI_IDENTITY=forward-auth CI_ENV_FORCE=1 CI_DEPLOYMENT_NAME=local CI_EDGE_PORT=8080 bash scripts/ci-env.sh
"${dgo}" render > render.log 2>&1 || { cat render.log >&2; echo "office-root.sh: the core office does not render" >&2; exit 1; }

root="${tmp}/root"
cp platform.state.yaml "${root}/"
# every app's manifest — the core's and every one the install wizard may offer (141 KB): a container app is
# listed by the core and runs in the machine, whose compose files stay there (android-path.md)
"${dgo}" enabled-apps > enabled.txt 2> enabled.err || { cat enabled.err >&2; exit 1; }   # the core resolves
if [ "${apps}" = core ]; then
  # the core's own apps, as the core itself resolved them — one manifest per line of its answer
  while read -r dir id; do
    [ -f "${dir}/${id}/app.json" ] || { echo "office-root.sh: the core's ${id} has no manifest in ${dir}/" >&2; exit 1; }
    mkdir -p "${root}/${dir}/${id}"
    cp "${dir}/${id}/app.json" "${root}/${dir}/${id}/app.json"
  done < enabled.txt
else
  for m in platform-base/*/app.json apps/*/app.json; do
    mkdir -p "${root}/$(dirname "${m}")"
    cp "${m}" "${root}/${m}"
  done
fi
# …and the apps the core runs itself: the manifest, and the app's core/ whole — its code and its screen, one copy for
# every system (context/dgo/app-folder-standard.md). Installed or not is the office's to say, on the phone.
# shellcheck disable=SC2086  # the engines are flags of their own, and their paths hold no space
"${dgo}" be-child native --list ${DGO_ROOT_ENGINES:-} > runs.txt 2> runs.err || { cat runs.err >&2; exit 1; }
while read -r dir id; do
  [ -d "${dir}/${id}/core" ] || { echo "office-root.sh: ${id} runs in the core, and has no ${dir}/${id}/core" >&2; exit 1; }
  mkdir -p "${root}/${dir}/${id}"
  cp "${dir}/${id}/app.json" "${root}/${dir}/${id}/app.json"
  cp -R "${dir}/${id}/core" "${root}/${dir}/${id}/core"
done < runs.txt
# …and the other apps' names. A public tree holds no such list, and no app that is on it.
: > named.txt
if [ "${apps}" = core ]; then
  held=scripts/release/public/exclude.txt
  : > held.txt
  [ ! -e "${held}" ] || grep -E '^apps/[^/]+/$' "${held}" > held.txt \
    || { echo "office-root.sh: ${held} holds back no app, or cannot be read — no app is named by guess" >&2; exit 1; }
  "${dgo}" be-child native --cards > cards.txt 2> cards.err || { cat cards.err >&2; exit 1; }
  while read -r dir id card; do
    [ "${dir}" = apps ] && [ ! -f "${root}/apps/${id}/app.json" ] || continue
    if grep -qxF "apps/${id}/" held.txt; then continue; fi
    mkdir -p "${root}/apps/${id}"
    printf '%s\n' "${card}" > "${root}/apps/${id}/app.json"
    echo "apps ${id}" >> named.txt
  done < cards.txt
fi
mkdir -p "${root}/.generated/registry"
cp .generated/registry/console.modules.yaml "${root}/.generated/registry/"
# the office record's vocabulary: the install wizard's hue and animal are checked against the palette and
# the icon set (office-set), 28 KB
mkdir -p "${root}/platform-base/bina-ui"
cp platform-base/bina-ui/theme-tokens.css platform-base/bina-ui/bina-icons.js "${root}/platform-base/bina-ui/"

# THE SCREENS THE CORE ANSWERS ITSELF (DGO-1338). A phone has no container for «התראות» or «אפליקציות»: the
# core answers both from its own process (native.go's doors, serve's own screen) and sends their pages from
# this root — a root without them answered 404 for /a/alerts/ while its API said 200 (measured 2026-11-04 on
# a clean emulator, 0.1.85). Each screen is its directory whole: the page, its css and its js. «הרחבת הלשכה»
# too since DGO-2687 — the phone's join of the herd is the core's (native.go joinOf), and its «צימוד לשכה»
# scans the hub's invite with the QR reader in vendor/ (648 KB in all).
for d in platform-base/notifications/static platform-base/app-management/static apps/dgo-extend/static apps/phone/static; do
  [ -d "${d}" ] || { echo "office-root.sh: the core's screen ${d} is missing" >&2; exit 1; }
  mkdir -p "${root}/$(dirname "${d}")"
  cp -R "${d}" "${root}/${d}"
done

# …and the vocabulary of the offices' marks (a colour and an animal): the compiler draws a linked office's tiles with
# one where dgo-extend is installed, which it knows by this file (serve.go officeMark, DGO-4040). Read by nobody here.
cp apps/dgo-extend/identity.py "${root}/apps/dgo-extend/identity.py"

manifests="$(find "${root}" -name app.json | wc -l | tr -d ' ')"
if [ "${apps}" = core ]; then
  # exactly the core's apps, those it runs itself and those it names: one more came from nowhere. `|| true`: grep
  # answers 1 when it counts nothing, and under `set -e` that ended the script here without a word — the line below
  # says it
  catalog="$(cat enabled.txt runs.txt named.txt | sort -u | grep -c . || true)"
else
  catalog="$(ls platform-base/*/app.json apps/*/app.json | wc -l | tr -d ' ')"
fi
[ "${manifests}" = "${catalog}" ] && [ "${manifests}" -gt 0 ] \
  || { echo "office-root.sh: ${manifests} manifests of the ${apps}'s ${catalog}" >&2; exit 1; }
while read -r dir id; do   # and every app the core runs among them
  [ -f "${root}/${dir}/${id}/app.json" ] || { echo "office-root.sh: the core's ${id} has no manifest in the root" >&2; exit 1; }
done < enabled.txt
# …and the core, asked again of what was packed, runs the same apps: one whose entry stayed behind would be offered on
# the phone, and never open
# shellcheck disable=SC2086
DGO_OFFICE_ROOT="${root}" "${dgo}" be-child native --list ${DGO_ROOT_ENGINES:-} | diff runs.txt - >&2 \
  || { echo "office-root.sh: the root does not hold every app the core runs with no container (above)" >&2; exit 1; }
[ -s "${root}/.generated/registry/console.modules.yaml" ] || { echo "office-root.sh: the console's registry is empty" >&2; exit 1; }
# no value this run minted is in it — whatever its name; said by name only, never the value. Not minted: one of
# .env.ex's own, one ci-env.sh writes from its own text (a service's URL, as supabase's manifest names it too —
# the script's, public), the phone's localhost addresses. A random value, or one handed in from the host, is in
# neither file, and is checked
while IFS='=' read -r k v; do
  v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  [ "${#v}" -ge 16 ] || continue
  case "${v}" in *localhost*) continue ;; esac
  ! grep -qF -- "${v}" .env.ex || continue
  ! grep -qF -- "${v}" scripts/ci-env.sh || continue
  if grep -rqF -- "${v}" "${root}"; then echo "office-root.sh: ${k}'s value is in the root — refused" >&2; exit 1; fi
done < <(grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env)

printf 'dgo office root\ncommit %s\n' "${commit}" > "${root}/.dgo-office-root"
cp -R "${root}/." "${out}/"
echo "office root ${commit::8}: ${manifests} apps ($(grep -c . runs.txt || true) the core runs with no container, $(grep -c . named.txt || true) only named), $(find "${out}" -type f | wc -l | tr -d ' ') files, $(du -sk "${out}" | cut -f1) KB"
