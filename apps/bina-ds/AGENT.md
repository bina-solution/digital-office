# Operating «עזריה» (the `bina-ds` app)

The office's AI: a Hebrew agent harness (DeepSeek Harness 0.2.2-rc.3) where the office agents live, at
`azaria.<domain>` and in the console tile. Azaria is the default agent and acts; Raphael is the guardian
and only proposes. People talk to them in the tile. Every other caller (a script, another agent, a linked
office) speaks agent.v1 to the agent door, for which the CLI is `dgo agent`. The tile's «Claude» panel
shows and drives the official Claude app's sessions (`bina-claude`, its one sign-in): a message sent there
runs in that app and counts against the owner's Claude plan.

## From the server's shell (`dgo agent`, layer 0)

```bash
./dgo azaria list                         # sessions: running / idle, title, goal
./dgo azaria show|log|follow <id>         # one session: its state, its history, live
./dgo azaria wait <id> [--for S]          # block until the turn ends (default 3600 s), print the answer
./dgo azaria new -t "<title>" "<text>"    # a new session, first message sent (- reads stdin)
./dgo azaria send <id> "<text>"           # queue a message; --steer into the running turn
./dgo azaria do <DGO-12>                  # hand him a work item: «complete task @project-pln/DGO-12»
./dgo azaria goal <id> get|set|pause|resume|clear|complete
./dgo azaria tasks list|show …            # his work items (dgo project-pln tasks --as azaria)
./dgo azaria doctor | whoami | models | presets
./dgo azaria --office <office> …          # the same verbs, on a linked office's agent
```

`<id>` may be a unique prefix, and `--json` gives the contract's JSON. Exit codes: 3 unreachable,
4 not found, 5 auth, 6 ambiguous. The door is `http://bina-ds:3081` (agent.v1: `/v1/sessions…`
with the office's bearer token; `/v1/health` is open).

## Rules

- **A session costs money and acts.** `new`, `send`, `do`, `cmd` and `goal set` start LLM work, and
  the agent runs with full access to the office (the engine socket, a writable checkout).
  - A message to Azaria is an instruction to an operator with root.
  - Hand him only what the owner asked for, in the owner's words, with the work item's ref.
- Reading sessions is free. `cancel` drops the turn that is running.
- `model --set` also changes the office's default model, and `preset` changes how a session
  behaves. Both are the owner's to ask for.
- His work items are written as him (`tasks start|done|comment|take` are logged as azaria).
- **Every file Azaria makes lives in «קבצים» under `עזריה/`** (the owner, msg 6720, DGO-3923):
  `עזריה/הדמיות` (simulations, mocks, screenshots), `עזריה/תוכניות` (plans), `עזריה/מחקרים`
  (research), `עזריה/דוחות` (reports), `עזריה/בדיקות` (test runs). Save with
  `./dgo drive put "עזריה/<folder>/<name>" < <file>`, and give the owner that file's link, not a `/tmp` path.

## Traps

- **Never recreate bina-ds from inside a session.** The compose guard hands it to
  `hooks/self-update`, which waits for quiet, forces after 3 h (5 min with `DGO_UPDATE_NOW=1`), and
  rolls back if the new one is unhealthy.
- An office that runs bina-ds off (the MacBook does) reaches a linked office's agent with
  `--office <office>`.

Gates: no registered gate names this app yet (the inventory's gate cell); its own tests.
