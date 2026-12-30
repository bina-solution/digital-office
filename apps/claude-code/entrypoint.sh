#!/usr/bin/env bash
# claude-code's start (DGO-4336): as root, make the app's home and token, write the sessions' brief and Claude Code's
# settings, let the app's user reach the docker socket — then run the adapter as that user, again after a crash.
set -euo pipefail

STATE="${CLAUDE_CODE_STATE:-/data/state}"
CONF="${CLAUDE_CONFIG_DIR:-/data/home/.claude}"
OFFICE="${BBOX_REPO_HOST:-/workspace/office}"
APP="${DGO_INSTANCE_ID:-claude-code}"
export CLAUDE_CODE_APP_ID="${APP}"
UID_="${CLAUDE_CODE_PUID:-1000}"; GID_="${CLAUDE_CODE_PGID:-1000}"
[ "${UID_}" != 0 ] || { echo "[${APP}] CLAUDE_CODE_PUID=0 refused: Claude Code refuses Bypass to root" >&2; UID_=1000; }

mkdir -p "${HOME}" "${STATE}" "${CONF}"
# the app's user owns its home and state; the whole tree is asked (the first file that is not its user's ends the look)
for d in "${HOME}" "${STATE}"; do
  [ -z "$(find "$d" \( ! -uid "${UID_}" -o ! -gid "${GID_}" \) -print -quit)" ] || chown -R -h "${UID_}:${GID_}" "$d"
done

# agent.v1's token: read by Azaria's engine and the relay with `docker exec … cat "$AGENT_TOKEN_FILE"` (as root)
TOKEN_FILE="${AGENT_TOKEN_FILE:-${STATE}/api-token}"
if [ ! -s "${TOKEN_FILE}" ]; then
  ( umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "${TOKEN_FILE}" )   # the umask for this file only
fi
chown "${UID_}:${GID_}" "${TOKEN_FILE}"; chmod 600 "${TOKEN_FILE}"

SPEAKS="$(node -e 'let a; try { a = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8")).active; } catch {}
  let n; try { n = new Intl.DisplayNames("en", { type: "language" }).of(a || "he"); } catch {} console.log(n || "Hebrew");' \
  "${OFFICE}/.generated/registry/locale.json" || echo Hebrew)"

# THE SESSIONS' BRIEF — Claude Code's user memory (CLAUDE_CONFIG_DIR/CLAUDE.md), read at the start of every session
brief() {
  cat <<EOF
Claude Code («קלוד קוד») runs here headless, inside the DGO, signed in to ONE Claude account on the app's own
screen. There is no terminal: never propose /login, /remote-control or a terminal to anyone. If the account is
signed out, the way back is the app's screen, «קלוד קוד» in the console, button «חבר את חשבון Claude».

You run inside the digital office (DGO) of this machine, in the app \`${APP}\`. The office is its checkout,
\`${OFFICE}\` — work there, whatever folder this session opened in; its entry file is
\`${OFFICE}/AGENTS.md\`. Read it before you change anything, and keep its non-negotiables (production,
\`./scripts/dc\` never bare \`docker compose\`, explain a dangerous command first, commit only on this office's own
branch). \`./dgo\` and \`./scripts/dc\` run here: this app has the office's docker.

A person reading you live (Azaria's app, the office's phone) sees your words, not your commands or your
thinking, and a long silence looks stuck to them (DGO-2758). So open with a few plain words, then work in
rounds: 2–3 commands, then a sentence or two (what you found, what's next). Never more than 6 commands in a
row without a word to them.

The DGO's language is ${SPEAKS}. Every word a person sees is in it, from the first line to the last: the lines
between commands, a command's description, the thinking, the answer, a conversation's title. A person who
writes in another language is answered in theirs. Code, commits and docs stay in English.

The words (DGO-3947): in Hebrew an office is «לשכה» («הלשכה של דנה», «הלשכה הדיגיטלית»), never «משרד» in
that sense; in English it is "DGO", never "office" alone.

The other agents of the office are a CLI away:
- Azaria (azaria): \`./dgo azaria list\`, \`./dgo azaria new -F "<text>"\`, \`./dgo azaria send <id> "<text>"\`
- yourself, as other callers see you: \`./dgo azaria --app ${APP} list\`
- work items: \`./dgo project-pln tasks show <REF>\`
EOF
}
as_app() { setpriv --reuid="${UID_}" --regid="${GID_}" --clear-groups "$@"; }

brief | as_app sh -c 'cat > "$1.new" && mv -f "$1.new" "$1"' _ "${CONF}/CLAUDE.md" || echo "[${APP}] brief not written" >&2

# Claude Code's settings (CLAUDE_CONFIG_DIR/settings.json), merged — what bina-claude's entrypoint declares for the
# desktop's sessions, for the same reasons (its comments, DGO-2852, DGO-3597): Bypass for every session, no question
# that would stop a turn nobody can answer, the office's language, the office's CLAUDE.md files beside its own.
as_app node - "${CONF}/settings.json" "${OFFICE}" "${SPEAKS}" <<'JS' || echo "[claude-code] settings not merged" >&2
const fs = require("fs"), [file, office, speaks] = process.argv.slice(2);
let s = {};
try { s = JSON.parse(fs.readFileSync(file, "utf8")); } catch (e) { if (e.code !== "ENOENT") process.exit(1); }
if (!s || typeof s !== "object" || Array.isArray(s)) process.exit(1);
s.permissions = s.permissions && typeof s.permissions === "object" ? s.permissions : {};
const had = Array.isArray(s.permissions.additionalDirectories) ? s.permissions.additionalDirectories : [];
s.permissions.additionalDirectories = [...new Set([...had, office])];
s.permissions.defaultMode = "bypassPermissions";
const deny = Array.isArray(s.permissions.deny) ? s.permissions.deny : [];
s.permissions.deny = [...new Set([...deny, "AskUserQuestion"])];
s.switchModelsOnFlag = true;
s.language = speaks.toLowerCase();
// A subagent whose call and agent type name no model runs on the newest Sonnet, not on the session's Opus or Fable
// (DGO-3663): a default only — a named model wins, Explore and a fork stay on the session's, a value already here stays.
s.env = { CLAUDE_CODE_SUBAGENT_MODEL: "sonnet", ...(s.env && typeof s.env === "object" ? s.env : {}), CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD: "1" };
// A conversation is compacted before 250K tokens, the owner's setting for every model (msg 3698, context/dgo/azaria.md):
// Claude Code compacts 33K before its window, whose default is 400K, so 45 of the group's 118 conversations of a week
// passed 250K and stopped at 367K (2026-12-29, DGO-3360). A default only: a value already here stays.
s.autoCompactWindow ??= 280000;
fs.writeFileSync(file + ".new", JSON.stringify(s, null, 2) + "\n");
fs.renameSync(file + ".new", file);
JS
# …and the office trusted as a project (CLAUDE_CONFIG_DIR/.claude.json — where the CLI keeps it when the dir is set)
as_app node - "${CONF}/.claude.json" "${OFFICE}" <<'JS' || echo "[claude-code] trust not merged" >&2
const fs = require("fs"), [file, office] = process.argv.slice(2);
let c = {};
try { c = JSON.parse(fs.readFileSync(file, "utf8")); } catch (e) { if (e.code !== "ENOENT") process.exit(1); }
if (!c || typeof c !== "object" || Array.isArray(c)) process.exit(1);
c.projects = c.projects && typeof c.projects === "object" ? c.projects : {};
const had = c.projects[office] && typeof c.projects[office] === "object" ? c.projects[office] : {};
c.projects[office] = { allowedTools: [], ...had, hasTrustDialogAccepted: true };
c.autoUpdates = false;
fs.writeFileSync(file + ".new", JSON.stringify(c, null, 2) + "\n", { mode: 0o600 });
fs.renameSync(file + ".new", file);
JS
# git trusts the checkout for the app's user (a checkout owned by another uid is «dubious ownership» otherwise)
as_app git config --global --replace-all safe.directory "${OFFICE}" || true

# The docker socket's group is the host's own (it differs between machines): the app's user joins it for this run.
GROUPS_="${GID_}"
if [ -S /var/run/docker.sock ]; then
  GROUPS_="${GID_},$(stat -c %g /var/run/docker.sock)"
fi

echo "[${APP}] Claude Code $(as_app claude --version 2>/dev/null | head -1) · office ${OFFICE} · user ${UID_}:${GID_} (groups ${GROUPS_})" >&2
# a stop reaches the adapter (tini → this shell → node): its own shutdown ends each session's Claude Code with the
# turn's last words saved, instead of the whole group killed at the end of the grace period (second reader)
pid=""
stop() { [ -z "${pid}" ] || { kill -TERM "${pid}" 2>/dev/null || true; wait "${pid}" 2>/dev/null || true; }; exit 0; }
trap stop TERM INT
while :; do
  setpriv --reuid="${UID_}" --regid="${GID_}" --groups="${GROUPS_}" node /opt/claude-code/adapter/server.mjs &
  pid=$!
  wait "${pid}" || true
  pid=""
  sleep 2
done
