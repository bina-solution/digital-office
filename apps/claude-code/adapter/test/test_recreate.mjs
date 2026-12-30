// test_recreate.mjs — `cli.mjs keep` and `resume`: whom a restart cut is told once to go on (DGO-2907). A local server
// stands in for the adapter. node --test adapter/test/test_recreate.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";

const CLI = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "cli.mjs");

test("keep names who runs; resume waits for the sign-in and tells each once; a session that fails is said", async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "recreate-")), told = [];
  fs.writeFileSync(path.join(d, "api-token"), "t0ken"); fs.writeFileSync(path.join(d, "sessions.json"), "{}");
  let asks = 0, inside = true;
  const srv = http.createServer((req, res) => {
    const say = (status, b) => { res.writeHead(status, { "content-type": "application/json" }); res.end(JSON.stringify(b)); };
    if (req.url === "/v1/health") return say(200, { login: { logged_in: inside && ++asks > 1 } });
    if (req.headers.authorization !== "Bearer t0ken") return say(401, {});
    if (req.method === "GET" && req.url.startsWith("/v1/sessions/l/messages")) return say(200, { events: [{ type: "user", text: "old", queued: true }, { type: "turn.start" }, { type: "user", text: "תבדוק את הגיבוי", queued: true }] });
    if (req.method === "GET") return say(200, { sessions: [{ id: "a", running: true }, { id: "b", running: false }, { id: "c", running: true, queue: 2 }, { id: "l", running: true, line: 1 }, { id: "q", running: false, queue: 1 }] });
    let b = ""; req.on("data", (c) => { b += c; }); req.on("end", () => { told.push([req.url, JSON.parse(b).text]); say(req.url.includes("/c/") ? 500 : 202, {}); });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  const port = String(srv.address().port);
  const run = (...a) => new Promise((r) => execFile(process.execPath, [CLI, ...a], { env: { ...process.env, CLAUDE_CODE_AGENT_PORT_IN: port, CLAUDE_CODE_STATE: d, AGENT_TOKEN_FILE: path.join(d, "api-token") } },
    (e, out, err) => r({ rc: e ? e.code : 0, said: out + err })));
  try {
    assert.match((await run("resume")).said, /nothing to resume/);
    const kept = await run("keep");
    assert.equal(kept.rc, 0, kept.said);
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(d, "recreate", "at-work.json"), "utf8")), [{ id: "a", lost: 0 }, { id: "c", lost: 2 }, { id: "l", lost: 0, texts: ["תבדוק את הגיבוי"] }, { id: "q", lost: 1 }]);
    inside = false;
    assert.equal((await run("resume", "1")).rc, 1, "signed out: nobody told, and the list stays");
    assert.equal(told.length, 0);
    inside = true;
    const r = await run("resume", "20");
    assert.equal(r.rc, 1); assert.match(r.said, /resumed 3 of 4.*no answer from: c/);
    assert.deepEqual(told.map((x) => x[0]), ["a", "c", "l", "q"].map((x) => `/v1/sessions/${x}/messages`));
    assert.match(told[0][1], /נקטע.*המשך מאותה נקודה\.$/);
    assert.match(told[1][1], /2 הודעות .*לא נקלטו/);
    assert.equal(told[2][1], "תבדוק את הגיבוי", "one that waited in line gets its own words again");
    assert.match((await run("resume")).said, /nothing to resume/, "told once");
    srv.close();
    srv.closeAllConnections();
    const down = await run("keep");
    assert.equal(down.rc, 0, "no adapter listens: nothing to cut, and its repair is not refused"); assert.match(down.said, /is down/);
  } finally { srv.close(); }
});

// msg 9088, 2026-12-28: `keep` at 16:45, the cut at 17:19 — an image was built in between, and a session opened at 16:52
// was cut and never told (DGO-4618)
test("the list is taken again at the cut: one opened after `keep` is on it, one that ended is not; no recreate, no list", async () => {
  const { createHub } = await import("../claude.mjs");
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "recreate-cut-")), dir = (n) => { fs.mkdirSync(path.join(d, n)); return path.join(d, n); };
  const FAKE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fake-claude.mjs"), state = dir("state");
  fs.chmodSync(FAKE, 0o755);
  const hub = createHub({ bin: FAKE, env: { ...process.env, FAKE_CLAUDE_DIR: dir("fake"), CLAUDE_CONFIG_DIR: dir("conf") }, office: dir("office"), configDir: path.join(d, "conf"),
    stateDir: state, signin: { known: () => ({ known: true, logged_in: true }), markOut: () => {} }, ticks: false, maxTurns: 1 });
  const list = path.join(state, "recreate", "at-work.json"), procs = [];
  try {
    const works = (await hub.create({ text: "slow work", lane: "worker" }))[1].id, waits = (await hub.create({ text: "the words that wait", lane: "worker" }))[1].id;
    const all = hub.all(); procs.push(...all.map((s) => s.proc).filter(Boolean));
    hub.shutdown();
    assert.equal(fs.existsSync(list), false, "a plain stop leaves no list: nobody is told of a recreate that was not");
    hub.stopped = false;
    fs.mkdirSync(path.dirname(list)); fs.writeFileSync(list, JSON.stringify([{ id: "local_ended-since", lost: 0 }]));
    const later = new Date(Date.now() + 1000); fs.utimesSync(list, later, later);     // the disk's clock may trail this one by a tick
    hub.shutdown();
    assert.deepEqual(JSON.parse(fs.readFileSync(list, "utf8")), [{ id: works, lost: 0 }, { id: waits, lost: 0, texts: ["the words that wait"] }]);
    const taken = fs.readFileSync(list, "utf8");
    hub.all().find((s) => s.id === works).running = false;
    hub.shutdown();
    assert.equal(fs.readFileSync(list, "utf8"), taken, "a second signal, its turns gone by then, takes nothing off it");
    fs.utimesSync(list, 1, 1); hub.stopped = false; hub.shutdown();
    assert.equal(fs.readFileSync(list, "utf8"), taken, "a list from before this process is owed to others: left as it is");
  } finally { for (const p of procs) p.kill("SIGKILL"); fs.rmSync(d, { recursive: true, force: true }); }
});
