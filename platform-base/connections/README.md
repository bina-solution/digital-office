# connections — the credential plane

The single place for **every** secret/connection in digital-office. One declarative catalog
describes each; the service resolves values in a fixed order and verifies them with live probes:

```
vault store  →  .env seed (friction-free first boot)  →  install-wizard prompt (ask only the gaps)
```

Runs as a normal BFF on `traefik-network`, behind Authentik SSO, at `connections.localhost` /
`${CONNECTIONS_BASE_URL}`. Verified live against the running stack: **50 connections**, resolve chain
+ real health probes (HTTP/TCP/redis), with the only two install-blockers being the genuine human
steps — Google OAuth consent and the WhatsApp QR scan.

## Declarative layers (git = source of truth)
- `providers/*.yaml` — the **catalog**: one entry per connection, with `kind`
  (`text-secret | password | app-password | oauth-client | oauth-grant | sa-key | qr-session |
  totp | derived | cert | config`), the `env` key that seeds it, its `consumers`, a live `probe`, the
  `wizard` behaviour, and a `now:` field documenting **exactly how it is implemented today**.
- `manifests/*.yaml` — what each **service requires** (generalizes n8n's `credential_overrides`);
  the union drives the install wizard + fail-fast boot + dependency graph.

Adding a connection to any service in the world = adding one catalog entry. No code.

## Interfaces
| | |
|---|---|
| **UI** | `GET /` — grouped dashboard (status pill · source badge · consumers · "how it works now") |
| **API** | `GET /api/connections`, `POST /api/resolve/<id>`, `POST /api/set/<id>`, `GET /api/totp/<id>?service=<svc>` (mints `{code, next, expires_in}` of a `totp` row), `GET /api/manifest`, `GET /healthz` |
| **Broker** | `POST /api/broker/lease`, `POST /api/broker/token` → `GET /api/broker/redeem/<t>`, `GET /api/broker/whoami`, `GET /api/broker/audit`, `GET /api/broker/policy` |
| **CLI** | `python cli.py list [--group G] [--blockers] · get <id> · set <id> <val> · health · manifest` |

## The broker — apps stop holding standing secrets

Before this, six apps held standing plaintext credentials as env vars (`indox` alone carried
google-workspace-grant, gemini-key, gmail-app-password, supabase-service-key, redis-password,
n8n-encryption-key) and this service handed `GET /api/export-all?format=env` — **every secret in the
estate** — to anyone who could open a socket to it. One compromised app was every credential it
held, permanently and silently; one SSRF was the whole estate.

Flatpak portals, macOS Powerbox and Vault+SPIFFE converged on the same answer, and it is the one
implemented here:

| Property | How |
|---|---|
| **Broker out of process** | The caller is named from OUTSIDE the request — `identity.py` maps the connection's source address to a container over the Docker Engine API, then to its `com.docker.compose.service` label. Nothing the caller *says* decides who it is. |
| **Narrow capability, not the standing secret** | A caller receives only the connections its own `app.json` `connections[]` declares. Undeclared ids are refused **by name**, never silently dropped. `POST /api/broker/token` mints a single-use capability that expires in 90s. |
| **Every grant logged** | Append-only, fsync'd JSONL beside the vault (`data/grants.jsonl`), readable at `GET /api/broker/audit`. The `flatpak permissions` equivalent: who was granted what, when, allowed or refused. |
| **Revocable** | `POST /api/broker/revoke` (loopback) drops every live token; restarting the broker revokes them all. |

### Identity — two factors, and what they do *not* prove
1. **Network position** — the source IP, mapped to a running container via the docker socket.
2. **Proof of container** — the caller reads its own 64-hex container id from `/proc/self/mountinfo`
   and sends it as `X-Conn-Container`. The broker refuses unless that container actually holds the
   source address. A container cannot learn *another* container's id without a docker socket of its
   own, so this is a 256-bit value the attacker must also possess.

> ⚠ **A source IP on a shared docker bridge is not unforgeable.** Containers keep `NET_RAW`, so a
> hostile neighbour can ARP-poison and complete a handshake from a spoofed address. That is exactly
> why factor 2 exists and why an ip-only identification is reported as `method: "ip"` rather than as
> proof. Unforgeable workload identity needs mTLS with per-workload certs (SPIFFE); this is the
> strongest thing available here without a PKI, and calling it more than that would be the dangerous
> part.

> ⚠ **The docker socket in this container is host root.** `identity.py` issues `GET` only and never
> `POST`, but `:ro` on a socket restricts the *file*, not the API — the restraint is our code, not
> the kernel. Point `DOCKER_SOCK` at a read-only socket proxy where one exists.

> ⚠ **The container table is cached for `CONN_IDENTITY_CACHE_TTL` (default 2s).** A cached row may
> already be wrong in one direction that matters: a container dies, docker later hands its address to
> a different service, and until the TTL expires an *ip-only* lookup would name the dead container's
> service. Presenting a container id closes this (the id is re-checked against the live address set);
> two seconds is short enough that the attacker must win a recycling race it does not control.

### What this does **not** cover yet
- `GET /api/instances/<id>/secret` — the per-account OAuth grants — is identified and **logged**, but
  not policy-gated: instances carry no manifest declaration to check against, and `drive` reads them
  on every op. Gating them needs a per-protocol claim in `app.json` first.
- Five apps (`indox`, `apitools`, `mail`, `my-docs`, `chat`) still hold standing
  plaintext env. Each needs its own `broker` block; `drive` is the worked example.
- `CONN_BROKER_MODE` defaults to `warn`, so a caller the broker cannot identify **at all** is still
  served. That is the phase-1 setting, not the destination.

### Modes — `CONN_BROKER_MODE`
Every consumer boots by calling this service, so the rollout is staged (security-plan-2026, Domain 3):

| Mode | An **unidentified** caller | An **identified** caller |
|---|---|---|
| `warn` *(default)* | served, and logged with `unidentified: true` | full policy |
| `enforce` | **refused** | full policy |
| `off` | served | policy skipped (escape hatch, still logged) |

"Full policy" is enforced in `warn` too — an identified app can never obtain another app's secrets,
or one its manifest does not declare. A warn mode that let `indox` ask for `drive`'s secrets would be
theatre. Flip to `enforce` when `GET /api/broker/audit` shows no `unidentified` grants.

`GET /api/export-all` is not policy-checked, it is **closed**: loopback only, in every mode but
`off`. It is the final step of the documented kill chain and nothing calls it over the network.

### Migrating an app (one block in its own `app.json`)
```json
"broker": {
  "service": "drive",
  "blank_env": ["SUPABASE_DB_PASSWORD", "SUPABASE_SERVICE_KEY"],
  "entrypoint": ["sh","/inject.sh","sh","-c","exec gunicorn -w 2 -b 0.0.0.0:8975 app:app"]
}
```
`reconcile.py render` compiles every such block into `.generated/connections.override.yml` and adds
it to the canonical `-f` list. An app **without** the block keeps reading `.env` exactly as before —
the migration is per-app, reversible, and costs un-migrated apps nothing.

## Secret-zero & safety
- Vault is encrypted at rest (Fernet); exactly **one** root key (`CONNECTIONS_ROOT_KEY`) unlocks it.
- The API/UI/CLI return only **masked** values + a source badge — never raw secrets.
- `derived` connections (Supabase anon/service keys, GlitchTip DSNs) are recomputed, never asked.
- `totp` connections — the shared secret behind a one-time code («אימות דו-שלבי → אפליקציית אימות») —
  live in the vault and **nowhere else**: never in `.env`, never in a consumer's environment (export
  and lease skip the kind), never in the browser profile. The plane mints the code itself:
  `GET /api/totp/<id>?service=<svc>` → `{code, next, expires_in}`, gated like a lease (identity + the
  caller's own `connections[]`) and grant-logged; the code is never logged. Validated on write
  (`totp.py`, pure-stdlib RFC 6238; `totp_test.py` holds the RFC vectors) and stored as one canonical
  `otpauth://` URI. **Written once, never read back by a human**: `reveal` refuses the kind over the
  network and the screen offers no reveal button (only the operator inside the container, who holds
  the root key anyway, can still see it); to move the secret, re-enrol at the provider. The mint
  refuses an unidentified caller in every mode — `warn` never applies to it. Backup = the vault's
  store, `data/connections/vault` in the DGO folder (the volume `connections_vault` until its move on that office, DGO-2019),
  already in the backup set (`data-management/`) — there is nothing else to copy.

### What protects it, in one sentence (DGO-1640)

The vault is **AES-128-CBC + HMAC** (Fernet) under **one root key in `.env`**; a copy of the vault
file without that key is useless, and a copy WITH it — `.env` — opens everything, which is why `.env`
is the file to guard. `./dgo connections vault-check` prints that as facts (size, mode, that the file
is a Fernet token, whether the key is the public development one, whether an old key is still
accepted) and names a public key as a finding instead of a boolean. Two things are **not** protected
and are said so where they are used: Chromium's mirrored password store in the browser's container
(its key is derived and public), and the page after a fill (a filled field holds the value).

### A LOGIN card — address, user name, password, «להציע בדפדפן» (DGO-1640)

`POST /api/logins {address, username, password, autofill}` makes one card: the password is the row's
only secret, the **address and the user name are clear** (the screen and the browser bridge must read
them without a reveal), the id is derived from the address (the same site twice updates one row; another
site under the same id is refused, never overwritten), and `autofill` is the card's own choice, recorded:
`PUT /api/cred/<id>/prefs {"autofill": false}` flips it later; both are `_audit`-logged. **Not yet honoured:**
the browser bridge (`apps/browser42/logins.py`) does not read `prefs` until autofill-003 lands, so today a card
with an address is mirrored into Chromium's store whatever the box says — a slot (below) is not, because its
password is revealed only to the task runner. The screen has its own button for it («סיסמה חדשה») — a login and a
secret are different acts.

### A SLOT — an outside service's place, declared EMPTY by an agent (v04b-302, DGO-2413)

The owner's rule (DGO-2367): an outside service is used through its slot in «סודות», and the agent gives the
person the slot's link instead of asking for a password. `POST /api/slots {protocol, origin, label?, login_url?}`
(`./dgo connections slot new web_login --origin https://… --label "…"`) makes the row with **no value** and
answers `{id, state: "waiting", link}`; the same address twice is the same slot, and a declaration that carries a
value is refused. `GET /api/slots?origin=|service=|id=` (`slot find`) says whether it is filled and names its
fields, never a value or a mask. The person fills it in the screen; `slot.filled {id, protocol}` goes out on
`dgo:flow:connections`. What a slot can be is one registry, `protocols.yaml` (`web_login` today). A `web_login`
slot is the same row a card or the bridge's harvest makes for that site (`browser-login-<host>`, the host in its
IDNA form); declaring one where such a row exists MAKES that row the slot, its values kept, and says so (`made_from`,
`note`, `upgraded` on the flow). From birth its password is revealed only to `browser42-task-runner` (its user name is
clear, as the office's Google row's is), the bridge never copies it into Chromium's store (a copy put there BEFORE it
became a slot stays until removed), its address is fixed, and `/api/add` never re-makes it. `DELETE /api/set/<id>`
EMPTIES a slot (`emptied: true`) and keeps its rules; removing one for good is the operator's, inside the container.
Every reveal is written in the grant log with its caller: `warn` for a row that names no reader (v04b-307's first
stage; nothing new is refused until the owner's word).

### A PICKUP — a secret asked in one call, pasted from anywhere (DGO-2757, msg 2609)

The owner, 2026-11-30: «whenever you need a new token … it will be few clicks away from link with a ready secret, I
just paste and save and you can continue». A `secret` slot (`protocols.yaml`) is ONE typed value with no address — an
API key, a token, a code — and declaring one mints its PICKUP: a link a person opens on any device, pastes into and
saves. Nothing comes back: no value, no mask, no other row.

| Channel | How |
|---|---|
| **API** | `POST /api/slots {protocol: "secret", id: "deepseek-key"}` (a row that exists: it stays as it is) or `{protocol: "secret", label: "…", id?, for?}` (a new secret: an EMPTY slot revealed only to the apps that declare `slot:secret`, or to the one `for` names) → `{id, state, …, pickup: {link, path, expires_at}}`. `ttl` (seconds, 300 s – 7 days, default 24 h) |
| **CLI** | `./dgo connections slot new secret --id deepseek-key` · `slot new secret --label "…" [--for <service>]` — prints the pickup link |
| **UI** | an open row's «קישור להדבקה» button (one value rows: a key, a password, a TOTP secret) — shows and copies the link |
| **Flow** | `slot.pickup` when a link is made, `slot.filled` (`pickup: true`) when it is saved — ids only, on `dgo:flow:connections` |

- **The link.** The office's console serves the page on a narrow door of its own (console `app.py` `/pickup/<token>`:
  not an admins' door, the token is its whole credential); the vault behind it (`/pickup/<token>`, GET the page, POST
  `{value}`) does the rest. An office whose console is `.localhost` (the HP) links the hub's console through its own
  console tile: `https://<hub_console>/go/console-home.<office>/pickup/<token>` (`CONSOLE_PUBLIC_URL`, `DGO_OFFICE_ID`).
  The value crosses the link once and is written once, into THIS office's vault — nothing is copied between offices.
- **The token.** 256 random bits, bound to one row, good once, until it expires; asking again retires the earlier one.
  Only its SHA-256 is kept (`__pickups__`). A malformed, unknown, spent or expired token is the same 410.
- **The save** is the row's own write: the primary value at `<cid>`, `edit` in the log (`via: pickup`), and a value
  pasted here is this office's own (a row copy's mark goes). A TOTP secret is validated and stored as `/api/set` does.
- **Blind injection.** The consumer reads the row as before: deepseek-key reaches the harness through its pointer
  `vault:deepseek-key` (bina-ds vault-key plugin, a broker lease per request), and a new secret reaches only its
  declared reader by a lease that names it — no agent reads the value on the way.

## Run it (against the live stack)
```bash
docker compose --env-file .env -f development/connections/docker-compose.yml up -d --build connections
# UI:  http://connections.localhost      API: /api/connections      CLI: docker exec connections-ci python cli.py list
```

## The injector — make a consumer run off connections (proven)

`inject.sh` is an entrypoint shim: at boot it pulls a service's required secrets from
`/api/export/<service>`, exports them, then execs the real command — so the service reads its
secrets from connections, not raw `.env`. Adopt it per service with a compose override:

```yaml
# <service>/inject.override.yml
services:
  any-concurrency:
    volumes: [ "../../development/connections/inject.sh:/inject.sh:ro" ]
    environment: [ "CONN_URL=http://connections:8990", "CONN_SERVICE=any-concurrency" ]
    entrypoint: ["sh","/inject.sh","sh","-c",
      "export PG_PASSWORD=\"$POSTGRES_PASSWORD\"; export REDIS_URL=\"redis://:$REDIS_PASSWORD@redis:6379/0\"; exec uvicorn app:app --host 0.0.0.0 --port 8080"]
```

**Verified:** `any-concurrency` run with **zero secrets in its env** connected to Postgres
(`n8n: true`) and Redis (`available: true`) using `POSTGRES_PASSWORD` + `REDIS_PASSWORD` sourced
entirely from connections. The per-service `export …=$CANONICAL` line maps connections' canonical
names to whatever env vars the app expects.

## Backends it will delegate to (production hardening)
- text/password/rotation → **Infisical** (swap the local Fernet file)
- `oauth-grant` → a **Nango-shaped broker** (own the Google client; run consent; store+refresh tokens)
- `qr-session` → the **Baileys** pairing module (render the QR here; mirror `auth_info` into the vault)
