# dgo — the digital office in Claude

One connector, `azaria-tools`, to your office's own MCP door (the office's `mcp` app). Through it, Claude reads your
office and acts in it. Every call is recorded under your name.

## What it gives

**Read:**
- `office_status`, `apps_list`, `app_info`: what is installed and running;
- `tasks_list`, `task_show`: work items;
- `drive_list`, `drive_read`, `drive_search`: files.

**Change:** `task_open`, `task_comment`, `task_move`, and on your own office `app_enable`, `app_disable` and
`app_install`.
- Each change refuses to run without `"confirm": true`, and says what it did not do.
- A token for another office's sessions leaves the app changes out: a change to an office's apps goes through that
  office.
- The office can switch every change off (`MCP_WRITES=off`).

## Install

1. **From the plugin directory**, once the plugin is published there.
2. **From a path or a git URL**, in Claude Code:
   ```
   /plugin marketplace add <path to the office checkout>/apps/mcp/plugin
   /plugin install dgo@dgo
   ```
3. **Give it your office's address**, `office_url`. It is the connection address on your office's MCP screen
   (console → MCP), for example `https://mcp.example.com/mcp`. The screen also shows it as a QR code when the office
   has a public name.

**On first use**, Claude opens your office's sign-in, and the token is made for you there.
- Nothing here holds a password or a key.
- `/mcp` in Claude Code shows the connection.
- Your office's MCP screen lists every token, and revokes any of them.

## On claude.ai and in Cowork

There, a connector needs a fixed public address. Add it as a custom connector instead:
1. Settings → Connectors → Add custom connector;
2. paste the same address.

## The office's own Claude app

An office's own Claude Desktop does not use this plugin. It connects through `apps/mcp/bridge/azaria_tools.py`,
which runs locally with a token the office keeps (`./dgo mcp take-token`). That way the app's chat and Code-tab
sessions, and the office's own Azaria, see one and the same list.
