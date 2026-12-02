# Operating `meet-zoom`

The Zoom provider of the generic `meet` app («פגישות»): an **external** provider app (it bridges a service
that runs elsewhere; context/dgo/provider-apps.md). Everything that is Zoom's lives here and nowhere else — the
API's client (`zoom.py`), what this office has seen of the account's recordings and one round of fetching
them (`sync.py`), the doors (`app.py`). «פגישות» holds no Zoom code: it finds this app by its name
(`meet-<service>` in the compiled registry) and takes what it offers.

What it does: every Zoom meeting the account's user HOSTED and recorded to Zoom's cloud is fetched once and
offered to «פגישות», whose recorder places it as a meeting of the office (`dgo meet import`'s tool) — and
from there it is transcribed, gets its MEET item and its page like any meeting. It only reads at Zoom.

## The four channels

```bash
./dgo meet-zoom status              # the key's state, the last round, how many wait for «פגישות»
./dgo meet-zoom meetings [days]     # Zoom's own list of the user's recorded meetings, read now
./dgo meet-zoom recordings          # what this office has seen of them, and where each stands
./dgo meet-zoom sync --dry-run      # what a round would fetch (nothing is fetched)
./dgo meet-zoom sync [--uuid <zoom uuid>] [--days N]   # one round now (the app runs one every 15 min)
./dgo meet-zoom flow                # seen / fetched / taken by «פגישות» / failed — the last 10, then live
```

- **ui** — the tile `/a/meet-zoom/`: the key's state, the recordings (`?rec=<id>` selects one), what happened.
- **cli** — the verbs above (hooks/ → cli.py, run inside the app's container).
- **api** — `meeting-provider.v1`: `GET /ops`, `/v1/health`, `/v1/meetings`, `/v1/recordings`, `/v1/flow`,
  `POST /v1/sync`; and for «פגישות» alone (`MEET_ZOOM_PEERS`, by address): `GET /v1/outbox`,
  `GET /v1/outbox/<id>/file/<name>`, `POST /v1/outbox/<id>/taken|refused`. Every answer is `{"ok", "state"}`.
- **flow** — `dgo:flow:meet-zoom`: `zoom.recording.seen|fetched|synced`, `zoom.sync.failed`. A topic and a
  time; never a key, never a file's address.

## How a recording travels

Zoom → (a round: `sync.poll`) → `data/meet-zoom/state/outbox/<id>/` → «פגישות»' recorder asks every five
minutes (`apps/meet/jibri/pull.py`, through meet-start's recorder door: the recorder is on meet's closed
network) → placed in one step → `taken` → our copy is removed. ONE file a meeting: the best video, else the
sound (Zoom's transcript and chat are not fetched). A recording's states: `seen` (Zoom is still processing it),
`ready` (fetched, waits for «פגישות»), `taken`, `failed` (a fetch failed; tried again later, six times in all;
`several-pieces` — Zoom keeps it in pieces, never taken in part). `ready` with a reason beside it: «פגישות»
could not take it yet and said why — it asks again by itself. Nothing is taken while the office's recorder is
recording (a download that a meeting interrupts stops). The disk is shared: at most two recordings wait for
«פגישות», and none is fetched unless 2 GB stay free (`disk-low`); the rest wait in Zoom's cloud.

## Zoom's own client in the office — «זום דסקטופ»

A second service of this app, `meet-zoom-desktop` (Dockerfile.desktop): Zoom's official Linux client (7.2.5.6661,
pinned by its sha256) on the same Selkies desktop base as bina-claude, streamed to the tile «זום דסקטופ». ON DEMAND
(routing `on_demand: {idle: 2h}`): opening the tile starts it, two idle hours stop it. Someone of the office signs in
ONCE, in the window; the sign-in lives in `data/meet-zoom/desktop` (/config), so a stop or a recreate keeps it. From it
the office joins, hosts and records meetings — and a meeting it HOSTS and records to Zoom's cloud then reaches
«פגישות» by the provider above. It needs 1 core and 1.5 GB while a meeting runs, and ~4 GB of disk for its image.

## How it reaches Zoom — the access ladder

The evidence for each rung is in `provider.json`. **1. official API** (in use) — a Server-to-Server OAuth
app of the Zoom account: a token for an hour, `GET /users/<user>/recordings` a month at a time, each file
read with the token in a header. **2. the web portal's own routes** — not built (its sign-in is hCaptcha's).
**3. desktop** — Zoom's own client, built and run on the HP (2026-11-25): its window streams, it opens again when
closed, its profile lands in /config. An idle window costs ~0.7 core here (Zoom draws in software): on demand.

## The key

One row in חיבורים ומפתחות, `meet-zoom-s2s`: Account ID, Client ID, Client Secret of the Server-to-Server
app (an admin of the Zoom account creates and ACTIVATES it, scope
`cloud_recording:read:list_user_recordings:admin`) and `ZOOM_USER`, the host's e-mail. The app leases the
row when a round begins and holds the values for that round only. Until it is filled every verb answers
`key-missing` and the tile says what to do; nothing else is typed anywhere.

## Traps

- **Only meetings the user hosted are in the account.** A meeting the other side hosted is recorded in THEIR
  account; no key of ours reads it.
- **A cloud recording needs a paid Zoom plan**, and takes Zoom a while to process: `seen` first.
- **Times.** Zoom gives UTC; «פגישות» stamps the meeting on the recorder's clock (`zoom-<yymmdd-hhmm>`).
- **Never read or print the leased values**, and never put them in `.env`: the row is the one place.
- A round is one at a time (`busy`); `MEET_ZOOM_POLL_SECONDS=0` turns the rounds off.
