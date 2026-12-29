// What an office is to the desktop app, as pure functions: the address a person types, the origins that belong to
// the office, what a page of it may be granted, and where a link may go. main.js is the only caller; tests in
// test/offices.test.mjs. Nothing here touches Electron, the disk or the network.
'use strict';

// The plain-http offices: a computer's own (*.localhost, loopback) and an office's LAN door, which serves the console
// at http://console.<address>.sslip.io:<port> (apps/lan-console) — a private address, by number or spelled as a name.
const PRIVATE_V4 = /^(10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|127\.\d+\.\d+\.\d+)$/;

function isLocalHost(host) {
  return host === 'localhost' || host.endsWith('.localhost') || host === '[::1]' || /^127\.\d+\.\d+\.\d+$/.test(host);
}

function isPrivateHost(host) {
  if (isLocalHost(host) || PRIVATE_V4.test(host)) return true;
  // 192-168-16-100.sslip.io, console.192-168-16-100.sslip.io: the address IS the name
  const m = host.match(/(?:^|\.)(\d+)-(\d+)-(\d+)-(\d+)\.(?:sslip|nip)\.io$/);
  return !!m && PRIVATE_V4.test(m.slice(1, 5).join('.'));
}

const isIp = (host) => /^\d+\.\d+\.\d+\.\d+$/.test(host) || host.startsWith('[');

/**
 * An address as a person types it → the origins to try, best first. «staging.example.co.il» may be the office's
 * website, so its console (console.staging.example.co.il) is tried first; «localhost» is this computer's office.
 * Throws Error('empty' | 'not-an-address' | 'https-only' | 'credentials').
 */
function candidates(input) {
  let s = String(input || '').trim();
  if (!s) throw new Error('empty');
  if (/^localhost\.?(:\d+)?\/?$/i.test(s)) s = s.replace(/^localhost\.?/i, 'console.localhost');
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) {
    const host = s.split(/[/:]/)[0].toLowerCase().replace(/\.$/, '');
    s = (isPrivateHost(host) ? 'http://' : 'https://') + s;
  }
  let u;
  try { u = new URL(s); } catch { throw new Error('not-an-address'); }
  if (u.username || u.password) throw new Error('credentials');
  const host = u.hostname.toLowerCase().replace(/\.$/, '');     // «console.x.co.il.» is console.x.co.il
  if (!host || (!host.includes('.') && host !== 'localhost')) throw new Error('not-an-address');
  if (u.protocol !== 'https:' && !(u.protocol === 'http:' && isPrivateHost(host))) throw new Error('https-only');
  const port = u.port ? `:${u.port}` : '';
  const typed = `${u.protocol}//${host}${port}`;
  if (host.startsWith('console.') || isIp(host)) return [typed];
  return [`${u.protocol}//console.${host}${port}`, typed];
}

/** Whether an origin is one an address can name (what the app keeps and opens: a probe's answer, a saved office). */
function isOfficeOrigin(origin) {
  try { return candidates(origin).includes(origin); } catch { return false; }
}

/** The office an origin is the console of: the domain its apps live under (console.<domain>, meet.<domain> …). */
function scopeOf(origin) {
  const u = new URL(origin);
  const host = u.hostname.toLowerCase();
  const domain = host.startsWith('console.') ? host.slice('console.'.length) : host;
  return { origin: u.origin, protocol: u.protocol, host, domain, ip: isIp(domain), port: u.port };
}

/**
 * Whether a URL is the office's own: its console, or any app under its domain, on the office's own scheme and its
 * own port. Another port is another program — on this computer any program may listen at http://x.localhost:3000,
 * and it must not keep the office's view, its permissions or its sign-in (DGO-2843, the review's M2).
 */
function inScope(url, scope) {
  let u;
  try { u = new URL(url); } catch { return false; }
  if (u.protocol !== scope.protocol) return false;
  if (u.port !== (scope.port !== undefined ? scope.port : new URL(scope.origin).port)) return false;
  const host = u.hostname.toLowerCase();
  if (scope.ip) return u.origin === scope.origin;
  return host === scope.domain || host.endsWith(`.${scope.domain}`);
}

/**
 * What a page may be granted (Electron's permission names). Camera, microphone and screen sharing: only the
 * office's meetings (meet.<domain>), which are Jitsi. Notifications, the clipboard — writing it and reading it — and
 * full screen: any page of the office. Everything else — location, MIDI, USB, HID, serial, window management … —
 * nobody.
 *
 * Reading the clipboard is a paste into an app the office streams (DGO-3149, the owner: «לא הצלחתי להדביק מהלוח בתוך
 * הקלוד דסקטופ בתוך הלשכה … וגם הדבקת תמונות»): a desktop app that runs in the office (Claude Desktop, the office's
 * browser) is drawn by Selkies, whose Ctrl+V reads the person's clipboard (navigator.clipboard.read — text and
 * images) and hands it to the app; denied, the paste arrives empty. Granted, a page reads the clipboard with no press
 * of the person's — a copied password, a code — so it is granted on the console's own address alone, and only while
 * the window's page (`topUrl`) is the console itself: there the console decides which app's frame may ask at all — an
 * app that declares `clipboard: "read"` (its frame's `allow`, app.js frameAllow) — and a page under /a/ shown on its
 * own (a published site, a linked office's app, a window of its own) is never let read. Not every host under the
 * domain either, which for a company's office is its public site too (the second reader).
 */
// The page of Azaria's bar: the office's console at `?assist=1` — not its sign-in, not another page.
function isBar(url, origin) {
  try { const u = new URL(url); return u.origin === origin && u.pathname === '/' && u.searchParams.has('assist'); } catch { return false; }
}

function mayGrant(permission, requestingUrl, scope, topUrl) {
  if (!inScope(requestingUrl, scope)) return false;
  const host = new URL(requestingUrl).hostname.toLowerCase();
  // the microphone and the camera: a meeting's, and the bar's that the shortcut opened (assist.js) — the console's own
  // page at `?assist=1` asking for itself, never an app's page inside it, and never the console's other screens
  if (permission === 'media' && new URL(requestingUrl).origin === scope.origin && isBar(topUrl, scope.origin)) return true;
  if (permission === 'media' || permission === 'display-capture') return host.startsWith('meet.');
  if (permission === 'clipboard-read') {
    return new URL(requestingUrl).origin === scope.origin && !!topUrl && isConsoleOwn(topUrl, scope.origin);
  }
  return ['notifications', 'clipboard-sanitized-write', 'fullscreen', 'pointerLock'].includes(permission);
}

/**
 * Whether a page is the console's own — any address of its origin (its screens /#/m/…, its /api/signout, its sign-in)
 * but an app's page under /a/<alias>/. An app's page (there, or on the app's own host) is not: a frame inside the
 * console that sends the whole window there would replace the console with it (DGO-3149).
 */
function isConsoleOwn(url, origin) {
  try {
    const u = new URL(url);
    return u.origin === new URL(origin).origin && !/^\/a\//.test(u.pathname);
  } catch { return false; }
}

/**
 * The screen a dgo:// link may open: a path of the console's own origin («/», «/#/m/indox»), as a whole address — or
 * null for anything else: a whole address, another host (meet.*, n8n.*), «//host», a backslash a URL parser turns
 * into a slash, a control character.
 */
function consoleScreen(p, origin) {
  const path = p == null || p === '' ? '/' : String(p);
  if (!/^\/(?![/\\])/.test(path) || /[\\\u0000-\u001f]/.test(path) || path.length > 2000) return null;
  let at;
  try { at = new URL(path, origin); } catch { return null; }
  return at.origin === new URL(origin).origin ? at.href : null;
}

/**
 * Whether what is typed into an office travels in clear: plain http to anything but this computer's own loopback —
 * a LAN office (DGO-2843, the review's M3). The line above its sign-in says so.
 */
function insecureOrigin(origin) {
  try {
    const u = new URL(origin);
    return u.protocol === 'http:' && !isLocalHost(u.hostname.toLowerCase());
  } catch { return false; }
}

/** Where a link that leaves the office may go: the system's browser or mail, never a file or a program. */
function mayOpenOutside(url) {
  try { return ['https:', 'http:', 'mailto:', 'tel:'].includes(new URL(url).protocol); } catch { return false; }
}

/** How the rail and the tray name an office: «this computer», or the first word of its domain (staging, exampleu …). */
function labelOf(origin) {
  const { domain } = scopeOf(origin);
  if (isLocalHost(domain)) return { local: true, label: 'localhost' };
  return { local: false, label: isIp(domain) ? domain : domain.split('.')[0] };
}

/**
 * Where an office is, as a person reads it: its own domain — the console's name without «console.» — with its port
 * when it has one (acme.digital-office.co.il, localhost:8081). «This computer» is not said here: only main.js knows
 * which origin that is.
 */
function whereOf(origin) {
  const u = new URL(origin);
  return scopeOf(origin).domain + (u.port ? `:${u.port}` : '');
}

/**
 * Whether a page is the office's sign-in: one of the sign-in service's own pages (platform-base/forward-auth: /login,
 * /code, /second, /setup, /invite, /logout, /door, /enter, /access/request) on a host of the office that is not its
 * console, at the office's own port (another port is another office). The page names no office, so there the app
 * does (main.js, the strip above it — DGO-2791).
 */
const SIGN_IN_PATH = /^\/(login|code|second|setup|invite|logout|door|enter|access\/request)\/?$/;
function isSignIn(url, scope) {
  if (!inScope(url, scope)) return false;
  const u = new URL(url);
  return u.hostname.toLowerCase() !== scope.host && u.port === new URL(scope.origin).port && SIGN_IN_PATH.test(u.pathname);
}

/**
 * One session (cookies, storage) per office, so being signed in to two offices never mixes them. Two origins never
 * share a name: a hyphen is doubled before every other mark becomes one (console.a-b.co.il ≠ console.a.b.co.il).
 */
const partitionFor = (origin) =>
  `persist:office-${origin.toLowerCase().replace(/-/g, '--').replace(/[^a-z0-9-]+/g, '-')}`;

/** What the app asks an address to learn whether it is an office: the console's own record of its office. */
const PROBE_PATH = '/api/office';

/**
 * A probe's answers → what the address is. `answer`: the response to <origin>/api/office asked with no cookies and no
 * redirect followed ({status, location, json}). The console answers its office's record, `{office, installed}` (an
 * office with no sign-in in front), or — what every office does — the edge answers with its sign-in: a redirect to a
 * /login that carries `rd`, back to this console.
 */
function readProbe(origin, answer) {
  const rec = answer.json;
  if (answer.status === 200 && rec && rec.office && typeof rec.office === 'object' && 'installed' in rec) {
    return { kind: 'office', origin, name: String(rec.office.name || labelOf(origin).label) };
  }
  if (answer.status >= 300 && answer.status < 400 && answer.location) {
    let to;
    try { to = new URL(answer.location, origin); } catch { return { kind: 'not-office', origin }; }
    // `rd` must come back to THIS origin, compared whole: as a prefix, http://console.localhost also took
    // http://console.localhost:8080/… and console.localhost.example.com for its own (DGO-2520's second reader)
    let back = null;
    try { back = new URL(to.searchParams.get('rd') || '').origin; } catch { /* no rd, or not an address */ }
    if (/\/login\/?$/.test(to.pathname) && back === new URL(origin).origin) return { kind: 'signin', origin };
  }
  return { kind: 'not-office', origin };
}

module.exports = {
  candidates, isOfficeOrigin, scopeOf, inScope, mayGrant, mayOpenOutside, labelOf, partitionFor, PROBE_PATH, readProbe,
  isPrivateHost, whereOf, isSignIn, consoleScreen, insecureOrigin, isConsoleOwn, isBar,
};
