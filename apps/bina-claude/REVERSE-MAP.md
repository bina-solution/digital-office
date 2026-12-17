# Claude Desktop from the inside: every door a program could use (DGO-3299)

The owner, msg 4630 (2026-12-13): «תעשה ריברס אנגנירינג מלא ליישום קלוד דסקטופ … חייב למצוא את הדרך האולטמטיבית
לשלוט ביישום הזה ובכל ישום שליטה מלאה יציבה ומקבילית בלי שום לאג שבירות וחוסר יציבות».

This is phase 1 of that item: a static reading of the installed app, plus what the running one shows from outside
(its processes, its sockets). At the end are phase 2's first measurements, taken on a throwaway copy. Today's hand
on the app, the window read and pressed, is in [DISPLAY-MAP.md](DISPLAY-MAP.md).

**Read on the HP, 2026-12-13, inside `bina-claude-desktop-hp`:** claude-desktop **4.4212.0** (Electron 44.9.3,
Chrome 152.0.7977.167), its bundled Claude Code **2.1.309**, Agent SDK **0.3.309**. `app.asar` (55 MB) was copied
out and extracted in a scratch folder (never in the checkout); the fuses were read from a copy of the binary. The
live app was not touched: nothing restarted, no debugging switch, no credential, keyring entry or token value read.
The code is minified, so the names below are the app's own strings (channel names, argument names, log words).
Every count was made by a script and checked by a second reader.

## The verdict, door by door

| Door | A program can reach it? | What it gives | Phase 2 |
|---|---|---|---|
| CDP (`--remote-debugging-port`/`-pipe`) | **No, in this version.** The app refuses to start with any debugging switch unless a signed token is in its environment | — | closed; not to be worked around |
| Node inspector, `ELECTRON_RUN_AS_NODE`, `NODE_OPTIONS` | **No.** Fuses off | — | closed |
| Patching `app.asar` | **No.** Embedded asar integrity on, load only from asar | — | closed |
| The typed IPC (`claude.web.LocalSessions.*` and 88 more interfaces) | Only from the app's own pages (`https://claude.ai` and kin, `app://localhost`) | the whole Code tab: start, send, read, stop, model, effort, mode | the ideal surface; no outside door reaches it |
| The single-instance socket (`SingletonSocket`) | **Yes**, any program of the app's user | `claude://` links: navigate, prefill, open a session; never sends | **measured on a copy:** ACK in 5–15 ms, against 5.2 s for a second instance |
| The accessibility tree (AT-SPI) | Not at runtime (DISPLAY-MAP); **from the start, yes** | the window's elements: read, press; text through focus + keys | **measured on a copy:** read and press with no pixels |
| Files on disk | **Yes** | every session's record and full transcript | reads are already pixel-free (`drive records`, `transcript`) |
| Claude Code's own socket per session (`$XDG_RUNTIME_DIR/cc-socks/<pid>.sock`) | Only with that session's own secret key, and only when it has cross-session messaging on | a message as **another session's**, possibly held for approval | not a candidate: the key is a credential |
| `ccd` CLI (`/usr/local/bin/ccd`) | **Not on Linux**: its installer answers "unavailable" and the build ships no `bin/ccd` | — | look on the MacBook (`mac-dgo`) |

## The process tree (the HP, live)

```
/usr/local/bin/bina-claude-desktop (launcher)
└─ claude-desktop --no-sandbox --disable-gpu --password-store=gnome-libsecret      main process (pid 460)
   ├─ zygotes, gpu-process, network service, audio, 2 × node service (utility)
   ├─ 2 × renderer                                                                 the windows' pages
   ├─ cowork-linux-helper -socket $XDG_RUNTIME_DIR/claude-cowork-vm.sock           Cowork's VM helper
   └─ per Code session:
      disclaimer --pgroup -- ~/.config/Claude/claude-code/2.1.309/<hash>/claude --output-format stream-json …
      └─ claude                                                                    one per live session
chrome_crashpad_handler (parent: pid 1)                                            crash reports
```

## The fuses (`npx @electron/fuses read`)

| Fuse | State | Meaning for a program |
|---|---|---|
| RunAsNode | Disabled | the binary can't run as Node |
| EnableNodeOptionsEnvironmentVariable | Disabled | no `NODE_OPTIONS --require` |
| EnableNodeCliInspectArguments | Disabled | no `--inspect` on the main process |
| EnableEmbeddedAsarIntegrityValidation | Enabled | a changed `app.asar` won't load |
| OnlyLoadAppFromAsar | Enabled | no loose app folder beside it |
| EnableCookieEncryption | Enabled | cookies encrypted through the keyring |
| GrantFileProtocolExtraPrivileges | Enabled | — |
| LoadBrowserProcessSpecificV8Snapshot | Disabled | — |
| WasmTrapHandlers | Enabled | — |

## Debugging switches: refused at start

The entry (`index.pre.js`) keeps a list of 16 switches, matched by prefix: `remote-debugging-port`,
`remote-debugging-pipe`, `ignore-certificate-errors`, `host-resolver-rules`, `host-rules`, `disable-web-security`,
`log-net-log`, `net-log-capture-mode`, `ssl-key-log-file`, `renderer-cmd-prefix`, `utility-cmd-prefix`,
`gpu-launcher`, `zygote-cmd-prefix`, `ppapi-plugin-launcher`, `nacl-loader-cmd-prefix`, `browser-subprocess-path`.
With any of them on the command line the app writes «Claude: refusing to start — a debugging or network-override
switch is present on the command line.» and exits 1, on every platform.

The one exception is `CLAUDE_CDP_AUTH` together with `CLAUDE_USER_DATA_DIR`: a token that names the data folder, is
at most 300 s old, and carries an Ed25519 signature checked against a public key built into the app. Only the
holder of the private key can make one; the code calls what it unlocks "developer-approved e2e test hooks". Without
a valid token, a packaged app also deletes `SSLKEYLOGFILE` and `CLAUDE_USER_DATA_DIR` from its environment.

DISPLAY-MAP (written on this same version) says `--remote-debugging-port` «works only from the app's start». The code
says the app does not start at all with it. This is a security control of the app, and the office does not try to
get around it.

## The IPC: one typed RPC, gated by the main process

Every call between a page and the main process is an Electron `invoke` on a channel named

```
$eipc_message$_<a fixed uuid>_$_<namespace>_$_<Interface>_$_<method>
```

The main process declares each interface with its full schema: methods, argument names and validators, result
validator, events. It refuses a call:

- whose sender frame is not a top frame (`senderFrame.parent === null`);
- whose origin is not `https://claude.ai`, `https://preview.claude.ai`, `https://claude.com`,
  `https://preview.claude.com` or `app://localhost`. `localhost` and `*.ant.dev` pass only with a developer
  override;
- whose arguments fail their validators («Argument "x" at position n … failed to pass validation»).

Five interfaces accept `app://localhost` alone: `Custom3pHelperRun`, `ClaudeAiImport`, `Custom3pApiKeySignIn`,
`Custom3pUsage`, `SessionStatusText`. The preload has an origin check of its own before it exposes anything. That
one is looser (it lets `localhost` and `*.ant.dev` through), so the main process's gate is the real one.

The API is complete, typed and parallel (every `invoke` is independent), but only the app's own pages can call it.

**Counted in `mainView.js` (the main view's preload): 89 interfaces, with 1,195 methods and 156 event
subscriptions.**

| Namespace | Interfaces (methods + events) |
|---|---|
| `claude.web` | **LocalSessions (345 + 10)**, LocalAgentModeSessions (134, Cowork), Launch (123), CoworkSpaces (34), CoworkArtifacts (27), MenuEvents (26), DeviceRegistry (19), FileSystem (19), LocalPlugins (19), WindowControl (19), CoworkScheduledTasks (18), Resources (17), ClaudeVM (16), CustomPlugins (15), WindowState (15), CCDScheduledTasks (13), ClaudeCode (11), RemoteControlServing (9), … DeepLink (1), Navigation (1); 61 in the preload, 62 declared by the main process |
| `claude.settings` (19) | Custom3pSetup (37), Extensions (28), ClaudeAiImport (24), HistoryImport (15), MCP (9), CcdCli (3), AppConfig, Startup, GlobalShortcut, … |
| others on `window` | `claude.simulator`, `claude.engineSurface`, `claude.buddy`, `claude.skills`, `claude.officeAddin`, `claude.hybrid`, `claude.windowVibrancy` |
| internal to the preload | `claude.telemetry` |

In the page they are `window["claude.web"].LocalSessions.<method>(…)`. These are the Code tab's hot-path methods,
with the argument names the main process validates:

| Method | Arguments |
|---|---|
| `start` | `info`: `cwd`, `message` required; `sessionId`, `model`, `effort`, `title`, `useWorktree`, `sourceBranch`, `permissionMode`, `systemPrompt`, `systemPromptAppend`, `mcpServers`, `images`, `agent`, `fastMode`, … optional |
| `sendMessage` | `sessionId`, `message`; `images`, `attachments`, `priority`, `messageUuid`, `typedText`, `sessionMentions`, … |
| `getAll` · `getSessionList` · `getSession` | — · — · `sessionId` |
| `getTranscript` · `getTranscriptTail` · `readTranscript` | `sessionId` · `sessionId`, `limit` · `request` |
| `interrupt` · `stop` · `archive` · `clearSession` | `sessionId` (+ `options` / `stashForResume`) |
| `setModel` · `setEffort` · `setPermissionMode` · `changeCwd` | `sessionId` + `model` / `effort` / `mode` / `cwd` |
| `cancelQueuedMessage` · `sendSteeredNow` | `sessionId`, `messageUuid` |
| events | `onEvent(event)`, `onToolPermissionRequest(request)`, `sessionDirectoryChanged(sessionId, dirPath)`, … |

`respondToToolPermission(requestId, decision)` is on the same interface. A permission prompt is the person's answer;
no office API built on this map answers one for him.

### The preloads, window by window

| Preload | What it puts on `window` |
|---|---|
| `mainView.js` | the namespaces above, `claudeAppBindings` (MCP list/connect, bindings), `claudeAppSettings`, `electronWindowControl`, `desktopBootFeatures`, `desktopHomePath`, `desktopManagedConfig`, `desktopEnterpriseConfig`, `desktopTelemetryConfig`, `desktopPreferredLanguages`, `desktopDeviceClass`, `electronIntl`, `buddyBle` |
| `mainWindow.js`, `quickWindow.js`, `aboutWindow.js`, `findInPage.js` | `desktopEssentialTelemetryDisabled`, `desktopBootPlaceholder` (main window) |
| `artifactShell.js`, `claudePagePreview.js` | `claudeDesktopArtifactPane` |
| `coworkArtifact.js` · `designWindow.js` · `buddy.js` | `cowork` · `omeletteDesktopPdf` · `buddy` |

The main view loads `https://claude.ai` in the standard mode (a claude.ai account). `ion-dist.asar` (185 MB) is a
bundled UI served as `app://localhost`, used by the third-party-inference mode.

## The session manager

A Code session is an **Agent SDK `query()`** in the main process. The SDK spawns the bundled Claude Code and talks
to it in stream-json over its stdin and stdout:

```
disclaimer --pgroup -- ~/.config/Claude/claude-code/<version>/<hash>/claude
  --output-format stream-json --verbose --input-format stream-json
  --model=… [--effort=…] --permission-prompt-tool=stdio
  --allowedTools=mcp__computer-use,mcp__ccd_session__…,mcp__ccd_session_mgmt__…  --disallowedTools=…
  --setting-sources=user,project,local --permission-mode=… [--allow-dangerously-skip-permissions]
  --include-partial-messages --await-initialize --thinking-display summarized --replay-user-messages
  --settings {…} [--resume <id>]
```

- `disclaimer --pgroup` starts each session in a process group of its own («Failed to create process group» is its
  error), so the session and its shells can be signalled as one.
- The desktop's own tools (`ccd_session`, `ccd_session_mgmt`, `ccd_view`, …) are SDK MCP servers inside the main
  process, reached over that same stdio. No socket carries them.
- The child's environment names it (`CLAUDE_CODE_ENTRYPOINT=claude-desktop`, `CLAUDE_CODE_DESKTOP_APP_VERSION`,
  `CLAUDE_AGENT_SDK_VERSION`, `CLAUDE_CODE_HOST_SESSION_ID`, …) and carries its sign-in (`CLAUDE_CODE_OAUTH_TOKEN`).
  Only the names were read.

Where state lives (`~/.config/Claude`, here `/config/.config/Claude`):

| Path | What |
|---|---|
| `claude-code-sessions/<account>/<org>/local_<id>.json` | one record per Code session (509 on the HP): `sessionId`, `cliSessionId`, `cwd`, `title`, `model`, `effort`, `permissionMode`, `isArchived`, `completedTurns`, `lastActivityAt`, `postTurnSummary`, …; beside them `scheduled-tasks.json`, `backlog/`, `waiting-input/` |
| `~/.claude/projects/<cwd as slug>/<cliSessionId>.jsonl` | the session's full transcript, written by Claude Code itself |
| `local-agent-mode-sessions/` | Cowork sessions, and the skills plugin each Code session is given |
| `claude-code/<version>/<hash>/claude` | the bundled Claude Code |
| `ccd-session-presets.json`, `git-worktrees.json`, `remote-control-state.json`, `window-state.json`, `config.json` | presets, worktrees, Remote Control, window, app config |
| `SingletonLock`, `SingletonCookie`, `SingletonSocket` | the single-instance lock (below) |

## `claude://` links

The router (`claudeURLHandler`) takes a link from `second-instance` or a cold start. It drops a duplicate argv it
has just seen and waits for the main view; a link that arrives while the view loads can be dropped («Timed out
waiting for mainView»). Then it switches on the host:

| Link | What it does |
|---|---|
| `claude://code/new?q=…\|prompt=…&folder=…&environment=…&runner_pool=…` (+ SSH target params) | the New session page, composer **filled, not sent**; the page shows its «Use caution» banner for a `q`. `file=` is read only for telemetry |
| `claude://code/continue?session=local_…\|last` | opens that session |
| `claude://code/needs-input[?session=…]` | the sessions waiting for the person |
| `claude://code/search` | session search |
| `claude://code/<project route>` | a Code project, thread or message |
| `claude://resume?session=<cli session uuid>` | **imports a Claude Code CLI session** into the app (it writes a session record) and opens it |
| `claude://cowork/new?q=…&folder=…&file=…` · `claude://cowork/shared-artifact?uuid=…` | Cowork |
| `claude://claude.ai/<new\|chat\|project\|settings\|customize\|tasks\|…>` | the chat side's pages |
| `claude://login/google-auth?code=…` · `claude://claude.ai/magic-link\|sso-callback\|mcp-auth-callback/…` | sign-in answers (Google's is accepted only for a sign-in the app started) |
| `claude://sable-otter` | the macOS «Change with Claude…» service |
| `claude://hotkey` · `preview` · `debug-handoff` | internal (the last two only in internal builds) |

No route in the desktop's code sends a message, answers a prompt or changes a setting. Links passed on to the page
depend on claude.ai itself.

## The single-instance hand-off

`app.requestSingleInstanceLock()` is Chromium's ProcessSingleton: `SingletonLock`, `SingletonCookie` and
`SingletonSocket` in the data folder, the socket itself in `/tmp/scoped_dir…/SingletonSocket` (live: pid 460, fd 37).
A second `claude-desktop <url>` connects there, hands over its cwd and argv, waits for `ACK` and exits. The first
gets `second-instance(argv, cwd)` and routes the URL.

That is how `drive link()` delivers every link today: it starts a whole second Electron process to write a few bytes
into that socket. On a loaded office that start took ~33 s against a 20 s limit (DGO-2597).

**The bytes**, captured from a real second instance on the throwaway copy (below) by standing in for its socket:

```
START \0 <cwd> \0 <argc> \0 <argv[0]> \0 … \0 <argv[argc-1]>
```

Electron 44 adds `argc` after the cwd. Chromium's own form, without it, is dropped silently: no `ACK`, no route.

## Every socket and listener

| Socket / port | Owner | What |
|---|---|---|
| `/tmp/scoped_dir…/SingletonSocket` | claude-desktop | the single-instance hand-off |
| `$XDG_RUNTIME_DIR/cc-socks/<pid>.sock` | a `claude` child with cross-session messaging on (not every one) | Claude Code's **uds-messaging**: other sessions' messages (`SendMessage`), idle notices, artifact replies. Newline-delimited JSON frames (`type: user\|control`, `action: …`). A connection must authenticate with the session's key (`[uds-auth]`, `~/.claude/sessions/<pid>.<hex>.key`, mode 0600), the peer's pid is checked, and a message can be held for the recipient's approval (permission-mode parity) |
| `$XDG_RUNTIME_DIR/claude-cowork-vm.sock` | cowork-linux-helper | Cowork's VM |
| `<control root>/ccd-br-XXXXXX/b.sock` (when used) | claude-desktop | the built-in browser's bridge to a session (`CLAUDE_BROWSER_BRIDGE`, a 64-hex token) |
| `<controlDir>/ap.sock` (when used) | the OpenSSH askpass helper | its control channel, behind a 32-byte random token |
| `<remote>/rpc.sock` | the SSH remote server | sessions on another host |
| `127.0.0.1:<random>` (moments) | claude-desktop | an MCP server's OAuth answer; a free-port probe for previews |

The app itself listens on no TCP port. In the container, `:3000` is the gate (`gate.mjs`), `:3100`/`:3101` are
nginx's (its config listens there) and `:8082` is selkies.

## Measured on a throwaway copy (phase 2, first round)

The copy: a container from the same image (`bina-claude-re-3299`, removed after), running the app alone on its own X
display (Xvfb), its own session bus and AT-SPI bus, its data on tmpfs, capped at 1 GiB and 1 CPU, outside the
office's networks, signed out. It was up in under 10 s at 335 MiB.

**The socket hand-off:**

| How | Result |
|---|---|
| `claude-desktop <url>` (today's way) | 5,180 ms on the idle copy; the router took the link |
| Chromium's form written directly | connected in 0.2–22 ms; dropped, no `ACK` |
| Electron 44's form written directly, 3 in a row | `ACK` in 15.3 / 8.3 / 4.8 ms; the router took all 3 |
| the same, 20 at once | 20/20 `ACK`, 20/20 routed; per call min/median/max 6 / 71 / 127 ms (one CPU) |

The router's own warning for an unknown path («unrecognized code path») was the proof of each delivery.

**AT-SPI from the start** (`NO_AT_BRIDGE` unset, the AT-SPI bus running, `--force-renderer-accessibility`, which the
app does not refuse):

| Act | Result |
|---|---|
| read | the app on the accessibility bus; the sign-in page's tree, 41 nodes (the frame's buttons, the document, its heading, words and buttons), walked in 26 ms |
| press | `Action.do_action` on «Dismiss»: 0.4 ms, the banner gone (41 → 38 nodes); on «Get started»: the Sign In form |
| write | the field exposes no EditableText (its interfaces: Accessible, Action, Collection, Component, Document, Hyperlink, Text). `Component.grab_focus` (0.3 ms) then keys (58 ms) wrote a dummy word, read back through Text, then cleared |

Not measured, and why: the composer and Send on a Code page need a signed-in app. A copy may not be signed in
(DGO-3299's hard rule), and the live app gets an accessibility tree only at its next start.

## What this means for phase 2

1. **CDP is out** for this build, and stays out: the refusal is deliberate and signed.
2. **The app's own API is the right shape** (typed, parallel, every Code verb), but only its own pages can call it.
   Nothing outside reaches it without one of the closed doors above.
3. **The doors a program can use:**
   - the single-instance socket, for every `claude://` link, in ms instead of seconds (DGO-2597), launching nothing,
     so no environment can be wrong;
   - AT-SPI from the app's start, to read every element and press every button by name. Text goes in through focus
     plus keys, one window at a time, about 0.1 s each;
   - the files, for every read.
4. **Next on a copy:** pop-out windows (`SessionPopouts`), one session per window, for parallel sends.
5. **On the MacBook:** the `ccd` CLI the Linux build lacks.
6. **Not candidates:**
   - Claude Code's socket: it needs each session's secret key.
   - Running sessions outside the app (the Agent SDK headless, then `claude://resume?session=` to show them): that
     needs a second sign-in, and bina-claude is the official app with one login (G105).

## Security notes (for the herd's security plan)

- Each session's sign-in token is in its process environment (`CLAUDE_CODE_OAUTH_TOKEN`). Anything running as the
  app's user in `bina-claude-desktop` can read `/proc/<pid>/environ`, so that container's user is the boundary.
- The app's own guards (the refused switches, the main process's origin gate, the asar integrity fuse, links that
  never send) are security controls. The office builds on them, never around them.
