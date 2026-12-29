// WHAT A PERSON READS BESIDE A PROVIDER AND A MODEL (DGO-3916, msg 6699: «להכל צריך שיהיה שמות באנגלית ועברית וציון למודל …
// שאין כפילויות וחוסר ארגון … הכל מנוהל בתוך יישום עזריה»; DGO-3889, msg 6530: a score by an accepted weighted average, «שאנשים
// ידעו מה לבחור»). ONE HOME: every catalog this door gives — GET /v1/models, which the group's relay and `dgo azaria models`
// read, and the screen's /ui/models — passes through withFacts, so no reader keeps a list of its own:
//   · `he` on a provider's group: its Hebrew name, as it is said after a model («היי אופוס אנטרופיק»). A provider with no
//     line here has none, and is said by its own name's sound (the relay's route.heard, G137);
//   · `he` on a model whose name has words with a Hebrew spelling: «קלוד אופוס 5.5», «ג'מיני 3.8 פלאש» — shown beside its
//     own name in a Hebrew DGO, and found by it;
//   · `score` on a model: the Artificial Analysis Intelligence Index, 0-100, one weighted average of the public tests, the
//     same measure for every company. Read by tools/llm-routes.mjs from the public catalog OpenRouter serves (no key, asked
//     every six hours) into $DSH_HOME/model-scores.json. A model the index does not rate has no `score`: never a guess,
//     never another scale's number. A company's older models leave the index as it moves on.
import fs from "node:fs";
import path from "node:path";

// by the route's id; the group's words for the Claude app («דסקטופ») are the relay's, for it is no provider of this catalog
export const HEBREW = {
  "deepseek-official": "דיפסיק", openai: "ג'יפיטי", anthropic: "אנטרופיק", glm: "גלם", "glm-coding": "קודינג",  // @i18n-ok
  "google-gemini": "ג'מיני", google: "ג'מיני", openrouter: "אופן ראוטר", "bina-net": "בינה נט",  // @i18n-ok
};

// the words of the models' names as they are said here; a word that is not in it stays as the company writes it
const HEBREW_WORDS = { claude: "קלוד", opus: "אופוס", sonnet: "סונט", haiku: "הייקו", fable: "פייבל", gemini: "ג'מיני", gemma: "ג'מה",  // @i18n-ok
  deepseek: "דיפסיק", glm: "גלם", qwen: "קוון", llama: "לאמה", mistral: "מיסטרל", grok: "גרוק", kimi: "קימי", flash: "פלאש", lite: "לייט",  // @i18n-ok
  pro: "פרו", turbo: "טורבו", max: "מקס", mini: "מיני", preview: "תצוגה מקדימה", latest: "האחרון" };  // @i18n-ok
/** A model's Hebrew name — «Claude Opus 5.5» → «קלוד אופוס 5.5», «qwen3.5:4b» → «קוון 3.5 4b» — or "" when no word of it has one. */
export function hebrewModel(name) {
  let found = false;
  const said = String(name || "").replace(/^[^:/]{1,40}:\s+/, "").replace(/\s*·.*$/, "").replace(/^[^/\s]+\//, "")
    .replace(/\s*\(\d[\d-]*\)$/, "").replace(/(?<=-\d)-(?=\d(?!\d))/g, ".")              // a date behind it; an id's «4-5» is 4.5
    .split(/[\s\-:()]+|(?<=[a-z]{3})(?=\d)/i).filter(Boolean)
    .map((w) => { const h = Object.hasOwn(HEBREW_WORDS, w.toLowerCase()) ? HEBREW_WORDS[w.toLowerCase()] : ""; found = found || !!h; return h || w.replace(/^v(?=\d)/, "V"); });
  return found ? said.join(" ") : "";
}

/** The thinking level a conversation starts on when nobody chose one (msg 6712, 7139): «אקסטרה», else the nearest below it
 *  the model has; "" when it lists none, or runs on a computer of the office, where a level is minutes of waiting. */
export function startLevel(provider, model) {
  const e = model && model.reasoning && model.reasoning.efforts, has = new Set((Array.isArray(e) ? e : []).map((x) => x && x.id));
  return /^dgo-ollama-|ollama|local/.test(provider || "") ? "" : ["xhigh", "high", "medium", "low"].find((x) => has.has(x)) || "";
}

/** One model's key in every catalog: no company before it, no way of serving after it («:batch», «:free»), one dash for any
 *  mark — «anthropic/claude-opus-5.5:batch» and Anthropic's own «claude-opus-5-5» are both claude-opus-5-5. Any other word
 *  after the colon stays, for it is another model: «:thinking» is rated apart, and a computer's own «deepseek-r1:latest»
 *  is a small cut of the model the index rates. */
export const scoreKey = (id) => String(id || "").toLowerCase().split("/").pop().replace(/:(?:batch|free|nitro|floor|online|extended|exacto)$/, "")
  .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").replace(/-20\d{6}$/, "");

/** The public catalog's reply → {key: index}. A key said twice keeps the plain id's, else the first; a release's date («…-1214», «…-0528») also
 *  answers without it, for the newest such release. */
export function scoresOf(reply) {
  const out = {}, dated = new Map();
  const rows = reply && Array.isArray(reply.data) ? reply.data.filter((m) => m && typeof m.id === "string") : [];
  for (const m of [...rows.filter((m) => !m.id.includes(":")), ...rows.filter((m) => m.id.includes(":"))]) {
    const b = m.benchmarks && m.benchmarks.artificial_analysis;
    const n = b && b.intelligence_index;
    if (typeof n !== "number" || !(n > 0 && n <= 100)) continue;
    const k = scoreKey(m.id), plain = k.replace(/-(?:0[1-9]|1[0-2])\d{2}$/, "");
    if (!Object.hasOwn(out, k)) out[k] = n;
    if (plain !== k && (!dated.has(plain) || dated.get(plain).at < (Number(m.created) || 0))) dated.set(plain, { at: Number(m.created) || 0, n });
  }
  for (const [k, v] of dated) if (!Object.hasOwn(out, k)) out[k] = v.n;
  return out;
}

const FILE = () => path.join(process.env.DSH_HOME || "/data/dsh", "model-scores.json");
let kept = { file: "", mtime: -1, scores: {} };
/** The scores as last written ({} before the first read of the catalog); read again only when the file changed. */
export function scores(file = FILE()) {
  try {
    const mtime = fs.statSync(file).mtimeMs;
    if (kept.file !== file || kept.mtime !== mtime) kept = { file, mtime, scores: JSON.parse(fs.readFileSync(file, "utf8")).scores || {} };
  } catch { if (kept.file !== file) kept = { file, mtime: -1, scores: {} }; }
  return kept.scores;
}

/** A model's score by its id, else by its name — «deepseek-flash» is «DeepSeek-V4.1-Flash» — or null. */
export function scoreOf(m, known = scores()) {
  for (const k of [scoreKey(m && m.id), scoreKey(m && m.name)]) if (k && Object.hasOwn(known, k)) return known[k];
  return null;
}
const rated = (ms, known) => (Array.isArray(ms) ? ms.map((m) => {
  if (!m || typeof m !== "object") return m;
  const n = scoreOf(m, known), he = hebrewModel(m.name || m.id);
  return { ...m, ...(he ? { he } : {}), ...(n === null ? {} : { score: n }) };
}) : ms);

/** A model catalog with both: `groups` (the providers') and `models` (the Claude app's, when it rides beside them). */
export function withFacts(catalog, known = scores()) {
  if (!catalog || typeof catalog !== "object") return catalog;
  return { ...catalog,
    ...(Array.isArray(catalog.groups) ? { groups: catalog.groups.map((g) => (g && typeof g === "object"
      ? { ...g, ...(HEBREW[g.id] ? { he: HEBREW[g.id] } : {}), models: rated(g.models, known) } : g)) } : {}),
    ...(Array.isArray(catalog.models) ? { models: rated(catalog.models, known) } : {}) };
}
