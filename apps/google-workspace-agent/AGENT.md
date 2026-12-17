# Operating «סוכן Google Workspace» (the `google-workspace-agent` app)

MCP servers that let the office's AI agents in n8n work with Google Drive, Sheets and Gmail, plus an integration
health probe. **Automation only: this app owns no container** (`kind: blueprint`, `compose: null`). It needs the
`workflow` and `secrets` capabilities (n8n and the connections vault), so it runs wherever n8n runs.

## What it ships
- `blueprint/n8n/` — four workflows, as `*.workflow.ts` code (the code is the source; live n8n is a rendering of it —
  `dgo n8n pull|push`, context/dgo/n8n-development.md):
  - `gDriveMcpAgent01` — Google Drive, as an MCP server;
  - `gSheetMcpAgent01` — Google Sheets, as an MCP server;
  - `gmailMcpAgent01` — Gmail, as an MCP server;
  - `gwaHealthCheck01` — a health probe of the Google integration, on a schedule or a webhook: it calls OTHER apps'
    workflows (`gmailApiImap01`, `driveApi01` of apps/drive) and one Sheets read, and creates and deletes a test file.
    It does not call this app's three MCP workflows.
- `hooks/uninstall` — removes this app's workflows from n8n (`apps/n8n/hooks/unpush --app google-workspace-agent`);
  the app keeps no volumes (`on_uninstall: purge`).
- `tests/test_agent_ai_gate.py` — the AI gate below.

## The one rule it keeps: no file leaves for OpenAI unless the office said so (DGO-1814)
The Drive agent has an image tool and an audio tool that send a file to OpenAI. They run only with this app's own key,
the connection `google-workspace-agent-openai` (`GOOGLE_WORKSPACE_AGENT_OPENAI_API_KEY` in .env, optional), seeded into
n8n's credential `gwaAgentOpenAi01`. Before its two OpenAI nodes, `gDriveMcpAgent01` asks
`GET /api/is-set/google-workspace-agent-openai`; unset, and no image or recording leaves the office. The office's own
`OPENAI_API_KEY` is **not** a yes for this agent. Two places answer «set»: the .env line, AND a value for this key in
the connections vault (`/api/is-set`, platform-base/connections/app.py) — but only the .env line reaches n8n's
credential. So «off» means both empty (the .env line, then connections recreated, and no vault value); a vault value
alone opens the gate while n8n's credential is empty.

## Before changing it
- A workflow change is a change to its `.workflow.ts`, then `dgo n8n push`; never an edit in the n8n editor alone.
- The AI gate is the point of `test_agent_ai_gate.py`: keep it green, and keep the «is it set» question before every
  node that sends a file out.
