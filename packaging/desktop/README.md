# The Digital Office desktop app (DGO-1972)

An app a person downloads and installs, which then sits in the computer's list of apps — the Start menu,
Applications and Launchpad, a Linux launcher — and opens the office in its own window, without a browser.
The decision and the research: `context/private/notes/DGO-1972*.md` (Electron, for Meet's camera and screen sharing on every
OS and for `*.localhost`; Tauri is the runner-up, to revisit with Tauri 3's CEF runtime).

What it is: a thin shell. Every screen inside the window is the office's own console; the app adds what a tab cannot.

- **The first run** (`src/ui/welcome.html`) has two ways in:
  - **connect to an office:** an address → `https://console.<domain>/`. A person may type the domain alone; the app
    tries its console first.
  - **the office on this computer:** open it if it runs, start it with the platform's own `dgo run` if it is
    installed, else the installer's page.
- **Several offices**, each in its own session (cookies and storage never mix), with **a rail** of them
  (`src/ui/rail.html`) once there are two. «This computer» comes first, with a dot lit while its office runs.
  Ctrl+1…9 switches; Ctrl+Shift+N adds one.
- **Which office** (DGO-2791): an office's sign-in page names no office, so the app does. While the office on screen
  stands at its sign-in, one line above the page (`src/ui/strip.html`) says «Signing in to the office on this
  computer · console.localhost», or the office's own domain for any other; and on every page the window's title ends
  with the same name («Sign in — the office on this computer»). The office's own pages are not touched.
- **What the app is doing there** (DGO-2842): the same line leads with it, with a turning ring (still for a person who
  asked for no motion), so a person can tell whether to type or to wait:
  - «Signing in without a password to …» while the app enters this computer's office with its key (DGO-2793);
  - «Trying again (2 of 10) to sign in without a password to …» between tries and during them (`localkey.said`);
  - «Waiting for an answer from …» over a page that has not come after 4 s (the HP's console took three minutes
    under load, and the window stood blank). The line goes the moment the page comes, or fails.
  Tests: `test/strip.test.mjs` runs the line's own script, both languages.
- **A page whose process died** (a crash, a computer short of memory) is loaded again by the app, twice in a minute
  at most; past that the «does not answer» screen stands, with «Try again».
- **What the office uses** (DGO-2799): on Windows the office's memory and processor are charged to a row of
  Windows' own («VmmemWSL», the WSL machine) and the app's row shows the app alone; Windows moves that row for nobody
  (DGO-2798). So the tray's menu says it — «The office's resources: 9.4 GB», the machine as Windows counts it — and
  its line opens a small window (`src/ui/usage.html`) with the office's own account: memory, processor, swap, and its
  largest apps. That account is the office's `machine overview`, asked when the window opens; it can take a minute
  on a loaded computer, and the last one stays on screen meanwhile.
- **A tray icon:** the window closes to it, and the office's notices keep coming; Quit is in its menu. On macOS a
  window in full screen leaves it before it hides (hidden in full screen, it left its Space black), and a page that
  holds its close («leave the meeting?») is asked about instead of keeping the window open in silence — Quit is not
  asked again.
- **This computer's office** is looked for on a Mac at `console.localhost:8080` (its engine's edge), elsewhere on
  port 80 (`src/local.js` originFor); every 15 s while the window is shown, every 5 min while it is hidden.
- **Where it is installed** the office says itself (v04b-003, DGO-2786): `~/.dgo/office.json` — `{dir, from?, at}`,
  the folder it runs from and, after `dgo home move`, the folder on C: that hands over to it.
  - On Windows `dgo.cmd run` writes it (`scripts/windows/office-record.ps1`): in the user's profile, not AppData,
    which a packaged program sees a private copy of.
  - The app reads it (`src/local.js` recorded) and starts the office through its own entry — `cmd.exe /d /s /c
    "<folder>\dgo.cmd" run` on Windows (Node refuses to start a batch file by itself), `./dgo run` elsewhere.
  - Linux and macOS do not write the record yet: there the app starts only the office it installed itself
    (`~/DigitalOffice`) or a `dgo` on the PATH.
- **An office that does not answer is said, never a blank window** (`src/main.js` welcomeMode):
  - this computer's office, off: «installed and off» with «Start», the run's progress, and the console comes back
    by itself when the office answers (asked every 5 s while the window waits). With no record: «does not answer»
    and «Try again». The app never starts an office by itself — one that is off may be off on purpose (a move, an
    update), and one missed answer is asked again before anything is said;
  - another office whose console did not load (the network failed it): «does not answer» and «Try again», the
    rail still beside it. A page that came with an HTTP error is a page, and stays on screen.
- **Links** `dgo://open?office=<host>&path=/#/m/indox` open an office of the app at a screen of its CONSOLE — a path
  of the console's own origin, never another host of the office or an address of the link's choosing (any web page
  can fire a `dgo://` link: `offices.js` consoleScreen, DGO-2843); `dgo://usage` opens the window that says what the
  office on this computer uses (it shows, and starts nothing).
- **Installing the office on Windows** (DGO-2843, not yet proven end to end — a clean Windows computer is needed):
  the office runs in WSL, in a distro named «Ubuntu» (`dgo.cmd`). «Install» checks WSL and that distro: with WSL there
  and no Ubuntu, it installs Ubuntu for the person (`wsl --update`, `wsl --install -d Ubuntu --no-launch`; the
  Store's `ubuntu.exe install --root` on an older WSL) — no administrator; with no WSL at all, Windows' administrator
  prompt, once (a «no» is said as such; Windows may then want a restart — said as a step of the install, «The computer
  needs a restart», and «Continue the installation» goes on after it). An Ubuntu the person already has is used only
  with their yes. Then the version's tag cloned into `%USERPROFILE%\DigitalOffice`, the office's `dgo.cmd install
  windows` (WSL's file permissions, the engine; when it changed WSL's settings that distro alone starts again — `wsl
  --terminate Ubuntu`), and `dgo.cmd run`. Never a second office where one is recorded already, and never a folder
  inside OneDrive (it syncs the office's files and its `.env` to the cloud; `dgo install windows` warns about a
  checkout there too).
- **What the first screen says on Windows before «Install»** (DGO-3530, the owner's msg 5209 and his report, msg
  5220): six cells — the folder in full, the free space, the memory, the system, WSL as `wsl.exe --list` answered it
  (asked as the screen opens; «checking» meanwhile) and the version. An administrator and a restart are said only
  where WSL itself is missing; «Ubuntu is added, with no administrator» where WSL is there without it; «asked before
  it is used» for an Ubuntu the person had. Elsewhere four cells; on Linux the button is «Installation guide», never
  an «Install» that only opens the docs.
- **The office's folder is a git checkout** (DGO-3530, the report's item 8): the version's tag, `git clone --depth 1
  --branch v<version>` — a Mac's own git (Apple's command line tools, which the install asks for first); on Windows
  Git for Windows when it is on the PATH, else the git of the office's Ubuntu (`wsl --cd <folder> --exec git`, git
  put into the distro first when it has none, under Linux's own `timeout`). `git status` and `git log` work there,
  and the next version is `git fetch --depth 1 origin tag v<next>` away (a tag's clone is a detached HEAD: no `git
  pull`). Nothing is asked in the middle (`credential.helper=`, `GIT_TERMINAL_PROMPT=0`), git's progress moves the
  bar, and a clone that failed or ran past its 20 minutes is not tried by another git. Where no git can clone, the
  tag's archive instead — the same files without git's history (no `git status` or `git log` there), said in the
  install's lines and in `.dgo-desktop.json` (`"git": false`).
- **After the restart Windows wants for WSL** the first screen's button is «Continue the installation» (kept in
  `offices.json`, `resumeInstall`, until an install goes through); the restart's own page has nothing to press —
  installing again before the restart would ask for an administrator once more.
- **The `dgo` on the PATH** (the report's item 7): on Windows `dgo.cmd` — no `dgo.exe` is built for Windows — found
  in `$DGO_BIN`, the checkout `$DGO_ROOT` names, or the PATH, and run through `cmd.exe` like a recorded office.
- **On and off** (DGO-2843): the tray says whether this computer's office runs; «Start» runs it (`dgo run`), «Turn off
  the office…» asks first, by what it means, then stops it (`dgo stop`: the containers go, the data stays).
- **Start with Windows** (the tray's checkbox, the installed app on Windows): started so, the app comes up in the tray
  alone and the window waits until it is asked for. macOS 13+ does not say whether an app was opened at login, so the
  Mac has no such box yet.
- **A newer version** (DGO-2843): a minute after the start and once a day the app asks where the public release's
  «latest» leads (a redirect, no cookie, no account) and, when that version is newer than its own, says so in the
  tray's menu and once in a notice, with the download page. It offers, never installs: an update that installs itself
  wants a signed build. `DGO_NO_UPDATE_CHECK=1` turns the question off.
- **Its own log:** `<logs>/main.log` (on Windows `%APPDATA%\Digital Office\logs`), 1 MB and one older file — what it
  did and what broke, never a key, a session, a code or a password. An error nobody caught is written there; one
  before the window exists is shown in the system's box and the app ends, so the next start is clean.
- **Scrollbars:** Windows 11's own (Chromium's Fluent scrollbars), not the classic grey bar with arrows.

## The window is always where a person can reach it (`src/place.js`)

On the HP the installed app's window was found (2026-12-03) at the point Windows keeps minimised windows at, as a
normal window in its smallest size — running in the taskbar, nowhere on the screen — and the app had kept that
place in `offices.json`. How it was first spoiled is not proven (minimise, hide and show by the app keep it right;
a display change while minimised is the suspect), so the rule does not depend on the cause:

- a place is **kept** only while the window could be reached there: enough of its title bar on a screen's work area
  (`reachable`), never while minimised or full screen;
- the window is **made** at the kept place only then, no larger than the screen it is on — else in the middle of the
  main screen (`place`);
- a window nobody can reach is **brought back** whenever it is asked for (the tray, a second start of the app, a
  `dgo://` link, a restore) and when a screen is removed or its size or scale changes;
- a place corrected at the start is **saved** at once, and a window that was maximised opens **maximised** again
  (`maximized` in `offices.json`).

Tests: `test/place.test.mjs` (the measured case first).

## Security (Electron's checklist, as set in the research)

- Every renderer is sandboxed, with context isolation and no Node. The app's own screens get `preload-shell.js`.
- An office's page gets `preload-office.js`:
  - five functions: badge, notify, open-external, switch office, engine status;
  - answered only for the top frame of a page inside that office (`main.js` `fromOffice`).
- **Navigation** stays inside the office: its console and `*.<domain>`, on the office's own scheme. Anything else goes
  to the system's browser — `https`, `http`, `mailto` and `tel` only, never a file or a program (`src/offices.js`).
- **Permissions:**
  - camera, microphone and screen sharing: only the office's meetings (`meet.<domain>`);
  - notifications, the clipboard and full screen: the office's pages;
  - nothing else, ever.
- **Fuses** (`electron-builder.yml`): no run-as-Node, no `NODE_OPTIONS`, no `--inspect`, code only from the app's
  archive, the archive's integrity checked, and no extra privileges for the app's own `file://` screens. A packaged
  app refuses to start with Chromium's remote debugging (`--remote-debugging-port|pipe`), or with any switch that
  hands its traffic or its trust to another program: a proxy, rewritten names, certificates never checked, a page's
  own checks off, an extension (`REFUSED_SWITCHES`, DGO-2843).
- **The app's own screens** live in a session that grants nothing at all, and what they send is answered only from the
  top frame of one of the app's own files (`fromShell`, compared as a path); one that crashes comes back, twice a
  minute at most.
- **An office's scope includes its port** (DGO-2843): any program of this computer may listen at
  `http://x.localhost:3000`, and it is not the office — it keeps neither the office's view, its permissions nor its
  sign-in.
- **The office's record** (`~/.dgo/office.json`) may name only the person's own folders — the profile, a WSL distro's
  own disk — never another computer's share (`local.js` trustedPlace). The first folder the app runs it from is kept
  (`entry` in `offices.json`); a record that later names another folder is asked about before anything runs from
  there. A record that names a refused place is written in the log.
- **A LAN office over plain http:** the line above its sign-in says «not encrypted», where its password is typed.
- **The network:** an office's pages use WebRTC through the default route only, with no LAN addresses (meetings go
  through the office's bridge, P2P is off); names are resolved by the system's resolver; there is no Web Bluetooth;
  spelling is checked by macOS itself, and on Windows and Linux not at all (Electron would download Hunspell
  dictionaries from Google). macOS's question about the local network is needed only for an office opened by its LAN
  address.
- **Info.plist** (`scripts/after-pack.js`): no app-wide ATS exception; the camera, microphone and local-network
  reasons say what they are for, in English and Hebrew (`build/mac/he.lproj`). Electron's Bluetooth reasons stay: no
  page uses Web Bluetooth, but without a reason macOS would end the app on any touch of Bluetooth instead of asking.
- **http** is accepted only for this computer (`*.localhost`, loopback) and an office's LAN door (a private address);
  every other office is https.
- **This computer's key** (DGO-2793, `src/localkey.js`; the office's half is `platform-base/forward-auth/localkey.go`):
  the office that runs on this computer is not asked for a password by the app on the same computer.
  - The app makes a signing pair (Ed25519); the private half is sealed by the OS user's own store (`safeStorage`:
    DPAPI, the Keychain, the keyring) in the app's data folder (`local-key.json`), never in the office's folder. With
    no such store — Linux with no keyring included, where Electron's seal is a fixed word — the app keeps no key and
    the sign-in form is as before.
  - The public half is enrolled by the office's own command, run on this computer (`forward-auth local-key add`) —
    words the app builds itself, each a plain word (`local.js` `verb`). The door's address is asked of the same
    command every time (`local-key door`) and never kept: a kept address could be a port another program has since
    taken.
  - At the office's sign-in form (`/login` of this computer's office, nothing else) the main process asks the door
    on `127.0.0.1` for a nonce, signs it — a nonce and nothing else is ever signed — and puts the session it is
    handed in that office's cookie store: only the office's session cookie, for the sign-in address itself
    (`cookieOf`), and only while the view still stands at that same form, untouched (`sameForm`): no navigation
    begun since, nothing typed. The key never travels and nothing is put in an address.
  - One try a minute. A key the office refuses twice is forgotten and one new key is enrolled per run of the app,
    under the same name (`app-<the OS user>@<the computer>`), which replaces the old one at the office; an office
    that refuses even that is left alone for a day. A try that failed on the way to the door (the office still
    starting, its command refused once on a loaded computer) is made again a minute later, ten times at most, while
    the form stands untouched. A person who signs out in the app is not signed back in by it until the app is
    started again. Whatever fails, the form stays on screen as before.

## Run, test, build

```bash
cd packaging/desktop
npm ci
npm test                 # the rules of src/offices.js and the icons (node --test, no Electron)
npm start                # the app, unpackaged
npx electron-builder --linux deb rpm AppImage --publish never   # or --mac dmg --arm64 --x64 (on a Mac), --win nsis
```

A Windows installer built on Linux needs Wine (electron-builder's `electronuserland/builder:wine` image has it).

The icons are `build/icons/`, rendered from the office's mark by `scripts/app_icons.py`; every system's icon is made
from the 512.

The simulation of its screens, driving the same `src/ui/` files with a stand-in for the app's bridge:
`sim/index.html` (how to serve it is in its header).

## How it ships

`.github/workflows/desktop-app.yml` builds the installers on every version tag, on GitHub's own machines in the public
copy, and attaches them to that version's release:

| system | the file | installs to |
|---|---|---|
| Windows 10/11 x64 | `dgo-desktop-win-x64.exe` | this user's programs, no administrator; the Start menu and the desktop |
| macOS 13+ (Electron 45's floor), Apple silicon | `dgo-desktop-mac-arm64.dmg` | Applications (dragged there) |
| macOS 13+, Intel | `dgo-desktop-mac-x64.dmg` | Applications (dragged there) |
| Debian, Ubuntu | `dgo-desktop-linux-amd64.deb` | the launcher's list of apps |
| Fedora, RHEL | `dgo-desktop-linux-x86_64.rpm` | the launcher's list of apps |
| any Linux | `dgo-desktop-linux-x86_64.AppImage` | wherever it is put |

The names never carry the version, so `https://github.com/bina-solution/digital-office/releases/latest/download/<name>`
is always the newest. The docs' download page, with each system's first-run warning, is
`docs/src/content/docs/{he,en}/use/desktop-app.md`.

## Not yet — accounts a person opens with a payment and an identity check (DGO-1980)

- **Signing.** The builds are unsigned (macOS: ad-hoc), so Windows shows SmartScreen («More info → Run anyway») and
  macOS refuses the first open until «Open Anyway» in Privacy & Security. Waiting on:
  - Apple's Developer ID, the hardened runtime and notarization;
  - a Windows code-signing certificate, and the Microsoft Store.
- **Updates** (electron-updater, stable and beta channels) need signed builds and the download's own domain.
- **The ≤5 MB `dgo-install`** stays the download, and its signed manifest installs this app (the research, §5.1).
