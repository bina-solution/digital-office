// The Digital Office desktop app (DGO-1972). One window holds the offices a person works in: each office is its own
// console in its own session, a rail beside them once there are two, a first run that connects to an office or opens
// the one on this computer, and a tray icon that keeps the app (and the office's notices) alive when the window is
// closed. A thin shell: every screen inside the window is the office's own; the app adds only what a tab cannot.
//
// Security (Electron's checklist, as the research set it): every renderer sandboxed, no Node in any page; office
// pages get the five functions of preload-office.js and nothing else; a page leaves its office only for the system's
// browser; camera, microphone and screen sharing are granted to the office's meetings alone (offices.js mayGrant).
'use strict';
const {
  app, BaseWindow, BrowserWindow, WebContentsView, Menu, Tray, Notification, nativeImage, session, shell, ipcMain, net,
  desktopCapturer, dialog, screen, webContents,
} = require('electron');
const fs = require('node:fs');
const path = require('node:path');
const O = require('./offices');
const local = require('./local');
const words = require('./ui/i18n');

app.enableSandbox();
// No page of the app uses Web Bluetooth (offices.js mayGrant grants it to nobody), and macOS asks the person about
// Bluetooth as soon as a page reads the adapter's state: the API is not there at all (DGO-2520).
app.commandLine.appendSwitch('disable-blink-features', 'WebBluetooth');
// A packaged app never runs with Chromium's remote debugging: any program of this user could start it so and read
// every office's session through the port (DGO-2520).
if (app.isPackaged && ['remote-debugging-port', 'remote-debugging-pipe'].some((s) => app.commandLine.hasSwitch(s))) app.exit(1);
if (!app.requestSingleInstanceLock()) app.exit(0);

const UI = path.join(__dirname, 'ui');
const ICONS = app.isPackaged ? path.join(process.resourcesPath, 'icons')
  : path.join(__dirname, '..', 'build', 'icons');   // the app's icons (scripts/app_icons.py renders them from the mark)
const RAIL = 64;

let t, lang;                 // the words, once the system's language is known
let pendingLink = null;      // a dgo:// link that came before the window (macOS opens the app with it)
let win, tray, rail, welcome;
let settingsFile;
const views = new Map();     // origin → the office's WebContentsView
const state = { offices: [], current: null, adding: false, bounds: null, toldTray: false, setup: '' };
// the office on this computer: running/starting as before, and the installer's run (DGO-2510) — its phase, its bar,
// when it began, what stopped it, the first administrator's link its run printed, and the folder it lives in
const live = { running: false, starting: false, dgo: null, installing: false, failed: null, phase: '', pct: 0,
  startedAt: 0, dir: '', checks: null };
let notice = null;           // the «ready» notice: held, or macOS may lose its click with the object
const badges = new Map();
let quitting = false;

// ── what the app keeps: the offices, the one on screen, the window's place ──────────────────────────────────────
function load() {
  try {
    const s = JSON.parse(fs.readFileSync(settingsFile, 'utf8'));
    // a Mac kept «this computer» at :80 until 0.3.7, where its office never was (it is on :8080): moved, never doubled
    const here = (o) => (O.labelOf(o.origin).local && o.origin !== local.ORIGIN ? { ...o, origin: local.ORIGIN } : o);
    const kept = (s.offices || []).filter((o) => O.isOfficeOrigin(o.origin)).map(process.platform === 'darwin' ? here : (o) => o);
    state.offices = kept.filter((o, i) => kept.findIndex((x) => x.origin === o.origin) === i);
    if (process.platform === 'darwin' && s.current && O.labelOf(s.current).local) s.current = local.ORIGIN;
    state.setup = typeof s.setup === 'string' ? s.setup : '';
    state.current = state.offices.some((o) => o.origin === s.current) ? s.current : state.offices[0]?.origin || null;
    state.bounds = s.bounds || null;
    state.toldTray = !!s.toldTray;
  } catch { /* the first run: nothing kept yet */ }
}

function save() {
  const s = { offices: state.offices, current: state.current, bounds: state.bounds, toldTray: state.toldTray,
    setup: state.setup || '' };   // the first administrator's page, kept until it has been opened (an app restart keeps it)
  fs.mkdirSync(path.dirname(settingsFile), { recursive: true });
  fs.writeFileSync(`${settingsFile}.tmp`, JSON.stringify(s, null, 2));
  fs.renameSync(`${settingsFile}.tmp`, settingsFile);
}

function officesOut() {
  return {
    current: state.current,
    offices: state.offices.map((o) => {
      const { local: isLocal, label } = O.labelOf(o.origin);
      return { origin: o.origin, label, local: isLocal, running: isLocal && live.running, badge: badges.get(o.origin) || 0 };
    }),
  };
}

// ── one GET with no cookies and no redirect followed: how the app asks an address what it is ────────────────────
let probeSession;
function ask(url) {
  return new Promise((resolve) => {
    let done = false;
    const end = (r) => { if (!done) { done = true; clearTimeout(timer); resolve(r); } };
    const req = net.request({ url, session: probeSession, redirect: 'manual', useSessionCookies: false });
    const timer = setTimeout(() => { req.abort(); end({ status: 0, error: 'unreachable' }); }, 8000);
    req.on('redirect', (status, _method, location) => { req.abort(); end({ status, location }); });
    req.on('response', (res) => {
      let body = '';
      res.on('data', (c) => { if (body.length < 65536) body += c; });
      res.on('end', () => { let json = null; try { json = JSON.parse(body); } catch { /* not JSON */ } end({ status: res.statusCode, json }); });
    });
    req.on('error', () => end({ status: 0, error: 'unreachable' }));
    req.end();
  });
}

async function probe(address) {
  let tries;
  try { tries = O.candidates(address); } catch (e) { return { error: e.message }; }
  let answered = false;
  for (const origin of tries) {
    const r = await ask(`${origin}${O.PROBE_PATH}`);
    if (r.status) answered = true;
    const seen = O.readProbe(origin, r);
    if (seen.kind !== 'not-office') return seen;
  }
  return answered ? { kind: 'not-office' } : { error: 'unreachable' };
}

// ── an office's session and pages: what they may do ──────────────────────────────────────────────────────────────
const hardened = new Set();
function harden(ses, scope) {
  if (hardened.has(ses)) return;
  hardened.add(ses);
  ses.setPermissionRequestHandler((wc, permission, cb, details) =>
    cb(O.mayGrant(permission, details.requestingUrl || wc.getURL(), scope)));
  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin) => O.mayGrant(permission, requestingOrigin, scope));
  // spelling: macOS checks it itself; on Windows and Linux Electron would download Hunspell dictionaries from Google,
  // for every page of the session — a meeting's own window included (DGO-2520)
  if (process.platform !== 'darwin') ses.setSpellCheckerEnabled(false);
  // a meeting's «share screen»: the system's own picker where there is one (macOS 15+); elsewhere the person chooses
  // the screen, or cancels — never shared without being asked
  ses.setDisplayMediaRequestHandler(async (request, callback) => {
    if (!O.mayGrant('display-capture', request.securityOrigin || request.frame?.url || '', scope)) return callback(null);
    try {
      const screens = await desktopCapturer.getSources({ types: ['screen'] });
      if (!screens.length) return callback(null);
      // asked on the window the meeting is in: a meeting opened in its own window, else the app's
      const asker = request.frame && webContents.fromFrame(request.frame);
      const owner = (asker && BrowserWindow.fromWebContents(asker)) || win;
      if (owner === win) showWindow();
      const { response } = await dialog.showMessageBox(owner, {
        type: 'question', message: t.shareTitle, detail: t.shareText, noLink: true, defaultId: 0, cancelId: screens.length,
        buttons: [...screens.map((s, i) => s.name || `${t.screen} ${i + 1}`), t.cancel],
      });
      callback(response < screens.length ? { video: screens[response] } : null);
    } catch {
      callback(null);
    }
  }, { useSystemPicker: true });
}

function guard(wc, scope) {
  const leave = (e, url) => {
    if (O.inScope(url, scope)) return;
    e.preventDefault();
    if (O.mayOpenOutside(url)) shell.openExternal(url);
  };
  wc.on('will-navigate', leave);                       // the top frame only
  wc.on('will-redirect', (e, url) => { if (e.isMainFrame) leave(e, url); });   // a frame inside the page is the page's
  wc.setWindowOpenHandler(({ url }) => {
    if (O.inScope(url, scope)) {
      return { action: 'allow', overrideBrowserWindowOptions: { autoHideMenuBar: true, icon: iconPath(256),
        webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false,
          spellcheck: process.platform === 'darwin' } } };
    }
    if (O.mayOpenOutside(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  wc.on('did-create-window', (child) => guard(child.webContents, scope));
  // WebRTC through the default route only, with no host candidates for the LAN: a meeting's media goes to the office's
  // own bridge (P2P is off, apps/meet/web/custom-config.js), so no office page needs the local network — yet the app,
  // hidden after a meeting, made macOS ask for it (2026-11-25, DGO-2520).
  wc.setWebRTCIPHandlingPolicy('default_public_interface_only');
  // A page that holds its unload («leave the meeting?», a form not saved) is asked about, never obeyed in silence:
  // Electron cancels the close without a word, and a window that will not close is an app that will not quit. Quit
  // itself is not asked again (mayQuit asked already): a «stay» there would cancel the quit after the app's own window
  // was already closed.
  wc.on('will-prevent-unload', (e) => {
    if (quitting) return e.preventDefault();
    const owner = BrowserWindow.fromWebContents(wc) || win;
    const choice = dialog.showMessageBoxSync(owner, { type: 'question', message: t.leaveTitle, detail: t.leaveText,
      buttons: [t.leave, t.stay], defaultId: 0, cancelId: 1, noLink: true });
    if (choice === 0) e.preventDefault();      // leave: the page's beforeunload is overruled
  });
}

function officeView(origin) {
  if (views.has(origin)) return views.get(origin);
  const scope = O.scopeOf(origin);
  const ses = session.fromPartition(O.partitionFor(origin));
  harden(ses, scope);
  const v = new WebContentsView({ webPreferences: {
    session: ses, preload: path.join(__dirname, 'preload-office.js'),
    sandbox: true, contextIsolation: true, nodeIntegration: false, webSecurity: true,
    // macOS checks spelling itself; on Windows and Linux Electron would download Hunspell dictionaries from Google
    spellcheck: process.platform === 'darwin',
  } });
  guard(v.webContents, scope);
  v.webContents.on('page-title-updated', (_e, title) => { if (state.current === origin && !state.adding) win.setTitle(title); });
  v.webContents.loadURL(`${origin}/`);
  win.contentView.addChildView(v);
  views.set(origin, v);
  return v;
}

/** Which office sent an IPC: the top frame of an office's own page, or nobody. */
function fromOffice(e) {
  for (const [origin, v] of views) {
    if (v.webContents !== e.sender) continue;
    const frame = e.senderFrame;
    if (!frame || frame !== e.sender.mainFrame || !O.inScope(frame.url, O.scopeOf(origin))) return null;
    return origin;
  }
  return null;
}

// ── the window: one office, or the rail and the office on screen, or the first run ───────────────────────────────
function shellView(file) {
  const v = new WebContentsView({ webPreferences: {
    preload: path.join(__dirname, 'preload-shell.js'), sandbox: true, contextIsolation: true, nodeIntegration: false,
  } });
  v.webContents.on('will-navigate', (e) => e.preventDefault());
  v.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  v.webContents.loadFile(path.join(UI, file));
  win.contentView.addChildView(v);
  return v;
}

// Chromium counts a view's x from the leading edge: under a right-to-left locale, x=0 is the window's RIGHT side
// (measured: with LANG=he_IL the rail set at width−64 was drawn on the left)
const MIRRORED_LOCALE = /^(ar|fa|he|iw|ps|ur|yi)\b/i;

function layout() {
  const [w, h] = win.getContentSize();
  const showWelcome = state.adding || !state.offices.length;
  const showRail = !showWelcome && state.offices.length >= 2;
  // the rail stands on the side the office's own menu is on: the right in Hebrew, the left in English
  const railAtZero = (t.dir === 'rtl') === MIRRORED_LOCALE.test(app.getLocale());
  welcome.setVisible(showWelcome);
  welcome.setBounds({ x: 0, y: 0, width: w, height: h });
  rail.setVisible(showRail);
  rail.setBounds({ x: railAtZero ? 0 : w - RAIL, y: 0, width: RAIL, height: h });
  const office = { x: showRail && railAtZero ? RAIL : 0, y: 0, width: showRail ? w - RAIL : w, height: h };
  for (const [origin, v] of views) {
    v.setVisible(!showWelcome && origin === state.current);
    v.setBounds(office);
  }
  win.setTitle(showWelcome ? t.title : views.get(state.current)?.webContents.getTitle() || t.title);
}

function broadcast() {
  const out = officesOut();
  rail.webContents.send('dgo:offices', out);
  welcome.webContents.send('dgo:offices', out);
  refreshTray();
}

function open(origin, at) {
  if (!state.offices.some((o) => o.origin === origin)) return;
  state.current = origin;
  state.adding = false;
  const v = officeView(origin);
  if (at && O.inScope(at, O.scopeOf(origin))) v.webContents.loadURL(at);
  save();
  layout();
  broadcast();
}

function connect(origin) {
  if (!O.isOfficeOrigin(origin)) return;
  if (!state.offices.some((o) => o.origin === origin)) {
    const o = { origin, added: new Date().toISOString() };
    if (O.labelOf(origin).local) state.offices.unshift(o);    // «this computer» first: Ctrl+1, the rail's top
    else state.offices.push(o);
  }
  open(origin);
}

function addMode(on = true) {
  state.adding = on || !state.offices.length;
  if (on) welcome.webContents.reload();
  layout();
}

function showWindow() {
  cancelHide();
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

// On macOS the window leaves full screen before it hides: a full-screen window that is hidden leaves its own Space
// behind, black, and the app looks as if it never closed (the owner, 2026-11-25: "on closing it does not close, the
// screen just goes black", DGO-2520). Hidden once it has left (about 0.7 s), or after 3 s if macOS never says so; a
// window opened again meanwhile stays open. Windows and Linux hide at once, as before.
let cancelHide = () => {};
function hideWindow() {
  cancelHide();
  if (process.platform !== 'darwin' || !win.isFullScreen()) return win.hide();
  const left = () => { cancelHide(); if (!win.isDestroyed()) win.hide(); };
  const timer = setTimeout(left, 3000);
  cancelHide = () => { clearTimeout(timer); win.removeListener('leave-full-screen', left); cancelHide = () => {}; };
  win.on('leave-full-screen', left);
  win.setFullScreen(false);
}

// ── the office on this computer ───────────────────────────────────────────────────────────────────────────────────
const installedHere = () => !!live.dgo || local.installedAt(live.dir);

// The computer's checks are measured when the first screen asks and after a run ends — not on every line of a run
// (statfs, the cpus and the memory on the main thread, once per line, was the second reader's finding).
function freshChecks() { live.checks = local.checks({ dir: live.dir }); return live.checks; }
function localOut() {
  const c = live.checks || freshChecks();
  return { running: live.running, starting: live.starting, installing: live.installing, installed: installedHere(),
    failed: live.failed, phase: live.phase, pct: live.pct, startedAt: live.startedAt, origin: local.ORIGIN,
    checks: c.checks, canInstall: c.canInstall, macTools: c.macTools };
}
// what the tray shows changes with the state, not with the percentage: it is rebuilt only then (a rebuilt menu closes
// on macOS while it is open); the screen hears a run's progress at most every 400 ms
let trayWas = '';
function sendLocal() {
  welcome.webContents.send('dgo:local-state', localOut());
  const now = `${live.installing}|${live.starting}|${live.running}|${installedHere()}`;
  if (now !== trayWas) { trayWas = now; refreshTray(); }
}
let soon = null;
const sendLocalSoon = () => { if (!soon) soon = setTimeout(() => { soon = null; sendLocal(); }, 400); };
const sendLine = (line) => welcome.webContents.send('dgo:local-line', line);

async function pollLocal() {
  const was = live.running;
  live.running = await local.running(ask);
  if (live.running !== was) {
    if (live.running) { live.starting = false; live.failed = null; }   // an office that answers is no failure any more
    sendLocal();
    broadcast();
  }
}

// Asked every 15 s while the window is on screen, every 5 min while it is hidden — only the tray's line needs it then.
// It was every 15 s for as long as the app ran, window or not (DGO-2520). An install or a start asks on its own.
let pollTimer = null;
function schedulePoll() {
  clearTimeout(pollTimer);
  if (quitting || !win || win.isDestroyed()) return;   // the app is going: nothing more to ask
  pollTimer = setTimeout(async () => {
    try {
      if (!quitting && !win.isDestroyed()) await pollLocal();
    } finally {
      schedulePoll();                                   // one failed question never ends the asking
    }
  }, win.isVisible() ? 15000 : 300000);
}

/** The end of an install or a start: the office answers as one (a fresh engine takes minutes), then everything is told. */
async function settle(r, during) {
  if (r.ok) {
    live.phase = 'start'; live.pct = Math.max(live.pct, 92); sendLocal();
    if (!(await local.comesUp(ask, { tries: 150, gapMs: 4000 }))) {      // up to 10 minutes after dgo run said up
      r = { ok: false, phase: 'start', reason: 'the office did not answer in 10 minutes' };
      sendLine(`✗ ${r.reason}`);
    }
  }
  clearTimeout(soon); soon = null;
  live.installing = false; live.starting = false;
  live.failed = r.ok ? null : { phase: r.phase, reason: r.reason, during };
  if (r.ok) live.pct = 100;
  freshChecks();
  await pollLocal();
  if (live.running) live.failed = null;                                  // it ended badly, and answers all the same
  sendLocal();
  broadcast();
  if (r.ok && !win.isFocused() && Notification.isSupported()) {          // done while the window was away
    notice = new Notification({ title: t.ready, body: during === 'install' ? t.readyText : t.startedText, icon: iconPath(192) });
    notice.on('click', () => { showWindow(); openLocal(); });
    notice.show();
  }
}

/** «Install»: the office on this computer, by the app itself — the version's public tree and `./dgo run` (DGO-2510). */
function installLocal() {
  if (live.installing || live.starting || live.running) return localOut();
  if (!local.SUPPORTED.has(process.platform)) { shell.openExternal(local.INSTALL_URL); return localOut(); }
  Object.assign(live, { installing: true, failed: null, phase: 'check', pct: 0, startedAt: Date.now() });
  state.setup = ''; save();
  sendLocal();
  local.install({
    version: app.getVersion(), dir: live.dir, onLine: sendLine,
    onPhase: (phase, pct) => { live.phase = phase; live.pct = pct; sendLocalSoon(); },
  }).then((r) => { if (r.setup) { state.setup = r.setup; save(); } return settle(r, 'install'); },
    (e) => settle({ ok: false, phase: live.phase, reason: String(e && e.message || e) }, 'install'));
  return localOut();
}

async function startLocal() {
  if (live.starting || live.running || live.installing || !installedHere()) return localOut();
  Object.assign(live, { starting: true, failed: null, phase: 'engine', pct: 15, startedAt: Date.now() });
  sendLocal();
  const onLine = (line) => {
    sendLine(line);
    const link = local.setupLink(line); if (link && !state.setup) { state.setup = link; save(); }
    const p = local.phaseOf(line);
    if (p && local.PHASES.indexOf(p) > local.PHASES.indexOf(live.phase)) {
      live.phase = p; live.pct = Math.max(live.pct, { office: 45, start: 88 }[p] || 0); sendLocalSoon();
    }
  };
  // the office this app installed starts from its own folder; only with none there, a `dgo` on the PATH (a developer's)
  const code = local.installedAt(live.dir) ? await local.startIn(live.dir, onLine) : await local.start(live.dgo, onLine);
  sendLine(`run → ${code}`);
  await settle(code === 0 ? { ok: true } : { ok: false, phase: live.phase, reason: `run ended with ${code}` }, 'start');
  return localOut();
}

/** «Open the office»: this computer's office in the window — at its first administrator's page, while there is one. */
function openLocal() {
  connect(local.ORIGIN);
  if (state.setup && O.inScope(state.setup, O.scopeOf(local.ORIGIN))) {
    open(local.ORIGIN, state.setup);
    state.setup = ''; save();                     // opened once, in the office's own window: from here it is the office's
  } else if (state.setup) { state.setup = ''; save(); }                  // not this office's page: never opened
}

/** Quitting while the office is being installed stops the run with the app: asked first (the second reader). */
function mayQuit() {
  if (!(live.installing || live.starting) || !win) return true;
  const choice = dialog.showMessageBoxSync(win, { type: 'warning', buttons: [t.keepInstalling, t.quitAnyway],
    defaultId: 0, cancelId: 0, message: t.quitWhileInstalling, detail: t.quitWhileInstallingDetail });
  return choice === 1;
}

// ── the tray, the menu, links into the app ───────────────────────────────────────────────────────────────────────
function iconPath(size) {
  return path.join(ICONS, size > 192 ? 'icon-512.png' : 'icon-192.png');
}

function refreshTray() {
  if (!tray) return;
  const out = officesOut();
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: t.trayOpen, click: showWindow },
    { type: 'separator' },
    ...out.offices.map((o) => ({
      label: `${o.local ? t.thisComputer : o.label}${o.badge ? ` (${o.badge})` : ''}`, type: 'radio',
      checked: o.origin === out.current, click: () => { showWindow(); open(o.origin); },
    })),
    ...(out.offices.length ? [{ type: 'separator' }] : []),
    { label: `${t.thisComputer}: ${live.installing ? t.trayInstalling : live.starting ? t.trayStarting : live.running ? t.trayOn : t.trayOff}`, enabled: false },
    ...(!live.running && !live.installing && !live.starting && installedHere() ? [{ label: t.start, click: startLocal }] : []),
    { label: `${t.addOffice}…`, click: () => { showWindow(); addMode(); } },
    { type: 'separator' },
    { label: t.quit, click: () => { if (!mayQuit()) return; quitting = true; app.quit(); } },
  ]));
  const total = [...badges.values()].reduce((a, b) => a + b, 0);
  tray.setToolTip(total ? `${t.title} (${total})` : t.title);
  app.setBadgeCount(total);
}

function buildMenu() {
  const officeItems = Array.from({ length: 9 }, (_, i) => ({
    label: `${t.office} ${i + 1}`, accelerator: `CmdOrCtrl+${i + 1}`,
    click: () => { const o = state.offices[i]; if (o) open(o.origin); },
  }));
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    ...(process.platform === 'darwin' ? [{ role: 'appMenu' }] : []),
    { role: 'editMenu' },
    { label: t.office, submenu: [
      { label: `${t.addOffice}…`, accelerator: 'CmdOrCtrl+Shift+N', click: () => addMode() },
      { label: t.reload, accelerator: 'CmdOrCtrl+R', click: () => views.get(state.current)?.webContents.reload() },
      { type: 'separator' }, ...officeItems,
    ] },
    { role: 'viewMenu', submenu: [{ role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { type: 'separator' },
      { role: 'togglefullscreen' }, ...(app.isPackaged ? [] : [{ role: 'toggleDevTools' }])] },
    { role: 'windowMenu' },
  ]));
}

/** dgo://open?office=<host>&path=/#/m/indox — a link that opens an office of this app at a screen. */
function deepLink(link) {
  let u;
  try { u = new URL(link); } catch { return; }
  if (u.protocol !== 'dgo:' || u.hostname !== 'open') return;
  const host = (u.searchParams.get('office') || '').toLowerCase();
  const o = state.offices.find((x) => { const s = O.scopeOf(x.origin); return s.host === host || s.domain === host; });
  if (!o) return;
  showWindow();
  const at = new URL(u.searchParams.get('path') || '/', o.origin).href;
  open(o.origin, at);
}

// ── IPC: the app's own screens ───────────────────────────────────────────────────────────────────────────────────
function fromShell(e) { return e.sender === rail?.webContents || e.sender === welcome?.webContents; }
const shellHandle = (channel, fn) => ipcMain.handle(channel, (e, ...a) => (fromShell(e) ? fn(...a) : null));

ipcMain.on('dgo:hello', (e) => { e.returnValue = fromShell(e) ? { locale: lang, version: app.getVersion() } : {}; });
shellHandle('dgo:offices', () => officesOut());
shellHandle('dgo:probe', (address) => probe(address));
shellHandle('dgo:connect', (origin) => connect(origin));
shellHandle('dgo:open', (origin) => open(origin));
shellHandle('dgo:add', () => addMode());
shellHandle('dgo:back', () => addMode(false));
shellHandle('dgo:local-status', () => { if (!live.installing && !live.starting) freshChecks(); return localOut(); });
shellHandle('dgo:local-start', () => startLocal());
shellHandle('dgo:local-install', () => installLocal());
shellHandle('dgo:local-open', () => openLocal());

// ── IPC: an office's page (preload-office.js) ────────────────────────────────────────────────────────────────────
ipcMain.on('office:badge', (e, n) => {
  const origin = fromOffice(e);
  if (!origin) return;
  badges.set(origin, Math.min(9999, Math.max(0, Number(n) || 0)));
  broadcast();
});
ipcMain.on('office:notify', (e, title, body) => {
  const origin = fromOffice(e);
  if (!origin || !Notification.isSupported()) return;
  const n = new Notification({ title: String(title).slice(0, 200), body: String(body).slice(0, 1000), icon: iconPath(192) });
  n.on('click', () => { showWindow(); open(origin); });
  n.show();
});
ipcMain.on('office:open-external', (e, url) => { if (fromOffice(e) && O.mayOpenOutside(url)) shell.openExternal(url); });
ipcMain.on('office:switch', (e, which) => {
  if (!fromOffice(e)) return;
  const i = Number(which) - 1;
  const o = Number.isInteger(i) ? state.offices[i] : state.offices.find((x) => O.scopeOf(x.origin).host === which);
  if (o) open(o.origin);
});
ipcMain.handle('office:engine-status', (e) => (fromOffice(e) ? { running: live.running } : null));

// ── the app's life ───────────────────────────────────────────────────────────────────────────────────────────────
app.on('web-contents-created', (_e, wc) => wc.on('will-attach-webview', (ev) => ev.preventDefault()));
app.on('second-instance', (_e, argv) => {
  const link = argv.find((a) => a.startsWith('dgo://'));
  if (!win) { pendingLink = link || pendingLink; return; }     // launched twice before the window exists
  showWindow();
  if (link) deepLink(link);
});
// a site that asks for a client certificate gets none: Electron would otherwise hand it the first one, unasked
app.on('select-client-certificate', (e, _wc, _url, _list, callback) => { e.preventDefault(); callback(); });
app.on('open-url', (e, link) => { e.preventDefault(); if (win) deepLink(link); else pendingLink = link; });
app.on('activate', () => win && showWindow());
app.on('before-quit', (e) => {
  // Cmd+Q, the Dock's Quit, the system's log-out: while the office is being installed, asked first (the tray's Quit
  // asked already and set `quitting`)
  if (!quitting && !mayQuit()) { e.preventDefault(); return; }
  quitting = true;
});

app.whenReady().then(() => {
  // names are resolved by the system (getaddrinfo), as every other app's are: its DNS settings, its VPN, its filters —
  // Chromium's own resolver sent the queries to the router itself (DGO-2520)
  app.configureHostResolver({ enableBuiltInResolver: false });
  t = words(app.getPreferredSystemLanguages()[0] || app.getLocale());
  lang = t.dir === 'rtl' ? 'he' : 'en';
  app.setAppUserModelId('il.co.digital-office.desktop');
  if (!app.isDefaultProtocolClient('dgo')) app.setAsDefaultProtocolClient('dgo');
  settingsFile = path.join(app.getPath('userData'), 'offices.json');
  probeSession = session.fromPartition('probe', { cache: false });
  load();
  live.dgo = local.findDgo();
  live.dir = local.officeDir();

  const b = state.bounds;
  const onScreen = b && screen.getAllDisplays().some((d) => {
    const a = d.workArea;
    return b.x < a.x + a.width && b.x + b.width > a.x && b.y < a.y + a.height && b.y + b.height > a.y;
  });
  win = new BaseWindow({ width: 1280, height: 820, minWidth: 720, minHeight: 480, ...(onScreen ? b : {}),
    title: t.title, icon: iconPath(512), autoHideMenuBar: true, show: false });
  welcome = shellView('welcome.html');
  rail = shellView('rail.html');
  if (state.current) officeView(state.current);
  buildMenu();
  tray = new Tray(nativeImage.createFromPath(iconPath(192)).resize({ width: 16, height: 16 }));
  tray.on('click', showWindow);
  refreshTray();
  layout();
  win.show();

  win.on('resize', layout);
  // the place to come back to: the window's normal bounds, never those of maximised, full screen or minimised
  for (const ev of ['resize', 'move']) win.on(ev, () => { state.bounds = win.getNormalBounds(); });
  win.on('close', (e) => {
    save();
    if (quitting || process.platform === 'darwin' && !tray) return;
    e.preventDefault();                       // the office keeps its notices: the window hides, the tray stays
    hideWindow();
    if (!state.toldTray && process.platform !== 'darwin' && Notification.isSupported()) {
      state.toldTray = true;
      save();
      new Notification({ title: t.title, body: t.keepsRunning, icon: iconPath(192) }).show();
    }
  });
  pollLocal();
  schedulePoll();
  win.on('show', () => { pollLocal(); schedulePoll(); });
  const link = pendingLink || process.argv.find((a) => a.startsWith('dgo://'));
  if (link) deepLink(link);
});
