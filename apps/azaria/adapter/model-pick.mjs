// WHICH MODEL OF A PROVIDER, WHEN NOBODY NAMED ONE (DGO-3870, msg 6460). On Examplex a Gemini key put Azaria's screen on
// Gemma 4 31B IT, a small open model Google serves beside its own, whose cap is 16,000 input tokens a minute; one Azaria
// request sends it ~15,700 (measured, 2026-12-20 19:58Z), so the second request in a minute is over it. Its second
// message came back 429 and the screen said «ספק המודל עמוס או שהמכסה נגמרה», words for over-use; there was none. Wherever the office picks a provider's model by itself (a
// default whose provider has no key, a provider's card, the next model after such a 429) it took the catalog's FIRST
// model — on Examplex «deep-research-max-preview», a research job, not an agent — or kept what a leaked selection left.
// So the pick is a rule, the same for every provider now and later:
//   1. the declared default, when it is this provider's and still listed;
//   2. its flagship alias: `*-pro-latest`, else `*-flash-latest` (Google's names; any provider that ships such an alias);
//   3. else its first model that is neither an open-weights model served beside its own (gemma, llama, qwen …) nor a
//      special-purpose one (deep research, computer use, robotics, speech, images, embeddings);
//   4. else its first model that is not open; else its first (a computer's Ollama serves only open models: its first).
// An open model stays pickable by name, in the sheet and in the group; it is only never chosen FOR anyone.
// A model's own per-minute input cap is read off the provider's 429 (perMinuteCap): it is that model's ceiling, not a
// quota spent, and the door goes on once on the provider's next model by the same rule (server.mjs goOnAfterFailure).

const tail = (id) => String(id || "").toLowerCase().split("/").pop();
// open-weights families a cloud provider serves beside its own models
const OPEN = /^(?:gemma|codegemma|recurrentgemma|llama|meta-llama|qwen|qwq|phi|mistral-small|ministral|mixtral|granite|lfm|olmo|smollm|deepseek-r1)/;
// models made for one job, never for an agent's turn
const SPECIAL = /deep-research|computer-use|robotics|embedding|embed-|-embed|\btts\b|-tts|transcribe|realtime|native-audio|-audio|imagen|-image|image-|veo-|-live\b|\baqa\b/;

/** Whether an id is an open-weights model a provider serves beside its own (gemma-4-31b-it, meta-llama/llama-4…). */
export const isOpen = (id) => OPEN.test(tail(id));
/** Whether an id is a model made for one job (deep research, computer use, speech, images…), not for an agent's turn. */
export const isSpecial = (id) => SPECIAL.test(String(id || "").toLowerCase());

/** The model the office picks of one provider by itself (the rule above). `models`: the provider's models, ids or
 *  {id} as the harness lists them; `declared`: the office's default model when it is this provider's; `not`: a model, or
 *  a list of them, to pass over (the one that just failed). → an id, or "" when the provider lists none but those. */
export function flagship(models, { declared = "", not = [] } = {}) {
  const skip = new Set(Array.isArray(not) ? not : [not]);
  const ids = (Array.isArray(models) ? models : []).map((m) => (typeof m === "string" ? m : m && m.id)).filter((i) => i && !skip.has(i));
  if (declared && ids.includes(declared)) return declared;
  return ids.find((i) => /-pro-latest$/.test(tail(i))) || ids.find((i) => /-flash-latest$/.test(tail(i)))
    || ids.find((i) => !isOpen(i) && !isSpecial(i)) || ids.find((i) => !isOpen(i)) || ids[0] || "";
}

/** A provider's 429 that names ONE model's input tokens per minute — Google's quotaId
 *  `GenerateContent…InputTokensPerModelPerMinute`, or «input tokens per minute» beside the model it is for — read from
 *  the error's text, however many times it was escaped: {cap, model} (cap null when the text does not say it), or null
 *  for any other failure: a spent quota, anything per day (a 429 that also names one is not a ceiling alone), requests
 *  per minute, an organisation's limit that names no model (another model would not escape it), a wrong key. When the
 *  429 lists several violations, the cap and the model are the per-minute input one's own. */
export function perMinuteCap(text) {
  const t = String(text || "");
  if (!/\b429\b|RESOURCE_EXHAUSTED|rate.?limit|quota/i.test(t) || /PerDay|per[ _-]day/i.test(t)) return null;
  if (!/InputTokensPer(?:Model)?PerMinute|input[ _-]?tokens?[ _-]?(?:count[ _-]?)?per[ _-]?minute/i.test(t)) return null;
  const ID = "([A-Za-z0-9](?:[\\w.:-]*\\w)?)";
  // Google's violation: its quotaId, then its own quotaDimensions (the model) and quotaValue (the cap)
  const id = /InputTokensPer(?:Model)?PerMinute/.exec(t), own = id ? t.slice(id.index, id.index + 600) : "";
  // …or its sentence: «Quota exceeded for metric: …input_token_count, limit: 16000, model: gemma-4-31b»
  const line = new RegExp(`input_token_count[^,\\n]*,\\s*limit:\\s*(\\d+)(?:,\\s*model:\\s*${ID})?`).exec(t);
  const n = (/quotaValue\W+(\d+)/.exec(own) || [])[1] || (line && line[1]) || (/([\d,]+) input tokens per minute/i.exec(t) || [])[1];
  const model = (new RegExp(`"model\\W+${ID}`).exec(own) || [])[1] || (line && line[2]) || null;
  if (!model && !(id && /PerModel/.test(id[0]))) return null;
  return { cap: n ? Number(String(n).replace(/,/g, "")) || null : null, model };
}
