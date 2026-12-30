// cloud-routes.mjs — every cloud AI provider of the office is a route of the agent, and a route offers
// every model its provider's catalog ships (DGO-3827, the owner's msg 6209: «כל ספק ai … ברגע שאני שם ספק
// … אני ישר יכול להשתמש בכל המודלים העדכניים שהוא מציע וכל הזמן מתעדכן למודלים החדשים»).
//
// WHY. The owner put a Claude key in the vault (ANTHROPIC_API_KEY → vault:anthropic-key, bound) and the
// providers sheet still offered no Claude model: the harness had no `anthropic` route at all. The routes
// it did have — glm, glm-coding, google-gemini — had each been typed by hand into the live settings layer
// on the volume (/data/dsh/profiles/bina/cordis.patch.yml), with a hand list of models: Gemini's said two
// (gemini-3.8-flash, gemini-3.5-flash) while the installed catalog ships 23. Nothing in the repo declared
// any of them, so a provider nobody had typed in did not exist.
//
// WHAT. The harness's pi-ai adapter ships pi-ai's catalog (`providers/data/<provider>.json` in the
// adapter's own @earendil-works/pi-ai): measured 2026-12-20 on azaria-hp, 18 Anthropic models (claude-
// opus-5-5, claude-fable-5-2, claude-sonnet-5-5, claude-haiku-5-5 …), 23 Google, 44 OpenAI. A harness
// update brings the newer catalog. Each row of CLOUD below is one route, filled on every pass of
// tools/llm-routes.mjs:
//   · a route whose id IS its catalog's provider id (anthropic, openai) is written with its key
//     reference and NO `models`: the adapter then serves the whole installed catalog, every field right,
//     and the next harness update's models with no edit (the adapter README, «Resolve the model catalog»);
//   · a route declared under another id (google-gemini: the id the relay, the sheet and the sessions
//     already use) keeps every model it lists, as it is, and gets each catalog chat model it lacks
//     appended (id, name, contextWindow, maxTokens, input — the fields its hand entries carry).
// Additive only: a field or a model already on a route is never changed or removed here. A route the
// owner set to null (`anthropic: null`) is his «no» and is left so; a catalog model he deleted from a
// route's list comes back on the next pass (to leave a provider out, null its route). The GLM routes are
// no rows: their list is newer than pi-ai's zai catalog (glm-5.4, glm-5v-turbo), every model on it has
// its own compaction row (DGO-3663), and pi-ai has no catalog for Z.ai's international coding endpoint.
// A route this writer would have to reach through a YAML alias (`google-gemini: *x`, `models: *y`) or an
// anchored list another route shares is skipped with a line in the log, never edited through the alias.
// The key is never read here: `apiKeyEnv` is a reference the harness resolves per request (the
// vault-key plugin, `vault:<connection>`), and a route whose key resolves to nothing is not routable,
// so it offers nothing to pick.
//
// OPENROUTER (DGO-3871, the owner's msg 6480: «שיעבוד חלק מהרגע שאני שם את הטוקן … glimmer 1.5 של מטא דרך open
// router וגם כל שאר המודלים שהם מציעים»). A gateway with a LIVE catalog: GET https://openrouter.ai/api/v1/models,
// public, 479 models on 2026-12-20, among them meta/muse-glimmer-1.5, which the installed pi-ai catalog (0.2.2-rc.3,
// ~400 OpenRouter chat models) does not ship yet. A row with `live` is filled from both:
//   · its route ALWAYS carries a `models` list — the adapter serves a model the installed catalog lacks only from
//     a list, and only on a route that names its `api` (pi-ai's openrouter catalog is mixed: 20 models on
//     anthropic-messages at https://openrouter.ai/api, the rest on openai-completions at …/api/v1, so an
//     uncataloged model has no protocol of its own; dsh-llm-pi-ai catalog.ts resolveEntry). Hence the row's `api`
//     and `baseURL`: every model of the route speaks Chat Completions at /api/v1, which OpenRouter serves for all
//     of them; a repointed anthropic entry keeps its catalog fields and gets pi-ai's OpenRouter compat by its URL;
//   · the list is what OpenRouter serves NOW that the agent can use: text out, `tools` in its supported
//     parameters (the agent cannot work without tools — the same rule as an Ollama's in llm-routes.mjs), and no
//     router. An id the installed catalog ships is listed bare (`{id}`: every field defaults from the catalog —
//     protocol quirks, reasoning levels, cost); a live-only id carries the live catalog's fields. Until the live
//     catalog has been read once, the installed catalog minus the routers is the list, and the live models are
//     appended on a later pass — additively, like every other append here;
//   · NO MODEL SWITCH (context/dgo/azaria.md §4.4, the owner's rule): OpenRouter answers with another model only
//     when a request carries a `models` array or names a router (its docs, read 2026-12-20). pi-ai's Chat
//     Completions request never sends `models` or `route`, and the routers — `openrouter/*` (auto, free, fusion …)
//     and whatever the live catalog prices at "-1" — are never put on the route. Its per-request `provider` object
//     cannot be set: the adapter withholds `openRouterRouting`. Which host serves the SAME model stays OpenRouter's.
// A live model's output cap is kept to LIVE_MAX_TOKENS: a configured maxTokens is sent as the request's default, and
// OpenRouter refuses a request whose cap the account's credit could not pay for (Glimmer 1.5 says 943,718).
import fs from "node:fs";
import path from "node:path";

// route id → its catalog (pi-ai provider id) and what a new route is written with
export const CLOUD = {
  anthropic: { catalog: "anthropic", displayName: "Anthropic · Claude", apiKeyEnv: "ANTHROPIC_API_KEY" },
  openai: { catalog: "openai", displayName: "OpenAI", apiKeyEnv: "OPENAI_API_KEY" },
  "google-gemini": { catalog: "google", displayName: "Google Gemini", apiKeyEnv: "GEMINI_API_KEY",
                     api: "google-generative-ai", baseURL: "https://generativelanguage.googleapis.com/v1beta" },
  openrouter: { catalog: "openrouter", live: "https://openrouter.ai/api/v1/models", displayName: "OpenRouter",
                apiKeyEnv: "OPENROUTER_API_KEY", api: "openai-completions", baseURL: "https://openrouter.ai/api/v1" },
  // «רשת עזריה» (DGO-4390): the office's own Bina Net account — its key (`dk_…`) pays for the models Bina serves
  // (apps/dgo-cloud/router.py). No catalog of pi-ai's: the live one is the whole list, and until it answers there is
  // no route. `compat` is DeepSeek's own: pi-ai knows DeepSeek by its address, and these models answer at ours.
  "bina-net": { live: "https://dgo-llm.bina-solutions.digital-office.co.il/v1/models", displayName: "Bina Net",
                apiKeyEnv: "BINA_NET_API_KEY", api: "openai-completions",
                baseURL: "https://dgo-llm.bina-solutions.digital-office.co.il/v1",
                maxRequestImageBytes: 8388608,      // the router takes a body of 16 MB (router.py MAX_BODY)
                compat: { thinkingFormat: "deepseek", requiresReasoningContentOnAssistantMessages: true,
                          maxTokensField: "max_tokens", supportsDeveloperRole: false, supportsStore: false } },
};
// What a row says that is not the route's own configuration.
const ROW_ONLY = ["catalog", "live"];
// A model that picks another model by design (OpenRouter's auto, free, fusion …): never on a route.
const ROUTER = /^openrouter\//;
export const LIVE_MAX_TOKENS = 65536;
// pi-ai's input kinds, and its thinking levels (dsh-llm-pi-ai THINKING_LEVELS) — a live model offers what it supports
const INPUTS = ["text", "image"];
const LEVELS = ["minimal", "low", "medium", "high", "xhigh", "max"];

// OpenRouter's /api/v1/models reply → { models: the ones a route may offer, with the fields a hand entry carries;
// skip: every other id it names (a router, no tools, no text out); prices: USD per 1M tokens by id, for the cost
// meter (cost-meter/lib/pricing.js reads them from llm-routes' price book) }. Anything unreadable is left out.
export function liveCatalog(reply) {
  const out = { models: [], skip: [], prices: {} };
  const list = reply && Array.isArray(reply.data) ? reply.data : [];
  const seen = new Set();
  const per1M = (v) => { const n = Number(v); return v !== undefined && v !== null && v !== "" && Number.isFinite(n) && n >= 0 ? Math.round(n * 1e6 * 1e6) / 1e6 : undefined; };
  for (const m of list) {
    if (!m || typeof m !== "object" || typeof m.id !== "string" || !m.id || seen.has(m.id)) continue;
    seen.add(m.id);
    const p = (m.pricing && typeof m.pricing === "object") ? m.pricing : {};
    const router = ROUTER.test(m.id) || String(p.prompt) === "-1" || String(p.completion) === "-1";
    const arch = (m.architecture && typeof m.architecture === "object") ? m.architecture : {};
    const outs = Array.isArray(arch.output_modalities) ? arch.output_modalities : ["text"];
    const params = Array.isArray(m.supported_parameters) ? m.supported_parameters : [];
    if (router || !outs.includes("text") || !params.includes("tools")) { out.skip.push(m.id); continue; }
    const input = per1M(p.prompt), output = per1M(p.completion);
    if (input !== undefined && output !== undefined) {
      const cacheRead = per1M(p.input_cache_read), cacheWrite = per1M(p.input_cache_write);
      out.prices[m.id] = { input, output, ...(cacheRead !== undefined ? { cacheRead } : {}), ...(cacheWrite !== undefined ? { cacheWrite } : {}) };
    }
    const ctx = Number(m.context_length) || Number(m.top_provider && m.top_provider.context_length);
    const cap = Number(m.top_provider && m.top_provider.max_completion_tokens);
    const ins = Array.isArray(arch.input_modalities) ? INPUTS.filter((k) => arch.input_modalities.includes(k)) : [];
    const efforts = m.reasoning && Array.isArray(m.reasoning.supported_efforts)
      ? LEVELS.filter((l) => m.reasoning.supported_efforts.includes(l)) : [];
    out.models.push({ id: m.id, name: typeof m.name === "string" && m.name ? m.name : m.id,
                      ...(Number.isInteger(ctx) && ctx > 0 ? { contextWindow: ctx } : {}),
                      ...(Number.isInteger(cap) && cap > 0 ? { maxTokens: Math.min(cap, LIVE_MAX_TOKENS) } : {}),
                      ...(ins.includes("text") ? { input: ins } : {}),
                      ...(efforts.length ? { reasoningEfforts: Object.fromEntries(efforts.map((l) => [l, l])) } : {}) });
  }
  return out;
}

// The catalog the harness's adapter itself loads: pi-ai as the adapter's own dependency resolves it.
export function catalogDir(pnpm) {
  const dirs = fs.existsSync(pnpm) ? fs.readdirSync(pnpm) : [];
  // the newest first when two versions are in the store (numeric: 0.10 after 0.9)
  const newest = (a, b) => b.localeCompare(a, undefined, { numeric: true });
  for (const d of dirs.filter((x) => x.startsWith("@deepseek-ai+dsh-llm-pi-ai@")).sort(newest)) {
    const data = path.join(pnpm, d, "node_modules", "@earendil-works", "pi-ai", "dist", "providers", "data");
    if (fs.existsSync(data)) return data;
  }
  return null;
}

// Every chat model one provider's catalog file names, in its order: [{id, name, contextWindow, maxTokens, input}].
export function catalogModels(dir, provider) {
  let file;
  try { file = JSON.parse(fs.readFileSync(path.join(dir, `${provider}.json`), "utf8")); } catch { return []; }
  const out = [], seen = new Set();
  for (const api of Object.values(file || {})) {
    for (const m of Object.values((api && api.models) || api || {})) {
      if (!m || typeof m !== "object" || m.type !== "chat" || typeof m.id !== "string" || seen.has(m.id)) continue;
      seen.add(m.id);
      out.push({ id: m.id, name: m.name || m.id,
                 ...(Number(m.contextWindow) > 0 ? { contextWindow: Number(m.contextWindow) } : {}),
                 ...(Number(m.maxTokens) > 0 ? { maxTokens: Number(m.maxTokens) } : {}),
                 ...(Array.isArray(m.input) && m.input.length ? { input: m.input } : {}) });
    }
  }
  return out;
}

// What to do to the routes as they stand (`current`: the `providers` map, plain JSON) so every row is
// filled: { create: {route: config}, fields: {route: {field: value}}, models: {route: [entry…]} }.
// `models(provider)` answers a catalog's chat models; `live(route)` a live row's liveCatalog() as last read, or
// null while it has not been read. Nothing in it changes or removes what is there.
export function plan(current, models, table = CLOUD, live = () => null) {
  const out = { create: {}, fields: {}, models: {} };
  for (const [id, row] of Object.entries(table)) {
    const decl = Object.fromEntries(Object.entries(row).filter(([k]) => !ROW_ONLY.includes(k)));
    const { catalog } = row;
    const have = current && typeof current === "object" ? current[id] : undefined;
    const native = catalog === id;
    // a live row: what OpenRouter serves now and the agent can use (no router, tools); before its first read,
    // the installed catalog without the routers
    const got = row.live ? live(id) : null;
    const usable = got ? new Set(got.models.map((m) => m.id)) : null;
    const shipped = (catalog ? models(catalog) : []).filter((m) => !ROUTER.test(m.id) && (!usable || usable.has(m.id)));
    const installed = new Set(shipped.map((m) => m.id));
    const fresh = got ? got.models.filter((m) => !installed.has(m.id)) : [];
    const entries = [...shipped.map((m) => (native ? { id: m.id } : m)), ...fresh];
    if (!have || typeof have !== "object" || Array.isArray(have)) {
      if (have !== undefined) continue;                         // null: the owner's «no»; else his own shape
      if (!entries.length) continue;                            // nothing to offer: no route
      out.create[id] = native && !row.live ? decl : { ...decl, models: entries };
      continue;
    }
    const missing = Object.fromEntries(Object.entries(decl).filter(([k]) => have[k] === undefined));
    // a live row's route serves a model the catalog lacks only from a list: a route with none gets one
    if (row.live && have.models === undefined && entries.length) missing.models = entries;
    if (Object.keys(missing).length) out.fields[id] = missing;
    // a native route with no list serves its whole catalog already; a list (native or not) gets what it lacks
    if (!Array.isArray(have.models)) continue;
    const listed = new Set(have.models.map((m) => (typeof m === "string" ? m : m && m.id)));
    const add = entries.filter((m) => !listed.has(m.id));
    if (add.length) out.models[id] = add;
  }
  return out;
}

// The cost meter's price book for every row (cost-meter/lib/pricing.js): { route: { model id: {input, output,
// cacheRead?, cacheWrite?} } } in USD per 1M tokens — the live catalog's price first (what OpenRouter bills today),
// the installed catalog's for an id the live one does not price, and for a row with no live catalog (Claude, Gemini and
// OpenAI by their own keys: left out until DGO-3360, a million tokens of Opus each way was shown as $0.75, not $24).
// `prices(provider)` answers the installed catalog's {id: cost}; `live(route)` as in plan().
export function priceBook(live, prices = () => ({}), table = CLOUD) {
  const book = {};
  for (const [id, row] of Object.entries(table)) {
    const got = row.live ? live(id) : null;
    const shipped = row.catalog ? prices(row.catalog) : {};
    const rows = { ...shipped, ...((got && got.prices) || {}) };
    if (Object.keys(rows).length) book[id] = rows;
  }
  return book;
}

// One catalog's chat-model prices as pi-ai ships them (USD per 1M tokens): {id: {input, output, cacheRead?, cacheWrite?}}.
export function catalogPrices(dir, provider) {
  let file;
  try { file = JSON.parse(fs.readFileSync(path.join(dir, `${provider}.json`), "utf8")); } catch { return {}; }
  const out = {};
  for (const api of Object.values(file || {})) {
    for (const m of Object.values((api && api.models) || api || {})) {
      if (!m || m.type !== "chat" || typeof m.id !== "string" || out[m.id] || !m.cost || typeof m.cost !== "object") continue;
      const c = m.cost, ok = (v) => Number.isFinite(Number(v)) && Number(v) >= 0;
      if (!ok(c.input) || !ok(c.output) || ROUTER.test(m.id)) continue;
      out[m.id] = { input: Number(c.input), output: Number(c.output),
                    ...(ok(c.cacheRead) ? { cacheRead: Number(c.cacheRead) } : {}), ...(ok(c.cacheWrite) ? { cacheWrite: Number(c.cacheWrite) } : {}) };
    }
  }
  return out;
}

// Apply a plan to the settings layer's YAML document, in place, at `base` (the path of the `providers`
// map), with the harness's own YAML library. Only through plain nodes: a route that is an alias, a route
// that is not a map, or a `models` that is an alias, not a list, or an anchored list another route may
// share, is skipped and named in `skipped`. Returns the part of the plan that was applied, and `skipped`.
export function apply(doc, base, p, YAML) {
  const done = { create: {}, fields: {}, models: {}, skipped: [] };
  const node = (...k) => doc.getIn([...base, ...k], true);
  for (const [n, r] of Object.entries(p.create)) {
    const there = node(n);
    if (there !== undefined && !(YAML.isScalar(there) && there.value === undefined)) { done.skipped.push(`${n}: already there`); continue; }
    doc.setIn([...base, n], doc.createNode(r));
    done.create[n] = r;
  }
  for (const [n, f] of Object.entries(p.fields)) {
    if (!YAML.isMap(node(n))) { done.skipped.push(`${n}: not a plain map (an alias?)`); continue; }
    for (const [k, v] of Object.entries(f)) doc.setIn([...base, n, k], doc.createNode(v));
    done.fields[n] = f;
  }
  for (const [n, list] of Object.entries(p.models)) {
    const seq = node(n, "models");
    if (!YAML.isMap(node(n)) || !YAML.isSeq(seq) || seq.anchor) { done.skipped.push(`${n}: its models are not a plain list of its own`); continue; }
    for (const m of list) seq.items.push(doc.createNode(m));
    done.models[n] = list;
  }
  return done;
}

/**
 * What of the settings the machine wrote, provider by provider, beside the settings themselves (DGO-4613, r22). They share
 * one row with what a person chose, and a layer of the machine's own is no way out: a patch replaces a row's whole
 * config, so it would take away the provider a person added. So the row stays one, and this says whose each part is.
 * @param before - the record as it was. @param done - what `apply` did now. @param local - the names of the local routes,
 * wholly the machine's. @param names - every provider that is there now: a part that is gone leaves the record.
 * @returns {provider: "all" | {fields: [name], models: [id]}}
 */
export function machineWrote(before, done, local, names) {
  const out = Object.fromEntries(Object.entries(before && typeof before === "object" ? before : {}).filter(([n]) => names.includes(n)));
  for (const n of [...local, ...Object.keys(done.create)]) if (names.includes(n)) out[n] = "all";
  const add = (n, key, list) => {
    if (out[n] === "all") return;
    const had = out[n] || { fields: [], models: [] };
    out[n] = { ...had, [key]: [...new Set([...had[key], ...list])] };
  };
  for (const [n, f] of Object.entries(done.fields)) add(n, "fields", Object.keys(f));
  for (const [n, l] of Object.entries(done.models)) add(n, "models", l.map((m) => m.id));
  return out;
}
