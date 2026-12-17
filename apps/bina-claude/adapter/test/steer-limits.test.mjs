// The door's declaration and its steer (DGO-3301): GET /v1/limits answers without a token, as /v1/health does, and says
// steer: true; a message sent with `steer` goes to the driver at once — never held in the line, never refused 501 — and
// carries the driver's steer mark in its envelope, while a message without it carries none. The real server on a fake
// app home and a fake `docker` that records each call and the text the driver was given (nothing is pressed).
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
const TOKEN = "t".repeat(40);
const ENVELOPE = "⁣bina-envelope⁣";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// the driver's call and its stdin recorded; it answers «sent» for a send, nothing pressed
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), verb = argv[argv.indexOf("send")] ? "send" : argv.find((a) => ["live", "reap", "new"].includes(a));
let input = "";
process.stdin.on("data", (d) => { input += d; });
process.stdin.on("end", () => {
  fs.appendFileSync(path.join(process.env.FAKE_ROOT, "calls.jsonl"), JSON.stringify({ verb, sid: argv[argv.indexOf("send") + 1], input }) + "\\n");
  process.stdout.write(JSON.stringify(verb === "send" ? { ok: true, id: argv[argv.indexOf("send") + 1] } : { ok: true, dead: [] }) + "\\n");
});
if (process.stdin.isTTY || verb !== "send") process.stdin.emit("end");
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "steer-door-"));
  const state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
  for (const d of [state, bin, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  fs.writeFileSync(path.join(recs, "local_s.json"), JSON.stringify({ sessionId: "local_s", cliSessionId: "cli-s", title: "s", createdAt: Date.now() }));
  // the session in its own turn, as the app's live file says it
  fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_s.json"), JSON.stringify({ hostSessionId: "local_s", status: "busy", startedAt: Date.now() }));
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_MAX_TURNS: "4" } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) {
    try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); }
  }
  const call = async (p, body, auth = true) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
                                      headers: { ...(auth ? { authorization: `Bearer ${TOKEN}` } : {}), ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const sends = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean)
    .map((l) => JSON.parse(l)).filter((c) => c.verb === "send"); } catch { return []; } };
  return { call, sends, log: () => err, stop: () => child.kill("SIGKILL") };
}

test("the door declares what it can do, with no token, and steer is true", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const l = await a.call("/v1/limits", null, false);
  assert.equal(l.status, 200, a.log());
  assert.deepEqual(l.json, { concurrency: 4, headless: false, steer: true, receipts: true, first_words: "transcript" });
  // the door and the app's declaration (app.json, the capability's `limits`) say the same; the cap is the office's env
  const declared = JSON.parse(fs.readFileSync(path.join(HERE, "..", "..", "app.json"), "utf8")).capabilities
    .find((c) => c.limits).limits;
  for (const k of ["headless", "steer", "receipts", "first_words"]) assert.equal(l.json[k], declared[k], `app.json limits.${k}`);
});

test("a steer goes to the driver at once with its mark; a message without it carries none", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const s = await a.call("/v1/sessions/local_s/messages", { text: "join this turn", steer: true });
  assert.equal(s.status, 202, JSON.stringify(s.json) + a.log());
  assert.deepEqual([s.json.steered, s.json.queue, s.json.queued], [true, 0, undefined], "taken now, never held in the line");
  const steered = a.sends().find((c) => c.input.endsWith("join this turn"));
  assert.ok(steered, "the driver was asked to send it");
  assert.equal(steered.sid, "local_s");
  assert.ok(steered.input.startsWith(ENVELOPE + JSON.stringify({ steer: true }) + "\n"), "the driver reads its steer mark");
  const plain = await a.call("/v1/sessions/local_s/messages", { text: "a plain one", queue: false });
  assert.notEqual(plain.status, 501, "never «not offered»");
  const c = a.sends().find((x) => x.input.endsWith("a plain one"));
  if (c) assert.ok(!c.input.includes("steer"), "a message without steer carries no mark");
});
