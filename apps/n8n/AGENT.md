# Operating «אוטומציות» (the `n8n` app)

The office's automation engine. A new office runs it at its smallest: `n8n` alone (editor, API, webhooks
and executions in one process) with its runner, its database on the office's sql (`supabase-db`, which
answers the name `n8n-postgres`). More is a PART (app.json `parts`), switched on when there is load:
`dgo apps enable n8n-queue` + `dgo run` (queue mode: a worker and a webhook receiver of their own), then
`n8n-worker-2`; `dgo apps disable` takes them back. An office that ran a part keeps it until it is
switched off, and n8n's own Postgres runs while `data/n8n/db` holds a database. `PG_CONTAINER` (scripts/lib.sh) is where the database is; ask it with
`psql -h 127.0.0.1`. Every app's workflows
run here. This app owns only the central ones in `blueprint/n8n/`. Each other app ships its own under
its `blueprints.n8n` folder, as `*.workflow.ts` code. **The code is the source; live n8n is a
rendering of it.**

## From the server's shell

```bash
./dgo n8n status [--brief]                   # the instance: workflows, activity, health
./dgo n8n pull <app> <wfId> [wfId …]         # live → just those .workflow.ts files (do this FIRST)
./dgo n8n push <app> <wfId> [wfId …]         # code → live: compile, update, re-activate, read back
./dgo n8n push <app> <wfId> --dry-run        # what a push would change
./dgo n8n plan|test <app> <wfId> [--prod]    # how to test it / trigger it for real, with a verdict
./dgo n8n exec list|get …                    # executions, for diagnosis
./dgo n8n code validate|info|search …        # the authoring toolchain
./dgo n8n execute -n node.json input.json [--ex-link]   # one node against items, in a throwaway workflow
./dgo n8n tags                               # every workflow's `app:<id>` owner tag
```

`push all` and `pull all` act on the whole instance, and `push all` also restarts n8n, the workers
and the runners. Both are the owner's to ask for. Deep reference: `context/dgo/n8n-development.md`.

## From inside the office network

The API is `http://n8n:5678/api/v1/…`. Use the `dgo n8n` verbs, which read its key themselves. The
key is a full-access key to an instance whose host is on the edge, so never print it or pass it on.
`/webhook/`, `/webhook-waiting/` and `/form/` are answered at `n8n-webhook` (n8n itself where the queue
is off) and are public through
the edge with no SSO, so a webhook workflow guards itself.

## Rules

- **Pull exactly what you will edit (`pull <app> <wfId>`), edit the code, push exactly that.** A bare
  `pull <app>` rewrites every file of the app from live, drops their comments, and DELETES every
  local `.workflow.ts` whose id is not live, which loses an unpushed new workflow.
- **A CONFLICT on push means someone changed it live.** Find out what changed before anything else.
  A pull round-trips through n8n and drops the `.workflow.ts` comments, which once cost 151 lines of
  source notes. `--force` overwrites the live change.
- **`test` really triggers the workflow**, with real side effects. Run `plan` first.
- Give the owner the link of every execution you ran.
  - For a test it is `/workflow/<id>/executions/<execution id>` on the n8n host.
  - `execute` keeps its throwaway workflow and prints the link only with `--ex-link`. Without it,
    both are deleted.
- **Never without the owner's words:**
  - `dgo n8n <app> unpush` deletes ALL of that app's workflows from n8n's database, with no prompt
    and no dry run, then restarts n8n. `base unpush --retired` deletes the retired list, and restarts
    n8n only when one of them was active.
  - `clean-recreate` truncates the instance. dgo reads a global `--force` as its `--yes`.
  - `load-dump` drops the database.
  - `automations reset --force` clears the client's sheet rows, trashes Drive folder files, strips
    Gmail labels and clears Redis. Without `--force` it is a preview.

## Traps

- `pull <app>` (that app, through the API) is not `<app> pull` (a whole-instance export).
- A NEW workflow's schedule trigger registers only after the main process restarts.
- `apps/n8n/retired-workflows.txt` is read by `hooks/pull`, which serves `pull all` and `<app> pull`,
  so a retired workflow never comes back that way. `push <app>` does not read it, and gate G38 fails
  when a retired id has a blueprint file.
- There is no `hooks/test`: `dgo test n8n` fails. Test a workflow with `dgo n8n test`.
- **The editor is behind the office's sign-in AND n8n's own** (DGO-1594). `routing.auth: "sso"` in
  app.json puts the same forwardAuth in front of `n8n.<office host>` and the host the console frames
  it at, on every office — it said `auth: none` with hand-written routers that carried no middleware,
  and the editor, its own `/signin` and `/rest/settings` answered the whole internet (measured from
  outside 2026-11-09; two scanners loaded it within two minutes of an edge restart). n8n's own account
  is the second lock. What stays public, by declaration: `/webhook/`, `/webhook-waiting/` and `/form/`
  — the `n8n-hooks` routers on `n8n-webhook`, priority 150 — because a webhook's caller is another
  machine with no session, and `/rest/push` keeps its own path-scoped chain (`sub_routes`) so the
  editor's live updates still pass n8n's own Origin check. A person's path is the console tile: it
  takes them through the sign-in once (`/.dgo/enter`) and then frames the editor.
- The routers are COMPILED from `routing` in app.json; the app's own compose keeps only the
  middlewares (`n8n-embed`, `n8n-push-origin`, `n8n-frame-origin`) and the hooks routers. Do not
  hand-write a router back into `apps/n8n/docker-compose.yml`: that is how a gate silently disappeared.

Gates: G38 (no dangling or retired workflow reference), G42, G61 (published drift), G63, G86, G96 (a
host that shows a person a screen is not open). Every
blueprint gate in `scripts/refactor/run-gates.py`'s n8n set reads every app's `*.workflow.ts`.
