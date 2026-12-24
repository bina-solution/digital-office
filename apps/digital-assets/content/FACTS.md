# DGO facts — the only things an article may say about DGO (as of 2026-11-28)

Updated 2026-11-28 (C15, v040-1015); the release lines on 2026-12-19 and 2026-12-22 (DGO-2330).
- Measured 2026-12-22 (DGO-2330), from the public releases' own assets: the releases 0.4.3 and 0.4.4 (five files
  each, no Windows file), the commit 0.4.4's `release.json` names, and which release the download page offers.
- Measured 2026-12-19 (DGO-2330), from the public releases' own assets: the releases 0.4.0, 0.4.1 and 0.4.2,
  Android 0.2.406, and the commit 0.4.2 was built from; the system minimums from the download page.
- Measured 2026-11-28: the public releases (0.3.7 and Android 0.2.164) and the download page,
  dgo-stable's green line, the company's offices and their links, the apps count, vps1 and the GitHub stars.
- Measured 2026-11-10 (DGO-1311), and dated where they stand: sign-in and the Android app's insides.
- The founder's words at his briefing (bs101, 2026-11-03), not measurements: the four values and the money
  plan.
The rest of the text is as of 2026-10-19.

Every sentence about DGO, Bina Solutions or "the office" in any piece of content comes from this file.
If a piece needs a fact about DGO that is not here, write the placeholder `[[fact: what must be checked]]`
instead of a guess. Never write a number about DGO that is not in this file. When a fact here changes,
the change happens here first (work item DGO-661, «דף העובדות»), and the content is re-checked against it.

Facts about the outside world (a project's license, a SaaS price, a law) come from your own research,
each with its source in `sources:`.

## Names

| What | Hebrew | English | Notes |
|---|---|---|---|
| The product | הלשכה הדיגיטלית | Digital Office | Short form **DGO** in both languages. First mention in an article: «הלשכה הדיגיטלית (DGO)». |
| The company | בינה סולושנס | Bina Solutions | Develops and provides DGO. Site: bina-solutions.co.il |
| One installation | לשכה | an office | Several linked offices are "your DGO". |
| The office agent | עזריה | Azaria | Runs in the agent app «בינה» (DeepSeek Harness, in Hebrew). |
| Product site | — | — | https://digital-office.co.il |
| Public source code | — | — | https://github.com/bina-solution/digital-office |

Say «מופע» for an instance, never "tenancy".

## Release and license

- The first public release went out on **2026-10-19** under **GNU AGPL v3**, for the whole repository.
- In plain words: anyone may use, run, study and change DGO, and sell services on it. Whoever runs a
  *modified* version for other people over a network must offer those people its source code
  (section 13).
- Some bundled upstream apps keep their own licences. **n8n uses the Sustainable Use License
  ("fair-code"), which is not open source by the OSI definition.** The plan is to move n8n out of the
  core and make it an optional add-on.
- The DGO console does **not yet** show users a link to the running version's source (work item
  DGO-657 is open). Do not claim it does.
- **The latest public release is 0.4.4, 2026-12-21** (tag `v0.4.4` of the public repository, published 10:20
  UTC; 0.4.3 came out the same day at 04:27 UTC, 0.4.2 and 0.4.1 on 2026-12-18, 0.4.0 on 2026-12-17, and the one
  before them was 0.3.12, 2026-12-04; measured 2026-12-22 from the releases' own assets). 0.4.3 and 0.4.4 are the
  desktop app in **five** files (`dgo-desktop-…`), each with its `.sha256` beside it, and **no Windows file**
  (work item DGO-3896; its fix is in 0.4.5's candidate):
  - macOS 13 and later, one file per processor: Apple silicon `.dmg` (109 MB) or Intel `.dmg` (114 MB);
  - Linux x86_64: `.deb` (99 MB), `.rpm` (89 MB) and an AppImage (124 MB).
  **The newest release with a Windows file is 0.4.2**: Windows 10/11, 64-bit, `.exe`, 113 MB. Never write that 0.4.3
  or 0.4.4 has a Windows installer.
  The minimums are those the download page states on 2026-12-19; no release file states them. The installers
  are **not commercially signed**: Windows and macOS warn once, on the first open. The site's download page
  (https://digital-office.co.il/download.html) offers **0.4.2's** six files, each with its SHA-256 (measured
  2026-12-22), not 0.4.4's.
- **Android 0.2.406, 2026-12-18, is a trial build** (a pre-release on the same releases page, the APK of
  0.4.2): one APK of 18.4 MB, installed by hand. It is in no store.
- **0.4.5 is not released**, so never write it as out. The latest release is 0.4.4.
- The release line: 0.4.4's `release.json` names the commit `7660a116c2e7` (measured 2026-12-22); 0.4.2 was built
  from the commit `f6db0136370c` of `dgo-stable` (the release's own title, measured 2026-12-19).
- The goal the founder set on 2026-11-03: within three months, a stable version for iPhone, Android, Mac,
  Windows and Linux, as a download from the site and in the app stores. That is a goal, not a fact, so never
  write it as done. The measured state is on the roadmap.

## Where it runs

- **One command:** `./dgo run`. On Windows it is `dgo.cmd run`, from CMD or PowerShell, in a plain
  `git clone` anywhere on C:. It hands off to WSL and runs the project's own Docker engine there.
- **No Docker Desktop, ever** — not on Windows and not on Mac.
- **Mac:** the same `./dgo run`, from a clone under your home folder.
  - DGO creates its own small Linux machine (Lima with Apple's virtualization, Docker CE 28.5.2) under
    `~/.bbox/macos`, with no admin rights.
  - Apps answer at `http://<app>.localhost:8080`.
- **Linux or a VPS:** runs directly on Docker 28.x. Docker 29 is not supported yet: the edge router
  (Traefik 3.3) starts but finds no routes on it.
- **First run:** builds the images, about 10–15 minutes on a small machine. Later runs are cached.
- **It adapts:** `dgo run` sizes the stack to the machine's cores and starts Docker if it is not running.
- **Measured, our own machines:**
  - `vps1` is a Hostinger KVM 2: 2 vCPU, 8 GB RAM, 100 GB disk, Debian 12, Paris. It runs a full
    office and the company's public sites.
  - The MacBook office runs inside a 4-CPU / 5 GiB virtual machine.
- **Phones:**
  - **Android:** an app is in development. It opens every office it knows.
    - The latest build is 0.2.406, 18.4 MB, from 2026-12-18: a trial build on the public releases page and
      the site's download page, installed by hand. It is in no store (measured 2026-12-19). For an arm64
      phone with Android 8 or later, as the download page states on 2026-12-19.
    - As of 2026-11-10: the app carries the office's core, built to run on the phone itself, without
      containers; the containers are a separate part («מכולות»), which comes only with an app that needs it.
    - As of 2026-11-10, a whole office running on a phone was not proven. Whether it is now:
      `[[fact: a whole office measured running on a phone]]`.
  - **iPhone:** no version (the download page, 2026-11-28).
  - A phone without the app reaches its offices through the browser.

## What a person sees and gets

- **The console («המרכז»):** a Hebrew, right-to-left desktop in the browser.
  - Every app opens in its own window.
  - It works on a phone, a tablet and a desktop.
- **One sign-in for every app.** Since 2026-11-02 a new office signs in through `forward-auth`, DGO's own
  small sign-in service (Go, about 7.5 MB). It replaces authentik, which takes about 1.1 GB of memory.
  Offices installed before that date move to it one at a time. Three were measured on it on
  2026-11-10. n8n stands behind it too since 2026-11-09 (DGO-1594; `apps/n8n/app.json` `auth: sso`), except
  its `/webhook/`, `/webhook-waiting/` and `/form/` addresses, which outside services call; behind the sign-in
  n8n keeps its own owner account.
- **Apps:** installed, enabled, disabled and removed from the screen «ניהול יישומים».
  - On 2026-11-28 the office's catalog held 65 apps and 18 platform services, each declared in its own
    manifest, and all valid (`dgo apps validate` reads 84 manifests: those 83 and one second instance of an
    app).
- **Credentials:** one vault, «חיבורים ומפתחות», holds keys, passwords and OAuth logins. Apps receive
  them from the vault and never store them.
- **Built-in operations:**
  - a notification centre;
  - machine health (containers, storage, CPU, memory);
  - full backup and restore of all the office's data («ניהול נתונים»);
  - automatic restart of services that report themselves unhealthy («ריפוי עצמי»).
- **Backups are per app.** Each app declares what its backup holds. Examples from `dgo help`:
  - n8n: its database dump plus its `.n8n` volume, which holds only a SECOND copy of n8n's encryption key (the
    `config` file n8n writes on first boot). The key that counts is `N8N_ENCRYPTION_KEY` in the office's `.env`,
    and without it the credentials stay undecryptable after a restore; the export of the whole office carries
    `.env` (`scripts/deployment-archive.py` SECRET_PATHS; `apps/n8n/hooks/backup`, «the .n8n volume»);
  - Plane: its database and its object store (projects, work items, every file);
  - authentik: its database (users, groups, tokens, providers);
  - Supabase: its auth users and its storage index.

### Bina's own apps (first-party)

- **INDOX — «מסמכים»:** incoming documents end to end — sync, extraction, filing, display.
- **«מסמכים שלי» (my-docs):** the business's own documents, such as invoices.
- **«כלי מסמכים» (apitools):** OCR and value extraction from scanned business documents. Tesseract
  inside.
- **«דרייב»:** files, local and through Google Drive.
- **«מייל»:** a local mailbox plus Gmail/IMAP, behind one interface.
- **«צ׳אט»:** local chat, WhatsApp and Telegram through connections, and bots that attach to any
  connection.
- **«דפדפן» (browser42):** the office's shared browser for automation, with a live view.
  - AI agents drive it through Playwright MCP.
  - A login or a payment waits for the owner.
- **«ניהול גרסאות» (git):** GitHub/GitLab accounts, a local forge (Forgejo) for every repository, and
  mirrors.
- **«סוכן Google Workspace»:** MCP servers that expose Google Drive, Sheets and Gmail to AI agents.
- **«הרחבת הלשכה» (dgo-extend):** links offices together (see below).
- **«מחשבים»:** the office's own machine and SSH servers.
- **«אתרים»:** hosts and monitors the business's websites — uptime, visits, security, SEO and a
  beauty score.
- **«זהות» (digital-assets):** the one place the business is defined — its names, legal details,
  contact details, logo, colours, texts and media — read from there by the whole office (documents,
  websites, networks) and pushed to every channel. Until November 2026 it was called «נכסים דיגיטליים».
- **«רשתות חברתיות»:** every social network behind one interface, through the office browser.
- **«דומיינים»:** domain expiry, DNS and registrars.
- **«כל מקביל»:** a live timeline of everything running in parallel.
- **Platform services:** «ניהול יישומים», «התראות», «מכונה», «ניהול נתונים».

### Open-source projects that run inside DGO today

**18 as apps:**
- n8n
- authentik (in offices installed before 2026-11-02; a new office runs DGO's own `forward-auth`)
- Traefik
- PostgreSQL (the Supabase build)
- Redis
- GlitchTip
- Supabase (Studio, storage, API)
- Portainer CE
- RedisInsight
- Ollama
- OpenHands
- Plane (in Hebrew, the `plane-he` build)
- Forgejo (inside «ניהול גרסאות»)
- docker-mailserver (the engine of «מייל»)
- DeepSeek Harness (the agent app «בינה»)
- Archify (the office's diagrams)
- CloakBrowser (the browser engine of browser42)
- block/buzz (the chat relay)

**Inside apps, as parts:**
- Playwright MCP and noVNC (in the browser)
- LiteLLM (in OpenHands)
- MinIO (in chat and in Plane)
- Valkey
- Caddy
- PostgREST and Kong (in Supabase)
- WireGuard (in dgo-extend)
- Tesseract (in apitools)
- Baileys (the WhatsApp library in chat)

**Not in DGO yet — packages planned:**
- Nextcloud
- Immich
- Paperless-ngx
- Stirling-PDF
- Vaultwarden
- Mattermost
- Chatwoot
- Cal.com
- Vikunja
- Metabase
- NocoDB
- Plausible
- LibreChat
- SearXNG
- Home Assistant
- Odoo

For these, say the DGO package is on its way («בדרך לחנות של DGO»). Never say "one click today". You may
explain how people run them in Docker now.

## Linking offices — DGO Extend, «המשולש»

- Every office is one `./dgo run` on one machine. Offices link to each other.
  - The company's own setup is four offices, each linked to the others:
    - the owner's MacBook;
    - an HP laptop (Windows/WSL);
    - a Linux laptop;
    - a small VPS.
  - Measured from the HP on 2026-11-28 (08:50 UTC): the VPS and the Linux laptop answered over their
    links; the MacBook's link was connected but its check did not answer. So do not write "all four are
    linked now".
  - Customers run offices of their own. On 2026-11-28 one customer's office was up and linked to ours, one
    way: a customer's office links to ours one way. Never name a customer without the customer's approval.
- **Ways to link:**
  - **Pairing from the screens:** a QR code, the camera, or an offer pasted as text. Both screens show
    the same six digits.
  - **Declaring a machine:** this office installs the other office over SSH, as it did with the VPS.
  - **Joining by declaration (`DGO_JOIN`):** for an office with nobody at its screen.
- **The link:** an encrypted WireGuard tunnel. When a network blocks UDP (measured on Windows/Hyper-V),
  the pair rides a TCP path instead.
- **Remote apps:** an app that runs on one office opens as a tile in another office's console.
  - Measured: Plane runs on the HP and opens from the MacBook's console at
    `plane.hp-laptop.console.localhost`.
- **The point:** run open source wherever there is a machine, and reach it from wherever you are.
- **Honest limit:** an office on a laptop is offline while that laptop sleeps or is off. The other
  offices keep working.

## Money

- DGO itself costs nothing.
- What you pay for:
  - your hardware;
  - optionally a small VPS (the vps1 class: Hostinger KVM 2);
  - any paid API you choose to use, for example an AI model's API.
- There is no managed cloud offer yet. Never state its price: `[[fact: managed cloud price]]`.
- **How Bina Solutions plans to earn** («הקניון», the mall; the founder, bs101, 2026-11-03):
  - The software stays free.
  - The money comes from brokering what costs money physically:
    - servers, including servers in Israel;
    - compute and GPU;
    - storage;
    - domains;
    - remote access;
    - an AI model that runs in Israel, paid ahead in credit.
  - No one is locked in. An office may use outside AI providers or run local models.
  - **None of this is on sale yet.** Write it as the plan, and never state a price.

## What DGO aims to be: four values (the founder, bs101, 2026-11-03)

These are values, in the founder's words. They are not measurements, so write them as what DGO aims for,
never as a measured fact.

- **Patterns:** a person reaches every app the same ways: its screen, the `dgo` command line, and an agent.
- **One interface:** one screen for the whole office.
- **A collection:** apps chosen and tested by us, some of them translated into Hebrew.
- **Integration:** «הכול יודע על הכול», everything knows about everything.

The positioning: «מערכת ההפעלה של העידן המודרני» (with «של», never «לעידן» — the owner, 2026-11-12, DGO-1843). Businesses come first, and Israel first among them. The
segments: real estate, retail, development, service companies and content creators. The personal use
belongs to DGO, but not necessarily to the business plan.

## Never claim

- A certification or approval that was not verified. For example: Israeli Tax Authority–registered
  invoicing software, ISO, or accessibility compliance.
- User counts, customer names, revenue, or GitHub stars beyond what was measured. The public repo had
  **4 stars on 2026-11-28** (2 on 2026-11-10, 1 on 2026-10-19).
- The signed app store with `dgo install` (work item DGO-599, still in progress on 2026-11-28). It is not
  released yet. What exists is the signed catalog that each office keeps for itself (`dgo catalog build`).
- A version after 0.4.2 as released: on 2026-12-19 the latest public release is 0.4.2 (see «Release and
  license»).
- A signed installer, or an app in Google Play or the App Store. None of these exists on 2026-11-28. What
  exists is the download page with installers that are not commercially signed, and an Android trial build
  installed by hand.
- An English version of the product site. It is not live yet.
