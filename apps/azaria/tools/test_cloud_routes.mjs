// DGO-3827: every cloud provider of the office is a route of the agent, and a route offers every model its
// catalog ships (tools/cloud-routes.mjs, filled by tools/llm-routes.mjs on every pass). Checked here on a
// catalog written to a scratch folder in pi-ai's own shape (`providers/data/<provider>.json`: per api, a
// `chat:<id>` map), and on the live settings layer's shape as read on azaria-hp 2026-12-20 — no `anthropic`
// route, google-gemini with two hand models, glm with its curated list:
//   1. catalogModels reads every chat model once, in order, with the fields a hand entry carries;
//   2. the plan creates `anthropic` with its key reference and no `models` (the adapter serves the whole
//      installed catalog), appends to google-gemini only the catalog models it lacks, and leaves its two
//      models, its fields and the glm route exactly as they are;
//   3. a native route that does carry a list gets bare `{id}` entries (each defaults from the catalog);
//   4. applied once, the plan has nothing left to do (a pass a minute writes nothing more);
//   5. a route in somebody's own shape or set to null (the owner's «no»), and a row whose catalog is empty,
//      are not touched or created; a model listed as a bare string counts as listed;
//   6. where the harness is installed (the azaria image): its adapter's catalog ships models for every row,
//      and the plan applied with the harness's own YAML library creates and appends while comments, anchors
//      and other routes stay, applies nothing the second time, and skips — never throws on — a route reached
//      through an alias or a `models` list another route shares (the second reader);
//   7. a row with a live catalog (OpenRouter, DGO-3871): OpenRouter's /api/v1/models reply is read into the models the
//      agent can use (text out, tools, never a router) with their fields and prices; its route is created with its
//      api, endpoint and a list — the installed ids bare, a live-only id (Glimmer 1.5) with its own fields — a model
//      OpenRouter starts serving is appended on the next read, one it stops serving is never removed, and the cost
//      meter's price book takes the live price first.
// Run: node test_cloud_routes.mjs   (exit 1 on a failed check).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { CLOUD, LIVE_MAX_TOKENS, apply, catalogDir, catalogModels, catalogPrices, liveCatalog, machineWrote, plan, priceBook } from "./cloud-routes.mjs";

let failed = 0;
const check = (name, ok, detail) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok || detail === undefined ? "" : ` — ${JSON.stringify(detail)}`}`);
  if (!ok) failed += 1;
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cloud-routes-"));
const entry = (id, name, extra = {}) => ({ id, name, type: "chat", contextWindow: 1048576, maxTokens: 65536, input: ["text", "image"], cost: { input: 1 }, ...extra });
fs.writeFileSync(path.join(dir, "anthropic.json"), JSON.stringify({ "anthropic-messages": {
  "chat:claude-opus-5-5": entry("claude-opus-5-5", "Claude Opus 5.5"),
  "chat:claude-sonnet-5-5": entry("claude-sonnet-5-5", "Claude Sonnet 5.5"),
  "image:claude-draw": { id: "claude-draw", type: "image" },
} }));
fs.writeFileSync(path.join(dir, "google.json"), JSON.stringify({ "google-generative-ai": {
  "chat:gemini-3.5-flash": entry("gemini-3.5-flash", "Gemini 3.5 Flash"),
  "chat:gemini-3.8-flash": entry("gemini-3.8-flash", "Gemini 3.8 Flash"),
  "chat:gemini-4-argon": entry("gemini-4-argon", "Gemini 4 Argon", { maxTokens: 0 }),
} }));
fs.writeFileSync(path.join(dir, "openai.json"), JSON.stringify({
  "openai-decisions": { "chat:gpt-6-sol": entry("gpt-6-sol", "GPT-6 Sol") },
  "openai-responses": { "chat:gpt-6-sol": entry("gpt-6-sol", "GPT-6 Sol"), "chat:gpt-6-luna": entry("gpt-6-luna", "GPT-6 Luna") },
}));
const models = (p) => catalogModels(dir, p);

// 1
check("catalogModels: chat models only, once each, in order, a hand entry's fields",
  same(models("openai").map((m) => m.id), ["gpt-6-sol", "gpt-6-luna"])
  && same(models("anthropic").map((m) => m.id), ["claude-opus-5-5", "claude-sonnet-5-5"])
  && same(models("google")[2], { id: "gemini-4-argon", name: "Gemini 4 Argon", contextWindow: 1048576, input: ["text", "image"] })
  && same(models("nobody"), []), models("google"));

// the live layer's shape (azaria-hp, 2026-12-20)
const gem = [
  { id: "gemini-3.8-flash", name: "Gemini 3.8 Flash", contextWindow: 1048576, maxTokens: 65536, input: ["text", "image"] },
  { id: "gemini-3.5-flash", name: "Gemini 3.5 Flash", contextWindow: 1048576, maxTokens: 65536, input: ["text", "image"] },
];
const live = {
  glm: { displayName: "GLM · Z.ai", api: "openai-completions", apiKeyEnv: "ZAI_API_KEY", models: [{ id: "glm-5.4" }] },
  "google-gemini": { displayName: "Google Gemini", api: "google-generative-ai", baseURL: "https://generativelanguage.googleapis.com/v1beta", apiKeyEnv: "GEMINI_API_KEY", models: gem },
  "dgo-ollama-portable-ubuntu": { displayName: "מודל מקומי · portable-ubuntu", models: [{ id: "qwen3.5:4b" }] },
};
const p = plan(live, models);
// 2
check("anthropic is created with its key reference and no models list (the whole installed catalog)",
  same(p.create.anthropic, { displayName: "Anthropic · Claude", apiKeyEnv: "ANTHROPIC_API_KEY" }), p.create);
check("google-gemini gets only the catalog models it lacks, appended; its own two and its fields stay",
  same((p.models["google-gemini"] || []).map((m) => m.id), ["gemini-4-argon"]) && !p.fields["google-gemini"] && !p.create["google-gemini"], p);
check("glm and the local route are not touched", !("glm" in p.create) && !("glm" in p.fields) && !("glm" in p.models)
  && !Object.keys(p.create).concat(Object.keys(p.models), Object.keys(p.fields)).some((k) => k.startsWith("dgo-ollama-")), p);

// 3
const listed = plan({ anthropic: { apiKeyEnv: "ANTHROPIC_API_KEY", models: [{ id: "claude-opus-5-5", contextWindow: 200000 }] } }, models);
check("a native route with its own list gets the catalog's other models as bare ids, and its missing field",
  same(listed.models.anthropic, [{ id: "claude-sonnet-5-5" }]) && same(listed.fields.anthropic, { displayName: "Anthropic · Claude" }), listed);

// 4 — apply the plan the way llm-routes.mjs does (create, add fields, append models), then plan again
const applyJson = (cur, pl) => {
  const out = JSON.parse(JSON.stringify(cur));
  for (const [n, r] of Object.entries(pl.create)) out[n] = r;
  for (const [n, f] of Object.entries(pl.fields)) Object.assign(out[n], f);
  for (const [n, l] of Object.entries(pl.models)) out[n].models.push(...l);
  return out;
};
const after = applyJson(live, p);
const again = plan(after, models);
check("applied once, nothing is left to do", !Object.keys(again.create).length && !Object.keys(again.fields).length && !Object.keys(again.models).length, again);
check("applied, google-gemini still begins with its own two models, unchanged", same(after["google-gemini"].models.slice(0, 2), gem));

// 5 — on the scratch catalog, where each of these rows WOULD be created
const odd = plan({ anthropic: "somebody's own", openai: null }, models);
check("somebody's own shape is left, and a route set to null (the owner's «no») is not created",
  !("anthropic" in odd.create) && !("openai" in odd.create) && !("anthropic" in odd.fields) && !("openai" in odd.fields), odd);
const empty = plan({}, (prov) => (prov === "anthropic" ? [] : models(prov)));
check("a row whose catalog ships nothing creates no route", !("anthropic" in empty.create) && "openai" in empty.create, empty.create);
const strings = plan({ "google-gemini": { models: ["gemini-3.5-flash", { id: "gemini-3.8-flash" }] } }, models);
check("a model listed as a bare string counts as listed", same((strings.models["google-gemini"] || []).map((m) => m.id), ["gemini-4-argon"]), strings.models);
check("every row names a key reference and a display name",
  Object.values(CLOUD).every((r) => /^[A-Z][A-Z0-9_]*_API_KEY$/.test(r.apiKeyEnv) && r.displayName));

// 6 — the installed catalog, and the YAML edit with the harness's own library (both only in the azaria image)
const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const real = catalogDir(PNPM);
if (real) {
  for (const [id, row] of Object.entries(CLOUD)) {
    const got = catalogModels(real, row.catalog);
    check(`the installed adapter's catalog ships models for ${id} (${row.catalog})`, got.length > 0, got.length);
  }
} else console.log("-    the installed catalog: the harness is not installed here (the azaria image checks it)");
let YAML = null;
try {
  const d = fs.readdirSync(PNPM).find((x) => /^yaml@\d/.test(x));
  if (d) YAML = (await import(path.join(PNPM, d, "node_modules", "yaml", "dist", "index.js"))).default;
} catch { YAML = null; }
if (YAML) {
  const text = [
    "# the user's layer",
    "- id: llm-pi-ai",
    "  config:",
    "    providers:",
    "      glm: {apiKeyEnv: ZAI_API_KEY, models: [{id: glm-5.4, reasoningEfforts: &a1 {low: low}}, {id: glm-4.7, reasoningEfforts: *a1}]}",
    "      google-gemini:",
    "        displayName: Google Gemini   # the owner's comment",
    "        apiKeyEnv: GEMINI_API_KEY",
    "        models: [{id: gemini-3.8-flash}]",
    "- id: agent-default-model",
    "  config: {provider: glm, model: glm-5.4}",
    "",
  ].join("\n");
  const base = [0, "config", "providers"];
  const doc = YAML.parseDocument(text);
  const now = doc.toJS()[0].config.providers;
  const done = apply(doc, base, plan(now, models), YAML);
  const after = doc.toJS()[0].config.providers;
  const out = String(doc);
  check("YAML: anthropic created with no models, gemini gets its missing two appended, glm and its anchors kept",
    same(after.anthropic, { displayName: "Anthropic · Claude", apiKeyEnv: "ANTHROPIC_API_KEY" })
    && same(after["google-gemini"].models.map((m) => m.id), ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-4-argon"])
    && same(after.glm, now.glm) && out.includes("&a1") && out.includes("# the owner's comment") && !done.skipped.length, { done, out });
  const twice = apply(doc, base, plan(doc.toJS()[0].config.providers, models), YAML);
  check("YAML: a second pass applies nothing", !Object.keys(twice.create).length && !Object.keys(twice.fields).length && !Object.keys(twice.models).length, twice);
  // the second reader: a route reached through an alias, or a list another route shares, is skipped — never a throw
  const aliased = YAML.parseDocument([
    "- id: llm-pi-ai",
    "  config:",
    "    providers:",
    "      base: &g {apiKeyEnv: GEMINI_API_KEY, models: &m [{id: gemini-3.8-flash}]}",
    "      google-gemini: *g",
    "      openai: {apiKeyEnv: OPENAI_API_KEY, models: *m}",
    "",
  ].join("\n"));
  let thrown = null, odd2 = null;
  try { odd2 = apply(aliased, base, plan(aliased.toJS()[0].config.providers, models), YAML); } catch (e) { thrown = e.message; }
  const back = aliased.toJS()[0].config.providers;
  check("YAML: an aliased route and a shared list are skipped and named, nothing else changes, no throw",
    thrown === null && odd2.skipped.length >= 2 && same(back.base.models.map((m) => m.id), ["gemini-3.8-flash"])
    && same(back.openai.models.map((m) => m.id), ["gemini-3.8-flash"]), { thrown, odd2, back });
} else console.log("-    the YAML edit: the harness's YAML library is not installed here (the azaria image checks it)");

// 7 — a row with a live catalog (OpenRouter, DGO-3871): pi-ai's openrouter.json in its own mixed shape (an
// anthropic-messages model beside openai-completions ones, a router, a model OpenRouter no longer serves), and
// OpenRouter's /api/v1/models reply in its own shape (prices per token as strings, routers at "-1")
fs.writeFileSync(path.join(dir, "openrouter.json"), JSON.stringify({
  "anthropic-messages": { "chat:anthropic/claude-opus-5.5": entry("anthropic/claude-opus-5.5", "Anthropic: Claude Opus 5.5", { cost: { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 } }) },
  "openai-completions": {
    "chat:meta/muse-glimmer-30b": entry("meta/muse-glimmer-30b", "Meta: Muse Glimmer 30B", { cost: { input: 0.3, output: 1.2, cacheRead: 0.04 } }),
    "chat:openrouter/auto": entry("openrouter/auto", "Auto Router", { cost: { input: 0, output: 0 } }),
    "chat:openai/gpt-retired": entry("openai/gpt-retired", "OpenAI: GPT Retired", { cost: { input: 9, output: 9 } }),
    "chat:z-ai/glm-5.4": entry("z-ai/glm-5.4", "Z.ai: GLM 5.4", { cost: { input: 1, output: 3 } }),
  },
  "openrouter-images": { "image:black-forest-labs/flux": { id: "black-forest-labs/flux", type: "image" } },
}));
const tools = ["tools", "tool_choice", "reasoning", "max_tokens"];
const card = (id, name, extra = {}) => ({ id, name, context_length: 131072, architecture: { input_modalities: ["text"], output_modalities: ["text"] },
  pricing: { prompt: "0.000001", completion: "0.000002" }, top_provider: { max_completion_tokens: 16384 }, supported_parameters: tools, ...extra });
const reply = { data: [
  card("meta/muse-glimmer-1.5", "Meta: Muse Glimmer 1.5", { context_length: 1048576, top_provider: { context_length: 1048576, max_completion_tokens: 943718 },
    architecture: { input_modalities: ["text", "image", "video"], output_modalities: ["text"] },
    pricing: { prompt: "0.0000003", completion: "0.0000012", input_cache_read: "0.00000004" },
    reasoning: { mandatory: true, supported_efforts: ["xhigh", "high", "medium", "low"] } }),
  card("meta/muse-glimmer-30b", "Meta: Muse Glimmer 30B"),
  card("anthropic/claude-opus-5.5", "Anthropic: Claude Opus 5.5", { pricing: { prompt: "0.000004", completion: "0.00002", input_cache_read: "0.0000002", input_cache_write: "0.000005" } }),
  card("z-ai/glm-5.4", "Z.ai: GLM 5.4"),
  card("openrouter/auto", "Auto Router", { pricing: { prompt: "-1", completion: "-1" } }),
  card("nvidia/switchyard", "NVIDIA: Switchyard", { pricing: { prompt: "-1", completion: "-1" } }),
  card("some/no-tools", "No tools", { supported_parameters: ["max_tokens"] }),
  card("some/painter", "Paints", { architecture: { input_modalities: ["text"], output_modalities: ["image"] } }),
  { id: 42 }, null,
] };
const lc = liveCatalog(reply);
check("liveCatalog: the models the agent can use (text out, tools, no router), the rest skipped",
  same(lc.models.map((m) => m.id), ["meta/muse-glimmer-1.5", "meta/muse-glimmer-30b", "anthropic/claude-opus-5.5", "z-ai/glm-5.4"])
  && same(lc.skip, ["openrouter/auto", "nvidia/switchyard", "some/no-tools", "some/painter"]), lc);
check("liveCatalog: a live model's fields — its context, its cap kept to LIVE_MAX_TOKENS, pi-ai's input kinds, its efforts",
  same(lc.models[0], { id: "meta/muse-glimmer-1.5", name: "Meta: Muse Glimmer 1.5", contextWindow: 1048576, maxTokens: LIVE_MAX_TOKENS,
                       input: ["text", "image"], reasoningEfforts: { low: "low", medium: "medium", high: "high", xhigh: "xhigh" } })
  && lc.models[1].maxTokens === 16384 && !("reasoningEfforts" in lc.models[1]), lc.models[0]);
check("liveCatalog: prices in USD per 1M tokens, routers unpriced",
  same(lc.prices["meta/muse-glimmer-1.5"], { input: 0.3, output: 1.2, cacheRead: 0.04 })
  && same(lc.prices["anthropic/claude-opus-5.5"], { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 }) && !lc.prices["openrouter/auto"], lc.prices);
check("liveCatalog: a reply that is not a catalog is no model", same(liveCatalog(null), { models: [], skip: [], prices: {} }) && same(liveCatalog({ data: "x" }).models, []));

const planSize = (pl) => Object.keys(pl.create).length + Object.keys(pl.fields).length + Object.keys(pl.models).length;
const ROW = { openrouter: CLOUD.openrouter };
const before = plan({}, models, ROW, () => null);
const decl = { displayName: "OpenRouter", apiKeyEnv: "OPENROUTER_API_KEY", api: "openai-completions", baseURL: "https://openrouter.ai/api/v1" };
check("live row, not read yet: the route is created with its api, endpoint and key reference, and the installed catalog minus the router, bare",
  same(Object.fromEntries(Object.entries(before.create.openrouter || {}).filter(([k]) => k !== "models")), decl)
  && same(before.create.openrouter.models, [{ id: "anthropic/claude-opus-5.5" }, { id: "meta/muse-glimmer-30b" }, { id: "openai/gpt-retired" }, { id: "z-ai/glm-5.4" }]), before);
const liveFn = (cat) => (id) => (id === "openrouter" ? cat : null);
const now2 = plan({}, models, ROW, liveFn(lc));
check("live row, read: what OpenRouter serves now — installed ids bare, a live-only id (Glimmer 1.5) with its fields; no router, nothing retired",
  same(now2.create.openrouter.models.map((m) => m.id), ["anthropic/claude-opus-5.5", "meta/muse-glimmer-30b", "z-ai/glm-5.4", "meta/muse-glimmer-1.5"])
  && same(now2.create.openrouter.models[0], { id: "anthropic/claude-opus-5.5" }) && same(now2.create.openrouter.models[3], lc.models[0])
  && !("live" in now2.create.openrouter) && !("catalog" in now2.create.openrouter), now2.create);
const after2 = applyJson({}, now2);
check("live row: applied once, nothing is left to do", !planSize(plan(after2, models, ROW, liveFn(lc))));
const newer = liveCatalog({ data: [...reply.data, card("meta/muse-glimmer-2", "Meta: Muse Glimmer 2")] });
const grown = plan(after2, models, ROW, liveFn(newer));
check("live row: a model OpenRouter starts serving is appended on the next read, with no code edit — and only it",
  same((grown.models.openrouter || []).map((m) => m.id), ["meta/muse-glimmer-2"]) && !planSize({ ...grown, models: {} }), grown);
const shrunk = plan(after2, models, ROW, liveFn(liveCatalog({ data: reply.data.slice(1) })));
check("live row: a model OpenRouter stops serving is never removed here (additive)", !planSize(shrunk), shrunk);
const bare = plan({ openrouter: { apiKeyEnv: "OPENROUTER_API_KEY" } }, models, ROW, liveFn(lc));
check("live row: a hand route with no list gets the list and the fields it lacks — its own key reference stays",
  same(Object.keys(bare.fields.openrouter || {}).sort(), ["api", "baseURL", "displayName", "models"]) && bare.fields.openrouter.models.length === 4, bare);
check("live row: the owner's «no» (null) stays", !planSize(plan({ openrouter: null }, models, ROW, liveFn(lc))));
check("catalogPrices: the installed catalog's chat prices per 1M, never a router's",
  same(catalogPrices(dir, "openrouter")["meta/muse-glimmer-30b"], { input: 0.3, output: 1.2, cacheRead: 0.04 }) && !catalogPrices(dir, "openrouter")["openrouter/auto"]);
const book = priceBook(liveFn(lc), (p) => catalogPrices(dir, p));
check("priceBook: the live price first, the installed one for an id the live catalog does not price",
  same(Object.keys(book), Object.keys(CLOUD).filter((id) => id === "openrouter" || Object.keys(CLOUD[id].catalog ? catalogPrices(dir, CLOUD[id].catalog) : {}).length)) && same(book.openrouter["meta/muse-glimmer-1.5"], { input: 0.3, output: 1.2, cacheRead: 0.04 })
  && book.openrouter["meta/muse-glimmer-30b"].input === 1 && book.openrouter["openai/gpt-retired"].input === 9, book);
{
  const paid = fs.mkdtempSync(path.join(os.tmpdir(), "cloud-prices-"));
  for (const [f, id, cost] of [["anthropic", "claude-opus-5-5", { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 }], ["google", "gemini-3.8-flash", { input: 1, output: 3 }], ["openai", "gpt-6-sol", { input: 2, output: 8 }]])
    fs.writeFileSync(path.join(paid, `${f}.json`), JSON.stringify({ api: { [`chat:${id}`]: entry(id, id, { cost }) } }));
  const own = priceBook(() => null, (p) => catalogPrices(paid, p));
  check("priceBook: Claude, Gemini and OpenAI by their own keys are priced from the installed catalog, with no live one (DGO-3360)",
    same(own, { anthropic: { "claude-opus-5-5": { input: 4, output: 20, cacheRead: 0.2, cacheWrite: 5 } }, openai: { "gpt-6-sol": { input: 2, output: 8 } }, "google-gemini": { "gemini-3.8-flash": { input: 1, output: 3 } } }), own);
  fs.rmSync(paid, { recursive: true, force: true });
}

// 8 — Bina Net (DGO-4390): a live row with no catalog of pi-ai's. The card is dgo-cloud/router.py's `models()` shape
const NET = { "bina-net": CLOUD["bina-net"] };
const net = liveCatalog({ object: "list", data: [{ id: "deepseek-v4-pro", object: "model", owned_by: "deepseek", name: "DeepSeek V4 Pro",
  pricing: { prompt: "0.000001452000", completion: "0.000004356000", input_cache_read: "0.000000048400" },
  supported_parameters: ["max_tokens", "tools"], architecture: { input_modalities: ["text"], output_modalities: ["text"] },
  context_length: 1000000, top_provider: { max_completion_tokens: 384000 }, reasoning: { supported_efforts: ["high", "max"] } }] });
check("bina-net: until its live catalog was read there is no route", !planSize(plan({}, models, NET, () => null)));
const netPlan = plan({}, models, NET, () => net);
check("bina-net: read, the route carries its address, its key's reference, DeepSeek's thinking on the wire, and the model whole",
  same(netPlan.create["bina-net"], { displayName: "Bina Net", apiKeyEnv: "BINA_NET_API_KEY", api: "openai-completions",
    baseURL: CLOUD["bina-net"].live.replace(/\/models$/, ""), maxRequestImageBytes: 8388608, compat: CLOUD["bina-net"].compat,
    models: [{ id: "deepseek-v4-pro", name: "DeepSeek V4 Pro", contextWindow: 1000000, maxTokens: 65536, input: ["text"],
               reasoningEfforts: { high: "high", max: "max" } }] })
  && CLOUD["bina-net"].compat.thinkingFormat === "deepseek", netPlan);
check("bina-net: applied once, nothing is left to do", !planSize(plan(applyJson({}, netPlan), models, NET, () => net)));

// 8 — whose each part is: the machine's own record beside the settings (DGO-4613)
const none = { create: {}, fields: {}, models: {} };
const first = machineWrote({}, { create: { openai: {} }, fields: { gem: { api: "x" } }, models: { gem: [{ id: "g-2" }] } }, ["local-a"], ["openai", "gem", "local-a", "his"]);
check("the machine's record names what it wrote, and not the provider a person added",
  same(first, { "local-a": "all", openai: "all", gem: { fields: ["api"], models: ["g-2"] } }), first);
const second = machineWrote(first, { ...none, fields: { openai: { api: "y" } }, models: { gem: [{ id: "g-3" }] } }, [], ["openai", "gem", "his"]);
check("the record grows, a part that is gone leaves it, and one wholly the machine's stays so",
  same(second, { openai: "all", gem: { fields: ["api"], models: ["g-2", "g-3"] } }), second);
check("a pass that wrote nothing changes nothing, and a broken record starts again", same(machineWrote(second, none, [], ["openai", "gem"]), second) && same(machineWrote("x", none, [], []), {}));
const writer = fs.readFileSync(new URL("./llm-routes.mjs", import.meta.url), "utf8");
check("the writer keeps it on every pass, never on a dry run", /machineWrote\(had, done, Object\.keys\(routes\), all\)/.test(writer) && /if \(!DRY && JSON\.stringify\(wrote\)/.test(writer));

fs.rmSync(dir, { recursive: true, force: true });
console.log(failed ? `${failed} FAILED` : "all passed");
process.exit(failed ? 1 : 0);
