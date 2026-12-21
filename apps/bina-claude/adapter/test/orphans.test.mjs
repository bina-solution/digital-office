// Whose uncommitted work nobody carries (writes.mjs + server.mjs `/v1/orphans`, DGO-3671). Measured on the HP
// 2026-12-18 (DGO-3642): after the account switch at 00:13Z the sessions of the old account left every door, each with
// files changed in the checkout and not committed, and the desk found them only by searching the transcripts by hand.
// The index reads each transcript's file writes (Edit, Write, MultiEdit, NotebookEdit; a subagent's are its session's),
// never the app's request-shape lines that name those tools; it reads on from where it stopped, across a restart too.
// The answer names each changed file whose last writer this door no longer holds, with that session's id from whichever
// account's record names it, its title and its item — the item from its brief, never from the app's reminders.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import net from "node:net";
import { spawn, execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { cliOf, changedOf, createWrites, everyRecord, itemOf, LATER_MS, orphansOf, writesOf } from "../writes.mjs";
import { officeEnv } from "./office.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SERVER = path.join(HERE, "..", "server.mjs");
const TOKEN = "t".repeat(40);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "orphans-"));
const T = Date.parse("2026-12-18T00:10:00Z");

const iso = (ms) => new Date(ms).toISOString();
const wrote = (name, file, at, extra = "") => JSON.stringify({ parentUuid: "p", type: "assistant", timestamp: iso(at), message: {
  role: "assistant", content: [{ type: "text", text: "on it" }, { type: "tool_use", id: "t1", name, input: { file_path: file, content: "x" + extra } }] } });
const said = (text) => JSON.stringify({ parentUuid: "p", type: "user", message: { role: "user", content: text } });
const result = (text) => JSON.stringify({ type: "user", message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t1", content: text }] } });
// the app's own line, one per request: it names every tool's schema
const shape = JSON.stringify({ type: "api-request-shape", sessionId: "s", timestamp: iso(T), shape: { tools: [
  { name: "Write", input_schema: { properties: { file_path: { type: "string" } } } }, { type: "tool_use", name: "Edit" }] } });
const REMINDER = "<system-reminder>\nContents of AGENTS.md: … (DGO-2758, the owner's msg 2696) …\n</system-reminder>";

test("writesOf: an answer's Edit, Write, MultiEdit and NotebookEdit — never the request shape that names them", () => {
  assert.deepEqual(writesOf(wrote("Edit", "/repo/a.txt", T)), [{ file: "/repo/a.txt", at: T }]);
  assert.deepEqual(writesOf(wrote("Write", "/repo/./b/../b.txt", T)), [{ file: "/repo/b.txt", at: T }]);
  assert.deepEqual(writesOf(wrote("Read", "/repo/a.txt", T)), [], "a read writes nothing");
  assert.deepEqual(writesOf(wrote("Edit", "relative.txt", T)), [], "only an absolute path names a file");
  assert.deepEqual(writesOf(shape), [], "the request shape is the tools' schema, no write");
  const nb = JSON.stringify({ type: "assistant", timestamp: iso(T), message: { content: [
    { type: "tool_use", name: "NotebookEdit", input: { notebook_path: "/repo/n.ipynb" } }] } });
  assert.deepEqual(writesOf(nb), [{ file: "/repo/n.ipynb", at: T }]);
});

test("itemOf: the brief's item — never one the app's reminders name, nor UTF-8", () => {
  assert.equal(itemOf(`${REMINDER}\n<pasted_content>\n2. DGO-3671 — \`dgo agent orphans\`</pasted_content>`), "DGO-3671");
  assert.equal(itemOf(REMINDER), null);
  assert.equal(itemOf("UTF-8 text, SHA-256, then EXX-124 and EXF-12"), "EXX-124");
  assert.equal(itemOf("nothing here"), null);
});

test("changedOf: git's -z status — a rename's new path only, untracked files too", () => {
  assert.deepEqual(changedOf(" M a.txt\0R  new.txt\0old.txt\0?? c.txt\0 D gone.txt\0"),
    [{ path: "a.txt", status: "M" }, { path: "new.txt", status: "R" }, { path: "c.txt", status: "??" }, { path: "gone.txt", status: "D" }]);
  assert.deepEqual(changedOf(" R moved.txt\0was.txt\0 M z.txt\0"), [{ path: "moved.txt", status: "R" }, { path: "z.txt", status: "M" }],
    "a rename in the worktree (an intent-to-add file moved): its old path is no entry of its own (the second reader)");
});

// a desk of two accounts: OLD (switched out — its sessions left the door) and NEW (signed in)
function desk(repo) {
  const d = tmp(), proj = path.join(d, ".claude/projects/p");
  fs.mkdirSync(path.join(proj, "cli-old", "subagents"), { recursive: true });
  for (const [acct, id, cli, title] of [["acct-old", "local_old", "cli-old", "orphans worker"],
                                         ["acct-new", "local_new", "cli-new", "DGO-3670 the line"]]) {
    const dir = path.join(d, ".config/Claude/claude-code-sessions", acct, "org");
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, `${id}.json`), JSON.stringify({ sessionId: id, cliSessionId: cli, title, createdAt: T }));
  }
  fs.writeFileSync(path.join(d, ".config/Claude/config.json"), JSON.stringify({ lastKnownAccountUuid: "acct-new" }));
  fs.writeFileSync(path.join(proj, "cli-old.jsonl"), [shape, said(`${REMINDER}\n<pasted_content>DGO-3671: dgo agent orphans</pasted_content>`),
    wrote("Edit", `${repo}/a.txt`, T), result("ok"), wrote("Write", `${repo}/b.txt`, T + 1000),
    wrote("Edit", `${repo}/e.txt`, T + 3000), wrote("Write", `${repo}/f.txt`, T + 4000)].join("\n") + "\n");
  fs.writeFileSync(path.join(proj, "cli-old", "subagents", "agent-1.jsonl"), wrote("Write", `${repo}/c.txt`, T + 2000) + "\n");
  fs.writeFileSync(path.join(proj, "cli-new.jsonl"), [said("DGO-3670: the line"), wrote("Edit", `${repo}/b.txt`, T + 60000)].join("\n") + "\n");
  return d;
}
const listOf = (d) => () => [...fs.globSync(path.join(d, ".claude/projects/*/*.jsonl")), ...fs.globSync(path.join(d, ".claude/projects/*/*/subagents/*.jsonl"))];

test("the index: the last writer of each file, a subagent's as its session's, read on across a restart", () => {
  const d = desk("/repo"), file = path.join(tmp(), "writes.json");
  const w = createWrites({ file, list: listOf(d), now: () => T + 120000, chunk: 64 });   // small reads: lines cut across them
  assert.equal(w.pump(), true, "read to the end");
  assert.deepEqual([w.last("/repo/a.txt"), w.last("/repo/b.txt"), w.last("/repo/c.txt")],
    [{ cli: "cli-old", at: T }, { cli: "cli-new", at: T + 60000 }, { cli: "cli-old", at: T + 2000 }], "b.txt: its last writer");
  assert.deepEqual([w.item("cli-old"), w.item("cli-new")], ["DGO-3671", "DGO-3670"]);
  assert.equal(cliOf(path.join(d, ".claude/projects/p/cli-old/subagents/agent-1.jsonl")), "cli-old");
  fs.appendFileSync(path.join(d, ".claude/projects/p/cli-old.jsonl"), wrote("Edit", "/repo/a.txt", T + 90000) + "\n");
  const again = createWrites({ file, list: listOf(d), now: () => T + 120000 });          // a restart: from the disk
  assert.equal(again.pump(10), false, "a budget of 10 bytes: not yet");
  assert.deepEqual(again.last("/repo/b.txt"), { cli: "cli-new", at: T + 60000 }, "what was read is kept");
  again.pump();
  assert.deepEqual(again.last("/repo/a.txt"), { cli: "cli-old", at: T + 90000 }, "only the new line was read");
  const old = createWrites({ file: path.join(tmp(), "w.json"), list: listOf(d), now: () => T + 30 * 86400000, days: 7 });
  old.pump();
  assert.equal(old.read(), 0, "a transcript last written more than `days` ago is not read");
});

test("the index: a read that ends inside a character keeps its offset at the line's start, and a restart reads it", () => {
  const d = tmp(), proj = path.join(d, ".claude/projects/p"), file = path.join(tmp(), "writes.json");
  fs.mkdirSync(proj, { recursive: true });
  const t = path.join(proj, "cli-he.jsonl"), text = [said("DGO-3671"), wrote("Write", "/repo/שלום.txt", T)].join("\n") + "\n";
  fs.writeFileSync(t, text);
  const cut = Buffer.from(text).indexOf(Buffer.from("ש")) + 1;                          // one byte into «ש»
  const list = () => [t];
  const first = createWrites({ file, list, now: () => T + 120000, chunk: 7 });
  assert.equal(first.pump(cut), false, "stopped inside the character");
  const again = createWrites({ file, list, now: () => T + 120000 });                    // a restart: from the disk
  again.pump();
  assert.deepEqual(again.last("/repo/שלום.txt"), { cli: "cli-he", at: T }, "the line read whole after the restart");
});

test("orphansOf: a file whose writer this door no longer holds, with its session of any account and its item", () => {
  const d = desk("/repo"), w = createWrites({ file: path.join(tmp(), "w.json"), list: listOf(d), now: () => T + 120000 });
  w.pump();
  const all = everyRecord(d);
  assert.deepEqual(all.get("cli-old"), { id: "local_old", title: "orphans worker", account: "acct-old" });
  const mtimes = { "a.txt": T + 1500, "c.txt": T + 2500, "e.txt": T + 3000 + LATER_MS + 1000 };
  const out = orphansOf({ changed: changedOf(" M a.txt\0 M b.txt\0?? c.txt\0?? d.txt\0 M e.txt\0 D f.txt\0"),
                          roots: ["/repo", "/workspace/office"], index: w, held: (c) => c === "cli-new",
                          who: (c) => all.get(c) || null, mtimeOf: (p) => mtimes[p] ?? null });
  assert.deepEqual(out.orphans.map((o) => [o.path, o.status, o.session, o.account, o.item]),
    [["c.txt", "??", "local_old", "acct-old", "DGO-3671"], ["a.txt", "M", "local_old", "acct-old", "DGO-3671"]]);
  assert.deepEqual([out.changed, out.held, out.unknown, out.unknown_paths], [6, 1, 1, ["d.txt"]],
    "b.txt's last writer is held; d.txt has no writer the index knows — said, never guessed");
  assert.deepEqual([out.later, out.later_paths], [2, ["e.txt", "f.txt"]],
    "e.txt changed after its last file-tool write, f.txt is gone: not that writer's (the second reader: 12 of 19)");
});

test("everyRecord keeps three fields of a record, and forgets a record whose file is gone", () => {
  const d = desk("/repo"), cache = new Map();
  everyRecord(d, cache);
  assert.equal(cache.size, 2);
  for (const c of cache.values()) assert.deepEqual(Object.keys(c).sort(), ["cli", "id", "mtimeMs", "size", "title"]);
  const gone = [...cache.keys()].find((f) => f.includes("acct-old"));
  fs.rmSync(gone);
  assert.equal(everyRecord(d, cache).has("cli-old"), false);
  assert.equal(cache.has(gone), false, "the cache keeps no record the desk no longer has");
});

// ── the door ──────────────────────────────────────────────────────────────────────────────────────────────────────
const FAKE_DOCKER = `#!/usr/bin/env node
process.stdout.write(JSON.stringify({ ok: true, dead: [] }) + "\\n");
`;
function freePort() {
  return new Promise((resolve) => { const s = net.createServer(); s.listen(0, "127.0.0.1", () => { const p = s.address().port; s.close(() => resolve(p)); }); });
}

test("GET /v1/orphans: the checkout's uncommitted files whose writer is gone, read from git and the transcripts", async (t) => {
  const root = tmp(), repo = path.join(root, "repo"), state = path.join(root, "state"), bin = path.join(root, "bin");
  for (const x of [repo, state, bin]) fs.mkdirSync(x, { recursive: true });
  const git = (...a) => execFileSync("git", ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", ...a], { stdio: "ignore" });
  git("init", "-q");
  for (const f of ["a.txt", "b.txt"]) fs.writeFileSync(path.join(repo, f), "1\n");
  git("add", "."); git("commit", "-qm", "base");
  for (const f of ["a.txt", "b.txt", "c.txt", "d.txt"]) {
    fs.writeFileSync(path.join(repo, f), "2\n");
    fs.utimesSync(path.join(repo, f), new Date(T + 2000), new Date(T + 2000));      // written when its transcript says
  }
  const d = desk(repo);
  fs.mkdirSync(path.join(d, ".claude", "sessions"), { recursive: true });
  fs.writeFileSync(path.join(state, "api-token"), TOKEN);
  fs.writeFileSync(path.join(bin, "docker"), FAKE_DOCKER, { mode: 0o755 });
  const port = await freePort();
  const child = spawn(process.execPath, [SERVER], { stdio: ["ignore", "ignore", "pipe"], env: {
    ...process.env, PATH: `${bin}:${process.env.PATH}`, ...officeEnv(repo), BINA_CLAUDE_STATE: state,
    AGENT_TOKEN_FILE: path.join(state, "api-token"), BINA_CLAUDE_DESKTOP_HOME: d, BINA_CLAUDE_ADAPTER_PORT: String(port),
    BINA_CLAUDE_SIGNIN_WATCH: "off", BINA_CLAUDE_HOME_FOLDER: "off", BINA_CLAUDE_DESKTOP_CONTAINER: "fake-desktop",
    BINA_CLAUDE_POOL: "0", BINA_CLAUDE_MAX_SESSIONS: "0", BINA_CLAUDE_COST_EVERY_MS: "0", BINA_CLAUDE_WRITES_EVERY_MS: "100",
    BINA_CLAUDE_WRITES_DAYS: "100000" } });
  let err = "";
  child.stderr.on("data", (x) => { err += x; });
  t.after(() => child.kill("SIGKILL"));
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 100; i++) { try { await fetch(`${base}/v1/health`); break; } catch { await sleep(50); } }
  const ask = async () => { const r = await fetch(`${base}/v1/orphans`, { headers: { authorization: `Bearer ${TOKEN}` } }); return { status: r.status, json: await r.json() }; };
  let r = await ask();
  for (let i = 0; i < 60 && !(r.json && r.json.caught); i++) { await sleep(100); r = await ask(); }
  assert.equal(r.status, 200, JSON.stringify(r.json) + err);
  assert.equal(r.json.caught, true, "the index read every transcript");
  assert.deepEqual(r.json.orphans.map((o) => [o.path, o.session, o.item]), [["c.txt", "local_old", "DGO-3671"], ["a.txt", "local_old", "DGO-3671"]]);
  assert.deepEqual([r.json.checkout, r.json.changed, r.json.held, r.json.unknown, r.json.later], [repo, 4, 1, 1, 0]);
  assert.ok(fs.existsSync(path.join(state, "writes.json")), "the index is kept on disk");
});
