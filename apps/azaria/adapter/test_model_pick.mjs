// DGO-3870 (msg 6460): a Gemini key on Examplex put Azaria's screen on Gemma 4 31B IT — a small open model whose own cap is
// 16,000 input tokens a minute, under one Azaria turn — and the second message came back 429, said on the screen as
// «ספק המודל עמוס או שהמכסה נגמרה». This tests the rule the office picks a provider's model by (model-pick.mjs), the
// door's going on after such a 429 (server.mjs goOnAfterFailure, read out of the file itself, as test_model_default
// does), the screen's words and its fallback (web/app.js, read out of the file itself) and /ui/models' pick — against
// what Examplex really answered: its 429, word for word, and its Google catalog in the order its harness lists it.
// Run: node test_model_pick.mjs   (exit 1 on a failed check; G72 runs it).
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { flagship, isOpen, isSpecial, perMinuteCap } from "./model-pick.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// Examplex's session-55af9f3b, turn 2's end (2026-12-20 19:58:22Z), its error as the door read it: code QUOTA, and this text
const EXAMPLEX_429 = {
  code: "QUOTA",
  message: "{\"error\":{\"message\":\"{\\n  \\\"error\\\": {\\n    \\\"code\\\": 429,\\n    \\\"message\\\": \\\"You exceeded your current quota, please check your plan and billing details. For more information on this error, head to: https://aistudio.google.com/docs/rate-limits. To monitor your current usage, head to: https://aistudio.google.com/rate-limit. Prepay accounts can move to a higher tier by adding funds at https://aistudio.google.com/billing. For billing questions, contact Cloud Billing support.\\\\n* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_paid_tier_input_token_count, limit: 16000, model: gemma-4-31b, description: Generate content input tokens per minute limit exceeded on Tier 1. See https://aistudio.google.com/docs/rate-limits.\\\\nPlease retry in 37.380510711s.\\\",\\n    \\\"status\\\": \\\"RESOURCE_EXHAUSTED\\\",\\n    \\\"details\\\": [\\n      {\\n        \\\"@type\\\": \\\"type.googleapis.com/google.rpc.Help\\\",\\n        \\\"links\\\": [\\n          {\\n            \\\"description\\\": \\\"Learn more about Gemini API quotas\\\",\\n            \\\"url\\\": \\\"https://aistudio.google.com/docs/rate-limits\\\"\\n          }\\n        ]\\n      },\\n      {\\n        \\\"@type\\\": \\\"type.googleapis.com/google.rpc.QuotaFailure\\\",\\n        \\\"violations\\\": [\\n          {\\n            \\\"description\\\": \\\"Generate content input tokens per minute limit exceeded on Tier 1. See https://aistudio.google.com/docs/rate-limits.\\\",\\n            \\\"quotaMetric\\\": \\\"generativelanguage.googleapis.com/generate_content_paid_tier_input_token_count\\\",\\n            \\\"quotaId\\\": \\\"GenerateContentPaidTierInputTokensPerModelPerMinute\\\",\\n            \\\"quotaDimensions\\\": {\\n              \\\"location\\\": \\\"global\\\",\\n              \\\"model\\\": \\\"gemma-4-31b\\\"\\n            },\\n            \\\"quotaValue\\\": \\\"16000\\\"\\n          }\\n        ]\\n      },\\n      {\\n        \\\"@type\\\": \\\"type.googleapis.com/google.rpc.RetryInfo\\\",\\n        \\\"retryDelay\\\": \\\"37s\\\"\\n      }\\n    ]\\n  }\\n}\\n\",\"code\":429,\"status\":\"Too Many Requests\"}}",
};
// Examplex's `google` route as its harness lists it (`dgo agent models`, 2026-12-21 00:5x Israel): pi-ai's google.json order
const EXAMPLEX_GOOGLE = ["deep-research-max-preview-04-2026", "deep-research-preview-04-2026", "gemini-2.5-computer-use-preview-10-2025",
  "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro", "gemini-3-flash-preview", "gemini-3.1-flash-lite",
  "gemini-3.1-flash-lite-preview", "gemini-3.1-pro-preview", "gemini-3.1-pro-preview-customtools", "gemini-3.5-flash",
  "gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.7-flash", "gemini-3.8-flash", "gemini-4-argon", "gemini-flash-latest",
  "gemini-flash-lite-latest", "gemini-pro-latest", "gemini-robotics-er-2-preview", "gemma-4-26b-a4b-it", "gemma-4-31b-it"];

// ── 1. the rule (model-pick.mjs flagship) ─────────────────────────────────────────────────────────────────────────
check(flagship(EXAMPLEX_GOOGLE), "gemini-pro-latest", "Examplex's Google: its flagship alias, never its first (a research job) nor its last (Gemma)");
check(flagship(EXAMPLEX_GOOGLE.map((id) => ({ id }))), "gemini-pro-latest", "…the same from the harness's {id} entries");
check(flagship(EXAMPLEX_GOOGLE, { declared: "gemini-3.8-flash" }), "gemini-3.8-flash", "the declared default wins when it is this provider's");
check(flagship(EXAMPLEX_GOOGLE, { declared: "gpt-5.3-codex" }), "gemini-pro-latest", "a declared model this provider does not list is not its pick");
check(flagship(EXAMPLEX_GOOGLE, { not: "gemini-pro-latest" }), "gemini-flash-latest", "after the flagship: its -flash-latest");
check(flagship(EXAMPLEX_GOOGLE, { declared: "gemma-4-31b-it", not: "gemma-4-31b-it" }), "gemini-pro-latest",
  "a declared model that just failed is passed over");
const noAliases = EXAMPLEX_GOOGLE.filter((i) => !/-latest$/.test(i));
check(flagship(noAliases), "gemini-2.5-flash", "no alias: the first that is neither open nor made for one job (deep research, computer use)");
check(flagship(["gemma-4-26b-a4b-it", "gemma-4-31b-it"]), "gemma-4-26b-a4b-it", "a provider of open models only: its first (and the door never goes on to it)");
check(flagship(["qwen3.5:4b", "gemma4:12b"]), "qwen3.5:4b", "a computer's Ollama keeps its first, as before");
check(flagship(["claude-fable-5", "claude-haiku-4-5", "claude-opus-5"]), "claude-fable-5", "a provider with no alias and no open model: its first");
check(flagship([]), "", "no models: no pick");
check([isOpen("gemma-4-31b-it"), isOpen("meta-llama/llama-4-maverick"), isOpen("qwen3.5:4b"), isOpen("gemini-pro-latest"), isOpen("deepseek-v4-pro")],
  [true, true, true, false, false], "open-weights models are told from a provider's own");
check([isSpecial("deep-research-max-preview-04-2026"), isSpecial("gemini-2.5-computer-use-preview-10-2025"), isSpecial("gemini-robotics-er-2-preview"),
       isSpecial("gemini-2.5-flash-preview-tts"), isSpecial("gemini-2.5-flash")], [true, true, true, true, false],
  "models made for one job are told from an agent's");

// ── 2. the 429 (model-pick.mjs perMinuteCap) ──────────────────────────────────────────────────────────────────────
const asScreen = `${EXAMPLEX_429.code}: ${EXAMPLEX_429.message}`;          // web/app.js errOf: code and message
check(perMinuteCap(EXAMPLEX_429.message), { cap: 16000, model: "gemma-4-31b" }, "Examplex's 429: Gemma's own 16,000 input tokens a minute");
check(perMinuteCap(asScreen), { cap: 16000, model: "gemma-4-31b" }, "…read the same off the screen's line");
const DAILY = `429 Too Many Requests: You exceeded your current quota. Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_paid_tier_requests, limit: 250, model: gemini-2.5-pro. "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"`;
const RPM = `{"code":429,"status":"RESOURCE_EXHAUSTED","quotaId":"GenerateRequestsPerMinutePerProjectPerModel","quotaValue":"10"}`;
const ANTHROPIC = `429 {"type":"error","error":{"type":"rate_limit_error","message":"This request would exceed the rate limit for your organization of 30,000 input tokens per minute."}}`;
check(perMinuteCap(DAILY), null, "a daily quota that ran out is not a model's per-minute ceiling");
check(perMinuteCap(RPM), null, "requests per minute are not input tokens per minute");
check(perMinuteCap("401 Unauthorized: API key not valid"), null, "a key the provider refused is not");
check(perMinuteCap(ANTHROPIC), null, "an organisation's limit that names no model is not one model's ceiling (another model would not escape it)");
// several violations in one 429 (Google lists each): the cap and the model are the per-minute input one's own
const TWO = `429 RESOURCE_EXHAUSTED * Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_paid_tier_requests, limit: 10, model: gemini-2.5-pro
* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_paid_tier_input_token_count, limit: 125000, model: gemini-2.5-pro. Generate content input tokens per minute limit exceeded.
{"violations":[{"quotaId":"GenerateRequestsPerMinutePerProjectPerModel","quotaDimensions":{"model":"gemini-2.5-pro"},"quotaValue":"10"},
{"quotaId":"GenerateContentPaidTierInputTokensPerModelPerMinute","quotaDimensions":{"location":"global","model":"gemini-2.5-pro"},"quotaValue":"125000"}]}`;
check(perMinuteCap(TWO), { cap: 125000, model: "gemini-2.5-pro" }, "two violations: the input-tokens one's cap and model, never the requests one's");
check(perMinuteCap(TWO.split("\n{")[0]), { cap: 125000, model: "gemini-2.5-pro" }, "…read off its sentence alone too, without the period after the model");
check(perMinuteCap(`${TWO} {"quotaId":"GenerateRequestsPerDayPerProjectPerModel","quotaValue":"50"}`), null, "a 429 that also names a daily quota is not a ceiling alone");

// ── 3. the screen's words and its fallback (web/app.js, read out of the file) ────────────────────────────────────
const app = readFileSync(path.join(here, "..", "web", "app.js"), "utf8");
const fnOf = (name) => new RegExp(`\\n  function ${name}\\([\\s\\S]*?\\n  }\\n`).exec(app)?.[0];
for (const n of ["capOf", "capHe", "reasonHe", "engineChoice", "places"]) if (!fnOf(n)) { console.error(`FAIL could not find function ${n} in web/app.js`); process.exit(1); }
const NAMES = { "gemma-4-31b-it": "Gemma 4 31B IT", "gemini-pro-latest": "Gemini Pro Latest" };
const screen = (st) => new Function("st", "L", "modelName", "routable", "claudeOk", "claudes",
  `${fnOf("capOf")}${fnOf("capHe")}${fnOf("reasonHe")}${fnOf("engineChoice")} return { capOf, capHe, reasonHe, engineChoice };`)(
  st, (he) => he, (c) => NAMES[c.model] || c.model,
  (p) => { const r = st.models && st.models.azaria && st.models.azaria.routableProviders; return !Array.isArray(r) || r.includes(p); },
  () => false, () => []);
const s0 = screen({});
const texts = [EXAMPLEX_429.message, asScreen, DAILY, RPM, ANTHROPIC, TWO, TWO.split("\n{")[0], "401 Unauthorized"];
check(texts.filter((t) => JSON.stringify(s0.capOf(t)) !== JSON.stringify(perMinuteCap(t))).map((t) => t.slice(0, 40)), [],
  "the screen's reading of a 429 is the door's, on all eight texts");
check(s0.reasonHe(asScreen), "gemma-4-31b מקבל עד 16,000 טוקני קלט בדקה, והבקשות של עזריה עברו אותה בתוך דקה. זו תקרה של המודל, לא מכסה שנגמרה.",
  "Examplex's 429 is said as the model's ceiling — not «ספק המודל עמוס או שהמכסה נגמרה»");
for (const [raw, what] of [
  ['INVALID_REQUEST: 400 {"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API."},"request_id":"req_0114013"}', "Anthropic's 400 (2026-12-23)"],
  ['QUOTA: 429: {"code":"1113","message":"Insufficient balance or no resource package. Please recharge."}', "Z.ai's 429"], ["QUOTA: 402: Insufficient Balance", "DeepSeek's 402"]])
  check(s0.reasonHe(raw), "ספק המודל סירב לבקשה. אפשר לבחור מודל אחר.", `${what}: a refusal, with what to do`);
check(s0.reasonHe('INVALID_REQUEST: 400 {"message":"max_tokens: 9 > 402"}'), "המודל החזיר שגיאה.", "another 400 is still an error");
check(s0.reasonHe(`QUOTA: ${DAILY}`), "ספק המודל עמוס או שהמכסה נגמרה.", "a quota that really ran out keeps its words");
check(s0.reasonHe(`QUOTA: ${EXAMPLEX_429.message.replace("37.380510711s", "12.401887s")}`).startsWith("gemma-4-31b מקבל עד 16,000"), true,
  "a «401» inside the 429's numbers (a retry delay) is not read as a refused key");
check(s0.capHe(s0.capOf(asScreen), { from: { provider: "google", model: "gemma-4-31b-it" }, to: { provider: "google", model: "gemini-pro-latest" }, cap: 16000, size: 15702 }),
  "Gemma 4 31B IT מקבל עד 16,000 טוקני קלט בדקה, וכל בקשה של עזריה שולחת לו כ־15,700 — כבר השנייה בדקה עוברת את התקרה. זו תקרה של המודל, לא מכסה שנגמרה.",
  "with the door's record: the model by its name, its cap, and one request's size — so the second one in a minute is over it");
check(s0.capHe(s0.capOf(asScreen), { from: { provider: "google", model: "gemma-4-31b-it" }, to: { provider: "google", model: "gemini-pro-latest" }, cap: 16000, size: 21000 }),
  "Gemma 4 31B IT מקבל עד 16,000 טוקני קלט בדקה, וכל בקשה של עזריה שולחת לו כ־21,000 — יותר מהתקרה. זו תקרה של המודל, לא מכסה שנגמרה.",
  "…and a request larger than the cap is said so");
// a default whose provider has no key (Examplex now: openai/gpt-5.3-codex) gives way to Google — on its pick
const groups = [{ id: "google", name: "Google Gemini", models: EXAMPLEX_GOOGLE.map((id) => ({ id })), pick: "gemini-pro-latest" }];
const st1 = { pick: null, models: { azaria: { default: { provider: "openai", model: "gpt-5.3-codex" }, groups, routableProviders: ["google"] } } };
check(screen(st1).engineChoice(), { engine: "azaria", provider: "google", model: "gemini-pro-latest" },
  "no key for the default's provider: the next provider on the model the door picked of it, never its first");

// ── 4. the thinking level that goes with a choice (DGO-3922, DGO-3921) ───────────────────────────────────────────
const lineOf = (name) => new RegExp(`\\n  const ${name} = [^\\n]*`).exec(app)?.[0];
for (const n of ["modelOfChoice", "levelsOf", "levelOf", "keepLevel", "choiceOf"]) if (!lineOf(n)) { console.error(`FAIL could not find ${n} in web/app.js`); process.exit(1); }
{
  const lv = (ids) => ({ efforts: ids.map((id) => ({ id })) }), ALL = ["off", "minimal", "low", "medium", "high", "xhigh", "max"];
  const levels = (dflt) => new Function("st", "isLocal", `${["modelOfChoice", "levelsOf"].map(lineOf).join("")}${fnOf("startLevel")}${lineOf("levelOf")} return levelOf;`)(
    { models: { azaria: { default: dflt, groups: [{ id: "anthropic", models: [{ id: "opus", reasoning: lv(ALL) }, { id: "old", reasoning: lv(["off", "low", "high", "max"]) }] },
      { id: "google", models: [{ id: "gemini" }] }, { id: "dgo-ollama-dell", models: [{ id: "qwen", reasoning: lv(["off", "low", "high"]) }] }] } } }, (p) => /^dgo-ollama-/.test(p));
  const at = levels({ provider: "anthropic", model: "opus" }), c = (provider, model, effort) => ({ engine: "azaria", provider, model, ...(effort ? { effort } : {}) });
  check([at(c("anthropic", "opus")), at(c("anthropic", "old"))], ["xhigh", "high"], "none chosen: «אקסטרה», or the nearest below it the model has — never above");
  check([at(c("anthropic", "opus", "max")), at(c("anthropic", "old", "xhigh"))], ["max", "high"], "the chosen one; one its model does not have is not sent");
  check([at(c("google", "gemini")), at(c("dgo-ollama-dell", "qwen")), at(c("dgo-ollama-dell", "qwen", "low")), at({ engine: "claude" }), at(null), at(c("gone", "x"))], [null, null, "low", null, null, null],
    "none for a model with no levels, one on a computer unless chosen, the Claude app, nothing, and a model that left");
  check(levels({ provider: "anthropic", model: "opus", reasoningEffort: "medium" })(c("anthropic", "opus")), "medium", "the DGO's default model with a level of its own keeps it");
  check(at(c("anthropic", "opus"), false), null, "a conversation that runs with none said shows none");
  const { keepLevel, choiceOf } = new Function(`${lineOf("keepLevel")}${lineOf("choiceOf")} return { keepLevel, choiceOf };`)();
  const low = c("anthropic", "opus", "low");
  check([keepLevel(c("anthropic", "opus"), low), keepLevel(c("anthropic", "opus", "max"), low), keepLevel(c("anthropic", "old"), low), keepLevel(c("anthropic", "opus"), null)],
    [low, c("anthropic", "opus", "max"), c("anthropic", "old"), c("anthropic", "opus")], "the same model tapped again keeps its level; another level, or another model, does not");
  check([choiceOf({ model: { provider: "anthropic", model: "opus", reasoningEffort: "low" } }), choiceOf({ model: null }), choiceOf(null)], [low, null, null], "a conversation's own model and level, as a choice");
}

{
  const pl = (st) => new Function("st", "L", "modelName", "routable", "claudeOk", "claudes", "remoteClaudes", "isLocal", "computerName", "claudeName", "claudeState",
    `${lineOf("keepLevel")}${fnOf("engineChoice")}${fnOf("places")} return places;`)(st, (he) => he, (c) => c.model,
    (p) => st.models.azaria.routableProviders.includes(p), () => true, () => [], () => [], (p) => /^dgo-ollama-/.test(p || ""), (p) => p, (id) => id, () => "running");
  const st2 = { pick: null, models: { office_engine: { engine: "claude", app: "bina-claude" },
    azaria: { default: { provider: "openai", model: "gpt-5.3-codex" }, groups, routableProviders: ["google"] } } };
  check(pl(st2)()[0].pick, { engine: "azaria", provider: "google", model: "gemini-pro-latest" },
    "the cloud card of a provider the person and the default did not name starts on its pick, never its first");
}

// ── 4. /ui/models carries each provider's pick (adapter/ui.mjs) ──────────────────────────────────────────────────
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";
process.env.BINA_DS_UI_PEERS = "none.invalid";
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
const { createUi } = await import("./ui.mjs");
const catalog = { default: { provider: "openai", model: "gpt-5.3-codex" }, routableProviders: ["google", "dgo-ollama-local"],
                  groups: [{ id: "google", name: "Google Gemini", models: EXAMPLEX_GOOGLE.map((id) => ({ id })) },
                           { id: "dgo-ollama-local", name: "Ollama", models: [{ id: "qwen3.5:4b" }, { id: "gemma4:12b" }] }] };
const office = mkdtempSync(path.join(tmpdir(), "office-"));
mkdirSync(path.join(office, ".generated", "registry"), { recursive: true });
const handle = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {}, office,
                          rpc: async (m) => { if (m === "session/modelCatalog") return catalog; throw new Error(`unexpected ${m}`); } });
async function get(p) {
  const req = { method: "GET", socket: { remoteAddress: "127.0.0.1" }, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin" },
                async *[Symbol.asyncIterator]() {}, on() {} };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  return JSON.parse(res.text);
}
let m = await get("/ui/models");
check(m.azaria.groups.map((g) => [g.id, g.pick]), [["google", "gemini-pro-latest"], ["dgo-ollama-local", "qwen3.5:4b"]],
  "/ui/models: Google's pick is its flagship, a computer's its first");
catalog.default = { provider: "google", model: "gemini-3.8-flash" };
m = await get("/ui/models");
check(m.azaria.groups[0].pick, "gemini-3.8-flash", "/ui/models: the declared default is its provider's pick");
check(m.azaria.default, { provider: "google", model: "gemini-3.8-flash" }, "…and the harness's default is passed on as it is");

// ── 5. the door goes on once, on the provider's next model (server.mjs, read out of the file) ────────────────────
const srv = readFileSync(path.join(here, "server.mjs"), "utf8");
const sfn = (name) => new RegExp(`(?:async )?function ${name}\\([\\s\\S]*?\\n}\\n`).exec(srv)?.[0];
const sline = (name) => new RegExp(`const ${name} = [^\\n]*\\n`).exec(srv)?.[0];
for (const n of ["goOnAfterFailure", "nextModelAfterCap"]) if (!sfn(n)) { console.error(`FAIL could not find function ${n} in server.mjs`); process.exit(1); }
for (const n of ["PASSING", "wentOn", "contd", "wentOnModel", "CAP_SWITCH_MS"]) if (!sline(n)) { console.error(`FAIL could not find ${n} in server.mjs`); process.exit(1); }
function door({ events, model, chosen = null, pressure, cat, continuation = true, selectFails = false, catalogMs = 0 }) {
  const did = [];
  const pending = [];
  const values = { conversationContinuation: continuation, modelSelection: { lastUsed: model, next: chosen }, ...(pressure ? { contextPressure: pressure } : {}) };
  const live = { items: new Map([["s1", { projections: { values } }]]), noteSelection: (id, mm) => did.push(["note", id, mm]) };
  const rpc = async (method, args) => {
    if (method === "session/modelCatalog") { if (catalogMs) await new Promise((r) => setTimeout(r, catalogMs)); return cat; }
    did.push([method, args.request.sessionId, args.request.content]);
    return {};
  };
  const selectSessionModel = async (_call, id, sel) => { if (selectFails) throw new Error("the harness's settings are being written"); did.push(["select", id, sel]); return {}; };
  const api = new Function("snapshotEvents", "live", "rpc", "selectSessionModel", "randomUUID", "setTimeout", "console",
    "perMinuteCap", "flagship", "isOpen",
    `${sline("PASSING")}${sline("wentOn")}${sline("contd")}${sline("wentOnModel")}${sline("CAP_SWITCH_MS")}${sfn("nextModelAfterCap")}${sfn("goOnAfterFailure")}
     return { goOnAfterFailure, wentOnModel };`)(
    async () => events, live, rpc, selectSessionModel, () => "r", (f) => { pending.push(f()); return { unref() {} }; },
    { error: () => {} }, perMinuteCap, flagship, isOpen);
  return { did, api, live, values, run: async (n = 1) => { for (let i = 0; i < n; i += 1) api.goOnAfterFailure("s1"); await Promise.all(pending.splice(0)); } };
}
// ONCE (DGO-3673): the continuation comes back to life with the live model, and a provider that is down is not asked all night
{
  const err = { code: "TRANSPORT", message: "socket hang up" }, end = (seq, e = err) => ({ seq, type: "turn.end", reason: e ? { kind: "error", error: e } : { kind: "completed" } }), start = (seq) => ({ seq, type: "turn.start" });
  const events = [{ seq: 10, type: "user", text: "hi" }, start(11), end(20)], d = door({ events, model: { provider: "x", model: "y" }, cat: null });
  await d.run(); check(d.did.map((x) => x[0]), ["session/prompt"], "a passing failure: the turn goes on by itself");
  events.push(start(21), end(30)); await d.run(); check(d.did.length, 1, "…and when that one fails too, it waits for the person");
  events.push(start(31), end(40)); await d.run(); check(d.did.length, 1, "…however many times the failure is told");
  events.push({ seq: 41, type: "user", source: "plugin", text: "a note" }, start(42), end(50)); await d.run(); check(d.did.length, 1, "a plugin's note is not the person");
  events.push({ seq: 51, type: "user", text: "again" }, start(52), end(60)); await d.run(); check(d.did.length, 2, "he wrote again: a new «once»");
  events.push(start(61), end(70, null), start(71), end(80)); await d.run(); check(d.did.length, 3, "a turn that ended well: a new «once» too");
  events.splice(0, events.length, ...Array.from({ length: 5 }, (_, i) => ({ seq: 200 + i, type: "tool.call" })), end(240)); await d.run(); check(d.did.length, 4, "a long turn, its beginning past the events read: it is not taken for the one that failed before");
  const no = door({ events: [{ seq: 1, type: "user", text: "hi" }, start(2), end(3, { code: "INVALID_REQUEST", message: "no" })], model: { provider: "x", model: "y" }, cat: null });
  await no.run(); check(no.did, [], "a refusal does not go on");
}
const failedTurn = (err, seq = 29) => [{ seq: 21, type: "turn.end", reason: { kind: "completed" } }, { seq, type: "turn.end", reason: { kind: "error", error: err } }];
const gemma = { provider: "google", model: "gemma-4-31b-it" };
const xcat = { default: { provider: "openai", model: "gpt-5.3-codex" }, groups: [{ id: "google", models: EXAMPLEX_GOOGLE.map((id) => ({ id })) }] };
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, pressure: { pressureTokens: 15702, projectedTokens: 15790 }, cat: xcat });
  await d.run();
  check(d.did, [["select", "s1", { provider: "google", model: "gemini-pro-latest" }], ["note", "s1", { provider: "google", model: "gemini-pro-latest" }],
                ["session/prompt", "s1", []]],
    "Examplex's QUOTA on Gemma's cap: this conversation goes on Gemini Pro Latest (through the guard), then the turn goes on");
  const { at: _at, ...kept } = d.api.wentOnModel.get("s1");
  check(kept, { seq: 29, from: gemma, to: { provider: "google", model: "gemini-pro-latest" }, cap: 16000, size: 15790 },
    "…and the door keeps what happened for the screen: the cap, the turn's size, the model it went on with");
  d.did.length = 0;
  await d.run();
  check(d.did, [], "…once: the same failed turn is not gone on twice");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: { ...xcat, default: { provider: "google", model: "gemini-3.8-flash" } } });
  await d.run();
  check(d.did[0], ["select", "s1", { provider: "google", model: "gemini-3.8-flash" }], "the office's declared default, when it is this provider's, is the next model");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: xcat, catalogMs: 30 });
  await d.run(2);
  check(d.did.filter((x) => x[0] !== "note").map((x) => x[0]), ["select", "session/prompt"],
    "two items for the same failed turn at once (a second screen, a replayed projection): one selection, one continuation");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: { ...xcat, default: { provider: "google", model: "gemma-4-26b-a4b-it" } } });
  await d.run();
  check(d.did[0], ["select", "s1", { provider: "google", model: "gemini-pro-latest" }], "an open model declared the office's default does not block the next model");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, chosen: { provider: "google", model: "gemini-flash-latest" }, cat: xcat });
  await d.run();
  check(d.did, [], "a model the person chose in the seconds after the failure is never overridden: the door leaves the turn to them");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: xcat, selectFails: true });
  await d.run();
  check(d.did, [], "a selection the harness refused: a QUOTA stays as it is");
  const r = door({ events: failedTurn({ code: "RATE_LIMIT", message: EXAMPLEX_429.message }), model: gemma, cat: xcat, selectFails: true });
  await r.run();
  check(r.did, [["session/prompt", "s1", []]], "…a RATE_LIMIT still goes on, as before, on its own model");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: xcat });
  await d.run();
  // a later failed turn, on the model the door moved it to, minutes after
  const later = door({ events: failedTurn(EXAMPLEX_429, 40), model: { provider: "google", model: "gemini-pro-latest" }, cat: xcat });
  later.api.wentOnModel.set("s1", d.api.wentOnModel.get("s1"));
  await later.run();
  check(later.did, [], "a conversation moved minutes ago is not moved again: two capped models never hand it back and forth");
}
{
  const d = door({ events: failedTurn({ code: "QUOTA", message: DAILY }), model: gemma, cat: xcat });
  await d.run();
  check(d.did, [], "a quota that ran out stays a refusal: nothing selected, nothing sent");
}
{
  const d = door({ events: failedTurn(EXAMPLEX_429), model: gemma, cat: { default: null, groups: [{ id: "google", models: [{ id: "gemma-4-26b-a4b-it" }, { id: "gemma-4-31b-it" }] }] } });
  await d.run();
  check(d.did, [], "a provider with no model but open ones: never another provider, never another open model — the turn stays");
}
{
  const d = door({ events: failedTurn({ code: "RATE_LIMIT", message: EXAMPLEX_429.message }), model: gemma, cat: { default: null, groups: [{ id: "google", models: [{ id: "gemma-4-31b-it" }] }] } });
  await d.run();
  check(d.did, [["session/prompt", "s1", []]], "a RATE_LIMIT with no other model still passes as before: continued on its own model");
}
{
  const d = door({ events: failedTurn({ code: "TIMEOUT", message: "timed out" }), model: gemma, cat: xcat });
  await d.run();
  check(d.did, [["session/prompt", "s1", []]], "a passing fault goes on as before, on its own model");
}
{
  const d = door({ events: [...failedTurn(EXAMPLEX_429), { seq: 30, type: "turn.start" }], model: gemma, cat: xcat });
  await d.run();
  check(d.did, [], "nothing goes on past what happened since (a new turn)");
}

rmSync(office, { recursive: true, force: true });
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
