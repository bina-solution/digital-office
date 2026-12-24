// The names and scores a person reads in every model catalog (model-facts.mjs, DGO-3916, DGO-3889).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { HEBREW, scoreKey, scoreOf, scores, scoresOf, withFacts, hebrewModel, startLevel } from "./model-facts.mjs";

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const m = (id, n, created = 1) => ({ id, created, benchmarks: { artificial_analysis: { intelligence_index: n } } });
const reply = { data: [m("anthropic/claude-opus-5.5", 55), m("anthropic/claude-opus-5.5:batch", 54), m("deepseek/deepseek-v4.1-flash-1214", 38, 9),
  m("deepseek/deepseek-v4.1-flash-0901", 30, 5), m("z-ai/glm-5.4", 37), m("x/none", null), m("x/zero", 0), m("x/odd", 1234), { id: "x/bare" }, null] };
const known = scoresOf(reply);

check("one model, one key, however its catalog writes it",
  [scoreKey("anthropic/claude-opus-5.5:batch"), scoreKey("claude-opus-5-5"), scoreKey("claude-opus-4-5-20251101"), scoreKey("qwen3.5:4b")],
  ["claude-opus-5-5", "claude-opus-5-5", "claude-opus-4-5", "qwen3-5-4b"]);
check("only what the index rates", [known["claude-opus-5-5"], known["glm-5-4"], known.none, known.zero, known.odd, known.bare],
  [55, 37, undefined, undefined, undefined, undefined]);
check("a dated release answers without its date, the newest one", known["deepseek-v4-1-flash"], 38);
check("a reply that is not a catalog rates nothing", [scoresOf(null), scoresOf({ data: "x" })], [{}, {}]);
check("a model is found by its name when its id says no version", scoreOf({ id: "deepseek-flash", name: "DeepSeek-V4.1-Flash" }, known), 38);
check("a local model takes no other's score", scoreOf({ id: "deepseek-r1:1.5b", name: "deepseek-r1:1.5b · 1.8B" }, known), null);
// the second reader (DGO-3916): a small local cut read the full model's score, and Sonnet its thinking variant's
const vs = scoresOf({ data: [m("a/sonnet-3.7:thinking", 41), m("a/sonnet-3.7:free", 34), m("a/sonnet-3.7", 35), m("deepseek/deepseek-r1", 27)] });
check("the plain id's score, whatever comes first", [vs["sonnet-3-7"], vs["sonnet-3-7-thinking"]], [35, 41]);
check("a computer's own «:latest» is not the model the index rates", scoreOf({ id: "deepseek-r1:latest", name: "deepseek-r1:latest" }, vs), null);

const cat = { default: { provider: "anthropic" }, routableProviders: ["anthropic"], groups: [
  { id: "anthropic", name: "Anthropic · Claude", models: [{ id: "claude-opus-5-5", name: "Claude Opus 5.5" }, { id: "claude-fable-5" }] },
  { id: "dgo-ollama-examplen", name: "מודל מקומי · examplen", models: [{ id: "qwen3.5:4b" }] }], models: [{ id: "claude-opus-5-5" }] };
const got = withFacts(cat, known);
check("a provider carries its Hebrew name, a model its score, and nothing else moves", got, { default: { provider: "anthropic" }, routableProviders: ["anthropic"],
  groups: [{ id: "anthropic", name: "Anthropic · Claude", models: [{ id: "claude-opus-5-5", name: "Claude Opus 5.5", he: "קלוד אופוס 5.5", score: 55 }, { id: "claude-fable-5", he: "קלוד פייבל 5" }], he: "אנטרופיק" },
    { id: "dgo-ollama-examplen", name: "מודל מקומי · examplen", models: [{ id: "qwen3.5:4b", he: "קוון 3.5 4b" }] }], models: [{ id: "claude-opus-5-5", he: "קלוד אופוס 5.5", score: 55 }] });
check("a model's Hebrew name, from its own", ["Claude Opus 5.5", "DeepSeek-V4.1-Flash", "GLM-5.3 Flash", "Gemini 3.8 Flash-Lite", "Meta: Llama 4 Pro", "anthropic/claude-haiku-5.5", "gemma4:12b · 11.9B", "claude-haiku-4-5", "claude-opus-4-20250514", "Claude Sonnet 4 (2025-05-14)", "Auto (Pro / Max)"].map(hebrewModel),
  ["קלוד אופוס 5.5", "דיפסיק V4.1 פלאש", "גלם 5.3 פלאש", "ג'מיני 3.8 פלאש לייט", "לאמה 4 פרו", "קלוד הייקו 5.5", "ג'מה 4 12b", "קלוד הייקו 4.5", "קלוד אופוס 4 20250514", "קלוד סונט 4", "Auto פרו / מקס"]);
check("a name with no word of ours has none", ["Muse Glimmer 1.5", "lfm2.5:8b", "constructor", "", null].map(hebrewModel), ["", "", "", "", ""]);
check("the catalog it was given is not changed", cat.groups[0].models[0].score, undefined);
const lv = (...ids) => ({ reasoning: { efforts: ids.map((id) => ({ id })) } });
check("the level nobody chose: xhigh, the nearest below it, or none", [startLevel("anthropic", lv("low", "xhigh", "max")), startLevel("glm", lv("low", "high", "max")), startLevel("x", lv("off", "max")),
  startLevel("google", {}), startLevel("x", null), startLevel("dgo-ollama-dell", lv("low", "high"))], ["xhigh", "high", "", "", "", ""]);
check("no catalog, no groups: as it came", [withFacts(null, known), withFacts({ default: null }, known)], [null, { default: null }]);

// every provider the screen offers has a Hebrew name (msg 5344: a provider added later asks nobody for one — this does)
const ui = fs.readFileSync(new URL("./ui.mjs", import.meta.url), "utf8");
const rows = /^const OFFERS = \{\n([\s\S]*?)^\};/m.exec(ui)[1].split("\n").map((l) => /^ {2}([\w-]+|"[^"]+"): \{.*?(?:group: "([^"]+)")?.*\},?$/.exec(l) && [l]).filter(Boolean)
  .map(([l]) => /group: "([^"]+)"/.exec(l)?.[1] || /^ {2}"?([\w-]+)/.exec(l)[1]);
check("every provider of the screen's table is named", [rows.length >= 6, rows.filter((id) => !HEBREW[id])], [true, []]);

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "facts-")), file = path.join(dir, "model-scores.json");
check("no file yet: nothing rated", scores(file), {});
fs.writeFileSync(file, JSON.stringify({ scores: { a: 1 } }));
check("the file is read when it is there", scores(file), { a: 1 });
fs.writeFileSync(file, JSON.stringify({ scores: { a: 2 } })); fs.utimesSync(file, 9e8, 9e8);
check("and again when it changed", scores(file), { a: 2 });
fs.writeFileSync(file, "{"); fs.utimesSync(file, 8e8, 8e8);
check("a broken file keeps the last scores", scores(file), { a: 2 });
fs.rmSync(dir, { recursive: true, force: true });
console.log(bad ? `${bad} failed` : "all passed");
process.exit(bad ? 1 : 0);
