// The account's plan on /v1/health, and a send the account's limit refused (DGO-3091; the conductor 17:3xZ). The plan is
// read from what the app shows: the drive's note of its last composer read (the «Usage: Weekly …» button, the 5-hour
// banner seen or not, and when), a refusal it saw (that window at 100 % until its reset), and the app's own history as
// the fallback — the signed-in account's org only. A send the app took and then refused for the limit answers 402
// «usage-limit» with when its window resets. The real server on a fake app home and a fake `docker`.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv } from "./office.mjs";
import { planFrom } from "../server.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "p".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const NOW = 1797270000000, H = 3600000;
const HIST = { version: 2, samples: [{ t: NOW - 2 * H, org: "org-a", u: { sd: 30 } }, { t: NOW - 600000, org: "org-a", u: { sd: 36 } },
                                     { t: NOW, org: "org-other", u: { sd: 99, fh: 99 } }] };

const READ = (over = {}) => ({ read_ms: NOW - 60000, week_pct: 37, resets_ms: NOW + 3e8,
                               five_hour: { pct: null, banner_seen: false, read_ms: NOW - 60000 }, ...over });

test("a fresh composer read: its week and reset, the strip read with no banner", () => {
  const p = planFrom(READ(), HIST, "org-a", NOW);
  assert.deepEqual(p, { week_pct: 37, five_hour_pct: null, sampled_ms: NOW - 60000, resets_ms: NOW + 3e8,
                        five_hour: { pct: null, banner_seen: false, read_ms: NOW - 60000, resets_ms: null } });
});

test("resets_ms is the reset of the window that binds; the 5 hours' own beside it", () => {
  const five = (pct) => ({ pct, banner_seen: true, read_ms: NOW - 1000, resets_ms: NOW + 7e6 });
  let p = planFrom(READ({ five_hour: five(100) }), HIST, "org-a", NOW);
  assert.deepEqual([p.resets_ms, p.five_hour.resets_ms], [NOW + 7e6, NOW + 7e6], "the 5 hours full: their reset");
  p = planFrom(READ({ week_pct: 100, five_hour: five(100) }), HIST, "org-a", NOW);
  assert.equal(p.resets_ms, NOW + 3e8, "the week full too: the week's — said as the week's");
  p = planFrom(READ({ five_hour: five(90) }), HIST, "org-a", NOW);
  assert.deepEqual([p.resets_ms, p.five_hour.resets_ms], [NOW + 3e8, NOW + 7e6], "none full: the week's, the 5 hours' beside it");
});

test("no read: the app's own history, the signed-in account's org only, and nothing said of the 5 hours", () => {
  const p = planFrom(null, HIST, "org-a", NOW);
  assert.deepEqual([p.week_pct, p.sampled_ms, p.five_hour_pct, p.resets_ms, p.five_hour.read_ms], [36, NOW - 600000, null, null, null],
                   "never the other org's 99");
  assert.equal(planFrom(null, HIST, null, NOW).week_pct, null, "the org not known: no history at all (the second reader)");
});

test("a read older than an hour is not «now»: the history, and its banner is not counted as seen", () => {
  const p = planFrom(READ({ read_ms: NOW - 2 * H, week_pct: 50, five_hour: { pct: 95, banner_seen: true, read_ms: NOW - 2 * H } }), HIST, "org-a", NOW);
  assert.deepEqual([p.week_pct, p.five_hour_pct, p.resets_ms, p.five_hour.banner_seen], [36, null, null, false]);
});

test("the 5-hour part goes by ITS read: a fresh week with an old strip read says the old read's time", () => {
  const p = planFrom(READ({ five_hour: { pct: null, banner_seen: false, read_ms: NOW - 2 * H } }), HIST, "org-a", NOW);
  assert.deepEqual([p.week_pct, p.five_hour.read_ms, p.five_hour.banner_seen], [37, NOW - 2 * H, false]);
});

test("a 5-hour banner on a fresh read: its figure and its words, seen", () => {
  const p = planFrom(READ({ five_hour: { pct: 90, banner_seen: true, read_ms: NOW - 1000, banner: "Over 90% of your 5-hour limit used" } }), HIST, "org-a", NOW);
  assert.deepEqual([p.five_hour_pct, p.five_hour.banner_seen, p.five_hour.banner], [90, true, "Over 90% of your 5-hour limit used"]);
});

test("a refusal whose window has not reset: THAT window at 100 % until its reset; a per-model or unknown kind changes no figure", () => {
  const r = (kind) => ({ resets_ms: NOW + 9e6, kind });
  assert.deepEqual(((p) => [p.five_hour_pct, p.resets_ms, p.week_pct])(planFrom(READ(), HIST, "org-a", NOW, r("five_hour"))), [100, NOW + 9e6, 37]);
  assert.deepEqual(((p) => [p.week_pct, p.resets_ms])(planFrom(READ(), HIST, "org-a", NOW, r("seven_day"))), [100, NOW + 9e6]);
  for (const k of ["seven_day_opus", null]) {
    assert.deepEqual(((p) => [p.week_pct, p.five_hour_pct])(planFrom(READ(), HIST, "org-a", NOW, r(k))), [37, null], String(k));
  }
  assert.equal(planFrom(READ(), HIST, "org-a", NOW + 1e7, r("five_hour")).five_hour_pct, null, "its window reset since: not 100 any more");
});

// ── the real server ──────────────────────────────────────────────────────────────────────────────────────────────────
const FAKE_DOCKER = `#!/usr/bin/env node
const argv = process.argv.slice(2);
if (argv.some((a) => a.includes("memory.current"))) { process.stdout.write("2097152000\\n6442450944\\n"); process.exit(0); }
let input = ""; process.stdin.on("data", (d) => { input += d; });
const at = (v) => argv.indexOf(v);
// TEST CHANGED (DGO-3976): a start always names the office's effort in its envelope — the words alone are logged
const done = () => {
  if (input.startsWith("\\u2063bina-envelope\\u2063")) input = input.slice(input.indexOf("\\n") + 1);
  if (process.env.FAKE_LOG) require("fs").appendFileSync(process.env.FAKE_LOG, JSON.stringify({ argv, input }) + "\\n");
  if (at("new") >= 0) {                            // a new conversation the app started and the limit refused
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: false, code: "usage-limit", id: "local_p2", resets_ms: Number(process.env.FAKE_RESETS),
      kind: "five_hour", error: "the account's usage limit: the app took the message and refused it" }) + "\\n");
  }
  if (at("send") >= 0) {
    process.stdout.write(JSON.stringify({ hand: "free" }) + "\\n");
    return process.stdout.write(JSON.stringify({ ok: false, code: "usage-limit", id: argv[at("send") + 1], resets_ms: Number(process.env.FAKE_RESETS),
      kind: "five_hour", error: "the account's usage limit: the app took the message and refused it until 2026-12-14 19:10 UTC" }) + "\\n");
  }
  process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [], refused: [] }) + "\\n");
};
if (at("send") >= 0 || at("new") >= 0) process.stdin.on("end", done); else done();
`;
const freePort = () => new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });

async function adapter(extra = {}, again = null) {
  // `again`: a door started on the state of one stopped before it (a restart: the line and its outcomes are on disk)
  const root = again ? again.root : fs.mkdtempSync(path.join(os.tmpdir(), "plan-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/acct-1/org-a");
  for (const d of [state, bin, recs, path.join(desk, ".claude", "sessions"), path.join(desk, ".claude", "projects", "p")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(desk, ".config/Claude/config.json"), JSON.stringify({ lastKnownAccountUuid: "acct-1" }));
  const now = again ? again.now : Date.now();
  fs.writeFileSync(path.join(desk, ".config/Claude/plan-usage-history.json"), JSON.stringify({ version: 2, samples: [{ t: now - 600000, org: "org-a", u: { sd: 36 } }] }));
  fs.writeFileSync(path.join(desk, ".bina-claude-usage.json"), JSON.stringify({ read_ms: now - 30000, week_pct: 37, resets_ms: now + 3e8,
                                                                                five_hour: { pct: null, banner_seen: false } }));
  fs.writeFileSync(path.join(recs, "local_p1.json"), JSON.stringify({ sessionId: "local_p1", cliSessionId: "cli-p1", title: "p1", createdAt: now - H, completedTurns: 1 }));
  // the session a refused new conversation made (the app took its message)
  fs.writeFileSync(path.join(recs, "local_p2.json"), JSON.stringify({ sessionId: "local_p2", cliSessionId: "cli-p2", title: "p2", createdAt: now, completedTurns: 0 }));
  fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_p1.json"), JSON.stringify({ hostSessionId: "local_p1", status: "idle", startedAt: now }));
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, ...officeEnv(REPO), BINA_CLAUDE_STATE: state, AGENT_TOKEN_FILE: path.join(state, "api-token"),
    BINA_CLAUDE_DESKTOP_HOME: desk, BINA_CLAUDE_ADAPTER_PORT: String(port), BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off",
    BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop", BINA_CLAUDE_POOL: "0", BINA_CLAUDE_WINDOWS: "0",
    BINA_CLAUDE_LINE_EVERY_MS: "100", FAKE_RESETS: String(now + 5 * H), ...extra } });
  let err = "";
  child.stderr.on("data", (d) => { err += d; });
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); } }
  const call = async (p, body) => {
    const r = await fetch(base + p, { method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
      headers: { authorization: `Bearer ${TOKEN}`, ...(body ? { "content-type": "application/json" } : {}) } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  const gone = new Promise((r) => child.on("exit", r));
  return { call, now, desk, root, log: () => err, stop: () => child.kill("SIGKILL"), stopped: () => { child.kill("SIGKILL"); return gone; } };
}

test("/v1/health carries the plan the app shows", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const p = (await a.call("/v1/health")).json.plan;
  assert.equal(p.week_pct, 37, JSON.stringify(p));
  assert.equal(p.five_hour_pct, null);
  assert.equal(p.five_hour.banner_seen, false);
  assert.ok(p.resets_ms > a.now && p.sampled_ms <= Date.now(), JSON.stringify(p));
});

test("a send the account's limit refused: 402 «usage-limit» with when its window resets — never a status a sender repeats", async (t) => {
  const a = await adapter();
  t.after(a.stop);
  const r = await a.call("/v1/sessions/local_p1/messages", { text: "hi", queue: false });
  // the app TOOK it: the group's relay sends a 429 or a 409 again (three copies, the third reader) — 402 it does not
  assert.equal(r.status, 402, JSON.stringify(r.json) + a.log());
  assert.equal(r.json.code, "usage-limit");
  assert.equal(r.json.resets_ms, a.now + 5 * H);
  assert.equal(r.json.session, "local_p1", "the session that took it, never null");
  assert.equal(r.json.id, "local_p1", "named as a message's answer names its session (עזריה's openApp reads `id`)");
  assert.doesNotMatch(r.json.error, /\n/, "one line");
});

test("a direct start the limit refused: a later message goes to its session, a retry of its own gets its answer — sent once", async (t) => {
  const log = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "plan-log-")), "docker.jsonl");
  const a = await adapter({ FAKE_LOG: log });
  t.after(a.stop);
  const p = await a.call("/v1/sessions", {});
  const first = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi there", queue: false });
  assert.equal(first.status, 402, JSON.stringify(first.json) + a.log());
  assert.equal(first.json.session, "local_p2");
  const again = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi there", queue: false }); // its own, again
  assert.equal(again.status, 402, JSON.stringify(again.json));
  assert.equal(again.json.session, "local_p2");
  // …and its own words in another envelope: the start's answer, never «no-session, start a new one» (the fifth reader)
  const again3 = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi\n  there", queue: false });
  assert.equal(again3.status, 402, JSON.stringify(again3.json));
  const later = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "and then", queue: false });
  assert.notEqual(later.json && later.json.code, "no-session", "the third reader: a known session, never «find the session»");
  assert.equal(later.status, 402, JSON.stringify(later.json) + a.log());
  assert.equal(later.json.session, "local_p2", "it went to the session the start made");
  const calls = fs.readFileSync(log, "utf8").trim().split("\n").map((l) => JSON.parse(l)).filter((c) => c.argv.includes("new") || c.argv.includes("send"));
  assert.equal(calls.filter((c) => c.argv.includes("new")).length, 1, "one start, never a second: " + JSON.stringify(calls));
  assert.deepEqual(calls.filter((c) => c.argv.includes("send")).map((c) => c.argv[c.argv.indexOf("send") + 1]), ["local_p2"],
                   "the later message once, the retry never: " + JSON.stringify(calls.map((c) => [c.argv.includes("new") ? "new" : `send ${c.argv[c.argv.indexOf("send") + 1]}`, String(c.input).slice(0, 80)])));
});

test("after a restart the line's first tick meets a later message of a refused promise: refused, and never a second session", async (t) => {
  // the sixth reader: the line made the promise bare there (its only mark «no-session»), and the next message posted
  // to it started a SECOND session. What a door stopped after the refusal leaves on disk, written as the line writes it:
  const log = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "plan-log-")), "docker.jsonl");
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "plan-")), now = Date.now(), P = "pending-0d5a1c3e-6b7f-4a2d-9e8c-1f2a3b4c5d6e";
  fs.mkdirSync(path.join(root, "state"), { recursive: true });
  fs.writeFileSync(path.join(root, "state", "turn-queue.json"), JSON.stringify({ v: 1, kept: {}, owner: {},
    items: [{ qid: "q-later", kind: "new", target: P, text: "and then", at: now - 5000 }],              // a later message, waiting
    failed: [{ target: P, qid: "direct", code: "usage-limit", maybe: true, at: now - 6000, typed: "hi there" }] }));   // its start's end
  const a = await adapter({ FAKE_LOG: log }, { root, now });
  t.after(a.stop);
  await sleep(1500);                                                // the line's first ticks — before any request names it
  const next = await a.call(`/v1/sessions/${P}/messages`, { text: "something else", queue: false });
  assert.notEqual(next.status, 202, "never started: " + JSON.stringify(next.json) + a.log());
  const retry = await a.call(`/v1/sessions/${P}/messages`, { text: "hi there", queue: false });
  assert.equal(retry.status, 402, "its own words: the start's answer, " + JSON.stringify(retry.json));
  const read = (await a.call(`/v1/sessions/${P}`)).json;
  assert.equal(read.failed, "usage-limit", "the promise's own end, never the later message's «no-session»: " + JSON.stringify(read));
  const typed = fs.existsSync(log) ? fs.readFileSync(log, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l))
    .filter((c) => c.argv.includes("new") || c.argv.includes("send")) : [];
  assert.deepEqual(typed, [], "nothing typed, no session started");
});

test("a start the LINE made and the limit refused: what waited for it goes to its session once, its own never twice — after a restart too", async (t) => {
  const log = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "plan-log-")), "docker.jsonl");
  const env = { FAKE_LOG: log, BINA_CLAUDE_MAX_TURNS: "1" };
  const a = await adapter(env);
  t.after(a.stop);
  const live = (status) => fs.writeFileSync(path.join(a.desk, ".claude", "sessions", "local_p1.json"),
                                            JSON.stringify({ hostSessionId: "local_p1", status, startedAt: Date.now() }));
  const calls = () => (fs.existsSync(log) ? fs.readFileSync(log, "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l)) : [])
    .filter((c) => c.argv.includes("new") || c.argv.includes("send"))
    .map((c) => [c.argv.includes("new") ? "new" : `send ${c.argv[c.argv.indexOf("send") + 1]}`, String(c.input).trim()]);
  live("busy");                                                     // at the cap: the promise's messages wait in the line
  const p = await a.call("/v1/sessions", {});
  const first = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi there" });
  assert.equal(first.json && first.json.queued, true, JSON.stringify(first.json) + a.log());
  // its own words sent again in another envelope (as files sent again, with new receipts): the line keeps it apart
  const retry = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi  there" });
  assert.equal(retry.json && retry.json.queued, true, JSON.stringify(retry.json));
  assert.notEqual(retry.json.qid, first.json.qid, "two items in the line: the case the fifth reader named");
  const behind = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "and then" });   // a later message, waiting too
  const behindAgain = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "and then" }); // …sent again: the same item
  assert.equal(behindAgain.json.qid, behind.json.qid, JSON.stringify(behindAgain.json));
  live("idle");                                                     // the turn ends: the line starts it, the limit refuses it
  let read = null;
  for (let i = 0; i < 100 && !(read && read.failed && calls().length >= 2 && !(read.queue > 0) && !read.queued); i++) {
    await sleep(100); read = (await a.call(`/v1/sessions/${p.json.id}`)).json;
  }
  await sleep(500);                                                 // the line's ticks after the last item, had it any
  assert.equal(read.failed, "usage-limit", JSON.stringify(read) + a.log());
  assert.equal(read.session, "local_p2", "the session the app made of it, named in the promise's read");
  const again = await a.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi there" });           // its own, again
  assert.equal(again.status, 402, "the start's own answer, never a status a sender repeats: " + JSON.stringify(again.json));
  assert.equal(again.json.session, "local_p2");
  assert.deepEqual(calls(), [["new", "hi there"], ["send local_p2", "and then"]],
                   "one start; the later message typed once into its session; its own words never twice, in no envelope");

  await a.stopped();                                                // the door restarts: its promises are read from the line
  const b = await adapter(env, a);
  t.after(b.stop);
  const read2 = (await b.call(`/v1/sessions/${p.json.id}`)).json;
  assert.equal(read2.failed, "usage-limit", JSON.stringify(read2) + b.log());
  const again2 = await b.call(`/v1/sessions/${p.json.id}/messages`, { text: "hi there" });
  assert.equal(again2.status, 402, "after a restart: still the start's answer, " + JSON.stringify(again2.json));
  // the session was in its 402, never kept: after a restart a later message is «no-session», nothing typed (never a guess)
  const later = await b.call(`/v1/sessions/${p.json.id}/messages`, { text: "one more", queue: false });
  assert.equal(later.json && later.json.code, "no-session", JSON.stringify(later.json));
  assert.deepEqual(calls(), [["new", "hi there"], ["send local_p2", "and then"]], "nothing typed after the restart");
});
