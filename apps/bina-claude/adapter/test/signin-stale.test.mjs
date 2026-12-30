// node --test apps/bina-claude/adapter/test/signin-stale.test.mjs — a sign-in claude.ai refuses as too old, and the
// account the DGO is on (DGO-3526). The lines are Exampleu's own (its main.log, 2026-12-15 and 2026-12-23), ids as written.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { accountStep, createWatch, signInLog, startRefused, step, texts } from "../signin-watch.mjs";
import { accountEmail, currentAccount } from "../home-folder.mjs";

const DEV = "0aaaaaa4-0004-4004-8004-000000000004", PREV = "0aaaaaa5-0005-4005-8005-000000000005";
const KEY = `acct:${DEV}|0aaaaaa6-0006-4006-8006-000000000006:0aaaaaa7-0007-4007-8007-000000000007:https://api.anthropic.com:user:inference`;
// Exampleu, 2026-12-15 — the owner's move to dev@exampleu, the latch a second later, two refused starts, the app's own logout
const SWITCHED = [
  "2026-12-15 16:07:40 [info] [startup-sign-in] state: {",
  `2026-12-15 16:07:45 [info] [account] Login-state transition (loggedOut: false → false, uuid: ${PREV} → ${DEV}), clearing oauth cache`,
];
const LATCHED = [
  "2026-12-15 16:07:46 [info] oauth: /authorize not sent: the server says this sign-in is too old (session_stale_relogin), so the person must sign in again",
  "2026-12-15 16:07:46 [info] [oauth-v2] fresh exchange failed for orgId=0aaaaaa7-0007-4007-8007-000000000007 (session_stale_relogin)",
  "2026-12-15 16:07:46 [warn] Cannot get base query config: oauth failed (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
  `2026-12-15 16:07:52 [info] [oauth-v2] short-circuiting fresh /authorize on latched session_stale_relogin for cacheKey=${KEY}`,
  "2026-12-15 16:07:54 [error] Failed to get commands from temporary query: OAuthError (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
];
const REFUSED = [
  "2026-12-15 17:07:19 [info] LocalSessions.start:",
  `2026-12-15 17:07:19 [info] [oauth-v2] short-circuiting fresh /authorize on latched session_stale_relogin for cacheKey=${KEY}`,
  "2026-12-15 17:07:19 [warn] Cannot get base query config: oauth failed (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
  "2026-12-15 17:07:19 [error] Cannot start session local_68bacf03-b62e-4912-8e82-fce402ca5ef9: OAuthError (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
];
const LOGOUT = [
  "2026-12-15 17:12:55 [info] [account] Navigated to /logout, synthesizing logged-out",
  `2026-12-15 17:12:55 [info] [account] Login-state transition (loggedOut: false → true, uuid: ${DEV} → <none>), clearing oauth cache`,
  "2026-12-15 17:12:55 [info] [oauth] clearing latched session_stale_relogin failures",
  "2026-12-15 17:12:55 [info] [oauth] restored the stored session_stale_relogin failures: the sessionKey is unchanged, so the person must sign in again",
  "2026-12-15 17:12:56 [info] [oauth] clearing latched session_stale_relogin failures",
  "2026-12-15 17:12:56 [info] [oauth] dropped the stored session_stale_relogin failures: the sessionKey changed or is gone, desktop_oauth_keep_stale_session_latch is off, there is no keyring, or the record is unreadable, of another shape, too old or dated in the future; nothing is put back",
];
const BACK = [`2026-12-15 19:49:57 [info] [account] Login-state transition (loggedOut: true → false, uuid: ${DEV} → ${PREV}), clearing oauth cache`];
const text = (...parts) => parts.flat().join("\n") + "\n";

test("Exampleu 15.12: the latch is read a second after the switch, an hour before any start — the cookie on disk says nothing of it", () => {
  assert.equal(signInLog(text(SWITCHED)).stale, null, "a fresh switch: nothing latched");
  assert.deepEqual(signInLog(text(SWITCHED)).signin, { at: "2026-12-15 16:07:45", account: DEV, from: PREV });
  const s = signInLog(text(SWITCHED, LATCHED)).stale;
  assert.equal(s.since, "2026-12-15 16:07:46", "latched from the app's first refusal");
  assert.equal(s.blocked, null, "latched is not blocked: no conversation was refused yet");
});

test("Exampleu 15.12: a start the app refused on the latch blocks; a start that went through ends the block, never the latch", () => {
  const s = signInLog(text(SWITCHED, LATCHED, REFUSED)).stale;
  assert.deepEqual(s.blocked, { at: "2026-12-15 17:07:19", session: "local_68bacf03-b62e-4912-8e82-fce402ca5ef9" });
  const on = signInLog(text(SWITCHED, LATCHED, REFUSED, "2026-12-15 17:30:00 [info] Starting local session local_x in /config/w")).stale;
  assert.equal(on.since, "2026-12-15 16:07:46", "still latched");
  assert.equal(on.blocked, null, "a conversation started: the held credential works");
  const restart = signInLog(text(SWITCHED, LATCHED, REFUSED, "2026-12-15 17:40:00 [info] [startup-sign-in] state: {")).stale;
  assert.equal(restart.blocked, null, "the app's own start: its first conversation is its own to try");
  assert.ok(restart.since, "…the latch stands across it");
  const held = signInLog(text(SWITCHED, LATCHED, REFUSED,
    "2026-12-15 17:20:00 [info] [oauth] clearing latched session_stale_relogin failures",
    "2026-12-15 17:20:00 [info] Starting local session local_y in /config/w",
    "2026-12-15 17:20:00 [info] [oauth] restored the stored session_stale_relogin failures: the sessionKey is unchanged, so the person must sign in again")).stale;
  assert.equal(held.since, "2026-12-15 16:07:46", "restored: the same latch");
  assert.equal(held.blocked, null, "a conversation started between its clearing and its restore ends the block too");
});

test("Exampleu 23.12: latched on the newer app, a session still starts on a held Remote Control credential — never blocked", () => {
  const log = text(
    "2026-12-23 14:17:22 [info] [startup-sign-in] state: {",
    "2026-12-23 14:17:27 [info] oauth: /authorize not sent: the server says this sign-in is too old (session_stale_relogin), so the person must sign in again",
    "2026-12-23 14:17:27 [info] [ccdCredential] everyday credential unavailable (session_stale_relogin); trying a held Remote Control credential",
    "2026-12-23 14:29:06 [info] [ccdCredential] everyday credential unavailable (session_stale_relogin); trying a held Remote Control credential",
    "2026-12-23 14:29:06 [info] Starting local session local_94e55a1c-a37a-406b-81ff-e2fefda28c5a in /config/.config/Claude/scratch-workspaces/x",
    "2026-12-23 20:00:02 [info] [oauth] clearing latched session_stale_relogin failures",
    "2026-12-23 20:00:02 [info] [oauth] sessionKey re-inserted with known-stale value; skipping bridge revive on zombie re-stamp",
    "2026-12-23 20:00:02 [info] [oauth] restored the stored session_stale_relogin failures: the sessionKey is unchanged, so the person must sign in again");
  const s = signInLog(log).stale;
  assert.equal(s.since, "2026-12-23 14:17:27", "restored is the same latch, put back — not a new one");
  assert.equal(s.blocked, null);
});

test("Exampleu 15.12: the app's own logout ends the latch and is said as its sign-out; the next sign-in names the account it came on", () => {
  const out = signInLog(text(SWITCHED, LATCHED, REFUSED, LOGOUT));
  assert.equal(out.stale, null, "dropped: the sessionKey is gone");
  assert.deepEqual(out.out, { at: "2026-12-15 17:12:55", account: DEV });
  const back = signInLog(text(SWITCHED, LATCHED, REFUSED, LOGOUT, BACK));
  assert.equal(back.out, null);
  assert.equal(signInLog(text(SWITCHED, LOGOUT, "2026-12-15 18:00:00 [info] [startup-sign-in] state: {")).out, null,
               "the app's next start: its sign-in is what it reads now, not its last run's sign-out");
  assert.deepEqual(back.signin, { at: "2026-12-15 19:49:57", account: PREV, from: DEV }, "back on the previous account");
});

test("a start the app refused on the latch is a refusal of its own — it carries no status (startRefused)", () => {
  const h = fs.mkdtempSync(path.join(os.tmpdir(), "stale-")), f = path.join(h, ".config", "Claude", "logs", "main.log");
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f, text(SWITCHED, LATCHED));
  const mark = fs.statSync(f).size;
  fs.appendFileSync(f, text(REFUSED));
  assert.deepEqual(startRefused(h, mark), { session: "local_68bacf03-b62e-4912-8e82-fce402ca5ef9", code: "session_stale_relogin" });
});

test("the stale face rings at its first reading, even when the adapter first meets it standing; the desktop face still waits for two", () => {
  let o = step({}, { stale: false });
  assert.deepEqual(o.actions.map((a) => `${a.face}:${a.do}`), ["stale:post"], "never seen fresh: rings all the same");
  o = step({}, { desktop: false });
  assert.deepEqual(o.actions, [], "the desktop face keeps its rule");
  let s = step({}, { stale: true }).next;
  s.stale.notice = 9;
  assert.deepEqual(step(s, { stale: null }).actions, [], "signed out: unknown changes nothing");
  assert.deepEqual(step(s, { stale: true }).actions.map((a) => a.do), ["read"], "fresh again: its notice is read");
});

test("the account is recorded, its move to another account is flagged until posted, and a signed-out app moves nothing", () => {
  let o = accountStep(undefined, { uuid: DEV, email: "person13@example.com" }, true, 1);
  assert.equal(o.action, null, "the first account seen is recorded, not flagged");
  assert.equal(o.next.uuid, DEV);
  assert.equal(o.next.email, "person13@example.com");
  o = accountStep(o.next, { uuid: DEV, email: null }, false, 2);
  assert.equal(o.next.uuid, DEV, "signed out: the config still names it");
  o = accountStep(o.next, { uuid: PREV, email: null }, false, 3);
  assert.equal(o.next.uuid, DEV, "signed out: a config naming another account moves nothing");
  assert.equal(o.action, null);
  o = accountStep(o.next, { uuid: PREV, email: "person77@example.com" }, true, 4);
  assert.deepEqual(o.action, { face: "account", do: "changed", at: 4, from: { uuid: DEV, email: "person13@example.com" },
                               to: { uuid: PREV, email: "person77@example.com" } });
  const again = accountStep(o.next, { uuid: PREV, email: null }, null, 5);
  assert.equal(again.action.do, "changed", "a flag whose post failed is tried again");
  again.next.changed.notice = 12;
  assert.equal(accountStep(again.next, { uuid: PREV, email: null }, true, 6).action, null, "posted: once");
});

test("the notices name the account to choose, the step and the tile's link — never a terminal", () => {
  const at = Date.parse("2026-12-15T14:07:46Z"), account = { uuid: DEV, email: "person13@example.com" };
  const st = texts("stale", { office: "exampleu", at, account, tile: "קלוד דסקטופ", tileEn: "Claude Desktop" });
  assert.match(st.body, /dev@exampleu\.co\.il/);
  assert.match(st.body, /14:07 UTC/);
  assert.match(st.body_en, /choose the account dev@exampleu\.co\.il/);
  assert.doesNotMatch(st.body_en, /[\u0590-\u05FF]/, "the twin holds no Hebrew letter");
  assert.equal(st.link, "/#/m/bina-claude");
  assert.match(texts("stale", { office: "exampleu", at, account, blocked: true }).body_en, /opens no new session on it/);
  const out = texts("desktop", { office: "exampleu", at, account });
  assert.match(out.body, /ובחר בחשבון dev@exampleu\.co\.il/);
  assert.match(out.body, /Continue with Google/);
  assert.doesNotMatch(out.body_en, /\boffice\b/, "«DGO», never «office» alone (DGO-3947)");
  const ch = texts("account", { office: "exampleu", at, from: account, to: { uuid: PREV, email: null } });
  assert.match(ch.body, /0aaaaaa5…/, "an account whose address is not known is named by its uuid");
  assert.match(ch.body_en, /sign in again with dev@exampleu\.co\.il/);
  for (const t of [st, out, ch]) assert.doesNotMatch(t.body + t.body_en, /\/login|מסוף|terminal/);
});

test("the account's address comes from the Claude Code record only when it names that account", () => {
  const h = fs.mkdtempSync(path.join(os.tmpdir(), "acct-"));
  fs.mkdirSync(path.join(h, ".config", "Claude"), { recursive: true });
  fs.writeFileSync(path.join(h, ".config", "Claude", "config.json"), JSON.stringify({ lastKnownAccountUuid: DEV }));
  fs.writeFileSync(path.join(h, ".claude.json"), JSON.stringify({ oauthAccount: { accountUuid: PREV, emailAddress: "person77@example.com" } }));
  assert.equal(currentAccount(h), DEV);
  assert.equal(accountEmail(h, DEV), null, "another account's address is never this one's");
  assert.equal(accountEmail(h, PREV), "person77@example.com");
});

test("the watch: a latched sign-in posts at once and names the recorded account; a move to another account is a notice", async (t) => {
  const posts = [];
  const srv = http.createServer((req, res) => {
    let b = "";
    req.on("data", (d) => { b += d; });
    req.on("end", () => { posts.push({ url: req.url, body: b ? JSON.parse(b) : {} }); res.end(JSON.stringify({ id: posts.length })); });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  t.after(() => srv.close());
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "watch-"));
  let readings = { desktop: true, stale: true }, acct = { uuid: DEV, email: "person13@example.com" }, blocked = false;
  const lines = [];
  const w = createWatch({ read: () => readings, account: () => acct, detail: () => ({ blocked }), stateFile: path.join(dir, "s.json"),
                          notifications: `http://127.0.0.1:${srv.address().port}`, office: "exampleu",
                          now: () => Date.parse("2026-12-15T14:07:46Z"), log: (l) => lines.push(l) });
  await w.tick();
  assert.equal(posts.length, 0, "fresh and recorded: nothing to say");
  assert.deepEqual(w.record(), { uuid: DEV, email: "person13@example.com", since: Date.parse("2026-12-15T14:07:46Z") });
  readings = { desktop: true, stale: false }; blocked = true;
  await w.tick();
  assert.equal(posts.length, 1, "one reading of the latch rings");
  assert.equal(posts[0].body.level, "error");
  assert.match(posts[0].body.source_id, /^signed-out-stale-/);
  assert.match(posts[0].body.body, /dev@exampleu\.co\.il/, "the account to choose");
  assert.match(posts[0].body.body_en, /already refused to open a session/);
  assert.equal(posts[0].body.link, "/#/m/bina-claude");
  await w.tick();
  assert.equal(posts.length, 1, "never twice");
  readings = { desktop: true, stale: true }; acct = { uuid: PREV, email: null };
  await w.tick();
  const moved = posts.filter((p) => /^account-changed-/.test(p.body.source_id || ""));
  assert.equal(moved.length, 1, "the move to the previous account is flagged");
  assert.match(moved[0].body.body_en, /sign in again with dev@exampleu\.co\.il/);
  assert.ok(posts.some((p) => p.url === "/api/notifications/1/read"), "fresh again: the stale notice is read");
  assert.equal(w.record().uuid, PREV);
  assert.ok(lines.some((l) => /refuses the app's sign-in as too old/.test(l)), lines.join("\n"));
});
