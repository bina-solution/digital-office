# dgo — the digital office in Claude

One connector, `azaria-tools`, to your DGO's own MCP door (the DGO's `mcp` app). Through it Claude reads your DGO,
acts in it, and — when the DGO has «דלת לקלוד» (the `claude-connect` app) installed — runs its command line. Every
call is recorded under your name.

## Connect in two minutes

**In the DGO (once):** console → «ניהול הלשכה» → «דלת לקלוד» → install. The screen shows your MCP address.

**In Claude Code (or the Code tab of Claude Desktop):**
```
/plugin marketplace add bina-solution/digital-office
/plugin install dgo@digital-office
```
Give it `office_url` — the address the «דלת לקלוד» screen shows, e.g. `https://mcp.example.com/mcp`. On first use
Claude opens your DGO's sign-in; the token is made for you there. `/mcp` shows the connection.

**On claude.ai and in Claude Desktop's chat:** Settings → Connectors → Add custom connector → the same address.
On a Team or Enterprise plan an owner adds it once for the whole organization; each person then signs in once.
This needs the DGO's public name (a laptop DGO's `mcp.localhost` is reachable only from that computer).

## What it gives

**The command line:** `dgo` runs one DGO command — `["apps", "list"]`, `["project-pln", "tasks", "show",
"DGO-1"]` — as a list of words, never a shell. It changes the DGO, so it needs `"confirm": true`. Its output is
bounded and every run is written to the DGO's log with your name. The skill `dgo` in this plugin tells Claude how
the DGO's commands are built.

**Read:** `office_status`, `apps_list`, `app_info`, `tasks_list`, `task_show`, `drive_list`, `drive_read`,
`drive_search`.

**Change:** `task_open`, `task_comment`, `task_move`, and on your own DGO `app_enable`, `app_disable`,
`app_install`. Each change refuses to run without `"confirm": true`, and says what it did not do. A token made for
another DGO's sessions leaves the app changes and the command line out. A DGO can switch every change off
(`MCP_WRITES=off`).

Nothing here holds a password or a key. The DGO's MCP screen lists every token and revokes any of them.

## The DGO's own Claude app

A DGO's own Claude Desktop does not use this plugin: it connects through `apps/mcp/bridge/azaria_tools.py` with a
token the DGO keeps (`./dgo mcp take-token`), so its sessions and Azaria see one and the same list.

Check the plugin with `claude plugin validate apps/claude-connect/plugin`.
