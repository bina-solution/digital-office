// Tests for office-identity/office-identity.js — n8n signs in through the office (msg 2811, DGO-2632).
//
//   node --test apps/n8n/test_office_identity.mjs
//
// The provider and the vault are real HTTP servers on 127.0.0.1; n8n's own services are stand-ins with the
// signatures of n8n 2.17.4 (AuthService.issueCookie / authenticateUserBasedOnToken, UserRepository.findOne,
// MfaService.isMFAEnforced). The real-n8n proof is a throwaway container (context/private/notes/DGO-2632.md).
import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
const hook = require(path.join(here, 'office-identity', 'office-identity.js'));
const { build, install, settings, parseMap, declaredAccount, namesOffice, withCookie, ownerFromOffice, PROVIDERS } =
  hook.internals;

const PAIR_SECRET = 'pair-secret-vps1';
const HOST = 'n8n.console.office.test';

// ── the provider: answers like forward-auth's /auth/traefik/admins ───────────────────────────────────────────
const people = {
  'dgo_session=owner-cookie': { username: 'owner', email: 'owner@office.test', groups: 'admins' },
  'dgo_session=invited-akadmin': { username: 'akadmin', email: 'a@office.test', groups: 'people' },
  'dgo_session=staff': { username: 'dana', email: 'dana@office.test', groups: 'staff' },
  'authentik_proxy_x=ak': { username: 'akadmin', email: 'root@office.test', groups: 'authentik Admins' },
  'authentik_proxy_x=ak-admins': { username: 'someone', email: 's@office.test', groups: 'admins' },
};
const asked = [];
const provider = http.createServer((req, res) => {
  asked.push(req.headers);
  const who = people[req.headers.cookie];
  if (!who) {
    res.writeHead(302, { Location: 'https://sign-in.office.test/login' }).end();
    return;
  }
  res.writeHead(200, {
    'X-authentik-username': who.username, 'X-authentik-email': who.email,
    'X-authentik-uid': `uid-${who.username}`, 'X-authentik-groups': who.groups,
  }).end();
});

// ── the vault: dgo_link rows, and each row's secret ─────────────────────────────────────────────────────────
const vaultCalls = { list: 0, secrets: [] };
const vault = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://vault');
  if (url.pathname === '/api/instances' && url.searchParams.get('protocol') === 'dgo_link') {
    vaultCalls.list += 1;
    res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify({ instances: [
      { id: 'dgo_link-serve-vps1-agent', account_hint: 'vps1 agent' },
      { id: 'dgo_link-vps1', account_hint: 'hp-laptop->vps1 use' },
    ] }));
    return;
  }
  const m = url.pathname.match(/^\/api\/instances\/([^/]+)\/secret$/);
  if (m) {
    vaultCalls.secrets.push(decodeURIComponent(m[1]));
    const token = m[1] === 'dgo_link-vps1' ? PAIR_SECRET : 'agent-token-never-the-pair';
    res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify({ secret: { token } }));
    return;
  }
  res.writeHead(404).end();
});

let providerUrl;
let vaultUrl;
let tmp;
let mapFile;
const listen = (server) => new Promise((ok) => server.listen(0, '127.0.0.1', () => ok(server.address().port)));

before(async () => {
  providerUrl = `http://127.0.0.1:${await listen(provider)}/auth/traefik/admins`;
  vaultUrl = `http://127.0.0.1:${await listen(vault)}`;
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'office-identity-'));
  mapFile = path.join(tmp, 'office-identity.json');
  // the shipped declaration, verbatim
  fs.copyFileSync(path.join(here, 'office-identity', 'office-identity.json'), mapFile);
});
after(() => {
  provider.close();
  vault.close();
  fs.rmSync(tmp, { recursive: true, force: true });
});

// ── n8n's services, as stand-ins ────────────────────────────────────────────────────────────────────────────
function n8n({ mfaEnabled = false, enforced = false, quota = false, setUp = true } = {}) {
  const owner = {
    id: 'u-owner', email: setUp ? 'owner@office.test' : null, password: setUp ? 'bcrypt' : null,
    role: { slug: 'global:owner' }, mfaEnabled, disabled: false,
  };
  const calls = { issued: [], found: [], logs: [], checked: [], made: [] };
  const made = new Map();                        // the own accounts this path made, by their address
  const deps = {
    authService: {
      async authenticateUserBasedOnToken(token, method, endpoint, browserId) {
        calls.checked.push({ token, method, endpoint, browserId });
        if (token === `jwt.u-owner.${browserId}`) return owner;
        if (token === `jwt.u-dana.${browserId}`) return { id: 'u-dana', email: 'dana@office.test' };
        throw new Error('Unauthorized');
      },
      issueCookie(res, user, usedMfa, browserId) {
        if (quota) throw new Error('USERS_QUOTA_REACHED');
        calls.issued.push({ email: user.email, usedMfa, browserId });
        const was = [].concat(res.getHeader('Set-Cookie') || []);
        res.setHeader('Set-Cookie', [...was, `n8n-auth=jwt.${user.id}.${browserId}; Max-Age=604800; Path=/; HttpOnly; SameSite=Lax`]);
      },
    },
    userRepository: {
      async findOne(query) {
        calls.found.push(query);
        if (query.where.role && query.where.role.slug === 'global:owner') return owner;
        if (query.where.email === owner.email) return owner;
        return made.get(query.where.email) || null;
      },
      async createUserWithProject(data) {
        calls.made.push(data);
        const user = { id: `u-own-${made.size + 1}`, email: data.email, password: null,
          role: data.role, mfaEnabled: false, disabled: false };
        made.set(data.email, user);
        return { user, project: {} };
      },
    },
    mfaService: { async isMFAEnforced() { return enforced; } },
    log: (level, message) => calls.logs.push(`${level}: ${message}`),
  };
  return { deps, calls };
}

function config(extra = {}) {
  return {
    ...settings({}), outpost: providerUrl, groupsCount: true, mapFile, timeoutMs: 2000, connections: vaultUrl,
    ...extra,
  };
}

function request({ method = 'GET', url = '/rest/login', headers = {} } = {}) {
  return {
    method, url, originalUrl: url,
    headers: { host: HOST, 'x-forwarded-proto': 'https', 'browser-id': 'browser-1', ...headers },
  };
}

function response() {
  const headers = {};
  return {
    headers,
    getHeader: (name) => headers[name.toLowerCase()],
    setHeader: (name, value) => { headers[name.toLowerCase()] = value; },
  };
}

//: Run the middleware once; resolves with how many times it called next() (must be exactly 1) — counted until a
//: while after the first call, so a second next() from a later await is seen too.
async function run(middleware, req, res = response()) {
  let nexts = 0;
  await new Promise((done) => {
    middleware(req, res, () => { nexts += 1; done(); });
  });
  await new Promise((settle) => setTimeout(settle, 50));
  return { nexts, req, res };
}

function sign(office, user, ts, secret = PAIR_SECRET) {
  const mac = crypto.createHmac('sha256', secret).update(`v1\n${office}\n${user}\n${ts}`).digest('hex');
  return `v1 ${office} ${user} ${ts} ${mac}`;
}
const now = () => Math.floor(Date.now() / 1000);

// ── nobody from a forged claim ──────────────────────────────────────────────────────────────────────────────
test('a forged X-authentik-* header with no cookie and no door signs nobody in', async () => {
  const { deps, calls } = n8n();
  const forged = {
    'x-authentik-username': 'akadmin', 'x-authentik-email': 'owner@office.test', 'x-authentik-groups': 'admins',
  };
  const before = asked.length;
  const { nexts, req } = await run(build(deps, config()), request({ headers: forged }));
  assert.equal(nexts, 1);
  assert.equal(calls.issued.length, 0);
  assert.equal(req.headers.cookie, undefined);
  assert.equal(asked.length, before, 'no office cookie: the provider is not even asked');
});

test('a forged X-authentik-* header beside a cookie the provider refuses (302) signs nobody in', async () => {
  const { deps, calls } = n8n();
  const { nexts, req } = await run(build(deps, config()), request({ headers: {
    cookie: 'dgo_session=forged', 'x-authentik-username': 'akadmin', 'x-authentik-groups': 'admins',
  } }));
  assert.equal(nexts, 1);
  assert.equal(calls.issued.length, 0);
  assert.equal(req.headers.cookie, 'dgo_session=forged');
});

// ── door 1: the provider's answer about the browser's own cookie ────────────────────────────────────────────
test('the provider answering an admin signs in the declared n8n owner, bound to the browser', async () => {
  const { deps, calls } = n8n();
  const { nexts, req, res } = await run(build(deps, config()),
    request({ headers: { cookie: 'theme=dark; dgo_session=owner-cookie' } }));
  assert.equal(nexts, 1);
  assert.deepEqual(calls.issued, [{ email: 'owner@office.test', usedMfa: false, browserId: 'browser-1' }]);
  assert.match(String(res.getHeader('Set-Cookie')), /^n8n-auth=jwt\.u-owner\.browser-1;/);
  assert.equal(req.headers.cookie, 'theme=dark; dgo_session=owner-cookie; n8n-auth=jwt.u-owner.browser-1',
    'the same request carries the new session, so the same answer is the person');
  const sent = asked.at(-1);
  assert.equal(sent.cookie, 'dgo_session=owner-cookie', 'only the office cookies go to the provider');
  assert.equal(sent['x-forwarded-host'], HOST);
  assert.equal(sent['x-forwarded-proto'], 'https');
  assert.equal(sent['x-forwarded-uri'], '/rest/login');
  assert.deepEqual(calls.found[0], { where: { role: { slug: 'global:owner' } }, relations: ['role'] });
});

test('an invited person (people) is never mapped to the declared account — they get their own n8n account', async () => {
  const { deps, calls } = n8n();
  await run(build(deps, config()), request({ headers: { cookie: 'dgo_session=invited-akadmin' } }));
  assert.equal(calls.issued.length, 1);
  assert.match(calls.issued[0].email, /^dgo-own-[0-9a-f]{40}@n8n\.console\.office\.test$/);
  assert.equal(calls.made.length, 1);
  assert.deepEqual(calls.made[0].role, { slug: 'global:member' });
  assert.match(calls.logs.join('\n'), /made dgo-own-[0-9a-f]{40}@n8n\.console\.office\.test/);
});

test('an undeclared office account gets its own n8n account, made once and found the next time', async () => {
  const { deps, calls } = n8n();
  const mw = build(deps, config());
  await run(mw, request({ headers: { cookie: 'dgo_session=staff' } }));
  assert.equal(calls.issued.length, 1);
  assert.match(calls.issued[0].email, /^dgo-own-[0-9a-f]{40}@n8n\.console\.office\.test$/);
  const again = await run(mw, request({ headers: { cookie: 'dgo_session=staff' } }));
  assert.equal(again.nexts, 1);
  assert.equal(calls.made.length, 1, 'the second visit finds the account, never makes a second');
  assert.equal(calls.issued.length, 2);
  assert.equal(calls.issued[0].email, calls.issued[1].email);
});

test('the owner account declared in the map is the one it signs in — the own path is not taken', async () => {
  const { deps, calls } = n8n();
  await run(build(deps, config()), request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(calls.issued.length, 1);
  assert.equal(calls.issued[0].email, 'owner@office.test');
  assert.equal(calls.made.length, 0);
});

test('groups count only on forward-auth: under authentik a declared name enters as the map says, a group only gets its own account', async () => {
  const cfg = config({ groupsCount: false });
  const byGroup = n8n();
  await run(build(byGroup.deps, cfg), request({ headers: { cookie: 'authentik_proxy_x=ak-admins' } }));
  assert.equal(byGroup.calls.issued.length, 1);
  assert.match(byGroup.calls.issued[0].email, /^dgo-own-/);
  assert.equal(byGroup.calls.made.length, 1);
  const byName = n8n();
  await run(build(byName.deps, cfg), request({ headers: { cookie: 'authentik_proxy_x=ak' } }));
  assert.equal(byName.calls.issued.length, 1);
  assert.equal(byName.calls.issued[0].email, 'owner@office.test');
});

// ── door 2: a linked office's signature ─────────────────────────────────────────────────────────────────────
test('a valid door signature signs in the declared user; the vault is read once per minute', async () => {
  const listed = vaultCalls.list;
  const first = n8n();
  const mw = build(first.deps, config());
  await run(mw, request({ headers: { 'x-dgo-identity': sign('vps1', 'akadmin', now()) } }));
  assert.deepEqual(first.calls.issued, [{ email: 'owner@office.test', usedMfa: false, browserId: 'browser-1' }]);
  assert.match(first.calls.logs.join('\n'), /signed in owner@office\.test \(the vps1 link's door\)/);
  await run(mw, request({ headers: { 'x-dgo-identity': sign('vps1', 'akadmin', now()) } }));
  assert.equal(vaultCalls.list, listed + 1, 'the second request used the cached secret');
  assert.ok(!vaultCalls.secrets.includes('dgo_link-serve-vps1-agent'), "an agent's credential is never the pair's");
});

test('a stale door signature is refused', async () => {
  const { deps, calls } = n8n();
  await run(build(deps, config()), request({ headers: { 'x-dgo-identity': sign('vps1', 'akadmin', now() - 301) } }));
  assert.equal(calls.issued.length, 0);
  assert.match(calls.logs.join('\n'), /stale/);
});

test('a tampered door signature is refused: another user, another office, another secret', async () => {
  const ts = now();
  const good = sign('vps1', 'owner', ts).split(' ');
  for (const claim of [
    ['v1', 'vps1', 'akadmin', String(ts), good[4]].join(' '),      // the user changed after signing
    ['v1', 'vps1', 'owner', String(ts + 1), good[4]].join(' '),   // the time changed
    sign('vps1', 'akadmin', ts, 'a-guessed-secret'),               // signed with the wrong secret
    sign('vps1', 'akadmin', ts).slice(0, -2),                       // a cut signature
    `v2 vps1 akadmin ${ts} ${good[4]}`,                            // another version
  ]) {
    const { deps, calls } = n8n();
    const { nexts } = await run(build(deps, config()), request({ headers: { 'x-dgo-identity': claim } }));
    assert.equal(nexts, 1);
    assert.equal(calls.issued.length, 0, claim);
  }
});

test('a signature for an office the vault holds nothing for is refused, and asks the vault once', async () => {
  const { deps, calls } = n8n();
  const mw = build(deps, config());
  const listed = vaultCalls.list;
  for (let i = 0; i < 3; i += 1) {
    await run(mw, request({ headers: { 'x-dgo-identity': sign('nowhere', 'akadmin', now()) } }));
  }
  assert.equal(calls.issued.length, 0);
  assert.equal(vaultCalls.list, listed + 1, 'a forged header cannot become a request storm');
});

test('a bad door claim does not hide a good office cookie', async () => {
  const { deps, calls } = n8n();
  await run(build(deps, config()), request({ headers: {
    'x-dgo-identity': sign('vps1', 'akadmin', now() - 999), cookie: 'dgo_session=owner-cookie',
  } }));
  assert.equal(calls.issued.length, 1);
});

// ── when it acts, and when it stays out ─────────────────────────────────────────────────────────────────────
test('a session n8n accepts is left alone, and the provider is not asked', async () => {
  const { deps, calls } = n8n();
  const before = asked.length;
  await run(build(deps, config()), request({ headers: {
    cookie: 'dgo_session=owner-cookie; n8n-auth=jwt.u-owner.browser-1',
  } }));
  assert.equal(calls.issued.length, 0);
  assert.equal(asked.length, before);
  assert.deepEqual(calls.checked[0], {
    token: 'jwt.u-owner.browser-1', method: 'GET', endpoint: '/rest/login', browserId: 'browser-1',
  });
});

test('a live session of ANOTHER n8n user, one nobody declared, is left alone too', async () => {
  const { deps, calls } = n8n();
  const before = asked.length;
  const { req } = await run(build(deps, config()), request({ headers: {
    cookie: 'dgo_session=owner-cookie; n8n-auth=jwt.u-dana.browser-1',
  } }));
  assert.equal(calls.issued.length, 0, 'whoever signed in with n8n\'s own form stays who they are');
  assert.equal(asked.length, before);
  assert.equal(req.headers.cookie, 'dgo_session=owner-cookie; n8n-auth=jwt.u-dana.browser-1');
});

test('a session n8n would refuse (expired, revoked, another browser) is replaced', async () => {
  const { deps, calls } = n8n();
  const { req } = await run(build(deps, config()), request({ headers: {
    cookie: 'n8n-auth=jwt.u-owner.another-browser; dgo_session=owner-cookie',
  } }));
  assert.equal(calls.issued.length, 1);
  assert.equal(req.headers.cookie, 'dgo_session=owner-cookie; n8n-auth=jwt.u-owner.browser-1');
});

test('only GET /rest/login with a browser-id: never an unbound session, never another path or method', async () => {
  for (const req of [
    request({ url: '/', headers: { cookie: 'dgo_session=owner-cookie' } }),
    request({ url: '/workflow/abc', headers: { cookie: 'dgo_session=owner-cookie' } }),
    request({ url: '/webhook/rest/login', headers: { cookie: 'dgo_session=owner-cookie' } }),
    request({ method: 'POST', headers: { cookie: 'dgo_session=owner-cookie' } }),
    request({ headers: { cookie: 'dgo_session=owner-cookie', 'browser-id': '' } }),
  ]) {
    const { deps, calls } = n8n();
    const { nexts } = await run(build(deps, config()), req);
    assert.equal(nexts, 1);
    assert.equal(calls.issued.length, 0, `${req.method} ${req.url}`);
  }
  const { deps, calls } = n8n();
  await run(build(deps, config()), request({ url: '/rest/login?x=1', headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(calls.issued.length, 1, 'a query string is still the same question');
});

test('n8n\'s MFA, enabled or enforced, keeps n8n\'s own form', async () => {
  for (const options of [{ mfaEnabled: true }, { enforced: true }]) {
    const { deps, calls } = n8n(options);
    const before = asked.length;
    await run(build(deps, config()), request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
    assert.equal(calls.issued.length, 0, JSON.stringify(options));
    if (options.enforced) assert.equal(asked.length, before, 'enforced MFA: the provider is not even asked');
  }
});

test('an owner that is not set up yet is not signed in (n8n\'s setup page stands)', async () => {
  const { deps, calls } = n8n({ setUp: false });
  await run(build(deps, config()), request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(calls.issued.length, 0);
});

// ── the owner, from n8n's own start (DGO-3333) ──────────────────────────────────────────────────────────────
function ownership({ has = false } = {}) {
  const calls = { setup: [], logs: [] };
  const deps = {
    ownershipService: {
      async hasInstanceOwner() { return has; },
      async setupOwner(payload, options) { calls.setup.push({ payload, options }); return { id: 'u-owner', ...payload }; },
    },
    // OwnerSetupRequestDto.safeParse's shape and n8n 2.17.4's rules: an e-mail; 8–64 characters, a digit, a capital
    validate(payload) {
      const issues = [];
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(payload.email)) issues.push({ path: ['email'], message: 'Invalid email' });
      const pw = payload.password;
      if (pw.length < 8 || pw.length > 64 || !/\d/.test(pw) || !/[A-Z]/.test(pw)) {
        issues.push({ path: ['password'], message: 'Password must contain at least 1 number.' });
      }
      return issues.length ? { success: false, error: { issues } } : { success: true, data: payload };
    },
    log: (level, message) => calls.logs.push(`${level}: ${message}`),
  };
  return { deps, calls };
}
const DECLARED = { N8N_OWNER_EMAIL: ' Admin@Office.test ', N8N_OWNER_PASSWORD: 'Pw-of-the-office-1',
  N8N_OWNER_FIRSTNAME: 'Willi', N8N_OWNER_LASTNAME: '' };

test('an n8n with no owner gets the office\'s declared main account', async () => {
  const { deps, calls } = ownership();
  assert.equal(await ownerFromOffice(deps, DECLARED), 'set-up');
  assert.deepEqual(calls.setup, [{ payload: { email: 'Admin@Office.test', password: 'Pw-of-the-office-1',
    firstName: 'Willi', lastName: 'User' }, options: undefined }]);
  assert.match(calls.logs.join('\n'), /admin@office\.test is n8n's owner/);
  assert.doesNotMatch(calls.logs.join('\n'), /Pw-of-the-office-1/, 'the password is never logged');
});

test('an owner that exists is never touched, declared or not', async () => {
  for (const env of [DECLARED, {}]) {
    const { deps, calls } = ownership({ has: true });
    assert.equal(await ownerFromOffice(deps, env), 'exists');
    assert.equal(calls.setup.length, 0);
    assert.equal(calls.logs.length, 0);
  }
});

test('no declared owner: n8n\'s setup form stands, and says why', async () => {
  for (const env of [{}, { N8N_OWNER_EMAIL: 'a@office.test' }, { N8N_OWNER_PASSWORD: 'x' }]) {
    const { deps, calls } = ownership();
    assert.equal(await ownerFromOffice(deps, env), 'undeclared');
    assert.equal(calls.setup.length, 0);
    assert.match(calls.logs.join('\n'), /declares none/);
  }
});

test('a declared owner n8n\'s own form would refuse (CHANGE_ME, no e-mail) is refused, with the reason, never the value', async () => {
  for (const env of [{ ...DECLARED, N8N_OWNER_PASSWORD: 'CHANGE_ME' }, { ...DECLARED, N8N_OWNER_EMAIL: 'admin' }]) {
    const { deps, calls } = ownership();
    assert.equal(await ownerFromOffice(deps, env), 'refused');
    assert.equal(calls.setup.length, 0);
    assert.match(calls.logs.join('\n'), /fail n8n's own check \((password|email): /);
    assert.doesNotMatch(calls.logs.join('\n'), /CHANGE_ME|Pw-of-the-office-1/);
  }
});

test('nothing declared, nothing done', async () => {
  const { deps, calls } = n8n();
  await run(build(deps, config({ mapFile: path.join(tmp, 'absent.json') })),
    request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(calls.issued.length, 0);
});

// ── never a 500 ─────────────────────────────────────────────────────────────────────────────────────────────
test('a provider that cannot be reached, a quota refusal or a throwing repository: next() once, request unchanged', async () => {
  const down = n8n();
  const r1 = await run(build(down.deps, config({ outpost: 'http://127.0.0.1:9/auth/traefik/admins' })),
    request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(r1.nexts, 1);
  assert.match(down.calls.logs.join('\n'), /provider could not be asked/);

  const quota = n8n({ quota: true });
  const r2 = await run(build(quota.deps, config()), request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(r2.nexts, 1);
  assert.equal(r2.req.headers.cookie, 'dgo_session=owner-cookie');
  assert.match(quota.calls.logs.join('\n'), /skipped \(Error: USERS_QUOTA_REACHED\)/);

  const broken = n8n();
  broken.deps.userRepository.findOne = async () => { throw new Error('connection terminated'); };
  const r3 = await run(build(broken.deps, config()), request({ headers: { cookie: 'dgo_session=owner-cookie' } }));
  assert.equal(r3.nexts, 1);
  assert.equal(r3.res.getHeader('Set-Cookie'), undefined);
});

test('ready() outside an n8n image installs nothing and does not throw (a throw would stop n8n)', async () => {
  const app = { router: { stack: [] }, use() { throw new Error('must not be reached'); } };
  const quiet = console.error;
  console.error = () => {};
  try {
    await hook.n8n.ready[0]({ app, restEndpoint: 'rest' });
  } finally {
    console.error = quiet;
  }
  assert.equal(app.router.stack.length, 0);
});

// ── the hook file's contract with n8n's loader, and the stack ───────────────────────────────────────────────
test('the exports are exactly what external-hooks.js loadHooks() can register', () => {
  assert.deepEqual(Object.keys(hook), ['n8n']);
  const registered = {};
  for (const [resource, operations] of Object.entries(hook)) {
    for (const operation of Object.keys(operations)) {
      (registered[`${resource}.${operation}`] ??= []).push(...operations[operation]);
    }
  }
  assert.deepEqual(Object.keys(registered), ['n8n.ready']);
  assert.equal(typeof registered['n8n.ready'][0], 'function');
});

test('install() puts the middleware at the front of the express 5 stack', () => {
  const first = () => {};
  const app = { router: { stack: [{ handle: first }, { handle: () => {} }] } };
  app.use = (fn) => app.router.stack.push({ handle: fn });
  const middleware = () => {};
  install(app, middleware);
  assert.equal(app.router.stack[0].handle, middleware);
  assert.equal(app.router.stack[1].handle, first);
  assert.equal(app.router.stack.length, 3);
});

test('install() moves the new layer even when an instrumentation wrapped its handle, and refuses two', () => {
  const wrapped = { router: { stack: [{ handle: () => {} }] } };
  wrapped.use = (fn) => wrapped.router.stack.push({ handle: (...a) => fn(...a), __original: fn });
  const middleware = () => {};
  install(wrapped, middleware);
  assert.equal(wrapped.router.stack[0].__original, middleware, 'found by position, not by identity');
  const doubled = { router: { stack: [] } };
  doubled.use = (fn) => doubled.router.stack.push({ handle: fn }, { handle: fn });
  assert.throws(() => install(doubled, middleware), /added 2 layer\(s\), not one/);
});

test('the remembered offices stay under the cap however many a forged header names', async () => {
  const { deps } = n8n();
  const mw = build(deps, config());
  const listed = vaultCalls.list;
  for (let i = 0; i < 70; i += 1) {
    await run(mw, request({ headers: { 'x-dgo-identity': sign(`forged-${i}`, 'akadmin', now()) } }));
  }
  assert.equal(vaultCalls.list, listed + 70, 'one vault read per new name');
  // the first names were dropped to keep the cap: naming one again reads the vault again
  await run(mw, request({ headers: { 'x-dgo-identity': sign('forged-0', 'akadmin', now()) } }));
  assert.equal(vaultCalls.list, listed + 71);
  // a recent one is still remembered
  await run(mw, request({ headers: { 'x-dgo-identity': sign('forged-69', 'akadmin', now()) } }));
  assert.equal(vaultCalls.list, listed + 71);
});

// ── the pieces ported from Plane ────────────────────────────────────────────────────────────────────────────
test('settings follow DGO_IDENTITY as the edge does, and an odd value is authentik\'s', () => {
  assert.equal(settings({ DGO_IDENTITY: 'forward-auth' }).outpost, PROVIDERS['forward-auth']);
  assert.equal(settings({ DGO_IDENTITY: 'forward-auth' }).groupsCount, true);
  assert.equal(settings({ DGO_IDENTITY: 'authentik' }).groupsCount, false);
  assert.equal(settings({ DGO_IDENTITY: 'constructor' }).outpost, PROVIDERS.authentik);
  assert.equal(settings({ DGO_IDENTITY: 'forward-auth', OFFICE_IDENTITY_OUTPOST: 'http://x' }).outpost, 'http://x');
  assert.match(PROVIDERS['forward-auth'], /\/auth\/traefik\/admins$/, 'n8n is people: admins');
});

test('the shipped declaration: akadmin and the forward-auth admins → n8n\'s owner, nobody else', () => {
  const pairs = parseMap(fs.readFileSync(path.join(here, 'office-identity', 'office-identity.json'), 'utf8'));
  assert.deepEqual(pairs, [{ n8n: 'owner', authentik: ['akadmin'], groups: ['admins'] }]);
  assert.equal(declaredAccount(pairs, { username: 'akadmin' }, false), 'owner');
  assert.equal(declaredAccount(pairs, { username: 'AKADMIN' }, false), '', 'names are exact, never by case (DGO-3333)');
  assert.equal(declaredAccount(pairs, { username: 'x', groups: 'staff|admins' }, true), 'owner');
  assert.equal(declaredAccount(pairs, { username: 'x', groups: 'admins' }, false), '');
  assert.equal(declaredAccount(pairs, { username: 'akadmin', groups: 'admins|people' }, true), '');
});

test('namesOffice is the signer\'s rule: a pairing id, or a converged hint, never a split on «-»', () => {
  assert.ok(namesOffice({ id: 'dgo_link-hp-laptop' }, 'hp-laptop'));
  assert.ok(namesOffice({ id: 'x', account_hint: 'vps1->hp-laptop use' }, 'hp-laptop'));
  assert.ok(namesOffice({ id: 'x', account_hint: 'vps1->hp-laptop use' }, 'vps1'));
  assert.ok(!namesOffice({ id: 'dgo_link-hp-laptop' }, 'hp'));
  assert.ok(!namesOffice({ id: 'x', account_hint: 'hp-laptop use' }, 'hp-laptop'));
});

test('withCookie replaces the one cookie and keeps the rest', () => {
  assert.equal(withCookie('a=1; n8n-auth=old; b=2', 'n8n-auth', 'new'), 'a=1; b=2; n8n-auth=new');
  assert.equal(withCookie(undefined, 'n8n-auth', 'new'), 'n8n-auth=new');
});
