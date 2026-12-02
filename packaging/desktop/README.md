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
- **A tray icon:** the window closes to it, and the office's notices keep coming; Quit is in its menu. On macOS a
  window in full screen leaves it before it hides (hidden in full screen, it left its Space black), and a page that
  holds its close («leave the meeting?») is asked about instead of keeping the window open in silence — Quit is not
  asked again.
- **This computer's office** is looked for on a Mac at `console.localhost:8080` (its engine's edge), elsewhere on
  port 80 (`src/local.js` originFor); every 15 s while the window is shown, every 5 min while it is hidden.
- **Links** `dgo://open?office=<host>&path=/#/m/indox` open an office of the app at a screen.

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
  app refuses to start with Chromium's remote debugging (`--remote-debugging-port|pipe`).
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
