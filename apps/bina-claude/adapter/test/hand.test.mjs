// The hand (DGO-3303): the keyboard's one turn, no longer the whole call. A drive says its keys are done ({"hand":
// "free"} once Return is pressed); the line then starts its next message while the first waits for its line in the
// transcript. A message behind the hand still gets its place in the line at once (msg 2243). The real server on a fake
// app home and a fake `docker`: its `send` logs when it started, says the hand is free after FAKE_HAND_MS, answers after
// FAKE_CONFIRM_MS more — or, for a text holding «late-unsent» (first time only) / «late-maybe», fails after its keys.
import { describe, test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { SLOW, officeEnv, paced, until, up } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "h".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms * SLOW));   // every time here is a quiet machine's, stretched as `paced` is
const SIDS = ["local_a1", "local_b2", "local_c3", "local_d4"];

const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const argv = process.argv.slice(2), root = process.env.FAKE_ROOT;
const log = (o) => fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ ...o, t: Date.now() }) + "\\n");
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write(${JSON.stringify(`${1000 * 1048576}\n${6144 * 1048576}`)} + "\\n"); process.exit(0); }
let input = "";
process.stdin.on("data", (d) => { input += d; });
const i = argv.indexOf("send"), n = argv.indexOf("new");
const HAND = Number(process.env.FAKE_HAND_MS || 300), CONFIRM = Number(process.env.FAKE_CONFIRM_MS || 800);
// TEST CHANGED (DGO-3976): a start always names the office's effort in its envelope — the words alone are logged
const done = () => {
  if (input.startsWith("\\u2063bina-envelope\\u2063")) input = input.slice(input.indexOf("\\n") + 1);
  if (n >= 0) {                                   // a new conversation: its keys, then the app makes the session
    log({ verb: "new", phase: "start", input });
    return setTimeout(() => {
      process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
      setTimeout(() => {
        const dir = path.join(process.env.FAKE_DESK, ".config/Claude/claude-code-sessions/x/y"), id = "local_new" + Date.now();
        fs.writeFileSync(path.join(dir, id + ".json"), JSON.stringify({ sessionId: id, title: input.slice(0, 20), createdAt: Date.now() }));
        log({ verb: "new", phase: "end", id });
        process.stdout.write(JSON.stringify({ ok: true, id }) + "\\n");
      }, CONFIRM);
    }, HAND);
  }
  const c = argv.indexOf("cancel");
  if (c >= 0) { log({ verb: "cancel", phase: "start", sid: argv[c + 1] }); return process.stdout.write(JSON.stringify({ ok: true, cancelled: true }) + "\\n"); }
  if (i < 0) return process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
  const sid = argv[i + 1];
  log({ verb: "send", phase: "start", sid, input });
  setTimeout(() => {
    if (!process.env.FAKE_NO_HAND) { process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n"); log({ verb: "send", phase: "hand", sid }); }
    setTimeout(() => {
      log({ verb: "send", phase: "end", sid, input });
      const once = path.join(root, "late-once");
      if (input.includes("late-unsent") && !fs.existsSync(once)) {
        fs.writeFileSync(once, "");
        return process.stdout.write(JSON.stringify({ ok: false, code: "not-sent", id: sid, error: "nothing was written for 60 s" }) + "\\n");
      }
      if (input.includes("late-maybe")) return process.stdout.write(JSON.stringify({ ok: false, code: "not-confirmed", id: sid, error: "Return pressed, not seen" }) + "\\n");
      process.stdout.write(JSON.stringify({ ok: true, id: sid }) + "\\n");
    }, CONFIRM);
  }, HAND);
};
if (i >= 0 || n >= 0) process.stdin.on("end", done); else done();
`;

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

async function adapter(extra = {}, again = null) {
  const root = again || fs.mkdtempSync(path.join(os.tmpdir(), "hand-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
  for (const d of [state, bin, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  for (const id of SIDS) {
    fs.writeFileSync(path.join(recs, id + ".json"), JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: id, createdAt: Date.now() - 3600000, completedTurns: 2 }));
    fs.writeFileSync(path.join(desk, ".claude", "sessions", id + ".json"), JSON.stringify({ hostSessionId: id, status: "idle", startedAt: Date.now() }));
  }
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, FAKE_DESK: desk, ...officeEnv(REPO),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_LINE_EVERY_MS: "100", ...paced({ BINA_CLAUDE_CANCEL_WAIT_MS: "10000", BINA_CLAUDE_STEER_WAIT_MS: "30000", ...extra }) } });   // the door's own bounds
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  await up(base);
  const post = async (sid, body) => {
    const t = Date.now();
    const r = await fetch(sid ? `${base}/v1/sessions/${sid}/messages` : `${base}/v1/sessions`, { method: "POST", body: JSON.stringify(body),
      headers: { authorization: `Bearer ${TOKEN}`, "content-type": "application/json", connection: "close" } });   // a kept one is closed by the door after 5 s
    return { status: r.status, json: await r.json().catch(() => null), ms: Date.now() - t };
  };
  const cancel = async (sid) => {
    const t = Date.now();
    const r = await fetch(`${base}/v1/sessions/${sid}/cancel`, { method: "POST", body: "{}",
      headers: { authorization: `Bearer ${TOKEN}`, "content-type": "application/json", connection: "close" } });
    return { status: r.status, json: await r.json().catch(() => null), ms: Date.now() - t };
  };
  const calls = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };
  // the first message has the hand (its keys begun), or its keys are done («hand»): what comes next comes after THAT
  const typing = async (phase = "start") => { assert.ok(await until(() => calls().some((x) => x.phase === phase)), `never ${phase}: ${err}`); await sleep(50); };
  const health = async () => (await (await fetch(`${base}/v1/health`, { headers: { authorization: `Bearer ${TOKEN}` } })).json());
  const queueFile = () => { try { return JSON.parse(fs.readFileSync(path.join(state, "turn-queue.json"), "utf8")); } catch { return {}; } };
  return { post, cancel, calls, typing, health, until, queueFile, root, log: () => err, stop: () => child.kill("SIGKILL") };
}

// side by side: each has a door, a port and a folder of its own, and nearly all of its time is waiting
describe("the hand", { concurrency: 4 }, () => {
test("4 messages to 4 idle sessions at once: 3 get their place in the line at once, and each goes when the last one's keys are done", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "300", FAKE_CONFIRM_MS: "3000" });
  t.after(a.stop);
  const t0 = Date.now();
  const res = await Promise.all(SIDS.map((s, k) => a.post(s, { text: `m${k + 1}` })));
  assert.deepEqual(res.map((r) => r.status), [202, 202, 202, 202]);
  assert.equal(res.filter((r) => r.json.queued).length, 3, "three in the line at once — never «locked» (msg 2243)");
  assert.ok(await a.until(() => a.calls().filter((x) => x.phase === "end").length === 4), a.log());
  const all = Date.now() - t0;
  const c = a.calls().filter((x) => x.verb === "send");
  const at = (sid, phase) => (c.find((x) => x.sid === sid && x.phase === phase) || {}).t;
  const order = [...SIDS].sort((x, y) => at(x, "start") - at(y, "start"));
  for (let k = 1; k < order.length; k++) {
    assert.ok(at(order[k], "start") >= at(order[k - 1], "hand"), `${order[k]} began after ${order[k - 1]}'s keys were done`);
    assert.ok(at(order[k], "start") < at(order[k - 1], "end"), `${order[k]} began while ${order[k - 1]} still confirmed: ` + a.log());
  }
  assert.ok(all < 4 * (300 + 3000) * SLOW, `side by side: ${all} ms for 4, one after another would be ${4 * 3300 * SLOW}`);
  assert.equal(c.filter((x) => x.phase === "start").length, 4, "each sent once");
});

test("a retry of a message still confirming is refused «locked» — never a second copy", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "2000" });
  t.after(a.stop);
  const first = a.post("local_a1", { text: "once" });
  await a.typing("hand");                              // its keys done, its line not yet seen
  assert.equal((await a.health()).hand.in_flight, 1);
  const retry = await a.post("local_a1", { text: "once" });
  assert.equal(retry.status, 409, JSON.stringify(retry.json));
  assert.equal(retry.json.code, "locked");
  assert.equal((await first).status, 202);
  assert.equal(a.calls().filter((x) => x.phase === "start" && x.input === "once").length, 1);
});

test("a retried new conversation while the app makes the first is refused «locked» — one conversation", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "2000" });
  t.after(a.stop);
  const first = a.post(null, { text: "a new one" });
  await a.typing();
  await sleep(400);
  const retry = await a.post(null, { text: "a new one" });
  assert.equal(retry.status, 409, JSON.stringify(retry.json));
  assert.equal((await first).status, 201);
  assert.equal(a.calls().filter((x) => x.verb === "new" && x.phase === "start").length, 1);
});

test("another message to a session whose first is still confirming waits in the line, then goes after it", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "1200" });
  t.after(a.stop);
  const first = a.post("local_a1", { text: "first" });
  await a.typing("hand");
  const second = await a.post("local_a1", { text: "second" });
  assert.equal(second.json.queued, true, JSON.stringify(second.json));
  await first;
  // the line holds it while the first counts as the session's turn (20 s after a delivery the app has not yet shown)
  assert.ok(await a.until(() => a.calls().some((x) => x.input === "second" && x.phase === "start"), 25000), a.log());
  const c = a.calls();
  const end1 = c.find((x) => x.input === "first" && x.phase === "end"), start2 = c.find((x) => x.input === "second" && x.phase === "start");
  assert.ok(start2.t >= end1.t, "after the first was answered");
});

test("a driver that never says its hand is free gives it back at its end, as before", async (t) => {
  const a = await adapter({ FAKE_NO_HAND: "1", FAKE_HAND_MS: "300", FAKE_CONFIRM_MS: "300" });
  t.after(a.stop);
  await Promise.all(SIDS.slice(0, 2).map((s, k) => a.post(s, { text: `n${k}` })));
  assert.ok(await a.until(() => a.calls().filter((x) => x.phase === "end").length === 2), a.log());
  const c = a.calls();
  const end1 = c.find((x) => x.phase === "end").t, start2 = c.filter((x) => x.phase === "start")[1].t;
  assert.ok(start2 >= end1, "the second waited for the whole first call");
});

test("the cap counts a message being typed or confirmed: with two, the third waits", async (t) => {
  const a = await adapter({ BINA_CLAUDE_MAX_TURNS: "2", FAKE_HAND_MS: "300", FAKE_CONFIRM_MS: "3000" });
  t.after(a.stop);
  await Promise.all(SIDS.slice(0, 3).map((s, k) => a.post(s, { text: `c${k + 1}` })));
  assert.ok(await a.until(() => a.calls().filter((x) => x.phase === "start").length >= 2), a.log());
  // two typed, confirming or just delivered: the third may not start yet. Not stretched: the door counts a delivered one
  // as its session's turn for 20 s of its own
  await sleep(2500 / SLOW);
  assert.equal(a.calls().filter((x) => x.phase === "start").length, 2, a.log());
});

test("a sender that may not be queued gets «locked» behind its session's message in flight", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "2000" });
  t.after(a.stop);
  const first = a.post("local_a1", { text: "first" });
  await a.typing("hand");
  const r = await a.post("local_a1", { text: "relay", queue: false });
  assert.deepEqual([r.status, r.json.code], [409, "locked"]);
  await first;
  assert.equal(a.calls().filter((x) => x.input === "relay").length, 0);
});

test("a steer waits for the hand among the waiters and goes in its turn", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "800", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const s = await a.post("local_b2", { text: "steer it", steer: true });
  assert.deepEqual([s.status, s.json.steered], [202, true], JSON.stringify(s.json));
  await A;
  assert.deepEqual(a.calls().filter((x) => x.phase === "start").map((x) => x.sid), ["local_a1", "local_b2"]);
});

test("a stop while a message is being typed waits for the hand and goes in — never «locked» at once", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const s = await a.cancel("local_b2");
  assert.deepEqual([s.status, s.json && s.json.cancelled], [200, true], JSON.stringify(s.json));
  assert.ok(s.ms >= 800 * SLOW, `it waited for the hand (${s.ms} ms)`);
  await A;
  const c = a.calls();
  const hand = c.find((x) => x.sid === "local_a1" && x.phase === "hand"), stop = c.find((x) => x.verb === "cancel");
  assert.ok(stop && stop.t >= hand.t, "pressed once A's keys were done, never between them");
});

test("a stop goes before a steer to another session that waited first", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "2000", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const S = a.post("local_b2", { text: "steer it", steer: true });
  await sleep(300);
  const s = await a.cancel("local_c3");
  assert.equal(s.status, 200, JSON.stringify(s.json));
  await Promise.all([A, S]);
  assert.ok(await a.until(() => a.calls().filter((x) => x.phase === "start").length === 3), a.log());
  assert.deepEqual(a.calls().filter((x) => x.phase === "start").map((x) => [x.verb, x.sid]),
                   [["send", "local_a1"], ["cancel", "local_c3"], ["send", "local_b2"]]);
});

test("a stop never jumps its own session's steer that waited first: the steer goes, then the stop ends its turn", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "2000", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const S = a.post("local_b2", { text: "steer it", steer: true });
  await sleep(300);
  const s = a.cancel("local_b2");
  await Promise.all([A, S]);
  assert.equal((await s).status, 200, JSON.stringify((await s).json));
  assert.deepEqual(a.calls().filter((x) => x.phase === "start").map((x) => [x.verb, x.sid]),
                   [["send", "local_a1"], ["send", "local_b2"], ["cancel", "local_b2"]],
                   "the session ends stopped — the owner's last act");
});

test("two stops to one session while the hand is busy press Esc once, and both are answered", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const one = a.cancel("local_b2");
  await sleep(100);
  const two = a.cancel("local_b2");
  const [r1, r2] = await Promise.all([one, two]);
  assert.deepEqual([r1.status, r1.json.cancelled, r2.status, r2.json.cancelled], [200, true, 200, true]);
  await A;
  await sleep(300);
  assert.equal(a.calls().filter((x) => x.verb === "cancel").length, 1, "one Esc");
  const three = await a.cancel("local_b2");             // the first one over: a stop of its own (its entry gone)
  assert.equal(three.status, 200, JSON.stringify(three.json));
  assert.equal(a.calls().filter((x) => x.verb === "cancel").length, 2);
});

test("a stop free of its own session's message goes before a stop held by one", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "2000", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const S = a.post("local_b2", { text: "steer it", steer: true });
  await sleep(300);
  const x = a.cancel("local_b2");                        // held by its own steer
  await sleep(150);
  const y = a.cancel("local_c3");                        // free: goes first
  await Promise.all([A, S, x, y]);
  assert.deepEqual(a.calls().filter((c) => c.phase === "start").map((c) => [c.verb, c.sid]),
                   [["send", "local_a1"], ["cancel", "local_c3"], ["send", "local_b2"], ["cancel", "local_b2"]]);
});

test("a stop is never queued behind a long drive: past its bound it says so, and presses nothing", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "2500", FAKE_CONFIRM_MS: "200", BINA_CLAUDE_CANCEL_WAIT_MS: "400" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const s = await a.cancel("local_b2");
  assert.deepEqual([s.status, s.json && s.json.code], [409, "locked"], JSON.stringify(s.json));
  assert.match(JSON.stringify(s.json), /nothing was stopped/);
  assert.ok(s.ms < 2000 * SLOW, `bounded (${s.ms} ms)`);
  await A;
  await sleep(300);
  assert.equal(a.calls().filter((x) => x.verb === "cancel").length, 0, "its waiter gone: never pressed later");
});

test("a message too long to type into the app is refused 413 up front — never typed into the session's composer, a steer neither", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const long = "z".repeat(8001), ENV = "⁣bina-envelope⁣";
  // a text that itself begins with the envelope's mark is counted whole, never its first line dropped (the reader)
  for (const body of [{ text: long }, { text: long, steer: true }, { text: long, queue: false }, { text: ENV + long.slice(ENV.length) }]) {
    const r = await a.post("local_a1", body);
    assert.deepEqual([r.status, r.json.code], [413, "too-large"], JSON.stringify(r.json));
    assert.equal(r.json.error, "too long to type into the app (8001 characters, 1 line; at most 8000 characters and 100 " +
                 "lines) — nothing was taken or typed; send it as a file the session reads");
  }
  // lines too: the read's reach (measured: 103 lines whole, 136 never)
  const many = await a.post("local_a1", { text: Array.from({ length: 101 }, (_, k) => `שורה ${k}`).join("\n") });
  assert.deepEqual([many.status, many.json.code], [413, "too-large"], JSON.stringify(many.json));
  assert.match(many.json.error, /\(\d+ characters, 101 lines; at most 8000 characters and 100 lines\)/);
  const ok = await a.post("local_a1", { text: "z".repeat(8000) });
  assert.equal(ok.status, 202, JSON.stringify(ok.json));
  assert.ok(await a.until(() => a.calls().some((x) => x.phase === "end")), a.log());
  const hundred = await a.post("local_b2", { text: Array.from({ length: 100 }, (_, k) => `שורה ${k}`).join("\n") });
  assert.equal(hundred.status, 202, JSON.stringify(hundred.json));
  assert.ok(await a.until(() => a.calls().filter((x) => x.phase === "end").length === 2), a.log());
  assert.deepEqual(a.calls().filter((x) => x.phase === "start").map((x) => x.input.split("\n").length), [1, 100],
                   "only the ones at the limits typed");
});

test("each steer is said in the log with its times: received, the hand taken, its keys done (Send), its answer", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "800", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const s = await a.post("local_b2", { text: "steer it", steer: true });
  assert.equal(s.status, 202, JSON.stringify(s.json));
  await A;
  const re = /steer local_b2: received (\d\d:\d\d:\d\d)Z · hand taken \+(\d+\.\d) s · keys done, Send pressed \+(\d+\.\d) s · answered \+(\d+\.\d) s/;
  assert.ok(await a.until(() => re.test(a.log())), a.log());
  const m = re.exec(a.log());
  const [took, keys, done] = [Number(m[2]), Number(m[3]), Number(m[4])];
  assert.ok(took >= 0.4, `it waited for A's keys (${took} s)`);
  assert.ok(took <= keys && keys <= done, `in order: ${took} ≤ ${keys} ≤ ${done}`);
});

test("a steer that never got the hand says so in the log, and how long it waited", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "2500", FAKE_CONFIRM_MS: "200", BINA_CLAUDE_STEER_WAIT_MS: "300" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const s = await a.post("local_b2", { text: "steer it", steer: true });
  assert.deepEqual([s.status, s.json.code], [409, "locked"], JSON.stringify(s.json));
  const re = /steer local_b2: received \d\d:\d\d:\d\dZ · hand taken — · keys done, Send pressed — · refused \(locked\) \+(\d+\.\d) s/;
  assert.ok(await a.until(() => re.test(a.log())), a.log());
  assert.ok(Number(re.exec(a.log())[1]) < 1 * SLOW, "its own bound, not the hand's: " + a.log());
  await A;
});

test("a steer whose end is not known is never said «refused»: it may have gone in", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "200" });
  t.after(a.stop);
  const s = await a.post("local_b2", { text: "late-maybe steer", steer: true });   // the fake: «not-confirmed» after its keys
  assert.notEqual(s.status, 202, JSON.stringify(s.json));
  const re = /steer local_b2: received \d\d:\d\d:\d\dZ · hand taken \+\d+\.\d s · keys done, Send pressed \+\d+\.\d s · not confirmed — may have gone in \(not-confirmed\)/;
  assert.ok(await a.until(() => re.test(a.log())), a.log());
  assert.doesNotMatch(a.log(), /steer local_b2: .*refused/);
});

test("a line's message that pressed nothing after all, its keys done, is recorded «not sent» under its qid — never resent blind", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "400" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const q = await a.post("local_b2", { text: "late-unsent" });
  assert.equal(q.json.queued, true);
  await A;
  assert.ok(await a.until(() => /a queued message to local_b2 ended «not-sent»/.test(a.log()), 10000), a.log());
  const failed = (a.queueFile().failed || []).find((f) => f.qid === q.json.qid);
  assert.ok(failed && failed.code === "not-sent" && !failed.maybe, "its sender finds it by its qid, not sent: " + JSON.stringify(a.queueFile()));
  await sleep(1500);
  assert.equal(a.calls().filter((x) => x.input === "late-unsent" && x.phase === "start").length, 1);
});

test("a door restarted while a line's message is being confirmed says «may have been delivered» for it", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "5000" });
  t.after(a.stop);                                     // stopped below too; never left running if an assertion fails
  const A = a.post("local_a1", { text: "A" }).catch(() => null);   // its door is stopped under it, on purpose
  await a.typing();
  const q = await a.post("local_b2", { text: "cut" });
  assert.equal(q.json.queued, true);
  // its keys done AND read by the door, which keeps it on disk from then on
  const kept = () => { try { return fs.readFileSync(path.join(a.root, "state", "confirming.json"), "utf8").includes(q.json.qid); } catch { return false; } };
  assert.ok(await a.until(kept), a.log());
  a.stop();                                           // the door stops while «cut» waits for its line
  const b = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "200" }, a.root);
  t.after(b.stop);
  assert.ok(await b.until(() => /being confirmed when the door stopped — may have been delivered/.test(b.log()), 8000), b.log());
  const failed = (b.queueFile().failed || []).find((f) => f.qid === q.json.qid);
  assert.ok(failed && failed.maybe, JSON.stringify(b.queueFile()));
});

test("a line's message that may have gone in, its keys done, is kept beside the line and never sent again", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "400" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const q = await a.post("local_b2", { text: "late-maybe" });
  assert.equal(q.json.queued, true);
  await A;
  assert.ok(await a.until(() => /a queued message to local_b2 ended «not-confirmed»/.test(a.log()), 10000), a.log());
  await sleep(1500);
  assert.equal(a.calls().filter((x) => x.input === "late-maybe" && x.phase === "start").length, 1);
});



// DGO-3982: a message sent straight in (the hand free, its session idle) that the drive refuses says one line in the
// log — its session, its code, after how long, the drive's words — and never the message's own text. The answer its
// sender gets is the refusal's own, as before.
const directLines = (log) => log.split("\n").filter((l) => l.startsWith("[bina-claude] a direct message to "));
const secondsOf = (line) => Number((/ after (\d+\.\d) s: /.exec(line) || [])[1]);

test("a message sent straight in and refused says one line: its session, its code, its seconds and the drive's words — never its text", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "100", FAKE_CONFIRM_MS: "300" });
  t.after(a.stop);
  const r = await a.post("local_a1", { text: "late-unsent" });
  assert.deepEqual([r.status, r.json.code, r.json.error], [502, "not-sent", "nothing was written for 60 s"], JSON.stringify(r.json));
  assert.ok(await a.until(() => directLines(a.log()).length > 0, 3000), a.log());
  const lines = directLines(a.log());
  assert.equal(lines.length, 1, a.log());
  assert.match(lines[0], /^\[bina-claude\] a direct message to local_a1 ended «not-sent» after \d+\.\d s: nothing was written for 60 s$/);
  assert.ok(secondsOf(lines[0]) >= 0.3 && secondsOf(lines[0]) < 60, "the time the send itself took: " + lines[0]);
  assert.ok(!a.log().includes("late-unsent"), "the message's own text is in no line");
});

test("one that may have gone in is said by its own code, once, and answered as before", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "100", FAKE_CONFIRM_MS: "300" });
  t.after(a.stop);
  const r = await a.post("local_a1", { text: "late-maybe" });
  assert.deepEqual([r.status, r.json.code, r.json.error], [502, "not-confirmed", "Return pressed, not seen"], JSON.stringify(r.json));
  assert.ok(await a.until(() => directLines(a.log()).length > 0, 3000), a.log());
  assert.equal(directLines(a.log()).length, 1, a.log());
  assert.match(directLines(a.log())[0], /^\[bina-claude\] a direct message to local_a1 ended «not-confirmed» after \d+\.\d s: Return pressed, not seen$/);
});

test("a message that went in says no such line", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "100", FAKE_CONFIRM_MS: "300" });
  t.after(a.stop);
  const r = await a.post("local_a1", { text: "fine" });
  assert.equal(r.status, 202, JSON.stringify(r.json));
  assert.ok(await a.until(() => a.calls().some((x) => x.phase === "end")), a.log());
  await sleep(200);
  assert.deepEqual(directLines(a.log()), []);
});

test("a message from the line that fails is said by the line alone — never as a direct one too", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "1500", FAKE_CONFIRM_MS: "400" });
  t.after(a.stop);
  const A = a.post("local_a1", { text: "A" });
  await a.typing();
  const q = await a.post("local_b2", { text: "late-maybe" });
  assert.equal(q.json.queued, true, JSON.stringify(q.json));
  await A;
  assert.ok(await a.until(() => /a queued message to local_b2 ended «not-confirmed»/.test(a.log()), 10000), a.log());
  await sleep(300);
  assert.deepEqual(directLines(a.log()), [], a.log());
});

test("every stop is written down: pressed, who by, whose session — one that never got the hand says it pressed nothing (DGO-3796)", async (t) => {
  const a = await adapter({ FAKE_HAND_MS: "200", FAKE_CONFIRM_MS: "300" });
  t.after(a.stop);
  const lines = () => { try { return fs.readFileSync(path.join(a.root, "state", "cancels.jsonl"), "utf8").trim().split("\n").map((l) => JSON.parse(l)); } catch { return []; } };
  await a.cancel("local_b2");
  assert.equal(lines().length, 1, a.log());
  const [l] = lines();
  assert.deepEqual([l.session, l.by, l.cancelled], ["local_b2", "door", true]);
  assert.ok(Date.parse(l.began) <= Date.parse(l.at), JSON.stringify(l));
  // behind a busy hand: `began` is when it got the hand, not when it was asked
  const sent = a.post("local_a1", { text: "work" });
  assert.ok(await a.until(() => a.calls().some((x) => x.sid === "local_a1" && x.phase === "start")));
  await a.cancel("local_c3");
  await sent;
  const hand = a.calls().find((x) => x.sid === "local_a1" && x.phase === "hand");
  assert.ok(Date.parse(lines()[1].began) >= hand.t - 50, JSON.stringify([lines()[1], hand]));
});
});
