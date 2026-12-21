// A new session on the model it was asked for, or refused (DGO-3491). The drive chooses the model by name before Send
// and reads the app's record after; a session the app recorded on another model comes back with `mismatch`. The door
// answers that in one line — 409 «model-mismatch», never the session as the one asked — and stops its turn (the drive's
// `cancel`, Esc), waiting for the hand when another drive holds it. A promise's start, direct or through the line, keeps
// that answer: its read says why, and a retry never starts a second. The real server on a fake app home and a fake
// `docker` that plays the drive.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import http from "node:http";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "m".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const BUSY = "local_busy";

// `new` answers as FAKE_GOT says the app recorded it: the model asked (from the envelope's `set`), or another.
// FAKE_KEYS_MS: its keys take that long (the hand held); FAKE_ANSWER_MS: its answer comes that long after the hand
// went free (the app making the session). FAKE_SEND_MS: a `send` holds the hand that long.
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ ...o, t: Date.now() }) + "\\n");
const wait = (ms) => new Promise((r) => setTimeout(r, Number(ms) || 0));
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const at = (v) => argv.indexOf(v);
const done = async () => {
  if (at("new") >= 0) {
    const head = input.startsWith("\\u2063bina-envelope\\u2063") ? JSON.parse(input.slice(15).split("\\n")[0]) : {};
    const asked = (head.set || {}).model, got = process.env.FAKE_GOT || asked;
    const id = "local_m" + Math.random().toString(36).slice(2, 8);
    const n = fs.existsSync(path.join(root, "calls.jsonl")) ? fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").split("\\n").filter((l) => l.includes('"new"')).length : 0;
    // FAKE_WAS_LIST: what the New page showed before, one per start in order; FAKE_WAS: the same for every start
    const was = process.env.FAKE_WAS_LIST ? process.env.FAKE_WAS_LIST.split(",")[n] : process.env.FAKE_WAS;
    log({ verb: "new", asked, id, was });
    await wait(process.env.FAKE_KEYS_MS);
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    await wait(process.env.FAKE_ANSWER_MS);
    if (process.env.FAKE_NEW_FAIL) {                // Return pressed, its session never seen in the call's time
      return process.stdout.write(JSON.stringify({ ok: false, code: process.env.FAKE_NEW_FAIL, error: "Return pressed, but no new session shows the text yet", ...(was ? { was } : {}) }) + "\\n");
    }
    return process.stdout.write(JSON.stringify({ ok: true, id, model: got, effort: "high", mode: "default",
                                                 ...(was ? { was } : {}),
                                                 ...(asked && got !== asked ? { mismatch: { asked, got } } : {}) }) + "\\n");
  }
  if (at("restore") >= 0) {
    const before = fs.existsSync(path.join(root, "calls.jsonl")) ? fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").split("\\n").filter((l) => l.includes('"restore"')).length : 0;
    log({ verb: "restore", name: argv[at("restore") + 1] });
    if (before < Number(process.env.FAKE_RESTORE_FAILS || 0)) {   // the owner typing on the New page, say
      return process.stdout.write(JSON.stringify({ ok: false, code: "not-restored", error: "the New page was not still, with an empty box — left as it is" }) + "\\n");
    }
    return process.stdout.write(JSON.stringify({ ok: true, restored: { model: argv[at("restore") + 1], ok: true, reads: "Model: " + argv[at("restore") + 1] + " Extra" } }) + "\\n");
  }
  if (at("send") >= 0) {
    log({ verb: "send", sid: argv[at("send") + 1] });
    await wait(process.env.FAKE_SEND_MS);
    log({ verb: "send-end" });
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: true, id: argv[at("send") + 1] }) + "\\n");
  }
  if (at("cancel") >= 0) {
    log({ verb: "cancel", sid: argv[at("cancel") + 1] });
    return process.stdout.write(JSON.stringify({ ok: true, cancelled: true }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
};
if (at("new") >= 0 || at("send") >= 0) process.stdin.on("end", done); else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(extra = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "model-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const cat = path.join(desk, ".claude", "cache", "model-catalog"), recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
  for (const d of [state, bin, cat, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [
    { id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }, { id: "claude-haiku-5-5", name: "Haiku 5.5", section: "main" }] } } }));
  // one going session, for a send that holds the hand
  fs.writeFileSync(path.join(recs, BUSY + ".json"), JSON.stringify({ sessionId: BUSY, cliSessionId: "cli-busy", title: "busy", createdAt: Date.now() - 3600000, completedTurns: 2 }));
  fs.writeFileSync(path.join(desk, ".claude", "sessions", BUSY + ".json"), JSON.stringify({ hostSessionId: BUSY, status: "idle", startedAt: Date.now() }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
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
  const until = async (fn, ms = 8000) => { const end = Date.now() + ms; while (Date.now() < end) { if (await fn()) return true; await sleep(100); } return false; };
  return { call, calls, until, log: () => err, stop: () => child.kill("SIGKILL") };
}

test("a new session the app recorded on its model is the session asked", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.match(r.json.id, /^local_m/);
  assert.deepEqual(a.calls().map((c) => c.verb), ["new"]);
  assert.equal(a.calls()[0].asked, "claude-haiku-5-5", "the model asked went to the drive");
});

test("a start that changed the New page's model has it put back by a call of its own, never holding the start's answer", async (t) => {
  const a = await adapter({ FAKE_WAS: "Opus 5.5" });
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "restore")), "asked: " + a.log());
  const order = a.calls().map((c) => c.verb);
  assert.deepEqual(order, ["new", "restore"], "the restore after the start, a call of its own");
  assert.equal(a.calls().find((c) => c.verb === "restore").name, "Opus 5.5");
  assert.ok(await a.until(() => /the New page put back on Opus 5\.5/.test(a.log())), a.log());
});

test("two starts at once: the one that ran beside the other never names the page's model — both put back the first's", async (t) => {
  // A finds «Opus 5.5» and sets haiku; B, started while A waits for its session, finds A's «Haiku 5.5» there
  const a = await adapter({ FAKE_WAS_LIST: "Opus 5.5,Haiku 5.5", FAKE_ANSWER_MS: "1500" });
  t.after(a.stop);
  const first = a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), a.log());
  await sleep(300);                                    // A's hand is free; its session is still being made
  const second = await a.call("/v1/sessions", { text: "היי סונט", model: "claude-haiku-5-5" });
  assert.equal((await first).status, 201);
  assert.equal(second.status, 201, JSON.stringify(second.json));
  assert.ok(await a.until(() => a.calls().filter((c) => c.verb === "restore").length >= 2, 8000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "restore").map((c) => c.name), ["Opus 5.5", "Opus 5.5"]);
});

test("a put-back that failed is tried again, and done", async (t) => {
  const a = await adapter({ FAKE_WAS: "Opus 5.5", FAKE_RESTORE_FAILS: "1", BINA_CLAUDE_PUT_BACK_AGAIN_MS: "300" });
  t.after(a.stop);
  await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => a.calls().filter((c) => c.verb === "restore").length >= 2, 8000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "restore").map((c) => c.name), ["Opus 5.5", "Opus 5.5"]);
  assert.ok(await a.until(() => /put back on Opus 5\.5/.test(a.log())), a.log());
  assert.match(a.log(), /again in 0\.3 s/);
});

test("a put-back given up keeps HOME: the next start's put-back is the home model, never the one left there", async (t) => {
  // the first start finds «Opus 5.5»; its three put-backs fail; the next lone start finds «Haiku 5.5» (left there)
  const a = await adapter({ FAKE_WAS_LIST: "Opus 5.5,Haiku 5.5", FAKE_RESTORE_FAILS: "3", BINA_CLAUDE_PUT_BACK_AGAIN_MS: "200" });
  t.after(a.stop);
  await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => /given up after 3 tries/.test(a.log()), 8000), a.log());
  await a.call("/v1/sessions", { text: "היי סונט", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => a.calls().filter((c) => c.verb === "restore").length >= 4, 8000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "restore").map((c) => c.name), ["Opus 5.5", "Opus 5.5", "Opus 5.5", "Opus 5.5"]);
});

test("a start that failed after Return still has the New page put back", async (t) => {
  const a = await adapter({ FAKE_WAS: "Opus 5.5", FAKE_NEW_FAIL: "not-confirmed" });
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(r.json && r.json.code, "not-confirmed", JSON.stringify(r.json));
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "restore")), a.log());
  assert.equal(a.calls().find((c) => c.verb === "restore").name, "Opus 5.5");
});

test("on another model: the stop goes ahead of the put-back", async (t) => {
  const a = await adapter({ FAKE_GOT: "claude-opus-5-5", FAKE_WAS: "Opus 5.5" });
  t.after(a.stop);
  await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "restore") && a.calls().some((c) => c.verb === "cancel")), a.log());
  assert.deepEqual(a.calls().map((c) => c.verb), ["new", "cancel", "restore"]);
});

test("one the app recorded on another model is refused in one line, and its turn stopped", async (t) => {
  const a = await adapter({ FAKE_GOT: "claude-opus-5-5" });
  t.after(a.stop);
  const r = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(r.status, 409, JSON.stringify(r.json));
  assert.equal(r.json.code, "model-mismatch");
  assert.match(r.json.error, /opened the new conversation on claude-opus-5-5, not on claude-haiku-5-5/);
  assert.doesNotMatch(r.json.error, /\n/, "one line");
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "cancel")), a.log());
  const [made] = a.calls().filter((c) => c.verb === "new");
  assert.equal(a.calls().find((c) => c.verb === "cancel").sid, made.id, "the session it made is the one stopped");
});

test("its stop waits for a hand another send holds — never refused «locked» and forgotten", async (t) => {
  // the app takes 1 s to make the session after Return; a send takes the hand meanwhile and holds it 2 s
  const a = await adapter({ FAKE_GOT: "claude-opus-5-5", FAKE_ANSWER_MS: "1000", FAKE_SEND_MS: "2000" });
  t.after(a.stop);
  const start = a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), a.log());
  await sleep(200);                                    // the hand is free: the new session is still being made
  const send = a.call(`/v1/sessions/${BUSY}/messages`, { text: "busy hand", queue: false });
  const r = await start;
  assert.equal(r.json && r.json.code, "model-mismatch", JSON.stringify(r.json));
  await send;
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "cancel"), 8000), "the stop went: " + a.log());
  const end = a.calls().find((c) => c.verb === "send-end"), stop = a.calls().find((c) => c.verb === "cancel");
  assert.ok(end && stop.t >= end.t, "after the send let the hand go");
  assert.doesNotMatch(a.log(), /could not be stopped/);
});

test("a promise whose first message came back on another model keeps that answer: its retry never starts a second", async (t) => {
  const a = await adapter({ FAKE_GOT: "claude-opus-5-5" });
  t.after(a.stop);
  const p = await a.call("/v1/sessions", { model: "claude-haiku-5-5" });           // a promise: its first message starts it
  assert.equal(p.status, 201, JSON.stringify(p.json));
  const first = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "היי הייקו" });
  assert.equal(first.json && first.json.code, "model-mismatch", JSON.stringify(first.json) + a.log());
  const again = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "היי הייקו" });
  assert.equal(again.json && again.json.code, "model-mismatch", "the same answer: " + JSON.stringify(again.json));
  const read = (await a.call(`/v1/sessions/${p.json.id}`)).json;
  assert.equal(read.failed, "model-mismatch");
  assert.match(read.error || "", /not on claude-haiku-5-5/, "its read says why, in one line: " + JSON.stringify(read));
  await sleep(500);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "never a second start");
});

test("a start that waited in the line and came back on another model: 409, its read says why, never a second", async (t) => {
  // the first start holds the hand 1.5 s at its keys: the second, asked meanwhile, waits in the line
  const a = await adapter({ FAKE_GOT: "claude-opus-5-5", FAKE_KEYS_MS: "1500" });
  t.after(a.stop);
  const first = a.call("/v1/sessions", { text: "היי אופוס", model: "claude-opus-5-5" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), a.log());
  const q = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.deepEqual([q.status, q.json && q.json.queued], [202, true], "it waits in the line: " + JSON.stringify(q.json));
  assert.equal((await first).status, 201, "opus asked, opus recorded");
  let read = null;
  assert.ok(await a.until(async () => { read = (await a.call(`/v1/sessions/${q.json.id}`)).json; return read && read.failed; }, 10000),
            "the line started it: " + a.log());
  assert.equal(read.failed, "model-mismatch");
  assert.match(read.error || "", /opened the new conversation on claude-opus-5-5, not on claude-haiku-5-5/, JSON.stringify(read));
  const retry = await a.call(`/v1/sessions/${q.json.id}/messages`, { text: "היי הייקו" });
  assert.deepEqual([retry.status, retry.json && retry.json.code], [409, "model-mismatch"], JSON.stringify(retry.json));
  await sleep(500);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 2, "one start each, never a second for the refused one");
});

// THE OFFICE'S MODEL (DGO-3700, msg 6014: «למה עברת להשתמש בפאבל בלי שהגדרתי לך»): a start that names no model starts
// on the group's (`azaria.model`, read from the group app's GET /api/settings, resolved on the app's catalog), and the
// New page is put back on it — never on the app's own default the page showed before. The group plays its settings on
// a port of its own; `model` may change under the door, as «/model …» changes it.
async function groupAt(model) {
  const g = { model };
  const srv = http.createServer((req, res) => {
    const ok = req.url === "/api/settings";
    res.writeHead(ok ? 200 : 404, { "content-type": "application/json" });
    res.end(JSON.stringify(ok ? { on: true, azaria: { on: true, model: g.model } } : { ok: false }));
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  g.url = `http://127.0.0.1:${srv.address().port}/api/settings`;
  g.close = () => srv.close();
  return g;
}

test("the group's word on the app's catalog, as the group resolves it: a family's newest, an id as it is, another door's none", async () => {
  const { modelNamed } = await import("../server.mjs");
  const ids = ["claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-1",
               "claude-haiku-4-5-20251001", "claude-sonnet-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-4-6"];
  const ms = ids.map((id) => ({ id, name: id }));
  const named = (w) => (modelNamed(w, ms) || {}).id || null;
  assert.deepEqual(["opus", "Opus", "fable", "sonnet", "haiku", "claude"].map(named),
                   ["claude-opus-5-5", "claude-opus-5-5", "claude-fable-5-2", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-sonnet-5-5"]);
  assert.deepEqual(["claude/claude-opus-4-8", "claude-fable-5-1"].map(named), ["claude-opus-4-8", "claude-fable-5-1"]);
  assert.deepEqual(["off", "azaria", "ds", "deepseek-official/deepseek-v4-pro", "", "gpt"].map(named), [null, null, null, null, null, null]);
  assert.equal((modelNamed("haiku", [{ id: "claude-haiku-4-5" }, { id: "claude-haiku-4-5-20251001" }]) || {}).id,
               "claude-haiku-4-5-20251001", "a date only breaks a tie");
});

test("a start that names no model starts on the office's model, follows «/model» at the next read, and /v1/models says it", async (t) => {
  const g = await groupAt("opus");
  const a = await adapter({ BINA_CLAUDE_OFFICE_MODEL_URL: g.url, BINA_CLAUDE_OFFICE_MODEL_EVERY_MS: "200" });
  t.after(() => { a.stop(); g.close(); });
  const r = await a.call("/v1/sessions", { text: "היי" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.equal(a.calls()[0].asked, "claude-opus-5-5", "the group's «opus»: the newest Opus of the app's catalog");
  const m = await a.call("/v1/models");
  assert.deepEqual([m.json.default.model, m.json.default.from], ["claude-opus-5-5", "the office's model «opus»"]);
  assert.match(a.log(), /the office's model is «opus» → claude-opus-5-5 \(Opus 5\.5\)/);
  const named = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(named.status, 201, JSON.stringify(named.json));
  assert.equal(a.calls().filter((c) => c.verb === "new")[1].asked, "claude-haiku-5-5", "a model named is the caller's");
  g.model = "haiku";                                          // «/model haiku» in the group
  await sleep(300);
  const after = await a.call("/v1/sessions", { text: "עוד אחת" });
  assert.equal(after.status, 201, JSON.stringify(after.json));
  assert.equal(a.calls().filter((c) => c.verb === "new")[2].asked, "claude-haiku-5-5", "the group's new choice, at the next read");
});

test("the New page is put back on the office's model, never on the app's own default it showed before", async (t) => {
  const g = await groupAt("opus");
  const a = await adapter({ BINA_CLAUDE_OFFICE_MODEL_URL: g.url, FAKE_WAS: "Fable 5.2" });
  t.after(() => { a.stop(); g.close(); });
  const r = await a.call("/v1/sessions", { text: "היי הייקו", model: "claude-haiku-5-5" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "restore")), "asked: " + a.log());
  assert.equal(a.calls().find((c) => c.verb === "restore").name, "Opus 5.5", "the office's, not «Fable 5.2»");
  assert.ok(await a.until(() => /the New page put back on Opus 5\.5/.test(a.log())), a.log());
});

test("a group's model this app has not («ds»), or none read: a start that names none goes as before, the page put back as found", async (t) => {
  const g = await groupAt("ds");
  const a = await adapter({ BINA_CLAUDE_OFFICE_MODEL_URL: g.url, FAKE_WAS: "Fable 5.2" });
  t.after(() => { a.stop(); g.close(); });
  const r = await a.call("/v1/sessions", { text: "היי" });
  assert.equal(r.status, 201, JSON.stringify(r.json) + a.log());
  assert.equal(a.calls()[0].asked, undefined, "no model asked: the app's own");
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "restore")), "asked: " + a.log());
  assert.equal(a.calls().find((c) => c.verb === "restore").name, "Fable 5.2", "put back as found");
  assert.equal((await a.call("/v1/models")).json.default.model, "the app's choice");
  assert.match(a.log(), /the office's model is «ds», not a model of this app/);
});

test("a start whose message names no model goes on the office's as last read — a promise made before the group was read too", async (t) => {
  const g = await groupAt("off");
  const a = await adapter({ BINA_CLAUDE_OFFICE_MODEL_URL: g.url, BINA_CLAUDE_OFFICE_MODEL_EVERY_MS: "200" });
  t.after(() => { a.stop(); g.close(); });
  const p = await a.call("/v1/sessions", {});                 // a promise: its settings fixed now, «off» — none
  assert.match(p.json.id, /^pending-/, JSON.stringify(p.json));
  g.model = "opus";
  await sleep(300);
  await a.call("/v1/models");                                 // a read (as the pool's round, a request) learns «opus»
  assert.ok(await a.until(async () => (await a.call("/v1/models")).json.default.model === "claude-opus-5-5"), a.log());
  const r = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "היי" });
  assert.ok([201, 202].includes(r.status), JSON.stringify(r.json) + a.log());   // at once, or through the line
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), a.log());
  assert.equal(a.calls().find((c) => c.verb === "new").asked, "claude-opus-5-5", "the office's model, though its promise had none");
});
