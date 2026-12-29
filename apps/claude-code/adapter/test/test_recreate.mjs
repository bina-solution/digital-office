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
