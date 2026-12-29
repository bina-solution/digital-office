#!/usr/bin/env python3
"""run-gates — the sanctioned way to run gates on this repo, because `$?` lies here.

    python3 scripts/refactor/run-gates.py                 # the n8n/blueprint gate set
    python3 scripts/refactor/run-gates.py --all           # every gate in scripts/refactor/
    python3 scripts/refactor/run-gates.py G44 app-tag-lint  # by number or by script stem
    python3 scripts/refactor/run-gates.py --self-test     # prove the harness itself

WHY THIS EXISTS — a verification tool that reports false green is worse than no tool.

On the Windows-host/WSL setup this repo is developed on, the exit status of a command run
through `wsl.exe bash -lc '...'` is **not reliably propagated back to the caller**. Measured
on 2026-08-06, same host, same shell:

    wsl bash -lc 'exit 7'            -> rc=7   correct
    wsl bash -lc 'false; echo $?'    -> 0      WRONG
    wsl bash -lc 'python3 scripts/refactor/dead-activation-lint.py; echo "rc=$?"'
                                     -> prints the full G44 FAIL report, then `rc=` (empty)

So the idiom every agent reaches for first — run the gate, read `$?`, report PASS — reports
**PASS on a gate that just printed its own failure**. This is the repo's dominant defect class
(an operation reporting success while doing nothing) reproduced inside the tooling meant to
catch it. One agent reported five gates green this way and had to re-verify all five.

The fix is not a shell idiom. It is: never ask the shell for the status. This harness runs each
gate with `subprocess.run(...)` in-process and reads `CompletedProcess.returncode`, which is the
real waitpid status and cannot be lost by an intervening shell. `--self-test` proves that on this
host by running a known-exit-3 child.

DO NOT write a fourth version of this. If a gate needs different arguments, add it to GATE_ARGS.

Exit status of this script: 0 only if every gate it ran returned 0. Gates listed in KNOWN_RED
are still run and still reported, but do not by themselves fail the harness -- they are the
gates GATES.md documents as deliberately-wired-while-failing. `--strict` ignores KNOWN_RED and
demands everything be green.
"""
from __future__ import annotations

import argparse
import ast
import os
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gates_handoff  # noqa: E402  (DGO-3360: the sandbox handoff)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO = pathlib.Path(__file__).resolve().parents[2]
GATE_DIR = REPO / "scripts" / "refactor"

# Gates that touch n8n blueprints / workflow wiring — the default set, cheap and static.
N8N_SET = [
    "dead-activation-lint",
    "dangling-workflow-ref-lint",
    "trigger-schema-drift-lint",
    "switch-fallback-lint",
    "driver-dispatch-drift-lint",
    "workflow-input-lint",
    "app-tag-lint",
    "noop-success-lint",
    "n8n-loop-order-lint",
    "legacy-ref-lint",
    "tracked-secret-lint",      # G92 - no private key or provider token in a tracked file (.env.ex', a secret's shape)
    "env-template-secret-lint",  # G93 - the template carries no secret; env-secrets.py names every secret key (DGO-1220)
    "webhook-auth-lint",        # G97 - an ACTIVE webhook the edge publishes authenticates or is closed to
                                #       the internet (DGO-1603). Red on arrival: 12 active open webhooks in the
                                #       tree; see KNOWN_RED.
    "checkout-owner-lint",      # G94 - the checkout's owner can write every path a session writes (DGO-1324); one owner passes
    # G42 direct-db-write-lint / G43 single-identity-lint RETIRED 2026-08-07 — they mandated
    # `indoxDataGateway01` / `indoxIdentity01`, an agent-invented design the owner rejected and
    # which was disarmed. See GATES.md.
    "drive-connection-lint",
    "source-id-lint",
    "tenancy-lint",
    "fixture-live-key-lint",
    "value-domain-lint",         # G54
    "endpoint-credential-lint",  # G55
    "fixture-delete-scope-lint", # G58
    "dead-fallback-lint",        # G59
    "one-branch-guard-lint",   # G60
    "mail-connection-lint",      # G62 — FOUND UNWIRED 2026-08-09. The gate existed, self-tested
                                 #       and was named by no runner at all — the exact defect
                                 #       G61's comment above describes, sitting in the same
                                 #       directory. KNOWN FAILING and NOT added to
                                 #       gates.sh/ci-verify.yml: reddening the required lanes is
                                 #       the owner's call. Here it is at least visible and runnable.
    "profile-passthrough-lint",  # G57/G31 — FOUND UNWIRED 2026-08-09 by unwired_gates(), the last
                                 #       one left. GREEN as measured the same day (5 profiles, 7
                                 #       knobs, 270 vars), static, no stack — so there was no
                                 #       reason for it to be unwired beyond nobody having added the
                                 #       line. Wiring a green gate costs one run and removes the
                                 #       only remaining check in this directory whose evidence was
                                 #       an absence.
    "credential-blank-lint",     # G63 — a push must never PATCH an empty secret over a live
                                 #       credential. Static: reads the hook + blueprint + .env.ex,
                                 #       never the untracked .env and never the stack.
    "test-registry-scope-lint",  # G64 — a test may only drive its OWN registry, bound to a LOCAL
                                 #       connection. Landed GREEN 2026-08-09 together with the
                                 #       three blueprint fixes it describes, and proven by
                                 #       re-introducing the real defect into the real file
                                 #       (sv3Inject3x001's live-registry read + conditional
                                 #       spread), watching it fail naming both nodes, then
                                 #       restoring to a byte-identical sha256.
    "open-destructive-webhook-lint",  # G67 - written 2026-08-24 and, in the exact mistake the
                                 #       LIVE_SET comment below describes, left wired into
                                 #       NOTHING for a day. Caught by this harness's own
                                 #       unwired_gates() check, which is the second time that
                                 #       check has earned its place. Static: it walks the
                                 #       executeWorkflow graph in the blueprints and needs no
                                 #       stack. It is KNOWN_RED, see below.
    "shipped-tenant-data-lint", # G56 - measured GREEN (206 hits, all within the 206-hit
                                #       baseline). Its GATES.md row claimed lanes "ci,
                                #       fresh" while NO runner invoked it - a promise in
                                #       the file that nothing kept, found by unwired_gates().
    "app-coupling-lint",        # G102 (by its own docstring; it declared G33 until 2026-11-03, when
                                #       the duplicate-number check learned to read this spelling —
                                #       G33 is state-writer-lint's) - an app may not name another app's
                                #       id in code; waivers live in platform/app-coupling-waivers.yaml.
                                #       Written 2026-08-12, wired 2026-09-03: found by unwired_gates()
                                #       and RED on arrival (console→chat, data-management→indox/n8n),
                                #       so it is KNOWN_RED below rather than silently green.
    "decide-lane-reachability-lint",  # G104 - every Action Router lane must have a decide
                                #       that returns it, and every decide return must have a lane.
                                #       Written 2026-08-30, wired 2026-09-03, RED on arrival: 10 router
                                #       lanes no decide feeds (11 before source_feedback, fed by a
                                #       concatenated name, was exempted with its executed proof).
                                #       Those are the nodes a 100%-coverage run
                                #       can never touch, which is why the gate is wired the same day
                                #       the coverage bar was raised; KNOWN_RED until each lane is
                                #       removed or its decide branch restored (owner's call per lane).
    "rules-lib-parity-lint",    # G71 - the mail organizer's browser-side rule evaluator
                                #       (mailview/static/rules-lib.js) must be byte-identical
                                #       to the engine's (mailLabelEngine01) helper and builder
                                #       regions, so the preview a user sees is the verdict the
                                #       engine will reach. Static: reads two files. Wired the
                                #       day it was written (2026-09-03) - unwired_gates() named
                                #       it within the hour, which is the harness doing its job.
    "identity-header-lint",     # G86 - the consumers of the `X-authentik-*` identity-header family,
                                #       enumerated MECHANICALLY (file:line, and the file count it
                                #       scanned) and checked against the manifests that declare them.
                                #       Written 2026-10-09 as step 0 of `core-006` (authentik -> a Go
                                #       forward-auth): the survey behind that note counted 10 runtime
                                #       consumers where the `identity` capability graph admitted 3.
                                #       Static and office-free: no network, no stack, ~1 s. GREEN with
                                #       five documented waivers; `--strict` names them.
    "exposure-lint",            # G84 - what reaches a HOST interface, from the compose files alone:
                                #       a port published on 0.0.0.0 (the doc's one front door is 80/443;
                                #       a debug port goes on 127.0.0.1), an engine socket held read-write
                                #       where `:ro` would do, and `privileged` / a root override of a
                                #       Dockerfile's own USER. Wired the day it was written (2026-10-09),
                                #       because `unwired_gates()` had named every gate that was not.
                                #       Static and office-free; the pentest behind `rap-009` measured
                                #       the same facts live (traefik publishing 6379/15432 on 0.0.0.0,
                                #       the socket read-write in six containers) and this is the half a
                                #       NEXT COMMIT meets. GREEN with 5 known red + 8 justified, each
                                #       named with its reason on every run; `--strict` fails on all 13.
    "link-write-guard-lint",    # G85 - AGENTS.md rule 8's enumerator for the routes of the app plane
                                #       that write THIS office's state, asked whether each refuses a
                                #       caller that arrived over a link. §9 of the pairing contract
                                #       says a request that crossed a link cannot write this office's
                                #       own state, and named the class; measured 2026-10-09 (DGO-49)
                                #       EIGHT of its routes answered a linked caller (enable without
                                #       `restore`, disable, archive, unarchive, uninstall, move,
                                #       catalog/install, POST /api/reconcile) while the §9 tests asked
                                #       about two. Routes are read from the file with `ast`, the class
                                #       is computed (a call-graph walk to the write sinks, plus every
                                #       write verb), and an exemption is a written justification that
                                #       FAILS when stale. Static and office-free, ~1 s.
    "counted-plural-lint",      # G89 - a count of one is said as one («1 קונטיינרים» DGO-526,
                                #       «1 פריטים» DGO-530): a Hebrew plural glued to a count. The rule
                                #       is already in the tree (apps/mail/mailview/static/app.js) and
                                #       this is what keeps the rest of it there. Reads a screen's own
                                #       file, a blueprint's jsCode and a compiled front-end's sources;
                                #       comments, vendored files and ALL-CAPS constants are not read,
                                #       and a scan that finds no file fails. The console's 13 sites
                                #       were fixed the day it landed; the other 44 are a BASELINE that
                                #       may only fall (`--update-baseline`, and a count that fell
                                #       without being recorded fails too). Static and office-free, ~2 s.
    "deploy-forward-lint",      # G90 - an office never deploys a tree that drops what it already
                                #       runs (DGO-1016: a converge put vps1 eight days back and 418
                                #       commits went, the cost meter among them). Every script that
                                #       moves a checkout carries the never-back guard; dcx asks the
                                #       machine's ledger before a build or recreate; both are run for
                                #       real over a temporary repository. Office-free, ~3 s.
    "screen-language-lint",     # G149 - a screen's Hebrew with no English beside it only goes down, file by file
                                #       (DGO-3313, the owner, msg 4658: American clients see no Hebrew). A new file
                                #       starts at 0; the rest is a BASELINE that may only fall. Office-free, ~6 s.
    "screen-poll-lint",         # G124 - FOUND UNWIRED 2026-11-28 (the release check's own harness, run on
                                #       batch 160's tree): a screen asks its server again only while somebody
                                #       can see it (DGO-2224). Its default is warn (exit 0), the staged first
                                #       release; --strict is for when the WARN lines are gone. Office-free.
    "context-root-lint",        # G126 - the office's context lives in context/ (DGO-2683, the owner: «never use [.claude]
                                #       again»): .claude/ tracks only Claude Code's own files, nothing sits under an
                                #       old context root, and no tracked text names one as a path. Office-free.
    "site-copy-lint",           # G125 - FOUND UNWIRED 2026-11-28, as G124: digital-office.co.il has ONE tracked
                                #       source (C15, v040-1015). Offline here (one place, no backup or dot-file,
                                #       no second copy of a page); `--live` against vps1 is the release's «site»
                                #       row's business, not a push's. Office-free.
    "error-tracking-lint",      # G128 - an app that declares its error tracking starts it (DGO-3155): 21 of 35
                                #       declare sentry_platform and never call the SDK's init. Its default is warn
                                #       (exit 0), the staged first release; --strict when the WARN lines are gone.
                                #       Reads every manifest and the apps' own sources, ~1 s. Office-free.
    "emoji-lint",               # G129 - the office says nothing with an emoji (DGO-3151, the owner's msg 3903): 478
                                #       lines in 36 apps on 2026-12-10. Warn (exit 0) until 0, then --strict. Reads
                                #       every tracked source of apps/ and platform-base/, ~2 s. Office-free.
    "owner-words-lint",         # G130 - a screen says the owner's word, not the one he overruled (msg 2827:
                                #       «יישום», not «אפליקציה»): 3 screens still said it on 2026-12-10 (DGO-3095
                                #       cell 8.6), fixed; strict from its first run. Reads ~333 screen files, <1 s.
]

# Gates that REQUIRE A LIVE STACK. They are not in N8N_SET because a stackless lane would fail
# them by design — and, correctly, they refuse to pass when they cannot reach the thing they
# check, so they cannot be run speculatively either.
#
# THIS LIST EXISTS BECAUSE ITS ABSENCE WAS THE BUG. `published-drift-lint` (G61) was written,
# self-tested 5/5, argued out of the static set for good reasons — and then wired into nothing at
# all. A gate that exists, passes its own self-test and is never invoked is exactly the defect
# class this repo spent 2026-08-07 cataloguing, reproduced inside the tooling built to catch it.
# `--live` is its home; `unwired_gates()` below is what stops the next one.
#
# ...AND A LIST IS NOT A CALLER. For six weeks nothing invoked `--live` either: every gate here
# counted as wired, and none of them ran unless somebody typed it. `dgo baseline` runs this lane
# as `P3 live-gates` since 2026-10-07 — the day two of the five turned out to be looking at
# nothing where they did run (a ported office, an office without indox).
LIVE_SET = [
    "published-drift-lint",      # G61 — draft vs published body; needs the n8n database
    "declared-host-routing-lint", # G70 — a hostname .env DECLARES must have a router. The
                                 #       failure it catches comes up GREEN: traefik healthy,
                                 #       console router fine, then a bare 404 from authentik at
                                 #       first login because its outpost matches providers by
                                 #       external_host. Live-only: it reads docker labels.
                                 #       Also asked by `dgo run` at the end of a whole-stack
                                 #       bring-up (--quiet, said not fatal).
    "declared-db-objects-lint",  # G69 — every object a tracked .sql DECLARES must EXIST after
                                 #       onboard. dashboard-stats-schema.sql declared two tables
                                 #       and a trigger function that NOTHING applied, so no fresh
                                 #       deploy ever had them and the INDOX dashboard 404d out of
                                 #       the box. Live-only by nature: the question is what the
                                 #       DATABASE contains, which a stackless lane cannot answer.
    "dock-fit-lint",             # Dock capacity (no number yet) — the desktop dock's row is a function
                                 #       of the VIEWPORT, not of how many apps exist
                                 #       (issues/console-desktop-dock-overflows-its-pill-and-hides-17-
                                 #       apps.yaml: 17 of 40 tiles were unreachable by pointer). Static
                                 #       invariants + the arithmetic test always; the rendered
                                 #       measurement at 1294/1440/1920 when a console answers.
                                 #       WIRED 2026-10-05 IN WARN MODE for one release (design doc §8.5,
                                 #       AGENTS.md's staged rollout): GATE_ARGS passes --live --warn, so a
                                 #       failed measurement is printed and exits 0. The flip is removing
                                 #       --warn from GATE_ARGS, and nothing else.
    "env-drift-lint",            # G68 — containers created BEFORE the current .env are running on
                                 #       stale config. Needs docker: it inspects each container's
                                 #       baked env, so a stackless lane has nothing to inspect and
                                 #       it refuses to pass rather than reporting green over zero.
                                 #       Wired here on the day it was written, because the comment
                                 #       above this list is about exactly the mistake of not doing
                                 #       so. Found a live defect on its first run: connections
                                 #       still carried CONSOLE_BASE_URL=console2.localhost while
                                 #       .env said console3, so it built links to a host that no
                                 #       longer existed.
    "plane-tests-lint",          # G72 — here with --in-images (LIVE_ARGS): the static lane runs the
                                 #       tests this machine can run; an OFFICE also has the images,
                                 #       so a test that needs its app's packages (the console's 17,
                                 #       data-management's pull) is run in a throwaway container of
                                 #       that image — 16 of 46 files were run by no lane at all.
    "desktop-windows-lint",      # G81 — here with --live (LIVE_ARGS): flow-qa's `windows` suite (every
                                 #       screen in desktop mode's window, as opened and at its smallest,
                                 #       photographed) and `connect` are RUN against the office. A suite
                                 #       is run by whoever remembers it: `connect` was red for a day.
    "webhook-auth-lint",         # G97 — here with --live (LIVE_ARGS): the same rule on the office's own
                                 #       n8n rows, the published bodies it runs. The tree is what a push
                                 #       WOULD publish; the database is what the edge publishes now, and
                                 #       a workflow with no blueprint is only there (DGO-1603 step 3).
    "public-route-lint",         # G116 — here with --live (LIVE_ARGS): every router the office's edge
                                 #       serves (its running containers' labels and traefik's file
                                 #       provider) is behind the sign-in, serves nothing, is one of the
                                 #       platform's own doors, or has hosts the office's `public:` names.
                                 #       The manifests are what it could serve; the edge is what it does
                                 #       (DGO-1177 stage 2: vps1's 13 open routers, the MacBook's 0).
    "fresh-office-lint",         # G123 — here with --warn (LIVE_ARGS): the office's .env holds no secret of
                                 #       the template, and every router its COMPILED routing serves with no
                                 #       sign-in is in its `public:` (v040-123). It needs an office (its .env and
                                 #       .generated/), not an engine; run by its number (pre_tag.py --gates, the
                                 #       release's «closed» row) it fails on what it names, here it names it.
    "stopped-app-lint",          # G138 — here with --live (LIVE_ARGS): an app switched on whose container is
                                 #       stopped for more than 10 min with nobody named (no `dgo apps stop` hold) —
                                 #       Examplex's «קלוד דסקטופ», two days (DGO-3573). Its static half is ci's.
]

# What a gate is given in the live lane ON TOP of GATE_ARGS: the same script asked the question
# only an office can answer.
LIVE_ARGS = {
    "plane-tests-lint": ["--in-images"],
    "desktop-windows-lint": ["--live"],
    "webhook-auth-lint": ["--live"],
    "public-route-lint": ["--live"],
    "fresh-office-lint": ["--warn"],     # G116's live lane warns on the same open routers; the release gate does not
    "stopped-app-lint": ["--live"],
}

# Extra flags a gate needs, mirroring how scripts/ci/gates.sh invokes it (its STRICT list; `gates.sh --verify-ci` holds
# the two equal — until DGO-3389 this mirrored ci-verify.yml's steps, a workflow that ran on no live branch).
GATE_ARGS = {
    "dock-fit-lint": ["--live", "--warn"],
    "ownership-lint": ["--strict"],
    "layering-lint": ["--strict"],
    "blueprint-dep-lint": ["--strict"],
    "capability-use-lint": ["--strict"],
    "desktop-doors-lint": ["--strict"],
    "moved-service-lint": ["--strict"],   # G142 (DGO-3808): its list was empty when it landed
}

# Documented in GATES.md as "KNOWN FAILING ... wired anyway". Reported, not counted as a
# regression. Anything NOT on this list going red is a regression this harness must catch.
KNOWN_RED = {
    # G9 layering-lint sat here for a few hours on 2026-10-07 (5 findings under --strict, which
    # scripts/ci/gates.sh had not been passing). The reason written then — "INDOX extractors parked
    # in the central blueprint; move them to apps/indox on an office that runs INDOX" — did not
    # survive investigation, which is what this roster demands: the five were RETIRED extractors
    # that nothing calls, brought back into the base by `pull all` from instances that still held
    # them. They left with apps/n8n/retired-workflows.txt and G9 is green.
    # G42/G43 were here and are RETIRED, not merely un-listed: a gate whose premise was deleted
    # does not belong on a "known red" roster either. Keeping them here would have preserved the
    # exact thing that made them harmful — a permanent red nobody can act on.
    # G45 n8n-loop-order-lint was here and is now GREEN — removed 2026-08-07, deliberately.
    # Its 3 "known red" findings were not cosmetic: 1 was a live defect (mailLabelEngine01 took
    # 12m28s for 10 items because the loop drained before its work lane ever ran), 1 was in dead
    # code, and 1 was a FALSE POSITIVE the gate itself was manufacturing by comparing targets
    # across mutually-exclusive output indices. Sitting on this roster is what let a real
    # user-visible bug read as background noise for weeks. A gate parked here must have a reason
    # that survives someone actually investigating it — these did not.
    # G97 webhook-auth-lint — red on arrival for a REAL reason (DGO-1603): measured on vps1 from its
    # own n8n database, eight active webhook nodes over seven paths answered the public host with
    # `authentication: none` — INDOX's `incoming_document` (create and read), `mail-api/doc-context`
    # (a client's document context, 21 runs in 30 days), `meet-recordings` (1911 runs: it fetches an
    # audio URL and writes Plane items) and three `sync-*-e2e-lane` runners. It is parked rather than
    # fixed here for G67's reason exactly: closing each one is a change to that app's own blueprint
    # with a caller to name first, and the sweep belongs with the session that holds those files. The
    # gate counts 12 in the TREE because an office imports only the subset it runs. The sweeps landed:
    # un-parked 2026-11-11 (below) — the live lane never excused it (known_red_for), the tree now does not.
    # G67 open-destructive-webhook-lint left this list on 2026-11-10 (the release, DGO-969): DGO-433's five
    # (indox-manage, query, mail-api/doc-context, sync-kernel-e2e-lane, sync-sources-e2e-lane → indoxApi01's
    # 'PG Delete', which runs only on INLINE_ACTION='DELETE' and no caller sends) are its KNOWN_REACH now, in
    # the gate, where the CI's gates.sh reads them — this list is not read there, so CI stayed red. The
    # measurement and the paired change that closes them (authentication with the BFF's _svc_call, the owner's
    # word on the VPS's exposure) are DGO-1759.
    "mail-connection-lint",      # G62 — 3 n8n call sites as read on 2026-10-07. From 2026-08-16
                                 #       until then its n8n half globbed `*.json`, scanned zero
                                 #       workflows, and this gate PASSED while sitting on this
                                 #       roster — a known red that went green with nobody fixing
                                 #       it, and nobody asking why. The history, as written then:
                                 #       13 n8n call sites with no explicit connection_id (was 16
                                 #       before the three `/organizer/settings` FALSE findings were
                                 #       removed 2026-08-09: that route is exempt in the service by
                                 #       design and the gate was demanding an id mailapi does not
                                 #       want). Confirmed LIVE, not theoretical: mailapi's access
                                 #       log returns 404 for a message id with `connection_id=`
                                 #       empty and 200 for the SAME id with an explicit one, and
                                 #       that 404 is a running n8n error class. Fixing it means
                                 #       editing 13 automation call sites plus the `mail-private`
                                 #       registry row (whose declared id has not existed since the
                                 #       local instance was removed) — a push-and-verify job of its
                                 #       own.
                                 #
                                 #       THE PYTHON HALF IS NOW GREEN AND THAT IS A NEW FACT, not a
                                 #       continuation: until 2026-08-09 this gate's Python glob was
                                 #       `apps/*/app/**/*.py`, which matches `apps/indox/app/…` and
                                 #       NOTHING ELSE — 47 of 209 first-party app files. It read
                                 #       green over `apps/mail/mailview/app.py`'s twelve bare
                                 #       canonical-op calls for as long as they existed, and those
                                 #       twelve took the client's mail UI to 500 the moment the
                                 #       service-side guard landed. Re-measured after the glob fix:
                                 #       338 files scanned, the pre-fix mailview reproduces 14
                                 #       findings, the fixed one reproduces 0.
    "one-branch-guard-lint",     # G60 - 1 finding, and it is this gate author's own
                                 #       code: the `else if (Array.isArray(j.ids))` branch
                                 #       kept in indoxV2GDocTest01/Batch Config "so the
                                 #       guard stays total" is dead, because `ids` is a
                                 #       string literal. A genuine finding - whether
                                 #       defensive totality justifies a provably-dead
                                 #       branch is a house-style call, not the gate being
                                 #       wrong. Left red until that is decided.
    "app-coupling-lint",         # G102 — 3 cross-app references (console→chat, data-management→
                                 #       indox/n8n), unwaived. Wired 2026-09-03 red rather than
                                 #       left unwired green; each needs a waiver with a reason or
                                 #       a manifest lookup — not this release's scope.
    "decide-lane-reachability-lint",  # 11 dead router lanes + 12 advisory no-lane returns,
                                 #       measured 2026-09-03 the day the gate was wired (10 dead
                                 #       lanes on 2026-11-11). Each is an owner decision (remove
                                 #       the lane / restore the branch).
    # G97 webhook-auth-lint, G53 swallowed-subcall-lint, G59 dead-fallback-lint and G50 dropped-signal-lint
    # left this roster on 2026-11-11 (core-android, deep-scan row 4): measured GREEN on mac-dgo's head with
    # node in a vps1 probe (the TypeScript blueprints compiled by apps/n8n/tooling) — G97 «every active webhook
    # either authenticates or is closed» (94 blueprints, 29 active webhook nodes: the sweeps landed), G53 84
    # swallowing sub-calls every one read, G59 no unreachable branch, G50 every dropped signal declared. On
    # this roster a regression in any of them would have read as background noise; off it, it is red.
    # G41 switch-fallback-lint and G46 drive-connection-lint were listed KNOWN FAILING in
    # GATES.md but measured GREEN on 2026-08-06 — left off this list so they stay enforced.
    # G44 dead-activation-lint went green the same day (whatsappSendDoc01 deactivated).
    #
    # G83 embed-route-lint sat here for a few hours on 2026-10-12 as a MIGRATION, not a wrong gate: the
    # owner asked that the console URL be the state of the office in EVERY app, and the gate was the
    # list of what was left. Seven rounds later it went GREEN and left this roster — which is what the
    # roster is for: 15 embedded apps, 13 keeping their screen in their own URL (drive, computers,
    # alerts, my-docs, connections, dgo-extend, any-concurrency converted that night) and 2 named
    # allowances (`hello-bina` answers one fixed sentence; `machine` is a live dashboard with nothing
    # to select), each with its reason inside the gate.
}

# Scripts under scripts/refactor/ that are not gates (libraries, generators, self-tests).
# `n8n-position-restore` is a working-tree repair tool, not a gate: it compares against HEAD, so it
# is trivially green on any committed tree and would report nothing useful in CI. The invariant it
# protects is enforced in CI by G45 (`n8n-loop-order-lint`), which reads only the file in front of it.
NOT_A_GATE = {"n8n-layout", "n8n-position-restore",
              "run-gates",
              # A real lint (charset must be in the first bytes of <head>) that is
              # wired into nothing, and GATES.md already says so under "Files in this
              # directory that are NOT gates". Declared here so unwired_gates() stops
              # reporting what the file already admits -- an honest exclusion, not a
              # silenced finding.
              "charset-first-lint",
              # The blueprint READER every gate imports (`from n8n_blueprint import load`). It has
              # a __main__ for ad-hoc inspection, which is what made unwired_gates() list it;
              # a library is not a check.
              "n8n_blueprint",
              # How a gate looks at a running office with a browser (G79, G81): also a library.
              "office_browser",
              # G116's live edge (public-route-lint.py --live imports it): the edge's readers and judge, a library
              # with no __main__ of its own. Listed unwired from dc7e0c778 until this line (DGO-1177).
              "public_route_live",
              # How a gate run inside the Claude app's sandbox goes to a throwaway container (DGO-3360): the
              # harness's own library. Listed unwired from 329170a91 until this line, which made EVERY run of this
              # harness exit 1 with every gate green (DGO-3582).
              "gates_handoff",
              # A REPORT, not a gate (its docstring says why): how much of a UI's Hebrew the language
              # runtime can translate. Thousands of strings are not wrapped yet, so a gate would be red on
              # arrival (DGO-971 lands the runtime a slice at a time).
              # dgo-caller-lint sat here as a MEASURE until `./dgo` was the command (batch 169, cli-102); it is
              # G127 since cli-101 (DGO-2484), a ratchet over dgo-caller-baseline.json run by gates.sh and CI.
              "lang-coverage"}


def gate_number(stem: str) -> str:
    """Best-effort 'G44' for a gate stem, read from its own docstring (the code is the thing
    that runs — GATES.md defers to the script, see GATES.md's own resolution table)."""
    try:
        head = (GATE_DIR / f"{stem}.py").read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return "?"
    # `\d{1,3}`: the registry is past G99 now, and a two-digit pattern made the label of G102/G103/G104
    # the first OLD number their docstring happens to mention (measured 2026-11-09: `red* G33
    # app-coupling-lint`, whose own output said G102). The declared-number parser already read three
    # digits; this one — the display — did not.
    m = re.search(r"\bG(\d{1,3})\b", head)
    return f"G{m.group(1)}" if m else "?"


#: THE TWO SPELLINGS of a declared gate number, both read off LINE ONE of the docstring only:
#:
#:     \"\"\"<stem> — gate G48: <the claim>.\"\"\"      the house form — the number after the word `gate`
#:     \"\"\"G<n> <stem> — <the claim>.\"\"\"          the same claim written the other way round
#:     \"\"\"<stem> — G<n>: <the claim>.\"\"\"         the house form without the word `gate`
#:
#: A declaration is a title line: the number is introduced by `gate ` and followed by a colon, or it
#: OPENS the line and the line goes on to say what the gate is (`"""G42 (re-pointed) -- …` is that
#: same opening written with a note after the number), or it follows the stem and its dash and is
#: followed by a colon. The third spelling was read by nothing until 2026-12-14: agent-door-routes-lint
#: declared `— G129:` two days after emoji-lint had taken G129, and duplicate_numbers() said {} (DGO-3322).
#: Anything not anchored that way on line one is prose — a citation, a history, "gate G9's business,
#: not this one's" — and is deliberately not read.
DECLARED_AFTER_GATE = re.compile(r"\bgate\s+G(\d{1,3})\s*:")
DECLARED_AS_TITLE = re.compile(r"^G(\d{1,3})(?!\d)")
DECLARED_AFTER_STEM = re.compile(r"^[\w.-]+\s+[—–-]+\s*G(\d{1,3})\s*:")


def declared_number(stem: str) -> str | None:
    """The gate number a script DECLARES, from the FIRST LINE of its module docstring.

    Both spellings above are accepted, and NOTHING ELSE: line one of the docstring, parsed with
    `ast` rather than read off the raw text.

    EVERY ONE OF THOSE NARROWINGS IS PAID FOR. The first version of this function scanned the first
    2000 characters of the FILE for `gate G<n>`, and on its first real run it reported three
    collisions of which TWO WERE ITS OWN FALSE POSITIVES: `sso-provider-lint.py` (really G20) was
    credited with G9 because a body comment forty lines down says "gate G9's business, not this
    one's", and a sibling lane's gate was credited with a number it had already renumbered away
    from. A collision report that cannot be trusted is worse than no report, because the next
    person to see one assumes it is noise — which is exactly how the duplicate numbering survived
    this long. Citations live in prose; declarations live on line one.

    THE SECOND FORM WAS MISSED, AND IT COST THE SAME THING AGAIN. Three gates open the other way
    round — `G33 app-coupling-lint —`, `G65 node-coverage-gate —`, `G42 (re-pointed) --` — and a
    parser that read only the house form answered None for each of them. So `duplicate_numbers()`
    returned {} while G33 named two different gates and G65 named two more (measured 2026-11-03):
    a guard that cannot see a claim is a guard that cannot see a collision, and the registry's
    whole purpose — "G<n> failed" names exactly one gate — was broken while this check reported
    clean. Both forms are titles, so both are read; a number anywhere else still is not.
    """
    try:
        src = (GATE_DIR / f"{stem}.py").read_text(encoding="utf-8", errors="replace")
        doc = ast.get_docstring(ast.parse(src)) or ""
    except (OSError, SyntaxError, ValueError) as e:
        # Named, not swallowed: a file the registry cannot read is a fact about the tree, and the
        # defect this catches (an AppleDouble `._x.py` beside the gates, batch 30) is exactly what
        # a silent None would hide.
        print(f"[numbering] {stem}.py cannot be read as python ({e.__class__.__name__}) — "
              f"not counted as a gate's declaration", file=sys.stderr)
        # ValueError: a file this directory holds that is not python at all — measured 2026-11-09
        # (batch 30's merge): a macOS AppleDouble `._<name>.py` beside the gates made `ast.parse`
        # raise "source code string cannot contain null bytes" and took the WHOLE numbering check
        # down with it. A registry that crashes on junk is a registry that reports nothing.
        return None
    first = doc.strip().splitlines()[0] if doc.strip() else ""
    m = DECLARED_AFTER_GATE.search(first) or DECLARED_AS_TITLE.match(first) or DECLARED_AFTER_STEM.match(first)
    return f"G{m.group(1)}" if m else None


def duplicate_numbers() -> dict[str, list[str]]:
    """number -> the >1 gate scripts claiming it.

    WHY THIS IS CHECKED AT ALL. `GATES.md` opens by recording that three numbers were each used
    twice, and resolves them "in favour of whichever script declared the number in its own
    docstring, because the code is the thing that runs". That rule cannot break a tie where BOTH
    scripts declare it — which is the only kind of tie that has actually happened since. On
    2026-08-06 alone: `layer0-lint` and `profile-passthrough-lint` both declare G31; `G49` was
    claimed twice in one session (resolved by renumbering to G50); and two lanes independently took
    G52 and G53 while a third had to move to G54/G55. A duplicated number means "G31 failed" names
    two different gates and a failure cannot be looked up — the registry's whole purpose.

    Reported alongside the gate results rather than instead of them: a harness that refuses to run
    because the numbering is untidy would be its own kind of unhelpful.
    """
    claims: dict[str, list[str]] = {}
    stems = discover_all()
    declared = {stem: declared_number(stem) for stem in stems}
    for stem, n in declared.items():
        if n:
            claims.setdefault(n, []).append(stem)
    # A script that declares no number is claimed by its GATES.md row alone — and that claim was read by
    # nothing: coarse-target-lint's row said G128 (error-tracking-lint's) for two days, under «NOT gates»,
    # and this returned {} (DGO-3470). The docstring stays the authority where there is one.
    for n, stem in table_numbers(stems):
        if declared[stem] is None and stem not in claims.get(n, []):
            claims.setdefault(n, []).append(stem)
    return {n: sorted(s) for n, s in claims.items() if len(s) > 1}


def table_numbers(stems, text: str | None = None) -> list[tuple[str, str]]:
    """(G-number, stem) for every GATES.md row `| G<n> | … | \\`<stem>.py\\` … |` whose script is a gate here."""
    if text is None:
        try:
            text = (GATE_DIR / "GATES.md").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return []
    out = []
    for line in text.splitlines():
        m = re.match(r"^\| (G\d{1,3}) \|", line)
        if not m or line.count("|") < 5:
            continue
        for stem in re.findall(r"`([\w.-]+)\.py`", line.rsplit("|", 3)[-3]):
            if stem in stems:
                out.append((m.group(1), stem))
    return out


def discover_all() -> list[str]:
    return sorted(p.stem for p in GATE_DIR.glob("*.py") if p.stem not in NOT_A_GATE)


def unwired_gates() -> list[str]:
    """Gate scripts that NO runner invokes — not this harness, not scripts/ci/gates.sh's list, no workflow.

    WHY THIS EXISTS. On 2026-08-07 a reverse-check found five gates present in `GATES.md` but
    absent from every runner. It could not have found `published-drift-lint`, because that gate
    was in NEITHER list — a `GATES.md ⊆ runners` check and its reverse both compare two lists,
    and a script missing from both is invisible to either direction. The only reliable basis is
    the FILESYSTEM: every `*.py` in this directory is either a gate someone runs, or declared
    NOT_A_GATE, or a bug.

    That is the same reasoning as `duplicate_numbers()` — do not trust a list, derive the answer
    from the thing that exists — and the same reasoning this repo applied all day to predicates,
    guards and switch branches. A gate nobody runs is a check whose evidence is an absence.
    """
    ci = ""
    for p in (REPO / ".github" / "workflows").glob("*.yml"):
        try:
            ci += p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    # LIVE_SET counts as wired only while something RUNS this harness with --live: the list was
    # there for six weeks with no caller, and every gate in it read as wired the whole time.
    try:
        live_called = "run-gates.py\" --live" in (REPO / "scripts" / "baseline.sh").read_text(
            encoding="utf-8", errors="replace")
    except OSError:
        live_called = False
    wired = set(N8N_SET) | (set(LIVE_SET) if live_called else set()) | set(GATE_ARGS) | gates_sh_list()
    return [s for s in discover_all() if s not in wired and s not in ci]


def gates_sh_list() -> set:
    """The gates scripts/ci/gates.sh runs — THE registry, which the proof (gates-hosted.yml) runs (DGO-3389).

    Until then a gate counted as wired here because ci-verify.yml named it as a step, and ci-verify.yml ran on no branch
    anyone pushed since 2026-08-04: G140 and G144 read as wired the whole time and ran nowhere. The list is read where
    it is held (`gates.sh --list`), never copied. A list that cannot be read wires nothing, so every gate it holds is
    named unwired below — loud, never a silent pass.
    """
    try:
        r = subprocess.run(["bash", str(REPO / "scripts" / "ci" / "gates.sh"), "--list"], capture_output=True,
                           text=True, cwd=REPO, timeout=120, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(r.stdout.split()) if r.returncode == 0 else set()


def known_red_for(live: bool) -> set:
    """A KNOWN_RED reason is about the question the static lane asks. A gate given LIVE_ARGS asks the
    OFFICE a different one (G97: the tree's twelve open blueprints vs the rows this office runs), so
    the tree's reason cannot excuse a red there: in the live lane it is a regression."""
    return {s for s in KNOWN_RED if not (live and s in LIVE_ARGS)}


def run_one(stem: str, live: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GATE_DIR / f"{stem}.py"), *GATE_ARGS.get(stem, []),
         *(LIVE_ARGS.get(stem, []) if live else [])],
        capture_output=True, text=True, cwd=REPO, encoding="utf-8", errors="replace",
    )


def self_test() -> int:
    """Prove the harness reads a real exit status on THIS host, and that it CATCHES a reused number."""
    p = subprocess.run([sys.executable, "-c", "import sys; sys.exit(3)"],
                       capture_output=True, text=True)
    ok = p.returncode == 3
    print(f"  [{'ok ' if ok else 'FAIL'}] subprocess reports a real exit status "
          f"(expected 3, got {p.returncode})")
    # THE NUMBERING CHECK, PROVEN — not promised. `run-gates.py` exited 1 with every gate green for
    # as long as `counted-plural-lint` and `identity-header-lint` both declared G86 (fixed 2026-10-26
    # by moving the former to G89), and the check that says so is derived from the filesystem, so it
    # can be proven here without the real tree: scripts that declare one number must come back
    # named, every one of them, under that number — IN EITHER SPELLING, because on 2026-11-03 two
    # real gates (G33, G65) were claimed twice and this check said {} only because they wrote the
    # number first. A self-test that proves one spelling is a self-test of one spelling.
    import shutil
    import tempfile
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        for stem in ("alpha-lint", "beta-lint"):
            (tmp / f"{stem}.py").write_text(f'"""{stem} — gate G86: a fake, for this self-test."""\n',
                                            encoding="utf-8")
        (tmp / "gamma-lint.py").write_text(
            '"""G86 gamma-lint — the same number, written the other way round."""\n', encoding="utf-8")
        global GATE_DIR
        saved, GATE_DIR = GATE_DIR, tmp
        try:
            dupes = duplicate_numbers()
            (tmp / "beta-lint.py").write_text(
                '"""beta-lint — gate G99: the same script, a number of its own."""\n', encoding="utf-8")
            (tmp / "gamma-lint.py").write_text(
                '"""G98 gamma-lint — a number of its own, in its own spelling."""\n', encoding="utf-8")
            dupes_after = duplicate_numbers()
        finally:
            GATE_DIR = saved
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    d_ok = (dupes == {"G86": ["alpha-lint", "beta-lint", "gamma-lint"]}
            and dupes_after == {})
    print(f"  [{'ok ' if d_ok else 'FAIL'}] gates declaring one number are all named, in both "
          f"spellings ({dupes}), and one number each is silent ({dupes_after})")
    ok = ok and d_ok
    print("\nrun-gates self-test: " + ("2/2 passed" if ok else "FAILED — "
          "subprocess status is unreliable here too, or the numbering check stopped catching"))
    return 0 if ok else 1


def gate_lock_files() -> list[str]:
    """scripts/ci/gates-lock.sh's two files, in its order: every session of this host, then the office's checkout."""
    if os.environ.get("DGO_GATES_LOCK_FILES"):                       # a seam for scripts/ci/test_gates_lock.py
        return os.environ["DGO_GATES_LOCK_FILES"].split()
    out = []
    if os.path.isdir("/run/lock") and os.access("/run/lock", os.W_OK):
        old = os.umask(0)                            # open to all and not sticky: gates-lock.sh says why
        try:
            os.mkdir("/run/lock/dgo-gates", 0o777)
        except OSError:
            pass
        finally:
            os.umask(old)
        if os.path.isdir("/run/lock/dgo-gates") and os.access("/run/lock/dgo-gates", os.W_OK):
            out.append("/run/lock/dgo-gates/lock")
    try:
        common = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        common = ""
    office = os.path.dirname(common) if common else ""
    if office and os.path.isdir(os.path.join(office, "data")):
        old = os.umask(0)
        try:
            os.makedirs(os.path.join(office, "data", ".locks"), exist_ok=True)
            out.append(os.path.join(office, "data", ".locks", "gates"))
        except OSError:
            pass
        finally:
            os.umask(old)
    return out


def _gate_secs(name: str, default: float, least: float) -> float:
    """Seconds from the environment; what is not a number, or under `least` (a poll of 0 never pauses), is the default."""
    try:
        v = float(os.environ.get(name) or default)
    except ValueError:
        return default
    return v if least <= v < float("inf") else default


def _gate_lock_fd(path: str) -> int | None:
    """The lock file, read-only — made only when it is not there: in a sticky directory the kernel refuses an open
    that may create of a file another user made (fs.protected_regular, root too; the second reader)."""
    try:
        return os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        pass
    except OSError:
        return None
    old = os.umask(0)
    try:
        return os.open(path, os.O_RDONLY | os.O_CREAT, 0o666)
    except OSError:
        return None
    finally:
        os.umask(old)


def gates_heavy_slot() -> None:
    """A gate run takes the office's ONE heavy slot before its lock — gates-lock.sh's _gates_heavy_slot, the same rule
    and words (DGO-3146, folded in DGO-3095 cell 5.6; that file says why the load number it replaces was a second rule).
    The slot of the office checkout (HEAVY_LOCKS, when set, as it is), held while this process lives, no pidfile; held,
    DGO_HEAVY_HELD=1 for every child; still busy after DGO_GATES_HEAVY_WAIT (whole seconds, 3600), the run goes anyway,
    saying so. Never waits: DGO_HEAVY_HELD=1, CI=true, DGO_GATES_HEAVY=off; no bash (Windows) is no slot. heavy-hold's
    own lines (who holds it, once a minute) pass to stderr as they come."""
    if os.environ.get("DGO_HEAVY_HELD") == "1" or os.environ.get("CI") == "true":
        return
    if os.environ.get("DGO_GATES_HEAVY", "") == "off":
        return
    import shutil
    hold = REPO / "scripts" / "ops" / "heavy-hold.sh"
    bash = shutil.which("bash")
    if not (bash and hold.is_file()):
        return
    env = {**os.environ, "HEAVY_HOLD_WHILE": str(os.getpid()), "HEAVY_HOLD_PIDFILE": "/dev/null"}
    if not env.get("HEAVY_LOCKS"):
        try:
            common = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                    capture_output=True, text=True, timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            common = ""
        if common and os.path.isdir(os.path.join(os.path.dirname(common), "data")):
            env["HEAVY_LOCKS"] = os.path.join(os.path.dirname(common), "data", ".locks")
    v = os.environ.get("DGO_GATES_HEAVY_WAIT", "")
    cap = str(int(v, 10)) if re.fullmatch(r"[0-9]{1,9}", v) else "3600"
    who = f"gates: {os.environ.get('USER') or os.getuid()} in {os.getcwd()} (pid {os.getpid()})"
    with subprocess.Popen([bash, str(hold), "start", who, cap], env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as p:
        for line in p.stderr:
            print(line.rstrip("\n"), file=sys.stderr, flush=True)
        rc = p.wait()
    if rc == 0:
        os.environ["DGO_HEAVY_HELD"] = "1"
    elif rc == 1:
        print(f"gates: the office's heavy slot is still busy after {cap} s — this gate run goes anyway (DGO-3146)",
              file=sys.stderr, flush=True)


def gate_lock() -> list[int]:
    """ONE GATE RUN AT A TIME on this machine (DGO-3095): scripts/ci/gates-lock.sh says why and how; this is the same
    rule for this runner. Two `run-gates.py --all` side by side took the HP's Windows from 1,947 to 438 MB free in 15
    minutes on 2026-12-09. Returns the held descriptors (kept open for the run; a child does not inherit them). Only
    EWOULDBLOCK is "another run holds it": any other flock error (some network filesystems) is no lock, never a wait."""
    if os.environ.get("DGO_GATES_LOCK_HELD") == "1" or os.environ.get("DGO_GATES_LOCK", "on") == "off":
        return []
    gates_heavy_slot()
    try:
        import fcntl
    except ImportError:                                              # Windows: no flock, no lock
        return []
    limit, poll = _gate_secs("DGO_GATES_WAIT", 7200, 0), _gate_secs("DGO_GATES_POLL", 5, 0.05)
    held = []
    for path in gate_lock_files():
        fd = _gate_lock_fd(path)
        if fd is None:
            continue
        waited, said, got = 0.0, -60.0, False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                got = True
                break
            except BlockingIOError:
                pass
            except OSError:
                break
            if waited - said >= 60:
                try:
                    with open(path + ".holder", encoding="utf-8") as f:
                        who = f.read().strip() or "another session"
                except OSError:
                    who = "another session"
                print(f"gates: waiting for the gate run of {who} — one at a time on this machine ({path})",
                      file=sys.stderr, flush=True)
                said = waited
            if waited >= limit:
                print(f"gates: the gate run before this one still holds {path} after {int(limit)} s — this one runs "
                      "anyway", file=sys.stderr, flush=True)
                break
            time.sleep(poll)
            waited += poll
        if not got:                     # the holder's file still names the run that holds it
            os.close(fd)
            continue
        held.append(fd)
        _gate_holder_line(path)
    os.environ["DGO_GATES_LOCK_HELD"] = "1"
    return held


def _gate_holder_line(path: str) -> None:
    """Who holds it, for the next run's «waiting for …»: written aside and renamed into place, never through a link
    someone else put in the folder (it is open to all; the second reader). Not written is no failure."""
    import tempfile

    try:
        tfd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".holder.", dir=os.path.dirname(path) or ".")
    except OSError:
        return
    try:
        with os.fdopen(tfd, "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o644)
            f.write(f"{os.environ.get('USER') or os.getuid()} in {os.getcwd()}, "
                    f"started {time.strftime('%H:%M')} (pid {os.getpid()})\n")
        os.replace(tmp, path + ".holder")
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("gates", nargs="*", help="gate stems or G-numbers; default = the n8n set")
    ap.add_argument("--all", action="store_true", help="run every gate in scripts/refactor/")
    ap.add_argument("--live", action="store_true",
                    help="run the LIVE_SET — gates that need a running stack")
    ap.add_argument("--strict", action="store_true", help="KNOWN_RED gates count as failures too")
    ap.add_argument("--verbose", "-v", action="store_true", help="print full output of every gate")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        return self_test()

    if a.live:
        gates = list(LIVE_SET)
    elif a.all:
        gates = discover_all()
    elif a.gates:
        by_num = {gate_number(s): s for s in discover_all()}
        gates = [by_num.get(g.upper(), g) for g in a.gates]
    else:
        gates = list(N8N_SET)

    missing = [g for g in gates if not (GATE_DIR / f"{g}.py").exists()]
    if missing:
        print(f"no such gate: {', '.join(missing)}")
        return 2

    held = gate_lock()                                                # noqa: F841 — held open for the whole run
    # Inside the Claude app's sandbox a deadline cannot end a child (DGO-3360): the run goes to a throwaway container
    # that the daemon can kill. The heavy slot and the gate lock are held HERE, across the container's life.
    if os.environ.get("DGO_GATES_IN_CONTAINER") != "1" and gates_handoff.mode() == "container":
        r = gates_handoff.run_in_container(["scripts/refactor/run-gates.py", *sys.argv[1:]], REPO)
        print(f"gates: run in container {r['name']} → {r['status']} (exit {r['exit']}); log {r['log']}")
        return 0 if r["status"] == "pass" else (124 if r["status"] == "timeout" else (r["exit"] or 1))
    regressions: list[str] = []
    known: list[str] = []
    known_red = known_red_for(a.live)
    for stem in gates:
        p = run_one(stem, a.live)
        out = (p.stdout or "") + (p.stderr or "")
        first = next((ln for ln in out.strip().splitlines() if ln.strip()), "")
        red = p.returncode != 0
        tag = "PASS" if not red else ("FAIL" if (a.strict or stem not in known_red) else "red*")
        print(f"{tag:<5} {gate_number(stem):>4}  {stem:<30} rc={p.returncode}  {first[:96]}")
        if a.verbose or (red and tag == "FAIL"):
            for ln in out.strip().splitlines()[1:20]:
                print(f"          | {ln[:150]}")
        if red:
            (known if (stem in known_red and not a.strict) else regressions).append(stem)

    dupes = duplicate_numbers()
    unwired = unwired_gates()

    print(f"\n{len(gates)} gate(s) run · {len(regressions)} regression(s) · "
          f"{len(known)} known-red (GATES.md documents these as wired-while-failing)")
    if known:
        print("  known-red: " + ", ".join(f"{gate_number(s)} {s}" for s in known))
    if regressions:
        print("  REGRESSION: " + ", ".join(f"{gate_number(s)} {s}" for s in regressions))
    if dupes:
        print(f"\n  DUPLICATE GATE NUMBER(S) — {len(dupes)}. \"{list(dupes)[0]} failed\" currently "
              f"names more than one gate, so a failure cannot be looked up:")
        for num, stems in sorted(dupes.items()):
            print(f"    {num}: " + ", ".join(f"{s}.py" for s in stems))
        print("    Pick the one that MOVES (prefer the newer / less-referenced), retag its "
              "docstring,\n    its GATES.md row and its scripts/ci/gates.sh "
              "comment.\n    Naming the collision is the point: GATES.md's rule — 'whichever script "
              "declared it in\n    its own docstring' — cannot break a tie where both scripts do, "
              "and that is the only\n    kind of tie that has actually happened.")
    if unwired:
        print(f"\n  UNWIRED GATE(S) — {len(unwired)}. These exist in scripts/refactor/ and NO "
              f"runner invokes them:")
        for s in unwired:
            print(f"    {gate_number(s)} {s}.py")
        print("    A gate nobody runs is a check whose evidence is an absence — it passes its own\n"
              "    self-test, reads as green, and has never looked at anything. Add it to N8N_SET,\n"
              "    to LIVE_SET if it needs a stack, to scripts/ci/gates.sh's GATES, or to NOT_A_GATE with\n"
              "    a reason. `published-drift-lint` sat in this state on the day this check was\n"
              "    written, which is why the check derives from the FILESYSTEM rather than from\n"
              "    GATES.md: a script missing from both lists is invisible to a list comparison.")
    return 1 if (regressions or dupes or unwired) else 0


if __name__ == "__main__":
    sys.exit(main())
