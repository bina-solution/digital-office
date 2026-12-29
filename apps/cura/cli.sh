# cura's CLI helper — sourced by its hooks, never a verb itself. cura_cli <verb> [args…] runs server/cli.py inside this
# office's cura-api container, stdin passed through; exit 3 and the way back when that container does not run.
cura_cli() {
  local dn name
  dn="$(read_env_value DEPLOYMENT_NAME)"
  name="cura-api-${dn:-bina-deployment}"
  if [ "$(docker inspect -f '{{.State.Running}}' "${name}" 2>/dev/null)" != "true" ]; then
    echo "cura: ${name} does not run on this office — ./dgo apps start cura" >&2
    return 3
  fi
  dcx exec -T cura-api python3 /app/cli.py "$@"
}
