# Operating «MCP» (the `mcp` app, DGO-1687)

The office's MCP server: one URL an AI application (Claude Desktop, Claude Code, any MCP client)
adds as a connector to reach this office — read its apps, its work items and its files, and change
it. It is a DOOR onto work that other apps own: it never holds a second copy of anything and never
reaches into a volume or a database.

## The one URL

`<origin>/mcp` — on a laptop office that is `http://mcp.localhost:8080/mcp`, on a server office
`https://mcp.<domain>/mcp` (`console.<domain>/mcp` too, DGO-4825). The origin is the app's own (`MCP_BASE_URL`); `GET /manifest` answers
the live contract and the tool list.

An MCP client does not need a token typed into it. It gets `401` with
`WWW-Authenticate: Bearer resource_metadata="…"`, reads the metadata, registers itself, sends the
person to `/oauth/authorize` (which is behind the office's sign-in), and exchanges the code for a
bearer token. That is the whole connector flow, and nothing here has a password of its own.

```bash
./dgo mcp status                 # who is connected: URL, clients, tokens (scope, expiry), last calls
./dgo mcp tools                  # every tool, read or WRITE, with its description
./dgo mcp token "<label>"        # a token for a client with no OAuth in it (printed ONCE)
./dgo mcp token "<office>" --no-app-changes --ttl 0 --row mcp-token-<office>   # into the vault, never printed
./dgo mcp take-token [--in azaria]   # the taken row → the bridge's 600 file, never printed
./dgo mcp revoke <id>            # revoke one, by the id status shows
```

## Claude and Azaria: one bridge, one list (DGO-3062, `bridge/README.md`)

- **Both clients start `bridge/azaria_tools.py`**, as the stdio server `azaria-tools`. Claude Desktop's config takes
  only command servers. Both see `mcp__azaria-tools__*` from THIS registry.
- **Another office's door gives no app changes.** The bridge hides `app_enable`, `app_disable` and `app_install`,
  and refuses a call to one; the token scope `no-app-changes` does the same here.
- **The token** sits in a 600 file, written by `take-token` from the row the office took, and is never printed.
- **Another Claude account** uses the plugin `dgo`, which lives with claude-connect (`apps/claude-connect/plugin/`).

## Tools (the registry is `mcp.py`; the live list is `GET /manifest`)

Read: `office_status`, `apps_list`, `app_info`, `tasks_list`, `task_show`, `drive_list`,
`drive_read`, `drive_search`, `web_search` (the app `web-search`, DGO-4351).
Change — each refuses without `"confirm": true` and says what it did not do: `app_enable`,
`app_disable`, `app_install`, `task_open`, `task_comment`, `task_move`.

Beyond the tool registry there is no verb: a caller who wants something else wants another tool,
added in `mcp.py` — never a shell, never a docker socket. This app does not hold the engine.

## Rules

- **A token is a person.** Every call is written to `/data/calls.jsonl` with the person's name, the
  tool and the time, and the screen shows it. A connector added by somebody is a person acting on
  the office; treat an unexpected token in `dgo mcp status` as an incident and revoke it.
- **The screen is behind the office's sign-in; `/mcp` and `/oauth/{token,register,revoke}` are not.**
  That is declared (`app.json` `auth_exclude`) and carried by this app's own `mcp-open-*` routers in
  `docker-compose.yml`. Adding a prefix to one list and not the other either publishes a screen or
  breaks every connector — change both, in one commit, and run the gates.
- **The sign-in header is believed only from the office's edge.** `MCP_TRUSTED_PROXIES` names them
  (traefik, the link door, the console) and the app resolves them by address. Any other container
  on `traefik-network` that writes `X-authentik-username` is ignored — that is DGO-1304's rule, and
  it is the reason a token can never be minted in somebody else's name. The peer is the RAW one:
  the image runs uvicorn `--no-proxy-headers`, so no header sets it (DGO-3062).
- **Writes can be switched off** (`MCP_WRITES=off`): the read tools answer and every change tool
  refuses. It is the honest way to lend the office to a model you do not trust yet.
- The office's own keys are used at call time and never stored here: the Plane token is read from
  the credential plane (`plane_local_api_token-<account>`, `MCP_PLANE_ACCOUNT`, default `local`),
  the app-management and drive addresses come from the environment.

## Traps

- **`/mcp` answers JSON, never SSE.** The transport allows either; a client that asks for a
  server-initiated stream gets `405` on `GET /mcp` and falls back to plain POST.
- **Batch JSON-RPC is refused** (2025-06-18 removed it): one message per request.
- **A 401 is the point, not a fault.** It carries the `resource_metadata` link; a client that does
  not read it reports "no authentication method" and no URL.
- **`/oauth/authorize` needs a browser that is signed in to the office.** A script cannot complete
  the flow; give it a token from `./dgo mcp token` instead.
- **The volume is the credential store.** Deleting it (`uninstall --purge`) disconnects every client
  and every token; the office is otherwise untouched.
- **`app_install` needs a catalog entry on THIS office.** It previews, then installs the preview;
  an app that is already here is refused by name (use `app_enable`).
- The address must be reachable from where the client runs. A `.localhost` office is reachable only
  from that machine unless a route is open (`office-routes`) or the office has a public name.

Gates: G27/G82 (the screen's palette is the office's, no colour of its own), G21 (the open-path
routers match `auth_exclude`), G7 (no bare compose), and its own tests:
`python3 apps/mcp/tests/test_mcp.py` (unit, no network),
`python3 -I apps/mcp/tests/test_bridge.py` (the bridge, against a fake door on loopback) and
`python3 apps/mcp/tests/acceptance.py` (against the running app).
