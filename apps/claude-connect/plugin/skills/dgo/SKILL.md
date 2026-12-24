---
name: dgo
description: How to operate a digital office (DGO) through its command line — the `dgo` tool of the azaria-tools connector. Use whenever the person asks to do something in their DGO (their apps, work items, files, mail, n8n, the console), or says «הלשכה», «DGO», «תריץ בלשכה».
---

# Operating a DGO through `dgo`

A DGO is run by commands. The `dgo` tool runs ONE command as a list of words: `{"argv": ["apps", "list"]}` is
`./dgo apps list` in the DGO's checkout. There is no shell: `|`, `;`, `>` and `$(…)` are plain words.

## Find your way

1. `["help"]` — every built-in verb and every app's verbs, with one line each.
2. `["<app>", "help"]` — one app's verbs. An app's verbs are its `hooks/` files; most apps also answer
   `["<app>", "status"]` and `["<app>", "api", "GET", "/path"]` (a request inside the DGO's network).
3. `["apps", "list"]` — what is installed; `["apps", "up", "<id>"]` installs and starts one.

## Common work

- Work items: `["project-pln", "tasks", "show", "DGO-123"]`, `["project-pln", "tasks", "new", "DGO", "<name>",
  "--comment", "<text>"]`, `["project-pln", "tasks", "start", "DGO-123"]`.
- Machines: `["computers", "list"]`, `["computers", "exec", "local", "--", "uptime"]`.
- The office agent: `["azaria", "list"]`, `["azaria", "new", "-F", "<text>"]`.

## Rules

- `dgo` changes the DGO: send `"confirm": true` only when the person asked for this, in their words.
- One command per call, at most 600 seconds (`timeout`), output cut at 1 MB — ask for less (`--json`, a filter
  verb) rather than a dump.
- A non-zero `code` is the command's own answer: read `out`, it usually says what to do next.
- Never run `docker compose` through anything: the DGO's verbs (`apps`, `./scripts/dc` via an app's verb) are the
  way, and a bare compose is a silent no-op.
- Answer the person in the language they wrote in; the DGO's word in Hebrew is «לשכה».
