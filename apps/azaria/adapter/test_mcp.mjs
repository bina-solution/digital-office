// test_mcp.mjs — tool servers connected from the settings screen (DGO-4610): added by an address, with a key, or with a
// sign-in, against a small real server here that asks for each; then used and renewed by the plugin a conversation uses. It
// needs the harness's own client, so it runs in the azaria image; elsewhere it is NOT RUN, never a pass.
import { createHash } from "node:crypto";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import path from "node:path";
import { createMcp } from "./mcp.mjs";
import { Servers } from "../plugins/mcp-on-demand/lib/index.js";
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
const { createUi } = await import("./ui.mjs");

if (!existsSync("/opt/bina/harness/profile/node_modules/.pnpm")) { console.error("No module named '@modelcontextprotocol/client' — the harness is not installed here; this test runs in the azaria image (G72)"); process.exit(1); }
let bad = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); if (!ok) bad += 1; };
const refused = async (p) => { try { await p; return "passed"; } catch (e) { return e.code || e.message; } };

// ── the server: /open asks nothing, /key a key, /signin a sign-in; and what gives the sign-in
const KEY = "k-1234567890", live = new Set(), codes = new Map(); let n = 0, registered = 0;
const web = createServer(async (req, res) => {
  const base = `http://127.0.0.1:${web.address().port}`, u = new URL(req.url, base); let body = ""; for await (const c of req) body += c;
  const json = (o, s = 200, h = {}) => { res.writeHead(s, { "content-type": "application/json", ...h }); res.end(JSON.stringify(o)); };
  if (u.pathname.startsWith("/.well-known/oauth-protected-resource")) return u.pathname.endsWith("/signin") ? json({ resource: `${base}/signin`, authorization_servers: [base] }) : json({}, 404);
  if (u.pathname === "/.well-known/oauth-authorization-server") return json({ issuer: base, authorization_endpoint: `${base}/authorize`, token_endpoint: `${base}/token`, registration_endpoint: `${base}/register`, response_types_supported: ["code"], code_challenge_methods_supported: ["S256"], token_endpoint_auth_methods_supported: ["none"] });
  if (u.pathname === "/register") { registered += 1; return json({ ...JSON.parse(body), client_id: `c${registered}` }, 201); }
  if (u.pathname === "/token") {
    const q = new URLSearchParams(body), c = codes.get(q.get("code"));
    if (q.get("grant_type") === "authorization_code" && (!c || createHash("sha256").update(q.get("code_verifier")).digest("base64url") !== c)) return json({ error: "invalid_grant" }, 400);
    if (q.get("grant_type") === "refresh_token" && !/^r\d+$/.test(q.get("refresh_token"))) return json({ error: "invalid_grant" }, 400);
    n += 1; live.clear(); live.add(`t${n}-token`);
    return json({ access_token: `t${n}-token`, token_type: "Bearer", expires_in: 3600, refresh_token: `r${n}` });
  }
  const has = (req.headers.authorization || "").replace(/^Bearer /, "");
  if (u.pathname === "/key" && has !== KEY) return json({ error: "no" }, 401);
  if (u.pathname === "/signin" && !live.has(has)) return json({ error: "no" }, 401, { "www-authenticate": `Bearer resource_metadata="${base}/.well-known/oauth-protected-resource/signin"` });
  if (!["/open", "/key", "/signin"].includes(u.pathname)) return json({}, 404);
  if (req.method !== "POST") return json({}, 405);
  const m = JSON.parse(body); if (m.id === undefined) { res.writeHead(202); return res.end(); }
  if (m.method === "initialize") return json({ jsonrpc: "2.0", id: m.id, result: { protocolVersion: m.params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: "b", version: "1" } } });
  if (m.method === "tools/list") return json({ jsonrpc: "2.0", id: m.id, result: { tools: [{ name: "echo", description: "e", inputSchema: { type: "object" } }] } });
  if (m.method === "tools/call") return json({ jsonrpc: "2.0", id: m.id, result: { content: [{ type: "text", text: `had ${has}` }] } });
  return json({ jsonrpc: "2.0", id: m.id, error: { code: -32601, message: "no such method" } });
});
await new Promise((r) => web.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${web.address().port}`, home = mkdtempSync(path.join(tmpdir(), "mcp-door-")), said = [];
const door = createMcp({ home, log: (m) => said.push(m) }), use = new Servers({ file: path.join(home, "mcp-servers.json"), offFile: path.join(home, "off.json"), closeMs: 300 });

// ── by its address ──
check(door.view(), { servers: [] }, "nothing is connected");
process.on("uncaughtException", (e) => { console.log("FAIL", e.message, said.join(" | ")); process.exit(1); });
let r = await door.add({ title: "פתוח", url: `${base}/open` });
check([r.title, r.access, r.ready, r.tools], ["פתוח", null, true, 1], "one that asks for nothing: connected, with the number of its tools");
check(await refused(door.add({ url: `${base}/open` })), "mcp/there", "the same address is not added twice");
check([await refused(door.add({ url: "file:///etc/passwd" })), await refused(door.add({ url: "http://a:CHANGE_ME@x/" })), await refused(door.add({ url: "x" }))], ["mcp/address", "mcp/address", "mcp/address"], "only an address of a web server");
check([await refused(door.add({ url: `${base}/nothing` })), door.view().servers.length], ["mcp/silent", 1], "one that does not answer is not kept");
// ── with a key ──
check([await refused(door.add({ url: `${base}/key`, key: "wrong-key-1" })), door.view().servers.length, said.some((m) => m.includes("wrong-key-1"))], ["mcp/refused", 1, false], "a key it refuses: not kept, and the key is in no log");
const k = await door.add({ title: "עם מפתח", url: `${base}/key`, key: KEY });
check([k.ready, k.tools, JSON.stringify(door.view()).includes(KEY), readFileSync(path.join(home, "mcp-servers.json"), "utf8").includes(KEY)], [true, 1, false, false], "with its key: connected, and the key is in neither the list nor the declaration");
const kept = path.join(home, "mcp-access", `${k.name}.json`);
check([(statSync(kept).mode & 0o777).toString(8), (statSync(path.dirname(kept)).mode & 0o777).toString(8)], ["600", "700"], "it is kept in a file only this container reads");
check(await use.call("", k.name, "echo", {}), "had •••", "a conversation's call goes with the key, and the key is not in what comes back");
// ── with a sign-in ──
const s = await door.add({ title: "עם כניסה", url: `${base}/signin` });
check([s.access, s.ready], ["signin", false], "one that asks for a sign-in: kept, and waits for it");
check(/sign-in/.test(await refused(use.tools("", s.name))), true, "used before that: it says a sign-in is needed");
const back = "https://office.example/ui/mcp/back";
const go = async () => { const u = new URL((await door.signin(s.name, back)).url); codes.set(`code${codes.size}`, u.searchParams.get("code_challenge")); return { u, state: u.searchParams.get("state"), code: `code${codes.size - 1}` }; };
const first = await go();
check([first.u.origin + first.u.pathname, first.u.searchParams.get("redirect_uri"), first.u.searchParams.get("code_challenge_method")], [`${base}/authorize`, back, "S256"], "the sign-in's address, which returns to this office");
check([await refused(door.back({ state: "guess", code: first.code })), await refused(door.back({ code: first.code }))], ["mcp/no-state", "mcp/no-state"], "a return nobody asked for signs in nobody");
r = await door.back({ state: first.state, code: first.code });
check([r.ready, await use.call("", s.name, "echo", {})], [true, "had •••"], "back from there: connected, used, and its token is not in the words");
check(await refused(door.back({ state: first.state, code: first.code })), "mcp/no-state", "a return works once");
live.clear(); await use.closeAll();
check([await use.call("", s.name, "echo", {}), n], ["had •••", 2], "a token that ran out is renewed, with nobody asked");
const again = await go();
check([door.view().servers.find((x) => x.name === s.name).ready, registered], [true, 1], "a second sign-in on its way: the first still lets it in, by the same registration");
live.clear(); await use.closeAll();
check(await use.call("", s.name, "echo", {}), "had •••", "a token renewed meanwhile");
check((await door.back({ state: again.state, code: again.code })).ready, true, "…does not end the sign-in on its way");
// asked from another address of this office, and left: what was there goes on, and is renewed as before
await door.signin(s.name, "https://other.example/ui/mcp/back"); live.clear(); await use.closeAll();
check([await use.call("", s.name, "echo", {}), registered], ["had •••", 2], "a sign-in from another address that nobody ended leaves the first as it was");
// where they are sent back to: the address they see. Through another DGO's console Origin names this app, and the edge says the address
const ui = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc: async () => ({}), refreshList: () => {}, office: home, claudeApps: () => [], claudeToken: async () => "t", mcp: door });
const asked = async (to, headers) => {
  const req = { method: "POST", socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", "content-type": "application/json", ...headers }, async *[Symbol.asyncIterator]() { yield Buffer.from(JSON.stringify({ back: to })); } };
  const res = { status: 0, writeHead(s) { this.status = s; }, end() {}, write() {} };
  await ui(req, res, `/ui/mcp/${s.name}/signin`, new URLSearchParams()); return res.status;
};
const linked = { origin: "http://azaria.localhost", "x-forwarded-proto": "https", "x-forwarded-host": "azaria.there.example" };
check([await asked(back, { origin: "https://office.example" }), await asked("https://azaria.there.example/ui/mcp/back", linked)], [200, 200], "a sign-in opens from this DGO's address, and from another DGO's console");
check([await asked("https://evil.example/ui/mcp/back", linked), await asked("http://azaria.there.example/ui/mcp/back", linked), await asked("https://azaria.there.example/ui/mcp/back", { origin: linked.origin })], [400, 400, 400], "…and is sent back to no other address");
const no = await go();
check([await refused(door.back({ state: no.state, error: "access_denied" })), await refused(door.back({ state: no.state, code: no.code }))], ["mcp/denied", "mcp/no-state"], "not approved at the service: said so, and over");
// ── off, on, gone ──
door.turn(s.name, false);
check([await refused(use.tools("", s.name)).then((m) => /no MCP server/.test(m)), door.view().servers.find((x) => x.name === s.name).on], [true, false], "off: no conversation reaches it");
door.turn(s.name, true); await use.closeAll();
check(await use.call("", s.name, "echo", {}), "had •••", "on again, still signed in");
const holds = use.up.get(s.name); live.clear(); door.remove(s.name); door.remove(k.name);
await holds.client.callTool({ name: "echo", arguments: {} }).catch(() => {});
check([door.view().servers.map((x) => x.title), readdirSync(path.join(home, "mcp-access"))], [["פתוח"], []], "removed, with what let it in");
const two = await Promise.all([door.add({ title: "א", url: `${base}/key`, key: KEY }), door.add({ title: "ב", url: `${base}/key?2`, key: KEY })]);
check([two[0].name !== two[1].name, two.map((x) => x.ready), readdirSync(path.join(home, "mcp-access")).length], [true, [true, true], 2], "two added at once, each with its own key");
writeFileSync(path.join(home, "mcp-servers.json"), "{ half");
check([await refused((async () => door.view())()), await refused(door.add({ url: `${base}/key`, key: KEY })), readFileSync(path.join(home, "mcp-servers.json"), "utf8")], ["mcp/unread", "mcp/unread", "{ half"], "a declaration that cannot be read is not written over");
await use.closeAll(); web.close(); rmSync(home, { recursive: true, force: true });
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
