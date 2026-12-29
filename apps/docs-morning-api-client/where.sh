# where.sh — WHERE «מורנינג» runs, for its hooks. Sourced by hooks/*; defines morning_cli, which pipes the app's own CLI
# (cli.py) into its container, where it calls the service on 127.0.0.1:8965 — the routes the screen calls. morning's key
# never reaches this shell. An app that is not running is exit 3 («not reachable», context/dgo/app-cli-api-standard.md).
if [ -z "$(cn docs-morning-api-client)" ]; then
  echo "[morning] the app's container is not running on this DGO — enable it, then: ./dgo run docs-morning-api-client" >&2
  exit 3
fi

morning_cli() {
  # `draft -` reads its request from stdin: then the CLI is the image's own, and stdin is the request
  case " $* " in *" - "*) dcx exec -T docs-morning-api-client python3 /app/cli.py "$@"; return ;; esac
  dcx exec -T docs-morning-api-client python3 - "$@" < "$(npath "${REPO_ROOT}")/apps/docs-morning-api-client/cli.py"
}
