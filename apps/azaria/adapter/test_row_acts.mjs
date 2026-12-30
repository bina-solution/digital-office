// test_row_acts.mjs — what a conversation's own menu can do to it from the screen (DGO-4612, DGO-4614): deleted for good,
// from the archive alone; what its turns changed in files, one file's difference, and the undo. The doors are ui.mjs's, on
// a real record of turns in a folder of their own; the menu is read out of web/app.js. Run: node test_row_acts.mjs
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { createChanges } from "./changes.mjs";
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
const { createUi } = await import("./ui.mjs");
import { Changes } from "../plugins/turn-undo/lib/store.js";

let bad = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); if (!ok) bad += 1; };
const tmp = mkdtempSync(path.join(tmpdir(), "row-acts-")), home = path.join(tmp, "home"), note = path.join(tmp, "note.txt");
const ID = "0198aaaa-0000-7000-8000-000000000001", store = new Changes({ home });
const no = (status, code) => Object.assign(new Error(code), { status, code });

// a turn that changed one file: its copy before, the write, its copy after
writeFileSync(note, "one\n");
await store.before(ID, 1, note);
writeFileSync(note, "two\n");
await store.after(ID, 1, note);

let busy = false;
const changes = createChanges({ home, run: async (id, line) => {
  const [, name, rest] = /^\/(\S+) (.*)$/.exec(line);
  return { result: { text: JSON.stringify(busy ? { error: "running" } : await store.back(id, { ...JSON.parse(rest), redo: name === "turn-redo" })) } };
} });
const archive = new Set(), gone = [];
// «קלוד קוד»'s own door; OLD: one of before the record
const asked = [], CC = "local_0198aaaa-0000-7000-8000-000000000002", OLD = "local_0198aaaa-0000-7000-8000-000000000003";
let answer = {};
const door = http.createServer(async (req, res) => {
  let b = ""; for await (const x of req) b += x;
  asked.push(`${req.method} ${req.url} ${b}`);
  const [status, body] = req.url.includes(OLD) ? [501, { error: "x", code: "not-implemented" }] : answer;
  res.writeHead(status, { "content-type": "application/json" }); res.end(JSON.stringify(body));
});
await new Promise((r) => door.listen(0, "127.0.0.1", r));
const api = `http://127.0.0.1:${door.address().port}`;
const ui = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({ groups: [] }), refreshList: () => {}, office: tmp,
  claudeApps: () => [{ id: "claude-code", key: "", kind: "code", api, container: "c1" }], claudeToken: async () => "t", changes: () => changes,
  remove: async (id) => { if (id === "s-unread") throw no(503, "session/archive-unread"); if (!archive.has(id)) throw no(409, "session/not-archived"); gone.push(id); return { id, deleted: [id] }; } });
async function call(method, p, body) {
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(JSON.stringify(body)); } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = String(t || ""); }, write() {} }, u = new URL(p, "http://x");
  await ui(req, res, u.pathname, u.searchParams);
  return { status: res.status, data: JSON.parse(res.text || "null") };
}
const at = `/ui/sessions/${ID}`, text = () => readFileSync(note, "utf8");

// ── deleted for good ──
let r = await call("POST", `${at}/delete`, {});
check([r.status, r.data.code, /ארכיון/.test(r.data.error), gone], [409, "session/not-archived", true, []], "a conversation that is not in the archive is not deleted, and the person reads why");
r = await call("POST", "/ui/sessions/s-unread/delete", {});
check([r.status, r.data.code, gone], [503, "session/archive-unread", []], "an archive that could not be read deletes nothing");
archive.add(ID);
r = await call("POST", `${at}/delete`, {});
check([r.status, gone], [200, [ID]], "one from the archive is deleted");

// ── what its turns changed, and the undo ──
r = await call("GET", `${at}/changes`);
check(r.data.turns.map((t) => [t.turn, t.files]), [[1, [{ file: note, change: "changed", state: "done" }]]], "the turn and its file");
r = await call("GET", `${at}/changes?turn=1&file=${encodeURIComponent(note)}`);
check([/^-one$/m.test(r.data.diff), /^\+two$/m.test(r.data.diff)], [true, true], "the file's difference");
r = await call("GET", `${at}/changes?turn=1&file=${encodeURIComponent("/etc/passwd")}`);
check([r.status, r.data.diff], [404, undefined], "a file no turn changed is not read");
r = await call("POST", `${at}/undo`, {});
check([r.status, text()], [400, "two\n"], "an undo that names no turn takes nothing back");
busy = true; r = await call("POST", `${at}/undo`, { turn: 1 }); busy = false;
check([r.status, r.data.code, text()], [409, "undo/running", "two\n"], "a conversation at work is not touched");
r = await call("POST", `${at}/undo`, { turn: 1 });
check([r.status, text()], [200, "one\n"], "undone: the file is as it was before the turn");
r = await call("POST", `${at}/undo`, { turn: 1, redo: true });
check([r.status, text()], [200, "two\n"], "…and brought back");
writeFileSync(note, "his own\n");
r = await call("POST", `${at}/undo`, { turn: 1 });
check([r.status, r.data.code, /note\.txt/.test(r.data.error), r.data.error.includes(tmp), text()], [409, "undo/blocked", true, false, "his own\n"], "somebody wrote there since: left alone, and the file is named without its folder");

// ── a Claude conversation's: its app's own record, asked of its door ──
const cc = `/ui/sessions/${CC}`;
answer = [200, { id: CC, turns: [{ turn: 7, at: "2026-12-30T00:00:00Z", files: [{ file: note, change: "changed", state: "done" }] }] }];
r = await call("GET", `${cc}/changes`);
check([r.status, r.data.turns[0].turn, asked.pop()], [200, 7, `GET /v1/sessions/${CC}/changes `], "a Claude conversation's turns");
answer = [200, { turn: 7, file: note, diff: "+x" }];
r = await call("GET", `${cc}/changes?turn=7&file=${encodeURIComponent("/a b/&ש.txt")}`);
check([r.data.diff, new URL(asked.pop().split(" ")[1], "http://x").searchParams.get("file")], ["+x", "/a b/&ש.txt"], "…one file's difference, asked by its whole name");
answer = [404, { error: "x", code: "changes/file" }];
r = await call("GET", `${cc}/changes?turn=7&file=x`);
check([r.status, /לא שינה/.test(r.data.error)], [404, true], "…a file the turn did not change");
answer = [200, { id: CC, turn: 7, files: [note] }];
r = await call("POST", `${cc}/undo`, { turn: 7 });
check([r.status, r.data.files, asked.pop()], [200, [note], `POST /v1/sessions/${CC}/undo {"turn":7,"redo":false}`], "…undone");
answer = [200, { id: CC, turn: 7, files: [], blocked: [{ file: note, why: "changed-since" }] }];
r = await call("POST", `${cc}/undo`, { turn: 7 });
check([r.status, r.data.code, /note\.txt: השתנה שוב/.test(r.data.error)], [409, "undo/blocked", true], "…or held back, with the file and why");
answer = [409, { error: "x", code: "undo/running" }];
r = await call("POST", `${cc}/undo`, { turn: 7 });
check([r.status, /עובדת עכשיו/.test(r.data.error)], [409, true], "…and not while it works");
r = await call("GET", `/ui/sessions/${OLD}/changes`);
check([r.status, /קלוד קוד/.test(r.data.error)], [501, true], "a door that keeps no such record is said in plain words");
door.close(); door.closeAllConnections();

// ── the menu, and the row the plan's limit cut ──
const web = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
const part = (re) => { const m = re.exec(web); if (!m) throw new Error(`not in app.js: ${re}`); return m[0]; };
const menu = new Function("L", "esc", "ic", "fullUi", "outTarget", `const stopOpt = () => "";${part(/\n  const goalHeld = [^\n]*\n/)}${part(/\n  const changesOpt = [^\n]*\n/)}${part(/\n  const ROW_ACTIONS = [\s\S]*?\n    : s\.computer/).replace(/\n    : s\.computer$/, ': "";')}\nreturn (s) => [...ROW_ACTIONS(s).matchAll(/data-act="([\\w-]+)"/g)].map((m) => m[1]);`)((he) => he, String, () => "", () => "", "");
check(menu({ id: ID, engine: "azaria", archived: false }), ["rename", "archive", "changes"], "in the list: put away, never deleted");
check(menu({ id: ID, engine: "azaria", archived: true }), ["rename", "unarchive", "erase"], "in the archive: back, or gone for good");
check(/s\.app === "claude-code" \? changesOpt\(s\)/.test(web), true, "a «קלוד קוד» conversation has the changes too");
const list = new Function("L", "esc", "ago", `${part(/\n  function changesHTML\(c\) \{[\s\S]*?\n  \}\n/)}\nreturn changesHTML;`)((he) => he, (s) => String(s).replace(/</g, "&lt;"), () => "");
const files = (...states) => list({ turns: [{ turn: 1, files: states.map((state, i) => ({ file: `/a/<${i}>`, change: "changed", state })) }] });
check([/data-act="undo"/.test(files("done", "done")), /data-redo/.test(files("undone")), /data-act="undo"/.test(files("done", "mixed")), /data-act="undo"/.test(files("too-big"))], [true, true, false, false], "undo is offered only where all of the turn's files can go back");
check([/<0>/.test(files("done")), /נכתב גם ממקום אחר/.test(files("mixed"))], [false, true], "a file's name is text, and one that holds the turn back says why");
const server = readFileSync(new URL("./server.mjs", import.meta.url), "utf8"), kept = readFileSync(new URL("./forget.mjs", import.meta.url), "utf8");
check([...new Set([...server.matchAll(/\bforget\.(\w+)\(/g)].map((m) => m[1]))].filter((n) => !new RegExp(`\\b${n}\\b`).test(kept)), [], "every act the door asks of the deleted ones exists (a picture of a conversation fell on one that did not)");
const row = new Function("L", "LOC", `${part(/\n  const whenBack = [^\n]*\n/)}${part(/\n  const STILL_MIN = [^\n]*\n  const stillFor = [^\n]*\n/)}${part(/\n  function stateHTML\(s, fresh\) \{[\s\S]*?\n  \}\n/)}\nreturn (s) => stateHTML(s, false).replace(/<[^>]*>/g, "");`)((he) => he, "he-IL");
const soon = new Date(Date.now() + 3600000), hm = soon.toLocaleString("he-IL", { hour: "2-digit", minute: "2-digit" });
check(row({ stopped: { why: "usage-limit", resets_at: soon.toISOString() }, can_retry: true }), `נעצר במגבלת המנוי, ימשיך ב־${hm}`, "cut by the plan's limit: when it goes on, not «failed»");
check(row({ stopped: { why: "usage-limit", resets_at: "2020-01-01T00:00:00Z" }, turn_failed: true }), "נכשלה", "a limit that has reset says nothing of itself");

rmSync(tmp, { recursive: true, force: true });
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
