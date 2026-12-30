#!/usr/bin/env bash
# test_onboard_owner.sh — whose Plane a new office's is (DGO-3484, msg 4823): `hooks/onboard` with a stand-in container.
# The example's address inherited from N8N_OWNER_EMAIL is no answer: the office's own address is taken, once.
#   bash apps/project-pln/test_onboard_owner.sh [<onboard to test>]
set -uo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; hook="${1:-${here}/hooks/onboard}"; bad=0
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
mkdir -p "${T}/scripts" "${T}/apps/project-pln/hooks"
cp "${hook}" "${T}/apps/project-pln/hooks/onboard"; cp "${here}/bootstrap.yaml" "${here}/bootstrap.py" "${T}/apps/project-pln/"
# the real lib.sh, then the container's stand-in: USERS/ADMINS answer the probe, APPLY is the applier's result
cp "${here}/../../scripts/lib.sh" "${T}/scripts/real-lib.sh"
cat > "${T}/scripts/lib.sh" <<'X'
REPO_ROOT="${T_ROOT}"; . "${T_ROOT}/scripts/real-lib.sh"; REPO_ROOT="${T_ROOT}"
running() { return 0; }; cn() { printf '%s' "$1"; }
dcx() {
  local a e=""; for a in "$@"; do case "$a" in PLANE_OWNER_EMAIL=*) e="${a#*=}" ;; esac; done
  case "$*" in *PLANE_BOOTSTRAP=*) cat >/dev/null; echo "${e}" >> "${T_ROOT}/applied"; echo "RESULT|${T_APPLY}" ;;
    *) echo "PLANE_USERS ${T_USERS} ADMINS ${T_ADMINS}" ;; esac
}
X
one() { # <name> <expected applied address or -> <expected PLANE_OWNER_EMAIL in .env> <users> <admins> <applier's answer> <.env lines…>
  local name="$1" want="$2" kept="$3" users="$4" admins="$5" apply="$6"; shift 6
  rm -f "${T}/applied"; printf '%s\n' "$@" > "${T}/.env"
  env -u PLANE_OWNER_EMAIL -u N8N_OWNER_EMAIL -u PLANE_OWNER_PASSWORD -u DEPLOYMENT_DOMAIN T_ROOT="${T}" T_USERS="${users}" T_ADMINS="${admins}" T_APPLY="${apply}" \
    PLANE_ONBOARD_WAIT=15 bash "${T}/apps/project-pln/hooks/onboard" > "${T}/out" 2>&1; local rc=$?
  local got; got="$(cat "${T}/applied" 2>/dev/null || echo -)"
  local env; env="$(sed -n 's/^PLANE_OWNER_EMAIL=//p' "${T}/.env" | tail -1)"
  if [ "${rc}" = 0 ] && [ "${got}" = "${want}" ] && [ "${env}" = "${kept}" ]; then echo "ok   ${name}"
  else bad=1; echo "FAIL ${name}: rc ${rc}, applied «${got}» (want «${want}»), .env «${env}» (want «${kept}»)"; tail -4 "${T}/out"; fi
}
D='COMPANY_SLUG=dana' ; B='COMPANY_BASE_DOMAIN=office.test'; H='DEPLOYMENT_DOMAIN=${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}'
OK='{"created":[1],"workspace":{"slug":"bina"}}'
one "a new office with the example's address gets its own" owner@dana.office.test owner@dana.office.test 0 0 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=
one "…and its next run is the same" owner@dana.office.test owner@dana.office.test 1 1 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=owner@dana.office.test PLANE_OWNER_PASSWORD=x
one "no address at all: the same" owner@dana.office.test owner@dana.office.test 0 0 "${OK}" "$D" "$B" "$H" PLANE_OWNER_EMAIL=
one "a real inherited address stands, and is not copied" person122@example.com "" 0 0 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person122@example.com PLANE_OWNER_EMAIL=
one "an example somebody wrote here is refused" - your-name@example.com 0 0 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person122@example.com PLANE_OWNER_EMAIL=your-name@example.com
one "a local office whose .env was generated with the example" owner@localhost owner@localhost 0 0 "${OK}" DEPLOYMENT_DOMAIN=localhost N8N_OWNER_EMAIL=person5@example.com PLANE_OWNER_EMAIL=person5@example.com
one "an office of the public release, whose generator wrote the export's stand-in" owner@localhost owner@localhost 0 0 "${OK}" DEPLOYMENT_DOMAIN=localhost N8N_OWNER_EMAIL=person5@example.com PLANE_OWNER_EMAIL=person5@example.com
one "…under any number" owner@dana.office.test owner@dana.office.test 0 0 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=person17@example.com
one "…and a like one that somebody wrote is still refused" - person5-dana@example.com 0 0 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person122@example.com PLANE_OWNER_EMAIL=person5-dana@example.com
one "an instance with an administrator is left alone" - "" 0 1 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=
grep -q '^PLANE_OWNER_PASSWORD=' "${T}/.env" && { bad=1; echo "FAIL …a password was minted for it"; } || echo "ok   …and no password is minted for it"
one "…also when the address is an ordinary user's" - "" 1 1 "${OK}" "$D" "$B" "$H" N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL= PLANE_OWNER_TAKE_OVER=1
one "a computer with no domain" owner@localhost owner@localhost 0 0 "${OK}" DEPLOYMENT_DOMAIN=localhost N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=
one "…and its next run is not refused" owner@localhost owner@localhost 1 0 "${OK}" DEPLOYMENT_DOMAIN=localhost N8N_OWNER_EMAIL=person2@example.com PLANE_OWNER_EMAIL=owner@localhost PLANE_OWNER_PASSWORD=x
one "a slug not filled yet makes no broken address" owner@localhost owner@localhost 0 0 "${OK}" COMPANY_SLUG= "$B" "$H" PLANE_OWNER_EMAIL=
one "the owner the credential plane named is the one kept" owner@dana.office.test person122@example.com 0 0 '{"created":[1],"owner_email":"person122@example.com"}' "$D" "$B" "$H" PLANE_OWNER_EMAIL=
exit ${bad}
