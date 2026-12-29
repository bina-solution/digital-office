# Operating «טכנוגלוב» (the `techglob` app, DGO-2820)

BINA Solutions' Hebrew technology news site. The owner's words (group msg 3035): at least 10 articles a day with
references, found by Google as a news site. The desk runs on the HP beside newsflow; the site is served by vps1's
`sites` app like the office's other public sites, at `https://techglob.co.il` (www answers 301 to it; the old
`techglob.staging.digital-office.co.il` still serves the same site — see Traps). The domain's zone is the office's
own: `dns/`, served from vps1 (below).

## From the server's shell

```bash
./dgo techglob status            # articles, today's count, next runs, the last runs: wrote / skipped / delivered
./dgo techglob run [N] [--dry]   # one run now, and wait for it (--dry: pick and read sources only, write nothing)
./dgo techglob publish           # render the stored articles and deliver them (push + sync), writing nothing new
./dgo techglob dns check         # each name server asked directly (authoritative, the zone's serial) + dns.google
./dgo techglob dns deploy        # dns/ to /opt/dgo-dns on vps1, ufw admits 53 on 93.184.216.2, the stack up
```

From inside the office network: `http://techglob:8973` — `/api/status`, `POST /api/run`, `POST /api/publish`,
`/preview/<path>` (the site as last rendered here).

## When it runs

06:30 and 15:30 (Israel), 6 articles each; at 20:30 it writes only what is missing to the day's floor of 10
(`TECHGLOB_RUN_TIMES`, `TECHGLOB_PER_RUN`, `TECHGLOB_DAILY_MIN`). A run writes fewer than it is asked when a story
fails a check or its sources do not read; `status` says how many and why.

## How a run works

1. newsflow's items of the last 36 h in its technology categories (`pipeline.CATEGORIES`), less every URL already used.
2. Titles that tell the same story are grouped; a story with more sources goes first; no run is one section only.
3. Each source page is read over plain HTTP, robots.txt respected. A story none of whose sources gives 500 characters
   of article text is dropped and marked used — an article is never written from a headline.
4. DeepSeek (the vault's `deepseek-key`) writes the article in Hebrew from the sources' text (`pipeline.SYSTEM`).
5. Two checks, one rewrite, then dropped: `copied` (8 words in a row shared with a source) and `invented` (a number
   in no source). The source list under the article is the pipeline's: every source that was read.
6. `render.site` writes every page; `deliver.push` sends the files that changed to `/opt/bina-sites/techglob/site` on
   vps1 through `computers` (backup of the folder first, newest 14 kept in `backups/`), and `deliver.sync` runs vps1's
   sites «sync» — the moment it is public. IndexNow (Bing, DuckDuckGo) is the sites app's own pass.

## Rules

- **Never publish text that failed a check, and never hand-edit an article into the store.** A wrong article is
  fixed by deleting its row and its file, and saying so on DGO-2820.
- **The site's colours are the palette's values** (`render.LIGHT`/`DARK`); gate G82 reads them.
- **Undo** (the site off the public door; its files stay in `/opt/bina-sites/techglob` on vps1):
  `./dgo techglob site DELETE '/api/sites/techglob?stop=0'`, and `TECHGLOB_DELIVER=0` here so the desk stops pushing.
  `{"enabled": false}` is NOT an undo: an office-mode site stays on the edge with it.
  Back: `./dgo techglob site POST /api/sites '<the record: id, label, machine computer_local-local, hosts, kind static,
  source office, content {type dir, dir site}, root>'`, then `./dgo techglob site PATCH /api/sites/techglob
  '{"public":{"mode":"office"}}'`. Both directions were run on 2026-12-03 (DGO-2820).

## Traps

- No `deepseek-key` or `computers-exec-token` granted → the run says so in `status` (`last error`); the vault grants
  only what `app.json` declares, at the container's start.
- newsflow collects through the shared browser every few hours; when its last pass added nothing, the desk has fewer
  fresh items, and a run writes fewer than asked — `status` shows how many items and stories it had.
- **The domain's DNS is ours, not InterNIC's** (2026-12-04). `techglob.co.il` is registered at InterNIC, but its name
  servers are `ns1/ns2.staging.digital-office.co.il` — names that already point at vps1 — and the zone is
  `dns/techglob.co.il.zone`, served by CoreDNS (`dgo-dns`, host network, 93.184.216.2:53 only, authoritative only).
  The same server passes `acme.techglob.co.il` to dgo-cloud on 127.0.0.1:5353 (DGO-2614, vps1's `DGOCLOUD_ZONE`): the
  offices' certificate answers. Delegated in the zone file, since InterNIC's editor has no NS type.
  Why: InterNIC's zone editor answers «not managed by us» for every domain of the account, and the office holds no
  other DNS provider. A record change: edit the zone, raise its serial, `dns deploy`, `dns check`. Undo: `dns down`,
  and the name servers back to `ns1/ns2.sitesdepot.com` on the portal's «שינוי DNS» screen.
- The site's record on vps1 (2026-12-05) serves `techglob.co.il` first, `www.` as a redirect entry, and the staging
  name as a SERVING entry — on purpose, while `TECHGLOB_BASE_URL` is unset: every canonical link, the sitemap and the
  feed still name the staging address, and a canonical that 301s is a worse signal than a duplicate. The move, in
  this order: `TECHGLOB_BASE_URL=https://techglob.co.il` in the HP's `.env`, the container recreated
  (`./scripts/dc up -d techglob`), `publish --full`, then the staging entry made `"redirect": true` through
  `site PATCH`.
