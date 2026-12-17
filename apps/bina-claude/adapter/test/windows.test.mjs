// A session's own window (DGO-3303): a session the office sends to often gets a window of its own (the drive's
// `popout`), opened only while the hand is free, within a cap from the app container's room, and closed by its own
// «Close» (`unpop`) once its session has been idle a while. The real server on a fake app home and a fake `docker` that
// keeps the drive's record of windows (.bina-claude-popouts.json) as the drive does.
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
const TOKEN = "w".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const MB = 1048576;
const SIDS = ["local_w1", "local_w2"];

const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT, desk = process.env.FAKE_DESK;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ ...o, t: Date.now() }) + "\\n");
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write(process.env.FAKE_MEM + "\\n"); process.exit(0); }
const rec = path.join(desk, ".bina-claude-popouts.json");
const wins = () => { try { return JSON.parse(fs.readFileSync(rec, "utf8")); } catch { return {}; } };
let input = "";
process.stdin.on("data", (d) => { input += d; });
const at = (v) => argv.indexOf(v);
const done = () => {
  if (at("popout") >= 0 && process.env.FAKE_POPOUT_RESTORED) {   // the app keeps it in a window it restored
    log({ verb: "popout", sid: argv[at("popout") + 1], restored: true });
    return process.stdout.write(JSON.stringify({ ok: false, code: "restored", id: argv[at("popout") + 1], error: "the app already keeps this session in a window of its own" }) + "\\n");
  }
  if (at("popout") >= 0) {
    const sid = argv[at("popout") + 1], w = wins();
    w[sid] = { xid: String(9000 + Object.keys(w).length), at: Date.now() };
    fs.writeFileSync(rec, JSON.stringify(w));
    log({ verb: "popout", sid });
    return process.stdout.write(JSON.stringify({ ok: true, id: sid, window: w[sid].xid }) + "\\n");
  }
  if (at("unpop") >= 0) {
    const sid = argv[at("unpop") + 1], w = wins();
    delete w[sid];
    fs.writeFileSync(rec, JSON.stringify(w));
    log({ verb: "unpop", sid });
    return process.stdout.write(JSON.stringify({ ok: true, id: sid, closed: true }) + "\\n");
  }
  if (at("send") >= 0) {
    const sid = argv[at("send") + 1];
    log({ verb: "send", sid, input });
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: true, id: sid }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
};
if (at("send") >= 0) process.stdin.on("end", done); else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(mem, extra = {}, pre = null) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "windows-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
  for (const d of [state, bin, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  for (const id of SIDS) {
    fs.writeFileSync(path.join(recs, id + ".json"), JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: id, createdAt: Date.now() - 3600000, completedTurns: 2 }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", id + ".json"), JSON.stringify({ hostSessionId: id, status: "idle", startedAt: Date.now() }));
  }
  if (pre) pre(desk);
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, FAKE_DESK: desk, FAKE_MEM: mem, ...officeEnv(REPO),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_LINE_EVERY_MS: "100", BINA_CLAUDE_WINDOW_ROUND_MS: "300", ...extra } });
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
  const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return true; await sleep(100); } return false; };
  return { call, calls, until, desk, log: () => err, stop: () => child.kill("SIGKILL") };
}

const ROOMY = `${2000 * MB}\n${6144 * MB}`, SHORT = `${5800 * MB}\n${6144 * MB}`;

test("the window cap is the container's room over the floor at 50 MB a window, never more than its most, none when short", async () => {
  const { windowCap } = await import("../server.mjs");
  assert.equal(windowCap({ current: 2000, max: 6144 }, 4), 4);
  assert.equal(windowCap({ current: 5500, max: 6144 }, 4), 0, "644 MB of room is short (boxOf): none");
  assert.equal(windowCap({ current: 4950, max: 6144 }, 4), 4, "1,194 MB of room: 13 fit, its most 4");
  assert.equal(windowCap(null, 4), 0, "not measured: none");
  assert.equal(windowCap({ current: 2000, max: 6144 }, 0), 0, "switched off");
});

test("a session sent to twice gets its own window in the next quiet round — the other, sent to once, does not", async (t) => {
  const a = await adapter(ROOMY);
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  await a.call(`/v1/sessions/local_w2/messages`, { text: "once" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "popout")), a.log());
  await sleep(1000);
  assert.deepEqual(a.calls().filter((c) => c.verb === "popout").map((c) => c.sid), ["local_w1"]);
  assert.equal((await a.call("/v1/health")).json.windows.open, 1);
});

test("a session the app keeps in a window it restored is asked once, then left be its while — said once, never every round", async (t) => {
  const a = await adapter(ROOMY, { FAKE_POPOUT_RESTORED: "1", BINA_CLAUDE_WINDOW_IDLE_MS: "60000" });
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "popout")), a.log());
  await sleep(1500);                                      // five more rounds of 300 ms
  assert.equal(a.calls().filter((c) => c.verb === "popout").length, 1, "asked once: " + a.log());
  assert.equal((a.log().match(/local_w1 is in a window the app restored at its launch, on no record here — not asked again for 1 min/g) || []).length, 1, a.log());
  const r = await a.call(`/v1/sessions/local_w1/window`, {});
  assert.equal(r.status, 409, "a state, not a driver failure: " + JSON.stringify(r.json));
  assert.equal(r.json.code, "restored");
});

test("once its while is over, a session left be for a restored window is asked again — the rounds ran all along", async (t) => {
  const a = await adapter(ROOMY, { FAKE_POPOUT_RESTORED: "1", BINA_CLAUDE_WINDOW_IDLE_MS: "1000" });
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  assert.ok(await a.until(() => a.calls().filter((c) => c.verb === "popout").length >= 2, 6000), a.log());
  const [p1, p2] = a.calls().filter((c) => c.verb === "popout");
  assert.ok(p2.t - p1.t >= 900, `not before its while: ${p2.t - p1.t} ms`);
});

test("no window while the app's container is short", async (t) => {
  const a = await adapter(SHORT);
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  await sleep(1500);
  assert.equal(a.calls().filter((c) => c.verb === "popout").length, 0, a.log());
});

test("a window whose session has been idle its while is closed by its own «Close»", async (t) => {
  const a = await adapter(ROOMY, { BINA_CLAUDE_WINDOW_IDLE_MS: "1500" });
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "popout")), a.log());
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "unpop" && c.sid === "local_w1"), 6000), a.log());
  assert.equal((await a.call("/v1/health")).json.windows.open, 0);
});

test("a hot session mid-turn gets no window while its turn runs", async (t) => {
  const a = await adapter(ROOMY, { BINA_CLAUDE_WINDOW_ROUND_MS: "800" });
  t.after(a.stop);
  await a.call(`/v1/sessions/local_w1/messages`, { text: "one" });
  await a.call(`/v1/sessions/local_w1/messages`, { text: "two" });
  fs.writeFileSync(path.join(a.desk, ".claude", "sessions", "local_w1.json"),
                   JSON.stringify({ hostSessionId: "local_w1", status: "busy", startedAt: Date.now() }));   // its turn runs
  await sleep(2000);
  assert.equal(a.calls().filter((c) => c.verb === "popout").length, 0, a.log());
  fs.writeFileSync(path.join(a.desk, ".claude", "sessions", "local_w1.json"),
                   JSON.stringify({ hostSessionId: "local_w1", status: "idle", startedAt: Date.now() }));
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "popout")), "once idle: " + a.log());
});

test("after a door restart a window opened a moment ago is not closed as idle", async (t) => {
  const a = await adapter(ROOMY, { BINA_CLAUDE_WINDOW_IDLE_MS: "60000" }, (desk) => {
    fs.writeFileSync(path.join(desk, ".bina-claude-popouts.json"), JSON.stringify({ local_w1: { xid: "9000", at: Date.now() } }));
  });
  t.after(a.stop);
  await sleep(1500);                                   // rounds ran; no message of it is known to this door
  assert.equal(a.calls().filter((c) => c.verb === "unpop").length, 0, a.log());
});

test("a window opened and closed on request", async (t) => {
  const a = await adapter(ROOMY, { BINA_CLAUDE_WINDOWS: "0" });   // no round of its own: only the request
  t.after(a.stop);
  const o = await a.call(`/v1/sessions/local_w2/window`, { open: true });
  assert.deepEqual([o.status, o.json.open], [200, true], JSON.stringify(o.json));
  const c = await a.call(`/v1/sessions/local_w2/window`, { open: false });
  assert.deepEqual([c.status, c.json.closed], [200, true], JSON.stringify(c.json));
  assert.deepEqual(a.calls().map((x) => x.verb), ["popout", "unpop"]);
});
