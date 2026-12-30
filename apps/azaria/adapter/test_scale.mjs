// «עזריה בסקייל» (DGO-4753): how many conversations work here, and the Azaria of another computer of the herd that takes
// the new ones over that. A real screen door (createUi) and a real scale beside fake agent.v1 doors: this office's Claude
// app, a far office's Azaria, and the vault that holds the far one's key. Run: node test_scale.mjs
import http from "node:http";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createScale } from "./scale.mjs";

process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_DS_UI_PEERS = "none.invalid";
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const MODEL = "claude-opus-5-6";

function door(name, { sessions = [], models = [MODEL], cap = 8, far = false } = {}) {
  const state = { calls: [], sessions: [...sessions], models, cap, n: 0, down: false, refuse: false };
  const server = http.createServer(async (req, res) => {
    let body = "";
    for await (const c of req) body += c;
    const p = req.url.split("?")[0], send = (code, j) => { res.writeHead(code, { "content-type": "application/json" }); res.end(JSON.stringify(j)); };
    state.calls.push([req.method, req.url, req.headers.authorization || "", body]);
    if (state.down) return req.socket.destroy();
    if (state.hang) return;                                          // takes the request and never answers
    if (p === "/v1/health") return send(200, { ok: true, max_turns: state.cap, login: { logged_in: true } });
    if (far && req.headers.authorization !== "Bearer far-key") return send(401, { error: "no" });
    if (p === "/v1/models") return send(200, { models: state.models.map((id) => ({ id })) });
    if (p === "/v1/sessions" && req.method === "GET") return send(200, { sessions: state.sessions });
    if (p === "/v1/sessions") { if (state.refuse) return send(502, { error: "x", code: "no-app" }); return send(201, { id: `pending-${name}-${++state.n}` }); }
    const m = /^\/v1\/sessions\/([^/]+)\/messages$/.exec(p);
    if (m && req.method === "POST") {
      const id = `local_${name}-${state.n}`;
      state.sessions.push({ id, from: decodeURIComponent(m[1]), title: "שיחה", running: true, updated_at: new Date().toISOString(), model: { provider: "anthropic", model: MODEL } });
      return send(202, { accepted: true, id });
    }
    if (m) return send(state.sessions.some((s) => s.id === decodeURIComponent(m[1])) ? 200 : 404, { events: [], error: "no such session" });
    return send(404, { error: "no" });
  });
  return new Promise((r) => server.listen(0, "127.0.0.1", () => r({ state, server, api: `http://127.0.0.1:${server.address().port}` })));
}

const run = (n) => ({ id: `local_here-old-${n}`, title: `עבודה ${n}`, running: true, updated_at: "2026-12-29T10:00:00Z" });
const here = await door("here", { sessions: [run(1), run(2)] });
const dell = await door("dell", { far: true, sessions: [{ id: "local_theirs", title: "שיחה של הדל", running: false, updated_at: "2026-12-29T09:00:00Z" }] });
const two = await door("two");                                       // an instance's Claude app, on an account of its own
const hung = await door("hung", { far: true }); hung.state.hang = true;
const vault = http.createServer((req, res) => {
  const ok = req.url === "/api/instances/dgo_link-serve-old-dell-bina-ds-agent/secret";                // the key as an office of before the new name gave it
  res.writeHead(ok ? 200 : 404, { "content-type": "application/json" });
  res.end(JSON.stringify(ok ? { secret: { token: "far-key", office: "old-dell" } } : { error: "no" }));
});
await new Promise((r) => vault.listen(0, "127.0.0.1", r));

// the compiler's records: the herd, a far office that gives its Azaria, one that gives another app only, and a client's
const office = mkdtempSync(path.join(tmpdir(), "office-")), home = mkdtempSync(path.join(tmpdir(), "home-")), reg = path.join(office, ".generated", "registry");
mkdirSync(reg, { recursive: true });
const put = (n, d) => writeFileSync(path.join(reg, n), JSON.stringify(d));
const remote = (o, app, base) => ({ id: `${app}.${o}`, app, port: 3081, agent_api_port: null, door: { base }, remote: { office: o, label: { he: `מחשב ${o}`, en: o } } });
put("herd.offices.json", { offices: { white: { aliases: ["white-hp"] }, dell: { aliases: ["old-dell"] }, mac: { aliases: [] }, vps1: { aliases: [] } } });
put("remote.old-dell.bina.json", remote("old-dell", "azaria", `${dell.api}/`));
put("remote.mac.bina.json", { ...remote("mac", "bina-ds", "http://x.invalid"), agent_api_port: 1 });
put("remote.vps1.drive.json", remote("vps1", "drive", "http://x.invalid"));
put("remote.client.bina.json", remote("client", "azaria", "http://client.invalid"));

let now = 1e12, free = 4000;
const make = (o = {}) => createScale({ slowMs: 20000, placeMs: 8000, home, office, me: "white-hp", vault: `http://127.0.0.1:${vault.address().port}`, clock: () => now, proc: () => `MemAvailable:   ${free * 1024} kB\n`, ...o });

// ── the computers
check(make().far().map((o) => [o.office, !!o.api]), [["mac", true], ["old-dell", true], ["vps1", false]], "the herd's linked offices are found by themselves; a client's is not one");
check(make({ me: "stranger" }).far(), [], "an office outside the herd is shown no computer of it");
check(make({ me: "" }).far(), [], "an office that does not know its own name is shown none");

// ── the settings
const s0 = make({ running: async () => 2 });
check(s0.read(), { here: 8, min_free_mb: 1500, offices: {} }, "with nothing set: eight here, and no other computer");
for (const [b, what] of [[{ here: 0 }, "zero"], [{ here: "x" }, "a word"], [{ here: true }, "a yes"], [{ office: "vps1", on: true }, "a computer with no Azaria"], [{ office: "client", on: true }, "a client's computer"], [{ office: "old-dell", on: "yes" }, "a word for on"], [null, "nothing"]]) {
  let code = 0; try { s0.set(b); } catch (e) { code = e.status; }
  check(code >= 400, true, `refused: ${what}`);
}
check(await s0.place({ id: "bina-claude" }, { model: MODEL }), null, "no computer chosen: a conversation opens here");

// ── the screen's door
process.env.BINA_CLAUDE_API = here.api;
const { createUi } = await import("./ui.mjs");
let scale;
const handle = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({ groups: [] }), refreshList: () => {}, office,
                          claudeApps: () => [{ id: "bina-claude", key: "", title: null, kind: "desktop", api: here.api, container: "c1" }, { id: "bina-claude-2", key: "2", title: null, kind: "desktop", api: two.api, container: "c2" }],
                          claudeToken: async () => "here-key", scale: (o) => (scale = make(o)) });
async function call(method, p, body) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body !== undefined ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  let data = null; try { data = JSON.parse(res.text); } catch { /* not JSON */ }
  return { status: res.status, data };
}
async function until(cond, ms = 4000) { const t = Date.now(); while (Date.now() - t < ms) { if (await cond()) return true; await new Promise((r) => setTimeout(r, 10)); } return !!(await cond()); }
const open = (more = {}) => call("POST", "/ui/sessions", { engine: "claude", app: "bina-claude", model: MODEL, text: "שלום", ...more });
const later = () => { now += 61000; };                              // what a computer said is read again, and a place taken a minute ago is free
const opens = (d) => d.state.calls.filter(([m, u]) => m === "POST" && u === "/v1/sessions").length;

let v = await call("GET", "/ui/scale");
check([v.status, v.data.here, v.data.running, v.data.free_mb, v.data.offices.slice(1).map((o) => [o.office, o.on, o.state, o.running])], [200, 8, 2, 4000, [["old-dell", false, "ready", 0], ["vps1", false, "none", null]]], "the page: here, and every computer of the herd with its state");
v = await call("POST", "/ui/scale", { office: "old-dell", on: true, max: 2 });
check([v.status, v.data.offices[1].on, v.data.offices[1].max], [200, true, 2], "a computer is switched on with its own number");
check((await call("POST", "/ui/scale", { here: 99 })).status, 400, "a number out of range is refused, and nothing is written");
check(JSON.parse(readFileSync(path.join(home, "scale.json"), "utf8")), { here: 8, min_free_mb: 1500, offices: { "old-dell": { on: true, max: 2 } } }, "the settings are kept in the DGO");

let r = await open();
check((await call("GET", "/ui/scale")).data.running, 3, "a conversation just opened and not running yet is not counted as one more once it is");
check([r.data.app, opens(here), opens(dell)], ["bina-claude", 1, 0], "room here: it opens here");
await call("POST", "/ui/scale", { here: 1 }); later();
r = await open();
const pid = r.data.id;
check([r.status, r.data.app, r.data.computer?.he, opens(here), opens(dell)], [201, "far-old-dell", "מחשב old-dell", 1, 1], "full here: it opens in the other computer's Azaria, and says so");
const sent = JSON.parse(dell.state.calls.find(([m, u]) => m === "POST" && u === "/v1/sessions")[3]);
check([sent.engine, sent.model], ["claude", MODEL], "…on the very model that was chosen");
check(await until(() => dell.state.calls.some(([m, u]) => m === "POST" && u === `/v1/sessions/${pid}/messages`)), true, "its first message goes there");
const real = `local_dell-1`;
check(await until(async () => (await call("GET", "/ui/sessions?fresh=1")).data.sessions.some((s) => s.id === real)), true, "it is in this screen's list under its own id");
let list = (await call("GET", "/ui/sessions?fresh=1")).data;
check(list.sessions.filter((s) => s.computer).map((s) => [s.id, s.app, s.computer.he]), [[real, "far-old-dell", "מחשב old-dell"]], "its row names the computer, and that computer's own conversations are not in the list");
check(JSON.parse(readFileSync(path.join(home, "scale-owners.json"), "utf8"))[real], "far-old-dell", "whose it is is kept, so a restart does not lose it");
await call("GET", `/ui/sessions/${real}/messages?limit=5`);
check([here, dell].map((d) => d.state.calls.some(([m, u]) => m === "GET" && u.startsWith(`/v1/sessions/${real}/`))), [false, true], "it is read there without the screen naming its app");

later(); dell.state.sessions.push({ id: "local_x", running: true });
r = await open(); check([r.data.app, opens(dell)], ["bina-claude", 1], "the other computer full by its own number: it opens here");
dell.state.sessions = dell.state.sessions.filter((s) => s.id === real); dell.state.models = ["claude-haiku-5-5"]; later();
r = await open(); check(r.data.app, "bina-claude", "a model the other computer does not offer: it opens here, on the model chosen");
dell.state.models = [MODEL]; later();
r = await open({ app: "bina-claude-2" }); check(r.data.app, "bina-claude-2", "an instance's own account: never moved");
r = await open({ hold: true }); check(r.data.app, "bina-claude", "files first: it opens here");
r = await open({ from: "local_here-old-1" }); check(r.data.app, "bina-claude", "one that goes on from a conversation here: it opens here");
dell.state.refuse = true; later();
r = await open(); check([r.status, r.data.app], [201, "bina-claude"], "the other computer would not open it: it opens here, and nothing is lost");
dell.state.refuse = false; dell.state.down = true; later();
r = await open(); check(r.data.app, "bina-claude", "the other computer is down: it opens here");
list = (await call("GET", "/ui/sessions?fresh=1")).data;
check([list.engines.claudes["far-old-dell"]?.ok, list.engines.claudes["far-old-dell"]?.name?.he, list.sessions.some((s) => s.id === real)], [false, "מחשב old-dell", true], "…and its conversation is still listed, with the computer said not to answer");
dell.state.down = false; later();
await call("POST", "/ui/scale", { here: 50 }); free = 900;
r = await open(); check(r.data.app, "far-old-dell", "room by number, no free memory: it opens there");
later(); await call("POST", "/ui/scale", { office: "old-dell", on: false });
r = await open(); check(r.data.app, "bina-claude", "switched off: nothing more goes there");
check((await call("GET", "/ui/sessions?fresh=1")).data.sessions.some((s) => s.id === real), true, "…and the conversations already there stay in the list");

// two computers: one that never answers does not keep a conversation from the other
put("remote.mac.bina.json", remote("mac", "azaria", hung.api)); later();
await call("POST", "/ui/scale", { office: "mac", on: true, max: 9 }); await call("POST", "/ui/scale", { office: "old-dell", on: true, max: 9 }); later();
let t0 = Date.now(); r = await open();
check([r.data.app, Date.now() - t0 < 19000], ["far-old-dell", true], "one computer does not answer: the conversation goes to the other, and soon");
// eight at once: the places taken a moment ago are counted once, whether they show as running yet or not
{
  let n = 5; const z = make({ home: mkdtempSync(path.join(tmpdir(), "home2-")), running: async () => n }); free = 4000; z.set({ here: 8 }); z.set({ office: "old-dell", on: true, max: 9 });
  const got = [];
  for (let i = 0; i < 4; i += 1) { got.push((await z.place({ id: "a" }, { model: MODEL }))?.office || "here"); if (i === 0) n = 6; }
  check(got, ["here", "here", "here", "old-dell"], "eight fit, the ninth goes: a place just taken is not counted twice when it shows as running");
}

for (const d of [here.server, two.server, dell.server, hung.server, vault]) { d.closeAllConnections?.(); d.close(); }
rmSync(office, { recursive: true, force: true }); rmSync(home, { recursive: true, force: true });
console.log(failed ? `\n${failed} FAILED` : "\nall ok");
process.exit(failed ? 1 : 0);
