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
  desktopCapturer, dialog, screen, webContents, safeStorage, protocol, globalShortcut,
} = require('electron');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const O = require('./offices');
const local = require('./local');
const localkey = require('./localkey');
const place = require('./place');
const { createAssist, keyFor } = require('./assist');
const words = require('./ui/i18n');

app.enableSandbox();
// No page of the app uses Web Bluetooth (offices.js mayGrant grants it to nobody), and macOS asks the person about
// Bluetooth as soon as a page reads the adapter's state: the API is not there at all (DGO-2520).
app.commandLine.appendSwitch('disable-blink-features', 'WebBluetooth');
// A packaged app never runs with Chromium's remote debugging: any program of this user could start it so and read
// every office's session through the port (DGO-2520).
// …nor with any switch that hands its traffic, or its trust, to another program: a proxy, rewritten names, a
// certificate never checked, a web page's own checks off, an extension loaded (DGO-2843, the review)
const REFUSED_SWITCHES = ['remote-debugging-port', 'remote-debugging-pipe', 'proxy-server', 'proxy-pac-url', 'proxy-auto-detect',
  'host-rules', 'host-resolver-rules', 'ignore-certificate-errors', 'ignore-certificate-errors-spki-list',
  'allow-insecure-localhost', 'disable-web-security', 'load-extension', 'remote-allow-origins', 'unsafely-treat-insecure-origin-as-secure',
  'user-data-dir', 'js-flags', 'inspect', 'inspect-brk'];
if (app.isPackaged && REFUSED_SWITCHES.some((s) => app.commandLine.hasSwitch(s))) app.exit(1);
if (!app.requestSingleInstanceLock()) app.exit(0);
// Windows 11's own scrollbars (thin, rounded, over the page while it scrolls) — the classic grey bar with its arrows
// made the office look like a web page in an old browser (DGO-2843; Chromium's Fluent scrollbars)
app.commandLine.appendSwitch('enable-features', 'FluentOverlayScrollbar,FluentScrollbar');

// THE APP'S OWN LOG (DGO-2843): what it did and what broke — never a key, a session, a code or a password (the lines
// that reach it are the app's own sentences). <logs>/main.log, one older file kept beside it, 1 MB each.
let logFile = '';
function note(...words) {
  const line = `${new Date().toISOString()} ${words.map((w) => (typeof w === 'string' ? w : JSON.stringify(w))).join(' ')}\n`;
  if (process.env.DGO_KEY_TRACE) process.stdout.write(line);
  if (!logFile) return;
  try {
    if (fs.existsSync(logFile) && fs.statSync(logFile).size > 1024 * 1024) fs.renameSync(logFile, `${logFile}.1`);
    fs.appendFileSync(logFile, line);
  } catch { /* a log that cannot be written never stops the app */ }
}
try { fs.mkdirSync(app.getPath('logs'), { recursive: true }); logFile = path.join(app.getPath('logs'), 'main.log'); } catch { /* no log */ }
// An error nobody caught is written down; one that comes before the app has its window — while it starts — leaves
// it with no window and no tray, holding the single-instance lock: said in the system's own box, and the app ends,
// so the next start is a clean one (the second reader: a silent half-started app otherwise)
function fatalOrNoted(kind, e) {
  note(kind, String(e && e.stack || e).slice(0, 2000));
  let up = false;
  // up, or going (a question still on its way when the window closed is no reason for a box): only noted
  try { up = quitting || (app.isReady() && !!win && !win.isDestroyed()); } catch { /* not declared yet: the module is loading */ }
  if (up) return;
  try { dialog.showErrorBox('Digital Office', String(e && e.message || e).slice(0, 500)); } catch { /* no box */ }
  app.exit(1);
}
process.on('unhandledRejection', (e) => fatalOrNoted('[unhandled]', e));
process.on('uncaughtException', (e) => fatalOrNoted('[uncaught]', e));

const UI = path.join(__dirname, 'ui');
// THE APP'S OWN SCREENS COME FROM app://shell/<file>, read out of the app's archive by this process (DGO-3532,
// DGO-3530). As file:// pages they were blank in every packaged build since 2026-11-25: with the
// grantFileProtocolExtraPrivileges fuse off (electron-builder.yml) file:// is Chromium's own loader, which cannot read
// inside app.asar — welcome.html never loaded and the window stayed white (the owner's Windows report, msg 5220). The
// fuse stays off (Electron's checklist, 18): these files are served by name, from src/ui alone, and nothing else is.
const SHELL = 'app://shell/';
const SHELL_TYPES = { '.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript' };
protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true } }]);
/** The file of src/ui an app://shell/ address names — a bare name of a known type, never a folder or a way out — or null. */
function shellFile(url) {
  let u;
  try { u = new URL(url); } catch { return null; }
  if (u.protocol !== 'app:' || u.host !== 'shell') return null;
  let name;
  try { name = decodeURIComponent(u.pathname.slice(1)); } catch { return null; }
  return /^[\w-]+(\.[\w-]+)*$/.test(name) && SHELL_TYPES[path.extname(name)] ? path.join(UI, name) : null;
}
// …and they are read ONCE, as the app starts (DGO-3690): «the office is off» is the screen for exactly the moments when
// something is stuck, so it comes whatever the disk or Node's four file threads are doing then — read per request,
// a screen waited behind every question to a folder that did not answer. Every served file of src/ui, by its path.
const shellFiles = new Map();
function readShell() {
  for (const name of fs.readdirSync(UI)) {
    if (SHELL_TYPES[path.extname(name)]) shellFiles.set(path.join(UI, name), fs.readFileSync(path.join(UI, name)));
  }
}
const ICONS = app.isPackaged ? path.join(process.resourcesPath, 'icons')
  : path.join(__dirname, '..', 'build', 'icons');   // the app's icons (scripts/app_icons.py renders them from the mark)
const RAIL = 64;
// the line above an office's sign-in page that says which office it is (ui/strip.html): as high as the window's
// buttons, which stand at one of its ends (CAPTION_H, below)
const STRIP = 40;

let t, lang;                 // the words, once the system's language is known
let pendingLink = null;      // a dgo:// link that came before the window (macOS opens the app with it)
let win, tray, rail, welcome, strip;
let settingsFile;
const views = new Map();     // origin → the office's WebContentsView
const state = { offices: [], current: null, adding: false, bounds: null, maximized: false, toldTray: false, setup: '',
  entry: '' };
// THE WINDOW'S TITLE BAR IS THE OFFICE'S OWN BAR (DGO-3149). The owner, 2026-12-10, of the strip Windows drew above the
// office: «הפס הזה למעלה נראה ממש גרוע … ברוב האפליקציות דסקטופ שאני רואה זה בלי הקו הזה, תראה איך זה בקלוד». As in
// Claude, Teams or VS Code, no title bar of the system's: its three buttons stand over the top of the page (Window
// Controls Overlay — `titleBarOverlay`), and the page's own bar is where the window is held, moved, snapped and
// double-clicked (app-region: drag — platform-base/console/static/wco.js for the console, ui/shell.css for the app's
// own screens). Measured on Electron 45.3.4 in this window's own shape, a BaseWindow of WebContentsViews (DGO-3149):
// the page is told where the buttons are (navigator.windowControlsOverlay: visible, 138 px at the right, 40 high);
// Windows hears «caption» over the page's drag region, «client» over a button on it, and minimise / maximise / close
// over its own three — so the window moves, snaps (Windows 11's layouts on the maximise button) and maximises on a
// double-click as every window does.
// THE SAME WINDOW ON LINUX AND macOS (DGO-3600, the owner's msg 5267). Linux: Electron draws the three buttons itself,
// at the window's trailing side as on Windows (the right; the left in Hebrew, measured), in the same ground and ink.
// macOS: the system's own three lights at the LEADING side — the left, the right in Hebrew (45.3.4's
// window_buttons_proxy.mm mirrors them under a right-to-left locale) — set in the middle of the bar's height (it
// centres them in `height`); their colours are the system's. The pages are told which side (wco.js: --wco-l, --wco-r),
// and the app's own screens are told their height (dgo:hello, dgo:caption; preload-shell.js), which the rail and, on a
// Mac, the welcome's brand column keep clear — on a Mac both stand on the lights' side. 0 in full screen: no buttons.
const CAPTION = ['win32', 'linux', 'darwin'].includes(process.platform);
const CAPTION_H = 40;
const INKED = process.platform !== 'darwin';   // the buttons' ground and ink are Windows' and Linux's to set
const SEE_THROUGH = '#00000000';     // the buttons' own ground: none — the bar under them shows through
const inks = new Map();              // origin → the ink of the bar its console draws under the buttons (office:caption)
const captionOptions = () => (!CAPTION ? {} : { titleBarStyle: 'hidden',
  titleBarOverlay: INKED ? { color: SEE_THROUGH, height: CAPTION_H } : { height: CAPTION_H } });
const hexOf = (css) => {
  const m = /rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/.exec(String(css || ''));
  return m ? `#${[m[1], m[2], m[3]].map((n) => Number(n).toString(16).padStart(2, '0')).join('')}` : '';
};
// the buttons are drawn in the ink of what is under them: the app's own screen or its line above the office (their
// text, read off the page), or the office's bar (as its console said it) — and the app's own ink while it has not
// said it, never the ink of the office shown before
let inkShown = '', inkAsked = 0;
const inkOf = async (v) => (v && !v.webContents.isDestroyed()
  ? hexOf(await v.webContents.executeJavaScript('getComputedStyle(document.body).color', false).catch(() => '')) : '');
async function captionInk() {
  if (!CAPTION || !INKED || !win || win.isDestroyed()) return;
  const asked = ++inkAsked;          // the newest question draws: an older answer that comes later is not the screen's
  const shell = welcomeMode() ? welcome : stripOn ? strip : null;
  const ink = (shell ? await inkOf(shell) : inks.get(state.current)) || await inkOf(strip);
  if (asked !== inkAsked || !ink || ink === inkShown || win.isDestroyed()) return;
  try {
    win.setTitleBarOverlay({ color: SEE_THROUGH, symbolColor: ink, height: CAPTION_H });
    inkShown = ink;                  // only once it is drawn: a call that failed is made again at the next change
  } catch (e) { note('[caption]', String(e && e.message || e)); }
}
// THE OFFICES WHOSE PAGE HAS NO BAR UNDER THE BUTTONS (DGO-3149, the second reader): an office whose console is older
// than its bar's handle (wco.js — another office's line, a client's office) or a page of the office that is not its
// console. Nothing there holds the window nor keeps clear of its three buttons, so the app's own line stands above it,
// as above a sign-in page: the window is held by it, and it leads back to the office.
const bare = new Set();
let stripOn = false;

// the office on this computer: running/starting as before, and the installer's run (DGO-2510) — its phase, its bar,
// when it began, what stopped it, the first administrator's link its run printed, and the folder it lives in.
// `office` is the one its own record names (local.js recorded(): a clone on C:, WSL's own disk); `asked` turns true
// with the first answer to «does it run» — until then nothing is said about an office nobody has asked yet.
const live = { running: false, starting: false, stopping: false, dgo: null, installing: false, failed: null, phase: '',
  pct: 0, startedAt: 0, dir: '', checks: null, office: null, asked: false };
// the offices whose console did not load (the office is off, the network is away): said on the app's own screen and
// loaded again when asked, never left as a blank window. Only a load the network failed counts: a page that came
// with an HTTP error (a 404 inside the office, an app's 502 while it rebuilds) is a page, and stays on screen.
const down = new Set();
// this computer's office, whose view holds what its edge answered before the office was up (a 404, a 502, nothing):
// loaded again when the office answers. Never a reason to hide an office that runs.
let stale = false;
// AN OFFICE'S VIEW IS ON SCREEN ONLY ONCE A PAGE OF IT HAS COME (DGO-3690). Until then the view is an empty white
// rectangle, for as long as its address takes to answer. Measured on 0.4.2 in front of a frozen WSL — a port that
// accepts and never says a byte: 17 s of white before «off» (the answer is only known after two 8 s questions), and
// white for ever at any other office whose server does the same. So until its first page the app's own screen stands
// there and says what it is waiting for («opening»), and an office whose first page has not come in OPEN_MS is one
// that does not answer (`down`, with its «Try again»). `came`: the offices a page of which has come in this run.
const came = new Set();
const OPEN_MS = 20000;
const openTimers = new Map();
function openBegan(origin) {
  if (came.has(origin) || openTimers.has(origin)) return;
  openTimers.set(origin, setTimeout(() => {
    openTimers.delete(origin);
    if (came.has(origin) || down.has(origin)) return;
    down.add(origin);
    if (origin === local.ORIGIN) stale = true;       // loaded again when this computer's office answers (pollLocal)
    layout(); broadcast();
  }, OPEN_MS));
}
function pageCame(origin) {
  clearTimeout(openTimers.get(origin));
  openTimers.delete(origin);
  if (came.has(origin)) return;
  came.add(origin);
  layout(); broadcast();
}
// «this computer's office» is one address (local.ORIGIN): another office at a localhost name — another port, a
// second engine — is an office like any other, and what is known of this computer's says nothing about it
const isHere = (origin) => origin === local.ORIGIN;
// WHICH OFFICE (DGO-2791): the offices whose view stands at their sign-in page. That page names no office — the owner,
// at his own computer, could not tell whether the window asked for the password of the office that runs there — so
// the app says it: a line above the page (ui/strip.html), and the window's title, which says it on every page.
const atSignIn = new Set();
const officeName = (origin) => (isHere(origin) ? t.officeHere : O.whereOf(origin));
// The page's own title first, cut at 60 characters and with no direction marks of its own — a page cannot push the
// office's name out of the title bar, or turn it around; an address is written left to right inside a Hebrew title
// (U+2066…U+2069: 192-168-16-100.sslip.io:8080 would otherwise be drawn with its parts in another order).
// The marks are named by their numbers: written as characters they would be invisible in this file.
const mark = (...codes) => String.fromCharCode(...codes);
const LTR_START = mark(0x2066), LTR_END = mark(0x2069);
const DIRECTION_MARKS = new RegExp(`[${mark(0x200e, 0x200f, 0x202a, 0x202b, 0x202c, 0x202d, 0x202e, 0x2066, 0x2067, 0x2068, 0x2069)}]`, 'g');
function titleOf(origin, page) {
  const name = isHere(origin) ? officeName(origin) : `${LTR_START}${officeName(origin)}${LTR_END}`;
  const own = String(page || '').replace(DIRECTION_MARKS, '').trim();
  if (!own || own === officeName(origin)) return name;
  return `${own.length > 60 ? `${own.slice(0, 60)}…` : own} — ${name}`;
}
function noteSignIn(origin, url) {
  const at = O.isSignIn(url, O.scopeOf(origin));
  // another page than the one a try is booked for (a wrong password, a link on the sign-in host): that try will not
  // be made, so the line stops saying it will — now, not when its minute is up
  if (keyTry.waiting && isHere(origin) && url !== keyTry.for) keyRests();
  if (at === atSignIn.has(origin)) return;
  if (at) atSignIn.add(origin); else atSignIn.delete(origin);
  if (!at && isHere(origin)) keyRests();        // the view left the sign-in: no try is owed to it any more
  layout(); broadcast();
}

// THIS COMPUTER'S KEY (DGO-2793): the office that runs on this computer is not asked for a password by the app on the
// same computer — whoever holds the computer already holds the office. When that office's view stands at its sign-in
// form, the app proves a key it keeps in the OS user's own store (localkey.js) at a door the office opens on this
// computer's loopback only, puts the session it is handed into that office's own cookie store, and loads the same
// address again: signed in now, the office sends the view on to where it was going. Only this computer's office
// (isHere), only its form (/login — never a second step, an invitation or the address gate's card), one try a minute:
// a page that is the form again after a try is left to the person, exactly as before. Whatever fails, the form stays.
// A person who signs out in the app is not signed back in by it: from the office's sign-out page on, the key rests
// until the app is started again (`left`) — the form is theirs, for whichever account they sign in with.
// A try that failed on the WAY to the door — the office still starting when the app opens, its command refused once on
// a loaded computer — is made again by the app itself, a minute later, while the form still stands untouched
// (localkey.retryIn: ten times at most; never after the office refused the key).
const keyTry = { running: false, waiting: false, for: '', at: 0, left: false, moved: false, tries: 0, timer: null, state: {} };
// What the app says of it, on the line above the form (officesOut → ui/strip.js; localkey.said, DGO-2842).
const keyState = () => localkey.said(keyTry);
function keyRests() {            // the next try, if one is set, is called off: the form is the person's
  clearTimeout(keyTry.timer);
  if (keyTry.waiting) { keyTry.waiting = false; broadcast(); }
}
// A PAGE THAT IS SLOW TO COME (DGO-2842): on the HP the console took three minutes to answer after the sign-in, and
// the window was a blank view all that time. After SLOW_MS of a main-frame load with nothing arrived, the line above
// the view says the office is answering slowly; it goes the moment the page comes, or fails.
const SLOW_MS = 4000;
const slow = new Set();
const slowTimers = new Map();
function loadBegan(origin) {
  clearTimeout(slowTimers.get(origin));
  slowTimers.set(origin, setTimeout(() => { slowTimers.delete(origin); slow.add(origin); layout(); broadcast(); }, SLOW_MS));
}
function loadCame(origin) {
  clearTimeout(slowTimers.get(origin));
  slowTimers.delete(origin);
  if (slow.delete(origin)) { layout(); broadcast(); }
}
// A page whose process died (a crash, the system short of memory) is loaded again by the app — twice in a minute at
// most; past that the app's own «does not answer» screen stands, with its «try again».
const crashes = new Map();
function pageDied(origin, wc, details) {
  if (!details || details.reason === 'clean-exit') return;
  const now = Date.now();
  const recent = (crashes.get(origin) || []).filter((at) => now - at < 60000);
  recent.push(now);
  crashes.set(origin, recent);
  // loaded again by its address, not reload(): a page that came from a form's post would ask before sending it again,
  // and a process that died before its first page has nothing to reload
  if (recent.length <= 2) setTimeout(() => { if (!wc.isDestroyed()) wc.loadURL(wc.getURL() || `${origin}/`).catch(() => {}); }, 800);
  else { down.add(origin); layout(); broadcast(); }
}
const keyStoreOK = () => localkey.storeOK({ available: safeStorage.isEncryptionAvailable(), platform: process.platform,
  backend: process.platform === 'linux' ? safeStorage.getSelectedStorageBackend() : '' });
// What a main-frame navigation that BEGINS in this computer's office means to the key: at the office's sign-out, the
// key rests for the rest of this run; any navigation while a try runs (the person's own form post among them — the
// last address still reads the same while it is on its way) means the form is no longer the one the try began at.
function noteStart(origin, url) {
  if (!isHere(origin)) return;
  if (keyTry.running) keyTry.moved = true;
  if (localkey.isSignOut(url) && O.isSignIn(url, O.scopeOf(origin))) { keyTry.left = true; keyRests(); }
}
// Whether the person touched the form: a field that no longer holds what the page gave it (so a field the page
// filled itself, a button's own text or a box's «on» is not «typed»; the hidden return-to is the page's own script's
// to change). Asked of the office's own sign-in page; an answer that does not come — a rejection, or two seconds —
// counts as touched: the form is left alone, and the try always ends.
const TYPED = "Array.from(document.querySelectorAll('input:not([type=hidden]), textarea')).some((i) => i.value !== i.defaultValue || i.checked !== i.defaultChecked)";
const askedIn = (promise, ms, late) => Promise.race([promise, new Promise((r) => setTimeout(() => r(late), ms))]);
const osUser = () => { try { return os.userInfo().username; } catch { return ''; } };   // an account with no user record
// What a try did, said on the app's own output when DGO_KEY_TRACE is set (the app started from a terminal): the one
// way to see why a form stayed on screen — never the key, the nonce or the session, only what happened and why.
const keyTrace = (...words) => note('[local-key]', ...words);       // the app's log, and its output under DGO_KEY_TRACE
async function tryLocalKey(origin, url, wc, again = false) {
  let mine = false;                 // this call's own try: only the call that began one ends it
  try {
    if (!isHere(origin) || wc.isDestroyed() || !localkey.mayTry(keyTry, Date.now())) return;
    if (again && wc.getURL() !== url) return;      // a try made again is for the form it was made for, still on screen
    const at = new URL(url);
    if (at.pathname !== '/login' || !O.isSignIn(url, O.scopeOf(origin))) return;
    if (!keyStoreOK()) { keyTrace('no store seals a key on this computer: the form is the way in'); return; }
    // nothing to ask on this computer — no office installed by the app, no record, no dgo — so no try is begun, and
    // the line never says the app is entering (the film, 2026-12-04: «Trying again (10 of 10)» over a computer with
    // no office of its own to ask)
    await refreshOffice();
    if (!local.installedAt(live.dir) && !live.office && !live.dgo) { keyTrace('no office on this computer to ask: the form is the way in'); return; }
    mine = true; keyTry.running = true; keyTry.moved = false; keyTry.at = Date.now();
    clearTimeout(keyTry.timer);
    keyTry.waiting = false;
    if (!again) keyTry.tries = 0;   // a form the view arrived at: its own count
    broadcast();                    // the line above the form says the app is entering by itself
    keyTrace(again ? `try again (${keyTry.tries} of 10)` : 'try', 'at', `${at.origin}${at.pathname}`);
    // still the form the try began at, untouched: a person who went elsewhere meanwhile, pressed the form, or began
    // to type — the office's command can take a while — is neither pulled back nor handed another account's session
    const sameForm = async () => {
      const gone = wc.isDestroyed();
      let typed = true;
      if (!gone) { try { typed = (await askedIn(wc.executeJavaScript(TYPED), 2000, true)) !== false; } catch { typed = true; } }
      const now = { destroyed: gone, url: gone ? '' : wc.getURL(), at: url, left: keyTry.left, moved: keyTry.moved, typed };
      const same = localkey.sameForm(now);
      if (!same) keyTrace('the form is no longer the one the try began at:', JSON.stringify({ gone, elsewhere: now.url !== url, left: now.left, moved: now.moved, typed }));
      return same;
    };
    await refreshOffice();
    // a record that names another entry than the one kept is run only once the person said so (DGO-2843 H1)
    if (!local.installedAt(live.dir) && live.office && !(await confirmOffice())) {
      keyTrace('the record names another entry than the one kept, and the person did not take it: not run');
      return;
    }
    const ses = session.fromPartition(O.partitionFor(origin));
    const r = await localkey.open({
      file: path.join(app.getPath('userData'), localkey.FILE), origin, signIn: at.origin, where: whereOffice(),
      name: localkey.keyName(os.hostname(), osUser()), verb: local.verb,
      seal: (text) => safeStorage.encryptString(text), unseal: (sealed) => safeStorage.decryptString(sealed),
      setCookie: async (cookie) => { if (!(await sameForm())) throw new Error('the form moved on'); return ses.cookies.set(cookie); },
      state: keyTry.state,
    });
    keyTrace('the try ended:', JSON.stringify({ ok: r.ok, why: r.why, enrolled: r.enrolled }), `after ${Math.round((Date.now() - keyTry.at) / 1000)} s`);
    if (r.ok) {
      keyTry.tries = 0;
      if (await sameForm()) wc.loadURL(at.searchParams.get('rd') ? url : `${origin}/`).catch(() => {});
    } else {
      const wait = localkey.retryIn(r.why, keyTry.tries);
      if (wait && await sameForm()) {
        keyTry.tries += 1;
        keyTry.waiting = true;
        keyTry.for = url;
        // the wait ends here whatever the next call finds: a form that moved meanwhile (a wrong password, a link on the
        // sign-in host) is not tried again, and the line must not go on saying it will be (the second reader)
        keyTry.timer = setTimeout(() => { keyTry.waiting = false; broadcast(); tryLocalKey(origin, url, wc, true); }, wait);
        keyTrace(`again in ${wait / 1000} s`);
      }
    }
  } catch (e) {
    // the form is on screen and stays: a key that could not be used costs nothing but the prompt it would have saved
    keyTrace('the try broke:', String(e && e.message));
  } finally {
    if (mine) { keyTry.running = false; broadcast(); }
  }
}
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
    state.maximized = !!s.maximized;
    state.toldTray = !!s.toldTray;
    state.entry = typeof s.entry === 'string' ? s.entry : '';
    // a pin kept as a whole entry (a build of this round before the reader) is its folder
    if (/(\.cmd|[\\/](dgo|bbox))$/i.test(state.entry)) state.entry = entryDir(state.entry);
    state.toldVersion = typeof s.toldVersion === 'string' ? s.toldVersion : '';
    state.madeDistro = !!s.madeDistro;
    state.resumeInstall = !!s.resumeInstall;
  } catch { /* the first run: nothing kept yet */ }
}

function save() {
  const s = { offices: state.offices, current: state.current, bounds: state.bounds, maximized: state.maximized,
    toldTray: state.toldTray, entry: state.entry || '', toldVersion: state.toldVersion || '', madeDistro: !!state.madeDistro,
    // an install waiting for the restart Windows wanted for WSL: after it, the first screen's button «Continue»
    resumeInstall: !!state.resumeInstall,
    setup: state.setup || '' };   // the first administrator's page, kept until it has been opened (an app restart keeps it)
  fs.mkdirSync(path.dirname(settingsFile), { recursive: true });
  fs.writeFileSync(`${settingsFile}.tmp`, JSON.stringify(s, null, 2));
  fs.renameSync(`${settingsFile}.tmp`, settingsFile);
}

/**
 * What the app's own screen is on for, or '' when the office itself is on screen: 'add' (another office is asked for),
 * 'first' (no office yet), 'local' (this computer's office is the one on screen and it does not answer), 'down'
 * (the office on screen did not load), 'opening' (no page of the office on screen has come yet: its view would be an
 * empty rectangle). An office nobody has asked yet is not called stopped.
 */
function welcomeMode() {
  // with no office yet the page is the first run whatever was pressed: it offers «only connect» itself, and
  // «another office» there would be a connection form with a Back that leads nowhere and no way to install
  if (!state.offices.length) return 'first';
  if (state.adding) return 'add';
  if (!state.current) return '';
  if (isHere(state.current) && live.asked && !live.running) return 'local';
  if (down.has(state.current)) return 'down';
  return came.has(state.current) ? '' : 'opening';
}
// What the first-run page was last loaded for — it reads it once, as it loads: its mode, and for «does not answer»
// and «opening» the office it names (two offices away at once: switching between them is another page, not the first
// one's words).
const welcomeKey = () => { const m = welcomeMode(); return m === 'down' || m === 'opening' ? `${m} ${state.current}` : m; };
let shownKey = '';

const awayFrom = (url, origin) => {
  if (!O.isConsoleOwn(url, origin)) return true;
  try { return new URL(url).searchParams.has('bare'); } catch { return true; }
};
function officesOut() {
  return {
    current: state.current,
    mode: welcomeMode(),
    offices: state.offices.map((o) => {
      const { local: isLocal, label } = O.labelOf(o.origin);
      // `here`: this computer's own office (local.ORIGIN) — what «running» and «does not answer» are known about;
      // `where`: its address as a person reads it (the strip above its sign-in page)
      // `key`: the app is entering this computer's office by itself (DGO-2842: the form stood there and said nothing) —
      //   'trying' while a try runs, 'again' between tries (with which of how many), absent otherwise;
      // `slow`: the page asked of this office has not come for a while — the strip says so over a blank view
      return { origin: o.origin, label, local: isLocal, here: isHere(o.origin), where: O.whereOf(o.origin),
        running: isLocal && live.running, badge: badges.get(o.origin) || 0,
        key: isHere(o.origin) ? keyState() : null, slow: slow.has(o.origin),
        // `insecure`: an office on the local network over plain http — a password typed there travels in clear, and
        // the line above its sign-in says so (DGO-2843, the review's M3); this computer's own loopback is not that
        insecure: O.insecureOrigin(o.origin),
        // `bare`: its view is on a page with no bar under the window's buttons, `page` that page's title (DGO-3149);
        // `away`: that page is not the console's home (an older office's console is bare too, and is the office
        // already; a console asked bare, `?bare=1`, is one app with no way to the office's home)
        bare: bare.has(o.origin), page: bare.has(o.origin) ? (views.get(o.origin)?.webContents.getTitle() || '') : '',
        away: bare.has(o.origin) && awayFrom(views.get(o.origin)?.webContents.getURL() || '', o.origin),
        signIn: atSignIn.has(o.origin) };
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
  // asked by the frame that asks (never the window's page in its place: a frame with no address of its own is not the
  // console), and with the window's page beside it — reading the clipboard is the console's to allow (mayGrant)
  const top = (wc) => { try { return wc && !wc.isDestroyed() ? wc.getURL() : ''; } catch { return ''; } };
  ses.setPermissionRequestHandler((wc, permission, cb, details) =>
    cb(O.mayGrant(permission, details.requestingUrl || '', scope, top(wc))));
  ses.setPermissionCheckHandler((wc, permission, requestingOrigin, details) =>
    O.mayGrant(permission, (details && details.requestingUrl) || requestingOrigin, scope, top(wc)));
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

// Whether a navigation of the whole window was asked by a frame INSIDE the page (a link with target="_top" in an app's
// frame, its top.location = …), not by the page itself, nor by the person or the app.
const fromInnerFrame = (e) => {
  try { const i = e && e.initiator; return !!i && !!i.parent; } catch { return false; }
};

// A page of the office in a window of its own (a meeting, an app): kept in the office as its opener is, and saying
// which office it is (DGO-2791).
function adopt(child, scope) {
  guard(child.webContents, scope);
  child.on('page-title-updated', (e, title) => { e.preventDefault(); child.setTitle(titleOf(scope.origin, title)); });
}
// A frame may send the top away with no press of the person's — a frame-buster, a script that tries again — so one
// address has one window, and no more than SIDE_MAX open in SIDE_MS; the window is shown when its page is drawn, so
// a link that was a download leaves no empty window behind (the second reader).
const SIDE_MS = 10000, SIDE_MAX = 3;
const sides = new Map();             // address → its window, while it is open
let sideTimes = [];
function pageWindow(url, wc, scope) {
  const was = sides.get(url);
  if (was && !was.isDestroyed()) {     // the same link again: its window, brought back (one still coming shows itself)
    if (was.isMinimized()) was.restore();
    if (was.isVisible()) was.focus();
    return;
  }
  const now = Date.now();
  sideTimes = sideTimes.filter((at) => now - at < SIDE_MS);
  if (sideTimes.length >= SIDE_MAX) { note('[own window] held', new URL(url).host); return; }
  sideTimes.push(now);
  const child = new BrowserWindow({ width: 1180, height: 800, show: false, autoHideMenuBar: true, icon: iconPath(256),
    webPreferences: { session: wc.session, sandbox: true, contextIsolation: true, nodeIntegration: false,
      spellcheck: process.platform === 'darwin' } });
  sides.set(url, child);
  adopt(child, scope);
  const gone = () => { if (!child.isDestroyed() && !child.isVisible()) child.destroy(); };
  let fetching = false;
  const fetched = (_e, item, from) => { if (from === child.webContents) { fetching = true; item.once('done', gone); } };
  wc.session.on('will-download', fetched);
  child.once('ready-to-show', () => { if (!child.isDestroyed()) child.show(); });
  child.on('closed', () => { wc.session.off('will-download', fetched); if (sides.get(url) === child) sides.delete(url); });
  // a page that did not come at all, or went outside the office (the guard handed it to the system's browser), is no
  // window: never shown, closed a minute on unless a download it began is still running — and so is one still not
  // drawn a minute on, which would otherwise hold its address (the second reader)
  child.loadURL(url).catch((e) => { if (!/ERR_ABORTED/.test(String(e && e.message))) gone(); });
  setTimeout(() => { if (!fetching) gone(); }, 60000);
}

/**
 * `home`, for an office's own view: its console's origin. A frame inside the console that sends the WHOLE window to a
 * page that is not the console would replace the console with it — and this window has no address bar and no back
 * button: the owner pressed Internic's «תצוגת הדפדפן» (a link with target="_top") and was left on Internic, the
 * console gone and no way back to it (DGO-3149). Such a page opens in a window of its own and the console stays.
 * The console's own addresses (its screens /#/m/…, its /api/signout) and the office's sign-in go where they were
 * sent, as before.
 */
function guard(wc, scope, home) {
  const leave = (e, url) => {
    if (O.inScope(url, scope)) return;
    e.preventDefault();
    if (O.mayOpenOutside(url)) shell.openExternal(url);
  };
  wc.on('will-navigate', (e, url) => {                 // the top frame only
    if (home && O.inScope(url, scope) && fromInnerFrame(e) && !O.isConsoleOwn(url, home) && !O.isSignIn(url, scope)) {
      e.preventDefault();
      note('[own window]', new URL(url).host);
      pageWindow(url, wc, scope);
      return;
    }
    leave(e, url);
  });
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
  wc.on('did-create-window', (child) => adopt(child, scope));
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
  guard(v.webContents, scope, origin);
  v.webContents.on('page-title-updated', (_e, title) => { if (state.current === origin && !welcomeMode()) win.setTitle(titleOf(origin, title)); });
  // A console that did not load: the network failed it. Not -3, a navigation given up for another (a redirect the
  // guard sent outside, a download); and not -379, an HTTP error that came with no page — that one, like any page
  // that came with an HTTP error, is an answer: inside an office that runs it stays on screen as a browser would
  // leave it (the second reader: a 404 under /a/<alias>/ or an app's 502 hid a running office behind «does not
  // answer»). For this computer's office such an answer is only remembered while the office is not up — its edge
  // says 404 or 502 before its console does — so the view is loaded again when it is.
  const here = isHere(origin);
  v.webContents.on('did-fail-load', (_e, code, _text, _url, isMainFrame) => {
    if (isMainFrame) loadCame(origin);          // an answer, if a failed one: the «slow» line has nothing more to say
    if (!isMainFrame || code === -3) return;
    if (here) { stale = true; pollLocal(); }
    // …and an answer is a page that came, as did-navigate counts one with an HTTP error (it is not emitted for -379):
    // without this an office whose / says 502 with no body stood at «opening», then at «does not answer»
    if (code === -379) { if (!(here && !live.running)) pageCame(origin); return; }
    down.add(origin); layout(); broadcast();
  });
  // a navigation is seen where it BEGINS — the office's /logout (its page, or the press on it) whatever it ends at,
  // and the person's own form post before it lands. Not a move inside one document (a #fragment, the history API).
  v.webContents.on('did-start-navigation', (e, url, inPlace, isMainFrame) => {
    const d = e && typeof e.url === 'string' ? e : { url, isMainFrame, isSameDocument: inPlace };
    if (d.isMainFrame && !d.isSameDocument) { noteStart(origin, d.url); loadBegan(origin); }
  });
  v.webContents.on('did-stop-loading', () => loadCame(origin));
  v.webContents.on('render-process-gone', (_e, details) => pageDied(origin, v.webContents, details));
  v.webContents.on('did-navigate', (_e, url, status) => {
    loadCame(origin);                           // the page came: something of it is on screen
    // …and from its first page on the view is the office's (pageCame) — but not what this computer's edge says before
    // its office is up (a 404, a 502: `stale`, below), which is no page of the office
    if (!(here && status >= 400 && !live.running)) pageCame(origin);
    noteSignIn(origin, url);
    if (here && status === 200) tryLocalKey(origin, url, v.webContents);   // (it catches everything itself)
    if (status >= 200 && status < 400) { if (here) stale = false; if (down.delete(origin)) { layout(); broadcast(); } }
    else if (here && status >= 400 && !live.running) stale = true;
  });
  // whether the page that came has a bar of its own under the window's buttons (the console's wco.js), asked as soon
  // as its document is read — before it is drawn on a console that has one, so the line never flashes above it. A
  // console asked for bare (`?bare=1`, a desk window's view — any link can name it) draws no bar: it has none (the
  // second reader)
  v.webContents.on('dom-ready', () => {
    if (!CAPTION) return;
    const probe = '!!(window.BinaWco && window.BinaWco.rect) && !new URLSearchParams(location.search).has("bare")';
    v.webContents.executeJavaScript(probe, false).catch(() => false).then((has) => {
      if (!has === bare.has(origin)) return;
      if (has) bare.delete(origin); else bare.add(origin);
      layout(); broadcast();
    });
  });
  // the line above such a page names it: its title, as it changes — told to the line alone (a chat that blinks its
  // title would otherwise rebuild the tray's menu with every blink)
  v.webContents.on('page-title-updated', () => {
    if (bare.has(origin) && state.current === origin && !strip.webContents.isDestroyed()) strip.webContents.send('dgo:offices', officesOut());
  });
  v.webContents.loadURL(`${origin}/`);
  openBegan(origin);                            // its first page has OPEN_MS to come; the app's own screen stands till then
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
// The app's own screens live in a session of their own that grants nothing at all — no camera, no notifications, no
// clipboard — whatever a screen asks (DGO-2843: they were on the default session, with no handlers).
let shellSes = null;
function shellSession() {
  if (shellSes) return shellSes;
  shellSes = session.fromPartition('shell', { cache: false });
  shellSes.setPermissionRequestHandler((_wc, _p, cb) => cb(false));
  shellSes.setPermissionCheckHandler(() => false);
  shellSes.protocol.handle('app', (req) => {
    const file = shellFile(req.url);
    const body = file && shellFiles.get(file);    // held since the start (readShell): no disk, no file thread
    if (body) return new Response(body, { headers: { 'content-type': `${SHELL_TYPES[path.extname(file)]}; charset=utf-8` } });
    note('[shell] 404', req.url.slice(0, 200));   // a screen's file that did not come is a line, never a silent blank
    return new Response('', { status: 404 });
  });
  return shellSes;
}
/** A screen of the app, loaded — and said in the log either way: a blank window had left no line at all (msg 5220). */
function loadShell(wc, file) {
  wc.once('did-finish-load', () => note('[shell]', file, 'loaded', wc.getTitle()));
  return wc.loadURL(SHELL + file).catch((e) => note('[shell]', file, 'failed', String(e && e.message || e).slice(0, 300)));
}
const shellCrashes = new Map();
function shellView(file) {
  const v = new WebContentsView({ webPreferences: {
    session: shellSession(), preload: path.join(__dirname, 'preload-shell.js'), sandbox: true, contextIsolation: true,
    nodeIntegration: false,
  } });
  v.webContents.on('will-navigate', (e) => e.preventDefault());
  v.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  // a screen of the app whose process died comes back by itself, as an office's page does (pageDied) — twice in a
  // minute at most: a screen that dies as it loads is not started again for ever (the second reader)
  v.webContents.on('render-process-gone', (_e, d) => {
    note('[shell gone]', file, d && d.reason);
    if (!d || d.reason === 'clean-exit') return;
    const now = Date.now();
    const recent = (shellCrashes.get(file) || []).filter((at) => now - at < 60000);
    recent.push(now);
    shellCrashes.set(file, recent);
    if (recent.length <= 2) setTimeout(() => { if (!v.webContents.isDestroyed()) loadShell(v.webContents, file); }, 800);
  });
  loadShell(v.webContents, file);
  win.contentView.addChildView(v);
  return v;
}

// Chromium counts a view's x from the leading edge: under a right-to-left locale, x=0 is the window's RIGHT side
// (measured: with LANG=he_IL the rail set at width−64 was drawn on the left)
const MIRRORED_LOCALE = /^(ar|fa|he|iw|ps|ur|yi)\b/i;

function layout() {
  const [w, h] = win.getContentSize();
  const mode = welcomeMode();
  const showWelcome = !!mode;
  // beside an office that is off or away the rail stays: the other offices are one click from it
  const showRail = state.offices.length >= 2 && (!showWelcome || mode === 'local' || mode === 'down' || mode === 'opening');
  // the rail stands on the side the office's own menu is on: the right in Hebrew, the left in English
  const railAtZero = (t.dir === 'rtl') === MIRRORED_LOCALE.test(app.getLocale());
  const office = { x: showRail && railAtZero ? RAIL : 0, y: 0, width: showRail ? w - RAIL : w, height: h };
  // the page reads what it is on for once, as it loads: shown for something else, it is loaded again
  const key = welcomeKey();
  if (showWelcome && key !== shownKey) { shownKey = key; welcome.webContents.reload(); }
  welcome.setVisible(showWelcome);
  welcome.setBounds(office);
  rail.setVisible(showRail);
  rail.setBounds({ x: railAtZero ? 0 : w - RAIL, y: 0, width: RAIL, height: h });
  // above an office's sign-in page, which office it is — above a page that is slow to come, that it is on its way —
  // and above a page with no bar under the window's buttons, its name and the way back to the office (bare): the
  // line takes its height from the page, nothing else moves
  const cur = state.current;
  const showStrip = !showWelcome && !!cur && (atSignIn.has(cur) || slow.has(cur) || bare.has(cur));
  stripOn = showStrip;
  const top = showStrip ? STRIP : 0;
  strip.setVisible(showStrip);
  strip.setBounds({ x: office.x, y: 0, width: office.width, height: STRIP });
  for (const [origin, v] of views) {
    v.setVisible(!showWelcome && origin === state.current);
    v.setBounds({ ...office, y: top, height: h - top });
  }
  const page = views.get(state.current)?.webContents.getTitle() || '';
  win.setTitle(showWelcome || !state.current ? t.title : titleOf(state.current, page));
  captionInk();
}

function broadcast() {
  const out = officesOut();
  rail.webContents.send('dgo:offices', out);
  welcome.webContents.send('dgo:offices', out);
  strip.webContents.send('dgo:offices', out);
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
  if (on && shownKey === 'add') welcome.webContents.reload();    // asked for again: a clean form (layout loads any other)
  layout();
}

// WHERE THE WINDOW IS (place.js): always somewhere a person can see it and take hold of it. On the HP the installed
// app's window was found at the point Windows keeps minimised windows at, as a normal window — running in the
// taskbar, nowhere on the screen — and the app had kept that place. So: a place is kept only while the window can be
// reached there (keepPlace), the window is made only at such a place, and it is brought back whenever it is asked
// for (the tray, a second start of the app, a link) or the screens change.
const WINDOW_SIZE = { width: 1280, height: 820 };
const workAreas = () => screen.getAllDisplays().map((d) => d.workArea);
const placed = (kept) => place.place(kept, workAreas(), screen.getPrimaryDisplay().workArea, WINDOW_SIZE);
function keepPlace() {
  if (!win || win.isDestroyed() || win.isMinimized() || win.isFullScreen()) return;
  const b = win.getNormalBounds();
  if (place.reachable(b, workAreas())) state.bounds = b;
}
function bringBack() {
  if (!win || win.isDestroyed() || !win.isVisible() || win.isMinimized() || win.isMaximized() || win.isFullScreen()) return;
  if (!place.reachable(win.getBounds(), workAreas())) win.setBounds(placed(null));
}
function showWindow() {
  cancelHide();
  if (win.isMinimized()) win.restore();
  win.show();
  bringBack();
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

// ── Azaria at a press (assist.js, DGO-4438) ─────────────────────────────────────────────────────────────────────────
const PRESS = keyFor(process.platform);
let pressed = false;                           // whether the system gave the app its key: another app may hold it
const assist = createAssist({
  office: () => (state.adding ? null : state.current),
  area: () => screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea,
  note,
  full: (at) => { showWindow(); if (at && state.current) open(state.current, `${state.current}/${at}`); },
  make: (bounds, origin) => {
    const scope = O.scopeOf(origin), ses = session.fromPartition(O.partitionFor(origin));
    harden(ses, scope);
    const w = new BrowserWindow({ ...bounds, show: false, frame: false, transparent: true, backgroundColor: '#00000000', hasShadow: false,
      resizable: false, minimizable: false, maximizable: false, fullscreenable: false, skipTaskbar: true, alwaysOnTop: true, title: t.press,
      ...(process.platform === 'darwin' ? { type: 'panel' } : {}),
      webPreferences: { session: ses, preload: path.join(__dirname, 'preload-assist.js'), sandbox: true, contextIsolation: true,
        nodeIntegration: false, webSecurity: true, spellcheck: process.platform === 'darwin', backgroundThrottling: false } });
    w.setMenu?.(null);
    guard(w.webContents, scope, origin);
    return w;
  },
});
// the bar's page alone, by its own top frame
ipcMain.on('assist:said', (e, verb, value) => {
  if (e.senderFrame && e.senderFrame === e.sender.mainFrame && O.isBar(e.senderFrame.url, assist.of())) assist.said(e.sender, String(verb), String(value || ''));
});

// ── the office on this computer ───────────────────────────────────────────────────────────────────────────────────
const installedHere = () => !!live.dgo || !!live.office || local.installedAt(live.dir);
// the folder the first screen names: the app's own install, else the one the office's record names
const officeFolder = () => (!local.installedAt(live.dir) && live.office ? live.office.dir : live.dir);
// «Open the office folder» (the owner, msg 5209, 2026-12-16: after installing he could not find it): the office's
// own folder in the system's file manager — only a folder that exists and holds an office, never a path made up
// from a record that pointed somewhere refused
// THE RECORD'S FOLDER IS NEVER ASKED ON THIS THREAD (DGO-3690). It may be on WSL's own disk (\\wsl.localhost\…), where
// a question wakes the distro and waits for it — for ever while its machine is frozen. The menus asked it with
// installedAt() every time they were built: measured on 0.4.2 with a folder that never answers, this process stopped
// in that call (state D, not one context switch in 3 s) and the window was white for the whole run. So whether there
// is a folder to open is asked off this thread, with a limit, one question at a time (local.installedAtSoon), when
// the record is read and when the menu's entry is pressed; the menus show what was last heard.
let folderThere = false;
function folderIs(now) {
  if (now === folderThere) return;
  folderThere = now;
  refreshTray();
  if (win && !win.isDestroyed()) buildMenu();
}
async function refreshFolder() {
  const dir = officeFolder();
  // a folder that answers after the wait (a distro slow to wake) is heard when it does, if it is still the one named
  const onLate = (there) => { if (officeFolder() === dir) folderIs(there); };
  folderIs(!!dir && await local.installedAtSoon(dir, { onLate }));
}
async function openOfficeFolder() {
  await refreshFolder();
  if (folderThere) shell.openPath(officeFolder()).catch(() => {});
}

/** The office's own record, read again (its folder may have moved, or been recorded since the app started). */
async function refreshOffice() {
  const was = live.office && live.office.entry;
  live.office = await local.recorded({ onRefuse: (dir) => note('[record]', 'not a folder of this person — not run from:', dir) });
  if ((live.office && live.office.entry) !== was) { live.checks = null; refreshTray(); }
  refreshFolder().catch(() => {});                 // in its own time: the caller never waits on a folder
}

// The computer's checks are measured when the first screen asks and after a run ends — not on every line of a run
// (statfs, the cpus and the memory on the main thread, once per line, was the second reader's finding).
// `asks`: only the app's own folder (live.dir) is asked here; the record's is another program's word about a place.
function freshChecks() {
  const dir = officeFolder();
  live.checks = local.checks({ dir, asks: dir === live.dir, wsl: live.wsl, madeDistro: !!state.madeDistro });
  return live.checks;
}
// WSL on a Windows computer with no office yet (DGO-3530): asked as the first screen asks, in the background — wsl.exe
// can take its minute on a busy computer, and the screen says «checking» meanwhile — so the screen says before
// «Install» what the install will do: an administrator and a restart only where WSL itself is missing
let wslAsking = null;
function refreshWsl() {
  if (process.platform !== 'win32' || wslAsking || live.installing || live.starting || installedHere()) return wslAsking;
  wslAsking = local.wslState().then((w) => { live.wsl = w; }, () => { live.wsl = { wsl: false, distro: false, answered: false }; })
    .then(() => { wslAsking = null; freshChecks(); sendLocal(); });
  return wslAsking;
}
function localOut() {
  const c = live.checks || freshChecks();
  return { running: live.running, starting: live.starting, stopping: live.stopping, installing: live.installing, installed: installedHere(),
    failed: live.failed, phase: live.phase, pct: live.pct, startedAt: live.startedAt, origin: local.ORIGIN,
    checks: c.checks, canInstall: c.canInstall, macTools: c.macTools, resume: !!state.resumeInstall };
}
// what the tray shows changes with the state, not with the percentage: it is rebuilt only then (a rebuilt menu closes
// on macOS while it is open); the screen hears a run's progress at most every 400 ms
let trayWas = '';
function sendLocal() {
  welcome.webContents.send('dgo:local-state', localOut());
  const now = `${live.installing}|${live.starting}|${live.stopping}|${live.running}|${installedHere()}`;
  if (now !== trayWas) { trayWas = now; refreshTray(); sendUsage(); }   // …and the usage window hears that the office runs, or stopped
}
let soon = null;
const sendLocalSoon = () => { if (!soon) soon = setTimeout(() => { soon = null; sendLocal(); }, 400); };
const sendLine = (line) => welcome.webContents.send('dgo:local-line', line);

// ── WHAT THE OFFICE USES (DGO-2799) ──────────────────────────────────────────────────────────────────────────────
// Windows charges the office's use to a row of its own («VmmemWSL») and moves it for nobody, so the app says it:
// the machine's memory as Windows counts it in the tray's menu (asked with the office's state, a few bytes of
// tasklist), and a small window with the office's own account by app, measured when a person asks — it can take a
// minute. `vm` bytes or null; `reading` local.readUsage's answer; `error` why the last measurement gave none.
const use = { vm: null, reading: null, measuring: false, error: '', measuredAt: 0 };
let usageWin = null;
const gbText = (bytes) => `${(bytes / 2 ** 30).toFixed(1)} GB`;
const usageOut = () => ({ ...use, running: live.running, platform: process.platform });
function sendUsage() { if (usageWin && !usageWin.isDestroyed()) usageWin.webContents.send('dgo:local-usage', usageOut()); }
async function refreshVm() {
  const was = use.vm;
  use.vm = live.running ? await local.machineMemory() : null;
  // the menu is rebuilt only when the figure it shows changed (a rebuilt menu closes on macOS while it is open)
  if ((use.vm && gbText(use.vm)) !== (was && gbText(was))) { refreshTray(); sendUsage(); }
}
// THE RECORD'S FOLDER IS TRUSTED ONCE (DGO-2843, the review's H1). The app runs the file the office's record names —
// by itself, with no click, at every sign-in (the local key's door). The first folder it runs from is kept
// (state.entry); a record that later names another folder is not run until the person says so. What this buys,
// honestly: a record rewritten to point elsewhere — an honest move, or a program that can write the record but not the
// app's own settings — is asked about before anything runs from there; the record's place is bounded too
// (local.js trustedPlace). Whatever can write the person's whole profile can also write these settings.
// `trustedOffice` is the record when its folder is the kept one; `confirmOffice` asks the person, once a run.
const entryDir = (entry) => (entry ? (process.platform === 'win32' ? path.win32 : path.posix).dirname(entry).toLowerCase() : '');
function trustedOffice() {
  const o = live.office;
  if (!o) return null;
  if (!state.entry && !o.guessed) { state.entry = entryDir(o.entry); save(); }   // never pinned on a guess
  return state.entry && entryDir(o.entry) === state.entry ? o : null;
}
let entryAsked = '';
let entryAsking = null;            // the question on screen: every caller waits for the person's one answer
async function confirmOffice() {
  const o = live.office;
  if (!o || trustedOffice()) return trustedOffice();
  if (o.guessed && !state.entry) return null;    // a folder that did not answer yet is neither pinned nor asked about
  if (entryAsking) return entryAsking;
  if (entryAsked === entryDir(o.entry) || !win || win.isDestroyed()) return null;   // asked in this run already
  entryAsked = entryDir(o.entry);
  entryAsking = (async () => {
    const { response } = await dialog.showMessageBox(win, { type: 'question', noLink: true, defaultId: 1, cancelId: 1,
      buttons: [t.entryUse, t.entryNot], message: t.entryTitle, detail: t.entryText(o.dir, o.entry) });
    if (response !== 0) { note('[record]', 'the person did not take the new folder'); return null; }
    state.entry = entryDir(o.entry); save();
    note('[record]', 'the person took the new folder');
    return o;
  })().finally(() => { entryAsking = null; });
  return entryAsking;
}
// the same three ways the office is started from: the app's own install, the office's record, a `dgo` on the PATH
const whereOffice = () => (local.installedAt(live.dir) ? { dir: live.dir } : trustedOffice() ? { entry: live.office.entry }
  : live.dgo ? { dgo: live.dgo } : null);
async function measure() {
  if (use.measuring) return usageOut();
  use.measuring = true; use.error = ''; sendUsage();
  try {
    // Asked once more, now, whether the office runs: what the tray knows may be minutes old, and asking an office
    // whose WSL machine was shut down would start that machine — a measurement shows, it never starts anything.
    await pollLocal();
    const where = whereOffice();
    if (!live.running) use.error = 'no-office';
    else if (!where) use.error = 'no-place';
    else {
      const r = await local.usage(where);
      if (r.error) use.error = r.error; else Object.assign(use, { reading: r, measuredAt: Date.now(), error: '' });
    }
  } catch (e) {
    use.error = 'other';
  } finally {
    use.measuring = false;                       // whatever happened, the window never stays at «measuring»
  }
  sendUsage();
  refreshVm();
  return usageOut();
}
function openUsage() {
  if (usageWin && !usageWin.isDestroyed()) { usageWin.show(); usageWin.focus(); return; }
  usageWin = new BrowserWindow({ width: 460, height: 640, minWidth: 360, minHeight: 420, title: t.usageTitle, icon: iconPath(512),
    autoHideMenuBar: true, webPreferences: { session: shellSession(), preload: path.join(__dirname, 'preload-shell.js'),
      sandbox: true, contextIsolation: true, nodeIntegration: false } });
  usageWin.webContents.on('will-navigate', (e) => e.preventDefault());
  usageWin.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  usageWin.on('closed', () => { usageWin = null; });
  loadShell(usageWin.webContents, 'usage.html');
}

// One question at a time: a second caller waits for the answer in hand, so an old answer never lands after a new one.
let polling = null;
function pollLocal() {
  if (!polling) polling = askLocal().finally(() => { polling = null; });
  return polling;
}
async function askLocal() {
  const was = live.running, first = !live.asked;
  let now = await local.running(ask);
  // One missed answer is no stopped office — a console that restarts, a loaded computer (the probe gives up after
  // 8 s): asked once more before the window says «off» and offers «Start» over an office that runs.
  if (!now && (was || first)) {
    await new Promise((r) => setTimeout(r, 1500));
    now = await local.running(ask);
  }
  live.running = now;
  live.asked = true;
  if (live.running !== was || first) {
    // …but its run may still be building beside it (DGO-4533): «Turn off» waits for the run's end, settle()
    if (live.running) { if (!live.runs) live.starting = false; live.failed = null; }   // an office that answers is no failure any more
    // its console did not load while it was off: loaded now, so the window goes from «off» to the office by itself
    if (live.running && (down.delete(local.ORIGIN) || stale)) {
      stale = false;
      const again = views.get(local.ORIGIN);
      // loaded again is awaited again: «opening» never stands with no limit behind it (the second reader)
      if (again) { again.webContents.loadURL(`${local.ORIGIN}/`); openBegan(local.ORIGIN); }
    }
    sendLocal();
    broadcast();
    if (win && !win.isDestroyed()) layout();
  }
}

/**
 * «Try again» on the screen of an office that does not answer: this computer's is asked whether it runs (one that
 * does comes back by itself, pollLocal), any other's console is loaded again. Resolves true when it answered.
 */
async function retry() {
  const origin = state.current;
  const v = origin && views.get(origin);
  if (!v) return false;
  if (isHere(origin)) {
    // its record may have been written since the page asked (a first `dgo run`): «Try again» finds it, and the page
    // goes from «does not answer» to «installed and off» with its «Start»
    await refreshOffice(); freshChecks(); sendLocal();
    await pollLocal();
    if (!live.running) return false;
    if (!down.has(origin)) return true;
  }
  return new Promise((resolve) => {
    const wc = v.webContents;
    const done = (ok) => { clearTimeout(timer); wc.removeListener('did-navigate', onNav); wc.removeListener('did-fail-load', onFail); resolve(ok); };
    const onNav = (_e, _url, status) => done(status >= 200 && status < 400);
    const onFail = (_e, code, _text, _url, isMainFrame) => { if (isMainFrame && code !== -3) done(false); };
    const timer = setTimeout(() => done(false), 15000);
    wc.on('did-navigate', onNav);
    wc.on('did-fail-load', onFail);
    wc.loadURL(`${origin}/`);
  });
}

// Asked every 15 s while the window is on screen (every 5 s while it shows this computer's office as off: the window
// is waiting for exactly that answer), every 5 min while it is hidden — only the tray's line needs it then.
// It was every 15 s for as long as the app ran, window or not (DGO-2520). An install or a start asks on its own.
let pollTimer = null;
function schedulePoll() {
  clearTimeout(pollTimer);
  if (quitting || !win || win.isDestroyed()) return;   // the app is going: nothing more to ask
  pollTimer = setTimeout(async () => {
    try {
      if (!quitting && !win.isDestroyed()) { await pollLocal(); await refreshVm(); }
    } finally {
      schedulePoll();                                   // one failed question never ends the asking
    }
  }, !win.isVisible() ? 300000 : welcomeMode() === 'local' ? 5000 : 15000);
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
  // a restart Windows wants for WSL is a step of the install, and the screen says it as one (DGO-3530)
  live.failed = r.ok ? null : { phase: r.phase, reason: r.reason, during, ...(r.restart ? { restart: true } : {}) };
  // …kept across the restart itself (the second reader: the page's «Continue» was gone after it), and ended by an
  // install that went through
  if (during === 'install' && (r.restart || r.ok) && state.resumeInstall !== !!r.restart) { state.resumeInstall = !!r.restart; save(); }
  if (r.ok) live.pct = 100;
  if (!r.ok && during === 'install') { live.wsl = null; refreshWsl(); }   // the install may have changed WSL: asked again
  freshChecks();
  refreshFolder().catch(() => {});                                       // an install made the folder the menus open
  await pollLocal();
  refreshVm();                                                           // the tray's figure, as soon as the office is up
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
async function installLocal() {
  const busy = () => live.installing || live.starting || live.running;
  if (busy()) return localOut();
  if (!local.SUPPORTED.has(process.platform)) { shell.openExternal(local.INSTALL_URL); return localOut(); }
  // never a second office beside one this computer has already recorded — off, or in a folder the app does not run
  // from: it would meet the first one's port and names (the second reader)
  // The record's folder may be on WSL's own disk, so it is asked off this thread, with the limit (DGO-3690): one that
  // is late is recorded by its word; one that answers «not there» (its distro removed) is no office any more, and
  // «Install» goes on — taken by its word alone it refused every press, with nothing left to start (the second reader)
  const recordedDir = async () => {
    let d;
    try { d = JSON.parse(fs.readFileSync(local.recordFile(), 'utf8')).dir; } catch { return false; }
    return typeof d === 'string' && !!d && (await local.thereSoon(d)) !== false;
  };
  if (process.platform === 'win32' && !local.installedAt(live.dir) && (live.office || await recordedDir())) {
    live.failed = { phase: 'check', reason: t.officeRecorded, during: 'install' };
    sendLocal();
    return localOut();
  }
  if (busy()) return localOut();                       // a second press while the folder was asked: one install
  Object.assign(live, { installing: true, failed: null, phase: 'check', pct: 0, startedAt: Date.now() });
  state.setup = ''; save();
  sendLocal();
  local.install({
    version: app.getVersion(), dir: live.dir, onLine: sendLine,
    onPhase: (phase, pct) => { live.phase = phase; live.pct = pct; sendLocalSoon(); },
    // an «Ubuntu» this app did not make is the person's: the office goes into it only with their yes
    madeDistro: () => { state.madeDistro = true; save(); },
    mayUseDistro: async () => {
      if (state.madeDistro) return true;
      if (!win || win.isDestroyed()) return false;
      const { response } = await dialog.showMessageBox(win, { type: 'question', noLink: true, defaultId: 1, cancelId: 1,
        buttons: [t.distroUse, t.cancel], message: t.distroTitle, detail: t.distroText });
      return response === 0;
    },
  }).then((r) => { if (r.setup) { state.setup = r.setup; save(); } return settle(r, 'install'); },
    (e) => settle({ ok: false, phase: live.phase, reason: String(e && e.message || e) }, 'install'));
  return localOut();
}

async function startLocal() {
  if (live.starting || live.running || live.installing || live.stopping || !installedHere()) return localOut();
  // asked once more, now: an office that answers is never started over (the tray's line may be minutes old)
  await pollLocal();
  if (live.starting || live.running || live.installing) return localOut();
  Object.assign(live, { starting: true, failed: null, phase: 'engine', pct: 15, startedAt: Date.now() });
  sendLocal();
  let n = 0;
  const onLine = (line) => {
    sendLine(line);
    const link = local.setupLink(line); if (link && !state.setup) { state.setup = link; save(); }
    const p = local.phaseOf(line);
    if (p && local.PHASES.indexOf(p) > local.PHASES.indexOf(live.phase)) live.phase = p;
    // each line moves the bar, as an install's does: it stood on 45 for 22 minutes of builds (DGO-4533)
    n += 1; live.pct = Math.max(live.pct, local.pctIn(live.phase, n, line)); sendLocalSoon();
  };
  // the office this app installed starts from its own folder; with none there, the one the office's own record names
  // (a clone on C:, WSL's own disk) — the entry the person trusted; only then a `dgo` on the PATH (a developer's)
  const own = local.installedAt(live.dir);
  // the person pressed Start: a record whose folder did not answer yet (a cold WSL), with nothing pinned, is started
  // at its word — its place passed trustedPlace — and pinned once that start succeeds (the second reader)
  const office = !own && live.office ? (await confirmOffice()) || (live.office.guessed && !state.entry ? live.office : null) : null;
  if (!own && live.office && !office) {
    Object.assign(live, { starting: false, failed: { phase: 'engine', reason: t.entryRefused, during: 'start' } });
    sendLocal();
    return localOut();
  }
  live.runs = true;
  let code;
  try {
    code = own ? await local.startIn(live.dir, onLine)
      : office ? await local.startOffice(office, onLine) : await local.start(live.dgo, onLine);
  } finally { live.runs = false; }
  sendLine(`run → ${code}`);
  if (code === 0 && office && !state.entry) { state.entry = entryDir(office.entry); save(); }
  await settle(code === 0 ? { ok: true } : { ok: false, phase: live.phase, reason: `run ended with ${code}` }, 'start');
  return localOut();
}

/**
 * «Turn off» (DGO-2843): this computer's office stops — every app of it, until it is turned on again; its data stays
 * (`dgo stop`: the containers go, the volumes are kept). Asked first, by its consequence; never while it installs or
 * starts. The office it stops is the one the app trusts (trustedOffice), the same three ways as «Start».
 */
async function stopLocal() {
  if (!live.running || live.starting || live.installing || live.stopping) return localOut();
  const own = local.installedAt(live.dir);
  const office = !own && live.office ? await confirmOffice() : null;
  const where = own ? { dir: live.dir } : office ? { entry: office.entry } : !live.office && live.dgo ? { dgo: live.dgo } : null;
  if (!where) return localOut();
  if (win && !win.isDestroyed()) {
    const { response } = await dialog.showMessageBox(win, { type: 'warning', noLink: true, defaultId: 1, cancelId: 1,
      buttons: [t.stopYes, t.cancel], message: t.stopTitle, detail: t.stopText });
    if (response !== 0) return localOut();
  }
  Object.assign(live, { stopping: true, failed: null, startedAt: Date.now() });
  note('[office]', 'turning off');
  sendLocal();
  let r;
  try { r = await local.verb(where, ['stop'], { timeoutMs: 10 * 60 * 1000 }); } catch (e) { r = { code: undefined, lines: [String(e && e.message)] }; }
  note('[office]', `turned off → ${r.code}`);
  live.stopping = false;
  if (r.code !== 0) live.failed = { phase: 'stop', reason: (r.lines || []).slice(-1)[0] || `stop ended with ${r.code}`, during: 'stop' };
  await pollLocal();
  sendLocal();
  broadcast();
  if (win && !win.isDestroyed()) layout();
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
  if (!(live.installing || live.starting || live.stopping) || !win) return true;
  const choice = dialog.showMessageBoxSync(win, { type: 'warning', buttons: [t.keepInstalling, t.quitAnyway],
    defaultId: 0, cancelId: 0, message: t.quitWhileInstalling, detail: t.quitWhileInstallingDetail });
  return choice === 1;
}

// ── THE APP AT THE COMPUTER'S SIGN-IN, AND A NEWER VERSION (DGO-2843) ─────────────────────────────────────────────
// «Start with Windows» / «Open at login»: the person's choice, in the tray; started so, the app comes up in the tray
// alone — the window waits until it is asked for, as every app that starts with the computer does.
// Windows only, and only the installed app: macOS 13+ does not say whether the app was opened at login (Electron's
// wasOpenedAtLogin), so there the window could not wait; a development run would register a bare electron.exe.
const LOGIN_ARG = '--at-login';
const canAtLogin = process.platform === 'win32' && app.isPackaged;
const loginItem = (on) => ({ args: [LOGIN_ARG], ...(on === undefined ? {} : { openAtLogin: on }) });
const atLogin = () => canAtLogin && !!app.getLoginItemSettings(loginItem()).openAtLogin;
function setAtLogin(on) {
  try { app.setLoginItemSettings(loginItem(!!on)); note('[login item]', on ? 'on' : 'off'); } catch (e) { note('[login item]', String(e && e.message)); }
  refreshTray();
}
const startedAtLogin = () => canAtLogin && process.argv.includes(LOGIN_ARG);

// A newer public version: asked a minute after the start and once a day, never with a cookie (local.LATEST_URL); said
// in the tray's menu and once in a notice. DGO_NO_UPDATE_CHECK=1 turns the question off (a managed computer).
const newer = { version: '' };
let versionNotice = null;
const openDownload = () => shell.openExternal(local.DOWNLOAD_PAGE);
async function checkVersion() {
  if (process.env.DGO_NO_UPDATE_CHECK) return;
  const r = await ask(local.LATEST_URL);
  const v = local.latestFrom(r && r.location);
  if (!v || !local.versionNewer(v, app.getVersion())) return;
  note('[version]', `${v} is out (this is ${app.getVersion()})`);
  if (newer.version !== v) { newer.version = v; refreshTray(); }
  if (state.toldVersion !== v && Notification.isSupported()) {
    state.toldVersion = v; save();
    // its own hold: `notice` is the «ready» notice's, whose click macOS would lose with the object
    versionNotice = new Notification({ title: t.title, body: t.newVersionText(v), icon: iconPath(192) });
    versionNotice.on('click', openDownload);
    versionNotice.show();
  }
}

// ── the tray, the menu, links into the app ───────────────────────────────────────────────────────────────────────
function iconPath(size) {
  return path.join(ICONS, size > 192 ? 'icon-512.png' : 'icon-192.png');
}

function refreshTray() {
  if (!tray) return;
  const out = officesOut();
  tray.setContextMenu(Menu.buildFromTemplate([
    ...(newer.version ? [{ label: t.newVersion(newer.version), click: openDownload }, { type: 'separator' }] : []),
    { label: t.trayOpen, click: showWindow },
    ...(state.current && !state.adding ? [{ label: t.press, click: () => assist.press(), ...(pressed ? { accelerator: PRESS, registerAccelerator: false } : {}) }] : []),
    ...(state.current && !state.adding ? [{ label: t.officeHome, click: () => { showWindow(); goHome(); } }] : []),
    ...(folderThere ? [{ label: t.openFolder, click: openOfficeFolder }] : []),
    { type: 'separator' },
    ...out.offices.map((o) => ({
      label: `${o.local ? t.thisComputer : o.label}${o.badge ? ` (${o.badge})` : ''}`, type: 'radio',
      checked: o.origin === out.current, click: () => { showWindow(); open(o.origin); },
    })),
    ...(out.offices.length ? [{ type: 'separator' }] : []),
    { label: `${t.thisComputer}: ${live.installing ? t.trayInstalling : live.starting ? t.trayStarting : live.stopping ? t.trayStopping : live.running ? t.trayOn : t.trayOff}`, enabled: false },
    ...(!live.running && !live.installing && !live.starting && !live.stopping && installedHere() ? [{ label: t.start, click: startLocal }] : []),
    // …and off again (DGO-2843): asked first, by what it means
    ...(live.running && !live.installing && !live.starting && !live.stopping && installedHere() ? [{ label: `${t.stopMenu}…`, click: stopLocal }] : []),
    // what the office here uses: Windows' own figure for its machine when there is one, and the way to the account by app
    // (the figure is the WSL machine's, and says so; it stands between an embedding mark and its end — a Hebrew menu
    // would otherwise draw «GB 9.4»)
    ...(live.running && whereOffice() ? [{ label: use.vm ? `${t.usageMenu} · ${mark(0x202a)}WSL ${gbText(use.vm)}${mark(0x202c)}` : `${t.usageMenu}…`, click: openUsage }] : []),
    { label: `${t.addOffice}…`, click: () => { showWindow(); addMode(); } },
    { type: 'separator' },
    ...(canAtLogin ? [{ label: t.atLogin, type: 'checkbox', checked: atLogin(), click: (item) => setAtLogin(item.checked) }] : []),
    { label: t.quit, click: () => { if (!mayQuit()) return; quitting = true; app.quit(); } },
  ]));
  const total = [...badges.values()].reduce((a, b) => a + b, 0);
  tray.setToolTip(total ? `${t.title} (${total})` : t.title);
  app.setBadgeCount(total);
}

// The way back, whatever page the office's view shows: the window has no address bar and no back button, and a page
// that is not the console left the owner with no way to the office (DGO-3149). Back, as in any browser (Alt+←); and
// the office's home — its console, loaded again — from the menu (Alt+Home) and from the tray.
function goBack() {
  const h = views.get(state.current)?.webContents.navigationHistory;
  if (h && h.canGoBack()) h.goBack();
}
function goHome() {
  const v = state.current && views.get(state.current);
  if (v) v.webContents.loadURL(`${state.current}/`).catch(() => {});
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
      { label: t.back, accelerator: process.platform === 'darwin' ? 'Cmd+[' : 'Alt+Left', click: goBack },
      { label: t.officeHome, accelerator: process.platform === 'darwin' ? 'Cmd+Shift+H' : 'Alt+Home', click: goHome },
      ...(folderThere ? [{ label: t.openFolder, click: openOfficeFolder }] : []),
      { type: 'separator' }, ...officeItems,
    ] },
    { role: 'viewMenu', submenu: [{ role: 'resetZoom' }, { role: 'zoomIn' }, { role: 'zoomOut' }, { type: 'separator' },
      { role: 'togglefullscreen' }, ...(app.isPackaged ? [] : [{ role: 'toggleDevTools' }])] },
    { role: 'windowMenu' },
  ]));
}

/**
 * dgo://open?office=<host>&path=/#/m/indox — a link that opens an office of this app at a screen;
 * dgo://usage — the window that says what the office on this computer uses (it shows, and changes nothing).
 */
function deepLink(link) {
  let u;
  try { u = new URL(link); } catch { return; }
  if (u.protocol !== 'dgo:') return;
  if (u.hostname === 'usage') { openUsage(); return; }
  if (u.hostname !== 'open') return;
  const host = (u.searchParams.get('office') || '').toLowerCase();
  const o = state.offices.find((x) => { const s = O.scopeOf(x.origin); return s.host === host || s.domain === host; });
  if (!o) return;
  // only a screen of the office's own console: a path on its origin («/#/m/indox»), never another host of the office
  // (meet.*, where the camera is granted; an app's own address) nor a whole address of the link's choosing — any web
  // page can fire a dgo:// link (DGO-2843, the review's M1)
  const at = O.consoleScreen(u.searchParams.get('path'), o.origin);
  if (!at) return;
  showWindow();
  open(o.origin, at);
}

// ── IPC: the app's own screens ───────────────────────────────────────────────────────────────────────────────────
function fromShell(e) {
  const mine = [rail, welcome, strip].some((v) => v && e.sender === v.webContents)
    || (!!usageWin && !usageWin.isDestroyed() && e.sender === usageWin.webContents);
  // …and from the top frame of one of the app's own files: never a frame inside it, never a page it was moved to
  const frame = e.senderFrame;
  return mine && !!frame && frame === e.sender.mainFrame && isShellPage(frame.url);
}
// A file of the app's own screens (src/ui/), as app://shell/ serves it (shellFile).
function isShellPage(url) {
  return typeof url === 'string' && url.startsWith(SHELL) && !!shellFile(url);
}
const shellHandle = (channel, fn) => ipcMain.handle(channel, (e, ...a) => (fromShell(e) ? fn(...a) : null));

// caption: the height of the window's buttons over the top of the app's screens (CAPTION_H), 0 where there are none —
// in full screen the system hides them, and a screen loaded then (the welcome reloads) is told so too
const captionNow = () => (CAPTION && !(win && !win.isDestroyed() && win.isFullScreen()) ? CAPTION_H : 0);
ipcMain.on('dgo:hello', (e) => { e.returnValue = fromShell(e) ? { locale: lang, version: app.getVersion(), platform: process.platform, caption: captionNow() } : {}; });
let welcomeRan = false;
ipcMain.handle('dgo:offices', (e) => {
  if (!fromShell(e)) return null;
  if (e.sender === welcome?.webContents) {
    shownKey = welcomeKey();     // what the first-run page loads itself for
    // the first screen's own script ran and reached the app: what the installers' proof waits for (desktop-app.yml) —
    // «loaded» alone is the HTML, and a script or a style that did not come would still say it (the second reader)
    if (!welcomeRan) { welcomeRan = true; note('[shell] welcome.html ran: its script asked for the offices'); }
  }
  return officesOut();
});
shellHandle('dgo:probe', (address) => probe(address));
shellHandle('dgo:connect', (origin) => connect(origin));
shellHandle('dgo:open', (origin) => open(origin));
shellHandle('dgo:add', () => addMode());
shellHandle('dgo:back', () => addMode(false));
shellHandle('dgo:local-status', async () => {
  if (!live.installing && !live.starting) { await refreshOffice(); freshChecks(); refreshWsl(); }
  return localOut();
});
shellHandle('dgo:retry', () => retry());
shellHandle('dgo:home', () => goHome());           // the line above a page with no bar of its own: back to the office
shellHandle('dgo:local-start', () => startLocal());
shellHandle('dgo:local-stop', () => stopLocal());
shellHandle('dgo:local-install', () => installLocal());
shellHandle('dgo:local-open', () => openLocal());
shellHandle('dgo:local-open-folder', () => openOfficeFolder());   // the office's own folder, in the file manager
shellHandle('dgo:local-usage', () => usageOut());
shellHandle('dgo:local-measure', () => measure());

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
// the ink of the bar under the window's buttons (platform-base/console/static/wco.js): the buttons are drawn in it
ipcMain.on('office:caption', (e, c) => {
  const origin = fromOffice(e);
  const ink = c && typeof c.symbol === 'string' && /^#[0-9a-f]{6}$/i.test(c.symbol) ? c.symbol : '';
  if (!origin || !ink) return;
  inks.set(origin, ink);
  captionInk();
});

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
app.on('will-quit', () => globalShortcut.unregisterAll());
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
  // dgo:// is the installed app's: a test run from a build folder (unpackaged) registered ITS electron.exe, and on the
  // HP every dgo:// link then went to a folder that was deleted (DGO-3149). The installed app takes it back as it starts.
  if (app.isPackaged && !app.isDefaultProtocolClient('dgo')) app.setAsDefaultProtocolClient('dgo');
  settingsFile = path.join(app.getPath('userData'), 'offices.json');
  note('[start]', `version ${app.getVersion()}`, process.platform, process.arch, `electron ${process.versions.electron}`);
  probeSession = session.fromPartition('probe', { cache: false });
  try { readShell(); } catch (e) { note('[shell]', 'the screens could not be read:', String(e && e.message || e).slice(0, 300)); }
  load();
  shownKey = welcomeKey();
  live.dgo = local.findDgo();
  live.dir = local.officeDir();
  refreshOffice();

  // the kept place while a person could reach the window there, else the middle of the main screen (place.js)
  win = new BaseWindow({ ...placed(state.bounds), minWidth: 720, minHeight: 480,
    title: t.title, icon: iconPath(512), autoHideMenuBar: true, show: false, ...captionOptions() });
  welcome = shellView('welcome.html');
  rail = shellView('rail.html');
  strip = shellView('strip.html');
  // the buttons come and go with full screen: the app's screens keep their room only while they are there (the third
  // reader: the rail kept an empty 40 px band in full screen)
  const tellCaption = () => { for (const v of [rail, welcome, strip]) if (!v.webContents.isDestroyed()) v.webContents.send('dgo:caption', captionNow()); };
  win.on('enter-full-screen', tellCaption);
  win.on('leave-full-screen', tellCaption);
  if (state.current) officeView(state.current);
  buildMenu();
  tray = new Tray(nativeImage.createFromPath(iconPath(192)).resize({ width: 16, height: 16 }));
  tray.on('click', showWindow);
  try { pressed = globalShortcut.register(PRESS, () => assist.press()); } catch (e) { note('[assist]', String(e && e.message || e).slice(0, 200)); }
  if (!pressed) note('[assist]', `${PRESS} is another app's: Azaria opens from the tray`);
  refreshTray();
  layout();
  // a window that was maximised when the app last closed opens maximised — before it shows, so it is never seen at
  // its normal size first; that normal place (reachable, place.js) stays the one to return to. The views are laid out
  // again for the maximised size here: Windows says that resize before any listener below is on (the second reader)
  // Started with the computer (the person's «start with Windows»): the tray alone, the window when asked for.
  const quiet = startedAtLogin();
  note('[window]', quiet ? 'started at sign-in: the tray only' : 'shown');
  if (!quiet) { if (state.maximized) { win.maximize(); layout(); } win.show(); }
  else if (state.maximized) win.once('show', () => { win.maximize(); layout(); });
  bringBack();
  // a kept place that was no place is replaced now, and written now — not at the window's next move, or its close
  const keptWas = JSON.stringify(state.bounds);
  keepPlace();
  if (JSON.stringify(state.bounds) !== keptWas) save();
  win.on('maximize', () => { state.maximized = true; });
  win.on('unmaximize', () => { state.maximized = false; });

  win.on('resize', layout);
  // the place to come back to: the window's normal bounds — never those of maximised, full screen or minimised, and
  // never a place it cannot be reached at (keepPlace)
  for (const ev of ['resize', 'move']) win.on(ev, keepPlace);
  win.on('restore', bringBack);
  // a screen unplugged, a resolution or a scale changed: a window left where no screen is any more comes back
  for (const ev of ['display-removed', 'display-metrics-changed']) screen.on(ev, () => setTimeout(bringBack, 300));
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
  pollLocal().then(refreshVm);
  schedulePoll();
  win.on('show', () => { pollLocal(); schedulePoll(); });
  setTimeout(() => { checkVersion().catch((e) => note('[version]', String(e && e.message))); }, 60 * 1000);
  setInterval(() => { checkVersion().catch(() => {}); }, 24 * 60 * 60 * 1000);
  const link = pendingLink || process.argv.find((a) => a.startsWith('dgo://'));
  if (link) deepLink(link);
});
