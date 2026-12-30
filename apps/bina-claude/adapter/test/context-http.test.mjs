// The context a conversation uses, at the adapter's own door (server.mjs contextOf + records.mjs contextStep, DGO-2575):
// the ring beside the run mode in Azaria's composer. The real server, a fake app home — a session's record, its Claude
// Code transcript, the app's live model catalog — and a fake `docker` that logs every call (the ring drives nothing).
// A session's summary and every read of its messages carry `context` {used, window}: the last answer's input over its
// model's catalog window, or null when either side is not known. The list never reads a transcript for it: only a
// session someone reads or follows says a number, and a parser nobody refreshed for 10 s says nothing.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv, SLOW, until, up } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "t".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// every call logged, nothing pressed: no route of the ring may reach the app's container
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
// (the door's own round asks who lives, five seconds after it began: that is no press, and a busy machine meets it)
if (process.argv.at(-1) !== "live") fs.appendFileSync(path.join(process.env.FAKE_ROOT, "calls.jsonl"), JSON.stringify(process.argv.at(-1).slice(0, 80)) + "\\n");
process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", error: "the fake presses nothing" }) + "\\n");
process.exit(1);
`;

// the app's live catalog, as Claude Code caches it for the desktop app (surface ccd)
const CATALOG = { catalog: { config: { models: [
  { id: "claude-opus-5-5", name: "Opus 5.5", section: "main", runtime: { max_input_tokens: 1000000, max_output_tokens: 128000 },
    thinking: { effort_options: [{ id: "low", name: "Low" }, { id: "medium", name: "Medium", badge: "recommended" }] } },
  { id: "claude-haiku-4-5-20251001", name: "Haiku 4.5", section: "overflow", runtime: { max_input_tokens: 200000 } },
] } } };

// Claude Code's own line shapes
let n = 0;
const at = () => new Date(Date.UTC(2026, 10, 27, 10, 0, n++)).toISOString();
const usage = (input, read, write, output = 900) => ({ input_tokens: input, cache_read_input_tokens: read, cache_creation_input_tokens: write, output_tokens: output });
const said = (text) => ({ type: "user", isSidechain: false, uuid: `u${n}`, timestamp: at(), message: { role: "user", content: text } });
const answer = (u, text = "done") => ({ type: "assistant", isSidechain: false, uuid: `a${n}`, timestamp: at(),
  message: { id: `msg_${n}`, role: "assistant", model: "claude-opus-5-5", content: [{ type: "text", text }], usage: u } });
const apiError = (text) => ({ type: "assistant", isSidechain: false, isApiErrorMessage: true, uuid: `e${n}`, timestamp: at(),
  message: { id: `e_${n}`, role: "assistant", model: "<synthetic>", content: [{ type: "text", text }], usage: usage(0, 0, 0, 0) } });
const compacted = (meta) => ({ type: "system", subtype: "compact_boundary", isSidechain: false, content: "Conversation compacted", timestamp: at(),
  compactMetadata: { trigger: "auto", preTokens: 900000, ...meta } });
const subagent = (u) => ({ ...answer(u), isSidechain: true });

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

// An adapter on a fake office. `sessions`: {id: {model, lines}} — a session's record, and its transcript when it has lines.
async function adapter(sessions) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "ctx-door-"));
  const state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y"), projects = path.join(desk, ".claude/projects/p");
  const cat = path.join(desk, ".claude/cache/model-catalog");
  for (const d of [state, bin, recs, projects, cat, path.join(desk, ".claude", "sessions")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  fs.writeFileSync(path.join(cat, "t-ccd.json"), JSON.stringify(CATALOG));
  const transcript = (id) => path.join(projects, `cli-${id}.jsonl`);
  for (const [id, s] of Object.entries(sessions)) {
    fs.writeFileSync(path.join(recs, `${id}.json`), JSON.stringify({ sessionId: id, cliSessionId: `cli-${id}`, title: id, createdAt: Date.now(),
                                                                       ...(s.model !== undefined ? { model: s.model } : {}) }));
    if (s.lines) fs.writeFileSync(transcript(id), s.lines.map((l) => (typeof l === "string" ? l : JSON.stringify(l)) + "\n").join(""));
  }
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop" } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  await up(base);
  const call = async (p) => {
    const r = await fetch(base + p, { headers: { authorization: `Bearer ${TOKEN}` } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const listed = async (id) => ((await call("/v1/sessions")).json.sessions.find((s) => s.id === id) || {}).context;
  const read = async (id) => (await call(`/v1/sessions/${id}/messages?limit=5`)).json;
  // a follower, as Azaria's open conversation is one (its stream): the door refreshes its parser every second
  const follow = (id) => {
    const ctl = new AbortController();
    fetch(`${base}/v1/sessions/${id}/events`, { headers: { authorization: `Bearer ${TOKEN}` }, signal: ctl.signal })
      .then(async (r) => { for await (const _ of r.body) { /* read, so the door's writes never back up */ } }).catch(() => {});
    return () => ctl.abort();
  };
  const calls = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean); } catch { return []; } };
  return { call, listed, read, follow, calls, text: (id) => fs.readFileSync(transcript(id), "utf8"), log: () => err, stop: () => child.kill("SIGKILL"),
           append: (id, ...lines) => fs.appendFileSync(transcript(id), lines.map((l) => (typeof l === "string" ? l : JSON.stringify(l)) + "\n").join("")) };
}

test("the models carry their window; a read says the context, the list says it while the parser is current, and nothing is driven", async (t) => {
  const a = await adapter({ local_ctx: { model: "claude-opus-5-5", lines: [said("סקירה"), answer(usage(3, 400000, 12000))] } });
  t.after(a.stop);
  const models = (await a.call("/v1/models")).json.models;
  assert.deepEqual(models.map((m) => [m.id, m.window]), [["claude-opus-5-5", 1000000], ["claude-haiku-4-5-20251001", 200000]], a.log());
  assert.equal(await a.listed("local_ctx"), null, "the list never reads a transcript: nobody has read this one");
  const m = await a.read("local_ctx");
  assert.deepEqual(m.context, { used: 412003, window: 1000000 }, "input + cache read + cache write; the output is not counted");
  assert.ok(m.events.some((e) => e.type === "assistant"), "the read is the read it always was");
  assert.deepEqual(await a.listed("local_ctx"), { used: 412003, window: 1000000 }, "the list right after carries the same");
  assert.deepEqual((await a.call("/v1/sessions/local_ctx")).json.context, { used: 412003, window: 1000000 });
  assert.deepEqual((await a.call("/v1/sessions/local_ctx")).json.tokens, {}, "the contract's own field is as it was");
  assert.deepEqual(a.calls(), [], "no docker call: the ring presses nothing");
});

test("each record settles it as the app's ring does: an error says nothing, a compaction or a prompt too long is unknown until the next answer", async (t) => {
  const a = await adapter({ local_ctx: { model: "claude-opus-5-5", lines: [said("א"), answer(usage(3, 400000, 12000))] } });
  t.after(a.stop);
  const now = async () => (await a.read("local_ctx")).context;
  assert.deepEqual(await now(), { used: 412003, window: 1000000 });
  a.append("local_ctx", apiError("API Error: Overloaded"), said("again"), subagent(usage(1, 90000, 0)), { type: "cost-state", modelUsage: { x: { inputTokens: 9e6 } } });
  assert.deepEqual(await now(), { used: 412003, window: 1000000 }, "a synthetic error, a person, a subagent and a cost line say nothing");
  a.append("local_ctx", compacted({}));
  assert.equal(await now(), null, "a compaction that does not say its size: not known");
  a.append("local_ctx", answer(usage(10, 20000, 5000)));
  assert.deepEqual(await now(), { used: 25010, window: 1000000 }, "the next answer is known again");
  a.append("local_ctx", compacted({ postTokens: 18684 }));
  assert.deepEqual(await now(), { used: 18684, window: 1000000 }, "a compaction that says its size is that");
  a.append("local_ctx", apiError("Prompt is too long"));
  assert.equal(await now(), null, "«Prompt is too long»: not known");
  assert.equal(await a.listed("local_ctx"), null, "…and the list says the same");
});

test("a window that is not known is no context: a model the catalog does not hold, no model, no transcript; `[1m]` is a million", async (t) => {
  const lines = [said("x"), answer(usage(2, 300000, 0))];
  const a = await adapter({ local_odd: { model: "claude-nonesuch-9", lines }, local_none: { lines }, local_1m: { model: "claude-opus-4-6[1m]", lines },
                            local_haiku: { model: "claude-haiku-4-5-20251001", lines }, local_bare: { model: "claude-opus-5-5" } });
  t.after(a.stop);
  assert.equal((await a.read("local_odd")).context, null, "a model the catalog does not hold");
  assert.equal((await a.read("local_none")).context, null, "a record that names no model");
  assert.equal((await a.read("local_bare")).context, null, "a record with no transcript");
  assert.deepEqual((await a.read("local_1m")).context, { used: 300002, window: 1000000 }, "Claude Code's [1m] alias, by its name");
  assert.deepEqual((await a.read("local_haiku")).context, { used: 300002, window: 200000 }, "past the window: the number as it is (the screen fills its ring)");
});

test("a 30 MB tool result between two answers: the later answer's usage, read in under 5 s", async (t) => {
  const big = { type: "user", isSidechain: false, timestamp: at(),
                message: { role: "user", content: [{ type: "tool_result", tool_use_id: "toolu_1", content: "0123456789".repeat(3 << 20) }] } };
  const a = await adapter({ local_big: { model: "claude-opus-5-5", lines: [said("קרא"), answer(usage(1, 100, 0)), big, answer(usage(4, 654000, 317))] } });
  t.after(a.stop);
  const own = Date.now();
  assert.equal(a.text("local_big").split("\n").length, 5);
  const t0 = Date.now(), plain = t0 - own;      // what this machine takes now to read the same file, and no more
  const m = await a.read("local_big");
  const ms = Date.now() - t0;
  assert.deepEqual(m.context, { used: 654321, window: 1000000 }, a.log());
  assert.ok(ms < 5000 * SLOW + 20 * plain, `${ms} ms (a plain read: ${plain} ms)`);
});

test("a parser nobody refreshed for 10 s says nothing; one that is followed stays current and follows each new answer", async (t) => {
  const lines = [said("x"), answer(usage(3, 400000, 12000))];
  const a = await adapter({ local_read: { model: "claude-opus-5-5", lines }, local_followed: { model: "claude-opus-5-5", lines } });
  t.after(a.stop);
  assert.deepEqual((await a.read("local_read")).context, { used: 412003, window: 1000000 });
  const unfollow = a.follow("local_followed");
  t.after(unfollow);
  assert.ok(await until(async () => !!(await a.listed("local_followed"))), a.log());
  a.append("local_followed", answer(usage(5, 500000, 0)));
  assert.ok(await until(async () => (await a.listed("local_followed") || {}).used === 500005), "a new answer, said by the list alone: the follower's poll read it");
  await sleep(10500);
  assert.equal(await a.listed("local_read"), null, "read once, 10 s ago: it may be behind its transcript, so it says nothing");
  assert.deepEqual(await a.listed("local_followed"), { used: 500005, window: 1000000 }, "followed: still current");
  assert.deepEqual((await a.read("local_read")).context, { used: 412003, window: 1000000 }, "read again: there again");
});
