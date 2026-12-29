# issuer.sh — WHO issues the business's documents here, for the hooks of accounting that prepare and issue one (DGO-4051).
# Sourced after scripts/lib.sh. accounting holds no line of any service's code: a service that issues documents is an app
# of its own, and what makes it one is the interface in its manifest, `docs-provider.v1` (context/dgo/provider-apps.md).
# The verbs are that interface's, so they are the same words whichever service answers.
issuers() {   # the provider apps running on this DGO, one id a line
  local f id
  for f in $(grep -l '"interface": *"docs-provider\.v1"' "${REPO_ROOT}"/apps/*/app.json 2>/dev/null); do
    id="$(basename "$(dirname "${f}")")"
    [ -n "$(cn "${id}")" ] && echo "${id}"
  done
}

issuer() {    # the one in use: the only one there is, or the one the DGO chose. Never a guess between two
  local all chosen n
  all="$(issuers)"; chosen="$(read_env_value ACCOUNTING_ISSUER)"; n="$(printf '%s' "${all}" | grep -c .)"
  if [ -n "${chosen}" ]; then
    printf '%s\n' "${all}" | grep -qx -- "${chosen}" && { echo "${chosen}"; return 0; }
    echo "[accounting] ACCOUNTING_ISSUER is ${chosen}, and no such service runs here${all:+ (running: $(echo ${all}))}" >&2; return 3
  fi
  [ "${n}" = 1 ] && { echo "${all}"; return 0; }
  if [ "${n}" = 0 ]; then
    echo "[accounting] no service that issues documents by command runs on this DGO; the business's own documents are issued on the screen «המסמכים שלי»" >&2; return 3
  fi
  echo "[accounting] more than one service issues documents here: $(echo ${all}). Choose one: ACCOUNTING_ISSUER in .env" >&2; return 1
}
