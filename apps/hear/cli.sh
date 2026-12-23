# hear's CLI helper — sourced by its hooks, never a verb itself (it lives beside hooks/, as kolnoa's where.sh does).
# hear_cli <verb> [args…] runs apps/hear/cli.py inside this office's hear container, with stdin passed through (the
# audio of `transcribe`). No address and no key: the program asks hear on 127.0.0.1 from inside its own container.
# hear runs where the office placed it — transcription runs on the Dell (the owner's rule) — so on an office that
# does not run it, the answer is exit 3 and where to ask instead.

hear_container() {
  local dn
  dn="$(read_env_value DEPLOYMENT_NAME)"
  printf 'hear-%s' "${dn:-bina-deployment}"
}

hear_running() {
  [ "$(docker inspect -f '{{.State.Running}}' "$(hear_container)" 2>/dev/null)" = "true" ]
}

hear_cli() {
  local where
  if ! hear_running; then
    # the office this one uses for `speech` (its line in platform.state.yaml: `hear: {…, linked: <office>}`)
    where="$(sed -n 's/^[[:space:]]*hear:.*linked:[[:space:]]*\([a-z0-9-]*\).*/\1/p' "${REPO_ROOT}/platform.state.yaml" 2>/dev/null | head -1)"
    echo "hear: «שמע» does not run on this office ($(hear_container))${where:+ — it runs on ${where}: ./dgo via ${where} hear $1}" >&2
    return 3
  fi
  docker exec -i "$(hear_container)" python -c "$(cat "${REPO_ROOT}/apps/hear/cli.py")" "$@"
}
