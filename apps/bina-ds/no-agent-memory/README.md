# no-agent-memory

Mounted read-only at `/office-memory` in bina-ds when the office names no Claude memory folder
(`BINA_DS_AGENT_MEMORY` unset in `.env`; `hooks/prepare` writes it when it finds one). There is no
`MEMORY.md` here on purpose, so the office-memory row of Azaria's preset has nothing to load and
Azaria starts with AGENTS.md alone (DGO-3117).
