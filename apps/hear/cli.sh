# hear's CLI helper — sourced by its hooks, never a verb itself (it lives beside hooks/, as kolnoa's where.sh does).
# hear_cli <verb> [args…] runs apps/hear/cli.py inside this office's hear container, with stdin passed through (the
# audio of `transcribe`). No address and no key: the program asks hear on 127.0.0.1 from inside its own container.
# hear runs where the office placed it — transcription runs on the Dell (the owner's rule) — so an office that does not
# run it asks the transcriber it declares (AZG_ASR_URL, the one its group's voice messages already go to): the same
# program, the same routes, from the console's network. It used to print a command for the other office instead, one
# that office's older checkout did not know, and a voice message of the owner's was transcribed nowhere (DGO-3975).
# With none declared, the answer is exit 3 and where hear runs. hooks/busy asks hear_running first: it is about this
# office's own hear only.

hear_container() {
  local dn
  dn="$(read_env_value DEPLOYMENT_NAME)"
  printf 'hear-%s' "${dn:-bina-deployment}"
}

hear_running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$(hear_container)" 2>/dev/null)" = "true" ]
}

hear_cli() {
  local where url dn console image rc
  if ! hear_running; then
    # the office this one uses for `speech` (its line in platform.state.yaml: `hear: {…, linked: <office>}`)
    where="$(sed -n 's/^[[:space:]]*hear:.*linked:[[:space:]]*\([a-z0-9-]*\).*/\1/p' "${REPO_ROOT}/platform.state.yaml" 2>/dev/null | head -1)"
    url="$(read_env_value AZG_ASR_URL)"
    dn="$(read_env_value DEPLOYMENT_NAME)"
    console="console-${dn:-bina-deployment}"
    if [ -z "${url}" ]; then
      echo "hear: «שמע» does not run on this office ($(hear_container))${where:+ — it runs on ${where}}, and this office declares no transcriber to ask (AZG_ASR_URL in .env)" >&2
      return 3
    fi
    # the program goes out through the console's own network, so a console that is stopped cannot carry it
    image="$(docker inspect -f '{{if .State.Running}}{{.Image}}{{end}}' "${console}" 2>/dev/null)"
    if [ -z "${image}" ]; then
      echo "hear: the transcriber${where:+ on ${where}} is asked through this office's console, and ${console} does not run" >&2
      return 3
    fi
    echo "hear: asking the transcriber${where:+ on ${where}} (${url})" >&2
    docker run --rm -i --pull never --memory 512m --network "container:${console}" -e "HEAR_LOCAL=${url%/}" \
      --entrypoint python3 "${image}" -c "$(cat "${REPO_ROOT}/apps/hear/cli.py")" "$@"
    rc=$?
    # 137: killed, and here only the memory limit kills — the file is held whole while it is sent
    [ "${rc}" -ne 137 ] || echo "hear: the file did not fit in the 512 MB this call may use — send its sound alone, or in parts" >&2
    return "${rc}"
  fi
  docker exec -i "$(hear_container)" python -c "$(cat "${REPO_ROOT}/apps/hear/cli.py")" "$@"
}
