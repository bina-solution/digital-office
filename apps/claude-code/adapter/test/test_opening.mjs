// test_opening.mjs — the first words from a standing process (opening.mjs, DGO-2907). node --test adapter/test/
// A small CLI of its own stands in for Claude Code: it logs each start, and answers one message by its words.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createOpening } from "../opening.mjs";

const CLI = `#!/usr/bin/env node
const fs = require("fs");
fs.appendFileSync(process.env.LOG, process.argv[process.argv.indexOf("--model") + 1] + "\\n");
if (process.env.DIES) process.exit(1);
const out = (o) => process.stdout.write(JSON.stringify(o) + "\\n");
const say = (text) => out({ type: "stream_event", event: { type: "content_block_delta", delta: { type: "text_delta", text } } });
require("readline").createInterface({ input: process.stdin }).on("line", (l) => {
  const c = JSON.parse(l).message.content;
  if (Array.isArray(c)) { say(c[0].source.media_type + " " + c[0].source.data + " " + c[1].text.includes("hi")); return out({ type: "result", is_error: false, result: "x" }); }
  const t = c;
  if (t.includes("mute")) return;
  if (t.includes("refuse")) return out({ type: "result", is_error: true, result: "Not logged in" });
  out({ type: "system", subtype: "init" });
  out({ type: "stream_event", event: { type: "content_block_delta", delta: { type: "thinking_delta", thinking: "hm" } } });
  say("בודק "); say(t.includes("<brief>\\nB\\n</brief>") && t.includes("<message>\\nhi\\n</message>") ? "עכשיו." : "?");
  out({ type: "result", is_error: false, result: "x" });
});
`;
function setup(over = {}, env = {}) {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "opening-")), bin = path.join(d, "cli.cjs"), LOG = path.join(d, "log");
  fs.writeFileSync(bin, CLI, { mode: 0o755 }); fs.writeFileSync(LOG, "");
  const o = createOpening({ bin, env: { ...process.env, LOG, ...env }, cwd: d, firstMs: 20000, ...over });
  return { o, starts: () => fs.readFileSync(LOG, "utf8").split("\n").filter(Boolean) };
}
const until = async (f) => { for (let i = 0; i < 400; i++) { if (f()) return; await new Promise((r) => setTimeout(r, 50)); } assert.fail("it never came"); };
const Q = { provider: "claude", model: "claude-opus-5-6", system: "B", text: "hi" };

test("the standing process answers, streamed, and the next one is started for the same model", async () => {
  const { o, starts } = setup({ model: () => "claude-opus-5-6" });
  try {
    assert.deepEqual(o.list(), { providers: ["claude"], balances: [] });
    await until(() => starts().length === 1);
    const said = [];
    await o.ask(Q, (t) => said.push(t));
    assert.deepEqual(said, ["בודק ", "עכשיו."], "its text only, never its thinking; the brief and the message both given");
    await until(() => starts().length === 2);
    o.list(); o.list();
    await o.ask({ ...Q, model: "claude-sonnet-5-6" }, () => {});
    await until(() => starts().includes("claude-sonnet-5-6"));
    assert.equal(starts().filter((m) => m === "claude-opus-5-6").length, 2, "a read starts nothing while one stands");
  } finally { o.stop(); }
});

test("a picture goes in beside the words, and only a picture", async () => {
  const { o } = setup();
  try {
    const said = [];
    await o.ask({ ...Q, image: { type: "image/jpeg", data: "QUJD" } }, (t) => said.push(t));
    assert.deepEqual(said, ["image/jpeg QUJD true"]);
    for (const image of [{ type: "text/html", data: "QUJD" }, { type: "image/png" }, { type: "image/png", data: "" }]) {
      assert.throws(() => o.ask({ ...Q, image }, () => {}), { code: "image" });
    }
  } finally { o.stop(); }
});

test("refusals: another provider, no model, a flag for a model, no text, signed out", async () => {
  const { o, starts } = setup({ signedIn: () => false });
  assert.deepEqual(o.list(), { providers: [], balances: [] });
  const code = (b) => { try { o.ask(b, () => {}); } catch (e) { return [e.status, e.code]; } return null; };
  assert.deepEqual(code({ ...Q, provider: "deepseek-official" }), [404, "no-opening"]);
  assert.deepEqual(code({ ...Q, model: "" }), [400, "model"]);
  assert.deepEqual(code({ ...Q, model: "--resume" }), [400, "model"]);
  assert.deepEqual(code({ ...Q, text: " " }), [400, "text"]);
  assert.deepEqual(code(Q), [404, "no-opening"]);
  assert.equal(starts().length, 0);
  o.stop();
});

test("no word in time, a refusal and a caller who left each end it with nothing said", async () => {
  const { o } = setup({ firstMs: 1500 });
  const said = [];
  try {
    await assert.rejects(o.ask({ ...Q, text: "mute" }, (t) => said.push(t)), { code: "timeout" });
    const gone = new AbortController(); gone.abort();
    await assert.rejects(o.ask({ ...Q, text: "mute" }, (t) => said.push(t), gone.signal), { code: "left" });
  } finally { o.stop(); }
  const { o: p } = setup();
  try { await assert.rejects(p.ask({ ...Q, text: "refuse" }, (t) => said.push(t)), { code: "provider", message: "Not logged in" }); } finally { p.stop(); }
  assert.deepEqual(said, []);
});

test("a CLI that cannot start is a refusal, never a crash; signed out or another account, the standing one goes", async () => {
  const bad = createOpening({ bin: "/nowhere/claude", env: process.env, model: () => "claude-opus-5-6" });
  bad.list();
  await assert.rejects(async () => bad.ask(Q, () => {}), { code: "provider" });
  await new Promise((r) => setTimeout(r, 200));
  bad.stop();
  let account = "a", inside = true;
  const { o, starts } = setup({ model: () => "claude-opus-5-6", who: () => account, signedIn: () => inside });
  try {
    o.list(); await until(() => starts().length === 1);
    account = "b"; o.list(); await until(() => starts().length === 2);
    inside = false; assert.deepEqual(o.list().providers, []);
    inside = true; o.list(); await until(() => starts().length === 3);
  } finally { o.stop(); }
});

test("one that ends unasked is not started again at once", async () => {
  let now = 1000;
  const { o, starts } = setup({ model: () => "claude-opus-5-6", clock: () => now, restMs: 60000 }, { DIES: "1" });
  try {
    o.list();
    await until(() => starts().length === 1);
    await new Promise((r) => setTimeout(r, 500));
    o.list(); o.list();
    await new Promise((r) => setTimeout(r, 500));
    assert.equal(starts().length, 1);
    now += 61000; o.list();
    await until(() => starts().length === 2);
  } finally { o.stop(); }
});
