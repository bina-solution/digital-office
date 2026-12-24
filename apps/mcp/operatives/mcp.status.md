---
id: mcp.status
title: The DGO's MCP door — where an AI app connects, who holds a token, and how many calls were recorded
title_he: מצב ה-MCP של הלשכה
when:
  - מה מצב ה-MCP
  - מי מחובר ל-MCP
  - כמה טוקנים יש ל-MCP
  - איפה מתחברים ל-MCP
  - mcp status
  - who is connected to mcp
inputs: {}
reaches_people: false
link: false
check: 'the address to connect at, whether writes are on, the counts of clients, tokens and recorded calls, then one line per token: its name, where it is used from, its calls and last use'
---
1. `./dgo mcp status` — read only.
2. The first line names this DGO and says `writes: on` or `off`: off means a connected AI app can read and cannot act.
3. `connect at:` is the address an AI app is given. Say it as written.
4. `clients`, `tokens` and `calls recorded` are counts, as they are. Then one line per token: its name, the machine it is used from, its calls, its last use, its limits (`no-app-changes`) and until when it holds.
5. A token's value is never printed here and never asked for. Asked to make or revoke one, say that this only read and nothing was changed.
