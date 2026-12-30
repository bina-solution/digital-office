// apps/bina-claude/adapter/signin-watch.mjs — a sign-in that is lost is never silent (DGO-1684).
//
// Bina Claude has ONE sign-in: the official desktop app's (there is no terminal). It can end without a word —
// claude.ai retires an old session, a store does not survive a recreate — and the office's Claude stops
// working. This asks once a minute. When it WAS signed in and reads signed out twice in a row (a store read
// mid-write is not a sign-out), it posts a notice to the office's notifications app at level `error` — the
// owner's phone rings — with the step that signs it in again and the tile's link. Signed in again, the
// notice is marked read. An app that was never signed in raises nothing: on a new office that is the
// setup's step, not news. What was seen is kept in the app's state folder, so a restart of the adapter
// neither forgets a sign-in nor rings twice. Presence only: no credential's value is ever read out.
import fs from "node:fs";
import path from "node:path";
import { APP_ID, OFFICE, TILE } from "./identity.mjs";

const MISSES = 2;

/** The desktop app (its HOME): {state: true | false | null, why}. Its claude.ai session cookie on disk is a sign-in.
 *  The cookie's ABSENCE is not a sign-out by itself: measured on Exampleu 2026-11-09, the running app took the
 *  cookie off the disk (18:59 and 19:03) while it stayed signed in and its sessions answered — and a watcher
 *  that read that as «signed out» rang the owner's phone twice for nothing (DGO-1684). What the app records
 *  at its own start is the fact: `[startup-sign-in] state: { sign_in_cookie_present: … }` in its main.log.
 *  So no cookie is «signed out» only when the app STARTED without one; after a start with one, it is
 *  «unknown» — still signed in now, signed out at its next start if the cookie does not come back. */
export function desktopSignIn(home) {
  const dir = path.join(home, ".config", "Claude");
  let raw;
  try { raw = fs.readFileSync(path.join(dir, "Cookies"), { encoding: "latin1" }); }
  catch (e) {
    return e.code === "ENOENT" ? { state: false, why: `the app has no cookie store yet — open «${TILE}» in the console and sign in` }
      : { state: null, why: "the app's cookie store could not be read" };
  }
  if (raw.includes("sessionKey")) return { state: true, why: "the app holds its claude.ai session cookie" };
  let log = "";
  try { log = fs.readFileSync(path.join(dir, "logs", "main.log"), "utf8"); } catch { /* no log: unknown */ }
  const at = log.lastIndexOf("[startup-sign-in] state: {");
  const m = at < 0 ? null : /sign_in_cookie_present:\s*(true|false)/.exec(log.slice(at, at + 600));
  if (m && m[1] === "false") return { state: false, why: `the app started without a sign-in — open «${TILE}» in the console and sign in` };
  // claude.ai refusing to renew the sign-in after that start is a sign-out, whatever the start said (hooks/signed-in).
  if (m && log.indexOf("session_stale_relogin", at) >= 0) {
    return { state: false, why: `claude.ai refused to renew the sign-in (session_stale_relogin) — open «${TILE}» in the console and sign in` };
  }
  if (m) return { state: null, why: "the app started signed in; its session cookie has since left the disk — it works now, and a restart would ask for the sign-in again" };
  return { state: null, why: "no session cookie on disk, and the app's own start record is not in its log" };
}

// A SIGN-IN IS NOT A TOKEN (DGO-3572). Examplex, 2026-12-17: the new account's session cookie was on disk, so the door
// said «signed in» and its health «ok», while Anthropic refused every token the app asked for that account
// («authorize returned 400 … code=missing_client_attestation», 48 times in four minutes) and every conversation died
// at its start («Cannot start session local_…: OAuthError (missing_client_attestation …)»); the phone said «handing
// over to Claude…» with nothing behind it. Whether the account HAS a token is what the app last wrote about it:
//   refused   Anthropic's own answer, a 4xx with its code: «oauth failed: authorize returned 400 <json … code=<code>»,
//             and «Cannot start session local_…: OAuthError (<code> status=400 …». Not the app's «fresh exchange
//             failed (<code>)» alone: it also says `not_logged_in` around a sign-in (15 times on the HP, which works),
//             and `approval_needed` on its way through claude.ai (Examplex 10:43:11) — neither a refusal of the account
//   held      «[oauth-v2] using cached token» answering a lookup of the INFERENCE token (`user:inference` in the
//             lookup line before it) — the sign-in's own profile token answers «using cached token» too, while the
//             conversations' token is refused (10:43:13 there), so that one is not counted; a lookup the app answered
//             «nothing usable is held» is answered, and no later «using cached» is its
//   started   «Starting local session local_…»: the app began a conversation, so the account is served whatever its
//             everyday token was told, and from then an «authorize returned 4xx» alone says nothing new; a start the
//             app refused still does. The HP, 2026-12-27 (DGO-4435): «everyday credential unavailable
//             (session_stale_relogin); trying a held Remote Control credential» and a start, five times after the last
//             «authorize returned 400» of 15:34:03, while health said «refused» for hours
// The last of these wins: the app's first tries after a start may be refused and a later one passes (19.28495.1 on
// Examplex: refused at 10:43:06, passed at 10:43:34). Each start of the app (its «[startup-sign-in] state:») and each
// sign-in or sign-out in it («Login-state transition (…), clearing oauth cache») begins with nothing said: an app
// updated or signed in again is not judged by its last run, nor one account by the one before. The tokens are never
// read; these are the app's own log lines.
const AUTHORIZE_REFUSED = /oauth failed: authorize returned 4\d\d <json error=[a-z_]+ code=([a-z_]+)/;
const START_DIED = /Cannot start session \S+: OAuthError \(([a-z_]+) status=4\d\d/;
const RUN = 16 * 1024 * 1024;   // a whole file of the app's log: it turns one over at 10 MB
const TAIL = 2 * 1024 * 1024;   // the log's last 2 MB: thousands of token lines (1,169 «using cached» in Examplex's 6 MB)

/** The app's own last word on the signed-in account's token, from its log's text → {state: true | false | null,
 *  code?, at?}: true held, false refused (`code`: Anthropic's own), null nothing said. `at`: the line's time, in the
 *  app container's clock, as the log writes it. Pure. */
export function tokenState(log) {
  let lookup = "", last = { state: null }, started = false;
  for (const line of String(log || "").split("\n")) {
    if (line.includes("[startup-sign-in] state:") || line.includes("[account] Login-state transition")) {
      last = { state: null }; lookup = ""; started = false;
      continue;
    }
    if (line.includes("[oauth-v2] lookup ")) { lookup = line; continue; }
    if (line.includes("[oauth-v2] nothing usable is held")) { lookup = ""; continue; }
    if (line.includes("[oauth-v2] using cached token")) {
      if (/\buser:inference\b/.test(lookup)) last = { state: true, at: line.slice(0, 19) };
      continue;
    }
    if (line.includes("] Starting local session ")) { started = true; last = { state: true, at: line.slice(0, 19) }; continue; }
    const died = START_DIED.exec(line), refused = died || (!started && AUTHORIZE_REFUSED.exec(line));
    if (refused) { last = { state: false, code: refused[1], at: line.slice(0, 19) }; started = false; }
  }
  return last;
}

// The app's main.log from byte `from` to its end (`from` past the end — a log that rotated — reads its tail), at most
// its last `most` bytes; "" when it cannot be read.
function logFrom(home, from = -1, most = TAIL, name = "main.log") {
  const f = path.join(home, ".config", "Claude", "logs", name);
  let fd;
  try {
    fd = fs.openSync(f, "r");
    const size = fs.fstatSync(fd).size;
    const start = from >= 0 && from <= size ? from : Math.max(0, size - most);
    const buf = Buffer.alloc(Math.min(most, size - start));
    fs.readSync(fd, buf, 0, buf.length, Math.max(start, size - most));
    return buf.toString("utf8");
  } catch { return ""; }
  finally { if (fd !== undefined) fs.closeSync(fd); }
}

/** The signed-in account's token as the app last said it (tokenState over its log's tail). «Refused» is said of the
 *  app's whole run, never of the tail alone: what serves the account (a conversation it began) may be older than 2 MB of
 *  a noisy log. The HP, 2026-12-29: a start at 13:06, a tail that began at 20:10, and «no conversation can start» in the
 *  door's health for every refusal in the background since. The run is read once for each refusal: the app keeps at
 *  most 10 MB a file, and moves a full one to main1.log. */
export function desktopToken(home) {
  const near = tokenState(logFrom(home));
  if (near.state !== false) return near;
  if (whole.home !== home || whole.at !== near.at || whole.code !== near.code) {
    whole = { home, at: near.at, code: near.code,
              says: tokenState(logFrom(home, -1, RUN, "main1.log") + "\n" + logFrom(home, -1, RUN)) };
  }
  return whole.says;
}
let whole = {};

/** Where the app's log ends now: a start's mark, for `startRefused` after it. */
export function logMark(home) {
  try { return fs.statSync(path.join(home, ".config", "Claude", "logs", "main.log")).size; } catch { return 0; }
}

/** A conversation the app could not start since `mark` because Anthropic refused its account a token → {session, code}
 *  (the last such line), or null. Null too when any conversation DID start since the mark («Starting local session»,
 *  which the app never writes for one it could not start — 0 of 9 on Examplex): it may be the one asked, only slow to
 *  show, and a refusal of another start in the same seconds must not call it unsent (its words would be sent twice).
 *  Nor while a start the app began («LocalSessions.start:», before each of them there) has not ended: one still
 *  minting its token may yet go through (refused at 10:43:06, passed at 10:43:34) — so every start since the mark has
 *  its refusal, or none is said. */
export function startRefused(home, mark) {
  const text = logFrom(home, mark);
  if (/Starting local session \S+/.test(text)) return null;
  const refused = [...text.matchAll(START_REFUSED)];
  if (!refused.length || refused.length < (text.match(/LocalSessions\.start:/g) || []).length) return null;
  const [, session, code, stale] = refused[refused.length - 1];
  return { session, code: code || stale };
}
// Anthropic's 4xx with its code — or the app's own latch on a sign-in too old, which carries no status (DGO-3526:
// «Cannot start session local_8655577c-…: OAuthError (session_stale_relogin detail=GET /authorize reports this sign-in
// as too old)», Exampleu 2026-12-15 17:07:46): neither start made a session
const START_REFUSED = /Cannot start session (\S+): OAuthError \((?:([a-z_]+) status=4\d\d|(session_stale_relogin)\b)/g;

// A SIGN-IN TOO OLD (DGO-3526). Exampleu, 2026-12-15: the owner moved the app to another account (16:07:45 «[account]
// Login-state transition (loggedOut: false → false, uuid: c30fc91b… → 949ce7d6…)»), and one second later claude.ai
// refused that sign-in as too old («oauth: /authorize not sent: the server says this sign-in is too old
// (session_stale_relogin), so the person must sign in again»), which the app latched («short-circuiting fresh
// /authorize on latched session_stale_relogin»). Its cookie stayed on the disk, so the door said «signed in» for an
// hour. At 17:07:19 and 17:07:46 the office started two conversations, the app refused both («Cannot start session
// local_…: OAuthError (session_stale_relogin …»), at 17:12:55 it signed itself out («[account] Navigated to /logout,
// synthesizing logged-out»), and at 19:49:57 it was signed in on the previous account. The app's own log says it all:
//   latched  a line of it that names session_stale_relogin — but «[oauth] clearing latched … failures» (followed by
//            «restored the stored … failures» when the sessionKey is unchanged: the same latch again, put back) and
//            «[oauth] dropped the stored … failures», which end it; so does a sign-in (a transition into signed in from
//            signed out, or onto another account) and the app's own sign-out
//   blocked  latched, and the app refused a conversation's start on it, and none started since («Starting local
//            session»). Latched alone is not blocked: Exampleu 2026-12-23, latched from 14:17:27, the newer app started
//            local_94e55a1c at 14:29:06 («everyday credential unavailable (session_stale_relogin); trying a held Remote
//            Control credential»). A start of the app («[startup-sign-in] state:») ends a block, never a latch: its
//            first conversation is the app's own to try again
//   out      the app's own sign-out: «Login-state transition (loggedOut: false → true, uuid: <its account> → <none>)»,
//            until a sign-in or the app's next start. It is the answer whatever the cookie says: on Exampleu the app's
//            /logout at 17:12:55 left its cookie on disk until the next sign-in at 19:49:57 (server.mjs login)
//   signin   the last sign-in: into signed in from signed out, or from one account to another (`from`)
// Times as the log writes them (the app container's clock); accounts by the uuid the app writes (no secret).
const TRANSITION = /\[account\] Login-state transition \(loggedOut: (true|false) → (true|false), uuid: ([^\s,)]+) → ([^\s,)]+)\)/;
const uuidOf = (s) => (/^[0-9a-f]{8}-[0-9a-f-]{27}$/.test(s) ? s : null);

/** The app's own word on its sign-in, from its log's text → {stale: null | {since, at, blocked: null | {at, session}},
 *  out: null | {at, account}, signin: null | {at, account, from}}. Pure. */
export function signInLog(log) {
  let stale = null, held = null, out = null, signin = null;
  for (const line of String(log || "").split("\n")) {
    const at = line.slice(0, 19);
    // a new run of the app: a block ends (its latch, held or not, does not), and so does its last run's sign-out — its
    // sign-in is what it reads now
    if (line.includes("[startup-sign-in] state:")) { for (const s of [stale, held]) if (s) s.blocked = null; out = null; continue; }
    const t = TRANSITION.exec(line);
    if (t) {
      const [, wasOut, isOut, from, to] = t;
      if (isOut === "true") { out = { at, account: uuidOf(from) }; stale = held = null; }
      else if (wasOut === "true" || from !== to) { signin = { at, account: uuidOf(to), from: uuidOf(from) }; out = null; stale = held = null; }
      continue;
    }
    // …a conversation the app started ends a block, also one held between a clearing and its restore (the second reader)
    if (/Starting local session \S+/.test(line)) { for (const s of [stale, held]) if (s) s.blocked = null; continue; }
    if (!line.includes("session_stale_relogin")) continue;
    if (line.includes("[oauth] clearing latched session_stale_relogin")) { held = stale; stale = null; continue; }
    if (line.includes("[oauth] dropped the stored session_stale_relogin")) { stale = held = null; continue; }
    if (line.includes("[oauth] restored the stored session_stale_relogin")) stale = held || stale;
    held = null;                                  // put back only by the line right after its clearing's
    stale = stale || { since: at, blocked: null };
    stale.at = at;
    const r = /Cannot start session (\S+): OAuthError \(session_stale_relogin\b/.exec(line);
    if (r) stale.blocked = { at, session: r[1] };
  }
  return { stale, out, signin };
}

/** The app's sign-in as its log's tail says it (signInLog) — read again only when the log changed: health asks every
 *  few seconds, and the tail is 2 MB. */
const signInCache = { key: "", got: null };
export function desktopSignInLog(home) {
  let key = "";
  try { const s = fs.statSync(path.join(home, ".config", "Claude", "logs", "main.log")); key = `${home}:${s.size}:${s.mtimeMs}`; }
  catch { key = `${home}:none`; }
  if (key !== signInCache.key) { signInCache.got = signInLog(logFrom(home)); signInCache.key = key; }
  return signInCache.got;
}

// A face's own rule. `stale` (DGO-3526) is the app's own latch, never a store read mid-write: one reading rings — on
// Exampleu it stood an hour before the app's logout — and an adapter that first meets it already standing rings too.
const RULES = { stale: { misses: 1, unseen: true } };

/** What to do now, from what was seen before and what is read now (true | false | null per face). Pure. */
export function step(prev, readings, rules = RULES) {
  const next = {};
  const actions = [];
  for (const face of Object.keys(readings)) {
    const rule = { misses: MISSES, unseen: false, ...(rules[face] || {}) };
    const p = { seen: false, misses: 0, notice: null, ...(prev[face] || {}) };
    const r = readings[face];
    const n = { ...p };
    if (r === true) {
      n.seen = true;
      n.misses = 0;
      if (p.notice) actions.push({ face, do: "read", id: p.notice });
      else n.incident = null;                       // an incident whose notice never got through is over too
    } else if (r === false) {
      n.misses = p.misses + 1;
      if ((p.seen || rule.unseen) && n.misses >= rule.misses && !p.notice) actions.push({ face, do: "post", incident: p.incident || null });
    }
    next[face] = n;
  }
  return { next, actions };
}

// THE ACCOUNT IT IS SIGNED IN WITH (DGO-3526). Exampleu went from dev@exampleu back to the previous account by itself, and
// nothing in the office knew which account the owner had connected: the notice could not say which one to choose. So
// the DGO keeps it: the uuid the app's config names (home-folder.mjs currentAccount) while it is not signed out, its
// address when the app's Claude Code record names that uuid (accountEmail) — kept per uuid, since the record names only
// the account a conversation ran on last — and a move to ANOTHER account is a notice of its own, tried until it is
// posted, never a silent new record. The first account seen is recorded, not flagged.
const KNOWN_MOST = 20;

/** The account record after a reading → {next, action | null}. `cur`: {uuid, email} now (or null); `signedIn`: the
 *  desktop face's reading — a signed-out app's config still names the account it left, so nothing moves then. Pure. */
export function accountStep(prev, cur, signedIn, at) {
  const p = prev || {};
  const known = { ...(p.known || {}) };
  if (cur && cur.uuid && cur.email) known[cur.uuid] = cur.email;
  for (const k of Object.keys(known).slice(0, -KNOWN_MOST)) delete known[k];
  const name = (u) => (u ? { uuid: u, email: known[u] || null } : null);
  let next = { ...p, known };
  if (cur && cur.uuid && signedIn !== false) {
    if (!p.uuid) next = { ...next, uuid: cur.uuid, since: at };
    else if (p.uuid !== cur.uuid) next = { ...next, uuid: cur.uuid, since: at, changed: { from: name(p.uuid), to: name(cur.uuid), at, notice: null } };
  }
  if (next.uuid) next.email = known[next.uuid] || null;
  const c = next.changed;
  return { next, action: c && !c.notice ? { face: "account", do: "changed", from: c.from, to: c.to, at: c.at } : null };
}

/** An account as a person reads it: its address, else the start of its uuid; "" for none. */
export function accountName(a) {
  return !a ? "" : a.email || (a.uuid ? `${String(a.uuid).slice(0, 8)}…` : "");
}

// The tile's English name, for the English twin (DGO-3313): THIS copy's manifest `title.en`, found as identity.mjs
// finds its Hebrew name (every manifest carries one: «קלוד דסקטופ» is "Claude Desktop").
export function tileNameEn(file) {
  try {
    const m = JSON.parse(fs.readFileSync(file, "utf8"));
    return (m.title && m.title.en) || "Claude Desktop";
  } catch {
    return "Claude Desktop";
  }
}
export const TILE_EN = tileNameEn(path.join(OFFICE, process.env.DGO_INSTANCE_ID ? "instances" : "apps", APP_ID, "app.json"));

// The tile's link is the shell's own route, with no host: the notice is opened on the office's console, and a
// link a person is given is built by the one builder or not at all (gate G95, scripts/refactor/office-link-lint.py).
// `app` and `tile` are THIS copy's (identity.mjs, DGO-1920): a second Claude Desktop's notice opens its own tile.
// `title_en`/`body_en`: the English twin (DGO-3313), posted beside the Hebrew.
// `account` (DGO-3526): the account the DGO recorded as signed in — the one to choose when signing in again, named in
// the step; `blocked`: the app already refused a conversation on a stale sign-in; `from`/`to`: an account change.
export function texts(face, { office, at, app = APP_ID, tile = TILE, tileEn = TILE_EN, account = null, blocked = false,
                              from = null, to = null }) {
  const when = new Date(at).toISOString().slice(11, 16);
  const link = `/#/m/${app}`;
  const acct = accountName(account);
  if (face === "stale") {
    return {
      title: `ההתחברות של «${tile}» ישנה מדי — צריך להתחבר מחדש`,
      body: `claude.ai דוחה את ההתחברות של היישום «${tile}» בלשכה ${office} כישנה מדי (session_stale_relogin, נמדד `
        + `ב-${when} UTC)` + (blocked
          ? ", והיישום כבר סירב לפתוח בה סשן: הלשכה לא פותחת בה סשנים חדשים עד שיתחבר מחדש."
          : ". סשנים עוד נפתחים בה על הרשאה שמורה, עד שתפוג.")
        + " בלי התחברות מחדש היישום מנתק את עצמו, ומסך ההתחברות מציע את החשבון הקודם. הצעד: פתח את האריח "
        + `«${tile}» בקונסול והתחבר מחדש` + (acct ? ` — בחר בחשבון ${acct}, החשבון שהיה מחובר.` : "."),
      title_en: `The sign-in of "${tileEn}" is too old — it must sign in again`,
      body_en: `claude.ai refuses the sign-in of the app "${tileEn}" in the DGO ${office} as too old (session_stale_relogin, `
        + `measured at ${when} UTC)` + (blocked
          ? ", and the app already refused to open a session on it: the DGO opens no new session on it until it signs in again."
          : ". Sessions still open on a held credential, until it expires.")
        + " Without a new sign-in the app signs itself out, and its sign-in screen offers the previous account. The step: "
        + `open the "${tileEn}" tile in the console and sign in again` + (acct ? ` — choose the account ${acct}, the one that was signed in.` : "."),
      link,
    };
  }
  if (face === "account") {
    const f = accountName(from), t = accountName(to);
    return {
      title: `היישום «${tile}» עבר לחשבון Claude אחר`,
      body: `בלשכה ${office} היישום «${tile}» מחובר עכשיו לחשבון ${t} (נמדד ב-${when} UTC); לפני כן היה מחובר לחשבון `
        + `${f}. אם לא זה החשבון שבחרת: פתח את האריח «${tile}» בקונסול והתחבר מחדש בחשבון ${f}.`,
      title_en: `The app "${tileEn}" moved to another Claude account`,
      body_en: `In the DGO ${office} the app "${tileEn}" is now signed in to the account ${t} (measured at ${when} UTC); before `
        + `that it was signed in to ${f}. If that is not the account you chose: open the "${tileEn}" tile in the console and `
        + `sign in again with ${f}.`,
      link,
    };
  }
  return {
    title: `היישום «${tile}» התנתק מחשבון Claude`,
    body: `היישום «${tile}» בלשכה ${office} אינו מחובר עוד לחשבון Claude (נמדד ב-${when} UTC, פעמיים ברציפות). `
      + `הסשנים שלו עוצרים עד שיתחבר שוב. הצעד: פתח את האריח «${tile}» בקונסול ← «Continue with Google» `
      + "(או «Continue with email» והקוד שבמייל)" + (acct ? ` ובחר בחשבון ${acct}, החשבון שהיה מחובר.` : "."),
    title_en: `The app "${tileEn}" was signed out of its Claude account`,
    body_en: `The app "${tileEn}" in the DGO ${office} is no longer signed in to its Claude account (measured at ${when} UTC, `
      + `twice in a row). Its sessions stop until it signs in again. The step: open the "${tileEn}" tile in the console → `
      + "\"Continue with Google\" (or \"Continue with email\" and the code from the email)"
      + (acct ? `, and choose the account ${acct}, the one that was signed in.` : "."),
    link,
  };
}

/**
 * The watcher: `read()` → {desktop, stale} readings; `account()` → {uuid, email} the app is on now (DGO-3526); posts
 * through `notifications` (a base URL). `tick()` is one round — asked while one runs, it runs once more after it (a
 * refused start asks at once: its notice must not wait a minute); `start()` runs it every `everyMs`; `record()` is the
 * account the DGO keeps. Nothing here throws out of a tick.
 */
export function createWatch({ read, account = null, detail = null, stateFile, notifications, office, now = () => Date.now(),
                              log = console.error }) {
  let busy = false, again = false;
  const load = () => { try { return JSON.parse(fs.readFileSync(stateFile, "utf8")); } catch { return {}; } };
  const save = (s) => {
    try { fs.writeFileSync(`${stateFile}.tmp`, JSON.stringify(s)); fs.renameSync(`${stateFile}.tmp`, stateFile); }
    catch (e) { log(`[bina-claude] sign-in watch: cannot keep its state (${e.message})`); }
  };
  const call = async (p, body) => {
    const r = await fetch(`${notifications}${p}`, { method: "POST", headers: { "content-type": "application/json" },
                                                     body: JSON.stringify(body || {}), signal: AbortSignal.timeout(10000) });
    if (!r.ok) throw new Error(`notifications answered ${r.status}`);
    return r.json().catch(() => ({}));
  };

  async function tick() {
    if (busy) { again = true; return []; }
    busy = true;
    try {
      const at = now();
      const prev = load(), readings = read();
      const { next, actions } = step(prev, readings);
      // the account (DGO-3526): kept beside the faces, moved only while the app is not signed out; a move is flagged
      let cur = null;
      try { cur = account ? account() : null; } catch { /* not read: the record stands */ }
      const acct = accountStep(prev.account, cur, readings.desktop, at);
      next.account = acct.next;
      if (acct.action) actions.push(acct.action);
      let info = {};
      try { info = (detail && detail()) || {}; } catch { /* not read: said without it */ }
      for (const a of actions) {
        try {
          if (a.do === "changed") {
            const t = texts("account", { office, at: a.at, from: a.from, to: a.to });
            const j = await call("/api/notifications", { source: APP_ID, source_id: `account-changed-${a.to.uuid}-${a.at}`,
                                                          level: "error", ...t, meta: { face: "account", office, from: a.from.uuid, to: a.to.uuid } });
            next.account.changed.notice = j.id || true;
            log(`[bina-claude] sign-in watch: the app's account moved from ${a.from.uuid} to ${a.to.uuid} — notice ${j.id ?? "?"} posted`);
          } else if (a.do === "post") {
            // The incident keeps its first time across retries: a post that timed out after notifications took
            // it is the same notice when it is tried again, not a second one.
            const incident = a.incident || at;
            next[a.face].incident = incident;
            // the account to choose: the one recorded as signed in (a signed-out app moves no record: accountStep)
            const t = texts(a.face, { office, at: incident, account: next.account, blocked: !!info.blocked });
            // One notice per incident: the same source_id would update the last one, and notifications rings an
            // update only 240 minutes after its last ring (PUSH_REPEAT_MIN) — a second sign-out the same morning
            // would be silent.
            const j = await call("/api/notifications", { source: APP_ID, source_id: `signed-out-${a.face}-${incident}`, level: "error",
                                                          ...t, meta: { face: a.face, office, ...(next.account.uuid ? { account: next.account.uuid } : {}) } });
            next[a.face].notice = j.id || true;
            log(a.face === "stale"
              ? `[bina-claude] sign-in watch: claude.ai refuses the app's sign-in as too old (session_stale_relogin) — notice ${j.id ?? "?"} posted`
              : `[bina-claude] sign-in watch: the ${a.face} is signed out — notice ${j.id ?? "?"} posted`);
          } else {
            if (typeof a.id === "number") await call(`/api/notifications/${a.id}/read`);
            next[a.face].notice = null;
            next[a.face].incident = null;
            log(a.face === "stale"
              ? "[bina-claude] sign-in watch: the app's sign-in is fresh again — its notice is read"
              : `[bina-claude] sign-in watch: the ${a.face} is signed in again — its notice is read`);
          }
        } catch (e) {
          log(`[bina-claude] sign-in watch: ${a.do} for the ${a.face} failed (${e.message}); the next round tries again`);
        }
      }
      save(next);
      return actions;
    } catch (e) {
      log(`[bina-claude] sign-in watch: ${e.message}`);
      return [];
    } finally {
      busy = false;
      if (again) { again = false; setImmediate(tick); }
    }
  }

  return { tick, start: (everyMs = 60000) => setInterval(tick, everyMs).unref(),
           record: () => { const a = load().account; return a && a.uuid ? { uuid: a.uuid, email: a.email || null, since: a.since || null,
                                                                           ...(a.changed ? { changed: a.changed } : {}) } : null; } };
}
