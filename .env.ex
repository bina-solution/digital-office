# ══════════════════════════════════════════════════════════════════════════════════════════════
#  COMPANY IDENTITY — the ONE line a new deployment edits. Everything else in this file derives.
# ══════════════════════════════════════════════════════════════════════════════════════════════
#
# Set BUSINESS_NAME. That is the whole of onboarding a company, plus FIVE DNS records: one for the
# web surface (below) and four for mail (context/private/docs/mail-multi-tenant.md). Adding PEOPLE to the
# company afterwards needs none at all — see LOCALMAIL_USER further down.
#
#   BUSINESS_NAME="My Office"          (quoted: a name with a space, in a file some installers `.` into a shell)
#     └─ COMPANY_SLUG        = my-office                        (derived — see the note below)
#        ├─ DEPLOYMENT_NAME  = my-office                        (container-name suffix)
#        ├─ DEPLOYMENT_DOMAIN= my-office.digital-office.co.il   (every *_BASE_URL hangs off this)
#        │  └─ console.my-office.digital-office.co.il, mail.my-office…, n8n.my-office…, auth.my-office…
#        ├─ MAIL_DOMAIN      = my-office.digital-office.co.il   (= DEPLOYMENT_DOMAIN)
#        │  └─ address       = person1@example.com
#        └─ MAIL_DKIM_SELECTOR = my-office
#
# NO DOMAIN AT ALL? Do not copy this file: `git clone` + `./dgo run` with no .env makes a LOCAL office by itself
# (every app at <name>.localhost — the console at http://console.localhost, or :8080 on a Mac).
#
# ── THE DNS RECORD THAT PUTS THE WEB SURFACE ONLINE ───────────────────────────────────────────
#   A    *.<slug>.digital-office.co.il   ->   <this VPS's public IP>
#
# ONE record for every host this deployment serves: console, n8n, auth, apitools, the mail UI,
# drive, alerts — everything. It covers TLS too: traefik's ACME resolver does an HTTP-01 challenge
# per host, and every host resolves through this one row, so certificates issue with no further DNS.
#
# It is a ONE-LABEL wildcard. `*.<slug>.digital-office.co.il` matches
# `console.<slug>.digital-office.co.il` and does NOT match `drive.dev.<slug>.digital-office.co.il`.
# So every host must be exactly <host>.<slug>.digital-office.co.il — which is why DEV_DOMAIN below
# is DEPLOYMENT_DOMAIN itself and not `dev.${DEPLOYMENT_DOMAIN}`, and why no app may introduce a
# deeper host unless a second wildcard is published for it.
#
# MAIL needs records of its own (MX / SPF / DKIM / DMARC on <slug>.digital-office.co.il, plus a
# PTR set at the VPS provider — the one record no registrar access can produce). They are NOT
# listed here: context/private/docs/mail-multi-tenant.md is the single authoritative place for the mail
# identity and its DNS. The MAIL_* block further down derives from the SAME slug, so a company's
# web host and its mail domain cannot drift apart.
# ──────────────────────────────────────────────────────────────────────────────────────────────

# The single display name for this deployment's owner. Feeds visible branding (homepage title via
# {{HOMEPAGE_VAR_BUSINESS_NAME}}), the glitchtip org default, AND — through COMPANY_SLUG — every
# hostname and the mail address. The ledger business profile (name/ID/VAT) is set separately in
# the onboarding wizard.
# EMPTY ON PURPOSE (DGO-1802): this is the one line a new office with a domain must write. An unedited copy
# used to carry a real office's name and claim its addresses; now `dgo run` refuses an empty name with one
# line. No domain at all? Do not copy this file: with no .env, `dgo run` makes a local office by itself.
BUSINESS_NAME=

# DERIVED — DO NOT HAND-EDIT the two values below. Compose cannot lowercase a string or replace
# characters, so the slug is computed at RENDER time: `platform/manager/reconcile.py :: sync_identity`
# runs on every render (and `dgo run` renders before it brings anything up, via ensure_rendered),
# rewrites the assignment that follows each `#@derived slug` marker, and writes it back here.
# A fresh clone therefore needs no manual step — nothing in this stack starts before a render.
#
# Rule: lowercase, any run of non-alphanumerics -> "-", trimmed of leading/trailing "-".
#   "My Office" -> my-office   "Bina Solutions" -> bina-solutions   "staging" -> staging
#
# They are LITERALS, not `${COMPANY_SLUG}`, because the shell and python helpers that read this
# file parse it line-by-line (scripts/lib.sh `read_env`, which feeds every `<svc>-<DEPLOYMENT_NAME>`
# container name) — a value still needing interpolation would reach docker as literal text.
#
# The `#@derived slug` marker is what makes the rewrite safe: sync_identity touches ONLY the line
# directly under a marker. Delete the marker (or the line under it, as scripts/ci-env.sh does for
# DEPLOYMENT_NAME) and that variable becomes a plain hand-set value that nothing overwrites.
#@derived slug
COMPANY_SLUG=
# The container-name suffix (`n8n-my-office`, `mailserver-my-office`). Same slug, so one company =
# one name everywhere; CI strips this line and sets its own, which the marker rule then leaves be.
#@derived slug
DEPLOYMENT_NAME=

# The SHARED base domain this platform hosts companies under. One zone, one owner. A company that
# later brings its own domain changes this one line (and then owns its own MX/SPF/DMARC/PTR).
COMPANY_BASE_DOMAIN=digital-office.co.il

# ── Deployment domain — derived; every *_BASE_URL/*_HOST below derives from IT ──
DEPLOYMENT_DOMAIN=${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}
# Deliberately the SAME host as DEPLOYMENT_DOMAIN. It used to be `dev.${DEPLOYMENT_DOMAIN}`, which
# put drive/chat one label deeper than the wildcard A record covers — `*.example.digital-office…`
# does not match `drive.dev.example.digital-office…`, so those hosts resolved nowhere and no
# certificate could be issued for them. Keep it equal unless you also publish a second wildcard.
DEV_DOMAIN=${DEPLOYMENT_DOMAIN}
# The office's FORMER names, comma-separated (DGO-2013). An office that moved to another domain keeps its old
# names in DNS, and every host under one answers 308 to the same host under DEPLOYMENT_DOMAIN
# (platform-base/https-redirect, routed in zz-https.yaml), so the links already out keep opening — work items,
# group lines, bookmarks, invites, OAuth callbacks. A door an app still serves at an old name keeps serving it.
# Empty: the office never moved.
DGO_FORMER_DOMAINS=

# The further domains this office's public names are under, beside DEPLOYMENT_DOMAIN (DGO-2125): a door in
# platform.state.yaml's `publish:` may take a host under one of them: a company's own domain beside the office's name
# (`sign.example.co.il`). Comma-separated; empty = its own domain only (vps1 needs none). A
# name published under one must point at THIS office (an A record): its certificate is an HTTP-01 order, and one
# for a name that points elsewhere fails again and again (DGO-901).
PUBLISH_DOMAINS=

# Nested-Docker / low-limit hosts (e.g. CI sandboxes): the n8n Postgres requests a high
# open-files ulimit. If the runtime rejects it ("operation not permitted"), cap it here.
# Normal hosts: leave unset (defaults 102400/262144).
# PG_NOFILE_SOFT=4096
# PG_NOFILE_HARD=4096

# LibreChat enabled endpoints (agents must be included for web search to work)
ENDPOINTS=openAI,agents,anthropic,google,custom

# Traefik configuration,
TRAEFIK_API_BASE_URL=traefik.${DEPLOYMENT_DOMAIN}
TRAEFIK_API_DASHBOARD=false # should be the same as TRAEFIK_API_INSECURE
TRAEFIK_API_INSECURE=false # change to false in production
# The contact address Let's Encrypt registers the ACME account against. IT MUST BE A REAL DOMAIN.
#
# This shipped as `you@example.com`, and Let's Encrypt REJECTS that outright:
#   400 urn:ietf:params:acme:error:invalidContact
#   "contact email has forbidden domain \"example.com\""
# So no account is ever created, no certificate is ever issued, traefik serves its self-signed
# default, and every https:// host shows a browser warning. It does not fail loudly at boot — it
# fails once per domain, per retry, in the traefik log, which is the last place anyone looks when
# the symptom is "the certificate is wrong".
#
# example.com, example.org, example.net, .invalid, .test and .localhost are all refused the same way.
TRAEFIK_ACME_EMAIL=admin@${DEPLOYMENT_DOMAIN}
# Trusted intermediaries in front of the edge (0.4 v040-113): addresses or CIDRs of an HTTP proxy or a CDN that
# forwards visitors here AND APPENDS ITS PEER to X-Forwarded-For, comma-separated with no spaces (the edge reads the
# list as written). Empty — the default — trusts none: every visitor is the address the edge sees. Never docker's
# userland proxy, a VM's NAT or a link that passes the header on unchanged: they write no hop, and trusting them
# lets any visitor name its own address. The edge (traefik), forward-auth's gate and the security app all read it;
# the last two refuse a range wider than /8 (IPv6 /16), and the security app says when one is refused. The edge's
# log names a client by the FIRST X-Forwarded-For line only: an intermediary must append to that line (nginx's
# $proxy_add_x_forwarded_for does; HAProxy's `option forwardfor` adds a line of its own). While the list is set,
# the edge's lines feed no ban (a ban is on the kernel's peer: the intermediary); failed sign-ins still do.
EDGE_TRUSTED_PROXIES=
# The resolver every TLS route asks for its certificate. Left unset ON PURPOSE: dgo decides it per
# office (scripts/lib.sh export_cert_resolver) — Let's Encrypt (`myresolver`) where DEPLOYMENT_DOMAIN
# is a public name, NONE where it has no dot (`localhost`), because no authority issues for
# `<app>.localhost` and that office's edge asked Let's Encrypt again on every reload (DGO-901).
# Uncomment only to force it either way on this office.
# TRAEFIK_CERTRESOLVER=myresolver
# ONE certificate for the whole office (DGO-2614): `<domain>` + `*.<domain>`, issued and renewed by DNS-01, so
# nothing has to reach the office (an office closed to abroad cannot pass HTTP-01) and a new app's address is
# served the moment it appears, with no order of its own. The endpoint is lego's httpreq (it posts {fqdn, value}
# to <endpoint>/present and /cleanup, basic auth USER:SECRET). Under digital-office.co.il the herd's acme zone
# answers it, once `_acme-challenge.<office>` is a CNAME into that zone. Empty — the default — means no wildcard:
# every app keeps its own HTTP-01 certificate.
TRAEFIK_WILDCARD_ENDPOINT=
TRAEFIK_WILDCARD_USER=
TRAEFIK_WILDCARD_SECRET=
# The other names this edge answers, one certificate each, comma-separated: a former name of the office
# (staging.example.com) and a linked office's tiles (<office>.console.<domain>). Add a name only once
# `_acme-challenge.<name>` answers from the zone.
TRAEFIK_WILDCARD_NAMES=


# Portainer configuration
PORTAINER_BASE_URL=portainer.${DEPLOYMENT_DOMAIN}
# Portainer's admin password. Read by apps/portainer/hooks/prepare, which writes it into
# portainer_password.txt. EMPTY = prepare mints a random one on first start, so a raw
# `cp .env.ex .env` still yields a working Portainer instead of a crash-looping container.
PORTAINER_ADMIN_PASSWORD=


# N8N DB configuration
POSTGRES_USER=example
# minted per office by scripts/env-secrets.py: 48 random hex characters
POSTGRES_PASSWORD=
POSTGRES_DB=n8n
N8N_DB_HOST=n8n-db.${DEPLOYMENT_DOMAIN}

# N8N configuration
# Single source of truth for the n8n version — used by the built image (Dockerfile build arg, main +
# workers) AND the n8nio/runners image. They MUST match; bump here, then rebuild + recreate.
N8N_VERSION=2.17.4
N8N_BASE_URL=n8n.${DEPLOYMENT_DOMAIN}
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
N8N_ENCRYPTION_KEY=
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
N8N_USER_MANAGEMENT_JWT_SECRET=
# Owner account for a FRESH instance. n8n has no native owner env var, so the push hook (dgo n8n push all)
# bootstraps it via the REST setup endpoint when no owner exists yet (idempotent: skipped if one
# already exists, e.g. after `n8n-push --full`). Password rules: 8-64 chars, >=1 number, >=1 capital.
N8N_OWNER_EMAIL=person2@example.com
# minted per office by scripts/env-secrets.py: a mixed-case password
N8N_OWNER_PASSWORD=
N8N_OWNER_FIRSTNAME=Admin
N8N_OWNER_LASTNAME=User
N8N_SECURE_COOKIE=true
N8N_LOG_LEVEL=info
N8N_WEBHOOK_TTL=1500
# GlitchTip DSN for n8n error tracking (get from GlitchTip project settings)
N8N_SENTRY_DSN=
# Concurrency of the n8n worker and of the task runner beside it. These two are ONE invariant, not
# two knobs: a worker's runner sidecar must offer at least as many slots as the worker's own
# --concurrency, or lanes starve silently (apps/n8n/docker-compose.yml, "SLOT INVARIANT").
# Empty = the compose defaults (worker 8; runner 15 on main, 8 on a worker). Change both together.
N8N_WORKER_CONCURRENCY=
N8N_RUNNERS_MAX_CONCURRENCY=

# Sentry/GlitchTip configuration
SENTRY_ENVIRONMENT=production
# GlitchTip DSNs (get from each GlitchTip project's settings)
APITOOLS_SENTRY_DSN=
CHAT_SENTRY_DSN=
LIBRECHAT_SENTRY_DSN=

# ── Optional service groups ───────────────────────────────────────────────────
# Comma-separated compose profiles to bring up. Ships with browser42 ON, matching the historical
# bring-up. Drop it (COMPOSE_PROFILES=) on a deployment that drives its browser from elsewhere:
# saves 4 containers + ~2GB image. Explicitly named services start regardless of this list.
COMPOSE_PROFILES=

# ── Machine profile and check timings ────────────────────────────────────────────────────────────
# One name instead of a dozen scale knobs: platform/profiles/perf-profiles.yml holds the presets
# (ci-small, laptop, vps-…, keyed by CPU count and RAM) and scripts/perf-profile-apply writes their
# values into .env. Empty = no-op: the hand-set values above stay exactly as they are, which is what
# a fresh clone wants.
PERFORMANCE_PROFILE=
# Said per office, only where one needs it (unset = the defaults; gate G65, DGO-1730):
#   PERF_HOST_CPUS=6        the cores this office's CPU budget is for, when its profile was chosen for its
#                           memory and claims fewer cores than the machine has. Never more than it has.
#   AZARIA_CPUS=2           the agents' container's cap. Changing it re-creates azaria at the next converge.
#   AZARIA_CPU_FLOOR=2      what the budget may not take below for the agents' container. Re-creates nothing:
#                           `docker update` gives it.
#   BROWSER42_CPU_FLOOR=2   the same for the office browser (default 2, never above BROWSER42_CPUS; DGO-2028).
#   BROWSER42_MEMORY=3g     the office browser's memory ceiling (default 3g). Changing it re-creates the browser.
#   The same floor for nine more services (default 0 = the budget's scaled cap stands; DGO-2818). Set on the HP,
#   where scaled to 0.10–0.88 of a core the kernel held them back in 15–72% of their periods (cpu.stat, 2026-12-03):
#     APP_MANAGEMENT_CPU_FLOOR=1   AZARIA_GROUP_CPU_FLOOR=0.5   AZARIA_GROUP_RELAY_CPU_FLOOR=1
#     BINA_CLAUDE_CPU_FLOOR=1      COMPUTERS_CPU_FLOOR=1        CONNECTIONS_CPU_FLOOR=1
#     DGO_EXTEND_CPU_FLOOR=0.5     MACHINE_CPU_FLOOR=0.5        PROJECT_PLN_CPU_FLOOR=1
#   …and SECURITY_CPU_FLOOR=0.5 (DGO-2886): at 0.25 an answer of the host overview from memory met its background
#   reading and took 0.6 s instead of 16 ms (throttled in 20% of its periods, 2026-12-05).
# Container health-check timing, shared by every service of apps/meet as
# `${HEALTHCHECK_INTERVAL:-30s}` / `${HEALTHCHECK_TIMEOUT:-10s}`. Empty = those defaults; raise them
# on a slow machine whose Jitsi services need longer than a 10s probe before they answer.
HEALTHCHECK_INTERVAL=
HEALTHCHECK_TIMEOUT=

# WhatsApp bot session/data dir on the host. Default = the live example-vps path; set this on
# any other machine (it is a bind mount, so a wrong path silently yields an empty data dir).
# NOTE: a HOST path, not an app name — it is NOT renamed when the app is. It holds the
# WhatsApp pairing session; repointing it silently loses the link and forces a new QR scan.
WHATSAPP_DATA_DIR=/home/bina-solution/whatsapp-example/data

# Chat configuration
#
# UPGRADING FROM A DEPLOYMENT THAT PREDATES THIS RENAME (was WADMIN_*): the host CHANGES from
# wadmin.<domain> to chat.<domain>, which needs a DNS record and a fresh certificate — that is the
# point of the rename and there is deliberately no fallback to the old host. The PASSWORD does not
# need migrating: connections reads the old `wadmin-auth` vault key under the new `chat-auth` id
# (RENAMED_CONNECTIONS in platform-base/connections/app.py), so the credential keeps working until
# it is re-minted. The old authentik application and provider are removed by
# platform-base/authentik/blueprints/zzz-migrations.yaml.
CHAT_APP_BASE_URL=chat.${DEPLOYMENT_DOMAIN}
CHAT_APP_PORT=3000
# Chat basic-auth (n8n 'Chat Auth' cred, env-managed via blueprint credential_overrides)
# chat's session-cookie key: minted per office by apps/chat/hooks/prepare when missing (DGO-1221) — empty here
# minted per office by scripts/env-secrets.py: 64 random hex characters
CHAT_SESSION_SECRET=
CHAT_AUTH_USER=chat
# minted per office by scripts/env-secrets.py: 48 random hex characters
CHAT_AUTH_PASS=
# An office service's proof to chat under edge trust (`X-Chat-Office-Token`, apps/chat/src/api/middleware/edge_caller.js)
# minted per office by scripts/env-secrets.py: 64 random hex characters
CHAT_API_TOKEN=
# The same header, READ only: GET /api/accounts and GET /api/readyz, nothing else (edge_caller.js READ_ROUTES) — what the
# office agent's reads carry, so its routine reads hold no credential that sends. Scope, not containment: azaria also
# holds the checkout (this file) and the engine's socket, by the owner's decision (2026-09-17)
# minted per office by scripts/env-secrets.py: 64 random hex characters
CHAT_READ_TOKEN=

# API Tools configuration
APITOOLS_BASE_URL=apitools.${DEPLOYMENT_DOMAIN}
# apitools' scale knobs. Every one is optional and EMPTY is the operative default, which is what a
# bare `cp .env.ex .env` has always run with:
#   APITOOLS_CPUS / APITOOLS_MEM   compose limits (apps/apitools/docker-compose.yml: 0 = uncapped,
#                                  4G memory); the pools are DERIVED from the memory limit
#                                  (src/utils/autoscale.py), so moving one moves the other.
#   APITOOLS_GUNICORN_WORKERS      empty = the image's own worker count.
#   APITOOLS_MAX_CONCURRENT_OCR    empty = autoscale.ocr_slots_default()
#   APITOOLS_MAX_CONCURRENT_JSON_QUERY  empty = autoscale.json_slots_default()
#   APITOOLS_DB_HOST               the Supabase DB host; empty = supabase-db-<deployment>
# Set them one at a time, or move them together through PERFORMANCE_PROFILE below.
APITOOLS_CPUS=
APITOOLS_MEM=
APITOOLS_GUNICORN_WORKERS=
APITOOLS_MAX_CONCURRENT_OCR=
APITOOLS_MAX_CONCURRENT_JSON_QUERY=
APITOOLS_DB_HOST=
MY_DOCS_BASE_URL=my-docs.${DEPLOYMENT_DOMAIN}
# The https address a signer's link is minted on, when this office's signer page is published on another office's
# edge (DGO-2125: the HP sets https://sign.bina-solutions.digital-office.co.il, which vps1's `publish:` opens; a bare
# name is taken
# as https). Empty = esign's own host. Never put it in ESIGN_BASE_URL: that is the host esign's own screen is routed
# and signed in at.
ESIGN_PUBLIC_URL=
# The office's name as a customer reads it: on esign's signer pages, and in its signing key, which is made ONCE, at
# the first signature (DGO-2125). Empty = BUSINESS_NAME. Set it before the first signature when BUSINESS_NAME is not
# that name (the HP's is «Example», from its first setup; Bina's is «בינה סולושנס»).
ESIGN_OFFICE_NAME=
# drive's UI host. MUST be declared for the same reason as CONSOLE/CONNECTIONS below: the
# authentik blueprint gates drive via `!Env [DRIVE_BASE_URL, drive.localhost]`, and an undeclared
# var silently becomes a provider for drive.localhost — unreachable on a domain, 404 with no hint.
# NOTE: drive's own traefik labels still derive their Host() from `drive.${DEV_DOMAIN}` and
# publish a `web`-only router (no websecure/certresolver), so https://drive.* has no cert yet.
DRIVE_BASE_URL=drive.${DEPLOYMENT_DOMAIN}

# ── Browser-facing hosts of the apps that declared a base_url_env but had no line here ──────────
# Same failure as MAIL_BASE_URL above: an undeclared key falls back to the app's default_host
# ("<app>.localhost"), so on any office with a real domain — every office the dgo-extend app
# provisions — these apps compiled an authentik provider and a router no browser can reach.
BINA_DS_BASE_URL=bina.${DEPLOYMENT_DOMAIN}
AZARIA_BASE_URL=azaria.${DEPLOYMENT_DOMAIN}
COMPUTERS_BASE_URL=computers.${DEPLOYMENT_DOMAIN}
DIGITAL_ASSETS_BASE_URL=digital-assets.${DEPLOYMENT_DOMAIN}
DOMAINS_BASE_URL=domains.${DEPLOYMENT_DOMAIN}
GIT_BASE_URL=git.${DEPLOYMENT_DOMAIN}
HELLO_BINA_BASE_URL=hello-bina.${DEPLOYMENT_DOMAIN}
DGO_EXTEND_BASE_URL=dgo-extend.${DEPLOYMENT_DOMAIN}
EXAMPLEM_BASE_URL=examplem.${DEPLOYMENT_DOMAIN}
ASSETS_BASE_URL=assets.${DEPLOYMENT_DOMAIN}
LOANS_BASE_URL=loans.${DEPLOYMENT_DOMAIN}
CI_RUNNER_BASE_URL=ci-runner.${DEPLOYMENT_DOMAIN}
# ── The office's own git branch (AGENTS.md rule 6) ─────────────────────────────────────────────
# On the DGO line every office commits and pushes on ITS OWN branch, cut from `dgo`: mac-dgo,
# hp-dgo, vps1-dgo, dell-dgo, claude-dgo — and takes the others' work only by merging dgo-stable.
# The branch is declared here, per office. The guard `scripts/claude-hooks/office-branch.py` (a Claude Code
# hook on every `git` command) refuses a commit, a push or a branch switch that would break it, and
# only WARNS while this stays empty. Set it on every office; never copy it between offices.
DGO_BRANCH=main
# Stage 2 of the rule for everyone who is not a Claude session (DGO-850). With 1, `dgo run` and `dgo baseline`
# refuse to start from another named branch. A detached checkout, as a converge makes, is only said. Left empty,
# they say it and start. Set it once every office has declared its DGO_BRANCH.
DGO_BRANCH_ENFORCE=
# Root on this host through its own docker engine (scripts/as-host-root.sh, DGO-1848), for the verbs that SAY they
# change the host (`dgo apparmor install`, `dgo host-power install`) when there is no passwordless sudo. 1 on the
# company's own machines (the owner's standing word, DGO-1822); EMPTY on a client's server, where the verb then asks
# for sudo and a person answers. The docker group is root on its host either way: this only removes the human gate.
DGO_HOST_ROOT_VIA_DOCKER=
# The branch this office FOLLOWS by itself (r030-201, scripts/follow.sh): a host timer that `dgo run`
# installs merges its newest commit whose gates are green into DGO_BRANCH every 30 minutes, keeps it only
# if every service stays healthy (else rolls back), and tells the owner only what failed. dgo-stable on
# every office that serves the herd (vps1, the HP, the Dell); EMPTY on the MacBook, where live sessions
# commit in the checkout. DGO_FOLLOW_GATES: the workflow whose success makes a commit takeable. A client
# office installed from the public release follows it with DGO_BRANCH=main and DGO_FOLLOW=main: each new
# public commit (a version) is taken, run and checked the same way, and nothing is pushed back.
DGO_FOLLOW=main
DGO_FOLLOW_GATES=gates-hosted.yml
# A HOLD (DGO-2126): while declared, no follow cycle fetches, merges, takes or rebuilds anything; the heal goes on, and
# `dgo follow status` names it. The value is the reason, in words, and ` until <UTC ISO time>` ends it by itself;
# without one it lasts until it is released. Written by `dgo follow hold "<reason>" [--until 2026-11-29T18:00Z]`,
# removed by `dgo follow release`. Empty: no hold.
DGO_FOLLOW_HOLD=
# BACKUPS THE OFFICE TAKES BY ITSELF (DGO-4083): the copy follow takes before each update
# (scripts/pre-update-backup.py, data/backups/pre-update/) and data-management's nightly backup to its targets.
# OFF unless this says `on` — the owner, msg 7485: a new office makes no backup nobody asked for. A copy on the
# machine it copies fills its disk and survives nothing the machine's loss takes (Exampleu, Examplen, vps1, the HP).
# A backup a person starts from data-management's screen runs either way. Empty: off.
DGO_BACKUPS=
# A client office's OWN apps (scripts/client-apps.sh, `dgo client-apps pull`): the public release holds a client's
# apps back, so they come from the client's private repository — its apps/<id>/ trees, placed at apps/<id>/ and
# named in this checkout's own .git/info/exclude. Empty: this office has no apps of its own. REF: its branch or tag;
# KEYFILE: the PATH of a read-only deploy key on the host, when the URL is ssh (a path, not the key).
DGO_CLIENT_APPS_REPO=
DGO_CLIENT_APPS_REF=main
DGO_CLIENT_APPS_KEYFILE=
# An office whose dgo runs only inside containers (its agent's `./dgo run`; the HP) gets no host timer: it enables
# the `follow-runner` app (`dgo apps enable follow-runner`), which starts each cycle in a container of its own
# (r030-205). Its git credential is whatever the checkout's config carries; or this file ON THE HOST, in git's `store`
# format, mounted read-only into the cycle alone. FOLLOW_EVERY: seconds between cycles (plus up to five minutes of
# jitter).
DGO_FOLLOW_GIT_CREDENTIALS=
FOLLOW_EVERY=1800
# Seconds a cycle waits for the heavy-job slot (a build, a recreate) before it is put off: 0 = not at all. An office
# whose agents hold the slot a few minutes at a time, all day, declares a wait: the HP declares 900 (DGO-1887).
DGO_FOLLOW_SLOT_WAIT=
# Seconds a take waits for the writer of staged changes (a session's `git add`, its commit not yet made) before it is
# refused on them (1–99999; empty or anything else = 900). The load never puts a cycle off: only the disk floor
# (DGO_DISK_MIN_GB) and, for a build, the heavy slot's memory floor (DGO_HEAVY_MIN_MB) do (C2).
DGO_FOLLOW_WRITER_WAIT_S=
# Seconds after which a git lock in the checkout (index.lock, HEAD.lock, logs/HEAD.lock, packed-refs.lock, refs/**/*.lock)
# is a dead writer's: each cycle removes it and says so (1–99999; empty or anything else = 3600). git never does.
DGO_FOLLOW_STALE_LOCK_S=
# An office with no GitHub credential of its own follows THROUGH a linked office's git app: DGO_FOLLOW_VIA names
# that office (the HP: macbook), DGO_FOLLOW_VIA_PATH its proxy path for the repository
# (/git/gh/<account>/<owner>/<repo>.git). Each cycle resolves the address with `dgo remote`, fetches and pushes
# there, and — where GitHub's API cannot be read — takes the gates from refs/green/<DGO_FOLLOW>, which gates-hosted
# moves forward on every green run. Several offices, in order (`macbook,vps1`, or quoted with spaces: a shell that
# sources this file would run an unquoted second word): the first whose git app ANSWERS this cycle is used. Each git app
# names its account itself, so one office may carry its own path (`vps1:/git/gh/<account>/<owner>/<repo>.git`);
# DGO_FOLLOW_VIA_PATH is the path of the offices that carry none. «Answers» is a fetch: an office whose account may read
# but not push still wins, and then its push is refused every cycle (PUSH_PENDING) — name only offices that may push.
DGO_FOLLOW_VIA=
DGO_FOLLOW_VIA_PATH=
# Seconds one office's git app may take to answer before the next is asked (1–99999; empty or anything else = 20).
DGO_FOLLOW_VIA_PROBE_S=
# Minutes a gates job of DGO_FOLLOW may wait for a runner before the owner is shown it (1–99999; empty or anything
# else = 60); rung at 3 × this, or at once when no runner is online. Only an office that reads GitHub's API says it.
DGO_FOLLOW_LINE_WAIT_MIN=
# ── The herd's hub relay (DGO-1097, apps/dgo-extend/carrier/relay.go) ─────────────────────────────
# Off the LAN its peer is on (a laptop at a café), a pair on the TCP path meets its peer at the herd's
# hub instead: both sides connect out to the hub's link door, which joins them and copies ciphertext —
# WireGuard stays end to end, the hub holds no key and routes nothing. DGO_RELAY, on every office of the
# herd but the hub: `wss://link.<the hub's domain>/relay`. DGO_RELAY_FOR, on the hub only: the offices
# whose pairs its door joins, comma-separated — an id it holds a pair with, or `id=<WireGuard public key>`.
DGO_RELAY=
DGO_RELAY_FOR=
# ── The agents this office lets a linked office drive (DGO-1127) ───────────────────────────────────
# A linked office that is given an agent app (`azaria`, …) takes that agent's action token over the
# link, so `dgo agent --office <this office>` works from there. It is handed over only for an agent
# this office NAMES: in its `serve:` map by hand, or here — app ids or aliases, comma-separated, e.g.
# `azaria`. Sharing everything (`*`) shares the agent's screen, never its token. Set it on the office
# that SERVES the agent (the HP, for the MacBook to reach Azaria); empty = no agent token goes anywhere.
DGO_SERVE_AGENTS=
# A named SECRET over the link (DGO-1330, «סודות תמיד במק»): `<office>=<vault instance id>`, comma-separated, one
# by one — never a pattern. The holder lists what it GIVES, the taker what it TAKES; only what both name is pulled,
# by the taker's own dgo-extend into its own vault (no office writes another's), marked as a copy and removed on
# unpair. E.g. the HP gives `macbook=telegram_bot-5fdf4bea` and the Mac takes `hp-laptop=telegram_bot-5fdf4bea`.
DGO_SERVE_SECRETS=
DGO_TAKE_SECRETS=
# ── Where this office keeps the off-server copies of the offices it backs up (EXF-92, DGO-1508) ─────
# DGO_OFFSITE_TO: the computers-app id of the herd's backup store (empty = this office's own machine). An
# office's record may name its own (`offsite_to`). DGO_OFFSITE_DIR: a directory on that store's own disk that
# holds the copies, each a volume bound to a directory under it — for a store reached as a user in the docker
# group (the Dell: `/mnt/dgo-data/dgo/offsite`); empty = docker's own volumes. DGO_OFFSITE_KEEP: verified copies
# THIS office keeps of each office it backs up, wherever its store is (empty = 7; 1 or more, else the step refuses).
DGO_OFFSITE_TO=
DGO_OFFSITE_DIR=
DGO_OFFSITE_KEEP=
# ── The office's HERD (DGO-1003) ───────────────────────────────────────────────────────────────
# The company this office belongs to — «Bina Solutions», «EXW», «Example shop». Every office
# says it about itself; it travels with the office's catalog, and DGO Extend on a linked office
# groups the offices it sees by it (its own herd first, then each external herd). One line, 1–60
# characters. Empty = none said: a linked office then counts this one as part of its own herd.
DGO_HERD=
# This office's OWN id in the herd — `local`, `vps1`, `hp-laptop`, `dell`… Read by apps/computers
# (`os.environ.get("DGO_OFFICE_ID")` in app.py, and `hooks/herd` via read_env) and carried by DGO
# Extend's identity. Empty = the office has no name of its own: the herd check cannot say which row
# is this machine, and a far office sees an unnamed peer.
DGO_OFFICE_ID=
# The vault Obsidian serves (apps/obsidian): an ABSOLUTE host path (an owner's synced vault on a
# laptop), never a bare name and never a `:` in it. Empty = the named volume `obsidian_vault` — a
# server office's vault.
OBSIDIAN_VAULT_HOST=
SITES_BASE_URL=sites.${DEPLOYMENT_DOMAIN}
SOCIAL_LIST_BASE_URL=social-list.${DEPLOYMENT_DOMAIN}
TELEGRAM_TV_BASE_URL=telegram-tv.${DEPLOYMENT_DOMAIN}
# The office's Telegram group is CHOSEN in azaria-group (its screen «הגדרה», or `./dgo azaria-group set
# group.chat_id=…`): the relay listens there and `say` writes there. This title is only a fallback for an office that
# chose nothing there. Empty = no fallback: no group is written in the code (DGO-2504, azg-203).
TELEGRAM_GROUP=
# The office's owner in its Telegram group: his Telegram id(s), comma separated. «dgo <words>» typed there runs the
# office's command line and its output is his reply — his alone (DGO-2858). Empty = only his own account's messages,
# which a group heard through the bot never has.
GROUP_OWNER_IDS=
# The herd's owner: his Telegram id(s). He commands the group like a person «ניהול גישה» named, never the «dgo» line.
# Not typed here: the office that set this one up writes it at every converge, from its own GROUP_OWNER_IDS (DGO-3869).
# Empty = no herd owner.
GROUP_HERD_OWNER_IDS=
# The mail UI (mailview) host. Until 2026-09-17 the mail app declared no base_url_env, so its
# authentik provider was compiled with a hard "http://mail.localhost" on EVERY deployment — and a
# deployment whose edge is not on :80 (the macOS engine, :8080) could not reach it at all.
MAIL_BASE_URL=mail.${DEPLOYMENT_DOMAIN}

# ── Version control (apps/git): the office's own forge ──────────────────────────────────────────
# FORGE_BASE_URL is the git app's SECOND host, and it must be declared for the same reason
# MAIL_BASE_URL is: the compiled traefik `forge-http`/`forge-https` routers read
# `Host(${FORGE_BASE_URL})`, and an undeclared var falls back to `forge.localhost` — a host no
# domain deployment can reach, so the code library 404s on production only.
FORGE_BASE_URL=forge.${DEPLOYMENT_DOMAIN}
# Forgejo's OWN idea of its origin: its UI prints clone URLs from it, so a mismatch shows a working
# repository with an unreachable address. https on a domain; the macOS engine needs its edge port.
FORGE_ROOT_URL=https://forge.${DEPLOYMENT_DOMAIN}
FORGE_HOST=forge.${DEPLOYMENT_DOMAIN}
# In-network origin — the git service's `local` provider and the mirror engine call the forge here.
FORGE_URL=http://forge:3000

# Consolidation pillars — the unified RTL shell (המרכז) + the credential plane. Both are
# product surfaces, so they derive from DEPLOYMENT_DOMAIN like my-docs/machine/homepage.
# MUST be declared: production/compose.yml brings both up by default and their Host() rules
# fall back to *.localhost, which no domain deployment can reach.
CONSOLE_BASE_URL=console.${DEPLOYMENT_DOMAIN}
CONNECTIONS_BASE_URL=connections.${DEPLOYMENT_DOMAIN}
# The hub's console, where a person opens every link from anywhere (apps/computers/herd.yaml `hub_console`,
# DGO-1433). An office whose own console is a `.localhost` name (a laptop at home) declares it, and the office
# browser's hand-off links open there: https://<hub>/go/browser42.<DGO_OFFICE_ID>/handoff/<slug> (msg 2334).
CONSOLE_PUBLIC_URL=
# (MAIL_UI_BASE_URL is gone: the mail API no longer serves a browser client of its own — mailview
# at mail.* is the one mail client. n8n, mailview and the console reach mailapi by container name.)
# The app gallery (מכונה/apps) and the alerts centre (התראות). Neither was declared here, so
# both fell through to a `.localhost` default: app-management's authentik provider published
# `https://apps.localhost` as its external_host on EVERY deployment, which forward-auth then
# 404'd for the real host. Same must-be-declared rule as the two above.
APP_MANAGEMENT_BASE_URL=apps.${DEPLOYMENT_DOMAIN}
NOTIFICATIONS_BASE_URL=alerts-svc.${DEPLOYMENT_DOMAIN}
# The single OAuth redirect URI is <CONNECTIONS_PUBLIC_URL>/oauth/callback — it must be registered
# verbatim on the Google OAuth client. Leave as-is for a domain deploy; on a LOCAL box set
# CONNECTIONS_PUBLIC_URL=http://127.0.0.1:8990 (connections publishes that loopback callback so
# Google can reach it directly, bypassing Traefik/Authentik).
CONNECTIONS_PUBLIC_URL=https://${CONNECTIONS_BASE_URL}
# Platform protocols this office connects READ-ONLY (comma-separated, read by connections): every consent that
# would mint one asks Google for its read-only scopes alone (drive_google_oauth → drive.readonly), and a
# provider-wide consent covering it is refused. Empty = full access, as always. (EXU-24: an office that reads a
# client's Drive must never be able to write to it.)
OAUTH_READONLY_PROTOCOLS=
# Secret-zero of the vault: the ONE key that unlocks the encrypted connection store
# (platform-base/connections/app.py, docker-compose.yml). Generate with: openssl rand -hex 32
# An empty or CHANGE_ME value means the vault is unlocked with a placeholder — fine for a throwaway
# box, never for a real deployment. Rotating it is NOT an edit: a new key cannot read the old vault.
# minted per office by scripts/env-secrets.py: 32 random bytes, url-safe base64
CONNECTIONS_ROOT_KEY=


# ── MAIL SERVER (Postfix/Dovecot) — the deployment's own MAIL IDENTITY ────────────────────────
# These five were undeclared here until 2026-07-29, so `cp .env.ex .env` produced a deployment
# whose entire mail identity was defaulted, and every value below had to be remembered by a human
# and hand-typed into the VPS's .env. That is exactly the un-recreatable state this file exists to
# prevent. The DEFAULTS BELOW ARE THE LAPTOP-SAFE ONES and are safe to ship; the comment on each
# says what a PUBLIC deployment must set instead. A public deployment also needs DNS —
# context/private/docs/mail-multi-tenant.md §DNS has the five records, and context/private/docs/GO-LIVE.md §8 has the exact block
# used by the bina-devops staging deployment.
#
# The domain this server IS — the deployment's OWN subdomain, the same one the web is served on.
# MX is a per-DOMAIN record: companies that share a base domain must also share one inbound host,
# and every message for every client would pass through one relay. A per-company subdomain gives
# each company an MX pointing at its own machine, which is the premise of one VPS per company.
# Rationale and the full record set: context/private/docs/mail-multi-tenant.md.
# Anything ending .test/.local/.localhost puts mailsetup in local-only mode (it then reports ready
# with no DNS at all) — the right answer on a laptop, not on a VPS.
MAIL_DOMAIN=${DEPLOYMENT_DOMAIN}
# The OTHER domains this machine receives for, on top of MAIL_DOMAIN — comma- or space-separated,
# empty by default. Set it when the company's own address lives on a domain of its own AND that
# domain's MX also points at this machine: the staging office serves `hello@digital-office.co.il`
# this way. Two things follow from it, and nothing else does:
#   · a mailbox may be created at one of these domains (mailboxd's guard compares against this list
#     instead of against MAIL_DOMAIN alone), and mailserver-init keeps such an account instead of
#     deleting it as a previous tenant's on the next bring-up;
#   · a profile declared in apps/mail/app.json with a `domain` field is brought up here only when
#     that domain is in this list — the declaration is shared by every office of the platform, and
#     "which domains has THIS machine got an MX for" is a property of the deployment.
# It is NOT a way to receive for a domain whose MX points somewhere else: that would be a mailbox
# that looks live and never receives a message.
MAIL_DOMAINS=
# Postfix's HELO name and the A/MX target. MUST equal the PTR name of MAIL_PUBLIC_IP or receivers
# reject or spam-file the mail. The wildcard A record already resolves it; the PTR is set at the
# VPS provider.
MAIL_FQDN=mail.${DEPLOYMENT_DOMAIN}
# DKIM selector — the label in <selector>._domainkey.<MAIL_DOMAIN>, i.e.
# `<slug>._domainkey.<slug>.digital-office.co.il`. The domain is already per-company, so the
# selector does not have to be; it is anyway, because it makes the zone readable and because a
# company that later brings its OWN domain keeps a name that still says who the key belongs to.
# DECLARED, never defaulted: unset, compose falls back to DEPLOYMENT_NAME while mailsetup.py falls
# back to "mail", and a selector that disagrees with the published record means every message fails
# DKIM with nothing logged.
MAIL_DKIM_SELECTOR=${COMPANY_SLUG}
# The address the world reaches this server at. Left empty, mailsetup auto-detects via OpenDNS,
# which is wrong behind NAT/a load balancer and then reports correct DNS as three failures.
MAIL_PUBLIC_IP=
# WHICH IP PROTOCOL THIS SERVER SENDS FROM. `ipv4` (the default) is a deliverability setting, not a
# networking preference, and leaving it alone is almost always right.
#
# PTR and SPF are facts about ONE address. A dual-stacked VPS has two, the provider ships a default
# IPv6 PTR that names their machine rather than yours, and `v=spf1 mx ~all` authorises only the A
# record unless you also published an AAAA. So every delivery Postfix happens to make over IPv6
# fails forward-confirmed reverse DNS AND SPF — and on IPv6 Gmail REJECTS that outright instead of
# spam-filing it. Which protocol gets used is not ours to decide message by message; Postfix picks
# per remote MX. Mail that "works" on a dual stack is one DNS answer away from not working.
#
# Set to `all` only after BOTH: (1) the IPv6 rDNS at your VPS provider answers with MAIL_FQDN, and
# (2) the SPF record covers the v6 address (`ip6:<addr>`, or an AAAA that `mx`/`a` expands to).
# The mail setup checklist then grows two rows that verify exactly those two, so you are not taking
# your own word for it. Also set MAIL_PUBLIC_IP6 so it checks the right address.
MAIL_INET_PROTOCOLS=ipv4
MAIL_PUBLIC_IP6=
# Spam filtering. 1 turns on BOTH Amavis and SpamAssassin — they are one chain, not two features:
# in docker-mailserver SpamAssassin is a Perl module Amavis loads, so SpamAssassin without Amavis
# scans nothing at all while reading as enabled. Costs ~200-300 MB RSS in the mailserver container;
# leave 0 on a laptop or in CI. Spam is tagged and filed to Junk, never bounced or discarded.
MAIL_ENABLE_SPAM=0
# Antivirus. OFF by default and that is a memory decision, not a security opinion: ClamAV's
# signature database is over 1 GB resident since 2024, which is more than this whole mail container
# is otherwise allowed. Turn it on only where the host has the RAM to spare, and raise
# MAIL_MEM_LIMIT with it (2560M or more).
MAIL_ENABLE_CLAMAV=0
# Which interface port 25 is published on. 127.0.0.1 (the default) means NO MAIL FROM THE INTERNET
# EVER ARRIVES — and no health check can detect that, because every probe runs inside the network.
# A public deployment: 0.0.0.0.
MAIL_BIND=127.0.0.1
# Inbound STARTTLS on 25, for a public deployment (DGO-87). `letsencrypt` with MAIL_ACME_JSON = the
# absolute path of Traefik's store (<checkout>/platform-base/traefik/config/acme.json), which already
# holds the certificate for MAIL_FQDN because the mail UI is served at that host. Set both, or neither:
# TLS without a store stops the mail server at start. The compose network's clients see the same EHLO
# as without it, and Dovecot keeps its plaintext login for mailapi (mailserver-init).
MAIL_SSL_TYPE=
MAIL_ACME_JSON=
# The mailboxes on this server. LOCALMAIL_USER is the PRIMARY and stays a scalar — it is the one
# account mailapi authenticates as. LOCALMAIL_EXTRA_USERS is every mailbox that exists only to
# RECEIVE (a per-company address, a role address): comma- or space-separated, each entry `name`
# (qualified with MAIL_DOMAIN), a full `name@domain`, or `name:password` to give it one of its own.
# mailserver-init provisions them create-only, so re-running never rewrites a password.
#
# ── this variable vs. the mail UI's mailbox screen ────────────────────────────────────────────
# Adding a person to the company is done from the UI (מייל → חשבונות → תיבות דואר בדומיין), which
# writes the account through `mailboxd` — the one process with the mail config volume mounted
# read-write. That needs no DNS and no restart, because the domain's records already cover every
# address at it, and it is the answer for "user2 joined the company on a Tuesday".
#
# This variable is for the mailboxes that must exist on ANY machine that stages this repo: a role
# address the automations send to, a postmaster alias, anything a workflow hard-codes. The
# difference is not convenience, it is survival — a UI-created mailbox lives in the mail_config
# VOLUME, so it is gone the moment the volume is, while an address listed here is re-provisioned by
# mailserver-init on the next bring-up anywhere.
#
# What is NOT supported either way is appending to postfix-accounts.cf over ssh: that account is
# invisible to the repo, invisible to the UI's list, and cannot be reproduced on a second
# deployment. Both paths above exist so nobody ever needs to.
#
# The PRIMARY is the company address: admin@<MAIL_DOMAIN> = admin@<slug>.digital-office.co.il.
# The company lives in the DOMAIN, so the local part is the plain role name. Both halves are the
# same slug, so `console.example.…` and `admin@example.…` cannot drift apart.
LOCALMAIL_USER=admin
# The primary mailbox's password (apps/mail/mailapi/local_app.py reads it; apps/mail/
# connections.override.yml blanks it so the vault's copy wins in that profile). Generate with:
# openssl rand -hex 16
# minted per office by scripts/env-secrets.py: 48 random hex characters
LOCALMAIL_PW=
LOCALMAIL_EXTRA_USERS=
# Addresses delivered to a mailbox (DGO-87): `alias:target`, comma- or space-separated, either side a
# bare name (qualified with MAIL_DOMAIN) or a full address at a domain this server serves; the same
# alias twice has two targets. An alias that is also a mailbox keeps its own copy. Example, the
# company's own domain into the primary: admin@<company domain>:admin hello@<company domain>:admin
LOCALMAIL_ALIASES=


# inbox service. LOCAL-FIRST by default: a clean install serves the built-in local mailbox
# (Postfix/Dovecot, the `mailserver` service) with zero config, so the mail service comes up
# HEALTHY out of the box. A real mailbox
# is connected THROUGH the connections UI (which overrides this), or by setting GMAIL_IMAP_MODE=gmail
# + a real app password below. Left at the placeholder, mode=gmail would fail auth and report
# unhealthy on first boot — so the shipped default must be local.
GMAIL_IMAP_MODE=local
# ── TWO DEAD KNOBS, declared so this file matches what .env carries ──────────────────────────────
# ORPHANS: nothing in apps/, platform-base/ or scripts/ READS either one. They are the remains of the
# pre-2026-07 "pick the backend by env" toggle, closed STALE in
# issues/archive/gmail-backend-toggle-via-env.yaml: the mail app now chooses its backend per
# connection (apps/mail/mailapi/adapters.py) and indox reaches drive as a connection. The only
# remaining writer is scripts/ci-env.sh, which still sets both for CI. They retire by deleting these
# two lines together with the two in .env — an owner's item, not a config change.
DRIVE_BACKEND=
GMAIL_BACKEND=
# app-password IMAP (no OAuth/Gmail-API quota) — only used when GMAIL_IMAP_MODE=gmail.
# Capture the app password per context/private/docs/gmail-onboardin-imap-stmp.md; HOST/PORT default to
# imap.gmail.com:993.
GMAIL_IMAP_USER=person3@example.com
GMAIL_IMAP_APP_PW=
# GMAIL_IMAP_HOST=imap.gmail.com
# GMAIL_IMAP_PORT=993


# Redis configuration
REDIS_HOST=redis.${DEPLOYMENT_DOMAIN}
REDIS_PORT=6379
# minted per office by scripts/env-secrets.py: 48 random hex characters
REDIS_PASSWORD=



REDISINSIGHT_BASE_URL=redisinsight.${DEPLOYMENT_DOMAIN}


# Ollama configuration
OLLAMA_BASE_URL=ollama.${DEPLOYMENT_DOMAIN}
# In-network URL for n8n->ollama ('Ollama account' cred). Deploy ollama or point elsewhere.
OLLAMA_INTERNAL_URL=http://ollama:11434
# One model in memory, one slot. Each slot holds its own context; a machine with memory to spare
# sets 2, so the session-title request does not replace the conversation's cached prompt.
OLLAMA_NUM_PARALLEL=1
OLLAMA_MAX_LOADED_MODELS=1
# The models this office's Ollama holds: pulled by the app itself on start (apps/ollama, DGO-825).
# Each one that can call tools appears in the office agent's model picker.
OLLAMA_PULL=
OLLAMA_CONTEXT_LENGTH=32768
OLLAMA_KEEP_ALIVE=10m
# 1 only on a machine that runs nothing but its models: a negative OLLAMA_KEEP_ALIVE (a model held for ever) is
# then meant, and render does not warn about it (apps/ollama app.json resources.forever, DGO-1848).
OLLAMA_DEDICATED=
# The Ollama release this office BUILDS (apps/ollama/Dockerfile): empty = the Dockerfile's one default. An office
# whose model needs a newer release says it here, and keeps it across every take — never a hand edit of the file.
# It takes effect when the image is built: `dgo run` builds (`up --build`); with DGO_PREBUILT it starts the image
# already there, whatever its version — `docker exec ollama-engine-<office> ollama --version` says which.
OLLAMA_VERSION=
# Its caps (default 1.5 cores, 6G). Ollama takes OLLAMA_MEMORY for the memory of the machine and loads whatever fits
# it, so the number must stay BELOW what the host really has available beside the office's other work (`free -m`),
# and is read again when the office grows: a cap above that starves the whole host, not the container (DGO-2198).
# A machine that is there for its models: every core, most of its memory, a disk of its own.
# OLLAMA_CPUS=4.0
# OLLAMA_MEMORY=11G
# OLLAMA_MODELS_DIR=/mnt/dgo-data/dgo/ollama
# Its GPU, through Vulkan (AMD or Intel; /sys/class/drm/renderD*/device/vendor says which node):
# OLLAMA_GPU_DEVICE=/dev/dri/renderD129

# The Android emulator (apps/android-emulator; on the Dell). Its GPU is found by the app itself at bring-up
# (hooks/prepare writes ANDROID_EMULATOR_GPU_DEVICE: a render node with a vendor, Intel's first, never Ollama's);
# unset, the phone draws on the CPU. `off` keeps it on the CPU whatever the machine has (DGO-2871).
# ANDROID_EMULATOR_GPU_DEVICE=/dev/dri/renderD128
# ANDROID_EMULATOR_GPU=auto
# The cores the CPU budget may not scale it below (gate G65's x-cpu-floor; default 2, its one physical core), the
# guest's memory and /data, the minutes nobody used it before it stops itself (0: never), another KVM node:
# ANDROID_EMULATOR_CPU_FLOOR=2
# ANDROID_EMULATOR_MEMORY_MB=3072
# ANDROID_EMULATOR_PARTITION_MB=8192
# ANDROID_EMULATOR_IDLE_STOP_MIN=20
# ANDROID_KVM_DEVICE=/dev/kvm
# The numbers `./dgo android-emulator phone call` may dial (comma-separated; DGO-3244). Unset: the emulator's own
# numbers only — the same verb will drive a real phone, where a wrong number is a real call:
# ANDROID_PHONE_ALLOW=5554,5556

# WB Fence CPQ (apps/wb-cpq, EXW's office — DGO-2366): the CPQ image built on this machine from EXW's own source and
# never pulled — required where the app is enabled (`wb-fence-cpq:latest` as the move builds it; another tag rolls back).
# WB_CPQ_IMAGE=wb-fence-cpq:latest

# WhatsApp Evolution API
WHSP2_EVOLUTION_BASE_URL=whsp2-evo.${DEPLOYMENT_DOMAIN}
WHSP2_APP_BASE_URL=whsp2.${DEPLOYMENT_DOMAIN}


# Plane MCP Server (internal only - used by LibreChat)
# NOT the same thing as PROJECT_PLN_BASE_URL (the bottom of this file): this is Plane CLOUD's API
# root, that is the origin of the self-hosted instance. A blanket rename of one to the other fed the
# cloud URL into the app as its own public origin — WEB_URL became "https://https://api.plane.so"
# and CORS_ALLOWED_ORIGINS was rejected by Django with corsheaders.E014.
PLANE_WORKSPACE_SLUG=your-workspace-slug
PLANE_BASE_URL=https://api.plane.so

# SearXNG (self-hosted web search - no external API keys needed)
SEARXNG_INSTANCE_URL=http://searxng-bina-deployment:8080

# Firecrawl (self-hosted web scraper - no external API keys needed)
FIRECRAWL_API_URL=http://firecrawl-api-bina-deployment:3002
FIRECRAWL_VERSION=v1

# General configuration
# TZ=Asia/Jerusalem   # optional: default is the HOST machine timezone

# Balance Sheet Webhook Auth (N8N "Incoming Documents" credential)
BS_WEBHOOK_USER=admin
# minted per office by scripts/env-secrets.py: 48 random hex characters
BS_WEBHOOK_PASS=
# Who may reach this office's databases (n8n's postgres, redis) through the edge's TCP entrypoints, comma-separated
# addresses or CIDRs. A fresh office admits NOBODY from outside (0.4 v040-123: the template used to ship six real
# addresses of ours, so every client office «allowed» them): 127.0.0.1/32 is a valid list that matches NO client at
# all — an empty one would leave traefik's allow-list invalid — since the edge judges the socket's peer, and a client
# on this same machine or on its docker network arrives from the bridge gateway (172.x.0.1), not from 127.0.0.1. An
# office that needs it names those addresses here. Existing offices keep their own value (the merge adds keys only).
DBS_ALLOWED_IPS=127.0.0.1/32

# ChatBase - Multi-account WhatsApp chat management
CHATBASE_BASE_URL=chatbase.${DEPLOYMENT_DOMAIN}
CHATBASE_USERNAME=admin
CHATBASE_ADMINS=
CHATBASE_DAILY_MESSAGE_LIMIT=100

# LibreChat Configuration
LIBRECHAT_BASE_URL=librechat.${DEPLOYMENT_DOMAIN}
LIBRECHAT_ALLOW_REGISTRATION=false
OPENAI_API_KEY=

# Task Runner Auth Token (production external mode)
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
N8N_RUNNERS_AUTH_TOKEN=

# GlitchTip error tracking configuration
GLITCHTIP_BASE_URL=glitchtip.${DEPLOYMENT_DOMAIN}
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
GLITCHTIP_SECRET_KEY=
# Generate with: openssl rand -hex 16
# minted per office by scripts/env-secrets.py: 48 random hex characters
GLITCHTIP_DB_PASSWORD=
# SMTP format: smtp://user:password@smtp.example.com:587
GLITCHTIP_EMAIL_URL=consolemail://
# Derived like every other address on this deployment. It used to be a literal
# person4@example.com, which is how the LIVE .env ended up sending alert mail
# from a domain the deployment no longer serves while DEPLOYMENT_DOMAIN said something else.
GLITCHTIP_FROM_EMAIL=noreply@${DEPLOYMENT_DOMAIN}
GLITCHTIP_MAX_EVENT_LIFE_DAYS=90
GLITCHTIP_ENABLE_REGISTRATION=false
GLITCHTIP_ENABLE_ORG_CREATION=false
# Declarative bootstrap (scripts/glitchtip-push): admin user + org + projects with
# DETERMINISTIC DSNs are auto-created on bring-up. Set the *_SENTRY_DSN above from the
# DSNs it prints (they're stable across `down -v` — derived from GLITCHTIP_SECRET_KEY).
GLITCHTIP_ADMIN_EMAIL=person5@example.com
# empty on purpose: `dgo glitchtip push` mints one into .env on first provisioning (DGO-980 —
# the literal that stood here was published with this file)
GLITCHTIP_ADMIN_PASSWORD=
GLITCHTIP_ORG_NAME=${BUSINESS_NAME}
# The org's URL slug — what the alerts poller (`notifications`) puts in every GlitchTip API path.
# It was never declared here, so BOTH consumers fell through to a literal `example`
# (platform-base/notifications/docker-compose.yml and app.py): any other company's deployment
# polled an org that does not exist, got 404, and showed an empty — not failing — alerts screen.
# Same slug as everything else, so the org GlitchTip creates and the org we poll cannot diverge.
GLITCHTIP_ORG_SLUG=${COMPANY_SLUG}


# Authentik (Auth Service) configuration
AUTHENTIK_BASE_URL=auth.${DEPLOYMENT_DOMAIN}
# LOCAL-PARITY toggle: make the embedded outpost redirect *.localhost forward-auth
# to a locally-reachable, same-instance auth host. On a LOCAL dev box uncomment:
#   AUTH_EXTERNAL_URL=auth.localhost
#   AUTH_PROTOCOL=http
# On the VPS / any public deploy, LEAVE BOTH UNSET — they default to
# https://${AUTHENTIK_BASE_URL}, so prod is unchanged. (Never copy a local .env to prod.)
# They ARE declared below, at exactly the value that fallback derives (authentik's compose default is
# `${AUTH_EXTERNAL_URL:-${AUTHENTIK_BASE_URL:-auth.<domain>}}` and `${AUTH_PROTOCOL:-https}`), for two
# reasons: this office sets both, and env-drift-lint.py WATCHES them by name — a stale
# AUTH_EXTERNAL_URL is what sent SSO to the wrong authentik with nothing changed (2026-08-24).
# A LOCAL box overrides both per the note above; a public deploy changes neither.
AUTH_EXTERNAL_URL=auth.${DEPLOYMENT_DOMAIN}
AUTH_PROTOCOL=https
# forward-auth (platform-base/forward-auth, DGO-1090): the identity service in Go that replaced
# authentik (gone from the product since DGO-3309).
FORWARD_AUTH_BASE_URL=signin.${DEPLOYMENT_DOMAIN}
# Its cookie signing key: hex, 32 bytes or more (scripts/ci-env.sh writes one). Empty: it refuses to start.
# minted per office by scripts/env-secrets.py: 96 random hex characters
FORWARD_AUTH_SECRET=
# Which identity service the edge asks: forward-auth (a fresh office, since release 0.3.0 — the one
# platform.state.default.yaml and platform.state.core.yaml enable) or authentik (an office installed
# before it, until its own switch). platform-base/traefik/config/authentik-forwardauth.yaml switches on
# it, and the office's state must enable the same one. An office's .env WITHOUT this line is an
# authentik office (traefik's compose default), so dgo-extend never appends it to one (converge.py).
DGO_IDENTITY=forward-auth
# Generate with: openssl rand -hex 50   (hex — NO line wraps, NO special chars)
# ⚠️ Do NOT use `openssl rand -base64 60`: it WRAPS its output at column 64, and that
# wrap-newline (a stray \r on Windows) gets captured INTO the value. A CR mid-key makes
# authentik's embedded outpost send an invalid Authorization header → it loads zero
# providers → every Authentik-gated app (browser42.localhost, machine.localhost, …)
# returns "Not Found" (forward-auth 404). If you must use base64, strip newlines:
#   openssl rand -base64 60 | tr -d '\n'
# minted per office by scripts/env-secrets.py: 96 random hex characters
AUTHENTIK_SECRET_KEY=
# Generate with: openssl rand -hex 16
# minted per office by scripts/env-secrets.py: 48 random hex characters
AUTHENTIK_POSTGRES_PASSWORD=
# Initial admin credentials (only used on first start)
AUTHENTIK_BOOTSTRAP_USER=akadmin
# minted per office by scripts/env-secrets.py: a mixed-case password
AUTHENTIK_BOOTSTRAP_PASSWORD=
AUTHENTIK_BOOTSTRAP_EMAIL=admin@${DEPLOYMENT_DOMAIN}
# Bootstrap API token (auto-creates on first start, used by Homepage widget)
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
AUTHENTIK_BOOTSTRAP_TOKEN=
# Google OAuth (configure in Authentik admin after first login)
# https://console.cloud.google.com/apis/credentials
GOOGLE_OAUTH_CLIENT_ID=
GOOGLE_OAUTH_CLIENT_SECRET=


# Homepage (Dashboard) configuration

# Machine dashboard
MACHINE_BASE_URL=machine.${DEPLOYMENT_DOMAIN}
# Comma-separated allow-list of the machine's cleanups. docker_prune_keep_rollback (what nothing uses, each app's
# newest rollback tag kept: `dgo machine prune`) is on without being listed; `-docker_prune_keep_rollback` turns it
# off. Empty: that one only (DGO-2874).
MACHINE_CLEANUP_ALLOWED_ACTIONS=
# Which of the storage index's actions `POST /api/storage/apply` may run (DGO-4073): storage-rules.yaml's defaults
# (image_remove, build_cache_prune, container_tmp_clean, dir_remove, volume_remove, sessions_archive), then each `id`
# here turns one on and each `-id` off — e.g. `-dir_remove`. It holds through the link too. Empty: the defaults.
MACHINE_STORAGE_ACTIONS=

# Security («אבטחה», platform-base/security): who reaches the office and what it calls, with a built-in
# fail2ban. Behind the office's sign-in like every app.
SECURITY_BASE_URL=security.${DEPLOYMENT_DOMAIN}
# GeoIP for the address maps: city (≈145 MB, DB-IP lite) | country (≈18 MB) | off
SECURITY_GEO=city
# 1 = a LINKED office may change bans and lists here (default: read-only over a link)
SECURITY_REMOTE_CONTROL=0
# a laptop office runs inside a VM whose gateway is the VM's NAT: name the LAN router here to see it
SECURITY_ROUTER_HINTS=
# what THIS office sends out on purpose beyond platform-base/security/egress.yaml (DGO-1561), marked declared:
#   "app=pattern pattern; app=pattern" — e.g. "@host=api.anthropic.com claude.ai" for a Claude CLI on the host
SECURITY_EGRESS_EXTRA=
# Closed to strangers (PUT /api/closed — the kernel fence harvested from Exampleu's office, 0.4 v040-102): while
# closed, every address of these countries (ISO codes, comma separated) still reaches the office. Empty = only
# what signed in within 30 days, the linked offices and what the owner allowed. Exampleu's office sets IL.
SECURITY_CLOSED_COUNTRIES=
# ports everyone still reaches while closed. Empty = MEASURED: 80 opens by itself while the edge answers port 80
# with nothing but the 308 to https (a server office with https-redirect), so Let's Encrypt validates new apps and
# renews; elsewhere 80 serves apps in cleartext and stays shut (DGO-3523). A list wins; `none` = nothing at all.
SECURITY_CLOSED_OPEN_PORTS=
# the day's account of the door (digest.py): HH:MM in SECURITY_DIGEST_TZ (SECURITY_DIGEST_HOUR=20, a whole hour,
# is Exampleu's form and wins when set)
SECURITY_DIGEST_AT=07:30
# the office's clock for it; empty = TZ when TZ names a place (not UTC), else Asia/Jerusalem
SECURITY_DIGEST_TZ=
# the control group's Telegram bot: its token's home is the slot «security-telegram-bot-token» in «חיבורים ומפתחות»
# (not this file). SECURITY_TELEGRAM_CHAT pins the group; otherwise a group says /pair <code> to bind.
SECURITY_TELEGRAM_CHAT=

# browser42 — stealth browser + Playwright MCP + live view
BROWSER42_BASE_URL=browser42.${DEPLOYMENT_DOMAIN}
# CPU ceiling for the shared Chromium. Host-dependent, so it is env-driven: docker REFUSES to
# create a container whose cpu limit exceeds the engine's core count, and that single refusal
# aborts the whole app rather than warning — "range of CPUs is from 0.01 to 4.00, as there are
# only 4 CPUs available" — leaving a successful build and zero containers. 6 is a ceiling, not a
# reservation: keep it on a big host, and `dgo run`/`dgo up` lowers it to the host's core count
# via `dgo_clamp_cpus_to_host` (it rewrites `*_CPUS=` keys in .env, which is why this one is a
# key and not a literal).
BROWSER42_CPUS=6
# How many tabs the shared office browser holds (the anchor page + task tabs). One sign-in tab per
# service needs more than the default; each tab costs memory inside the 3 GB the browser is given
# (BROWSER42_MEMORY).
BROWSER42_MAX_TABS=6
# The same rule for n8n's database, which was the LAST literal CPU ceiling on the platform: as a
# literal it could not be sized by a profile nor lowered by a host, so `dgo run` aborted the whole
# bring-up on a 2-core machine ("range of CPUs is from 0.01 to 2.00") — measured 2026-09-30 when an
# office was converged onto a 2-core server. 3 is a ceiling, not a reservation.
N8N_DB_CPUS=3
# Size of the virtual desktop Chromium renders into. It is not a cosmetic knob: the container has
# no GPU (--ozone-platform=x11 + software rasterization), so every pixel is composited on the CPU
# and then VNC-encoded — the cost scales with the pixel count even when nobody is watching. 1280x800
# is 44% of 1920x1080. A human opening /view loses nothing: noVNC runs with resize=remote and
# re-negotiates the desktop to the viewer's own window.
BROWSER42_SCREEN_WIDTH=1280
BROWSER42_SCREEN_HEIGHT=800
# Idle sleep: after this many seconds with no agent verb, no /view session, no tab change and no
# live task, Chrome exits gracefully (session, cookies and logins stay in the profile) and nothing
# relaunches it until the next use — an idle headed Chromium otherwise holds ~75% of a core and,
# under load, crash-restarts itself (measured 2026-09-30). The next MCP call, `dgo b42` verb or
# /view visit wakes it and --restore-last-session brings the tabs back. Runtime override:
# `dgo b42 sleep after <seconds>` (data/browser42/settings.json). 0 = never sleep.
BROWSER42_IDLE_SLEEP_S=120

# azaria's agent.v1 adapter (context/dgo/agent-contract.md): where the docker host publishes it. Loopback
# only by default — `dgo agent` reaches it on 127.0.0.1 from Linux, WSL and the macOS engine alike.
AZARIA_AGENT_BIND=127.0.0.1
AZARIA_AGENT_PORT=3081
# Whose Azaria the people of «סקיי סיטי» are (apps/skycity): empty, this DGO's; a linked DGO's id, that one's — the world then
# runs here and shows the conversations there, with the key that DGO handed over the link (DGO-4560).
SKYCITY_AGENT_OFFICE=
# The name on the board over its entrance («… DGO»); empty, BUSINESS_NAME.
SKYCITY_NAME=
# the hour on its wall, when the machine it runs on keeps another one (a laptop on UTC): Asia/Jerusalem; empty, the DGO's own zone
SKYCITY_ZONE=
# noVNC password — OPTIONAL extra factor. Leave EMPTY (default) to disable VNC auth:
# access is already gated by Authentik at the edge. Set a strong value to require it.
BROWSER42_VNC_PASSWORD=
# Bearer token required on /mcp. REQUIRED — generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
BROWSER42_MCP_TOKEN=
# examplem-io (Examplem's books): the bearer token a service (its n8n flow, an employee's home) calls its API with; its own
# CLI needs none (loopback inside its container). Empty = only the CLI answers.
# minted per office by scripts/env-secrets.py: 64 random hex characters
EXAMPLEM_API_TOKEN=
# assets («נכסים», the group's property records): the bearer token a service calls its API with; its own CLI needs
# none (loopback inside its container). Empty = only the CLI answers.
# minted per office by scripts/env-secrets.py: 64 random hex characters
ASSETS_API_TOKEN=
# loans («הלוואות», the group's loans and investments): the bearer token a service calls its API with; its own CLI
# needs none (loopback inside its container). Empty = only the CLI answers.
# minted per office by scripts/env-secrets.py: 64 random hex characters
LOANS_API_TOKEN=
# azaria-instant («עזריה ברגע»): the bearer token Azaria's server asks it with, and «חיפוש» reads what it knows with.
# minted per office by scripts/env-secrets.py: 64 random hex characters
AZARIA_INSTANT_TOKEN=
# Its models' graphics card (the part azaria-instant-engine): under Windows' WSL both lines as written, on a Linux machine
# the first alone, as /dev/dri/renderD128. Empty = a quarter of the processor.
# AZARIA_INSTANT_GPU_DEVICE=/dev/dxg
# AZARIA_INSTANT_GPU_LIBS=/usr/lib/wsl
# calendar («יומן»): the bearer token an app that feeds a calendar of its own (PUT /api/feed/<calendar>) writes with;
# its own CLI needs none (loopback inside its container). Empty = only the CLI and an admin's screen write.
# minted per office by scripts/env-secrets.py: 64 random hex characters
CALENDAR_API_TOKEN=
# product («מוצרים»): the bearer token a service reads the products with — «חיפוש» reads every item with it
# (apps/product/search.json); its own CLI needs none (loopback inside its container). Empty = only the CLI and a
# person signed in to the DGO read, and «חיפוש» finds no product's item.
# minted per office by scripts/env-secrets.py: 64 random hex characters
PRODUCT_API_TOKEN=
# zooz («מטבע זוז», the coin): the linked DGO that keeps the coin's book, by the name `dgo link` says (this DGO then keeps
# its own checked copy of it, signs it, and its wallets are the same wallets). Empty = this DGO keeps the book.
ZOOZ_HOME=
# zoozcoin.com (zooz's public page, DGO-4178), on the DGO that keeps the book: the name it is served at, and the names
# sent on to it. Empty = zoozcoin.com, and www.zoozcoin.com sent on to it.
ZOOZ_SITE_HOST=
ZOOZ_SITE_WWW_HOST=
ZOOZ_ORG_HOST=
ZOOZ_ORG_WWW_HOST=
# its sign-up code: empty = 019's own code by SMS or WhatsApp, through the sms-019 app (its key is that app's slot in
# «סודות»); `simulate` keeps the code in the app and logs it — a throwaway's only, never a live DGO. ZOOZ_SMS_URL: where
# sms-019 answers (empty = http://sms-019:8019). ZOOZ_CARDCOM_SIMULATE=1 answers the card page locally: a throwaway's only.
ZOOZ_CODES=
ZOOZ_SMS_URL=
ZOOZ_CARDCOM_SIMULATE=
# docs-morning-api-client («מורנינג»): which account of morning — sandbox (its trial account; nothing issued there is a real
# document) or production — and who may approve a document on the real one: names, with commas. Empty = nothing is issued
# there. The key itself is a row of «חיבורים ומפתחות», never a line here.
DOCS_MORNING_ENV=sandbox
DOCS_MORNING_APPROVERS=
# accounting («הנהלת חשבונות»): which app issues the business's documents, when more than one here can (./dgo accounting
# issuers names them). Empty = the only one there is.
ACCOUNTING_ISSUER=
# entities («ישויות», everyone the business works with): the bearer token a service — the documents' ledger, a flow —
# calls its API with; its own CLI needs none (loopback inside its container). Empty = only the CLI and an admin's
# screen answer.
# minted per office by scripts/env-secrets.py: 64 random hex characters
ENTITIES_API_TOKEN=
# Debug mode for the Playwright MCP. Set non-empty (e.g. 1) to enable: a full
# per-action session log + Playwright trace are written to data/browser42/output/,
# and verbose MCP logs go to the container's stderr (docker logs). Empty = off.
BROWSER42_DEBUG=
# Passphrase for production/browser42/browser42-state.sh {dump,load,verify}. When set,
# those commands use it automatically (no prompt) so local dump/restore is seamless.
# Per-host secret: stays in this gitignored .env, never travels with the .enc dump.
# For cross-host restore, share it out-of-band and set it in the target host's .env.
BROWSER42_STATE_PASSPHRASE=

# ── קלוד דסקטופ (apps/bina-claude, «בינה קלוד» until DGO-1920): the sign-out alarm (DGO-1430) ───────
# The Claude desktop app lost its claude.ai account on 2026-11-04 07:29 UTC and stayed signed out for
# 48 hours while the manager and the group bot that run in it stood still — and nothing in the office
# said a word. The adapter (apps/bina-claude/adapter/server.mjs) now reads `login()` every 60 s and
# posts ONE notice per episode to «התראות» (source `bina-claude`, source_id
# `signed-out-<epoch the episode began>`, level error), then closes it — the same id, level info, and
# marked read — when the sign-in comes back. BOTH lines reach the owner's group through the relay's own
# rule for this source (apps/dashboard/group-events.json, `bina-claude-signout`, uncapped: a burst of
# other errors must not keep the one line that says the office's agent is stopped out of the group),
# and the relay writes the title and the body but NOT the notice's link field, which is why the address
# is in the body.
# The body says «מאז HH:MM» only when the alarm WATCHED the sign-in the episode follows — a «signed in»
# reading no more than two ticks (120 s) before it; an adapter that starts on an app already signed out,
# or comes back after hours of unreadable readings, says «נמצא מנותק ב-HH:MM» instead, which is what it
# can honestly claim. Either way the DATE joins the hour when it was not today («04.11 09:29»), and the
# closing line is «ההתראה מ-HH:MM נסגרה».
# The address the owner opens «קלוד דסקטופ» at from his phone, as the body gives it: the CONSOLE's own route
# for the tile, `#/m/<alias>.<office>`. Measured today on the HP:
# https://console.staging.digital-office.co.il/#/m/bina-claude.hp-laptop
# (vps1's console lists the tile, its nested host has a valid certificate and answers 302 to vps1's
# sign-in, and behind that gate the app's screen answers 200 from vps1 through the link).
# NOT `/a/bina-claude.hp-laptop/`: that route exists only for a tile that carries a `door`, and this tile
# is `external` (framed on its nested host) — the owner's phone got «unknown_app» from it after the
# sign-in (DGO-1433). Empty (the default) = the words «האריח «קלוד דסקטופ» בקונסול», which is right for an
# office nobody reaches from outside.
BINA_CLAUDE_SIGNIN_LINK=
# How long «signed out» must hold WITHOUT A BREAK before it is announced. The app's start-up flap is
# 1–4 s and a sign-in in progress about a minute; 180 s clears both and still alarms within minutes.
# Seconds, whole — a value that is not a positive number (3m, 0, empty) is refused and logged, and 180
# is used: an unreadable grace used to become NaN, which is no grace at all, and the alarm fired on the
# app's start-up flap after every reboot.
BINA_CLAUDE_SIGNOUT_GRACE_S=180
# Where the notice goes: the office's own notice board (the in-network name of apps/notifications).
BINA_CLAUDE_NOTIFY_URL=http://notifications:8977/api/notifications
# The clock the notice's «מאז HH:MM» is said in. Empty = Asia/Jerusalem, the owner's own — an office
# whose .env sets TZ=Etc/UTC (the HP does) would otherwise name an hour he does not read (DGO-1357).
# A zone the runtime does not know is logged, once, and the hours are said in UTC: never silently.
BINA_CLAUDE_TZ=
# How many turns the office's Claude runs at once (DGO-2126). A turn asked for beyond it — a new conversation's
# first message, or a message to an idle one — waits in the adapter's line, its sender is told «queued» and its
# place, and the line starts it when a turn ends; a turn typed on the app's own screen is counted, never held. The
# HP starved on ten at once (2026-11-20). Empty = 4; 0 = no cap; a whole number up to 64 — anything else is logged
# and 4 is used.
BINA_CLAUDE_MAX_TURNS=

# Feature Validation API
FV_BASE_URL=fv.${DEV_DOMAIN}
FV_SCHEDULE_MINUTES=0
# Generate from n8n UI: Settings → n8n API
# issued by n8n itself on the first push (apps/n8n/hooks/push-app ensure_api_key)
N8N_API_KEY=

N8N_WEBHOOK_USER=cicd
# minted per office by scripts/env-secrets.py: 48 random hex characters
N8N_WEBHOOK_PASS=

# Rocket.Chat
ROCKETCHAT_BASE_URL=rocketchat.${DEPLOYMENT_DOMAIN}

# Supabase (Self-Hosted) configuration
SUPABASE_DB_NAME=postgres
SUPABASE_DB_USER=postgres
# minted per office by scripts/env-secrets.py: 48 random hex characters
SUPABASE_DB_PASSWORD=
SUPABASE_DB_PORT=5433
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
SUPABASE_JWT_SECRET=
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 48 random hex characters
SUPABASE_COOKIE_KEY=
# minted per office by scripts/env-secrets.py: an HS256 JWT, role anon, signed with this office's SUPABASE_JWT_SECRET
SUPABASE_ANON_KEY=
# minted per office by scripts/env-secrets.py: an HS256 JWT, role service_role, signed with this office's SUPABASE_JWT_SECRET
SUPABASE_SERVICE_KEY=
SUPABASE_BASE_URL=supabase.${DEV_DOMAIN}
SUPABASE_STUDIO_BASE_URL=supabase-studio.${DEV_DOMAIN}
# The largest file «קבצים» takes: ONE value, read by drive (DRIVE_MAX_UPLOAD) and by supabase storage
# (FILE_SIZE_LIMIT), so the two never disagree. 2 GiB (DGO-1785): 50 MB refused every meeting video over ~18
# minutes (exu101: 388 MB for 2:13 h). Both stream, so memory does not grow with it; disk does: a file holds about
# twice its size while it is stored (the upload's part, then storage's copy).
SUPABASE_FILE_SIZE_LIMIT=2147483648
# «קבצי המחשב» (apps/drive-host, DGO-2683): the host's main directory, shown in «קבצים» as «התיקייה הראשית» beside
# «תיקיית DGO» (this checkout) — the host user's home that holds the DGO folder, as the host sees it (the HP:
# /mnt/c/Users/<user>). Empty: the home of whoever runs compose ($HOME).
DRIVE_HOST_ROOT=
SUPABASE_STORAGE_BUCKET=default
# The Supabase dashboard (Studio/kong) login password — apps/supabase/app.json declares it, and its
# compose defaults it to CHANGE_ME. Generate with: openssl rand -hex 24
# minted per office by scripts/env-secrets.py: 48 random hex characters
SUPABASE_DASHBOARD_PASSWORD=

# ── incoming-documents (Phase 3) ──────────────────────────────────────
INCOMING_DOCS_ENABLED=true
INCOMING_DOCS_API_PREFIX=/incomingDocuments
INCOMING_DOCS_TOPIC_PREFIX=incoming-documents
INCOMING_DOCS_BASE_URL=incoming-documents.${DEV_DOMAIN}
# Where indox reaches Supabase FROM ITS OWN COMPOSE NETWORK (indox's SUPABASE_BASE_URL). Empty =
# http://kong:8000. It is NOT the public supabase host above: this one never leaves the network.
INCOMING_DOCS_SUPABASE_URL=

# n8n credential lookup (Phase 3.1) — apitools reads + decrypts the
# matching n8n credential at backend init time. Email/name substring
# selects which row to use when several credentials of the same type
# exist (e.g. multiple Google accounts).
N8N_DB_DSN=postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@n8n-postgres:5432/${POSTGRES_DB}
GSHEET_CREDS_EMAIL=your-service-account@example.com
# GSHEET_SA_CREDS_NAME=Document AI Connection  # SA lacks Sheets/Drive perms; using OAuth path
SUPABASE_CREDS_NAME=Supabase account

# --- n8n OAuth client overrides ----------------------------------------
# Injected into n8n via CREDENTIALS_OVERWRITE_DATA (assembled in compose) so the
# stored credentials need only hold OAuth tokens, not the client id/secret.
# Get these from https://console.cloud.google.com/apis/credentials
# NOTE: distinct from GOOGLE_OAUTH_CLIENT_* above (those are reserved for Authentik).
# Shared Google client for Sheets / Drive / Sheets-Trigger nodes
N8N_GOOGLE_OAUTH_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
N8N_GOOGLE_OAUTH_CLIENT_SECRET=
# Gmail client (can be a separate Google project)
N8N_GMAIL_OAUTH_CLIENT_ID=your-gmail-client-id.apps.googleusercontent.com
N8N_GMAIL_OAUTH_CLIENT_SECRET=

# Anthropic API key — used by the proxy for Claude model passthrough.
# When a claude-* model is requested, the proxy forwards directly to Anthropic.
# Set this to a valid Anthropic key to enable Claude models.
ANTHROPIC_API_KEY=

# DeepSeek V4 Pro — used by anthropic-proxy for DeepSeek model routing
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL='https://api.deepseek.com'
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
AGENT_RUNNER_TOKEN=
AGENT_RUNNER_MAX_CONCURRENCY=3
AGENT_RUNNER_TIMEOUT_MS=600000
ANY_CONCURRENCY_BASE_URL=any-concurrency.${DEPLOYMENT_DOMAIN}

# OpenPilot AI Development Platform
AUTOPILOT_BASE_URL=autopilot.${DEV_DOMAIN}

# ── OpenHands AI Coding Platform ─────────────────────────────────────────
OPENHANDS_BASE_URL=openhands.${DEPLOYMENT_DOMAIN}
# The openhands dispatcher's public host (Telegram webhook target + every link its bot sends).
DISPATCH_BASE_URL=dispatch.${DEPLOYMENT_DOMAIN}
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
OPENHANDS_JWT_SECRET=
# Dispatcher bridge (WhatsApp → OpenHands)
# Generate with: openssl rand -hex 32
# minted per office by scripts/env-secrets.py: 64 random hex characters
DISPATCHER_TOKEN=
# Gemini for openhands (the dispatcher's vision, the gateway's gemini/* models, the agent's sandbox). Empty =
# no Gemini. Its own line on purpose: INDOX's GEMINI_API_KEY no longer reaches openhands' environment or turns
# Gemini on there, so a yes for one app is not a yes for the other (DGO-1792). A consent switch, not containment:
# the sandbox still mounts the checkout, this file included. Fill it only on the owner's word.
OPENHANDS_GEMINI_API_KEY=
# OpenAI for the Google Workspace agent's image and audio tools (gDriveMcpAgent01). Empty = those tools answer
# «off» and no file leaves the office: the agent asks the connections service whether THIS key is set before any
# OpenAI node (DGO-1814). Its own line on purpose — the office's OPENAI_API_KEY is not a yes for this agent. Fill
# it only on the owner's word, HERE (n8n's credential is seeded from this file at `dgo n8n push`; a key typed on
# the connections screen opens the gate but never reaches it). Emptying it turns the agent off once connections is
# recreated (`./dgo up connections`): the gate reads that container's environment.
GOOGLE_WORKSPACE_AGENT_OPENAI_API_KEY=

# ── Development Projects ────────────────────────────────────────────────
HELLO_BASE_URL=hello.${DEV_DOMAIN}
CHESS_BASE_URL=chess.${DEV_DOMAIN}
TELEGRAM_BOT_TOKEN=
# errorHandler01's Telegram alert branch (n8n). Gated OFF by default: `apps/n8n/hooks/push`
# (gate_telegram_notifier) only enables the node when this is exactly "true" AND TELEGRAM_BOT_TOKEN
# above is set to a real token (not empty, not this placeholder) — either condition failing leaves
# the branch disabled so the handler cannot fail on its own notifier.
ERROR_NOTIFY_TELEGRAM=false
# glitchtipReporter01's HTTP send to GlitchTip. Same gate shape as ERROR_NOTIFY_TELEGRAM above:
# `apps/n8n/hooks/push` (gate_glitchtip_reporter) only enables the send when this is
# exactly "true" AND N8N_SENTRY_DSN is set AND the ingest host answers from inside n8n. Anything
# else writes REPORTING_ENABLED=false into the reporter's GEN:REPORT_GATE block, so the execution
# records a visible `__report_skipped` with the reason instead of attempting a doomed POST.
# Default false: on 2026-08-06 a stopped glitchtip turned every error into a reporter failure,
# which (via a stale exclusion id in step 3b) re-entered errorHandler01 and span a ~1,200/hour
# reporter<->handler cycle that was 93% of the entire error board. Independently of this flag the
# reporter can no longer EMIT an error at all — HTTP Request has onError=continueErrorOutput into
# a "Sink Unreachable (suppressed)" node — but leaving the send off when there is no sink keeps
# the noise out of the execution list too.
ERROR_REPORT_GLITCHTIP=false
# ciHelloWebhook01's probe webhook (/webhook/ci-hello, basic auth). DGO-1574: the blueprint ships it
# `active: false` and `apps/n8n/hooks/push` (gate_ci_hello) activates it ONLY (a) on a CI runner —
# GITHUB_ACTIONS or CI in the pushing shell — or (b) when this is exactly "true". A DEPLOYMENT_NAME of
# `ci` is NOT evidence on its own: scripts/ci-env.sh writes that name for any machine that runs it,
# including a laptop and a throwaway fresh-machine check, and activating the probe there is the defect
# this flag closes. Turn it on in an office where you want to run scripts/ci-verify.sh by hand and keep
# its end-to-end "a trigger really registers and answers" proof.
CI_HELLO_ENABLED=false

# examplek-clone2 static site
EXAMPLEK_CLONE2_BASE_URL=examplek-clone2.${DEV_DOMAIN}
GEMINI_API_KEY=

# --- n8n adjacent-automation creds (env-managed via blueprint credential_overrides) ---
# MCP_AUTH_TOKEN: CHANGE_ME token for the n8n MCP Server Triggers (generate: openssl rand -hex 24)
# minted per office by scripts/env-secrets.py: 48 random hex characters
MCP_AUTH_TOKEN=
# Priority ERP basic-auth (httpBasicAuth creds). Leave blank if not using Priority.
PRIORITY_USER=
PRIORITY_PASS=
PRIORITY_TEST_USER=
PRIORITY_TEST_PASS=
# Document AI service account (googleApi cred). privateKey single-line with 
 escapes.
DOCUMENT_AI_SA_EMAIL=
DOCUMENT_AI_SA_PRIVATE_KEY=

# --- aligned with .env (dgo verify dependencies parity) ---
GOOGLE_VISION_API_KEY=
SETTINGS_AUTH_USER=settings
# minted per office by scripts/env-secrets.py: 48 random hex characters
SETTINGS_AUTH_PASS=
# Optional: override OAuth redirect base for local n8n creds (e.g. http://127.0.0.1:5678). Blank=use N8N_BASE_URL.
N8N_OAUTH_BASE=
# THE SCHEME n8n ITSELF ADVERTISES (editor base URL, webhook URL, the push-origin header). It is
# correct as `https` for any real DEPLOYMENT_DOMAIN, and WRONG on a `DEPLOYMENT_DOMAIN=localhost`
# deployment: traefik serves `*.localhost` on the plain `web` entrypoint and ACME cannot issue a
# certificate for a `.localhost` name, so nothing is listening on 443 there.
#
# ==> ON A LOCALHOST DEPLOYMENT, SET THIS TO `http`. <==
#
# Six places default to `${N8N_PROTOCOL:-https}` (apps/n8n/docker-compose.yml ×5,
# apps/any-concurrency/docker-compose.yml ×1) and compose cannot branch on the host, so
# this single line is what makes them right. The one symptom it used to produce that reached a
# user — any-concurrency's "open in n8n" deep link emitting https:// for n8n.localhost — no longer
# depends on it: that builder now derives the scheme from the host family itself
# (`_public_n8n_url()` in apps/any-concurrency/app.py, and `_public_url()` in
# platform-base/connections/app.py for the same class of "open app" link). n8n's OWN advertised
# URLs still follow this variable.
N8N_PROTOCOL=https

# apitools OCR engine: local (Tesseract) avoids Google Vision billing
OCR_ENGINE=local

# ── Integration-API backends ──
# indox api (data): supabase ONLY — google sheets is fully legacy (the old
# INDOX_DATA_BACKEND toggle is gone; indoxApiRouter01 talks only to supabase).
#
# DRIVE_BACKEND / GMAIL_BACKEND were removed here (contract §4). driveApi01 / gmailApiRouter01 call
# the drive (:8975) and mail (:8970) services unconditionally and hold no Google credential. Which
# account an op runs on is now the SERVICE's active connection — pick it in the drive/mail UI (or
# POST /connections/select); GET /readyz names the one that is actually live. It is a per-deployment
# choice made against the real account, not a constant baked into a workflow at push time.

# ── Business-document legal layer (apitools doc_data) ──
# Digital signature (מסמך ממוחשב): default = dev self-signed (NON-CERTIFIED).
# For a LEGAL original, supply a CA-issued cert and attest it:
#   SIGN_CERT_P12=/run/secrets/signer.p12
#   SIGN_CERT_PASSWORD=...
#   SIGN_CERT_CERTIFIED=true
# Allocation number (חשבוניות ישראל / SHAAM): stub (dev) | live (real ITA API).
ALLOCATION_BACKEND=stub
#ITA_ALLOCATION_URL=https://...
#ITA_ALLOCATION_TOKEN=...
TRUST_EDGE_AUTH=true

# The chat relay's own signing key (32-byte hex, == openssl rand -hex 32). Auto-minted by
# connections when absent; set it here to pin one. Stable across restarts by design.
# minted per office by scripts/env-secrets.py: 64 random hex characters
CHAT_RELAY_KEY=

# The three secrets this app carries its own services with. REQUIRED (`:?` in its compose):
# the shipped defaults used to be the word "plane". Generated on a fresh machine by
# scripts/ci-env.sh; rotate them while the instance is empty — that means recreating
# plane-db and plane-mq, which are the only places these are stored.
# minted per office by scripts/env-secrets.py: 48 random hex characters
PLANE_DB_PASSWORD=
# PLANE_MQ_PASSWORD is gone with RabbitMQ: Celery brokers on plane-redis now
# (apps/project-pln/patches/redis-broker.py). A leftover key in an existing .env is simply ignored.
# minted per office by scripts/env-secrets.py: 48 random hex characters
PLANE_S3_SECRET_KEY=

# The OWNER's login for this Plane. Plane ships no bootstrap: without these, a fresh instance
# refuses every sign-in until somebody fills in the instance-admin form under /god-mode/ and then
# creates a workspace by hand. apps/project-pln/hooks/onboard applies bootstrap.yaml instead
# (declarative, idempotent, and it runs on every `dgo run`), and signs the owner in with these.
#
# The email defaults to N8N_OWNER_EMAIL — the same human everywhere in this office. The PASSWORD is
# deliberately NOT inherited from n8n (that would copy a secret into a second product's database for
# no gain): leave it empty and the hook mints one INTO THIS FILE on first use, never printing it.
# Set it by hand only while the instance is still empty, and then run ./dgo run.
PLANE_OWNER_EMAIL=
PLANE_OWNER_PASSWORD=
PLANE_OWNER_FIRSTNAME=
PLANE_OWNER_LASTNAME=
# One-off hand-over, for an instance that already has an administrator and should belong to someone
# else: name that person in PLANE_OWNER_EMAIL, set this to 1, and run ./dgo project-pln onboard.
# Without it the hook refuses to add or replace an owner — releasing an administrator is not a
# decision a bring-up may reach on its own. The old admin row is soft-deleted (running again with
# its address puts it back) and the hand-over is named in the hook's output.
PLANE_OWNER_TAKE_OVER=

# ── Plane (apps/project-pln) ────────────────────────────────────────────────────────────────────
# The public origin exactly as the browser spells it (see apps/project-pln/README.md). Plane's
# WEB_URL, CORS_ALLOWED_ORIGINS and its attachment URLs all hang off these two values.
PROJECT_PLN_BASE_URL=plane.${DEPLOYMENT_DOMAIN}
# The scheme a browser reaches THIS office on — the office's own, never a constant. It said `https`
# here, so an office on `http://…localhost` (every laptop) brought Plane up advertising
# https://plane.localhost: a sign-in that redirects to a host nothing serves (hp-laptop, 2026-10-05).
PROJECT_PLN_PROTOCOL=${AUTH_PROTOCOL}
# The FULL browser origin (scheme + port), for Plane's own WEB_URL/CORS — ONLY when it is not
# `<PROJECT_PLN_PROTOCOL>://<PROJECT_PLN_BASE_URL>`, which is what the app derives when this is
# empty (and which already carries the port on an engine whose edge is not on 80/443).
PROJECT_PLN_PUBLIC_URL=

# ── Video meetings (apps/meet, Jitsi Meet) ──────────────────────────────────────────────────────
# Leave all of these empty: apps/meet/hooks/prepare mints the secrets on first bring-up and, on an
# office with a public domain, publishes the video bridge's UDP port and advertises the meeting
# host's own address (its DNS record). Set one only to override what it derives.
#   MEET_BASE_URL / MEET_START_BASE_URL  the hosts (default meet.<domain>, meet-start.<domain>)
#   MEET_JVB_PORT                        the bridge's UDP media port (default 10000)
#   MEET_JVB_BIND                        where it is published (default loopback; 0.0.0.0 on a domain)
#   MEET_JVB_ADVERTISE_IPS               what the bridge tells browsers (default: the meet host's IPv4)
#   MEET_AUTO_RECORD                     every meeting a host opens is recorded from its start, from
#                                        any client (default 1; 0 = only from the record button)
#   MEET_SILENT_MIC_SECONDS              a microphone that is on and sends nothing this long is told
#                                        to its owner and the room (default 20; 0 = off; DGO-959)
#   MEET_QUIET_INITIATORS                sign-ins whose recordings never reach the transcript
#                                        workflow — test calls (default qa-host)
MEET_JWT_SECRET=
MEET_JICOFO_PASSWORD=
MEET_JVB_PASSWORD=
MEET_JIBRI_XMPP_PASSWORD=
MEET_JIBRI_RECORDER_PASSWORD=
#   MEET_TURN_BASE_URL                   the TURN-over-TLS host (default meet-turn.<domain>, port 443)
MEET_TURN_SECRET=
# ── prebuilt images (DGO-41) ─────────────────────────────────────────────────────────────────────
# Which tag of ghcr.io/bina-solution/digital-office/<app> this deployment pulls when the CI-images
# overlay is applied (`OVERLAYS=platform/profiles/ci-images.yml ./scripts/dc up -d --no-build`).
# `latest` follows the branch; a commit SHA pins exactly what the declaration names. Unset = the
# services are built from source, which stays the default (a GHCR package from a private repo is
# private, and a fresh clone must not depend on reaching it).
IMAGE_TAG=latest

# ── which REMOTE console may frame this office's agent (DGO-30/32) ─────────────────────────────
# A served tile lives on the SERVING office's console as a NESTED host —
# `<alias>.console.<that office's domain>` — and the harness (apps/azaria) refuses every authority
# it was not told about. Name here each office that may show this agent, space-separated and
# port-less; empty means only this office frames it. The compose turns this into DSH_TRUSTED_HOSTS.
# On a `.localhost` edge add the nested host in BOTH spellings — the console frames it with its own
# port when the edge is on :8080 (`externalUrl()`), and the harness matches the authority literally:
# measured 2026-10-05, `Host: bina.macbook.console.localhost` and `…:8080` both answered 403 on
# /api while every request was addressed to the wrong office through the console's origin.
BINA_DS_TRUSTED_HOSTS=

# ── this office's own tunnel listen port (dgo-extend/net.py:local_listen_port) ───────────────────
# Empty = the pair's port (51820). Only the DIALING side may set it: the far end's port is the
# address this office dials (`<peer endpoint>:51820`) and moving it unilaterally is a link that stops
# handshaking with no error anywhere. Set it when the path blackholes the one flow sourced from
# 51820 while every other flow from the same machine crosses — measured 2026-10-04 on the macbook,
# where 51830 handshook in 10 seconds and the link had been dead for 15 hours. See
# context/dgo/connection-status-standard.md §1.
DGO_WG_PORT=
# A LISTENING office (one that another office dials after a screen pairing) declares where it is
# reached: DGO_WG_ENDPOINT is the host/IP the other side dials, DGO_WG_PUBLISH_PORT the UDP port
# `dgo-net` publishes for it, DGO_WG_PUBLISH_BIND=0.0.0.0 turns the publication on (default: loopback,
# i.e. nothing reachable). Set DGO_WG_PORT to the same port. Leave all three empty on an office that
# can only dial (a Mac). The machine's own firewall must allow the UDP port — on Windows that is one
# rule in the Hyper-V firewall, created once by an administrator.
DGO_WG_ENDPOINT=
DGO_WG_PUBLISH_PORT=
DGO_WG_PUBLISH_BIND=
# A LOCAL office (DEPLOYMENT_DOMAIN empty or localhost) does this for itself: on a machine that can
# receive a packet, `dgo run` (apps/dgo-extend/hooks/prepare) fills the three keys above with the
# machine's LAN address and port 51830 and marks them DGO_WG_AUTO=1 — an address it wrote, which it
# also follows when the lease moves. DGO_WG_AUTO=0 is yours to write: "this office only dials".
# An address YOU declared (no DGO_WG_AUTO=1 beside it) is never rewritten, and a public server is
# never made dialable by default.
DGO_WG_AUTO=
# Written by the same hook, never by hand: WHY this machine cannot be dialed, where it cannot —
# `wsl-nat` (Windows whose WSL is not in mirrored networking) or `engine-guest` (the macOS engine).
# The office's screen turns it into a sentence with what would change it; the hook clears it on the
# first run in which the machine can receive.
DGO_WG_DIAL_ONLY=
# «קדימה» may cap these containers when the office's intensity changes (DGO-3024, msg 3498). Empty =
# it plans and does not cap. The machine app refuses any name of its own list (MACHINE_LIMIT_CONTAINERS).
KADIMA_LIMIT_CONTAINERS=azaria-hp,azaria-group-relay-hp
# …and the same list, so the machine app allows exactly what «קדימה» may touch.
MACHINE_LIMIT_CONTAINERS=azaria-hp,azaria-group-relay-hp
