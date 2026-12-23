// A cold start the app opened in ANOTHER permission mode than asked (DGO-3863). On a screen whose mode cannot be set the
// drive presses nothing for a bypassPermissions start and reads back what the app recorded: `mode_mismatch`. Measured on
// Examplex 2026-12-20: 0 of 241 sessions ever bypassPermissions, and the door handed every one on as asked, without a word.
// Narrower than asked: said (one line, /v1/health, the session's row, the start's answer), the session kept. Wider, or
// not known under a narrower ask: refused 409 «mode-mismatch» (direct or through the line) and its turn stopped, as
// another model is. Not known under bypassPermissions, the widest: said. A start that asks no mode: nothing.
// The real server on a fake app home and a fake `docker` whose `new` answers as FAKE_MODE_GOT says.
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

// `new` logs what it was asked and answers ok with a session whose recorded mode is FAKE_MODE_GOT («none»: no mode in the
// record) — `mode_mismatch` when that is not the mode asked, as desktop/drive `new` does; `cancel` is logged.
// FAKE_KEYS_MS: its keys hold the hand that long
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify(o) + "\\n");
const wait = (ms) => new Promise((r) => setTimeout(r, Number(ms) || 0));
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const done = async () => {
  const at = (v) => argv.indexOf(v);
  if (at("new") >= 0) {
    const head = input.startsWith("\\u2063bina-envelope\\u2063") ? JSON.parse(input.slice(15).split("\\n")[0]) : {};
    const n = fs.existsSync(path.join(root, "calls.jsonl")) ? fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").split("\\n").filter((l) => l.includes('"new"')).length : 0;
    const asked = (head.set || {}).mode, got = process.env.FAKE_MODE_GOT === "none" ? null : process.env.FAKE_MODE_GOT;
    const id = "local_" + String(n).padStart(8, "0") + "-0000-4000-8000-000000000000";
    log({ verb: "new", set: head.set || {}, id });
    await wait(process.env.FAKE_KEYS_MS);          // its keys hold the hand: a start asked meanwhile waits in the line
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: true, id, ...(got ? { mode: got } : {}),
      ...(asked && got !== asked ? { mode_mismatch: { asked, got } } : {}) }) + "\\n");
  }
  if (at("cancel") >= 0) {
    log({ verb: "cancel", sid: argv[at("cancel") + 1] });
    return process.stdout.write(JSON.stringify({ ok: true, cancelled: true }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
};
if (at0()) process.stdin.on("end", done); else done();
function at0() { return argv.indexOf("new") >= 0; }
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(extra = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "modeoff-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog");
  for (const d of [state, bin, cat, path.join(desk, ".config/Claude/claude-code-sessions/x/y"), path.join(desk, ".claude", "sessions"),
                   path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [{ id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }] } } }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO), FAKE_MODE_GOT: "auto",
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
  const calls = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };
  const until = async (f, ms = 5000) => { const t = Date.now() + ms; while (Date.now() < t) { if (await f()) return true; await sleep(50); } return false; };
  // the app's record of a session the fake `new` made: what GET /v1/sessions/<id> reads
  const record = (id, mode) => fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", `${id}.json`),
    JSON.stringify({ sessionId: id, cliSessionId: id.slice(6), createdAt: Date.now(), lastActivityAt: Date.now(), cwd: "/office",
                     title: "t", permissionMode: mode, model: "claude-opus-5-5", completedTurns: 0 }));
  return { call, calls, until, record, log: () => err, stop: () => child.kill("SIGKILL") };
}

test("a start the app opened in a NARROWER mode than asked is said: its answer, health, its row and one line; kept", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "lane 2", mode: "bypassPermissions" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.deepEqual(r.json.mode_mismatch, { asked: "bypassPermissions", got: "auto" }, "the start's own answer says it");
  assert.equal(a.calls().filter((c) => c.verb === "cancel").length, 0, "nothing stopped: the work goes on");
  assert.match(a.log(), /opened it in «auto», not in the asked «bypassPermissions»/, "one line in the door's log");
  const h = await a.call("/v1/health");
  assert.equal(h.json.mode_mismatch && h.json.mode_mismatch.id, r.json.id, JSON.stringify(h.json.mode_mismatch));
  assert.equal(h.json.mode_mismatch.got, "auto");
  assert.equal(h.json.mode_mismatch.count, 1);
  a.record(r.json.id, "auto");
  const row = await a.call(`/v1/sessions/${r.json.id}`);
  assert.deepEqual(row.json && row.json.mode_mismatch, { asked: "bypassPermissions", got: "auto" }, JSON.stringify(row.json));
  const again = await a.call("/v1/sessions", { text: "lane 3", mode: "bypassPermissions" });
  assert.equal(again.status, 201);
  assert.equal((await a.call("/v1/health")).json.mode_mismatch.count, 2, "counted");
});

test("a start the app opened in a WIDER mode than asked is refused 409 mode-mismatch, and its turn stopped", async (t) => {
  const a = await adapter({ FAKE_MODE_GOT: "bypassPermissions" });
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "plan it", mode: "plan" });
  assert.equal(r.status, 409, JSON.stringify(r.json) + a.log());
  assert.equal(r.json.code, "mode-mismatch");
  assert.match(r.json.error, /«bypassPermissions», not in the asked «plan»/);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "cancel")), "its turn's stop is asked" + a.log());
  assert.equal((await a.call("/v1/health")).json.mode_mismatch, undefined, "a refusal is not a said start");
});

test("a mode the record does not say is refused under a narrower ask, and said under the widest (nothing is wider)", async (t) => {
  const a = await adapter({ FAKE_MODE_GOT: "none" });
  t.after(a.stop);
  // the widest first: the narrow one's stop holds the hand a moment, and a start asked then waits in the line (202)
  const widest = await a.call("/v1/sessions", { text: "lane 2", mode: "bypassPermissions" });
  assert.equal(widest.status, 201, "the second reader: never every lane stopped for a field the app left out " + JSON.stringify(widest.json));
  assert.deepEqual(widest.json.mode_mismatch, { asked: "bypassPermissions", got: null }, "said as not known");
  assert.equal(a.calls().filter((c) => c.verb === "cancel").length, 0, "nothing stopped under the widest");
  const narrow = await a.call("/v1/sessions", { text: "plan it", mode: "plan" });
  assert.equal(narrow.status, 409, JSON.stringify(narrow.json));
  assert.equal(narrow.json.code, "mode-mismatch");
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "cancel")), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "cancel").length, 1, "only the narrow one stopped");
});

test("a start that waited in the line and came back in a wider mode: 409 as the direct one, its read says why", async (t) => {
  // the first start holds the hand 1.5 s at its keys: the second, asked meanwhile, waits in the line (the second reader:
  // the line's refusal ended as 502, a status its sender repeats, while the direct start answers 409)
  const a = await adapter({ FAKE_MODE_GOT: "bypassPermissions", FAKE_KEYS_MS: "1500" });
  t.after(a.stop);
  const first = a.call("/v1/sessions", { text: "lane 2", mode: "bypassPermissions" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), a.log());
  const q = await a.call("/v1/sessions", { text: "plan it", mode: "plan" });
  assert.deepEqual([q.status, q.json && q.json.queued], [202, true], "it waits in the line: " + JSON.stringify(q.json));
  assert.equal((await first).status, 201, "asked bypass, got bypass");
  let read = null;
  assert.ok(await a.until(async () => { read = (await a.call(`/v1/sessions/${q.json.id}`)).json; return read && read.failed; }, 10000),
            "the line started it: " + a.log());
  assert.equal(read.failed, "mode-mismatch");
  const retry = await a.call(`/v1/sessions/${q.json.id}/messages`, { text: "plan it" });
  assert.deepEqual([retry.status, retry.json && retry.json.code], [409, "mode-mismatch"], JSON.stringify(retry.json));
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "cancel")), "its turn stopped: " + a.log());
});

test("a start that asks no mode is never a mismatch, whatever mode the app gives it", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "his own, no mode" });
  assert.equal(r.status, 201, JSON.stringify(r.json));
  assert.equal(r.json.mode_mismatch, undefined);
  assert.equal((await a.call("/v1/health")).json.mode_mismatch, undefined);
  assert.doesNotMatch(a.log(), /not in the asked/);
});
