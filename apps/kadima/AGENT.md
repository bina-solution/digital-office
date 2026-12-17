# קדימה · kadima

The office's forward-progress screen (DGO-3024, the owner's msg 3498). It answers three questions
and nothing else: **what is there**, **what is allowed**, **where it is going**.

## What it is

One container, one page, one state file (`data/kadima/state/state.json` in the DGO folder). No
database, no dependencies — this app must be the cheapest thing in the office to run, because its
whole job is to answer *before* the work starts.

Two views on the same page:

- **בקרה** — the machine's own numbers (cpu, memory, load), the intensity switch, what is allowed
  now, the daily quota per service, and the ledger of work units.
- **תכנון** — open items, hours to the target, minutes per cycle → the rate required, how many
  machines like this one, and when it lands.

## The figures and where they come from

| Figure | Where it comes from |
|---|---|
| cpu / memory / load / disk | `machine` app `GET /api/overview` (falls back to `/proc` when it is down) |
| pace (items/hour, 24h and 1h) | the ledger: `POST /api/ingest` per landed work unit |
| capacity, binding resource | `engine.machine_capacity` — measured floor, not a guess |
| machines for the target | `engine.plan` with the contention exponent (two machines are not two rates) |
| verdict | `engine.verdict` — one of `ahead` / `reachable` / `tight` / `behind` / `unknown` |

The cycle floor is `CYCLE_FLOOR_MIN = 15` minutes: commit → tests → gates → second reader →
deployed, measured on this office (msg 3467). Anything faster than that is skipping a step, not
going faster.

## Ops (over HTTP on `traefik-network`)

```bash
GET  http://kadima:9001/api/state      # every figure the page draws
POST http://kadima:9001/api/preset     # {"preset": "off|low|normal|full|max"}
POST http://kadima:9001/api/plan       # {"open_items": 2958, "hours_allowed": 36, "cycle_min": 16}
POST http://kadima:9001/api/limits     # {"items_per_hour": 6, "cpu_share": 0.9, "mem_gb": 3,
                                       #  "daily": [{"service": "...", "limit": 120, "unit": "...", "used": 0}]}
POST http://kadima:9001/api/ingest     # {"items": 1, "ref": "DGO-3024", "minutes": 16}
GET  http://kadima:9001/manifest       # the live contract
```

`/api/ingest` and `/api/reset` take `x-kadima-token: $KADIMA_INGEST_TOKEN` when that env is set;
on the office network with it empty, they are open to the office's own apps.

## What is NOT here yet (and is on the desk)

- **Enforcement.** A preset changes what the office *plans* and what the page says is allowed; it
  does not yet cap another app's cpus, pause an app, or pause a lane. That is the next step, and it
  has to apply limits to a container the way `machine` applies its cleanup — declared, one action
  at a time, with a door back.
- **Automatic ingestion.** Work units are reported to `/api/ingest`; nothing yet reads the desk
  (Plane) by itself. Until that lands, the pace is only as complete as what was reported.
- **More than one machine.** `engine.fleet_capacity` already takes a list and discounts contention,
  but the server feeds it this machine alone. A second office (dell, vps1) joins by adding a row.

## Traps

- The cycle floor is not a rate limit to tune — lowering it makes every figure on the page a lie.
- A preset below `normal` does not stop the office's agents; it only lowers the number the office
  treats as allowed. Do not promise the owner that «כבוי» stops work until enforcement lands.
- The state file is the app's memory: never edit it by hand while the server runs (it caches
  nothing, but two writers make the ledger and the preset disagree).
