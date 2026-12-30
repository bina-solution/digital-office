// say.mjs — draws sentences from say.txt, with the words of every input marked, for train.mjs (DGO-4571).
//   node say.mjs <out.jsonl> [--n 260] [--seed 1]      each line {act, text, in, call}
// An act of the cards (find.mjs) with no pattern of its own is said by its `when`, with a word before or after it.
import { readFileSync, writeFileSync } from "node:fs";
import { cardsOf } from "../brain/find.mjs";

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
let seed = +arg("seed", 1); const EACH = +arg("n", 260);
const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const pick = (a) => a[Math.floor(rnd() * a.length)];

const lists = {}, acts = {}; let act = "";
for (const raw of readFileSync(new URL("./say.txt", import.meta.url), "utf8").split("\n")) {
  const line = raw.trimEnd(); if (!line || line[0] === "#") continue;
  const l = /^@(\w+) (.*)$/.exec(line); if (l) { lists[l[1]] = l[2].split(" | ").map((s) => s.trim()); continue; }
  const a = /^= (\S+)$/.exec(line); if (a) { act = a[1]; acts[act] = []; continue; } acts[act].push(line);
}
// one drawing of a pattern: the innermost brackets first, then the lists, an input's words kept with their place
function draw(p) {
  while (/\([^()]*\)/.test(p)) p = p.replace(/\(([^()]*)\)/, (_, s) => pick(s.split("|")));
  let text = "", at = 0; const got = {};
  for (const m of p.matchAll(/\{(?:(\w+):)?([\w+]+)\}/g)) {
    text += p.slice(at, m.index); at = m.index + m[0].length;
    const words = m[2] === "song+artist" ? (rnd() < 0.5 ? pick(lists.song) : `${pick(lists.song)} ${/^[a-z]/.test(p) ? "by" : "של"} ${pick(lists.artist)}`) : pick(lists[m[2]]);
    if (m[1]) got[m[1]] = words; text += words;
  }
  return { text: (text + p.slice(at)).replace(/ {2,}/g, " ").trim(), in: got };
}
const out = [], cards = cardsOf(new URL("../../..", import.meta.url).pathname);
for (const c of cards) if (!acts[c.id]) acts[c.id] = [...c.when, c.he].filter(Boolean).flatMap((w) => [w, `({hey} |)${w.replace(/[(){}|]/g, "")}( {pls}|)`]);
for (const [id, patterns] of Object.entries(acts)) {
  const seen = new Set(), n = id === "none" ? EACH * 5 : /^(phone|music|calendar|mail)\./.test(id) ? EACH * 2 : EACH;
  for (let i = 0; i < n * 2 && seen.size < n; i++) { const at = i % patterns.length, d = draw(patterns[at]); if (seen.has(d.text) || !d.text) continue; seen.add(d.text); out.push({ act: id, text: d.text, in: d.in, call: `${id}#p${at}` }); }
}
writeFileSync(process.argv[2], out.map((o) => JSON.stringify(o)).join("\n") + "\n"); console.log(out.length, "sentences,", Object.keys(acts).length, "acts");
