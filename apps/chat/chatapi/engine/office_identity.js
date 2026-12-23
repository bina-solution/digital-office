/**
 * office_identity.js — every account of the office that opens chat is ITS OWN chat profile (DGO-3484, msg 4823).
 *
 * The owner: «כל לשכה חדשה, וכל חשבון חדש תמיד מקבל חשבונות בכל היישומים שצריך ושאף פעם לא נצטרך לעשות את זה
 * ידנית». The contract every app with profiles builds against is context/dgo/office-accounts.md; Plane
 * (apps/project-pln/office_identity.py), n8n (apps/n8n/office-identity/) and mail (apps/mail/mailview/office_identity.py)
 * do it the same way. Before this file, a person who came through the office's sign-in acted as whatever the
 * switcher last selected (`active.json`, ONE binding for the whole deployment) — the main admin profile on a fresh
 * office — so every account of the office was the admin, and the only way to be someone else was a profile an admin
 * made by hand and a key typed in.
 *
 * WHO IS ASKING. Only what the office's edge wrote: `X-authentik-username` / `-uid` / `-groups` / `-name` /
 * `-email`, believed only when the TCP peer is traefik (forward-auth's `authResponseHeaders` delete and re-set
 * every one of them) or the console (its `/a/chat/` door forwards them only when traefik or a link's door wrote them,
 * platform-base/console/app.py `_drop_unproved_signin`) — by container name, the hop list edge_caller.js already
 * keeps. Never the link's doors (dgo-net, dgo-link) directly: they write a MAPPED username of this office and nothing
 * else, so any uid beside it is another office's. A linked person who reaches chat through the console arrives the
 * same way, a mapped name and no uid: the main account when that name is declared, and refused otherwise (no uid, no
 * own profile). From anywhere else the bridge does not act and the caller check decides, exactly as before this
 * file — while CHAT_CALLER_MODE is `warn` that is the binding, so the person hops are the one way to be someone.
 * Chat's own request carries the identity because chat's whole host stands behind the office's sign-in (`auth: sso`),
 * so — unlike n8n and wb-cpq, whose doors ask forward-auth about the browser's cookie — there is nothing to ask: the
 * edge already asked, on this very request.
 *
 * WHO THEY ARE HERE. DECLARED for the main account only (office-identity.json beside this file): an office user (its
 * sign-in name or uid, never its e-mail), or a group on a forward-auth office, keeps the main account's session path
 * — the switcher, the binding, the main admin profile when nothing is bound — exactly as before this file. That is how every bridge treats the office's
 * admins today («כשהכל מרוכז בתור התחלה בחשבון הראשי»). Names before groups. The invited group `people` never maps.
 * ANYONE ELSE — `people` always — is their OWN profile, `dgo-own-<sha256(uid)[:40]>`: keyed by the identity service's
 * uid, never by an e-mail a person can change at forward-auth with no proof. It is made the first time they arrive,
 * with its credential and relay identity in the vault exactly as bootstrap.js makes a declared one, an ordinary
 * member (not an admin), and every request of theirs acts as it with no key typed:
 *   - a connection they name must be their own (another profile, WhatsApp, Telegram: 403);
 *   - the admin-only routes (accounts management, bots, connections) refuse them, as they refuse a non-admin's key;
 *   - the connection bar lists their own profile alone, and selecting is selecting it — the deployment's binding is
 *     the main account's switcher and they never move it.
 *
 * MADE ONCE, NEVER PUT BACK. A profile this path made is written to its ledger (CHAT_STATE_DIR/office-profiles.json).
 * Suspended by an admin: refused, never restored. Deleted by an admin (the ledger has it, the table does not): refused,
 * never made again. A profile it could not finish (the vault did not take its credential) is undone — row and vault
 * instance — and made again on the next arrival: nobody ever acted as it. So is one chat stopped in the middle of (a
 * row with no vault instance that the ledger never recorded), found on the next arrival.
 *
 * A PERSON IS NEVER THE ADMIN BY THIS FILE. When the bridge knows who someone is and cannot give them their own
 * profile (suspended, removed, the store or the vault down, no uid), the request is REFUSED with the reason — never
 * answered as the binding, which would make them the main account. When the bridge has nothing to go on (no proven
 * person — a peer that is not a person hop, or the hops' names not yet resolved — or no readable declaration), chat
 * goes on exactly as without this file.
 *
 * Tests: node apps/chat/tests/test_office_identity.mjs
 */
'use strict';

const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const { AuthError } = require('./auth');
const edgeCaller = require('../../src/api/middleware/edge_caller');

//: The prefix of a profile this path makes; a digest of the uid follows, so every uid is a fixed-length valid id
//: (profiles.js ID_RE) that no declared profile can collide with.
const OWN_PREFIX = 'dgo-own-';
//: The group of a person the owner invited (platform-base/forward-auth/invite.go): never the main account.
const INVITED = 'people';
//: The hops whose identity headers name a person OF THIS OFFICE — not the link's doors (see WHO IS ASKING).
const PERSON_HOPS = ['traefik', 'console'];
const LEDGER_FILE = 'office-profiles.json';
const MEMO = Symbol('office identity');

function settings(env = process.env) {
  return {
    // a group is an identity only on forward-auth, whose `admins` is the office's /setup owner (DGO-1982)
    groupsCount: String(env.DGO_IDENTITY || '').trim() === 'forward-auth',
    mapFile: env.OFFICE_IDENTITY_MAP || path.join(__dirname, 'office-identity.json'),
    ledgerFile: path.join(env.CHAT_STATE_DIR || '/data', LEDGER_FILE),
    deployment: env.DEPLOYMENT_NAME || 'bina-deployment',
  };
}

function asList(value) {
  return (typeof value === 'string' ? [value] : Array.isArray(value) ? value : [])
    .map((v) => String(v).trim()).filter(Boolean);
}

/** The declared office-identity → chat-profile pairs of one map file's text. */
function parseMap(text) {
  const users = (JSON.parse(text) || {}).users;
  const pairs = [];
  for (const entry of Array.isArray(users) ? users : []) {
    if (!entry || typeof entry !== 'object') continue;
    const chat = String(entry.chat || '').trim().toLowerCase();
    const names = asList(entry.office);
    const groups = asList(entry.groups);
    if (chat && (names.length || groups.length)) pairs.push({ chat, office: names, groups });
  }
  return pairs;
}

/** The main profile the office declared for this identity — names before groups, `people` never. */
function declaredAccount(pairs, identity, groupsCount) {
  const groups = new Set(String(identity.groups || '').split('|').map((g) => g.trim()).filter(Boolean));
  if (groups.has(INVITED)) return '';
  // compared exactly, as the office's gates compare them — never by case (DGO-3333). The sign-in name and the uid,
  // never the e-mail: a person can change it at forward-auth with no proof, and would become the main account.
  const claimed = new Set(['username', 'uid'].map((k) => String(identity[k] || '').trim()).filter(Boolean));
  for (const pair of pairs) {
    if (pair.office.some((n) => claimed.has(n))) return pair.chat;
  }
  if (groupsCount) {
    for (const pair of pairs) {
      if (pair.groups.some((g) => groups.has(g))) return pair.chat;
    }
  }
  return '';
}

/** The profile id of the office account `uid`. */
function ownProfileId(uid) {
  return OWN_PREFIX + crypto.createHash('sha256').update(String(uid), 'utf8').digest('hex').slice(0, 40);
}

function headerOf(req, name) {
  const v = (req.headers || {})[name];
  return String(Array.isArray(v) ? v[0] : v || '').trim();
}

/** forward-auth writes a header as UTF-8 and node hands it over as latin-1: a Hebrew name is re-read as UTF-8 (the
 *  console's repair, DGO-2833). A value that is not UTF-8 stays as it came. */
function utf8(value) {
  const s = String(value || '');
  if (!/[\u0080-\u00ff]/.test(s)) return s;
  const d = Buffer.from(s, 'latin1').toString('utf8');
  return d.includes('\uFFFD') ? s : d;
}

/** The identity the edge wrote on this request — not yet believed (see `build().person`). */
function claimedPerson(req) {
  const username = utf8(headerOf(req, 'x-authentik-username'));
  if (!username) return null;
  return {
    username,
    uid: headerOf(req, 'x-authentik-uid'),
    email: utf8(headerOf(req, 'x-authentik-email')),
    name: utf8(headerOf(req, 'x-authentik-name')),
    groups: headerOf(req, 'x-authentik-groups'),
  };
}

/** One row of the connection bar for a person's own profile — the shape GET /api/accounts answers for every row. */
function ownAccountRow(profile, activeBot = null) {
  return {
    id: profile.instance_id,
    provider: 'local',
    label: profile.display_name || profile.id,
    identity: profile.id,
    color: 'var(--muted)',
    builtin: false,
    status: profile.status === 'active' ? 'ok' : profile.status,
    reason: '',
    activeBot,
  };
}

/**
 * The bridge, given chat's own pieces (`profiles` = engine/profiles.js's store, `cc` = connections_client) — built
 * apart from them so the tests can hand it stand-ins. `answer(req)` is the one question every route asks:
 *   null                    the bridge does not act: chat goes on exactly as without it
 *   {main: <profile id>}    a declared account: the main account's session path
 *   {own: <profile>}        the person's own profile (active, with its vault instance)
 * and throws AuthError (403/503) to refuse a person it knows and cannot answer for.
 */
function build({ profiles, cc, cfg = settings(), hops = null, log = console } = {}) {
  const personHops = hops || edgeCaller.hopsResolver({ deployment: cfg.deployment, names: PERSON_HOPS });
  const making = new Map();                       // profile id → the promise making it (one per id at a time)
  let mapCache = null;                            // [stamp, pairs | null]
  let ledger = null;                              // { version, profiles: {id: {made_at}} }
  const said = new Set();

  const warnOnce = (key, message) => {
    if (said.has(key)) return;
    if (said.size > 500) said.clear();
    said.add(key);
    try { log.warn(`office identity: ${message}`); } catch { /* a sign-in helper never breaks a request */ }
  };
  const info = (message) => { try { log.info(`office identity: ${message}`); } catch { /* as above */ } };

  /** The declared pairs, or null when there is no readable declaration — then the bridge does not act at all. */
  function mapping() {
    let stat;
    try { stat = fs.statSync(cfg.mapFile); } catch {
      warnOnce('map:missing', `no declaration at ${cfg.mapFile} — the bridge does not act, chat goes on as before`);
      return null;
    }
    const stamp = `${stat.mtimeMs}:${stat.size}`;
    if (mapCache && mapCache[0] === stamp) return mapCache[1];
    let pairs = null;
    try { pairs = parseMap(fs.readFileSync(cfg.mapFile, 'utf8')); } catch (e) {
      warnOnce(`map:${stamp}`, `the declaration ${cfg.mapFile} cannot be read (${e.message}) — the bridge does not act`);
    }
    mapCache = [stamp, pairs];
    return pairs;
  }

  function readLedger() {
    if (ledger) return ledger;
    try {
      const raw = JSON.parse(fs.readFileSync(cfg.ledgerFile, 'utf8'));
      ledger = { version: 1, profiles: (raw && typeof raw.profiles === 'object' && raw.profiles) || {} };
    } catch (e) {
      if (e && e.code !== 'ENOENT') warnOnce('ledger:read', `the ledger ${cfg.ledgerFile} cannot be read (${e.message})`);
      ledger = { version: 1, profiles: {} };
    }
    return ledger;
  }

  /** Record a profile this path made. Atomic, like bootstrap.js's ledger. A failure is logged and the person is still
   *  answered: the ledger only guards against making a REMOVED profile again. */
  function remember(id) {
    const l = readLedger();
    if (l.profiles[id]) return;
    l.profiles[id] = { made_at: new Date().toISOString() };
    try {
      fs.mkdirSync(path.dirname(cfg.ledgerFile), { recursive: true });
      const tmp = `${cfg.ledgerFile}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(l, null, 2), 'utf8');
      fs.renameSync(tmp, cfg.ledgerFile);
    } catch (e) {
      warnOnce(`ledger:write:${id}`, `the ledger ${cfg.ledgerFile} cannot be written (${e.message}) — ${id} is answered, `
        + 'but a removal of it would not be remembered');
    }
  }

  /** The person this request is, when the edge wrote it — else null. */
  async function person(req) {
    const who = claimedPerson(req);
    if (!who) return null;
    const peer = edgeCaller.peerOf(req);
    if (!(await personHops()).has(peer)) return null;   // not the edge: the caller check decides, as before
    return who;
  }

  /** Make the person's own profile: the row, its credential and relay identity, its vault instance. */
  async function make(id, who) {
    let made;
    try {
      made = await profiles.create({ id, display_name: who.name || who.username, is_admin: false });
    } catch (e) {
      if (e && e.status === 409) return profiles.get(id);   // made meanwhile: the caller judges what it found
      throw e;
    }
    const { profile, key, nsec } = made;
    let iid = null;
    try {
      const created = await cc.createInstance(cc.LOCAL_PROTOCOL, profile.display_name,
        { profile_id: profile.id, api_key: key, nsec, pubkey: profile.pubkey }, profile.id);
      iid = created && created.id;
      if (!iid) throw new Error('connections returned no instance id');
      return await profiles.setInstance(profile.id, iid);
    } catch (e) {
      // A profile whose credential the vault does not hold is nobody yet: undone, and made again next time.
      await Promise.resolve().then(() => profiles.remove(profile.id))
        .catch((err) => warnOnce(`undo:${id}`, `${id} could not be undone (${err.message})`));
      if (iid) {
        await Promise.resolve().then(() => cc.deleteInstance(iid))
          .catch((err) => warnOnce(`undo-vault:${iid}`, `the vault instance ${iid} could not be undone (${err.message})`));
      }
      throw new AuthError(`הפרופיל שלך בצ׳אט לא נוצר עכשיו (${e.message}) — נסה שוב בעוד דקה`, 503);
    }
  }

  async function decide(req) {
    const who = await person(req);
    if (!who) return null;
    const pairs = mapping();
    if (!pairs) return null;
    const main = declaredAccount(pairs, who, cfg.groupsCount);
    if (main) return { main, who };
    if (!who.uid) {
      throw new AuthError(`לחשבון «${who.username}» אין מזהה (uid) בשירות הזהויות של הלשכה, ולכן אין לו פרופיל בצ׳אט`, 403);
    }
    const id = ownProfileId(who.uid);
    let p = await profiles.get(id);
    // being made right now by another request of theirs (a first page asks several routes at once): wait for it
    if (p && !p.instance_id && making.has(id)) p = await making.get(id);
    if (p && !p.instance_id && !making.has(id) && !readLedger().profiles[id]) {
      // HALF MADE: the row is there, its vault instance is not, nothing of this process is making it, and it was never
      // answered (the ledger remembers only a finished one) — chat stopped between the two, or an undo failed. Nobody
      // ever acted as it and its key was never kept, so it is undone and made again, as an unfinished make is.
      try {
        await profiles.remove(id);
      } catch (e) {
        throw new AuthError(`הפרופיל שלך בצ׳אט לא הושלם, ולא ניתן לתקן אותו עכשיו (${e.message}) — נסה שוב בעוד דקה`, 503);
      }
      warnOnce(`half:${id}`, `${id} was half made (no vault instance, never answered) — undone and made again`);
      p = null;
    }
    if (!p) {
      if (readLedger().profiles[id]) {
        throw new AuthError(`הפרופיל שלך בצ׳אט הוסר בידי מנהל הלשכה, והוא לא נוצר מחדש`, 403);
      }
      if (!making.has(id)) {
        making.set(id, make(id, who).finally(() => making.delete(id)));
      }
      p = await making.get(id);
      if (p && p.instance_id) info(`made ${id}, ${who.username}'s own chat profile`);
    }
    if (!p) throw new AuthError('הפרופיל שלך בצ׳אט עוד בהכנה — נסה שוב בעוד רגע', 503);
    if (p.status !== 'active') {
      throw new AuthError(`הפרופיל שלך בצ׳אט, «${p.display_name}», מושהה בידי מנהל הלשכה`, 403);
    }
    if (!p.instance_id) throw new AuthError('הפרופיל שלך בצ׳אט עוד בהכנה — נסה שוב בעוד רגע', 503);
    remember(id);
    return { own: p, who };
  }

  /** The bridge's answer for this request (asked once per request, whatever number of routes ask). */
  function answer(req) {
    if (!req[MEMO]) {
      req[MEMO] = decide(req).catch((e) => {
        if (e instanceof AuthError) throw e;
        throw new AuthError(`לא ניתן לזהות את הפרופיל שלך בצ׳אט כרגע (${e.message})`, 503);
      });
    }
    return req[MEMO];
  }

  return { answer, person, mapping };
}

module.exports = {
  build, settings, parseMap, declaredAccount, ownProfileId, claimedPerson, ownAccountRow, utf8,
  OWN_PREFIX, INVITED, PERSON_HOPS, LEDGER_FILE,
};
