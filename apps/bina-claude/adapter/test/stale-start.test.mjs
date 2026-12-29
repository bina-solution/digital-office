// A conversation never started on a sign-in claude.ai refuses as too old (DGO-3526; Exampleu, 2026-12-15): the app latched
// the refusal at 16:07:46, the office started two conversations at 17:07 that the app refused, and at 17:12:55 the app
// signed itself out and came back on the previous account. Here: the real server on a fake app home whose log holds
// Exampleu's own lines, a fake `docker` that counts every `new` and `send`, and a fake notifications app that stamps
// what it is posted. A start on the block reaches nothing; the notice, naming the account to choose, is out before the
// app's logout is written; a start on a latch alone still goes (the newer app opens it on a held credential), and the
// app's own refusal of it blocks the next one.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "s".repeat(40);
const DEV = "0aaaaaa4-0004-4004-8004-000000000004", ORG = "0aaaaaa7-0007-4007-8007-000000000007";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const LATCHED = [
  "2026-12-15 16:07:40 [info] [startup-sign-in] state: {",
  `2026-12-15 16:07:45 [info] [account] Login-state transition (loggedOut: false → false, uuid: 0aaaaaa5-0005-4005-8005-000000000005 → ${DEV}), clearing oauth cache`,
  "2026-12-15 16:07:46 [info] oauth: /authorize not sent: the server says this sign-in is too old (session_stale_relogin), so the person must sign in again",
  `2026-12-15 16:07:52 [info] [oauth-v2] short-circuiting fresh /authorize on latched session_stale_relogin for cacheKey=acct:${DEV}|x:${ORG}:https://api.anthropic.com:user:inference`,
];
const REFUSED = [
  "2026-12-15 17:07:19 [info] LocalSessions.start:",
  "2026-12-15 17:07:19 [warn] Cannot get base query config: oauth failed (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
  "2026-12-15 17:07:19 [error] Cannot start session local_68bacf03-b62e-4912-8e82-fce402ca5ef9: OAuthError (session_stale_relogin detail=GET /authorize reports this sign-in as too old)",
];
const LOGOUT = [
  "2026-12-15 17:12:55 [info] [account] Navigated to /logout, synthesizing logged-out",
  `2026-12-15 17:12:55 [info] [account] Login-state transition (loggedOut: false → true, uuid: ${DEV} → <none>), clearing oauth cache`,
];

// `new` writes the app's own refusal into its log (FAKE_NEW_LOG) and answers as the drive does for a start that made no
// session; `send` answers sent. Every call is counted by its verb
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
const verb = ["new", "send"].find((v) => argv.includes(v));
const done = () => {
  if (verb) fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ verb }) + "\\n");
  if (verb === "new") {
    fs.appendFileSync(path.join(root, "desk/.config/Claude/logs/main.log"), process.env.FAKE_NEW_LOG.replace(/\\\\n/g, "\\n"));
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: false, code: "not-confirmed",
      error: "Return pressed, but no new session shows the text yet — look at the app's screen" }) + "\\n");
  }
  if (verb === "send") return process.stdout.write(JSON.stringify({ ok: true, id: argv[argv.indexOf("send") + 1] }) + "\\n");
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [], session: true }) + "\\n");
};
if (verb) { process.stdin.on("data", () => {}); process.stdin.on("end", done); } else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

// the notifications app: every post kept with the moment it came
async function notifications(t) {
  const posts = [];
  const srv = http.createServer((req, res) => {
    let b = "";
    req.on("data", (d) => { b += d; });
    req.on("end", () => { posts.push({ at: Date.now(), url: req.url, body: b ? JSON.parse(b) : {} }); res.end(JSON.stringify({ id: posts.length })); });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  t.after(() => srv.close());
  return { url: `http://127.0.0.1:${srv.address().port}`, posts };
}

async function adapter(t, lines, newLog = "") {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "stale-door-")), state = path.join(root, "state"), desk = path.join(root, "desk");
  const bin = path.join(root, "bin"), cat = path.join(desk, ".claude", "cache", "model-catalog"), logs = path.join(desk, ".config", "Claude", "logs");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions", DEV, ORG);
  for (const d of [state, bin, cat, logs, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }] } } }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  // signed in — its claude.ai cookie on the disk all along, as on Exampleu — on dev@exampleu, whose address the record names
  fs.writeFileSync(path.join(desk, ".config", "Claude", "Cookies"), "SQLite format 3\0 .claude.ai sessionKey v10…");
  fs.writeFileSync(path.join(desk, ".config", "Claude", "config.json"), JSON.stringify({ lastKnownAccountUuid: DEV }));
  fs.writeFileSync(path.join(desk, ".claude.json"), JSON.stringify({ oauthAccount: { accountUuid: DEV, emailAddress: "person13@example.com" } }));
  // two sessions: local_gone, whose process is gone (a message makes the app start it again), and local_up, whose is up
  for (const id of ["local_gone", "local_up"]) {
    fs.writeFileSync(path.join(recs, `${id}.json`), JSON.stringify({ sessionId: id, cliSessionId: `cli-${id}`, title: id, createdAt: Date.now() }));
  }
  fs.writeFileSync(path.join(desk, ".claude", "sessions", "1.json"), JSON.stringify({ hostSessionId: "local_up", status: "idle", startedAt: Date.now() }));
  fs.writeFileSync(path.join(logs, "main.log"), lines.join("\n") + "\n");
  const note = await notifications(t);
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO), FAKE_NEW_LOG: newLog,
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), NOTIFICATIONS_URL: note.url, BINA_CLAUDE_SIGNIN_WATCH_MS: "3600000",
    DEPLOYMENT_NAME: "exampleu", BINA_CLAUDE_HOME_FOLDER: "off", BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_STOPS: "off",
    BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0", BINA_CLAUDE_WINDOWS: "0", BINA_CLAUDE_LINE_EVERY_MS: "100" } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  t.after(() => child.kill("SIGKILL"));
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); } }
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const calls = (verb) => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean)
    .map((l) => JSON.parse(l)).filter((c) => c.verb === verb).length; } catch { return 0; } };
  const appLog = (more) => fs.appendFileSync(path.join(logs, "main.log"), more.join("\n") + "\n");
  const stale = async () => { for (let i = 0; i < 60; i++) { const p = note.posts.find((x) => /^signed-out-stale-/.test(x.body.source_id || "")); if (p) return p; await sleep(50); } return null; };
  return { call, calls, appLog, stale, posts: note.posts, log: () => err };
}

test("a start on a sign-in the app already refused one on reaches nothing; the notice names the account; the app's own logout reads as a sign-out", async (t) => {
  const a = await adapter(t, [...LATCHED, ...REFUSED]);
  const r = await a.call("/v1/sessions", { text: "msg 351" });
  assert.equal(r.status, 409, JSON.stringify(r.json) + a.log());
  assert.equal(r.json.code, "signin-stale");
  assert.match(r.json.error, /^nothing was sent: claude\.ai refuses this app's sign-in as too old \(session_stale_relogin, since 2026-12-15 16:07:46/);
  assert.match(r.json.error, /choosing dev@exampleu\.co\.il/, "the account to choose");
  assert.match(r.json.error, /refused local_68bacf03-b62e-4912-8e82-fce402ca5ef9 on it at 2026-12-15 17:07:19/);
  assert.equal(a.calls("new"), 0, "the app was never asked: nothing typed, no LocalSessions.start");
  const notice = await a.stale();
  assert.ok(notice, "the notice went out with the refusal, not a minute later: " + a.log());
  assert.equal(notice.body.level, "error", "it rings the owner's phone");
  assert.equal(notice.body.link, "/#/m/bina-claude", "the desktop tile's link");
  assert.match(notice.body.body, /בחר בחשבון dev@exampleu\.co\.il/);
  assert.match(notice.body.body_en, /already refused to open a session on it/);
  // a message to a session whose process is gone would make the app start it: refused, never queued
  const gone = await a.call("/v1/sessions/local_gone/messages", { text: "hi" });
  assert.equal(gone.status, 409, JSON.stringify(gone.json));
  assert.equal(gone.json.code, "signin-stale");
  assert.equal(a.calls("send"), 0);
  assert.match(a.log(), /a new conversation refused \(a sign-in too old; signin-stale\)/);
  assert.equal(a.posts.filter((p) => /^signed-out-stale-/.test(p.body.source_id || "")).length, 1, "one notice for the incident");
  // should the app log itself out all the same (a start from its own screen), its word is the answer: its cookie is
  // still on disk, as on Exampleu from 17:12:55 to 19:49:57, and the DGO reads «signed out», naming the account to choose
  a.appLog(LOGOUT);
  const h = (await a.call("/v1/health")).json;
  assert.equal(h.login.logged_in, false, JSON.stringify(h.login));
  assert.match(h.login.how, /^the app signed itself out at 2026-12-15 17:12:55 \(its log\), though its cookie is still on disk/);
  assert.match(h.login.how, /choosing dev@exampleu\.co\.il$/);
});

test("health says the block: no door, with the account the DGO recorded; latched alone it stays a door", async (t) => {
  const a = await adapter(t, [...LATCHED, ...REFUSED]);
  const h = (await a.call("/v1/health")).json;
  assert.equal(h.ok, false);
  assert.equal(h.code, "signin-stale");
  assert.equal(h.login.logged_in, true, "its cookie is there: the relay reads «signed out» from this");
  assert.equal(h.login.stale.blocked, true);
  assert.equal(h.login.stale.since, "2026-12-15 16:07:46");
  assert.equal(h.login.account.uuid, DEV);
  assert.equal(h.login.account.email, "person13@example.com");
  const b = await adapter(t, LATCHED);
  const hb = (await b.call("/v1/health")).json;
  assert.equal(hb.ok, true, JSON.stringify(hb.error));
  assert.equal(hb.login.stale.blocked, false);
});

test("a start on a latch alone goes to the app; its refusal there blocks the next one, which reaches nothing", async (t) => {
  const a = await adapter(t, LATCHED, REFUSED.join("\\n") + "\\n");
  const first = await a.call("/v1/sessions", { text: "first" });
  assert.equal(a.calls("new"), 1, "latched alone: the newer app opens it on a held credential, so it is tried");
  assert.equal(first.status, 409, JSON.stringify(first.json));
  assert.equal(first.json.code, "signin-stale", "the app's refusal said as what it is, never «not-confirmed»");
  assert.ok(await a.stale(), "and the notice at once");
  const second = await a.call("/v1/sessions", { text: "second" });
  assert.equal(second.json.code, "signin-stale");
  assert.equal(a.calls("new"), 1, "the second start never reached the app");
  const up = await a.call("/v1/sessions/local_up/messages", { text: "hi" });
  assert.ok(up.status < 300, "a session whose process is up takes its message: " + JSON.stringify(up.json));
  assert.equal(a.calls("send"), 1);
});

test("a sign-in again ends the block: the next start goes to the app", async (t) => {
  const a = await adapter(t, [...LATCHED, ...REFUSED, ...LOGOUT,
    `2026-12-15 19:49:57 [info] [account] Login-state transition (loggedOut: true → false, uuid: ${DEV} → ${DEV}), clearing oauth cache`]);
  await a.call("/v1/sessions", { text: "after the sign-in" });
  assert.equal(a.calls("new"), 1);
  assert.equal((await a.call("/v1/health")).json.login.stale, undefined);
});
