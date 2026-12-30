// test_accounts.mjs — several accounts of one provider (DGO-4609, r25), through the screen's own doors, with an office's
// secrets that answer here. Run: node test_accounts.mjs   (exit 1 on a failed check)
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
const { createUi } = await import("./ui.mjs");
const { createAccounts } = await import("./accounts.mjs");

let bad = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); if (!ok) bad += 1; };
const tmp = mkdtempSync(path.join(tmpdir(), "accounts-")), file = path.join(tmp, "provider-accounts.json");
const A = "sk-first-00000001", B = "sk-second-0000002", C = "sk-third-00000003";

// ── the secrets: the provider's one place, and the accounts kept beside it
const old = [], place = { "zai-key": A }, vault = new Map(); let n = 0, down = false, source = { ZAI_API_KEY: "office-vault:zai-key" };
const call = async (url, { method, body }) => {
  if (down) throw new Error("no answer");
  const u = new URL(url), id = u.pathname.split("/")[3], b = body && JSON.parse(body), json = (o, s = 200) => new Response(JSON.stringify(o), { status: s });
  if (method === "POST") { n += 1; const iid = `${b.protocol}-${String(n).padStart(8, "0")}`; vault.set(iid, { ...b, created_at: n }); return json({ id: iid }); }
  if (method === "GET" && !id) return json({ instances: [...vault].map(([i, r]) => ({ id: i, protocol: r.protocol, label: r.label, created_at: r.created_at })) });
  if (!vault.has(id)) return json({ error: "unknown" }, 404);
  if (method === "DELETE") { vault.delete(id); return json({ ok: true }); }
  if (method === "PUT") { vault.get(id).secret = b.secret; return json({ ok: true }); }
  return json({ secret: vault.get(id).secret });
};
const rpc = async (m, a) => (m === "credentials/describe" ? { views: Object.fromEntries(a.refs.map((r) => [r, { configured: !!source[r], source: source[r] || "" }])) }
  : m === "credentials/set" ? (source[a.ref] = `office-vault:${a.value.slice(6)}`, {}) : { groups: [] });
const ui = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc, refreshList: () => {}, office: tmp, claudeApps: () => [], claudeToken: async () => "t",
  vaultSet: async (connection, value) => { place[connection] = value; }, accounts: createAccounts({ file, url: "http://vault", keyNow: async (o) => { if (down) throw new Error("no answer"); return place[o.connection]; }, forget: (o) => old.push(o.connection), call }) });
let seen = "";
async function ask(method, p, body) {
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(JSON.stringify(body)); } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = String(t || ""); }, write() {} };
  await ui(req, res, `/ui/providers${p}`, new URLSearchParams()); seen += res.text;
  return { status: res.status, data: JSON.parse(res.text || "null") };
}
const names = (d) => d.accounts.map((a) => [a.name, a.used]);

let r = await ask("GET", "");
check(r.data.cloud.find((c) => c.id === "glm").accounts, [], "one key and no accounts: as it was until now");
r = await ask("POST", "/glm/accounts", { title: "גיבוי", key: B });
check([r.status, names(r.data), place["zai-key"]], [200, [["החשבון הקודם", true], ["גיבוי", false]], A], "one more: the key that was there is kept as the first, and is still the one in use");
const [one, two] = r.data.accounts.map((a) => a.id);
r = await ask("POST", `/glm/accounts/${two}/use`, {});
check([names(r.data), place["zai-key"]], [[["החשבון הקודם", false], ["גיבוי", true]], B], "gone over: Azaria reads the other key");
r = await ask("POST", `/glm/accounts/${two}/remove`, {});
check([r.status, r.data.code, vault.size], [409, "account/used", 2], "the one in use is not removed");
await ask("POST", "/glm/key", { key: C });
check([vault.get(two).secret.key, vault.get(one).secret.key, place["zai-key"]], [C, A, C], "its key replaced: the account in use keeps the new one, the other is as it was");
r = await ask("POST", `/glm/accounts/${one}/use`, {});
check([names(r.data), place["zai-key"]], [[["החשבון הקודם", true], ["גיבוי", false]], A], "…and back to the first, with its own key");
check([(await ask("POST", "/glm/accounts", { title: "שוב", key: "x" })).status, (await ask("POST", "/glm/accounts", { title: " ", key: B })).status, vault.size], [400, 400, 2], "a key that is none, or an account with no name: nothing is kept");
check([(await ask("POST", `/deepseek/accounts/${two}/use`, {})).status, (await ask("POST", "/glm/accounts/drive_google-00000001/use", {})).status, place["deepseek-key"]], [404, 404, undefined], "another provider's account, or an account of another app, is not taken");
down = true;
r = await ask("POST", `/glm/accounts/${two}/use`, {});
check([r.status, r.data.code, place["zai-key"], (await ask("GET", "")).data.cloud.find((c) => c.id === "glm").accounts], [502, "account/vault", A, null], "secrets that do not answer: nothing changes, and the list is unknown, not empty");
down = false;
r = await ask("POST", `/glm/accounts/${two}/remove`, {});
check([names(r.data), vault.size], [[["החשבון הקודם", true]], 1], "one not in use is removed");
// ── the key there now is what says which is in use, whoever put it there
await ask("POST", "/glm/accounts", { title: "שני", key: B });
place["zai-key"] = "sk-from-elsewhere-1";
const at = (await ask("GET", "")).data.cloud.find((c) => c.id === "glm").accounts;
check(at.map((a) => a.used), [false, false], "a key changed in the secrets themselves: no account is said to be in use");
r = await ask("POST", `/glm/accounts/${at[1].id}/use`, {});
check([place["zai-key"], names(r.data), [...vault.values()].filter((v) => v.secret.key === "sk-from-elsewhere-1").length], [B, [["החשבון הקודם", false], ["שני", true], ["החשבון הקודם", false]], 1], "…and it is kept as an account before another takes its place");
await Promise.all([ask("POST", "/glm/key", { key: "sk-renewed-000001" }), ask("POST", `/glm/accounts/${one}/use`, {})]);
check([place["zai-key"], vault.get(one).secret.key, vault.get(at[1].id).secret.key], [A, A, "sk-renewed-000001"], "a new key and a move at once: each account has its own key");
check(old.length > 0 && old.every((c) => c === "zai-key"), true, "what this door kept of the old key is dropped with every change");
r = await ask("POST", "/glm/accounts", { title: "שוב", key: A });
check([r.status, r.data.code], [409, "account/same"], "the key in use is not added a second time");
// ── a provider with no key yet, and one whose key is elsewhere
r = await ask("POST", "/openai/accounts", { title: "העסק", key: B });
check([names(r.data), place["openai-key"]], [[["העסק", true]], B], "the first account of a provider with no key: in use at once");
source.ANTHROPIC_API_KEY = "settings";
r = await ask("POST", "/anthropic/accounts", { title: "עוד", key: B });
check([r.status, r.data.code, place["anthropic-key"]], [409, "account/elsewhere", undefined], "a key set in the full interface is not lost behind a new account: refused, with the way on");
check([A, B, C].some((k) => seen.includes(k) || readFileSync(file, "utf8").includes(k)), false, "no key is in any answer, nor in the file that says which is in use");

rmSync(tmp, { recursive: true, force: true });
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
