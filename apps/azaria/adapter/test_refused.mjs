// DGO-4358, DGO-4489: a provider that refuses every request is shown as one that cannot be used now, and moves nobody. The
// harness's `routableProviders` means «has a key». The door keeps each provider's last refusal of that class until a turn
// on it ends well (refused.mjs, fed from server.mjs at every turn's end), leaves it out of the `routableProviders` the
// screen gets and names it in `refusingProviders` (ui.mjs models()); the screen's engineChoice stays on the model he
// chose. The screen's function and the door's wiring are read out of web/app.js and server.mjs themselves, and models() is asked through the real door. Run: node test_refused.mjs   (exit 1 on a failed check).
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";          // no Claude app here: it answers «not installed» at once
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");
const { REFUSES_ALL, REFUSAL_MS, createRefusals, lastEnd, verdictOf } = await import("./refused.mjs");

const here = path.dirname(fileURLToPath(import.meta.url));
const app = readFileSync(path.join(here, "..", "web", "app.js"), "utf8");
const server = readFileSync(path.join(here, "server.mjs"), "utf8");

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// ── the class: the words the screen says «ספק המודל סירב לבקשה» for ─────────────────────────────────────────────────
const said = /if \((\/[^\n]*?\/i)\.test\(t\)\) return L\("ספק המודל סירב לבקשה\./.exec(app)?.[1];
check(said, String(REFUSES_ALL), "the door's class is the screen's own match for «ספק המודל סירב לבקשה» (web/app.js reasonHe)");

const end = (reason, seq = 15, at = "2026-12-26T20:10:08.513Z") => ({ seq, at, turn: 1, type: "turn.end", reason });
const error = (code, message) => ({ kind: "error", error: { code, message } });
// the turn's end as the door read it on 2026-12-26 (session-f9200f67, seq 15)
const ANTHROPIC_400 = error("INVALID_REQUEST", '400 {"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."},"request_id":"req_011CexampleExampleExample"}');
const PER_MINUTE = error("QUOTA", '429 {"error":{"code":429,"message":"You exceeded your current quota. Please recharge or wait.","status":"RESOURCE_EXHAUSTED","details":[{"@type":"type.googleapis.com/google.rpc.QuotaFailure","violations":[{"quotaMetric":"generativelanguage.googleapis.com/generate_content_paid_tier_input_token_count","quotaId":"GenerateContentPaidTierInputTokensPerModelPerMinute","quotaDimensions":{"model":"gemma-4-31b"},"quotaValue":"16000"}]}]}}');
check([ANTHROPIC_400, error("QUOTA", '429: {"code":"1113","message":"Insufficient balance or no resource package. Please recharge."}'),
  error("QUOTA", "402: Insufficient Balance")].map((r) => verdictOf(end(r))), ["refused", "refused", "refused"],
  "Anthropic's 400, Z.ai's 429 and DeepSeek's 402 are each the provider refusing every request");
check([{ kind: "completed" }, { kind: "max-tokens" }, "completed"].map((r) => verdictOf(end(r))), ["ok", "ok", "ok"],
  "a turn the model answered ended well (a cut answer is an answer)");
check([{ kind: "aborted", reason: { kind: "disposed" } }, error("TRANSPORT", "fetch failed"), error("AUTH", "401 Unauthorized"),
  error("INVALID_REQUEST", '400 {"message":"max_tokens: 9 > 402"}'), PER_MINUTE, null].map((r) => verdictOf(end(r))),
  [null, null, null, null, null, null],
  "a stop, the network, a key, another 400 and one model's per-minute ceiling say nothing of the provider");

const turn = [{ seq: 4, type: "turn.start" }, { seq: 8, type: "user", text: "היי" }, end(ANTHROPIC_400)];
check(lastEnd(turn), { seq: 15, at: Date.parse("2026-12-26T20:10:08.513Z"), verdict: "refused" }, "a conversation's last turn: its end's seq, time and verdict");
check(lastEnd([...turn, { seq: 18, type: "turn.start" }]), null, "a turn that is still running says nothing yet");
check(lastEnd([{ seq: 1, type: "user" }]), null, "…and neither does a conversation with no turn's end");

// ── the record ──────────────────────────────────────────────────────────────────────────────────────────────────────
const dir = mkdtempSync(path.join(tmpdir(), "refused-"));
const file = path.join(dir, "refused-providers.json");
let clock = 1_000_000;
const now = () => clock;
const r = createRefusals({ file, now });
check(r.list(), [], "nothing refused: nothing is left out");
check([r.note("anthropic", "refused", clock), r.list()], [true, ["anthropic"]], "a refused turn: its provider is kept");
check([r.note("anthropic", null, clock + 1), r.note("", "refused", clock), r.list()], [false, false, ["anthropic"]], "an end that says nothing, or names no provider, changes nothing");
check([r.note("anthropic", "ok", clock - 5), r.list()], [false, ["anthropic"]], "a turn that ended well BEFORE the refusal does not clear it");
check(createRefusals({ file, now }).list(), ["anthropic"], "a restart keeps it (the file in DSH_HOME)");
check([r.note("anthropic", "ok", clock + 10), r.list(), createRefusals({ file, now }).list()], [true, [], []], "a turn on it that ended well since clears it — in the file too");
r.note("glm", "refused", clock);
clock += REFUSAL_MS - 1;
check(r.list(), ["glm"], "a refusal younger than six hours holds");
check([r.note("glm", "refused", clock), (clock += REFUSAL_MS - 1, r.list())], [true, ["glm"]], "a newer refusal is the one that counts");
clock += 1;
check([r.list(), createRefusals({ file, now }).list()], [[], []], "six hours with no turn on it: it may be tried again");
r.note("glm", "refused", clock);
check([r.forgive("glm-x", undefined), r.forgive("glm", "glm-coding"), r.list()], [false, true, []], "a new key for the provider forgets what the old one was refused");
// ends are read conversation by conversation, in no order, and all again after a restart (second reader)
check([r.note("glm", "refused", clock - 1), r.note("glm", "refused", clock), r.list()], [false, false, []],
  "a refusal from before the new key, read after it, does not bring the provider back");
clock += 5000;
check([r.note("xai", "ok", clock), r.note("xai", "refused", clock - 1000), r.list()], [false, false, []],
  "one conversation's older refusal, read after another's turn that ended well, is not taken");
check([createRefusals({ file, now }).note("xai", "refused", clock - 1000), createRefusals({ file, now }).note("glm", "refused", clock - 5001)], [false, false],
  "…nor after a restart, when every conversation's last end is read again");
check([r.note("xai", "refused", clock + 1), r.list()], [true, ["xai"]], "a refusal after that good turn is taken");
check([r.note("openai", "refused", clock - REFUSAL_MS), r.list()], [false, ["xai"]], "a refusal already six hours old is not taken");
r.note("xai", "ok", clock + 2);
writeFileSync(file, "{not json");
check(createRefusals({ file, now }).list(), [], "a file that does not read starts with none, and does not stop the door");

// ── what the screen gets, and what its own engineChoice does with it ───────────────────────────────────────────────
const catalog = {
  default: { provider: "anthropic", model: "claude-opus-5-5" }, routableProviders: ["anthropic", "deepseek-official"],
  groups: [{ id: "anthropic", name: "Anthropic", models: [{ id: "claude-opus-5-5" }] },
           { id: "deepseek-official", name: "DeepSeek", models: [{ id: "deepseek-v4-pro" }, { id: "deepseek-v4-flash" }] }],
};
const office = mkdtempSync(path.join(tmpdir(), "office-"));
const refusals = createRefusals({ now });
const rpc = async (method) => {
  if (method === "session/modelCatalog") return structuredClone(catalog);
  if (method === "credentials/describe") return { views: {} };
  if (method === "credentials/set") return undefined;
  throw new Error(`unexpected ${method}`);
};
const make = (extra) => createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, rpc,
                                   refreshList: () => {}, office, vaultSet: async () => {}, ...extra });
async function call(handle, method, p, body) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" },
    headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body !== undefined ? { "content-type": "application/json" } : {}) },
    async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; }, on() {} };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  try { return { status: res.status, data: JSON.parse(res.text) }; } catch { return { status: res.status, data: null }; }
}
// the screen's engineChoice, read out of web/app.js, over the door's answer
const body = /\n  function engineChoice\(\) \{[\s\S]*?\n  \}\n/.exec(app)?.[0];
const routableSrc = /\n  const routable = \(provider\) => [^\n]*\n/.exec(app)?.[0];
if (!body || !routableSrc) { console.error("FAIL could not find engineChoice / routable in web/app.js"); process.exit(1); }
const choice = (models, pick = null, signedIn = []) => {
  const st = { pick, models, face: "chat" };
  const claudeOk = (id) => signedIn.includes(id);
  const claudes = () => signedIn.map((id) => ({ id, installed: true, signed_in: true }));
  // eslint-disable-next-line no-new-func
  return new Function("st", "claudeOk", "claudes", `${routableSrc}${body}\nreturn engineChoice();`)(st, claudeOk, claudes);
};

const ui = make({ refusals });
let m = (await call(ui, "GET", "/ui/models")).data;
check(m.azaria.routableProviders, ["anthropic", "deepseek-official"], "no refusal: the screen gets the harness's own list");
check(choice(m), { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" }, "…and a new conversation opens on the default");

refusals.note("anthropic", "refused", clock);
m = (await call(ui, "GET", "/ui/models")).data;
check(m.azaria.routableProviders, ["deepseek-official"], "the default's provider refused its last turn: it is not in the list the screen gets");
check(m.azaria.groups.map((g) => g.id), ["anthropic", "deepseek-official"], "…its models are still listed (a conversation that runs on it reads its name from them)");
check(m.azaria.refusingProviders, ["anthropic"], "…and it is named as refusing, apart from a provider with no key");
check(choice(m), { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" },
  "a new conversation stays on the default: no automatic move between models on a failure (msgs 3979, 4613, DGO-4489)");
check(choice(m, { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" }),
  { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" }, "…and so does a model he picked");
check(choice({ ...m, faces: { chat: { engine: "claude", app: "bina-claude", follow: true } } }, null, ["bina-claude"]), { engine: "claude", app: "bina-claude" },
  "the office's default engine still comes first");
refusals.note("deepseek-official", "refused", clock);
m = (await call(ui, "GET", "/ui/models")).data;
check([m.azaria.routableProviders, choice(m, null, ["bina-claude"])], [[], { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" }],
  "every provider refuses: still the default, not a Claude app nobody chose");
check((await call(make({}), "GET", "/ui/models")).data.azaria.routableProviders, ["anthropic", "deepseek-official"],
  "a door given no record answers as before");

refusals.note("deepseek-official", "ok", clock + 1);
m = (await call(ui, "GET", "/ui/models")).data;
check(m.azaria.routableProviders, ["deepseek-official"], "a turn on a provider ended well: it is back");
// a catalog with no routable list (the screen reads every group as routable): one is made only to leave something out
delete catalog.routableProviders;
m = (await call(ui, "GET", "/ui/models")).data;
check(m.azaria.routableProviders, ["deepseek-official"], "a catalog that names no routable list: its groups, less the refusing one");
refusals.forgive("anthropic");
m = (await call(ui, "GET", "/ui/models")).data;
check("routableProviders" in m.azaria, false, "…and nothing is added to it when no provider refuses");
catalog.routableProviders = ["anthropic", "deepseek-official"];

// a new key pasted on the screen: the provider may be tried again at once
clock += 1000;
refusals.note("anthropic", "refused", clock);
check(refusals.list(), ["anthropic"], "(it refuses again)");
const put = await call(ui, "POST", "/ui/providers/anthropic/key", { key: "sk-test-0123456789abcdef" });
check([put.status, refusals.list()], [200, []], "a new key for a refusing provider forgets the refusal");

// ── the door's wiring: every conversation's last turn is looked at, once, and goes to the provider it ran on ───────
const fn = (name) => new RegExp(`(?:async )?function ${name}\\([\\s\\S]*?\\n}\\n`).exec(server)?.[0];
for (const n of ["noteTurnEndSoon", "noteTurnEnd"]) if (!fn(n)) { console.error(`FAIL could not find ${n} in server.mjs`); process.exit(1); }
check(/\n      this\.onMoved\?\.\(item\.sessionId\);/.test(server) && /\nlive\.onMoved = noteTurnEndSoon;\n/.test(server), true,
  "a conversation whose projections moved has its last turn looked at (Live.apply → noteTurnEndSoon)");
check(/faces: \(apps\) => \(faces = createFaces\([^\n]*\n?[^\n]*refusals,/.test(server), true, "the screen's door is given the record");
{
  // GET /v1/models, its own lines: the group's relay reads who refuses there, beside the harness's untouched list (DGO-3360)
  const src = /if \(req\.method === "GET" && p === "\/v1\/models"\) \{\n([\s\S]*?)\n  \}\n/.exec(server)?.[1];
  const AsyncFunction = (async () => {}).constructor;
  const door = (list, models) => new AsyncFunction("rpc", "engines", "q", "withFacts", "refusals", src || "return [0, {}]")(
    async () => ({ routableProviders: ["glm", "deepseek-official"], groups: [] }), { models: async () => models }, new URLSearchParams(), (d) => d, { list: () => list });
  check(await door(["glm"], null), [200, { routableProviders: ["glm", "deepseek-official"], groups: [], refusingProviders: ["glm"] }],
    "the door's catalog names the refusing provider, and its routable list stays the harness's");
  check((await door([], [{ id: "opus" }]))[1], { routableProviders: ["glm", "deepseek-official"], groups: [], models: [{ id: "opus" }], refusingProviders: [] },
    "…and none when none refuses, with the default engine's own models still beside it");
}
{
  const noted = [], asked = [];
  const rec = { note: (p, v, at) => { noted.push([p, v, at]); return true; } };
  let events = turn, moved = null;
  const liveFake = { items: new Map([["s1", { projections: { values: { modelSelection: { lastUsed: { provider: "anthropic", model: "claude-opus-5-5" } } } } }],
                                     ["s2", { projections: { values: {} } }]]) };
  // eslint-disable-next-line no-new-func
  const { noteTurnEndSoon, noteTurnEnd, endTimers } = new Function("lastEnd", "snapshotEvents", "live", "refusals", "console",
    `const END_SETTLE_MS = 30;\nconst endTimers = new Map(), endNoted = new Map();\n${fn("noteTurnEndSoon")}\n${fn("noteTurnEnd")}\nreturn { noteTurnEndSoon, noteTurnEnd, endTimers };`,
  )(lastEnd, async (id, n) => { asked.push([id, n]); moved?.(); return events; }, liveFake, rec, { error() {} });
  await noteTurnEnd("s1");
  check(noted, [["anthropic", "refused", Date.parse("2026-12-26T20:10:08.513Z")]], "a refused turn is noted for the provider it ran on, at the turn's own time");
  await noteTurnEnd("s1");
  check(noted.length, 1, "the same end is noted once");
  events = [...turn, { seq: 18, type: "turn.start" }, end({ kind: "completed" }, 30, "2026-12-26T21:00:00.000Z")];
  await noteTurnEnd("s1");
  check(noted[1], ["anthropic", "ok", Date.parse("2026-12-26T21:00:00.000Z")], "the next turn, which ended well, is noted too");
  await noteTurnEnd("s2");
  check(noted.length, 2, "a conversation whose provider is not known notes nothing");
  liveFake.items.get("s2").projections.values.modelSelection = { lastUsed: { provider: "glm" } };
  await noteTurnEnd("s2");
  check(noted[2], ["glm", "ok", Date.parse("2026-12-26T21:00:00.000Z")], "…and that end is still noted once its provider is known");
  // a model chosen while the events were being read: the end is not given to the new provider (second reader)
  liveFake.items.set("s3", { projections: { values: { modelSelection: { lastUsed: { provider: "anthropic" } } } } });
  moved = () => { liveFake.items.get("s3").projections.values.modelSelection = { lastUsed: { provider: "deepseek-official" } }; };
  await noteTurnEnd("s3");
  moved = null;
  check(noted.length, 3, "a conversation whose model changed while its events were read notes nothing for either provider");
  asked.length = 0;
  for (let i = 0; i < 5; i += 1) noteTurnEndSoon("s1");
  check([asked.length, endTimers.size], [0, 1], "while a conversation's projections still move, nothing is read");
  await new Promise((done) => setTimeout(done, 120));
  check([asked, endTimers.size], [[["s1", 12]], 0], "once they stand still its events are read once");
}

rmSync(dir, { recursive: true, force: true });
rmSync(office, { recursive: true, force: true });
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
