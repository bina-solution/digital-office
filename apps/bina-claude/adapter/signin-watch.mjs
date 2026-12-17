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
// The last of these wins: the app's first tries after a start may be refused and a later one passes (19.28495.1 on
// Examplex: refused at 10:43:06, passed at 10:43:34). Each start of the app (its «[startup-sign-in] state:») begins with
// nothing said: an app updated or signed in again is not judged by its last run. The tokens are never read; these are
// the app's own log lines.
const REFUSED = [
  /oauth failed: authorize returned 4\d\d <json error=[a-z_]+ code=([a-z_]+)/,
  /Cannot start session \S+: OAuthError \(([a-z_]+) status=4\d\d/,
];
const TAIL = 2 * 1024 * 1024;   // the log's last 2 MB: thousands of token lines (1,169 «using cached» in Examplex's 6 MB)

/** The app's own last word on the signed-in account's token, from its log's text → {state: true | false | null,
 *  code?, at?}: true held, false refused (`code`: Anthropic's own), null nothing said. `at`: the line's time, in the
 *  app container's clock, as the log writes it. Pure. */
export function tokenState(log) {
  let lookup = "", last = { state: null };
  for (const line of String(log || "").split("\n")) {
    if (line.includes("[startup-sign-in] state:")) { last = { state: null }; lookup = ""; continue; }
    if (line.includes("[oauth-v2] lookup ")) { lookup = line; continue; }
    if (line.includes("[oauth-v2] nothing usable is held")) { lookup = ""; continue; }
    if (line.includes("[oauth-v2] using cached token")) {
      if (/\buser:inference\b/.test(lookup)) last = { state: true, at: line.slice(0, 19) };
      continue;
    }
    for (const re of REFUSED) {
      const m = re.exec(line);
      if (m) { last = { state: false, code: m[1], at: line.slice(0, 19) }; break; }
    }
  }
  return last;
}

// The app's main.log from byte `from` to its end (`from` past the end — a log that rotated — reads its tail), at most
// its last TAIL bytes; "" when it cannot be read.
function logFrom(home, from = -1) {
  const f = path.join(home, ".config", "Claude", "logs", "main.log");
  let fd;
  try {
    fd = fs.openSync(f, "r");
    const size = fs.fstatSync(fd).size;
    const start = from >= 0 && from <= size ? from : Math.max(0, size - TAIL);
    const buf = Buffer.alloc(Math.min(TAIL, size - start));
    fs.readSync(fd, buf, 0, buf.length, Math.max(start, size - TAIL));
    return buf.toString("utf8");
  } catch { return ""; }
  finally { if (fd !== undefined) fs.closeSync(fd); }
}

/** The signed-in account's token as the app last said it (tokenState over its log's tail). */
export function desktopToken(home) { return tokenState(logFrom(home)); }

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
  const refused = [...text.matchAll(/Cannot start session (\S+): OAuthError \(([a-z_]+) status=4\d\d/g)];
  if (!refused.length || refused.length < (text.match(/LocalSessions\.start:/g) || []).length) return null;
  const [, session, code] = refused[refused.length - 1];
  return { session, code };
}

/** What to do now, from what was seen before and what is read now (true | false | null per face). Pure. */
export function step(prev, readings) {
  const next = {};
  const actions = [];
  for (const face of Object.keys(readings)) {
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
      if (p.seen && n.misses >= MISSES && !p.notice) actions.push({ face, do: "post", incident: p.incident || null });
    }
    next[face] = n;
  }
  return { next, actions };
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
const TILE_EN = tileNameEn(path.join(OFFICE, process.env.DGO_INSTANCE_ID ? "instances" : "apps", APP_ID, "app.json"));

// The tile's link is the shell's own route, with no host: the notice is opened on the office's console, and a
// link a person is given is built by the one builder or not at all (gate G95, scripts/refactor/office-link-lint.py).
// `app` and `tile` are THIS copy's (identity.mjs, DGO-1920): a second Claude Desktop's notice opens its own tile.
// `title_en`/`body_en`: the English twin (DGO-3313), posted beside the Hebrew.
export function texts(face, { office, at, app = APP_ID, tile = TILE, tileEn = TILE_EN }) {
  const when = new Date(at).toISOString().slice(11, 16);
  return {
    title: `היישום «${tile}» התנתק מחשבון Claude`,
    body: `היישום «${tile}» בלשכה ${office} אינו מחובר עוד לחשבון Claude (נמדד ב-${when} UTC, פעמיים ברציפות). `
      + `הסשנים שלו עוצרים עד שיתחבר שוב. הצעד: פתח את האריח «${tile}» בקונסול ← «Continue with Google» `
      + "(או «Continue with email» והקוד שבמייל).",
    title_en: `The app "${tileEn}" was signed out of its Claude account`,
    body_en: `The app "${tileEn}" in the office ${office} is no longer signed in to its Claude account (measured at ${when} UTC, `
      + `twice in a row). Its sessions stop until it signs in again. The step: open the "${tileEn}" tile in the console → `
      + "\"Continue with Google\" (or \"Continue with email\" and the code from the email).",
    link: `/#/m/${app}`,
  };
}

/**
 * The watcher: `read()` → {desktop} reading; posts through `notifications` (a base URL).
 * `tick()` is one round; `start()` runs it every `everyMs`. Nothing here throws out of a tick.
 */
export function createWatch({ read, stateFile, notifications, office, now = () => Date.now(), log = console.error }) {
  let busy = false;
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
    if (busy) return [];
    busy = true;
    try {
      const at = now();
      const { next, actions } = step(load(), read());
      for (const a of actions) {
        try {
          if (a.do === "post") {
            // The incident keeps its first time across retries: a post that timed out after notifications took
            // it is the same notice when it is tried again, not a second one.
            const incident = a.incident || at;
            next[a.face].incident = incident;
            const t = texts(a.face, { office, at: incident });
            // One notice per incident: the same source_id would update the last one, and notifications rings an
            // update only 240 minutes after its last ring (PUSH_REPEAT_MIN) — a second sign-out the same morning
            // would be silent.
            const j = await call("/api/notifications", { source: APP_ID, source_id: `signed-out-${a.face}-${incident}`, level: "error",
                                                          ...t, meta: { face: a.face, office } });
            next[a.face].notice = j.id || true;
            log(`[bina-claude] sign-in watch: the ${a.face} is signed out — notice ${j.id ?? "?"} posted`);
          } else {
            if (typeof a.id === "number") await call(`/api/notifications/${a.id}/read`);
            next[a.face].notice = null;
            next[a.face].incident = null;
            log(`[bina-claude] sign-in watch: the ${a.face} is signed in again — its notice is read`);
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
    } finally { busy = false; }
  }

  return { tick, start: (everyMs = 60000) => setInterval(tick, everyMs).unref() };
}
