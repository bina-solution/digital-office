# where.sh — WHERE meet-zoom runs, for its hooks. Sourced; gives mz_cli (cli.py piped into the app's own container).
#
# The app runs where its account's key is typed and where «פגישות» runs (apps/computers/herd.yaml). On an office that
# does not run it the verbs say so in a line — reaching a linked office's copy (scripts/herd_home.py, as
# apps/domain-internic/where.sh does) comes when a second office needs it.
if [ -z "$(cn meet-zoom)" ]; then
  if grep -Eq '^  meet-zoom:[[:space:]]*\{[^}]*(state:[[:space:]]*enabled|enabled:[[:space:]]*true)' "${REPO_ROOT}/platform.state.yaml" 2>/dev/null; then
    die "[meet-zoom] the app is enabled on this office but its container is not running — ./dgo run meet-zoom"
  fi
  die "[meet-zoom] the app does not run on this office — ./dgo apps enable meet-zoom"
fi

mz_cli() {
  dcx exec -T meet-zoom python3 - "$@" < "$(npath "${REPO_ROOT}")/apps/meet-zoom/cli.py"
}
