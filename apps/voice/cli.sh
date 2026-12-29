# voice's CLI helper — sourced by its hooks, never a verb itself (as hear's cli.sh).
# voice_cli <verb> [args…] runs apps/voice/cli.py inside this office's voice container, with stdin passed through (the
# text of `say`). An office that does not run voice asks the one it declares (VOICE_URL in .env): the same program, from
# the console's network. With none declared the answer is exit 3 and where voice runs.

voice_container() {
  local dn
  dn="$(read_env_value DEPLOYMENT_NAME)"
  printf 'voice-%s' "${dn:-bina-deployment}"
}

voice_running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$(voice_container)" 2>/dev/null)" = "true" ]
}

voice_cli() {
  local url dn console image
  if voice_running; then
    docker exec -i "$(voice_container)" python -c "$(cat "${REPO_ROOT}/apps/voice/cli.py")" "$@"
    return
  fi
  url="$(read_env_value VOICE_URL)"
  if [ -z "${url}" ]; then
    echo "voice: «קול» does not run on this DGO ($(voice_container)), and this DGO declares no other to ask (VOICE_URL in .env)" >&2
    return 3
  fi
  dn="$(read_env_value DEPLOYMENT_NAME)"
  console="console-${dn:-bina-deployment}"
  image="$(docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' "${console}" 2>/dev/null)"
  if [ -z "${image}" ]; then
    echo "voice: ${url} is asked through this DGO's console, and ${console} does not run" >&2
    return 3
  fi
  docker run --rm -i --pull never --memory 256m --network "container:${console}" -e "VOICE_LOCAL=${url%/}" \
    --entrypoint python3 "${image}" -c "$(cat "${REPO_ROOT}/apps/voice/cli.py")" "$@"
}
