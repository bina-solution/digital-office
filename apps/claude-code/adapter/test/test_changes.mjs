// DGO-4612: what each turn of a Claude conversation changed in files, one file's difference, and the undo.
// Run: node apps/claude-code/adapter/test/test_changes.mjs
// Against a stand-in CLI that does with the PreToolUse and PostToolUse hooks of its --settings what the real 2.1.355 does: it
// asks the first and waits for the answer, writes the file, and asks the second. REAL=1 runs the same turn on the CLI itself.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { after, test } from "node:test";
import { createChanges } from "../changes.mjs";
import { createHub } from "../claude.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url)), REAL = process.env.REAL === "1";
const d = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "changes-test-"))), office = path.join(d, "office");
for (const s of ["state", "conf", "office"]) fs.mkdirSync(path.join(d, s));
const FAKE = path.join(d, "claude.mjs");
// a message is a JSON list of writes: [tool, file, text]; text null: the tool was refused, nothing is written; "wait": the turn stays at work
fs.writeFileSync(FAKE, `#!/usr/bin/env node
import fs from "node:fs"; import readline from "node:readline";
const argv = process.argv.slice(2), flag = (n) => argv[argv.indexOf(n) + 1];
if (argv[0] === "--version") { console.log("2.1.355 (Claude Code)"); process.exit(0); }
if (argv[0] !== "-p") { console.log(JSON.stringify({ loggedIn: true, authMethod: "claude.ai" })); process.exit(0); }
const out = (o) => process.stdout.write(JSON.stringify(o) + "\\n"), sid = flag("--session-id"), hooks = JSON.parse(flag("--settings")).hooks;
const ask = async (on, name, more) => { for (const h of hooks[on] || []) if (new RegExp("^(?:" + h.matcher + ")$").test(name)) await (await fetch(h.hooks[0].url, { method: "POST", body: JSON.stringify({ session_id: sid, cwd: process.cwd(), hook_event_name: on, tool_name: name, ...more }) })).text(); };
readline.createInterface({ input: process.stdin }).on("line", async (l) => {
  const m = JSON.parse(l);
  if (m.type === "control_request") return out({ type: "control_response", response: { subtype: "success", request_id: m.request_id, response: {} } });
  out({ type: "system", subtype: "init", session_id: sid, model: "claude-opus-5-6" });
  out({ type: "user", message: m.message, parent_tool_use_id: null, uuid: m.uuid, isReplay: true });
  for (const s of JSON.parse(m.message.content)) {
    if (s === "wait") return;
    const [name, file, text] = s, more = { tool_use_id: "t" + Math.random(), tool_input: { file_path: file } };
    await ask("PreToolUse", name, more);
    if (text === null) continue;
    fs.writeFileSync(file, text);
    await ask("PostToolUse", name, more);
  }
  out({ type: "result", subtype: "success", is_error: false, result: "done" });
});
`);
fs.chmodSync(FAKE, 0o755);

// the app itself, by its own door
const freePort = () => new Promise((r) => { const s = http.createServer().listen(0, "127.0.0.1", () => { const { port } = s.address(); s.close(() => r(port)); }); });
const [port, screen] = [await freePort(), await freePort()];
fs.writeFileSync(path.join(d, "state", "api-token"), "test-token");
const app = spawn(process.execPath, [path.join(HERE, "..", "server.mjs")], { stdio: ["ignore", "inherit", "pipe"], env: { ...process.env,
  CLAUDE_CODE_AGENT_PORT_IN: String(port), CLAUDE_CODE_SCREEN_PORT: String(screen), CLAUDE_CODE_STATE: path.join(d, "state"), AGENT_TOKEN_FILE: path.join(d, "state", "api-token"),
  CLAUDE_CODE_NOTIFY_URL: "http://127.0.0.1:9/", BBOX_REPO_HOST: office, ...(REAL ? {} : { CLAUDE_BIN: FAKE, CLAUDE_CONFIG_DIR: path.join(d, "conf"), HOME: d }) } });
let said = ""; app.stderr.on("data", (x) => { said += x; });
after(() => { app.kill("SIGKILL"); fs.rmSync(d, { recursive: true, force: true }); });
const door = async (method, p, body) => {
  const r = await fetch(`http://127.0.0.1:${port}/v1/sessions${p}`, { method, headers: { authorization: "Bearer REDACTED", "content-type": "application/json" }, body: body && JSON.stringify(body) });
  return { status: r.status, ...(await r.json()) };
};
const until = async (what, f) => { for (let i = 0; i < 1200; i++) { const v = await Promise.resolve(f()).catch(() => null); if (v) return v; await new Promise((r) => setTimeout(r, 100)); } throw new Error(`never: ${what}\n${said}`); };
await until("the door opens", async () => (await fetch(`http://127.0.0.1:${port}/healthz`)).ok);

const at = (n) => path.join(office, n), read = (n) => (fs.existsSync(at(n)) ? fs.readFileSync(at(n), "utf8") : null);
const ended = async (id, n) => until(`turn ${n} ends`, async () => (await door("GET", `/${id}/messages?limit=500`)).events.filter((e) => e.type === "turn.end").length >= n)
  .then(async () => assert.deepEqual((await door("GET", `/${id}/messages?limit=500`)).events.filter((e) => e.type === "turn.end" && !e.ok), [], said));
const open = async (steps, model) => { const r = await door("POST", "", { text: typeof steps === "string" ? steps : JSON.stringify(steps), lane: "owner", ...(model ? { model } : {}) }); assert.ok(r.id, JSON.stringify(r)); return r.id; };

test("the store is the one of Azaria's conversations, to the letter", () => {
  const own = fs.readFileSync(path.join(HERE, "..", "changes-store.mjs"), "utf8"), hers = path.join(HERE, "../../../azaria/plugins/turn-undo/lib/store.js");
  if (!fs.existsSync(hers)) return;                                // inside the image there is no checkout beside it
  assert.equal(own.slice(own.indexOf("\n") + 1), fs.readFileSync(hers, "utf8"));
});

if (REAL) test("the CLI itself: a turn is recorded, and goes back", async () => {
  fs.writeFileSync(at("a.txt"), "one\n");
  const id = await open("Read a.txt, then with the Edit tool replace «one» with «two» in it. Then with the Write tool create b.txt holding «new». Use no shell command. Then say done.", "haiku");
  await ended(id, 1);
  assert.equal(read("a.txt"), "two\n");
  const { turns } = await door("GET", `/${id}/changes`);
  console.log(JSON.stringify(turns), said.slice(-600));
  assert.deepEqual(turns[0].files.map((f) => [path.basename(f.file), f.change, f.state]).sort(), [["a.txt", "changed", "done"], ["b.txt", "added", "done"]]);
  const back = await door("POST", `/${id}/undo`, { turn: turns[0].turn });
  assert.equal(back.files.length, 2);
  assert.deepEqual([read("a.txt"), read("b.txt")], ["one\n", null]);
}); else {
  test("a turn's changes are listed, read, taken back and brought again", async () => {
    fs.writeFileSync(at("a.txt"), "one\n"); fs.writeFileSync(at("c.txt"), "still\n");
    const id = await open([["Edit", at("a.txt"), "two\n"], ["Write", at("b.txt"), "new\n"], ["Edit", at("a.txt"), "three\n"], ["Edit", at("c.txt"), null], ["Bash", at("d.txt"), "by a command\n"]]);
    await ended(id, 1);
    const { turns } = await door("GET", `/${id}/changes`);
    assert.equal(turns.length, 1);
    assert.deepEqual(turns[0].files, [{ file: at("a.txt"), change: "changed", state: "done" }, { file: at("b.txt"), change: "added", state: "done" }]);
    const q = (file) => door("GET", `/${id}/changes?${new URLSearchParams({ turn: turns[0].turn, file })}`);
    assert.match((await q(at("a.txt"))).diff, /^-one\n\+three$/m);
    assert.deepEqual([(await q(at("c.txt"))).status, (await q("/etc/passwd")).status], [404, 404]);
    assert.equal((await door("POST", `/${id}/undo`, { turn: turns[0].turn })).files.length, 2);
    assert.deepEqual([read("a.txt"), read("b.txt"), read("d.txt")], ["one\n", null, "by a command\n"]);
    assert.ok((await door("GET", `/${id}/changes`)).turns[0].files.every((f) => f.state === "undone"));
    assert.equal((await door("POST", `/${id}/undo`, { turn: turns[0].turn, redo: true })).files.length, 2);
    assert.deepEqual([read("a.txt"), read("b.txt")], ["three\n", "new\n"]);
  });

  test("each turn has its own record, and a file somebody wrote to since is not written over", async () => {
    fs.writeFileSync(at("e.txt"), "0"); fs.writeFileSync(at("f.txt"), "0");
    const id = await open([["Write", at("e.txt"), "1"], ["Write", at("f.txt"), "1"]]);
    await ended(id, 1);
    await door("POST", `/${id}/messages`, { text: JSON.stringify([["Write", at("e.txt"), "2"]]) });
    await ended(id, 2);
    const { turns } = await door("GET", `/${id}/changes`);
    assert.deepEqual(turns.map((t) => t.files.length), [1, 2]);
    const older = await door("POST", `/${id}/undo`, { turn: turns[1].turn });
    assert.deepEqual([older.files, older.blocked], [[], [{ file: at("e.txt"), why: "changed-since" }]]);
    fs.writeFileSync(at("e.txt"), "another conversation's");
    assert.equal((await door("POST", `/${id}/undo`, { turn: turns[0].turn })).blocked[0].why, "changed-since");
    assert.deepEqual([read("e.txt"), read("f.txt")], ["another conversation's", "1"]);
  });

  test("a write the CLI did not wait for is listed, and is not taken back on a copy that may be of the file already written", async () => {
    const own = createChanges({ home: path.join(d, "late"), office }), uuid = "0198aaaa-0000-7000-8000-000000000009", input = { tool_use_id: "t", tool_input: { file_path: at("i.txt") } };
    fs.writeFileSync(at("i.txt"), "between");
    await own.tool(uuid, 1, { ...input, hook_event_name: "PreToolUse" }, () => true);
    fs.writeFileSync(at("i.txt"), "after");
    await own.tool(uuid, 1, { ...input, hook_event_name: "PostToolUse" });
    assert.equal(own.turns(uuid)[0].files[0].state, "mixed");
    assert.equal((await own.undo(uuid, { turn: 1 })).blocked[0].why, "mixed");
    assert.equal(read("i.txt"), "after");
  });

  test("the record is told when the CLI stopped waiting, from the hook's own socket", async () => {
    for (const s of ["hub", "hubconf"]) fs.mkdirSync(path.join(d, s));
    const hub = createHub({ bin: FAKE, env: { ...process.env, CLAUDE_CONFIG_DIR: path.join(d, "hubconf") }, office, configDir: path.join(d, "hubconf"), stateDir: path.join(d, "hub"), ticks: false });
    await hub.between.ready;
    const { url } = JSON.parse(hub.between.settings("u")).hooks.PreToolUse[0].hooks[0], seen = [];
    let begun; const came = new Promise((r) => { begun = r; });
    let go; const held = new Promise((r) => { go = r; });
    hub.changes.tool = async (uuid, turn, input, gone) => { if (input.wait) { begun(); await held; await new Promise((r) => setTimeout(r, 200)); } seen.push(gone()); };
    const stop = new AbortController(), left = fetch(url, { method: "POST", body: '{"wait":true}', signal: stop.signal }).catch(() => {});
    await came; stop.abort(); await left; go();
    await until("the late one is seen", () => seen.length === 1);
    assert.equal((await fetch(url, { method: "POST", body: "{}" })).status, 200);
    assert.deepEqual(seen, [true, false]);
    hub.shutdown(); hub.between.close();
  });

  test("a conversation at work is not undone under itself, and a bad request is said", async () => {
    const id = await open([["Write", at("g.txt"), "1"], "wait"]);
    const turn = await until("the write is recorded", async () => (await door("GET", `/${id}/changes`)).turns[0]?.turn);
    const r = await door("POST", `/${id}/undo`, { turn });
    assert.deepEqual([r.status, r.code, read("g.txt")], [409, "undo/running", "1"]);
    assert.equal((await door("POST", `/${id}/undo`, { turn: "last" })).status, 400);
  });

  test("two conversations on one file at once: neither takes the other's words for its own", async () => {
    fs.writeFileSync(at("h.txt"), "0");
    const one = await open([["Write", at("h.txt"), "1"]]);
    await ended(one, 1);
    const two = await open([["Write", at("h.txt"), "2"]]);
    await ended(two, 1);
    const turn = async (id) => (await door("GET", `/${id}/changes`)).turns[0].turn;
    assert.equal((await door("POST", `/${one}/undo`, { turn: await turn(one) })).blocked[0].why, "changed-since");
    assert.equal((await door("POST", `/${two}/undo`, { turn: await turn(two) })).files.length, 1);
    assert.equal(read("h.txt"), "1");
  });
}
