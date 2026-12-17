// office-identity.js — the office's own sign-in IS n8n's sign-in (msg 2811, DGO-2632).
//
// Loaded by n8n itself: the `n8n` service sets EXTERNAL_HOOK_FILES to this file (apps/n8n/docker-compose.yml,
// this folder mounted read-only), and n8n runs `n8n.ready` once its express app is built. It exists because n8n
// Community Edition has no OIDC, no SAML and no header sign-in (2.17.4: sso-oidc and sso-saml are enterprise
// modules), so «sign in once to the office» cannot be configured into n8n — it has to be given to it. It is
// apps/project-pln/office_identity.py ported door for door; read that file for the reasoning behind each rule.
//
// WHEN IT ACTS. Only on the editor's own question «who am I?» — `GET /rest/login` — when that request carries no
// session n8n would accept. The editor asks it first on every load, always with its `browser-id` header, so the
// session issued here is bound to that browser exactly as one from n8n's own form (`issueCookie(…, browserId)`);
// a request without `browser-id` gets nothing, so no unbound session is ever made. The new token is also put on
// the request itself, so that same answer is the person and the editor opens instead of the «Sign in» page.
// Nothing else is touched: pages, webhooks, forms, the public API, pushes and every state-changing request go on
// exactly as without this file.
//
// THE TWO DOORS, as Plane's:
// (1) the office edge's cookie (`authentik…` / `dgo_session…`): the PROVIDER is asked who that cookie is, with
//     the request the edge's own gate makes. n8n is an app of the office's admins (app.json `people: admins`),
//     so under forward-auth that is `/auth/traefik/admins`. A 2xx is an identity; anything else is not.
// (2) a linked office's console: `x-dgo-identity: v1 <office> <user> <ts> <hmac>` from the link's door
//     (apps/dgo-extend/link-proxy.py), checked against this office's copy of the pair's secret from the vault.
//
// WHAT IT TRUSTS. Never `X-authentik-*` on the incoming request: traefik drops them on the way in, but any
// container on the office network can call n8n:5678 directly and write them. Only the provider's answer about
// this browser's own cookie, or a signature no container here can make.
//
// WHO the answer is, is DECLARED (office-identity.json beside this file): an office user, or a group on a
// forward-auth office, → an n8n account (`owner` = n8n's own owner, so one declaration fits every office). The
// group `people` (a person the owner invited) never maps. An undeclared person, a user with n8n's MFA on, an
// account that is not set up: n8n's own form stands and the reason is logged — n8n's own account stays the
// second lock for everyone the file does not name (DGO-1594).
//
// Nothing here is fatal. n8n refuses to start when a hook file throws while it is loaded, and rethrows an error
// from `n8n.ready`: so this file loads only node's own modules at the top, and every failure — at install or in
// a request — means the request goes on exactly as it would have without it.
//
// n8n's own «Sign out» does not stick while the office session lives: the next load signs the person in again,
// as Plane does. Signing out of the office is leaving.
//
// Tests: node --test apps/n8n/test_office_identity.mjs
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');

// The edge's own gates (platform-base/traefik/config/authentik-forwardauth.yaml, `authentik-admins`), picked by
// the office's one switch DGO_IDENTITY as the edge picks them; OFFICE_IDENTITY_OUTPOST, when set, still wins.
const PROVIDERS = {
  'forward-auth': 'http://forward-auth:9078/auth/traefik/admins',
  authentik: 'http://authentik-server:9000/outpost.goauthentik.io/auth/traefik',
};
const COOKIE_PREFIX = ['authentik', 'dgo_session'];
const AUTH_COOKIE = 'n8n-auth';                 // n8n's constants.AUTH_COOKIE_NAME
const OWNER_ROLE = 'global:owner';              // @n8n/db GLOBAL_OWNER_ROLE.slug
const MEMBER_ROLE = 'global:member';            // @n8n/db GLOBAL_MEMBER_ROLE.slug
//: The office account's OWN n8n user, made the first time it opens n8n (DGO-3333, msg 4823: every account of the
//: office is an account of every app that has profiles — one contract, not a declaration per person). Named by the
//: identity service's UID, never by an e-mail: forward-auth lets a person set their own e-mail with no proof, and an
//: e-mail can name anyone's n8n account (Plane's rule, apps/project-pln/office_identity.py OWN_PREFIX).
const OWN_PREFIX = 'dgo-own-';
const N8N_ROOT = '/usr/local/lib/node_modules/n8n';
//: The group of a person the owner invited (platform-base/forward-auth/invite.go): never a declared account.
const INVITED = 'people';

// ── the LINK's door: the same contract as apps/dgo-extend/link-proxy.py and Plane's reader ───────────────────
const DOOR_HEADER = 'x-dgo-identity';
const SIG_VERSION = 'v1';
const SIG_WINDOW = 300;                         // seconds a signature stays good
const SIG_TTL = 60;                             // seconds a pair's secret (or its absence) is remembered
const SECRETS_MAX = 64;                         // offices remembered: a forged header naming a new one each time
                                                // costs one vault read, and never grows this past the cap
const VAULT_PROTOCOL = 'dgo_link';
//: An office id is a name the vault is asked for, never a path (JS `$` has no trailing-newline gap).
const OFFICE_RE = /^[a-z0-9][a-z0-9_.-]{0,63}$/;

function settings(env = process.env) {
  const named = Object.prototype.hasOwnProperty.call(PROVIDERS, env.DGO_IDENTITY || '')
    ? PROVIDERS[env.DGO_IDENTITY] : PROVIDERS.authentik;
  const outpost = env.OFFICE_IDENTITY_OUTPOST || named;
  return {
    outpost,
    // A group is an identity only on forward-auth, whose `admins` is the office's /setup owner; an authentik
    // group of that name is whatever its admin made it (Plane's DGO-1982 rule).
    groupsCount: outpost === PROVIDERS['forward-auth'],
    mapFile: env.OFFICE_IDENTITY_MAP || path.join(__dirname, 'office-identity.json'),
    timeoutMs: 1000 * (Number(env.OFFICE_IDENTITY_TIMEOUT) || 4),
    connections: (env.CONNECTIONS_URL || 'http://connections:8990').replace(/\/+$/, ''),
  };
}

function firstValue(value) {
  return Array.isArray(value) ? value[0] : value;
}

//: `[name, raw value]` pairs, as the browser sent them — passed on to the provider unchanged.
function parseCookies(header) {
  const pairs = [];
  for (const part of String(header || '').split(';')) {
    const at = part.indexOf('=');
    if (at > 0) pairs.push([part.slice(0, at).trim(), part.slice(at + 1).trim()]);
  }
  return pairs;
}

function withCookie(header, name, value) {
  const kept = parseCookies(header).filter(([k]) => k !== name).map(([k, v]) => `${k}=${v}`);
  return [...kept, `${name}=${encodeURIComponent(value)}`].join('; ');
}

function sameText(a, b) {
  const x = Buffer.from(String(a));
  const y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

function asList(value) {
  return (typeof value === 'string' ? [value] : Array.isArray(value) ? value : [])
    .map((v) => String(v).trim()).filter(Boolean);
}

//: The declared office-identity → n8n-account pairs of one map file's text.
function parseMap(text) {
  const users = (JSON.parse(text) || {}).users;
  const pairs = [];
  for (const entry of Array.isArray(users) ? users : []) {
    if (!entry || typeof entry !== 'object') continue;
    const n8n = String(entry.n8n || '').trim();
    const names = asList(entry.authentik);
    const groups = asList(entry.groups);
    if (n8n && (names.length || groups.length)) pairs.push({ n8n, authentik: names, groups });
  }
  return pairs;
}

//: The n8n account the office declared for this identity — names before groups, `people` never (Plane's rule).
function declaredAccount(pairs, identity, groupsCount) {
  const groups = new Set(String(identity.groups || '').split('|').map((g) => g.trim()).filter(Boolean));
  if (groups.has(INVITED)) return '';
  // Names are compared exactly, as the office's gates compare them — never by case (DGO-3333).
  const claimed = new Set(['username', 'email', 'uid']
    .map((k) => String(identity[k] || '').trim()).filter(Boolean));
  for (const pair of pairs) {
    if (pair.authentik.some((n) => claimed.has(n))) return pair.n8n;
  }
  if (groupsCount) {
    for (const pair of pairs) {
      if (pair.groups.some((g) => groups.has(g))) return pair.n8n;
    }
  }
  return '';
}

//: Is this `dgo_link` row the link with `office`? The signer's own rule (link-proxy.py `names_office`).
function namesOffice(row, office) {
  const id = String((row && row.id) || '').toLowerCase();
  if (id === `dgo_link-${office}`) return true;
  const hint = String((row && row.account_hint) || '').toLowerCase().split(' ')[0];
  return hint.includes('->') ? hint.split('->').includes(office) : false;
}

//: The middleware, given n8n's services (`deps`) — built apart from n8n so the tests can hand it stand-ins.
function build(deps, cfg = settings(), restEndpoint = 'rest') {
  const loginPath = `/${restEndpoint}/login`;
  const secrets = new Map();                     // office -> [read at, token]
  let mapCache = null;                           // [stamp, pairs]

  const log = (level, message) => {
    try { deps.log(level, message); } catch { /* a sign-in helper never breaks a request */ }
  };

  function mapping() {
    let info;
    try { info = fs.statSync(cfg.mapFile); } catch { return []; }
    const stamp = `${info.mtimeMs}:${info.size}`;
    if (mapCache && mapCache[0] === stamp) return mapCache[1];
    let pairs = [];
    try { pairs = parseMap(fs.readFileSync(cfg.mapFile, 'utf8')); } catch { return []; }
    mapCache = [stamp, pairs];
    return pairs;
  }

  async function getJson(url) {
    const answer = await fetch(url, { signal: AbortSignal.timeout(cfg.timeoutMs) });
    if (!answer.ok) throw new Error(`HTTP ${answer.status} from ${url.split('?')[0]}`);
    return (await answer.json()) || {};
  }

  async function linkSecret(office) {
    office = String(office || '').trim().toLowerCase();
    if (!OFFICE_RE.test(office)) return '';
    const now = Date.now() / 1000;
    const hit = secrets.get(office);
    if (hit && now - hit[0] < SIG_TTL) return hit[1];
    let token = '';
    try {
      const rows = (await getJson(`${cfg.connections}/api/instances?protocol=${VAULT_PROTOCOL}`)).instances || [];
      for (const row of rows) {
        const id = String((row && row.id) || '');
        // an agent's credential handed over by a linked office is not the pair's secret (DGO-1127)
        if (id.startsWith('dgo_link-serve-') && id.endsWith('-agent')) continue;
        if (!namesOffice(row, office)) continue;
        const body = await getJson(`${cfg.connections}/api/instances/${encodeURIComponent(id)}/secret`);
        token = String(((body.secret || {}).token) || '');
        if (token) break;
      }
    } catch (err) {
      log('warn', `office identity: the link secret for ${office} could not be read (${err.message})`);
      token = '';
    }
    if (!secrets.has(office) && secrets.size >= SECRETS_MAX) secrets.delete(secrets.keys().next().value);
    secrets.set(office, [now, token]);
    return token;
  }

  //: {office, user} when this request crossed a link whose door PROVED it — else null.
  async function doorIdentity(req) {
    const claim = String(firstValue(req.headers[DOOR_HEADER]) || '').trim();
    if (!claim) return null;
    const parts = claim.split(/\s+/);
    if (parts.length !== 5 || parts[0] !== SIG_VERSION) {
      log('warn', 'office identity: a malformed link signature was ignored');
      return null;
    }
    const [, office, user, ts, mac] = parts;
    if (!OFFICE_RE.test(office.toLowerCase()) || !user || !/^\d{1,12}$/.test(ts)) return null;
    if (Math.abs(Date.now() / 1000 - Number(ts)) > SIG_WINDOW) {
      log('warn', `office identity: a link signature from ${office} was stale (${ts}) — ignored`);
      return null;
    }
    const secret = await linkSecret(office);
    if (!secret) {
      log('warn', `office identity: no secret here for the office ${office} — its signature cannot be checked, `
        + "and n8n's own sign-in stands");
      return null;
    }
    const want = crypto.createHmac('sha256', secret)
      .update(`${SIG_VERSION}\n${office}\n${user}\n${Number(ts)}`).digest('hex');
    if (!sameText(want, mac)) {
      log('warn', `office identity: a link signature claiming ${office}/${user} did not verify — refused`);
      return null;
    }
    return { office, user };
  }

  //: Ask the office's own identity provider about this browser's own cookies. null = not signed in.
  async function whoIsThis(req, cookies) {
    let answer;
    try {
      answer = await fetch(cfg.outpost, {
        headers: {
          Cookie: cookies.map(([k, v]) => `${k}=${v}`).join('; '),
          'X-Forwarded-Host': String(firstValue(req.headers.host) || ''),
          'X-Forwarded-Proto': String(firstValue(req.headers['x-forwarded-proto']) || 'http').split(',')[0].trim(),
          'X-Forwarded-Uri': req.originalUrl || req.url || '/',
        },
        redirect: 'manual',                      // a 302 IS the answer: «not signed in» — never follow it
        signal: AbortSignal.timeout(cfg.timeoutMs),
      });
    } catch (err) {
      log('warn', `office identity: the provider could not be asked (${err.message})`);
      return null;
    }
    answer.body?.cancel().catch(() => {});
    if (answer.status < 200 || answer.status > 299) return null;
    const h = answer.headers;
    const identity = {
      username: h.get('x-authentik-username') || '',
      email: h.get('x-authentik-email') || '',
      uid: h.get('x-authentik-uid') || '',
      groups: h.get('x-authentik-groups') || '',
    };
    return identity.username || identity.email ? identity : null;
  }

  async function findAccount(account) {
    const repo = deps.userRepository;
    if (account.toLowerCase() === 'owner') {
      return repo.findOne({ where: { role: { slug: OWNER_ROLE } }, relations: ['role'] });
    }
    return repo.findOne({ where: { email: account.toLowerCase() }, relations: ['role'] });
  }

  //: The n8n `email` of the office account `uid` — a digest, so every uid is a fixed-length, valid address the
  //: identity service never answered for anyone else (Plane's rule: never an e-mail the person can change).
  function ownEmail(uid, host) {
    const digest = crypto.createHash('sha256').update(String(uid)).digest('hex').slice(0, 40);
    return `${OWN_PREFIX}${digest}@${host || 'n8n.office.local'}`;
  }

  //: The office account's OWN n8n user — found by its name or made now (an active member with no usable password:
  //: the office's sign-in is the door, n8n's own form stays locked) — or null, with the reason logged, when the
  //: provider answered no uid/username, the address already belongs to another n8n account, or the user this path
  //: made was deactivated or invited (its password is unset). DGO-3333, msg 4823.
  async function ownAccount(req, identity) {
    const uid = String(identity.uid || '').trim();
    const who = String(identity.username || identity.email || '').trim();
    if (!uid || !who) {
      log('info', `office identity: ${who || 'an account'} has no uid or username at the office's identity service — `
        + "n8n's own form stands");
      return null;
    }
    const host = String(firstValue(req.headers.host) || '').split(':')[0].trim().toLowerCase() || 'n8n.office.local';
    const email = ownEmail(uid, host);
    const repo = deps.userRepository;
    const found = await repo.findOne({ where: { email }, relations: ['role'] });
    if (found) {
      if (found.disabled) {
        log('info', `office identity: ${who}'s own n8n account is deactivated — n8n's own form stands`);
        return null;
      }
      return found;
    }
    if (typeof repo.createUserWithProject !== 'function') {
      log('warn', "office identity: this n8n has no way to make an account (UserRepository.createUserWithProject) — "
        + "n8n's own form stands");
      return null;
    }
    const name = who;
    const made = await repo.createUserWithProject({
      email, firstName: name.slice(0, 32), lastName: '', role: { slug: MEMBER_ROLE }, disabled: false,
    });
    const user = (made && (made.user || made)) || null;
    if (!user) return null;
    log('info', `office identity: made ${email}, ${who}'s own n8n account`);
    return user;
  }

  //: Would n8n itself accept this cookie on this very request? (its own check: revoked, user, hash, browser)
  async function accepted(token, browserId) {
    try {
      await deps.authService.authenticateUserBasedOnToken(token, 'GET', loginPath, browserId);
      return true;
    } catch {
      return false;
    }
  }

  //: Issue n8n's own cookie for `user` and put that same cookie on this request, so the answer it is about to
  //: give (the editor's «who am I?») IS the person and the editor opens instead of the «Sign in» page.
  function finish(req, res, user, source, browserId) {
    deps.authService.issueCookie(res, user, false, browserId);
    const lines = [].concat(res.getHeader('Set-Cookie') || []).map(String).reverse();
    const line = lines.find((l) => l.startsWith(`${AUTH_COOKIE}=`));
    if (!line) return false;
    const token = decodeURIComponent(line.split(';')[0].slice(AUTH_COOKIE.length + 1));
    req.headers.cookie = withCookie(req.headers.cookie, AUTH_COOKIE, token);
    log('info', `office identity: signed in ${user.email} (${source})`);
    return true;
  }

  //: Sign in the n8n account the office declared for this identity — or, when nothing is declared for this person,
  //: their OWN n8n account (made on first open, DGO-3333 msg 4823: every account of the office is an account of
  //: every app with profiles). n8n's own form stands only when neither can be had (§MFA off, the account exists).
  async function enter(req, res, pairs, identity, source, browserId) {
    const who = identity.username || identity.email;
    const account = declaredAccount(pairs, identity, cfg.groupsCount);
    if (!account) {
      const user = await ownAccount(req, identity);
      if (!user) return false;
      if (user.mfaEnabled || await deps.mfaService.isMFAEnforced()) {
        log('info', `office identity: ${user.email} signs in with n8n's MFA — n8n's own form stands`);
        return false;
      }
      return finish(req, res, user, `${source} — own account`, browserId);
    }
    const user = await findAccount(account);
    if (!user || user.disabled || !user.email || !user.password) {
      log('warn', `office identity: the declared account ${account} has no n8n user that is set up`);
      return false;
    }
    if (user.mfaEnabled || await deps.mfaService.isMFAEnforced()) {
      log('info', `office identity: ${user.email} signs in with n8n's MFA — n8n's own form stands`);
      return false;
    }
    return finish(req, res, user, source, browserId);
  }

  async function identify(req, res) {
    if (req.method !== 'GET' || String(req.url || '').split('?')[0] !== loginPath) return;
    const browserId = String(firstValue(req.headers['browser-id']) || '');
    if (!browserId) return;                      // never an unbound session
    const pairs = mapping();
    if (!pairs.length) return;                   // nothing declared: n8n's own sign-in is the door
    const cookies = parseCookies(req.headers.cookie);
    const office = cookies.filter(([k]) => COOKIE_PREFIX.some((p) => k.toLowerCase().startsWith(p)));
    if (!office.length && !req.headers[DOOR_HEADER]) return;
    // n8n's MFA enforced for everyone: its own form and its second factor are the door. (n8n's own check of a
    // session, below, would also refuse every session that did not use MFA — so nothing past here may run.)
    if (await deps.mfaService.isMFAEnforced()) return;
    const current = cookies.find(([k]) => k === AUTH_COOKIE);
    if (current && await accepted(decodeURIComponent(current[1]), browserId)) return;
    const door = await doorIdentity(req);
    if (door) {
      await enter(req, res, pairs, { username: door.user }, `the ${door.office} link's door`, browserId);
      return;
    }
    if (!office.length) return;
    const identity = await whoIsThis(req, office);
    if (!identity) return;
    await enter(req, res, pairs, identity, `the office's own ${identity.username || identity.email}`, browserId);
  }

  return function officeIdentity(req, res, next) {
    let called = false;
    const go = () => {
      if (!called) {
        called = true;
        next();
      }
    };
    identify(req, res).then(go, (err) => {
      log('warn', `office identity: skipped (${err && err.name}: ${err && err.message})`);
      go();
    });
  };
}

//: The office's main account is n8n's owner from n8n's own start (DGO-3333, msg 4696). An n8n whose owner was never
//: set up shows whoever opens it n8n's «Set up owner account» form, and the office's sign-in has no owner to open:
//: `dgo n8n push` was the only hand that set one up, so an office that never ran it (EXW, measured 2026-12-14) opened
//: n8n on that form. The owner is the account .env declares (N8N_OWNER_*, the ones the push uses), set up through
//: n8n's own OwnershipService — and only when n8n has none: an owner that exists is never touched. (n8n's own
//: N8N_INSTANCE_OWNER_MANAGED_BY_ENV overwrites the owner at every start, from a bcrypt hash .env does not hold.)
async function ownerFromOffice(deps, env = process.env) {
  if (await deps.ownershipService.hasInstanceOwner()) return 'exists';
  const email = String(env.N8N_OWNER_EMAIL || '').trim();
  const password = String(env.N8N_OWNER_PASSWORD || '');
  if (!email || !password) {
    deps.log('warn', 'office identity: n8n has no owner and the office declares none '
      + "(N8N_OWNER_EMAIL, N8N_OWNER_PASSWORD) — n8n's setup form stands");
    return 'undeclared';
  }
  const payload = {
    email,
    password,
    firstName: String(env.N8N_OWNER_FIRSTNAME || '').trim() || 'Admin',
    lastName: String(env.N8N_OWNER_LASTNAME || '').trim() || 'User',
  };
  // n8n's own form checks these (OwnerSetupRequestDto, on the REST route — the service does not): a placeholder
  // like CHANGE_ME is refused here as it would be there, with n8n's reason and never the value.
  const checked = deps.validate(payload);
  if (!checked.success) {
    deps.log('warn', "office identity: n8n's owner was not set up — the declared N8N_OWNER_* fail n8n's own check ("
      + `${checked.error.issues.map((i) => `${i.path.join('.')}: ${i.message}`).join('; ')}) — n8n's setup form stands`);
    return 'refused';
  }
  await deps.ownershipService.setupOwner(payload);
  deps.log('info', `office identity: the office's main account ${email.toLowerCase()} is n8n's owner (set up at start)`);
  return 'set-up';
}

//: At the FRONT of the stack: n8n.ready runs after every route is mounted (express 5: `app.router.stack`). The
//: new layer is taken by POSITION, never looked up by its handle: an instrumentation (Sentry's express integration,
//: when n8n traces) wraps each layer's handle, and a lookup would miss it and leave this at the END, behind the
//: /rest/login route, silently. Anything but exactly one new layer is refused, and `ready` says so.
function install(app, middleware) {
  const stack = app.router.stack;
  const before = stack.length;
  app.use(middleware);
  if (stack.length !== before + 1) throw new Error(`app.use added ${stack.length - before} layer(s), not one`);
  stack.unshift(stack.pop());
}

async function ready(server) {
  try {
    // n8n's own module instances — the same DI Container its server uses — resolved from n8n's own tree.
    const n8n = createRequire(path.join(N8N_ROOT, 'package.json'));
    const { Container } = n8n('@n8n/di');
    const { Logger } = n8n('@n8n/backend-common');
    const { UserRepository } = n8n('@n8n/db');
    const { AuthService } = n8n('./dist/auth/auth.service');
    const { MfaService } = n8n('./dist/mfa/mfa.service');
    const logger = Container.get(Logger);
    const cfg = settings();
    install(server.app, build({
      authService: Container.get(AuthService),
      userRepository: Container.get(UserRepository),
      mfaService: Container.get(MfaService),
      log: (level, message) => logger[level](message),
    }, cfg, server.restEndpoint || 'rest'));
    logger.info(`office identity: installed — asks ${cfg.outpost}, declared in ${cfg.mapFile}`);
  } catch (err) {
    console.error(`office identity: not installed, n8n's own sign-in stands (${err && err.message})`);
  }
  try {
    const n8n = createRequire(path.join(N8N_ROOT, 'package.json'));
    const { Container } = n8n('@n8n/di');
    const { Logger } = n8n('@n8n/backend-common');
    const { OwnershipService } = n8n('./dist/services/ownership.service');
    const { OwnerSetupRequestDto } = n8n('@n8n/api-types');
    const logger = Container.get(Logger);
    await ownerFromOffice({
      ownershipService: Container.get(OwnershipService),
      validate: (payload) => OwnerSetupRequestDto.safeParse(payload),
      log: (level, message) => logger[level](message),
    });
  } catch (err) {
    console.error(`office identity: the owner was not set up at start (${err && err.message})`);
  }
}

module.exports = { n8n: { ready: [ready] } };
// For the tests only, and NOT enumerable: n8n's loader registers every enumerable key of this object as a hook
// group and spreads each of its values — one more plain key here and n8n would not start.
Object.defineProperty(module.exports, 'internals', {
  value: { build, install, settings, parseMap, declaredAccount, namesOffice, parseCookies, withCookie, ownerFromOffice,
    PROVIDERS },
  enumerable: false,
});
