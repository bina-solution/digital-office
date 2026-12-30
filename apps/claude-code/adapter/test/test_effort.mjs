// The thinking level of a session that names none is the DGO's own, never the CLI's unsaid one (DGO-3976, msg 7139)
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHub } from "../claude.mjs";
import { createOfficeEffort, effortOn } from "../office-effort.mjs";

const FAKE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fake-claude.mjs");
const until = async (f, ms = 15000) => { for (const end = Date.now() + ms; Date.now() < end;) { if (await f()) return; await new Promise((r) => setTimeout(r, 40)); } assert.fail("not in time"); };
function rig(effort, kept) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "effort-")), dir = (n) => { fs.mkdirSync(path.join(d, n)); return path.join(d, n); };
  fs.chmodSync(FAKE, 0o755);
  const fake = dir("fake"), conf = dir("conf"), office = dir("office"), stateDir = dir("state");
  fs.writeFileSync(path.join(fake, "logged"), "1");
  if (kept) fs.writeFileSync(path.join(stateDir, "sessions.json"), JSON.stringify(kept));
  const hub = createHub({ bin: FAKE, env: { ...process.env, FAKE_CLAUDE_DIR: fake, CLAUDE_CONFIG_DIR: conf }, office, configDir: conf, stateDir, ticks: false, readyFreeMb: 0, effort });
  const levels = () => { try { return fs.readFileSync(path.join(fake, "args.log"), "utf8").trim().split("\n").map(JSON.parse).filter((a) => a[0] === "-p").map((a) => (a.includes("--effort") ? a[a.indexOf("--effort") + 1] : null)); } catch { return []; } };
  return { hub, levels };
}

test("a session with no level named opens on the DGO's; one named wins; a changed setting holds for the next one", async () => {
  let word = "xhigh";
  const { hub, levels } = rig(() => word);
  const open = async (b) => { const n = levels().length, [, r] = hub.create({ text: "hi", lane: "group", ...b }); await until(() => levels().length > n); return hub.get(r.id).summary().effort; };
  try {
    assert.equal(await open({}), "xhigh");
    assert.equal(await open({ effort: "low" }), "low");
    word = "high";
    assert.equal(await open({}), "high");
    assert.deepEqual(levels(), ["xhigh", "low", "high"]);
    assert.equal(hub.defaults.effort, "high", "the screen reads the same default");
  } finally { hub.shutdown(); }
});

test("a session kept with no level, resumed, opens on the DGO's, and its record says so", async () => {
  const uuid = "11111111-2222-4333-8444-555555555555", now = new Date().toISOString();
  const { hub, levels } = rig(() => "xhigh", { sessions: [{ id: `local_${uuid}`, uuid, title: "", created_at: now, updated_at: now, model: null, effort: null, mode: "bypassPermissions", lane: "group", turns: 3, started: true }] });
  try {
    hub.message(hub.get(`local_${uuid}`), { text: "go on" });
    await until(() => levels().length === 1);
    assert.deepEqual(levels(), ["xhigh"]);
    assert.equal(hub.get(`local_${uuid}`).summary().effort, "xhigh");
  } finally { hub.shutdown(); }
});

test("the process that waits ready is on it too, and the person's next conversation takes it", async () => {
  const { hub, levels } = rig(() => "xhigh");
  try {
    hub.warm();
    await until(() => hub.ready());
    const waits = hub.ready();
    const [, r] = hub.create({ text: "hi", lane: "owner" });
    assert.equal(hub.get(r.id), waits);
    assert.deepEqual(levels(), ["xhigh"]);
  } finally { hub.letGoReady(); hub.shutdown(); }
});

test("a model without the level: the nearest below; one that takes none: none", () => {
  const all = ["low", "medium", "high", "xhigh", "max"];
  const cat = [{ value: "default", resolvedModel: "claude-opus-5-6", supportedEffortLevels: all }, { value: "claude-opus-4-6", resolvedModel: "claude-opus-4-6", supportedEffortLevels: ["low", "medium", "high", "max"] }, { value: "claude-haiku-4-5", resolvedModel: "claude-haiku-4-5" }];
  assert.equal(effortOn("xhigh", null, cat), "xhigh");
  assert.equal(effortOn("xhigh", "claude-opus-5-6", cat), "xhigh");
  assert.equal(effortOn("xhigh", "claude-opus-4-6", cat), "high");
  assert.equal(effortOn("xhigh", "claude-haiku-4-5", cat), null);
  assert.equal(effortOn("", "claude-new", cat), "xhigh");
  assert.equal(effortOn("xhigh", "claude-haiku-4-5", []), "xhigh");
});

test("the setting is the group's: read, kept on disk, xhigh when empty, and the last word holds when it cannot be read", async () => {
  const stateDir = fs.mkdtempSync(path.join(os.tmpdir(), "effort-set-"));
  let said = "high", up = true;
  const srv = http.createServer((q, s) => { s.writeHead(up ? 200 : 503); s.end(JSON.stringify({ azaria: { effort: said } })); });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const url = `http://127.0.0.1:${srv.address().port}/api/settings`, make = () => createOfficeEffort({ url, stateDir, everyMs: 1e6 });
  try {
    const a = make();
    assert.equal(a.word(), "xhigh", "nothing read yet");
    await a.read(); assert.equal(a.word(), "high");
    up = false;
    const b = make();
    assert.equal(b.word(), "high", "a restart opens on the last word");
    await b.read(); assert.equal(b.word(), "high");
    up = true; said = "";
    await b.read(); assert.equal(b.word(), "xhigh");
    assert.equal(createOfficeEffort({ url: "off", stateDir }).word(), "xhigh");
  } finally { srv.close(); srv.closeAllConnections(); }
});
