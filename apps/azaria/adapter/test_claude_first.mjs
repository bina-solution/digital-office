// DGO-4636 (the owner, msg 9222): one reminder in every DGO to connect «קלוד קוד» and make it Azaria's default — one row, by
// its step, never twice for the same step, closed by itself. Run: node test_claude_first.mjs
import http from "node:http";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createClaudeFirst, postNotice, probeApp, STEPS } from "./claude-first.mjs";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

const world = (over = {}) => {
  const w = { app: "absent", cur: { engine: "claude", app: "bina-claude" }, posts: [], down: false, home: mkdtempSync(path.join(tmpdir(), "first-")), ...over };
  w.open = () => createClaudeFirst({ home: w.home, current: () => w.cur, probe: async () => w.app,
                                     notify: async (n) => { if (w.down) throw new Error("notifications answered 502"); w.posts.push(n); } });
  w.first = w.open();
  w.steps = () => w.posts.map((p) => p.meta.step);
  return w;
};

let w = world();
check([await w.first.check(), w.steps()], [null, []], "no such app at one reading → nothing yet: it may be a container being replaced");
check([await w.first.check(), w.steps()], ["install", ["install"]], "…at the second → install it");
await w.first.check(); await w.open().check(); await w.open().check();
check(w.steps(), ["install"], "the same step is said once, across restarts too");
w.app = "out"; await w.first.check(); await w.first.check();
w.app = null; await w.first.check();
check(w.steps(), ["install", "connect"], "installed, not signed in → sign in; one that does not answer says nothing");
w.app = "in"; await w.first.check();
check(w.steps(), ["install", "connect", "default"], "signed in, the default still Claude Desktop → choose it");
w.cur = { engine: "azaria", app: null }; await w.first.check();
check(w.steps().length, 3, "…and the same when the default is Azaria's own harness");
w.cur = { engine: "claude", app: "claude-code" }; await w.first.check();
check([w.steps().at(-1), w.posts.at(-1).meta.state, new Set(w.posts.map((p) => p.source_id)).size], ["done", "resolved", 1], "chosen → the same row, closed");
w.cur = { engine: "azaria", app: null }; await w.first.check();
check(w.steps().length, 4, "a person who then chose another default is not asked again");

w = world({ app: "in", cur: { engine: "claude", app: "claude-code" } });
check([await w.first.check(), w.posts], ["done", []], "a DGO that already works this way is told nothing");

w = world({ app: "out", down: true });
let said = null; try { await w.first.check(); } catch (e) { said = e.message; }
w.down = false; await w.first.check();
check([said, w.steps()], ["notifications answered 502", ["connect"]], "a board that refused → asked again at the next check");

for (const [k, s] of Object.entries(STEPS)) check(/^\/#\/m\//.test(s.link) && !!s.body_en && !/https?:/.test(s.body), true, `${k}: a link in the console, and an English twin`);

// the two doors, for real
let health = { login: { known: true, logged_in: true } }; const got = [];
const srv = http.createServer(async (req, res) => {
  let b = ""; for await (const c of req) b += c;
  if (req.method === "POST") { got.push([req.url, JSON.parse(b).source_id]); res.writeHead(health ? 201 : 500); return res.end("{}"); }
  res.writeHead(200); res.end(JSON.stringify(health));
});
await new Promise((r) => srv.listen(0, "127.0.0.1", r));
const at = `http://127.0.0.1:${srv.address().port}`;
const reads = [await probeApp(at)];
health = { login: { known: true, logged_in: false } }; reads.push(await probeApp(at));
health = { login: { known: false } }; reads.push(await probeApp(at));
reads.push(await probeApp("http://127.0.0.1:1/"));
check(reads, ["in", "out", null, null], "in · out · not known · refused is not «absent»");
// what the name service says is given here, not asked of the machine: a loaded one answers EAI_AGAIN after 20 s, or nothing
const realFetch = globalThis.fetch;
const named = [];
for (const code of ["ENOTFOUND", "EAI_AGAIN"]) {
  globalThis.fetch = async () => { throw Object.assign(new TypeError("fetch failed"), { cause: { code } }); };
  named.push(await probeApp("http://no-such-app.invalid/"));
}
globalThis.fetch = realFetch;
check(named, ["absent", null], "no such name is «absent» · a name service that asks to try again is not");
await postNotice({ source_id: "x" }, `${at}/`);
check(got, [["/api/notifications", "x"]], "the board's own door");
srv.close();

console.log(failed ? `${failed} failed` : "all ok");
process.exit(failed ? 1 : 0);
