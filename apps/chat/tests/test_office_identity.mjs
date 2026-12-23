// test_office_identity.mjs — every account of the office that opens chat is its OWN chat profile (DGO-3484, msg 4823).
//
//     node apps/chat/tests/test_office_identity.mjs
//
// The contract (context/dgo/office-accounts.md), held here on chat's real bridge (chatapi/engine/office_identity.js)
// and its real resolver (chatapi/engine/auth.js), with a stand-in profile store and vault:
//   1. an undeclared office account gets its OWN profile on first arrival — dgo-own-<sha256(uid)>, not an admin, its
//      credential and relay identity in the vault — and is acted as with no key, never the binding;
//   2. `people` is never the main account, even beside `admins`;
//   3. a declared account keeps the main session path (the binding; the declared main profile when nothing is bound);
//   4. a made profile is found next time; concurrent first arrivals make ONE;
//   5. a suspended one is not restored, a removed one is not made again — refused, never the admin;
//   6. a forged header never signs in: not from traefik/the console (a container, a link's door) → the bridge does not act;
//   7. a connection they name must be their own; the admin-only routes refuse them;
//   8. a vault that does not take the credential → the profile is undone, 503, made on the next arrival;
//   9. groups count only on forward-auth; with no readable declaration the bridge does not act at all.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { mkdtempSync, writeFileSync, readFileSync, existsSync, rmSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const engine = join(here, '..', 'chatapi', 'engine');
const oi = require(join(engine, 'office_identity.js'));
const { makeAuth, makeKeyGuard, AuthError } = require(join(engine, 'auth.js'));
const edgeCaller = require(join(here, '..', 'src', 'api', 'middleware', 'edge_caller.js'));

const TRAEFIK = '172.18.0.2';
const CONSOLE = '172.18.0.3';
const LINK_DOOR = '172.18.0.9';
const STRANGER = '172.18.0.50';
const silent = { info() {}, warn() {} };

// ── stand-ins: chat's profile store and the vault, in memory ────────────────────────────────────────────────────
function makeStore() {
  const rows = new Map();
  let n = 0;
  const store = {
    rows,
    created: 0,
    async get(id) { return rows.has(id) ? { ...rows.get(id) } : null; },
    async byInstance(iid) { for (const r of rows.values()) if (r.instance_id === iid) return { ...r }; return null; },
    async firstAdmin() { for (const r of rows.values()) if (r.is_admin && r.status === 'active') return { ...r }; return null; },
    async create({ id, display_name: name, is_admin: admin }) {
      if (rows.has(id)) { const e = new Error('exists'); e.status = 409; throw e; }
      store.created += 1;
      n += 1;
      await new Promise((r) => setTimeout(r, 5));       // a real INSERT takes time: concurrent arrivals overlap
      const row = { id, display_name: name, is_admin: Boolean(admin), status: 'active', instance_id: null, pubkey: `pk${n}` };
      rows.set(id, row);
      return { profile: { ...row }, key: `chatp_key${n}`, nsec: `nsec${n}` };
    },
    async setInstance(id, iid) { const r = rows.get(id); r.instance_id = iid; return { ...r }; },
    async remove(id) { rows.delete(id); return { ok: true }; },
  };
  rows.set('admin', { id: 'admin', display_name: 'מנהל', is_admin: true, status: 'active', instance_id: 'chat_local-admin', pubkey: 'pka' });
  rows.set('user2', { id: 'user2', display_name: 'משתמש 2', is_admin: false, status: 'active', instance_id: 'chat_local-user2', pubkey: 'pku' });
  return store;
}

function makeVault({ fail = false } = {}) {
  const vault = {
    LOCAL_PROTOCOL: 'chat_local',
    instances: new Map(),
    bound: null,
    async createInstance(protocol, label, secret, hint) {
      if (vault.fail) throw new Error('connections unreachable');
      const id = `chat_local-${hint}`;
      vault.instances.set(id, { protocol, label, secret, hint });
      return { id };
    },
    async deleteInstance(id) { vault.instances.delete(id); },
    async active() { return vault.bound; },
    fail,
  };
  return vault;
}

function setup({ groupsCount = true, map = undefined, fail = false } = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'chat-oi-'));
  const mapFile = join(dir, 'office-identity.json');
  if (map !== null) {
    writeFileSync(mapFile, map === undefined ? readFileSync(join(engine, 'office-identity.json'), 'utf8') : map);
  }
  const cfg = { groupsCount, mapFile, ledgerFile: join(dir, 'state', oi.LEDGER_FILE), deployment: 'test' };
  const profiles = makeStore();
  const cc = makeVault({ fail });
  const hops = async () => new Set([TRAEFIK, CONSOLE]);
  const office = oi.build({ profiles, cc, cfg, hops, log: silent });
  const auth = makeAuth({ profiles, cc, office });
  return { dir, cfg, profiles, cc, office, auth };
}

function req({ peer = TRAEFIK, user = 'dana', uid = 'uid-dana', groups = '', name = '', connection = null, headers = {} } = {}) {
  const h = { ...headers };
  if (user) h['x-authentik-username'] = user;
  if (uid) h['x-authentik-uid'] = uid;
  if (groups) h['x-authentik-groups'] = groups;
  if (name) h['x-authentik-name'] = name;
  return { headers: h, body: connection ? { connection_id: connection } : {}, query: {}, socket: { remoteAddress: peer } };
}

const own = (uid) => 'dgo-own-' + createHash('sha256').update(uid).digest('hex').slice(0, 40);

async function refused(promise, status, re) {
  await assert.rejects(promise, (e) => {
    assert.ok(e instanceof AuthError, `an AuthError, not ${e && e.name}: ${e && e.message}`);
    assert.equal(e.status, status);
    if (re) assert.match(e.message, re);
    return true;
  });
}

let n = 0;
async function t(name, fn) { await fn(); n += 1; console.log('ok   ' + name); }

// ── 1. the own profile ──────────────────────────────────────────────────────────────────────────────────────────
await t('an undeclared office account gets its OWN profile on first arrival, and acts as it with no key', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-admin';                     // the switcher points at the admin: it must not matter
  const r = await s.auth.resolveActor(req({ user: 'dana', uid: 'uid-dana', groups: 'people', name: 'דנה' }));
  const id = own('uid-dana');
  assert.equal(id.length, 48);
  assert.match(id, /^[a-z0-9][a-z0-9_-]{0,63}$/, 'a valid profile id (profiles.js ID_RE)');
  assert.equal(r.actor.id, id);
  assert.equal(r.actor.is_admin, false);
  assert.equal(r.actor.display_name, 'דנה');
  assert.equal(r.cid, `chat_local-${id}`);
  assert.equal(r.credentialed, false);
  const inst = s.cc.instances.get(`chat_local-${id}`);
  assert.ok(inst, 'its vault instance was made');
  assert.equal(inst.protocol, 'chat_local');
  assert.deepEqual(Object.keys(inst.secret).sort(), ['api_key', 'nsec', 'profile_id', 'pubkey']);
  assert.equal(inst.secret.profile_id, id);
  const ledger = JSON.parse(readFileSync(s.cfg.ledgerFile, 'utf8'));
  assert.ok(ledger.profiles[id] && ledger.profiles[id].made_at, 'the ledger remembers it');
  rmSync(s.dir, { recursive: true });
});

await t('the uid keys it, not the e-mail or the name: a renamed account is the same profile', async () => {
  const s = setup();
  const a = await s.auth.resolveActor(req({ user: 'dana', uid: 'uid-dana' }));
  const b = await s.auth.resolveActor(req({ user: 'dana.new', uid: 'uid-dana', headers: { 'x-authentik-email': 'x@y' } }));
  assert.equal(a.actor.id, b.actor.id);
  assert.equal(s.profiles.created, 1);
  rmSync(s.dir, { recursive: true });
});

await t('a Hebrew name the edge wrote as UTF-8 (read by node as latin-1) is the profile\'s name', async () => {
  const s = setup();
  const latin1 = Buffer.from('שושנה', 'utf8').toString('latin1');
  const r = await s.auth.resolveActor(req({ user: 'shoshana', uid: 'uid-sh', name: latin1 }));
  assert.equal(r.actor.display_name, 'שושנה');
  rmSync(s.dir, { recursive: true });
});

// ── 2. people never maps ────────────────────────────────────────────────────────────────────────────────────────
await t('`people` is never the main account, even beside `admins`', async () => {
  const s = setup();
  const r = await s.auth.resolveActor(req({ user: 'guest', uid: 'uid-g', groups: 'admins|people' }));
  assert.equal(r.actor.id, own('uid-g'));
  assert.equal(r.actor.is_admin, false);
  rmSync(s.dir, { recursive: true });
});

// ── 3. the declared main account ────────────────────────────────────────────────────────────────────────────────
await t('a declared account (admins on forward-auth) keeps the main path: the binding, as before', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-user2';
  const r = await s.auth.resolveActor(req({ user: 'owner', uid: 'uid-o', groups: 'admins' }));
  assert.equal(r.actor.id, 'user2', 'the switcher\'s selection, exactly as without the bridge');
  assert.equal(s.profiles.created, 0, 'no profile is made for the main account');
  assert.equal(s.cc.instances.size, 0);
  s.cc.bound = null;
  const r2 = await s.auth.resolveActor(req({ user: 'owner', uid: 'uid-o', groups: 'admins' }));
  assert.equal(r2.actor.id, 'admin', 'nothing bound: the declared main profile');
  const r3 = await s.auth.resolveActor(req({ user: 'owner', uid: 'uid-o', groups: 'admins', connection: 'chat_local-user2' }));
  assert.equal(r3.actor.id, 'user2', 'the main account may still name a connection');
  // the DECLARED main profile, not merely the first admin the store finds
  const adm = s.profiles.rows.get('admin');
  s.profiles.rows.delete('admin');
  s.profiles.rows.set('boss', { id: 'boss', display_name: 'בוס', is_admin: true, status: 'active', instance_id: 'chat_local-boss', pubkey: 'pkb' });
  s.profiles.rows.set('admin', adm);
  assert.equal((await s.profiles.firstAdmin()).id, 'boss');
  const r4 = await s.auth.resolveActor(req({ user: 'owner', uid: 'uid-o', groups: 'admins' }));
  assert.equal(r4.actor.id, 'admin', 'the profile office-identity.json names');
  rmSync(s.dir, { recursive: true });
});

await t('a name is the sign-in name or the uid — an e-mail a person can change never maps to the main account', async () => {
  const map = JSON.stringify({ users: [{ office: ['boss@office.test', 'uid-boss'], chat: 'admin' }] });
  const s = setup({ map });
  const byMail = await s.auth.resolveActor(req({ user: 'mallory', uid: 'uid-mal', headers: { 'x-authentik-email': 'boss@office.test' } }));
  assert.equal(byMail.actor.id, own('uid-mal'), 'their own profile, never the main account');
  assert.equal(byMail.actor.is_admin, false);
  const byUid = await s.auth.resolveActor(req({ user: 'boss', uid: 'uid-boss' }));
  assert.equal(byUid.actor.id, 'admin');
  rmSync(s.dir, { recursive: true });
});

await t('a declared name maps on an authentik office too, where a group does not', async () => {
  const s = setup({ groupsCount: false });
  const named = await s.auth.resolveActor(req({ user: 'akadmin', uid: 'uid-ak', groups: 'admins' }));
  assert.equal(named.actor.id, 'admin');
  const grouped = await s.auth.resolveActor(req({ user: 'someone', uid: 'uid-s', groups: 'admins' }));
  assert.equal(grouped.actor.id, own('uid-s'), 'an authentik group named admins is whatever its admin made it');
  rmSync(s.dir, { recursive: true });
});

// ── 4. found next time; one per uid ─────────────────────────────────────────────────────────────────────────────
await t('a made profile is found next time; concurrent first arrivals make ONE', async () => {
  const s = setup();
  const all = await Promise.all([1, 2, 3, 4].map(() => s.auth.resolveActor(req({ user: 'eli', uid: 'uid-eli' }))));
  assert.equal(new Set(all.map((r) => r.actor.id)).size, 1);
  assert.equal(s.profiles.created, 1);
  assert.equal(s.cc.instances.size, 1);
  const again = await s.auth.resolveActor(req({ user: 'eli', uid: 'uid-eli' }));
  assert.equal(again.actor.id, own('uid-eli'));
  assert.equal(s.profiles.created, 1);
  rmSync(s.dir, { recursive: true });
});

await t('one answer per request, whatever number of routes ask', async () => {
  const s = setup();
  let gets = 0;
  const get = s.profiles.get;
  s.profiles.get = async (id) => { gets += 1; return get(id); };
  const one = req({ user: 'ruth', uid: 'uid-r' });
  await s.office.answer(one);
  const before = gets;
  await s.office.answer(one);
  await s.auth.resolveActor(one);
  assert.equal(gets, before, 'the second and third asks reuse the first answer');
  rmSync(s.dir, { recursive: true });
});

// ── 5. never put back; never the admin ──────────────────────────────────────────────────────────────────────────
await t('a suspended profile is not restored — refused, never the admin', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-admin';
  await s.auth.resolveActor(req({ user: 'moshe', uid: 'uid-m' }));
  s.profiles.rows.get(own('uid-m')).status = 'suspended';
  await refused(s.auth.resolveActor(req({ user: 'moshe', uid: 'uid-m' })), 403, /מושהה/);
  assert.equal(s.profiles.rows.get(own('uid-m')).status, 'suspended', 'left as the admin set it');
  rmSync(s.dir, { recursive: true });
});

await t('a removed profile is not made again — refused, never the admin', async () => {
  const s = setup();
  await s.auth.resolveActor(req({ user: 'yael', uid: 'uid-y' }));
  s.profiles.rows.delete(own('uid-y'));
  await refused(s.auth.resolveActor(req({ user: 'yael', uid: 'uid-y' })), 403, /הוסר/);
  assert.equal(s.profiles.rows.has(own('uid-y')), false);
  assert.equal(s.profiles.created, 1);
  // a new bridge (a restart) reads the same ledger from the volume
  const again = oi.build({ profiles: s.profiles, cc: s.cc, cfg: s.cfg, hops: async () => new Set([TRAEFIK]), log: silent });
  await refused(again.answer(req({ user: 'yael', uid: 'uid-y' })), 403, /הוסר/);
  rmSync(s.dir, { recursive: true });
});

await t('a profile chat stopped in the middle of (a row, no vault instance, never answered) is undone and made again', async () => {
  const s = setup();
  const id = own('uid-half');
  s.profiles.rows.set(id, { id, display_name: 'half', is_admin: false, status: 'active', instance_id: null, pubkey: 'pkh' });
  const r = await s.auth.resolveActor(req({ user: 'half', uid: 'uid-half' }));
  assert.equal(r.actor.id, id);
  assert.equal(r.cid, `chat_local-${id}`, 'it has its vault instance now');
  assert.equal(s.profiles.created, 1, 'made again once');
  // one that IS being made right now is waited for, never undone underneath its maker
  const s2 = setup();
  const all = await Promise.all([1, 2, 3].map(() => s2.auth.resolveActor(req({ user: 'eve', uid: 'uid-eve' }))));
  assert.equal(new Set(all.map((x) => x.actor.id)).size, 1);
  assert.equal(s2.profiles.created, 1);
  // …and one that arrives after the row is written but before its vault instance waits too, never a 503
  const s3 = setup();
  const createInstance = s3.cc.createInstance;
  let release;
  const held = new Promise((r) => { release = r; });
  s3.cc.createInstance = async (...a) => { await held; return createInstance(...a); };
  const first = s3.auth.resolveActor(req({ user: 'gil', uid: 'uid-gil' }));
  while (!s3.profiles.rows.has(own('uid-gil'))) await new Promise((r) => setTimeout(r, 1));
  const second = s3.auth.resolveActor(req({ user: 'gil', uid: 'uid-gil' }));
  release();
  const [a, b] = await Promise.all([first, second]);
  assert.equal(a.cid, b.cid);
  assert.equal(s3.profiles.created, 1);
  rmSync(s3.dir, { recursive: true });
  rmSync(s.dir, { recursive: true });
  rmSync(s2.dir, { recursive: true });
});

await t('a person with no uid is refused, never the admin', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-admin';
  await refused(s.auth.resolveActor(req({ user: 'nouid', uid: '' })), 403, /uid/);
  rmSync(s.dir, { recursive: true });
});

await t('a store that cannot answer → 503 with the reason, never the admin', async () => {
  const s = setup();
  s.profiles.get = async () => { throw new Error('connection refused'); };
  await refused(s.auth.resolveActor(req({ user: 'dan', uid: 'uid-d' })), 503, /connection refused/);
  rmSync(s.dir, { recursive: true });
});

// ── 6. forged headers ───────────────────────────────────────────────────────────────────────────────────────────
await t('a forged header never signs in: from a container, the bridge does not act (the caller check decides)', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-user2';
  const r = await s.auth.resolveActor(req({ peer: STRANGER, user: 'owner', uid: 'uid-o', groups: 'admins' }));
  assert.equal(r.actor.id, 'user2', 'the session path as before');
  const r2 = await s.auth.resolveActor(req({ peer: STRANGER, user: 'mallory', uid: 'uid-mal' }));
  assert.equal(s.profiles.created, 0, 'no profile is made from a header the edge did not write');
  assert.equal(await s.office.answer(req({ peer: STRANGER, user: 'x', uid: 'y' })), null);
  assert.ok(r2);
  rmSync(s.dir, { recursive: true });
});

await t('a link\'s door is not a person hop: its uid is another office\'s (PERSON_HOPS has no dgo-net/dgo-link)', async () => {
  assert.deepEqual(oi.PERSON_HOPS, ['traefik', 'console']);
  for (const hop of edgeCaller.SSO_HOPS) {
    if (!oi.PERSON_HOPS.includes(hop)) assert.match(hop, /^dgo-(net|link)$/);
  }
  const s = setup();
  assert.equal(await s.office.answer(req({ peer: LINK_DOOR, user: 'mapped', uid: 'remote-uid' })), null);
  rmSync(s.dir, { recursive: true });
});

await t('the console is a person hop; a linked person it forwards (a mapped name, no uid) is main only if declared', async () => {
  const s = setup();
  s.cc.bound = 'chat_local-user2';
  const r = await s.auth.resolveActor(req({ peer: CONSOLE, user: 'noa', uid: 'uid-noa' }));
  assert.equal(r.actor.id, own('uid-noa'));
  // the console forwards what a link's door wrote too: a mapped name of this office and nothing else
  const mappedMain = await s.auth.resolveActor(req({ peer: CONSOLE, user: 'akadmin', uid: '' }));
  assert.equal(mappedMain.actor.id, 'user2', 'a declared name keeps the main path');
  await refused(s.auth.resolveActor(req({ peer: CONSOLE, user: 'mapped', uid: '' })), 403, /uid/);
  assert.equal(s.profiles.created, 1, 'nothing is made for a linked person');
  rmSync(s.dir, { recursive: true });
});

await t('hopsResolver resolves only the hops it is given', async () => {
  const asked = [];
  const lookup = async (name) => { asked.push(name); return [{ address: '10.0.0.1' }]; };
  const hops = edgeCaller.hopsResolver({ deployment: 'hp', names: oi.PERSON_HOPS, lookup });
  assert.deepEqual([...(await hops())], ['10.0.0.1']);
  assert.deepEqual(asked.sort(), ['console-hp', 'traefik-hp']);
  const all = [];
  await edgeCaller.hopsResolver({ deployment: 'hp', lookup: async (nm) => { all.push(nm); return []; } })();
  assert.equal(all.length, edgeCaller.SSO_HOPS.length, 'the caller check still resolves every hop');
});

// ── 7. pinned to its own ────────────────────────────────────────────────────────────────────────────────────────
await t('a connection they name must be their own: another profile or WhatsApp → 403; their own → acted as', async () => {
  const s = setup();
  const me = await s.auth.resolveActor(req({ user: 'avi', uid: 'uid-avi' }));
  await refused(s.auth.resolveActor(req({ user: 'avi', uid: 'uid-avi', connection: 'chat_local-admin' })), 403, /רק בתור הפרופיל שלו/);
  await refused(s.auth.resolveActor(req({ user: 'avi', uid: 'uid-avi', connection: 'chat_wa_baileys-1' })), 403);
  const mine = await s.auth.resolveActor(req({ user: 'avi', uid: 'uid-avi', connection: me.cid }));
  assert.equal(mine.actor.id, me.actor.id);
  rmSync(s.dir, { recursive: true });
});

await t('a profile key still acts as itself, whoever the edge says the browser is', async () => {
  const s = setup();
  s.profiles.byKey = async (k) => (k === 'chatp_user2' ? await s.profiles.get('user2') : null);
  const r = await s.auth.resolveActor(req({ user: 'avi', uid: 'uid-avi', headers: { 'x-chat-profile-key': 'chatp_user2' } }));
  assert.equal(r.actor.id, 'user2');
  assert.equal(r.credentialed, true);
  assert.equal(s.profiles.created, 0, 'a credentialed request never reaches the bridge');
  rmSync(s.dir, { recursive: true });
});

function res() {
  const r = { code: 0, body: undefined };
  r.status = (c) => { r.code = c; return r; };
  r.json = (b) => { r.body = b; return r; };
  return r;
}

await t('the admin-only routes refuse a person on their own profile; the main account and strangers reach the session guard', async () => {
  const s = setup();
  let sessions = 0;
  const guard = makeKeyGuard({ profiles: s.profiles, sessionGuard: (q, r, next) => { sessions += 1; next(); }, office: s.office });
  const run = async (q) => { const out = res(); let passed = false; await guard(q, out, () => { passed = true; }); return { passed, out }; };
  const own1 = await run(req({ user: 'avi', uid: 'uid-avi' }));
  assert.equal(own1.passed, false);
  assert.equal(own1.out.code, 403);
  assert.equal(own1.out.body.profile_id, own('uid-avi'));
  const main = await run(req({ user: 'owner', uid: 'uid-o', groups: 'admins' }));
  assert.equal(main.passed, true);
  const stranger = await run(req({ peer: STRANGER, user: 'x', uid: 'y' }));
  assert.equal(stranger.passed, true, 'the session guard decides, as before');
  assert.equal(sessions, 2);
  const suspended = setup();
  const g2 = makeKeyGuard({ profiles: suspended.profiles, sessionGuard: (q, r, next) => next(), office: suspended.office });
  await suspended.office.answer(req({ user: 'z', uid: 'uid-z' }));
  suspended.profiles.rows.get(own('uid-z')).status = 'suspended';
  const out = res();
  let passed = false;
  await g2(req({ user: 'z', uid: 'uid-z' }), out, () => { passed = true; });
  assert.equal(passed, false);
  assert.equal(out.code, 403, 'a person the bridge refuses is refused here too, never the session guard');
  rmSync(s.dir, { recursive: true });
  rmSync(suspended.dir, { recursive: true });
});

await t('the connection bar row for one\'s own profile has the shape of every other row', async () => {
  const row = oi.ownAccountRow({ id: 'dgo-own-x', display_name: 'דנה', status: 'active', instance_id: 'chat_local-dgo-own-x' }, null);
  assert.deepEqual(Object.keys(row).sort(),
    ['activeBot', 'builtin', 'color', 'id', 'identity', 'label', 'provider', 'reason', 'status'].sort());
  assert.equal(row.id, 'chat_local-dgo-own-x');
  assert.equal(row.provider, 'local');
  assert.equal(row.status, 'ok');
});

// ── 8. a vault that does not take it ────────────────────────────────────────────────────────────────────────────
await t('the vault refuses the credential → the profile is undone, 503, and made on the next arrival', async () => {
  const s = setup({ fail: true });
  s.cc.bound = 'chat_local-admin';
  await refused(s.auth.resolveActor(req({ user: 'gil', uid: 'uid-gil' })), 503, /connections unreachable/);
  assert.equal(s.profiles.rows.has(own('uid-gil')), false, 'no half-made profile is left');
  assert.equal(existsSync(s.cfg.ledgerFile), false, 'and the ledger does not call it removed');
  s.cc.fail = false;
  const r = await s.auth.resolveActor(req({ user: 'gil', uid: 'uid-gil' }));
  assert.equal(r.actor.id, own('uid-gil'));
  assert.equal(s.cc.instances.size, 1);
  rmSync(s.dir, { recursive: true });
});

// ── 9. no declaration ───────────────────────────────────────────────────────────────────────────────────────────
await t('with no readable declaration the bridge does not act at all (chat goes on as before)', async () => {
  for (const map of [null, '{not json']) {
    const s = setup({ map });
    s.cc.bound = 'chat_local-user2';
    assert.equal(await s.office.answer(req({ user: 'owner', uid: 'uid-o', groups: 'admins' })), null);
    const r = await s.auth.resolveActor(req({ user: 'dana', uid: 'uid-dana' }));
    assert.equal(r.actor.id, 'user2');
    assert.equal(s.profiles.created, 0);
    rmSync(s.dir, { recursive: true });
  }
});

await t('the shipped declaration: admins (and akadmin by name) keep the main profile `admin`; the manifest declares it', async () => {
  const pairs = oi.parseMap(readFileSync(join(engine, 'office-identity.json'), 'utf8'));
  assert.equal(oi.declaredAccount(pairs, { username: 'x', groups: 'admins' }, true), 'admin');
  assert.equal(oi.declaredAccount(pairs, { username: 'akadmin', groups: '' }, false), 'admin');
  assert.equal(oi.declaredAccount(pairs, { username: 'x', groups: 'people' }, true), '');
  const manifest = JSON.parse(readFileSync(join(here, '..', 'app.json'), 'utf8'));
  const main = (manifest.engine.profiles || []).find((p) => p.id === 'admin');
  assert.ok(main && main.admin, 'the main profile is a declared admin profile');
  assert.equal(manifest.accounts.users, 'bridge');
  assert.ok(existsSync(join(here, '..', manifest.accounts.bridge)), 'the declared bridge exists');
  assert.ok(existsSync(join(here, '..', manifest.accounts.test)), 'the declared test exists');
});

await t("settings follow the office's identity switch: a group counts only on forward-auth", async () => {
  assert.equal(oi.settings({ DGO_IDENTITY: 'forward-auth' }).groupsCount, true);
  assert.equal(oi.settings({ DGO_IDENTITY: ' forward-auth ' }).groupsCount, true);
  assert.equal(oi.settings({ DGO_IDENTITY: 'authentik' }).groupsCount, false);
  assert.equal(oi.settings({}).groupsCount, false, 'unset is the edge default, authentik');
  assert.equal(oi.settings({ CHAT_STATE_DIR: '/x' }).ledgerFile, join('/x', oi.LEDGER_FILE));
});

console.log(`\n${n} passed`);
