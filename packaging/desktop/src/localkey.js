// This computer's key to its own office (DGO-2793): the app on the computer the office runs on opens it without a
// password. The owner, 2026-12-03, at the sign-in page of his own computer's office: «להוסיף כניסה עם מפתח כזה מקומי
// ואז בהתקנה אנחנו שומרים את המפתח הזה ואז לא צריך את השם משתמש והסיסמא».
//
// THE SHAPE (the office's half is platform-base/forward-auth/localkey.go):
//   - the app makes a signing pair (Ed25519) and keeps the PRIVATE half sealed by the OS user's own store (Electron
//     safeStorage: DPAPI on Windows, the Keychain on macOS, the keyring on Linux), in its own data folder — never in
//     the office's folder, so a copied or backed-up office carries no key;
//   - it hands the PUBLIC half to the office by the office's own command, run on this computer
//     (`forward-auth local-key add`) — the proof of holding the machine;
//   - at the office's sign-in page the app asks the office's door — on this computer's loopback and nowhere else —
//     for a nonce, signs it, and gets the office's ordinary session as a cookie for its own cookie store. The key
//     never travels, and nothing is put in an address.
//
// WHERE THE DOOR IS is asked of the office's own command every time (`forward-auth local-key door`), never kept:
// the port is the engine's to pick and may differ after every start, and a kept address could be one another
// program has taken since — it would be handed a signature it could carry to the real door (the second reader).
//
// A KEY THE DOOR REFUSES — asked twice, each with a nonce of its own, since the door forgets its nonces when it
// restarts — is forgotten, and one new key is enrolled under the same name, which replaces the old one at the
// office: once per run of the app, never in a loop. An office that refuses even the key it has just enrolled (an
// account with a second step, an address that is not the one it signs for) is left alone for a day.
//
// Pure of Electron: the store's seal, the cookie store and the office's command are handed in, so
// test/localkey.test.mjs runs it whole. main.js is the only caller.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');

const FILE = 'local-key.json';
const PURPOSE = 'dgo-local-key v1';
const ID = /^[0-9a-f]{16}$/;
// the door is this computer's loopback, by number, at a port: anything else the office's command printed is not it
const DOOR = /^http:\/\/127\.0\.0\.1:([1-9]\d{1,4})$/;
const NONCE = /^[A-Za-z0-9_-]{43}$/;      // 256 bits as the door says them: the app signs nothing else
const SESSION_COOKIE = 'dgo_session';     // the office's session cookie (forward-auth session.go): the app stores no other
const BAR_MS = 24 * 3600 * 1000;
const TRY_EVERY_MS = 60 * 1000;

/**
 * A new pair: the public half as its 32 bytes, the private half as PKCS#8. One whose public half would begin with
 * «-» on a command line (one in 64, in the URL alphabet) is made again: there it would read as an option.
 */
function newPair() {
  for (;;) {
    const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
    const pub = Buffer.from(publicKey.export({ format: 'jwk' }).x, 'base64url');
    if (!pub.toString('base64url').startsWith('-')) return { pub, pkcs8: privateKey.export({ format: 'der', type: 'pkcs8' }) };
  }
}

/** A key's id as the office writes it: the first 16 hex of the public half's SHA-256. */
const idOf = (pub) => crypto.createHash('sha256').update(pub).digest('hex').slice(0, 16);

/** What a key signs: the purpose, the sign-in address it is for (an origin), its own id, and the door's nonce. */
const message = (signIn, id, nonce) => Buffer.from(`${PURPOSE}\n${signIn}\n${id}\n${nonce}`, 'utf8');

function sign(pkcs8, signIn, id, nonce) {
  const key = crypto.createPrivateKey({ key: pkcs8, format: 'der', type: 'pkcs8' });
  return crypto.sign(null, message(signIn, id, nonce), key).toString('base64');
}

// ── the kept key: one per office address, in the app's own data folder ─────────────────────────────────────────────
function readAll(file) {
  try {
    const d = JSON.parse(fs.readFileSync(file, 'utf8'));
    return d && typeof d === 'object' && !Array.isArray(d) ? d : {};
  } catch { return {}; }
}
function writeAll(file, all) {
  const tmp = `${file}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, `${JSON.stringify(all, null, 2)}\n`, { mode: 0o600 });
  fs.renameSync(tmp, file);
}
/** The key kept for an office: {id, pkcs8} — or null when there is none, or the OS store no longer opens it. */
function kept(file, origin, unseal) {
  const rec = readAll(file)[origin];
  if (!rec || !ID.test(rec.id) || typeof rec.sealed !== 'string') return null;
  try {
    const pkcs8 = Buffer.from(unseal(Buffer.from(rec.sealed, 'base64')), 'base64');
    crypto.createPrivateKey({ key: pkcs8, format: 'der', type: 'pkcs8' });      // a key, or it throws
    return { id: rec.id, pkcs8 };
  } catch { return null; }
}
function keep(file, origin, { id, pkcs8 }, seal) {
  const all = readAll(file);
  all[origin] = { id, sealed: Buffer.from(seal(pkcs8.toString('base64'))).toString('base64'), at: new Date().toISOString() };
  writeAll(file, all);
}
function forget(file, origin) {
  const all = readAll(file);
  if (!(origin in all)) return;
  delete all[origin];
  writeAll(file, all);
}
/** The office refused the key it had just enrolled: no key is kept, and none is enrolled again for a day. */
function bar(file, origin, now) {
  const all = readAll(file);
  all[origin] = { barred: new Date(now).toISOString() };
  writeAll(file, all);
}
function barred(file, origin, now) {
  const rec = readAll(file)[origin];
  const at = rec && typeof rec.barred === 'string' ? Date.parse(rec.barred) : NaN;
  return Number.isFinite(at) && now - at < BAR_MS && now >= at;
}

// ── the office's command, and its door ─────────────────────────────────────────────────────────────────────────────
/**
 * A name for the key in the office's list: one word a command line carries as it is. One name is one app of one
 * person on one computer — the office replaces a key by a new one of the same name, so two people's apps on one
 * computer (each with a store of their own) must not share a name (the second reader).
 */
function keyName(host, user) {
  // A name with no letter a command line carries (a Hebrew account, say) is told apart by eight hex of its hash —
  // reduced to nothing, two such people on one computer would share a name and replace each other's key. At most
  // 57 letters in all: the office keeps 60 of a name.
  const word = (s, n) => {
    const raw = String(s || '');
    const plain = raw.replace(/[^A-Za-z0-9.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, n);
    return plain || (raw ? crypto.createHash('sha256').update(raw).digest('hex').slice(0, 8) : '');
  };
  const who = word(user, 16);
  return `app${who ? `-${who}` : ''}@${word(host, 36) || 'this-computer'}`;
}

/**
 * Where the office's door is now, by the office's own word: «http://127.0.0.1:<port>», or null — the office is
 * stopped, declared no door, or is older than the door. `verb(where, words, opts)` runs one command of the office
 * and resolves {code, lines} (local.js verb).
 */
async function doorOf(where, { verb, timeoutMs = 60000 }) {
  const r = await verb(where, ['forward-auth', 'local-key', 'door'], { timeoutMs });
  if (!r || r.code !== 0) return null;
  const at = r.lines.map((l) => String(l).trim()).filter((l) => DOOR.test(l)).pop();
  return at || null;
}

/**
 * Enrol a new pair with the office here: resolves {id, user, pkcs8}, or {error} — 'no-office' (nothing to run),
 * 'late', 'refused' (the office said no: several admins, a second step, no door), 'unreadable'.
 */
async function enrol(where, { verb, name, pair = newPair() }) {
  const r = await verb(where, ['forward-auth', 'local-key', 'add', pair.pub.toString('base64url'), '--name', name]);
  if (!r || r.code === undefined) return { error: 'no-office' };
  if (r.code === null) return { error: 'late' };
  const key = /\bkey ([0-9a-f]{16}) for (\S+)/.exec(r.lines.join('\n'));
  if (r.code !== 0 || !key) return { error: 'refused' };
  if (key[1] !== idOf(pair.pub)) return { error: 'unreadable' };
  return { id: key[1], user: key[2], pkcs8: pair.pkcs8 };
}

/**
 * One question to the door: POST JSON, as a program and not a page (no Origin, no Referer — the door refuses both).
 * Resolves {status, json}; json null when the answer is not JSON. Rejects when the door is not there, hangs up, says
 * more than an answer is long, or has not finished by `timeoutMs` — it always settles.
 */
function ask(door, pathname, body, { request = http.request, timeoutMs = 8000 } = {}) {
  return new Promise((resolve, reject) => {
    let done = false;
    let deadline = null;
    const settle = (fn, value) => { if (done) return; done = true; clearTimeout(deadline); fn(value); };
    const data = Buffer.from(JSON.stringify(body));
    const u = new URL(pathname, door);
    const req = request({ hostname: u.hostname, port: u.port, path: u.pathname, method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Content-Length': data.length, Host: u.host } }, (res) => {
      const parts = [];
      let size = 0;
      res.on('data', (c) => {
        size += c.length;
        if (size > 16384) { req.destroy(); settle(reject, new Error('the door said more than an answer')); return; }
        parts.push(c);
      });
      res.on('end', () => {
        let json = null;
        try { json = JSON.parse(Buffer.concat(parts).toString('utf8')); } catch { /* not JSON */ }
        settle(resolve, { status: res.statusCode, json });
      });
      res.on('error', (e) => settle(reject, e));
      res.on('close', () => settle(reject, new Error('the door hung up')));   // after «end» this changes nothing
    });
    deadline = setTimeout(() => { req.destroy(); settle(reject, new Error('the door did not answer in time')); }, timeoutMs);
    req.on('error', (e) => settle(reject, e));
    req.end(data);
  });
}

/**
 * The cookie an answer carries, as the app's cookie store takes it — or null when it is not the office's session
 * cookie for THIS sign-in address: its name is the office's own, its address is the sign-in page's, and its domain
 * (when it names one) holds that page's host. A door is believed about nothing else.
 */
function cookieOf(answer, signIn) {
  const c = answer && answer.cookie;
  if (!c || c.name !== SESSION_COOKIE || typeof c.value !== 'string' || !c.value || c.value.length > 4096) return null;
  let at;
  try { at = new URL(c.url); } catch { return null; }
  if (at.origin !== signIn) return null;
  const domain = typeof c.domain === 'string' ? c.domain.replace(/^\./, '').toLowerCase() : '';
  if (domain && at.hostname !== domain && !at.hostname.endsWith(`.${domain}`)) return null;
  const expires = Number(c.expires);
  if (!Number.isFinite(expires) || expires * 1000 <= Date.now()) return null;
  const out = { url: signIn, name: c.name, value: c.value, path: '/', httpOnly: true, secure: at.protocol === 'https:',
    sameSite: 'lax', expirationDate: expires };
  if (domain) out.domain = c.domain;
  return out;
}

/**
 * Prove a key at the door: resolves {cookie, user} — the office's session for the sign-in address — or {error}:
 * 'refused' (the door said no to this answer), 'no-door' (nothing answers there), 'unreadable' (anything else: a
 * hello that is not a nonce is never signed).
 */
async function prove(key, door, signIn, { asking = ask } = {}) {
  let hello, answer;
  try {
    hello = await asking(door, '/local/hello', { id: key.id });
    if (hello.status !== 200 || !hello.json || !NONCE.test(String(hello.json.nonce))) return { error: 'unreadable' };
    answer = await asking(door, '/local/enter', { id: key.id, nonce: hello.json.nonce, sig: sign(key.pkcs8, signIn, key.id, hello.json.nonce) });
  } catch { return { error: 'no-door' }; }
  if (answer.status === 403) return { error: 'refused' };
  if (answer.status !== 200) return { error: 'unreadable' };
  const cookie = cookieOf(answer.json, signIn);
  return cookie ? { cookie, user: String(answer.json.user || '') } : { error: 'unreadable' };
}

/**
 * Open the office at `signIn` (the origin of the sign-in page the view stands at) with this computer's key: the kept
 * one, or — with none, or after the door refused it twice — one new key enrolled by the office's own command.
 * Resolves {ok: true, user, enrolled} once the session cookie is in the store, or {ok: false, why}: 'no-office',
 * 'no-door', 'refused', 'late', 'unreadable', 'not-set' (the cookie store did not take it). `state.enrolled` is the
 * caller's memory of this run: a second enrolment is never made in it.
 *   file: the app's key file · origin: the office's address (the file's key) · where: how its command is run, or null
 *   seal/unseal: the OS user's store · verb: one command of the office · setCookie: the office's cookie store
 */
async function open({ file, origin, signIn, where, name, seal, unseal, verb, setCookie, asking = ask, state = {}, now = Date.now }) {
  if (!where) return { ok: false, why: 'no-office' };          // the door's address is the office's to say
  let key = kept(file, origin, unseal);
  if (!key && barred(file, origin, now())) return { ok: false, why: 'refused' };
  const door = await doorOf(where, { verb });
  if (!door) return { ok: false, why: 'no-door' };
  let enrolled = false;
  for (let round = 0; round < 2; round += 1) {
    if (!key) {
      if (state.enrolled) return { ok: false, why: 'refused' };
      state.enrolled = true;
      const made = await enrol(where, { verb, name });
      if (made.error) return { ok: false, why: made.error };
      key = made;
      keep(file, origin, key, seal);
      enrolled = true;
    }
    let r = await prove(key, door, signIn, { asking });
    // once more with a nonce of its own before a good key is given up: the door forgets its nonces when it restarts
    if (r.error === 'refused') r = await prove(key, door, signIn, { asking });
    if (r.cookie) {
      try { await setCookie(r.cookie); } catch { return { ok: false, why: 'not-set' }; }
      return { ok: true, user: r.user, enrolled };
    }
    if (r.error !== 'refused') return { ok: false, why: r.error };
    if (enrolled) {                                    // the office refuses even the key it has just enrolled
      bar(file, origin, now());
      return { ok: false, why: 'refused' };
    }
    forget(file, origin);                              // the office no longer knows this key
    key = null;
  }
  return { ok: false, why: 'refused' };
}

/**
 * Whether the app tries its key now: not while a try runs, not within a minute of the last one (a page that is the
 * form again after a try is the person's), and not after the person signed out in this run of the app — a sign-out
 * that the app undid a minute later would be no sign-out (the second reader). `t` = {running, at, left}.
 */
const mayTry = (t, now) => !t.running && !t.left && now - t.at >= TRY_EVERY_MS;

/**
 * After a try that did not enter: in how many milliseconds the app tries again BY ITSELF, or 0 for never. Again only
 * when what failed was the WAY to the door — the office busy or still starting, its command refused or late
 * ('no-door', 'late', 'no-office', 'unreadable'): at the app's start the office is often not up yet, and on a loaded
 * computer its command fails once and answers three seconds later (measured on the HP, 2026-12-03: the first proof
 * in a real window stood at the form for good after one such failure). Never after the office REFUSED the key
 * ('refused') or the person took the form ('not-set'), and at most RETRIES times in a row — ten minutes.
 */
const RETRIES = 10;
const AGAIN = new Set(['no-door', 'late', 'no-office', 'unreadable']);
const retryIn = (why, tries) => (AGAIN.has(why) && tries < RETRIES ? TRY_EVERY_MS : 0);

/**
 * What the app says of its tries on the line above the form (DGO-2842: the form stood there and said nothing, and a
 * person could not tell whether to type or to wait): 'trying' while the first try runs, 'again' from the second on
 * and between tries — which of how many — and null once the app has stopped trying, or the person signed out.
 */
const said = (t) => (t.left || !(t.running || t.waiting) ? null : { state: t.tries ? 'again' : 'trying', n: t.tries, of: RETRIES });

/** Whether an address is the office's sign-out — its page, or the press on it (the caller knows it is the sign-in host). */
function isSignOut(url) {
  try { return new URL(url).pathname.replace(/\/+$/, '') === '/logout'; } catch { return false; }
}

/**
 * Whether the view still stands at the form the try began at, untouched: the same address, no navigation begun
 * since (the person's own form post is on its way while the last address still reads the same), no sign-out, and
 * nothing typed. Only then is a session put in the cookie store or the form loaded again — a person who began to
 * sign in as somebody is never handed another account's session (the second reader).
 */
const sameForm = ({ destroyed, url, at, left, moved, typed }) => !destroyed && url === at && !left && !moved && typed === false;

/**
 * A store that seals with the OS user's own secret. On Linux with no keyring Electron seals with a fixed word and
 * still says «available» (the `basic_text` backend): that is no seal, and the app keeps no key there.
 */
const storeOK = ({ available, platform, backend }) => !!available && !(platform === 'linux' && (!backend || backend === 'basic_text' || backend === 'unknown'));

module.exports = { FILE, newPair, idOf, message, sign, kept, keep, forget, bar, barred, keyName, doorOf, enrol, ask, cookieOf,
  prove, open, mayTry, retryIn, RETRIES, said, isSignOut, sameForm, storeOK };
