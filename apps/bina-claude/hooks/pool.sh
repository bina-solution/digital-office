# pool.sh — sourced by this app's hooks busy and before-recreate; never a verb: it is not executable (dgo runs -x files).
# The warm pool's own sessions (DGO-3349), as the pool's record names them: the primed and the spent. A primed session
# waits idle in the reaper's keep list (~/.claude/bina-keep), which at-work.py counts as at work, idle or not (the
# Shabbat manager's clock, DGO-2623). So it held every recreate back as «busy», and the 18:46Z recreate on the Dell,
# 2026-12-14, resumed the primed local_834f85cc with «Nothing was cut…»: a second turn, and the pool gave it back as
# somebody's, a stray «Ready». at-work.py knows the pool's sessions by what was typed into them; these ids decide only
# where nothing can be read there (BINA_AT_WORK_SKIP).
# Read from the door's state FILE, never from its answer: a recreate may run while the door restarts. One line,
# space-separated, within 10 s; empty when the record cannot be read, and then nothing is left out by it (never a guess).

# the adapter (the door) as compose labels it in this office's project, else its usual name: $1 the app, $2 DN
pool_door() {
  local d
  d="$(docker ps --filter "label=com.docker.compose.project=$(office_project)" \
    --filter "label=com.docker.compose.service=$1" --format '{{.Names}}' 2>/dev/null | head -1)"
  printf '%s' "${d:-$1-$2}"
}

# the pool's sessions, read in the door's container ($1)
pool_sessions() {
  [ -n "${1:-}" ] || return 0
  local to
  to="$(timeout_bin 2>/dev/null)" || to=""
  ${to:+${to} -k 2 10} docker exec "$1" node -e '
    const fs = require("fs"), path = require("path");
    try {
      const j = JSON.parse(fs.readFileSync(path.join(process.env.BINA_CLAUDE_STATE || "/data/bina-claude", "pool.json"), "utf8"));
      const ids = [...(j.primed || []).map((p) => p && p.id), ...(j.spent || [])];
      console.log(ids.filter((x) => /^local_[0-9a-f-]+$/.test(String(x))).join(" "));
    } catch { console.log(""); }' 2>/dev/null || true
}
