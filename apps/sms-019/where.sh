# where.sh — WHERE «019sms» runs, for its hooks. Sourced by hooks/*; defines sms_cli, which pipes the app's
# own CLI (cli.py) into its container, where it calls the service on 127.0.0.1:8019 — the routes the screen
# calls. The 019 token never reaches this shell: the service leases it from the credential plane per call.
# An app that is not running is exit 3 («not reachable», context/dgo/app-cli-api-standard.md), said on stderr.
if [ -z "$(cn sms-019)" ]; then
  echo "[019sms] the app's container is not running on this office — enable it, then: ./dgo run sms-019" >&2
  exit 3
fi

sms_cli() {
  dcx exec -T sms-019 python3 - "$@" < "$(npath "${REPO_ROOT}")/apps/sms-019/cli.py"
}

# the same, for a verb that reads its own stdin (a one-time code, a bulk's JSON): the CLI the image carries.
sms_cli_in() {
  dcx exec -T sms-019 python3 /app/cli.py "$@"
}
