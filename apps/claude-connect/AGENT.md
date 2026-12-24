# Operating «דלת לקלוד» (the `claude-connect` app, DGO-4062)

The official connection between Claude and this DGO. It gives Claude the DGO's command line — `./dgo <argv>` —
through the DGO's one MCP door (`mcp`), and it holds the Claude plugin and the two-minute setup screen.

## How the pieces meet

- **Claude adds ONE address: mcp's** (`https://mcp.<domain>/mcp`). mcp does the OAuth (the person signs in to the
  DGO, the token is theirs) and serves the tools. This app adds no second door and no second token store.
- **mcp's `dgo` tool** is offered only while mcp can lease the connection `claude-connect-token` (auto-minted, in
  the vault while this app is installed; both apps lease it at the call, nothing is injected at boot, no restart).
  It needs `"confirm": true`, and a `no-app-changes` token (another DGO's sessions) never gets it.
- **This app runs the command**: `POST http://claude-connect:8080/api/run {"argv": [...], "person", "timeout"}`,
  `Authorization: Bearer $CLAUDE_CONNECT_TOKEN`. No shell (argv goes to exec as a list), stdin empty, at most
  600 s, output cut at 1 MB, the process group killed on timeout. Every run → `data/claude-connect/state/runs.jsonl`
  with the person.
- **It holds the checkout and the engine socket**, as azaria and bina-claude do (owner, 2026-09-17: "full access
  to the office"). That is what makes it a terminal and not a menu.

## Connect Claude (the two minutes)

1. Here: `./dgo apps up claude-connect` (or the apps screen). `./dgo claude-connect status` says whether the
   runner is armed and prints the address.
2. In Claude Code / the Code tab: `/plugin marketplace add bina-solution/digital-office`, then
   `/plugin install dgo@digital-office`, and `office_url` = the address. First use opens the DGO's sign-in.
3. claude.ai / Desktop chat: Settings → Connectors → Add custom connector → the same address (a Team/Enterprise
   owner adds it once for the organization). Needs the DGO's public name; `mcp.localhost` is this computer only.

```bash
./dgo claude-connect status          # armed?, the MCP address, the plugin lines, the last runs
./dgo claude-connect runs [N]        # the last N commands Claude ran, with who and the exit code
./dgo mcp status                     # who is connected (tokens, clients) — revoke there: ./dgo mcp revoke <id>
```

## Rules

- **A run is a person acting on the DGO.** An unexpected person or command in `runs` is an incident: revoke the
  token in mcp (`./dgo mcp revoke <id>`) — the runner itself trusts only mcp.
- **No open router.** The screen is behind the sign-in (admins); `/api/run` is reached on `traefik-network` only.
  Do not add an `auth_exclude` here.
- **The plugin lives in `plugin/`** and is listed in the repo's root `.claude-plugin/marketplace.json` as `dgo`.
  Check it with `claude plugin validate apps/claude-connect/plugin`.
- **The guards are the person, not the words.** `dgo` is offered only to a token whose person was an admin when it
  was made (an older token gets it after connecting again), it needs `"confirm": true`, and every run is logged.
  argv-only keeps a model's line from becoming shell syntax by accident — it is not a sandbox (`computers exec …
  -- sh -c` exists). Never put a shell in front of the argv all the same.
- A compose command that would recreate THIS container is refused (no `hooks/self-update`): run it from the host.
