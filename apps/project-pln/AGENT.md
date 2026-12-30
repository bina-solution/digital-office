# Operating `project-pln`

The office's task and project manager: **Plane Community Edition**, self-hosted; operate it as a
system. Vocabulary: a **workspace** holds **projects**; a project holds **work items** (Plane's word
for issues) grouped by **states**, **labels**, **cycles**, **modules**. One container serves the
**SPA**, the **API** and **MinIO** attachments.

## Bringing it up — no wizard, by design

Plane ships no bootstrap: a fresh instance refuses **every** sign-in until a human fills in
`/god-mode/`, then creates a workspace and a project
by hand. Here that is declared:

- `bootstrap.yaml` — the starting state (workspace, project, states, labels, first work items);
  `bootstrap.py` applies it through Plane's own ORM, idempotently, writing the rows Plane's own
  sign-up view does.
- `hooks/onboard` — the driver (`dgo run` calls it; `./dgo project-pln onboard` alone): waits for the
  database, seeds the owner, never prints a secret. `hooks/verify` asserts the API answers, the state
  is in the database, and **the owner can sign in** (`./dgo project-pln verify`; `dgo baseline` P6).

The login is `PLANE_OWNER_EMAIL` / `PLANE_OWNER_PASSWORD` in `.env`, **and the declared value wins** —
`onboard` sets it on the owner's account and stores it in the vault as the credential
`project-pln-owner`, beside the office's own key `project-pln-api-key`. Read either at
**חיבורים ומפתחות → Plane** (audit-logged); the applier reads those rows back, so an edit there is
what the next bring-up applies. Hand over with
`PLANE_OWNER_EMAIL=<his address> PLANE_OWNER_TAKE_OVER=1 ./dgo project-pln onboard`.

## What you can do from here

A project as a book, the reader's own rights in Plane (`book.py`): `/timeline/book?p=DGO`, also in Sky City; `?p=me`: open on their name.
Work items: `./dgo project-pln tasks` — `list`, `show DGO-12`, `start|done|comment DGO-12 [--comment @<file>]`,
`attach`, `new DGO "name"`, `rm DGO-12 --comment "why"` (cancels); its header has every form. `report` files a
bug as an item. `restore` is the archiver's, never by hand. `./scripts/dc exec` takes the SERVICE.

## Traps

- **A green container is no usable instance.** `is_setup_done` false → every sign-in answers
  `302 … INSTANCE_NOT_CONFIGURED`; true but empty → a login into a workspace with no project. `verify`
  tells them apart, `onboard` fixes both, the only writer of that flag.
- **The API can die while the container stays "healthy".** A gunicorn master whose only worker dies
  binds nothing, and Caddy waits its timeout on each request. `GUNICORN_WORKERS=2`; the healthcheck asks the API, not Caddy.
- **The office's sign-in IS Plane's sign-in** (DGO-371): `office_identity.py` asks the office's
  identity service who the browser is — its OWN cookie, never `X-authentik-*` on the request (any
  container can write it) — and signs that person in by the `sso:` map of `bootstrap.yaml` →
  `/app/data/office-identity.json` (`onboard` writes; no file, or a provider down, = Plane's own
  form, never an error). Over a **link** there is no cookie to ask about: the door signs instead
  (`x-dgo-identity` — an HMAC of the office, the mapped user and the moment, keyed by the pair's
  `dgo_link*` vault secret, good for 300 s), the same map signs that person in, and a **verified**
  door request is exempt from CSRF — so a linked console opens Plane with no form and that office's
  agent reads and writes work items with no token (DGO-545). `verify` asserts both halves.
- **It is FRAMED on a host of its own, behind the office SSO** (`external: true`): the shell frames
  `plane.<the console's host>` — one site with the console on `.localhost` — because the bundle is
  a ROOT build (`/assets/*`) that no rewriting proxy can carry. A frame cannot show
  that host's sign-in, so the shell signs it in via `/.dgo/enter`.
  `/a/plane/*` (the `passthrough` rule) reaches the API with the prefix stripped, not the SPA.
  `module.url` is the INTERNAL base (`http://project-pln:80`), never handed to a browser.
- **Self-registration is OFF** (`ENABLE_SIGNUP=0`).
- **Four containers, not five: the Celery broker is REDIS.** RabbitMQ is gone;
  `patches/redis-broker.py` adds the line upstream lacks (`CELERY_BROKER_URL = REDIS_URL`).
  Also off: `space`/`live` (`/spaces/*`, `/live/*` 502). `beat` is no process: the one worker
  sends its jobs (`patches/worker-scheduler.py`).
- **An instance that ALREADY has an administrator is left alone**, exit 0; one that MOVED here is adopted (README).
- **`InstanceAdmin` soft-deletes, but its unique key `(instance, user)` carries no `deleted_at`**: a
  plain re-create dies on a duplicate key; `bootstrap.py` revives the row. A deleted admin *user*
  (`SET_NULL`) leaves a row pointing at nobody.
- **The SPA reads `/api/users/me/{profile,settings}/`**; the sidebar list is
  `/api/users/me/workspaces/`. **Language is a SERVER-side per-user field** (`Profile.language`,
  default patched to `he`), written into `localStorage.userLanguage` each load.
- **A 404 from the edge right after a rebuild means "not healthy yet"**: the migrator gates the API;
  traefik routes nothing before `healthy`.
- **Never point `plane-db` at the platform's Postgres** (`max_connections=1000`) — an outage risk.
- **Hebrew is a build, not a setting**: `plane-he` (locale + RTL) via `PLANE_HE_WEB_URL` +
  `PLANE_HE_WEB_SHA256`; both empty means upstream's English bundle. What upstream HARDCODES is translated by `patches/hebrew-strings.py` + `.tsv` (a stale entry FAILS the build), drawn English by `hebrew-screen.*`, the seeded states by `patches/hebrew-states.py`, and
  `patches/bundle-version.py` renames the patched bundle to `assets-<hash of its bytes>` so no browser
  keeps the English copy.
- **Telemetry is off by enforcement, not default**: `patches/no-phone-home.py` gates both call
  sites on `PLANE_TELEMETRY=1`.
- **The cloud import is two tokens and plan-first** (`import-cloud`, dry run then `--apply`).
