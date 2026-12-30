#!/usr/bin/env python3
"""theme-token-lint — gate G27: every bundled copy of a shared design block matches its source.

The gate carries N marked BLOCKS (see BLOCKS below). The first is the theme tokens; the
second is the side menu (`bina-nav.css`). Adding a shared block is a ROW in that list,
not a second near-identical script — a copy-pasted gate is the same duplication bug this
file exists to prevent, one level up.

(Was labelled G21 in CI, colliding with route-claim-lint.py, which is the G21 this repo means when
it says G21. Renumbered here and in the workflow; see scripts/refactor/GATES.md for the registry.)

Apps bundle a COPY of the design system on purpose: an app must stay independently installable, so
it cannot depend on a shared stylesheet at runtime. The price of that is drift, and drift is not
hypothetical here — before this gate, bina-ui.css and the mailview copy carried two different dark
palettes (#0f1613 vs #0d1411 for the same --bg), so the same app in OS-dark and in chosen-dark was
two different products, and the console had no dark palette at all while the apps did.

The block is delimited by the markers below, so a file can carry whatever else it needs around it —
the console adds its own --side rail variables after the shared block, which is fine and is why this
compares the DELIMITED REGION rather than the whole file.

    python3 scripts/refactor/theme-token-lint.py         # check  (non-zero on drift)
    python3 scripts/refactor/theme-token-lint.py --fix   # rewrite every copy from the source
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

# G10: this file holds Hebrew (in its comments, and in what it may quote back from a screen); python on Windows would
# write any of it in the console's codepage and die on its own output.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "platform-base/bina-ui/theme-tokens.css"


def app_not_in_tree(rel: str) -> bool:
    """A target of an app whose whole directory is absent: the app is not in this tree at all, and there is
    no surface to check. The public export holds back a client's app (scripts/release/public/exclude.txt,
    apps/examplech-services/, r030-301), and its CI runs this gate. A missing file in an app that IS here
    still fails, below."""
    parts = rel.split("/")
    return len(parts) > 2 and parts[0] == "apps" and not (ROOT / "apps" / parts[1]).is_dir()
START = "/* @bina-theme-tokens:start */"
END = "/* @bina-theme-tokens:end */"

# Every surface a person can see. A file listed here MUST carry the block; that is the point — an app
# that silently has no dark palette is precisely the bug, so "absent" is a failure, not a skip.
TARGETS = [
    "platform-base/console/static/style.css",
    "platform-base/bina-ui/bina-ui.css",
    # [2026-11-10] esign's screen (DGO-1631, hp-dgo), taken by the release (DGO-969): it carried the block, unlisted
    "apps/esign/static/esign.css",
    # [2026-11-11] Examplex's screen (DGO-1836): suppliers, stores, orders — mobile first
    "apps/examplex/static/examplex.css",
    # [2026-12-05] sms-019's screen (hp-dgo), taken by the HP's settling merge (DGO-1801): it carried the block, unlisted
    "apps/sms-019/static/index.html",
    # [2026-12-18] «הטלפון» (DGO-3686): the phone a DGO runs on — its device, its screen, a message or a call, the log
    "apps/phone/static/index.html",
    # [2026-12-12] the MCP app's screen, brought into the tree from an untracked directory (v040-004): it carried the
    # block all along and the gate said so the moment the file became tracked
    "apps/mcp/static/index.html",
    # [2026-12-04] the community's Element, dressed in the palette (DGO-2591): Compound's tokens named onto ours
    "apps/community/web/office/office.css",
    # [2026-11-15] DGO Cloud's screen (DGO-1893): the offer, sign-up, «my DGO», billing, the admin
    "apps/dgo-cloud/static/app.css",
    # [2026-12-23] «דלת לקלוד» (DGO-4062): the two-minute connection of Claude to the DGO, and its command log
    "apps/claude-connect/static/index.html",
    # [2026-12-26] «קלוד קוד» (DGO-4336): Claude Code's sign-in through its own flow, and a try with its receipts
    "apps/claude-code/static/app.css",
    # [2026-11-10] hp-dgo's calculator and news screens (DGO-969): they named a palette of their own (G82)
    "apps/calculator/core/static/index.html",
    # [2026-12-15] «נוכחות»'s screen (DGO-3503, msg 4979): the office's time clock
    "apps/attendance/core/static/app.css",
    # [2026-12-03] «מצלמות» (DGO-2812): live view, the shutter and the exposure of the office's Canon EOS 77D
    "apps/cameras/core/static/app.css",
    "apps/newsflow/static/index.html",
    # …and its terminal (a shell on the office's machines), which named the tokens and carried none of them
    "apps/terminal/static/style.css",
    # [2026-11-11] the same screen served by computers itself (DGO-1800: the terminal moves into the app that owns the
    # key and the caller check); apps/terminal's copy leaves with the app
    "apps/computers/static/terminal/style.css",
    # [2026-10-01] dgo-extend's pairing screen (DGO-34). A file is a surface whether or not it is an
    # app's `index.html`: connect.html is opened by a person on a machine that is being joined, so it
    # needs the same palette, the same side menu and the same page chrome as every other screen.
    "apps/dgo-extend/static/connect.html",
    "platform-base/data-management/static/index.html",
    "apps/drive/static/index.html",
    "apps/mail/mailview/static/index.html",
    # [2026-12-03] «הנהלת חשבונות» (accounting): the books, the VAT and the course — one screen, the office's palette
    "apps/accounting/core/static/app.css",
    "apps/my-docs/static/style.css",
    "apps/computers/static/index.html",
    "apps/dashboard/static/index.html",   # the control centre (DGO-1124)
    "apps/bs-group/static/app.css",       # [2026-11-18] «קבוצת בינה סולושנס», the company at a glance (DGO-1974)
    "apps/entities/static/app.css",       # [2026-11-19] «ישויות», everyone the business works with (DGO-2101)
    "apps/accounts/static/app.css",       # [2026-12-10] «חשבונות», the office's accounts, each linked to its entity (DGO-2632)
    "apps/hear/static/app.css",           # [2026-12-20] «שמע», speech to text for every app of the office (DGO-3808)
    "apps/voice/static/app.css",          # [2026-12-29] «קול», text to speech for every app of the DGO (DGO-3809)
    "apps/vision/static/app.css",  # [2026-12-29] «ראייה», the text of documents and pictures (DGO-3810)
    "apps/draw/static/app.css",           # [2026-12-23] «ציור», images drawn and edited on the DGO's own GPU (DGO-3811)
    "apps/comfyui/static/app.css",        # [2026-12-28] ComfyUI, picture recipes on a phone and its node editor (DGO-3696)
    "apps/music/static/app.css",          # [2026-12-29] «מוזיקה», instrumental pieces from a few presses (DGO-3696)
    "apps/calendar/static/app.css",       # [2026-12-23] «יומן», the DGO's calendar (DGO-3104)
    "apps/dgo-browser/static/app.css",    # [2026-12-28] «דפדפן DGO», the bar around a page streamed as HTML (DGO-3042)
    "apps/skycity/static/app.css",        # [2026-12-28] «סקיי סיטי», the DGO as a world one walks through (DGO-4560)
    "apps/qa/static/app.css",             # [2026-12-24] «אבטחת איכות», every check of the DGO (DGO-4197)
    "apps/zooz/static/app.css",           # [2026-12-24] «מטבע זוז», the company's coin (DGO-4090)
    "apps/search/static/app.css",         # [2026-12-24] «חיפוש», one search over every app of the DGO (DGO-4127)
    "apps/project-pln/book.html",         # [2026-12-29] a project as a book one leafs through (DGO-4674)
    "apps/product/static/app.css",        # [2026-12-26] «מוצרים», every product of the organization (DGO-4345)
    "apps/design/static/app.css",   # [2026-12-27] «עיצוב», the design of every product and app (DGO-4451)
    "apps/docs-morning-api-client/static/app.css",   # [2026-12-24] «מורנינג», the business's account at morning (DGO-4051)
    "platform-base/updates/static/app.css",   # [2026-12-28] «עדכונים», the DGO's versions (DGO-4559)
    "apps/azaria-group/static/app.css",   # [2026-11-25] «עזריה בקבוצה», the office's group, Azaria in it (DGO-2504)
    "apps/git/static/index.html",
    "apps/sites/static/index.html",
    # [2026-11-14] Azaria's own screen (EXU-64): one list of Azaria's and Claude's conversations.
    "apps/azaria/web/app.css",
    "apps/domains/static/index.html",
    # [2026-11-08] the InterNIC provider app's screen (DGO-1473): the session, the domains, a zone
    "apps/domain-internic/static/index.html",
    # [2026-11-24] «019sms», the SMS client of the provider 019: key, balance, the last messages, a test send
    "apps/sms-019/static/index.html",
    # [2026-11-25] the Zoom provider app's screen (DGO-2364): the key, the recordings, what happened
    "apps/meet-zoom/static/index.html",
    # [2026-12-10] the Telegram provider app's screen (DGO-2118): the group's stream, the recordings said «פגישה»
    "apps/meet-telegram/static/index.html",
    "apps/digital-assets/static/index.html",
    "apps/social-list/static/index.html",
    # [2026-10-12] the routes screen (DGO-543): what the office answers on, and where.
    "apps/office-routes/static/index.html",
    "apps/dgo-extend/static/index.html",
    # [2026-10-22] the field-sales services app of Example shop (EXF-15): its one stylesheet
    "apps/examplech-services/static/app.css",
    # [2026-11-01] the caps as digital replicas (DGO-1091): cad-api's gallery and cap pages share one stylesheet
    "apps/cad-api/static/cad.css",
    "apps/telegram-tv/static/style.css",
    # [2026-11-03] the office's Telegram (DGO-1300): the account, the watched chats, the live stream
    "apps/telegram/static/index.html",
    # [2026-10-20] The video meetings' own pages (DGO-824, DGO-826): the recordings list, and the
    # page a request without a signed-in person gets. Every other screen there is Jitsi's own.
    "apps/meet/start/recordings.html",
    "apps/meet/start/signin.html",
    # [2026-11-09] the sign-in app's own pages (DGO-1501): sign-in, the first owner, sign-out, and the
    # failures a person can meet there. They were the browser's default type on a blank page, because
    # a Go service "could not read the palette"; it carries its copy here, embedded in its binary.
    "platform-base/forward-auth/ui/page.css",
    # [2026-11-10] Examplem's cash flow by date (DGO-1548): the first screen of a client's own system
    "apps/examplem-io/static/index.html",
    # [2026-11-10] the group's properties, «מסך אחד» and the property's file (DGO-1529, DGO-1534)
    "apps/assets/static/index.html",
    # [2026-11-11] the group's loans on a day and who owes whom — the third app of Exampleu's group (DGO-1782)
    "apps/loans/static/index.html",
    # [2026-11-10] the local models' screen, served by the ollama front in place of «Ollama is running» (EXU-21)
    "apps/ollama/front/index.html",
    # [2026-11-10] the office's GitHub runner as an app, «מריץ CI» (DGO-1797)
    "apps/ci-runner/static/index.html",
    # [2026-11-13] the office's Android phone: its state, start/stop and the live display, in place of noVNC alone
    "apps/android-emulator/server/screen/index.html",
    # [2026-11-10] the card over the office browser's screen when it does not connect (DGO-437): drawn inside
    # noVNC's page, and answered by Caddy when the browser does not answer at all
    "apps/browser42/viewer/card.css",
    # [2026-10-12] The screens that carry the menu's MARKUP but copied only its stylesheet: they had
    # the component's looks and none of its behaviour, and on a phone that was a 56px rail 127px tall
    # with no way into the menu (the owner's screenshot; `sites`, `domains`, `drive`, `git`,
    # `digital-assets`, `social-list`, `telegram-tv`). Listing them here is what makes --fix give
    # them the component's SCRIPT as well — one behaviour for the office, kept by the gate that
    # already keeps the stylesheet.
    "apps/sites/static/index.html",
    "apps/domains/static/index.html",
    "apps/drive/static/index.html",
    "apps/git/static/index.html",
    "apps/digital-assets/static/index.html",
    "apps/social-list/static/index.html",
    # telegram-tv is NOT listed for its page: this app carries the palette in its stylesheet (listed
    # below), and requiring the block in the page too would ask for a second copy of one palette.
    "platform-base/connections/ui.html",
    # [2026-10-07] Six screens wrote the palette out themselves and carried no block, so a change
    # of palette passed them by (the office became «Olive Grove» that day, DGO-450).
    "apps/any-concurrency/static/index.html",
    "platform-base/app-management/static/index.html",
    "platform-base/connections/ui.html",
    "platform-base/notifications/static/index.html",
    # [2026-10-21] the security app (DGO-890): the office's main place for who reaches it and what it calls
    "platform-base/security/static/index.html",
    # [2026-12-24] zoozcoin.com, the coin's public page (DGO-4178): one file, served by apps/zooz/public.py; its own copy
    # of the palette's values was a second palette (G82), so it carries the block
    "apps/zooz/site/index.html",
    "apps/archify/server.mjs",
    # [2026-10-07, later] …and four more that had done the same: the system-validation dashboard and
    # the three pages the chat service writes (sign-in, not-found, the admin itself).
    "apps/apitools/feature-validation/api/dashboard.html",
    "apps/chat/src/api/ui/login.ejs",
    "apps/chat/src/api/ui/404.ejs",
    "apps/chat/src/api/ui/chat.ejs",
    # …and the coding agent's dispatcher, whose pages (chat, issues, the two it answers with when
    # there is no remote screen) live in script strings and were two dark palettes of their own.
    "apps/openhands/dispatcher/lib/dashboard.js",
    # …and INDOX, the one app that is compiled: its sheet said "light-only, deliberately" while the
    # console was, and kept the old palette when the console's changed.
    "apps/indox/app/webapp/src/index.css",
    # [2026-10-29] the meeting-start "flow" screens (the host door's own pages). Five of them carried
    # the block and were rows of nothing, so the gate said so on every run — the same "a copy nobody
    # keeps" this file exists for, one level up. Listed, not silenced: the copies that had already
    # drifted are reported as drift, and re-syncing them is the meet owner's (`--fix` there).
    # [2026-11-05] two remain: the v1 pages (app.css, list.html, live.html) went to legacy/ (DGO-1325).
    "apps/meet/start/flow/bina-ui.css",
    "apps/meet/start/flow/mf.css",
    # [2026-11-18] the desktop app's own screens (DGO-1972): its first run and its office rail, around the console
    "packaging/desktop/src/ui/shell.css",
    # [2026-11-30] the video studio's screen (DGO-2629): its renders, engines and pipelines — «קולנוע»'s since 12-05
    "apps/kolnoa/montage/static/index.html",
    # [2026-12-09] «קדימה»'s own sheet carried the block and was unlisted (hp-dgo, DGO-3095): a screen whose palette
    # nobody compared is exactly the drift this table exists to catch
    "apps/kadima/core/static/kadima.css",
    # [2026-12-22] «שיח», the conversation reader (DGO-3939): its own colours gave way to the palette (DGO-3520, G82)
    "apps/siach-demo/static/index.html",
    # [2026-12-20] «CI/CD»'s one page (DGO-3855): what CI this DGO has, and the time it spent on nothing
    "apps/ci/static/index.html",
]


# A1 — one type stack, everywhere. Checked separately from the delimited block because --font lives
# in each app's own :root, not in the shared theme region, so a marker-based copy cannot carry it.
#
# This is not hypothetical either: my-docs, machine, connections and INDOX were all missing
# "Assistant" — the Hebrew face — which is why the same Hebrew text set at a visibly different weight
# in those four apps than in the rest of the platform. Nothing errored. The system font stack simply
# fell through to the next entry, and it looked like a design choice.
CANONICAL_FONT = '"Segoe UI",system-ui,-apple-system,"Noto Sans Hebrew","Assistant",Arial,sans-serif'
FONT_RE = re.compile(r"--font:\s*([^;}]+)")
ALONE_RE = re.compile(r"""font(?:-family)?:[^;}]*Segoe UI(?!["']?\s*,\s*system-ui)[^;}]*""")
BLOCK_RE = re.compile(re.escape(START) + ".*?" + re.escape(END), re.S)

# Files that declare their own --font. A file NOT listed here is not exempt — it simply does not
# declare one and inherits, which is the preferred state.
FONT_TARGETS = [
    "platform-base/console/static/style.css",
    "platform-base/bina-ui/bina-ui.css",
    "platform-base/data-management/static/index.html",
    "platform-base/notifications/static/index.html",
    "apps/any-concurrency/static/index.html",
    "apps/ci/static/index.html",            # [2026-12-20] a framed page inherits no font (DGO-3855)
    "platform-base/connections/ui.html",
    "apps/drive/static/index.html",
    "apps/mail/mailview/static/index.html",
    "apps/my-docs/static/style.css",
    "apps/indox/app/webapp/src/index.css",
    "apps/computers/static/index.html",
    "apps/git/static/index.html",
    "platform-base/security/static/index.html",
    "platform-base/forward-auth/ui/page.css",
    "apps/browser42/viewer/card.css",
    "apps/ci-runner/static/index.html",
    "apps/android-emulator/server/screen/index.html",
    # [2026-11-11] the three client screens of Exampleu's group, which used var(--font) and never defined it (DGO-1782)
    "apps/examplem-io/static/index.html",
    "apps/assets/static/index.html",
    "apps/loans/static/index.html",
    # [2026-11-24] the desktop app's own screens — the same fault a second time: var(--font) used, never defined, and
    # the installed app's first run drawn in a serif (DGO-2188). Its frames inherit from no office page.
    "packaging/desktop/src/ui/shell.css",
]


# ── the shared blocks this gate carries ──────────────────────────────────────
# One source file, N marked regions, every visible surface carrying a byte-identical copy.
# A surface listed here MUST carry the block — "absent" is a failure, not a skip, because an
# app that quietly kept its own side menu is exactly the drift this gate is for.
# Apps whose whole UI is one scrolling page: no router, so the menu names their SECTIONS.
NAV_JS_TARGETS: list[str] = [
    "apps/git/static/index.html",
    "apps/mail/mailview/static/index.html",
    "apps/dgo-extend/static/connect.html",
    "platform-base/app-management/static/index.html",
    "platform-base/data-management/static/index.html",
    "platform-base/notifications/static/index.html",
    "apps/indox/app/webapp/index.html",
    "apps/digital-assets/static/index.html",
    # These six CARRY the block and were not listed, so the gate said so on every run without the
    # list ever growing: `apps/domains`, `apps/drive`, `apps/sites`, `apps/social-list`,
    # `apps/telegram-tv` and the connections UI are one scrolling page each with a side menu built
    # from the sections they already have — the same consumers as the eight above, under the same
    # doctrine (one source, a byte-identical copy per app). Listed 2026-10-13; the lint now checks
    # their copies too.
    "apps/domains/static/index.html",
    # [2026-10-29] `apps/drive` LEFT this row, deliberately. Its 2026-10-28 rebuild replaced the
    # shared component with the app's own shell — a side column on a wide box, a drawer on a narrow
    # one, bottom tabs on a phone (`apps/drive/static/js/shell.js`, its header states the choice) —
    # and an icon rail was the thing it was built not to be. Keeping the row would have meant
    # stamping ~750 lines of a component the screen does not use; a row that names a surface that
    # has no copy is the mirror of the failure this gate catches, so the row goes with the copy.
    # The theme tokens, the page chrome and the office's dialogs in drive are untouched by this.
    "apps/sites/static/index.html",
    "apps/social-list/static/index.html",
    "apps/telegram-tv/static/index.html",
    "platform-base/connections/ui.html",
    "platform-base/security/static/index.html",
    "apps/computers/static/index.html",
    # [2026-11-12] `apps/examplex` LEFT this row (DGO-1837): the owner asked for the structure of the Services app —
    # «מבחינת העיצוב של האפליקציה, זה פחות או יותר מה שאנחנו רוצים… לקחת את המבנה הזה» — a client product on its own host
    # (app.examplex.co.il) with a bottom bar and one raised action on a phone, as apps/examplech-services has; not this rail.
]

# Apps that are one scrolling page: no router, no sections — their uniformity is the CHROME.
PAGE_TARGETS: list[str] = [
    "apps/computers/static/index.html",
    "apps/digital-assets/static/index.html",
    "apps/domains/static/index.html",
    "apps/sites/static/index.html",
    "apps/social-list/static/index.html",
    "apps/dgo-extend/static/connect.html",
    "platform-base/notifications/static/index.html",
    "apps/any-concurrency/static/index.html",
    "platform-base/data-management/static/index.html",
    "apps/dgo-extend/static/index.html",
    "platform-base/security/static/index.html",
    # [2026-10-29] …and the meeting-start "flow" pages, whose copies of the chrome were unlisted.
    "apps/meet/start/flow/bina-page.css",
    "apps/meet/start/flow/mf.css",
    "apps/telegram/static/index.html",   # [2026-11-03] one page, three places (DGO-1300)
    "apps/bs-group/static/app.css",      # [2026-11-18] one page: the company at a glance (DGO-1974)
    "apps/entities/static/app.css",      # [2026-11-19] one page: the list, and each entity's card over it (DGO-2101)
    "apps/accounts/static/app.css",      # [2026-12-10] one page: the accounts, and each one's card over it (DGO-2632)
    "apps/hear/static/app.css",          # [2026-12-20] one page: the queue, the models, and each transcription over it (DGO-3808)
    "apps/voice/static/app.css",         # [2026-12-29] one page: what to say, who says it, what was said (DGO-3809)
    "apps/vision/static/app.css",  # [2026-12-29] «ראייה», the text of documents and pictures (DGO-3810)
    "apps/calendar/static/app.css",      # [2026-12-23] one page: the month, its days, and each entry over them (DGO-3104)
    "apps/zooz/static/app.css",          # [2026-12-24] one page: the wallet, the work and the book (DGO-4090)
    "apps/docs-morning-api-client/static/app.css",   # [2026-12-24] one page: four lists of one account (DGO-4051)
    "apps/search/static/app.css",        # [2026-12-24] one page: one box, and what every app found under it (DGO-4127)
    "apps/product/static/app.css",       # [2026-12-26] one page: the products, and one product's sections under them (DGO-4345)
    "apps/design/static/app.css",   # [2026-12-27] «עיצוב», the design of every product and app (DGO-4451)
    "apps/ci/static/index.html",         # [2026-12-20] one page: CI's runs, gates and waste, read from one report (DGO-3855)
]

NAV_TARGETS: list[str] = [
    # [2026-11-20] `platform-base/console/static/style.css` LEFT this row: the console draws no side menu any more —
    # a computer is the desk, and every narrower screen navigates by its home and its bar (DGO-2132).
    "apps/dgo-extend/static/connect.html",
    "platform-base/data-management/static/index.html",
    "apps/mail/mailview/static/index.html",
    # [2026-10-29] `apps/drive` LEFT this row with the one above it: its own shell (js/shell.js)
    # draws the menu as rows with words, not this component's rail — see NAV_JS_TARGETS.
    "apps/indox/app/webapp/src/index.css",
    "apps/telegram-tv/static/style.css",
    "platform-base/app-management/static/index.html",
    "apps/sites/static/index.html",
    "apps/domains/static/index.html",
    "platform-base/connections/ui.html",
    "apps/git/static/index.html",
    "apps/digital-assets/static/index.html",
    "apps/social-list/static/index.html",
    "platform-base/notifications/static/index.html",
    "platform-base/security/static/index.html",
    "apps/computers/static/index.html",
    # [2026-11-12] `apps/examplex` LEFT this row with the one in NAV_JS_TARGETS (DGO-1837, the Services shell).
]

#: Every surface that carries the language runtime (the block "language runtime" below). «קבצים» serves a
#: whole-file copy from its static root and loads it by name; every other page inlines the region.
LANG_TARGETS: list[str] = [
    # [2026-12-28] DGO-3313, the meetings: the centre, the recordings and the door
    "apps/meet/start/flow/app.html",
    "apps/meet/start/recordings.html",
    "apps/meet/start/signin.html",
    "apps/drive/static/bina-lang.js",
    # [2026-12-23] DGO-3104, the calendar
    "apps/calendar/static/index.html",
    "apps/skycity/static/index.html",
    "apps/qa/static/index.html",
    # [2026-12-28] DGO-3313, «שמע» and «עזריה בקבוצה» in English
    # [2026-12-28] DGO-4559, the updates
    "platform-base/updates/static/bina-lang.js",
    "apps/hear/static/index.html", "apps/azaria-group/static/index.html",
    # [2026-12-29] DGO-3868, the two doors for Claude, all Hebrew on EXW's English DGO (msg 4663)
    "apps/mcp/static/index.html", "apps/claude-connect/static/index.html",
    # [2026-12-29] DGO-3809, «קול»
    "apps/voice/static/index.html",
    "apps/vision/static/index.html",
    # [2026-12-28] DGO-3313, «חשבונות» and «ישויות» in English
    "apps/accounts/static/index.html", "apps/entities/static/index.html", "apps/any-concurrency/static/index.html",
    # [2026-12-24] DGO-4090, the coin
    "apps/zooz/static/index.html",
    # [2026-12-24] DGO-4127, the search
    "apps/search/static/index.html",
    # [2026-12-26] DGO-4345, the products
    "apps/product/static/index.html",
    "apps/design/static/index.html",   # [2026-12-27] «עיצוב», the design of every product and app (DGO-4451)
    # [2026-12-24] DGO-4051, the account at morning
    "apps/docs-morning-api-client/static/index.html",
    # [2026-12-13] DGO-3313, EXW's apps in the item's order
    "apps/computers/static/index.html", "apps/computers/static/terminal/index.html",
    "apps/mail/mailview/static/index.html",
    "apps/digital-assets/static/index.html",
    # [2026-12-13] DGO-3321, Azaria's screen (msg 4675)
    "apps/azaria/web/index.html",
    # [2026-12-14] DGO-3313, the Dell's line carried onto hp-dgo (its digital-assets row is the one above)
    "apps/dgo-extend/static/index.html", "apps/dgo-extend/static/connect.html",
    "apps/sites/static/index.html",
    "platform-base/app-management/static/index.html",
    "apps/domains/static/index.html",
    "platform-base/connections/ui.html", "platform-base/connections/pickup.html",
    "platform-base/data-management/static/index.html",
    "apps/git/static/index.html",
    "platform-base/notifications/static/index.html",
    # [2026-12-28] DGO-3868, «אבטחה» in English (msg 4663)
    "platform-base/security/static/index.html",
]

BLOCKS = [
    {"name": "theme tokens", "source": "platform-base/bina-ui/theme-tokens.css",
     "start": START, "end": END, "targets": TARGETS},
    {"name": "side menu", "source": "platform-base/bina-ui/bina-nav.css",
     "start": "/* @bina-nav:start */", "end": "/* @bina-nav:end */", "targets": NAV_TARGETS},
    # The menu's BEHAVIOUR for a screen that is one page (no router, so no routes to list):
    # it names the sections the page already has and scrolls to them. Same doctrine — one
    # source, a byte-identical copy per app, absent is a failure.
    {"name": "side menu (sections)", "source": "platform-base/bina-ui/bina-nav.js",
     "start": "/* @bina-nav-js:start */", "end": "/* @bina-nav-js:end */", "targets": NAV_JS_TARGETS},
    # THE OFFICE'S LANGUAGE, IN EVERY SCREEN (DGO-3313; the contract: context/dgo/platform-language.md). The
    # runtime reads the language the console injects into the page it frames and publishes `L(he, en)`; a page
    # that does not carry it shows its Hebrew in an English office — 3 of 62 apps carried it, and EXW's client
    # saw Hebrew on every other screen (msg 4658). A page inlines it in a <script> at the top of its <head>
    # (before any script that calls `L`), and this row keeps every copy byte-identical.
    {"name": "language runtime", "source": "platform-base/bina-ui/bina-lang.js",
     "start": "/* @bina-lang:start */", "end": "/* @bina-lang:end */", "targets": LANG_TARGETS},
    # The page's chrome — header, live chip, card — for the apps that are ONE scrolling page and
    # therefore cannot take a side menu. Three header classes and four scales became one.
    {"name": "page chrome", "source": "platform-base/bina-ui/bina-page.css",
     "start": "/* @bina-page:start */", "end": "/* @bina-page:end */", "targets": PAGE_TARGETS},
    # The glyphs a tile may name (`routing[].module.icon`), for every surface that lists apps. Two
    # sets had grown — one app, two icons on two screens, and a box wherever the smaller set lacked
    # the name.
    {"name": "tile icons", "source": "platform-base/bina-ui/bina-icons.js",
     "start": "/* @bina-icons:start */", "end": "/* @bina-icons:end */",
     # …and the console's first-run wizard, which draws each app it offers with its tile's icon and
     # the office's animal with its glyph (install.js is served on its own, before the shell); and the
     # link screen, whose cards name a linked office and draw THAT office's animal beside the name
     # (flt-004 — the animal half of the office's mark, which is a glyph of this set or nothing).
     "targets": ["platform-base/console/static/app.js", "platform-base/app-management/static/app.js",
                 "platform-base/console/static/install.js", "apps/dgo-extend/static/app.js",
                 # [2026-10-29] the meeting-start flow pages carry their own copy of this set.
                 "apps/meet/start/flow/bina-icons.js", "apps/meet/start/flow/mf.js",
                 # [2026-12-24] «אבטחת איכות» draws each app's own glyph beside its checks (DGO-4197)
                 "apps/qa/static/app.js",
                 # [2026-11-12] Examplex's menu draws the office's glyphs (DGO-1836; G77 refuses an emoji for an icon)
                 "apps/examplex/static/examplex.js",
                 # [2026-12-20] «CI/CD»'s page draws each card's glyph from this set (DGO-3855)
                 "apps/ci/static/index.html",
                 # [2026-12-29] «סקיי סיטי» draws each app's glyph on its desk's screen (DGO-4690)
                 "apps/skycity/static/world/icons.js"]},
    # What a failed request is CALLED when the service sent no sentence of its own. Eight request
    # helpers ended in `body.error || "HTTP " + r.status`, so a service that was down -- the one that
    # cannot send a sentence -- was reported as "HTTP 502"; five said the answer "is not JSON".
    # A question and a notice asked INSIDE the page. Eight screens used the browser's own
    # confirm / alert / prompt (27 places): unstyled, left to right, and with no room for the
    # facts of what is about to be removed.
    {"name": "a question and a notice", "source": "platform-base/bina-ui/bina-ask.js",
     "start": "/* @bina-ask:start */", "end": "/* @bina-ask:end */",
     "targets": ["apps/computers/static/app.js", "apps/domains/static/app.js", "apps/sites/static/app.js",
                 "apps/git/static/app.js", "apps/my-docs/static/app.js", "apps/drive/static/app.js",
                 "platform-base/console/static/app.js",
                 "platform-base/notifications/static/index.html", "apps/social-list/static/app.js",
                 "apps/digital-assets/static/app.js", "platform-base/connections/ui.html",
                 "apps/office-routes/static/app.js",
                 "platform-base/app-management/static/app.js", "apps/telegram-tv/static/app.js",
                 "apps/mail/mailview/static/app.js", "apps/chat/src/api/ui/chat.ejs",
                 "apps/dgo-extend/static/app.js", "apps/apitools/feature-validation/api/dashboard.html",
                 "platform-base/security/static/app.js",
                 # [2026-12-05] sms-019's and accounting's screens (hp-dgo, the HP's settling merge, DGO-1801)
                 "apps/sms-019/static/app.js", "apps/accounting/core/static/app.js",
                 # [2026-10-29] the meeting-start flow pages ask and report in the page too.
                 "apps/meet/start/flow/bina-ask.js", "apps/meet/start/flow/mf.js",
                 "apps/telegram/static/app.js",
                 # [2026-11-11] Examplex (DGO-1836) asks a reason, confirms a removal and reports in the page.
                 "apps/examplex/static/examplex.js",
                 # [2026-11-17] DGO Cloud's admin (DGO-1893) asks before a refund, a purchase or a release
                 # in the page — it shipped with confirm()/prompt(), and G77 held batch 71 on them.
                 "apps/dgo-cloud/static/app.js",
                 # [2026-11-18] «קבוצת בינה סולושנס» (DGO-1974) says what its «רענון» did in the page.
                 "apps/bs-group/static/app.js",
                 # [2026-11-24] «019sms» asks before a real SMS leaves and says what 019 answered, in the page.
                 "apps/sms-019/static/app.js",
                 # [2026-12-23] «יומן» (DGO-3104) asks before an entry goes, and says in the page what it did.
                 "apps/calendar/static/app.js",
                 # [2026-12-24] «מטבע זוז» (DGO-4090) asks a price, and says in the page what each act did.
                 "apps/zooz/static/app.js",
                 # [2026-12-26] «מוצרים» (DGO-4345) says in the page what a section, an item or a state change did.
                 "apps/product/static/app.js",
                 # [2026-12-27] «עיצוב» (DGO-4451) asks before a design is built, and says in the page what happened.
                 "apps/design/static/app.js"]},
    # The office's ONE mark, drawn inline so its three parts wear the palette's tokens (the image
    # files beside the source carry the values, for a favicon and the site). Two screens drew their
    # own copies of it before (the shell, the first-run wizard); the simulator embeds the shell, and
    # the site copies the files — so this is where "the logo, integrated everywhere" is kept true.
    {"name": "the office's mark", "source": "platform-base/bina-ui/brand/mark.html",
     "start": "<!-- @bina-brand:start -->", "end": "<!-- @bina-brand:end -->",
     "targets": ["platform-base/console/static/index.html", "platform-base/console/static/install.html",
                 # [2026-11-09 → 2026-11-28] the sign-in app's pages wore the mark where the card's icon goes (DGO-1501);
                 # the owner took it off (group msg 2202): the wall behind the card is the mark, so pages.html keeps no copy
                 # [2026-11-12] the signing pages a signer outside the office sees: the mark beside «הלשכה הדיגיטלית»
                 # (the owner, DGO-1846) — one copy per page, so this gate checks every one
                 "apps/esign/templates/done.html", "apps/esign/templates/sentence.html",
                 "apps/esign/templates/signer.html",
                 # [2026-11-20] one link for every party of a document: its fill-and-sign page (DGO-2139)
                 "apps/esign/templates/fill.html",
                 # [2026-11-22] a link to LOOK at a document, the same door as a signature (DGO-2047, landed for DGO-2169)
                 "apps/esign/templates/viewer.html",
                 # [2026-11-18] the desktop app's first run and its rail («this computer») wear the mark (DGO-1972)
                 "packaging/desktop/src/ui/welcome.html", "packaging/desktop/src/ui/rail.html",
                 # [2026-12-26] «מוצרים»: the DGO's own product wears the office's mark on its tile (DGO-4345)
                 "apps/product/static/index.html"]},
    # THE CARD, AND THE LOGO WALL IT STANDS ON (DGO-1501, 2026-11-09). The card a screen shows when it
    # has nothing else to show (`.xn`) lived in the console's stylesheet alone; the sign-in app's pages
    # were unstyled and the link's door drew a card of its own. One card now, stamped from bina-ui. The
    # console keeps its marker names: app.py `_card` reads the region of style.css called `card`.
    {"name": "the card", "source": "platform-base/bina-ui/bina-card.css",
     "start": "/* @card:start */", "end": "/* @card:end */",
     "targets": ["platform-base/console/static/style.css",
                 "platform-base/forward-auth/ui/page.css",
                 "apps/dgo-extend/static/card.css",
                 "apps/browser42/viewer/card.css"]},
    # A DIALOG, BOUNDED BY ITS WINDOW (2026-10-10). Five surfaces carried their own copy of
    # `.modal-ov/.modal/.modal-h` and they had drifted exactly as one would expect: two
    # (computers, dgo-extend) had already learned that a card taller than the window must scroll
    # INSIDE itself with its title stuck in sight; the console and INDOX had not, so their titles —
    # and INDOX's buttons — began outside a short window with nothing to scroll (DGO-518, DGO-519).
    # The rule is now one, and the five surfaces are its stamped copies. Width is deliberately NOT
    # in the block (a surface sizes its own dialogs, after the block, where the cascade lets it win).
    {"name": "a dialog", "source": "platform-base/bina-ui/bina-ui.css",
     "start": "/* @bina-modal:start */", "end": "/* @bina-modal:end */",
     "targets": ["platform-base/console/static/style.css",
                 "apps/indox/app/webapp/src/index.css",
                 "apps/computers/static/index.html",
                 "apps/dgo-extend/static/index.html"]},
    {"name": "what a failed request is called", "source": "platform-base/bina-ui/bina-said.js",
     "start": "/* @bina-said:start */", "end": "/* @bina-said:end */",
     "targets": [# [2026-12-26] «קלוד קוד» (DGO-4336): a request its screen could not make is said in words
                 "apps/claude-code/static/app.js",
                 "platform-base/updates/static/app.js",          # [2026-12-28] «עדכונים» (DGO-4559), the same
                 "apps/dgo-extend/static/app.js", "apps/dgo-extend/static/connect.js", "apps/domains/static/app.js",
                 "apps/domains/static/store.js", "apps/sites/static/app.js", "apps/computers/static/app.js",
                 "apps/digital-assets/static/app.js", "apps/social-list/static/app.js",
                 "platform-base/app-management/static/app.js", "platform-base/console/static/power-settings.js",
                 "platform-base/data-management/static/index.html", "apps/telegram-tv/static/app.js",
                 "platform-base/console/static/install.js", "apps/my-docs/static/app.js",
                 "apps/drive/static/app.js", "apps/mail/mailview/static/app.js",
                 "platform-base/connections/ui.html", "apps/apitools/feature-validation/api/dashboard.html",
                 "platform-base/security/static/app.js", "apps/telegram/static/app.js",
                 "apps/examplem-io/static/index.html", "apps/assets/static/index.html",
                 "apps/loans/static/index.html", "apps/ollama/front/index.html",
                 "apps/terminal/static/vendor/bina-said.js", "apps/office-routes/static/app.js",
                 # [2026-12-12] mcp's one page (its failures in words; the line's gates, Shabbat cell 7.3)
                 "apps/mcp/static/index.html",
                 # [2026-11-19] «ישויות» (DGO-2101) names a failed request in the office's words
                 "apps/entities/static/app.js",
                 # [2026-12-10] «חשבונות» (DGO-2632), the same
                 "apps/accounts/static/app.js",
                 # [2026-12-17] «נוכחות» (DGO-3503): its failed request was «HTTP <status>» (G77, the line's gates)
                 "apps/attendance/core/static/app.js",
                 # [2026-12-20] «שמע» (DGO-3808): a failed upload or cancel is said in the office's words
                 "apps/hear/static/app.js",
                 # [2026-12-29] «קול» (DGO-3809): a text that was not spoken is said in the DGO's words
                 "apps/voice/static/app.js",
                 "apps/vision/static/app.js",
                 # [2026-12-23] «יומן» (DGO-3104): a refused change is said in the office's words
                 "apps/calendar/static/app.js",
                 # [2026-12-24] «אבטחת איכות» (DGO-4197): a run that could not be asked for is said in the DGO's words
                 "apps/qa/static/app.js",
                 # [2026-12-24] «מטבע זוז» (DGO-4090): a refused act is said in the office's words
                 "apps/zooz/static/app.js",
                 # [2026-12-24] «חיפוש» (DGO-4127): a search that could not be asked is said in the DGO's words
                 "apps/search/static/app.js",
                 # [2026-12-26] «מוצרים» (DGO-4345): a change that could not be made is said in the DGO's words
                 "apps/product/static/app.js",
                 "apps/design/static/app.js",   # [2026-12-27] «עיצוב» (DGO-4451)
                 # [2026-12-24] «מורנינג» (DGO-4051): an account that did not answer is said in the DGO's words
                 "apps/docs-morning-api-client/static/app.js",
                 # [2026-12-20] «CI/CD» (DGO-3855): a report it could not fetch is said in words, never a status code
                 "apps/ci/static/index.html",
                 # [2026-12-05] accounting (hp-dgo, the HP's settling merge, DGO-1801): a status code was its words
                 "apps/accounting/core/static/app.js",
                 # [2026-12-09] the console's shell and «קדימה» (DGO-3095): a failed request is said in words, so
                 # both carry the block — a copy is a row here, never a silent one
                 "platform-base/console/static/app.js", "apps/kadima/core/static/kadima.js"]},
    # THE SHEET THAT RISES FROM THE BOTTOM (DGO-3875, the owner's msg 6485: «כמו בגוגל מפס … בכל מקום שמציגים ווילון
    # כזה»). More than ten screens drew a sheet of their own, none with a grabber, each opening, scrolling and closing
    # differently. One block now — the grabber, three heights, the content's scroll handed back to the sheet at its
    # top — and a screen that shows a sheet carries it.
    {"name": "the bottom sheet", "source": "platform-base/bina-ui/bina-sheet.js",
     "start": "/* @bina-sheet:start */", "end": "/* @bina-sheet:end */",
     # [2026-12-23] «יומן» (DGO-3104): an entry opens in it
     "targets": ["apps/azaria/web/app.js", "apps/calendar/static/app.js",
                 # [2026-12-24] «מטבע זוז» (DGO-4090): a top-up, a purchase and a transfer open in it
                 "apps/zooz/static/app.js",
                 # [2026-12-24] «מסמכים» (DGO-3875): sending a link opens in it
                 "apps/my-docs/static/send-sheet.js",
                 # [2026-12-24] «מייל» (DGO-3875): a message is written in it
                 "apps/mail/mailview/static/app.js",
                 # [2026-12-24] «פגישות» (DGO-3875): a document and a screen of a meeting open in it
                 "apps/meet/start/flow/bina-sheet.js", "apps/meet/start/flow/mf.js"]},
    # There WAS a "the screen in the address bar" block here (`platform-base/bina-ui/bina-route.js`),
    # stamped into each app so it could speak to the console about its route. It is gone: the shell
    # reads the frame's own URL instead (platform-base/console/static/app.js `watchFrameRoute`), so
    # an app takes part by using its own router, exactly like every other web app, and nothing is
    # copied into it. Owner's rule, 2026-10-12: no polling, no protocol in the apps.
]


# Whole FILES an app vendors — no markers, the file is the block. Not a list: every tracked
# `vendor/<name>` IS a copy, so a new app's copy is kept from the day it is added. (Until 2026-10-06
# nothing kept these at all; they happened to be identical when the grid's first-paint fix landed.)
VENDORED = ["platform-base/bina-ui/bina-table.js", "platform-base/bina-ui/bina-table.css"]

# Whole files copied to a NAMED place rather than a `vendor/` directory: the office's favicon is
# served from the shell's own static root (`/favicon.svg`), where a `vendor/` path would not be a
# favicon. Source -> the copies that must stay byte-identical to it.
VENDORED_COPIES = {
    # [2026-12-28] what a server says in Hebrew, in English on an English DGO: one engine, each app its own table (DGO-3868)
    "platform-base/bina-ui/said.py": ["platform-base/security/said.py", "apps/computers/said.py", "apps/domains/said.py",
                                      "apps/dgo-extend/said.py", "apps/drive/said.py",
                                      "platform-base/connections/said.py", "platform-base/app-management/said.py",
                                      "apps/mail/mailapi/said.py", "apps/mail/mailview/said.py", "apps/sites/said.py",
                                      "apps/digital-assets/said.py", "apps/entities/said.py", "apps/git/said.py"],
    # [2026-11-12] …and Examplex's office-mark.svg: wherever Examplex writes «הלשכה הדיגיטלית», the office's mark stands
    # beside it (the owner, DGO-1846) — the site's pages, the sign-in page
    # [2026-11-15] …and DGO Cloud's favicon, the mark beside «DGO Cloud» in its bar (DGO-1893)
    "platform-base/bina-ui/brand/favicon.svg": ["platform-base/console/static/favicon.svg"],
    # [2026-12-03] the mark where it is SHARED or CRAWLED (the owner, msg 2873, «More white corners»): full-bleed, no
    # transparent corners — Google and Lens draw them white — and the page that shows it rounds it with CSS. The
    # office's own screens keep favicon.svg, rounded in the file.
    "platform-base/bina-ui/brand/mark-full.svg": ["apps/examplex/static/office-mark.svg", "apps/dgo-cloud/static/favicon.svg",
                                                  "digital-office/website/site/assets/logo.svg", "docs/public/favicon.svg"],
    # the logo wall behind the card (DGO-1501): each surface that draws the card serves it at /bina-wall.svg
    "platform-base/bina-ui/brand/bina-wall.svg": ["platform-base/console/static/bina-wall.svg",
                                                   "platform-base/forward-auth/ui/bina-wall.svg",
                                                   "apps/dgo-extend/static/bina-wall.svg",
                                                   "apps/browser42/viewer/bina-wall.svg"],
    # [2026-12-25] Azaria's moving figure: his app's own file, and the shell's copy for the bar of the phone's home (DGO-3816)
    # [2026-12-26] …and «מוצרים»'s copy: Azaria's tile and the cast of his «דמות» section (DGO-4345)
    "apps/azaria/web/lineman.js": ["platform-base/console/static/lineman.js", "apps/product/static/lineman.js", "apps/skycity/static/lineman.js"],
    # [2026-12-28] «עזריה בגוף» in the bar of the phone's home: how he moves, in every version (DGO-4562)
    "apps/azaria/web/body.js": ["platform-base/console/static/body.js", "apps/skycity/static/body.js"],
    "apps/azaria/web/body-moves.js": ["platform-base/console/static/body-moves.js", "apps/skycity/static/body-moves.js"],
    # …and in «סקיי סיטי», where a body of three dimensions reads what is said to him itself (DGO-4582)
    "apps/azaria/web/body-model.js": ["apps/skycity/static/body-model.js"],
    # the office's language runtime (DGO-971) is a marked region now, every copy a row of LANG_TARGETS (DGO-3313)
    # the QR code drawn for a pairing (DGO Extend's own page, the dashboard's «add a phone»): one source, both copies
    # stamped from it — they were two hand copies of one library (the deep scan of 2026-11-10, herd row 1)
    # [2026-12-14] …and mcp's screen, its connector address as a QR (DGO-3062)
    "platform-base/bina-ui/qrcode/qrcode.min.js": ["apps/dashboard/static/vendor/qrcode/qrcode.min.js",
                                                   "apps/dgo-extend/static/vendor/qrcode/qrcode.min.js",
                                                   "apps/mcp/static/vendor/qrcode/qrcode.min.js"],
    "platform-base/bina-ui/qrcode/LICENSE": ["apps/dashboard/static/vendor/qrcode/LICENSE",
                                            "apps/dgo-extend/static/vendor/qrcode/LICENSE",
                                            "apps/mcp/static/vendor/qrcode/LICENSE"],
}


def check_vendored(fix: bool) -> int:
    """Return the number of vendored copies that differ from their source."""
    bad = 0
    for rel in VENDORED + list(VENDORED_COPIES):
        want = (ROOT / rel).read_bytes().replace(b"\r\n", b"\n")
        copies = VENDORED_COPIES.get(rel) or subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "--", "*/vendor/" + Path(rel).name],
            capture_output=True, text=True).stdout.splitlines()
        for copy in copies:
            parts = Path(copy).parts
            if not (ROOT / copy).exists() and len(parts) > 2 and parts[0] == "apps" \
                    and not (ROOT / parts[0] / parts[1]).exists():
                # its whole app is not in this tree (the public copy holds a client's app back: apps/examplex/ — G27
                # crashed on it there, 0.3.2's second reader); a copy missing BESIDE its app is still a failure
                print(f"skip  {copy}  (its app is not in this tree)")
                continue
            if not (ROOT / copy).exists():
                print(f"FAIL  {copy}: missing (a copy of {rel})")
                bad += 1
                continue
            if (ROOT / copy).read_bytes().replace(b"\r\n", b"\n") == want:
                print(f"ok    {copy}  (a copy of {rel})")
            elif fix:
                (ROOT / copy).write_bytes(want)
                print(f"fixed {copy}  (a copy of {rel})")
            else:
                print(f"FAIL  {copy}: differs from {rel}")
                bad += 1
    return bad


def check_fonts(fix: bool) -> int:
    """Return the number of files whose --font drifted from the canonical stack."""
    norm = lambda s: re.sub(r"\s+", "", s).strip()
    bad = 0
    for rel in FONT_TARGETS:
        p = ROOT / rel
        if not p.exists() and app_not_in_tree(rel):
            print(f"skip  {rel}: its app is not in this tree")
            continue
        if not p.exists():
            print(f"FAIL  {rel}: file not found (listed as declaring --font)")
            bad += 1
            continue
        text = p.read_text(encoding="utf-8")
        found = FONT_RE.search(text)
        if not found:
            print(f"FAIL  {rel}: no --font declaration (listed as declaring one)")
            bad += 1
            continue
        if norm(found.group(1)) == norm(CANONICAL_FONT):
            continue
        if fix:
            with p.open("w", encoding="utf-8", newline="") as fh:
                fh.write(FONT_RE.sub(lambda m: "--font:" + CANONICAL_FONT, text, count=1))
            print(f"fixed {rel}  (--font)")
        else:
            print(f"FAIL  {rel}: --font drifted from the canonical stack")
            bad += 1
    # …and wherever a screen names the stack's first family itself, `system-ui` follows it. The block's faces
    # make "Segoe UI" a family of Hebrew only (Hebrew at 800 had no face on Windows), so every other character
    # goes on to the NEXT family named: after `system-ui` that is the same face as before; after anything
    # else, a page's Latin changes face on Windows and nothing errors.
    for rel in TARGETS:
        text = (ROOT / rel).read_text(encoding="utf-8") if (ROOT / rel).exists() else ""
        alone = ALONE_RE.search(BLOCK_RE.sub("", text))
        if alone:
            print(f"FAIL  {rel}: names \"Segoe UI\" with no `system-ui` after it ({alone.group(0)[:60]})")
            bad += 1
    return bad


def region(text: str, path: str, start: str = START, end: str = END) -> str:
    """The delimited block, or a clear failure. Unbalanced markers are a hard error rather than a
    silent empty match — a truncated block is the drift this gate exists to catch."""
    i, j = text.find(start), text.find(end)
    if i < 0 or j < 0:
        raise LookupError(f"{path}: no '{start}' block (expected {start} … {end})")
    if j < i:
        raise LookupError(f"{path}: markers are inverted ({start})")
    return text[i:j + len(end)]


#: The kinds of file a block is ever written in — markup, style, script: the kinds this gate's own
#: rows name as a source or as a target. A marker is TEXT, so a DOCUMENT that quotes one in a
#: sentence is found by the scan exactly like a copy is, and `apps/project-pln/plans/office.yaml` — a
#: plan that writes about this gate, naming `/* @bina-page:start */` in prose — was reported as a
#: carrier of two blocks it never copied, on every run (2026-10-13). A document is not a surface: no
#: block of ours is in it, `--fix` would have no region to rewrite, and the noise sits on top of
#: whatever else the gate is saying. Derived from the rows above, so a block of a new kind declares
#: its kind by being declared.
SURFACE_KINDS = {Path(p).suffix for blk in BLOCKS for p in [blk["source"], *blk["targets"]]}


def carriers(marker: str) -> set[str]:
    """Every tracked surface under apps/ and platform-base/ whose text holds `marker`."""
    found = subprocess.run(["git", "-C", str(ROOT), "grep", "-lF", "-e", marker, "--", "apps", "platform-base"],
                           capture_output=True, text=True).stdout
    return {line for line in found.splitlines() if Path(line).suffix in SURFACE_KINDS}


def unnamed(block: str, palette: str) -> list[str]:
    """The names a shared style block calls that neither it nor the palette defines. A browser drops such a line in
    silence: the menu's floating button had no shadow in 15 screens, on every copy alike (`--elev-2`, DGO-4170). A name
    with a fallback, `var(--x, 0px)`, is one a script may set."""
    bare = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    has = set(re.findall(r"(--[\w-]+)\s*:", bare + re.sub(r"/\*.*?\*/", "", palette, flags=re.S)))
    return sorted(set(re.findall(r"var\(\s*(--[\w-]+)\s*\)", bare)) - has)


def main() -> int:
    fix = "--fix" in sys.argv
    bad = 0
    palette = (ROOT / BLOCKS[0]["source"]).read_text(encoding="utf-8")
    for blk in BLOCKS:
        src = ROOT / blk["source"]
        if not src.exists():
            print(f"FAIL  missing source: {blk['source']}")
            bad += 1
            continue
        # A file that carries a block's markers and is not a row above is a copy nobody keeps: this
        # gate passes over it for ever. notifications held the side menu's markup and behaviour
        # around an EMPTY style block for exactly that reason, so its menu was drawn as browser-
        # default controls above the page, at every width, in every office (found 2026-10-06 by
        # looking at the screen).
        for rel in sorted(carriers(blk["start"]) - set(blk["targets"]) - {blk["source"]}):
            print(f"FAIL  {rel}: carries {blk['start']} and is not listed under '{blk['name']}'")
            bad += 1
        want = region(src.read_text(encoding="utf-8"), blk["source"], blk["start"], blk["end"])
        open_names = unnamed(want, palette) if blk["source"].endswith(".css") else []
        # A sheet that a SCRIPT carries sits inside that script's template string, and may not end it:
        # one backtick in a comment of the palette did, and two servers' own files stopped parsing
        # while every copy was byte-identical (2026-10-09). A dollar-brace would be read as the script's.
        if blk["source"].endswith(".css") and any(t.endswith((".js", ".mjs")) for t in blk["targets"]):
            for n, line in enumerate(want.splitlines(), 1):
                if "`" in line or "${" in line:
                    print(f"FAIL  {blk['source']}: line {n} of the block holds a backtick or a dollar-brace — "
                          f"a script carries this block inside a template string, which that ends: {line.strip()[:70]}")
                    bad += 1
        for rel in blk["targets"]:
            p = ROOT / rel
            if not p.exists() and app_not_in_tree(rel):
                print(f"skip  {rel}: its app is not in this tree")
                continue
            if not p.exists():
                print(f"FAIL  {rel}: file not found ({blk['name']})")
                bad += 1
                continue
            text = p.read_text(encoding="utf-8")
            try:
                got = region(text, rel, blk["start"], blk["end"])
            except LookupError as e:
                print(f"FAIL  {e}")
                bad += 1
                continue
            for name in open_names:   # `--font` is each app's own: its files say it (a page may be drawn by a program)
                if rel.split("/")[:2] not in [f.split("/")[:2] for f in carriers(name + ":")]:
                    print(f"FAIL  {rel}: {blk['name']} calls {name}, which neither the palette nor this app defines")
                    bad += 1
            if got == want:
                print(f"ok    {rel}  ({blk['name']})")
                continue
            if fix:
                # newline="" on write: these files are checked in with LF and a rewrite must not
                # flip them to CRLF on Windows, which would show up as a whole-file diff.
                with p.open("w", encoding="utf-8", newline="") as fh:
                    fh.write(text.replace(got, want))
                print(f"fixed {rel}  ({blk['name']})")
            else:
                print(f"FAIL  {rel}: {blk['name']} drifted from {blk['source']}")
                bad += 1

    bad += check_fonts(fix)
    bad += check_vendored(fix)

    if bad:
        print(f"\n{bad} file(s) drifted. Re-sync with:\n"
              f"  python3 scripts/refactor/theme-token-lint.py --fix")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
