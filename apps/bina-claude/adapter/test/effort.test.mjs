// A new session's effort (DGO-3976, msg 7139: «חייב שברמת המוצר ברירת מחדל מתחיל אקסטרה ואפשר לנהל הכל מעזריה»). The app
// keeps the level per signed-in account, and a new account's is the model's recommended one — Medium: from the sign-in of
// 2026-12-22 02:47 every session opened on it, and nothing said so. So the door names it on every start: the caller's, else
// the group's `azaria.effort`, else xhigh; the nearest below that the model has; a page moved off it is put back; a session
// the app recorded on another is said and set on its own page; a going one's is changed in a turn too. The real server on a
// fake app home and a fake `docker` that plays the drive.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import http from "node:http";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { SLOW, officeEnv, until, up } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "e".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const GOING = "local_going";

// `new` records the session as the app does: on the effort asked, or FAKE_GOT. FAKE_WAS_EFFORT: the level the New page
// showed before the start changed it.
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT, recs = path.join(root, "desk/.config/Claude/claude-code-sessions/x/y");
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify(o) + "\\n");
const say = (o) => process.stdout.write(JSON.stringify(o) + "\\n");
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const at = (v) => argv.indexOf(v);
const done = () => {
  if (at("new") >= 0) {
    const set = input.startsWith("\\u2063bina-envelope\\u2063") ? JSON.parse(input.slice(15).split("\\n")[0]).set || {} : {};
    const id = "local_e" + Math.random().toString(36).slice(2, 8), got = process.env.FAKE_GOT || set.effort || "medium", was = process.env.FAKE_WAS_EFFORT;
    fs.writeFileSync(path.join(recs, id + ".json"), JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: "t", createdAt: Date.now(), completedTurns: 0, model: set.model || "claude-opus-5-5", effort: got }));
    log({ verb: "new", id, set });
    if (process.env.FAKE_LATE) {                     // Return pressed, its session not seen in the drive's time: the app shows it all the same
      const words = input.startsWith("\\u2063") ? input.slice(input.indexOf("\\n") + 1) : input;
      fs.writeFileSync(path.join(root, "desk/.claude/projects/p", "cli-" + id + ".jsonl"), JSON.stringify({ type: "user", message: { role: "user", content: words }, timestamp: new Date().toISOString() }) + "\\n");
      return say({ ok: false, code: "not-confirmed", error: "Return pressed, but no new session shows the text yet", ...(process.env.FAKE_LATE === "why" ? { effort_not_set: "too little time left in this call to set it" } : {}) });
    }
    return say({ ok: true, id, model: set.model || "claude-opus-5-5", effort: got, mode: "default", ...(was ? { was_effort: was } : {}),
                 ...(set.effort && got !== set.effort ? { effort_mismatch: { asked: set.effort, got } } : {}) });
  }
  if (at("restore") >= 0) {
    log({ verb: "restore", name: argv[at("restore") + 1], effort: argv[at("restore") + 2] });
    return say({ ok: true, restored: { model: argv[at("restore") + 1], ok: true, reads: "Model: put back" } });
  }
  for (const v of ["model", "mode"]) if (at(v) >= 0) {
    const want = JSON.parse(input);
    log({ verb: v, sid: argv[at(v) + 1], want });
    return say({ ok: true, id: argv[at(v) + 1], model: want.model || "claude-opus-5-5", effort: want.effort, mode: "default" });
  }
  say({ ok: true, dead: [], ended: [], refused: [] });
};
if (["new", "model", "mode"].some((v) => at(v) >= 0)) process.stdin.on("end", () => setTimeout(done, Number(process.env.FAKE_SLOW_MS) || 0)); else done();
`;

const LEVELS = [["low", "Low"], ["medium", "Medium"], ["high", "High"], ["xhigh", "Extra"], ["max", "Max"]].map(([id, name]) => ({ id, name, ...(id === "medium" ? { badge: "recommended" } : {}) }));
const model = (id, name, n) => ({ id, name, section: "main", ...(n ? { thinking: { effort_options: LEVELS.slice(0, n) } } : {}) });

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

// the group's settings, as azaria-group answers them: `g.azaria` is changed under the door
async function door(t, azaria = {}, extra = {}, status = "idle", kept = null) {
  const g = { azaria };
  const srv = http.createServer((req, res) => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify({ on: true, azaria: { on: true, ...g.azaria } })); });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "effort-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog"), recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
  for (const d of [state, bin, cat, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [
    model("claude-opus-5-5", "Opus 5.5", 5), model("claude-sonnet-5-5", "Sonnet 5.5", 3), model("claude-haiku-5-5", "Haiku 5.5", 0)] } } }));
  fs.writeFileSync(path.join(recs, GOING + ".json"), JSON.stringify({ sessionId: GOING, cliSessionId: "cli-going", title: "going", createdAt: Date.now() - 3600000, completedTurns: 2, model: extra.FAKE_GOING_MODEL || "claude-sonnet-5-5", effort: "medium" }));
  fs.writeFileSync(path.join(desk, ".claude", "sessions", GOING + ".json"), JSON.stringify({ hostSessionId: GOING, status, startedAt: Date.now() }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  const word = path.join(state, "office-model.json");
  if (kept) fs.writeFileSync(word, JSON.stringify(kept));
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
    BINA_CLAUDE_OFFICE_MODEL_URL: `http://127.0.0.1:${srv.address().port}/api/settings`, BINA_CLAUDE_OFFICE_MODEL_EVERY_MS: "100",
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_WINDOWS: "0", BINA_CLAUDE_LINE_EVERY_MS: "100", ...extra } });
  t.after(() => { child.kill("SIGKILL"); srv.close(); });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  await up(base);
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const calls = (verb) => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)).filter((c) => !verb || c.verb === verb); } catch { return []; } };
  // a loaded machine: the start before may still hold the hand, and this one waits its turn in the line (202) — it starts
  // from there with the same settings
  const start = async (body) => {
    const n = calls("new").length, r = await call("/v1/sessions", { text: "שלום", ...body });
    assert.ok([201, 202].includes(r.status), JSON.stringify(r.json) + err);
    assert.ok(await until(() => calls("new").length > n, 60000), "started: " + err);
    return r.json;
  };
  // the group is here: the door has read its word before the first start (it reads when asked, and on a loaded machine
  // one read may run out of time)
  if (!extra.BINA_CLAUDE_OFFICE_MODEL_URL) assert.ok(await until(async () => { await call("/v1/models"); return fs.existsSync(word); }, 240000), "the group's word was read: " + err);
  return { g, call, calls, until, start, word, desk, log: () => err };
}
const sets = (a) => a.calls("new").map((c) => c.set);

test("a start that names no effort opens on xhigh — with a model named, with none, and as a promise's first message", async (t) => {
  const a = await door(t);
  await a.start({});
  await a.start({ model: "claude-opus-5-5" });
  const pd = (await a.call("/v1/sessions", { preset: "x" })).json;
  await a.call(`/v1/sessions/${pd.id}/messages`, { text: "ראשונה" });
  assert.ok(await a.until(() => a.calls("new").length === 3), a.log());
  assert.deepEqual(sets(a), Array(3).fill({ model: "claude-opus-5-5", effort: "xhigh" }), "the office's model, unset: the newest Opus");
  assert.match(a.log(), /a new session that names no effort starts on xhigh \(the default\)/);
});

test("the group not here: no model is named, and the effort is still — what the app's own last model has", async (t) => {
  const a = await door(t, {}, { BINA_CLAUDE_OFFICE_MODEL_URL: "off" });
  await a.start({});                                          // the app's last session ran on Sonnet, whose highest here is High
  await a.start({ model: "claude-opus-5-5" });
  await a.start({});                                          // …and now on Opus
  assert.deepEqual(sets(a), [{ effort: "high" }, { model: "claude-opus-5-5", effort: "xhigh" }, { effort: "xhigh" }]);
});

test("a door that restarts while the group does not answer opens on the word it last read, not on the app's own", async (t) => {
  const was = await door(t, { model: "opus", effort: "max" });
  const kept = JSON.parse(fs.readFileSync(was.word, "utf8"));
  assert.deepEqual(kept, { word: "opus", effort: "max" });
  const a = await door(t, {}, { BINA_CLAUDE_OFFICE_MODEL_URL: `http://127.0.0.1:${await freePort()}/api/settings` }, "idle", kept);
  await a.start({});
  assert.deepEqual(sets(a), [{ model: "claude-opus-5-5", effort: "max" }], a.log());
});

test("the group's `azaria.effort` is the default, read again when it changes; one named wins", async (t) => {
  const a = await door(t, { model: "opus", effort: "high" });
  await a.start({});
  a.g.azaria = { model: "opus", effort: "max" };
  await a.until(async () => ((await a.call("/v1/models")).json.default || {}).effort === "max");
  await a.start({});
  await a.start({ effort: "low" });
  assert.deepEqual(sets(a).map((s) => s.effort), ["high", "max", "low"]);
  assert.ok(sets(a).every((s) => s.model === "claude-opus-5-5"), "the office's model with it");
  a.g.azaria = { model: "opus", effort: "נונסנס" };
  await a.until(async () => ((await a.call("/v1/models")).json.default || {}).effort === "xhigh");
  await a.start({});
  assert.equal(sets(a)[3].effort, "xhigh", "a word that is no level: the product's own");
});

test("a level asked of a going session whose model has none: said as it is, nothing pressed; and it reads as live", async (t) => {
  const a = await door(t, {}, { FAKE_GOING_MODEL: "claude-haiku-5-5" });
  const r = await a.call(`/v1/sessions/${GOING}/model`, { effort: "xhigh" });
  assert.deepEqual([r.status, r.json.model, a.calls("model").length], [200, "claude-haiku-5-5", 0], JSON.stringify(r.json));
  const s = (await a.call(`/v1/sessions/${GOING}`)).json;
  assert.deepEqual([s.running, s.live], [false, true], "resting between messages, its process up");
});

test("a start retried while it runs is the same start, though the office's level changed in between", async (t) => {
  const a = await door(t, { effort: "high" }, { FAKE_SLOW_MS: "3000" });
  const first = a.call("/v1/sessions", { text: "פעם אחת" });
  await a.until(async () => ((await a.call("/v1/models")).json.default || {}).effort === "high");
  await sleep(300);
  a.g.azaria = { effort: "max" };
  await sleep(200);
  const again = await a.call("/v1/sessions", { text: "פעם אחת" });
  assert.deepEqual([again.status, again.json.code], [409, "locked"], JSON.stringify(again.json) + a.log());
  assert.equal((await first).status, 201);
  await sleep(1000);
  assert.deepEqual(sets(a).map((s) => s.effort), ["high"], "one session, never a second");
});

test("a level the model has not: the nearest below it; a model with none is asked none", async (t) => {
  const a = await door(t, { effort: "max" });
  await a.start({ model: "claude-sonnet-5-5" });
  await a.start({ model: "claude-haiku-5-5" });
  assert.deepEqual(sets(a), [{ model: "claude-sonnet-5-5", effort: "high" }, { model: "claude-haiku-5-5" }]);
});

test("the New page goes back to the office's level after a start on another, and is left alone after a start on the office's", async (t) => {
  const a = await door(t, { model: "opus" }, { FAKE_WAS_EFFORT: "xhigh" });
  await a.start({ effort: "max" });
  assert.ok(await a.until(() => a.calls("restore").length), "put back: " + a.log());
  assert.deepEqual(a.calls("restore").map((c) => [c.name, c.effort]), [["Opus 5.5", "xhigh"]]);
  const b = await door(t, { model: "opus" }, { FAKE_WAS_EFFORT: "medium" });     // the account's Medium: moved ONTO it
  await b.start({});
  await sleep(1500);
  assert.equal(b.calls("restore").length, 0, "nothing owed");
});

test("a session the app recorded on another level is said, in the answer and the log, and set on its own page — the message is never refused", async (t) => {
  const a = await door(t, {}, { FAKE_GOT: "medium" });
  const r = await a.start({});
  assert.deepEqual(r.effort_mismatch, { asked: "xhigh", got: "medium" });
  assert.ok(await a.until(() => a.calls("model").length), a.log());
  assert.deepEqual(a.calls("model")[0], { verb: "model", sid: r.id, want: { effort: "xhigh" } });
  assert.ok(await a.until(() => /the app opened it on medium, not on xhigh — set on its own page: xhigh from its next turn/.test(a.log())), a.log());
  assert.equal(a.calls("new").length, 1, "never a second session");
});

// local_fa707bf0, 2026-12-22 17:09Z: the call ran out of time after Return, the session opened on Medium, and nobody said so
test("a start whose session was not seen in time: when the app shows it, its level is held against the one asked", async (t) => {
  const a = await door(t, {}, { FAKE_GOT: "medium", FAKE_LATE: "why", BINA_CLAUDE_ADOPT_EVERY_MS: "100" });
  const r = await a.call("/v1/sessions", { text: "מילה שלא נראתה בזמן" });
  assert.ok(r.status >= 500, JSON.stringify(r.json) + a.log());
  assert.ok(await a.until(() => a.calls("model").length), a.log());
  const id = a.calls("new")[0].id;
  assert.deepEqual(a.calls("model"), [{ verb: "model", sid: id, want: { effort: "xhigh" } }]);
  assert.ok(await a.until(() => a.log().includes(`${id}: the app opened it on medium, not on xhigh (too little time left in this call to set it) — set on its own page`)), a.log());
  await sleep(500);
  assert.equal(a.calls("model").length, 1, "once");
  assert.equal(a.calls("new").length, 1, "never a second session");
});

test("…one that opened on the level asked is left alone, and so are two with the same words", async (t) => {
  const on = await door(t, {}, { FAKE_LATE: "1", BINA_CLAUDE_ADOPT_EVERY_MS: "100" });
  await on.call("/v1/sessions", { text: "כמו שביקשו" });
  assert.equal(on.calls("new").length, 1);
  const two = await door(t, {}, { FAKE_GOT: "medium", FAKE_LATE: "1", BINA_CLAUDE_ADOPT_EVERY_MS: String(1500 * SLOW) });   // both are there before the door first looks
  await two.call("/v1/sessions", { text: "היי" });
  await two.call("/v1/sessions", { text: "היי" });
  assert.equal(two.calls("new").length, 2, two.log());
  await sleep(4000 * SLOW);
  assert.deepEqual([on.calls("model").length, two.calls("model").length], [0, 0], on.log() + two.log());
});

test("a going session's effort is changed in a turn too, at the level its model has; its mode is not", async (t) => {
  const a = await door(t, {}, {}, "busy");
  const r = await a.call(`/v1/sessions/${GOING}/model`, { effort: "xhigh" });
  assert.equal(r.status, 200, JSON.stringify(r.json) + a.log());
  assert.deepEqual(a.calls("model"), [{ verb: "model", sid: GOING, want: { effort: "high" } }], "Sonnet's highest here");
  assert.deepEqual([r.json.provider, r.json.effort], ["anthropic", "high"], "the provider too, as the contract has it: `dgo agent model --set` reads it");
  const mode = await a.call(`/v1/sessions/${GOING}/mode`, { mode: "plan" });
  assert.equal(mode.status, 409, JSON.stringify(mode.json));
  assert.equal(a.calls("mode").length, 0);
});

test("Claude's own settings file holds the DGO's level, for a session this door does not open; a change in Azaria reaches it with nobody starting one", async (t) => {
  const a = await door(t), file = path.join(a.desk, ".claude", "settings.json"), held = () => { try { return JSON.parse(fs.readFileSync(file, "utf8")).modelSettings["claude-opus-5-5"].effortLevel; } catch { return null; } };
  assert.ok(await until(() => held() === "xhigh"), "none chosen: xhigh — " + a.log());
  a.g.azaria = { effort: "high" };
  assert.ok(await until(() => held() === "high"), "chosen: that — " + a.log());
  assert.equal(a.calls("new").length, 0);
});
