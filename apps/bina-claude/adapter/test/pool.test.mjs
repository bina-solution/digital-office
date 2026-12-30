// The warm pool (DGO-3349): sessions opened in advance so a new conversation is the next message of one whose process is
// up — 1–3 s instead of the app's 40–72 s (measured on the Dell 2026-12-14). Its rules (pool.mjs), then the real server
// on a fake app home and a fake `docker`: a round primes one when the app's container has room, the list does not show
// it, a new conversation is sent into it and named by its request, and the next round primes another.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import http from "node:http";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { BRIEF, createPool, isBrief, modeOf, setOf, targetOf, wordsOf } from "../pool.mjs";
import { SLOW, officeEnv, until, up } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "t".repeat(40);
const ENVELOPE = "⁣bina-envelope⁣";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "pool-"));

test("its size is the app's container's room over the floor, never more than its most, nothing unmeasured", () => {
  assert.equal(targetOf({ current: 4056, max: 4096 }, { most: 2, floor: 500 }), 0, "the Dell at 99%: no pool");
  assert.equal(targetOf({ current: 3000, max: 4096 }, { most: 2, floor: 500, per: 350 }), 1);
  assert.equal(targetOf({ current: 1000, max: 4096 }, { most: 2, floor: 500, per: 350 }), 2, "its most");
  assert.equal(targetOf(null, { most: 2 }), 0, "a container not read is no room");
});

test("a request's mode and words, as the door wraps them", () => {
  assert.equal(modeOf("plain words"), null);
  assert.equal(modeOf(`${ENVELOPE}${JSON.stringify({ set: { mode: "plan", model: "claude-opus-5-5" } })}\nhi`), "plan");
  assert.equal(modeOf(`${ENVELOPE}${JSON.stringify({ files: ["a"] })}\nhi`), null);
  assert.equal(wordsOf(`${ENVELOPE}{"set":{"mode":"plan"}}\n  שלום   עולם `), "שלום עולם");
  assert.deepEqual(setOf(`${ENVELOPE}${JSON.stringify({ set: { mode: "plan", model: "claude-opus-5-5" } })}\nhi`), { mode: "plan", model: "claude-opus-5-5" });
  assert.deepEqual(setOf("plain words"), {});
  assert.ok(isBrief(BRIEF) && isBrief(`${BRIEF} (a1b2c3d4)`) && isBrief(BRIEF.slice(1)), "the brief, with its mark, with or without the direction mark");
  assert.ok(!isBrief("hello") && !isBrief(""), "anyone else's words are not");
});

test("taken: the oldest ready one in the settings asked; never one busy, gone, archived, mid-brief or set otherwise", () => {
  const d = tmp(), keep = path.join(d, "keep");
  fs.writeFileSync(keep, "local_owner\n");
  let t = 1000;
  const pool = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep, now: () => t });
  pool.add("local_a"); t += 10; pool.add("local_b"); t += 10; pool.add("local_c"); t += 10; pool.add("local_d");
  assert.deepEqual(fs.readFileSync(keep, "utf8").trim().split("\n"), ["local_owner", "local_a", "local_b", "local_c", "local_d"], "kept from the reaper; the owner's line stays");
  const recs = new Map([["local_a", { permissionMode: "default", completedTurns: 1 }],
                        ["local_b", { permissionMode: "bypassPermissions", model: "claude-opus-5-5", completedTurns: 1 }],
                        ["local_c", { permissionMode: "bypassPermissions", completedTurns: 1, isArchived: true }],
                        ["local_d", { permissionMode: "bypassPermissions", completedTurns: 0 }]]);
  const live = new Map([["local_a", { status: "busy" }], ["local_b", { status: "idle" }], ["local_c", { status: "idle" }], ["local_d", { status: "idle" }]]);
  const dead = () => false;
  assert.equal(pool.take(recs, live, dead, "plan"), null, "no ready one in that mode");
  assert.equal(pool.take(recs, live, dead, { model: "claude-sonnet-5-5" }), null, "nor on that model");
  assert.equal(pool.take(recs, live, dead, { mode: "bypassPermissions", model: "claude-opus-5-5" }), "local_b",
               "busy, archived and a brief not yet answered (local_d) are not ready");
  assert.deepEqual(pool.primed(), ["local_a", "local_c", "local_d"]);
  assert.ok(!fs.readFileSync(keep, "utf8").includes("local_b"), "a taken one leaves the keep list");
  assert.ok(pool.knows("local_b") && !pool.hides("local_b") && pool.titleOf("local_b") === null,
            "known as taken from the take on — while its request is sent, no round reads it as a stray");
  pool.named("local_b", "the request's words");
  assert.equal(pool.titleOf("local_b"), "the request's words");
  // the state says which lines of the keep list are the pool's: a restart takes them back out, never leaves them
  const again = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep, now: () => t });
  assert.equal(again.take(recs, new Map([["local_d", { status: "idle" }]]), dead, null), null);
  recs.get("local_d").completedTurns = 1;
  assert.equal(again.take(recs, live, dead, null), "local_d");
  assert.deepEqual(fs.readFileSync(keep, "utf8").trim().split("\n"), ["local_owner", "local_a", "local_c"]);
});

test("spent at once: a taken one whose text rests unsent in its box is hidden, never taken again, known as the pool's", () => {
  const d = tmp(), keep = path.join(d, "keep");
  const pool = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep, now: () => 1 });
  pool.add("local_a");
  const recs = new Map([["local_a", { completedTurns: 1 }]]), live = new Map([["local_a", { status: "idle" }]]);
  assert.equal(pool.take(recs, live, () => false, null), "local_a");
  pool.spend("local_a", "the request's words");
  assert.ok(pool.hides("local_a") && pool.knows("local_a") && pool.titleOf("local_a") === null, "hidden, not named");
  assert.deepEqual(pool.primed(), []);
  assert.equal(pool.take(recs, live, () => false, null), null, "never taken again");
  assert.deepEqual(pool.retire(recs, live, () => false), [], "a round leaves it retired while nothing ran in it");
  const again = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep, now: () => 1 });
  assert.ok(again.hides("local_a"), "kept so across a restart");
  // its text sent from the app's own screen after all (the door's answer said it could be): a turn ran — shown again
  recs.get("local_a").completedTurns = 2;
  again.retire(recs, live, () => false);
  assert.ok(!again.hides("local_a") && again.titleOf("local_a") === "the request's words",
            "somebody's now: listed under its request's words, never hidden for good");
  // one the pool takes again (re-added as a stray) and names: never retitled later by the old unsent words (round 3)
  const third = createPool({ statePath: path.join(d, "p3.json"), keepPath: keep, now: () => 1 });
  third.spend("local_b", "old words"); third.add("local_b"); recs.set("local_b", { completedTurns: 1 });
  live.set("local_b", { status: "idle" });
  assert.equal(third.take(recs, live, () => false, null), "local_b");
  third.named("local_b", "its new request");
  recs.get("local_b").completedTurns = 2;
  third.retire(recs, live, () => false);
  assert.equal(third.titleOf("local_b"), "its new request");
});

test("retired, never by age: archived at once, a record or process gone two rounds running, a brief never answered — spent and hidden", () => {
  const d = tmp(), keep = path.join(d, "keep");
  let t = 0;
  const pool = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep, now: () => t });
  for (const id of ["local_old", "local_noproc", "local_norec", "local_blip", "local_arch", "local_stuck", "local_his"]) pool.add(id);
  const done = { completedTurns: 1 };
  const recs = new Map([["local_old", done], ["local_noproc", done], ["local_blip", done], ["local_arch", { ...done, isArchived: true }],
                        ["local_stuck", { completedTurns: 0 }], ["local_his", { completedTurns: 2 }]]);
  const live = new Map([["local_old", { status: "idle" }], ["local_arch", { status: "idle" }], ["local_stuck", { status: "idle" }],
                        ["local_his", { status: "idle" }]]);
  t = 7 * 24 * 3600 * 1000;
  assert.deepEqual(pool.retire(recs, live, () => false).sort(), ["local_arch", "local_stuck"],
                   "a week old is not a reason; archived is, and a brief not answered 10 min on; a missing record waits a round");
  assert.ok(!pool.hides("local_his") && pool.knows("local_his") && pool.titleOf("local_his") === null,
            "one he wrote in from the app's sidebar is his again: shown, named by the app, never taken");
  live.set("local_blip", { status: "idle" });                        // its live file was mid-write a round ago
  assert.deepEqual(pool.retire(recs, live, () => false).sort(), ["local_noproc", "local_norec"], "missing two rounds running");
  assert.deepEqual(pool.primed(), ["local_old", "local_blip"]);
  assert.deepEqual(fs.readFileSync(keep, "utf8").trim().split("\n"), ["local_old", "local_blip"]);
  assert.ok(pool.hides("local_noproc") && pool.hides("local_old") && !pool.hides("local_other"), "spent and primed are the pool's");
  assert.ok(!pool.knows("local_other"));
  assert.equal(pool.wanted(3), 1, "one more wanted");
  const aged = createPool({ statePath: path.join(d, "aged.json"), maxAgeMs: 1000, now: () => t });
  aged.add("local_x"); t += 1001;
  assert.deepEqual(aged.retire(new Map([["local_x", {}]]), new Map([["local_x", { status: "idle" }]]), () => false), ["local_x"], "an age only when one is set");
});

test("the keep list is written aside and renamed, its owner and mode as they were", { skip: process.getuid && process.getuid() !== 0 && "needs root to give the file another owner" }, () => {
  const d = tmp(), keep = path.join(d, "keep");
  fs.writeFileSync(keep, "local_shabbat\n");
  fs.chmodSync(keep, 0o664);
  fs.chownSync(keep, 1000, 1000);
  const pool = createPool({ statePath: path.join(d, "pool.json"), keepPath: keep });
  pool.add("local_p");
  const s = fs.statSync(keep);
  assert.deepEqual([s.uid, s.gid, s.mode & 0o777], [1000, 1000, 0o664], "still the app's user's, as the Shabbat manager writes it");
  assert.deepEqual(fs.readdirSync(d).sort(), ["keep", "pool.json"], "nothing left aside");
  const fresh = path.join(d, "sub");
  fs.mkdirSync(fresh); fs.chownSync(fresh, 1000, 1000);
  createPool({ statePath: path.join(d, "p2.json"), keepPath: path.join(fresh, "keep") }).add("local_q");
  assert.equal(fs.statSync(path.join(fresh, "keep")).uid, 1000, "a first one is owned as its folder is");
});

// ── the server ────────────────────────────────────────────────────────────────────────────────────
// the app's side: `new` opens a session (its record, an idle live file, and its first turn — the words, an answer — in
// its transcript; with \`nowait\` it answers before saying which), `send` records what it was given and writes it to the
// transcript (FAKE_SEND_MS: as slowly; FAKE_MAYBE: words it answers «not-confirmed» for), the container's memory is MEM
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT, desk = process.env.FAKE_DESK;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify(o) + "\\n");
if (argv.some((a) => a.includes("memory.current"))) {
  // HARNESS CHANGED (DGO-3982): with FAKE_CGROUP the read the door handed is RUN as it is, on that folder in place of
  // the engine's — and noted («v1»: it asks version 1's files too); without it, MEM is answered whatever was asked
  if (process.env.FAKE_CGROUP) {
    const sh = argv[argv.length - 1];
    log({ verb: "mem", v1: sh.includes("memory.usage_in_bytes") });
    process.stdout.write(require("child_process").spawnSync("sh", ["-c", sh.split("/sys/fs/cgroup").join(process.env.FAKE_CGROUP)], { encoding: "utf8" }).stdout);
  } else process.stdout.write(process.env.FAKE_MEM + "\\n");
  process.exit(0);
}
const ENV = "\\u2063bina-envelope\\u2063";
const unwrap = (s) => (s.startsWith(ENV) ? [JSON.parse(s.slice(ENV.length).split("\\n", 1)[0]), s.slice(s.indexOf("\\n") + 1)] : [{}, s]);
const tx = (id) => path.join(desk, ".claude", "projects", "p", "cli-" + id + ".jsonl");
const turn = (id, said, answer) => fs.appendFileSync(tx(id), [
  { type: "user", message: { role: "user", content: said }, timestamp: new Date().toISOString() },
  { type: "assistant", message: { content: [{ type: "text", text: answer }] }, timestamp: new Date().toISOString() },
  { type: "system", subtype: "stop_hook_summary" }].map((o) => JSON.stringify(o)).join("\\n") + "\\n");
let input = "";
process.stdin.on("data", (d) => { input += d; });
const done = () => {
  // FAKE_NEW_LEFT_ONCE: «left» the first time a text with these words comes — taken the next time
  if (argv.includes("new") && process.env.FAKE_NEW_LEFT_ONCE && input.includes(process.env.FAKE_NEW_LEFT_ONCE) && !fs.existsSync(path.join(root, "left-once"))) {
    fs.writeFileSync(path.join(root, "left-once"), "");
    // HARNESS CHANGED (DGO-3982): the words it was given are noted — a priming typed again must be the same words
    log({ verb: "new", refused: true, input });
    return process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", left: true, error: "nothing was sent: the model could not be set" }) + "\\n");
  }
  // HARNESS CHANGED (DGO-3982): FAKE_NEW_UNSENT_ONCE — «not-sent» with NO «left» the first time such words come, as the
  // drive answered 2026-12-24 06:09:45Z while its own record kept the text as resting in the box
  if (argv.includes("new") && process.env.FAKE_NEW_UNSENT_ONCE && input.includes(process.env.FAKE_NEW_UNSENT_ONCE) && !fs.existsSync(path.join(root, "unsent-once"))) {
    fs.writeFileSync(path.join(root, "unsent-once"), "");
    log({ verb: "new", refused: true, input });
    return process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", error: "nothing was sent: a key or a click for the composer the link filled was not made" }) + "\\n");
  }
  if (argv.includes("new") && process.env.FAKE_NEW_LEFT) {   // refused once the text was in the box: «left»
    log({ verb: "new", refused: true });
    return process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", left: true, error: process.env.FAKE_NEW_LEFT }) + "\\n");
  }
  if (argv.includes("new")) {
    const [meta, text] = unwrap(input);
    const n = fs.readdirSync(path.join(desk, ".claude", "sessions")).length + 1, id = "local_p" + n;
    fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", id + ".json"),
      JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: text.slice(0, 30), createdAt: Date.now(), permissionMode: "bypassPermissions", completedTurns: 1,
                       // the model set for it, else the app's own (FAKE_APP_MODEL; none recorded without it) — FAKE_RECORDED whatever was set
                       model: process.env.FAKE_RECORDED || (meta.set || {}).model || process.env.FAKE_APP_MODEL || undefined,
                       // …and its effort, as the app records it (DGO-3976): the one set, else the account's own
                       effort: process.env.FAKE_RECORDED_EFFORT || (meta.set || {}).effort || "medium" }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", id + ".json"), JSON.stringify({ hostSessionId: id, status: "idle", startedAt: Date.now() }));
    turn(id, text, text.includes("opened in advance") ? "ready" : "an answer");
    log({ verb: "new", id, input, nowait: !!meta.nowait });
    return process.stdout.write(JSON.stringify(meta.nowait ? { ok: true, started: true } : { ok: true, id }) + "\\n");
  }
  const i = argv.indexOf("send");
  if (i >= 0) {
    const sid = argv[i + 1], [, text] = unwrap(input), maybe = process.env.FAKE_MAYBE && text.includes(process.env.FAKE_MAYBE);
    if (process.env.FAKE_SEND_UNSENT && text.includes(process.env.FAKE_SEND_UNSENT)) {   // nothing typed, nothing pressed
      log({ verb: "send", sid, input, unsent: true });
      return process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", id: sid, error: "nothing was sent: the session's box could not be focused" }) + "\\n");
    }
    if (process.env.FAKE_SEND_LEFT && text.includes(process.env.FAKE_SEND_LEFT)) {   // typed, Send refused: «left»
      log({ verb: "send", sid, input, left: true });
      return process.stdout.write(JSON.stringify({ ok: false, code: process.env.FAKE_SEND_LEFT_CODE || "not-focused", id: sid, left: true, error: "the composer does not hold this message as it was typed; nothing was sent — try again" }) + "\\n");
    }
    log({ verb: "sending", sid, input });
    return setTimeout(() => {
      turn(sid, text, "an answer to " + text);
      log({ verb: "send", sid, input });
      process.stdout.write(JSON.stringify(maybe ? { ok: false, code: "not-confirmed", error: "Return pressed, not seen" } : { ok: true, id: sid }) + "\\n");
    }, Number(process.env.FAKE_SEND_MS || 0));
  }
  const r = argv.indexOf("reap");
  if (r >= 0) log({ verb: "reap", cap: argv[r + 1] });
  const refused = r >= 0 && process.env.FAKE_REFUSED ? process.env.FAKE_REFUSED.split(",").map((s, k) => ({ session: s, pid: 100 + k, error: "Permission denied" })) : [];
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused }) + "\\n");
};
if (argv.includes("new") || argv.includes("send")) process.stdin.on("end", done); else done();
`;

// a machine's /proc/meminfo with `mb` MB available and no swap
const machineOf = (mb) => `MemTotal:       ${16000 * 1024} kB\nMemAvailable:   ${mb * 1024} kB\nSwapTotal:      0 kB\nSwapFree:       0 kB\n`;
// …put whole (written aside, then renamed): an adapter that reads it meanwhile never finds it empty («not read: the
// container's count stands» would prime one a test says is not primed)
const machineIs = (file, mb) => { fs.writeFileSync(file + ".new", machineOf(mb)); fs.renameSync(file + ".new", file); };

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(mem, extra = {}, pre = null) {
  const root = tmp(), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  for (const d of [state, bin, path.join(desk, ".config/Claude/claude-code-sessions/x/y"), path.join(desk, ".claude", "sessions"),
                   path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  if (pre) pre(desk);
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  // HARNESS CHANGED (DGO-3982): the machine's memory is a file of this adapter's own, a roomy one, unless its test
  // gives another — the pool now reads the machine too, and no test here is about the machine the tests run on
  fs.writeFileSync(path.join(root, "meminfo"), machineOf(8000));
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, FAKE_DESK: desk, FAKE_MEM: mem, ...officeEnv(REPO),
    BINA_CLAUDE_MEMINFO: path.join(root, "meminfo"),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "1",
    BINA_CLAUDE_POOL_ROUND_MS: "300", ...extra } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  await up(base);
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
                                      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const calls = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };
  return { call, calls, until, desk, log: () => err, stop: () => child.kill("SIGKILL") };
}

test("the door primes one, hides it, gives it to the next new conversation under its request's name, primes another", async (t) => {
  // another session of the app mid-turn the whole time (an agent at work): no reason not to prime — it is not the hand
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, {}, (desk) => {
    fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", "local_agent.json"),
                     JSON.stringify({ sessionId: "local_agent", cliSessionId: "cli-local_agent", title: "an agent", createdAt: Date.now() - 3600000 }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_agent.json"), JSON.stringify({ hostSessionId: "local_agent", status: "busy", startedAt: Date.now() }));
  });
  t.after(a.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new")), "a round primed one: " + a.log());
  const primed = a.calls().find((c) => c.verb === "new");
  assert.ok(primed.nowait && isBrief(wordsOf(primed.input)) && wordsOf(primed.input) !== wordsOf(BRIEF),
            "primed with the pool's brief and its own mark, not holding the hand: " + primed.input);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  assert.ok(!(await a.call("/v1/sessions")).json.sessions.some((s) => s.id === primed.id), "a primed one is not listed");
  const made = await a.call("/v1/sessions", { text: "hello from the owner" });
  assert.equal(made.status, 201, JSON.stringify(made.json) + a.log());
  assert.equal(made.json.id, primed.id, "the new conversation is the primed session");
  assert.deepEqual(a.calls().filter((c) => c.verb === "send").map((c) => [c.sid, wordsOf(c.input)]), [[primed.id, "hello from the owner"]]);   // TEST CHANGED (DGO-3976): the words, whatever its envelope
  const listed = (await a.call("/v1/sessions")).json.sessions.find((s) => s.id === primed.id);
  assert.equal(listed && listed.title, "hello from the owner", "named by its request, never the brief");
  const said = (await a.call(`/v1/sessions/${primed.id}/messages`)).json.events.filter((e) => e.text).map((e) => e.text);
  assert.deepEqual(said, ["hello from the owner", "an answer to hello from the owner"], "the brief's turn is not in his conversation");
  // refilled right after the take, while his answer is being written: the priming holds the hand only until Return
  assert.ok(await a.until(() => a.calls().filter((c) => c.verb === "new").length === 2, 5000), "refilled after the take: " + a.log());
  assert.ok(a.calls().filter((c) => c.verb === "new").every((c) => c.nowait), "every priming without waiting for the app");
});

test("a text over the composer's measured reach is refused before any session is taken — the primed one stays the pool's", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`);
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  const long = "x".repeat(8001);                        // one over the 8,000
  const r = await a.call("/v1/sessions", { text: long });
  assert.deepEqual([r.status, r.json.code], [413, "too-large"], JSON.stringify(r.json));
  assert.equal(r.json.error, "too long to type into the app (8001 characters, 1 line; at most 8000 characters and 100 " +
               "lines) — nothing was taken or typed; send it as a file the session reads");
  const p = await a.call("/v1/sessions", {});           // a promise: its first message starts it — refused the same
  const m = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: long });
  assert.deepEqual([m.status, m.json.code], [413, "too-large"], JSON.stringify(m.json));
  assert.equal(a.calls().filter((c) => c.verb === "send" || (c.verb === "new" && !c.nowait)).length, 0, "nothing typed anywhere");
  assert.equal((await a.call("/v1/health")).json.pool.primed, 1, "the primed one still the pool's");
  const first = a.calls().find((c) => c.verb === "new").id;
  const ok = await a.call("/v1/sessions", { text: "y".repeat(8000) });     // at the limit: taken as before
  assert.equal(ok.status, 201, JSON.stringify(ok.json));
  assert.equal(ok.json.id, first, "into the FIRST primed session: the refusals above took nothing (the reader)");
  // the settings' envelope is not what is typed: 8,000 characters with an effort set are accepted too (201, or 202 in
  // the line while a priming holds the hand — never 413)
  const set = await a.call("/v1/sessions", { text: "w".repeat(8000), effort: "high" });
  assert.ok([201, 202].includes(set.status), JSON.stringify(set.json) + a.log());
});

test("a warm start whose text the drive left unsent in the box: refused as before, never cold — the session named in the answer and retired", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, { FAKE_SEND_LEFT: "left-probe" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  const primed = a.calls().find((c) => c.verb === "new").id;
  const r = await a.call("/v1/sessions", { text: "a left-probe request" });
  assert.deepEqual([r.status, r.json.code, r.json.touched], [409, "left-in-composer", primed], JSON.stringify(r.json) + a.log());
  assert.match(r.json.error, new RegExp(`the warm pool's ${primed} took it; retired from the pool\\)$`));
  assert.ok(!("id" in r.json), "never its `id`: the request is in no conversation");
  assert.ok(!a.calls().some((c) => c.verb === "new" && !c.nowait), "never a cold start: its text rests in that box");
  assert.ok(!(await a.call("/v1/sessions")).json.sessions.some((s) => s.id === primed), "never listed renamed and empty");
  // RETIRED, not given back: the next request is never sent into it (the reader)
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1, 8000), "primed another: " + a.log());
  const next = await a.call("/v1/sessions", { text: "the next request" });
  assert.equal(next.status, 201, JSON.stringify(next.json));
  assert.notEqual(next.json.id, primed);
  assert.equal(a.calls().filter((c) => c.verb === "send" && c.sid === primed).length, 1, "sent into once, never again");
});

test("a warm start left unsent because a turn began in that session: it is somebody's — named and listed, as before", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, { FAKE_SEND_LEFT: "left-probe", FAKE_SEND_LEFT_CODE: "busy" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  const primed = a.calls().find((c) => c.verb === "new").id;
  const r = await a.call("/v1/sessions", { text: "a left-probe request" });
  assert.deepEqual([r.status, r.json.code, r.json.touched], [409, "left-in-composer", primed], JSON.stringify(r.json));
  assert.match(r.json.error, /a turn began in it, so it is listed\)$/);
  const listed = (await a.call("/v1/sessions")).json.sessions.find((s) => s.id === primed);
  assert.equal(listed && listed.title, "a left-probe request", "listed under the request's words");
});

test("a steer typed mid-turn (the app's `queued_command`, origin human) is said as the person's, in the running turn — the app's own queued items never", async (t) => {
  // the records as the app writes them (measured on the Dell 2026-12-15, the DGO-3301 steer-drive and this office's
  // task notifications and cross-session messages)
  const q = (prompt, origin, extra = {}) => ({ type: "attachment", timestamp: new Date().toISOString(),
    attachment: { type: "queued_command", prompt, commandMode: origin === "task-notification" ? "task-notification" : "prompt",
                  ...(origin ? { origin: { kind: origin } } : {}), ...extra } });
  const lines = [
    { type: "user", message: { role: "user", content: "do the work" }, timestamp: new Date().toISOString() },
    { type: "assistant", message: { content: [{ type: "text", text: "working" }] }, timestamp: new Date().toISOString() },
    q("also say STEERED", "human", { humanTurn: true }),
    q("<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>", "task-notification"),
    q('<cross-session-message from="local_x">a peer\'s words</cross-session-message>', "peer", { isMeta: true }),
    q("[Cross-session delivery notice] dropped", null, { isMeta: true }),
    q("a coordinator's words", "coordinator"),                // not meta, «prompt» — only its origin tells (the reader)
    q([{ type: "text", text: "and this, with a file" }, { type: "image" }], "human"),   // a prompt of blocks
    { type: "assistant", message: { content: [{ type: "text", text: "done STEERED" }] }, timestamp: new Date().toISOString() },
    { type: "system", subtype: "stop_hook_summary" }];
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, { BINA_CLAUDE_POOL: "0" }, (desk) => {
    fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", "local_s.json"),
                     JSON.stringify({ sessionId: "local_s", cliSessionId: "cli-local_s", title: "a session", createdAt: Date.now() - 60000 }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_s.json"), JSON.stringify({ hostSessionId: "local_s", status: "idle", startedAt: Date.now() }));
    fs.writeFileSync(path.join(desk, ".claude", "projects", "p", "cli-local_s.jsonl"), lines.map((l) => JSON.stringify(l)).join("\n") + "\n");
  });
  t.after(a.stop);
  const evs = (await a.call("/v1/sessions/local_s/messages")).json.events;
  assert.deepEqual(evs.filter((e) => e.text).map((e) => [e.type, e.text, e.source || null]),
                   [["user", "do the work", "user"], ["assistant", "working", null], ["user", "also say STEERED", "steer"],
                    ["user", "and this, with a file", "steer"], ["assistant", "done STEERED", null]], JSON.stringify(evs));
  assert.equal(evs.filter((e) => e.type === "turn.start").length, 1, "a steer opens no turn");
  // in the running turn: between its prompt and the one «completed» end (the ordered list above, and the end below)
  assert.deepEqual(evs.filter((e) => e.type === "turn.end").map((e) => e.reason), ["completed"], "nor ends one");
});

// his session local_o, idle; the pool's first round 2.5 s after the door starts: his message (lane «owner», through the
// door — the hold counts from this door's delivery) arrives before it
async function hisTurn(status) {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, { BINA_CLAUDE_POOL_ROUND_MS: "2500" }, (desk) => {
    fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", "local_o.json"),
                     JSON.stringify({ sessionId: "local_o", cliSessionId: "cli-local_o", title: "his", createdAt: Date.now() - 60000 }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_o.json"), JSON.stringify({ hostSessionId: "local_o", status: "idle", startedAt: Date.now() }));
  });
  const r = await a.call("/v1/sessions/local_o/messages", { text: "his request", lane: "owner" });
  assert.equal(r.status, 202, JSON.stringify(r.json) + a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 0, "no round ran before his message");
  const live = (st) => fs.writeFileSync(path.join(a.desk, ".claude", "sessions", "local_o.json"),
                                        JSON.stringify({ hostSessionId: "local_o", status: st, startedAt: Date.now() }));
  live(status);                                            // his turn, as the app shows it
  return { a, live };
}

test("no priming starts while a turn the owner started runs — he may steer it; it primes once that turn has ended", async (t) => {
  const { a, live } = await hisTurn("busy");
  t.after(a.stop);
  // rounds ran and were held — said once (the reader: a sleep alone proves no round ran)
  assert.ok(await a.until(() => /pool: no priming while the owner's turn in local_o runs — he may steer it/.test(a.log()), 10000), a.log());
  await sleep(5500);                                      // two more rounds of 2.5 s
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 0, "no priming while his turn runs: " + a.log());
  assert.equal((a.log().match(/no priming while the owner's turn in local_o/g) || []).length, 1, "said once, not every round");
  live("idle");                                            // his turn ends
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait), 15000), "primed once it ended: " + a.log());
});

test("an owner's turn WAITING on him holds no priming: a steer is refused there anyway, and his question may stay open all night", async (t) => {
  const { a } = await hisTurn("waiting");
  t.after(a.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait), 15000), "primed: " + a.log());
  assert.doesNotMatch(a.log(), /no priming while the owner's turn/);
});

test("a brief session no priming here waits for (the door restarted mid-priming) joins the pool, hidden — none opened for it", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, {}, (desk) => {
    const id = "local_stray";
    fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", id + ".json"),
                     JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: "A session the office", createdAt: Date.now() - 60000, completedTurns: 1, effort: "xhigh" }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", id + ".json"), JSON.stringify({ hostSessionId: id, status: "idle", startedAt: Date.now() }));
    // as the app may write it: the direction mark dropped, the priming's mark after it
    fs.writeFileSync(path.join(desk, ".claude", "projects", "p", "cli-" + id + ".jsonl"),
                     JSON.stringify({ type: "user", message: { role: "user", content: BRIEF.slice(1) + " (0a1b2c3d)" } }) + "\n");
  });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  assert.match(a.log(), /local_stray, a brief session no priming here was waiting for, joined the pool/);
  assert.ok(!(await a.call("/v1/sessions")).json.sessions.some((s) => s.id === "local_stray"), "not listed");
  await sleep(1500);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 0, "the pool is full: nothing opened");
  const made = await a.call("/v1/sessions", { text: "into the stray" });
  assert.equal(made.json.id, "local_stray", JSON.stringify(made.json));
});

test("a retry of a request being sent into a warm session is refused «locked» — never queued, never sent twice", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, { FAKE_SEND_MS: String(1500 * SLOW) });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  const first = a.call("/v1/sessions", { text: "one" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "sending")), a.log());
  const retry = await a.call("/v1/sessions", { text: "one" });
  assert.equal(retry.status, 409, JSON.stringify(retry.json));
  assert.equal(retry.json.code, "locked");
  assert.equal((await first).status, 201);
  await sleep(2500);
  const of = (w) => a.calls().filter((c) => (c.verb === "send" || c.verb === "new") && wordsOf(c.input) === w);   // TEST CHANGED (DGO-3976): the words, whatever its envelope
  assert.equal(of("one").length, 1, "sent once: " + JSON.stringify(a.calls()));
});

test("a warm start that may have gone in is adopted when its transcript shows the words after the brief", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`,
                          { BINA_CLAUDE_POOL: "2", FAKE_SEND_MS: String(1500 * SLOW), FAKE_MAYBE: "maybe", BINA_CLAUDE_ADOPT_EVERY_MS: "200" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 2, 15000), a.log());
  const first = a.call("/v1/sessions", { text: "the first" });
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "sending")), a.log());
  const queued = await a.call("/v1/sessions", { text: "maybe words" });     // the hand is busy: a promise, in the line
  assert.equal(queued.status, 202, JSON.stringify(queued.json));
  assert.equal((await first).status, 201);
  assert.ok(await a.until(() => /its start ended «not-confirmed», and the app shows its session with its words/.test(a.log()), 15000), a.log());
  const into = a.calls().find((c) => c.verb === "send" && wordsOf(c.input) === "maybe words");
  assert.ok(into && new RegExp(`${queued.json.id}: .*— ${into.sid}`).test(a.log()), "adopted as the warm session it went into");
  assert.equal(a.calls().filter((c) => c.verb === "new" && wordsOf(c.input) === "maybe words").length, 0, "never a second copy");
});

// the Dell's container as measured 2026-12-14 10:0xZ: charged 3,893 of 4,096 MB, of which inactive file cache 962 and
// reclaimable slab 161 — what the kernel takes back the moment a process asks
const MB = 1048576;
const DELL = [3893 * MB, 4096 * MB, `anon ${2111 * MB}`, `file ${1541 * MB}`, `inactive_file ${962 * MB}`,
              `active_file ${566 * MB}`, `slab_reclaimable ${161 * MB}`, `slab_unreclaimable ${14 * MB}`].join("\n");

test("the container's room is what the machine would call available: its reclaimable cache is room — and swap is pressure", async () => {
  const { memOf, boxOf } = await import("../server.mjs");
  assert.deepEqual(memOf(DELL), { current: 2770, max: 4096, charged: 3893, reclaimable: 1123, swap: 0 });
  assert.equal(targetOf(memOf(DELL), { most: 1, floor: 500 }), 1, "1,326 MB of room: one primed");
  assert.deepEqual(memOf(`${3800 * MB}\n${4096 * MB}`), { current: 3800, max: 4096, charged: 3800, reclaimable: 0, swap: 0 }, "no stat: as charged");
  assert.equal(memOf("max\n"), null, "not measured: null, never a guess");
  const swapped = (mb) => memOf(`${DELL}\nswap_current ${mb * MB}`);
  assert.equal(swapped(928).swap, 928);
  assert.deepEqual([boxOf(swapped(928)).tight, boxOf(swapped(1100)).tight, boxOf(swapped(1100)).critical, boxOf(swapped(2100)).critical],
                   [false, true, false, true], "the Dell's 928 MB is under a quarter of 4,096; 1,100 tight; 2,100 critical");
});

test("the door primes on the Dell's measured container — charged 3,893 of 4,096 MB, mostly cache", async (t) => {
  const a = await adapter(DELL);
  t.after(a.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait)), "primed: " + a.log());
  const h = (await a.call("/v1/health")).json.pool;
  assert.deepEqual([h.memory_mb.current, h.memory_mb.charged], [2770, 3893], JSON.stringify(h));
});

test("a priming the drive refused says the drive's own reason in the door's log, not its code alone", async (t) => {
  const a = await adapter(DELL, { FAKE_NEW_LEFT: "nothing was sent: the composer the link filled did not give the text back" });
  t.after(a.stop);
  assert.ok(await a.until(() => /pool: not primed \(left-in-composer: nothing was sent: the composer the link filled did not give the text back/.test(a.log())), a.log());
});

test("a container swapping over a quarter of its limit primes nothing, whatever its cache leaves as room", async (t) => {
  const a = await adapter(`${DELL}\nswap_current ${1100 * MB}`);
  t.after(a.stop);
  assert.ok(await a.until(async () => (((await a.call("/v1/health")).json.pool || {}).memory_mb || {}).swap === 1100), a.log());
  await sleep(1500);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 0, "nothing primed: " + a.log());
});

test("no room in the app's container: no pool, and a new conversation opens as before", async (t) => {
  const a = await adapter(`${4056 * 1048576}\n${4096 * 1048576}`);
  t.after(a.stop);
  await sleep(1500);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 0, "nothing primed at 99%");
  const made = await a.call("/v1/sessions", { text: "a cold one" });
  assert.equal(made.status, 201, JSON.stringify(made.json));
  // TEST CHANGED (DGO-3976): a start that names no effort carries the office's own in its envelope — xhigh
  assert.deepEqual(a.calls().filter((c) => c.verb === "new").map((c) => [setOf(c.input), wordsOf(c.input)]), [[{ effort: "xhigh" }, "a cold one"]]);
});

test("the cap of live sessions reads the app's container: full, it keeps two; with room, all eight", async (t) => {
  // the Dell, 2026-12-14: the VM had 7.5 GB available while the app's container sat at 4,056 of 4,096 MB, swapping
  const full = await adapter(`${3800 * 1048576}\n${4096 * 1048576}`, { BINA_CLAUDE_MAX_SESSIONS: "8", BINA_CLAUDE_REAP_MS: "1000", BINA_CLAUDE_POOL: "0" });
  t.after(full.stop);
  const roomy = await adapter(`${1500 * 1048576}\n${4096 * 1048576}`, { BINA_CLAUDE_MAX_SESSIONS: "8", BINA_CLAUDE_REAP_MS: "1000", BINA_CLAUDE_POOL: "0" });
  t.after(roomy.stop);
  const capOf = (a) => (a.calls().find((c) => c.verb === "reap") || {}).cap;
  assert.ok(await full.until(() => capOf(full)), "a reap round ran: " + full.log());
  assert.ok(await roomy.until(() => capOf(roomy)), "a reap round ran: " + roomy.log());
  assert.equal(capOf(full), "2", "296 MB of room: critical");
  assert.equal(capOf(roomy), "8", "2.5 GB of room: the cap as set");
});

test("a session the app refused to end is said in the door's health and its log — and nothing else is tried", async (t) => {
  const a = await adapter(`${3800 * 1048576}\n${4096 * 1048576}`,
                          { BINA_CLAUDE_MAX_SESSIONS: "8", BINA_CLAUDE_REAP_MS: "1000", BINA_CLAUDE_POOL: "0", FAKE_REFUSED: "local_x,local_y" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.reap || {}).refused === 2), "health: " + a.log());
  const h = (await a.call("/v1/health")).json.reap;
  assert.ok(h.refused_total >= 2 && h.at, JSON.stringify(h));
  assert.deepEqual([h.cap, h.over_cap, h.room_mb], [2, 2, 296], "over the cap, by how many, with how much room: " + JSON.stringify(h));
  assert.match(a.log(), /OVER THE CAP of 2 live sessions — the app's container is short of memory: 296 MB of room: the app refused to end 2 idle session\(s\) \(local_x: Permission denied, local_y: Permission denied\) — left running/);
  assert.deepEqual([...new Set(a.calls().map((c) => c.verb))].sort(), ["reap"], "only the cap's own `reap` asked of the driver");
});

// The Dell, 2026-12-15 02:03Z (DGO-3349, the conductor 02:30Z): 2,175 MB of room in its 6,144 MB, 1,787 MB in swap held
// by the idle sessions the app will not let the reap end — the pool stayed at 0 all night, every new conversation cold.
const LIVE = [`${(6144 - 2175) * MB}`, `${6144 * MB}`, `swap_current ${1787 * MB}`].join("\n");

test("swap alone, its room still over the tight line and one session's worth, keeps the pool's ONE primed session", async () => {
  const { memOf, boxOf, poolTarget } = await import("../server.mjs");
  const live = memOf(LIVE);
  assert.deepEqual([boxOf(live).tight, boxOf(live).critical], [true, false], "the Dell's box: tight by its swap, not critical");
  assert.equal(poolTarget(live, { most: 1 }), 1, "one primed, under that load");
  assert.equal(poolTarget(live, { most: 3 }), 1, "never more than one while tight");
  assert.equal(poolTarget(memOf(`${DELL}\nswap_current ${1100 * MB}`), { most: 1 }), 0, "1,326 MB of room: under 1,024 + 350 — none");
  assert.equal(poolTarget(memOf(`${(6144 - 2175) * MB}\n${6144 * MB}\nswap_current ${3100 * MB}`), { most: 1 }), 0, "critical: none");
  assert.equal(poolTarget(memOf(`${(6144 - 900) * MB}\n${6144 * MB}`), { most: 1 }), 0, "room under the tight line: none");
  assert.equal(poolTarget(memOf(`${1000 * MB}\n${4096 * MB}`), { most: 2 }), 2, "not tight: its full size, as before");
});

test("a round the hand kept back is asked again backing off 5, 10, 20, 40 s, then every 60 s — never faster", async () => {
  const { againDelay } = await import("../server.mjs");
  assert.deepEqual([0, 1, 2, 3, 4, 5, 9, 40].map((n) => againDelay(n, 5000)), [5000, 10000, 20000, 40000, 60000, 60000, 60000, 60000]);
});

test("a refused start's line: never for the door's own hand, nor for what the line will try again and say itself", async () => {
  // the reader: a busy night wrote «refused (cold; locked)» every few seconds — the line retries those, and says them
  const { refusalLine } = await import("../server.mjs");
  const fail = (code, extra = {}) => Object.assign(new Error(`nothing was sent: ${code}`), { code }, extra);
  assert.equal(refusalLine("cold", fail("locked", { held: true }), true), null, "the line's own hand: it goes the moment that ends");
  assert.match(refusalLine("cold", fail("locked", { held: true })), /refused \(cold; locked\)/,
               "a DIRECT start refused «locked»: retried by nobody — said (the second reader)");
  assert.equal(refusalLine("cold", fail("not-sent"), true), null, "the line's: it tries again, and says so itself");
  assert.match(refusalLine("cold", fail("mode-unconfirmed"), true), /refused \(cold; mode-unconfirmed\): nothing was sent/,
               "the line does not try that again: said here");
  assert.match(refusalLine("cold", fail("not-sent")), /refused \(cold; not-sent\)/, "a direct start: said here");
  assert.match(refusalLine("cold", fail("left-in-composer"), true), /left-in-composer/, "not one the line retries");
});

test("a direct message's line: its code as it is, one line whatever the drive's words hold, no file's name, none for a hand busy that moment", async () => {
  const { directEndLine } = await import("../server.mjs");
  assert.equal(directEndLine("local_x", { code: "left-in-composer", message: "the app kept\n dropping   the link" }, 26649),
               "[bina-claude] a direct message to local_x ended «left-in-composer» after 26.6 s: the app kept dropping the link");
  assert.equal(directEndLine("local_x", { code: "usage-limit", message: "the plan's limit" }, 4040),
               "[bina-claude] a direct message to local_x ended «usage-limit» after 4.0 s: the plan's limit", "the code says whether it went in");
  const long = directEndLine("local_x", { code: "unknown", message: "w ".repeat(450) }, 200000);
  assert.ok(long.startsWith("[bina-claude] a direct message to local_x ended «unknown» after 200.0 s: w w"));
  assert.equal(long.split(" s: ").pop().length, 400, "cut at 400 after its spaces were made one");
  assert.equal(directEndLine("local_x", { code: "unknown", message: "a\n\n\n b" + " ".repeat(500) + "c" }, 1).split(" s: ").pop(), "a b c",
               "made one line before the cut, never after");
  // nothing was tried: the hand was busy that moment — a sender that cannot follow a line asks again, and again
  assert.equal(directEndLine("local_x", { code: "locked", message: "the hand is busy" }, 0), null);
  assert.equal(directEndLine("local_x", { code: "locked", message: "the hand is busy" }, 999), null);
  assert.match(directEndLine("local_x", { code: "locked", message: "another call holds the screen" }, 61200), /ended «locked» after 61\.2 s: another call holds the screen$/,
               "a hand that kept it waiting is said");
  // a receipt's path ends with the file's own name — a person's words: cut, with what follows it
  assert.equal(directEndLine("local_x", { code: "not-sent", message: "the file .claude/uploads/bina-door/local_x/0a1b2c3d-my private plan.pdf is not one the door took" }, 1500),
               "[bina-claude] a direct message to local_x ended «not-sent» after 1.5 s: the file .claude/uploads/bina-door/local_x/0a1b2c3d-…");
  assert.equal(directEndLine("local_x", { code: "not-sent", message: "the file chooser did not take /config/x/.claude/uploads/bina-door/d-1/ffffffff-סוד.pdf" }, 1500).split(" s: ").pop(),
               "the file chooser did not take /config/x/.claude/uploads/bina-door/d-1/ffffffff-…");
  // whatever was thrown is put in words, and nothing here throws
  for (const [e, words] of [[new Error("no docker"), "no docker"], ["plain", "plain"], [undefined, ""], [null, ""], [0, ""], [{}, "[object Object]"]])
    assert.equal(directEndLine("local_x", e, 12), `[bina-claude] a direct message to local_x ended «error» after 0.0 s: ${words}`);
});

test("the door primes on the Dell's container of the night — tight by its swap alone", async (t) => {
  const a = await adapter(LIVE);
  t.after(a.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait)), "primed: " + a.log());
});

test("a new conversation the drive refused says its code and the drive's own words in the door's log", async (t) => {
  // the stage 3 video's cold «היי אופוס», 02:03:46Z: refused, its text taken back — and its reason nowhere but the answer
  const a = await adapter(`${1200 * MB}\n${4096 * MB}`, { BINA_CLAUDE_POOL: "0",
    FAKE_NEW_LEFT: "nothing was sent: the composer the link filled did not give the text back" });
  t.after(a.stop);
  const made = await a.call("/v1/sessions", { text: "היי אופוס" });
  // TEST CHANGED (DGO-3982): 409 before — such a start was the end of its message; now its sender gets the promise of
  // its session and the line types the same words again (turn-queue-http.test.mjs says the rest)
  assert.deepEqual([made.status, made.json.queued], [202, true], JSON.stringify(made.json));
  assert.ok(await a.until(() => /a new conversation refused \(cold; left-in-composer\): nothing was sent: the composer the link filled did not give the text back/.test(a.log())), a.log());
});

// DGO-3982, the drive's session 2026-12-24 04:29Z: from 02:45Z the pool's brief (136 characters) rested in the New
// page's box, and each next priming typed the same words with ANOTHER mark — a stranger's text, to the drive
test("a priming typed and left on the New page is typed again in its own words, its mark too (DGO-3982)", async (t) => {
  const a = await adapter(`${1200 * MB}\n${4096 * MB}`, { FAKE_NEW_LEFT_ONCE: "opened in advance",
                                                          BINA_CLAUDE_PRIME_BACK_MS: "300", BINA_CLAUDE_PRIME_SHOW_MS: "300" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1, 120000), a.log());
  const news = a.calls().filter((c) => c.verb === "new");
  assert.deepEqual(news.map((c) => !!c.refused), [true, false], "left once, then taken: " + a.log());
  assert.equal(wordsOf(news[1].input), wordsOf(news[0].input), "the same words, its mark too");
});

// …and after a restart of the driver (every deploy): its words are kept on disk beside the pool's state
// …and «not-sent» with no `left` keeps them too: the box may hold what the answer did not call left
test("a priming that ended «not-sent» with no `left` is typed again in its own words — on disk until Return is pressed (DGO-3982)", async (t) => {
  let state = null;
  const a = await adapter(`${1200 * MB}\n${4096 * MB}`, { FAKE_NEW_UNSENT_ONCE: "opened in advance",           // backed off 1.5 s: the file is read meanwhile
                                                          BINA_CLAUDE_PRIME_BACK_MS: "1500" }, (desk) => { state = path.join(desk, "..", "state"); });
  t.after(a.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.refused), 60000), a.log());
  assert.ok(await a.until(() => fs.existsSync(path.join(state, "prime-left.txt"))), "kept on disk: " + a.log());
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1, 120000), a.log());
  const news = a.calls().filter((c) => c.verb === "new");
  assert.deepEqual(news.map((c) => !!c.refused), [true, false], a.log());
  assert.equal(wordsOf(news[1].input), wordsOf(news[0].input), "the same words, its mark too");
  assert.equal(fs.existsSync(path.join(state, "prime-left.txt")), false, "Return pressed: nothing rests in the box");
});

test("a left priming's words outlive a restart: the first priming after it types them, and its Return clears them (DGO-3982)", async (t) => {
  const kept = `${BRIEF} (5eed0001)`;
  let state = null;
  const a = await adapter(`${1200 * MB}\n${4096 * MB}`, {}, (desk) => {
    state = path.join(desk, "..", "state");
    fs.writeFileSync(path.join(state, "prime-left.txt"), kept);
  });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1, 120000), a.log());
  const news = a.calls().filter((c) => c.verb === "new");
  assert.equal(wordsOf(news[0].input), wordsOf(kept), "the words it found on disk, its mark too");
  assert.equal(fs.existsSync(path.join(state, "prime-left.txt")), false, "pressed and shown: nothing rests in the box");
});

test("a start typed again after its text was left on the New page never takes a warm session: the same box, no copy left behind (DGO-3982)", async (t) => {
  // the second reader: the warm session takes nothing and goes back to the pool, the cold start leaves its text on the
  // New page — and the line's next try, given the warm session, would deliver there and leave that text resting unsent
  const a = await adapter(`${1200 * MB}\n${4096 * MB}`, { FAKE_SEND_UNSENT: "left once", FAKE_NEW_LEFT_ONCE: "left once",
                                                          BINA_CLAUDE_LEFT_AGAIN_MS: "300", BINA_CLAUDE_LINE_EVERY_MS: "100" });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1, 120000), a.log());
  const primed = a.calls().find((c) => c.verb === "new");
  const made = await a.call("/v1/sessions", { text: "left once" });
  assert.deepEqual([made.status, made.json.queued], [202, true], JSON.stringify(made.json) + a.log());
  assert.ok(await a.until(async () => String((await a.call(`/v1/sessions/${made.json.id}`)).json.id).startsWith("local_p"), 120000), a.log());
  assert.notEqual((await a.call(`/v1/sessions/${made.json.id}`)).json.id, primed.id, "a new conversation of its own, not the warm session");
  assert.deepEqual(a.calls().filter((c) => c.verb === "send").map((c) => [c.sid, !!c.unsent]), [[primed.id, true]],
    "the warm session was asked once, by the start's own call — never by the line's");
});

// THE OFFICE'S MODEL (DGO-3700): every start that names no model asks for it, so a session primed on another — the app's
// own default, primed before the group's model was read — would never be taken, and would hold the pool's place: spent,
// and the next one primed on the office's model, which such a start then takes.
test("on the office's model: one primed on another is spent, the next primed on it, and a start that names none takes that one", async (t) => {
  const g = { model: "off" };
  const srv = http.createServer((req, res) => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify({ azaria: { model: g.model } })); });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, {
    BINA_CLAUDE_OFFICE_MODEL_URL: `http://127.0.0.1:${srv.address().port}/api/settings`, BINA_CLAUDE_OFFICE_MODEL_EVERY_MS: "200",
    FAKE_APP_MODEL: "claude-fable-5-2" }, (desk) => {
    const cat = path.join(desk, ".claude", "cache", "model-catalog");
    fs.mkdirSync(cat, { recursive: true });
    fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [
      { id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }, { id: "claude-fable-5-2", name: "Fable 5.2", section: "main" }] } } }));
  });
  t.after(() => { a.stop(); srv.close(); });
  const news = () => a.calls().filter((c) => c.verb === "new");
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), "primed on the app's own: " + a.log());
  const first = news()[0];
  // TEST CHANGED (DGO-3976): it names the office's effort, xhigh with nothing set, and no model
  assert.deepEqual(setOf(first.input), { effort: "xhigh" }, "no office model yet: primed on the page's, on the office's effort");
  g.model = "opus";                                           // the group's model read: Opus
  // …by another reader first, as bina-ds's poll of the model list may (the reader): still no back-off — a change
  for (let i = 0; i < 5; i++) { await a.call("/v1/models"); await sleep(60); }
  assert.ok(await a.until(() => news().length === 2), "primed again: " + a.log());
  assert.doesNotMatch(a.log(), /next priming in/, "a change of the office's model is no app's doing");
  assert.match(a.log(), new RegExp(`${first.id} was primed on claude-fable-5-2, not on the office's claude-opus-5-5 — spent`));
  assert.deepEqual(setOf(news()[1].input), { model: "claude-opus-5-5", effort: "xhigh" }, "the next one on the office's model and effort");
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  const made = await a.call("/v1/sessions", { text: "hello from the owner" });
  assert.equal(made.status, 201, JSON.stringify(made.json) + a.log());
  assert.equal(made.json.id, news()[1].id, "the one primed on the office's model, never the spent one");
});

test("a priming the app recorded on another model than the office's it asked: spent once, and no priming a round after it", async (t) => {
  const srv = http.createServer((req, res) => { res.writeHead(200, { "content-type": "application/json" }); res.end(JSON.stringify({ azaria: { model: "opus" } })); });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, {
    BINA_CLAUDE_OFFICE_MODEL_URL: `http://127.0.0.1:${srv.address().port}/api/settings`, FAKE_RECORDED: "claude-fable-5-2" }, (desk) => {
    // the word an earlier run read: this is about the priming, not about a first read that ran out of time
    fs.writeFileSync(path.join(desk, "..", "state", "office-model.json"), JSON.stringify({ word: "opus", effort: null }));
    const cat = path.join(desk, ".claude", "cache", "model-catalog");
    fs.mkdirSync(cat, { recursive: true });
    fs.writeFileSync(path.join(cat, "x-ccd.json"), JSON.stringify({ catalog: { config: { models: [
      { id: "claude-opus-5-5", name: "Opus 5.5", section: "main" }, { id: "claude-fable-5-2", name: "Fable 5.2", section: "main" }] } } }));
  });
  t.after(() => { a.stop(); srv.close(); });
  const news = () => a.calls().filter((c) => c.verb === "new");
  assert.ok(await a.until(() => /was primed on claude-fable-5-2, not on the office's claude-opus-5-5 — spent, shown to nobody; the app recorded it so: next priming in 10 min/.test(a.log())), a.log());
  assert.deepEqual(setOf(news()[0].input), { model: "claude-opus-5-5", effort: "xhigh" }, "it asked for the office's model");
  await sleep(2000);                                         // rounds every 300 ms: none primes meanwhile
  assert.equal(news().length, 1, "never a cold session a round: " + a.log());
});

test("an app that never takes the model or the effort asked: each priming waits twice as long as the one before (DGO-3976)", async (t) => {
  const a = await adapter(`${1200 * 1048576}\n${4096 * 1048576}`, {
    BINA_CLAUDE_OFFICE_MODEL_URL: "off", FAKE_APP_MODEL: "claude-opus-5-5", FAKE_RECORDED_EFFORT: "medium", BINA_CLAUDE_PRIME_BACK_MS: "600" });
  t.after(() => a.stop());
  const waits = () => [...a.log().matchAll(/was primed on medium, not on the office's xhigh — spent, shown to nobody; the app recorded it so: next priming in ([\d.]+) min/g)].map((m) => Number(m[1]));
  assert.ok(await a.until(() => waits().length >= 3, 30000), a.log());
  assert.deepEqual(waits().slice(0, 3), [0.01, 0.02, 0.04]);
});

// ── the pool on an engine whose cgroups are version 1, and a pool at 0 that says why (DGO-3982) ──────────────────
// The HP, 2026-12-23: `docker info` says «Cgroup Version: 1», so /sys/fs/cgroup has no memory.current; the read gave
// nothing, «a container not read is no room», and the pool stood at 0 with no line — every new conversation a cold
// one, 82 s to its id. Its numbers as measured there: 1,348 of 5,120 MB charged, inactive_file 62, swap 705.
const HP_STAT = [`cache ${292 * MB}`, `rss ${987 * MB}`, `swap ${705 * MB}`, `inactive_file ${62 * MB}`, `active_file ${212 * MB}`,
                 `hierarchical_memory_limit ${5120 * MB}`, `total_cache ${292 * MB}`, `total_inactive_file ${62 * MB}`,
                 `total_swap ${705 * MB}`].join("\n") + "\n";

test("the container's memory is read on cgroups version 1 as on version 2 — the HP's read gave nothing, and its pool stood at 0", async () => {
  const { memRead, memOf, poolTarget } = await import("../server.mjs");
  const d = tmp(), v2 = path.join(d, "v2"), v1 = path.join(d, "v1"), none = path.join(d, "none");
  for (const x of [v2, path.join(v1, "memory"), none]) fs.mkdirSync(x, { recursive: true });
  const put = (dir, files) => { for (const [n, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, n), text); };
  const read = (root) => memOf(spawnSync("sh", ["-c", memRead(root)], { encoding: "utf8" }).stdout);
  assert.match(memRead(), /^cd '\/sys\/fs\/cgroup' && /, "the engine's own folder, unless a test names one");
  // version 2's files alone, the read as it was: nothing on a version 1 engine (the sessions' windows keep it)
  const old = (root) => memOf(spawnSync("sh", ["-c", memRead(root, { v1: false })], { encoding: "utf8" }).stdout);
  // version 2: the Dell's numbers, with 300 MB in swap
  put(v2, { "memory.current": `${3893 * MB}\n`, "memory.max": `${4096 * MB}\n`, "memory.swap.current": `${300 * MB}\n`,
            "memory.stat": DELL.split("\n").slice(2).join("\n") + "\n" });
  assert.deepEqual(read(v2), { current: 2770, max: 4096, charged: 3893, reclaimable: 1123, swap: 300 }, "as before");
  // version 1: the HP's
  put(path.join(v1, "memory"), { "memory.usage_in_bytes": `${1348 * MB}\n`, "memory.limit_in_bytes": `${5120 * MB}\n`, "memory.stat": HP_STAT });
  const hp = read(v1);
  assert.deepEqual(hp, { current: 1286, max: 5120, charged: 1348, reclaimable: 62, swap: 705 });
  assert.equal(poolTarget(hp, { most: 1 }), 1, "3,834 MB of room, swap under a quarter of its limit: one primed");
  assert.deepEqual([old(v1), old(v2)], [null, { current: 2770, max: 4096, charged: 3893, reclaimable: 1123, swap: 300 }]);
  // …with no swap accounting its stat has no `swap` line: none said, never a failed read
  put(path.join(v1, "memory"), { "memory.stat": HP_STAT.split("\n").filter((l) => !/^(total_)?swap /.test(l)).join("\n") });
  assert.deepEqual(read(v1), { current: 1286, max: 5120, charged: 1348, reclaimable: 62, swap: 0 });
  // a container with no limit of its own is not measured, on either version: «max», or version 1's top of the counter
  put(path.join(v1, "memory"), { "memory.limit_in_bytes": "9223372036854771712\n" });
  assert.equal(read(v1), null, "version 1's «no limit»: null, never 8 billion MB of room");
  put(v2, { "memory.max": "max\n" });
  assert.equal(read(v2), null, "version 2's «max»");
  assert.equal(read(none), null, "neither: nothing read");
  assert.deepEqual(memOf(`${1000 * MB}\n${8191 * 1024 * MB}`), { current: 1000, max: 8191 * 1024, charged: 1000, reclaimable: 0, swap: 0 },
                   "8 TiB is a limit");
});

test("the pool's size is never past the machine's own room — the same sum as the container's", async () => {
  const { machineTarget } = await import("../server.mjs");
  const at = (avail, most = 1) => machineTarget({ avail }, { most, floor: 500, per: 350 });
  assert.equal(at(1398), 1, "the HP, 2026-12-23 02:5xZ");
  assert.deepEqual([at(850), at(849), at(0)], [1, 0, 0], "under the floor and one session's: none");
  assert.deepEqual([at(7500, 2), at(1300, 3), at(1199, 3)], [2, 2, 1], "the Dell: its most; else what fits");
  assert.deepEqual([machineTarget({ tight: false }, { most: 2 }), machineTarget(null, { most: 2 })], [2, 2], "not read: the container's count stands");
  // short by the reaper's own measure (its swap full, as the HP's always is): the room in MemAvailable keeps ONE
  const tight = (avail, most) => machineTarget({ avail, tight: true, critical: true }, { most, floor: 500, per: 350 });
  assert.deepEqual([tight(1398, 1), tight(7500, 3), tight(849, 3)], [1, 1, 0], "one, never more — and none under the floor");
});

const noPriming = (a) => a.log().split("\n").filter((l) => l.includes("pool: no priming"));

test("a pool that primes none says why, once — a container not read, and one with no room", async (t) => {
  const unread = await adapter("");                                    // the read gave nothing, as the HP's did
  t.after(unread.stop);
  const full = await adapter(`${3800 * MB}\n${4096 * MB}`);
  t.after(full.stop);
  for (const a of [unread, full]) assert.ok(await a.until(() => noPriming(a).length), "said: " + a.log());
  await sleep(1800);                                                   // six rounds more
  for (const a of [unread, full]) assert.ok(!a.calls().some((c) => c.verb === "new"), "none primed");
  assert.deepEqual(noPriming(unread), ["[bina-claude] pool: no priming — the memory of the app's container (fake-desktop) was not read, " +
                                       "or it has no limit of its own; a new conversation is a cold one meanwhile"]);
  assert.deepEqual(noPriming(full), ["[bina-claude] pool: no priming — the app's container has 296 MB of room; a new conversation is a cold one meanwhile"]);
});

test("the machine under its floor primes none, said once — and one is primed when it has the room again", async (t) => {
  const mi = path.join(tmp(), "meminfo");
  machineIs(mi, 700);
  const a = await adapter(`${1286 * MB}\n${5120 * MB}`, { BINA_CLAUDE_MEMINFO: mi });   // the container has the room
  t.after(a.stop);
  assert.ok(await a.until(() => noPriming(a).length), "said: " + a.log());
  await sleep(1500);
  assert.ok(!a.calls().some((c) => c.verb === "new"), "none primed under the machine's floor");
  assert.deepEqual(noPriming(a), ["[bina-claude] pool: no priming — the machine has 700 MB available, under its floor's 500 and one session's 350; " +
                                  "a new conversation is a cold one meanwhile"]);
  machineIs(mi, 1398);                                                 // the HP's, 2026-12-23
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait)), "primed once it has the room: " + a.log());
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  assert.equal(noPriming(a).length, 1, "nothing more said");
});

// The door's own read, end to end (the reader: with the old read put back in the door every test above still passed —
// the fake answered MEM whatever it was asked). Here the fake RUNS what it is handed, on a folder laid out as the HP's.
// Each file is put whole (written aside, then renamed): a round that reads while a test rewrites one never finds it
// empty — «not read» would land between two reasons a test expects (the reader).
const cgroupV1 = (dir, usedMb, swapMb = 705) => {
  fs.mkdirSync(path.join(dir, "memory"), { recursive: true });
  const put = (name, text) => { const f = path.join(dir, "memory", name); fs.writeFileSync(f + ".new", text); fs.renameSync(f + ".new", f); };
  put("memory.usage_in_bytes", `${usedMb * MB}\n`);
  put("memory.limit_in_bytes", `${5120 * MB}\n`);
  put("memory.stat", `swap ${swapMb * MB}\ninactive_file ${62 * MB}\ntotal_swap ${swapMb * MB}\n`);
};

test("on an engine of version 1 the door reads the app's container and primes its one — and opens no window of a session's own there", async (t) => {
  const hp = tmp(), dell = tmp();
  cgroupV1(hp, 1348);
  for (const [n, text] of Object.entries({ "memory.current": `${1348 * MB}\n`, "memory.max": `${5120 * MB}\n`, "memory.stat": `inactive_file ${62 * MB}\n` })) fs.writeFileSync(path.join(dell, n), text);
  const a = await adapter("never asked", { FAKE_CGROUP: hp, BINA_CLAUDE_WINDOW_ROUND_MS: "300" });
  t.after(a.stop);
  const v2 = await adapter("never asked", { FAKE_CGROUP: dell, BINA_CLAUDE_WINDOW_ROUND_MS: "300", BINA_CLAUDE_POOL: "0" });
  t.after(v2.stop);
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "new" && c.nowait)), "one primed on version 1: " + a.log());
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  assert.deepEqual((await a.call("/v1/health")).json.pool.memory_mb, { current: 1286, max: 5120, charged: 1348, reclaimable: 62, swap: 705 });
  assert.equal(noPriming(a).length, 0, a.log());
  // the windows' round asks version 2's files alone, as it always did: a cap where they are, none on version 1
  const cap = async (x) => ((await x.call("/v1/health")).json.windows || {}).cap;
  assert.ok(await v2.until(async () => (await cap(v2)) === 4), "version 2: the windows' cap as before: " + v2.log());
  assert.ok(await a.until(() => a.calls().some((c) => c.verb === "mem" && !c.v1)), "the windows' round read, the old way");
  assert.ok(a.calls().some((c) => c.verb === "mem" && c.v1), "the pool's round read, version 1 too");
  await sleep(700);                                                    // two rounds more of the windows'
  assert.equal(await cap(a), 0, "no window of a session's own on version 1: not turned on by this");
  assert.ok(v2.calls().every((c) => c.verb !== "mem" || !c.v1), "…and with the pool off there, nothing asks the new way");
});

test("the reason is said anew when it changes, and after a priming came between — the container first, with its swap", async (t) => {
  const cg = tmp(), mi = path.join(tmp(), "meminfo");
  cgroupV1(cg, 4824);                                                  // 296 MB of room under its 5,120 (less 62 of cache)
  machineIs(mi, 700);                                                  // …and the machine under its floor too
  const a = await adapter("never asked", { FAKE_CGROUP: cg, BINA_CLAUDE_MEMINFO: mi });
  t.after(a.stop);
  const lines = () => noPriming(a).map((l) => l.replace("[bina-claude] pool: no priming — ", ""));
  const COLD = "; a new conversation is a cold one meanwhile";
  const BOX = "the app's container has 358 MB of room and 705 MB in swap" + COLD;
  const MACHINE = "the machine has 700 MB available, under its floor's 500 and one session's 350" + COLD;
  assert.ok(await a.until(() => lines().length === 1), a.log());
  assert.deepEqual(lines(), [BOX], "both short: the container is said, the nearer one");
  cgroupV1(cg, 1348);                                                  // the container has the room; the machine not yet
  assert.ok(await a.until(() => lines().length === 2), "another reason is said: " + a.log());
  assert.deepEqual(lines(), [BOX, MACHINE]);
  await sleep(1200);
  assert.ok(!a.calls().some((c) => c.verb === "new"), "none primed meanwhile");
  machineIs(mi, 1398);                                                 // the machine has the room: one is primed
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  assert.equal(lines().length, 2, "nothing more was said on the way to the priming: " + a.log());
  machineIs(mi, 700);                                                  // …short again, and the primed one is taken
  const made = await a.call("/v1/sessions", { text: "hello from the owner" });
  assert.equal(made.status, 201, JSON.stringify(made.json) + a.log());
  assert.ok(await a.until(() => lines().length === 3, 15000), "said again, after the priming: " + a.log());
  assert.deepEqual(lines(), [BOX, MACHINE, MACHINE]);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "and none primed under the floor");
});

test("with one primed of a pool of two, the reason is said without «a cold one meanwhile»", async (t) => {
  const mi = path.join(tmp(), "meminfo");
  machineIs(mi, 1199);                                                 // the machine fits one: 699 MB over its floor
  const a = await adapter(`${1286 * MB}\n${5120 * MB}`, { BINA_CLAUDE_POOL: "2", BINA_CLAUDE_MEMINFO: mi });
  t.after(a.stop);
  assert.ok(await a.until(async () => ((await a.call("/v1/health")).json.pool || {}).primed === 1), a.log());
  await sleep(1200);
  assert.deepEqual([a.calls().filter((c) => c.verb === "new").length, noPriming(a).length], [1, 0], "one fits, one primed, nothing to say");
  machineIs(mi, 700);                                                  // …and now not even one more
  assert.ok(await a.until(() => noPriming(a).length), a.log());
  assert.deepEqual(noPriming(a), ["[bina-claude] pool: no priming — the machine has 700 MB available, under its floor's 500 and one session's 350"]);
});
