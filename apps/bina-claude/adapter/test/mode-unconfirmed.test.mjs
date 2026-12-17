// A cold start in a mode the app asks its person to confirm («Bypass all permissions?», the drive's `mode-unconfirmed`;
// DGO-3347's 3+1 trial, 2026-12-14 22:05–22:07Z): answered 409 in the drive's own line — and the NEXT cold start in that
// mode is refused at once, nothing driven, instead of raising the dialog again for every lane (the conductor: «make the
// door refuse such an open at once, in one line, instead of waiting behind it»). A start that asks no mode still goes.
// The real server on a fake app home and a fake `docker` whose `new` answers as FAKE_NEW_FAIL says.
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
const TOKEN = "u".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// `new` logs what it was asked (the envelope's `set`) and answers as FAKE_NEW_FAIL says — the drive's refusal, by its code
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify(o) + "\\n");
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const done = () => {
  if (argv.indexOf("new") >= 0) {
    const head = input.startsWith("\\u2063bina-envelope\\u2063") ? JSON.parse(input.slice(15).split("\\n")[0]) : {};
    log({ verb: "new", set: head.set || {} });
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: false, code: process.env.FAKE_NEW_FAIL,
      error: "nothing was sent: the app asked «Bypass all permissions?» for this workspace — cancelled by its own «Cancel»: nothing changed; only its person can say yes" }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
};
if (argv.indexOf("new") >= 0) process.stdin.on("end", done); else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(extra = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "mode-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog");
  for (const d of [state, bin, cat, path.join(desk, ".config/Claude/claude-code-sessions/x/y"), path.join(desk, ".claude", "sessions"),
                   path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }] } } }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO), FAKE_NEW_FAIL: "mode-unconfirmed",
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_WINDOWS: "0", BINA_CLAUDE_LINE_EVERY_MS: "100", ...extra } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); } }
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const news = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)).filter((c) => c.verb === "new"); } catch { return []; } };
  return { call, news, log: () => err, stop: () => child.kill("SIGKILL") };
}

test("a cold start the app asks to confirm is 409 mode-unconfirmed, and the next one in that mode is refused at once", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const first = await a.call("/v1/sessions", { text: "lane 2", mode: "bypassPermissions" });
  assert.equal(first.status, 409, JSON.stringify(first.json) + a.log());
  assert.equal(first.json.code, "mode-unconfirmed");
  assert.match(first.json.error, /Bypass all permissions\?/);
  assert.equal(a.news().length, 1, "the first went to the drive");
  assert.equal(a.news()[0].set.mode, "bypassPermissions", "asked in that mode");
  const t0 = Date.now();
  const second = await a.call("/v1/sessions", { text: "lane 3", mode: "bypassPermissions" });
  assert.equal(second.status, 409, JSON.stringify(second.json));
  assert.equal(second.json.code, "mode-unconfirmed");
  assert.match(second.json.error, /only its person can say yes/, "the same line: the person's step");
  assert.match(second.json.error, /not asked again before/);
  assert.ok(Date.now() - t0 < 2000, "at once");
  assert.equal(a.news().length, 1, "nothing driven: no dialog raised again");
  const h = await a.call("/v1/health");
  assert.equal(h.json.mode_unconfirmed && h.json.mode_unconfirmed.mode, "bypassPermissions", "health says it");
  const plain = await a.call("/v1/sessions", { text: "his own, no mode" });
  assert.equal(a.news().length, 2, `a start that asks no mode still goes to the drive (${plain.status})`);
});

test("the hold is the mode's: a start in another mode still goes to the drive", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  await a.call("/v1/sessions", { text: "lane 2", mode: "bypassPermissions" });
  await a.call("/v1/sessions", { text: "plan it", mode: "plan" });
  assert.deepEqual(a.news().map((c) => c.set.mode), ["bypassPermissions", "plan"]);
});
