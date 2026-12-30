// bench.mjs — one model of «עזריה ברגע» on sentences the reader is not sure of: is its letter right, and how fast (DGO-4571).
//   node bench.mjs <engine url> <unsure.jsonl> [--s 55] [--out rows.jsonl] [--ollama <model>] [--root <the DGO>]
// Each line of the file: {act, text, near: [ids], has}. It stops after --s seconds and says how many it did.
import { appendFileSync, readFileSync } from "node:fs";
import { cardsOf } from "../brain/find.mjs";
import { actOfLetter, grammarOf, LETTERS, promptOf } from "../brain/prompt.mjs";

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const URL_ = process.argv[2], OUT = arg("out", ""), OLLAMA = arg("ollama", ""), ROOT = arg("root", new URL("../../..", import.meta.url).pathname), until = Date.now() + 1000 * arg("s", 55);
const of = new Map(cardsOf(ROOT).map((c) => [c.id, c])), rows = readFileSync(process.argv[3], "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));

async function ask(text, cards) {
  const messages = [{ role: "user", content: promptOf(text, cards) }], letters = [...LETTERS.slice(0, cards.length + 1)];
  const body = OLLAMA ? { model: OLLAMA, messages, stream: false, think: false, format: { type: "object", properties: { letter: { enum: letters } }, required: ["letter"] }, options: { temperature: 0, num_predict: 12, num_ctx: 2048 } }
    : { messages, grammar: grammarOf(cards), max_tokens: 2, temperature: 0, cache_prompt: true, chat_template_kwargs: { enable_thinking: false } };
  const t = performance.now(), r = await fetch(URL_ + (OLLAMA ? "/api/chat" : "/v1/chat/completions"), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(Math.max(1000, until - Date.now() + 15000)) });
  if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`); const d = await r.json();
  const said = OLLAMA ? JSON.parse(d.message.content).letter : d.choices[0].message.content;
  return { act: actOfLetter(said, cards), ms: performance.now() - t, read: OLLAMA ? d.prompt_eval_count : d.timings?.prompt_n, kept: d.timings?.cache_n };
}
let right = 0, could = 0; const ms = [], read = [];
for (const l of rows) {
  if (Date.now() > until) break; const cards = l.near.map((i) => of.get(i)).filter(Boolean); let g; try { g = await ask(l.text, cards); } catch (e) { console.log("stopped:", e.message); break; }
  right += g.act === l.act; could += !!l.has; ms.push(g.ms); read.push(g.read || 0); if (OUT) appendFileSync(OUT, JSON.stringify({ text: l.text, want: l.act, got: g.act, reader: l.near[0], ms: Math.round(g.ms) }) + "\n");
}
const med = (a) => [...a].sort((x, y) => x - y)[a.length >> 1] || 0;
console.log(JSON.stringify({ of: ms.length, right, could, ms_middle: Math.round(med(ms)), ms_best: Math.round(Math.min(...ms)), ms_worst: Math.round(Math.max(...ms)), tokens_read: med(read) }));
