# claude-code — «קלוד קוד» (Claude Code)

Anthropic's Claude Code CLI, unmodified and pinned (2.1.355), as an **app provider of Azaria** beside «קלוד דסקטופ»
(`bina-claude`) — never instead of it (DGO-4336). One Claude account per copy; another account is an instance
(`./dgo apps instance add claude-code`).

## How it works

- **Sessions** are Claude Code's own processes, headless: `claude -p --input-format stream-json --output-format
  stream-json`, one process per live session, kept across turns (adapter/claude.mjs). A message mid-turn goes into the
  CLI's own queue (`priority: next` = a steer, `later` = after the turn); a stop, a model and a run mode are control
  requests answered with receipts. An idle session is closed after 10 min and opened again by its next message with
  `--resume` (0.12–0.15 s). The transcript is the CLI's (`$CLAUDE_CONFIG_DIR/projects/…/<uuid>.jsonl`).
- **One process waits ready** (`hub.warm`, DGO-2907): the person's next new conversation takes it, so Claude Code's own
  start (20 s and more on a busy machine) is never on their clock. Their last conversation keeps its process an hour. A
  session's commands run at nice 10, behind its words (`adapter/low.sh`), except one that takes the heavy-job slot, which everyone waits for (DGO-4590); the app's CPU weight is `platform/profiles/priority.yml`'s.
- **Subagents** whose call and agent type name no model run on the newest Sonnet (`CLAUDE_CODE_SUBAGENT_MODEL` in the
  CLI's settings.json, written by entrypoint.sh, DGO-3663). A named model wins; Explore and a fork stay on the session's.
- **Compaction** comes before 250K tokens, the owner's setting (msg 3698): `autoCompactWindow` 280000 in the same file,
  written only where none is; the CLI compacts about 33K before its window, whose own default is 400K (DGO-3360).
- **agent.v1** on :3091 (adapter/server.mjs), the same contract as every Claude app (context/dgo/agent-contract.md):
  Azaria's engine forwards to it by name — `engine: claude, app: claude-code` — and the relay reaches it through her.
  Health, limits and `/healthz` need no token; the rest needs `$AGENT_TOKEN_FILE`'s.
- **The screen** on :8080, the console's «קלוד קוד» tile: signed in or not, the one button that signs it in, a try.

## The sign-in — the standard way, and the only way

The person whose account it is signs in on the app's screen, through **Claude Code's own flow**
(`claude auth login --claudeai`, adapter/signin.mjs + pty-login.py): the button opens Anthropic's page at claude.ai,
the person presses Authorize there and pastes the code Anthropic shows into the screen. The code goes to the CLI as
keystrokes and nowhere else (never logged, never kept); the CLI keeps its own credential in its own config dir.
That is what Anthropic allows a platform that hosts Claude Code: «sign-in to a Claude account must complete through
Anthropic's own flow», and the platform does not «collect, store, or intermediate» the credential
(code.claude.com/docs/en/legal-and-compliance). So:

- never `claude setup-token`, never a token in `.env` or the vault, never `ANTHROPIC_API_KEY` in this container;
- never a sign-in command for anyone to type, never a terminal: the screen's button is the way (`./dgo claude-code connect`
  prints its link);
- no agent types the code: it is the person's.

A sign-in lasts about 30 days (Anthropic's refresh grant); the owner is told a week before, and once when it is gone,
with the screen's link (notifications). Signed out, the door says so (`/v1/health` `ok: false, code: signed-out`) and
refuses a message without sending it, in the app's own words.

## CLI

- `./dgo claude-code status [--json]` — up, signed in, as whom, until when (exit 0 / 3 signed out / 1 unknown)
- `./dgo claude-code sessions [--json]`, `./dgo claude-code connect` (the screen's link), `./dgo claude-code busy`
- sessions: `./dgo azaria --app claude-code list|new|send|follow|cancel …`, or through Azaria: `./dgo azaria new` with the
  engine set to `claude-code`

## Stability (what keeps it working)

A hung turn (no word from the CLI for 20 min) is stopped, then killed; a process that died mid-turn is said as
`crashed` and resumed once on its transcript; a session the account's usage limit cut goes on by itself after the reset
the CLI announced (at most 3 an hour); a process past 1.5 GB is renewed between turns; at most 6 live processes and 4
workers' turns at once (the owner's never wait). The app is recreated only when idle (`hooks/busy`). A hold of 2 h ends anyway
(follow): `hooks/before-recreate` keeps who is at work, `hooks/after-recreate` tells each of them once to go on.

## Files

`adapter/claude.mjs` sessions · `adapter/office-effort.mjs` the level a session with none named opens on: the
group's `azaria.effort`, else `xhigh` (DGO-3976) · `adapter/signin.mjs` + `pty-login.py` the sign-in · `adapter/server.mjs` the two doors ·
`adapter/opening.mjs` a reply's first words from a process that already stands (`/v1/opening`, DGO-2907), served by the
part `claude-code-first` (`adapter/first.mjs`) at a processor weight of its own ·
`adapter/cli.mjs` the CLI's verbs inside the container · `static/` the screen · `entrypoint.sh` the brief
(`$CLAUDE_CONFIG_DIR/CLAUDE.md`), settings and trust · tests: `adapter/test/test_opening.mjs`, `adapter/test/test_claude_code.mjs` (a fake CLI that speaks
the measured protocol).
