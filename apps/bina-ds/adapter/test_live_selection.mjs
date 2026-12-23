// DGO-3802 (msg 6107): a model selected through the door is on the session's row at once. Measured 2026-12-20 on the
// HP, a blank session: after the selection the row named no model for 10 s — the stream did not carry it and the list
// that did came later — and the relay's first message goes in that gap, so Azaria's screen named the office's default
// (GLM) all through a turn that ran on Gemini. `class Live` is read out of server.mjs itself (the server listens on
// import), so this tests the code that runs. Run: node test_live_selection.mjs   (exit 1 on a failed check; G72 runs it).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const src = readFileSync(path.join(here, "server.mjs"), "utf8");
const cls = /class Live \{[\s\S]*?\n}\n/.exec(src)?.[0];
if (!cls) { console.error("FAIL could not find class Live in server.mjs"); process.exit(1); }
if (!/\n  noteSelection\(id, m\) \{/.test(cls)) { console.error("FAIL class Live has no noteSelection(id, m)"); process.exit(1); }
// eslint-disable-next-line no-new-func
const Live = new Function("rpc", "mux", "goOnAfterFailure", "LIST_REFRESH_MS", "LIST_SOON_MS", `${cls}return Live;`)(
  () => Promise.resolve({ items: [] }), {}, () => {}, 20000, 8000);

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
// what the row says: summary() in server.mjs reads `next || lastUsed`
const model = (live, id) => { const v = live.items.get(id).projections.values.modelSelection; return v ? (v.next || v.lastUsed || null) : null; };
const GLM = { provider: "glm", model: "glm-5.4" }, GEMINI = { provider: "google-gemini", model: "gemini-3.8-flash" };
const DS = { provider: "deepseek-official", model: "deepseek-v4-pro" };
// a list's projections, asked for `dt` ms before (<0) or after (>0) the session's last noted selection
const list = (live, id, seq, sel, dt) => {
  const at = live.items.get(id)?.selected?.at ?? Date.now();
  live.mergeProjections(live.entry(id), { asOfSeq: seq, values: { modelSelection: sel } }, at + dt);
};
const BEFORE = -50, AFTER = 50;

// 6107's own shape: a blank session, Gemini selected, the stream silent, the lists that come after
let live = new Live();
live.apply({ type: "projection", sessionId: "s1", seq: 5, key: "title", value: "«@gemini» msg 6105" });
check(model(live, "s1"), null, "a blank session names no model");
live.noteSelection("s1", GEMINI);
check(model(live, "s1"), GEMINI, "the selection is on its row the moment the harness took it");
list(live, "s1", 6, { lastUsed: null, next: null }, BEFORE);
check(model(live, "s1"), GEMINI, "a list asked for before the selection (it names nothing) does not take it away");
live.apply({ type: "projection", sessionId: "s1", seq: 7, key: "turn", value: { running: true } });
check(model(live, "s1"), GEMINI, "the turn's own projections leave it");
list(live, "s1", 8, { lastUsed: null, next: GEMINI }, AFTER);
check([model(live, "s1"), live.items.get("s1").selected], [GEMINI, null], "a list asked for after it is the truth, and ends the note");
list(live, "s1", 9, { lastUsed: GEMINI, next: GLM }, AFTER);
check(model(live, "s1"), GLM, "after that the harness's word is the row's (a choice in its own picker)");

// a conversation on GLM switched to Gemini from Azaria's screen, then put back on GLM in the harness's own picker,
// which only a list reports (the second reader's first case)
live = new Live();
list(live, "s2", 3, { lastUsed: GLM, next: GLM }, AFTER);
live.noteSelection("s2", { ...GEMINI, effort: "high" });
check(model(live, "s2"), { ...GEMINI, reasoningEffort: "high" }, "a switch shows at once, its effort under the harness's name");
list(live, "s2", 4, { lastUsed: GLM, next: GLM }, BEFORE);
check(model(live, "s2").model, GEMINI.model, "a list asked for before the switch (it still names GLM) does not put GLM back");
list(live, "s2", 5, { lastUsed: GLM, next: GLM }, AFTER);
check([model(live, "s2"), live.items.get("s2").selected], [GLM, null], "a list asked for after it that names GLM again is a real switch back");

// two selections in a row, GLM → Gemini → DeepSeek, and a list from before both (the second reader's second case)
live = new Live();
list(live, "s3", 3, { lastUsed: GLM, next: GLM }, AFTER);
live.noteSelection("s3", GEMINI);
live.noteSelection("s3", DS);
list(live, "s3", 4, { lastUsed: GLM, next: GLM }, BEFORE);
check(model(live, "s3"), DS, "a list from before both selections leaves the last one");

// the stream's own word and its baseline are the truth
live = new Live();
live.noteSelection("s4", GEMINI);
live.apply({ type: "projection", sessionId: "s4", seq: 5, key: "modelSelection", value: { lastUsed: GEMINI, next: GEMINI } });
check([model(live, "s4"), live.items.get("s4").selected], [GEMINI, null], "the stream's own modelSelection is the truth, and ends the note");
live.noteSelection("s4", DS);
live.apply({ type: "baseline", value: { projections: { s4: { asOfSeq: 9, values: { modelSelection: { lastUsed: GEMINI, next: DS } } } } } });
check([model(live, "s4"), live.items.get("s4").selected], [DS, null], "a stream baseline (it reopened after the selection) is the truth too");

// the route and the screen both note it, and only once the selection was taken (a refusal throws first)
check(/const r = await selectSessionModel\(rpc, id, b\); live\.noteSelection\(id, b\);/.test(src), true,
  "the door's model route notes the selection after selectSessionModel answered");
check(/selectModel: \(id, m\) => selectSessionModelSoon\(rpc, id, m\)\.then\(\(r\) => \{ live\.noteSelection\(id, m\); return r; \}\)/.test(src), true,
  "Azaria's screen (a new conversation on a model, a switch) notes it once the harness took it");
check(/const since = Date\.now\(\);\n\s*this\.listPending = rpc\("session\/list"[\s\S]{0,400}this\.mergeProjections\(cur, s\.projections, since\);/.test(src), true,
  "a list says when it was asked for");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
