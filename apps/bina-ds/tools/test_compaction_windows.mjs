// DGO-3125: the compaction every Azaria session runs under resolves for every window the office can route to.
// What condenses a conversation is compaction-basic: cordis.patch.yml's row, and — for a session on an agent
// preset, which is every session of Azaria's — the one each preset mounts in its own isolated `compaction` group.
// Checked here, with the plugin's OWN spec functions:
//   1. every compaction-basic the harness composes (cordis.patch.yml, and each agent-presets/*/preset.patch.yml,
//      the files its entrypoint passes as --patch; agent-presets/azaria-king is the 0.1.x directory form, which
//      it does not) carries the same config, so a preset is not left on the plugin's defaults;
//   2. that config resolves a spec for every window tools/llm-routes.mjs can declare for a local route (its
//      floor … its cap, the answer reserving min(8192, window >> 2)) — before DGO-3125 every one of them threw
//      «leaving no pressure budget», and every step of a local session ended MODEL_SWITCH_COMPACTION_FAILED —
//      and from 4,096 tokens up a condensation is worth its call: a full summary and the kept tail fit under the
//      trigger again;
//   3. the exact DeepSeek targets keep the owner's numbers (msg 3698): the trigger at 250,000 tokens of the
//      official window and 120,000 kept;
//   4. every GLM model the providers sheet declares, on both routes, is condensed at 90,000 tokens with 20,000 kept (DGO-3663),
//      and a condensation lands under the trigger again.
// The functions are read out of the plugin's bundle in the harness's image (resolveConfig … resolveCompactSpec, as
// one span), the way test_preset_pairing.mjs reads llm-routes.mjs. Where the harness is not installed the test
// ends the way G72 reads as NOT RUN («No module named …», exit 1) — never as a pass of what it did not run.
// Run: node test_compaction_windows.mjs   (exit 1 on a failed check; G72 runs it in the bina-ds image).
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PROFILE = path.join(HERE, "..", "harness", "profile");
const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";

let failed = 0;
function check(got, want, what) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
}

// ── what only the harness's image has ───────────────────────────────────────────────────────────
const pkgDir = (prefix, ...name) => {
  const d = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).find((x) => x.startsWith(prefix));
  return d ? path.join(PNPM, d, "node_modules", ...name) : null;
};
const yamlDir = pkgDir("yaml@", "yaml");   // the YAML library the harness reads its profile with
const compactionDir = pkgDir("@deepseek-ai+dsh-compaction-basic@", "@deepseek-ai", "dsh-compaction-basic");
const deepseekDir = pkgDir("@deepseek-ai+dsh-llm-deepseek@", "@deepseek-ai", "dsh-llm-deepseek");
const valuesDir = pkgDir("@deepseek-ai+dsh-util-values@", "@deepseek-ai", "dsh-util-values");
const absent = [[yamlDir, "yaml"], [compactionDir, "@deepseek-ai/dsh-compaction-basic"],
  [deepseekDir, "@deepseek-ai/dsh-llm-deepseek"], [valuesDir, "@deepseek-ai/dsh-util-values"]].find(([d]) => !d);
if (absent) {
  // G72's word for a test that needs what only its image has: NOT RUN, never a pass
  console.error(`No module named '${absent[1]}' — the harness is not installed here; this test runs in the bina-ds image`);
  process.exit(1);
}
const YAML = createRequire(import.meta.url)(yamlDir);
const valuesPkg = JSON.parse(fs.readFileSync(path.join(valuesDir, "package.json"), "utf8"));
const valuesEntry = (valuesPkg.exports && valuesPkg.exports["."] && valuesPkg.exports["."].default) || valuesPkg.main || "./lib/index.js";
const { deepFreeze } = await import(pathToFileURL(path.join(valuesDir, valuesEntry)).href);

// the plugin's own policy functions: its bundle from its first constant up to the summary's tags
const bundle = fs.readFileSync(path.join(compactionDir, "lib", "index.js"), "utf8");
const from = bundle.indexOf("const DEFAULT_THRESHOLD_RATIO"), to = bundle.indexOf("const SUMMARY_OPEN_TAG");
if (from < 0 || to < from) {
  console.error("FAIL the plugin's bundle no longer has its policy span (DEFAULT_THRESHOLD_RATIO … SUMMARY_OPEN_TAG)");
  process.exit(1);
}
// eslint-disable-next-line no-new-func
const { resolveConfig, resolveTargetPolicy, resolveCompactSpec } = new Function("deepFreeze",
  `${bundle.slice(from, to)}\nreturn { resolveConfig, resolveTargetPolicy, resolveCompactSpec };`)(deepFreeze);

// DeepSeek's own window and default answer reservation, as its adapter declares them
const ds = fs.readFileSync(path.join(deepseekDir, "lib", "index.js"), "utf8");
const DS_WINDOW = Number(/const OFFICIAL_CONTEXT_WINDOW = ([0-9e.]+);/.exec(ds)?.[1]);
const DS_ANSWER = Number(/const DEFAULT_MAX_TOKENS = ([0-9e.]+);/.exec(ds)?.[1]);
const dsList = ds.slice(ds.indexOf("const DEFAULT_MODELS = ["), ds.indexOf("];", ds.indexOf("const DEFAULT_MODELS = [")));
const DS_MODELS = ds.includes("const DEFAULT_MODELS = [") ? [...dsList.matchAll(/\bid: "([^"]+)"/g)].map((m) => m[1]) : [];
check(DS_WINDOW > 0 && DS_ANSWER > 0 && DS_MODELS.length > 0, true,
  `DeepSeek's adapter declares its window (${DS_WINDOW}), answer reservation (${DS_ANSWER}) and models (${DS_MODELS.join(", ")})`);

// ── 1. one config, wherever compaction-basic is mounted ─────────────────────────────────────────
const files = ["cordis.patch.yml", ...fs.readdirSync(path.join(PROFILE, "agent-presets")).sort()
  .map((d) => path.join("agent-presets", d, "preset.patch.yml")).filter((f) => fs.existsSync(path.join(PROFILE, f)))];
const mounts = [];
function walk(node, file) {
  if (Array.isArray(node)) { for (const n of node) walk(n, file); return; }
  if (!node || typeof node !== "object") return;
  if (node.id === "compaction-basic") mounts.push({ file, config: node.config });
  for (const v of Object.values(node)) walk(v, file);
}
for (const f of files) {
  const before = mounts.length;
  // the harness's own `!!js` tags (cordis.patch.yml's host and printUrl) stay strings here: errors only, no warnings
  walk(YAML.parse(fs.readFileSync(path.join(PROFILE, f), "utf8"), { logLevel: "error" }), f);
  check(mounts.length > before, true, `${f} mounts compaction-basic`);
}
const config = mounts[0] && mounts[0].config;
check(!!config && typeof config === "object", true, "cordis.patch.yml's compaction-basic row has a config");
for (const m of mounts.slice(1)) check(m.config, config, `${m.file}: its compaction-basic carries cordis.patch.yml's config`);
if (!config || typeof config !== "object") { console.error(`${failed} check(s) failed`); process.exit(1); }
const resolved = resolveConfig(config);

function spec(provider, model, window, answer) {
  try { return resolveCompactSpec(resolveTargetPolicy(resolved, { provider, model }), window, answer); }
  catch (e) { return { error: String(e && e.message || e).slice(0, 160) }; }
}

// ── 2. every window a local route can declare ───────────────────────────────────────────────────
const routes = fs.readFileSync(path.join(HERE, "llm-routes.mjs"), "utf8");
const cap = /const CONTEXT_CAP = Math\.max\(\d+, Number\(process\.env\.LLM_ROUTES_CONTEXT \|\| (\d+)\)/.exec(routes);
const low = /const ctx = Math\.max\((\d+), Math\.min\(/.exec(routes);      // the line that bounds a route's window
const answer = /contextWindow: ctx, maxTokens: Math\.min\((\d+), ctx >> (\d+)\)/.exec(routes);
check(!!cap && !!low && !!answer, true, "llm-routes.mjs still sizes a route as this test reads it (CONTEXT_CAP, ctx's floor, maxTokens of ctx)");
if (cap && low && answer) {
  const floor = Number(low[1]), dflt = Number(cap[1]), most = Number(answer[1]), shift = Number(answer[2]);
  const windows = [];
  for (let w = floor; w <= dflt; w += 256) windows.push(w);
  for (let w = dflt * 2; w <= 262144; w *= 2) windows.push(w);   // LLM_ROUTES_CONTEXT may raise the cap
  const specs = windows.map((w) => [w, spec("dgo-ollama-local", "any", w, Math.min(most, w >> shift))]);
  check(specs.filter(([, s]) => s.error).map(([w, s]) => `${w}: ${s.error}`), [],
    `a local route resolves a spec for every window it can declare (${windows.length}, ${floor}…${windows[windows.length - 1]})`);
  check(specs.filter(([w, s]) => w >= 4096 && !s.error && s.maxTokens + s.retainTokens >= s.thresholdTokens).map(([w]) => w), [],
    "from 4,096 tokens up, a full summary and the kept tail fit under the trigger again");
  for (const w of [floor, 16384, dflt]) {
    const s = spec("dgo-ollama-local", "any", w, Math.min(most, w >> shift));
    if (!s.error) console.log(`     ${w}-token window: condensed at ${s.thresholdTokens}, ${s.retainTokens} kept, summary up to ${s.maxTokens}`);
  }
}

// ── 3. the owner's numbers on DeepSeek ──────────────────────────────────────────────────────────
for (const model of DS_MODELS) {
  const s = spec("deepseek-official", model, DS_WINDOW, DS_ANSWER);
  check(s.error ? s.error : [s.thresholdTokens, s.retainTokens], [250000, 120000],
    `deepseek-official/${model}: condensed at 250,000 tokens, 120,000 kept (the owner, msg 3698)`);
}

// ── 4. GLM: a row of its own on every model the providers sheet declares, both routes (DGO-3663) ─────
// The windows are COPIED from the sheet in the office's profile (/data/dsh/profiles/bina, 2026-12-18) — the
// sheet is data, not in this tree, so a window changed there is not seen here; the GLM models there configure
// no maxTokens, so pi-ai's adapter reports no answer reservation (only a configured cap is a request default)
// and the plugin reserves 0. Without these rows the trigger was 0.8 of the window — 160,000 / 800,000 — and
// the summary cap the global's 1,024 tokens, which a reasoning model's summary overruns (it fails closed).
const SESSION_START = 31317;   // the largest first step measured: session-9fae6794 (glm-5.4), 2026-12-18 01:23Z — system, tools, one message
// DGO-3644 added glm-5v-turbo (glm route; 200K on Z.ai's model card) and glm-5.4 on the coding route to the sheet.
const GLM = { "glm-5.4": 200000, "glm-5v-turbo": 200000, "glm-5.3": 1000000, "glm-5.3-flash": 1000000, "glm-5-turbo": 200000, "glm-4.7": 204800 };
const GLM_TARGETS = [...Object.keys(GLM).map((m) => ["glm", m]), ...["glm-5.4", "glm-5.3", "glm-5.3-flash", "glm-5-turbo", "glm-4.7"].map((m) => ["glm-coding", m])];
for (const [provider, model] of GLM_TARGETS) {
  const window = GLM[model];
  const s = spec(provider, model, window, 0);
  check(s.error ? s.error : [s.thresholdTokens, s.retainTokens, s.maxTokens], [90000, 20000, 32768],
    `${provider}/${model}: condensed at 90,000 tokens of its ${window.toLocaleString("en")}, 20,000 kept, summary up to 32,768`);
  if (!s.error) check(SESSION_START + s.maxTokens + s.retainTokens < s.thresholdTokens, true,
    `${provider}/${model}: after a condensation the session's start, a full summary and the kept tail sit under the trigger again`);
}

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
