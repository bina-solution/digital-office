// LIVE WORDS (DGO-3349): the app writes an answer's words into its window only when their block is complete, and its
// transcript within 60 ms of the window (measured on the Dell 2026-12-14) — so the first words are read the moment they
// land. A follower of a session whose turn runs gets an answer the transcript just took within ~FOLLOW_MS, not on the
// next one-second round. The real server, a fake app home, a follower on /events; nothing is driven.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import http from "node:http";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { officeEnv, up } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const REPO = path.resolve(HERE, "..", "..", "..", "..");
const TOKEN = "t".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const FAKE_DOCKER = `#!/usr/bin/env node
process.stdout.write(JSON.stringify({ ok: true, dead: [], ended: [] }) + "\\n");
`;
let n = 0;
const at = () => new Date().toISOString();
const said = (text) => JSON.stringify({ type: "user", uuid: `u${n++}`, timestamp: at(), message: { role: "user", content: text } });
const answer = (text) => JSON.stringify({ type: "assistant", uuid: `a${n++}`, timestamp: at(),
  message: { id: `m${n}`, role: "assistant", model: "claude-opus-5-5", content: [{ type: "text", text }] } });

function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

test("an answer the transcript took reaches a follower of a running turn within a few hundred ms", async (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "follow-")), state = path.join(root, "state"), desk = path.join(root, "desk"), bin = path.join(root, "bin");
  const recs = path.join(desk, ".config/Claude/claude-code-sessions/x/y"), projects = path.join(desk, ".claude/projects/p");
  for (const d of [state, bin, recs, projects, path.join(desk, ".claude", "sessions")]) fs.mkdirSync(d, { recursive: true });
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  fs.writeFileSync(path.join(recs, "local_f.json"), JSON.stringify({ sessionId: "local_f", cliSessionId: "cli-f", title: "f", createdAt: Date.now() }));
  const tx = path.join(projects, "cli-f.jsonl");
  fs.writeFileSync(tx, said("start") + "\n");                       // a turn is open
  fs.writeFileSync(path.join(desk, ".claude", "sessions", "local_f.json"), JSON.stringify({ hostSessionId: "local_f", status: "busy", startedAt: Date.now() }));
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, ...officeEnv(REPO), BINA_CLAUDE_STATE: state,
    AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: desk, BINA_CLAUDE_ADAPTER_PORT: String(port),
    BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off", BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_POOL: "0",
    BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop" } });
  t.after(() => child.kill("SIGKILL"));
  await up(`http://127.0.0.1:${port}`);
  const got = [];
  const req = http.get({ host: "127.0.0.1", port, path: "/v1/sessions/local_f/events?since=-1", headers: { authorization: `Bearer ${TOKEN}` } }, (res) => {
    let buf = "";
    res.on("data", (d) => {
      buf += d;
      for (let i; (i = buf.indexOf("\n\n")) >= 0;) {
        const block = buf.slice(0, i); buf = buf.slice(i + 2);
        if (/^event: assistant$/m.test(block)) got.push({ at: Date.now(), text: (block.match(/"text":"([^"]*)"/) || [])[1] });
      }
    });
  });
  t.after(() => req.destroy());
  await sleep(1500);
  const lags = [], own = [];      // own: what any answer of this server took at the same moment, whatever it says
  for (let k = 0; k < 12; k++) {
    const before = got.length, t0 = Date.now();
    const plain = fetch(`http://127.0.0.1:${port}/healthz`).then((r) => r.text()).then(() => Date.now() - t0);
    fs.appendFileSync(tx, answer(`words ${k}`) + "\n");
    while (got.length === before && Date.now() - t0 < 60000) await sleep(10);
    assert.ok(got.length > before, `answer ${k} reached the follower`);
    lags.push(got[got.length - 1].at - t0);
    own.push(await plain);
    await sleep(700 + k * 97);                                        // not in step with any round
  }
  // THE LINE BETWEEN COMMANDS (DGO-4537): the model's progress update comes inside a thinking block and is words to the
  // person; reasoning shown with its text (display «summarized») is not, and never reaches them as such
  const thought = (text, display) => JSON.stringify({ type: "assistant", uuid: `a${n++}`, timestamp: at(), thinkingDisplay: display,
    message: { id: `m${n}`, role: "assistant", model: "claude-opus-5-6", content: [{ type: "thinking", thinking: text }] } });
  const had = got.length;
  fs.appendFileSync(tx, [thought("", "updates"), thought("private", "summarized"), thought("found it", "updates")].join("\n") + "\n");
  for (let i = 0; i < 300 && got.length === had; i++) await sleep(10);
  await sleep(300);
  assert.deepEqual(got.slice(had).map((x) => x.text), ["found it"]);
  // once a second (before DGO-3349) gives 0–1000 ms: ten of twelve under 300 by chance is under 0.1%, as all eight under
  // 400 was. A busy machine is not a slow follower (1,476 ms in qa's runner, the HP at load 100): each has beside its
  // 300 ms three times what the same server took, at that moment, to answer anything — a few ms where nothing waits
  assert.ok(lags.filter((ms, k) => ms < 300 + 3 * own[k]).length >= 10,
    `ten of twelve within 300 ms of the transcript (FOLLOW_MS 150), beyond the server's own time: ${lags.map((ms, k) => `${ms} (own ${own[k]})`).join(", ")} ms`);
});
