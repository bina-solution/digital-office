// node --test packaging/desktop/test/localkey.test.mjs — this computer's key to its own office (DGO-2793,
// src/localkey.js): the pair and what it signs, the kept key, the office's commands that enrol it and say where the
// door is, the door's two questions, the cookie that is believed, and the whole way in — against a door that checks
// a signature exactly as the office's does (platform-base/forward-auth/localkey.go: the same message, the same id).
import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const K = require('../src/localkey.js');
const local = require('../src/local.js');

const SIGN_IN = 'http://auth.localhost';
const ORIGIN = 'http://console.localhost';
const seal = (text) => Buffer.from(`sealed:${text}`);
const unseal = (buf) => { const s = buf.toString(); if (!s.startsWith('sealed:')) throw new Error('not mine'); return s.slice(7); };
const tmpFile = () => path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'dgo-key-')), K.FILE);
const publicOf = (pub) => crypto.createPublicKey({ key: { kty: 'OKP', crv: 'Ed25519', x: pub.toString('base64url') }, format: 'jwk' });

test('a pair: 32 public bytes, an id that is the first 16 hex of their SHA-256, a signature over the four lines', () => {
  const pair = K.newPair();
  assert.equal(pair.pub.length, 32);
  const id = K.idOf(pair.pub);
  assert.match(id, /^[0-9a-f]{16}$/);
  assert.equal(id, crypto.createHash('sha256').update(pair.pub).digest('hex').slice(0, 16));
  // the message is the office's own, byte for byte (localkey.go localKeyMessage)
  assert.equal(K.message(SIGN_IN, id, 'N').toString(), `dgo-local-key v1\n${SIGN_IN}\n${id}\nN`);
  const sig = Buffer.from(K.sign(pair.pkcs8, SIGN_IN, id, 'N'), 'base64');
  assert.equal(sig.length, 64);
  assert.equal(crypto.verify(null, K.message(SIGN_IN, id, 'N'), publicOf(pair.pub), sig), true);
  assert.equal(crypto.verify(null, K.message('http://auth.other.example', id, 'N'), publicOf(pair.pub), sig), false);
  assert.notDeepEqual(K.newPair().pub, pair.pub);
  // on a command line the public half is one plain word that is never read as an option (one in 64 would begin with «-»)
  for (let i = 0; i < 400; i += 1) assert.match(K.newPair().pub.toString('base64url'), /^[A-Za-z0-9_][A-Za-z0-9_-]{42}$/);
});

test('the kept key: sealed by the store, one per office, forgotten alone, and null when it cannot be opened', () => {
  const file = tmpFile();
  assert.equal(K.kept(file, ORIGIN, unseal), null);                       // no file yet
  const a = K.newPair(), b = K.newPair();
  K.keep(file, ORIGIN, { id: K.idOf(a.pub), pkcs8: a.pkcs8 }, seal);
  K.keep(file, 'http://console.localhost:8080', { id: K.idOf(b.pub), pkcs8: b.pkcs8 }, seal);
  const got = K.kept(file, ORIGIN, unseal);
  assert.equal(got.id, K.idOf(a.pub));
  assert.deepEqual(got.pkcs8, a.pkcs8);
  const text = fs.readFileSync(file, 'utf8');
  assert.equal(text.includes(a.pkcs8.toString('base64')), false, 'the private half is in the file unsealed');
  assert.equal(/127\.0\.0\.1|door/.test(text), false, 'a door address is kept: it is asked of the office every time');
  if (process.platform !== 'win32') assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(K.kept(file, ORIGIN, () => { throw new Error('another user'); }), null);   // the store does not open it
  K.forget(file, ORIGIN);
  assert.equal(K.kept(file, ORIGIN, unseal), null);
  assert.equal(K.kept(file, 'http://console.localhost:8080', unseal).id, K.idOf(b.pub));  // the other office's stays
  K.forget(file, 'http://nobody.localhost');                                              // forgetting nothing is nothing
  for (const broken of ['{', '[]', JSON.stringify({ [ORIGIN]: { id: 'x', sealed: 'AA==' } }),
    JSON.stringify({ [ORIGIN]: { id: K.idOf(a.pub) } }),
    JSON.stringify({ [ORIGIN]: { id: K.idOf(a.pub), sealed: seal('not a key').toString('base64') } })]) {
    fs.writeFileSync(file, broken);
    assert.equal(K.kept(file, ORIGIN, unseal), null, broken);
  }
  // a bar holds for a day, for its own office, and a kept key ends it
  const t0 = Date.parse('2026-12-03T20:00:00Z');
  K.bar(file, ORIGIN, t0);
  assert.equal(K.kept(file, ORIGIN, unseal), null);
  assert.equal(K.barred(file, ORIGIN, t0 + 1000), true);
  assert.equal(K.barred(file, ORIGIN, t0 + 23 * 3600e3), true);
  assert.equal(K.barred(file, ORIGIN, t0 + 25 * 3600e3), false);
  assert.equal(K.barred(file, ORIGIN, t0 - 3600e3), false);               // a bar dated ahead of this clock holds nothing
  assert.equal(K.barred(file, 'http://console.localhost:8080', t0 + 1000), false);
  K.keep(file, ORIGIN, { id: K.idOf(a.pub), pkcs8: a.pkcs8 }, seal);
  assert.equal(K.barred(file, ORIGIN, t0 + 1000), false);
});

test("the office's two commands: plain words, the key's id back, and a door only on this computer's loopback", async () => {
  const pair = K.newPair();
  const id = K.idOf(pair.pub);
  const calls = [];
  const answering = (lines, code = 0) => async (where, words, opts) => { calls.push([where, words, opts]); return { code, lines }; };
  const ok = [`[forward-auth] key ${id} for owner`, '[forward-auth] door http://127.0.0.1:49153'];
  const where = { entry: 'C:\\Office\\dgo.cmd' };

  const got = await K.enrol(where, { verb: answering(ok), name: K.keyName('DANA-PC'), pair });
  assert.deepEqual({ id: got.id, user: got.user }, { id, user: 'owner' });
  assert.deepEqual(got.pkcs8, pair.pkcs8);
  const [w, words] = calls.pop();
  assert.equal(w, where);
  assert.deepEqual(words, ['forward-auth', 'local-key', 'add', pair.pub.toString('base64url'), '--name', 'app@DANA-PC']);
  assert.equal(words[3].length, 43);                                     // no padding: a batch file splits at `=`
  // …and every word is one local.verb runs on Windows as it is
  const ran = [];
  await local.verb(where, words, { platform: 'win32', env: { ComSpec: 'cmd.exe', USERPROFILE: 'C:\\Users\\dana' },
    run: async (cmd, args) => { ran.push([cmd, args]); return 0; } });
  assert.deepEqual(ran, [['cmd.exe', ['/d', '/s', '/c', `""C:\\Office\\dgo.cmd" ${words.join(' ')}"`]]]);

  // a name is one app of one person on one computer, and one plain word whatever the computer and the person are called
  assert.equal(K.keyName('my pc & "more"'), 'app@my-pc-more');
  assert.equal(K.keyName(''), 'app@this-computer');
  assert.equal(K.keyName('DANA-PC', 'dana'), 'app-dana@DANA-PC');
  assert.equal(K.keyName('DANA-PC', 'Dana Levi'), 'app-Dana-Levi@DANA-PC');
  assert.notEqual(K.keyName('DANA-PC', 'dana'), K.keyName('DANA-PC', 'noa'));
  for (const [host, user] of [['מחשב של דנה', 'דנה'], ['a'.repeat(200), 'b'.repeat(200)], ['%PATH%', '"x" & y'], ['--', '--']]) {
    assert.match(K.keyName(host, user), /^app(-[A-Za-z0-9.-]{1,16})?@[A-Za-z0-9.-]{1,36}$/, `${host} / ${user}`);
    assert.ok(K.keyName(host, user).length <= 57, 'longer than the office keeps of a name');
  }
  // names no command line carries are still told apart: two people with Hebrew account names do not share a key name
  assert.notEqual(K.keyName('pc', 'דנה'), K.keyName('pc', 'נועה'));
  assert.notEqual(K.keyName('המחשב בסלון', 'dana'), K.keyName('המחשב במטבח', 'dana'));
  assert.equal(K.keyName('pc', 'דנה'), K.keyName('pc', 'דנה'));
  assert.deepEqual(await K.enrol(where, { verb: answering(['[forward-auth] no key was enrolled: this office has 2 admins'], 1), name: 'x', pair }), { error: 'refused' });
  assert.deepEqual(await K.enrol(where, { verb: answering(ok, null), name: 'x', pair }), { error: 'late' });
  assert.deepEqual(await K.enrol(null, { verb: async () => ({ code: undefined, lines: [] }), name: 'x', pair }), { error: 'no-office' });
  assert.deepEqual(await K.enrol(where, { verb: answering(['nothing of the kind']), name: 'x', pair }), { error: 'refused' });
  const other = K.idOf(K.newPair().pub);
  assert.deepEqual(await K.enrol(where, { verb: answering([`key ${other} for owner`]), name: 'x', pair }), { error: 'unreadable' });

  // where the door is: the office's own word, a loopback address at a port — or no door at all
  assert.equal(await K.doorOf(where, { verb: answering(['WARN[0000] a compose warning', 'http://127.0.0.1:49153']) }), 'http://127.0.0.1:49153');
  const [, doorWords, doorOpts] = calls.pop();
  assert.deepEqual(doorWords, ['forward-auth', 'local-key', 'door']);
  assert.equal(doorOpts.timeoutMs, 60000);                               // a sign-in never waits minutes on a sleeping office
  for (const said of ['http://192.168.1.5:9079', 'http://127.0.0.1.evil.example:9079', 'https://127.0.0.1:9079',
    'http://localhost:9079', 'http://127.0.0.1:9079/x', 'http://127.0.0.1', 'door http://127.0.0.1:9079', '']) {
    assert.equal(await K.doorOf(where, { verb: answering([said]) }), null, said);
  }
  assert.equal(await K.doorOf(where, { verb: answering(['http://127.0.0.1:49153'], 1) }), null);       // the command failed: its words are not believed
  assert.equal(await K.doorOf(where, { verb: answering(['http://127.0.0.1:49153'], null) }), null);    // it ran out of time
  assert.equal(await K.doorOf(null, { verb: async () => ({ code: undefined, lines: [] }) }), null);
});

// A door as the office's: hello hands a nonce to an id, enter takes it once and checks the signature over the
// office's message with the enrolled public half. It notes what each request carried; `forgetful` > 0 makes it lose
// its nonces that many times (a restart between a hello and its answer).
function fakeDoor({ signIn = SIGN_IN } = {}) {
  const enrolled = new Map();           // id → {pub, user}
  const nonces = new Map();
  const seen = [];
  const self = { forgetful: 0 };
  const server = http.createServer((req, res) => {
    const parts = [];
    req.on('data', (c) => parts.push(c));
    req.on('end', () => {
      const body = JSON.parse(Buffer.concat(parts).toString() || '{}');
      seen.push({ url: req.url, method: req.method, headers: req.headers, body });
      const say = (status, json) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(json)); };
      if (req.headers.origin || req.headers.referer || !String(req.headers['content-type']).startsWith('application/json')) return say(403, { error: 'refused' });
      if (req.url === '/local/hello') {
        const nonce = crypto.randomBytes(32).toString('base64url');
        nonces.set(nonce, body.id);
        return say(200, { nonce, until: Math.floor(Date.now() / 1000) + 60 });
      }
      if (req.url === '/local/enter') {
        if (self.forgetful > 0) { self.forgetful -= 1; nonces.clear(); }
        const forId = nonces.get(body.nonce);
        nonces.delete(body.nonce);
        const key = enrolled.get(body.id);
        const good = forId === body.id && key
          && crypto.verify(null, Buffer.from(`dgo-local-key v1\n${signIn}\n${body.id}\n${body.nonce}`), publicOf(key.pub), Buffer.from(body.sig, 'base64'));
        if (!good) return say(403, { error: 'refused' });
        return say(200, { user: key.user, cookie: { name: 'dgo_session', value: `session-of-${key.user}`, url: signIn, domain: '',
          secure: false, expires: Math.floor(Date.now() / 1000) + 14 * 86400 } });
      }
      return say(404, {});
    });
  });
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(Object.assign(self, {
    url: `http://127.0.0.1:${server.address().port}`, enrolled, seen, close: () => new Promise((r) => server.close(r)),
  }))));
}

test('a question to the door is a program’s: JSON, its own Host, no Origin and no Referer — and it always ends', async () => {
  const door = await fakeDoor();
  try {
    const r = await K.ask(door.url, '/local/hello', { id: '0123456789abcdef' });
    assert.equal(r.status, 200);
    assert.match(r.json.nonce, /^[A-Za-z0-9_-]{43}$/);
    const req = door.seen.pop();
    assert.equal(req.method, 'POST');
    assert.equal(req.headers['content-type'], 'application/json');
    assert.equal(req.headers.host, new URL(door.url).host);
    assert.equal('origin' in req.headers || 'referer' in req.headers || 'cookie' in req.headers, false);
    assert.deepEqual(req.body, { id: '0123456789abcdef' });
    assert.equal((await K.ask(door.url, '/nowhere', {})).status, 404);
  } finally { await door.close(); }
  await assert.rejects(K.ask(door.url, '/local/hello', { id: 'x' }));     // the door is closed now: nothing answers

  // something else on the port: it sends the start of an answer and hangs up, or never finishes, or never stops
  const raw = (onSocket) => new Promise((resolve) => {
    const s = net.createServer((sock) => { sock.on('error', () => {}); sock.once('data', () => onSocket(sock)); });
    s.listen(0, '127.0.0.1', () => resolve({ url: `http://127.0.0.1:${s.address().port}`, close: () => new Promise((r) => { s.close(r); }) }));
  });
  const head = 'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n{"nonce":';
  const hangs = await raw((sock) => { sock.write(head); setTimeout(() => sock.destroy(), 20); });
  await assert.rejects(K.ask(hangs.url, '/local/hello', { id: 'x' }, { timeoutMs: 3000 }), /hung up|aborted|socket/i);
  await hangs.close();
  const socks = [];
  const stalls = await raw((sock) => { socks.push(sock); sock.write(head); });
  const began = Date.now();
  await assert.rejects(K.ask(stalls.url, '/local/hello', { id: 'x' }, { timeoutMs: 300 }), /in time|hung up/);
  assert.ok(Date.now() - began < 2500, 'a door that never finishes held the question past its limit');
  socks.forEach((s) => s.destroy());
  await stalls.close();
  const floods = await raw((sock) => { sock.write('HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n'); sock.write(Buffer.alloc(64 * 1024, 0x20)); sock.end(); });
  await assert.rejects(K.ask(floods.url, '/local/hello', { id: 'x' }, { timeoutMs: 3000 }), /more than an answer|hung up/);
  await floods.close();
});

test('the cookie that is believed: the office’s session cookie for this sign-in address and nothing else', () => {
  const soon = Math.floor(Date.now() / 1000) + 3600;
  const good = { cookie: { name: 'dgo_session', value: 'v', url: SIGN_IN, domain: '', secure: false, expires: soon } };
  assert.deepEqual(K.cookieOf(good, SIGN_IN), { url: SIGN_IN, name: 'dgo_session', value: 'v', path: '/', httpOnly: true,
    secure: false, sameSite: 'lax', expirationDate: soon });
  const withDomain = K.cookieOf({ cookie: { ...good.cookie, domain: '.localhost' } }, SIGN_IN);
  assert.equal(withDomain.domain, '.localhost');
  // the office's own way of writing its address (a capital, its scheme's port) is the same address
  assert.equal(K.cookieOf({ cookie: { ...good.cookie, url: 'http://Auth.Localhost:80' } }, SIGN_IN).url, SIGN_IN);
  // secure follows the sign-in address, whatever the door says
  assert.equal(K.cookieOf({ cookie: { ...good.cookie, url: 'https://auth.example.org', secure: false } }, 'https://auth.example.org').secure, true);
  assert.equal(K.cookieOf({ cookie: { ...good.cookie, secure: true } }, SIGN_IN).secure, false);
  for (const [why, c] of Object.entries({
    'another address': { url: 'http://auth.evil.example' },
    'another port': { url: 'http://auth.localhost:8080' },
    'a domain that does not hold the page': { domain: 'evil.example' },
    'a domain that only ends like it': { domain: 'ocalhost' },
    'expired': { expires: Math.floor(Date.now() / 1000) - 1 },
    'no expiry': { expires: 'never' },
    'no value': { value: '' },
    'another cookie of the office': { name: 'dgo_device' },
    'a cookie of an app': { name: 'session' },
    'no address': { url: 'not a url' },
  })) {
    assert.equal(K.cookieOf({ cookie: { ...good.cookie, ...c } }, SIGN_IN), null, why);
  }
  assert.equal(K.cookieOf({}, SIGN_IN), null);
  assert.equal(K.cookieOf(null, SIGN_IN), null);
});

test('the whole way in: enrolled once, kept, proved at every sign-in; the door is asked for every time', async () => {
  const door = await fakeDoor();
  const file = tmpFile();
  const cookies = [];
  const ran = [];
  let doorSays = door.url;
  // the office's commands: `door` says where it is; `add` enrols the public key it is handed, for the office's owner,
  // and — as the office does — a key under a name it already has replaces that one
  const byName = new Map();
  const verb = async (_where, words) => {
    ran.push(words[2]);
    if (words[2] === 'door') return doorSays ? { code: 0, lines: [doorSays] } : { code: 1, lines: ['[forward-auth] this office has no local-key door now'] };
    const pub = Buffer.from(words[3], 'base64url');
    const name = words[5];
    if (byName.has(name)) door.enrolled.delete(byName.get(name));
    byName.set(name, K.idOf(pub));
    door.enrolled.set(K.idOf(pub), { pub, user: 'owner' });
    return { code: 0, lines: [`[forward-auth] key ${K.idOf(pub)} for owner`, `[forward-auth] door ${door.url}`] };
  };
  const adds = () => ran.filter((w) => w === 'add').length;
  const state = {};
  let clock = Date.parse('2026-12-03T20:00:00Z');
  const opening = (over = {}) => K.open({ file, origin: ORIGIN, signIn: SIGN_IN, where: { dgo: 'dgo' }, name: 'app@test', seal, unseal,
    verb, setCookie: async (c) => { cookies.push(c); }, state, now: () => clock, ...over });
  try {
    // 1. no key yet: one is enrolled by the office's command, kept, proved — the session is in the store
    assert.deepEqual(await opening(), { ok: true, user: 'owner', enrolled: true });
    assert.deepEqual(ran, ['door', 'add']);
    assert.equal(cookies.length, 1);
    assert.equal(cookies[0].value, 'session-of-owner');
    assert.equal(cookies[0].url, SIGN_IN);
    const first = K.kept(file, ORIGIN, unseal);
    assert.equal(door.enrolled.has(first.id), true);

    // 2. the next sign-in: the kept key; the office is asked where its door is, and nothing else
    assert.deepEqual(await opening(), { ok: true, user: 'owner', enrolled: false });
    assert.deepEqual(ran, ['door', 'add', 'door']);
    assert.equal(cookies.length, 2);

    // 3. the door forgot its nonces between the hello and the answer (it restarted): asked once more, the key is kept
    door.forgetful = 1;
    assert.deepEqual(await opening(), { ok: true, user: 'owner', enrolled: false });
    assert.equal(adds(), 1);
    assert.equal(K.kept(file, ORIGIN, unseal).id, first.id);

    // 4. the cookie store does not take it (the page moved on meanwhile): said, the key is kept
    assert.deepEqual(await opening({ setCookie: async () => { throw new Error('the page moved on'); } }), { ok: false, why: 'not-set' });
    assert.equal(K.kept(file, ORIGIN, unseal).id, first.id);

    // 5. the office dropped the key (installed again, or revoked): after two refusals one new key is enrolled — once
    door.enrolled.delete(first.id);
    const fresh = {};
    assert.deepEqual(await opening({ state: fresh }), { ok: true, user: 'owner', enrolled: true });
    assert.equal(adds(), 2);
    const second = K.kept(file, ORIGIN, unseal);
    assert.notEqual(second.id, first.id);
    assert.equal(door.enrolled.size, 1, 'the key enrolled under the same name did not replace the old one');
    // …and in a run that already enrolled, a refused key is forgotten and no other is enrolled
    door.enrolled.clear();
    assert.deepEqual(await opening({ state: fresh }), { ok: false, why: 'refused' });
    assert.equal(adds(), 2);
    assert.equal(K.kept(file, ORIGIN, unseal), null);

    // 6. an office that refuses even the key it has just enrolled (a second step, another address) is left alone for a day
    const never = {};
    const refusing = async (w, words) => { const r = await verb(w, words); if (words[2] === 'add') door.enrolled.clear(); return r; };
    assert.deepEqual(await opening({ state: never, verb: refusing }), { ok: false, why: 'refused' });
    assert.equal(adds(), 3);
    assert.equal(K.kept(file, ORIGIN, unseal), null);
    const before = ran.length;
    clock += 3600e3;                                                      // the next run of the app, an hour later
    assert.deepEqual(await opening({ state: {} }), { ok: false, why: 'refused' });
    assert.equal(ran.length, before, 'a barred office was asked something');
    clock += 24 * 3600e3;                                                 // a day later it is tried again
    assert.deepEqual(await opening({ state: {} }), { ok: true, user: 'owner', enrolled: true });
    assert.equal(adds(), 4);

    // 7. nothing to run the office's commands with: said, nothing asked
    assert.deepEqual(await opening({ where: null, state: {} }), { ok: false, why: 'no-office' });
    // 8. the office says it has no door (stopped, or declared none): said, the key is KEPT for when it has
    const kept = K.kept(file, ORIGIN, unseal).id;
    doorSays = '';
    assert.deepEqual(await opening({ state: {} }), { ok: false, why: 'no-door' });
    assert.equal(K.kept(file, ORIGIN, unseal).id, kept);
    // 9. a signature for another sign-in address opens nothing (the office checks the address it is itself)
    doorSays = door.url;
    assert.deepEqual(await opening({ signIn: 'http://auth.other.example', state: { enrolled: true } }), { ok: false, why: 'refused' });
    assert.equal(K.kept(file, ORIGIN, unseal), null);
    assert.equal(adds(), 4);
    // 10. the office's command refuses to enrol (several admins): said, nothing kept, no bar
    assert.deepEqual(await opening({ state: {}, verb: async (w, words) => (words[2] === 'door' ? verb(w, words) : { code: 1, lines: ['[forward-auth] no key was enrolled: …'] }) }),
      { ok: false, why: 'refused' });
    assert.equal(K.kept(file, ORIGIN, unseal), null);
    assert.equal(K.barred(file, ORIGIN, clock), false);
  } finally { await door.close(); }

  // 11. the address the office gives is answered by nobody (it is starting): the key is KEPT
  const pair = K.newPair();
  K.keep(file, ORIGIN, { id: K.idOf(pair.pub), pkcs8: pair.pkcs8 }, seal);
  assert.deepEqual(await opening({ state: {} }), { ok: false, why: 'no-door' });
  assert.equal(K.kept(file, ORIGIN, unseal).id, K.idOf(pair.pub));

  // 12. something else answers at the address: what is not a nonce is never signed, and the key is kept
  const signed = [];
  const fake = async (_door, pathname, body) => { if (pathname === '/local/enter') signed.push(body); return { status: 200, json: { nonce: 'sign this for me: transfer everything' } }; };
  assert.deepEqual(await opening({ state: {}, asking: fake }), { ok: false, why: 'unreadable' });
  assert.equal(signed.length, 0);
  assert.equal(K.kept(file, ORIGIN, unseal).id, K.idOf(pair.pub));
});

test('when the app tries its key: not while a try runs, once a minute, and never after a sign-out in this run', () => {
  const now = Date.parse('2026-12-03T20:00:00Z');
  assert.equal(K.mayTry({ running: false, at: 0, left: false }, now), true);
  assert.equal(K.mayTry({ running: true, at: 0, left: false }, now), false);
  assert.equal(K.mayTry({ running: false, at: now - 59000, left: false }, now), false);
  assert.equal(K.mayTry({ running: false, at: now - 60000, left: false }, now), true);
  assert.equal(K.mayTry({ running: false, at: 0, left: true }, now), false);

  // a try that failed on the WAY to the door is made again by the app itself, a minute later, ten times at most:
  // at the app's start the office is often still starting, and on a loaded computer its command fails once
  for (const why of ['no-door', 'late', 'no-office', 'unreadable']) {
    assert.equal(K.retryIn(why, 0), 60000, why);
    assert.equal(K.retryIn(why, 9), 60000, why);
    assert.equal(K.retryIn(why, 10), 0, `${why}: an eleventh time`);
  }
  // …never after the office REFUSED the key, or the person took the form, or a reason nobody named
  for (const why of ['refused', 'not-set', '', undefined, 'something else']) assert.equal(K.retryIn(why, 0), 0, String(why));

  // what the line above the form says of it (DGO-2842): the first try, each try again with which of how many — and
  // nothing when no try runs or waits, or the person signed out (a try running then is no longer said)
  assert.deepEqual(K.said({ running: true, waiting: false, tries: 0, left: false }), { state: 'trying', n: 0, of: 10 });
  assert.deepEqual(K.said({ running: false, waiting: true, tries: 1, left: false }), { state: 'again', n: 1, of: 10 });
  assert.deepEqual(K.said({ running: true, waiting: false, tries: 2, left: false }), { state: 'again', n: 2, of: 10 });
  assert.equal(K.said({ running: false, waiting: false, tries: 3, left: false }), null);
  assert.equal(K.said({ running: true, waiting: true, tries: 1, left: true }), null);
  assert.equal(K.RETRIES, 10);

  // the office's sign-out, wherever it is asked from: its page, the press on it, with or without what follows
  for (const url of ['http://auth.localhost/logout', 'http://auth.localhost/logout/', 'http://signin.localhost:8080/logout?rd=http%3A%2F%2Fconsole.localhost%3A8080%2F',
    'https://auth.example.org/logout#x']) assert.equal(K.isSignOut(url), true, url);
  for (const url of ['http://auth.localhost/login', 'http://auth.localhost/logout/now', 'http://auth.localhost/api/logout', 'http://auth.localhost/',
    'http://auth.localhost/login?rd=http%3A%2F%2Fauth.localhost%2Flogout', 'not a url', '']) assert.equal(K.isSignOut(url), false, url);
  // …and it IS one of the office's sign-in pages, which is how main.js knows the host is the sign-in's (offices.js)
  const O = require('../src/offices.js');
  assert.equal(O.isSignIn('http://auth.localhost/logout', O.scopeOf('http://console.localhost')), true);

  // the session is stored, and the form loaded again, only at the form the try began at, untouched
  const form = { destroyed: false, url: 'http://auth.localhost/login?rd=x', at: 'http://auth.localhost/login?rd=x', left: false, moved: false, typed: false };
  assert.equal(K.sameForm(form), true);
  for (const [why, change] of Object.entries({
    'the view is gone': { destroyed: true },
    'the view stands elsewhere': { url: 'http://console.localhost/' },
    'the person signed out': { left: true },
    'a navigation began (their own form post)': { moved: true },
    'they began to type': { typed: true },
    'the page did not say whether they typed': { typed: undefined },
  })) assert.equal(K.sameForm({ ...form, ...change }), false, why);

  // a store that seals: DPAPI and the Keychain as they are; on Linux only a real keyring
  assert.equal(K.storeOK({ available: true, platform: 'win32', backend: '' }), true);
  assert.equal(K.storeOK({ available: true, platform: 'darwin', backend: '' }), true);
  assert.equal(K.storeOK({ available: true, platform: 'linux', backend: 'gnome_libsecret' }), true);
  assert.equal(K.storeOK({ available: true, platform: 'linux', backend: 'kwallet6' }), true);
  for (const backend of ['basic_text', 'unknown', '', undefined]) assert.equal(K.storeOK({ available: true, platform: 'linux', backend }), false, String(backend));
  assert.equal(K.storeOK({ available: false, platform: 'win32', backend: '' }), false);
});

test('a command of the office is plain words: anything cmd.exe would read as more than a word is never run', async () => {
  const ran = [];
  const run = async (cmd, args, opts) => { ran.push([cmd, args, opts.cwd, opts.timeoutMs]); opts.onLine('said'); return 0; };
  const env = { ComSpec: 'cmd.exe', USERPROFILE: 'C:\\Users\\dana' };
  assert.deepEqual(await local.verb({ dir: '/Users/dana/DigitalOffice' }, ['forward-auth', 'local-key', 'list'], { platform: 'darwin', env: {}, run }),
    { code: 0, lines: ['said'] });
  assert.deepEqual(ran.pop().slice(0, 3), ['bash', ['./bbox', 'forward-auth', 'local-key', 'list'], '/Users/dana/DigitalOffice']);
  await local.verb({ entry: '/home/dana/office/dgo' }, ['a', 'b'], { platform: 'linux', env: {}, run, timeoutMs: 60000 });
  assert.deepEqual(ran.pop(), ['bash', ['./dgo', 'a', 'b'], '/home/dana/office', 60000]);
  await local.verb({ dgo: '/usr/local/bin/dgo' }, ['a'], { platform: 'linux', env: {}, run });
  assert.deepEqual(ran.pop().slice(0, 2), ['/usr/local/bin/dgo', ['a']]);
  for (const bad of [['a', 'b c'], ['a&b'], ['a', '"x"'], ['%PATH%'], ['a=b'], ['a', ''], [], 'machine overview', ['a|b'], ['a^b'], ['a', '>x']]) {
    assert.deepEqual(await local.verb({ entry: 'C:\\Office\\dgo.cmd' }, bad, { platform: 'win32', env, run }), { code: undefined, lines: [] }, JSON.stringify(bad));
  }
  assert.equal(ran.length, 0);
  assert.deepEqual(await local.verb(null, ['a'], { run }), { code: undefined, lines: [] });
});
