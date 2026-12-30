# music's CLI helper — sourced by its hooks, never a verb itself (as voice's cli.sh).
# music_cli <verb> [args…] runs apps/music/cli.py inside this office's music container (the
# description is an argument). An office that does not run music asks the one it declares (MUSIC_URL in .env): the same program, from
# the console's network. With none declared the answer is exit 3 and where music runs.

music_container() {
  local dn
  dn="$(read_env_value DEPLOYMENT_NAME)"
  printf 'music-%s' "${dn:-bina-deployment}"
}

music_running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$(music_container)" 2>/dev/null)" = "true" ]
}

music_cli() {
  local url dn console image
  if music_running; then
    docker exec -i "$(music_container)" python -c "$(cat "${REPO_ROOT}/apps/music/cli.py")" "$@"
    return
  fi
  url="$(read_env_value MUSIC_URL)"
  if [ -z "${url}" ]; then
    echo "music: «מוזיקה» does not run on this DGO ($(music_container)), and this DGO declares no other to ask (MUSIC_URL in .env)" >&2
    return 3
  fi
  dn="$(read_env_value DEPLOYMENT_NAME)"
  console="console-${dn:-bina-deployment}"
  image="$(docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' "${console}" 2>/dev/null)"
  if [ -z "${image}" ]; then
    echo "music: ${url} is asked through this DGO's console, and ${console} does not run" >&2
    return 3
  fi
  docker run --rm -i --pull never --memory 256m --network "container:${console}" -e "MUSIC_LOCAL=${url%/}" \
    --entrypoint python3 "${image}" -c "$(cat "${REPO_ROOT}/apps/music/cli.py")" "$@"
}
