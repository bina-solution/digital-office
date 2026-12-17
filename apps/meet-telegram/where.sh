# where.sh — WHERE meet-telegram runs, for its hooks. Sourced; gives mt_cli (cli.py piped into the app's own container).
#
# The app runs where the office's group bot is (apps/computers/herd.yaml). On an office that does not run it the verbs
# say so in a line.
if [ -z "$(cn meet-telegram)" ]; then
  if grep -Eq '^  meet-telegram:[[:space:]]*\{[^}]*(state:[[:space:]]*enabled|enabled:[[:space:]]*true)' "${REPO_ROOT}/platform.state.yaml" 2>/dev/null; then
    die "[meet-telegram] the app is enabled on this office but its container is not running — ./dgo run meet-telegram"
  fi
  die "[meet-telegram] the app does not run on this office — it runs beside the group's bot (herd.yaml)"
fi

mt_cli() {
  dcx exec -T meet-telegram python3 - "$@" < "$(npath "${REPO_ROOT}")/apps/meet-telegram/cli.py"
}
