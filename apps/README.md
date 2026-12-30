# The apps of DGO

Every app of this release, from its own manifest (`app.json` — its title and what it is). Each folder also holds the app's brief, `AGENT.md`: how it is operated. On a running office, `./dgo context <app>` says what an app is and does there now, and `./dgo apps enable <app>` turns one on.

## The core — every office has these (`platform-base/`)

| app | name | what it is |
|---|---|---|
| [`app-management`](../platform-base/app-management/) | App Management | The platform control plane — install, enable, disable and uninstall apps |
| [`autoheal`](../platform-base/autoheal/) | Autoheal | Restarts containers Docker has marked unhealthy |
| [`bina-ui`](../platform-base/bina-ui/) | Bina UI | Shared UI components — tables, design tokens |
| [`connections`](../platform-base/connections/) | Secrets | The DGO's secrets — keys, passwords, connections, the OAuth broker, and a link to paste a new secret from anywhere |
| [`console`](../platform-base/console/) | Console | The unified business-system shell |
| [`containers`](../platform-base/containers/) | Containers | The engine every container app runs on — on every OS |
| [`data-management`](../platform-base/data-management/) | Data Management | The platform's data inventory, full backup and restore |
| [`follow-runner`](../platform-base/follow-runner/) | Follow | A DGO whose dgo runs inside containers takes dgo-stable by itself, every 30 minutes, health-checked and rolled back |
| [`forward-auth`](../platform-base/forward-auth/) | Forward-auth | The identity and forward-auth service — one Go binary, replacing authentik (core-006) |
| [`glitchtip`](../platform-base/glitchtip/) | GlitchTip | Sentry-compatible error tracking |
| [`https-redirect`](../platform-base/https-redirect/) | HTTPS redirect | Port 80 answers 308 to https on a server DGO — and serves nothing |
| [`machine`](../platform-base/machine/) | Machine | Host and Docker metrics — containers, storage, resources |
| [`notifications`](../platform-base/notifications/) | Notifications | Notification centre — errors and system events |
| [`postgres`](../platform-base/postgres/) | PostgreSQL | The platform database |
| [`redis`](../platform-base/redis/) | Redis | Cache, queues and locks |
| [`security`](../platform-base/security/) | Security | Who reaches the DGO and what it calls — address maps, inbound and outbound, a built-in fail2ban, the router, the machine and the herd |
| [`traefik`](../platform-base/traefik/) | Traefik | The edge router — routing, TLS and forward-auth |
| [`updates`](../platform-base/updates/) | Updates | The one app of every update: which version runs here, what the public repository offers, what each version changes, the choice, the history and the settings |

## The apps — each office chooses (`apps/`)

| app | name | what it is |
|---|---|---|
| [`accounting`](accounting/) | Accounting | The business's books in one place: journal, ledger, VAT, allocation numbers and the Israeli uniform structure — beside the full Israeli accounting course |
| [`accounts`](accounts/) | Accounts | The DGO's accounts: each one's user name, the entity it is — where everything about the person is kept — its permissions, and its ways in |
| [`android-emulator`](android-emulator/) | Android emulator | An Android phone emulated in the DGO: seen and used from its screen, APKs installed on it, kept cool by the machine's heat |
| [`any-concurrency`](any-concurrency/) | Any Concurrency | Deployment-wide concurrency observability |
| [`apitools`](apitools/) | API Tools | OCR, value extraction and the document ledger |
| [`archify`](archify/) | Archify | The DGO's diagrams — architecture, sequences and lifecycles rendered from sources kept in the repository |
| [`attendance`](attendance/) | Attendance | The DGO's time clock — work hours per person, by project: start/stop timer, day journal, month calendar, reports, and a paid/unpaid mark on every entry |
| [`azaria`](azaria/) | Azaria | The DGO's agent — a Hebrew-native DeepSeek Harness that follows and acts across every app |
| [`azaria-group`](azaria-group/) | Azaria chat | The DGO's group on Telegram (WhatsApp next): see it, keep Azaria in it answering, manage who may speak and the door's requests, and scheduled reports — the same app in every DGO |
| [`azaria-instant`](azaria-instant/) | Azaria Instant | One sentence and Azaria is already doing it: a song, a message, a reminder, a way. All of it understood on this machine, in milliseconds, on a quarter of it at most |
| [`bina-claude`](bina-claude/) | Claude Desktop | The official Claude Desktop app inside the DGO, with ONE sign-in per instance — its screen in the console, and the CLI, the API and the flow on that same sign-in. Another instance is another Claude account |
| [`browser42`](browser42/) | Browser42 | Shared stealth browser for automation and QA, with a shared clipboard and a live view |
| [`calculator`](calculator/) | Calculator | The DGO's small calculator — born from a request, not from an installation |
| [`calendar`](calendar/) | Calendar | The DGO's calendar: what happens and when, with the Hebrew date, Shabbat and the holidays. An entry can wake Azaria at its time, and her answer is kept on it |
| [`cameras`](cameras/) | Cameras | A Canon camera over Wi-Fi (CCAPI): live view, shutter, exposure. Pictures are filed in «Files», or stay on the camera's card without it |
| [`chat`](chat/) | Chat | The chat service — local chat plus WhatsApp and Telegram via connections, with bots attachable per connection |
| [`ci`](ci/) | CI/CD | Everything that checks and ships the DGO's code, in one place: every gate, lint, test and workflow — where it runs, when it ran, how long it took, and how much time was spent on nothing |
| [`ci-runner`](ci-runner/) | CI runner | The DGO's GitHub Actions runner: what runs now and who asked, what waits at the door and why, the last jobs, pause and resume |
| [`claude-code`](claude-code/) | Claude Code | Anthropic's official Claude Code inside the DGO, as an app provider of Azaria beside «Claude Desktop»: sign in to a Claude account once on its screen, and Azaria works through it on that subscription — no remote screen, with receipts. Another instance is another Claude account |
| [`claude-connect`](claude-connect/) | Claude Connect | The official connection between Claude and the DGO: install it here, install the plugin in Claude, and in two minutes Claude runs the DGO's commands — every command recorded under a person's name. |
| [`comfyui`](comfyui/) | ComfyUI | Image recipes that run on this computer: a product on a clean ground and an enlargement for print, as a short form on a phone, and on a computer ComfyUI's whole node editor too |
| [`community`](community/) | Community | The Digital Office's community: a public Discord-like chat in Hebrew — anyone signs up with a name and a password and talks with us in rooms (Matrix: Tuwunel and Element) |
| [`computers`](computers/) | Computers | Every DGO's computer — live resources and network for this machine and every linked DGO's, plus servers attached over SSH |
| [`cura`](cura/) | UltiMaker Cura | UltiMaker Cura in the browser: slicing models into layers, the printer's profile, and a print-ready G-code file |
| [`dashboard`](dashboard/) | Control centre | Every computer of every DGO with its dot, and the work under way |
| [`design`](design/) | Design | A project for every product and app: its live screens on one canvas, any part changed by hand or by Azaria, and then built in the product |
| [`dgo-browser`](dgo-browser/) | DGO Browser | The DGO's browser, reaching you as a real page and not as a picture of a screen: text that is sharp, scrolls and copies like any site, laid out for your phone, and asleep when nobody looks |
| [`dgo-cloud`](dgo-cloud/) | Bina Net | A client's account with Bina: a private area, 10 Zooz a week, model keys with budgets, and a DGO in the cloud paid monthly — and the management of every client and server |
| [`dgo-extend`](dgo-extend/) | DGO Extend | Create, link and run further DGO instances from here — a DGO is a declaration, a link is a one-way trust, and an app placed on another DGO appears here as one more connection of the same capability |
| [`digital-assets`](digital-assets/) | Identity | The one place the business is defined — name, legal details, contact details, marks, colours, texts, content and media — and the whole DGO reads it from here: documents, websites, networks and products |
| [`docs-morning-api-client`](docs-morning-api-client/) | Morning | The DGO's account at morning (Green Invoice): documents, customers, expenses and payments, and a document prepared for a person's yes; the key comes from «Connections» |
| [`documents`](documents/) | Documents | Every document of the business in one list — what it issued and what came in by mail and Drive — one search, no data moved |
| [`domain-internic`](domain-internic/) | InterNIC | The InterNIC domain provider — the portal sign-in, mail verification, reading domains and DNS zones and writing records, through the DGO's browser |
| [`domains`](domains/) | Domains | The business's domains — registry expiry, DNS hosts and registrars behind one interface, and the records the world actually resolves |
| [`draw`](draw/) | Draw | Images drawn and edited on the DGO's own machine, on its GPU when it has one: an image from words, and an edit by an instruction from up to ten reference images — with no external API |
| [`drive`](drive/) | Files | Every file of the business in one place — documents, photos, recordings, meetings and videos; every app and agent reads and writes here |
| [`drive-google`](drive-google/) | Google Drive | The engine of «Files» that connects Google Drive accounts — signed in with Google, or a service account folders are shared with; shown inside «Files» |
| [`drive-host`](drive-host/) | This computer's files | The engine of «Files» that shows the computer's real folders — the DGO folder and the main directory that holds it; admin only, shown inside «Files» |
| [`drive-local`](drive-local/) | DGO storage | The engine of «Files» that keeps the files on the DGO's own server — storage, index, profiles and share links; shown inside «Files» |
| [`element`](element/) | Element | Element, the official Matrix client, inside the DGO: its screen in the console, and the CLI and the API on the owner's account (chat.v1). |
| [`entities`](entities/) | Entities | Everyone the business works with — people and organizations — in one place, each with its roles: customer, supplier, company, salesperson, contact. Documents and the whole DGO take them from here |
| [`esign`](esign/) | Signatures | A document goes out for signature as one link (with a per-document password if wanted), the signer signs, and the signed copy lands in «Files» — and the link opens nothing else in the DGO |
| [`forms`](forms/) | Customer forms | Forms customers fill in themselves at a public link, iPhone included: the form runs in the customer's browser and makes its PDF on their device |
| [`git`](git/) | Version control | An abstraction over the VCS APIs — GitHub/GitLab accounts, a local forge (Forgejo) that hosts and DISPLAYS every repository, mirrors of external repos, and code pushes acting as the owner |
| [`github-hooks`](github-hooks/) | GitHub webhook intake | The public door GitHub posts events to: keeps each delivery as it came and answers at once, knowing no secret and no account; the git app verifies and records |
| [`google-workspace-agent`](google-workspace-agent/) | Google Workspace Agent | MCP servers exposing Google Drive, Sheets and Gmail to n8n AI agents, plus an integration health probe. Automation only — this app owns no container. |
| [`hear`](hear/) | Hear | The DGO's ears: Hebrew and English transcription on the best local models, live dictation and who spoke — every other app of the DGO hears through it |
| [`hello-bina`](hello-bina/) | Hello Bina | A third-party sample app — one tiny static page |
| [`image-store`](image-store/) | Image registry | The images the line's proof built, by digest, so that every DGO pulls them instead of building: the origin on the machine that builds, and on every other DGO a mirror that pulls from it over the link |
| [`indox`](indox/) | INDOX | End-to-end incoming-document processing — sync, extract, file and browse |
| [`kadima`](kadima/) | Progress | How fast the DGO moves, what the machine gives, and where the ceiling is — a verdict and a planning sheet |
| [`knesset-cloud`](knesset-cloud/) | Knesset Cloud network | Knesset Cloud — the network where Israelis gather: every voice, every post from its source, per account. Closed to invitees until the legal review |
| [`kolnoa`](kolnoa/) | Kolnoa | The DGO's film studio: screen capture, motion graphics, captions and rendering (OpenMontage), and one project per film — storyboard, voice, music and a master at -16 LUFS. Free on the machine; every paid engine off until approved |
| [`lan-console`](lan-console/) | Console on the LAN | This DGO's console at its LAN address, for a phone on the same Wi-Fi, with the same sign-in |
| [`mail`](mail/) | Mail | The whole mail capability — local mailbox, external-provider adapters, one abstraction API, and a UI |
| [`mcp`](mcp/) | MCP connector | One door for AI apps: Claude (or any agent) connects to the DGO, reads its apps and work items, and acts — every call recorded under a person's name. |
| [`meet`](meet/) | Video meetings | The DGO's video meetings — Jitsi Meet in Hebrew, from a browser or a phone; hosts sign in with the DGO's account, guests join by link |
| [`meet-telegram`](meet-telegram/) | Meetings from the group | The Telegram meeting provider — a recording sent to the DGO's group and said to be a meeting enters the DGO's meetings: the transcript, the timeline and the work item, and the bot answers in the group with the link |
| [`meet-zoom`](meet-zoom/) | Zoom | The Zoom meeting provider — every recorded Zoom meeting of the account enters the DGO's own meetings: the recording, the transcript and the work item, as any other meeting |
| [`music`](music/) | Music | The DGO's music: a description becomes an original instrumental piece, for a reel or a film, on this computer |
| [`my-docs`](my-docs/) | Documents | Business document ledger — invoices and documents |
| [`n8n`](n8n/) | Automations | The automation engine — schedules, triggers, workflows |
| [`newsflow`](newsflow/) | NewsFlow | Every news item that matters to BINA Solutions — collected through the DGO's browser, organised by category, in one place |
| [`notify-relay`](notify-relay/) | Notice relay | On a DGO with no notice board of its own: every notice is carried to the herd's board over the link, and kept until it answers |
| [`obsidian`](obsidian/) | Obsidian | The DGO's vault — real Obsidian in the browser, on the DGO's vault folder |
| [`office-routes`](office-routes/) | Network | The DGO's own routes — what is reachable, from where, and at which address. Closed by default; opened from this screen. |
| [`ollama`](ollama/) | Ollama | Run local LLMs on your own hardware |
| [`openhands`](openhands/) | OpenHands | Autonomous coding agent |
| [`operatives`](operatives/) | Operative Collective | Every action the DGO can do, as one short plain-text recipe each: where it runs, and the one a request needs |
| [`phone`](phone/) | Phone | The phone this DGO runs on, in the DGO's hands: its SMS, its calls, its installed apps and its screen — only what the owner allowed on the device, every act in a log |
| [`portainer`](portainer/) | Portainer | Docker container management |
| [`product`](product/) | Products | Every product of the organization in one place, and in each everything there is to manage: base, pricing, brand, character, pages, posters, films and content |
| [`project-pln`](project-pln/) | Projects | Self-hosted Plane — projects, work items, cycles and modules, with no cloud dependency |
| [`qa`](qa/) | Quality | Every check of the DGO in one place, by its core and by app: what passed, what to fix, and a run of what changed or of everything. Every app keeps its own checks |
| [`raphael`](raphael/) | Raphael | The guardian agent's automations — scheduled n8n scans that trigger Raphael only on an anomaly. Owns no container; the agent itself is a bina-ds preset. |
| [`redisinsight`](redisinsight/) | RedisInsight | Browser and debugger for the cache and queues |
| [`search`](search/) | Search | One search over everything the DGO's apps give it: files, documents, tasks, meetings, calendar, entities and automations — each person sees only what they may |
| [`signal`](signal/) | Signal | Signal Desktop, the official client, inside the DGO: its screen in the console, linked to the owner's phone. No API: Signal has no official headless side. |
| [`sites`](sites/) | Sites | The business's websites end to end — and the DGO serves them itself at a public path: uptime, visits, security, SEO, beauty and content taken from digital assets |
| [`skycity`](skycity/) | Sky City | The DGO as a world you walk through: Azaria at the reception, a desk for every conversation that works now, a hall for all that ended, and a city in the clouds above Tel Aviv |
| [`skycity-net`](skycity-net/) | Sky City network | The street every Sky City shares: who stands on Cloud Boulevard, at which number, and what is seen of them from outside. One DGO holds it for all |
| [`slack`](slack/) | Slack | Slack's own Linux client inside the DGO: its screen in the console, and the CLI and the API on the owner's account (chat.v1). |
| [`sms-019`](sms-019/) | 019sms | The personal area of the provider 019 — SMS to one, several or on schedule, balances, reports, contact lists, the blacklist and WhatsApp; the key comes from «Connections» |
| [`social-list`](social-list/) | Social networks | Every social network the business is on behind one API — profile, posts, comments and reactions, through the DGO's browser (browser42) or the network's own API |
| [`supabase`](supabase/) | Supabase | Browse and manage the database — tables, storage and REST API |
| [`techglob`](techglob/) | techglob | BINA Solutions' Hebrew technology news site: from NewsFlow, at least 10 articles a day in our own words, each with every source |
| [`telegram`](telegram/) | Telegram | The DGO's Telegram — the owner's account, the chats the DGO listens to, and every message there as an event on the stream |
| [`telegram-desktop`](telegram-desktop/) | Telegram Desktop | Telegram Desktop, the official client, inside the DGO: its screen in the console, with the owner's account. What agents and automations call is the DGO's «telegram» app — the accounts, the bots, the chats and the stream. |
| [`telegram-tv`](telegram-tv/) | Telegram TV | The film library hiding inside Telegram channels — a row per chat, a card per film, a player that streams straight from Telegram |
| [`terminal`](terminal/) | Terminal | A command line on any machine in the DGO — pick a machine and work on it. Also opened from any row of the computers screen. |
| [`vision`](vision/) | Vision | The DGO's eyes: the text of documents and pictures in Hebrew and English, on this computer, and questions about what was read — every other app of the DGO reads documents through it |
| [`voice`](voice/) | Voice | The DGO's voice: text becomes Hebrew and English speech on this computer, sentence by sentence, so playback starts after the first one — every other app of the DGO speaks through it |
| [`web-search`](web-search/) | Web search | The DGO's web search, one door every agent asks: open-source SearXNG with no key and no account, asking several engines at once and answering within a second — and when every engine refuses, saying which and why |
