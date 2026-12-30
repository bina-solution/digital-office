#!/usr/bin/env bash
# gates.sh — run every architecture/hardening gate. THE list lives here.
#
#   scripts/ci/gates.sh            run them all; non-zero if any fails
#   scripts/ci/gates.sh --fast     every self-test and every gate not in SLOW (the proof's first step)
#   scripts/ci/gates.sh --slow     the gates in SLOW alone (the proof's second step, once --fast passed)
#   scripts/ci/gates.sh --list     print the gate script names, one per line (with --fast/--slow: that lane's)
#   scripts/ci/gates.sh --verify-ci  assert this registry holds: every gate it names exists, its lanes and
#                                    flags agree with each other and with run-gates.py, and every *-lint
#                                    gate a workflow runs by name is in it
#
# WHY ONE LIST. The gates were enumerated in two places that had already drifted:
# `.github/workflows/ci-verify.yml` (as named steps) and `scripts/fresh-machine-check.sh` (as a
# for-loop). `scripts/baseline.sh` — the command that calls itself the full-system proof — ran NONE
# of them, so "baseline is green" and "the invariants hold" were unrelated statements. A gate that
# some lanes run is a gate you cannot reason about.
#
# THIS FILE IS THE REGISTRY, and nothing else is (DGO-3389). ci-verify.yml declared one step per gate
# and --verify-ci held the two lists equal — but ci-verify.yml runs on no branch anyone pushes since
# 2026-08-04 (its push named retired branches), so a gate that was only a step there ran nowhere: G140
# and G144 were written, self-tested and wired that way, and never ran. The proof (gates-hosted.yml)
# runs THIS list, --fast then --slow, and the per-gate verdict is its log's `PASS <gate> (N s)` line.
# A GATE PRINTS THE SENTENCES OF THE THINGS IT JUDGES, and several of those are Hebrew. Without a
# UTF-8 io encoding python writes them in the host's default (cp1252 on Windows) and the gate dies on
# its own output before it can report anything — `portability-lint` (G10) refuses exactly that. The
# library exports it; `set -u`-safe sourcing is not needed here because no variable is read.
export PYTHONIOENCODING="${PYTHONIOENCODING:-utf-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"

set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}" || exit 1

# INSIDE THE CLAUDE APP'S SANDBOX a run is handed to a throwaway container (DGO-3360): there no process can signal
# another, so a gate's own deadline ends nothing and a hung gate holds the office's heavy slot for hours. The
# container is ended by the docker daemon at the deadline. --list, --verify-ci and --self-test stay here: they read.
case " $* " in
  *" --list "*|*" --verify-ci "*|*" --self-test "*) ;;
  *)
    if [ -z "${DGO_GATES_IN_CONTAINER:-}" ] && [ "$(python3 scripts/refactor/gates_handoff.py --mode 2>/dev/null)" = container ]; then
      exec python3 scripts/refactor/gates_handoff.py --run -- bash scripts/ci/gates.sh "$@"
    fi ;;
esac

# The gates, in the order a failure is most likely to explain the others.
GATES=(
  ownership-lint            # G5   nothing lives outside apps/
  compose-invocation-lint   # G7   compose carries the compiled -f list
  layering-lint             # G9   platform-base never names an app
  layer0-lint               # G31  the CLI carries no app logic; hooks are executable
  engine-bypass-lint        # G32  no bare `docker compose`, no host docker.sock
  state-writer-lint         # G33  one writer of platform.state.yaml
  legacy-ref-lint           # G34  every reference into legacy/ is declared
  browser42-site-neutrality-lint # G35 incident fixtures stay out of generic Browser42 surfaces
  portability-lint          # G10  host paths survive Linux/Windows/macOS
  registry-drift-lint       # G8   no registry advertises an uninstallable app
  compile-lint              # G12  every first-party python parses, and compiles without a warning
  blueprint-dep-lint        # G13  automations imply the automation engine
  image-pin-lint            # G15  every third-party image is pinned
  route-claim-lint          # G21  routed hosts declared, routers namespaced
  profile-gate-lint         # G22  no app hides services behind a compose profile
  gallery-default-lint      # G23  gallery apps ship disabled
  external-resource-lint    # G24  external resources are ones we provide
  data-volumes-lint         # G26  data.volumes matches what compose creates
  fresh-clone-lint          # G11  a fresh clone has everything tracked files need
  healthcheck-lint          # G18  healthchecks use binaries the image has
  workflow-input-lint       # G19  no sub-workflow call passes null
  tenancy-lint              # G28  every tenant-table access names its instance
  capability-use-lint       # G25  a declared capability is consumed
  memory-budget-lint        # G30  declared memory fits the profile's machine
  paginated-list-lint       # G36  a provider list call paginates or is explicitly bounded
  source-id-lint            # G37  SOURCE_ID is a per-document id, never a folder id or a sender
  dangling-workflow-ref-lint # G38 errorWorkflow / executeWorkflow targets a workflow that exists
  trigger-schema-drift-lint # G39  executeWorkflowTrigger's schema matches the table it upserts
  fixture-live-key-lint     # G40  a demo/QA fixture never carries a live-operational settings key
  switch-fallback-lint      # G41  a rules-mode switch has a fallback, decide/switch case coverage matches
  # G42 (direct-db-write-lint) and G43 (single-identity-lint) were RETIRED 2026-08-07. They
  # required all Postgres access / all identity arithmetic to route through `indoxDataGateway01`
  # and `indoxIdentity01` — two workflows an agent lane invented, that the owner rejected outright
  # ("not part of the existing architecture"), that never executed once, and that were disarmed on
  # 2026-08-07. Two permanently-red gates enforcing a design that does not and will not exist, and
  # a red that can never go green teaches everyone to ignore the list. See GATES.md.
  dead-activation-lint      # G44  an active workflow owns a node n8n can actually activate — KNOWN FAILING, see gate
  n8n-loop-order-lint       # G45  a loop's work lane runs before the loop is re-entered (canvas height IS execution order)
  drive-connection-lint     # G46  every driveApi01/drive canonical-op call site names an explicit profile_id/connection_id — KNOWN FAILING, see gate
  app-tag-lint              # G47  every n8n workflow blueprint carries its owning app's tag
  noop-success-lint         # G48  a skip/no-op never reports success — the reply must name its outcome
  dropped-signal-lint       # G50  a caller never silently discards what the callee told it — KNOWN FAILING, see gate
  node-credential-lint      # G52  a node that cannot work without credentials must declare them
  swallowed-subcall-lint    # G53  a sub-workflow failure turned into data must be read — KNOWN FAILING, see gate
  fixture-delete-scope-lint # G58  an E2E fixture may only delete/update its own rows, and may only
                            #      CREATE rows it can later identify — see the gate's docstring
  # ── Five gates CI has been running that THE list did not name (found 2026-08-07 by the new
  # reverse check in --verify-ci). Each was verified to PASS before being adopted, because adding a
  # red gate to the canonical list would turn `gates.sh` red for every lane rather than fixing
  # anything. G58 is the one that matters: the fixture-cleanup gate written after the incident that
  # deleted client documents was absent from every LOCAL "run every gate" path
  # (gates.sh, fresh-machine-check.sh, baseline.sh) while --verify-ci reported "all 40 gates".
  auth-lint                 # G6   no colliding rule mixes protected and unprotected routers
  sso-provider-lint         # G20  every SSO-gated app has an authentik provider
  theme-token-lint          # G27  every bundled copy of the theme tokens matches the source
  stalled-pagination-lint   # G49  an auto-advancing pager can be stopped by its own response
  credential-blank-lint     # G63  a push never PATCHes an empty secret over a live credential
  unread-error-lint         # G66  a failure may not be reduced to a shape that looks like success
  embed-coverage-lint       # G78  the UI map's denominator builds, and every app the shell frames is in it
  dock-fit-lint             # G79  the desktop's dock asks its budget; a window's controls are not pinned ltr (static half)
  undefined-name-lint       # G80  a name a python file reads is a name it binds (the rare branch's NameError)
  desktop-windows-lint      # G81  every screen is looked at in desktop mode's window: the suite, the builder and the short tiers are there (static half)
  palette-lint              # G82  a screen names no colour of its own: the office's one palette, and a count that only falls
  embed-route-lint          # G83  every app the shell frames keeps its screen in its own URL (one address per screen)
  plane-tests-lint          # G72  a test that lives beside a plane or an app is run (7 of the planes' 10 and 20 of the apps' 21 ran nowhere)
  manifest-lint             # G73  every app manifest is one the compiler accepts (a refused one stops every render)
  compose-pin-lint          # G74  everyone who runs docker compose runs the same one (three versions among four callers)
  issue-file-lint           # G75  a bug is an item in Plane; issues/ stays gone
  raw-exception-lint        # G76  a sentence a person reads never carries an exception's class name (57 did)
  screen-words-lint         # G77  a screen says it in words, in the page: no bare status code, no browser dialog, no emoji
  # The two below were steps in ci-verify.yml and absent here, so `--verify-ci` had exited 1 on every
  # branch since they landed — a check that is always red checks nothing. Both pass on a clean clone.
  cpu-budget-lint           # G65  declared CPU caps fit the machine the profile describes
  incoming-documents-writer-lint # G42  who may write public.incoming_documents (re-pointed)
  # ── Two security gates that existed, self-tested and read GREEN, but were in run-gates.py's
  # N8N_SET only — so the unwired_gates() check was satisfied while GitHub's ci-verify.yml never ran
  # them. Found 2026-10-09 by the owner's security completion-audit. Both PASS on a clean clone, so
  # adopting them turns no lane red; now CI enforces them like every other gate.
  endpoint-credential-lint  # G55  every call site of one endpoint agrees on its credential
  open-destructive-webhook-lint # G67  no unauthenticated webhook reaches a client-table DELETE/TRUNCATE
  # ── The enumerator AGENTS.md rule 8 demands, which nothing had. `core-006` replaces authentik with
  # a Go forward-auth, and the `X-authentik-*` family it produces has TEN runtime consumers where the
  # `identity` capability graph admits three (measured 2026-10-09); without this enumeration a swap
  # loses the other seven silently. Static, office-free, ~1 s — GREEN on a clean clone with five
  # documented waivers (readers whose manifests do not declare `identity` yet; `--strict` names them).
  identity-header-lint      # G86  every consumer of the identity-header family is enumerated and declares it
  # ── The static half of the exposure question the pentest behind `rap-009` answered live: what a
  # compose file puts on a HOST interface. The doc is the owner's own exported security session
  # (`context/private/docs/dgo-security-session.md`, re-sent 2026-10-09), and its first two rules are the ones
  # the pentest found broken — traefik publishing `6379`/`15432` on `0.0.0.0` (Docker's port publish
  # bypasses the host firewall) and the engine socket read-write in six containers. Static,
  # office-free, ~1 s — GREEN on a clean clone with 5 known red + 8 justified exposures, every one
  # named with its reason on every run (`--strict` fails on all 13, and a stale waiver fails always).
  exposure-lint             # G84  nothing reaches a host interface the security session forbids
  # ── Rule 8's enumerator for the mirror question, one layer in: not what a compose file exposes,
  # but which ROUTES of the app plane a linked office can write this office's state through. §9 of
  # the pairing contract says a request that crossed a link cannot write this office's own state and
  # named the class; measured 2026-10-09 (DGO-49) EIGHT of its routes answered a linked caller while
  # the §9 tests asked about two. Static, office-free, ~1 s — GREEN once each of the eight refuses
  # the link, with no written justification left: `catalog/preview` refuses it too since DGO-604.
  link-write-guard-lint     # G85  every state-writing route of the app plane refuses a linked caller
  counted-plural-lint       # G89  a count of one is said as one («1 קונטיינרים», «1 פריטים»): the number only falls
  # ── A webhook's pinned test data is the request it captured, headers included: three INDOX exports
  # kept a working `authorization: Basic` there, published with the public repo from 2026-10-19 until
  # the export's second reader found it (DGO-975 → DGO-980). Static, office-free, ~1 s.
  pinned-credential-lint    # G87  no committed n8n workflow pins a credential its trigger captured
  # ── A help text is not code — until a here-document makes it code. `dgo help`'s `usage()` is one
  # unquoted `cat <<EOF` (it must expand ${c1}/${c0}/${DN}), so a backtick written in the help text
  # as if it were a sentence RAN: `hooks/update`, on every `dgo help`, measured 2026-10-24. Static,
  # office-free, ~1 s over 206 shell files — and a file with no extension whose shebang names a
  # shell is one of them, wherever it lives under `apps/` or `platform-base/` (that is where the
  # defect was born: `apps/n8n/hooks/pull`).
  heredoc-substitution-lint # G88  an unquoted here-document's TEXT is never executed
  # ── The private repo is read by every office's checkout, a client's server included, and nothing
  # asked it what the public export asks of what it publishes: on its first run (2026-11-03) this
  # found an OpenSSH private key in context/, its public half still trusted on the Dell (DGO-1223).
  # The export's own definition of a secret, over every tracked text file — ~35 s for N files.
  tracked-secret-lint       # G92  no tracked file carries a private key or a provider's token
  # ── Every install that copies the template ran on its secrets: the offices shared their database
  # passwords and vault key with each other and with whoever holds the template (DGO-1220). The template
  # carries them empty now and scripts/env-secrets.py makes each one; this keeps it so.
  env-template-secret-lint  # G93  the template carries no secret; the generator's lists name every secret key
  # ── What root writes in an office checkout stays its owner's (DGO-1324): a tree with one owner (CI, a fresh
  # clone) passes by construction, so here it proves the gate runs and its self-test can fail; on an office
  # it is the measure.
  checkout-owner-lint       # G94  the checkout's owner can write every path a session writes
  # ── The owner's links (DGO-1433): eleven forms built by hand in seven places, none opened past the sign-in —
  # `/a/bina-claude.hp-laptop/` answered unknown_app on his phone twice. One form now (`<hub console>/go/<ref>`)
  # and one builder (`dgo console link`); this keeps a new hand-built one out. Static, office-free, ~2 s.
  office-link-lint          # G95  a link a person is given is built by the one builder, never by hand
  # ── The gate this whole class of defect asked for: a host that shows a PERSON a screen must not
  # declare itself `auth: none`. n8n did exactly that with hand-written labels that carried no
  # middleware, so its editor, its own sign-in page and /rest/settings answered the internet on every
  # office — measured from outside 2026-11-09, two scanners loading the editor minutes after an edge
  # restart (DGO-1594). Static, office-free, ~0.2 s; the three exemptions (authentik, examplech-services,
  # glitchtip) are decisions with their reasons in the file, and one that stops matching FAILS.
  # G96, not G95: dgo-stable already spent G95 on office-link-lint (DGO-1433), which landed first.
  human-ui-auth-lint        # G96  a host that shows a person a screen is not open to the world
  # ── An office that asks its vendors for news on every start (DGO-1596): the edge checked
  # update.traefik.io and MinIO asked dl.min.io, both vendor defaults, neither answer used here.
  # The image is a commit (G15); the two switches are read from the compose files alone.
  # G99, not G96: on this branch G96 is human-ui-auth-lint (above) and G97/G98 are the webhook and
  # error-reporter gates (DGO-1603, DGO-1574), which land in the same batch.
  no-phone-home-lint        # G99  the edge and every MinIO start without asking a vendor for news
  reporter-target-lint      # G98  an error reporter runs only when its target is configured
  webhook-auth-lint         # G97  an active webhook the edge publishes authenticates or is closed to the internet
  # ── Bina Claude is ONLY the official Claude Desktop app, with ONE login (DGO-1684): no terminal tile, no
  # terminal in its build, no page that sends anyone to one. Static, office-free.
  one-claude-lint           # G105 one Claude: the desktop app's one tile, no terminal
  # ── A tile opens a screen, never an API (EXU-21, Exampleu 2026-11-09: «מודלים מקומיים» showed only «Ollama is
  # running»). Asked through THIS checkout's console, as a browser comes in; no such console = nothing to ask.
  # Known to fail on an office whose Ollama tile has no screen yet (until EXU-21's screen is built).
  tile-screen-lint          # G106 every framed tile answers a page
  # ── The side menu stands in the component's grid (`.appgrid`), sized by it alone (DGO-1591, the owner's product
  # review: «חצי תפריט … לא נפתח, לא נסגר»). Static, office-free.
  menu-host-lint            # G107 the menu's column is the component's, never an app's own
  # ── A wrapped official app (app.json `wraps`) keeps the four channels: screen, CLI, API, event stream
  # (DGO-1266, cli-502). Static, office-free.
  wrapped-app-lint          # G108 a wrap is an app of the office, not a remote desktop
  # ── What a migration creates, a fresh office's INDOX schema creates too (DGO-235): LINK_CONNECTION (a
  # column) and sync_item_reasons (a view) each lived in migrations only, so new offices broke. Static.
  schema-migration-drift-lint # G109 every object and column a migration creates is in schema.sql
  # ── A lifted file stays its original (DGO-320): an app never reaches into another, so a generic engine
  # (webengine.py, browser_session.py) is lifted with a «Lifted from <path>» header; a fix in one copy is drift. Static.
  lifted-copy-lint          # G110 every lifted copy is its original, apart from its declared names
  # ── A closed cell of the app standard stays closed (DGO-1047): measure.py --check, from source, with no
  # .generated/ needed (the view counts it skips decide no cell). Prints the apps it held.
  app-standard-lint         # G114 the app standard's inventory: no cell that was met is lost
  # ── A variable an office's compose may pass EMPTY is read as unset (DGO-1797; the MacBook's link app crash-looped
  # 36 minutes on `float("")`, 2026-11-10). Static: the manifest's compose and the app's own code.
  empty-env-lint            # G115 `NAME=${NAME:-}` is read `getenv(NAME) or default`, never with a default «» defeats
  # ── An office says which routes it serves with no sign-in (DGO-1177): platform.state.yaml `public:` against every
  # auth:none route of the apps it runs. Stage 1 warns (exit 0) and fails only on a broken declaration.
  public-route-lint         # G116 every route an office serves open is one it says is public
  # ── An app's operations, declared once (DGO-1244), each with its faces (DGO-1246): a verb with its hook file, a
  # screen action. Stage 1 warns (exit 0) with the counts; --strict is the next stage.
  ops-faces-lint            # G117 every op an app declares has a verb with its hook, and a screen action
  # ── A bind mount of a FILE keeps the inode it was given, and git replaces files: the HP's n8n workers lost their
  # liveness script (I/O error, 11-18), browser42's runner three of its files (11-10). Stage 1 warns (exit 0).
  single-file-bind-lint     # G119 no compose mounts a single tracked file; mount the app's directory instead
  # ── An office beside another stack names its shared network (.env BBOX_SHARED_NETWORK, DGO-2368); code that writes
  # `traefik-network` as a docker NAME reaches the other stack's network there. Stage 1 warns (exit 0) with the list.
  shared-network-name-lint  # G120 the shared network's docker name comes from one place, never the literal default
  # ── «Backup simply copies that data folder» (the owner, 2026-11-18, DGO-2019): an app's state is in data/<app>/ and
  # nowhere else. A ratchet over platform/data-home-pending.yaml, which is only ever shortened. From d349cecd2 only
  # ci-verify.yml named it, and ci-verify does not run on the line, so no proof ran it until it joined this list, once
  # its last unlisted finding had moved (notify-relay's spool, dd5489c87).
  data-home-lint            # G118 every app keeps its state in data/<app>/: no named or anonymous volume for state
  # ── From hp-dgo (DGO-1393, DGO-1619, DGO-1642), taken by the release (DGO-969). G100 and G101 kept the numbers
  # hp-dgo gave them, free here; hp-dgo's G99 and G102 were spent on this line (no-phone-home-lint, app-coupling-lint),
  # so those two are G111 and G112 now.
  log-rotation-lint         # G111 no container's log is unbounded (the compiler fills the gap)
  blueprint-tmp-test        # G100 a killed run sweeps its n8n-bp-* extraction dir
  gates-marker-lint         # G101 the gates' trigger: a trailer, not a substring
  # ── The office's vault is what an agent and a person read FIRST in a session, so a document that
  # reaches it unseen is a leak (a client's vault carrying the business's own herd) and one that
  # silently fails to reach it is a gap nobody notices. Declared in apps/obsidian/vault.yaml, checked
  # by name: every ai/context document is published or excluded, each exclusion with a reason
  # (DGO-1642). Static, office-free, ~0.1 s.
  vault-sources-lint        # G112 every ai/context document is published to the vault or excluded by name
  # ── What a workflow runs is named by a commit, never by a tag its owner can move (the tj-actions incident,
  # CVE-2025-30066; DGO-2582 wci-504). Static, office-free, ~0.3 s.
  actions-pin-lint          # G121 every `uses:` pinned to a 40-hex commit (a shrinking baseline for the rest)
  # ── No file is tracked that the tree's own .gitignore names: a pull would carry one office's lock, build or state
  # to every other (C19, v040-002). Static, office-free, ~0.1 s.
  tracked-ignored-lint      # G122 nothing tracked-and-ignored but keep-files, KEPT and a shrinking baseline
  # ── The command is `dgo` (msg 2207, DGO-2484): every use of `bbox` as the CLI, counted by shape and folder against
  # a baseline that only falls (cli-101). Static, office-free, ~10 s.
  dgo-caller-lint          # G127 no new use of the old name as the CLI («./bbox», «bbox.cmd», the socket…) — write dgo
  # ── A control a thumb must hit is 44 px where the pointer is coarse (msg 2253): every screen carried its own
  # button family — 28, 29, 30, 32, 37, 39 — and nothing measured a height against a pointer. Static, office-free.
  coarse-target-lint       # G132 a control under 44px with no `@media (pointer:coarse)` rule beside it
  # ── A door the relay CALLS a route on answers it (DGO-2905, the owner's msg 3213 «אני לא מקבל תגובה מיידית מקלוד»,
  # open three weeks): /v1/opening was named in the relay and never implemented by bina-claude — 404, read as «opens
  # nothing», and the first words were skipped in silence. The compiler checked the DECLARATION, nothing checked the
  # ANSWER. Static, office-free.
  agent-door-routes-lint   # G131 a route the relay calls that an agent door never names
  desktop-doors-lint       # G133 a desktop app's verb with no declared door, or a hot-path verb on pixels with no reason (DGO-3304)
  health-path-lint         # G134 a service this repo builds asks its health somewhere other than /healthz (a baseline that only falls)
  # ── Every app that keeps its own users says whose accounts they are (DGO-3333, the owner's msg 4696: Projects asked a
  # new office to create an account, and the same waited in n8n and wb-cpq). Static, office-free.
  accounts-contract-lint   # G135 an app with a bridge, a multi-user engine or a user table that does not declare `accounts`
  # ── What the relay says in the group comes from the DGO's language (DGO-3486, msg 4834): Examplef's English group
  # read «עדכוני משימות». Static, office-free; a baseline that only falls.
  relay-language-lint      # G136 a relay file with more fixed Hebrew literals than its baseline
  # ── A provider the office adds is called by name in the group with no one asking for it (DGO-3551, the owner's msg
  # 5344): «היי גלם» went to Opus. Static, office-free.
  provider-spoken-lint     # G137 a provider row of bina-ds that no Hebrew word reaches (too short to be heard, no word declared)
  # ── An app switched on that is stopped starts when its tile is opened (DGO-3573): ci-verify.yml ran it and this list
  # did not, so --verify-ci named the drift (DGO-3581). Static here; run-gates.py adds --live on an office.
  stopped-app-lint         # G138 a compiled router host with no waker for a stopped app
  # ── A tracked page links only to what a clone carries (DGO-3541): README sent every reader to the idea's source in
  # context/private, untracked since DGO-2906. Static, office-free; a baseline that only falls.
  private-link-lint        # G139 a tracked page with more links into context/private than its baseline
  # ── The Android app's colours are theme-tokens.css's values (DGO-3609): its colors.xml kept the olive accent and the
  # old dark ground for a month after the palette moved (DGO-1593). Static, office-free.
  android-palette-lint     # G141 a colour of the Android app that is not its token's value, light or dark
  # ── A service that moved to another app is called by its new name (DGO-3808): the transcriber was apitools' part and
  # is the app hear; 47 files named it the old way. Static, office-free; --strict: the list was empty when it landed.
  moved-service-lint       # G142 a caller that names a service by the name it had before it moved
  # ── Two gates that were only ever steps of ci-verify.yml, which runs on no live branch since 2026-08-04: written,
  # self-tested and green, and run by nothing (DGO-3389). Both passed on the tree that wired them. Static, office-free.
  ps1-encoding-lint        # G140 a PowerShell script with non-ASCII text and no UTF-8 BOM
  azaria-context-lint      # G144 Azaria's context is one main file per language, and the preset injects nothing else
  product-in-packaging-lint  # G145 a package of the product's Go left in packaging/, or one that came back (DGO-4043: 1 still to move)
  windows-disk-contract-lint  # G146 what Windows measures of C: has one reader, reading only what the writer writes
  # ── The idea's sentence is one (DGO-4475): six doors quote it in two languages and nothing held the words; DGO-4133
  # changed the first line of both public READMEs and the idea page's paragraph on the doors was stale for two days.
  idea-sentence-lint       # G147 a door that does not quote the idea page's sentence (or the Hebrew home's) word for word
  # ── The idea's minimal form is counted (DGO-4007): what the agent needs, and the base that holds her, as the compiler's own resolver reads them
  base-form-lint           # G148 the agent's closure (7 apps) or the base (the core's nine as they run, 11, + her four more: 15) grew or shrank without its number changing here
)

#: Gates that also ship a --self-test. Proving a gate CAN fail is part of running it: a gate only
#: ever observed passing has not been tested (GATES.md, "Adding a gate", step 3).
SELF_TESTED=(dgo-caller-lint tracked-ignored-lint shared-network-name-lint image-pin-lint capability-use-lint stalled-pagination-lint unread-error-lint undefined-name-lint desktop-windows-lint palette-lint embed-coverage-lint embed-route-lint route-claim-lint screen-words-lint registry-drift-lint raw-exception-lint issue-file-lint manifest-lint layer0-lint engine-bypass-lint state-writer-lint legacy-ref-lint browser42-site-neutrality-lint paginated-list-lint source-id-lint dangling-workflow-ref-lint trigger-schema-drift-lint fixture-live-key-lint switch-fallback-lint dead-activation-lint n8n-loop-order-lint drive-connection-lint app-tag-lint noop-success-lint dropped-signal-lint node-credential-lint swallowed-subcall-lint fixture-delete-scope-lint credential-blank-lint plane-tests-lint compose-pin-lint endpoint-credential-lint open-destructive-webhook-lint identity-header-lint exposure-lint link-write-guard-lint counted-plural-lint pinned-credential-lint heredoc-substitution-lint cpu-budget-lint tracked-secret-lint env-template-secret-lint checkout-owner-lint office-link-lint human-ui-auth-lint no-phone-home-lint reporter-target-lint webhook-auth-lint one-claude-lint tile-screen-lint menu-host-lint wrapped-app-lint schema-migration-drift-lint lifted-copy-lint app-standard-lint empty-env-lint log-rotation-lint public-route-lint ops-faces-lint single-file-bind-lint data-home-lint actions-pin-lint ownership-lint coarse-target-lint agent-door-routes-lint desktop-doors-lint health-path-lint accounts-contract-lint relay-language-lint provider-spoken-lint stopped-app-lint private-link-lint android-palette-lint moved-service-lint ps1-encoding-lint azaria-context-lint gallery-default-lint windows-disk-contract-lint product-in-packaging-lint idea-sentence-lint base-form-lint)

#: Gates CI runs with --strict: the end state, not the scoreboard a migration reads. This runner
#: called every gate bare, so for as long as they had findings G9 (layering) and G25 (capability
#: use) FAILED in ci-verify.yml while `scripts/ci/gates.sh` and `dgo baseline` showed them green —
#: the two lists this file exists to end, one level down. --verify-ci now compares the flags too.
STRICT=(ownership-lint layering-lint blueprint-dep-lint capability-use-lint desktop-doors-lint moved-service-lint)

#: The gates over ~10 s each on the Dell (2026-11-19, context/private/research/CICD 2026-11/tables.md §8; every gates log says
#: each gate's seconds since DGO-2123). FAIL FAST: a version's proof runs `--fast` first — every self-test and every
#: OTHER gate, about two minutes — and `--slow`, these, only once that passed. A red a seconds-long gate finds then
#: ends the proof in minutes, not after the half hour: 4 of the week's 9 red proofs carried one, and batch 87 stood
#: red all night on one (G75, DGO-2111). No flag runs them all in the one order — `dgo baseline`,
#: fresh-machine-check. A name here that is not in GATES is refused by --verify-ci.
SLOW=(plane-tests-lint tracked-secret-lint undefined-name-lint unread-error-lint dropped-signal-lint tenancy-lint source-id-lint app-tag-lint app-standard-lint swallowed-subcall-lint open-destructive-webhook-lint drive-connection-lint workflow-input-lint trigger-schema-drift-lint switch-fallback-lint noop-success-lint node-credential-lint n8n-loop-order-lint fixture-delete-scope-lint endpoint-credential-lint dead-activation-lint dangling-workflow-ref-lint webhook-auth-lint engine-bypass-lint compile-lint)

# --fast / --slow choose the lane (above), anywhere among the arguments; --list then lists that lane's gates
lane=all
for a in "$@"; do case "${a}" in --fast) lane=fast ;; --slow) lane=slow ;; esac; done
in_lane() {   # $1 a gate: 0 when this run's lane runs it
  case "${lane}:  ${SLOW[*]} " in
    all:*) return 0 ;;
    fast:*" $1 "*) return 1 ;;
    fast:*) return 0 ;;
    slow:*" $1 "*) return 0 ;;
    *) return 1 ;;
  esac
}

case " $* " in
  *" --list "*) for g in "${GATES[@]}"; do in_lane "${g}" && printf '%s\n' "${g}"; done; exit 0 ;;
esac

verify=""; case " $* " in *" --verify-ci "*) verify=1 ;; esac   # anywhere among the arguments, as --list
# THE REGISTRY'S OWN CHECK: `--verify-ci`, and the first thing every run of the fast lane does (DGO-3389). Until then it
# held this list equal to ci-verify.yml's steps, and its one caller was a step of ci-verify.yml — so it ran where that
# file ran: on no branch anyone pushes, since 2026-08-04. It reads this file, the workflows and the gates' own files,
# nothing else, in well under a second. Each disagreement is said on a line of its own; 0 when the registry holds.
registry_check() {
  local rc=0 g f wfs here has
  wfs=("${REPO_ROOT}"/.github/workflows/*.yml)
  # ── The registration is only half the fact; the SCRIPT has to be there too. ──────────────────
  # 2026-08-06: G45's `n8n-layout-lint.py` was deleted (deliberately — replaced by
  # n8n-loop-order-lint after the owner ruled node positions are load-bearing) and ci-verify.yml
  # was updated, but scripts/ci/gates.sh still named the dead script in BOTH its GATES list and
  # SELF_TESTED. This check reported **"ci-verify.yml enumerates all 38 gates"** and exited 0 the
  # whole time, because it only ever asked whether the YAML MENTIONED each name — never whether
  # the thing it names exists. Every gate run then died with `can't open file`, which reads as a
  # broken runner rather than a broken registration.
  #
  # That is the same defect this repo keeps finding everywhere else — an operation reporting
  # success while doing nothing — sitting inside the gate whose entire job is to catch drift.
  # A name in a list is not a gate; a file that runs is.
  #
  # Existence is asserted, executability deliberately is NOT: every gate is invoked as
  # `python3 scripts/refactor/<g>.py`, so the exec bit is not load-bearing for these (unlike
  # app hooks, where `run_app_hooks` silently skips a non-executable file). A `[ -x ]` test would
  # also be meaningless on this checkout — /mnt/c reports every file 755 regardless of what git
  # recorded, so it would pass unconditionally and prove nothing. See the project note
  # "verify file modes via git".
  for g in "${GATES[@]}"; do
    [ -f "${REPO_ROOT}/scripts/refactor/${g}.py" ] || {
      echo "  REGISTERED BUT MISSING ON DISK: scripts/refactor/${g}.py"; rc=1; }
  done
  # ── THE OTHER DIRECTION, which was never checked. ────────────────────────────────────────────
  # Everything above asks "is every gate in GATES also in ci-verify.yml?". Nothing asked the
  # reverse, so a gate could run in CI and be absent from THE list — and one was:
  # `fixture-delete-scope-lint` (G58, the fixture-cleanup gate written after the incident that
  # deleted client documents) was a named step in ci-verify.yml and missing from GATES here
  # the whole time. That meant `scripts/ci/gates.sh`, `fresh-machine-check.sh` and `baseline.sh` —
  # every local "run every gate" path — silently skipped it, while --verify-ci reported
  # "enumerates all 40 gates" and exited 0. Same shape as the drift this file was written to end,
  # just pointing the other way: a one-directional subset check reads like an equality check.
  # Since DGO-3389 the question is asked of EVERY workflow: a *-lint gate a workflow runs is a gate of this list, wherever
  # the step is (a gate added as a step of a workflow alone runs only where that workflow runs — G140 and G144 did).
  # A gate not named *-lint (paths-exist, node-coverage-gate, ui-pixel-diff) is not asked: those three are steps of
  # workflows that start only on a dispatch, by design, and run-gates.py's unwired_gates() counts them as wired.
  for f in "${REPO_ROOT}"/scripts/refactor/*-lint.py; do
    g="$(basename "${f}" .py)"
    grep -q "refactor/${g}\.py" "${wfs[@]}" 2>/dev/null || continue   # run by no workflow: not this check's business
    # Membership WITHOUT A PIPE. This line used to be
    #     printf '%s\n' "${GATES[@]}" | grep -qx "${g}" || { … rc=1 … }
    # and under this file's own `set -uo pipefail` that is a RACE: `grep -q` exits on its first
    # match, closing the read end, and if `printf` is still writing it takes SIGPIPE — so the
    # PIPELINE reports non-zero on a name that IS in the list. Measured 2026-10-09 on an unchanged
    # tree: 6 false positives in 360 checks at HEAD, 3 in 200 in isolation, and which gate it
    # accuses is timing-dependent — five consecutive `--verify-ci` runs named five different gates
    # (and one of the five runs was green). A registry check that cries drift at random is the
    # drift it exists to catch, one level up. `case` on the joined array is the file's own idiom
    # (see the SELF_TESTED membership test below) and cannot race.
    case " ${GATES[*]} " in
      *" ${g} "*) ;;
      *) echo "  RUN BY A WORKFLOW BUT MISSING FROM THE GATES LIST: ${g} ($(grep -l "refactor/${g}\.py" "${wfs[@]}" 2>/dev/null | sed 's#.*/##' | tr '\n' ' '))"; rc=1 ;;
    esac
  done
  for g in "${SELF_TESTED[@]}"; do
    [ -f "${REPO_ROOT}/scripts/refactor/${g}.py" ] || {
      echo "  SELF_TESTED BUT MISSING ON DISK: scripts/refactor/${g}.py"; rc=1; }
  done
  # A gate listed as self-tested but absent from GATES would never run at all.
  for g in "${SELF_TESTED[@]}"; do
    case " ${GATES[*]} " in
      *" ${g} "*) ;;
      *) echo "  IN SELF_TESTED BUT NOT IN GATES (never runs): ${g}"; rc=1 ;;
    esac
  done
  # ── HOW a gate is invoked is part of the fact. ───────────────────────────────────────────────
  # Everything above compares NAMES. A gate run without the flag CI gives it is a different, weaker
  # gate under the same name (see STRICT), and a self-test only CI runs is one a local change to
  # the gate never meets: two were. Both flags, both directions — and the third runner, which
  # keeps its own copy of the arguments.
  # The flags were compared with how ci-verify.yml invoked each gate; with no second list the --self-test half asks the
  # GATE (DGO-3389): a script that handles a quoted "--self-test" is in SELF_TESTED, and one in SELF_TESTED handles it.
  # gallery-default-lint (G23) had a self-test that no runner ever ran: ci-verify.yml called it bare, so the two agreed.
  for g in "${GATES[@]}"; do
    f="${REPO_ROOT}/scripts/refactor/${g}.py"
    [ -f "${f}" ] || continue                                  # said above
    here=no; case " ${SELF_TESTED[*]} " in *" ${g} "*) here=yes ;; esac
    has=no; grep -q -E -e "[\"']--self-test[\"']" "${f}" && has=yes
    [ "${here}" = "${has}" ] || { echo "  --self-test DISAGREES for ${g}: in SELF_TESTED=${here}, the script handles it=${has}"; rc=1; }
  done
  for g in "${STRICT[@]}"; do
    grep -q "\"${g}\": \[\"--strict\"\]" "${REPO_ROOT}/scripts/refactor/run-gates.py" || {
      echo "  --strict HERE BUT NOT IN run-gates.py GATE_ARGS: ${g}"; rc=1; }
  done
  [ "$(grep -c '\["--strict"\]' "${REPO_ROOT}/scripts/refactor/run-gates.py")" = "${#STRICT[@]}" ] || {
    echo "  run-gates.py GATE_ARGS passes --strict to a gate the STRICT list does not name"; rc=1; }
  for g in "${SLOW[@]}"; do
    case " ${GATES[*]} " in
      *" ${g} "*) ;;
      *) echo "  IN SLOW BUT NOT IN GATES (a lane of nothing): ${g}"; rc=1 ;;
    esac
  done
  return "${rc}"
}
if [ -n "${verify}" ]; then
  registry_check; rc=$?
  [ "$rc" = 0 ] && echo "gates: the registry holds — ${#GATES[@]} gates and ${#SELF_TESTED[@]} self-tests on disk, every *-lint gate a workflow runs is listed, the lanes and flags agree" \
                || echo "gates: registry has drifted (see above)"
  exit "$rc"
fi

# ONE COMPILE OF EACH BLUEPRINT DIRECTORY FOR THE WHOLE RUN (DGO-2123). Every gate is a process of its own, and each
# of the ~17 that read blueprints compiled every directory again — about 18 s a gate on the Dell, a fifth of a
# version's proof. scripts/refactor/n8n_blueprint.py keeps a compile under the hash of its directory's files in the
# directory N8N_BP_CACHE names, for the next gate to read back; this run makes one and removes it when it ends. One the
# caller already named (the proof's two lanes share one) is used as it is, made if it is not there yet, and left.
# Its name starts `n8n-bp-`: a run killed before its EXIT trap leaves it to the sweep every blueprint read makes of
# such dirs once they are 12 hours old (n8n_blueprint.prune_stale, G100) — never to the disk for good.
if [ -n "${N8N_BP_CACHE:-}" ]; then
  mkdir -p "${N8N_BP_CACHE}" 2>/dev/null || true
elif N8N_BP_CACHE="$(mktemp -d "${TMPDIR:-/tmp}/n8n-bp-cache.XXXXXX")"; then
  export N8N_BP_CACHE
  trap 'rm -rf "${N8N_BP_CACHE}"' EXIT
fi

# One gate run at a time on this machine: a second waits for the first instead of doubling the load (gates-lock.sh,
# DGO-3095 — two runs side by side took the HP's Windows to 350 MB free, the band it froze in on 12-07). Before the
# first write a run makes in its checkout (G65's render, below), so two runs never race on it either.
. "${SCRIPT_DIR}/gates-lock.sh"
gates_lock

# ── A UNIT THAT PASSED IS NOT RUN AGAIN WHERE ITS VERDICT CANNOT HAVE CHANGED (DGO-3654) ─────────────────────────────
# v0.4.3's seventh candidate ran this whole job three times on ONE commit (2026-12-20, about two hours each on the
# loaded Dell) to learn again the verdict of the one suite its clock had cut. With a store named (DGO_HELD_STORE: the
# proof's jobs name one on the runner), a gate or a self-test that passed on this very tree with the same tools is
# HELD: its line says PASS in 0 s and, under it, where it passed. scripts/ci/held.py decides, before anything here
# writes in the checkout, and refuses every doubt (a checkout with changes, a tree of a test's own: DGO_HELD_ROOT is
# the checkout the top-level run names). G72 holds its own tests the same way. A hand-run names no store: all run.
export DGO_HELD_ROOT="${DGO_HELD_ROOT:-${REPO_ROOT}}"
held_key=""; held_dir=""; nheld=0; ignored=" "
if [ -n "${DGO_HELD_STORE:-}" ]; then held_key="$(python3 scripts/ci/held.py key)"; fi
# a run cancelled before its end (a step-aside) leaves its list behind: the next run sweeps those 12 hours old, as
# n8n_blueprint.prune_stale does its caches — no EXIT trap here, it would replace the blueprint cache's own
[ -z "${held_key}" ] || find "${TMPDIR:-/tmp}" -maxdepth 1 -name 'gates-held.*' -mmin +720 -exec rm -rf {} + \
  2>/dev/null || true
if [ -n "${held_key}" ] && held_dir="$(mktemp -d "${TMPDIR:-/tmp}/gates-held.XXXXXX")"; then
  if [ "${lane}" != slow ]; then
    printf '%s\n' "${SELF_TESTED[@]}" | python3 scripts/ci/held.py held --kind self-test --key "${held_key}" \
      | sed 's/^/self-test	/' >> "${held_dir}/held"
  fi
  for g in "${GATES[@]}"; do in_lane "${g}" && printf '%s\n' "${g}"; done \
    | python3 scripts/ci/held.py held --kind gate --key "${held_key}" | sed 's/^/gate	/' >> "${held_dir}/held"
  n="$(grep -c . "${held_dir}/held" 2>/dev/null)"
  [ "${n:-0}" -eq 0 ] || echo "gates: ${n} unit(s) passed on this tree (${held_key%%.*}) with these tools before, and are held"
else
  held_key=""
fi
is_held() {   # $1 self-test|gate, $2 the gate: prints why it is held, and 0 when it is
  [ -n "${held_dir}" ] && [ -s "${held_dir}/held" ] || return 1
  awk -F '\t' -v k="$1" -v n="$2" '$1 == k && $2 == n { print $3; f = 1; exit } END { exit !f }' "${held_dir}/held"
}
passed() {    # $1 self-test|gate, $2 the gate: a pass this run had, kept at the end for the runs after it
  [ -z "${held_dir}" ] || printf '%s\t%s\n' "$1" "$2" >> "${held_dir}/passed"
}

# ── G65's plan is DERIVED, and this lane renders it before asking about it (DGO-3095) ────────────────
# `.generated/cpu-budget.yml` is the CPU plan G65 judges (scripts/refactor/cpu-budget-lint.py): it is written by
# `scripts/perf-profile-apply`, which `dgo run` calls — so it is as old as the last bring-up. On 2026-12-09 a lane on
# the HP reported G65 red for that reason alone: the enabled set had changed since the last `up`, the plan still said
# "declare 40.55 vCPU" while the declarations said 39.65, and a stale derived file was being reported as an office
# whose caps exceed its machine. The remedy the gate itself names is the render, so the lane runs it, from the SAME
# declarations the gate reads: nothing is hidden (an over-budget office still gets a plan scaled to its budget, and the
# gate still refuses a plan rendered for another set or another profile), and no proof depends on when someone last
# ran `dgo run`. A profile with no CPU envelope renders nothing, which the gate then says in its own words.
if in_lane cpu-budget-lint; then
  python3 scripts/refactor/cpu-budget-lint.py --render .generated/cpu-budget.yml >/dev/null 2>&1 || true
fi

# Each line says its seconds (DGO-2123): where a proof's half hour goes is read off the log, not guessed. The self-tests
# run in the fast lane (all 66 took 29 s), the gates in their lane (SLOW, above).
fail=0; failed=(); began=${SECONDS}; ran=0; tested=0
# THE REGISTRY FIRST, in the lane that runs the self-tests (DGO-3389): every verdict below is a verdict on this list, and
# the check that the list holds had one caller, a step of a workflow that ran on no live branch. A red here is a failure
# of the run, named `gates-registry` in the `  FAIL  <gate>  (N s)` line the log readers parse (apps/ci/ci.py and
# apps/bs-group's collect.py), with the check's own lines; it never stops the gates after it.
if [ "${lane}" != slow ]; then
  t=${SECONDS}
  if out=$(registry_check 2>&1); then
    printf '  registry  holds: %s gates, %s self-tests  (%s s)\n' "${#GATES[@]}" "${#SELF_TESTED[@]}" "$((SECONDS - t))"
  else
    echo "  FAIL  gates-registry  ($((SECONDS - t)) s)"; printf '%s\n' "${out}" | sed 's/^/      /'
    fail=$((fail+1)); failed+=("gates-registry")
  fi
fi
# A self-test's output, kept to be compared with the gate's own run below (DGO-3470): a gate that does not know
# `--self-test` runs its ordinary check, exits 0 and was counted as a passed self-test — agent-door-routes-lint and
# coarse-target-lint did, for two days. Two indexed arrays, not an associative one: the Mac's bash is 3.2.
st_names=(); st_outs=()
# what a red printed: its last <n> lines, and before them every line that names a failure (`FAIL x`, `[FAIL] x`,
# `SELF-TEST FAIL: x`). G72 named 5 of 22 on 2026-12-29, after three hours; a self-test of 40 checks named none.
its_failures() {
  awk -v last="$1" '{ l[NR] = $0 }
    END { for (i = 1; i <= NR; i++) if (i > NR - last || (l[i] ~ /^ *\[?(SELF-TEST )?FAIL[]:]* +[^ ]/ && ++n <= 100)) print "      " l[i] }'
}
if [ "${lane}" != slow ]; then
  for g in "${SELF_TESTED[@]}"; do
    t=${SECONDS}; tested=$((tested+1))
    if why="$(is_held self-test "${g}")"; then
      printf '  self-test  %s  (0 s)  held: %s\n' "${g}" "${why}"; nheld=$((nheld+1)); continue
    fi
    if ! out=$(python3 "scripts/refactor/${g}.py" --self-test 2>&1); then
      echo "  SELF-TEST FAIL  ${g}  ($((SECONDS - t)) s)"; printf '%s\n' "${out}" | its_failures 6
      fail=$((fail+1)); failed+=("${g}:self-test")
    else
      # the gate's name first, as a PASS line says it: a self-test's last line often does not name its gate, and the
      # release page reads the run's own log to list every one (DGO-3579)
      printf '  self-test  %s  (%s s)  %s\n' "${g}" "$((SECONDS - t))" "$(printf '%s' "${out}" | tail -1)"
      st_names+=("${g}"); st_outs+=("${out}"); passed self-test "${g}"
    fi
  done
fi
# The self-test's output word for word the gate's own (without --strict) is not a self-test: the flag was ignored.
selftest_was_plain_run() {
  local i
  [ "${#st_names[@]}" -gt 0 ] || return 1    # the slow lane runs no self-test; an empty array under set -u is fatal on bash < 4.4
  for i in "${!st_names[@]}"; do
    [ "${st_names[$i]}" = "$1" ] && [ "${st_outs[$i]}" = "$2" ] && return 0
  done
  return 1
}
# THE RUNNER, SAID AT THE SLOW LANE'S START (DGO-3836): its load, cores and free memory, and each G72 test whose own
# budget its measured time at this load would pass. That is said here, before G72's hour, not read off a red two
# hours later: v0.4.3's seventh candidate was red twice with every check passing, on a Dell at load 18–35 (2026-12-20).
if [ "${lane}" != fast ] && in_lane plane-tests-lint; then
  python3 scripts/refactor/plane-tests-lint.py --reach 2>&1 || true
fi
for g in "${GATES[@]}"; do
  in_lane "${g}" || continue
  strict=""; case " ${STRICT[*]} " in *" ${g} "*) strict=--strict ;; esac
  t=${SECONDS}; ran=$((ran+1))
  if why="$(is_held gate "${g}")"; then
    printf '  PASS  %s  (0 s)\n      held: %s\n' "${g}" "${why}"; nheld=$((nheld+1)); continue
  fi
  if out=$(python3 "scripts/refactor/${g}.py" ${strict} 2>&1); then
    printf '  PASS  %s  (%s s)\n' "${g}" "$((SECONDS - t))"; passed gate "${g}"
    # a pass that names a test which passed only ALONE (G72 several at a time) says so here, where the log is read
    # — a passing gate's own output is not shown, and the name would be lost (the second reader of 33fb4e34f)
    while IFS= read -r line; do
      printf '      %s\n' "${line}"
      [ -z "${GITHUB_ACTIONS:-}" ] || echo "::warning title=${g}::passed only alone (it shares something with another test): ${line#*ALONE}"
    done < <(printf '%s\n' "${out}" | grep -E '^  ALONE ' || true)
    # …and G72's ten slowest tests and its longest directories (one worker each), so the next cut of the proof's
    # longest gate is chosen from its own log
    printf '%s\n' "${out}" | grep -E '^  the (slowest|longest directories): ' | sed 's/^/      /' || true
    # …and what its tests left at exit — a line to the internet, a thread that died, a daemon still running
    # (DGO-3654, scripts/ci/test_guard.py): the release owner reads it here before a candidate, not after a crash
    printf '%s\n' "${out}" | grep -E '^  GUARD ' | head -80 | sed 's/^/      /' || true
  else
    printf '  FAIL  %s  (%s s)\n' "${g}" "$((SECONDS - t))"; printf '%s\n' "${out}" | its_failures 8
    fail=$((fail+1)); failed+=("${g}")
  fi
  if [ -z "${strict}" ] && selftest_was_plain_run "${g}" "${out}"; then
    echo "  SELF-TEST IS THE PLAIN RUN  ${g} — its --self-test printed exactly what the gate prints: the flag is ignored"
    fail=$((fail+1)); failed+=("${g}:self-test-ignored"); ignored="${ignored}${g} "
  fi
done

# the passes this run had, kept for the runs after it — never a gate or self-test whose self-test is the plain run, and
# a self-test only beside its gate's pass (or held) in this run, where its gate is in this lane: a self-test kept
# beside a red gate would be held on the rerun, and the plain-run comparison above would have nothing to compare
if [ -n "${held_dir}" ]; then
  free=" "; for g in "${SELF_TESTED[@]}"; do in_lane "${g}" || free="${free}${g} "; done
  for kind in self-test gate; do
    if [ -s "${held_dir}/passed" ]; then
      cat "${held_dir}/held" "${held_dir}/passed" 2>/dev/null \
        | awk -F '\t' -v k="${kind}" -v bad="${ignored}" -v free="${free}" '
            $1 == "gate" { ok[$2] = 1 }
            NF == 2 && $1 == k { u[++n] = $2 }
            END { for (i = 1; i <= n; i++) if (index(bad, " " u[i] " ") == 0 &&
                    (k == "gate" || (u[i] in ok) || index(free, " " u[i] " ") > 0)) print u[i] "\tPASS" }' \
        | python3 scripts/ci/held.py keep --kind "${kind}" --key "${held_key}"
    fi
  done
  rm -rf "${held_dir}"
fi

echo
[ "${nheld}" -eq 0 ] || echo "gates: ${nheld} held — each passed on this tree with these tools before (scripts/ci/held.py)"
of=""; [ "${lane}" = all ] || of=" — the ${lane} lane (${ran} of ${#GATES[@]} gates)"
echo "gates: $((SECONDS - began)) s in all${of}"
if [ "${fail}" -eq 0 ]; then
  echo "gates: ${ran}/${ran} PASS (+${tested} self-tests)${of}"
else
  echo "gates: ${fail} FAILING — ${failed[*]}${of}"
fi
exit "$((fail > 0))"
