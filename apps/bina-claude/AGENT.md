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
  (= `./dgo azaria --app bina-claude new -F "<text>"`).
- Its sessions: `./dgo azaria --app bina-claude list|show <id>|send <id> "<text>"|follow <id>|log <id>|cancel <id>`.
  Another office's: `./dgo azaria --office <office> --app bina-claude …` (over its link, or over this office's
  Computers app while there is none).
- Is it signed in, and if not why: `./dgo bina-claude signed-in` (exit 3 = signed out, 1 = unknown).
  `./dgo bina-claude status` is the adapter's view. A lost sign-in rings a notice by itself (adapter/signin-watch.mjs).
- Signing in happens once, in the desktop tile only: «Continue with Google» (on the same screen, computer or phone) or
  «Continue with email» (the link opened on the phone shows a code to type in the app). The password, the code and the
  consent are not typed by an agent: a typed secret lands on a command line and in a journal (browser42 AGENT.md,
  «Never type a secret»). That one step is recorded on the item with its link, and the rest goes on.
- **More Claude accounts = more copies** (DGO-1920): `./dgo apps instance add bina-claude [--key work]` adds
  `bina-claude-2` (or `-work`) — its own desktop, volume, tile «קלוד דסקטופ 2» and sign-in. Every verb above takes
  the copy's id in place of `bina-claude`. `./dgo apps instance list|remove`; context/private/docs/app-instances.md.
- **At most 4 WORKERS' turns at once** (`BINA_CLAUDE_MAX_TURNS` in the office's .env; 0 = no cap; DGO-2126 — the HP
  starved on ten). A worker's turn asked for beyond it waits in the adapter's line (adapter/turn-queue.mjs): the
  answer is 202 `queued` with its place and `qid`, and it goes by itself when a turn ends. `show` counts what waits;
  what the line gave up on is in the session's `line_failed`, by `qid`. Turns started on the app's own screen are
  counted, never held. THE OWNER'S never wait and are not counted (DGO-3169, msg 4004): agent.v1 `lane: "owner"` (the
  console's Claude chat) and `lane: "group"` (his group's answerer). Below `BINA_CLAUDE_MIN_MB` (500) free, a worker's
  turn waits, and once his has started one worker's turn yields (cancelled, a resume waits in the line). A busy turn
  with no step for `BINA_CLAUDE_HUNG_MIN` (20) is hung — in `/v1/health` `hung[]` and `agent list` with its last tool
  call, not counted — and gets Esc at `BINA_CLAUDE_HUNG_CANCEL_MIN` (60), the session kept.
- **Nothing waits on the app's screen** (DGO-3597): the seeded settings deny `AskUserQuestion` and set
  `switchModelsOnFlag`. A question asked anyway (`waiting_for: input needed`) is
  read off its page and shown in the console with its options, answered there (`POST /v1/sessions/<id>/answer
  {option}`, `GET …/question`); at `BINA_CLAUDE_WAIT_MIN` (10) the adapter answers its first option, or cancels it when
  it has none. An approval (any other `waiting_for`) is never pressed, answered or Esc'd by a script: past 10 min it is
  a warning notice on the board. `dgo azaria list` says `waiting <how long>  for: <what>`.
- **A dialog that stands over the app is said** (adapter/dialog.mjs, DGO-4341): one the tree knows is closed by its own
  «Close», any other is never pressed. Until a call finds it gone `/v1/health` is `ok: false`, `code: "dialog"`, and one
  that stands a quarter of an hour is ONE error notice on the board. The whole rule: README.md, «A dialog over the app».
- **A session the account's usage limit cut goes on by itself** (DGO-2887): every 5 minutes the adapter runs
  `wake-cut.py`, which sends each cut («You've hit your session limit · resets …») one message a minute after its
  reset, once, at most 3 in 10 minutes — never a stopped, archived or scheduled-task session, never a cut left over
  2 h. `./dgo bina-claude wake-cut` shows what it would wake and why the rest are left; the log is the adapter's
  `/data/bina-claude/wake-cut.log`; `BINA_CLAUDE_WAKE_CUT=off` stops it.
- **A session that stopped mid-work is said on its item and resumable in the account signed in now** (DGO-3646): cut by
  the account's limit (a weekly one too), or killed mid-turn by a restart (its transcript ends on a tool's call or
  answer). `./dgo bina-claude stopped` lists them («נעצרו», every account's, with item and transcript);
  `./dgo bina-claude resume <id>` opens a new session from the transcript (refused while the signed-in account is the
  one cut). Every 5 minutes the adapter runs `stops.py round --apply`: one line on each new stop's item, once
  (`/data/bina-claude/stops.log`); a stopped session says `stopped` in its summary, so the desk ends a promise its maker
  can no longer keep and the request reads «נעצר», not «בעבודה». API: `GET /v1/stopped`, `POST /v1/stopped/<id>/resume`.
  `BINA_CLAUDE_STOPS=off` stops the round.
- The app's sessions run with full access to the checkout and the engine, and reach Azaria with `./dgo azaria …`.
- Never restart bina-claude-desktop from a session it is running, and back up its `/config` (the volume's
  `desktop` folder) before any recreate.
