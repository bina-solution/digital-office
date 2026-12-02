# bina-claude — «קלוד דסקטופ» (Claude Desktop): Claude inside the office

**Claude Desktop is ONLY the official Claude Desktop app with ONE login; there is no terminal; never propose
/login or a terminal.** (The owner, 2026-11-09, DGO-1684: «Delete the terminal and make sure nobody gets
mixed up again». Gate G105 holds it.) Its id stays `bina-claude`; «בינה קלוד» was its name until DGO-1920.

The app is streamed into the console tile «קלוד דסקטופ» and signed in to the owner's Claude account. Every
channel runs on that one sign-in: the screen (UI), `./dgo …` (CLI), agent.v1 on :3091 (API) and the office
timeline's lane `bina_claude` (flow). Its sessions are office data on one volume.

- Every Claude session of the app: `./dgo bina-claude sessions`; one conversation: `./dgo bina-claude show
  <id>` (`--json` on both).
- Ask Claude and wait for the answer: `./dgo bina-claude ask "<text>"`
  (= `./dgo agent --app bina-claude new -F "<text>"`).
- Its sessions: `./dgo agent --app bina-claude list|show <id>|send <id> "<text>"|follow <id>|log <id>|cancel <id>`.
  Another office's: `./dgo agent --office <office> --app bina-claude …` (over its link, or over this office's
  Computers app while there is none).
- Is it signed in, and if not why: `./dgo bina-claude signed-in` (exit 3 = signed out, 1 = unknown).
  `./dgo bina-claude status` is the adapter's view. A lost sign-in rings a notice by itself (adapter/signin-watch.mjs).
- Signing in happens once, in the desktop tile only: «Continue with Google» (Google's page opens on the same
  screen, computer or phone) or «Continue with email» (the link opened on the phone shows a code to type in the
  app). The password, the code and the consent are not typed by an agent: Claude itself does not (the model's own
  limit, not an office rule), and any agent's typed secret lands on a command line and in a journal (browser42
  AGENT.md, «Never type a secret»). That one step is recorded on the item with its link, and the rest goes on.
- **More Claude accounts = more copies** (DGO-1920): `./dgo apps instance add bina-claude [--key work]` adds
  `bina-claude-2` (or `-work`) — its own desktop, volume, tile «קלוד דסקטופ 2» and sign-in. Every verb above takes
  the copy's id in place of `bina-claude` (`./dgo bina-claude-2 signed-in`, `--app bina-claude-2`).
  `./dgo apps instance list|remove`; context/private/docs/app-instances.md.
- **At most 4 turns at once** (`BINA_CLAUDE_MAX_TURNS` in the office's .env; 0 = no cap; DGO-2126 — the HP
  starved on ten). A turn asked for beyond it waits in the adapter's line (adapter/turn-queue.mjs): the answer is
  202 `queued` with its place and `qid`, and it goes by itself when a turn ends. `show` counts what waits; what the
  line gave up on is in the session's `line_failed`, by `qid`. Turns started on the app's own screen are counted,
  never held.
- The app's sessions run with full access to the checkout and the engine, like Azaria, and reach Azaria with
  `./dgo agent …`.
- Never restart bina-claude-desktop from a session it is running, and back up its `/config` (the volume's
  `desktop` folder) before any recreate.
