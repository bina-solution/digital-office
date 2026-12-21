# where.sh — WHERE «צ׳אט עם מודלים»'s CLI runs, for its hooks. Sourced by hooks/*; defines owui_cli.
# The CLI (cli.py, standard library) is piped into the engine's own container and speaks to Open WebUI on its
# loopback. On an office that does not run the app, the herd names the office that does
# (apps/computers/herd.yaml `apps:`) and the way there is printed — never an enable on a machine the herd keeps
# light. What these lines say goes to stderr: stdout is the CLI's answer, which a caller may pipe to jq.
owui_way() {
  local home
  home="$(python3 - "${REPO_ROOT}/scripts" "${REPO_ROOT}/apps/computers/herd.yaml" "$(read_env_value DGO_OFFICE_ID)" \
    2>/dev/null <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import herd_home
offices, apps = herd_home.herd(sys.argv[2])
names = lambda k: [str(a) for a in (offices.get(k) or {}).get("aliases") or []] + [k]
home, me = str(apps.get("ai-openwebui") or ""), sys.argv[3].lower()
ours = {n.lower() for k in offices for n in names(k)}
print(names(home)[0] if home and me in ours and me not in {n.lower() for n in names(home)} else "")
PY
)"
  if [ -n "${home}" ]; then echo "the herd runs it on ${home}: ./dgo via ${home} ai-openwebui $*"
  else echo "./dgo apps up ai-openwebui"; fi
}
owui_cli() {
  if [ -z "$(cn ai-openwebui)" ]; then
    local way a
    way="$(owui_way "$@")"
    echo "[ai-openwebui] the app does not run on this office — ${way}" >&2
    # a caller that asked for JSON reads stdout: it gets the same {"ok","state"} every other answer has
    for a in "$@"; do
      if [ "$a" = "--json" ]; then
        OWUI_WAY="${way}" python3 -c 'import json,os;print(json.dumps({"ok":False,"state":"not_running","detail":os.environ["OWUI_WAY"]},ensure_ascii=False))'
        break
      fi
    done
    return 1
  fi
  # the redirect is opened by this shell, so the path is the shell's own (npath is for what docker reads)
  dcx exec -T ai-openwebui python3 - "$@" < "${REPO_ROOT}/apps/ai-openwebui/cli.py"
}
