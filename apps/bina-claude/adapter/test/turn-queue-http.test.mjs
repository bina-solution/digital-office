// The turn cap at the adapter's own door (server.mjs + turn-queue.mjs, DGO-2126), with the real server, a fake app
// home and a fake `docker` that answers as the driver answers and logs every call. At the cap a message is QUEUED —
// 202, its place, its id (`qid`), a note — and nothing is driven until a slot frees. The line drains through the
// server: a promise becomes its session and a later message to it goes to that session, across an adapter restart
// too; messages to one session go in order; a retry while a drive runs is refused («locked»), never queued; a queued
// message the driver may have delivered is reported by its id in the session's summary and never sent again; one that
// pressed nothing stays and goes once it can; a live file whose process is gone holds no slot. Under the cap, and
// with no cap, a message goes to the driver at once.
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
const REPO = path.resolve(HERE, "..", "..", "..", "..");      // the adapter reads the driver's source from the checkout
const TOKEN = "t".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(cond, ms = 9000) {
  const t = Date.now();
  while (Date.now() - t < ms) { if (await cond()) return true; await sleep(50); }
  return !!(await cond());
}

// `docker exec … python3 -I -c <driver> <verb> [<id>]`, answered as the driver answers: `new` makes a session (its
// record, and its live file «busy»: its first turn runs); `send` puts a turn into a session that is not in one, and is
// refused «busy» otherwise; `live` names the dead files fake.json lists. fake.json: { refuse, refuseText, slow, dead }
// (`refuseText`: {text: code} — one message's own refusal).
const FAKE_DOCKER = `#!/usr/bin/env node
const fs = require("fs"), path = require("path");
const root = process.env.FAKE_ROOT, desk = process.env.BINA_CLAUDE_DESKTOP_HOME;
const args = process.argv.slice(2), c = args.indexOf("-c");
// the driver goes in as «-c <loader> <part…>» since driverArgs (DGO-3344, 17020fd90); the loader names its parts' count
const nparts = Number((/range\\((\\d+)\\)/.exec(args[c + 1] || "") || [])[1] || 0);
const verb = args[c + 2 + nparts], sid = args[c + 3 + nparts] || null;
const conf = (() => { try { return JSON.parse(fs.readFileSync(path.join(root, "fake.json"), "utf8")); } catch { return {}; } })();
// TEST CHANGED (DGO-3976): a start always names the office's effort in its envelope — the words alone are logged
const raw = verb === "new" || verb === "send" ? fs.readFileSync(0, "utf8").trim() : "";
const text = raw.startsWith("\\u2063bina-envelope\\u2063") ? raw.slice(raw.indexOf("\\n") + 1) : raw;
const say = (j) => {
  fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ verb, sid, text, ok: !!j.ok, code: j.code || null }) + "\\n");
  process.stdout.write(JSON.stringify(j) + "\\n");
  process.exit(j.ok ? 0 : 1);
};
const liveFile = (id) => path.join(desk, ".claude", "sessions", id + ".json");
const busy = (id) => fs.writeFileSync(liveFile(id), JSON.stringify({ hostSessionId: id, status: "busy", startedAt: Date.now() }));
// TEST HARNESS ADDED (DGO-3982): the tree's pulse, asked by its own small program (server.mjs PULSE_PY) while memory is
// critical — answered from fake.json's «pulse» (none: no answer, as an office with no tree), logged as the verb «pulse»
if (c >= 0 && /ask\\('pulse'\\)/.test(args[c + 1] || "")) {
  fs.appendFileSync(path.join(root, "calls.jsonl"), JSON.stringify({ verb: "pulse", sid: null, text: "", ok: !!(conf.pulse && conf.pulse.ok), code: null }) + "\\n");
  process.stdout.write(JSON.stringify({ pulse: conf.pulse || null }) + "\\n");
  process.exit(0);
}
setTimeout(() => {
  if (verb === "live") return say({ ok: true, dead: conf.dead || [] });
  if (conf.refuse) return say({ ok: false, code: conf.refuse, error: conf.error || "the fake driver refuses: " + conf.refuse, ...(conf.left ? { left: true } : {}) });
  if (verb === "cancel") {                        // Esc: a busy turn stops, its session stays
    let st = null;
    try { st = JSON.parse(fs.readFileSync(liveFile(sid), "utf8")).status; } catch { /* no process */ }
    if (st === "busy") fs.writeFileSync(liveFile(sid), JSON.stringify({ hostSessionId: sid, status: "idle", startedAt: Date.now() }));
    return say({ ok: true, id: sid, cancelled: st === "busy" });
  }
  const own = (conf.refuseText || {})[text];
  if (own) return say({ ok: false, code: own, error: "nothing was sent: the composer is not empty (the fake refuses " + text + ")" });
  if (verb === "new" && conf.lateNew) {           // typed and sent, its session not seen in time: made, and «not-confirmed»
    const dir = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
    const id = "local_fake" + (fs.readdirSync(dir).filter((f) => f.startsWith("local_fake")).length + 1);
    const words = text.startsWith("\u2063bina-envelope\u2063") ? text.slice(text.indexOf("\\n") + 1) : text;
    // "editor": the transcript holds the words as the app's editor gave a pasted text back (msg 7307)
    const shown = conf.lateNew === "editor" ? words.replace(/@/g, "\uFF20").replace(/\u2026/g, "...").replace(/[\u200E\u200F]/g, "") : words;
    fs.mkdirSync(path.join(desk, ".claude/projects/p"), { recursive: true });
    if (conf.lateNew !== "silent") fs.writeFileSync(path.join(desk, ".claude/projects/p", "cli-" + id + ".jsonl"), JSON.stringify({ type: "user", message: { role: "user", content: [   // as the app writes it (03:20Z)
      { type: "text", text: "<system-reminder>\\nthe app's own context\\n</system-reminder>" },
      { type: "text", text: "\\n\\n<pasted_content id=\\"1a2b\\">\\n" + shown + "\\n</pasted_content id=\\"1a2b\\">" }] } }) + "\\n");
    fs.writeFileSync(path.join(dir, id + ".json"), JSON.stringify({ sessionId: id, cliSessionId: "cli-" + id, title: words.slice(0, 30), createdAt: Date.now() }));
    return say({ ok: false, code: "not-confirmed", error: "typed, its session not seen yet" });
  }
  if (verb === "new") {
    const dir = path.join(desk, ".config/Claude/claude-code-sessions/x/y");
    const id = "local_fake" + (fs.readdirSync(dir).filter((f) => f.startsWith("local_fake")).length + 1);
    fs.writeFileSync(path.join(dir, id + ".json"), JSON.stringify({ sessionId: id, title: text.slice(0, 30), createdAt: Date.now() }));
    busy(id);
    return say({ ok: true, id });
  }
  if (verb === "send") {
    let st = null;
    try { st = JSON.parse(fs.readFileSync(liveFile(sid), "utf8")).status; } catch { /* no process: idle */ }
    if (st === "busy") return say({ ok: false, code: "busy", error: "the session is in a turn" });
    busy(sid);
    return say({ ok: true });
  }
  say({ ok: false, code: "not-sent", error: "the fake knows no " + verb });
}, conf.slow || 0);
`;

// the driver's own words for a draft of the owner's in the box (drive fill()): his work, given up after two tries
const DRAFT = "nothing was sent: the composer is not empty (a draft of the owner's, or the click did not land in it)";

// one live file per session (named by it): the newest status is the one the adapter reads
const setLive = (desk, id, status, extra = {}) =>
  fs.writeFileSync(path.join(desk, ".claude", "sessions", `${id}.json`), JSON.stringify({ hostSessionId: id, status, startedAt: Date.now(), ...extra }));

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

// An adapter on a fresh office (or, with `root`, the same office again: a restart)
async function adapter({ cap, busy = 0, idle = [], root = null, env = {} }) {
  const fresh = !root;
  root = root || fs.mkdtempSync(path.join(os.tmpdir(), "turn-cap-"));
  const state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  if (fresh) {
    for (const d of [state, bin, path.join(desk, ".claude", "sessions"), path.join(desk, ".config/Claude/claude-code-sessions/x/y")]) {
      fs.mkdirSync(d, { recursive: true });
    }
    fs.writeFileSync(path.join(state, "api-token"), TOKEN);
    fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
    fs.writeFileSync(path.join(root, "meminfo"), "MemTotal: 16000000 kB\nMemAvailable: 8000000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n");
    for (let i = 0; i < busy; i++) setLive(desk, `local_busy${i}`, "busy");
    for (const id of idle) {                          // a session of the app with no process: idle
      fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", `${id}.json`), JSON.stringify({ sessionId: id, title: id, createdAt: Date.now() }));
    }
  }
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, FAKE_ROOT: root, ...officeEnv(REPO),
    BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk,
    BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_MAX_TURNS: String(cap), BINA_CLAUDE_SIGNIN_WATCH: "off",
    BINA_CLAUDE_HOME_FOLDER: "off", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_LINE_EVERY_MS: "100", BINA_CLAUDE_ADOPT_EVERY_MS: "200",
    BINA_CLAUDE_MIN_MB: "0",                          // the memory floor is the tests' own to set: never this machine's
    BINA_CLAUDE_MEMINFO: path.join(root, "meminfo"),  // …and so is its memory: a machine with a full swap held every start's age
    BINA_CLAUDE_LEFT_AGAIN_MS: "300",                 // a text typed and never sent goes again 10 s later: short here
    ...env } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  // up to two minutes for the adapter to listen, for as long as it runs (DGO-3982: 100 tries were 5–10 s, and on the HP
  // at load 50 an adapter was still loading then — «ECONNREFUSED; the adapter is up», its test failed at its first call)
  for (const t0 = Date.now(); Date.now() - t0 < 120000 && child.exitCode === null && child.signalCode === null;) {
    try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); }
  }
  const call = async (method, p, body) => {
    let r;
    try {
      r = await fetch(base + p, { method, headers: { authorization: `Bearer ${TOKEN}`, "content-type": "application/json" },
                                  body: body ? JSON.stringify(body) : undefined });
    } catch (e) {
      // a request that got no answer says why (DGO-3982: «fetch failed» alone cannot tell an adapter that ended from
      // one that was slow): the cause, whether the adapter is still up, and its last words
      const c = e.cause || {}, ended = child.exitCode !== null || child.signalCode !== null;
      throw new Error(`${method} ${p}: ${e.message} (${c.code || c.message || "no cause given"}); the adapter ` +
        `${ended ? `ENDED (exit ${child.exitCode}, signal ${child.signalCode})` : "is up"} — its last words:\n${err.slice(-2000)}`, { cause: e });
    }
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const calls = () => { try { return fs.readFileSync(path.join(root, "calls.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };
  const line = () => { try { return JSON.parse(fs.readFileSync(path.join(state, "turn-queue.json"), "utf8")).items; } catch { return []; } };
  return {
    call, root, state, desk, calls, line, log: () => err, stop: () => child.kill("SIGKILL"),
    sent: () => calls().filter((c) => c.ok && (c.verb === "new" || c.verb === "send")),   // what reached the app
    fake: (conf) => fs.writeFileSync(path.join(root, "fake.json"), JSON.stringify(conf)),
    turnEnds: (id) => setLive(desk, id, "idle"),
  };
}

test("at the cap: a new session's message waits in the line; the sender is told; nothing is driven", async (t) => {
  const a = await adapter({ cap: 2, busy: 2 });
  t.after(a.stop);
  const r = await a.call("POST", "/v1/sessions", { text: "סקירה" });
  assert.equal(r.status, 202, a.log());
  assert.deepEqual([r.json.queued, r.json.queue], [true, 1]);
  assert.match(r.json.id, /^pending-/);
  assert.match(r.json.qid, /^[0-9a-f-]{36}$/);
  assert.match(r.json.note, /#1 in line/);
  const again = await a.call("POST", `/v1/sessions/${r.json.id}/messages`, { text: "סקירה" });
  assert.deepEqual([again.status, again.json.queue, again.json.qid], [202, 1, r.json.qid], "a retry keeps its place and id");
  const read = await a.call("GET", `/v1/sessions/${r.json.id}`);
  assert.deepEqual([read.status, read.json.starting, read.json.queued, read.json.failed], [200, true, true, undefined],
    "a promise in the line is starting, never «never sent»");
  assert.equal(a.line().length, 1, "the line is on disk");
  await sleep(600);                                 // six looks of the line
  assert.deepEqual(a.sent(), [], "nothing was driven");
  const h = await a.call("GET", "/v1/health");
  assert.deepEqual([h.json.max_turns, h.json.queued], [2, 1]);
});

test("the line drains through the server: a promise becomes its session, a later message goes to it — across a restart too", async (t) => {
  let a = await adapter({ cap: 1, busy: 1 });
  t.after(() => a.stop());
  const p = await a.call("POST", "/v1/sessions", { text: "first" });
  const later = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "second" });
  assert.deepEqual([p.status, later.status, later.json.queue], [202, 202, 2]);
  a.turnEnds("local_busy0");                        // a slot frees
  const realOf = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json?.id;
  assert.ok(await until(async () => String(await realOf()).startsWith("local_fake")), a.log());
  const real = await realOf();
  assert.deepEqual(a.line().map((x) => [x.kind, x.target, x.text.split("\n").pop()]), [["send", real, "second"]],   // TEST CHANGED (DGO-3976): its words
    "what waits for the promise now waits for its session — on disk");
  const s = (await a.call("GET", `/v1/sessions/${real}`)).json;
  assert.deepEqual([s.queue, s.line, s.from], [1, [later.json.qid], p.json.id]);
  a.stop();                                         // the adapter restarts while the session's first turn runs
  a = await adapter({ cap: 1, root: a.root });
  a.turnEnds(real);
  assert.ok(await until(() => a.sent().length === 2), a.log());
  assert.deepEqual(a.sent().map((c) => [c.verb, c.sid, c.text]), [["new", null, "first"], ["send", real, "second"]],
    "one session; both messages, in order, each once");
});

test("messages to one session go in order: a newcomer under the cap waits behind one already in line", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const b = await a.call("POST", "/v1/sessions/local_s/messages", { text: "B" });
  assert.deepEqual([b.status, b.json.queued], [202, true]);
  a.fake({ refuse: "locked" });                     // the line's first try meets another drive: B backs off (3 s)
  a.turnEnds("local_busy0");
  assert.ok(await until(() => a.calls().some((c) => c.verb === "send")), a.log());
  await sleep(300);                                 // that drive has ended (during one, a message is refused «locked»)
  const c = await a.call("POST", "/v1/sessions/local_s/messages", { text: "C" });
  assert.deepEqual([c.status, c.json.queued, c.json.queue], [202, true, 2], "C waits behind B, though the office is under its cap");
  a.fake({});
  assert.ok(await until(() => a.sent().length === 1), a.log());
  await sleep(300);                                 // the line sees B's turn run (a delivery it never sees running
  a.turnEnds("local_s");                            // holds its slot 20 s at most) — then B's turn ends
  assert.ok(await until(() => a.sent().length === 2), a.log());
  assert.deepEqual(a.sent().map((x) => x.text), ["B", "C"]);
});

test("a retry while a drive runs is refused («locked»), never queued — the drive may be that very message", async (t) => {
  const a = await adapter({ cap: 1, idle: ["local_s"] });
  t.after(a.stop);
  a.fake({ slow: 1500 });
  const first = a.call("POST", "/v1/sessions/local_s/messages", { text: "A" });   // under the cap: driven at once
  await sleep(400);
  setLive(a.desk, "local_other", "busy");           // meanwhile a turn starts on the app's screen: the office is at its cap
  const retry = await a.call("POST", "/v1/sessions/local_s/messages", { text: "A" });
  assert.deepEqual([retry.status, retry.json && retry.json.code], [409, "locked"], a.log());
  assert.equal((await first).status, 202);
  assert.deepEqual(a.line(), [], "nothing queued");
  await sleep(500);
  assert.deepEqual(a.sent().map((x) => x.text), ["A"], "A went once");
});

test("another message while a drive runs waits in the line — never «locked» — and goes once that drive has ended (msg 2243)", async (t) => {
  const a = await adapter({ cap: 8, idle: ["local_s", "local_o"] });
  t.after(a.stop);
  a.fake({ slow: 1500 });
  const lane = a.call("POST", "/v1/sessions/local_o/messages", { text: "a lane's message" });   // driven at once
  await sleep(400);
  const his = await a.call("POST", "/v1/sessions/local_s/messages", { text: "היי" });            // the owner, meanwhile
  assert.deepEqual([his.status, his.json && his.json.queued], [202, true], a.log());
  const fresh = await a.call("POST", "/v1/sessions", { text: "שיחה חדשה" });                       // and a new conversation
  assert.deepEqual([fresh.status, fresh.json && fresh.json.queued], [202, true], a.log());
  assert.equal((await lane).status, 202);
  a.fake({});
  assert.ok(await until(() => a.sent().length === 3), a.log());
  assert.deepEqual(a.sent().map((x) => x.text).sort(), ["a lane's message", "היי", "שיחה חדשה"].sort());
  await sleep(500);
  assert.equal(a.sent().length, 3, "each went once");
});

test("a message to a session in its own turn waits in the line — never «busy» back to its sender — and goes when that turn ends (msg 3210)", async (t) => {
  const a = await adapter({ cap: 8, idle: ["local_s"] });
  t.after(a.stop);
  setLive(a.desk, "local_s", "busy");               // «שישי» works; the office is far under its cap
  const r = await a.call("POST", "/v1/sessions/local_s/messages", { text: "שבת שלום" });
  assert.deepEqual([r.status, r.json && r.json.queued, r.json && r.json.queue], [202, true, 1], a.log());
  assert.match(r.json.note, /in a turn/);
  await sleep(400);                                 // the line looks every 100 ms here: it waits for the turn
  assert.deepEqual(a.calls().filter((c) => c.verb === "send"), [], "nothing was pressed into a session in its turn");
  a.turnEnds("local_s");
  assert.ok(await until(() => a.sent().length === 1), a.log());
  assert.deepEqual(a.sent().map((x) => [x.sid, x.text]), [["local_s", "שבת שלום"]]);
  assert.ok(await until(() => a.line().length === 0), "it left the line once delivered");
});

test("a queued message the driver may have delivered leaves the line, is never sent again, and its sender finds it by its id", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "X" });
  a.fake({ refuse: "not-confirmed" });
  a.turnEnds("local_busy0");
  const failedOf = async () => (await a.call("GET", "/v1/sessions/local_s")).json.line_failed;
  assert.ok(await until(async () => (await failedOf()).length === 1), a.log());
  const s = (await a.call("GET", "/v1/sessions/local_s")).json;
  const f = s.line_failed[0];
  assert.deepEqual([s.queue, s.line, f.qid, f.code, f.maybe], [0, [], q.json.qid, "not-confirmed", true]);
  await sleep(500);
  assert.equal(a.calls().filter((x) => x.verb === "send").length, 1, "tried once, never again");
});

test("a queued message that pressed nothing stays in line, backed off, and goes once it can", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "Y" });
  a.fake({ refuse: "locked" });                     // another drive: it clears by itself
  a.turnEnds("local_busy0");
  assert.ok(await until(() => a.calls().some((x) => x.verb === "send")), a.log());
  const s = (await a.call("GET", "/v1/sessions/local_s")).json;
  assert.deepEqual([s.line, s.line_failed], [[q.json.qid], []], "still waiting, nothing failed");
  a.fake({});
  assert.ok(await until(() => a.sent().length === 1), a.log());
  // the driver answered; the line lets it go a moment later
  assert.ok(await until(async () => (await a.call("GET", "/v1/sessions/local_s")).json.line.length === 0), a.log());
  assert.equal(a.sent().length, 1, "sent once");
});

test("after an adapter restart a sender still learns: what a promise became, and what the line gave up on", async (t) => {
  let a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(() => a.stop());
  const p = await a.call("POST", "/v1/sessions", { text: "first" });
  a.turnEnds("local_busy0");
  const keptOnDisk = () => { try { return (JSON.parse(fs.readFileSync(path.join(a.state, "turn-queue.json"), "utf8")).kept || {})[p.json.id]; } catch { return null; } };
  assert.ok(await until(() => !!keptOnDisk()), a.log());          // the line started it; nobody has asked yet
  const real = keptOnDisk().id;
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "X" });
  assert.equal(q.json && q.json.queued, true, "at the cap: the new session's first turn runs");
  a.fake({ refuse: "not-confirmed" });
  a.turnEnds(real);
  assert.ok(await until(() => a.calls().some((c) => c.verb === "send")), a.log());
  await sleep(300);
  a.stop();                                         // a deploy
  a = await adapter({ cap: 1, root: a.root });
  const promise = (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.equal(promise.id, real, "the promise reads as the session it became");
  assert.equal((await a.call("GET", `/v1/sessions/${real}`)).json.from, p.json.id);
  const s = (await a.call("GET", "/v1/sessions/local_s")).json;
  assert.deepEqual(s.line_failed.map((f) => [f.qid, f.code, f.maybe]), [[q.json.qid, "not-confirmed", true]],
    "what the line gave up on is still said, by its id");
});

test("a refusal after the text went into the app's composer leaves the line — «not known», never tried again", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "Z" });
  a.fake({ refuse: "busy", left: true });           // pasted, then the session took a turn: the text waits in its composer
  a.turnEnds("local_busy0");
  const failedOf = async () => (await a.call("GET", "/v1/sessions/local_s")).json.line_failed;
  assert.ok(await until(async () => (await failedOf()).length === 1), a.log());
  const f = (await failedOf())[0];
  assert.deepEqual([f.qid, f.code, f.maybe], [q.json.qid, "left-in-composer", true]);
  await sleep(4000);                                // past a back-off: nothing tries it again
  assert.equal(a.calls().filter((x) => x.verb === "send").length, 1, "tried once");
});

test("a queued message refused for the owner's own work in the app is given up after two tries, said «not sent»", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "W" });
  a.fake({ refuse: "not-sent", error: DRAFT });     // a draft of his in that session's box, in the driver's own words
  a.turnEnds("local_busy0");
  const failedOf = async () => (await a.call("GET", "/v1/sessions/local_s")).json.line_failed;
  assert.ok(await until(async () => (await failedOf()).length === 1), a.log());
  const f = (await failedOf())[0];
  assert.deepEqual([f.qid, f.code, f.maybe], [q.json.qid, "not-sent", false]);
  assert.equal(a.calls().filter((x) => x.verb === "send").length, 2, "two tries, no more: each one pulls his screen");
});

test("a new conversation whose first message the line gave up on, having sent nothing, starts with the next one", async (t) => {
  const a = await adapter({ cap: 1, busy: 1 });
  t.after(a.stop);
  const p = await a.call("POST", "/v1/sessions", { text: "A" });
  a.fake({ refuse: "not-sent", error: DRAFT });     // his draft on the New page: two tries, then given up
  a.turnEnds("local_busy0");
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).failed === "not-sent"), a.log());
  const r = await readP();
  assert.deepEqual([r.starting, r.maybe], [false, false], "said as «not sent», nothing starting");
  a.fake({});
  const again = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "A, again" });
  assert.equal(again.status, 202, `the next message is taken, not refused for a day: ${JSON.stringify(again.json)}`);
  assert.match(String(again.json.id), /^local_fake/, "…and starts the conversation");
  assert.deepEqual(a.sent().map((c) => [c.verb, c.text]), [["new", "A, again"]]);
});

test("after a deploy, a promise whose start may have been delivered never starts from a later message of it", async (t) => {
  let a = await adapter({ cap: 1 });                // a fresh office, then its line as a deploy left it:
  a.stop();                                         // A's start ended «not-confirmed»; B, a later message of it, waits
  const P = "pending-00000000-0000-4000-8000-0000000000aa";
  fs.writeFileSync(path.join(a.state, "turn-queue.json"), JSON.stringify({ v: 1,
    items: [{ qid: "qid-b", kind: "new", target: P, text: "B", at: Date.now() }], kept: {},
    failed: [{ target: P, qid: "qid-a", code: "not-confirmed", maybe: true, at: Date.now() }] }));
  a = await adapter({ cap: 1, root: a.root });
  t.after(() => a.stop());
  const read = (await a.call("GET", `/v1/sessions/${P}`)).json;
  assert.deepEqual([read.starting, read.failed], [false, "not-confirmed"], "its answer, though B still waits");
  assert.ok(await until(() => a.line().length === 0), a.log());
  assert.deepEqual(a.sent(), [], "B never started a second session");
  assert.ok(a.calls().every((c) => c.verb !== "new"));
});

test("a promise whose start may have been delivered answers a LATER message «no-session», never its start's «not-confirmed»", async (t) => {
  // DGO-2613: the group's relay renewed its session at the cap; the line's start ended «not-confirmed» (the session HAD
  // started); every later message of the group got that same 502 «not-confirmed» — «typed, not seen yet» — and the
  // relay took four hours of the owner's messages as delivered, typed nowhere
  const a = await adapter({ cap: 1, busy: 1 });
  t.after(a.stop);
  const p = await a.call("POST", "/v1/sessions", { text: "brief" });
  a.fake({ refuse: "not-confirmed" });
  a.turnEnds("local_busy0");
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).failed === "not-confirmed"), a.log());
  a.fake({});
  const later = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "כן תמחק", queue: false });
  assert.deepEqual([later.status, later.json && later.json.code], [409, "no-session"], JSON.stringify(later.json));
  assert.match(later.json.error, /not sent/);
  const retry = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "brief", queue: false });
  assert.deepEqual([retry.status, retry.json && retry.json.code], [502, "not-confirmed"],
    "a retry of the start's own message keeps the start's answer");
  assert.deepEqual(a.sent(), [], "nothing was typed, and no second session was started");
});

test("a promise the LINE started from a later message answers a retry of THAT message with its start's answer", async (t) => {
  // the second reader: m1 gave up having sent nothing, m2 (queued behind it) started the promise and ended «not-confirmed»
  const a = await adapter({ cap: 1, busy: 1 });
  t.after(a.stop);
  const p = await a.call("POST", "/v1/sessions", { text: "m1" });
  await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "m2" });
  // m1: «the composer is not empty» (his draft) — two tries, given up, nothing sent; m2 then starts it, maybe typed
  a.fake({ refuseText: { m1: "not-sent", m2: "not-confirmed" } });
  a.turnEnds("local_busy0");
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).failed === "not-confirmed"), a.log());
  a.fake({});
  const m2 = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "m2", queue: false });
  assert.deepEqual([m2.status, m2.json && m2.json.code], [502, "not-confirmed"], "m2 may have been typed: never sent twice");
  const m1 = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "m1", queue: false });
  assert.deepEqual([m1.status, m1.json && m1.json.code], [409, "no-session"], "m1 never went: said so");
  assert.deepEqual(a.sent(), []);
});

test("every read of a session's messages carries what waits for it in the line", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s"] });
  t.after(a.stop);
  const q = await a.call("POST", "/v1/sessions/local_s/messages", { text: "V" });
  const m = (await a.call("GET", "/v1/sessions/local_s/messages?limit=5")).json;
  assert.deepEqual([m.line, m.line_places], [[q.json.qid], [1]]);
  const s = (await a.call("GET", "/v1/sessions/local_s")).json;
  assert.deepEqual([s.line, s.line_places, s.line_place], [[q.json.qid], [1], 1]);
});

test("a live file whose process is gone holds no slot: the desktop's /proc says so, and the line goes on", async (t) => {
  const a = await adapter({ cap: 1 });
  t.after(a.stop);
  fs.writeFileSync(path.join(a.desk, ".claude", "sessions", "4242.json"),
                   JSON.stringify({ hostSessionId: "local_ghost", status: "busy", startedAt: 77 }));
  a.fake({ dead: [{ file: "4242.json", startedAt: 77 }] });
  const r = await a.call("POST", "/v1/sessions", { text: "after the ghost" });
  assert.equal(r.json && r.json.queued, true, "until the desktop is asked, the ghost counts");
  assert.ok(await until(() => a.sent().length === 1), a.log());
  assert.ok(a.calls().some((x) => x.verb === "live"), "the line asked the desktop which files are dead");
});

test("a sender that cannot follow a line is never held by it: at the cap it goes to the app at once, as before the cap", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, idle: ["local_s", "local_t"] });
  t.after(a.stop);
  const r = await a.call("POST", "/v1/sessions/local_s/messages", { text: "from the group", queue: false });
  assert.deepEqual([r.status, r.json && r.json.queued], [202, undefined], a.log());
  assert.deepEqual(a.sent().map((c) => [c.sid, c.text]), [["local_s", "from the group"]], "a wave in the line never starves a person");
  assert.deepEqual(a.line(), [], "nothing of it waits");
  const other = await a.call("POST", "/v1/sessions/local_t/messages", { text: "queued by another" });
  assert.equal(other.json.queued, true);
  const again = await a.call("POST", "/v1/sessions/local_t/messages", { text: "from the group", queue: false });
  assert.deepEqual([again.status, again.json && again.json.queued], [202, undefined], "not held behind another sender's message either");
  assert.deepEqual(a.sent().map((c) => c.text), ["from the group", "from the group"]);
  assert.deepEqual(a.line().map((x) => x.text), ["queued by another"], "the other sender's message still waits its turn");
  const busy = await a.call("POST", "/v1/sessions/local_t/messages", { text: "and more", queue: false });
  assert.deepEqual([busy.status, busy.json && busy.json.code], [409, "busy"], "a session in its turn refuses it, as it always did");
});

test("a dead verdict is never taken against a live file written in the last two minutes", async (t) => {
  const a = await adapter({ cap: 1 });
  t.after(a.stop);
  const ghost = path.join(a.desk, ".claude", "sessions", "4343.json");
  fs.writeFileSync(ghost, JSON.stringify({ hostSessionId: "local_fresh", status: "busy", startedAt: 88, updatedAt: Date.now() }));
  a.fake({ dead: [{ file: "4343.json", startedAt: 88 }] });
  const r = await a.call("POST", "/v1/sessions", { text: "behind a fresh file" });
  assert.equal(r.json && r.json.queued, true);
  assert.ok(await until(() => a.calls().some((x) => x.verb === "live")), a.log());
  await sleep(600);
  assert.deepEqual(a.sent(), [], "written a moment ago: its process runs, whatever the verdict — it still counts");
  fs.writeFileSync(ghost, JSON.stringify({ hostSessionId: "local_fresh", status: "busy", startedAt: 88, updatedAt: Date.now() - 180000 }));
  assert.ok(await until(() => a.sent().length === 1), a.log());
});

test("under the cap, and with no cap, a message goes to the driver at once", async (t) => {
  const a = await adapter({ cap: 2, busy: 1 });
  t.after(a.stop);
  const r = await a.call("POST", "/v1/sessions", { text: "now" });
  assert.deepEqual([r.status, r.json.queued], [201, undefined], a.log());
  assert.match(r.json.id, /^local_fake/);
  assert.equal(fs.existsSync(path.join(a.state, "turn-queue.json")), false, "nothing queued");
  const b = await adapter({ cap: 0, busy: 9 });
  t.after(b.stop);
  const r2 = await b.call("POST", "/v1/sessions", { text: "now" });
  assert.equal(r2.status, 201, b.log());
});

test("a start that ended «not-confirmed» adopts the session the app shows with its words; its sender moves to it (msg 2177)", async (t) => {
  const a = await adapter({ cap: 8 });
  t.after(a.stop);
  a.fake({ lateNew: true });
  const p = await a.call("POST", "/v1/sessions", {});                       // a promise, then its first message
  const m = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "היי" });
  assert.equal(m.json && m.json.code, "not-confirmed", a.log());
  const now = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await now()).id === "local_fake1"), a.log());
  assert.equal((await a.call("GET", "/v1/sessions/local_fake1")).json.from, p.json.id, "its row names the promise it came from");
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "typed once, never again");
});

test("a late session is adopted by its words as the app's editor gave them back: «＠» for «@», «...» for «…», no bidi mark (msg 7307)", async (t) => {
  // 2026-12-22 23:06Z: the app wrote the message 100 s after Send, the drive's call had ended «not-confirmed», and the
  // session answered — its first words one «＠» and twelve «...» away from the promise's, so nothing adopted it
  const a = await adapter({ cap: 8 });
  t.after(a.stop);
  a.fake({ lateNew: "editor" });
  const text = "@claude/claude-opus-5-5 \u200Fשלום… \u200Eועוד… <chat_id>-100</chat_id>";
  const p = await a.call("POST", "/v1/sessions", {});
  const m = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text });
  assert.equal(m.json && m.json.code, "not-confirmed", a.log());
  const line = fs.readFileSync(path.join(a.desk, ".claude/projects/p", "cli-local_fake1.jsonl"), "utf8");
  assert.ok(line.includes("\uFF20claude") && line.includes("שלום...") && !line.includes("…") && !/[\u200E\u200F]/.test(line), "the fake wrote it as the editor does");
  assert.ok(await until(async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id === "local_fake1"), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "typed once, never again");
});

test("the compatibility form adopts no other words: one letter apart, as the editor gave them back, is nobody's session (msg 7307)", async (t) => {
  const a = await adapter({ cap: 8 });
  t.after(a.stop);
  a.fake({ lateNew: "silent" });
  const ids = [];
  for (const text of ["@opus שלום… עולם", "@opus שלום… שנית"]) {
    const p = await a.call("POST", "/v1/sessions", {});
    await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text });
    ids.push(p.json.id);
  }
  const said = (id, words) => fs.writeFileSync(path.join(a.desk, ".claude/projects/p", `cli-${id}.jsonl`),
                                              JSON.stringify({ type: "user", message: { content: words } }) + "\n");
  said("local_fake1", "\uFF20opus שלום... עולמ");    // the first one's words, its last letter another
  said("local_fake2", "\uFF20opus שלום... שנית");    // its control (the second reader): the second one's, as the editor gives them
  assert.ok(await until(async () => (await a.call("GET", `/v1/sessions/${ids[1]}`)).json.id === "local_fake2"), a.log());
  await sleep(600);                                 // …and looks after it: the first is still nobody's
  const r = (await a.call("GET", `/v1/sessions/${ids[0]}`)).json;
  assert.deepEqual([r.id, r.failed], [ids[0], "not-confirmed"], a.log());
});

test("two late promises whose words differ only as the editor rewrites them are the same words: neither adopts (msg 7307)", async (t) => {
  // the second reader: compared as sent, the second promise's words WERE the first one's transcript — it would have
  // adopted the other's conversation whenever its own was not shown yet
  const a = await adapter({ cap: 8 });
  t.after(a.stop);
  a.fake({ lateNew: "silent" });
  const ids = [];
  for (const text of ["נו… @a", "נו... \uFF20a"]) {
    const p = await a.call("POST", "/v1/sessions", {});
    await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text });
    ids.push(p.json.id);
  }
  fs.writeFileSync(path.join(a.desk, ".claude/projects/p", "cli-local_fake1.jsonl"),   // the first one's session alone
                   JSON.stringify({ type: "user", message: { content: "נו... \uFF20a" } }) + "\n");
  await sleep(1500);                                // seven looks
  for (const id of ids) {
    const r = (await a.call("GET", `/v1/sessions/${id}`)).json;
    assert.deepEqual([r.id, r.failed], [id, "not-confirmed"], a.log());
  }
});

test("a late session is never guessed: two promises with the same words, or other words, adopt nothing (msg 2177)", async (t) => {
  const a = await adapter({ cap: 8 });
  t.after(a.stop);
  a.fake({ lateNew: "silent" });                    // sessions made, their transcripts not written yet
  const ids = [];
  for (const text of ["היי", "היי", "שלום"]) {
    const p = await a.call("POST", "/v1/sessions", {});
    await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text });
    ids.push(p.json.id);
  }
  const said = (id, words) => fs.writeFileSync(path.join(a.desk, ".claude/projects/p", `cli-${id}.jsonl`),
                                              JSON.stringify({ type: "user", message: { content: words } }) + "\n");
  said("local_fake1", "היי"); said("local_fake2", "היי"); said("local_fake3", "something else");
  await sleep(1500);                                // seven looks
  for (const id of ids) {
    const r = (await a.call("GET", `/v1/sessions/${id}`)).json;
    assert.deepEqual([r.id, r.failed], [id, "not-confirmed"], a.log());
  }
});

// ── the owner's turns, the memory floor, the hung turns (DGO-3169, the owner's msg 4004) ──────────────────────────────

test("the owner's turns never wait for the cap and are not counted: his console's chat, his group (DGO-3169)", async (t) => {
  // 2026-12-10: 6 turns ran of 4, and a new chat in his console answered «בתור ל-Claude · מקום 2»
  const a = await adapter({ cap: 1, busy: 2, idle: ["local_s"] });
  t.after(a.stop);
  const w = await a.call("POST", "/v1/sessions", { text: "worker brief" });
  assert.deepEqual([w.status, w.json.queued], [202, true], "a worker's turn waits at 2 of 1");
  // his console's chat (azaria ui.mjs): a promise, then its first message, `lane: "owner"`
  const p = await a.call("POST", "/v1/sessions", {});
  const m = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "שלום", lane: "owner" });
  assert.deepEqual([m.status, m.json.queue, m.json.queued], [202, 0, undefined], a.log());
  assert.match(m.json.id, /^local_fake/);
  const g = await a.call("POST", "/v1/sessions", { text: "/sonnet היי", lane: "group" });   // his group's start
  assert.equal(g.status, 201, a.log());
  const s = await a.call("POST", "/v1/sessions/local_s/messages", { text: "מה המצב", lane: "owner" });
  assert.deepEqual([s.status, s.json.queue], [202, 0]);
  assert.deepEqual(a.sent().map((c) => c.text), ["שלום", "/sonnet היי", "מה המצב"]);
  const h = (await a.call("GET", "/v1/health")).json;
  assert.deepEqual([h.max_turns, h.active, h.running, h.owner, h.owner_outside], [1, 2, 5, 3, true],
    "the cap counts the workers' turns only");
  a.turnEnds("local_s");                            // a worker's message to his session: its next turn is a worker's
  const back = await a.call("POST", "/v1/sessions/local_s/messages", { text: "work" });
  assert.deepEqual([back.status, back.json.queued], [202, true], "at the cap a worker's waits");
});

test("below the memory floor a worker's turn waits, and the owner's makes a worker's turn yield — resumed later (DGO-3169)", async (t) => {
  const mem = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "meminfo-")), "meminfo");
  const avail = (mb) => fs.writeFileSync(mem, `MemTotal: 12000000 kB\nMemAvailable: ${mb * 1024} kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n`);
  avail(300);
  const a = await adapter({ cap: 4, idle: ["local_w", "local_s"], env: { BINA_CLAUDE_MEMINFO: mem, BINA_CLAUDE_MIN_MB: "500" } });
  t.after(a.stop);
  setLive(a.desk, "local_w", "busy");               // a worker's turn runs
  setLive(a.desk, "local_s", "busy");               // …and his session is in a turn of its own
  const w = await a.call("POST", "/v1/sessions", { text: "worker brief" });
  assert.deepEqual([w.status, w.json.queued], [202, true], "under the cap, below the floor: a worker's waits");
  // his group's answerer (`queue: false`) to his session in its turn: the app refuses it «busy» — nobody yields for it
  const refused = await a.call("POST", "/v1/sessions/local_s/messages", { text: "עוד", lane: "group", queue: false });
  assert.deepEqual([refused.status, refused.json.code], [409, "busy"]);
  await sleep(400);
  assert.ok(!a.calls().some((c) => c.verb === "cancel"), "a message the app refused cancels nobody");
  a.turnEnds("local_s");
  const o = await a.call("POST", "/v1/sessions/local_s/messages", { text: "שלום", lane: "owner" });
  assert.deepEqual([o.status, o.json.queue], [202, 0], a.log());
  assert.ok(await until(() => a.calls().some((c) => c.verb === "cancel")), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb !== "live").map((c) => [c.verb, c.sid, c.ok]),
    [["send", "local_s", false], ["send", "local_s", true], ["cancel", "local_w", true]],
    "his went at once, then the worker's turn yielded — never his own session");
  a.turnEnds("local_s");
  await a.call("POST", "/v1/sessions/local_s/messages", { text: "ועוד", lane: "owner" });
  setLive(a.desk, "local_x", "busy");
  await sleep(400);
  assert.equal(a.calls().filter((c) => c.verb === "cancel").length, 1, "one worker yields at a time (YIELD_MS)");
  assert.ok(a.line().some((x) => x.target === "local_w" && x.keep && /paused your turn/.test(x.text)),
    "the yielded worker's resume waits in the line, as a wake");
  await sleep(500);
  assert.deepEqual(a.sent().filter((c) => c.sid !== "local_s"), [], "below the floor nothing of the workers' starts");
  avail(4000);
  assert.ok(await until(() => a.sent().some((c) => c.sid === "local_w")), a.log());
  assert.ok(await until(() => a.sent().some((c) => c.verb === "new" && c.text === "worker brief")), a.log());
});

// DGO-3982, the HP 2026-12-24: 1.7 GB available of 7.9 GB, swap 98 % — every start typed into an app the tree's pulse
// refused, and given back. Critical memory: a start waits in the line until the app answers its pulse, his too.
test("memory critical and the app's pulse not answered: a start — his too — waits in the line, typed once the pulse answers (DGO-3982)", async (t) => {
  const mem = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "meminfo-")), "meminfo");
  fs.writeFileSync(mem, `MemTotal: 7946000 kB\nMemAvailable: ${1698 * 1024} kB\nSwapTotal: ${6144 * 1024} kB\nSwapFree: ${122 * 1024} kB\n`);
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_MEMINFO: mem, BINA_CLAUDE_PULSE_EVERY_MS: "200" } });
  t.after(a.stop);
  a.fake({ pulse: { ok: false, why: "read failed twice: the app answered one call only after 0.9 s — nothing else was asked of it" } });
  const w = await a.call("POST", "/v1/sessions", { text: "worker brief" });
  const o = await a.call("POST", "/v1/sessions", { text: "his brief", lane: "owner" });
  assert.deepEqual([w.status, w.json.queued, o.status, o.json.queued], [202, true, 202, true], a.log());
  assert.ok(await until(() => a.calls().filter((c) => c.verb === "pulse").length >= 3), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "new"), [], "nothing typed into an app that does not answer");
  assert.match(a.log(), /[12] start\(s\) wait in the line for the app — nothing typed: memory is critical \(the machine has 1698 MB available, swap 6022 of 6144 MB\)/);
  a.fake({ pulse: { ok: true, took: 0.31 } });
  assert.ok(await until(() => a.sent().filter((c) => c.verb === "new").length === 2), a.log());
  assert.deepEqual(a.sent().map((c) => c.text), ["his brief", "worker brief"], "his first, then the worker's");
  assert.match(a.log(), /the app's pulse: answered in 0\.31 s — the line's starts go/);
});

// …and an app that answers takes its start at once, as before (201): the request asks the pulse first, then types
test("memory critical and the app's pulse answered: a start opens at once, the pulse asked before it is typed (DGO-3982)", async (t) => {
  const mem = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "meminfo-")), "meminfo");
  fs.writeFileSync(mem, `MemTotal: 7946000 kB\nMemAvailable: ${1698 * 1024} kB\nSwapTotal: ${6144 * 1024} kB\nSwapFree: ${122 * 1024} kB\n`);
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_MEMINFO: mem, BINA_CLAUDE_PULSE_EVERY_MS: "200" } });
  t.after(a.stop);
  a.fake({ pulse: { ok: true, took: 0.42 } });
  const s = await a.call("POST", "/v1/sessions", { text: "a brief the app takes" });
  assert.equal(s.status, 201, JSON.stringify(s.json) + a.log());
  assert.deepEqual(a.calls().filter((c) => ["pulse", "new"].includes(c.verb)).map((c) => c.verb).slice(0, 2), ["pulse", "new"], a.log());
});

test("a turn with no step for 20 min is hung: named by its last tool call, not counted; past 60 min cancelled once (DGO-3169)", async (t) => {
  const a = await adapter({ cap: 1, idle: ["local_h", "local_m"], env: { BINA_CLAUDE_HUNG_EVERY_MS: "200" } });
  t.after(a.stop);
  const proj = path.join(a.desk, ".claude/projects/p");
  fs.mkdirSync(proj, { recursive: true });
  const ago = (min) => new Date(Date.now() - min * 60000).toISOString();
  const transcript = (cli, rows) => fs.writeFileSync(path.join(proj, `${cli}.jsonl`), rows.map((r) => JSON.stringify(r)).join("\n") + "\n");
  // local_ccaa8b8b, 2026-12-10: its last step a preview_start; after it only a message queued into it, and the app's lines
  const stuck = (min) => transcript("cli-h", [
    { type: "assistant", timestamp: ago(min + 1), message: { content: [{ type: "text", text: "now the mock" },
      { type: "tool_use", name: "mcp__Claude_Browser__preview_start", input: { name: "brand-assets-mock" } }] } },
    { type: "user", timestamp: ago(min), message: { content: [{ type: "tool_result", content: "updated" }] } },
    { type: "queue-operation", timestamp: ago(1), operation: "enqueue", content: "are you there?" },
    { type: "custom-title", customTitle: "Digital assets branding UI redesign" }]);
  stuck(30);
  setLive(a.desk, "local_h", "busy", { sessionId: "cli-h", statusUpdatedAt: Date.now() - 40 * 60000 });
  // a long turn that moves: begun an hour ago, its last step a minute ago
  transcript("cli-m", [{ type: "assistant", timestamp: ago(1), message: { content: [{ type: "tool_use", name: "Bash", input: { command: "make" } }] } }]);
  setLive(a.desk, "local_m", "busy", { sessionId: "cli-m", statusUpdatedAt: Date.now() - 60 * 60000 });
  const health = async () => (await a.call("GET", "/v1/health")).json;
  assert.ok(await until(async () => ((await health()).hung || []).length === 1), a.log());
  const h = await health();
  assert.deepEqual(h.hung.map((x) => [x.id, x.last_tool]), [["local_h", "mcp__Claude_Browser__preview_start(brand-assets-mock)"]]);
  assert.ok(h.hung[0].idle_min >= 29 && h.hung[0].idle_min <= 31, JSON.stringify(h.hung));
  assert.deepEqual([h.running, h.active], [2, 1], "the hung turn holds no slot of the cap");
  assert.equal((await a.call("GET", "/v1/sessions/local_h")).json.hung.last_tool, "mcp__Claude_Browser__preview_start(brand-assets-mock)");
  assert.equal((await a.call("GET", "/v1/sessions/local_m")).json.hung, undefined, "a long turn that moves is not hung");
  await sleep(500);
  assert.ok(!a.calls().some((c) => c.verb === "cancel"), "under its limit a hung turn is only named");
  stuck(70);                                        // the same turn, 70 min without a step
  setLive(a.desk, "local_h", "busy", { sessionId: "cli-h", statusUpdatedAt: Date.now() - 80 * 60000 });
  assert.ok(await until(() => a.calls().some((c) => c.verb === "cancel" && c.sid === "local_h")), a.log());
  assert.ok(await until(async () => ((await health()).hung || []).length === 0), a.log());
  await sleep(600);
  assert.equal(a.calls().filter((c) => c.verb === "cancel").length, 1, "cancelled once; local_m untouched");
  assert.equal((await a.call("GET", "/v1/sessions/local_h")).status, 200, "the session stays");
});

// DGO-3670, measured on the HP 2026-12-18: the line dropped the desk's worker `pending-53002f31-…` «stale» at
// 02:28:56Z, the adapter restarted at 03:41:53Z, and `dgo agent show pending-53002f31` answered «the app has no session»
// — the same words as an id that never was; its full id read «idle (blank)». A promise is found by its first 8 hex too,
// and its read says the drop with its time.
test("a promise the line dropped reads as dropped, with its time — by its short id too, after a restart (DGO-3670)", async (t) => {
  const first = await adapter({ cap: 1, busy: 1 });
  first.stop();
  const pid = "pending-53002f31-8627-441a-8533-5cfc876605fc", at = Date.now() - 3600000;
  fs.writeFileSync(path.join(first.state, "turn-queue.json"), JSON.stringify({ v: 1, items: [], kept: {}, owner: {},
    failed: [{ target: pid, qid: "034592c1-0000-4000-8000-000000000000", code: "stale", maybe: false, at }] }));
  const a = await adapter({ cap: 1, root: first.root });
  t.after(a.stop);
  for (const asked of [pid, "pending-53002f31"]) {
    const r = await a.call("GET", `/v1/sessions/${asked}`);
    assert.equal(r.status, 200, `${asked}: ${JSON.stringify(r.json)}`);
    assert.deepEqual([r.json.id, r.json.failed, r.json.maybe, r.json.starting, r.json.failed_at],
                     [pid, "stale", false, false, new Date(at).toISOString()], asked);
  }
  const none = await a.call("GET", "/v1/sessions/pending-99999999");
  assert.equal(none.status, 404, "an id the line never gave is still «no session»");
});

test("a new session queued at the cap is told it waits for a free slot however long (DGO-3670)", async (t) => {
  const a = await adapter({ cap: 1, busy: 1 });
  t.after(a.stop);
  const r = await a.call("POST", "/v1/sessions", { text: "a worker's brief" });
  assert.equal(r.status, 202, a.log());
  assert.match(r.json.note, /waits for a free slot however long/, r.json.note);
});

// TYPED ON THE NEW PAGE AND NEVER SENT (DGO-3982): «left-in-composer» was the end of a start's message — 36 of 42
// refused starts on the HP in 18 h, under twelve different reasons. The line types the same words there again.
const LEFT = { refuse: "not-sent", left: true, error: "nothing was sent: the model Opus 5.5 could not be set: the app's tree is not here" };
// a session the app made, its first message `words` (as the fake's lateNew writes one)
function appSession(desk, id, words) {
  fs.mkdirSync(path.join(desk, ".claude/projects/p"), { recursive: true });
  fs.writeFileSync(path.join(desk, ".claude/projects/p", `cli-${id}.jsonl`), JSON.stringify({ type: "user", message: { role: "user", content: [
    { type: "text", text: "<system-reminder>\nthe app's own context\n</system-reminder>" },
    { type: "text", text: `\n\n<pasted_content id="1a2b">\n${words}\n</pasted_content id="1a2b">` }] } }) + "\n");
  fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", `${id}.json`),
    JSON.stringify({ sessionId: id, cliSessionId: `cli-${id}`, title: words.slice(0, 30), createdAt: Date.now() }));
}

test("a new conversation typed on the New page and never sent: its sender gets a promise, the line types it again, and it becomes its session (DGO-3982)", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "W" });
  assert.deepEqual([p.status, p.json.queued, /^pending-/.test(String(p.json.id))], [202, true, true], JSON.stringify(p.json) + a.log());
  assert.match(p.json.note, /did not send it — the same words go there again/);
  assert.deepEqual(a.line().map((x) => [x.kind, x.target, x.left]), [["new", p.json.id, 1]], "in the line, counted as typed once");
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(!(await readP()).failed, "not the end of its message");
  a.fake({});                                       // the app takes it now
  assert.ok(await until(async () => String((await readP()).id).startsWith("local_fake"), 120000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "new").map((c) => [c.text, c.ok]), [["W", false], ["W", true]],
    "typed twice — the same words — and sent once");
  assert.match(a.log(), /a new conversation refused \(cold; left-in-composer\)/, "its first try said, with its reason");
});

test("a promise's first message typed and never sent stays the promise's: in the line, typed again — refused only to a sender that cannot follow a line (DGO-3982)", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  const p = (await a.call("POST", "/v1/sessions", {})).json.id;
  const q = (await a.call("POST", "/v1/sessions", {})).json.id;
  a.fake(LEFT);
  const no = await a.call("POST", `/v1/sessions/${q}/messages`, { text: "cannot follow", queue: false });
  assert.deepEqual([no.status, no.json.code], [409, "left-in-composer"], JSON.stringify(no.json));
  const m = await a.call("POST", `/v1/sessions/${p}/messages`, { text: "its first" });
  assert.deepEqual([m.status, m.json.queued, m.json.id], [202, true, p], JSON.stringify(m.json) + a.log());
  assert.deepEqual(a.line().map((x) => [x.kind, x.target, x.left]), [["new", p, 1]], "only the one whose sender follows the line");
  a.fake({});
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p}`)).json.id).startsWith("local_fake"), 120000), a.log());
  assert.deepEqual(a.sent().map((c) => [c.verb, c.text]), [["new", "its first"]], "sent once");
});

test("typed again only when the app shows no session with its words: one made meanwhile IS this start, never a second (DGO-3982)", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "5000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "sent from the app's own screen" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  appSession(a.desk, "local_byhand", "sent from the app's own screen");   // somebody pressed Send on the text left there
  assert.ok(await until(async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id === "local_byhand", 120000), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "never typed a second time");
  assert.match(a.log(), /its text was left on the New page, and the app shows its session with its words — local_byhand/);
});

test("a session with its words made BEFORE its typing began is another message's: never this start — its text is typed again", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  appSession(a.desk, "local_before", "said a minute ago too");
  await sleep(2500);                                // older than the clock's margin (leftFree: 2 s)
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "said a minute ago too" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  a.fake({});
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "new").map((c) => c.ok), [false, true], "typed again, and sent once");
});

test("the app shows two sessions with its words: not known which is this start — never typed again, and under a code no sender types again for (DGO-3982)", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "5000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "the same words" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  appSession(a.desk, "local_one", "the same words");
  appSession(a.desk, "local_two", "the same words");
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => !!(await readP()).failed, 120000), a.log());
  // the group's relay opens a promise that ended «left-in-composer» once more (route.py composer_again): never this one
  const end = await readP();
  assert.equal(end.failed, "shown-twice");
  assert.match(end.error, /the app now shows 2 sessions with its words/, "its read says why");
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "never typed a second time");
  assert.equal(a.line().length, 0, "left the line");
  assert.match(a.log(), /pending-[0-9a-f-]+: its text was left on the New page, and the app now shows 2 sessions with its words \(local_(one|two), local_(one|two)\) — not typed again/);
});

test("the same start asked again while the line holds its text is that promise — one start, typed as one (the second reader)", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "5000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "asked twice" });
  const again = await a.call("POST", "/v1/sessions", { text: "asked twice" });     // its answer never came back: asked again
  assert.deepEqual([p.status, again.status, again.json.id, again.json.qid, again.json.queue], [202, 202, p.json.id, p.json.qid, 1],
    JSON.stringify(again.json) + a.log());
  const other = await a.call("POST", "/v1/sessions", { text: "asked twice", effort: "low" });   // not what that caller said
  assert.notEqual(other.json.id, p.json.id, "another request: its own");
  assert.equal(a.line().filter((x) => x.target === p.json.id).length, 1, "one item for the two askings");
  a.fake({});
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
});

test("a sender that cannot follow a line keeps the refusal on a new conversation too; BINA_CLAUDE_LEFT_TRIES=1 turns the typing-again off", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  a.fake(LEFT);
  const no = await a.call("POST", "/v1/sessions", { text: "cannot follow", queue: false });
  assert.deepEqual([no.status, no.json.code, a.line().length], [409, "left-in-composer", 0], JSON.stringify(no.json));
  const off = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_TRIES: "1" } });
  t.after(off.stop);
  off.fake(LEFT);
  const r = await off.call("POST", "/v1/sessions", { text: "as it always was" });
  assert.deepEqual([r.status, r.json.code, off.line().length], [409, "left-in-composer", 0], JSON.stringify(r.json));
});

test("typed and never sent as often as the DGO allows: given up, said as it always was, every typing said", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_TRIES: "3" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "three times" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).failed === "left-in-composer", 120000), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 3, "three typings in all, the first one its sender's own call");
  assert.match(a.log(), /was typed and not sent \(left-in-composer\); typed 2× of 3 at most, the same words again in 0\.6 s/);
});

// a session of the app whose first message is not written yet (its record only)
function unreadSession(desk, id, age = 0) {
  fs.writeFileSync(path.join(desk, ".config/Claude/claude-code-sessions/x/y", `${id}.json`),
    JSON.stringify({ sessionId: id, cliSessionId: `cli-${id}`, title: "…", createdAt: Date.now() - age }));
}

test("not typed again while the app shows a session too new to read — it may be that very text; its words written, it is this start", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "3000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "written late" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  unreadSession(a.desk, "local_young");            // made a moment ago, its first message not written yet (msg 7307: 100 s)
  a.fake({});                                       // the app would take it now
  await sleep(6000);                                // twice the gap: it would have been typed again by now
  assert.deepEqual([a.calls().filter((c) => c.verb === "new").length, a.line().length], [1, 1], "held: not typed, still in the line " + a.log());
  appSession(a.desk, "local_young", "written late");
  assert.ok(await until(async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id === "local_young", 120000), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "never typed a second time");
});

test("a session that stays without a message holds a text only so long: then it is typed again", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "3000", BINA_CLAUDE_LEFT_UNREAD_MS: "8000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "goes again" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  unreadSession(a.desk, "local_empty");
  a.fake({});
  await sleep(5000);
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "held while that session is new " + a.log());
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
});

test("the same start asked again WHILE the line types it is that promise — never «locked», which sent its caller to ask once more after it was sent", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  a.fake(LEFT);
  const first = await a.call("POST", "/v1/sessions", { text: "asked while typed" });
  assert.equal(first.status, 202, JSON.stringify(first.json));
  a.fake({ slow: 5000 });                           // the line's typing takes its time, and sends
  assert.ok(await until(() => a.line().some((x) => x.sent), 120000), a.log());
  const again = await a.call("POST", "/v1/sessions", { text: "asked while typed" });
  assert.deepEqual([again.status, again.json.id, again.json.queued], [202, first.json.id, true], JSON.stringify(again.json));
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${first.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
  assert.deepEqual(a.calls().filter((c) => c.verb === "new").map((c) => c.ok), [false, true], "typed twice, sent once: one conversation");
});

test("the same start asked again after an adapter restart is that promise still: what its caller said is on the line's item, on disk", async (t) => {
  const env = { BINA_CLAUDE_LEFT_AGAIN_MS: "600000" };   // it waits in the line for the whole test: a restart takes its time
  let a = await adapter({ cap: 4, env });
  t.after(() => a.stop());
  a.fake(LEFT);
  const first = await a.call("POST", "/v1/sessions", { text: "asked after a restart" });
  assert.equal(first.status, 202, JSON.stringify(first.json));
  a.stop();
  a = await adapter({ cap: 4, root: a.root, env });
  a.fake({});                                       // the app would take a direct start now: a second conversation
  const again = await a.call("POST", "/v1/sessions", { text: "asked after a restart" });
  assert.deepEqual([again.status, again.json.id, again.json.queued], [202, first.json.id, true], JSON.stringify(again.json));
  await sleep(1500);
  assert.deepEqual([a.calls().filter((c) => c.verb === "new").length, a.line().length, a.line()[0].left, a.line()[0].target],
    [1, 1, 1, first.json.id], "nothing typed beside it: the one item waits its turn");
});

test("a start that leaves the line typed and never sent gets one last look: sent from the app's own screen meanwhile, the promise IS that session — no failure for a sender to open again", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_TRIES: "2" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "sent by hand at the end" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  a.fake({ ...LEFT, slow: 5000 });                  // its last typing: left again, after a while
  assert.ok(await until(() => a.line().some((x) => x.sent), 120000), a.log());
  appSession(a.desk, "local_atlast", "sent by hand at the end");   // made after the look before that typing
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).id === "local_atlast", 120000), a.log());
  assert.equal((await readP()).failed, undefined, "not a failure");
  assert.equal(a.line().length, 0);
  assert.match(a.log(), /it left the line «left-in-composer» with its text typed and never sent — and the app shows its session with its words: local_atlast/);
});

test("a promise the line gave up on «left-in-composer» is not typed again when its message comes once more: its end is said", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_TRIES: "2" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "given up, then asked" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => (await readP()).failed === "left-in-composer", 120000), a.log());
  const typed = a.calls().filter((c) => c.verb === "new").length;
  const again = await a.call("POST", `/v1/sessions/${p.json.id}/messages`, { text: "given up, then asked" });
  assert.ok(again.status >= 400, JSON.stringify(again.json));
  await sleep(1500);
  assert.deepEqual([a.calls().filter((c) => c.verb === "new").length, a.line().length], [typed, 0], "nothing typed, nothing queued");
});

test("a session whose transcript cannot be read holds nothing and is nobody's: the line goes on, the text is typed again", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "beside a broken transcript" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  appSession(a.desk, "local_broken", "beside a broken transcript");
  fs.writeFileSync(path.join(a.desk, ".claude/projects/p", "cli-local_broken.jsonl"), "null\n{\"type\":\"user\",\"message\":{\"role\":\"user\",\"content\":{\"no\":\"list\"}}}\n");
  a.fake({});
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
  assert.doesNotMatch(a.log(), /the line's tick failed/);
});

test("no last look for a failure whose own try made a session: «not-confirmed» stays that — its session comes by the late adoption, never as «the text sent from the app's screen»", async (t) => {
  const a = await adapter({ cap: 4 });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "made by its own try" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  a.fake({ lateNew: true });                        // typed again: sent, its session made, the drive's answer «not-confirmed»
  assert.ok(await until(async () => String((await a.call("GET", `/v1/sessions/${p.json.id}`)).json.id).startsWith("local_fake"), 120000), a.log());
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 2);
  assert.doesNotMatch(a.log(), /it left the line «/, "not taken by the last look");
});

test("past the line's age limit while the app shows a session too new to read: not known — «unknown», never a code its sender opens again — and that session once its words are written", async (t) => {
  const a = await adapter({ cap: 4, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "600000", BINA_CLAUDE_LINE_MAX_AGE_MIN: "1" } });
  t.after(a.stop);
  a.fake(LEFT);
  const p = await a.call("POST", "/v1/sessions", { text: "aged out beside a young session" });
  assert.equal(p.status, 202, JSON.stringify(p.json));
  await sleep(30000);
  unreadSession(a.desk, "local_unread");            // made in the app half a minute before the limit: not read yet
  const readP = async () => (await a.call("GET", `/v1/sessions/${p.json.id}`)).json;
  assert.ok(await until(async () => !!(await readP()).failed, 90000), a.log());
  assert.deepEqual([(await readP()).failed, a.calls().filter((c) => c.verb === "new").length, a.line().length], ["unknown", 1, 0], a.log());
  appSession(a.desk, "local_unread", "aged out beside a young session");
  assert.ok(await until(async () => (await readP()).id === "local_unread", 120000), a.log());
});

test("a start that waited for room, then typed and left by the line: asked again, it is that promise too (what its caller said went with it)", async (t) => {
  const a = await adapter({ cap: 1, busy: 1, env: { BINA_CLAUDE_LEFT_AGAIN_MS: "600000" } });
  t.after(a.stop);
  a.fake(LEFT);
  const first = await a.call("POST", "/v1/sessions", { text: "waited for room, then left" });
  assert.deepEqual([first.status, first.json.queued], [202, true], JSON.stringify(first.json) + a.log());
  assert.deepEqual([a.line()[0].left, typeof a.line()[0].leftSaid], [undefined, "string"], "queued as any start, with what its caller said");
  a.turnEnds("local_busy0");                        // room: the line types it, and the app leaves it on the New page
  assert.ok(await until(() => a.line().some((x) => x.target === first.json.id && x.left === 1), 120000), a.log());
  const again = await a.call("POST", "/v1/sessions", { text: "waited for room, then left" });
  assert.deepEqual([again.status, again.json.id], [202, first.json.id], JSON.stringify(again.json));
  assert.equal(a.calls().filter((c) => c.verb === "new").length, 1, "typed once, by the line");
});
