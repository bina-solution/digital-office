# vision's CLI helper — sourced by its hooks, never a verb itself (as hear's cli.sh).
# vision_cli <verb> [args…] runs apps/vision/cli.py inside this office's vision container, with stdin passed through (the
# text of `say`). An office that does not run vision asks the one it declares (VISION_URL in .env): the same program, from
# the console's network. With none declared the answer is exit 3 and where vision runs.

vision_container() {
  local dn
  dn="$(read_env_value DEPLOYMENT_NAME)"
  printf 'vision-%s' "${dn:-bina-deployment}"
}

vision_running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$(vision_container)" 2>/dev/null)" = "true" ]
}

vision_cli() {
  local url dn console image
  if vision_running; then
    docker exec -i "$(vision_container)" python -c "$(cat "${REPO_ROOT}/apps/vision/cli.py")" "$@"
    return
  fi
  url="$(read_env_value VISION_URL)"
  if [ -z "${url}" ]; then
    echo "vision: «ראייה» does not run on this DGO ($(vision_container)), and this DGO declares no other to ask (VISION_URL in .env)" >&2
    return 3
  fi
  dn="$(read_env_value DEPLOYMENT_NAME)"
  console="console-${dn:-bina-deployment}"
  image="$(docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' "${console}" 2>/dev/null)"
  if [ -z "${image}" ]; then
    echo "vision: ${url} is asked through this DGO's console, and ${console} does not run" >&2
    return 3
  fi
  docker run --rm -i --pull never --memory 256m --network "container:${console}" -e "VISION_LOCAL=${url%/}" \
    --entrypoint python3 "${image}" -c "$(cat "${REPO_ROOT}/apps/vision/cli.py")" "$@"
}
