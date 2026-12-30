// node --test apps/bina-claude/adapter/test/signin-watch.test.mjs — a lost sign-in is never silent (DGO-1684).
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { createWatch, desktopSignIn, desktopToken, logMark, startRefused, step, texts, tileNameEn, tokenState } from "../signin-watch.mjs";

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "bina-claude-watch-"));

test("the desktop: a cookie gone after a signed-in START is unknown, never «signed out» (Exampleu, 2026-11-09)", () => {
  const h = tmp();
  const dir = path.join(h, ".config", "Claude");
  assert.equal(desktopSignIn(h).state, false, "no store: a fresh office");
  fs.mkdirSync(path.join(dir, "logs"), { recursive: true });
  const start = (present) => `2026-11-09 19:01:55 [info] Starting app {\n2026-11-09 19:01:55 [info] [startup-sign-in] state: {\n`
    + `  sign_in_cookie_present: ${present},\n  signed_in_at_last_exit: true\n}\n`;
  fs.writeFileSync(path.join(dir, "Cookies"), "SQLite format 3\0 .claude.ai sessionKey v10…");
  fs.writeFileSync(path.join(dir, "logs", "main.log"), start(true));
  assert.equal(desktopSignIn(h).state, true);
  fs.writeFileSync(path.join(dir, "Cookies"), "SQLite format 3\0 .claude.ai __cf_bm");
  assert.equal(desktopSignIn(h).state, null, "taken off the disk by the running app: it is still signed in");
  assert.match(desktopSignIn(h).why, /restart would ask/);
  fs.appendFileSync(path.join(dir, "logs", "main.log"), "2026-11-09 19:02:30 [warn] [auth] session_stale_relogin\n");
  assert.equal(desktopSignIn(h).state, false, "claude.ai refused to renew it after that start");
  fs.appendFileSync(path.join(dir, "logs", "main.log"), "2026-11-09 19:03:47 [info] Starting app {\n" + start(false));
  assert.equal(desktopSignIn(h).state, false, "the app's own last start found no sign-in");
  // …and the watcher, fed the unknown, never rings.
  let s = step({}, { desktop: true }).next;
  for (let i = 0; i < 5; i++) { const o = step(s, { desktop: null }); assert.deepEqual(o.actions, []); s = o.next; }
});

test("a face that was signed in rings once after two signed-out readings, and its notice is read when it is back", () => {
  let s = {};
  const run = (r) => { const o = step(s, r); s = o.next; return o.actions.map((a) => `${a.face}:${a.do}`); };
  assert.deepEqual(run({ desktop: true }), []);
  assert.deepEqual(run({ desktop: false }), [], "one reading is not a sign-out: a store read mid-write");
  assert.deepEqual(run({ desktop: null }), [], "unknown changes nothing");
  assert.deepEqual(run({ desktop: false }), ["desktop:post"]);
  s.desktop.notice = 7;
  assert.deepEqual(run({ desktop: false }), [], "never twice");
  assert.deepEqual(run({ desktop: true }), ["desktop:read"]);
});

test("an app that was never signed in (a new office) raises nothing", () => {
  let s = {};
  for (let i = 0; i < 5; i++) { const o = step(s, { desktop: false }); assert.deepEqual(o.actions, []); s = o.next; }
});

test("the notice says the step and links the tile, by the shell's own route (gate G95) — never a terminal", () => {
  const d = texts("desktop", { office: "exampleu", at: Date.parse("2026-11-09T18:30:00Z") });
  assert.match(d.body, /Continue with Google/);
  assert.match(d.body, /18:30 UTC/);
  assert.equal(d.link, "/#/m/bina-claude");
  assert.doesNotMatch(d.body, /\/login|מסוף|terminal/);
});

test("the notice carries its English twin: the same step and time, and no Hebrew letter (DGO-3313)", () => {
  const d = texts("desktop", { office: "exampleu", at: Date.parse("2026-11-09T18:30:00Z"), tile: "קלוד דסקטופ", tileEn: "Claude Desktop" });
  assert.equal(d.title_en, 'The app "Claude Desktop" was signed out of its Claude account');
  assert.match(d.body_en, /Continue with Google/);
  assert.match(d.body_en, /18:30 UTC/);
  assert.match(d.body_en, /exampleu/);
  assert.doesNotMatch(`${d.title_en} ${d.body_en}`, /[א-ת]/);
  assert.doesNotMatch(d.body_en, /\/login|terminal/);
  assert.match(d.title, /קלוד דסקטופ/, "the Hebrew is untouched");
  // the tile's English name is the manifest's own title.en
  const f = path.join(tmp(), "app.json");
  fs.writeFileSync(f, JSON.stringify({ title: { he: "קלוד דסקטופ · ווילי", en: "Claude Desktop · Willi" } }));
  assert.equal(tileNameEn(f), "Claude Desktop · Willi");
  assert.equal(tileNameEn(path.join(tmp(), "none.json")), "Claude Desktop");
});

test("the watcher posts to notifications, retries when it is down, keeps its state over a restart, and reads the notice", async () => {
  const got = [];
  let up = false;
  const srv = http.createServer((req, res) => {
    let b = "";
    req.on("data", (c) => { b += c; });
    req.on("end", () => {
      if (!up) { res.writeHead(503); return res.end(); }
      got.push([req.url, b ? JSON.parse(b) : {}]);
      res.writeHead(201, { "content-type": "application/json" });
      res.end(JSON.stringify({ id: 42, created: true }));
    });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${srv.address().port}`;
  const stateFile = path.join(tmp(), "signin-watch.json");
  const reading = { desktop: true };
  const make = () => createWatch({ read: () => ({ ...reading }), stateFile, notifications: url, office: "exampleu", log: () => {} });
  let w = make();
  await w.tick();
  reading.desktop = false;
  await w.tick();
  w = make();                                   // the adapter restarted between the two readings
  await w.tick();
  assert.equal(got.length, 0, "notifications was down: nothing reached it");
  up = true;
  await w.tick();
  assert.equal(got.length, 1);
  const [p, body] = got[0];
  assert.equal(p, "/api/notifications");
  assert.equal(body.source, "bina-claude");
  assert.match(body.source_id, /^signed-out-desktop-\d+$/, "one notice per incident: each one rings");
  assert.equal(body.source_id, `signed-out-desktop-${JSON.parse(fs.readFileSync(stateFile, "utf8")).desktop.incident}`,
               "the incident that failed to post is the one that posted: a retry is the same notice");
  assert.equal(body.level, "error");
  // the English twin rides top-level beside the Hebrew (DGO-3313)
  assert.ok(body.title_en && body.body_en, "title_en and body_en are posted");
  assert.doesNotMatch(body.title_en, /[א-ת]/, "no Hebrew letter in the English title");
  assert.match(body.title, /[א-ת]/, "the Hebrew title is still the title");
  await w.tick();
  assert.equal(got.length, 1, "rung once");
  reading.desktop = true;
  await w.tick();
  assert.deepEqual(got.map((g) => g[0]), ["/api/notifications", "/api/notifications/42/read"]);
  srv.close();
});

// The app's own lines (Examplex, 2026-12-17, DGO-3572), the ids made up: a new account signed in, Anthropic refused its
// token at the start, the sign-in's own profile token answered «using cached» all the same, and a later try passed.
const ORG = "0000aaaa-0000-4000-8000-000000000001";
const KEY = `acct:1111|2222:${ORG}:https://api.anthropic.com`;
const EXAMPLEX = [
  `2026-12-17 10:43:05 [info] [oauth-v2] performing fresh /authorize for orgId=${ORG}`,
  "2026-12-17 10:43:06 [info] oauth failed: authorize returned 400 <json error=invalid_request_error code=missing_client_attestation len=203>",
  `2026-12-17 10:43:06 [info] [oauth-v2] fresh exchange failed for orgId=${ORG} (missing_client_attestation)`,
  `2026-12-17 10:43:09 [info] [oauth-v2] skipped /authorize for orgId=${ORG}: an earlier request was refused (missing_client_attestation) and nobody is waiting`,
  `2026-12-17 10:43:13 [info] [oauth-v2] lookup orgId=${ORG} cacheKey=${KEY}:user:inference user:file_upload user:profile user:sessions:claude_code`,
  `2026-12-17 10:43:13 [info] [oauth-v2] nothing usable is held (cold miss), and this read may not sign in, for cacheKey=${KEY}:user:inference`,
  `2026-12-17 10:43:13 [info] [oauth-v2] lookup orgId=${ORG} cacheKey=acct:1111|3333:${ORG}:https://api.anthropic.com:user:profile`,
  `2026-12-17 10:43:13 [info] [oauth-v2] using cached token for orgId=${ORG}`,
];
const PASSED = [
  `2026-12-17 10:43:34 [info] [oauth-v2] performing fresh /authorize for orgId=${ORG}`,
  `2026-12-17 10:43:34 [info] [oauth-v2] joining in-flight mint for orgId=${ORG}`,
  `2026-12-17 10:43:36 [info] [oauth-v2] lookup orgId=${ORG} cacheKey=${KEY}:user:inference user:file_upload user:profile`,
  `2026-12-17 10:43:36 [info] [oauth-v2] using cached token for orgId=${ORG}`,
];
const DIED = "2026-12-17 10:44:01 [error] Cannot start session local_ab12: OAuthError (missing_client_attestation status=400 " +
  "detail=<json error=invalid_request_error code=missing_client_attestation len=203>)";
const START = "2026-12-17 10:45:59 [info] [startup-sign-in] state: {";

test("the token: refused until a later try passes, and the sign-in's own profile token is not the account's (DGO-3572)", () => {
  assert.deepEqual(tokenState(""), { state: null }, "nothing said: unknown");
  assert.deepEqual(tokenState(EXAMPLEX.join("\n")), { state: false, code: "missing_client_attestation", at: "2026-12-17 10:43:06" },
    "Anthropic's 400 is the refusal; «using cached token» answering the PROFILE lookup does not undo it");
  assert.deepEqual(tokenState([...EXAMPLEX, ...PASSED].join("\n")), { state: true, at: "2026-12-17 10:43:36" }, "the later try passed");
  assert.deepEqual(tokenState([...EXAMPLEX, ...PASSED, DIED].join("\n")), { state: false, code: "missing_client_attestation", at: "2026-12-17 10:44:01" },
    "a conversation that died at its start for the token is a refusal too");
  assert.deepEqual(tokenState([...EXAMPLEX, START].join("\n")), { state: null }, "a new start of the app is not judged by its last run");
});

// the HP, 2026-12-27 (DGO-4435): its everyday credential is refused, and its conversations start on a held one
const HELD = [
  "2026-12-27 15:34:03 [info] oauth failed: authorize returned 400 <json error=invalid_request_error code=missing_client_attestation len=203>",
  "2026-12-27 15:45:04 [info] [ccdCredential] everyday credential unavailable (session_stale_relogin); trying a held Remote Control credential",
  "2026-12-27 15:45:04 [info] Starting local session local_42aa in /home/owner/MyDGO",
];
const AGAIN = "2026-12-27 21:00:00 [info] oauth failed: authorize returned 400 <json error=invalid_request_error code=missing_client_attestation len=203>";
const OTHER_ACCOUNT = "2026-12-27 20:00:00 [info] [account] Login-state transition (loggedOut: false → false, uuid: c30fc91b → 949ce7d6)";

test("the token: an app that starts conversations is served, whatever its everyday token was told (DGO-4435)", () => {
  assert.equal(tokenState(HELD[0]).state, false, "refused, and no conversation started since");
  assert.deepEqual(tokenState(HELD.join("\n")), { state: true, at: "2026-12-27 15:45:04" }, "a conversation started after the refusal");
  assert.deepEqual(tokenState([...HELD, AGAIN].join("\n")), { state: true, at: "2026-12-27 15:45:04" },
    "the everyday token refused again says nothing new: conversations start without it");
  assert.deepEqual(tokenState([...HELD, DIED, AGAIN].join("\n")), { state: false, code: "missing_client_attestation", at: "2026-12-27 21:00:00" },
    "a start the app refused is a refusal, and after it an authorize refused counts again");
  assert.deepEqual(tokenState([...HELD, OTHER_ACCOUNT].join("\n")), { state: null },
    "another account's sign-in begins with nothing said: the app cleared its tokens there");
  assert.equal(tokenState([...HELD, OTHER_ACCOUNT, AGAIN].join("\n")).state, false,
    "and it is not vouched for by the conversations of the one before");
  assert.deepEqual(tokenState([...HELD, START].join("\n")), { state: null }, "nor is a new start of the app");
  assert.equal(tokenState([...HELD, START, AGAIN].join("\n")).state, false, "after which an authorize refused counts again");
  assert.equal(tokenState([HELD[0], HELD[2].replace("[info] ", "[info] [renderer] the page said: ")].join("\n")).state, false,
    "the words inside another line are not the app's own start");
});

test("the token: the app's own words around a sign-in are no refusal, nor an error Anthropic did not answer", () => {
  // the HP, which works: «fresh exchange failed (not_logged_in)» around its sign-ins, with no answer of Anthropic's
  assert.deepEqual(tokenState([...PASSED, `2026-12-17 11:00:00 [info] [oauth-v2] fresh exchange failed for orgId=${ORG} (not_logged_in)`].join("\n")),
    { state: true, at: "2026-12-17 10:43:36" });
  assert.deepEqual(tokenState([...PASSED, `2026-12-17 11:00:00 [info] [oauth-v2] fresh exchange failed for orgId=${ORG} (approval_needed)`].join("\n")).state,
    true, "approval_needed on the app's way through claude.ai");
  assert.equal(tokenState([...PASSED, "2026-12-17 11:00:01 [error] Cannot start session local_x: OAuthError (network_error detail=<text len=9>)"].join("\n")).state,
    true, "no 4xx of Anthropic's: not the account");
  // an inference lookup the app answered «nothing usable is held» is answered: a later «using cached» is another lookup's
  assert.equal(tokenState([EXAMPLEX[1], EXAMPLEX[4], EXAMPLEX[5], EXAMPLEX[7]].join("\n")).state, false);
});

test("the token from the app's log on disk, and a start's refusal read only past its mark", () => {
  const h = tmp();
  const logs = path.join(h, ".config", "Claude", "logs");
  assert.deepEqual(desktopToken(h), { state: null }, "no log: unknown");
  assert.equal(logMark(h), 0);
  fs.mkdirSync(logs, { recursive: true });
  fs.writeFileSync(path.join(logs, "main.log"), [...EXAMPLEX, DIED, ""].join("\n"));
  assert.deepEqual(desktopToken(h), { state: false, code: "missing_client_attestation", at: "2026-12-17 10:44:01" });
  const mark = logMark(h);
  assert.equal(startRefused(h, mark), null, "what was written before the start is not its answer");
  fs.appendFileSync(path.join(logs, "main.log"), "2026-12-17 10:45:00 [info] LocalSessions.start:\n" +
    "2026-12-17 10:45:01 [error] Cannot start session local_cd34: OAuthError (missing_client_attestation status=400 detail=<json len=203>)\n");
  assert.deepEqual(startRefused(h, mark), { session: "local_cd34", code: "missing_client_attestation" });
  // another start the app began has not ended: it may still go through — never «unsent» while it may
  fs.appendFileSync(path.join(logs, "main.log"), "2026-12-17 10:45:02 [info] LocalSessions.start:\n");
  assert.equal(startRefused(h, mark), null, "two starts, one refusal");
  // …and one went through in the same seconds: the one asked may be it, slow to show
  fs.appendFileSync(path.join(logs, "main.log"), "2026-12-17 10:45:03 [info] Starting local session local_ef56 in /office\n");
  assert.equal(startRefused(h, mark), null);
  fs.appendFileSync(path.join(logs, "main.log"), [...PASSED, ""].join("\n"));
  assert.equal(desktopToken(h).state, true, "and the account's token held again");
  fs.writeFileSync(path.join(logs, "main.log"), "2026-12-17 11:00:00 [info] a new log\n");
  assert.equal(startRefused(h, mark), null, "a log that rotated under the mark is read from its start, and says nothing");
});

test("a refusal in the background is not «no conversation can start» when the conversation it began left the log's tail", () => {
  const h = tmp(), logs = path.join(h, ".config", "Claude", "logs"), at = (f) => path.join(logs, f);
  fs.mkdirSync(logs, { recursive: true });
  const began = "2026-12-28 13:06:41 [info] Starting local session local_24a6 in /office\n";
  const noise = "2026-12-28 20:10:47 [error] [GitStatusService] Failed to check git status: git ls-files timed out\n".repeat(25000);
  const no = (hour) => `2026-12-29 ${hour}:02:19 [info] oauth failed: authorize returned 400 <json error=invalid_request_error code=missing_client_attestation len=203>\n`;
  assert.ok(noise.length > 2 * 1024 * 1024, "the noise fills the tail");
  fs.writeFileSync(at("main.log"), began + noise + no("04"));
  assert.deepEqual(desktopToken(h), { state: true, at: "2026-12-28 13:06:41" });
  // …the log turned over since: the start is in the file before it
  fs.renameSync(at("main.log"), at("main1.log"));
  fs.writeFileSync(at("main.log"), no("05"));
  assert.equal(desktopToken(h).state, true);
  // a start that Anthropic refused is a refusal, however far back the last good one
  fs.appendFileSync(at("main.log"), "2026-12-29 06:00:00 [error] Cannot start session local_x: OAuthError (missing_client_attestation status=400 detail=<json len=203>)\n");
  assert.equal(desktopToken(h).state, false);
  // …and an app that opened again, and was refused before any conversation, is judged by its own run alone
  fs.writeFileSync(at("main.log"), "2026-12-29 07:00:00 [info] [startup-sign-in] state: {\n" + noise + no("08"));
  assert.equal(desktopToken(h).state, false);
});
