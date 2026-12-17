# Operating `sites`

The office's websites. A **site** is a row in this app's own store (`/data/sites.db`); the **machine**
it runs on is an instance of `computer_ssh` in the credential plane, owned by `computers`; the
**stack** on that machine is a directory rendered from the site's record (`bina-site.v1`, see
`runtime.py`). Nothing here holds an SSH key, an address or a copy of the fleet.

Vocabulary:
- **managed** (`source: office`) — the office renders and deploys the stack;
  **adopted** (`source: adopted`) — the site predates the office, is monitored and scanned here, and
  its own deployment is left alone until someone runs „העבר לדפוס הקבוע”;
- a **finding** is one rule that failed, keyed by (site, check, code, url) — it disappears on its own
  when a later run stops reporting it;
- the **pattern**: `<root>/docker-compose.yml` + `nginx/default.conf` + `site.meta.json` + README +
  `site/` (content) + `logs/access.log` (the visits), one compose project, one container `site-<id>`;
- the **public path** (`public.py`) — the address the world sees: a **domain** (from the `domains`
  app) + a **path**, and a **mode**: `container` (the site's own stack serves it) or `office` (THIS
  app serves it, **no SSO**, container stopped, content cached in `/data/public/<id>`). Texts,
  images and logos always come from `digital-assets` (`site_kit` + `data-da` attributes).

## What you can do from here

```bash
curl -s http://sites:8979/api/overview     # the fleet: uptime, visits, open findings
curl -s http://sites:8979/api/sites/<id>   # + /findings /uptime?hours=24 /visits?days=7 /logs?lines=200
curl -s http://sites:8979/api/sites/<id>/stack              # the files a deploy WOULD write
curl -s -X POST http://sites:8979/api/sites/<id>/probe      # one uptime check now
curl -s -X POST http://sites:8979/api/sites/<id>/scan \
     -H 'content-type: application/json' -d '{"checks":["security","seo","beauty"]}'
curl -s -X POST http://sites:8979/api/sites/<id>/deploy     # render + rebuild + up
curl -s -X POST http://sites:8979/api/sites/<id>/start|stop|restart|collect
curl -s http://sites:8979/api/machines     # + /<mid>/edge — read-only, `computers`' nouns
```

The **public path** and the **asset slots** (also as ops `publishSite`, `slots`, `applySlots`):

```bash
curl -s http://sites:8979/api/public     # what the office serves · /api/domains for the picker
curl -s -X PATCH http://sites:8979/api/sites/<id> -H 'content-type: application/json' \
     -d '{"public":{"mode":"office","entries":[{"domain":"ex.co.il","path":"/"}]}}'   # CONVERGES
curl -s -X POST http://sites:8979/api/sites/<id>/sync|publish  # cache / edge, on demand
curl -s http://sites:8979/api/sites/<id>/slots                 # already a digital asset?
curl -s -X POST http://sites:8979/api/sites/<id>/slots/apply -d '{"bundle":{"slots":{…}}}'  # push
```

**«חיפוש ושיתוף»** (`presence.py`, `#/s/<id>/presence`, DGO-3589): `GET …/presence` (every page, its checks),
`GET …/presence/live?path=…`, `POST …/presence` with `path`+`fields`, `identity` or `connect`.

Canonical ops (`POST /listSites`, `/checkSite`, `/scan`, …) mirror these — `GET /ops` lists them.

## Traps

- **אתר חי לא משנים בלי הדגמה ואישור מפורש** (msg 3741, 2026-12-07): «החזית באתר זה קריטי… אתה בחיים לא משנה
  את זה בלי לשלוח הדגמה מלאה וקבלת אישור מפורש». קומיט ועמוד ירוק אינם אישור — הדגמה שהוא יכול לפתוח, ואז
  המילה שלו. כך גם לכותרת, להֵרו ולכל מילה שהמבקר קורא ראשונה.

- **«חיפוש ושיתוף» writes the live site** at once, so the rule above binds `POST …/presence`: a new ACTIVE slot
  version in «זהות» (never a publish), maybe the page on the machine too — `presence.py`'s header.

- **A site is not a machine.** Never SSH anywhere; an action on a machine belongs in `computers`
  (`POST /api/computers/<id>/exec`), which this app calls for you, reporting what came back.
- **`deploy` overwrites the files on the machine.** The rendered files are the contract; a hand edit
  there is gone at the next deploy. Change the RECORD, then deploy.
- **Deleting a site keeps its files** unless `purge_files=1&confirm=<id>` — the one irreversible
  thing in this app, deliberately awkward to send.
- **An adopted site's `start/stop` acts on the container really serving it** — its legacy name; never
  assume the pattern's `site-<id>` for an adopted site.
- **Beauty needs the renderer** (`sites-render`, Chromium): unhealthy, the beauty check reports „שירות הרינדור אינו
  זמין” — not a site finding.
- **The SEO check talks to other people's servers**: the whole sitemap, then each external link once,
  rate-limited and cached per host, never a private address (limits and codes: `checks/seo.py`).
- **The visits are the site's own log** (an adopted site's: since adoption). Unique visitors are distinct hashed
  keys (`store.visits_total`), not the hourly `uniques`; stays and bounce: `checks/sessions.py`.
- A machine needs a working **edge** (traefik); without one `default_edge(machine)` declares
  `provider: none` rather than render labels that route nothing.
- **`mode: office` stops the site's container.** Going back is `mode: container` plus a start;
  nothing on the machine is removed.
- **A public router carries no forward-auth** — that is the definition of a public path, and the one
  way this app could publish something private: check `entries` before saving. Two routers per entry
  (plain + TLS): a router with a `tls` block does not answer on the plain entrypoint.
- **`digital-assets` may be unreachable** (it can live in another office: `DIGITAL_ASSETS_HOST`). Pages are then
  served as they are and `/.assets/…` answers 503 — a napping asset service never takes a site down.
