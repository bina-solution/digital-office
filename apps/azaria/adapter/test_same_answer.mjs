// DGO-4140: the screen asks for its list every few seconds. An answer it already holds is one word (304), a long one is
// packed, and the page reads both as it read the whole answer. Run: node test_same_answer.mjs
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { Script } from "node:vm";
import { gunzipSync } from "node:zlib";

const office = mkdtempSync(path.join(tmpdir(), "same-"));
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");
let failed = 0;
const check = (what, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
let hung = false;
let rows = Array.from({ length: 200 }, (_, i) => ({ id: `session-${i}`, title: `שיחה ${i}`, status: "idle", updated_at: "2026-12-24T10:00:00Z" }));
const handle = createUi({ listSessions: () => (hung ? new Promise(() => {}) : Promise.resolve(rows)), snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({ groups: [] }),
                          refreshList: () => {}, office, claudeApps: () => [{ id: "bina-claude", key: "", title: null, api: "http://127.0.0.1:9", container: "c1" }], claudeToken: async () => "t" });
const server = http.createServer(async (req, res) => { const u = new URL(req.url, "http://x"); if (!(await handle(req, res, u.pathname, u.searchParams))) { res.writeHead(404); res.end(); } });
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}/`;
const ask = (p, headers = {}) => new Promise((ok, no) => http.get(base + p, { headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...headers } }, (r) => {
  const c = []; r.on("data", (d) => c.push(d)); r.on("end", () => ok({ status: r.statusCode, headers: r.headers, body: Buffer.concat(c) }));
}).on("error", no));

const plain = await ask("ui/sessions"), tag = plain.headers.etag;
const list = JSON.parse(plain.body);
check("asked for plainly: the whole list, and its mark", [plain.status, list.sessions.length, !!tag, plain.headers["content-encoding"]], [200, 200, true, undefined]);
const packed = await ask("ui/sessions", { "accept-encoding": "gzip, br" });
check("a browser gets it packed, and it is the same", [packed.headers["content-encoding"], gunzipSync(packed.body).equals(plain.body), packed.body.length * 5 < plain.body.length], ["gzip", true, true]);
const same = await ask("ui/sessions?fresh=1", { "if-none-match": tag, "accept-encoding": "gzip" });
check("what the screen already holds is said in one word", [same.status, same.body.length], [304, 0]);
check("…also when a proxy on the way made the mark a weak one", (await ask("ui/sessions", { "if-none-match": `W/${tag}` })).status, 304);
rows = [{ ...rows[0], title: "שם חדש" }, ...rows.slice(1)];
const now = await ask("ui/sessions?fresh=1", { "if-none-match": tag });
check("a list that changed is sent", [now.status, JSON.parse(now.body).sessions.some((s) => s.title === "שם חדש")], [200, true]);
check("an error is never «the same»", [(await ask("ui/nothing", { "if-none-match": tag })).status, (await ask("ui/nothing")).headers.etag], [404, undefined]);

// the page's own `api`, read out of app.js
const src = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
const cut = /  const lastRead = \{\};\n  async function api\([\s\S]*?\n  }\n/.exec(src)[0];
let sent = [];
const page = new Function("fetch", "BASE", "L", `${cut} return api;`)(async (u, o) => {
  const r = await ask(String(u).slice(base.length), o.headers); sent.push(r.status);
  return { ok: r.status < 300, status: r.status, text: async () => r.body.toString(), headers: { get: (k) => r.headers[k] || null } };
}, base, (he) => he);
const a = await page("sessions", { keep: "sessions" }), b = await page("sessions?fresh=1", { keep: "sessions" });
check("the page: the second read is «the same», and gives the same list, a copy of its own", [sent, JSON.stringify(a) === JSON.stringify(b), a.sessions[0] === b.sessions[0]], [[200, 304], true, false]);
rows = rows.slice(1); sent = [];
check("…and a conversation that left is gone at the next read", [(await page("sessions?fresh=1", { keep: "sessions" })).sessions.length, sent], [199, [200]]);
sent = []; await page("sessions"); check("a read that keeps nothing asks for the whole", sent, [200]);

// the screen's own files: packed, and not sent again while they are the same
const code = await ask("app/app.js"), zipped = await ask("app/app.js", { "accept-encoding": "gzip" });
check("the screen's code comes packed, and is the same code", [code.status, zipped.headers["content-encoding"], gunzipSync(zipped.body).equals(code.body), zipped.body.length * 3 < code.body.length], [200, "gzip", true, true]);
check("…and is not sent again while it is the same", [(await ask("app/app.js", { "if-none-match": code.headers.etag })).status, (await ask("", { "if-none-match": (await ask("")).headers.etag })).status], [304, 304]);

// …and by a name that says which copy it is, so a phone asks for it once (DGO-4534)
const html = (await ask("")).body.toString(), name = /src="(app\/app\.js\?v=[\w-]+)"/.exec(html);
check("the page names the copy of its code", !!name && /href="app\/app\.css\?v=[\w-]+"/.test(html), true);
check("…and that copy is kept for good", (await ask(name ? name[1] : "app/app.js")).headers["cache-control"], "private, max-age=31536000, immutable");
check("…while another mark is no promise", (await ask("app/app.js?v=old")).headers["cache-control"], "no-cache");
const who = (h) => (/<meta name="azaria-who" content="([0-9a-f]{16})">/.exec(h) || [])[1];
const other = (await ask("", { "x-test-signed-in": "someone" })).body.toString();
check("the page carries a mark of who is signed in, never the name, another for another", [!!who(html), who(html) === who(other), html.includes("owner"), html.includes('content="owner"')], [true, false, html.replace(/content="[0-9a-f]{16}"/, "").includes("owner"), false]);

let whole = ""; try { new Script(src); } catch (e) { whole = e.message; }
check("the whole of the screen's code reads", whole, "");

// a conversation the screen showed is there at once when he goes back to it
const mem = /  const shown = new Map\(\);\n  function leave\(\) {[\s\S]*?\n  }\n/.exec(src)[0];
const st = { cur: "a", loadedFor: "a", events: [1, 2], sig: "2", more: true, capped: false, full: new Set(["whole"]) };
const { shown, leave } = new Function("st", `${mem} return { shown, leave };`)(st);
leave(); check("left: its events, its mark and whether it has more", shown.get("a"), { events: [1, 2], sig: "2", more: true, capped: false });
Object.assign(st, { cur: "b", loadedFor: null, events: [] }); leave(); check("one that never loaded leaves nothing", shown.has("b"), false);
Object.assign(st, { cur: "whole", loadedFor: "whole", events: [1] }); leave(); check("one read whole is read again", shown.has("whole"), false);
for (let i = 0; i < 9; i++) { Object.assign(st, { cur: `c${i}`, loadedFor: `c${i}`, events: [i] }); leave(); }
check("the last eight alone are held", [shown.size, shown.has("a"), shown.has("c8")], [8, false, true]);
// a harness that does not answer does not hold the list back (DGO-4534): what Azaria kept, and asked again behind it
hung = true;
const at = Date.now(), held = JSON.parse((await ask("ui/sessions")).body), first = Date.now() - at;
check("the harness hangs: the list it gave before, at once and marked", [held.sessions.length > 0, held.engines.azaria.kept, first < 2500], [true, true, true]);
const again = JSON.parse((await ask("ui/sessions?fresh=1")).body);
check("…and its own word is waited for 4 s, no more", [again.sessions.length > 0, again.engines.azaria.ok, Date.now() - at < 9000], [true, false, true]);
server.close();
console.log(failed ? `FAILED ${failed}` : "PASS");
process.exit(failed ? 1 : 0);
