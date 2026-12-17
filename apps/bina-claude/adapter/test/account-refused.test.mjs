// An account Anthropic refused a token (DGO-3572; Examplex, 2026-12-17): the app's new account was signed in, every token
// it asked for was refused («missing_client_attestation») and every conversation died at its start, while the door said
// «signed in» and its health «ok», and a message from the phone was answered «not-confirmed» — «not known whether
// sent». Here: such a start is 409 account-refused with Anthropic's code, health is not ok and says why, and both come
// back once the app's log says the account's token is held again. The real server on a fake app home and a fake `docker`
// whose `new` writes the app's own refusal into its log and answers as the drive did there.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "r".repeat(40);
const ORG = "0000aaaa-0000-4000-8000-000000000001";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// `new` logs that it ran, writes into the app's log what FAKE_NEW_LOG says (the app's own lines for that start), and
// answers as the drive did on Examplex (Return pressed, no conversation showed the words)
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const done = () => {
  if (argv.indexOf("new") >= 0) {
    fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ verb: "new" }) + "\\n");
    fs.appendFileSync(path.join(root, "desk/.config/Claude/logs/main.log"), process.env.FAKE_NEW_LOG.replace(/\\\\n/g, "\\n"));
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: false, code: "not-confirmed",
      error: "Return pressed, but no new session shows the text yet — look at the app's screen" }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [], session: true }) + "\\n");
};
if (argv.indexOf("new") >= 0) process.stdin.on("end", done); else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(newLog) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "refused-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog"), logs = path.join(desk, ".config", "Claude", "logs");
  for (const d of [state, bin, cat, logs, path.join(desk, ".config/Claude/claude-code-sessions/x/y"), path.join(desk, ".claude", "sessions"),
                   path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }] } } }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  // signed in (its claude.ai cookie), and nothing said yet about the account's token
  fs.writeFileSync(path.join(desk, ".config", "Claude", "Cookies"), "SQLite format 3\0 .claude.ai sessionKey v10…");
  fs.writeFileSync(path.join(logs, "main.log"), "2026-12-17 10:42:00 [info] Starting app {\n");
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO), FAKE_NEW_LOG: newLog,
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_WINDOWS: "0", BINA_CLAUDE_LINE_EVERY_MS: "100" } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); } }
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const news = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).length; } catch { return 0; } };
  const appLog = (lines) => fs.appendFileSync(path.join(logs, "main.log"), lines.join("\n") + "\n");
  return { call, news, appLog, log: () => err, stop: () => child.kill("SIGKILL") };
}

// the app's lines for one start Anthropic refused (Examplex 10:42:40, the ids made up)
const REFUSED_START = [
  `2026-12-17 10:42:40 [info] [oauth-v2] performing fresh /authorize for orgId=${ORG}`,
  "2026-12-17 10:42:40 [info] oauth failed: authorize returned 400 <json error=invalid_request_error code=missing_client_attestation len=203>",
  `2026-12-17 10:42:40 [info] [oauth-v2] fresh exchange failed for orgId=${ORG} (missing_client_attestation)`,
  "2026-12-17 10:42:40 [error] Cannot start session local_a2cd: OAuthError (missing_client_attestation status=400 detail=<json len=203>)",
  "",
].join("\\n");

test("a start Anthropic refused the account for is 409 account-refused with its code, and health says it until the token holds", async (t) => {
  const a = await adapter(REFUSED_START);
  t.after(a.stop);
  const before = (await a.call("/v1/health")).json;
  assert.equal(before.login.logged_in, true, "signed in: its cookie");
  assert.deepEqual(before.login.token, { state: null }, "nothing said about the token yet");
  const r = await a.call("/v1/sessions", { text: "היי" });
  assert.equal(r.status, 409, JSON.stringify(r.json) + a.log());
  assert.equal(r.json.code, "account-refused", "said as what it is, not «not-confirmed»");
  assert.equal(r.json.refused, "missing_client_attestation", "Anthropic's own code, for the screen's words");
  assert.match(r.json.error, /^nothing was sent: Anthropic refused .* \(missing_client_attestation\), so the app could not start local_a2cd/);
  // the words a queued start's promise reads its code back from (lineFailed: the line's Error carries words only)
  assert.equal((/a token \(([a-z_]+)\)/.exec(r.json.error) || [])[1], "missing_client_attestation");
  assert.equal(a.news(), 1, "the start went to the drive once: a direct start is retried by nobody");
  assert.match(a.log(), /a new conversation refused \(cold; account-refused\)/, "and the door's log says it in one line");
  const h = (await a.call("/v1/health")).json;
  assert.equal(h.ok, false, "a refused account is no door");
  assert.equal(h.code, "account-refused");
  assert.equal(h.refused, "missing_client_attestation");
  assert.equal(h.login.logged_in, true, "still signed in: the relay and עזריה's door read «signed out» from this");
  assert.deepEqual(h.login.token, { state: false, code: "missing_client_attestation", at: "2026-12-17 10:42:40" });
  assert.match(h.error, /update the app's image \(DGO-3574\)/);
  // a later try passed: the account's inference token held
  a.appLog([`2026-12-17 10:43:36 [info] [oauth-v2] lookup orgId=${ORG} cacheKey=acct:1|2:${ORG}:https://api.anthropic.com:user:inference user:profile`,
            `2026-12-17 10:43:36 [info] [oauth-v2] using cached token for orgId=${ORG}`]);
  const after = (await a.call("/v1/health")).json;
  assert.equal(after.ok, true, JSON.stringify(after.error));
  assert.equal(after.code, undefined);
  assert.equal(after.login.token.state, true);
});

test("a start that failed for another reason keeps the drive's own answer", async (t) => {
  const a = await adapter("2026-12-17 10:50:00 [info] LocalSessions.start:\\n");
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "hello" });
  assert.equal(r.json.code, "not-confirmed", JSON.stringify(r.json));
  assert.equal(r.json.refused, undefined);
  assert.equal((await a.call("/v1/health")).json.ok, true, "nothing said about the token: health as before");
});
