// DGO-2036: where a conversation can run — the screen's /ui/providers door. Each cloud provider says whether its
// key is there and whether it comes from the office's secrets; each computer with a local model is named as its
// link named it; and the one write — a provider's key taken from the secrets — writes the vault POINTER for one of
// the three declared connections and nothing else. Run: node test_providers.mjs
import { existsSync, mkdtempSync, mkdirSync, readdirSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";          // no Claude app here: it answers «not installed» at once
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// an office checkout with the registry the link wrote for the Dell
const office = mkdtempSync(path.join(tmpdir(), "office-"));
mkdirSync(path.join(office, ".generated", "registry"), { recursive: true });
writeFileSync(path.join(office, ".generated", "registry", "remote.portable-ubuntu.ollama.json"),
  JSON.stringify({ alias: "ollama", remote: { office: "portable-ubuntu", label: { he: "Dell", en: "Dell" } } }));
// our herd (the compiled registry): the Dell is ours under its alias; exampleu is not ours, and calls itself what we call us
writeFileSync(path.join(office, ".generated", "registry", "herd.offices.json"),
  JSON.stringify({ offices: { macbook: { aliases: [] }, dell: { aliases: ["portable-ubuntu", "portable"] } } }));
writeFileSync(path.join(office, ".generated", "registry", "remote.exampleu.ollama.json"),
  JSON.stringify({ alias: "ollama", remote: { office: "exampleu", label: { he: "המחשב של הלשכה", en: "This office" } } }));

const calls = [];
const catalog = {
  groups: [
    { id: "deepseek", name: "DeepSeek", models: [{ id: "deepseek-v4-pro" }, { id: "deepseek-v4-flash" }] },
    { id: "dgo-ollama-local", name: "Ollama", models: [{ id: "qwen3.5:4b" }] },
    { id: "dgo-ollama-portable-ubuntu", name: "Ollama", models: [{ id: "qwen3.5:4b" }, { id: "gemma4:12b" }] },
    { id: "dgo-ollama-exampleu", name: "Ollama", models: [{ id: "qwen3.5:4b" }] },
    { id: "dgo-ollama-../../etc", name: "x", models: [{ id: "m" }] },   // never a computer: not a route name
    // Z.ai's routes (msg 2597): the row is named by `glm`; `glm-coding` reads the same key and is no row of its own
    { id: "glm", name: "GLM · Z.ai", models: [{ id: "glm-5.3" }, { id: "glm-5.3-flash" }] },
    { id: "glm-coding", name: "GLM · Z.ai · Coding Plan", models: [{ id: "glm-5.3" }] },
  ],
  default: { provider: "deepseek", model: "deepseek-v4-pro" },
  routableProviders: ["deepseek", "dgo-ollama-local", "glm", "glm-coding"],
};
const rpc = async (method, args) => {
  calls.push([method, args]);
  if (method === "session/modelCatalog") return catalog;
  if (method === "credentials/describe") {
    const all = {
      DEEPSEEK_API_KEY: { configured: true, source: "office-vault:deepseek-key", writable: true },
      OPENAI_API_KEY: { configured: false, source: "env", writable: true },
      ANTHROPIC_API_KEY: { configured: true, source: "file", writable: true },   // a key typed into the full interface
      ZAI_API_KEY: { configured: true, source: "office-vault:zai-key", writable: true },
      GEMINI_API_KEY: { configured: false, source: "env", writable: true },   // offered since e50569409 (msg 4166), unset here
      OPENROUTER_API_KEY: { configured: false, source: "env", writable: true },   // offered since DGO-3871 (msg 6480), no key yet
      BINA_NET_API_KEY: { configured: false, source: "env", writable: true },   // offered since DGO-4390, no key yet
    };
    return Object.fromEntries(args.refs.map((r) => [r, all[r]]));
  }
  if (method === "credentials/set") return undefined;
  throw new Error(`unexpected ${method}`);
};
const handle = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc,
                          refreshList: () => {}, office });

// one request to the door, as the office's edge forwards it
async function call(method, p, { body, json = true, site = "same-origin" } = {}) {
  const chunks = body === undefined ? [] : [Buffer.from(typeof body === "string" ? body : JSON.stringify(body))];
  const req = {
    method, socket: { remoteAddress: "127.0.0.1" },
    headers: { "x-test-signed-in": "owner", "sec-fetch-site": site, ...(json && body !== undefined ? { "content-type": "application/json" } : {}) },
    async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; },
    on() {},
  };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  let data = null;
  try { data = JSON.parse(res.text); } catch { /* not JSON */ }
  return { status: res.status, data };
}

const got = await call("GET", "/ui/providers");
check(got.status, 200, "GET /ui/providers answers");
check(got.data.cloud.map((c) => [c.id, c.configured, c.vault, c.routable, c.models]),
  [["deepseek", true, true, true, 2], ["openai", false, false, false, 0], ["anthropic", true, false, false, 0],
   ["glm", true, true, true, 2], ["google", false, false, false, 0], ["openrouter", false, false, false, 0],
   ["bina-net", false, false, false, 0]],
  "cloud: the key's presence, whether it comes from the secrets, whether it can run, its models");
check(got.data.cloud.map((c) => c.connection), ["deepseek-key", "openai-key", "anthropic-key", "zai-key", "gemini-key", "openrouter-key", "bina-net-key"],
  "each provider's connection");
check(got.data.cloud.find((c) => c.id === "glm").name, "GLM (Z.ai)", "GLM has its row (msg 2597), by the route id the catalog uses");
// the harness's own ids, as read on azaria-hp 2026-12-20 (msg 6209, DGO-3827): DeepSeek is `deepseek-official` and
// Gemini `google-gemini` there, and both rows said «connected» with no models — each row finds its group by either name
{
  const kept = { groups: catalog.groups, routableProviders: catalog.routableProviders };
  catalog.groups = [{ id: "deepseek-official", models: [{ id: "deepseek-flash" }, { id: "deepseek-v4-pro" }] },
                    { id: "google-gemini", models: [{ id: "gemini-3.8-flash" }, { id: "gemini-3.5-flash" }] }];
  catalog.routableProviders = ["deepseek-official", "google-gemini"];
  const live = await call("GET", "/ui/providers");
  check(live.data.cloud.filter((c) => c.id === "deepseek" || c.id === "google").map((c) => [c.id, c.routable, c.models]),
    [["deepseek", true, 2], ["google", true, 2]], "the catalog's own ids (deepseek-official, google-gemini): each row finds its models (msg 6209)");
  Object.assign(catalog, kept);
}
// Every row's connection is one this app declares (the broker grants nothing else) and one the office's secrets define:
// the lease (connections export_env) skips a connection its catalog has no row for, so a key saved from this sheet
// would sit in the vault and never reach the harness (measured for zai-key, 2026-11-30)
{
  const here = path.dirname(new URL(import.meta.url).pathname);
  const declared = JSON.parse(readFileSync(path.join(here, "..", "app.json"), "utf8")).connections.map((c) => c.id);
  const secrets = path.join(here, "..", "..", "..", "platform-base", "connections", "providers");
  const defined = existsSync(secrets) ? readdirSync(secrets).filter((f) => f.endsWith(".yaml"))
    .flatMap((f) => [...readFileSync(path.join(secrets, f), "utf8").matchAll(/^- id: ([a-z0-9-]+)\s*$/gm)].map((m) => m[1])) : null;
  for (const c of got.data.cloud) {
    check(declared.includes(c.connection), true, `${c.id}: app.json declares ${c.connection}`);
    if (defined) check(defined.includes(c.connection), true, `${c.id}: the office's secrets define ${c.connection}`);
  }
}
check(got.data.local.map((l) => [l.id, l.computer.name, l.computer.here, l.computer.ours, l.models.length, l.routable]),
  [["dgo-ollama-local", "המחשב של הלשכה", true, true, 1, true], ["dgo-ollama-portable-ubuntu", "Dell", false, true, 2, false],
   ["dgo-ollama-exampleu", "exampleu · מחוץ לעדר", false, false, 1, false]],
  "local: this office; the Dell (ours, by its alias) by its own label; an office outside the herd by its id, never by the name it gave itself; a route that is not a name is no computer");
check(got.data.claude.installed, false, "the Claude app's state rides along");
check(calls.find((c) => c[0] === "credentials/describe")[1],
  { refs: ["DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ZAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "BINA_NET_API_KEY"] },
  "the seven references are described in one call — no value is read");

const models = await call("GET", "/ui/models");
check(models.data.computers, { "dgo-ollama-local": "המחשב של הלשכה", "dgo-ollama-portable-ubuntu": "Dell", "dgo-ollama-exampleu": "exampleu · מחוץ לעדר" },
  "/ui/models names each computer");

calls.length = 0;
const bound = await call("POST", "/ui/providers/openai/vault", { body: {} });
check([bound.status, bound.data], [200, { id: "openai", connection: "openai-key" }], "bind: the key is taken from the secrets");
check(calls, [["credentials/describe", { refs: ["OPENAI_API_KEY"] }], ["credentials/set", { ref: "OPENAI_API_KEY", value: "vault:openai-key" }]],
  "…by reading where its key comes from, then writing the vault pointer — never a key");

// a harness that answers without saying whether the key is there (no view for it): unknown, nothing written
const shy = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {}, office,
                       rpc: async (method, args) => { calls.push([method, args]); if (method === "credentials/describe") return {}; throw new Error(`unexpected ${method}`); } });
calls.length = 0;
{
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = String(t || ""); }, write() {} };
  await shy({ method: "POST", socket: { remoteAddress: "127.0.0.1" }, on() {}, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", "content-type": "application/json" },
              async *[Symbol.asyncIterator]() { yield Buffer.from("{}"); } }, res, "/ui/providers/openai/vault", new URLSearchParams());
  check([res.status, calls.map((c) => c[0])], [503, ["credentials/describe"]], "no view for the key: unknown, never «no key» — nothing written");
}

calls.length = 0;
const kept = await call("POST", "/ui/providers/anthropic/vault", { body: {} });
check([kept.status, calls.map((c) => c[0])], [409, ["credentials/describe"]], "a key that works from elsewhere is never replaced by the pointer");

calls.length = 0;
const evil = await call("POST", "/ui/providers/evil/vault", { body: {} });
check([evil.status, calls.length], [404, 0], "an unknown provider is refused, nothing written");
const proto = await call("POST", "/ui/providers/__proto__/vault", { body: {} });
check([proto.status, calls.length], [404, 0], "…and so is a name from the object's prototype");
const form = await call("POST", "/ui/providers/openai/vault", { body: "x=1", json: false });
check([form.status, calls.length], [415, 0], "a write that is not JSON is refused, nothing written");
const cross = await call("POST", "/ui/providers/openai/vault", { body: {}, site: "cross-site" });
check([cross.status, calls.length], [403, 0], "a write from another site is refused, nothing written");

// a harness that cannot say where a key comes from: nothing is written, and the sheet is told «unknown», not «no»
const blind = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {}, office,
                         rpc: async (method) => { calls.push([method]); throw new Error("harness down"); } });
calls.length = 0;
{
  const req = (method, p, body) => ({ method, socket: { remoteAddress: "127.0.0.1" }, on() {},
    headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body ? { "content-type": "application/json" } : {}) },
    async *[Symbol.asyncIterator]() { if (body) yield Buffer.from(body); } });
  const res = () => ({ status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = String(t || ""); }, write() {} });
  const r1 = res();
  await blind(req("POST", "/ui/providers/openai/vault", "{}"), r1, "/ui/providers/openai/vault", new URLSearchParams());
  check([r1.status, calls.map((c) => c[0])], [503, ["credentials/describe"]], "unknown where the key comes from: refused, nothing written");
  const r2 = res();
  await blind(req("GET", "/ui/providers"), r2, "/ui/providers", new URLSearchParams());
  const p = JSON.parse(r2.text);
  check(p.cloud.map((c) => [c.configured, c.vault, c.routable]),
    [[null, null, null], [null, null, null], [null, null, null], [null, null, null], [null, null, null], [null, null, null], [null, null, null]],
    "a harness that does not answer: every provider «unknown», none «not connected»");
  check(p.keys_read, false, "…and the sheet is told the keys were not read");
}

// ── a NEW KEY pasted on the screen (msg 2577, DGO-2753): straight into the provider's connection in the office's
// secrets, the provider pointed there, and the key in no answer, no log and no address
{
  const KEY = "sk-test-0123456789abcdefKEY";
  const writes = [];
  let vaultFails = false;
  const said = [];                                                    // everything the process prints meanwhile
  const real = { error: console.error, log: console.log, warn: console.warn };
  for (const k of ["error", "warn"]) console[k] = (...a) => { said.push(a.join(" ")); };
  const keyed = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {},
                           office, rpc,
                           vaultSet: async (connection, value) => {
                             writes.push([connection, value]);
                             if (vaultFails) throw new Error(`vault refused ${value}`);   // even an error that names the key
                           } });
  async function put(id, body, { json = true, site = "same-origin" } = {}) {
    const raw = typeof body === "string" ? body : JSON.stringify(body);
    const req = { method: "POST", socket: { remoteAddress: "127.0.0.1" }, on() {},
      headers: { "x-test-signed-in": "owner", "sec-fetch-site": site, ...(json ? { "content-type": "application/json" } : {}) },
      async *[Symbol.asyncIterator]() { yield Buffer.from(raw); } };
    const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = String(t || ""); }, write() {} };
    await keyed(req, res, `/ui/providers/${id}/key`, new URLSearchParams());
    return res;
  }

  calls.length = 0;
  let r = await put("deepseek", { key: `  ${KEY}\n` });
  check([r.status, JSON.parse(r.text)], [200, { id: "deepseek", connection: "deepseek-key", configured: true, vault: true }],
    "a new key: stored, and the row is told it comes from the office's secrets");
  check(writes, [["deepseek-key", KEY]], "…written once, trimmed, into the provider's OWN connection");
  check(calls.filter((c) => c[0] === "credentials/set"), [["credentials/set", { ref: "DEEPSEEK_API_KEY", value: "vault:deepseek-key" }]],
    "…and the provider points at that connection — the pointer, never the key");
  check(r.text.includes(KEY), false, "…the answer never carries the key");

  writes.length = 0; calls.length = 0;
  r = await put("glm", { key: KEY });
  check([r.status, JSON.parse(r.text)], [200, { id: "glm", connection: "zai-key", configured: true, vault: true }],
    "GLM's key (msg 2597): stored in its own connection, the row told it comes from the secrets");
  check([writes, calls.filter((c) => c[0] === "credentials/set")],
    [[["zai-key", KEY]], [["credentials/set", { ref: "ZAI_API_KEY", value: "vault:zai-key" }]]],
    "…and both Z.ai routes' reference points there");

  writes.length = 0; calls.length = 0;
  r = await put("anthropic", { key: KEY });
  check([r.status, writes.length, calls.some((c) => c[0] === "credentials/set" && c[1].value === "vault:anthropic-key")], [200, 1, true],
    "a key typed earlier into the full interface is REPLACED by the new one — that is the update");

  for (const [what, body] of [["too short", { key: "sk-1" }], ["two words", { key: "sk-test one two" }], ["a pointer", { key: "vault:deepseek-key" }],
                              ["too long", { key: "k".repeat(600) }], ["not a string", { key: 12345678901 }], ["no key", {}]]) {
    writes.length = 0; calls.length = 0;
    r = await put("deepseek", body);
    check([r.status, writes.length, calls.length], [400, 0, 0], `${what}: refused, nothing written`);
  }
  writes.length = 0; calls.length = 0;
  for (const id of ["evil", "__proto__"]) {
    r = await put(id, { key: KEY });
    check([r.status, writes.length, calls.length], [404, 0, 0], `${id}: no such provider, nothing written`);
  }
  r = await put("deepseek", `key=${KEY}`, { json: false });
  check([r.status, writes.length], [415, 0], "a write that is not JSON is refused, nothing written");
  r = await put("deepseek", { key: KEY }, { site: "cross-site" });
  check([r.status, writes.length], [403, 0], "a write from another site is refused, nothing written");

  vaultFails = true; writes.length = 0; calls.length = 0;
  r = await put("openai", { key: KEY });
  check([r.status, r.text.includes(KEY), calls.some((c) => c[0] === "credentials/set")], [502, false, false],
    "the secrets refuse it: said in the door's own words (no key), and the provider is not pointed anywhere");

  for (const k of ["error", "warn"]) console[k] = real[k];
  check(said.some((s) => s.includes(KEY)), false, "nothing the process printed carries the key");
}

rmSync(office, { recursive: true, force: true });
console.log(failed ? `FAILED ${failed}` : "PASS");
process.exit(failed ? 1 : 0);
