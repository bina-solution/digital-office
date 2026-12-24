# azaria-tools — one bridge, one list (DGO-3062)

The DGO's tools reach two clients through the one door (this `mcp` app):
- the office's own Claude app, in its chat and Code-tab sessions;
- Azaria's own harness.

The measure (azaria.md §6) is the same tool list in both.

## Why a stdio bridge

**Claude Desktop** takes in `claude_desktop_config.json` `mcpServers` only servers it STARTS with a command (read in
the app itself, app.asar).
- An entry with a URL is skipped, and any skipped entry raises a modal «Some MCP servers couldn't be loaded» at every
  launch.
- Code-tab sessions get those same servers, as `local:<name>`.

**Azaria's harness** (dsh-mcp-client) takes stdio too.

So both start `azaria_tools.py`, Python standard library only, under one server name. Both name its tools
`mcp__azaria-tools__<tool>`, and both lists are `mcp.py`'s.

## Which door

In this order (where.sh's rule for Plane):
1. `AZARIA_TOOLS_URL`, which must be http(s);
2. this office's own mcp, by its container's name `mcp-<DEPLOYMENT_NAME>` (never the bare `mcp`: a DNS search domain
   could answer it);
3. the herd's copy, `scripts/herd_home.py mcp`. On the Dell today that is `http://mcp.hp-laptop:9004`, through the
   link.

When a lookup fails:
- the failure is kept only 5 seconds;
- a 401 makes the next request look again.

## Another office's door gives no app changes

«Own» is exactly `mcp` or `mcp-<DEPLOYMENT_NAME>`. Anything else is another office's: a dotted name, loopback (a
tunnel looks like loopback), or another deployment's container.

On another office's door:
- the bridge leaves `app_enable`, `app_disable` and `app_install` out of `tools/list`;
- it refuses a call to one of them in one line, before the call leaves the machine.

So the Dell's list is 11 on both clients. The server says the same with the token's scope, `no-app-changes`
(`mcp.SCOPES`), where an unknown scope fails closed to reads only.

## The token

- Read from `AZARIA_TOOLS_TOKEN_FILE` at every request, so a new one needs no restart.
  - In the Claude app the file is `~/.config/dgo/azaria-tools.token`, on its `/config` volume.
  - In Azaria it is `/data/dsh/azaria-tools.token`.
- It goes to the door only: no proxy from the environment, and no redirect followed.
- Never printed.

**On an office without mcp**, the token travels like this:
1. it is minted where mcp runs, into the vault row `mcp-token-<office>`, never printed:
   `./dgo mcp token "<office>" --no-app-changes --ttl 0 --row mcp-token-<office>`;
2. it is served (`DGO_SERVE_SECRETS=<office>=row:…`) and taken (`DGO_TAKE_SECRETS=<giver>=row:…`);
3. `./dgo mcp take-token [--in azaria]` reads it through the office's one reader of a taken row,
   `scripts/env-secrets.py --take KEY --from OFFICE --to -`, and writes it with `--store-token`: mode 600, owned like
   its place.

`take-token` never mints, and never asks the office that runs mcp.

## The Claude app's entry

`python3 -I azaria_tools.py --desktop-config ~/.config/Claude/claude_desktop_config.json` adds or replaces only
`mcpServers.azaria-tools`.
- It keeps every other key, the file's mode and owner, and a symlink.
- It is idempotent.
- Run it with the app QUIT: the app rewrites the file itself, and reads its servers at launch.

## Failures

- A door that forgot its session (a restart) is initialized again, once.
- Every request is answered: a refused token, a missing file, a dead door, a redirect, a body that is not an
  object, or a failure inside the bridge each get one sentence.
- The bridge never hangs and never dies of one message.

## Another Claude account: the plugin `dgo`, in `apps/claude-connect/plugin/`

The plugin lives with «דלת לקלוד» (DGO-4062), listed in the repo's root marketplace (`dgo@digital-office`).
- Its `.mcp.json` declares `azaria-tools` as an `http` server at `${user_config.office_url}`, with no secret. The
  person signs in through mcp's OAuth, which sends them to their office's sign-in.
- Check it with `claude plugin validate apps/claude-connect/plugin` and `claude plugin validate .`.
- On claude.ai and in Cowork a plugin's server needs a FIXED public URL. There the person adds the screen's address
  as a custom connector instead, and the screen shows it as a QR when the office has a public name.
- Publishing to Claude's directory (a public package, a paid account, a privacy policy URL) is the owner's decision.

Tests: `python3 -I apps/mcp/tests/test_bridge.py`, which runs against a fake door on loopback.
